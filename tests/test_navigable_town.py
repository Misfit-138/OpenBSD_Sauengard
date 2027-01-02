"""Tests for the navigable, extensible Tristram-style Town of Fieldenberg.

Covers:
- Data-driven `TownMap` loading from `data/towns/fieldenberg.json` & zero-code extensibility
- 8-way walkable movement & strict collision around building footprints, NPCs, & props
- 8-way A* pathfinding from spawn to every building doorway & NPC talk tile
- Doorway triggers for Tavern, Blacksmith, Chemist, Black Mountain Crypt, Village Well, & Notice Board / Memorial Cairn
- Live shimmering Town Portal in the village square (stepping onto `portal_tile` returns straight to dungeon)
- Clean exit-tile placement when closing any building or landmark modal
- Zero town hotkeys (`T`, `B`, `C`, `D`, `E`, `S`) in Fieldenberg UI (WASD walks instead!)
- Headless `TownRenderer` rendering & click-to-building / click-to-NPC hit testing
"""

from __future__ import annotations

import pygame
import pytest

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.town import TownMap, find_town_path_8way
from sauengard.gfx.app import SauengardApp


def test_fieldenberg_data_driven_layout_and_paths() -> None:
    data = load_game_data()
    town = data.town("fieldenberg")
    assert town.id == "fieldenberg"
    assert town.name == "Town of Fieldenberg"
    assert town.is_walkable(*town.spawn_tile)
    assert town.is_walkable(*town.portal_tile)
    assert town.is_walkable(*town.portal_return_tile)

    # All 6 canonical buildings/landmarks are registered in data/towns/fieldenberg.json
    actions = {b.action for b in town.buildings}
    assert {"dungeon", "tavern", "blacksmith", "chemist", "well", "cairn"}.issubset(actions)

    # Every building doorway and exit tile is reachable from spawn via 8-way A* when unlocked
    for b in town.buildings:
        st = max(b.min_town_stage, b.construction_stage)
        ust = {b.unlock_stairway_level} if b.unlock_stairway_level > 0 else None
        door = town.nearest_walkable_door(b, town.spawn_tile, town_stage=st, unlocked_stairways=ust)
        assert town.is_walkable(*door, town_stage=st, unlocked_stairways=ust), f"Door {door} for {b.id} must be walkable"
        assert town.is_walkable(*b.exit_tile, town_stage=st, unlocked_stairways=ust), f"Exit {b.exit_tile} for {b.id} must be walkable"
        path = find_town_path_8way(town, town.spawn_tile, door, town_stage=st, unlocked_stairways=ust)
        assert len(path) > 0, f"No 8-way A* path from spawn to {b.id} door {door}"
        assert (path[-1][1], path[-1][2]) == door

    # All outdoor NPCs have solid collision & reachable talk tiles once unlocked at their town stage
    npc_ids = {n.id for n in town.npcs}
    assert {"lucino", "jahns", "oswin_peddler"}.issubset(npc_ids)
    for npc in town.npcs:
        if npc.min_town_stage > 0:
            assert town.is_walkable(npc.x, npc.y, town_stage=0)  # Walkable before stage unlocks
        assert not town.is_walkable(npc.x, npc.y, town_stage=npc.min_town_stage)  # Solid once present
        talk_tile = town.nearest_talk_tile(npc, town.spawn_tile, town_stage=npc.min_town_stage)
        path = find_town_path_8way(town, town.spawn_tile, talk_tile, town_stage=npc.min_town_stage)
        assert len(path) > 0, f"No path to outdoor NPC {npc.id}"


def test_town_extensibility_custom_building_json() -> None:
    """Dropping a brand-new building into a TownMap dict works without any engine/renderer code edits."""
    raw = {
        "id": "outpost",
        "name": "Highwatch Outpost",
        "subtitle": "A tiny stone watchtower.",
        "spawn_tile": [3, 4],
        "portal_tile": [3, 3],
        "portal_return_tile": [3, 4],
        "terrain": [
            "#######",
            "#.....#",
            "#.....#",
            "#..s..#",
            "#.....#",
            "#######",
        ],
        "buildings": [
            {
                "id": "guild_hall",
                "name": "Adventurers Guild",
                "subtitle": "Contracts & bounties",
                "sprite": "bldg_tavern",
                "action": "tavern",
                "x": 1,
                "y": 1,
                "w": 2,
                "h": 1,
                "door_tiles": [[1, 2]],
                "exit_tile": [2, 2],
            }
        ],
        "npcs": [],
        "props": [],
    }
    custom = TownMap.from_dict(raw)
    assert not custom.is_walkable(1, 1)
    assert custom.is_walkable(1, 2)
    b = custom.door_building_at(1, 2)
    assert b is not None and b.id == "guild_hall"
    path = find_town_path_8way(custom, custom.spawn_tile, (1, 2))
    assert path and (path[-1][1], path[-1][2]) == (1, 2)


def test_walk_to_every_building_doorway_and_live_town_portal() -> None:
    eng = GameEngine(rng=DiceRoller(seed=42))
    eng.new_game("Kaelen", skip_intro=True)
    assert eng.mode == GameMode.TOWN
    assert eng.player is not None
    p = eng.player
    assert (p.town_x, p.town_y) == eng.town.spawn_tile

    # Walk 8-way directly into each building's doorway via A* and confirm the right prompt opens & exits cleanly
    expected_prompts = [
        ("tavern", "tavern"),
        ("blacksmith", "blacksmith"),
        ("chemist", "chemist"),
        ("well", "town_well"),
        ("cairn", "town_cairn"),
        ("dungeon", "town_crypt"),
    ]
    for action, prompt_kind in expected_prompts:
        b = eng.town.building_by_action(action)
        assert b is not None
        door = eng.town.nearest_walkable_door(b, (p.town_x, p.town_y))
        path = eng.compute_path_to(door)
        assert path, f"Failed to path to {b.name}"
        for nx, ny in path:
            eng.step_to_tile(nx, ny)
        # Passive walking/gliding onto a doorway MUST stay in TOWN (1A explicit-interact rule)
        assert eng.mode == GameMode.TOWN, f"Passive step onto {b.name} door unexpectedly auto-opened prompt"
        assert (p.town_x, p.town_y) == door
        # Explicit interaction at the doorway opens the prompt cleanly
        act = "crypt" if action == "dungeon" else action
        eng.town_action(act)
        assert eng.mode == GameMode.PROMPT, f"Explicit interaction at {b.name} door did not open prompt"
        assert eng.current_prompt is not None and eng.current_prompt.kind == prompt_kind
        # Leave cleanly via the last option ("Leave" / "Step Back" / "Step Away")
        eng.respond(eng.current_prompt.options[-1].key)
        assert eng.mode == GameMode.TOWN
        assert (p.town_x, p.town_y) == b.exit_tile

    # Test Village Well (Option A: pure atmospheric/omen/wishing landmark — zero free healing!)
    p.hit_points = 3
    p.quantum_units = 0
    p.poisoned = True
    p.gold = 25
    eng.town_action("well")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_well"
    gaze_res = eng.respond("gaze")
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_well"
    gaze_logs = [e.text for e in gaze_res.events if hasattr(e, "text") and e.text]
    assert gaze_logs and gaze_logs[0] in eng.current_prompt.body
    # Drinking gives crisp alpine flavor without restoring HP/QU/poison
    drink_res = eng.respond("drink")
    assert eng.mode == GameMode.PROMPT
    assert p.hit_points == 3
    assert p.quantum_units == 0
    assert p.poisoned is True
    assert any("Slumbering Bear" in getattr(e, "text", "") or "Inn" in getattr(e, "text", "") for e in drink_res.events)
    # Tossing a coin deducts 1 GP and gives folklore prose
    eng.respond("toss")
    assert p.gold == 24
    eng.respond("leave")
    assert eng.mode == GameMode.TOWN

    # Test Slumbering Bear Inn: scaled room cost, companion healing & rally with prose, and Jenna's mercy cot
    p.torbron_ally = True
    torbron = p.allies["torbron"]
    torbron.recruited = True
    torbron.hit_points = 2
    torbron.retreating = True
    p.level = 5
    expected_cost = eng._tavern_room_cost(p)
    assert expected_cost == 35  # 10 base + 4*5 tier + 1*5 companion board
    p.gold = 50
    eng.open_tavern()
    assert eng.current_prompt is not None and eng.current_prompt.kind == "tavern"
    assert f"{expected_cost} GP" in eng.current_prompt.options[0].label
    rest_res = eng.respond("r")
    assert p.gold == 50 - expected_cost
    assert p.hit_points == p.maximum_hit_points
    assert p.quantum_units == p.maximum_quantum_units
    assert p.poisoned is False
    assert torbron.hit_points == torbron.maximum_hit_points
    assert torbron.retreating is False
    assert any("Tor'Bron" in getattr(e, "text", "") for e in rest_res.events)
    # Broke hero mercy cot prevents softlock (0 GP, still restores full party)
    p.hit_points = 2
    p.gold = 0
    eng.open_tavern()
    assert eng.current_prompt is not None
    assert "Mercy" in eng.current_prompt.options[0].label and eng.current_prompt.options[0].enabled
    eng.respond("r")
    assert p.hit_points == p.maximum_hit_points
    eng.respond("e")
    assert eng.mode == GameMode.TOWN
    # Restore player state for downstream assertions
    p.level = 1
    p.torbron_ally = False
    torbron.recruited = False

    # Test Notice Board & Memorial Cairn -> Consult Bestiary sets pending_ui_action
    eng.town_action("cairn")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_cairn"
    eng.respond("bestiary")
    assert eng.pending_ui_action == "open_bestiary"
    eng.pending_ui_action = None

    # Test Live Shimmering Town Portal in the village square (2A explicit-interact rule)
    p.first_descent_done = True
    p.town_portal_exists = True
    eng._place_in_town(eng.town.portal_return_tile)
    assert (p.town_x, p.town_y) == eng.town.portal_return_tile
    portal_path = eng.compute_path_to(eng.town.portal_tile)
    assert portal_path
    for nx, ny in portal_path:
        eng.step_to_tile(nx, ny)
    # Stepping onto portal_tile passively MUST stay in TOWN without warping
    assert eng.mode == GameMode.TOWN
    assert p.in_town is True
    assert p.town_portal_exists is True
    assert (p.town_x, p.town_y) == eng.town.portal_tile
    # Explicit portal entry warps cleanly back into the dungeon
    eng.enter_dungeon()
    assert eng.mode == GameMode.EXPLORING
    assert p.in_town is False
    assert p.town_portal_exists is False
    assert eng.pending_town_portal_fx is not None
    assert eng.pending_town_portal_fx["direction"] == "to_dungeon"


