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
    BELT_SLOT_COUNT,
    EQUIP_SLOTS,
    compare_item_to_equipped,
    ensure_belt_slots_len,
    get_equipped_for_slot,
    is_consumable_item,
    is_placeholder_item,
    item_grid_size,
    item_rarity_tier,
    pack_consumable_count,
    place_item_in_belt_slot,
    set_equipped_for_slot,
    slot_key_for_item,
    sync_legacy_views,
    total_consumable_count,
)
from sauengard.core.models import Item
from sauengard.gfx.inventory_ui import BELT_SHORT_TAG_BY_ATTR, RARITY_COLORS, RARITY_FILLS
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


# Blacksmith category tabs shown across the top of Lucino's Wares counter (including Iron Stash & Buyback!)
BLACKSMITH_TABS: tuple[tuple[str, str], ...] = (
    ("Weapons", "Weapons"),
    ("Armor", "Armor"),
    ("Shields", "Shields"),
    ("BootsCloaks", "Boots/Cloak"),
    ("IronStash", "Iron Stash"),
    ("Buyback", "Buyback"),
)

# FATE: The Traitor Soul style 8-slot proportional Hero Paperdoll rendered above the 10x4 Pack across all town shops
_MERCHANT_WARGEAR_ORDER: tuple[tuple[str, str], ...] = (
    ("swap_weapon", "Set II"),
    ("weapon", "Weapon"),
    ("armor", "Armor"),
    ("shield", "Shield"),
    ("cloak", "Cloak"),
    ("ring_of_reg", "Regen"),
    ("boots", "Boots"),
    ("ring_of_prot", "Prot"),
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
    """Item lifted on cursor inside a shop (from hero's Pack, Belt, Wargear, Iron Stash, or merchant stock)."""

    item: Item
    source: str  # "pack" | "belt" | "stash" | "equip" | "ware_gear" | "ware_consumable" | "ware_camp_kit" | "ware_buyback"
    origin_gx: int = 0
    origin_gy: int = 0
    origin_slot: str = ""
    origin_belt_idx: int = -1
    ware_key: str = ""  # item_id for gear, belt attr for consumable, str(idx) for buyback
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
        self.chem_tab: str = "Wares"
        self.quip: str = ""
        self.status_banner: str = ""
        self.status_color: tuple[int, int, int] = TEXT_SOFT
        self.status_timer: float = 0.0
        self.held: MerchantHeldItem | None = None

        # Cached interactive rects rebuilt cleanly each frame on draw
        self.panel_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.counter_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.wargear_panel_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.wargear_stats_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.equip_slot_rects: dict[str, pygame.Rect] = {}
        self.pack_grid_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.pack_cell_px: int = 36
        self.stash_grid_rect: pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self.stash_sell_drop_rect: pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self.stash_cell_px: int = 24
        self.belt_slot_rects: dict[int, pygame.Rect] = {}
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
            self.chem_tab = "Wares"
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
        """Return any held pack, stash, or equipped item safely to its origin (merchant preview drags simply vanish)."""
        held = self.held
        self.held = None
        if held is None or engine.player is None:
            return
        p = engine.player
        if held.source == "pack":
            if p.pack_grid.can_place(held.item, held.origin_gx, held.origin_gy):
                p.pack_grid.place_at(held.item, held.origin_gx, held.origin_gy)
            else:
                p.pack_grid.add_auto(held.item)
            sync_legacy_views(p)
        elif held.source == "belt":
            slots = ensure_belt_slots_len(p)
            if 0 <= held.origin_belt_idx < BELT_SLOT_COUNT and slots[held.origin_belt_idx] is None:
                place_item_in_belt_slot(p, held.origin_belt_idx, held.item)
            else:
                p.pack_grid.add_auto(held.item)
            sync_legacy_views(p)
        elif held.source == "stash":
            if p.stash_grid.can_place(held.item, held.origin_gx, held.origin_gy):
                p.stash_grid.place_at(held.item, held.origin_gx, held.origin_gy)
            else:
                p.stash_grid.add_auto(held.item)
            sync_legacy_views(p)
        elif held.source == "equip":
            if held.origin_slot == "swap_weapon":
                p.swap_weapon = held.item
            elif held.origin_slot:
                set_equipped_for_slot(p, held.origin_slot, held.item)
            else:
                p.pack_grid.add_auto(held.item)
            sync_legacy_views(p)

    # -----------------------------------------------------------------------
    # Layout Computation (side-by-side Merchant Counter/Stash <-> Wargear + Pack + Belt)
    # -----------------------------------------------------------------------

    def _compute_layout(self, viewport: pygame.Rect, engine: GameEngine) -> None:
        """Compute responsive split-counter layout: wares/Iron Stash (left) and permanent Wargear + Pack + Belt (right)."""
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
        self.equip_slot_rects.clear()
        self.belt_slot_rects.clear()
        self.ware_slots.clear()
        self.stash_grid_rect = pygame.Rect(0, 0, 0, 0)
        self.stash_sell_drop_rect = pygame.Rect(0, 0, 0, 0)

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

        # Full-scale shopkeeper portrait on the left; full-height FATE Hero Inventory (Paperdoll + Pack + Belt) on the right!
        self.banner_h = max(124, min(176, int(pr.height * 0.25)))
        port_h = self.banner_h - 14
        port_w = int(round(port_h * 0.78))
        self.portrait_rect = pygame.Rect(pr.x + 16, pr.y + 10, port_w, port_h)

        # Two-column FATE: The Traitor Soul split: Merchant Portrait+Counter (left) <-> Full-Height Hero Paperdoll+Pack+Belt (right)
        body_y = pr.y + self.banner_h + 10
        body_h = pr.bottom - body_y - 26
        right_top_y = pr.y + 54
        right_body_h = pr.bottom - right_top_y - 26
        gap = 16
        belt_h = 44 if right_body_h >= 500 else 40
        ctrl_h = 28
        pack_cell = max(26, min(42, (pr.width - 36 - gap) // 20, (right_body_h - belt_h - ctrl_h - 230) // 4))
        self.pack_cell_px = pack_cell
        pack_w = pack_cell * 10
        pack_h = pack_cell * 4

        right_x = pr.right - 16 - pack_w
        left_x = pr.x + 16
        left_w = max(280, right_x - left_x - gap)

        self.counter_rect = pygame.Rect(left_x, body_y, left_w, body_h)

        # Right Top: HUGE FATE: The Traitor Soul Proportional 8-Slot Hero Paperdoll Chamber!
        wg_y = right_top_y + 16
        avail_doll_h = right_body_h - 16 - (pack_h + 22) - (belt_h + 18) - (ctrl_h + 10)
        doll_h = max(180, min(286, avail_doll_h))
        self.wargear_panel_rect = pygame.Rect(right_x, wg_y, pack_w, doll_h)

        inner_pad = 6
        col_gap = 6
        row_gap = 6
        inner_w = pack_w - inner_pad * 2
        inner_h = doll_h - inner_pad * 2
        row1_h = max(100, int(round((inner_h - row_gap) * 0.63)))
        row2_h = max(56, inner_h - row_gap - row1_h)

        # 5 proportional columns mirroring FATE's iconic tall Weapon / Armor / Shield / Cloak silhouette
        weights = (0.175, 0.200, 0.235, 0.200, 0.190)
        usable_w = inner_w - col_gap * 4
        col_ws = [int(round(usable_w * w)) for w in weights]
        col_ws[2] += usable_w - sum(col_ws)  # absorb rounding pixel into center Armor column
        col_xs: list[int] = []
        cx = right_x + inner_pad
        for cw in col_ws:
            col_xs.append(cx)
            cx += cw + col_gap

        r1_y = wg_y + inner_pad
        r2_y = r1_y + row1_h + row_gap

        # Row 1: Set II (Swap) | Weapon (Set I) | Armor (Center) | Shield | Cloak
        self.equip_slot_rects["swap_weapon"] = pygame.Rect(col_xs[0], r1_y, col_ws[0], row1_h)
        self.equip_slot_rects["weapon"] = pygame.Rect(col_xs[1], r1_y, col_ws[1], row1_h)
        self.equip_slot_rects["armor"] = pygame.Rect(col_xs[2], r1_y, col_ws[2], row1_h)
        self.equip_slot_rects["shield"] = pygame.Rect(col_xs[3], r1_y, col_ws[3], row1_h)
        self.equip_slot_rects["cloak"] = pygame.Rect(col_xs[4], r1_y, col_ws[4], row1_h)

        # Row 2: [Swap] button | Regen Ring | Boots (under Armor) | Prot Ring | Live AC/ATK/HP Readout
        swap_btn_h = min(34, row2_h)
        swap_btn_y = r2_y + (row2_h - swap_btn_h) // 2
        self.buttons.append(
            UIButton(
                pygame.Rect(col_xs[0], swap_btn_y, col_ws[0], swap_btn_h),
                "merch_swap_weapon",
                "Swap" if col_ws[0] >= 56 else "[X]",
                enabled=engine.can_quick_swap_weapon(),
                hotkey="",
                accent=(198, 172, 118),
            )
        )
        self.equip_slot_rects["ring_of_reg"] = pygame.Rect(col_xs[1], r2_y, col_ws[1], row2_h)
        self.equip_slot_rects["boots"] = pygame.Rect(col_xs[2], r2_y, col_ws[2], row2_h)
        self.equip_slot_rects["ring_of_prot"] = pygame.Rect(col_xs[3], r2_y, col_ws[3], row2_h)
        self.wargear_stats_rect = pygame.Rect(col_xs[4], r2_y, col_ws[4], row2_h)

        # Right Middle: 10x4 Pack Grid directly below the Paperdoll Chamber
        pack_y = wg_y + doll_h + 22
        self.pack_grid_rect = pygame.Rect(right_x, pack_y, pack_w, pack_h)

        # Right Lower: 6-slot Quick Belt ([1]-[6]) directly below the 10x4 Pack Grid
        belt_y = self.pack_grid_rect.bottom + 18
        belt_gap = 6
        belt_w = max(40, (pack_w - (BELT_SLOT_COUNT - 1) * belt_gap) // BELT_SLOT_COUNT)
        for i in range(BELT_SLOT_COUNT):
            self.belt_slot_rects[i] = pygame.Rect(right_x + i * (belt_w + belt_gap), belt_y, belt_w, belt_h)

        # Pack utility buttons directly below Quick Belt
        ctrl_y = min(belt_y + belt_h + 8, pr.bottom - 54)
        self.buttons.append(
            UIButton(
                pygame.Rect(right_x, ctrl_y, 120, ctrl_h),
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
                    pygame.Rect(right_x + 128, ctrl_y, max(112, pack_w - 128), ctrl_h),
                    "merch_manage_gear",
                    "360° Hero View",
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
        """Build Lucino's tabbed counter (Weapons, Armor, Shields, Boots/Cloak, Iron Stash) + Forge services."""
        p = engine.player
        assert p is not None
        cr = self.counter_rect

        # 6 tabs across the top of Lucino's counter (4 wares tabs + Iron Stash + Buyback!)
        bb_items = engine.merchant_buyback_items("lucino")
        bb_cnt = len(bb_items)
        tab_gap = 3
        n_tabs = len(BLACKSMITH_TABS)
        tab_candidates = {
            "Weapons": ("Weapons", "Arms", "Wpn"),
            "Armor": ("Armor", "Armor", "Arm"),
            "Shields": ("Shields", "Shields", "Shld"),
            "BootsCloaks": ("Gear", "Gear", "Gear"),
            "IronStash": ("Stash", "Stash", "Stsh"),
            "Buyback": (
                (f"Buyback ({bb_cnt})", f"Buybk({bb_cnt})", f"Back({bb_cnt})")
                if bb_cnt > 0
                else ("Buyback", "Buybk", "Back")
            ),
        }
        # Pick crisp labels that fit cleanly inside cr.width using draw_button's real inner padding (zero ellipsis!)
        avail_w = cr.width - tab_gap * (n_tabs - 1)
        chosen: list[str] = [tab_candidates[k][0] for k, _ in BLACKSMITH_TABS]
        pad_px = 18
        for tier_i in range(2):
            widths = [self.fonts.small_bold.size(lbl)[0] + pad_px for lbl in chosen]
            if sum(widths) <= avail_w:
                break
            chosen = [
                tab_candidates[k][min(tier_i + 1, len(tab_candidates[k]) - 1)]
                for k, _ in BLACKSMITH_TABS
            ]
        raw_w = [max(36, self.fonts.small_bold.size(lbl)[0] + pad_px) for lbl in chosen]
        total_raw = sum(raw_w)
        if total_raw > 0:
            tab_widths = [max(34, int(avail_w * w / total_raw)) for w in raw_w]
            diff = avail_w - sum(tab_widths)
            if tab_widths:
                tab_widths[-1] += diff
        else:
            tab_widths = [avail_w // n_tabs] * n_tabs

        cur_tx = cr.x
        for i, ((cat_key, _lbl), vis_lbl, tw) in enumerate(zip(BLACKSMITH_TABS, chosen, tab_widths)):
            is_act = (self.bs_tab == cat_key)
            if is_act:
                acc = TEXT_GOLD
            elif cat_key == "IronStash":
                acc = QUANTUM_BRIGHT
            elif cat_key == "Buyback" and bb_cnt > 0:
                acc = EMERALD_OK
            else:
                acc = BORDER_IRON
            self.tab_buttons.append(
                UIButton(
                    pygame.Rect(cur_tx, cr.y, tw, 28),
                    f"bs_tab:{cat_key}",
                    vis_lbl,
                    enabled=True,
                    hotkey="",
                    accent=acc,
                )
            )
            cur_tx += tw + tab_gap

        shelf_top = cr.y + 34
        services_h = 76
        shelf_h = max(168, cr.height - 34 - services_h - 8)
        self.wares_shelf_rect = pygame.Rect(cr.x, shelf_top, cr.width, shelf_h)

        if self.bs_tab == "IronStash":
            # Render the hero's live 10x8 Fieldenberg Iron Stash right inside Lucino's Forge!
            self.wares_total_rows = 0
            self.wares_vis_rows = 0
            self.wares_max_scroll_row = 0
            self.wares_scroll_row = 0
            stash_rows = max(8, p.stash_grid.rows)
            hdr_band = 24
            sell_band = 30
            sc = max(18, min(32, (cr.width - 8) // 10, (shelf_h - hdr_band - sell_band - 6) // stash_rows))
            self.stash_cell_px = sc
            sw, sh = sc * 10, sc * stash_rows
            sx = cr.x + max(4, (cr.width - sw) // 2)
            sy = shelf_top + hdr_band + max(0, (shelf_h - hdr_band - sell_band - 6 - sh) // 2)
            self.stash_grid_rect = pygame.Rect(sx, sy, sw, sh)
            self.stash_sell_drop_rect = pygame.Rect(sx, sy + sh + 6, sw, 26)
            tidy_w = 64
            self.buttons.append(
                UIButton(
                    pygame.Rect(sx + sw - tidy_w, shelf_top + 1, tidy_w, 20),
                    "merch_sort_stash",
                    "Tidy",
                    enabled=True,
                    hotkey="",
                    accent=BORDER_GOLD,
                )
            )
        elif self.bs_tab == "Buyback":
            cols = 2
            total_rows = max(1, (len(bb_items) + cols - 1) // cols)
            card_gap = 6
            card_h = min(78, max(60, (shelf_h - card_gap * 3) // 4))
            vis_rows = max(1, (shelf_h + card_gap) // (card_h + card_gap))
            self.wares_total_rows = total_rows
            self.wares_vis_rows = vis_rows
            self.wares_max_scroll_row = max(0, total_rows - vis_rows)
            self.wares_scroll_row = max(0, min(self.wares_max_scroll_row, self.wares_scroll_row))
            bar_reserve = 12 if self.wares_max_scroll_row > 0 else 0
            card_w = (cr.width - bar_reserve - card_gap * (cols - 1)) // cols
            start_idx = self.wares_scroll_row * cols
            end_idx = min(len(bb_items), (self.wares_scroll_row + vis_rows) * cols)
            for vis_i, (it, price) in enumerate(bb_items[start_idx:end_idx]):
                bb_idx = start_idx + vis_i
                col = vis_i % cols
                row = vis_i // cols
                rx = cr.x + col * (card_w + card_gap)
                ry = shelf_top + row * (card_h + card_gap)
                can_buy = p.gold >= price
                self.ware_slots.append(
                    (
                        "ware_buyback",
                        str(bb_idx),
                        it,
                        price,
                        can_buy,
                        pygame.Rect(rx, ry, card_w, card_h),
                        {"gold_ok": can_buy, "bb_idx": bb_idx, "merchant": "lucino"},
                    )
                )
        else:
            # Wares shelf (2 columns of painted Diablo item cards — cleanly scrollable when stock exceeds shelf height!)
            stock = engine.merchant_blacksmith_stock(self.bs_tab)
            cols = 2
            total_rows = max(1, (len(stock) + cols - 1) // cols)
            card_gap = 6
            natural_h = (shelf_h - card_gap * max(0, total_rows - 1)) // total_rows
            if natural_h >= 58:
                card_h = min(82, natural_h)
                vis_rows = total_rows
            else:
                card_h = 60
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

        # Forge service strip cleanly along bottom of Lucino's left counter (2 rows)
        srv_y = cr.bottom - services_h
        bw = (cr.width - 12) // 3
        bh = 34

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

        for col_i, (aid, lbl, en, acc) in enumerate(row1):
            self.buttons.append(
                UIButton(pygame.Rect(cr.x + col_i * (bw + 6), srv_y, bw, bh), aid, lbl, enabled=en, hotkey="", accent=acc)
            )
        # Row 2: Temper (+1) on left, wide Sell All Scrap button spanning columns 2-3
        self.buttons.append(
            UIButton(
                pygame.Rect(cr.x, srv_y + bh + 6, bw, bh),
                "bs_temper",
                temper_lbl,
                enabled=(p.town_expansion_stage >= 4 and len(temper_elig) > 0),
                hotkey="",
                accent=QUANTUM_BRIGHT,
            )
        )
        wide_w = cr.width - bw - 6
        liq_lbl = "Sell Entire Pack"
        self.buttons.append(
            UIButton(
                pygame.Rect(cr.x + bw + 6, srv_y + bh + 6, wide_w, bh),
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
        bb_items = engine.merchant_buyback_items("jahns")
        bb_cnt = len(bb_items)
        tab_gap = 6
        tab_w = (cr.width - tab_gap) // 2
        for i, (ckey, clbl) in enumerate(
            (
                ("Wares", "Apothecary Wares"),
                ("Buyback", f"Buyback ({bb_cnt})" if bb_cnt > 0 else "Buyback"),
            )
        ):
            is_act = (self.chem_tab == ckey)
            acc = TEXT_GOLD if is_act else (EMERALD_OK if (ckey == "Buyback" and bb_cnt > 0) else BORDER_IRON)
            self.tab_buttons.append(
                UIButton(
                    pygame.Rect(cr.x + i * (tab_w + tab_gap), cr.y, tab_w, 26),
                    f"chem_tab:{ckey}",
                    clbl,
                    enabled=True,
                    hotkey="",
                    accent=acc,
                )
            )
        shelf_top = cr.y + 32
        shelf_h = max(140, cr.height - 32 - 26)
        self.wares_shelf_rect = pygame.Rect(cr.x, shelf_top, cr.width, shelf_h)

        if self.chem_tab == "Buyback":
            row_gap = 6
            row_h = max(50, min(64, (shelf_h - row_gap * 5) // 6))
            vis_rows = max(1, (shelf_h + row_gap) // (row_h + row_gap))
            self.wares_total_rows = max(1, len(bb_items))
            self.wares_vis_rows = vis_rows
            self.wares_max_scroll_row = max(0, len(bb_items) - vis_rows)
            self.wares_scroll_row = max(0, min(self.wares_max_scroll_row, self.wares_scroll_row))
            for vis_i, (it, price) in enumerate(bb_items[self.wares_scroll_row : self.wares_scroll_row + vis_rows]):
                bb_idx = self.wares_scroll_row + vis_i
                ry = shelf_top + vis_i * (row_h + row_gap)
                can_buy = p.gold >= price
                self.ware_slots.append(
                    (
                        "ware_buyback",
                        str(bb_idx),
                        it,
                        price,
                        can_buy,
                        pygame.Rect(cr.x, ry, cr.width, row_h),
                        {"gold_ok": can_buy, "bb_idx": bb_idx, "merchant": "jahns"},
                    )
                )
            return

        self.wares_total_rows = 5
        self.wares_vis_rows = 5
        self.wares_max_scroll_row = 0
        self.wares_scroll_row = 0
        row_gap = 6
        row_h = max(50, min(68, (shelf_h - row_gap * 4) // 5))
        for i, (attr, iid, _itype, _short) in enumerate(BELT_SLOTS):
            it = Item.from_catalog(engine.data, iid)
            stock_key = f"jahns:{attr}"
            st_left = engine.merchant_stock_left(stock_key)
            st_cap = engine.merchant_stock_cap(stock_key)
            can_buy = (st_left > 0) and (p.gold >= it.buy_price)
            ry = shelf_top + i * (row_h + row_gap)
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

    def _stash_cell_for_pos(
        self,
        engine: GameEngine,
        pos: tuple[int, int],
        *,
        item: Item | None = None,
    ) -> tuple[int, int] | None:
        if engine.player is None or self.stash_grid_rect.width <= 0 or not self.stash_grid_rect.collidepoint(pos):
            return None
        grid = engine.player.stash_grid
        rx = pos[0] - self.stash_grid_rect.x
        ry = pos[1] - self.stash_grid_rect.y
        c = self.stash_cell_px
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

        # 0. Hovering Compact Equipped Wargear Strip (always visible on right!)
        for skey, rect in self.equip_slot_rects.items():
            if rect.collidepoint(mouse_pos):
                if skey == "swap_weapon":
                    sw = p.swap_weapon
                    if sw is not None and not is_placeholder_item(sw):
                        return (sw, "swap", sw.sell_price, "Quick-Swap [X]  •  Drag to Pack/Counter or R-Click to unequip")
                    return (None, "", 0, "")
                it = get_equipped_for_slot(p, skey)
                if not is_placeholder_item(it):
                    row_ph = next((r[4] for r in EQUIP_SLOTS if r[0] == skey), None)
                    hint = (
                        "Equipped  •  R-Click: Unequip  •  Drag left to Sell/Stash"
                        if row_ph
                        else "Equipped  •  Drag another piece here to swap"
                    )
                    return (it, "equip", it.sell_price, hint)
                return (None, "", 0, "")

        # 1. Hovering Fieldenberg Iron Stash tab inside Lucino's Forge
        if self.merchant == "blacksmith" and self.bs_tab == "IronStash" and self.stash_grid_rect.collidepoint(mouse_pos):
            cell = self._stash_cell_for_pos(engine, mouse_pos)
            if cell is not None:
                entry = p.stash_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    if is_consumable_item(entry.item):
                        sh_hint = "Shift+Click / R-Click: Withdraw to Pack  •  L-Drag: Move"
                    else:
                        sh_hint = f"Shift+Click / R-Click: Withdraw  •  Drag to Sell Bar (+{entry.item.sell_price} GP)"
                    return (entry.item, "stash", entry.item.sell_price, sh_hint)

        # 1b. Hovering a merchant ware or buyback card
        for kind, _key, it, price, en, rect, meta in self.ware_slots:
            if rect.collidepoint(mouse_pos) and it is not None:
                if kind == "ware_buyback":
                    hint = (
                        f"Buyback {price} GP (exact refund)  •  Click / R-Click to reclaim"
                        if en
                        else f"Need {price} GP to buy back"
                    )
                    return (it, "buy_gear" if not is_consumable_item(it) else "buy_consumable", price, hint)
                if kind == "ware_gear":
                    if meta.get("dup"):
                        hint = "Already owned"
                    elif not meta.get("lvl_ok"):
                        hint = f"Requires Hero Level {it.minimum_level}"
                    elif not meta.get("gold_ok"):
                        hint = f"Need {price} GP to purchase"
                    else:
                        hint = f"Buy {price} GP  •  Click / R-Click: Buy  •  Drag to Wargear: Buy & Equip"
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
                    r_act = "Load to Belt" if is_cons else "Equip / Swap"
                    if self.merchant == "blacksmith" and self.bs_tab == "IronStash":
                        hint = f"R-Click: {r_act}  •  Shift+Click: Store in Iron Stash  •  L-Drag: Move"
                    elif self.merchant == "blacksmith" and not is_cons:
                        hint = f"R-Click: {r_act}  •  Shift+Click / Drag left: Sell (+{entry.item.sell_price} GP)"
                    elif self.merchant == "chemist" and is_cons:
                        hint = f"R-Click: {r_act}  •  Shift+Click / Drag left: Sell (+{entry.item.sell_price} GP)"
                    else:
                        hint = f"R-Click: {r_act}  •  L-Drag: Move"
                    return (entry.item, "pack", entry.item.sell_price, hint)

        # 3. Hovering a 6-slot Quick Belt socket ([1]-[6])
        slots = ensure_belt_slots_len(p)
        for b_idx, rect in self.belt_slot_rects.items():
            if rect.collidepoint(mouse_pos):
                b_it = slots[b_idx] if 0 <= b_idx < len(slots) else None
                if b_it is not None:
                    if self.merchant == "chemist":
                        hint = f"Belt [{b_idx + 1}]  •  R-Click: Pack  •  Shift+Click / Drag left: Sell (+{b_it.sell_price} GP)"
                    else:
                        hint = f"Belt [{b_idx + 1}]  •  R-Click / Shift+Click: Pack  •  L-Drag: Move"
                    return (b_it, "belt", b_it.sell_price, hint)
                return (None, "", 0, "")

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

    def handle_ui_action(self, action: Any, engine: GameEngine, *, shift: bool = False) -> tuple[bool, list[str]]:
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
                consumed, acts = self.handle_left_down(pos, engine, shift=(True if shift else None))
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
        """Handle keyboard navigation, Pick-Up/Place (Enter), Instant Buy/Sell (Space), [X] Swap, and Esc inside MerchantOverlay."""
        from sauengard.gfx.focus import translate_key_event

        if not self.is_open:
            return (False, [])
        if ev.key == pygame.K_x and engine.player is not None:
            res = engine.quick_swap_weapon()
            if res.events:
                self.set_status(res.events[-1].text, EMERALD_OK)
            return (True, ["sfx:weapon_swap"])
        ui_act = translate_key_event(ev, allow_wasd=False, space_is_quick=True)
        if ui_act is not None:
            shift_mod = bool(getattr(ev, "mod", 0) & pygame.KMOD_SHIFT)
            return self.handle_ui_action(ui_act, engine, shift=shift_mod)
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

    def handle_left_down(
        self,
        pos: tuple[int, int],
        engine: GameEngine,
        *,
        shift: bool | None = None,
    ) -> tuple[bool, list[str]]:
        """Process left-click interactions: tabs, wares, Iron Stash, Wargear strip, Pack drags, and services."""
        if not self.is_open or engine.player is None:
            return (False, [])
        p = engine.player

        # 1. Category tabs (switching tabs while holding a non-ware item keeps it safely on cursor!)
        for tb in self.tab_buttons:
            if tb.enabled and tb.rect.collidepoint(pos):
                if self.held is not None and self.held.source.startswith("ware_"):
                    self.held = None
                prefix, tab_val = tb.action_id.split(":", 1)
                if prefix == "chem_tab":
                    self.chem_tab = tab_val
                else:
                    self.bs_tab = tab_val
                self.wares_scroll_row = 0
                self.ware_idx = 0
                return (True, ["sfx:scroll_read"])

        # 2. Action buttons
        for btn in self.buttons:
            if btn.enabled and btn.rect.collidepoint(pos):
                return self._dispatch_merchant_button(btn.action_id, engine)

        # 3. Already holding an item on cursor -> complete drop (buy/equip, sell, stash, or move!)
        if self.held is not None:
            return self._attempt_drop_held(pos, engine)

        # Option 1 Shift+Left-Click shortcut: Quick-Buy (wares/buyback), Quick-Transfer (Iron Stash tab), Quick-Sell (Pack/Belt), or Unequip (Paperdoll)
        shift_held = bool(pygame.key.get_mods() & pygame.KMOD_SHIFT) if shift is None else bool(shift)
        if shift_held and self.held is None:
            for skey, rect in self.equip_slot_rects.items():
                if rect.collidepoint(pos):
                    if skey == "swap_weapon":
                        ok, msg = engine.inventory_unequip_swap_weapon()
                    else:
                        ok, msg = engine.inventory_unequip_slot(skey)
                    self.set_status(msg, EMERALD_OK if ok else TEXT_GOLD)
                    return (True, ["sfx:equip_gear"] if ok else [])
            if self.merchant == "blacksmith" and self.bs_tab == "IronStash" and self.stash_grid_rect.collidepoint(pos):
                cell = self._stash_cell_for_pos(engine, pos)
                if cell is not None:
                    entry = p.stash_grid.item_at(cell[0], cell[1])
                    if entry is not None:
                        ok, msg = engine.inventory_transfer_entry("stash", entry)
                        self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                        return (True, ["sfx:equip_gear"] if ok else [])
                return (True, [])
            for kind, key, _it, price, _en, rect, _meta in self.ware_slots:
                if rect.collidepoint(pos):
                    if kind == "curio_lockpick":
                        return (True, ["prompt:buy:lockpick"])
                    if kind == "curio_mystery":
                        return (True, ["prompt:buy:curio"])
                    return self._buy_ware_direct(kind, key, price, engine)
            if self.pack_grid_rect.collidepoint(pos):
                cell = self._pack_cell_for_pos(engine, pos)
                if cell is not None:
                    entry = p.pack_grid.item_at(cell[0], cell[1])
                    if entry is not None:
                        if self.merchant == "blacksmith" and self.bs_tab == "IronStash":
                            ok, msg = engine.inventory_transfer_entry("pack", entry)
                            self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                            return (True, ["sfx:equip_gear"] if ok else [])
                        if self.merchant == "blacksmith":
                            ok, msg, evs = engine.merchant_sell_pack_entry(entry, merchant="lucino")
                            self.quip = msg
                            self.set_status(
                                msg if not ok else f"Sold {entry.item.name} (+{entry.item.sell_price} GP) — Buyback tab to undo.",
                                EMERALD_OK if ok else TEXT_GOLD,
                            )
                            return (True, self._emit_engine_events(engine, evs))
                        if self.merchant == "chemist":
                            ok, msg, evs = engine.merchant_sell_pack_entry(entry, merchant="jahns")
                            self.quip = msg
                            self.set_status(
                                msg if not ok else f"Sold {entry.item.name} (+{entry.item.sell_price} GP) — Buyback tab to undo.",
                                EMERALD_OK if ok else TEXT_GOLD,
                            )
                            return (True, self._emit_engine_events(engine, evs))
                        if not is_consumable_item(entry.item):
                            ok, msg = engine.inventory_quick_equip_entry(entry)
                            self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                            return (True, ["sfx:equip_gear"] if ok else [])
                return (True, [])
            for b_idx, rect in self.belt_slot_rects.items():
                if rect.collidepoint(pos):
                    if self.merchant == "chemist":
                        ok, msg, evs = engine.merchant_sell_belt_slot(b_idx)
                        self.quip = msg
                        self.set_status(msg, EMERALD_OK if ok else TEXT_MUTED)
                        return (True, self._emit_engine_events(engine, evs))
                    ok, msg = engine.inventory_move_belt_to_pack(b_idx)
                    self.set_status(msg, EMERALD_OK if ok else TEXT_MUTED)
                    return (True, ["sfx:equip_gear"] if ok else [])

        # 4. Left-click a merchant ware or buyback card
        for kind, key, it, price, en, rect, _meta in self.ware_slots:
            if rect.collidepoint(pos):
                if kind == "curio_lockpick":
                    return (True, ["prompt:buy:lockpick"])
                if kind == "curio_mystery":
                    return (True, ["prompt:buy:curio"])
                if not en or it is None:
                    if kind == "ware_buyback":
                        merch = "jahns" if self.merchant == "chemist" else "lucino"
                        _ok, msg, _ = engine.merchant_buyback(merch, int(key))
                        self.quip = msg
                        self.set_status(msg, BLOOD_BRIGHT)
                    elif kind == "ware_gear":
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

        # 4b. Left-click inside Iron Stash Grid (Lucino's Forge -> Iron Stash tab)
        if self.merchant == "blacksmith" and self.bs_tab == "IronStash" and self.stash_grid_rect.collidepoint(pos):
            cell = self._stash_cell_for_pos(engine, pos)
            if cell is not None:
                entry = p.stash_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    engine.inventory_remove_entry("stash", entry)
                    self.held = MerchantHeldItem(
                        item=entry.item,
                        source="stash",
                        origin_gx=entry.gx,
                        origin_gy=entry.gy,
                        press_pos=pos,
                        dragged=False,
                    )
                    return (True, ["sfx:equip_gear"])
            return (True, [])

        # 4c. Left-click inside Compact Equipped Wargear Strip (removable slots)
        for skey, rect in self.equip_slot_rects.items():
            if rect.collidepoint(pos):
                if skey == "swap_weapon":
                    sw = p.swap_weapon
                    if sw is not None and not is_placeholder_item(sw):
                        p.swap_weapon = None
                        sync_legacy_views(p)
                        self.held = MerchantHeldItem(
                            item=sw,
                            source="equip",
                            origin_slot="swap_weapon",
                            press_pos=pos,
                            dragged=False,
                        )
                        return (True, ["sfx:weapon_swap"])
                    return (True, [])
                row = next((r for r in EQUIP_SLOTS if r[0] == skey), None)
                cur = get_equipped_for_slot(p, skey)
                if row is not None and not is_placeholder_item(cur):
                    if row[4] is None:
                        self.set_status(f"{row[3]} is always worn — drag another piece onto this slot to swap!", TEXT_GOLD)
                        return (True, [])
                    set_equipped_for_slot(p, skey, Item.from_catalog(engine.data, row[4]))
                    sync_legacy_views(p)
                    self.held = MerchantHeldItem(
                        item=cur,
                        source="equip",
                        origin_slot=skey,
                        press_pos=pos,
                        dragged=False,
                    )
                    return (True, ["sfx:equip_gear"])
                return (True, [])

        # 4d. Left-click inside 6-slot Quick Belt ([1]-[6]) -> lift item to reorder, move to Pack, or drag left to Jahns to sell!
        for b_idx, rect in self.belt_slot_rects.items():
            if rect.collidepoint(pos):
                slots = ensure_belt_slots_len(p)
                if 0 <= b_idx < len(slots) and slots[b_idx] is not None:
                    ok, taken_it, _msg = engine.inventory_take_belt(b_idx)
                    if ok and taken_it is not None:
                        self.held = MerchantHeldItem(
                            item=taken_it,
                            source="belt",
                            origin_belt_idx=b_idx,
                            press_pos=pos,
                            dragged=False,
                        )
                        return (True, ["sfx:scroll_read"])
                return (True, [])

        # 5. Left-click inside 10x4 Pack Grid -> lift item to rearrange, equip, stash, or drag left to sell!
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
        # Single-click on a merchant ware or buyback card (without dragging) -> instant buy/buyback!
        if held.source in ("ware_gear", "ware_consumable", "ware_camp_kit", "ware_buyback") and not held.dragged:
            self.held = None
            return self._buy_ware_direct(held.source, held.ware_key, held.ware_price, engine)
        if held.dragged:
            return self._attempt_drop_held(pos, engine)
        return (True, [])

    def handle_right_click(self, pos: tuple[int, int], engine: GameEngine) -> tuple[bool, list[str]]:
        """Option 1 Right-click: ALWAYS Equip/Swap or Load Belt (Pack), Unequip (Wargear), Pack (Belt), Withdraw (Stash), Buy/Buyback (Wares). NEVER sells!"""
        if not self.is_open or engine.player is None:
            return (False, [])
        p = engine.player

        if self.held is not None:
            self._restore_held(engine)
            return (True, ["sfx:scroll_read"])

        # 0. Right-click Compact Equipped Wargear Strip -> unequip cleanly into Pack!
        for skey, rect in self.equip_slot_rects.items():
            if rect.collidepoint(pos):
                if skey == "swap_weapon":
                    ok, msg = engine.inventory_unequip_swap_weapon()
                else:
                    ok, msg = engine.inventory_unequip_slot(skey)
                self.set_status(msg, EMERALD_OK if ok else TEXT_GOLD)
                return (True, ["sfx:equip_gear"] if ok else [])

        # 1. Right-click Iron Stash cell (Lucino's Forge -> Iron Stash tab) -> withdraw to Pack!
        if self.merchant == "blacksmith" and self.bs_tab == "IronStash" and self.stash_grid_rect.collidepoint(pos):
            cell = self._stash_cell_for_pos(engine, pos)
            if cell is not None:
                entry = p.stash_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    ok, msg = engine.inventory_transfer_entry("stash", entry)
                    self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                    return (True, ["sfx:equip_gear"] if ok else [])
            return (True, [])

        # 1b. Right-click a merchant ware or buyback card -> instant Buy / Buyback!
        for kind, key, _it, price, _en, rect, _meta in self.ware_slots:
            if rect.collidepoint(pos):
                if kind == "curio_lockpick":
                    return (True, ["prompt:buy:lockpick"])
                if kind == "curio_mystery":
                    return (True, ["prompt:buy:curio"])
                return self._buy_ware_direct(kind, key, price, engine)

        # 2. Right-click a 10x4 Pack Grid entry -> ALWAYS Equip/Swap gear or Load Belt (NEVER sells or auto-stashes!)
        if self.pack_grid_rect.collidepoint(pos):
            cell = self._pack_cell_for_pos(engine, pos)
            if cell is not None:
                entry = p.pack_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    if is_consumable_item(entry.item):
                        ok, msg = engine.inventory_move_pack_to_belt(entry)
                        self.set_status(msg, EMERALD_OK if ok else TEXT_GOLD)
                        return (True, ["sfx:equip_gear"] if ok else [])
                    ok, msg = engine.inventory_quick_equip_entry(entry)
                    self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                    return (True, ["sfx:equip_gear"] if ok else [])
            return (True, [])

        # 3. Right-click a 6-slot Quick Belt socket -> ALWAYS stow into Pack in town (NEVER sells at Jahns!)
        for b_idx, rect in self.belt_slot_rects.items():
            if rect.collidepoint(pos):
                ok, msg = engine.inventory_move_belt_to_pack(b_idx)
                self.set_status(msg, EMERALD_OK if ok else TEXT_MUTED)
                return (True, ["sfx:equip_gear"] if ok else [])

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
        if kind == "ware_buyback":
            merch = "jahns" if self.merchant == "chemist" else "lucino"
            ok, msg, evs = engine.merchant_buyback(merch, int(key), target_xy=target_xy)
            self.quip = msg
            self.set_status(
                f"Bought back item (-{price} GP)." if ok else msg,
                EMERALD_OK if ok else BLOOD_BRIGHT,
            )
            return (True, self._emit_engine_events(engine, evs))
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
        """Resolve dropping dragged wares, pack, belt, stash, or equipped gear across Wargear, Pack, Belt, Stash, and Counter."""
        held = self.held
        p = engine.player
        if held is None or p is None:
            return (False, [])

        # Case A: Dragging a merchant ware or buyback card onto Wargear (Buy & Equip!), Pack Grid (Buy), or Belt [1]-[6]!
        if held.source in ("ware_gear", "ware_consumable", "ware_camp_kit", "ware_buyback"):
            if held.source == "ware_gear":
                for skey, rect in self.equip_slot_rects.items():
                    if rect.collidepoint(pos):
                        expected = slot_key_for_item(held.item)
                        if expected != skey and not (skey == "swap_weapon" and held.item.item_type == "Weapons"):
                            self.set_status(f"{held.item.name} does not fit that slot.", BLOOD_BRIGHT)
                            self.held = None
                            return (True, [])
                        # Buy directly into pack, then immediately equip into the target slot (putting old piece into pack!)
                        self.held = None
                        ok, msg, evs = engine.merchant_buy_gear(held.ware_key)
                        if not ok:
                            self.quip = msg
                            self.set_status(msg, BLOOD_BRIGHT)
                            return (True, self._emit_engine_events(engine, evs))
                        # Locate newly purchased entry in pack and equip it onto skey
                        bought_entry = next((e for e in reversed(p.pack_grid.entries) if e.item.id == held.ware_key), None)
                        if bought_entry is not None:
                            engine.inventory_remove_entry("pack", bought_entry)
                            if skey == "swap_weapon":
                                eq_ok, displaced, eq_msg = engine.inventory_equip_swap_weapon(bought_entry.item)
                            else:
                                eq_ok, displaced, eq_msg = engine.inventory_equip_from_item(bought_entry.item)
                            if eq_ok:
                                if displaced is not None and not is_placeholder_item(displaced):
                                    if p.pack_grid.add_auto(displaced) is None:
                                        p.stash_grid.add_auto(displaced)
                                    sync_legacy_views(p)
                                self.quip = msg
                                self.set_status(f"Bought & equipped {bought_entry.item.name} (-{held.ware_price} GP)!", EMERALD_OK)
                                return (True, self._emit_engine_events(engine, evs) + ["sfx:equip_gear"])
                            p.pack_grid.add_auto(bought_entry.item)
                            sync_legacy_views(p)
                        self.quip = msg
                        self.set_status(f"Purchased {held.item.name} (-{held.ware_price} GP).", EMERALD_OK)
                        return (True, self._emit_engine_events(engine, evs))
            if self.pack_grid_rect.collidepoint(pos):
                cell = self._pack_cell_for_pos(engine, pos, item=held.item)
                self.held = None
                return self._buy_ware_direct(held.source, held.ware_key, held.ware_price, engine, target_xy=cell)
            if held.source in ("ware_consumable", "ware_buyback") and is_consumable_item(held.item):
                for b_idx, rect in self.belt_slot_rects.items():
                    if rect.collidepoint(pos):
                        self.held = None
                        return self._buy_ware_direct(held.source, held.ware_key, held.ware_price, engine)
            self.held = None
            return (True, [])

        # Case B: Dropping Pack / Stash / Equipped item onto Compact Equipped Wargear Strip -> EQUIP / SWAP!
        for skey, rect in self.equip_slot_rects.items():
            if rect.collidepoint(pos):
                if skey == "swap_weapon":
                    if held.item.item_type != "Weapons":
                        self.set_status("Only weapons can be placed in the Swap slot.", BLOOD_BRIGHT)
                        return (True, [])
                    ok, displaced, msg = engine.inventory_equip_swap_weapon(held.item)
                    if ok:
                        if displaced is not None:
                            self.held = MerchantHeldItem(
                                item=displaced,
                                source="equip",
                                origin_slot="swap_weapon",
                                press_pos=pos,
                                dragged=False,
                            )
                        else:
                            self.held = None
                        self.set_status(msg, EMERALD_OK)
                        return (True, ["sfx:weapon_swap"])
                    self.set_status(msg, BLOOD_BRIGHT)
                    return (True, [])
                expected = slot_key_for_item(held.item)
                if expected != skey:
                    self.set_status(f"{held.item.name} does not fit that slot.", BLOOD_BRIGHT)
                    return (True, [])
                ok, displaced, msg = engine.inventory_equip_from_item(held.item)
                if ok:
                    if displaced is not None:
                        self.held = MerchantHeldItem(
                            item=displaced,
                            source="equip",
                            origin_slot=skey,
                            press_pos=pos,
                            dragged=False,
                        )
                    else:
                        self.held = None
                    self.set_status(msg, EMERALD_OK)
                    return (True, ["sfx:equip_gear"])
                self.set_status(msg, BLOOD_BRIGHT)
                return (True, [])

        # Case B2: Dropping Pack / Belt / Stash consumable onto 6-slot Quick Belt [1]-[6]
        for b_idx, rect in self.belt_slot_rects.items():
            if rect.collidepoint(pos):
                if not is_consumable_item(held.item):
                    self.set_status("Only potions and scrolls fit on the Quick Belt.", BLOOD_BRIGHT)
                    return (True, [])
                ok, displaced, msg = engine.inventory_place_belt(b_idx, held.item)
                if ok:
                    if displaced is not None:
                        self.held = MerchantHeldItem(
                            item=displaced,
                            source="belt",
                            origin_belt_idx=b_idx,
                            press_pos=pos,
                            dragged=False,
                        )
                    else:
                        self.held = None
                    self.set_status(msg, EMERALD_OK)
                    return (True, ["sfx:equip_gear"])
                self.set_status(msg, BLOOD_BRIGHT)
                return (True, [])

        # Case C: Dropping Pack / Belt / Stash / Equipped item onto Fieldenberg Iron Stash Grid (Lucino's Iron Stash tab!)
        if self.merchant == "blacksmith" and self.bs_tab == "IronStash" and self.stash_grid_rect.collidepoint(pos):
            cell = self._stash_cell_for_pos(engine, pos, item=held.item)
            if cell is not None:
                ok, _entry, displaced = engine.inventory_grid_place_or_swap("stash", held.item, cell[0], cell[1])
                if ok:
                    if displaced is not None:
                        self.held = MerchantHeldItem(
                            item=displaced,
                            source="stash",
                            origin_gx=cell[0],
                            origin_gy=cell[1],
                            press_pos=pos,
                            dragged=False,
                        )
                        self.set_status(f"Swapped {held.item.name} with {displaced.name} in Iron Stash.", TEXT_GOLD)
                    else:
                        self.held = None
                        self.set_status(f"Stored {held.item.name} in Iron Stash.", EMERALD_OK)
                    return (True, ["sfx:equip_gear"])
            self.set_status("Blocked — overlaps multiple items in Iron Stash.", BLOOD_BRIGHT)
            return (True, [])

        # Case D: Dragging a hero Pack / Belt / Stash / Equipped item onto the Merchant's counter, portrait, or Iron Stash Sell Bar -> SELL IT!
        on_stash_sell_target = (
            self.merchant == "blacksmith"
            and self.bs_tab == "IronStash"
            and (
                (self.stash_sell_drop_rect.width > 0 and self.stash_sell_drop_rect.collidepoint(pos))
                or self.portrait_rect.collidepoint(pos)
            )
        )
        on_wares_counter = (
            (self.counter_rect.collidepoint(pos) and not (self.merchant == "blacksmith" and self.bs_tab == "IronStash"))
            or on_stash_sell_target
            or (self.merchant in ("blacksmith", "chemist") and self.portrait_rect.collidepoint(pos))
        )
        if held.source in ("pack", "belt", "stash", "equip") and on_wares_counter:
            is_cons = is_consumable_item(held.item)
            if self.merchant == "blacksmith" and not is_cons:
                p.gold += held.item.sell_price
                engine.record_merchant_buyback("lucino", held.item, held.item.sell_price)
                sync_legacy_views(p)
                say = engine._merchant_quip("lucino", "sell", "Aye, fair trade. Coin is yours, steel is mine.")
                self.quip = say
                self.set_status(
                    f"Sold {held.item.name} to Lucino (+{held.item.sell_price} GP) — Buyback tab to undo.",
                    EMERALD_OK,
                )
                from sauengard.core.events import LogEvent
                engine.log_history.append(LogEvent(f"Sold {held.item.name} to Lucino for {held.item.sell_price} GP.", "loot"))
                self.held = None
                return (True, ["sfx:gold_coins"])
            if self.merchant == "chemist" and is_cons:
                p.gold += held.item.sell_price
                engine.record_merchant_buyback("jahns", held.item, held.item.sell_price)
                sync_legacy_views(p)
                say = engine._merchant_quip("jahns", "sell", "A fair trade, friend — uncracked glass is dear as silver!")
                self.quip = say
                self.set_status(
                    f"Sold {held.item.name} to Jahns (+{held.item.sell_price} GP) — Buyback tab to undo.",
                    EMERALD_OK,
                )
                from sauengard.core.events import LogEvent
                engine.log_history.append(LogEvent(f"Sold {held.item.name} to Jahns for {held.item.sell_price} GP.", "loot"))
                self.held = None
                return (True, ["sfx:gold_coins"])
            self._restore_held(engine)
            msg = (
                "Sell phials and scrolls to Jahns down the lane!"
                if self.merchant == "blacksmith"
                else ("Sell steel & armor to Lucino at the Forge!" if self.merchant == "chemist" else "Oswin only trades road wares — sell gear to Lucino or Jahns.")
            )
            self.quip = msg
            self.set_status(msg, TEXT_GOLD)
            return (True, [])

        # Case E: Dropping Pack / Belt / Stash / Equipped item onto Hero's 10x4 Pack Grid (place or Diablo swap!)
        if held.source in ("pack", "belt", "stash", "equip") and self.pack_grid_rect.collidepoint(pos):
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
        if action_id == "merch_sort_stash":
            ok, msg = engine.inventory_auto_sort("stash")
            self.set_status(msg, EMERALD_OK if ok else TEXT_MUTED)
            return (True, ["sfx:equip_gear"] if ok else [])
        if action_id == "merch_manage_gear":
            return (True, ["prompt:manage"])
        if action_id == "merch_swap_weapon":
            res = engine.quick_swap_weapon()
            if res.events:
                self.set_status(res.events[-1].text, EMERALD_OK)
            return (True, ["sfx:weapon_swap"])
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
                "Aye, bring me sound iron, and I shall keep you breathing below.",
            ),
            "chemist": (
                "portrait.jahns",
                "JAHNS — QUANTUM CHEMIST",
                "Welcome, welcome! Pray do not inhale beside the blue alembic.",
            ),
            "curio_cart": (
                "portrait.oswin",
                "OSWIN'S CURIO CART",
                "Grand mountain-road curios, spring-steel picks, and fair-priced scrolls!",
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
        purse_txt = f"Gold: {p.gold:,} GP   •   Lv {p.level}"
        title_font = self.fonts.heading
        purse_font = self.fonts.small_bold
        avail_hdr_w = max(180, pr.right - 110 - tx)
        if title_font.size(title_txt)[0] + purse_font.size(purse_txt)[0] + 16 > avail_hdr_w:
            title_font = self.fonts.body_bold
            purse_txt = f"{p.gold:,} GP • Lv {p.level}"
            purse_font = self.fonts.micro
        title_y = pr.y + (12 if title_font is self.fonts.heading else 15)
        draw_text_shadow(surface, title_font, title_txt, TEXT_GOLD, (tx, title_y))
        ps = purse_font.render(purse_txt, True, TEXT_GOLD)
        surface.blit(ps, (pr.right - 110 - ps.get_width(), pr.y + 17))

        # Word-wrapped live merchant banter cleanly inside the left merchant header column
        quote = self.quip or fallback_quip
        quote_w = max(180, self.counter_rect.right - tx - 4)
        q_step = self.fonts.body.get_height() + 3
        max_ql = max(1, min(4, (banner_h - 46) // max(1, q_step)))
        q_lines = wrap_text(f"\"{quote}\"", self.fonts.body, quote_w)[:max_ql]
        qy = pr.y + 44
        for ql in q_lines:
            qs = self.fonts.body.render(ql, True, TEXT_SOFT)
            surface.blit(qs, (tx, qy))
            qy += q_step

        div_y = pr.y + banner_h + 4
        pygame.draw.line(surface, (70, 58, 48), (pr.x + 16, div_y), (self.counter_rect.right, div_y), 1)
        # Subtle vertical divider separating Merchant (left) and Full-Height FATE Hero Inventory (right)
        split_x = self.counter_rect.right + max(4, (self.wargear_panel_rect.x - self.counter_rect.right) // 2)
        pygame.draw.line(surface, (62, 52, 44), (split_x, pr.y + 48), (split_x, pr.bottom - 30), 1)
        # Thin header separator beneath the top Gold / Leave bar on the right column
        pygame.draw.line(surface, (62, 52, 44), (split_x + 6, pr.y + 48), (pr.right - 16, pr.y + 48), 1)

        eff_pos = self._effective_pointer_pos(engine, mouse_pos)

        # 2. Left Column: Merchant Wares Counter (with golden Sell Drop-Zone highlight when holding pack item!)
        self._draw_left_counter(surface, engine, eff_pos)

        # 3. Right Column: Compact Equipped Wargear Strip + 10x4 Pack Grid + Quick Belt
        self._draw_wargear_strip(surface, engine, eff_pos)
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
        max_foot_w = max(180, pr.width - 36)
        if self.status_banner:
            st_txt = self.status_banner
            while len(st_txt) > 8 and self.fonts.small_bold.size(st_txt)[0] > max_foot_w:
                st_txt = st_txt[:-2].rstrip() + "…"
            ss = self.fonts.small_bold.render(st_txt, True, self.status_color)
            surface.blit(ss, (pr.x + 18, foot_y))
        else:
            hints = {
                "blacksmith": "R-Click Pack: Equip/Belt • Shift+Click / Drag left: Sell • Buyback tab to undo • Esc: Leave",
                "chemist": "R-Click Pack: Equip/Belt • Shift+Click / Drag left: Sell • Buyback tab to undo • Esc: Leave",
                "curio_cart": "R-Click Pack: Equip/Belt • Click/Drag Wares: Buy • [X] Swap • Esc: Leave",
            }[self.merchant]
            if self.fonts.micro.size(hints)[0] > max_foot_w:
                hints = {
                    "blacksmith": "R-Click Pack: Equip • Shift+Click / Drag: Sell • Buyback tab • Esc: Leave",
                    "chemist": "R-Click Pack: Equip • Shift+Click / Drag: Sell • Buyback tab • Esc: Leave",
                    "curio_cart": "R-Click Pack: Equip • Click/Drag: Buy • [X] Swap • Esc: Leave",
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
        """Draw the left merchant pane (sell-drop highlight, tabs, ware cards or Iron Stash, and repair/upgrade buttons)."""
        if self.merchant == "blacksmith" and self.bs_tab == "IronStash":
            self._draw_stash_grid(surface, engine, mouse_pos)
            return

        cr = self.counter_rect
        # Subtle golden sell-target glow when dragging a sellable item over Lucino/Jahns' counter!
        if self.held is not None and self.held.source in ("pack", "belt", "stash", "equip") and cr.collidepoint(mouse_pos):
            is_cons = is_consumable_item(self.held.item)
            can_sell_here = (self.merchant == "blacksmith" and not is_cons) or (self.merchant == "chemist" and is_cons)
            ov = pygame.Surface((cr.width, cr.height), pygame.SRCALPHA)
            ov.fill((228, 186, 72, 42) if can_sell_here else (220, 56, 62, 42))
            surface.blit(ov, cr.topleft)
            pygame.draw.rect(surface, TEXT_GOLD if can_sell_here else BLOOD_BRIGHT, cr, 2, border_radius=5)

        is_buyback_tab = (
            (self.merchant == "blacksmith" and self.bs_tab == "Buyback")
            or (self.merchant == "chemist" and self.chem_tab == "Buyback")
        )
        if is_buyback_tab and not self.ware_slots:
            sr = self.wares_shelf_rect
            e1 = self.fonts.small_bold.render("No recently sold items.", True, TEXT_MUTED)
            e2 = self.fonts.micro.render(
                "Items you sell during this town visit stay here for exact-price Buyback.",
                True,
                TEXT_MUTED,
            )
            surface.blit(e1, (sr.centerx - e1.get_width() // 2, sr.centery - 18))
            if e2.get_width() <= sr.width - 16:
                surface.blit(e2, (sr.centerx - e2.get_width() // 2, sr.centery + 4))

        for kind, _key, it, price, en, rect, meta in self.ware_slots:
            hovered = (self.held is None) and rect.collidepoint(mouse_pos)
            tier = item_rarity_tier(it) if it is not None else "mundane"
            bg = (32, 27, 36) if hovered else (22, 19, 25)
            edge = TEXT_GOLD if (hovered and en) else (EMERALD_OK if (kind == "ware_buyback" and en) else (RARITY_COLORS[tier][0] if en else (64, 56, 54)))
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
            if kind == "ware_buyback" and it is not None:
                nm = it.name
                while len(nm) > 4 and self.fonts.small_bold.size(nm)[0] > max_txt_w:
                    nm = nm[:-2].rstrip() + "…"
                ns = self.fonts.small_bold.render(nm, True, RARITY_COLORS[tier][1] if en else TEXT_MUTED)
                surface.blit(ns, (tx, rect.y + 5))
                ps = self.fonts.small_bold.render(f"{price} GP", True, EMERALD_OK if en else BLOOD_BRIGHT)
                surface.blit(ps, (tx, rect.y + 23))
                sub = self.fonts.micro.render("Exact GP refund", True, TEXT_MUTED)
                surface.blit(sub, (tx, rect.bottom - sub.get_height() - 4))

            elif kind == "ware_gear" and it is not None:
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
                price_x = rect.right - price_s.get_width() - 10
                surface.blit(price_s, (price_x, rect.y + 6))
                max_cname_w = max(48, price_x - tx - 8)
                cname = it.name
                while len(cname) > 4 and self.fonts.small_bold.size(cname)[0] > max_cname_w:
                    cname = cname[:-2].rstrip() + "…"
                ns = self.fonts.small_bold.render(cname, True, RARITY_COLORS[tier][1] if en else TEXT_MUTED)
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

        if self.merchant in ("blacksmith", "chemist") and self.wares_max_scroll_row > 0:
            sr = self.wares_shelf_rect
            track = pygame.Rect(sr.right - 7, sr.y + 2, 5, max(24, sr.height - 4))
            pygame.draw.rect(surface, (28, 25, 34), track, border_radius=2)
            thumb_h = max(24, int(track.height * (self.wares_vis_rows / max(1, self.wares_total_rows))))
            frac = self.wares_scroll_row / float(max(1, self.wares_max_scroll_row))
            thumb_y = track.y + int((track.height - thumb_h) * frac)
            pygame.draw.rect(surface, BORDER_GOLD, (track.x, thumb_y, track.width, thumb_h), border_radius=2)

        if self.merchant == "chemist":
            note_txt = "Tip: Shift+Click or drag vials left to sell • R-Click Pack loads Belt"
            if self.fonts.micro.size(note_txt)[0] > cr.width - 6:
                note_txt = "Tip: Shift+Click / drag left to sell"
            note = self.fonts.micro.render(note_txt, True, TEXT_GOLD)
            surface.blit(note, (cr.x + 2, cr.bottom - 20))

    def _draw_stash_grid(self, surface: pygame.Surface, engine: GameEngine, mouse_pos: tuple[int, int]) -> None:
        """Render the hero's live 10x8 Fieldenberg Iron Stash inside Lucino's Forge Iron Stash tab."""
        assert engine.player is not None
        grid = engine.player.stash_grid
        gr = self.stash_grid_rect
        c = self.stash_cell_px
        if gr.width <= 0 or c <= 0:
            return

        hdr_y = self.wares_shelf_rect.y + 4
        hdr_txt = f"IRON STASH ({grid.used_cells()}/{grid.total_cells()} cells)"
        if self.fonts.micro.size(hdr_txt)[0] > max(80, gr.width - 72):
            hdr_txt = f"IRON STASH ({grid.used_cells()}/{grid.total_cells()})"
        hdr = self.fonts.micro.render(hdr_txt, True, QUANTUM_BRIGHT)
        surface.blit(hdr, (gr.x, hdr_y))

        pygame.draw.rect(surface, (14, 12, 18), gr.inflate(4, 4), border_radius=4)
        for gy in range(grid.rows):
            for gx in range(grid.cols):
                cr = pygame.Rect(gr.x + gx * c, gr.y + gy * c, c, c)
                pygame.draw.rect(surface, (21, 19, 27), cr)
                pygame.draw.rect(surface, (46, 42, 54), cr, 1)

        for entry in grid.entries:
            ir = pygame.Rect(gr.x + entry.gx * c + 2, gr.y + entry.gy * c + 2, entry.gw * c - 4, entry.gh * c - 4)
            tier = item_rarity_tier(entry.item)
            hovered = (self.held is None) and ir.collidepoint(mouse_pos)
            tint = pygame.Surface((ir.width, ir.height), pygame.SRCALPHA)
            tint.fill(RARITY_FILLS[tier])
            surface.blit(tint, ir.topleft)
            pygame.draw.rect(surface, TEXT_GOLD if hovered else RARITY_COLORS[tier][0], ir, 2 if hovered else 1, border_radius=3)
            icon = self.assets.get_item_icon(entry.item, max(8, ir.width - 4), max(8, ir.height - 4))
            if icon is not None:
                surface.blit(icon, (ir.centerx - icon.get_width() // 2, ir.centery - icon.get_height() // 2))

        # Live footprint highlight when dragging a Pack/Stash/Equipped item into Iron Coffer!
        if self.held is not None and self.held.source in ("pack", "stash", "equip") and gr.collidepoint(mouse_pos):
            cell = self._stash_cell_for_pos(engine, mouse_pos, item=self.held.item)
            if cell is not None:
                gw, gh = item_grid_size(self.held.item)
                hits = grid.overlapping(self.held.item, cell[0], cell[1])
                if hits is not None and len(hits) == 0:
                    hi_fill, hi_edge = (52, 206, 112, 86), EMERALD_OK
                elif hits is not None and len(hits) == 1:
                    hi_fill, hi_edge = (232, 186, 68, 92), TEXT_GOLD
                else:
                    hi_fill, hi_edge = (224, 58, 66, 98), BLOOD_BRIGHT
                hr = pygame.Rect(gr.x + cell[0] * c + 1, gr.y + cell[1] * c + 1, gw * c - 2, gh * c - 2)
                ov = pygame.Surface((hr.width, hr.height), pygame.SRCALPHA)
                ov.fill(hi_fill)
                surface.blit(ov, hr.topleft)
                pygame.draw.rect(surface, hi_edge, hr, 2, border_radius=3)

        pygame.draw.rect(surface, QUANTUM_BRIGHT, gr.inflate(4, 4), 1, border_radius=4)

        # Direct Drag-to-Sell counter strip right inside the Iron Stash tab (zero tab-switching needed!)
        sr = self.stash_sell_drop_rect
        if sr.width > 0 and sr.height > 0:
            dragging_hero = self.held is not None and self.held.source in ("pack", "stash", "equip")
            hov_sell = dragging_hero and sr.collidepoint(mouse_pos)
            can_sell_held = dragging_hero and (not is_consumable_item(self.held.item))
            if dragging_hero:
                bg_col = (56, 44, 22) if (hov_sell and can_sell_held) else ((54, 20, 24) if (hov_sell and not can_sell_held) else (34, 28, 18))
                edge_col = TEXT_GOLD if can_sell_held else BLOOD_BRIGHT
                lbl_col = TEXT_GOLD if can_sell_held else BLOOD_BRIGHT
                if can_sell_held:
                    lbl_txt = f"DROP TO SELL {self.held.item.name} (+{self.held.item.sell_price} GP)"
                    if self.fonts.micro.size(lbl_txt)[0] > sr.width - 12:
                        lbl_txt = f"DROP TO SELL (+{self.held.item.sell_price} GP)"
                else:
                    lbl_txt = "Sell phials & scrolls to Jahns"
            else:
                bg_col = (22, 19, 25)
                edge_col = BORDER_GOLD
                lbl_col = TEXT_SOFT
                lbl_txt = "Shift-Click or Drop Gear Here to Sell to Lucino"
                if self.fonts.micro.size(lbl_txt)[0] > sr.width - 12:
                    lbl_txt = "Shift-Click / Drop Here to Sell"
            pygame.draw.rect(surface, bg_col, sr, border_radius=4)
            pygame.draw.rect(surface, edge_col, sr, 2 if hov_sell else 1, border_radius=4)
            ls = self.fonts.micro.render(lbl_txt, True, lbl_col)
            surface.blit(ls, (sr.centerx - ls.get_width() // 2, sr.centery - ls.get_height() // 2))

    def _draw_wargear_strip(self, surface: pygame.Surface, engine: GameEngine, mouse_pos: tuple[int, int]) -> None:
        """Render the large FATE: The Traitor Soul Hero Paperdoll Chamber directly above the 10x4 Pack."""
        assert engine.player is not None
        p = engine.player
        if not self.equip_slot_rects:
            return
        pr = self.wargear_panel_rect
        hdr_l = self.fonts.micro.render("EQUIPPED WARGEAR", True, TEXT_GOLD)
        surface.blit(hdr_l, (pr.x, pr.y - 16))
        hdr_r_txt = "Drag: Equip/Buy • Shift+Click: Trade • [X] Swap" if self.merchant == "blacksmith" else "Drag: Equip • Shift+Click: Trade • [X] Swap"
        hdr_r = self.fonts.micro.render(hdr_r_txt, True, TEXT_MUTED)
        if pr.right - hdr_r.get_width() > pr.x + hdr_l.get_width() + 8:
            surface.blit(hdr_r, (pr.right - hdr_r.get_width(), pr.y - 16))

        # Recessed dark-velvet Paperdoll Chamber backing with subtle forged gold border
        pygame.draw.rect(surface, (14, 12, 17), pr, border_radius=6)
        pygame.draw.rect(surface, (62, 54, 46), pr, 1, border_radius=6)

        for skey, short_lbl in _MERCHANT_WARGEAR_ORDER:
            rect = self.equip_slot_rects.get(skey)
            if rect is None:
                continue
            item = p.swap_weapon if skey == "swap_weapon" else get_equipped_for_slot(p, skey)
            empty = (item is None) or is_placeholder_item(item)
            hovered = rect.collidepoint(mouse_pos)
            is_slung = (skey == "shield" and p.shield_stowed_by_two_hand)

            border_col = (74, 65, 56)
            fill_col = (19, 17, 23) if skey == "swap_weapon" else (23, 20, 27)
            if self.held is not None and self.held.source in ("ware_gear", "pack", "stash", "equip"):
                expected = slot_key_for_item(self.held.item)
                is_valid = (expected == skey) or (skey == "swap_weapon" and self.held.item.item_type == "Weapons")
                if is_valid:
                    border_col = EMERALD_OK if hovered else BORDER_GOLD
                    fill_col = (26, 44, 34) if hovered else (32, 28, 22)
                elif hovered:
                    border_col = BLOOD_BRIGHT
                    fill_col = (44, 20, 22)
            elif not empty and item is not None:
                tier = item_rarity_tier(item)
                border_col = TEXT_GOLD if hovered else RARITY_COLORS[tier][0]

            pygame.draw.rect(surface, fill_col, rect, border_radius=5)
            if not empty and item is not None:
                tier = item_rarity_tier(item)
                tint = pygame.Surface((rect.width - 2, rect.height - 2), pygame.SRCALPHA)
                tint.fill(RARITY_FILLS[tier])
                surface.blit(tint, (rect.x + 1, rect.y + 1))
            pygame.draw.rect(surface, border_col, rect, 2 if hovered or not empty else 1, border_radius=5)

            # Subtle FATE Set I / II corner pip on Weapon & Swap slots
            if skey in ("weapon", "swap_weapon"):
                set_tag = "I" if skey == "weapon" else "II"
                tag_col = TEXT_GOLD if skey == "weapon" else (142, 134, 124)
                tag_s = self.fonts.micro.render(set_tag, True, tag_col)
                surface.blit(tag_s, (rect.x + 4, rect.y + 2))

            if empty or item is None:
                lbl_s = self.fonts.micro.render(short_lbl, True, (108, 98, 88))
                surface.blit(lbl_s, (rect.centerx - lbl_s.get_width() // 2, rect.centery - lbl_s.get_height() // 2))
            else:
                has_bar = item.is_repairable and item.durability_ratio < 0.99
                cap_txt = "2H Stowed" if (is_slung and rect.width >= 66) else ("2H" if is_slung else short_lbl)
                cap_col = (224, 178, 108) if is_slung else (182, 170, 152)
                cap = self.fonts.micro.render(cap_txt, True, cap_col)
                cap_y = rect.bottom - cap.get_height() - 2
                bar_y = cap_y - 4
                icon_top = rect.y + (12 if skey in ("weapon", "swap_weapon") else 4)
                icon_bottom = (bar_y - 3) if has_bar else (cap_y - 2)
                icon_h_avail = max(16, icon_bottom - icon_top)
                icon = self.assets.get_item_icon(item, max(16, rect.width - 10), icon_h_avail)
                if icon is not None:
                    if is_slung:
                        icon = icon.copy()
                        icon.set_alpha(108)
                    surface.blit(
                        icon,
                        (rect.centerx - icon.get_width() // 2, icon_top + max(0, (icon_h_avail - icon.get_height()) // 2)),
                    )
                if has_bar:
                    bar_w = max(16, rect.width - 12)
                    bar_x = rect.x + (rect.width - bar_w) // 2
                    pygame.draw.rect(surface, (14, 12, 14), (bar_x, bar_y, bar_w, 3))
                    bcol = BLOOD_BRIGHT if item.durability_ratio <= 0.25 else ((232, 168, 66) if item.durability_ratio < 0.75 else EMERALD_OK)
                    pygame.draw.rect(surface, bcol, (bar_x, bar_y, max(2, int(bar_w * item.durability_ratio)), 3))
                surface.blit(cap, (rect.centerx - cap.get_width() // 2, cap_y))

        # Bottom-right live Hero Combat Readout card (updates live as you equip/swap gear at the shop!)
        sr = self.wargear_stats_rect
        if sr.width >= 44 and sr.height >= 44:
            pygame.draw.rect(surface, (19, 17, 23), sr, border_radius=5)
            pygame.draw.rect(surface, (62, 54, 46), sr, 1, border_radius=5)
            wpn = get_equipped_for_slot(p, "weapon")
            dmg_b = int(getattr(wpn, "damage_bonus", 0) or 0) + int(getattr(wpn, "honed_bonus", 0) or 0) if wpn is not None else 0
            hit_b = int(getattr(wpn, "to_hit_bonus", 0) or 0) if wpn is not None else 0
            wpn_txt = f"ATK +{dmg_b}/+{hit_b}" if hit_b >= 0 else f"ATK +{dmg_b}/{hit_b}"
            stat_rows = [
                (f"AC {p.armor_class}", (154, 206, 236)),
                (wpn_txt, TEXT_GOLD),
                (f"HP {p.hit_points}/{p.maximum_hit_points}", (212, 150, 142)),
            ]
            line_h = self.fonts.micro.get_height()
            total_th = line_h * len(stat_rows) + 2 * (len(stat_rows) - 1)
            sy = sr.y + max(3, (sr.height - total_th) // 2)
            for txt, col in stat_rows:
                s_surf = self.fonts.micro.render(txt, True, col)
                if s_surf.get_width() > sr.width - 6:
                    s_surf = pygame.transform.smoothscale(
                        s_surf, (max(12, sr.width - 6), max(8, int(s_surf.get_height() * (sr.width - 6) / s_surf.get_width())))
                    )
                surface.blit(s_surf, (sr.centerx - s_surf.get_width() // 2, sy))
                sy += line_h + 2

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

        # Live Diablo footprint highlight when dragging either a ware to buy OR a pack/stash/equipped item!
        if self.held is not None and gr.collidepoint(mouse_pos):
            cell = self._pack_cell_for_pos(engine, mouse_pos, item=self.held.item)
            if cell is not None:
                gw, gh = item_grid_size(self.held.item)
                hits = grid.overlapping(self.held.item, cell[0], cell[1])
                if hits is not None and len(hits) == 0:
                    hi_fill, hi_edge = (52, 206, 112, 86), EMERALD_OK
                elif self.held.source in ("pack", "stash", "equip") and hits is not None and len(hits) == 1:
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
        slots = ensure_belt_slots_len(p)
        first_r = self.belt_slot_rects.get(0) or next(iter(self.belt_slot_rects.values()))
        hdr_txt = "QUICK BELT [1]–[6]  (SHIFT+CLICK TO SELL)" if self.merchant == "chemist" else "QUICK BELT [1]–[6]"
        hdr = self.fonts.micro.render(hdr_txt, True, TEXT_GOLD)
        surface.blit(hdr, (first_r.x, first_r.y - 16))
        for b_idx in range(BELT_SLOT_COUNT):
            rect = self.belt_slot_rects.get(b_idx)
            if rect is None:
                continue
            item = slots[b_idx] if b_idx < len(slots) else None
            hovered = rect.collidepoint(mouse_pos)
            border_col = BORDER_GOLD if hovered else ((122, 102, 72) if item is not None else (76, 66, 56))
            if self.held is not None and is_consumable_item(self.held.item):
                border_col = TEXT_GOLD if (hovered and item is not None) else (EMERALD_OK if item is None else (188, 156, 76))
            pygame.draw.rect(surface, (22, 18, 25), rect, border_radius=4)
            if item is not None:
                tier = item_rarity_tier(item)
                tint = pygame.Surface((max(1, rect.width - 2), max(1, rect.height - 2)), pygame.SRCALPHA)
                tint.fill(RARITY_FILLS.get(tier, RARITY_FILLS["consumable"]))
                surface.blit(tint, (rect.x + 1, rect.y + 1))
            pygame.draw.rect(surface, border_col, rect, 2 if hovered else 1, border_radius=4)
            pip_s = self.fonts.micro.render(str(b_idx + 1), True, TEXT_GOLD if item is not None else TEXT_MUTED)
            surface.blit(pip_s, (rect.x + 4, rect.y + 2))
            if item is not None:
                icon = self.assets.get_item_icon(item, max(16, rect.width - 14), max(16, rect.height - 10))
                if icon is not None:
                    surface.blit(icon, (rect.centerx - icon.get_width() // 2 + 2, rect.centery - icon.get_height() // 2))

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

        if item.is_repairable:
            pct = int(round(item.durability_ratio * 100.0))
            dcol = BLOOD_BRIGHT if item.durability_ratio <= 0.25 else ((232, 168, 66) if item.durability_ratio < 0.75 else EMERALD_OK)
            lines.append((f"Condition: {pct}%", dcol, self.fonts.small))

        if kind != "equip" and not is_consumable_item(item):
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
