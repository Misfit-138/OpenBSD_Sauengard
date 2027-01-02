"""Regression & integration tests for the rare one-off Pee-wee dungeon Easter egg."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import AudioEvent, GameMode
from sauengard.core.models import PlayerState
from sauengard.gfx.app import SauengardApp


def _make_dungeon_engine(seed: int = 1955, level: int = 3) -> GameEngine:
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed))
    eng.new_game("Tester", world_seed=seed)
    assert eng.player is not None
    eng.player.in_town = False
    eng.player.in_a_pit = False
    eng.player.first_descent_done = True
    eng.player.dungeon_level = level
    eng.player.level = max(3, level)
    eng.player.hit_points = 40
    eng.player.max_hit_points = 40
    eng.player.gold = 100
    eng.player.is_playtest = True
    eng.mode = GameMode.EXPLORING
    eng._load_current_floor(update_fov=True)
    return eng


def test_peewee_five_percent_roll_and_no_floor_reroll() -> None:
    """Standard floors roll ~5% once per floor_key; revisiting the same floor never re-rolls."""
    data = load_game_data()
    hits = 0
    trials = 600
    for i in range(trials):
        eng = GameEngine(data=data, rng=DiceRoller(10000 + i))
        eng.new_game("Roller", world_seed=2000 + i)
        assert eng.player is not None
        eng.player.in_town = False
        eng.player.in_a_pit = False
        eng.player.dungeon_level = 1
        eng.mode = GameMode.EXPLORING
        eng._load_current_floor(update_fov=False)
        assert "level_1" in eng.player.peewee_rolled_floors
        if eng.peewee_actor is not None:
            hits += 1
        else:
            # Reloading the exact same floor must NEVER re-roll (no stair-scumming!)
            eng._load_current_floor(update_fov=False)
            assert eng.peewee_actor is None
            assert eng.player.peewee_rolled_floors.count("level_1") == 1
    rate = hits / float(trials)
    assert 0.02 <= rate <= 0.09, f"Expected ~5% spawn rate, got {rate:.3f} ({hits}/{trials})"


def test_peewee_excluded_in_pits_and_boss_sanctums() -> None:
    """Pee-wee never spawns in pits or Act 1/2/3 boss sanctum floors (20, 25, 26)."""
    eng = _make_dungeon_engine(seed=42, level=1)
    assert eng.player is not None
    # Force RNG chance to always succeed so exclusion rules are strictly exercised
    eng._peewee_floor_roll = lambda _fl: True  # type: ignore[method-assign]

    for lvl in (20, 25, 26):
        eng.player.in_a_pit = False
        eng.player.dungeon_level = lvl
        eng.peewee_actor = None
        eng._load_current_floor(update_fov=False)
        assert eng.peewee_actor is None

    eng.player.in_a_pit = True
    eng.player.dungeon_level = 4
    eng.peewee_actor = None
    eng._load_current_floor(update_fov=False)
    assert eng.peewee_actor is None


def test_peewee_one_off_regular_quest_and_save_load() -> None:
    """Once encountered in a regular quest, Pee-wee NEVER spawns again — even across save/load."""
    eng = _make_dungeon_engine(seed=77, level=2)
    assert eng.player is not None
    eng._peewee_floor_roll = lambda _fl: True  # type: ignore[method-assign]
    eng.player.peewee_rolled_floors.clear()
    eng.peewee_actor = None
    eng._load_current_floor(update_fov=True)
    assert eng.peewee_actor is not None
    assert eng.peewee_actor["sandbox"] is False

    # Walk adjacent & bump into Pee-wee
    px, py = eng.peewee_actor["tile"]
    eng.interact_peewee()
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None
    assert eng.current_prompt.kind == "peewee_encounter"
    assert eng.current_prompt.portrait == "portrait.peewee"
    assert eng.current_prompt.body == (
        "A remarkably short figure in an oversized trenchcoat and cap stands on the flagstones, "
        "clutching a 1950s hickory yardstick. He regards you as though you smell faintly rancid."
    )

    eng.respond("1")
    assert eng.player.peewee_encountered is True
    assert eng.peewee_actor is None
    assert eng.pending_peewee_cutscene is not None

    # Save/load round-trip preserves peewee_encountered & peewee_rolled_floors
    saved = eng.player.to_dict()
    restored = PlayerState.from_dict(saved)
    assert restored.peewee_encountered is True
    assert "level_2" in restored.peewee_rolled_floors

    # Legacy save dict without peewee keys defaults safely
    legacy = dict(saved)
    legacy.pop("peewee_encountered", None)
    legacy.pop("peewee_rolled_floors", None)
    legacy_player = PlayerState.from_dict(legacy)
    assert legacy_player.peewee_encountered is False
    assert legacy_player.peewee_rolled_floors == []

    # Future floors in this regular quest must NEVER spawn Pee-wee again
    for lvl in (3, 4, 5, 6):
        eng.player.dungeon_level = lvl
        eng._load_current_floor(update_fov=False)
        assert eng.peewee_actor is None


@pytest.mark.parametrize("choice", ["1", "2", "3"])
def test_peewee_all_three_choices_always_whack_and_handle_loot_cleanly(choice: str) -> None:
    """All 3 choices whack for 1-3 non-lethal HP (SW1); 1 & 2 drop canonical high-quality gear; 3 drops no loot."""
    eng = _make_dungeon_engine(seed=303 + int(choice), level=4)
    assert eng.player is not None and eng.floor is not None
    eng.playtest_action("spawn_peewee")
    assert eng.peewee_actor is not None
    assert eng.peewee_actor["sandbox"] is True
    pw_tile = tuple(eng.peewee_actor["tile"])

    hp_before = eng.player.hit_points
    gold_before = eng.player.gold

    # Place hero adjacent to Pee-wee and bump directly into his tile
    adj = None
    for dx, dy in ((0, 1), (1, 0), (-1, 0), (0, -1)):
        tx, ty = pw_tile[0] + dx, pw_tile[1] + dy
        if eng.floor.is_walkable(tx, ty):
            adj = (tx, ty)
            break
    assert adj is not None
    eng.player.x, eng.player.y = adj
    res_bump = eng.step_to_tile(pw_tile[0], pw_tile[1])
    assert res_bump.mode == GameMode.PROMPT
    assert (eng.player.x, eng.player.y) == adj  # Hero stays on adjacent tile (never overlaps!)

    res = eng.respond(choice)
    assert res.mode == GameMode.EXPLORING
    assert eng.peewee_actor is None
    assert eng.pending_peewee_cutscene is not None
    assert eng.player.peewee_encountered is False  # Sandbox test does not burn regular quest one-off!

    # Always plays SW1 yardstick crack & deals 1-3 non-lethal HP
    sfx_ids = [ev.track_id for ev in res.events if isinstance(ev, AudioEvent) and ev.channel == "sfx"]
    assert "peewee_yardstick_crack" in sfx_ids
    dmg = hp_before - eng.player.hit_points
    assert 1 <= dmg <= 3
    assert len(eng.pending_peewee_cutscene["escape_path"]) >= 1

    satchels = eng.floor_satchels_on_floor()
    all_dropped = [it for items in satchels.values() for it in items]
    catalog_ids = set(eng.data.items_data["items"].keys())

    if choice in ("1", "2"):
        assert len(all_dropped) >= 1
        for it in all_dropped:
            assert it.id in catalog_ids  # Strictly canonical in-world Sauengard items!
        if choice == "1":
            assert eng.player.gold > gold_before
        else:
            # Paid 15 GP, received boosted gold hoard (net positive on depth 4)
            assert eng.player.gold >= gold_before - 15
    else:
        # 2B: Spite whack, ZERO loot, gold unchanged!
        assert len(all_dropped) == 0
        assert eng.player.gold == gold_before
        assert eng.pending_peewee_cutscene["dropped_tile"] is None


def test_peewee_yardstick_whack_is_strictly_non_lethal_and_bribe_disabled_when_broke() -> None:
    """Hero at 1 HP cannot die to Pee-wee's yardstick, and 15 GP option disables cleanly when gold < 15."""
    eng = _make_dungeon_engine(seed=911, level=2)
    assert eng.player is not None
    eng.player.hit_points = 1
    eng.player.gold = 5
    eng.playtest_action("spawn_peewee")
    eng.interact_peewee()
    assert eng.current_prompt is not None
    opt2 = [o for o in eng.current_prompt.options if o.key == "2"][0]
    assert opt2.enabled is False

    eng.respond("3")
    assert eng.player.hit_points == 1
    assert eng.mode == GameMode.EXPLORING


