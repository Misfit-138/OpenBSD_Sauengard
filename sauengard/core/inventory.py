"""Diablo 1 / Fate style spatial inventory grid, Quick Belt overflow/auto-backfill, & stat comparison.

Design principles:
- Pure Python with ZERO pygame or file I/O (safe inside `sauengard/core/`).
- Single source of truth for spatial pack (`10x4`) and Fieldenberg Iron Stash (`10x8`) layout,
  keeping legacy `Player.pack` and `Player.town_stash` synchronized seamlessly so shops,
  blacksmith repair/sell, thieves, and existing saves continue working without spaghetti.
- Quick Belt holds `BELT_SLOT_CAP = 2` ready consumables per typed slot (`Heal`, `Str`, `Anti`,
  `Elix`, `Port`). Additional pickups overflow into `1x1` cells of `pack_grid`, and consuming
  a belt item automatically slides a matching `1x1` reserve from `pack_grid` back onto the belt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sauengard.core.models import Item, PACK_CATEGORIES

if TYPE_CHECKING:
    from sauengard.core.data_loader import GameData
    from sauengard.core.models import PlayerState as Player

# Classic Diablo 1 / Fate spatial dimensions
PACK_GRID_COLS = 10
PACK_GRID_ROWS = 4
STASH_GRID_COLS = 10
STASH_GRID_ROWS = 8

# 6-slot freeform Diablo-style Quick Belt ([1]-[6]); any consumable fits any slot, with NO auto-backfill!
BELT_SLOT_COUNT = 6
# Legacy per-type constant kept for compatibility with older callers
BELT_SLOT_CAP = 2

# Canonical mapping between Player belt integer attributes, item catalog IDs, item_types, & short UI labels
BELT_SLOTS: tuple[tuple[str, str, str, str], ...] = (
    ("potions_of_healing", "HealingPotion", "Healing", "Heal"),
    ("potions_of_strength", "StrengthPotion", "Potions of Strength", "Str"),
    ("antidotes", "Antidote", "Antidotes", "Anti"),
    ("elixirs", "Elixir", "Elixirs", "Elix"),
    ("town_portals", "TownPortalImplements", "Town Portal Implements", "Wyrd"),
)

_CONSUMABLE_FALLBACK_META: dict[str, tuple[str, str, int, int]] = {
    "HealingPotion": ("Potion of Healing", "Healing", 20, 10),
    "StrengthPotion": ("Potion of Strength", "Potions of Strength", 25, 12),
    "Antidote": ("Antivenom", "Antidotes", 45, 22),
    "Elixir": ("Clarifying Elixir", "Elixirs", 75, 37),
    "TownPortalImplements": ("Scroll of Wyrd Reprieve", "Town Portal Implements", 25, 12),
}

BELT_ATTR_BY_ITEM_ID: dict[str, str] = {iid: attr for attr, iid, _, _ in BELT_SLOTS}
BELT_ATTR_BY_ITEM_TYPE: dict[str, str] = {itype: attr for attr, _, itype, _ in BELT_SLOTS}
BELT_ITEM_ID_BY_ATTR: dict[str, str] = {attr: iid for attr, iid, _, _ in BELT_SLOTS}
CONSUMABLE_ITEM_TYPES: frozenset[str] = frozenset(itype for _, _, itype, _ in BELT_SLOTS)

# Paper-doll equipment slots: (slot_key, player_attr, item_type, label, empty_placeholder_id | None)
# Note: armor & boots are always worn (swap-only) because base AC relies on worn armor.
EQUIP_SLOTS: tuple[tuple[str, str, str, str, str | None], ...] = (
    ("weapon", "wielded_weapon", "Weapons", "Weapon", "BareFists"),
    ("shield", "shield", "Shields", "Shield", "NoShield"),
    ("armor", "armor", "Armor", "Armor", None),
    ("boots", "boots", "Boots", "Boots", None),
    ("cloak", "cloak", "Cloaks", "Cloak", "NoCloak"),
    ("ring_of_reg", "ring_of_reg", "Rings of Regeneration", "Regen Ring", "DefaultRingOfRegeneration"),
    ("ring_of_prot", "ring_of_prot", "Rings of Protection", "Prot Ring", "DefaultRingOfProtection"),
)

SLOT_BY_KEY: dict[str, tuple[str, str, str, str, str | None]] = {row[0]: row for row in EQUIP_SLOTS}
SLOT_BY_ITEM_TYPE: dict[str, tuple[str, str, str, str, str | None]] = {row[2]: row for row in EQUIP_SLOTS}

PLACEHOLDER_ITEM_IDS: frozenset[str] = frozenset(
    {
        "BareFists",
        "NoShield",
        "NoCloak",
        "DefaultRingOfRegeneration",
        "DefaultRingOfProtection",
    }
)

# Tall two-handed & legendary weapons occupy 1x3 cells; one-handed blades/axes/maces occupy 1x2 cells
TALL_WEAPON_IDS: frozenset[str] = frozenset(
    {
        "GreatSword",
        "ElvishGreatSword",
        "WeirdSword",
        "QuantumSword",
        "GreatAxe",
        "ElvishGreatAxe",
        "QuantumAxe",
        "Morningstar",
        "IronWarMaul",
        "ElvenFlail",
        "QuantumFlail",
        "ObsidianMaul",
    }
)


def is_placeholder_item(item: Item | None) -> bool:
    """Return True if `item` is an empty-slot sentinel (Bare Fists, No Shield, No Ring, etc.)."""
    if item is None:
        return True
    return item.id in PLACEHOLDER_ITEM_IDS


def is_consumable_item(item: Item) -> bool:
    """Return True if `item` is a belt/pack consumable (potion, antidote, elixir, or town portal scroll)."""
    return item.item_type in CONSUMABLE_ITEM_TYPES or item.id in BELT_ATTR_BY_ITEM_ID


def item_grid_size(item: Item) -> tuple[int, int]:
    """Return the `(cols, rows)` spatial footprint of `item` on the Diablo/Fate inventory grid.

    Footprints reflect physical bulk for genuine OSR pack-management decisions:
    - Armor: `2x3` (6 cells)
    - Tall two-handed & mythic blades/axes/mauls: `1x3` (3 cells)
    - One-handed swords, axes, maces & flails: `1x2` (2 cells)
    - Shields, Boots, Cloaks: `2x2` (4 cells)
    - Camp Kits (rolled oilcloth bedroll & split kindling): `2x1` (2 cells)
    - Rings & Consumables (potions, scrolls): `1x1` (1 cell)
    """
    itype = item.item_type
    if itype == "Armor":
        return (2, 3)
    if itype == "Weapons":
        low_n = item.name.lower()
        if item.id in TALL_WEAPON_IDS or item.two_handed or "great" in low_n or "wyrd sword" in low_n or "quantum" in low_n:
            return (1, 3)
        return (1, 2)
    if itype in ("Shields", "Boots", "Cloaks"):
        return (2, 2)
    if item.id == "CampKit" or itype == "Camp Supplies":
        return (2, 1)
    return (1, 1)


def is_camp_kit(item: Item | None) -> bool:
    """Return True if `item` is a dungeon Camp Kit (`2x1` bedroll & kindling bundle)."""
    if item is None:
        return False
    return item.id == "CampKit" or item.item_type == "Camp Supplies"


def camp_kit_count(player: PlayerState) -> int:
    """Count total Camp Kits currently carried in the hero's `10x4` pack grid."""
    return sum(1 for entry in player.pack_grid.entries if is_camp_kit(entry.item))


