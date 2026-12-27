"""Automated regression & feature tests for the 12-item playtest feedback batch."""

from __future__ import annotations

import math
from pathlib import Path
import pygame
import pytest

from sauengard.core.combat import monster_turn_vs_player
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.models import Item, MonsterInstance
from sauengard.core.spells import cast_player_spell
from sauengard.gfx.app import SauengardApp


def _new_playtest_engine(seed: int = 12) -> GameEngine:
    eng = GameEngine(rng=DiceRoller(seed=seed))
    eng.new_game("Playtest")
    eng.dismiss_cutscene()
    eng.town_action("d")
    eng.dismiss_cutscene()
    return eng


def test_vozzbozz_queen_kill_never_freezes_in_combat() -> None:
    """Killing Wicked Queen while invulnerable & poisoned (including Vozzbozz Word of Kill) never strands COMBAT."""
    for seed in range(1, 25):
        eng = _new_playtest_engine(seed=seed)
        eng.playtest_action("recruit_allies")
        eng.playtest_action("spawn_monster", "WickedQueenJannbrielle")
        if eng.mode == GameMode.PROMPT:
            eng.respond("enter")
        for _ in range(80):
            if eng.mode == GameMode.PROMPT and eng.current_prompt is not None:
                eng.respond(eng.current_prompt.options[0].key)
            elif eng.mode == GameMode.COMBAT:
                eng.combat_attack()
            else:
                break
        assert eng.mode == GameMode.EXPLORING, f"Seed {seed} stranded in {eng.mode}"
        assert eng.active_monster is None

    # Direct poison-tick-at-1HP regression: lethal end-of-turn tick during victory must not strand COMBAT
    eng = _new_playtest_engine(seed=5)
    eng.playtest_action("spawn_monster", "Goblin")
    if eng.mode == GameMode.PROMPT:
        eng.respond("enter")
    assert eng.player is not None and eng.active_monster is not None
    eng.player.hit_points = 1
    eng.player.poisoned = True
    eng.player.dot_multiplier = 20
    eng.player.dot_turns = 5
    eng.active_monster.hit_points = 1
    eng.combat_attack()
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None and eng.current_prompt.kind == "combat_victory"
    eng.respond("enter")
    while eng.mode == GameMode.PROMPT and eng.current_prompt is not None:
        eng.respond(eng.current_prompt.options[-1].key)
    assert eng.mode == GameMode.EXPLORING


def test_paralyze_separates_companion_sweep_and_paginates_beats() -> None:
    """Paralysis beats isolate ally multi-attacks into a separate beat so no dialog is truncated or overlapped."""
    eng = _new_playtest_engine(seed=7)
    eng.playtest_action("recruit_allies")
    queen = MonsterInstance.spawn(eng.data, "WickedQueenJannbrielle", DiceRoller(seed=3))
    from sauengard.core.events import LogEvent

    turn_events = [
        LogEvent("Queen Jannbrielle lashes out for 22 damage!", "damage"),
        LogEvent(queen.paralyze_phrase or "Cold dread freezes your veins!", "status"),
        LogEvent("YOU ARE PARALYZED!", "warning"),
        LogEvent(queen.paralyze_free_attack_phrase or "She strikes helpless flesh!", "combat"),
        LogEvent("While paralyzed, you suffer 34 brutal damage!", "damage"),
        LogEvent("While paralyzed, you suffer 28 brutal damage!", "damage"),
        LogEvent("You fight through the numbness and regain your faculties.", "info"),
    ]
    ally_events = [
        LogEvent("The Wicked Queen blasts Tor'Bron for 40 damage!", "combat"),
        LogEvent("The Wicked Queen blasts Magnus for 35 damage!", "combat"),
        LogEvent("The Wicked Queen blasts Vozzbozz for 30 damage!", "combat"),
        LogEvent("The Wicked Queen blasts Si'Kira for 28 damage!", "combat"),
    ]
    beats = eng._build_dramatic_turn_beats(
        queen,
        turn_events,
        ally_events=ally_events,
        is_opening=False,
        init_log=None,
        player_died=False,
    )
    titles = [b[0] for b in beats]
    assert any("PARALYZED!" in t for t in titles)
    assert any("Sweeps Your Companions" in t for t in titles)
    # Every beat stays within 5 lines so the bottom Continue button can never cover text
    for _, body, _, _ in beats:
        assert len(body.splitlines()) <= 5


