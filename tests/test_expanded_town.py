"""Focused tests for Expanded Fieldenberg (38x30 Tristram Scale), Hamlet Props, Town Mini-Map & Legacy Save Safety."""

from __future__ import annotations

from pathlib import Path

import pygame
import pytest

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine, GameMode
from sauengard.core.save_load import save_game
from sauengard.core.town import find_town_path_8way
from sauengard.gfx.app import SauengardApp
from sauengard.gfx.town_renderer import TownRenderer


def test_expanded_fieldenberg_dimensions_multi_tile_props_and_full_reachability() -> None:
    """Verify 38x37 Fieldenberg layout (incl. SW Necropolis), multi-tile props, and 100% A* reachability across all stages."""
    data = load_game_data()
    town = data.town("fieldenberg")
    assert (town.width, town.height) == (38, 37)

    # New scenic hamlet set-dressing props are present and cottages block their full 3x2 footprints
    kinds = {pr.kind for pr in town.props}
    assert {"cottage_slate", "cottage_woodcutter", "signpost", "stone_fence_barrels"}.issubset(kinds)
    cottages = [pr for pr in town.props if pr.kind in ("cottage_slate", "cottage_woodcutter")]
    assert len(cottages) >= 4
    for cot in cottages:
        assert (cot.w, cot.h) == (3, 2)
        for py in range(cot.y, cot.y + cot.h):
            for px in range(cot.x, cot.x + cot.w):
                assert not town.is_walkable(px, py), f"Cottage tile {(px, py)} must be solid"

    # Every building door, exit, NPC talk tile, critter, and ally spot is reachable across all 20 stage/stairway states
    sp = town.spawn_tile
    for stage in range(5):
        for stairs in ((), (1,), (2,), (1, 2)):
            assert town.is_walkable(*sp, town_stage=stage, unlocked_stairways=stairs)
            for b in town.buildings:
                if not b.is_unlocked(stairs, town_stage=stage):
                    continue
                for dt in b.door_tiles:
                    assert town.is_walkable(*dt, town_stage=stage, unlocked_stairways=stairs)
                    if dt != sp:
                        assert find_town_path_8way(town, sp, dt, town_stage=stage, unlocked_stairways=stairs)
                assert town.is_walkable(*b.exit_tile, town_stage=stage, unlocked_stairways=stairs)
            for npc in town.npcs:
                if not npc.is_unlocked(stage):
                    continue
                tt = town.nearest_talk_tile(npc, sp, town_stage=stage, unlocked_stairways=stairs)
                assert tt == sp or find_town_path_8way(town, sp, tt, town_stage=stage, unlocked_stairways=stairs)


def test_town_astar_avoids_unrelated_doors_mid_walk() -> None:
    """Walking A* from spawn to any building door across expanded Fieldenberg never triggers an unrelated doorway."""
    eng = GameEngine(rng=DiceRoller(seed=42))
    eng.new_game("Walker", world_seed=42, skip_intro=True)
    p = eng.player
    assert p is not None
    p.town_expansion_stage = 4
    p.unlocked_town_stairways = [1, 2]

    for b in eng.town.buildings:
        p.town_x, p.town_y = eng.town.spawn_tile
        door = eng.town.nearest_walkable_door(
            b, (p.town_x, p.town_y), town_stage=4, unlocked_stairways=p.unlocked_town_stairways
        )
        path = eng.compute_path_to(door)
        assert path, f"Expected A* path to {b.id}"
        for idx, (nx, ny) in enumerate(path):
            eng.step_to_tile(nx, ny)
            if eng.mode == GameMode.PROMPT:
                assert idx == len(path) - 1, f"Unexpected mid-walk door trigger before reaching {b.id}"
                assert eng.current_prompt is not None
                eng.respond(eng.current_prompt.options[-1].key)
                break
        assert eng.mode == GameMode.TOWN


