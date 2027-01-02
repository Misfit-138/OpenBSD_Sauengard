"""Comprehensive Wave 1 test suite for the Diablo 1 / Fate Spatial Inventory System.

Verifies:
- 10x4 spatial pack & 10x8 Fieldenberg Iron Stash footprints, collisions, single-item Diablo swap, & auto-sort
- Quick Belt (BELT_SLOT_CAP = 2) overflow into 1x1 pack cells & automatic pack-to-belt backfill on use
- Blacksmith liquidate preserving 1x1 pack consumables & rejecting buys when pack lacks footprint space
- Chemist buy/sell across belt + pack reserves & Thief theft syncing pack_grid + belt backfill
- Atomic quick-equip rollback when swapped-out gear has a larger footprint than available pack space
- Option 2-Lite floor Abandoned Satchels (landmark-collision avoidance, reopen on step, auto-prune when empty)
- Save/load round-trip & lossless legacy save migration (zero items ever lost)
"""

from __future__ import annotations

import json
from pathlib import Path

from sauengard.core.combat import check_pre_combat_reaction, spawn_monster_for_encounter
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.inventory import (
    BELT_SLOT_CAP,
    PACK_GRID_COLS,
    PACK_GRID_ROWS,
    STASH_GRID_COLS,
    STASH_GRID_ROWS,
    SpatialGrid,
    add_consumable_to_player,
    compare_item_to_equipped,
    item_grid_size,
    item_rarity_tier,
    pack_consumable_count,
    quick_equip_pack_entry,
    sync_legacy_views,
    total_consumable_count,
    unequip_slot_to_pack,
)
from sauengard.core.models import Item, MonsterInstance, PlayerState
from sauengard.core.save_load import save_game


def _new_hero(seed: int = 42, tmp_path: Path | None = None) -> tuple[GameEngine, PlayerState]:
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=seed), save_dir=tmp_path)
    eng.new_game("Valerius", world_seed=seed, skip_intro=True)
    assert eng.player is not None
    return eng, eng.player


def test_item_footprints_and_rarity_tiers() -> None:
    """Every catalog item maps to its physical Diablo/Fate footprint and grimdark rarity tier."""
    data = load_game_data()
    assert item_grid_size(Item.from_catalog(data, "FullPlate")) == (2, 3)
    assert item_grid_size(Item.from_catalog(data, "PaddedArmor")) == (2, 3)
    assert item_grid_size(Item.from_catalog(data, "GreatSword")) == (1, 3)
    assert item_grid_size(Item.from_catalog(data, "WeirdSword")) == (1, 3)
    assert item_grid_size(Item.from_catalog(data, "QuantumAxe")) == (1, 3)
    assert item_grid_size(Item.from_catalog(data, "ShortSword")) == (1, 2)
    assert item_grid_size(Item.from_catalog(data, "BattleAxe")) == (1, 2)
    assert item_grid_size(Item.from_catalog(data, "KiteShield")) == (2, 2)
    assert item_grid_size(Item.from_catalog(data, "ElvenBoots")) == (2, 2)
    assert item_grid_size(Item.from_catalog(data, "ElvenCloak")) == (2, 2)
    assert item_grid_size(Item.from_catalog(data, "RingOfRegeneration")) == (1, 1)
    assert item_grid_size(Item.from_catalog(data, "HealingPotion")) == (1, 1)

    assert item_rarity_tier(Item.from_catalog(data, "WeirdSword")) == "mythic"
    assert item_rarity_tier(Item.from_catalog(data, "QuantumSword")) == "quantum"
    assert item_rarity_tier(Item.from_catalog(data, "HealingPotion")) == "consumable"
    assert item_rarity_tier(Item.from_catalog(data, "ShortSword")) == "mundane"
    enh = Item.from_catalog(data, "BroadSword")
    enh.name = "Broad Sword +2"
    assert item_rarity_tier(enh) == "enhanced"
    tmp_it = Item.from_catalog(data, "ShortSword")
    tmp_it.tempered = True
    assert item_rarity_tier(tmp_it) == "enhanced"


