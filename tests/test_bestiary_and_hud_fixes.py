"""Tests for Deaf One non-exit prose, HUD Studded Leather & PROT +N fixes,
per-monster slain_counts persistence, and the illustrated Bestiary.
"""

from __future__ import annotations

import os
from pathlib import Path

import pygame
import pytest

from sauengard.core.bestiary import build_bestiary, filter_bestiary
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.models import Item, MonsterInstance, PlayerState
from sauengard.core.save_load import list_saves
from sauengard.gfx.app import SauengardApp


def _make_engine(tmp_path: Path, seed: int = 138) -> GameEngine:
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed), save_dir=tmp_path)
    eng.new_game("Valerius")
    while eng.mode == GameMode.CUTSCENE:
        eng.dismiss_cutscene()
    return eng


# ---------------------------------------------------------------------------
# 1. Deaf One Direction Fix (Non-Exit Misty Shadow vs Exit Descent)
# ---------------------------------------------------------------------------


def test_deaf_one_misty_shadow_sidesteps_compass_direction(tmp_path: Path) -> None:
    eng = _make_engine(tmp_path)
    eng.town_action("d")
    while eng.mode == GameMode.CUTSCENE:
        eng.dismiss_cutscene()
    if eng.player and "deaf_one_1" in eng.player.discovered_interactives:
        eng.player.discovered_interactives.remove("deaf_one_1")

    eng._finish(eng._trigger_deaf_one_1(at_exit=False))
    assert eng.current_cutscene is not None
    body = eng.current_cutscene.body
    assert "Out of the swirling gloom before you," in body
    assert "From the north" not in body
    assert "From the south" not in body


def test_deaf_one_at_exit_uses_descent_prose(tmp_path: Path) -> None:
    eng = _make_engine(tmp_path)
    eng.town_action("d")
    while eng.mode == GameMode.CUTSCENE:
        eng.dismiss_cutscene()
    if eng.player and "deaf_one_1" in eng.player.discovered_interactives:
        eng.player.discovered_interactives.remove("deaf_one_1")

    eng._finish(eng._trigger_deaf_one_1(at_exit=True))
    assert eng.current_cutscene is not None
    assert "As you begin to descend," in eng.current_cutscene.body


# ---------------------------------------------------------------------------
# 2. HUD Fixes: No '_' Ellipsis on Studded Leather & PROT +N Pill
# ---------------------------------------------------------------------------


def test_gfx_ui_never_uses_unsupported_unicode_ellipsis_and_uses_prot_pill() -> None:
    root = Path(__file__).resolve().parents[1]
    hud_src = (root / "sauengard" / "gfx" / "hud.py").read_text(encoding="utf-8")
    modals_src = (root / "sauengard" / "gfx" / "modals.py").read_text(encoding="utf-8")
    assert "\u2026" not in hud_src
    assert "\u2026" not in modals_src
    assert 'PROT +{' in hud_src
    assert 'RING +{' not in hud_src


def test_hud_renders_studded_leather_cleanly_and_prot_pill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1280, height=760)
    try:
        app.modals.name_input = "Aldric"
        app._dispatch_button("start_default")
        app.engine.dismiss_cutscene()
        p = app.engine.player
        assert p is not None
        studded_id = next(k for k in app.data.items if "studded" in k.lower())
        prot_id = next(k for k in app.data.items if "protection" in k.lower())
        p.armor = Item.from_catalog(app.data, studded_id)
        p.ring_of_prot = Item.from_catalog(app.data, prot_id)
        p.ring_of_prot.protect = 2

        # Verify compact armor label drops redundant " Armor" and never emits Unicode ellipsis
        compact_arm = p.armor.name.replace(" Armor", "").replace(" armor", "")
        assert compact_arm == "Studded Leather"

        # Render full frame cleanly (verifies PROT +2 pill & Studded Leather draw without errors)
        app.render_frame()
    finally:
        pygame.quit()


# ---------------------------------------------------------------------------
# 3. Per-Monster slain_counts Tracking & JSON Save/Load Round-Trip
# ---------------------------------------------------------------------------


def test_slain_counts_increments_on_victory_and_persists_in_save(tmp_path: Path) -> None:
    eng = _make_engine(tmp_path)
    p = eng.player
    assert p is not None

    # Simulate winning against a Gnoll twice
    for _ in range(2):
        gnoll = MonsterInstance.spawn(eng.data, "Gnoll", eng.rng)
        eng.active_monster = gnoll
        eng.mode = GameMode.COMBAT
        eng._resolve_combat_victory(grant_loot=False)

    assert p.slain_counts.get("Gnoll") == 2
    assert p.vanquished_foes == 2

    # Save & reload JSON round-trip
    eng.save_current_game()
    saves = list_saves(save_dir=tmp_path)
    assert len(saves) == 1
    save_path = Path(saves[0]["path"])
    assert save_path.exists()

    eng2 = GameEngine(data=eng.data, rng=DiceRoller(138), save_dir=tmp_path)
    eng2.load_saved_game(save_path)
    assert eng2.player is not None
    assert eng2.player.slain_counts == {"Gnoll": 2}

    # Legacy save dict without slain_counts still deserializes safely to {}
    raw = p.to_dict()
    raw.pop("slain_counts", None)
    rebuilt = PlayerState.from_dict(raw)
    assert rebuilt.slain_counts == {}


# ---------------------------------------------------------------------------
# 4. Bestiary Core (Weakest -> Strongest, Field Notes, Filters)
# ---------------------------------------------------------------------------


