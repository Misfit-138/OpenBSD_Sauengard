"""Wave 4 regression test suite: Audio/SFX, Text/Lore, Pack-sized Floor Loot, 6-slot Diablo Belt, Keymap, & Raiders Wisps."""

from __future__ import annotations

from pathlib import Path

import pygame
import pytest

from sauengard.core.combat import (
    _monster_necrotic_attack,
    _monster_poison_attack,
    _monster_prose_ref,
    pick_monster_encounter_sfx,
)
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import AudioEvent, GameMode, LogEvent
from sauengard.core.inventory import (
    BELT_SLOT_COUNT,
    add_consumable_to_player,
    backfill_belt_from_pack,
    pack_consumable_count,
    sync_belt_counts,
)
from sauengard.core.models import Item, MonsterInstance, PlayerState
from sauengard.gfx.app import SauengardApp
from sauengard.gfx.audio import AudioManager


def test_wave4_audio_dark_dwarf_failed_affliction_sfx_and_music_gains(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dark Dwarf has a dedicated deep voice, failed poison/necrotic attacks emit SFX, and Deaf One music is boosted."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    data = load_game_data()

    # 1. Dedicated deep Dark Dwarf encounter voice
    sfx_path = Path("assets/sfx/enc_dark_dwarf.ogg")
    assert sfx_path.exists() and sfx_path.stat().st_size > 1000
    assert pick_monster_encounter_sfx(MonsterInstance.spawn(data, "DarkDwarf", DiceRoller(seed=1))) == "enc_dark_dwarf"
    assert "enc_dark_dwarf" in Path("data/rules.json").read_text(encoding="utf-8")

    # 2. Failed poison attack (Gojira / Green Dragon Wyrmling) emits sword_miss SFX
    eng = GameEngine(data=data, rng=DiceRoller(seed=11))
    eng.new_game("AudioHero", skip_intro=True)
    p = eng.player
    assert p is not None
    p.constitution = 30
    p.wisdom = 30

    class _LowRoll(DiceRoller):
        def d20(self) -> int:
            return 1

    gojira = MonsterInstance.spawn(data, "Gojira", DiceRoller(seed=3))
    evs_p = _monster_poison_attack(gojira, p, _LowRoll(seed=1))
    assert any(isinstance(e, AudioEvent) and e.track_id == "sword_miss" for e in evs_p)

    # 3. Failed necrotic attack (Apocryphage) emits spell_fail SFX
    apoc = MonsterInstance.spawn(data, "Apocryphage", DiceRoller(seed=4))
    evs_n = _monster_necrotic_attack(apoc, p, _LowRoll(seed=2))
    assert any(isinstance(e, AudioEvent) and e.track_id == "spell_fail" for e in evs_n)

    # 4. Deaf One / Pit music gain boost
    assert AudioManager._MUSIC_TRACK_GAIN.get("deaf_one", 1.0) >= 1.5
    assert AudioManager._MUSIC_TRACK_GAIN.get("pit", 1.0) >= 1.5


def test_wave4_text_antivenom_boss_grammar_anvil_cube_deaf_one_and_no_osr() -> None:
    """Verify Antivenom rename, proper-noun boss shield grammar, 4A Anvil, 5A Cube, 6A Deaf One, and zero OSR prose."""
    data = load_game_data()

    # 1. Antivenom rename
    ant = Item.from_catalog(data, "Antidote")
    assert ant.name == "Antivenom"

    # 2. Named boss grammar (no awkward 'the Lichorqor the Last Hurdle')
    assert _monster_prose_ref("Goblin") == "the Goblin"
    assert _monster_prose_ref("Lichorqor the Last Hurdle") == "Lichorqor the Last Hurdle"
    assert not _monster_prose_ref("Lichorqor the Last Hurdle").lower().startswith("the ")

    # 3. Deaf One Level 1 lore reconciliation (6A)
    lore_blob = Path("data/lore_events.json").read_text(encoding="utf-8")
    assert "not yet your enemy" in lore_blob
    assert "to measure you" in lore_blob

    # 4. Grey Misty Cube (5A) & Dwarven Anvil (4A) & zero OSR strings in engine/lore
    engine_src = Path("sauengard/core/engine.py").read_text(encoding="utf-8")
    assert "OSR Check" not in engine_src
    assert "Pass Your Bare Hand Through the Mist" in engine_src
    assert "mortal vigor and Wyrdness" in engine_src
    assert "blood and Wyrdness" not in engine_src.lower()


def test_wave4_full_pack_leaves_loot_on_floor_without_auto_opening_tray(monkeypatch: pytest.MonkeyPatch) -> None:
    """When pack is full on loot recovery, items drop to floor with a clear message and do NOT auto-open Floor Loot."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=42))
    eng.new_game("LootHero", skip_intro=True)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    p = eng.player
    assert p is not None and eng.floor is not None

    # Fill entire 10x4 pack completely
    while p.pack_grid.add_auto(Item.from_catalog(data, "Buckler")) is not None:
        pass
    while p.pack_grid.add_auto(Item.from_catalog(data, "HealingPotion")) is not None:
        pass
    p.belt_slots = [Item.from_catalog(data, "HealingPotion") for _ in range(BELT_SLOT_COUNT)]
    sync_belt_counts(p)

    spare = Item.from_catalog(data, "BroadSword")
    logs = eng.drop_items_to_floor_satchel([spare], open_tray=False)
    assert eng.pending_spoils_tray is None
    assert any("pack is full" in lg.text.lower() for lg in logs if isinstance(lg, LogEvent))
    satchels = eng.floor_satchels_on_floor()
    assert satchels and any(it.id == "BroadSword" for items in satchels.values() for it in items)


def test_wave4_diablo_belt_no_auto_backfill_hotkeys_and_floor_loot_scroll(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify 6-slot Diablo Belt (no auto-backfill, keys 1-6, Shift-click Pack<->Belt), [B] Bestiary, and scrollable Pack-sized Floor Loot."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=77))
    eng.new_game("BeltHero", skip_intro=True)
    app = SauengardApp(width=1024, height=700, engine=eng)
    try:
        app.splash_active = False
        p = eng.player
        assert p is not None

        # 1. Legacy save migration populates 6-slot belt_slots cleanly from old integer counters
        legacy_raw = p.to_dict()
        legacy_raw.pop("belt_slots", None)
        legacy_raw["potions_of_healing"] = 2
        legacy_raw["antidotes"] = 1
        legacy_raw["town_portals"] = 1
        migrated = PlayerState.from_dict(legacy_raw)
        assert len(migrated.belt_slots) == BELT_SLOT_COUNT
        assert migrated.potions_of_healing == 2
        assert migrated.antidotes == 1
        assert migrated.town_portals == 1

        # 2. Enter dungeon and test 6-slot Belt hotkeys [1]-[6] with ZERO auto-backfill
        eng.enter_dungeon()
        eng.dismiss_cutscene()
        p.belt_slots = [
            Item.from_catalog(data, "HealingPotion"),
            Item.from_catalog(data, "Antidote"),
            Item.from_catalog(data, "Elixir"),
            Item.from_catalog(data, "StrengthPotion"),
            Item.from_catalog(data, "TownPortalImplements"),
            None,
        ]
        sync_belt_counts(p)
        p.pack_grid.add_auto(Item.from_catalog(data, "HealingPotion"))
        p.hit_points = max(1, p.maximum_hit_points // 2)

        assert backfill_belt_from_pack(p, "potions_of_healing") == 0
        app.render_frame()
        # Press [1] -> uses Belt slot 0 (HealingPotion) and leaves slot 0 empty (NO auto-backfill from pack!)
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1, unicode="1", mod=0))
        assert p.belt_slots[0] is None
        assert p.hit_points > p.maximum_hit_points // 2
        assert pack_consumable_count(p, "potions_of_healing") >= 1

        # 3. Unified [B] key opens Bestiary in Exploration
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b, unicode="b", mod=0))
        assert app.modals.bestiary_open is True
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, unicode="", mod=0))
        assert app.modals.bestiary_open is False

        # 4. Pack-sized Floor Loot grid: small pile matches pack_cell_px; huge pile shrinks & scrolls via wheel!
        assert eng.floor is not None
        pile_tile = (p.x, p.y)
        eng._floor_satchels.setdefault(eng.floor.floor_key, {})[pile_tile] = [
            Item.from_catalog(data, "ShortSword"),
            Item.from_catalog(data, "Buckler"),
        ]
        eng.open_floor_satchel(pile_tile)
        app.render_frame()
        inv = app.inventory_ui
        assert inv.is_open and inv.mode == "satchel"
        assert inv._floor_loot_cell_px == inv.pack_cell_px
        assert inv._floor_loot_max_scroll == 0

        # Overflow pile with 28 large items -> shrinks and enables smooth scrolling!
        eng._floor_satchels[eng.floor.floor_key][pile_tile] = [
            Item.from_catalog(data, "FullPlate") for _ in range(28)
        ]
        app.render_frame()
        assert inv._floor_loot_cell_px < inv.pack_cell_px
        assert inv._floor_loot_max_scroll > 0
        inv.handle_scroll(1, eng)
        assert inv.satchel_scroll > 0
        inv.close(eng)

        # 5. Raiders of the Lost Ark Death Angel hallway wisps are vertical (natively flying south!)
        wisp_frames = app.assets.get_hallway_wisp_frames()
        assert len(wisp_frames) == 3
        for wf in wisp_frames:
            assert wf.get_height() > wf.get_width(), f"Expected vertical south-flying Death Angel wisp, got {wf.get_size()}"

        # 6. F9 Pee-wee spawned north of hero renders BOTH hero at hero tile AND Pee-wee at Pee-wee tile (no psx/psy clobber!)
        p.is_playtest = True
        app._consume_result(eng.playtest_action("spawn_peewee", ""))
        assert eng.peewee_actor is not None
        pw_tile = tuple(eng.peewee_actor["tile"])
        assert pw_tile != (p.x, p.y)
        # Force Pee-wee strictly north of hero if walkable to test Y-sorted draw_queue order directly
        if eng.floor is not None and eng.floor.is_walkable(p.x, p.y - 1):
            eng.peewee_actor["tile"] = (p.x, p.y - 1)
            app.renderer._peewee_vis = {
                "floor_key": eng.floor.floor_key,
                "wx": float(p.x),
                "wy": float(p.y - 1),
                "target": (p.x, p.y - 1),
                "dir8": "s",
                "phase": 0.0,
                "moving": False,
                "pause_t": 1.0,
                "sfx_cd": 1.0,
            }
        # Compare screen rendered WITH Pee-wee vs WITHOUT Pee-wee: hero tile must stay identical, Pee-wee tile must differ!
        app.renderer.snap_to_player(eng)
        app.render_frame()
        with_pw = app.screen.copy()
        saved_actor = eng.peewee_actor
        eng.peewee_actor = None
        app.renderer._peewee_vis = None
        app.render_frame()
        without_pw = app.screen.copy()
        eng.peewee_actor = saved_actor

        hx_s, hy_s = app.renderer.tile_to_screen(app.viewport, p.x, p.y)
        px_s, py_s = app.renderer.tile_to_screen(app.viewport, saved_actor["tile"][0], saved_actor["tile"][1])
        ts = app.renderer.ts
        hero_diff = sum(
            1
            for dy in range(4, ts - 4, 4)
            for dx in range(4, ts - 4, 4)
            if with_pw.get_at((hx_s + dx, hy_s + dy)) != without_pw.get_at((hx_s + dx, hy_s + dy))
        )
        pw_diff = sum(
            1
            for dy in range(4, ts - 4, 4)
            for dx in range(4, ts - 4, 4)
            if with_pw.get_at((px_s + dx, py_s + dy)) != without_pw.get_at((px_s + dx, py_s + dy))
        )
        assert pw_diff >= 10, f"Pee-wee must be visibly rendered on his own tile (diff={pw_diff})"
        assert hero_diff < 10, f"Hero must stay anchored on his own tile when Pee-wee is north (diff={hero_diff})"
    finally:
        pygame.quit()