def consume_camp_kit(player: PlayerState) -> bool:
    """Consume one `2x1` Camp Kit from the hero's pack grid and sync legacy views."""
    for entry in list(player.pack_grid.entries):
        if is_camp_kit(entry.item):
            player.pack_grid.entries.remove(entry)
            sync_legacy_views(player)
            return True
    return False


def item_rarity_tier(item: Item) -> str:
    """Classify an item into a grimdark UI rarity tier for borders & hover tooltip headers.

    Returns one of: `"mythic"`, `"quantum"`, `"enhanced"`, `"consumable"`, `"mundane"`.
    """
    if is_consumable_item(item) or is_camp_kit(item):
        return "consumable"
    low_name = item.name.lower()
    low_id = item.id.lower()
    if (
        item.id == "WeirdSword"
        or "mantle of silence" in low_name
        or "+4" in low_name
        or "+5" in low_name
    ):
        return "mythic"
    if (
        "quantum" in low_id
        or "quantum" in low_name
        or "obsidian" in low_id
        or (bool(item.prefix_id) and bool(item.suffix_id))
        or bool(item.affix_mods.get("rarity_violet"))
        or item.id in ("RingOfRegeneration", "RingOfProtection", "AncestralFootsteps")
    ):
        return "quantum"
    if (
        item.tempered
        or item.has_affixes
        or "+1" in low_name
        or "+2" in low_name
        or "+3" in low_name
        or "masterwork" in low_name
    ):
        return "enhanced"
    return "mundane"


@dataclass
class GridEntry:
    """A single placed item occupying `[gx, gx + w) x [gy, gy + h)` inside a `SpatialGrid`."""

    gx: int
    gy: int
    item: Item

    @property
    def gw(self) -> int:
        return item_grid_size(self.item)[0]

    @property
    def gh(self) -> int:
        return item_grid_size(self.item)[1]

    def occupies(self, x: int, y: int) -> bool:
        return self.gx <= x < self.gx + self.gw and self.gy <= y < self.gy + self.gh

    def overlaps_rect(self, rx: int, ry: int, rw: int, rh: int) -> bool:
        return not (
            rx + rw <= self.gx
            or self.gx + self.gw <= rx
            or ry + rh <= self.gy
            or self.gy + self.gh <= ry
        )

    def to_dict(self) -> dict[str, Any]:
        return {"gx": int(self.gx), "gy": int(self.gy), "item": self.item.to_dict()}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> GridEntry:
        return cls(
            gx=int(raw.get("gx", 0)),
            gy=int(raw.get("gy", 0)),
            item=Item.from_dict(raw["item"]),
        )