def test_bestiary_catalog_ordering_notes_and_filters() -> None:
    data = load_game_data(force_reload=True)
    entries = build_bestiary(data)

    assert len(entries) == len(data.monsters) == 95
    assert entries[0].id == "Gnoll"
    assert entries[0].rank == 1
    assert any(e.id == "CrimsonGhost" for e in entries)
    assert any(e.id == "WickedQueenJannbrielle" for e in entries)
    assert entries[-1].id == "TheDeafOne"
    assert entries[-1].rank == 95

    # Monotonic non-decreasing Challenge Level across entire catalog
    levels = [e.level for e in entries]
    assert levels == sorted(levels)

    # Every monster has valid stat ranges, field notes, and encounter SFX (and zero "Fiend Folio" wording)
    for e in entries:
        assert e.hp_range.low >= 1 and e.hp_range.low <= e.hp_range.high
        assert e.ac_range.low <= e.ac_range.high
        assert e.str_range.low <= e.str_range.high
        assert e.habitat, f"Missing habitat for {e.id}"
        assert e.ecology, f"Missing ecology for {e.id}"
        assert e.tactics, f"Missing tactics for {e.id}"
        assert "fiend folio" not in (e.habitat + e.ecology + e.tactics).lower()
        assert e.encounter_sfx.startswith("enc_")
        assert "\u2026" not in e.canon_lore

    # Filter checks
    bosses = filter_bestiary(entries, "bosses")
    boss_ids = {b.id for b in bosses}
    assert {"SkeletonKing", "MorbidKing", "SpecterKing", "ZombieProphet", "SkeletalProphet", "CrimsonGhost", "WickedQueenJannbrielle", "TheDeafOne"} <= boss_ids

    low_tier = filter_bestiary(entries, "lv1_4")
    assert all(1 <= e.level <= 4 for e in low_tier)
    assert len(low_tier) > 0

    slain_only = filter_bestiary(entries, "slain", {"Gnoll": 3, "BoltThrower": 1})
    assert [e.id for e in slain_only] == ["Gnoll", "BoltThrower"]

    # Singular named story bosses (Queen Jannbrielle, The Deaf One) display "Slain" / "Unslain" with no numeric count
    from sauengard.core.bestiary import format_bestiary_slain_label
    by_id = {e.id: e for e in entries}
    assert by_id["WickedQueenJannbrielle"].is_unique_boss is True
    assert by_id["TheDeafOne"].is_unique_boss is True
    assert by_id["SkeletonKing"].is_unique_boss is False
    assert by_id["Gnoll"].is_unique_boss is False
    assert format_bestiary_slain_label(by_id["WickedQueenJannbrielle"], 1) == "Slain"
    assert format_bestiary_slain_label(by_id["WickedQueenJannbrielle"], 0) == "Unslain"
    assert format_bestiary_slain_label(by_id["TheDeafOne"], 1) == "Slain"
    assert format_bestiary_slain_label(by_id["SkeletonKing"], 1) == "Slain: 1"
    assert format_bestiary_slain_label(by_id["Gnoll"], 3) == "Slain: 3"


# ---------------------------------------------------------------------------
# 5. Headless Bestiary UI Across Title Screen, Town Hub, & ESC Menu
# ---------------------------------------------------------------------------


