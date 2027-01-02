"""2.5D Tristram-style walkable Town Renderer for Sauengard (Fieldenberg & future towns).

Design principles:
- 100% data-driven & extensible: renders ANY `TownMap` loaded from `data/towns/*.json`
  using assets registered in `assets/manifest.json` ("town" section). Adding a new
  building, outdoor NPC, lantern, tree, or whole town requires zero renderer changes.
- Reuses Sauengard's exact 8-way hero walking sprite pipeline, single-file ally trail,
  and smooth 3.6 tiles/sec glide speed so moving between dungeon and town feels unified.
- Grimdark alpine atmosphere: damp cobblestones, pine-needle moss, flickering street
  lanterns, warm forge & tavern light pools, violet apothecary glow, chimney smoke,
  fine alpine snow flurries, live swirling Town Portal in the square, and ornate hover
  nameplates.
"""

from __future__ import annotations

import math
import random
from typing import Any

import pygame

from sauengard.core.engine import GameEngine
from sauengard.core.town import TownBuilding, TownCritter, TownMap, TownNPC, find_town_path_8way
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.ui_theme import BORDER_GOLD, TEXT_BONE, TEXT_GOLD, TEXT_MUTED, FontSet, wrap_text


_DIR_VECTORS: dict[str, tuple[float, float]] = {
    "n": (0.0, -1.0),
    "ne": (0.7071, -0.7071),
    "e": (1.0, 0.0),
    "se": (0.7071, 0.7071),
    "s": (0.0, 1.0),
    "sw": (-0.7071, 0.7071),
    "w": (-1.0, 0.0),
    "nw": (-0.7071, -0.7071),
}


