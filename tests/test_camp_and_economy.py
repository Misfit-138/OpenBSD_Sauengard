"""End-to-end tests for Dungeon Camp, Town-Only Permanent Saving + One-Shot Suspend, and Three-Pillar Economy Balance."""

from __future__ import annotations

from pathlib import Path
import pygame

from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.inventory import camp_kit_count, item_grid_size
from sauengard.core.models import Item
from sauengard.core.save_load import is_suspend_path, list_saves, save_path_for, suspend_path_for


def test_town_only_permanent_save_and_one_shot_suspend(tmp_path: Path) -> None:
    """Permanent saves require Fieldenberg; dungeon Suspend creates a one-shot snapshot that deletes on load."""
    engine = GameEngine(save_dir=tmp_path)
    engine.new_game("Aldric", skip_intro=True)
    assert engine.player is not None
    p = engine.player

    # 1. Permanent save works cleanly in Fieldenberg Town
    assert p.in_town is True
    engine.save_current_game()
    perm_path = save_path_for("Aldric", save_dir=tmp_path)
    assert perm_path.is_file()

    # 2. Enter dungeon: permanent save is refused (does not overwrite town save!)
    p.in_town = False
    p.dungeon_level = 4
    p.gold = 999
    engine._load_current_floor()
    engine.mode = GameMode.EXPLORING
    res_block = engine.save_current_game()
    assert any("Fieldenberg" in getattr(ev, "text", "") for ev in res_block.events)
    # Permanent save on disk must still reflect the town state (in_town=True, original gold)
    saved_entries = list_saves(save_dir=tmp_path)
    assert len(saved_entries) == 1
    assert saved_entries[0]["in_town"] is True
    assert saved_entries[0]["suspended"] is False

    # 3. Suspend in dungeon writes a single-use .suspend.json and merges cleanly in list_saves (no duplicate row)
    engine.suspend_current_game()
    susp_path = suspend_path_for("Aldric", save_dir=tmp_path)
    assert susp_path.is_file()
    entries = list_saves(save_dir=tmp_path)
    assert len(entries) == 1, "Suspend should overlay the hero's entry rather than duplicating it"
    assert entries[0]["suspended"] is True
    assert entries[0]["dungeon_level"] == 4
    assert is_suspend_path(Path(str(entries[0]["path"])))

    # 4. Loading the suspend file restores Depth 4 & 999 GP and IMMEDIATELY deletes the suspend file!
    engine2 = GameEngine(save_dir=tmp_path)
    res_load = engine2.load_saved_game(susp_path)
    assert engine2.player is not None
    assert engine2.player.in_town is False
    assert engine2.player.dungeon_level == 4
    assert engine2.player.gold == 999
    assert not susp_path.exists(), "One-shot suspend file must be deleted upon load to prevent save-scumming!"
    assert any("consumed" in getattr(ev, "text", "").lower() for ev in res_load.events)

    # 5. Next list_saves falls back cleanly to the permanent Fieldenberg save!
    after_entries = list_saves(save_dir=tmp_path)
    assert len(after_entries) == 1
    assert after_entries[0]["suspended"] is False
    assert after_entries[0]["in_town"] is True


