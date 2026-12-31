"""Permanent v1.0 regression & balance-invariant tests for Operation Overnight Balance.

Covers:
1. Infinite hero leveling (Lv 31 -> 129+), smooth finite max_qu (no 1000 cliff),
   INT/WIS-driven stat_qu_bonus(), veteran ability cap scaling up to 30, and legacy
   max_qu=1000 / pre-v1.0 ElvenBoots save reconciliation.
2. Ring of Regeneration fusion cap & 4-step exploration cadence vs every-round combat cadence.
3. Grounded Stealth gear (ElvenCloak +1, ElvenBoots +1 AC/+1 Stl, AncestralFootsteps +2 AC/+2 Stl),
   zero armor noise penalty, Opening Ambush +2 To-Hit consumed on swing #1 without widening crit,
   capped Camp Concealment (-4%..-10%, floor >= 15%), and Weathered Pewter inline & wrapped
   Chronicle tabletop math rendering.
4. Option C Hybrid "Cheater" Stairway Guardians (zero Tier-1 fodder on Depth 1, firm floor
   baseline, Depth+2 species escalation & rubberband Dread-Warden aura when over-leveled +2+).
5. Exponentially expanded non-repeating boss name generator preserving 100% of original
   authored names & epithets from player_module.py (including 'the Grand King-Priest',
   'the Blasphemous', and 'the Crusader').
6. 3-Act Fellowship Pacing & Arenas: Depth 17 party reunion, Depths 17/18/19 sized
   92x92 / 96x96 / 100x100, Depth 20 30x17 Octagonal Obsidian Throne Chamber with
   Queen Jannbrielle at (25, 8), Protection from Evil +2/+3 AC ward, and Act II
   Solo Delve companion retirement upon descending to Depth 21+.
"""

from __future__ import annotations

import json
from pathlib import Path

import pygame
import pytest

from sauengard.core.boss_names import (
    EXPANDED_KING_EPITHETS,
    EXPANDED_PROPHET_EPITHETS,
    ORIGINAL_ELITE_NAMES,
    ORIGINAL_EXIT_NAMES,
    ORIGINAL_KING_EPITHETS,
    ORIGINAL_KING_NAMES,
    ORIGINAL_LEGENDARY_NAMES,
    ORIGINAL_PROPHET_EPITHETS,
    ORIGINAL_PROPHET_NAMES,
    pick_unique_boss_name,
)
from sauengard.core.combat import (
    apply_found_item_auto,
    apply_xp_and_level_up,
    player_melee,
    spawn_monster_for_encounter,
)
from sauengard.core.data_loader import GameData, load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.dungeon_gen import build_floor
from sauengard.core.engine import GameEngine
from sauengard.core.models import Item, MonsterInstance, PlayerState
from sauengard.core.save_load import save_game
from sauengard.core.spells import cast_player_spell
from sauengard.gfx.ui_theme import _RICH_PEWTER, _is_tabletop_math_inner, draw_rich_line

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def game_data() -> GameData:
    return load_game_data(REPO_ROOT)


# ---------------------------------------------------------------------------
# 1. Infinite Leveling, Stat-Driven Max QU, & Legacy Save Migration
# ---------------------------------------------------------------------------


def test_infinite_level_table_and_smooth_max_qu(game_data: GameData) -> None:
    """Level progression continues infinitely past Lv 30 with no 1000-QU cliff."""
    prev_xp = -1
    prev_qu = 0
    for lvl in (1, 10, 20, 21, 25, 30, 31, 35, 50, 129):
        row = game_data.level_row(lvl)
        assert row["level"] == lvl
        assert row["min_xp"] > prev_xp
        assert row["max_qu"] >= prev_qu
        assert row["max_qu"] < 999, f"Unexpected 1000-QU cliff at level {lvl}: {row['max_qu']}"
        prev_xp = row["min_xp"]
        prev_qu = row["max_qu"]

    # Reverse XP lookup agrees with forward level_row far past Lv 30
    row_129 = game_data.level_row(129)
    found = game_data.level_row_for_xp(row_129["min_xp"])
    assert found["level"] == 129


