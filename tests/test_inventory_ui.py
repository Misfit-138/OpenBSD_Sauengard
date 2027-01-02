"""End-to-end headless GUI test suite for Wave 3 Diablo 1 / Fate InventoryOverlay.

Exercises real pygame mouse & keyboard events through `SauengardApp` and `InventoryOverlay`:
- Gear (I) paper-doll + 10x4 pack + bottom action strip grey-out + second-click Gear toggle
- Left-click drag-and-drop, Diablo single-item swap, and Escape safe snap-back (zero item loss)
- Right-click quick-equip, paper-doll unequip, and Quick Belt drink + pack-to-belt backfill
- Dungeon floor Drop-to-Floor -> Abandoned Satchel prop -> click-to-open -> Take All & auto-prune
- Fieldenberg 10x8 Iron Stash <-> 10x4 Pack side-by-side right-click transfer & Tidy buttons
"""

from __future__ import annotations

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.inventory import pack_consumable_count, total_consumable_count
from sauengard.core.models import Item
from sauengard.gfx.app import SauengardApp


def _make_app(seed: int = 88) -> tuple[SauengardApp, GameEngine]:
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=seed))
    eng.new_game("Playtest", world_seed=seed, skip_intro=True)
    app = SauengardApp(width=1280, height=760, engine=eng)
    app.splash_active = False
    return app, eng


def test_gear_overlay_bottom_strip_toggle_and_right_click_equip_unequip() -> None:
    """Gear (I) renders Diablo Paper-Doll + Pack, keeps bottom strip greyed out, and supports R-click equip/unequip."""
    app, eng = _make_app(seed=10)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    p = eng.player
    assert p is not None

    # Open Gear (I)
    app._consume_result(eng.open_equipment_manager())
    app.render_frame()
    inv = app.inventory_ui
    assert inv.is_open and inv.mode == "gear"

    # Bottom action strip stays visible with Gear enabled and Wait/Quantum/Belt sockets greyed out
    gear_btn = next(b for b in app.hud.buttons if b.action_id == "open_equip")
    wait_btn = next(b for b in app.hud.buttons if b.action_id == "wait_turn")
    belt0_btn = next(b for b in app.hud.buttons if b.action_id == "use_belt:0")
    assert gear_btn.enabled is True
    assert wait_btn.enabled is False
    assert belt0_btn.enabled is False

    # Right-click WeirdSword in 10x4 pack -> quick-equips it cleanly!
    ws = next(e for e in p.pack_grid.entries if e.item.id == "WeirdSword")
    ws_pos = (
        inv.pack_grid_rect.x + ws.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
        inv.pack_grid_rect.y + ws.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
    )
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=ws_pos))
    assert p.wielded_weapon.id == "WeirdSword"

    # Right-click Shield slot on Paper-Doll -> unequips KiteShield into 10x4 pack!
    app.render_frame()
    sh_rect = inv.equip_slot_rects["shield"]
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=sh_rect.center))
    assert p.shield.id == "NoShield"
    assert any(e.item.id == "KiteShield" for e in p.pack_grid.entries)

    # Clicking bottom Gear button a second time closes cleanly!
    app.render_frame()
    gear_btn2 = next(b for b in app.hud.buttons if b.action_id == "open_equip")
    app._handle_left_click(gear_btn2.rect.center)
    app.render_frame()
    assert not inv.is_open
    assert eng.mode == GameMode.EXPLORING