def test_no_town_hotkeys_and_headless_town_rendering(monkeypatch: pytest.MonkeyPatch) -> None:
    """Confirm T/B/C/E do nothing in Fieldenberg, WASD walks around town, and clicking buildings A*-paths to them."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1280, height=760)
    try:
        app.engine.new_game("Aldric", skip_intro=True)
        app.splash_active = False
        app.town_renderer.snap_to_player(app.engine)
        app.render_frame()
        assert app.engine.mode == GameMode.TOWN
        p = app.engine.player
        assert p is not None
        start_pos = (p.town_x, p.town_y)

        # Pressing T, C, E MUST NOT open Tavern/Chemist/Dungeon (user decision: No Building Hotkeys!)
        for k, ch in ((pygame.K_t, "t"), (pygame.K_c, "c"), (pygame.K_e, "e")):
            app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=k, unicode=ch, mod=0))
            assert app.engine.mode == GameMode.TOWN
            assert app.engine.current_prompt is None
        # Unified Wave 4 keymap: [B] opens Bestiary cleanly in Fieldenberg and [Esc] closes it
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b, unicode="b", mod=0))
        assert app.modals.bestiary_open is True
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, unicode="", mod=0))
        assert app.modals.bestiary_open is False

        # Pressing D walks EAST (does NOT descend to dungeon!), pressing S walks SOUTH (does NOT save!)
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d, unicode="d", mod=0))
        app.handle_event(pygame.event.Event(pygame.KEYUP, key=pygame.K_d, unicode="d", mod=0))
        assert app.engine.mode == GameMode.TOWN
        assert (p.town_x, p.town_y) == (start_pos[0] + 1, start_pos[1])

        app.town_renderer.snap_to_player(app.engine)
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_s, unicode="s", mod=0))
        app.handle_event(pygame.event.Event(pygame.KEYUP, key=pygame.K_s, unicode="s", mod=0))
        assert app.engine.mode == GameMode.TOWN
        assert (p.town_x, p.town_y) == (start_pos[0] + 1, start_pos[1] + 1)

        # Walk into the West Hearth Quarter so The Slumbering Bear Inn is on-screen, then click its rect to A*-path to its door
        inn_b = app.engine.town.building_by_action("tavern")
        assert inn_b is not None
        p.town_x, p.town_y = inn_b.exit_tile[0] + 2, inn_b.exit_tile[1]
        app.town_renderer.snap_to_player(app.engine)
        app.render_frame()
        inn_rect = next(r for r, b in app.town_renderer._building_rects if b.action == "tavern")
        app._handle_left_click(inn_rect.center)
        assert len(app.path_queue) > 0
        # Advance frames until the hero arrives at the Inn doorway and opens the Tavern
        for _ in range(120):
            app.update(0.10)
            if app.engine.mode == GameMode.PROMPT:
                break
        assert app.engine.mode == GameMode.PROMPT
        assert app.engine.current_prompt is not None
        assert app.engine.current_prompt.kind == "tavern"
    finally:
        pygame.quit()


def test_wave1_sensory_footsteps_door_foley_wildlife_barks_and_depth_mood(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Wave 1 sensory life: terrain footsteps, doorway foley, Shannon/ravens, reactive barks, & positional SFX."""
    from sauengard.core.events import AudioEvent

    eng = GameEngine(rng=DiceRoller(seed=77))
    eng.new_game("Aldric", skip_intro=True)
    p = eng.player
    assert p is not None

    # 1. Cobble vs grass footsteps
    sx, sy = eng.town.spawn_tile
    p.town_x, p.town_y = sx, sy
    res_cobble = eng.step_to_town_tile(sx, sy - 1)
    sfx_cobble = [e.track_id for e in res_cobble.events if isinstance(e, AudioEvent) and e.channel == "sfx"]
    assert any(s in ("footstep_cobble", "footstep_cobble_alt") for s in sfx_cobble)

    # Step onto alpine grass (locate any adjacent pair of walkable ',' grass tiles dynamically)
    grass_pair = None
    for gy in range(eng.town.height):
        for gx in range(eng.town.width - 1):
            if (
                eng.town.terrain_at(gx, gy) == ","
                and eng.town.terrain_at(gx + 1, gy) == ","
                and eng.town.is_walkable(gx, gy)
                and eng.town.is_walkable(gx + 1, gy)
            ):
                grass_pair = ((gx + 1, gy), (gx, gy))
                break
        if grass_pair is not None:
            break
    assert grass_pair is not None
    p.town_x, p.town_y = grass_pair[0]
    res_grass = eng.step_to_town_tile(*grass_pair[1])
    sfx_grass = [e.track_id for e in res_grass.events if isinstance(e, AudioEvent) and e.channel == "sfx"]
    assert any(s in ("footstep_grass", "footstep_grass_alt") for s in sfx_grass)

    # Verify surface-aware dungeon & pit footstep selection (stone, cavern, granite, pit slime)
    from sauengard.core import dungeon_gen
    f_stone = dungeon_gen.build_floor(eng.data, 1, p.world_seed, in_pit=False)
    f_cavern = dungeon_gen.build_floor(eng.data, 12, p.world_seed, in_pit=False)
    f_granite = dungeon_gen.build_floor(eng.data, 17, p.world_seed, in_pit=False)
    f_slime = dungeon_gen.build_floor(eng.data, 2, p.world_seed, in_pit=True)
    assert eng._dungeon_footstep_sfx(f_stone, 2, 2) == "footstep_stone"
    assert eng._dungeon_footstep_sfx(f_stone, 2, 3) == "footstep_stone_alt"
    assert eng._dungeon_footstep_sfx(f_cavern, 2, 2) == "footstep_cavern"
    assert eng._dungeon_footstep_sfx(f_granite, 2, 2) == "footstep_granite"
    assert eng._dungeon_footstep_sfx(f_slime, 2, 2) == "footstep_slime"
    assert eng._dungeon_footstep_sfx(f_slime, 2, 3) == "footstep_slime_alt"

    # 2. Building doorway foley SFX
    for act, expected_sfx in (
        ("tavern", "door_tavern"),
        ("blacksmith", "door_blacksmith"),
        ("chemist", "door_chemist"),
        ("crypt", "door_crypt"),
    ):
        res = eng.town_action(act)
        door_sfx = [e.track_id for e in res.events if isinstance(e, AudioEvent) and e.channel == "sfx"]
        assert expected_sfx in door_sfx, f"Missing {expected_sfx} for {act}"
        assert eng.current_prompt is not None
        eng.respond(eng.current_prompt.options[-1].key)

    # 3. Wildlife critters: Shannon & Cairn Raven at Depth 1, plus Black Mountain Crypt Raven at Depth 5+
    depth1_ids = {c.id for c in eng.town.active_critters(depth=1)}
    assert {"shannon_hound", "cairn_raven"}.issubset(depth1_ids)
    assert "crypt_raven" not in depth1_ids
    depth5_ids = {c.id for c in eng.town.active_critters(depth=5)}
    assert "crypt_raven" in depth5_ids

    # Petting Shannon emits hound_happy SFX + warm Chronicle prose
    pet_res = eng.town_action("critter:shannon_hound")
    assert any(isinstance(e, AudioEvent) and e.track_id == "hound_happy" for e in pet_res.events)
    assert any("shannon" in getattr(e, "text", "").lower() or "hound" in getattr(e, "text", "").lower() for e in pet_res.events)

    # 4. Headless TownRenderer: overhead reactive barks, positional ambient SFX, and Depth 11 Wyrd mood render cleanly
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1280, height=760)
    try:
        app.engine.new_game("Aldric", skip_intro=True)
        app.splash_active = False
        ap = app.engine.player
        assert ap is not None
        # Walk right outside Lucino's forge while injured -> triggers low_hp overhead bark & forge clink!
        ap.hit_points = 3
        lucino_npc = next(n for n in app.engine.town.npcs if n.id == "lucino")
        ap.town_x, ap.town_y = lucino_npc.talk_tiles[0]
        app.town_renderer.snap_to_player(app.engine)
        app.town_renderer._ambient_timer = 0.05
        app.town_renderer.update(app.engine, 0.25)
        assert "lucino" in app.town_renderer._active_barks
        assert app.town_renderer._active_barks["lucino"]["text"] in lucino_npc.barks["low_hp"]

        # Positional ambient audio queue emits synchronized forge clink on Lucino's Frame 3 hammer strike
        cues = app.town_renderer.pop_ambient_sfx()
        for _ in range(4):
            app.town_renderer.update(app.engine, 0.16)
            cues.extend(app.town_renderer.pop_ambient_sfx())
        assert any(track == "ambient_forge_clink" and 0.1 <= vol <= 0.6 for track, vol in cues)

        # Render Depth 11 haunted Wyrd-mist mood + Crypt Raven without errors (stand on Crypt causeway)
        crypt_b = app.engine.town.building_by_action("dungeon")
        assert crypt_b is not None
        ap.town_x, ap.town_y = crypt_b.exit_tile
        app.town_renderer.snap_to_player(app.engine)
        ap.dungeon_level = 11
        app.render_frame()
        assert any(cr.id == "crypt_raven" for _, cr in app.town_renderer._critter_rects)
    finally:
        pygame.quit()


