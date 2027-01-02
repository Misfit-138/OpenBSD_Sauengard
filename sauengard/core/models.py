"""Core data models: Item, Ally, MonsterInstance, and PlayerState.

All models are plain dataclasses with clean `.to_dict()` / `.from_dict()`
methods for cross-platform JSON saves (zero pickle fragility).

Bugs squashed here:
- Bug 2: Monsters are always freshly instantiated from data/monsters.json
  (never mutating shared module-level boss singletons).
- Bug 5: `PlayerState.active_allies()` returns all recruited allies
  independently, never gating Tor'Bron/Magnus/Vozzbozz on `sikira_ally`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from sauengard.core.data_loader import GameData
from sauengard.core.dice import DiceRoller, ability_modifier


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------

@dataclass
class Item:
    """A single weapon, armor, shield, boots, cloak, ring, or consumable."""

    id: str
    name: str
    item_type: str
    buy_price: int = 0
    sell_price: int = 0
    minimum_level: int = 1
    a_an: str = "a"
    # Equipment-specific stats (unused fields remain 0)
    damage_bonus: int = 0
    to_hit_bonus: int = 0
    ac: int = 0
    armor_bonus: int = 0
    stealth: int = 0
    regenerate: int = 0
    protect: int = 0
    # Classic Diablo 1 equipment wear & Lucino masterwork tempering (0 max_durability = never wears)
    max_durability: int = 0
    durability: int = -1
    tempered: bool = False
    # Two-handed grip flag (slings shield while wielded for heavier strikes) & Diablo-1 weapon affixes
    two_handed: bool = False
    prefix_id: str = ""
    suffix_id: str = ""
    affix_mods: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.max_durability == 0:
            self.max_durability = self._default_max_durability()
        if self.durability < 0:
            self.durability = self.max_durability
        else:
            self.durability = max(0, min(self.max_durability, int(self.durability)))

    def _default_max_durability(self) -> int:
        """Compute baseline durability for repairable combat gear (bare hands / no-gear / rings never wear)."""
        low_id = (self.id or "").lower()
        low_name = (self.name or "").lower()
        if low_id in ("barefists", "noarmor", "noshield", "noboots", "nocloak") or low_name.startswith(("bare ", "no ")):
            return 0
        lvl = max(1, int(self.minimum_level))
        if self.item_type == "Weapons":
            return 36 + lvl * 3
        if self.item_type == "Armor":
            return 42 + lvl * 4
        if self.item_type == "Shields":
            return 38 + lvl * 3
        if self.item_type == "Boots":
            return 34 + lvl * 2
        return 0

    @property
    def enchant_tier(self) -> int:
        """Return trailing +N forge/heirloom enchantment tier parsed from item name (0 if unenchanted)."""
        parts = (self.name or "").rsplit(" +", 1)
        if len(parts) == 2 and parts[1].isdigit():
            return int(parts[1])
        return 0

    @property
    def is_repairable(self) -> bool:
        """Return True if this item accumulates combat wear and can be mended at Lucino's forge."""
        return self.max_durability > 0

    @property
    def durability_ratio(self) -> float:
        """Fraction of remaining durability in `[0.0, 1.0]` (1.0 for non-wearing items)."""
        if self.max_durability <= 0:
            return 1.0
        return max(0.0, min(1.0, self.durability / float(self.max_durability)))

    @property
    def condition_label(self) -> str:
        """Human-readable grimdark gear condition tier (`Pristine`, `Worn`, `Notched`, `Battered`)."""
        if self.max_durability <= 0:
            return "Pristine"
        ratio = self.durability_ratio
        if ratio >= 0.75:
            return "Pristine"
        if ratio >= 0.35:
            return "Worn"
        if ratio > 0.10:
            return "Notched"
        return "Battered"

    @property
    def wear_penalty(self) -> int:
        """Combat effectiveness penalty when neglected (0 while Pristine/Worn, -1 Notched, -2 Battered)."""
        if self.max_durability <= 0:
            return 0
        ratio = self.durability_ratio
        if ratio >= 0.35:
            return 0
        if ratio > 0.10:
            return -1
        return -2

    def repair_cost(self) -> int:
        """Gold required for Lucino to restore this item to full durability (0 if already pristine)."""
        if self.max_durability <= 0 or self.durability >= self.max_durability:
            return 0
        missing = (self.max_durability - self.durability) / float(self.max_durability)
        base_val = max(22, int(self.buy_price or (self.sell_price * 3)))
        return max(3, int(round(base_val * 0.22 * missing)))

    def apply_wear(self, amount: int = 1) -> str | None:
        """Reduce durability by `amount`; returns the new condition label only on crossing into Notched/Battered."""
        if self.max_durability <= 0 or amount <= 0 or self.durability <= 0:
            return None
        before = self.condition_label
        self.durability = max(0, self.durability - int(amount))
        after = self.condition_label
        if after != before and after in ("Notched", "Battered"):
            return after
        return None

    def repair_full(self) -> None:
        """Restore this item to 100% durability."""
        if self.max_durability > 0:
            self.durability = self.max_durability

    @classmethod
    def from_catalog(cls, data: GameData, item_id: str) -> "Item":
        """Instantiate a fresh Item from data/items.json."""
        raw = data.items[item_id]
        return cls(
            id=item_id,
            name=raw["name"],
            item_type=raw["item_type"],
            buy_price=int(raw.get("buy_price", 0)),
            sell_price=int(raw.get("sell_price", 0)),
            minimum_level=int(raw.get("minimum_level", 1)),
            a_an=str(raw.get("a_an", "a")),
            damage_bonus=int(raw.get("damage_bonus", 0)),
            to_hit_bonus=int(raw.get("to_hit_bonus", 0)),
            ac=int(raw.get("ac", 0)),
            armor_bonus=int(raw.get("armor_bonus", 0)),
            stealth=int(raw.get("stealth", 0)),
            regenerate=int(raw.get("regenerate", 0)),
            protect=int(raw.get("protect", 0)),
            two_handed=bool(raw.get("two_handed", False)),
        )

    def summary(self) -> str:
        """Concise human-readable stat summary for HUD/shop/inventory."""
        cond_tag = f" [{self.condition_label}]" if self.wear_penalty < 0 else ""
        if self.item_type == "Weapons":
            hand_tag = " [2H]" if self.two_handed else ""
            return f"{self.name}{hand_tag} (Dmg {self.damage_bonus:+d}, Hit {self.to_hit_bonus:+d}){cond_tag}"
        if self.item_type == "Armor":
            extra = f" {self.armor_bonus:+d}" if self.armor_bonus else ""
            return f"{self.name} (AC {self.ac}{extra}){cond_tag}"
        if self.item_type == "Shields":
            return f"{self.name} (AC {self.ac:+d}){cond_tag}"
        if self.item_type == "Boots":
            if self.stealth:
                return f"{self.name} (AC {self.ac:+d}, Stealth {self.stealth:+d}){cond_tag}"
            return f"{self.name} (AC {self.ac:+d}){cond_tag}"
        if self.item_type == "Cloaks":
            return f"{self.name} (Stealth {self.stealth:+d})"
        if self.item_type == "Rings of Regeneration":
            return f"{self.name} ({self.regenerate:+d} HP/turn)"
        if self.item_type == "Rings of Protection":
            return f"{self.name} ({self.protect:+d} Prot)"
        return self.name

    @property
    def weapon_damage_type(self) -> str:
        """Return physical damage family for weapons: 'crushing', 'cleaving', or 'slashing'."""
        low_id = (self.id or "").lower()
        low_nm = (self.name or "").lower()
        if any(k in low_id or k in low_nm for k in ("mace", "flail", "morning", "hammer", "maul", "club", "fist", "bare")):
            return "crushing"
        if "axe" in low_id or "axe" in low_nm:
            return "cleaving"
        return "slashing"

    @property
    def weapon_type_label(self) -> str:
        """Return human-readable damage type name ('Crushing', 'Cleaving', or 'Slashing')."""
        return {
            "crushing": "Crushing",
            "cleaving": "Cleaving",
            "slashing": "Slashing",
        }[self.weapon_damage_type]

    @property
    def handedness_label(self) -> str:
        """Return 'Two-Handed' or 'One-Handed' for weapon UI tags."""
        return "Two-Handed" if self.two_handed else "One-Handed"

    @property
    def is_flail(self) -> bool:
        """Return True for chain-linked flails (drives distinct chain-whirl SFX/VFX)."""
        low_id = (self.id or "").lower()
        low_nm = (self.name or "").lower()
        return "flail" in low_id or "flail" in low_nm

    @property
    def ignores_physical_resistance(self) -> bool:
        """Return True for the mythic Wyrd Sword (never suffers physical glancing penalties)."""
        low_id = (self.id or "").lower()
        low_nm = (self.name or "").lower()
        return low_id == "weirdsword" or "wyrd sword" in low_nm

    @property
    def is_magic_or_enchanted(self) -> bool:
        """Return True for enchanted (+1/+2/+3), tempered, Elven, Quantum, Obsidian, Wyrd, or enchanted-affix weapons."""
        low_id = (self.id or "").lower()
        low_nm = (self.name or "").lower()
        return bool(
            self.tempered
            or self.ignores_physical_resistance
            or bool(self.affix_mods.get("enchanted"))
            or any(
                k in low_id or k in low_nm
                for k in ("quantum", "elvish", "elven", "obsidian", "+1", "+2", "+3", "+4", "+5", "masterwork")
            )
        )

    @property
    def has_affixes(self) -> bool:
        """Return True if this item bears a rolled Diablo-1 weapon prefix and/or suffix."""
        return bool(self.prefix_id or self.suffix_id)

    @property
    def affix_ac_bonus(self) -> int:
        """Passive AC bonus granted while wielding a weapon with the `of Warding` suffix."""
        return int(self.affix_mods.get("ac_bonus", 0)) if isinstance(self.affix_mods, dict) else 0

    @property
    def affix_crit_margin_delta(self) -> int:
        """Crit-threshold shift granted by `of Slaughter` (e.g. -1 lowers margin from 10 -> 9)."""
        return int(self.affix_mods.get("crit_margin_delta", 0)) if isinstance(self.affix_mods, dict) else 0

    @property
    def affix_wear_resist(self) -> float:
        """Durability wear reduction fraction from `of the Steadfast`."""
        return float(self.affix_mods.get("wear_resist", 0.0)) if isinstance(self.affix_mods, dict) else 0.0

    @property
    def affix_summary_lines(self) -> list[str]:
        """Human-readable list of rolled Prefix / Suffix effects for hover tooltips."""
        if not isinstance(self.affix_mods, dict):
            return []
        raw = self.affix_mods.get("summaries")
        return [str(x) for x in raw] if isinstance(raw, list) else []

    @property
    def weapon_matchup_summary(self) -> str:
        """Concise player-facing tooltip line summarizing this weapon's physical matchup profile."""
        if self.ignores_physical_resistance:
            return "Wyrd-forged: ignores Bone/Plate glancing (+15% vs Flesh & Spectral)"
        wtype = self.weapon_damage_type
        if wtype == "crushing":
            base = "+30% vs Bone/Stone • +20% vs Plate/Chitin"
        elif wtype == "cleaving":
            base = "+20% vs Scaled • +10% vs Plate & Flesh"
        else:
            base = "+15% vs Flesh • -25% vs Bone • -15% vs Plate"
        if self.is_magic_or_enchanted:
            return f"{base} • +15% Spectral"
        return base

    def to_dict(self) -> dict[str, Any]:
        """Serialize this equipment item to a plain JSON-safe dictionary for save files."""
        return {
            "id": self.id,
            "name": self.name,
            "item_type": self.item_type,
            "buy_price": self.buy_price,
            "sell_price": self.sell_price,
            "minimum_level": self.minimum_level,
            "a_an": self.a_an,
            "damage_bonus": self.damage_bonus,
            "to_hit_bonus": self.to_hit_bonus,
            "ac": self.ac,
            "armor_bonus": self.armor_bonus,
            "stealth": self.stealth,
            "regenerate": self.regenerate,
            "protect": self.protect,
            "max_durability": self.max_durability,
            "durability": self.durability,
            "tempered": self.tempered,
            "two_handed": self.two_handed,
            "prefix_id": self.prefix_id,
            "suffix_id": self.suffix_id,
            "affix_mods": dict(self.affix_mods) if isinstance(self.affix_mods, dict) else {},
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Item":
        """Deserialize an Item from save JSON (tolerating older saves missing newer optional fields)."""
        d = dict(raw)
        d.setdefault("max_durability", 0)
        d.setdefault("durability", -1)
        d.setdefault("tempered", False)
        if "two_handed" not in d:
            d["two_handed"] = str(d.get("id", "")) in (
                "GreatSword",
                "GreatAxe",
                "ElvishGreatSword",
                "ElvishGreatAxe",
                "QuantumAxe",
                "IronWarMaul",
                "ObsidianMaul",
            )
        d.setdefault("prefix_id", "")
        d.setdefault("suffix_id", "")
        raw_mods = d.get("affix_mods")
        d["affix_mods"] = dict(raw_mods) if isinstance(raw_mods, dict) else {}
        return cls(**d)


# ---------------------------------------------------------------------------
# NPC Allies
# ---------------------------------------------------------------------------

@dataclass
class Ally:
    """One of Sauengard's 4 recruitable NPC companions."""

    id: str  # "sikira", "torbron", "magnus", "vozzbozz"
    name: str
    portrait: str
    level: int
    quantum_level: int
    hit_dice: int
    base_dc: int
    strength: int
    dexterity: int
    constitution: int
    intelligence: int
    wisdom: int
    charisma: int
    strength_bonus: float
    maximum_hit_points: int
    hit_points: int
    protect: int
    retreat_counter_threshold: int
    wielded_weapon: Item
    armor: Item
    shield: Item
    boots: Item
    uses_quantum_spells: bool = False
    retreating: bool = False
    retreat_counter: int = 0

    @property
    def strength_modifier(self) -> int:
        return ability_modifier(self.strength)

    @property
    def dexterity_modifier(self) -> int:
        return ability_modifier(self.dexterity)

    @property
    def constitution_modifier(self) -> int:
        return ability_modifier(self.constitution)

    @property
    def intelligence_modifier(self) -> int:
        return ability_modifier(self.intelligence)

    @property
    def wisdom_modifier(self) -> int:
        return ability_modifier(self.wisdom)

    @property
    def charisma_modifier(self) -> int:
        return ability_modifier(self.charisma)

    @property
    def acumen(self) -> int:
        return 1 + math.ceil(self.level / 4)

    @property
    def armor_class(self) -> int:
        """Compute companion Armor Class from armor, shield, boots, and DEX modifier."""
        return (
            self.armor.ac
            + self.armor.armor_bonus
            + self.shield.ac
            + self.boots.ac
            + self.dexterity_modifier
        )

    def heal_full_and_rally(self) -> None:
        """Restore ally to full HP and clear retreating status."""
        self.hit_points = self.maximum_hit_points
        self.retreating = False
        self.retreat_counter = 0

    def tick_retreat(self) -> bool:
        """Advance retreat counter when wounded; returns True if ally returned."""
        if not self.retreating:
            return False
        self.retreat_counter += 1
        if self.retreat_counter >= self.retreat_counter_threshold:
            self.heal_full_and_rally()
            return True
        return False

    def to_dict(self) -> dict[str, Any]:
        """Serialize companion stats, retreat state, and equipped gear for save files."""
        return {
            "id": self.id,
            "name": self.name,
            "portrait": self.portrait,
            "level": self.level,
            "quantum_level": self.quantum_level,
            "hit_dice": self.hit_dice,
            "base_dc": self.base_dc,
            "strength": self.strength,
            "dexterity": self.dexterity,
            "constitution": self.constitution,
            "intelligence": self.intelligence,
            "wisdom": self.wisdom,
            "charisma": self.charisma,
            "strength_bonus": self.strength_bonus,
            "maximum_hit_points": self.maximum_hit_points,
            "hit_points": self.hit_points,
            "protect": self.protect,
            "retreat_counter_threshold": self.retreat_counter_threshold,
            "wielded_weapon": self.wielded_weapon.to_dict(),
            "armor": self.armor.to_dict(),
            "shield": self.shield.to_dict(),
            "boots": self.boots.to_dict(),
            "uses_quantum_spells": self.uses_quantum_spells,
            "retreating": self.retreating,
            "retreat_counter": self.retreat_counter,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Ally":
        d = dict(raw)
        for slot in ("wielded_weapon", "armor", "shield", "boots"):
            d[slot] = Item.from_dict(d[slot])
        return cls(**d)


def create_default_allies(data: GameData) -> dict[str, Ally]:
    """Build the 4 canonical Sauengard NPC allies with their exact original stats."""
    def _make(
        ally_id: str,
        name: str,
        portrait: str,
        level: int,
        qlv: int,
        hd: int,
        stats: tuple[int, int, int, int, int, int],
        str_bonus: float,
        base_hp: int,
        protect: int,
        retreat_thresh: int,
        gear: tuple[str, str, str, str],
        uses_quantum: bool = False,
    ) -> Ally:
        st, dx, co, iq, wi, ch = stats
        max_hp = base_hp + ability_modifier(co)
        return Ally(
            id=ally_id,
            name=name,
            portrait=portrait,
            level=level,
            quantum_level=qlv,
            hit_dice=hd,
            base_dc=8,
            strength=st,
            dexterity=dx,
            constitution=co,
            intelligence=iq,
            wisdom=wi,
            charisma=ch,
            strength_bonus=str_bonus,
            maximum_hit_points=max_hp,
            hit_points=max_hp,
            protect=protect,
            retreat_counter_threshold=retreat_thresh,
            wielded_weapon=Item.from_catalog(data, gear[0]),
            armor=Item.from_catalog(data, gear[1]),
            shield=Item.from_catalog(data, gear[2]),
            boots=Item.from_catalog(data, gear[3]),
            uses_quantum_spells=uses_quantum,
        )

    return {
        "sikira": _make(
            "sikira", "Si'Kira", "portrait.sikira", 10, 2, 8,
            (13, 17, 14, 16, 16, 18), 1.0, 70, 3, 2,
            ("ElvishGreatSword", "ScaleMail", "KiteShield", "ElvenBoots"),
        ),
        "torbron": _make(
            "torbron", "Tor'Bron", "portrait.torbron", 10, 2, 12,
            (17, 15, 18, 14, 10, 10), 1.5, 100, 4, 1,
            ("QuantumSword", "HalfPlate", "KiteShield", "AncestralFootsteps"),
        ),
        "magnus": _make(
            "magnus", "Magnus", "portrait.magnus", 10, 5, 10,
            (16, 15, 16, 14, 10, 10), 1.33, 100, 4, 1,
            ("QuantumAxe", "HalfPlate", "KiteShield", "AncestralFootsteps"),
        ),
        "vozzbozz": _make(
            "vozzbozz", "Vozzbozz", "portrait.vozzbozz", 13, 6, 8,
            (13, 16, 14, 20, 20, 18), 1.0, 199, 6, 1,
            ("QuantumSword", "HalfPlate", "NoShield", "ElvenBoots"),
            uses_quantum=True,
        ),
    }


# ---------------------------------------------------------------------------
# Monsters (Freshly instantiated from data/monsters.json — zero shared mutation!)
# ---------------------------------------------------------------------------

BODY_ARCHETYPE_LABELS: dict[str, str] = {
    "bone": "Bone & Stone",
    "armored": "Chitin & Plate",
    "scaled": "Scaled",
    "spectral": "Spectral",
    "flesh": "Flesh",
}

BODY_ARCHETYPE_WEAKNESS_HINT: dict[str, str] = {
    "bone": "Weak: Crushing (+30%) • Resist: Slashing",
    "armored": "Weak: Crushing (+20%) / Cleaving",
    "scaled": "Weak: Cleaving (+20%)",
    "spectral": "Weak: Enchanted / Wyrd (+15%)",
    "flesh": "Weak: Slashing (+15%) / Cleaving",
}


def classify_monster_body(monster_id: str, name: str, armor_name: str, undead: bool = False) -> str:
    """Deterministically classify a monster's physical body/armor archetype for weapon-type matchups.

    Returns one of: 'bone', 'armored', 'scaled', 'spectral', 'flesh'.
    """
    nl = (name or "").lower()
    al = (armor_name or "").lower()
    il = (monster_id or "").lower()

    # 1. Spectral / Ethereal (ghostly/incorporeal forms)
    if any(k in nl or k in il for k in ("shadow", "specter", "wraith", "crimson ghost", "crimsonghost", "void stalker", "voidstalker")):
        return "spectral"
    # 2. Chitin & Heavy Plate (checked before 'bone' because 'exoskeleton' contains 'skelet')
    if any(
        k in al or k in nl
        for k in (
            "exoskelet",
            "chitin",
            "plate",
            "splint mail",
            "heavy armor",
            "quantum armor",
            "breastplate",
            "morbid knight",
            "morbid defender",
            "autokrator",
            "tenebris",
        )
    ) and "bone" not in al:
        return "armored"
    # 3. Bone & Stone (skeletons, bone behemoths, stone gargoyles, basalt colossi, obsidian liches)
    if any(k in nl or k in al for k in ("skeleton", "skeletal", "bone", "gargoyle", "colossus", "basalt", "obsidian lich", "stone")):
        return "bone"
    # 4. Scaled & Dragonhide (dragons, wyverns, wyrms, leviathans, kobolds, reptoranicus, gojira, machine gunn)
    if (
        "troll" not in nl
        and "scale mail" not in al
        and any(
            k in nl or k in al
            for k in ("dragon", "wyvern", "wyrm", "scale", "scaly", "leviathan", "reptoranicus", "gojira", "machine gunn", "machinegunn")
        )
    ):
        return "scaled"
    # 5. Flesh & Soft Undead (goblins, orcs, ogres, zombies, ghouls, mummies, trolls, cultists, bosses)
    return "flesh"


@dataclass
class MonsterInstance:
    """A live combatant monster spawned from data/monsters.json."""

    id: str
    name: str
    proper_name: str
    he_she_it: str
    his_her_its: str
    him_her_it: str
    a_an: str
    level: int
    experience_award: int
    gold: int
    weapon_bonus: int
    to_hit_bonus: int
    armor_class: int
    armor_name: str
    strength: int
    dexterity: int
    constitution: int
    intelligence: int
    wisdom: int
    charisma: int
    hit_points: int
    max_hit_points: int
    hit_dice: int
    number_of_hd: int
    evil_bonus_override: int | None
    can_paralyze: bool
    paralyze_turns: int
    can_poison: bool
    necrotic: bool
    dot_multiplier: int
    dot_turns: int
    undead: bool
    quantum_energy: bool
    multi_attack: bool
    lesser_multi_attack: bool
    immunities: list[str]
    vulnerabilities: list[str]
    resistances: list[str]
    attacks: list[dict[str, Any]]
    quantum_attacks: list[dict[str, Any]]
    introduction: str
    paralyze_phrase: str
    paralyze_free_attack_phrase: str
    poison_phrase: str
    necrotic_phrase: str
    is_boss: bool = False
    boss_kind: str = ""  # "", "elite", "legendary", "prophet", "king", "exit", "queen"
    webbed_turns: int = 0
    mimic_form: dict[str, Any] | None = None
    bloodied_shifted: bool = False
    last_mimic_key: str = ""
    bounty_id: str = ""
    bounty_rank: str = ""
    bounty_title: str = ""
    escalated_warden: bool = False

    @property
    def is_doppelganger(self) -> bool:
        return "doppelganger" in self.id.lower()

    @property
    def display_name(self) -> str:
        return self.proper_name if self.proper_name and self.proper_name != "None" else self.name

    @property
    def named_ref(self) -> str:
        """Grammatically natural prose reference ('the Ghoul' vs 'Queen Jannbrielle the Wicked')."""
        if self.proper_name and self.proper_name != "None":
            return self.proper_name
        if self.name.lower().startswith("the "):
            return self.name
        return f"the {self.name}"

    @property
    def cap_named_ref(self) -> str:
        """Sentence-initial prose reference ('The Ghoul', 'The Crimson Ghost', 'Queen Jannbrielle the Wicked')."""
        ref = self.named_ref
        return (ref[0].upper() + ref[1:]) if ref else ref

    @property
    def evil_bonus(self) -> int:
        if self.evil_bonus_override is not None:
            return self.evil_bonus_override
        return 1 + math.ceil(self.level / 4)

    @property
    def strength_modifier(self) -> int:
        return ability_modifier(self.strength)

    @property
    def dexterity_modifier(self) -> int:
        return ability_modifier(self.dexterity)

    @property
    def constitution_modifier(self) -> int:
        return ability_modifier(self.constitution)

    @property
    def intelligence_modifier(self) -> int:
        return ability_modifier(self.intelligence)

    @property
    def wisdom_modifier(self) -> int:
        return ability_modifier(self.wisdom)

    @property
    def charisma_modifier(self) -> int:
        return ability_modifier(self.charisma)

    @property
    def is_dead(self) -> bool:
        return self.hit_points <= 0

    @property
    def body_archetype(self) -> str:
        """Classify this foe's physical body/armor archetype ('bone', 'armored', 'scaled', 'spectral', 'flesh')."""
        return classify_monster_body(self.id, self.name, self.armor_name, self.undead)

    @property
    def body_archetype_label(self) -> str:
        """Human-readable body/armor archetype tag shown on the Enemy Combat Card and Codex of Wyrdness."""
        return BODY_ARCHETYPE_LABELS[self.body_archetype]

    def reduce_health(self, damage: int) -> int:
        self.hit_points -= damage
        return damage

    @classmethod
    def spawn(cls, data: GameData, monster_id: str, rng: DiceRoller) -> "MonsterInstance":
        """Create a brand-new MonsterInstance from data/monsters.json."""
        raw = data.monsters[monster_id]
        level = int(raw["level"])
        strength = rng.resolve_spec(raw["strength"], level=level)
        dexterity = rng.resolve_spec(raw["dexterity"], level=level)
        constitution = rng.resolve_spec(raw["constitution"], level=level)
        intelligence = rng.resolve_spec(raw["intelligence"], level=level)
        wisdom = rng.resolve_spec(raw["wisdom"], level=level)
        charisma = rng.resolve_spec(raw["charisma"], level=level)
        con_mod = ability_modifier(constitution)

        hp = max(1, rng.resolve_spec(raw["hit_points"], level=level, con_mod=con_mod))
        ac = rng.resolve_spec(raw["armor_class"], level=level)
        gold = max(0, rng.resolve_spec(raw["gold"], level=level))
        dot_mult = max(1, rng.resolve_spec(raw.get("dot_multiplier", 1), level=level))
        dot_turns = max(1, rng.resolve_spec(raw.get("dot_turns", 1), level=level))

        # Resolve dynamic Doppelganger {form} phrases if present
        forms = raw.get("forms", [])
        attacks = []
        for atk in raw.get("attacks", []):
            phrase = str(atk.get("phrase", ""))
            if "{form}" in phrase and forms:
                phrase = phrase.replace("{form}", rng.choice(forms))
            attacks.append({"bonus": int(atk.get("bonus", 0)), "phrase": phrase})

        q_attacks = [
            {"bonus": int(q.get("bonus", 0)), "phrase": str(q.get("phrase", ""))}
            for q in raw.get("quantum_attacks", [])
        ]

        return cls(
            id=monster_id,
            name=raw["name"],
            proper_name=raw.get("proper_name", "None"),
            he_she_it=raw.get("he_she_it", "it"),
            his_her_its=raw.get("his_her_its", "its"),
            him_her_it=raw.get("him_her_it", "it"),
            a_an=raw.get("a_an", "a"),
            level=level,
            experience_award=int(raw.get("experience_award", 0)),
            gold=gold,
            weapon_bonus=int(raw.get("weapon_bonus", 0)),
            to_hit_bonus=int(raw.get("to_hit_bonus", 0)),
            armor_class=ac,
            armor_name=raw.get("armor_name", "armor"),
            strength=strength,
            dexterity=dexterity,
            constitution=constitution,
            intelligence=intelligence,
            wisdom=wisdom,
            charisma=charisma,
            hit_points=hp,
            max_hit_points=hp,
            hit_dice=int(raw.get("hit_dice", 4)),
            number_of_hd=int(raw.get("number_of_hd", 1)),
            evil_bonus_override=raw.get("evil_bonus_override"),
            can_paralyze=bool(raw.get("can_paralyze", False)),
            paralyze_turns=int(raw.get("paralyze_turns", 1)),
            can_poison=bool(raw.get("can_poison", False)),
            necrotic=bool(raw.get("necrotic", False)),
            dot_multiplier=dot_mult,
            dot_turns=dot_turns,
            undead=bool(raw.get("undead", False)),
            quantum_energy=bool(raw.get("quantum_energy", False)),
            multi_attack=bool(raw.get("multi_attack", False)),
            lesser_multi_attack=bool(raw.get("lesser_multi_attack", False)),
            immunities=list(raw.get("immunities", [])),
            vulnerabilities=list(raw.get("vulnerabilities", [])),
            resistances=list(raw.get("resistances", [])),
            attacks=attacks,
            quantum_attacks=q_attacks,
            introduction=str(raw.get("introduction", "")),
            paralyze_phrase=str(raw.get("paralyze_phrase", "")),
            paralyze_free_attack_phrase=str(raw.get("paralyze_free_attack_phrase", "")),
            poison_phrase=str(raw.get("poison_phrase", "")),
            necrotic_phrase=str(raw.get("necrotic_phrase", "")),
        )


# ---------------------------------------------------------------------------
# Player State
# ---------------------------------------------------------------------------

PACK_CATEGORIES = ("Weapons", "Armor", "Shields", "Boots", "Cloaks")


@dataclass
class PlayerState:
    """Complete serializable state of the player character and campaign flags."""

    name: str
    strength: int
    dexterity: int
    constitution: int
    intelligence: int
    wisdom: int
    charisma: int
    level: int = 1
    quantum_level: int = 1
    experience: int = 0
    gold: int = 0
    hit_dice: int = 10
    base_dc: int = 8
    acumen: int = 1
    maximum_hit_points: int = 13
    hit_points: int = 13
    maximum_quantum_units: int = 2
    quantum_units: int = 2
    extra_attack: bool = False

    # Equipped gear (plus Diablo-II style secondary quick-swap weapon slot [W])
    wielded_weapon: Item = field(default_factory=lambda: Item("ShortSword", "Short Sword", "Weapons"))
    swap_weapon: Item | None = None
    armor: Item = field(default_factory=lambda: Item("PaddedArmor", "Padded Armor", "Armor", ac=10))
    shield: Item = field(default_factory=lambda: Item("NoShield", "No Shield", "Shields"))
    boots: Item = field(default_factory=lambda: Item("LeatherBoots", "Leather Boots", "Boots"))
    cloak: Item = field(default_factory=lambda: Item("CanvasCloak", "Canvas Cloak", "Cloaks"))
    ring_of_reg: Item = field(
        default_factory=lambda: Item("DefaultRingOfRegeneration", "No Ring of Regeneration", "Rings of Regeneration")
    )
    ring_of_prot: Item = field(
        default_factory=lambda: Item("DefaultRingOfProtection", "No Ring of Protection", "Rings of Protection")
    )

    # 6-slot freeform Diablo Quick Belt ([1]-[6]); legacy per-type integer counts stay synced from belt_slots!
    belt_slots: list[Item | None] = field(default_factory=lambda: [None] * 6)
    town_portals: int = 1
    elixirs: int = 1
    potions_of_healing: int = 1
    antidotes: int = 1
    potions_of_strength: int = 1

    # Pack inventory grouped by equipment slot (kept in lockstep with `pack_grid`!)
    pack: dict[str, list[Item]] = field(
        default_factory=lambda: {cat: [] for cat in PACK_CATEGORIES}
    )
    # Diablo 1 / Fate spatial grids: 10x4 Pack and 10x8 Fieldenberg Iron Stash
    pack_grid: Any = None
    stash_grid: Any = None

    # Status effects & durations (independent Poison & Necrosis intensities/timers;
    # legacy dot_multiplier / dot_turns retained as backward-compatible fallbacks)
    poisoned: bool = False
    poisoned_turns: int = 0
    poison_dmg: int = 0
    poison_max_turns: int = 0
    necrotic: bool = False
    necrotic_turns: int = 0
    necrotic_dmg: int = 0
    necrotic_max_turns: int = 0
    dot_multiplier: int = 1
    dot_turns: int = 1

    potion_of_strength_effect: bool = False
    potion_of_strength_uses: int = 0
    quantum_strength_effect: bool = False
    quantum_strength_uses: int = 0
    protection_effect: bool = False
    protection_effect_uses: int = 0
    protection_effect_value: int = 0
    protection_max_turns: int = 0
    protection_ac_bonus: int = 0
    protection_source: str = ""

    # Dungeon & Town position + campaign progression
    world_seed: int = 1337
    dungeon_level: int = 1
    in_town: bool = True
    in_a_pit: bool = False
    x: int = 6
    y: int = 18
    town_id: str = "fieldenberg"
    town_x: int = 12
    town_y: int = 11
    town_portal_exists: bool = False
    forced_portal: bool = False
    first_descent_done: bool = False
    steps_since_wandering_check: int = 0

    # Story & discovery tracking
    discovered_interactives: list[str] = field(default_factory=list)
    fountain_drinks: dict[str, int] = field(default_factory=dict)  # fountain_tag -> drinks taken before drying up
    encountered_monsters: list[str] = field(default_factory=list)  # canonical monster IDs already met this run
    cleared_rooms: dict[str, list[int]] = field(default_factory=dict)  # floor_key -> list of room IDs
    explored_tiles: dict[str, list[list[int]]] = field(default_factory=dict)  # floor_key -> [[x, y], ...]
    boss_hint_1: bool = False
    boss_hint_2: bool = False
    boss_hint_3: bool = False
    boss_hint_1_event: bool = False
    boss_hint_2_event: bool = False
    boss_hint_3_event: bool = False
    vanquished_foes: int = 0
    slain_counts: dict[str, int] = field(default_factory=dict)

    # Fieldenberg Town persistent features (Stash, Bounties, Wyrd-Bell, Expansion, Forge Buff, Curio Cart, Deeds)
    town_stash: list[Item] = field(default_factory=list)
    active_bounty: dict[str, Any] | None = None
    completed_bounties: list[str] = field(default_factory=list)
    shrine_blessing: dict[str, Any] | None = None
    poe_boon: dict[str, Any] | None = None  # Poe Toaster temporary delve boon ("Amontillado's Edge" or "Masque of the Red Death")
    poe_offering_ready: bool = False  # True while cognac & three crimson roses rest unclaimed at Poe's monument
    poe_toaster_rolled_this_visit: bool = False  # Caps the rare midnight visitor roll to once per delve return
    peewee_encountered: bool = False  # One-off Easter egg: Pee-wee appears at most once per regular quest
    peewee_rolled_floors: list[str] = field(default_factory=list)  # Floor keys already rolled (5% chance once per floor)
    unlocked_town_stairways: list[int] = field(default_factory=list)  # Dungeon levels whose hidden town side-stairway is open
    lockpicks: int = 0
    forge_buff: dict[str, Any] | None = None  # Lucino's Whetstone Hone / Armor Strap Tighten (expires on town return)
    town_expansion_stage: int = 0  # 0=besieged, 1=cart framing, 2=cart open, 3=forge annex framing, 4=prospering
    delved_since_construction: bool = False
    max_depth_reached: int = 1
    curio_offer: dict[str, Any] | None = None  # Oswin's rotating 1-per-delve mystery curio offer
    last_slain_boss: str = ""
    last_bounty_victim: str = ""
    notable_slain_bosses: list[str] = field(default_factory=list)
    queen_slain: bool = False
    deaf_one_slain: bool = False
    celebration_pending: bool = False
    # Secret Crimson Ghost 3-stage arc (0=unseen, 1=sighted D15-19, 2=duel1 teleport, 3=respected + Cyclotrode Shard)
    crimson_ghost_stage: int = 0
    crimson_ghost_duel1_depth: int = 0
    has_cyclotrode_shard: bool = False

    # Allies (Bug 5 fixed: all 4 flags are independent, queried via active_allies())
    sikira_ally: bool = False
    torbron_ally: bool = False
    magnus_ally: bool = False
    vozzbozz_ally: bool = False
    allies: dict[str, Ally] = field(default_factory=dict)

    # Grimdark visual appearance chosen during character creation (drives live 3D map token & portrait!)
    appearance: dict[str, str] = field(
        default_factory=lambda: {
            "portrait": "warrior_grim",
            "build": "warrior",
            "skin": "fair",
            "hair_style": "short",
            "hair_color": "raven",
            "cloak_color": "crimson",
        }
    )

    # Playtest Sandbox flags (activated only for special playtest character names; invisible for normal heroes)
    is_playtest: bool = False
    invulnerable: bool = False

    # Accelerated 24-hour surface world clock (total elapsed minutes; starts Day 1 at 9:00 AM alpine morning)
    world_minutes: float = 540.0

    # Small-batch Fieldenberg merchant stock (refreshes each new in-game day or after a dungeon delve)
    merchant_stock: dict[str, int] = field(default_factory=dict)
    merchant_restock_day: int = 0
    delve_turns_since_restock: int = 0

    # Dungeon Camp tracking: prior fires lit per floor key (drives woodsmoke ambush escalation; clears in town)
    floor_camps_used: dict[str, int] = field(default_factory=dict)
    # Transient Round-1 `-2 AC` penalty when caught unawares during a dungeon camp ambush
    caught_unawares_turns: int = 0
    # Transient `+2 To-Hit` bonus on the hero's very first opening strike after winning Stealth Awareness
    opening_ambush_bonus: int = 0
    # Exploration step accumulator for Ring of Regeneration (pulses every 4 steps out of combat, every turn in combat)
    regen_step_counter: int = 0
    # Campaign-wide registry of unique named boss epithets/names already used (prevents repeats)
    used_boss_names: list[str] = field(default_factory=list)
    # True once Act I companions have warmly parted at Jenna's hearth upon descending into Act II (Depth 21+)
    act1_companions_retired: bool = False

    # Derived properties (always in sync — prevents stale DEX->AC bugs!)
    @property
    def strength_modifier(self) -> int:
        return ability_modifier(self.strength)

    @property
    def dexterity_modifier(self) -> int:
        return ability_modifier(self.dexterity)

    @property
    def constitution_modifier(self) -> int:
        return ability_modifier(self.constitution)

    @property
    def intelligence_modifier(self) -> int:
        return ability_modifier(self.intelligence)

    @property
    def wisdom_modifier(self) -> int:
        return ability_modifier(self.wisdom)

    @property
    def charisma_modifier(self) -> int:
        return ability_modifier(self.charisma)

    @property
    def shrine_to_hit_bonus(self) -> int:
        if isinstance(self.shrine_blessing, dict):
            return int(self.shrine_blessing.get("to_hit", 0))
        return 0

    @property
    def poe_initiative_bonus(self) -> int:
        """Temporary single-delve Initiative bonus from the Poe Toaster's Amontillado's Edge."""
        if isinstance(self.poe_boon, dict):
            return int(self.poe_boon.get("initiative", 0))
        return 0

    @property
    def poe_to_hit_bonus(self) -> int:
        """Temporary single-delve To-Hit bonus from the Poe Toaster's Amontillado's Edge."""
        if isinstance(self.poe_boon, dict):
            return int(self.poe_boon.get("to_hit", 0))
        return 0

    @property
    def has_masque_ward(self) -> bool:
        """True while the crimson rose charm ('Masque of the Red Death') still holds its ward charge."""
        return (
            isinstance(self.poe_boon, dict)
            and self.poe_boon.get("id") == "masque_of_the_red_death"
            and int(self.poe_boon.get("charges", 0)) > 0
        )

    def consume_masque_ward(self, affliction: str = "affliction") -> str | None:
        """Absorb one venom, pestilence, or necrotic curse using Masque of the Red Death."""
        if not self.has_masque_ward:
            return None
        self.poe_boon = None
        return (
            f"MASQUE OF THE RED DEATH! Your crimson rose drinks the {affliction} whole—"
            "its petals blacken and scatter to ash, leaving you unscathed!"
        )

    @property
    def forge_to_hit_bonus(self) -> int:
        """Temporary single-delve weapon to-hit bonus from Lucino's whetstone honing."""
        if isinstance(self.forge_buff, dict):
            return int(self.forge_buff.get("to_hit", 0))
        return 0

    @property
    def forge_damage_bonus(self) -> int:
        """Temporary single-delve weapon damage bonus from Lucino's whetstone honing."""
        if isinstance(self.forge_buff, dict):
            return int(self.forge_buff.get("damage", 0))
        return 0

    @property
    def forge_ac_bonus(self) -> int:
        """Temporary single-delve Armor Class bonus from Lucino tightening armor straps."""
        if isinstance(self.forge_buff, dict):
            return int(self.forge_buff.get("ac", 0))
        return 0

    def equipped_repairable_items(self) -> list[tuple[str, Item]]:
        """Return `(slot_label, Item)` pairs for equipped combat gear that can wear and be repaired."""
        slots = (
            ("Weapon", self.wielded_weapon),
            ("Armor", self.armor),
            ("Shield", self.shield),
            ("Boots", self.boots),
        )
        return [(lbl, it) for lbl, it in slots if it.is_repairable]

    def total_equipped_repair_cost(self) -> int:
        """Return combined gold required to mend all worn equipped gear to 100% durability."""
        return sum(it.repair_cost() for _, it in self.equipped_repairable_items())

    @property
    def shield_stowed_by_two_hand(self) -> bool:
        """Return True when the equipped shield is automatically slung on the hero's back by a 2H weapon."""
        return bool(
            self.wielded_weapon.two_handed
            and self.shield.id not in ("", "NoShield")
            and self.shield.name != "No Shield"
        )

    @property
    def effective_shield_ac(self) -> int:
        """Active shield AC contribution (0 while wielding a two-handed weapon)."""
        return 0 if self.wielded_weapon.two_handed else self.shield.ac

    @property
    def armor_class(self) -> int:
        """Compute total hero Armor Class from armor, active shield, boots, DEX modifier, weapon warding, wear, forge & shrine."""
        shrine_ac = int(self.shrine_blessing.get("ac", 0)) if isinstance(self.shrine_blessing, dict) else 0
        # Neglected armor/shield/boots shed AC slightly once Notched (-1) or Battered (-2), capped at -2 total
        shield_wear = 0 if self.wielded_weapon.two_handed else self.shield.wear_penalty
        wear_ac = max(
            -2,
            self.armor.wear_penalty + shield_wear + self.boots.wear_penalty,
        )
        prot_ac = int(self.protection_ac_bonus) if self.protection_effect else 0
        ambush_ac = -2 if int(self.caught_unawares_turns) > 0 else 0
        return (
            self.armor.ac
            + self.armor.armor_bonus
            + self.effective_shield_ac
            + self.boots.ac
            + self.cloak.ac
            + self.dexterity_modifier
            + self.wielded_weapon.affix_ac_bonus
            + shrine_ac
            + self.forge_ac_bonus
            + prot_ac
            + wear_ac
            + ambush_ac
        )

    @property
    def stealth(self) -> int:
        """Total hero stealth from Cloak, Boots (e.g. Elven Boots, Ancestral Footsteps), and Shrine blessings."""
        shrine_st = int(self.shrine_blessing.get("stealth", 0)) if isinstance(self.shrine_blessing, dict) else 0
        return self.cloak.stealth + self.boots.stealth + shrine_st

    def stat_qu_bonus(self) -> int:
        """Bonus Maximum Quantum Units driven by Intelligence & Wisdom so Wyrdness casters scale from Depth 1."""
        int_mod = max(0, self.intelligence_modifier)
        wis_mod = max(0, self.wisdom_modifier)
        if int_mod == 0 and wis_mod == 0:
            return 0
        return int_mod + (wis_mod // 2) + ((int_mod + wis_mod) * max(0, int(self.level) - 1)) // 4

    def effective_max_ability_score(self) -> int:
        """Level-up ability augmentation cap (20 through Lv 23, rising +1 every 4 veteran levels up to 30)."""
        return min(30, 20 + max(0, (int(self.level) - 20) // 4))

    def recalculate_max_qu(self, data: GameData) -> int:
        """Recompute maximum_quantum_units from level_table + stat_qu_bonus(); returns delta applied."""
        row = data.level_row(self.level)
        new_max = max(1, int(row["max_qu"]) + self.stat_qu_bonus())
        delta = new_max - int(self.maximum_quantum_units)
        self.maximum_quantum_units = new_max
        if delta > 0:
            self.quantum_units = min(self.maximum_quantum_units, self.quantum_units + delta)
        else:
            self.quantum_units = min(self.maximum_quantum_units, self.quantum_units)
        return delta

    @property
    def wyrd_sight(self) -> float:
        """Derived Wyrd-Sight perception radius in tiles (Level + WIS/INT + active companions).

        Governs how far into the ink-black dungeon fringe the hero senses distant shadows,
        glinting eyes, and lurking threats beyond the physical torch pool.
        """
        base = 2.75
        lvl_bonus = min(1.80, max(0, self.level - 1) * 0.16)
        wis_bonus = self.wisdom_modifier * 0.22
        int_bonus = self.intelligence_modifier * 0.12
        ally_bonus = 0.0
        for ally in self.active_allies():
            if not ally.retreating:
                ally_bonus += 0.50 if ally.id == "vozzbozz" else 0.25
        return round(max(2.35, min(6.25, base + lvl_bonus + wis_bonus + int_bonus + ally_bonus)), 2)

    @property
    def torch_radius(self) -> float:
        """Tight Diablo-1 physical torchlight pool radius in tiles (claustrophobic core illumination).

        Starts compact (~2.1 tiles at Lv 1) and widens only modestly with experience and
        companions carrying extra lanterns (capped at 3.2 tiles) so deep floors stay oppressive
        while Wyrd-Sight handles fair threat warning in the outer darkness fringe.
        """
        base = 2.08
        lvl_bonus = min(0.68, max(0, self.level - 1) * 0.055)
        ally_bonus = 0.0
        for ally in self.active_allies():
            if not ally.retreating:
                ally_bonus += 0.20 if ally.id == "vozzbozz" else 0.12
        return round(max(1.90, min(3.20, base + lvl_bonus + ally_bonus)), 2)

    @property
    def max_protection_effect_uses(self) -> int:
        return max(3, self.quantum_level + self.constitution_modifier + max(0, self.wisdom_modifier))

    def effective_protection_max_turns(self) -> int:
        """Total turn duration for the active protection/bracing buff (explicit duration or QLv+CON fallback)."""
        if self.protection_max_turns > 0:
            return int(self.protection_max_turns)
        return self.max_protection_effect_uses

    def effective_protection_remaining(self) -> int:
        """Turns remaining on the active protection/bracing buff (0 if inactive)."""
        if not self.protection_effect:
            return 0
        return max(1, self.effective_protection_max_turns() - max(0, int(self.protection_effect_uses)))

    def apply_protection_buff(
        self,
        *,
        save_bonus: int,
        turns: int,
        ac_bonus: int = 0,
        source: str = "",
    ) -> None:
        """Apply or refresh a timed protection / AC bracing buff with an exact turn count.

        `protection_effect_uses` counts elapsed turns (0 -> effective_protection_max_turns()),
        so resetting it to 0 guarantees the player receives the full promised duration.
        """
        existing_rem = self.effective_protection_remaining() if self.protection_effect else 0
        self.protection_effect = True
        self.protection_effect_uses = 0
        self.protection_max_turns = max(existing_rem, max(1, int(turns)))
        self.protection_effect_value = max(int(self.protection_effect_value), int(save_bonus))
        self.protection_ac_bonus = max(int(self.protection_ac_bonus), int(ac_bonus))
        if source:
            self.protection_source = source

    def clear_protection_effect(self) -> None:
        """Clear any active protection / bracing buff and all associated metadata."""
        self.protection_effect = False
        self.protection_effect_uses = 0
        self.protection_effect_value = 0
        self.protection_max_turns = 0
        self.protection_ac_bonus = 0
        self.protection_source = ""

    @property
    def max_quantum_strength_uses(self) -> int:
        return max(1, self.quantum_level + self.strength_modifier)

    def active_allies(self) -> list[Ally]:
        """Return currently recruited allies in canonical turn order.

        Bug 5 fix: each ally flag is checked independently so Tor'Bron,
        Magnus, and Vozzbozz always appear and fight even if Si'Kira wasn't
        recruited.
        """
        result: list[Ally] = []
        flag_map = (
            ("sikira", self.sikira_ally),
            ("torbron", self.torbron_ally),
            ("magnus", self.magnus_ally),
            ("vozzbozz", self.vozzbozz_ally),
        )
        for ally_id, is_active in flag_map:
            if is_active and ally_id in self.allies:
                result.append(self.allies[ally_id])
        return result

    def has_allies(self) -> bool:
        return len(self.active_allies()) > 0

    def has_duplicate_item(self, item_type: str, item_name: str) -> bool:
        """Check whether an item with this name is already equipped or in pack."""
        equipped = {
            "Weapons": self.wielded_weapon.name,
            "Armor": self.armor.name,
            "Shields": self.shield.name,
            "Boots": self.boots.name,
            "Cloaks": self.cloak.name,
        }
        if equipped.get(item_type) == item_name:
            return True
        return any(it.name == item_name for it in self.pack.get(item_type, []))

    def apply_ability_delta(self, stat_name: str, delta: int, *, max_cap: int = 20) -> tuple[int, int, bool]:
        """Adjust one of the 6 core abilities and apply CON-modifier HP bonus.

        Level-up augmentation stays capped at 20, while rare dungeon shrines/fountains
        can push an attribute beyond mortal limits up to 22 (`max_cap=22`).

        Returns (old_value, new_value, con_bonus_triggered).
        """
        old_val = getattr(self, stat_name)
        old_con_mod = self.constitution_modifier
        upper = max(max_cap, old_val) if delta < 0 else max_cap
        new_val = max(3, min(upper, old_val + delta))
        setattr(self, stat_name, new_val)

        con_boosted = False
        if stat_name == "constitution" and self.constitution_modifier > old_con_mod:
            self.maximum_hit_points += self.level
            self.hit_points = self.maximum_hit_points
            con_boosted = True
        return old_val, new_val, con_boosted

    @property
    def poison_to_hit_penalty(self) -> int:
        """Return -2 melee To-Hit penalty while poisoned (blurred vision / trembling grip), else 0."""
        return -2 if self.poisoned else 0

    def effective_poison_dmg(self) -> int:
        """Return per-turn Poison damage (falls back to legacy dot_multiplier for older saves/tests)."""
        return self.poison_dmg if self.poison_dmg > 0 else max(1, int(self.dot_multiplier))

    def effective_poison_max_turns(self) -> int:
        """Return total Poison tick duration (falls back to legacy dot_turns for older saves/tests)."""
        return self.poison_max_turns if self.poison_max_turns > 0 else max(1, int(self.dot_turns))

    def effective_poison_remaining(self) -> int:
        """Return remaining Poison ticks (0 when not poisoned)."""
        if not self.poisoned:
            return 0
        return max(0, self.effective_poison_max_turns() - max(0, int(self.poisoned_turns)))

    def effective_necrotic_dmg(self) -> int:
        """Return per-turn Necrosis damage (falls back to legacy dot_multiplier for older saves/tests)."""
        return self.necrotic_dmg if self.necrotic_dmg > 0 else max(1, int(self.dot_multiplier))

    def effective_necrotic_max_turns(self) -> int:
        """Return total Necrosis tick duration (falls back to legacy dot_turns for older saves/tests)."""
        return self.necrotic_max_turns if self.necrotic_max_turns > 0 else max(1, int(self.dot_turns))

    def effective_necrotic_remaining(self) -> int:
        """Return remaining Necrosis ticks (0 when not necrotic)."""
        if not self.necrotic:
            return 0
        return max(0, self.effective_necrotic_max_turns() - max(0, int(self.necrotic_turns)))

    def apply_poison(self, dmg: int, turns: int) -> bool:
        """Inflict or refresh Poison independently of Necrosis without downgrading a stronger venom.
        Returns False if absorbed by Masque of the Red Death."""
        if self.has_masque_ward:
            self.poe_boon = None
            return False
        new_dmg = max(1, int(dmg))
        new_turns = max(1, int(turns))
        if self.poisoned:
            cur_dmg = self.effective_poison_dmg()
            cur_rem = self.effective_poison_remaining()
            self.poison_dmg = max(cur_dmg, new_dmg)
            self.poison_max_turns = max(cur_rem, new_turns)
            self.poisoned_turns = 0
        else:
            self.poisoned = True
            self.poisoned_turns = 0
            self.poison_dmg = new_dmg
            self.poison_max_turns = new_turns
        # Keep legacy scalar mirrors coherent for any external readers
        self.dot_multiplier = max(self.poison_dmg, self.necrotic_dmg) if self.necrotic else self.poison_dmg
        self.dot_turns = max(self.poison_max_turns, self.necrotic_max_turns) if self.necrotic else self.poison_max_turns
        return True

    def apply_necrosis(self, dmg: int, turns: int) -> bool:
        """Inflict or refresh Necrotic Rot independently of Poison without downgrading a stronger curse.
        Returns False if absorbed by Masque of the Red Death."""
        if self.has_masque_ward:
            self.poe_boon = None
            return False
        new_dmg = max(1, int(dmg))
        new_turns = max(1, int(turns))
        if self.necrotic:
            cur_dmg = self.effective_necrotic_dmg()
            cur_rem = self.effective_necrotic_remaining()
            self.necrotic_dmg = max(cur_dmg, new_dmg)
            self.necrotic_max_turns = max(cur_rem, new_turns)
            self.necrotic_turns = 0
        else:
            self.necrotic = True
            self.necrotic_turns = 0
            self.necrotic_dmg = new_dmg
            self.necrotic_max_turns = new_turns
        self.dot_multiplier = max(self.poison_dmg, self.necrotic_dmg) if self.poisoned else self.necrotic_dmg
        self.dot_turns = max(self.poison_max_turns, self.necrotic_max_turns) if self.poisoned else self.necrotic_max_turns
        return True

    def clear_poison(self) -> None:
        """Cleanse Poison and zero its independent intensity/duration counters."""
        self.poisoned = False
        self.poisoned_turns = 0
        self.poison_dmg = 0
        self.poison_max_turns = 0

    def clear_necrosis(self) -> None:
        """Cleanse Necrotic Rot and zero its independent intensity/duration counters."""
        self.necrotic = False
        self.necrotic_turns = 0
        self.necrotic_dmg = 0
        self.necrotic_max_turns = 0

    def clear_afflictions(self) -> None:
        """Cleanse both Poison and Necrotic Rot cleanly."""
        self.clear_poison()
        self.clear_necrosis()

    def apply_end_of_turn_ticks(
        self,
        *,
        skip_poison: bool = False,
        skip_necrotic: bool = False,
        in_combat: bool = True,
    ) -> list[tuple[str, str]]:
        """Execute Sauengard's exact end-of-turn status order.

        Strict order:
        1. Ring of Regeneration (suppressed while Necrotic; pulses every combat round, every 4 exploration steps)
        2. Potion of Strength duration
        3. Quantum Strength duration
        4. Protection from Evil duration
        5. Poison DoT (independent intensity & duration; skipped on the turn freshly inflicted)
        6. Necrotic DoT (independent intensity & duration; skipped on the turn freshly inflicted)

        Returns a list of (category, message) log tuples.
        """
        logs: list[tuple[str, str]] = []

        # 1. Ring of Regeneration (Necrosis suppresses passive regeneration until cleansed)
        if self.hit_points < self.maximum_hit_points and self.ring_of_reg.regenerate > 0:
            should_pulse = in_combat
            if not in_combat:
                self.regen_step_counter += 1
                if self.regen_step_counter >= 4:
                    self.regen_step_counter = 0
                    should_pulse = True
            if should_pulse:
                if self.necrotic:
                    logs.append(("status", "Necrotic rot suppresses your Ring of Regeneration."))
                else:
                    before = self.hit_points
                    self.hit_points = min(self.maximum_hit_points, self.hit_points + self.ring_of_reg.regenerate)
                    gained = self.hit_points - before
                    if gained > 0:
                        logs.append(("heal", f"Your Ring of Regeneration restores {gained} HP."))
        else:
            self.regen_step_counter = 0

        # 2. Potion of Strength duration
        if self.potion_of_strength_effect:
            if self.potion_of_strength_uses >= self.max_quantum_strength_uses:
                self.potion_of_strength_effect = False
                self.potion_of_strength_uses = 0
                logs.append(("status", "The Potion of Strength effect wears off."))
            else:
                self.potion_of_strength_uses += 1

        # 3. Quantum Strength duration
        if self.quantum_strength_effect:
            if self.quantum_strength_uses >= self.max_quantum_strength_uses:
                self.quantum_strength_effect = False
                self.quantum_strength_uses = 0
                logs.append(("status", "Your Quantum Strength fades."))
            else:
                self.quantum_strength_uses += 1

        # 4. Protection / Bracing duration
        if self.protection_effect:
            prot_max = self.effective_protection_max_turns()
            self.protection_effect_uses += 1
            if self.protection_effect_uses >= prot_max:
                src = self.protection_source
                ac_lost = self.protection_ac_bonus
                self.clear_protection_effect()
                if src == "BRACING":
                    logs.append(("status", f"Your salvaged vambrace bracing loosens (-{ac_lost} AC)."))
                elif src == "MIST WARD":
                    logs.append(("status", f"The Shroud of Silver Fog dissipates (-{ac_lost} AC)."))
                elif src == "QUANTUM WARD":
                    logs.append(("status", f"Your Quantum Ward fades (-{ac_lost} AC)."))
                else:
                    logs.append(("status", "Protection from Evil dissipates."))
            else:
                if self.protection_effect_value > 10:
                    self.protection_effect_value = 10

        # 5. Poison DoT (independent intensity & duration; expires cleanly after its final tick)
        if self.poisoned and not skip_poison:
            p_max = self.effective_poison_max_turns()
            if self.poisoned_turns >= p_max:
                self.clear_poison()
                logs.append(("status", "The poison finally clears from your veins."))
            else:
                self.poisoned_turns += 1
                dmg = self.effective_poison_dmg()
                self.hit_points -= dmg
                logs.append(("damage", f"Poison courses through you for {dmg} damage!"))
                if self.poisoned_turns >= p_max:
                    self.clear_poison()
                    logs.append(("status", "The poison finally clears from your veins."))

        # 6. Necrotic DoT (independent intensity & duration; expires cleanly after its final tick)
        if self.necrotic and not skip_necrotic:
            n_max = self.effective_necrotic_max_turns()
            if self.necrotic_turns >= n_max:
                self.clear_necrosis()
                logs.append(("status", "The necrotic rot recedes from your flesh."))
            else:
                self.necrotic_turns += 1
                dmg = self.effective_necrotic_dmg()
                self.hit_points -= dmg
                logs.append(("damage", f"Necrotic forces wither you for {dmg} damage!"))
                if self.necrotic_turns >= n_max:
                    self.clear_necrosis()
                    logs.append(("status", "The necrotic rot recedes from your flesh."))

        # 7. Accelerated 24-hour world clock: each dungeon turn/round advances surface time ~4.5 in-game minutes
        #    so emerging after a delve genuinely greets you with late afternoon, dusk, night, or fresh dawn.
        self.advance_world_time(4.5)
        if not self.in_town:
            self.delve_turns_since_restock += 1

        return logs

    @property
    def world_day(self) -> int:
        """1-indexed in-game day counter derived from `world_minutes`."""
        return int(max(0.0, float(self.world_minutes)) // 1440.0) + 1

    @property
    def time_of_day_hours(self) -> float:
        """Continuous 24-hour clock value in [0.0, 24.0) (e.g. 18.5 = 6:30 PM Dusk)."""
        return (max(0.0, float(self.world_minutes)) % 1440.0) / 60.0

    def advance_world_time(self, minutes: float) -> None:
        """Advance the surface 24-hour clock smoothly by `minutes` (ignores negative deltas)."""
        if minutes > 0.0:
            self.world_minutes = max(0.0, float(self.world_minutes)) + float(minutes)

    def advance_to_dawn(self) -> None:
        """Advance the clock overnight to the next crisp alpine dawn (6:30 AM), stepping at least 4 hours."""
        cur = max(0.0, float(self.world_minutes))
        dawn_min = 6.5 * 60.0  # 06:30 AM
        day_base = (cur // 1440.0) * 1440.0
        target = day_base + dawn_min
        if target - cur < 240.0:
            target += 1440.0
        self.world_minutes = target

    def time_of_day_label(self) -> str:
        """Return a concise grimdark phase label for the current surface hour."""
        h = self.time_of_day_hours
        if 5.0 <= h < 7.5:
            return "Dawn"
        if 7.5 <= h < 11.5:
            return "Morning"
        if 11.5 <= h < 14.5:
            return "Midday"
        if 14.5 <= h < 17.5:
            return "Afternoon"
        if 17.5 <= h < 20.0:
            return "Dusk"
        if 20.0 <= h < 23.0:
            return "Evening"
        if h >= 23.0 or h < 3.0:
            return "Midnight"
        return "Pre-Dawn"

    def formatted_world_clock(self) -> str:
        """Format compact Day + 12-hour clock + phase string for town HUD banner (e.g. 'Day 1 · 6:45 PM · Dusk')."""
        tot_m = int(round(max(0.0, float(self.world_minutes)))) % 1440
        hh24, mm = divmod(tot_m, 60)
        ampm = "AM" if hh24 < 12 else "PM"
        hh12 = hh24 % 12
        if hh12 == 0:
            hh12 = 12
        return f"Day {self.world_day} · {hh12}:{mm:02d} {ampm} · {self.time_of_day_label()}"

    @classmethod
    def create_new(
        cls,
        data: GameData,
        name: str,
        stats: dict[str, int],
        world_seed: int,
        *,
        appearance: dict[str, str] | None = None,
    ) -> "PlayerState":
        """Create a fresh level-1 character using data/rules.json defaults."""
        cfg = data.rules["starting_stats"]
        con = int(stats["constitution"])
        max_hp = int(cfg["base_hp"]) + ability_modifier(con)
        cons = cfg["starting_consumables"]
        row = data.level_row(1)
        app_cfg = {
            "portrait": "warrior_grim",
            "build": "warrior",
            "skin": "fair",
            "hair_style": "short",
            "hair_color": "raven",
            "cloak_color": "crimson",
        }
        if appearance:
            app_cfg.update({k: str(v) for k, v in appearance.items()})

        player = cls(
            name=name,
            strength=int(stats["strength"]),
            dexterity=int(stats["dexterity"]),
            constitution=con,
            intelligence=int(stats["intelligence"]),
            wisdom=int(stats["wisdom"]),
            charisma=int(stats["charisma"]),
            level=1,
            quantum_level=int(row["quantum_level"]),
            acumen=int(row["acumen"]),
            hit_dice=int(cfg["hit_dice"]),
            base_dc=int(cfg["base_dc"]),
            maximum_hit_points=max_hp,
            hit_points=max_hp,
            maximum_quantum_units=int(row["max_qu"]),
            quantum_units=int(row["max_qu"]),
            wielded_weapon=Item.from_catalog(data, "ShortSword"),
            armor=Item.from_catalog(data, "PaddedArmor"),
            shield=Item.from_catalog(data, "NoShield"),
            boots=Item.from_catalog(data, "LeatherBoots"),
            cloak=Item.from_catalog(data, "CanvasCloak"),
            ring_of_reg=Item.from_catalog(data, "DefaultRingOfRegeneration"),
            ring_of_prot=Item.from_catalog(data, "DefaultRingOfProtection"),
            town_portals=int(cons["town_portals"]),
            elixirs=int(cons["elixirs"]),
            potions_of_healing=int(cons["potions_of_healing"]),
            antidotes=int(cons["antidotes"]),
            potions_of_strength=int(cons["potions_of_strength"]),
            world_seed=world_seed,
            allies=create_default_allies(data),
            appearance=app_cfg,
        )
        # Apply INT/WIS stat-driven Quantum Units bonus from Level 1 so Wyrdness Savants feel distinct immediately
        player.recalculate_max_qu(data)
        player.quantum_units = player.maximum_quantum_units
        if "CampKit" in data.items:
            from sauengard.core.inventory import populate_belt_from_legacy_counts, sync_legacy_views

            starter_kit = Item.from_catalog(data, "CampKit")
            corner_x = max(0, player.pack_grid.cols - 2)
            corner_y = max(0, player.pack_grid.rows - 1)
            if player.pack_grid.can_place(starter_kit, corner_x, corner_y):
                player.pack_grid.place_at(starter_kit, corner_x, corner_y)
            else:
                player.pack_grid.add_auto(starter_kit)
            populate_belt_from_legacy_counts(player, data)
            sync_legacy_views(player)
        return player

    def __post_init__(self) -> None:
        """Ensure 10x4 pack_grid, 10x8 stash_grid, and 6-slot belt_slots are initialized and synced."""
        from sauengard.core.inventory import (
            PACK_GRID_COLS,
            PACK_GRID_ROWS,
            STASH_GRID_COLS,
            STASH_GRID_ROWS,
            SpatialGrid,
            ensure_belt_slots_len,
            populate_belt_from_legacy_counts,
            reconcile_grids_from_legacy,
            sync_legacy_views,
        )

        had_pack_grid = self.pack_grid is not None
        had_stash_grid = self.stash_grid is not None
        if self.pack_grid is None:
            self.pack_grid = SpatialGrid(cols=PACK_GRID_COLS, rows=PACK_GRID_ROWS)
        if self.stash_grid is None:
            self.stash_grid = SpatialGrid(cols=STASH_GRID_COLS, rows=STASH_GRID_ROWS)
        if had_pack_grid and had_stash_grid:
            sync_legacy_views(self)
        else:
            reconcile_grids_from_legacy(self)
        ensure_belt_slots_len(self)
        if not any(it is not None for it in self.belt_slots):
            populate_belt_from_legacy_counts(self)

    def to_dict(self) -> dict[str, Any]:
        """Serialize entire player + campaign progress into pure JSON types."""
        from sauengard.core.inventory import ensure_belt_slots_len, reconcile_grids_from_legacy, sync_belt_counts

        reconcile_grids_from_legacy(self)
        slots = ensure_belt_slots_len(self)
        if any(it is not None for it in slots):
            sync_belt_counts(self)
        return {
            "save_version": 2,
            "name": self.name,
            "strength": self.strength,
            "dexterity": self.dexterity,
            "constitution": self.constitution,
            "intelligence": self.intelligence,
            "wisdom": self.wisdom,
            "charisma": self.charisma,
            "level": self.level,
            "quantum_level": self.quantum_level,
            "experience": self.experience,
            "gold": self.gold,
            "hit_dice": self.hit_dice,
            "base_dc": self.base_dc,
            "acumen": self.acumen,
            "maximum_hit_points": self.maximum_hit_points,
            "hit_points": self.hit_points,
            "maximum_quantum_units": self.maximum_quantum_units,
            "quantum_units": self.quantum_units,
            "extra_attack": self.extra_attack,
            "wielded_weapon": self.wielded_weapon.to_dict(),
            "swap_weapon": self.swap_weapon.to_dict() if self.swap_weapon is not None else None,
            "armor": self.armor.to_dict(),
            "shield": self.shield.to_dict(),
            "boots": self.boots.to_dict(),
            "cloak": self.cloak.to_dict(),
            "ring_of_reg": self.ring_of_reg.to_dict(),
            "ring_of_prot": self.ring_of_prot.to_dict(),
            "belt_slots": [it.to_dict() if it is not None else None for it in slots],
            "town_portals": self.town_portals,
            "elixirs": self.elixirs,
            "potions_of_healing": self.potions_of_healing,
            "antidotes": self.antidotes,
            "potions_of_strength": self.potions_of_strength,
            "pack": {cat: [it.to_dict() for it in items] for cat, items in self.pack.items()},
            "pack_grid": self.pack_grid.to_dict() if self.pack_grid is not None else None,
            "stash_grid": self.stash_grid.to_dict() if self.stash_grid is not None else None,
            "poisoned": self.poisoned,
            "poisoned_turns": self.poisoned_turns,
            "poison_dmg": int(self.poison_dmg),
            "poison_max_turns": int(self.poison_max_turns),
            "necrotic": self.necrotic,
            "necrotic_turns": self.necrotic_turns,
            "necrotic_dmg": int(self.necrotic_dmg),
            "necrotic_max_turns": int(self.necrotic_max_turns),
            "dot_multiplier": self.dot_multiplier,
            "dot_turns": self.dot_turns,
            "potion_of_strength_effect": self.potion_of_strength_effect,
            "potion_of_strength_uses": self.potion_of_strength_uses,
            "quantum_strength_effect": self.quantum_strength_effect,
            "quantum_strength_uses": self.quantum_strength_uses,
            "protection_effect": self.protection_effect,
            "protection_effect_uses": self.protection_effect_uses,
            "protection_effect_value": self.protection_effect_value,
            "protection_max_turns": int(self.protection_max_turns),
            "protection_ac_bonus": int(self.protection_ac_bonus),
            "protection_source": str(self.protection_source),
            "world_seed": self.world_seed,
            "dungeon_level": self.dungeon_level,
            "in_town": self.in_town,
            "in_a_pit": self.in_a_pit,
            "x": self.x,
            "y": self.y,
            "town_id": self.town_id,
            "town_x": self.town_x,
            "town_y": self.town_y,
            "town_portal_exists": self.town_portal_exists,
            "forced_portal": self.forced_portal,
            "first_descent_done": self.first_descent_done,
            "steps_since_wandering_check": self.steps_since_wandering_check,
            "discovered_interactives": list(self.discovered_interactives),
            "fountain_drinks": {str(k): int(v) for k, v in self.fountain_drinks.items()},
            "encountered_monsters": list(self.encountered_monsters),
            "cleared_rooms": {k: list(v) for k, v in self.cleared_rooms.items()},
            "explored_tiles": {k: [list(pt) for pt in v] for k, v in self.explored_tiles.items()},
            "boss_hint_1": self.boss_hint_1,
            "boss_hint_2": self.boss_hint_2,
            "boss_hint_3": self.boss_hint_3,
            "boss_hint_1_event": self.boss_hint_1_event,
            "boss_hint_2_event": self.boss_hint_2_event,
            "boss_hint_3_event": self.boss_hint_3_event,
            "vanquished_foes": self.vanquished_foes,
            "slain_counts": {str(k): int(v) for k, v in self.slain_counts.items()},
            "town_stash": [it.to_dict() for it in self.town_stash],
            "active_bounty": dict(self.active_bounty) if isinstance(self.active_bounty, dict) else None,
            "completed_bounties": list(self.completed_bounties),
            "shrine_blessing": dict(self.shrine_blessing) if isinstance(self.shrine_blessing, dict) else None,
            "poe_boon": dict(self.poe_boon) if isinstance(self.poe_boon, dict) else None,
            "poe_offering_ready": bool(self.poe_offering_ready),
            "poe_toaster_rolled_this_visit": bool(self.poe_toaster_rolled_this_visit),
            "peewee_encountered": bool(self.peewee_encountered),
            "peewee_rolled_floors": [str(k) for k in self.peewee_rolled_floors],
            "unlocked_town_stairways": [int(lvl) for lvl in self.unlocked_town_stairways],
            "lockpicks": int(self.lockpicks),
            "forge_buff": dict(self.forge_buff) if isinstance(self.forge_buff, dict) else None,
            "town_expansion_stage": int(self.town_expansion_stage),
            "delved_since_construction": bool(self.delved_since_construction),
            "max_depth_reached": int(self.max_depth_reached),
            "curio_offer": dict(self.curio_offer) if isinstance(self.curio_offer, dict) else None,
            "last_slain_boss": str(self.last_slain_boss),
            "last_bounty_victim": str(self.last_bounty_victim),
            "notable_slain_bosses": list(self.notable_slain_bosses),
            "queen_slain": bool(self.queen_slain),
            "deaf_one_slain": bool(self.deaf_one_slain),
            "celebration_pending": bool(self.celebration_pending),
            "crimson_ghost_stage": int(self.crimson_ghost_stage),
            "crimson_ghost_duel1_depth": int(self.crimson_ghost_duel1_depth),
            "has_cyclotrode_shard": bool(self.has_cyclotrode_shard),
            "sikira_ally": self.sikira_ally,
            "torbron_ally": self.torbron_ally,
            "magnus_ally": self.magnus_ally,
            "vozzbozz_ally": self.vozzbozz_ally,
            "allies": {aid: ally.to_dict() for aid, ally in self.allies.items()},
            "appearance": dict(self.appearance),
            "is_playtest": self.is_playtest,
            "invulnerable": self.invulnerable,
            "world_minutes": float(self.world_minutes),
            "merchant_stock": {str(k): int(v) for k, v in self.merchant_stock.items()},
            "merchant_restock_day": int(self.merchant_restock_day),
            "delve_turns_since_restock": int(self.delve_turns_since_restock),
            "floor_camps_used": {str(k): int(v) for k, v in self.floor_camps_used.items()},
            "regen_step_counter": int(self.regen_step_counter),
            "used_boss_names": list(self.used_boss_names),
            "act1_companions_retired": bool(self.act1_companions_retired),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "PlayerState":
        """Reconstruct a PlayerState from a JSON save dict."""
        d = dict(raw)
        d.pop("save_version", None)
        d.setdefault("town_id", "fieldenberg")
        d.setdefault("town_x", 12)
        d.setdefault("town_y", 11)
        d.setdefault("encountered_monsters", [])
        raw_fountains = d.get("fountain_drinks")
        d["fountain_drinks"] = (
            {str(k): int(v) for k, v in raw_fountains.items()}
            if isinstance(raw_fountains, dict)
            else {}
        )
        d.setdefault("is_playtest", False)
        d.setdefault("invulnerable", False)
        d["world_minutes"] = float(d.get("world_minutes", 540.0))
        raw_mstock = d.get("merchant_stock")
        d["merchant_stock"] = (
            {str(k): int(v) for k, v in raw_mstock.items()}
            if isinstance(raw_mstock, dict)
            else {}
        )
        d["merchant_restock_day"] = int(d.get("merchant_restock_day", 0))
        d["delve_turns_since_restock"] = int(d.get("delve_turns_since_restock", 0))
        raw_fcamps = d.get("floor_camps_used")
        d["floor_camps_used"] = (
            {str(k): int(v) for k, v in raw_fcamps.items()}
            if isinstance(raw_fcamps, dict)
            else {}
        )
        d["caught_unawares_turns"] = 0
        d["opening_ambush_bonus"] = 0
        d["regen_step_counter"] = int(d.get("regen_step_counter", 0))
        raw_boss_names = d.get("used_boss_names")
        d["used_boss_names"] = (
            [str(n) for n in raw_boss_names] if isinstance(raw_boss_names, list) else []
        )
        d["act1_companions_retired"] = bool(d.get("act1_companions_retired", False))
        d["poison_dmg"] = int(d.get("poison_dmg", 0))
        d["poison_max_turns"] = int(d.get("poison_max_turns", 0))
        d["necrotic_dmg"] = int(d.get("necrotic_dmg", 0))
        d["necrotic_max_turns"] = int(d.get("necrotic_max_turns", 0))
        d["protection_max_turns"] = int(d.get("protection_max_turns", 0))
        d["protection_ac_bonus"] = int(d.get("protection_ac_bonus", 0))
        d["protection_source"] = str(d.get("protection_source", ""))
        raw_stash = d.get("town_stash")
        d["town_stash"] = (
            [Item.from_dict(it) for it in raw_stash if isinstance(it, dict)]
            if isinstance(raw_stash, list)
            else []
        )
        raw_bounty = d.get("active_bounty")
        d["active_bounty"] = dict(raw_bounty) if isinstance(raw_bounty, dict) else None
        raw_done = d.get("completed_bounties")
        d["completed_bounties"] = (
            [str(b) for b in raw_done] if isinstance(raw_done, list) else []
        )
        raw_blessing = d.get("shrine_blessing")
        d["shrine_blessing"] = dict(raw_blessing) if isinstance(raw_blessing, dict) else None
        raw_poe_boon = d.get("poe_boon")
        d["poe_boon"] = dict(raw_poe_boon) if isinstance(raw_poe_boon, dict) else None
        d["poe_offering_ready"] = bool(d.get("poe_offering_ready", False))
        d["poe_toaster_rolled_this_visit"] = bool(d.get("poe_toaster_rolled_this_visit", False))
        d["peewee_encountered"] = bool(d.get("peewee_encountered", False))
        raw_pw_floors = d.get("peewee_rolled_floors")
        d["peewee_rolled_floors"] = (
            [str(k) for k in raw_pw_floors] if isinstance(raw_pw_floors, list) else []
        )
        raw_stairs = d.get("unlocked_town_stairways")
        d["unlocked_town_stairways"] = (
            [int(lvl) for lvl in raw_stairs] if isinstance(raw_stairs, list) else []
        )
        d["lockpicks"] = int(d.get("lockpicks", 0))
        raw_fbuff = d.get("forge_buff")
        d["forge_buff"] = dict(raw_fbuff) if isinstance(raw_fbuff, dict) else None
        d["town_expansion_stage"] = int(d.get("town_expansion_stage", 0))
        d["delved_since_construction"] = bool(d.get("delved_since_construction", False))
        d["max_depth_reached"] = max(int(d.get("dungeon_level", 1)), int(d.get("max_depth_reached", 1)))
        raw_curio = d.get("curio_offer")
        d["curio_offer"] = dict(raw_curio) if isinstance(raw_curio, dict) else None
        d["last_slain_boss"] = str(d.get("last_slain_boss", ""))
        d["last_bounty_victim"] = str(d.get("last_bounty_victim", ""))
        raw_notable = d.get("notable_slain_bosses")
        d["notable_slain_bosses"] = (
            [str(b) for b in raw_notable] if isinstance(raw_notable, list) else []
        )
        d["queen_slain"] = bool(d.get("queen_slain", False))
        d["deaf_one_slain"] = bool(d.get("deaf_one_slain", False))
        d["celebration_pending"] = bool(d.get("celebration_pending", False))
        d["crimson_ghost_stage"] = int(d.get("crimson_ghost_stage", 0))
        d["crimson_ghost_duel1_depth"] = int(d.get("crimson_ghost_duel1_depth", 0))
        d["has_cyclotrode_shard"] = bool(d.get("has_cyclotrode_shard", False))
        raw_slain = d.get("slain_counts")
        d["slain_counts"] = (
            {str(k): int(v) for k, v in raw_slain.items()}
            if isinstance(raw_slain, dict)
            else {}
        )
        for slot in (
            "wielded_weapon", "armor", "shield", "boots",
            "cloak", "ring_of_reg", "ring_of_prot",
        ):
            d[slot] = Item.from_dict(d[slot])
        raw_swap = d.get("swap_weapon")
        d["swap_weapon"] = Item.from_dict(raw_swap) if isinstance(raw_swap, dict) else None
        d["pack"] = {
            cat: [Item.from_dict(it) for it in d.get("pack", {}).get(cat, [])]
            for cat in PACK_CATEGORIES
        }
        d["allies"] = {
            aid: Ally.from_dict(ally_raw)
            for aid, ally_raw in d.get("allies", {}).items()
        }
        default_app = {
            "portrait": "warrior_grim",
            "build": "warrior",
            "skin": "fair",
            "hair_style": "short",
            "hair_color": "raven",
            "cloak_color": "crimson",
        }
        saved_app = d.get("appearance")
        if isinstance(saved_app, dict):
            default_app.update({k: str(v) for k, v in saved_app.items()})
        d["appearance"] = default_app
        from sauengard.core.inventory import (
            PACK_GRID_COLS,
            PACK_GRID_ROWS,
            STASH_GRID_COLS,
            STASH_GRID_ROWS,
            SpatialGrid,
        )

        raw_belt = d.get("belt_slots")
        if isinstance(raw_belt, list):
            parsed_belt: list[Item | None] = [
                Item.from_dict(it) if isinstance(it, dict) else None
                for it in raw_belt[:6]
            ]
            while len(parsed_belt) < 6:
                parsed_belt.append(None)
            d["belt_slots"] = parsed_belt
        else:
            d["belt_slots"] = [None] * 6
        raw_pg = d.get("pack_grid")
        d["pack_grid"] = (
            SpatialGrid.from_dict(raw_pg, default_cols=PACK_GRID_COLS, default_rows=PACK_GRID_ROWS)
            if isinstance(raw_pg, dict)
            else None
        )
        raw_sg = d.get("stash_grid")
        d["stash_grid"] = (
            SpatialGrid.from_dict(raw_sg, default_cols=STASH_GRID_COLS, default_rows=STASH_GRID_ROWS)
            if isinstance(raw_sg, dict)
            else None
        )
        return cls(**d)
