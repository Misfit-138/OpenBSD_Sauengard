"""Tests for hold-to-move (keyboard + controller/Steam Deck), misty shadow Chronicle sightings,
and duplicate equipment stowing/selling/roundtrip.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from sauengard.core.combat import apply_found_item_auto, equip_found_item
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode, LogEvent
from sauengard.core.models import Item
from sauengard.gfx.app import SauengardApp


def test_duplicate_equipment_stowed_stacked_sold_and_saved(tmp_path: Path) -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=17), save_dir=tmp_path)
    engine.new_game("Tarn", world_seed=17, skip_intro=True)
    assert engine.player is not None
    p = engine.player

    # 1. Find and equip first Buckler
    b1 = Item.from_catalog(data, "Buckler")
    needs_prompt, _ = apply_found_item_auto(p, b1)
    assert needs_prompt is True
    equip_found_item(p, b1, accept=True)
    assert p.shield.name == "Buckler"
    assert len(p.pack["Shields"]) == 0

    # 2. Find a 2nd and 3rd Buckler -> MUST be stowed in pack, never discarded!
    for _ in range(2):
        b_dup = Item.from_catalog(data, "Buckler")
        needs_prompt, logs = apply_found_item_auto(p, b_dup)
        assert needs_prompt is False
        assert any("stowed in your pack" in lg.text.lower() for lg in logs)
    assert len(p.pack["Shields"]) == 2

    # 3. Equip a Kite Shield -> equipped Buckler is ALSO stowed alongside the 2 duplicates (total 3!)
    kite = Item.from_catalog(data, "KiteShield")
    equip_found_item(p, kite, accept=True)
    assert p.shield.name == "Kite Shield"
    assert len(p.pack["Shields"]) == 3

    # 4. Save & reload JSON preserves all 3 duplicate Bucklers!
    engine.save_current_game()
    save_path = tmp_path / "Tarn.json"
    engine2 = GameEngine(data=data, rng=DiceRoller(seed=17), save_dir=tmp_path)
    engine2.load_saved_game(save_path)
    assert engine2.player is not None
    assert len(engine2.player.pack["Shields"]) == 3

    # 5. Blacksmith Sell stacks them cleanly as ×3, pops 1 per sale, and Liquidate sells the rest!
    engine2.open_blacksmith()
    engine2.respond("sell")
    assert engine2.current_prompt is not None and engine2.current_prompt.kind == "blacksmith_sell"
    assert any("×3" in opt.label for opt in engine2.current_prompt.options)

    gold_before = engine2.player.gold
    sell_val = b1.sell_price
    engine2.respond("sell:0")
    assert len(engine2.player.pack["Shields"]) == 2
    assert engine2.player.gold == gold_before + sell_val
    assert engine2.current_prompt is not None and any("×2" in opt.label for opt in engine2.current_prompt.options)

    # Back to Forge -> Liquidate sells the remaining 2 copies for 2 * sell_val
    engine2.respond("back")
    engine2.respond("liquidate")
    assert len(engine2.player.pack["Shields"]) == 0
    assert engine2.player.gold == gold_before + (3 * sell_val)


def test_misty_shadow_chronicle_sighting_direction_and_no_spam() -> None:
    data = load_game_data()
    templates = data.lore_data.get("misty_shadow_sightings", [])
    assert len(templates) >= 5
    assert all("{direction}" in t for t in templates)

    # Verify compass helper
    assert GameEngine._compass_direction(0, -4) == "north"
    assert GameEngine._compass_direction(0, 4) == "south"
    assert GameEngine._compass_direction(4, 0) == "east"
    assert GameEngine._compass_direction(-4, 0) == "west"
    assert GameEngine._compass_direction(3, -3) == "northeast"
    assert GameEngine._compass_direction(-3, 3) == "southwest"
    # True 16-point compass intercardinals prevent long-distance clues from drifting 15+ tiles off-axis
    assert GameEngine._compass_direction(-16, 34) == "south-southwest"
    assert GameEngine._compass_direction(16, 34) == "south-southeast"
    assert GameEngine._compass_direction(34, 16) == "east-southeast"
    assert GameEngine._compass_direction(34, -16) == "east-northeast"
    assert GameEngine._compass_direction(16, -34) == "north-northeast"
    assert GameEngine._compass_direction(-16, -34) == "north-northwest"
    assert GameEngine._compass_direction(-34, -16) == "west-northwest"
    assert GameEngine._compass_direction(-34, 16) == "west-southwest"

    engine = GameEngine(data=data, rng=DiceRoller(seed=55))
    engine.new_game("Seer", world_seed=55, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None and engine.floor is not None

    # Find an open horizontal or vertical corridor/room span of 4 tiles to place an unidentified shadow 3 tiles away
    floor = engine.floor
    placed = False
    for y in range(2, floor.height - 2):
        for x in range(2, floor.width - 5):
            if all(floor.is_walkable(x + dx, y) for dx in range(5)):
                # Place hero at (x, y), step east to (x+1, y), shadow at (x+4, y) (dist 3 -> dim!)
                engine.player.x, engine.player.y = x, y
                floor.guardians.clear()
                shadow_pos = (x + 4, y)
                floor.guardians[shadow_pos] = {"room_id": 999, "kind": "regular", "monster_id": "Goblin"}
                # Force perception roll to fail so it stays an ambiguous misty shadow!
                engine._perception_rolls[(floor.floor_key, shadow_pos[0], shadow_pos[1])] = False
                engine._announced_shadows.clear()
                # Prevent random wandering encounter on this single step
                engine.player.steps_since_wandering_check = 0
                res = engine.move("east")
                sighting_logs = [
                    e.text for e in res.events
                    if isinstance(e, LogEvent) and any(kw in e.text.lower() for kw in ("mist", "fog", "shadow", "gloom"))
                ]
                assert len(sighting_logs) >= 1, f"Expected misty shadow sighting in Chronicle, got: {[e.text for e in res.events if isinstance(e, LogEvent)]}"
                assert "east" in sighting_logs[0].lower(), f"Expected 'east' direction in: {sighting_logs[0]}"

                # Stepping back west while keeping the same shadow announced must NOT spam it again!
                res_again = engine.move("west")
                res_reenter = engine.move("east")
                repeat_sightings = [
                    e.text for e in res_reenter.events
                    if isinstance(e, LogEvent) and "east" in e.text.lower() and any(kw in e.text.lower() for kw in ("mist", "fog", "shadow", "gloom"))
                ]
                assert not repeat_sightings, "Same misty shadow must not spam Chronicle on every wiggle step!"
                placed = True
                break
        if placed:
            break
    assert placed, "Could not find 5-tile walkable test corridor on floor 1"


def test_hold_to_move_keyboard_wall_guard_and_gamepad_stick(tmp_path: Path) -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=88), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)

    try:
        engine.new_game("Strider", world_seed=88, skip_intro=True)
        engine.enter_dungeon()
        engine.dismiss_cutscene()
        assert engine.player is not None and engine.floor is not None
        floor = engine.floor
        floor.guardians.clear()
        floor.landmarks.clear()

        # Find a 5-tile open east corridor bounded by a wall at the end (or carve a safe open test strip)
        start_x = start_y = None
        for y in range(2, floor.height - 2):
            for x in range(2, floor.width - 6):
                if all(floor.is_walkable(x + dx, y) for dx in range(5)) and not floor.is_walkable(x + 5, y):
                    start_x, start_y = x, y
                    break
            if start_x is not None:
                break
        assert start_x is not None and start_y is not None

        engine.player.x, engine.player.y = start_x, start_y
        app.renderer.snap_to_player(engine)
        engine.player.steps_since_wandering_check = -50  # Disable wandering check during pure movement test

        # 1. Hold D key -> immediate 1st step, then pure constant-velocity glide (zero ease-out lilt!)
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d, unicode="d"))
        assert engine.player.x == start_x + 1
        # Mid-glide check: 0.10s at 3.6 tiles/sec advances visual_x by exact 0.36 tiles (linear, not exponential!)
        app.update(0.10)
        assert abs(app.renderer.visual_x - (start_x + 0.36)) < 1e-3
        assert engine.player.x == start_x + 1
        # Classic Diablo locked camera: cam_x stays locked dead-center on visual_x!
        assert abs(app.renderer.cam_x - (app.renderer.visual_x * app.renderer.ts + app.renderer.ts * 0.5)) < 1e-3

        # Next 0.10s advances visual_x by the EXACT same 0.36 tiles (constant velocity — zero lilt!)
        app.update(0.10)
        assert abs(app.renderer.visual_x - (start_x + 0.72)) < 1e-3

        # Next 0.10s crosses tile boundary cleanly with leftover carry-over -> seamlessly begins tile 2!
        app.update(0.10)
        assert engine.player.x == start_x + 2
        assert abs(app.renderer.visual_x - (start_x + 1.08)) < 1e-3

        # Continue holding until reaching wall at start_x + 4, plus extra wall ticks
        for _ in range(12):
            app.update(0.15)
        assert engine.player.x == start_x + 4
        # Wall bump must be logged AT MOST once while holding into the wall (zero Chronicle spam!)
        blocked_count = sum(1 for lg in engine.log_history if "way is blocked" in lg.text.lower())
        assert blocked_count <= 1, f"Holding into wall spammed {blocked_count} blocked messages!"

        # 2. Releasing D stops movement cleanly
        app.handle_event(pygame.event.Event(pygame.KEYUP, key=pygame.K_d))
        assert app._held_move_keys == []

        # 3. Simulated Steam Deck / gamepad left analog stick held West glides continuously too!
        class FakeGamepad:
            def get_numhats(self) -> int:
                return 1
            def get_hat(self, _i: int) -> tuple[int, int]:
                return (0, 0)
            def get_numaxes(self) -> int:
                return 2
            def get_axis(self, idx: int) -> float:
                return -0.9 if idx == 0 else 0.1  # Hard West on left stick

        app._joysticks = {0: FakeGamepad()}  # type: ignore[assignment]
        app.update(0.016)  # First frame of stick push -> starts gliding west onto start_x + 3!
        assert engine.player.x == start_x + 3
        app.update(0.30)   # Completes tile 1 & seamlessly begins tile 2 west!
        assert engine.player.x == start_x + 2
        app.update(0.30)   # Completes tile 2 & seamlessly begins tile 3 west!
        assert engine.player.x == start_x + 1
    finally:
        pygame.quit()


def test_identified_monster_sighting_and_conditional_shadow_ambush_prose() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=73))
    engine.new_game("Watcher", world_seed=73, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None and engine.floor is not None
    floor = engine.floor

    # Find a 5-tile open east corridor inside the dungeon
    found = False
    for y in range(2, floor.height - 2):
        for x in range(2, floor.width - 5):
            if all(floor.is_walkable(x + dx, y) for dx in range(5)):
                # Case A: Monster clearly identified from afar -> "To the east you see an Orc."
                engine.player.x, engine.player.y = x, y
                floor.guardians.clear()
                floor.landmarks.clear()
                gpos = (x + 4, y)
                floor.guardians[gpos] = {"room_id": 101, "kind": "regular", "monster_id": "Orc"}
                engine._perception_rolls[(floor.floor_key, gpos[0], gpos[1])] = True
                engine._announced_monsters.clear()
                engine.player.steps_since_wandering_check = -50

                res_spot = engine.move("east")
                log_texts = [e.text for e in res_spot.events if isinstance(e, LogEvent)]
                assert "To the east you see an Orc." in log_texts

                # Walk up until adjacent/directly engaging the ALREADY-SEEN Orc -> must NOT say "steps out from the shadows"!
                engine.move("east")
                engine._update_fov()
                res_engage = engine.move("east")
                # Step directly onto gpos if not already adjacent-triggered (room_id 101 may differ from corridor)
                if engine.active_monster is None:
                    res_engage = engine.move("east")
                eng_texts = [e.text for e in res_engage.events if isinstance(e, LogEvent)]
                assert any("Orc closes in to block your path" in t for t in eng_texts), f"Unexpected logs: {eng_texts}"
                assert not any("steps out from the shadows" in t for t in eng_texts)

                # Case B: Unseen/misty guardian ambush -> MUST say "steps out from the shadows"!
                engine._clear_prompt(GameMode.EXPLORING)
                engine.active_monster = None
                engine.player.x, engine.player.y = x + 2, y
                floor.guardians.clear()
                gpos2 = (x + 3, y)
                floor.guardians[gpos2] = {"room_id": 102, "kind": "regular", "monster_id": "Goblin"}
                # Mark as unseen misty shadow prior to this step
                engine._perception_rolls[(floor.floor_key, gpos2[0], gpos2[1])] = False
                res_ambush = engine.move("east")
                amb_texts = [e.text for e in res_ambush.events if isinstance(e, LogEvent)]
                assert any("steps out from the shadows" in t for t in amb_texts), f"Expected shadow ambush prose, got: {amb_texts}"
                found = True
                break
        if found:
            break
    assert found


def test_chronicle_does_not_auto_scroll_on_silent_steps(tmp_path: Path) -> None:
    from sauengard.core.events import StepResult

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=91), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)
    try:
        engine.new_game("Reader", world_seed=91, skip_intro=True)
        engine.enter_dungeon()
        engine.dismiss_cutscene()
        # Populate enough log lines so scrolling up is valid
        for i in range(30):
            engine.log_history.append(LogEvent(f"Old chronicle entry #{i}", "info"))
        app.render_frame()
        app.hud.scroll_log(5)
        saved_target = app.hud.log_target_px
        assert saved_target > 0.0

        # Consuming a silent step (zero LogEvents) must NOT yank the Chronicle back down!
        app._consume_result(StepResult(mode=GameMode.EXPLORING, events=[]))
        assert app.hud.log_target_px == saved_target

        # Consuming a step WITH a new LogEvent DOES target the bottom smoothly!
        app._consume_result(StepResult(mode=GameMode.EXPLORING, events=[LogEvent("To the north you see a Goblin.", "lore")]))
        assert app.hud.log_target_px == 0.0
    finally:
        pygame.quit()


def test_material_defense_sfx_for_player_gear_and_all_87_monsters() -> None:
    from sauengard.core.combat import pick_monster_defense_feedback, pick_player_defense_feedback
    from sauengard.core.models import MonsterInstance, PlayerState

    data = load_game_data()
    tracks = data.rules["audio_tracks"]
    rng = DiceRoller(seed=13)

    # 1. Verify all 11 new defense SFX exist and are valid OGG files
    expected_sfx = [
        "block_sword",
        "block_shield_wood",
        "block_shield_metal",
        "armor_padded",
        "armor_leather",
        "armor_metal",
        "block_scales",
        "block_stone",
        "block_chitin",
        "block_arcane",
        "block_ethereal",
    ]
    for tid in expected_sfx:
        assert tid in tracks, f"Missing audio_track: {tid}"
        p_ogg = data.root / tracks[tid]
        assert p_ogg.is_file() and p_ogg.stat().st_size > 1000, f"Invalid OGG: {p_ogg}"

    # 2. Player equipment defense SFX checks
    p = PlayerState.create_new(
        data,
        "Vanguard",
        {"strength": 14, "dexterity": 14, "constitution": 14, "intelligence": 10, "wisdom": 10, "charisma": 10},
        world_seed=5,
    )
    # No shield + Padded Armor -> sword parry on nat1/parry, padded thump on armor absorption
    assert pick_player_defense_feedback(p, "Orc", total=1, nat1=True)[0] == "block_sword"
    assert pick_player_defense_feedback(p, "Orc", total=12, absorbed=True)[0] == "armor_padded"
    # Wooden Buckler -> wooden shield block
    p.shield = Item.from_catalog(data, "Buckler")
    assert pick_player_defense_feedback(p, "Orc", total=1, nat1=True)[0] == "block_shield_wood"
    assert pick_player_defense_feedback(p, "Orc", total=p.armor_class - 1)[0] == "block_shield_wood"
    # Better Metal Shield (Kite / Quantum Tower) -> metal shield clang
    p.shield = Item.from_catalog(data, "KiteShield")
    assert pick_player_defense_feedback(p, "Orc", total=1, nat1=True)[0] == "block_shield_metal"
    assert pick_player_defense_feedback(p, "Orc", total=p.armor_class - 1)[0] == "block_shield_metal"
    # Leather Armor vs Full Plate -> leather slap vs steel plate scrape
    p.shield = Item.from_catalog(data, "NoShield")
    p.armor = Item.from_catalog(data, "StuddedLeatherArmor")
    assert pick_player_defense_feedback(p, "Orc", total=14, absorbed=True)[0] == "armor_leather"
    assert pick_player_defense_feedback(p, "Orc", total=12)[0] == "armor_leather"
    p.armor = Item.from_catalog(data, "FullPlate")
    assert pick_player_defense_feedback(p, "Orc", total=18, absorbed=True)[0] == "armor_metal"
    assert pick_player_defense_feedback(p, "Orc", total=14)[0] == "armor_metal"

    # 3. Canon monster defense SFX checks across ALL 87 monsters
    spot_checks = {
        "AdultBlackDragon": "block_scales",
        "Kobold": "block_scales",
        "Troglodyte": "block_scales",
        "Gargoyle": "block_stone",
        "Widow": "block_chitin",
        "QueenWasp": "block_chitin",
        "HobgoblinCaptain": "armor_metal",
        "DarkDwarfWarlord": "armor_metal",
        "Orc": "block_sword",
        "Skeleton": "block_sword",
        "SheStalker": "block_sword",
        "Wraith": "block_ethereal",
        "CrimsonGhost": "block_ethereal",
        "Cultist": "block_arcane",
        "WickedQueenJannbrielle": "block_arcane",
        "Ogre": "armor_leather",
        "Ghoul": "armor_leather",
    }
    for mid in data.monsters:
        m = MonsterInstance.spawn(data, mid, rng)
        sfx, msg, lbl = pick_monster_defense_feedback(m, total=11)
        assert sfx in tracks, f"Monster {mid} mapped to unregistered SFX {sfx}"
        assert msg and lbl
        if mid in spot_checks:
            assert sfx == spot_checks[mid], f"Expected {mid} -> {spot_checks[mid]}, got {sfx}"

    # 4. Guard against regression of 'in this chamber' suffix and check double-chest wording
    eng_src = Path("sauengard/core/engine.py").read_text(encoding="utf-8")
    assert "hoarding a chest in this chamber" not in eng_src
    assert "The slain guardian was hoarding a chest!" in eng_src
    assert "In the slain guardian's remains is another chest!" in eng_src


def test_symmetric_emerald_player_initiative_card() -> None:
    """Winning initiative presents a full emerald bottom-docked Continue card equal to the monster's crimson card."""
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=9))
    eng.new_game("Vanguard", world_seed=9, skip_intro=True)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    assert eng.player is not None
    eng.player.dexterity = 20  # Guarantee player wins initiative against Goblin
    eng.rng.d20 = lambda: 18  # type: ignore[method-assign]

    eng._start_encounter("regular", monster_id="Goblin")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "encounter_intro"

    # First Continue rolls initiative -> symmetric emerald player-initiative combat_beat card!
    res = eng.respond("enter")
    assert res.mode == GameMode.PROMPT
    assert res.prompt is not None and res.prompt.kind == "combat_beat"
    assert res.prompt.title == "You Seize Initiative!"
    assert res.prompt.context.get("dock") == "bottom"
    assert res.prompt.context.get("initiative") is True
    assert "seize the initiative" in res.prompt.body.lower()

    # Render through SauengardApp to verify emerald card renders cleanly without error
    app = SauengardApp(width=1280, height=760, engine=eng)
    app.splash_active = False
    app.render_frame()

    # Second Continue clears card cleanly into live COMBAT mode without spawning a duplicate ticker bar
    res2 = eng.respond("enter")
    assert res2.mode == GameMode.COMBAT
    assert res2.prompt is None
    assert eng.last_combat_summary == []