def test_wave2_watchman_refugee_brazier_and_relaxing_companions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Bramwell, Maren, plaza brazier, and recruited companions relaxing at signature Fieldenberg spots."""
    eng = GameEngine(rng=DiceRoller(seed=101))
    eng.new_game("Aldric", skip_intro=True)
    p = eng.player
    assert p is not None

    # 1. Data-driven NPCs, brazier prop, and all 4 companion relaxation spots loaded cleanly
    npc_ids = {n.id for n in eng.town.npcs}
    assert {"lucino", "jahns", "crypt_watchman", "tinbar_refugee"}.issubset(npc_ids)
    brazier = next((pr for pr in eng.town.props if pr.kind == "brazier"), None)
    assert brazier is not None
    maren = next(n for n in eng.town.npcs if n.id == "tinbar_refugee")
    assert (maren.x, maren.y) == (brazier.x + 1, brazier.y)
    assert maren.facing_left is True
    assert maren.talk_tiles and all(eng.town.is_walkable(tx, ty) for tx, ty in maren.talk_tiles)
    assert set(eng.town.ally_spots.keys()) == {"sikira", "torbron", "magnus", "vozzbozz"}
    for aid, spot in eng.town.ally_spots.items():
        assert eng.town.is_walkable(spot.x, spot.y), f"Ally spot for {aid} must be clear"

    # 2. Bramwell (Old Crypt Watchman) reactive dialogue: biome advice + kill tally
    p.dungeon_level = 5
    p.vanquished_foes = 24
    eng.town_action("npc:crypt_watchman")
    assert eng.mode == GameMode.PROMPT and eng.current_prompt is not None
    assert eng.current_prompt.kind == "town_npc_watchman"
    assert eng.current_prompt.portrait == "portrait.watchman"
    assert "24" in eng.current_prompt.body
    eng.respond("depths")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_npc_watchman"
    eng.respond("tally")
    assert "24" in eng.current_prompt.body
    eng.respond("leave")
    assert eng.mode == GameMode.TOWN

    # 3. Maren (Tinbar Refugee) reactive dialogue recognizes hero's name & Tinbar memories
    eng.town_action("npc:tinbar_refugee")
    assert eng.mode == GameMode.PROMPT and eng.current_prompt is not None
    assert eng.current_prompt.kind == "town_npc_refugee"
    assert eng.current_prompt.portrait == "portrait.refugee"
    assert "Aldric" in eng.current_prompt.body
    eng.respond("tinbar")
    assert "Tinbar" in eng.current_prompt.body
    eng.respond("village")
    assert eng.current_prompt is not None
    eng.respond("leave")
    assert eng.mode == GameMode.TOWN

    # 4. Recruited companions relax at their spots, bark when approached, and open portrait chat when clicked
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1366, height=768)
    try:
        app.engine.new_game("Aldric", skip_intro=True)
        app.splash_active = False
        ap = app.engine.player
        assert ap is not None
        ap.sikira_ally = True
        ap.torbron_ally = True
        ap.magnus_ally = True
        ap.vozzbozz_ally = True
        # Stand near Magnus at Lucino's forge -> Magnus relaxes at his signature spot & clicks cleanly
        mag_spot = app.engine.town.ally_spot("magnus")
        assert mag_spot is not None
        ap.town_x, ap.town_y = mag_spot.x - 1, mag_spot.y
        app.town_renderer.snap_to_player(app.engine)
        app.town_renderer.update(app.engine, 0.30)
        assert app.town_renderer._ally_visual_pos["magnus"] == [float(mag_spot.x), float(mag_spot.y)]
        app.render_frame()
        mag_rect = next(r for r, a in app.town_renderer._ally_rects if a.id == "magnus")
        app._handle_left_click(mag_rect.center)
        assert app.engine.mode == GameMode.PROMPT
        assert app.engine.current_prompt is not None
        assert app.engine.current_prompt.kind == "town_ally_chat"
        assert app.engine.current_prompt.portrait == "portrait.magnus"
        app.engine.respond("chat")
        assert app.engine.current_prompt is not None and app.engine.current_prompt.kind == "town_ally_chat"
        app.engine.respond("leave")
        assert app.engine.mode == GameMode.TOWN
    finally:
        pygame.quit()


def test_wave3_stash_bounties_cairn_trophies_and_tinbar_shrine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Wave 3: Iron Stash Chest, Evolving Cairn Boss Trophies, Village Bounties, & Tinbar Bell Shrine."""
    from sauengard.core.combat import player_melee
    from sauengard.core.data_loader import load_game_data
    from sauengard.core.events import AudioEvent
    from sauengard.core.models import Item, MonsterInstance, PlayerState

    data = load_game_data()
    assert len(data.bounties_data.get("races", {})) >= 8
    assert len(data.bounties_data.get("ranks", [])) == 3
    assert len(data.bounties_data.get("hooks", [])) >= 5

    eng = GameEngine(rng=DiceRoller(seed=91))
    eng.new_game("Aldric", skip_intro=True)
    p = eng.player
    assert p is not None

    # 1. Fieldenberg includes Personal Iron Stash Chest & Roadside Tinbar Bell Shrine with reachable doors
    stash_bldg = eng.town.building_by_action("stash")
    shrine_bldg = eng.town.building_by_action("shrine")
    assert stash_bldg is not None and stash_bldg.id == "iron_stash"
    assert shrine_bldg is not None and shrine_bldg.id == "tinbar_shrine"
    assert eng.compute_path_to(stash_bldg.door_tiles[0])
    assert eng.compute_path_to(shrine_bldg.door_tiles[0])

    # 2. Personal Iron Stash Chest: deposit from pack -> save/load round-trip -> withdraw back to pack
    sword = Item.from_catalog(data, "ElvishGreatSword")
    p.pack["Weapons"].append(sword)
    res_open = eng.town_action("stash")
    assert any(isinstance(e, AudioEvent) and e.track_id == "chest_open" for e in res_open.events)
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_stash"
    assert eng.current_prompt.context.get("pointer_menu") is True

    eng.respond("deposit")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_stash_deposit"
    eng.respond("dep:0")
    assert len(p.pack["Weapons"]) == 0
    assert len(p.town_stash) == 1 and p.town_stash[0].name == sword.name

    # Save/load serialization preserves town_stash cleanly
    restored = PlayerState.from_dict(p.to_dict())
    assert len(restored.town_stash) == 1 and restored.town_stash[0].name == sword.name

    # Withdraw back to pack
    eng.respond("withdraw")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_stash_withdraw"
    eng.respond("wdr:0")
    assert len(p.town_stash) == 0
    assert len(p.pack["Weapons"]) == 1 and p.pack["Weapons"][0].name == sword.name
    eng.respond("leave")
    assert eng.mode == GameMode.TOWN

    # 3. Evolving Memorial Cairn Boss Trophies (Crimson Ghost is beyond death — excluded from Slain, etched overnight at Stage 3!)
    assert eng.carved_boss_trophies() == []
    p.slain_counts["SkeletonKing"] = 2
    p.slain_counts["CrimsonGhost"] = 1
    p.slain_counts["AdultGreenDragon"] = 1
    trophies = eng.carved_boss_trophies()
    trophy_ids = {t["id"] for t in trophies}
    assert {"SkeletonKing", "AdultGreenDragon"}.issubset(trophy_ids)
    assert "CrimsonGhost" not in trophy_ids
    p.crimson_ghost_stage = 3
    eng.town_action("cairn")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_cairn"
    eng.respond("trophies")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_cairn_trophies"
    assert "Skeleton King" in eng.current_prompt.body and "Crimson Ghost" in eng.current_prompt.body
    assert "UNCONQUERED" in eng.current_prompt.body and eng.current_prompt.context.get("crimson_skull_relief") is True
    eng.respond("back")

    # 4. Village Notice Board Unique Bounties: preview -> decline -> accept -> slay unique quarry -> turn in proof
    eng.respond("bounties")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_bounties"
    preview_opt = next(o for o in eng.current_prompt.options if o.key.startswith("preview:"))
    eng.respond(preview_opt.key)
    assert eng.current_prompt is not None and eng.current_prompt.title == "INSPECT BOUNTY CONTRACT"
    assert "WANTED:" in eng.current_prompt.body and "Proof Required:" in eng.current_prompt.body
    assert [o.label for o in eng.current_prompt.options] == ["Accept this bounty", "Decline for now"]
    # Declining must return to the board without accepting
    eng.respond("decline")
    assert p.active_bounty is None
    assert eng.current_prompt is not None and eng.current_prompt.title == "FIELDENBERG VILLAGE BOUNTIES"
    # Re-open preview and explicitly Accept this bounty
    eng.respond(preview_opt.key)
    accept_opt = next(o for o in eng.current_prompt.options if o.key.startswith("accept:"))
    assert accept_opt.label == "Accept this bounty"
    eng.respond(accept_opt.key)
    assert p.active_bounty is not None
    assert p.active_bounty["kind"] == "unique_hunt"
    assert p.active_bounty["count"] == 1
    target_id = str(p.active_bounty["monster_id"])
    unique_name = str(p.active_bounty["unique_name"])
    reward_gp = int(p.active_bounty["reward_gp"])
    reward_xp = int(p.active_bounty["reward_xp"])
    bounty_id = str(p.active_bounty["id"])
    eng.respond("back")
    eng.respond("leave")

    # Slaying a regular non-bounty creature of the same species must NOT complete the unique bounty!
    assert eng._advance_bounty_on_kill(target_id, target_id, bounty_id="") == []
    assert p.active_bounty["progress"] == 0

    # Slaying the actual unique bounty quarry secures proof of demise and completes the contract!
    logs = eng._advance_bounty_on_kill(target_id, unique_name, bounty_id=bounty_id)
    assert logs and "BOUNTY COMPLETE" in logs[0].text
    assert p.active_bounty["progress"] == 1
    assert p.active_bounty["proof_collected"] is True

    gold_before = p.gold
    xp_before = p.experience
    eng.town_action("cairn")
    assert any("CLAIM REWARD" in o.label for o in eng.current_prompt.options)
    eng.respond("bounties")
    res_claim = eng.respond("claim")
    assert any(isinstance(e, AudioEvent) and e.track_id == "gold_coins" for e in res_claim.events)
    assert p.active_bounty is None
    assert bounty_id in p.completed_bounties
    assert p.gold == gold_before + reward_gp
    assert p.experience >= xp_before + reward_xp
    if eng.current_prompt is not None:
        eng.respond(eng.current_prompt.options[-1].key)
    if eng.current_prompt is not None:
        eng.respond("leave")

    # 5. Tinbar Wyrd-Bell Pillar: strictly 1 Wyrd tuning per delve (15 GP), zero religious wording, + Free Bell Strike
    p.gold = 100
    p.sikira_ally = True
    p.allies["sikira"].hit_points = 5
    base_ac = p.armor_class
    base_stealth = p.stealth

    eng.town_action("shrine")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "town_shrine"
    assert "WYRD" in eng.current_prompt.title.upper()
    assert "shrine" not in eng.current_prompt.title.lower()
    assert "shrine" not in eng.current_prompt.body.lower()
    assert "omen" not in eng.current_prompt.body.lower()

    # Tune Shell Resonance (+1 AC) -> locks all 3 tunings until next delve return!
    res_tune = eng.respond("omen_bulwark")
    assert p.gold == 85
    assert p.armor_class == base_ac + 1
    assert any(isinstance(e, AudioEvent) and e.track_id == "cube_chime" for e in res_tune.events)
    assert all(not o.enabled for o in eng.current_prompt.options if o.key.startswith("omen_"))
    assert any("[ATTUNED]" in o.label for o in eng.current_prompt.options)

    # Attempting a second tuning in the same delve is strictly blocked (no gold spent, AC preserved!)
    eng.respond("omen_shroud")
    assert p.gold == 85
    assert p.armor_class == base_ac + 1
    assert p.stealth == base_stealth

    # Free Cracked Bell Strike -> closes modal so player sees ravens take flight, zero raven spoiler text!
    bell_opt = next(o for o in eng.current_prompt.options if o.key == "ring_bell")
    assert "raven" not in bell_opt.label.lower()
    res_bell = eng.respond("ring_bell")
    assert eng.current_prompt is None and eng.mode == GameMode.TOWN
    assert any(isinstance(e, AudioEvent) and e.track_id == "bell_toll" for e in res_bell.events)
    assert not any("raven" in getattr(e, "text", "").lower() for e in res_bell.events)
    assert p.allies["sikira"].hit_points == p.allies["sikira"].maximum_hit_points
    assert eng.pending_town_bell_ring is True

    # Wyrd tuning dissipates cleanly upon returning from a dungeon delve via Scroll of Town Portal
    p.first_descent_done = True
    eng.enter_dungeon()
    assert eng.mode == GameMode.EXPLORING
    assert p.shrine_blessing is not None
    p.town_portals = max(1, p.town_portals)
    eng.use_consumable("p")
    assert eng.mode == GameMode.TOWN
    assert p.shrine_blessing is None
    assert p.armor_class == base_ac

    # Basin is unlocked again for the next delve — verify Phase (+2 Stealth) and Edge (+1 To-Hit)
    eng.town_action("shrine")
    assert all(o.enabled for o in eng.current_prompt.options if o.key.startswith("omen_"))
    eng.respond("omen_shroud")
    assert p.gold == 70
    assert p.stealth == base_stealth + 2
    eng.respond("leave")

    p.shrine_blessing = None  # Simulate next delve reset for Edge Resonance check
    eng.town_action("shrine")
    eng.respond("omen_blade")
    assert p.gold == 55
    assert p.shrine_to_hit_bonus == 1
    gob = MonsterInstance.spawn(data, "Goblin", DiceRoller(seed=1))
    _, melee_ev = player_melee(p, gob, DiceRoller(seed=2))
    assert melee_ev
    eng.respond("leave")

    # 6. Headless rendering smoke test for Cairn embers, Bounty ready beacon, & Bell ripple + startled ravens
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1366, height=768)
    try:
        app.engine.new_game("Aldric", skip_intro=True)
        app.splash_active = False
        ap = app.engine.player
        assert ap is not None
        ap.slain_counts["SkeletonKing"] = 1
        ap.slain_counts["AncientDragon"] = 1
        shrine_b = app.engine.town.building_by_action("shrine")
        assert shrine_b is not None
        ap.town_x, ap.town_y = shrine_b.exit_tile
        app.town_renderer.snap_to_player(app.engine)
        app.engine.pending_town_bell_ring = True
        app._consume_result(app.engine.town_action("shrine"))
        assert app.engine.pending_town_bell_ring is False
        assert app.town_renderer._bell_ring_timer > 0.0
        app.town_renderer.update(app.engine, 0.35)
        app.render_frame()
    finally:
        pygame.quit()


