"""Deterministic tests for combat math, all 29 Quantum Wyrdness spells, and bug fixes 2, 3, 4."""

from __future__ import annotations

from sauengard.core.combat import (
    ally_melee,
    check_pre_combat_reaction,
    player_melee,
    roll_death_save,
    spawn_monster_for_encounter,
)
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.models import Item, MonsterInstance, PlayerState
from sauengard.core.spells import SPELL_HANDLERS, cast_player_spell, cast_vozzbozz_spell


class ScriptedRoller(DiceRoller):
    """Deterministic roller returning exact scripted values for unit tests."""

    def __init__(self, values: list[int]) -> None:
        super().__init__(seed=1)
        self._values = list(values)
        self._idx = 0

    def _next(self, low: int, high: int) -> int:
        if self._idx < len(self._values):
            v = self._values[self._idx]
            self._idx += 1
            return max(low, min(high, v))
        return low

    def randint(self, low: int, high: int) -> int:
        return self._next(low, high)

    def d20(self) -> int:
        return self._next(1, 20)

    def roll(self, count: int, sides: int) -> int:
        return sum(self._next(1, sides) for _ in range(count))


def test_all_29_quantum_spells_registered_and_runnable() -> None:
    data = load_game_data()
    spells = data.spells_data["player_spells"]
    assert len(spells) == 29
    for sp in spells:
        assert sp["id"] in SPELL_HANDLERS, f"Missing handler for {sp['id']}"

    rng = DiceRoller(seed=42)
    p = PlayerState.create_new(data, "Tester", data.rules["starting_stats"]["defaults"], world_seed=1)
    p.level = 20
    p.quantum_level = 6
    p.maximum_quantum_units = 1000
    p.quantum_units = 1000
    p.acumen = 6
    p.wisdom = 18
    p.intelligence = 18
    p.charisma = 18
    p.hit_points = 5
    p.maximum_hit_points = 100
    p.poisoned = True

    for sp in spells:
        target = MonsterInstance.spawn(data, "Skeleton" if sp.get("undead_only") else "Orc", rng)
        target.hit_points = 80
        res = cast_player_spell(data, p, target, sp["id"], rng)
        assert isinstance(res.events, list)


def test_player_melee_quantum_strength_and_extra_attack() -> None:
    data = load_game_data()
    p = PlayerState.create_new(data, "Fighter", {"strength": 16, "dexterity": 14, "constitution": 14, "intelligence": 10, "wisdom": 12, "charisma": 10}, world_seed=1)
    p.level = 5
    p.acumen = 3
    p.extra_attack = True
    p.quantum_strength_effect = True
    m = MonsterInstance.spawn(data, "Orc", DiceRoller(seed=1))
    m.armor_class = 15

    # First roll 2 -> total = 2 + 3 + 2 + 0 = 7 (miss), Extra Attack roll 15 -> total 20 (hit!), 5d10 all 5s = 25
    # Base dmg = ceil((25 + 3 + 0) * 2.0) = 56; Slashing Short Sword vs Flesh Orc (+15%) -> ceil(56 * 1.15) = 65
    dmg, events = player_melee(p, m, ScriptedRoller([2, 15, 5, 5, 5, 5, 5]))
    assert dmg == 65
    assert any("Extra Attack" in getattr(e, "text", "") for e in events)


def test_bug2_boss_spawner_creates_fresh_instances() -> None:
    data = load_game_data()
    p = PlayerState.create_new(data, "Hero", data.rules["starting_stats"]["defaults"], world_seed=1)
    p.sikira_ally = True
    b1 = spawn_monster_for_encounter(data, p, "king", DiceRoller(seed=7))
    b2 = spawn_monster_for_encounter(data, p, "king", DiceRoller(seed=7))
    assert b1 is not b2
    assert b1.name.count("Dreadnought") == 1
    assert b2.name.count("Dreadnought") == 1

    # The Crimson Ghost must ALWAYS be simply "The Crimson Ghost" — never "Dreadnought" or a random epithet!
    for kind in ("crimson_ghost_duel1", "crimson_ghost_duel2", "elite", "legendary", "exit"):
        cg = spawn_monster_for_encounter(data, p, kind, DiceRoller(seed=13), monster_id="CrimsonGhost")
        assert cg.name == "The Crimson Ghost"
        assert cg.proper_name == "The Crimson Ghost"
        assert cg.display_name == "The Crimson Ghost"
        assert cg.named_ref == "The Crimson Ghost"
        assert "Dreadnought" not in cg.display_name


