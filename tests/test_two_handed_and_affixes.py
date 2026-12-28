"""Tests for Lucino's matchup banter, Two-Handed Weapons & Shield Auto-Sling, War-Mauls, and Weapon Prefixes/Suffixes."""

from __future__ import annotations

import pathlib

import pygame

from sauengard.core.combat import (
    apply_weapon_affixes,
    pick_player_defense_feedback,
    player_melee,
    roll_loot_drops,
    weapon_matchup_multiplier,
)
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.inventory import item_grid_size, item_rarity_tier
from sauengard.core.models import Item, MonsterInstance, PlayerState
from sauengard.gfx.app import SauengardApp
from sauengard.gfx.assets import AssetManager


ROOT = pathlib.Path(__file__).resolve().parents[1]
TWO_HANDED_IDS = (
    "GreatSword",
    "GreatAxe",
    "ElvishGreatSword",
    "ElvishGreatAxe",
    "QuantumAxe",
    "IronWarMaul",
    "ObsidianMaul",
)


def test_lucino_banter_teaches_weapon_matchups_and_two_handed_rules() -> None:
    """Lucino's shop banter and outdoor Fieldenberg barks teach weapon matchups, 2H heft, and [X] swap."""
    data = load_game_data()
    lucino = data.lore_data["merchant_banter"]["lucino"]
    shop_text = " ".join(lucino["greet"] + lucino["browse"] + lucino["buy"]).lower()
    assert "bone" in shop_text and "mace" in shop_text
    assert "scale" in shop_text and "axe" in shop_text
    assert "two-handed" in shop_text and "shield" in shop_text
    assert "[x]" in shop_text

    fieldenberg = data.towns_data["fieldenberg"]
    lucino_npc = next(n for n in fieldenberg["npcs"] if n["id"] == "lucino")
    outdoor = " ".join(lucino_npc["barks"]["idle"] + lucino_npc["barks"]["deep"]).lower()
    assert "mace" in outdoor or "maul" in outdoor
    assert "two-handed" in outdoor or "shield" in outdoor


def test_two_handed_weapons_war_mauls_assets_and_shield_auto_sling() -> None:
    """All 7 2H weapons (including IronWarMaul & ObsidianMaul) sling shields cleanly and restore AC on [X] swap."""
    data = load_game_data()

    for wid in ("IronWarMaul", "ObsidianMaul"):
        assert wid in data.items
        assert wid in data.items_data["blacksmith_stock"]["Weapons"]
        assert wid in data.items_data["loot_categories"]["Weapons"]
        assert (ROOT / "assets" / "items" / f"{wid}.png").is_file()
        it = Item.from_catalog(data, wid)
        assert it.two_handed is True
        assert it.weapon_damage_type == "crushing"
        assert item_grid_size(it) == (1, 3)

    for folder in ("male_v2", "female_v2"):
        assert (ROOT / "assets" / "sprites" / "hero" / folder / "wpn_iron_war_maul.png").is_file()
        assert (ROOT / "assets" / "sprites" / "hero" / folder / "wpn_obsidian_maul.png").is_file()

    for wid in TWO_HANDED_IDS:
        assert Item.from_catalog(data, wid).two_handed is True
    for wid in ("ShortSword", "BroadSword", "ShortAxe", "BattleAxe", "IronMace", "SpikedFlail", "Morningstar", "QuantumSword", "QuantumFlail", "WeirdSword"):
        assert Item.from_catalog(data, wid).two_handed is False

    # Shield auto-sling AC & Quick-Swap toggle
    eng = GameEngine(data, rng=DiceRoller(seed=5))
    eng.new_game("Aldric")
    eng.dismiss_cutscene()
    p = eng.player
    assert p is not None
    p.armor = Item.from_catalog(data, "HalfPlate")
    p.shield = Item.from_catalog(data, "KiteShield")  # +2 AC
    p.wielded_weapon = Item.from_catalog(data, "BroadSword")
    p.swap_weapon = Item.from_catalog(data, "IronWarMaul")

    ac_1h = p.armor_class
    assert p.shield_stowed_by_two_hand is False
    assert p.effective_shield_ac == 2

    # [X] Quick-Swap to 2H IronWarMaul automatically slings Kite Shield (-2 AC) without kicking it out of slot!
    res = eng.quick_swap_weapon()
    assert p.wielded_weapon.id == "IronWarMaul"
    assert p.shield.id == "KiteShield"
    assert p.shield_stowed_by_two_hand is True
    assert p.effective_shield_ac == 0
    assert p.armor_class == ac_1h - 2
    assert any("slung" in getattr(e, "text", "").lower() for e in res.events)

    # Defense feedback never reports shield-blocking while shield is slung
    sfx, msg, lbl = pick_player_defense_feedback(p, "Orc", total=p.armor_class - 1)
    assert "shield" not in sfx and "kite shield" not in msg.lower()

    # [X] Quick-Swap back to 1H BroadSword immediately raises Kite Shield (+2 AC restored!)
    res2 = eng.quick_swap_weapon()
    assert p.wielded_weapon.id == "BroadSword"
    assert p.shield_stowed_by_two_hand is False
    assert p.armor_class == ac_1h
    assert any("raised" in getattr(e, "text", "").lower() for e in res2.events)