def test_hidden_cliffside_side_stairways_unlock_and_two_way_travel(monkeypatch) -> None:
    """Ancient stairways to Fieldenberg reveal formerly invisible cliffside stairways beside the Crypt (2-way)."""
    from sauengard.core.events import AudioEvent
    from sauengard.core.models import PlayerState
    from sauengard.gfx.app import SauengardApp

    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=42))
    eng.new_game("Delver", world_seed=138, skip_intro=True)
    assert eng.player is not None
    p = eng.player
    town = eng.town
    crypt = town.building_by_action("dungeon")
    west_stairs = town.building_by_action("side_stairway:1")
    east_stairs = town.building_by_action("side_stairway:2")
    assert crypt is not None and west_stairs is not None and east_stairs is not None

    # 1. Initially BOTH side stairways are completely invisible & non-interactive in Fieldenberg
    assert p.unlocked_town_stairways == []
    assert town.door_building_at(*west_stairs.door_tiles[0], unlocked_stairways=p.unlocked_town_stairways) is None
    assert town.building_at_click(west_stairs.x, west_stairs.y, unlocked_stairways=p.unlocked_town_stairways) is None
    assert town.door_building_at(*east_stairs.door_tiles[0], unlocked_stairways=p.unlocked_town_stairways) is None
    assert eng.town_action("side_stairway:1").prompt is None

    # 2. Ascending Level 1's town_staircase unlocks West Cliffside Stairway and emerges THERE (NOT at the Crypt!)
    p.first_descent_done = True
    eng.enter_dungeon()
    assert eng.floor is not None and eng.floor.level == 1
    eng._prompt_town_staircase()
    res_up1 = eng.respond("a")
    assert eng.mode == GameMode.TOWN and p.in_town is True
    assert 1 in p.unlocked_town_stairways and 2 not in p.unlocked_town_stairways
    assert (p.town_x, p.town_y) == west_stairs.exit_tile
    assert (p.town_x, p.town_y) != crypt.exit_tile
    assert any("formerly hidden" in getattr(e, "text", "").lower() for e in res_up1.events)
    assert town.door_building_at(*west_stairs.door_tiles[0], unlocked_stairways=p.unlocked_town_stairways) == west_stairs
    assert town.door_building_at(*east_stairs.door_tiles[0], unlocked_stairways=p.unlocked_town_stairways) is None

    # 3. Using the revealed West Cliffside Stairway descends straight back to Level 1's town_staircase!
    res_p1 = eng.town_action("side_stairway:1")
    assert res_p1.prompt is not None and res_p1.prompt.kind == "town_side_stairway"
    res_down1 = eng.respond("descend")
    assert eng.mode == GameMode.EXPLORING and not p.in_town
    assert eng.floor is not None and eng.floor.level == 1
    assert any(isinstance(e, AudioEvent) and e.track_id == "stairs_descend" for e in res_down1.events)
    if "town_staircase" in eng.floor.landmarks:
        assert (p.x, p.y) == eng.floor.landmarks["town_staircase"]

    # 4. Ascending Level 2's town_staircase unlocks East Cliffside Stairway and emerges on the East flank!
    p.dungeon_level = 2
    eng.floor = eng._load_current_floor()
    eng._prompt_town_staircase()
    eng.respond("a")
    assert eng.mode == GameMode.TOWN and p.in_town is True
    assert set(p.unlocked_town_stairways) == {1, 2}
    assert (p.town_x, p.town_y) == east_stairs.exit_tile
    assert (p.town_x, p.town_y) != crypt.exit_tile

    # Save / load round-trip preserves unlocked_town_stairways (and old saves default cleanly to [])
    saved = p.to_dict()
    assert set(saved["unlocked_town_stairways"]) == {1, 2}
    assert set(PlayerState.from_dict(saved).unlocked_town_stairways) == {1, 2}
    legacy = dict(saved)
    legacy.pop("unlocked_town_stairways", None)
    assert PlayerState.from_dict(legacy).unlocked_town_stairways == []

    # 5. Headless TownRenderer renders neither side stairway before unlock, and both after unlock!
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1366, height=768)
    try:
        app.engine.new_game("RenderStairs", skip_intro=True)
        app.splash_active = False
        ap = app.engine.player
        assert ap is not None
        crypt_r = app.engine.town.building_by_action("dungeon")
        assert crypt_r is not None
        ap.town_x, ap.town_y = crypt_r.exit_tile
        app.town_renderer.snap_to_player(app.engine)
        app.render_frame()
        ids_before = {b.id for _, _, _, b in app.town_renderer._building_hit_targets}
        assert "ancient_stairway_lvl1" not in ids_before
        assert "ancient_stairway_lvl2" not in ids_before

        ap.unlocked_town_stairways = [1, 2]
        app.render_frame()
        ids_after = {b.id for _, _, _, b in app.town_renderer._building_hit_targets}
        assert "ancient_stairway_lvl1" in ids_after
        assert "ancient_stairway_lvl2" in ids_after
    finally:
        pygame.quit()


