"""2.5D Tristram-style walkable Town Renderer for Sauengard (Fieldenberg & future towns).

Design principles:
- 100% data-driven & extensible: renders ANY `TownMap` loaded from `data/towns/*.json`
  using assets registered in `assets/manifest.json` ("town" section). Adding a new
  building, outdoor NPC, lantern, tree, or whole town requires zero renderer changes.
- Reuses Sauengard's exact 8-way hero walking sprite pipeline, single-file ally trail,
  and smooth 3.6 tiles/sec glide speed so moving between dungeon and town feels unified.
- Grimdark alpine atmosphere: damp cobblestones, pine-needle moss, flickering street
  lanterns, warm forge & tavern light pools, violet apothecary glow, chimney smoke,
  drifting mountain mist, live swirling Town Portal in the square, and ornate hover
  nameplates.
"""

from __future__ import annotations

import math
from typing import Any

import pygame

from sauengard.core.engine import GameEngine
from sauengard.core.town import TownBuilding, TownMap, TownNPC
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.ui_theme import BORDER_GOLD, TEXT_BONE, TEXT_GOLD, TEXT_MUTED, FontSet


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
    """Renders any navigable data-driven TownMap with 2.5D Y-sorted buildings, NPCs, & hero."""

    GLIDE_SPEED: float = 3.6  # Tiles/sec — identical to DungeonRenderer

    def __init__(self, assets: AssetManager, fonts: FontSet) -> None:
        self.assets = assets
        self.fonts = fonts
        self.ts: int = assets.tile_size

        self.visual_x: float = 12.0
        self.visual_y: float = 11.0
        self.cam_x: float = 12.0 * self.ts
        self.cam_y: float = 11.0 * self.ts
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

        # Cached screen hit-boxes from the last rendered frame for pixel-accurate clicking/hovering
        self._building_rects: list[tuple[pygame.Rect, TownBuilding]] = []
        self._npc_rects: list[tuple[pygame.Rect, TownNPC]] = []
        self._portal_rect: pygame.Rect | None = None

        # Pre-baked radial light sprite cache: (rgb, radius) -> Surface
        self._light_cache: dict[tuple[tuple[int, int, int], int], pygame.Surface] = {}
        self._tiny_font: pygame.font.Font | None = None

    def _get_tiny_font(self) -> pygame.font.Font:
        if self._tiny_font is None:
            self._tiny_font = pygame.font.SysFont("georgia,dejavuserif,serif", 12, bold=True)
        return self._tiny_font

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

    def snap_to_player(self, engine: GameEngine) -> None:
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
        self._ally_visual_pos.clear()
        self._ally_facing_dir.clear()
        self._ally_facing_left.clear()
        self._ally_walk_phase.clear()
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
        if self.is_gliding(engine) or self._step_hold > 0.0:
            return int(self._walk_phase) % 4
        return 0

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
            picked = (p.town_x, p.town_y)
            for pt in candidates:
                if pt not in used:
                    picked = pt
                    used.add(pt)
                    break
            targets[ally.id] = picked
        return targets

    def update(self, engine: GameEngine, dt: float) -> float:
        """Advance smooth hero glide, ally trail, and ambient town clock; returns leftover dt."""
        self._time += dt
        if self._bump_timer > 0.0:
            self._bump_timer = max(0.0, self._bump_timer - dt)
        if engine.player is None:
            return 0.0

        p = engine.player
        if self._last_town_id != engine.town.id:
            self.snap_to_player(engine)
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
            self._trail.insert(0, cur_tile)
            if len(self._trail) > 12:
                self._trail = self._trail[:12]
            self._last_player_tile = cur_tile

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
                self._walk_phase = (self._walk_phase + used_dt * 11.5) % 4.0
                self._step_hold = 0.09
            else:
                self.visual_x += (dx / dist) * step
                self.visual_y += (dy / dist) * step
                self._walk_phase = (self._walk_phase + dt * 11.5) % 4.0
                self._step_hold = 0.09
        else:
            if self._step_hold > 0.0:
                self._step_hold = max(0.0, self._step_hold - dt)
                if self._step_hold <= 0.0:
                    self._walk_phase = 0.0

        # Smooth camera centered on hero
        target_cx = self.visual_x * self.ts + self.ts * 0.5
        target_cy = self.visual_y * self.ts + self.ts * 0.5
        self.cam_x = target_cx
        self.cam_y = target_cy

        # Update trailing allies
        ally_targets = self._compute_ally_targets(engine)
        for ally in p.active_allies():
            tx, ty = ally_targets.get(ally.id, (p.town_x, p.town_y))
            pos = self._ally_visual_pos.get(ally.id)
            if pos is None:
                self._ally_visual_pos[ally.id] = [float(tx), float(ty)]
                self._ally_facing_dir[ally.id] = self.facing_dir
                self._ally_facing_left[ally.id] = self.facing_left
                self._ally_walk_phase[ally.id] = 0.0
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
                self._ally_walk_phase[ally.id] = (self._ally_walk_phase.get(ally.id, 0.0) + dt * 11.0) % 4.0
            else:
                self._ally_walk_phase[ally.id] = 0.0

        return leftover_dt

    def _clamped_camera(self, viewport: pygame.Rect, town: TownMap) -> tuple[float, float]:
        """Keep the camera cleanly centered on the hero while clamping smoothly to town margins."""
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
        return cx, cy

    def tile_to_screen(self, viewport: pygame.Rect, town: TownMap, tx: float, ty: float) -> tuple[int, int]:
        cx, cy = self._clamped_camera(viewport, town)
        sx = int(round(viewport.centerx + (tx * self.ts - cx)))
        sy = int(round(viewport.centery + (ty * self.ts - cy)))
        return sx, sy

    def screen_to_tile(self, viewport: pygame.Rect, town: TownMap, pos: tuple[int, int]) -> tuple[int, int] | None:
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

    def pick_town_target(
        self,
        viewport: pygame.Rect,
        pos: tuple[int, int],
        engine: GameEngine,
    ) -> tuple[tuple[int, int] | None, str, Any]:
        """Pixel-accurate hit-testing for Town Portal, NPCs, Buildings, or walkable tiles."""
        if not viewport.collidepoint(pos) or engine.player is None:
            return None, "none", None
        town = engine.town
        p = engine.player

        # 1. Live shimmering Town Portal takes top priority when active
        if p.town_portal_exists and self._portal_rect is not None and self._portal_rect.collidepoint(pos):
            return town.portal_tile, "portal", None

        # 2. Outdoor NPCs (front-to-back order)
        for rect, npc in reversed(self._npc_rects):
            if rect.collidepoint(pos):
                return (npc.x, npc.y), "npc", npc

        # 3. Interactive buildings & landmarks (front-to-back order)
        for rect, bldg in reversed(self._building_rects):
            if rect.collidepoint(pos):
                return town.nearest_walkable_door(bldg, (p.town_x, p.town_y)), "building", bldg

        # 4. Tile fallback (including doorway thresholds & building footprints)
        tile = self.screen_to_tile(viewport, town, pos)
        if tile is None:
            return None, "none", None
        if p.town_portal_exists and tile == town.portal_tile:
            return tile, "portal", None
        npc = town.npc_at_click(tile[0], tile[1])
        if npc is not None:
            return tile, "npc", npc
        bldg = town.building_at_click(tile[0], tile[1])
        if bldg is not None:
            return town.nearest_walkable_door(bldg, (p.town_x, p.town_y)), "building", bldg
        return tile, "tile", None

    def _get_radial_light(self, rgb: tuple[int, int, int], radius: int) -> pygame.Surface:
        r = max(16, int(radius))
        key = (rgb, r)
        cached = self._light_cache.get(key)
        if cached is not None:
            return cached
        surf = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
        steps = 16
        for i in range(steps, 0, -1):
            frac = i / float(steps)
            cur_r = int(r * frac)
            # Soft quadratic falloff for realistic warm torch/lantern pools
            intensity = ((1.0 - frac) ** 1.45) * 0.42
            col = (
                int(min(255, rgb[0] * intensity)),
                int(min(255, rgb[1] * intensity)),
                int(min(255, rgb[2] * intensity)),
                255,
            )
            pygame.draw.circle(surf, col, (r, r), cur_r)
        self._light_cache[key] = surf
        return surf

    def _draw_live_town_portal(
        self,
        surface: pygame.Surface,
        cx: int,
        cy: int,
        hovered: bool,
    ) -> pygame.Rect:
        """Render the swirling sapphire-cyan Diablo-style Town Portal hovering above the plaza ring."""
        t = self._time
        ts = self.ts
        pulse = 0.88 + 0.12 * math.sin(t * 4.8)
        rx = int(ts * 0.48 * pulse)
        ry = int(ts * 0.78 * pulse)
        py = cy - int(ts * 0.42)

        # Additive floor light bloom on cobblestones
        light = self._get_radial_light((72, 185, 255), int(ts * 2.15))
        surface.blit(light, (cx - light.get_width() // 2, cy - light.get_height() // 2), special_flags=pygame.BLEND_RGB_ADD)

        # Volumetric swirling ellipse portal core
        pw, ph = rx * 2 + 24, ry * 2 + 24
        psurf = pygame.Surface((pw, ph), pygame.SRCALPHA)
        pcx, pcy = pw // 2, ph // 2
        for layer, (col, scale) in enumerate((
            ((24, 92, 210, 95), 1.18),
            ((48, 152, 245, 145), 1.02),
            ((118, 214, 255, 195), 0.80),
            ((210, 246, 255, 225), 0.50),
        )):
            lrx = max(4, int(rx * scale))
            lry = max(6, int(ry * scale))
            pygame.draw.ellipse(psurf, col, (pcx - lrx, pcy - lry, lrx * 2, lry * 2))

        # Spiraling vortex ribbons
        for arm in range(5):
            base_a = t * 3.4 + arm * (2.0 * math.pi / 5.0)
            pts: list[tuple[int, int]] = []
            for seg in range(10):
                u = seg / 9.0
                ang = base_a + u * 2.8
                rad = (1.0 - u * 0.78)
                px_p = pcx + int(math.cos(ang) * rx * rad * 0.92)
                py_p = pcy + int(math.sin(ang) * ry * rad * 0.92)
                pts.append((px_p, py_p))
            if len(pts) >= 2:
                pygame.draw.lines(psurf, (220, 248, 255, 185), False, pts, 2)

        # Orbiting scroll-gold & cyan sparks
        for i in range(10):
            ang = t * 2.6 + i * 0.628
            rad = 0.72 + 0.30 * math.sin(t * 3.1 + i)
            sx = pcx + int(math.cos(ang) * rx * rad)
            sy = pcy + int(math.sin(ang) * ry * rad)
            scol = (255, 232, 168, 230) if i % 3 == 0 else (175, 236, 255, 220)
            pygame.draw.circle(psurf, scol, (sx, sy), 2)

        if hovered:
            pygame.draw.ellipse(psurf, (255, 236, 178, 220), (pcx - rx - 3, pcy - ry - 3, (rx + 3) * 2, (ry + 3) * 2), 2)

        surface.blit(psurf, (cx - pcx, py - pcy))
        return pygame.Rect(cx - rx - 8, py - ry - 6, (rx + 8) * 2, (ry + 6) * 2 + 12)

    def _draw_street_lantern(self, surface: pygame.Surface, sx: int, sy: int) -> None:
        """Render a grimdark wrought-iron Fieldenberg street lantern with flickering flame."""
        ts = self.ts
        cx = sx + ts // 2
        base_y = sy + ts - 8
        flicker = 0.88 + 0.12 * math.sin(self._time * 9.3 + sx * 0.11 + sy * 0.07)

        # Warm light pool on cobbles
        lrad = int(ts * (1.75 + 0.14 * flicker))
        light = self._get_radial_light((255, 168, 72), lrad)
        surface.blit(light, (cx - lrad, base_y - lrad - 12), special_flags=pygame.BLEND_RGB_ADD)

        # Ground contact shadow
        sh = pygame.Surface((26, 10), pygame.SRCALPHA)
        pygame.draw.ellipse(sh, (5, 5, 8, 130), (0, 0, 26, 10))
        surface.blit(sh, (cx - 13, base_y - 5))

        # Wrought-iron post, crossbar, and lantern cage
        post_top = base_y - 48
        pygame.draw.line(surface, (30, 32, 36), (cx, base_y), (cx, post_top), 4)
        pygame.draw.line(surface, (62, 66, 74), (cx - 1, base_y - 2), (cx - 1, post_top + 2), 1)
        pygame.draw.rect(surface, (26, 28, 32), (cx - 6, base_y - 4, 12, 5))
        # Curved iron arm
        pygame.draw.line(surface, (36, 38, 44), (cx, post_top + 4), (cx + 10, post_top + 4), 2)
        # Lantern housing & warm amber glass
        lx, ly = cx + 9, post_top + 7
        pygame.draw.polygon(surface, (32, 34, 40), [(lx - 5, ly), (lx + 5, ly), (lx, ly - 5)])
        flame_col = (255, int(195 * flicker + 35), int(92 * flicker + 20))
        pygame.draw.rect(surface, flame_col, (lx - 4, ly, 8, 10))
        pygame.draw.rect(surface, (42, 40, 44), (lx - 4, ly, 8, 10), 1)
        pygame.draw.circle(surface, (255, 245, 200), (lx, ly + 5), 2)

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
    ) -> None:
        """Render a crisp, unobtrusive carved-brass medieval town nameplate."""
        font = self.fonts.small if prominent else self._get_tiny_font()
        t_surf = font.render(title, True, TEXT_BONE if prominent else (228, 214, 184))
        sub_surf = self._get_tiny_font().render(subtitle, True, TEXT_MUTED) if (prominent and subtitle) else None

        pad_x = 10 if prominent else 7
        pad_y = 4 if prominent else 2
        bw = max(t_surf.get_width(), sub_surf.get_width() if sub_surf else 0) + pad_x * 2
        bh = t_surf.get_height() + (sub_surf.get_height() + 2 if sub_surf else 0) + pad_y * 2

        bx = max(viewport.x + 6, min(viewport.right - bw - 6, cx - bw // 2))
        by = max(viewport.y + 8, min(viewport.bottom - bh - 8, top_y - bh))

        plate = pygame.Surface((bw, bh), pygame.SRCALPHA)
        bg_alpha = 228 if prominent else 156
        border_alpha = 235 if prominent else 145
        pygame.draw.rect(plate, (14, 12, 16, bg_alpha), (0, 0, bw, bh), border_radius=4)
        pygame.draw.rect(plate, (*accent, border_alpha), (0, 0, bw, bh), 2 if prominent else 1, border_radius=4)
        surface.blit(plate, (bx, by))
        surface.blit(t_surf, (bx + (bw - t_surf.get_width()) // 2, by + pad_y))
        if sub_surf is not None:
            surface.blit(sub_surf, (bx + (bw - sub_surf.get_width()) // 2, by + pad_y + t_surf.get_height() + 2))

    def draw(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        *,
        mouse_pos: tuple[int, int] = (-1, -1),
        path_queue: list[tuple[int, int]] | None = None,
        hover_info: tuple[tuple[int, int] | None, str, Any] | None = None,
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

        # 1. Ground terrain pass (pine-needle moss, damp medieval cobbles, plaza stone)
        for ty in range(town.height):
            for tx in range(town.width):
                sx, sy = self.tile_to_screen(viewport, town, tx, ty)
                if sx + ts < viewport.x or sx > viewport.right or sy + ts < viewport.y or sy > viewport.bottom:
                    continue
                ch = town.terrain_at(tx, ty)
                if ch in (".", "s"):
                    tile = self.assets.get_town_tile("tile_cobble", tx=tx, ty=ty)
                    surface.blit(tile, (sx, sy))
                    if ch == "s":
                        # Slightly lighter weathered granite wash for the central town square
                        tint = pygame.Surface((ts, ts), pygame.SRCALPHA)
                        tint.fill((220, 212, 198, 20))
                        surface.blit(tint, (sx, sy))
                    # Soft organic moss fringe along edges adjacent to grass/forest so cobbles blend naturally
                    edge_fade = None
                    for edx, edy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                        if town.terrain_at(tx + edx, ty + edy) not in (".", "s"):
                            if edge_fade is None:
                                edge_fade = pygame.Surface((ts, ts), pygame.SRCALPHA)
                            if edy == -1:
                                pygame.draw.rect(edge_fade, (24, 30, 20, 95), (0, 0, ts, 5))
                                pygame.draw.rect(edge_fade, (24, 30, 20, 42), (0, 5, ts, 5))
                            elif edy == 1:
                                pygame.draw.rect(edge_fade, (24, 30, 20, 95), (0, ts - 5, ts, 5))
                                pygame.draw.rect(edge_fade, (24, 30, 20, 42), (0, ts - 10, ts, 5))
                            elif edx == -1:
                                pygame.draw.rect(edge_fade, (24, 30, 20, 95), (0, 0, 5, ts))
                                pygame.draw.rect(edge_fade, (24, 30, 20, 42), (5, 0, 5, ts))
                            elif edx == 1:
                                pygame.draw.rect(edge_fade, (24, 30, 20, 95), (ts - 5, 0, 5, ts))
                                pygame.draw.rect(edge_fade, (24, 30, 20, 42), (ts - 10, 0, 5, ts))
                    if edge_fade is not None:
                        surface.blit(edge_fade, (sx, sy))
                else:
                    tile = self.assets.get_town_tile("tile_grass", tx=tx, ty=ty)
                    surface.blit(tile, (sx, sy))
                    if ch == "#":
                        # Deep shadowed alpine forest rim around village perimeter
                        rim = pygame.Surface((ts, ts), pygame.SRCALPHA)
                        rim.fill((4, 8, 6, 120))
                        surface.blit(rim, (sx, sy))

        # 2. Carved granite plaza portal circle around town.portal_tile
        ptx, pty = town.portal_tile
        psx, psy = self.tile_to_screen(viewport, town, ptx, pty)
        pcx, pcy = psx + ts // 2, psy + ts // 2
        ring_r = int(ts * 0.72)
        pygame.draw.ellipse(
            surface,
            (86, 84, 78),
            (pcx - ring_r, pcy - int(ring_r * 0.62), ring_r * 2, int(ring_r * 1.24)),
            3,
        )
        inner_col = (94, 196, 255) if p.town_portal_exists else (68, 76, 86)
        pygame.draw.ellipse(
            surface,
            inner_col,
            (pcx - ring_r + 7, pcy - int(ring_r * 0.62) + 5, (ring_r - 7) * 2, int(ring_r * 1.24) - 10),
            2,
        )

        # 3. Subtle doorway threshold highlights & A* walk path breadcrumbs
        for b in town.buildings:
            lcol = b.light_rgb or b.accent_rgb
            for dtx, dty in b.door_tiles:
                dsx, dsy = self.tile_to_screen(viewport, town, dtx, dty)
                if dsx + ts < viewport.x or dsx > viewport.right or dsy + ts < viewport.y or dsy > viewport.bottom:
                    continue
                glow = pygame.Surface((ts, ts), pygame.SRCALPHA)
                pulse = 0.78 + 0.22 * math.sin(self._time * 3.2 + dtx)
                pygame.draw.ellipse(
                    glow,
                    (lcol[0], lcol[1], lcol[2], int(34 * pulse)),
                    (6, 14, ts - 12, ts - 22),
                )
                surface.blit(glow, (dsx, dsy))

        if path_queue:
            for idx, (qx, qy) in enumerate(path_queue):
                qsx, qsy = self.tile_to_screen(viewport, town, qx, qy)
                rad = 5 if idx == len(path_queue) - 1 else 3
                pygame.draw.circle(surface, (230, 198, 122), (qsx + ts // 2, qsy + ts // 2), rad)

        # 4. Warm building light pools on cobblestones (additive ground spill)
        for b in town.buildings:
            if b.light_rgb is None:
                continue
            lx = b.x + b.w * b.light_offset_tiles[0]
            ly = b.y + b.h * b.light_offset_tiles[1]
            lsx, lsy = self.tile_to_screen(viewport, town, lx, ly)
            flick = 0.90 + 0.10 * math.sin(self._time * 7.2 + b.x * 0.9)
            rad = int(ts * (2.65 if b.w >= 3 else 1.65) * flick)
            light = self._get_radial_light(b.light_rgb, rad)
            surface.blit(light, (lsx - rad, lsy - rad), special_flags=pygame.BLEND_RGB_ADD)

        # 5. Y-depth-sorted render queue: Buildings, Props (Pines & Lanterns), Portal, NPCs, Allies, Hero
        hover_tile, hover_kind, hover_obj = hover_info if hover_info is not None else (None, "none", None)
        draw_queue: list[tuple[float, int, str, Any]] = []

        for b in town.buildings:
            draw_queue.append((b.sort_y + 0.15, 5, "building", b))
        for pr in town.props:
            draw_queue.append((float(pr.y) + 0.08, 3, "prop", pr))
        for npc in town.npcs:
            draw_queue.append((float(npc.y) + 0.18, 8, "npc", npc))
        if p.town_portal_exists:
            draw_queue.append((float(pty) + 0.12, 6, "portal", None))
        for idx, ally in enumerate(p.active_allies()):
            apos = self._ally_visual_pos.get(ally.id, [float(p.town_x), float(p.town_y)])
            draw_queue.append((apos[1] + 0.20, 9 + idx, "ally", (ally, apos[0], apos[1])))
        draw_queue.append((self.visual_y + 0.22, 20, "player", None))

        draw_queue.sort(key=lambda item: (item[0], item[1]))

        self._building_rects = []
        self._npc_rects = []
        self._portal_rect = None
        nameplate_queue: list[tuple[int, int, str, str, tuple[int, int, int], bool]] = []

        for _, _, kind, obj in draw_queue:
            if kind == "building":
                b: TownBuilding = obj
                target_w = int(round(b.w * ts * b.render_scale))
                target_h = int(round((b.h + (1.45 if b.w >= 3 else 1.15)) * ts * b.render_scale))
                spr = self.assets.get_town_sprite(b.sprite, target_w, target_h)
                fx0, fy0 = self.tile_to_screen(viewport, town, b.x, b.y)
                foot_cx = fx0 + (b.w * ts) // 2
                foot_bottom = fy0 + b.h * ts + b.render_offset_y_px
                is_hov = (hover_kind == "building" and hover_obj is b)

                # Grounded foundation shadow
                sh_w = int(max(ts, b.w * ts * 1.06))
                sh_h = int(max(18, b.h * ts * 0.42))
                sh = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
                pygame.draw.ellipse(sh, (4, 4, 8, 138), (0, 0, sh_w, sh_h))
                surface.blit(sh, (foot_cx - sh_w // 2, foot_bottom - sh_h + 6))

                if spr is not None:
                    dx = foot_cx - spr.get_width() // 2
                    dy = foot_bottom - spr.get_height()
                    surface.blit(spr, (dx, dy))
                    rect = pygame.Rect(dx, dy, spr.get_width(), spr.get_height())
                    # Chimney woodsmoke / forge embers
                    if b.chimney_offset_tiles is not None:
                        ch_x = dx + int(spr.get_width() * b.chimney_offset_tiles[0])
                        ch_y = dy + int(spr.get_height() * b.chimney_offset_tiles[1])
                        is_forge = (b.action == "blacksmith")
                        for puff in range(4):
                            phase = (self._time * 0.55 + puff * 0.25) % 1.0
                            px_s = ch_x + int(math.sin(self._time * 1.6 + puff * 2.1) * 8 * phase) + int(phase * 10)
                            py_s = ch_y - int(phase * 46)
                            prad = int(5 + phase * 11)
                            palpha = int((1.0 - phase) * 62)
                            ps = pygame.Surface((prad * 2 + 2, prad * 2 + 2), pygame.SRCALPHA)
                            pygame.draw.circle(ps, (130, 134, 146, palpha), (prad + 1, prad + 1), prad)
                            surface.blit(ps, (px_s - prad, py_s - prad))
                            if is_forge and puff % 2 == 0:
                                ex = ch_x + int(math.cos(self._time * 4.5 + puff) * 14 * phase)
                                ey = ch_y - int(phase * 38)
                                pygame.draw.circle(surface, (255, 178, 72), (ex, ey), 2)
                else:
                    rect = pygame.Rect(fx0, fy0, b.w * ts, b.h * ts)
                    pygame.draw.rect(surface, (52, 42, 36), rect, border_radius=6)
                    pygame.draw.rect(surface, b.accent_rgb, rect, 2, border_radius=6)

                if is_hov:
                    # Subtle golden focus bracket beneath building doorway
                    pygame.draw.rect(surface, (*b.accent_rgb, 180), rect.inflate(4, 4), 1, border_radius=6)

                vis_rect = rect.clip(viewport)
                if vis_rect.width > 0 and vis_rect.height > 0:
                    self._building_rects.append((vis_rect, b))
                # Always show subtle landmark tags on primary buildings (or prominent full subtitle on hover!)
                if is_hov or b.w >= 3:
                    nameplate_queue.append((
                        foot_cx,
                        rect.y + 8,
                        b.name,
                        b.subtitle if is_hov else "",
                        b.accent_rgb,
                        is_hov,
                    ))

            elif kind == "prop":
                pr = obj
                psx_p, psy_p = self.tile_to_screen(viewport, town, pr.x, pr.y)
                if pr.kind == "lantern":
                    self._draw_street_lantern(surface, psx_p, psy_p)
                elif pr.kind == "pine":
                    tw = int(round(ts * 1.95 * pr.scale))
                    th = int(round(ts * 3.10 * pr.scale))
                    spr = self.assets.get_town_sprite("prop_pine", tw, th)
                    if spr is not None:
                        sway = int(round(math.sin(self._time * 1.3 + pr.x * 0.7 + pr.y * 0.4) * 1.5))
                        sh = pygame.Surface((int(ts * 1.25), int(ts * 0.36)), pygame.SRCALPHA)
                        pygame.draw.ellipse(sh, (4, 6, 6, 130), (0, 0, sh.get_width(), sh.get_height()))
                        surface.blit(sh, (psx_p + (ts - sh.get_width()) // 2, psy_p + ts - sh.get_height() + 4))
                        surface.blit(
                            spr,
                            (psx_p + (ts - spr.get_width()) // 2 + sway, psy_p + ts - spr.get_height() + 8),
                        )

            elif kind == "portal":
                is_hov = (hover_kind == "portal")
                self._portal_rect = self._draw_live_town_portal(surface, pcx, pcy, hovered=is_hov)
                nameplate_queue.append((
                    pcx,
                    self._portal_rect.y - 2,
                    f"Town Portal  →  Depth {p.dungeon_level}",
                    "Walk through or click to return to the dungeon" if is_hov else "",
                    (118, 214, 255),
                    is_hov,
                ))

            elif kind == "npc":
                npc: TownNPC = obj
                nsx, nsy = self.tile_to_screen(viewport, town, npc.x, npc.y)
                is_hov = (hover_kind == "npc" and hover_obj is npc)
                bob = int(round(math.sin(self._time * 2.5 + npc.x) * 1.2))
                spr = self.assets.get_town_sprite(
                    npc.sprite, int(ts * 1.35), int(ts * 1.68), flip_x=npc.facing_left
                )
                sh = pygame.Surface((int(ts * 0.62), int(ts * 0.22)), pygame.SRCALPHA)
                pygame.draw.ellipse(sh, (6, 4, 10, 140), (0, 0, sh.get_width(), sh.get_height()))
                surface.blit(sh, (nsx + (ts - sh.get_width()) // 2, nsy + ts - sh.get_height() - 2))
                if spr is not None:
                    dx = nsx + (ts - spr.get_width()) // 2
                    dy = nsy + ts - spr.get_height() + 6 + bob
                    surface.blit(spr, (dx, dy))
                    nrect = pygame.Rect(dx - 4, dy - 4, spr.get_width() + 8, spr.get_height() + 8)
                else:
                    nrect = pygame.Rect(nsx + 8, nsy + 4, ts - 16, ts - 8)
                    pygame.draw.ellipse(surface, npc.accent_rgb, nrect)
                self._npc_rects.append((nrect, npc))
                if is_hov:
                    nameplate_queue.append((
                        nsx + ts // 2,
                        nrect.y - 2,
                        npc.name,
                        npc.title,
                        npc.accent_rgb,
                        True,
                    ))

            elif kind == "ally":
                ally, ax, ay = obj
                asx, asy = self.tile_to_screen(viewport, town, ax, ay)
                a_dir = self._ally_facing_dir.get(ally.id, self.facing_dir)
                a_flip = self._ally_facing_left.get(ally.id, self.facing_left)
                a_wf = int(self._ally_walk_phase.get(ally.id, 0.0)) % 4
                spr = self.assets.get_ally_sprite(ally.id, flip_x=a_flip, direction=a_dir, walk_frame=a_wf)
                sh_scale = 0.66 if ally.id in ("magnus", "torbron") else 0.56
                sh = pygame.Surface((int(ts * sh_scale), int(ts * 0.19)), pygame.SRCALPHA)
                pygame.draw.ellipse(sh, (6, 4, 10, 128), (0, 0, sh.get_width(), sh.get_height()))
                surface.blit(sh, (asx + (ts - sh.get_width()) // 2, asy + ts - sh.get_height() - 3))
                foot_pad = int(round(spr.get_height() * (16.0 / 224.0)))
                surface.blit(spr, (asx + (ts - spr.get_width()) // 2, asy + ts - spr.get_height() + foot_pad - 2))

            elif kind == "player":
                hsx, hsy = self.tile_to_screen(viewport, town, self.visual_x, self.visual_y)
                bx, by = self._wall_bump_offset_px()
                wf = self.current_walk_frame(engine)
                p_tok = self.assets.get_player_sprite(p, direction=self.facing_dir, walk_frame=wf)
                sh = pygame.Surface((int(ts * 0.64), int(ts * 0.21)), pygame.SRCALPHA)
                pygame.draw.ellipse(sh, (6, 4, 10, 138), (0, 0, sh.get_width(), sh.get_height()))
                surface.blit(sh, (hsx + (ts - sh.get_width()) // 2 + bx, hsy + ts - sh.get_height() - 3 + by))
                surface.blit(
                    p_tok,
                    (hsx + (ts - p_tok.get_width()) // 2 + bx, hsy + ts - p_tok.get_height() + by),
                )

        # 6. Subtle drifting alpine mountain mist wisps across viewport
        for idx in range(5):
            mx = viewport.x + int(((self._time * (9 + idx * 3) + idx * 240) % (viewport.width + 260)) - 130)
            my = viewport.y + 38 + idx * int(viewport.height * 0.19)
            mw, mh = 220 + idx * 25, 34
            mist = pygame.Surface((mw, mh), pygame.SRCALPHA)
            pygame.draw.ellipse(mist, (165, 185, 196, 16), (0, 0, mw, mh))
            surface.blit(mist, (mx, my))

        # 7. Subtle town vignette framing edges + top-priority crisp nameplates
        # Draw non-prominent tags first, then prominent hovered tag on top so nothing obscures hover info
        for cx_n, ty_n, ttl, sub, acc, prom in sorted(nameplate_queue, key=lambda n: int(n[5])):
            self._draw_nameplate(surface, viewport, cx_n, ty_n, ttl, sub, accent=acc, prominent=prom)

        surface.set_clip(prev_clip)