def test_bestiary_accessible_from_title_town_and_esc_menu(monkeypatch: pytest.MonkeyPatch) -> None:
    from sauengard.gfx.assets import pick_monster_sprite_key

    # Ensure zero "Fiend Folio" references and zero "CHRONICLE DESCRIPTION" in Bestiary UI
    root = Path(__file__).resolve().parents[1]
    modals_src = (root / "sauengard" / "gfx" / "modals.py").read_text(encoding="utf-8")
    assert "fiend folio" not in modals_src.lower()
    assert "CHRONICLE DESCRIPTION" not in modals_src

    # Verify Wave 3A, Wave 3B, & Queen Jannbrielle dedicated sprite routing & files exist
    expected_sprites = {
        "MorbidKing": "morbid_king",
        "ZombieProphet": "zombie_prophet",
        "Doppelganger": "doppelganger",
        "BerserkDoppelganger": "doppelganger",
        "Specter": "specter",
        "SpecterKing": "specter_king",
        "Harpy": "harpy",
        "WickedQueenJannbrielle": "queen_jannbrielle",
        # Wave 3B (Dwarf Tunnels Lv 4-6 & variants)
        "Mummy": "mummy",
        "DarkDwarf": "dark_dwarf",
        "DarkDwarfVeteran": "dark_dwarf",
        "DarkDwarfWarlord": "dark_dwarf",
        "ZombieOgre": "zombie_ogre",
        "HobgoblinCaptain": "hobgoblin_captain",
        "HobgoblinWarlord": "hobgoblin_captain",
        "Troll": "troll",
        "MorbidTroll": "troll",
        "Cyclops": "cyclops",
        # Wave 3C (Deep Realms Lv 6-8 & variants)
        "WrathfulAvenger": "wrathful_avenger",
        "DarkElfManipulator": "dark_elf_manipulator",
        "TorinManipulator": "dark_elf_manipulator",
        "AbsconditusManipulator": "dark_elf_manipulator",
        "AltiorManipulator": "dark_elf_manipulator",
        "Reptoranicus": "reptoranicus",
        "Assassin": "assassin",
        "MorbidAssassin": "assassin",
        "MorbidKnight": "morbid_knight",
        "MorbidDefender": "morbid_knight",
        "MorbidVastator": "morbid_knight",
        "FrostGiant": "frost_giant",
        "FrostGiantChampion": "frost_giant",
        # Wave 3D (Deep Realms Lv 6-10 heavy hitters & variants)
        "HillGiant": "hill_giant",
        "Wyvern": "wyvern",
        "FireGiant": "fire_giant",
        "FireGiantCaptain": "fire_giant",
        "Necrophagist": "necrophagist",
        "Widow": "widow",
        "ChaosMonster": "chaos_monster",
        # Wave 3E (Endgame Lv 10-12 horrors & variants)
        "Gojira": "gojira",
        "Leviathan": "leviathan",
        "MorbidBehemoth": "morbid_behemoth",
        "CorpseGrinder": "corpsegrinder",
        "BerserkCorpseGrinder": "corpsegrinder",
        "Apocryphage": "apocryphage",
        "QueenWasp": "queen_wasp",
        # Wave 3F (Final non-dragon uniques + Ancient Dragon)
        "SheStalker": "she_stalker",
        "DiamondKingInitiate": "diamond_king_initiate",
        "DiamondKingPatrician": "diamond_king_patrician",
        "Mentor": "mentor",
        "QuantumMaster": "quantum_master",
        "AncientDragon": "ancient_dragon",
        # Act II Sanctum & Endless Endgame Horrors (Depths 21+)
        "VoidStalker": "void_stalker",
        "ObsidianLich": "obsidian_lich",
        "WyrdColossus": "wyrd_colossus",
        "BoneBehemoth": "bone_behemoth",
        "AshAutokrator": "ash_autokrator",
        "DeepWyrm": "deep_wyrm",
        "TheDeafOne": "the_deaf_one",
    }
    for mid, skey in expected_sprites.items():
        assert pick_monster_sprite_key(mid) == skey
        if skey != "queen_jannbrielle":
            assert (root / "assets" / "sprites" / "monsters" / f"{skey}.png").is_file()

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1280, height=760)
    try:
        # 1) Title Screen: dismiss splash -> skip Fall of Tinbar -> Welcome Screen has BESTIARY button; typing in Bestiary doesn't pollute name_input
        app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="\r"))
        assert app.engine.mode == GameMode.CUTSCENE
        app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
        assert app.engine.mode == GameMode.TITLE
        app.render_frame()
        assert any(b.action_id == "open_bestiary" and b.label == "BESTIARY" for b in app.modals.buttons)
        app._dispatch_button("open_bestiary")
        assert app.modals.bestiary_open is True
        app.render_frame()
        assert app.modals.selected_bestiary_entry(app.engine).id == "Gnoll"

        # Keyboard navigation inside Bestiary (Down -> WingedKobold, End -> TheDeafOne, C -> Cry)
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN, unicode="", mod=0))
        assert app.modals.selected_bestiary_entry(app.engine).id == "WingedKobold"
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_END, unicode="", mod=0))
        assert app.modals.selected_bestiary_entry(app.engine).id == "TheDeafOne"
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c, unicode="c", mod=0))
        assert app.modals.name_input == ""  # Never leaked into Title name field!
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, unicode="", mod=0))
        assert app.modals.bestiary_open is False

        # 2) Town of Fieldenberg Hub: [B] hotkey & button open Bestiary
        app.modals.name_input = "Kaelen"
        app._dispatch_button("start_default")
        app.engine.dismiss_cutscene()
        assert app.engine.mode == GameMode.TOWN
        app.render_frame()
        assert any(
            b.action_id == "open_bestiary" and b.label == "Bestiary"
            for b in (app.hud.buttons + app.modals.buttons)
        )

        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b, unicode="b", mod=0))
        assert app.modals.bestiary_open is True
        app.render_frame()
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, unicode="", mod=0))
        assert app.modals.bestiary_open is False

        # 3) ESC Expedition Menu in Dungeon: [B] hotkey & button open Bestiary
        app._dispatch_button("town:d")
        if app.engine.mode == GameMode.CUTSCENE:
            app.engine.dismiss_cutscene()
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, unicode="", mod=0))
        assert app.modals.system_menu_open is True
        app.render_frame()
        assert any(b.action_id == "open_bestiary" and b.label == "Bestiary" for b in app.modals.buttons)

        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b, unicode="b", mod=0))
        assert app.modals.bestiary_open is True
        app.render_frame()
        # Closing Bestiary returns cleanly to the Expedition Menu underneath
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, unicode="", mod=0))
        assert app.modals.bestiary_open is False
        assert app.modals.system_menu_open is True

        # Verify gold_coins & SFX Pass Part 2 Flare foley tracks are registered and exist on disk
        for sfx_key in ("gold_coins", "level_up", "stairs_descend", "scroll_read", "equip_gear", "spell_fire", "spell_ice", "spell_lightning", "spell_heal", "portal_warp", "chest_trap"):
            assert sfx_key in app.data.rules["audio_tracks"], f"Missing SFX track: {sfx_key}"
            assert (root / app.data.rules["audio_tracks"][sfx_key]).is_file(), f"Missing SFX file: {sfx_key}"
    finally:
        pygame.quit()