def test_shannon_hound_tail_wag_and_thump_animation(monkeypatch) -> None:
    """Shannon's shaggy tail must wag and thump visibly against his mat when petted while his mat stays grounded."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.gfx.app import SauengardApp

    app = SauengardApp(width=1280, height=760)
    try:
        app.splash_active = False
        app.engine.new_game("DogPetter", world_seed=42, skip_intro=True)
        eng = app.engine
        assert eng.player is not None
        shannon = eng.town.critter_by_id("shannon_hound")
        assert shannon is not None

        # Verify layered hound assets are registered and load cleanly
        body = app.assets.get_town_sprite("critter_hound_body", 64, 42, flip_x=False)
        tail = app.assets.get_town_sprite("critter_hound_tail", 32, 32, flip_x=False)
        assert body is not None and tail is not None

        eng.player.town_x, eng.player.town_y = shannon.x + 2, shannon.y + 1
        app.town_renderer.snap_to_player(eng)
        app.town_renderer._time = 3.0

        # 1. Resting frame (outside idle thump window)
        app.town_renderer._critter_react_timers.pop(shannon.id, None)
        app.render_frame()
        crect_rest = next(r for r, c in app.town_renderer._critter_rects if c.id == shannon.id)
        crop_r = crect_rest.inflate(24, 16).clip(app.screen.get_rect())
        frame_rest = app.screen.subsurface(crop_r).copy()

        # 2. Peak wag frame after petting
        app.town_renderer.trigger_critter_reaction(shannon)
        app.town_renderer._critter_react_timers[shannon.id] = 2.4 * 0.90  # u = 0.10 (peak wag #1)
        app.render_frame()
        crect_wag = next(r for r, c in app.town_renderer._critter_rects if c.id == shannon.id)
        frame_wag = app.screen.subsurface(crop_r).copy()

        # 3. Mat-thump impact frame (u = 0.21)
        app.town_renderer._critter_react_timers[shannon.id] = 2.4 * 0.79
        app.render_frame()
        frame_thump = app.screen.subsurface(crop_r).copy()

        # Mat/body bounding rect stays 100% grounded (zero vertical floating!)
        assert crect_wag == crect_rest

        # Tail region visibly animates between resting, peak wag, and mat-thump frames
        def _diff_pixels(a: pygame.Surface, b: pygame.Surface) -> int:
            diffs = 0
            w_c, h_c = a.get_size()
            for yy in range(h_c):
                for xx in range(w_c):
                    ca = a.get_at((xx, yy))
                    cb = b.get_at((xx, yy))
                    if abs(ca[0] - cb[0]) + abs(ca[1] - cb[1]) + abs(ca[2] - cb[2]) > 24:
                        diffs += 1
            return diffs

        assert _diff_pixels(frame_rest, frame_wag) >= 18
        assert _diff_pixels(frame_wag, frame_thump) >= 18
    finally:
        pygame.quit()


def test_town_portal_delays_fieldenberg_music_1_5s_after_arrival(monkeypatch) -> None:
    """Fieldenberg town music must NOT play during portal_warp; it waits until arriving in town plus 1.5 seconds."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.core.events import GameMode
    from sauengard.gfx.app import SauengardApp

    app = SauengardApp(width=1280, height=760)
    try:
        app.splash_active = False
        app.engine.new_game("PortalTester", world_seed=55, skip_intro=True)
        eng = app.engine
        assert eng.player is not None
        p = eng.player
        p.in_town = False
        p.dungeon_level = 1
        from sauengard.core.inventory import add_consumable_to_player
        add_consumable_to_player(eng.data, p, "town_portals", 2)
        eng.mode = GameMode.EXPLORING
        eng._load_current_floor()
        app.audio._current_music_id = "dungeon"

        played_music: list[str] = []
        stopped_music = 0
        orig_play_music = app.audio.play_music
        orig_stop_music = app.audio.stop_music

        def _spy_play_music(track_id: str, *, loop: bool = True) -> None:
            played_music.append(track_id)
            orig_play_music(track_id, loop=loop)

        def _spy_stop_music() -> None:
            nonlocal stopped_music
            stopped_music += 1
            orig_stop_music()

        monkeypatch.setattr(app.audio, "play_music", _spy_play_music)
        monkeypatch.setattr(app.audio, "stop_music", _spy_stop_music)

        # 1. Read a Scroll of Town Portal from the dungeon
        res = eng.use_consumable("town_portal")
        app._consume_result(res)
        assert stopped_music == 1
        assert played_music == [], f"Town music fired prematurely during portal warp: {played_music}"
        assert app._town_portal_fx is not None
        portal_dur = float(app._town_portal_fx["duration"])

        # 2. Still swirling in portal animation -> town music must NOT start yet
        app.update(portal_dur * 0.60)
        assert app._town_portal_fx is not None
        assert played_music == []

        # 3. Portal animation finishes -> now actually in town, 1.5s countdown starts (still silent!)
        app.update(portal_dur * 0.45)
        assert app._town_portal_fx is None
        assert app._pending_town_music is not None
        assert played_music == []

        # 4. At 1.0s after arriving in town -> still waiting!
        app.update(1.0)
        assert played_music == []

        # 5. Past 1.5s after arriving in town -> Fieldenberg town music starts cleanly!
        app.update(0.6)
        assert played_music == ["town"]
        assert app._pending_town_music is None

        # 6. If player enters the Tavern during the 1.5s arrival window, stale town music is cancelled cleanly
        played_music.clear()
        p.in_town = False
        eng.mode = GameMode.EXPLORING
        eng._load_current_floor()
        app._consume_result(eng.use_consumable("town_portal"))
        app.update(portal_dur + 0.05)  # arrived in town, 1.5s countdown active
        assert app._pending_town_music is not None
        app._consume_result(eng.town_action("tavern"))
        assert app._pending_town_music is None
        assert "tavern" in played_music
        app.update(2.0)
        assert played_music[-1] == "tavern"
    finally:
        pygame.quit()


