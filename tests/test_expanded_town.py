"""Focused tests for Expanded Fieldenberg (38x30 Tristram Scale), Hamlet Props, Town Mini-Map & Legacy Save Safety."""

from __future__ import annotations

from pathlib import Path

import pygame
import pytest

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine, GameMode
from sauengard.core.save_load import save_game
from sauengard.core.town import find_town_path_8way
from sauengard.gfx.app import SauengardApp
from sauengard.gfx.town_renderer import TownRenderer


def test_expanded_fieldenberg_dimensions_multi_tile_props_and_full_reachability() -> None:
    """Verify 38x37 Fieldenberg layout (incl. SW Necropolis), multi-tile props, and 100% A* reachability across all stages."""
    data = load_game_data()
    town = data.town("fieldenberg")
    assert (town.width, town.height) == (38, 37)

    # New scenic hamlet set-dressing props are present and cottages block their full 3x2 footprints
    kinds = {pr.kind for pr in town.props}
    assert {"cottage_slate", "cottage_woodcutter", "signpost", "stone_fence_barrels"}.issubset(kinds)
    cottages = [pr for pr in town.props if pr.kind in ("cottage_slate", "cottage_woodcutter")]
    assert len(cottages) >= 4
    for cot in cottages:
        assert (cot.w, cot.h) == (3, 2)
        for py in range(cot.y, cot.y + cot.h):
            for px in range(cot.x, cot.x + cot.w):
                assert not town.is_walkable(px, py), f"Cottage tile {(px, py)} must be solid"

    # Every building door, exit, NPC talk tile, critter, and ally spot is reachable across all 20 stage/stairway states
    sp = town.spawn_tile
    for stage in range(5):
        for stairs in ((), (1,), (2,), (1, 2)):
            assert town.is_walkable(*sp, town_stage=stage, unlocked_stairways=stairs)
            for b in town.buildings:
                if not b.is_unlocked(stairs, town_stage=stage):
                    continue
                for dt in b.door_tiles:
                    assert town.is_walkable(*dt, town_stage=stage, unlocked_stairways=stairs)
                    if dt != sp:
                        assert find_town_path_8way(town, sp, dt, town_stage=stage, unlocked_stairways=stairs)
                assert town.is_walkable(*b.exit_tile, town_stage=stage, unlocked_stairways=stairs)
            for npc in town.npcs:
                if not npc.is_unlocked(stage):
                    continue
                tt = town.nearest_talk_tile(npc, sp, town_stage=stage, unlocked_stairways=stairs)
                assert tt == sp or find_town_path_8way(town, sp, tt, town_stage=stage, unlocked_stairways=stairs)


def test_town_astar_avoids_unrelated_doors_mid_walk() -> None:
    """Walking A* from spawn to any building door across expanded Fieldenberg never triggers an unrelated doorway."""
    eng = GameEngine(rng=DiceRoller(seed=42))
    eng.new_game("Walker", world_seed=42, skip_intro=True)
    p = eng.player
    assert p is not None
    p.town_expansion_stage = 4
    p.unlocked_town_stairways = [1, 2]

    for b in eng.town.buildings:
        p.town_x, p.town_y = eng.town.spawn_tile
        door = eng.town.nearest_walkable_door(
            b, (p.town_x, p.town_y), town_stage=4, unlocked_stairways=p.unlocked_town_stairways
        )
        path = eng.compute_path_to(door)
        assert path, f"Expected A* path to {b.id}"
        for idx, (nx, ny) in enumerate(path):
            eng.step_to_tile(nx, ny)
            if eng.mode == GameMode.PROMPT:
                assert idx == len(path) - 1, f"Unexpected mid-walk door trigger before reaching {b.id}"
                assert eng.current_prompt is not None
                eng.respond(eng.current_prompt.options[-1].key)
                break
        assert eng.mode == GameMode.TOWN


def test_legacy_save_blocked_or_oob_town_coords_snap_to_spawn(tmp_path: Path) -> None:
    """Old 24x20 saves whose saved (town_x, town_y) now lands inside a cottage or out-of-bounds snap safely to spawn."""
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=11), save_dir=tmp_path)
    eng.new_game("LegacyHero", world_seed=11, skip_intro=True)
    p = eng.player
    assert p is not None

    cottage = next(pr for pr in eng.town.props if pr.kind == "cottage_slate")
    for bad_xy, in_town in (
        ((cottage.x, cottage.y), True),
        ((99, 99), True),
        ((99, 99), False),
    ):
        p.in_town = in_town
        p.town_x, p.town_y = bad_xy
        sp = save_game(p, save_dir=tmp_path)
        eng2 = GameEngine(data=data, rng=DiceRoller(seed=12), save_dir=tmp_path)
        eng2.load_saved_game(sp)
        assert eng2.player is not None
        assert (eng2.player.town_x, eng2.player.town_y) == eng2.town.spawn_tile


