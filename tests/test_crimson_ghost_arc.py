"""Tests for the secret Crimson Ghost 3-stage Easter-egg arc, Cyclotrode Shard relic,
Memorial Cairn overnight 3D skull etching, and Bestiary unique standing.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from sauengard.core.bestiary import build_bestiary, filter_bestiary
from sauengard.core.combat import (
    _monster_paralyze,
    player_melee,
    spawn_monster_for_encounter,
)
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import AudioEvent, CombatFxEvent, GameMode
from sauengard.core.models import Item, MonsterInstance, PlayerState
from sauengard.core.save_load import load_game, save_game
from sauengard.gfx.app import SauengardApp


def _make_hero_engine(tmp_path: Path, *, level: int = 24, depth: int = 26) -> GameEngine:
    data = load_game_data()
    eng = GameEngine(data, rng=DiceRoller(seed=1946), save_dir=tmp_path)
    eng.new_game(
        "Vex",
        stats={"strength": 18, "dexterity": 16, "constitution": 18, "intelligence": 16, "wisdom": 14, "charisma": 12},
        skip_intro=True,
    )
    p = eng.player
    assert p is not None
    p.level = level
    p.maximum_hit_points = 1200
    p.hit_points = 1200
    p.invulnerable = True
    p.maximum_quantum_units = 60
    p.quantum_units = 60
    p.queen_slain = True
    p.deaf_one_slain = True
    p.in_town = False
    p.in_a_pit = False
    p.first_descent_done = True
    p.dungeon_level = depth
    p.wielded_weapon = Item.from_catalog(data, "WeirdSword")
    eng._load_current_floor(update_fov=False)
    eng.mode = GameMode.EXPLORING
    return eng


def test_crimson_ghost_never_random_spawn_and_spawns_on_depths_15_to_19(tmp_path: Path) -> None:
    """CrimsonGhost is excluded from random Act I encounters and appears as a non-combat apparition on Depths 15-19."""
    data = load_game_data()
    p = PlayerState.create_new(
        data,
        "Scout",
        {"strength": 16, "dexterity": 14, "constitution": 15, "intelligence": 14, "wisdom": 12, "charisma": 10},
        world_seed=99,
    )
    rng = DiceRoller(seed=99)
    for d in (15, 17, 18, 19, 20):
        p.dungeon_level = d
        for _ in range(30):
            m = spawn_monster_for_encounter(data, p, "regular", rng)
            assert m.id != "CrimsonGhost"

    # Depths 15-19 foreshadowing apparition dematerializes on approach with zero combat!
    eng = _make_hero_engine(tmp_path, level=18, depth=17)
    assert eng.player is not None
    eng.player.crimson_ghost_stage = 0
    res = eng._start_encounter("crimson_ghost_apparition", monster_id="CrimsonGhost")
    assert eng.player.crimson_ghost_stage == 1
    assert "CrimsonGhost" in eng.player.encountered_monsters
    assert eng.active_monster is None
    assert eng.pending_crimson_vanish_fx is not None
    assert eng.pending_crimson_vanish_fx["kind"] == "dematerialize"
    assert any(isinstance(e, AudioEvent) and e.track_id == "crimson_dematerialize" for e in res)
    assert eng.current_prompt is not None and eng.current_prompt.kind == "crimson_ghost_event"


def test_crimson_ghost_duel1_and_duel2_full_arc_and_save_roundtrip(tmp_path: Path) -> None:
    """Duel #1 clamps at 10% HP and dematerializes (+12k XP); Duel #2 surges to 100% HP then gifts Cyclotrode Shard (+25k XP)."""
    eng = _make_hero_engine(tmp_path, level=25, depth=26)
    p = eng.player
    assert p is not None
    p.crimson_ghost_stage = 1
    xp_before_d1 = p.experience

    # --- DUEL #1 (Depth 26) ---
    eng._start_encounter("crimson_ghost_duel1", monster_id="CrimsonGhost")
    while eng.mode == GameMode.PROMPT and eng.current_prompt is not None:
        eng.respond(eng.current_prompt.options[0].key)
    assert eng.mode == GameMode.COMBAT
    assert eng.active_monster is not None and eng.active_monster.id == "CrimsonGhost"
    m1 = eng.active_monster
    assert m1.max_hit_points == 1950 and m1.armor_class == 23

    # Even a massive lethal hit MUST clamp at 10% and NEVER slay him!
    m1.hit_points = 10
    events_d1: list = []
    triggered = eng._check_crimson_ghost_threshold(events_d1)
    assert triggered is True
    assert p.crimson_ghost_stage == 2
    assert p.crimson_ghost_duel1_depth == 26
    assert p.slain_counts.get("CrimsonGhost", 0) == 0
    assert p.experience >= xp_before_d1 + 12000
    assert eng.active_monster is None
    assert eng.pending_crimson_vanish_fx is not None
    assert any(isinstance(e, AudioEvent) and e.track_id == "crimson_dematerialize" for e in events_d1)
    assert eng.current_prompt is not None and eng.current_prompt.kind == "crimson_ghost_event"
    eng.respond("enter")
    while eng.mode == GameMode.PROMPT and eng.current_prompt is not None:
        eng.respond(eng.current_prompt.options[0].key)

    # --- DUEL #2 (Depth 28 >= max(28, 26 + 2)) ---
    p.dungeon_level = 28
    eng._load_current_floor(update_fov=False)
    assert any(g.get("kind") == "crimson_ghost_duel2" for g in eng.floor.guardians.values())  # type: ignore[union-attr]

    xp_before_d2 = p.experience
    eng._start_encounter("crimson_ghost_duel2", monster_id="CrimsonGhost")
    while eng.mode == GameMode.PROMPT and eng.current_prompt is not None:
        eng.respond(eng.current_prompt.options[0].key)
    assert eng.mode == GameMode.COMBAT
    m2 = eng.active_monster
    assert m2 is not None and m2.max_hit_points == 2450 and m2.armor_class == 24

    # Drive to <= 10% HP -> Beat 1: surges VISIBLY back to 100% HP!
    m2.hit_points = 5
    events_b1: list = []
    assert eng._check_crimson_ghost_threshold(events_b1) is True
    assert m2.hit_points == m2.max_hit_points == 2450
    assert eng.active_monster is m2
    assert any(isinstance(e, AudioEvent) and e.track_id == "crimson_surge" for e in events_b1)
    assert any(isinstance(e, CombatFxEvent) and "100% FULL MIGHT" in e.label for e in events_b1)
    assert eng.current_prompt is not None and eng.current_prompt.kind == "crimson_ghost_surge"

    # Continue -> Beat 2: gifts passive Cyclotrode Shard, sets Stage 3, +25,000 XP, saves to disk, vanishes!
    step_b2 = eng.respond("enter")
    assert p.crimson_ghost_stage == 3
    assert p.has_cyclotrode_shard is True
    assert p.slain_counts.get("CrimsonGhost", 0) == 0
    assert p.experience >= xp_before_d2 + 25000
    assert eng.active_monster is None
    assert eng.pending_crimson_vanish_fx is not None
    assert any(isinstance(e, AudioEvent) and e.track_id == "crimson_dematerialize" for e in step_b2.events)
    assert eng.current_prompt is not None and eng.current_prompt.kind == "crimson_ghost_reward"
    assert "CYCLOTRODE SHARD" in eng.current_prompt.body

    # Verify save/load round-trip preserves all Crimson Ghost & Cyclotrode Shard state
    save_path = save_game(p, save_dir=tmp_path)
    loaded = load_game(save_path)
    assert loaded.crimson_ghost_stage == 3
    assert loaded.crimson_ghost_duel1_depth == 26
    assert loaded.has_cyclotrode_shard is True
    assert loaded.slain_counts.get("CrimsonGhost", 0) == 0