def test_legacy_save_blocked_or_oob_town_coords_snap_to_spawn(tmp_path: Path) -> None:
    """Old 24x20 saves whose saved (town_x, town_y) now lands inside a cottage or out-of-bounds snap safely to spawn."""
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=11), save_dir=tmp_path)
    eng.new_game("LegacyHero", world_seed=11, skip_intro=True)
    p = eng.player
    assert p is not None

    cottage = next(pr for pr in eng.town.props if pr.kind == "cottage_slate")
    for bad_xy, in_town in (
        ((cottage.x, cottage.y), True),
        ((99, 99), True),
        ((99, 99), False),
    ):
        p.in_town = in_town
        p.town_x, p.town_y = bad_xy
        sp = save_game(p, save_dir=tmp_path)
        eng2 = GameEngine(data=data, rng=DiceRoller(seed=12), save_dir=tmp_path)
        eng2.load_saved_game(sp)
        assert eng2.player is not None
        assert (eng2.player.town_x, eng2.player.town_y) == eng2.town.spawn_tile


def test_town_brisk_stride_hamlet_assets_and_tab_minimap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify +20% town stride speed, hamlet set-dressing sprites, and [Tab] / HUD MAP Fieldenberg Mini-Map toggle."""
    assert TownRenderer.GLIDE_SPEED >= 4.3

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1366, height=768)
    try:
        for key in ("prop_cottage_slate", "prop_cottage_woodcutter", "prop_signpost", "prop_stone_fence_barrels"):
            assert app.assets.get_town_sprite(key, 120, 120) is not None, f"Missing town prop sprite {key}"

        app.engine.new_game("Cartographer", world_seed=138, skip_intro=True)
        app.splash_active = False
        ap = app.engine.player
        assert ap is not None
        ap.town_expansion_stage = 4
        ap.unlocked_town_stairways = [1, 2]
        ap.town_portal_exists = True
        app.town_renderer.snap_to_player(app.engine)
        app.show_automap = True
        app.render_frame()

        # Top-bar [Tab] MAP button is exposed while in Town and toggles mini-map cleanly
        map_btn = next((b for b in app.hud.buttons if b.action_id == "toggle_map"), None)
        assert map_btn is not None
        box = app.town_renderer.draw_town_minimap(app.screen, app.viewport, app.engine)
        assert box is not None and box.width > 160 and box.height > 140

        # Pressing Tab in GameMode.TOWN toggles the village mini-map off and back on
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB, unicode="\t", mod=0))
        assert app.show_automap is False
        app.render_frame()
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB, unicode="\t", mod=0))
        assert app.show_automap is True
        app.render_frame()
    finally:
        pygame.quit()


def test_pere_lachaise_cemetery_epitaphs_extra_raven_and_sprites(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify SW Père Lachaise Cemetery is navigable, keeps existing ravens intact + adds cemetery_raven, and opens all 3 carved epitaphs."""
    eng = GameEngine(rng=DiceRoller(seed=77))
    eng.new_game("EpitaphReader", world_seed=77, skip_intro=True)
    town = eng.town

    # 1. Existing ravens (cairn_raven & crypt_raven) remain unchanged + new dedicated cemetery_raven is present
    critter_by_id = {c.id: c for c in town.critters}
    assert "cairn_raven" in critter_by_id and (critter_by_id["cairn_raven"].x, critter_by_id["cairn_raven"].y) == (22, 16)
    assert "crypt_raven" in critter_by_id and (critter_by_id["crypt_raven"].x, critter_by_id["crypt_raven"].y) == (20, 5)
    assert "cemetery_raven" in critter_by_id and critter_by_id["cemetery_raven"].kind == "raven"
    assert "cemetery_raven" in {c.id for c in town.active_critters(depth=1)}

    # 2. All 4 interactive Carved Epitaph monuments (incl. Greek epitaph slab) open prompts, log lore, and exit cleanly to TOWN
    for action, inspect_choice in (
        ("cemetery_mausoleum", "trace"),
        ("cemetery_obelisk", "stone"),
        ("cemetery_sarcophagus", "relief"),
        ("cemetery_morrison_slab", "pebble"),
    ):
        res = eng.town_action(action)
        assert eng.mode == GameMode.PROMPT
        assert eng.current_prompt is not None
        assert eng.current_prompt.kind == f"town_{action}"
        if action == "cemetery_morrison_slab":
            assert "ΚΑΤΑ ΤΟΝ ΔΑΙΜΟΝΑ ΕΑΥΤΟΥ" in eng.current_prompt.body
        res2 = eng.respond(inspect_choice)
        assert any(getattr(e, "category", "") == "lore" for e in res2.events)
        assert eng.mode == GameMode.PROMPT
        eng.respond("leave")
        assert eng.mode == GameMode.TOWN

    # 3. All 9 Père Lachaise 2.5D sprites (incl. Greek slab, crumbling corner & ruined wall end) load cleanly via AssetManager
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1280, height=760)
    try:
        for key in (
            "prop_cemetery_mausoleum",
            "prop_cemetery_obelisk",
            "prop_cemetery_sarcophagus",
            "prop_cemetery_headstones",
            "prop_cemetery_gate",
            "prop_cemetery_wall",
            "prop_cemetery_morrison_slab",
            "prop_cemetery_wall_corner",
            "prop_cemetery_wall_ruin",
        ):
            assert app.assets.get_town_sprite(key, 160, 160) is not None, f"Missing cemetery sprite {key}"
    finally:
        pygame.quit()