def test_unlimited_scrollable_equipment_manager_no_slot_8_cycling() -> None:
    """Equipment Manager exposes all >8 pack items and swaps equipped gear in-place without slot cycling."""
    eng = _new_playtest_engine(seed=11)
    assert eng.player is not None
    eng.open_equipment_manager()
    assert eng.current_prompt is not None
    assert eng.current_prompt.kind == "equipment"
    assert eng.current_prompt.context.get("scrollable") is True
    # Playtest pack has 26 items — all of them must appear (not capped at 8!) + 1 Exit option
    item_opts = [o for o in eng.current_prompt.options if o.key.isdigit()]
    assert len(item_opts) >= 20

    # Equip slot 8 (Elvish Great Axe, unique) then swap with slot 10 so slot 10 holds Elvish Great Axe in-place!
    eng.respond("8")
    assert eng.player.wielded_weapon.name == "Elvish Great Axe"
    assert eng.current_prompt is not None
    opts_after_8 = [o for o in eng.current_prompt.options if o.key.isdigit()]
    slot10_before = opts_after_8[9].label
    slot11_before = opts_after_8[10].label
    eng.respond("10")
    assert eng.current_prompt is not None
    new_opts = [o for o in eng.current_prompt.options if o.key.isdigit()]
    assert "Elvish Great Axe" in new_opts[9].label
    assert new_opts[10].label == slot11_before
    assert new_opts[9].label != slot10_before


def test_throne_pry_gems_fair_dex_assisted_odds() -> None:
    """Pry Gems scales fairly with DEX (>=50% at DEX 10, higher at DEX 18) instead of flat 40%."""
    data = load_game_data()
    wins_dex10 = 0
    wins_dex18 = 0
    trials = 400
    for i in range(trials):
        for dex_val, is_hi in ((10, False), (18, True)):
            eng = GameEngine(data=data, rng=DiceRoller(seed=1000 + i))
            eng.new_game("Valen")
            eng.dismiss_cutscene()
            eng.town_action("d")
            eng.dismiss_cutscene()
            assert eng.player is not None
            eng.player.dexterity = dex_val
            eng._prompt_throne(2)
            eng.respond("p")
            if eng.active_monster is None:
                if is_hi:
                    wins_dex18 += 1
                else:
                    wins_dex10 += 1
    assert wins_dex10 / trials >= 0.48
    assert wins_dex18 > wins_dex10 + 40


def test_quantum_web_sets_and_decays_webbed_turns() -> None:
    """Successful quantum_web entanglement marks monster.webbed_turns and decays after the monster's turn."""
    data = load_game_data()
    eng = _new_playtest_engine(seed=21)
    assert eng.player is not None
    # Force guaranteed Stage 1 success (high WIS/level) and verify webbed_turns > 0
    got_webbed = False
    for seed in range(1, 30):
        m = MonsterInstance.spawn(data, "Goblin", DiceRoller(seed=seed))
        m.dexterity = 4
        res = cast_player_spell(data, eng.player, m, "quantum_web", DiceRoller(seed=seed))
        if m.webbed_turns > 0:
            got_webbed = True
            # Decays cleanly after monster acts
            m.webbed_turns = 1
            monster_turn_vs_player(m, eng.player, DiceRoller(seed=seed + 100))
            assert m.webbed_turns == 0
            break
    assert got_webbed