@dataclass
class SpatialGrid:
    """2D cell-occupancy inventory container (10x4 Pack or 10x8 Fieldenberg Iron Stash)."""

    cols: int = PACK_GRID_COLS
    rows: int = PACK_GRID_ROWS
    entries: list[GridEntry] = field(default_factory=list)

    def item_at(self, gx: int, gy: int) -> GridEntry | None:
        """Return the placed `GridEntry` covering cell `(gx, gy)`, or `None`."""
        if gx < 0 or gy < 0 or gx >= self.cols or gy >= self.rows:
            return None
        for entry in self.entries:
            if entry.occupies(gx, gy):
                return entry
        return None

    def overlapping(
        self,
        item: Item,
        gx: int,
        gy: int,
        *,
        ignore: GridEntry | None = None,
    ) -> list[GridEntry] | None:
        """Return all existing entries overlapping `item` at `(gx, gy)`, or `None` if out of bounds.

        Returning `None` for out-of-bounds vs `[]` for clear vs `[single]` for a clean Diablo swap
        lets the drag-and-drop controller highlight green (valid), gold (swap), or red (blocked).
        """
        gw, gh = item_grid_size(item)
        if gx < 0 or gy < 0 or gx + gw > self.cols or gy + gh > self.rows:
            return None
        hits: list[GridEntry] = []
        for entry in self.entries:
            if ignore is not None and entry is ignore:
                continue
            if entry.overlaps_rect(gx, gy, gw, gh):
                hits.append(entry)
        return hits

    def can_place(
        self,
        item: Item,
        gx: int,
        gy: int,
        *,
        ignore: GridEntry | None = None,
    ) -> bool:
        """Return True iff `item` fits completely within bounds at `(gx, gy)` with zero overlaps."""
        hits = self.overlapping(item, gx, gy, ignore=ignore)
        return hits is not None and len(hits) == 0

    def find_first_fit(self, item: Item, *, ignore: GridEntry | None = None) -> tuple[int, int] | None:
        """Find the leftmost, topmost `(gx, gy)` where `item` fits cleanly (Diablo 1 column-major scan)."""
        gw, gh = item_grid_size(item)
        if gw > self.cols or gh > self.rows:
            return None
        for gx in range(0, self.cols - gw + 1):
            for gy in range(0, self.rows - gh + 1):
                if self.can_place(item, gx, gy, ignore=ignore):
                    return (gx, gy)
        return None

    def place_at(self, item: Item, gx: int, gy: int) -> GridEntry:
        """Place `item` at `(gx, gy)` (raises ValueError if out of bounds or colliding)."""
        if not self.can_place(item, gx, gy):
            raise ValueError(f"Cannot place {item.name} ({item_grid_size(item)}) at ({gx}, {gy}) in {self.cols}x{self.rows} grid")
        entry = GridEntry(gx=gx, gy=gy, item=item)
        self.entries.append(entry)
        return entry

    def add_auto(self, item: Item) -> GridEntry | None:
        """Place `item` in the first open slot, or return `None` if the grid has no room."""
        pos = self.find_first_fit(item)
        if pos is None:
            return None
        return self.place_at(item, pos[0], pos[1])

    def place_or_swap(
        self,
        item: Item,
        gx: int,
        gy: int,
    ) -> tuple[bool, GridEntry | None, Item | None]:
        """Diablo 1 drop semantics: place into empty space OR swap cleanly with a single overlapped item.

        Returns `(ok, placed_entry, swapped_out_item)`.
        If 0 overlaps: places `item`, returns `(True, entry, None)`.
        If 1 overlap: removes that 1 item, places `item`, returns `(True, entry, displaced_item)` so the
        UI picks up `displaced_item` onto the cursor in a single fluid click!
        If >= 2 overlaps or out-of-bounds: makes no changes, returns `(False, None, None)`.
        """
        hits = self.overlapping(item, gx, gy)
        if hits is None or len(hits) > 1:
            return (False, None, None)
        displaced: Item | None = None
        if len(hits) == 1:
            displaced = hits[0].item
            self.entries.remove(hits[0])
        entry = GridEntry(gx=gx, gy=gy, item=item)
        self.entries.append(entry)
        return (True, entry, displaced)

    def remove_entry(self, entry: GridEntry) -> bool:
        """Remove a specific `GridEntry` object by identity."""
        for idx, e in enumerate(self.entries):
            if e is entry:
                self.entries.pop(idx)
                return True
        return False

    def remove_item_ref(self, item: Item) -> GridEntry | None:
        """Remove the entry holding this exact `Item` instance (or matching id/name fallback)."""
        for idx, e in enumerate(self.entries):
            if e.item is item:
                return self.entries.pop(idx)
        for idx, e in enumerate(self.entries):
            if e.item.id == item.id and e.item.name == item.name:
                return self.entries.pop(idx)
        return None

    def auto_sort(self) -> list[Item]:
        """Repack all current entries largest-footprint-first to eliminate fragmentation.

        Returns any items that could not fit (normally empty since items already fit, unless
        a grid shrank).
        """
        items = [e.item for e in self.entries]
        items.sort(
            key=lambda it: (
                -(item_grid_size(it)[0] * item_grid_size(it)[1]),
                -item_grid_size(it)[1],
                it.item_type,
                it.name,
            )
        )
        self.entries.clear()
        overflow: list[Item] = []
        for it in items:
            if self.add_auto(it) is None:
                overflow.append(it)
        return overflow

    def used_cells(self) -> int:
        return sum(e.gw * e.gh for e in self.entries)

    def total_cells(self) -> int:
        return self.cols * self.rows

    def to_dict(self) -> dict[str, Any]:
        return {
            "cols": int(self.cols),
            "rows": int(self.rows),
            "entries": [e.to_dict() for e in self.entries],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any], *, default_cols: int, default_rows: int) -> SpatialGrid:
        cols = max(4, int(raw.get("cols", default_cols)))
        rows = max(4, int(raw.get("rows", default_rows)))
        grid = cls(cols=cols, rows=rows)
        for eraw in raw.get("entries", []):
            if not isinstance(eraw, dict) or not isinstance(eraw.get("item"), dict):
                continue
            entry = GridEntry.from_dict(eraw)
            if grid.can_place(entry.item, entry.gx, entry.gy):
                grid.entries.append(entry)
            else:
                # Defensive self-heal: if a hand-edited save had overlapping coordinates, auto-fit cleanly
                grid.add_auto(entry.item)
        return grid