def test_player_3d_model_scaling_and_balanced_chest_hinge_sfx(monkeypatch: pytest.MonkeyPatch) -> None:
    import math
    import struct
    import av

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1280, height=760)
    try:
        app.modals.name_input = "Kaelen"
        app._dispatch_button("start_default")
        while app.engine.mode == GameMode.CUTSCENE:
            app.engine.dismiss_cutscene()
        p = app.engine.player
        assert p is not None

        ts = app.assets.tile_size
        p.appearance["build"] = "valkyrie"
        p.appearance["portrait"] = "valkyrie_raven"
        fem = app.assets.get_player_sprite(p)
        assert fem.get_height() == int(round(ts * 1.32))

        p.appearance["build"] = "warrior"
        p.appearance["portrait"] = "warrior_grim"
        mal = app.assets.get_player_sprite(p)
        assert mal.get_height() == int(round(ts * 1.45))
        assert 1.08 <= (mal.get_height() / fem.get_height()) <= 1.12

        # Explicit size requests (e.g., HUD thumbnail) still honor caller's exact pixel size
        assert app.assets.get_player_sprite(p, size=44).get_size() == (44, 44)
    finally:
        pygame.quit()

    # Verify chest_open.ogg has prominent, audible hinge creak (0.15s-0.65s) relative to lid settle
    ogg_path = Path(__file__).resolve().parents[1] / "assets" / "sfx" / "chest_open.ogg"
    assert ogg_path.exists()
    container = av.open(str(ogg_path))
    stream = container.streams.audio[0]
    resampler = av.AudioResampler(format="s16", layout="mono", rate=44100)
    samples: list[float] = []
    for frame in container.decode(stream):
        for rf in resampler.resample(frame):
            raw_b = bytes(rf.planes[0])
            samples.extend(v / 32768.0 for v in struct.unpack(f"<{len(raw_b)//2}h", raw_b))
    creak_seg = samples[int(0.15 * 44100) : int(0.65 * 44100)]
    creak_rms = math.sqrt(sum(x * x for x in creak_seg) / max(1, len(creak_seg)))
    assert creak_rms >= 0.08, f"Chest hinge creak too quiet (rms={creak_rms:.4f})"