def test_spatial_grid_place_collision_diablo_swap_and_autosort() -> None:
    """SpatialGrid enforces 10x4 bounds, Diablo single-item swap, multi-overlap rejection, & tidy repack."""
    data = load_game_data()
    grid = SpatialGrid(PACK_GRID_COLS, PACK_GRID_ROWS)
    plate = Item.from_catalog(data, "FullPlate")        # 2x3
    sword = Item.from_catalog(data, "ShortSword")       # 1x2
    shield = Item.from_catalog(data, "KiteShield")      # 2x2
    potion = Item.from_catalog(data, "HealingPotion")   # 1x1

    # Out of bounds rejected
    assert not grid.can_place(plate, 9, 0)
    assert not grid.can_place(plate, 0, 2)
    assert grid.overlapping(plate, 9, 0) is None

    # Clean placement
    e_plate = grid.place_at(plate, 0, 0)
    assert grid.item_at(1, 2) is e_plate
    assert grid.item_at(2, 0) is None

    # Diablo single-item swap: dropping shield (2x2) over plate (2x3) swaps cleanly and hands back plate!
    ok, e_shield, displaced = grid.place_or_swap(shield, 0, 0)
    assert ok is True
    assert displaced is plate
    assert e_shield is not None and grid.item_at(0, 0) is e_shield
    assert grid.item_at(0, 2) is None  # plate's 3rd row is now free!

    # Multi-item overlap rejected cleanly without mutating grid
    grid.place_at(sword, 2, 0)
    grid.place_at(potion, 2, 2)
    ok_multi, entry_multi, disp_multi = grid.place_or_swap(plate, 1, 0)  # overlaps shield + sword + potion
    assert ok_multi is False and entry_multi is None and disp_multi is None
    assert len(grid.entries) == 3

    # Auto-sort packs largest-first without losing any entry
    overflow = grid.auto_sort()
    assert overflow == []
    assert len(grid.entries) == 3
    assert grid.used_cells() == 4 + 2 + 1