def test_town_click_and_diagonal_never_snag_on_lampposts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clicking the Notice Board or Chemist behind a lamppost and stepping diagonally into a lamppost never snags."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.gfx.app import SauengardApp

    app = SauengardApp(width=1280, height=720)
    try:
        app.engine.new_game("LamppostTest", skip_intro=True)
        p = app.engine.player
        assert p is not None

        # 1. Stand at (24, 17) with lamppost directly diagonally SW at (23, 18) while both S & W are open:
        #    stepping southwest must sidestep cleanly around the post instead of deadlocking!
        p.town_x, p.town_y = 24, 17
        assert not app.engine.town.is_walkable(23, 18)
        assert app.engine.town.is_walkable(24, 18) and app.engine.town.is_walkable(23, 17)
        app.town_renderer.snap_to_player(app.engine)
        app._step_held_direction("southwest", is_repeat=False)
        assert (p.town_x, p.town_y) in ((23, 17), (24, 18))

        # 2. Stand on the opposite side of the (23, 18) lamppost from the Notice Board (memorial_cairn at 22, 16)
        #    and click the Notice Board -> must NOT arm hold-steering and must walk cleanly around the post to open it!
        p.town_x, p.town_y = 24, 19
        app.town_renderer.snap_to_player(app.engine)
        app.render_frame()
        cairn_rect = next(r for r, b in app.town_renderer._building_rects if b.id == "memorial_cairn")
        app._handle_left_click(cairn_rect.center)
        assert app._mouse_hold_active is False
        assert len(app.path_queue) > 0
        for _ in range(120):
            app.update(0.10)
            if app.engine.mode == GameMode.PROMPT:
                break
        assert app.engine.mode == GameMode.PROMPT
        assert app.engine.current_prompt is not None
        assert app.engine.current_prompt.kind == "town_cairn"
    finally:
        pygame.quit()