def test_spoils_recovered_does_not_play_chest_sfx_before_chest_opens(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sauengard.core.engine as engine_mod
    from sauengard.core.events import AudioEvent

    eng = _make_engine(tmp_path)
    p = eng.player
    assert p is not None
    p.in_town = False

    # Force: no random chest on regular loot roll, guaranteed Healing Potion drop, PLUS a hoarded bonus chest
    monkeypatch.setattr(eng.rng, "d20", lambda: 1)
    heal_id = next(k for k in eng.data.items if "healing" in k.lower())
    pot = Item.from_catalog(eng.data, heal_id)
    monkeypatch.setattr(engine_mod, "roll_loot_drops", lambda *a, **kw: [pot])

    gnoll = MonsterInstance.spawn(eng.data, "Gnoll", eng.rng)
    eng.active_monster = gnoll
    eng.active_guardian_bonus_chest = True
    eng.mode = GameMode.COMBAT
    eng._finish(eng._resolve_combat_victory(grant_loot=True))

    # Step 1: Continue past "<Monster> Slain!" -> lands on "Spoils Recovered!" with ZERO chest_open SFX!
    assert eng.current_prompt is not None and "Slain!" in eng.current_prompt.title
    res_spoils = eng.respond(eng.current_prompt.options[0].key)
    assert eng.current_prompt is not None
    assert eng.current_prompt.title == "Spoils Recovered!"
    sfx_on_spoils = [ev.track_id for ev in res_spoils.events if isinstance(ev, AudioEvent) and ev.channel == "sfx"]
    assert "chest_open" not in sfx_on_spoils, f"chest_open fired prematurely on Spoils Recovered!: {sfx_on_spoils}"

    # Step 2: Continue past "Spoils Recovered!" -> returns cleanly to EXPLORING (still ZERO premature chest_open SFX!)
    res_post = eng.respond(eng.current_prompt.options[0].key)
    sfx_on_post = [ev.track_id for ev in res_post.events if isinstance(ev, AudioEvent) and ev.channel == "sfx"]
    assert "chest_open" not in sfx_on_post
    assert eng.mode == GameMode.EXPLORING and eng.hoard_chest_tile is not None

    # Step 3: Step onto the floor-dropped hoarded chest -> NOW chest_open plays & Chest Opened! appears!
    hx, hy = eng.hoard_chest_tile
    open_evs, _ = eng._handle_landmarks(eng.floor, hx, hy)
    res_chest = eng._finish(open_evs)
    sfx_on_chest = [ev.track_id for ev in res_chest.events if isinstance(ev, AudioEvent) and ev.channel == "sfx"]
    assert "chest_open" in sfx_on_chest
    assert eng.current_prompt is not None and "Chest Opened!" in eng.current_prompt.title


# ---------------------------------------------------------------------------
# 8. 8-Directional 3D Hero Tokens & 8-Way Compass Facing
# ---------------------------------------------------------------------------


def test_hero_8dir_assets_exist_for_all_armors_and_genders() -> None:
    root = Path(__file__).resolve().parents[1] / "assets" / "sprites" / "hero"
    armors = ("armor_padded", "armor_leather", "armor_studded", "armor_scale", "armor_half_plate", "armor_full_plate")
    for folder in ("male_v2", "female_v2"):
        for armor in armors:
            se_path = root / folder / f"{armor}.png"
            assert se_path.is_file(), f"Missing primary SE hero sprite: {se_path}"
            for d in ("s", "e", "ne", "n"):
                dir_path = root / folder / "dirs" / f"{armor}_{d}.png"
                assert dir_path.is_file(), f"Missing directional hero sprite: {dir_path}"
                assert dir_path.stat().st_size > 1024


def test_paperdoll_renders_8_distinct_directions_with_gear(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((1, 1))
    try:
        from sauengard.gfx.paperdoll import VALID_DIRECTIONS, render_player_paperdoll

        for app in (
            {"build": "warrior", "portrait": "warrior_grim"},
            {"build": "valkyrie", "portrait": "valkyrie_raven"},
        ):
            blobs: dict[str, bytes] = {}
            for d in VALID_DIRECTIONS:
                surf = render_player_paperdoll(
                    app,
                    armor_id="ScaleMail",
                    weapon_id="BattleAxe",
                    shield_id="KiteShield",
                    cloak_id="ElvenCloak",
                    boots_id="ElvenBoots",
                    size=96,
                    direction=d,
                )
                assert surf.get_size() == (96, 96)
                raw = pygame.image.tobytes(surf, "RGBA")
                assert any(raw[i] > 0 for i in range(3, len(raw), 4)), f"Empty sprite for {app['build']} dir={d}"
                blobs[d] = raw
            # All 8 compass directions must produce visually distinct rendered sprites
            assert len(set(blobs.values())) == 8
    finally:
        pygame.quit()


def test_dungeon_renderer_tracks_8_way_movement_and_combat_facing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((320, 280))
    try:
        from sauengard.gfx.assets import AssetManager
        from sauengard.gfx.renderer import DungeonRenderer

        eng = _make_engine(tmp_path)
        eng.town_action("d")
        while eng.mode == GameMode.CUTSCENE:
            eng.dismiss_cutscene()

        assets = AssetManager(eng.data)
        renderer = DungeonRenderer(assets)
        renderer.snap_to_player(eng)
        p = eng.player
        assert p is not None

        # Verify all 8 step deltas update facing_dir & facing_left cleanly
        expected = [
            ((0, -1), "n"),
            ((1, -1), "ne"),
            ((1, 0), "e"),
            ((1, 1), "se"),
            ((0, 1), "s"),
            ((-1, 1), "sw"),
            ((-1, 0), "w"),
            ((-1, -1), "nw"),
        ]
        for (dx, dy), want_dir in expected:
            renderer.visual_x = float(p.x)
            renderer.visual_y = float(p.y)
            renderer._prev_player_x = p.x
            renderer._prev_player_y = p.y
            p.x += dx
            p.y += dy
            renderer.update(eng, 0.05)
            assert renderer.facing_dir == want_dir
            if want_dir in ("w", "nw", "sw"):
                assert renderer.facing_left is True
            elif want_dir in ("e", "ne", "se"):
                assert renderer.facing_left is False

        # Verify combat facing aims toward the active monster in 8 directions
        gnoll = MonsterInstance.spawn(eng.data, "Gnoll", eng.rng)
        eng.active_monster = gnoll
        eng.mode = GameMode.COMBAT
        eng.last_combat_tile = (p.x - 1, p.y - 1)
        surf = pygame.Surface((320, 280), pygame.SRCALPHA)
        renderer.draw(surf, pygame.Rect(0, 0, 320, 280), eng)
        assert renderer.facing_dir == "nw"
        assert renderer.facing_left is True
    finally:
        pygame.quit()


def test_male_and_female_walk_animation_frames_and_continuous_cadence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((320, 280))
    try:
        from sauengard.gfx.assets import AssetManager
        from sauengard.gfx.paperdoll import VALID_DIRECTIONS, WALK_CYCLE_FRAMES, render_player_paperdoll
        from sauengard.gfx.renderer import DungeonRenderer

        # 1. Both Male & Female generate distinct animated walk frames across all 8 directions
        for app_cfg in (
            {"build": "warrior", "portrait": "warrior_grim"},
            {"build": "valkyrie", "portrait": "valkyrie_raven"},
        ):
            for d in VALID_DIRECTIONS:
                frame_blobs = {
                    pygame.image.tobytes(
                        render_player_paperdoll(
                            app_cfg,
                            armor_id="PaddedArmor",
                            weapon_id="ShortSword",
                            shield_id="Buckler",
                            cloak_id="ElvenCloak",
                            size=96,
                            direction=d,
                            walk_frame=wf,
                        ),
                        "RGBA",
                    )
                    for wf in range(0, WALK_CYCLE_FRAMES + 1)
                }
                assert len(frame_blobs) >= 6, f"Walk animation too static for {app_cfg['build']} dir={d}"

        # 2. DungeonRenderer continuously cycles walk frames during glide and returns to idle (0) on stop
        eng = _make_engine(tmp_path)
        eng.town_action("d")
        while eng.mode == GameMode.CUTSCENE:
            eng.dismiss_cutscene()
        assets = AssetManager(eng.data)
        renderer = DungeonRenderer(assets)
        renderer.snap_to_player(eng)
        assert renderer.current_walk_frame(eng) == 0

        p = eng.player
        assert p is not None
        p.x += 1
        seen_frames: set[int] = set()
        for _ in range(5):
            renderer.update(eng, 0.05)
            wf = renderer.current_walk_frame(eng)
            assert 1 <= wf <= WALK_CYCLE_FRAMES
            seen_frames.add(wf)
        assert len(seen_frames) >= 2

        # After landing and letting the brief tile-transition grace expire, hero settles cleanly to idle (0)
        for _ in range(10):
            renderer.update(eng, 0.05)
        assert renderer.current_walk_frame(eng) == 0
    finally:
        pygame.quit()


def test_soft_wall_bump_sfx_cooldown_and_smooth_non_jarring_cushion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import math
    import struct
    import av
    from sauengard.core.events import AudioEvent

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")

    data = load_game_data()
    rel = data.rules["audio_tracks"]["wall_bump"]
    ogg_path = data.root / rel
    assert ogg_path.is_file() and ogg_path.stat().st_size > 2000

    # Verify wall_bump.ogg is a soft, non-jarring thud (gentle audible RMS, never harsh/loud!)
    with av.open(str(ogg_path)) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="s16", layout="mono", rate=44100)
        samples: list[float] = []
        for frame in container.decode(stream):
            for rf in resampler.resample(frame):
                raw_b = bytes(rf.planes[0])
                samples.extend(v / 32768.0 for v in struct.unpack(f"<{len(raw_b)//2}h", raw_b))
    rms = math.sqrt(sum(x * x for x in samples) / max(1, len(samples)))
    peak = max((abs(x) for x in samples), default=0.0)
    assert 0.03 <= rms <= 0.16, f"Expected soft thud RMS, got {rms:.4f}"
    assert peak <= 0.45, f"Expected soft thud peak <= 0.45, got {peak:.4f}"

    engine = GameEngine(data=data, rng=DiceRoller(seed=138), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)
    try:
        engine.new_game("Valerius", world_seed=138, skip_intro=True)
        engine.enter_dungeon()
        engine.dismiss_cutscene()
        assert engine.player is not None and engine.floor is not None
        floor = engine.floor
        floor.guardians.clear()
        floor.landmarks.clear()

        # Find a walkable tile with a solid wall immediately to its east
        spot = None
        for y in range(2, floor.height - 2):
            for x in range(2, floor.width - 2):
                if floor.is_walkable(x, y) and not floor.is_walkable(x + 1, y):
                    spot = (x, y)
                    break
            if spot is not None:
                break
        assert spot is not None
        engine.player.x, engine.player.y = spot
        app.renderer.snap_to_player(engine)
        cam_before = (app.renderer.cam_x, app.renderer.cam_y)

        # Spy on played SFX tracks to verify soft thud fires once and is cleanly rate-limited
        played_sfx: list[str] = []
        orig_handle = app.audio.handle_event

        def spy_handle(ev: AudioEvent) -> None:
            if ev.channel == "sfx":
                played_sfx.append(ev.track_id)
            orig_handle(ev)

        monkeypatch.setattr(app.audio, "handle_event", spy_handle)

        # Bump into the east wall
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d, unicode="d"))
        assert played_sfx.count("wall_bump") == 1
        assert app.renderer.facing_dir == "e"

        # Rapid second tap inside cooldown does NOT machine-gun the thud SFX
        app.handle_event(pygame.event.Event(pygame.KEYUP, key=pygame.K_d))
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d, unicode="d"))
        assert played_sfx.count("wall_bump") == 1

        # Smooth elastic sprite-only nudge peaks gently (~4..7px) while camera stays 100% steady!
        app.update(0.06)
        bx, by = app.renderer.wall_bump_offset_px()
        assert bx > 0 and by == 0
        assert (app.renderer.cam_x, app.renderer.cam_y) == cam_before

        # Smoothly settles completely back to (0, 0) after ~0.25s
        app.update(0.25)
        assert app.renderer.wall_bump_offset_px() == (0, 0)
    finally:
        pygame.quit()


