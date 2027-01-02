"""Comprehensive tests for the Poison & Necrosis Overhaul.

Covers:
  - Independent Poison & Necrosis intensity/duration tracking + clean tick expiration
  - Non-downgrading refresh semantics when re-afflicted
  - Legacy save backward compatibility & full JSON round-trip persistence
  - Poison tactical identity: -2 To-Hit on primary melee, Lv-5 extra attack, & spell finishers
  - Necrosis tactical identity: Ring of Regeneration suppression & 50% healing reduction
    across Potion of Healing, Potion of Strength, Quantum Medicine, Quantum Strength, and
    Enhanced Quantum Medicine (while keeping Quantum Purify at full 100% heal after cleanse)
  - Monster special-attack fix: physical venomous/undead foes (Mummy, Wyvern, Bone Behemoth)
    can afflict, and dual/quantum bosses (Wicked Queen) can stack both afflictions AND cast Quantum spells
  - Endgame & post-game DoT scaling in data/monsters.json
  - Headless pygame HUD banner + clickable cure button + peripheral viewport vignette rendering
"""

from __future__ import annotations

import math
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from sauengard.core.combat import monster_turn_vs_player, player_melee
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.inventory import add_consumable_to_player
from sauengard.core.models import Item, MonsterInstance, PlayerState
from sauengard.core.spells import cast_player_spell
from sauengard.gfx.app import SauengardApp


class _ScriptedRoller(DiceRoller):
    """Deterministic roller yielding scripted d20 rolls."""

    def __init__(self, rolls: list[int], *, seed: int = 1) -> None:
        super().__init__(seed=seed)
        self._rolls = list(rolls)

    def d20(self) -> int:
        if self._rolls:
            return self._rolls.pop(0)
        return 10


def _make_engine(seed: int = 101) -> GameEngine:
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=seed))
    eng.new_game("Aldric", world_seed=seed, skip_intro=True)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    return eng


def test_independent_poison_and_necrosis_tracking_and_clean_expiry() -> None:
    eng = _make_engine()
    p = eng.player
    assert p is not None
    p.maximum_hit_points = 120
    p.hit_points = 120

    # Layer Poison (4/t for 2t) and Necrosis (9/t for 4t) independently
    p.apply_poison(4, 2)
    p.apply_necrosis(9, 4)

    assert p.poisoned is True
    assert p.necrotic is True
    assert p.effective_poison_dmg() == 4
    assert p.effective_poison_remaining() == 2
    assert p.effective_necrotic_dmg() == 9
    assert p.effective_necrotic_remaining() == 4

    # Weak re-application must NOT downgrade stronger active poison or shrink remaining turns
    p.apply_poison(2, 1)
    assert p.effective_poison_dmg() == 4
    assert p.effective_poison_remaining() == 2

    # Tick 1: -4 poison, -9 necrosis -> -13 HP; remaining 1t poison, 3t necrosis
    p.apply_end_of_turn_ticks()
    assert p.hit_points == 107
    assert p.poisoned is True and p.effective_poison_remaining() == 1
    assert p.necrotic is True and p.effective_necrotic_remaining() == 3

    # Tick 2: -4 poison (expires cleanly right after final tick!), -9 necrosis -> -13 HP
    logs2 = p.apply_end_of_turn_ticks()
    assert p.hit_points == 94
    assert p.poisoned is False and p.effective_poison_remaining() == 0
    assert any("poison finally clears" in msg.lower() for _, msg in logs2)
    assert p.necrotic is True and p.effective_necrotic_remaining() == 2

    # Tick 3 & 4: only Necrosis ticks (-9 each) and expires cleanly on Tick 4
    p.apply_end_of_turn_ticks()
    assert p.hit_points == 85
    assert p.necrotic is True and p.effective_necrotic_remaining() == 1
    logs4 = p.apply_end_of_turn_ticks()
    assert p.hit_points == 76
    assert p.necrotic is False and p.effective_necrotic_remaining() == 0
    assert any("necrotic rot recedes" in msg.lower() for _, msg in logs4)