def test_iron_safe_animation_sfx_and_four_color_loot_glow() -> None:
    """Verify unified 4-color loot glow (purple > green > gold > dark), safe_open/safe_force SFX, and safe door rendering."""
    from sauengard.core.events import AudioEvent

    data = load_game_data()
    # 1. Both dedicated iron safe SFX files exist and are registered
    for key in ("safe_open", "safe_force"):
        assert key in data.rules["audio_tracks"]
        p_sfx = data.root / data.rules["audio_tracks"][key]
        assert p_sfx.is_file() and p_sfx.stat().st_size > 2048

    # 2. Unified 4-color glow priority: purple (Quantum/Wyrd/Ring) > green (+1/+2/+3) > gold > dark
    pot = Item.from_catalog(data, "HealingPotion")
    enh = Item.from_catalog(data, "BroadSword")
    enh.name = "Broad Sword +1"
    q_wpn = Item.from_catalog(data, "QuantumSword")
    ring = Item.from_catalog(data, "RingOfProtection")
    assert GameEngine._classify_loot_glow(0, []) == "dark"
    assert GameEngine._classify_loot_glow(0, [pot]) == "dark"
    assert GameEngine._classify_loot_glow(50, [pot]) == "gold"
    assert GameEngine._classify_loot_glow(50, [pot, enh]) == "green"
    assert GameEngine._classify_loot_glow(0, [enh]) == "green"
    assert GameEngine._classify_loot_glow(50, [enh, q_wpn]) == "purple"
    assert GameEngine._classify_loot_glow(0, [ring]) == "purple"

    # 3. Cracking and forcing an Iron Safe emit safe_open / safe_force and populate pending_chest_open_fx
    eng = GameEngine(data=data, rng=DiceRoller(seed=31))
    eng.new_game("Safecracker", world_seed=31, skip_intro=True)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    assert eng.player is not None and eng.floor is not None
    eng.player.intelligence = 20
    eng.player.strength = 20
    eng.floor.landmarks["iron_safe"] = (eng.player.x, eng.player.y)
    orig_d20 = eng.rng.d20

    def _force_next_d20_20() -> None:
        used = [False]

        def _one_shot() -> int:
            if not used[0]:
                used[0] = True
                return 20
            return orig_d20()

        eng.rng.d20 = _one_shot  # type: ignore[method-assign]

    _force_next_d20_20()
    eng._prompt_iron_safe("level 1 iron safe")
    res_crack = eng.respond("crack")
    crack_sfx = [e.track_id for e in res_crack.events if isinstance(e, AudioEvent) and e.channel == "sfx"]
    assert "safe_open" in crack_sfx
    assert eng.pending_chest_open_fx is not None
    assert eng.pending_chest_open_fx["kind"] == "iron_safe"
    assert eng.pending_chest_open_fx["forced"] is False
    assert eng.pending_chest_open_fx["glow_tier"] in ("dark", "gold", "green", "purple")

    # Force open branch emits safe_force & forced=True
    eng.pending_chest_open_fx = None
    _force_next_d20_20()
    eng._prompt_iron_safe("level 1 iron safe force")
    res_force = eng.respond("force")
    force_sfx = [e.track_id for e in res_force.events if isinstance(e, AudioEvent) and e.channel == "sfx"]
    assert "safe_force" in force_sfx
    assert eng.pending_chest_open_fx is not None
    assert eng.pending_chest_open_fx["kind"] == "iron_safe"
    assert eng.pending_chest_open_fx["forced"] is True

    # 4. Headless render check across all 4 glow tiers for both Iron Safe and Chest
    app = SauengardApp(width=1280, height=760, engine=eng)
    app.splash_active = False
    for kind in ("iron_safe", "chest"):
        for tier in ("dark", "gold", "green", "purple"):
            for age in (0.14, 0.50, 0.96):
                app._chest_open_fx = {
                    "kind": kind,
                    "forced": (age < 0.2 and kind == "iron_safe"),
                    "tile": (eng.player.x, eng.player.y),
                    "quantum": (tier == "purple"),
                    "floor_key": eng.floor.floor_key,
                    "has_gold": (tier != "dark"),
                    "glow_tier": tier,
                    "age": age,
                    "duration": 1.02,
                }
                app.render_frame()