class TownRenderer:
    """Renders any navigable data-driven TownMap with 2.5D Y-sorted buildings, NPCs, wildlife, weather, & barks."""

    GLIDE_SPEED: float = 4.35  # Tiles/sec (+20% brisk village stride across expanded Fieldenberg)
    WALK_CYCLES_PER_SEC: float = 1.75  # Full left+right 8-frame bipedal stride cycles/sec

    def __init__(self, assets: AssetManager, fonts: FontSet) -> None:
        self.assets = assets
        self.fonts = fonts
        self.ts: int = assets.tile_size

        self.visual_x: float = 19.0
        self.visual_y: float = 16.0
        self.cam_x: float = 19.0 * self.ts
        self.cam_y: float = 16.0 * self.ts
        self.facing_dir: str = "s"
        self.facing_left: bool = False
        self._last_town_id: str | None = None
        self._time: float = 0.0
        self._walk_phase: float = 0.0
        self._step_hold: float = 0.0

        # Smooth wall-bump recoil
        self._bump_dx: float = 0.0
        self._bump_dy: float = 0.0
        self._bump_timer: float = 0.0
        self._bump_duration: float = 0.16

        # Single-file ally breadcrumb trail in town
        self._trail: list[tuple[int, int]] = []
        self._last_player_tile: tuple[int, int] | None = None
        self._ally_visual_pos: dict[str, list[float]] = {}
        self._ally_facing_dir: dict[str, str] = {}
        self._ally_facing_left: dict[str, bool] = {}
        self._ally_walk_phase: dict[str, float] = {}
        self._ally_walk_grace: dict[str, float] = {}

        # Cached screen hit-boxes from the last rendered frame for pixel-accurate clicking/hovering
        self._building_rects: list[tuple[pygame.Rect, TownBuilding]] = []
        self._building_hit_targets: list[tuple[pygame.Rect, pygame.Rect, pygame.Surface | None, TownBuilding]] = []
        self._npc_rects: list[tuple[pygame.Rect, TownNPC]] = []
        self._critter_rects: list[tuple[pygame.Rect, TownCritter]] = []
        self._ally_rects: list[tuple[pygame.Rect, Any]] = []
        self._portal_rect: pygame.Rect | None = None
        self._portal_tether_surf: pygame.Surface | None = None

        # Wave 1 Sensory Life: overhead barks, critter reactions, positional ambient audio, & alpine flurries
        self._rng = random.Random(4919)
        self._active_barks: dict[str, dict[str, Any]] = {}
        self._bark_cooldowns: dict[str, float] = {}
        self._last_bark_text: dict[str, str] = {}
        self._critter_sfx_cooldowns: dict[str, float] = {}
        self._critter_react_timers: dict[str, float] = {}
        self._critter_react_durations: dict[str, float] = {}
        self._critter_flutter_cooldowns: dict[str, float] = {}
        self._critter_nearby: set[str] = set()
        # Cemetery raven shuttles between Poe's 1860 marble tablet crest and Morrison's marble bust
        self._cemetery_raven_state: dict[str, Any] = {
            "perch": "poe",
            "flying": False,
            "t": 0.0,
            "dur": 1.45,
            "src": "poe",
            "dst": "morrison",
            "cooldown": 0.0,
            "crowd_t": 0.0,
        }
        self._ambient_timer: float = 3.2
        self._pending_ambient_sfx: list[tuple[str, float]] = []
        self._bell_ring_timer: float = 0.0
        # Living town micro-details: fading grass bootprints, forge sparks, & post-Queen celebration state
        self._bootprints: list[dict[str, float]] = []
        self._forge_sparks: list[dict[str, float]] = []
        self._celebration: dict[str, Any] | None = None
        self._celebration_embers: list[dict[str, float]] = []
        # Rare pre-dawn Poe Toaster visitor ritual state (off-screen left -> Poe's stone -> toast & offering -> depart left)
        self._poe_toaster: dict[str, Any] | None = None
        self._poe_toaster_rect: pygame.Rect | None = None
        self._snow_flakes: list[tuple[float, float, float, float, int, int]] = [
            (
                self._rng.random(),             # u_x in [0, 1)
                self._rng.random(),             # u_y in [0, 1)
                self._rng.uniform(14.0, 32.0),  # fall speed px/s
                self._rng.uniform(-16.0, -5.0), # gentle alpine cross-breeze px/s
                self._rng.choice((1, 1, 2)),    # radius px
                self._rng.randint(52, 118),     # soft alpha
            )
            for _ in range(42)
        ]

        # Pre-baked continuous radial light/punch/shadow/pop caches, weathered town ground, & parchment map cache
        self._light_cache: dict[tuple[tuple[int, int, int], int, int], pygame.Surface] = {}
        self._punch_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._shadow_cache: dict[tuple[int, int, int], pygame.Surface] = {}
        self._entity_pop_cache: dict[tuple[int, int, int], tuple[pygame.Surface, pygame.Surface]] = {}
        self._ground_canvas: pygame.Surface | None = None
        self._ground_canvas_key: tuple[str, int, int, int] | None = None
        self._minimap_canvas: pygame.Surface | None = None
        self._minimap_canvas_key: tuple[Any, ...] | None = None
        self._tiny_font: pygame.font.Font | None = None
        self._bark_font: pygame.font.Font | None = None
        self._map_title_font: pygame.font.Font | None = None
        self._map_label_font: pygame.font.Font | None = None
        self._map_micro_font: pygame.font.Font | None = None

    def _get_tiny_font(self) -> pygame.font.Font:
        if self._tiny_font is None:
            from sauengard.gfx.ui_theme import _load_unicode_serif_font
            self._tiny_font = _load_unicode_serif_font(12, bold=True)
        return self._tiny_font

    def _get_bark_font(self) -> pygame.font.Font:
        if self._bark_font is None:
            self._bark_font = pygame.font.SysFont("georgia,dejavuserif,serif", 13, italic=True)
        return self._bark_font

    def _get_map_fonts(self) -> tuple[pygame.font.Font, pygame.font.Font, pygame.font.Font]:
        """Return (title_font, landmark_label_font, micro_compass_font) tuned for aged parchment cartography."""
        if self._map_title_font is None:
            self._map_title_font = pygame.font.SysFont("palatinolinotype,bookantiqua,georgia,dejavuserif,serif", 17, bold=True)
        if self._map_label_font is None:
            self._map_label_font = pygame.font.SysFont("palatinolinotype,bookantiqua,georgia,dejavuserif,serif", 13, bold=True, italic=True)
        if self._map_micro_font is None:
            self._map_micro_font = pygame.font.SysFont("palatinolinotype,bookantiqua,georgia,dejavuserif,serif", 12, bold=True)
        return self._map_title_font, self._map_label_font, self._map_micro_font

    @staticmethod
    def _delta_to_dir8(dx: float, dy: float) -> str | None:
        if abs(dx) < 1e-4 and abs(dy) < 1e-4:
            return None
        ang = math.atan2(dy, dx)
        octant = int(round(ang / (math.pi / 4.0))) % 8
        return ("e", "se", "s", "sw", "w", "nw", "n", "ne")[octant]

    def _set_facing(self, dname: str | None) -> None:
        if not dname:
            return
        self.facing_dir = dname
        if dname in ("w", "nw", "sw"):
            self.facing_left = True
        elif dname in ("e", "ne", "se"):
            self.facing_left = False

    def snap_to_player(self, engine: GameEngine, *, facing_dir: str | None = None) -> None:
        """Snap visual hero, camera, and companion positions immediately to their current town tiles."""
        if engine.player is None:
            return
        p = engine.player
        self.visual_x = float(p.town_x)
        self.visual_y = float(p.town_y)
        self.cam_x = self.visual_x * self.ts + self.ts * 0.5
        self.cam_y = self.visual_y * self.ts + self.ts * 0.5
        self._last_town_id = engine.town.id
        self._last_player_tile = (p.town_x, p.town_y)
        self._trail = [(p.town_x, p.town_y)]
        if facing_dir is not None:
            self._set_facing(facing_dir)
            if facing_dir in ("s", "n"):
                self.facing_left = False
        self._ally_visual_pos.clear()
        self._ally_facing_dir.clear()
        self._ally_facing_left.clear()
        self._ally_walk_phase.clear()
        self._ally_walk_grace.clear()
        self._step_hold = 0.0
        self._bump_timer = 0.0

    def trigger_wall_bump(self, direction: str) -> None:
        self._set_facing(direction)
        vx, vy = _DIR_VECTORS.get(direction, (0.0, 0.0))
        self._bump_dx = vx
        self._bump_dy = vy
        self._bump_timer = self._bump_duration

    def is_gliding(self, engine: GameEngine) -> bool:
        if engine.player is None:
            return False
        return (
            abs(engine.player.town_x - self.visual_x) > 1e-4
            or abs(engine.player.town_y - self.visual_y) > 1e-4
        )

    def current_walk_frame(self, engine: GameEngine) -> int:
        """Return 0 when standing idle, or 1..WALK_CYCLE_FRAMES while actively walking."""
        if self.is_gliding(engine) or self._step_hold > 0.0:
            from sauengard.gfx.paperdoll import WALK_CYCLE_FRAMES

            return 1 + (int(self._walk_phase * WALK_CYCLE_FRAMES) % WALK_CYCLE_FRAMES)
        return 0

    def current_ally_walk_frame(self, ally_id: str) -> int:
        """Return 0 when standing idle, or 1..ALLY_WALK_FRAMES while the companion is walking."""
        if self._ally_walk_grace.get(ally_id, 0.0) <= 0.0:
            return 0
        from sauengard.gfx.ally_anim import ALLY_WALK_FRAMES

        phase = self._ally_walk_phase.get(ally_id, 0.0)
        return 1 + (int(phase * ALLY_WALK_FRAMES) % ALLY_WALK_FRAMES)

    def _wall_bump_offset_px(self) -> tuple[int, int]:
        if self._bump_timer <= 0.0:
            return 0, 0
        u = 1.0 - (self._bump_timer / self._bump_duration)
        amp = math.sin(u * math.pi) * 4.5
        return int(round(self._bump_dx * amp)), int(round(self._bump_dy * amp))

    def _compute_ally_targets(self, engine: GameEngine) -> dict[str, tuple[int, int]]:
        """Place recruited allies in a tidy single-file trail behind the hero in Fieldenberg."""
        assert engine.player is not None
        p = engine.player
        town = engine.town
        allies = p.active_allies()
        if not allies:
            return {}
        used: set[tuple[int, int]] = {(p.town_x, p.town_y)}
        targets: dict[str, tuple[int, int]] = {}
        # Prefer historical breadcrumb trail first, then walkable nearby tiles
        candidates: list[tuple[int, int]] = [pt for pt in self._trail[1:] if town.is_walkable(pt[0], pt[1])]
        for radius in (1, 2):
            for oy in range(-radius, radius + 1):
                for ox in range(-radius, radius + 1):
                    if max(abs(ox), abs(oy)) != radius:
                        continue
                    pt = (p.town_x + ox, p.town_y + oy)
                    if pt not in candidates and town.is_walkable(pt[0], pt[1]):
                        candidates.append(pt)
        for ally in allies:
            # During a town victory celebration, companions rally right beside the hero in an honor semicircle
            if self._celebration is not None:
                c_slots = self._celebration.get("ally_slots", {})
                if ally.id in c_slots:
                    targets[ally.id] = c_slots[ally.id]
                    used.add(c_slots[ally.id])
                    continue
            spot = town.ally_spot(ally.id)
            if spot is not None:
                targets[ally.id] = (spot.x, spot.y)
                used.add((spot.x, spot.y))
                continue
            picked = (p.town_x, p.town_y)
            for pt in candidates:
                if pt not in used:
                    picked = pt
                    used.add(pt)
                    break
            targets[ally.id] = picked
        return targets

    def update(self, engine: GameEngine, dt: float) -> float:
        """Advance smooth hero glide, relaxing/trailing allies, and ambient town clock; returns leftover dt."""
        self._time += dt
        if self._bump_timer > 0.0:
            self._bump_timer = max(0.0, self._bump_timer - dt)
        if self._bell_ring_timer > 0.0:
            self._bell_ring_timer = max(0.0, self._bell_ring_timer - dt)
        if engine.player is None:
            return 0.0

        p = engine.player
        town = engine.town
        # Accelerated 24-hour surface clock (~2.5 in-game min/real sec while freely exploring Fieldenberg)
        from sauengard.core.events import GameMode
        if engine.mode == GameMode.TOWN and dt > 0.0:
            p.advance_world_time(min(dt, 0.25) * 2.5)
        if self._last_town_id != town.id:
            self.snap_to_player(engine, facing_dir="s")
            return 0.0

        cur_tile = (p.town_x, p.town_y)
        if self._last_player_tile != cur_tile:
            # If teleported far (>2 tiles, e.g. stepping out of a portal/stair), snap cleanly
            if self._last_player_tile is not None and (
                abs(cur_tile[0] - self._last_player_tile[0]) > 2
                or abs(cur_tile[1] - self._last_player_tile[1]) > 2
            ):
                self.snap_to_player(engine)
                return 0.0
            if self._last_player_tile is not None:
                px_old, py_old = self._last_player_tile
                if town.terrain_at(px_old, py_old) not in (".", "s", "#"):
                    sdx = cur_tile[0] - px_old
                    sdy = cur_tile[1] - py_old
                    self._bootprints.append({
                        "x": float(px_old),
                        "y": float(py_old),
                        "dx": float(sdx),
                        "dy": float(sdy),
                        "age": 0.0,
                        "ttl": 3.4,
                    })
                    if len(self._bootprints) > 28:
                        self._bootprints = self._bootprints[-28:]
            self._trail.insert(0, cur_tile)
            if len(self._trail) > 12:
                self._trail = self._trail[:12]
            self._last_player_tile = cur_tile

        if self._bootprints:
            for bp in self._bootprints:
                bp["age"] += dt
            self._bootprints = [bp for bp in self._bootprints if bp["age"] < bp["ttl"]]
        if self._forge_sparks:
            for sp in self._forge_sparks:
                sp["age"] += dt
                sp["x"] += sp["vx"] * dt
                sp["y"] += sp["vy"] * dt
                sp["vy"] += 22.0 * dt
            self._forge_sparks = [sp for sp in self._forge_sparks if sp["age"] < sp["ttl"]]

        dx = float(p.town_x) - self.visual_x
        dy = float(p.town_y) - self.visual_y
        dist = math.hypot(dx, dy)
        leftover_dt = 0.0
        if dist > 1e-4:
            self._set_facing(self._delta_to_dir8(dx, dy))
            step = self.GLIDE_SPEED * dt
            if step >= dist:
                used_dt = dist / self.GLIDE_SPEED
                leftover_dt = max(0.0, dt - used_dt)
                self.visual_x = float(p.town_x)
                self.visual_y = float(p.town_y)
                self._walk_phase = (self._walk_phase + used_dt * self.WALK_CYCLES_PER_SEC) % 1.0
                self._step_hold = 0.09
            else:
                self.visual_x += (dx / dist) * step
                self.visual_y += (dy / dist) * step
                self._walk_phase = (self._walk_phase + dt * self.WALK_CYCLES_PER_SEC) % 1.0
                self._step_hold = 0.09
        else:
            if self._step_hold > 0.0:
                self._step_hold = max(0.0, self._step_hold - dt)

        # Smooth camera centered on hero
        target_cx = self.visual_x * self.ts + self.ts * 0.5
        target_cy = self.visual_y * self.ts + self.ts * 0.5
        self.cam_x = target_cx
        self.cam_y = target_cy

        # Update recruited allies (relaxing at signature Fieldenberg spots, turning to face hero when nearby!)
        ally_targets = self._compute_ally_targets(engine)
        for ally in p.active_allies():
            tx, ty = ally_targets.get(ally.id, (p.town_x, p.town_y))
            spot = town.ally_spot(ally.id)
            pos = self._ally_visual_pos.get(ally.id)
            if pos is None:
                self._ally_visual_pos[ally.id] = [float(tx), float(ty)]
                self._ally_facing_dir[ally.id] = spot.facing_dir if spot is not None else self.facing_dir
                self._ally_facing_left[ally.id] = spot.facing_left if spot is not None else self.facing_left
                self._ally_walk_phase[ally.id] = 0.0
                self._ally_walk_grace[ally.id] = 0.0
                continue
            adx = float(tx) - pos[0]
            ady = float(ty) - pos[1]
            adist = math.hypot(adx, ady)
            if adist > 1e-4:
                adir = self._delta_to_dir8(adx, ady)
                if adir:
                    self._ally_facing_dir[ally.id] = adir
                    if adir in ("w", "nw", "sw"):
                        self._ally_facing_left[ally.id] = True
                    elif adir in ("e", "ne", "se"):
                        self._ally_facing_left[ally.id] = False
                astep = min(adist, self.GLIDE_SPEED * 1.12 * dt)
                pos[0] += (adx / adist) * astep
                pos[1] += (ady / adist) * astep
                self._ally_walk_phase[ally.id] = (
                    self._ally_walk_phase.get(ally.id, 0.0) + dt * self.WALK_CYCLES_PER_SEC
                ) % 1.0
                self._ally_walk_grace[ally.id] = 0.09
            else:
                self._ally_walk_grace[ally.id] = max(0.0, self._ally_walk_grace.get(ally.id, 0.0) - dt)
                if spot is not None:
                    # Turn politely toward the hero when standing nearby, else relax in default direction
                    hdx = self.visual_x - pos[0]
                    hdy = self.visual_y - pos[1]
                    if math.hypot(hdx, hdy) <= 2.6:
                        hdir = self._delta_to_dir8(hdx, hdy)
                        if hdir:
                            self._ally_facing_dir[ally.id] = hdir
                            if hdir in ("w", "nw", "sw"):
                                self._ally_facing_left[ally.id] = True
                            elif hdir in ("e", "ne", "se"):
                                self._ally_facing_left[ally.id] = False
                    else:
                        self._ally_facing_dir[ally.id] = spot.facing_dir
                        self._ally_facing_left[ally.id] = spot.facing_left

        self._update_celebration(engine, dt)
        self._update_poe_toaster(engine, dt)
        self._update_sensory_life(engine, dt)
        return leftover_dt

    @property
    def is_celebrating(self) -> bool:
        """True while Fieldenberg's post-victory townsfolk rush celebration is underway."""
        return self._celebration is not None

    @staticmethod
    def _dir8_to_cardinal(dir8: str) -> str:
        """Map an 8-way compass facing onto one of our 4 turnaround views ('n', 's', 'w', 'e')."""
        if dir8 == "n":
            return "n"
        if dir8 == "s":
            return "s"
        if dir8 in ("w", "nw", "sw"):
            return "w"
        if dir8 in ("e", "ne", "se"):
            return "e"
        return "s"

    def _get_town_4dir_sprite(
        self,
        base_sprite: str,
        facing_dir: str,
        max_w: int,
        max_h: int,
        *,
        fallback_flip_x: bool = False,
    ) -> pygame.Surface | None:
        """Load the directional 3D turnaround sprite (`_s`, `_n`, `_w`, `_e`) for a town actor, falling back cleanly."""
        card = self._dir8_to_cardinal(facing_dir)
        spr = self.assets.get_town_sprite(f"{base_sprite}_{card}", max_w, max_h, flip_x=False)
        if spr is not None:
            return spr
        return self.assets.get_town_sprite(base_sprite, max_w, max_h, flip_x=fallback_flip_x)

    def _get_town_4dir_animated_sprite(
        self,
        base_sprite: str,
        facing_dir: str,
        max_w: int,
        max_h: int,
        *,
        anim_mode: str = "idle",
        frame_idx: int = 0,
        fallback_flip_x: bool = False,
    ) -> tuple[pygame.Surface | None, int]:
        """Return cached `(animated_surface, foot_pad_px)` for articulated walking, cheering, or planted idle breathing."""
        from sauengard.gfx.town_npc_anim import render_hound_trot_frame, render_town_npc_frame

        if base_sprite == "critter_hound":
            d8 = str(facing_dir or "s").lower()
            if anim_mode == "walk":
                hound_walk_map: dict[str, tuple[str, str, bool]] = {
                    "e": ("critter_hound_trot_4f", "e", False),
                    "w": ("critter_hound_trot_4f", "e", True),
                    "se": ("critter_hound_trot_se_4f", "se", False),
                    "sw": ("critter_hound_trot_se_4f", "se", True),
                    "ne": ("critter_hound_trot_ne_4f", "ne", False),
                    "nw": ("critter_hound_trot_ne_4f", "ne", True),
                    "s": ("critter_hound_trot_s_4f", "s", False),
                    "n": ("critter_hound_trot_n_4f", "n", False),
                }
                sheet_key, sheet_dir, flip_left = hound_walk_map.get(
                    d8, ("critter_hound_trot_4f", "e", bool(fallback_flip_x))
                )
                sheet = self.assets.get_town_sprite_raw(sheet_key) or self.assets.get_town_sprite_raw("critter_hound_trot_4f")
                if sheet is not None:
                    return render_hound_trot_frame(sheet, max_w, max_h, frame_idx, flip_x=flip_left, dir_key=sheet_dir)
            else:
                raw_8 = self.assets.get_town_sprite_raw(f"{base_sprite}_{d8}")
                if raw_8 is not None:
                    return render_town_npc_frame(
                        raw_8,
                        base_sprite,
                        d8,
                        max_w,
                        max_h,
                        anim_mode=anim_mode,
                        frame_idx=frame_idx,
                        flip_x=False,
                    )

        card = self._dir8_to_cardinal(facing_dir)
        raw = self.assets.get_town_sprite_raw(f"{base_sprite}_{card}")
        flip_x = False
        if raw is None:
            raw = self.assets.get_town_sprite_raw(base_sprite)
            flip_x = bool(fallback_flip_x)
        if raw is None:
            return (None, 0)
        return render_town_npc_frame(
            raw,
            base_sprite,
            card,
            max_w,
            max_h,
            anim_mode=anim_mode,
            frame_idx=frame_idx,
            flip_x=flip_x,
        )

    def trigger_victory_celebration(self, engine: GameEngine) -> None:
        """Launch the exuberant 26s+ 3-act Fieldenberg victory rush: all NPCs, Jenna, patrons, Shannon, companions, & ravens!"""
        if engine.player is None:
            return
        p = engine.player
        town = engine.town
        st = p.town_expansion_stage
        ust = p.unlocked_town_stairways
        hx, hy = int(p.town_x), int(p.town_y)
        hero_name = p.name or "Champion"
        slain_deaf = bool(p.deaf_one_slain)

        # Compute clean concentric walkable celebration ring tiles around the hero
        inner_offsets = [(-1, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (1, 1), (0, -1), (0, 1)]
        outer_offsets = [
            (-2, -1), (2, -1), (-2, 0), (2, 0), (-2, 1), (2, 1),
            (-1, -2), (1, -2), (0, -2), (-1, 2), (1, 2), (0, 2),
            (-2, -2), (2, -2), (-2, 2), (2, 2),
            (-3, 0), (3, 0), (-3, 1), (3, 1), (-3, -1), (3, -1),
        ]
        walkable_inner = [
            (hx + ox, hy + oy)
            for ox, oy in inner_offsets
            if town.is_walkable(hx + ox, hy + oy, town_stage=st, unlocked_stairways=ust)
        ]
        walkable_outer = [
            (hx + ox, hy + oy)
            for ox, oy in outer_offsets
            if town.is_walkable(hx + ox, hy + oy, town_stage=st, unlocked_stairways=ust)
        ]
        used_slots: set[tuple[int, int]] = {(hx, hy)}

        def _claim_slot(prefer_inner: bool = False) -> tuple[int, int]:
            pools = (walkable_inner, walkable_outer) if prefer_inner else (walkable_outer, walkable_inner)
            for pool in pools:
                for pt in pool:
                    if pt not in used_slots:
                        used_slots.add(pt)
                        return pt
            return (hx, min(town.height - 2, hy + 1))

        # 1. Assign honor-guard inner ring tiles for recruited allies
        ally_slots: dict[str, tuple[int, int]] = {}
        active_ally_ids = {a.id for a in p.active_allies()}
        for ally in p.active_allies():
            ally_slots[ally.id] = _claim_slot(prefer_inner=True)

        # Helper to compute an obstacle-aware 8-way path between any start tile and a walkable target tile
        def _path_to(start_pt: tuple[int, int], goal_pt: tuple[int, int]) -> list[tuple[int, int]]:
            if start_pt == goal_pt:
                return []
            steps = find_town_path_8way(town, start_pt, goal_pt, town_stage=st, unlocked_stairways=ust)
            if steps:
                return [(sx, sy) for _, sx, sy in steps]
            return [goal_pt]

        # 2. Mobilize ALL unlocked outdoor NPCs from their posts toward the hero
        actors: list[dict[str, Any]] = []
        unlocked_npc_ids: set[str] = set()
        for idx, npc in enumerate(town.npcs):
            if not npc.is_unlocked(st):
                continue
            unlocked_npc_ids.add(npc.id)
            target = _claim_slot(prefer_inner=False)
            home_return_anchor = npc.talk_tiles[0] if npc.talk_tiles else (npc.x, npc.y)
            start_pt = home_return_anchor if npc.id == "lucino" else (npc.x, npc.y)
            actors.append({
                "id": npc.id,
                "kind": "npc",
                "npc_id": npc.id,
                "name": npc.name,
                "sprite": npc.sprite,
                "height_scale": {
                    "lucino": 1.25,
                    "crypt_watchman": 1.29,
                    "jahns": 1.20,
                    "tinbar_refugee": 1.14,
                    "oswin_peddler": 1.21,
                }.get(npc.id, 1.22),
                "accent": npc.accent_rgb,
                "x": float(start_pt[0]),
                "y": float(start_pt[1]),
                "home": start_pt,
                "return_anchor": home_return_anchor,
                "target": target,
                "path": _path_to(start_pt, target),
                "facing": "s",
                "walk_phase": 0.0,
                "speed": self._rng.uniform(3.1, 3.7),
                "delay": 0.08 * idx,
                "state": "rush",
                "despawn_on_return": False,
                "hop_seed": float(idx) * 1.37,
            })

        # 3. Pour Jenna AND 4 human tavern patrons right out of The Slumbering Bear Inn door!
        inn_door = (5, 10)
        for b in town.buildings:
            if b.id == "slumbering_bear_inn" and b.door_tiles:
                inn_door = b.door_tiles[0]
                break
        patron_roster = [
            ("celebrate_jenna", "Jenna", "npc_jenna", 1.18, (236, 186, 108)),
            ("patron_1", "Aldric", "npc_patron_male", 1.21, (224, 174, 96)),
            ("patron_2", "Hilda", "npc_patron_female", 1.15, (172, 206, 198)),
            ("patron_3", "Garrick", "npc_patron_male", 1.22, (218, 168, 92)),
            ("patron_4", "Bess", "npc_patron_female", 1.14, (186, 204, 174)),
        ]
        for pidx, (aid, aname, aspr, ascale, aacc) in enumerate(patron_roster):
            target = _claim_slot(prefer_inner=(pidx == 0))
            actors.append({
                "id": aid,
                "kind": "patron",
                "npc_id": None,
                "name": aname,
                "sprite": aspr,
                "height_scale": ascale,
                "accent": aacc,
                "x": float(inn_door[0]),
                "y": float(inn_door[1]),
                "home": inn_door,
                "return_anchor": inn_door,
                "target": target,
                "path": _path_to(inn_door, target),
                "facing": "s",
                "walk_phase": 0.0,
                "speed": self._rng.uniform(3.2, 3.85),
                "delay": 0.15 + pidx * 0.28,
                "state": "waiting",
                "despawn_on_return": True,
                "hop_seed": 4.2 + pidx * 1.13,
            })

        # 4. Mobilize Shannon the Hound trotting eagerly toward the hero's boots (with joyful mid-party trot laps!)
        hound_id: str | None = None
        hound_lap_waypoints: list[tuple[int, int]] = []
        for ox, oy in ((-2, 1), (0, 2), (2, 1), (2, -1), (0, -2), (-2, -1)):
            pt = (hx + ox, hy + oy)
            if town.is_walkable(pt[0], pt[1], town_stage=st, unlocked_stairways=ust):
                hound_lap_waypoints.append(pt)
        for cr in town.critters:
            if cr.kind == "hound":
                hound_id = f"critter:{cr.id}"
                target = _claim_slot(prefer_inner=True)
                actors.append({
                    "id": hound_id,
                    "kind": "hound",
                    "critter_id": cr.id,
                    "name": cr.name,
                    "sprite": cr.sprite,
                    "height_scale": 0.78,
                    "accent": (224, 188, 118),
                    "x": float(cr.x),
                    "y": float(cr.y),
                    "home": (cr.x, cr.y),
                    "return_anchor": (cr.x, cr.y),
                    "target": target,
                    "path": _path_to((cr.x, cr.y), target),
                    "facing": "e",
                    "walk_phase": 0.0,
                    "speed": 3.85,
                    "delay": 0.10,
                    "state": "rush",
                    "despawn_on_return": False,
                    "hop_seed": 7.7,
                })

        # 5. Build a curated 3-Act unrepeating banter script spanning the full 26-second celebration!
        # Every entry is (speaker_id, text) — filtered to present cast & guaranteed unique (zero repeats!).
        raw_banter: list[tuple[str, str]] = []
        if slain_deaf:
            # Act I: The Shock & Roar (0s - 9s)
            raw_banter.extend([
                (hound_id or "", "*WOOF! WOOF! Joyful tail-thumping!*"),
                ("celebrate_jenna", f"FREE ALE FOR A WEEK! {hero_name} broke the Deaf One's curse — 'tis a grand night!"),
                ("lucino", f"BY THE ANVIL! {hero_name} slew the Deaf One! Aye, drinks upon the forge!"),
                ("ally:torbron", "HA! Even the Black Mountain bows before us! POUR THE ALE!"),
                ("crypt_watchman", "Aye, twenty winters at that gate and I lived to see it! HAIL THE HERO!"),
                ("patron_1", "HUZZAH! Raise your mugs to the Savior of Fieldenberg!"),
                # Act II: Village Toasts, Relief & Laughter (9s - 18s)
                ("jahns", "The Wyrd silence is shattered! My barometers are dancing — pour the reserve!"),
                ("ally:sikira", "The Deaf One is silenced forever. Worth every shadow we crossed."),
                ("tinbar_refugee", f"Tinbar's dead may rest at last... the stars bless you, {hero_name}, bless you!"),
                ("oswin_peddler", "Greatest legend in a hundred leagues — I shall carry your tale to the coast!"),
                ("patron_2", "Look up at the crags — even the black wind has ceased its howling!"),
                ("ally:magnus", "Stone and iron, friend — aye, never fought beside finer steel or truer hearts!"),
                ("lucino", f"Bring me that blade come morning, {hero_name} — I shall hone it until it blinds the sun!"),
                ("celebrate_jenna", "Garrick, mind the honey-stout — pour a proper horn for our Champion first!"),
                ("patron_3", "Easy, Jenna! A triumph like this comes once in ten lifetimes!"),
                # Act III: Grand Finale & Lasting Legend (18s - 26s)
                ("ally:vozzbozz", "The Wyrd harmonics ring pure and whole at last! Magnificent triumph!"),
                ("lazarus_raven", "Caw! The mountain silence snaps — even the high crags ring with song!"),
                ("patron_4", "We shall never again wake to dread the crypt bells! Bless you!"),
                (hound_id or "", "*ARF! Happy victory trot right around your boots!*"),
                ("crypt_watchman", "Wipe my watch-slate clean... aye, tonight I buy the whole square a round!"),
                ("oswin_peddler", f"Mark my words — bards shall sing of {hero_name} of Tinbar for a thousand winters!"),
                ("jahns", "To sharp steel, steady nerves, and the hero who walked straight into the abyss!"),
                ("celebrate_jenna", f"Raise yer horns high, Fieldenberg! To {hero_name} — and peace beneath the peaks!"),
            ])
        else:
            # Act I: The Shock & Roar (0s - 9s)
            raw_banter.extend([
                (hound_id or "", "*WOOF! WOOF! Joyful tail-thumping!*"),
                ("celebrate_jenna", f"ON THE HOUSE FOR ALL! {hero_name} SLEW THE WICKED QUEEN!"),
                ("lucino", f"BY MY HAMMER! {hero_name} felled the Wicked Queen! HAIL!"),
                ("lazarus_raven", "Caw! To the Slumbering Bear — first saucer of spiced wine for the Wizard's bird!"),
                ("ally:torbron", "THE WICKED QUEEN FALLS! HAIL THE CONQUEROR OF SAUENGARD!"),
                ("crypt_watchman", "SHE IS DEAD?! Aye, wipe my slate clean — Fieldenberg is FREE!"),
                ("patron_1", "HUZZAH! Raise your mugs to the Savior of Fieldenberg!"),
                # Act II: Village Toasts, Relief & Laughter (9s - 18s)
                ("jahns", "Jannbrielle is vanquished! Not a trace of dark miasma left in my phials — HUZZAH!"),
                ("ally:sikira", "Queen Jannbrielle is dust. Raise a glass, companion — we earned this night!"),
                ("tinbar_refugee", f"The Wicked Queen is gone! Tinbar's dead may rest — the stars bless you, {hero_name}!"),
                ("oswin_peddler", "THE QUEEN IS SLAIN! Ring the bells — every trader upon the pass shall hear of this!"),
                ("patron_2", "Look to the sky above the mountain — the shadow lifts at last!"),
                ("ally:magnus", "By my beard, aye — that was a battle worthy of the deep halls of old!"),
                ("lucino", f"Bring me your wargear come morning, {hero_name} — free forging for the realm's deliverer!"),
                ("celebrate_jenna", "Garrick, stop hoarding the spiced ale — fill a grand horn for our Champion first!"),
                ("patron_3", "TO THE HERO AND COMPANIONS! The finest night this village has ever known!"),
                # Act III: Grand Finale & Lasting Legend (18s - 26s)
                ("ally:vozzbozz", "Jannbrielle's dark weave is broken! The Wyrd breathes free over Fieldenberg!"),
                ("lazarus_raven", "Caw — let the rafters shake tonight! Fieldenberg remembers its deliverers!"),
                ("patron_4", "We felt the mountain shudder from the square — you truly did it! Bless you!"),
                (hound_id or "", "*ARF! Happy victory trot right around your boots!*"),
                ("crypt_watchman", "Twenty winters I kept watch at that archway... aye, tonight I drink with ye all!"),
                ("oswin_peddler", f"Mark my words — bards shall sing of {hero_name} for a thousand winters!"),
                ("jahns", "A toast to sharp steel, steady courage, and the hero who shattered the Queen's throne!"),
                ("celebrate_jenna", f"Raise yer horns high, Fieldenberg! To {hero_name} — and to dawn over the peaks!"),
            ])

        actor_ids = {str(a["id"]) for a in actors}
        valid_speakers = actor_ids | {f"ally:{aid}" for aid in active_ally_ids} | {"lazarus_raven"}
        banter_queue: list[tuple[str, str]] = []
        seen_lines: set[str] = set()
        for spk, line in raw_banter:
            if not spk or spk not in valid_speakers:
                continue
            if line in seen_lines:
                continue
            seen_lines.add(line)
            banter_queue.append((spk, line))

        # 6. Launch ALL outdoor ravens (Notice Board, Crypt, Necropolis) + Lazarus into soaring celebratory orbits!
        for cr in town.active_critters(max(p.dungeon_level, 10)):
            if cr.kind == "raven":
                self._critter_react_timers[cr.id] = 27.5
                self._critter_react_durations[cr.id] = 27.5

        self._active_barks.clear()
        self._celebration_embers.clear()
        self._celebration = {
            "elapsed": 0.0,
            "cheer_duration": 26.0,
            "max_duration": 36.5,
            "dispersing": False,
            "hero_anchor": (hx, hy),
            "actors": actors,
            "ally_slots": ally_slots,
            "lazarus_active": True,
            "banter_queue": banter_queue,
            "banter_cursor": 0,
            "used_lines": set(),
            "next_banter_t": 0.45,
            "hound_lap_stage": 0,
            "hound_lap_waypoints": hound_lap_waypoints,
            "ember_timer": 0.0,
            "sfx_stage": 0,
        }
        # Immediate celebratory wildlife fanfare cues
        self._pending_ambient_sfx.append(("hound_happy", 0.58))
        self._pending_ambient_sfx.append(("raven_caw", 0.45))

    def _update_celebration(self, engine: GameEngine, dt: float) -> None:
        """Advance the 26s+ 3-act Fieldenberg victory rush, unrepeating banter, Shannon trot laps, embers, and dispersal."""
        cel = self._celebration
        if cel is None or engine.player is None:
            return
        p = engine.player
        town = engine.town
        st = p.town_expansion_stage
        ust = p.unlocked_town_stairways
        cel["elapsed"] += dt
        elapsed = float(cel["elapsed"])

        # Follow hero's live position for facing directions
        hx, hy = self.visual_x, self.visual_y

        # Spawn warm golden celebratory lantern-embers drifting softly upward across the square
        cel["ember_timer"] -= dt
        if not cel["dispersing"] and cel["ember_timer"] <= 0.0:
            cel["ember_timer"] = 0.20
            for _ in range(2):
                self._celebration_embers.append({
                    "x": hx + self._rng.uniform(-4.5, 4.5),
                    "y": hy + self._rng.uniform(-3.0, 3.0),
                    "vx": self._rng.uniform(-0.22, 0.22),
                    "vy": self._rng.uniform(-0.72, -0.34),
                    "age": 0.0,
                    "ttl": self._rng.uniform(1.8, 3.0),
                    "gold": 1.0 if self._rng.random() < 0.72 else 0.0,
                })
            if len(self._celebration_embers) > 48:
                self._celebration_embers = self._celebration_embers[-48:]

        if self._celebration_embers:
            for em in self._celebration_embers:
                em["age"] += dt
                em["x"] += em["vx"] * dt
                em["y"] += em["vy"] * dt
            self._celebration_embers = [em for em in self._celebration_embers if em["age"] < em["ttl"]]

        # Gently paced celebratory hound bark & raven caw accents across all 3 acts
        sfx_schedule = (
            (2.4, "hound_happy", 0.48),
            (8.8, "raven_caw", 0.36),
            (15.2, "hound_happy", 0.42),
            (21.5, "raven_caw", 0.34),
        )
        sfx_stage = int(cel["sfx_stage"])
        if sfx_stage < len(sfx_schedule) and elapsed >= sfx_schedule[sfx_stage][0]:
            _, sfx_id, sfx_vol = sfx_schedule[sfx_stage]
            cel["sfx_stage"] = sfx_stage + 1
            self._pending_ambient_sfx.append((sfx_id, sfx_vol))

        # Trigger joyful mid-celebration diagonal trot laps for Shannon the Hound (Act I->II at 8.5s & Act II->III at 17.2s)
        lap_stage = int(cel.get("hound_lap_stage", 0))
        lap_wps: list[tuple[int, int]] = cel.get("hound_lap_waypoints") or []
        if not cel["dispersing"] and lap_wps and ((lap_stage == 0 and elapsed >= 8.5) or (lap_stage == 1 and elapsed >= 17.2)):
            cel["hound_lap_stage"] = lap_stage + 1
            for actor in cel["actors"]:
                if actor.get("kind") == "hound" and actor.get("state") == "cheer":
                    cur_t = (int(round(actor["x"])), int(round(actor["y"])))
                    ordered_wps = list(lap_wps) if lap_stage == 0 else list(reversed(lap_wps))
                    lap_path: list[tuple[int, int]] = []
                    prev_pt = cur_t
                    for wp in ordered_wps + [actor["target"]]:
                        if wp == prev_pt:
                            continue
                        seg = find_town_path_8way(town, prev_pt, wp, town_stage=st, unlocked_stairways=ust)
                        if seg:
                            lap_path.extend((sx, sy) for _, sx, sy in seg)
                        else:
                            lap_path.append(wp)
                        prev_pt = wp
                    if lap_path:
                        actor["path"] = lap_path
                        actor["state"] = "rush"
                    break

        # Advance 3-Act unrepeating banter queue smoothly across the full 26s celebration (max 2 bubbles at once!)
        b_queue: list[tuple[str, str]] = cel.get("banter_queue") or []
        b_cur = int(cel.get("banter_cursor", 0))
        if not cel["dispersing"] and b_cur < len(b_queue) and elapsed >= float(cel.get("next_banter_t", 0.0)):
            if len(self._active_barks) < 2:
                actor_by_id = {str(a["id"]): a for a in cel["actors"]}
                spk, line = b_queue[b_cur]
                used_lines: set[str] = cel["used_lines"]
                cel["banter_cursor"] = b_cur + 1
                # Space remaining lines cleanly across the 26-second window (~1.35s - 1.65s cadence)
                remaining_lines = max(1, len(b_queue) - (b_cur + 1))
                remaining_t = max(1.2, float(cel["cheer_duration"]) - elapsed - 1.2)
                step_dt = max(1.15, min(1.85, remaining_t / float(remaining_lines)))
                cel["next_banter_t"] = elapsed + step_dt
                if line not in used_lines:
                    used_lines.add(line)
                    if spk.startswith("ally:"):
                        aid = spk.split(":", 1)[1]
                        apos = self._ally_visual_pos.get(aid, [hx, hy])
                        spot = town.ally_spot(aid)
                        self._active_barks[spk] = {
                            "text": line,
                            "age": 0.05,
                            "ttl": 2.85,
                            "accent": spot.accent_rgb if spot is not None else BORDER_GOLD,
                            "world_x": float(apos[0]),
                            "world_y": float(apos[1]),
                            "y_offset_px": -84,
                        }
                    elif spk == "lazarus_raven":
                        self._active_barks[spk] = {
                            "text": line,
                            "age": 0.05,
                            "ttl": 2.85,
                            "accent": (198, 174, 246),
                            "world_x": float(hx),
                            "world_y": float(hy) - 1.5,
                            "y_offset_px": -62,
                        }
                    elif spk in actor_by_id:
                        act = actor_by_id[spk]
                        self._active_barks[spk] = {
                            "text": line,
                            "age": 0.05,
                            "ttl": 2.75,
                            "accent": act["accent"],
                            "world_x": float(act["x"]),
                            "world_y": float(act["y"]),
                            "y_offset_px": -68,
                        }

        # Transition to graceful dispersal after the full 26s celebration completes
        if not cel["dispersing"] and elapsed >= float(cel["cheer_duration"]):
            cel["dispersing"] = True
            for actor in cel["actors"]:
                if actor["state"] == "done":
                    continue
                cur_tile = (int(round(actor["x"])), int(round(actor["y"])))
                ret_anchor = actor["return_anchor"]
                steps = find_town_path_8way(town, cur_tile, ret_anchor, town_stage=st, unlocked_stairways=ust)
                path = [(sx, sy) for _, sx, sy in steps]
                if not path or path[-1] != actor["home"]:
                    path.append(actor["home"])
                actor["path"] = path
                actor["state"] = "return"

        # Advance every rushing / cheering / returning actor
        all_returned = True
        for actor in cel["actors"]:
            state = actor["state"]
            if state == "done":
                continue
            all_returned = False
            if state == "waiting":
                actor["delay"] -= dt
                if actor["delay"] <= 0.0:
                    actor["state"] = "rush"
                continue

            if state in ("rush", "return"):
                path: list[tuple[int, int]] = actor["path"]
                if path:
                    tx, ty = float(path[0][0]), float(path[0][1])
                    adx = tx - actor["x"]
                    ady = ty - actor["y"]
                    dist = math.hypot(adx, ady)
                    spd = float(actor["speed"]) * (0.82 if state == "return" else 1.0)
                    step = spd * dt
                    if dist <= 1e-4 or step >= dist:
                        actor["x"] = tx
                        actor["y"] = ty
                        path.pop(0)
                    else:
                        actor["x"] += (adx / dist) * step
                        actor["y"] += (ady / dist) * step
                    if dist > 1e-4:
                        d8 = self._delta_to_dir8(adx, ady)
                        if d8:
                            actor["facing"] = d8
                    # Shannon's 4-frame diagonal trot runs at a crisp ~2.15 cycles/sec (~8.6 frames/sec)
                    stride_hz = 2.15 if actor.get("kind") == "hound" else (1.75 if state == "return" else 2.10)
                    actor["walk_phase"] = (float(actor["walk_phase"]) + dt * stride_hz) % 1.0
                else:
                    actor["walk_phase"] = 0.0
                    if state == "rush":
                        actor["state"] = "cheer"
                    else:
                        actor["state"] = "done"

            elif state == "cheer":
                # Face hero eagerly while cheering
                d8 = self._delta_to_dir8(hx - actor["x"], hy - actor["y"])
                if d8:
                    actor["facing"] = d8

        # End celebration cleanly once everyone has returned (or safety timeout elapses)
        if (cel["dispersing"] and all_returned) or elapsed >= float(cel["max_duration"]):
            self._celebration = None
            self._celebration_embers.clear()

    @property
    def is_poe_toaster_active(self) -> bool:
        return self._poe_toaster is not None

    @staticmethod
    def _poe_toaster_dir_from_vec(vx: float, vy: float) -> tuple[str, bool]:
        """Map a continuous 2D movement vector to our 8-directional Poe Toaster sprite `(dir_key, flip_x)`."""
        ang = math.degrees(math.atan2(vy, vx))  # 0=E, 90=S, -90=N, 180=W
        if -22.5 <= ang < 22.5:
            return ("e", False)
        if 22.5 <= ang < 67.5:
            return ("se", False)
        if 67.5 <= ang < 112.5:
            return ("s", False)
        if 112.5 <= ang < 157.5:
            return ("se", True)   # SW mirrored from SE
        if ang >= 157.5 or ang < -157.5:
            return ("e", True)    # W mirrored from E
        if -157.5 <= ang < -112.5:
            return ("ne", True)   # NW mirrored from NE
        if -112.5 <= ang < -67.5:
            return ("n", False)
        return ("ne", False)

    def trigger_poe_toaster(self, engine: GameEngine) -> None:
        """Launch the solemn pre-dawn Poe Toaster ritual entering from off-screen left to Poe's stone."""
        if engine.player is None:
            return
        # Clean walkable route from far western pines along y=30 straight to arm's length SW of Poe's 3/4 carved face (13, 29)
        in_wps = [
            (2.8, 30.0),
            (6.0, 30.0),
            (9.4, 30.05),
            (11.35, 30.10),
            (12.06, 29.52),
        ]
        out_wps = [
            (11.35, 30.10),
            (9.4, 30.05),
            (6.0, 30.0),
            (2.8, 30.0),
            (-1.6, 30.0),
        ]
        self._poe_toaster = {
            "x": -1.2,
            "y": 30.0,
            "dir_key": "e",
            "flip_x": False,
            "phase": "approach",  # approach -> regard -> toast -> kneel -> rise -> depart
            "phase_t": 0.0,
            "walk_phase": 0.0,
            "in_wps": in_wps,
            "out_wps": out_wps,
            "wp_idx": 0,
            "offering_placed": False,
        }

    def _update_poe_toaster(self, engine: GameEngine, dt: float) -> None:
        """Roll the rare pre-dawn visitor near the cemetery and advance his 8-directional ritual."""
        p = engine.player
        if p is None:
            return
        # 1. Rare pre-dawn roll (~15% during 00:00–05:00 when approaching the cemetery, capped once per delve return)
        if (
            self._poe_toaster is None
            and self._celebration is None
            and not bool(getattr(p, "poe_toaster_rolled_this_visit", False))
            and not bool(getattr(p, "poe_offering_ready", False))
            and self.visual_y >= 24.0
        ):
            hr = (float(getattr(p, "world_minutes", 720.0)) % 1440.0) / 60.0
            if 0.0 <= hr < 5.0:
                p.poe_toaster_rolled_this_visit = True
                if self._rng.random() < 0.15:
                    self.trigger_poe_toaster(engine)

        pt = self._poe_toaster
        if pt is None:
            return
        pt["phase_t"] = float(pt.get("phase_t", 0.0)) + dt
        phase = str(pt["phase"])
        speed = 1.90  # Measured, unhurried solemn cane-stride in tiles/sec

        if phase == "approach":
            wps = pt["in_wps"]
            idx = int(pt["wp_idx"])
            if idx >= len(wps):
                pt["phase"] = "regard"
                pt["phase_t"] = 0.0
                pt["dir_key"] = "ne"
                pt["flip_x"] = False
                return
            tx, ty = wps[idx]
            dx = tx - pt["x"]
            dy = ty - pt["y"]
            dist = math.hypot(dx, dy)
            step = speed * dt
            if dist <= step or dist < 1e-4:
                pt["x"] = tx
                pt["y"] = ty
                pt["wp_idx"] = idx + 1
                if pt["wp_idx"] >= len(wps):
                    pt["phase"] = "regard"
                    pt["phase_t"] = 0.0
                    pt["dir_key"] = "ne"
                    pt["flip_x"] = False
            else:
                pt["x"] += (dx / dist) * step
                pt["y"] += (dy / dist) * step
                pt["walk_phase"] = float(pt.get("walk_phase", 0.0)) + dt * 9.5
                dkey, flp = self._poe_toaster_dir_from_vec(dx, dy)
                pt["dir_key"] = dkey
                pt["flip_x"] = flp
        elif phase == "regard":
            pt["dir_key"] = "ne"
            pt["flip_x"] = False
            if pt["phase_t"] >= 2.5:
                pt["phase"] = "toast"
                pt["phase_t"] = 0.0
        elif phase == "toast":
            pt["dir_key"] = "toast"
            pt["flip_x"] = False
            if pt["phase_t"] >= 2.2:
                pt["phase"] = "kneel"
                pt["phase_t"] = 0.0
        elif phase == "kneel":
            pt["dir_key"] = "kneel"
            pt["flip_x"] = False
            # Set the cognac bottle, glass & three crimson roses onto the plinth as his hand reaches the stone
            if not pt["offering_placed"] and pt["phase_t"] >= 0.85:
                pt["offering_placed"] = True
                p.poe_offering_ready = True
                self._pending_ambient_sfx.append(("raven_caw", 0.26))
            if pt["phase_t"] >= 1.8:
                pt["phase"] = "rise"
                pt["phase_t"] = 0.0
        elif phase == "rise":
            pt["dir_key"] = "ne"
            pt["flip_x"] = False
            if pt["phase_t"] >= 0.8:
                pt["phase"] = "depart"
                pt["phase_t"] = 0.0
                pt["wp_idx"] = 0
        elif phase == "depart":
            wps = pt["out_wps"]
            idx = int(pt["wp_idx"])
            if idx >= len(wps):
                self._poe_toaster = None
                self._poe_toaster_rect = None
                return
            tx, ty = wps[idx]
            dx = tx - pt["x"]
            dy = ty - pt["y"]
            dist = math.hypot(dx, dy)
            step = speed * dt
            if dist <= step or dist < 1e-4:
                pt["x"] = tx
                pt["y"] = ty
                pt["wp_idx"] = idx + 1
                if pt["wp_idx"] >= len(wps):
                    self._poe_toaster = None
                    self._poe_toaster_rect = None
            else:
                pt["x"] += (dx / dist) * step
                pt["y"] += (dy / dist) * step
                pt["walk_phase"] = float(pt.get("walk_phase", 0.0)) + dt * 9.5
                dkey, flp = self._poe_toaster_dir_from_vec(dx, dy)
                pt["dir_key"] = dkey
                pt["flip_x"] = flp

    def pop_ambient_sfx(self) -> list[tuple[str, float]]:
        """Drain any queued positional town ambient SFX `(track_id, volume_scale)` for AudioManager."""
        if not self._pending_ambient_sfx:
            return []
        out = list(self._pending_ambient_sfx)
        self._pending_ambient_sfx.clear()
        return out

    _CEMETERY_PERCH_SPEC: dict[str, tuple[str, tuple[float, float]]] = {
        "poe": ("cemetery_poe_monument", (0.497, 0.022)),
        "morrison": ("cemetery_morrison_slab", (0.655, 0.028)),
    }

    def _cemetery_perch_building(self, town: TownMap, perch_key: str) -> TownBuilding | None:
        spec = self._CEMETERY_PERCH_SPEC.get(perch_key)
        if spec is None:
            return None
        bldg_id = spec[0]
        for b in town.buildings:
            if b.id == bldg_id:
                return b
        return None

    def _cemetery_perch_screen_pos(
        self,
        viewport: pygame.Rect,
        town: TownMap,
        st: int,
        perch_key: str,
    ) -> tuple[float, float, TownBuilding] | None:
        """Compute exact screen-space apex pixel `(px, py)` for Poe's crest or Morrison's marble bust."""
        spec = self._CEMETERY_PERCH_SPEC.get(perch_key)
        if spec is None:
            return None
        b = self._cemetery_perch_building(town, perch_key)
        if b is None:
            return None
        ts = self.ts
        target_w = int(round(b.w * ts * b.render_scale))
        target_h = int(round((b.h + (1.45 if b.w >= 3 else 1.15)) * ts * b.render_scale))
        spr = self.assets.get_town_sprite(b.active_sprite(st), target_w, target_h)
        fx0, fy0 = self.tile_to_screen(viewport, town, b.x, b.y)
        foot_cx = fx0 + (b.w * ts) // 2
        foot_bottom = fy0 + b.h * ts + b.render_offset_y_px
        if spr is None:
            return (float(foot_cx), float(foot_bottom - ts), b)
        dx = foot_cx - spr.get_width() // 2
        dy = foot_bottom - spr.get_height()
        au, av = spec[1]
        return (dx + spr.get_width() * au, dy + spr.get_height() * av, b)

    def _launch_cemetery_raven_shuttle(self, emit_sfx: bool = True) -> bool:
        """Flush the cemetery raven off its current monument toward the other artist's stone."""
        rs = self._cemetery_raven_state
        if rs.get("flying"):
            return False
        cur = str(rs.get("perch", "poe"))
        dst = "morrison" if cur == "poe" else "poe"
        rs["src"] = cur
        rs["dst"] = dst
        rs["flying"] = True
        rs["t"] = 0.0
        rs["dur"] = 1.45
        rs["crowd_t"] = 0.0
        if emit_sfx:
            self._pending_ambient_sfx.append(("raven_caw", 0.50))
        return True

    def trigger_critter_reaction(self, critter: TownCritter) -> None:
        """Animate a critter happily and float its whisper bark when petted/greeted."""
        if critter.id == "cemetery_raven":
            self._launch_cemetery_raven_shuttle(emit_sfx=True)
            return
        dur = 1.55 if critter.kind == "raven" else 2.4
        self._critter_react_timers[critter.id] = dur
        self._critter_react_durations[critter.id] = dur
        if critter.bark_lines:
            line = self._pick_bark_line(f"critter:{critter.id}", critter.bark_lines)
            self._active_barks[f"critter:{critter.id}"] = {
                "text": line,
                "age": 0.05,
                "ttl": 3.0,
                "accent": (218, 184, 114),
                "world_x": float(critter.x),
                "world_y": float(critter.y),
                "y_offset_px": -14,
            }

    def trigger_bell_ring(self, town: TownMap) -> None:
        """Emit expanding bronze sound-wave rings from the Tinbar Wyrd-Bell Pillar and startle nearby ravens."""
        self._bell_ring_timer = 2.6
        startled_any = False
        for cr in town.critters:
            if cr.kind == "raven":
                self._critter_react_timers[cr.id] = max(self._critter_react_timers.get(cr.id, 0.0), 2.6)
                self._critter_react_durations[cr.id] = 2.6
                startled_any = True
        if startled_any:
            self._pending_ambient_sfx.append(("raven_caw", 0.44))

    def _pick_bark_line(self, key: str, pool: tuple[str, ...]) -> str:
        if not pool:
            return ""
        last = self._last_bark_text.get(key)
        cands = [s for s in pool if s != last] if len(pool) > 1 else list(pool)
        chosen = self._rng.choice(cands or list(pool))
        self._last_bark_text[key] = chosen
        return chosen

    def _select_npc_bark(self, npc: TownNPC, engine: GameEngine) -> str:
        """Choose a context-reactive overhead bark based on HP, slain bosses/bounties, endgame state, and town mood."""
        if not npc.barks or engine.player is None:
            return ""
        p = engine.player
        st = p.town_expansion_stage
        hurt = (
            p.hit_points < max(1, int(p.maximum_hit_points * 0.55))
            or p.poisoned
            or p.necrotic
        )
        if hurt and npc.barks.get("low_hp"):
            return self._pick_bark_line(npc.id, npc.barks["low_hp"])
        if int(p.crimson_ghost_stage) >= 3 and npc.barks.get("crimson_cairn") and self._rng.random() < 0.65:
            return self._pick_bark_line(npc.id, npc.barks["crimson_cairn"])
        if p.deaf_one_slain and npc.barks.get("deaf_one_slain") and self._rng.random() < 0.65:
            return self._pick_bark_line(npc.id, npc.barks["deaf_one_slain"])
        if p.queen_slain and npc.barks.get("queen_slain") and self._rng.random() < 0.60:
            return self._pick_bark_line(npc.id, npc.barks["queen_slain"])
        if p.last_slain_boss and npc.barks.get("boss_slain") and self._rng.random() < 0.55:
            raw = self._pick_bark_line(npc.id, npc.barks["boss_slain"])
            return raw.replace("{boss}", p.last_slain_boss)
        if st in (1, 3) and npc.barks.get("construction") and self._rng.random() < 0.58:
            return self._pick_bark_line(npc.id, npc.barks["construction"])
        if p.last_bounty_victim and npc.barks.get("bounty_slain") and self._rng.random() < 0.52:
            raw = self._pick_bark_line(npc.id, npc.barks["bounty_slain"])
            return raw.replace("{bounty}", p.last_bounty_victim)
        if st >= 4 and npc.barks.get("thriving") and self._rng.random() < 0.55:
            return self._pick_bark_line(npc.id, npc.barks["thriving"])
        if st in (2, 3) and npc.barks.get("hopeful") and self._rng.random() < 0.45:
            return self._pick_bark_line(npc.id, npc.barks["hopeful"])
        if p.town_portal_exists and npc.barks.get("portal") and self._rng.random() < 0.55:
            return self._pick_bark_line(npc.id, npc.barks["portal"])
        if p.dungeon_level >= 5 and npc.barks.get("deep") and self._rng.random() < 0.60:
            return self._pick_bark_line(npc.id, npc.barks["deep"])
        if npc.barks.get("idle"):
            return self._pick_bark_line(npc.id, npc.barks["idle"])
        return ""

    def _update_sensory_life(self, engine: GameEngine, dt: float) -> None:
        """Tick overhead barks, living wildlife reactions, and positional building ambient foley."""
        if engine.player is None:
            return
        p = engine.player
        town = engine.town
        st = p.town_expansion_stage

        # 1. Age active overhead barks & cooldowns
        expired = []
        for bid, bdata in self._active_barks.items():
            bdata["age"] += dt
            if bdata["age"] >= bdata["ttl"]:
                expired.append(bid)
        for bid in expired:
            self._active_barks.pop(bid, None)

        for cid in list(self._bark_cooldowns):
            self._bark_cooldowns[cid] = max(0.0, self._bark_cooldowns[cid] - dt)
        for cid in list(self._critter_sfx_cooldowns):
            self._critter_sfx_cooldowns[cid] = max(0.0, self._critter_sfx_cooldowns[cid] - dt)
        for cid in list(self._critter_flutter_cooldowns):
            self._critter_flutter_cooldowns[cid] = max(0.0, self._critter_flutter_cooldowns[cid] - dt)
        for cid in list(self._critter_react_timers):
            rem = self._critter_react_timers[cid] - dt
            if rem <= 0.0:
                self._critter_react_timers.pop(cid, None)
                self._critter_react_durations.pop(cid, None)
            else:
                self._critter_react_timers[cid] = rem

        # 2. Quiet Tristram-style proximity barks when walking near Lucino, Jahns, Bramwell, Maren, Oswin, or allies
        if self._celebration is None and len(self._active_barks) < 2:
            for npc in town.npcs:
                if not npc.is_unlocked(st):
                    continue
                if not npc.barks or npc.id in self._active_barks or self._bark_cooldowns.get(npc.id, 0.0) > 0.0:
                    continue
                dist = math.hypot(self.visual_x - npc.x, self.visual_y - npc.y)
                if dist <= 3.7:
                    line = self._select_npc_bark(npc, engine)
                    if line:
                        self._active_barks[npc.id] = {
                            "text": line,
                            "age": 0.05,
                            "ttl": 4.4,
                            "accent": npc.accent_rgb,
                            "world_x": float(npc.x),
                            "world_y": float(npc.y),
                            "y_offset_px": -68,
                        }
                        self._bark_cooldowns[npc.id] = self._rng.uniform(16.0, 24.0)
                        break

        if self._celebration is None and len(self._active_barks) < 2:
            for ally in p.active_allies():
                spot = town.ally_spot(ally.id)
                bkey = f"ally:{ally.id}"
                if spot is None or not spot.barks or bkey in self._active_barks or self._bark_cooldowns.get(bkey, 0.0) > 0.0:
                    continue
                dist = math.hypot(self.visual_x - spot.x, self.visual_y - spot.y)
                if dist <= 3.4:
                    line = self._pick_bark_line(bkey, spot.barks)
                    if line:
                        self._active_barks[bkey] = {
                            "text": line,
                            "age": 0.05,
                            "ttl": 4.2,
                            "accent": spot.accent_rgb,
                            "world_x": float(spot.x),
                            "world_y": float(spot.y),
                            "y_offset_px": -84,
                        }
                        self._bark_cooldowns[bkey] = self._rng.uniform(18.0, 26.0)
                        break

        # 3. Wildlife proximity reactions (Shannon tail-thump & whisper, ravens flutter briefly; cemetery_raven shuttles Poe <-> Morrison)
        for cr in town.active_critters(p.dungeon_level):
            if cr.id == "cemetery_raven":
                rs = self._cemetery_raven_state
                if self._celebration is None:
                    if rs.get("flying"):
                        rs["t"] = float(rs.get("t", 0.0)) + dt
                        if rs["t"] >= float(rs.get("dur", 1.45)):
                            rs["perch"] = str(rs.get("dst", "morrison"))
                            rs["flying"] = False
                            rs["t"] = 0.0
                            rs["cooldown"] = 1.2
                            rs["crowd_t"] = 0.0
                    else:
                        cd = max(0.0, float(rs.get("cooldown", 0.0)) - dt)
                        rs["cooldown"] = cd
                        perch_b = self._cemetery_perch_building(town, str(rs.get("perch", "poe")))
                        if perch_b is not None:
                            d_perch = math.hypot(
                                self.visual_x - float(perch_b.x),
                                self.visual_y - float(perch_b.y),
                            )
                            if cd <= 0.0 and d_perch <= 1.85:
                                self._launch_cemetery_raven_shuttle(emit_sfx=True)
                            else:
                                rs["crowd_t"] = 0.0
                continue
            dist = math.hypot(self.visual_x - cr.x, self.visual_y - cr.y)
            if dist <= 2.6:
                first_approach = cr.id not in self._critter_nearby
                self._critter_nearby.add(cr.id)
                if first_approach and self._critter_flutter_cooldowns.get(cr.id, 0.0) <= 0.0:
                    dur = 1.15 if cr.kind == "raven" else 1.4
                    if self._critter_react_timers.get(cr.id, 0.0) < dur:
                        self._critter_react_timers[cr.id] = dur
                        self._critter_react_durations[cr.id] = dur
                    self._critter_flutter_cooldowns[cr.id] = self._rng.uniform(12.0, 18.0)
                if self._critter_sfx_cooldowns.get(cr.id, 0.0) <= 0.0:
                    if cr.react_sfx:
                        self._pending_ambient_sfx.append((cr.react_sfx, 0.44))
                    if cr.bark_lines and f"critter:{cr.id}" not in self._active_barks:
                        line = self._pick_bark_line(f"critter:{cr.id}", cr.bark_lines)
                        self._active_barks[f"critter:{cr.id}"] = {
                            "text": line,
                            "age": 0.05,
                            "ttl": 2.6,
                            "accent": (208, 178, 118),
                            "world_x": float(cr.x),
                            "world_y": float(cr.y),
                            "y_offset_px": -14,
                        }
                    self._critter_sfx_cooldowns[cr.id] = self._rng.uniform(18.0, 28.0)
            elif dist > 3.2:
                self._critter_nearby.discard(cr.id)

        # 3b. Lucino's live hammering-on-the-anvil cycle: sparks & soft clink fire on the EXACT hammer impact frame!
        from sauengard.gfx.town_npc_anim import sample_lucino_forge_frame

        lucino_celebrating = bool(
            self._celebration is not None
            and any(a.get("npc_id") == "lucino" and a.get("state") in ("rush", "cheer", "return") for a in self._celebration.get("actors", []))
        )
        _, is_impact = sample_lucino_forge_frame(self._time)
        was_impact = bool(getattr(self, "_lucino_was_impact", False))
        self._lucino_was_impact = is_impact and not lucino_celebrating
        if is_impact and not was_impact and not lucino_celebrating:
            for b in town.buildings:
                if b.action == "blacksmith" and b.is_unlocked(p.unlocked_town_stairways, town_stage=st):
                    bx = b.x + b.w * 0.80
                    by = b.y + b.h * 0.76
                    dist_f = math.hypot(self.visual_x - bx, self.visual_y - by)
                    if dist_f <= 14.0:
                        self._spawn_forge_sparks(b)
                    # Distance-attenuated single anvil clink synchronized strictly to Frame 3 impact!
                    clink_cd = float(getattr(self, "_lucino_clink_cd", 0.0))
                    if dist_f <= 7.5 and clink_cd <= 0.0:
                        falloff = max(0.0, 1.0 - (dist_f / 7.5))
                        self._pending_ambient_sfx.append(("ambient_forge_clink", 0.14 + 0.28 * (falloff ** 1.15)))
                        self._lucino_clink_cd = 0.95
                    break
        if hasattr(self, "_lucino_clink_cd") and self._lucino_clink_cd > 0.0:
            self._lucino_clink_cd = max(0.0, self._lucino_clink_cd - dt)

        # 4. Subtle positional building ambient soundscape (hearth crackle, carpentry saw/hammer, etc.)
        self._ambient_timer -= dt
        if self._ambient_timer <= 0.0:
            self._ambient_timer = self._rng.uniform(4.8, 7.6)
            best_bldg: TownBuilding | None = None
            best_sfx = ""
            best_dist = 6.2
            for b in town.buildings:
                if not b.is_unlocked(p.unlocked_town_stairways, town_stage=st):
                    continue
                sfx_id = b.active_ambient_sfx(st)
                if not sfx_id:
                    continue
                # Blacksmith anvil clinks are driven strictly by Lucino's Frame 3 hammer impact above (zero off-beat clinks!)
                if b.action == "blacksmith":
                    continue
                bx = b.x + b.w * 0.5
                by = b.y + b.h * 0.5
                d = math.hypot(self.visual_x - bx, self.visual_y - by)
                # Slightly prioritize active construction carpentry so players hear town growth from the plaza
                eff_d = d - (1.2 if sfx_id == "ambient_carpentry" else 0.0)
                if eff_d < best_dist:
                    best_dist = eff_d
                    best_bldg = b
                    best_sfx = sfx_id
            if best_bldg is not None and best_sfx:
                # Smooth distance attenuation from 0.48 up close to 0.16 at edge of hearing
                falloff = max(0.0, 1.0 - (max(0.0, best_dist) / 6.2))
                vol = 0.16 + 0.32 * (falloff ** 1.1)
                self._pending_ambient_sfx.append((best_sfx, vol))
                if best_sfx == "ambient_carpentry":
                    self._spawn_carpentry_sawdust(best_bldg)
                elif best_bldg.action == "forge_annex":
                    self._spawn_forge_sparks(best_bldg)

    def _spawn_forge_sparks(self, bldg: TownBuilding) -> None:
        """Emit a crisp burst of golden-orange hammer sparks directly off Lucino's iron anvil face."""
        if bldg.action == "blacksmith":
            origin_x = float(bldg.x) + bldg.w * 0.80
            origin_y = float(bldg.y) + bldg.h * 0.76
        else:
            origin_x = float(bldg.x) + bldg.w * 0.46
            origin_y = float(bldg.y) + bldg.h * 0.76
        for _ in range(7):
            ang = self._rng.uniform(-2.65, -0.45)
            spd = self._rng.uniform(0.35, 0.92)
            self._forge_sparks.append({
                "x": origin_x + self._rng.uniform(-0.12, 0.12),
                "y": origin_y + self._rng.uniform(-0.08, 0.08),
                "vx": math.cos(ang) * spd,
                "vy": math.sin(ang) * spd - 0.38,
                "age": 0.0,
                "ttl": self._rng.uniform(0.50, 0.88),
                "hot": 1.0 if self._rng.random() < 0.58 else 0.0,
            })
        if len(self._forge_sparks) > 28:
            self._forge_sparks = self._forge_sparks[-28:]

    def _spawn_carpentry_sawdust(self, bldg: TownBuilding) -> None:
        """Emit a light scatter of fresh pine sawdust specks synced to carpentry saw & hammer blows."""
        origin_x = float(bldg.x) + bldg.w * 0.50
        origin_y = float(bldg.y) + bldg.h * 0.55
        for _ in range(8):
            ang = self._rng.uniform(-2.8, -0.3)
            spd = self._rng.uniform(0.18, 0.55)
            self._forge_sparks.append({
                "x": origin_x + self._rng.uniform(-0.32, 0.32),
                "y": origin_y + self._rng.uniform(-0.22, 0.18),
                "vx": math.cos(ang) * spd,
                "vy": math.sin(ang) * spd - 0.15,
                "age": 0.0,
                "ttl": self._rng.uniform(0.65, 1.15),
                "hot": -1.0,  # negative sentinel renders warm pine sawdust chips instead of ember sparks
            })
        if len(self._forge_sparks) > 28:
            self._forge_sparks = self._forge_sparks[-28:]

    def _clamped_camera(self, viewport: pygame.Rect, town: TownMap) -> tuple[float, float]:
        """Keep the camera cleanly centered on the hero while clamping smoothly to town margins."""
        key = (viewport.width, viewport.height, town.width, town.height, self.ts, self.cam_x, self.cam_y)
        cached = getattr(self, "_clamped_cam_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        world_w = town.width * self.ts
        world_h = town.height * self.ts
        half_w = viewport.width * 0.5
        half_h = viewport.height * 0.5
        if world_w <= viewport.width:
            cx = world_w * 0.5
        else:
            cx = max(half_w - self.ts * 0.5, min(world_w - half_w + self.ts * 0.5, self.cam_x))
        if world_h <= viewport.height:
            cy = world_h * 0.5
        else:
            cy = max(half_h - self.ts * 0.5, min(world_h - half_h + self.ts * 0.5, self.cam_y))
        res = (cx, cy)
        self._clamped_cam_cache = (key, res)
        return res

    def tile_to_screen(self, viewport: pygame.Rect, town: TownMap, tx: float, ty: float) -> tuple[int, int]:
        cx, cy = self._clamped_camera(viewport, town)
        sx = int(round(viewport.centerx + (tx * self.ts - cx)))
        sy = int(round(viewport.centery + (ty * self.ts - cy)))
        return sx, sy

    def screen_to_tile(self, viewport: pygame.Rect, town: TownMap, pos: tuple[int, int]) -> tuple[int, int] | None:
        """Convert a viewport screen coordinate into the corresponding town `(tx, ty)` tile index."""
        if not viewport.collidepoint(pos):
            return None
        cx, cy = self._clamped_camera(viewport, town)
        wx = (pos[0] - viewport.centerx) + cx
        wy = (pos[1] - viewport.centery) + cy
        tx = int(math.floor(wx / self.ts))
        ty = int(math.floor(wy / self.ts))
        if not town.in_bounds(tx, ty):
            return None
        return tx, ty

    def critter_live_tile(self, town: TownMap, cr: Any) -> tuple[int, int]:
        """Return the live world tile for `cr` (tracking `cemetery_raven`'s current Poe <-> Morrison perch)."""
        if getattr(cr, "id", "") == "cemetery_raven":
            rs = self._cemetery_raven_state
            perch_key = str(rs.get("dst" if rs.get("flying") else "perch", "poe"))
            perch_b = self._cemetery_perch_building(town, perch_key)
            if perch_b is not None:
                return (perch_b.x, perch_b.y)
        return (int(cr.x), int(cr.y))

    def pick_town_target(
        self,
        viewport: pygame.Rect,
        pos: tuple[int, int],
        engine: GameEngine,
    ) -> tuple[tuple[int, int] | None, str, Any]:
        """Pixel-accurate hit-testing for Town Portal, NPCs, Relaxing Allies, Wildlife Critters, Buildings, or tiles."""
        if not viewport.collidepoint(pos) or engine.player is None:
            return None, "none", None
        town = engine.town
        p = engine.player

        # 1. Live shimmering Town Portal takes top priority when active
        if p.town_portal_exists and self._portal_rect is not None and self._portal_rect.collidepoint(pos):
            return town.portal_tile, "portal", None

        # 1b. Rare pre-dawn Poe Toaster visitor (silent mysterious figure)
        if self._poe_toaster is not None and self._poe_toaster_rect is not None and self._poe_toaster_rect.collidepoint(pos):
            pt = self._poe_toaster
            return (int(round(pt["x"])), int(round(pt["y"]))), "poe_toaster", pt

        # 2. Outdoor NPCs (front-to-back order)
        for rect, npc in reversed(self._npc_rects):
            if rect.collidepoint(pos):
                return (npc.x, npc.y), "npc", npc

        # 3. Recruited Companions relaxing around Fieldenberg
        for rect, ally in reversed(self._ally_rects):
            if rect.collidepoint(pos):
                spot = town.ally_spot(ally.id)
                at = (spot.x, spot.y) if spot is not None else (p.town_x, p.town_y)
                return at, "ally", ally

        # 4. Interactive town wildlife (e.g. Shannon the Tavern Hound, perched ravens)
        for rect, cr in reversed(self._critter_rects):
            if rect.collidepoint(pos):
                return self.critter_live_tile(town, cr), "critter", cr

        st = p.town_expansion_stage
        ust = p.unlocked_town_stairways
        # 5. Interactive buildings & landmarks (front-to-back order, alpha-accurate on sprites!)
        for vis_rect, full_rect, spr, bldg in reversed(self._building_hit_targets):
            if not vis_rect.collidepoint(pos):
                continue
            if spr is not None:
                lx = pos[0] - full_rect.x
                ly = pos[1] - full_rect.y
                if 0 <= lx < spr.get_width() and 0 <= ly < spr.get_height():
                    if spr.get_at((lx, ly)).a < 24:
                        continue
            return town.nearest_walkable_door(bldg, (p.town_x, p.town_y), town_stage=st, unlocked_stairways=ust), "building", bldg

        # 5. Tile fallback (including doorway thresholds & building footprints)
        tile = self.screen_to_tile(viewport, town, pos)
        if tile is None:
            return None, "none", None
        if p.town_portal_exists and tile == town.portal_tile:
            return tile, "portal", None
        npc = town.npc_at_click(tile[0], tile[1], town_stage=st)
        if npc is not None:
            return tile, "npc", npc
        bldg = town.building_at_click(tile[0], tile[1], unlocked_stairways=ust, town_stage=st)
        if bldg is not None:
            return town.nearest_walkable_door(bldg, (p.town_x, p.town_y), town_stage=st, unlocked_stairways=ust), "building", bldg
        return tile, "tile", None

    def _get_radial_light(
        self,
        rgb: tuple[int, int, int],
        radius: int,
        peak_alpha: int = 86,
    ) -> pygame.Surface:
        """Build and cache a continuous per-pixel 3-zone blackbody firelight (or Wyrd) glow for BLEND_RGB_ADD.

        Zero concentric circle banding: warm firelight transitions smoothly from incandescent amber
        core -> smoky burnt-sienna penumbra -> deep ember fade while portal/apothecary lights preserve
        their sapphire/violet hues.
        """
        r = max(16, int(round(radius / 8.0)) * 8)
        pa = max(8, min(144, int(round(peak_alpha / 8.0)) * 8))
        qrgb = (rgb[0] & 0xF8, rgb[1] & 0xF8, rgb[2] & 0xF8)
        key = (qrgb, r, pa)
        cached = self._light_cache.get(key)
        if cached is not None:
            return cached
        if len(self._light_cache) > 256:
            for k_old in list(self._light_cache.keys()):
                self._light_cache.pop(k_old, None)
                if len(self._light_cache) <= 192:
                    break

        is_warm_fire = (qrgb[0] >= qrgb[1] + 18) and (qrgb[0] >= qrgb[2] + 35)
        master_attr = "_warm_light_master" if is_warm_fire else "_mono_light_master"
        master = getattr(self, master_attr, None)
        if master is None:
            m_sz = 84
            master = pygame.Surface((m_sz, m_sz), pygame.SRCALPHA)
            half = (m_sz - 1) * 0.5
            px_arr = pygame.PixelArray(master)
            for y in range(m_sz):
                dy = (y - half) / half
                dy2 = dy * dy
                for x in range(m_sz):
                    dx = (x - half) / half
                    d2 = dx * dx + dy2
                    if d2 >= 1.0:
                        continue
                    d = math.sqrt(d2)
                    fall = ((0.5 + 0.5 * math.cos(math.pi * d)) ** 1.45) * (1.0 / (1.0 + 1.85 * d2))
                    if is_warm_fire:
                        t_cool = min(1.0, d * 1.25)
                        cr = 255.0 * (1.0 - 0.14 * t_cool)
                        cg = 204.0 * ((1.0 - t_cool) ** 1.35) + 76.0 * t_cool * (1.0 - 0.55 * t_cool)
                        cb = 120.0 * ((1.0 - t_cool) ** 2.4)
                        pr = max(0, min(255, int(round(cr * fall))))
                        pg = max(0, min(255, int(round(cg * fall))))
                        pb = max(0, min(255, int(round(cb * fall))))
                    else:
                        v = max(0, min(255, int(round(255.0 * fall))))
                        pr = pg = pb = v
                    if pr > 0 or pg > 0 or pb > 0:
                        px_arr[x, y] = (pr, pg, pb, 255)
            del px_arr
            setattr(self, master_attr, master)

        surf = pygame.transform.smoothscale(master, (r * 2, r * 2))
        scale_f = pa / 255.0
        if is_warm_fire:
            mv = max(1, min(255, int(round(255.0 * scale_f))))
            surf.fill((mv, mv, mv, 255), special_flags=pygame.BLEND_RGB_MULT)
        else:
            tr = max(0, min(255, int(round(qrgb[0] * scale_f))))
            tg = max(0, min(255, int(round(qrgb[1] * scale_f))))
            tb = max(0, min(255, int(round(qrgb[2] * scale_f))))
            surf.fill((tr, tg, tb, 255), special_flags=pygame.BLEND_RGB_MULT)
        self._light_cache[key] = surf
        return surf

    def _get_radial_punch(self, radius: int, strength: int = 255) -> pygame.Surface:
        """Build and cache a continuous per-pixel inverse-square lightmap punch (zero rings)."""
        r = max(6, int(round(radius / 2.0)) * 2)
        s = max(16, min(255, int(round(strength / 8.0)) * 8))
        key = (r, s)
        cached = self._punch_cache.get(key)
        if cached is not None:
            return cached
        if len(self._punch_cache) > 96:
            self._punch_cache.clear()

        master = getattr(self, "_punch_master", None)
        if master is None:
            m_sz = 96
            master = pygame.Surface((m_sz, m_sz), pygame.SRCALPHA)
            half = (m_sz - 1) * 0.5
            inv_max = 1.0 / (1.0 - 1.0 / 6.2)
            px_arr = pygame.PixelArray(master)
            bayer = ((0.0, 0.5), (0.75, 0.25))
            for y in range(m_sz):
                dy = (y - half) / half
                dy2 = dy * dy
                brow = bayer[y & 1]
                for x in range(m_sz):
                    dx = (x - half) / half
                    d2 = dx * dx + dy2
                    if d2 >= 1.0:
                        continue
                    d = math.sqrt(d2)
                    inv_sq = max(0.0, (1.0 / (1.0 + 5.2 * d2) - 1.0 / 6.2) * inv_max)
                    cos_taper = 0.5 + 0.5 * math.cos(math.pi * d)
                    val = min(1.0, (inv_sq * 0.60 + (cos_taper ** 1.35) * 0.52))
                    a = max(0, min(255, int(val * 255.0 + brow[x & 1] - 0.35)))
                    if a > 0:
                        px_arr[x, y] = (0, 0, 0, a)
            del px_arr
            self._punch_master = master

        surf = pygame.transform.smoothscale(master, (r * 2 + 2, r * 2 + 2))
        if s < 255:
            surf.fill((255, 255, 255, s), special_flags=pygame.BLEND_RGBA_MULT)
        self._punch_cache[key] = surf
        return surf

    def _get_contact_shadow(self, w: int, h: int, peak_alpha: int = 152) -> pygame.Surface:
        """Build and cache a continuous per-pixel feathered elliptical ground contact shadow."""
        qw = max(12, int(round(w)) & ~1)
        qh = max(6, int(round(h)) & ~1)
        qa = max(16, min(224, int(round(peak_alpha / 8.0)) * 8))
        key = (qw, qh, qa)
        cached = self._shadow_cache.get(key)
        if cached is not None:
            return cached
        if len(self._shadow_cache) > 96:
            self._shadow_cache.clear()

        master = getattr(self, "_shadow_master", None)
        if master is None:
            mw, mh = 64, 24
            master = pygame.Surface((mw, mh), pygame.SRCALPHA)
            hx = (mw - 1) * 0.5
            hy = (mh - 1) * 0.5
            px_arr = pygame.PixelArray(master)
            for y in range(mh):
                dy = (y - hy) / hy
                dy2 = dy * dy
                for x in range(mw):
                    dx = (x - hx) / hx
                    d2 = dx * dx + dy2
                    if d2 >= 1.0:
                        continue
                    d = math.sqrt(d2)
                    fall = (0.5 + 0.5 * math.cos(math.pi * d)) ** 1.45
                    a = max(0, min(255, int(round(255.0 * fall))))
                    if a > 0:
                        px_arr[x, y] = (4, 4, 8, a)
            del px_arr
            self._shadow_master = master

        surf = pygame.transform.smoothscale(master, (qw, qh))
        if qa < 255:
            surf.fill((255, 255, 255, qa), special_flags=pygame.BLEND_RGBA_MULT)
        self._shadow_cache[key] = surf
        return surf

    def _enhance_entity_pop(
        self,
        tok: pygame.Surface,
        *,
        lift: float = 1.11,
        ao_alpha: int = 46,
    ) -> pygame.Surface:
        """Apply whisper-soft silhouette ambient occlusion and C-speed top-down key-lift to town characters."""
        lift_q = int(round(lift * 100))
        ao_q = int(round(ao_alpha))
        key = (id(tok), lift_q, ao_q)
        cached = self._entity_pop_cache.get(key)
        if cached is not None and cached[0] is tok:
            return cached[1]
        if len(self._entity_pop_cache) >= 2048:
            for old_k in list(self._entity_pop_cache.keys())[:512]:
                self._entity_pop_cache.pop(old_k, None)

        w, h = tok.get_size()
        out = pygame.Surface((w + 4, h + 4), pygame.SRCALPHA)
        if ao_q > 0 and w > 0 and h > 0:
            mask = pygame.mask.from_surface(tok, 48)
            sil = mask.to_surface(setcolor=(4, 4, 8, ao_q), unsetcolor=(0, 0, 0, 0))
            out.blit(sil, (1, 2))
            out.blit(sil, (3, 2))
            out.blit(sil, (2, 1))
            out.blit(sil, (2, 3))
            sil_soft = mask.to_surface(setcolor=(4, 4, 8, max(10, ao_q // 2)), unsetcolor=(0, 0, 0, 0))
            out.blit(sil_soft, (2, 4))

        # C-speed SDL key-lift: avoids 6,000-iteration Python PixelArray/unmap_rgb loop (~150x faster, 100% alpha-safe!)
        lit = tok.copy()
        if lift > 1.005 and w > 0 and h > 0:
            grad_cache = getattr(self, "_pop_grad_cache", None)
            if grad_cache is None:
                grad_cache = {}
                self._pop_grad_cache = grad_cache
            gkey = (w, h, lift_q)
            grad = grad_cache.get(gkey)
            if grad is None:
                if len(grad_cache) >= 256:
                    grad_cache.clear()
                strip = pygame.Surface((1, h), pygame.SRCALPHA)
                inv_h = 1.0 / max(1, h - 1)
                extra = lift - 1.0
                for y in range(h):
                    yf = y * inv_h
                    top_weight = max(0.25, 1.0 - max(0.0, (yf - 0.15) * 0.85))
                    mr = min(255, int(round(255.0 * extra * 1.06 * top_weight)))
                    mg = min(255, int(round(255.0 * extra * 1.02 * top_weight)))
                    mb = min(255, int(round(255.0 * extra * 0.94 * top_weight)))
                    strip.set_at((0, y), (mr, mg, mb, 255))
                grad = pygame.transform.scale(strip, (w, h))
                grad_cache[gkey] = grad
            boost = tok.copy()
            boost.blit(grad, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            lit.blit(boost, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

        out.blit(lit, (2, 2))
        self._entity_pop_cache[key] = (tok, out)
        return out

    @staticmethod
    def _sample_daylight_profile(
        hour: float,
        depth: int,
    ) -> tuple[tuple[int, int, int, int], float, tuple[int, int, int, int]]:
        """Return smoothly interpolated `(veil_rgba, lantern_power, sky_wash_rgba)` for any 24h time.

        All keyframes keep Sauengard's brooding alpine grimdark register — crisp overcast mountain
        daylight at noon, rose-amber dawn, Tristram golden-violet dusk, and cobalt-indigo moonlit
        night where street lanterns, braziers, tavern windows, and Lucino's forge blaze warmly.
        """
        h = float(hour) % 24.0
        # (hour, veil_r, veil_g, veil_b, veil_a, lantern_power, wash_r, wash_g, wash_b, wash_a)
        keyframes = (
            (0.0, 6, 9, 24, 152, 1.00, 14, 24, 52, 10),     # Midnight — deep moonlit cobalt
            (4.0, 9, 12, 28, 142, 0.96, 18, 22, 48, 8),     # Pre-Dawn
            (6.2, 26, 18, 30, 74, 0.62, 224, 128, 92, 22),  # Dawn — rose-amber alpine mist
            (8.5, 14, 18, 24, 24, 0.10, 218, 228, 242, 10), # Morning — crisp overcast mountain light
            (12.5, 12, 16, 22, 14, 0.00, 228, 234, 242, 10),# Midday — brooding alpine overcast peak
            (16.0, 22, 16, 22, 36, 0.30, 236, 154, 78, 18), # Late Afternoon — low amber sun slant
            (18.5, 16, 13, 30, 100, 0.88, 214, 104, 62, 20),# Dusk — Tristram golden-violet twilight
            (21.0, 7, 10, 26, 146, 1.00, 14, 24, 52, 10),   # Evening — lanterns & hearths dominate
            (24.0, 6, 9, 24, 152, 1.00, 14, 24, 52, 10),    # Midnight wrap
        )
        k0 = keyframes[0]
        k1 = keyframes[-1]
        for idx in range(len(keyframes) - 1):
            if keyframes[idx][0] <= h <= keyframes[idx + 1][0]:
                k0 = keyframes[idx]
                k1 = keyframes[idx + 1]
                break
        span = max(1e-4, k1[0] - k0[0])
        u = (h - k0[0]) / span
        # Smoothstep cosine interpolation -> zero abrupt color snaps at any minute
        s = 0.5 - 0.5 * math.cos(math.pi * u)

        def _lerp(i: int) -> float:
            return k0[i] + (k1[i] - k0[i]) * s

        vr, vg, vb, va = _lerp(1), _lerp(2), _lerp(3), _lerp(4)
        lpow = max(0.0, min(1.0, _lerp(5)))
        wr, wg, wb, wa = _lerp(6), _lerp(7), _lerp(8), _lerp(9)

        # Depth-reactive Black Mountain dread subtly deepens twilight without hiding the 24h cycle
        if depth >= 10:
            va = min(176.0, va + 22.0)
            vr = min(255.0, vr + 6.0)
            vb = min(255.0, vb + 8.0)
            lpow = min(1.0, lpow + 0.14)
        elif depth >= 5:
            va = min(168.0, va + 12.0)
            vb = min(255.0, vb + 4.0)
            lpow = min(1.0, lpow + 0.07)

        veil_rgba = (
            max(0, min(255, int(round(vr)))),
            max(0, min(255, int(round(vg)))),
            max(0, min(255, int(round(vb)))),
            max(0, min(200, int(round(va)))),
        )
        wash_rgba = (
            max(0, min(255, int(round(wr)))),
            max(0, min(255, int(round(wg)))),
            max(0, min(255, int(round(wb)))),
            max(0, min(64, int(round(wa)))),
        )
        return veil_rgba, lpow, wash_rgba

    def _draw_town_atmospheric_lightmap(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        veil_rgba: tuple[int, int, int, int],
        sky_wash_rgba: tuple[int, int, int, int],
        light_sources: list[tuple[int, int, float, tuple[int, int, int], float, int]],
    ) -> None:
        """Composite continuous 1/4-res twilight veil punched by real light pools + additive 3-zone glows.

        Each light source tuple is `(screen_x, screen_y, radius_px, rgb, punch_strength_01, glow_peak_alpha)`.
        """
        vw, vh = max(8, viewport.width), max(8, viewport.height)
        scale = 4
        lw, lh = max(8, vw // scale), max(8, vh // scale)

        # 1. Continuous 1/4-res alpine twilight / moonlit shadow veil punched cleanly by every live light
        if veil_rgba[3] > 6:
            lm = getattr(self, "_lm_scratch", None)
            if lm is None or lm.get_size() != (lw, lh):
                lm = pygame.Surface((lw, lh), pygame.SRCALPHA)
                self._lm_scratch = lm
            lm.fill(veil_rgba)
            for lx, ly, lrad, _rgb, punch_str, _glow_a in light_sources:
                if punch_str <= 0.02 or lrad <= 4.0:
                    continue
                if lx + lrad < viewport.left or lx - lrad > viewport.right or ly + lrad < viewport.top or ly - lrad > viewport.bottom:
                    continue
                pr = max(6, int(round((lrad * 1.12) / scale)))
                p_alpha = max(16, min(255, int(round(248 * punch_str))))
                punch = self._get_radial_punch(pr, strength=p_alpha)
                lm.blit(
                    punch,
                    (int(round((lx - viewport.left) / scale)) - punch.get_width() // 2,
                     int(round((ly - viewport.top) / scale)) - punch.get_height() // 2),
                    special_flags=pygame.BLEND_RGBA_SUB,
                )
            scaled_lm = getattr(self, "_lm_scaled_scratch", None)
            if scaled_lm is None or scaled_lm.get_size() != (vw, vh):
                scaled_lm = pygame.Surface((vw, vh), pygame.SRCALPHA)
                self._lm_scaled_scratch = scaled_lm
            pygame.transform.smoothscale(lm, (vw, vh), scaled_lm)
            surface.blit(scaled_lm, viewport.topleft)

        # 2. Subtle directional sky tint wash (reused surface — only refilled when color or viewport changes!)
        if sky_wash_rgba[3] > 2:
            wash = getattr(self, "_wash_scratch", None)
            if wash is None or wash.get_size() != (vw, vh) or getattr(self, "_wash_rgba", None) != sky_wash_rgba:
                if wash is None or wash.get_size() != (vw, vh):
                    wash = pygame.Surface((vw, vh), pygame.SRCALPHA)
                    self._wash_scratch = wash
                wash.fill(sky_wash_rgba)
                self._wash_rgba = sky_wash_rgba
            surface.blit(wash, viewport.topleft)

        # 3. Continuous 3-zone blackbody additive firelight / portal light pools (zero stepped rings!)
        for lx, ly, lrad, rgb, _punch_str, glow_a in light_sources:
            if glow_a < 6 or lrad <= 8.0:
                continue
            if lx + lrad < viewport.left or lx - lrad > viewport.right or ly + lrad < viewport.top or ly - lrad > viewport.bottom:
                continue
            glow = self._get_radial_light(rgb, int(round(lrad)), peak_alpha=glow_a)
            surface.blit(
                glow,
                (lx - glow.get_width() // 2, ly - glow.get_height() // 2),
                special_flags=pygame.BLEND_RGB_ADD,
            )

    def _draw_live_town_portal(
        self,
        surface: pygame.Surface,
        cx: int,
        cy: int,
        hovered: bool,
    ) -> pygame.Rect:
        """Render the swirling Quantum Wyrd-purple Town Portal doorway hovering above Fieldenberg's rune dais."""
        from sauengard.gfx.portal_vfx import draw_soft_ember, draw_volumetric_portal_rift

        t = self._time
        ts = self.ts
        hover_bob = math.sin(t * 2.4) * 2.0
        # Doorway proportions: ~76px core oval (~84px with rim flames), cleanly 1.5-2 heads taller than the 65px Male Hero
        rx = max(20, int(round(ts * 0.42)) & ~1)
        ry = max(32, int(round(ts * 0.68)) & ~1)
        py = int(round(cy - ts * 0.38 + hover_bob))

        # Rich Quantum Wyrd-purple ambient light spill across surrounding plaza cobblestones
        light = self._get_radial_light((150, 70, 244), int(ts * 2.35), peak_alpha=68)
        surface.blit(light, (cx - light.get_width() // 2, cy - light.get_height() // 2), special_flags=pygame.BLEND_RGB_ADD)

        # Delicate rising Wyrd-light filaments lifting off the carved granite dais into the base of the hovering rift
        tether_h = max(22, cy - (py + ry) + 26)
        tether_w = rx * 2 + 24
        tsurf = self._portal_tether_surf
        if tsurf is None or tsurf.get_size() != (tether_w, tether_h):
            tsurf = pygame.Surface((tether_w, tether_h), pygame.SRCALPHA)
            self._portal_tether_surf = tsurf
        else:
            tsurf.fill((0, 0, 0, 0))
        tcx = tether_w // 2
        for wi in range(5):
            ph = (t * 0.62 + wi * 0.20) % 1.0
            a_w = int(round(math.sin(ph * math.pi) * 145))
            if a_w <= 8:
                continue
            ang = wi * 1.26 + t * 1.1
            wx0 = tcx + int(round(math.cos(ang) * rx * 0.85))
            wx1 = tcx + int(round(math.cos(ang + 0.55) * rx * 0.35))
            wy_cur = int(round((1.0 - ph) * (tether_h - 6)))
            rgb_w = (248, 214, 146) if wi % 2 == 0 else (204, 142, 255)
            pygame.draw.line(tsurf, (*rgb_w, a_w), (wx0, min(tether_h - 1, wy_cur + 7)), (wx1, max(0, wy_cur - 3)), 1)
            draw_soft_ember(surface, cx - tcx + wx1, cy - tether_h + 6 + max(1, wy_cur - 2), rgb_w, 3, a_w)
        surface.blit(tsurf, (cx - tcx, cy - tether_h + 6), special_flags=pygame.BLEND_RGBA_ADD)

        # Layered painterly volumetric Quantum Wyrd-purple gateway
        return draw_volumetric_portal_rift(
            surface,
            self.assets,
            cx,
            py,
            rx,
            ry,
            t,
            intensity=1.0,
            palette="wyrd",
            hovered=hovered,
            flame_scale=0.96,
            spin_mult=1.0,
        )

    def _draw_street_lantern(
        self,
        surface: pygame.Surface,
        sx: int,
        sy: int,
        *,
        lantern_power: float = 1.0,
        town_lights: list[tuple[int, int, float, tuple[int, int, int], float, int]] | None = None,
    ) -> None:
        """Render a grimdark wrought-iron Fieldenberg street lantern that ignites organically from dusk to dawn."""
        ts = self.ts
        cx = sx + ts // 2
        base_y = sy + ts - 8
        lp = max(0.0, min(1.0, float(lantern_power)))
        flicker = 0.88 + 0.12 * math.sin(self._time * 9.3 + sx * 0.11 + sy * 0.07)

        # Register continuous light pool for the atmospheric lightmap when lit
        if lp > 0.06:
            lrad = ts * (1.85 + 0.18 * flicker) * (0.65 + 0.35 * lp)
            if town_lights is not None:
                town_lights.append((cx + 6, base_y - 16, lrad, (255, 168, 72), 0.92 * lp, int(round(78 * lp * flicker))))
            else:
                light = self._get_radial_light((255, 168, 72), int(round(lrad)), peak_alpha=int(round(78 * lp * flicker)))
                surface.blit(light, (cx - light.get_width() // 2, base_y - light.get_height() // 2 - 12), special_flags=pygame.BLEND_RGB_ADD)

        # Feathered ground contact shadow
        sh = self._get_contact_shadow(30, 12, peak_alpha=144)
        surface.blit(sh, (cx - sh.get_width() // 2, base_y - sh.get_height() // 2))

        # Wrought-iron post, crossbar, and lantern cage
        post_top = base_y - 48
        pygame.draw.line(surface, (30, 32, 36), (cx, base_y), (cx, post_top), 4)
        pygame.draw.line(surface, (62, 66, 74), (cx - 1, base_y - 2), (cx - 1, post_top + 2), 1)
        pygame.draw.rect(surface, (26, 28, 32), (cx - 6, base_y - 4, 12, 5))
        # Curved iron arm
        pygame.draw.line(surface, (36, 38, 44), (cx, post_top + 4), (cx + 10, post_top + 4), 2)
        # Lantern housing & glass (cold smoked pane by day -> blazing amber flame at dusk/night)
        lx, ly = cx + 9, post_top + 7
        pygame.draw.polygon(surface, (32, 34, 40), [(lx - 5, ly), (lx + 5, ly), (lx, ly - 5)])
        lit_col = (255, int(195 * flicker + 35), int(92 * flicker + 20))
        day_col = (72, 78, 86)
        glass_col = (
            int(day_col[0] + (lit_col[0] - day_col[0]) * lp),
            int(day_col[1] + (lit_col[1] - day_col[1]) * lp),
            int(day_col[2] + (lit_col[2] - day_col[2]) * lp),
        )
        pygame.draw.rect(surface, glass_col, (lx - 4, ly, 8, 10))
        pygame.draw.rect(surface, (42, 40, 44), (lx - 4, ly, 8, 10), 1)
        if lp > 0.25:
            pygame.draw.circle(surface, (255, 245, 200), (lx, ly + 5), 2)

    def _draw_brazier(
        self,
        surface: pygame.Surface,
        sx: int,
        sy: int,
        *,
        lantern_power: float = 1.0,
        town_lights: list[tuple[int, int, float, tuple[int, int, int], float, int]] | None = None,
    ) -> None:
        """Render a flickering wrought-iron Fieldenberg plaza fire brazier with embers and warm floor spill."""
        ts = self.ts
        cx = sx + ts // 2
        base_y = sy + ts - 6
        t = self._time
        flick = 0.88 + 0.12 * math.sin(t * 11.4 + sx * 0.13)
        # Brazier burns all day to keep the refugees warm, intensifying visually against dusk/night
        b_pow = 0.45 + 0.55 * max(0.0, min(1.0, float(lantern_power)))

        lrad = ts * (2.35 + 0.18 * flick)
        if town_lights is not None:
            town_lights.append((cx, base_y - 12, lrad, (255, 146, 56), 0.96 * b_pow, int(round(88 * b_pow * flick))))
        else:
            light = self._get_radial_light((255, 146, 56), int(round(lrad)), peak_alpha=int(round(88 * b_pow * flick)))
            surface.blit(light, (cx - light.get_width() // 2, base_y - light.get_height() // 2 - 10), special_flags=pygame.BLEND_RGB_ADD)

        # Feathered ground contact shadow
        sh = self._get_contact_shadow(42, 16, peak_alpha=152)
        surface.blit(sh, (cx - sh.get_width() // 2, base_y - sh.get_height() // 2))

        # Carved stone base & splayed wrought-iron tripod legs
        pygame.draw.ellipse(surface, (48, 46, 44), (cx - 14, base_y - 8, 28, 10))
        pygame.draw.line(surface, (28, 30, 34), (cx - 11, base_y - 4), (cx - 8, base_y - 22), 3)
        pygame.draw.line(surface, (28, 30, 34), (cx + 11, base_y - 4), (cx + 8, base_y - 22), 3)
        pygame.draw.line(surface, (38, 40, 46), (cx, base_y - 2), (cx, base_y - 21), 3)

        # Hammered iron fire-bowl & glowing red-hot coal bed
        bowl_y = base_y - 26
        pygame.draw.ellipse(surface, (30, 32, 36), (cx - 15, bowl_y, 30, 14))
        pygame.draw.ellipse(surface, (68, 64, 60), (cx - 15, bowl_y, 30, 14), 2)
        pygame.draw.ellipse(surface, (186, 56, 20), (cx - 11, bowl_y + 2, 22, 8))
        pygame.draw.ellipse(surface, (246, 132, 34), (cx - 8, bowl_y + 3, 16, 6))

        # Dancing multi-layer flame tongues
        for fi, (ox, h_base, w_base, col) in enumerate((
            (-5, 16, 6, (238, 98, 24)),
            (5, 14, 5, (242, 114, 28)),
            (0, 21, 7, (255, 178, 56)),
            (0, 12, 4, (255, 242, 174)),
        )):
            sway = math.sin(t * (10.5 + fi * 2.1) + fi * 1.4) * 2.4
            fh = int(h_base * (0.86 + 0.22 * math.sin(t * 13.0 + fi * 2.2)))
            pts = [
                (cx + ox - w_base, bowl_y + 5),
                (cx + ox + w_base, bowl_y + 5),
                (int(cx + ox + sway), bowl_y + 5 - fh),
            ]
            pygame.draw.polygon(surface, col, pts)

        # Rising tiny orange embers
        for ei in range(4):
            ph = (t * 0.85 + ei * 0.25) % 1.0
            ex = cx + int(math.sin(t * 4.2 + ei * 2.3) * (6 + ph * 8))
            ey = bowl_y - int(ph * 34)
            ea = int((1.0 - ph) * 220)
            if ea > 20:
                es = pygame.Surface((4, 4), pygame.SRCALPHA)
                pygame.draw.circle(es, (255, 198, 84, ea), (2, 2), 1 if ph > 0.5 else 2)
                surface.blit(es, (ex - 2, ey - 2))

    def _draw_nameplate(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        cx: int,
        top_y: int,
        title: str,
        subtitle: str = "",
        *,
        accent: tuple[int, int, int] = BORDER_GOLD,
        prominent: bool = False,
        avoid_rects: list[pygame.Rect] | None = None,
    ) -> pygame.Rect:
        """Render a crisp, compact carved-brass medieval town nameplate, shifting clear of ravens/actors."""
        tiny = self._get_tiny_font()
        title_font = self.fonts.small if prominent else tiny
        t_surf = title_font.render(title, True, TEXT_BONE if prominent else (228, 214, 184))

        sub_surfs: list[pygame.Surface] = []
        if subtitle:
            # Wrap long hover subtitles to <= 225px so no sign ever balloons across neighboring characters/critters
            max_sub_w = max(210, t_surf.get_width() + 24)
            words = subtitle.split()
            cur = ""
            lines: list[str] = []
            for w in words:
                cand = f"{cur} {w}".strip()
                if cur and tiny.size(cand)[0] > max_sub_w:
                    lines.append(cur)
                    cur = w
                else:
                    cur = cand
            if cur:
                lines.append(cur)
            sub_col = TEXT_MUTED if prominent else (196, 180, 146)
            for ln in lines[:2]:
                sub_surfs.append(tiny.render(ln, True, sub_col))

        pad_x = 8 if prominent else 7
        pad_y = 4 if prominent else 2
        content_w = max([t_surf.get_width()] + [s.get_width() for s in sub_surfs])
        sub_h = sum(s.get_height() + 1 for s in sub_surfs)
        bw = content_w + pad_x * 2
        bh = t_surf.get_height() + (sub_h + 2 if sub_surfs else 0) + pad_y * 2

        def _clamp_box(rx: int, ry: int) -> pygame.Rect:
            cx0 = max(viewport.x + 6, min(viewport.right - bw - 6, rx))
            cy0 = max(viewport.y + 8, min(viewport.bottom - bh - 8, ry))
            return pygame.Rect(cx0, cy0, bw, bh)

        base_rect = _clamp_box(cx - bw // 2, top_y - bh)
        best_rect = base_rect
        if avoid_rects:
            def _overlap_area(r: pygame.Rect) -> int:
                tot = 0
                for ar in avoid_rects:
                    if r.colliderect(ar):
                        inter = r.clip(ar)
                        tot += inter.width * inter.height
                return tot

            if _overlap_area(base_rect) > 0:
                cands: list[tuple[pygame.Rect, int]] = []
                # 1. Strongly prefer shifting cleanly HIGHER above colliding ravens/actors (never drops onto stone face!)
                for ar in avoid_rects:
                    if base_rect.colliderect(ar):
                        cands.append((_clamp_box(base_rect.x, ar.top - bh - 6), 0))
                for dy_up in (18, 34, 52, 72):
                    cands.append((_clamp_box(base_rect.x, base_rect.y - dy_up), 10))
                # 2. Next prefer stepping cleanly to the unobstructed left/right side
                for ar in avoid_rects:
                    if base_rect.colliderect(ar):
                        cands.append((_clamp_box(ar.left - bw - 8, base_rect.y), 40))
                        cands.append((_clamp_box(ar.right + 8, base_rect.y), 40))
                        cands.append((_clamp_box(ar.left - bw - 8, ar.top - bh - 4), 45))
                        cands.append((_clamp_box(ar.right + 8, ar.top - bh - 4), 45))
                # 3. Last resort (when clamped at top viewport edge): tuck cleanly below the entire plinth/actor
                cands.append((_clamp_box(base_rect.x, top_y + 116), 90))
                for ar in avoid_rects:
                    if base_rect.colliderect(ar):
                        cands.append((_clamp_box(base_rect.x, ar.bottom + 8), 110))

                best_score = (_overlap_area(base_rect), 999999, 0)
                for cand, pref_bias in cands:
                    ov = _overlap_area(cand)
                    dist_pen = abs(cand.centerx - base_rect.centerx) + abs(cand.centery - base_rect.centery)
                    sc = (ov, pref_bias, dist_pen)
                    if sc < best_score:
                        best_score = sc
                        best_rect = cand
                        if ov == 0 and pref_bias == 0 and dist_pen <= 64:
                            break

        bx, by = best_rect.x, best_rect.y
        plate = pygame.Surface((bw, bh), pygame.SRCALPHA)
        bg_alpha = 228 if prominent else 160
        border_alpha = 235 if prominent else 148
        pygame.draw.rect(plate, (14, 12, 16, bg_alpha), (0, 0, bw, bh), border_radius=4)
        pygame.draw.rect(plate, (*accent, border_alpha), (0, 0, bw, bh), 2 if prominent else 1, border_radius=4)
        surface.blit(plate, (bx, by))
        surface.blit(t_surf, (bx + (bw - t_surf.get_width()) // 2, by + pad_y))
        if sub_surfs:
            sy_off = by + pad_y + t_surf.get_height() + 2
            for s_surf in sub_surfs:
                surface.blit(s_surf, (bx + (bw - s_surf.get_width()) // 2, sy_off))
                sy_off += s_surf.get_height() + 1
        return best_rect

    @staticmethod
    def _blur_surface(surf: pygame.Surface, radius: int) -> pygame.Surface:
        """Apply a fast C-accelerated blur (downscaled 2-pass box blur for large radii -> <15ms per layer)."""
        r = max(1, int(radius))
        w, h = surf.get_size()
        if hasattr(pygame.transform, "box_blur"):
            if r >= 14 and w >= 128 and h >= 128:
                # 1/4-res 2-pass O(W*H) box blur + smoothscale matches a wide Gaussian blur at ~50x the speed
                dw, dh = max(4, w // 4), max(4, h // 4)
                dr = max(1, int(round(r / 4.0)))
                small = pygame.transform.smoothscale(surf, (dw, dh))
                small = pygame.transform.box_blur(small, dr)
                small = pygame.transform.box_blur(small, max(1, dr // 2))
                return pygame.transform.smoothscale(small, (w, h))
            # Tight radii (e.g. cobble edge mask): 1/2-res 2-pass box blur stays crisp & sub-10ms
            if r >= 5 and w >= 128 and h >= 128:
                dw, dh = max(4, w // 2), max(4, h // 2)
                dr = max(1, int(round(r / 2.0)))
                small = pygame.transform.smoothscale(surf, (dw, dh))
                small = pygame.transform.box_blur(small, dr)
                small = pygame.transform.box_blur(small, max(1, dr // 2))
                return pygame.transform.smoothscale(small, (w, h))
            out = pygame.transform.box_blur(surf, r)
            return pygame.transform.box_blur(out, max(1, r // 2))
        if hasattr(pygame.transform, "gaussian_blur"):
            dw, dh = max(4, w // 4), max(4, h // 4)
            small = pygame.transform.smoothscale(surf, (dw, dh))
            small = pygame.transform.gaussian_blur(small, max(1, r // 4))
            return pygame.transform.smoothscale(small, (w, h))
        scale = max(2, r // 2)
        small = pygame.transform.smoothscale(surf, (max(2, w // scale), max(2, h // scale)))
        return pygame.transform.smoothscale(small, (w, h))

    def _get_ground_canvas(self, town: TownMap) -> pygame.Surface:
        """Pre-bake Fieldenberg's continuous weathered ground once (zero tile-grid lighting seams!).

        Combines:
        1. Seamless alpine moss & pine-needle earth (native 2x2 scale) with subtle organic twilight mottling.
        2. Seamless cobblestones blended through a weathered, irregularly nibbled alpha mask + damp moss collar.
        3. Softly feathered weathered-granite plaza wash for the central square ('s') with zero hard box borders.
        4. Softly feathered pine-canopy perimeter shadow ('#') rolling organically into the clearing.
        """
        ts = self.ts
        key = (town.id, town.width, town.height, ts)
        if self._ground_canvas is not None and self._ground_canvas_key == key:
            return self._ground_canvas

        cw, ch = max(ts, town.width * ts), max(ts, town.height * ts)
        ground = pygame.Surface((cw, ch), pygame.SRCALPHA)

        # 1. Seamless alpine grass/moss base at native 2*ts scale (eliminates small repeating grass squares)
        grass_sz = ts * 2
        grass_tile = self.assets.get_town_tile_scaled("tile_grass", grass_sz)
        for py in range(0, ch, grass_sz):
            for px in range(0, cw, grass_sz):
                ground.blit(grass_tile, (px, py))

        # Subtle large-scale dappled alpine earth variation so wide grass clearings feel hand-painted
        mottle_rng = random.Random(4219)
        mottle = pygame.Surface((cw, ch), pygame.SRCALPHA)
        for _ in range(34):
            mx = mottle_rng.randint(0, cw)
            my = mottle_rng.randint(0, ch)
            rx = mottle_rng.randint(int(ts * 1.1), int(ts * 2.8))
            ry = mottle_rng.randint(int(ts * 0.9), int(ts * 2.2))
            if mottle_rng.random() < 0.62:
                col = (8, 13, 10, mottle_rng.randint(18, 34))
            else:
                col = (168, 178, 166, mottle_rng.randint(8, 15))
            pygame.draw.ellipse(mottle, col, (mx - rx, my - ry, rx * 2, ry * 2))
        mottle = self._blur_surface(mottle, max(12, int(ts * 0.65)))
        ground.blit(mottle, (0, 0))

        # 2. Seamless cobblestone base + feathered weathered-granite wash for central square ('s')
        cobble_tile = self.assets.get_town_tile("tile_cobble")
        cobble_layer = pygame.Surface((cw, ch), pygame.SRCALPHA)
        for py in range(0, ch, ts):
            for px in range(0, cw, ts):
                cobble_layer.blit(cobble_tile, (px, py))

        plaza_wash = pygame.Surface((cw, ch), pygame.SRCALPHA)
        plaza_wash.fill((224, 214, 198, 0))
        plaza_rng = random.Random(9012)
        has_plaza = False
        for ty in range(town.height):
            for tx in range(town.width):
                if town.terrain_at(tx, ty) == "s":
                    has_plaza = True
                    pygame.draw.rect(plaza_wash, (224, 214, 198, 28), (tx * ts, ty * ts, ts, ts))
                    if any(town.terrain_at(tx + dx, ty + dy) != "s" for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0))):
                        cx_p = tx * ts + ts // 2 + plaza_rng.randint(-8, 8)
                        cy_p = ty * ts + ts // 2 + plaza_rng.randint(-8, 8)
                        pygame.draw.circle(plaza_wash, (224, 214, 198, 22), (cx_p, cy_p), int(ts * 0.52))
        if has_plaza:
            plaza_wash = self._blur_surface(plaza_wash, max(14, int(ts * 0.62)))
            cobble_layer.blit(plaza_wash, (0, 0))

        # 3. Weathered, irregularly curved cobble-to-grass alpha mask + damp mossy earth collar
        # Fill mask RGB with 255 everywhere so Gaussian blur softens ONLY alpha without darkening stone rims!
        cobble_mask = pygame.Surface((cw, ch), pygame.SRCALPHA)
        cobble_mask.fill((255, 255, 255, 0))
        moss_rim = pygame.Surface((cw, ch), pygame.SRCALPHA)
        moss_rim.fill((18, 24, 15, 0))
        edge_rng = random.Random(1381)

        def _is_cobble(x: int, y: int) -> bool:
            return town.terrain_at(x, y) in (".", "s")

        for ty in range(town.height):
            for tx in range(town.width):
                x0, y0 = tx * ts, ty * ts
                if _is_cobble(tx, ty):
                    n_c = _is_cobble(tx, ty - 1)
                    s_c = _is_cobble(tx, ty + 1)
                    w_c = _is_cobble(tx - 1, ty)
                    e_c = _is_cobble(tx + 1, ty)

                    # Inset slightly on exposed borders so edges breathe organically instead of locking to grid lines
                    in_l = 0 if w_c else 5
                    in_r = 0 if e_c else 5
                    in_t = 0 if n_c else 5
                    in_b = 0 if s_c else 5
                    pygame.draw.rect(
                        cobble_mask,
                        (255, 255, 255, 255),
                        (x0 + in_l, y0 + in_t, max(4, ts - in_l - in_r), max(4, ts - in_t - in_b)),
                    )

                    # Stamp organic weathered stone projections & moss-creep pockets along every exposed edge
                    for has_nb, side in ((n_c, "n"), (s_c, "s"), (w_c, "w"), (e_c, "e")):
                        if has_nb:
                            continue
                        for si in range(5):
                            frac = (si + 0.5) / 5.0
                            along = int(round(frac * ts)) + edge_rng.randint(-4, 4)
                            jut = edge_rng.randint(-7, 7)
                            rad = edge_rng.randint(7, 13)
                            if side == "n":
                                cx_e, cy_e = x0 + along, y0 + 5 - jut
                                mx_e, my_e = x0 + along, y0 + 2
                            elif side == "s":
                                cx_e, cy_e = x0 + along, y0 + ts - 5 + jut
                                mx_e, my_e = x0 + along, y0 + ts - 2
                            elif side == "w":
                                cx_e, cy_e = x0 + 5 - jut, y0 + along
                                mx_e, my_e = x0 + 2, y0 + along
                            else:
                                cx_e, cy_e = x0 + ts - 5 + jut, y0 + along
                                mx_e, my_e = x0 + ts - 2, y0 + along

                            # Damp mossy earth collar right under the weathered edge
                            pygame.draw.circle(moss_rim, (18, 24, 15, 76), (mx_e, my_e), rad + 5)
                            if edge_rng.random() < 0.64:
                                # Outer cobblestone jutting softly into the grass
                                pygame.draw.circle(cobble_mask, (255, 255, 255, 255), (cx_e, cy_e), rad)
                            else:
                                # Moss/grass pocket creeping naturally into the weathered cobble edge
                                pygame.draw.circle(cobble_mask, (255, 255, 255, 0), (cx_e, cy_e), max(5, rad - 2))

                    # Softly round off outer 90-degree corners so lanes never end in harsh square spikes
                    for c1, c2, vx, vy in (
                        (n_c, w_c, x0, y0),
                        (n_c, e_c, x0 + ts, y0),
                        (s_c, w_c, x0, y0 + ts),
                        (s_c, e_c, x0 + ts, y0 + ts),
                    ):
                        if not c1 and not c2:
                            pygame.draw.circle(cobble_mask, (255, 255, 255, 0), (vx, vy), int(ts * 0.28))
                else:
                    # Gently fillet concave L-corners where two cobblestone paths meet at a right angle
                    n_c = _is_cobble(tx, ty - 1)
                    s_c = _is_cobble(tx, ty + 1)
                    w_c = _is_cobble(tx - 1, ty)
                    e_c = _is_cobble(tx + 1, ty)
                    for c1, c2, vx, vy in (
                        (n_c, w_c, x0, y0),
                        (n_c, e_c, x0 + ts, y0),
                        (s_c, w_c, x0, y0 + ts),
                        (s_c, e_c, x0 + ts, y0 + ts),
                    ):
                        if c1 and c2:
                            pygame.draw.circle(cobble_mask, (255, 255, 255, 255), (vx, vy), int(ts * 0.26))
                            pygame.draw.circle(moss_rim, (18, 24, 15, 62), (vx, vy), int(ts * 0.36))

        moss_rim = self._blur_surface(moss_rim, 9)
        ground.blit(moss_rim, (0, 0))

        cobble_mask = self._blur_surface(cobble_mask, 7)
        cobble_layer.blit(cobble_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        ground.blit(cobble_layer, (0, 0))

        # 4. Feathered evergreen pine-forest perimeter shadow ('#') — completely eliminates dark stairstep boxes!
        forest_shade = pygame.Surface((cw, ch), pygame.SRCALPHA)
        forest_shade.fill((4, 8, 6, 0))
        tree_rng = random.Random(7127)
        has_forest = False
        for ty in range(town.height):
            for tx in range(town.width):
                if town.terrain_at(tx, ty) != "#":
                    continue
                has_forest = True
                x0, y0 = tx * ts, ty * ts
                pygame.draw.rect(forest_shade, (4, 8, 6, 150), (x0, y0, ts, ts))
                # Organic overhanging pine-bough shadow scallops along the treeline edge
                if any(town.terrain_at(tx + dx, ty + dy) != "#" for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0))):
                    for _ in range(2):
                        bx_f = x0 + tree_rng.randint(-8, ts + 8)
                        by_f = y0 + tree_rng.randint(-8, ts + 8)
                        brad = tree_rng.randint(int(ts * 0.42), int(ts * 0.68))
                        pygame.draw.circle(forest_shade, (4, 8, 6, 118), (bx_f, by_f), brad)
        if has_forest:
            forest_shade = self._blur_surface(forest_shade, max(18, int(ts * 0.72)))
            ground.blit(forest_shade, (0, 0))

        self._ground_canvas = ground.convert()
        self._ground_canvas_key = key
        return self._ground_canvas

    def draw(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        *,
        mouse_pos: tuple[int, int] = (-1, -1),
        path_queue: list[tuple[int, int]] | None = None,
        hover_info: tuple[tuple[int, int] | None, str, Any] | None = None,
        hero_aura_fx: dict[str, Any] | None = None,
        show_automap: bool = False,
        suppress_live_portal: bool = False,
    ) -> None:
        """Render the complete 2.5D navigable Town of Fieldenberg inside `viewport`."""
        if engine.player is None:
            return
        town = engine.town
        p = engine.player
        ts = self.ts

        if self._last_town_id != town.id:
            self.snap_to_player(engine)

        prev_clip = surface.get_clip()
        surface.set_clip(viewport)
        surface.fill((12, 15, 14), viewport)

        # 1. Pre-baked continuous weathered ground canvas (seamless grass, weathered cobbles, feathered shadows)
        ground = self._get_ground_canvas(town)
        gx0, gy0 = self.tile_to_screen(viewport, town, 0, 0)
        surface.blit(ground, (gx0, gy0))

        # 1b. Fading snowy-grass bootprints left behind as the hero walks across Fieldenberg's grounds
        for bp in self._bootprints:
            bsx, bsy = self.tile_to_screen(viewport, town, bp["x"], bp["y"])
            if bsx + ts < viewport.x or bsx > viewport.right or bsy + ts < viewport.y or bsy > viewport.bottom:
                continue
            fade = max(0.0, 1.0 - (bp["age"] / max(0.1, bp["ttl"])))
            alpha = int(round(82 * (fade ** 1.25)))
            if alpha <= 4:
                continue
            bcx = bsx + ts // 2
            bcy = bsy + int(ts * 0.72)
            # Paired left/right sole impressions perpendicular to movement direction
            step_x, step_y = bp["dx"], bp["dy"]
            if abs(step_x) > abs(step_y):
                offsets = ((-4, -3), (4, 3))
                pw, ph = 6, 4
            else:
                offsets = ((-4, -3), (4, 2))
                pw, ph = 4, 6
            bs = pygame.Surface((22, 18), pygame.SRCALPHA)
            for ox_b, oy_b in offsets:
                pygame.draw.ellipse(bs, (16, 22, 26, alpha), (11 + ox_b - pw // 2, 9 + oy_b - ph // 2, pw, ph))
            surface.blit(bs, (bcx - 11, bcy - 9))

        # 2. Hand-painted carved granite plaza rune dais around town.portal_tile (ignites when portal is open!)
        from sauengard.gfx.portal_vfx import draw_portal_dais

        ptx, pty = town.portal_tile
        psx, psy = self.tile_to_screen(viewport, town, ptx, pty)
        pcx, pcy = psx + ts // 2, psy + ts // 2
        if viewport.inflate(ts * 4, ts * 4).collidepoint(pcx, pcy):
            draw_portal_dais(
                surface,
                self.assets,
                pcx,
                pcy,
                ts,
                self._time,
                active=bool(p.town_portal_exists),
                intensity=1.0,
                palette="wyrd",
            )

        # 3. Point-and-click walking glides cleanly without drawing a floor breadcrumb dot trail
        _ = path_queue

        # 4. Sample accelerated 24-hour alpine daylight/dusk/night profile & collect all live light pools
        veil_rgba, lantern_power, sky_wash_rgba = self._sample_daylight_profile(p.time_of_day_hours, p.dungeon_level)
        town_lights: list[tuple[int, int, float, tuple[int, int, int], float, int]] = []
        st = p.town_expansion_stage
        ust = p.unlocked_town_stairways
        for b in town.buildings:
            if (
                b.light_rgb is None
                or not b.is_unlocked(ust, town_stage=st)
                or b.is_under_construction(st)
            ):
                continue
            # Forge & Apothecary keep subtle hearth/alchemical light even at noon; Tavern/Cairns blaze at dusk/night
            if b.action == "blacksmith":
                b_pow = 0.42 + 0.58 * lantern_power
            elif b.action == "chemist":
                b_pow = 0.34 + 0.66 * lantern_power
            else:
                b_pow = 0.14 + 0.86 * lantern_power
            if b_pow <= 0.08:
                continue
            lx = b.x + b.w * b.light_offset_tiles[0]
            ly = b.y + b.h * b.light_offset_tiles[1]
            lsx, lsy = self.tile_to_screen(viewport, town, lx, ly)
            flick = 0.90 + 0.10 * math.sin(self._time * 7.2 + b.x * 0.9)
            rad = ts * (2.85 if b.w >= 3 else 1.85) * flick * (0.76 + 0.24 * b_pow)
            town_lights.append((lsx, lsy, rad, b.light_rgb, 0.94 * b_pow, int(round(88 * b_pow * flick))))

        for pr in town.props:
            if not pr.is_unlocked(st) or pr.kind not in ("cottage_slate", "cottage_woodcutter"):
                continue
            if lantern_power <= 0.08:
                continue
            lx = pr.x + pr.w * (0.42 if pr.flip_x else 0.58)
            ly = pr.y + pr.h * 0.88
            lsx, lsy = self.tile_to_screen(viewport, town, lx, ly)
            flick = 0.92 + 0.08 * math.sin(self._time * 5.8 + pr.x * 1.1 + pr.y * 0.7)
            rad = ts * 1.95 * flick * (0.70 + 0.30 * lantern_power)
            town_lights.append((lsx, lsy, rad, (245, 168, 76), 0.86 * lantern_power, int(round(74 * lantern_power * flick))))

        # 5. Y-depth-sorted render queue: Buildings, Props (Cottages, Pines & Lanterns), Portal, NPCs, Wildlife, Allies, Hero
        hover_tile, hover_kind, hover_obj = hover_info if hover_info is not None else (None, "none", None)
        draw_queue: list[tuple[float, int, str, Any]] = []

        for b in town.buildings:
            if not b.is_unlocked(ust, town_stage=st):
                continue
            b_sort = (b.sort_y + 0.16, 6) if b.id == "iron_stash" else (b.sort_y + 0.15, 5)
            draw_queue.append((b_sort[0], b_sort[1], "building", b))
        for pr in town.props:
            if not pr.is_unlocked(st):
                continue
            if pr.kind == "mountain_peak":
                draw_queue.append((float(pr.y) + 0.02, 1, "prop", pr))
            elif pr.kind == "cliff_flank":
                draw_queue.append((float(pr.y) + 0.04, 2, "prop", pr))
            elif pr.kind in ("cottage_slate", "cottage_woodcutter"):
                draw_queue.append((float(pr.y + pr.h - 1) + 0.14, 4, "prop", pr))
            elif pr.kind == "cemetery_gate":
                draw_queue.append((float(pr.y) + 0.26, 4, "prop", pr))
            elif pr.kind in (
                "cemetery_mausoleum",
                "cemetery_sarcophagus",
                "cemetery_obelisk",
                "cemetery_headstones",
                "cemetery_wall",
                "cemetery_wall_corner",
                "cemetery_wall_ruin",
            ):
                draw_queue.append((float(pr.y + pr.h - 1) + 0.12, 4, "prop", pr))
            elif pr.kind == "stone_fence_barrels":
                draw_queue.append((float(pr.y + pr.h - 1) + 0.10, 3, "prop", pr))
            else:
                draw_queue.append((float(pr.y) + 0.08, 3, "prop", pr))
        cel = self._celebration
        cel_npc_ids: set[str] = set()
        cel_critter_ids: set[str] = set()
        if cel is not None:
            for actor in cel["actors"]:
                if actor["state"] in ("rush", "cheer", "return"):
                    if actor.get("npc_id"):
                        cel_npc_ids.add(actor["npc_id"])
                    if actor.get("critter_id"):
                        cel_critter_ids.add(actor["critter_id"])
                    draw_queue.append((float(actor["y"]) + 0.19, 8, "celebrant", actor))
        lucino_npc_obj: TownNPC | None = None
        for npc in town.npcs:
            if not npc.is_unlocked(st) or npc.id in cel_npc_ids:
                continue
            if npc.id == "lucino":
                lucino_npc_obj = npc
                continue  # Lucino stays busy hammering on the anvil INSIDE his open forge alcove!
            draw_queue.append((float(npc.y) + 0.18, 8, "npc", npc))
        critter_depth = max(p.dungeon_level, 10) if cel is not None else p.dungeon_level
        for cr in town.active_critters(critter_depth):
            if cr.id in cel_critter_ids:
                continue
            # Perched ravens sort slightly above the landmark they perch upon (or high overhead when celebrating/shuttling!)
            if cr.id == "cemetery_raven" and cel is None:
                rs = self._cemetery_raven_state
                if rs.get("flying"):
                    tie = 24
                    sort_y = 33.5  # Soars cleanly overhead above cemetery obelisk & headstones
                else:
                    perch_b = self._cemetery_perch_building(town, str(rs.get("perch", "poe")))
                    tie = 19
                    sort_y = (float(perch_b.y + perch_b.h - 1) + 0.30) if perch_b is not None else (float(cr.y) + 0.30)
            else:
                tie = 24 if (cr.kind == "raven" and cel is not None) else (18 if cr.kind == "raven" else 7)
                sort_y = (self.visual_y + 1.5) if (cr.kind == "raven" and cel is not None) else (float(cr.y) + (0.28 if cr.kind == "raven" else 0.14))
            draw_queue.append((sort_y, tie, "critter", cr))
        if p.town_portal_exists:
            draw_queue.append((float(pty) + 0.12, 6, "portal", None))
        for idx, ally in enumerate(p.active_allies()):
            spot = town.ally_spot(ally.id)
            default_pos = [float(spot.x), float(spot.y)] if spot is not None else [float(p.town_x), float(p.town_y)]
            apos = self._ally_visual_pos.get(ally.id, default_pos)
            draw_queue.append((apos[1] + 0.20, 9 + idx, "ally", (ally, apos[0], apos[1])))
        if cel is not None and cel.get("lazarus_active"):
            draw_queue.append((self.visual_y + 1.6, 25, "lazarus_raven", cel))
        if self._poe_toaster is not None:
            draw_queue.append((float(self._poe_toaster["y"]) + 0.21, 16, "poe_toaster", self._poe_toaster))
        draw_queue.append((self.visual_y + 0.22, 20, "player", None))

        draw_queue.sort(key=lambda item: (item[0], item[1]))

        self._building_rects = []
        self._building_hit_targets = []
        self._npc_rects = []
        self._critter_rects = []
        self._ally_rects = []
        self._portal_rect = None
        self._poe_toaster_rect = None
        nameplate_queue: list[tuple[int, int, str, str, tuple[int, int, int], bool, str | None]] = []
        speaker_anchors: dict[str, tuple[int, int, int, int]] = {}  # bark_key -> (mouth_x, mouth_y, head_top_y, facing_sign)

        for _, _, kind, obj in draw_queue:
            if kind == "building":
                b: TownBuilding = obj
                target_w = int(round(b.w * ts * b.render_scale))
                target_h = int(round((b.h + (1.45 if b.w >= 3 else 1.15)) * ts * b.render_scale))
                spr = self.assets.get_town_sprite(b.active_sprite(st), target_w, target_h)
                fx0, fy0 = self.tile_to_screen(viewport, town, b.x, b.y)
                foot_cx = fx0 + (b.w * ts) // 2 + b.render_offset_x_px
                foot_bottom = fy0 + b.h * ts + b.render_offset_y_px
                is_hov = (hover_kind == "building" and hover_obj is b)

                # Feathered grounded foundation shadow
                sh_w = int(max(ts, b.w * ts * 1.12))
                sh_h = int(max(20, b.h * ts * 0.46))
                sh = self._get_contact_shadow(sh_w, sh_h, peak_alpha=156)
                surface.blit(sh, (foot_cx - sh.get_width() // 2, foot_bottom - sh.get_height() + 8))

                if spr is not None:
                    dx = foot_cx - spr.get_width() // 2
                    dy = foot_bottom - spr.get_height()
                    surface.blit(spr, (dx, dy))
                    rect = pygame.Rect(dx, dy, spr.get_width(), spr.get_height())

                    # Lucino hammering live on the iron anvil inside his open forge alcove (never stands idle outside!)
                    if b.action == "blacksmith" and lucino_npc_obj is not None:
                        from sauengard.gfx.town_npc_anim import (
                            render_lucino_hammer_frame,
                            sample_lucino_forge_frame,
                        )

                        h_sheet = self.assets.get_town_sprite_raw("npc_lucino_hammer_4f")
                        if h_sheet is not None:
                            h_frame, h_impact = sample_lucino_forge_frame(self._time)
                            # Lock Lucino directly to Fieldenberg tile/Hero scale (~62px body vs 65px Male Hero)
                            l_h = max(44, int(round(ts * 1.41)))
                            l_spr = render_lucino_hammer_frame(h_sheet, l_h, h_frame)
                            anvil_px = dx + int(round(spr.get_width() * 0.797))
                            anvil_py = dy + int(round(spr.get_height() * 0.737))
                            lx = anvil_px - int(round(l_spr.get_width() * 0.632))
                            ly = anvil_py - int(round(l_spr.get_height() * 0.606))
                            # Grounded shadow beneath Lucino's boots on the forge flagstones
                            l_sh = self._get_contact_shadow(int(l_spr.get_width() * 0.48), int(ts * 0.19), peak_alpha=136)
                            surface.blit(l_sh, (lx + int(l_spr.get_width() * 0.19), ly + l_spr.get_height() - l_sh.get_height() - 1))
                            l_pop = self._enhance_entity_pop(l_spr, lift=1.10, ao_alpha=42)
                            surface.blit(l_pop, (lx - 2, ly - 2))
                            # Crisp white-hot anvil impact flash directly on the strike frame!
                            if h_impact:
                                pygame.draw.circle(surface, (255, 232, 148), (anvil_px, anvil_py), 4)
                                pygame.draw.circle(surface, (255, 168, 62), (anvil_px, anvil_py), 7, 1)
                                town_lights.append((anvil_px, anvil_py, ts * 1.45, (255, 174, 72), 0.72, 68))
                            l_rect = pygame.Rect(lx + 8, ly + 8, max(24, l_spr.get_width() - 16), max(24, l_spr.get_height() - 10))
                            vis_l = l_rect.clip(viewport)
                            if vis_l.width > 0 and vis_l.height > 0:
                                self._npc_rects.append((vis_l, lucino_npc_obj))
                            mouth_x = lx + int(l_spr.get_width() * 0.48)
                            mouth_y = ly + int(l_spr.get_height() * 0.30)
                            speaker_anchors["lucino"] = (mouth_x, mouth_y, ly + int(l_spr.get_height() * 0.16), 1)
                            if hover_kind == "npc" and hover_obj is lucino_npc_obj:
                                nameplate_queue.append((
                                    mouth_x,
                                    ly + int(l_spr.get_height() * 0.12),
                                    lucino_npc_obj.name,
                                    lucino_npc_obj.title,
                                    lucino_npc_obj.accent_rgb,
                                    True,
                                    "lucino",
                                ))

                    # Cached chimney woodsmoke / forge embers (zero per-frame Surface allocations!)
                    if b.chimney_offset_tiles is not None:
                        ch_x = dx + int(spr.get_width() * b.chimney_offset_tiles[0])
                        ch_y = dy + int(spr.get_height() * b.chimney_offset_tiles[1])
                        is_forge = (b.action == "blacksmith")
                        smoke_cache = getattr(self, "_smoke_puff_cache", None)
                        if smoke_cache is None:
                            smoke_cache = {}
                            self._smoke_puff_cache = smoke_cache
                        for puff in range(4):
                            phase = (self._time * 0.55 + puff * 0.25) % 1.0
                            px_s = ch_x + int(math.sin(self._time * 1.6 + puff * 2.1) * 8 * phase) + int(phase * 10)
                            py_s = ch_y - int(phase * 46)
                            prad = int(5 + phase * 11)
                            palpha = max(4, (int((1.0 - phase) * 62) // 4) * 4)
                            skey = (prad, palpha)
                            ps = smoke_cache.get(skey)
                            if ps is None:
                                if len(smoke_cache) >= 192:
                                    smoke_cache.clear()
                                ps = pygame.Surface((prad * 2 + 2, prad * 2 + 2), pygame.SRCALPHA)
                                pygame.draw.circle(ps, (130, 134, 146, palpha), (prad + 1, prad + 1), prad)
                                smoke_cache[skey] = ps
                            surface.blit(ps, (px_s - prad, py_s - prad))
                            if is_forge and puff % 2 == 0:
                                ex = ch_x + int(math.cos(self._time * 4.5 + puff) * 14 * phase)
                                ey = ch_y - int(phase * 38)
                                pygame.draw.circle(surface, (255, 178, 72), (ex, ey), 2)
                    # Depth-reactive Wyrd mist curling softly out from beneath the Black Mountain Crypt (Depth 5+ / 10+)
                    if b.action == "dungeon" and p.dungeon_level >= 5:
                        wyrd_tier = 2 if p.dungeon_level >= 10 else 1
                        wisp_count = 6 if wyrd_tier == 2 else 4
                        for wi in range(wisp_count):
                            ph = (self._time * 0.30 + wi / float(wisp_count)) % 1.0
                            wx_p = foot_cx + int(math.sin(self._time * 1.3 + wi * 1.9) * (20 + ph * 26))
                            wy_p = foot_bottom - 18 + int(ph * 46)
                            wrad = int(18 + ph * (24 if wyrd_tier == 2 else 16))
                            base_a = math.sin(ph * math.pi) * (28 if wyrd_tier == 2 else 18)
                            rgb = (112, 214, 168) if (wi % 2 == 0) else (146, 98, 224)
                            ws = pygame.Surface((wrad * 2 + 4, wrad + 6), pygame.SRCALPHA)
                            for layer in range(4, 0, -1):
                                lf = layer / 4.0
                                lw = max(4, int(wrad * 2 * lf))
                                lh = max(3, int(wrad * lf))
                                la = max(1, int(base_a * (1.15 - lf * 0.72)))
                                pygame.draw.ellipse(
                                    ws, (*rgb, la), ((ws.get_width() - lw) // 2, (ws.get_height() - lh) // 2, lw, lh)
                                )
                            surface.blit(ws, (wx_p - ws.get_width() // 2, wy_p - ws.get_height() // 2))
                    # Evolving Memorial Cairn boss trophy rune glints, overnight Crimson Ghost skull etching, & bounty-ready beacon
                    if b.action == "cairn":
                        if int(p.crimson_ghost_stage) >= 3:
                            # Exact 3D Crimson Ghost skull relief chiseled overnight onto the upright granite monolith
                            sk_w = max(14, int(round(spr.get_width() * 0.165)))
                            sk_spr = self.assets.get_town_sprite("cairn_crimson_skull_relief", sk_w, sk_w)
                            if sk_spr is not None:
                                sk_cx = dx + int(round(spr.get_width() * 0.725))
                                sk_cy = dy + int(round(spr.get_height() * 0.605))
                                sk_copy = sk_spr.copy()
                                sk_copy.set_alpha(214)
                                surface.blit(sk_copy, (sk_cx - sk_copy.get_width() // 2, sk_cy - sk_copy.get_height() // 2))
                                # Subtle, slow-breathing crimson ember glints tucked deep inside the carved eye sockets
                                eye_pulse = 0.50 + 0.50 * math.sin(self._time * 1.9)
                                eye_dx = max(2, int(round(sk_copy.get_width() * 0.17)))
                                eye_y = sk_cy - max(1, int(round(sk_copy.get_height() * 0.06)))
                                eye_surf = pygame.Surface((10, 10), pygame.SRCALPHA)
                                pygame.draw.circle(eye_surf, (224, 38, 52, int(68 * eye_pulse)), (5, 5), 4)
                                pygame.draw.circle(eye_surf, (255, 112, 124, int(145 * eye_pulse)), (5, 5), 1)
                                surface.blit(eye_surf, (sk_cx - eye_dx - 5, eye_y - 5))
                                surface.blit(eye_surf, (sk_cx + eye_dx - 5, eye_y - 5))
                        trophy_n = len(engine.carved_boss_trophies())
                        if trophy_n > 0:
                            show_n = min(6, trophy_n)
                            intensity = min(1.0, 0.55 + 0.09 * trophy_n)
                            for ti in range(show_n):
                                frac = (ti + 0.5) / float(show_n)
                                gx = foot_cx - 26 + int(frac * 52)
                                gy = foot_bottom - 14 + int(math.sin(frac * math.pi) * 6)
                                pulse = 0.72 + 0.28 * math.sin(self._time * 3.1 + ti * 1.15)
                                col = (232, 198, 112) if (ti % 2 == 0) else (132, 224, 178)
                                gr = int(round((5 + min(3, trophy_n // 2)) * pulse))
                                gs = pygame.Surface((gr * 2 + 4, gr * 2 + 4), pygame.SRCALPHA)
                                pygame.draw.circle(
                                    gs, (*col, int(92 * intensity * pulse)), (gr + 2, gr + 2), gr
                                )
                                pygame.draw.circle(
                                    gs, (255, 244, 210, int(195 * pulse)), (gr + 2, gr + 2), max(2, gr // 3)
                                )
                                surface.blit(gs, (gx - gr - 2, gy - gr - 2))
                        ab = p.active_bounty if isinstance(p.active_bounty, dict) else None
                        if ab is not None and int(ab.get("progress", 0)) >= max(1, int(ab.get("count", 1))):
                            bpulse = 0.75 + 0.25 * math.sin(self._time * 5.2)
                            bx_g = foot_cx - 8
                            by_g = dy + int(spr.get_height() * 0.22) + int(math.sin(self._time * 3.8) * 2)
                            bs = pygame.Surface((26, 26), pygame.SRCALPHA)
                            pygame.draw.circle(bs, (248, 206, 86, int(155 * bpulse)), (13, 13), 11)
                            pygame.draw.circle(bs, (255, 246, 202, int(235 * bpulse)), (13, 13), 5)
                            surface.blit(bs, (bx_g - 13, by_g - 13))
                    # Village Well: slow concentric dark-water ripples & subtle cold moonlit reflection
                    if b.action == "well":
                        wcx = dx + int(spr.get_width() * 0.50)
                        wcy = dy + int(spr.get_height() * 0.62)
                        near_well = math.hypot(self.visual_x - (b.x + 0.5), self.visual_y - (b.y + 0.5)) <= 3.5
                        speed = 0.55 if near_well else 0.34
                        max_rx = max(10, int(spr.get_width() * 0.24))
                        max_ry = max(5, int(spr.get_height() * 0.11))
                        wsurf = pygame.Surface((max_rx * 2 + 8, max_ry * 2 + 8), pygame.SRCALPHA)
                        wcx_l, wcy_l = max_rx + 4, max_ry + 4
                        # Subtle cold moonlit water sheen inside the dark well opening
                        sh_a = int(round((28 if near_well else 18) * (0.75 + 0.25 * math.sin(self._time * 2.1))))
                        pygame.draw.ellipse(
                            wsurf,
                            (132, 166, 194, sh_a),
                            (wcx_l - max_rx // 2, wcy_l - max_ry // 2, max_rx, max_ry),
                        )
                        for ri in range(2):
                            ru = (self._time * speed + ri * 0.50) % 1.0
                            rxi = max(3, int(round(max_rx * (0.20 + 0.80 * ru))))
                            ryi = max(2, int(round(max_ry * (0.20 + 0.80 * ru))))
                            ra = int(round((115 if near_well else 72) * math.sin(ru * math.pi) * (1.0 - ru * 0.35)))
                            if ra > 4:
                                pygame.draw.ellipse(
                                    wsurf,
                                    (154, 188, 214, ra),
                                    (wcx_l - rxi, wcy_l - ryi, rxi * 2, ryi * 2),
                                    1,
                                )
                        surface.blit(wsurf, (wcx - wcx_l, wcy - wcy_l))
                    # Roadside Tinbar Bell Shrine flickering votive candles & bronze bell sound-wave rings
                    if b.action == "shrine":
                        for ci, (cu, cv) in enumerate(((0.24, 0.78), (0.56, 0.85))):
                            cx_c = dx + int(spr.get_width() * cu)
                            cy_c = dy + int(spr.get_height() * cv)
                            cf = 0.80 + 0.20 * math.sin(self._time * 9.5 + ci * 2.4)
                            cs = pygame.Surface((22, 22), pygame.SRCALPHA)
                            pygame.draw.circle(cs, (255, 196, 92, int(105 * cf)), (11, 11), int(9 * cf))
                            pygame.draw.circle(cs, (255, 244, 205, int(215 * cf)), (11, 11), 3)
                            surface.blit(cs, (cx_c - 11, cy_c - 11))
                        if self._bell_ring_timer > 0.0:
                            bell_cx = dx + int(spr.get_width() * 0.45)
                            bell_cy = dy + int(spr.get_height() * 0.36)
                            u = 1.0 - (self._bell_ring_timer / 2.6)
                            for ring_i in range(2):
                                ru = u - ring_i * 0.22
                                if 0.0 < ru < 1.0:
                                    rr = int(14 + ru * (ts * 2.15))
                                    ra = int(max(0.0, (1.0 - ru) ** 1.3) * 185)
                                    rs = pygame.Surface((rr * 2 + 8, rr * 2 + 8), pygame.SRCALPHA)
                                    pygame.draw.circle(rs, (176, 224, 192, ra), (rr + 4, rr + 4), rr, 2)
                                    pygame.draw.circle(
                                        rs, (238, 210, 132, int(ra * 0.65)), (rr + 4, rr + 4), max(2, rr - 4), 1
                                    )
                                    surface.blit(rs, (bell_cx - rr - 4, bell_cy - rr - 4))
                else:
                    rect = pygame.Rect(fx0, fy0, b.w * ts, b.h * ts)
                    pygame.draw.rect(surface, (52, 42, 36), rect, border_radius=6)
                    pygame.draw.rect(surface, b.accent_rgb, rect, 2, border_radius=6)

                vis_rect = rect.clip(viewport)
                if vis_rect.width > 0 and vis_rect.height > 0:
                    self._building_rects.append((vis_rect, b))
                    self._building_hit_targets.append((vis_rect, rect, spr, b))
                # Anchor building sign neatly across the upper gable so tall chimneys never push signs over neighbors,
                # and skip persistent tags when the building has scrolled mostly off-screen.
                if b.w >= 3:
                    tag_y = rect.y + int(rect.height * 0.28)
                else:
                    tag_y = rect.y + 4
                tag_visible = (
                    viewport.x + 24 <= foot_cx <= viewport.right - 24
                    and viewport.y + 18 <= tag_y <= viewport.bottom - 10
                )
                cairn_bounty_ready = (
                    b.action == "cairn"
                    and isinstance(p.active_bounty, dict)
                    and int(p.active_bounty.get("progress", 0)) >= max(1, int(p.active_bounty.get("count", 1)))
                )
                is_expansion_bldg = (b.id == "curio_cart") or (
                    b.id == "forge_annex" and b.is_under_construction(st)
                )
                is_side_stairway = b.action.startswith("side_stairway:")
                pt_active = self._poe_toaster
                toaster_near_monument = (
                    pt_active is not None
                    and math.hypot(float(pt_active["x"]) - float(b.x), float(pt_active["y"]) - float(b.y)) <= 3.8
                )
                is_poet_epitaph_nearby = (
                    b.id in ("cemetery_morrison_slab", "cemetery_poe_monument")
                    and tag_visible
                    and not toaster_near_monument
                    and math.hypot(self.visual_x - float(b.x), self.visual_y - float(b.y)) <= 2.35
                )
                if (
                    is_hov
                    or ((b.w >= 3 or is_expansion_bldg or is_side_stairway) and tag_visible)
                    or (cairn_bounty_ready and tag_visible)
                    or is_poet_epitaph_nearby
                ):
                    active_title = b.active_name(st)
                    active_sub = b.active_subtitle(st)
                    if is_side_stairway:
                        lvl_num = b.action.split(":", 1)[1]
                        lbl_title = "Cliffside Stairs"
                        lbl_sub = (
                            f"Down to Level {lvl_num} — Click to descend"
                            if is_hov
                            else f"Down to Level {lvl_num}"
                        )
                    elif b.id == "cemetery_morrison_slab":
                        lbl_title = active_title
                        lbl_sub = active_sub if is_hov else ""
                    elif b.id == "cemetery_poe_monument":
                        # Show the face the player is closest to: South/front vs North/reverse
                        facing_reverse = (self.visual_y < float(b.y))
                        lbl_title = (
                            "Jam parce sepulto"
                            if facing_reverse
                            else "Hic Tandem Felicis Conduntur Reliquae"
                        )
                        has_offering = bool(getattr(p, "poe_offering_ready", False))
                        if has_offering:
                            lbl_sub = (
                                "Cognac & three crimson roses — Click to claim boon"
                                if is_hov
                                else "Cognac & three crimson roses"
                            )
                        else:
                            lbl_sub = active_sub if is_hov else ""
                    else:
                        lbl_title = (
                            f"{active_title} — Bounty Ready!"
                            if cairn_bounty_ready
                            else active_title
                        )
                        lbl_sub = (
                            "Click to claim your bounty reward"
                            if (cairn_bounty_ready and is_hov)
                            else (active_sub if is_hov else "")
                        )
                    lbl_acc = (92, 224, 138) if cairn_bounty_ready else (
                        (236, 178, 86) if (b.id == "cemetery_poe_monument" and bool(getattr(p, "poe_offering_ready", False))) else b.accent_rgb
                    )
                    # Keep poet epitaph tag cleanly above any raven perched atop the crest/bust
                    rs_ep = self._cemetery_raven_state
                    raven_here = (
                        not rs_ep.get("flying")
                        and (
                            (b.id == "cemetery_poe_monument" and rs_ep.get("perch") == "poe")
                            or (b.id == "cemetery_morrison_slab" and rs_ep.get("perch") == "morrison")
                        )
                    )
                    if b.id in ("cemetery_morrison_slab", "cemetery_poe_monument"):
                        sub_extra = 18 if lbl_sub else 0
                        lbl_y = (dy - 46 - sub_extra) if raven_here else (dy - 14 - sub_extra)
                    else:
                        lbl_y = tag_y
                    nameplate_queue.append((
                        foot_cx,
                        lbl_y,
                        lbl_title,
                        lbl_sub,
                        lbl_acc,
                        is_hov,
                        None,
                    ))
                # Render the Poe Toaster's cognac bottle & three crimson roses right at the foot of Poe's monument
                if b.id == "cemetery_poe_monument" and bool(getattr(p, "poe_offering_ready", False)):
                    off_w = max(24, int(round(ts * 0.72)))
                    off_h = max(24, int(round(ts * 0.72)))
                    off_spr = self.assets.get_town_sprite("prop_poe_offering", off_w, off_h)
                    if off_spr is not None:
                        ox_p = foot_cx - off_spr.get_width() // 2 - 4
                        oy_p = foot_bottom - off_spr.get_height() + 4
                        osh = self._get_contact_shadow(int(off_spr.get_width() * 0.88), max(6, int(off_spr.get_height() * 0.28)), peak_alpha=118)
                        surface.blit(osh, (ox_p + (off_spr.get_width() - osh.get_width()) // 2, oy_p + off_spr.get_height() - osh.get_height() + 2))
                        surface.blit(off_spr, (ox_p, oy_p))
                        # Subtle pulsing moonlight-amber glint on the cognac & crimson petals (zero per-frame alloc)
                        gp = 0.70 + 0.30 * math.sin(self._time * 2.8)
                        town_lights.append((ox_p + off_spr.get_width() // 2, oy_p + off_spr.get_height() // 2, ts * 1.15, (232, 146, 86), 0.44 * gp, 48))
                        off_rect = pygame.Rect(ox_p - 4, oy_p - 4, off_spr.get_width() + 8, off_spr.get_height() + 8)
                        vis_off = off_rect.clip(viewport)
                        if vis_off.width > 0 and vis_off.height > 0:
                            self._building_hit_targets.append((vis_off, off_rect, None, b))

            elif kind == "prop":
                pr = obj
                psx_p, psy_p = self.tile_to_screen(viewport, town, pr.x, pr.y)
                if pr.kind == "lantern":
                    self._draw_street_lantern(surface, psx_p, psy_p, lantern_power=lantern_power, town_lights=town_lights)
                elif pr.kind == "brazier":
                    self._draw_brazier(surface, psx_p, psy_p, lantern_power=lantern_power, town_lights=town_lights)
                elif pr.kind == "mountain_peak":
                    mw = int(round(ts * 6.4 * pr.scale))
                    mh = int(round(ts * 3.8 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_mountain_peak", mw, mh, flip_x=pr.flip_x)
                    if spr is not None:
                        dx = psx_p + (ts - spr.get_width()) // 2
                        dy = psy_p + int(ts * 2.15) - spr.get_height()
                        surface.blit(spr, (dx, dy))
                elif pr.kind == "cliff_flank":
                    cw = int(round(ts * 4.2 * pr.scale))
                    ch = int(round(ts * 3.1 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_cliff_flank", cw, ch, flip_x=pr.flip_x)
                    if spr is not None:
                        sh = pygame.Surface((int(spr.get_width() * 0.90), int(ts * 0.65)), pygame.SRCALPHA)
                        pygame.draw.ellipse(sh, (4, 5, 6, 132), (0, 0, sh.get_width(), sh.get_height()))
                        dx = psx_p + (ts - spr.get_width()) // 2
                        dy = psy_p + ts - spr.get_height() + 18
                        surface.blit(sh, (dx + (spr.get_width() - sh.get_width()) // 2, psy_p + ts - sh.get_height() + 16))
                        surface.blit(spr, (dx, dy))
                elif pr.kind == "pine":
                    tw = int(round(ts * 1.95 * pr.scale))
                    th = int(round(ts * 3.10 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_pine", tw, th)
                    if spr is not None:
                        sw, sh_px = spr.get_size()
                        base_x = psx_p + (ts - sw) // 2
                        base_y = psy_p + ts - sh_px + 8
                        sh = pygame.Surface((int(ts * 1.25), int(ts * 0.36)), pygame.SRCALPHA)
                        pygame.draw.ellipse(sh, (4, 6, 6, 130), (0, 0, sh.get_width(), sh.get_height()))
                        surface.blit(sh, (psx_p + (ts - sh.get_width()) // 2, psy_p + ts - sh.get_height() + 4))

                        # Keep the trunk & gnarled roots (bottom ~28%) 100% locked to the ground;
                        # sway ONLY the foliage canopy progressively from where the lowest limbs start up to the spire!
                        limb_y = int(sh_px * 0.72)
                        surface.blit(spr, (base_x, base_y + limb_y), area=pygame.Rect(0, limb_y, sw, sh_px - limb_y))

                        sway_amp = math.sin(self._time * 1.35 + pr.x * 0.7 + pr.y * 0.4) * 2.6
                        bands = 10
                        for bi in range(bands):
                            y0 = (limb_y * bi) // bands
                            y1 = (limb_y * (bi + 1)) // bands
                            bh_s = y1 - y0
                            if bh_s <= 0:
                                continue
                            # 0.0 right at the lowest limbs -> 1.0 at the treetop spire
                            height_frac = 1.0 - ((y0 + y1) * 0.5 / max(1.0, float(limb_y)))
                            band_dx = int(round(sway_amp * (height_frac ** 1.45)))
                            surface.blit(spr, (base_x + band_dx, base_y + y0), area=pygame.Rect(0, y0, sw, bh_s))
                elif pr.kind in ("cottage_slate", "cottage_woodcutter"):
                    sprite_key = "prop_cottage_slate" if pr.kind == "cottage_slate" else "prop_cottage_woodcutter"
                    target_w = int(round(pr.w * ts * 1.18 * pr.scale))
                    target_h = int(round((pr.h + 1.35) * ts * pr.scale))
                    spr = self.assets.get_town_sprite(sprite_key, target_w, target_h, flip_x=pr.flip_x)
                    foot_cx = psx_p + (pr.w * ts) // 2
                    foot_bottom = psy_p + pr.h * ts + 10
                    sh_w = int(max(ts, pr.w * ts * 1.04))
                    sh_h = int(max(18, pr.h * ts * 0.42))
                    sh = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
                    pygame.draw.ellipse(sh, (4, 4, 8, 134), (0, 0, sh_w, sh_h))
                    surface.blit(sh, (foot_cx - sh_w // 2, foot_bottom - sh_h + 4))
                    if spr is not None:
                        dx = foot_cx - spr.get_width() // 2
                        dy = foot_bottom - spr.get_height()
                        surface.blit(spr, (dx, dy))
                        # Gentle hearth chimney woodsmoke drifting into the alpine breeze
                        ch_x = dx + int(spr.get_width() * (0.68 if pr.flip_x else 0.32))
                        ch_y = dy + int(spr.get_height() * 0.12)
                        for puff in range(3):
                            phase = (self._time * 0.45 + puff * 0.33 + pr.x * 0.17) % 1.0
                            px_s = ch_x + int(math.sin(self._time * 1.3 + puff * 2.0) * 6 * phase) + int(phase * 9)
                            py_s = ch_y - int(phase * 38)
                            prad = int(4 + phase * 9)
                            palpha = int((1.0 - phase) * 50)
                            ps = pygame.Surface((prad * 2 + 2, prad * 2 + 2), pygame.SRCALPHA)
                            pygame.draw.circle(ps, (132, 136, 146, palpha), (prad + 1, prad + 1), prad)
                            surface.blit(ps, (px_s - prad, py_s - prad))
                elif pr.kind == "signpost":
                    sw = int(round(ts * 1.08 * pr.scale))
                    sh_px = int(round(ts * 1.88 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_signpost", sw, sh_px, flip_x=pr.flip_x)
                    if spr is not None:
                        sh = pygame.Surface((int(ts * 0.72), int(ts * 0.24)), pygame.SRCALPHA)
                        pygame.draw.ellipse(sh, (5, 5, 8, 128), (0, 0, sh.get_width(), sh.get_height()))
                        surface.blit(sh, (psx_p + (ts - sh.get_width()) // 2, psy_p + ts - sh.get_height() + 2))
                        dx = psx_p + (ts - spr.get_width()) // 2
                        dy = psy_p + ts - spr.get_height() + 6
                        surface.blit(spr, (dx, dy))
                elif pr.kind == "stone_fence_barrels":
                    fw = int(round(pr.w * ts * 1.12 * pr.scale))
                    fh = int(round(ts * 1.24 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_stone_fence_barrels", fw, fh, flip_x=pr.flip_x)
                    if spr is not None:
                        foot_cx = psx_p + (pr.w * ts) // 2
                        foot_bottom = psy_p + pr.h * ts + 6
                        sh_w = int(pr.w * ts * 0.98)
                        sh_h = int(ts * 0.34)
                        sh = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
                        pygame.draw.ellipse(sh, (5, 5, 8, 124), (0, 0, sh_w, sh_h))
                        surface.blit(sh, (foot_cx - sh_w // 2, foot_bottom - sh_h + 2))
                        surface.blit(spr, (foot_cx - spr.get_width() // 2, foot_bottom - spr.get_height()))
                elif pr.kind == "cemetery_gate":
                    gw = int(round(pr.w * ts * 1.16 * pr.scale))
                    gh = int(round(ts * 2.95 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_cemetery_gate", gw, gh, flip_x=pr.flip_x)
                    if spr is not None:
                        # The sprite's open archway sits at u=0.507 (dead center) while its tall stone pillars
                        # sit at u=0.276 and u=0.713, aligning cleanly with blocked (8, 25) and (10, 25)
                        # around the walkable archway tile (9, 25) and sealing flush against both flanking walls.
                        foot_cx = psx_p + (pr.w * ts) // 2
                        foot_bottom = psy_p + pr.h * ts + 10
                        surface.blit(spr, (foot_cx - spr.get_width() // 2, foot_bottom - spr.get_height()))
                elif pr.kind == "cemetery_wall":
                    ww = int(round(max(ts * 1.25, pr.w * ts * 0.96) * pr.scale))
                    wh = int(round(ts * 1.95 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_cemetery_wall", ww, wh, flip_x=pr.flip_x)
                    if spr is not None:
                        foot_cx = psx_p + (pr.w * ts) // 2
                        foot_bottom = psy_p + pr.h * ts + 8
                        sh = self._get_contact_shadow(int(max(ts * 0.9, pr.w * ts * 0.90)), int(ts * 0.30), peak_alpha=118)
                        surface.blit(sh, (foot_cx - sh.get_width() // 2, foot_bottom - sh.get_height() + 2))
                        surface.blit(spr, (foot_cx - spr.get_width() // 2, foot_bottom - spr.get_height()))
                elif pr.kind == "cemetery_wall_corner":
                    cw_w = int(round(max(ts * 1.65, pr.w * ts * 1.24) * pr.scale))
                    cw_h = int(round(ts * 2.15 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_cemetery_wall_corner", cw_w, cw_h, flip_x=pr.flip_x)
                    if spr is not None:
                        foot_cx = psx_p + (pr.w * ts) // 2
                        foot_bottom = psy_p + pr.h * ts + 10
                        sh = self._get_contact_shadow(int(pr.w * ts * 1.04), int(ts * 0.42), peak_alpha=122)
                        surface.blit(sh, (foot_cx - sh.get_width() // 2, foot_bottom - sh.get_height() + 3))
                        surface.blit(spr, (foot_cx - spr.get_width() // 2, foot_bottom - spr.get_height()))
                elif pr.kind == "cemetery_wall_ruin":
                    rw_w = int(round(max(ts * 1.35, pr.w * ts * 1.14) * pr.scale))
                    rw_h = int(round(ts * 1.95 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_cemetery_wall_ruin", rw_w, rw_h, flip_x=pr.flip_x)
                    if spr is not None:
                        foot_cx = psx_p + (pr.w * ts) // 2
                        foot_bottom = psy_p + pr.h * ts + 8
                        sh = self._get_contact_shadow(int(max(ts * 0.9, pr.w * ts * 0.92)), int(ts * 0.30), peak_alpha=114)
                        surface.blit(sh, (foot_cx - sh.get_width() // 2, foot_bottom - sh.get_height() + 2))
                        surface.blit(spr, (foot_cx - spr.get_width() // 2, foot_bottom - spr.get_height()))
                elif pr.kind == "cemetery_mausoleum":
                    mw = int(round(pr.w * ts * 1.22 * pr.scale))
                    mh = int(round((pr.h + 1.15) * ts * pr.scale))
                    spr = self.assets.get_town_sprite("prop_cemetery_mausoleum", mw, mh, flip_x=pr.flip_x)
                    if spr is not None:
                        foot_cx = psx_p + (pr.w * ts) // 2
                        foot_bottom = psy_p + pr.h * ts + 10
                        sh = self._get_contact_shadow(int(pr.w * ts * 1.06), int(pr.h * ts * 0.44), peak_alpha=142)
                        surface.blit(sh, (foot_cx - sh.get_width() // 2, foot_bottom - sh.get_height() + 4))
                        surface.blit(spr, (foot_cx - spr.get_width() // 2, foot_bottom - spr.get_height()))
                elif pr.kind == "cemetery_sarcophagus":
                    sw = int(round(pr.w * ts * 1.12 * pr.scale))
                    sh_p = int(round(ts * 2.10 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_cemetery_sarcophagus", sw, sh_p, flip_x=pr.flip_x)
                    if spr is not None:
                        foot_cx = psx_p + (pr.w * ts) // 2
                        foot_bottom = psy_p + pr.h * ts + 8
                        sh = self._get_contact_shadow(int(pr.w * ts * 1.02), int(ts * 0.42), peak_alpha=136)
                        surface.blit(sh, (foot_cx - sh.get_width() // 2, foot_bottom - sh.get_height() + 4))
                        surface.blit(spr, (foot_cx - spr.get_width() // 2, foot_bottom - spr.get_height()))
                elif pr.kind == "cemetery_obelisk":
                    ow = int(round(ts * 1.38 * pr.scale))
                    oh = int(round(ts * 2.45 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_cemetery_obelisk", ow, oh, flip_x=pr.flip_x)
                    if spr is not None:
                        foot_cx = psx_p + (pr.w * ts) // 2
                        foot_bottom = psy_p + pr.h * ts + 8
                        sh = self._get_contact_shadow(int(ts * 1.08), int(ts * 0.36), peak_alpha=134)
                        surface.blit(sh, (foot_cx - sh.get_width() // 2, foot_bottom - sh.get_height() + 4))
                        surface.blit(spr, (foot_cx - spr.get_width() // 2, foot_bottom - spr.get_height()))
                elif pr.kind in (
                    "cemetery_headstones",
                    "cemetery_headstone_urn",
                    "cemetery_headstone_gothic",
                    "cemetery_headstone_twin",
                    "cemetery_headstone_chest",
                ):
                    if pr.kind == "cemetery_headstone_chest":
                        hw = int(round(ts * 1.48 * pr.scale))
                        hh = int(round(ts * 1.24 * pr.scale))
                        sh_w_fac = 1.12
                    elif pr.kind == "cemetery_headstone_twin":
                        hw = int(round(ts * 1.38 * pr.scale))
                        hh = int(round(ts * 1.34 * pr.scale))
                        sh_w_fac = 1.06
                    elif pr.kind == "cemetery_headstone_urn":
                        hw = int(round(ts * 1.26 * pr.scale))
                        hh = int(round(ts * 1.82 * pr.scale))
                        sh_w_fac = 0.98
                    elif pr.kind == "cemetery_headstone_gothic":
                        hw = int(round(ts * 1.22 * pr.scale))
                        hh = int(round(ts * 1.78 * pr.scale))
                        sh_w_fac = 0.96
                    else:
                        hw = int(round(ts * 1.24 * pr.scale))
                        hh = int(round(ts * 1.65 * pr.scale))
                        sh_w_fac = 0.96
                    spr = self.assets.get_town_sprite(f"prop_{pr.kind}", hw, hh, flip_x=pr.flip_x)
                    if spr is not None:
                        foot_cx = psx_p + (pr.w * ts) // 2
                        foot_bottom = psy_p + pr.h * ts + 6
                        sh = self._get_contact_shadow(int(ts * sh_w_fac), int(ts * 0.34), peak_alpha=126)
                        surface.blit(sh, (foot_cx - sh.get_width() // 2, foot_bottom - sh.get_height() + 3))
                        surface.blit(spr, (foot_cx - spr.get_width() // 2, foot_bottom - spr.get_height()))

            elif kind == "portal":
                if suppress_live_portal:
                    continue
                if not viewport.inflate(ts * 4, ts * 4).collidepoint(pcx, pcy):
                    continue
                is_hov = (hover_kind == "portal")
                self._portal_rect = self._draw_live_town_portal(surface, pcx, pcy, hovered=is_hov)
                town_lights.append((pcx, pcy - int(ts * 0.22), ts * 2.65, (156, 82, 246), 0.96, 68))
                if self._portal_rect.colliderect(viewport):
                    nameplate_queue.append((
                        pcx,
                        self._portal_rect.y - 10,
                        f"Town Portal — Depth {p.dungeon_level}",
                        "Walk through or click to return to the dungeon" if is_hov else "",
                        (214, 166, 255),
                        is_hov,
                        None,
                    ))

            elif kind == "npc":
                npc: TownNPC = obj
                nsx, nsy = self.tile_to_screen(viewport, town, npc.x, npc.y)
                is_hov = (hover_kind == "npc" and hover_obj is npc)
                # Realistic heights proportioned directly to the 69px hero token (grounded firmly on cobbles!)
                npc_height_scale = {
                    "lucino": 1.25,          # ~70px burly blacksmith
                    "crypt_watchman": 1.29,  # ~72px including raised lantern-staff (~66px body)
                    "jahns": 1.20,           # ~67px lean alchemist
                    "tinbar_refugee": 1.14,  # ~64px cloaked refugee woman
                    "oswin_peddler": 1.21,   # ~68px hooded traveling curio peddler
                }.get(npc.id, 1.22)
                # Turn politely toward the hero when nearby using our 4-direction turnaround sprites!
                hdx_n = self.visual_x - float(npc.x)
                hdy_n = self.visual_y - float(npc.y)
                if math.hypot(hdx_n, hdy_n) <= 3.3:
                    npc_facing = self._delta_to_dir8(hdx_n, hdy_n) or ("w" if npc.facing_left else "e")
                else:
                    npc_facing = "w" if npc.facing_left else "s"
                npc_face_left = npc_facing in ("w", "nw", "sw")
                if npc.id == "crypt_watchman":
                    # Warm flickering halo from Bramwell's raised iron lantern-staff (punches through dusk/night!)
                    flick = 0.88 + 0.12 * math.sin(self._time * 8.6 + 1.4)
                    nl_pow = 0.22 + 0.78 * lantern_power
                    lrad = ts * 1.65 * flick
                    lx_off = int(ts * (0.74 if npc_face_left else 0.26))
                    town_lights.append((nsx + lx_off, nsy - 4, lrad, (255, 174, 78), 0.90 * nl_pow, int(round(76 * nl_pow * flick))))
                elif npc.id == "oswin_peddler":
                    # Soft amber lantern glow from Oswin's brass hand-lantern
                    flick = 0.90 + 0.10 * math.sin(self._time * 7.8 + 2.3)
                    nl_pow = 0.20 + 0.80 * lantern_power
                    lrad = ts * 1.45 * flick
                    lx_off = int(ts * (0.28 if npc_face_left else 0.72))
                    town_lights.append((nsx + lx_off, nsy + 8, lrad, (255, 186, 86), 0.86 * nl_pow, int(round(68 * nl_pow * flick))))
                from sauengard.gfx.town_npc_anim import TOWN_IDLE_FRAMES, render_town_npc_frame

                # Option B: subtle planted chest-breathing for standing Fieldenberg townsfolk (unique phase per villager!)
                npc_seed = (sum(ord(ch) for ch in npc.id) % 13) * 0.27
                breath_phase = (self._time / 3.1 + npc_seed) % 1.0
                idle_f = 1 + (int(breath_phase * TOWN_IDLE_FRAMES) % TOWN_IDLE_FRAMES)
                maren_warming = (
                    npc.id == "tinbar_refugee"
                    and not (hdx_n > 0.6 and math.hypot(hdx_n, hdy_n) <= 2.4)
                )
                npc_nudge_x = 0
                if maren_warming:
                    raw_warm = self.assets.get_town_sprite_raw(npc.sprite)
                    if raw_warm is not None:
                        spr, foot_pad = render_town_npc_frame(
                            raw_warm,
                            npc.sprite,
                            "warm",
                            int(ts * 1.18),
                            int(round(ts * npc_height_scale)),
                            anim_mode="idle",
                            frame_idx=idle_f,
                            flip_x=False,
                        )
                        npc_face_left = True
                        npc_nudge_x = -14
                    else:
                        spr, foot_pad = self._get_town_4dir_animated_sprite(
                            npc.sprite,
                            npc_facing,
                            int(ts * 1.18),
                            int(round(ts * npc_height_scale)),
                            anim_mode="idle",
                            frame_idx=idle_f,
                            fallback_flip_x=npc.facing_left,
                        )
                else:
                    spr, foot_pad = self._get_town_4dir_animated_sprite(
                        npc.sprite,
                        npc_facing,
                        int(ts * 1.18),
                        int(round(ts * npc_height_scale)),
                        anim_mode="idle",
                        frame_idx=idle_f,
                        fallback_flip_x=npc.facing_left,
                    )
                sh = self._get_contact_shadow(int(ts * 0.64), int(ts * 0.22), peak_alpha=152)
                surface.blit(sh, (nsx + npc_nudge_x + (ts - sh.get_width()) // 2, nsy + ts - sh.get_height() - 2))
                if spr is not None:
                    dx = nsx + npc_nudge_x + (ts - spr.get_width()) // 2
                    dy = nsy + ts - spr.get_height() + foot_pad + 2
                    spr_pop = self._enhance_entity_pop(spr, lift=1.10, ao_alpha=46)
                    surface.blit(spr_pop, (dx - 2, dy - 2))
                    nrect = pygame.Rect(dx - 4, dy - 4, spr.get_width() + 8, spr.get_height() + 8)
                    dir_sign = -1 if npc_face_left else 1
                    mouth_x = dx + spr.get_width() // 2 + dir_sign * 4
                    mouth_y = dy + int(spr.get_height() * 0.25)
                    speaker_anchors[npc.id] = (mouth_x, mouth_y, dy, dir_sign)
                else:
                    nrect = pygame.Rect(nsx + 8, nsy + 4, ts - 16, ts - 8)
                    pygame.draw.ellipse(surface, npc.accent_rgb, nrect)
                    dir_sign = -1 if npc_face_left else 1
                    speaker_anchors[npc.id] = (nrect.centerx, nrect.y + 10, nrect.y, dir_sign)
                vis_npc = nrect.clip(viewport)
                if vis_npc.width > 0 and vis_npc.height > 0:
                    self._npc_rects.append((vis_npc, npc))
                if is_hov:
                    nameplate_queue.append((
                        nsx + ts // 2,
                        nrect.y - 2,
                        npc.name,
                        npc.title,
                        npc.accent_rgb,
                        True,
                        npc.id,
                    ))

            elif kind == "celebrant":
                from sauengard.gfx.town_npc_anim import HOUND_TROT_FRAMES, TOWN_CHEER_FRAMES, TOWN_WALK_FRAMES

                actor: dict[str, Any] = obj
                asx, asy = self.tile_to_screen(viewport, town, float(actor["x"]), float(actor["y"]))
                a_facing = str(actor.get("facing", "s"))
                a_left = a_facing in ("w", "nw", "sw")
                a_state = str(actor.get("state", "cheer"))
                a_kind = str(actor.get("kind", "npc"))
                is_moving = a_state in ("rush", "return")

                # 4-frame diagonal trot sheet for Shannon; 8-frame articulated stride for townsfolk; 6-frame cheer when gathered!
                if is_moving:
                    wphase = float(actor.get("walk_phase", 0.0)) % 1.0
                    anim_mode = "walk"
                    n_frames = HOUND_TROT_FRAMES if a_kind == "hound" else TOWN_WALK_FRAMES
                    frame_idx = 1 + (int(wphase * n_frames) % n_frames)
                else:
                    c_rate = 1.65 if a_kind == "hound" else 1.45
                    cphase = (self._time * c_rate + float(actor.get("hop_seed", 0.0))) % 1.0
                    anim_mode = "cheer"
                    frame_idx = 1 + (int(cphase * TOWN_CHEER_FRAMES) % TOWN_CHEER_FRAMES)

                if actor.get("npc_id") == "crypt_watchman":
                    flick = 0.88 + 0.12 * math.sin(self._time * 8.6 + 1.4)
                    nl_pow = 0.22 + 0.78 * lantern_power
                    town_lights.append((asx + ts // 2, asy - 4, ts * 1.65 * flick, (255, 174, 78), 0.90 * nl_pow, int(round(76 * nl_pow * flick))))
                elif actor.get("npc_id") == "oswin_peddler":
                    flick = 0.90 + 0.10 * math.sin(self._time * 7.8 + 2.3)
                    nl_pow = 0.20 + 0.80 * lantern_power
                    town_lights.append((asx + ts // 2, asy + 8, ts * 1.45 * flick, (255, 186, 86), 0.86 * nl_pow, int(round(68 * nl_pow * flick))))

                if a_kind == "hound":
                    mw = int(round(ts * 1.18))
                    mh = int(round(ts * 0.80))
                else:
                    mw = int(round(ts * 1.18))
                    mh = int(round(ts * float(actor.get("height_scale", 1.20))))
                spr, foot_pad = self._get_town_4dir_animated_sprite(
                    str(actor["sprite"]),
                    a_facing,
                    mw,
                    mh,
                    anim_mode=anim_mode,
                    frame_idx=frame_idx,
                    fallback_flip_x=a_left,
                )
                sh_w = int(ts * (0.70 if a_kind == "hound" else 0.64))
                sh_h = int(ts * 0.22)
                sh = self._get_contact_shadow(sh_w, sh_h, peak_alpha=152)
                surface.blit(sh, (asx + (ts - sh.get_width()) // 2, asy + ts - sh.get_height() - 2))
                if spr is not None:
                    dx = asx + (ts - spr.get_width()) // 2
                    dy = asy + ts - spr.get_height() + foot_pad + 2
                    spr_pop = self._enhance_entity_pop(spr, lift=1.10, ao_alpha=46)
                    surface.blit(spr_pop, (dx - 2, dy - 2))
                    dir_sign = -1 if a_left else 1
                    mouth_x = dx + spr.get_width() // 2 + dir_sign * 4
                    mouth_y = dy + int(spr.get_height() * (0.36 if a_kind == "hound" else 0.25))
                    speaker_anchors[str(actor["id"])] = (mouth_x, mouth_y, dy, dir_sign)

            elif kind == "critter":
                cr: TownCritter = obj
                csx, csy = self.tile_to_screen(viewport, town, cr.x, cr.y)
                is_hov = (hover_kind == "critter" and hover_obj is cr)
                reacting = self._critter_react_timers.get(cr.id, 0.0) > 0.0
                tw = int(round(ts * (1.16 if cr.kind == "hound" else 0.84) * cr.scale))
                th = int(round(ts * (0.76 if cr.kind == "hound" else 0.84) * cr.scale))
                sprite_key = cr.sprite
                flip_cr = cr.facing_left
                anim_dx = 0
                anim_dy = 0
                raven_flying = False
                ox, oy = cr.offset_px
                # Dedicated Poe <-> Morrison apex perch & shuttle flight for cemetery_raven
                cemetery_perch_px: tuple[float, float] | None = None
                cemetery_shuttle_px: tuple[float, float, float, float] | None = None  # (air_x, air_y, ground_y, lift_norm)
                if cr.id == "cemetery_raven" and cel is None:
                    rs = self._cemetery_raven_state
                    if rs.get("flying"):
                        p_src = self._cemetery_perch_screen_pos(viewport, town, st, str(rs.get("src", "poe")))
                        p_dst = self._cemetery_perch_screen_pos(viewport, town, st, str(rs.get("dst", "morrison")))
                        if p_src is not None and p_dst is not None:
                            raven_flying = True
                            dur = max(0.35, float(rs.get("dur", 1.45)))
                            u = max(0.0, min(1.0, float(rs.get("t", 0.0)) / dur))
                            s_ease = u * u * (3.0 - 2.0 * u)
                            arc = math.sin(u * math.pi)
                            wing_cycle = ("critter_raven_fly_up", "critter_raven_fly_mid", "critter_raven_fly_down", "critter_raven_fly_mid")
                            if u > 0.80:
                                sprite_key = "critter_raven_fly_mid"
                                flap_lift = 0.0
                            else:
                                flap_step = int(self._time * 11.5) % 4
                                sprite_key = wing_cycle[flap_step]
                                flap_lift = (3.0 if flap_step == 2 else (-2.0 if flap_step == 0 else 0.5)) * arc
                            air_x = p_src[0] + (p_dst[0] - p_src[0]) * s_ease
                            base_y = p_src[1] + (p_dst[1] - p_src[1]) * s_ease
                            lift_px = arc * 54.0 + flap_lift
                            air_y = base_y - lift_px
                            # Ground reference for subtle drifting shadow below airborne raven
                            g_src_y = p_src[1] + ts * 1.65
                            g_dst_y = p_dst[1] + ts * 1.65
                            g_y = g_src_y + (g_dst_y - g_src_y) * s_ease
                            flip_cr = (p_dst[0] > p_src[0])  # Native raven sprite faces LEFT
                            cemetery_shuttle_px = (air_x, air_y, g_y, min(1.0, lift_px / 54.0))
                            tw = int(round(ts * 1.44 * cr.scale))
                            th = int(round(ts * 1.32 * cr.scale))
                    else:
                        cur_perch = str(rs.get("perch", "poe"))
                        p_pos = self._cemetery_perch_screen_pos(viewport, town, st, cur_perch)
                        if p_pos is not None:
                            cemetery_perch_px = (p_pos[0], p_pos[1])
                            # Face inward across the cemetery: LEFT from Poe (east), RIGHT from Morrison (west)
                            flip_cr = (cur_perch == "morrison")
                if cr.kind == "raven" and cemetery_perch_px is None and cemetery_shuttle_px is None:
                    if cel is not None:
                        # Joyous high-altitude celebratory orbits: every outdoor raven gets its own distinct sky track!
                        raven_flying = True
                        hero_sx, hero_sy = self.tile_to_screen(viewport, town, self.visual_x, self.visual_y)
                        raven_tracks: dict[str, tuple[float, float, float, float, float, int]] = {
                            # (ang_speed, phase0, rad_x_tiles, rad_y_tiles, alt_tiles, flap_off)
                            "cairn_raven": (2.15, 0.0, 2.55, 1.40, 1.40, 0),
                            "cemetery_raven": (-1.85, 2.10, 3.10, 1.68, 1.68, 1),
                            "crypt_raven": (1.65, 4.20, 3.75, 2.02, 1.95, 2),
                        }
                        r_spd, r_ph0, r_rx, r_ry, r_alt, r_foff = raven_tracks.get(
                            cr.id, (1.90, 3.14, 3.30, 1.85, 1.55, 3)
                        )
                        orbit_phase = self._time * r_spd + r_ph0
                        rad_x = ts * r_rx
                        rad_y = ts * r_ry
                        orbit_x = hero_sx + ts // 2 + int(round(math.cos(orbit_phase) * rad_x))
                        orbit_y = hero_sy - int(round(ts * r_alt)) + int(round(math.sin(orbit_phase) * rad_y))
                        # Re-anchor csx/csy relative to the hero's celebration orbit
                        csx = orbit_x - ts // 2 - ox
                        csy = orbit_y - ts - oy + int(round(ts * 0.42 * cr.scale))
                        wing_cycle = ("critter_raven_fly_up", "critter_raven_fly_mid", "critter_raven_fly_down", "critter_raven_fly_mid")
                        flap_step = int(self._time * 10.5 + r_foff) % 4
                        sprite_key = wing_cycle[flap_step]
                        anim_dy = -int(round(math.sin(self._time * 4.2 + orbit_phase) * 6.0))
                        # Velocity in x is -sin(orbit_phase) * r_spd; native sprite faces LEFT -> flip_x=True when moving RIGHT
                        flip_cr = ((-math.sin(orbit_phase) * r_spd) > 0.0)
                    elif self._bell_ring_timer > 0.0 and reacting:
                        # Startled wheeling flight off the perch with real 4-step wingbeats (up -> mid -> down -> mid)!
                        raven_flying = True
                        u = max(0.0, min(1.0, 1.0 - (self._bell_ring_timer / 2.6)))
                        arc = math.sin(u * math.pi)
                        # Natural figure-8 / banking circle above the perch
                        dir_sign = 1.0 if (cr.x % 2 == 1) else -1.0
                        bank_vel = math.cos(u * math.pi * 2.0) * dir_sign
                        anim_dx = int(round(math.sin(u * math.pi * 2.0) * 34.0 * dir_sign))
                        # Fast wingbeats during takeoff/climb, easing into a glide as it circles back to alight
                        wing_cycle = ("critter_raven_fly_up", "critter_raven_fly_mid", "critter_raven_fly_down", "critter_raven_fly_mid")
                        if u > 0.78:
                            # Final glide down to land smoothly on the perch
                            sprite_key = "critter_raven_fly_mid"
                            flap_lift = 0.0
                        else:
                            flap_step = int(self._time * 11.5 + cr.x) % 4
                            sprite_key = wing_cycle[flap_step]
                            flap_lift = (3.5 if flap_step == 2 else (-2.0 if flap_step == 0 else 0.5)) * arc
                        anim_dy = -int(round(arc * 56.0 + flap_lift))
                        # Native raven sprite faces LEFT -> flip_x=True when banking RIGHT (bank_vel > 0)
                        flip_cr = (bank_vel > 0.0)
                    elif reacting:
                        # Brief startled hop-flutter that rises cleanly and glides smoothly back down onto the perch
                        raven_flying = True
                        rem = self._critter_react_timers.get(cr.id, 0.0)
                        dur = max(0.4, self._critter_react_durations.get(cr.id, 1.15))
                        u = max(0.0, min(1.0, 1.0 - (rem / dur)))
                        arc = math.sin(u * math.pi)
                        wing_cycle = ("critter_raven_fly_up", "critter_raven_fly_mid", "critter_raven_fly_down", "critter_raven_fly_mid")
                        if u > 0.78:
                            sprite_key = "critter_raven_fly_mid"
                        else:
                            flap_step = int(self._time * 10.5 + cr.x) % 4
                            sprite_key = wing_cycle[flap_step]
                        anim_dy = -int(round(arc * 16.0))
                    # Flying wingspan is wider & taller than folded perched silhouette, centered on the bird's body
                    if raven_flying:
                        tw = int(round(ts * 1.48 * cr.scale))
                        th = int(round(ts * 1.36 * cr.scale))
                if cr.kind == "hound":
                    body_spr = self.assets.get_town_sprite("critter_hound_body", tw, th, flip_x=flip_cr)
                    tail_spr_check = (
                        self.assets.get_town_sprite(
                            "critter_hound_tail",
                            max(8, int(round(56.0 * ((body_spr.get_width() if body_spr else tw) / 118.0)))),
                            max(8, int(round(56.0 * ((body_spr.get_width() if body_spr else tw) / 118.0)))),
                            flip_x=flip_cr,
                        )
                        if body_spr is not None
                        else None
                    )
                    spr = body_spr if (body_spr is not None and tail_spr_check is not None) else self.assets.get_town_sprite(sprite_key, tw, th, flip_x=flip_cr)
                else:
                    tail_spr_check = None
                    spr = self.assets.get_town_sprite(sprite_key, tw, th, flip_x=flip_cr)
                if spr is not None:
                    # Hounds rest flat on their woven mat — zero vertical float or flying-carpet drop shadow!
                    if cemetery_shuttle_px is not None:
                        air_x, air_y, g_y, lift_norm = cemetery_shuttle_px
                        dx = int(round(air_x - spr.get_width() * 0.5))
                        dy = int(round(air_y - spr.get_height() * 0.5))
                        sh_w = max(12, int(round(24 * (1.0 - 0.35 * lift_norm))))
                        sh_h = max(5, int(round(9 * (1.0 - 0.35 * lift_norm))))
                        sh_a = int(round(88 * (1.0 - 0.52 * lift_norm)))
                        if sh_a > 8:
                            rsh = self._get_contact_shadow(sh_w, sh_h, peak_alpha=sh_a)
                            surface.blit(rsh, (int(round(air_x)) - sh_w // 2, int(round(g_y)) - sh_h // 2))
                    elif cemetery_perch_px is not None:
                        apex_x, apex_y = cemetery_perch_px
                        # Lock the raven's claws firmly onto the curved marble crest / bust curls
                        talon_u = 0.585 if flip_cr else 0.415
                        dx = int(round(apex_x - spr.get_width() * talon_u))
                        dy = int(round(apex_y - spr.get_height() * 0.94 + 2))
                        # Tiny feathered contact shadow right beneath the claws on the pale marble
                        psh = self._get_contact_shadow(max(8, int(round(spr.get_width() * 0.40))), 4, peak_alpha=108)
                        surface.blit(psh, (int(round(apex_x)) - psh.get_width() // 2, int(round(apex_y)) - 1))
                    elif raven_flying:
                        # Anchor flying sprite center cleanly onto the perched raven's body pivot so wings open in place
                        base_cx = csx + ts // 2 + ox
                        base_cy = csy + ts + oy - int(round(ts * 0.42 * cr.scale))
                        dx = base_cx - spr.get_width() // 2 + anim_dx
                        dy = base_cy - spr.get_height() // 2 + anim_dy
                        # Subtle drifting ground shadow beneath the airborne raven
                        lift_norm = min(1.0, abs(anim_dy) / 56.0)
                        sh_w = max(12, int(round(26 * (1.0 - 0.35 * lift_norm))))
                        sh_h = max(5, int(round(10 * (1.0 - 0.35 * lift_norm))))
                        sh_a = int(round(92 * (1.0 - 0.55 * lift_norm)))
                        if sh_a > 8:
                            rsh = self._get_contact_shadow(sh_w, sh_h, peak_alpha=sh_a)
                            sh_gy = (base_cy + int(ts * 1.45)) if cel is not None else (csy + ts)
                            surface.blit(rsh, (base_cx + anim_dx - sh_w // 2, sh_gy - sh_h // 2))
                    else:
                        dx = csx + (ts - spr.get_width()) // 2 + ox + anim_dx
                        dy = csy + ts - spr.get_height() + oy + anim_dy
                    surface.blit(spr, (dx, dy))
                    if cr.kind == "hound" and tail_spr_check is not None:
                        self._draw_hound_tail_wag_and_thump(
                            surface,
                            cr,
                            dx,
                            dy,
                            spr.get_width(),
                            spr.get_height(),
                            tail_spr_check,
                            flip_x=flip_cr,
                            reacting=reacting,
                        )
                    crect = pygame.Rect(dx - 4, dy - 4, spr.get_width() + 8, spr.get_height() + 8)
                else:
                    crect = pygame.Rect(csx + 12 + ox, csy + 12 + oy, ts - 24, ts - 24)
                    pygame.draw.ellipse(surface, (82, 72, 64), crect)
                vis_cr = crect.clip(viewport)
                if vis_cr.width > 0 and vis_cr.height > 0:
                    self._critter_rects.append((vis_cr, cr))
                cr_sign = (1 if flip_cr else -1) if cr.kind == "raven" else (-1 if flip_cr else 1)
                speaker_anchors[f"critter:{cr.id}"] = (
                    crect.centerx + cr_sign * 4,
                    crect.y + int(crect.height * 0.36),
                    crect.y + 4,
                    cr_sign,
                )
                if is_hov:
                    nameplate_queue.append((
                        crect.centerx,
                        crect.y - 4,
                        cr.name,
                        cr.subtitle,
                        (212, 182, 118),
                        True,
                        f"critter:{cr.id}",
                    ))

            elif kind == "lazarus_raven":
                # Vozzbozz's talking raven Lazarus soaring proudly in an inner celebratory loop over the hero & party!
                hero_sx, hero_sy = self.tile_to_screen(viewport, town, self.visual_x, self.visual_y)
                laz_spd = 2.45
                laz_phase = self._time * laz_spd + 1.15
                laz_rx = ts * 1.92
                laz_ry = ts * 1.06
                laz_cx = hero_sx + ts // 2 + int(round(math.cos(laz_phase) * laz_rx))
                laz_cy = hero_sy - int(round(ts * 1.18)) + int(round(math.sin(laz_phase) * laz_ry))
                laz_dy = -int(round(math.sin(self._time * 4.8 + laz_phase) * 5.0))
                laz_flip = ((-math.sin(laz_phase) * laz_spd) > 0.0)
                wing_cycle = ("critter_raven_fly_up", "critter_raven_fly_mid", "critter_raven_fly_down", "critter_raven_fly_mid")
                laz_spr_key = wing_cycle[int(self._time * 11.0 + 3) % 4]
                laz_scale = 0.72
                ltw = int(round(ts * 1.48 * laz_scale))
                lth = int(round(ts * 1.36 * laz_scale))
                laz_spr = self.assets.get_town_sprite(laz_spr_key, ltw, lth, flip_x=laz_flip)
                if laz_spr is not None:
                    # Subtle drifting ground shadow beneath Lazarus
                    lsh = self._get_contact_shadow(22, 8, peak_alpha=76)
                    surface.blit(lsh, (laz_cx - lsh.get_width() // 2, laz_cy + int(ts * 1.18) - lsh.get_height() // 2))
                    # Faint violet-gold Wyrd glint distinguishing Vozzbozz's raven from the wild mountain ravens
                    glint_w = max(24, laz_spr.get_width() + 10)
                    glint_h = max(18, laz_spr.get_height() + 8)
                    glint_s = pygame.Surface((glint_w, glint_h), pygame.SRCALPHA)
                    pygame.draw.ellipse(glint_s, (168, 128, 232, 24), (0, 0, glint_w, glint_h))
                    pygame.draw.ellipse(glint_s, (226, 198, 126, 18), (glint_w // 6, glint_h // 6, glint_w * 2 // 3, glint_h * 2 // 3))
                    ldx = laz_cx - laz_spr.get_width() // 2
                    ldy = laz_cy - laz_spr.get_height() // 2 + laz_dy
                    surface.blit(glint_s, (laz_cx - glint_w // 2, laz_cy + laz_dy - glint_h // 2))
                    surface.blit(laz_spr, (ldx, ldy))
                    laz_sign = 1 if laz_flip else -1
                    speaker_anchors["lazarus_raven"] = (
                        laz_cx + laz_sign * 6,
                        ldy + int(laz_spr.get_height() * 0.35),
                        ldy + 2,
                        laz_sign,
                    )

            elif kind == "poe_toaster":
                from sauengard.gfx.town_npc_anim import (
                    TOWN_IDLE_FRAMES,
                    TOWN_WALK_FRAMES,
                    render_town_npc_frame,
                )

                pt = obj
                tsx, tsy = self.tile_to_screen(viewport, town, float(pt["x"]), float(pt["y"]))
                is_hov = (hover_kind == "poe_toaster")
                dkey = str(pt.get("dir_key", "e"))
                flp = bool(pt.get("flip_x", False))
                phase = str(pt.get("phase", "approach"))
                pt_h = max(48, int(round(ts * 1.48)))
                pt_w = max(36, int(round(pt_h * (104.0 / 148.0))))
                foot_pad_px = 0
                bob = 0
                if phase in ("approach", "depart", "regard", "rise") and dkey in ("e", "ne", "se", "s", "n"):
                    raw_pt = self.assets.get_town_sprite_raw(f"npc_poe_toaster_{dkey}")
                    if raw_pt is not None:
                        if phase in ("approach", "depart"):
                            wf_pt = 1 + (int(float(pt.get("walk_phase", 0.0))) % TOWN_WALK_FRAMES)
                            spr, foot_pad_px = render_town_npc_frame(
                                raw_pt,
                                "npc_poe_toaster",
                                dkey,
                                pt_w,
                                pt_h,
                                anim_mode="walk",
                                frame_idx=wf_pt,
                                flip_x=flp,
                            )
                        else:
                            idle_pt = 1 + (int(self._time * 2.0) % TOWN_IDLE_FRAMES)
                            spr, foot_pad_px = render_town_npc_frame(
                                raw_pt,
                                "npc_poe_toaster",
                                dkey,
                                pt_w,
                                pt_h,
                                anim_mode="idle",
                                frame_idx=idle_pt,
                                flip_x=flp,
                            )
                    else:
                        spr = self.assets.get_town_sprite(f"npc_poe_toaster_{dkey}", pt_w, pt_h, flip_x=flp)
                else:
                    spr = self.assets.get_town_sprite(f"npc_poe_toaster_{dkey}", pt_w, pt_h, flip_x=flp)
                    if phase == "toast":
                        # Gentle 1px solemn toast lift as he holds the raised crystal glass
                        u_t = min(1.0, float(pt.get("phase_t", 0.0)) / 2.2)
                        bob = -int(round(math.sin(u_t * math.pi) * 1.5))
                if spr is not None:
                    edge_alpha = 255
                    if float(pt["x"]) < 1.8:
                        edge_alpha = max(0, min(255, int(round(((float(pt["x"]) + 1.2) / 3.0) * 255.0))))
                    if edge_alpha > 6:
                        sh_scale = 0.74 if phase == "kneel" else 0.64
                        sh = self._get_contact_shadow(int(ts * sh_scale), int(ts * 0.22), peak_alpha=int(142 * (edge_alpha / 255.0)))
                        surface.blit(sh, (tsx + (ts - sh.get_width()) // 2, tsy + ts - sh.get_height() - 2))
                        dx_pt = tsx + (ts - spr.get_width()) // 2
                        dy_pt = tsy + ts - spr.get_height() + 2 + foot_pad_px + bob
                        if edge_alpha < 252:
                            spr_fade = spr.copy()
                            spr_fade.set_alpha(edge_alpha)
                            surface.blit(spr_fade, (dx_pt, dy_pt))
                        else:
                            spr_pop = self._enhance_entity_pop(spr, lift=1.10, ao_alpha=44)
                            surface.blit(spr_pop, (dx_pt - 2, dy_pt - 2))
                        # Soft warm amber moonlight shimmer centered on the raised crystal cognac glass (0.834, 0.137)
                        if phase == "toast":
                            u_t = min(1.0, float(pt.get("phase_t", 0.0)) / 2.2)
                            glint_a = 0.50 + 0.50 * math.sin(u_t * math.pi)
                            gx = dx_pt + int(round(spr.get_width() * 0.834))
                            gy = dy_pt + int(round(spr.get_height() * 0.137))
                            town_lights.append((gx, gy, ts * 0.92, (242, 166, 76), 0.34 * glint_a, 24))
                        pt_rect = pygame.Rect(dx_pt + 6, dy_pt + 4, max(20, spr.get_width() - 12), max(28, spr.get_height() - 6 - foot_pad_px))
                        vis_pt = pt_rect.clip(viewport)
                        if vis_pt.width > 0 and vis_pt.height > 0:
                            self._poe_toaster_rect = vis_pt
                        if is_hov:
                            nameplate_queue.append((
                                pt_rect.centerx,
                                pt_rect.y - 6,
                                "The Poe Toaster",
                                "A silent midnight visitor in black coat and white scarf",
                                (206, 204, 196),
                                True,
                                None,
                            ))

            elif kind == "ally":
                ally, ax, ay = obj
                asx, asy = self.tile_to_screen(viewport, town, ax, ay)
                spot = town.ally_spot(ally.id)
                is_hov = (hover_kind == "ally" and hover_obj is ally)
                a_dir = self._ally_facing_dir.get(ally.id, spot.facing_dir if spot is not None else self.facing_dir)
                a_flip = self._ally_facing_left.get(ally.id, spot.facing_left if spot is not None else self.facing_left)
                a_wf = self.current_ally_walk_frame(ally.id)
                spr = self.assets.get_ally_sprite(ally.id, flip_x=a_flip, direction=a_dir, walk_frame=a_wf)
                sh_scale = 0.72 if ally.id in ("magnus", "torbron") else 0.62
                sh = self._get_contact_shadow(int(ts * sh_scale), int(ts * 0.22), peak_alpha=152)
                surface.blit(sh, (asx + (ts - sh.get_width()) // 2, asy + ts - sh.get_height() - 2))
                foot_pad = int(round(spr.get_height() * (16.0 / 224.0)))
                dx = asx + (ts - spr.get_width()) // 2
                dy = asy + ts - spr.get_height() + foot_pad - 2
                spr_pop = self._enhance_entity_pop(spr, lift=1.12, ao_alpha=48)
                surface.blit(spr_pop, (dx - 2, dy - 2))
                a_sign = -1 if a_flip else 1
                a_head_top = dy + int(round(spr.get_height() * 0.10))
                a_mouth_x = dx + spr.get_width() // 2 + a_sign * 4
                a_mouth_y = dy + int(round(spr.get_height() * 0.28))
                speaker_anchors[f"ally:{ally.id}"] = (a_mouth_x, a_mouth_y, a_head_top, a_sign)
                arect = pygame.Rect(dx - 4, dy - 4, spr.get_width() + 8, spr.get_height() + 8).clip(viewport)
                if arect.width > 0 and arect.height > 0:
                    self._ally_rects.append((arect, ally))
                if is_hov:
                    nameplate_queue.append((
                        asx + ts // 2,
                        dy + 4,
                        ally.name,
                        spot.subtitle if spot is not None else f"Lv {ally.level} Companion",
                        spot.accent_rgb if spot is not None else BORDER_GOLD,
                        True,
                        f"ally:{ally.id}",
                    ))

            elif kind == "player":
                hsx, hsy = self.tile_to_screen(viewport, town, self.visual_x, self.visual_y)
                bx, by = self._wall_bump_offset_px()
                wf = self.current_walk_frame(engine)
                idle_f = (int(self._time * 2.1) % 6) + 1 if wf == 0 else 0
                p_tok = self.assets.get_player_sprite(
                    p, direction=self.facing_dir, walk_frame=wf, idle_frame=idle_f
                )
                sh = self._get_contact_shadow(int(ts * 0.68), int(ts * 0.22), peak_alpha=158)
                surface.blit(sh, (hsx + (ts - sh.get_width()) // 2 + bx, hsy + ts - sh.get_height() - 2 + by))
                p_pop = self._enhance_entity_pop(p_tok, lift=1.13, ao_alpha=50)
                hero_dx = hsx + (ts - p_tok.get_width()) // 2 + bx
                hero_dy = hsy + ts - p_tok.get_height() + by
                surface.blit(p_pop, (hero_dx - 2, hero_dy - 2))
                hero_draw_rect = pygame.Rect(hero_dx + 6, hero_dy + 2, max(16, p_tok.get_width() - 12), max(24, p_tok.get_height() - 4))
                # Gentle personal lantern/ambient visibility cushion so the hero stays crisp in pine outskirts at midnight
                if lantern_power > 0.12:
                    town_lights.append((
                        hsx + ts // 2 + bx,
                        hsy + ts // 2 + by,
                        ts * 2.25,
                        (242, 178, 102),
                        0.58 * lantern_power,
                        int(round(26 * lantern_power)),
                    ))
                if hero_aura_fx is not None:
                    from sauengard.gfx.renderer import draw_hero_aura_fx
                    draw_hero_aura_fx(
                        surface,
                        hsx + ts // 2 + bx,
                        hsy + ts - 4 + by,
                        ts,
                        hero_aura_fx,
                    )
                p_sign = -1 if self.facing_left else 1
                p_mx = hsx + ts // 2 + bx + p_sign * 4
                p_my = hsy + ts - int(p_tok.get_height() * 0.72) + by
                self._draw_cold_breath_plume(surface, p_mx, p_my, p_sign, phase_seed=0.7)

        # 5b. Continuous 24-hour alpine daylight/dusk/night lightmap + 3-zone blackbody firelight pools (zero rings!)
        self._draw_town_atmospheric_lightmap(surface, viewport, veil_rgba, sky_wash_rgba, town_lights)

        # 5c. Subtle cold alpine breath plumes on outdoor NPCs & relaxing companions (using mouth anchors)
        for sp_key, (mx_a, my_a, _ht, d_sign) in speaker_anchors.items():
            if sp_key.startswith("critter:"):
                continue
            seed_val = sum(ord(ch) for ch in sp_key) * 0.37
            self._draw_cold_breath_plume(surface, mx_a, my_a, d_sign, phase_seed=seed_val)

        # 5d. Audio-synced golden-orange anvil sparks & carpentry pine sawdust specks (reusable scratch dot)
        if self._forge_sparks:
            dot = getattr(self, "_spark_dot_surf", None)
            if dot is None:
                dot = pygame.Surface((6, 6), pygame.SRCALPHA)
                self._spark_dot_surf = dot
            for sp in self._forge_sparks:
                ssx, ssy = self.tile_to_screen(viewport, town, sp["x"], sp["y"])
                if not viewport.collidepoint((ssx, ssy)):
                    continue
                life = max(0.0, 1.0 - (sp["age"] / max(0.1, sp["ttl"])))
                sa = int(round(230 * (life ** 1.1)))
                if sa > 8:
                    if sp["hot"] < 0.0:
                        # Fresh-sawn golden pine sawdust chips drifting from active timber scaffolding
                        scol = (224, 186, 122, int(sa * 0.85))
                    else:
                        scol = (255, 224, 128, sa) if sp["hot"] > 0.5 else (255, 146, 52, sa)
                    dot.fill((0, 0, 0, 0))
                    pygame.draw.circle(dot, scol, (3, 3), 2 if life > 0.45 else 1)
                    surface.blit(dot, (ssx - 3, ssy - 3))

        # 5e. Warm golden celebratory lantern-embers drifting upward during post-victory town cheer
        if self._celebration_embers:
            edot = getattr(self, "_ember_dot_surf", None)
            if edot is None:
                edot = pygame.Surface((8, 8), pygame.SRCALPHA)
                self._ember_dot_surf = edot
            for em in self._celebration_embers:
                esx, esy = self.tile_to_screen(viewport, town, em["x"], em["y"])
                if not viewport.collidepoint((esx, esy)):
                    continue
                u = em["age"] / max(0.1, em["ttl"])
                env = math.sin(min(1.0, u) * math.pi)
                ea = int(round(215 * env))
                if ea > 8:
                    ecol = (255, 224, 124, ea) if em["gold"] > 0.5 else (255, 174, 88, ea)
                    edot.fill((0, 0, 0, 0))
                    pygame.draw.circle(edot, (255, 200, 96, int(ea * 0.42)), (4, 4), 4)
                    pygame.draw.circle(edot, ecol, (4, 4), 2)
                    surface.blit(edot, (esx - 4, esy - 4))

        # 6. Fine drifting alpine snow flurries / cold mountain dust motes (reusable viewport surface)
        depth = p.dungeon_level
        snow_surf = getattr(self, "_snow_surf", None)
        if snow_surf is None or snow_surf.get_size() != viewport.size:
            snow_surf = pygame.Surface(viewport.size, pygame.SRCALPHA)
            self._snow_surf = snow_surf
        else:
            snow_surf.fill((0, 0, 0, 0))
        vw, vh = max(1, viewport.width), max(1, viewport.height)
        for ux, uy, vy, vx, rad, alpha in self._snow_flakes:
            fx = int((ux * vw + self._time * vx + math.sin(self._time * 1.1 + uy * 9.0) * 14.0) % vw)
            fy = int((uy * vh + self._time * vy) % vh)
            if depth >= 10 and rad == 2:
                scol = (196, 232, 224, alpha)
            elif lantern_power > 0.5:
                scol = (192, 206, 230, int(alpha * 0.85))
            else:
                scol = (218, 226, 236, alpha)
            pygame.draw.circle(snow_surf, scol, (fx, fy), rad)
        surface.blit(snow_surf, viewport.topleft)

        # Build protected screen boxes (ravens, Poe Toaster, hero) so tooltips/epitaphs NEVER cover key actors!
        protected_rects: list[pygame.Rect] = []
        for crect_v, cr_v in self._critter_rects:
            if cr_v.kind == "raven":
                protected_rects.append(crect_v.inflate(4, 4))
        if self._poe_toaster_rect is not None:
            protected_rects.append(self._poe_toaster_rect.inflate(8, 8))
        if "hero_draw_rect" in locals():
            protected_rects.append(hero_draw_rect.inflate(4, 4))

        placed_tags: list[pygame.Rect] = list(protected_rects)

        # 7a. Subtle persistent building/portal tags first (behind speech bubbles)
        for cx_n, ty_n, ttl, sub, acc, prom, _bkey in nameplate_queue:
            if not prom:
                p_rect = self._draw_nameplate(
                    surface,
                    viewport,
                    cx_n,
                    ty_n,
                    ttl,
                    sub,
                    accent=acc,
                    prominent=False,
                    avoid_rects=placed_tags,
                )
                placed_tags.append(p_rect.inflate(4, 4))

        # 7b. Quiet Tristram-style proximal speech bubbles with spiked tails aimed at each speaker's mouth
        from sauengard.core.events import GameMode
        active_bark_rects: dict[str, pygame.Rect] = {}
        if engine.mode == GameMode.TOWN:
            for bkey, bdata in self._active_barks.items():
                age = float(bdata["age"])
                ttl = float(bdata["ttl"])
                if age < 0.25:
                    fade = age / 0.25
                elif age > ttl - 0.70:
                    fade = max(0.0, (ttl - age) / 0.70)
                else:
                    fade = 1.0
                if fade <= 0.12:
                    continue
                if bkey in speaker_anchors:
                    mouth_x, mouth_y, head_top_y, facing_sign = speaker_anchors[bkey]
                else:
                    bsx, bsy = self.tile_to_screen(viewport, town, bdata["world_x"], bdata["world_y"])
                    mouth_x = bsx + ts // 2
                    head_top_y = bsy - 12
                    mouth_y = bsy + 2
                    facing_sign = 1
                brect = self._draw_overhead_bark(
                    surface,
                    viewport,
                    mouth_x,
                    head_top_y,
                    str(bdata["text"]),
                    mouth_y=mouth_y,
                    facing_sign=facing_sign,
                    accent=tuple(bdata.get("accent", BORDER_GOLD)),  # type: ignore[arg-type]
                    alpha_scale=fade,
                )
                active_bark_rects[bkey] = brect

        # 8. Hovered/prominent identification tags ALWAYS render on top and dodge ravens, Poe Toaster, hero & speech bubbles
        hover_avoid = list(protected_rects) + [r.inflate(4, 4) for r in active_bark_rects.values()]
        for cx_n, ty_n, ttl, sub, acc, prom, bkey in nameplate_queue:
            if not prom:
                continue
            adj_y = ty_n
            if bkey and bkey in active_bark_rects:
                brect = active_bark_rects[bkey]
                if brect.y - 6 >= viewport.y + 48:
                    adj_y = min(adj_y, brect.y - 6)
                else:
                    # Near the top edge of the viewport: place tag neatly beneath the speaker's boots
                    adj_y = min(viewport.bottom - 10, ty_n + ts + 56)
            p_rect = self._draw_nameplate(
                surface,
                viewport,
                cx_n,
                adj_y,
                ttl,
                sub,
                accent=acc,
                prominent=True,
                avoid_rects=hover_avoid,
            )
            hover_avoid.append(p_rect.inflate(4, 4))

        # 9. Tab-toggled Fieldenberg Village Mini-Map (top-right corner, matching dungeon automap chrome)
        if show_automap:
            self.draw_town_minimap(surface, viewport, engine)

        surface.set_clip(prev_clip)

    @staticmethod
    def _draw_map_mountain(
        surf: pygame.Surface,
        cx: int,
        base_y: int,
        half_w: int,
        height: int,
        rng: random.Random,
    ) -> None:
        """Sketch an organic, hand-inked Tolkien-style jagged crag with sunlit slope & cross-hatched shadow face."""
        apex_x = cx + rng.randint(-3, 3)
        apex_y = base_y - height
        left_x = cx - half_w + rng.randint(-2, 1)
        right_x = cx + half_w + rng.randint(-1, 2)
        # Organic curved central ridge spine & jagged shoulder inflections
        l_sh_x = int(apex_x - half_w * rng.uniform(0.42, 0.56))
        l_sh_y = int(apex_y + height * rng.uniform(0.46, 0.60))
        r_sh_x = int(apex_x + half_w * rng.uniform(0.40, 0.58))
        r_sh_y = int(apex_y + height * rng.uniform(0.44, 0.58))
        mid_kink_x = apex_x + rng.randint(-1, 3)
        mid_kink_y = int(apex_y + height * 0.52)
        mid_base_x = apex_x + int(half_w * rng.uniform(0.06, 0.24))

        # Sunlit warm-granite left face
        left_poly = [(apex_x, apex_y), (l_sh_x, l_sh_y), (left_x, base_y), (mid_base_x, base_y + 1), (mid_kink_x, mid_kink_y)]
        pygame.draw.polygon(surf, (176, 160, 130), left_poly)
        # Shadowed charcoal-umber right face
        right_poly = [(apex_x, apex_y), (mid_kink_x, mid_kink_y), (mid_base_x, base_y + 1), (right_x, base_y), (r_sh_x, r_sh_y)]
        pygame.draw.polygon(surf, (108, 92, 74), right_poly)
        # Subtle alpine frost highlight along upper-left ridge on taller peaks
        if height >= 14:
            snow_l = (int(apex_x - half_w * 0.30), int(apex_y + height * 0.34))
            snow_m = (int(apex_x + half_w * 0.05), int(apex_y + height * 0.40))
            pygame.draw.polygon(surf, (218, 208, 186), [(apex_x, apex_y + 1), snow_l, snow_m])
        # Hand-drawn diagonal shadow hachures on shadowed right slope
        ink_soft = (68, 52, 36)
        for frac in (0.30, 0.52, 0.74):
            hy = int(apex_y + height * frac)
            hx0 = int(apex_x + (mid_base_x - apex_x) * frac)
            hx1 = int(apex_x + (right_x - apex_x) * frac)
            if hx1 - hx0 >= 2:
                pygame.draw.line(surf, ink_soft, (hx0 + 1, hy), (hx1 - 1, hy + 1), 1)
        # Crisp walnut ink crag silhouette & central spine
        ink = (50, 36, 24)
        pygame.draw.lines(surf, ink, False, [(left_x, base_y), (l_sh_x, l_sh_y), (apex_x, apex_y), (r_sh_x, r_sh_y), (right_x, base_y)], 1)
        pygame.draw.lines(surf, (66, 50, 34), False, [(apex_x, apex_y + 1), (mid_kink_x, mid_kink_y), (mid_base_x, base_y)], 1)

    @staticmethod
    def _draw_map_pine(surf: pygame.Surface, cx: int, base_y: int, scale: float = 1.0) -> None:
        """Sketch a miniature hand-inked evergreen conifer tree with tiny rightward sepia ground shadow."""
        h = max(6, int(round(9.5 * scale)))
        w = max(4, int(round(6.5 * scale)))
        # Subtle rightward ground shadow on vellum
        sh_s = pygame.Surface((w + 6, 4), pygame.SRCALPHA)
        pygame.draw.ellipse(sh_s, (72, 56, 38, 68), (0, 0, w + 4, 4))
        surf.blit(sh_s, (cx - 1, base_y - 2))
        # Tiny ink trunk
        pygame.draw.line(surf, (68, 48, 30), (cx, base_y - 2), (cx, base_y + 1), 1)
        # Two-tiered conifer silhouette (muted pine watercolor + dark ink edges)
        bough_col = (74, 94, 64)
        bough_dark = (50, 68, 44)
        ink = (40, 50, 34)
        # Lower tier
        lo_pts = [(cx, base_y - int(h * 0.72)), (cx - w // 2, base_y - 1), (cx + w // 2, base_y - 1)]
        pygame.draw.polygon(surf, bough_col, lo_pts)
        pygame.draw.polygon(surf, bough_dark, [(cx, base_y - int(h * 0.72)), (cx, base_y - 1), (cx + w // 2, base_y - 1)])
        pygame.draw.polygon(surf, ink, lo_pts, 1)
        # Upper crown
        uw = max(3, int(round(w * 0.72)))
        hi_pts = [(cx, base_y - h), (cx - uw // 2, base_y - int(h * 0.40)), (cx + uw // 2, base_y - int(h * 0.40))]
        pygame.draw.polygon(surf, bough_col, hi_pts)
        pygame.draw.polygon(surf, ink, hi_pts, 1)

    @staticmethod
    def _draw_map_pitched_roof(
        surf: pygame.Surface,
        rect: pygame.Rect,
        sun_col: tuple[int, int, int],
        shade_col: tuple[int, int, int],
        *,
        chimney: bool = True,
        horizontal_ridge: bool = True,
    ) -> None:
        """Draw an overhead miniature architectural pitched gable roof with sepia shadow, ridge beam & ink outline."""
        # Offset drop shadow onto parchment
        sh = pygame.Surface((rect.width + 4, rect.height + 4), pygame.SRCALPHA)
        pygame.draw.rect(sh, (52, 36, 22, 112), (2, 2, rect.width, rect.height), border_radius=1)
        surf.blit(sh, (rect.x + 1, rect.y + 1))

        ink = (44, 28, 18)
        if horizontal_ridge:
            mid_y = rect.centery
            top_r = pygame.Rect(rect.x, rect.y, rect.width, max(1, mid_y - rect.y))
            bot_r = pygame.Rect(rect.x, mid_y, rect.width, max(1, rect.bottom - mid_y))
            pygame.draw.rect(surf, sun_col, top_r)
            pygame.draw.rect(surf, shade_col, bot_r)
            # Subtle gable end bevels
            pygame.draw.line(surf, ink, (rect.x + 2, mid_y), (rect.right - 3, mid_y), 1)
            pygame.draw.line(surf, ink, (rect.x, rect.y), (rect.x + 3, mid_y), 1)
            pygame.draw.line(surf, ink, (rect.x, rect.bottom - 1), (rect.x + 3, mid_y), 1)
            pygame.draw.line(surf, ink, (rect.right - 1, rect.y), (rect.right - 4, mid_y), 1)
            pygame.draw.line(surf, ink, (rect.right - 1, rect.bottom - 1), (rect.right - 4, mid_y), 1)
        else:
            mid_x = rect.centerx
            left_r = pygame.Rect(rect.x, rect.y, max(1, mid_x - rect.x), rect.height)
            right_r = pygame.Rect(mid_x, rect.y, max(1, rect.right - mid_x), rect.height)
            pygame.draw.rect(surf, sun_col, left_r)
            pygame.draw.rect(surf, shade_col, right_r)
            pygame.draw.line(surf, ink, (mid_x, rect.y + 2), (mid_x, rect.bottom - 3), 1)

        pygame.draw.rect(surf, ink, rect, 1)
        if chimney and rect.width >= 14 and rect.height >= 10:
            ch = pygame.Rect(rect.right - 6, rect.y + 2, 4, 4)
            pygame.draw.rect(surf, (92, 76, 66), ch)
            pygame.draw.rect(surf, ink, ch, 1)

    @staticmethod
    def _draw_map_compass_rose(
        surf: pygame.Surface,
        cx: int,
        cy: int,
        radius: int,
        micro_font: pygame.font.Font,
    ) -> None:
        """Draw a classic 8-point illuminated medieval cartographer's compass rose with crimson North point."""
        ink = (48, 32, 20)
        ivory = (224, 208, 172)
        crimson = (156, 36, 32)
        brass = (182, 144, 72)

        # Delicate outer azimuth ring
        ring_r = int(radius * 0.72)
        pygame.draw.circle(surf, (112, 86, 56), (cx, cy), ring_r, 1)

        # Intercardinal points (NE, SE, SW, NW)
        diag_r = int(radius * 0.74)
        mid_r = max(3, int(radius * 0.22))
        for deg in (45, 135, 225, 315):
            ang = math.radians(deg)
            tip = (cx + int(round(math.cos(ang) * diag_r)), cy + int(round(math.sin(ang) * diag_r)))
            l_pt = (cx + int(round(math.cos(ang - 0.55) * mid_r)), cy + int(round(math.sin(ang - 0.55) * mid_r)))
            r_pt = (cx + int(round(math.cos(ang + 0.55) * mid_r)), cy + int(round(math.sin(ang + 0.55) * mid_r)))
            pygame.draw.polygon(surf, ivory, [(cx, cy), l_pt, tip])
            pygame.draw.polygon(surf, (108, 84, 58), [(cx, cy), tip, r_pt])
            pygame.draw.polygon(surf, ink, [l_pt, tip, r_pt], 1)

        # Cardinal points (N, E, S, W) — North crowned in crimson ink
        card_mid = max(3, int(radius * 0.25))
        for deg, is_north in ((-90, True), (0, False), (90, False), (180, False)):
            ang = math.radians(deg)
            plen = radius + (2 if is_north else 0)
            tip = (cx + int(round(math.cos(ang) * plen)), cy + int(round(math.sin(ang) * plen)))
            l_pt = (cx + int(round(math.cos(ang - 0.65) * card_mid)), cy + int(round(math.sin(ang - 0.65) * card_mid)))
            r_pt = (cx + int(round(math.cos(ang + 0.65) * card_mid)), cy + int(round(math.sin(ang + 0.65) * card_mid)))
            left_col = crimson if is_north else ink
            right_col = (206, 86, 72) if is_north else ivory
            pygame.draw.polygon(surf, left_col, [(cx, cy), l_pt, tip])
            pygame.draw.polygon(surf, right_col, [(cx, cy), tip, r_pt])
            pygame.draw.polygon(surf, ink, [l_pt, tip, r_pt], 1)

        # Central brass boss
        pygame.draw.circle(surf, brass, (cx, cy), 3)
        pygame.draw.circle(surf, ink, (cx, cy), 3, 1)

        # Crisp serif 'N' above north tip
        n_surf = micro_font.render("N", True, crimson)
        halo = micro_font.render("N", True, (216, 198, 160))
        nx = cx - n_surf.get_width() // 2
        ny = cy - radius - n_surf.get_height()
        for ox_h, oy_h in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            surf.blit(halo, (nx + ox_h, ny + oy_h))
        surf.blit(n_surf, (nx, ny))

    @staticmethod
    def _draw_map_scale_bar(
        surf: pygame.Surface,
        right_x: int,
        bottom_y: int,
        bar_w: int,
        micro_font: pygame.font.Font,
    ) -> None:
        """Draw an alternating ink-and-vellum cartographic scale bar in the lower-right map margin."""
        ink = (48, 32, 20)
        ivory = (220, 204, 166)
        by = bottom_y - 5
        segs = 4
        seg_w = max(4, bar_w // segs)
        actual_w = seg_w * segs
        bx = right_x - actual_w
        # Soft parchment backing pill so bar reads cleanly over woodland wash
        pill = pygame.Surface((actual_w + 10, 20), pygame.SRCALPHA)
        pygame.draw.rect(pill, (204, 184, 142, 184), (0, 0, actual_w + 10, 20), border_radius=3)
        surf.blit(pill, (bx - 5, by - 13))

        for i in range(segs):
            col = ink if (i % 2 == 0) else ivory
            pygame.draw.rect(surf, col, (bx + i * seg_w, by, seg_w, 4))
        pygame.draw.rect(surf, ink, (bx, by, actual_w, 4), 1)
        for i in range(segs + 1):
            tx = bx + i * seg_w
            pygame.draw.line(surf, ink, (tx, by - 2), (tx, by + 4), 1)
        cap = micro_font.render("50 paces", True, ink)
        surf.blit(cap, (bx + (actual_w - cap.get_width()) // 2, by - cap.get_height() - 1))

    def _get_town_minimap_canvas(
        self,
        town: TownMap,
        cell: int,
        town_stage: int,
        unlocked_stairways: tuple[int, ...],
    ) -> tuple[pygame.Surface, int, int, int, int]:
        """Build & cache the hand-inked medieval parchment map surface for the current town state.

        Returns `(scroll_surface, ox, oy, mw, mh)` where `(ox, oy)` is the map-sheet origin inside `scroll_surface`.
        """
        mw = town.width * cell
        mh = town.height * cell
        pad_x = 13
        header_h = 30
        pad_bot = 13
        box_w = mw + pad_x * 2
        box_h = mh + header_h + pad_bot
        map_scale = 0.70
        cache_key = (town.id, town.width, town.height, cell, town_stage, unlocked_stairways, map_scale)
        if self._minimap_canvas is not None and self._minimap_canvas_key == cache_key:
            return (
                self._minimap_canvas,
                int(round(pad_x * map_scale)),
                int(round(header_h * map_scale)),
                int(round(mw * map_scale)),
                int(round(mh * map_scale)),
            )

        rng = random.Random(hash((town.id, town.width, town.height, 1387)) & 0xFFFFFFFF)
        title_font, lbl_font, micro_font = self._get_map_fonts()

        # ------------------------------------------------------------------
        # 1. Aged vellum parchment sheet with watercolor tea-stains & vignette
        # ------------------------------------------------------------------
        canvas = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
        # Warm antique weathered vellum (harmonized with grimdark Fieldenberg)
        pygame.draw.rect(canvas, (202, 181, 138, 248), (0, 0, box_w, box_h), border_radius=4)

        # Deterministic soft parchment age mottling & toasted sepia edge vignette
        age_layer = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
        for _ in range(24):
            sx = rng.randint(0, box_w)
            sy = rng.randint(0, box_h)
            rx = rng.randint(24, 68)
            ry = rng.randint(18, 54)
            if rng.random() < 0.60:
                col = (142, 110, 66, rng.randint(24, 44))  # warm sepia tea stain
            else:
                col = (228, 212, 174, rng.randint(18, 34))  # sunlit worn vellum
            pygame.draw.ellipse(age_layer, col, (sx - rx, sy - ry, rx * 2, ry * 2))
        # Darkened scorched-umber parchment borders
        edge_w = 20
        pygame.draw.rect(age_layer, (108, 76, 40, 142), (0, 0, box_w, box_h), edge_w)
        pygame.draw.rect(age_layer, (74, 50, 24, 152), (0, 0, box_w, box_h), 7)
        age_layer = self._blur_surface(age_layer, 10)
        canvas.blit(age_layer, (0, 0))

        # Fine paper-fiber speckle grain
        grain = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
        for _ in range(int((box_w * box_h) / 130)):
            gx = rng.randint(4, box_w - 5)
            gy = rng.randint(4, box_h - 5)
            gc = (112, 84, 50, rng.randint(18, 38)) if rng.random() < 0.65 else (234, 222, 192, rng.randint(14, 28))
            grain.set_at((gx, gy), gc)
        canvas.blit(grain, (0, 0))

        # ------------------------------------------------------------------
        # 2. Organic map interior clipped cleanly inside the neatline box
        # ------------------------------------------------------------------
        ox, oy = pad_x, header_h
        map_surf = pygame.Surface((mw, mh), pygame.SRCALPHA)

        # 2a. Soft botanical watercolor washes for woodland (#) & alpine meadow (,)
        # Build road mask at 2x supersampled resolution so smoothscale produces razor-smooth anti-aliased ink lines!
        wood_wash = pygame.Surface((mw, mh), pygame.SRCALPHA)
        meadow_wash = pygame.Surface((mw, mh), pygame.SRCALPHA)
        road_mask_2x = pygame.Surface((mw * 2, mh * 2), pygame.SRCALPHA)
        plaza_tiles: list[tuple[int, int]] = []
        wood_tiles: list[tuple[int, int]] = []
        meadow_tiles: list[tuple[int, int]] = []

        rad_wood = max(4, int(round(cell * 0.78)))
        rad_road_2x = max(8, int(round(cell * 1.44)))
        for ty in range(town.height):
            row = town.terrain[ty] if ty < len(town.terrain) else ""
            for tx in range(town.width):
                ch = row[tx] if tx < len(row) else "#"
                cx_t = tx * cell + cell // 2
                cy_t = ty * cell + cell // 2
                if ch == "#":
                    wood_tiles.append((tx, ty))
                    if ty >= 4:
                        pygame.draw.circle(wood_wash, (98, 112, 78, 114), (cx_t, cy_t), rad_wood)
                    else:
                        # Northern rocky mountain shadow wash
                        pygame.draw.circle(wood_wash, (124, 108, 84, 124), (cx_t, cy_t), rad_wood + 2)
                elif ch == ",":
                    meadow_tiles.append((tx, ty))
                    pygame.draw.circle(meadow_wash, (156, 160, 114, 72), (cx_t, cy_t), rad_wood)
                elif ch in (".", "s"):
                    pygame.draw.circle(road_mask_2x, (255, 255, 255, 255), (cx_t * 2, cy_t * 2), rad_road_2x)
                    if ch == "s":
                        plaza_tiles.append((tx, ty))

        wood_wash = self._blur_surface(wood_wash, max(4, cell))
        meadow_wash = self._blur_surface(meadow_wash, max(4, cell))
        map_surf.blit(wood_wash, (0, 0))
        map_surf.blit(meadow_wash, (0, 0))

        # 2b. 2x supersampled curved hand-inked cobblestone roads & plaza (silky anti-aliased sepia contour!)
        road_blur_2x = self._blur_surface(road_mask_2x, max(4, (cell * 2) // 3))
        road_comp_2x = pygame.Surface((mw * 2, mh * 2), pygame.SRCALPHA)
        rim_2x = pygame.mask.from_surface(road_blur_2x, threshold=76).to_surface(
            setcolor=(98, 70, 42, 212), unsetcolor=(0, 0, 0, 0)
        )
        fill_2x = pygame.mask.from_surface(road_blur_2x, threshold=126).to_surface(
            setcolor=(220, 202, 162, 238), unsetcolor=(0, 0, 0, 0)
        )
        road_comp_2x.blit(rim_2x, (0, 0))
        road_comp_2x.blit(fill_2x, (0, 0))
        map_surf.blit(pygame.transform.smoothscale(road_comp_2x, (mw, mh)), (0, 0))

        # Subtle cartographic flagstone & cobbled plaza detail inside central square ('s')
        if plaza_tiles:
            plaza_detail = pygame.Surface((mw, mh), pygame.SRCALPHA)
            min_px = min(t[0] for t in plaza_tiles) * cell
            max_px = (max(t[0] for t in plaza_tiles) + 1) * cell
            min_py = min(t[1] for t in plaza_tiles) * cell
            max_py = (max(t[1] for t in plaza_tiles) + 1) * cell
            for tx, ty in plaza_tiles:
                if (tx + ty) % 2 == 0:
                    sx = tx * cell + rng.randint(1, max(1, cell - 2))
                    sy = ty * cell + rng.randint(1, max(1, cell - 2))
                    plaza_detail.set_at((sx, sy), (126, 98, 64, 114))
            # Faint circular cobble courtyard emblem around town center
            c_sq_x = town.portal_tile[0] * cell + cell // 2
            c_sq_y = (town.portal_tile[1] + 1) * cell + cell // 2
            ring_r = min((max_px - min_px) // 3, (max_py - min_py) // 3, cell * 3)
            if ring_r >= 10:
                pygame.draw.circle(plaza_detail, (124, 96, 62, 96), (c_sq_x, c_sq_y), ring_r, 1)
                pygame.draw.circle(plaza_detail, (124, 96, 62, 64), (c_sq_x, c_sq_y), max(4, ring_r - 4), 1)
            map_surf.blit(plaza_detail, (0, 0))

        # Delicate hand-inked grass tufts dotted sparingly across open meadows
        for tx, ty in meadow_tiles:
            if rng.random() < 0.085 and ty >= 6:
                gx = tx * cell + rng.randint(2, max(2, cell - 2))
                gy = ty * cell + rng.randint(2, max(2, cell - 2))
                pygame.draw.line(map_surf, (90, 96, 64), (gx - 2, gy - 2), (gx, gy), 1)
                pygame.draw.line(map_surf, (90, 96, 64), (gx + 2, gy - 2), (gx, gy), 1)

        # 2c. Reserve clean pockets for Compass Rose (bottom-left) & Scale Bar (bottom-right)
        compass_r = max(16, min(22, int(round(cell * 2.5))))
        compass_cx = compass_r + 10
        compass_cy = mh - compass_r - 8
        compass_keepout = pygame.Rect(
            compass_cx - compass_r - 8,
            compass_cy - compass_r - 16,
            (compass_r + 8) * 2,
            (compass_r + 12) * 2,
        )
        scale_w = max(52, int(round(cell * 7.5)))
        scale_keepout = pygame.Rect(mw - scale_w - 18, mh - 28, scale_w + 18, 28)

        # 2d. Northern Black Mountain Peaks & Cliffside Ridge (organic jagged medieval mountain chain)
        peaks_to_draw: list[tuple[int, int, int, int]] = []
        for pr in town.props:
            if not pr.is_unlocked(town_stage):
                continue
            if pr.kind == "mountain_peak":
                px = pr.x * cell + cell // 2 + rng.randint(-3, 3)
                py = pr.y * cell + int(cell * 1.15) + rng.randint(-2, 2)
                peaks_to_draw.append((py, px, int(cell * rng.uniform(1.9, 2.5)), int(cell * rng.uniform(1.9, 2.6))))
            elif pr.kind == "cliff_flank":
                px = pr.x * cell + cell // 2 + rng.randint(-2, 2)
                py = pr.y * cell + int(cell * 0.92)
                peaks_to_draw.append((py, px, int(cell * rng.uniform(1.35, 1.85)), int(cell * rng.uniform(1.2, 1.65))))
        # Irregular high-altitude ridge peaks along the top horizon
        cur_rx = 2
        while cur_rx < town.width - 2:
            px = cur_rx * cell + rng.randint(-5, 5)
            py = int(cell * rng.uniform(2.0, 2.7))
            peaks_to_draw.append((py, px, int(cell * rng.uniform(1.7, 2.5)), int(cell * rng.uniform(1.6, 2.3))))
            cur_rx += rng.randint(3, 5)
        peaks_to_draw.sort(key=lambda t: t[0])
        for py, px, hw, hh in peaks_to_draw:
            self._draw_map_mountain(map_surf, px, py, hw, hh, rng)

        # 2e. Hand-inked miniature evergreen pine forest silhouettes (props + outer woods)
        tree_spots: list[tuple[int, int, float]] = []
        occupied_tree_tiles: set[tuple[int, int]] = set()
        for pr in town.props:
            if not pr.is_unlocked(town_stage):
                continue
            if pr.kind == "pine":
                tx_p = pr.x * cell + cell // 2 + rng.randint(-1, 1)
                ty_p = pr.y * cell + cell - 1
                if not compass_keepout.collidepoint(tx_p, ty_p) and not scale_keepout.collidepoint(tx_p, ty_p):
                    tree_spots.append((ty_p, tx_p, rng.uniform(0.95, 1.22)))
                    occupied_tree_tiles.add((pr.x, pr.y))
        for tx, ty in wood_tiles:
            if ty <= 4 or (tx, ty) in occupied_tree_tiles:
                continue
            if (tx * 7 + ty * 13) % 3 == 0:
                tx_p = tx * cell + cell // 2 + rng.randint(-2, 2)
                ty_p = ty * cell + cell // 2 + rng.randint(-1, 2)
                if not compass_keepout.collidepoint(tx_p, ty_p) and not scale_keepout.collidepoint(tx_p, ty_p):
                    tree_spots.append((ty_p, tx_p, rng.uniform(0.80, 1.12)))
        tree_spots.sort(key=lambda t: t[0])
        for ty_p, tx_p, sc in tree_spots:
            self._draw_map_pine(map_surf, tx_p, ty_p, scale=sc)

        # 2f. Scenic hamlet cottages (authentic miniature pitched-roof architecture)
        for pr in town.props:
            if not pr.is_unlocked(town_stage):
                continue
            if pr.kind == "cottage_slate":
                cr = pygame.Rect(pr.x * cell + 1, pr.y * cell + 1, pr.w * cell - 2, pr.h * cell - 2)
                self._draw_map_pitched_roof(map_surf, cr, (134, 130, 118), (94, 90, 80), chimney=True)
            elif pr.kind == "cottage_woodcutter":
                cr = pygame.Rect(pr.x * cell + 1, pr.y * cell + 1, pr.w * cell - 2, pr.h * cell - 2)
                self._draw_map_pitched_roof(map_surf, cr, (168, 140, 94), (124, 98, 62), chimney=True)
            elif pr.kind == "stone_fence_barrels":
                # Subtle miniature drystone garden enclosure stones (soft stippled wall, never noisy)
                fx_c = pr.x * cell + (pr.w * cell) // 2
                fy_c = pr.y * cell + cell // 2
                for dx_s, dy_s in ((-5, 1), (-2, -1), (2, -1), (5, 1)):
                    pygame.draw.rect(map_surf, (136, 122, 98), (fx_c + dx_s - 1, fy_c + dy_s - 1, 3, 2))
                    pygame.draw.rect(map_surf, (88, 72, 52), (fx_c + dx_s - 1, fy_c + dy_s - 1, 3, 2), 1)

        # 2g. Unlocked town buildings & landmarks (bespoke hand-inked architectural plans)
        ink = (42, 26, 16)
        short_labels = {
            "black_mountain_crypt": "Crypt",
            "slumbering_bear_inn": "Inn",
            "lucinos_blacksmith": "Forge",
            "jahns_chemist": "Chemist",
            "curio_cart": "Curios",
            "village_well": "Well",
            "memorial_cairn": "Cairn",
            "tinbar_shrine": "Shrine",
            "iron_stash": "Stash",
            "ancient_stairway_lvl1": "Lv 1",
            "ancient_stairway_lvl2": "Lv 2",
            "cemetery_obelisk": "Necropolis",
        }
        label_offsets = {
            "black_mountain_crypt": (0, 19),
            "slumbering_bear_inn": (0, -17),
            "lucinos_blacksmith": (0, -17),
            "jahns_chemist": (0, 19),
            "curio_cart": (-2, 16),
            "village_well": (-2, 13),
            "memorial_cairn": (2, 13),
            "tinbar_shrine": (4, -13),
            "iron_stash": (-14, 11),
            "ancient_stairway_lvl1": (0, 14),
            "ancient_stairway_lvl2": (0, 14),
            "cemetery_obelisk": (0, 16),
        }
        pending_labels: list[tuple[int, int, str, tuple[int, int, int]]] = []

        for b in town.buildings:
            if not b.is_unlocked(unlocked_stairways, town_stage=town_stage):
                continue
            br = pygame.Rect(b.x * cell, b.y * cell, max(cell, b.w * cell), max(cell, b.h * cell))
            under_build = b.is_under_construction(town_stage)

            if under_build:
                # Timber scaffolding cross-hatch in warm sepia ink
                self._draw_map_pitched_roof(map_surf, br.inflate(-2, -2), (188, 158, 104), (150, 120, 74), chimney=False)
                pygame.draw.line(map_surf, ink, br.topleft, br.bottomright, 1)
                pygame.draw.line(map_surf, ink, br.topright, br.bottomleft, 1)
            elif b.id == "black_mountain_crypt":
                # Heavy arched granite portal cut into the Black Mountain cliff
                sh = pygame.Surface((br.width + 4, br.height + 4), pygame.SRCALPHA)
                pygame.draw.rect(sh, (42, 28, 18, 118), (2, 2, br.width, br.height), border_radius=4)
                map_surf.blit(sh, (br.x + 1, br.y + 1))
                pygame.draw.rect(map_surf, (114, 104, 92), br, border_radius=4)
                pygame.draw.rect(map_surf, ink, br, 1, border_radius=4)
                # Dark crimson-obsidian yawning crypt doorway
                arch = pygame.Rect(br.centerx - br.width // 4, br.y + 5, max(8, br.width // 2), br.height - 6)
                pygame.draw.rect(map_surf, (44, 18, 20), arch, border_top_left_radius=6, border_top_right_radius=6)
                pygame.draw.rect(map_surf, (152, 42, 38), arch, 1, border_top_left_radius=6, border_top_right_radius=6)
            elif b.id in ("ancient_stairway_lvl1", "ancient_stairway_lvl2"):
                sr = br.inflate(4, 4)
                pygame.draw.rect(map_surf, (138, 122, 98), sr, border_radius=2)
                pygame.draw.rect(map_surf, ink, sr, 1, border_radius=2)
                # Three tiny descending stone stair treads
                for step_i in range(3):
                    sy = sr.y + 3 + step_i * 3
                    pygame.draw.line(map_surf, (56, 36, 22), (sr.x + 2, sy), (sr.right - 3, sy), 1)
            elif b.id == "slumbering_bear_inn":
                self._draw_map_pitched_roof(map_surf, br.inflate(-2, -2), (188, 118, 64), (140, 78, 42), chimney=True)
            elif b.id == "lucinos_blacksmith":
                self._draw_map_pitched_roof(map_surf, br.inflate(-2, -2), (126, 78, 60), (84, 50, 38), chimney=True)
                # Tiny warm ember dot at the smithy hearth
                pygame.draw.circle(map_surf, (218, 106, 44), (br.centerx, br.bottom - 5), 2)
            elif b.id == "forge_annex":
                self._draw_map_pitched_roof(map_surf, br.inflate(2, 2), (120, 104, 92), (82, 68, 60), chimney=False)
            elif b.id == "jahns_chemist":
                self._draw_map_pitched_roof(map_surf, br.inflate(-2, -2), (104, 110, 74), (68, 74, 48), chimney=True)
            elif b.id == "curio_cart":
                # Striped Venetian crimson & ochre merchant wagon awning
                cr = br.inflate(-2, -2)
                self._draw_map_pitched_roof(map_surf, cr, (188, 142, 70), (152, 68, 54), chimney=False)
                for sx in range(cr.x + 3, cr.right - 2, 4):
                    pygame.draw.line(map_surf, (132, 46, 38), (sx, cr.y + 1), (sx, cr.bottom - 2), 1)
            elif b.id == "village_well":
                w_rad = max(4, cell // 2 + 1)
                pygame.draw.circle(map_surf, (52, 36, 22, 100), (br.centerx + 1, br.centery + 1), w_rad)
                pygame.draw.circle(map_surf, (162, 148, 124), br.center, w_rad)
                pygame.draw.circle(map_surf, (84, 130, 158), br.center, max(2, w_rad - 2))
                pygame.draw.circle(map_surf, ink, br.center, w_rad, 1)
            elif b.id == "memorial_cairn":
                cx_c, cy_c = br.center
                pts = [(cx_c, cy_c - 6), (cx_c + 4, cy_c + 4), (cx_c - 4, cy_c + 4)]
                pygame.draw.polygon(map_surf, (132, 122, 108), pts)
                pygame.draw.polygon(map_surf, ink, pts, 1)
                pygame.draw.circle(map_surf, (168, 44, 42), (cx_c, cy_c - 1), 1)
            elif b.id == "tinbar_shrine":
                cx_s, cy_s = br.center
                # Radiating golden sunburst altar plinth
                for deg in range(0, 360, 45):
                    ang = math.radians(deg)
                    pygame.draw.line(
                        map_surf,
                        (142, 108, 44),
                        (cx_s, cy_s),
                        (cx_s + int(round(math.cos(ang) * 7)), cy_s + int(round(math.sin(ang) * 7))),
                        1,
                    )
                pygame.draw.circle(map_surf, (220, 186, 98), (cx_s, cy_s), 4)
                pygame.draw.circle(map_surf, ink, (cx_s, cy_s), 4, 1)
            elif b.id == "iron_stash":
                sr = pygame.Rect(br.centerx - 5, br.centery - 4, 10, 8)
                pygame.draw.rect(map_surf, (120, 88, 54), sr, border_radius=1)
                pygame.draw.rect(map_surf, ink, sr, 1, border_radius=1)
                pygame.draw.line(map_surf, (198, 162, 82), (sr.x + 1, sr.centery), (sr.right - 2, sr.centery), 1)
            elif b.id == "cemetery_mausoleum":
                self._draw_map_pitched_roof(map_surf, br.inflate(-1, -1), (138, 142, 126), (92, 96, 82), chimney=False)
            elif b.id == "cemetery_obelisk":
                cx_o, cy_o = br.center
                pts_o = [(cx_o, cy_o - 6), (cx_o + 3, cy_o + 4), (cx_o - 3, cy_o + 4)]
                pygame.draw.polygon(map_surf, (158, 154, 138), pts_o)
                pygame.draw.polygon(map_surf, ink, pts_o, 1)
            elif b.id == "cemetery_sarcophagus":
                sr_c = pygame.Rect(br.x + 1, br.centery - 3, max(8, br.w - 2), 6)
                pygame.draw.rect(map_surf, (148, 144, 130), sr_c, border_radius=1)
                pygame.draw.rect(map_surf, ink, sr_c, 1, border_radius=1)
            elif b.id == "cemetery_morrison_slab":
                sl_r = pygame.Rect(br.centerx - 4, br.centery - 2, 8, 5)
                pygame.draw.rect(map_surf, (142, 138, 128), sl_r)
                pygame.draw.rect(map_surf, ink, sl_r, 1)
            elif b.id == "cemetery_poe_monument":
                pr_r = pygame.Rect(br.centerx - 3, br.centery - 4, 6, 7)
                pygame.draw.rect(map_surf, (166, 162, 152), pr_r, border_top_left_radius=3, border_top_right_radius=3)
                pygame.draw.rect(map_surf, ink, pr_r, 1, border_top_left_radius=3, border_top_right_radius=3)
            else:
                # Generic fallback for any future data-driven town building
                r_col = tuple(max(40, min(204, int(c * 0.70))) for c in b.accent_rgb)
                s_col = tuple(max(30, int(c * 0.75)) for c in r_col)
                self._draw_map_pitched_roof(map_surf, br.inflate(-2, -2), r_col, s_col, chimney=True)

            tag = short_labels.get(b.id)
            if tag:
                dx_l, dy_l = label_offsets.get(b.id, (0, -14))
                ink_col = (132, 26, 22) if b.id == "black_mountain_crypt" else (38, 22, 12)
                pending_labels.append((br.centerx + dx_l, br.centery + dy_l, tag, ink_col))

        # 2h. Compass Rose (bottom-left) & Scale Bar (bottom-right)
        self._draw_map_compass_rose(map_surf, compass_cx, compass_cy, compass_r, micro_font)
        self._draw_map_scale_bar(map_surf, mw - 8, mh - 8, scale_w, micro_font)

        # 2i. Hand-lettered sepia ink landmark labels over delicate warm parchment halo
        halo_col = (218, 200, 160)
        for lx, ly, tag, col in pending_labels:
            tsurf = lbl_font.render(tag, True, col)
            hsurf = lbl_font.render(tag, True, halo_col)
            tx_pos = max(4, min(mw - tsurf.get_width() - 4, lx - tsurf.get_width() // 2))
            ty_pos = max(3, min(mh - tsurf.get_height() - 3, ly - tsurf.get_height() // 2))
            for hx, hy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                map_surf.blit(hsurf, (tx_pos + hx, ty_pos + hy))
            map_surf.blit(tsurf, (tx_pos, ty_pos))

        # Blit completed interior map onto the vellum sheet
        canvas.blit(map_surf, (ox, oy))

        # ------------------------------------------------------------------
        # 3. Antique map fold creases across the vellum
        # ------------------------------------------------------------------
        fold_surf = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
        fx_fold = ox + mw // 2
        fy_fold = oy + mh // 2
        pygame.draw.line(fold_surf, (88, 64, 38, 44), (fx_fold, 4), (fx_fold, box_h - 5), 1)
        pygame.draw.line(fold_surf, (238, 226, 194, 36), (fx_fold + 1, 4), (fx_fold + 1, box_h - 5), 1)
        pygame.draw.line(fold_surf, (88, 64, 38, 44), (4, fy_fold), (box_w - 5, fy_fold), 1)
        pygame.draw.line(fold_surf, (238, 226, 194, 36), (4, fy_fold + 1), (box_w - 5, fy_fold + 1), 1)
        canvas.blit(fold_surf, (0, 0))

        # ------------------------------------------------------------------
        # 4. Cartographic double-ruled neatline border, degree ticks & title cartouche
        # ------------------------------------------------------------------
        ink_frame = (44, 28, 18)
        brass_rim = (154, 118, 60)
        neat_rect = pygame.Rect(ox, oy, mw, mh)
        outer_neat = neat_rect.inflate(6, 6)

        # Alternating black/parchment cartographic degree border between outer_neat and neat_rect
        tick_step = 18
        for x0 in range(neat_rect.left, neat_rect.right, tick_step):
            w_seg = min(tick_step, neat_rect.right - x0)
            col = ink_frame if ((x0 - neat_rect.left) // tick_step) % 2 == 0 else (218, 200, 160)
            pygame.draw.rect(canvas, col, (x0, outer_neat.top, w_seg, 3))
            pygame.draw.rect(canvas, col, (x0, neat_rect.bottom, w_seg, 3))
        for y0 in range(neat_rect.top, neat_rect.bottom, tick_step):
            h_seg = min(tick_step, neat_rect.bottom - y0)
            col = ink_frame if ((y0 - neat_rect.top) // tick_step) % 2 == 0 else (218, 200, 160)
            pygame.draw.rect(canvas, col, (outer_neat.left, y0, 3, h_seg))
            pygame.draw.rect(canvas, col, (neat_rect.right, y0, 3, h_seg))

        pygame.draw.rect(canvas, ink_frame, outer_neat, 1)
        pygame.draw.rect(canvas, ink_frame, neat_rect, 1)

        # Outer walnut & antique brass folio border + 4 corner brass rivets
        pygame.draw.rect(canvas, ink_frame, (0, 0, box_w, box_h), 2, border_radius=4)
        pygame.draw.rect(canvas, brass_rim, (2, 2, box_w - 4, box_h - 4), 1, border_radius=3)
        for rx_c, ry_c in ((6, 6), (box_w - 7, 6), (6, box_h - 7), (box_w - 7, box_h - 7)):
            pygame.draw.circle(canvas, brass_rim, (rx_c, ry_c), 2)
            pygame.draw.circle(canvas, ink_frame, (rx_c, ry_c), 2, 1)

        # Centered gothic/serif cartouche title banner ("FIELDENBERG")
        clean_name = town.name.replace("Town of ", "").strip().upper()
        title_s = title_font.render(clean_name, True, (40, 22, 12))
        tx_t = (box_w - title_s.get_width()) // 2
        ty_t = (header_h - title_s.get_height()) // 2 - 1
        # Decorative cartouche horizontal rule & crimson diamond flourishes flanking the title
        rule_y = header_h // 2 - 1
        left_end = max(14, tx_t - 10)
        right_start = min(box_w - 14, tx_t + title_s.get_width() + 10)
        if left_end > 22:
            pygame.draw.line(canvas, (108, 78, 44), (18, rule_y), (left_end - 4, rule_y), 1)
            pygame.draw.polygon(
                canvas,
                (144, 36, 32),
                [(left_end, rule_y - 3), (left_end + 3, rule_y), (left_end, rule_y + 3), (left_end - 3, rule_y)],
            )
        if right_start < box_w - 22:
            pygame.draw.line(canvas, (108, 78, 44), (right_start + 4, rule_y), (box_w - 18, rule_y), 1)
            pygame.draw.polygon(
                canvas,
                (144, 36, 32),
                [(right_start, rule_y - 3), (right_start + 3, rule_y), (right_start, rule_y + 3), (right_start - 3, rule_y)],
            )
        canvas.blit(title_s, (tx_t, ty_t))

        # Downsample the high-detail baked folio cleanly by 30% (0.70x) for crisp anti-aliased print quality
        map_scale = 0.70
        out_w = max(168, int(round(box_w * map_scale)))
        out_h = max(144, int(round(box_h * map_scale)))
        scaled_canvas = pygame.transform.smoothscale(canvas, (out_w, out_h))
        ox_s = int(round(ox * map_scale))
        oy_s = int(round(oy * map_scale))
        mw_s = int(round(mw * map_scale))
        mh_s = int(round(mh * map_scale))

        self._minimap_canvas = scaled_canvas
        self._minimap_canvas_key = cache_key
        return scaled_canvas, ox_s, oy_s, mw_s, mh_s

    def draw_town_minimap(self, surface: pygame.Surface, viewport: pygame.Rect, engine: GameEngine) -> pygame.Rect | None:
        """Render the hand-inked medieval parchment Map of Fieldenberg in the top-right corner."""
        if engine.player is None:
            return None
        town = engine.town
        p = engine.player
        st = p.town_expansion_stage
        ust = tuple(sorted(p.unlocked_town_stairways))

        # Bake at full 8px/tile cartographic detail then display 30% smaller (~231x198 parchment folio)
        cell = max(
            6,
            min(
                8,
                (viewport.width - 64) // max(1, town.width),
                (viewport.height - 96) // max(1, town.height),
            ),
        )
        scroll_surf, ox_rel, oy_rel, mw_s, mh_s = self._get_town_minimap_canvas(town, cell, st, ust)
        tile_px_x = mw_s / float(max(1, town.width))
        tile_px_y = mh_s / float(max(1, town.height))
        box = pygame.Rect(
            viewport.right - scroll_surf.get_width() - 14,
            viewport.top + 14,
            scroll_surf.get_width(),
            scroll_surf.get_height(),
        )

        # Soft drop shadow under the floating parchment folio
        sh = pygame.Surface((box.width + 8, box.height + 8), pygame.SRCALPHA)
        pygame.draw.rect(sh, (6, 4, 8, 145), (4, 5, box.width, box.height), border_radius=5)
        surface.blit(sh, (box.x, box.y))
        surface.blit(scroll_surf, box.topleft)

        ox = box.x + ox_rel
        oy = box.y + oy_rel

        # Live animated Town Portal Wyrd-purple sigil (when portal is active)
        if p.town_portal_exists:
            ptx, pty = town.portal_tile
            pcx = ox + int(round((ptx + 0.5) * tile_px_x))
            pcy = oy + int(round((pty + 0.5) * tile_px_y))
            pulse_p = 0.5 + 0.5 * math.sin(self._time * 5.0)
            r_outer = max(4, int(round(4.4 + pulse_p * 1.8)))
            ps = pygame.Surface((r_outer * 2 + 6, r_outer * 2 + 6), pygame.SRCALPHA)
            c_ps = r_outer + 3
            pygame.draw.circle(ps, (148, 72, 228, int(92 + 56 * pulse_p)), (c_ps, c_ps), r_outer)
            pygame.draw.circle(ps, (74, 30, 128, 210), (c_ps, c_ps), r_outer, 1)
            surface.blit(ps, (pcx - c_ps, pcy - c_ps))
            r_d = max(2, int(round(2.9 + pulse_p * 0.7)))
            diamond = [(pcx, pcy - r_d), (pcx + r_d, pcy), (pcx, pcy + r_d), (pcx - r_d, pcy)]
            pygame.draw.polygon(surface, (218, 164, 255), diamond)
            pygame.draw.polygon(surface, (68, 28, 112), diamond, 1)

        # Subtle pulsing gold ring on the Memorial Cairn when a completed bounty is ready to turn in
        if any(getattr(b, "completed", False) and not getattr(b, "turned_in", False) for b in getattr(p, "bounties", [])):
            cairn = next((b for b in town.buildings if b.id == "memorial_cairn"), None)
            if cairn is not None:
                ccx = ox + int(round((cairn.x + cairn.w * 0.5) * tile_px_x))
                ccy = oy + int(round((cairn.y + cairn.h * 0.5) * tile_px_y))
                bp = 0.5 + 0.5 * math.sin(self._time * 5.6)
                pygame.draw.circle(surface, (196, 142, 34), (ccx, ccy), int(round(4.5 + bp * 2.2)), 1)

        # Live directional Crimson-and-Gold Cartographer's Hero Pin
        hcx = ox + int(round((self.visual_x + 0.5) * tile_px_x))
        hcy = oy + int(round((self.visual_y + 0.5) * tile_px_y))
        pulse = 0.5 + 0.5 * math.sin(self._time * 5.8)

        # Breathing dark-gold brass compass locator halo
        halo_r = max(5, int(round(5.0 + pulse * 2.0)))
        halo_s = pygame.Surface((halo_r * 2 + 4, halo_r * 2 + 4), pygame.SRCALPHA)
        hc = halo_r + 2
        pygame.draw.circle(halo_s, (186, 44, 36, int(46 + 44 * (1.0 - pulse))), (hc, hc), halo_r)
        pygame.draw.circle(halo_s, (142, 34, 28, int(175 - 65 * pulse)), (hc, hc), halo_r, 1)
        surface.blit(halo_s, (hcx - hc, hcy - hc))

        # Oriented directional arrow pointing along hero's facing direction
        vx, vy = _DIR_VECTORS.get(self.facing_dir, (0.0, 1.0))
        vlen = math.hypot(vx, vy) or 1.0
        ux, uy = vx / vlen, vy / vlen
        px_v, py_v = -uy, ux
        tip = (hcx + int(round(ux * 5.2)), hcy + int(round(uy * 5.2)))
        left_wing = (hcx - int(round(ux * 3.2 - px_v * 3.4)), hcy - int(round(uy * 3.2 - py_v * 3.4)))
        right_wing = (hcx - int(round(ux * 3.2 + px_v * 3.4)), hcy - int(round(uy * 3.2 + py_v * 3.4)))
        notch = (hcx - int(round(ux * 1.4)), hcy - int(round(uy * 1.4)))
        arrow_pts = [tip, left_wing, notch, right_wing]
        # Crisp dark ink drop shadow + ruby fill + gold center rivet
        pygame.draw.polygon(surface, (42, 22, 14), [(x + 1, y + 1) for x, y in arrow_pts])
        pygame.draw.polygon(surface, (198, 38, 34), arrow_pts)
        pygame.draw.polygon(surface, (42, 20, 14), arrow_pts, 1)
        pygame.draw.circle(surface, (252, 226, 146), (hcx, hcy), 1)
        return box

    def _draw_cold_breath_plume(
        self,
        surface: pygame.Surface,
        mouth_x: int,
        mouth_y: int,
        dir_sign: int,
        *,
        phase_seed: float = 0.0,
    ) -> None:
        """Render a delicate, intermittent puff of cold mountain breath rising gently in Fieldenberg."""
        cycle = 3.9
        t_in = (self._time + phase_seed) % cycle
        puff_dur = 1.15
        if t_in > puff_dur:
            return
        u = t_in / puff_dur
        # Soft fade-in then airy dissipation as the breath drifts outward & up
        env = math.sin(u * math.pi) * (1.0 - u * 0.30)
        alpha = int(round(56 * env))
        if alpha <= 4:
            return
        dx = int(round(dir_sign * (3.0 + u * 9.0) - u * 2.5))  # gentle alpine cross-breeze
        dy = -int(round(1.0 + u * 8.5))
        r = max(2, int(round(2.4 + u * 4.2)))
        ps = pygame.Surface((r * 2 + 4, r * 2 + 4), pygame.SRCALPHA)
        pygame.draw.circle(ps, (214, 228, 238, alpha), (r + 2, r + 2), r)
        if r >= 3:
            pygame.draw.circle(ps, (236, 244, 250, int(alpha * 0.65)), (r + 2, r + 2), max(1, r - 2))
        surface.blit(ps, (mouth_x + dx - r - 2, mouth_y + dy - r - 2))

    def _draw_overhead_bark(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        cx: int,
        anchor_y: int,
        text: str,
        *,
        mouth_y: int | None = None,
        facing_sign: int = 1,
        accent: tuple[int, int, int] = BORDER_GOLD,
        alpha_scale: float = 1.0,
    ) -> pygame.Rect:
        """Render a compact, proximal speech bubble with a sharp spiked tail pointing toward the speaker's mouth."""
        font = self._get_bark_font()
        quoted = f"\"{text}\"" if not text.startswith("*") else text
        max_text_w = min(215, max(120, viewport.width - 60))
        lines = wrap_text(quoted, font, max_text_w)[:3]
        if not lines:
            lines = [quoted]
        line_surfs = [font.render(ln, True, (242, 232, 208)) for ln in lines]
        line_h = font.get_height() + 1
        pad_x, pad_y = 10, 5
        bw = max(s.get_width() for s in line_surfs) + pad_x * 2
        bh = len(line_surfs) * line_h + pad_y * 2 - 1

        # Anchor tightly right above the speaker's head, nudged gently toward the side they face
        # so the spiked tail angles cleanly toward their cheek/mouth instead of covering their crown.
        side = -1 if facing_sign < 0 else 1
        tail_gap = 10
        bx = max(viewport.x + 8, min(viewport.right - bw - 8, cx + side * 20 - bw // 2))
        by = max(viewport.y + 8, min(viewport.bottom - bh - 18, anchor_y - bh - tail_gap))

        # Aim the sharp spiked speech tail diagonally from the bubble's bottom rim toward the speaker's mouth
        target_mx = cx + side * 2
        target_my = mouth_y if mouth_y is not None else (anchor_y + 14)
        base_x = max(bx + 14, min(bx + bw - 14, cx + side * 15))
        base_y = by + bh - 1

        # Compute clean vector from tail base to mouth, stopping just beside their cheek/mouth
        vdx = float(target_mx - base_x)
        vdy = float(target_my - base_y)
        dist = math.hypot(vdx, vdy)
        if dist > 1.0:
            reach = max(11.0, min(30.0, dist - 8.5))
            tip_x = int(round(base_x + (vdx / dist) * reach))
            tip_y = int(round(base_y + (vdy / dist) * reach))
        else:
            tip_x = base_x
            tip_y = base_y + 12

        # Ensure the tail tip always juts cleanly below the bottom rim of the bubble
        if tip_y < base_y + 8:
            tip_y = base_y + 10

        # Allocate a single SRCALPHA canvas covering both the bubble rect and the angled spiked tail
        min_x = min(bx, tip_x - 2)
        min_y = min(by, tip_y - 2)
        max_x = max(bx + bw, tip_x + 3)
        max_y = max(by + bh, tip_y + 3)
        cw = max(1, max_x - min_x)
        ch = max(1, max_y - min_y)

        bubble = pygame.Surface((cw, ch), pygame.SRCALPHA)
        bg_a = int(228 * alpha_scale)
        br_a = int(222 * alpha_scale)
        bg_col = (16, 13, 20, bg_a)
        br_col = (*accent, br_a)

        rx = bx - min_x
        ry = by - min_y
        tbx = base_x - min_x
        tby = base_y - min_y
        tx = tip_x - min_x
        ty = tip_y - min_y

        half_w = 5
        bl_pt = (max(rx + 6, tbx - half_w), tby)
        br_pt = (min(rx + bw - 6, tbx + half_w), tby)

        # 1. Rounded speech bubble body + seamless spiked tail polygon
        pygame.draw.rect(bubble, bg_col, (rx, ry, bw, bh), border_radius=6)
        pygame.draw.polygon(bubble, bg_col, [bl_pt, br_pt, (tx, ty)])
        pygame.draw.rect(bubble, br_col, (rx, ry, bw, bh), 1, border_radius=6)
        # Clear border line across the mouth of the spike so tail flows smoothly out of the bubble
        pygame.draw.line(bubble, bg_col, (bl_pt[0] + 1, tby), (br_pt[0] - 1, tby), 2)
        # Crisp spiked tail border edges converging to the sharp tip aimed at the speaker's mouth
        pygame.draw.line(bubble, br_col, bl_pt, (tx, ty), 1)
        pygame.draw.line(bubble, br_col, br_pt, (tx, ty), 1)

        # 2. Centered wrapped text inside bubble
        ty_cur = ry + pad_y
        for ls in line_surfs:
            if alpha_scale < 0.99:
                ls = ls.copy()
                ls.set_alpha(int(255 * alpha_scale))
            bubble.blit(ls, (rx + (bw - ls.get_width()) // 2, ty_cur))
            ty_cur += line_h

        surface.blit(bubble, (min_x, min_y))
        return pygame.Rect(bx, by, bw, bh)

    def _draw_hound_tail_wag_and_thump(
        self,
        surface: pygame.Surface,
        cr: TownCritter,
        dx: int,
        dy: int,
        bw: int,
        bh: int,
        tail_spr: pygame.Surface,
        *,
        flip_x: bool,
        reacting: bool,
    ) -> None:
        """Animate Shannon's shaggy tail wagging & thumping against his burlap mat with subtle dust puffs."""
        wag_angle = 0.0
        thump_u: float | None = None
        thump_strength = 0.0

        if reacting:
            rem = max(0.0, self._critter_react_timers.get(cr.id, 0.0))
            dur = max(0.5, self._critter_react_durations.get(cr.id, 2.4))
            u = max(0.0, min(1.0, 1.0 - (rem / dur)))
            beats = 5.0 if dur >= 2.0 else 3.0
            env = min(1.0, u / 0.08) * (1.0 - max(0.0, (u - 0.72) / 0.28) ** 1.35)
            cycle = u * beats
            phase = cycle % 1.0
            # Asymmetric happy wag: brisk lift, brief playful hang, then crisp downward slap onto the mat
            lift = math.sin(phase * math.pi) ** 0.72
            wag_angle = (-4.0 + 74.0 * lift) * env
            if cycle >= 0.85 and phase < 0.30:
                thump_u = phase / 0.30
                thump_strength = max(0.25, env)
        else:
            # Cozy sleepy idle single tail-thump every ~8.5 seconds while dozing on the porch mat
            idle_cyc = (self._time + cr.x * 1.7) % 8.5
            if idle_cyc < 0.78:
                ip = idle_cyc / 0.78
                lift = math.sin(ip * math.pi) ** 0.8
                wag_angle = -2.0 + 38.0 * lift
            elif idle_cyc < 1.12:
                wag_angle = -2.0 * (1.0 - (idle_cyc - 0.78) / 0.34)
                thump_u = (idle_cyc - 0.78) / 0.34
                thump_strength = 0.55

        # Tail base pivot in body_spr pixel space (matches 97/118, 20/69 in Chocolate Lab critter_hound.png)
        piv_u = (1.0 - (97.0 / 118.0)) if flip_x else (97.0 / 118.0)
        piv_v = 20.0 / 69.0
        piv_sx = dx + int(round(bw * piv_u))
        piv_sy = dy + int(round(bh * piv_v))

        # Tail-tip impact coordinates on the woven burlap mat
        tip_u = (1.0 - (88.0 / 118.0)) if flip_x else (88.0 / 118.0)
        tip_v = 44.0 / 69.0
        tip_sx = dx + int(round(bw * tip_u))
        tip_sy = dy + int(round(bh * tip_v))

        # 1. Soft grounded shadow on the burlap mat beneath the lifting tail
        if wag_angle > 6.0:
            lift_f = min(1.0, wag_angle / 72.0)
            sh_w = max(8, int(round(bw * 0.16 * (1.0 - 0.25 * lift_f))))
            sh_h = max(4, int(round(bh * 0.12 * (1.0 - 0.20 * lift_f))))
            sh_a = int(round(76 * (1.0 - 0.45 * lift_f)))
            if sh_a > 6:
                tsh = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
                pygame.draw.ellipse(tsh, (24, 15, 9, sh_a), (0, 0, sh_w, sh_h))
                sh_off_x = int(round((bw * 0.05) * lift_f * (-1 if flip_x else 1)))
                surface.blit(tsh, (tip_sx - sh_w // 2 + sh_off_x, tip_sy - sh_h // 2))

        # 2. Mat-thump shock-arc & gentle warm wool-dust motes on each downward slap
        if thump_u is not None and thump_strength > 0.05:
            fade = (1.0 - thump_u) * thump_strength
            rx = max(4, int(round(4 + 9 * thump_u)))
            ry = max(2, int(round(2 + 4 * thump_u)))
            arc_a = int(round(135 * fade))
            if arc_a > 8:
                arc_s = pygame.Surface((rx * 2 + 4, ry * 2 + 4), pygame.SRCALPHA)
                pygame.draw.ellipse(arc_s, (212, 178, 128, arc_a), (2, 2, rx * 2, ry * 2), 1)
                surface.blit(arc_s, (tip_sx - rx - 2, tip_sy - ry - 2))
            # 3 tiny warm wool-dust specks puffing gently off the burlap mat
            dust_s = pygame.Surface((28, 22), pygame.SRCALPHA)
            dcx, dcy = 14, 15
            for di, (vx, vy) in enumerate(((-7.5, -5.0), (0.5, -7.5), (8.0, -4.5))):
                mx = int(round(dcx + vx * thump_u * (-1 if flip_x else 1)))
                my = int(round(dcy + vy * (thump_u ** 0.75)))
                da = int(round(165 * fade * (0.85 if di == 1 else 0.72)))
                if da > 10:
                    pygame.draw.circle(dust_s, (218, 188, 142, da), (mx, my), 1 if thump_u > 0.45 else 2)
            surface.blit(dust_s, (tip_sx - dcx, tip_sy - dcy))

        # 3. Rotate and blit Shannon's own pivot-centered shaggy painted tail cleanly on his rump
        rot_angle = -wag_angle if flip_x else wag_angle
        rot_tail = pygame.transform.rotozoom(tail_spr, rot_angle, 1.0) if abs(rot_angle) > 0.35 else tail_spr
        surface.blit(rot_tail, (piv_sx - rot_tail.get_width() // 2, piv_sy - rot_tail.get_height() // 2))