def test_weapon_prefixes_suffixes_combat_perks_and_save_roundtrip() -> None:
    """Verify data/affixes.json loading, combat effects (Warding, Bone-Breaker, Siphoning, Venom, Wyrd-Tap), and save JSON."""
    data = load_game_data()
    assert len(data.weapon_prefixes) == 8
    assert len(data.weapon_suffixes) == 8

    eng = GameEngine(data, rng=DiceRoller(seed=11))
    eng.new_game("Valk")
    eng.dismiss_cutscene()
    p = eng.player
    assert p is not None
    p.level = 8
    p.dungeon_level = 8
    p.strength = 18
    p.dexterity = 20
    p.armor = Item.from_catalog(data, "ScaleMail")
    p.shield = Item.from_catalog(data, "NoShield")

    # 1. Bone-Breaker + of Warding on IronWarMaul
    maul = Item.from_catalog(data, "IronWarMaul")
    base_dmg = maul.damage_bonus
    pre, suf = apply_weapon_affixes(data, p, maul, DiceRoller(seed=3), forced_prefix="bone_breaker", forced_suffix="warding")
    assert (pre, suf) == ("bone_breaker", "warding")
    assert maul.name == "Bone-Breaker Iron War-Maul of Warding"
    assert maul.damage_bonus == base_dmg + 1
    assert maul.affix_ac_bonus == 1
    assert item_rarity_tier(maul) == "quantum"  # double-affix glows violet!

    ac_before = p.armor_class
    p.wielded_weapon = maul
    assert p.armor_class == ac_before + 1  # of Warding grants +1 AC while wielded!

    # Bone-Breaker stacks +15% on top of Crushing +30% vs Skeleton -> 1.45x!
    skel = MonsterInstance.spawn(data, "Skeleton", DiceRoller(seed=1))
    mult, tag, _note = weapon_matchup_multiplier(maul, skel)
    assert mult == 1.45
    assert tag == "SHATTER!"

    # 2. Save/load round-trip preserves two_handed, prefix_id, suffix_id, and affix_mods
    saved = p.to_dict()
    reloaded = PlayerState.from_dict(saved)
    assert reloaded.wielded_weapon.two_handed is True
    assert reloaded.wielded_weapon.prefix_id == "bone_breaker"
    assert reloaded.wielded_weapon.suffix_id == "warding"
    assert reloaded.wielded_weapon.affix_ac_bonus == 1
    assert len(reloaded.wielded_weapon.affix_summary_lines) == 2

    # 3. of Siphoning heals HP on hit
    siphon_sword = Item.from_catalog(data, "BroadSword")
    apply_weapon_affixes(data, p, siphon_sword, DiceRoller(seed=4), forced_suffix="siphoning")
    assert item_rarity_tier(siphon_sword) == "enhanced"  # single-affix glows emerald!
    p.wielded_weapon = siphon_sword
    p.maximum_hit_points = 80
    p.hit_points = 50
    gob = MonsterInstance.spawn(data, "Goblin", DiceRoller(seed=1))
    gob.armor_class = 5
    gob.hit_points = gob.max_hit_points = 300
    dmg, evs = player_melee(p, gob, DiceRoller(seed=7))
    assert dmg > 0
    assert p.hit_points > 50
    assert any("siphons" in getattr(e, "text", "").lower() for e in evs)

    # 4. Dungeon loot drops naturally produce affixed weapons while Lucino's stock stays clean base steel
    for it in eng.merchant_blacksmith_stock("Weapons"):
        assert not it.has_affixes

    rng = DiceRoller(seed=123)
    affixed_seen = 0
    for _ in range(200):
        drops = roll_loot_drops(data, p, rng, loot_dc=10, level_bonus=2)
        for d in drops:
            if d.item_type == "Weapons" and d.has_affixes:
                affixed_seen += 1
    assert affixed_seen >= 5


