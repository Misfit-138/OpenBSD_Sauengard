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

import math
from typing import Any

import pygame

from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.gfx.assets import AssetManager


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
        self._initialized: bool = False
        self._last_floor_key: str = ""
        self._time: float = 0.0
        # Full 8-way compass sprite facing ('n','ne','e','se','s','sw','w','nw') + legacy facing_left mirror
        self.facing_dir: str = "se"
        self.facing_left: bool = False
        self._prev_player_x: int | None = None
        self._prev_player_y: int | None = None

        # Continuous 8-frame hero walking animation cadence (zero tile-boundary stutter!)
        self._walk_phase: float = 0.0
        self._walk_grace: float = 0.0
        self.walk_cycles_per_sec: float = 1.65

        # Smooth sprite-only elastic wall-bump cushion (never jerks the camera!)
        self._bump_dx: float = 0.0
        self._bump_dy: float = 0.0
        self._bump_timer: float = 0.0
        self._bump_duration: float = 0.22
        self._bump_amplitude_px: float = 6.5

        # Pre-built dark vignette, ambient occlusion shadows, & torch glow cache
        self._vignette_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._font_small: pygame.font.Font | None = None
        self._dim_overlay = pygame.Surface((self.ts, self.ts), pygame.SRCALPHA)
        self._dim_overlay.fill((6, 6, 12, 165))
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

    def _set_facing(self, direction: str | None) -> None:
        if not direction:
            return
        self.facing_dir = direction
        if direction in ("w", "nw", "sw"):
            self.facing_left = True
        elif direction in ("e", "ne", "se"):
            self.facing_left = False

    def _get_font(self) -> pygame.font.Font:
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

    def snap_to_player(self, engine: GameEngine) -> None:
        """Immediately snap visual position & camera to player (e.g., on floor change/teleport)."""
        if engine.player is None:
            return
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
        if engine.floor is not None:
            self._last_floor_key = engine.floor.floor_key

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

    def update(self, engine: GameEngine, dt: float) -> float:
        """Advance constant-velocity glide, walk cycle, wall-bump cushion, and locked camera.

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

        # Track true 8-way facing on every cardinal or diagonal dungeon step
        if self._prev_player_x is not None and self._prev_player_y is not None:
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

        # Classic Diablo locked camera: hero stays dead-center while dungeon glides smoothly underneath!
        self.cam_x = self.visual_x * self.ts + self.ts * 0.5
        self.cam_y = self.visual_y * self.ts + self.ts * 0.5
        return leftover_dt

    def screen_to_tile(self, viewport: pygame.Rect, screen_pos: tuple[int, int]) -> tuple[int, int] | None:
        """Convert a mouse pixel position inside `viewport` into a dungeon tile (tx, ty)."""
        if not viewport.collidepoint(screen_pos):
            return None
        world_x = (screen_pos[0] - viewport.centerx) + self.cam_x
        world_y = (screen_pos[1] - viewport.centery) + self.cam_y
        return int(math.floor(world_x / self.ts)), int(math.floor(world_y / self.ts))

    def tile_to_screen(self, viewport: pygame.Rect, tx: float, ty: float) -> tuple[int, int]:
        """Convert world tile coordinates into top-left pixel coordinates inside `viewport`."""
        sx = int(round(tx * self.ts - self.cam_x + viewport.centerx))
        sy = int(round(ty * self.ts - self.cam_y + viewport.centery))
        return sx, sy

    def draw(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        *,
        path_queue: list[tuple[int, int]] | None = None,
        hover_tile: tuple[int, int] | None = None,
        show_automap: bool = False,
        floating_fx: list[dict[str, Any]] | None = None,
        combat_anim: Any = None,
    ) -> None:
        """Render the complete 2.5D claustrophobic dungeon into `viewport`."""
        if engine.player is None or engine.floor is None:
            return

        floor = engine.floor
        p = engine.player
        in_pit = floor.is_pit or p.in_a_pit
        active_biome_id, bcfg = engine.data.biome_for_floor(floor.level, in_pit=in_pit)
        pal = bcfg["palette"]
        ts = self.ts

        old_clip = surface.get_clip()
        surface.set_clip(viewport)
        backdrop = self.assets.get_backdrop(active_biome_id, viewport.width, viewport.height)
        if backdrop is not None:
            surface.blit(backdrop, viewport.topleft)
        else:
            surface.fill(tuple(pal["bg"]), viewport)

        visible = engine.visible_tiles
        explored = engine.explored_set()

        # Viewport-culled tile bounds (keeps 60 FPS even on 44x44+ maps)
        half_w = viewport.width // 2 + ts
        half_h = viewport.height // 2 + ts
        min_tx = max(0, int((self.cam_x - half_w) // ts))
        max_tx = min(floor.width - 1, int((self.cam_x + half_w) // ts) + 1)
        min_ty = max(0, int((self.cam_y - half_h) // ts))
        max_ty = min(floor.height - 1, int((self.cam_y + half_h) // ts) + 1)

        # Torchlight flicker parameters
        torch_radius = float(bcfg["torch_radius"]) + 0.12 * math.sin(self._time * 7.3) + 0.08 * math.cos(self._time * 13.1)
        dim_overlay = self._dim_overlay
        trim_col = tuple(pal["wall_trim"])
        dark_edge = (8, 7, 10)

        # 1. Draw Floor & 2.5D Masonry Walls (top-to-bottom painter's order)
        for ty in range(min_ty, max_ty + 1):
            for tx in range(min_tx, max_tx + 1):
                in_vis = (tx, ty) in visible
                in_exp = (tx, ty) in explored
                if not in_vis and not in_exp:
                    continue

                sx, sy = self.tile_to_screen(viewport, tx, ty)
                if floor.is_walkable(tx, ty):
                    tile_surf = self.assets.get_floor_tile(active_biome_id, tx=tx, ty=ty)
                    surface.blit(tile_surf, (sx, sy))
                    # Cast soft directional ambient-occlusion shadows from bordering walls
                    if ty > 0 and not floor.is_walkable(tx, ty - 1):
                        surface.blit(self._sh_north, (sx, sy))
                    if tx > 0 and not floor.is_walkable(tx - 1, ty):
                        surface.blit(self._sh_west, (sx, sy))
                    if tx + 1 < floor.width and not floor.is_walkable(tx + 1, ty):
                        surface.blit(self._sh_east, (sx + ts - 8, sy))
                else:
                    has_floor_below = (ty + 1 < floor.height) and floor.is_walkable(tx, ty + 1)
                    wall_surf = self.assets.get_wall_tile(
                        active_biome_id, has_floor_below=has_floor_below, tx=tx, ty=ty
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

                # Distance-based torchlight darkening for claustrophobic dread
                if not in_vis:
                    surface.blit(dim_overlay, (sx, sy))
                else:
                    dist = math.hypot(tx - self.visual_x, ty - self.visual_y)
                    shade_ratio = max(0.0, min(0.76, (dist / max(1.0, torch_radius)) ** 1.65 * 0.78))
                    if shade_ratio > 0.04:
                        self._shade_scratch.fill((8, 6, 10, int(255 * shade_ratio)))
                        surface.blit(self._shade_scratch, (sx, sy))

        # 2. Draw Hover Reticle & Queued 4-Way A* Path Dots (Exploration only)
        if engine.mode == GameMode.EXPLORING:
            if hover_tile is not None and hover_tile in (explored | visible) and floor.is_walkable(*hover_tile):
                hx, hy = self.tile_to_screen(viewport, hover_tile[0], hover_tile[1])
                pygame.draw.rect(surface, (195, 165, 105), (hx + 3, hy + 3, ts - 6, ts - 6), 2, border_radius=4)
            if path_queue:
                for px_t, py_t in path_queue:
                    sx, sy = self.tile_to_screen(viewport, px_t, py_t)
                    pygame.draw.circle(surface, (215, 185, 115), (sx + ts // 2, sy + ts // 2), 4)

        # 3. Draw Landmarks / Props (only if explored or visible)
        discovered = set(p.discovered_interactives)
        for lkey, (lx, ly) in floor.landmarks.items():
            if lkey in ("teleporter_landing", "elevator_landing", "pit_landing", "deaf_one_portal_gate"):
                continue
            if (lx, ly) not in (visible | explored):
                continue
            # Hide already-opened chests / demolished altars / vanquished one-time bosses
            if lkey == "treasure_chest" and f"level {floor.level} {'pit ' if floor.is_pit else ''}treasure chest" in discovered:
                continue
            if lkey == "quantum_treasure_chest" and f"level {floor.level} quantum treasure chest" in discovered:
                continue
            if lkey == "altar" and f"level {floor.level} altar" in discovered:
                continue
            if lkey in ("encounter_deaf_one_1", "encounter_deaf_one_2", "encounter_sikira", "encounter_the_party"):
                tag_map = {
                    "encounter_deaf_one_1": "deaf_one_1",
                    "encounter_deaf_one_2": "deaf_one_2",
                    "encounter_sikira": "encounter_sikira",
                    "encounter_the_party": "encounter_the_party",
                }
                if tag_map[lkey] in discovered:
                    continue
                # Story NPC spots ALWAYS render as the same eerie misty cast shadow (even up close — never a bullseye!)
                sx, sy = self.tile_to_screen(viewport, lx, ly)
                shimmer = int(round(math.sin(self._time * 2.4 + lx) * 1))
                surface.blit(self.assets.get_prop("shadow_unknown"), (sx, sy + shimmer))
                if (lx, ly) not in visible:
                    surface.blit(dim_overlay, (sx, sy))
                continue
            if lkey in ("elite_monster", "legendary_monster", "wicked_queen"):
                tag = "wicked_queen" if lkey == "wicked_queen" else f"level {floor.level} {'elite' if lkey == 'elite_monster' else 'legendary'}"
                if tag in discovered or (lx, ly) not in visible:
                    continue
                sx, sy = self.tile_to_screen(viewport, lx, ly)
                if engine.is_tile_identified(lx, ly):
                    if lkey == "wicked_queen":
                        boss_key = "queen_jannbrielle"
                    elif lkey == "legendary_monster":
                        boss_key = "wyvern_black"
                    else:
                        boss_key = "skeleton_king"
                    btok = self.assets.get_monster_sprite(boss_key)
                    surface.blit(btok, (sx + (ts - btok.get_width()) // 2, sy + ts - btok.get_height()))
                else:
                    shimmer = int(round(math.sin(self._time * 2.4 + lx) * 1))
                    surface.blit(self.assets.get_prop("shadow_unknown"), (sx, sy + shimmer))
                continue

            sx, sy = self.tile_to_screen(viewport, lx, ly)
            is_open_exit = (lkey == "exit" and engine.is_exit_cleared(floor.level))
            is_town_stairs = (lkey == "town_staircase")
            if lkey == "staircase" or is_open_exit or is_town_stairs or engine.is_tile_identified(lx, ly):
                if is_open_exit:
                    pulse = 0.55 + 0.45 * math.sin(self._time * 3.8)
                    glow = pygame.Surface((ts, ts), pygame.SRCALPHA)
                    pygame.draw.circle(glow, (105, 230, 245, int(60 + 55 * pulse)), (ts // 2, ts // 2), ts // 2 - 4, 2)
                    surface.blit(glow, (sx, sy))
                elif is_town_stairs:
                    pulse = 0.55 + 0.45 * math.sin(self._time * 3.0)
                    glow = pygame.Surface((ts, ts), pygame.SRCALPHA)
                    pygame.draw.circle(glow, (238, 198, 96, int(55 + 50 * pulse)), (ts // 2, ts // 2), ts // 2 - 3, 2)
                    surface.blit(glow, (sx, sy))
                prop_surf = self.assets.get_prop("staircase" if is_town_stairs else lkey)
                surface.blit(prop_surf, (sx, sy))
            else:
                shimmer = int(round(math.sin(self._time * 2.4 + lx) * 1))
                surface.blit(self.assets.get_prop("shadow_unknown"), (sx, sy + shimmer))
            if (lx, ly) not in visible:
                surface.blit(dim_overlay, (sx, sy))

        # 4. Draw Visible OSR Stocked Room Guardians (100% exact monster_id when identified; dark silhouette when far!)
        active_gpos = engine.active_guardian_pos if engine.mode in (GameMode.COMBAT, GameMode.PROMPT) else None
        for (gx, gy), ginfo in floor.guardians.items():
            if (gx, gy) not in visible or (gx, gy) == active_gpos:
                continue
            sx, sy = self.tile_to_screen(viewport, gx, gy)
            if engine.is_tile_identified(gx, gy):
                g_mid = ginfo.get("monster_id") or "orc_warrior"
                g_flip = (p.x < gx)
                self._draw_monster_token(
                    surface, sx, sy, g_mid, flip_x=g_flip, phase_seed=(gx * 1.3 + gy * 0.7), in_combat=False
                )
            else:
                shimmer = int(round(math.sin(self._time * 2.4 + gx) * 1))
                surface.blit(self.assets.get_prop("shadow_unknown"), (sx, sy + shimmer))

        # 4b. Draw Active Pursuing Monster if within visible torchlight
        if engine.pursuer is not None and engine.mode != GameMode.COMBAT:
            px_m, py_m = engine.pursuer["pos"]
            if (px_m, py_m) in visible:
                sx, sy = self.tile_to_screen(viewport, px_m, py_m)
                if engine.is_tile_identified(px_m, py_m):
                    p_flip = (p.x < px_m)
                    self._draw_monster_token(
                        surface, sx, sy, engine.pursuer["monster"], flip_x=p_flip, phase_seed=1.1, in_combat=True
                    )
                else:
                    shimmer = int(round(math.sin(self._time * 2.4 + px_m) * 1))
                    surface.blit(self.assets.get_prop("shadow_unknown"), (sx, sy + shimmer))

        # 5. Draw Player & Active Allies & Single Active Combat Monster
        psx, psy = self.tile_to_screen(viewport, self.visual_x, self.visual_y)
        # Smooth radial torch halo around player (14 soft concentric falloff steps)
        torch_col = tuple(pal["torch"])
        halo_r = int(ts * 2.1)
        halo = pygame.Surface((halo_r * 2, halo_r * 2), pygame.SRCALPHA)
        for step in range(14, 0, -1):
            frac = step / 14.0
            r = int(halo_r * frac)
            alpha = int(5 * (1.0 - frac * 0.72) + 2)
            pygame.draw.circle(halo, (*torch_col, alpha), (halo_r, halo_r), r)
        surface.blit(halo, (psx + ts // 2 - halo_r, psy + ts // 2 - halo_r))

        # Resolve combat monster tile first so player & foe face each other cleanly in battle
        m_tile: tuple[int, int] | None = None
        if engine.mode in (GameMode.COMBAT, GameMode.PROMPT) and engine.active_monster is not None:
            m_tile = self._resolve_combat_monster_tile(engine)
            self._set_facing(self._delta_to_dir8(m_tile[0] - p.x, m_tile[1] - p.y))

        # Allies trailing closely beside player (mirrored cleanly with party facing)
        ally_offsets = [(-22, 10), (22, 10), (-22, -12), (22, -12)]
        for idx, ally in enumerate(p.active_allies()):
            ox, oy = ally_offsets[idx % len(ally_offsets)]
            tok = self.assets.get_entity(f"ally.{ally.id}")
            small = pygame.transform.smoothscale(tok, (int(ts * 0.80), int(ts * 0.80)))
            if self.facing_left:
                small = pygame.transform.flip(small, True, False)
            if ally.retreating:
                small.set_alpha(110)
            surface.blit(small, (psx + ox + 5, psy + oy + 6))

        walk_f = self.current_walk_frame(engine)
        bx, by = self.wall_bump_offset_px()
        c_pose = ""
        lunge_x = lunge_y = 0
        if combat_anim is not None:
            c_pose, lunge_x, lunge_y = combat_anim.player_pose_and_offset()
        p_tok = self.assets.get_player_sprite(
            p, direction=self.facing_dir, walk_frame=walk_f, combat_pose=c_pose
        )
        surface.blit(
            p_tok,
            (psx + (ts - p_tok.get_width()) // 2 + bx + lunge_x, psy + ts - p_tok.get_height() + by + lunge_y),
        )

        # Resolve the single exact tile for the active combat monster (never duplicated, never overlapping player!)
        monster_screen_pos: tuple[int, int] | None = None
        if m_tile is not None and engine.active_monster is not None:
            m = engine.active_monster
            mx, my = self.tile_to_screen(viewport, m_tile[0], m_tile[1])
            monster_screen_pos = (mx, my)
            # Subtle crimson engagement ring beneath the active enemy
            pygame.draw.ellipse(surface, (190, 42, 52), (mx + 6, my + ts - 18, ts - 12, 12), 2)
            mon_flip = (p.x < m_tile[0])
            m_rx = m_ry = 0
            if combat_anim is not None:
                m_rx, m_ry, _ = combat_anim.monster_impact_offset()
            self._draw_monster_token(
                surface, mx, my, m, flip_x=mon_flip, phase_seed=0.4, in_combat=True, anim_dx=m_rx, anim_dy=m_ry
            )

        # 5b. Active Player Weapon Slash Arcs, Shield Block Sparks, and All 29 Quantum Spell VFX
        if combat_anim is not None:
            combat_anim.draw_world_vfx(surface, lambda tx, ty: self.tile_to_screen(viewport, tx, ty), ts)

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

        # 7. Claustrophobic Dark Edge Vignette
        vignette = self._get_vignette(viewport.width, viewport.height)
        surface.blit(vignette, viewport.topleft)

        # 8. Optional Tab Automap Overlay + Telengard-Style Crimson Pursuit Ring!
        hud_top_y = viewport.top + 14
        if show_automap:
            hud_top_y = self._draw_automap(surface, viewport, engine) + 10
        if engine.pursuer is not None:
            self._draw_pursuit_indicator(surface, viewport, engine, hud_top_y)

        surface.set_clip(old_clip)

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
    ) -> None:
        """Draw a dungeon monster token with profile-authentic float, hover, or grounded breathing."""
        from sauengard.gfx.monster_motion import motion_profile_for_monster, sample_monster_idle_motion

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

        # True spectral floaters & winged hoverers cast an anchored stone shadow underneath as they lift
        if pose.hover_shadow_scale > 0.0 and pose.hover_shadow_alpha > 0:
            sh_w = max(14, int(round(ts * 0.62 * pose.hover_shadow_scale)))
            sh_h = max(6, int(round(ts * 0.19 * pose.hover_shadow_scale)))
            sh_surf = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
            pygame.draw.ellipse(sh_surf, (6, 4, 10, pose.hover_shadow_alpha), (0, 0, sh_w, sh_h))
            surface.blit(sh_surf, (sx + (ts - sh_w) // 2 + anim_dx, sy + ts - sh_h - 4 + anim_dy))

        tok = (
            self.assets.get_monster_sprite(monster_or_key, flip_x=flip_x, breath_px=pose.breath_px)
            if pose.breath_px > 0
            else base_tok
        )
        surface.blit(
            tok,
            (
                sx + (ts - tok.get_width()) // 2 + anim_dx,
                sy + ts - tok.get_height() + pose.offset_y + anim_dy,
            ),
        )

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

    def _draw_automap(self, surface: pygame.Surface, viewport: pygame.Rect, engine: GameEngine) -> int:
        assert engine.floor is not None and engine.player is not None
        floor = engine.floor
        p = engine.player
        font = self._get_font()

        if floor.is_pit:
            msg = font.render("UNCHARTED PIT — NO MAP", True, (205, 165, 110))
            bw = max(210, msg.get_width() + 26)
            box = pygame.Rect(viewport.right - bw - 14, viewport.top + 14, bw, 42)
            ov = pygame.Surface(box.size, pygame.SRCALPHA)
            ov.fill((12, 10, 14, 224))
            surface.blit(ov, box.topleft)
            pygame.draw.rect(surface, (156, 128, 78), box, 2, border_radius=3)
            pygame.draw.rect(surface, (52, 43, 38), box.inflate(-5, -5), 1, border_radius=2)
            surface.blit(msg, (box.centerx - msg.get_width() // 2, box.centery - msg.get_height() // 2))
            return box.bottom

        cell = max(3, min(7, 210 // max(floor.width, floor.height)))
        mw, mh = floor.width * cell, floor.height * cell
        box = pygame.Rect(viewport.right - mw - 24, viewport.top + 14, mw + 12, mh + 26)
        ov = pygame.Surface(box.size, pygame.SRCALPHA)
        ov.fill((10, 9, 14, 218))
        surface.blit(ov, box.topleft)
        pygame.draw.rect(surface, (156, 128, 78), box, 2, border_radius=3)
        pygame.draw.rect(surface, (52, 43, 38), box.inflate(-5, -5), 1, border_radius=2)

        explored = engine.explored_set()
        ox, oy = box.x + 6, box.y + 20
        title = font.render(f"MAP — DEPTH {floor.level}", True, (205, 190, 160))
        surface.blit(title, (box.x + 8, box.y + 3))

        for (tx, ty) in explored:
            if floor.is_walkable(tx, ty):
                pygame.draw.rect(surface, (90, 86, 98), (ox + tx * cell, oy + ty * cell, cell, cell))
            else:
                pygame.draw.rect(surface, (36, 32, 40), (ox + tx * cell, oy + ty * cell, cell, cell))

        # Highlight staircase (amber), rare town_staircase (bright gold), exit (cyan), and player (crimson)
        exit_cleared = engine.is_exit_cleared(floor.level)
        if "staircase" in floor.landmarks and floor.landmarks["staircase"] in explored:
            sx, sy = floor.landmarks["staircase"]
            pygame.draw.rect(surface, (210, 170, 75), (ox + sx * cell, oy + sy * cell, cell, cell))
        if "town_staircase" in floor.landmarks and floor.landmarks["town_staircase"] in explored:
            ux, uy = floor.landmarks["town_staircase"]
            pygame.draw.rect(surface, (255, 224, 110), (ox + ux * cell - 1, oy + uy * cell - 1, cell + 2, cell + 2))
        if "exit" in floor.landmarks and (exit_cleared or floor.landmarks["exit"] in explored):
            ex, ey = floor.landmarks["exit"]
            ecx = ox + ex * cell + cell // 2
            ecy = oy + ey * cell + cell // 2
            if exit_cleared:
                # Pulsing cyan-gold diamond beacon so the player can always navigate back to the unsealed exit!
                pulse = 0.5 + 0.5 * math.sin(self._time * 4.5)
                ring_r = max(cell + 1, int(round(cell + 2 + pulse * 2)))
                ring_col = (int(95 + 145 * pulse), int(225 + 25 * pulse), 255)
                pygame.draw.circle(surface, ring_col, (ecx, ecy), ring_r, 2)
                diamond = [
                    (ecx, ecy - max(3, cell // 2 + 1)),
                    (ecx + max(3, cell // 2 + 1), ecy),
                    (ecx, ecy + max(3, cell // 2 + 1)),
                    (ecx - max(3, cell // 2 + 1), ecy),
                ]
                pygame.draw.polygon(surface, (110, 245, 255), diamond)
                pygame.draw.polygon(surface, (245, 215, 115), diamond, 1)
            else:
                pygame.draw.rect(surface, (105, 220, 235), (ox + ex * cell, oy + ey * cell, cell, cell))
        pygame.draw.rect(surface, (240, 65, 65), (ox + p.x * cell, oy + p.y * cell, cell, cell))

        if exit_cleared and "exit" in floor.landmarks:
            lbl = font.render(f"EXIT TO DEPTH {floor.level + 1} OPEN", True, (150, 240, 252))
            badge_w = max(box.width, lbl.get_width() + 32)
            badge_r = pygame.Rect(box.right - badge_w, box.bottom + 4, badge_w, 22)
            ov_b = pygame.Surface(badge_r.size, pygame.SRCALPHA)
            ov_b.fill((12, 22, 28, 220))
            surface.blit(ov_b, badge_r.topleft)
            pygame.draw.rect(surface, (105, 230, 245), badge_r, 1, border_radius=3)
            # Small diamond icon + clear label
            dx, dy = badge_r.x + 12, badge_r.centery
            pygame.draw.polygon(surface, (110, 245, 255), [(dx, dy - 4), (dx + 4, dy), (dx, dy + 4), (dx - 4, dy)])
            surface.blit(lbl, (badge_r.x + 22, badge_r.centery - lbl.get_height() // 2))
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
        pygame.draw.rect(surface, (156, 128, 78), box.inflate(-5, -5), 1, border_radius=2)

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
            pygame.draw.circle(surface, (232, 196, 112) if filled else (46, 32, 38), (pip_x + i * 14, box.y + 36), 4)
            pygame.draw.circle(surface, (210, 175, 110), (pip_x + i * 14, box.y + 36), 4, 1)