def test_emerging_from_cliffside_stairs_faces_forward(monkeypatch: pytest.MonkeyPatch) -> None:
    """Emerging from the cliffside stairs resets hero facing forward ('s') instead of facing north into the mountain."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.gfx.app import SauengardApp

    app = SauengardApp(width=1280, height=720)
    try:
        app.splash_active = False
        app._consume_result(app.engine.new_game("CliffExitHero", skip_intro=True))
        assert app.town_renderer.facing_dir == "s"

        # Walk north toward the mountain (simulating walking into the crypt / cliffside stairway)
        app._consume_result(app.engine.move("north"))
        app.update(0.35)
        assert app.town_renderer.facing_dir == "n"

        # Opening and closing a town prompt while staying in Fieldenberg preserves facing
        app._consume_result(app.engine.town_action("well"))
        app._consume_result(app.engine.respond("leave"))
        assert app.town_renderer.facing_dir == "n"

        # Enter the dungeon, then climb back up the ancient surface stairs into the West Cliffside Stairway
        app._consume_result(app.engine.town_action("dungeon"))
        while app.engine.mode == GameMode.CUTSCENE:
            app._consume_result(app.engine.dismiss_cutscene())
        assert app.engine.player is not None and not app.engine.player.in_town

        app.engine._prompt_town_staircase()
        app._consume_result(app.engine.respond("a"))
        assert app.engine.mode == GameMode.TOWN
        assert app.engine.player.in_town is True
        assert app.town_renderer.facing_dir == "s"
        assert app.town_renderer.facing_left is False
    finally:
        pygame.quit()


def test_accelerated_24h_world_clock_town_and_menu_lighting(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify 24h world clock advances through dungeon delves & town idling, wakes at dawn after Inn rest, and drives smooth town/menu lighting."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.core.models import PlayerState
    from sauengard.gfx.app import SauengardApp

    app = SauengardApp(width=1280, height=760)
    try:
        app.splash_active = False
        app._consume_result(app.engine.new_game("ClockHero", skip_intro=True))
        p = app.engine.player
        assert p is not None
        assert p.world_day == 1
        assert abs(p.time_of_day_hours - 9.0) < 0.05
        assert p.time_of_day_label() == "Morning"

        # 1. Surface idling gently advances the accelerated 24-hour clock
        t0 = p.world_minutes
        app.update(0.20)
        assert p.world_minutes > t0

        # 2. Save/Load round-trip preserves exact world_minutes
        p.world_minutes = 18.5 * 60.0  # 6:30 PM Dusk
        restored = PlayerState.from_dict(p.to_dict())
        assert abs(restored.world_minutes - 18.5 * 60.0) < 1e-4
        assert restored.time_of_day_label() == "Dusk"

        # 3. Delving into the dungeon and spending turns advances surface time noticeably
        app._consume_result(app.engine.town_action("dungeon"))
        while app.engine.mode == GameMode.CUTSCENE:
            app._consume_result(app.engine.dismiss_cutscene())
        before_delve = p.world_minutes
        for _ in range(12):
            app._consume_result(app.engine.wait_turn())
            if app.engine.mode != GameMode.EXPLORING:
                break
        assert p.world_minutes > before_delve + 20.0

        # Climb back up into Fieldenberg (adds stair travel time)
        app.engine.mode = GameMode.EXPLORING
        app.engine._prompt_town_staircase()
        app._consume_result(app.engine.respond("a"))
        assert app.engine.mode == GameMode.TOWN

        # 4. Compare live Midday vs Midnight renders in Fieldenberg (midnight has deeper moonlit twilight shadows)
        p.world_minutes = 12.5 * 60.0
        app.render_frame()
        midday_px = app.screen.subsurface(app.viewport).copy()

        p.world_minutes = 0.5 * 60.0  # 12:30 AM Midnight
        app.render_frame()
        midnight_px = app.screen.subsurface(app.viewport).copy()

        def mean_lum(s: pygame.Surface) -> float:
            w, h = s.get_size()
            tot = cnt = 0.0
            for yy in range(0, h, 8):
                for xx in range(0, w, 8):
                    c = s.get_at((xx, yy))
                    tot += 0.299 * c.r + 0.587 * c.g + 0.114 * c.b
                    cnt += 1.0
            return tot / max(1.0, cnt)

        assert mean_lum(midday_px) > mean_lum(midnight_px) + 12.0

        # 5. Resting at The Slumbering Bear Inn advances overnight to crisp 6:30 AM Dawn
        p.hit_points = max(1, p.maximum_hit_points - 4)
        app._consume_result(app.engine.town_action("tavern"))
        app._consume_result(app.engine.respond("r"))
        assert p.time_of_day_label() == "Dawn"
        assert abs(p.time_of_day_hours - 6.5) < 0.05
        app._consume_result(app.engine.respond("e"))

        # 6. Venue-matched lighting on Gear (Paper-Doll alcove), Blacksmith (forge), and Chemist (apothecary) renders cleanly
        app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, mod=0, unicode="i"))
        app.render_frame()
        app.inventory_ui.close(app.engine)

        app.merchant_ui.open_merchant("blacksmith")
        app.render_frame()
        app.merchant_ui.open_merchant("chemist")
        app.render_frame()
        app.merchant_ui.close(app.engine)
    finally:
        pygame.quit()


def test_town_hero_and_ally_full_8frame_bipedal_walk_cycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression test: hero and companions in Town must cycle all 8 bipedal walk frames (1..8, both legs)."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    from sauengard.gfx.ally_anim import ALLY_WALK_FRAMES
    from sauengard.gfx.paperdoll import WALK_CYCLE_FRAMES

    app = SauengardApp(width=1280, height=760)
    try:
        app._consume_result(app.engine.new_game("StrideHero"))
        p = app.engine.player
        assert p is not None
        tr = app.town_renderer
        tr.snap_to_player(app.engine)
        assert tr.current_walk_frame(app.engine) == 0

        # Walk hero continuously 4 tiles east across the plaza and record all walk frames
        seen_hero: set[int] = set()
        for step in range(4):
            p.town_x += 1
            for _ in range(15):
                tr.update(app.engine, 1.0 / 60.0)
                seen_hero.add(tr.current_walk_frame(app.engine))
        assert 0 not in seen_hero, "Hero must not flash back to idle (frame 0) mid-stride"
        assert seen_hero == set(range(1, WALK_CYCLE_FRAMES + 1)), (
            f"Expected all {WALK_CYCLE_FRAMES} left+right walk frames in Town, got {sorted(seen_hero)}"
        )

        # Once settled past grace window, hero returns cleanly to idle frame 0
        for _ in range(12):
            tr.update(app.engine, 1.0 / 60.0)
        assert tr.current_walk_frame(app.engine) == 0

        # Also verify recruited companion cycles all 8 frames (1..8) when walking in Town
        p.magnus_ally = True
        tr.snap_to_player(app.engine)
        mag_spot = app.engine.town.ally_spot("magnus")
        assert mag_spot is not None
        tr._ally_visual_pos["magnus"] = [float(mag_spot.x - 4), float(mag_spot.y)]
        seen_ally: set[int] = set()
        for _ in range(70):
            tr.update(app.engine, 1.0 / 60.0)
            wf = tr.current_ally_walk_frame("magnus")
            if wf > 0:
                seen_ally.add(wf)
        assert seen_ally == set(range(1, ALLY_WALK_FRAMES + 1)), (
            f"Expected all {ALLY_WALK_FRAMES} ally walk frames in Town, got {sorted(seen_ally)}"
        )
    finally:
        pygame.quit()


def test_town_npc_articulated_walk_cheer_and_planted_idle_breathing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Option B: cached 8-frame walk, 6-frame cheer, and 6-frame planted idle breathing for Fieldenberg NPCs."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    from sauengard.gfx.town_npc_anim import (
        TOWN_CHEER_FRAMES,
        TOWN_IDLE_FRAMES,
        TOWN_WALK_FRAMES,
        render_town_npc_frame,
    )

    app = SauengardApp(width=1280, height=760)
    try:
        app._consume_result(app.engine.new_game("Playtest"))
        app.splash_active = False

        # 1. Verify distinct articulated frames & exact cache hit reuse for biped, skirt, and quadruped actors
        for skey, card in (("npc_lucino", "e"), ("npc_jenna", "e"), ("critter_hound", "e")):
            raw = app.assets.get_town_sprite_raw(f"{skey}_{card}")
            assert raw is not None, f"Missing raw sprite {skey}_{card}"

            walk_surfs = [
                render_town_npc_frame(raw, skey, card, 76, 86, anim_mode="walk", frame_idx=f)
                for f in range(1, TOWN_WALK_FRAMES + 1)
            ]
            assert len(walk_surfs) == TOWN_WALK_FRAMES
            assert pygame.image.tobytes(walk_surfs[0][0], "RGBA") != pygame.image.tobytes(walk_surfs[2][0], "RGBA")
            # Second call hits cache identically (zero per-frame allocations!)
            assert render_town_npc_frame(raw, skey, card, 76, 86, anim_mode="walk", frame_idx=1)[0] is walk_surfs[0][0]

            cheer_surfs = [
                render_town_npc_frame(raw, skey, card, 76, 86, anim_mode="cheer", frame_idx=f)
                for f in range(1, TOWN_CHEER_FRAMES + 1)
            ]
            assert len(cheer_surfs) == TOWN_CHEER_FRAMES
            assert pygame.image.tobytes(cheer_surfs[1][0], "RGBA") != pygame.image.tobytes(cheer_surfs[0][0], "RGBA")
            assert pygame.image.tobytes(cheer_surfs[1][0], "RGBA") != pygame.image.tobytes(cheer_surfs[4][0], "RGBA")

            idle_surfs = [
                render_town_npc_frame(raw, skey, card, 76, 86, anim_mode="idle", frame_idx=f)
                for f in range(1, TOWN_IDLE_FRAMES + 1)
            ]
            assert len(idle_surfs) == TOWN_IDLE_FRAMES
            assert pygame.image.tobytes(idle_surfs[0][0], "RGBA") != pygame.image.tobytes(idle_surfs[3][0], "RGBA")

        # 2. Normal Fieldenberg visit renders planted idle-breathing townsfolk cleanly across a full breath cycle
        for _ in range(12):
            app.update(0.3)
            app.render_frame()

        # 3. Full Celebrate! renders articulated rushing, cheering, & returning actors cleanly
        app._dispatch_button("playtest:trigger_celebration")
        assert app.town_renderer.is_celebrating
        for _ in range(30):
            app.update(0.1)
            app.render_frame()
    finally:
        pygame.quit()


def test_celebrate_25s_unrepeating_banter_and_hound_4frame_trot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Celebrate! lasts >= 25s with zero repeated banter lines and Shannon uses her 4-frame diagonal trot sheet."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    from sauengard.gfx.town_npc_anim import HOUND_TROT_FRAMES, render_hound_trot_frame

    app = SauengardApp(width=1280, height=760)
    try:
        app._consume_result(app.engine.new_game("Playtest"))
        app.splash_active = False
        p = app.engine.player
        assert p is not None
        p.town_expansion_stage = 4

        # 1. Shannon's 4-frame diagonal trot sheet loads cleanly, produces 4 distinct cached frames, and mirrors cleanly for left movement
        sheet = app.assets.get_town_sprite_raw("critter_hound_trot_4f")
        assert sheet is not None and sheet.get_width() >= 400
        right_frames = [render_hound_trot_frame(sheet, 66, 45, f, flip_x=False) for f in range(1, HOUND_TROT_FRAMES + 1)]
        assert len({pygame.image.tobytes(sf, "RGBA") for sf, _ in right_frames}) == HOUND_TROT_FRAMES
        # Cache hit identity check
        assert render_hound_trot_frame(sheet, 66, 45, 1, flip_x=False)[0] is right_frames[0][0]
        left_f1, _ = render_hound_trot_frame(sheet, 66, 45, 1, flip_x=True)
        assert pygame.image.tobytes(left_f1, "RGBA") != pygame.image.tobytes(right_frames[0][0], "RGBA")

        # 2. Celebrate! lasts at least 25s and every spoken banter line is strictly unique (zero repeats!)
        tr = app.town_renderer
        tr.trigger_victory_celebration(app.engine)
        assert tr.is_celebrating
        seen_by_order: list[str] = []
        seen_set: set[str] = set()
        elapsed = 0.0
        active_at_25s = False
        while tr.is_celebrating and elapsed < 42.0:
            tr.update(app.engine, 0.1)
            elapsed += 0.1
            if 25.0 <= elapsed <= 25.2 and tr.is_celebrating:
                active_at_25s = True
            for b in tr._active_barks.values():
                txt = str(b["text"])
                if txt not in seen_set:
                    seen_set.add(txt)
                    seen_by_order.append(txt)
        assert active_at_25s, f"Expected Celebrate! to last at least 25s, ended at {elapsed:.1f}s"
        assert not tr.is_celebrating, "Celebrate! should conclude gracefully after dispersal"
        assert len(seen_by_order) >= 14, f"Expected rich 3-act unrepeating banter (>=14 lines), got {len(seen_by_order)}"
        assert len(seen_by_order) == len(set(seen_by_order))
    finally:
        pygame.quit()


def test_shannon_8dir_chocolab_walk_and_celebrate_all_4_ravens(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Shannon has all 8 directional 4-frame Chocolate Lab walk animations and Celebrate! renders all 4 distinct ravens (including Lazarus)."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")

    app = SauengardApp(width=1280, height=760)
    try:
        app._consume_result(app.engine.new_game("Champion", world_seed=42))
        app.splash_active = False
        p = app.engine.player
        assert p is not None
        p.town_expansion_stage = 4
        tr = app.town_renderer
        tr.snap_to_player(app.engine)

        # 1. All 8 directions produce distinct 4-frame walking sprites and distinct standing/cheer sprites
        dirs = ("n", "ne", "e", "se", "s", "sw", "w", "nw")
        dir_frame1_bytes: dict[str, bytes] = {}
        for d in dirs:
            walk_bytes = set()
            for fi in range(1, 5):
                spr, _ = tr._get_town_4dir_animated_sprite("critter_hound", d, 66, 45, anim_mode="walk", frame_idx=fi)
                assert spr is not None, f"Missing Shannon walk sprite for direction {d} frame {fi}"
                b = pygame.image.tobytes(spr, "RGBA")
                walk_bytes.add(b)
                if fi == 1:
                    dir_frame1_bytes[d] = b
            assert len(walk_bytes) == 4, f"Expected 4 distinct walk frames for Shannon direction {d}"
            cheer_spr, _ = tr._get_town_4dir_animated_sprite("critter_hound", d, 66, 45, anim_mode="cheer", frame_idx=1)
            assert cheer_spr is not None, f"Missing Shannon cheer sprite for direction {d}"
        # Every one of the 8 directions must be visually distinct (never collapsing N/S/SE/NE to E/W!)
        assert len(set(dir_frame1_bytes.values())) == 8, "All 8 Shannon walk directions must be visually distinct"

        # 2. Celebrate! must render all 3 outdoor ravens on strictly non-overlapping orbits + Lazarus soaring with banter
        tr.trigger_victory_celebration(app.engine)
        assert tr._celebration is not None
        assert tr._celebration.get("lazarus_active") is True
        banter_speakers = {spk for spk, _ in tr._celebration.get("banter_queue", [])}
        assert "lazarus_raven" in banter_speakers, "Lazarus must participate in Celebrate! banter"

        for _ in range(90):
            tr.update(app.engine, 1.0 / 30.0)
        surf = pygame.Surface((1280, 760))
        tr.draw(surf, pygame.Rect(0, 0, 1280, 760), app.engine)

        raven_centers = {cr.id: r.center for r, cr in tr._critter_rects if cr.kind == "raven"}
        assert {"cairn_raven", "cemetery_raven", "crypt_raven"} <= set(raven_centers.keys())
        ids = ("cairn_raven", "cemetery_raven", "crypt_raven")
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                x1, y1 = raven_centers[ids[i]]
                x2, y2 = raven_centers[ids[j]]
                dist = ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5
                assert dist >= 25.0, f"Celebrating ravens {ids[i]} and {ids[j]} overlapped ({dist:.1f}px)"
    finally:
        pygame.quit()


def test_lucino_hammers_inside_forge_synced_with_sparks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lucino stays busy hammering at the anvil inside his forge alcove (never stands idly outside) with impact-synced sparks."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    from sauengard.gfx.town_npc_anim import (
        LUCINO_HAMMER_FRAMES,
        render_lucino_hammer_frame,
        sample_lucino_forge_frame,
    )

    app = SauengardApp(width=1280, height=760)
    try:
        app._consume_result(app.engine.new_game("Playtest"))
        app.splash_active = False
        p = app.engine.player
        assert p is not None
        p.town_x, p.town_y = 28, 13
        tr = app.town_renderer
        tr.snap_to_player(app.engine, facing_dir="n")

        # 1. Lucino's 4-frame hammering sheet loads & caches 4 distinct frames cleanly
        sheet = app.assets.get_town_sprite_raw("npc_lucino_hammer_4f")
        assert sheet is not None and sheet.get_width() >= 600
        frames = [render_lucino_hammer_frame(sheet, 80, f) for f in range(1, LUCINO_HAMMER_FRAMES + 1)]
        assert len({pygame.image.tobytes(f, "RGBA") for f in frames}) == LUCINO_HAMMER_FRAMES
        assert render_lucino_hammer_frame(sheet, 80, 1) is frames[0]

        # 2. Lucino is inside the Blacksmith building footprint (not outside at 26,11) & registered as clickable at his anvil
        lucino = next(n for n in app.engine.town.npcs if n.id == "lucino")
        forge = next(b for b in app.engine.town.buildings if b.action == "blacksmith")
        assert forge.x <= lucino.x < forge.x + forge.w and forge.y <= lucino.y < forge.y + forge.h

        # 3. Advancing through one strike cycle triggers anvil impact sparks right on Frame 3!
        tr._forge_sparks.clear()
        tr._time = 0.0
        tr._lucino_was_impact = False
        saw_impact = False
        peak_sparks = 0
        for _ in range(30):
            tr.update(app.engine, 0.05)
            fidx, is_imp = sample_lucino_forge_frame(tr._time)
            if is_imp:
                saw_impact = True
            peak_sparks = max(peak_sparks, len(tr._forge_sparks))
        assert saw_impact
        assert peak_sparks >= 5, f"Hammer impact should burst sparks directly off Lucino's anvil (peak={peak_sparks})"

        # 4. Rendering places Lucino's clickable hitbox right inside the Blacksmith building rect
        app.render_frame()
        lucino_rects = [r for r, n in tr._npc_rects if n.id == "lucino"]
        assert len(lucino_rects) == 1
        forge_rects = [r for r, b in tr._building_rects if b.action == "blacksmith"]
        assert forge_rects and forge_rects[0].colliderect(lucino_rects[0])
    finally:
        pygame.quit()


def test_explicit_interact_town_navigation_and_zero_cemetery_oscillation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify 1A+2A explicit-interact rules (shops + Town Portal), zero cemetery hold-LMB oscillation, and spell_cast SFX."""
    import json
    from pathlib import Path

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")

    # 1. spell_cast alias resolves to an existing .ogg track in data/rules.json
    rules = json.loads(Path("data/rules.json").read_text(encoding="utf-8"))
    assert "spell_cast" in rules["audio_tracks"]
    assert Path(rules["audio_tracks"]["spell_cast"]).is_file()

    app = SauengardApp(width=1280, height=760)
    try:
        app.engine.new_game("Aldric", skip_intro=True)
        app.splash_active = False
        p = app.engine.player
        assert p is not None
        p.first_descent_done = True
        p.town_portal_exists = True
        town = app.engine.town

        # 2. WASD / passive walking over Chemist doorway & active Town Portal NEVER auto-opens or warps
        chem = town.building_by_action("chemist")
        assert chem is not None
        chem_door = chem.door_tiles[0]
        p.town_x, p.town_y = chem_door[0], chem_door[1] + 1
        app.town_renderer.snap_to_player(app.engine)
        app.engine.move("north")
        assert (p.town_x, p.town_y) == chem_door
        assert app.engine.mode == GameMode.TOWN and app.engine.current_prompt is None

        # Pressing Enter while standing at the doorway DOES open Jahns's Apothecary
        assert app._interact_adjacent_world() is True
        assert app.engine.mode == GameMode.PROMPT and app.engine.current_prompt is not None
        assert app.engine.current_prompt.kind == "chemist"
        app.engine.respond(app.engine.current_prompt.options[-1].key)
        assert app.engine.mode == GameMode.TOWN

        # Stepping passively onto portal_tile stays in TOWN; pressing Enter on/beside it enters dungeon
        pt = town.portal_tile
        p.town_x, p.town_y = pt[0], pt[1] + 1
        app.engine.move("north")
        assert (p.town_x, p.town_y) == pt
        assert app.engine.mode == GameMode.TOWN and p.town_portal_exists is True
        assert app._interact_adjacent_world() is True
        assert app.engine.mode == GameMode.EXPLORING and p.in_town is False

        # Return to town with an active portal and verify explicit click walks to portal & enters on arrival
        app._town_portal_fx = None
        app.engine.pending_town_portal_fx = None
        app.engine._place_in_town((pt[0], pt[1] + 2))
        app.engine.mode = GameMode.TOWN
        p.in_town = True
        p.town_portal_exists = True
        app.town_renderer.snap_to_player(app.engine)
        app.render_frame()
        px, py = app.town_renderer.tile_to_screen(app.viewport, town, pt[0], pt[1])
        click_pos = (px + app.town_renderer.ts // 2, py + app.town_renderer.ts // 2)
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=click_pos))
        assert app._pending_town_action == "portal" and app.path_queue
        for _ in range(40):
            app.update(0.05)
            if app.engine.mode == GameMode.EXPLORING:
                break
        assert app.engine.mode == GameMode.EXPLORING

        # 3. Hold-LMB steering in the cemetery routes monotonically around walls/lanterns with ZERO ping-pong
        app._town_portal_fx = None
        app.engine.pending_town_portal_fx = None
        app.engine._place_in_town((10, 24))
        app.engine.mode = GameMode.TOWN
        p.in_town = True
        app.town_renderer.snap_to_player(app.engine)
        app.render_frame()
        tx, ty = 12, 28  # inside cemetery past the north wall & gate (within viewport)
        sx, sy = app.town_renderer.tile_to_screen(app.viewport, town, tx, ty)
        hold_pos = (sx + app.town_renderer.ts // 2, sy + app.town_renderer.ts // 2)
        assert app.viewport.collidepoint(hold_pos)
        monkeypatch.setattr(pygame.mouse, "get_pressed", lambda num_buttons=3: (1, 0, 0))
        monkeypatch.setattr(pygame.mouse, "get_pos", lambda: hold_pos)
        app._mouse_hold_active = True
        app._mouse_hold_moved = True
        trail: list[tuple[int, int]] = [(p.town_x, p.town_y)]
        for _ in range(180):
            app.update(0.05)
            cur = (p.town_x, p.town_y)
            if cur != trail[-1]:
                trail.append(cur)
                if cur == (tx, ty):
                    break
            sx, sy = app.town_renderer.tile_to_screen(app.viewport, town, tx, ty)
            hold_pos = (sx + app.town_renderer.ts // 2, sy + app.town_renderer.ts // 2)
        assert app.engine.mode == GameMode.TOWN
        assert trail[-1] == (tx, ty), f"Expected hero to reach {(tx, ty)}, got {trail}"
        for i in range(len(trail) - 2):
            assert not (trail[i] == trail[i + 2] and trail[i] != trail[i + 1]), f"Ping-pong oscillation detected: {trail}"
        assert (9, 25) in trail, f"Expected hero to route cleanly through cemetery gate (9, 25), got {trail}"
    finally:
        pygame.quit()