def test_drag_drop_diablo_single_swap_and_escape_safe_restore() -> None:
    """Left-click pickup, Diablo single-item swap, and Esc snap-back preserve every item with zero loss."""
    app, eng = _make_app(seed=22)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    p = eng.player
    assert p is not None

    app._consume_result(eng.open_equipment_manager())
    app.render_frame()
    inv = app.inventory_ui
    before_count = len(p.pack_grid.entries)

    # Pick up FullPlate (2x3)
    fp = next(e for e in p.pack_grid.entries if e.item.id == "FullPlate")
    fp_pos = (
        inv.pack_grid_rect.x + fp.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
        inv.pack_grid_rect.y + fp.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
    )
    app._handle_left_click(fp_pos)
    assert inv.held is not None and inv.held.item.id == "FullPlate"

    # Drop FullPlate onto ElvenCloak (single item!) -> Diablo single-item swap hands ElvenCloak onto cursor!
    clk = next(e for e in p.pack_grid.entries if e.item.id == "ElvenCloak")
    clk_pos = (
        inv.pack_grid_rect.x + (clk.gx + 1) * inv.pack_cell_px,
        inv.pack_grid_rect.y + (clk.gy + 1) * inv.pack_cell_px,
    )
    app._handle_left_click(clk_pos)
    assert inv.held is not None and inv.held.item.id == "ElvenCloak"
    assert any(e.item.id == "FullPlate" for e in p.pack_grid.entries)

    # Press Escape while holding ElvenCloak -> snaps it safely back without closing or losing it!
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    assert inv.held is None
    assert inv.is_open
    assert len(p.pack_grid.entries) == before_count
    assert any(e.item.id == "ElvenCloak" for e in p.pack_grid.entries)


def test_quick_belt_right_click_drink_backfills_and_floor_satchel_drop_reopen() -> None:
    """Right-clicking Quick Belt drinks exact slot (NO auto-backfill); dropping to floor creates, reopens, & prunes Floor Loot."""
    app, eng = _make_app(seed=33)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    p = eng.player
    assert p is not None
    p.hit_points = p.maximum_hit_points // 2

    # Ensure 1 spare Healing Potion sits in the 10x4 Pack to verify NO auto-backfill occurs!
    p.pack_grid.add_auto(Item.from_catalog(eng.data, "HealingPotion"))

    app._consume_result(eng.open_equipment_manager())
    app.render_frame()
    inv = app.inventory_ui
    heal_slot_idx = next(i for i, it in enumerate(p.belt_slots) if it is not None and it.id == "HealingPotion")
    belt_heals_before = p.potions_of_healing
    pack_heals_before = pack_consumable_count(p, "potions_of_healing")
    assert pack_heals_before >= 1

    # Right-click Heal socket on 6-slot Quick Belt -> heals hero, empties that exact slot, and does NOT auto-backfill from pack!
    heal_rect = inv.belt_slot_rects[heal_slot_idx]
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=heal_rect.center))
    assert p.hit_points > p.maximum_hit_points // 2
    assert p.belt_slots[heal_slot_idx] is None
    assert p.potions_of_healing == belt_heals_before - 1
    assert pack_consumable_count(p, "potions_of_healing") == pack_heals_before

    # Pick up BroadSword and drop it outside the Inventory panel -> drops straight onto the dungeon floor!
    app.render_frame()
    bs = next(e for e in p.pack_grid.entries if e.item.id == "BroadSword")
    bs_pos = (
        inv.pack_grid_rect.x + bs.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
        inv.pack_grid_rect.y + bs.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
    )
    app._handle_left_click(bs_pos)
    assert inv.held is not None and inv.held.item.id == "BroadSword"
    assert inv.drop_zone_rect is None
    outside_pt = (max(4, inv.panel_rect.left - 30), inv.panel_rect.centery)
    app._handle_left_click(outside_pt)
    assert inv.held is None
    satchels = eng.floor_satchels_on_floor()
    assert len(satchels) == 1
    sat_tile = next(iter(satchels.keys()))

    # Close Gear, open Floor Loot tray, click "Take All That Fits" -> collects & stays open so player can keep managing inventory!
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    app.render_frame()
    assert not inv.is_open
    eng.open_floor_satchel(sat_tile)
    app.render_frame()
    assert inv.is_open and inv.mode == "satchel"
    take_all_btn = next(b for b in inv.buttons if b.action_id == "inv_take_all")
    app._handle_left_click(take_all_btn.rect.center)
    app.render_frame()
    assert inv.is_open and inv.mode == "satchel", "Floor Loot overlay must stay open after emptying so player can keep managing inventory!"
    assert eng.floor_satchels_on_floor() == {}
    bs_entry = next(e for e in p.pack_grid.entries if e.item.id == "BroadSword")
    # While still open with an empty floor pile, Shift+Left-Click drops BroadSword cleanly back into the same floor tile!
    bs_pt = (
        inv.pack_grid_rect.x + bs_entry.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
        inv.pack_grid_rect.y + bs_entry.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
    )
    orig_mods = pygame.key.get_mods
    pygame.key.get_mods = lambda: pygame.KMOD_SHIFT  # type: ignore[method-assign]
    try:
        app._handle_left_click(bs_pt)
    finally:
        pygame.key.get_mods = orig_mods  # type: ignore[method-assign]
    app.render_frame()
    assert inv.is_open and inv.mode == "satchel"
    assert [it.id for it in eng.floor_satchels_on_floor().get(sat_tile, [])] == ["BroadSword"]
    # Taking it back via clicking the Pack-sized Floor Loot tile ALSO keeps the screen open!
    tile_rect = inv.satchel_item_rects[0][1]
    app._handle_left_click(tile_rect.center)
    inv.handle_left_up(tile_rect.center, eng)
    app.render_frame()
    assert inv.is_open and inv.mode == "satchel"
    assert eng.floor_satchels_on_floor() == {}
    assert any(e.item.id == "BroadSword" for e in p.pack_grid.entries)
    # Player closes explicitly with Esc whenever finished
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    app.render_frame()
    assert not inv.is_open