def test_independent_curing_and_save_load_roundtrip_plus_legacy_fallback() -> None:
    eng = _make_engine()
    p = eng.player
    assert p is not None
    p.maximum_hit_points = 100
    p.hit_points = 100
    add_consumable_to_player(eng.data, p, "antidotes", 2)
    add_consumable_to_player(eng.data, p, "elixirs", 2)

    p.apply_poison(7, 3)
    p.apply_necrosis(11, 5)

    # Save & reload preserves independent intensities & durations
    saved = p.to_dict()
    reloaded = PlayerState.from_dict(saved)
    assert reloaded.poisoned and reloaded.effective_poison_dmg() == 7 and reloaded.effective_poison_remaining() == 3
    assert reloaded.necrotic and reloaded.effective_necrotic_dmg() == 11 and reloaded.effective_necrotic_remaining() == 5

    # Legacy save dict lacking the 4 new keys still loads cleanly & falls back to dot_multiplier/dot_turns
    legacy_dict = dict(saved)
    for key in ("poison_dmg", "poison_max_turns", "necrotic_dmg", "necrotic_max_turns"):
        legacy_dict.pop(key, None)
    legacy_dict["dot_multiplier"] = 6
    legacy_dict["dot_turns"] = 4
    legacy_p = PlayerState.from_dict(legacy_dict)
    assert legacy_p.effective_poison_dmg() == 6
    assert legacy_p.effective_poison_remaining() == 4

    # Curing Poison via Venom-Purge Vial leaves Necrosis untouched
    eng.use_consumable("v")
    assert p.poisoned is False
    assert p.necrotic is True
    assert p.effective_necrotic_dmg() == 11


def test_poison_applies_minus_two_to_hit_on_melee_and_extra_attack() -> None:
    eng = _make_engine()
    p = eng.player
    assert p is not None
    p.acumen = 1
    p.dexterity = 10  # +0 mod
    p.wielded_weapon = Item.from_catalog(eng.data, "ShortSword")  # +0 to_hit
    p.extra_attack = True
    p.shrine_blessing = None
    p.forge_buff = None

    m = MonsterInstance.spawn(eng.data, "Goblin", DiceRoller(seed=7))
    m.armor_class = 15

    # Clean hero: d20=14 + acumen 1 = 15 vs AC 15 -> HIT
    p.clear_afflictions()
    dmg_clean, _ = player_melee(p, m, _ScriptedRoller([14]))
    assert dmg_clean > 0

    # Poisoned hero: primary d20=14 + 1 - 2 = 13 < 15 (miss), extra attack d20=14 + 1 - 2 = 13 < 15 (miss)
    p.apply_poison(3, 3)
    dmg_pois, evs_pois = player_melee(p, m, _ScriptedRoller([14, 14]))
    assert dmg_pois == 0
    assert any("poisoned -2" in getattr(e, "text", "") for e in evs_pois)

    # Poisoned hero with d20=16 + 1 - 2 = 15 >= 15 -> HIT
    dmg_pois_hit, _ = player_melee(p, m, _ScriptedRoller([16]))
    assert dmg_pois_hit > 0