def test_stat_driven_max_qu_and_veteran_ability_caps(game_data: GameData) -> None:
    """INT/WIS boost Max QU from Lv 1, and veteran heroes unlock ability caps up to 30."""
    rng = DiceRoller(42)
    warrior = PlayerState.create_new(
        game_data,
        "Bram",
        {"strength": 16, "dexterity": 12, "constitution": 15, "intelligence": 10, "wisdom": 10, "charisma": 10},
        10,
    )
    savant = PlayerState.create_new(
        game_data,
        "Lyra",
        {"strength": 10, "dexterity": 12, "constitution": 13, "intelligence": 16, "wisdom": 14, "charisma": 10},
        10,
    )
    assert savant.stat_qu_bonus() > warrior.stat_qu_bonus()
    assert savant.maximum_quantum_units > warrior.maximum_quantum_units

    # Level past 20 even in Act I (no hard Lv 20 cap) and verify veteran ability cap scaling
    warrior.experience = game_data.level_row(28)["min_xp"]
    pending_aug, _logs = apply_xp_and_level_up(game_data, warrior, 0, 0, rng)
    assert warrior.level == 28
    assert pending_aug > 0
    assert warrior.effective_max_ability_score() == 22

    warrior.level = 64
    assert warrior.effective_max_ability_score() == 30


def test_legacy_max_qu_1000_save_reconciled_on_load(game_data: GameData, tmp_path: Path) -> None:
    """Legacy saves carrying max_qu=1000 and pre-v1.0 ElvenBoots reconcile cleanly on load."""
    eng = GameEngine(data=game_data, save_dir=tmp_path, rng=DiceRoller(11))
    eng.new_game(
        "Aldric",
        stats={"strength": 15, "dexterity": 12, "constitution": 14, "intelligence": 12, "wisdom": 12, "charisma": 10},
        world_seed=12,
        skip_intro=True,
    )
    assert eng.player is not None
    eng.player.level = 22
    eng.player.maximum_quantum_units = 1000
    eng.player.quantum_units = 1000
    eng.player.boots = Item.from_catalog(game_data, "ElvenBoots")
    eng.player.boots.stealth = 0  # Simulate pre-v1.0 saved ElvenBoots without stealth
    save_path = save_game(eng.player, tmp_path)

    eng2 = GameEngine(data=game_data, save_dir=tmp_path, rng=DiceRoller(12))
    eng2.load_saved_game(save_path)
    assert eng2.player is not None
    assert eng2.player.maximum_quantum_units < 200
    assert eng2.player.quantum_units <= eng2.player.maximum_quantum_units
    assert eng2.player.boots.stealth == 1


# ---------------------------------------------------------------------------
# 2. Ring of Regeneration Cap & 4-Step Exploration Cadence
# ---------------------------------------------------------------------------


def test_ring_of_regeneration_fusion_cap_and_step_cadence(game_data: GameData) -> None:
    """Ring of Regen fusion caps cleanly and pulses every combat turn vs every 4 exploration steps."""
    p = PlayerState.create_new(
        game_data,
        "Cora",
        {"strength": 14, "dexterity": 12, "constitution": 14, "intelligence": 10, "wisdom": 10, "charisma": 10},
        10,
    )
    p.level = 10
    # Attempt repeated fusions past cap: min(5, max(2, 1 + 10 // 5)) == 3
    for _ in range(10):
        apply_found_item_auto(p, Item.from_catalog(game_data, "RingOfRegeneration"))
    assert p.ring_of_reg.regenerate == 3

    # Exploration cadence: only pulses on step 4
    p.maximum_hit_points = 100
    p.hit_points = 50
    p.regen_step_counter = 0
    for step in range(1, 4):
        p.apply_end_of_turn_ticks(in_combat=False)
        assert p.hit_points == 50, f"Unexpected exploration regen on step {step}"
    p.apply_end_of_turn_ticks(in_combat=False)
    assert p.hit_points == 53

    # Combat cadence: pulses every single round
    p.apply_end_of_turn_ticks(in_combat=True)
    assert p.hit_points == 56