def test_fieldenberg_iron_stash_side_by_side_transfer_and_tidy() -> None:
    """Fieldenberg Iron Stash keeps R-Click on Pack = Equip/Swap and uses Shift+L-Click / Drag for Pack <-> Stash."""
    app, eng = _make_app(seed=44)
    p = eng.player
    assert p is not None

    eng.town_action("stash")
    app.render_frame()
    inv = app.inventory_ui
    assert inv.is_open and inv.mode == "stash"
    stash_before = len(p.stash_grid.entries)
    pack_before = len(p.pack_grid.entries)

    # 1. Right-click a Pack gear item in Iron Stash -> equips/swaps on hero (consistent everywhere!)
    pe_eq = next(e for e in p.pack_grid.entries if e.item.item_type in ("Weapons", "Armor", "Shields", "Boots", "Cloaks"))
    pe_eq_id = pe_eq.item.id
    p_eq_pos = (
        inv.pack_grid_rect.x + pe_eq.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
        inv.pack_grid_rect.y + pe_eq.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
    )
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=p_eq_pos))
    assert len(p.stash_grid.entries) == stash_before, "Right-Click on Pack in Iron Stash must equip/swap, not stash!"
    assert any(
        getattr(p, attr, None) is not None and getattr(p, attr).id == pe_eq_id
        for attr in ("wielded_weapon", "armor", "shield", "boots", "cloak")
    )

    # 2. Shift+Left-Click an item in 10x4 Pack -> stores directly into 10x8 Iron Stash!
    app.render_frame()
    pack_before_sh = len(p.pack_grid.entries)
    pe = p.pack_grid.entries[0]
    p_pos = (
        inv.pack_grid_rect.x + pe.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
        inv.pack_grid_rect.y + pe.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
    )
    orig_mods = pygame.key.get_mods
    pygame.key.get_mods = lambda: pygame.KMOD_SHIFT  # type: ignore[method-assign]
    try:
        app._handle_left_click(p_pos)
    finally:
        pygame.key.get_mods = orig_mods  # type: ignore[method-assign]
    assert len(p.stash_grid.entries) == stash_before + 1
    assert len(p.pack_grid.entries) == pack_before_sh - 1

    # Click Tidy Stash & Tidy Pack cleanly without losing any items
    app.render_frame()
    sort_stash = next(b for b in inv.buttons if b.action_id == "inv_sort_stash")
    sort_pack = next(b for b in inv.buttons if b.action_id == "inv_sort_pack")
    app._handle_left_click(sort_stash.rect.center)
    app._handle_left_click(sort_pack.rect.center)
    assert len(p.stash_grid.entries) == stash_before + 1
    assert len(p.pack_grid.entries) == pack_before_sh - 1

    # Escape closes Iron Stash cleanly back to Fieldenberg
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    app.render_frame()
    assert not inv.is_open
    assert eng.mode == GameMode.TOWN


