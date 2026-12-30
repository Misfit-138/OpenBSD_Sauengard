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

    # Uncharted Pit skips persistent exploration mask (returns None)
    engine.floor.is_pit = True
    mask = renderer.lighting.stamp_exploration(
        engine.floor,
        renderer.visual_x + 0.5,
        renderer.visual_y + 0.5,
        renderer.lighting._cached_polygon,
        2.5,
        set(),
    )
    assert mask is None
