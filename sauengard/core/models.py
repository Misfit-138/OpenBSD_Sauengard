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
        )

    def summary(self) -> str:
        """Concise human-readable stat summary for HUD/shop/inventory."""
        if self.item_type == "Weapons":
            return f"{self.name} (Dmg {self.damage_bonus:+d}, Hit {self.to_hit_bonus:+d})"
        if self.item_type == "Armor":
            extra = f" {self.armor_bonus:+d}" if self.armor_bonus else ""
            return f"{self.name} (AC {self.ac}{extra})"
        if self.item_type in ("Shields", "Boots"):
            return f"{self.name} (AC {self.ac:+d})"
        if self.item_type == "Cloaks":
            return f"{self.name} (Stealth {self.stealth:+d})"
        if self.item_type == "Rings of Regeneration":
            return f"{self.name} ({self.regenerate:+d} HP/turn)"
        if self.item_type == "Rings of Protection":
            return f"{self.name} ({self.protect:+d} Prot)"
        return self.name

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
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Item":
        return cls(**raw)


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

    # Equipped gear
    wielded_weapon: Item = field(default_factory=lambda: Item("ShortSword", "Short Sword", "Weapons"))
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

    # Belt consumables
    town_portals: int = 1
    elixirs: int = 1
    potions_of_healing: int = 1
    antidotes: int = 1
    potions_of_strength: int = 1

    # Pack inventory grouped by equipment slot
    pack: dict[str, list[Item]] = field(
        default_factory=lambda: {cat: [] for cat in PACK_CATEGORIES}
    )

    # Status effects & durations
    poisoned: bool = False
    poisoned_turns: int = 0
    necrotic: bool = False
    necrotic_turns: int = 0
    dot_multiplier: int = 1
    dot_turns: int = 1

    potion_of_strength_effect: bool = False
    potion_of_strength_uses: int = 0
    quantum_strength_effect: bool = False
    quantum_strength_uses: int = 0
    protection_effect: bool = False
    protection_effect_uses: int = 0
    protection_effect_value: int = 0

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

    # Fieldenberg Town Wave 3 persistent features (Iron Stash Chest, Village Bounties, Tinbar Bell Shrine)
    town_stash: list[Item] = field(default_factory=list)
    active_bounty: dict[str, Any] | None = None
    completed_bounties: list[str] = field(default_factory=list)
    shrine_blessing: dict[str, Any] | None = None
    unlocked_town_stairways: list[int] = field(default_factory=list)  # Dungeon levels whose hidden town side-stairway is open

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
    def armor_class(self) -> int:
        """Compute total hero Armor Class from armor, shield, boots, DEX modifier, and active shrine ward."""
        shrine_ac = int(self.shrine_blessing.get("ac", 0)) if isinstance(self.shrine_blessing, dict) else 0
        return (
            self.armor.ac
            + self.armor.armor_bonus
            + self.shield.ac
            + self.boots.ac
            + self.dexterity_modifier
            + shrine_ac
        )

    @property
    def stealth(self) -> int:
        shrine_st = int(self.shrine_blessing.get("stealth", 0)) if isinstance(self.shrine_blessing, dict) else 0
        return self.cloak.stealth + shrine_st

    @property
    def wyrd_sight(self) -> float:
        """Derived Wyrd-Sight torchlight radius in tiles (Level + WIS/INT + active companions).

        Compresses early-level dungeon vision to a tight, tense ~2.5-3.0 tile pool and
        steadily pushes back the darkness as the hero levels up, sharpens Wisdom/Intelligence,
        and gathers companions (each ally adds +0.25, Vozzbozz adds +0.50).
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
    def max_protection_effect_uses(self) -> int:
        return max(1, self.quantum_level + self.constitution_modifier)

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

    def apply_end_of_turn_ticks(self) -> list[tuple[str, str]]:
        """Execute Sauengard's exact end-of-turn status order.

        Strict original order:
        1. Ring of Regeneration
        2. Potion of Strength duration
        3. Quantum Strength duration
        4. Protection from Evil duration
        5. Poison DoT
        6. Necrotic DoT

        Returns a list of (category, message) log tuples.
        """
        logs: list[tuple[str, str]] = []

        # 1. Ring of Regeneration
        if self.hit_points < self.maximum_hit_points and self.ring_of_reg.regenerate > 0:
            before = self.hit_points
            self.hit_points = min(self.maximum_hit_points, self.hit_points + self.ring_of_reg.regenerate)
            gained = self.hit_points - before
            if gained > 0:
                logs.append(("heal", f"Your Ring of Regeneration restores {gained} HP."))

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

        # 4. Protection from Evil duration
        if self.protection_effect:
            if self.protection_effect_uses >= self.max_protection_effect_uses:
                self.protection_effect = False
                self.protection_effect_uses = 0
                self.protection_effect_value = 0
                logs.append(("status", "Protection from Evil dissipates."))
            else:
                self.protection_effect_uses += 1
                if self.protection_effect_value > 10:
                    self.protection_effect_value = 10

        # 5. Poison DoT
        if self.poisoned:
            if self.poisoned_turns >= self.dot_turns:
                self.poisoned = False
                self.poisoned_turns = 0
                logs.append(("status", "The poison finally clears from your veins."))
            else:
                self.poisoned_turns += 1
                dmg = 1 * self.dot_multiplier
                self.hit_points -= dmg
                logs.append(("damage", f"Poison courses through you for {dmg} damage!"))

        # 6. Necrotic DoT
        if self.necrotic:
            if self.necrotic_turns >= self.dot_turns:
                self.necrotic = False
                self.necrotic_turns = 0
                logs.append(("status", "The necrotic rot recedes from your flesh."))
            else:
                self.necrotic_turns += 1
                dmg = 1 * self.dot_multiplier
                self.hit_points -= dmg
                logs.append(("damage", f"Necrotic forces wither you for {dmg} damage!"))

        return logs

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

        return cls(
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

    def to_dict(self) -> dict[str, Any]:
        """Serialize entire player + campaign progress into pure JSON types."""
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
            "armor": self.armor.to_dict(),
            "shield": self.shield.to_dict(),
            "boots": self.boots.to_dict(),
            "cloak": self.cloak.to_dict(),
            "ring_of_reg": self.ring_of_reg.to_dict(),
            "ring_of_prot": self.ring_of_prot.to_dict(),
            "town_portals": self.town_portals,
            "elixirs": self.elixirs,
            "potions_of_healing": self.potions_of_healing,
            "antidotes": self.antidotes,
            "potions_of_strength": self.potions_of_strength,
            "pack": {cat: [it.to_dict() for it in items] for cat, items in self.pack.items()},
            "poisoned": self.poisoned,
            "poisoned_turns": self.poisoned_turns,
            "necrotic": self.necrotic,
            "necrotic_turns": self.necrotic_turns,
            "dot_multiplier": self.dot_multiplier,
            "dot_turns": self.dot_turns,
            "potion_of_strength_effect": self.potion_of_strength_effect,
            "potion_of_strength_uses": self.potion_of_strength_uses,
            "quantum_strength_effect": self.quantum_strength_effect,
            "quantum_strength_uses": self.quantum_strength_uses,
            "protection_effect": self.protection_effect,
            "protection_effect_uses": self.protection_effect_uses,
            "protection_effect_value": self.protection_effect_value,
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
            "unlocked_town_stairways": [int(lvl) for lvl in self.unlocked_town_stairways],
            "sikira_ally": self.sikira_ally,
            "torbron_ally": self.torbron_ally,
            "magnus_ally": self.magnus_ally,
            "vozzbozz_ally": self.vozzbozz_ally,
            "allies": {aid: ally.to_dict() for aid, ally in self.allies.items()},
            "appearance": dict(self.appearance),
            "is_playtest": self.is_playtest,
            "invulnerable": self.invulnerable,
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
        raw_stairs = d.get("unlocked_town_stairways")
        d["unlocked_town_stairways"] = (
            [int(lvl) for lvl in raw_stairs] if isinstance(raw_stairs, list) else []
        )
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
        return cls(**d)
