"""Tests for request #55: Stairway Guardian drama, rarer rings, clear potion HUD badges,
paced Boss/Paralysis/Mortal-Blow combat beats, Death Save sad_cello music, no 'equip choice next',
and the redesigned muted flowing two-layer Elven Cloak.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
from PIL import Image

from sauengard.core.combat import roll_loot_drops
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import AudioEvent, CombatFxEvent, GameMode, LogEvent
from sauengard.core.models import Item, PlayerState
from sauengard.gfx.paperdoll import render_player_paperdoll


def test_ring_drops_are_rarer_than_uniform_category_share() -> None:
    data = load_game_data()
    assert 0.15 <= float(data.rules["loot"]["ring_keep_chance"]) <= 0.50
    assert 0.03 <= float(data.rules["loot"]["regen_ring_keep_chance"]) <= 0.15
    assert int(data.items["RingOfRegeneration"]["minimum_level"]) >= 3

    p = PlayerState.create_new(
        data,
        "Tester",
        {"strength": 12, "dexterity": 12, "constitution": 12, "intelligence": 12, "wisdom": 12, "charisma": 12},
        world_seed=1,
    )
    # Level 1 regular loot cannot drop a Ring of Regeneration (requires Lv 3 or Quantum Chest level bonus)
    p.level = 1
    rng_l1 = DiceRoller(seed=9000)
    for _ in range(500):
        for it in roll_loot_drops(data, p, rng_l1, loot_dc=10):
            assert it.item_type != "Rings of Regeneration"

    p.level = 10
    rng = DiceRoller(seed=9001)

    total = 0
    regen_rings = 0
    prot_rings = 0
    for _ in range(2500):
        drops = roll_loot_drops(data, p, rng, loot_dc=10)
        for it in drops:
            total += 1
            if it.item_type == "Rings of Regeneration":
                regen_rings += 1
            elif it.item_type == "Rings of Protection":
                prot_rings += 1

    assert total > 1000
    ring_rate = (regen_rings + prot_rings) / total
    regen_rate = regen_rings / total
    prot_rate = prot_rings / total
    assert 0.02 < ring_rate < 0.08, f"Unexpected combined ring drop rate: {ring_rate:.3f}"
    assert 0.002 <= regen_rate < 0.018, f"Expected rare Ring of Regeneration (<1.8%), got {regen_rate:.3f} ({regen_rings}/{total})"
    assert regen_rate < prot_rate, f"Expected Ring of Regeneration ({regen_rate:.3f}) rarer than Ring of Protection ({prot_rate:.3f})"


def test_buff_duration_clamps_and_no_equip_choice_next_text() -> None:
    data = load_game_data()
    low_stat_player = PlayerState.create_new(
        data,
        "Feeble",
        {"strength": 8, "dexterity": 8, "constitution": 8, "intelligence": 6, "wisdom": 6, "charisma": 8},
        world_seed=2,
    )
    assert low_stat_player.max_quantum_strength_uses >= 1
    assert low_stat_player.max_protection_effect_uses >= 1

    engine = GameEngine(data=data, rng=DiceRoller(seed=7))
    engine.new_game("Looter", world_seed=7, skip_intro=True)
    items = [
        Item.from_catalog(data, "BroadSword"),
        Item.from_catalog(data, "HealingPotion"),
    ]
    logs, summaries, equip_items = engine._describe_found_items(items)
    assert len(equip_items) == 1 and equip_items[0].id == "BroadSword"
    assert all("equip choice next" not in s.lower() for s in summaries)
    assert all("equip choice next" not in lg.text.lower() for lg in logs)

    # _process_loot_items still separates auto spoils from equip prompts without relying on suffix text
    engine._finish(engine._process_loot_items([Item.from_catalog(data, "BattleAxe"), Item.from_catalog(data, "Antidote")], announce_auto=True))
    assert engine.current_prompt is not None and engine.current_prompt.kind == "chest_outcome"
    assert "Venom-Purge Vial" in engine.current_prompt.body
    assert "Battle Axe" not in engine.current_prompt.body
    assert "equip choice next" not in engine.current_prompt.body.lower()


def test_hud_status_badges_replace_cryptic_pstr_label() -> None:
    hud_src = Path("sauengard/gfx/hud.py").read_text(encoding="utf-8")
    assert "P-STR 1.33x" not in hud_src
    assert "STR POTION (" in hud_src
    assert "QUANTUM STR (" in hud_src
    assert "WARD +" in hud_src


def test_paced_king_paralysis_beats_and_death_save_sad_cello_music() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=42))
    engine.new_game("Aldric", world_seed=42, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None

    evs = engine._start_encounter("king")
    assert any(isinstance(e, AudioEvent) and e.channel == "music" and e.track_id == "king_boss" for e in evs)
    assert engine.current_prompt is not None and engine.current_prompt.kind == "encounter_intro"
    assert engine.current_prompt.title.startswith("THRONE MONARCH: ")
    assert engine.current_prompt.context.get("is_boss") is True

    m = engine.active_monster
    assert m is not None

    # Simulate Specter King winning initiative, hitting + Ring of Regen, then paralyzing for lethal damage
    m.paralyze_phrase = "An icy terror grips your limbs!"
    turn_events = [
        LogEvent(f"The {m.display_name} strikes you for 11 damage!", "damage"),
        CombatFxEvent("damage", "player", 11, (220, 60, 60), "-11"),
        LogEvent("Your Ring of Regeneration restores 1 HP!", "heal"),
        LogEvent("An icy terror grips your limbs!", "status"),
        AudioEvent("sfx", "status_paralyze", loop=False),
        LogEvent("YOU ARE PARALYZED!", "warning"),
        LogEvent("While paralyzed, you suffer 29 brutal damage!", "damage"),
        CombatFxEvent("crit", "player", 29, (220, 45, 75), "PARALYZED -29"),
    ]
    engine.player.hit_points = -10
    beats = engine._build_dramatic_turn_beats(
        m,
        turn_events,
        is_opening=True,
        init_log=LogEvent(f"{m.display_name} wins initiative!", "warning"),
        player_died=True,
    )
    assert len(beats) == 2

    # Beat 1: opening strike + Ring of Regen ONLY (no paralysis events leaked yet!)
    b1_evs = engine._present_combat_beats(beats, after=engine._begin_death_saves)
    assert engine.current_prompt is not None and engine.current_prompt.kind == "combat_beat"
    assert engine.current_prompt.context.get("dock") == "bottom"
    assert engine.current_prompt.context.get("danger") is False
    assert "Strikes First!" in engine.current_prompt.title
    assert not any(isinstance(e, LogEvent) and "PARALYZED" in e.text for e in b1_evs)

    # Pressing Enter advances to Beat 2: crimson PARALYZED! beat with paralysis SFX & brutal damage
    res2 = engine.respond("enter")
    assert res2.prompt is not None and res2.prompt.kind == "combat_beat"
    assert res2.prompt.title == "PARALYZED!"
    assert res2.prompt.context.get("danger") is True
    assert any(isinstance(e, AudioEvent) and e.track_id == "status_paralyze" for e in res2.events)
    assert any(isinstance(e, LogEvent) and "29 brutal damage" in e.text for e in res2.events)

    # Pressing Enter after the lethal paralysis beat transitions to Death Saves + sad_cello music!
    res3 = engine.respond("enter")
    assert res3.prompt is not None and res3.prompt.kind == "death_save"
    assert any(isinstance(e, AudioEvent) and e.channel == "music" and e.track_id == "sad_cello" for e in res3.events)

    # Force a Nat-20 Death Save revival -> restores king_boss music cleanly!
    engine.rng.d20 = lambda: 20  # type: ignore[method-assign]
    res_rev = engine.respond("r")
    assert res_rev.mode == GameMode.COMBAT
    assert engine.player.hit_points == 1
    assert any(isinstance(e, AudioEvent) and e.channel == "music" and e.track_id == "king_boss" for e in res_rev.events)


def test_muted_flowing_elven_cloak_two_layer_assets_and_rendering() -> None:
    pygame.display.init()
    root = Path(__file__).resolve().parents[1]

    for gender, build in (("male_v2", "warrior"), ("female_v2", "valkyrie")):
        back_p = root / "assets" / "sprites" / "hero" / gender / "cloak_elven_back.png"
        front_p = root / "assets" / "sprites" / "hero" / gender / "cloak_elven.png"
        assert back_p.is_file(), f"Missing back cloak layer: {back_p}"
        assert front_p.is_file(), f"Missing front cloak layer: {front_p}"

        # Verify muted grimdark shadow-moss tones (no neon/bright Robin Hood green!)
        im_back = Image.open(back_p).convert("RGBA")
        px = im_back.load()
        opaque = [
            px[x, y][:3]
            for y in range(im_back.height)
            for x in range(im_back.width)
            if px[x, y][3] > 180
        ]
        assert len(opaque) > 2000, "Back cloak should be full-length and substantial"
        avg_r = sum(c[0] for c in opaque) / len(opaque)
        avg_g = sum(c[1] for c in opaque) / len(opaque)
        avg_b = sum(c[2] for c in opaque) / len(opaque)
        assert avg_g < 75, f"Elven cloak green channel too bright ({avg_g:.1f})"
        assert (avg_g - avg_r) < 18, f"Elven cloak too saturated/cartoonish (g-r={avg_g - avg_r:.1f})"
        assert avg_g >= avg_b, "Elven cloak should keep a subtle shadow-moss hue"

        # Verify render_player_paperdoll visibly composites the flowing back cloak (front chest flaps disabled cleanly)
        s_plain = render_player_paperdoll({"build": build}, cloak_id="CanvasCloak", size=96, root=root)
        s_elven = render_player_paperdoll({"build": build}, cloak_id="ElvenCloak", size=96, root=root)
        diff_px = sum(
            1
            for y in range(96)
            for x in range(96)
            if s_plain.get_at((x, y)) != s_elven.get_at((x, y))
        )
        assert diff_px > 550, f"Elven Cloak should visibly drape behind {gender} in SE view (diff={diff_px}px)"
        s_plain_n = render_player_paperdoll({"build": build}, cloak_id="CanvasCloak", size=96, direction="n", root=root)
        s_elven_n = render_player_paperdoll({"build": build}, cloak_id="ElvenCloak", size=96, direction="n", root=root)
        diff_px_n = sum(
            1
            for y in range(96)
            for x in range(96)
            if s_plain_n.get_at((x, y)) != s_elven_n.get_at((x, y))
        )
        assert diff_px_n > 1200, f"Elven Cloak should fully drape {gender} back in N view (diff={diff_px_n}px)"


def test_diablo1_economy_pricing_gating_and_equipment_drop_rate() -> None:
    data = load_game_data()
    items = data.items
    loot = data.rules["loot"]

    # 1. Early-game progression is cleanly staggered so Broad Sword + Buckler + Studded Leather cannot trivialize Lv 1-2
    assert int(items["LeatherArmor"]["minimum_level"]) == 1
    assert int(items["Buckler"]["minimum_level"]) >= 2
    assert int(items["BroadSword"]["minimum_level"]) >= 2
    assert int(items["StuddedLeatherArmor"]["minimum_level"]) >= 3
    assert int(items["ElvenBoots"]["minimum_level"]) >= 3
    assert int(items["BroadSword"]["damage_bonus"]) == 1
    assert int(items["BroadSword"]["to_hit_bonus"]) == 1

    # 2. Monotonic, sensible Blacksmith pricing (and every shop item buys higher than it sells)
    assert int(items["BroadSword"]["buy_price"]) > int(items["HealingPotion"]["buy_price"]) * 3
    assert int(items["Buckler"]["buy_price"]) > int(items["LeatherArmor"]["buy_price"])
    assert int(items["StuddedLeatherArmor"]["buy_price"]) > int(items["LeatherArmor"]["buy_price"]) * 2
    assert (
        int(items["PaddedArmor"]["buy_price"])
        < int(items["LeatherArmor"]["buy_price"])
        < int(items["StuddedLeatherArmor"]["buy_price"])
        < int(items["ScaleMail"]["buy_price"])
        < int(items["HalfPlate"]["buy_price"])
        < int(items["FullPlate"]["buy_price"])
    )
    assert (
        int(items["ShortSword"]["buy_price"])
        < int(items["BroadSword"]["buy_price"])
        < int(items["GreatSword"]["buy_price"])
        < int(items["ElvishGreatSword"]["buy_price"])
        < int(items["QuantumSword"]["buy_price"])
    )
    for cat_ids in data.items_data["blacksmith_stock"].values():
        for iid in cat_ids:
            it = items[iid]
            assert 0 < int(it["sell_price"]) < int(it["buy_price"]), f"Bad buy/sell ratio on {iid}"

    # 3. Equipment drop throttling keeps gear earned while belt consumables keep flowing
    assert 0.45 <= float(loot["equipment_keep_chance"]) <= 0.75
    assert int(loot["tiered_gear"]["tier1_min_depth"]) >= 3

    p = PlayerState.create_new(
        data,
        "BalancedHero",
        {"strength": 15, "dexterity": 14, "constitution": 13, "intelligence": 10, "wisdom": 12, "charisma": 9},
        world_seed=11,
    )
    p.level = 10
    p.dungeon_level = 10
    rng = DiceRoller(seed=4242)
    equip_types = {"Weapons", "Armor", "Shields", "Boots", "Cloaks"}
    equip_cnt = 0
    total_cnt = 0
    for _ in range(1500):
        for it in roll_loot_drops(data, p, rng, loot_dc=int(loot["regular_loot_dc"])):
            total_cnt += 1
            if it.item_type in equip_types:
                equip_cnt += 1
    assert total_cnt > 500
    equip_share = equip_cnt / total_cnt
    assert 0.18 <= equip_share <= 0.35, f"Expected moderated equipment share (~25%), got {equip_share:.3f}"