def test_duplicate_loot_uses_another_wording(tmp_path: Path) -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=31), save_dir=tmp_path)
    engine.new_game("Sera", world_seed=31, skip_intro=True)
    assert engine.player is not None
    p = engine.player

    # 1. Equip first Elven Cloak -> finding a second says "Found another Elven Cloak — stowed in your pack."
    c1 = Item.from_catalog(data, "ElvenCloak")
    needs_prompt, _ = apply_found_item_auto(p, c1)
    assert needs_prompt is True
    equip_found_item(p, c1, accept=True)

    c2 = Item.from_catalog(data, "ElvenCloak")
    needs_prompt2, logs2 = apply_found_item_auto(p, c2)
    assert needs_prompt2 is False
    assert logs2[0].text == "Found another Elven Cloak — stowed in your pack."

    # 2. Boots ("a pair of") -> "Found another pair of Elven Boots — stowed in your pack."
    b1 = Item.from_catalog(data, "ElvenBoots")
    equip_found_item(p, b1, accept=True)
    b2 = Item.from_catalog(data, "ElvenBoots")
    _, logs_b = apply_found_item_auto(p, b2)
    assert logs_b[0].text == "Found another pair of Elven Boots — stowed in your pack."

    # 3. Armor ("a set of") -> "Found another set of Leather Armor — stowed in your pack."
    a1 = Item.from_catalog(data, "LeatherArmor")
    equip_found_item(p, a1, accept=True)
    a2 = Item.from_catalog(data, "LeatherArmor")
    _, logs_a = apply_found_item_auto(p, a2)
    assert logs_a[0].text == "Found another set of Leather Armor — stowed in your pack."

    # 4. Non-duplicate lower-tier item you don't own keeps normal 'a'/'an' phrasing
    p.armor = Item.from_catalog(data, "ScaleMail")
    stud = Item.from_catalog(data, "StuddedLeatherArmor")
    _, logs_stud = apply_found_item_auto(p, stud)
    assert logs_stud[0].text == "Found a set of Studded Leather Armor — stowed in your pack."