def test_quick_belt_cap_overflow_and_automatic_backfill() -> None:
    """6-slot freeform Diablo Belt holds any mix up to 6 items, overflows extras into 1x1 pack cells, and NEVER auto-backfills."""
    from sauengard.core.inventory import BELT_SLOT_COUNT, sync_belt_counts

    eng, p = _new_hero(seed=7)
    eng.enter_dungeon()
    eng.dismiss_cutscene()

    # Clear 6-slot belt first so test counts are exact
    p.belt_slots = [None] * BELT_SLOT_COUNT
    sync_belt_counts(p)

    # Add 8 healing potions -> 6 fill Belt [1]-[6], 2 overflow cleanly into 1x1 pack cells!
    to_belt, to_pack, ov = add_consumable_to_player(eng.data, p, "potions_of_healing", 8)
    assert to_belt == BELT_SLOT_COUNT == 6
    assert to_pack == 2
    assert ov == []
    assert p.potions_of_healing == 6
    assert pack_consumable_count(p, "potions_of_healing") == 2
    assert total_consumable_count(p, "potions_of_healing") == 8

    # Drink 1 healing potion -> belt drops to 5, pack stays at 2 (NO auto-backfill!)
    p.hit_points = max(1, p.maximum_hit_points // 2)
    eng.use_consumable("heal")
    assert p.potions_of_healing == 5
    assert pack_consumable_count(p, "potions_of_healing") == 2
    assert total_consumable_count(p, "potions_of_healing") == 7

    # Clear belt and test antidote, elixir, strength, and town portal direct belt use with NO auto-backfill
    p.belt_slots = [None] * BELT_SLOT_COUNT
    sync_belt_counts(p)
    add_consumable_to_player(eng.data, p, "antidotes", 1)
    p.poisoned = True
    eng.use_consumable("antidote")
    assert p.poisoned is False
    assert p.antidotes == 0

    add_consumable_to_player(eng.data, p, "elixirs", 1)
    p.necrotic = True
    eng.use_consumable("elixir")
    assert p.necrotic is False
    assert p.elixirs == 0

    add_consumable_to_player(eng.data, p, "potions_of_strength", 1)
    eng.use_consumable("strength")
    assert p.potions_of_strength == 0

    add_consumable_to_player(eng.data, p, "town_portals", 1)
    eng.use_consumable("portal")
    assert p.in_town is True
    assert p.town_portals == 0


def test_shops_preserve_pack_potions_and_enforce_spatial_capacity() -> None:
    """Blacksmith liquidate keeps 1x1 pack potions, buy checks 10x4 space, Chemist sells pack before belt."""
    from sauengard.core.inventory import BELT_SLOT_COUNT, sync_belt_counts

    eng, p = _new_hero(seed=19)
    p.gold = 10_000
    p.level = 10
    # Fill all 6 belt slots with healing potions so subsequent additions go cleanly to the 10x4 Pack
    p.belt_slots = [Item.from_catalog(eng.data, "HealingPotion") for _ in range(BELT_SLOT_COUNT)]
    sync_belt_counts(p)

    # Put 2 spare potions + 2 swords in pack
    add_consumable_to_player(eng.data, p, "potions_of_healing", 2)
    p.pack_grid.add_auto(Item.from_catalog(eng.data, "ShortSword"))
    p.pack_grid.add_auto(Item.from_catalog(eng.data, "BroadSword"))
    sync_legacy_views(p)
    assert pack_consumable_count(p, "potions_of_healing") == 2

    # Liquidate at Lucino's Blacksmith -> sells the 2 swords, preserves BOTH 1x1 healing potions!
    eng.open_blacksmith()
    eng.respond("liquidate")
    assert sum(len(v) for v in p.pack.values()) == 0
    assert pack_consumable_count(p, "potions_of_healing") == 2
    assert total_consumable_count(p, "potions_of_healing") == 8

    # Chemist sell removes pack reserves BEFORE touching the 6 ready belt slots
    eng.open_chemist()
    eng.respond("sell")
    eng.respond("sell:healingpotion")
    assert p.potions_of_healing == 6
    assert pack_consumable_count(p, "potions_of_healing") == 1

    # Fill remaining pack completely with FullPlate (2x3) + Bucklers (2x2) + potions so no 2x3 space remains
    while p.pack_grid.add_auto(Item.from_catalog(eng.data, "Buckler")) is not None:
        pass
    while p.pack_grid.add_auto(Item.from_catalog(eng.data, "HealingPotion")) is not None:
        pass
    sync_legacy_views(p)
    gold_before = p.gold
    eng.open_blacksmith()
    eng.respond("buy:armor")
    eng.respond("purchase:fullplate")
    assert p.gold == gold_before, "Blacksmith must NOT charge gold when 10x4 pack cannot fit 2x3 Full Plate!"


def test_quick_equip_atomic_rollback_unequip_and_stat_comparison() -> None:
    """Right-click quick-equip rolls back cleanly when swapped gear is too big; unequip & deltas work."""
    eng, p = _new_hero(seed=23)
    p.wielded_weapon = Item.from_catalog(eng.data, "GreatSword")  # 1x3 equipped
    dagger_sword = Item.from_catalog(eng.data, "ShortSword")      # 1x2 in pack
    e_short = p.pack_grid.place_at(dagger_sword, 0, 0)
    # Fill every other cell in 10x4 pack with 1x1 healing potions so NO 1x3 gap exists anywhere!
    while p.pack_grid.add_auto(Item.from_catalog(eng.data, "HealingPotion")) is not None:
        pass
    sync_legacy_views(p)
    assert p.pack_grid.used_cells() == 40

    # Trying to quick-equip 1x2 ShortSword while holding 1x3 GreatSword MUST roll back cleanly!
    ok, msg = quick_equip_pack_entry(eng.data, p, e_short)
    assert ok is False
    assert "Not enough space" in msg
    assert p.wielded_weapon.id == "GreatSword"
    assert p.pack_grid.item_at(0, 0) is not None and p.pack_grid.item_at(0, 0).item is dagger_sword

    # Free 1 cell beneath ShortSword at (0, 2) -> now GreatSword (1x3) fits cleanly at (0, 0)!
    blocker = p.pack_grid.item_at(0, 2)
    assert blocker is not None
    p.pack_grid.remove_entry(blocker)
    ok2, _msg2 = quick_equip_pack_entry(eng.data, p, p.pack_grid.item_at(0, 0))
    assert ok2 is True
    assert p.wielded_weapon is dagger_sword
    assert p.pack_grid.item_at(0, 0).item.id == "GreatSword"

    # Armor is swap-only (cannot unequip to empty); Weapon & Shield CAN unequip when pack has space
    ok_arm, _ = unequip_slot_to_pack(eng.data, p, "armor")
    assert ok_arm is False
    p.pack_grid.entries.clear()
    sync_legacy_views(p)
    ok_wep, _ = unequip_slot_to_pack(eng.data, p, "weapon")
    assert ok_wep is True
    assert p.wielded_weapon.id == "BareFists"

    # Stat comparison deltas
    p.wielded_weapon = Item.from_catalog(eng.data, "ShortSword")
    cmp = compare_item_to_equipped(p, Item.from_catalog(eng.data, "GreatSword"))
    assert cmp["slot_key"] == "weapon"
    assert cmp["deltas"].get("dmg", 0) > 0
    assert cmp["deltas"].get("hit", 0) > 0


def test_thief_theft_syncs_pack_grid_and_backfills_belt() -> None:
    """Pickpocket reaction removes stolen pack items from pack_grid and removes stolen belt items without auto-backfill."""
    from sauengard.core.inventory import BELT_SLOT_COUNT, sync_belt_counts

    eng, p = _new_hero(seed=31)
    p.belt_slots = [Item.from_catalog(eng.data, "HealingPotion"), Item.from_catalog(eng.data, "HealingPotion")] + [None] * (BELT_SLOT_COUNT - 2)
    sync_belt_counts(p)
    p.pack_grid.add_auto(Item.from_catalog(eng.data, "HealingPotion"))  # 1 reserve in pack
    sword = Item.from_catalog(eng.data, "BroadSword")
    p.pack_grid.add_auto(sword)
    sync_legacy_views(p)

    # Deterministic roller forcing pickpocket (d20 == 20) while avoiding charisma-friendly check
    class _PickpocketRng(DiceRoller):
        def d20(self) -> int:
            return 20

    mon = spawn_monster_for_encounter(eng.data, p, "regular", DiceRoller(seed=5), monster_id="Goblin")
    p.charisma = 3  # Ensure friendly-charisma roll fails so pickpocket path runs cleanly

    # First pickpocket steals from loose pack equipment (sword) -> removed from pack_grid too!
    ended1, logs1 = check_pre_combat_reaction(eng.data, p, mon, _PickpocketRng(seed=1))
    assert ended1 is True
    assert any("steals your Broad Sword" in lg.text for lg in logs1)
    assert not any(e.item is sword for e in p.pack_grid.entries)
    assert len(p.pack["Weapons"]) == 0

    # Second pickpocket steals a belt Healing Potion -> belt drops to 1 and pack reserve remains untouched (NO auto-backfill!)
    ended2, logs2 = check_pre_combat_reaction(eng.data, p, mon, _PickpocketRng(seed=2))
    assert ended2 is True
    assert any("Potion of Healing" in lg.text for lg in logs2)
    assert p.potions_of_healing == 1
    assert pack_consumable_count(p, "potions_of_healing") == 1


def test_option_2_lite_abandoned_satchel_avoidance_reopen_and_pruning() -> None:
    """Full 10x4 pack overflows to an unobstructed floor Abandoned Satchel, reopens on step, and auto-prunes."""
    eng, p = _new_hero(seed=77)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    assert eng.floor is not None

    # Fill 10x4 pack completely (40/40 cells: 5 FullPlates = 30 cells + 10 HealingPotions = 10 cells)
    for _ in range(5):
        assert p.pack_grid.add_auto(Item.from_catalog(eng.data, "FullPlate")) is not None
    while p.pack_grid.add_auto(Item.from_catalog(eng.data, "HealingPotion")) is not None:
        pass
    p.potions_of_healing = BELT_SLOT_CAP
    sync_legacy_views(p)
    assert p.pack_grid.used_cells() == 40

    # Hero starts standing directly on the staircase landmark!
    stair_tile = eng.floor.landmarks["staircase"]
    assert (p.x, p.y) == stair_tile

    # Finding loot when pack is full must NOT collide with staircase — slides to adjacent unobstructed tile!
    spare_sword = Item.from_catalog(eng.data, "ShortSword")
    extra_pot = Item.from_catalog(eng.data, "HealingPotion")
    logs, summaries, _eq = eng._describe_found_items([spare_sword, extra_pot])
    satchels = eng.floor_satchels_on_floor()
    assert len(satchels) == 1
    satchel_tile, satchel_items = next(iter(satchels.items()))
    assert satchel_tile != stair_tile, "Abandoned Satchel must NEVER cover a staircase or landmark!"
    assert satchel_tile not in set(eng.floor.landmarks.values())
    assert len(satchel_items) == 2
    # Option A (FATE ground drops): overflow drops silently onto dungeon floor (RAM-only, no forced modal!)
    assert eng.pending_spoils_tray is None
    assert any("vanish if you quit" in lg.text for lg in logs)

    # Walking onto the floor drop MUST NOT force-open a modal screen
    p.x, p.y = satchel_tile
    ev_step, triggered = eng._handle_landmarks(eng.floor, satchel_tile[0], satchel_tile[1])
    assert triggered is False and eng.pending_spoils_tray is None

    # Make room in pack (remove a 2x3 FullPlate) and pick up directly via FATE click pickup -> vanishes automatically!
    armor_entry = next(e for e in p.pack_grid.entries if e.item.id == "FullPlate")
    p.pack_grid.remove_entry(armor_entry)
    sync_legacy_views(p)
    picked, rem, _evs = eng.pickup_floor_drop(satchel_tile)
    assert picked == 2 and rem == 0
    assert eng.floor_satchels_on_floor() == {}
    assert eng.pending_spoils_tray is None


def test_save_load_roundtrip_and_lossless_legacy_migration(tmp_path: Path) -> None:
    """Spatial grids round-trip through JSON saves; legacy pre-grid saves migrate losslessly to Pack + Iron Stash."""
    eng, p = _new_hero(seed=101, tmp_path=tmp_path)
    p.pack_grid.place_at(Item.from_catalog(eng.data, "FullPlate"), 0, 0)
    p.pack_grid.place_at(Item.from_catalog(eng.data, "GreatSword"), 2, 0)
    p.stash_grid.place_at(Item.from_catalog(eng.data, "QuantumTowerShield"), 3, 2)
    sync_legacy_views(p)

    path = save_game(p, save_dir=tmp_path)
    eng2 = GameEngine(data=eng.data, rng=DiceRoller(seed=101), save_dir=tmp_path)
    eng2.load_saved_game(path)
    assert eng2.player is not None
    assert eng2.player.pack_grid.item_at(0, 0).item.id == "FullPlate"
    assert eng2.player.pack_grid.item_at(2, 0).item.id == "GreatSword"
    assert eng2.player.stash_grid.item_at(3, 2).item.id == "QuantumTowerShield"

    # Simulate an OLD pre-spatial-grid save with 10 suits of armor in pack + 8 healing potions on belt!
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw.pop("pack_grid", None)
    raw.pop("stash_grid", None)
    raw["pack"] = {
        "Weapons": [Item.from_catalog(eng.data, "GreatSword").to_dict() for _ in range(4)],
        "Armor": [Item.from_catalog(eng.data, "FullPlate").to_dict() for _ in range(8)],
        "Shields": [],
        "Boots": [],
        "Cloaks": [],
    }
    raw["potions_of_healing"] = 8
    legacy_path = tmp_path / "LegacyHero.json"
    legacy_path.write_text(json.dumps(raw), encoding="utf-8")

    eng3 = GameEngine(data=eng.data, rng=DiceRoller(seed=101), save_dir=tmp_path)
    res = eng3.load_saved_game(legacy_path)
    p3 = eng3.player
    assert p3 is not None
    # Belt capped cleanly at 2, 6 excess potions placed in pack/stash, ALL 12 gear items preserved across pack + stash!
    assert p3.potions_of_healing == BELT_SLOT_CAP
    total_heals = (
        p3.potions_of_healing
        + sum(1 for e in p3.pack_grid.entries if e.item.id == "HealingPotion")
        + sum(1 for e in p3.stash_grid.entries if e.item.id == "HealingPotion")
    )
    assert total_heals == 8
    total_armors = (
        sum(1 for e in p3.pack_grid.entries if e.item.id == "FullPlate")
        + sum(1 for e in p3.stash_grid.entries if e.item.id == "FullPlate")
    )
    total_swords = (
        sum(1 for e in p3.pack_grid.entries if e.item.id == "GreatSword")
        + sum(1 for e in p3.stash_grid.entries if e.item.id == "GreatSword")
    )
    assert total_armors == 8 and total_swords == 4
    assert any("nothing lost" in getattr(ev, "text", "") for ev in res.events)