def test_crimson_ghost_victory_guard_and_depth32_salute(tmp_path: Path) -> None:
    """Even a direct _resolve_combat_victory call on CrimsonGhost intercepts safely; Depth 32+ salute heals party full."""
    eng = _make_hero_engine(tmp_path, level=28, depth=26)
    p = eng.player
    assert p is not None
    p.crimson_ghost_stage = 1
    eng._start_encounter("crimson_ghost_duel1", monster_id="CrimsonGhost")
    while eng.mode == GameMode.PROMPT and eng.current_prompt is not None:
        eng.respond(eng.current_prompt.options[0].key)
    assert eng.active_monster is not None
    eng.active_monster.hit_points = 0
    eng._resolve_combat_victory(grant_loot=True)
    assert p.slain_counts.get("CrimsonGhost", 0) == 0
    assert p.crimson_ghost_stage == 2

    # Stage 3 Depth 32+ Salute restores HP, QP, clears poison/necrotic, and dematerializes
    p.crimson_ghost_stage = 3
    p.hit_points = 42
    p.quantum_units = 3
    p.poisoned = True
    p.necrotic = True
    res = eng._start_encounter("crimson_ghost_salute", monster_id="CrimsonGhost")
    assert p.hit_points == p.maximum_hit_points
    assert p.quantum_units == p.maximum_quantum_units
    assert p.poisoned is False and p.necrotic is False
    assert eng.pending_crimson_vanish_fx is not None
    assert any(isinstance(e, AudioEvent) and e.track_id == "crimson_dematerialize" for e in res)