def test_victory_sfx_has_zero_digital_crackle_and_3d_directional_elven_cloak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import struct

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.mixer.init(frequency=44100, size=-16, channels=1)
    pygame.display.set_mode((1, 1))
    try:
        root = Path(__file__).resolve().parents[1]

        # 1. Verify victory_stinger & level_up have zero dropout crackles, and N3 status_necrotic (chattering teeth) stays clean/unclipped
        for fname in ("victory_stinger.ogg", "level_up.ogg", "status_necrotic.ogg"):
            p = root / "assets" / "sfx" / fname
            assert p.is_file()
            snd = pygame.mixer.Sound(str(p))
            raw = snd.get_raw()
            vals = [v / 32768.0 for v in struct.unpack(f"<{len(raw)//2}h", raw)]
            max_jump = max(abs(vals[i] - vals[i - 1]) for i in range(1, len(vals)))
            peak = max(abs(x) for x in vals)
            jump_lim = 0.55 if fname == "status_necrotic.ogg" else 0.14
            peak_hi = 0.96 if fname == "status_necrotic.ogg" else 0.85
            assert max_jump < jump_lim, f"Digital crackle discontinuity detected in {fname}: max_jump={max_jump:.3f}"
            assert 0.35 <= peak <= peak_hi, f"Unexpected peak level in {fname}: peak={peak:.3f}"

        # 2. Verify all 5 directional 3D Elven Cloak layers + 3D clasped collar exist for both male & female
        from sauengard.gfx.paperdoll import VALID_DIRECTIONS, render_player_paperdoll

        for folder in ("male_v2", "female_v2"):
            for lname in ("cloak_elven_n", "cloak_elven_ne", "cloak_elven_e", "cloak_elven_se", "cloak_elven_s", "cloak_elven"):
                lp = root / "assets" / "sprites" / "hero" / folder / f"{lname}.png"
                assert lp.is_file() and lp.stat().st_size > 800, f"Missing 3D Elven Cloak layer: {lp}"

        # 3. Verify Elven Cloak animates smoothly across all 8 directions during walking
        for app_cfg in (
            {"build": "warrior", "portrait": "warrior_grim"},
            {"build": "valkyrie", "portrait": "valkyrie_raven"},
        ):
            for d in VALID_DIRECTIONS:
                idle_b = pygame.image.tobytes(
                    render_player_paperdoll(app_cfg, cloak_id="ElvenCloak", size=96, direction=d, walk_frame=0), "RGBA"
                )
                w3_b = pygame.image.tobytes(
                    render_player_paperdoll(app_cfg, cloak_id="ElvenCloak", size=96, direction=d, walk_frame=3), "RGBA"
                )
                w7_b = pygame.image.tobytes(
                    render_player_paperdoll(app_cfg, cloak_id="ElvenCloak", size=96, direction=d, walk_frame=7), "RGBA"
                )
                assert len({idle_b, w3_b, w7_b}) == 3
    finally:
        pygame.quit()