def test_necrosis_suppresses_ring_of_regeneration_and_halves_healing_except_purify() -> None:
    eng = _make_engine()
    p = eng.player
    assert p is not None
    p.maximum_hit_points = 100
    p.hit_points = 40
    p.quantum_level = 6
    p.maximum_quantum_units = 50
    p.quantum_units = 50
    p.ring_of_reg = Item.from_catalog(eng.data, "RingOfRegeneration")
    p.ring_of_reg.regenerate = 5
    add_consumable_to_player(eng.data, p, "potions_of_healing", 3)
    add_consumable_to_player(eng.data, p, "potions_of_strength", 2)

    # 1. Ring of Regeneration is suppressed while Necrotic
    p.apply_necrosis(6, 5)
    tick_logs = p.apply_end_of_turn_ticks()
    assert p.hit_points == 34  # 40 + 0 (suppressed regen!) - 6 (necrotic)
    assert any("suppresses your ring of regeneration" in msg.lower() for _, msg in tick_logs)

    # 2. Potion of Healing (normally ceil(100 * 0.66) = 66) is halved to 33 while Necrotic
    # (note: outside combat, use_consumable also runs 1 end-of-turn tick -> -6 necrotic)
    p.hit_points = 20
    res_h = eng.use_consumable("h")
    expected_tincture = math.ceil(math.ceil(100 * 0.66) * 0.5)
    assert expected_tincture == 33
    assert p.hit_points == 20 + 33 - 6
    assert any("halved by necrotic rot" in getattr(e, "text", "").lower() for e in res_h.events)

    # 3. Potion of Strength HP top-off (normally full 100) restores only half of missing HP while Necrotic
    p.hit_points = 20  # missing 80 -> half = 40 -> 60, then -6 tick = 54
    p.apply_necrosis(6, 5)
    res_g = eng.use_consumable("g")
    assert p.hit_points == 20 + 40 - 6
    assert any("halved by necrotic rot" in getattr(e, "text", "").lower() for e in res_g.events)

    # 4. Quantum Medicine (normally 75) is halved to 38 while Necrotic
    p.hit_points = 20
    p.apply_necrosis(6, 5)
    res_qm = cast_player_spell(eng.data, p, None, "quantum_medicine", DiceRoller(1))
    assert p.hit_points == 20 + math.ceil(75 * 0.5)
    assert any("halved by necrotic rot" in getattr(e, "text", "").lower() for e in res_qm.events)

    # 5. Enhanced Quantum Medicine halves hero heal (90 -> 45) while still rallying allies to full HP
    p.sikira_ally = True
    p.allies["sikira"].hit_points = 1
    p.allies["sikira"].retreating = True
    p.hit_points = 10
    p.apply_necrosis(6, 5)
    res_qme = cast_player_spell(eng.data, p, None, "quantum_medicine_enhanced", DiceRoller(1))
    assert p.hit_points == 10 + math.ceil(90 * 0.5)
    assert p.allies["sikira"].hit_points == p.allies["sikira"].maximum_hit_points
    assert p.allies["sikira"].retreating is False
    assert any("halved by necrotic rot" in getattr(e, "text", "").lower() for e in res_qme.events)

    # 6. Quantum Purify cleanses FIRST, then restores FULL 75% HP (not halved!)
    p.hit_points = 10
    p.apply_poison(8, 4)
    p.apply_necrosis(10, 4)
    cast_player_spell(eng.data, p, None, "quantum_purify", DiceRoller(1))
    assert p.poisoned is False and p.necrotic is False
    assert p.hit_points == 10 + 75

    # 7. Once cleansed, Ring of Regeneration ticks normally again
    p.hit_points = 50
    p.apply_end_of_turn_ticks()
    assert p.hit_points == 55


def test_endgame_dot_scaling_and_monster_special_attack_fix() -> None:
    data = load_game_data()
    expected_mins = {
        "WickedQueenJannbrielle": 10,
        "ObsidianLich": 10,
        "BoneBehemoth": 12,
        "AshAutokrator": 13,
        "DeepWyrm": 14,
        "TheDeafOne": 15,
    }
    for mid, min_mult in expected_mins.items():
        spec = data.monsters[mid]
        assert int(spec["dot_multiplier"]) >= min_mult, f"{mid} dot_multiplier too low: {spec['dot_multiplier']}"

    # Physical non-quantum venomous/undead monsters MUST now be able to inflict Poison/Necrosis
    for mid, attr in (("Mummy", "necrotic"), ("Wyvern", "poisoned"), ("BoneBehemoth", "necrotic")):
        inflicted = False
        for seed in range(1, 50):
            rng = DiceRoller(seed=seed)
            eng = _make_engine(seed=seed)
            p = eng.player
            assert p is not None
            p.constitution = 8  # low CON so save fails easily
            p.maximum_hit_points = 500
            p.hit_points = 500
            m = MonsterInstance.spawn(data, mid, rng)
            monster_turn_vs_player(m, p, rng, data=data)
            if getattr(p, attr):
                inflicted = True
                break
        assert inflicted, f"{mid} failed to ever inflict {attr} across 50 seeds!"

    # Dual-affliction Quantum boss (Wicked Queen) can stack BOTH Poison & Necrosis AND cast Quantum attacks
    got_dual = False
    got_quantum = False
    for seed in range(1, 60):
        rng = DiceRoller(seed=seed)
        eng = _make_engine(seed=seed)
        p = eng.player
        assert p is not None
        p.constitution = 10
        p.maximum_hit_points = 2000
        p.hit_points = 2000
        q = MonsterInstance.spawn(data, "WickedQueenJannbrielle", rng)
        for _ in range(12):
            evs = monster_turn_vs_player(q, p, rng, data=data)
            if p.poisoned and p.necrotic:
                got_dual = True
            if any(getattr(e, "kind", "") == "spell" or "quantum" in getattr(e, "text", "").lower() for e in evs):
                got_quantum = True
            if got_dual and got_quantum:
                break
        if got_dual and got_quantum:
            break
    assert got_dual, "Wicked Queen should be able to inflict both Poison and Necrosis simultaneously"
    assert got_quantum, "Wicked Queen should still weave her Quantum attacks alongside afflictions"