def test_town_brisk_stride_hamlet_assets_and_tab_minimap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify +20% town stride speed, hamlet set-dressing sprites, and [Tab] / HUD MAP Fieldenberg Mini-Map toggle."""
    assert TownRenderer.GLIDE_SPEED >= 4.3

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1366, height=768)
    try:
        for key in ("prop_cottage_slate", "prop_cottage_woodcutter", "prop_signpost", "prop_stone_fence_barrels"):
            assert app.assets.get_town_sprite(key, 120, 120) is not None, f"Missing town prop sprite {key}"

        app.engine.new_game("Cartographer", world_seed=138, skip_intro=True)
        app.splash_active = False
        ap = app.engine.player
        assert ap is not None
        ap.town_expansion_stage = 4
        ap.unlocked_town_stairways = [1, 2]
        ap.town_portal_exists = True
        app.town_renderer.snap_to_player(app.engine)
        app.show_automap = True
        app.render_frame()

        # Top-bar [Tab] MAP button is exposed while in Town and toggles mini-map cleanly
        map_btn = next((b for b in app.hud.buttons if b.action_id == "toggle_map"), None)
        assert map_btn is not None
        box = app.town_renderer.draw_town_minimap(app.screen, app.viewport, app.engine)
        assert box is not None and box.width > 160 and box.height > 140

        # Pressing Tab in GameMode.TOWN toggles the village mini-map off and back on
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB, unicode="\t", mod=0))
        assert app.show_automap is False
        app.render_frame()
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB, unicode="\t", mod=0))
        assert app.show_automap is True
        app.render_frame()
    finally:
        pygame.quit()


def test_pere_lachaise_cemetery_epitaphs_extra_raven_and_sprites(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify SW Père Lachaise Cemetery is navigable, keeps existing ravens intact + adds cemetery_raven, and opens all 3 carved epitaphs."""
    eng = GameEngine(rng=DiceRoller(seed=77))
    eng.new_game("EpitaphReader", world_seed=77, skip_intro=True)
    town = eng.town

    # 1. Existing ravens (cairn_raven & crypt_raven) remain unchanged + new dedicated cemetery_raven is present
    critter_by_id = {c.id: c for c in town.critters}
    assert "cairn_raven" in critter_by_id and (critter_by_id["cairn_raven"].x, critter_by_id["cairn_raven"].y) == (22, 16)
    assert "crypt_raven" in critter_by_id and (critter_by_id["crypt_raven"].x, critter_by_id["crypt_raven"].y) == (20, 5)
    assert "cemetery_raven" in critter_by_id and critter_by_id["cemetery_raven"].kind == "raven"
    assert "cemetery_raven" in {c.id for c in town.active_critters(depth=1)}

    # 2. All 4 interactive Carved Epitaph monuments (incl. Greek epitaph slab) open prompts, log lore, and exit cleanly to TOWN
    for action, inspect_choice in (
        ("cemetery_mausoleum", "trace"),
        ("cemetery_obelisk", "stone"),
        ("cemetery_sarcophagus", "relief"),
        ("cemetery_morrison_slab", "pebble"),
    ):
        res = eng.town_action(action)
        assert eng.mode == GameMode.PROMPT
        assert eng.current_prompt is not None
        assert eng.current_prompt.kind == f"town_{action}"
        if action == "cemetery_morrison_slab":
            assert "ΚΑΤΑ ΤΟΝ ΔΑΙΜΟΝΑ ΕΑΥΤΟΥ" in eng.current_prompt.body
        res2 = eng.respond(inspect_choice)
        assert any(getattr(e, "category", "") == "lore" for e in res2.events)
        assert eng.mode == GameMode.PROMPT
        eng.respond("leave")
        assert eng.mode == GameMode.TOWN

    # 3. All 9 Père Lachaise 2.5D sprites (incl. Greek slab, crumbling corner & ruined wall end) load cleanly via AssetManager
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1280, height=760)
    try:
        for key in (
            "prop_cemetery_mausoleum",
            "prop_cemetery_obelisk",
            "prop_cemetery_sarcophagus",
            "prop_cemetery_headstones",
            "prop_cemetery_gate",
            "prop_cemetery_wall",
            "prop_cemetery_morrison_slab",
            "prop_cemetery_wall_corner",
            "prop_cemetery_wall_ruin",
        ):
            assert app.assets.get_town_sprite(key, 160, 160) is not None, f"Missing cemetery sprite {key}"
    finally:
        pygame.quit()

