"""Tests for handcrafted Levels 1 & 20, 20-floor procedural generator, 4-way A*, FOV, and OSR encounters."""

from __future__ import annotations

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.dungeon_gen import build_floor, compute_fov, find_path_4way, verify_connectivity
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode


def test_all_20_floors_and_pits_are_connected_and_valid() -> None:
    data = load_game_data()
    seed = 424242
    prev_w = 0
    prev_pit_w = 0

    for lvl in range(1, 21):
        floor = build_floor(data, lvl, seed, in_pit=False)
        assert "staircase" in floor.landmarks
        sx, sy = floor.landmarks["staircase"]
        assert floor.is_walkable(sx, sy), f"Level {lvl} staircase blocked"

        if lvl == 20:
            assert floor.handcrafted is True
            assert "wicked_queen" in floor.landmarks
            assert verify_connectivity(floor, floor.landmarks["staircase"], floor.landmarks["wicked_queen"])
        else:
            assert floor.handcrafted is False
            assert floor.width >= 46 and floor.height >= 46
            assert floor.width > prev_w, f"Level {lvl} ({floor.width}) must be larger than Level {lvl - 1} ({prev_w})!"
            prev_w = floor.width
            assert "exit" in floor.landmarks
            assert verify_connectivity(floor, floor.landmarks["staircase"], floor.landmarks["exit"]), (
                f"Level {lvl} staircase cannot reach exit!"
            )
            if lvl == 1:
                assert "encounter_deaf_one_1" in floor.landmarks
                assert verify_connectivity(floor, floor.landmarks["staircase"], floor.landmarks["encounter_deaf_one_1"])

            # Separate procedural Pit sub-area on Levels 1-19 grows deeper per level & connects pit_landing -> elevator
            pit = build_floor(data, lvl, seed, in_pit=True)
            assert pit.is_pit is True
            assert pit.width > prev_pit_w, f"Level {lvl} Pit ({pit.width}) must grow deeper than Level {lvl - 1} Pit ({prev_pit_w})!"
            prev_pit_w = pit.width
            assert verify_connectivity(pit, pit.landmarks["pit_landing"], pit.landmarks["elevator"])


def test_8way_movement_no_corner_cutting_and_astar_and_fov() -> None:
    from sauengard.core.dungeon_gen import can_step_diagonal, find_path_8way

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=99))
    engine.new_game("Telengard", world_seed=99, skip_intro=True)
    engine.enter_dungeon()
    assert engine.mode == GameMode.CUTSCENE
    engine.dismiss_cutscene()
    assert engine.mode == GameMode.EXPLORING
    assert engine.floor is not None

    # Open diagonal move inside starting chamber succeeds cleanly
    x0, y0 = engine.player.x, engine.player.y
    assert can_step_diagonal(engine.floor, x0, y0, 1, -1)
    engine.move("ne")
    assert (engine.player.x, engine.player.y) == (x0 + 1, y0 - 1)

    # Strict no-corner-cutting: if either adjacent cardinal tile is a wall, diagonal MUST be blocked
    floor = engine.floor
    cx, cy = engine.player.x, engine.player.y
    if floor.in_bounds(cx + 1, cy) and floor.in_bounds(cx, cy + 1) and floor.in_bounds(cx + 1, cy + 1):
        saved_e = floor.grid[cy][cx + 1]
        saved_se = floor.grid[cy + 1][cx + 1]
        floor.grid[cy][cx + 1] = "*"      # Wall to East
        floor.grid[cy + 1][cx + 1] = "."  # Open floor at SE
        res = engine.move("se")
        assert (engine.player.x, engine.player.y) == (cx, cy), "Must never cut diagonally through a wall corner!"
        assert any("blocked" in getattr(e, "text", "").lower() for e in res.events)
        floor.grid[cy][cx + 1] = saved_e
        floor.grid[cy + 1][cx + 1] = saved_se

    # 8-way A* path from Level 1 staircase to exit only takes valid Chebyshev=1 non-corner-cutting steps
    path8 = find_path_8way(engine.floor, engine.floor.landmarks["staircase"], engine.floor.landmarks["exit"])
    assert len(path8) > 8
    prev = engine.floor.landmarks["staircase"]
    for step in path8:
        dx, dy = step[0] - prev[0], step[1] - prev[1]
        assert max(abs(dx), abs(dy)) == 1
        assert can_step_diagonal(engine.floor, prev[0], prev[1], dx, dy)
        prev = step

    # Legacy 4-way A* still works cleanly
    path4 = find_path_4way(engine.floor, engine.floor.landmarks["staircase"], engine.floor.landmarks["exit"])
    assert len(path4) >= len(path8)

    # FOV includes player tile and respects walls
    fov = compute_fov(engine.floor, (x0, y0), radius=5)
    assert (x0, y0) in fov
    assert (0, 0) not in fov


def test_osr_stocked_room_clears_permanently_after_victory() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=7))
    engine.new_game("OSRHero", world_seed=7, skip_intro=True)
    assert engine.player is not None
    engine.player.dungeon_level = 2
    engine.enter_dungeon()
    assert engine.floor is not None
    assert engine.floor.guardians, "Procedural level 2 should stock OSR room guardians"

    gpos, ginfo = next(iter(engine.floor.guardians.items()))
    rid = ginfo["room_id"]
    engine._mark_guardian_cleared(gpos)
    assert gpos not in engine.floor.guardians
    assert rid in engine.player.cleared_rooms[engine.floor.floor_key]

    # Rebuilding the same floor with the saved cleared_rooms preserves the cleared room!
    rebuilt = build_floor(
        data, 2, engine.player.world_seed,
        cleared_room_ids=set(engine.player.cleared_rooms[engine.floor.floor_key]),
    )
    assert gpos not in rebuilt.guardians