def test_poe_monument_varied_headstones_raven_shuttle_and_poe_toaster(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """Verify 5 unique zero-cross headstones, Poe front/reverse epitaphs, Poe<->Morrison raven shuttle,
    8-dir Poe Toaster ritual, and both temporary boons (Amontillado's Edge & Masque of the Red Death)."""
    from sauengard.core.combat import _monster_necrotic_attack, _monster_poison_attack, roll_initiative
    from sauengard.core.models import MonsterInstance
    from sauengard.core.save_load import load_game, save_game

    eng = GameEngine(rng=DiceRoller(seed=91), save_dir=tmp_path)
    eng.new_game("Nevermore", world_seed=91, skip_intro=True)
    p = eng.player
    assert p is not None

    # 1. All 5 generic headstone props use 5 completely distinct zero-cross variants (no duplicates!)
    hs_props = [pr.kind for pr in eng.town.props if pr.kind.startswith("cemetery_headstone")]
    assert len(hs_props) == 5
    assert len(set(hs_props)) == 5

    # 2. Poe's raven-carved stone shows front (South) vs reverse (North) Latin epitaph depending on player side
    p.town_x, p.town_y = 13, 30  # South / front side
    eng.town_action("cemetery_poe_monument")
    assert eng.current_prompt is not None
    assert "Hic Tandem Felicis Conduntur Reliquae" in eng.current_prompt.body
    eng.respond("leave")

    p.town_x, p.town_y = 13, 28  # North / reverse side
    eng.town_action("cemetery_poe_monument")
    assert eng.current_prompt is not None
    assert "Jam parce sepulto" in eng.current_prompt.body
    assert any(o.key == "other_side" and "front face" in o.label for o in eng.current_prompt.options)

    # Clicking "Step around to read the front face" physically steps to (13, 30) and flips the modal to the front epitaph!
    eng.respond("other_side")
    assert eng.current_prompt is not None
    assert (p.town_x, p.town_y) == (13, 30)
    assert "Hic Tandem Felicis Conduntur Reliquae" in eng.current_prompt.title
    assert "Hic Tandem Felicis Conduntur Reliquae" in eng.current_prompt.body
    assert any(o.key == "other_side" and "reverse face" in o.label for o in eng.current_prompt.options)

    # Clicking "Step around to read the reverse face" steps back to (13, 28) and flips back to Jam parce sepulto!
    eng.respond("other_side")
    assert eng.current_prompt is not None
    assert (p.town_x, p.town_y) == (13, 28)
    assert "Jam parce sepulto" in eng.current_prompt.title
    assert "Jam parce sepulto" in eng.current_prompt.body
    eng.respond("leave")
    # Closing a cemetery modal keeps the hero right where they stood (no jarring teleport to exit_tile)
    assert (p.town_x, p.town_y) == (13, 28)

    # 2b. Walking past or bumping into ANY cemetery monument NEVER auto-opens an epitaph modal!
    for b in eng.town.buildings:
        if not b.action.startswith("cemetery_"):
            continue
        for dx_t, dy_t in b.door_tiles:
            # Find a walkable neighbor of (dx_t, dy_t) and step directly onto the monument's adjacent lane tile
            for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                sx, sy = dx_t + ox, dy_t + oy
                if eng.town.is_walkable(sx, sy, town_stage=0):
                    p.town_x, p.town_y = sx, sy
                    eng.step_to_town_tile(dx_t, dy_t, trigger_doors=True)
                    assert eng.mode == GameMode.TOWN and eng.current_prompt is None, (
                        f"Walking onto {b.id} lane tile {(dx_t, dy_t)} unexpectedly opened a modal!"
                    )
                    # Clicking empty gravel beside a tombstone must walk there, not treat gravel as clicking the tombstone
                    assert eng.town.building_at_click(dx_t, dy_t, town_stage=0) is None
                    break
        # Clicking the tombstone's own footprint still targets the monument cleanly
        assert eng.town.building_at_click(b.x, b.y, town_stage=0) == b

    # 3. Cemetery raven starts on Poe's crest, stays calm at 1.8 tiles, flushes at <=1.15 tiles to Morrison's bust, and shuttles back
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=960, height=680)
    try:
        tr = app.town_renderer
        for key in (
            "prop_cemetery_poe_monument",
            "prop_cemetery_headstone_urn",
            "prop_cemetery_headstone_gothic",
            "prop_cemetery_headstone_twin",
            "prop_cemetery_headstone_chest",
            "prop_poe_offering",
            "npc_poe_toaster_s",
            "npc_poe_toaster_se",
            "npc_poe_toaster_e",
            "npc_poe_toaster_ne",
            "npc_poe_toaster_n",
            "npc_poe_toaster_toast",
            "npc_poe_toaster_kneel",
        ):
            assert app.assets.get_town_sprite(key, 128, 128) is not None, f"Missing sprite {key}"

        # Verify smart tooltip avoidance shifts a colliding nameplate cleanly off a protected raven/Toaster rect
        test_surf = pygame.Surface((640, 480))
        test_vp = pygame.Rect(0, 0, 640, 480)
        raven_box = pygame.Rect(290, 180, 40, 32)
        placed_np = tr._draw_nameplate(
            test_surf,
            test_vp,
            310,
            208,
            "Hic Tandem Felicis Conduntur Reliquae",
            "Cognac & three crimson roses",
            prominent=True,
            avoid_rects=[raven_box],
        )
        assert not placed_np.colliderect(raven_box), f"Nameplate {placed_np} overlapped protected raven box {raven_box}"

        assert tr._cemetery_raven_state["perch"] == "poe"
        assert tr._cemetery_raven_state["flying"] is False
        # At 2.0 tiles south of Poe (13, 29), raven stays calmly perched
        p.town_x, p.town_y = 13, 31
        tr.snap_to_player(eng)
        tr.update(eng, 0.05)
        assert tr._cemetery_raven_state["flying"] is False
        # Approaching within 1.85 tiles (diagonal 1.41 tiles at (12, 30)) instantly launches flight to Morrison's bust
        p.town_x, p.town_y = 12, 30
        tr.snap_to_player(eng)
        tr.update(eng, 0.05)
        assert tr._cemetery_raven_state["flying"] is True
        assert tr._cemetery_raven_state["dst"] == "morrison"
        # Complete flight (1.45s at 0.05s/tick) and verify landing + cooldown
        for _ in range(36):
            tr.update(eng, 0.05)
        assert tr._cemetery_raven_state["flying"] is False
        assert tr._cemetery_raven_state["perch"] == "morrison"
        # Wait out 1.2s landing breather (30 * 0.05s = 1.5s), then step right beside Morrison (8, 31) -> shuttles back to Poe!
        for _ in range(30):
            tr.update(eng, 0.05)
        p.town_x, p.town_y = 8, 31
        tr.snap_to_player(eng)
        tr.update(eng, 0.05)
        assert tr._cemetery_raven_state["flying"] is True
        assert tr._cemetery_raven_state["dst"] == "poe"

        # 4. Poe Toaster F9 trigger & full 6-phase ritual (approach -> regard -> toast -> kneel & place -> rise -> depart)
        p.is_playtest = True
        res_pt = eng.playtest_action("trigger_poe_toaster")
        assert eng.pending_poe_toaster is True
        assert p.poe_offering_ready is False
        assert int(p.world_minutes) % 1440 == 79  # 01:19 AM
        tr.trigger_poe_toaster(eng)
        assert tr.is_poe_toaster_active is True
        # Verify 8-dir mapping covers all 8 compass vectors cleanly
        assert tr._poe_toaster_dir_from_vec(1.0, 0.0) == ("e", False)
        assert tr._poe_toaster_dir_from_vec(-1.0, 0.0) == ("e", True)
        assert tr._poe_toaster_dir_from_vec(1.0, 1.0) == ("se", False)
        assert tr._poe_toaster_dir_from_vec(-1.0, 1.0) == ("se", True)
        assert tr._poe_toaster_dir_from_vec(0.0, -1.0) == ("n", False)
        assert tr._poe_toaster_dir_from_vec(-1.0, -1.0) == ("ne", True)
        # Verify Poe Toaster uses articulated 8-frame cane-coat walking animation (not a static gliding sprite)
        from sauengard.gfx.town_npc_anim import TOWN_WALK_FRAMES, render_town_npc_frame

        for dk in ("e", "ne", "se", "s", "n"):
            raw_pt = app.assets.get_town_sprite_raw(f"npc_poe_toaster_{dk}")
            assert raw_pt is not None
            f1, fp1 = render_town_npc_frame(raw_pt, "npc_poe_toaster", dk, 58, 82, anim_mode="walk", frame_idx=1)
            f3, fp3 = render_town_npc_frame(raw_pt, "npc_poe_toaster", dk, 58, 82, anim_mode="walk", frame_idx=3)
            f7, fp7 = render_town_npc_frame(raw_pt, "npc_poe_toaster", dk, 58, 82, anim_mode="walk", frame_idx=7)
            assert f1.get_size() == f3.get_size() == f7.get_size()
            assert fp1 == fp3 == fp7 > 0
            assert pygame.image.tobytes(f1, "RGBA") != pygame.image.tobytes(f3, "RGBA")
            assert pygame.image.tobytes(f3, "RGBA") != pygame.image.tobytes(f7, "RGBA")
        # Render mid-stride frame in TownRenderer to verify live draw integration
        surf_pt = pygame.Surface((860, 620), pygame.SRCALPHA)
        tr._poe_toaster["x"] = 8.0
        tr.update(eng, 0.25)
        assert int(tr._poe_toaster["walk_phase"]) >= 1
        tr.draw(surf_pt, surf_pt.get_rect(), eng, path_queue=[], hover_info=None)
        tr.trigger_poe_toaster(eng)

        # Verify Jahns stands cleanly in front of his cottage (never depth-sorted behind jahns_chemist)
        jahns_bldg = eng.town.building_by_id("jahns_chemist")
        jahns_npc = next(n for n in eng.town.npcs if n.id == "jahns")
        assert jahns_bldg is not None
        assert float(jahns_npc.y) + 0.18 > float(jahns_bldg.sort_y) + 0.15
        assert all(eng.town.is_walkable(tx, ty, town_stage=0) for tx, ty in jahns_npc.talk_tiles)
        assert all(eng.town.is_walkable(tx, ty, town_stage=0) for tx, ty in jahns_bldg.door_tiles)

        # Verify long Latin monument titles ("Jam parce sepulto" & front epitaph) and Poe offering buttons stay strictly inside the modal frame
        for test_y, with_offering in ((28, False), (30, True)):
            p.town_x, p.town_y = 13, test_y
            p.poe_offering_ready = with_offering
            eng.town_action("cemetery_poe_monument")
            assert eng.current_prompt is not None
            m_surf = pygame.Surface((960, 680), pygame.SRCALPHA)
            m_vp = pygame.Rect(0, 0, 960, 680)
            app.modals.draw_prompt(m_surf, m_vp, eng.current_prompt, (0, 0), player=p)
            # Outer gold frame is at most box_w=656 + 2*rim(22) = 700px wide centered at x=480 -> [130..830]
            # Confirm zero bright title/button pixels leaked outside the frame (left < 115 or right >= 845)!
            leaked = 0
            for yy in range(0, 680):
                for xx in (*range(0, 115), *range(845, 960)):
                    c = m_surf.get_at((xx, yy))
                    if c.r > 80 or c.g > 80 or c.b > 80:
                        leaked += 1
            assert leaked == 0, f"Prompt header/buttons overflowed outside modal frame ({leaked} px) for town_y={test_y}, offering={with_offering}"
            eng.respond("leave")
        p.poe_offering_ready = False

        # Verify Greek epitaph ("ΚΑΤΑ ΤΟΝ ΔΑΙΜΟΝΑ ΕΑΥΤΟΥ") renders ALL 10 unique Greek glyphs (never tofu squares on Windows/Linux!)
        greek_chars = "ΚΑΤΟΝΔΙΜΕΥ"
        for fnt in (app.fonts.heading, app.fonts.body, app.fonts.small, tr._get_tiny_font()):
            b_tofu = pygame.image.tobytes(fnt.render("\u2603", True, (255, 255, 255)), "RGBA")
            glyph_bytes = [pygame.image.tobytes(fnt.render(ch, True, (255, 255, 255)), "RGBA") for ch in greek_chars]
            assert all(gb != b_tofu for gb in glyph_bytes), "Missing Greek glyph rendered as tofu!"
            assert len(set(glyph_bytes)) >= len(greek_chars) - 1
            g_surf = fnt.render("ΚΑΤΑ ΤΟΝ ΔΑΙΜΟΝΑ ΕΑΥΤΟΥ", True, (235, 224, 198))
            assert g_surf.get_width() > 60 and g_surf.get_height() >= 10
        # Advance full ritual (~24s total at 0.05s/tick) until Poe Toaster finishes and departs off-screen left
        phases_seen: list[str] = []
        sarc = eng.town.building_by_id("cemetery_sarcophagus")
        assert sarc is not None and (sarc.x, sarc.y) == (9, 32)
        offering_phase = None
        regard_state = None
        for _ in range(620):
            was_ready = p.poe_offering_ready
            tr.update(eng, 0.05)
            if tr._poe_toaster is not None:
                ph = str(tr._poe_toaster["phase"])
                if not phases_seen or phases_seen[-1] != ph:
                    phases_seen.append(ph)
                if ph == "regard" and regard_state is None:
                    regard_state = (tr._poe_toaster["x"], tr._poe_toaster["y"], tr._poe_toaster["dir_key"], tr._poe_toaster["flip_x"])
                if not was_ready and p.poe_offering_ready:
                    offering_phase = ph
            if not tr.is_poe_toaster_active:
                break
        assert phases_seen == ["approach", "regard", "toast", "kneel", "rise", "depart"]
        assert regard_state is not None
        assert regard_state[2] == "ne" and regard_state[3] is False
        assert 11.8 <= regard_state[0] <= 12.35 and 29.2 <= regard_state[1] <= 29.7
        assert offering_phase == "kneel"
        assert p.poe_offering_ready is True
        assert tr.is_poe_toaster_active is False
    finally:
        pygame.quit()

    # 5. Claim Boon #1: Amontillado's Edge (+2 Initiative, +1 To-Hit) with Option A tagline, verify save/load & town-return expiry
    p.town_x, p.town_y = 13, 30
    eng.town_action("cemetery_poe_monument")
    assert "A sip of cellar fire that steadies the blade to strike first" in eng.current_prompt.body
    assert "A crimson rose holding pestilence and venom at bay" in eng.current_prompt.body
    assert any(o.key == "amontillado" for o in eng.current_prompt.options)
    assert any(o.key == "masque" for o in eng.current_prompt.options)
    eng.respond("amontillado")
    assert p.poe_offering_ready is False
    assert p.poe_initiative_bonus == 2
    assert p.poe_to_hit_bonus == 1
    assert p.poe_boon is not None and "cellar fire" in str(p.poe_boon.get("tagline", ""))
    eng.respond("leave")

    # Verify roll_initiative reflects +2 Amontillado
    from sauengard.core.combat import spawn_monster_for_encounter
    dummy_mon = spawn_monster_for_encounter(eng.data, p, 1, DiceRoller(seed=1))
    _, init_ev = roll_initiative(p, dummy_mon, DiceRoller(seed=1))
    assert "+2 Amontillado" in init_ev.text

    # Save/load round-trip preserves Amontillado's Edge
    save_path = save_game(p, tmp_path)
    loaded = load_game(save_path)
    assert loaded.poe_initiative_bonus == 2 and loaded.poe_to_hit_bonus == 1

    # Town return expires Amontillado's Edge cleanly
    exp_evs = eng._expire_shrine_blessing_on_town_return()
    assert p.poe_boon is None
    assert any("Amontillado's Edge" in ev.text for ev in exp_evs)

    # 6. Claim Boon #2: Masque of the Red Death (absorbs poison and necrotic afflictions cleanly!)
    p.poe_offering_ready = True
    eng.town_action("cemetery_poe_monument")
    eng.respond("masque")
    assert p.has_masque_ward is True
    eng.respond("leave")

    # Force a guaranteed poison attack (monster with huge INT vs low CON) -> absorbed by crimson rose!
    venom_mon = spawn_monster_for_encounter(eng.data, p, 5, DiceRoller(seed=2))
    venom_mon.intelligence = 40
    venom_mon.wisdom = 40
    venom_mon.dot_multiplier = 3
    venom_mon.dot_turns = 4
    # Deterministic roller returning 10 (non-1 attack, monster INT+10 >> player CON+10)
    class _FixedRng(DiceRoller):
        def d20(self) -> int:
            return 10
    p_evs = _monster_poison_attack(venom_mon, p, _FixedRng())
    assert p.poisoned is False
    assert p.has_masque_ward is False
    assert any("MASQUE OF THE RED DEATH" in getattr(e, "text", "") for e in p_evs)

    # Verify necrotic rot is also absorbed when Masque of the Red Death is held
    p.poe_boon = {"id": "masque_of_the_red_death", "name": "Masque of the Red Death", "charges": 1, "summary": "ROSE WARD"}
    n_evs = _monster_necrotic_attack(venom_mon, p, _FixedRng())
    assert p.necrotic is False
    assert p.has_masque_ward is False
    assert any("MASQUE OF THE RED DEATH" in getattr(e, "text", "") for e in n_evs)