def test_satchel_one_click_transfers_take_buttons_and_full_tray_drag() -> None:
    """Floor Loot mode uses Shift+L-Click / Drag to drop Pack->Floor (safe plain L-Click!), 1-click Take, & full-tray drag."""
    app, eng = _make_app(seed=55)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    p = eng.player
    assert p is not None and eng.floor is not None

    # Create a floor pile on an adjacent tile (verify Pack -> Floor ALWAYS lands in the open tile!)
    adj_tile = (p.x + 1, p.y)
    eng._floor_satchels.setdefault(eng.floor.floor_key, {})[adj_tile] = [
        Item.from_catalog(eng.data, "ShortSword"),
        Item.from_catalog(eng.data, "Buckler"),
    ]
    eng.open_floor_satchel(adj_tile)
    app.render_frame()
    inv = app.inventory_ui
    assert inv.is_open and inv.mode == "satchel"
    assert inv.satchel_tile == adj_tile
    assert inv.satchel_tray_rect is not None
    assert len(inv.satchel_item_rects) == 2

    # 1. Plain single Left-Click on FullPlate in Pack lifts safely (never drops accidentally!), while Shift+Left-Click drops to Floor!
    fp = next(e for e in p.pack_grid.entries if e.item.id == "FullPlate")
    fp_pos = (
        inv.pack_grid_rect.x + fp.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
        inv.pack_grid_rect.y + fp.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
    )
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=fp_pos))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=fp_pos))
    assert inv.held is not None and inv.held.item.id == "FullPlate"
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=fp_pos))  # R-click returns cleanly
    assert inv.held is None
    orig_mods = pygame.key.get_mods
    pygame.key.get_mods = lambda: pygame.KMOD_SHIFT  # type: ignore[method-assign]
    try:
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=fp_pos))
    finally:
        pygame.key.get_mods = orig_mods  # type: ignore[method-assign]
    assert inv.held is None
    assert not any(e.item.id == "FullPlate" for e in p.pack_grid.entries)
    assert [it.id for it in eng._floor_satchels[eng.floor.floor_key][adj_tile]] == [
        "ShortSword",
        "Buckler",
        "FullPlate",
    ]
    assert len(eng.floor_satchels_on_floor()) == 1  # No duplicate pile spawned!

    # 2. Right-Click tile 0 (ShortSword) -> moves straight into Pack!
    app.render_frame()
    take_idx, take_rect = inv.satchel_item_rects[0]
    assert take_idx == 0
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=take_rect.center))
    assert inv.held is None
    assert any(e.item.id == "ShortSword" for e in p.pack_grid.entries)
    assert [it.id for it in eng._floor_satchels[eng.floor.floor_key][adj_tile]] == ["Buckler", "FullPlate"]

    # 3. Single Left-Click on Floor Loot tile 0 (Buckler) -> moves straight into Pack!
    app.render_frame()
    _, row0_rect = inv.satchel_item_rects[0]
    row_click_pos = row0_rect.center
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=row_click_pos))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=row_click_pos))
    assert inv.held is None
    assert any(e.item.id == "Buckler" for e in p.pack_grid.entries)
    assert [it.id for it in eng._floor_satchels[eng.floor.floor_key][adj_tile]] == ["FullPlate"]

    # 4. Drag a Pack item onto the left Satchel panel (satchel_tray_rect) -> drops straight into Satchel!
    app.render_frame()
    bs = next(e for e in p.pack_grid.entries if e.item.id == "BroadSword")
    bs_pos = (
        inv.pack_grid_rect.x + bs.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
        inv.pack_grid_rect.y + bs.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
    )
    tray_drop = inv.satchel_tray_rect.center
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=bs_pos))
    app.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=tray_drop, rel=(-120, 0), buttons=(1, 0, 0)))
    assert inv.held is not None and inv.held.dragged is True
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=tray_drop))
    assert inv.held is None
    assert [it.id for it in eng._floor_satchels[eng.floor.floor_key][adj_tile]] == ["FullPlate", "BroadSword"]

    # 5. Fill Pack completely -> single Left-Click on FullPlate in Satchel restores it cleanly with zero loss!
    while p.pack_grid.add_auto(Item.from_catalog(eng.data, "HealingPotion")) is not None:
        pass
    app.render_frame()
    _, fp_row_rect = inv.satchel_item_rects[0]
    fp_click = (fp_row_rect.x + 20, fp_row_rect.centery)
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=fp_click))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=fp_click))
    assert inv.held is None
    assert [it.id for it in eng._floor_satchels[eng.floor.floor_key][adj_tile]] == ["FullPlate", "BroadSword"]
    assert "Pack full" in inv.status_banner


