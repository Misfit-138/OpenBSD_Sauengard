"""Decoupled First-Encounter vs. Procedural Repeat-Encounter Description Generator.

Design rules:
- Zero I/O: receives loaded JSON phrase pools (`GameData.encounter_phrases`) and returns
  plain strings usable by both the graphical HUD/Encounter Card and Chronicle log.
- First encounter with any monster ID ALWAYS returns its original untouched verbose
  `monster.introduction` from `data/monsters.json` and records the monster ID in
  `player.encountered_monsters` (persisted in JSON saves).
- Repeat encounters assemble a concise monster-specific core intro plus 1 or 2
  archetype-matched flavor phrases drawn from DISTINCT slots (`entrance`, `condition`,
  `demeanor`) while respecting a rolling history buffer so phrases do not repeat back-to-back.
"""

from __future__ import annotations

from collections import deque
from typing import Any

from sauengard.core.dice import DiceRoller
from sauengard.core.models import MonsterInstance, PlayerState

SLOT_ORDER: tuple[str, str, str] = ("entrance", "condition", "demeanor")


class EncounterDescriptionGenerator:
    """Stateful, I/O-free encounter prose builder with rolling repeat-avoidance history."""

    def __init__(self, phrases_data: dict[str, Any]) -> None:
        self.data = phrases_data
        self.history_size = max(4, int(phrases_data.get("history_size", 14)))
        self.always_full_ids: set[str] = set(phrases_data.get("always_full_intro_ids", []))
        self.profiles: dict[str, dict[str, Any]] = phrases_data.get("monster_profiles", {})
        self.slots: dict[str, list[dict[str, Any]]] = phrases_data.get("slots", {})

        self._recent_phrase_ids: deque[str] = deque(maxlen=self.history_size)
        self._last_intro_by_monster: dict[str, str] = {}

    def reset_history(self) -> None:
        """Clear rolling session history (e.g. when starting or loading a new run)."""
        self._recent_phrase_ids.clear()
        self._last_intro_by_monster.clear()

    def tags_for_monster(self, monster: MonsterInstance) -> set[str]:
        """Resolve all applicable archetype/trait tags for a monster (always includes 'universal')."""
        profile = self.profiles.get(monster.id)
        if profile and profile.get("tags"):
            tags = {str(t) for t in profile["tags"]}
        else:
            # Safe automatic fallback if a custom monster is ever added to monsters.json
            tags = {"undead_corporeal"} if monster.undead else {"humanoid"}
            if monster.quantum_attacks:
                tags.add("quantum")
        tags.add("universal")
        return tags

    def build_description(
        self,
        monster: MonsterInstance,
        player: PlayerState,
        rng: DiceRoller,
    ) -> tuple[str, bool]:
        """Return `(description_text, is_first_encounter)` and record newly seen monster IDs."""
        mid = monster.id
        already_seen = mid in player.encountered_monsters

        # 1. First encounter (or unique climax boss): preserve full original lore untouched!
        if (not already_seen) or (mid in self.always_full_ids):
            if not already_seen:
                player.encountered_monsters.append(mid)
            orig = (monster.introduction or "").strip()
            if orig:
                return orig, True
            return f"A hostile {monster.display_name} emerges from the torchlit gloom!", True

        # 2. Repeat encounter: brief monster core intro + 1-2 distinct-slot archetype phrases!
        profile = self.profiles.get(mid, {})
        intros = [str(s).strip() for s in profile.get("intros", []) if str(s).strip()]
        if not intros:
            intros = [f"Another {monster.display_name} steps into the torchlight, ready for blood."]

        last_intro = self._last_intro_by_monster.get(mid)
        intro_pool = [s for s in intros if s != last_intro] if len(intros) > 1 else intros
        core_intro = str(rng.choice(intro_pool or intros))
        self._last_intro_by_monster[mid] = core_intro

        monster_tags = self.tags_for_monster(monster)
        # Pick 1 phrase (~25%) or 2 phrases (~75%) from DISTINCT slots in natural narrative order
        num_extras = 1 if rng.randint(1, 100) <= 25 else 2
        available_slots = [sl for sl in SLOT_ORDER if self._eligible_for_slot(sl, monster_tags)]
        if len(available_slots) > num_extras:
            # Sample distinct slots without replacement, then sort back into natural narrative order
            chosen_set: list[str] = []
            pool_slots = list(available_slots)
            for _ in range(num_extras):
                pick = str(rng.choice(pool_slots))
                chosen_set.append(pick)
                pool_slots.remove(pick)
            chosen_slots = [sl for sl in SLOT_ORDER if sl in chosen_set]
        else:
            chosen_slots = available_slots[:num_extras]

        parts: list[str] = [core_intro]
        for slot_name in chosen_slots:
            phrase = self._pick_slot_phrase(slot_name, monster_tags, rng)
            if phrase:
                parts.append(phrase)

        return " ".join(parts), False

    def _eligible_for_slot(self, slot_name: str, monster_tags: set[str]) -> list[dict[str, Any]]:
        """Return all phrases in `slot_name` compatible with `monster_tags`."""
        entries = self.slots.get(slot_name, [])
        eligible: list[dict[str, Any]] = []
        # Stone constructs shouldn't pull generic flesh/organic universal phrases if specific ones exist
        for entry in entries:
            etags = {str(t) for t in entry.get("tags", [])}
            if etags & monster_tags:
                eligible.append(entry)
        return eligible

    def _pick_slot_phrase(
        self,
        slot_name: str,
        monster_tags: set[str],
        rng: DiceRoller,
    ) -> str:
        """Select a non-recent phrase from `slot_name`, preferring monster-specific tags over universal."""
        eligible = self._eligible_for_slot(slot_name, monster_tags)
        if not eligible:
            return ""

        recent = set(self._recent_phrase_ids)
        fresh = [e for e in eligible if str(e.get("id", "")) not in recent]
        candidates = fresh if fresh else eligible

        # Prefer archetype/trait-specific flavor over generic 'universal' ~75% of the time so foes feel distinct!
        specific = [e for e in candidates if "universal" not in e.get("tags", [])]
        if specific and rng.randint(1, 100) <= 75:
            pick = rng.choice(specific)
        else:
            pick = rng.choice(candidates)

        pid = str(pick.get("id", ""))
        if pid:
            self._recent_phrase_ids.append(pid)
        return str(pick.get("text", "")).strip()
