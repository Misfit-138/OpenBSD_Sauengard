"""Regression tests for Wave 2 visual rendering, lighting, shields, sprites & large-creature audit."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from PIL import Image
import pygame

from sauengard.core.engine import GameMode
from sauengard.gfx.app import SauengardApp
from sauengard.gfx.monster_motion import death_profile_for_monster, is_biped_monster, render_monster_death_collapse
from sauengard.gfx.paperdoll import _V2_GEAR_LAYOUT


def test_hero_shields_are_all_256px_hand_painted_and_male_se_boots_off() -> None:
    assert _V2_GEAR_LAYOUT["male"]["se"]["boots"][2] is False
    for gender in ("male_v2", "female_v2"):
        for fn in ("shd_buckler.png", "shd_kite.png", "shd_tower.png", "shd_quantum_tower.png"):
            p = Path("assets/sprites/hero") / gender / fn
            assert p.exists(), f"Missing {p}"
            im = Image.open(p)
            assert im.size == (256, 256), f"{p} expected 256x256, got {im.size}"
            assert im.getbbox() is not None


def test_hallway_wisps_and_fieldenberg_lampposts() -> None:
    for idx in (0, 1, 2):
        wp = Path(f"assets/sprites/critters/hallway_wisp_{idx}.png")
        assert wp.exists()
        im = Image.open(wp)
        assert im.getbbox() is not None

    town_raw = json.loads(Path("data/towns/fieldenberg.json").read_text(encoding="utf-8"))
    lanterns = [pr for pr in town_raw.get("props", []) if pr.get("kind") == "lantern"]
    assert len(lanterns) <= 6, f"Expected far fewer lampposts, got {len(lanterns)}"
    cem_lanterns = [pr for pr in lanterns if int(pr["y"]) >= 24]
    assert len(cem_lanterns) == 1
    assert (int(cem_lanterns[0]["x"]), int(cem_lanterns[0]["y"])) == (8, 28)


def test_large_creatures_non_biped_collapse_audit() -> None:
    for mid in (
        "YoungRedDragon",
        "YoungBlackDragon",
        "GreenDragonWyrmling",
        "WhiteDragonWyrmling",
        "AdultRedDragon",
        "AncientDragon",
        "Wyvern",
        "DeepWyrm",
        "Leviathan",
        "Gojira",
        "MorbidBehemoth",
        "WyrdColossus",
        "Reptoranicus",
        "Gargoyle",
    ):
        assert is_biped_monster(mid) is False, f"{mid} must not use biped cardboard tip-over"
        assert death_profile_for_monster(mid) == "colossal_topple"


def test_wave2_live_render_lighting_wisps_rats_celebrate_and_dragon_separation() -> None:
    app = SauengardApp(width=1024, height=700)
    try:
        app.engine.new_game("WaveTwoHero")
        assert app.engine.player is not None
        app.engine.player.is_playtest = True
        app.engine.player.invulnerable = True

        # 1. Hallway wisps & throneroom radial lighting render cleanly
        app._consume_result(app.engine.playtest_action("warp_lair", "queen_hallway"))
        assert len(app.assets.get_hallway_wisp_frames()) == 3
        app.engine.player.x, app.engine.player.y = 9, 9
        app.renderer.snap_to_player(app.engine)
        app.render_frame()

        # 2. Queen confrontation animated approach march + portrait backdrops render cleanly
        app.engine.player.x, app.engine.player.y = 9, 12
        app._consume_result(app.engine.step_to_tile(9, 11))
        assert app._boss_march is not None
        for _ in range(120):
            app.update(1.0 / 30.0)
            if app._boss_march is None:
                break
        assert app._boss_march is None
        assert app.engine.mode == GameMode.CUTSCENE
        app.render_frame()

        # 3. Young Black Dragon approached from the right separates cleanly & scatters rats
        app._consume_result(app.engine.playtest_action("warp_depth", "10"))
        app.engine.player.charisma = 3
        app.renderer._dungeon_rats = [{"x": float(app.engine.player.x), "y": float(app.engine.player.y), "dir8": "s", "stride": 0.0, "state": "wander"}]
        app._consume_result(app.engine.playtest_action("spawn_monster", "YoungBlackDragon"))
        while app.engine.mode == GameMode.PROMPT and app.engine.current_prompt is not None:
            app._consume_result(app.engine.respond(app.engine.current_prompt.options[0].key))
        if app.engine.active_monster is None:
            from sauengard.core.models import MonsterInstance
            app.engine.active_monster = MonsterInstance.spawn(app.engine.data, "YoungBlackDragon", app.engine.rng)
            app.engine.mode = GameMode.COMBAT
        app.engine.last_combat_tile = (max(1, app.engine.player.x - 1), app.engine.player.y)
        app.render_frame()
        # Nearby rat scattered immediately when combat rendered!
        assert app.renderer._dungeon_rats == []
        # Tall monster rect recorded for hallway light lift
        assert len(app.renderer._frame_tall_monster_rects) >= 1

        # 4. Celebrate hides town minimap cleanly
        app.show_automap = True
        app._consume_result(app.engine.playtest_action("trigger_celebration"))
        app.render_frame()
        assert app.town_renderer.is_celebrating is True
    finally:
        pygame.quit()