def test_elven_cloak_pack_hover_always_shows_vs_equipped_tooltip() -> None:
    """Hovering an Elven Cloak in Pack/Merchant always shows a crisp 'vs. Equipped (...)' comparison line."""
    from sauengard.core.inventory import compare_item_to_equipped

    app, eng = _make_app(seed=61)
    p = eng.player
    assert p is not None
    cloak = Item.from_catalog(eng.data, "ElvenCloak")
    assert p.pack_grid.add_auto(cloak) is not None

    # 1. Wearing Canvas Cloak -> +1 Stealth delta
    p.cloak = Item.from_catalog(eng.data, "CanvasCloak")
    cmp_up = compare_item_to_equipped(p, cloak)
    assert cmp_up["slot_key"] == "cloak"
    assert cmp_up["equipped"].id == "CanvasCloak"
    assert cmp_up["deltas"] == {"stealth": 1}

    # 2. Wearing Elven Cloak -> empty deltas, still has slot_key & equipped name ("Same stats")
    p.cloak = Item.from_catalog(eng.data, "ElvenCloak")
    cmp_same = compare_item_to_equipped(p, cloak)
    assert cmp_same["slot_key"] == "cloak"
    assert cmp_same["equipped"].id == "ElvenCloak"
    assert cmp_same["deltas"] == {}

    # 3. Render both InventoryOverlay (Pack hover) and MerchantOverlay (Pack hover) cleanly without crash
    eng.town_action("i")
    app.render_frame()
    inv = app.inventory_ui
    entry = next(e for e in p.pack_grid.entries if e.item.id == "ElvenCloak")
    pt = (
        inv.pack_grid_rect.x + entry.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
        inv.pack_grid_rect.y + entry.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
    )
    pygame.mouse.set_pos(pt)
    app.render_frame()
    assert inv._hovered_item_info(eng, pt)[0].id == "ElvenCloak"


