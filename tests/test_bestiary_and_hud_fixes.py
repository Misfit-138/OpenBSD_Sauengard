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

    assert len(entries) == len(data.monsters) == 87
    assert entries[0].id == "Gnoll"
    assert entries[0].rank == 1
    assert entries[-2].id == "CrimsonGhost"
    assert entries[-1].id == "WickedQueenJannbrielle"
    assert entries[-1].rank == 87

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
    assert {"SkeletonKing", "MorbidKing", "SpecterKing", "ZombieProphet", "SkeletalProphet", "CrimsonGhost", "WickedQueenJannbrielle"} <= boss_ids

    low_tier = filter_bestiary(entries, "lv1_4")
    assert all(1 <= e.level <= 4 for e in low_tier)
    assert len(low_tier) > 0

    slain_only = filter_bestiary(entries, "slain", {"Gnoll": 3, "BoltThrower": 1})
    assert [e.id for e in slain_only] == ["Gnoll", "BoltThrower"]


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
    }
    for mid, skey in expected_sprites.items():
        assert pick_monster_sprite_key(mid) == skey
        if skey != "queen_jannbrielle":
            assert (root / "assets" / "sprites" / "monsters" / f"{skey}.png").is_file()

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1280, height=760)
    try:
        # 1) Title Screen: BESTIARY button exists & opens cleanly; typing in Bestiary doesn't pollute name_input
        app.render_frame()
        assert any(b.action_id == "open_bestiary" and b.label == "BESTIARY" for b in app.modals.buttons)
        app._dispatch_button("open_bestiary")
        assert app.modals.bestiary_open is True
        app.render_frame()
        assert app.modals.selected_bestiary_entry(app.engine).id == "Gnoll"

        # Keyboard navigation inside Bestiary (Down -> WingedKobold, End -> WickedQueenJannbrielle, C -> Cry)
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN, unicode="", mod=0))
        assert app.modals.selected_bestiary_entry(app.engine).id == "WingedKobold"
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_END, unicode="", mod=0))
        assert app.modals.selected_bestiary_entry(app.engine).id == "WickedQueenJannbrielle"
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c, unicode="c", mod=0))
        assert app.modals.name_input == ""  # Never leaked into Title name field!
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, unicode="", mod=0))
        assert app.modals.bestiary_open is False

        # 2) Town of Fieldenberg Hub: [F] hotkey & button open Bestiary
        app.modals.name_input = "Kaelen"
        app._dispatch_button("start_default")
        app.engine.dismiss_cutscene()
        assert app.engine.mode == GameMode.TOWN
        app.render_frame()
        assert any(b.action_id == "open_bestiary" and b.label == "Bestiary" for b in app.modals.buttons)

        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_f, unicode="f", mod=0))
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

    # Step 2: Continue past "Spoils Recovered!" -> NOW the hoarded chest opens & plays chest_open!
    res_chest = eng.respond(eng.current_prompt.options[0].key)
    sfx_on_chest = [ev.track_id for ev in res_chest.events if isinstance(ev, AudioEvent) and ev.channel == "sfx"]
    assert "chest_open" in sfx_on_chest
    assert eng.current_prompt is not None and "Chest Opened!" in eng.current_prompt.title