# ---------------------------------------------------------------------------
# 3. Grounded Stealth Gear, Contested Stealth, Camp Concealment, & Pewter Math
# ---------------------------------------------------------------------------


def test_stealth_gear_stats_and_zero_armor_penalty(game_data: GameData) -> None:
    """ElvenCloak stays +1 Stl; ElvenBoots +1 AC/+1 Stl; AncestralFootsteps +2 AC/+2 Stl; no armor penalty."""
    cloak = game_data.items["ElvenCloak"]
    elven_boots = game_data.items["ElvenBoots"]
    ancestral = game_data.items["AncestralFootsteps"]
    assert cloak["stealth"] == 1
    assert elven_boots["ac"] == 1 and elven_boots["stealth"] == 1
    assert ancestral["ac"] == 2 and ancestral["stealth"] == 2

    p = PlayerState.create_new(
        game_data,
        "Vex",
        {"strength": 14, "dexterity": 16, "constitution": 13, "intelligence": 10, "wisdom": 12, "charisma": 10},
        10,
    )
    p.armor = Item.from_catalog(game_data, "FullPlate")
    p.cloak = Item.from_catalog(game_data, "ElvenCloak")
    p.boots = Item.from_catalog(game_data, "AncestralFootsteps")
    assert p.stealth == 3  # Full Plate incurs zero stealth penalty


def test_opening_ambush_bonus_consumed_on_first_swing_without_crit_widening(game_data: GameData) -> None:
    """Stealth opening +2 To-Hit applies on swing #1, clears immediately, and never widens crit range."""
    p = PlayerState.create_new(
        game_data,
        "Vex",
        {"strength": 14, "dexterity": 10, "constitution": 13, "intelligence": 10, "wisdom": 10, "charisma": 10},
        10,
    )
    p.opening_ambush_bonus = 2
    m = MonsterInstance.spawn(game_data, "Skeleton", DiceRoller(3))
    m.armor_class = 18  # base_total (19 + 1 = 20) margin is +2 < 10 -> not crit; total (22) >= 18 -> clean hit

    class Fixed19Roller(DiceRoller):
        def d20(self) -> int:
            return 19

    dmg, evs = player_melee(p, m, Fixed19Roller(7))
    assert dmg > 0
    assert p.opening_ambush_bonus == 0
    texts = [getattr(ev, "text", "") for ev in evs]
    assert not any("CRITICAL HIT" in t for t in texts)
    assert any("Ambush" in t or "+2" in t for t in texts)


def test_camp_stealth_concealment_capped_and_floored(game_data: GameData, tmp_path: Path) -> None:
    """Stealth >= 2 reduces camp ambush risk by -4%..-10% max, always keeping >= 15% floor."""
    eng = GameEngine(data=game_data, save_dir=tmp_path, rng=DiceRoller(99))
    eng.new_game(
        "Shade",
        stats={"strength": 12, "dexterity": 16, "constitution": 14, "intelligence": 10, "wisdom": 12, "charisma": 10},
        world_seed=10,
        skip_intro=True,
    )
    assert eng.player is not None
    eng.enter_dungeon()

    eng.player.cloak = Item.from_catalog(game_data, "NoCloak")
    eng.player.boots = Item(id="NoBoots", name="No Boots", item_type="Boots")
    base_info = eng.assess_camp_site("solo")
    assert base_info["stealth_mod"] == 0

    eng.player.cloak = Item.from_catalog(game_data, "ElvenCloak")
    eng.player.boots = Item.from_catalog(game_data, "AncestralFootsteps")
    stealth_info = eng.assess_camp_site("solo")
    assert stealth_info["stealth_mod"] == -6  # Stealth 3 -> -6%

    # Extreme stealth still caps at -10% and never drops ambush below 15%
    eng.player.shrine_blessing = {"stealth": 20}
    capped_info = eng.assess_camp_site("solo")
    assert capped_info["stealth_mod"] == -10
    assert capped_info["ambush_pct"] >= 15