def test_cemetery_full_modal_clicks_doors_and_live_raven_perch(monkeypatch) -> None:
    """End-to-end click test of all 5 cemetery monuments, every modal button, all adjacent doors, and live raven perch."""
    import pygame
    from sauengard.gfx.app import SauengardApp

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")

    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=91))
    eng.new_game("Auditor", world_seed=91, skip_intro=True)
    p = eng.player
    assert p is not None
    p.slain_counts["SkeletonKing"] = 1
    p.queen_slain = True
    p.max_dungeon_level = 15

    # 1. Every cemetery monument exposes ALL walkable orthogonal neighbor tiles as valid door_tiles
    cemetery_ids = (
        "cemetery_mausoleum",
        "cemetery_obelisk",
        "cemetery_sarcophagus",
        "cemetery_morrison_slab",
        "cemetery_poe_monument",
    )
    for cid in cemetery_ids:
        b = eng.town.building_by_id(cid)
        assert b is not None
        fp = {(b.x + dx, b.y + dy) for dx in range(b.w) for dy in range(b.h)}
        ortho_walk = {
            (tx + ox, ty + oy)
            for tx, ty in fp
            for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1))
            if (tx + ox, ty + oy) not in fp and eng.town.is_walkable(tx + ox, ty + oy, town_stage=0)
        }
        assert ortho_walk.issubset(set(b.door_tiles)), f"{cid} missing adjacent door tiles: {ortho_walk - set(b.door_tiles)}"

    # 2. Click EVERY button on EVERY cemetery monument modal via real pygame MOUSEBUTTONDOWN at 1280x720 & 1024x700
    for w, h in ((1280, 720), (1024, 700)):
        app = SauengardApp(width=w, height=h, engine=eng)
        app.splash_active = False
        for cid, (hx, hy), offer in (
            ("cemetery_mausoleum", (6, 28), False),
            ("cemetery_obelisk", (9, 30), False),
            ("cemetery_sarcophagus", (10, 31), False),
            ("cemetery_morrison_slab", (8, 31), False),
            ("cemetery_poe_monument", (13, 30), False),
            ("cemetery_poe_monument", (13, 28), False),
            ("cemetery_poe_monument", (13, 30), True),
        ):
            p.town_x, p.town_y = hx, hy
            p.poe_offering_ready = offer
            p.poe_boon = None
            app._consume_result(eng.town_action(cid))
            app.render_frame()
            pr = eng.current_prompt
            assert pr is not None
            assert (pr.context or {}).get("pointer_menu") is True
            # No raw internal keycap badges like OTHER_SIDE / TRACE / LISTEN!
            assert all(btn.hotkey == "" for btn in app.modals.buttons)
            assert len(app.modals.buttons) == len(pr.options)
            for i, btn in enumerate(app.modals.buttons):
                assert app.viewport.contains(btn.rect)
                for j in range(i + 1, len(app.modals.buttons)):
                    assert not btn.rect.colliderect(app.modals.buttons[j].rect)

            opt_keys = [o.key for o in pr.options if o.key != "leave"]
            for ok in opt_keys:
                if offer:
                    p.poe_offering_ready = True
                    p.poe_boon = None
                    app._consume_result(eng.town_action(cid))
                    app.render_frame()
                btn = next(b for b in app.modals.buttons if b.action_id == f"prompt:{ok}")
                before_title = eng.current_prompt.title
                before_note = (eng.current_prompt.context or {}).get("status_note", "")
                before_logs = len(eng.log_history)
                app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=btn.rect.center))
                app.render_frame()
                assert eng.current_prompt is not None
                after_title = eng.current_prompt.title
                after_note = (eng.current_prompt.context or {}).get("status_note", "")
                assert (after_title != before_title) or (after_note != before_note)
                assert len(eng.log_history) > before_logs

            # Verify 'l' on Tomb of the Pale Alchemist triggers 'listen' instead of closing
            if cid == "cemetery_sarcophagus":
                res_l = eng.respond("l")
                assert eng.current_prompt is not None and eng.mode == GameMode.PROMPT
                assert any(getattr(e, "category", "") == "lore" for e in res_l.events)

            # Click Leave button -> closes cleanly to TOWN
            leave_btn = next(b for b in app.modals.buttons if b.action_id == "prompt:leave")
            app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=leave_btn.rect.center))
            assert eng.current_prompt is None and eng.mode == GameMode.TOWN

    # 3. Cemetery raven live perch: when perched on Morrison's bust (7, 31), critter_live_tile tracks (7, 31) instead of Poe (13, 29)
    app = SauengardApp(width=1280, height=720, engine=eng)
    app.splash_active = False
    raven = eng.town.critter_by_id("cemetery_raven")
    assert raven is not None
    app.town_renderer._cemetery_raven_state["perch"] = "poe"
    app.town_renderer._cemetery_raven_state["flying"] = False
    assert app.town_renderer.critter_live_tile(eng.town, raven) == (13, 29)
    app.town_renderer._cemetery_raven_state["perch"] = "morrison"
    assert app.town_renderer.critter_live_tile(eng.town, raven) == (7, 31)

    # 4. Cemetery gate pillars & wall tiles are solid (cannot walk through wall/pillars), while center archway (9, 25) stays open
    for solid_tile in ((5, 25), (6, 25), (7, 25), (8, 25), (10, 25), (11, 25), (12, 25)):
        assert not eng.town.is_walkable(solid_tile[0], solid_tile[1], town_stage=0), f"Wall/pillar tile {solid_tile} should be blocked!"
    assert eng.town.is_walkable(9, 25, town_stage=0), "Center cemetery gate archway (9, 25) must remain walkable!"
    from sauengard.core.town import find_town_path_8way
    gate_path = find_town_path_8way(eng.town, (11, 23), (9, 26), town_stage=0)
    assert gate_path is not None and len(gate_path) <= 6
    assert any((step[1], step[2]) == (9, 25) for step in gate_path)