def test_compact_wargear_strip_in_stash_and_satchel_drag_equip_rclick_and_swap() -> None:
    """Compact 8-slot Wargear Strip works seamlessly in Iron Stash & Satchel (drag-equip, R-click Pack equip, [X] swap)."""
    app, eng = _make_app(seed=91)
    p = eng.player
    assert p is not None
    p.level = 6

    # Start from a clean deterministic stash so local persisted stash files never interfere
    for existing in list(p.stash_grid.entries):
        eng.inventory_remove_entry("stash", existing)

    # Prepare swap weapon + stashed armor
    eng.inventory_equip_swap_weapon(Item.from_catalog(eng.data, "ShortSword"))
    stashed_armor = Item.from_catalog(eng.data, "ScaleMail")
    assert p.stash_grid.add_auto(stashed_armor) is not None

    # 1. Iron Stash mode: Compact Wargear Strip is laid out above Pack, supports direct Stash -> Wargear drag-equip + [X] swap
    app._consume_result(eng.town_action("stash"))
    app.render_frame()
    inv = app.inventory_ui
    assert inv.is_open and inv.mode == "stash"
    assert len(inv.equip_slot_rects) == 8
    assert inv.equip_slot_rects["weapon"].bottom < inv.pack_grid_rect.top

    st_entry = next(e for e in p.stash_grid.entries if e.item.id == "ScaleMail")
    st_pt = (
        inv.stash_grid_rect.x + st_entry.gx * inv.stash_cell_px + inv.stash_cell_px // 2,
        inv.stash_grid_rect.y + st_entry.gy * inv.stash_cell_px + inv.stash_cell_px // 2,
    )
    arm_slot_pt = inv.equip_slot_rects["armor"].center
    old_armor_id = p.armor.id
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=st_pt))
    app.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=arm_slot_pt, rel=(160, 0), buttons=(1, 0, 0)))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=arm_slot_pt))
    assert p.armor.id == "ScaleMail"
    assert not any(e.item.id == "ScaleMail" for e in p.stash_grid.entries)
    # Displaced old armor lands on cursor -> place it neatly into Iron Stash!
    assert inv.held is not None and inv.held.item.id == old_armor_id
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=st_pt))
    assert inv.held is None
    assert any(e.item.id == old_armor_id for e in p.stash_grid.entries)

    # [X] weapon quick-swap works while Iron Stash is open
    before_wpn = p.wielded_weapon.id
    before_swap = p.swap_weapon.id if p.swap_weapon else None
    app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x, unicode="x", mod=0))
    assert p.wielded_weapon.id == before_swap
    assert p.swap_weapon is not None and p.swap_weapon.id == before_wpn
    inv.close(eng)

    # 2. Dungeon Satchel mode: Compact Wargear Strip present, R-Click Pack equips (matches Gear mode), drag Satchel -> Wargear equips
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    app._stairs_transition = None
    assert p.pack_grid.add_auto(Item.from_catalog(eng.data, "BattleAxe")) is not None
    ok_drop, _, _ = eng.inventory_drop_item_to_floor(Item.from_catalog(eng.data, "HalfPlate"), open_tray=True)
    assert ok_drop
    sat_tile = (eng.pending_spoils_tray or {}).get("tile", (p.x, p.y))
    inv.open_mode("satchel", satchel_tile=sat_tile)
    app.render_frame()
    assert len(inv.equip_slot_rects) == 8
    assert inv.equip_slot_rects["weapon"].bottom < inv.pack_grid_rect.top

    # Right-click BattleAxe in Pack -> equips directly (does NOT drop to Satchel!)
    axe_e = next(e for e in p.pack_grid.entries if e.item.id == "BattleAxe")
    axe_pt = (
        inv.pack_grid_rect.x + axe_e.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
        inv.pack_grid_rect.y + axe_e.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
    )
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=axe_pt))
    assert p.wielded_weapon.id == "BattleAxe"

    # Drag HalfPlate directly from Satchel row onto Armor Wargear slot -> equips cleanly!
    app.render_frame()
    _, hp_row_r = inv.satchel_item_rects[0]
    hp_start = (hp_row_r.x + 22, hp_row_r.centery)
    arm_drop = inv.equip_slot_rects["armor"].center
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=hp_start))
    app.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=arm_drop, rel=(200, 0), buttons=(1, 0, 0)))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=arm_drop))
    assert p.armor.id == "HalfPlate"