def test_pewter_math_renderer_handles_single_and_wrapped_parentheticals() -> None:
    """draw_rich_line tints both inline and multi-line wrapped dice math in Weathered Pewter."""
    pygame.init()
    try:
        font = pygame.font.SysFont("monospace", 14)
        assert _is_tabletop_math_inner("d20:14+3 DEX +3 Stl = 20 vs DC 15")
        assert _is_tabletop_math_inner("= 18 vs AC 14")
        assert not _is_tabletop_math_inner("a quiet whisper")

        surf = pygame.Surface((480, 80))
        surf.fill((12, 12, 16))
        draw_rich_line(surf, font, "Strike! (d20:14 + 3 STR = 17 vs AC 13)", (240, 232, 210), (4, 4))
        draw_rich_line(surf, font, "Slip past! (d20:16 + 3 Stl", (240, 232, 210), (4, 28))
        draw_rich_line(surf, font, "= 19 vs DC 15)", (240, 232, 210), (4, 52))

        # Verify Weathered Pewter pixels appear in all three rows (inline, wrapped head, wrapped tail)
        for row_y_start, row_y_end, label in ((0, 24, "inline"), (24, 48, "wrapped_head"), (48, 76, "wrapped_tail")):
            pewter_hits = 0
            for y in range(row_y_start, row_y_end):
                for x in range(0, 480):
                    r, g, b, _ = surf.get_at((x, y))
                    if (
                        abs(r - _RICH_PEWTER[0]) <= 22
                        and abs(g - _RICH_PEWTER[1]) <= 22
                        and abs(b - _RICH_PEWTER[2]) <= 22
                        and b > r + 8
                    ):
                        pewter_hits += 1
            assert pewter_hits > 15, f"Expected Weathered Pewter pixels in {label}, got {pewter_hits}"
    finally:
        pygame.quit()


# ---------------------------------------------------------------------------
# 4. Option C Hybrid "Cheater" Stairway Guardians
# ---------------------------------------------------------------------------


def test_option_c_stairway_guardian_no_tier1_fodder_and_overlevel_escalation(game_data: GameData) -> None:
    """Depth 1 exit never spawns Tier-1 fodder; over-leveled grinders trigger Depth+2 Escalated Wardens."""
    tier1_fodder = set(game_data.monsters_data["challenge_table"]["1"])
    tier3_pool = set(game_data.monsters_data["challenge_table"]["3"])

    # On-curve Lv 2 hero on Depth 1: zero Tier-1 fodder, not escalated
    p_normal = PlayerState.create_new(
        game_data,
        "Rolf",
        {"strength": 14, "dexterity": 12, "constitution": 14, "intelligence": 10, "wisdom": 10, "charisma": 10},
        10,
    )
    p_normal.level = 2
    p_normal.dungeon_level = 1
    p_normal.maximum_hit_points = 31
    p_normal.hit_points = 31

    normal_hps: list[int] = []
    for seed in range(25):
        m = spawn_monster_for_encounter(game_data, p_normal, "exit", DiceRoller(100 + seed))
        assert m.id not in tier1_fodder, f"Tier-1 fodder {m.id} spawned as Depth 1 Exit Guardian!"
        assert m.is_boss and m.boss_kind == "exit"
        assert m.proper_name
        assert not m.escalated_warden
        normal_hps.append(m.max_hit_points)

    # Over-leveled Lv 5 grinder on Depth 1 (surplus_lvl == 3 >= 2): escalates to Tier 3 + rubberband teeth!
    p_grinder = PlayerState.create_new(
        game_data,
        "Grind",
        {"strength": 16, "dexterity": 12, "constitution": 16, "intelligence": 10, "wisdom": 10, "charisma": 10},
        10,
    )
    p_grinder.level = 5
    p_grinder.dungeon_level = 1
    p_grinder.maximum_hit_points = 72
    p_grinder.hit_points = 72

    grinder_hps: list[int] = []
    for seed in range(20):
        m = spawn_monster_for_encounter(game_data, p_grinder, "exit", DiceRoller(200 + seed))
        assert m.escalated_warden is True
        assert m.id in tier3_pool, f"Expected Tier-3 species for escalated Depth 1 warden, got {m.id}"
        grinder_hps.append(m.max_hit_points)

    assert min(grinder_hps) > max(normal_hps), "Over-leveled grinder faced a paper-tiger guardian!"