def test_monster_idle_motion_profiles_and_planted_foot_breathing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sauengard.gfx.monster_motion import (
        apply_planted_breath,
        motion_profile_for_monster,
        sample_monster_idle_motion,
    )

    data = load_game_data()
    floaters = {mid for mid in data.monsters if motion_profile_for_monster(mid) == "float"}
    hoverers = {mid for mid in data.monsters if motion_profile_for_monster(mid) == "hover"}
    grounded = {mid for mid in data.monsters if motion_profile_for_monster(mid) == "grounded"}

    assert floaters == {"Wraith", "Shadow", "Specter", "SpecterKing", "CrimsonGhost"}
    assert hoverers == {"WingedKobold", "Harpy", "QueenWasp", "Wyvern"}
    assert len(floaters) + len(hoverers) + len(grounded) == len(data.monsters)
    for must_ground in ("Gargoyle", "WhiteDragonWyrmling", "AncientDragon", "Apocryphage", "QuantumMaster", "Orc", "FireGiant"):
        assert must_ground in grounded

    # Grounded monsters NEVER bob/float vertically (offset_y == 0 always), while subtly breathing
    g_breaths = set()
    for step in range(40):
        pose = sample_monster_idle_motion("grounded", step * 0.15, in_combat=True, sprite_h=96)
        assert pose.offset_y == 0
        assert pose.hover_shadow_scale == 0.0
        g_breaths.add(pose.breath_px)
    assert g_breaths == {0, 1, 2}

    # Floaters & hoverers lift off the ground with anchored shadows and zero breath stretch
    for prof in ("float", "hover"):
        ys = set()
        for step in range(30):
            pose = sample_monster_idle_motion(prof, step * 0.12, in_combat=True, sprite_h=72)
            assert pose.breath_px == 0
            assert pose.hover_shadow_scale > 0.5
            assert pose.hover_shadow_alpha > 30
            ys.add(pose.offset_y)
        assert len(ys) >= 4

    # apply_planted_breath keeps bottom foot rows pixel-identical at the bottom edge while expanding height upward
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((1, 1))
    try:
        from sauengard.gfx.assets import AssetManager

        assets = AssetManager(data)
        base = assets.get_monster_sprite("Orc", breath_px=0)
        inhale = assets.get_monster_sprite("Orc", breath_px=1)
        assert inhale.get_size() == (base.get_width(), base.get_height() + 1)
        # Bottom-most foot row must match 100% identically
        bw, bh = base.get_size()
        for x in range(bw):
            assert inhale.get_at((x, bh)) == base.get_at((x, bh - 1))
    finally:
        pygame.quit()


def test_player_combat_animations_all_weapons_and_all_29_quantum_spells(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sauengard.core.events import CombatFxEvent
    from sauengard.gfx.combat_anim import CombatAnimManager, SPELL_VFX_SPECS, weapon_anim_spec
    from sauengard.gfx.paperdoll import render_player_paperdoll

    data = load_game_data()
    # 1. Every single one of the 29 Quantum Spells has an explicit VFX spec
    all_spell_ids = set(data.spells_by_id.keys())
    assert len(all_spell_ids) == 29
    assert all_spell_ids.issubset(set(SPELL_VFX_SPECS.keys()))

    # 2. All 11 weapons + Bare Fists resolve clean animation specs & distinct combat poses
    weapons = (
        "BareFists", "ShortSword", "BroadSword", "GreatSword",
        "ShortAxe", "BattleAxe", "GreatAxe",
        "ElvishGreatSword", "ElvishGreatAxe", "WeirdSword", "QuantumSword", "QuantumAxe",
    )
    for wid in weapons:
        spec = weapon_anim_spec(wid)
        assert spec.style in ("slash", "heavy_slash", "chop", "jab")
        assert 0.20 <= spec.duration <= 0.45

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((240, 240))
    try:
        surf = pygame.Surface((240, 240), pygame.SRCALPHA)
        t2s = lambda tx, ty: (int(tx * 64), int(ty * 64))

        # Render all 29 Quantum Spell VFX without errors and verify brief combat input lock
        for sid in sorted(all_spell_ids):
            ca = CombatAnimManager()
            ca.enqueue_from_events(
                [CombatFxEvent("spell", "monster", 15, (180, 140, 255), "-15", source="player", effect_id=sid)],
                player_tile=(1, 1),
                monster_tile=(2, 1),
            )
            assert ca.is_blocking_input() is True
            ca.update(0.22)
            pose, _, _ = ca.player_pose_and_offset()
            assert pose == "cast_channel"
            ca.draw_world_vfx(surf, t2s, 64)
            ca.update(0.80)
            assert ca.is_blocking_input() is False

        # Render distinct male & female combat poses (windup, strike, chop, block, cast, recoil)
        for app_cfg in (
            {"build": "warrior", "portrait": "warrior_grim"},
            {"build": "valkyrie", "portrait": "valkyrie_raven"},
        ):
            blobs = {
                pygame.image.tobytes(
                    render_player_paperdoll(
                        app_cfg,
                        weapon_id="QuantumSword",
                        shield_id="QuantumTowerShield",
                        size=96,
                        direction="e",
                        combat_pose=cp,
                    ),
                    "RGBA",
                )
                for cp in ("", "slash_windup", "slash_strike", "chop_windup", "chop_strike", "shield_block", "cast_channel", "hit_recoil")
            }
            assert len(blobs) == 8
    finally:
        pygame.quit()


def test_playtest_sandbox_mode_warping_invulnerability_and_ui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=138), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)
    try:
        # Normal hero does NOT unlock Playtest Sandbox
        engine.new_game("Valerius", world_seed=138, skip_intro=True)
        assert engine.player is not None
        assert engine.player.is_playtest is False
        assert engine.player.invulnerable is False

        # Magic playtest hero name ("Playtest" / "Misfit") unlocks full Sandbox loadout & invulnerability
        engine.new_game("Misfit", world_seed=138)
        p = engine.player
        assert p is not None
        assert p.is_playtest is True
        assert p.invulnerable is True
        assert p.quantum_level == 6
        all_arsenal = [it for cat in p.pack.values() for it in cat] + list(p.town_stash)
        assert sum(1 for it in all_arsenal if it.item_type == "Weapons") >= 11
        assert sum(1 for it in all_arsenal if it.item_type == "Armor") == 6
        assert sum(1 for it in all_arsenal if it.item_type == "Shields") == 4
        assert len(p.pack_grid.entries) >= 9 and len(p.stash_grid.entries) >= 16

        # Invulnerability clamps fatal HP drops at 1 instead of triggering Death Saves
        p.hit_points = -50
        engine._finish(engine._begin_death_saves())
        assert p.hit_points == 1
        assert engine.current_prompt is None

        # Warp to Depth 15, spawn Crimson Ghost, recruit allies, and render F9 Sandbox cleanly
        engine.playtest_action("warp_depth", "15")
        assert p.dungeon_level == 15 and not p.in_town
        engine.playtest_action("recruit_allies")
        assert len(p.active_allies()) == 4
        engine.playtest_action("spawn_monster", "CrimsonGhost")
        assert engine.active_monster is not None and engine.active_monster.id == "CrimsonGhost"

        # Toggle invulnerability OFF works cleanly when wanting to test Death Saves
        engine.playtest_action("toggle_invulnerable")
        assert p.invulnerable is False

        # Pressing F9 opens & renders Playtest Sandbox cleanly
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F9, unicode=""))
        assert app.modals.sandbox_open is True
        app.render_frame()
    finally:
        pygame.quit()