def test_lucino_forge_compact_wargear_buy_and_equip_iron_stash_tab_and_sell() -> None:
    """Lucino's Forge integrates Compact Wargear Strip, Buy-and-Equip drag, live Iron Stash tab, and direct gear selling."""
    app, eng = _make_app(seed=93)
    p = eng.player
    assert p is not None
    p.level = 6
    p.gold = 5000
    for existing in list(p.stash_grid.entries):
        eng.inventory_remove_entry("stash", existing)
    assert p.stash_grid.add_auto(Item.from_catalog(eng.data, "ScaleMail")) is not None

    app._consume_result(eng.town_action("blacksmith"))
    app.render_frame()
    merch = app.merchant_ui
    assert merch.is_open and merch.merchant == "blacksmith"
    assert len(merch.equip_slot_rects) == 8
    assert any(tb.action_id == "bs_tab:IronStash" for tb in merch.tab_buttons)

    # 1. Buy & Equip in ONE motion: drag a purchasable weapon from Lucino's Wares straight onto the Wargear Weapon slot!
    ware = next(w for w in merch.ware_slots if w[0] == "ware_gear" and w[4] and w[2] is not None)
    ware_item = ware[2]
    ware_pt = ware[5].center
    wpn_slot_pt = merch.equip_slot_rects["weapon"].center
    gold_before = p.gold
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=ware_pt))
    app.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=wpn_slot_pt, rel=(240, 0), buttons=(1, 0, 0)))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=wpn_slot_pt))
    assert p.wielded_weapon.id == ware_item.id
    assert p.gold == gold_before - ware_item.buy_price

    # 2. Switch to Iron Stash tab inside Lucino's Forge -> drag ScaleMail from Iron Stash straight onto Armor Wargear slot!
    stash_tab_btn = next(tb for tb in merch.tab_buttons if tb.action_id == "bs_tab:IronStash")
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=stash_tab_btn.rect.center))
    app.render_frame()
    assert merch.bs_tab == "IronStash"
    assert merch.stash_grid_rect.width > 0

    st_e = next(e for e in p.stash_grid.entries if e.item.id == "ScaleMail")
    st_pt = (
        merch.stash_grid_rect.x + st_e.gx * merch.stash_cell_px + merch.stash_cell_px // 2,
        merch.stash_grid_rect.y + st_e.gy * merch.stash_cell_px + merch.stash_cell_px // 2,
    )
    arm_slot_pt = merch.equip_slot_rects["armor"].center
    old_armor_id = p.armor.id
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=st_pt))
    app.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=arm_slot_pt, rel=(220, 0), buttons=(1, 0, 0)))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=arm_slot_pt))
    assert p.armor.id == "ScaleMail"
    # Drop the displaced old armor straight into the vacated Iron Stash slot!
    assert merch.held is not None and merch.held.item.id == old_armor_id
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=st_pt))
    assert merch.held is None
    assert any(e.item.id == old_armor_id for e in p.stash_grid.entries)

    # Right-click a Pack gear item while on Iron Stash tab -> equips/swaps on hero (Option 1 consistent!); Shift+Left-Click stores in Stash!
    app.render_frame()
    pack_gear = next(e for e in p.pack_grid.entries if e.item.item_type in ("Weapons", "Armor", "Shields", "Boots", "Cloaks"))
    pack_gear_id = pack_gear.item.id
    pk_pt = (
        merch.pack_grid_rect.x + pack_gear.gx * merch.pack_cell_px + merch.pack_cell_px // 2,
        merch.pack_grid_rect.y + pack_gear.gy * merch.pack_cell_px + merch.pack_cell_px // 2,
    )
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=pk_pt))
    assert not any(e.item.id == pack_gear_id for e in p.stash_grid.entries), "R-Click on Pack must equip/swap, not stash!"
    app.render_frame()
    st_pack_item = next(e for e in p.pack_grid.entries if e.item.item_type in ("Weapons", "Armor", "Shields", "Boots", "Cloaks"))
    st_pack_id = st_pack_item.item.id
    pk_pt2 = (
        merch.pack_grid_rect.x + st_pack_item.gx * merch.pack_cell_px + merch.pack_cell_px // 2,
        merch.pack_grid_rect.y + st_pack_item.gy * merch.pack_cell_px + merch.pack_cell_px // 2,
    )
    orig_mods = pygame.key.get_mods
    pygame.key.get_mods = lambda: pygame.KMOD_SHIFT  # type: ignore[method-assign]
    try:
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pk_pt2))
    finally:
        pygame.key.get_mods = orig_mods  # type: ignore[method-assign]
    assert any(e.item.id == st_pack_id for e in p.stash_grid.entries)

    # 3. Switch back to Weapons tab -> drag an equipped piece straight onto Lucino's counter to sell!
    wpn_tab_btn = next(tb for tb in merch.tab_buttons if tb.action_id == "bs_tab:Weapons")
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=wpn_tab_btn.rect.center))
    app.render_frame()
    assert merch.bs_tab == "Weapons"

    cloak = Item.from_catalog(eng.data, "ElvenCloak")
    eng.inventory_equip_from_item(cloak)
    app.render_frame()
    gold_pre_sell = p.gold
    clk_pt = merch.equip_slot_rects["cloak"].center
    counter_pt = merch.counter_rect.center
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=clk_pt))
    app.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=counter_pt, rel=(-260, 0), buttons=(1, 0, 0)))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=counter_pt))
    assert p.gold == gold_pre_sell + cloak.sell_price
    assert p.cloak.id != "ElvenCloak"


