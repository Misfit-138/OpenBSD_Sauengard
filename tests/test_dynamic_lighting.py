"""Unit & integration tests for 2D dynamic lighting, visibility polygons, and soft fog-of-war."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import pygame
import pytest

from sauengard.core.data_loader import load_game_data
from sauengard.core.engine import GameEngine
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.lighting import (
    DungeonLightingEngine,
    compute_visibility_polygon,
    extract_local_occluder_segments,
)
from sauengard.gfx.renderer import DungeonRenderer


@dataclass
class _StubFloor:
    """Minimal synthetic dungeon floor for exact geometric occlusion and caching tests."""

    grid: list[list[str]]
    floor_key: str = "stub_1"
    is_pit: bool = False
    level: int = 1

    @property
    def width(self) -> int:
        return len(self.grid[0])

    @property
    def height(self) -> int:
        return len(self.grid)

    def is_walkable(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height and self.grid[y][x] != "*"


def _make_split_room_floor() -> _StubFloor:
    """Two rooms separated by a 1-tile solid vertical wall at x=5 with a doorway at y=5."""
    rows = []
    for y in range(11):
        row = []
        for x in range(11):
            if x == 0 or x == 10 or y == 0 or y == 10:
                row.append("*")
            elif x == 5 and y != 5:
                row.append("*")
            else:
                row.append(".")
        rows.append(row)
    return _StubFloor(grid=rows)


def _point_in_poly(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def test_visibility_polygon_blocks_through_walls_and_opens_through_doorway() -> None:
    """Rays stop cleanly inside 1-tile walls (zero light leaks) while shooting smoothly through doorways."""
    fl = _make_split_room_floor()
    ox, oy = 3.5, 5.5
    segs, _ = extract_local_occluder_segments(fl, ox, oy, radius=4.5)
    poly = compute_visibility_polygon(ox, oy, segs, max_radius=4.5)
    assert len(poly) >= 12

    # Point straight through the open doorway (x=6.5, y=5.5) MUST be visible
    assert _point_in_poly(6.5, 5.5, poly)
    # Points behind the solid wall (x=7.5, y=2.5 and x=7.5, y=8.5) MUST be occluded
    assert not _point_in_poly(7.5, 2.5, poly)
    assert not _point_in_poly(7.5, 8.5, poly)


def test_continuous_world_origin_shifts_polygon_mid_stride_and_caches_when_idle() -> None:
    """Visibility polygon updates continuously on sub-tile glide, caches on idle, and invalidates on door change."""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()

    fl = _make_split_room_floor()
    eng = DungeonLightingEngine(tile_size=56)

    p1 = eng.get_visibility_polygon(fl, 3.50, 5.50, 4.0)
    assert eng.poly_recompute_count == 1

    # Sub-epsilon jitter / idle frame -> 100% cache hit (zero recompute)
    p1_cached = eng.get_visibility_polygon(fl, 3.501, 5.501, 4.0)
    assert eng.poly_recompute_count == 1
    assert p1_cached is p1

    # Sub-tile continuous stride (still inside tile x=3!) MUST recompute smoothly with distinct cone
    p2 = eng.get_visibility_polygon(fl, 3.85, 5.50, 4.0)
    assert eng.poly_recompute_count == 2
    assert p2 != p1

    # Closing the doorway at (5, 5) while standing at the exact same position MUST invalidate cache!
    fl.grid[5][5] = "*"
    p3 = eng.get_visibility_polygon(fl, 3.85, 5.50, 4.0)
    assert eng.poly_recompute_count == 3
    assert not _point_in_poly(6.5, 5.5, p3)


def test_soft_exploration_mask_and_three_visual_states() -> None:
    """Verify active torchlight, cool-tinted explored ambient, and pure pitch-black unexplored space."""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((800, 600))
    viewport = pygame.Rect(0, 0, 800, 600)

    fl = _make_split_room_floor()
    ts = 56
    lighting = DungeonLightingEngine(tile_size=ts)

    # First stand in the left room (2.5, 2.5) to stamp explored area in the upper-left
    lighting.prepare_frame(fl, ox=2.5, oy=2.5, torch_radius_tiles=2.2, explored_tiles=set())
    # Now walk down to (3.5, 7.5) so (2.5, 2.5) is previously explored but outside active torchlight,
    # while (8.5, 2.5) on the far side of the wall is completely unexplored!
    lighting.prepare_frame(fl, ox=3.5, oy=7.5, torch_radius_tiles=2.2, explored_tiles=set())

    # Render lightmap over a uniform bright grey scene to inspect exact 3-state multiplicative response
    screen.fill((200, 200, 200), viewport)
    cam_x = 5.5 * ts
    cam_y = 5.5 * ts
    lighting.render_lightmap(
        screen,
        viewport,
        fl,
        ox=3.5,
        oy=7.5,
        cam_x=cam_x,
        cam_y=cam_y,
        dock_offset_px=0.0,
        torch_radius_tiles=2.2,
        torch_rgb=(255, 195, 118),
        time_sec=1.0,
        explored_tiles=set(),
        local_lights=[],
    )

    def _sample(wx: float, wy: float) -> pygame.Color:
        sx = int(round(wx * ts - cam_x + viewport.centerx))
        sy = int(round(wy * ts - cam_y + viewport.centery))
        return screen.get_at((sx, sy))

    c_active = _sample(3.5, 7.5)      # Inside active warm torchlight
    c_explored = _sample(2.5, 2.5)    # Previously explored, out of active torch range
    c_unexplored = _sample(8.5, 2.5)  # Unexplored behind wall

    # 1. Active torchlight is bright & warm (R >= B)
    assert c_active.r > 150 and c_active.r > c_active.b
    # 2. Explored-out-of-sight is dim & cool-tinted (B > R, clearly non-black)
    assert 20 <= c_explored.b <= 115
    assert c_explored.b > c_explored.r
    assert c_explored.r < c_active.r * 0.65
    # 3. Unexplored space behind wall is pure pitch black
    assert (c_unexplored.r, c_unexplored.g, c_unexplored.b) == (0, 0, 0)


def test_renderer_integration_mid_stride_and_pit_mode() -> None:
    """End-to-end headless render check across normal dungeon floors and uncharted Pits."""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((1280, 760))
    viewport = pygame.Rect(272, 48, 736, 664)

    data = load_game_data()
    assets = AssetManager(data)
    engine = GameEngine(data)
    engine.new_game("LightingTester")
    engine.enter_dungeon()
    renderer = DungeonRenderer(assets)
    renderer.snap_to_player(engine)

    # Render stationary and mid-stride frames cleanly without error
    renderer.update(engine, 1.0 / 60.0)
    renderer.draw(screen, viewport, engine)
    # Simulate continuous mid-stride offset (0.42 tiles)
    renderer.visual_x += 0.42
    renderer.cam_x = renderer.visual_x * renderer.ts + renderer.ts * 0.5
    renderer.draw(screen, viewport, engine)
    assert len(renderer.lighting._cached_polygon) >= 8

    # Uncharted Pit skips persistent exploration mask (returns None) and has zero live wall sconces
    engine.floor.is_pit = True
    renderer._live_sconces_cache_key = None
    assert renderer._get_floor_live_sconces(engine.floor, "pit") == []
    mask = renderer.lighting.stamp_exploration(
        engine.floor,
        renderer.visual_x + 0.5,
        renderer.visual_y + 0.5,
        renderer.lighting._cached_polygon,
        2.5,
        set(),
    )
    assert mask is None


def test_unified_wall_sconce_distant_corridor_los_and_zero_wall_bleed() -> None:
    """Distant hallway sconce glows in LOS beyond hero torch; sconce behind a solid wall leaks zero light."""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((1280, 760))
    viewport = pygame.Rect(272, 48, 736, 664)

    from sauengard.core.dungeon_gen import DungeonFloor

    # Build hallway y=10..11 (x=2..14) + unexplored side room y=4..7 (x=4..10) separated by wall y=8..9
    grid = [["*" for _ in range(18)] for _ in range(16)]
    for x in range(2, 15):
        grid[10][x] = "."
        grid[11][x] = "."
    for y in range(4, 8):
        for x in range(4, 11):
            grid[y][x] = "."

    fl = DungeonFloor(
        level=1,
        biome_id="catacombs",
        name="Hallway Sconce Test",
        casual_name="Catacombs",
        intro="",
        width=18,
        height=16,
        grid=grid,
    )

    data = load_game_data()
    assets = AssetManager(data)
    engine = GameEngine(data)
    engine.new_game("SconceTester")
    engine.floor = fl
    engine.player.x, engine.player.y = 4, 10
    engine.player.explored_tiles[fl.floor_key] = []
    engine._update_fov()

    renderer = DungeonRenderer(assets)
    # Place one distant sconce down the open hallway at (9, 9) (~5 tiles east)
    # and one hidden sconce inside the unexplored room behind the wall at (6, 3).
    renderer._wall_sconce_kind = lambda f, tx, ty, b="": 2 if (tx, ty) in ((9, 9), (6, 3)) else 0
    renderer._live_sconces_cache_key = None
    renderer.snap_to_player(engine)
    renderer.draw(screen, viewport, engine)

    # Distant hallway sconce at (9, 9) illuminates the flagstones at (9, 10) well beyond hero's torch
    sx_hall, sy_hall = renderer.tile_to_screen(viewport, 9, 10)
    col_hall = screen.get_at((sx_hall + renderer.ts // 2, sy_hall + 12))
    assert col_hall.r > 25, f"Expected distant LOS hallway sconce to illuminate corridor, got {col_hall}"

    # Hidden sconce at (6, 3) behind the solid north wall MUST leak zero light into (6, 4)
    sx_hid, sy_hid = renderer.tile_to_screen(viewport, 6, 4)
    col_hid = screen.get_at((sx_hid + renderer.ts // 2, sy_hid + 12))
    assert (col_hid.r, col_hid.g, col_hid.b) == (0, 0, 0), f"Wall sconce leaked through wall: {col_hid}"


def test_wyrd_sight_dark_fringe_boss_eyes_curio_glints_and_zero_wall_leak() -> None:
    """Wyrd-Sight fringe shows glowing eyes (incl. landmark bosses) & curio wisps/glints in LOS, zero wall leak, zero per-frame alloc."""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((1280, 760))
    viewport = pygame.Rect(272, 48, 736, 664)

    from sauengard.core.dungeon_gen import DungeonFloor

    # Open chamber y=6..13 (x=2..14) + sealed northern room y=2..4 behind solid wall y=5
    grid = [["*" for _ in range(18)] for _ in range(16)]
    for y in range(6, 14):
        for x in range(2, 15):
            grid[y][x] = "."
    for y in range(2, 5):
        for x in range(4, 12):
            grid[y][x] = "."

    fl = DungeonFloor(
        level=2,
        biome_id="catacombs",
        name="Wyrd-Sight Test Hall",
        casual_name="Catacombs",
        intro="",
        width=18,
        height=16,
        grid=grid,
    )
    fl.landmarks = {
        "legendary_monster": (10, 9),   # AdultBlackDragon in open dark fringe (~5 tiles east)
        "treasure_chest": (10, 11),     # Curio in open dark fringe
        "encounter_sikira": (9, 7),     # Story NPC in open dark fringe
        "altar": (8, 3),                # Behind solid wall y=5 (MUST stay pure black)
    }
    fl.landmark_monsters = {"legendary_monster": "AdultBlackDragon"}
    fl.guardians = {
        (6, 3): {"monster_id": "CrimsonGhost", "kind": "guardian"},  # Behind solid wall y=5
    }

    data = load_game_data()
    assets = AssetManager(data)
    engine = GameEngine(data)
    engine.new_game("WyrdTester")
    engine.floor = fl
    engine.player.x, engine.player.y = 5, 9
    engine.player.wisdom = 20
    engine.player.intelligence = 20
    engine.player.explored_tiles[fl.floor_key] = []
    engine._update_fov()
    # Explicitly force both open-hall and behind-wall tiles into visible_tiles to prove continuous vis_poly blocks walls
    for yy in range(2, 14):
        for xx in range(2, 15):
            if fl.is_walkable(xx, yy):
                engine.visible_tiles.add((xx, yy))

    renderer = DungeonRenderer(assets)
    renderer._wall_sconce_kind = lambda f, tx, ty, b="": 0
    renderer._live_sconces_cache_key = None
    renderer.snap_to_player(engine)
    renderer._time = 0.55  # Outside blink window & near breathing pulse peak

    def _max_luma_in_tile(tx: int, ty: int) -> int:
        sx, sy = renderer.tile_to_screen(viewport, tx, ty)
        ts = renderer.ts
        best = 0
        for dy in range(0, ts):
            for dx in range(0, ts):
                px_s, py_s = sx + dx, sy + dy
                if viewport.collidepoint(px_s, py_s):
                    c = screen.get_at((px_s, py_s))
                    best = max(best, c.r, c.g, c.b)
        return best

    fringe_mids_seen: list[str] = []
    fringe_curios_seen: list[str] = []
    orig_threat = renderer._draw_wyrd_fringe_threat
    orig_curio = renderer._draw_wyrd_fringe_curio

    def _spy_threat(surf, sx, sy, mid, *, identified, phase_seed):
        fringe_mids_seen.append(mid)
        return orig_threat(surf, sx, sy, mid, identified=identified, phase_seed=phase_seed)

    def _spy_curio(surf, sx, sy, lkey, *, identified, phase_seed):
        fringe_curios_seen.append(lkey)
        return orig_curio(surf, sx, sy, lkey, identified=identified, phase_seed=phase_seed)

    renderer._draw_wyrd_fringe_threat = _spy_threat  # type: ignore[method-assign]
    renderer._draw_wyrd_fringe_curio = _spy_curio    # type: ignore[method-assign]

    # Pass 1: Unidentified fringe
    engine.is_tile_identified = lambda tx, ty: False  # type: ignore[method-assign]
    renderer.draw(screen, viewport, engine)
    assert "AdultBlackDragon" in fringe_mids_seen
    assert "CrimsonGhost" not in fringe_mids_seen, "Guardian behind solid wall entered Wyrd-Sight fringe!"
    assert "treasure_chest" in fringe_curios_seen
    assert "encounter_sikira" in fringe_curios_seen
    assert "altar" not in fringe_curios_seen, "Curio behind solid wall entered Wyrd-Sight fringe!"
    assert _max_luma_in_tile(10, 9) > 90, "Expected glowing dragon boss eyes in dark Wyrd-Sight fringe"
    assert _max_luma_in_tile(10, 11) > 45, "Expected unidentified curio mist/wisp in dark Wyrd-Sight fringe"
    assert _max_luma_in_tile(9, 7) > 45, "Expected story NPC mist/wisp in dark Wyrd-Sight fringe"
    assert _max_luma_in_tile(6, 3) <= 10, "Guardian behind solid wall leaked Wyrd-Sight eyes!"
    assert _max_luma_in_tile(8, 3) <= 10, "Curio behind solid wall leaked Wyrd-Sight glint!"

    sh_id = id(renderer._fringe_shadow_scratch)
    eye_id = id(renderer._fringe_eye_scratch)
    glint_id = id(renderer._fringe_glint_scratch)
    assert renderer._fringe_shadow_scratch is not None
    assert renderer._fringe_eye_scratch is not None
    assert renderer._fringe_glint_scratch is not None

    # Pass 2: Identified fringe — scratch surfaces must be reused (zero per-frame Surface allocation)
    engine.is_tile_identified = lambda tx, ty: True  # type: ignore[method-assign]
    renderer._time = 0.60
    renderer.draw(screen, viewport, engine)
    assert _max_luma_in_tile(10, 11) > 90, "Expected warm brass-gold glint on identified chest in dark fringe"
    assert id(renderer._fringe_shadow_scratch) == sh_id
    assert id(renderer._fringe_eye_scratch) == eye_id
    assert id(renderer._fringe_glint_scratch) == glint_id


def test_wyrd_sight_sconce_synergy_illuminates_distant_guardian_without_fringe_override() -> None:
    """Guardian bathed in a distant LOS wall sconce skips dark-fringe override while dark-fringe guardian keeps eyes."""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((1280, 760))
    viewport = pygame.Rect(272, 48, 736, 664)

    from sauengard.core.dungeon_gen import DungeonFloor

    grid = [["*" for _ in range(18)] for _ in range(16)]
    for y in range(6, 14):
        for x in range(2, 15):
            grid[y][x] = "."

    fl = DungeonFloor(
        level=1,
        biome_id="catacombs",
        name="Sconce Synergy Hall",
        casual_name="Catacombs",
        intro="",
        width=18,
        height=16,
        grid=grid,
    )
    # Guardian at (10, 6) stands directly beneath live sconce (10, 5); guardian at (10, 12) stands in pitch dark!
    fl.guardians = {
        (10, 6): {"monster_id": "OrcWarrior", "kind": "guardian"},
        (10, 12): {"monster_id": "Skeleton", "kind": "guardian"},
    }

    data = load_game_data()
    assets = AssetManager(data)
    engine = GameEngine(data)
    engine.new_game("SynergyTester")
    engine.floor = fl
    engine.player.x, engine.player.y = 5, 9
    engine.player.wisdom = 20
    engine.player.intelligence = 20
    engine.player.explored_tiles[fl.floor_key] = []
    engine._update_fov()
    engine.visible_tiles.add((10, 6))
    engine.visible_tiles.add((10, 12))

    renderer = DungeonRenderer(assets)
    renderer._wall_sconce_kind = lambda f, tx, ty, b="": 2 if (tx, ty) == (10, 5) else 0
    renderer._live_sconces_cache_key = None
    renderer.snap_to_player(engine)
    renderer._time = 1.35

    drawn_fringe_mids: list[str] = []
    orig_draw_threat = renderer._draw_wyrd_fringe_threat

    def _spy_draw_threat(surf, sx, sy, mid, *, identified, phase_seed):
        drawn_fringe_mids.append(mid)
        return orig_draw_threat(surf, sx, sy, mid, identified=identified, phase_seed=phase_seed)

    renderer._draw_wyrd_fringe_threat = _spy_draw_threat  # type: ignore[method-assign]
    renderer.draw(screen, viewport, engine)

    assert "OrcWarrior" not in drawn_fringe_mids, "Sconce-lit guardian should render in sconce firelight, not dark fringe"
    assert "Skeleton" in drawn_fringe_mids, "Dark-fringe guardian outside sconce pool should still show glowing eyes"


