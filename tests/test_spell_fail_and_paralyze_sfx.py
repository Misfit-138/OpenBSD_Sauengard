"""Tests for P1-C pipe-organ Paralysis SFX, F1 Spell Failure SFX, and Option A Continue cards."""

from __future__ import annotations

import os

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import AudioEvent, CombatFxEvent, GameMode
from sauengard.core.models import MonsterInstance, PlayerState
from sauengard.core.spells import cast_player_spell
from sauengard.gfx.audio import _is_valid_audio_file
from sauengard.gfx.modals import ModalRenderer


class _FixedRollRng(DiceRoller):
    """Deterministic DiceRoller returning a preset sequence for d20() and roll()."""

    def __init__(self, d20_values: list[int], roll_value: int = 4) -> None:
        super().__init__(seed=1)
        self._d20_values = list(d20_values)
        self._roll_value = roll_value

    def d20(self) -> int:
        if self._d20_values:
            return self._d20_values.pop(0)
        return 10

    def roll(self, count: int, sides: int, modifier: int = 0) -> int:
        return max(1, self._roll_value + modifier)


def _make_caster_engine(d20_values: list[int]) -> GameEngine:
    data = load_game_data()
    eng = GameEngine(data=data, rng=_FixedRollRng(d20_values))
    eng.new_game("Aris", skip_intro=True)
    assert eng.player is not None
    p = eng.player
    p.level = 5
    p.quantum_level = 6
    p.quantum_units = 40
    p.hit_points = 80
    p.max_hit_points = 80
    return eng


def test_paralyze_and_spell_fail_ogg_assets_registered_and_valid() -> None:
    """Verify all newly upgraded/added SFX tracks are registered in rules.json and valid OggS files."""
    data = load_game_data()
    tracks = data.rules.get("audio_tracks", {})
    expected = (
        "status_paralyze",
        "status_necrotic",
        "status_poison",
        "spell_fail",
        "camp_ignite",
        "camp_fire",
        "camp_ambush",
        "death_save_enter",
        "death_save_pass",
        "death_save_fail",
        "pit_fall",
    )
    for key in expected:
        assert tracks.get(key) == f"assets/sfx/{key}.ogg"
        path = data.root / tracks[key]
        assert _is_valid_audio_file(path), f"Invalid audio file: {path}"
        assert path.read_bytes()[:4] == b"OggS", f"Expected OggS header in {path}"
        assert path.stat().st_size > 10_000


def test_cast_player_spell_emits_spell_fail_sfx_on_all_failure_modes() -> None:
    """Failed casts must emit spell_fail SFX (never the normal cast SFX); successes keep normal SFX."""
    data = load_game_data()
    p = PlayerState(
        name="Aris",
        strength=14,
        dexterity=14,
        constitution=14,
        intelligence=15,
        wisdom=15,
        charisma=12,
        level=5,
        quantum_level=6,
        quantum_units=50,
    )
    goblin = MonsterInstance.spawn(data, "Goblin", DiceRoller(seed=7))

    # 1. Nat-1 focus collapse on offensive spell
    res_fizzle = cast_player_spell(data, p, goblin, "quantum_missile", _FixedRollRng([1]))
    assert res_fizzle.failed is True
    assert res_fizzle.failure_kind == "fizzle"
    sfx = [e.track_id for e in res_fizzle.events if isinstance(e, AudioEvent)]
    assert sfx == ["spell_fail"]

    # 2. Nat-1 focus collapse on Protection from Evil
    res_prot = cast_player_spell(data, p, None, "protection_from_evil", _FixedRollRng([1]))
    assert res_prot.failed is True
    assert res_prot.failure_kind == "fizzle"
    assert [e.track_id for e in res_prot.events if isinstance(e, AudioEvent)] == ["spell_fail"]
    fx = [e for e in res_prot.events if isinstance(e, CombatFxEvent)]
    assert any(e.kind == "miss" and e.label == "FIZZLE" for e in fx)

    # 3. Unaffected target (Turn Undead vs living Goblin)
    res_unaff = cast_player_spell(data, p, goblin, "turn_undead", _FixedRollRng([10]))
    assert res_unaff.failed is True
    assert res_unaff.failure_kind == "unaffected"
    assert [e.track_id for e in res_unaff.events if isinstance(e, AudioEvent)] == ["spell_fail"]

    # 4. Immune target
    immune_foe = MonsterInstance.spawn(data, "Goblin", DiceRoller(seed=8))
    immune_foe.immunities = ["Quantum Missile"]
    res_imm = cast_player_spell(data, p, immune_foe, "quantum_missile", _FixedRollRng([15]))
    assert res_imm.failed is True
    assert res_imm.failure_kind == "immune"
    assert [e.track_id for e in res_imm.events if isinstance(e, AudioEvent)] == ["spell_fail"]
    assert any(isinstance(e, CombatFxEvent) and e.label == "IMMUNE" for e in res_imm.events)

    # 5. Control spell resisted (monster rolls 20 on save)
    res_resist = cast_player_spell(data, p, goblin, "fear", _FixedRollRng([20]))
    assert res_resist.failed is True
    assert res_resist.failure_kind == "resisted"
    assert [e.track_id for e in res_resist.events if isinstance(e, AudioEvent)] == ["spell_fail"]

    # 6. Normal successful cast keeps its dedicated spell SFX
    res_ok = cast_player_spell(data, p, goblin, "quantum_missile", _FixedRollRng([15]))
    assert res_ok.failed is False
    assert res_ok.failure_kind == ""
    assert [e.track_id for e in res_ok.events if isinstance(e, AudioEvent)] == ["spell_missile"]


