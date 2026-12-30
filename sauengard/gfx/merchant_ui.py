"""Phase 2 Diablo 1 / Fate style Town Merchant UIs (Lucino's Forge, Jahns' Chemist, Oswin's Curio Cart).

Design principles:
- Shares the exact visual grammar, rarity borders, painted item icons, `10x4` spatial pack grid,
  5-slot Quick Belt, drag-and-drop footprint highlights, and stat-delta hover tooltips from
  `sauengard/gfx/inventory_ui.py`.
- Zero duplicated pricing or capacity logic: all gear buys/sells, consumable buys/sells, repairs,
  liquidations, and curio unwraps delegate cleanly to `GameEngine` methods and prompt handlers.
- Dual controls everywhere:
    * Drag a merchant ware onto the hero's `10x4` Pack Grid (with live green/red cell preview) OR
      right-click / click to buy directly.
    * Drag a pack item onto the merchant's counter OR right-click a pack/belt item to sell instantly.
    * Rearrange or Diablo single-item swap items inside your `10x4` pack right at the shop counter!
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pygame

from sauengard.core.inventory import (
    BELT_ATTR_BY_ITEM_ID,
    BELT_ATTR_BY_ITEM_TYPE,
    BELT_ITEM_ID_BY_ATTR,
    BELT_SLOTS,
    BELT_SLOT_CAP,
    compare_item_to_equipped,
    is_consumable_item,
    item_grid_size,
    item_rarity_tier,
    pack_consumable_count,
    total_consumable_count,
)
from sauengard.core.models import Item
from sauengard.gfx.inventory_ui import RARITY_COLORS, RARITY_FILLS
from sauengard.gfx.ui_theme import (
    BLOOD_BRIGHT,
    BORDER_GOLD,
    BORDER_IRON,
    EMERALD_OK,
    QUANTUM_BRIGHT,
    TEXT_BONE,
    TEXT_GOLD,
    TEXT_MUTED,
    TEXT_SOFT,
    FontSet,
    UIButton,
    draw_button,
    draw_modal_backdrop,
    draw_ornate_medieval_frame,
    draw_text_shadow,
    wrap_text,
)

if TYPE_CHECKING:
    from sauengard.core.engine import GameEngine
    from sauengard.gfx.assets import AssetManager


# Blacksmith category tabs shown across the top of Lucino's Wares counter
BLACKSMITH_TABS: tuple[tuple[str, str], ...] = (
    ("Weapons", "Weapons"),
    ("Armor", "Armor"),
    ("Shields", "Shields"),
    ("BootsCloaks", "Boots/Cloak"),
)

# Concise grimdark descriptions for Jahns' Apothecary shelf cards
CHEMIST_DESCS: dict[str, str] = {
    "potions_of_healing": "Restores 66% Max HP",
    "potions_of_strength": "1.33× melee dmg + full HP",
    "antidotes": "Neutralizes venom",
    "elixirs": "Banishes necrotic rot",
    "town_portals": "Opens portal to Fieldenberg",
}


@dataclass
class MerchantHeldItem:
    """Item lifted on cursor inside a shop (either from hero's 10x4 pack OR dragged from merchant stock)."""

    item: Item
    source: str  # "pack" | "ware_gear" | "ware_consumable"
    origin_gx: int = 0
    origin_gy: int = 0
    ware_key: str = ""  # item_id for gear, belt attr for consumable
    ware_price: int = 0
    press_pos: tuple[int, int] = (0, 0)
    dragged: bool = False


class MerchantOverlay:
    """Unified Diablo 1 / Fate graphical counter for Lucino's Forge, Jahns' Chemist, and Oswin's Curio Cart."""

    def __init__(self, fonts: FontSet, assets: AssetManager) -> None:
        self.fonts = fonts
        self.assets = assets

        self.merchant: str | None = None  # None | "blacksmith" | "chemist" | "curio_cart"
        self.bs_tab: str = "Weapons"
        self.quip: str = ""
        self.status_banner: str = ""
        self.status_color: tuple[int, int, int] = TEXT_SOFT
        self.status_timer: float = 0.0
        self.held: MerchantHeldItem | None = None

        # Cached interactive rects rebuilt cleanly each frame on draw
        self.panel_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.counter_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.pack_grid_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.pack_cell_px: int = 38
        self.belt_slot_rects: dict[str, pygame.Rect] = {}
        self.tab_buttons: list[UIButton] = []
        self.buttons: list[UIButton] = []
        # Clickable ware slots: (kind, key, item_or_none, price, enabled, rect, meta_dict)
        self.ware_slots: list[tuple[str, str, Item | None, int, bool, pygame.Rect, dict[str, Any]]] = []
        self.wares_shelf_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.wares_scroll_row: int = 0
        self.wares_max_scroll_row: int = 0
        self.wares_vis_rows: int = 5
        self.wares_total_rows: int = 0

        # Wave 2 unified keyboard & Steam Deck / gamepad spatial focus cursor state
        self.kb_focus_active: bool = False
        self.focus_zone: str = "wares"
        self.tab_idx: int = 0
        self.ware_idx: int = 0
        self.pack_cx: int = 0
        self.pack_cy: int = 0
        self.belt_idx: int = 0
        self.btn_idx: int = 0
        self._last_mouse_pos: tuple[int, int] | None = None

    @property
    def is_open(self) -> bool:
        return self.merchant is not None

    def open_merchant(self, merchant: str, *, quip: str = "") -> None:
        """Open the Diablo shop counter for `'blacksmith'`, `'chemist'`, or `'curio_cart'`."""
        if self.merchant != merchant:
            self.bs_tab = "Weapons"
            self.status_banner = ""
            self.status_timer = 0.0
            self.focus_zone = "wares"
            self.tab_idx = 0
            self.ware_idx = 0
            self.wares_scroll_row = 0
            self.pack_cx = 0
            self.pack_cy = 0
            self.belt_idx = 0
            self.btn_idx = 0
        self.merchant = merchant
        if quip:
            self.quip = quip

    def handle_scroll(self, delta_rows: int) -> None:
        """Scroll Lucino's wares shelf cleanly by `delta_rows` via mouse wheel."""
        if not self.is_open or self.wares_max_scroll_row <= 0:
            return
        self.wares_scroll_row = max(0, min(self.wares_max_scroll_row, self.wares_scroll_row + int(delta_rows)))

    def close(self, engine: GameEngine) -> None:
        """Close the merchant UI safely, restoring any pack item held on cursor."""
        if self.held is not None:
            self._restore_held(engine)
        self.merchant = None
        self.quip = ""
        self.status_banner = ""
        self.status_timer = 0.0
        self.kb_focus_active = False

    def update(self, dt: float) -> None:
        if self.status_timer > 0.0:
            self.status_timer = max(0.0, self.status_timer - dt)
            if self.status_timer <= 0.0:
                self.status_banner = ""

    def set_status(self, msg: str, color: tuple[int, int, int] = TEXT_SOFT, duration: float = 3.2) -> None:
        self.status_banner = msg
        self.status_color = color
        self.status_timer = duration

    def _restore_held(self, engine: GameEngine) -> None:
        """Return any held pack item safely to its origin cell (merchant preview drags simply vanish)."""
        held = self.held
        self.held = None
        if held is None or held.source != "pack" or engine.player is None:
            return
        p = engine.player
        if p.pack_grid.can_place(held.item, held.origin_gx, held.origin_gy):
            p.pack_grid.place_at(held.item, held.origin_gx, held.origin_gy)
        else:
            p.pack_grid.add_auto(held.item)
        from sauengard.core.inventory import sync_legacy_views
        sync_legacy_views(p)

    # -----------------------------------------------------------------------
    # Layout Computation (side-by-side Merchant Counter <-> 10x4 Pack + Belt)
    # -----------------------------------------------------------------------

    def _compute_layout(self, viewport: pygame.Rect, engine: GameEngine) -> None:
        """Compute responsive split-counter layout for the merchant wares (left) and hero pack/belt (right)."""
        pad = 10
        self.panel_rect = pygame.Rect(
            viewport.x + pad,
            viewport.y + pad,
            max(640, viewport.width - pad * 2),
            max(540, viewport.height - pad * 2),
        )
        pr = self.panel_rect
        self.buttons.clear()
        self.tab_buttons.clear()
        self.belt_slot_rects.clear()
        self.ware_slots.clear()

        # Top-right Leave button
        self.buttons.append(
            UIButton(
                pygame.Rect(pr.right - 96, pr.y + 12, 82, 30),
                "merch_leave",
                "Leave",
                enabled=True,
                hotkey="",
                accent=BORDER_GOLD,
            )
        )

        # Enlarged merchant portrait & banter banner (matching Jenna's lush tavern portrait presence!)
        self.banner_h = max(148, min(192, int(pr.height * 0.27)))
        port_h = self.banner_h - 14
        port_w = int(round(port_h * 0.78))
        self.portrait_rect = pygame.Rect(pr.x + 16, pr.y + 10, port_w, port_h)

        # Two-column split below the enlarged merchant portrait/banter banner
        body_y = pr.y + self.banner_h + 12
        body_h = pr.bottom - body_y - 34
        gap = 16
        # Right column sized cleanly around 10-column Pack Grid (cell 34..40px)
        pack_cell = max(32, min(40, (pr.width - 36 - gap) // 20))
        self.pack_cell_px = pack_cell
        pack_w = pack_cell * 10
        pack_h = pack_cell * 4

        right_x = pr.right - 16 - pack_w
        left_x = pr.x + 16
        left_w = max(280, right_x - left_x - gap)

        self.counter_rect = pygame.Rect(left_x, body_y, left_w, body_h)
        self.pack_grid_rect = pygame.Rect(right_x, body_y + 20, pack_w, pack_h)

        # 5-slot Quick Belt directly below the 10x4 Pack Grid
        belt_y = self.pack_grid_rect.bottom + 26
        belt_gap = 6
        belt_w = max(60, (pack_w - 4 * belt_gap) // 5)
        belt_h = 48
        for i, (attr, _, _, _) in enumerate(BELT_SLOTS):
            self.belt_slot_rects[attr] = pygame.Rect(right_x + i * (belt_w + belt_gap), belt_y, belt_w, belt_h)

        # Pack utility buttons directly below Quick Belt
        ctrl_y = belt_y + belt_h + 14
        self.buttons.append(
            UIButton(
                pygame.Rect(right_x, ctrl_y, 126, 34),
                "merch_sort_pack",
                "Tidy Pack",
                enabled=True,
                hotkey="",
                accent=BORDER_GOLD,
            )
        )
        if self.merchant == "blacksmith":
            self.buttons.append(
                UIButton(
                    pygame.Rect(right_x + 136, ctrl_y, max(120, pack_w - 136), 34),
                    "merch_manage_gear",
                    "Inspect Wargear",
                    enabled=True,
                    hotkey="",
                    accent=BORDER_IRON,
                )
            )

        # Build merchant-specific left counter layout
        if self.merchant == "blacksmith":
            self._layout_blacksmith_counter(engine)
        elif self.merchant == "chemist":
            self._layout_chemist_counter(engine)
        elif self.merchant == "curio_cart":
            self._layout_curio_counter(engine)

    def _layout_blacksmith_counter(self, engine: GameEngine) -> None:
        """Build Lucino's tabbed counter cards for Weapons, Armor/Gear, Repairs, and Forge Upgrades."""
        p = engine.player
        assert p is not None
        cr = self.counter_rect

        # 4 category tabs across the top of Lucino's counter
        tab_gap = 6
        tab_w = (cr.width - tab_gap * 3) // 4
        for i, (cat_key, lbl) in enumerate(BLACKSMITH_TABS):
            tx = cr.x + i * (tab_w + tab_gap)
            self.tab_buttons.append(
                UIButton(
                    pygame.Rect(tx, cr.y, tab_w, 28),
                    f"bs_tab:{cat_key}",
                    lbl,
                    enabled=True,
                    hotkey="",
                    accent=TEXT_GOLD if self.bs_tab == cat_key else BORDER_IRON,
                )
            )

        # Wares shelf (2 columns of painted Diablo item cards — cleanly scrollable when stock exceeds shelf height!)
        stock = engine.merchant_blacksmith_stock(self.bs_tab)
        shelf_top = cr.y + 36
        services_h = 84
        shelf_h = max(180, cr.height - 36 - services_h - 10)
        self.wares_shelf_rect = pygame.Rect(cr.x, shelf_top, cr.width, shelf_h)
        cols = 2
        total_rows = max(1, (len(stock) + cols - 1) // cols)
        card_gap = 6
        natural_h = (shelf_h - card_gap * max(0, total_rows - 1)) // total_rows
        if natural_h >= 60:
            card_h = min(84, natural_h)
            vis_rows = total_rows
        else:
            card_h = 62
            vis_rows = max(1, (shelf_h + card_gap) // (card_h + card_gap))
        self.wares_total_rows = total_rows
        self.wares_vis_rows = vis_rows
        self.wares_max_scroll_row = max(0, total_rows - vis_rows)
        self.wares_scroll_row = max(0, min(self.wares_max_scroll_row, self.wares_scroll_row))

        bar_reserve = 12 if self.wares_max_scroll_row > 0 else 0
        card_w = (cr.width - bar_reserve - card_gap * (cols - 1)) // cols
        start_idx = self.wares_scroll_row * cols
        end_idx = min(len(stock), (self.wares_scroll_row + vis_rows) * cols)

        for vis_i, it in enumerate(stock[start_idx:end_idx]):
            col = vis_i % cols
            row = vis_i // cols
            rx = cr.x + col * (card_w + card_gap)
            ry = shelf_top + row * (card_h + card_gap)
            dup = p.has_duplicate_item(it.item_type, it.name)
            can_buy = (p.gold >= it.buy_price) and (p.level >= it.minimum_level) and (not dup)
            self.ware_slots.append(
                (
                    "ware_gear",
                    it.id,
                    it,
                    it.buy_price,
                    can_buy,
                    pygame.Rect(rx, ry, card_w, card_h),
                    {"dup": dup, "lvl_ok": p.level >= it.minimum_level, "gold_ok": p.gold >= it.buy_price},
                )
            )

        # Forge service strip cleanly along bottom of Lucino's left counter (2 rows × 3 buttons)
        srv_y = cr.bottom - services_h
        bw = (cr.width - 12) // 3
        bh = 36

        rep_cost = p.total_equipped_repair_cost()
        worn_cnt = len(engine._all_worn_items())
        pack_eq_items = [e.item for e in p.pack_grid.entries if not is_consumable_item(e.item)]
        liq_val = sum(it.sell_price for it in pack_eq_items)
        temper_elig = [it for _, it in p.equipped_repairable_items() if engine._item_is_temperable(it)]

        row1 = [
            (
                "bs_repair_all",
                f"Repair All ({rep_cost}g)" if rep_cost > 0 else "All Pristine",
                rep_cost > 0 and p.gold >= rep_cost,
                EMERALD_OK,
            ),
            (
                "bs_repair_one",
                f"Repair 1 ({worn_cnt})" if worn_cnt > 0 else "Repair 1",
                worn_cnt > 0,
                BORDER_GOLD,
            ),
            (
                "bs_hone",
                "Honed" if isinstance(p.forge_buff, dict) else "Hone / Straps",
                not isinstance(p.forge_buff, dict),
                (224, 158, 78),
            ),
        ]
        temper_lbl = (
            f"Temper +1 ({len(temper_elig)})"
            if p.town_expansion_stage >= 4
            else ("Forge Building" if p.town_expansion_stage == 3 else "Temper (Locked)")
        )
        row2 = [
            (
                "bs_temper",
                temper_lbl,
                p.town_expansion_stage >= 4 and len(temper_elig) > 0,
                QUANTUM_BRIGHT,
            ),
            (
                "bs_liquidate",
                f"Liquidate (+{liq_val}g)" if pack_eq_items else "Liquidate (0)",
                len(pack_eq_items) > 0,
                TEXT_GOLD,
            ),
            (
                "merch_leave",
                "Leave Forge",
                True,
                BORDER_IRON,
            ),
        ]

        for col_i, (aid, lbl, en, acc) in enumerate(row1):
            self.buttons.append(
                UIButton(pygame.Rect(cr.x + col_i * (bw + 6), srv_y, bw, bh), aid, lbl, enabled=en, hotkey="", accent=acc)
            )
        # Row 2: Temper (+1) on left, wide Liquidate Pack button spanning columns 2-3 (top-right Leave already closes!)
        self.buttons.append(
            UIButton(
                pygame.Rect(cr.x, srv_y + bh + 8, bw, bh),
                "bs_temper",
                temper_lbl,
                enabled=(p.town_expansion_stage >= 4 and len(temper_elig) > 0),
                hotkey="",
                accent=QUANTUM_BRIGHT,
            )
        )
        wide_w = cr.width - bw - 6
        liq_lbl = f"Sell All Scrap (+{liq_val:,} GP)" if pack_eq_items else "Sell All Scrap (Empty)"
        self.buttons.append(
            UIButton(
                pygame.Rect(cr.x + bw + 6, srv_y + bh + 8, wide_w, bh),
                "bs_liquidate",
                liq_lbl,
                enabled=(len(pack_eq_items) > 0),
                hotkey="",
                accent=TEXT_GOLD,
            )
        )

    def _layout_chemist_counter(self, engine: GameEngine) -> None:
        p = engine.player
        assert p is not None
        cr = self.counter_rect
        row_gap = 8
        row_h = max(56, min(72, (cr.height - 40 - row_gap * 4) // 5))
        for i, (attr, iid, _itype, _short) in enumerate(BELT_SLOTS):
            it = Item.from_catalog(engine.data, iid)
            stock_key = f"jahns:{attr}"
            st_left = engine.merchant_stock_left(stock_key)
            st_cap = engine.merchant_stock_cap(stock_key)
            can_buy = (st_left > 0) and (p.gold >= it.buy_price)
            ry = cr.y + 4 + i * (row_h + row_gap)
            self.ware_slots.append(
                (
                    "ware_consumable",
                    attr,
                    it,
                    it.buy_price,
                    can_buy,
                    pygame.Rect(cr.x, ry, cr.width, row_h),
                    {
                        "desc": CHEMIST_DESCS.get(attr, ""),
                        "owned": total_consumable_count(p, attr),
                        "stock_left": st_left,
                        "stock_cap": st_cap,
                    },
                )
            )

    def _layout_curio_counter(self, engine: GameEngine) -> None:
        """Build Oswin's Curio Cart stock cards (Camp Kits, lockpicks, mystery curio & limited road scrolls)."""
        from sauengard.core.inventory import camp_kit_count

        p = engine.player
        assert p is not None
        cr = self.counter_rect
        offer = engine._ensure_oswin_curio_offer()
        max_picks = 5
        lockpick_price = 35
        portal_price = max(18, int(round(Item.from_catalog(engine.data, "TownPortalImplements").buy_price * 0.85)))
        potion_price = max(15, int(round(Item.from_catalog(engine.data, "HealingPotion").buy_price * 0.85)))
        kit_item = Item.from_catalog(engine.data, "CampKit")
        kit_price = int(kit_item.buy_price)
        kit_left = engine.merchant_stock_left("fieldenberg:camp_kits")
        kit_cap = engine.merchant_stock_cap("fieldenberg:camp_kits")
        port_left = engine.merchant_stock_left("oswin:town_portals")
        port_cap = engine.merchant_stock_cap("oswin:town_portals")
        pot_left = engine.merchant_stock_left("oswin:potions_of_healing")
        pot_cap = engine.merchant_stock_cap("oswin:potions_of_healing")
        curio_price = int(offer["price"])
        curio_bought = bool(offer.get("purchased"))

        cards: list[tuple[str, str, Item | None, int, bool, dict[str, Any]]] = [
            (
                "curio_lockpick",
                "lockpick",
                None,
                lockpick_price,
                p.lockpicks < max_picks and p.gold >= lockpick_price,
                {
                    "title": f"Thieves' Lockpick ({p.lockpicks}/{max_picks})",
                    "desc": "+4 check on iron safes & chests",
                    "badge": "MAX" if p.lockpicks >= max_picks else f"{lockpick_price} GP",
                },
            ),
            (
                "curio_mystery",
                "mystery",
                None,
                curio_price,
                (not curio_bought) and p.gold >= curio_price,
                {
                    "title": "Wrapped Mystery Curio" if not curio_bought else "Mystery Curio (Sold)",
                    "desc": "Hidden +1/+2 relic or ring (1/delve)",
                    "badge": "SOLD" if curio_bought else f"{curio_price} GP",
                },
            ),
            (
                "ware_camp_kit",
                "CampKit",
                kit_item,
                kit_price,
                (kit_left > 0) and (p.gold >= kit_price),
                {
                    "desc": "2×1 bedroll & dry kindling (dungeon camp)",
                    "owned": camp_kit_count(p),
                    "stock_left": kit_left,
                    "stock_cap": kit_cap,
                },
            ),
            (
                "ware_consumable",
                "town_portals",
                Item.from_catalog(engine.data, "TownPortalImplements"),
                portal_price,
                (port_left > 0) and (p.gold >= portal_price),
                {
                    "desc": "Discounted road scroll (15% off Jahns)",
                    "owned": total_consumable_count(p, "town_portals"),
                    "stock_left": port_left,
                    "stock_cap": port_cap,
                },
            ),
            (
                "ware_consumable",
                "potions_of_healing",
                Item.from_catalog(engine.data, "HealingPotion"),
                potion_price,
                (pot_left > 0) and (p.gold >= potion_price),
                {
                    "desc": "Road-brewed draught (15% off Jahns)",
                    "owned": total_consumable_count(p, "potions_of_healing"),
                    "stock_left": pot_left,
                    "stock_cap": pot_cap,
                },
            ),
        ]
        gap = 6
        card_h = max(54, min(68, (cr.height - 50 - gap * (len(cards) - 1)) // len(cards)))
        for i, (kind, key, it, price, en, meta) in enumerate(cards):
            ry = cr.y + 4 + i * (card_h + gap)
            self.ware_slots.append((kind, key, it, price, en, pygame.Rect(cr.x, ry, cr.width, card_h), meta))

        self.buttons.append(
            UIButton(
                pygame.Rect(cr.x, cr.bottom - 38, cr.width, 34),
                "curio_gossip",
                "Ask Oswin About Trade & the Mountain Road",
                enabled=True,
                hotkey="",
                accent=BORDER_GOLD,
            )
        )

    # -----------------------------------------------------------------------
    # Coordinate & Hover Helpers
    # -----------------------------------------------------------------------

    def _pack_cell_for_pos(
        self,
        engine: GameEngine,
        pos: tuple[int, int],
        *,
        item: Item | None = None,
    ) -> tuple[int, int] | None:
        if engine.player is None or not self.pack_grid_rect.collidepoint(pos):
            return None
        grid = engine.player.pack_grid
        rx = pos[0] - self.pack_grid_rect.x
        ry = pos[1] - self.pack_grid_rect.y
        c = self.pack_cell_px
        if item is not None:
            gw, gh = item_grid_size(item)
            gx = max(0, min(grid.cols - gw, int(round((rx - (gw * c) / 2.0) / float(c)))))
            gy = max(0, min(grid.rows - gh, int(round((ry - (gh * c) / 2.0) / float(c)))))
            return (gx, gy)
        gx, gy = rx // c, ry // c
        if 0 <= gx < grid.cols and 0 <= gy < grid.rows:
            return (gx, gy)
        return None

    def _hovered_tooltip_data(
        self,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> tuple[Item | None, str, int, str]:
        """Return `(item, kind, price, hint)` for Diablo hover tooltip rendering."""
        p = engine.player
        if p is None or self.held is not None:
            return (None, "", 0, "")

        # 1. Hovering a merchant ware card
        for kind, _key, it, price, en, rect, meta in self.ware_slots:
            if rect.collidepoint(mouse_pos) and it is not None:
                if kind == "ware_gear":
                    if meta.get("dup"):
                        hint = "Already owned"
                    elif not meta.get("lvl_ok"):
                        hint = f"Requires Hero Level {it.minimum_level}"
                    elif not meta.get("gold_ok"):
                        hint = f"Need {price} GP to purchase"
                    else:
                        hint = f"Buy {price} GP  •  Click / R-Click / Drag to Pack"
                    return (it, "buy_gear", price, hint)
                if kind == "ware_consumable":
                    hint = f"Buy {price} GP  •  Click / R-Click / Drag to Pack" if en else f"Need {price} GP"
                    return (it, "buy_consumable", price, hint)

        # 2. Hovering a 10x4 Pack Grid entry
        if self.pack_grid_rect.collidepoint(mouse_pos):
            cell = self._pack_cell_for_pos(engine, mouse_pos)
            if cell is not None:
                entry = p.pack_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    is_cons = is_consumable_item(entry.item)
                    if self.merchant == "blacksmith" and not is_cons:
                        hint = f"R-Click or Drag left: Sell to Lucino (+{entry.item.sell_price} GP)"
                    elif self.merchant == "chemist" and is_cons:
                        hint = f"R-Click or Drag left: Sell to Jahns (+{entry.item.sell_price} GP)"
                    else:
                        hint = "L-Click: Rearrange in 10×4 Pack"
                    return (entry.item, "pack", entry.item.sell_price, hint)

        # 3. Hovering a Quick Belt slot
        for attr, rect in self.belt_slot_rects.items():
            if rect.collidepoint(mouse_pos):
                it = Item.from_catalog(engine.data, BELT_ITEM_ID_BY_ATTR[attr])
                cnt = total_consumable_count(p, attr)
                if self.merchant == "chemist" and cnt > 0:
                    hint = f"Have {cnt} total  •  R-Click: Sell 1 to Jahns (+{it.sell_price} GP)"
                else:
                    hint = f"Belt: {int(getattr(p, attr, 0))}/{BELT_SLOT_CAP} (+{pack_consumable_count(p, attr)} in pack)"
                return (it, "belt", it.sell_price, hint)

        return (None, "", 0, "")

    # -----------------------------------------------------------------------
    # Input Handling (Dual Drag-and-Drop + Right-Click Instant Buy / Sell)
    # -----------------------------------------------------------------------

    def _focus_zones(self) -> list[str]:
        """Return ordered focus panes for the currently open merchant counter."""
        if self.merchant == "blacksmith":
            return ["tabs", "wares", "pack", "belt", "buttons"]
        return ["wares", "pack", "belt", "buttons"]

    def _clamp_pack_cursor(self, engine: GameEngine) -> tuple[int, int]:
        p = engine.player
        if p is None:
            return (0, 0)
        iw, ih = item_grid_size(self.held.item) if self.held is not None else (1, 1)
        self.pack_cx = max(0, min(max(0, p.pack_grid.cols - iw), self.pack_cx))
        self.pack_cy = max(0, min(max(0, p.pack_grid.rows - ih), self.pack_cy))
        return (self.pack_cx, self.pack_cy)

    def _step_pack_cursor(self, dx: int, dy: int, engine: GameEngine) -> None:
        """Move cursor inside the 10x4 Pack Grid (with smooth left-edge hop onto the Merchant Sell Counter)."""
        p = engine.player
        if p is None:
            return
        cx, cy = self._clamp_pack_cursor(engine)
        iw, ih = item_grid_size(self.held.item) if self.held is not None else (1, 1)
        max_x = max(0, p.pack_grid.cols - iw)
        max_y = max(0, p.pack_grid.rows - ih)

        nx, ny = cx + dx, cy + dy
        if self.held is None:
            cur_entry = p.pack_grid.item_at(cx, cy)
            if cur_entry is not None:
                ew, eh = item_grid_size(cur_entry.item)
                if dx > 0:
                    nx = cur_entry.gx + ew
                elif dx < 0:
                    nx = cur_entry.gx - 1
                elif dy > 0:
                    ny = cur_entry.gy + eh
                elif dy < 0:
                    ny = cur_entry.gy - 1

        if nx < 0:
            # Crossing left out of the Pack hops directly onto the Merchant Counter (for browsing or selling!)
            self.focus_zone = "wares"
            return
        if ny > max_y:
            self.focus_zone = "belt"
            return

        self.pack_cx = max(0, min(max_x, nx))
        self.pack_cy = max(0, min(max_y, ny))

    def _focused_target_rect(self, engine: GameEngine) -> pygame.Rect | None:
        """Return the screen Rect currently highlighted by the spatial keyboard/gamepad cursor."""
        p = engine.player
        if p is None or not self.is_open:
            return None
        zones = self._focus_zones()
        if self.focus_zone not in zones:
            self.focus_zone = zones[0]

        if self.focus_zone == "tabs" and self.tab_buttons:
            self.tab_idx = max(0, min(len(self.tab_buttons) - 1, self.tab_idx))
            return self.tab_buttons[self.tab_idx].rect

        if self.focus_zone == "wares":
            if self.held is not None and self.held.source == "pack":
                # Holding a Pack item over the counter highlights the whole golden Sell Counter!
                return self.counter_rect
            if self.ware_slots:
                self.ware_idx = max(0, min(len(self.ware_slots) - 1, self.ware_idx))
                return self.ware_slots[self.ware_idx][5]
            return self.counter_rect

        if self.focus_zone == "pack" and self.pack_grid_rect.width > 4:
            cx, cy = self._clamp_pack_cursor(engine)
            if self.held is not None:
                iw, ih = item_grid_size(self.held.item)
                return pygame.Rect(
                    self.pack_grid_rect.x + cx * self.pack_cell_px,
                    self.pack_grid_rect.y + cy * self.pack_cell_px,
                    iw * self.pack_cell_px,
                    ih * self.pack_cell_px,
                )
            entry = p.pack_grid.item_at(cx, cy)
            if entry is not None:
                ew, eh = item_grid_size(entry.item)
                return pygame.Rect(
                    self.pack_grid_rect.x + entry.gx * self.pack_cell_px,
                    self.pack_grid_rect.y + entry.gy * self.pack_cell_px,
                    ew * self.pack_cell_px,
                    eh * self.pack_cell_px,
                )
            return pygame.Rect(
                self.pack_grid_rect.x + cx * self.pack_cell_px,
                self.pack_grid_rect.y + cy * self.pack_cell_px,
                self.pack_cell_px,
                self.pack_cell_px,
            )

        if self.focus_zone == "belt":
            keys = list(self.belt_slot_rects.keys())
            if keys:
                self.belt_idx = max(0, min(len(keys) - 1, self.belt_idx))
                return self.belt_slot_rects[keys[self.belt_idx]]

        if self.focus_zone == "buttons" and self.buttons:
            self.btn_idx = max(0, min(len(self.buttons) - 1, self.btn_idx))
            return self.buttons[self.btn_idx].rect

        return None

    def _focused_target_pos(self, engine: GameEngine) -> tuple[int, int] | None:
        r = self._focused_target_rect(engine)
        return r.center if r is not None else None

    def _effective_pointer_pos(self, engine: GameEngine, mouse_pos: tuple[int, int]) -> tuple[int, int]:
        if self.kb_focus_active:
            fp = self._focused_target_pos(engine)
            if fp is not None:
                return fp
        return mouse_pos

    def handle_ui_action(self, action: Any, engine: GameEngine) -> tuple[bool, list[str]]:
        """Handle unified keyboard & Steam Deck / gamepad `UIAction` commands inside MerchantOverlay."""
        from sauengard.gfx.focus import UIAction, step_2d_focus, step_focus_id, step_focus_index

        if not self.is_open or engine.player is None:
            return (False, [])

        if action == UIAction.BACK:
            if self.held is not None:
                self._restore_held(engine)
                self.set_status("Cancelled.", TEXT_MUTED, 1.5)
                return (True, ["sfx:scroll_read"])
            self.close(engine)
            return (True, ["merch_leave"])

        self.kb_focus_active = True
        zones = self._focus_zones()
        if self.focus_zone not in zones:
            self.focus_zone = zones[0]

        # Zone jumping (Tab / Shift+Tab / RB / LB)
        if action in (UIAction.NEXT_ZONE, UIAction.PREV_ZONE):
            delta = 1 if action == UIAction.NEXT_ZONE else -1
            self.focus_zone = step_focus_id(self.focus_zone, zones, delta)
            return (True, [])

        # Directional navigation inside active zone
        if action in (UIAction.NAV_UP, UIAction.NAV_DOWN, UIAction.NAV_LEFT, UIAction.NAV_RIGHT):
            dx = -1 if action == UIAction.NAV_LEFT else (1 if action == UIAction.NAV_RIGHT else 0)
            dy = -1 if action == UIAction.NAV_UP else (1 if action == UIAction.NAV_DOWN else 0)

            if self.focus_zone == "tabs" and self.tab_buttons:
                if dx != 0:
                    self.tab_idx = step_focus_index(self.tab_idx, len(self.tab_buttons), dx)
                    self.bs_tab = self.tab_buttons[self.tab_idx].action_id.split(":", 1)[1]
                    self.ware_idx = 0
                    self.wares_scroll_row = 0
                    return (True, ["sfx:scroll_read"])
                if action == UIAction.NAV_DOWN:
                    self.focus_zone = "wares"
                    self.ware_idx = 0
                return (True, [])

            if self.focus_zone == "wares":
                if self.held is not None and self.held.source == "pack":
                    if action == UIAction.NAV_RIGHT:
                        self.focus_zone = "pack"
                        self.pack_cx = 0
                    return (True, [])
                if self.ware_slots:
                    rects = [s[5] for s in self.ware_slots]
                    self.ware_idx = max(0, min(len(rects) - 1, self.ware_idx))
                    cur_r = rects[self.ware_idx]
                    if action == UIAction.NAV_UP and self.merchant == "blacksmith":
                        if all(r.centery >= cur_r.centery - 4 for r in rects):
                            if self.wares_scroll_row > 0:
                                self.wares_scroll_row -= 1
                                return (True, [])
                            self.focus_zone = "tabs"
                            return (True, [])
                    if action == UIAction.NAV_DOWN and self.merchant == "blacksmith":
                        if all(r.centery <= cur_r.centery + 4 for r in rects):
                            if self.wares_scroll_row < self.wares_max_scroll_row:
                                self.wares_scroll_row += 1
                                return (True, [])
                    if action == UIAction.NAV_RIGHT:
                        if all(r.centerx <= cur_r.centerx + 4 for r in rects):
                            self.focus_zone = "pack"
                            self.pack_cx = 0
                            return (True, [])
                    self.ware_idx = step_2d_focus(rects, self.ware_idx, action)
                return (True, [])

            if self.focus_zone == "pack":
                self._step_pack_cursor(dx, dy, engine)
                return (True, [])

            if self.focus_zone == "belt":
                keys = list(self.belt_slot_rects.keys())
                if keys:
                    if dx != 0:
                        self.belt_idx = step_focus_index(self.belt_idx, len(keys), dx)
                    elif action == UIAction.NAV_UP:
                        self.focus_zone = "pack"
                    elif action == UIAction.NAV_DOWN:
                        self.focus_zone = "buttons"
                return (True, [])

            if self.focus_zone == "buttons" and self.buttons:
                rects = [b.rect for b in self.buttons]
                mask = [bool(b.enabled) for b in self.buttons]
                self.btn_idx = step_2d_focus(rects, self.btn_idx, action, mask)
                return (True, [])

        # Confirm (Enter / Gamepad A): Pick Up / Place / Sell Held / Activate Service Button
        if action == UIAction.CONFIRM:
            if self.focus_zone == "tabs":
                self.focus_zone = "wares"
                self.ware_idx = 0
                return (True, [])
            if self.focus_zone == "buttons" and self.buttons:
                self.btn_idx = max(0, min(len(self.buttons) - 1, self.btn_idx))
                btn = self.buttons[self.btn_idx]
                if btn.enabled:
                    return self._dispatch_merchant_button(btn.action_id, engine)
                return (True, [])
            pos = self._focused_target_pos(engine)
            if pos is not None:
                was_holding = (self.held is not None)
                consumed, acts = self.handle_left_down(pos, engine)
                # Lifting a ware onto cursor hops smoothly into the 10x4 Pack so user can pick its exact cell!
                if not was_holding and self.held is not None:
                    if self.held.source in ("ware_gear", "ware_consumable"):
                        self.focus_zone = "pack"
                        self.pack_cx = 0
                        self.pack_cy = 0
                    elif self.held.source == "pack":
                        self.pack_cx, self.pack_cy = self.held.origin_gx, self.held.origin_gy
                return (consumed, acts)
            return (True, [])

        # Quick-Action (Space / Gamepad X): Same as Right-Click (Instant Buy Ware / Instant Sell Pack or Belt!)
        if action == UIAction.QUICK_ACTION:
            if self.focus_zone == "tabs" and self.tab_buttons:
                self.tab_idx = step_focus_index(self.tab_idx, len(self.tab_buttons), 1)
                self.bs_tab = self.tab_buttons[self.tab_idx].action_id.split(":", 1)[1]
                self.ware_idx = 0
                self.wares_scroll_row = 0
                return (True, ["sfx:scroll_read"])
            if self.focus_zone == "buttons" and self.buttons:
                self.btn_idx = max(0, min(len(self.buttons) - 1, self.btn_idx))
                btn = self.buttons[self.btn_idx]
                if btn.enabled:
                    return self._dispatch_merchant_button(btn.action_id, engine)
                return (True, [])
            pos = self._focused_target_pos(engine)
            if pos is not None:
                return self.handle_right_click(pos, engine)
            return (True, [])

        return (True, [])

    def handle_key(self, ev: pygame.event.Event, engine: GameEngine) -> tuple[bool, list[str]]:
        """Handle keyboard navigation, Pick-Up/Place (Enter), Instant Buy/Sell (Space), and Esc inside MerchantOverlay."""
        from sauengard.gfx.focus import translate_key_event

        if not self.is_open:
            return (False, [])
        ui_act = translate_key_event(ev, allow_wasd=False, space_is_quick=True)
        if ui_act is not None:
            return self.handle_ui_action(ui_act, engine)
        return (True, [])

    def handle_mouse_motion(self, pos: tuple[int, int]) -> None:
        if self._last_mouse_pos is not None:
            mx = pos[0] - self._last_mouse_pos[0]
            my = pos[1] - self._last_mouse_pos[1]
            if mx * mx + my * my >= 16:
                self.kb_focus_active = False
        self._last_mouse_pos = pos
        if self.held is not None and not self.held.dragged:
            dx = pos[0] - self.held.press_pos[0]
            dy = pos[1] - self.held.press_pos[1]
            if dx * dx + dy * dy >= 36:
                self.held.dragged = True

    def handle_left_down(self, pos: tuple[int, int], engine: GameEngine) -> tuple[bool, list[str]]:
        """Process left-click interactions: tab switches, ware pickups/purchases, pack drags, and service actions."""
        if not self.is_open or engine.player is None:
            return (False, [])
        p = engine.player

        # 1. Category tabs
        for tb in self.tab_buttons:
            if tb.enabled and tb.rect.collidepoint(pos):
                self.bs_tab = tb.action_id.split(":", 1)[1]
                self.wares_scroll_row = 0
                self.ware_idx = 0
                return (True, ["sfx:scroll_read"])

        # 2. Action buttons
        for btn in self.buttons:
            if btn.enabled and btn.rect.collidepoint(pos):
                return self._dispatch_merchant_button(btn.action_id, engine)

        # 3. Already holding an item on cursor -> complete drop (buy into cell, sell onto counter, or move in pack!)
        if self.held is not None:
            return self._attempt_drop_held(pos, engine)

        # 4. Left-click a merchant ware card:
        #    - Lockpick / Mystery Curio act immediately on click!
        #    - Gear / Consumables lift onto cursor for drag-to-pack (and single click without drag buys directly on mouse-up!)
        for kind, key, it, price, en, rect, _meta in self.ware_slots:
            if rect.collidepoint(pos):
                if kind == "curio_lockpick":
                    return (True, ["prompt:buy:lockpick"])
                if kind == "curio_mystery":
                    return (True, ["prompt:buy:curio"])
                if not en or it is None:
                    # Run engine check to produce the exact merchant quip!
                    if kind == "ware_gear":
                        _ok, msg, _ = engine.merchant_buy_gear(key)
                        self.quip = msg
                        self.set_status(msg, BLOOD_BRIGHT)
                    elif kind == "ware_consumable":
                        _ok, msg, _ = engine.merchant_buy_consumable(
                            key, price=price, merchant="oswin" if self.merchant == "curio_cart" else "jahns"
                        )
                        self.quip = msg
                        self.set_status(msg, BLOOD_BRIGHT)
                    elif kind == "ware_camp_kit":
                        _ok, msg, _ = engine.merchant_buy_camp_kit(merchant="oswin")
                        self.quip = msg
                        self.set_status(msg, BLOOD_BRIGHT)
                    return (True, [])
                self.held = MerchantHeldItem(
                    item=it,
                    source=kind,
                    ware_key=key,
                    ware_price=price,
                    press_pos=pos,
                    dragged=False,
                )
                return (True, ["sfx:scroll_read"])

        # 5. Left-click inside 10x4 Pack Grid -> lift item to rearrange, swap, or drag left to sell!
        if self.pack_grid_rect.collidepoint(pos):
            cell = self._pack_cell_for_pos(engine, pos)
            if cell is not None:
                entry = p.pack_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    engine.inventory_remove_entry("pack", entry)
                    self.held = MerchantHeldItem(
                        item=entry.item,
                        source="pack",
                        origin_gx=entry.gx,
                        origin_gy=entry.gy,
                        press_pos=pos,
                        dragged=False,
                    )
                    return (True, ["sfx:scroll_read"])
            return (True, [])

        return (self.panel_rect.collidepoint(pos), [])

    def handle_left_up(self, pos: tuple[int, int], engine: GameEngine) -> tuple[bool, list[str]]:
        if not self.is_open or self.held is None:
            return (False, [])
        held = self.held
        # Single-click on a merchant ware (without dragging) -> instant auto-buy for effortless shopping!
        if held.source in ("ware_gear", "ware_consumable", "ware_camp_kit") and not held.dragged:
            self.held = None
            return self._buy_ware_direct(held.source, held.ware_key, held.ware_price, engine)
        if held.dragged:
            return self._attempt_drop_held(pos, engine)
        return (True, [])

    def handle_right_click(self, pos: tuple[int, int], engine: GameEngine) -> tuple[bool, list[str]]:
        """Right-click instant Buy (on wares) or instant Sell (on Pack items or Quick Belt slots)."""
        if not self.is_open or engine.player is None:
            return (False, [])
        p = engine.player

        if self.held is not None:
            self._restore_held(engine)
            return (True, ["sfx:scroll_read"])

        # 1. Right-click a merchant ware -> instant Buy!
        for kind, key, _it, price, _en, rect, _meta in self.ware_slots:
            if rect.collidepoint(pos):
                if kind == "curio_lockpick":
                    return (True, ["prompt:buy:lockpick"])
                if kind == "curio_mystery":
                    return (True, ["prompt:buy:curio"])
                return self._buy_ware_direct(kind, key, price, engine)

        # 2. Right-click a 10x4 Pack Grid entry -> instant Sell to Lucino or Jahns!
        if self.pack_grid_rect.collidepoint(pos):
            cell = self._pack_cell_for_pos(engine, pos)
            if cell is not None:
                entry = p.pack_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    if self.merchant == "blacksmith":
                        ok, msg, evs = engine.merchant_sell_pack_entry(entry, merchant="lucino")
                        self.quip = msg
                        self.set_status(msg if not ok else f"Sold {entry.item.name} (+{entry.item.sell_price} GP).", EMERALD_OK if ok else TEXT_GOLD)
                        return (True, self._emit_engine_events(engine, evs))
                    if self.merchant == "chemist":
                        ok, msg, evs = engine.merchant_sell_pack_entry(entry, merchant="jahns")
                        self.quip = msg
                        self.set_status(msg if not ok else f"Sold {entry.item.name} (+{entry.item.sell_price} GP).", EMERALD_OK if ok else TEXT_GOLD)
                        return (True, self._emit_engine_events(engine, evs))
            return (True, [])

        # 3. Right-click a Quick Belt slot at Jahns' Chemist -> sell 1 consumable (pack reserve first, then belt!)
        if self.merchant == "chemist":
            for attr, rect in self.belt_slot_rects.items():
                if rect.collidepoint(pos):
                    ok, msg, evs = engine.merchant_sell_belt_consumable(attr)
                    self.quip = msg
                    self.set_status(msg, EMERALD_OK if ok else TEXT_MUTED)
                    return (True, self._emit_engine_events(engine, evs))

        return (self.panel_rect.collidepoint(pos), [])

    def _buy_ware_direct(
        self,
        kind: str,
        key: str,
        price: int,
        engine: GameEngine,
        *,
        target_xy: tuple[int, int] | None = None,
    ) -> tuple[bool, list[str]]:
        if kind == "ware_gear":
            ok, msg, evs = engine.merchant_buy_gear(key, target_xy=target_xy)
            self.quip = msg
            self.set_status(
                f"Purchased {engine.data.items[key]['name']} (-{price} GP)." if ok else msg,
                EMERALD_OK if ok else BLOOD_BRIGHT,
            )
            return (True, self._emit_engine_events(engine, evs))
        if kind == "ware_camp_kit":
            ok, msg, evs = engine.merchant_buy_camp_kit(target_xy=target_xy, merchant="oswin")
            self.quip = msg
            self.set_status(
                f"Bought Camp Kit (-{price} GP)." if ok else msg,
                EMERALD_OK if ok else BLOOD_BRIGHT,
            )
            return (True, self._emit_engine_events(engine, evs))
        if kind == "ware_consumable":
            merch = "oswin" if self.merchant == "curio_cart" else "jahns"
            ok, msg, evs = engine.merchant_buy_consumable(key, price=price, target_xy=target_xy, merchant=merch)
            self.quip = msg
            self.set_status(
                f"Bought {engine.data.items[BELT_ITEM_ID_BY_ATTR[key]]['name']} (-{price} GP)." if ok else msg,
                EMERALD_OK if ok else BLOOD_BRIGHT,
            )
            return (True, self._emit_engine_events(engine, evs))
        return (True, [])

    def _attempt_drop_held(self, pos: tuple[int, int], engine: GameEngine) -> tuple[bool, list[str]]:
        """Resolve dropping a dragged merchant ware into pack/belt (buy) or dropping a pack item onto the counter (sell)."""
        held = self.held
        p = engine.player
        if held is None or p is None:
            return (False, [])

        # Case A: Dragging a merchant ware onto the hero's 10x4 Pack Grid (or Belt for consumables!)
        if held.source in ("ware_gear", "ware_consumable", "ware_camp_kit"):
            if self.pack_grid_rect.collidepoint(pos):
                cell = self._pack_cell_for_pos(engine, pos, item=held.item)
                self.held = None
                return self._buy_ware_direct(held.source, held.ware_key, held.ware_price, engine, target_xy=cell)
            if held.source == "ware_consumable":
                for attr, rect in self.belt_slot_rects.items():
                    if rect.collidepoint(pos) and attr == held.ware_key:
                        self.held = None
                        return self._buy_ware_direct(held.source, held.ware_key, held.ware_price, engine)
            self.held = None
            return (True, [])

        # Case B: Dragging a hero Pack item onto the Merchant's left counter -> SELL IT!
        if held.source == "pack" and self.counter_rect.collidepoint(pos):
            is_cons = is_consumable_item(held.item)
            if self.merchant == "blacksmith" and not is_cons:
                p.gold += held.item.sell_price
                from sauengard.core.inventory import sync_legacy_views
                sync_legacy_views(p)
                say = engine._merchant_quip("lucino", "sell", "Pleasure doing business with ya'.")
                self.quip = say
                self.set_status(f"Sold {held.item.name} to Lucino (+{held.item.sell_price} GP).", EMERALD_OK)
                from sauengard.core.events import LogEvent
                engine.log_history.append(LogEvent(f"Sold {held.item.name} to Lucino for {held.item.sell_price} GP.", "loot"))
                self.held = None
                return (True, ["sfx:gold_coins"])
            if self.merchant == "chemist" and is_cons:
                p.gold += held.item.sell_price
                from sauengard.core.inventory import sync_legacy_views
                sync_legacy_views(p)
                say = engine._merchant_quip("jahns", "sell", "Pleasure doing business with ya'!")
                self.quip = say
                self.set_status(f"Sold {held.item.name} to Jahns (+{held.item.sell_price} GP).", EMERALD_OK)
                from sauengard.core.events import LogEvent
                engine.log_history.append(LogEvent(f"Sold {held.item.name} to Jahns for {held.item.sell_price} GP.", "loot"))
                self.held = None
                return (True, ["sfx:gold_coins"])
            # Wrong merchant for this item type -> restore cleanly with helpful banter!
            self._restore_held(engine)
            msg = (
                "Sell phials and scrolls to Jahns down the lane!"
                if self.merchant == "blacksmith"
                else ("Sell steel & armor to Lucino at the Forge!" if self.merchant == "chemist" else "Oswin only trades road wares—sell gear to Lucino or Jahns.")
            )
            self.quip = msg
            self.set_status(msg, TEXT_GOLD)
            return (True, [])

        # Case C: Dragging a hero Pack item onto another cell of their own 10x4 Pack Grid (move or Diablo swap!)
        if held.source == "pack" and self.pack_grid_rect.collidepoint(pos):
            cell = self._pack_cell_for_pos(engine, pos, item=held.item)
            if cell is not None:
                ok, _entry, displaced = engine.inventory_grid_place_or_swap("pack", held.item, cell[0], cell[1])
                if ok:
                    if displaced is not None:
                        self.held = MerchantHeldItem(
                            item=displaced,
                            source="pack",
                            origin_gx=cell[0],
                            origin_gy=cell[1],
                            press_pos=pos,
                            dragged=False,
                        )
                    else:
                        self.held = None
                    return (True, ["sfx:equip_gear"])
            self.set_status("Blocked — overlaps multiple items.", BLOOD_BRIGHT)
            return (True, [])

        # Anywhere else -> restore safely!
        self._restore_held(engine)
        return (True, ["sfx:scroll_read"])

    def _dispatch_merchant_button(self, action_id: str, engine: GameEngine) -> tuple[bool, list[str]]:
        if self.held is not None:
            self._restore_held(engine)
        if action_id == "merch_leave":
            self.close(engine)
            return (True, ["merch_leave"])
        if action_id == "merch_sort_pack":
            ok, msg = engine.inventory_auto_sort("pack")
            self.set_status(msg, EMERALD_OK if ok else TEXT_MUTED)
            return (True, ["sfx:equip_gear"] if ok else [])
        if action_id == "merch_manage_gear":
            return (True, ["prompt:manage"])
        if action_id == "bs_repair_all":
            return (True, ["prompt:repair_all"])
        if action_id == "bs_repair_one":
            return (True, ["prompt:repair_one"])
        if action_id == "bs_hone":
            return (True, ["prompt:hone"])
        if action_id == "bs_temper":
            return (True, ["prompt:temper"])
        if action_id == "bs_liquidate":
            return (True, ["prompt:liquidate"])
        if action_id == "curio_gossip":
            return (True, ["prompt:gossip"])
        return (True, [])

    @staticmethod
    def _emit_engine_events(engine: GameEngine, evs: list[Any]) -> list[str]:
        """Forward engine log events into `engine.log_history` and return SFX actions for `SauengardApp`."""
        from sauengard.core.events import AudioEvent, LogEvent

        actions: list[str] = []
        for ev in evs:
            if isinstance(ev, LogEvent):
                engine.log_history.append(ev)
            elif isinstance(ev, AudioEvent) and ev.channel == "sfx":
                actions.append(f"sfx:{ev.track_id}")
        return actions

    # -----------------------------------------------------------------------
    # Rendering (Portrait Banner + Wares Counter + 10x4 Pack + Quick Belt + Tooltips)
    # -----------------------------------------------------------------------

    def draw(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render the full side-by-side merchant counter, hero pack/belt, tooltips, and dragged item ghost."""
        if not self.is_open or engine.player is None:
            return
        self._compute_layout(viewport, engine)
        p = engine.player
        pr = self.panel_rect

        # Smooth optical edge-darkened dim vignette over Fieldenberg square
        draw_modal_backdrop(surface, viewport, alpha=182)

        shop_mood = {
            "blacksmith": "forge",
            "chemist": "apothecary",
            "curio_cart": "lantern",
        }.get(self.merchant or "blacksmith", "candle")
        draw_ornate_medieval_frame(
            surface,
            pr,
            bg=(17, 14, 20),
            alpha=248,
            border_gold=BORDER_GOLD,
            rim=16,
            lighting_mood=shop_mood,
        )

        # 1. Top Merchant Portrait & Banter Banner
        meta = {
            "blacksmith": (
                "portrait.lucino",
                "LUCINO'S EXPANDED FORGE" if p.town_expansion_stage >= 4 else "LUCINO'S BLACKSMITH",
                "Bring me good iron and I'll keep you breathing down there.",
            ),
            "chemist": (
                "portrait.jahns",
                "JAHNS — QUANTUM CHEMIST",
                "Welcome, welcome! Try not to inhale near the blue alembic.",
            ),
            "curio_cart": (
                "portrait.oswin",
                "OSWIN'S CURIO CART",
                "Fresh mountain-road curios, spring-steel picks, and cut-rate scrolls!",
            ),
        }[self.merchant]
        portrait_key, title_txt, fallback_quip = meta

        port_r = getattr(self, "portrait_rect", pygame.Rect(pr.x + 16, pr.y + 10, 122, 156))
        banner_h = getattr(self, "banner_h", 170)
        pygame.draw.rect(surface, (12, 10, 15), port_r, border_radius=5)
        port_img = self.assets.get_artwork(portrait_key, port_r.width - 4, port_r.height - 4)
        if port_img is not None:
            surface.blit(
                port_img,
                (port_r.centerx - port_img.get_width() // 2, port_r.centery - port_img.get_height() // 2),
            )
        pygame.draw.rect(surface, BORDER_GOLD, port_r, 2, border_radius=5)

        tx = port_r.right + 16
        draw_text_shadow(surface, self.fonts.heading, title_txt, TEXT_GOLD, (tx, pr.y + 12))
        purse_txt = f"Gold: {p.gold:,} GP   •   Lv {p.level}"
        ps = self.fonts.small_bold.render(purse_txt, True, TEXT_GOLD)
        surface.blit(ps, (pr.right - 110 - ps.get_width(), pr.y + 17))

        # Word-wrapped live merchant banter beside the larger painted portrait
        quote = self.quip or fallback_quip
        quote_w = max(240, pr.right - 22 - tx)
        q_lines = wrap_text(f"\"{quote}\"", self.fonts.body, quote_w)[:4]
        qy = pr.y + 48
        for ql in q_lines:
            qs = self.fonts.body.render(ql, True, TEXT_SOFT)
            surface.blit(qs, (tx, qy))
            qy += self.fonts.body.get_height() + 3

        div_y = pr.y + banner_h + 4
        pygame.draw.line(surface, (70, 58, 48), (pr.x + 16, div_y), (pr.right - 16, div_y), 1)

        eff_pos = self._effective_pointer_pos(engine, mouse_pos)

        # 2. Left Column: Merchant Wares Counter (with golden Sell Drop-Zone highlight when holding pack item!)
        self._draw_left_counter(surface, engine, eff_pos)

        # 3. Right Column: Hero's Live 10x4 Pack Grid + Quick Belt
        self._draw_pack_grid(surface, engine, eff_pos)
        self._draw_quick_belt(surface, engine, eff_pos)

        # 4. Tabs & Action Buttons
        for tidx, tb in enumerate(self.tab_buttons):
            is_tfoc = (self.kb_focus_active and self.focus_zone == "tabs" and tidx == self.tab_idx)
            draw_button(surface, tb, self.fonts, eff_pos, focused=is_tfoc)
        for bidx, btn in enumerate(self.buttons):
            is_bfoc = (self.kb_focus_active and self.focus_zone == "buttons" and bidx == self.btn_idx)
            draw_button(surface, btn, self.fonts, eff_pos, focused=is_bfoc)

        # Crisp gold spatial focus reticle for wares, 10x4 Pack cells, and Quick Belt slots
        if self.kb_focus_active and self.focus_zone not in ("tabs", "buttons"):
            fr = self._focused_target_rect(engine)
            if fr is not None:
                pygame.draw.rect(surface, TEXT_GOLD, fr.inflate(4, 4), 2, border_radius=4)
                pygame.draw.rect(surface, (255, 244, 198), fr.inflate(2, 2), 1, border_radius=3)

        # 5. Footer status / controls hint
        foot_y = pr.bottom - 24
        if self.status_banner:
            ss = self.fonts.small_bold.render(self.status_banner, True, self.status_color)
            surface.blit(ss, (pr.x + 18, foot_y))
        else:
            hints = {
                "blacksmith": "Arrows/Tab + Enter (Place/Move) • Space/R-Click (Instant Buy/Sell) • Esc: Leave",
                "chemist": "Arrows/Tab + Enter (Place/Move) • Space/R-Click (Buy/Sell Pack & Bandolier) • Esc: Leave",
                "curio_cart": "Arrows/Tab + Enter (Buy/Move Pack) • Space/R-Click (Instant Buy) • Esc: Leave",
            }[self.merchant]
            hs = self.fonts.micro.render(hints, True, TEXT_MUTED)
            surface.blit(hs, (pr.x + 18, foot_y + 2))

        # 6. Floating cursor item OR Diablo hover tooltip (follows either mouse or spatial cursor!)
        if self.held is not None:
            self._draw_held_cursor_item(surface, eff_pos)
        else:
            h_item, h_kind, h_price, h_hint = self._hovered_tooltip_data(engine, eff_pos)
            if h_item is not None:
                self._draw_merchant_tooltip(surface, engine, h_item, h_kind, h_price, h_hint, eff_pos)

    def _draw_left_counter(self, surface: pygame.Surface, engine: GameEngine, mouse_pos: tuple[int, int]) -> None:
        """Draw the left merchant pane (sell-drop highlight, tabs, ware cards, and repair/upgrade buttons)."""
        cr = self.counter_rect
        # Subtle golden sell-target glow when dragging a sellable Pack item over Lucino/Jahns' counter!
        if self.held is not None and self.held.source == "pack" and cr.collidepoint(mouse_pos):
            is_cons = is_consumable_item(self.held.item)
            can_sell_here = (self.merchant == "blacksmith" and not is_cons) or (self.merchant == "chemist" and is_cons)
            ov = pygame.Surface((cr.width, cr.height), pygame.SRCALPHA)
            ov.fill((228, 186, 72, 42) if can_sell_here else (220, 56, 62, 42))
            surface.blit(ov, cr.topleft)
            pygame.draw.rect(surface, TEXT_GOLD if can_sell_here else BLOOD_BRIGHT, cr, 2, border_radius=5)

        for kind, _key, it, price, en, rect, meta in self.ware_slots:
            hovered = (self.held is None) and rect.collidepoint(mouse_pos)
            tier = item_rarity_tier(it) if it is not None else "mundane"
            bg = (32, 27, 36) if hovered else (22, 19, 25)
            edge = TEXT_GOLD if (hovered and en) else (RARITY_COLORS[tier][0] if en else (64, 56, 54))
            pygame.draw.rect(surface, bg, rect, border_radius=5)
            pygame.draw.rect(surface, edge, rect, 2 if hovered else 1, border_radius=5)

            # Left painted icon well
            ic_sz = min(rect.height - 10, 48)
            ic_r = pygame.Rect(rect.x + 7, rect.centery - ic_sz // 2, ic_sz, ic_sz)
            pygame.draw.rect(surface, (15, 13, 18), ic_r, border_radius=4)
            if it is not None:
                icon = self.assets.get_item_icon(it, ic_sz - 4, ic_sz - 4)
                if icon is not None:
                    if not en:
                        icon = icon.copy()
                        icon.set_alpha(120)
                    surface.blit(icon, (ic_r.centerx - icon.get_width() // 2, ic_r.centery - icon.get_height() // 2))
            elif kind == "curio_mystery":
                sat = self.assets.get_prop("abandoned_satchel")
                if sat is not None:
                    sc = pygame.transform.smoothscale(sat, (ic_sz - 4, ic_sz - 4))
                    surface.blit(sc, (ic_r.x + 2, ic_r.y + 2))
            elif kind == "curio_lockpick":
                # Crisp hand-drawn brass lockpick pair inside well
                cx, cy = ic_r.center
                pygame.draw.line(surface, (206, 172, 94), (cx - 10, cy + 10), (cx + 9, cy - 9), 3)
                pygame.draw.line(surface, (166, 178, 196), (cx - 6, cy + 12), (cx + 12, cy - 6), 2)
                pygame.draw.circle(surface, (232, 196, 112), (cx - 10, cy + 10), 4, 2)

            tx = ic_r.right + 8
            max_txt_w = max(40, rect.right - tx - 8)
            if kind == "ware_gear" and it is not None:
                gw, gh = item_grid_size(it)
                nm = it.name
                while len(nm) > 4 and self.fonts.small_bold.size(nm)[0] > max_txt_w:
                    nm = nm[:-2].rstrip() + "…"
                ns = self.fonts.small_bold.render(nm, True, RARITY_COLORS[tier][1] if en else TEXT_MUTED)
                surface.blit(ns, (tx, rect.y + 5))

                if meta.get("dup"):
                    st_txt, st_col = "Owned", EMERALD_OK
                elif not meta.get("lvl_ok"):
                    st_txt, st_col = f"Req Lv {it.minimum_level}", BLOOD_BRIGHT
                else:
                    st_txt, st_col = f"{price} GP", TEXT_GOLD if meta.get("gold_ok") else BLOOD_BRIGHT
                ps = self.fonts.small_bold.render(st_txt, True, st_col)
                surface.blit(ps, (tx, rect.y + 23))

                if it.item_type == "Weapons":
                    hand_bit = "2H" if it.two_handed else "1H"
                else:
                    hand_bit = f"Pack {gw}×{gh}"
                sub = self.fonts.micro.render(f"{hand_bit}  •  Lv {it.minimum_level}", True, (222, 184, 124) if it.two_handed else TEXT_MUTED)
                surface.blit(sub, (tx, rect.bottom - sub.get_height() - 4))

            elif kind in ("ware_consumable", "ware_camp_kit") and it is not None:
                st_left = meta.get("stock_left")
                st_cap = meta.get("stock_cap")
                sold_out = (st_left is not None) and int(st_left) <= 0
                price_txt = "SOLD OUT" if sold_out else f"{price} GP"
                price_col = (156, 98, 92) if sold_out else (TEXT_GOLD if en else BLOOD_BRIGHT)
                price_s = self.fonts.small_bold.render(price_txt, True, price_col)
                surface.blit(price_s, (rect.right - price_s.get_width() - 10, rect.y + 6))
                ns = self.fonts.small_bold.render(it.name, True, RARITY_COLORS[tier][1] if en else TEXT_MUTED)
                surface.blit(ns, (tx, rect.y + 6))
                desc = self.fonts.micro.render(str(meta.get("desc", "")), True, TEXT_MUTED)
                surface.blit(desc, (tx, rect.y + 24))
                owned = int(meta.get("owned", 0))
                if st_left is not None and st_cap:
                    foot = f"Have: {owned}  •  Stock: {int(st_left)}/{int(st_cap)}"
                else:
                    foot = f"Have: {owned}"
                ow = self.fonts.micro.render(foot, True, EMERALD_OK if (owned > 0 and not sold_out) else TEXT_MUTED)
                surface.blit(ow, (tx, rect.bottom - ow.get_height() - 4))

            else:
                badge_s = self.fonts.small_bold.render(str(meta.get("badge", "")), True, TEXT_GOLD if en else TEXT_MUTED)
                surface.blit(badge_s, (rect.right - badge_s.get_width() - 10, rect.y + 8))
                title_s = self.fonts.small_bold.render(str(meta.get("title", "")), True, TEXT_BONE if en else TEXT_MUTED)
                surface.blit(title_s, (tx, rect.y + 8))
                desc_s = self.fonts.micro.render(str(meta.get("desc", "")), True, TEXT_MUTED)
                surface.blit(desc_s, (tx, rect.y + 32))

        if self.merchant == "blacksmith" and self.wares_max_scroll_row > 0:
            sr = self.wares_shelf_rect
            track = pygame.Rect(sr.right - 7, sr.y + 2, 5, max(24, sr.height - 4))
            pygame.draw.rect(surface, (28, 25, 34), track, border_radius=2)
            thumb_h = max(24, int(track.height * (self.wares_vis_rows / max(1, self.wares_total_rows))))
            frac = self.wares_scroll_row / float(max(1, self.wares_max_scroll_row))
            thumb_y = track.y + int((track.height - thumb_h) * frac)
            pygame.draw.rect(surface, BORDER_GOLD, (track.x, thumb_y, track.width, thumb_h), border_radius=2)

        if self.merchant == "chemist":
            note = self.fonts.micro.render(
                "Tip: R-Click any vial in Pack/Bandolier (or drag left) to sell to Jahns",
                True,
                TEXT_GOLD,
            )
            surface.blit(note, (cr.x + 2, cr.bottom - 20))

    def _draw_pack_grid(self, surface: pygame.Surface, engine: GameEngine, mouse_pos: tuple[int, int]) -> None:
        assert engine.player is not None
        grid = engine.player.pack_grid
        gr = self.pack_grid_rect
        c = self.pack_cell_px

        hdr = self.fonts.micro.render(f"YOUR 10×4 PACK   ({grid.used_cells()}/{grid.total_cells()} cells)", True, TEXT_GOLD)
        surface.blit(hdr, (gr.x, gr.y - 17))

        pygame.draw.rect(surface, (14, 12, 16), gr.inflate(4, 4), border_radius=4)
        for gy in range(grid.rows):
            for gx in range(grid.cols):
                cr = pygame.Rect(gr.x + gx * c, gr.y + gy * c, c, c)
                pygame.draw.rect(surface, (23, 20, 24), cr)
                pygame.draw.rect(surface, (46, 40, 38), cr, 1)

        for entry in grid.entries:
            ir = pygame.Rect(gr.x + entry.gx * c + 2, gr.y + entry.gy * c + 2, entry.gw * c - 4, entry.gh * c - 4)
            tier = item_rarity_tier(entry.item)
            hovered = (self.held is None) and ir.collidepoint(mouse_pos)
            tint = pygame.Surface((ir.width, ir.height), pygame.SRCALPHA)
            tint.fill(RARITY_FILLS[tier])
            surface.blit(tint, ir.topleft)
            pygame.draw.rect(surface, TEXT_GOLD if hovered else RARITY_COLORS[tier][0], ir, 2 if hovered else 1, border_radius=3)
            icon = self.assets.get_item_icon(entry.item, ir.width - 4, ir.height - 4)
            if icon is not None:
                surface.blit(icon, (ir.centerx - icon.get_width() // 2, ir.centery - icon.get_height() // 2))

        # Live Diablo footprint highlight when dragging either a ware to buy OR a pack item to rearrange!
        if self.held is not None and gr.collidepoint(mouse_pos):
            cell = self._pack_cell_for_pos(engine, mouse_pos, item=self.held.item)
            if cell is not None:
                gw, gh = item_grid_size(self.held.item)
                hits = grid.overlapping(self.held.item, cell[0], cell[1])
                if hits is not None and len(hits) == 0:
                    hi_fill, hi_edge = (52, 206, 112, 86), EMERALD_OK
                elif self.held.source == "pack" and hits is not None and len(hits) == 1:
                    hi_fill, hi_edge = (232, 186, 68, 92), TEXT_GOLD
                else:
                    hi_fill, hi_edge = (224, 58, 66, 98), BLOOD_BRIGHT
                hr = pygame.Rect(gr.x + cell[0] * c + 1, gr.y + cell[1] * c + 1, gw * c - 2, gh * c - 2)
                ov = pygame.Surface((hr.width, hr.height), pygame.SRCALPHA)
                ov.fill(hi_fill)
                surface.blit(ov, hr.topleft)
                pygame.draw.rect(surface, hi_edge, hr, 2, border_radius=3)

        pygame.draw.rect(surface, BORDER_GOLD, gr.inflate(4, 4), 1, border_radius=4)

    def _draw_quick_belt(self, surface: pygame.Surface, engine: GameEngine, mouse_pos: tuple[int, int]) -> None:
        assert engine.player is not None
        p = engine.player
        if not self.belt_slot_rects:
            return
        first_r = next(iter(self.belt_slot_rects.values()))
        hdr = self.fonts.micro.render("BANDOLIER (CAP 2 + PACK AUTO-BACKFILL)", True, TEXT_GOLD)
        surface.blit(hdr, (first_r.x, first_r.y - 16))
        for attr, iid, _itype, short_lbl in BELT_SLOTS:
            rect = self.belt_slot_rects[attr]
            b_cnt = int(getattr(p, attr, 0))
            pk_cnt = pack_consumable_count(p, attr)
            hovered = rect.collidepoint(mouse_pos)
            pygame.draw.rect(surface, (24, 20, 26), rect, border_radius=4)
            pygame.draw.rect(surface, BORDER_GOLD if hovered else (86, 74, 62), rect, 2 if hovered else 1, border_radius=4)
            icon = self.assets.get_item_icon(iid, rect.height - 14, rect.height - 14)
            if icon is not None:
                if b_cnt <= 0:
                    icon = icon.copy()
                    icon.set_alpha(64)
                surface.blit(icon, (rect.x + 5, rect.centery - icon.get_height() // 2))
            cs = self.fonts.small_bold.render(f"{b_cnt}/{BELT_SLOT_CAP}", True, TEXT_BONE if b_cnt > 0 else TEXT_MUTED)
            surface.blit(cs, (rect.right - cs.get_width() - 4, rect.y + 4))
            if pk_cnt > 0:
                rs = self.fonts.micro.render(f"+{pk_cnt}", True, EMERALD_OK)
                surface.blit(rs, (rect.right - rs.get_width() - 4, rect.bottom - rs.get_height() - 3))
            else:
                ls = self.fonts.micro.render(short_lbl, True, TEXT_MUTED)
                surface.blit(ls, (rect.right - ls.get_width() - 4, rect.bottom - ls.get_height() - 3))

    def _draw_held_cursor_item(self, surface: pygame.Surface, mouse_pos: tuple[int, int]) -> None:
        assert self.held is not None
        gw, gh = item_grid_size(self.held.item)
        c = self.pack_cell_px
        icon = self.assets.get_item_icon(self.held.item, gw * c - 2, gh * c - 2)
        if icon is not None:
            surface.blit(icon, (mouse_pos[0] - icon.get_width() // 2, mouse_pos[1] - icon.get_height() // 2))

    def _draw_merchant_tooltip(
        self,
        surface: pygame.Surface,
        engine: GameEngine,
        item: Item,
        kind: str,
        price: int,
        hint: str,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Draw a rarity-bordered hover tooltip with stats, buy/sell price, and equipped comparison deltas."""
        assert engine.player is not None
        p = engine.player
        tier = item_rarity_tier(item)
        border_col, title_col = RARITY_COLORS[tier]
        gw, gh = item_grid_size(item)

        lines: list[tuple[str, tuple[int, int, int], pygame.font.Font]] = [
            (item.name, title_col, self.fonts.body_bold),
            (f"{item.item_type}   •   Footprint {gw}×{gh}", TEXT_MUTED, self.fonts.micro),
        ]
        if item.item_type == "Weapons":
            lines.append((f"Damage Bonus: +{item.damage_bonus}   |   To-Hit: +{item.to_hit_bonus}", TEXT_BONE, self.fonts.small))
            w_col = (
                (234, 184, 112)
                if item.weapon_damage_type == "crushing"
                else ((236, 152, 92) if item.weapon_damage_type == "cleaving" else (196, 206, 224))
            )
            lines.append((f"{item.handedness_label}  •  {item.weapon_type_label}", w_col, self.fonts.small_bold))
            if item.two_handed:
                lines.append(("Two-Handed Heft: 1.5× STR, +15% DMG, -1 Crit • Slings Shield", (228, 188, 122), self.fonts.micro))
            lines.append((item.weapon_matchup_summary, TEXT_SOFT, self.fonts.micro))
            for aff_line in item.affix_summary_lines:
                lines.append((f"• {aff_line}", QUANTUM_BRIGHT if (item.prefix_id and item.suffix_id) else EMERALD_OK, self.fonts.micro))
        elif item.item_type == "Armor":
            lines.append((f"Armor Class: +{item.ac + item.armor_bonus}  (Base {item.ac}, Bonus +{item.armor_bonus})", TEXT_BONE, self.fonts.small))
        elif item.item_type == "Shields":
            lines.append((f"Armor Class: +{item.ac}", TEXT_BONE, self.fonts.small))
        elif item.item_type == "Boots":
            boot_bits = [f"Armor Class: +{item.ac}"]
            if item.stealth:
                boot_bits.append(f"Stealth +{item.stealth}")
            lines.append(("   |   ".join(boot_bits), TEXT_BONE, self.fonts.small))
        elif item.item_type == "Cloaks":
            lines.append((f"Stealth +{item.stealth}" + (f"   |   AC +{item.ac}" if item.ac else ""), TEXT_BONE, self.fonts.small))

        if not is_consumable_item(item):
            cmp = compare_item_to_equipped(p, item)
            if cmp.get("slot_key") is not None:
                eq_item = cmp.get("equipped")
                eq_lbl = eq_item.name if eq_item is not None else "Empty"
                deltas = cmp.get("deltas", {})
                if deltas:
                    dmap = {"dmg": "DMG", "hit": "To-Hit", "ac": "AC", "stealth": "Stealth", "regen": "Regen", "protect": "Prot"}
                    parts = [f"{'+' if v > 0 else ''}{v} {dmap.get(k, k)}" for k, v in deltas.items()]
                    net = sum(deltas.values())
                    d_col = EMERALD_OK if net > 0 else (BLOOD_BRIGHT if net < 0 else TEXT_GOLD)
                    lines.append((f"vs. Equipped ({eq_lbl}):  " + ",  ".join(parts), d_col, self.fonts.small_bold))
                else:
                    lines.append((f"vs. Equipped ({eq_lbl}):  Same stats", TEXT_SOFT, self.fonts.small_bold))

        if kind in ("buy_gear", "buy_consumable"):
            lines.append((f"Buy Price: {price:,} GP", TEXT_GOLD if p.gold >= price else BLOOD_BRIGHT, self.fonts.small_bold))
            if kind == "buy_gear":
                lines.append((f"Required Level: {item.minimum_level}", EMERALD_OK if p.level >= item.minimum_level else BLOOD_BRIGHT, self.fonts.micro))
        elif price > 0:
            lines.append((f"Sell Value: {price:,} GP", TEXT_GOLD, self.fonts.small_bold))

        if hint:
            lines.append((hint, TEXT_MUTED, self.fonts.micro))

        max_w = max(f.size(t)[0] for t, _, f in lines)
        box_w = min(450, max(220, max_w + 26))
        box_h = 18 + sum(f.get_height() + 4 for _, _, f in lines)
        sw, sh = surface.get_size()
        tx = mouse_pos[0] + 18
        ty = mouse_pos[1] + 14
        if tx + box_w > sw - 12:
            tx = max(12, mouse_pos[0] - box_w - 14)
        if ty + box_h > sh - 12:
            ty = max(12, sh - box_h - 12)

        tr = pygame.Rect(tx, ty, box_w, box_h)
        panel = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
        panel.fill((12, 10, 16, 244))
        surface.blit(panel, tr.topleft)
        pygame.draw.rect(surface, border_col, tr, 2, border_radius=5)
        cy = tr.y + 10
        for txt, col, font in lines:
            surface.blit(font.render(txt, True, col), (tr.x + 12, cy))
            cy += font.get_height() + 4