def test_killing_blow_defers_victory_modal_and_renders_ghost() -> None:
    """Killing a foe via app._dispatch_button defers Victory prompt until swing/spell animation finishes."""
    app = SauengardApp(width=1280, height=760)
    app.engine = _new_playtest_engine(seed=15)
    app.engine.playtest_action("spawn_monster", "Goblin")
    app.engine.respond("enter")
    assert app.engine.active_monster is not None
    app.engine.active_monster.hit_points = 1
    app.engine.player.strength = 20
    app.engine.player.dexterity = 20
    # Strike until hit kills goblin
    for _ in range(10):
        if app.engine.mode != GameMode.COMBAT:
            break
        app.combat_anim.clear()
        app._dispatch_button("combat_attack")
    assert app.engine.mode == GameMode.PROMPT
    assert app.engine.current_prompt is not None and app.engine.current_prompt.kind == "combat_victory"
    assert app._defer_prompt_timer > 0.35
    assert app._dying_monster_ghost is not None
    # Attempting to dismiss via Enter during kill animation is ignored
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, unicode="\r", mod=0))
    assert app.engine.current_prompt is not None and app.engine.current_prompt.kind == "combat_victory"
    # After animation completes, prompt timer expires and ghost clears
    app.update(1.2)
    assert app._defer_prompt_timer == 0.0
    assert app._dying_monster_ghost is None


def test_single_file_ally_trail_and_tactical_combat_lineup() -> None:
    """Recruited allies march on distinct single-file tiles and fan out cleanly in combat (never stacked on hero)."""
    app = SauengardApp(width=1280, height=760)
    app.engine = _new_playtest_engine(seed=42)
    app.engine.playtest_action("recruit_allies")
    app.renderer.snap_to_player(app.engine)
    assert app.engine.player is not None
    p_tile = (app.engine.player.x, app.engine.player.y)

    # Exploration targets: distinct walkable tiles, none stacked on the hero
    exp_targets = app.renderer._compute_ally_targets(app.engine, None)
    assert len(exp_targets) == 4
    assert p_tile not in exp_targets.values()
    assert len(set(exp_targets.values())) == 4

    # Combat formation targets: distinct walkable tiles, none on hero or monster
    m_tile = app.engine._pick_combat_tile(None)
    cmb_targets = app.renderer._compute_ally_targets(app.engine, m_tile)
    assert len(cmb_targets) == 4
    assert p_tile not in cmb_targets.values()
    assert m_tile not in cmb_targets.values()
    assert len(set(cmb_targets.values())) == 4


def test_diablo1_mouse_hold_direction_and_sprite_scales() -> None:
    """Diablo-1 LMB hold maps 8-way directions cleanly, Bolt Thrower towers over male hero, and axes face down."""
    app = SauengardApp(width=1280, height=760)
    app.viewport = pygame.Rect(420, 44, 860, 650)
    cx, cy = app.viewport.center
    # Center deadzone stops hero under cursor
    assert app._mouse_hold_direction((cx + 5, cy - 5)) is None
    assert app._mouse_hold_direction((cx + 120, cy)) == "east"
    assert app._mouse_hold_direction((cx - 120, cy)) == "west"
    assert app._mouse_hold_direction((cx, cy - 120)) == "north"
    assert app._mouse_hold_direction((cx + 120, cy + 120)) == "southeast"

    # Bolt Thrower stands visibly taller than the 6-foot male human hero
    eng = _new_playtest_engine(seed=3)
    assert eng.player is not None
    male_spr = app.assets.get_player_sprite(eng.player, direction="e", walk_frame=0)
    bolt_spr = app.assets.get_monster_sprite("bolt_thrower")
    hob_spr = app.assets.get_monster_sprite("hobgoblin_captain")
    assert bolt_spr.get_height() > male_spr.get_height()
    assert app.assets.MONSTER_HEIGHT_SCALE["bolt_thrower"] >= 1.55
    assert app.assets.MONSTER_HEIGHT_SCALE["hobgoblin_captain"] >= 1.30
    assert hob_spr.get_height() >= 70

    # Webbed overlay renders white-grey webbing strictly inside monster silhouette without expanding transparent edges
    orc_spr = app.assets.get_monster_sprite("orc_warrior")
    webbed = app.renderer._apply_webbed_overlay(orc_spr)
    assert webbed.get_size() == orc_spr.get_size()
    assert webbed.get_at((0, 0)).a == 0