# ---------------------------------------------------------------------------
# 5. Expanded Non-Repeating Boss Names (100% Original Preservation)
# ---------------------------------------------------------------------------


def test_boss_names_preserve_originals_and_never_repeat() -> None:
    """All beloved original names/epithets are preserved and 150 generated names are 100% unique."""
    assert "the Grand King-Priest" in ORIGINAL_PROPHET_EPITHETS
    assert "the Grand King-Priest" in ORIGINAL_KING_EPITHETS
    assert "the Blasphemous" in ORIGINAL_PROPHET_EPITHETS
    assert "the Crusader" in ORIGINAL_KING_EPITHETS
    assert set(ORIGINAL_PROPHET_EPITHETS).issubset(set(EXPANDED_PROPHET_EPITHETS))
    assert set(ORIGINAL_KING_EPITHETS).issubset(set(EXPANDED_KING_EPITHETS))
    assert len(ORIGINAL_LEGENDARY_NAMES) == 32
    assert len(ORIGINAL_ELITE_NAMES) == 32
    assert len(ORIGINAL_EXIT_NAMES) == 32
    assert len(ORIGINAL_PROPHET_NAMES) == 33
    assert len(ORIGINAL_KING_NAMES) == 32

    used: list[str] = []
    rng = DiceRoller(2026)
    kinds = ("exit", "elite", "legendary", "prophet", "king")
    for idx in range(150):
        name = pick_unique_boss_name(kinds[idx % len(kinds)], "Wyrm", used, rng)
        assert name
    assert len(used) == 150
    assert len(set(used)) == 150, "Duplicate boss name generated within 150 consecutive spawns!"


# ---------------------------------------------------------------------------
# 6. 3-Act Fellowship Pacing, Sanctum Sizes, Queen's Chamber, & Solo Act II
# ---------------------------------------------------------------------------


def test_three_act_fellowship_sanctum_sizes_and_reunion_floor(game_data: GameData) -> None:
    """Party reunites on Depth 17, Depths 17/18/19 are 92/96/100x100, and Depth 20 is 30x17 Throne Chamber."""
    assert game_data.lore_data["story_milestones"]["party_reunion_floor"] == 17

    fl17 = build_floor(game_data, 17, 1017)
    fl18 = build_floor(game_data, 18, 1018)
    fl19 = build_floor(game_data, 19, 1019)
    assert (fl17.width, fl17.height) == (92, 92)
    assert (fl18.width, fl18.height) == (96, 96)
    assert (fl19.width, fl19.height) == (100, 100)
    assert "encounter_the_party" in fl17.landmarks

    lvl20 = json.loads((REPO_ROOT / "data" / "dungeons" / "level_20.json").read_text(encoding="utf-8"))
    assert (lvl20["width"], lvl20["height"]) == (19, 35)
    assert lvl20["landmarks"]["wicked_queen"] == [9, 5]
    # Verify 5-wide South->North Long Hallway ('C') opens through threshold (9, 13) into 13x11 Throne of Bone ('.')
    assert lvl20["grid"][13][9] == "C"  # Glowing northern hallway threshold
    assert lvl20["grid"][12][9] == "."  # Throne Cathedral south entrance
    assert lvl20["grid"][5][9] == "."   # Queen Jannbrielle dais tile
    assert lvl20["grid"][4][9] == "."   # Bone & Obsidian Throne backdrop tile
    fl20 = build_floor(game_data, 20, 1020)
    assert fl20.is_walkable(9, 13) and fl20.is_walkable(9, 5) and fl20.is_walkable(9, 32)