# ---------------------------------------------------------------------------
# Player Synchronization & Lossless Legacy Save Migration
# ---------------------------------------------------------------------------

def sync_legacy_views(player: Player) -> None:
    """Mirror `player.pack_grid` and `player.stash_grid` into legacy `player.pack` and `player.town_stash`.

    Keeping these views synchronized means shops (Lucino's Blacksmith, Oswin's Curio Cart),
    thief checks, and existing core tests continue seeing accurate equipment lists with zero drift.
    Note: `1x1` overflow consumables stored inside `pack_grid` intentionally stay out of `player.pack`
    (which only groups equipment categories in `PACK_CATEGORIES`).
    """
    new_pack: dict[str, list[Item]] = {cat: [] for cat in PACK_CATEGORIES}
    for entry in player.pack_grid.entries:
        cat = entry.item.item_type
        if cat in new_pack:
            new_pack[cat].append(entry.item)
    player.pack = new_pack
    player.town_stash = [entry.item for entry in player.stash_grid.entries]


def reconcile_grids_from_legacy(player: Player) -> list[Item]:
    """Reconcile any direct mutations made to legacy `player.pack` or `player.town_stash` into the spatial grids.

    - Removes grid equipment entries that were popped directly from `player.pack` / `player.town_stash`.
    - Places newly appended `player.pack` items into `pack_grid` (overflowing safely into `stash_grid`
      if `pack_grid` is full so zero items are ever silently dropped!).
    - Preserves any `1x1` consumable items already sitting in `pack_grid`.
    Returns any items that overflowed from `pack_grid` into `stash_grid` (useful for migration notes).
    """
    overflowed_to_stash: list[Item] = []

    # 1. Reconcile pack_grid equipment against player.pack (keep pack consumables untouched!)
    legacy_eq_refs: list[Item] = []
    for cat in PACK_CATEGORIES:
        legacy_eq_refs.extend(player.pack.get(cat, []))
    legacy_eq_ids = {id(it) for it in legacy_eq_refs}

    kept_entries: list[GridEntry] = []
    present_ids: set[int] = set()
    for entry in player.pack_grid.entries:
        if is_consumable_item(entry.item):
            kept_entries.append(entry)
        elif id(entry.item) in legacy_eq_ids:
            kept_entries.append(entry)
            present_ids.add(id(entry.item))
    player.pack_grid.entries = kept_entries

    # Add any newly appended equipment (largest first so migration packs cleanly without fragmentation)
    new_pack_items = [it for it in legacy_eq_refs if id(it) not in present_ids]
    new_pack_items.sort(key=lambda it: -(item_grid_size(it)[0] * item_grid_size(it)[1]))
    for it in new_pack_items:
        if player.pack_grid.add_auto(it) is None:
            # Try one tidy repack before spilling to Fieldenberg Iron Stash
            player.pack_grid.auto_sort()
            if player.pack_grid.add_auto(it) is None:
                _stash_add_lossless(player.stash_grid, it)
                overflowed_to_stash.append(it)

    # 2. Reconcile stash_grid against player.town_stash
    legacy_stash_ids = {id(it) for it in player.town_stash} | {id(it) for it in overflowed_to_stash}
    kept_stash: list[GridEntry] = []
    present_stash_ids: set[int] = set()
    for entry in player.stash_grid.entries:
        if id(entry.item) in legacy_stash_ids:
            kept_stash.append(entry)
            present_stash_ids.add(id(entry.item))
    player.stash_grid.entries = kept_stash

    new_stash_items = [it for it in player.town_stash if id(it) not in present_stash_ids]
    new_stash_items.sort(key=lambda it: -(item_grid_size(it)[0] * item_grid_size(it)[1]))
    for it in new_stash_items:
        _stash_add_lossless(player.stash_grid, it)

    sync_legacy_views(player)
    return overflowed_to_stash


def _stash_add_lossless(stash_grid: SpatialGrid, item: Item) -> GridEntry:
    """Place an item into `stash_grid`, auto-sorting or expanding stash rows if an old save exceeds 10x8."""
    entry = stash_grid.add_auto(item)
    if entry is not None:
        return entry
    stash_grid.auto_sort()
    entry = stash_grid.add_auto(item)
    if entry is not None:
        return entry
    # Never delete player items during migration — expand stash rows smoothly if needed
    while entry is None:
        stash_grid.rows += 2
        entry = stash_grid.add_auto(item)
    return entry