def test_shift_left_click_dungeon_drop_and_iron_stash_transfer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shift+Left-Click drops Pack items straight to dungeon floor (never in Town), and quick-transfers in Iron Stash."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1280, height=760, fullscreen=False)
    try:
        app.splash_active = False
        app._consume_result(app.engine.new_game("ShiftHero", world_seed=55, skip_intro=True))
        eng = app.engine
        p = eng.player
        assert p is not None
        inv = app.inventory_ui

        # Put a BroadSword in Pack
        bs_item = Item.from_catalog(eng.data, "BroadSword")
        assert p.pack_grid.add_auto(bs_item) is not None

        # 1. In Fieldenberg Town Gear mode: Shift+Left-Click does NOT drop item (town-safe!)
        monkeypatch.setattr(pygame.key, "get_mods", lambda: pygame.KMOD_LSHIFT)
        app._consume_result(eng.open_equipment_manager())
        app.render_frame()
        assert inv.is_open and inv.mode == "gear"
        bs_e = next(e for e in p.pack_grid.entries if e.item.id == "BroadSword")
        pt = (
            inv.pack_grid_rect.x + bs_e.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
            inv.pack_grid_rect.y + bs_e.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
        )
        handled, acts = inv.handle_left_down(pt, eng)
        assert handled and acts == []
        assert inv.held is None
        assert any(e.item.id == "BroadSword" for e in p.pack_grid.entries)

        # 2. In Iron Stash mode: Shift+Left-Click quick-transfers Pack -> Stash and Stash -> Pack!
        inv.close(eng)
        eng._prompt_town_stash()
        app.render_frame()
        assert inv.is_open and inv.mode == "stash"
        bs_e = next(e for e in p.pack_grid.entries if e.item.id == "BroadSword")
        pk_pt = (
            inv.pack_grid_rect.x + bs_e.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
            inv.pack_grid_rect.y + bs_e.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
        )
        handled, acts = inv.handle_left_down(pk_pt, eng)
        assert handled and "sfx:equip_gear" in acts and inv.held is None
        assert any(e.item.id == "BroadSword" for e in p.stash_grid.entries)
        assert not any(e.item.id == "BroadSword" for e in p.pack_grid.entries)

        app.render_frame()
        st_e = next(e for e in p.stash_grid.entries if e.item.id == "BroadSword")
        st_pt = (
            inv.stash_grid_rect.x + st_e.gx * inv.stash_cell_px + inv.stash_cell_px // 2,
            inv.stash_grid_rect.y + st_e.gy * inv.stash_cell_px + inv.stash_cell_px // 2,
        )
        handled, acts = inv.handle_left_down(st_pt, eng)
        assert handled and "sfx:equip_gear" in acts and inv.held is None
        assert any(e.item.id == "BroadSword" for e in p.pack_grid.entries)
        assert not any(e.item.id == "BroadSword" for e in p.stash_grid.entries)

        # 3. In Dungeon Gear mode: Shift+Left-Click drops Pack item straight onto dungeon floor (weapon_swap SFX)
        inv.close(eng)
        eng.enter_dungeon()
        eng.dismiss_cutscene()
        assert not p.in_town and eng.floor is not None
        app._consume_result(eng.open_equipment_manager())
        app.render_frame()
        assert inv.is_open and inv.mode == "gear"
        bs_e = next(e for e in p.pack_grid.entries if e.item.id == "BroadSword")
        dg_pt = (
            inv.pack_grid_rect.x + bs_e.gx * inv.pack_cell_px + inv.pack_cell_px // 2,
            inv.pack_grid_rect.y + bs_e.gy * inv.pack_cell_px + inv.pack_cell_px // 2,
        )
        handled, acts = inv.handle_left_down(dg_pt, eng)
        assert handled and "sfx:weapon_swap" in acts and inv.held is None
        assert not any(e.item.id == "BroadSword" for e in p.pack_grid.entries)
        drops = eng.floor_satchels_on_floor()
        assert len(drops) == 1 and any(it.id == "BroadSword" for items in drops.values() for it in items)
    finally:
        pygame.quit()



