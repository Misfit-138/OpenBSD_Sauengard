"""Tests for Atmospheric & Endearing Craft Polish Waves 1-4."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode, StepResult
from sauengard.gfx.app import SauengardApp


def _make_app(tmp_path: Path, seed: int = 2026) -> tuple[GameEngine, SauengardApp]:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=seed), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)
    engine.new_game("Aldric")
    assert engine.player is not None
    engine.mode = GameMode.TOWN
    engine.player.in_town = True
    app._last_seen_hero_level = (engine.player.name, engine.player.level)
    return engine, app


def test_wave1_fieldenberg_bootprints_forge_sparks_well_and_breath(tmp_path: Path) -> None:
    engine, app = _make_app(tmp_path)
    try:
        tr = app.town_renderer
        town = engine.town
        p = engine.player
        assert p is not None

        # Find two adjacent walkable snowy-grass tiles (not cobble '.'/'s' and not forest '#')
        grass_pair: tuple[tuple[int, int], tuple[int, int]] | None = None
        for ty in range(2, town.height - 2):
            for tx in range(2, town.width - 2):
                if (
                    town.terrain_at(tx, ty) not in (".", "s", "#")
                    and town.terrain_at(tx + 1, ty) not in (".", "s", "#")
                    and town.is_walkable(tx, ty)
                    and town.is_walkable(tx + 1, ty)
                ):
                    grass_pair = ((tx, ty), (tx + 1, ty))
                    break
            if grass_pair is not None:
                break
        assert grass_pair is not None, "Expected walkable snowy-grass tiles in Fieldenberg"

        p.town_x, p.town_y = grass_pair[0]
        tr.snap_to_player(engine)
        tr._bootprints.clear()

        # Step onto adjacent grass tile -> records a snowy-grass bootprint
        p.town_x, p.town_y = grass_pair[1]
        tr.update(engine, 0.12)
        assert len(tr._bootprints) >= 1, "Walking across snowy grass must leave a fading bootprint"

        # Spawn audio-synced forge sparks at Lucino's blacksmith and advance them
        b_forge = next(b for b in town.buildings if b.action == "blacksmith")
        tr._spawn_forge_sparks(b_forge)
        assert len(tr._forge_sparks) >= 5
        tr.update(engine, 0.25)

        # Render Fieldenberg across multiple time phases (breath plumes, well ripples, bootprints, forge sparks)
        vp = pygame.Rect(0, 0, 860, 620)
        surf = pygame.Surface(vp.size)
        for t in (0.4, 1.5, 2.8, 4.1):
            tr._time = t
            tr.draw(surf, vp, engine)

        # Bootprints and forge sparks expire cleanly over time
        for _ in range(30):
            tr.update(engine, 0.30)
        assert len(tr._bootprints) == 0
        assert len(tr._forge_sparks) == 0
    finally:
        pygame.quit()


def test_wave2_dungeon_props_dry_fountain_shattered_altar_and_exit_unseal(tmp_path: Path) -> None:
    engine, app = _make_app(tmp_path)
    try:
        p = engine.player
        assert p is not None
        p.in_town = False
        p.dungeon_level = 1
        p.in_a_pit = False
        engine.mode = GameMode.EXPLORING
        floor = engine._load_current_floor(update_fov=True)
        dr = app.renderer

        ox, oy = 10, 10
        for yy in range(oy, oy + 7):
            for xx in range(ox, ox + 9):
                floor.grid[yy][xx] = "."
        p.x, p.y = ox + 4, oy + 3
        floor.landmarks.clear()
        floor.guardians.clear()
        p.discovered_interactives.clear()

        floor.landmarks["fountain"] = (ox + 2, oy + 2)
        floor.landmarks["altar"] = (ox + 4, oy + 2)
        floor.landmarks["black_mirror"] = (ox + 5, oy + 2)
        floor.landmarks["scrying_obelisk"] = (ox + 6, oy + 2)
        floor.landmarks["runic_forge"] = (ox + 7, oy + 2)
        floor.landmarks["exit"] = (ox + 4, oy + 5)

        engine.visible_tiles = {(xx, yy) for yy in range(oy - 1, oy + 8) for xx in range(ox - 1, ox + 10)}
        engine.explored_set().update(engine.visible_tiles)
        engine.is_tile_identified = lambda _x, _y: True  # type: ignore[method-assign]
        dr.snap_to_player(engine)

        vp = pygame.Rect(0, 0, 640, 440)
        active_surf = pygame.Surface(vp.size)
        dr._time = 0.45
        dr.draw(active_surf, vp, engine)

        # Mark fountain dry + altar demolished -> dry fountain and shattered rubble must visibly differ
        p.discovered_interactives.extend(["level 1 fountain", "level 1 altar", "level 1 exit guardian"])
        dry_surf = pygame.Surface(vp.size)
        dr.draw(
            dry_surf,
            vp,
            engine,
            exit_unseal_fx={"tile": (ox + 4, oy + 5), "floor_key": floor.floor_key, "age": 0.35, "duration": 1.10},
        )

        # Sample pixels at fountain tile and shattered altar tile to confirm visual change
        fx, fy = dr.tile_to_screen(vp, ox + 2, oy + 2)
        ax, ay = dr.tile_to_screen(vp, ox + 4, oy + 2)
        fountain_diff = sum(
            1
            for dy in range(8, dr.ts - 8, 4)
            for dx in range(8, dr.ts - 8, 4)
            if active_surf.get_at((fx + dx, fy + dy)) != dry_surf.get_at((fx + dx, fy + dy))
        )
        altar_diff = sum(
            1
            for dy in range(8, dr.ts - 8, 4)
            for dx in range(8, dr.ts - 8, 4)
            if active_surf.get_at((ax + dx, ay + dy)) != dry_surf.get_at((ax + dx, ay + dy))
        )
        assert fountain_diff > 10, "Dry fountain must visibly differ from active shimmering fountain"
        assert altar_diff > 10, "Shattered altar rubble must visibly differ from intact altar"

        # Verify engine -> app exit unseal trigger wiring
        engine.pending_exit_unseal_fx = {"tile": (ox + 4, oy + 5), "floor_key": floor.floor_key}
        app._consume_result(StepResult(mode=engine.mode, events=[]))
        assert engine.pending_exit_unseal_fx is None
        assert app._exit_unseal_fx is not None
        assert tuple(app._exit_unseal_fx["tile"]) == (ox + 4, oy + 5)
        app.update(1.25)
        assert app._exit_unseal_fx is None, "Exit unseal FX must expire cleanly after its duration"
    finally:
        pygame.quit()


def test_wave3_potion_shimmer_level_up_column_and_low_hp_pulse(tmp_path: Path) -> None:
    engine, app = _make_app(tmp_path)
    try:
        p = engine.player
        assert p is not None
        p.in_town = False
        p.dungeon_level = 1
        engine.mode = GameMode.EXPLORING
        engine._load_current_floor(update_fov=True)
        app.renderer.snap_to_player(engine)

        # Belt consumables trigger distinct hero shimmer FX
        p.potions_of_healing = 2
        p.potions_of_strength = 2
        p.antidotes = 2
        p.elixirs = 2
        p.hit_points = max(1, p.maximum_hit_points - 10)
        p.dot_turns = 5
        p.poisoned = True
        p.poisoned_turns = 0
        p.necrotic = True
        p.necrotic_turns = 0

        for key, expected_kind in (
            ("h", "potion_heal"),
            ("g", "potion_strength"),
            ("v", "potion_antidote"),
            ("c", "potion_elixir"),
        ):
            res = engine.use_consumable(key)
            app._consume_result(res)
            assert app._hero_aura_fx is not None
            assert app._hero_aura_fx["kind"] == expected_kind
            app.render_frame()
            app.update(1.0)
            assert app._hero_aura_fx is None

        # Level-up automatically triggers regal antique-gold light column (and resists potion overwrite)
        p.level += 1
        app._consume_result(StepResult(mode=engine.mode, events=[]))
        assert app._hero_aura_fx is not None
        assert app._hero_aura_fx["kind"] == "level_up"
        # Render in both Dungeon and Town with level-up column active
        app.render_frame()
        p.in_town = True
        engine.mode = GameMode.TOWN
        app.render_frame()

        # Low-HP crimson edge pulse renders cleanly at <= 25% HP and stays off when healthy
        p.in_town = False
        engine.mode = GameMode.EXPLORING
        vp = pygame.Rect(0, 0, 640, 440)
        healthy_s = pygame.Surface(vp.size)
        low_s = pygame.Surface(vp.size)
        p.hit_points = p.maximum_hit_points
        app.renderer._time = 0.8
        app.renderer.draw(healthy_s, vp, engine)
        p.hit_points = max(1, int(p.maximum_hit_points * 0.15))
        app.renderer.draw(low_s, vp, engine)
        # Edge pixel should carry more red channel when critically wounded
        edge_h = healthy_s.get_at((4, 4))
        edge_l = low_s.get_at((4, 4))
        assert edge_l.r >= edge_h.r
    finally:
        pygame.quit()


def test_wave4_all_biome_atmospheres_render_cleanly_across_time(tmp_path: Path) -> None:
    engine, app = _make_app(tmp_path)
    try:
        p = engine.player
        assert p is not None
        p.in_town = False
        engine.mode = GameMode.EXPLORING
        dr = app.renderer
        vp = pygame.Rect(0, 0, 640, 440)
        surf = pygame.Surface(vp.size)

        # Exercise every biome: Catacombs (1), Dwarf Tunnels (7), Deep Realms (12),
        # Granite Sanctums (17), Long Hallway (20), and Pit (level 3 in_pit=True)
        for lvl, in_pit in ((1, False), (7, False), (12, False), (17, False), (20, False), (3, True)):
            p.dungeon_level = lvl
            p.in_a_pit = in_pit
            engine._load_current_floor(update_fov=True)
            dr.snap_to_player(engine)
            for t in (0.0, 1.35, 3.10, 5.75, 9.40):
                dr._time = t
                dr.draw(surf, vp, engine)
    finally:
        pygame.quit()


def test_town_continuous_weathered_ground_canvas(tmp_path: Path) -> None:
    engine, app = _make_app(tmp_path)
    try:
        tr = app.town_renderer
        town = engine.town

        # Seamless tile lookup must not apply asymmetric 1-in-4 flips across adjacent tiles
        t00 = app.assets.get_town_tile("tile_grass", tx=0, ty=0)
        t10 = app.assets.get_town_tile("tile_grass", tx=1, ty=0)
        assert t00 is t10

        # Pre-baked continuous ground canvas is built once and cached across subsequent draws
        c1 = tr._get_ground_canvas(town)
        c2 = tr._get_ground_canvas(town)
        assert c1 is c2
        assert c1.get_size() == (town.width * tr.ts, town.height * tr.ts)

        # Verify feathered forest shade transitions smoothly rather than snapping across a single pixel grid line
        border_sample = None
        for ty in range(1, town.height - 1):
            for tx in range(1, town.width - 1):
                if town.terrain_at(tx, ty) == "#" and town.terrain_at(tx, ty - 1) not in ("#", ".", "s"):
                    border_sample = (tx, ty)
                    break
            if border_sample is not None:
                break
        assert border_sample is not None
        bx, by = border_sample
        px = bx * tr.ts + tr.ts // 2
        seam_y = by * tr.ts
        c_above = c1.get_at((px, seam_y - 1))
        c_below = c1.get_at((px, seam_y + 1))
        lum_diff = abs((c_above.r + c_above.g + c_above.b) - (c_below.r + c_below.g + c_below.b))
        assert lum_diff < 45, f"Expected feathered treeline shadow across tile seam, got luminance jump {lum_diff}"
    finally:
        pygame.quit()


def test_ambient_dungeon_rats_and_pit_bats_assets_and_biome_spawns(tmp_path: Path) -> None:
    engine, app = _make_app(tmp_path)
    try:
        assets = app.assets
        # Verify all 8-directional rat stride frames + cache identity
        for d in ("s", "se", "e", "ne", "n", "sw", "w", "nw"):
            f1 = assets.get_dungeon_rat_frames(d)
            f2 = assets.get_dungeon_rat_frames(d)
            assert len(f1) == 2
            assert f1[0] is f2[0] and f1[1] is f2[1]
            assert f1[0].get_width() >= 8 and f1[0].get_height() >= 8
        # Western directions mirror their eastern pair cleanly
        assert assets.get_dungeon_rat_frames("w")[0] is assets.get_dungeon_rat_frames("e", flip_x=True)[0]
        assert assets.get_dungeon_rat_frames("sw")[0] is assets.get_dungeon_rat_frames("se", flip_x=True)[0]
        assert assets.get_dungeon_rat_frames("nw")[0] is assets.get_dungeon_rat_frames("ne", flip_x=True)[0]

        # Verify 3-frame Pit cave bat assets + cache identity
        b_l = assets.get_dungeon_bat_frames(flip_x=False)
        b_r = assets.get_dungeon_bat_frames(flip_x=True)
        assert len(b_l) == 3 and len(b_r) == 3
        assert b_l[0] is assets.get_dungeon_bat_frames(flip_x=False)[0]
        assert b_l[0] is not b_r[0]

        p = engine.player
        assert p is not None
        p.in_town = False
        engine.mode = GameMode.EXPLORING
        dr = app.renderer

        # 1. Putrid Pit -> 3-4 sparse rats + Pit-only overhead bat on timer
        p.dungeon_level = 3
        p.in_a_pit = True
        engine._load_current_floor(update_fov=True)
        dr.snap_to_player(engine)
        assert 3 <= len(dr._dungeon_rats) <= 4
        assert dr._bat_spawn_timer > 0.0
        for r in dr._dungeon_rats:
            assert dr._rat_pos_walkable(engine.floor, r["x"], r["y"])
        # Advance timer so 1 rare Pit bat swoops and queues whisper-quiet bat_flap
        dr._bat_spawn_timer = 0.05
        dr.update(engine, 0.10)
        assert len(dr._dungeon_bats) == 1
        cues = dr.pop_ambient_sfx()
        bat_cues = [vol for tid, vol in cues if tid == "bat_flap"]
        assert len(bat_cues) == 1 and 0.0 < bat_cues[0] <= 0.10

        # 2. Upper Dungeons (Depths 1-10: Catacombs & Dwarven Tunnels) -> 2-3 sparse rats, ZERO bats
        for lvl in (1, 7):
            p.dungeon_level = lvl
            p.in_a_pit = False
            engine._load_current_floor(update_fov=True)
            dr.snap_to_player(engine)
            assert 2 <= len(dr._dungeon_rats) <= 3
            assert dr._dungeon_bats == []
            for _ in range(40):
                dr.update(engine, 0.10)
            assert dr._dungeon_bats == []
            assert all(tid != "bat_flap" for tid, _ in dr.pop_ambient_sfx())

        # 3. Deep Realms / Granite Sanctums (Depths 11+) -> ZERO rats, ZERO bats
        for lvl in (12, 17):
            p.dungeon_level = lvl
            p.in_a_pit = False
            engine._load_current_floor(update_fov=True)
            dr.snap_to_player(engine)
            assert dr._dungeon_rats == []
            assert dr._dungeon_bats == []
    finally:
        pygame.quit()


def test_ambient_rat_startle_flee_walkable_and_whisper_sfx(tmp_path: Path) -> None:
    engine, app = _make_app(tmp_path)
    try:
        p = engine.player
        assert p is not None
        p.in_town = False
        p.dungeon_level = 3
        p.in_a_pit = True
        engine.mode = GameMode.EXPLORING
        engine._load_current_floor(update_fov=True)
        dr = app.renderer
        dr.snap_to_player(engine)
        assert engine.floor is not None

        # Place first rat on a visible walkable tile right near the hero (within 2.35 tiles)
        near_tile = None
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                if dx == 0 and dy == 0:
                    continue
                if (dx * dx + dy * dy) > 4:
                    continue
                tx, ty = p.x + dx, p.y + dy
                if (tx, ty) in engine.visible_tiles and dr._rat_pos_walkable(engine.floor, tx + 0.5, ty + 0.5):
                    # Ensure at least one walkable escape step exists
                    if any(
                        dr._rat_pos_walkable(engine.floor, tx + 0.5 + ox * 0.55, ty + 0.5 + oy * 0.55)
                        for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                    ):
                        near_tile = (tx, ty)
                        break
            if near_tile is not None:
                break
        assert near_tile is not None

        rat = dr._dungeon_rats[0]
        rat["x"] = near_tile[0] + 0.5
        rat["y"] = near_tile[1] + 0.5
        rat["state"] = "idle"
        rat["timer"] = 5.0
        dr._bat_spawn_timer = 0.05

        # Tick 1: startled into brief alert twitch
        dr.update(engine, 0.08)
        assert rat["state"] == "alert"

        # Advance past 0.32s alert window -> bolts away + queues whisper-quiet rat_scurry
        cues: list[tuple[str, float]] = []
        for _ in range(12):
            dr.update(engine, 0.08)
            cues.extend(dr.pop_ambient_sfx())
            for r in dr._dungeon_rats:
                assert dr._rat_pos_walkable(engine.floor, r["x"], r["y"])

        rat_cues = [vol for tid, vol in cues if tid == "rat_scurry"]
        assert len(rat_cues) == 1, f"Expected single cooldown-gated rat_scurry cue, got {cues}"
        assert 0.0 < rat_cues[0] <= 0.12

        # Render frame with live rats + Pit overhead bat
        vp = pygame.Rect(0, 0, 640, 440)
        surf = pygame.Surface(vp.size)
        dr.draw(surf, vp, engine)
    finally:
        pygame.quit()


def test_grandiose_boss_lairs_north_south_and_f9_warps(tmp_path: Path) -> None:
    engine, app = _make_app(tmp_path)
    try:
        assets = app.assets
        for pkey in (
            "lair_bone_throne",
            "lair_obsidian_pillar",
            "lair_fire_brazier",
            "lair_tuning_monolith",
            "lair_wyrd_pylon",
            "lair_cyclotrode_arch",
        ):
            s = assets.get_lair_prop(pkey)
            assert s is assets.get_lair_prop(pkey)
            assert s.get_width() >= 24 and s.get_height() >= 32
        skels = assets.get_crawling_skeleton_frames()
        assert len(skels) == 3 and skels[0] is assets.get_crawling_skeleton_frames()[0]

        vp = pygame.Rect(0, 0, 860, 650)
        surf = pygame.Surface(vp.size)
        dr = app.renderer
        assert engine.player is not None
        engine.player.is_playtest = True

        # 1. F9 Queen's Hallway -> South staircase of 5-wide Long Hallway, abreast allies, fleeing triad
        app._consume_result(engine.playtest_action("warp_lair", "queen_hallway"))
        dr.snap_to_player(engine)
        assert engine.floor is not None and engine.floor.level == 20 and engine.floor.handcrafted
        assert (engine.player.x, engine.player.y) == (9, 32)
        assert len(dr._hallway_refugees) >= 1
        # Verify 5-wide abreast formation puts allies to left & right of hero
        ally_targets = dr._compute_ally_targets(engine, None)
        xs = {pos[0] for pos in ally_targets.values()}
        assert any(x < engine.player.x for x in xs) and any(x > engine.player.x for x in xs)
        for _ in range(10):
            dr.update(engine, 0.10)
        dr.draw(surf, vp, engine)

        # 2. F9 Deaf One's Rotunda (Depth 25 Handcrafted Option 1B) -> panoramic rotunda + TheDeafOne exit_guardian
        app._consume_result(engine.playtest_action("warp_lair", "deaf_sanctum"))
        dr.snap_to_player(engine)
        assert engine.floor is not None and engine.floor.level == 25 and engine.floor.handcrafted
        assert engine.floor.landmark_monsters.get("exit_guardian") == "TheDeafOne"
        assert (9, 6) in engine.visible_tiles
        dr.draw(surf, vp, engine)

        # 3. F9 Crimson Sanctum (Depth 26 Dedicated Sanctum) -> CrimsonGhost anchored on focal tile before Rift Arch
        app._consume_result(engine.playtest_action("warp_lair", "crimson_sanctum"))
        dr.snap_to_player(engine)
        assert engine.floor is not None and engine.floor.level == 26 and engine.floor.handcrafted
        assert (9, 6) in engine.floor.guardians
        assert engine.floor.guardians[(9, 6)]["monster_id"] == "CrimsonGhost"
        assert (9, 6) in engine.visible_tiles
        dr.draw(surf, vp, engine)
    finally:
        pygame.quit()


def test_queen_portrait_confrontation_grounded_victory_and_prop_collision(tmp_path: Path) -> None:
    """Commit 2 regression guard:
    - Queen Jannbrielle portrait loads cleanly via manifest
    - queen_confrontation queues all 7 portrait-cycling beats & launches boss combat after final beat
    - Grounded victory_salute (hero/allies) and victory_bow (Vozzbozz) render cleanly without hopping
    - Boss lair blocked_tiles prevent walking into freestanding braziers/monoliths/pylons/throne while keeping all 5 hallway lanes open
    """
    engine, app = _make_app(tmp_path)
    try:
        assets = app.assets
        qport = assets.get_artwork("portrait.queen_jannbrielle", 320, 420)
        assert qport is not None and qport.get_width() >= 100 and qport.get_height() >= 120

        assert engine.player is not None
        engine.player.is_playtest = True

        # 1. Verify zero-clipping blocked_tiles on Depths 20, 25, 26 & open 5-wide Long Hallway
        app._consume_result(engine.playtest_action("warp_lair", "queen_hallway"))
        fl20 = engine.floor
        assert fl20 is not None and not fl20.is_walkable(9, 4) and not fl20.is_walkable(5, 7) and not fl20.is_walkable(13, 7)
        for hx in range(7, 12):
            for hy in range(13, 33):
                assert fl20.is_walkable(hx, hy), f"Long Hallway lane {(hx, hy)} should be unobstructed"

        app._consume_result(engine.playtest_action("warp_lair", "deaf_sanctum"))
        assert engine.floor is not None and not engine.floor.is_walkable(4, 5) and not engine.floor.is_walkable(14, 10)
        for hx in range(7, 12):
            assert engine.floor.is_walkable(hx, 15)

        app._consume_result(engine.playtest_action("warp_lair", "crimson_sanctum"))
        assert engine.floor is not None and not engine.floor.is_walkable(4, 4) and not engine.floor.is_walkable(15, 7)

        # 2. Verify multi-beat portrait confrontation cycles Queen/Vozzbozz/Si'Kira/Tor'Bron/Magnus portraits
        app._consume_result(engine.playtest_action("warp_lair", "queen_hallway"))
        engine._queue_cutscene("queen_confrontation", after=lambda: engine._start_encounter("queen"))
        res = engine._finish([])
        app._consume_result(res)
        seen_portraits: list[str] = []
        for _ in range(12):
            if engine.current_cutscene is None:
                break
            seen_portraits.append(engine.current_cutscene.portrait)
            app.render_frame()
            app._consume_result(engine.dismiss_cutscene())
        assert seen_portraits == [
            "portrait.queen_jannbrielle",
            "portrait.vozzbozz",
            "portrait.sikira",
            "portrait.torbron",
            "portrait.magnus",
            "portrait.queen_jannbrielle",
            "portrait.vozzbozz",
        ]
        assert engine.active_monster is not None and engine.active_monster.boss_kind == "queen"

        # 3. Verify grounded victory_salute & victory_bow poses render cleanly during Queen Demise Act IV
        p_salute = assets.get_player_sprite(engine.player, direction="n", combat_pose="victory_salute")
        assert p_salute.get_width() > 0 and p_salute.get_height() > 0
        for aid, pose in (("torbron", "victory_salute"), ("magnus", "victory_salute"), ("sikira", "victory_salute"), ("vozzbozz", "victory_bow")):
            aspr = assets.get_ally_sprite(aid, direction="n", combat_pose=pose)
            assert aspr.get_width() > 0 and aspr.get_height() > 0
    finally:
        pygame.quit()


def test_wave3_calibrated_heights_graduated_dungeons_and_hud_fit() -> None:
    """Verify Commit 3 monster height calibration, 4-tier graduated dungeons, colossal staging, Vozzbozz title, and zero HUD button truncation."""
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"

    import json
    from pathlib import Path
    import pygame

    from sauengard.core.dungeon_gen import _graduated_architecture_for_depth, build_floor
    from sauengard.core.engine import GameEngine, GameMode
    from sauengard.core.models import MonsterInstance
    from sauengard.gfx.assets import AssetManager
    from sauengard.gfx.hud import GameHUD
    from sauengard.gfx.ui_theme import FontSet, wrap_text

    # 1. Plain Vozzbozz title (zero Gandalf-derivative 'the Grey')
    lore_raw = Path("data/lore_events.json").read_text(encoding="utf-8")
    assert "the Grey" not in lore_raw and "the grey" not in lore_raw

    # 2. 4-tier graduated dungeon architecture & hidden teleporters on procedural Depths 2..24
    assert _graduated_architecture_for_depth(1)[0] == 1
    assert _graduated_architecture_for_depth(5)[0] == 1
    assert _graduated_architecture_for_depth(6)[0] == 2
    assert _graduated_architecture_for_depth(11)[0] == 2
    assert _graduated_architecture_for_depth(12)[0] == 3
    assert _graduated_architecture_for_depth(16)[0] == 3
    assert _graduated_architecture_for_depth(17)[0] == 5
    assert _graduated_architecture_for_depth(24)[0] == 5

    eng = GameEngine()
    eng.new_game("Aldric")
    for lv in (2, 6, 12, 17, 21, 23):
        fl = build_floor(eng.data, lv, world_seed=777 + lv)
        assert any("teleporter" in k for k in fl.landmarks), f"Depth {lv} missing hidden teleporter"
        # Outer wall integrity
        assert all(fl.grid[0][x] == "*" and fl.grid[fl.height - 1][x] == "*" for x in range(fl.width))
        assert all(fl.grid[y][0] == "*" and fl.grid[y][fl.width - 1] == "*" for y in range(fl.height))

    # 3. Colossal monster staging picks a 2-tile open spot in wide vaults
    eng.player.in_town = False
    eng.player.dungeon_level = 17
    fl17 = eng._load_current_floor(update_fov=False)
    rm = fl17.rooms[0]
    eng.player.x, eng.player.y = rm.x + rm.w // 2, rm.y + rm.h // 2
    ctile = eng._pick_combat_tile(None, monster_id="AdultRedDragon")
    assert ctile is not None
    dist = abs(ctile[0] - eng.player.x) + abs(ctile[1] - eng.player.y)
    assert dist in (1, 2), f"Expected colossal combat tile 1-2 steps away, got dist={dist}"

    pygame.init()
    try:
        pygame.display.set_mode((1920, 1080))
        assets = AssetManager(eng.data)
        fonts = FontSet()

        # 4. Calibrated monster visible opaque heights (vs 65px Male Hero)
        def _opaque_h(surf: pygame.Surface) -> int:
            r = surf.get_bounding_rect(min_alpha=12)
            return r.height if r.width > 0 else 0

        expected_heights = {
            "Kobold": (37, 41),
            "Goblin": (40, 44),
            "Gnoll": (44, 48),
            "HobgoblinCaptain": (44, 48),
            "ZombieProphet": (63, 67),
            "HalfOgre": (71, 75),
            "Necrophagist": (73, 75),
            "MorbidKnight": (76, 80),
            "MorbidVastator": (76, 80),
            "BoltThrower": (78, 82),
            "Ogre": (79, 83),
            "Wyvern": (85, 89),
            "Cyclops": (88, 92),
            "FrostGiant": (96, 100),
            "HillGiant": (110, 114),
            "YoungRedDragon": (108, 112),
            "AncientDragon": (128, 132),
            "AdultRedDragon": (146, 150),
        }
        for mid, (lo, hi) in expected_heights.items():
            h = _opaque_h(assets.get_monster_sprite(mid))
            assert lo <= h <= hi, f"{mid} opaque height {h}px outside expected [{lo}, {hi}]"

        # 5. Zero HUD button truncation across 1024x700, 1280x760, and 1920x1080
        gob = MonsterInstance.spawn(eng.data, "Goblin", eng.rng)
        for W, H in ((1024, 700), (1280, 760), (1920, 1080)):
            surf = pygame.Surface((W, H))
            hud = GameHUD(fonts, assets)
            bounds = pygame.Rect(0, 0, W, H)
            for mode, in_town in ((GameMode.TOWN, True), (GameMode.EXPLORING, False), (GameMode.COMBAT, False)):
                eng.player.in_town = in_town
                eng.mode = mode
                eng.active_monster = gob if mode == GameMode.COMBAT else None
                hud.draw(surf, W, H, eng, muted=False, show_automap=False, fullscreen=False, mouse_pos=(0, 0))
                for b in hud.buttons:
                    assert bounds.contains(b.rect), f"HUD {W}x{H} {mode.name}: {b.label} out of bounds"
                    if b.action_id.startswith("use_belt:"):
                        # Icon-only 6-slot Diablo Belt sockets render artwork + [1]-[6] pip rather than full item names.
                        continue
                    compact = b.rect.width <= 120
                    hk_w = fonts.micro.size(b.hotkey)[0] if b.hotkey else 0
                    cap_w = max(20 if compact else 24, hk_w + (8 if compact else 12)) if b.hotkey else 0
                    avail_w = (
                        b.rect.width - (5 if compact else 9) - cap_w - (4 if compact else 8) - (4 if compact else 10)
                        if b.hotkey
                        else b.rect.width - 24
                    )
                    mw = fonts.micro.size(b.label)[0]
                    if mw > avail_w:
                        assert b.rect.height >= 34, f"HUD {W}x{H} {mode.name}: truncated {b.label!r} (w={b.rect.width})"
                        wrapped = wrap_text(b.label, fonts.micro, avail_w)
                        assert len(wrapped) == 2 and all(fonts.micro.size(ln)[0] <= avail_w for ln in wrapped), (
                            f"HUD {W}x{H} {mode.name}: truncated {b.label!r} (avail={avail_w}, micro={mw})"
                        )
    finally:
        pygame.quit()


def test_failed_evade_telengard_rooted_combat_beat() -> None:
    """Failed solo evade presents the Telengard 'You're rooted to the spot!' beat with subline, ROOTED! VFX, and snare SFX before monster counterattack."""
    from sauengard.core.engine import GameEngine, GameMode
    from sauengard.core.events import AudioEvent, CombatFxEvent, LogEvent
    from sauengard.core.models import MonsterInstance
    from sauengard.core.dice import DiceRoller

    class _FailEvadeRng(DiceRoller):
        def __init__(self) -> None:
            super().__init__(seed=13)
            self._forced_d20s = [1, 20]

        def d20(self) -> int:
            return self._forced_d20s.pop(0) if self._forced_d20s else super().d20()

    eng = GameEngine()
    eng.new_game("Aldric")
    assert eng.player is not None
    eng.player.in_town = False
    eng.player.dungeon_level = 1
    eng._load_current_floor(update_fov=False)
    eng.mode = GameMode.COMBAT
    eng.active_monster = MonsterInstance.spawn(eng.data, "Goblin", DiceRoller(seed=7))
    eng.rng = _FailEvadeRng()  # type: ignore[assignment]
    hp_before = eng.player.hit_points

    res = eng.combat_evade()
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None
    assert eng.current_prompt.kind == "combat_beat"
    assert eng.current_prompt.title == "You're rooted to the spot!"
    assert "blocks your escape!" in eng.current_prompt.body
    assert eng.current_prompt.context.get("dock") == "bottom"
    assert eng.current_prompt.context.get("danger") is True
    assert any(isinstance(e, LogEvent) and "You're rooted to the spot!" in e.text for e in res.events)
    assert any(isinstance(e, AudioEvent) and e.track_id == "spell_bind" for e in res.events)
    assert any(isinstance(e, CombatFxEvent) and e.label == "ROOTED!" and e.target == "player" for e in res.events)
    # Monster has NOT swung yet until player dismisses the beat
    assert eng.player.hit_points == hp_before

    # Dismissing the beat triggers the monster's counterattack turn
    res2 = eng.respond("enter")
    assert res2.events
    assert eng.mode in (GameMode.COMBAT, GameMode.PROMPT)