def migrate_legacy_consumables_to_pack(data: GameData, player: Player) -> int:
    """For legacy saves that carried > BELT_SLOT_CAP on the belt, overflow excess onto 1x1 pack/stash cells.

    Returns total number of consumables moved from belt into pack/stash (zero lost!).
    """
    moved = 0
    for attr, iid, _, _ in BELT_SLOTS:
        cur = int(getattr(player, attr, 0))
        if cur > BELT_SLOT_CAP:
            excess = cur - BELT_SLOT_CAP
            setattr(player, attr, BELT_SLOT_CAP)
            for _ in range(excess):
                it = Item.from_catalog(data, iid)
                if player.pack_grid.add_auto(it) is None:
                    _stash_add_lossless(player.stash_grid, it)
                moved += 1
    if moved > 0:
        sync_legacy_views(player)
    return moved


# ---------------------------------------------------------------------------
# Quick Belt Overflow & Automatic Pack-to-Belt Backfill
# ---------------------------------------------------------------------------

def pack_consumable_entries(player: Player, attr: str) -> list[GridEntry]:
    """Return all `1x1` consumable `GridEntry` instances in `pack_grid` matching belt attribute `attr`."""
    iid = BELT_ITEM_ID_BY_ATTR.get(attr, "")
    return [
        e for e in player.pack_grid.entries
        if e.item.id == iid or BELT_ATTR_BY_ITEM_TYPE.get(e.item.item_type) == attr
    ]


def _make_consumable_item(item_id: str, data: GameData | None = None) -> Item:
    """Create a fresh consumable `Item` using `data` when available or clean built-in fallback metadata."""
    if data is not None and item_id in data.items:
        return Item.from_catalog(data, item_id)
    nm, itype, bp, sp = _CONSUMABLE_FALLBACK_META.get(
        item_id,
        (item_id, "Healing", 20, 10),
    )
    return Item(id=item_id, name=nm, item_type=itype, buy_price=bp, sell_price=sp)


def ensure_belt_slots_len(player: Player) -> list[Item | None]:
    """Ensure `player.belt_slots` is always a mutable list of length `BELT_SLOT_COUNT` (6)."""
    slots = getattr(player, "belt_slots", None)
    if not isinstance(slots, list):
        slots = [None] * BELT_SLOT_COUNT
        player.belt_slots = slots
    if len(slots) < BELT_SLOT_COUNT:
        slots.extend([None] * (BELT_SLOT_COUNT - len(slots)))
    elif len(slots) > BELT_SLOT_COUNT:
        del slots[BELT_SLOT_COUNT:]
    return slots


def sync_belt_counts(player: Player) -> None:
    """Synchronize legacy per-type belt integer counts from `player.belt_slots`."""
    slots = ensure_belt_slots_len(player)
    counts: dict[str, int] = {attr: 0 for attr, _, _, _ in BELT_SLOTS}
    for it in slots:
        if it is None:
            continue
        attr = BELT_ATTR_BY_ITEM_ID.get(it.id) or BELT_ATTR_BY_ITEM_TYPE.get(it.item_type)
        if attr in counts:
            counts[attr] += 1
    for attr, cnt in counts.items():
        setattr(player, attr, cnt)


def populate_belt_from_legacy_counts(player: Player, data: GameData | None = None) -> None:
    """Migrate legacy integer consumable counts into the 6 freeform `belt_slots` (overflowing extras into `pack_grid`)."""
    slots = ensure_belt_slots_len(player)
    if any(it is not None for it in slots):
        sync_belt_counts(player)
        return
    idx = 0
    overflow_pack = False
    for attr, iid, _itype, _short in BELT_SLOTS:
        qty = max(0, int(getattr(player, attr, 0) or 0))
        for _ in range(qty):
            it = _make_consumable_item(iid, data)
            if idx < BELT_SLOT_COUNT:
                slots[idx] = it
                idx += 1
            elif player.pack_grid is not None and player.pack_grid.add_auto(it) is not None:
                overflow_pack = True
            elif player.stash_grid is not None:
                _stash_add_lossless(player.stash_grid, it)
                overflow_pack = True
    sync_belt_counts(player)
    if overflow_pack:
        sync_legacy_views(player)


def pack_consumable_count(player: Player, attr: str) -> int:
    """Count spare `1x1` consumables of belt type `attr` stored inside `pack_grid`."""
    return len(pack_consumable_entries(player, attr))


def belt_consumable_count(player: Player, attr: str) -> int:
    """Count ready consumables of type `attr` currently slotted in the 6-slot Quick Belt."""
    slots = ensure_belt_slots_len(player)
    if any(it is not None for it in slots):
        return sum(
            1
            for it in slots
            if it is not None
            and (BELT_ATTR_BY_ITEM_ID.get(it.id) == attr or BELT_ATTR_BY_ITEM_TYPE.get(it.item_type) == attr)
        )
    return max(0, int(getattr(player, attr, 0) or 0))


def total_consumable_count(player: Player, attr: str) -> int:
    """Return total count of consumable `attr` across Quick Belt + `1x1` pack reserves."""
    return belt_consumable_count(player, attr) + pack_consumable_count(player, attr)