def test_camp_kit_economy_reprieve_pricing_and_small_batch_restock() -> None:
    """Verify starting 2x1 CampKit, 165 GP Wyrd Reprieve, and realistic small-batch merchant stock + restock."""
    engine = GameEngine()
    engine.new_game("Aldric", skip_intro=True)
    assert engine.player is not None
    p = engine.player

    # Every new hero starts with 1 CampKit (2x1 footprint) in their Diablo pack
    assert camp_kit_count(p) == 1
    kit_item = Item.from_catalog(engine.data, "CampKit")
    assert item_grid_size(kit_item) == (2, 1)
    assert kit_item.buy_price == 45

    # Scroll of Wyrd Reprieve is re-priced to 165 GP so it's a precious lifeline, not a cheap taxi
    reprieve = Item.from_catalog(engine.data, "TownPortalImplements")
    assert reprieve.buy_price == 165
    assert 0 < reprieve.sell_price < reprieve.buy_price

    # Jahns stocks only 2 Scrolls of Wyrd Reprieve per cycle (3rd attempt cleanly blocked!)
    p.gold = 5000
    assert engine.merchant_stock_left("jahns:town_portals") == 2
    ok1, _, _ = engine.merchant_buy_consumable("town_portals", merchant="jahns")
    ok2, _, _ = engine.merchant_buy_consumable("town_portals", merchant="jahns")
    ok3, msg3, _ = engine.merchant_buy_consumable("town_portals", merchant="jahns")
    assert ok1 is True and ok2 is True and ok3 is False
    assert "sold" in msg3.lower() or "batch" in msg3.lower()

    # Fieldenberg shares 3 Camp Kits per cycle across Oswin & Tavern
    assert engine.merchant_stock_left("fieldenberg:camp_kits") == 3
    for _ in range(3):
        ok, _, _ = engine.merchant_buy_camp_kit(merchant="oswin")
        assert ok is True
    assert camp_kit_count(p) == 4
    ok_over, _, _ = engine.merchant_buy_camp_kit(merchant="tavern")
    assert ok_over is False

    # At full HP & QU, clicking Rent a Room triggers Jenna's confirmation warning (0 GP spent until confirmed!)
    p.hit_points = p.maximum_hit_points
    p.quantum_units = p.maximum_quantum_units
    p.gold = 186
    engine.open_tavern()
    assert engine.current_prompt is not None and engine.current_prompt.kind == "tavern"
    room_opt = engine.current_prompt.options[0]
    assert room_opt.key == "r" and room_opt.enabled is True
    assert "dawn" in room_opt.detail.lower()
    cost = engine._tavern_room_cost(p)
    engine.respond("r")
    assert engine.current_prompt is not None and engine.current_prompt.kind == "tavern_room_confirm"
    assert p.gold == 186  # Not charged yet!

    # Declining saves coin and returns cleanly to Jenna's Tavern Menu
    engine.respond("n")
    assert engine.current_prompt is not None and engine.current_prompt.kind == "tavern"
    assert p.gold == 186

    # Confirming spends coin, sleeps until Dawn, and restocks village shelves
    engine.respond("r")
    assert engine.current_prompt is not None and engine.current_prompt.kind == "tavern_room_confirm"
    engine.respond("y")
    assert p.gold == 186 - cost
    assert p.time_of_day_label() == "Dawn"
    assert engine.merchant_stock_left("jahns:town_portals") == 2
    assert engine.merchant_stock_left("fieldenberg:camp_kits") == 3
    engine.respond("e")