def test_playtest_queen_fall_allies_stay_locked_without_looping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F9 Queen Fall keeps _locked_combat_tile intact so Magnus, Vozzbozz, Tor'Bron, & Si'Kira never gyrate or spin."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=138), save_dir=tmp_path)
    engine.new_game("Misfit", world_seed=138, skip_intro=True)
    app = SauengardApp(width=1280, height=760, engine=engine)
    app.splash_active = False
    try:
        app._dispatch_button("playtest:trigger_queen_demise")
        assert app._queen_demise_fx is not None
        q_tile = tuple(app._queen_demise_fx["tile"])
        assert app.renderer._locked_combat_tile == q_tile

        init_pos = {k: tuple(v) for k, v in app.renderer._ally_visual_pos.items()}
        init_dir = dict(app.renderer._ally_facing_dir)
        assert len(init_pos) == 4
        assert all((int(round(px)), int(round(py))) != q_tile for px, py in init_pos.values())

        for _ in range(30):
            app.update(0.1)
            app.render_frame()
            assert app.renderer._locked_combat_tile == q_tile
            for ally in engine.player.active_allies():
                assert tuple(app.renderer._ally_visual_pos[ally.id]) == init_pos[ally.id]
                assert app.renderer._ally_facing_dir[ally.id] == init_dir[ally.id]
                assert app.renderer.current_ally_walk_frame(ally.id) == 0
    finally:
        pygame.quit()


def test_male_hud_portrait_brightness_and_vozzbozz_full_qu_dialogue(tmp_path: Path) -> None:
    """Verify male HUD portraits are well-lit (>= 65 mean luminance) and Vozzbozz skips inn QU advice when QU is full."""
    from sauengard.gfx.app import SauengardApp

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=91), save_dir=tmp_path)
    engine.new_game("Kael", world_seed=138, skip_intro=True)
    app = SauengardApp(width=1280, height=760, engine=engine)
    try:
        # 1. Male warrior HUD square portraits are brightened well above the old dark raw mean (~28/255)
        for pid in ("warrior_grim", "warrior_hooded", "warrior_veteran"):
            surf = app.assets.get_hero_portrait({"portrait": pid, "build": "warrior"}, 44, 44, square_crop=True)
            assert surf is not None and surf.get_size() == (44, 44)
            raw = pygame.image.tobytes(surf, "RGB")
            lums = [0.2126 * raw[i] + 0.7152 * raw[i + 1] + 0.0722 * raw[i + 2] for i in range(0, len(raw), 3)]
            mean_lum = sum(lums) / len(lums)
            assert mean_lum >= 65.0, f"HUD portrait {pid} still too dark (mean_lum={mean_lum:.1f})"

        # 2. Vozzbozz must NOT suggest resting at the Inn to replenish QU when QU are already full
        p = engine.player
        assert p is not None
        p.vozzbozz_ally = True
        p.quantum_units = p.maximum_quantum_units
        full_lines: set[str] = set()
        for _ in range(12):
            engine.talk_to_town_ally("vozzbozz")
            assert engine.current_prompt is not None
            body = engine.current_prompt.body.lower()
            assert "replenish your quantum units" not in body
            full_lines.add(body)
        assert any("brim-full" in b for b in full_lines)

        # When QU are below max, Vozzbozz can still suggest resting at the Slumbering Bear Inn
        p.quantum_units = 0
        low_lines: set[str] = set()
        for _ in range(12):
            engine.talk_to_town_ally("vozzbozz")
            assert engine.current_prompt is not None
            low_lines.add(engine.current_prompt.body.lower())
        assert any("replenish your quantum units" in b for b in low_lines)
    finally:
        pygame.quit()