def backfill_belt_from_pack(player: Player, attr: str | None = None) -> int:
    """Retired auto-backfill hook — now a no-op so players manage their 6-slot Diablo Belt manually."""
    _ = (player, attr)
    return 0


def add_consumable_to_player(
    data: GameData,
    player: Player,
    attr: str,
    count: int = 1,
) -> tuple[int, int, list[Item]]:
    """Add `count` consumables of type `attr`, filling empty Belt slots (`[1]-[6]`) -> `1x1` Pack -> Overflow list.

    Returns `(added_to_belt, added_to_pack, overflow_items)`.
    """
    iid = BELT_ITEM_ID_BY_ATTR[attr]
    slots = ensure_belt_slots_len(player)
    to_belt = 0
    to_pack = 0
    overflow: list[Item] = []
    for _ in range(max(0, int(count))):
        it = _make_consumable_item(iid, data)
        open_idx = next((i for i, s in enumerate(slots) if s is None), None)
        if open_idx is not None:
            slots[open_idx] = it
            to_belt += 1
        elif player.pack_grid.add_auto(it) is not None:
            to_pack += 1
        else:
            overflow.append(it)
    sync_belt_counts(player)
    if to_pack > 0:
        sync_legacy_views(player)
    return (to_belt, to_pack, overflow)


def consume_belt_slot_at(player: Player, slot_idx: int) -> Item | None:
    """Consume and clear exact belt slot `slot_idx` (`0..5`) with ZERO auto-backfill from pack."""
    slots = ensure_belt_slots_len(player)
    if not (0 <= slot_idx < BELT_SLOT_COUNT):
        return None
    it = slots[slot_idx]
    if it is None:
        return None
    slots[slot_idx] = None
    sync_belt_counts(player)
    return it


def consume_belt_slot(player: Player, attr: str) -> tuple[bool, bool]:
    """Use 1 consumable of type `attr` from the 6-slot belt (NO auto-backfill from `pack_grid`).

    Returns `(consumed, False)`.
    """
    slots = ensure_belt_slots_len(player)
    for i, it in enumerate(slots):
        if it is not None and (
            BELT_ATTR_BY_ITEM_ID.get(it.id) == attr or BELT_ATTR_BY_ITEM_TYPE.get(it.item_type) == attr
        ):
            slots[i] = None
            sync_belt_counts(player)
            return (True, False)
    # Fallback for direct legacy integer mutation in unit tests when belt_slots was untouched
    cur = int(getattr(player, attr, 0) or 0)
    if cur > 0:
        setattr(player, attr, cur - 1)
        return (True, False)
    return (False, False)


def place_item_in_belt_slot(
    player: Player,
    slot_idx: int,
    item: Item,
) -> tuple[bool, Item | None, str]:
    """Place a consumable `item` into belt slot `slot_idx` (`0..5`), returning `(ok, displaced_item, msg)`."""
    if not is_consumable_item(item):
        return (False, None, f"Only potions, antivenom, elixirs, and scrolls fit on your belt.")
    slots = ensure_belt_slots_len(player)
    if not (0 <= slot_idx < BELT_SLOT_COUNT):
        return (False, None, "Invalid belt slot.")
    prev = slots[slot_idx]
    slots[slot_idx] = item
    sync_belt_counts(player)
    return (True, prev, f"Slotted {item.name} into Belt [{slot_idx + 1}].")


def remove_item_from_belt_slot(player: Player, slot_idx: int) -> Item | None:
    """Remove and return the consumable currently in belt slot `slot_idx` (`0..5`)."""
    slots = ensure_belt_slots_len(player)
    if not (0 <= slot_idx < BELT_SLOT_COUNT):
        return None
    it = slots[slot_idx]
    if it is None:
        return None
    slots[slot_idx] = None
    sync_belt_counts(player)
    return it


def move_pack_entry_to_belt(
    player: Player,
    entry: GridEntry,
    target_slot: int | None = None,
) -> tuple[bool, str]:
    """Move a `1x1` consumable from `pack_grid` into the 6-slot Diablo Belt (first open slot or swap)."""
    if not is_consumable_item(entry.item):
        return (False, f"{entry.item.name} cannot be placed on your belt.")
    slots = ensure_belt_slots_len(player)
    if target_slot is None:
        target_slot = next((i for i, s in enumerate(slots) if s is None), None)
        if target_slot is None:
            return (False, "All 6 belt slots are full — drag directly onto a slot to swap.")
    if not (0 <= target_slot < BELT_SLOT_COUNT):
        return (False, "Invalid belt slot.")
    item = entry.item
    orig_x, orig_y = entry.x, entry.y
    player.pack_grid.remove_entry(entry)
    prev = slots[target_slot]
    slots[target_slot] = item
    if prev is not None:
        if player.pack_grid.can_place(prev, orig_x, orig_y):
            player.pack_grid.place_at(prev, orig_x, orig_y)
        elif player.pack_grid.add_auto(prev) is None:
            # Rollback safely if pack could not accept swapped item
            slots[target_slot] = prev
            player.pack_grid.place_at(item, orig_x, orig_y)
            return (False, "Pack full — could not swap belt item.")
    sync_belt_counts(player)
    sync_legacy_views(player)
    return (True, f"Moved {item.name} to Belt [{target_slot + 1}].")