def test_e2e_audit_bugfixes_enchant_tier_mantle_camp_and_d20_allies(tmp_path) -> None:
    """Verify all 4 production bugs caught in the deep Act 1-3 E2E audit remain permanently fixed."""
    from sauengard.core.combat import apply_found_item_auto, spawn_monster_for_encounter
    from sauengard.core.dice import DiceRoller
    from sauengard.core.engine import GameEngine, GameMode, save_game
    from sauengard.core.models import Item

    # 1. Item.enchant_tier & duplicate-ID loot stowing never crashes on named/enchanted gear
    eng = GameEngine()
    eng.new_game("AuditHero", world_seed=55)
    p = eng.player
    assert p is not None
    mantle = Item.from_catalog(eng.data, "ElvenCloak")
    mantle.name = "Mantle of Silence +5"
    mantle.stealth += 5
    mantle.ac += 3
    mantle.buy_price = 4500
    mantle.sell_price = 2250
    assert mantle.enchant_tier == 5
    base_ac = p.armor_class
    p.cloak = mantle
    assert p.armor_class == base_ac + 3, "Cloak AC bonus must apply to PlayerState.armor_class"

    # Looting another base ElvenCloak while wearing Mantle of Silence +5 used to crash on item.enchant_tier!
    dup_cloak = Item.from_catalog(eng.data, "ElvenCloak")
    assert dup_cloak.enchant_tier == 0
    _prompted, logs = apply_found_item_auto(p, dup_cloak)
    assert logs and any("another" in lg.text.lower() for lg in logs)

    # 2. Act 2 Deaf One victory awards Mantle of Silence +5 with real AC + buy/sell prices surviving save/load
    eng2 = GameEngine()
    eng2.new_game("DeafSlayer", world_seed=77)
    p2 = eng2.player
    assert p2 is not None
    p2.in_town = False
    p2.dungeon_level = 25
    eng2._load_current_floor(update_fov=False)
    m_deaf = spawn_monster_for_encounter(eng2.data, p2, "deaf_one", DiceRoller(3))
    eng2.active_monster = m_deaf
    eng2.mode = GameMode.COMBAT
    eng2._resolve_combat_victory(grant_loot=True)
    assert p2.deaf_one_slain is True
    awarded = next((e.item for e in p2.pack_grid.entries if "Mantle of Silence" in e.item.name), None)
    assert awarded is not None
    assert awarded.ac == 3 and awarded.buy_price == 4500 and awarded.sell_price == 2250
    p2.cloak = awarded
    sp = save_game(p2, save_dir=tmp_path)
    eng_rt = GameEngine()
    eng_rt.load_saved_game(sp)
    assert eng_rt.player is not None
    assert eng_rt.player.cloak.ac == 3 and eng_rt.player.cloak.buy_price == 4500

    # 3. Campfire ambusher NEVER spawns WickedQueenJannbrielle, TheDeafOne, CrimsonGhost, or other story bosses
    p.in_town = False
    forbidden = {"WickedQueenJannbrielle", "QueenJannbrielle", "CrimsonGhost", "TheDeafOne", "SkeletonKing", "SpecterKing", "MorbidKing", "AshAutokrator"}
    for lv in (18, 19, 20, 24, 25, 26):
        p.dungeon_level = lv
        for _ in range(30):
            assert eng._pick_camp_ambusher_id() not in forbidden

    # 4. Depth 20 queen_confrontation never lets unrecruited phantom allies speak
    # (a) 0 allies -> falls back cleanly to single classic Queen confrontation plate
    e_solo = GameEngine()
    e_solo.new_game("SoloHero", world_seed=11)
    assert e_solo.player is not None
    e_solo.player.in_town = False
    e_solo.player.dungeon_level = 20
    e_solo.player.sikira_ally = e_solo.player.torbron_ally = e_solo.player.magnus_ally = e_solo.player.vozzbozz_ally = False
    e_solo._load_current_floor(update_fov=False)
    e_solo._queue_cutscene("queen_confrontation", after=lambda: e_solo._start_encounter("queen"))
    e_solo._finish([])
    solo_portraits = []
    while e_solo.current_cutscene is not None:
        solo_portraits.append(e_solo.current_cutscene.portrait)
        e_solo.dismiss_cutscene()
    assert solo_portraits == ["portrait.queen_jannbrielle"]

    # (b) Only Vozzbozz -> 4 beats (Queen, Vozzbozz, Queen, Vozzbozz) with zero phantom Si'Kira/Tor'Bron/Magnus
    e_duo = GameEngine()
    e_duo.new_game("DuoHero", world_seed=11)
    assert e_duo.player is not None
    e_duo.player.in_town = False
    e_duo.player.dungeon_level = 20
    e_duo.player.sikira_ally = e_duo.player.torbron_ally = e_duo.player.magnus_ally = False
    e_duo.player.vozzbozz_ally = True
    e_duo._load_current_floor(update_fov=False)
    e_duo._queue_cutscene("queen_confrontation", after=lambda: e_duo._start_encounter("queen"))
    e_duo._finish([])
    duo_portraits = []
    duo_bodies = []
    while e_duo.current_cutscene is not None:
        duo_portraits.append(e_duo.current_cutscene.portrait)
        duo_bodies.append(e_duo.current_cutscene.body)
        e_duo.dismiss_cutscene()
    assert duo_portraits == ["portrait.queen_jannbrielle", "portrait.vozzbozz", "portrait.queen_jannbrielle", "portrait.vozzbozz"]
    assert "roars Tor'Bron" not in duo_bodies[-1] and "grunts Magnus" not in duo_bodies[-1] and "hisses Si'Kira" not in duo_bodies[-1]