def test_engine_option_a_continue_card_on_combat_fizzle_and_immunity() -> None:
    """Option A: Nat-1 fizzle & Immunity pause on a Continue card before monster retaliation; Resisted does not."""
    # Case 1: Nat-1 fizzle in combat -> pauses on SPELL FIZZLED! Continue card
    eng = _make_caster_engine([1, 5, 5, 5])
    goblin = MonsterInstance.spawn(eng.data, "Goblin", DiceRoller(seed=3))
    eng.active_monster = goblin
    eng.mode = GameMode.COMBAT
    hp_before = eng.player.hit_points  # type: ignore[union-attr]

    step = eng.cast_spell("quantum_missile")
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None
    assert eng.current_prompt.kind == "combat_beat"
    assert eng.current_prompt.title == "SPELL FIZZLED!"
    assert eng.current_prompt.context.get("affliction_theme") == "spell_fail"
    assert eng.current_prompt.context.get("dock") == "bottom"
    assert any(isinstance(e, AudioEvent) and e.track_id == "spell_fail" for e in step.events)
    # Monster has NOT retaliated yet while the Continue card is open!
    assert eng.player.hit_points == hp_before  # type: ignore[union-attr]

    # Dismissing Continue cleanly advances the turn and returns to COMBAT (or next dramatic beat)
    eng.respond("enter")
    assert eng.mode in (GameMode.COMBAT, GameMode.PROMPT)
    if eng.mode == GameMode.COMBAT:
        assert eng.current_prompt is None

    # Case 2: Immune target in combat -> pauses on IMMUNE! Continue card
    eng2 = _make_caster_engine([15, 5, 5])
    immune_foe = MonsterInstance.spawn(eng2.data, "Goblin", DiceRoller(seed=4))
    immune_foe.immunities = ["Quantum Missile"]
    eng2.active_monster = immune_foe
    eng2.mode = GameMode.COMBAT
    step2 = eng2.cast_spell("quantum_missile")
    assert eng2.mode == GameMode.PROMPT
    assert eng2.current_prompt is not None
    assert eng2.current_prompt.title == "IMMUNE!"
    assert any(isinstance(e, AudioEvent) and e.track_id == "spell_fail" for e in step2.events)

    # Case 3: Unaffected target in combat (Turn Undead vs living Goblin) -> pauses on NO EFFECT!
    eng_u = _make_caster_engine([10, 5, 5])
    eng_u.active_monster = MonsterInstance.spawn(eng_u.data, "Goblin", DiceRoller(seed=9))
    eng_u.mode = GameMode.COMBAT
    step_u = eng_u.cast_spell("turn_undead")
    assert eng_u.mode == GameMode.PROMPT
    assert eng_u.current_prompt is not None
    assert eng_u.current_prompt.title == "NO EFFECT!"
    assert any(isinstance(e, AudioEvent) and e.track_id == "spell_fail" for e in step_u.events)

    # Case 4: Monster resists control spell (Fear) -> plays spell_fail SFX WITHOUT Continue pause
    eng3 = _make_caster_engine([20, 5, 5])
    eng3.active_monster = MonsterInstance.spawn(eng3.data, "Goblin", DiceRoller(seed=5))
    eng3.mode = GameMode.COMBAT
    step3 = eng3.cast_spell("fear")
    assert any(isinstance(e, AudioEvent) and e.track_id == "spell_fail" for e in step3.events)
    if eng3.current_prompt is not None:
        # Only a dramatic monster affliction beat could pause; never a spell-fail Continue card
        assert eng3.current_prompt.context.get("affliction_theme") != "spell_fail"