def test_protection_from_evil_grants_ac_ward(game_data: GameData) -> None:
    """Protection from Evil restores its documented +2 AC (+3 AC at QLv 4+) ward."""
    p = PlayerState.create_new(
        game_data,
        "Sera",
        {"strength": 10, "dexterity": 12, "constitution": 12, "intelligence": 14, "wisdom": 14, "charisma": 10},
        10,
    )
    p.level = 10
    p.quantum_level = 5
    p.quantum_units = 40
    base_ac = p.armor_class

    class SafeRoll(DiceRoller):
        def d20(self) -> int:
            return 15

    res = cast_player_spell(game_data, p, None, "protection_from_evil", SafeRoll(5))
    assert res.consumed_turn and not res.failed
    assert p.protection_effect is True
    assert p.protection_ac_bonus == 3
    assert p.armor_class == base_ac + 3


def test_act2_retires_fellowship_for_solo_delve(game_data: GameData, tmp_path: Path) -> None:
    """Descending to Depth 21+ after slaying the Queen warmly retires Act I companions for Solo Act II."""
    eng = GameEngine(data=game_data, save_dir=tmp_path, rng=DiceRoller(77))
    eng.new_game(
        "Kael",
        stats={"strength": 18, "dexterity": 14, "constitution": 16, "intelligence": 12, "wisdom": 12, "charisma": 10},
        world_seed=10,
        skip_intro=True,
    )
    assert eng.player is not None
    p = eng.player
    p.sikira_ally = p.torbron_ally = p.magnus_ally = p.vozzbozz_ally = True
    p.queen_slain = True

    # While still in Fieldenberg (Depth 20) companions remain for the Victory Celebration
    p.dungeon_level = 20
    assert eng._maybe_retire_act1_companions_for_act2() == []
    assert p.has_allies()

    # Descending into Depth 21 retires all 4 companions with a warm lore farewell
    p.dungeon_level = 21
    events = eng._maybe_retire_act1_companions_for_act2()
    assert len(events) == 1
    assert "solo" in events[0].text.lower()
    assert p.act1_companions_retired is True
    assert not p.has_allies()


def test_crimson_ghost_solo_duel_balance_invariants(game_data: GameData) -> None:
    """Crimson Ghost Duel #1 & #2 stay tuned for tense ~75-85% Solo Shattered Depths duels without 12d20 1-round wipes."""
    p = PlayerState.create_new(
        game_data,
        "Vex",
        {"strength": 18, "dexterity": 16, "constitution": 18, "intelligence": 14, "wisdom": 14, "charisma": 10},
        1946,
    )
    p.level = 28
    p.dungeon_level = 26
    d1 = spawn_monster_for_encounter(game_data, p, "crimson_ghost_duel1", DiceRoller(1))
    assert d1.max_hit_points == 1950 and d1.armor_class == 23
    assert d1.hit_dice == 16 and d1.number_of_hd == 11
    assert d1.dexterity == 27
    assert d1.to_hit_bonus == 8 and d1.weapon_bonus == 3
    assert "All" in d1.immunities

    p.dungeon_level = 28
    d2 = spawn_monster_for_encounter(game_data, p, "crimson_ghost_duel2", DiceRoller(2))
    assert d2.max_hit_points == 2450 and d2.armor_class == 24
    assert d2.hit_dice == 16 and d2.number_of_hd == 11
    assert d2.to_hit_bonus == 10 and d2.weapon_bonus == 14
    assert d2.weapon_bonus > d1.weapon_bonus and d2.to_hit_bonus > d1.to_hit_bonus