def move_belt_slot_to_pack(
    player: Player,
    slot_idx: int,
    target_xy: tuple[int, int] | None = None,
) -> tuple[bool, str]:
    """Move consumable from belt slot `slot_idx` (`0..5`) into `pack_grid`."""
    slots = ensure_belt_slots_len(player)
    if not (0 <= slot_idx < BELT_SLOT_COUNT) or slots[slot_idx] is None:
        return (False, "That belt slot is empty.")
    it = slots[slot_idx]
    assert it is not None
    if target_xy is not None:
        tx, ty = target_xy
        if not player.pack_grid.can_place(it, tx, ty):
            return (False, "That pack space is blocked.")
        player.pack_grid.place_at(it, tx, ty)
    else:
        if player.pack_grid.add_auto(it) is None:
            return (False, f"No free pack space for {it.name}.")
    slots[slot_idx] = None
    sync_belt_counts(player)
    sync_legacy_views(player)
    return (True, f"Moved {it.name} from Belt [{slot_idx + 1}] to Pack.")


def remove_consumable_from_player(player: Player, attr: str, count: int = 1) -> int:
    """Remove up to `count` consumables (selling at Chemist), preferring pack reserves before belt slots."""
    slots = ensure_belt_slots_len(player)
    removed = 0
    for _ in range(max(0, int(count))):
        matches = pack_consumable_entries(player, attr)
        if matches:
            player.pack_grid.remove_entry(matches[-1])
            removed += 1
            continue
        # Otherwise clear the last matching slot in belt_slots (no auto-backfill!)
        belt_hit = None
        for i in range(BELT_SLOT_COUNT - 1, -1, -1):
            it = slots[i]
            if it is not None and (
                BELT_ATTR_BY_ITEM_ID.get(it.id) == attr or BELT_ATTR_BY_ITEM_TYPE.get(it.item_type) == attr
            ):
                belt_hit = i
                break
        if belt_hit is not None:
            slots[belt_hit] = None
            removed += 1
        else:
            cur = int(getattr(player, attr, 0) or 0)
            if cur > 0:
                setattr(player, attr, cur - 1)
                removed += 1
            else:
                break
    if removed > 0:
        sync_belt_counts(player)
        sync_legacy_views(player)
    return removed


# ---------------------------------------------------------------------------
# Equipment Slot Operations (Equip / Swap / Unequip) & Stat-Delta Comparison
# ---------------------------------------------------------------------------

def get_equipped_for_slot(player: Player, slot_key: str) -> Item:
    """Return the currently equipped `Item` for paper-doll slot `slot_key`."""
    _, attr, _, _, _ = SLOT_BY_KEY[slot_key]
    return getattr(player, attr)


def set_equipped_for_slot(player: Player, slot_key: str, item: Item) -> None:
    """Assign `item` to paper-doll slot `slot_key`."""
    _, attr, _, _, _ = SLOT_BY_KEY[slot_key]
    setattr(player, attr, item)


def slot_key_for_item(item: Item) -> str | None:
    """Return the matching paper-doll slot key for `item`, or `None` for consumables."""
    row = SLOT_BY_ITEM_TYPE.get(item.item_type)
    return row[0] if row is not None else None


def equip_item_into_slot(
    data: GameData,
    player: Player,
    item: Item,
    *,
    preferred_xy: tuple[int, int] | None = None,
) -> tuple[bool, Item | None, str]:
    """Equip `item` (already removed from pack/cursor) into its matching paper-doll slot.

    Returns `(ok, displaced_old_item, message)`.
    - If the slot held a real (non-placeholder) item, attempts to place it into `pack_grid` at
      `preferred_xy` (or first fit). If `pack_grid` has no room for the displaced item, it is still
      returned as `displaced_old_item` with `ok=True` so a drag UI can place it cleanly onto the
      cursor (or a quick-equip caller can roll back cleanly!).
    """
    skey = slot_key_for_item(item)
    if skey is None:
        return (False, None, f"{item.name} cannot be equipped in a gear slot.")
    old_item = get_equipped_for_slot(player, skey)
    set_equipped_for_slot(player, skey, item)
    if is_placeholder_item(old_item):
        sync_legacy_views(player)
        return (True, None, f"Equipped {item.name}.")
    # Old item is real gear — return it so caller can either place in pack or hold on cursor
    sync_legacy_views(player)
    return (True, old_item, f"Equipped {item.name} (swapped out {old_item.name}).")


