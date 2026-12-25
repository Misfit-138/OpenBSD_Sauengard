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

    for lvl in range(1, 21):
        floor = build_floor(data, lvl, seed, in_pit=False)
        assert "staircase" in floor.landmarks
        sx, sy = floor.landmarks["staircase"]
        assert floor.is_walkable(sx, sy), f"Level {lvl} staircase blocked"

        if lvl == 1:
            assert floor.handcrafted is True
            assert (floor.width, floor.height) == (20, 20)
            assert floor.landmarks["staircase"] == (6, 18)
            assert floor.landmarks["exit"] == (10, 0)
        elif lvl == 20:
            assert floor.handcrafted is True
            assert "wicked_queen" in floor.landmarks
            assert verify_connectivity(floor, floor.landmarks["staircase"], floor.landmarks["wicked_queen"])
        else:
            assert floor.handcrafted is False
            assert floor.width >= 32 and floor.height >= 32
            assert "exit" in floor.landmarks
            assert verify_connectivity(floor, floor.landmarks["staircase"], floor.landmarks["exit"]), (
                f"Level {lvl} staircase cannot reach exit!"
            )

            # Separate Pit sub-area on Levels 2-19 must also connect pit_landing -> elevator
            pit = build_floor(data, lvl, seed, in_pit=True)
            assert pit.is_pit is True
            assert verify_connectivity(pit, pit.landmarks["pit_landing"], pit.landmarks["elevator"])


def test_strictly_4way_movement_and_astar_and_fov() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=99))
    engine.new_game("Telengard", world_seed=99, skip_intro=True)
    engine.enter_dungeon()
    assert engine.mode == GameMode.CUTSCENE
    engine.dismiss_cutscene()
    assert engine.mode == GameMode.EXPLORING
    assert engine.floor is not None

    # Diagonals must be rejected cleanly
    x0, y0 = engine.player.x, engine.player.y
    res = engine.move("ne")
    assert (engine.player.x, engine.player.y) == (x0, y0)
    assert any("4-way" in getattr(e, "text", "") for e in res.events)

    # 4-way A* path from Level 1 staircase to exit must only take Manhattan step=1 moves
    path = find_path_4way(engine.floor, engine.floor.landmarks["staircase"], engine.floor.landmarks["exit"])
    assert len(path) > 10
    prev = engine.floor.landmarks["staircase"]
    for step in path:
        assert abs(step[0] - prev[0]) + abs(step[1] - prev[1]) == 1
        assert engine.floor.is_walkable(step[0], step[1])
        prev = step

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

    # No guardian should sit right next to Deaf One at (7, 14)
    for gx, gy in engine.floor.guardians:
        assert abs(gx - 7) + abs(gy - 14) > 1

    # Stepping onto (7, 14) from (7, 15) immediately opens Deaf One cutscene with full verbatim dialogue
    engine.player.x, engine.player.y = 7, 15
    res = engine.move("north")
    assert res.mode == GameMode.CUTSCENE
    assert res.cutscene is not None
    assert "Though hearing, I hear in vain" in res.cutscene.body
    assert "ontological, or epistemological" in res.cutscene.body
    assert "Jules" in res.cutscene.body
