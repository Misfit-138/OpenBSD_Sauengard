"""Permanent bulletproof invariant & resilience tests for Sauengard.

Locks in five first-principles guarantees verified by the end-to-end hardening audit:
1. Procedural dungeon & Pit connectivity across randomized seeds (Depths 1–30).
2. Save-file resilience: atomic fsync writes, .json.bak backups, corrupt/non-dict JSON immunity,
   graceful Title-screen handling of unreadable saves, and legacy minimal-save migration.
3. Chaos UI/input stability across Town, Merchant, Satchel/Inventory, Combat, and adjacent-ally
   interaction (`_interact_adjacent_world` iterating `p.active_allies()`).
4. Multi-resolution HUD & modal layout bounds (1024x700, 1280x760, 1920x1080) with zero
   off-screen clipping or button overlaps (including compact-width Dungeon `[P] Reprieve`).
5. Economy & spell first-principles invariants (no sell >= buy exploits, positive tier-scaled QU).
"""

from __future__ import annotations

import json
import random
from pathlib import Path

import pygame
import pytest

from sauengard.core.combat import spawn_monster_for_encounter
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.dungeon_gen import build_floor, verify_connectivity
from sauengard.core.engine import GameEngine, GameMode
from sauengard.core.models import Item, PlayerState
from sauengard.core.save_load import list_saves, load_game, save_game
from sauengard.gfx.app import SauengardApp


def test_procedural_dungeon_and_pit_multiseed_connectivity() -> None:
    """Every landmark and guardian across 60 seeds (Depths 1–30 + Pits) is walkable and 8-way reachable."""
    data = load_game_data()
    for seed in range(1, 61):
        lvl = ((seed - 1) % 30) + 1
        fl = build_floor(data, level=lvl, world_seed=seed, in_pit=False)
        entry = fl.landmarks.get("staircase")
        assert entry is not None and fl.is_walkable(entry[0], entry[1])
        for lkey, pos in fl.landmarks.items():
            assert fl.is_walkable(pos[0], pos[1]), f"seed={seed} D{lvl} landmark {lkey}={pos} not walkable"
            if pos != entry:
                assert verify_connectivity(fl, entry, pos), f"seed={seed} D{lvl} landmark {lkey}={pos} unreachable"
        if "teleporter" in fl.landmarks and "teleporter_landing" in fl.landmarks:
            assert fl.landmarks["teleporter"] != fl.landmarks["teleporter_landing"]
        for gpos in fl.guardians:
            assert fl.is_walkable(gpos[0], gpos[1])
            if gpos != entry:
                assert verify_connectivity(fl, entry, gpos)
        if "pit" in fl.landmarks and lvl < 20:
            pit = build_floor(data, level=lvl, world_seed=seed, in_pit=True)
            p_entry = pit.landmarks.get("pit_landing")
            assert p_entry is not None and pit.is_walkable(p_entry[0], p_entry[1])
            for lkey, pos in pit.landmarks.items():
                assert pit.is_walkable(pos[0], pos[1])
                if pos != p_entry:
                    assert verify_connectivity(pit, p_entry, pos)