def test_3d_hero_hides_shield_on_2h_weapon_and_renders_war_mauls() -> None:
    """3D hero sprites render War-Mauls cleanly and hide off-hand shield whenever a 2H weapon is equipped."""
    app = SauengardApp()
    app._consume_result(app.engine.new_game("Aldric"))
    app._consume_result(app.engine.dismiss_cutscene())
    p = app.engine.player
    assert p is not None
    p.armor = Item.from_catalog(app.data, "HalfPlate")
    p.shield = Item.from_catalog(app.data, "KiteShield")

    assets = AssetManager(app.data)

    # Comparing 2H IronWarMaul WITH KiteShield vs WITH NoShield must produce identical pixels (shield hidden!)
    p.wielded_weapon = Item.from_catalog(app.data, "IronWarMaul")
    spr_with_shd = assets.get_player_sprite(p, size=96, direction="se")
    p.shield = Item.from_catalog(app.data, "NoShield")
    spr_no_shd = assets.get_player_sprite(p, size=96, direction="se")
    assert pygame.image.tobytes(spr_with_shd, "RGBA") == pygame.image.tobytes(spr_no_shd, "RGBA")

    # Whereas 1H Morningstar WITH KiteShield differs visibly from NoShield (shield shown!)
    p.wielded_weapon = Item.from_catalog(app.data, "Morningstar")
    p.shield = Item.from_catalog(app.data, "KiteShield")
    m_with_shd = assets.get_player_sprite(p, size=96, direction="se")
    p.shield = Item.from_catalog(app.data, "NoShield")
    m_no_shd = assets.get_player_sprite(p, size=96, direction="se")
    assert pygame.image.tobytes(m_with_shd, "RGBA") != pygame.image.tobytes(m_no_shd, "RGBA")

    # ObsidianMaul renders cleanly for both Warrior and Valkyrie
    for build in ("warrior", "valkyrie"):
        p.appearance["build"] = build
        p.wielded_weapon = Item.from_catalog(app.data, "ObsidianMaul")
        s = assets.get_player_sprite(p, size=96, direction="se")
        assert s.get_width() > 0 and s.get_height() > 0


def test_venom_and_wyrd_tap_suffixes_proc_without_dice_roller_crash() -> None:
    """'of Venom' and 'of Wyrd-Tap' weapon hit affixes must use DiceRoller.chance() and proc cleanly in combat."""
    from sauengard.core.combat import _apply_weapon_hit_affixes, spawn_monster_for_encounter

    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=17))
    eng.new_game("AffixTester", world_seed=17, skip_intro=True)
    p = eng.player
    assert p is not None
    p.quantum_units = 0
    p.maximum_quantum_units = 10

    # 1. 'of Venom' vs living (non-undead) monster must proc extra venom damage cleanly
    venom_wpn = Item.from_catalog(data, "BroadSword")
    apply_weapon_affixes(data, p, venom_wpn, DiceRoller(seed=1), forced_suffix="venom")
    orc = spawn_monster_for_encounter(data, p, "regular", DiceRoller(seed=2), monster_id="OrcWarrior")
    venom_procced = False
    for s in range(1, 50):
        extra, evs = _apply_weapon_hit_affixes(p, orc, venom_wpn, DiceRoller(seed=s), is_crit=False, base_dmg=8)
        if extra > 0:
            venom_procced = True
            assert any("venom" in getattr(e, "text", "").lower() for e in evs)
            break
    assert venom_procced, "'of Venom' suffix failed to proc across 50 seeds"

    # 2. 'of Wyrd-Tap' on crit/kill must restore +1 Quantum Unit cleanly
    tap_wpn = Item.from_catalog(data, "BroadSword")
    apply_weapon_affixes(data, p, tap_wpn, DiceRoller(seed=3), forced_suffix="wyrd_tap")
    tap_procced = False
    for s in range(1, 50):
        p.quantum_units = 0
        _, evs = _apply_weapon_hit_affixes(p, orc, tap_wpn, DiceRoller(seed=s), is_crit=True, base_dmg=orc.hit_points + 5)
        if p.quantum_units > 0:
            tap_procced = True
            assert any("wyrd-tap" in getattr(e, "text", "").lower() for e in evs)
            break
    assert tap_procced, "'of Wyrd-Tap' suffix failed to proc across 50 seeds"