def test_bug3_monster_likes_you_never_loops_infinitely() -> None:
    data = load_game_data()
    p = PlayerState.create_new(data, "Charmer", {"strength": 10, "dexterity": 10, "constitution": 10, "intelligence": 10, "wisdom": 10, "charisma": 16}, world_seed=1)
    # Reproduce the exact old infinite-loop condition:
    # base armor.ac < 18, but ac + armor_bonus >= 18, and every other slot & HP maxed!
    p.armor = Item.from_catalog(data, "HalfPlate")  # ac=16
    p.armor.armor_bonus = 2  # 16 + 2 == 18
    p.shield = Item.from_catalog(data, "QuantumTowerShield")  # ac=3
    p.wielded_weapon.damage_bonus = 15
    p.wielded_weapon.to_hit_bonus = 6
    p.boots.ac = 3
    p.hit_points = p.maximum_hit_points

    m = MonsterInstance.spawn(data, "DarkElfManipulator", DiceRoller(seed=1))
    m.intelligence = 16
    m.charisma = 16
    peaceful, logs = check_pre_combat_reaction(data, p, m, ScriptedRoller([20, 500]))
    assert peaceful is True
    assert p.gold >= 100
    assert logs


def test_bug4_ally_melee_uses_ally_stats_for_crit() -> None:
    data = load_game_data()
    p = PlayerState.create_new(data, "Hero", data.rules["starting_stats"]["defaults"], world_seed=1)
    ally = p.allies["torbron"]
    m = MonsterInstance.spawn(data, "Gnoll", DiceRoller(seed=1))
    m.armor_class = 12
    # Tor'Bron has acumen=4, dex_mod=+2, weapon to_hit=+5 => +11. Roll 11 -> total 22 >= AC+10 -> CRIT!
    dmg, events = ally_melee(ally, m, ScriptedRoller([11] + [6] * 30))
    assert dmg > 0
    assert any("CRITICAL!" in getattr(e, "text", "") for e in events)


def test_vozzbozz_and_death_saves_and_status_tick_order() -> None:
    data = load_game_data()
    p = PlayerState.create_new(data, "Hero", data.rules["starting_stats"]["defaults"], world_seed=1)
    m = MonsterInstance.spawn(data, "Orc", DiceRoller(seed=1))
    m.hit_points = 50
    dmg, _ = cast_vozzbozz_spell(p.allies["vozzbozz"], m, DiceRoller(seed=1))
    assert dmg == 50  # Spoken Word Kill when < 100 HP

    # Death save Nat 20 revives immediately
    status, _, _, _ = roll_death_save(0, 2, ScriptedRoller([20]))
    assert status == "revived"
    # Death save Nat 1 adds 2 failures
    status, _, fails, _ = roll_death_save(0, 1, ScriptedRoller([1]))
    assert status == "dead" and fails == 3

    # End-of-turn tick order: regen happens BEFORE poison DoT (so lethal poison still drops HP <= 0)
    p.ring_of_reg = Item.from_catalog(data, "RingOfRegeneration")
    p.ring_of_reg.regenerate = 1
    p.maximum_hit_points = 20
    p.hit_points = 2
    p.poisoned = True
    p.dot_multiplier = 4
    p.dot_turns = 3
    p.apply_end_of_turn_ticks()
    assert p.hit_points == -1  # 2 + 1 (regen) - 4 (poison) = -1