def test_cyclotrode_shard_melee_bypass_and_paralysis_immunity() -> None:
    """Cyclotrode Shard adds crimson lightning bonus damage bypassing Magic Immunity and grants Paralysis immunity."""
    data = load_game_data()
    p = PlayerState.create_new(
        data,
        "Vex",
        {"strength": 20, "dexterity": 16, "constitution": 16, "intelligence": 14, "wisdom": 12, "charisma": 10},
        world_seed=7,
    )
    p.level = 26
    p.dungeon_level = 28
    p.wielded_weapon = Item.from_catalog(data, "WeirdSword")
    p.has_cyclotrode_shard = True

    target = spawn_monster_for_encounter(data, p, "regular", DiceRoller(seed=7), monster_id="TheDeafOne")
    target.armor_class = 2
    target.immunities = ["Magic", "Quantum"]
    dmg, evs = player_melee(p, target, DiceRoller(seed=11))
    assert dmg > 0
    assert any(isinstance(e, CombatFxEvent) and e.effect_id == "cyclotrode_shard" and "CYCLOTRODE" in e.label for e in evs)

    paralyzer = spawn_monster_for_encounter(data, p, "regular", DiceRoller(seed=3), monster_id="Ghoul")
    paralyzer.can_paralyze = True
    paralyzer.paralyze_turns = 2
    hp_before = p.hit_points
    all_p_evs: list = []
    for s in range(1, 20):
        all_p_evs.extend(_monster_paralyze(paralyzer, p, DiceRoller(seed=s)))
    assert p.hit_points == hp_before
    assert any(isinstance(e, CombatFxEvent) and e.label == "SHARD IMMUNE" for e in all_p_evs)
    assert not any(isinstance(e, CombatFxEvent) and "PARALYZED" in e.label for e in all_p_evs)


def test_bestiary_standing_exclusion_and_cairn_visual_render(tmp_path: Path) -> None:
    """Bestiary excludes CrimsonGhost from Slain filter/counts, unlocks on Stage 1, and renders Town Cairn + Bestiary cleanly."""
    data = load_game_data()
    entries = build_bestiary(data)
    cg_entry = next(e for e in entries if e.id == "CrimsonGhost")
    assert cg_entry.boss_role == "Undying Phantom"

    slain_filtered = filter_bestiary(entries, "slain", slain_counts={"CrimsonGhost": 5, "Goblin": 2})
    assert all(e.id != "CrimsonGhost" for e in slain_filtered)
    assert any(e.id == "Goblin" for e in slain_filtered)

    eng = GameEngine(data, rng=DiceRoller(seed=1946), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=eng)
    eng.new_game("Playtest", skip_intro=True)
    p = eng.player
    assert p is not None

    # Stage 1 Bestiary sighting
    p.crimson_ghost_stage = 1
    assert "CrimsonGhost" in app.modals.bestiary_discovered_ids(app.engine)
    app.modals.open_bestiary(app.engine)
    app.modals.bestiary_selected_id = "CrimsonGhost"
    app.modals.draw_bestiary(app.screen, app.engine, (0, 0))

    # Stage 3 Bestiary BEYOND DEATH + Cairn Etching + HUD Cyclotrode Shard pill
    eng.playtest_action("crimson_ghost_respect")
    assert p.crimson_ghost_stage == 3 and p.has_cyclotrode_shard is True
    app.modals.draw_bestiary(app.screen, app.engine, (0, 0))
    app.modals.bestiary_open = False

    # Fieldenberg Cairn render & Trophy Modal with carved 3D skull medallion
    eng.playtest_action("warp_town")
    app.render_frame()
    eng.town_action("cairn")
    eng.respond("trophies")
    assert eng.current_prompt is not None
    assert eng.current_prompt.context.get("crimson_skull_relief") is True
    app.render_frame()

    # Dungeon Dematerialize FX render
    eng.playtest_action("warp_depth", "17")
    res = eng.playtest_action("crimson_ghost_apparition")
    app._consume_result(res)
    assert app._crimson_vanish_fx is not None
    app._crimson_vanish_fx["age"] = 0.42
    app.render_frame()
    pygame.quit()