def test_1h_bridge_weapons_parity_icons_and_shield_visibility() -> None:
    """The 4 new 1H bridge weapons exist in shop/loot, have painted icons, stay 1H (1x2), and keep shields visible."""
    from sauengard.gfx.paperdoll import _is_two_handed_weapon_id

    data = load_game_data()
    expected = {
        "LongSword": ("slashing", 5),
        "ElvishLongSword": ("slashing", 10),
        "BeardedWarAxe": ("cleaving", 5),
        "ElvishBattleAxe": ("cleaving", 11),
    }
    for wid, (dmg_type, min_lv) in expected.items():
        assert wid in data.items
        assert wid in data.items_data["blacksmith_stock"]["Weapons"]
        assert wid in data.items_data["loot_categories"]["Weapons"]
        assert (ROOT / "assets" / "items" / f"{wid}.png").is_file(), f"Missing icon for {wid}"
        it = Item.from_catalog(data, wid)
        assert it.two_handed is False
        assert it.weapon_damage_type == dmg_type
        assert it.minimum_level == min_lv
        assert item_grid_size(it) == (1, 2)
        assert _is_two_handed_weapon_id(wid) is False

    # 2H counterparts remain strictly higher damage than their 1H bridge peers
    assert Item.from_catalog(data, "GreatSword").damage_bonus > Item.from_catalog(data, "LongSword").damage_bonus
    assert Item.from_catalog(data, "ElvishGreatSword").damage_bonus > Item.from_catalog(data, "ElvishLongSword").damage_bonus
    assert Item.from_catalog(data, "GreatAxe").damage_bonus > Item.from_catalog(data, "BeardedWarAxe").damage_bonus
    assert Item.from_catalog(data, "ElvishGreatAxe").damage_bonus > Item.from_catalog(data, "ElvishBattleAxe").damage_bonus


def test_monotonic_xp_and_midgame_gold_curves() -> None:
    """MonLv 6-25 monster XP has no Act II cliff and MonLv 6-16 average monster gold rises cleanly without dips."""
    data = load_game_data()
    by_lv: dict[int, list[dict]] = {}
    for m in data.monsters_data["monsters"].values():
        by_lv.setdefault(int(m["level"]), []).append(m)

    # XP average rises monotonically across MonLv 5 -> 25 (no 82% drop entering Act II)
    prev_xp = 0.0
    for lv in range(5, 26):
        avg_xp = sum(int(m["experience_award"]) for m in by_lv[lv]) / len(by_lv[lv])
        if lv == 21:
            # MonLv 21 regular monsters must be at least 14,000 XP (well above MonLv 19's ~12.6k!)
            assert avg_xp >= 14000.0, f"Act II MonLv 21 XP cliff regressed: {avg_xp}"
        elif lv != 21:
            assert avg_xp >= prev_xp * 0.98, f"MonLv {lv} avg XP dipped below MonLv {lv-1}: {avg_xp} < {prev_xp}"
        prev_xp = avg_xp

    # Mid-game MonLv 6-16 average monster gold stays >= 15 GP and rises smoothly toward MonLv 17
    prev_gold = 0.0
    for lv in range(6, 17):
        g_vals = [sum(m["gold"]["randint"]) / 2.0 for m in by_lv[lv]]
        avg_g = sum(g_vals) / len(g_vals)
        assert avg_g >= 15.0, f"MonLv {lv} average monster gold dipped too low: {avg_g}"
        assert avg_g >= prev_gold * 0.98, f"MonLv {lv} avg gold dipped below MonLv {lv-1}: {avg_g} < {prev_gold}"
        prev_gold = avg_g