def test_engine_option_a_explore_fizzle_and_headless_modal_render() -> None:
    """Out-of-combat Protection from Evil nat-1 fizzle pops Continue card & renders cleanly in ModalRenderer."""
    eng = _make_caster_engine([1])
    eng.mode = GameMode.EXPLORING
    step = eng.cast_spell("protection_from_evil")
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None
    assert eng.current_prompt.title == "SPELL FIZZLED!"
    assert any(isinstance(e, AudioEvent) and e.track_id == "spell_fail" for e in step.events)

    # Headless pygame render check of the spell_fail Continue card
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    try:
        surf = pygame.Surface((1280, 720))
        from sauengard.gfx.assets import AssetManager
        from sauengard.gfx.ui_theme import FontSet

        assets = AssetManager(eng.data)
        fonts = FontSet()
        modals = ModalRenderer(fonts, assets)
        modals.draw_prompt(surf, surf.get_rect(), eng.current_prompt, (0, 0))
    finally:
        pygame.quit()

    eng.respond("enter")
    assert eng.mode == GameMode.EXPLORING
    assert eng.current_prompt is None


def test_camp_death_saves_and_pit_fall_sfx_wiring() -> None:
    """Verify engine emits camp_ignite/camp_ambush, death_save_enter/pass/fail, and pit_fall SFX cleanly."""
    from sauengard.core.models import Item
    from sauengard.gfx.audio import AudioManager

    # 1. Pit-fall emits pit_fall (not chest_trap)
    eng = _make_caster_engine([10, 10])
    assert eng.player is not None
    eng.player.in_town = False
    eng.mode = GameMode.EXPLORING
    pit_evs = eng._enter_pit_now(fell=True)
    pit_sfx = [e.track_id for e in pit_evs if isinstance(e, AudioEvent) and e.channel == "sfx"]
    assert "pit_fall" in pit_sfx
    assert "chest_trap" not in pit_sfx

    # 2. Death saves emit death_save_enter, then death_save_pass on 15 and death_save_fail on 4
    eng_ds = _make_caster_engine([15, 4])
    assert eng_ds.player is not None
    eng_ds.player.hit_points = 0
    enter_evs = eng_ds._begin_death_saves()
    assert any(isinstance(e, AudioEvent) and e.track_id == "death_save_enter" for e in enter_evs)
    pass_step = eng_ds.respond("r")
    assert any(isinstance(e, AudioEvent) and e.track_id == "death_save_pass" for e in pass_step.events)
    fail_step = eng_ds.respond("r")
    assert any(isinstance(e, AudioEvent) and e.track_id == "death_save_fail" for e in fail_step.events)

    # 3. Camp open emits camp_ignite; guaranteed ambush (randint=1) emits camp_ambush
    class _AmbushRng(DiceRoller):
        def randint(self, a: int, b: int) -> int:
            return a

    data = load_game_data()
    eng_c = GameEngine(data=data, rng=_AmbushRng(seed=1))
    eng_c.new_game("Aris", skip_intro=True)
    assert eng_c.player is not None
    eng_c.player.in_town = False
    eng_c.mode = GameMode.EXPLORING
    eng_c._load_current_floor(update_fov=True)
    open_step = eng_c.open_camp_prompt()
    assert any(isinstance(e, AudioEvent) and e.track_id == "camp_ignite" for e in open_step.events)
    amb_step = eng_c.respond("rest1")
    assert any(isinstance(e, AudioEvent) and e.track_id == "camp_ambush" for e in amb_step.events)

    # 4. AudioManager.set_looping_sfx handles start/stop/mute cleanly in headless mode
    audio = AudioManager(data)
    audio.set_looping_sfx("camp_fire", volume_scale=0.65)
    assert audio._loop_sfx_id == "camp_fire"
    audio.toggle_mute()
    audio.toggle_mute()
    audio.set_looping_sfx(None)
    assert audio._loop_sfx_id is None

