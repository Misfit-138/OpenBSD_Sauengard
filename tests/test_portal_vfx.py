"""Regression tests for the volumetric Diablo-1 Town Portal gateway, rune dais, and 4-phase warp FX."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from sauengard.core.data_loader import load_game_data
from sauengard.core.engine import GameMode
from sauengard.gfx.app import SauengardApp
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.portal_vfx import (
    draw_ground_rune_circle,
    draw_portal_dais,
    draw_radial_threshold_burst,
    draw_soft_ember,
    draw_volumetric_portal_rift,
)


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_portal_assets_exist_and_manifest_valid() -> None:
    """Painted granite rune dais and plasma vortex core exist, load cleanly, and manifest has 0 broken paths."""
    manifest_path = REPO_ROOT / "assets" / "manifest.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert "prop_portal_dais" in data.get("town", {})
    assert "portal_vortex_core" in data.get("town", {})

    def _check_paths(node: object) -> list[str]:
        missing: list[str] = []
        if isinstance(node, dict):
            for val in node.values():
                missing.extend(_check_paths(val))
        elif isinstance(node, list):
            for val in node:
                missing.extend(_check_paths(val))
        elif isinstance(node, str) and node.startswith("assets/"):
            if not (REPO_ROOT / node).exists():
                missing.append(node)
        return missing

    assert _check_paths(data) == []

    pygame.init()
    assets = AssetManager(load_game_data())
    dais = assets.get_town_sprite("prop_portal_dais", 128, 84)
    vortex = assets.get_town_sprite("portal_vortex_core", 128, 128)
    assert dais is not None and dais.get_size() == (128, 84)
    assert vortex is not None and vortex.get_size() == (128, 128)


@pytest.mark.parametrize("palette", ["wyrd", "sapphire", "violet", "return"])
def test_portal_vfx_primitives_render_all_palettes(palette: str) -> None:
    """All volumetric portal primitives render cleanly across wyrd, sapphire, violet, and return palettes."""
    pygame.init()
    assets = AssetManager(load_game_data())
    surf = pygame.Surface((400, 400), pygame.SRCALPHA)
    vp = surf.get_rect()

    # Dormant & active dais
    draw_portal_dais(surf, assets, 200, 260, 56, 1.2, active=False, palette=palette)
    draw_portal_dais(surf, assets, 200, 260, 56, 1.2, active=True, intensity=1.0, palette=palette)

    # Occult summoning rune circle
    draw_ground_rune_circle(surf, 200, 260, 62, 28, 1.2, 0.9, palette=palette)

    # Volumetric rift (doorway size + hovered + edge tiny size)
    rect = draw_volumetric_portal_rift(
        surf, assets, 200, 190, 24, 38, 1.2, intensity=1.0, palette=palette, hovered=True
    )
    assert 60 <= rect.width <= 96 and 90 <= rect.height <= 130
    draw_volumetric_portal_rift(surf, assets, 200, 190, 2, 4, 1.2, intensity=0.01, palette=palette)

    # Soft ember + threshold burst & shockwave
    draw_soft_ember(surf, 200, 150, (192, 122, 255), 4, 210)
    draw_radial_threshold_burst(surf, vp, 200, 190, burst_u=0.85, shock_u=0.35, palette=palette)


def test_app_4phase_town_portal_fx_and_suppress_handoff() -> None:
    """SauengardApp renders all 4 warp phases cleanly across to_town, to_dungeon, and forced Quantum Portals."""
    app = SauengardApp(width=1280, height=720)
    app.engine.new_game("PortalTester")
    app.engine.mode = GameMode.TOWN
    app.engine.current_cutscene = None
    app.engine.player.town_portal_exists = True
    app.engine.player.dungeon_level = 4
    app.town_renderer.snap_to_player(app.engine)

    # Standing portal in town (live & proportioned to ~1.5-2 heads taller than Male Hero)
    app._town_portal_fx = None
    app.render_frame()
    assert app.town_renderer._portal_rect is not None
    assert 60 <= app.town_renderer._portal_rect.width <= 88
    assert 88 <= app.town_renderer._portal_rect.height <= 122
    from_bg = app.screen.subsurface(app.viewport).copy()

    # Sweep all 4 phases across normal return, re-entry, and forced crimson-ruby Quantum Portal
    for direction, forced in (("to_town", False), ("to_dungeon", False), ("to_town", True)):
        for u_val in (0.08, 0.35, 0.54, 0.78, 0.99):
            app._town_portal_fx = {
                "age": u_val * 1.55,
                "duration": 1.55,
                "direction": direction,
                "level": 4,
                "in_pit": False,
                "forced": forced,
                "from_bg": from_bg,
            }
            app.render_frame()