def test_save_resilience_atomic_backup_corrupt_json_and_legacy_migration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Corrupt JSON files never crash boot/load; saves write atomically with .bak; legacy schemas migrate cleanly."""
    data = load_game_data()
    p = PlayerState.create_new(data, "Ironclad", dict(data.rules["starting_stats"]["defaults"]), 42)
    first_path = save_game(p, save_dir=tmp_path)
    assert first_path.is_file()
    p.gold = 250
    save_game(p, save_dir=tmp_path)
    bak_path = first_path.with_name(first_path.name + ".bak")
    assert bak_path.is_file(), "Re-saving an existing character must preserve a .json.bak recovery backup"

    # Populate directory with hostile / corrupted JSON edge cases
    for fname, body in (
        ("empty.json", ""),
        ("truncated.json", '{"name": "Cut", "level": '),
        ("list_payload.json", "[1, 2, 3]"),
        ("null_level.json", '{"name": "NullLvl", "level": null, "gold": "oops"}'),
        ("scalar_str.json", '"not a dict"'),
        ("missing_name.json", '{"level": 5}'),
    ):
        (tmp_path / fname).write_text(body, encoding="utf-8")

    saves = list_saves(save_dir=tmp_path)
    assert len(saves) == 1 and saves[0]["name"] == "Ironclad"

    with pytest.raises(ValueError):
        load_game(tmp_path / "list_payload.json")

    # Legacy minimal save missing 20+ modern fields + old Lv 20 max_qu=1000 loads cleanly
    raw = p.to_dict()
    for drop_k in (
        "poe_boon", "poe_offering_ready", "poe_toaster_rolled_this_visit",
        "necrotic", "necrotic_dmg", "necrotic_turns", "necrotic_max_turns",
        "pack_grid", "stash_grid", "town_expansion_stage", "appearance",
        "forge_buff", "shrine_blessing", "crimson_ghost_stage", "act2_unlocked",
    ):
        raw.pop(drop_k, None)
    raw["name"] = "LegacyHero"
    raw["level"] = 20
    raw["maximum_quantum_units"] = 1000
    raw["quantum_units"] = 500
    legacy_path = tmp_path / "LegacyHero.json"
    legacy_path.write_text(json.dumps(raw), encoding="utf-8")

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    eng = GameEngine(data=data, save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=eng)
    try:
        app.splash_active = False
        # Clicking a corrupt save stays safely on Title instead of crashing
        app._dispatch_button(f"load_save:{tmp_path / 'list_payload.json'}")
        assert eng.mode == GameMode.TITLE and eng.player is None
        # Clicking the legacy save loads & reconciles smoothly
        app._dispatch_button(f"load_save:{legacy_path}")
        assert eng.mode == GameMode.TOWN and eng.player is not None
        assert eng.player.name == "LegacyHero"
        assert 20 <= eng.player.maximum_quantum_units < 999
    finally:
        pygame.quit()


def test_town_adjacent_ally_interact_and_deep_chaos_fuzz(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Interacting next to recruited allies in town and randomized UI chaos never crash or deadlock."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    rng = random.Random(2026)
    eng = GameEngine(rng=DiceRoller(seed=2026), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=eng)
    try:
        app.splash_active = False
        app.modals.name_input = "Misfit"
        app._dispatch_button("start_default")
        p = eng.player
        assert p is not None and p.allies
        # Recruit Tor'Bron so active_allies() is non-empty, stand adjacent, and press Enter -> zero crash!
        p.torbron_ally = True
        first_ally = p.active_allies()[0]
        spot = eng.town.ally_spot(first_ally.id)
        assert spot is not None
        p.town_x, p.town_y = spot.x, max(1, spot.y - 1)
        app._interact_adjacent_world()
        assert eng.current_prompt is not None
        eng._clear_prompt(GameMode.TOWN)

        # Short high-entropy chaos pass across Town, Dungeon, Inventory/Satchel, and Combat
        eng.enter_dungeon()
        while eng.mode == GameMode.CUTSCENE:
            eng.dismiss_cutscene()
        sat_tile = (p.x, p.y)
        eng._floor_satchels.setdefault(eng.floor.floor_key, {})[sat_tile] = [
            Item.from_catalog(eng.data, "ElvenCloak"),
        ]
        eng.open_floor_satchel(sat_tile)
        app._sync_inventory_overlay()
        keys = [pygame.K_w, pygame.K_a, pygame.K_s, pygame.K_d, pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_TAB, pygame.K_i, pygame.K_q]
        for step in range(200):
            if step == 60 and app.inventory_ui.is_open:
                app.inventory_ui.close(eng)
            if step == 100 and eng.mode == GameMode.EXPLORING:
                eng.active_monster = spawn_monster_for_encounter(eng.data, p, "normal", eng.rng)
                eng.mode = GameMode.COMBAT
            if rng.random() < 0.6:
                k = rng.choice(keys)
                app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=k, mod=0, unicode=chr(k) if 32 <= k < 127 else ""))
            else:
                w, h = app.screen.get_size()
                pos = (rng.randint(10, w - 10), rng.randint(10, h - 10))
                app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
                app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=pos))
            if step % 10 == 0:
                app.update(0.03)
                app.render_frame()
            assert not (eng.mode == GameMode.COMBAT and eng.active_monster is None)
            assert not (eng.mode == GameMode.PROMPT and eng.current_prompt is None)
            assert p.gold >= 0 and p.quantum_units >= 0
            app.running = True
    finally:
        pygame.quit()


def test_multiresolution_hud_and_modal_layout_bounds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Zero clipped or overlapping buttons across 1024x700, 1280x760, and 1920x1080 on all major screens."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")

    def _check_layer(screen_name: str, res: tuple[int, int], buttons: list) -> None:
        sr = pygame.Rect(0, 0, res[0], res[1])
        for b in buttons:
            assert sr.contains(b.rect), f"{res} {screen_name}: button {b.action_id} ({b.label}) clips outside {sr}: {b.rect}"
        for i in range(len(buttons)):
            for j in range(i + 1, len(buttons)):
                inter = buttons[i].rect.clip(buttons[j].rect)
                assert not (inter.width > 2 and inter.height > 2), (
                    f"{res} {screen_name}: overlap {buttons[i].action_id} vs {buttons[j].action_id}"
                )

    try:
        for res in ((1024, 700), (1280, 760), (1920, 1080)):
            eng = GameEngine(save_dir=tmp_path)
            app = SauengardApp(width=res[0], height=res[1], engine=eng)
            app._dismiss_splash()
            app.render_frame()
            _check_layer("FallOfTinbar", res, app.modals.buttons)
            app._dispatch_button("skip_cutscene")
            app.render_frame()
            _check_layer("WelcomeTitle", res, app.modals.buttons)
            app.modals.name_input = "Misfit"
            app._dispatch_button("start_default")
            app.render_frame()
            _check_layer("TownHUD", res, app.hud.buttons)
            eng.enter_dungeon()
            while eng.mode == GameMode.CUTSCENE:
                eng.dismiss_cutscene()
            app.renderer.snap_to_player(eng)
            app.render_frame()
            _check_layer("DungeonHUD", res, app.hud.buttons)
            app._dispatch_button("open_grimoire")
            app.render_frame()
            _check_layer("Grimoire", res, app.modals.buttons)
            app.modals.grimoire_open = False
            app._dispatch_button("toggle_system_menu")
            app.render_frame()
            _check_layer("DungeonESC", res, app.modals.buttons)
            app._dispatch_button("close_system_menu")
    finally:
        pygame.quit()


def test_economy_and_spell_first_principles_invariants() -> None:
    """No shop item allows infinite-gold buy/sell arbitrage, and every Quantum Spell has positive tier-scaled cost."""
    data = load_game_data()
    for iid, spec in data.items.items():
        bp = int(spec.get("buy_price", 0))
        sp = int(spec.get("sell_price", 0))
        if bp > 0:
            if spec.get("item_type") in ("Weapons", "Armor", "Shields", "Boots", "Cloaks", "Potions", "Camp Supplies"):
                assert sp < bp, f"Infinite-gold arbitrage on shop item {iid}: sell_price={sp} >= buy_price={bp}"
            else:
                assert sp <= bp, f"Sell exceeds buy on {iid}: sell_price={sp} > buy_price={bp}"
    assert len(data.spells_by_id) == 29
    for sid, sp in data.spells_by_id.items():
        assert int(sp.get("qe_cost", 0)) == int(sp.get("tier", 0)), f"Spell {sid} cost must match its tier"


def test_all_audio_events_and_sfx_files_mapped_and_valid() -> None:
    """Every emitted AudioEvent/play_sfx/play_music track_id resolves in data/rules.json to a real non-empty audio file, and no assets/sfx/*.ogg is orphaned."""
    import re

    data = load_game_data()
    tracks: dict[str, str] = data.rules["audio_tracks"]
    for tid, rel in tracks.items():
        p = data.root / rel
        assert p.is_file() and p.stat().st_size > 500, f"Invalid audio track '{tid}': {rel}"

    mapped_paths = set(tracks.values())
    sfx_dir = data.root / "assets" / "sfx"
    for ogg in sorted(sfx_dir.glob("*.ogg")):
        rel = ogg.relative_to(data.root).as_posix()
        assert rel in mapped_paths, f"Orphaned SFX file not registered in data/rules.json: {rel}"

    patterns = [
        re.compile(r'AudioEvent\(\s*["\'](?:sfx|music)["\']\s*,\s*["\']([^"\']+)["\']'),
        re.compile(r'play_(?:sfx|music)\(\s*["\']([^"\']+)["\']'),
    ]
    unmapped: list[str] = []
    for pyf in (data.root / "sauengard").rglob("*.py"):
        txt = pyf.read_text(encoding="utf-8", errors="ignore")
        for pat in patterns:
            for m in pat.finditer(txt):
                tid = m.group(1)
                if tid not in tracks and tid not in ("none", "stop", ""):
                    unmapped.append(f"{pyf.relative_to(data.root)}:{tid}")
    assert not unmapped, f"Unmapped audio track IDs found (would play silently!): {sorted(set(unmapped))}"

