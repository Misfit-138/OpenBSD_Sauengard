"""Pure, zero-I/O Bestiary builder for Sauengard.

Dynamically inspects every monster in `data/monsters.json` (plus optional
supplemental field notes from `data/bestiary_notes.json`), computes exact
min-max stat ranges mirroring `DiceRoller.resolve_spec`, determines pursuit
tiers and encounter SFX cues, and orders the entire bestiary strictly from
weakest to strongest.

Adding a new monster to `data/monsters.json` automatically inserts it in the
correct power-ranked position in the Bestiary without touching any code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

from sauengard.core.combat import pick_monster_encounter_sfx
from sauengard.core.data_loader import GameData
from sauengard.core.dice import ability_modifier
from sauengard.core.models import BODY_ARCHETYPE_LABELS, classify_monster_body


@dataclass(frozen=True)
class StatRange:
    """Inclusive min..max range for a monster attribute or rolled resource."""

    low: int
    high: int

    @property
    def avg(self) -> float:
        return (self.low + self.high) / 2.0

    def format(self) -> str:
        if self.low == self.high:
            return str(self.low)
        return f"{self.low}-{self.high}"


@dataclass(frozen=True)
class BestiaryEntry:
    """Complete read-only Bestiary record for a single monster species."""

    rank: int
    id: str
    name: str
    proper_name: str
    display_name: str
    level: int
    is_boss: bool
    boss_role: str
    undead: bool
    quantum_energy: bool
    hp_range: StatRange
    ac_range: StatRange
    str_range: StatRange
    dex_range: StatRange
    con_range: StatRange
    int_range: StatRange
    wis_range: StatRange
    cha_range: StatRange
    xp_award: int
    gold_range: StatRange
    hit_dice_str: str
    armor_name: str
    pursuit_tier: str
    traits: tuple[str, ...]
    immunities: tuple[str, ...]
    resistances: tuple[str, ...]
    vulnerabilities: tuple[str, ...]
    canon_lore: str
    habitat: str
    ecology: str
    tactics: str
    encounter_sfx: str
    body_archetype: str = "flesh"
    body_archetype_label: str = "Flesh"

    @property
    def is_unique_boss(self) -> bool:
        """True for singular named story bosses (e.g. Queen Jannbrielle, The Deaf One) rather than repeatable throne/shrine bosses."""
        return bool(self.is_boss and self.proper_name and self.proper_name != "None")


def format_bestiary_slain_label(entry: BestiaryEntry, kills: int) -> str:
    """Format the Bestiary slain badge text — unique story bosses show 'Slain' / 'Unslain' with no numeric count."""
    k = max(0, int(kills))
    if entry.is_unique_boss:
        return "Slain" if k > 0 else "Unslain"
    return f"Slain: {k}"


def _spec_range(
    spec: Any,
    *,
    level: int = 1,
    con_mod_range: tuple[int, int] = (0, 0),
    clamp_min: int | None = None,
) -> StatRange:
    """Compute exact inclusive (min, max) bounds for a JSON dice/stat spec."""
    if isinstance(spec, (int, float)):
        low = high = int(spec)
    elif isinstance(spec, dict):
        if "randint" in spec:
            lo, hi = spec["randint"]
            low, high = int(lo), int(hi)
        elif "dice" in spec:
            cnt, sides = spec["dice"]
            c, s = max(0, int(cnt)), max(0, int(sides))
            low, high = c, c * s
        elif "level_mult_randint" in spec:
            lo, hi = spec["level_mult_randint"]
            low, high = level * int(lo), level * int(hi)
        else:
            low = high = 0
        if spec.get("add_con_mod"):
            low += con_mod_range[0]
            high += con_mod_range[1]
    else:
        low = high = 0

    if low > high:
        low, high = high, low
    if clamp_min is not None:
        low = max(clamp_min, low)
        high = max(clamp_min, high)
    return StatRange(low, high)


def _clean_prose(raw: str) -> str:
    """Normalize terminal-era spacing/newlines in canon introductions."""
    cleaned = re.sub(r"\s+", " ", raw or "").strip()
    return cleaned.replace("\u2026", "...")


def _determine_boss_role(mid: str, monsters_data: dict[str, Any]) -> tuple[bool, str]:
    """Identify whether a monster is a boss and what crown/shrine role it holds."""
    final_boss = monsters_data.get("final_boss", "WickedQueenJannbrielle")
    act2_boss = monsters_data.get("act2_final_boss", "TheDeafOne")
    king_bosses = set(monsters_data.get("king_bosses", []))
    prophets = set(monsters_data.get("undead_prophets", []))

    if mid == act2_boss:
        return True, "Architect of Silence"
    if mid == final_boss:
        return True, "Final Sovereign"
    if mid == "CrimsonGhost":
        return True, "Undying Phantom"
    if mid in king_bosses:
        return True, "Throne Boss"
    if mid in prophets:
        return True, "Shrine Boss"
    return False, ""


def _pursuit_tier_label(
    is_boss: bool,
    int_range: StatRange,
    wis_range: StatRange,
    rules: dict[str, Any],
) -> str:
    """Mirror GameEngine._pursuit_tier cleanly for Bestiary display."""
    if is_boss:
        return "Stationary Boss (Never Pursues)"
    pcfg = rules.get("osr_pursuit", {})
    cunning = max(int(round(wis_range.avg)), int(round(int_range.avg)))
    dreg_max = int(pcfg.get("dreg_max_cunning", 9))
    hunter_max = int(pcfg.get("hunter_max_cunning", 13))
    dreg_steps = int(pcfg.get("dreg_steps", 1))
    hunter_steps = int(pcfg.get("hunter_steps", 2))
    wise_steps = int(pcfg.get("wise_steps", 3))
    if cunning <= dreg_max:
        return f"Dreg ({dreg_steps} step to shake)"
    if cunning <= hunter_max:
        return f"Hunter ({hunter_steps} steps to shake)"
    return f"Wise Stalker ({wise_steps} steps to shake)"


def _encounter_sfx_for_spec(mid: str, display_name: str, undead: bool, is_boss: bool, boss_role: str) -> str:
    """Resolve the exact encounter SFX key using the canonical combat selector."""
    boss_kind = "queen" if mid == "WickedQueenJannbrielle" else ("boss" if is_boss else "")
    stub = SimpleNamespace(
        id=mid,
        display_name=display_name,
        undead=undead,
        boss_kind=boss_kind,
    )
    return pick_monster_encounter_sfx(stub)  # type: ignore[arg-type]


def _lookup_field_notes(
    mid: str,
    *,
    is_boss: bool,
    undead: bool,
    quantum_energy: bool,
    notes_data: dict[str, Any],
) -> tuple[str, str, str]:
    """Return (habitat, ecology, tactics) from bestiary_notes.json with archetype fallback."""
    monsters_notes = notes_data.get("monsters", {})
    rec = monsters_notes.get(mid)
    if isinstance(rec, dict):
        return (
            str(rec.get("habitat", "")).strip(),
            str(rec.get("ecology", "")).strip(),
            str(rec.get("tactics", "")).strip(),
        )
    fallbacks = notes_data.get("archetype_fallbacks", {})
    key = "boss" if is_boss else ("undead" if undead else ("wyrd" if quantum_energy else "default"))
    fb = fallbacks.get(key) or fallbacks.get("default") or {}
    return (
        str(fb.get("habitat", "Subterranean Corridors of Sauengard")).strip(),
        str(fb.get("ecology", "A grim denizen lurking beneath the Black Mountain.")).strip(),
        str(fb.get("tactics", "Keep your shield raised and strike decisively.")).strip(),
    )


def build_bestiary(data: GameData) -> list[BestiaryEntry]:
    """Build the complete Bestiary catalog ordered strictly weakest -> strongest."""
    raw_entries: list[tuple[tuple[float, float, float, float, str], dict[str, Any]]] = []

    for mid, spec in data.monsters.items():
        level = int(spec.get("level", 1))
        name = str(spec.get("name", mid))
        proper_raw = str(spec.get("proper_name", "None") or "None")
        display_name = proper_raw if proper_raw and proper_raw != "None" else name

        con_range = _spec_range(spec.get("constitution", 10), level=level)
        con_mod_range = (ability_modifier(con_range.low), ability_modifier(con_range.high))

        hp_range = _spec_range(spec.get("hit_points", 10), level=level, con_mod_range=con_mod_range, clamp_min=1)
        ac_range = _spec_range(spec.get("armor_class", 10), level=level)
        str_range = _spec_range(spec.get("strength", 10), level=level)
        dex_range = _spec_range(spec.get("dexterity", 10), level=level)
        int_range = _spec_range(spec.get("intelligence", 10), level=level)
        wis_range = _spec_range(spec.get("wisdom", 10), level=level)
        cha_range = _spec_range(spec.get("charisma", 10), level=level)
        gold_range = _spec_range(spec.get("gold", 0), level=level, clamp_min=0)
        xp_award = int(spec.get("experience_award", 0))

        is_boss, boss_role = _determine_boss_role(mid, data.monsters_data)
        undead = bool(spec.get("undead", False))
        quantum_energy = bool(spec.get("quantum_energy", False))

        n_hd = int(spec.get("number_of_hd", 1))
        hd_sides = int(spec.get("hit_dice", 6))
        wb = int(spec.get("weapon_bonus", 0))
        hit_dice_str = f"{n_hd}d{hd_sides}" + (f"+{wb}" if wb > 0 else "")

        traits: list[str] = []
        if is_boss and boss_role:
            traits.append(boss_role)
        if undead:
            traits.append("Undead")
        if quantum_energy:
            traits.append("Wyrd Caster")
        if spec.get("can_paralyze"):
            pt = int(spec.get("paralyze_turns", 1))
            traits.append(f"Paralyze ({pt}t)")
        if spec.get("can_poison"):
            traits.append("Poison")
        if spec.get("necrotic"):
            traits.append("Necrotic")
        if spec.get("multi_attack"):
            traits.append("Multi-Attack")
        elif spec.get("lesser_multi_attack"):
            traits.append("Swift Strike")

        habitat, ecology, tactics = _lookup_field_notes(
            mid,
            is_boss=is_boss,
            undead=undead,
            quantum_energy=quantum_energy,
            notes_data=data.bestiary_notes,
        )

        # Sort strictly weakest -> strongest: Challenge Level, avg HP, avg AC, avg STR, display_name
        sort_key = (float(level), hp_range.avg, ac_range.avg, str_range.avg, display_name.lower())
        raw_entries.append(
            (
                sort_key,
                {
                    "id": mid,
                    "name": name,
                    "proper_name": proper_raw,
                    "display_name": display_name,
                    "level": level,
                    "is_boss": is_boss,
                    "boss_role": boss_role,
                    "undead": undead,
                    "quantum_energy": quantum_energy,
                    "hp_range": hp_range,
                    "ac_range": ac_range,
                    "str_range": str_range,
                    "dex_range": dex_range,
                    "con_range": con_range,
                    "int_range": int_range,
                    "wis_range": wis_range,
                    "cha_range": cha_range,
                    "xp_award": xp_award,
                    "gold_range": gold_range,
                    "hit_dice_str": hit_dice_str,
                    "armor_name": str(spec.get("armor_name", "hide") or "hide"),
                    "pursuit_tier": _pursuit_tier_label(is_boss, int_range, wis_range, data.rules),
                    "traits": tuple(traits),
                    "immunities": tuple(str(x) for x in spec.get("immunities", []) if x),
                    "resistances": tuple(str(x) for x in spec.get("resistances", []) if x),
                    "vulnerabilities": tuple(str(x) for x in spec.get("vulnerabilities", []) if x),
                    "canon_lore": _clean_prose(str(spec.get("introduction", ""))),
                    "habitat": habitat,
                    "ecology": ecology,
                    "tactics": tactics,
                    "encounter_sfx": _encounter_sfx_for_spec(mid, display_name, undead, is_boss, boss_role),
                    "body_archetype": (
                        _body := classify_monster_body(
                            mid,
                            name,
                            str(spec.get("armor_name", "hide") or "hide"),
                            undead=undead,
                        )
                    ),
                    "body_archetype_label": BODY_ARCHETYPE_LABELS[_body],
                },
            )
        )

    raw_entries.sort(key=lambda pair: pair[0])
    return [BestiaryEntry(rank=idx, **payload) for idx, (_, payload) in enumerate(raw_entries, start=1)]


def filter_bestiary(
    entries: Sequence[BestiaryEntry],
    filter_id: str,
    slain_counts: Mapping[str, int] | None = None,
    discovered_ids: set[str] | frozenset[str] | None = None,
) -> list[BestiaryEntry]:
    """Filter ranked Bestiary entries by tier, boss status, discovered status, or slain count."""
    if filter_id == "lv1_4":
        return [e for e in entries if 1 <= e.level <= 4]
    if filter_id == "lv5_9":
        return [e for e in entries if 5 <= e.level <= 9]
    if filter_id == "lv10_14":
        return [e for e in entries if 10 <= e.level <= 14]
    if filter_id == "lv15_20":
        return [e for e in entries if e.level >= 15]
    if filter_id == "bosses":
        return [e for e in entries if e.is_boss]
    if filter_id == "discovered":
        seen = discovered_ids or set()
        return [e for e in entries if e.id in seen]
    if filter_id == "slain":
        counts = slain_counts or {}
        # The Crimson Ghost is beyond death and is never counted under Slain.
        return [e for e in entries if e.id != "CrimsonGhost" and int(counts.get(e.id, 0)) > 0]
    return list(entries)