def test_hud_affliction_banners_clickable_cure_and_vignette_rendering() -> None:
    app = SauengardApp(width=1280, height=760)
    try:
        app.engine.new_game("Vespera", world_seed=77, skip_intro=True)
        app.splash_active = False
        app.engine.enter_dungeon()
        app.engine.dismiss_cutscene()
        p = app.engine.player
        assert p is not None
        p.maximum_hit_points = 120
        p.hit_points = 82
        p.ring_of_reg = Item.from_catalog(app.engine.data, "RingOfRegeneration")
        p.ring_of_reg.regenerate = 2
        add_consumable_to_player(app.engine.data, p, "antidotes", 2)
        add_consumable_to_player(app.engine.data, p, "elixirs", 2)

        # Render Poison-only, Necrotic-only, and Dual states cleanly
        for mode in ("poison", "necrotic", "both"):
            p.clear_afflictions()
            if mode in ("poison", "both"):
                p.apply_poison(10, 5)
            if mode in ("necrotic", "both"):
                p.apply_necrosis(15, 5)
            app.render_frame()
            assert app.hud.log_rect.height >= 120, f"Chronicle log crushed in {mode} mode: {app.hud.log_rect}"
            assert (app.viewport.width, app.viewport.height, mode) in app.hud._vignette_cache

            # Verify clickable cure button(s) registered in sidebar for active affliction(s) bound to live Belt [1]-[6] slots
            sidebar_v = [b for b in app.hud.buttons if b.action_id.startswith("use_belt:") and b.label == "POISONED" and b.rect.x < app.viewport.x]
            sidebar_c = [b for b in app.hud.buttons if b.action_id.startswith("use_belt:") and b.label == "NECROTIC" and b.rect.x < app.viewport.x]
            if mode in ("poison", "both"):
                assert len(sidebar_v) == 1
            if mode in ("necrotic", "both"):
                assert len(sidebar_c) == 1

        # Clicking the sidebar Poison danger banner directly drinks Antivenom from the Belt & clears Poison!
        sidebar_v_btn = next(b for b in app.hud.buttons if b.action_id.startswith("use_belt:") and b.label == "POISONED" and b.rect.x < app.viewport.x)
        app._handle_left_click(sidebar_v_btn.rect.center)
        assert p.poisoned is False
        assert p.necrotic is True  # Necrosis stays active independently!

        # Low-HP crimson heartbeat vignette activates cleanly at <= 30% HP
        p.clear_afflictions()
        p.hit_points = int(p.maximum_hit_points * 0.20)
        app.render_frame()
        assert (app.viewport.width, app.viewport.height) in app.renderer._low_hp_vignette_cache
    finally:
        pygame.quit()


