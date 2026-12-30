"""Tests for First vs Repeat Encounter Descriptions, Save Persistence, Elven Cloak wording, and Two-Beat Theft Staging."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.encounter_text import EncounterDescriptionGenerator
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.models import Item, MonsterInstance, PlayerState
from sauengard.core.save_load import load_game, save_game
from sauengard.gfx.app import SauengardApp


class _ScriptedRoller(DiceRoller):
    """Deterministic roller for forcing exact pre-combat reaction rolls (e.g. theft d20==20)."""

    def __init__(self, d20_values: list[int], seed: int = 13) -> None:
        super().__init__(seed=seed)
        self._d20s = list(d20_values)

    def d20(self) -> int:
        if self._d20s:
            return self._d20s.pop(0)
        return super().d20()


def test_encounter_phrase_library_completeness_and_coherence() -> None:
    """Every monster in data/monsters.json has a valid profile and >=90 unique tagged phrases exist."""
    data = load_game_data()
    ep = data.encounter_phrases
    profiles = ep["monster_profiles"]
    slots = ep["slots"]

    # All 87 monsters covered
    missing = [mid for mid in data.monsters if mid not in profiles]
    assert not missing, f"Monsters missing from encounter_phrases.json: {missing}"

    # At least 90 unique phrases across entrance, condition, demeanor
    seen_ids: set[str] = set()
    seen_texts: set[str] = set()
    for slot_name in ("entrance", "condition", "demeanor"):
        entries = slots[slot_name]
        assert len(entries) >= 25, f"Slot {slot_name} should have rich variety"
        for entry in entries:
            pid = entry["id"]
            txt = entry["text"]
            assert pid not in seen_ids, f"Duplicate phrase id: {pid}"
            assert txt not in seen_texts, f"Duplicate phrase text: {txt}"
            seen_ids.add(pid)
            seen_texts.add(txt)
    assert len(seen_ids) >= 90

    # Archetype coherence sanity: undead never get breathing/sweating humanoid lines; stone gargoyle never gets venom fangs
    gen = EncounterDescriptionGenerator(ep)
    rng = DiceRoller(seed=99)
    for mid, forbidden in [
        ("Skeleton", ("breath steams", "Sweat and cavern", "venom beads")),
        ("Wraith", ("boots scuff", "Heavy breathing", "venom beads", "grave-mold")),
        ("Gargoyle", ("venom beads", "breath steams", "boots scuff")),
        ("YoungRedDragon", ("boots scuff", "looted gear", "grave-mold")),
    ]:
        m = MonsterInstance.spawn(data, mid, rng)
        base_stats = {"strength": 14, "dexterity": 14, "constitution": 14, "intelligence": 12, "wisdom": 12, "charisma": 10}
        p = PlayerState.create_new(data, "Tester", base_stats, 138)
        p.encountered_monsters.append(mid)
        for _ in range(30):
            desc, is_first = gen.build_description(m, p, rng)
            assert is_first is False
            for bad in forbidden:
                assert bad.lower() not in desc.lower(), f"Incoherent phrase '{bad}' appeared for {mid}: {desc}"


def test_first_vs_repeat_encounter_and_save_persistence(tmp_path: Path) -> None:
    """First encounter preserves exact original intro; repeat encounters vary without back-to-back repeats & persist in JSON."""
    data = load_game_data()
    rng = DiceRoller(seed=202)
    gen = EncounterDescriptionGenerator(data.encounter_phrases)
    base_stats = {"strength": 14, "dexterity": 14, "constitution": 14, "intelligence": 12, "wisdom": 12, "charisma": 10}
    p = PlayerState.create_new(data, "Kael", base_stats, 138)
    kobold = MonsterInstance.spawn(data, "Kobold", rng)

    # First encounter: 100% exact untouched original introduction!
    first_desc, is_first = gen.build_description(kobold, p, rng)
    assert is_first is True
    assert first_desc == kobold.introduction.strip()
    assert "Kobold" in p.encountered_monsters

    # Save & reload JSON -> remembers Kobold has already been met!
    save_path = save_game(p, save_dir=tmp_path)
    loaded = load_game(save_path)
    assert "Kobold" in loaded.encountered_monsters

    # Backwards-compatibility: old save dict without encountered_monsters loads cleanly
    raw = loaded.to_dict()
    raw.pop("encountered_monsters", None)
    legacy = PlayerState.from_dict(raw)
    assert legacy.encountered_monsters == []

    # Repeat encounters on reloaded hero produce varied procedural descriptions (never the long first-time wall)
    repeats: list[str] = []
    for _ in range(8):
        desc, first_flag = gen.build_description(kobold, loaded, rng)
        assert first_flag is False
        assert desc != kobold.introduction.strip()
        assert len(desc) < len(kobold.introduction)
        repeats.append(desc)
    # Consecutive repeats should never be identical
    for a, b in zip(repeats, repeats[1:]):
        assert a != b, f"Back-to-back identical repeat encounter description: {a}"
    assert len(set(repeats)) >= 6


def test_elven_cloak_wording_and_two_beat_non_obscuring_theft(tmp_path: Path) -> None:
    """Verify 'You have discovered an Elven Cloak!' and two-beat visible-then-vanish theft staging."""
    data = load_game_data()
    # Scripted d20 sequence: friendly reaction check (not 20 -> 5), then theft check (== 20 -> triggers theft!)
    rng = _ScriptedRoller([5, 20], seed=55)
    engine = GameEngine(data=data, rng=rng, save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)

    try:
        engine.new_game("Gareth", world_seed=138, skip_intro=True)
        assert engine.player is not None
        # 1. Elven Cloak discovery wording fix
        cloak = Item.from_catalog(data, "ElvenCloak")
        engine._open_equip_prompt(cloak)
        assert engine.current_prompt is not None
        assert engine.current_prompt.body.startswith("You have discovered an Elven Cloak")
        engine._clear_prompt(GameMode.TOWN)

        # Enter Level 1 dungeon
        engine.town_action("e")
        if engine.mode == GameMode.CUTSCENE:
            engine.dismiss_cutscene()
        assert engine.mode == GameMode.EXPLORING

        # Put a spare item in pack so the thief steals it
        engine.player.pack["Weapons"].append(Item.from_catalog(data, "ShortAxe"))
        assert len(engine.player.pack["Weapons"]) == 1

        # 2. Trigger thieving monster encounter -> Beat 1 shows monster 3D sprite & non-obscuring bottom strip!
        engine.rng = _ScriptedRoller([5, 20], seed=55)
        app._consume_result(engine._finish(engine._start_encounter("regular", monster_id="Kobold")))
        assert engine.mode == GameMode.PROMPT
        assert engine.active_monster is not None and engine.active_monster.id == "Kobold"
        assert engine.last_combat_tile is not None
        assert engine.current_prompt is not None
        assert engine.current_prompt.kind == "theft_spotted"
        assert (engine.current_prompt.context or {}).get("dock") == "bottom"
        assert "The Kobold makes a quick move..." in engine.current_prompt.body
        app.render_frame()
        # Bottom-docked strip must sit in the lower portion of the viewport (never covering hero/monster at center!)
        assert app.modals.buttons, "Continue button must render on theft Beat 1"
        assert app.modals.buttons[0].rect.top > app.viewport.centery

        # 3. Continue -> Beat 2: Beat 1 verse disappears, monster vanishes, & Telengard steal line shows + mirrors in Chronicle!
        app._dispatch_button("prompt:enter")
        assert engine.mode == GameMode.PROMPT
        assert engine.active_monster is None, "Thieving monster must vanish from the dungeon tile on Beat 2!"
        assert engine.last_combat_tile is None
        assert engine.current_prompt is not None
        assert engine.current_prompt.kind == "theft_vanished"
        assert (engine.current_prompt.context or {}).get("dock") == "bottom"
        assert "makes a quick move" not in engine.current_prompt.body
        assert "...he steals your Short Axe from your pack" in engine.current_prompt.body
        assert len(engine.player.pack["Weapons"]) == 0
        assert any("...he steals your Short Axe from your pack" in ev.text for ev in engine.log_history), "Theft details must be mirrored in Chronicle!"
        app.render_frame()
        assert app.modals.buttons[0].rect.top > app.viewport.centery

        # 4. Continue -> back to EXPLORING cleanly
        app._dispatch_button("prompt:enter")
        assert engine.mode == GameMode.EXPLORING
        assert engine.current_prompt is None
    finally:
        pygame.quit()


def test_stealth_ambush_option_a_two_beat_split_and_well_exclusion(tmp_path: Path) -> None:
    """Option A: Stealth resolves on Beat 2 (after Continue), never crowds Beat 1, never contradicts Initiative, and skips provoked summons."""
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=42), save_dir=tmp_path)
    engine.new_game("Kael", world_seed=138, skip_intro=True)
    if engine.mode == GameMode.CUTSCENE:
        engine.dismiss_cutscene()
    engine.town_action("e")
    if engine.mode == GameMode.CUTSCENE:
        engine.dismiss_cutscene()
    assert engine.player is not None
    engine.player.cloak = Item.from_catalog(data, "ElvenCloak")

    # 1. Roaming encounter: Beat 1 (red ENCOUNTER card) stays clean (no stealth text/math!)
    engine.rng = _ScriptedRoller([5, 5], seed=42)
    engine._start_encounter("regular", monster_id="DarkElfUnderling")
    assert engine.current_prompt is not None and engine.current_prompt.kind == "encounter_intro"
    assert "stealth" not in engine.current_prompt.body.lower()
    assert "slip unseen" not in engine.current_prompt.body.lower()
    assert engine.player.opening_ambush_bonus == 0

    # Beat 2a: Stealth passes (d20=18) AND Hero wins Initiative (15 vs 4) -> Green card with "You slip unseen..."
    engine.rng = _ScriptedRoller([18, 15, 4], seed=42)
    engine.respond("enter")
    assert engine.current_prompt is not None and engine.current_prompt.kind == "combat_beat"
    assert engine.current_prompt.context.get("initiative") is True
    assert "you slip unseen through the gloom" in engine.current_prompt.body.lower()
    assert "+4 ambush" in engine.current_prompt.body.lower()
    assert engine.player.opening_ambush_bonus == 2

    # 2. Stealth passes (d20=18) BUT Monster wins Initiative (2 vs 19) -> Crimson card with non-contradictory Option A prose
    engine.rng = _ScriptedRoller([5, 5], seed=42)
    engine._start_encounter("regular", monster_id="DarkElfUnderling")
    assert engine.current_prompt is not None and engine.current_prompt.kind == "encounter_intro"
    assert "stealth" not in engine.current_prompt.body.lower()
    engine.rng = _ScriptedRoller([18, 2, 19], seed=42)
    engine.respond("enter")
    assert engine.current_prompt is not None and engine.current_prompt.kind == "combat_beat"
    assert engine.current_prompt.context.get("danger") is True
    assert "unseen" not in engine.current_prompt.body.lower()
    assert "creep low through the gloom" in engine.current_prompt.body.lower()
    assert "reacts a split-second faster" in engine.current_prompt.body.lower()
    assert "((" not in engine.current_prompt.body and "))" not in engine.current_prompt.body
    assert engine.player.opening_ambush_bonus == 2

    # 3. Provoked / Cursed Well / trap summon (`allow_stealth=False`): NEVER rolls Stealth Ambush!
    engine.rng = _ScriptedRoller([5, 5], seed=42)
    engine._start_encounter("regular", monster_id="DarkElfUnderling", bonus_chest=True, allow_stealth=False)
    assert engine.current_prompt is not None and engine.current_prompt.kind == "encounter_intro"
    engine.rng = _ScriptedRoller([20, 15, 4], seed=42)
    engine.respond("enter")
    assert engine.current_prompt is not None and engine.current_prompt.kind == "combat_beat"
    assert "stealth" not in engine.current_prompt.body.lower()
    assert "+4 ambush" not in engine.current_prompt.body.lower()
    assert engine.player.opening_ambush_bonus == 0