def test_peewee_headless_app_cutscene_locks_input_and_loads_all_assets() -> None:
    """In headless SauengardApp, Pee-wee's ~1.85s mini-cutscene locks movement/keys until he fades into shadows."""
    app = SauengardApp()
    try:
        app.splash_active = False
        app.engine.new_game("Playtest", world_seed=5150)
        res = app.engine.playtest_action("spawn_peewee")
        app._consume_result(res)
        assert app.engine.peewee_actor is not None
        assert app.engine.floor is not None and app.engine.player is not None

        # Verify all 8-way zero-tear layers + swing + portrait load cleanly
        for d8 in ("s", "se", "e", "ne", "n", "nw", "w", "sw"):
            body, shoes = app.assets.get_peewee_layers(d8)
            assert body.get_height() >= 24 and shoes.get_height() == body.get_height()
        assert app.assets.get_peewee_swing(face_right=False).get_height() >= 24
        assert app.assets.get_peewee_swing(face_right=True).get_height() >= 24
        assert app.assets.get_artwork("portrait.peewee", 180, 180) is not None

        # Trigger encounter -> pick Shake Him Down -> enters ~1.85s locked mini-cutscene
        res_int = app.engine.interact_peewee()
        app._consume_result(res_int)
        app.render_frame()  # Renders 1B modal with Pee-wee portrait cleanly

        hero_pos_before = (app.engine.player.x, app.engine.player.y)
        res_go = app.engine.respond("1")
        app._consume_result(res_go)
        assert app._peewee_cutscene is not None

        # Attempt movement keypresses during cutscene — hero MUST remain frozen!
        for key in (pygame.K_w, pygame.K_s, pygame.K_a, pygame.K_d):
            app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=key, mod=0, unicode=""))
        app.update(0.25)
        app.render_frame()  # Renders swing-and-crack beat cleanly!
        assert (app.engine.player.x, app.engine.player.y) == hero_pos_before
        assert app._peewee_cutscene is not None

        # Advance into Beat 3 (brisk waddle into real darkness -> triggers phase-locked L/R footfall steps!)
        played_steps: list[str] = []
        orig_play = app.audio.play_sfx

        def _spy_sfx(sfx_id: str, *args, **kwargs):
            if sfx_id in ("peewee_step_l", "peewee_step_r"):
                played_steps.append(sfx_id)
            return orig_play(sfx_id, *args, **kwargs)

        app.audio.play_sfx = _spy_sfx  # type: ignore[method-assign]
        for _ in range(12):
            app.update(0.10)
            app.render_frame()
        assert len(played_steps) >= 4, f"Expected multiple 1:1 phase-locked footfall steps, got {played_steps}"
        assert "peewee_step_l" in played_steps and "peewee_step_r" in played_steps
        assert len(app._peewee_cutscene["escape_path"]) >= 1 if app._peewee_cutscene is not None else True

        # Advance cleanly past dynamic BFS darkness exit duration -> unlocks controls reliably!
        app.update(4.0)
        assert app._peewee_cutscene is None
    finally:
        pygame.quit()
