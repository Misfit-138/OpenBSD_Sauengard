"""Deterministic, injectable dice and RNG utilities for Sauengard.

Wrapping Python's random.Random in DiceRoller lets unit tests lock down an
exact seed (so every combat roll, spell save, and procedural floor is 100%
reproducible) while normal gameplay uses OS entropy.
"""

from __future__ import annotations

import math
import random
from typing import Any, Sequence, TypeVar

T = TypeVar("T")


def ability_modifier(score: int) -> int:
    """Standard d20 ability modifier: floor((score - 10) / 2)."""
    return math.floor((score - 10) / 2)


class DiceRoller:
    """Thin wrapper over random.Random providing tabletop dice helpers."""

    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)

    def roll(self, count: int, sides: int) -> int:
        """Roll `count` dice with `sides` faces each and return their sum."""
        if count <= 0 or sides <= 0:
            return 0
        return sum(self._rng.randint(1, sides) for _ in range(count))

    def d20(self) -> int:
        """Convenience roll for a single 20-sided die."""
        return self._rng.randint(1, 20)

    def randint(self, low: int, high: int) -> int:
        """Return a random integer N such that low <= N <= high."""
        return self._rng.randint(low, high)

    def choice(self, seq: Sequence[T]) -> T:
        """Pick one random element from a non-empty sequence."""
        return self._rng.choice(seq)

    def shuffle(self, seq: list[Any]) -> None:
        """Shuffle a list in place using this roller's RNG."""
        self._rng.shuffle(seq)

    def chance(self, probability: float) -> bool:
        """Return True with the given probability in [0.0, 1.0]."""
        return self._rng.random() < probability

    def resolve_spec(self, spec: Any, *, level: int = 1, con_mod: int = 0) -> int:
        """Resolve either a fixed integer or a JSON dice/range spec.

        Supported JSON spec shapes (used in data/monsters.json):
        - 42                                          -> 42
        - {"randint": [5, 10]}                        -> randint(5, 10)
        - {"randint": [5, 10], "add_con_mod": true}   -> randint(5, 10) + con_mod
        - {"dice": [2, 6]}                            -> roll(2, 6)
        - {"level_mult_randint": [5, 6], "add_con_mod": true} -> level * randint(5, 6) + con_mod
        """
        if isinstance(spec, (int, float)):
            return int(spec)
        if not isinstance(spec, dict):
            return 0

        if "randint" in spec:
            low, high = spec["randint"]
            val = self.randint(int(low), int(high))
        elif "dice" in spec:
            cnt, sides = spec["dice"]
            val = self.roll(int(cnt), int(sides))
        elif "level_mult_randint" in spec:
            low, high = spec["level_mult_randint"]
            val = level * self.randint(int(low), int(high))
        else:
            val = 0

        if spec.get("add_con_mod"):
            val += con_mod
        return val