def test_two_watch_osr_camp_recovery_smoke_and_ambush_teeth() -> None:
    """Verify Camp preconditions, Watch I (4h/50%) -> Watch II (8h/100%), companion watch perks, and ambush -2 AC."""
    engine = GameEngine()
    engine.new_game("Aldric", skip_intro=True)
    assert engine.player is not None
    p = engine.player

    # Cannot camp in Fieldenberg Town
    can_t, _ = engine.can_camp_here()
    assert can_t is False

    # Move into Dungeon Depth 5
    p.in_town = False
    p.dungeon_level = 5
    engine._load_current_floor()
    engine.mode = GameMode.EXPLORING

    # Cannot camp while Poisoned or Necrotic
    p.poisoned = True
    can_p, msg_p = engine.can_camp_here()
    assert can_p is False and "venom" in msg_p.lower()
    p.poisoned = False

    # Recruit Si'Kira, Magnus & VozzBozz to test watch modifiers
    p.sikira_ally = True
    p.magnus_ally = True
    p.vozzbozz_ally = True
    p.maximum_hit_points = 60
    p.hit_points = 10
    p.maximum_quantum_units = 6
    p.quantum_units = 0
    p.allies["magnus"].hit_points = 5

    solo_a = engine.assess_camp_site("solo", watch_num=1)
    sik_a = engine.assess_camp_site("sikira", watch_num=1)
    mag_a = engine.assess_camp_site("magnus", watch_num=1)
    voz_a = engine.assess_camp_site("vozzbozz", watch_num=1)
    assert 15 <= sik_a["ambush_pct"] <= solo_a["ambush_pct"]
    assert mag_a["blocks_surprise_ac"] is True
    assert solo_a["blocks_surprise_ac"] is False
    assert voz_a["bonus_qu"] == 1

    # Full safe 2-watch rest (4h + 4h = 8h on 1 Camp Kit): +50% on Watch I, 100% on Watch II!
    start_min = p.world_minutes
    start_kits = camp_kit_count(p)
    engine.open_camp_prompt(watch_keeper="vozzbozz")
    assert engine.current_prompt is not None and engine.current_prompt.kind == "camp_diorama"

    orig_randint = engine.rng.randint
    engine.rng.randint = lambda a, b: 99  # Safe roll!
    try:
        engine.respond("rest1")
        assert camp_kit_count(p) == start_kits - 1
        assert p.world_minutes == start_min + 240.0
        assert p.hit_points == 40  # 10 + 50% of 60 = 40
        assert p.quantum_units == 4  # 0 + 50% of 6 (=3) + 1 VozzBozz ward = 4
        assert engine.current_prompt is not None and engine.current_prompt.context["phase"] == "watch1_safe"

        # Watch II uses the SAME Camp Kit, adds +4h more, and restores to 100% HP/QU & Companions!
        engine.respond("rest2")
        assert camp_kit_count(p) == start_kits - 1
        assert p.world_minutes == start_min + 480.0
        assert p.hit_points == 60
        assert p.quantum_units == 6
        assert p.allies["magnus"].hit_points == p.allies["magnus"].maximum_hit_points
        assert engine.current_prompt is not None and engine.current_prompt.context["phase"] == "watch2_safe"
        engine.respond("break_camp")
        assert engine.mode == GameMode.EXPLORING
    finally:
        engine.rng.randint = orig_randint

    # Second camp on the SAME floor adds +15% woodsmoke escalation!
    p.pack_grid.add_auto(Item.from_catalog(engine.data, "CampKit"))
    second_fire = engine.assess_camp_site("solo", watch_num=1)
    assert second_fire["smoke_mod"] == 15

    # Ambush during Solo watch -> Caught Unawares (-2 AC for Round 1) & guaranteed Monster Initiative!
    base_ac = p.armor_class
    p.hit_points = 30
    engine.open_camp_prompt(watch_keeper="solo")
    engine.rng.randint = lambda a, b: 1  # Guaranteed ambush!
    try:
        engine.respond("rest1")
        assert engine.current_prompt is not None and engine.current_prompt.context["phase"] == "ambush"
        engine.respond("engage_ambush")
        assert engine.mode == GameMode.PROMPT or engine.mode == GameMode.COMBAT
        assert engine.active_monster is not None
        assert p.caught_unawares_turns == 1
        assert p.armor_class == base_ac - 2, "Solo camp ambush must impose -2 AC Caught Unawares on Round 1!"
        # Continuing past the crimson ambush strike prompt resolves the monster's opening blow and clears -2 AC!
        engine.respond("enter")
        assert p.caught_unawares_turns == 0
        assert p.armor_class == base_ac
    finally:
        engine.rng.randint = orig_randint

    # Ambush with Magnus on watch -> blocks the -2 AC Caught Unawares penalty!
    engine.active_monster = None
    engine.current_prompt = None
    engine.mode = GameMode.EXPLORING
    p.hit_points = p.maximum_hit_points
    p.pack_grid.add_auto(Item.from_catalog(engine.data, "CampKit"))
    engine.open_camp_prompt(watch_keeper="magnus")
    engine.rng.randint = lambda a, b: 1
    try:
        engine.respond("rest1")
        engine.respond("engage_ambush")
        assert p.caught_unawares_turns == 0, "Magnus on watch must negate the Round-1 -2 AC surprise penalty!"
        assert p.armor_class == base_ac
    finally:
        engine.rng.randint = orig_randint