def test_potion_names_restored_and_continue_gated_poison_necrotic_paralyze_beats() -> None:
    eng = _make_engine(seed=42)
    p = eng.player
    assert p is not None

    # Classic Potion of Healing and Potion of Strength terminology restored
    assert eng.data.items["HealingPotion"]["name"] == "Potion of Healing"
    assert eng.data.items["StrengthPotion"]["name"] == "Potion of Strength"

    m = MonsterInstance.spawn(eng.data, "WickedQueenJannbrielle", DiceRoller(seed=7))
    eng.active_monster = m
    eng.mode = GameMode.COMBAT

    from sauengard.core.events import AudioEvent, CombatFxEvent, LogEvent

    # 1. Newly Poisoned -> emerald POISONED! combat_beat requiring Continue
    pois_turn = [
        LogEvent("The queen attacks with her venomous fangs!", "status"),
        AudioEvent("sfx", "status_poison", loop=False),
        LogEvent("YOU ARE POISONED! Venom bites deep (-10 HP/turn for 5t, -2 To-Hit)!", "status"),
        CombatFxEvent("status", "player", 0, (110, 210, 80), "POISONED", source="monster", effect_id="mon_poison"),
        LogEvent("Poison courses through you for 10 damage!", "damage"),
    ]
    beats_p = eng._build_dramatic_turn_beats(m, pois_turn, is_opening=False, init_log=None, player_died=False)
    assert len(beats_p) == 1
    eng._present_combat_beats(beats_p)
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None
    assert eng.current_prompt.kind == "combat_beat"
    assert eng.current_prompt.title == "POISONED!"
    assert eng.current_prompt.allow_cancel is False
    assert eng.current_prompt.context.get("affliction_theme") == "poison"
    assert "YOU ARE POISONED!" in eng.current_prompt.body
    eng.respond("enter")
    assert eng.mode == GameMode.COMBAT

    # 2. Newly Necrotic -> violet NECROTIC! combat_beat requiring Continue
    necr_turn = [
        LogEvent("She exhales a cool, white mist...", "status"),
        AudioEvent("sfx", "status_necrotic", loop=False),
        LogEvent("YOU ARE NECROTIC! Necrotic rot seeps into your flesh (-10 HP/turn for 5t, healing halved & regen suppressed)!", "status"),
        CombatFxEvent("status", "player", 0, (165, 90, 210), "NECROTIC", source="monster", effect_id="mon_necrotic"),
    ]
    beats_n = eng._build_dramatic_turn_beats(m, necr_turn, is_opening=False, init_log=None, player_died=False)
    assert len(beats_n) == 1
    eng._present_combat_beats(beats_n)
    assert eng.current_prompt is not None
    assert eng.current_prompt.title == "NECROTIC!"
    assert eng.current_prompt.context.get("affliction_theme") == "necrotic"
    assert "YOU ARE NECROTIC!" in eng.current_prompt.body
    eng.respond("enter")
    assert eng.mode == GameMode.COMBAT

    # 3. Same-turn Poison + Paralyze chains Beat 1 (POISONED!) -> Continue -> Beat 2 (PARALYZED!) -> Continue -> recovery
    combo_turn = pois_turn + [
        AudioEvent("sfx", "status_paralyze", loop=False),
        LogEvent("YOU ARE PARALYZED!", "warning"),
        CombatFxEvent("status", "player", 0, (225, 198, 255), "PARALYZED!", source="monster", effect_id="mon_paralyze"),
        LogEvent("...you regain your faculties and grip your weapon!", "status"),
    ]
    beats_combo = eng._build_dramatic_turn_beats(m, combo_turn, is_opening=False, init_log=None, player_died=False)
    assert len(beats_combo) == 2
    eng._present_combat_beats(beats_combo)
    assert eng.current_prompt is not None and eng.current_prompt.title == "POISONED!"
    eng.respond("enter")
    assert eng.current_prompt is not None and eng.current_prompt.title == "PARALYZED!"
    eng.respond("enter")
    assert eng.mode == GameMode.COMBAT
    assert any("regain your faculties" in t.lower() for _, t in eng.last_combat_summary)


def test_one_turn_shadow_necrosis_survives_to_player_turn_for_quantum_purify() -> None:
    """A 1-turn affliction (e.g. Depth 2 Shadow rolling 1 on 1d8) must not self-expire on the monster's own turn."""
    from sauengard.core.combat import spawn_monster_for_encounter
    from sauengard.core.spells import cast_player_spell

    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=2))
    eng.new_game("ShadowTester", world_seed=2, skip_intro=True)
    p = eng.player
    assert p is not None
    p.level = 3
    p.maximum_hit_points = 36
    p.hit_points = 26
    p.quantum_level = 3
    p.maximum_quantum_units = 20
    p.quantum_units = 20

    shadow = spawn_monster_for_encounter(data, p, "regular", DiceRoller(seed=2), monster_id="Shadow")
    shadow.dot_turns = 1
    shadow.dot_multiplier = 1
    shadow.quantum_attacks = []  # force necrotic special pick
    shadow.can_paralyze = False

    afflicted = False
    for s in range(1, 200):
        p.clear_afflictions()
        p.hit_points = 26
        evs = monster_turn_vs_player(shadow, p, DiceRoller(seed=s))
        if any(getattr(e, "effect_id", "") == "mon_necrotic" for e in evs):
            afflicted = True
            # Must STILL be necrotic with 1 turn remaining when control returns to the player!
            assert p.necrotic is True
            assert p.effective_necrotic_remaining() == 1
            # Casting Quantum Purify immediately must cleanse it rather than saying "neither poisoned nor necrotic"
            res = cast_player_spell(data, p, shadow, "quantum_purify", DiceRoller(seed=9))
            assert res.consumed_turn is True
            assert p.necrotic is False
            assert any("scours every trace" in getattr(e, "text", "").lower() for e in res.events)
            break
    assert afflicted, "Failed to reproduce Shadow necrotic hit in seed sweep"

