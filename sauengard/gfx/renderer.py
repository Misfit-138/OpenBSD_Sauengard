"""Claustrophobic 3/4 Top-Down 2.5D Dungeon Renderer with Fog-of-War & Torchlight.

Rendering pipeline (strictly viewport-culled for 60 FPS on any map size):
1. Fill background with biome abyss color.
2. Draw visible & explored floor tiles + south-facing 2.5D masonry walls.
3. Draw subtle 4-way A* path preview dots and mouse hover reticle.
4. Draw visible dungeon landmarks/props and OSR stocked room guardians.
5. Draw player (with smooth tile-to-tile interpolation), active allies, and
   the active monster token during turn-based combat.
6. Composite flickering radial torchlight falloff + dark claustrophobic vignette.
7. Optional Tab-toggled translucent automap (disabled in uncharted Pits).
"""

from __future__ import annotations

from collections import deque
import math
import random
from typing import Any
import zlib

import pygame

from sauengard.core.dungeon_gen import PIT_ARCHETYPES
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.lighting import DungeonLightingEngine, point_in_visibility_polygon


def draw_hero_aura_fx(
    surface: pygame.Surface,
    center_x: int,
    foot_y: int,
    ts: int,
    aura_fx: dict[str, Any] | None,
) -> None:
    """Render grounded grimdark potion shimmer or regal antique-gold level-up light column on the hero."""
    if not aura_fx:
        return
    age = max(0.0, float(aura_fx.get("age", 0.0)))
    dur = max(0.20, float(aura_fx.get("duration", 0.65)))
    if age >= dur:
        return
    u = max(0.0, min(1.0, age / dur))
    kind = str(aura_fx.get("kind") or "potion_heal")
    raw_col = aura_fx.get("color")
    if isinstance(raw_col, (tuple, list)) and len(raw_col) >= 3:
        col = (int(raw_col[0]), int(raw_col[1]), int(raw_col[2]))
    else:
        col = (244, 206, 112)

    if kind == "level_up":
        # Regal, restrained ascending antique-gold + pale-Wyrd column of light (~1.48s)
        if u < 0.18:
            env = u / 0.18
        elif u < 0.62:
            env = 1.0
        else:
            env = max(0.0, (1.0 - u) / 0.38)
        env = env * env * (3.0 - 2.0 * env)  # smoothstep
        if env <= 0.02:
            return

        col_w = max(54, int(ts * 1.15))
        col_h = max(130, int(ts * 2.55))
        layer = pygame.Surface((col_w, col_h), pygame.SRCALPHA)
        lcx = col_w // 2
        base_y = col_h - 14

        # Soft concentric warm antique-gold ground halo beneath the hero's boots
        for ri, (rx, ry, a_max) in enumerate(((int(ts * 0.44), 10, 46), (int(ts * 0.31), 7, 74), (int(ts * 0.18), 4, 96))):
            grow = 1.0 + 0.14 * u
            erx = max(4, int(round(rx * grow)))
            ery = max(2, int(round(ry * grow)))
            a = int(round(a_max * env))
            if a > 3:
                pygame.draw.ellipse(layer, (*col, a), (lcx - erx, base_y - ery, erx * 2, ery * 2))
        ring_rx = int(round(ts * (0.28 + 0.24 * u)))
        ring_ry = max(3, int(round(ring_rx * 0.30)))
        ring_a = int(round(135 * env * (1.0 - u * 0.45)))
        if ring_a > 4:
            pygame.draw.ellipse(
                layer,
                (252, 232, 164, ring_a),
                (lcx - ring_rx, base_y - ring_ry, ring_rx * 2, ring_ry * 2),
                1,
            )

        # Vertical translucent light shaft tapering gracefully upward with subtle Wyrd-silver core
        beam_h = int(round((col_h - 18) * min(1.0, 0.42 + u * 1.35)))
        strip_steps = 16
        for si in range(strip_steps):
            frac_h = si / float(strip_steps)
            sy0 = base_y - int(round(beam_h * (si + 1) / float(strip_steps)))
            sy1 = base_y - int(round(beam_h * frac_h))
            sh = max(1, sy1 - sy0)
            v_fade = (1.0 - frac_h) ** 1.35
            taper = 1.0 - frac_h * 0.32
            # Outer antique-gold veil
            ow = max(6, int(round(ts * 0.62 * taper)))
            oa = int(round(36 * env * v_fade))
            if oa > 2:
                pygame.draw.rect(layer, (238, 190, 96, oa), (lcx - ow // 2, sy0, ow, sh))
            # Inner pale cream-gold shaft
            iw = max(3, int(round(ts * 0.30 * taper)))
            ia = int(round(72 * env * v_fade))
            if ia > 2:
                pygame.draw.rect(layer, (252, 234, 178, ia), (lcx - iw // 2, sy0, iw, sh))
            # Hairline pale-Wyrd silver-cyan axial filament
            fw = max(1, int(round(ts * 0.09 * taper)))
            fa = int(round(58 * env * v_fade))
            if fa > 2:
                pygame.draw.rect(layer, (186, 232, 238, fa), (lcx - fw // 2, sy0, fw, sh))

        # Delicate rising antique-gold & Wyrd-silver flecks drifting quietly up the shaft
        for mi in range(11):
            m_phase = (u * 1.35 + mi * 0.19) % 1.0
            m_env = math.sin(m_phase * math.pi) * env
            ma = int(round(195 * m_env))
            if ma <= 8:
                continue
            angle = mi * 1.9 + u * 2.4
            mx = lcx + int(round(math.sin(angle) * (ts * 0.24) * (1.0 - m_phase * 0.25)))
            my = base_y - 4 - int(round(m_phase * (beam_h * 0.92)))
            mcol = (196, 238, 244, ma) if (mi % 4 == 0) else (255, 228, 148, ma)
            rad = 2 if (mi % 3 == 0 and m_env > 0.55) else 1
            pygame.draw.circle(layer, mcol, (mx, my), rad)

        surface.blit(layer, (center_x - lcx, foot_y - base_y))
        return

    # Tactile Potion / Belt Shimmer (~0.65s): crisp upward translucent veil & fine rising droplets
    env = math.sin(u * math.pi)
    if env <= 0.02:
        return
    w = max(48, int(ts * 0.96))
    h = max(76, int(ts * 1.48))
    layer = pygame.Surface((w, h), pygame.SRCALPHA)
    lcx = w // 2
    base_y = h - 10

    # Expanding soft ground ring at the hero's feet
    rx = max(8, int(round(ts * (0.24 + 0.18 * u))))
    ry = max(3, int(round(rx * 0.34)))
    ring_a = int(round(135 * env))
    fill_a = int(round(48 * env))
    pygame.draw.ellipse(layer, (*col, fill_a), (lcx - rx, base_y - ry, rx * 2, ry * 2))
    pygame.draw.ellipse(layer, (min(255, col[0] + 30), min(255, col[1] + 30), min(255, col[2] + 30), ring_a), (lcx - rx, base_y - ry, rx * 2, ry * 2), 1)

    # Translucent ascending shimmer wrap hugging the hero silhouette
    veil_top = base_y - int(round(ts * (0.38 + 0.72 * u)))
    veil_h = max(14, int(round(ts * 0.54)))
    veil_w = max(16, int(round(ts * 0.50)))
    for si in range(7):
        sf = si / 6.0
        sy_s = veil_top + int(round(sf * veil_h))
        if sy_s > base_y:
            continue
        sh_s = max(2, veil_h // 6 + 1)
        sa = int(round(58 * env * math.sin(sf * math.pi)))
        if sa > 3:
            sw_s = max(6, int(round(veil_w * (0.75 + 0.25 * math.sin(sf * math.pi)))))
            pygame.draw.ellipse(layer, (*col, sa), (lcx - sw_s // 2, sy_s, sw_s, sh_s + 2))

    # 8 fine ascending pinpoint droplets spiraling cleanly upward around the hero
    bright = (min(255, col[0] + 48), min(255, col[1] + 48), min(255, col[2] + 48))
    for mi in range(8):
        m_u = (u * 1.28 + mi * 0.11) % 1.0
        m_a = int(round(215 * env * math.sin(m_u * math.pi)))
        if m_a <= 8:
            continue
        ang = mi * 0.95 + u * 4.2
        mx = lcx + int(round(math.cos(ang) * ts * (0.19 + 0.08 * (mi % 2))))
        my = base_y - 3 - int(round(m_u * ts * 1.12))
        pygame.draw.circle(layer, (*bright, m_a), (mx, my), 2 if (mi % 3 == 0) else 1)

    surface.blit(layer, (center_x - lcx, foot_y - base_y))


class DungeonRenderer:
    """Renders the 3/4 top-down 2.5D dungeon viewport and manages smooth camera tracking."""

    def __init__(self, assets: AssetManager) -> None:
        self.assets = assets
        self.ts = assets.tile_size

        # Visual player position in floating-point tile coordinates (smoothly lerped)
        self.visual_x: float = 0.0
        self.visual_y: float = 0.0
        self.glide_speed: float = 3.6  # Constant-velocity tile glide (tiles/sec, zero ease-out lilt!)
        self.cam_x: float = 0.0
        self.cam_y: float = 0.0
        self._camera_dock_offset_px: float = 0.0
        self._target_dock_offset_px: float = 0.0
        self._hero_prop_shift_px: list[float] = [0.0, 0.0]
        self._initialized: bool = False
        self._last_floor_key: str = ""
        self._time: float = 0.0
        # Full 8-way compass sprite facing ('n','ne','e','se','s','sw','w','nw') + legacy facing_left mirror
        self.facing_dir: str = "se"
        self.facing_left: bool = False
        self._prev_player_x: int | None = None
        self._prev_player_y: int | None = None

        # Single-file companion breadcrumb trail & smooth per-ally positions/8-way facing/walk cadence
        self._hero_trail: list[tuple[int, int]] = []
        self._ally_visual_pos: dict[str, list[float]] = {}
        self._ally_facing_left: dict[str, bool] = {}
        self._ally_facing_dir: dict[str, str] = {}
        self._ally_walk_phase: dict[str, float] = {}
        self._ally_walk_grace: dict[str, float] = {}

        # Continuous 8-frame hero walking animation cadence (zero tile-boundary stutter!)
        self._walk_phase: float = 0.0
        self._walk_grace: float = 0.0
        self.walk_cycles_per_sec: float = 1.65
        self._locked_combat_tile: tuple[int, int] | None = None

        # Smooth sprite-only elastic wall-bump cushion (never jerks the camera!)
        self._bump_dx: float = 0.0
        self._bump_dy: float = 0.0
        self._bump_timer: float = 0.0
        self._bump_duration: float = 0.22
        self._bump_amplitude_px: float = 6.5

        # Pre-built dark vignette, radial lightmap punch/glow caches, architectural/decal caches, & low-HP vignette
        self._vignette_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._radial_punch_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._radial_glow_cache: dict[tuple[int, tuple[int, int, int], int], pygame.Surface] = {}
        self._contact_shadow_cache: dict[tuple[int, int, int], pygame.Surface] = {}
        self._entity_pop_cache: dict[tuple[int, int, int], tuple[pygame.Surface, pygame.Surface]] = {}
        self._floor_decal_cache: dict[tuple[str, int, int], pygame.Surface] = {}
        self._wall_detail_cache: dict[tuple[str, int], pygame.Surface] = {}
        self._automap_folio_cache: dict[tuple[Any, ...], pygame.Surface] = {}
        self._automap_title_font: pygame.font.Font | None = None
        self._automap_micro_font: pygame.font.Font | None = None
        self._low_hp_vignette_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._web_overlay_cache: dict[tuple[int, int], pygame.Surface] = {}
        # Cached zero-allocation scratch surfaces for post-lightmap Wyrd-Sight fringe cues
        self._fringe_shadow_scratch: pygame.Surface | None = None
        self._fringe_eye_scratch: pygame.Surface | None = None
        self._fringe_glint_scratch: pygame.Surface | None = None
        # Deterministic micro-atmosphere particles across all dungeon biomes (zero per-frame list allocations)
        mote_rng = random.Random(1982)
        self._biome_motes: list[tuple[float, float, float, float, float, int]] = [
            (
                mote_rng.random(),
                mote_rng.random(),
                mote_rng.uniform(-9.0, 9.0),
                mote_rng.uniform(-11.0, 11.0),
                mote_rng.uniform(0.0, math.tau),
                mote_rng.randint(0, 3),
            )
            for _ in range(28)
        ]
        self._font_small: pygame.font.Font | None = None
        self._font_tiny: pygame.font.Font | None = None
        # Smooth 2D dynamic lighting, vertex-corner visibility polygon & persistent soft fog-of-war
        self.lighting = DungeonLightingEngine(self.ts)
        # Harmless ambient dungeon fauna (8-dir sparse floor rats + Pit-only overhead bats; zero collision/HP)
        self._critter_floor_key: str | None = None
        self._dungeon_rats: list[dict[str, Any]] = []
        self._dungeon_bats: list[dict[str, Any]] = []
        self._bat_spawn_timer: float = 0.0
        self._rat_sfx_cooldown: float = 0.0
        self._pending_ambient_sfx: list[tuple[str, float]] = []
        self._critter_rng: random.Random = random.Random(1842)
        # Level 20 Long Hallway fleeing triad (crawling broken-backed skeletons, panicked rats, pale soul-wisps)
        self._hallway_refugees: list[dict[str, Any]] = []
        self._refugee_timers: dict[str, float] = {"skeleton": 6.0, "rat": 4.0, "wisp": 7.0}
        # Rare one-off dungeon Easter egg: Pee-wee calm patrol visual state & subtle under-heel dust
        self._peewee_vis: dict[str, Any] | None = None
        self._peewee_dust: list[dict[str, float]] = []
        # Pre-baked architectural floor canvases for handcrafted boss lairs (zero per-frame allocations)
        self._lair_floor_cache: dict[tuple[str, int], pygame.Surface] = {}
        # Legacy dim_overlay retained only for backward compatibility with external helpers; unused by draw()
        self._dim_overlay = pygame.Surface((self.ts, self.ts), pygame.SRCALPHA)
        self._dim_overlay.fill((5, 4, 8, 224))
        self._shade_scratch = pygame.Surface((self.ts, self.ts), pygame.SRCALPHA)

        # Directional wall-to-floor ambient occlusion shadows (soft multi-step gradient)
        self._sh_north = pygame.Surface((self.ts, 14), pygame.SRCALPHA)
        for row in range(14):
            a = int(145 * ((14 - row) / 14.0) ** 1.5)
            pygame.draw.line(self._sh_north, (0, 0, 0, a), (0, row), (self.ts, row))
        self._sh_west = pygame.Surface((8, self.ts), pygame.SRCALPHA)
        for col in range(8):
            a = int(85 * ((8 - col) / 8.0) ** 1.4)
            pygame.draw.line(self._sh_west, (0, 0, 0, a), (col, 0), (col, self.ts))
        self._sh_east = pygame.Surface((8, self.ts), pygame.SRCALPHA)
        for col in range(8):
            a = int(85 * ((col + 1) / 8.0) ** 1.4)
            pygame.draw.line(self._sh_east, (0, 0, 0, a), (col, 0), (col, self.ts))

    @staticmethod
    def _delta_to_dir8(dx: int, dy: int) -> str | None:
        """Convert any non-zero tile step delta (dx, dy) into an 8-way compass facing."""
        sx = 1 if dx > 0 else (-1 if dx < 0 else 0)
        sy = 1 if dy > 0 else (-1 if dy < 0 else 0)
        return {
            (0, -1): "n",
            (1, -1): "ne",
            (1, 0): "e",
            (1, 1): "se",
            (0, 1): "s",
            (-1, 1): "sw",
            (-1, 0): "w",
            (-1, -1): "nw",
        }.get((sx, sy))

    @staticmethod
    def _float_delta_to_dir8(dx: float, dy: float) -> str | None:
        """Convert any continuous world-space vector `(dx, dy)` into an 8-way compass facing."""
        if math.hypot(dx, dy) < 0.05:
            return None
        octant = int(round(math.degrees(math.atan2(dy, dx)) / 45.0)) % 8
        return ("e", "se", "s", "sw", "w", "nw", "n", "ne")[octant]

    def _set_facing(self, direction: str | None) -> None:
        if not direction:
            return
        self.facing_dir = direction
        if direction in ("w", "nw", "sw"):
            self.facing_left = True
        elif direction in ("e", "ne", "se"):
            self.facing_left = False

    def _get_font(self) -> pygame.font.Font:
        """Lazily load and cache the compact Gothic serif font used for floating combat text and badges."""
        if self._font_small is None:
            gothica = self.assets.data.root / "assets" / "fonts" / "Gothica-Book.ttf"
            if gothica.is_file():
                try:
                    f = pygame.font.Font(str(gothica), 14)
                    f.set_bold(True)
                    self._font_small = f
                    return self._font_small
                except pygame.error:
                    pass
            self._font_small = pygame.font.SysFont("serif", 14, bold=True)
        return self._font_small

    def _get_tiny_font(self) -> pygame.font.Font:
        """Lazily load and cache the micro-sized font used for companion recovery badges and automap labels."""
        if self._font_tiny is None:
            gothica = self.assets.data.root / "assets" / "fonts" / "Gothica-Book.ttf"
            if gothica.is_file():
                try:
                    f = pygame.font.Font(str(gothica), 10)
                    f.set_bold(True)
                    self._font_tiny = f
                    return self._font_tiny
                except pygame.error:
                    pass
            self._font_tiny = pygame.font.SysFont("serif", 10, bold=True)
        return self._font_tiny

    def _bfs_walkable_tiles(
        self,
        engine: GameEngine,
        origin: tuple[int, int],
        *,
        limit: int = 24,
        avoid: set[tuple[int, int]] | None = None,
    ) -> list[tuple[int, int]]:
        """Collect nearby walkable tiles ordered by BFS step distance from `origin`."""
        floor = engine.floor
        if floor is None:
            return []
        blocked = avoid or set()
        seen: set[tuple[int, int]] = {origin}
        q: deque[tuple[int, int]] = deque([origin])
        out: list[tuple[int, int]] = []
        while q and len(out) < limit:
            cx, cy = q.popleft()
            for dx, dy in ((0, 1), (-1, 0), (1, 0), (0, -1), (-1, 1), (1, 1), (-1, -1), (1, -1)):
                nx, ny = cx + dx, cy + dy
                if (nx, ny) in seen or (nx, ny) in blocked:
                    continue
                if not floor.is_walkable(nx, ny):
                    continue
                if dx != 0 and dy != 0:
                    if not (floor.is_walkable(cx + dx, cy) and floor.is_walkable(cx, cy + dy)):
                        continue
                seen.add((nx, ny))
                out.append((nx, ny))
                q.append((nx, ny))
        return out

    def _seed_trail_behind_player(self, engine: GameEngine) -> None:
        """Seed a clean single-file walkable trail behind the hero on floor entry or recruitment."""
        if engine.player is None or engine.floor is None:
            self._hero_trail = []
            return
        origin = (engine.player.x, engine.player.y)
        nearby = self._bfs_walkable_tiles(engine, origin, limit=12)
        self._hero_trail = nearby[:8]

    def _compute_ally_targets(
        self,
        engine: GameEngine,
        m_tile: tuple[int, int] | None,
    ) -> dict[str, tuple[int, int]]:
        """Compute exact tile targets for every active companion.

        - Exploration: strict single-file breadcrumb trail behind the hero (1, 2, 3, 4 tiles back).
        - Combat in an open room: melee allies fan out to open flanking tiles around the enemy while
          Vozzbozz (caster) holds a crisp ranged spot 1-2 tiles back.
        - Combat in a narrow 1-tile corridor: allies queue single-file on walkable corridor tiles
          behind the hero, facing the enemy.
        """
        if engine.player is None or engine.floor is None:
            return {}
        p = engine.player
        floor = engine.floor
        allies = p.active_allies()
        if not allies:
            return {}

        p_tile = (p.x, p.y)
        targets: dict[str, tuple[int, int]] = {}
        used: set[tuple[int, int]] = {p_tile}
        if m_tile is not None:
            used.add(m_tile)
        if floor.level == 20 and floor.handcrafted:
            used.add((9, 3))
            used.add((9, 4))  # Keep Queen Jannbrielle's Bone & Obsidian High Throne clear!
        elif floor.level == 26 and floor.handcrafted:
            used.add((9, 3))  # Keep Northern Cyclotrode Rift Arch clear!

        # Ensure we always have enough distinct walkable trail slots behind the hero
        clean_trail = [t for t in self._hero_trail if t not in used and floor.is_walkable(t[0], t[1])]
        if len(clean_trail) < len(allies):
            extra = self._bfs_walkable_tiles(engine, p_tile, limit=16, avoid=used | set(clean_trail))
            clean_trail.extend(extra)

        if m_tile is None:
            # Wide Boss Hallways / Sanctums (Depths 20, 24, 25, 26) AND wide 3..5-tile procedural avenues/vaults (Depths 12+):
            # Fan the Fellowship out ABREAST alongside the hero when flanking floor space is open!
            wide_here = (
                (floor.handcrafted and floor.level in (20, 24, 25, 26))
                or (
                    not floor.is_pit
                    and floor.level >= 12
                    and floor.is_walkable(p.x - 1, p.y)
                    and floor.is_walkable(p.x + 1, p.y)
                )
            )
            if wide_here:
                abreast_order = {"torbron": (-1, 0), "sikira": (1, 0), "magnus": (-2, 1), "vozzbozz": (2, 1)}
                fallback_offsets = [(-1, 0), (1, 0), (-2, 1), (2, 1), (-1, 1), (1, 1), (0, 1)]
                for idx, ally in enumerate(allies):
                    pref = abreast_order.get(ally.id)
                    cands = ([pref] if pref is not None else []) + fallback_offsets
                    placed = False
                    for ox, oy in cands:
                        cand = (p.x + ox, p.y + oy)
                        if cand not in used and floor.is_walkable(cand[0], cand[1]):
                            targets[ally.id] = cand
                            used.add(cand)
                            placed = True
                            break
                    if not placed:
                        for t_tile in clean_trail:
                            if t_tile not in used:
                                targets[ally.id] = t_tile
                                used.add(t_tile)
                                placed = True
                                break
                    if not placed:
                        targets[ally.id] = p_tile
                return targets

            # Exploration: crisp single-file march behind the hero!
            for idx, ally in enumerate(allies):
                if idx < len(clean_trail):
                    tile = clean_trail[idx]
                    targets[ally.id] = tile
                    used.add(tile)
                else:
                    targets[ally.id] = p_tile
            return targets

        # Combat formation: find open flanking tiles around the enemy vs single-file corridor queue behind hero
        mx, my = m_tile
        flank_candidates: list[tuple[int, int]] = []
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0), (-1, -1), (1, -1), (-1, 1), (1, 1)):
            tx, ty = mx + dx, my + dy
            if (tx, ty) in used or not floor.is_walkable(tx, ty):
                continue
            if dx != 0 and dy != 0:
                if not (floor.is_walkable(mx + dx, my) and floor.is_walkable(mx, my + dy)):
                    continue
            flank_candidates.append((tx, ty))
        # Prefer flanking tiles closest to the hero (same room / side) so allies don't wrap behind walls
        flank_candidates.sort(key=lambda t: (abs(t[0] - p.x) + abs(t[1] - p.y), abs(t[0] - mx) + abs(t[1] - my)))

        # Rear-line walkable queue (for Vozzbozz or tight 1-tile corridors) sorted away from enemy
        rear_candidates = self._bfs_walkable_tiles(engine, p_tile, limit=20, avoid={m_tile})
        rear_queue = [t for t in rear_candidates if t not in used]
        # In a corridor or behind the hero, prefer tiles behind/beside hero (further from enemy than hero is)
        hero_m_dist = abs(p.x - mx) + abs(p.y - my)
        rear_queue.sort(
            key=lambda t: (
                0 if (abs(t[0] - mx) + abs(t[1] - my)) >= hero_m_dist else 1,
                abs(t[0] - p.x) + abs(t[1] - p.y),
            )
        )

        # Assign standing melee allies to flanking tiles, caster to rear-mid, and retreating allies to safe rear tiles
        melee_allies = [a for a in allies if not a.uses_quantum_spells and not a.retreating]
        caster_allies = [a for a in allies if a.uses_quantum_spells and not a.retreating]
        retreating_allies = [a for a in allies if a.retreating]

        for ally in melee_allies:
            chosen: tuple[int, int] | None = None
            for cand in flank_candidates:
                if cand not in used:
                    chosen = cand
                    break
            if chosen is None:
                for cand in rear_queue:
                    if cand not in used:
                        chosen = cand
                        break
            if chosen is None and clean_trail:
                for cand in clean_trail:
                    if cand not in used:
                        chosen = cand
                        break
            targets[ally.id] = chosen or p_tile
            if chosen is not None:
                used.add(chosen)

        # Assign ranged caster (Vozzbozz) to a clean rear/ranged tile 1-2 steps back, or open flank if cramped
        for ally in caster_allies:
            chosen = None
            for cand in rear_queue:
                if cand not in used:
                    chosen = cand
                    break
            if chosen is None:
                for cand in flank_candidates:
                    if cand not in used:
                        chosen = cand
                        break
            targets[ally.id] = chosen or p_tile
            if chosen is not None:
                used.add(chosen)

        # Retreating/recovering allies step 1-2 tiles back behind the hero (staying in torchlight, 100% opaque!)
        safe_rear = sorted(
            [t for t in rear_queue if t not in used],
            key=lambda t: (
                0 if (abs(t[0] - mx) + abs(t[1] - my)) > hero_m_dist else 1,
                abs(t[0] - p.x) + abs(t[1] - p.y),
            ),
        )
        for ally in retreating_allies:
            chosen = None
            for cand in safe_rear:
                if cand not in used:
                    chosen = cand
                    break
            if chosen is None:
                for cand in rear_queue:
                    if cand not in used:
                        chosen = cand
                        break
            if chosen is None:
                for cand in flank_candidates:
                    if cand not in used:
                        chosen = cand
                        break
            targets[ally.id] = chosen or p_tile
            if chosen is not None:
                used.add(chosen)

        return targets

    def ally_combat_tiles(self, engine: GameEngine) -> dict[str, tuple[int, int]]:
        """Public helper returning each active ally's current tactical tile (for combat VFX origins)."""
        m_tile: tuple[int, int] | None = None
        if engine.active_monster is not None:
            m_tile = self._resolve_combat_monster_tile(engine)
        elif engine.last_combat_tile is not None:
            m_tile = engine.last_combat_tile
        return self._compute_ally_targets(engine, m_tile)

    def snap_to_player(
        self,
        engine: GameEngine,
        *,
        combat_tile: tuple[int, int] | None = None,
    ) -> None:
        """Immediately snap visual position, companions, & camera to player (e.g., floor change/teleport/climax)."""
        if engine.player is None:
            return
        self._locked_combat_tile = combat_tile
        self.visual_x = float(engine.player.x)
        self.visual_y = float(engine.player.y)
        self._prev_player_x = engine.player.x
        self._prev_player_y = engine.player.y
        self.cam_x = self.visual_x * self.ts + self.ts * 0.5
        self.cam_y = self.visual_y * self.ts + self.ts * 0.5
        self._initialized = True
        self._walk_grace = 0.0
        self._bump_timer = 0.0
        self.glide_speed: float = 3.6  # Constant-velocity tile glide (tiles/sec, zero ease-out lilt!)
        if combat_tile is not None:
            face_q = self._delta_to_dir8(combat_tile[0] - engine.player.x, combat_tile[1] - engine.player.y)
            if face_q is not None:
                self._set_facing(face_q)
        if engine.floor is not None:
            self._last_floor_key = engine.floor.floor_key
        self._seed_trail_behind_player(engine)
        self._ally_visual_pos.clear()
        self._ally_facing_left.clear()
        self._ally_facing_dir.clear()
        self._ally_walk_phase.clear()
        self._ally_walk_grace.clear()
        targets = self._compute_ally_targets(engine, combat_tile)
        prev_pt = (float(engine.player.x), float(engine.player.y))
        for idx, (aid, (tx, ty)) in enumerate(targets.items()):
            self._ally_visual_pos[aid] = [float(tx), float(ty)]
            if combat_tile is not None:
                d8 = self._float_delta_to_dir8(combat_tile[0] - tx, combat_tile[1] - ty) or self.facing_dir
            else:
                d8 = self._float_delta_to_dir8(prev_pt[0] - tx, prev_pt[1] - ty) or self.facing_dir
            self._ally_facing_dir[aid] = d8
            self._ally_facing_left[aid] = d8 in ("w", "nw", "sw")
            self._ally_walk_phase[aid] = (idx * 0.23) % 1.0
            self._ally_walk_grace[aid] = 0.0
            prev_pt = (float(tx), float(ty))
        self._sync_dungeon_critters(engine)

    def is_gliding(self, engine: GameEngine) -> bool:
        """Return True while the hero sprite is actively gliding toward the current logical tile."""
        if engine.player is None:
            return False
        return (
            abs(engine.player.x - self.visual_x) > 1e-4
            or abs(engine.player.y - self.visual_y) > 1e-4
        )

    def current_walk_frame(self, engine: GameEngine | None = None) -> int:
        """Return 0 when standing idle, or 1..WALK_CYCLE_FRAMES while actively walking."""
        if engine is not None and engine.mode != GameMode.EXPLORING:
            return 0
        if self._walk_grace <= 0.0:
            return 0
        from sauengard.gfx.paperdoll import WALK_CYCLE_FRAMES

        return 1 + (int(self._walk_phase * WALK_CYCLE_FRAMES) % WALK_CYCLE_FRAMES)

    def current_ally_walk_frame(self, ally_id: str) -> int:
        """Return 0 when standing idle, or 1..ALLY_WALK_FRAMES while the companion is striding."""
        if self._ally_walk_grace.get(ally_id, 0.0) <= 0.0:
            return 0
        from sauengard.gfx.ally_anim import ALLY_WALK_FRAMES

        phase = self._ally_walk_phase.get(ally_id, 0.0)
        return 1 + (int(phase * ALLY_WALK_FRAMES) % ALLY_WALK_FRAMES)

    def trigger_wall_bump(self, dx: int, dy: int) -> None:
        """Start a smooth, damped sprite-only nudge toward a wall so collision feels soft, never jarring."""
        step_dir = self._delta_to_dir8(dx, dy)
        if step_dir is not None:
            self._set_facing(step_dir)
        mag = math.hypot(dx, dy)
        if mag <= 1e-6:
            return
        self._bump_dx = dx / mag
        self._bump_dy = dy / mag
        self._bump_timer = self._bump_duration
        # Settle smoothly out of stride rather than marching in place against stone
        self._walk_grace = 0.0

    def wall_bump_offset_px(self) -> tuple[int, int]:
        """Return current sprite-only elastic wall-bump pixel offset (camera stays rock-steady)."""
        if self._bump_timer <= 0.0 or self._bump_duration <= 1e-6:
            return (0, 0)
        p = max(0.0, min(1.0, 1.0 - (self._bump_timer / self._bump_duration)))
        if p < 0.35:
            # Soft ease-out lean into the stone over first 35% (~75ms)
            k = math.sin((p / 0.35) * (math.pi * 0.5))
        else:
            # Smooth cushioned rebound back to tile center over remaining 65% (~145ms)
            u = (p - 0.35) / 0.65
            k = math.cos(u * (math.pi * 0.5)) ** 1.4
        return (
            int(round(self._bump_dx * self._bump_amplitude_px * k)),
            int(round(self._bump_dy * self._bump_amplitude_px * k)),
        )

    def _update_allies(self, engine: GameEngine, dt: float) -> None:
        """Smoothly glide recruited allies along their single-file trail or tactical combat formation."""
        if engine.player is None or engine.floor is None:
            return
        allies = engine.player.active_allies()
        if not allies:
            self._ally_visual_pos.clear()
            self._ally_facing_dir.clear()
            self._ally_walk_phase.clear()
            self._ally_walk_grace.clear()
            return
        m_tile: tuple[int, int] | None = None
        if self._locked_combat_tile is not None:
            m_tile = self._locked_combat_tile
        elif engine.mode in (GameMode.COMBAT, GameMode.PROMPT) and engine.active_monster is not None:
            m_tile = self._resolve_combat_monster_tile(engine)
        targets = self._compute_ally_targets(engine, m_tile)
        ally_speed = self.glide_speed * (1.55 if m_tile is not None else 1.12)
        step = ally_speed * dt
        active_ids = {a.id for a in allies}
        for stale in [k for k in self._ally_visual_pos if k not in active_ids]:
            self._ally_visual_pos.pop(stale, None)
            self._ally_facing_left.pop(stale, None)
            self._ally_facing_dir.pop(stale, None)
            self._ally_walk_phase.pop(stale, None)
            self._ally_walk_grace.pop(stale, None)

        for idx, ally in enumerate(allies):
            tx, ty = targets.get(ally.id, (engine.player.x, engine.player.y))
            if ally.id not in self._ally_visual_pos:
                self._ally_visual_pos[ally.id] = [float(tx), float(ty)]
                self._ally_facing_left[ally.id] = self.facing_left
                self._ally_facing_dir[ally.id] = self.facing_dir
                self._ally_walk_phase[ally.id] = (idx * 0.23) % 1.0
                self._ally_walk_grace[ally.id] = 0.0
                continue
            pos = self._ally_visual_pos[ally.id]
            adx = tx - pos[0]
            ady = ty - pos[1]
            adist = math.hypot(adx, ady)
            if adist > 4.5:
                pos[0], pos[1] = float(tx), float(ty)
                self._ally_walk_grace[ally.id] = 0.0
                self._ally_facing_dir[ally.id] = self.facing_dir
            elif adist > 1e-4:
                # Advance companion's individual walking stride cadence & true 8-way travel facing!
                stride_rate = self.walk_cycles_per_sec * (1.18 if m_tile is not None else 1.0)
                self._ally_walk_phase[ally.id] = (self._ally_walk_phase.get(ally.id, idx * 0.23) + dt * stride_rate) % 1.0
                self._ally_walk_grace[ally.id] = 0.09
                move_dir = self._float_delta_to_dir8(adx, ady)
                if move_dir is not None:
                    self._ally_facing_dir[ally.id] = move_dir
                    if move_dir in ("w", "nw", "sw"):
                        self._ally_facing_left[ally.id] = True
                    elif move_dir in ("e", "ne", "se"):
                        self._ally_facing_left[ally.id] = False
                if adist <= step:
                    pos[0], pos[1] = float(tx), float(ty)
                else:
                    pos[0] += (adx / adist) * step
                    pos[1] += (ady / adist) * step
            else:
                self._ally_walk_grace[ally.id] = max(0.0, self._ally_walk_grace.get(ally.id, 0.0) - dt)
                if m_tile is None:
                    # Face the hero or companion directly ahead in the single-file line after rounding a corner
                    if idx == 0:
                        lead_x, lead_y = float(engine.player.x), float(engine.player.y)
                    else:
                        prev_id = allies[idx - 1].id
                        prev_p = self._ally_visual_pos.get(prev_id, [float(engine.player.x), float(engine.player.y)])
                        lead_x, lead_y = prev_p[0], prev_p[1]
                    look_dir = self._float_delta_to_dir8(lead_x - pos[0], lead_y - pos[1])
                    if look_dir is not None:
                        self._ally_facing_dir[ally.id] = look_dir
                        if look_dir in ("w", "nw", "sw"):
                            self._ally_facing_left[ally.id] = True
                        elif look_dir in ("e", "ne", "se"):
                            self._ally_facing_left[ally.id] = False
            if m_tile is not None:
                c_dir = self._float_delta_to_dir8(m_tile[0] - pos[0], m_tile[1] - pos[1])
                if c_dir is not None:
                    self._ally_facing_dir[ally.id] = c_dir
                    if c_dir in ("w", "nw", "sw"):
                        self._ally_facing_left[ally.id] = True
                    elif c_dir in ("e", "ne", "se"):
                        self._ally_facing_left[ally.id] = False

    def update(self, engine: GameEngine, dt: float) -> float:
        """Advance constant-velocity glide, walk cycle, single-file allies, wall-bump cushion, and locked camera.

        Returns leftover `dt` (in seconds) when arriving at the target tile mid-frame so seamless
        held/A* movement can immediately continue onto the next tile with zero hitch.
        """
        self._time += dt
        if self._bump_timer > 0.0:
            self._bump_timer = max(0.0, self._bump_timer - dt)

        if engine.player is None or engine.floor is None:
            self._walk_grace = 0.0
            return 0.0

        # Snap instantaneously on floor transitions or teleports (> 2 tiles jump)
        dx = engine.player.x - self.visual_x
        dy = engine.player.y - self.visual_y
        dist = math.hypot(dx, dy)
        if not self._initialized or engine.floor.floor_key != self._last_floor_key or dist > 2.2:
            self.snap_to_player(engine)
            return 0.0

        # Track true 8-way facing & record breadcrumb trail on every cardinal or diagonal dungeon step
        if self._prev_player_x is not None and self._prev_player_y is not None:
            moved = (engine.player.x != self._prev_player_x or engine.player.y != self._prev_player_y)
            if moved:
                old_tile = (self._prev_player_x, self._prev_player_y)
                new_tile = (engine.player.x, engine.player.y)
                # Prepend vacated tile to trail (deduplicated) so allies follow single-file in exact footsteps!
                self._hero_trail = [old_tile] + [t for t in self._hero_trail if t != old_tile and t != new_tile]
                if len(self._hero_trail) > 12:
                    self._hero_trail = self._hero_trail[:12]
            step_dir = self._delta_to_dir8(
                engine.player.x - self._prev_player_x,
                engine.player.y - self._prev_player_y,
            )
            if step_dir is not None:
                self._set_facing(step_dir)
                # Starting a real step smoothly cancels any lingering wall-bump cushion
                self._bump_timer = 0.0
        self._prev_player_x = engine.player.x
        self._prev_player_y = engine.player.y

        leftover_dt = 0.0
        step = self.glide_speed * dt
        if dist > 1e-4:
            # Advance continuous 8-frame walking stride smoothly across tile boundaries
            self._walk_phase = (self._walk_phase + dt * self.walk_cycles_per_sec) % 1.0
            self._walk_grace = 0.09
            if dist <= step:
                if step > 1e-6:
                    leftover_dt = dt * max(0.0, 1.0 - (dist / step))
                self.visual_x = float(engine.player.x)
                self.visual_y = float(engine.player.y)
            else:
                self.visual_x += (dx / dist) * step
                self.visual_y += (dy / dist) * step
        else:
            self._walk_grace = max(0.0, self._walk_grace - dt)

        # Smoothly glide companions along single-file trail or into tactical combat lineup
        self._update_allies(engine, dt)

        # Smoothly lift the dungeon camera when a bottom-docked choice drawer is open so Hero + Prop stay centered above it!
        ease_cam = min(1.0, dt * 11.0)
        self._camera_dock_offset_px += (self._target_dock_offset_px - self._camera_dock_offset_px) * ease_cam
        if abs(self._target_dock_offset_px - self._camera_dock_offset_px) < 0.4:
            self._camera_dock_offset_px = self._target_dock_offset_px

        # Smoothly step the hero slightly beside an active floor prop (Fallen Adventurer, Altar, Cube, Chest)
        # instead of standing squarely on top of its 3D artwork!
        if self._standing_on_visible_prop(engine):
            tgt_sx = 22.0 if self.facing_left else -22.0
            tgt_sy = 10.0
        else:
            tgt_sx, tgt_sy = 0.0, 0.0
        ease_prop = min(1.0, dt * 12.0)
        self._hero_prop_shift_px[0] += (tgt_sx - self._hero_prop_shift_px[0]) * ease_prop
        self._hero_prop_shift_px[1] += (tgt_sy - self._hero_prop_shift_px[1]) * ease_prop

        # Classic Diablo locked camera: hero stays dead-center while dungeon glides smoothly underneath!
        self.cam_x = self.visual_x * self.ts + self.ts * 0.5
        self.cam_y = self.visual_y * self.ts + self.ts * 0.5

        # Advance harmless ambient fauna (8-way floor rats & Pit-only overhead bats)
        self._update_dungeon_critters(engine, dt)
        self._update_peewee_patrol(engine, dt)
        return leftover_dt

    def set_dock_offset(self, dock_h: int) -> None:
        """Set target upward camera lift (px) so Hero + Prop sit squarely centered above a bottom-docked drawer."""
        self._target_dock_offset_px = max(0.0, float(dock_h) * 0.46)

    def pop_ambient_sfx(self) -> list[tuple[str, float]]:
        """Drain queued whisper-quiet dungeon ambient SFX cues as `(track_id, volume_scale)` tuples."""
        if not self._pending_ambient_sfx:
            return []
        cues = list(self._pending_ambient_sfx)
        self._pending_ambient_sfx.clear()
        return cues

    @staticmethod
    def _peewee_dir8_from_vec(dx: float, dy: float) -> str:
        """Quantize a 2D motion vector into one of 8 compass directions (`s, se, e, ne, n, nw, w, sw`)."""
        if abs(dx) < 1e-4 and abs(dy) < 1e-4:
            return "s"
        ang = math.degrees(math.atan2(dy, dx))
        if -22.5 <= ang < 22.5:
            return "e"
        if 22.5 <= ang < 67.5:
            return "se"
        if 67.5 <= ang < 112.5:
            return "s"
        if 112.5 <= ang < 157.5:
            return "sw"
        if ang >= 157.5 or ang < -157.5:
            return "w"
        if -157.5 <= ang < -112.5:
            return "nw"
        if -112.5 <= ang < -67.5:
            return "n"
        return "ne"

    def _update_peewee_patrol(self, engine: GameEngine, dt: float) -> None:
        """Calmly waddle Pee-wee along his corridor patrol tiles (1A) and fade any subtle trailing floor dust."""
        # Always decay subtle dust particles
        if self._peewee_dust:
            kept: list[dict[str, float]] = []
            for d in self._peewee_dust:
                d["age"] += dt
                d["wx"] += d["vx"] * dt
                d["wy"] += d["vy"] * dt
                if d["age"] < d["ttl"]:
                    kept.append(d)
            self._peewee_dust = kept

        actor = getattr(engine, "peewee_actor", None)
        floor = engine.floor
        p = engine.player
        if actor is None or floor is None or p is None or p.in_town or actor.get("floor_key") != floor.floor_key:
            self._peewee_vis = None
            return

        tx, ty = tuple(actor["tile"])
        vis = self._peewee_vis
        if vis is None or vis.get("floor_key") != floor.floor_key:
            self._peewee_vis = {
                "floor_key": floor.floor_key,
                "wx": float(tx),
                "wy": float(ty),
                "target": (tx, ty),
                "dir8": "s",
                "phase": 0.0,
                "moving": False,
                "pause_t": 0.65,
                "sfx_cd": 1.2,
            }
            return

        # Freeze patrol visually while a modal prompt is open so he faces the hero attentively
        if engine.mode != GameMode.EXPLORING:
            vis["moving"] = False
            vis["dir8"] = self._peewee_dir8_from_vec(float(p.x) - float(vis["wx"]), float(p.y) - float(vis["wy"]))
            return

        # Never allow Pee-wee's visual or logical tile to superimpose on the hero
        if (int(round(vis["wx"])), int(round(vis["wy"]))) == (p.x, p.y) or tuple(actor["tile"]) == (p.x, p.y):
            safe_tiles = [tuple(t) for t in actor.get("patrol_tiles", []) if tuple(t) != (p.x, p.y)]
            if safe_tiles:
                safe_tiles.sort(key=lambda t: abs(t[0] - p.x) + abs(t[1] - p.y))
                sx_p, sy_p = safe_tiles[0]
                vis["wx"] = float(sx_p)
                vis["wy"] = float(sy_p)
                vis["target"] = (sx_p, sy_p)
                actor["tile"] = (sx_p, sy_p)
                vis["moving"] = False
                vis["pause_t"] = 0.8
                return

        vis["sfx_cd"] = max(0.0, float(vis.get("sfx_cd", 0.0)) - dt)
        tgt_x, tgt_y = tuple(vis["target"])
        dx = float(tgt_x) - float(vis["wx"])
        dy = float(tgt_y) - float(vis["wy"])
        dist = math.hypot(dx, dy)

        if dist < 0.04:
            vis["wx"] = float(tgt_x)
            vis["wy"] = float(tgt_y)
            vis["moving"] = False
            if (int(tgt_x), int(tgt_y)) != (p.x, p.y):
                actor["tile"] = (int(tgt_x), int(tgt_y))
            vis["pause_t"] = float(vis.get("pause_t", 0.0)) - dt
            if vis["pause_t"] <= 0.0:
                patrol = [tuple(t) for t in actor.get("patrol_tiles", []) if tuple(t) != (p.x, p.y)]
                # Choose a neighboring patrol tile cleanly (avoiding hero tile!)
                adj = [
                    t
                    for t in patrol
                    if t != (int(tgt_x), int(tgt_y))
                    and max(abs(t[0] - int(tgt_x)), abs(t[1] - int(tgt_y))) <= 1
                ]
                if adj:
                    nxt = self._critter_rng.choice(adj)
                    vis["target"] = nxt
                    vis["moving"] = True
                else:
                    vis["pause_t"] = 1.2
        else:
            # If hero stepped onto Pee-wee's target tile, halt cleanly on a non-hero tile
            if (int(tgt_x), int(tgt_y)) == (p.x, p.y):
                cur_t = (int(round(vis["wx"])), int(round(vis["wy"])))
                if cur_t == (p.x, p.y):
                    safe_tiles = [tuple(t) for t in actor.get("patrol_tiles", []) if tuple(t) != (p.x, p.y)]
                    cur_t = safe_tiles[0] if safe_tiles else tuple(actor.get("home_tile", cur_t))
                vis["wx"] = float(cur_t[0])
                vis["wy"] = float(cur_t[1])
                vis["target"] = cur_t
                actor["tile"] = cur_t
                vis["moving"] = False
                vis["pause_t"] = 0.8
                return
            spd = 1.15  # Calm W1 stroll (~1.15 tiles/sec)
            step = min(dist, spd * dt)
            nwx = float(vis["wx"]) + (dx / dist) * step
            nwy = float(vis["wy"]) + (dy / dist) * step
            cand_t = (int(round(nwx)), int(round(nwy)))
            if cand_t == (p.x, p.y):
                vis["moving"] = False
                vis["target"] = tuple(actor["tile"])
                vis["pause_t"] = 0.7
                return
            vis["wx"] = nwx
            vis["wy"] = nwy
            vis["dir8"] = self._peewee_dir8_from_vec(dx, dy)
            vis["moving"] = True
            vis["phase"] = float(vis.get("phase", 0.0)) + dt * 3.1 * math.pi
            actor["tile"] = cand_t
            # 1:1 phase-locked left/right wingtip footfall on EVERY waddle lean when within 5.5 tiles of hero
            step_idx = int((vis["phase"] + math.pi * 0.5) / math.pi)
            if step_idx > int(vis.get("last_step_idx", -1)):
                vis["last_step_idx"] = step_idx
                dist_h = math.hypot(vis["wx"] - p.x, vis["wy"] - p.y)
                if dist_h <= 5.5:
                    vol = max(0.08, min(0.46, 0.46 * (1.0 - dist_h / 6.2)))
                    sfx_id = "peewee_step_l" if (step_idx % 2 == 0) else "peewee_step_r"
                    self._pending_ambient_sfx.append((sfx_id, vol))

    def _draw_peewee_w1(
        self,
        surface: pygame.Surface,
        cx: int,
        foot_y: int,
        dir8: str,
        phase: float,
        *,
        is_moving: bool = True,
        is_scurry: bool = False,
        alpha: int = 255,
    ) -> None:
        """Render Pee-wee with locked W1 Stiff-Coat Knee-Waddle (zero-tear separate shoe & body layers)."""
        if alpha <= 4:
            return
        body_surf, shoes_surf = self.assets.get_peewee_layers(dir8)
        scale_px = float(self.ts) / 56.0
        sin_p = math.sin(phase) if is_moving else 0.0
        abs_sin = abs(sin_p)

        roll_deg = (11.0 if is_scurry else 8.5) * sin_p
        hop_px = (3.6 if is_scurry else 2.3) * abs_sin * scale_px
        sway_x = 1.2 * sin_p * scale_px
        shoe_slide = -1.6 * sin_p * scale_px
        shoe_lift = 0.8 * abs_sin * scale_px

        # 1. Ground contact shadow
        sh_w = max(14, int(round(body_surf.get_width() * 0.56)))
        sh_h = max(6, int(round(9 * scale_px)))
        sh_surf = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
        sh_a = int(round(135 * (alpha / 255.0)))
        pygame.draw.ellipse(sh_surf, (6, 5, 10, sh_a), sh_surf.get_rect())
        surface.blit(sh_surf, (int(round(cx + sway_x * 0.5)) - sh_w // 2, foot_y - sh_h // 2))

        # 2. Black wingtip shoes ONLY (clean alternating floor shuffle, ZERO yardstick pixels!)
        sh_copy = shoes_surf
        if alpha < 252:
            sh_copy = shoes_surf.copy()
            sh_copy.set_alpha(alpha)
        surface.blit(
            sh_copy,
            (
                int(round(cx + shoe_slide)) - sh_copy.get_width() // 2,
                int(round(foot_y - shoe_lift)) - sh_copy.get_height(),
            ),
        )

        # 3. Upper grey-green trenchcoat + head + 100% intact 1950s hickory yardstick rocking over shoes
        # Rotate cleanly around the coat-hem pivot so yardstick stays razor-sharp and tear-free!
        rot_body = pygame.transform.rotozoom(body_surf, -roll_deg, 1.0) if abs(roll_deg) > 0.25 else body_surf
        if alpha < 252:
            if rot_body is body_surf:
                rot_body = body_surf.copy()
            rot_body.set_alpha(alpha)
        # Keep bottom hem aligned cleanly to foot_y - hop_px
        bx = int(round(cx + sway_x)) - rot_body.get_width() // 2
        by = int(round(foot_y - hop_px)) - rot_body.get_height()
        surface.blit(rot_body, (bx, by))

    def _draw_peewee_cutscene(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        cutscene: dict[str, Any],
    ) -> None:
        """Render Pee-wee's mini-cutscene: wind-up -> yardstick crack -> brisk waddle into real Wyrd Sight darkness."""
        age = float(cutscene.get("age", 0.0))
        dur = max(1.2, float(cutscene.get("duration", 1.85)))
        st_x, st_y = tuple(cutscene.get("start_tile", (0, 0)))
        hx, hy = tuple(cutscene.get("hero_tile", (st_x, st_y + 1)))
        escape_path = [tuple(t) for t in cutscene.get("escape_path", [])]
        scale_px = float(self.ts) / 56.0
        face_right = hx >= st_x
        dir_sign = 1 if face_right else -1

        swing_start = 0.11
        swing_end = float(cutscene.get("swing_end", 0.54))
        walk_dur = float(cutscene.get("walk_dur", max(0.55, dur - swing_end)))

        # Subtle trailing floor dust drawn strictly UNDERNEATH heels
        for d in self._peewee_dust:
            dsx, dsy = self.tile_to_screen(viewport, d["wx"], d["wy"])
            dfy = dsy + int(self.ts * 0.64)
            u = max(0.0, 1.0 - d["age"] / max(0.05, d["ttl"]))
            da = int(round(68 * u))
            dr = max(1, int(round(d["r"] * scale_px)))
            if da > 4:
                ds = pygame.Surface((dr * 2 + 2, dr * 2 + 2), pygame.SRCALPHA)
                pygame.draw.circle(ds, (186, 174, 152, da), (dr + 1, dr + 1), dr)
                surface.blit(ds, (dsx + self.ts // 2 - dr - 1, dfy - dr - 1))

        if age < swing_start:
            # Beat 1a: Snappy wind-up coil facing the hero
            sx, sy = self.tile_to_screen(viewport, st_x, st_y)
            cx = sx + self.ts // 2 - int(round(dir_sign * 3.0 * (age / swing_start) * scale_px))
            foot_y = sy + int(self.ts * 0.66)
            d8 = self._peewee_dir8_from_vec(float(hx - st_x), float(hy - st_y))
            self._draw_peewee_w1(surface, cx, foot_y, d8, phase=0.0, is_moving=False)
            return

        if age < swing_end:
            # Beat 1b: ONE-HANDED YARDSTICK SWING & CRACK!
            t = (age - swing_start) / max(0.05, swing_end - swing_start)
            sx, sy = self.tile_to_screen(viewport, st_x, st_y)
            snap = math.sin(min(1.0, t * 2.5) * math.pi * 0.5)
            lunge_x = int(round(dir_sign * snap * 7.5 * scale_px))
            hop_y = int(round(math.sin(t * math.pi) * 3.8 * scale_px))
            cx = sx + self.ts // 2 + lunge_x
            foot_y = sy + int(self.ts * 0.66) - hop_y

            sw_surf = self.assets.get_peewee_swing(face_right=face_right)
            # Shadow
            sh_w = max(16, int(round(sw_surf.get_width() * 0.52)))
            sh_h = max(6, int(round(9 * scale_px)))
            sh = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
            pygame.draw.ellipse(sh, (6, 5, 10, 140), sh.get_rect())
            surface.blit(sh, (cx - sh_w // 2, sy + int(self.ts * 0.66) - sh_h // 2))

            surface.blit(sw_surf, (cx - sw_surf.get_width() // 2, foot_y - sw_surf.get_height()))

            # Crisp golden-white whip motion arc + impact sparks right on crack!
            if t < 0.55:
                arc_a = int(round(225 * (1.0 - t / 0.55)))
                arc_r = max(14, int(round(sw_surf.get_height() * 0.56)))
                arc_box = pygame.Surface((arc_r * 2 + 8, arc_r * 2 + 8), pygame.SRCALPHA)
                rect = pygame.Rect(4, 4, arc_r * 2, arc_r * 2)
                if face_right:
                    a0, a1 = -0.35, 0.80
                else:
                    a0, a1 = math.pi - 0.80, math.pi + 0.35
                pygame.draw.arc(arc_box, (255, 236, 164, arc_a), rect, a0, a1, max(2, int(round(3 * scale_px))))
                pygame.draw.arc(arc_box, (255, 255, 255, int(arc_a * 0.8)), rect.inflate(-6, -6), a0 + 0.1, a1 - 0.1, max(1, int(round(1.6 * scale_px))))
                ax = cx + int(round(dir_sign * sw_surf.get_width() * 0.18)) - arc_r - 4
                ay = foot_y - int(round(sw_surf.get_height() * 0.52)) - arc_r - 4
                surface.blit(arc_box, (ax, ay))

                # Impact sparks radiating from yardstick tip
                tip_x = cx + int(round(dir_sign * sw_surf.get_width() * 0.44))
                tip_y = foot_y - int(round(sw_surf.get_height() * 0.54))
                sp_a = int(round(240 * (1.0 - t / 0.55)))
                for k in range(7):
                    ang = (0.0 if face_right else math.pi) + (k - 3) * 0.34
                    r0 = (4.0 + t * 18.0) * scale_px
                    r1 = r0 + 5.5 * scale_px
                    p0 = (int(round(tip_x + math.cos(ang) * r0)), int(round(tip_y + math.sin(ang) * r0)))
                    p1 = (int(round(tip_x + math.cos(ang) * r1)), int(round(tip_y + math.sin(ang) * r1)))
                    col = (255, 255, 255) if (k % 2 == 0) else (255, 218, 120)
                    pygame.draw.line(surface, col, p0, p1, 2)
            return

        # Beat 3: Brisk W1 scurry waddle along BFS escape_path into genuine shadow-casting darkness!
        # Once walk_dur completes, Pee-wee is fully swallowed by darkness (only brief fading audio tail remains).
        if age > swing_end + walk_dur:
            return
        walk_t = max(0.0, min(1.0, (age - swing_end) / max(0.25, walk_dur)))
        pts = [(float(st_x), float(st_y))] + [(float(px), float(py)) for px, py in escape_path]
        segs = max(1, len(pts) - 1)
        pos_f = walk_t * segs
        idx = min(segs - 1, int(pos_f))
        frac = pos_f - idx
        x0, y0 = pts[idx]
        x1, y1 = pts[idx + 1]
        wx = x0 + (x1 - x0) * frac
        wy = y0 + (y1 - y0) * frac
        d8 = self._peewee_dir8_from_vec(x1 - x0, y1 - y0)

        # Spawn occasional tiny low-opacity floor dust behind heels while scurrying
        if len(self._peewee_dust) < 10 and int(age * 16.0) != int((age - 0.016) * 16.0):
            self._peewee_dust.append(
                {
                    "wx": wx + self._critter_rng.uniform(-0.10, 0.10),
                    "wy": wy + self._critter_rng.uniform(-0.05, 0.06),
                    "vx": -(x1 - x0) * 0.25 + self._critter_rng.uniform(-0.12, 0.12),
                    "vy": -(y1 - y0) * 0.20 + self._critter_rng.uniform(-0.08, 0.08),
                    "age": 0.0,
                    "ttl": 0.26,
                    "r": 1.6,
                }
            )

        # ZERO fake mid-air alpha fade! Real 2D shadow-casting lightmap swallows him organically in the dark.
        sx, sy = self.tile_to_screen(viewport, wx, wy)
        cx = sx + self.ts // 2
        foot_y = sy + int(self.ts * 0.66)
        phase = (age - swing_end) * 5.3 * math.pi
        self._draw_peewee_w1(surface, cx, foot_y, d8, phase, is_moving=True, is_scurry=True, alpha=255)

    @staticmethod
    def _rat_pos_walkable(floor: Any, x: float, y: float) -> bool:
        """Return True iff world-tile point `(x, y)` and its small wall-clearance halo are walkable stone."""
        cx = int(math.floor(x))
        cy = int(math.floor(y))
        if not floor.is_walkable(cx, cy):
            return False
        if "pit" in floor.landmark_at(cx, cy):
            return False
        pad = 0.22
        for ox, oy in ((-pad, -pad), (pad, -pad), (-pad, pad), (pad, pad)):
            tx = int(math.floor(x + ox))
            ty = int(math.floor(y + oy))
            if not floor.is_walkable(tx, ty):
                return False
            if "pit" in floor.landmark_at(tx, ty):
                return False
        return True

    def _sync_dungeon_critters(self, engine: GameEngine) -> None:
        """Deterministically populate sparse ambient dungeon fauna when entering a floor.

        Biome rules:
        - Putrid Pits (`floor.is_pit`): 3–4 sparse 8-dir floor rats + rare overhead cave bats (1 every ~25–40s).
        - Upper Dungeons (Depths 1–10: Catacombs & Dwarven Tunnels): 2–3 sparse 8-dir floor rats, 0 bats.
        - Deep Realms / Granite Sanctums (Depths 11+): 0 rats, 0 bats (lifeless abyss).
        """
        floor = engine.floor
        if floor is None:
            self._critter_floor_key = None
            self._dungeon_rats.clear()
            self._dungeon_bats.clear()
            self._hallway_refugees.clear()
            self._bat_spawn_timer = 0.0
            self._pending_ambient_sfx.clear()
            return

        if floor.floor_key == self._critter_floor_key:
            return

        self._critter_floor_key = floor.floor_key
        self._dungeon_rats.clear()
        self._dungeon_bats.clear()
        self._hallway_refugees.clear()
        self._pending_ambient_sfx.clear()
        self._rat_sfx_cooldown = 0.0

        seed = zlib.crc32(floor.floor_key.encode("utf-8")) ^ 0x52A7B47
        rng = random.Random(seed)
        self._critter_rng = random.Random(seed ^ 0x13579BDF)

        # Level 20 Handcrafted Long Hallway: seed restrained south-fleeing triad (zero waterfall!)
        if not floor.is_pit and floor.handcrafted and int(floor.level) == 20:
            self._refugee_timers = {
                "skeleton": rng.uniform(13.0, 19.0),
                "rat": rng.uniform(8.0, 13.0),
                "wisp": rng.uniform(11.0, 17.0),
            }
            # Place one initial crawling broken-backed skeleton & one panicked rat staggered north ahead of stairs
            self._hallway_refugees.append(
                {
                    "kind": "skeleton",
                    "x": 8.15,
                    "y": 27.6,
                    "vx": 0.0,
                    "vy": 0.42,
                    "phase": 0.0,
                }
            )
            self._hallway_refugees.append(
                {
                    "kind": "wisp",
                    "x": 10.3,
                    "y": 19.2,
                    "vx": 0.0,
                    "vy": 1.05,
                    "phase": rng.random() * 6.0,
                }
            )

        if floor.is_pit:
            target_rats = rng.randint(3, 4)
            self._bat_spawn_timer = rng.uniform(16.0, 28.0)
        elif 1 <= int(floor.level) <= 10:
            target_rats = rng.randint(2, 3)
            self._bat_spawn_timer = 0.0
        else:
            target_rats = 0
            self._bat_spawn_timer = 0.0
            return

        excluded_landmarks = {
            "pit",
            "pit_landing",
            "stairs_up",
            "stairs_down",
            "elevator",
            "boss_throne",
            "iron_grate",
        }
        candidates: list[tuple[int, int]] = []
        for ty in range(1, max(1, floor.height - 1)):
            for tx in range(1, max(1, floor.width - 1)):
                if not floor.is_walkable(tx, ty):
                    continue
                lmarks = floor.landmark_at(tx, ty)
                if any(lm in excluded_landmarks for lm in lmarks):
                    continue
                candidates.append((tx, ty))

        rng.shuffle(candidates)
        px = engine.player.x if engine.player is not None else -99
        py = engine.player.y if engine.player is not None else -99
        chosen: list[tuple[int, int]] = []

        # Prefer well-spaced tiles (>= 5 tiles apart, >= 2 tiles from hero), relaxing if small floor
        for min_sep, min_hero in ((5.0, 2.5), (2.5, 1.5), (0.0, 0.0)):
            if len(chosen) >= target_rats:
                break
            for tx, ty in candidates:
                if len(chosen) >= target_rats:
                    break
                if (tx, ty) in chosen:
                    continue
                if math.hypot(tx - px, ty - py) < min_hero:
                    continue
                if any(math.hypot(tx - cx, ty - cy) < min_sep for cx, cy in chosen):
                    continue
                chosen.append((tx, ty))

        all_dirs = ("s", "se", "e", "sw", "w", "nw", "n", "ne")
        for tx, ty in chosen:
            self._dungeon_rats.append(
                {
                    "x": float(tx) + 0.5,
                    "y": float(ty) + 0.5,
                    "dir8": rng.choice(all_dirs),
                    "state": "idle",
                    "timer": rng.uniform(0.9, 3.2),
                    "vx": 0.0,
                    "vy": 0.0,
                    "stride": rng.random() * 2.0,
                }
            )

    def _update_dungeon_critters(self, engine: GameEngine, dt: float) -> None:
        """Advance harmless ambient 8-dir floor rats and Pit-only overhead bats."""
        floor = engine.floor
        if floor is None or engine.player is None:
            return
        if floor.floor_key != self._critter_floor_key:
            self._sync_dungeon_critters(engine)
        if engine.mode != GameMode.EXPLORING:
            return

        dt_c = max(0.0, min(0.12, float(dt)))
        if dt_c <= 0.0:
            return

        if self._rat_sfx_cooldown > 0.0:
            self._rat_sfx_cooldown = max(0.0, self._rat_sfx_cooldown - dt_c)

        hx = self.visual_x + 0.5
        hy = self.visual_y + 0.5
        visible = engine.visible_tiles
        rng = self._critter_rng
        diag = 0.70710678
        dirs8 = (
            ("e", 1.0, 0.0),
            ("se", diag, diag),
            ("s", 0.0, 1.0),
            ("sw", -diag, diag),
            ("w", -1.0, 0.0),
            ("nw", -diag, -diag),
            ("n", 0.0, -1.0),
            ("ne", diag, -diag),
        )

        # 1. Update sparse 8-directional floor rats
        for rat in self._dungeon_rats:
            rx = float(rat["x"])
            ry = float(rat["y"])
            rtile = (int(math.floor(rx)), int(math.floor(ry)))
            dist_h = math.hypot(rx - hx, ry - hy)

            # Startle when hero steps near a visible rat -> brief 0.32s alert glance, then bolt away
            if rtile in visible and dist_h < 2.35 and rat["state"] in ("idle", "wander"):
                rat["state"] = "alert"
                rat["timer"] = 0.32
                rat["vx"] = 0.0
                rat["vy"] = 0.0
                glance = self._float_delta_to_dir8(hx - rx, hy - ry)
                if glance is not None:
                    rat["dir8"] = glance

            rat["timer"] = float(rat["timer"]) - dt_c
            state = str(rat["state"])

            if state == "alert":
                if rat["timer"] <= 0.0:
                    # Pick best walkable heading away from hero's torchlight
                    away_x = rx - hx
                    away_y = ry - hy
                    away_len = math.hypot(away_x, away_y)
                    if away_len > 1e-4:
                        away_x /= away_len
                        away_y /= away_len
                    else:
                        away_x, away_y = 1.0, 0.0
                    ranked = sorted(
                        dirs8,
                        key=lambda d: d[1] * away_x + d[2] * away_y,
                        reverse=True,
                    )
                    chosen_dir = None
                    for dkey, ux, uy in ranked:
                        if self._rat_pos_walkable(floor, rx + ux * 0.55, ry + uy * 0.55):
                            chosen_dir = (dkey, ux, uy)
                            break
                    if chosen_dir is not None:
                        speed = rng.uniform(2.15, 2.55)
                        rat["dir8"] = chosen_dir[0]
                        rat["vx"] = chosen_dir[1] * speed
                        rat["vy"] = chosen_dir[2] * speed
                        rat["state"] = "flee"
                        rat["timer"] = rng.uniform(1.15, 1.85)
                        if self._rat_sfx_cooldown <= 0.0:
                            self._pending_ambient_sfx.append(("rat_scurry", 0.09))
                            self._rat_sfx_cooldown = 5.5
                    else:
                        rat["state"] = "idle"
                        rat["timer"] = rng.uniform(1.2, 2.4)
            elif state == "flee":
                nx = rx + float(rat["vx"]) * dt_c
                ny = ry + float(rat["vy"]) * dt_c
                if self._rat_pos_walkable(floor, nx, ny):
                    rat["x"] = nx
                    rat["y"] = ny
                    rat["stride"] = float(rat["stride"]) + dt_c * 11.5
                else:
                    # Deflect smoothly along an alternate walkable heading away from the hero
                    away_x = rx - hx
                    away_y = ry - hy
                    ranked = sorted(
                        dirs8,
                        key=lambda d: d[1] * away_x + d[2] * away_y,
                        reverse=True,
                    )
                    redirected = False
                    for dkey, ux, uy in ranked:
                        if dkey == rat["dir8"]:
                            continue
                        if self._rat_pos_walkable(floor, rx + ux * 0.45, ry + uy * 0.45):
                            speed = rng.uniform(2.05, 2.45)
                            rat["dir8"] = dkey
                            rat["vx"] = ux * speed
                            rat["vy"] = uy * speed
                            redirected = True
                            break
                    if not redirected:
                        rat["state"] = "idle"
                        rat["vx"] = 0.0
                        rat["vy"] = 0.0
                        rat["timer"] = rng.uniform(1.0, 2.2)
                if rat["timer"] <= 0.0 and rat["state"] == "flee":
                    rat["state"] = "idle"
                    rat["vx"] = 0.0
                    rat["vy"] = 0.0
                    rat["timer"] = rng.uniform(1.3, 2.8)
            elif state == "wander":
                nx = rx + float(rat["vx"]) * dt_c
                ny = ry + float(rat["vy"]) * dt_c
                if self._rat_pos_walkable(floor, nx, ny):
                    rat["x"] = nx
                    rat["y"] = ny
                    rat["stride"] = float(rat["stride"]) + dt_c * 6.5
                else:
                    rat["state"] = "idle"
                    rat["vx"] = 0.0
                    rat["vy"] = 0.0
                    rat["timer"] = rng.uniform(0.8, 1.9)
                if rat["timer"] <= 0.0 and rat["state"] == "wander":
                    rat["state"] = "idle"
                    rat["vx"] = 0.0
                    rat["vy"] = 0.0
                    rat["timer"] = rng.uniform(1.4, 3.4)
            else:
                # Idle pause; occasionally begin a short gentle skitter on walkable stone
                if rat["timer"] <= 0.0:
                    if rng.random() < 0.65:
                        shuffled = list(dirs8)
                        rng.shuffle(shuffled)
                        started = False
                        for dkey, ux, uy in shuffled:
                            if self._rat_pos_walkable(floor, rx + ux * 0.60, ry + uy * 0.60):
                                speed = rng.uniform(0.72, 1.02)
                                rat["dir8"] = dkey
                                rat["vx"] = ux * speed
                                rat["vy"] = uy * speed
                                rat["state"] = "wander"
                                rat["timer"] = rng.uniform(0.9, 2.1)
                                started = True
                                break
                        if not started:
                            rat["timer"] = rng.uniform(1.2, 2.5)
                    else:
                        # Quiet head turn while idling
                        rat["dir8"] = rng.choice(dirs8)[0]
                        rat["timer"] = rng.uniform(1.1, 2.6)

        # 2. Update rare Putrid Pit overhead cave bats (strictly Pit-only!)
        if floor.is_pit:
            if not self._dungeon_bats:
                self._bat_spawn_timer -= dt_c
                if self._bat_spawn_timer <= 0.0:
                    from_left = rng.random() < 0.5
                    span_x = rng.uniform(2.8, 3.6)
                    y_off = rng.uniform(-1.35, 1.05)
                    dy = rng.uniform(-0.70, 0.70)
                    arc = rng.uniform(0.32, 0.62)
                    dur = rng.uniform(1.65, 2.05)
                    sx = (hx - span_x) if from_left else (hx + span_x)
                    ex = (hx + span_x) if from_left else (hx - span_x)
                    sy = hy + y_off
                    ey = sy + dy
                    self._dungeon_bats.append(
                        {
                            "sx": sx,
                            "sy": sy,
                            "ex": ex,
                            "ey": ey,
                            "arc": arc,
                            "age": 0.0,
                            "dur": dur,
                            "from_left": from_left,
                        }
                    )
                    self._pending_ambient_sfx.append(("bat_flap", 0.07))
                    self._bat_spawn_timer = rng.uniform(25.0, 40.0)
            else:
                kept: list[dict[str, Any]] = []
                for bat in self._dungeon_bats:
                    bat["age"] = float(bat["age"]) + dt_c
                    if bat["age"] < float(bat["dur"]):
                        kept.append(bat)
                self._dungeon_bats = kept

        # 3. Update Level 20 Long Hallway restrained fleeing triad (crawling skeletons, panicked rats, pale wisps)
        if not floor.is_pit and floor.handcrafted and int(floor.level) == 20:
            # Only spawn ahead of the player while still approaching through the Long Hallway (y >= 14)
            active_skels = sum(1 for r in self._hallway_refugees if r["kind"] == "skeleton")
            active_rats = sum(1 for r in self._hallway_refugees if r["kind"] == "rat")
            active_wisps = sum(1 for r in self._hallway_refugees if r["kind"] == "wisp")

            for k in ("skeleton", "rat", "wisp"):
                self._refugee_timers[k] = float(self._refugee_timers.get(k, 10.0)) - dt_c

            spawn_y_base = max(13.3, min(28.5, hy - rng.uniform(4.2, 6.2)))
            if hy >= 14.2:
                if self._refugee_timers["skeleton"] <= 0.0 and active_skels < 1:
                    self._hallway_refugees.append(
                        {
                            "kind": "skeleton",
                            "x": rng.uniform(7.7, 11.3),
                            "y": spawn_y_base,
                            "vx": 0.0,
                            "vy": rng.uniform(0.38, 0.46),
                            "phase": 0.0,
                        }
                    )
                    self._refugee_timers["skeleton"] = rng.uniform(15.0, 23.0)
                if self._refugee_timers["rat"] <= 0.0 and active_rats < 2:
                    vx_r = rng.uniform(-0.45, 0.45)
                    self._hallway_refugees.append(
                        {
                            "kind": "rat",
                            "x": rng.uniform(7.6, 11.4),
                            "y": spawn_y_base,
                            "vx": vx_r,
                            "vy": rng.uniform(2.1, 2.6),
                            "phase": rng.random() * 2.0,
                            "dir8": "se" if vx_r > 0.18 else ("sw" if vx_r < -0.18 else "s"),
                        }
                    )
                    self._refugee_timers["rat"] = rng.uniform(10.0, 16.0)
                if self._refugee_timers["wisp"] <= 0.0 and active_wisps < 1:
                    self._hallway_refugees.append(
                        {
                            "kind": "wisp",
                            "x": rng.uniform(8.2, 10.8),
                            "y": max(13.2, spawn_y_base - 0.6),
                            "vx": 0.0,
                            "vy": rng.uniform(0.95, 1.25),
                            "phase": rng.random() * 6.0,
                        }
                    )
                    self._refugee_timers["wisp"] = rng.uniform(13.0, 20.0)

            kept_ref: list[dict[str, Any]] = []
            for ref in self._hallway_refugees:
                rk = str(ref["kind"])
                nx = float(ref["x"]) + float(ref["vx"]) * dt_c
                ny = float(ref["y"]) + float(ref["vy"]) * dt_c
                # Clamp neatly inside the 5-tile-wide Long Hallway [7.45 .. 11.55]
                if nx < 7.45 or nx > 11.55:
                    ref["vx"] = -float(ref["vx"])
                    nx = max(7.45, min(11.55, nx))
                ref["x"] = nx
                ref["y"] = ny
                if rk == "skeleton":
                    ref["phase"] = float(ref["phase"]) + dt_c * 3.1
                elif rk == "rat":
                    ref["phase"] = float(ref["phase"]) + dt_c * 11.0
                else:
                    ref["phase"] = float(ref["phase"]) + dt_c * 3.4
                if 12.8 <= ny <= 32.8:
                    kept_ref.append(ref)
            self._hallway_refugees = kept_ref

    def _draw_dungeon_rats(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        visible: set[tuple[int, int]],
        in_los_fn: Any,
    ) -> None:
        """Render visible harmless 8-directional dungeon rats and Level 20 crawling skeletons/rats on stone."""
        for rat in self._dungeon_rats:
            rx = float(rat["x"])
            ry = float(rat["y"])
            tx = int(math.floor(rx))
            ty = int(math.floor(ry))
            if (tx, ty) not in visible:
                continue
            dist_h = math.hypot(tx - self.visual_x, ty - self.visual_y)
            if not (in_los_fn(tx, ty) or dist_h <= 1.45):
                continue

            cx, cy = self.tile_to_screen(viewport, rx, ry)
            if (
                cx < viewport.left - self.ts
                or cx > viewport.right + self.ts
                or cy < viewport.top - self.ts
                or cy > viewport.bottom + self.ts
            ):
                continue

            frames = self.assets.get_dungeon_rat_frames(str(rat["dir8"]))
            frame_idx = int(float(rat["stride"])) % len(frames) if rat["state"] in ("wander", "flee") else 0
            spr = frames[frame_idx]
            twitch_x = int(round(math.sin(self._time * 42.0) * 1.0)) if rat["state"] == "alert" else 0

            # Subtle grounded contact shadow beneath the rat
            sw = max(10, int(round(spr.get_width() * 0.72)))
            sh = max(5, int(round(spr.get_height() * 0.42)))
            shadow = self._get_contact_shadow(sw, sh, peak_alpha=96)
            surface.blit(shadow, (cx - shadow.get_width() // 2 + twitch_x, cy - shadow.get_height() // 2 + 2))
            surface.blit(spr, (cx - spr.get_width() // 2 + twitch_x, cy - spr.get_height() // 2))

        # Level 20 Long Hallway ground refugees (broken-backed crawling skeletons + panicked south-bolting rats)
        if not self._hallway_refugees:
            return
        skel_cycle = (0, 1, 2, 1)
        for ref in self._hallway_refugees:
            rk = str(ref["kind"])
            if rk == "wisp":
                continue  # Glowing translucent soul-wisps render in post-lightmap pass
            rx = float(ref["x"])
            ry = float(ref["y"])
            tx = int(math.floor(rx))
            ty = int(math.floor(ry))
            if (tx, ty) not in visible:
                continue
            cx, cy = self.tile_to_screen(viewport, rx, ry)
            if (
                cx < viewport.left - self.ts
                or cx > viewport.right + self.ts
                or cy < viewport.top - self.ts
                or cy > viewport.bottom + self.ts
            ):
                continue

            if rk == "skeleton":
                frames = self.assets.get_crawling_skeleton_frames()
                fidx = skel_cycle[int(float(ref["phase"])) % 4]
                spr = frames[fidx]
                drag_bob = int(round(math.sin(float(ref["phase"]) * math.pi) * 1.4))
                shadow = self._get_contact_shadow(max(22, int(spr.get_width() * 0.95)), 12, peak_alpha=115)
                surface.blit(shadow, (cx - shadow.get_width() // 2, cy - shadow.get_height() // 2 + 3))
                surface.blit(spr, (cx - spr.get_width() // 2, cy - spr.get_height() // 2 + drag_bob))
            elif rk == "rat":
                frames = self.assets.get_dungeon_rat_frames(str(ref.get("dir8", "s")))
                spr = frames[int(float(ref["phase"])) % len(frames)]
                shadow = self._get_contact_shadow(max(10, int(spr.get_width() * 0.72)), 6, peak_alpha=96)
                surface.blit(shadow, (cx - shadow.get_width() // 2, cy - shadow.get_height() // 2 + 2))
                surface.blit(spr, (cx - spr.get_width() // 2, cy - spr.get_height() // 2))

    def _draw_dungeon_bats(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        torch_radius_tiles: float = 2.6,
    ) -> None:
        """Render rare overhead Putrid Pit cave bats swooping across the upper torchlight dome."""
        if not self._dungeon_bats or engine.floor is None or not engine.floor.is_pit:
            return
        hx = self.visual_x + 0.5
        hy = self.visual_y + 0.5
        vis_rad = max(2.3, float(torch_radius_tiles) + 0.55)
        flap_seq = (0, 1, 2, 1)
        for bat in self._dungeon_bats:
            dur = max(0.25, float(bat["dur"]))
            age = max(0.0, float(bat["age"]))
            u = min(1.0, age / dur)
            bx = float(bat["sx"]) + (float(bat["ex"]) - float(bat["sx"])) * u
            by = float(bat["sy"]) + (float(bat["ey"]) - float(bat["sy"])) * u - math.sin(u * math.pi) * float(bat["arc"])

            cx, cy = self.tile_to_screen(viewport, bx, by)
            if (
                cx < viewport.left - self.ts
                or cx > viewport.right + self.ts
                or cy < viewport.top - self.ts
                or cy > viewport.bottom + self.ts
            ):
                continue

            # Combine smooth entry/exit fade with radial torchlight dome falloff
            path_fade = min(1.0, min(u / 0.16, (1.0 - u) / 0.18))
            dist_h = math.hypot(bx - hx, by - hy)
            torch_fade = max(0.0, min(1.0, 1.0 - (dist_h / vis_rad) ** 2.2))
            fade = path_fade * torch_fade
            if fade <= 0.06:
                continue

            # Faint ground shadow drifting beneath the overhead bat
            sh_alpha = int(round(68 * fade))
            if sh_alpha > 4:
                gsh = self._get_contact_shadow(18, 8, peak_alpha=sh_alpha)
                surface.blit(gsh, (cx - gsh.get_width() // 2, cy + 20))

            frames = self.assets.get_dungeon_bat_frames(flip_x=(not bool(bat["from_left"])))
            flap_idx = flap_seq[int(age * 11.5) % len(flap_seq)]
            spr = frames[flap_idx]
            alpha_val = max(0, min(255, int(round(236 * fade))))
            spr.set_alpha(alpha_val)
            surface.blit(spr, (cx - spr.get_width() // 2, cy - spr.get_height() // 2))
            spr.set_alpha(None)

    def _standing_on_visible_prop(self, engine: GameEngine) -> bool:
        """Return True if the hero stands on an unconsumed interactive prop whose artwork should stay clearly visible."""
        if engine.player is None or engine.floor is None or engine.mode == GameMode.COMBAT:
            return False
        p = engine.player
        floor = engine.floor
        pos = (p.x, p.y)
        if pos in engine.dropped_chests_on_floor():
            return True
        if pos in engine.floor_satchels_on_floor():
            return True
        if getattr(self, "_active_chest_open_tile", None) == pos:
            return True
        hit = floor.landmark_at(pos[0], pos[1])
        if not hit:
            return False
        discovered = set(p.discovered_interactives)
        pit_pfx = "pit " if floor.is_pit else ""
        prop_landmarks = {
            "fallen_adventurer",
            "iron_safe",
            "quantum_cube",
            "grey_misty_cube",
            "scrying_obelisk",
            "wishing_well",
            "black_mirror",
            "runic_forge",
            "altar",
            "throne",
            "fountain",
            "treasure_chest",
            "quantum_treasure_chest",
        }
        for lkey in hit:
            if lkey not in prop_landmarks:
                continue
            if lkey == "throne":
                return True
            if lkey == "fountain" and f"level {floor.level} {pit_pfx}fountain" not in discovered:
                return True
            if lkey == "treasure_chest" and f"level {floor.level} {pit_pfx}treasure chest" not in discovered:
                return True
            if lkey == "quantum_treasure_chest" and f"level {floor.level} {pit_pfx}quantum treasure chest" not in discovered:
                return True
            if lkey == "altar" and f"level {floor.level} {pit_pfx}altar" not in discovered:
                return True
            if f"level {floor.level} {pit_pfx}{lkey.replace('_', ' ')}" not in discovered:
                return True
        return False

    def screen_to_tile(self, viewport: pygame.Rect, screen_pos: tuple[int, int]) -> tuple[int, int] | None:
        """Convert a mouse pixel position inside `viewport` into a dungeon tile (tx, ty)."""
        if not viewport.collidepoint(screen_pos):
            return None
        dock_off = int(round(self._camera_dock_offset_px))
        world_x = (screen_pos[0] - viewport.centerx) + self.cam_x
        world_y = (screen_pos[1] - (viewport.centery - dock_off)) + self.cam_y
        return int(math.floor(world_x / self.ts)), int(math.floor(world_y / self.ts))

    def tile_to_screen(self, viewport: pygame.Rect, tx: float, ty: float) -> tuple[int, int]:
        """Convert world tile coordinates into top-left pixel coordinates inside `viewport`."""
        dock_off = int(round(self._camera_dock_offset_px))
        sx = int(round(tx * self.ts - self.cam_x + viewport.centerx))
        sy = int(round(ty * self.ts - self.cam_y + (viewport.centery - dock_off)))
        return sx, sy

    def _visible_identified_monsters(self, engine: GameEngine) -> list[tuple[int, int, Any]]:
        """Return all currently visible, identified non-combat monsters as `(tx, ty, monster_or_id)`."""
        if engine.player is None or engine.floor is None:
            return []
        floor = engine.floor
        p = engine.player
        visible = engine.visible_tiles
        discovered = set(p.discovered_interactives)
        active_gpos = engine.active_guardian_pos if engine.mode in (GameMode.COMBAT, GameMode.PROMPT) else None
        entries: list[tuple[int, int, Any]] = []

        for lkey in ("elite_monster", "legendary_monster", "wicked_queen"):
            pos = floor.landmarks.get(lkey)
            if pos is None or pos not in visible:
                continue
            tag = "wicked_queen" if lkey == "wicked_queen" else f"level {floor.level} {'elite' if lkey == 'elite_monster' else 'legendary'}"
            if tag in discovered or not engine.is_tile_identified(*pos):
                continue
            if lkey == "wicked_queen":
                m_key: Any = "WickedQueenJannbrielle"
            else:
                m_key = floor.landmark_monsters.get(lkey) or ("AdultBlackDragon" if lkey == "legendary_monster" else "OrcWarrior")
            entries.append((pos[0], pos[1], m_key))

        for (gx, gy), ginfo in floor.guardians.items():
            if (gx, gy) not in visible or (gx, gy) == active_gpos:
                continue
            if engine.is_tile_identified(gx, gy):
                entries.append((gx, gy, ginfo.get("monster_id") or "orc_warrior"))

        if engine.pursuer is not None and engine.mode != GameMode.COMBAT:
            px_m, py_m = engine.pursuer["pos"]
            if (px_m, py_m) in visible and engine.is_tile_identified(px_m, py_m):
                entries.append((px_m, py_m, engine.pursuer["monster"]))

        # Sort front-to-back (southern-most row first) to match 2.5D painter's order
        entries.sort(key=lambda item: (-item[1], item[0]))
        return entries

    def pick_world_target(
        self,
        viewport: pygame.Rect,
        screen_pos: tuple[int, int],
        engine: GameEngine,
    ) -> tuple[tuple[int, int] | None, bool]:
        """Resolve mouse screen position to `(tile, is_identified_monster)` using pixel-accurate 2.5D monster hitboxes."""
        if not viewport.collidepoint(screen_pos):
            return None, False
        if engine.player is not None and engine.floor is not None:
            p = engine.player
            ts = self.ts
            mx_px, my_px = screen_pos
            for gx, gy, m_key in self._visible_identified_monsters(engine):
                sx, sy = self.tile_to_screen(viewport, gx, gy)
                # Direct hit on the monster's base floor tile
                if sx <= mx_px < sx + ts and sy <= my_px < sy + ts:
                    return (gx, gy), True
                # Pixel-accurate hit on the monster's tall 2.5D upper body / head / wings above its base tile
                tok = self.assets.get_monster_sprite(m_key, flip_x=(p.x < gx))
                tw, th = tok.get_size()
                spr_x = sx + (ts - tw) // 2
                spr_y = sy + ts - th
                if spr_x <= mx_px < spr_x + tw and spr_y <= my_px < spr_y + th:
                    if tok.get_at((mx_px - spr_x, my_px - spr_y)).a > 24:
                        return (gx, gy), True
        return self.screen_to_tile(viewport, screen_pos), False

    def draw(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        *,
        path_queue: list[tuple[int, int]] | None = None,
        hover_tile: tuple[int, int] | None = None,
        hover_is_monster: bool = False,
        show_automap: bool = False,
        floating_fx: list[dict[str, Any]] | None = None,
        combat_anim: Any = None,
        dying_monster: dict[str, Any] | None = None,
        chest_open_fx: dict[str, Any] | None = None,
        exit_unseal_fx: dict[str, Any] | None = None,
        hero_aura_fx: dict[str, Any] | None = None,
        crimson_vanish_fx: dict[str, Any] | None = None,
        queen_demise_fx: dict[str, Any] | None = None,
        peewee_cutscene: dict[str, Any] | None = None,
    ) -> None:
        """Render the complete 2.5D claustrophobic dungeon into `viewport`."""
        if engine.player is None or engine.floor is None:
            return

        floor = engine.floor
        p = engine.player
        anim_chest_tile: tuple[int, int] | None = None
        if (
            chest_open_fx is not None
            and chest_open_fx.get("floor_key") == floor.floor_key
            and chest_open_fx.get("tile") is not None
        ):
            anim_chest_tile = tuple(chest_open_fx["tile"])
        self._active_chest_open_tile = anim_chest_tile
        in_pit = floor.is_pit or p.in_a_pit
        active_biome_id, bcfg = engine.data.biome_for_floor(floor.level, in_pit=in_pit)
        pal = bcfg["palette"]
        ts = self.ts

        old_clip = surface.get_clip()
        surface.set_clip(viewport)
        saved_cam_x, saved_cam_y = self.cam_x, self.cam_y
        if combat_anim is not None and hasattr(combat_anim, "blast_shake_offset"):
            bsx, bsy = combat_anim.blast_shake_offset()
            self.cam_x += bsx
            self.cam_y += bsy
        if queen_demise_fx is not None:
            from sauengard.gfx.monster_motion import queen_demise_camera_shake

            qsx, qsy = queen_demise_camera_shake(float(queen_demise_fx.get("age", 0.0)))
            self.cam_x += qsx
            self.cam_y += qsy
        if peewee_cutscene is not None and peewee_cutscene.get("floor_key") == floor.floor_key:
            pw_age = float(peewee_cutscene.get("age", 0.0))
            if 0.11 <= pw_age <= 0.25:
                u_sh = 1.0 - (pw_age - 0.11) / 0.14
                mag = 2.6 * u_sh
                self.cam_x += math.sin(pw_age * 165.0) * mag
                self.cam_y += math.cos(pw_age * 130.0) * (mag * 0.7)
        if dying_monster is not None and dying_monster.get("monster") is not None:
            dm_obj = dying_monster["monster"]
            dm_dur = max(0.25, float(dying_monster.get("duration", 0.98)))
            dm_f = max(0.0, min(1.0, float(dying_monster.get("age", 0.0)) / dm_dur))
            # Ground-slam thud right as a painted colossal dragon/beast hits the flagstones (frac ~ 0.53..0.67)
            if 0.53 <= dm_f <= 0.67 and self.assets.get_monster_death_frames(dm_obj) is not None:
                su = (dm_f - 0.53) / 0.14
                mag = 4.2 * ((1.0 - su) ** 1.45)
                self.cam_x += math.sin(dm_f * 155.0) * mag * 0.65
                self.cam_y += math.cos(dm_f * 128.0) * mag
        # Unexplored abyss is pure pitch black (multiplicative lightmap reveals lit & softly explored areas)
        surface.fill((0, 0, 0), viewport)

        visible = engine.visible_tiles
        explored = engine.explored_set()

        # Viewport-culled tile bounds (keeps 60 FPS even on 100x100+ maps)
        half_w = viewport.width // 2 + ts
        half_h = viewport.height // 2 + ts
        min_tx = max(0, int((self.cam_x - half_w) // ts))
        max_tx = min(floor.width - 1, int((self.cam_x + half_w) // ts) + 1)
        min_ty = max(0, int((self.cam_y - half_h) // ts))
        max_ty = min(floor.height - 1, int((self.cam_y + half_h) // ts) + 1)

        # Continuous world-space hero light origin (never snapped to integer grid!)
        hero_ox = self.visual_x + 0.5
        hero_oy = self.visual_y + 0.5

        # Tight Diablo-1 physical torch pool + subtle organic flame flicker (~2-4%, never strobing)
        base_torch = engine.effective_torch_radius(floor)
        torch_radius = base_torch + 0.05 * math.sin(self._time * 6.4) + 0.03 * math.cos(self._time * 11.7)
        # Update cached 2D visibility polygon (extended to viewport edges for distant hallway sconces)
        # & persistent soft exploration mask before drawing tiles so spatial culling skips pitch-black void.
        lit_cull_tiles = self.lighting.prepare_frame(
            floor,
            ox=hero_ox,
            oy=hero_oy,
            torch_radius_tiles=base_torch,
            explored_tiles=explored,
            viewport=viewport,
        )
        vis_poly = self.lighting.current_visibility_polygon

        # Gather viewport-culled live wall sconces that lie strictly within the hero's continuous LOS polygon
        # so distant hallway sconces cast warm pools down open corridors without bleeding through walls!
        sconce_lights: list[tuple[int, int, float, tuple[int, int, int]]] = []
        los_sconce_tiles: list[tuple[int, int]] = []
        emissive_flames: list[tuple[int, int, int, int]] = []
        sconce_cull_tiles: set[tuple[int, int]] = set()
        wh = self.assets.wall_height
        face_top = ts - wh
        for stx, sty in self._get_floor_live_sconces(floor, active_biome_id):
            if not (min_tx - 2 <= stx <= max_tx + 2 and min_ty - 2 <= sty <= max_ty + 2):
                continue
            # Check continuous visibility polygon against the sconce's south-facing wall & floor threshold
            if not (
                point_in_visibility_polygon(stx + 0.5, sty + 0.84, vis_poly)
                or point_in_visibility_polygon(stx + 0.5, sty + 1.06, vis_poly)
            ):
                continue
            ssx, ssy = self.tile_to_screen(viewport, stx, sty)
            scx = ssx + ts // 2
            sby = ssy + face_top + wh // 2 + 2
            # Desynced organic per-sconce flicker seeded from (stx, sty)
            s_phase = stx * 2.17 + sty * 1.73
            s_flick = (
                0.62 * math.sin(self._time * 8.4 + s_phase)
                + 0.38 * math.cos(self._time * 14.1 + s_phase * 1.31)
            )
            s_rad = ts * (1.76 + 0.08 * s_flick)
            s_tint = (
                252,
                max(210, min(252, int(round(234 + 12 * s_flick)))),
                max(176, min(236, int(round(202 + 14 * s_flick)))),
            )
            # Offset light origin slightly south along the wall normal onto lower masonry/floor seam
            sconce_lights.append((scx, sby + 4, s_rad, s_tint))
            los_sconce_tiles.append((stx, sty))
            emissive_flames.append((scx, sby, stx, sty))
            # Ensure floor & wall tiles illuminated by this distant LOS sconce are drawn beneath the lightmap
            for dty in range(max(0, sty), min(floor.height, sty + 3)):
                for dtx in range(max(0, stx - 2), min(floor.width, stx + 3)):
                    sconce_cull_tiles.add((dtx, dty))

        # Fast continuous LOS & active physical light-pool predicates so Wyrd-Sight fringe cues
        # dovetail seamlessly with both hero torchlight and distant LOS wall sconces!
        torch_fringe_r = torch_radius + 0.30
        torch_fringe_r_sq = torch_fringe_r * torch_fringe_r

        def _in_continuous_los(tx_q: int, ty_q: int) -> bool:
            return point_in_visibility_polygon(tx_q + 0.5, ty_q + 0.5, vis_poly)

        def _is_physically_lit(tx_q: int, ty_q: int) -> bool:
            dx_q = tx_q - self.visual_x
            dy_q = ty_q - self.visual_y
            if dx_q * dx_q + dy_q * dy_q <= torch_fringe_r_sq:
                return True
            for stx_q, sty_q in los_sconce_tiles:
                sdx = tx_q - stx_q
                sdy = ty_q - (sty_q + 0.65)
                if sdx * sdx + sdy * sdy <= 2.75:
                    return True
            return False

        # 1A Telengard Homage: Depth 1 Catacombs uses warm Ironstone/Terracotta-Brown masonry;
        # Depths 2-5 shift into cold tomb-slate bedrock.
        tile_style_variant = (
            "telengard_l1" if (floor.level == 1 and not in_pit and active_biome_id == "catacombs") else ""
        )
        vcfg = self.assets.TILE_STYLE_VARIANTS.get(tile_style_variant) if tile_style_variant else None
        trim_col = tuple(vcfg["wall_trim"]) if vcfg is not None else tuple(pal["wall_trim"])
        dark_edge = (8, 7, 10)
        local_lights: list[tuple[int, int, float, tuple[int, int, int], int]] = []
        fringe_threats: list[tuple[int, int, str, bool, float]] = []
        fringe_curios: list[tuple[int, int, str, bool, float]] = []
        landmark_positions = {
            pos
            for lk, pos in floor.landmarks.items()
            if lk not in ("encounter_deaf_one_1", "encounter_deaf_one_2")
        }
        guardian_room_ids = {rm.room_id for rm in floor.rooms if rm.has_guardian}

        # 1. Draw Floor, Wave 2 Storytelling Decals, & 2.5D Masonry Walls + Wall Sconces/Architecture
        for ty in range(min_ty, max_ty + 1):
            for tx in range(min_tx, max_tx + 1):
                in_vis = (tx, ty) in visible
                if (
                    not in_vis
                    and (tx, ty) not in lit_cull_tiles
                    and (tx, ty) not in sconce_cull_tiles
                    and (tx, ty) not in explored
                ):
                    continue

                sx, sy = self.tile_to_screen(viewport, tx, ty)
                if floor.is_walkable(tx, ty):
                    tile_surf = self.assets.get_floor_tile(
                        active_biome_id, tx=tx, ty=ty, style_variant=tile_style_variant
                    )
                    surface.blit(tile_surf, (sx, sy))
                    # Cast soft directional ambient-occlusion shadows from bordering walls
                    if ty > 0 and not floor.is_walkable(tx, ty - 1):
                        surface.blit(self._sh_north, (sx, sy))
                    if tx > 0 and not floor.is_walkable(tx - 1, ty):
                        surface.blit(self._sh_west, (sx, sy))
                    if tx + 1 < floor.width and not floor.is_walkable(tx + 1, ty):
                        surface.blit(self._sh_east, (sx + ts - 8, sy))
                    rm_here = floor.room_at(tx, ty)
                    in_g_room = (rm_here is not None) and (rm_here.room_id in guardian_room_ids)
                    dist_hero = math.hypot(tx - self.visual_x, ty - self.visual_y)
                    self._draw_floor_decals(
                        surface,
                        active_biome_id,
                        floor,
                        tx,
                        ty,
                        sx,
                        sy,
                        has_landmark=((tx, ty) in landmark_positions),
                        in_guardian_room=in_g_room,
                        dist_to_hero=dist_hero,
                        torch_radius=torch_radius,
                        in_vis=in_vis,
                    )
                else:
                    has_floor_below = (ty + 1 < floor.height) and floor.is_walkable(tx, ty + 1)
                    wall_surf = self.assets.get_wall_tile(
                        active_biome_id,
                        has_floor_below=has_floor_below,
                        tx=tx,
                        ty=ty,
                        style_variant=tile_style_variant,
                    )
                    surface.blit(wall_surf, (sx, sy))
                    # Sculpted 2.5D wall-cap bevel rims where solid masonry borders open corridors
                    cap_h = (ts - self.assets.wall_height) if has_floor_below else ts
                    if ty > 0 and floor.is_walkable(tx, ty - 1):
                        pygame.draw.line(surface, dark_edge, (sx, sy), (sx + ts - 1, sy), 1)
                        pygame.draw.line(surface, trim_col, (sx, sy + 1), (sx + ts - 1, sy + 1), 1)
                    if tx > 0 and floor.is_walkable(tx - 1, ty):
                        pygame.draw.line(surface, dark_edge, (sx, sy), (sx, sy + ts - 1), 1)
                        pygame.draw.line(surface, trim_col, (sx + 1, sy), (sx + 1, sy + cap_h - 1), 1)
                    if tx + 1 < floor.width and floor.is_walkable(tx + 1, ty):
                        pygame.draw.line(surface, dark_edge, (sx + ts - 1, sy), (sx + ts - 1, sy + ts - 1), 1)
                        pygame.draw.line(surface, trim_col, (sx + ts - 2, sy), (sx + ts - 2, sy + cap_h - 1), 1)
                    self._draw_wall_architecture(
                        surface,
                        active_biome_id,
                        floor,
                        tx,
                        ty,
                        sx,
                        sy,
                        has_floor_below,
                        local_lights,
                        in_vis,
                    )

        # 1b. Handcrafted Climax Boss Lairs (Depth 20 Queen, Depth 24 Ash Autokrator, Depth 25 Deaf One, Depth 26 Crimson Ghost)
        if floor.handcrafted and not floor.is_pit and floor.level in (20, 24, 25, 26):
            self._draw_boss_lair_decor(surface, viewport, floor, visible, explored, local_lights, sconce_lights)

        # 2. Track every visible interactive/occupant tile so mouse hover only shows a gold selection square
        #    when something besides bare dungeon floor (monster, fountain, chest, stairs, satchel, shadow) sits beneath it!
        _ = path_queue  # Point-and-click movement glides directly without a floor breadcrumb dot trail
        selectable_tiles: set[tuple[int, int]] = set()
        if engine.mode == GameMode.EXPLORING:
            for d_pos in engine.dropped_chests_on_floor():
                if d_pos in (visible | explored):
                    selectable_tiles.add(d_pos)
            for s_pos in engine.floor_satchels_on_floor():
                if s_pos in (visible | explored):
                    selectable_tiles.add(s_pos)

        # 3. Draw Landmarks / Props (only if explored or visible)
        discovered = set(p.discovered_interactives)
        pit_pfx = "pit " if floor.is_pit else ""
        for lkey, (lx, ly) in floor.landmarks.items():
            if lkey in ("teleporter_landing", "deaf_one_portal_gate", "crimson_ghost_focal"):
                continue
            if lkey == "elevator_landing":
                grate_tag = f"level {floor.level} elevator grate revealed"
                if (not floor.is_pit) and grate_tag in discovered and (lx, ly) in (visible | explored):
                    sx, sy = self.tile_to_screen(viewport, lx, ly)
                    grate_spr = self.assets.get_prop("iron_grate")
                    if grate_spr is not None:
                        if grate_spr.get_size() != (ts, ts):
                            grate_spr = pygame.transform.smoothscale(grate_spr, (ts, ts))
                        surface.blit(grate_spr, (sx, sy))
                continue
            if lkey == "pit_landing":
                if floor.is_pit and (lx, ly) in (visible | explored):
                    sx, sy = self.tile_to_screen(viewport, lx, ly)
                    cx_p = sx + ts // 2
                    cy_p = sy + ts // 2
                    # Subtle shaft of pale overhead gloom marking the mouth of the pit
                    shaft = pygame.Surface((ts, ts), pygame.SRCALPHA)
                    pygame.draw.ellipse(shaft, (185, 196, 212, 34), (ts // 6, ts // 6, (ts * 2) // 3, (ts * 2) // 3))
                    surface.blit(shaft, (sx, sy))
                    if (lx, ly) in visible:
                        local_lights.append((cx_p, cy_p - ts // 2, ts * 1.02, (132, 158, 196), 14))
                    rope_used = f"level {floor.level} pit rope used" in discovered
                    rappelled = f"level {floor.level} pit rappelled" in discovered
                    if not rope_used:
                        selectable_tiles.add((lx, ly))
                    if rappelled and not rope_used:
                        # Swinging braided hemp rope descending from the pit shaft overhead (zero round knobs!)
                        phase = self._time * 1.75 + lx * 0.7
                        swing = math.sin(phase) * 8.5
                        tail_lag = math.sin(phase - 0.68) * 3.6
                        top_y = sy - int(ts * 0.85)
                        bot_y = cy_p + 8
                        rope_h = max(12, bot_y - top_y)
                        segs = 12
                        pts: list[tuple[int, int]] = []
                        for si in range(segs + 1):
                            u = si / float(segs)
                            rx = cx_p + swing * (u ** 1.35) + tail_lag * (u ** 2.45)
                            ry = top_y + rope_h * u - abs(swing) * 0.14 * (u ** 1.6)
                            pts.append((int(round(rx)), int(round(ry))))

                        # Soft swaying ground shadow on the pit floor beneath the dangling rope tip
                        tip_x, tip_y = pts[-1]
                        rsh = pygame.Surface((22, 10), pygame.SRCALPHA)
                        pygame.draw.ellipse(rsh, (8, 6, 10, 95), (0, 0, 22, 10))
                        surface.blit(rsh, (tip_x - 11, cy_p + 10))

                        # Draw rope onto a small alpha overlay so the top fades naturally into the overhead shaft gloom
                        pad = 24
                        min_x = min(p[0] for p in pts) - pad
                        max_x = max(p[0] for p in pts) + pad
                        min_y = top_y - 6
                        max_y = bot_y + 18
                        rw = max(8, max_x - min_x)
                        rh = max(8, max_y - min_y)
                        rsurf = pygame.Surface((rw, rh), pygame.SRCALPHA)
                        lpts = [(px - min_x, py - min_y) for px, py in pts]

                        for si in range(segs):
                            p0 = lpts[si]
                            p1 = lpts[si + 1]
                            u_mid = (si + 0.5) / float(segs)
                            # Fade smoothly out of darkness at the very top of the pit shaft
                            alpha = int(255 * min(1.0, u_mid * 3.4))
                            pygame.draw.line(rsurf, (52, 37, 22, alpha), p0, p1, 5)
                            pygame.draw.line(rsurf, (184, 148, 96, alpha), p0, p1, 3)
                            # Subtle alternating diagonal hemp twist highlight (authentic braided grain, no round knobs)
                            mx = (p0[0] + p1[0]) // 2
                            my = (p0[1] + p1[1]) // 2
                            twist_col = (230, 198, 144, alpha) if (si % 2 == 0) else (136, 104, 62, alpha)
                            pygame.draw.line(rsurf, twist_col, (mx - 1, my - 1), (mx + 1, my + 1), 1)

                        # Frayed swinging hemp tassel strands at the free bottom tip
                        tx_l, ty_l = lpts[-1]
                        for fi, (fdx, fdy, fcol) in enumerate((
                            (-3, 6, (148, 118, 76, 225)),
                            (0, 8, (194, 162, 114, 240)),
                            (3, 6, (132, 102, 64, 220)),
                        )):
                            whip = int(round(tail_lag * 0.45))
                            pygame.draw.line(rsurf, fcol, (tx_l, ty_l), (tx_l + fdx + whip, ty_l + fdy), 1)

                        surface.blit(rsurf, (min_x, min_y))
                    elif rappelled:
                        # Severed hemp coil on the flagstones after the 1-time rope climb was spent
                        pygame.draw.arc(surface, (112, 88, 58), (cx_p - 10, cy_p + 2, 20, 10), 0.2, 5.4, 2)
                    else:
                        # Player fell in without tying a rope: show overhead dust-shaft & fallen masonry rubble (no rope!)
                        if not rope_used:
                            beam = pygame.Surface((ts, int(ts * 1.45)), pygame.SRCALPHA)
                            bw, bh = beam.get_size()
                            for bi in range(4):
                                alpha_b = 18 - bi * 3
                                inset = 10 - bi * 2
                                pygame.draw.polygon(
                                    beam,
                                    (178, 192, 208, max(4, alpha_b)),
                                    [(bw // 2 - 9 + inset // 2, 0), (bw // 2 + 9 - inset // 2, 0), (bw - 8 - inset, bh), (8 + inset, bh)],
                                )
                            # Subtle drifting dust motes falling from the broken rim above
                            for mi in range(3):
                                frac = (self._time * 0.24 + mi * 0.33 + lx * 0.17) % 1.0
                                mx_d = bw // 2 + int(math.sin(self._time * 1.2 + mi * 2.1) * 7)
                                my_d = int(frac * (bh - 8)) + 4
                                ma = int(135 * math.sin(frac * math.pi))
                                pygame.draw.circle(beam, (206, 214, 224, ma), (mx_d, my_d), 1)
                            surface.blit(beam, (sx, sy - int(ts * 0.72)))
                        # Shattered stonework fragments on the pit floor where the rim crumbled
                        rubble = (
                            (cx_p - 10, cy_p + 6, 7, 4, (84, 78, 70)),
                            (cx_p + 5, cy_p + 8, 6, 4, (70, 65, 58)),
                            (cx_p - 2, cy_p + 11, 5, 3, (96, 88, 78)),
                        )
                        for rx_r, ry_r, rw_r, rh_r, rcol_r in rubble:
                            pygame.draw.ellipse(surface, (18, 15, 14), (rx_r + 1, ry_r + 1, rw_r, rh_r))
                            pygame.draw.ellipse(surface, rcol_r, (rx_r, ry_r, rw_r, rh_r))
                continue
            if not (min_tx <= lx <= max_tx and min_ty <= ly <= max_ty):
                continue
            if (
                (lx, ly) not in visible
                and (lx, ly) not in explored
                and (lx, ly) not in lit_cull_tiles
                and (lx, ly) not in sconce_cull_tiles
            ):
                continue
            # Hide already-opened chests/safes / actively animating container / demolished altars / consumed cubes
            if lkey in ("treasure_chest", "quantum_treasure_chest", "iron_safe") and anim_chest_tile == (lx, ly):
                continue
            if lkey == "treasure_chest" and f"level {floor.level} {pit_pfx}treasure chest" in discovered:
                continue
            if lkey == "quantum_treasure_chest" and f"level {floor.level} {pit_pfx}quantum treasure chest" in discovered:
                continue
            if lkey == "altar" and f"level {floor.level} {pit_pfx}altar" in discovered:
                sx, sy = self.tile_to_screen(viewport, lx, ly)
                self._draw_shattered_altar_rubble(surface, sx, sy, seed=(lx * 31 + ly * 17))
                continue
            if lkey in (
                "quantum_cube",
                "grey_misty_cube",
                "iron_safe",
                "fallen_adventurer",
                "scrying_obelisk",
                "wishing_well",
                "black_mirror",
                "runic_forge",
            ) and f"level {floor.level} {pit_pfx}{lkey.replace('_', ' ')}" in discovered:
                continue
            if lkey == "teleporter" and f"level {floor.level} teleporter" not in discovered:
                continue
            if lkey in ("encounter_deaf_one_1", "encounter_deaf_one_2"):
                # The Deaf One is far too powerful to be detected by a novice—no black misty shadow, no fringe cue, no hover box!
                continue
            if lkey in ("encounter_sikira", "encounter_the_party"):
                tag_map = {
                    "encounter_sikira": "encounter_sikira",
                    "encounter_the_party": "encounter_the_party",
                }
                if tag_map[lkey] in discovered:
                    continue
                selectable_tiles.add((lx, ly))
                # Story NPC spots ALWAYS render as the same eerie misty cast shadow (even up close — never a bullseye!)
                sx, sy = self.tile_to_screen(viewport, lx, ly)
                shimmer = int(round(math.sin(self._time * 2.4 + lx) * 1))
                surface.blit(self.assets.get_prop("shadow_unknown"), (sx, sy + shimmer))
                if (lx, ly) in visible and _in_continuous_los(lx, ly) and not _is_physically_lit(lx, ly):
                    fringe_curios.append((sx, sy, lkey, False, lx * 1.13 + ly * 0.79))
                continue
            if lkey in ("elite_monster", "legendary_monster", "wicked_queen"):
                tag = "wicked_queen" if lkey == "wicked_queen" else f"level {floor.level} {'elite' if lkey == 'elite_monster' else 'legendary'}"
                if (
                    lkey == "wicked_queen"
                    and (
                        queen_demise_fx is not None
                        or (engine.active_monster is not None and engine.active_monster.boss_kind == "queen")
                    )
                ):
                    continue
                if tag in discovered or ((lx, ly) not in visible and (lx, ly) not in sconce_cull_tiles):
                    continue
                b_los = _in_continuous_los(lx, ly)
                b_dist = math.hypot(lx - self.visual_x, ly - self.visual_y)
                if not b_los and b_dist > 1.45:
                    continue
                selectable_tiles.add((lx, ly))
                sx, sy = self.tile_to_screen(viewport, lx, ly)
                if lkey == "wicked_queen":
                    boss_mid = "WickedQueenJannbrielle"
                else:
                    boss_mid = floor.landmark_monsters.get(lkey) or ("AdultBlackDragon" if lkey == "legendary_monster" else "OrcWarrior")
                b_in_fringe = ((lx, ly) in visible) and b_los and (not _is_physically_lit(lx, ly))
                if engine.is_tile_identified(lx, ly):
                    b_flip = (p.x < lx)
                    self._draw_monster_token(
                        surface, sx, sy, boss_mid, flip_x=b_flip, phase_seed=(lx * 1.1 + ly * 0.9), in_combat=False
                    )
                    if b_in_fringe:
                        fringe_threats.append((sx, sy, boss_mid, True, lx * 1.1 + ly * 0.9))
                else:
                    if b_in_fringe:
                        fringe_threats.append((sx, sy, boss_mid, False, lx * 1.1 + ly * 0.9))
                    else:
                        shimmer = int(round(math.sin(self._time * 2.4 + lx) * 1))
                        surface.blit(self.assets.get_prop("shadow_unknown"), (sx, sy + shimmer))
                continue

            sx, sy = self.tile_to_screen(viewport, lx, ly)
            # Hide the staircase archway art during the Stairway Guardian battle (or if a combat monster stands on it)
            # so earthy/dark guardians like the Troglodyte stand out crisply against the dungeon floor!
            if lkey in ("exit", "staircase", "town_staircase"):
                active_m = engine.active_monster if engine.mode in (GameMode.COMBAT, GameMode.PROMPT) else None
                m_pos_now = self._resolve_combat_monster_tile(engine) if active_m is not None else None
                dying_m = dying_monster.get("monster") if isinstance(dying_monster, dict) else None
                dying_pos = dying_monster.get("tile") if isinstance(dying_monster, dict) else None
                if (
                    (lkey == "exit" and active_m is not None and active_m.boss_kind in ("exit", "deaf_one"))
                    or (lkey == "exit" and dying_m is not None and getattr(dying_m, "boss_kind", "") in ("exit", "deaf_one"))
                    or (m_pos_now == (lx, ly))
                    or (dying_pos == (lx, ly))
                ):
                    continue
            selectable_tiles.add((lx, ly))
            if lkey == "exit" and floor.handcrafted and floor.level == 24 and not engine.is_exit_cleared(24):
                if (lx, ly) in visible or (lx, ly) in sconce_cull_tiles:
                    self._draw_monster_token(
                        surface,
                        sx,
                        sy,
                        "AshAutokrator",
                        flip_x=(p.x < lx),
                        phase_seed=(lx * 1.1 + ly * 0.9),
                        in_combat=False,
                    )
                continue
            if lkey == "exit" and floor.handcrafted and floor.level == 25 and not p.deaf_one_slain:
                if (lx, ly) in visible or (lx, ly) in sconce_cull_tiles:
                    self._draw_monster_token(
                        surface,
                        sx,
                        sy,
                        "TheDeafOne",
                        flip_x=(p.x < lx),
                        phase_seed=(lx * 1.1 + ly * 0.9),
                        in_combat=False,
                    )
                continue
            if lkey == "exit" and floor.handcrafted and floor.level == 26:
                continue
            is_open_exit = (lkey == "exit" and engine.is_exit_cleared(floor.level))
            is_town_stairs = (lkey == "town_staircase")
            is_barred_stairs = (lkey == "staircase" and not floor.is_pit and (floor.level == 1 or floor.level >= 20))
            is_revealed_tp = (lkey == "teleporter")
            curio_ident = (
                lkey == "staircase"
                or is_open_exit
                or is_town_stairs
                or is_revealed_tp
                or engine.is_tile_identified(lx, ly)
            )
            # Queue subtle post-lightmap Wyrd-Sight fringe wisp/glint when curio is in continuous LOS
            # beyond active torch/sconce pools (skip extra glint on already-explored identified rooms
            # or brightly self-lit ember landmarks like an identified runic forge / open torchlit stairs)
            self_lit_ember = curio_ident and (lkey in ("runic_forge", "town_staircase") or is_open_exit)
            if (
                (lx, ly) in visible
                and _in_continuous_los(lx, ly)
                and not _is_physically_lit(lx, ly)
                and not self_lit_ember
                and (not curio_ident or (lx, ly) not in explored)
            ):
                fringe_curios.append((sx, sy, lkey, curio_ident, lx * 1.21 + ly * 0.87))
            if curio_ident:
                if is_open_exit:
                    pulse = 0.72 + 0.18 * math.sin(self._time * 5.8) + 0.10 * math.cos(self._time * 10.7)
                    glow_s = ts + 26
                    glow = pygame.Surface((glow_s, glow_s), pygame.SRCALPHA)
                    gc = glow_s // 2
                    for ring_i in range(6, 0, -1):
                        rf = ring_i / 6.0
                        a = int(round((13.0 * ((1.0 - rf) ** 1.5) + 4.0) * pulse))
                        pygame.draw.circle(glow, (242, 140, 42, a), (gc, gc), max(4, int(round((gc - 2) * rf))))
                    surface.blit(glow, (sx - 13, sy - 13))
                elif is_town_stairs:
                    # Smooth flickering warm amber torchlight emanating from the arched stone entrance
                    pulse = 0.74 + 0.16 * math.sin(self._time * 6.4) + 0.10 * math.cos(self._time * 11.3)
                    glow_s = ts + 28
                    glow = pygame.Surface((glow_s, glow_s), pygame.SRCALPHA)
                    gc = glow_s // 2
                    for ring_i in range(6, 0, -1):
                        rf = ring_i / 6.0
                        a = int(round((14.0 * ((1.0 - rf) ** 1.5) + 4.0) * pulse))
                        pygame.draw.circle(glow, (248, 154, 48, a), (gc, gc), max(4, int(round((gc - 2) * rf))))
                    surface.blit(glow, (sx - 14, sy - 14))
                elif lkey == "staircase":
                    if is_barred_stairs:
                        # Level 1 is cold barred & chained iron (no open torchlight); Depth 20 pulses with eerie Wyrd seal!
                        if floor.level >= 20:
                            pulse = 0.65 + 0.35 * math.sin(self._time * 3.8 + lx)
                            glow_s = ts + 18
                            glow = pygame.Surface((glow_s, glow_s), pygame.SRCALPHA)
                            gc = glow_s // 2
                            for ring_i in range(4, 0, -1):
                                rf = ring_i / 4.0
                                a = int(round((12.0 * ((1.0 - rf) ** 1.5) + 3.0) * pulse))
                                pygame.draw.circle(glow, (148, 72, 212, a), (gc, gc), max(4, int(round((gc - 2) * rf))))
                            surface.blit(glow, (sx - 9, sy - 9))
                    else:
                        pulse = 0.78 + 0.14 * math.sin(self._time * 5.2) + 0.08 * math.cos(self._time * 9.8)
                        glow_s = ts + 18
                        glow = pygame.Surface((glow_s, glow_s), pygame.SRCALPHA)
                        gc = glow_s // 2
                        for ring_i in range(5, 0, -1):
                            rf = ring_i / 5.0
                            a = int(round((10.0 * ((1.0 - rf) ** 1.5) + 3.0) * pulse))
                            pygame.draw.circle(glow, (236, 138, 40, a), (gc, gc), max(4, int(round((gc - 2) * rf))))
                        surface.blit(glow, (sx - 9, sy - 9))
                elif is_revealed_tp:
                    # Pulsing violet-cyan Quantum waypoint glow once sprung & revealed!
                    pulse = 0.65 + 0.35 * math.sin(self._time * 4.4 + lx)
                    glow_s = ts + 20
                    glow = pygame.Surface((glow_s, glow_s), pygame.SRCALPHA)
                    gc = glow_s // 2
                    for ring_i in range(5, 0, -1):
                        rf = ring_i / 5.0
                        a = int(round((14.0 * ((1.0 - rf) ** 1.4) + 3.0) * pulse))
                        pygame.draw.circle(glow, (168, 92, 246, a), (gc, gc), max(4, int(round((gc - 2) * rf))))
                    surface.blit(glow, (sx - 10, sy - 10))
                elif lkey == "quantum_cube":
                    # Hovering Telengard Multicolored Cube: feathered floor shadow + shifting prismatic halo + levitation!
                    bob = int(round(math.sin(self._time * 2.9 + lx * 0.7) * 4.0))
                    sh_w = max(20, int(ts * 0.62) - max(0, -bob))
                    sh_h = max(8, int(ts * 0.22))
                    sh = self._get_contact_shadow(sh_w, sh_h, peak_alpha=156)
                    surface.blit(sh, (sx + (ts - sh.get_width()) // 2, sy + ts - sh.get_height() - 3))
                    prism_cols = (
                        (218, 66, 86),
                        (62, 206, 132),
                        (176, 98, 250),
                        (236, 186, 72),
                        (74, 188, 240),
                    )
                    c_f = (self._time * 1.15 + lx * 0.4) % len(prism_cols)
                    c0 = prism_cols[int(c_f)]
                    c1 = prism_cols[(int(c_f) + 1) % len(prism_cols)]
                    mix = c_f - int(c_f)
                    pr_col = (
                        int(c0[0] + (c1[0] - c0[0]) * mix),
                        int(c0[1] + (c1[1] - c0[1]) * mix),
                        int(c0[2] + (c1[2] - c0[2]) * mix),
                    )
                    glow_s = ts + 18
                    glow = pygame.Surface((glow_s, glow_s), pygame.SRCALPHA)
                    gc = glow_s // 2
                    for ring_i in range(4, 0, -1):
                        rf = ring_i / 4.0
                        a = int(round(14.0 * ((1.0 - rf) ** 1.4) + 5.0))
                        pygame.draw.circle(glow, (*pr_col, a), (gc, gc), max(4, int(round((gc - 4) * rf))))
                    surface.blit(glow, (sx - 9, sy - 11 + bob))
                    cube_pop = self._enhance_entity_pop(self.assets.get_prop("quantum_cube"), lift=1.15, ao_alpha=54)
                    surface.blit(cube_pop, (sx - 2, sy - 5 + bob))
                    continue
                elif lkey == "grey_misty_cube":
                    # Hovering Telengard Grey Misty Cube: feathered floor shadow + ghostly levitation + pale fog halo
                    bob = int(round(math.sin(self._time * 2.2 + ly * 0.9) * 4.0))
                    sh_w = max(20, int(ts * 0.62) - max(0, -bob))
                    sh_h = max(8, int(ts * 0.22))
                    sh = self._get_contact_shadow(sh_w, sh_h, peak_alpha=136)
                    surface.blit(sh, (sx + (ts - sh.get_width()) // 2, sy + ts - sh.get_height() - 3))
                    glow_s = ts + 20
                    glow = pygame.Surface((glow_s, glow_s), pygame.SRCALPHA)
                    gc = glow_s // 2
                    pulse = 0.72 + 0.28 * math.sin(self._time * 3.1 + lx)
                    for ring_i in range(4, 0, -1):
                        rf = ring_i / 4.0
                        a = int(round((12.0 * ((1.0 - rf) ** 1.4) + 3.0) * pulse))
                        pygame.draw.circle(glow, (176, 194, 206, a), (gc, gc), max(4, int(round((gc - 3) * rf))))
                    surface.blit(glow, (sx - 10, sy - 10 + bob))
                    gcube_pop = self._enhance_entity_pop(self.assets.get_prop("grey_misty_cube"), lift=1.12, ao_alpha=46)
                    surface.blit(gcube_pop, (sx - 2, sy - 5 + bob))
                    continue
                elif lkey in ("scrying_obelisk", "runic_forge", "black_mirror"):
                    aura_col = (
                        (88, 212, 218)
                        if lkey == "scrying_obelisk"
                        else ((244, 148, 52) if lkey == "runic_forge" else (142, 92, 210))
                    )
                    pulse = 0.70 + 0.30 * math.sin(self._time * 3.8 + lx)
                    glow_s = ts + 18
                    glow = pygame.Surface((glow_s, glow_s), pygame.SRCALPHA)
                    gc = glow_s // 2
                    for ring_i in range(4, 0, -1):
                        rf = ring_i / 4.0
                        a = int(round((12.0 * ((1.0 - rf) ** 1.4) + 3.0) * pulse))
                        pygame.draw.circle(glow, (*aura_col, a), (gc, gc), max(4, int(round((gc - 3) * rf))))
                    surface.blit(glow, (sx - 9, sy - 9))

                prop_key = "staircase_barred" if is_barred_stairs else ("staircase" if is_town_stairs else lkey)
                prop_surf = self.assets.get_prop(prop_key)
                is_dry_fountain = (lkey == "fountain" and f"level {floor.level} {pit_pfx}fountain" in discovered)
                is_freestanding_relic = lkey in (
                    "treasure_chest",
                    "quantum_chest",
                    "fountain",
                    "altar",
                    "iron_safe",
                    "fallen_adventurer",
                    "wishing_well",
                    "runic_forge",
                    "scrying_obelisk",
                    "black_mirror",
                    "throne",
                )
                if is_freestanding_relic:
                    sh = self._get_contact_shadow(int(ts * 0.74), int(ts * 0.24), peak_alpha=144)
                    surface.blit(sh, (sx + (ts - sh.get_width()) // 2, sy + ts - sh.get_height() - 2))
                if is_dry_fountain:
                    dry_surf = prop_surf.copy()
                    dry_surf.fill((126, 120, 114, 255), special_flags=pygame.BLEND_RGBA_MULT)
                    surface.blit(dry_surf, (sx, sy))
                elif is_freestanding_relic:
                    prop_pop = self._enhance_entity_pop(prop_surf, lift=1.11, ao_alpha=46)
                    surface.blit(prop_pop, (sx - 2, sy - 2))
                else:
                    surface.blit(prop_surf, (sx, sy))
                if lkey == "fountain":
                    self._draw_fountain_detail(
                        surface,
                        sx,
                        sy,
                        is_dry=is_dry_fountain,
                        phase_seed=(lx * 1.13 + ly * 0.71),
                    )
                elif lkey in ("black_mirror", "scrying_obelisk"):
                    self._draw_wyrd_specular_sweep(
                        surface,
                        prop_surf,
                        sx,
                        sy,
                        lkey,
                        phase_seed=(lx * 0.83 + ly * 1.29),
                    )
                elif lkey == "runic_forge":
                    self._draw_runic_forge_embers(
                        surface,
                        sx,
                        sy,
                        phase_seed=(lx * 0.91 + ly * 0.57),
                    )
                elif (
                    lkey == "exit"
                    and is_open_exit
                    and exit_unseal_fx is not None
                    and exit_unseal_fx.get("floor_key") == floor.floor_key
                    and tuple(exit_unseal_fx.get("tile") or ()) == (lx, ly)
                ):
                    self._draw_exit_unseal_fx(surface, sx, sy, exit_unseal_fx)
                # Subtle localized ambient light pools for glowing dungeon landmarks (strictly inside continuous LOS)
                if (lx, ly) in visible and _in_continuous_los(lx, ly):
                    lcx, lcy = sx + ts // 2, sy + ts // 2
                    if lkey == "runic_forge":
                        local_lights.append((lcx, lcy, ts * 1.45, (236, 138, 62), 34))
                    elif lkey == "quantum_cube":
                        local_lights.append((lcx, lcy, ts * 1.35, (154, 108, 228), 32))
                    elif lkey in ("grey_misty_cube", "scrying_obelisk"):
                        local_lights.append((lcx, lcy, ts * 1.20, (112, 186, 206), 26))
                    elif lkey == "altar" and f"level {floor.level} {pit_pfx}altar" not in discovered:
                        local_lights.append((lcx, lcy, ts * 1.15, (196, 56, 68), 24))
                    elif lkey == "exit" and is_open_exit:
                        local_lights.append((lcx, lcy, ts * 1.30, (108, 204, 224), 26))
                    elif lkey in ("town_staircase", "staircase") and not is_barred_stairs:
                        local_lights.append((lcx, lcy, ts * 1.35, (238, 152, 74), 28))
            else:
                shimmer = int(round(math.sin(self._time * 2.4 + lx) * 1))
                surface.blit(self.assets.get_prop("shadow_unknown"), (sx, sy + shimmer))

        # 4. Draw Visible OSR Stocked Room Guardians (crisp inside torch/sconce pool; 2A Wyrd-Sight glinting eyes in dark fringe!)
        active_gpos = engine.active_guardian_pos if engine.mode in (GameMode.COMBAT, GameMode.PROMPT) else None
        for (gx, gy), ginfo in floor.guardians.items():
            if ((gx, gy) not in visible and (gx, gy) not in sconce_cull_tiles) or (gx, gy) == active_gpos:
                continue
            g_los = _in_continuous_los(gx, gy)
            g_dist = math.hypot(gx - self.visual_x, gy - self.visual_y)
            if not g_los and g_dist > 1.45:
                continue
            selectable_tiles.add((gx, gy))
            sx, sy = self.tile_to_screen(viewport, gx, gy)
            g_mid = ginfo.get("monster_id") or "orc_warrior"
            in_fringe = ((gx, gy) in visible) and g_los and (not _is_physically_lit(gx, gy))
            g_ident = engine.is_tile_identified(gx, gy)
            if g_ident:
                g_flip = (p.x < gx)
                if ginfo.get("kind") == "bounty":
                    bpulse = 0.55 + 0.45 * math.sin(self._time * 5.2 + gx)
                    baura = pygame.Surface((ts + 12, 22), pygame.SRCALPHA)
                    pygame.draw.ellipse(baura, (42, 12, 14, int(115 + 45 * bpulse)), (2, 2, ts + 8, 18))
                    pygame.draw.ellipse(baura, (236, 188, 76, int(155 + 80 * bpulse)), (3, 3, ts + 6, 16), 2)
                    pygame.draw.ellipse(baura, (214, 58, 66, int(130 + 65 * bpulse)), (6, 5, ts, 12), 1)
                    surface.blit(baura, (sx - 6, sy + ts - 20))
                elif str(ginfo.get("kind", "")).startswith("crimson_ghost_"):
                    cpulse = 0.55 + 0.45 * math.sin(self._time * 3.8 + gx)
                    caura = pygame.Surface((ts + 16, 24), pygame.SRCALPHA)
                    pygame.draw.ellipse(caura, (68, 10, 18, int(110 + 50 * cpulse)), (2, 2, ts + 12, 20))
                    pygame.draw.ellipse(caura, (226, 46, 62, int(140 + 75 * cpulse)), (4, 4, ts + 8, 16), 2)
                    surface.blit(caura, (sx - 8, sy + ts - 21))
                self._draw_monster_token(
                    surface, sx, sy, g_mid, flip_x=g_flip, phase_seed=(gx * 1.3 + gy * 0.7), in_combat=False
                )
                if in_fringe:
                    fringe_threats.append((sx, sy, g_mid, True, gx * 1.3 + gy * 0.7))
            else:
                if in_fringe:
                    fringe_threats.append((sx, sy, g_mid, False, gx * 1.3 + gy * 0.7))
                else:
                    shimmer = int(round(math.sin(self._time * 2.4 + gx) * 1))
                    surface.blit(self.assets.get_prop("shadow_unknown"), (sx, sy + shimmer))

        # 4b. Draw Active Pursuing Monster if within visible torchlight, sconce pool, or Wyrd-Sight fringe
        if engine.pursuer is not None and engine.mode != GameMode.COMBAT:
            px_m, py_m = engine.pursuer["pos"]
            if (px_m, py_m) in visible or (px_m, py_m) in sconce_cull_tiles:
                p_los = _in_continuous_los(px_m, py_m)
                p_dist = math.hypot(px_m - self.visual_x, py_m - self.visual_y)
                if p_los or p_dist <= 1.45:
                    selectable_tiles.add((px_m, py_m))
                    sx, sy = self.tile_to_screen(viewport, px_m, py_m)
                    p_mon = engine.pursuer["monster"]
                    p_mid = getattr(p_mon, "id", str(p_mon))
                    in_fringe = ((px_m, py_m) in visible) and p_los and (not _is_physically_lit(px_m, py_m))
                    if engine.is_tile_identified(px_m, py_m):
                        p_flip = (p.x < px_m)
                        self._draw_monster_token(
                            surface, sx, sy, p_mon, flip_x=p_flip, phase_seed=1.1, in_combat=True
                        )
                        if in_fringe:
                            fringe_threats.append((sx, sy, p_mid, True, 1.1))
                    else:
                        if in_fringe:
                            fringe_threats.append((sx, sy, p_mid, False, 1.1))
                        else:
                            shimmer = int(round(math.sin(self._time * 2.4 + px_m) * 1))
                            surface.blit(self.assets.get_prop("shadow_unknown"), (sx, sy + shimmer))

        # 4b-ii. Crimson Ghost 1946 Cyclotrode Static Dematerialization Animation
        if crimson_vanish_fx is not None and crimson_vanish_fx.get("tile") is not None:
            vx, vy = tuple(crimson_vanish_fx["tile"])
            vsx, vsy = self.tile_to_screen(viewport, vx, vy)
            self._draw_crimson_vanish_fx(surface, vsx, vsy, crimson_vanish_fx, flip_x=(p.x < vx))

        # 4c. Foreground Gold Selection Square ONLY when hovering a monster or interactive dungeon object
        #     (fountain, chest, altar, stairs, satchel, misty shadow, etc. — never on bare dungeon floor!)
        if (
            engine.mode == GameMode.EXPLORING
            and hover_tile is not None
            and (hover_is_monster or hover_tile in selectable_tiles)
        ):
            hx, hy = self.tile_to_screen(viewport, hover_tile[0], hover_tile[1])
            pulse = 0.84 + 0.16 * math.sin(self._time * 5.6)
            gold_frame = (
                min(255, int(round(228 * pulse))),
                min(255, int(round(186 * pulse))),
                min(255, int(round(78 * pulse))),
            )
            gold_bright = (
                min(255, int(round(252 * pulse))),
                min(255, int(round(224 * pulse))),
                min(255, int(round(126 * pulse))),
            )
            sel_fill = pygame.Surface((ts - 4, ts - 4), pygame.SRCALPHA)
            pygame.draw.rect(sel_fill, (238, 198, 92, int(round(24 * pulse))), sel_fill.get_rect(), border_radius=4)
            surface.blit(sel_fill, (hx + 2, hy + 2))
            pygame.draw.rect(surface, gold_frame, (hx + 2, hy + 2, ts - 4, ts - 4), 2, border_radius=4)
            c_len = max(7, ts // 6)
            x0, y0, x1, y1 = hx + 2, hy + 2, hx + ts - 3, hy + ts - 3
            for cx_c, cy_c, dx_c, dy_c in (
                (x0, y0, c_len, c_len),
                (x1, y0, -c_len, c_len),
                (x0, y1, c_len, -c_len),
                (x1, y1, -c_len, -c_len),
            ):
                pygame.draw.line(surface, gold_bright, (cx_c, cy_c), (cx_c + dx_c, cy_c), 2)
                pygame.draw.line(surface, gold_bright, (cx_c, cy_c), (cx_c, cy_c + dy_c), 2)

        # 4d. Harmless Ambient 8-Directional Dungeon Rats (immediately scatter/clear during combat so none sit underfoot!)
        if floor.floor_key != self._critter_floor_key:
            self._sync_dungeon_critters(engine)
        if engine.mode != GameMode.COMBAT and engine.active_monster is None:
            self._draw_dungeon_rats(surface, viewport, visible, _in_continuous_los)
        elif self._dungeon_rats:
            self._dungeon_rats = [
                r for r in self._dungeon_rats
                if math.hypot(float(r["x"]) - p.x, float(r["y"]) - p.y) > 4.5
            ]

        # Track visible tall monster upper-body rects so render_lightmap keeps their heads/wings illuminated in hallways!
        self._frame_tall_monster_rects: list[tuple[int, int, int, int, int, int]] = []

        # 5. Draw Player & Active Allies & Single Active Combat Monster
        psx, psy = self.tile_to_screen(viewport, self.visual_x, self.visual_y)
        torch_col = tuple(pal["torch"])

        # Resolve combat monster tile first so player & companions face the foe cleanly in battle
        m_tile: tuple[int, int] | None = None
        if queen_demise_fx is not None and queen_demise_fx.get("tile") is not None:
            qtile = tuple(queen_demise_fx["tile"])
            m_tile = qtile
            self._set_facing(self._delta_to_dir8(qtile[0] - p.x, qtile[1] - p.y))
        elif engine.mode in (GameMode.COMBAT, GameMode.PROMPT) and engine.active_monster is not None:
            m_tile = self._resolve_combat_monster_tile(engine)
            self._set_facing(self._delta_to_dir8(m_tile[0] - p.x, m_tile[1] - p.y))
        elif dying_monster is not None and dying_monster.get("tile") is not None:
            dtile = dying_monster["tile"]
            self._set_facing(self._delta_to_dir8(dtile[0] - p.x, dtile[1] - p.y))

        # Ensure every recruited ally has a clean non-overlapping tile position (single-file trail or combat lineup)
        active_allies = p.active_allies()
        if active_allies:
            ally_targets = self._compute_ally_targets(engine, m_tile)
            for ally in active_allies:
                cur_ap = self._ally_visual_pos.get(ally.id)
                on_queen_tile = (
                    queen_demise_fx is not None
                    and m_tile is not None
                    and cur_ap is not None
                    and (int(round(cur_ap[0])), int(round(cur_ap[1]))) == m_tile
                )
                far_during_demise = (
                    queen_demise_fx is not None
                    and cur_ap is not None
                    and math.hypot(cur_ap[0] - p.x, cur_ap[1] - p.y) > 3.2
                )
                if cur_ap is None or on_queen_tile or far_during_demise:
                    tx, ty = ally_targets.get(ally.id, (p.x, p.y))
                    self._ally_visual_pos[ally.id] = [float(tx), float(ty)]
                if queen_demise_fx is not None and m_tile is not None:
                    ap_now = self._ally_visual_pos.get(ally.id, [float(p.x), float(p.y)])
                    q_dir = self._delta_to_dir8(m_tile[0] - ap_now[0], m_tile[1] - ap_now[1])
                    self._ally_facing_dir[ally.id] = q_dir
                    self._ally_facing_left[ally.id] = q_dir in ("w", "nw", "sw")
                elif cur_ap is None or on_queen_tile:
                    self._ally_facing_left[ally.id] = self.facing_left
                    self._ally_facing_dir[ally.id] = self.facing_dir

        # Pre-query active companion combat poses/offsets so darting corridor allies depth-sort naturally
        ally_anim_map: dict[str, tuple[str, int, int]] = {}
        for ally in active_allies:
            apos = self._ally_visual_pos.get(ally.id, [float(p.x), float(p.y)])
            if combat_anim is not None and hasattr(combat_anim, "ally_pose_and_offset"):
                ally_anim_map[ally.id] = combat_anim.ally_pose_and_offset(ally.id, (apos[0], apos[1]), ts)
            else:
                ally_anim_map[ally.id] = ("", 0, 0)

        # Depth-sort hero, companions, dropped hoarded chests, and active/dying monster by world Y
        draw_queue: list[tuple[float, int, Any]] = []

        for idx, ally in enumerate(active_allies):
            apos = self._ally_visual_pos.get(ally.id, [float(p.x), float(p.y)])
            a_pose, a_dx, a_dy = ally_anim_map.get(ally.id, ("", 0, 0))
            sort_y = apos[1] + (a_dy / float(max(1, ts)))
            # Boost tie-breaker when an ally is actively attacking so corridor lunges read clearly
            sort_tie = 15 if a_pose in ("melee_windup", "melee_strike", "cast_channel") else idx
            draw_queue.append((sort_y, sort_tie, ("ally", ally, apos[0], apos[1])))

        draw_queue.append((self.visual_y, 10, ("player", None, self.visual_x, self.visual_y)))

        for (hx_c, hy_c) in engine.dropped_chests_on_floor():
            if (hx_c, hy_c) == anim_chest_tile:
                continue
            if (hx_c, hy_c) in (visible | explored) and (m_tile is None or (hx_c, hy_c) != m_tile):
                draw_queue.append((float(hy_c), 12, ("hoard_chest", None, hx_c, hy_c)))

        for (sx_s, sy_s), sat_items in engine.floor_satchels_on_floor().items():
            if sat_items and (sx_s, sy_s) in (visible | explored) and (m_tile is None or (sx_s, sy_s) != m_tile):
                draw_queue.append((float(sy_s), 11, ("abandoned_satchel", list(sat_items), sx_s, sy_s)))

        if anim_chest_tile is not None and chest_open_fx is not None:
            ax_c, ay_c = anim_chest_tile
            if (ax_c, ay_c) in (visible | explored):
                draw_queue.append((float(ay_c), 12, ("opening_chest", chest_open_fx, ax_c, ay_c)))

        monster_screen_pos: tuple[int, int] | None = None
        if queen_demise_fx is not None and queen_demise_fx.get("monster") is not None and queen_demise_fx.get("tile") is not None:
            qm = queen_demise_fx["monster"]
            qtile = queen_demise_fx["tile"]
            mx, my = self.tile_to_screen(viewport, qtile[0], qtile[1])
            monster_screen_pos = (mx, my)
            draw_queue.append((float(qtile[1]), 20, ("queen_demise", qm, qtile[0], qtile[1])))
        elif m_tile is not None and engine.active_monster is not None:
            mx, my = self.tile_to_screen(viewport, m_tile[0], m_tile[1])
            monster_screen_pos = (mx, my)
            draw_queue.append((float(m_tile[1]), 20, ("monster", engine.active_monster, m_tile[0], m_tile[1])))
        elif dying_monster is not None and dying_monster.get("monster") is not None:
            dm = dying_monster["monster"]
            dtile = dying_monster["tile"]
            mx, my = self.tile_to_screen(viewport, dtile[0], dtile[1])
            monster_screen_pos = (mx, my)
            draw_queue.append((float(dtile[1]), 20, ("dying_monster", dm, dtile[0], dtile[1])))

        if peewee_cutscene is not None and peewee_cutscene.get("floor_key") == floor.floor_key:
            st_x, st_y = tuple(peewee_cutscene.get("start_tile", (p.x, p.y)))
            # Compute current visual Y for accurate depth sorting behind/in front of hero & walls!
            pw_age = float(peewee_cutscene.get("age", 0.0))
            pw_dur = max(1.2, float(peewee_cutscene.get("duration", 1.85)))
            pw_sw = float(peewee_cutscene.get("swing_end", 0.54))
            pw_wd = float(peewee_cutscene.get("walk_dur", max(0.55, pw_dur - pw_sw)))
            pw_sort_y = float(st_y)
            if pw_age >= pw_sw:
                walk_t = max(0.0, min(1.0, (pw_age - pw_sw) / max(0.25, pw_wd)))
                pts = [(float(st_x), float(st_y))] + [(float(tx), float(ty)) for tx, ty in peewee_cutscene.get("escape_path", [])]
                segs = max(1, len(pts) - 1)
                idx = min(segs - 1, int(walk_t * segs))
                frac = walk_t * segs - idx
                pw_sort_y = pts[idx][1] + (pts[idx + 1][1] - pts[idx][1]) * frac
            draw_queue.append((pw_sort_y, 19, ("peewee_cutscene", peewee_cutscene, st_x, st_y)))
        elif (
            getattr(engine, "peewee_actor", None) is not None
            and engine.peewee_actor.get("floor_key") == floor.floor_key
        ):
            pw_tile = tuple(engine.peewee_actor["tile"])
            vis_pw = self._peewee_vis
            pw_wx = float(vis_pw["wx"]) if (vis_pw is not None and vis_pw.get("floor_key") == floor.floor_key) else float(pw_tile[0])
            pw_wy = float(vis_pw["wy"]) if (vis_pw is not None and vis_pw.get("floor_key") == floor.floor_key) else float(pw_tile[1])
            if (int(round(pw_wx)), int(round(pw_wy))) in visible or pw_tile in visible:
                draw_queue.append((pw_wy, 19, ("peewee_patrol", vis_pw, pw_wx, pw_wy)))

        draw_queue.sort(key=lambda item: (item[0], item[1]))

        walk_f = self.current_walk_frame(engine)
        bx, by = self.wall_bump_offset_px()
        c_pose = ""
        lunge_x = lunge_y = 0
        if combat_anim is not None:
            c_pose, lunge_x, lunge_y = combat_anim.player_pose_and_offset()

        # Act IV Queen Demise Victory Rally timing (staggered celebratory lift & golden rally glint!)
        q_rally_age = 0.0
        if queen_demise_fx is not None:
            from sauengard.gfx.monster_motion import QUEEN_DEMISE_RALLY_START

            q_rally_age = max(0.0, float(queen_demise_fx.get("age", 0.0)) - QUEEN_DEMISE_RALLY_START)
        ally_rally_order = {"torbron": 0, "magnus": 1, "vozzbozz": 2, "sikira": 3}

        for _, _, entry in draw_queue:
            kind, obj, ex, ey = entry
            if kind == "ally":
                ally = obj
                asx, asy = self.tile_to_screen(viewport, ex, ey)
                a_pose, a_dx, a_dy = ally_anim_map.get(ally.id, ("", 0, 0))
                if not a_pose and ally.retreating:
                    a_pose = "recovering"
                rally_glint_a = 0
                if q_rally_age > 0.0:
                    r_idx = ally_rally_order.get(ally.id, 0)
                    rt = q_rally_age - r_idx * 0.14
                    if rt > 0.0:
                        if ally.id == "vozzbozz":
                            # Vozzbozz does not cheer or jump: he plants his boots, lowers his staff, and bows his head in half relief, half sorrow.
                            a_pose = "victory_bow"
                            rally_glint_a = 0
                        else:
                            # Grounded martial salute: boots planted firmly on stone, subtle half-step inward, weapon raised steadily skyward!
                            step_ease = min(1.0, rt / 0.45)
                            dx_to_hero = float(p.x - ex)
                            dy_to_hero = float(p.y - ey)
                            dist_h = max(1.0, math.hypot(dx_to_hero, dy_to_hero))
                            a_dx += int(round((dx_to_hero / dist_h) * 4.5 * step_ease))
                            a_dy += int(round((dy_to_hero / dist_h) * 3.0 * step_ease))
                            a_pose = "victory_salute"
                            rally_glint_a = int(round(170 * math.sin(min(1.0, rt / 1.65) * math.pi)))
                a_walk_f = 0 if a_pose else self.current_ally_walk_frame(ally.id)
                a_flip = self._ally_facing_left.get(ally.id, self.facing_left)
                a_dir = self._ally_facing_dir.get(ally.id, self.facing_dir)
                spr = self.assets.get_ally_sprite(
                    ally.id,
                    flip_x=a_flip,
                    direction=a_dir,
                    walk_frame=a_walk_f,
                    combat_pose=a_pose,
                )
                # Feathered grounded contact shadow beneath companion (wider for Magnus/Tor'Bron)
                sh_scale = 0.72 if ally.id in ("magnus", "torbron") else 0.62
                sh = self._get_contact_shadow(int(ts * sh_scale), int(ts * 0.22), peak_alpha=154)
                shadow_y = asy + ts - sh.get_height() - 2 + (0 if a_pose == "cast_channel" else a_dy)
                surface.blit(sh, (asx + (ts - sh.get_width()) // 2 + a_dx, shadow_y))

                # Anchor boots flush with floor contact shadow (compensates for 16/224 rotation padding)
                foot_pad = int(round(spr.get_height() * (16.0 / 224.0)))
                draw_x = asx + (ts - spr.get_width()) // 2 + a_dx
                draw_y = asy + ts - spr.get_height() + foot_pad - 2 + a_dy
                spr_pop = self._enhance_entity_pop(spr, lift=1.14, ao_alpha=54)
                surface.blit(spr_pop, (draw_x - 2, draw_y - 2))
                if rally_glint_a > 12:
                    # Subtle rising warm golden victory embers (no crosses over heads!)
                    for ei in range(3):
                        eu = (q_rally_age * 1.15 + ei * 0.33 + r_idx * 0.17) % 1.0
                        ea = max(0, min(255, int(round(rally_glint_a * math.sin(eu * math.pi)))))
                        if ea > 10:
                            ex_m = asx + ts // 2 + a_dx + int(round(math.sin(eu * 5.0 + ei * 2.1) * 10.0))
                            ey_m = draw_y + int(round(spr.get_height() * 0.45 - eu * 26.0))
                            pygame.draw.circle(surface, (255, 224, 138), (ex_m, ey_m), 2 if ei == 0 else 1)

                # When recovering (retreating=True), stay 100% SOLID/OPAQUE and show a compact single-tile badge
                if ally.retreating:
                    tfont = self._get_tiny_font()
                    pulse = 0.65 + 0.35 * math.sin(self._time * 4.5)
                    lbl = tfont.render("+ REC", True, (248, int(190 + 35 * pulse), 120))
                    bw = lbl.get_width() + 8
                    bh = lbl.get_height() + 3
                    bx_pill = asx + (ts - bw) // 2 + a_dx
                    by_pill = asy + ts - bh + 2 + a_dy
                    pill = pygame.Surface((bw, bh), pygame.SRCALPHA)
                    pygame.draw.rect(pill, (28, 12, 16, 220), (0, 0, bw, bh), border_radius=4)
                    pygame.draw.rect(pill, (195, 76, 62, 225), (0, 0, bw, bh), 1, border_radius=4)
                    surface.blit(pill, (bx_pill, by_pill))
                    surface.blit(lbl, (bx_pill + 4, by_pill + 1))
            elif kind == "player":
                hero_glint_a = 0
                hero_pose = c_pose
                if q_rally_age > 0.22:
                    hrt = q_rally_age - 0.22
                    if not hero_pose:
                        hero_pose = "victory_salute"
                    hero_glint_a = int(round(180 * math.sin(min(1.0, hrt / 1.55) * math.pi)))
                idle_f = (int(self._time * 2.1) % 6) + 1 if (walk_f == 0 and not hero_pose) else 0
                p_tok = self.assets.get_player_sprite(
                    p, direction=self.facing_dir, walk_frame=walk_f, idle_frame=idle_f, combat_pose=hero_pose
                )
                pshift_x = int(round(self._hero_prop_shift_px[0]))
                pshift_y = int(round(self._hero_prop_shift_px[1]))
                # Feathered grounded contact shadow directly beneath the hero's boots
                p_sh = self._get_contact_shadow(int(ts * 0.68), int(ts * 0.22), peak_alpha=162)
                surface.blit(
                    p_sh,
                    (
                        psx + (ts - p_sh.get_width()) // 2 + bx + lunge_x + pshift_x,
                        psy + ts - p_sh.get_height() - 2 + by + lunge_y + pshift_y,
                    ),
                )
                p_draw_x = psx + (ts - p_tok.get_width()) // 2 + bx + lunge_x + pshift_x
                p_draw_y = psy + ts - p_tok.get_height() + by + lunge_y + pshift_y
                p_pop = self._enhance_entity_pop(p_tok, lift=1.15, ao_alpha=56)
                surface.blit(p_pop, (p_draw_x - 2, p_draw_y - 2))
                if hero_glint_a > 12:
                    # Subtle rising Wyrd-gold victory embers around the hero's raised steel (zero crosses!)
                    for ei in range(4):
                        eu = (q_rally_age * 1.05 + ei * 0.25) % 1.0
                        ea = max(0, min(255, int(round(hero_glint_a * math.sin(eu * math.pi)))))
                        if ea > 10:
                            ex_m = psx + ts // 2 + int(round(math.sin(eu * 4.8 + ei * 1.9) * 13.0))
                            ey_m = p_draw_y + int(round(p_tok.get_height() * 0.42 - eu * 30.0))
                            pygame.draw.circle(surface, (255, 232, 152), (ex_m, ey_m), 2 if ei < 2 else 1)
                if hero_aura_fx is not None:
                    draw_hero_aura_fx(
                        surface,
                        psx + ts // 2 + bx + lunge_x + pshift_x,
                        psy + ts - 4 + by + lunge_y + pshift_y,
                        ts,
                        hero_aura_fx,
                    )
            elif kind == "monster":
                m = obj
                mx, my = self.tile_to_screen(viewport, ex, ey)
                mimic = getattr(m, "mimic_form", None)
                # Subtle crimson engagement ring beneath the active enemy (or pulsing dark-violet Doppelganger aura when shifted)
                if mimic is not None:
                    pulse = 0.55 + 0.45 * math.sin(self._time * 6.5)
                    aura = pygame.Surface((ts + 12, 22), pygame.SRCALPHA)
                    pygame.draw.ellipse(aura, (28, 8, 46, int(135 + 55 * pulse)), (2, 2, ts + 8, 18))
                    pygame.draw.ellipse(aura, (192, 118, 255, int(155 + 85 * pulse)), (4, 4, ts + 4, 14), 2)
                    surface.blit(aura, (mx - 6, my + ts - 20))
                elif getattr(m, "bounty_id", ""):
                    bpulse = 0.55 + 0.45 * math.sin(self._time * 5.8)
                    baura = pygame.Surface((ts + 14, 24), pygame.SRCALPHA)
                    pygame.draw.ellipse(baura, (48, 14, 16, int(130 + 50 * bpulse)), (2, 2, ts + 10, 20))
                    pygame.draw.ellipse(baura, (240, 194, 82, int(170 + 80 * bpulse)), (3, 3, ts + 8, 18), 2)
                    pygame.draw.ellipse(baura, (218, 52, 60, int(160 + 75 * bpulse)), (6, 6, ts + 2, 12), 2)
                    surface.blit(baura, (mx - 7, my + ts - 21))
                else:
                    pygame.draw.ellipse(surface, (190, 42, 52), (mx + 6, my + ts - 18, ts - 12, 12), 2)
                mon_flip = (p.x < ex) if p.x != ex else (self.facing_dir in ("e", "ne", "se"))
                m_pose = ""
                m_rx = m_ry = 0
                if combat_anim is not None:
                    if hasattr(combat_anim, "monster_pose_and_offset"):
                        m_pose, m_rx, m_ry = combat_anim.monster_pose_and_offset()
                    else:
                        m_rx, m_ry, _ = combat_anim.monster_impact_offset()

                if isinstance(mimic, dict) and mimic.get("kind") == "player":
                    # Mirror-image of the player in their exact current gear, facing back toward them!
                    opp_dir = self._float_delta_to_dir8(float(p.x - ex), float(p.y - ey)) or ("sw" if mon_flip else "se")
                    p_pose = self._map_monster_pose_to_humanoid(m_pose)
                    m_tok = self.assets.get_player_sprite(
                        p,
                        direction=opp_dir,
                        walk_frame=0,
                        combat_pose=p_pose,
                    )
                    m_tok = self._apply_doppelganger_shimmer(m_tok)
                    if getattr(m, "webbed_turns", 0) > 0:
                        m_tok = self._apply_webbed_overlay(m_tok)
                    surface.blit(
                        m_tok,
                        (mx + (ts - m_tok.get_width()) // 2 + m_rx, my + ts - m_tok.get_height() + m_ry),
                    )
                elif isinstance(mimic, dict) and mimic.get("kind") == "ally":
                    opp_dir = self._float_delta_to_dir8(float(p.x - ex), float(p.y - ey)) or ("sw" if mon_flip else "se")
                    a_pose = self._map_monster_pose_to_humanoid(m_pose)
                    m_tok = self.assets.get_ally_sprite(
                        str(mimic.get("id", "")),
                        flip_x=mon_flip,
                        direction=opp_dir,
                        walk_frame=0,
                        combat_pose=a_pose,
                    )
                    m_tok = self._apply_doppelganger_shimmer(m_tok)
                    if getattr(m, "webbed_turns", 0) > 0:
                        m_tok = self._apply_webbed_overlay(m_tok)
                    foot_pad = int(round(m_tok.get_height() * (16.0 / 224.0)))
                    surface.blit(
                        m_tok,
                        (mx + (ts - m_tok.get_width()) // 2 + m_rx, my + ts - m_tok.get_height() + foot_pad - 2 + m_ry),
                    )
                elif isinstance(mimic, dict) and mimic.get("kind") == "monster" and mimic.get("id"):
                    self._draw_monster_token(
                        surface,
                        mx,
                        my,
                        str(mimic["id"]),
                        flip_x=mon_flip,
                        phase_seed=0.4,
                        in_combat=True,
                        anim_dx=m_rx,
                        anim_dy=m_ry,
                        combat_pose=m_pose,
                        webbed_override=bool(getattr(m, "webbed_turns", 0) > 0),
                    )
                else:
                    # Audit fix for Young Black Dragon & all wide/colossal beasts: when approached horizontally
                    # (especially from the right), shift wide sprites cleanly away from the hero's tile so their
                    # protruding head/snout/wings never overlap the hero's body!
                    sep_dx = 0
                    if abs(ex - p.x) == 1 and abs(ey - p.y) <= 1:
                        probe_spr = self.assets.get_monster_sprite(m, flip_x=mon_flip)
                        pw_spr = probe_spr.get_width()
                        if pw_spr > int(ts * 1.10):
                            push_mag = min(int(ts * 0.44), (pw_spr - ts) // 2 + 5)
                            sep_dx = push_mag if ex > p.x else -push_mag
                    self._draw_monster_token(
                        surface,
                        mx + sep_dx,
                        my,
                        m,
                        flip_x=mon_flip,
                        phase_seed=0.4,
                        in_combat=True,
                        anim_dx=m_rx,
                        anim_dy=m_ry,
                        combat_pose=m_pose,
                    )
            elif kind == "hoard_chest":
                cx_t, cy_t = self.tile_to_screen(viewport, ex, ey)
                reveal = 1.0
                if (
                    dying_monster is not None
                    and dying_monster.get("tile") == (ex, ey)
                ):
                    d_age = float(dying_monster.get("age", 0.0))
                    d_dur = max(0.25, float(dying_monster.get("duration", 0.68)))
                    d_frac = max(0.0, min(1.0, d_age / d_dur))
                    reveal = max(0.0, min(1.0, (d_frac - 0.25) / 0.55))
                if reveal > 0.02:
                    # Subtle golden treasure-glint halo so the newly uncovered chest catches the eye
                    pulse = 0.72 + 0.28 * math.sin(self._time * 5.2 + ex)
                    glow_s = ts + 20
                    glow = pygame.Surface((glow_s, glow_s), pygame.SRCALPHA)
                    gc = glow_s // 2
                    for ring_i in range(5, 0, -1):
                        rf = ring_i / 5.0
                        a = int(round((14.0 * ((1.0 - rf) ** 1.45) + 4.0) * pulse * reveal))
                        if a > 0:
                            pygame.draw.circle(glow, (246, 196, 78, a), (gc, gc), max(4, int(round((gc - 2) * rf))))
                    surface.blit(glow, (cx_t - 10, cy_t - 8))
                    # Feathered grounded contact shadow beneath the ironbound chest
                    sh_w = max(26, int(ts * 0.72))
                    sh_h = max(9, int(ts * 0.24))
                    sh = self._get_contact_shadow(sh_w, sh_h, peak_alpha=int(round(152 * reveal)))
                    surface.blit(sh, (cx_t + (ts - sh.get_width()) // 2, cy_t + ts - sh.get_height() - 2))
                    chest_spr = self._enhance_entity_pop(self.assets.get_prop("treasure_chest"), lift=1.13, ao_alpha=50)
                    if reveal < 0.99:
                        chest_spr = chest_spr.copy()
                        chest_spr.fill((255, 255, 255, int(round(255 * reveal))), special_flags=pygame.BLEND_RGBA_MULT)
                    surface.blit(chest_spr, (cx_t - 2, cy_t - 2))
            elif kind == "abandoned_satchel":
                from sauengard.core.inventory import item_grid_size, item_rarity_tier

                def _floor_drop_dims(it_obj: Any) -> tuple[int, int, int, int]:
                    if it_obj is None:
                        return (
                            max(20, int(round(ts * 0.46))),
                            max(32, int(round(ts * 0.66))),
                            max(16, int(round(ts * 0.40))),
                            max(5, int(round(ts * 0.14))),
                        )
                    gw, gh = item_grid_size(it_obj)
                    iid = str(getattr(it_obj, "id", ""))
                    if gw * gh <= 1:
                        # Small 1x1 items: potions, scrolls, rings (~21px on 56px tile)
                        return (
                            max(18, int(round(ts * 0.38))),
                            max(28, int(round(ts * 0.62))),
                            max(14, int(round(ts * 0.36))),
                            max(5, int(round(ts * 0.13))),
                        )
                    if gh >= 3 or gw * gh >= 6 or iid in ("TowerShield", "QuantumTowerShield"):
                        # Large gear: armor, tall/2H weapons, tower shields (~31px on 56px tile)
                        return (
                            max(24, int(round(ts * 0.56))),
                            max(36, int(round(ts * 0.74))),
                            max(20, int(round(ts * 0.48))),
                            max(6, int(round(ts * 0.16))),
                        )
                    # Medium gear: 1H weapons, shields, boots, cloaks, camp kits (~26px on 56px tile)
                    return (
                        max(21, int(round(ts * 0.47))),
                        max(32, int(round(ts * 0.68))),
                        max(17, int(round(ts * 0.42))),
                        max(5, int(round(ts * 0.14))),
                    )

                items_here = obj if isinstance(obj, list) else []
                top_it = items_here[-1] if items_here else None
                tier = item_rarity_tier(top_it) if top_it is not None else "mundane"
                halo_rgb = {
                    "mythic": (238, 194, 86),
                    "relic": (238, 194, 86),
                    "quantum": (176, 118, 242),
                    "enhanced": (112, 178, 244),
                    "magic": (112, 178, 244),
                }.get(tier, (218, 176, 102))
                cx_t, cy_t = self.tile_to_screen(viewport, ex, ey)
                drop_sz, glow_s, sh_w, sh_h = _floor_drop_dims(top_it)
                pulse = 0.72 + 0.28 * math.sin(self._time * 3.8 + ex * 1.7 + ey)
                glow_cache: dict[tuple[int, tuple[int, int, int]], pygame.Surface] = getattr(self, "_floor_drop_glow_cache", None)  # type: ignore[assignment]
                if glow_cache is None:
                    glow_cache = {}
                    self._floor_drop_glow_cache = glow_cache  # type: ignore[attr-defined]
                gkey = (glow_s, halo_rgb)
                base_glow = glow_cache.get(gkey)
                if base_glow is None:
                    if len(glow_cache) > 64:
                        glow_cache.clear()
                    base_glow = pygame.Surface((glow_s, glow_s), pygame.SRCALPHA)
                    gc = glow_s // 2
                    for ring_i in range(4, 0, -1):
                        rf = ring_i / 4.0
                        a = int(round(12.0 * ((1.0 - rf) ** 1.4) + 3.0))
                        if a > 0:
                            pygame.draw.circle(base_glow, (*halo_rgb, a), (gc, gc), max(3, int(round((gc - 2) * rf))))
                    glow_cache[gkey] = base_glow
                base_y = cy_t + ts - 7
                base_glow.set_alpha(max(24, min(255, int(round(255.0 * pulse)))))
                surface.blit(base_glow, (cx_t + (ts - glow_s) // 2, base_y - drop_sz // 2 - glow_s // 2 + 2))
                sh = self._get_contact_shadow(sh_w, sh_h, peak_alpha=136)
                surface.blit(sh, (cx_t + (ts - sh.get_width()) // 2, base_y - sh.get_height() // 2 + 1))

                def _floor_drop_angle(it_obj: Any, is_secondary: bool = False) -> float:
                    if it_obj is None:
                        return 0.0
                    itype = str(getattr(it_obj, "item_type", ""))
                    if itype == "Weapons":
                        base_deg = -26.0
                    elif itype == "Shields":
                        base_deg = -18.0
                    elif itype in ("Armor", "Cloaks", "Boots"):
                        base_deg = -14.0
                    else:
                        base_deg = -10.0
                    return -base_deg * 0.85 if is_secondary else base_deg

                drop_cache: dict[tuple[str, int, int, bool], pygame.Surface] = getattr(self, "_floor_drop_sprite_cache", None)  # type: ignore[assignment]
                if drop_cache is None:
                    drop_cache = {}
                    self._floor_drop_sprite_cache = drop_cache  # type: ignore[attr-defined]

                def _get_tilted_drop_sprite(it_obj: Any, sz: int, ang: float, enhance: bool) -> pygame.Surface | None:
                    if it_obj is None:
                        return None
                    ckey = (str(getattr(it_obj, "id", "")) + "|" + str(getattr(it_obj, "name", "")), sz, int(round(ang * 10)), enhance)
                    cached = drop_cache.get(ckey)
                    if cached is not None:
                        return cached
                    raw_ic = self.assets.get_item_icon(it_obj, sz, sz)
                    if raw_ic is None:
                        return None
                    spr_out = self._enhance_entity_pop(raw_ic, lift=1.12, ao_alpha=46) if enhance else raw_ic
                    if abs(ang) > 0.5:
                        spr_out = pygame.transform.rotozoom(spr_out, ang, 1.0)
                    if len(drop_cache) > 256:
                        drop_cache.clear()
                    drop_cache[ckey] = spr_out
                    return spr_out

                if len(items_here) >= 2:
                    sec_sz = max(16, int(round(_floor_drop_dims(items_here[-2])[0] * 0.86)))
                    sec_ang = _floor_drop_angle(items_here[-2], is_secondary=True)
                    sec_ic = _get_tilted_drop_sprite(items_here[-2], sec_sz, sec_ang, enhance=False)
                    if sec_ic is not None:
                        surface.blit(
                            sec_ic,
                            (cx_t + (ts - sec_ic.get_width()) // 2 - 6, base_y - sec_ic.get_height() - 1),
                        )
                top_ang = _floor_drop_angle(top_it, is_secondary=False)
                ic_pop = _get_tilted_drop_sprite(top_it, drop_sz, top_ang, enhance=True)
                if ic_pop is not None:
                    surface.blit(
                        ic_pop,
                        (cx_t + (ts - ic_pop.get_width()) // 2 + (3 if len(items_here) >= 2 else 0), base_y - ic_pop.get_height() + 1),
                    )
                else:
                    sat_spr = self.assets.get_prop("abandoned_satchel")
                    sat_draw = pygame.transform.smoothscale(sat_spr, (drop_sz, drop_sz))
                    surface.blit(sat_draw, (cx_t + (ts - drop_sz) // 2, base_y - drop_sz))
                if len(items_here) >= 2:
                    f_cnt = self._get_tiny_font()
                    cnt_s = f_cnt.render(f"×{len(items_here)}", True, (248, 224, 148))
                    br = pygame.Rect(cx_t + ts - cnt_s.get_width() - 8, cy_t + ts - cnt_s.get_height() - 6, cnt_s.get_width() + 6, cnt_s.get_height() + 2)
                    pygame.draw.rect(surface, (16, 13, 20), br, border_radius=3)
                    pygame.draw.rect(surface, halo_rgb, br, 1, border_radius=3)
                    surface.blit(cnt_s, (br.x + 3, br.y + 1))
            elif kind == "opening_chest":
                self._draw_opening_chest(surface, viewport, obj)
            elif kind == "dying_monster":
                dm = obj
                mx, my = self.tile_to_screen(viewport, ex, ey)
                mon_flip = bool(dying_monster.get("flip_x", p.x < ex)) if dying_monster else (p.x < ex)
                age = float(dying_monster.get("age", 0.0)) if dying_monster else 0.0
                dur = max(0.25, float(dying_monster.get("duration", 0.68))) if dying_monster else 0.68
                frac = max(0.0, min(1.0, age / dur))
                m_rx = m_ry = 0
                if combat_anim is not None:
                    m_rx, m_ry, _ = combat_anim.monster_impact_offset()
                from sauengard.gfx.monster_motion import (
                    death_profile_for_monster,
                    is_biped_monster,
                    render_monster_death_collapse,
                )

                base_tok = self.assets.get_monster_sprite(dm, flip_x=mon_flip)
                death_frames = self.assets.get_monster_death_frames(dm, flip_x=mon_flip)
                # Preserve the exact live horizontal spacing for wide/colossal sprites so dragons
                # never snap inward or overlap the hero when collapsing on an adjacent tile.
                sep_dx = 0
                if abs(ex - p.x) == 1 and abs(ey - p.y) <= 1:
                    pw_spr = base_tok.get_width()
                    if pw_spr > int(ts * 1.10):
                        push_mag = min(int(ts * 0.44), (pw_spr - ts) // 2 + 5)
                        sep_dx = push_mag if ex > p.x else -push_mag
                d_prof = (
                    (dying_monster.get("profile_override") if dying_monster else None)
                    or death_profile_for_monster(dm)
                )
                dm_key = f"{getattr(dm, 'id', '')} {getattr(dm, 'name', '')}".lower()
                d_seed = int(dying_monster.get("death_seed", 0)) if dying_monster else 0
                render_monster_death_collapse(
                    surface,
                    base_tok,
                    profile=d_prof,
                    frac=frac,
                    tile_x=mx + sep_dx,
                    tile_y=my,
                    ts=ts,
                    flip_x=mon_flip,
                    anim_dx=m_rx,
                    anim_dy=m_ry,
                    is_crimson_ghost=("crimson" in dm_key and "ghost" in dm_key),
                    is_biped=is_biped_monster(dm),
                    death_seed=d_seed,
                    death_frames=death_frames,
                    monster_key=dm_key,
                )
            elif kind == "queen_demise" and queen_demise_fx is not None:
                qm = obj
                mx, my = self.tile_to_screen(viewport, ex, ey)
                q_flip = bool(queen_demise_fx.get("flip_x", p.x < ex))
                q_age = float(queen_demise_fx.get("age", 0.0))
                from sauengard.gfx.monster_motion import render_queen_demise_sequence

                base_tok = self.assets.get_monster_sprite(qm, flip_x=q_flip)
                render_queen_demise_sequence(
                    surface,
                    base_tok,
                    age=q_age,
                    tile_x=mx,
                    tile_y=my,
                    ts=ts,
                    flip_x=q_flip,
                )
            elif kind == "peewee_patrol":
                vis_pw = obj
                pwsx, pwsy = self.tile_to_screen(viewport, ex, ey)
                d8 = str(vis_pw.get("dir8", "s")) if isinstance(vis_pw, dict) else "s"
                ph = float(vis_pw.get("phase", 0.0)) if isinstance(vis_pw, dict) else 0.0
                mv = bool(vis_pw.get("moving", False)) if isinstance(vis_pw, dict) else False
                self._draw_peewee_w1(
                    surface,
                    pwsx + ts // 2,
                    pwsy + int(ts * 0.66),
                    d8,
                    ph,
                    is_moving=mv,
                    is_scurry=False,
                    alpha=255,
                )
            elif kind == "peewee_cutscene" and peewee_cutscene is not None:
                self._draw_peewee_cutscene(surface, viewport, peewee_cutscene)

        # 5a-ii. Unified Continuous 2D Dynamic Lightmap (Hero Torch + Wall Sconces + Soft Persistent Fog-of-War)
        self.lighting.render_lightmap(
            surface,
            viewport,
            floor,
            ox=hero_ox,
            oy=hero_oy,
            cam_x=self.cam_x,
            cam_y=self.cam_y,
            dock_offset_px=self._camera_dock_offset_px,
            torch_radius_tiles=base_torch,
            torch_rgb=torch_col,
            time_sec=self._time,
            explored_tiles=explored,
            local_lights=local_lights,
            sconce_lights=sconce_lights,
            tall_monster_rects=self._frame_tall_monster_rects,
        )

        # 5a-ii-a. Harmless Overhead Putrid Pit Cave Bats (gliding through upper torchlight dome)
        self._draw_dungeon_bats(surface, viewport, engine, base_torch)

        # 5a-ii-b. Emissive flame tongues strictly for LOS-visible wall sconces (bright fire core above lightmap;
        #          sconces in explored memory stay dimmed by the lightmap, unexplored sconces remain hidden)
        if emissive_flames:
            self._draw_emissive_sconce_flames(surface, emissive_flames)

        # 5a-ii-c. Post-lightmap Boss Lair atmospheric VFX (brazier flames, fleeing wisps, silence ripples, Crimson arcs)
        if floor.handcrafted and not floor.is_pit and floor.level in (20, 24, 25, 26):
            self._draw_boss_lair_post_fx(surface, viewport, floor, visible)

        # 5a-iii. 2A Wyrd-Sight Fringe (Curios, Story NPCs, Monsters & Bosses peering from the pitch-black outer rim)
        for fsx, fsy, flkey, fident, fseed in fringe_curios:
            self._draw_wyrd_fringe_curio(
                surface,
                fsx,
                fsy,
                flkey,
                identified=fident,
                phase_seed=fseed,
            )
        for fsx, fsy, fmid, fident, fseed in fringe_threats:
            self._draw_wyrd_fringe_threat(
                surface,
                fsx,
                fsy,
                fmid,
                identified=fident,
                phase_seed=fseed,
            )

        # 5b. Active Player Weapon Slash Arcs, Shield Block Sparks, and All 29 Quantum Spell VFX
        if combat_anim is not None:
            combat_anim.draw_world_vfx(
                surface,
                lambda tx, ty: self.tile_to_screen(viewport, tx, ty),
                ts,
                monster_sprite_box=getattr(self, "_last_combat_monster_box", None),
                assets=self.assets,
                viewport=viewport,
            )

        # 6. Floating Combat VFX (anchored to each event's snapshotted world tile — works even on killing blows!)
        if floating_fx:
            font = self._get_font()
            for fx in floating_fx:
                if fx["age"] < 0.0:
                    continue  # Staggered counterattack FX waits briefly before popping
                if "tile" in fx and fx["tile"] is not None:
                    tx, ty = fx["tile"]
                    base_x, base_y = self.tile_to_screen(viewport, tx, ty)
                    fx_x = base_x + ts // 2
                    fx_y = base_y - int(fx["age"] * 36)
                elif fx["target"] == "player":
                    fx_x = psx + ts // 2
                    fx_y = psy - int(fx["age"] * 36)
                elif monster_screen_pos is not None:
                    fx_x = monster_screen_pos[0] + ts // 2
                    fx_y = monster_screen_pos[1] - int(fx["age"] * 36)
                else:
                    continue
                txt = font.render(fx["label"], True, fx["color"])
                shadow = font.render(fx["label"], True, (0, 0, 0))
                surface.blit(shadow, (fx_x - txt.get_width() // 2 + 1, fx_y + 1))
                surface.blit(txt, (fx_x - txt.get_width() // 2, fx_y))

        # 6b. Subtle Dungeon Biome Micro-Atmosphere (dust motes, damp drips, forge ash, pit vapor, Wyrd specks)
        self._draw_biome_atmosphere(surface, viewport, active_biome_id, floor, visible)

        # 7. Claustrophobic Dark Edge Vignette (+ pulsing low-HP crimson heartbeat vignette at <= 30% HP)
        vignette = self._get_vignette(viewport.width, viewport.height)
        surface.blit(vignette, viewport.topleft)
        if 0 < p.hit_points <= max(1, int(p.maximum_hit_points * 0.30)):
            self._draw_low_hp_vignette(
                surface,
                viewport,
                p.hit_points / float(max(1, p.maximum_hit_points)),
            )

        # 7b. Grand Act I Climax Atmosphere (dimming torch dread -> seismic flash -> golden relief -> velvet fade)
        if queen_demise_fx is not None:
            from sauengard.gfx.monster_motion import QUEEN_DEMISE_TOTAL_DURATION, render_queen_demise_atmosphere

            render_queen_demise_atmosphere(
                surface,
                viewport,
                age=float(queen_demise_fx.get("age", 0.0)),
                total_duration=float(queen_demise_fx.get("duration", QUEEN_DEMISE_TOTAL_DURATION)),
            )

        # 8. Optional Tab Automap Overlay + Telengard-Style Crimson Pursuit Ring!
        # Suppress the automap completely in handcrafted climax boss lairs (D20/D24/D25/D26) and climax FX scenes
        # so the 2.5D arenas stay unobstructed.
        is_climax_lair = (not floor.is_pit) and (floor.level in (20, 24, 25, 26))
        hud_top_y = viewport.top + 14
        if show_automap and not is_climax_lair and queen_demise_fx is None and crimson_vanish_fx is None:
            hud_top_y = self._draw_automap(surface, viewport, engine) + 10
        if engine.pursuer is not None:
            self._draw_pursuit_indicator(surface, viewport, engine, hud_top_y)

        # 8b. FATE-style hover tooltip when mousing over dropped floor loot or a revealed iron elevator grate
        if engine.mode == GameMode.EXPLORING and hover_tile is not None:
            sat_map = engine.floor_satchels_on_floor()
            if hover_tile in sat_map and hover_tile in (visible | explored):
                sat_sx, sat_sy = self.tile_to_screen(viewport, hover_tile[0], hover_tile[1])
                self._draw_floor_satchel_tooltip(
                    surface,
                    viewport,
                    (sat_sx + ts // 2, sat_sy + ts // 2),
                    sat_map[hover_tile],
                )
            elif (
                not floor.is_pit
                and hover_tile == floor.landmarks.get("elevator_landing")
                and f"level {floor.level} elevator grate revealed" in discovered
                and hover_tile in (visible | explored)
            ):
                gr_sx, gr_sy = self.tile_to_screen(viewport, hover_tile[0], hover_tile[1])
                self._draw_iron_grate_tooltip(
                    surface,
                    viewport,
                    (gr_sx + ts // 2, gr_sy + ts // 2),
                )

        self.cam_x, self.cam_y = saved_cam_x, saved_cam_y
        surface.set_clip(old_clip)

    def _draw_opening_chest(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        fx: dict[str, Any],
    ) -> None:
        """Animate a dungeon chest (or delegate an Iron Safe) unlocking and opening with 4-color loot glow.

        Glow tiers (strictly contained inside the open cavity, never cartoonish floating orbs):
        - `purple`: Quantum/Wyrd gear or fused Ring inside
        - `green`:  Enhanced (+1/+2/+3) gear inside
        - `gold`:   Gold coins inside
        - `dark`:   No gold or enhanced/quantum gear (empty or mundane supplies)
        """
        if fx.get("kind") == "iron_safe":
            self._draw_opening_safe(surface, viewport, fx)
            return

        tile = fx.get("tile")
        if tile is None:
            return
        tx, ty = int(tile[0]), int(tile[1])
        cx_t, cy_t = self.tile_to_screen(viewport, tx, ty)
        ts = self.ts
        is_quantum = bool(fx.get("quantum"))
        has_gold = bool(fx.get("has_gold", True))
        glow_tier = str(fx.get("glow_tier") or (("purple" if is_quantum else "gold") if has_gold else "dark"))
        age = max(0.0, float(fx.get("age", 0.0)))
        dur = max(0.40, float(fx.get("duration", 0.94)))
        u = min(1.0, age / dur)

        prop_key = "quantum_treasure_chest" if is_quantum else "treasure_chest"
        chest_spr = self.assets.get_prop(prop_key)
        cw, ch = chest_spr.get_size()
        split_y = int(round(ch * (0.60 if is_quantum else 0.585)))

        # Phase 1 (0.00..0.18): crisp padlock/gem-clasp unlock rattle
        shake_x = 0
        if u < 0.18:
            p1 = u / 0.18
            shake_x = int(round(math.sin(p1 * math.pi * 5.0) * 2.2 * (1.0 - p1 * 0.4)))

        # Phase 2 (0.18..0.76): smooth cubic ease-out hinged lid opening
        if u <= 0.18:
            open_u = 0.0
        elif u < 0.76:
            raw_o = (u - 0.18) / 0.58
            open_u = 1.0 - ((1.0 - raw_o) ** 2.35)
        else:
            open_u = 1.0

        # Grounded drop shadow beneath the chest base
        sh_w = max(24, int(ts * 0.72))
        sh_h = max(8, int(ts * 0.22))
        sh = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
        pygame.draw.ellipse(sh, (5, 3, 9, 145), (0, 0, sh_w, sh_h))
        surface.blit(sh, (cx_t + (ts - sh_w) // 2 + shake_x, cy_t + ts - sh_h - 3))

        # Split painted chest cleanly along its horizontal lid seam
        lid_src = chest_spr.subsurface((0, 0, cw, split_y))
        base_src = chest_spr.subsurface((0, split_y, cw, ch - split_y))

        # Hinged lid tilts up & back behind the open interior cavity
        lid_bb = lid_src.get_bounding_rect(min_alpha=20)
        pulse = 0.90 + 0.10 * math.sin(self._time * 4.5 + tx)
        if open_u <= 0.01:
            surface.blit(lid_src, (cx_t + shake_x, cy_t))
        else:
            lid_scale_y = max(0.38, 1.0 - open_u * 0.56)
            lid_scale_x = 1.0 - open_u * 0.06
            new_lw = max(8, int(round(cw * lid_scale_x)))
            new_lh = max(6, int(round(split_y * lid_scale_y)))
            tilted_lid = pygame.transform.smoothscale(lid_src, (new_lw, new_lh))
            shade = int(round(255 - open_u * 58))
            tilted_lid.fill((shade, shade, shade, 255), special_flags=pygame.BLEND_RGBA_MULT)
            hinge_lift = int(round(open_u * ts * 0.19))
            lid_x = cx_t + (cw - new_lw) // 2 + shake_x
            lid_y = cy_t + split_y - new_lh - hinge_lift
            surface.blit(tilted_lid, (lid_x, lid_y))

            # Draw the recessed open chest interior cavity strictly inside the chest walls
            cav_w = max(16, int(round((lid_bb.width if lid_bb.width > 8 else int(ts * 0.78)) * 0.84)))
            cav_h = max(6, int(round((ts * 0.22) * open_u)))
            cav_x = cx_t + (cw - cav_w) // 2 + shake_x
            cav_y = cy_t + split_y - cav_h + 2
            cav_box_h = cav_h + 4
            cav_surf = pygame.Surface((cav_w, cav_box_h), pygame.SRCALPHA)

            if glow_tier == "dark":
                cav_bg = (11, 7, 15) if is_quantum else (9, 6, 5)
                cav_deep = (5, 3, 8) if is_quantum else (4, 3, 2)
                cav_rim = (76, 50, 108) if is_quantum else (60, 44, 28)
                pygame.draw.rect(cav_surf, cav_bg, (0, 0, cav_w, cav_box_h), border_radius=3)
                if cav_w > 6 and cav_box_h > 4:
                    pygame.draw.rect(cav_surf, cav_deep, (2, 2, cav_w - 4, cav_box_h - 3), border_radius=2)
                pygame.draw.rect(cav_surf, cav_rim, (0, 0, cav_w, cav_box_h), 1, border_radius=3)
            elif glow_tier == "purple":
                cav_bg = (18, 9, 30)
                cav_rim = (138, 78, 206)
                pygame.draw.rect(cav_surf, cav_bg, (0, 0, cav_w, cav_box_h), border_radius=3)
                inner_g = pygame.Surface((cav_w, cav_box_h), pygame.SRCALPHA)
                pygame.draw.ellipse(
                    inner_g,
                    (164, 82, 246, int(round(108 * open_u * pulse))),
                    (2, max(1, cav_box_h // 6), max(6, cav_w - 4), max(4, cav_box_h)),
                )
                cav_surf.blit(inner_g, (0, 0))
                if has_gold:
                    for ci in range(7):
                        gx = 4 + int((ci / 6.0) * max(4, cav_w - 9))
                        gy = cav_box_h - 3 - (ci % 2) * 2
                        col = (218, 176, 86) if ci % 2 == 0 else (182, 136, 52)
                        pygame.draw.ellipse(cav_surf, col, (gx - 3, gy - 2, 6, 3))
                pygame.draw.ellipse(
                    cav_surf,
                    (208, 152, 255, int(round(78 * open_u * pulse))),
                    (cav_w // 5, max(2, cav_box_h // 3), max(6, (cav_w * 3) // 5), max(3, cav_box_h // 2)),
                )
                pygame.draw.rect(cav_surf, cav_rim, (0, 0, cav_w, cav_box_h), 1, border_radius=3)
            elif glow_tier == "green":
                cav_bg = (10, 24, 15)
                cav_rim = (68, 176, 108)
                pygame.draw.rect(cav_surf, cav_bg, (0, 0, cav_w, cav_box_h), border_radius=3)
                inner_g = pygame.Surface((cav_w, cav_box_h), pygame.SRCALPHA)
                pygame.draw.ellipse(
                    inner_g,
                    (66, 224, 126, int(round(102 * open_u * pulse))),
                    (2, max(1, cav_box_h // 6), max(6, cav_w - 4), max(4, cav_box_h)),
                )
                cav_surf.blit(inner_g, (0, 0))
                if has_gold:
                    for ci in range(7):
                        gx = 4 + int((ci / 6.0) * max(4, cav_w - 9))
                        gy = cav_box_h - 3 - (ci % 2) * 2
                        col = (214, 184, 86) if ci % 2 == 0 else (178, 146, 56)
                        pygame.draw.ellipse(cav_surf, col, (gx - 3, gy - 2, 6, 3))
                pygame.draw.ellipse(
                    cav_surf,
                    (152, 250, 186, int(round(76 * open_u * pulse))),
                    (cav_w // 5, max(2, cav_box_h // 3), max(6, (cav_w * 3) // 5), max(3, cav_box_h // 2)),
                )
                pygame.draw.rect(cav_surf, cav_rim, (0, 0, cav_w, cav_box_h), 1, border_radius=3)
            else:
                # Warm oak interior with gold coins tucked neatly inside and a gentle amber glow
                cav_bg = (24, 15, 8)
                cav_rim = (104, 76, 38)
                pygame.draw.rect(cav_surf, cav_bg, (0, 0, cav_w, cav_box_h), border_radius=3)
                inner_g = pygame.Surface((cav_w, cav_box_h), pygame.SRCALPHA)
                pygame.draw.ellipse(
                    inner_g,
                    (235, 168, 58, int(round(78 * open_u * pulse))),
                    (2, max(1, cav_box_h // 6), max(6, cav_w - 4), max(4, cav_box_h)),
                )
                cav_surf.blit(inner_g, (0, 0))
                for ci in range(6):
                    gx = 5 + int((ci / 5.0) * max(4, cav_w - 11))
                    gy = cav_box_h - 5 - (ci % 2)
                    pygame.draw.ellipse(cav_surf, (176, 124, 34), (gx - 3, gy - 2, 6, 3))
                for ci in range(7):
                    gx = 4 + int((ci / 6.0) * max(4, cav_w - 9))
                    gy = cav_box_h - 3 - (ci % 2)
                    col = (232, 184, 66) if ci % 2 == 0 else (206, 154, 46)
                    pygame.draw.ellipse(cav_surf, col, (gx - 3, gy - 2, 6, 3))
                for si in (1, 3, 5):
                    sx = 4 + int((si / 6.0) * max(4, cav_w - 9))
                    sy = cav_box_h - 4
                    pygame.draw.line(cav_surf, (252, 228, 138), (sx - 1, sy), (sx + 1, sy), 1)
                pygame.draw.rect(cav_surf, cav_rim, (0, 0, cav_w, cav_box_h), 1, border_radius=3)

            surface.blit(cav_surf, (cav_x, cav_y))

            # Tight, understated interior glow softly warming just the open cavity mouth
            if glow_tier != "dark":
                gcx = cav_x + cav_w // 2
                gcy = cav_y + max(2, cav_h // 2)
                glow_map = {
                    "purple": (166, 86, 244),
                    "green": (72, 224, 132),
                    "gold": (242, 182, 72),
                }
                glow_col = glow_map.get(glow_tier, (242, 182, 72))
                for rx_f, ry_f, base_a in ((0.60, 0.88, 18), (0.45, 0.66, 24), (0.28, 0.45, 28)):
                    rx_i = max(4, int(round(cav_w * rx_f)))
                    ry_i = max(3, int(round(max(6, cav_h) * ry_f)))
                    a_i = int(round(base_a * open_u * pulse))
                    if a_i > 1:
                        ring_s = pygame.Surface((rx_i * 2, ry_i * 2), pygame.SRCALPHA)
                        pygame.draw.ellipse(ring_s, (*glow_col, a_i), (0, 0, rx_i * 2, ry_i * 2))
                        surface.blit(ring_s, (gcx - rx_i, gcy - ry_i))

        # Draw sturdy lower chest base cleanly in front of the cavity rim
        surface.blit(base_src, (cx_t + shake_x, cy_t + split_y))

        # Phase 1 subtle metallic clasp unlock glint
        if u < 0.22:
            glint_a = int(round(175 * math.sin((u / 0.22) * math.pi)))
            if glint_a > 8:
                gx = cx_t + cw // 2 + shake_x
                gy = cy_t + split_y + 4
                glint_map = {
                    "purple": (204, 162, 255),
                    "green": (146, 246, 180),
                    "gold": (246, 222, 148),
                    "dark": (190, 196, 206),
                }
                glint_col = glint_map.get(glow_tier, (246, 222, 148))
                gl = pygame.Surface((18, 18), pygame.SRCALPHA)
                pygame.draw.line(gl, (*glint_col, glint_a), (3, 9), (15, 9), 1)
                pygame.draw.line(gl, (*glint_col, glint_a), (9, 3), (9, 15), 1)
                pygame.draw.circle(gl, (255, 250, 236, glint_a), (9, 9), 2)
                surface.blit(gl, (gx - 9, gy - 9))

    def _draw_opening_safe(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        fx: dict[str, Any],
    ) -> None:
        """Animate the heavy riveted Iron Safe cracking or being forced open on its front-left hinges.

        Synced to `safe_open.ogg` (~1.05s) or `safe_force.ogg` (~1.00s):
        - Phase 1 (0.00..0.28): brass tumbler dial click & gleam (crack) OR iron bolt jolt + sparks (force)
        - Phase 2 (0.28..0.82): riveted iron door pivots smoothly outward ~112° on its right hinges,
          exposing the recessed iron vault interior bathed in dark / gold / emerald green / violet purple
        - Phase 3 (0.82..1.00+): vault door stays cleanly ajar while the spoils card displays
        """
        tile = fx.get("tile")
        if tile is None:
            return
        tx, ty = int(tile[0]), int(tile[1])
        cx_t, cy_t = self.tile_to_screen(viewport, tx, ty)
        ts = self.ts
        forced = bool(fx.get("forced", False))
        has_gold = bool(fx.get("has_gold", True))
        glow_tier = str(fx.get("glow_tier") or ("gold" if has_gold else "dark"))
        age = max(0.0, float(fx.get("age", 0.0)))
        dur = max(0.45, float(fx.get("duration", 1.02)))
        u = min(1.0, age / dur)

        safe_spr = self.assets.get_prop("iron_safe")
        sw, sh = safe_spr.get_size()

        # Phase 1 mechanical rattle (delicate dial clicks on crack vs violent iron jolt on force)
        shake_x = 0
        shake_y = 0
        if u < 0.28:
            p1 = u / 0.28
            if forced:
                shake_x = int(round(math.sin(p1 * math.pi * 7.0) * 3.2 * (1.0 - p1 * 0.35)))
                shake_y = int(round(math.cos(p1 * math.pi * 5.0) * 1.4 * (1.0 - p1 * 0.5)))
            else:
                shake_x = int(round(math.sin(p1 * math.pi * 6.0) * 1.4 * (1.0 - p1 * 0.4)))

        # Phase 2 smooth hinged door swing (with slight metallic rebound on force)
        if u <= 0.28:
            open_u = 0.0
        elif u < 0.82:
            raw_o = (u - 0.28) / 0.54
            open_u = 1.0 - ((1.0 - raw_o) ** (2.6 if forced else 2.2))
            if forced and raw_o > 0.78:
                open_u = min(1.04, open_u + 0.04 * math.sin((raw_o - 0.78) / 0.22 * math.pi))
        else:
            open_u = 1.0

        ox = cx_t + shake_x
        oy = cy_t + shake_y

        # Grounded drop shadow beneath the bolted iron strongbox
        sh_w = max(26, int(ts * 0.78))
        sh_h = max(9, int(ts * 0.24))
        sh_s = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
        pygame.draw.ellipse(sh_s, (5, 3, 9, 155), (0, 0, sh_w, sh_h))
        surface.blit(sh_s, (ox + (ts - sh_w) // 2, oy + ts - sh_h - 2))

        # Base iron safe housing
        surface.blit(safe_spr, (ox, oy))

        # Isometric front-left vault doorway vertices matching assets/props/iron_safe.png
        p_tl = (ox + sw * 0.195, oy + sh * 0.355)
        p_tr = (ox + sw * 0.492, oy + sh * 0.502)
        p_br = (ox + sw * 0.492, oy + sh * 0.842)
        p_bl = (ox + sw * 0.195, oy + sh * 0.692)
        door_poly = [(int(round(x)), int(round(y))) for x, y in (p_tl, p_tr, p_br, p_bl)]

        pulse = 0.90 + 0.10 * math.sin(self._time * 4.5 + tx)

        if open_u > 0.01:
            # 1. Recessed steel vault interior cavity inside the front-left opening
            cav_palettes = {
                "dark":   ((10, 9, 12),   (5, 4, 7),    (62, 58, 66),   None),
                "gold":   ((22, 16, 10),  (12, 8, 5),   (126, 94, 46),  (242, 184, 68)),
                "green":  ((10, 24, 15),  (6, 14, 9),   (72, 188, 114), (68, 228, 128)),
                "purple": ((20, 10, 32),  (11, 5, 19),  (148, 84, 218), (168, 84, 248)),
            }
            cav_bg, cav_deep, cav_rim, glow_col = cav_palettes.get(glow_tier, cav_palettes["dark"])

            pygame.draw.polygon(surface, cav_bg, door_poly)
            # Inner vault ceiling & back wall depth inset for crisp 3D box interior
            inner_poly = [
                (int(round(p_tl[0] + sw * 0.045)), int(round(p_tl[1] + sh * 0.052))),
                (int(round(p_tr[0] - sw * 0.020)), int(round(p_tr[1] + sh * 0.025))),
                (int(round(p_br[0] - sw * 0.020)), int(round(p_br[1] - sh * 0.050))),
                (int(round(p_bl[0] + sw * 0.045)), int(round(p_bl[1] - sh * 0.028))),
            ]
            pygame.draw.polygon(surface, cav_deep, inner_poly)

            # Interior glow wash clipped cleanly to the vault opening
            if glow_col is not None:
                cav_layer = pygame.Surface((sw, sh), pygame.SRCALPHA)
                local_poly = [(px - ox, py - oy) for px, py in door_poly]
                cx_c = int(round(sum(px for px, _ in local_poly) / 4.0))
                cy_c = int(round(sum(py for _, py in local_poly) / 4.0))
                rx_g = max(8, int(round(sw * 0.16)))
                ry_g = max(8, int(round(sh * 0.18)))
                # Masked radial wash inside vault cavity
                mask_s = pygame.Surface((sw, sh), pygame.SRCALPHA)
                pygame.draw.polygon(mask_s, (255, 255, 255, 255), local_poly)
                for mul, a_base in ((1.05, 86), (0.72, 118), (0.42, 138)):
                    a_v = int(round(a_base * min(1.0, open_u) * pulse))
                    if a_v > 2:
                        rxi = max(3, int(round(rx_g * mul)))
                        ryi = max(3, int(round(ry_g * mul)))
                        pygame.draw.ellipse(cav_layer, (*glow_col, a_v), (cx_c - rxi, cy_c - ryi, rxi * 2, ryi * 2))
                cav_layer.blit(mask_s, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
                surface.blit(cav_layer, (ox, oy))

            # Nestled antique gold coins resting on the lower vault floor when gold is inside
            if has_gold:
                for ci in range(5):
                    frac = (ci + 0.5) / 5.0
                    gx = int(round(p_bl[0] + (p_br[0] - p_bl[0]) * (0.18 + 0.64 * frac)))
                    gy = int(round(p_bl[1] + (p_br[1] - p_bl[1]) * (0.18 + 0.64 * frac) - sh * (0.045 + (ci % 2) * 0.022)))
                    ccol = (236, 188, 70) if ci % 2 == 0 else (204, 152, 44)
                    pygame.draw.ellipse(surface, ccol, (gx - 3, gy - 2, 6, 3))
                    if ci in (1, 3):
                        pygame.draw.line(surface, (254, 232, 146), (gx - 1, gy - 1), (gx + 1, gy - 1), 1)

            # Heavy recessed steel doorframe rim
            pygame.draw.polygon(surface, cav_rim, door_poly, 2)

            # Subtle restrained doorway mouth spill light (only when glowing, zero floating orbs)
            if glow_col is not None:
                gcx = int(round((p_tl[0] + p_br[0]) * 0.5))
                gcy = int(round((p_tl[1] + p_br[1]) * 0.5))
                for rx_f, ry_f, base_a in ((0.22, 0.24, 18), (0.15, 0.17, 24)):
                    rx_i = max(5, int(round(sw * rx_f)))
                    ry_i = max(5, int(round(sh * ry_f)))
                    a_i = int(round(base_a * min(1.0, open_u) * pulse))
                    if a_i > 1:
                        ring_s = pygame.Surface((rx_i * 2, ry_i * 2), pygame.SRCALPHA)
                        pygame.draw.ellipse(ring_s, (*glow_col, a_i), (0, 0, rx_i * 2, ry_i * 2))
                        surface.blit(ring_s, (gcx - rx_i, gcy - ry_i))

            # 2. Heavy riveted iron vault door swinging outward ~136° on its right hinges (p_tr -> p_br)
            # Shows full outer brass dial mid-swing and clean inner iron backing when resting wide open!
            ang = min(1.04, open_u) * 2.38  # 0 .. ~136 deg
            ux, uy = -0.297 * sw, -0.147 * sh   # vector along closed front-left face
            nx, ny = -0.185 * sw, +0.165 * sh   # outward normal vector pointing toward viewer-left
            c_a, s_a = math.cos(ang), math.sin(ang)
            dvx = ux * c_a + nx * s_a
            dvy = uy * c_a + ny * s_a

            d_tr = (int(round(p_tr[0])), int(round(p_tr[1])))
            d_br = (int(round(p_br[0])), int(round(p_br[1])))
            d_tl = (int(round(p_tr[0] + dvx)), int(round(p_tr[1] + dvy)))
            d_bl = (int(round(p_br[0] + dvx)), int(round(p_br[1] + dvy)))
            swing_poly = [d_tl, d_tr, d_br, d_bl]

            # Thick cast-iron door edge thickness slab
            thick_dx = max(2, int(round(sw * 0.032)))
            thick_dy = max(1, int(round(sh * 0.015)))
            edge_poly = [
                d_tl,
                (d_tl[0] + thick_dx, d_tl[1] - thick_dy),
                (d_bl[0] + thick_dx, d_bl[1] - thick_dy),
                d_bl,
            ]
            pygame.draw.polygon(surface, (86, 84, 90), edge_poly)
            pygame.draw.polygon(surface, (36, 34, 38), edge_poly, 1)

            # Door face shading shifts darker as it swings open (inner iron backing visible past ~80°)
            seeing_inner = ang > 1.38
            face_col = (54, 52, 58) if seeing_inner else (68, 66, 72)
            rim_col = (114, 102, 76) if not seeing_inner else (92, 88, 96)
            pygame.draw.polygon(surface, face_col, swing_poly)
            pygame.draw.polygon(surface, rim_col, swing_poly, 2)

            # Subtle steel locking bolts on the exposed free edge of the heavy door
            for bf in (0.30, 0.70):
                bx = int(round(d_tl[0] + (d_bl[0] - d_tl[0]) * bf))
                by = int(round(d_tl[1] + (d_bl[1] - d_tl[1]) * bf))
                pygame.draw.circle(surface, (148, 144, 150), (bx, by), max(2, int(round(sw * 0.016))))

            if seeing_inner:
                # Inner horizontal iron reinforcement straps on the open door back
                for sf in (0.28, 0.72):
                    sx1 = int(round(d_tl[0] + (d_bl[0] - d_tl[0]) * sf))
                    sy1 = int(round(d_tl[1] + (d_bl[1] - d_tl[1]) * sf))
                    sx2 = int(round(d_tr[0] + (d_br[0] - d_tr[0]) * sf))
                    sy2 = int(round(d_tr[1] + (d_br[1] - d_tr[1]) * sf))
                    pygame.draw.line(surface, (38, 36, 42), (sx1, sy1), (sx2, sy2), 2)
            else:
                # Outer brass spoked combination wheel foreshortened as the door swings open
                wcx = int(round((d_tl[0] + d_br[0]) * 0.5))
                wcy = int(round((d_tl[1] + d_br[1]) * 0.5))
                wrx = max(2, int(round(sw * 0.068 * max(0.25, abs(c_a)))))
                wry = max(4, int(round(sh * 0.072)))
                pygame.draw.ellipse(surface, (146, 110, 52), (wcx - wrx, wcy - wry, wrx * 2, wry * 2), 2)
                pygame.draw.circle(surface, (186, 144, 72), (wcx, wcy), max(2, wrx // 2))

            # Heavy right-hand iron hinges anchored cleanly on the doorframe
            for hf in (0.26, 0.74):
                hx = int(round(p_tr[0]))
                hy = int(round(p_tr[1] + (p_br[1] - p_tr[1]) * hf))
                pygame.draw.rect(surface, (108, 102, 98), (hx - 2, hy - 3, 5, 6), border_radius=1)

        # Phase 1 visual feedback: crisp brass tumbler gleam (crack) OR bright steel shear sparks (force)
        if u < 0.30:
            if forced:
                lx = int(round(ox + sw * 0.185))
                ly = int(round(oy + sh * 0.535))
                spark_a = int(round(235 * math.sin((u / 0.30) * math.pi)))
                if spark_a > 12:
                    sp = pygame.Surface((sw, sh), pygame.SRCALPHA)
                    for idx_s, (ang_s, spd) in enumerate(((-2.5, 16), (-1.9, 20), (-1.2, 14), (2.4, 15), (1.7, 18))):
                        dist = spd * (u / 0.30)
                        sx1 = int(round(lx - ox + math.cos(ang_s) * dist * 0.45))
                        sy1 = int(round(ly - oy + math.sin(ang_s) * dist * 0.45))
                        sx2 = int(round(lx - ox + math.cos(ang_s) * dist))
                        sy2 = int(round(ly - oy + math.sin(ang_s) * dist))
                        scol = (255, 232, 148, spark_a) if idx_s % 2 == 0 else (255, 158, 62, spark_a)
                        pygame.draw.line(sp, scol, (sx1, sy1), (sx2, sy2), 2)
                    surface.blit(sp, (ox, oy))
            else:
                glint_a = int(round(190 * math.sin((u / 0.30) * math.pi)))
                if glint_a > 10:
                    dx_w = int(round(ox + sw * 0.335))
                    dy_w = int(round(oy + sh * 0.595))
                    gl = pygame.Surface((22, 22), pygame.SRCALPHA)
                    pygame.draw.line(gl, (246, 214, 128, glint_a), (3, 11), (19, 11), 1)
                    pygame.draw.line(gl, (246, 214, 128, glint_a), (11, 3), (11, 19), 1)
                    pygame.draw.circle(gl, (255, 246, 210, glint_a), (11, 11), 2)
                    surface.blit(gl, (dx_w - 11, dy_w - 11))

    def _get_web_pattern(self, w: int, h: int) -> pygame.Surface:
        """Build a reusable white-grey spiderwebbing shroud pattern sized to `(w, h)`."""
        key = (w, h)
        if key in self._web_overlay_cache:
            return self._web_overlay_cache[key]
        pat = pygame.Surface((w, h), pygame.SRCALPHA)
        # Soft translucent cobweb veil covering the trapped body
        pat.fill((218, 222, 228, 72))

        cx, cy = w // 2, int(h * 0.48)
        # Radial silk anchor lines crisscrossing limbs & torso
        spokes = 14
        max_r = int(math.hypot(w, h) * 0.60)
        for i in range(spokes):
            ang = (i / spokes) * math.tau + 0.19
            ex = cx + int(round(math.cos(ang) * max_r))
            ey = cy + int(round(math.sin(ang) * max_r))
            col = (242, 244, 248, 220) if (i % 2 == 0) else (188, 194, 202, 185)
            pygame.draw.line(pat, col, (cx, cy), (ex, ey), 2 if (i % 3 == 0) else 1)

        # Concentric sticky cocoon loops wrapped around the figure
        for ring in range(1, 7):
            r = int(max(6, min(w, h) * 0.11 * ring))
            pts: list[tuple[int, int]] = []
            for i in range(spokes + 1):
                ang = (i / spokes) * math.tau + 0.19
                sag = 0.88 if (i % 2 == 0) else 1.04
                px = cx + int(round(math.cos(ang) * r * sag))
                py = cy + int(round(math.sin(ang) * r * 1.15 * sag))
                pts.append((px, py))
            col = (238, 240, 245, 215) if (ring % 2 == 1) else (196, 202, 210, 195)
            if len(pts) >= 2:
                pygame.draw.lines(pat, col, False, pts, 2 if ring in (2, 4) else 1)

        # Diagonal binding bands across chest, shoulders, and knees
        bands = (
            ((int(w * 0.12), int(h * 0.24)), (int(w * 0.88), int(h * 0.42))),
            ((int(w * 0.86), int(h * 0.26)), (int(w * 0.14), int(h * 0.56))),
            ((int(w * 0.16), int(h * 0.52)), (int(w * 0.86), int(h * 0.68))),
            ((int(w * 0.82), int(h * 0.62)), (int(w * 0.18), int(h * 0.84))),
            ((int(w * 0.20), int(h * 0.36)), (int(w * 0.82), int(h * 0.80))),
        )
        for p_a, p_b in bands:
            pygame.draw.line(pat, (245, 247, 250, 230), p_a, p_b, 2)
            pygame.draw.line(pat, (170, 176, 186, 170), (p_a[0], p_a[1] + 2), (p_b[0], p_b[1] + 2), 1)

        # Subtle silky gossamer knots scattered across the cocoon
        for kx, ky, kr in (
            (int(w * 0.36), int(h * 0.32), 4),
            (int(w * 0.62), int(h * 0.44), 5),
            (int(w * 0.44), int(h * 0.60), 4),
            (int(w * 0.58), int(h * 0.72), 3),
        ):
            pygame.draw.circle(pat, (238, 240, 244, 155), (kx, ky), kr)

        self._web_overlay_cache[key] = pat
        return pat

    def _apply_webbed_overlay(self, tok: pygame.Surface) -> pygame.Surface:
        """Mask white-grey spiderwebbing strictly onto the monster's non-transparent body silhouette."""
        w, h = tok.get_size()
        out = tok.copy()
        pat = self._get_web_pattern(w, h)
        # Build an alpha-clipped copy of the web pattern using the monster's exact silhouette mask
        mask = pygame.mask.from_surface(tok, 24)
        sil = mask.to_surface(setcolor=(255, 255, 255, 255), unsetcolor=(0, 0, 0, 0)).convert_alpha()
        clipped = pat.copy()
        clipped.blit(sil, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        out.blit(clipped, (0, 0))
        return out

    @staticmethod
    def _map_monster_pose_to_humanoid(m_pose: str) -> str:
        """Map a monster combat beat pose onto a player/ally humanoid combat pose."""
        if not m_pose:
            return ""
        if m_pose in ("windup", "slam_up", "breath_rear"):
            return "windup"
        if m_pose in ("lunge", "bite", "tail_whip", "slam_down", "breath_blast"):
            return "slash_swing"
        if m_pose in ("cast_windup", "cast_arcane"):
            return "cast_channel"
        if m_pose == "hit_flash":
            return "hit_recoil"
        return ""

    def _apply_doppelganger_shimmer(self, tok: pygame.Surface) -> pygame.Surface:
        """Apply a subtle dark-amethyst shadow sheen so a Doppelganger mirror-twin reads as uncanny."""
        out = tok.copy()
        w, h = out.get_size()
        pulse = 0.55 + 0.45 * math.sin(self._time * 6.5)
        tint = pygame.Surface((w, h), pygame.SRCALPHA)
        # Cool dark-violet shadow shift clipped strictly to the sprite's opaque silhouette
        tint.fill((72, 24, 118, int(44 + 22 * pulse)))
        mask = pygame.mask.from_surface(tok, 24)
        sil = mask.to_surface(setcolor=(255, 255, 255, 255), unsetcolor=(0, 0, 0, 0)).convert_alpha()
        tint.blit(sil, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        out.blit(tint, (0, 0))
        return out

    def _draw_monster_token(
        self,
        surface: pygame.Surface,
        sx: int,
        sy: int,
        monster_or_key: Any,
        *,
        flip_x: bool,
        phase_seed: float = 0.0,
        in_combat: bool = False,
        anim_dx: int = 0,
        anim_dy: int = 0,
        alpha: int = 255,
        combat_pose: str = "",
        webbed_override: bool | None = None,
    ) -> None:
        """Draw a dungeon monster token with profile-authentic float, hover, grounded breathing, combat pose, & webbing."""
        from sauengard.gfx.monster_motion import (
            apply_monster_combat_pose,
            motion_profile_for_monster,
            sample_monster_idle_motion,
        )

        ts = self.ts
        profile = motion_profile_for_monster(monster_or_key)
        base_tok = self.assets.get_monster_sprite(monster_or_key, flip_x=flip_x)
        pose = sample_monster_idle_motion(
            profile,
            self._time,
            phase_seed=phase_seed,
            in_combat=in_combat,
            sprite_h=base_tok.get_height(),
        )

        # Feathered grounded contact shadow beneath EVERY monster (hovering shadow shrinks subtly as floaters lift)
        if pose.hover_shadow_scale > 0.0 and pose.hover_shadow_alpha > 0:
            sh_w = max(16, int(round(ts * 0.68 * pose.hover_shadow_scale)))
            sh_h = max(7, int(round(ts * 0.22 * pose.hover_shadow_scale)))
            sh_a = int(round(pose.hover_shadow_alpha * (alpha / 255.0)))
            if sh_a >= 12:
                sh_surf = self._get_contact_shadow(sh_w, sh_h, peak_alpha=sh_a)
                surface.blit(
                    sh_surf,
                    (sx + (ts - sh_surf.get_width()) // 2 + anim_dx, sy + ts - sh_surf.get_height() - 3 + anim_dy),
                )
        else:
            sh_w = max(int(ts * 0.52), min(int(ts * 1.04), int(round(base_tok.get_width() * 0.68))))
            sh_h = max(9, int(round(ts * 0.23)))
            sh_a = int(round(166 * (alpha / 255.0)))
            if sh_a >= 12:
                sh_surf = self._get_contact_shadow(sh_w, sh_h, peak_alpha=sh_a)
                surface.blit(
                    sh_surf,
                    (sx + (ts - sh_surf.get_width()) // 2 + anim_dx, sy + ts - sh_surf.get_height() - 2 + anim_dy),
                )

        tok = (
            self.assets.get_monster_sprite(monster_or_key, flip_x=flip_x, breath_px=pose.breath_px)
            if (pose.breath_px > 0 and not combat_pose)
            else base_tok
        )
        pose_dx = pose_dy = 0
        if combat_pose:
            atk_phase = (
                "tail_spin"
                if combat_pose == "tail_spin"
                else (
                    "windup"
                    if combat_pose in ("windup", "slam_up", "breath_rear", "cast_windup")
                    else ("strike" if combat_pose in ("lunge", "bite", "tail_whip", "slam_down", "breath_blast", "cast_arcane") else "")
                )
            )
            atk_tok = (
                self.assets.get_monster_attack_sprite(monster_or_key, atk_phase, flip_x=flip_x)
                if (atk_phase and hasattr(self.assets, "get_monster_attack_sprite"))
                else None
            )
            if atk_tok is not None:
                # True multi-frame attack pose! Keep arcane glow on spell casts without artificial whole-body tilt
                if combat_pose in ("cast_windup", "cast_arcane"):
                    tok, pose_dx, pose_dy = apply_monster_combat_pose(atk_tok, combat_pose, flip_x=flip_x)
                else:
                    tok = atk_tok
            else:
                tok, pose_dx, pose_dy = apply_monster_combat_pose(tok, combat_pose, flip_x=flip_x)
        is_webbed = bool(webbed_override) if webbed_override is not None else bool(getattr(monster_or_key, "webbed_turns", 0) > 0)
        if is_webbed:
            tok = self._apply_webbed_overlay(tok)
        tok_pop = self._enhance_entity_pop(tok, lift=1.15, ao_alpha=56)
        if alpha < 255:
            tok_pop = tok_pop.copy()
            tok_pop.fill((255, 255, 255, max(0, min(255, alpha))), special_flags=pygame.BLEND_RGBA_MULT)
        draw_x = sx + (ts - tok.get_width()) // 2 + anim_dx + pose_dx - 2
        draw_y = sy + ts - tok.get_height() + pose.offset_y + anim_dy + pose_dy - 2
        if in_combat:
            self._last_combat_monster_box = (draw_x, draw_y, tok.get_width(), tok.get_height(), bool(flip_x))
        if draw_y < sy and alpha >= 120 and hasattr(self, "_frame_tall_monster_rects"):
            self._frame_tall_monster_rects.append(
                (draw_x, draw_y, tok_pop.get_width(), tok_pop.get_height(), sx + ts // 2, sy + ts // 2)
            )
        surface.blit(tok_pop, (draw_x, draw_y))

    def _resolve_combat_monster_tile(self, engine: GameEngine) -> tuple[int, int]:
        """Return the single map tile where the active combat monster stands."""
        assert engine.player is not None and engine.floor is not None
        if engine.last_combat_tile is not None:
            return engine.last_combat_tile
        if engine.active_guardian_pos is not None:
            return engine.active_guardian_pos
        px, py = engine.player.x, engine.player.y
        for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
            if engine.floor.is_walkable(px + dx, py + dy):
                return (px + dx, py + dy)
        return (px, max(0, py - 1))

    def _get_vignette(self, w: int, h: int) -> pygame.Surface:
        """Build and cache the claustrophobic dark-edge dungeon viewport vignette for `(w, h)`."""
        key = (w, h)
        if key in self._vignette_cache:
            return self._vignette_cache[key]
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        # Layered dark frame edges for oppressive dungeon atmosphere
        for i in range(18):
            alpha = int(170 * ((18 - i) / 18) ** 2)
            pad = i * 6
            rect = pygame.Rect(pad, pad, max(1, w - pad * 2), max(1, h - pad * 2))
            pygame.draw.rect(surf, (4, 3, 6, alpha), rect, 8)
        self._vignette_cache[key] = surf
        return surf

    def _get_automap_fonts(self) -> tuple[pygame.font.Font, pygame.font.Font]:
        """Return serif cartographic title & micro compass fonts matching Fieldenberg's parchment atlas."""
        if self._automap_title_font is None:
            self._automap_title_font = pygame.font.SysFont("palatinolinotype,bookantiqua,georgia,dejavuserif,serif", 12, bold=True)
        if self._automap_micro_font is None:
            self._automap_micro_font = pygame.font.SysFont("palatinolinotype,bookantiqua,georgia,dejavuserif,serif", 9, bold=True)
        return self._automap_title_font, self._automap_micro_font

    def _get_automap_folio_base(
        self,
        box_w: int,
        box_h: int,
        ox_rel: int,
        oy_rel: int,
        mw: int,
        mh: int,
        title_txt: str,
        seed_val: int,
    ) -> pygame.Surface:
        """Build & cache the dark smoked-vellum Delver's Survey folio base (aged parchment, neatline, fold creases, title, compass)."""
        key = (box_w, box_h, ox_rel, oy_rel, mw, mh, title_txt)
        cached = self._automap_folio_cache.get(key)
        if cached is not None:
            return cached

        title_font, micro_font = self._get_automap_fonts()
        rng = random.Random(hash((seed_val, box_w, box_h, 4099)) & 0xFFFFFFFF)
        folio = pygame.Surface((box_w, box_h), pygame.SRCALPHA)

        # 1. Smoked dark-vellum parchment sheet (harmonized with dark dungeons & Fieldenberg's folio)
        pygame.draw.rect(folio, (58, 48, 36, 240), (0, 0, box_w, box_h), border_radius=4)

        mottle = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
        for _ in range(20):
            mx = rng.randint(0, box_w)
            my = rng.randint(0, box_h)
            rx = rng.randint(18, 52)
            ry = rng.randint(14, 44)
            if rng.random() < 0.52:
                col = (30, 23, 16, rng.randint(24, 46))  # soot-darkened shadow wash
            else:
                col = (94, 78, 54, rng.randint(20, 38))  # warm worn-vellum highlight
            pygame.draw.ellipse(mottle, col, (mx - rx, my - ry, rx * 2, ry * 2))
        # Scorched charcoal-umber border vignette
        pygame.draw.rect(mottle, (18, 13, 9, 132), (0, 0, box_w, box_h), 14)
        pygame.draw.rect(mottle, (10, 8, 6, 158), (0, 0, box_w, box_h), 5)
        if hasattr(pygame.transform, "box_blur"):
            mottle = pygame.transform.box_blur(mottle, 7)
        folio.blit(mottle, (0, 0))

        # Fine vellum fiber grain
        for _ in range(int((box_w * box_h) / 135)):
            gx = rng.randint(4, box_w - 5)
            gy = rng.randint(4, box_h - 5)
            gc = (26, 20, 14, rng.randint(22, 42)) if rng.random() < 0.58 else (118, 98, 68, rng.randint(18, 34))
            folio.set_at((gx, gy), gc)

        # 2. Recessed subterranean drafting field with faint surveyor cross-grid in uncharted territory
        neat_rect = pygame.Rect(ox_rel, oy_rel, mw, mh)
        pygame.draw.rect(folio, (33, 27, 21, 198), neat_rect)
        grid_step = max(12, mw // 8)
        for gx in range(neat_rect.left + grid_step, neat_rect.right, grid_step):
            pygame.draw.line(folio, (74, 62, 46, 58), (gx, neat_rect.top + 1), (gx, neat_rect.bottom - 2), 1)
        for gy in range(neat_rect.top + grid_step, neat_rect.bottom, grid_step):
            pygame.draw.line(folio, (74, 62, 46, 58), (neat_rect.left + 1, gy), (neat_rect.right - 2, gy), 1)

        # 3. Antique folio fold creases across the parchment
        fx_fold = ox_rel + mw // 2
        fy_fold = oy_rel + mh // 2
        pygame.draw.line(folio, (18, 13, 9, 72), (fx_fold, 4), (fx_fold, box_h - 5), 1)
        pygame.draw.line(folio, (132, 112, 82, 42), (fx_fold + 1, 4), (fx_fold + 1, box_h - 5), 1)
        pygame.draw.line(folio, (18, 13, 9, 72), (4, fy_fold), (box_w - 5, fy_fold), 1)
        pygame.draw.line(folio, (132, 112, 82, 42), (4, fy_fold + 1), (box_w - 5, fy_fold + 1), 1)

        # 4. Double-ruled cartographic neatline border with alternating ink/brass degree ticks
        ink_dark = (18, 13, 10)
        brass_dim = (146, 114, 64)
        brass_hi = (196, 158, 92)
        outer_neat = neat_rect.inflate(4, 4)
        tick_step = 14
        for x0 in range(neat_rect.left, neat_rect.right, tick_step):
            w_seg = min(tick_step, neat_rect.right - x0)
            col = ink_dark if ((x0 - neat_rect.left) // tick_step) % 2 == 0 else brass_dim
            pygame.draw.rect(folio, col, (x0, outer_neat.top, w_seg, 2))
            pygame.draw.rect(folio, col, (x0, neat_rect.bottom, w_seg, 2))
        for y0 in range(neat_rect.top, neat_rect.bottom, tick_step):
            h_seg = min(tick_step, neat_rect.bottom - y0)
            col = ink_dark if ((y0 - neat_rect.top) // tick_step) % 2 == 0 else brass_dim
            pygame.draw.rect(folio, col, (outer_neat.left, y0, 2, h_seg))
            pygame.draw.rect(folio, col, (neat_rect.right, y0, 2, h_seg))
        pygame.draw.rect(folio, ink_dark, outer_neat, 1)
        pygame.draw.rect(folio, (104, 84, 54), neat_rect, 1)

        # Outer iron/walnut folio border + antique brass inner hairline + 4 corner brass rivets
        pygame.draw.rect(folio, ink_dark, (0, 0, box_w, box_h), 2, border_radius=4)
        pygame.draw.rect(folio, brass_dim, (2, 2, box_w - 4, box_h - 4), 1, border_radius=3)
        for rx_c, ry_c in ((5, 5), (box_w - 6, 5), (5, box_h - 6), (box_w - 6, box_h - 6)):
            pygame.draw.circle(folio, brass_hi, (rx_c, ry_c), 2)
            pygame.draw.circle(folio, ink_dark, (rx_c, ry_c), 2, 1)

        # 5. Centered serif cartouche header flanked by rules & crimson diamonds (matching FIELDENBERG!)
        t_surf = title_font.render(title_txt, True, (232, 212, 172))
        tx_t = (box_w - t_surf.get_width()) // 2
        ty_t = (oy_rel - 3 - t_surf.get_height()) // 2
        rule_y = max(10, (oy_rel - 3) // 2)
        left_end = max(12, tx_t - 8)
        right_start = min(box_w - 12, tx_t + t_surf.get_width() + 8)
        if left_end > 18:
            pygame.draw.line(folio, (136, 106, 62), (14, rule_y), (left_end - 4, rule_y), 1)
            pygame.draw.polygon(
                folio,
                (172, 46, 42),
                [(left_end, rule_y - 2), (left_end + 2, rule_y), (left_end, rule_y + 2), (left_end - 2, rule_y)],
            )
        if right_start < box_w - 18:
            pygame.draw.line(folio, (136, 106, 62), (right_start + 4, rule_y), (box_w - 14, rule_y), 1)
            pygame.draw.polygon(
                folio,
                (172, 46, 42),
                [(right_start, rule_y - 2), (right_start + 2, rule_y), (right_start, rule_y + 2), (right_start - 2, rule_y)],
            )
        # Subtle dark ink shadow behind parchment gold title
        t_sh = title_font.render(title_txt, True, (14, 10, 8))
        folio.blit(t_sh, (tx_t + 1, ty_t + 1))
        folio.blit(t_surf, (tx_t, ty_t))

        # 6. Miniature antique brass 4-point compass rose tucked in the bottom-left corner of the chart
        ccx = ox_rel + 15
        ccy = oy_rel + mh - 15
        cr = 9
        pygame.draw.circle(folio, (28, 22, 17, 180), (ccx, ccy), cr + 2)
        pygame.draw.circle(folio, (138, 108, 64), (ccx, ccy), cr, 1)
        # North crimson-gold needle & S/E/W muted brass points
        pygame.draw.polygon(folio, (186, 52, 46), [(ccx, ccy - cr), (ccx + 2, ccy - 2), (ccx, ccy)])
        pygame.draw.polygon(folio, (232, 200, 132), [(ccx, ccy - cr), (ccx - 2, ccy - 2), (ccx, ccy)])
        pygame.draw.polygon(folio, (154, 124, 80), [(ccx, ccy + cr - 1), (ccx + 2, ccy + 2), (ccx - 2, ccy + 2)])
        pygame.draw.polygon(folio, (154, 124, 80), [(ccx + cr - 1, ccy), (ccx + 2, ccy + 2), (ccx + 2, ccy - 2)])
        pygame.draw.polygon(folio, (154, 124, 80), [(ccx - cr + 1, ccy), (ccx - 2, ccy + 2), (ccx - 2, ccy - 2)])
        pygame.draw.circle(folio, (242, 216, 150), (ccx, ccy), 1)
        n_s = micro_font.render("N", True, (226, 202, 152))
        folio.blit(n_s, (ccx - n_s.get_width() // 2, ccy - cr - n_s.get_height() + 1))

        if len(self._automap_folio_cache) >= 24:
            self._automap_folio_cache.clear()
        self._automap_folio_cache[key] = folio
        return folio

    def _get_lair_floor_overlay(self, kind: str, floor: DungeonFloor) -> pygame.Surface:
        """Pre-bake and cache the continuous architectural floor canvas for a handcrafted boss lair (zero per-frame alloc)."""
        ts = self.assets.tile_size
        key = (f"{kind}:{floor.width}x{floor.height}", ts)
        cached = self._lair_floor_cache.get(key)
        if cached is not None:
            return cached

        w_px = floor.width * ts
        h_px = floor.height * ts
        ov = pygame.Surface((w_px, h_px), pygame.SRCALPHA)
        cx = int(round(9.5 * ts))

        if kind == "queen":
            # 1. Blood-marble inlaid cathedral perimeter border (x=3..15, y=2..12)
            x0, y0 = 3 * ts + 8, 2 * ts + 8
            cw, ch = 13 * ts - 16, 11 * ts - 16
            pygame.draw.rect(ov, (118, 42, 54, 155), (x0, y0, cw, ch), 2)
            pygame.draw.rect(ov, (158, 116, 56, 78), (x0 + 6, y0 + 6, cw - 12, ch - 12), 1)

            # 2. 3-Tier Elevated Obsidian Dais at the northern focal end (behind & beneath Queen Jannbrielle at [9, 5])
            dais_tiers = (
                (cx - int(ts * 3.1), int(ts * 2.15), int(ts * 6.2), int(ts * 3.65), (26, 20, 28, 205), (96, 68, 78, 215)),
                (cx - int(ts * 2.55), int(ts * 2.35), int(ts * 5.1), int(ts * 3.10), (34, 26, 36, 218), (118, 82, 92, 225)),
                (cx - int(ts * 2.00), int(ts * 2.55), int(ts * 4.0), int(ts * 2.55), (44, 32, 42, 228), (146, 102, 108, 235)),
            )
            for rx, ry, rw, rh, fill_c, edge_c in dais_tiers:
                pygame.draw.rect(ov, (6, 4, 8, 145), (rx - 4, ry + 5, rw + 8, rh + 6), border_radius=4)
                pygame.draw.rect(ov, fill_c, (rx, ry, rw, rh), border_radius=3)
                pygame.draw.rect(ov, edge_c, (rx, ry, rw, rh), 2, border_radius=3)

            # 3. Royal Crimson & Tarnished Gold Ceremonial Runner Carpet running South -> North
            #    from the southern staircase (y=32) straight up the Long Hallway and stopping cleanly at the foot of the dais stairs!
            rw_out = int(ts * 1.95)
            rw_in = int(ts * 1.46)
            ry_top = int(ts * 5.88)
            ry_bot = int(ts * 32.85)
            rh = ry_bot - ry_top
            pygame.draw.rect(ov, (84, 18, 26, 212), (cx - rw_out // 2, ry_top, rw_out, rh))
            pygame.draw.rect(ov, (172, 128, 54, 224), (cx - rw_out // 2 + 4, ry_top, 3, rh))
            pygame.draw.rect(ov, (172, 128, 54, 224), (cx + rw_out // 2 - 7, ry_top, 3, rh))
            pygame.draw.rect(ov, (60, 12, 20, 218), (cx - rw_in // 2, ry_top, rw_in, rh))
            # Finished tarnished-gold woven hem & fringe right where the runner meets the lowest obsidian stair
            pygame.draw.rect(ov, (176, 134, 58, 232), (cx - rw_out // 2, ry_top, rw_out, 4))
            for fx in range(cx - rw_out // 2 + 3, cx + rw_out // 2 - 2, 6):
                pygame.draw.line(ov, (148, 108, 46, 170), (fx, ry_top - 4), (fx, ry_top), 1)
            # Subtle woven gold-crimson gothic diamonds spaced evenly up the runner
            for dy in range(ry_top + ts // 2, ry_bot - ts // 2, ts):
                pts = [(cx, dy - 10), (cx + 12, dy), (cx, dy + 10), (cx - 12, dy)]
                pygame.draw.polygon(ov, (112, 28, 36, 155), pts)
                pygame.draw.polygon(ov, (168, 124, 58, 130), pts, 1)

        elif kind == "ash_autokrator":
            # 1. Riveted Blackened-Iron War-Bridge (x=7..11, y=13..20) flanked by glowing molten slag gutters!
            bx0, bx1 = 7 * ts + 2, 12 * ts - 2
            by0, by1 = int(ts * 12.6), int(ts * 20.9)
            # Glowing volcanic slag trenches hugging both edges of the war-bridge
            for sx in (bx0 - 10, bx1 + 2):
                pygame.draw.rect(ov, (198, 62, 14, 175), (sx, by0, 8, by1 - by0))
                pygame.draw.rect(ov, (255, 168, 44, 195), (sx + 2, by0, 4, by1 - by0))
            # Riveted iron bridge deck plates + cross-ribs
            pygame.draw.rect(ov, (28, 22, 20, 175), (bx0, by0, bx1 - bx0, by1 - by0))
            pygame.draw.line(ov, (124, 82, 48, 215), (bx0, by0), (bx0, by1), 3)
            pygame.draw.line(ov, (124, 82, 48, 215), (bx1, by0), (bx1, by1), 3)
            for ry_b in range(by0 + ts // 2, by1, ts):
                pygame.draw.line(ov, (68, 48, 36, 170), (bx0 + 3, ry_b), (bx1 - 3, ry_b), 2)
                for rvx in (bx0 + 8, bx1 - 8):
                    pygame.draw.circle(ov, (168, 118, 62, 185), (rvx, ry_b), 2)

            # 2. Jagged Diamond Volcanic Molten-Slag Perimeter Canal tracing the basalt colosseum walls!
            dia_outer = [
                (int(6.2 * ts), int(2.25 * ts)),
                (int(12.8 * ts), int(2.25 * ts)),
                (int(16.75 * ts), int(6.2 * ts)),
                (int(16.75 * ts), int(9.8 * ts)),
                (int(13.8 * ts), int(12.75 * ts)),
                (int(5.2 * ts), int(12.75 * ts)),
                (int(2.25 * ts), int(9.8 * ts)),
                (int(2.25 * ts), int(6.2 * ts)),
            ]
            pygame.draw.polygon(ov, (176, 52, 14, 185), dia_outer, 10)
            pygame.draw.polygon(ov, (242, 118, 24, 210), dia_outer, 5)
            pygame.draw.polygon(ov, (255, 208, 92, 195), dia_outer, 2)

            # 3. Cracked Imperial Bronze Sunburst Colosseum Mosaic (12 angular sun-rays — zero circular rings!)
            rcx = int(round(9.5 * ts))
            rcy = int(round(8.1 * ts))
            star_pts: list[tuple[int, int]] = []
            for k in range(24):
                ang = k * (math.tau / 24.0) - math.pi / 2.0
                rr = (3.45 * ts) if (k % 2 == 0) else (1.85 * ts)
                star_pts.append((rcx + int(round(math.cos(ang) * rr)), rcy + int(round(math.sin(ang) * rr * 0.78))))
            pygame.draw.polygon(ov, (44, 28, 20, 128), star_pts)
            pygame.draw.polygon(ov, (176, 112, 48, 175), star_pts, 2)
            # Glowing volcanic ember fissures branching straight to the 4 Slag-Cauldrons
            for tx_c, ty_c in ((3.5, 7.8), (15.5, 7.8), (6.5, 11.8), (12.5, 11.8)):
                c_pt = (int(round(tx_c * ts)), int(round(ty_c * ts)))
                pygame.draw.line(ov, (186, 58, 14, 175), (rcx, rcy), c_pt, 5)
                pygame.draw.line(ov, (255, 178, 56, 205), (rcx, rcy), c_pt, 2)

            # 4. Heavy Stepped Black-Iron & Scorched-Bronze Foundry Dais beneath the Ash Autokrator at [9, 6]
            for d_w, d_h, d_y, d_fill, d_edge in (
                (int(ts * 4.6), int(ts * 2.55), int(ts * 4.55), (34, 24, 20, 215), (158, 92, 42, 220)),
                (int(ts * 3.6), int(ts * 1.95), int(ts * 4.80), (48, 32, 24, 228), (226, 138, 48, 232)),
            ):
                rx = rcx - d_w // 2
                pygame.draw.rect(ov, (8, 5, 4, 155), (rx - 4, d_y + 4, d_w + 8, d_h + 6), border_radius=3)
                pygame.draw.rect(ov, d_fill, (rx, d_y, d_w, d_h), border_radius=2)
                pygame.draw.rect(ov, d_edge, (rx, d_y, d_w, d_h), 2, border_radius=2)
            # Twin molten spill-runnels pouring South from the Blast Furnace into the dais edge
            for sp_x in (rcx - int(ts * 1.05), rcx + int(ts * 1.05)):
                pygame.draw.line(ov, (238, 102, 22, 210), (sp_x, int(ts * 4.2)), (sp_x, int(ts * 5.3)), 4)
                pygame.draw.line(ov, (255, 222, 118, 230), (sp_x, int(ts * 4.2)), (sp_x, int(ts * 5.3)), 2)

        elif kind == "deaf_one":
            # 1. Pale Alabaster & Midnight-Slate Checkered Gothic Nave Stairway (x=7..11, y=12..20)
            nx0, nx1 = 7 * ts + 2, 12 * ts - 2
            ny0, ny1 = int(ts * 11.4), int(ts * 20.9)
            for ty_c in range(12, 21):
                for tx_c in range(7, 12):
                    is_light = ((tx_c + ty_c) % 2 == 0)
                    col_sq = (146, 156, 182, 74) if is_light else (22, 26, 44, 112)
                    pygame.draw.rect(ov, col_sq, (tx_c * ts + 2, ty_c * ts + 2, ts - 4, ts - 4))
            # Carved tarnished-silver alabaster nave trim & step risers
            pygame.draw.line(ov, (164, 184, 216, 200), (nx0, ny0), (nx0, ny1), 3)
            pygame.draw.line(ov, (164, 184, 216, 200), (nx1, ny0), (nx1, ny1), 3)
            pygame.draw.line(ov, (206, 222, 248, 110), (nx0 + 7, ny0), (nx0 + 7, ny1), 1)
            pygame.draw.line(ov, (206, 222, 248, 110), (nx1 - 7, ny0), (nx1 - 7, ny1), 1)
            for riser_y in (12.85, 11.35, 9.65):
                ry_px = int(round(riser_y * ts))
                w_ris = int(ts * (5.0 if riser_y > 12.0 else 6.6))
                pygame.draw.rect(ov, (186, 204, 232, 165), (cx - w_ris // 2, ry_px, w_ris, 4))
                pygame.draw.rect(ov, (12, 16, 30, 145), (cx - w_ris // 2, ry_px + 4, w_ris, 4))

            # 2. Twin Sunken Black-Mirror Acoustic Reflection Basins filling East & West Transept Choir Wings!
            for b_left in (2.35, 13.15):
                bx = int(round(b_left * ts))
                by = int(round(5.45 * ts))
                bw = int(round(3.5 * ts))
                bh = int(round(5.1 * ts))
                # Deep still midnight-blue mirror water with carved pale-alabaster parapet border
                pygame.draw.rect(ov, (10, 14, 28, 222), (bx, by, bw, bh), border_radius=4)
                pygame.draw.rect(ov, (26, 38, 68, 140), (bx + 6, by + 6, bw - 12, bh - 12), border_radius=3)
                # Subtle horizontal moonlit glass-water reflection bands
                for r_off in (0.22, 0.48, 0.74):
                    ly_m = by + int(bh * r_off)
                    pygame.draw.line(ov, (148, 182, 232, 62), (bx + 12, ly_m), (bx + bw - 12, ly_m), 2)
                pygame.draw.rect(ov, (172, 190, 218, 215), (bx, by, bw, bh), 3, border_radius=4)
                pygame.draw.rect(ov, (112, 134, 174, 145), (bx + 5, by + 5, bw - 10, bh - 10), 1, border_radius=3)

            # 3. Pale Alabaster Checkered Central Crossing Floor (x=6..12, y=5..11)
            for ty_c in range(5, 12):
                for tx_c in range(6, 13):
                    is_light = ((tx_c + ty_c) % 2 == 0)
                    col_sq = (154, 166, 194, 68) if is_light else (24, 30, 50, 102)
                    pygame.draw.rect(ov, col_sq, (tx_c * ts + 2, ty_c * ts + 2, ts - 4, ts - 4))
            # Square Gothic Crossing Choir Border
            pygame.draw.rect(ov, (174, 194, 226, 185), (6 * ts + 2, 5 * ts + 2, 7 * ts - 4, 7 * ts - 4), 2)

            # 4. Stepped Gothic Alabaster & Tarnished-Silver Bell-Choir Sanctuary Apse Dais under The Deaf One [9, 6]
            for d_w, d_h, d_y, d_fill, d_edge in (
                (int(ts * 5.2), int(ts * 3.15), int(ts * 3.85), (36, 42, 64, 210), (168, 188, 222, 225)),
                (int(ts * 4.1), int(ts * 2.45), int(ts * 4.25), (52, 60, 86, 222), (206, 224, 250, 238)),
            ):
                rx = cx - d_w // 2
                pygame.draw.rect(ov, (6, 8, 18, 160), (rx - 4, d_y + 5, d_w + 8, d_h + 6), border_radius=4)
                pygame.draw.rect(ov, d_fill, (rx, d_y, d_w, d_h), border_radius=3)
                pygame.draw.rect(ov, d_edge, (rx, d_y, d_w, d_h), 2, border_radius=3)
            # Inlaid Tarnished-Silver Gothic Diamond Quatrefoil beneath The Deaf One's boots (square gothic — NOT circular!)
            q_cy = int(round(6.1 * ts))
            q_pts = [(cx, q_cy - 26), (cx + 46, q_cy), (cx, q_cy + 26), (cx - 46, q_cy)]
            pygame.draw.polygon(ov, (194, 216, 248, 210), q_pts, 2)
            pygame.draw.line(ov, (154, 184, 232, 165), (cx - 58, q_cy), (cx + 58, q_cy), 1)
            pygame.draw.line(ov, (154, 184, 232, 165), (cx, q_cy - 34), (cx, q_cy + 34), 1)

        elif kind == "crimson":
            # 1. Crimson-edged Shattered Obsidian Bridge (x=7..11, y=13..19)
            bx0, bx1 = 7 * ts + 3, 12 * ts - 3
            by0, by1 = int(ts * 12.2), int(ts * 19.9)
            pygame.draw.line(ov, (192, 54, 88, 205), (bx0, by0), (bx0, by1), 3)
            pygame.draw.line(ov, (192, 54, 88, 205), (bx1, by0), (bx1, by1), 3)
            pygame.draw.line(ov, (148, 86, 62, 140), (bx0 + 7, by0), (bx0 + 7, by1), 1)
            pygame.draw.line(ov, (148, 86, 62, 140), (bx1 - 7, by0), (bx1 - 7, by1), 1)

            # 2. Riveted Iron & Glowing Crimson-Rose Containment Rings centered at (9.5, 7.5)
            rcx = int(round(9.5 * ts))
            rcy = int(round(7.6 * ts))
            rx_max = int(ts * 6.0)
            ry_max = int(ts * 4.9)
            oct_pts = [
                (rcx + int(math.cos(k * math.tau / 8.0 + math.pi / 8.0) * rx_max),
                 rcy + int(math.sin(k * math.tau / 8.0 + math.pi / 8.0) * ry_max))
                for k in range(8)
            ]
            pygame.draw.polygon(ov, (194, 56, 90, 210), oct_pts, 3)
            for frac, col, lw in (
                (0.78, (118, 72, 58, 190), 3),
                (0.56, (192, 46, 84, 195), 2),
                (0.34, (238, 78, 118, 215), 2),
            ):
                rrx, rry = int(rx_max * frac), int(ry_max * frac)
                pygame.draw.ellipse(ov, col, (rcx - rrx, rcy - rry, rrx * 2, rry * 2), lw)

            # 3. Glowing Floor Conduit Channels linking all 6 Wyrd-Arc Pylons straight into the Rift Core!
            focal_pt = (rcx, int(round(6.1 * ts)))
            for tx_p, ty_p in ((4.7, 5.0), (14.3, 5.0), (4.1, 7.8), (14.9, 7.8), (5.8, 10.8), (13.2, 10.8)):
                p_pt = (int(round(tx_p * ts)), int(round(ty_p * ts)))
                pygame.draw.line(ov, (124, 24, 54, 185), p_pt, focal_pt, 5)
                pygame.draw.line(ov, (242, 72, 118, 215), p_pt, focal_pt, 2)

        self._lair_floor_cache[key] = ov
        return ov

    def _draw_boss_lair_decor(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        floor: DungeonFloor,
        visible: set[tuple[int, int]],
        explored: set[tuple[int, int]],
        local_lights: list[tuple[int, int, float, tuple[int, int, int], int]],
        sconce_lights: list[tuple[int, int, float, tuple[int, int, int]]] | None = None,
    ) -> None:
        """Render pre-baked 2.5D architecture, bespoke props, & panoramic lighting for Depths 20, 24, 25, and 26."""
        ts = self.assets.tile_size
        seen = visible | explored
        t = self._time
        kind = {20: "queen", 24: "ash_autokrator", 25: "deaf_one"}.get(int(floor.level), "crimson")

        # 1. Blit pre-baked architectural floor canvas cleanly aligned to world tile (0, 0)
        ov = self._get_lair_floor_overlay(kind, floor)
        ox, oy = self.tile_to_screen(viewport, 0.0, 0.0)
        surface.blit(ov, (ox, oy))

        def _is_seen(wx: float, wy: float) -> tuple[bool, bool]:
            ix, iy = int(math.floor(wx)), int(math.floor(wy))
            for dx in (0, -1, 1):
                for dy in (0, -1, 1):
                    if (ix + dx, iy + dy) in visible:
                        return True, True
            for dx in (0, -1, 1):
                for dy in (0, -1, 1):
                    if (ix + dx, iy + dy) in seen:
                        return True, False
            return False, False

        def _blit_prop(prop_key: str, wx: float, wy: float, *, scale: float = 1.0, sh_w: int = 40, sh_h: int = 14) -> tuple[int, int, bool]:
            ok, in_v = _is_seen(wx, wy)
            if not ok:
                return 0, 0, False
            px, py = self.tile_to_screen(viewport, wx, wy)
            if px < viewport.left - ts * 3 or px > viewport.right + ts * 3 or py < viewport.top - ts * 3 or py > viewport.bottom + ts * 3:
                return px, py, False
            spr = self.assets.get_lair_prop(prop_key, scale_mult=scale)
            sh = self._get_contact_shadow(max(14, int(sh_w * ts / 56.0)), max(6, int(sh_h * ts / 56.0)), peak_alpha=145)
            surface.blit(sh, (px - sh.get_width() // 2, py - sh.get_height() // 2 + 2))
            surface.blit(spr, (px - spr.get_width() // 2, py - spr.get_height() + 8))
            return px, py, in_v

        if kind == "queen":
            # Glowing circular threshold archway at (9.5, 13.0) where Long Hallway opens into the Throne Cathedral
            ok_t, in_vt = _is_seen(9.5, 13.0)
            if ok_t:
                ax, ay = self.tile_to_screen(viewport, 9.5, 13.0)
                if in_vt:
                    pulse = 0.78 + 0.22 * math.sin(t * 2.4)
                    local_lights.append((ax, ay, ts * 2.6, (214, 72, 78), int(48 * pulse)))

            # Towering Obsidian, Human Bone & Skull High Throne directly behind Queen Jannbrielle!
            tx_p, ty_p, in_v = _blit_prop("lair_bone_throne", 9.5, 4.45, scale=1.02, sh_w=108, sh_h=28)
            if in_v:
                pulse = 0.80 + 0.20 * math.sin(t * 2.1)
                local_lights.append((tx_p, ty_p - ts, ts * 3.8, (218, 62, 76), int(64 * pulse)))
                if sconce_lights is not None:
                    sconce_lights.append((tx_p, ty_p - ts // 2, ts * 4.6, (226, 94, 88)))

            # Fluted Obsidian Colonnade Pillars recessed cleanly onto solid flanking walls (zero overlap with 5-wide abreast march!)
            pillar_coords = (
                (2.62, 4.4), (16.38, 4.4),
                (2.62, 7.6), (16.38, 7.6),
                (2.62, 10.8), (16.38, 10.8),
                (6.62, 16.0), (12.38, 16.0),
                (6.62, 22.0), (12.38, 22.0),
                (6.62, 28.0), (12.38, 28.0),
            )
            for px_w, py_w in pillar_coords:
                _blit_prop("lair_obsidian_pillar", px_w, py_w, scale=0.96, sh_w=40, sh_h=14)

            # 6 Cathedral Iron Fire Braziers (on blocked_tiles) + 4 Wall-Edge Hallway/Archway Braziers!
            brazier_coords = (
                (5.5, 4.85), (13.5, 4.85),
                (5.5, 7.85), (13.5, 7.85),
                (5.5, 10.85), (13.5, 10.85),
                (6.88, 13.55), (12.12, 13.55),
                (6.88, 25.0), (12.12, 25.0),
            )
            for idx, (bx_w, by_w) in enumerate(brazier_coords):
                bx, by, in_vb = _blit_prop("lair_fire_brazier", bx_w, by_w, scale=1.0, sh_w=34, sh_h=12)
                if in_vb:
                    flick = 0.84 + 0.16 * math.sin(t * 7.2 + idx * 1.9) + 0.06 * math.cos(t * 13.5 + idx)
                    rad_local = ts * (4.2 if idx < 6 else 3.6)
                    rad_sconce = ts * (5.8 if idx < 6 else 4.5)
                    local_lights.append((bx, by - 18, rad_local, (255, 134, 52), int(68 * flick)))
                    if sconce_lights is not None:
                        sconce_lights.append((bx, by - 18, rad_sconce, (255, 148, 72)))

        elif kind == "ash_autokrator":
            # Monumental Northern Crowned Imperial Blast Furnace-Maw behind The Ash Autokrator!
            fx, fy, in_vf = _blit_prop("lair_cinder_furnace", 9.5, 5.15, scale=1.06, sh_w=162, sh_h=34)
            if in_vf:
                flick = 0.84 + 0.16 * math.sin(t * 5.8) + 0.06 * math.cos(t * 11.4)
                local_lights.append((fx, fy - 48, ts * 5.2, (255, 138, 38), int(92 * flick)))
                if sconce_lights is not None:
                    sconce_lights.append((fx, fy - 48, ts * 6.4, (255, 162, 68)))

            # 4 Towering Smoldering Imperial War-Standards (on blocked_tiles) + 2 War-Bridge Banner Standards!
            standard_coords = (
                (4.5, 5.85), (14.5, 5.85),
                (5.5, 10.85), (13.5, 10.85),
                (6.78, 15.2), (12.22, 15.2),
            )
            for idx, (sx_w, sy_w) in enumerate(standard_coords):
                sx_p, sy_p, in_vs = _blit_prop("lair_imperial_standard", sx_w, sy_w, scale=1.02, sh_w=46, sh_h=16)
                if in_vs:
                    pulse = 0.82 + 0.18 * math.sin(t * 4.1 + idx * 1.3)
                    local_lights.append((sx_p, sy_p - 38, ts * 2.8, (238, 112, 34), int(46 * pulse)))

            # 4 Blazing Molten Slag-Cauldrons (on blocked_tiles) casting fierce volcanic amber-gold firelight!
            cauldron_coords = (
                (3.5, 7.85), (15.5, 7.85),
                (6.5, 11.85), (12.5, 11.85),
            )
            for idx, (cx_w, cy_w) in enumerate(cauldron_coords):
                cx_p, cy_p, in_vc = _blit_prop("lair_slag_cauldron", cx_w, cy_w, scale=1.04, sh_w=48, sh_h=18)
                if in_vc:
                    flick = 0.85 + 0.15 * math.sin(t * 6.6 + idx * 2.2)
                    local_lights.append((cx_p, cy_p - 26, ts * 4.4, (255, 152, 42), int(82 * flick)))
                    if sconce_lights is not None:
                        sconce_lights.append((cx_p, cy_p - 26, ts * 5.6, (255, 174, 72)))

        elif kind == "deaf_one":
            # Colossal Northern Gothic Belfry Arch & Cracked Tarnished-Silver Great Bell of Silence!
            bx, by, in_vb = _blit_prop("lair_silence_bell_arch", 9.5, 5.20, scale=1.06, sh_w=160, sh_h=34)
            if in_vb:
                pulse = 0.84 + 0.16 * math.sin(t * 1.5)
                local_lights.append((bx, by - 58, ts * 5.0, (158, 198, 252), int(82 * pulse)))
                if sconce_lights is not None:
                    sconce_lights.append((bx, by - 58, ts * 6.2, (186, 214, 255)))

            # 4 Towering Gothic Cathedral Pipe-Organ Spires framing the East & West Choir Transept Wings!
            organ_coords = (
                (4.5, 5.85), (14.5, 5.85),
                (4.5, 10.85), (14.5, 10.85),
            )
            for idx, (ox_w, oy_w) in enumerate(organ_coords):
                ox_p, oy_p, in_vo = _blit_prop("lair_organ_spire", ox_w, oy_w, scale=1.02, sh_w=54, sh_h=18)
                if in_vo:
                    pulse = 0.86 + 0.14 * math.sin(t * 1.4 + idx * 0.8)
                    local_lights.append((ox_p, oy_p - 52, ts * 3.8, (132, 168, 236), int(58 * pulse)))
                    if sconce_lights is not None:
                        sconce_lights.append((ox_p, oy_p - 52, ts * 4.8, (164, 194, 248)))

            # 4 Ornate Silver Mute-Censers lining the Central Cathedral Nave + 2 Stairway Threshold Censers!
            censer_coords = (
                (6.5, 7.85), (12.5, 7.85),
                (6.5, 11.85), (12.5, 11.85),
                (6.82, 14.8), (12.18, 14.8),
            )
            for idx, (mx_w, my_w) in enumerate(censer_coords):
                mx, my, in_vm = _blit_prop("lair_mute_censer", mx_w, my_w, scale=1.0, sh_w=34, sh_h=12)
                if in_vm:
                    pulse = 0.86 + 0.14 * math.sin(t * 1.9 + idx * 1.1)
                    local_lights.append((mx, my - 46, ts * 3.4, (148, 206, 248), int(64 * pulse)))
                    if sconce_lights is not None:
                        sconce_lights.append((mx, my - 46, ts * 4.4, (176, 222, 255)))

        elif kind == "crimson":
            # Monumental Northern Cyclotrode Rift Conduit Arch behind The Crimson Ghost!
            ax, ay, in_va = _blit_prop("lair_cyclotrode_arch", 9.5, 4.75, scale=1.04, sh_w=156, sh_h=34)
            if in_va:
                pulse = 0.82 + 0.18 * math.sin(t * 3.4)
                local_lights.append((ax, ay - 56, ts * 4.4, (238, 42, 92), int(82 * pulse)))
                if sconce_lights is not None:
                    sconce_lights.append((ax, ay - 56, ts * 5.2, (232, 76, 134)))

            # 6 Brass & Obsidian Wyrd-Arc Pylons (on blocked_tiles) + 2 Wall-Recessed Bridge Pylons!
            pylon_coords = (
                (4.5, 4.85), (14.5, 4.85),
                (3.5, 7.85), (15.5, 7.85),
                (5.5, 10.85), (13.5, 10.85),
                (6.82, 14.7), (12.18, 14.7),
            )
            for idx, (px_w, py_w) in enumerate(pylon_coords):
                px, py, in_vp = _blit_prop("lair_wyrd_pylon", px_w, py_w, scale=1.0, sh_w=44, sh_h=16)
                if in_vp:
                    pulse = 0.80 + 0.20 * math.sin(t * 5.4 + idx * 1.15)
                    local_lights.append((px, py - 74, ts * 3.8, (242, 52, 104), int(72 * pulse)))
                    if sconce_lights is not None:
                        sconce_lights.append((px, py - 74, ts * 4.8, (238, 84, 142)))

    def _draw_boss_lair_post_fx(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        floor: DungeonFloor,
        visible: set[tuple[int, int]],
    ) -> None:
        """Render post-lightmap atmospheric boss-lair VFX (brazier flames, fleeing wisps, silence ripples, lightning arcs)."""
        ts = self.assets.tile_size
        t = self._time
        lvl = int(floor.level)

        if lvl == 20:
            # 1. Flickering emissive flame tongues atop visible cathedral & hallway braziers
            brazier_coords = (
                (5.5, 4.85), (13.5, 4.85),
                (5.5, 7.85), (13.5, 7.85),
                (5.5, 10.85), (13.5, 10.85),
                (6.88, 13.55), (12.12, 13.55),
                (6.88, 25.0), (12.12, 25.0),
            )
            for idx, (bx_w, by_w) in enumerate(brazier_coords):
                btx, bty = int(math.floor(bx_w)), int(math.floor(by_w))
                if not any((btx + dx, bty + dy) in visible for dx in (0, -1, 1) for dy in (0, -1, 1)):
                    continue
                bx, by = self.tile_to_screen(viewport, bx_w, by_w)
                if bx < viewport.left - ts or bx > viewport.right + ts or by < viewport.top - ts or by > viewport.bottom + ts:
                    continue
                flick = 0.80 + 0.20 * math.sin(t * 9.5 + idx * 2.1)
                fh = max(6, int(round(13 * flick)))
                sway = int(round(math.sin(t * 11.0 + idx * 1.7) * 2.5))
                fy = by - int(round(31 * ts / 56.0))
                pygame.draw.polygon(surface, (244, 108, 36), [(bx - 7, fy), (bx + sway, fy - fh), (bx + 7, fy)])
                pygame.draw.polygon(surface, (255, 214, 96), [(bx - 3, fy), (bx + sway // 2, fy - int(fh * 0.7)), (bx + 3, fy)])

            # 2. Hand-painted animated ghostly soul-wisps fleeing south out of the Throne Archway
            wisp_frames = self.assets.get_hallway_wisp_frames()
            for idx_w, ref in enumerate(self._hallway_refugees):
                if ref.get("kind") != "wisp":
                    continue
                phase = float(ref["phase"])
                rx = float(ref["x"]) + math.sin(phase) * 0.28
                ry = float(ref["y"])
                if (int(math.floor(rx)), int(math.floor(ry))) not in visible:
                    continue
                wx, wy = self.tile_to_screen(viewport, rx, ry)
                if wx < viewport.left - ts or wx > viewport.right + ts or wy < viewport.top - ts or wy > viewport.bottom + ts:
                    continue
                fade = max(0.0, min(1.0, min((ry - 12.8) / 2.2, (32.8 - ry) / 2.8)))
                if fade <= 0.05:
                    continue
                # Raiders of the Lost Ark Death Angel morph: serene veiled angel (0) -> morphing (1) -> screaming skull (2) -> back!
                # Sprites are painted natively flying SOUTH (head leading down, ethereal wings/shroud streaming north).
                morph_seq = (0, 0, 1, 2, 2, 1)
                f_idx = morph_seq[int((t * 2.6 + idx_w * 1.7)) % len(morph_seq)] % len(wisp_frames)
                raw_w = wisp_frames[f_idx]
                sway_deg = math.cos(phase) * 9.0
                scale_pulse = 1.06 + 0.08 * math.sin(phase * 1.4)
                rot_w = pygame.transform.rotozoom(raw_w, sway_deg, scale_pulse)
                w_alpha = int(round(224 * fade * (0.86 + 0.14 * math.sin(t * 4.2 + idx_w))))
                if w_alpha < 255:
                    rot_w = rot_w.copy()
                    rot_w.fill((255, 255, 255, max(0, min(255, w_alpha))), special_flags=pygame.BLEND_RGBA_MULT)
                # Soft feathered ethereal Ark-spirit glow (pre-scaled low-intensity concentric rings; zero hard circle!)
                halo_r = max(20, int(round(ts * 0.56)))
                halo_s = pygame.Surface((halo_r * 2, halo_r * 2), pygame.SRCALPHA)
                for frac, a_val in ((1.0, 14), (0.72, 22), (0.46, 28)):
                    rr = max(4, int(round(halo_r * frac)))
                    pygame.draw.circle(halo_s, (132, 214, 244, int(round(a_val * fade))), (halo_r, halo_r), rr)
                bob_y = int(round(math.sin(t * 3.6 + idx_w * 1.7) * 3.0))
                surface.blit(halo_s, (wx - halo_r, wy - halo_r + bob_y))
                surface.blit(rot_w, (wx - rot_w.get_width() // 2, wy - rot_w.get_height() // 2 + bob_y))

        elif lvl == 24:
            # 1. Pulsing molten furnace heat-haze pouring out of the Imperial Blast Furnace-Maw
            if (9, 6) in visible or (9, 5) in visible:
                fx, fy = self.tile_to_screen(viewport, 9.5, 4.45)
                pulse = 0.78 + 0.22 * math.sin(t * 5.2)
                h_rad = max(24, int(round(ts * 1.15)))
                h_surf = pygame.Surface((h_rad * 2, h_rad * 2), pygame.SRCALPHA)
                for frac, col_a in ((1.0, 20), (0.68, 36), (0.40, 48)):
                    rr = max(6, int(round(h_rad * frac)))
                    pygame.draw.circle(h_surf, (255, 138, 34, int(round(col_a * pulse))), (h_rad, h_rad), rr)
                surface.blit(h_surf, (fx - h_rad, fy - int(round(52 * ts / 56.0)) - h_rad))

            # 2. Rising molten amber-gold sparks from all 4 visible Slag-Cauldrons + Furnace
            spark_sources = ((9.5, 4.3), (3.5, 7.6), (15.5, 7.6), (6.5, 11.6), (12.5, 11.6))
            for s_idx, (swx, swy) in enumerate(spark_sources):
                stx, sty = int(math.floor(swx)), int(math.floor(swy))
                if not any((stx + dx, sty + dy) in visible for dx in (0, -1, 1) for dy in (0, -1, 1)):
                    continue
                bsx, bsy = self.tile_to_screen(viewport, swx, swy)
                for pi in range(5):
                    u = (t * 0.62 + s_idx * 0.19 + pi * 0.21) % 1.0
                    sx = bsx + int(round(math.sin(u * 5.2 + pi * 1.7 + s_idx) * 14.0 + u * 8.0))
                    sy = bsy - int(round(24 * ts / 56.0 + u * ts * 1.35))
                    sa = int(round(220 * math.sin(u * math.pi)))
                    if sa > 18 and viewport.collidepoint(sx, sy):
                        col = (255, 224, 116) if pi % 2 == 0 else (255, 138, 38)
                        pygame.draw.circle(surface, col, (sx, sy), 2 if u < 0.55 else 1)

            # 3. Drifting grey-white cinder-ash flakes sweeping across the diamond colosseum
            for ai in range(18):
                au = (t * 0.14 + ai * 0.057) % 1.0
                awx = 2.8 + ((ai * 1.93 + au * 3.8) % 13.4)
                awy = 2.6 + ((ai * 1.37 + au * 9.5) % 10.6)
                if (int(math.floor(awx)), int(math.floor(awy))) not in visible:
                    continue
                ax, ay = self.tile_to_screen(viewport, awx, awy)
                if viewport.collidepoint(ax, ay):
                    aa = int(round(132 * math.sin(au * math.pi)))
                    if aa > 14:
                        ash_s = pygame.Surface((6, 6), pygame.SRCALPHA)
                        pygame.draw.circle(ash_s, (206, 198, 192, aa), (3, 3), 2 if ai % 3 == 0 else 1)
                        surface.blit(ash_s, (ax - 3, ay - 3))

        elif lvl == 25:
            # 1. Slow hypnotic moon-silver sound-canceling ripples radiating from the Great Bell of Silence
            if (9, 6) in visible or (9, 5) in visible:
                px, py = self.tile_to_screen(viewport, 9.5, 5.15)
                for ring_i in range(3):
                    u = (t * 0.22 + ring_i / 3.0) % 1.0
                    a = int(round(88 * math.sin(u * math.pi) * (1.0 - u * 0.38)))
                    if a > 6:
                        rrx = max(14, int(round(ts * (0.9 + u * 4.4))))
                        rry = max(9, int(round(rrx * 0.56)))
                        r_surf = pygame.Surface((rrx * 2 + 4, rry * 2 + 4), pygame.SRCALPHA)
                        pygame.draw.ellipse(r_surf, (176, 212, 255, a), (2, 2, rrx * 2, rry * 2), 2)
                        surface.blit(r_surf, (px - rrx - 2, py - rry - 2))

            # 2. Gentle shimmering moonlit reflection glints across the twin sunken Black-Mirror Transept Basins
            for b_idx, b_cx in enumerate((4.1, 14.9)):
                for gi in range(3):
                    gu = (t * 0.35 + b_idx * 0.41 + gi * 0.33) % 1.0
                    gwx = b_cx + math.sin(gi * 2.1 + b_idx) * 0.9
                    gwy = 6.2 + gi * 1.65 + math.sin(t * 0.8 + gi) * 0.18
                    if (int(math.floor(gwx)), int(math.floor(gwy))) not in visible:
                        continue
                    gx, gy = self.tile_to_screen(viewport, gwx, gwy)
                    ga = int(round(78 * math.sin(gu * math.pi)))
                    if ga > 10 and viewport.collidepoint(gx, gy):
                        gs = pygame.Surface((36, 4), pygame.SRCALPHA)
                        pygame.draw.line(gs, (186, 218, 255, ga), (2, 2), (34, 2), 2)
                        surface.blit(gs, (gx - 18, gy - 2))

            # 3. Drifting pale silver-blue hush-motes falling slowly through the silent cathedral air
            for mi in range(16):
                mu = (t * 0.11 + mi * 0.063) % 1.0
                mwx = 3.2 + ((mi * 2.11) % 12.6) + math.sin(t * 0.9 + mi) * 0.25
                mwy = 3.0 + ((mi * 1.43 + mu * 8.8) % 9.8)
                if (int(math.floor(mwx)), int(math.floor(mwy))) not in visible:
                    continue
                mx, my = self.tile_to_screen(viewport, mwx, mwy)
                ma = int(round(124 * math.sin(mu * math.pi)))
                if ma > 12 and viewport.collidepoint(mx, my):
                    ms = pygame.Surface((6, 6), pygame.SRCALPHA)
                    pygame.draw.circle(ms, (194, 224, 255, ma), (3, 3), 2 if mi % 4 == 0 else 1)
                    surface.blit(ms, (mx - 3, my - 3))

        elif lvl == 26:
            # Live crackling crimson-violet lightning arcs jumping between Wyrd-Arc Pylons and the Cyclotrode Rift Arch!
            if (9, 6) not in visible and (9, 5) not in visible:
                return
            arch_x, arch_y = self.tile_to_screen(viewport, 9.5, 4.75)
            arc_core = (arch_x, arch_y - int(round(68 * ts / 56.0)))
            orb_off = int(round(82 * ts / 56.0))
            p_ul = self.tile_to_screen(viewport, 4.5, 4.85)
            p_ur = self.tile_to_screen(viewport, 14.5, 4.85)
            p_ml = self.tile_to_screen(viewport, 3.5, 7.85)
            p_mr = self.tile_to_screen(viewport, 15.5, 7.85)
            o_ul = (p_ul[0], p_ul[1] - orb_off)
            o_ur = (p_ur[0], p_ur[1] - orb_off)
            o_ml = (p_ml[0], p_ml[1] - orb_off)
            o_mr = (p_mr[0], p_mr[1] - orb_off)

            tick = int(t * 14.0)

            def _bolt(a_pt: tuple[int, int], b_pt: tuple[int, int], rgb: tuple[int, int, int], seed: int, thick: int) -> None:
                brng = random.Random(seed)
                pts = [a_pt]
                for si in range(1, 8):
                    frac = si / 8.0
                    pts.append((
                        int(round(a_pt[0] + (b_pt[0] - a_pt[0]) * frac + brng.uniform(-9.0, 9.0))),
                        int(round(a_pt[1] + (b_pt[1] - a_pt[1]) * frac + brng.uniform(-9.0, 9.0))),
                    ))
                pts.append(b_pt)
                pygame.draw.lines(surface, rgb, False, pts, thick + 1)
                pygame.draw.lines(surface, (255, 224, 242), False, pts, 1)

            if (tick % 7) < 5:
                _bolt(o_ul, arc_core, (242, 58, 122), tick * 31 + 1, 2)
            if ((tick + 3) % 8) < 5:
                _bolt(o_ur, arc_core, (186, 78, 255), tick * 37 + 7, 2)
            if (tick % 11) < 4:
                _bolt(o_ml, o_ul, (240, 52, 108), tick * 19 + 3, 1)
            if ((tick + 5) % 11) < 4:
                _bolt(o_mr, o_ur, (240, 52, 108), tick * 23 + 9, 1)

    def _draw_queen_throne_chamber_decor(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        floor: DungeonFloor,
        visible: set[tuple[int, int]],
        explored: set[tuple[int, int]],
        local_lights: list[tuple[int, int, float, tuple[int, int, int], int]],
    ) -> None:
        """Backward-compatible wrapper forwarding to unified `_draw_boss_lair_decor`."""
        self._draw_boss_lair_decor(surface, viewport, floor, visible, explored, local_lights, None)

    def _draw_automap(self, surface: pygame.Surface, viewport: pygame.Rect, engine: GameEngine) -> int:
        """Render the Tab-toggled smoked-vellum Delver's Survey dungeon automap (disabled in uncharted Pits)."""
        assert engine.floor is not None and engine.player is not None
        floor = engine.floor
        p = engine.player
        font = self._get_font()
        title_font, _ = self._get_automap_fonts()

        if floor.is_pit:
            acfg = PIT_ARCHETYPES.get(floor.pit_archetype)
            accent = acfg["accent_rgb"] if acfg else (205, 165, 110)
            label = f"{acfg['name'].upper()} — NO MAP" if acfg else "UNCHARTED PIT — NO MAP"
            msg = title_font.render(label, True, accent)
            bw = max(218, msg.get_width() + 30)
            box = pygame.Rect(viewport.right - bw - 14, viewport.top + 14, bw, 36)
            sh = pygame.Surface((box.width + 6, box.height + 6), pygame.SRCALPHA)
            pygame.draw.rect(sh, (5, 4, 7, 145), (3, 4, box.width, box.height), border_radius=5)
            surface.blit(sh, (box.x, box.y))
            ov = pygame.Surface(box.size, pygame.SRCALPHA)
            pygame.draw.rect(ov, (44, 36, 28, 236), (0, 0, box.width, box.height), border_radius=4)
            pygame.draw.rect(ov, (18, 13, 10), (0, 0, box.width, box.height), 2, border_radius=4)
            pygame.draw.rect(ov, accent, (2, 2, box.width - 4, box.height - 4), 1, border_radius=3)
            for rx_c, ry_c in ((5, 5), (box.width - 6, 5), (5, box.height - 6), (box.width - 6, box.height - 6)):
                pygame.draw.circle(ov, (196, 158, 92), (rx_c, ry_c), 2)
            surface.blit(ov, box.topleft)
            surface.blit(msg, (box.centerx - msg.get_width() // 2, box.centery - msg.get_height() // 2))
            return box.bottom

        # Crisp compact folio dimensions harmonized with the Fieldenberg parchment map (~200-232px wide,
        # scaling cleanly down to 2px/tile for sprawling 92x92-100x100 Fellowship Sanctums!)
        max_dim = max(floor.width, floor.height)
        cell = 2 if max_dim >= 85 else max(3, min(6, 204 // max_dim))
        mw, mh = floor.width * cell, floor.height * cell
        pad_x = 11
        header_h = 25
        pad_bot = 11
        box_w = mw + pad_x * 2
        box_h = mh + header_h + pad_bot
        box = pygame.Rect(viewport.right - box_w - 14, viewport.top + 14, box_w, box_h)

        # Build concise cartographic title (e.g. "DEPTH 1 • CATACOMBS", "DEPTH 6 • DWARF TUNNELS")
        raw_name = (floor.name or "").split("(")[0].strip()
        for pfx in ("The Fieldenberg ", "The Abandoned ", "The Outer ", "The "):
            if raw_name.startswith(pfx):
                raw_name = raw_name[len(pfx):].strip()
                break
        short_biome = raw_name.upper()
        title_txt = f"DEPTH {floor.level} • {short_biome}" if short_biome else f"DEPTH {floor.level}"
        if title_font.size(title_txt)[0] > box_w - 36 and " " in short_biome:
            title_txt = f"DEPTH {floor.level} • {short_biome.split()[-1]}"
        if title_font.size(title_txt)[0] > box_w - 36:
            title_txt = f"DEPTH {floor.level}"

        # Soft drop shadow + cached dark smoked-vellum folio base
        sh = pygame.Surface((box.width + 8, box.height + 8), pygame.SRCALPHA)
        pygame.draw.rect(sh, (5, 4, 7, 150), (4, 5, box.width, box.height), border_radius=5)
        surface.blit(sh, (box.x, box.y))
        folio = self._get_automap_folio_base(box_w, box_h, pad_x, header_h, mw, mh, title_txt, floor.level)
        surface.blit(folio, box.topleft)

        explored = engine.explored_set()
        visible = engine.visible_tiles
        ox, oy = box.x + pad_x, box.y + header_h

        # 1. Hand-inked architectural stone walls & warm parchment-sandstone explored corridors
        walkable_explored: set[tuple[int, int]] = set()
        for tx, ty in explored:
            if floor.is_walkable(tx, ty):
                walkable_explored.add((tx, ty))

        # Collect bordering rock faces around explored corridors for Dyson-style cross-hatch masonry shading
        wall_rim: set[tuple[int, int]] = set()
        for tx, ty in walkable_explored:
            for ddx in (-1, 0, 1):
                for ddy in (-1, 0, 1):
                    if ddx == 0 and ddy == 0:
                        continue
                    nx, ny = tx + ddx, ty + ddy
                    if 0 <= nx < floor.width and 0 <= ny < floor.height and not floor.is_walkable(nx, ny):
                        wall_rim.add((nx, ny))

        wall_ink = (18, 13, 10)
        wall_fill = (52, 42, 32)
        hatch_col = (84, 69, 50)
        for tx, ty in wall_rim:
            rx_w, ry_w = ox + tx * cell, oy + ty * cell
            pygame.draw.rect(surface, wall_fill, (rx_w, ry_w, cell, cell))
            if cell >= 4:
                if (tx + ty) % 2 == 0:
                    pygame.draw.line(surface, hatch_col, (rx_w + 1, ry_w + cell - 2), (rx_w + cell - 2, ry_w + 1), 1)
                else:
                    pygame.draw.line(surface, hatch_col, (rx_w + 1, ry_w + 1), (rx_w + cell - 2, ry_w + cell - 2), 1)

        # Draw walkable explored floors (torchlit = bright sandstone parchment, memory = weathered muted sepia)
        for tx, ty in walkable_explored:
            rx_f, ry_f = ox + tx * cell, oy + ty * cell
            if (tx, ty) in visible:
                col_f = (204, 184, 142) if ((tx + ty) % 2 == 0) else (194, 174, 134)
            else:
                col_f = (142, 126, 98) if ((tx + ty) % 2 == 0) else (134, 118, 92)
            pygame.draw.rect(surface, col_f, (rx_f, ry_f, cell, cell))
            # Crisp dark-ink architectural wall borders wherever a corridor meets solid rock
            if not floor.is_walkable(tx, ty - 1):
                pygame.draw.line(surface, wall_ink, (rx_f, ry_f), (rx_f + cell - 1, ry_f), 1)
            if not floor.is_walkable(tx, ty + 1):
                pygame.draw.line(surface, wall_ink, (rx_f, ry_f + cell - 1), (rx_f + cell - 1, ry_f + cell - 1), 1)
            if not floor.is_walkable(tx - 1, ty):
                pygame.draw.line(surface, wall_ink, (rx_f, ry_f), (rx_f, ry_f + cell - 1), 1)
            if not floor.is_walkable(tx + 1, ty):
                pygame.draw.line(surface, wall_ink, (rx_f + cell - 1, ry_f), (rx_f + cell - 1, ry_f + cell - 1), 1)

        # 2. Hand-inked cartographic symbols for explored/visible non-hidden landmarks
        discovered_map = set(p.discovered_interactives)
        pit_pfx = "pit " if floor.is_pit else ""

        def _draw_mini_stairs(tx_s: int, ty_s: int, fill_col: tuple[int, int, int], *, bright: bool = False) -> None:
            sx_s, sy_s = ox + tx_s * cell, oy + ty_s * cell
            pad_s = 1 if bright else 0
            r_s = pygame.Rect(sx_s - pad_s, sy_s - pad_s, cell + pad_s * 2, cell + pad_s * 2)
            pygame.draw.rect(surface, fill_col, r_s)
            pygame.draw.rect(surface, (24, 16, 10), r_s, 1)
            # Crisp horizontal stair-tread ink lines
            if r_s.height >= 5:
                pygame.draw.line(surface, (42, 26, 14), (r_s.left + 1, r_s.top + r_s.height // 2), (r_s.right - 2, r_s.top + r_s.height // 2), 1)

        # Fountains, unopened chests/safes/cubes, altars, forges, obelisks, mirrors, wells, thrones
        for lkey, (lx, ly) in floor.landmarks.items():
            if (lx, ly) not in explored:
                continue
            lcx = ox + lx * cell + cell // 2
            lcy = oy + ly * cell + cell // 2
            if lkey == "fountain":
                is_dry = f"level {floor.level} {pit_pfx}fountain" in discovered_map
                fcol = (116, 108, 96) if is_dry else (66, 174, 224)
                pygame.draw.circle(surface, fcol, (lcx, lcy), max(2, cell // 2))
                pygame.draw.circle(surface, (26, 20, 14), (lcx, lcy), max(2, cell // 2), 1)
            elif lkey in ("treasure_chest", "iron_safe") and f"level {floor.level} {pit_pfx}{lkey.replace('_', ' ')}" not in discovered_map:
                pygame.draw.rect(surface, (224, 180, 74), (ox + lx * cell, oy + ly * cell, cell, cell))
                pygame.draw.rect(surface, (36, 22, 12), (ox + lx * cell, oy + ly * cell, cell, cell), 1)
            elif lkey in ("quantum_treasure_chest", "quantum_cube") and f"level {floor.level} {pit_pfx}{lkey.replace('_', ' ')}" not in discovered_map:
                pygame.draw.rect(surface, (186, 120, 248), (ox + lx * cell, oy + ly * cell, cell, cell))
                pygame.draw.rect(surface, (36, 18, 52), (ox + lx * cell, oy + ly * cell, cell, cell), 1)
            elif lkey in ("altar", "runic_forge", "scrying_obelisk", "black_mirror", "wishing_well", "throne"):
                if f"level {floor.level} {pit_pfx}{lkey.replace('_', ' ')}" not in discovered_map:
                    scol = (194, 72, 68) if lkey == "altar" else ((232, 146, 56) if lkey == "runic_forge" else (164, 148, 212))
                    pygame.draw.circle(surface, scol, (lcx, lcy), max(2, cell // 2))
                    pygame.draw.circle(surface, (26, 18, 14), (lcx, lcy), max(2, cell // 2), 1)

        # Dropped chests & abandoned satchels on the floor
        for d_pos in engine.dropped_chests_on_floor():
            if d_pos in explored:
                pygame.draw.rect(surface, (232, 188, 84), (ox + d_pos[0] * cell, oy + d_pos[1] * cell, cell, cell))
        for s_pos in engine.floor_satchels_on_floor():
            if s_pos in explored:
                scx = ox + s_pos[0] * cell + cell // 2
                scy = oy + s_pos[1] * cell + cell // 2
                pygame.draw.circle(surface, (218, 168, 86), (scx, scy), max(2, cell // 2))
                pygame.draw.circle(surface, (38, 24, 12), (scx, scy), max(2, cell // 2), 1)

        # Staircase (antique gold), rare town_staircase (sunburst gold), exit (sapphire/pulsing beacon), revealed teleporter
        exit_cleared = engine.is_exit_cleared(floor.level)
        if "staircase" in floor.landmarks and floor.landmarks["staircase"] in explored:
            sx, sy = floor.landmarks["staircase"]
            _draw_mini_stairs(sx, sy, (216, 174, 78))
        if "town_staircase" in floor.landmarks and floor.landmarks["town_staircase"] in explored:
            ux, uy = floor.landmarks["town_staircase"]
            _draw_mini_stairs(ux, uy, (255, 224, 108), bright=True)
        if "teleporter" in floor.landmarks and f"level {floor.level} teleporter" in discovered_map:
            tpx, tpy = floor.landmarks["teleporter"]
            if (tpx, tpy) in explored:
                tcx = ox + tpx * cell + cell // 2
                tcy = oy + tpy * cell + cell // 2
                pygame.draw.circle(surface, (192, 118, 255), (tcx, tcy), max(3, cell // 2 + 1), 1)
                pygame.draw.circle(surface, (158, 92, 240), (tcx, tcy), max(2, cell // 2))
        if "exit" in floor.landmarks and (exit_cleared or floor.landmarks["exit"] in explored):
            ex, ey = floor.landmarks["exit"]
            ecx = ox + ex * cell + cell // 2
            ecy = oy + ey * cell + cell // 2
            if exit_cleared:
                # Pulsing sapphire-gold diamond beacon so the player can always navigate back to the unsealed exit!
                pulse = 0.5 + 0.5 * math.sin(self._time * 4.5)
                ring_r = max(cell + 1, int(round(cell + 2 + pulse * 2)))
                ring_col = (int(95 + 145 * pulse), int(225 + 25 * pulse), 255)
                pygame.draw.circle(surface, ring_col, (ecx, ecy), ring_r, 1)
                d_r = max(3, cell // 2 + 1)
                diamond = [(ecx, ecy - d_r), (ecx + d_r, ecy), (ecx, ecy + d_r), (ecx - d_r, ecy)]
                pygame.draw.polygon(surface, (110, 245, 255), diamond)
                pygame.draw.polygon(surface, (245, 215, 115), diamond, 1)
            else:
                _draw_mini_stairs(ex, ey, (105, 220, 235))

        # 3. Live directional Crimson-and-Gold Cartographer's Hero Pin (matching Fieldenberg's map!)
        # Use interpolated visual_x/y during smooth walking, but snap to logical (p.x, p.y) on floor entry/teleports.
        if abs(self.visual_x - p.x) <= 2.5 and abs(self.visual_y - p.y) <= 2.5:
            hero_vx, hero_vy = self.visual_x, self.visual_y
        else:
            hero_vx, hero_vy = float(p.x), float(p.y)
        hcx = ox + int(round((hero_vx + 0.5) * cell))
        hcy = oy + int(round((hero_vy + 0.5) * cell))
        hpulse = 0.5 + 0.5 * math.sin(self._time * 5.8)
        halo_r = max(5, int(round(5.0 + hpulse * 2.0)))
        halo_s = pygame.Surface((halo_r * 2 + 4, halo_r * 2 + 4), pygame.SRCALPHA)
        hc = halo_r + 2
        pygame.draw.circle(halo_s, (214, 52, 44, int(58 + 44 * (1.0 - hpulse))), (hc, hc), halo_r)
        pygame.draw.circle(halo_s, (238, 196, 112, int(175 - 55 * hpulse)), (hc, hc), halo_r, 1)
        surface.blit(halo_s, (hcx - hc, hcy - hc))

        dir_vecs = {
            "n": (0.0, -1.0), "ne": (0.707, -0.707), "e": (1.0, 0.0), "se": (0.707, 0.707),
            "s": (0.0, 1.0), "sw": (-0.707, 0.707), "w": (-1.0, 0.0), "nw": (-0.707, -0.707),
        }
        ux, uy = dir_vecs.get(self.facing_dir, (0.0, 1.0))
        px_v, py_v = -uy, ux
        tip = (hcx + int(round(ux * 5.2)), hcy + int(round(uy * 5.2)))
        left_w = (hcx - int(round(ux * 3.0 - px_v * 3.2)), hcy - int(round(uy * 3.0 - py_v * 3.2)))
        right_w = (hcx - int(round(ux * 3.0 + px_v * 3.2)), hcy - int(round(uy * 3.0 + py_v * 3.2)))
        notch = (hcx - int(round(ux * 1.3)), hcy - int(round(uy * 1.3)))
        arrow_pts = [tip, left_w, notch, right_w]
        pygame.draw.polygon(surface, (22, 12, 10), [(x + 1, y + 1) for x, y in arrow_pts])
        pygame.draw.polygon(surface, (224, 48, 44), arrow_pts)
        pygame.draw.polygon(surface, (36, 16, 12), arrow_pts, 1)
        pygame.draw.circle(surface, (254, 228, 148), (hcx, hcy), 1)

        if exit_cleared and "exit" in floor.landmarks:
            lbl_txt = f"EXIT TO DEPTH {floor.level + 1} OPEN"
            lbl = title_font.render(lbl_txt, True, (186, 236, 246))
            lbl_sh = title_font.render(lbl_txt, True, (14, 16, 18))
            badge_w = max(box.width, lbl.get_width() + 36)
            badge_r = pygame.Rect(box.right - badge_w, box.bottom + 5, badge_w, 24)
            sh_b = pygame.Surface((badge_r.width + 6, badge_r.height + 6), pygame.SRCALPHA)
            pygame.draw.rect(sh_b, (5, 4, 7, 135), (3, 3, badge_r.width, badge_r.height), border_radius=4)
            surface.blit(sh_b, badge_r.topleft)
            ov_b = pygame.Surface(badge_r.size, pygame.SRCALPHA)
            pygame.draw.rect(ov_b, (34, 38, 42, 236), (0, 0, badge_r.width, badge_r.height), border_radius=4)
            pygame.draw.rect(ov_b, (18, 13, 10), (0, 0, badge_r.width, badge_r.height), 2, border_radius=4)
            pygame.draw.rect(ov_b, (118, 102, 84), (2, 2, badge_r.width - 4, badge_r.height - 4), 1, border_radius=3)
            for rx_b, ry_b in ((5, 5), (badge_r.width - 6, 5), (5, badge_r.height - 6), (badge_r.width - 6, badge_r.height - 6)):
                pygame.draw.circle(ov_b, (156, 136, 108), (rx_b, ry_b), 1)
            surface.blit(ov_b, badge_r.topleft)
            # Centered diamond + serif text inside the cartouche ribbon
            total_w = 14 + lbl.get_width()
            start_x = badge_r.centerx - total_w // 2
            dx, dy = start_x + 4, badge_r.centery
            pygame.draw.polygon(surface, (110, 245, 255), [(dx, dy - 4), (dx + 4, dy), (dx, dy + 4), (dx - 4, dy)])
            pygame.draw.polygon(surface, (192, 168, 132), [(dx, dy - 4), (dx + 4, dy), (dx, dy + 4), (dx - 4, dy)], 1)
            surface.blit(lbl_sh, (start_x + 15, badge_r.centery - lbl.get_height() // 2 + 1))
            surface.blit(lbl, (start_x + 14, badge_r.centery - lbl.get_height() // 2))
            return badge_r.bottom
        return box.bottom

    def _draw_pursuit_indicator(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        top_y: int,
    ) -> None:
        """Draw the Telengard-inspired pulsing crimson stalking sigil when being tracked."""
        assert engine.pursuer is not None and engine.player is not None
        font = self._get_font()
        px_m, py_m = engine.pursuer["pos"]
        dist = abs(px_m - engine.player.x) + abs(py_m - engine.player.y)
        req = int(engine.pursuer["required_steps"])
        fled = min(req, int(engine.pursuer["steps_fled"]))

        pulse_speed = 7.5 if dist <= 2 else 4.2
        pulse = 0.55 + 0.45 * math.sin(self._time * pulse_speed)
        crimson = (int(180 + 68 * pulse), int(42 + 24 * pulse), int(48 + 22 * pulse))

        bw, bh = 186, 52
        box = pygame.Rect(viewport.right - bw - 14, top_y, bw, bh)
        ov = pygame.Surface(box.size, pygame.SRCALPHA)
        ov.fill((26, 10, 14, 228))
        surface.blit(ov, box.topleft)
        pygame.draw.rect(surface, crimson, box, 2, border_radius=4)
        pygame.draw.rect(surface, (118, 102, 84), box.inflate(-5, -5), 1, border_radius=2)

        # Pulsing crimson Telengard stalker circle + inner glowing eye slit
        cx, cy = box.x + 24, box.centery
        pygame.draw.circle(surface, (70, 18, 24), (cx, cy), 14)
        pygame.draw.circle(surface, crimson, (cx, cy), 14, 2)
        pygame.draw.ellipse(surface, crimson, (cx - 8, cy - 4, 16, 8), 2)
        pygame.draw.circle(surface, (255, 190, 160), (cx, cy), 2)

        lbl = font.render("TRACKED!", True, crimson)
        surface.blit(lbl, (box.x + 48, box.y + 7))

        # Shake-off progress pips (1 pip for dregs, 2 for hunters, 3 for wise stalkers)
        sub_txt = "Close!" if dist <= 2 else "Retreat:"
        sub = font.render(sub_txt, True, (210, 188, 178))
        surface.blit(sub, (box.x + 48, box.y + 27))
        pip_x = box.x + 48 + sub.get_width() + 10
        for i in range(req):
            filled = i < fled
            pygame.draw.circle(surface, (206, 184, 146) if filled else (46, 32, 38), (pip_x + i * 14, box.y + 36), 4)
            pygame.draw.circle(surface, (164, 144, 114), (pip_x + i * 14, box.y + 36), 4, 1)

    def _draw_shattered_altar_rubble(
        self,
        surface: pygame.Surface,
        sx: int,
        sy: int,
        *,
        seed: int = 0,
    ) -> None:
        """Render low grimdark shattered obsidian/limestone altar rubble left on the flagstones."""
        ts = self.ts
        layer = pygame.Surface((ts, ts), pygame.SRCALPHA)
        cx, cy = ts // 2, int(ts * 0.58)
        # Faint weathered scorch / old blood stain beneath the broken stones
        pygame.draw.ellipse(layer, (34, 14, 16, 86), (cx - int(ts * 0.31), cy - 9, int(ts * 0.62), 18))
        pygame.draw.ellipse(layer, (18, 12, 14, 72), (cx - int(ts * 0.22), cy - 6, int(ts * 0.44), 12))

        flip = -1 if (seed % 2 == 1) else 1
        slabs = (
            # (dx, dy, pts_rel, base_col, edge_col)
            (-11 * flip, -3, [(-7, 2), (-2, -5), (6, -3), (7, 4), (-4, 6)], (48, 46, 52), (96, 92, 102)),
            (10 * flip, -1, [(-6, -2), (3, -5), (9, 1), (5, 6), (-5, 4)], (42, 40, 46), (88, 84, 94)),
            (-2 * flip, 6, [(-8, -2), (1, -4), (8, 0), (4, 5), (-6, 4)], (54, 50, 56), (104, 98, 108)),
            (14 * flip, 7, [(-4, -2), (3, -3), (5, 2), (-2, 4)], (38, 36, 42), (78, 74, 84)),
            (-15 * flip, 5, [(-4, -1), (2, -3), (5, 2), (-1, 3)], (44, 42, 48), (84, 80, 90)),
        )
        for dx, dy, rel_pts, bcol, ecol in slabs:
            sh_pts = [(cx + dx + px + 1, cy + dy + py + 2) for px, py in rel_pts]
            pygame.draw.polygon(layer, (6, 5, 8, 132), sh_pts)
            pts = [(cx + dx + px, cy + dy + py) for px, py in rel_pts]
            pygame.draw.polygon(layer, (*bcol, 240), pts)
            pygame.draw.lines(layer, (*ecol, 215), False, pts[:3], 1)
            pygame.draw.polygon(layer, (22, 20, 26, 220), pts, 1)

        # Tiny scattered stone chips
        for ci, (cdx, cdy) in enumerate(((-18, -2), (18, 2), (-7, 13), (9, -9), (3, 12), (-12, -8))):
            px = cx + cdx * flip
            py = cy + cdy
            pygame.draw.circle(layer, (76, 72, 80, 185), (px, py), 1 if ci % 2 else 2)

        surface.blit(layer, (sx, sy))

    def _draw_fountain_detail(
        self,
        surface: pygame.Surface,
        sx: int,
        sy: int,
        *,
        is_dry: bool,
        phase_seed: float = 0.0,
    ) -> None:
        """Overlay active shimmering basin water ripples or parched mineral-salt streaks on fountains."""
        ts = self.ts
        layer = pygame.Surface((ts, ts), pygame.SRCALPHA)
        cx = ts // 2
        cy = int(ts * 0.44)
        if is_dry:
            # Parched shadowed basin interior + faint pale chalk/mineral salt streaks (zero water)
            pygame.draw.ellipse(layer, (14, 12, 12, 118), (cx - 12, cy - 4, 24, 9))
            for ox, oy, w_s in ((-9, 2, 7), (-1, 4, 8), (5, 1, 6)):
                pygame.draw.line(layer, (168, 162, 150, 74), (cx + ox, cy + oy), (cx + ox + w_s, cy + oy + 1), 1)
            surface.blit(layer, (sx, sy))
            return

        # Active fountain: gentle expanding cool-silver water ripples + tiny falling water glints
        for ri in range(2):
            u = (self._time * 0.62 + phase_seed + ri * 0.5) % 1.0
            rx = max(3, int(round(3 + u * 11.0)))
            ry = max(2, int(round(rx * 0.42)))
            a = int(round(92 * (1.0 - u) ** 1.25))
            if a > 6:
                pygame.draw.ellipse(layer, (164, 214, 232, a), (cx - rx, cy - ry, rx * 2, ry * 2), 1)
        # Subtle shimmering water highlight center
        glint = 0.55 + 0.45 * math.sin(self._time * 3.8 + phase_seed)
        pygame.draw.ellipse(layer, (186, 228, 242, int(round(42 * glint))), (cx - 7, cy - 2, 14, 5))
        # 2 fine falling droplets cascading into the basin
        for di in range(2):
            du = (self._time * 1.45 + phase_seed * 1.3 + di * 0.52) % 1.0
            dx_d = cx + (-3 if di == 0 else 3)
            dy_d = int(round(cy - 12 + du * 12.0))
            da = int(round(170 * math.sin(du * math.pi)))
            if da > 10:
                pygame.draw.line(layer, (206, 238, 248, da), (dx_d, dy_d - 2), (dx_d, dy_d), 1)
        surface.blit(layer, (sx, sy))

    def _draw_wyrd_specular_sweep(
        self,
        surface: pygame.Surface,
        prop_surf: pygame.Surface,
        sx: int,
        sy: int,
        lkey: str,
        *,
        phase_seed: float = 0.0,
    ) -> None:
        """Render a periodic eerie diagonal specular reflection sweep clipped strictly to the prop silhouette."""
        period = 4.6
        sweep_dur = 0.96
        local_t = (self._time + phase_seed) % period
        if local_t >= sweep_dur:
            return
        u = local_t / sweep_dur
        env = math.sin(u * math.pi)
        alpha = int(round(78 * env))
        if alpha <= 4:
            return

        pw, ph = prop_surf.get_size()
        sheen = pygame.Surface((pw, ph), pygame.SRCALPHA)
        col = (212, 186, 248, alpha) if lkey == "black_mirror" else (168, 236, 242, alpha)
        x_pos = int(round(-ph * 0.45 + u * (pw + ph * 0.90)))
        pts = [
            (x_pos, 0),
            (x_pos + 9, 0),
            (x_pos - int(ph * 0.36) + 9, ph),
            (x_pos - int(ph * 0.36), ph),
        ]
        pygame.draw.polygon(sheen, col, pts)
        # Clip cleanly against the prop's own alpha channel so sheen never bleeds onto the floor
        mask_surf = prop_surf.copy()
        mask_surf.fill((255, 255, 255, 255), special_flags=pygame.BLEND_RGBA_MAX)
        sheen.blit(mask_surf, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        surface.blit(sheen, (sx, sy))

    def _draw_runic_forge_embers(
        self,
        surface: pygame.Surface,
        sx: int,
        sy: int,
        *,
        phase_seed: float = 0.0,
    ) -> None:
        """Draw a low pulsing coal ember bed and slow rising sparks on a dungeon Runic Forge."""
        ts = self.ts
        layer = pygame.Surface((ts, ts), pygame.SRCALPHA)
        cx = ts // 2
        ey = int(ts * 0.62)
        pulse = 0.62 + 0.38 * math.sin(self._time * 3.4 + phase_seed)
        pygame.draw.ellipse(layer, (238, 102, 26, int(round(74 * pulse))), (cx - 12, ey - 4, 24, 9))
        pygame.draw.ellipse(layer, (255, 184, 72, int(round(92 * pulse))), (cx - 7, ey - 2, 14, 5))

        for si in range(3):
            u = (self._time * 0.58 + phase_seed * 0.9 + si * 0.34) % 1.0
            sa = int(round(188 * math.sin(u * math.pi)))
            if sa <= 8:
                continue
            sx_p = cx + int(round(math.sin(u * 5.2 + si * 2.1 + phase_seed) * 6.5))
            sy_p = ey - 3 - int(round(u * 22.0))
            scol = (255, 214, 114, sa) if si == 0 else (246, 134, 46, sa)
            pygame.draw.circle(layer, scol, (sx_p, sy_p), 1)

        surface.blit(layer, (sx, sy))

    def _draw_crimson_vanish_fx(
        self,
        surface: pygame.Surface,
        sx: int,
        sy: int,
        fx: dict[str, Any],
        *,
        flip_x: bool = False,
    ) -> None:
        """Render the Crimson Ghost's 1946 Cyclotrode static-scanline dematerialization on a dungeon tile."""
        age = max(0.0, float(fx.get("age", 0.0)))
        dur = max(0.35, float(fx.get("duration", 1.15)))
        if age >= dur:
            return
        u = max(0.0, min(1.0, age / dur))
        ts = self.ts

        spr = self.assets.get_monster_sprite("CrimsonGhost")
        if flip_x:
            spr = pygame.transform.flip(spr, True, False)
        sw, sh = spr.get_size()
        foot_cx = sx + ts // 2
        foot_y = sy + ts - 4

        # 1. Expanding crimson Cyclotrode ozone ring & floor flash on the flagstones
        ring_env = math.sin(min(1.0, u * 1.05) * math.pi)
        if ring_env > 0.02:
            rx = max(12, int(round(ts * (0.34 + 0.56 * u))))
            ry = max(6, int(round(rx * 0.44)))
            ring_surf = pygame.Surface((rx * 2 + 12, ry * 2 + 12), pygame.SRCALPHA)
            rcx, rcy = rx + 6, ry + 6
            pygame.draw.ellipse(
                ring_surf,
                (198, 28, 44, int(115 * ring_env)),
                (rcx - rx, rcy - ry, rx * 2, ry * 2),
            )
            pygame.draw.ellipse(
                ring_surf,
                (255, 118, 128, int(225 * ring_env)),
                (rcx - rx, rcy - ry, rx * 2, ry * 2),
                2,
            )
            surface.blit(ring_surf, (foot_cx - rcx, foot_y - rcy))

        # 2. Horizontal crimson-static scanline tear dissolving the towering figure upward
        fade = max(0.0, (1.0 - u) ** 1.25)
        if fade > 0.03:
            rise = int(round(u * 26.0))
            bands = 14
            band_h = max(1, sh // bands)
            base_x = foot_cx - sw // 2
            base_y = foot_y - sh - rise
            for bi in range(bands):
                by = bi * band_h
                bh = (sh - by) if bi == bands - 1 else band_h
                if bh <= 0:
                    continue
                # Dissolve bottom bands slightly earlier, jitter alternating slices horizontally like vacuum-tube static
                band_u = max(0.0, min(1.0, u * 1.18 - (bands - 1 - bi) * 0.02))
                band_alpha = int(round(255 * max(0.0, (1.0 - band_u) ** 1.35)))
                if band_alpha <= 8:
                    continue
                jitter = int(round(math.sin(age * 46.0 + bi * 2.15) * (4.0 + 18.0 * u)))
                slice_surf = spr.subsurface(pygame.Rect(0, by, sw, bh)).copy()
                # Wash slice toward glowing crimson-rose static as u rises
                red_tint = int(min(180, 55 + 150 * u))
                slice_surf.fill((red_tint, 14, 24, 0), special_flags=pygame.BLEND_RGBA_ADD)
                slice_surf.set_alpha(band_alpha)
                surface.blit(slice_surf, (base_x + jitter, base_y + by))

            # Crisp horizontal ruby/white static scan-bars flashing across the silhouette
            for si in range(6):
                sy_off = int(((si * 0.17 + age * 1.9) % 1.0) * sh)
                bar_w = int(sw * (0.45 + 0.55 * ((si * 37) % 10) / 10.0) * (1.0 - 0.35 * u))
                bx_off = int(math.sin(age * 52.0 + si * 3.1) * (10 + 14 * u))
                bar_a = int(round(220 * fade))
                bar = pygame.Surface((max(8, bar_w), 2), pygame.SRCALPHA)
                bar.fill((255, 192, 198, bar_a) if si % 2 == 0 else (238, 42, 62, bar_a))
                surface.blit(bar, (foot_cx - bar.get_width() // 2 + bx_off, base_y + sy_off))

        # 3. Rising crimson ozone sparks
        for pi in range(10):
            ang = pi * 0.628 + u * 2.2
            rad = (6.0 + 24.0 * u) * (0.6 + 0.4 * (pi % 3) / 2.0)
            px_s = int(round(foot_cx + math.cos(ang) * rad))
            py_s = int(round(foot_y - 10 - u * (38.0 + (pi % 4) * 14.0)))
            sa = int(round(230 * max(0.0, 1.0 - u)))
            if sa > 12:
                sp = pygame.Surface((6, 6), pygame.SRCALPHA)
                pygame.draw.circle(sp, (255, 92, 108, sa), (3, 3), 2 if pi % 2 == 0 else 1)
                surface.blit(sp, (px_s - 3, py_s - 3))

    def _draw_exit_unseal_fx(
        self,
        surface: pygame.Surface,
        sx: int,
        sy: int,
        fx: dict[str, Any],
    ) -> None:
        """Animate iron bars/chains dropping away with a pale Wyrd-cyan & gold light bloom over the unsealed exit."""
        age = max(0.0, float(fx.get("age", 0.0)))
        dur = max(0.35, float(fx.get("duration", 1.10)))
        if age >= dur:
            return
        u = max(0.0, min(1.0, age / dur))
        ts = self.ts
        pad = 18
        layer = pygame.Surface((ts + pad * 2, ts + pad * 2), pygame.SRCALPHA)
        cx = pad + ts // 2
        cy = pad + ts // 2

        # Pale Wyrd-cyan & antique-gold light bloom from the newly unsealed archway
        bloom_env = math.sin(min(1.0, u * 1.08) * math.pi)
        if bloom_env > 0.02:
            max_r = int(round(ts * (0.42 + 0.34 * u)))
            for ring_i in range(5, 0, -1):
                rf = ring_i / 5.0
                r = max(4, int(round(max_r * rf)))
                a = int(round((28.0 * ((1.0 - rf) ** 1.3) + 6.0) * bloom_env))
                col = (146, 224, 236, a) if ring_i >= 3 else (248, 210, 120, min(220, int(a * 1.35)))
                pygame.draw.circle(layer, col, (cx, cy), r)

        # Broken dark-iron bars & chain fragments falling away under gravity
        bar_alpha = int(round(235 * (1.0 if u < 0.52 else max(0.0, (1.0 - u) / 0.48))))
        if bar_alpha > 8:
            drop = 26.0 * (u ** 1.85)
            pieces = (
                (-11, -9, -10.0, -0.45, 11),
                (9, -10, 11.0, 0.52, 11),
                (-6, 1, -13.0, -0.68, 9),
                (7, 2, 12.0, 0.62, 9),
            )
            for ox, oy, vx, rot_rate, length in pieces:
                px = cx + ox + vx * u
                py = cy + oy + drop
                ang = rot_rate * u * 2.2
                dx = math.cos(ang) * (length * 0.5)
                dy = math.sin(ang) * (length * 0.5)
                p0 = (int(round(px - dx)), int(round(py - dy)))
                p1 = (int(round(px + dx)), int(round(py + dy)))
                pygame.draw.line(layer, (34, 36, 42, bar_alpha), p0, p1, 4)
                pygame.draw.line(layer, (148, 158, 172, min(255, bar_alpha)), p0, p1, 1)

        # Crisp snapping steel & Wyrd sparks during the initial break (u < 0.55)
        if u < 0.55:
            su = u / 0.55
            sa = int(round(220 * (1.0 - su)))
            for si in range(6):
                ang = (si / 6.0) * math.tau + 0.35
                dist = (6.0 + 18.0 * su) * (0.8 + 0.25 * (si % 2))
                spx = cx + int(round(math.cos(ang) * dist))
                spy = cy + int(round(math.sin(ang) * dist + 6.0 * su * su))
                scol = (176, 238, 246, sa) if si % 2 == 0 else (255, 224, 140, sa)
                pygame.draw.circle(layer, scol, (spx, spy), 2 if su < 0.4 else 1)

        surface.blit(layer, (sx - pad, sy - pad))

    def _draw_biome_atmosphere(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        biome_id: str,
        floor: Any,
        visible: set[tuple[int, int]],
    ) -> None:
        """Render ultra-subtle, biome-tuned micro-atmosphere clipped to the dungeon viewport."""
        vw, vh = max(1, viewport.width), max(1, viewport.height)
        atmo = pygame.Surface((vw, vh), pygame.SRCALPHA)
        t = self._time

        if biome_id == "pit" or getattr(floor, "is_pit", False):
            # Pits: slow rising pale sickly-sage spore & vapor motes (zero flat geometric ovals)
            for idx, (ux, uy, vx, _vy, ph, sb) in enumerate(self._biome_motes[:18]):
                fx = int((ux * vw + math.sin(t * 0.45 + ph) * 20.0 + t * (vx * 0.35)) % vw)
                fy = int((uy * vh - t * (5.5 + sb * 1.4)) % vh)
                pulse = 0.60 + 0.40 * math.sin(t * 0.9 + ph)
                alpha = max(0, min(255, int(round((18 + sb * 5) * pulse))))
                pygame.draw.circle(atmo, (148, 182, 128, alpha), (fx, fy), 2 if (sb == 3 and pulse > 0.80) else 1)
        elif biome_id == "dwarf_tunnels":
            # Dwarven Tunnels: drifting pale forge ash + rare rising warm ember flecks
            for idx, (ux, uy, vx, _vy, ph, sb) in enumerate(self._biome_motes[:22]):
                is_ember = idx >= 17
                if is_ember:
                    fx = int((ux * vw + math.sin(t * 1.1 + ph) * 16.0) % vw)
                    fy = int((uy * vh - t * (9.5 + sb * 2.2)) % vh)
                    pulse = 0.55 + 0.45 * math.sin(t * 3.2 + ph)
                    alpha = max(0, min(255, int(round(56 * pulse))))
                    pygame.draw.circle(atmo, (246, 146, 62, alpha), (fx, fy), 1)
                else:
                    fx = int((ux * vw + t * (4.5 + abs(vx) * 0.3) + math.sin(t * 0.6 + ph) * 10.0) % vw)
                    fy = int((uy * vh + t * (6.0 + sb * 1.6)) % vh)
                    pulse = 0.70 + 0.30 * math.sin(t * 0.9 + ph)
                    alpha = max(0, min(255, int(round((18 + sb * 5) * pulse))))
                    pygame.draw.circle(atmo, (172, 158, 150, alpha), (fx, fy), 1)
        elif biome_id == "deep_realms":
            # Deep Realms (Depth 11-15): cool limestone condensation mist motes + faint Wyrd specks
            for idx, (ux, uy, vx, vy, ph, sb) in enumerate(self._biome_motes[:20]):
                is_wyrd = idx >= 15
                fx = int((ux * vw + math.sin(t * 0.7 + ph) * 14.0 + t * (vx * 0.25)) % vw)
                fy = int((uy * vh + t * (-5.5 if is_wyrd else (3.5 + abs(vy) * 0.2))) % vh)
                pulse = 0.55 + 0.45 * math.sin(t * (1.8 if is_wyrd else 1.0) + ph)
                if is_wyrd:
                    alpha = max(0, min(255, int(round(44 * pulse))))
                    pygame.draw.circle(atmo, (186, 152, 232, alpha), (fx, fy), 1)
                else:
                    alpha = max(0, min(255, int(round((16 + sb * 5) * pulse))))
                    pygame.draw.circle(atmo, (164, 208, 206, alpha), (fx, fy), 1)
        elif biome_id in ("granite_sanctums", "long_hallway") or getattr(floor, "level", 1) >= 16:
            # Granite Sanctums & Long Hallway: faint silver-violet & pale-rose Wyrd motes rising in stillness
            for idx, (ux, uy, _vx, _vy, ph, sb) in enumerate(self._biome_motes[:18]):
                fx = int((ux * vw + math.sin(t * 0.65 + ph) * 12.0) % vw)
                fy = int((uy * vh - t * (4.8 + sb * 1.5)) % vh)
                pulse = 0.52 + 0.48 * math.sin(t * 1.7 + ph)
                alpha = max(0, min(255, int(round((22 + sb * 7) * pulse))))
                col = (196, 154, 240, alpha) if idx % 3 != 0 else (228, 178, 196, alpha)
                pygame.draw.circle(atmo, col, (fx, fy), 2 if (sb == 3 and pulse > 0.82) else 1)
        else:
            # Catacombs (Depth 1-5): warm torchlit dust motes drifting softly in the dark
            for ux, uy, vx, vy, ph, sb in self._biome_motes[:20]:
                fx = int((ux * vw + t * (vx * 0.32) + math.sin(t * 0.65 + ph) * 11.0) % vw)
                fy = int((uy * vh + t * (vy * 0.25) + math.cos(t * 0.52 + ph) * 7.0) % vh)
                pulse = 0.52 + 0.48 * math.sin(t * 1.15 + ph)
                alpha = max(0, min(255, int(round((16 + sb * 6) * pulse))))
                pygame.draw.circle(atmo, (228, 200, 154, alpha), (fx, fy), 1)

        surface.blit(atmo, viewport.topleft)

    def _draw_floor_drip_ripples(
        self,
        atmo_surface: pygame.Surface,
        viewport: pygame.Rect,
        floor: Any,
        visible: set[tuple[int, int]],
        *,
        color: tuple[int, int, int],
        max_ripples: int = 3,
    ) -> None:
        """Render rare, delicate damp flagstone drip ripples on a few deterministic visible walkable tiles."""
        ts = self.ts
        drawn = 0
        for tx, ty in visible:
            if drawn >= max_ripples:
                break
            # Deterministic sparse tile selection (~1 in 23 floor tiles)
            if ((tx * 73856093) ^ (ty * 19349663)) % 23 != 0:
                continue
            if not floor.is_walkable(tx, ty):
                continue
            phase = ((tx * 13 + ty * 29) % 19) * 0.41
            cycle = (self._time + phase) % 5.4
            if cycle >= 0.85:
                continue
            u = cycle / 0.85
            sx, sy = self.tile_to_screen(viewport, tx, ty)
            lx = sx - viewport.x + ts // 2 + ((tx * 7) % 13) - 6
            ly = sy - viewport.y + ts // 2 + ((ty * 5) % 11) - 5
            if lx < 8 or lx >= viewport.width - 8 or ly < 8 or ly >= viewport.height - 8:
                continue
            rx = max(2, int(round(2 + u * 8.0)))
            ry = max(1, int(round(rx * 0.45)))
            a = int(round(58 * (1.0 - u) ** 1.3))
            if a > 5:
                pygame.draw.ellipse(atmo_surface, (*color, a), (lx - rx, ly - ry, rx * 2, ry * 2), 1)
            drawn += 1

    def _get_low_hp_vignette(self, w: int, h: int) -> pygame.Surface:
        """Build & cache an edge-only dark-crimson vignette mask (100% clear across the center)."""
        key = (w, h)
        cached = self._low_hp_vignette_cache.get(key)
        if cached is not None:
            return cached
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        band = max(36, min(72, min(w, h) // 9))
        steps = 14
        for i in range(steps):
            frac = 1.0 - (i / float(steps))
            inset = int(round((i / float(steps)) * band))
            a = int(round(195 * (frac ** 2.0)))
            if a <= 2:
                continue
            rect = pygame.Rect(inset, inset, max(2, w - inset * 2), max(2, h - inset * 2))
            pygame.draw.rect(surf, (152, 18, 26, a), rect, max(2, band // steps + 2))
        # Subtle corner arterial deepening so peripheral dread frames the dungeon without clouding center
        corner_r = max(54, int(min(w, h) * 0.14))
        for cx, cy in ((0, 0), (w, 0), (0, h), (w, h)):
            for ring in range(3):
                rad = int(corner_r * (1.0 - ring * 0.25))
                ca = int(42 * (ring + 1) / 3.0)
                pygame.draw.circle(surf, (142, 14, 22, ca), (cx, cy), rad)
        self._low_hp_vignette_cache[key] = surf
        return surf

    def _draw_low_hp_vignette(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        hp_ratio: float,
    ) -> None:
        """Composite a pulsing dark-crimson heartbeat edge vignette when HP <= 30%."""
        severity = max(0.0, min(1.0, (0.30 - hp_ratio) / 0.30))
        # Double-thump heartbeat rhythm (lub-dub) that accelerates slightly as HP nears zero
        bpm_hz = 0.85 + 0.55 * severity
        phase = (self._time * bpm_hz) % 1.0
        thump1 = math.exp(-((phase - 0.14) / 0.08) ** 2)
        thump2 = 0.65 * math.exp(-((phase - 0.34) / 0.09) ** 2)
        pulse = 0.38 + 0.62 * min(1.0, thump1 + thump2)
        # Clearly readable grimdark crimson (46..158 out of 255) without ever obscuring center tiles
        alpha = int(round((46.0 + 112.0 * severity) * pulse))
        if alpha <= 4:
            return
        vig = self._get_low_hp_vignette(viewport.width, viewport.height)
        vig.set_alpha(alpha)
        surface.blit(vig, viewport.topleft)
        # Subtle pulsing arterial hairline around viewport edge when critically low (<= 20% HP)
        if hp_ratio <= 0.20:
            edge_r = min(255, int(148 + 74 * pulse))
            edge_g = int(20 + 16 * pulse)
            edge_b = int(28 + 18 * pulse)
            pygame.draw.rect(surface, (edge_r, edge_g, edge_b), viewport, 2)

    # -----------------------------------------------------------------------
    # Wave 1 & Wave 2: Smooth Pixel-Radial Claustrophobic Torchlight,
    # Wyrd-Sight Threat Fringe Eyes, Wall Sconces, & Biome Set-Dressing
    # -----------------------------------------------------------------------

    @staticmethod
    def _tile_hash(seed_key: str, tx: int, ty: int) -> int:
        """Fast deterministic integer hash per floor tile for stable architectural & floor details."""
        h = (tx * 374761393 + ty * 668265263) ^ (len(seed_key) * 1442695041)
        for ch in seed_key:
            h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
        h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
        return (h ^ (h >> 16)) & 0xFFFFFFFF

    def _get_radial_punch(self, radius: int, strength: int = 255) -> pygame.Surface:
        """Build and cache a continuous per-pixel physical light-attenuation punch (zero concentric rings!)."""
        r = max(6, ((int(round(radius)) + 1) // 2) * 2)
        s = max(20, min(255, ((int(round(strength)) + 3) // 4) * 4))
        key = (r, s)
        cached = self._radial_punch_cache.get(key)
        if cached is not None:
            return cached
        if len(self._radial_punch_cache) > 192:
            for k_old in list(self._radial_punch_cache.keys()):
                self._radial_punch_cache.pop(k_old, None)
                if len(self._radial_punch_cache) <= 144:
                    break

        # Build ONE continuous 96x96 master attenuation kernel via exact per-pixel inverse-square + smooth tail
        master = getattr(self, "_radial_punch_master", None)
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
                    # Physical inverse-square falloff blended with cosine taper -> zero harsh edge, zero rings
                    inv_sq = max(0.0, (1.0 / (1.0 + 5.2 * d2) - 1.0 / 6.2) * inv_max)
                    cos_taper = 0.5 + 0.5 * math.cos(math.pi * d)
                    val = min(1.0, (inv_sq * 0.62 + (cos_taper ** 1.35) * 0.52))
                    a = max(0, min(255, int(val * 255.0 + brow[x & 1] - 0.35)))
                    if a > 0:
                        px_arr[x, y] = (0, 0, 0, a)
            del px_arr
            self._radial_punch_master = master

        diam = r * 2 + 2
        surf = pygame.transform.smoothscale(master, (diam, diam))
        if s < 255:
            surf.fill((255, 255, 255, s), special_flags=pygame.BLEND_RGBA_MULT)
        self._radial_punch_cache[key] = surf
        return surf

    def _get_radial_glow(
        self,
        radius: int,
        rgb: tuple[int, int, int],
        peak_alpha: int,
    ) -> pygame.Surface:
        """Build and cache a continuous per-pixel 3-zone blackbody firelight (or Wyrd) glow for BLEND_RGB_ADD."""
        r = max(8, ((int(round(radius)) + 2) // 4) * 4)
        pa = max(4, min(72, ((int(round(peak_alpha)) + 2) // 4) * 4))
        qrgb = (rgb[0] & 0xF8, rgb[1] & 0xF8, rgb[2] & 0xF8)
        is_warm_fire = (qrgb[0] >= qrgb[1] + 18) and (qrgb[0] >= qrgb[2] + 35)
        key = (r, (255, 180, 96) if is_warm_fire else qrgb, pa)
        cached = self._radial_glow_cache.get(key)
        if cached is not None:
            return cached
        if len(self._radial_glow_cache) > 256:
            for k_old in list(self._radial_glow_cache.keys()):
                self._radial_glow_cache.pop(k_old, None)
                if len(self._radial_glow_cache) <= 192:
                    break

        # Build ONE-TIME 84x84 warm-blackbody and white-monochrome radial masters (0 per-miss Python loops!)
        if is_warm_fire:
            master = getattr(self, "_warm_glow_master", None)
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
                        fall = ((0.5 + 0.5 * math.cos(math.pi * d)) ** 1.45) * (1.0 / (1.0 + 1.8 * d2))
                        t_cool = min(1.0, d * 1.25)
                        cr = 255.0 * (1.0 - 0.14 * t_cool)
                        cg = 206.0 * ((1.0 - t_cool) ** 1.35) + 78.0 * t_cool * (1.0 - 0.55 * t_cool)
                        cb = 124.0 * ((1.0 - t_cool) ** 2.4)
                        pr = max(0, min(255, int(round(cr * fall))))
                        pg = max(0, min(255, int(round(cg * fall))))
                        pb = max(0, min(255, int(round(cb * fall))))
                        if pr > 0 or pg > 0 or pb > 0:
                            px_arr[x, y] = (pr, pg, pb, 255)
                del px_arr
                self._warm_glow_master = master
            diam = r * 2 + 2
            surf = pygame.transform.smoothscale(master, (diam, diam))
            surf.fill((pa, pa, pa, 255), special_flags=pygame.BLEND_RGB_MULT)
        else:
            master = getattr(self, "_mono_glow_master", None)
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
                        fall = ((0.5 + 0.5 * math.cos(math.pi * d)) ** 1.45) * (1.0 / (1.0 + 1.8 * d2))
                        v = max(0, min(255, int(round(255.0 * fall))))
                        if v > 0:
                            px_arr[x, y] = (v, v, v, 255)
                del px_arr
                self._mono_glow_master = master
            diam = r * 2 + 2
            surf = pygame.transform.smoothscale(master, (diam, diam))
            scale_f = pa / 255.0
            mr = max(0, min(255, int(round(qrgb[0] * scale_f))))
            mg = max(0, min(255, int(round(qrgb[1] * scale_f))))
            mb = max(0, min(255, int(round(qrgb[2] * scale_f))))
            surf.fill((mr, mg, mb, 255), special_flags=pygame.BLEND_RGB_MULT)

        self._radial_glow_cache[key] = surf
        return surf

    def _get_contact_shadow(self, w: int, h: int, peak_alpha: int = 160) -> pygame.Surface:
        """Build and cache a continuous per-pixel feathered elliptical ground contact shadow.

        Anchors standing heroes, companions, monsters, and relics physically to the dungeon
        flagstones with zero harsh plastic oval edges.
        """
        qw = max(12, int(round(w)) & ~1)
        qh = max(6, int(round(h)) & ~1)
        qa = max(16, min(230, int(round(peak_alpha / 8.0)) * 8))
        key = (qw, qh, qa)
        cached = self._contact_shadow_cache.get(key)
        if cached is not None:
            return cached
        if len(self._contact_shadow_cache) > 96:
            self._contact_shadow_cache.clear()

        master = getattr(self, "_contact_shadow_master", None)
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
                    # Dense umber-black contact core fading smoothly to transparent rim
                    fall = (0.5 + 0.5 * math.cos(math.pi * d)) ** 1.45
                    a = max(0, min(255, int(round(255.0 * fall))))
                    if a > 0:
                        px_arr[x, y] = (4, 3, 7, a)
            del px_arr
            self._contact_shadow_master = master

        surf = pygame.transform.smoothscale(master, (qw, qh))
        if qa < 255:
            surf.fill((255, 255, 255, qa), special_flags=pygame.BLEND_RGBA_MULT)
        self._contact_shadow_cache[key] = surf
        return surf

    def _enhance_entity_pop(
        self,
        tok: pygame.Surface,
        *,
        lift: float = 1.14,
        ao_alpha: int = 54,
    ) -> pygame.Surface:
        """Apply painterly figure-ground separation to a dungeon character, monster, or relic.

        Returns a cached surface padded by 2px on each side (draw at x-2, y-2) combining:
        1. Whisper-soft dark silhouette ambient occlusion behind the sprite so dark armor and
           creatures never dissolve into textured stone mortar.
        2. Subtle top-down warm firelight key-lift across upper torso/head planes, tapering
           naturally toward the boots so figures feel physically lit and planted in 3D space.
        """
        lift_q = int(round(lift * 100))
        ao_q = int(round(ao_alpha))
        key = (id(tok), lift_q, ao_q)
        cached = self._entity_pop_cache.get(key)
        if cached is not None and cached[0] is tok:
            return cached[1]
        if len(self._entity_pop_cache) >= 1024:
            for old_k in list(self._entity_pop_cache.keys())[:256]:
                self._entity_pop_cache.pop(old_k, None)

        w, h = tok.get_size()
        out = pygame.Surface((w + 4, h + 4), pygame.SRCALPHA)

        # 1. Whisper-soft silhouette ambient occlusion fringe (zero hard cartoon outlines)
        if ao_q > 0 and w > 0 and h > 0:
            mask = pygame.mask.from_surface(tok, 48)
            sil = mask.to_surface(setcolor=(4, 3, 8, ao_q), unsetcolor=(0, 0, 0, 0))
            out.blit(sil, (1, 2))
            out.blit(sil, (3, 2))
            out.blit(sil, (2, 1))
            out.blit(sil, (2, 3))
            # Soft 2px downward grounding shadow behind silhouette base
            sil_soft = mask.to_surface(setcolor=(4, 3, 8, max(12, ao_q // 2)), unsetcolor=(0, 0, 0, 0))
            out.blit(sil_soft, (2, 4))

        # 2. C-speed directional warm torchlight key-lift (avoids slow Python PixelArray loop; 100% alpha-safe)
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
                    top_weight = max(0.28, 1.0 - max(0.0, (yf - 0.15) * 0.85))
                    mr = min(255, int(round(255.0 * extra * 1.14 * top_weight)))
                    mg = min(255, int(round(255.0 * extra * 1.02 * top_weight)))
                    mb = min(255, int(round(255.0 * extra * 0.82 * top_weight)))
                    strip.set_at((0, y), (mr, mg, mb, 255))
                grad = pygame.transform.scale(strip, (w, h))
                grad_cache[gkey] = grad
            boost = tok.copy()
            boost.blit(grad, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            lit.blit(boost, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

        out.blit(lit, (2, 2))
        self._entity_pop_cache[key] = (tok, out)
        return out

    def _wall_sconce_kind(self, floor: DungeonFloor, tx: int, ty: int, biome_id: str = "") -> int:
        """Return 0 (none), 1 (burnt-out cold iron sconce), or 2 (lit flickering torch sconce) for south walls.

        Scales rarity by dungeon biome:
        - Uncharted Pits: 0 live wall torches (burnt-out cold iron sconces only).
        - Deep / ancient realms: ultra-rare live torches (~1.5% of south walls), more dead iron sconces.
        - Upper / constructed levels (Catacombs, Dwarven Tunnels, etc.): rare live torches (~3% overall).
        """
        # Space sconces on a clean 2-tile checkerboard lattice so two sconces never sit side-by-side
        if (tx % 2) != 0:
            return 0
        h = self._tile_hash(floor.floor_key, tx, ty)
        bucket = h % 100
        if floor.is_pit or biome_id == "pit":
            return 1 if bucket < 9 else 0
        if biome_id in ("granite_sanctums", "deep_realms", "abyssal_vault", "wyrd_sanctum"):
            if bucket < 3:
                return 2  # ~3% of even-x south walls (~1.5% overall) -> ultra-rare ancient flame
            if bucket < 13:
                return 1
            return 0
        if bucket < 6:
            return 2  # ~6% of even-x south-facing walls (~3% overall) have a live guttering wall torch
        if bucket < 13:
            return 1  # ~7% of even-x south-facing walls have a cold burnt-out sconce & soot streak
        return 0

    def _get_floor_live_sconces(self, floor: DungeonFloor, biome_id: str) -> list[tuple[int, int]]:
        """Cache all live south-facing wall sconce tiles on `floor` once per floor load (0 per-frame scan!)."""
        cache_key = (floor.floor_key, id(floor), biome_id)
        if getattr(self, "_live_sconces_cache_key", None) == cache_key:
            return self._live_sconces_cache
        out: list[tuple[int, int]] = []
        if not floor.is_pit and biome_id != "pit":
            fw = floor.width
            fh = floor.height
            grid = floor.grid
            for ty in range(fh - 1):
                row = grid[ty]
                below = grid[ty + 1]
                for tx in range(fw):
                    if row[tx] == "*" and below[tx] != "*":
                        if self._wall_sconce_kind(floor, tx, ty, biome_id) == 2:
                            out.append((tx, ty))
        self._live_sconces_cache_key = cache_key
        self._live_sconces_cache = out
        return out

    def _draw_emissive_sconce_flames(
        self,
        surface: pygame.Surface,
        emissive_flames: list[tuple[int, int, int, int]],
    ) -> None:
        """Render crisp emissive flickering flame cores strictly for LOS-visible wall sconces after lightmap."""
        for cx, by, tx, ty in emissive_flames:
            phase = tx * 2.17 + ty * 1.73
            flick = math.sin(self._time * 10.6 + phase)
            flick2 = math.cos(self._time * 16.4 + phase * 1.27)
            sway = int(round(flick * 1.6))
            fh = 8 + int(round(flick2 * 1.5))
            # Outer amber flame tongue
            pygame.draw.polygon(
                surface,
                (224, 98, 30),
                [(cx - 3, by - 2), (cx + sway, by - 2 - fh), (cx + 3, by - 2)],
            )
            # Bright golden inner flame
            pygame.draw.polygon(
                surface,
                (250, 192, 82),
                [(cx - 2, by - 2), (cx + sway, by - 1 - int(fh * 0.72)), (cx + 2, by - 2)],
            )
            # White-hot pinpoint heart
            surface.set_at((cx, by - 4), (255, 244, 208))

    def _get_wall_detail_surface(self, biome_id: str, variant: int) -> pygame.Surface:
        """Build and cache a low-contrast biome-specific south-facing masonry fixture overlay."""
        key = (biome_id, variant)
        cached = self._wall_detail_cache.get(key)
        if cached is not None:
            return cached
        ts = self.ts
        wh = self.assets.wall_height
        face_top = ts - wh  # Top of the vertical south-facing wall facade
        surf = pygame.Surface((ts, ts), pygame.SRCALPHA)

        if variant == 1:
            # Cold burnt-out iron wall sconce + charred soot plume rising up the stone
            cx = ts // 2
            by = face_top + wh // 2 + 2
            for sy_i in range(10):
                a = int(68 * (1.0 - sy_i / 10.0))
                w_s = 3 + sy_i // 2
                pygame.draw.ellipse(surf, (8, 7, 10, a), (cx - w_s, by - 5 - sy_i * 2, w_s * 2, 4))
            pygame.draw.rect(surf, (24, 21, 22, 220), (cx - 2, by, 4, 10))
            pygame.draw.rect(surf, (58, 52, 48, 220), (cx - 4, by - 2, 8, 4), border_radius=1)
            pygame.draw.line(surf, (108, 96, 84, 185), (cx - 3, by - 2), (cx + 2, by - 2), 1)
        elif variant == 2:
            # Catacombs / Sanctum recessed arched skull-ossuary niche
            cx = ts // 2
            ny = face_top + 4
            nw, nh = 16, max(12, wh - 9)
            pygame.draw.rect(surf, (8, 7, 10, 200), (cx - nw // 2, ny + 3, nw, nh - 3), border_radius=2)
            pygame.draw.ellipse(surf, (8, 7, 10, 200), (cx - nw // 2, ny, nw, 9))
            pygame.draw.arc(surf, (96, 86, 78, 130), (cx - nw // 2 - 1, ny - 1, nw + 2, 11), 0.1, 3.04, 1)
            # Miniature aged bone skull resting inside the niche shadow
            pygame.draw.circle(surf, (152, 140, 118, 185), (cx, ny + nh - 6), 4)
            pygame.draw.rect(surf, (132, 120, 100, 175), (cx - 2, ny + nh - 3, 4, 2))
            surf.set_at((cx - 1, ny + nh - 6), (18, 14, 16, 220))
            surf.set_at((cx + 1, ny + nh - 6), (18, 14, 16, 220))
        elif variant == 3:
            # Rusted iron wall ring & hanging shackles/chains
            cx = ts // 2 + 4
            ry = face_top + 6
            pygame.draw.circle(surf, (12, 10, 12, 180), (cx + 1, ry + 1), 4, 2)
            pygame.draw.circle(surf, (76, 62, 52, 210), (cx, ry), 4, 2)
            for li in range(3):
                ly = ry + 4 + li * 4
                pygame.draw.ellipse(surf, (64, 52, 44, 195), (cx - 2, ly, 4, 5), 1)
            pygame.draw.circle(surf, (108, 86, 66, 175), (cx - 1, ry - 1), 1)
        elif variant == 4:
            # Damp mineral / water seepage streaks running down south-facing masonry
            for ox, sw, sh in ((14, 3, wh - 2), (24, 2, wh - 6), (44, 4, wh - 3)):
                for row in range(max(4, sh)):
                    a = int(58 * (1.0 - (row / float(max(1, sh))) * 0.45))
                    pygame.draw.line(surf, (10, 14, 18, a), (ox, face_top + row), (ox + sw, face_top + row), 1)
                pygame.draw.line(surf, (78, 92, 98, 42), (ox + 1, face_top + 1), (ox + 1, face_top + sh // 2), 1)
        elif variant == 5:
            # Dwarven vertical iron-banded support timber & geometric stone relief
            for bx in (8, ts - 13):
                pygame.draw.rect(surf, (38, 28, 20, 215), (bx, face_top, 5, wh))
                pygame.draw.line(surf, (68, 50, 36, 180), (bx + 1, face_top), (bx + 1, ts - 1), 1)
                pygame.draw.rect(surf, (66, 62, 58, 220), (bx - 1, face_top + 5, 7, 3))
                pygame.draw.rect(surf, (66, 62, 58, 220), (bx - 1, ts - 8, 7, 3))
            # Faint carved dwarven diamond motif on stone between timbers
            cx, cy = ts // 2, face_top + wh // 2
            pts = [(cx, cy - 5), (cx + 7, cy), (cx, cy + 5), (cx - 7, cy)]
            pygame.draw.polygon(surf, (18, 15, 18, 120), pts, 2)
            pygame.draw.polygon(surf, (94, 84, 72, 105), pts, 1)
        elif variant == 6:
            # Cavern / Pit hanging root tendrils & dark damp moss patches
            for rx in (12, 27, 46):
                rlen = 8 + (rx % 9)
                pygame.draw.line(surf, (34, 42, 26, 170), (rx, face_top), (rx - 2, face_top + rlen), 2)
                pygame.draw.line(surf, (58, 72, 42, 130), (rx + 1, face_top), (rx, face_top + rlen - 3), 1)
            pygame.draw.ellipse(surf, (36, 54, 32, 125), (16, ts - 8, 18, 7))
            pygame.draw.ellipse(surf, (46, 66, 38, 95), (38, ts - 6, 14, 5))
        elif variant == 7:
            # Granite Sanctum / Deep Realms / Abyss obsidian crack + faint Wyrd hairline vein
            pts = [(18, face_top + 2), (24, face_top + 9), (21, face_top + 16), (29, ts - 3)]
            pygame.draw.lines(surf, (6, 5, 8, 210), False, pts, 2)
            vcol = (118, 78, 168, 95) if biome_id in ("deep_realms", "abyssal_vault", "wyrd_sanctum") else (96, 86, 76, 85)
            pygame.draw.lines(surf, vcol, False, [(x + 1, y) for x, y in pts], 1)

        self._wall_detail_cache[key] = surf
        return surf

    def _draw_wall_architecture(
        self,
        surface: pygame.Surface,
        biome_id: str,
        floor: DungeonFloor,
        tx: int,
        ty: int,
        sx: int,
        sy: int,
        has_floor_below: bool,
        local_lights: list[tuple[int, int, float, tuple[int, int, int], int]],
        in_vis: bool,
    ) -> None:
        """Render biome-appropriate south-facing wall fixtures, shackles, niches, and flickering sconces."""
        if not has_floor_below:
            return
        ts = self.ts
        wh = self.assets.wall_height
        face_top = ts - wh

        sconce = self._wall_sconce_kind(floor, tx, ty, biome_id)
        if sconce == 2:
            # Live iron wall torch sconce bracket & soot (light pool is unified into lighting.render_lightmap,
            # and crisp emissive flame core is drawn post-lightmap strictly when inside continuous LOS!)
            cx = sx + ts // 2
            by = sy + face_top + wh // 2 + 2
            soot = getattr(self, "_sconce_soot_surf", None)
            if soot is None:
                soot = pygame.Surface((16, 18), pygame.SRCALPHA)
                pygame.draw.ellipse(soot, (8, 6, 8, 95), (2, 2, 12, 14))
                self._sconce_soot_surf = soot
            surface.blit(soot, (cx - 8, by - 16))
            # Forged iron bracket & cup
            pygame.draw.rect(surface, (20, 18, 20), (cx - 2, by, 4, 10))
            pygame.draw.rect(surface, (62, 54, 48), (cx - 4, by - 2, 8, 4), border_radius=1)
            pygame.draw.line(surface, (124, 106, 86), (cx - 3, by - 2), (cx + 2, by - 2), 1)
            # Subtle muted ember inside the iron cup so explored-memory sconces stay quiet under dim ambient
            pygame.draw.rect(surface, (118, 64, 34), (cx - 1, by - 4, 2, 2))
            return
        if sconce == 1:
            surface.blit(self._get_wall_detail_surface(biome_id, 1), (sx, sy))
            return

        # Deterministic low-frequency architectural fixture (~18% of south-facing walls)
        h = self._tile_hash(floor.floor_key, tx + 7, ty + 13)
        roll = h % 100
        if roll >= 18:
            return
        if biome_id in ("dwarven_tunnels",):
            variant = 5 if roll < 11 else (3 if roll < 15 else 4)
        elif biome_id in ("caverns", "pit"):
            variant = 6 if roll < 11 else 4
        elif biome_id in ("granite_sanctums", "deep_realms", "abyssal_vault", "wyrd_sanctum"):
            variant = 7 if roll < 10 else (3 if roll < 14 else 2)
        else:
            # Catacombs & default classic stone
            variant = 2 if roll < 6 else (3 if roll < 12 else 4)
        surface.blit(self._get_wall_detail_surface(biome_id, variant), (sx, sy))

    def _get_floor_decal_surface(self, biome_id: str, decal_kind: int, variant: int) -> pygame.Surface:
        """Build and cache a low-contrast floor storytelling decal (never loud enough to compete with props/foes)."""
        key = (biome_id, decal_kind, variant)
        cached = self._floor_decal_cache.get(key)
        if cached is not None:
            return cached
        ts = self.ts
        surf = pygame.Surface((ts, ts), pygame.SRCALPHA)
        flip = 1 if (variant % 2 == 0) else -1
        ox = ((variant * 13) % 15) - 7
        oy = ((variant * 19) % 15) - 7
        cx, cy = ts // 2 + ox, ts // 2 + oy

        if decal_kind == 1:
            # Hairline flagstone crack + subtle chipped rim highlight
            pts = [
                (cx - 12 * flip, cy - 6),
                (cx - 3 * flip, cy - 1),
                (cx + 4 * flip, cy + 5),
                (cx + 13 * flip, cy + 2),
            ]
            pygame.draw.lines(surf, (10, 9, 12, 130), False, pts, 2)
            pygame.draw.lines(surf, (118, 110, 102, 48), False, [(x, y - 1) for x, y in pts], 1)
        elif decal_kind == 2:
            # Scattered small masonry pebbles / rubble cluster
            for dx, dy, rw, rh in ((-8, -4, 5, 3), (-2, 3, 6, 4), (7, -2, 4, 3), (3, 7, 3, 2)):
                px, py = cx + dx * flip, cy + dy
                pygame.draw.ellipse(surf, (12, 10, 14, 115), (px + 1, py + 1, rw, rh))
                pygame.draw.ellipse(surf, (78, 72, 66, 155), (px, py, rw, rh))
                surf.set_at((max(0, min(ts - 1, px + 1)), max(0, min(ts - 1, py))), (126, 118, 108, 120))
        elif decal_kind == 3:
            # Rusted iron drainage grate set flush into the flagstones
            gr = pygame.Rect(ts // 2 - 11, ts // 2 - 11, 22, 22)
            pygame.draw.rect(surf, (8, 7, 10, 175), gr, border_radius=2)
            pygame.draw.rect(surf, (58, 48, 42, 195), gr, 2, border_radius=2)
            for gx in range(gr.x + 5, gr.right - 3, 5):
                pygame.draw.line(surf, (66, 56, 48, 185), (gx, gr.y + 2), (gx, gr.bottom - 3), 2)
            pygame.draw.line(surf, (54, 46, 40, 170), (gr.x + 2, gr.centery), (gr.right - 3, gr.centery), 1)
        elif decal_kind == 4:
            # Small weathered bone chips / broken rib fragments (Catacombs & Ossuary Pits)
            for dx, dy, ang_x, ang_y in ((-7, 2, 7, -3), (2, -5, 6, 4), (-2, 6, 5, 1)):
                x0, y0 = cx + dx * flip, cy + dy
                x1, y1 = x0 + ang_x * flip, y0 + ang_y
                pygame.draw.line(surf, (14, 12, 14, 110), (x0 + 1, y0 + 1), (x1 + 1, y1 + 1), 2)
                pygame.draw.line(surf, (148, 138, 118, 145), (x0, y0), (x1, y1), 2)
        elif decal_kind == 5:
            # Faint dark dried-blood smear / drag marks inside guardian rooms (environmental warning!)
            pygame.draw.ellipse(surf, (56, 12, 16, 92), (cx - 10, cy - 5, 20, 10))
            pygame.draw.ellipse(surf, (42, 8, 12, 78), (cx - 4 + 5 * flip, cy + 1, 13, 6))
            pygame.draw.line(surf, (68, 16, 20, 74), (cx - 8 * flip, cy - 2), (cx + 11 * flip, cy + 4), 2)
        elif decal_kind == 6:
            # Subtle organic damp-stone seepage stain (irregular polygon — zero concentric oval rings!)
            outer_pts = [
                (cx - 11 * flip, cy - 2),
                (cx - 5 * flip, cy - 6),
                (cx + 4 * flip, cy - 5),
                (cx + 12 * flip, cy - 1),
                (cx + 9 * flip, cy + 5),
                (cx + 1 * flip, cy + 6),
                (cx - 8 * flip, cy + 4),
            ]
            inner_pts = [
                (cx - 6 * flip, cy - 1),
                (cx - 1 * flip, cy - 3),
                (cx + 6 * flip, cy - 2),
                (cx + 5 * flip, cy + 3),
                (cx - 3 * flip, cy + 2),
            ]
            pygame.draw.polygon(surf, (10, 12, 16, 64), outer_pts)
            pygame.draw.polygon(surf, (8, 10, 14, 48), inner_pts)

        self._floor_decal_cache[key] = surf
        return surf

    def _draw_floor_decals(
        self,
        surface: pygame.Surface,
        biome_id: str,
        floor: DungeonFloor,
        tx: int,
        ty: int,
        sx: int,
        sy: int,
        *,
        has_landmark: bool,
        in_guardian_room: bool,
        dist_to_hero: float,
        torch_radius: float,
        in_vis: bool,
    ) -> None:
        """Render deterministic low-contrast floor storytelling decals and corner cobwebs."""
        ts = self.ts
        h = self._tile_hash(floor.floor_key, tx + 101, ty + 211)
        # 1. Delicate corner cobwebs tucked cleanly into north+west or north+east inner wall corners
        north_wall = (ty > 0) and not floor.is_walkable(tx, ty - 1)
        west_wall = (tx > 0) and not floor.is_walkable(tx - 1, ty)
        east_wall = (tx + 1 < floor.width) and not floor.is_walkable(tx + 1, ty)
        if north_wall and (west_wall or east_wall) and (h % 5 < 2):
            web_col = (146, 142, 138, 62)
            web_surf = pygame.Surface((18, 18), pygame.SRCALPHA)
            if west_wall:
                for ex, ey in ((16, 2), (14, 9), (9, 14), (2, 16)):
                    pygame.draw.line(web_surf, web_col, (0, 0), (ex, ey), 1)
                pygame.draw.arc(web_surf, web_col, (-10, -10, 20, 20), 4.7, 6.28, 1)
                pygame.draw.arc(web_surf, web_col, (-15, -15, 30, 30), 4.7, 6.28, 1)
                surface.blit(web_surf, (sx, sy))
            elif east_wall:
                for ex, ey in ((1, 2), (3, 9), (8, 14), (15, 16)):
                    pygame.draw.line(web_surf, web_col, (17, 0), (ex, ey), 1)
                pygame.draw.arc(web_surf, web_col, (7, -10, 20, 20), 3.14, 4.72, 1)
                pygame.draw.arc(web_surf, web_col, (2, -15, 30, 30), 3.14, 4.72, 1)
                surface.blit(web_surf, (sx + ts - 18, sy))

        if has_landmark:
            return

        roll = (h >> 4) % 100
        variant = (h >> 12) % 8
        decal_kind = 0
        if in_guardian_room and roll < 13:
            decal_kind = 5  # Subtle dried blood warning smear inside monster rooms
        elif roll < 14:
            decal_kind = 1  # Flagstone hairline crack
        elif roll < 22:
            decal_kind = 2  # Masonry pebbles / rubble
        elif roll < 25 and biome_id not in ("caverns", "pit"):
            decal_kind = 3  # Rusted iron floor drain grate
        elif roll < 29 and biome_id in ("catacombs", "pit"):
            decal_kind = 4  # Scattered bone chips
        elif roll < 33:
            decal_kind = 6  # Organic damp-stone seepage stain

        if decal_kind == 0:
            return
        surface.blit(self._get_floor_decal_surface(biome_id, decal_kind, variant), (sx, sy))

    def _draw_claustrophobic_lightmap(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        hero_cx: int,
        hero_cy: int,
        torch_px: float,
        torch_rgb: tuple[int, int, int],
        local_lights: list[tuple[int, int, float, tuple[int, int, int], int]],
    ) -> None:
        """Apply a buttery pixel-smooth 1/4-res radial darkness mask + warm flickering torch & sconce pools."""
        vw, vh = viewport.width, viewport.height
        if vw <= 8 or vh <= 8:
            return
        scale = 4
        lw = max(32, (vw + scale - 1) // scale)
        lh = max(32, (vh + scale - 1) // scale)

        # 1. Deep cold midnight-indigo darkness field (~94% ink-black outside torchlight, zero square tile steps!)
        dark = getattr(self, "_dark_lm_scratch", None)
        if dark is None or dark.get_size() != (lw, lh):
            dark = pygame.Surface((lw, lh), pygame.SRCALPHA)
            self._dark_lm_scratch = dark
        dark.fill((4, 5, 11, 240))

        # 2. Subtle organic Lissajous flame dance so the pool of torchlight breathes like a live pitch torch
        wob_x = 2.4 * math.sin(self._time * 5.7) + 1.2 * math.cos(self._time * 11.3)
        wob_y = 1.9 * math.cos(self._time * 6.9) + 1.0 * math.sin(self._time * 13.7)
        flame_cx = int(round(hero_cx + wob_x))
        flame_cy = int(round(hero_cy + wob_y))

        hx_s = int(round((flame_cx - viewport.left) / scale))
        hy_s = int(round((flame_cy - viewport.top) / scale))
        # 1.50x inverse-square tail: crisp warm illumination in the inner ~2.1 tiles, seamlessly melting to ink-black
        hero_r_s = max(10, int(round((torch_px * 1.50) / scale)))
        punch = self._get_radial_punch(hero_r_s, 242)
        dark.blit(
            punch,
            (hx_s - punch.get_width() // 2, hy_s - punch.get_height() // 2),
            special_flags=pygame.BLEND_RGBA_SUB,
        )

        # 3. Punch out smaller warm pools for lit wall sconces and glowing dungeon landmarks
        for lx, ly, l_rad, _lcol, _la in local_lights:
            lx_s = int(round((lx - viewport.left) / scale))
            ly_s = int(round((ly - viewport.top) / scale))
            lr_s = max(6, int(round((l_rad * 1.32) / scale)))
            if -lr_s <= lx_s <= lw + lr_s and -lr_s <= ly_s <= lh + lr_s:
                lp = self._get_radial_punch(lr_s, 198)
                dark.blit(
                    lp,
                    (lx_s - lp.get_width() // 2, ly_s - lp.get_height() // 2),
                    special_flags=pygame.BLEND_RGBA_SUB,
                )

        # 4. Smoothly upscale the 1/4-res darkness mask to viewport size (reused scratch -> 0 per-frame heap allocs!)
        full_dark = getattr(self, "_dark_lm_scaled_scratch", None)
        if full_dark is None or full_dark.get_size() != (vw, vh):
            full_dark = pygame.Surface((vw, vh), pygame.SRCALPHA)
            self._dark_lm_scaled_scratch = full_dark
        pygame.transform.smoothscale(dark, (vw, vh), full_dark)
        surface.blit(full_dark, viewport.topleft)

        # 5. Premultiplied 3-zone blackbody firelight wash (amber core -> burnt sienna penumbra -> ember rim)
        breath = 1.0 + 0.09 * math.sin(self._time * 8.4) + 0.05 * math.cos(self._time * 15.2)
        glow_r = max(24, int(round(torch_px * 1.18)))
        hero_glow = self._get_radial_glow(glow_r, torch_rgb, int(round(40 * breath)))
        surface.blit(
            hero_glow,
            (flame_cx - hero_glow.get_width() // 2, flame_cy - hero_glow.get_height() // 2),
            special_flags=pygame.BLEND_RGB_ADD,
        )
        for lx, ly, l_rad, lcol, la in local_lights:
            gr = max(16, int(round(l_rad * 0.96)))
            lg = self._get_radial_glow(gr, lcol, min(48, int(round(la * 1.25))))
            surface.blit(
                lg,
                (lx - lg.get_width() // 2, ly - lg.get_height() // 2),
                special_flags=pygame.BLEND_RGB_ADD,
            )

    def _draw_wyrd_fringe_threat(
        self,
        surface: pygame.Surface,
        sx: int,
        sy: int,
        monster_id: str,
        *,
        identified: bool,
        phase_seed: float,
    ) -> None:
        """Render 2A Wyrd-Sight Threat Fringe cue (shifting shadow + subtle glinting eyes) above the darkness layer.

        Uses cached zero-allocation scratch surfaces so rendering many fringe threats incurs zero GC pressure.
        """
        ts = self.ts
        m_low = str(monster_id or "").lower()
        # Eye tint communicates broad menace without spoiling exact sprite when unidentified:
        # Crimson Ghost -> blood crimson, Queen -> regal crimson-violet, Dragon/Wyrm -> molten gold,
        # Spectral/Wyrd -> eerie violet, Undead -> cold pale ice-blue, Living -> warm amber-red
        if "crimson" in m_low and "ghost" in m_low:
            eye_col = (255, 58, 66)
        elif "queen" in m_low or "jannbrielle" in m_low:
            eye_col = (232, 74, 184)
        elif "dragon" in m_low or "wyrm" in m_low:
            eye_col = (255, 198, 64)
        elif any(k in m_low for k in ("wraith", "specter", "shadow", "lich", "quantum", "wyrd", "void", "doppel", "deaf")):
            eye_col = (188, 134, 248)
        elif any(k in m_low for k in ("skeleton", "zombie", "ghoul", "mummy", "morbid", "necro", "bone", "corpse", "apocry")):
            eye_col = (156, 214, 236)
        else:
            eye_col = (242, 146, 72)

        pulse = 0.66 + 0.34 * math.sin(self._time * 3.4 + phase_seed)
        shimmer_y = int(round(math.sin(self._time * 2.2 + phase_seed) * 1.4))
        cx = sx + ts // 2
        # Monster sprites rise above tile top; anchor glinting eyes cleanly at face/hood height!
        cy = sy + int(ts * (0.16 if identified else 0.34)) + shimmer_y

        if not identified:
            # Subtle shifting hooded shadow silhouette emerging slightly through the ink-black darkness
            if self._fringe_shadow_scratch is None:
                self._fringe_shadow_scratch = self.assets.get_prop("shadow_unknown").copy()
            sh = self._fringe_shadow_scratch
            sh.set_alpha(int(round(142 + 46 * pulse)))
            surface.blit(sh, (sx, sy + shimmer_y))

        # Subtle blinking / glinting eyes peering out of the darkness fringe
        blink_cycle = (self._time * 0.45 + phase_seed * 0.37) % 1.0
        if blink_cycle > 0.94:
            return  # Occasional natural blink!
        if self._fringe_eye_scratch is None:
            self._fringe_eye_scratch = pygame.Surface((26, 14), pygame.SRCALPHA)
        eye_surf = self._fringe_eye_scratch
        eye_surf.fill((0, 0, 0, 0))
        glow_a = int(round((72 if identified else 115) * pulse))
        core_a = int(round((175 if identified else 235) * pulse))
        for ex in (9, 17):
            pygame.draw.circle(eye_surf, (*eye_col, glow_a), (ex, 7), 4)
            pygame.draw.circle(eye_surf, (*eye_col, core_a), (ex, 7), 2)
            eye_surf.set_at((ex, 7), (255, 248, 240, min(255, core_a + 20)))
        surface.blit(eye_surf, (cx - 13, cy - 7))

    def _draw_wyrd_fringe_curio(
        self,
        surface: pygame.Surface,
        sx: int,
        sy: int,
        landmark_key: str,
        *,
        identified: bool,
        phase_seed: float,
    ) -> None:
        """Render subtle post-lightmap Wyrd-Sight cues for curios & story NPCs in the dark outer fringe.

        - Unidentified curios & story NPCs: whisper-faint cold-mist silhouette + tiny breathing pale silver-cyan wisp
          (signals 'something mysterious lies ahead' without spoiling what it is, and clearly distinct from monster eyes).
        - Identified curios: subtle diegetic colored glint peeking out of the dark (gold chest, cyan fountain, ember forge,
          arcane violet cube/mirror/teleporter, muted crimson altar, pale bone-silver stairs/adventurer).
        Zero per-frame Surface allocations (reuses cached scratch surfaces).
        """
        ts = self.ts
        pulse = 0.68 + 0.32 * math.sin(self._time * 2.5 + phase_seed)
        shimmer_y = int(round(math.sin(self._time * 1.9 + phase_seed) * 1.1))
        cx = sx + ts // 2

        if self._fringe_glint_scratch is None:
            self._fringe_glint_scratch = pygame.Surface((22, 22), pygame.SRCALPHA)
        glint_surf = self._fringe_glint_scratch
        glint_surf.fill((0, 0, 0, 0))

        if not identified:
            # Whisper-faint drifting cold-mist silhouette (~22-30% opacity)
            if self._fringe_shadow_scratch is None:
                self._fringe_shadow_scratch = self.assets.get_prop("shadow_unknown").copy()
            sh = self._fringe_shadow_scratch
            sh.set_alpha(int(round(54 + 22 * pulse)))
            surface.blit(sh, (sx, sy + shimmer_y))

            # Tiny breathing pale silver-cyan pinpoint wisp (no spoilers!)
            cy = sy + int(ts * 0.46) + shimmer_y
            pygame.draw.circle(glint_surf, (164, 206, 226, int(round(44 * pulse))), (11, 11), 5)
            pygame.draw.circle(glint_surf, (206, 232, 246, int(round(118 * pulse))), (11, 11), 2)
            glint_surf.set_at((11, 11), (242, 248, 255, int(round(184 * pulse))))
            surface.blit(glint_surf, (cx - 11, cy - 11))
            return

        # Identified curio in dark Wyrd-Sight fringe: subtle diegetic glint keyed to curio archetype
        if landmark_key in ("treasure_chest", "iron_safe"):
            gcol = (238, 194, 92)      # Warm brass-gold
        elif landmark_key in ("quantum_treasure_chest", "quantum_cube", "black_mirror", "teleporter"):
            gcol = (192, 132, 248)     # Eerie arcane violet
        elif landmark_key in ("runic_forge", "exit", "town_staircase"):
            gcol = (246, 152, 68)      # Warm ember amber
        elif landmark_key in ("fountain", "wishing_well", "scrying_obelisk", "grey_misty_cube"):
            gcol = (136, 218, 238)     # Pale ice-cyan
        elif landmark_key == "altar":
            gcol = (218, 86, 94)       # Muted crimson
        else:
            gcol = (196, 204, 218)     # Pale bone-silver (staircase, fallen_adventurer, etc.)

        glint_pulse = 0.48 + 0.52 * (0.5 + 0.5 * math.sin(self._time * 2.8 + phase_seed))
        cy = sy + int(ts * 0.44) + shimmer_y
        halo_a = int(round(48 * glint_pulse))
        inner_a = int(round(118 * glint_pulse))
        arm_a = int(round(176 * glint_pulse))
        core_a = int(round(230 * glint_pulse))
        arm = 3 if glint_pulse > 0.74 else 2

        pygame.draw.circle(glint_surf, (*gcol, halo_a), (11, 11), 6)
        pygame.draw.circle(glint_surf, (*gcol, inner_a), (11, 11), 3)
        pygame.draw.line(glint_surf, (*gcol, arm_a), (11 - arm, 11), (11 + arm, 11), 1)
        pygame.draw.line(glint_surf, (*gcol, arm_a), (11, 11 - arm), (11, 11 + arm), 1)
        glint_surf.set_at((11, 11), (252, 248, 240, core_a))
        surface.blit(glint_surf, (cx - 11, cy - 11))

    def _draw_floor_satchel_tooltip(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        mouse_pos: tuple[int, int],
        items_or_count: Any,
    ) -> None:
        """Draw a crisp FATE-style hover tooltip for items resting on the dungeon floor."""
        from sauengard.core.inventory import item_rarity_tier
        from sauengard.gfx.ui_theme import BORDER_GOLD, QUANTUM_BRIGHT, TEXT_BONE, TEXT_GOLD, TEXT_SOFT

        rarity_cols = {
            "mundane": (BORDER_GOLD, TEXT_BONE),
            "magic": ((98, 166, 240), (144, 204, 255)),
            "quantum": (QUANTUM_BRIGHT, (214, 174, 255)),
            "relic": (TEXT_GOLD, (255, 224, 128)),
        }
        f_title = self._get_font()
        f_body = self._get_tiny_font()
        items = items_or_count if isinstance(items_or_count, list) else []
        if len(items) == 1:
            it = items[0]
            tier = item_rarity_tier(it)
            edge_col, title_col = rarity_cols.get(tier, (BORDER_GOLD, TEXT_BONE))
            rows: list[tuple[str, tuple[int, int, int], pygame.font.Font]] = [
                (it.name, title_col, f_title),
                (it.summary(), TEXT_BONE, f_body),
                ("• Click to pick up straight into Pack.", TEXT_SOFT, f_body),
                ("• RAM-only floor drop — vanishes if you quit.", (216, 138, 96), f_body),
            ]
        elif len(items) > 1:
            edge_col = BORDER_GOLD
            rows = [(f"Floor Loot  ({len(items)} items)", TEXT_GOLD, f_title)]
            for it in reversed(items[-4:]):
                _, tc = rarity_cols.get(item_rarity_tier(it), (BORDER_GOLD, TEXT_BONE))
                rows.append((f"• {it.name}", tc, f_body))
            if len(items) > 4:
                rows.append((f"  …and {len(items) - 4} more", TEXT_SOFT, f_body))
            rows.append(("• Click to pick up straight into Pack.", TEXT_SOFT, f_body))
            rows.append(("• RAM-only floor drop — vanishes if you quit.", (216, 138, 96), f_body))
        else:
            edge_col = BORDER_GOLD
            cnt = int(items_or_count) if isinstance(items_or_count, int) else 0
            count_txt = f"{cnt} item{'s' if cnt != 1 else ''}"
            rows = [
                (f"Floor Loot  ({count_txt})", TEXT_GOLD, f_title),
                ("• Click to pick up straight into Pack.", TEXT_SOFT, f_body),
                ("• RAM-only floor drop — vanishes if you quit.", (216, 138, 96), f_body),
            ]
        max_w = max(f.size(txt)[0] for txt, _, f in rows)
        box_w = min(viewport.width - 24, max(210, max_w + 22))
        box_h = 16 + sum(f.get_height() + 4 for _, _, f in rows)
        tx = mouse_pos[0] + 16
        ty = mouse_pos[1] - box_h - 10
        if tx + box_w > viewport.right - 8:
            tx = max(viewport.left + 8, mouse_pos[0] - box_w - 14)
        if ty < viewport.top + 8:
            ty = min(viewport.bottom - box_h - 8, mouse_pos[1] + 18)
        tr = pygame.Rect(tx, ty, box_w, box_h)
        bg = pygame.Surface(tr.size, pygame.SRCALPHA)
        bg.fill((12, 10, 16, 242))
        surface.blit(bg, tr.topleft)
        pygame.draw.rect(surface, edge_col, tr, 2, border_radius=5)
        cy = tr.y + 8
        for txt, col, f in rows:
            surface.blit(f.render(txt, True, col), (tr.x + 11, cy))
            cy += f.get_height() + 4

    def _draw_iron_grate_tooltip(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Draw a crisp atmospheric hover tooltip for a revealed rusted iron elevator grate."""
        from sauengard.gfx.ui_theme import TEXT_BONE, TEXT_GOLD, TEXT_SOFT

        f_title = self._get_font()
        f_body = self._get_tiny_font()
        edge_col = (146, 132, 114)
        rows: list[tuple[str, tuple[int, int, int], pygame.font.Font]] = [
            ("Rusted Iron Elevator Grate", TEXT_GOLD, f_title),
            ("The counterweight jammed behind you —", TEXT_BONE, f_body),
            ("the pit shaft below is sealed.", TEXT_SOFT, f_body),
        ]
        max_w = max(f.size(txt)[0] for txt, _, f in rows)
        box_w = min(viewport.width - 24, max(220, max_w + 22))
        box_h = 16 + sum(f.get_height() + 4 for _, _, f in rows)
        tx = mouse_pos[0] + 16
        ty = mouse_pos[1] - box_h - 10
        if tx + box_w > viewport.right - 8:
            tx = max(viewport.left + 8, mouse_pos[0] - box_w - 14)
        if ty < viewport.top + 8:
            ty = min(viewport.bottom - box_h - 8, mouse_pos[1] + 18)
        tr = pygame.Rect(tx, ty, box_w, box_h)
        bg = pygame.Surface(tr.size, pygame.SRCALPHA)
        bg.fill((12, 10, 16, 242))
        surface.blit(bg, tr.topleft)
        pygame.draw.rect(surface, edge_col, tr, 2, border_radius=5)
        cy = tr.y + 8
        for txt, col, f in rows:
            surface.blit(f.render(txt, True, col), (tr.x + 11, cy))
            cy += f.get_height() + 4