def test_camp_diorama_headless_render_solo_and_fellowship() -> None:
    """Headless render verification for the large live Campfire Diorama across Solo, Fellowship, and Ambush."""
    from sauengard.gfx.assets import AssetManager
    from sauengard.gfx.modals import ModalRenderer
    from sauengard.gfx.ui_theme import FontSet

    pygame.init()
    try:
        pygame.display.set_mode((1280, 760))
        engine = GameEngine()
        engine.new_game("Isolde", appearance={"portrait": "valkyrie_raven", "build": "valkyrie"}, skip_intro=True)
        p = engine.player
        assert p is not None
        p.in_town = False
        p.dungeon_level = 6
        p.sikira_ally = True
        p.magnus_ally = True
        p.torbron_ally = True
        p.vozzbozz_ally = True
        engine._load_current_floor()
        engine.mode = GameMode.EXPLORING

        modals = ModalRenderer(FontSet(), AssetManager(engine.data))
        vp = pygame.Rect(0, 0, 940, 700)
        surf = pygame.Surface(vp.size)

        # Verify all 5 biome-matched camp backdrops resolve cleanly across depths
        expected_biomes = [
            (1, "camp_telengard_l1"),
            (3, "camp_catacombs"),
            (8, "camp_dwarf_tunnels"),
            (12, "camp_deep_realms"),
            (18, "camp_granite_obsidian"),
        ]
        for depth, expected_bg in expected_biomes:
            p.dungeon_level = depth
            engine._load_current_floor()
            a = engine.assess_camp_site("solo", watch_num=1)
            assert a["backdrop_key"] == expected_bg
            assert a["watch_name"] == "Unwatched (Solo)"
            bg_surf = modals.assets.get_scene_backdrop(expected_bg, 640, 360, biome_tint=a["biome_tint"])
            assert bg_surf is not None and bg_surf.get_size() == (640, 360)

        # Verify bespoke seated hero (all 6 armor tiers x male/female) and all 4 seated companion sprites load
        for aid in ("torbron", "magnus", "sikira", "vozzbozz"):
            assert modals.assets.get_camp_seated_ally(aid, size=128) is not None
        for arm_id in ("PaddedArmor", "LeatherArmor", "StuddedLeatherArmor", "ScaleMail", "HalfPlate", "FullPlate"):
            p.armor = Item.from_catalog(engine.data, arm_id)
            p.appearance["build"] = "valkyrie"
            assert modals.assets.get_camp_seated_hero(p, size=128) is not None
            p.appearance["build"] = "warrior"
            assert modals.assets.get_camp_seated_hero(p, size=128) is not None
        p.appearance["build"] = "valkyrie"

        p.dungeon_level = 8
        engine._load_current_floor()
        engine.open_camp_prompt(watch_keeper="sikira")
        assert engine.current_prompt is not None
        modals.draw_prompt(surf, vp, engine.current_prompt, (0, 0), player=p)
        btn_ids = {b.action_id for b in modals.buttons}
        assert "prompt:rest1" in btn_ids
        assert "prompt:watch:sikira" in btn_ids
        assert "prompt:watch:magnus" in btn_ids
        assert "prompt:watch:solo" in btn_ids

        # Verify Monster Portrait Vignettes render cleanly on Robbery, Friendly, Encounter Intro & Combat HUD!
        from sauengard.core.combat import spawn_monster_for_encounter
        from sauengard.core.events import LogEvent

        mon = spawn_monster_for_encounter(engine.data, p, "regular", engine.rng, monster_id="Goblin")
        engine.active_monster = mon
        engine._present_theft_sequence(
            mon,
            "A Goblin lunges!",
            LogEvent("A Goblin lunges at your pouch!", "warning"),
            [LogEvent("The Goblin steals 10 GP!", "warning")],
        )
        assert engine.current_prompt is not None
        assert engine.current_prompt.context.get("monster_sprite_id") == "Goblin"
        modals.draw_prompt(surf, vp, engine.current_prompt, (0, 0), player=p)
        # Advance to Beat 2 (theft_vanished) -> still carries monster_sprite_id!
        engine.respond("enter")
        assert engine.current_prompt is not None
        assert engine.current_prompt.context.get("monster_sprite_id") == "Goblin"
        modals.draw_prompt(surf, vp, engine.current_prompt, (0, 0), player=p)
    finally:
        pygame.quit()