def quick_equip_pack_entry(
    data: GameData,
    player: Player,
    entry: GridEntry,
) -> tuple[bool, str]:
    """Right-click quick-equip an item from `pack_grid`, placing any swapped-out gear cleanly back in pack.

    Atomically rolls back if the swapped-out gear has a larger footprint that cannot fit anywhere in
    `pack_grid` (guaranteeing zero item loss!).
    """
    if entry not in player.pack_grid.entries:
        return (False, "Item is no longer in your pack.")
    item = entry.item
    skey = slot_key_for_item(item)
    if skey is None:
        return (False, f"{item.name} is a belt consumable, not wearable gear.")

    old_item = get_equipped_for_slot(player, skey)
    saved_gx, saved_gy = entry.gx, entry.gy
    saved_idx = player.pack_grid.entries.index(entry)
    player.pack_grid.remove_entry(entry)

    if not is_placeholder_item(old_item):
        # Try placing old item right where the equipped item sat first, then anywhere else in pack_grid
        if player.pack_grid.can_place(old_item, saved_gx, saved_gy):
            placed = player.pack_grid.place_at(old_item, saved_gx, saved_gy)
            # Keep list order stable in-place so scrollable menus & lists never jump
            player.pack_grid.entries.remove(placed)
            player.pack_grid.entries.insert(min(saved_idx, len(player.pack_grid.entries)), placed)
        elif player.pack_grid.add_auto(old_item) is None:
            # Roll back cleanly so the player is never trapped or loses an item!
            restored = player.pack_grid.place_at(item, saved_gx, saved_gy)
            player.pack_grid.entries.remove(restored)
            player.pack_grid.entries.insert(min(saved_idx, len(player.pack_grid.entries)), restored)
            sync_legacy_views(player)
            return (False, f"Not enough space in pack to stow {old_item.name} ({item_grid_size(old_item)[0]}x{item_grid_size(old_item)[1]}).")

    set_equipped_for_slot(player, skey, item)
    sync_legacy_views(player)
    return (True, f"Equipped {item.name}.")


def unequip_slot_to_pack(
    data: GameData,
    player: Player,
    slot_key: str,
    *,
    target_xy: tuple[int, int] | None = None,
) -> tuple[bool, str]:
    """Unequip a removable gear slot (`weapon`, `shield`, `cloak`, `ring_*`) into `pack_grid`."""
    row = SLOT_BY_KEY.get(slot_key)
    if row is None:
        return (False, "Unknown gear slot.")
    _, _, _, label, placeholder_id = row
    cur = get_equipped_for_slot(player, slot_key)
    if is_placeholder_item(cur):
        return (False, f"No {label.lower()} equipped.")
    if placeholder_id is None:
        return (False, f"{label} cannot be removed directly — swap it with another {label.lower()} instead.")

    if target_xy is not None:
        if not player.pack_grid.can_place(cur, target_xy[0], target_xy[1]):
            return (False, "That pack space is blocked.")
        player.pack_grid.place_at(cur, target_xy[0], target_xy[1])
    else:
        if player.pack_grid.add_auto(cur) is None:
            return (False, f"Not enough space in your pack for {cur.name}.")

    set_equipped_for_slot(player, slot_key, Item.from_catalog(data, placeholder_id))
    sync_legacy_views(player)
    return (True, f"Unequipped {cur.name} into pack.")


def compare_item_to_equipped(player: Player, item: Item) -> dict[str, Any]:
    """Compute signed stat deltas comparing `item` against whatever is currently worn in its slot.

    Used by Diablo-style hover tooltips to display green upgrades (`+2 AC`, `+3 DMG`) or red downgrades.
    """
    skey = slot_key_for_item(item)
    if skey is None:
        return {"slot_key": None, "equipped": None, "deltas": {}}
    eq = get_equipped_for_slot(player, skey)
    eq_empty = is_placeholder_item(eq)
    deltas: dict[str, int] = {}

    if item.item_type == "Weapons":
        dmg_d = int(item.damage_bonus) - (0 if eq_empty else int(eq.damage_bonus))
        if dmg_d:
            deltas["dmg"] = dmg_d
        hit_d = int(item.to_hit_bonus) - (0 if eq_empty else int(eq.to_hit_bonus))
        if hit_d:
            deltas["hit"] = hit_d
    else:
        it_ac = int(item.ac) + int(item.armor_bonus)
        eq_ac = 0 if eq_empty else (int(eq.ac) + int(eq.armor_bonus))
        if it_ac != eq_ac:
            deltas["ac"] = it_ac - eq_ac

    st_d = int(item.stealth) - (0 if eq_empty else int(eq.stealth))
    if st_d:
        deltas["stealth"] = st_d
    rg_d = int(item.regenerate) - (0 if eq_empty else int(eq.regenerate))
    if rg_d:
        deltas["regen"] = rg_d
    pr_d = int(item.protect) - (0 if eq_empty else int(eq.protect))
    if pr_d:
        deltas["protect"] = pr_d

    return {
        "slot_key": skey,
        "equipped": None if eq_empty else eq,
        "deltas": deltas,
    }


def add_item_to_player_pack_or_overflow(
    data: GameData,
    player: Player,
    item: Item,
) -> tuple[bool, list[Item]]:
    """Add any gear OR consumable `item` into the player's belt/pack; return `(placed, overflow_items)`.

    - Consumables fill Belt (cap 2) -> `1x1` `pack_grid` -> overflow.
    - Equipment fills `pack_grid` (auto-fit) -> overflow.
    """
    if is_consumable_item(item):
        attr = BELT_ATTR_BY_ITEM_ID.get(item.id) or BELT_ATTR_BY_ITEM_TYPE.get(item.item_type)
        if attr is not None:
            to_belt, to_pack, overflow = add_consumable_to_player(data, player, attr, 1)
            return ((to_belt + to_pack) > 0, overflow)
    if player.pack_grid.add_auto(item) is not None:
        sync_legacy_views(player)
        return (True, [])
    return (False, [item])