def test_deaf_one_triggers_with_full_dialogue_at_7_14() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=101))
    engine.new_game("Jules", world_seed=101, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.floor is not None
    assert "encounter_deaf_one_1" in engine.floor.landmarks
    dx_pos, dy_pos = engine.floor.landmarks["encounter_deaf_one_1"]

    # No guardian should sit right next to Deaf One on procedural Level 1
    for gx, gy in engine.floor.guardians:
        assert abs(gx - dx_pos) + abs(gy - dy_pos) > 1

    # Step onto Deaf One from an adjacent walkable tile and verify full verbatim dialogue
    adj_move = None
    for dname, ddx, ddy in (("south", 0, -1), ("north", 0, 1), ("east", -1, 0), ("west", 1, 0)):
        if engine.floor.is_walkable(dx_pos + ddx, dy_pos + ddy):
            engine.player.x, engine.player.y = dx_pos + ddx, dy_pos + ddy
            adj_move = dname
            break
    assert adj_move is not None
    # Deaf One is far too powerful to be detected by a novice: ZERO misty shadow cue even when standing adjacent!
    engine._update_fov()
    assert (dx_pos, dy_pos) not in engine.visible_misty_shadows()
    res = engine.move(adj_move)
    assert res.mode == GameMode.CUTSCENE
    assert res.cutscene is not None
    assert "Though hearing, I hear in vain" in res.cutscene.body
    assert "ontological, or epistemological" in res.cutscene.body
    assert "Jules" in res.cutscene.body

    # Also verify 100% failsafe: reaching Level 1 Exit without having met Deaf One triggers Deaf One before descending!
    eng2 = GameEngine(data=data, rng=DiceRoller(seed=202))
    eng2.new_game("BypassTest", world_seed=202, skip_intro=True)
    eng2.enter_dungeon()
    eng2.dismiss_cutscene()
    assert eng2.floor is not None
    # Mark exit guardian cleared so stepping onto exit directly attempts descent -> Deaf One MUST intercept!
    eng2.player.discovered_interactives.append("level 1 exit guardian")
    ex, ey = eng2.floor.landmarks["exit"]
    for dname, ddx, ddy in (("south", 0, -1), ("north", 0, 1), ("east", -1, 0), ("west", 1, 0)):
        if eng2.floor.is_walkable(ex + ddx, ey + ddy):
            eng2.player.x, eng2.player.y = ex + ddx, ey + ddy
            res_exit = eng2.move(dname)
            assert res_exit.mode == GameMode.CUTSCENE and res_exit.cutscene is not None
            assert "Though hearing, I hear in vain" in res_exit.cutscene.body
            assert "deaf_one_1" in eng2.player.discovered_interactives
            res_after = eng2.dismiss_cutscene()
            assert res_after.prompt is not None and res_after.prompt.kind == "exit_descend"
            break


def test_pit_passages_prose_and_iron_cage_prompt() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=42))
    engine.new_game("PitTester", world_seed=42, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None

    # Rappel into the Pit and verify Location Banner IMMEDIATELY syncs with real Pit exits & prose
    events = engine._enter_pit_now(fell=False)
    engine._finish(events)
    assert engine.player.in_a_pit is True
    assert engine.floor is not None and engine.floor.is_pit
    assert "mouth of the pit" in engine.current_location_note
    assert "where you fell" not in engine.current_location_note

    # Verify location prose matches real Pit room archways (or corridor exits) — never legacy 'Passages:' inside rooms!
    px, py = engine.player.x, engine.player.y
    assert "Passages:" not in engine.current_location_note
    assert "Uncharted Pit" in engine.current_location_note
    pit_room = engine.floor.room_at(px, py)
    if pit_room is not None:
        # Standing inside a Pit chamber describes archways or gloom, never interior floor tiles as passages
        assert any(
            k in engine.current_location_note.lower()
            for k in ("archway", "recede into gloom", "enclose the chamber")
        ), f"Unexpected pit chamber prose: {engine.current_location_note}"
    else:
        for dname, dx, dy in (("North", 0, -1), ("South", 0, 1), ("East", 1, 0), ("West", -1, 0)):
            walkable = engine.floor.is_walkable(px + dx, py + dy)
            assert (dname in engine.current_location_note) == walkable, (
                f"Corridor mismatch for {dname} at Pit ({px}, {py}): {engine.current_location_note}"
            )

    # Trigger Pit Iron Cage with INT=1 (forces DC 9 fail) — must show explanation prompt, never silent teleport!
    engine.player.intelligence = 1
    engine.rng = DiceRoller(seed=1)  # d20 roll < 13 guarantees fail with -5 INT mod
    res = engine._finish(engine._trigger_elevator(engine.floor))
    assert res.mode == GameMode.PROMPT
    assert res.prompt is not None and res.prompt.kind == "elevator"
    assert "cage" in res.prompt.title.lower() or "cage" in res.prompt.body.lower()
    assert engine.player.in_a_pit is True, "Player must read the cage prompt before ascending!"
    res2 = engine.respond("u")
    assert engine.player.in_a_pit is False
    assert engine.floor is not None and not engine.floor.is_pit


def test_osr_distant_shadow_perception_rolls_once_and_reveals_close() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=99))
    engine.new_game("Watcher", world_seed=99, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None and engine.floor is not None

    # Place a guardian 3 tiles north of (6, 17) -> (6, 14) with low WIS/INT so Perception fails cleanly
    engine.player.wisdom = 6
    engine.player.intelligence = 6
    engine.player.x, engine.player.y = 6, 17
    target = (6, 14)
    engine.floor.guardians[target] = {"room_id": 99, "kind": "regular", "bonus_chest": False}
    engine._perception_rolls[(engine.floor.floor_key, target[0], target[1])] = False
    assert engine.is_tile_identified(*target) is False, "Failed distant Perception must stay shadowed at 3 tiles"

    # Stepping closer to (6, 16) brings distance to 2 tiles -> close torchlight automatically reveals it!
    engine.player.x, engine.player.y = 6, 16
    engine._update_fov()
    assert engine.is_tile_identified(*target) is True, "Objects within 2 tiles must always resolve in close torchlight"


def test_pursuit_tiers_boss_immunity_pit_elevator_and_quantum_chest() -> None:
    from sauengard.core.combat import spawn_monster_for_encounter

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=42))
    engine.new_game("Tracker", world_seed=42, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None and engine.floor is not None

    # 1. Dreg (cunning <= 9, e.g. Gnoll/Goblin) -> 1 step away; Wise (cunning >= 14) -> 3 steps away
    dreg = spawn_monster_for_encounter(data, engine.player, "regular", DiceRoller(seed=42))
    dreg.wisdom, dreg.intelligence = 8, 7
    dreg.is_boss = False
    assert engine._pursuit_tier(dreg)[0] == 1

    wise = spawn_monster_for_encounter(data, engine.player, "regular", DiceRoller(seed=42))
    wise.wisdom, wise.intelligence = 15, 14
    wise.is_boss = False
    assert engine._pursuit_tier(wise)[0] == 3

    # 2. Bosses MUST NEVER pursue!
    boss = spawn_monster_for_encounter(data, engine.player, "exit", DiceRoller(seed=42))
    assert boss.is_boss is True
    assert engine._begin_pursuit(boss, (6, 15)) is False
    assert engine.pursuer is None

    # 3. Regular monster pursuit tracks & shakes off after required steps
    assert engine._begin_pursuit(dreg, (6, 15)) is True
    assert engine.pursuer is not None and engine.pursuer["required_steps"] == 1

    # 4. Quantum Chest prompt must NOT expose DC or WIS check math
    engine._prompt_quantum_chest("level 2 quantum treasure chest")
    assert engine.current_prompt is not None
    assert "DC" not in engine.current_prompt.body
    assert "WIS" not in engine.current_prompt.body
    for opt in engine.current_prompt.options:
        assert "WIS" not in opt.label and "DC" not in opt.label

    # 5. Pit elevator entrance has directional prose when standing adjacent
    engine.current_prompt = None
    engine.mode = GameMode.EXPLORING
    engine._finish(engine._enter_pit_now(fell=False))
    assert engine.floor is not None and engine.floor.is_pit
    ex, ey = engine.floor.landmarks["elevator"]
    for dx, dy in ((0, -1), (0, 1), (1, 0), (-1, 0)):
        if engine.floor.is_walkable(ex + dx, ey + dy):
            engine.player.x, engine.player.y = ex + dx, ey + dy
            engine._finish([])
            assert "cage hoist" in engine.current_location_note
            break


def test_spoiler_free_prose_grammar_encounter_color_and_chest_modals() -> None:
    from sauengard.core.models import Item, MonsterInstance

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=99))
    engine.new_game("Vex", world_seed=99, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None

    # 1. Monster grammar: regular monsters get 'the <Name>', proper-named bosses stay article-free
    ghoul = MonsterInstance.spawn(data, "Ghoul", DiceRoller(seed=1))
    queen = MonsterInstance.spawn(data, "WickedQueenJannbrielle", DiceRoller(seed=1))
    assert ghoul.named_ref == "the Ghoul"
    assert queen.named_ref == "Queen Jannbrielle the Wicked"

    # 2. ENCOUNTER log uses bright-red 'encounter' category
    evs = engine._start_encounter("regular")
    enc_logs = [e for e in evs if getattr(e, "text", "").startswith("ENCOUNTER:")]
    assert enc_logs and enc_logs[0].category == "encounter"

    # 3. Vanquishing a monster uses 'the <Name>' in Victory modal & Chronicle and [Enter] Continue
    assert engine.active_monster is not None
    expected_ref = engine.active_monster.named_ref
    engine.active_monster.hit_points = 1
    vic_evs = engine._resolve_combat_victory(grant_loot=False)
    assert any(f"vanquished {expected_ref}!" in getattr(e, "text", "") for e in vic_evs)
    assert engine.current_prompt is not None and engine.current_prompt.kind == "combat_victory"
    assert engine.current_prompt.options[0].key == "enter"
    assert engine.current_prompt.options[0].label == "Continue"
    assert f"You have vanquished {expected_ref}!" in engine.current_prompt.body
    engine.respond("enter")

    # 4. Altar & Throne prompts have ZERO mechanical spoilers, adapt prose to hero stats, and match first-letter hotkeys!
    forbidden = ("d20 >", "INT >", "WIS >", "STR >", "Wild OSR", "DC ")
    engine.player.intelligence = 7
    engine.player.strength = 7
    engine._prompt_altar("level 1 altar")
    assert engine.current_prompt is not None
    low_altar_body = engine.current_prompt.body
    for bad in forbidden:
        assert bad not in low_altar_body
        for opt in engine.current_prompt.options:
            assert bad not in opt.label
    for opt in engine.current_prompt.options:
        assert opt.label.lower().startswith(opt.key.lower()), f"Altar key {opt.key!r} mismatches {opt.label!r}"

    engine.player.intelligence = 18
    engine.player.strength = 18
    engine._prompt_altar("level 1 altar")
    assert engine.current_prompt is not None
    assert engine.current_prompt.body != low_altar_body, "Altar gut-feeling prose should reflect hero's stats"

    engine._prompt_throne(1)
    assert engine.current_prompt is not None
    for bad in forbidden:
        assert bad not in engine.current_prompt.body
        for opt in engine.current_prompt.options:
            assert bad not in opt.label
    for opt in engine.current_prompt.options:
        assert opt.label.lower().startswith(opt.key.lower()), f"Throne key {opt.key!r} mismatches {opt.label!r}"
    engine.respond("q")

    # 5. Chest contents appear in BOTH the main viewport modal (with [Enter] Continue) AND the Chronicle Log
    chest_evs = engine._open_treasure_chest(quantum=False)
    res = engine._finish(chest_evs)
    assert res.prompt is not None and res.prompt.kind == "chest_outcome"
    assert res.prompt.options[0].key == "enter"
    assert "GP!" in res.prompt.body
    assert any("GP!" in getattr(e, "text", "") for e in res.events)

    # 6. Equip comparison modal uses 'Keep current loadout (stow in pack)' with first-letter hotkeys E / K
    engine.current_prompt = None
    engine._open_equip_prompt(Item.from_catalog(data, "BroadSword"))
    assert engine.current_prompt is not None
    assert any(opt.key == "k" and opt.label == "Keep current loadout (stow in pack)" for opt in engine.current_prompt.options)
    for opt in engine.current_prompt.options:
        assert opt.label.lower().startswith(opt.key.lower())


def test_exit_guardian_explore_augment_points_clean_prose_and_ogg_audio() -> None:
    data = load_game_data()

    # 1. Monster descriptions must have zero awkward single-newline terminal wraps
    for mid, m in data.monsters.items():
        intro = m.get("introduction", "")
        assert "\n" not in intro.replace("\n\n", ""), f"Awkward single newline left in {mid} introduction"
        assert "  " not in intro, f"Double space left in {mid} introduction"

    # 2. All configured audio tracks resolve to valid .ogg files on disk
    for tid, rel in data.rules["audio_tracks"].items():
        assert rel.endswith(".ogg"), f"Track {tid} should use compact .ogg format"
        p = data.root / rel
        assert p.is_file() and p.stat().st_size > 1000, f"Missing or invalid OGG track: {rel}"

    # 3. Slaying the exit guardian keeps the player on the current floor, marks exit cleared, and offers Descend vs Remain
    engine = GameEngine(data=data, rng=DiceRoller(seed=23))
    engine.new_game("Warden", world_seed=23, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None and engine.floor is not None
    engine.player.discovered_interactives.append("deaf_one_1")
    assert engine.player.dungeon_level == 1
    assert engine.is_exit_cleared(1) is False

    ex, ey = engine.floor.landmarks["exit"]
    # Step north from (10, 1) onto Level 1 exit (10, 0): player MUST stay at (10, 1) while boss guards (10, 0)!
    engine.player.x, engine.player.y = ex, ey + 1
    res_step = engine.move("north")
    assert engine.player.dungeon_level == 1, "Must fight exit guardian on Depth 1 BEFORE descending!"
    assert (engine.player.x, engine.player.y) == (ex, ey + 1), "Hero must NOT swap places past the exit boss!"
    assert engine.last_combat_tile == (ex, ey), "Exit boss must stay anchored on the exit tile in front of the hero!"
    assert res_step.prompt is not None and res_step.prompt.kind == "encounter_intro"
    assert res_step.prompt.title.startswith("STAIRWAY GUARDIAN: ")
    assert "Stairway Guardian (" not in res_step.prompt.title
    assert "THE WAY DOWN IS BARRED!" in res_step.prompt.body
    assert res_step.prompt.options[0].key == "enter" and res_step.prompt.options[0].label == "Continue"
    assert engine.active_monster is not None and engine.active_monster.boss_kind == "exit"

    # Continue from Encounter Intro Card via Enter (step through any paced initiative/opening beat) -> COMBAT
    res_eng = engine.respond("enter")
    saw_beat = False
    while res_eng.prompt is not None and res_eng.prompt.kind == "combat_beat":
        assert res_eng.prompt.context.get("dock") == "bottom"
        saw_beat = True
        res_eng = engine.respond("enter")
    assert res_eng.mode == GameMode.COMBAT
    assert saw_beat or engine.last_combat_summary, "Combat entry should present initiative beat or opening ticker"

    # Slay the exit guardian
    engine.active_monster.hit_points = 1
    engine._finish(engine._resolve_combat_victory(grant_loot=False))
    assert engine.player.dungeon_level == 1, "Must remain on Depth 1 after slaying exit guardian!"
    assert engine.is_exit_cleared(1) is True

    # Dismiss Victory modal via Enter -> player stays on (10, 1) and can freely keep exploring Depth 1!
    res = engine.respond("enter")
    assert res.mode == GameMode.EXPLORING
    assert engine.player.dungeon_level == 1
    assert engine.is_exit_cleared(1) is True

    # Step onto the now-unsealed exit -> offered Descend vs Remain -> choose Remain first, then Descend!
    res_open = engine.move("north")
    assert res_open.prompt is not None and res_open.prompt.kind == "exit_descend"
    res_stay = engine.respond("r")
    assert res_stay.mode == GameMode.EXPLORING
    assert engine.player.dungeon_level == 1

    # Re-trigger exit -> choose Descend -> moves cleanly to Depth 2!
    evs2, _ = engine._handle_landmarks(engine.floor, ex, ey)
    res_again = engine._finish(evs2)
    assert res_again.prompt is not None and res_again.prompt.kind == "exit_descend"
    res_desc = engine.respond("d")
    assert res_desc.mode == GameMode.EXPLORING
    assert engine.player.dungeon_level == 2

    # 4. Ability Augmentation prompt clearly displays exact remaining points to spend
    engine._queue_augmentation(2)
    res_a1 = engine._finish([])
    assert res_a1.prompt is not None and res_a1.prompt.kind == "augment"
    assert "2 Points Left" in res_a1.prompt.title
    assert "Attribute Points Remaining to Spend: 2" in res_a1.prompt.body
    res_a2 = engine.respond("1")
    assert res_a2.prompt is not None and res_a2.prompt.kind == "augment"
    assert "1 Point Left" in res_a2.prompt.title
    assert "Attribute Points Remaining to Spend: 1" in res_a2.prompt.body
    res_done = engine.respond("1")
    assert res_done.mode == GameMode.EXPLORING
    assert engine._pending_augment_points == 0

    # 5. Clean noun-first loot bullets (zero awkward 'You found...' / 'Found a...' phrasing)
    from sauengard.core.models import Item
    sample_items = [
        Item.from_catalog(data, "RingOfProtection"),
        Item.from_catalog(data, "TownPortalImplements"),
        Item.from_catalog(data, "RingOfProtection"),
    ]
    _, bullets, _ = engine._describe_found_items(sample_items)
    assert len(bullets) == 3
    for b in bullets:
        assert not b.lower().startswith(("you found", "found a", "another "))
    assert bullets[1] == "Scroll of Wyrd Reprieve"
    assert bullets[0].startswith("Ring of Protection — fuses")
    assert bullets[2].startswith("Ring of Protection — merges")


def test_trapped_regular_chests_and_full_sfx_coverage() -> None:
    from sauengard.core.combat import pick_monster_attack_sfx
    from sauengard.core.events import AudioEvent
    from sauengard.core.spells import SPELL_SFX

    data = load_game_data()

    # 1. Every single one of the 29 player Quantum spells has a dedicated SFX in SPELL_SFX -> valid OGG in rules.json
    for sp in data.spells_by_id.values():
        sid = sp["id"]
        assert sid in SPELL_SFX, f"Missing SFX mapping for Quantum spell {sid}"
        track_id = SPELL_SFX[sid]
        assert track_id in data.rules["audio_tracks"], f"Track {track_id} missing from data/rules.json"
        ogg_path = data.root / data.rules["audio_tracks"][track_id]
        assert ogg_path.is_file() and ogg_path.stat().st_size > 1000, f"Invalid OGG for {track_id}"

    # 2. Monster foley routing covers teeth/bite, claws, tail, lightning, fire, ice, acid, shriek, and weapons
    assert pick_monster_attack_sfx("It bites with razor-sharp teeth!") == "monster_bite"
    assert pick_monster_attack_sfx("It rakes at you with wicked claws!") == "monster_claw"
    assert pick_monster_attack_sfx("It whips its spiked tail!") == "monster_tail"
    assert pick_monster_attack_sfx("Crackling lightning arcs from its jaws!") == "monster_lightning"
    assert pick_monster_attack_sfx("Scorching flame erupts from its throat!") == "monster_fire"
    assert pick_monster_attack_sfx("A blast of freezing ice shards hits you!") == "monster_ice"
    assert pick_monster_attack_sfx("Corrosive acid splashes across your armor!") == "monster_acid"
    assert pick_monster_attack_sfx("A banshee shriek pierces your mind!") == "monster_shriek"
    assert pick_monster_attack_sfx("It swings a notched battle axe!") == "monster_weapon"

    # 3. Stepping onto a floor Treasure Chest presents a trapped-chest choice prompt (I/O/Q), never auto-opening!
    engine = GameEngine(data=data, rng=DiceRoller(seed=10))
    engine.new_game("Delver", world_seed=10, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None and engine.floor is not None
    cx, cy = engine.floor.landmarks["treasure_chest"]
    evs, triggered = engine._handle_landmarks(engine.floor, cx, cy)
    res = engine._finish(evs)
    assert triggered is True
    assert res.prompt is not None and res.prompt.kind == "treasure_chest"
    for opt in res.prompt.options:
        assert opt.label.lower().startswith(opt.key.lower())
    assert "DC " not in res.prompt.body

    # Walking away keeps the chest unopened on the floor!
    res_q = engine.respond("q")
    assert res_q.mode == GameMode.EXPLORING
    assert "level 1 treasure chest" not in engine.player.discovered_interactives

    # Force a trapped chest seed & open recklessly -> must emit chest_trap SFX!
    found_trap_sfx = False
    for wseed in range(1, 30):
        eng2 = GameEngine(data=data, rng=DiceRoller(seed=wseed))
        eng2.new_game("Reckless", world_seed=wseed, skip_intro=True)
        eng2.enter_dungeon()
        eng2.dismiss_cutscene()
        assert eng2.player is not None and eng2.floor is not None
        eng2.player.hit_points = 50
        eng2.player.maximum_hit_points = 50
        eng2._prompt_regular_chest("level 2 treasure chest", 2, is_pit=False)
        res_open = eng2.respond("o")
        if any(isinstance(e, AudioEvent) and e.track_id == "chest_trap" for e in res_open.events):
            found_trap_sfx = True
            break
    assert found_trap_sfx, "Trapped regular chests must emit chest_trap SFX when sprung!"

    # 4. Failed Quantum Chest unbind emits quantum_zap SFX!
    eng3 = GameEngine(data=data, rng=DiceRoller(seed=1))
    eng3.new_game("ZapTest", world_seed=1, skip_intro=True)
    eng3.enter_dungeon()
    eng3.dismiss_cutscene()
    assert eng3.player is not None
    eng3.player.wisdom = 1  # WIS mod -5 guarantees failed DC 10 check on low rolls
    zapped = False
    for s in range(1, 25):
        eng3.rng = DiceRoller(seed=s)
        eng3.player.hit_points = 50
        eng3._prompt_quantum_chest("level 2 quantum treasure chest")
        res_z = eng3.respond("u")
        if any(isinstance(e, AudioEvent) and e.track_id == "quantum_zap" for e in res_z.events):
            zapped = True
            break
    assert zapped, "Failed Quantum Treasure Chest unbind must emit quantum_zap SFX!"

    # Verify Option 1 seamless re-prompt (no dead-end modal) AND 25% (1-in-4) wandering monster chance on detonation
    assert int(eng3.data.rules["osr_encounters"]["quantum_detonation_noise_die"]) == 4
    seen_reprompt = False
    seen_ambush = False
    for s in range(1, 80):
        eng3.rng = DiceRoller(seed=s)
        eng3.active_monster = None
        eng3.current_prompt = None
        eng3.mode = GameMode.EXPLORING
        eng3.player.hit_points = 50
        eng3._prompt_quantum_chest("level 2 quantum treasure chest")
        res_q = eng3.respond("u")
        if not any(isinstance(e, AudioEvent) and e.track_id == "quantum_zap" for e in res_q.events):
            continue
        if eng3.active_monster is not None:
            seen_ambush = True
        elif eng3.current_prompt is not None and eng3.current_prompt.kind == "quantum_chest":
            assert "detonate for" in eng3.current_prompt.body.lower()
            assert "remaining health:" in eng3.current_prompt.body.lower()
            assert any("again" in o.label.lower() for o in eng3.current_prompt.options)
            seen_reprompt = True
        if seen_reprompt and seen_ambush:
            break
    assert seen_reprompt, "Non-ambushed failed Quantum Chest unbind must seamlessly re-prompt chest choices!"
    assert seen_ambush, "Failed Quantum Chest detonation must trigger 25% (1-in-4) wandering monster ambushes!"


def test_wave1_tiles_and_props_loaded_from_manifest():
    """All 12 biome floor/wall tiles and 10 dungeon props exist on disk and load via AssetManager."""
    import pygame

    from sauengard.core.data_loader import load_game_data
    from sauengard.gfx.assets import AssetManager

    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((64, 64))
    data = load_game_data()
    assets = AssetManager(data)

    # 1. All 12 biome floor & wall PNGs exist and render distinct 2x2 quadrants + 2.5D extruded faces
    for biome_id in ("catacombs", "dwarf_tunnels", "deep_realms", "granite_sanctums", "long_hallway", "pit"):
        for suffix in ("floor", "wall"):
            rel = assets.manifest["tiles"][f"{biome_id}.{suffix}"]
            assert (data.root / rel).is_file(), f"Missing tile PNG: {rel}"
        fl00 = assets.get_floor_tile(biome_id, tx=0, ty=0)
        fl11 = assets.get_floor_tile(biome_id, tx=1, ty=1)
        assert fl00.get_size() == (assets.tile_size, assets.tile_size)
        assert fl11.get_size() == (assets.tile_size, assets.tile_size)

        w_cap = assets.get_wall_tile(biome_id, has_floor_below=False, tx=0, ty=0)
        w_face = assets.get_wall_tile(biome_id, has_floor_below=True, tx=0, ty=0)
        assert w_cap.get_size() == (assets.tile_size, assets.tile_size)
        assert w_face.get_size() == (assets.tile_size, assets.tile_size)
        # Extruded south-facing wall face must visibly differ from interior wall cap
        assert pygame.image.tobytes(w_cap, "RGB") != pygame.image.tobytes(w_face, "RGB"), (
            f"Biome {biome_id} extruded wall face should differ from solid wall cap"
        )

    # 2. All 10 dungeon prop PNGs exist and load with alpha transparency
    for prop_id, rel in assets.manifest["props"].items():
        assert (data.root / rel).is_file(), f"Missing prop PNG: {rel}"
        surf = assets.get_prop(prop_id)
        assert surf.get_size() == (assets.tile_size, assets.tile_size)
        assert surf.get_masks()[3] != 0, f"Prop {prop_id} should preserve alpha channel"


def test_wave2_encounter_sfx_grid_expansion_town_stairs_and_appearance():
    """Verify encounter SFX, Hit -1 formatting, expanded grids, rare town stairs, D/E town keys, and Wave 2 gear sprites."""
    import pygame

    from sauengard.core.combat import pick_monster_encounter_sfx
    from sauengard.core.data_loader import load_game_data
    from sauengard.core.dice import DiceRoller
    from sauengard.core.dungeon_gen import build_floor, verify_connectivity
    from sauengard.core.engine import GameEngine
    from sauengard.core.events import GameMode
    from sauengard.core.models import Item, MonsterInstance, PlayerState
    from sauengard.gfx.assets import AssetManager

    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((64, 64))
    data = load_game_data()
    assets = AssetManager(data)

    # 1. Every single monster maps to a real registered enc_*.ogg track
    tracks = data.rules["audio_tracks"]
    rng_m = DiceRoller(seed=7)
    seen_sfx = set()
    for mid in data.monsters:
        m = MonsterInstance.spawn(data, mid, rng_m)
        sfx = pick_monster_encounter_sfx(m)
        assert sfx in tracks, f"Monster {mid} mapped to unregistered SFX {sfx}"
        assert (data.root / tracks[sfx]).is_file(), f"Missing encounter SFX file {tracks[sfx]}"
        seen_sfx.add(sfx)
    assert pick_monster_encounter_sfx(MonsterInstance.spawn(data, "Ghoul", rng_m)) == "enc_ghoul"
    assert pick_monster_encounter_sfx(MonsterInstance.spawn(data, "Skeleton", rng_m)) == "enc_skeleton"
    assert pick_monster_encounter_sfx(MonsterInstance.spawn(data, "Gnoll", rng_m)) == "enc_gnoll"
    assert pick_monster_encounter_sfx(MonsterInstance.spawn(data, "BoltThrower", rng_m)) == "enc_electric"
    assert pick_monster_encounter_sfx(MonsterInstance.spawn(data, "AdultRedDragon", rng_m)) == "enc_dragon"
    assert pick_monster_encounter_sfx(MonsterInstance.spawn(data, "WickedQueenJannbrielle", rng_m)) == "enc_queen"

    # 2. Short Axe formats Hit -1 cleanly without '+-'
    short_axe = Item.from_catalog(data, "ShortAxe")
    assert "+-" not in short_axe.summary(), f"Malformed modifier in {short_axe.summary()}"
    assert "Hit -1" in short_axe.summary()

    # 3. Expanded dungeon & Pit grids + rare town_staircase discovery
    f2 = build_floor(data, level=2, world_seed=138)
    assert (f2.width, f2.height) == (48, 48)
    assert verify_connectivity(f2, f2.landmarks["staircase"], f2.landmarks["exit"])

    pit2 = build_floor(data, level=2, world_seed=138, in_pit=True)
    assert (pit2.width, pit2.height) == (33, 33)
    assert len(pit2.rooms) >= 8
    assert verify_connectivity(pit2, pit2.landmarks["pit_landing"], pit2.landmarks["elevator"])

    found_town_stairs = False
    for seed in range(130, 160):
        for lvl in (1, 2):
            fl = build_floor(data, level=lvl, world_seed=seed)
            if "town_staircase" in fl.landmarks:
                found_town_stairs = True
                assert verify_connectivity(fl, fl.landmarks["staircase"], fl.landmarks["town_staircase"])
                break
        if found_town_stairs:
            break
    assert found_town_stairs, "Expected random town_staircase discovery on Levels 1-2!"

    for lvl in range(3, 20):
        fl = build_floor(data, level=lvl, world_seed=138)
        assert "town_staircase" not in fl.landmarks, f"town_staircase must not appear beyond Depth 2 (found on Depth {lvl})"

    # 4. Ascending town_staircase returns safely to Town, and 'd' descends back into dungeon
    eng = GameEngine(data=data, rng=DiceRoller(seed=42))
    eng.new_game(
        "Vaelora",
        world_seed=138,
        skip_intro=True,
        appearance={"build": "valkyrie", "skin": "pale", "hair_style": "long", "hair_color": "blood", "cloak_color": "crimson"},
    )
    res_d = eng.town_action("d")
    assert eng.mode in (GameMode.EXPLORING, GameMode.CUTSCENE)
    if eng.mode == GameMode.CUTSCENE:
        eng.dismiss_cutscene()
    eng._prompt_town_staircase()
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_staircase"
    eng.respond("a")
    assert eng.mode == GameMode.TOWN and eng.player is not None and eng.player.in_town

    # 5. Ability increase/decrease prose uses INCREASES! / DECREASES! with exclamation marks
    inc_logs = eng._adjust_random_ability(1)
    dec_logs = eng._adjust_random_ability(-1)
    assert any("INCREASES!" in e.text for e in inc_logs)
    assert any("DECREASES!" in e.text for e in dec_logs)

    # 6. Player appearance round-trips through JSON + Flare 3D gear changes visibly update player sprite
    p = eng.player
    assert p is not None
    restored = PlayerState.from_dict(p.to_dict())
    assert restored.appearance["build"] == "valkyrie"
    assert restored.appearance["hair_color"] == "blood"

    tok_padded = pygame.image.tobytes(assets.get_player_sprite(p), "RGBA")
    p.armor = Item.from_catalog(data, "LeatherArmor")
    p.wielded_weapon = Item.from_catalog(data, "ShortAxe")
    tok_leather = pygame.image.tobytes(assets.get_player_sprite(p), "RGBA")
    assert tok_padded != tok_leather, "Equipping Leather Armor + Short Axe must visibly update 3D hero sprite!"

    p.armor = Item.from_catalog(data, "FullPlate")
    p.wielded_weapon = Item.from_catalog(data, "QuantumAxe")
    p.shield = Item.from_catalog(data, "QuantumTowerShield")
    tok_plate = pygame.image.tobytes(assets.get_player_sprite(p), "RGBA")
    assert tok_leather != tok_plate, "Equipping Full Plate + Quantum gear must visibly update 3D hero sprite!"

    # 7. All 6 oil-painted grimdark Hero Portraits load both full and square-cropped for HUD
    from sauengard.gfx.assets import pick_monster_sprite_key
    from sauengard.gfx.paperdoll import HERO_PORTRAITS

    for pid in HERO_PORTRAITS:
        full_p = assets.get_hero_portrait({"portrait": pid}, 146, 194)
        sq_p = assets.get_hero_portrait({"portrait": pid}, 44, 44, square_crop=True)
        assert full_p is not None, f"Missing grimdark hero portrait for {pid}"
        assert sq_p is not None and sq_p.get_size() == (44, 44)

    # 8. Wave 2 pre-rendered 3D companion, Queen Jannbrielle, & all 87 monster sprites exist and load cleanly
    for ent_key in ("ally.sikira", "ally.torbron", "ally.magnus", "ally.vozzbozz", "queen_jannbrielle"):
        rel = assets.manifest["entities"][ent_key]
        assert (data.root / rel).is_file(), f"Missing 3D sprite {rel}"
        s = assets.get_entity(ent_key)
        assert s.get_size() == (assets.tile_size, assets.tile_size)

    for mkey, rel in assets.manifest["monsters"].items():
        assert (data.root / rel).is_file(), f"Missing 3D monster sprite {rel} for key {mkey}"
        ms = assets.get_monster_sprite(mkey)
        expected_h = int(round(assets.tile_size * assets.MONSTER_HEIGHT_SCALE.get(mkey, 1.0)))
        assert ms.get_height() == expected_h
        if mkey not in assets.MONSTER_HEIGHT_SCALE:
            assert ms.get_width() == assets.tile_size

    for mid in data.monsters:
        m = MonsterInstance.spawn(data, mid, rng_m)
        mkey = pick_monster_sprite_key(m.id, m.name, is_boss=m.is_boss, boss_kind=m.boss_kind)
        assert mkey in assets.manifest["monsters"], f"Monster {mid} mapped to unknown sprite key {mkey}"
        ms = assets.get_monster_sprite(m)
        h_scale = assets.MONSTER_ID_HEIGHT_SCALE.get(m.id, assets.MONSTER_HEIGHT_SCALE.get(mkey, 1.0))
        expected_h = int(round(assets.tile_size * h_scale))
        assert ms.get_height() == expected_h

    # 9. Verify specific monster sprite fixes (WhiteDragonWyrmling, Shadow vs Cultist, WingedKobold, Ghoul, Gargoyle, HalfOgre)
    from sauengard.gfx.paperdoll import MALE_PRESETS

    assert len(MALE_PRESETS) == 2 and all("bald" not in lbl.lower() for _, lbl in MALE_PRESETS)
    assert pick_monster_sprite_key("WhiteDragonWyrmling") == "wyvern_white"
    assert pick_monster_sprite_key("Shadow") == "shadow"
    assert pick_monster_sprite_key("CrimsonGhost") == "crimson_ghost"
    assert pick_monster_sprite_key("Cultist") == "cultist"
    assert pick_monster_sprite_key("CultFanatic") == "cult_fanatic"
    assert pick_monster_sprite_key("WingedKobold") == "winged_kobold"
    assert pick_monster_sprite_key("Ghoul") == "ghoul"
    assert pick_monster_sprite_key("Gargoyle") == "gargoyle"
    assert pick_monster_sprite_key("HalfOgre") == "half_ogre"
    assert pick_monster_sprite_key("Ogre") == "giant_ogre"

    # 10. Verify stocked guardians store exact monster_id so map sprite matches combat 100%
    for ginfo in f2.guardians.values():
        assert ginfo.get("monster_id") in data.monsters

    # 11. Verify horizontal mirror flip visibly mirrors the 3D hero sprite & Male vs Female tokens differ
    p.armor = Item.from_catalog(data, "PaddedArmor")
    p.wielded_weapon = Item.from_catalog(data, "ShortSword")
    p.shield = Item.from_catalog(data, "NoShield")
    tok_right = pygame.image.tobytes(assets.get_player_sprite(p, flip_x=False), "RGBA")
    tok_left = pygame.image.tobytes(assets.get_player_sprite(p, flip_x=True), "RGBA")
    assert tok_right != tok_left, "Mirror-flipped hero sprite must differ when walking West vs East!"

    p.appearance = {"portrait": "warrior_grim", "build": "warrior", "hair_style": "short", "hair_color": "raven", "cloak_color": "crimson"}
    tok_male = pygame.image.tobytes(assets.get_player_sprite(p, size=128), "RGBA")
    p.appearance = {"portrait": "valkyrie_raven", "build": "valkyrie", "hair_style": "long", "hair_color": "raven", "cloak_color": "crimson"}
    tok_female = pygame.image.tobytes(assets.get_player_sprite(p, size=128), "RGBA")
    assert tok_male != tok_female, "Male and Female grimdark 3D hero tokens must visibly differ!"

    # 11b. Verify ShortSword, BroadSword, GreatSword, ShortAxe, BattleAxe, GreatAxe all visibly differ!
    wpn_renders = set()
    for wid in ("ShortSword", "BroadSword", "GreatSword", "ShortAxe", "BattleAxe", "GreatAxe"):
        p.wielded_weapon = Item.from_catalog(data, wid)
        wpn_renders.add(pygame.image.tobytes(assets.get_player_sprite(p, size=128), "RGBA"))
    assert len(wpn_renders) == 6, "Every sword & axe upgrade tier must visually update the 3D hero sprite!"

    # 12. Verify [I] Ignore works on Altar & logs 'quietly walk away' in the Chronicle
    eng._prompt_altar("level 1 altar")
    assert eng.current_prompt is not None
    assert any(o.key == "i" and o.label == "Ignore" for o in eng.current_prompt.options)
    res_ign = eng.respond("i")
    assert res_ign.mode == GameMode.EXPLORING
    assert any("quietly walk away" in getattr(e, "text", "").lower() for e in res_ign.events)


def test_osr_fountain_depletion_and_persistence() -> None:
    """Dungeon fountains use an OSR escalating 1d6 depletion roll (max 5 drinks), diegetic tells, and dry-basin lockout."""
    from sauengard.core.models import PlayerState

    data = load_game_data()

    # Across 20 seeds, every fountain must dry up within at most 5 drinks and show escalating OSR tension
    drink_counts: list[int] = []
    for seed in range(1, 21):
        eng = GameEngine(data=data, rng=DiceRoller(seed=seed))
        eng.new_game("OSRDelver", world_seed=seed, skip_intro=True)
        eng.enter_dungeon()
        eng.dismiss_cutscene()
        assert eng.player is not None and eng.floor is not None
        p = eng.player
        ftag = "level 1 fountain"
        if "fountain" in eng.floor.landmarks:
            fx, fy = eng.floor.landmarks["fountain"]
        else:
            occupied = set(eng.floor.landmarks.values())
            fx, fy = next(
                (x, y)
                for y in range(eng.floor.height)
                for x in range(eng.floor.width)
                if eng.floor.is_walkable(x, y) and (x, y) not in occupied
            )
            eng.floor.landmarks["fountain"] = (fx, fy)

        turns_before = p.steps_since_wandering_check
        drinks_taken = 0
        seen_bodies: list[str] = []
        while ftag not in p.discovered_interactives and drinks_taken < 10:
            evs, trig = eng._handle_landmarks(eng.floor, fx, fy)
            assert trig is True and eng.current_prompt is not None and eng.current_prompt.kind == "fountain"
            seen_bodies.append(eng.current_prompt.body)
            res = eng.respond("d")
            drinks_taken += 1
            # Dismiss outcome card cleanly
            if eng.current_prompt is not None:
                eng.respond("enter")
            assert any(
                "drains dry" in getattr(e, "text", "").lower()
                or "water level drops" in getattr(e, "text", "").lower()
                or "only shallow dregs" in getattr(e, "text", "").lower()
                for e in res.events
            )

        assert ftag in p.discovered_interactives, f"Seed {seed}: fountain never dried up!"
        assert 1 <= drinks_taken <= 5, f"Seed {seed}: expected 1..5 drinks, got {drinks_taken}"
        assert p.fountain_drinks[ftag] == drinks_taken
        assert p.steps_since_wandering_check >= turns_before + 2 * drinks_taken
        drink_counts.append(drinks_taken)

        # Once dry, walking onto the fountain does NOT open a drink modal, and re-interacting logs parched stone
        evs_walk, trig_walk = eng._handle_landmarks(eng.floor, fx, fy, reinteract=False)
        assert trig_walk is False and eng.current_prompt is None
        evs_check, trig_check = eng._handle_landmarks(eng.floor, fx, fy, reinteract=True)
        assert trig_check is False and eng.current_prompt is None
        assert any("parched" in getattr(e, "text", "").lower() for e in evs_check)

        # Verify backwards-compatible save/load round-trip
        if seed == 1:
            saved = p.to_dict()
            assert saved["fountain_drinks"][ftag] == drinks_taken
            restored = PlayerState.from_dict(saved)
            assert restored.fountain_drinks[ftag] == drinks_taken
            legacy = dict(saved)
            legacy.pop("fountain_drinks", None)
            assert PlayerState.from_dict(legacy).fountain_drinks == {}

    # Escalating 1d6 should produce organic OSR variance across seeds (not all identical!)
    assert len(set(drink_counts)) >= 2, f"Expected OSR variance in fountain dry-up counts, got {drink_counts}"


def test_pit_cage_elevator_lands_near_pit_with_hoist_animation_and_sfx(monkeypatch) -> None:
    """Cage elevator out of a pit lands beside the pit entrance (never at level start), plays elevator_hoist SFX, and runs the hoist transition."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame

    from sauengard.core.events import AudioEvent
    from sauengard.gfx.app import SauengardApp

    data = load_game_data()
    ogg_path = data.root / data.rules["audio_tracks"]["elevator_hoist"]
    assert ogg_path.is_file() and ogg_path.stat().st_size > 2000

    app = SauengardApp()
    try:
        eng = app.engine
        eng.new_game("HoistDelver", world_seed=42, skip_intro=True)
        eng.enter_dungeon()
        eng.dismiss_cutscene()
        app.splash_active = False
        assert eng.player is not None

        # Locate a procedural floor that contains a pit landmark away from the level start
        pit_lvl = None
        for lvl in range(2, 19):
            eng.player.dungeon_level = lvl
            fl = eng._load_current_floor()
            if "pit" in fl.landmarks and fl.landmarks["pit"] != fl.landmarks["staircase"]:
                pit_lvl = lvl
                break
        assert pit_lvl is not None

        # 1. Climbing the rope returns right beside the circular pit rim and leaves the iron grate concealed.
        eng.player.dungeon_level = pit_lvl
        eng.player.in_a_pit = True
        eng.floor = eng._load_current_floor()
        rope_res = eng._finish(eng._exit_pit_now(auto=False, via_rope=True))
        app._consume_result(rope_res)

        assert not eng.player.in_a_pit
        assert eng.floor is not None and not eng.floor.is_pit
        pit_pos = eng.floor.landmarks["pit"]
        start_pos = eng.floor.landmarks["staircase"]
        rope_landed = (eng.player.x, eng.player.y)
        rope_dist = abs(rope_landed[0] - pit_pos[0]) + abs(rope_landed[1] - pit_pos[1])
        assert 1 <= rope_dist <= 4, f"Expected rope exit beside pit {pit_pos}, got {rope_landed} (dist={rope_dist})"
        assert rope_landed != pit_pos, "Rope climb should land beside the pit rim, not inside the pit tile"
        assert eng.floor.is_walkable(*rope_landed)
        grate_tag = f"level {pit_lvl} elevator grate revealed"
        assert grate_tag not in eng.player.discovered_interactives, "Rope climb must not reveal the concealed iron grate"

        # 2. Riding the rusted iron cage elevator emerges through the concealed iron floor grate in another wing.
        eng.player.in_a_pit = True
        eng.floor = eng._load_current_floor()
        res = eng._finish(eng._exit_pit_now(auto=False, via_rope=False))
        app._consume_result(res)

        assert not eng.player.in_a_pit
        assert eng.floor is not None and not eng.floor.is_pit
        landed = (eng.player.x, eng.player.y)
        grate_pos = eng.floor.landmarks.get("elevator_landing")
        assert grate_pos is not None and landed == grate_pos
        dist_to_pit = abs(landed[0] - pit_pos[0]) + abs(landed[1] - pit_pos[1])
        assert 5 <= dist_to_pit <= 20, f"Expected concealed iron grate 5-20 tiles from pit {pit_pos}, got {landed} (dist={dist_to_pit})"
        assert landed != pit_pos, "Elevator grate must not overlap the pit tile"
        assert landed != start_pos, "Elevator grate must not dump the player back at the level start!"
        assert eng.floor.is_walkable(*landed)
        assert landed not in eng.floor.guardians, "Concealed iron grate must never spawn under a guardian"
        assert grate_tag in eng.player.discovered_interactives, "Elevator ascent must permanently reveal the iron grate"
        assert any(isinstance(e, AudioEvent) and e.track_id == "elevator_hoist" for e in res.events)

        assert app._stairs_transition is not None
        assert app._stairs_transition["transition_kind"] == "elevator_ascend"
        app._stairs_transition["age"] = 0.85
        app.render_frame()
        # Clear transition and verify the revealed iron grate + hover tooltip render cleanly
        app._stairs_transition = None
        app.render_frame()
    finally:
        pygame.quit()


def test_wyrd_sight_scales_torchlight_and_fov() -> None:
    """Wyrd-Sight compresses Lv1 torchlight (~2.4-2.9) and expands with Level, WIS, INT, and active allies."""
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=42))
    eng.new_game(
        "Seer",
        stats={"strength": 10, "dexterity": 10, "constitution": 10, "intelligence": 8, "wisdom": 8, "charisma": 10},
        world_seed=42,
        skip_intro=True,
    )
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    assert eng.player is not None and eng.floor is not None
    p = eng.player

    # Stand in an open chamber so FOV expansion is unobstructed by tight corridor walls
    big_rm = max(eng.floor.rooms, key=lambda r: r.w * r.h)
    p.x, p.y = big_rm.center
    eng._update_fov()

    ws_low = p.wyrd_sight
    vis_low = len(eng.visible_tiles)
    assert 2.35 <= ws_low <= 2.90, f"Expected tight Lv1 low-ability Wyrd-Sight, got {ws_low}"

    # Advancing Level + WIS + INT significantly expands Wyrd-Sight and visible tile count
    p.level = 8
    p.wisdom = 16
    p.intelligence = 14
    eng._update_fov()
    ws_mid = p.wyrd_sight
    vis_mid = len(eng.visible_tiles)
    assert ws_mid > ws_low + 1.5
    assert vis_mid > vis_low

    # Recruited active allies boost Wyrd-Sight (+0.25 standard, +0.50 Vozzbozz), retreating allies do not
    p.sikira_ally = True
    assert p.wyrd_sight == round(min(6.25, ws_mid + 0.25), 2)
    p.allies["sikira"].retreating = True
    assert p.wyrd_sight == ws_mid
    p.allies["sikira"].retreating = False
    p.vozzbozz_ally = True
    assert p.wyrd_sight == round(min(6.25, ws_mid + 0.75), 2)

    # Biome gloom modifiers darken Deep Realms (-0.45) and Putrid Pits (-0.85), always clamped >= 2.15
    ws_catacombs = eng.effective_wyrd_sight(build_floor(data, level=1, world_seed=42))
    ws_deep = eng.effective_wyrd_sight(build_floor(data, level=12, world_seed=42))
    ws_pit = eng.effective_wyrd_sight(build_floor(data, level=1, world_seed=42, in_pit=True))
    assert ws_deep < ws_catacombs
    assert ws_pit < ws_deep
    assert ws_pit >= 2.15


def test_fallen_adventurer_journal_resets_across_runs_and_points_accurately() -> None:
    """Fallen Adventurer journals must never leak across runs and must report true compass direction to exit."""
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=17))

    # Run 1: exit is directly NORTH of the fallen adventurer
    eng.new_game("RunOne", world_seed=1001, skip_intro=True)
    assert eng.player is not None
    eng.player.in_town = False
    eng.player.dungeon_level = 1
    fl1 = eng._load_current_floor()
    fl1.landmarks["fallen_adventurer"] = (15, 22)
    fl1.landmarks["exit"] = (15, 4)
    eng.player.x, eng.player.y = 15, 22
    eng._prompt_fallen_adventurer("level 1 fallen adventurer")
    assert eng.current_prompt is not None
    read_opt1 = next(o for o in eng.current_prompt.options if o.key == "read")
    assert read_opt1.enabled is True
    assert "TORN JOURNAL:" not in eng.current_prompt.body
    eng.respond("read")
    assert eng.current_prompt is not None and "somewhere to the north" in eng.current_prompt.body

    # Run 2: new character/world where exit is in the SOUTHWEST corner!
    eng.new_game("RunTwo", world_seed=2002, skip_intro=True)
    assert eng.player is not None
    eng.player.in_town = False
    eng.player.dungeon_level = 1
    fl2 = eng._load_current_floor()
    fl2.landmarks["fallen_adventurer"] = (20, 8)
    fl2.landmarks["exit"] = (4, 24)
    eng.player.x, eng.player.y = 20, 8
    eng._prompt_fallen_adventurer("level 1 fallen adventurer")
    assert eng.current_prompt is not None
    read_opt2 = next(o for o in eng.current_prompt.options if o.key == "read")
    assert read_opt2.enabled is True, "Read the Torn Journal button must be active on a fresh run!"
    assert "TORN JOURNAL:" not in eng.current_prompt.body, "Stale journal from Run 1 must NOT leak into Run 2!"
    eng.respond("read")
    assert eng.current_prompt is not None and "somewhere to the southwest" in eng.current_prompt.body


def test_room_aware_and_fog_honest_navigation_prose() -> None:
    """Rooms report real perimeter archways (filtered by fog of war) and never call corners corridors; corridors report exact shape."""
    from sauengard.core.dungeon_gen import DungeonFloor, Room, describe_location

    data = load_game_data()
    # Build a clean 15x15 synthetic test floor:
    # - One 7x7 large room at (2..8, 2..8) with ONLY two real perimeter archways: North at (5, 1) and East at (9, 5)
    # - A corridor running East from (9, 5) -> (11, 5), bending South to (11, 8), branching West to (10, 7) dead end
    w, h = 15, 15
    grid = [["*" for _ in range(w)] for _ in range(h)]
    for ry in range(2, 9):
        for rx in range(2, 9):
            grid[ry][rx] = "."
    # North archway & dead-end alcove above it
    grid[1][5] = "."
    # East archway -> straight corridor (9,5), (10,5) -> bend (11,5) -> south (11,6), (11,7) T-junction -> (10,7) & (11,8)
    for cx, cy in ((9, 5), (10, 5), (11, 5), (11, 6), (11, 7), (10, 7), (11, 8)):
        grid[cy][cx] = "."
    # Crossroads at (11, 7) if we also open (12, 7)
    grid[7][12] = "."

    room = Room(room_id=1, x=2, y=2, w=7, h=7, stock_type="empty")
    fl = DungeonFloor(
        level=1,
        biome_id="catacombs",
        name="The Fieldenberg Catacombs",
        casual_name="Catacombs",
        intro="",
        width=w,
        height=h,
        grid=grid,
        rooms=[room],
    )

    # 1. Inside the room — center, wall, AND corner all describe the room + ONLY real archways (North & East)!
    for rx, ry in ((5, 5), (2, 5), (2, 8)):
        txt = describe_location(data, fl, rx, ry)
        assert "corridor" not in txt.lower(), f"Room tile ({rx},{ry}) falsely called a corridor: {txt}"
        assert "Passages:" not in txt
        assert "Archways lead out to the North and East." in txt, f"Unexpected room prose at ({rx},{ry}): {txt}"
        assert "South" not in txt and "West" not in txt

    # 2. Fog-of-war honesty (2A): standing in the SW corner with only local tiles seen must NOT spoil North or East archways!
    sw_known = {(tx, ty) for tx in range(2, 5) for ty in range(6, 9)}
    txt_dark = describe_location(data, fl, 2, 8, known_tiles=sw_known)
    assert "recede into gloom" in txt_dark
    assert "North" not in txt_dark and "East" not in txt_dark

    # Reveal only the North archway threshold -> lists North while noting far walls fade into darkness (doesn't spoil East!)
    north_known = sw_known | {(5, 2)}
    txt_partial = describe_location(data, fl, 2, 8, known_tiles=north_known)
    assert "An archway opens to the North; the far walls fade into darkness." in txt_partial
    assert "East" not in txt_partial

    # Reveal both North & East thresholds -> lists both cleanly with no unseen hint
    both_known = north_known | {(8, 5)}
    txt_full = describe_location(data, fl, 2, 8, known_tiles=both_known)
    assert "Archways lead out to the North and East." in txt_full
    assert "darkness" not in txt_full and "shadows" not in txt_full

    # 3. Corridors report exact geometry cleanly
    assert "The only passage leads South." in describe_location(data, fl, 5, 1)  # dead end
    assert "The passage runs East and West." in describe_location(data, fl, 10, 5)  # straight corridor
    assert "The passage bends South and West." in describe_location(data, fl, 11, 5)  # bend
    assert "A four-way crossroads branches North, South, East, and West." in describe_location(data, fl, 11, 7)
    # Close east arm to verify 3-way T-junction
    fl.grid[7][12] = "*"
    assert "A shadowed junction branches North, South, and West." in describe_location(data, fl, 11, 7)


def test_two_band_claustrophobic_torch_and_satchel_tooltips(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify tight torch_radius (~2.1->3.2), wider Wyrd-Sight threat fringe, and clean Satchel hover tooltips."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.core.models import Item
    from sauengard.gfx.app import SauengardApp

    app = SauengardApp(width=1280, height=760)
    try:
        app.splash_active = False
        app._consume_result(app.engine.new_game("TorchDelver", world_seed=42, skip_intro=True))
        app._consume_result(app.engine.town_action("dungeon"))
        while app.engine.mode == GameMode.CUTSCENE:
            app._consume_result(app.engine.dismiss_cutscene())
        p = app.engine.player
        fl = app.engine.floor
        assert p is not None and fl is not None

        # 1. Lv1 torch pool stays tight (~2.0-2.2) while late-game + allies stays claustrophobic (<= 3.20)
        tr_lv1 = app.engine.effective_torch_radius(fl)
        assert 1.90 <= tr_lv1 <= 2.30, f"Expected tight Lv1 torch radius, got {tr_lv1}"
        ws_lv1 = app.engine.effective_wyrd_sight(fl)
        assert max(3.65, ws_lv1 + 0.65) > tr_lv1 + 1.2

        # 2. Floor Satchel hover tooltip & explicit-click-only rule (walking onto a satchel NEVER auto-opens it!)
        mace = Item.from_catalog(app.engine.data, "IronMace")
        app.engine.drop_items_to_floor_satchel([mace], open_tray=False)
        sat_pos = next(iter(app.engine.floor_satchels_on_floor().keys()))
        # Step away to an adjacent walkable tile and walk back onto the satchel -> MUST NOT auto-open!
        adj_tile = next(
            (sat_pos[0] + dx, sat_pos[1] + dy)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
            if fl.is_walkable(sat_pos[0] + dx, sat_pos[1] + dy)
        )
        app.engine.player.x, app.engine.player.y = adj_tile
        app.engine.pending_satchel_open = None
        app.engine.step_to_tile(sat_pos[0], sat_pos[1])
        app._sync_inventory_overlay()
        assert app.engine.pending_satchel_open is None and not app.inventory_ui.is_open

        # Explicit left-click on the floor drop picks it STRAIGHT UP into Pack (zero Satchel modal!)
        hsx, hsy = app.renderer.tile_to_screen(app.viewport, sat_pos[0], sat_pos[1])
        sat_click_pos = (hsx + app.renderer.ts // 2, hsy + app.renderer.ts // 2)
        pygame.mouse.set_pos(sat_click_pos)
        app.render_frame()
        app._handle_left_click(sat_click_pos)
        assert not app.inventory_ui.is_open
        assert app.engine.floor_satchels_on_floor() == {}
        assert any(e.item.id == "IronMace" for e in p.pack_grid.entries)

        # Dragging an item OUTSIDE the inventory panel in the dungeon drops it right onto the dungeon floor!
        app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, mod=0, unicode="i"))
        app.inventory_ui._compute_layout(app.viewport, app.engine)
        mace_entry = next(e for e in p.pack_grid.entries if e.item.id == "IronMace")
        mx = app.inventory_ui.pack_grid_rect.x + mace_entry.gx * app.inventory_ui.pack_cell_px + app.inventory_ui.pack_cell_px // 2
        my = app.inventory_ui.pack_grid_rect.y + mace_entry.gy * app.inventory_ui.pack_cell_px + app.inventory_ui.pack_cell_px // 2
        app.inventory_ui.handle_left_down((mx, my), app.engine)
        assert app.inventory_ui.held is not None and app.inventory_ui.held.item.id == "IronMace"
        outside_pt = (max(4, app.inventory_ui.panel_rect.left - 30), app.inventory_ui.panel_rect.centery)
        app.inventory_ui.handle_mouse_motion(outside_pt)
        app.render_frame()
        app.inventory_ui.handle_left_up(outside_pt, app.engine)
        assert app.inventory_ui.held is None
        assert len(app.engine.floor_satchels_on_floor()) == 1
        app.inventory_ui.close(app.engine)
    finally:
        pygame.quit()


def test_level1_telengard_ironstone_brown_homage_exclusive_to_depth_1(monkeypatch) -> None:
    """Depth 1 Catacombs renders warm Ironstone/Terracotta-Brown masonry (Telengard homage) while Depth 2 stays cold slate."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.gfx.assets import AssetManager

    pygame.init()
    pygame.display.set_mode((128, 128))
    try:
        data = load_game_data()
        assets = AssetManager(data)

        def mean_rgb(surf: pygame.Surface) -> tuple[float, float, float]:
            w, h = surf.get_size()
            sr = sg = sb = cnt = 0
            for y in range(0, h, 2):
                for x in range(0, w, 2):
                    c = surf.get_at((x, y))
                    sr += c.r
                    sg += c.g
                    sb += c.b
                    cnt += 1
            return sr / cnt, sg / cnt, sb / cnt

        # Depth 1 Telengard Ironstone variant (Option C) -> unmistakably warm brown (R >> B)
        l1_floor = assets.get_floor_tile("catacombs", tx=0, ty=0, style_variant="telengard_l1")
        l1_wall = assets.get_wall_tile("catacombs", has_floor_below=True, tx=0, ty=0, style_variant="telengard_l1")
        r1f, g1f, b1f = mean_rgb(l1_floor)
        r1w, g1w, b1w = mean_rgb(l1_wall)
        assert r1f > b1f + 14.0, f"Expected warm brown Depth 1 floor, got RGB=({r1f:.1f},{g1f:.1f},{b1f:.1f})"
        assert r1w > b1w + 16.0, f"Expected warm brown Depth 1 wall, got RGB=({r1w:.1f},{g1w:.1f},{b1w:.1f})"

        # Depths 2-5 standard Catacombs -> cool neutral tomb-slate (R ≈ B)
        l2_floor = assets.get_floor_tile("catacombs", tx=0, ty=0)
        l2_wall = assets.get_wall_tile("catacombs", has_floor_below=True, tx=0, ty=0)
        r2f, g2f, b2f = mean_rgb(l2_floor)
        r2w, g2w, b2w = mean_rgb(l2_wall)
        assert abs(r2f - b2f) <= 6.0, f"Expected cool grey Depth 2-5 floor, got RGB=({r2f:.1f},{g2f:.1f},{b2f:.1f})"
        assert abs(r2w - b2w) <= 6.0, f"Expected cool grey Depth 2-5 wall, got RGB=({r2w:.1f},{g2w:.1f},{b2w:.1f})"
    finally:
        pygame.quit()


def test_exit_guardian_chest_drops_beside_stairs_never_covering_exit() -> None:
    """Defeating the floor Exit Guardian must drop any spoils/hoard chest on an adjacent bare tile—never over the stairs."""
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=77))
    engine.new_game("StairClear", world_seed=77, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.floor is not None and engine.player is not None
    # Mark Level 1 Deaf One seen so exit prompts descent directly after clearing exit guardian
    engine.player.discovered_interactives.append("deaf_one_1")

    exit_pos = engine.floor.landmarks["exit"]
    # Place hero on a walkable tile adjacent to exit stairs
    adj_tile = None
    for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)):
        cand = (exit_pos[0] + dx, exit_pos[1] + dy)
        if engine.floor.is_walkable(cand[0], cand[1]):
            adj_tile = cand
            break
    assert adj_tile is not None
    engine.player.x, engine.player.y = adj_tile

    # Drop a spoils chest at the exit guardian's tile (exit_pos)
    placed = engine._drop_hoard_chest(
        engine.floor.floor_key,
        exit_pos,
        "Among the fallen foe's spoils you spot a battered treasure chest!",
    )
    assert placed != exit_pos, "Dropped chest must never cover the exit stairs tile!"
    assert placed != adj_tile, "Dropped chest must not land directly under the hero's feet!"
    assert engine.floor.is_walkable(placed[0], placed[1])
    assert exit_pos not in engine.dropped_chests_on_floor()
    assert placed in engine.dropped_chests_on_floor()

    # Stepping directly onto the unsealed exit stairs opens descent on the very first step (no stepping away and back!)
    engine.player.discovered_interactives.append(f"level {engine.floor.level} exit guardian")
    res = engine.step_to_tile(exit_pos[0], exit_pos[1])
    assert res.mode == GameMode.PROMPT and res.prompt is not None
    assert res.prompt.kind == "exit_descend"