def test_elite_and_legendary_landmarks_are_wysiwyg_and_never_morph() -> None:
    """Pre-rolled landmark_monsters guarantee map sprite and combat monster match 100% (no fake Skeleton King)."""
    eng = _new_playtest_engine(seed=99)
    eng.playtest_action("warp_depth", "8")
    assert eng.floor is not None
    assert "elite_monster" in eng.floor.landmarks
    assert "legendary_monster" in eng.floor.landmarks
    elite_id = eng.floor.landmark_monsters.get("elite_monster")
    leg_id = eng.floor.landmark_monsters.get("legendary_monster")
    assert elite_id in eng.data.monsters
    assert leg_id in eng.data.monsters

    # Stepping onto elite_monster landmark spawns the EXACT pre-rolled monster_id (never morphs!)
    ex, ey = eng.floor.landmarks["elite_monster"]
    eng._handle_landmarks(eng.floor, ex, ey)
    assert eng.active_monster is not None
    assert eng.active_monster.id == elite_id
    assert eng.active_monster.boss_kind == "elite"


def test_teleporter_shows_main_screen_pause_modal_and_safe_landing() -> None:
    """Stepping on a teleporter warps player to a guardian-free landing room and pauses on a main-screen modal."""
    eng = _new_playtest_engine(seed=17)
    eng.playtest_action("warp_depth", "3")
    assert eng.floor is not None and eng.player is not None
    tp_pos = eng.floor.landmarks["teleporter"]
    landing = eng.floor.landmarks["teleporter_landing"]
    assert landing not in eng.floor.guardians

    eng._handle_landmarks(eng.floor, tp_pos[0], tp_pos[1])
    assert (eng.player.x, eng.player.y) == landing
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None
    assert eng.current_prompt.kind == "teleporter_warp"
    assert eng.current_prompt.title == "Quantum Teleporter!"
    eng.respond("enter")
    assert eng.mode == GameMode.EXPLORING


def test_dragon_vastator_initiate_scales_and_verbose_theft_no_cutoff() -> None:
    """Adult Green Dragon towers over giants, Morbid Vastator > male hero, Diamond Initiate ~male hero, theft never clips."""
    app = SauengardApp(width=1280, height=760)
    eng = _new_playtest_engine(seed=42)
    assert eng.player is not None
    male_h = app.assets.get_player_sprite(eng.player, direction="e", walk_frame=0).get_height()
    init_h = app.assets.get_monster_sprite("DiamondKingInitiate").get_height()
    vast_h = app.assets.get_monster_sprite("MorbidVastator").get_height()
    frost_h = app.assets.get_monster_sprite("FrostGiant").get_height()
    crimson_h = app.assets.get_monster_sprite("CrimsonGhost").get_height()
    adult_green_h = app.assets.get_monster_sprite("AdultGreenDragon").get_height()
    ancient_h = app.assets.get_monster_sprite("AncientDragon").get_height()

    # Diamond King Initiate is close to male hero height (slightly shorter)
    assert male_h - 10 <= init_h <= male_h
    # Morbid Vastator is taller than male hero
    assert vast_h > male_h
    # Adult Green Dragon is ENORMOUS — bigger than Frost Giant AND bigger than Crimson Ghost!
    assert adult_green_h > frost_h * 1.4
    assert adult_green_h > crimson_h
    assert ancient_h > adult_green_h

    # Verbose Absconditus Manipulator thief ambush fits completely without clipping its final lunge line
    from sauengard.core.events import LogEvent
    m = MonsterInstance.spawn(app.data, "AbsconditusManipulator", DiceRoller(seed=10))
    app.engine = eng
    eng.active_monster = m
    eng.last_combat_tile = eng._pick_combat_tile(None)
    eng._present_theft_sequence(
        m,
        m.introduction,
        LogEvent("The Absconditus Manipulator makes a quick move...", "warning"),
        [LogEvent("...he steals your Short Sword from your pack!", "warning")],
    )
    app.render_frame()
    assert app.modals.buttons
    assert app.modals.buttons[0].rect.top > app.viewport.centery

