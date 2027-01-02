"""Diablo 1 / Fate style spatial inventory UI: Paper-Doll, 10x4 Pack Grid, 10x8 Iron Stash, & Spoils Satchel.

Architecture:
- Pure presentation + pointer-interaction layer (`InventoryOverlay`) that drives `GameEngine`'s
  `inventory_*` API exclusively (zero direct state mutation without engine synchronization).
- Supports three cohesive modes anchored cleanly inside `viewport` (leaving the Hero Sheet,
  Chronicle Log, and bottom `Quantum / Gear / Wait / Heal...` strip visible):
    1. `"gear"`    — Paper-Doll (7 gear slots + live 3D hero preview) + 5-slot Quick Belt + 10x4 Pack Grid.
    2. `"stash"`   — Side-by-side 10x8 Fieldenberg Iron Stash <-> 10x4 Pack Grid + Quick Belt.
    3. `"satchel"` — Side-by-side Option 2-Lite Abandoned Satchel Tray <-> 10x4 Pack Grid + Quick Belt.
- Supports BOTH interaction styles simultaneously:
    * Left-click pickup / drag-and-drop (floating icon on cursor, green valid / gold single-item
      Diablo swap / red blocked cell highlights, Escape snaps held item back safely).
    * Right-click quick actions (quick-equip / unequip / drink / stash-transfer / take-from-satchel).
- Rich Diablo-style hover tooltips with rarity colors, footprint tags, durability bar, sell value,
  and live signed green/red stat comparison deltas against currently equipped gear.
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
    GridEntry,
    add_item_to_player_pack_or_overflow,
    compare_item_to_equipped,
    ensure_belt_slots_len,
    get_equipped_for_slot,
    is_consumable_item,
    is_placeholder_item,
    item_grid_size,
    item_rarity_tier,
    pack_consumable_count,
    place_item_in_belt_slot,
    slot_key_for_item,
    total_consumable_count,
)
from sauengard.core.models import Item
from sauengard.gfx.ui_theme import (
    BLOOD_BRIGHT,
    BORDER_GOLD,
    BORDER_HIGHLIGHT,
    BORDER_IRON,
    BORDER_SHADOW,
    EMERALD_OK,
    PANEL_DARK,
    PANEL_INNER,
    PANEL_RAISED,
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


# Grimdark Diablo 1 rarity border & title palette
RARITY_COLORS: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
    # tier: (border_rgb, title_rgb)
    "mundane": ((118, 108, 96), TEXT_BONE),
    "enhanced": ((76, 198, 118), (124, 240, 158)),
    "quantum": ((148, 96, 232), QUANTUM_BRIGHT),
    "mythic": ((228, 182, 74), (255, 224, 128)),
    "consumable": ((92, 152, 196), (168, 218, 246)),
}

# Subtle translucent cell tint behind placed items by rarity
RARITY_FILLS: dict[str, tuple[int, int, int, int]] = {
    "mundane": (42, 37, 34, 130),
    "enhanced": (24, 56, 36, 150),
    "quantum": (48, 28, 76, 160),
    "mythic": (72, 54, 22, 168),
    "consumable": (28, 42, 58, 135),
}

# Short readable tag for 6-slot Diablo Belt consumables
BELT_SHORT_TAG_BY_ATTR: dict[str, str] = {
    "potions_of_healing": "Heal",
    "potions_of_strength": "Str",
    "antidotes": "Anti",
    "elixirs": "Elix",
    "town_portals": "Port",
}

# Belt attribute -> engine.use_consumable short key
BELT_USE_KEY_BY_ATTR: dict[str, str] = {
    "potions_of_healing": "h",
    "potions_of_strength": "g",
    "antidotes": "v",
    "elixirs": "c",
    "town_portals": "p",
}


@dataclass
class HeldItem:
    """An item currently lifted onto the mouse cursor during click-move or drag-and-drop.

    Stores its exact origin so pressing Escape, closing the overlay, or invalid drops always
    snap the item safely back home with zero possibility of item loss.
    """

    item: Item
    origin_kind: str  # "pack" | "stash" | "equip" | "satchel" | "belt"
    origin_gx: int = 0
    origin_gy: int = 0
    origin_slot: str = ""
    origin_belt_idx: int = -1
    origin_tile: tuple[int, int] | None = None
    origin_satchel_idx: int = -1
    press_pos: tuple[int, int] = (0, 0)
    dragged: bool = False


# Clockwise 8-way turntable facing sequence for the Wargear hero inspection alcove (index 1 = signature 3/4 SE)
PREVIEW_SPIN_DIRS: tuple[str, ...] = ("s", "se", "e", "ne", "n", "nw", "w", "sw")
PREVIEW_DIR_LABELS: dict[str, str] = {
    "s": "Front",
    "se": "3/4 Right",
    "e": "Right",
    "ne": "Back-R",
    "n": "Back",
    "nw": "Back-L",
    "w": "Left",
    "sw": "3/4 Left",
}


class InventoryOverlay:
    """Interactive Diablo 1 / Fate spatial inventory overlay for Gear, Iron Stash, and Floor Loot."""

    def __init__(self, fonts: FontSet, assets: AssetManager) -> None:
        self.fonts = fonts
        self.assets = assets

        # Active overlay state
        self.mode: str | None = None  # None | "gear" | "stash" | "satchel"
        self.satchel_tile: tuple[int, int] | None = None
        self.satchel_reason: str = ""
        self.held: HeldItem | None = None
        self.status_banner: str = ""
        self.status_color: tuple[int, int, int] = TEXT_SOFT
        self.status_timer: float = 0.0
        self.satchel_scroll: int = 0
        self._floor_loot_cell_px: int = 38
        self._floor_loot_max_scroll: int = 0
        self._floor_loot_content_h: int = 0
        self._floor_loot_clip_rect: pygame.Rect | None = None
        self._anim_time: float = 0.0

        # Live high-res Wargear hero turntable facing (defaults to signature 3/4 "se")
        self.preview_dir_idx: int = 1
        self.alcove_rect: pygame.Rect | None = None
        self.spin_left_rect: pygame.Rect | None = None
        self.spin_right_rect: pygame.Rect | None = None

        # Cached interactive layout rects (recomputed each frame on draw for crisp hit-testing)
        self.panel_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.pack_grid_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.pack_cell_px: int = 48
        self.stash_grid_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        self.stash_cell_px: int = 36
        self.equip_slot_rects: dict[str, pygame.Rect] = {}
        self.belt_slot_rects: dict[int, pygame.Rect] = {}
        self.satchel_item_rects: list[tuple[int, pygame.Rect]] = []
        self.satchel_take_rects: list[tuple[int, pygame.Rect]] = []
        self.satchel_tray_rect: pygame.Rect | None = None
        self.satchel_header_rect: pygame.Rect | None = None
        self.drop_zone_rect: pygame.Rect | None = None
        self.buttons: list[UIButton] = []

        # Wave 2 unified keyboard & Steam Deck / gamepad spatial focus cursor state
        self.kb_focus_active: bool = False
        self.focus_zone: str = "pack"
        self.pack_cx: int = 0
        self.pack_cy: int = 0
        self.stash_cx: int = 0
        self.stash_cy: int = 0
        self.equip_idx: int = 0
        self.belt_idx: int = 0
        self.satchel_idx: int = 0
        self.btn_idx: int = 0
        self._last_mouse_pos: tuple[int, int] | None = None

    @property
    def is_open(self) -> bool:
        return self.mode is not None

    @property
    def preview_direction(self) -> str:
        """Return the currently selected 8-way facing for the Wargear hero inspection alcove."""
        return PREVIEW_SPIN_DIRS[self.preview_dir_idx % len(PREVIEW_SPIN_DIRS)]

    def spin_preview(self, delta: int) -> str:
        """Rotate the Wargear hero inspection preview by `delta` 45-degree steps and return the new facing."""
        self.preview_dir_idx = (self.preview_dir_idx + int(delta)) % len(PREVIEW_SPIN_DIRS)
        return self.preview_direction

    def open_mode(
        self,
        mode: str,
        *,
        satchel_tile: tuple[int, int] | None = None,
        reason: str = "",
    ) -> None:
        """Open the inventory overlay in `'gear'`, `'stash'`, or `'satchel'` mode."""
        self.mode = mode
        self.satchel_tile = satchel_tile if mode == "satchel" else None
        self.satchel_reason = reason if mode == "satchel" else ""
        self.satchel_scroll = 0
        self.status_banner = ""
        self.status_timer = 0.0
        # Reset spatial cursor cleanly to the primary pane for this mode
        self.focus_zone = "stash" if mode == "stash" else ("satchel" if mode == "satchel" else "pack")
        self.pack_cx = 0
        self.pack_cy = 0
        self.stash_cx = 0
        self.stash_cy = 0
        self.equip_idx = 0
        self.belt_idx = 0
        self.satchel_idx = 0
        self.btn_idx = 0

    def close(self, engine: GameEngine) -> None:
        """Close the overlay cleanly, snapping any cursor-held item safely back to its origin first."""
        if self.held is not None:
            self._restore_held_item(engine)
        self.mode = None
        self.satchel_tile = None
        self.satchel_reason = ""
        self.status_banner = ""
        self.status_timer = 0.0
        self.kb_focus_active = False
        engine.pending_spoils_tray = None

    def update(self, dt: float) -> None:
        self._anim_time += max(0.0, float(dt))
        if self.status_timer > 0.0:
            self.status_timer = max(0.0, self.status_timer - dt)
            if self.status_timer <= 0.0:
                self.status_banner = ""

    def set_status(self, msg: str, color: tuple[int, int, int] = TEXT_SOFT, duration: float = 3.2) -> None:
        self.status_banner = msg
        self.status_color = color
        self.status_timer = duration

    # -----------------------------------------------------------------------
    # Safe Cursor-Held Item Restoration
    # -----------------------------------------------------------------------

    def _restore_held_item(self, engine: GameEngine) -> None:
        """Return `self.held` cleanly to its origin container so an item can NEVER be lost."""
        held = self.held
        self.held = None
        if held is None or engine.player is None:
            return
        p = engine.player
        it = held.item
        if held.origin_kind == "pack":
            if p.pack_grid.can_place(it, held.origin_gx, held.origin_gy):
                p.pack_grid.place_at(it, held.origin_gx, held.origin_gy)
            elif p.pack_grid.add_auto(it) is None:
                engine.drop_items_to_floor_satchel([it], open_tray=False)
            from sauengard.core.inventory import sync_legacy_views
            sync_legacy_views(p)
        elif held.origin_kind == "stash":
            if p.stash_grid.can_place(it, held.origin_gx, held.origin_gy):
                p.stash_grid.place_at(it, held.origin_gx, held.origin_gy)
            else:
                from sauengard.core.inventory import _stash_add_lossless
                _stash_add_lossless(p.stash_grid, it)
            from sauengard.core.inventory import sync_legacy_views
            sync_legacy_views(p)
        elif held.origin_kind == "equip" and held.origin_slot:
            from sauengard.core.inventory import set_equipped_for_slot, sync_legacy_views
            if held.origin_slot == "swap_weapon":
                p.swap_weapon = it
            else:
                set_equipped_for_slot(p, held.origin_slot, it)
            sync_legacy_views(p)
        elif held.origin_kind == "belt":
            slots = ensure_belt_slots_len(p)
            if 0 <= held.origin_belt_idx < BELT_SLOT_COUNT and slots[held.origin_belt_idx] is None:
                place_item_in_belt_slot(p, held.origin_belt_idx, it)
            elif p.pack_grid.add_auto(it) is None:
                engine.drop_items_to_floor_satchel([it], open_tray=False)
            from sauengard.core.inventory import sync_legacy_views
            sync_legacy_views(p)
        elif held.origin_kind == "satchel" and held.origin_tile is not None and engine.floor is not None:
            bucket = engine._floor_satchels.setdefault(engine.floor.floor_key, {})
            sat_list = bucket.setdefault(held.origin_tile, [])
            if 0 <= held.origin_satchel_idx <= len(sat_list):
                sat_list.insert(held.origin_satchel_idx, it)
            else:
                sat_list.append(it)
        else:
            if p.pack_grid.add_auto(it) is None:
                engine.drop_items_to_floor_satchel([it], open_tray=False)
            from sauengard.core.inventory import sync_legacy_views
            sync_legacy_views(p)

    # -----------------------------------------------------------------------
    # Layout Computation (pixel-exact for 1280x760 and larger viewports)
    # -----------------------------------------------------------------------

    def _compute_layout(self, viewport: pygame.Rect, engine: GameEngine) -> None:
        """Compute panel, Paper-Doll, Quick Belt, 10x4 Pack, 10x8 Iron Stash, and Satchel rects."""
        pad = 10
        self.panel_rect = pygame.Rect(
            viewport.x + pad,
            viewport.y + pad,
            max(560, viewport.width - pad * 2),
            max(520, viewport.height - pad * 2),
        )
        pr = self.panel_rect
        self.buttons.clear()
        self.equip_slot_rects.clear()
        self.belt_slot_rects.clear()
        self.satchel_item_rects.clear()
        self.satchel_take_rects.clear()
        self.satchel_tray_rect = None
        self.drop_zone_rect = None
        self.alcove_rect = None
        self.spin_left_rect = None
        self.spin_right_rect = None
        self.stash_grid_rect = pygame.Rect(0, 0, 0, 0)

        # Header Close button (top-right inside panel)
        close_btn = UIButton(
            pygame.Rect(pr.right - 98, pr.y + 10, 84, 30),
            "inv_close",
            "Close",
            enabled=True,
            hotkey="",
            accent=BORDER_GOLD,
        )
        self.buttons.append(close_btn)

        if self.mode == "gear":
            self._layout_gear_mode(pr, engine)
        elif self.mode == "stash":
            self._layout_stash_mode(pr, engine)
        elif self.mode == "satchel":
            self._layout_satchel_mode(pr, engine)

    def _layout_gear_mode(self, pr: pygame.Rect, engine: GameEngine) -> None:
        """Classic Diablo 1 vertical composition: Hero Alcove + Paper-Doll -> Quick Belt -> 10x4 Pack Grid."""
        # 1. Pack grid anchored cleanly toward bottom with comfortable cell size (46..54px)
        avail_w = pr.width - 36
        # Reserve space on right of pack for Tidy & Drop buttons if wide enough, else place beside Quick Belt
        cell = max(40, min(52, (avail_w - 150) // 10, (pr.height - 350) // 4))
        self.pack_cell_px = cell
        grid_w = cell * 10
        grid_h = cell * 4
        footer_h = 34
        grid_y = pr.bottom - footer_h - grid_h - 6
        grid_x = pr.x + 20
        self.pack_grid_rect = pygame.Rect(grid_x, grid_y, grid_w, grid_h)

        # Side action stack immediately right of the 10x4 Pack Grid
        side_x = self.pack_grid_rect.right + 14
        side_w = max(116, pr.right - side_x - 16)
        self.buttons.append(
            UIButton(
                pygame.Rect(side_x, grid_y, side_w, 38),
                "inv_sort_pack",
                "Tidy Pack",
                enabled=True,
                hotkey="",
                accent=BORDER_GOLD,
            )
        )
        # Pure FATE/Diablo Option A: dragging outside the panel drops straight onto the dungeon floor (no satchel drop box)
        self.drop_zone_rect = None

        # 2. Quick Belt strip (6 numbered Diablo sockets [1]-[6] directly above the 10x4 Pack Grid)
        belt_h = 50
        belt_y = grid_y - belt_h - 18
        belt_gap = 8
        belt_slot_w = min(74, max(50, (grid_w - (BELT_SLOT_COUNT - 1) * belt_gap) // BELT_SLOT_COUNT))
        belt_start_x = grid_x
        for i in range(BELT_SLOT_COUNT):
            bx = belt_start_x + i * (belt_slot_w + belt_gap)
            self.belt_slot_rects[i] = pygame.Rect(bx, belt_y, belt_slot_w, belt_h)

        # 3. Hero Inspection Alcove + Paper-Doll Chamber balanced cleanly above the Quick Belt
        doll_top = pr.y + 52
        doll_bot = belt_y - 14
        doll_h = max(190, doll_bot - doll_top)
        cy = doll_top + doll_h // 2

        # Classic Diablo 1 silhouette symmetry around the center armor/hero core
        arm_w, arm_h = 88, min(132, int(doll_h * 0.56))
        boot_w, boot_h = 84, min(72, max(56, doll_h - arm_h - 20))
        wep_w, wep_h = 66, min(142, int(doll_h * 0.62))
        swap_w = 58
        shd_w, shd_h = 78, min(92, int(doll_h * 0.42))
        clk_w, clk_h = 78, min(78, int(doll_h * 0.36))
        ring_sz = 56

        # Balance a generous ~200px-capable Hero Alcove on the left beside the 7-slot Gear Chamber
        left_span = arm_w // 2 + 26 + wep_w + 12 + swap_w + 14
        right_span = arm_w // 2 + 26 + shd_w + 18 + ring_sz + 14
        chamber_w = left_span + right_span
        alcove_gap = 12
        if pr.width >= chamber_w + 200:
            alcove_w = min(244, max(190, pr.width - chamber_w - 44))
            group_w = alcove_w + alcove_gap + chamber_w
            alcove_x = pr.x + max(16, (pr.width - group_w) // 2)
            cx = min(pr.right - 16 - right_span, alcove_x + alcove_w + alcove_gap + left_span)
        else:
            cx = pr.centerx

        center_stack_h = arm_h + 10 + boot_h
        top_y = doll_top + max(4, (doll_h - center_stack_h) // 2)

        # Center: Armor + Boots
        self.equip_slot_rects["armor"] = pygame.Rect(cx - arm_w // 2, top_y, arm_w, arm_h)
        self.equip_slot_rects["boots"] = pygame.Rect(cx - boot_w // 2, top_y + arm_h + 10, boot_w, boot_h)

        # Left flank: Swap Weapon (Diablo-II Quick-Swap) + Primary Weapon + Regen Ring
        left_x = self.equip_slot_rects["armor"].x - wep_w - 26
        self.equip_slot_rects["weapon"] = pygame.Rect(left_x, top_y, wep_w, wep_h)
        swap_x = left_x - swap_w - 12
        self.equip_slot_rects["swap_weapon"] = pygame.Rect(swap_x, top_y, swap_w, wep_h)
        self.equip_slot_rects["ring_of_reg"] = pygame.Rect(
            left_x + (wep_w - ring_sz) // 2,
            top_y + wep_h + 10,
            ring_sz,
            ring_sz,
        )
        self.buttons.append(
            UIButton(
                pygame.Rect(swap_x, top_y + wep_h + 16, swap_w, 34),
                "inv_swap_weapon",
                "Swap",
                enabled=engine.can_quick_swap_weapon(),
                hotkey="",
                accent=(198, 172, 118),
            )
        )

        # Right flank: Shield + Cloak + Prot Ring
        right_x = self.equip_slot_rects["armor"].right + 26
        self.equip_slot_rects["shield"] = pygame.Rect(right_x, top_y, shd_w, shd_h)
        self.equip_slot_rects["cloak"] = pygame.Rect(right_x, top_y + shd_h + 10, clk_w, clk_h)
        ring_rx = right_x + shd_w + 18
        if ring_rx + ring_sz > pr.right - 16:
            # Tight viewport fallback: tuck Prot Ring cleanly beneath Cloak or beside Boots
            ring_rx = self.equip_slot_rects["boots"].right + 18
            ring_ry = self.equip_slot_rects["boots"].y + (boot_h - ring_sz) // 2
        else:
            ring_ry = cy - ring_sz // 2
        self.equip_slot_rects["ring_of_prot"] = pygame.Rect(ring_rx, ring_ry, ring_sz, ring_sz)

        # 4. Deterministic High-Res Hero Inspection Alcove & 8-way Turntable Spin Buttons (`<` / `>`)
        slots = list(self.equip_slot_rects.values())
        if slots:
            chamber_x0 = min(r.x for r in slots) - 14
            chamber_y0 = min(r.y for r in slots) - 8
            chamber_y1 = max(r.bottom for r in slots) + 8
            avail_alcove_w = chamber_x0 - (pr.x + 16) - alcove_gap
            if avail_alcove_w >= 104:
                al_w = min(244, avail_alcove_w)
                al_x = chamber_x0 - alcove_gap - al_w
                # Expand vertical alcove comfortably within the upper chamber so the 256px-backed hero shines!
                al_h = max(chamber_y1 - chamber_y0, min(258, doll_h - 4))
                al_y = doll_top + max(2, (doll_h - al_h) // 2)
                self.alcove_rect = pygame.Rect(al_x, al_y, al_w, al_h)
                spin_w, spin_h = 24, 22
                spin_y = self.alcove_rect.bottom - spin_h - 5
                self.spin_left_rect = pygame.Rect(self.alcove_rect.x + 8, spin_y, spin_w, spin_h)
                self.spin_right_rect = pygame.Rect(self.alcove_rect.right - spin_w - 8, spin_y, spin_w, spin_h)

    _COMPACT_WARGEAR_ORDER: tuple[tuple[str, str], ...] = (
        ("weapon", "Wpn"),
        ("swap_weapon", "Swap"),
        ("shield", "Shd"),
        ("armor", "Arm"),
        ("boots", "Bts"),
        ("cloak", "Clk"),
        ("ring_of_reg", "Reg"),
        ("ring_of_prot", "Prt"),
    )

    def _layout_compact_wargear_strip(self, rx: int, ry: int, total_w: int, slot_h: int) -> None:
        """Place all 8 equipped Wargear slots in one sleek horizontal bar spanning `total_w` above the Pack."""
        gap = 4
        n = len(self._COMPACT_WARGEAR_ORDER)
        sw = max(32, (total_w - gap * (n - 1)) // n)
        used_w = sw * n + gap * (n - 1)
        x0 = rx + max(0, (total_w - used_w) // 2)
        for i, (skey, _short) in enumerate(self._COMPACT_WARGEAR_ORDER):
            self.equip_slot_rects[skey] = pygame.Rect(x0 + i * (sw + gap), ry, sw, slot_h)

    def _layout_stash_mode(self, pr: pygame.Rect, engine: GameEngine) -> None:
        """Side-by-side 10x8 Fieldenberg Iron Stash (left) <-> Equipped Wargear + 10x4 Pack + Belt (right)."""
        p = engine.player
        stash_rows = max(8, p.stash_grid.rows if p is not None else 8)
        # Fit 10-col Stash (left) beside 10-col Pack + compact Wargear strip + Belt (right)
        max_cell_w = (pr.width - 54) // 20
        max_cell_h_stash = (pr.height - 142) // stash_rows
        max_cell_h_right = (pr.height - 252) // 4
        cell = max(26, min(38, max_cell_w, max_cell_h_stash, max_cell_h_right))
        self.stash_cell_px = cell
        self.pack_cell_px = cell

        stash_w = cell * 10
        stash_h = cell * stash_rows
        pack_w = cell * 10
        pack_h = cell * 4

        gap = max(18, min(32, pr.width - stash_w - pack_w - 36))
        total_w = stash_w + gap + pack_w
        start_x = pr.x + (pr.width - total_w) // 2
        top_y = pr.y + 72

        self.stash_grid_rect = pygame.Rect(start_x, top_y, stash_w, stash_h)

        # Right column: Permanent Consolidated Hero Column (Wargear Strip -> 10x4 Pack -> Quick Belt [1]-[6])
        right_x = start_x + stash_w + gap
        wg_h = 48 if pr.height >= 500 else 44
        self._layout_compact_wargear_strip(right_x, top_y, pack_w, wg_h)

        pack_y = top_y + wg_h + 22
        self.pack_grid_rect = pygame.Rect(right_x, pack_y, pack_w, pack_h)

        belt_y = self.pack_grid_rect.bottom + 22
        belt_gap = 6
        belt_w = max(40, (pack_w - (BELT_SLOT_COUNT - 1) * belt_gap) // BELT_SLOT_COUNT)
        belt_h = 44
        for i in range(BELT_SLOT_COUNT):
            self.belt_slot_rects[i] = pygame.Rect(
                self.pack_grid_rect.x + i * (belt_w + belt_gap),
                belt_y,
                belt_w,
                belt_h,
            )

        # Tidy buttons cleanly aligned under Stash & Pack
        btn_y = min(max(self.stash_grid_rect.bottom + 12, belt_y + belt_h + 12), pr.bottom - 66)
        self.buttons.append(
            UIButton(
                pygame.Rect(self.stash_grid_rect.x, btn_y, 136, 32),
                "inv_sort_stash",
                "Tidy Coffer",
                enabled=True,
                hotkey="",
                accent=BORDER_GOLD,
            )
        )
        self.buttons.append(
            UIButton(
                pygame.Rect(self.pack_grid_rect.x, btn_y, 136, 32),
                "inv_sort_pack",
                "Tidy Pack",
                enabled=True,
                hotkey="",
                accent=BORDER_GOLD,
            )
        )

    def _layout_satchel_mode(self, pr: pygame.Rect, engine: GameEngine) -> None:
        """Side-by-side Pack-sized scrollable Floor Loot pane (left) <-> Wargear + 10x4 Pack + Belt (right)."""
        left_w = max(268, min(334, int(pr.width * 0.37)))
        right_avail_w = pr.width - left_w - 50
        wg_h = 48 if pr.height >= 510 else 44
        cell = max(28, min(42, right_avail_w // 10, (pr.height - 294) // 4))
        self.pack_cell_px = cell
        pack_w = cell * 10
        pack_h = cell * 4

        left_x = pr.x + 18
        right_x = left_x + left_w + 18
        tray_y = pr.y + 76
        right_top_y = pr.y + 92

        self.satchel_tray_rect = pygame.Rect(left_x, tray_y, left_w, pr.bottom - 34 - tray_y)

        # Right column: Permanent Consolidated Hero Column (Wargear Strip -> 10x4 Pack -> Quick Belt [1]-[6])
        self._layout_compact_wargear_strip(right_x, right_top_y, pack_w, wg_h)
        pack_y = right_top_y + wg_h + 22
        self.pack_grid_rect = pygame.Rect(right_x, pack_y, pack_w, pack_h)

        # 6-slot Quick Belt [1]-[6] below Pack Grid
        belt_y = self.pack_grid_rect.bottom + 20
        belt_gap = 6
        belt_w = min(68, max(40, (pack_w - (BELT_SLOT_COUNT - 1) * belt_gap) // BELT_SLOT_COUNT))
        belt_h = 44
        for i in range(BELT_SLOT_COUNT):
            self.belt_slot_rects[i] = pygame.Rect(right_x + i * (belt_w + belt_gap), belt_y, belt_w, belt_h)

        # Drop-to-floor zone + Tidy Pack button right below Quick Belt
        ctrl_y = min(belt_y + belt_h + 10, pr.bottom - 66)
        self.buttons.append(
            UIButton(
                pygame.Rect(right_x, ctrl_y, 122, 32),
                "inv_sort_pack",
                "Tidy Pack",
                enabled=True,
                hotkey="",
                accent=BORDER_GOLD,
            )
        )
        self.drop_zone_rect = pygame.Rect(right_x + 132, ctrl_y, max(140, pack_w - 132), 32)

        # Left Floor Loot grid: render items close to Pack cell size; shrink & scroll automatically if overflowing!
        items = self._active_satchel_items(engine)
        clip_top = tray_y + 46
        clip_bot = pr.bottom - 78
        clip_h = max(60, clip_bot - clip_top)
        clip_rect = pygame.Rect(left_x + 8, clip_top, left_w - 16, clip_h)
        self._floor_loot_clip_rect = clip_rect

        def _pack_floor_cells(cell_px: int, flow_w: int) -> tuple[list[tuple[int, int, int, int, int]], int]:
            gap_px = 6
            placed: list[tuple[int, int, int, int, int]] = []
            cur_x = 0
            cur_y = 0
            row_h = 0
            for idx_i, it_i in enumerate(items):
                gw, gh = item_grid_size(it_i)
                iw = max(cell_px, min(flow_w, gw * cell_px))
                ih = max(cell_px, gh * cell_px)
                if cur_x > 0 and cur_x + iw > flow_w:
                    cur_x = 0
                    cur_y += row_h + gap_px
                    row_h = 0
                placed.append((idx_i, cur_x, cur_y, iw, ih))
                cur_x += iw + gap_px
                row_h = max(row_h, ih)
            tot_h = (cur_y + row_h) if placed else 0
            return (placed, tot_h)

        chosen_cell = self.pack_cell_px
        chosen_layout: list[tuple[int, int, int, int, int]] = []
        chosen_total_h = 0
        fits_without_scroll = False

        if items:
            # Start at 100% Pack cell scale and step down gently only if the pile overflows vertically.
            for scale in (1.0, 0.90, 0.80, 0.72):
                cand_cell = max(24, int(round(self.pack_cell_px * scale)))
                cand_layout, cand_h = _pack_floor_cells(cand_cell, clip_rect.width - 4)
                chosen_cell = cand_cell
                chosen_layout = cand_layout
                chosen_total_h = cand_h
                if cand_h <= clip_h:
                    fits_without_scroll = True
                    break
            if not fits_without_scroll:
                # Pile still exceeds viewport -> keep compact readable size & reserve 10px for scrollbar!
                chosen_cell = max(24, int(round(self.pack_cell_px * 0.72)))
                chosen_layout, chosen_total_h = _pack_floor_cells(chosen_cell, max(60, clip_rect.width - 12))

        self._floor_loot_cell_px = chosen_cell
        self._floor_loot_content_h = chosen_total_h
        self._floor_loot_max_scroll = max(0, chosen_total_h - clip_h)
        self.satchel_scroll = max(0, min(self.satchel_scroll, self._floor_loot_max_scroll))

        for idx_i, rx, ry, iw, ih in chosen_layout:
            screen_r = pygame.Rect(clip_rect.x + 2 + rx, clip_rect.y + ry - self.satchel_scroll, iw, ih)
            if screen_r.bottom > clip_rect.top and screen_r.top < clip_rect.bottom:
                self.satchel_item_rects.append((idx_i, screen_r))

        self.buttons.append(
            UIButton(
                pygame.Rect(left_x + 8, pr.bottom - 72, left_w - 16, 32),
                "inv_take_all",
                "Take All That Fits",
                enabled=bool(items),
                hotkey="",
                accent=EMERALD_OK,
            )
        )

    def _active_satchel_items(self, engine: GameEngine) -> list[Item]:
        if self.satchel_tile is None or engine.floor is None:
            return []
        return list(engine._floor_satchels.get(engine.floor.floor_key, {}).get(self.satchel_tile, []))

    # -----------------------------------------------------------------------
    # Coordinate & Hover Helpers
    # -----------------------------------------------------------------------

    def _grid_cell_for_pos(
        self,
        grid_rect: pygame.Rect,
        cell_px: int,
        cols: int,
        rows: int,
        pos: tuple[int, int],
        *,
        item: Item | None = None,
    ) -> tuple[int, int] | None:
        """Convert screen `(x, y)` to grid `(gx, gy)`.

        When holding a multi-cell item (e.g. `2x3` Full Plate), centers the footprint under the
        cursor (classic Diablo 1 centering!) so dropping feels intuitive and forgiving.
        """
        if not grid_rect.collidepoint(pos):
            return None
        rx = pos[0] - grid_rect.x
        ry = pos[1] - grid_rect.y
        if item is not None:
            gw, gh = item_grid_size(item)
            gx = int(round((rx - (gw * cell_px) / 2.0) / float(cell_px)))
            gy = int(round((ry - (gh * cell_px) / 2.0) / float(cell_px)))
            gx = max(0, min(cols - gw, gx))
            gy = max(0, min(rows - gh, gy))
            return (gx, gy)
        gx = rx // cell_px
        gy = ry // cell_px
        if 0 <= gx < cols and 0 <= gy < rows:
            return (gx, gy)
        return None

    def _hovered_item_info(
        self,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> tuple[Item | None, str, str]:
        """Return `(item, source_kind, action_hint)` for whatever item sits under `mouse_pos`."""
        p = engine.player
        if p is None or self.held is not None:
            return (None, "", "")

        # 1. Paper-Doll slots (including Diablo-II Swap Weapon slot)
        for skey, rect in self.equip_slot_rects.items():
            if rect.collidepoint(mouse_pos):
                if skey == "swap_weapon":
                    sw = p.swap_weapon
                    if sw is not None and not is_placeholder_item(sw):
                        return (sw, "swap", "Quick-Swap [X]  •  Drag or R-Click to stow in pack")
                    return (None, "", "")
                it = get_equipped_for_slot(p, skey)
                if not is_placeholder_item(it):
                    row_ph = next((r[4] for r in EQUIP_SLOTS if r[0] == skey), None)
                    hint = "Equipped  •  Drag or R-Click to unequip" if row_ph else "Equipped  •  Swap with another piece"
                    return (it, "equip", hint)
                return (None, "", "")

        # 2. 6-slot Quick Belt ([1]-[6])
        slots = ensure_belt_slots_len(p)
        for b_idx, rect in self.belt_slot_rects.items():
            if rect.collidepoint(mouse_pos):
                b_it = slots[b_idx] if 0 <= b_idx < len(slots) else None
                if b_it is not None:
                    hint = f"Belt [{b_idx + 1}]  •  L-Drag: Move  •  Shift+Click: Pack  •  R-Click: Use"
                    return (b_it, "belt", hint)
                return (None, "", "")

        # 3. 10x4 Pack Grid
        if self.pack_grid_rect.collidepoint(mouse_pos):
            cell = self._grid_cell_for_pos(
                self.pack_grid_rect,
                self.pack_cell_px,
                p.pack_grid.cols,
                p.pack_grid.rows,
                mouse_pos,
            )
            if cell is not None:
                entry = p.pack_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    in_dungeon_now = (not p.in_town) and (engine.floor is not None)
                    if self.mode == "stash":
                        hint = "L-Drag: Move / Equip  •  Shift/R-Click: Store in Iron Coffer"
                    elif self.mode == "satchel":
                        if is_consumable_item(entry.item):
                            hint = "L-Click: Drop on Floor  •  R-Click: Load to Belt"
                        else:
                            hint = "L-Click / Shift+Click: Drop on Floor  •  R-Click: Equip"
                    elif is_consumable_item(entry.item):
                        hint = "L-Drag: Belt [1]-[6] or Pack  •  Shift/R-Click: Load to Belt"
                    else:
                        hint = (
                            "L-Drag: Move  •  Shift+Click: Drop on Floor  •  R-Click: Quick-Equip"
                            if in_dungeon_now
                            else "L-Click: Move  •  R-Click: Quick-Equip"
                        )
                    return (entry.item, "pack", hint)

        # 4. 10x8 Fieldenberg Iron Stash Grid
        if self.mode == "stash" and self.stash_grid_rect.collidepoint(mouse_pos):
            cell = self._grid_cell_for_pos(
                self.stash_grid_rect,
                self.stash_cell_px,
                p.stash_grid.cols,
                p.stash_grid.rows,
                mouse_pos,
            )
            if cell is not None:
                entry = p.stash_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    return (entry.item, "stash", "L-Drag: Move / Equip  •  Shift/R-Click: Withdraw to Pack")

        # 5. Floor Loot Grid
        if self.mode == "satchel":
            items = self._active_satchel_items(engine)
            for idx, rect in self.satchel_item_rects:
                if rect.collidepoint(mouse_pos) and 0 <= idx < len(items):
                    return (items[idx], "satchel", "Click / R-Click: Take to Pack/Belt  •  Drag onto Wargear: Equip")

        return (None, "", "")

    # -----------------------------------------------------------------------
    # Pointer & Keyboard Event Handling
    # -----------------------------------------------------------------------

    def handle_scroll(self, delta: int, engine: GameEngine) -> bool:
        """Scroll the Floor Loot grid smoothly when mouse wheel is spun."""
        if not self.is_open:
            return False
        if self.mode == "satchel":
            step_px = max(28, int(self._floor_loot_cell_px))
            self.satchel_scroll = max(0, min(self._floor_loot_max_scroll, self.satchel_scroll + int(delta) * step_px))
            return True
        return True

    def _focus_zones(self) -> list[str]:
        """Return ordered focus panes for the currently open inventory mode."""
        if self.mode == "stash":
            return ["stash", "pack", "belt", "buttons"]
        if self.mode == "satchel":
            zones = ["satchel", "pack", "belt"]
            if self.drop_zone_rect is not None:
                zones.append("drop")
            zones.append("buttons")
            return zones
        zones = ["pack", "paperdoll", "belt"]
        if self.drop_zone_rect is not None:
            zones.append("drop")
        zones.append("buttons")
        return zones

    def _clamp_grid_cursor(self, which: str, engine: GameEngine) -> tuple[int, int]:
        """Clamp `(cx, cy)` inside grid bounds (accounting for held item footprint when holding)."""
        p = engine.player
        if p is None:
            return (0, 0)
        grid = p.stash_grid if which == "stash" else p.pack_grid
        iw, ih = item_grid_size(self.held.item) if self.held is not None else (1, 1)
        max_x = max(0, grid.cols - iw)
        max_y = max(0, grid.rows - ih)
        if which == "stash":
            self.stash_cx = max(0, min(max_x, self.stash_cx))
            self.stash_cy = max(0, min(max_y, self.stash_cy))
            return (self.stash_cx, self.stash_cy)
        self.pack_cx = max(0, min(max_x, self.pack_cx))
        self.pack_cy = max(0, min(max_y, self.pack_cy))
        return (self.pack_cx, self.pack_cy)

    def _step_grid_cursor(self, which: str, dx: int, dy: int, engine: GameEngine) -> bool:
        """Move grid cursor cleanly; skips over multi-cell item interiors when browsing without holding."""
        p = engine.player
        if p is None:
            return False
        grid = p.stash_grid if which == "stash" else p.pack_grid
        cx, cy = self._clamp_grid_cursor(which, engine)
        iw, ih = item_grid_size(self.held.item) if self.held is not None else (1, 1)
        max_x = max(0, grid.cols - iw)
        max_y = max(0, grid.rows - ih)

        nx, ny = cx + dx, cy + dy
        if self.held is None:
            cur_entry = grid.item_at(cx, cy)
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

        # Smooth cross-pane edge transitions between Stash <-> Pack or Satchel <-> Pack!
        if nx < 0:
            if which == "pack" and self.mode == "stash":
                self.focus_zone = "stash"
                self.stash_cx = p.stash_grid.cols - iw
                self.stash_cy = min(p.stash_grid.rows - ih, cy)
                return True
            if which == "pack" and self.mode == "satchel":
                self.focus_zone = "satchel"
                return True
            if which == "pack" and self.mode == "gear":
                self.focus_zone = "paperdoll"
                return True
            nx = 0
        elif nx > max_x:
            if which == "stash":
                self.focus_zone = "pack"
                self.pack_cx = 0
                self.pack_cy = min(p.pack_grid.rows - ih, cy)
                return True
            nx = max_x

        ny = max(0, min(max_y, ny))
        if which == "stash":
            self.stash_cx, self.stash_cy = nx, ny
        else:
            self.pack_cx, self.pack_cy = nx, ny
        return True

    def _focused_target_rect(self, engine: GameEngine) -> pygame.Rect | None:
        """Return the screen Rect currently highlighted by the spatial keyboard/gamepad cursor."""
        p = engine.player
        if p is None or not self.is_open:
            return None
        zones = self._focus_zones()
        if self.focus_zone not in zones:
            self.focus_zone = zones[0]

        if self.focus_zone == "pack" and self.pack_grid_rect.width > 4:
            cx, cy = self._clamp_grid_cursor("pack", engine)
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

        if self.focus_zone == "stash" and self.stash_grid_rect.width > 4:
            cx, cy = self._clamp_grid_cursor("stash", engine)
            if self.held is not None:
                iw, ih = item_grid_size(self.held.item)
                return pygame.Rect(
                    self.stash_grid_rect.x + cx * self.stash_cell_px,
                    self.stash_grid_rect.y + cy * self.stash_cell_px,
                    iw * self.stash_cell_px,
                    ih * self.stash_cell_px,
                )
            entry = p.stash_grid.item_at(cx, cy)
            if entry is not None:
                ew, eh = item_grid_size(entry.item)
                return pygame.Rect(
                    self.stash_grid_rect.x + entry.gx * self.stash_cell_px,
                    self.stash_grid_rect.y + entry.gy * self.stash_cell_px,
                    ew * self.stash_cell_px,
                    eh * self.stash_cell_px,
                )
            return pygame.Rect(
                self.stash_grid_rect.x + cx * self.stash_cell_px,
                self.stash_grid_rect.y + cy * self.stash_cell_px,
                self.stash_cell_px,
                self.stash_cell_px,
            )

        if self.focus_zone == "paperdoll":
            keys = list(self.equip_slot_rects.keys())
            if keys:
                self.equip_idx = max(0, min(len(keys) - 1, self.equip_idx))
                return self.equip_slot_rects[keys[self.equip_idx]]

        if self.focus_zone == "belt":
            keys = list(self.belt_slot_rects.keys())
            if keys:
                self.belt_idx = max(0, min(len(keys) - 1, self.belt_idx))
                return self.belt_slot_rects[keys[self.belt_idx]]

        if self.focus_zone == "satchel":
            items = self._active_satchel_items(engine)
            if items and self.satchel_item_rects:
                self.satchel_idx = max(0, min(len(items) - 1, self.satchel_idx))
                for idx, rect in self.satchel_item_rects:
                    if idx == self.satchel_idx:
                        return rect
                return self.satchel_item_rects[0][1]

        if self.focus_zone == "drop" and self.drop_zone_rect is not None:
            return self.drop_zone_rect

        if self.focus_zone == "buttons" and self.buttons:
            self.btn_idx = max(0, min(len(self.buttons) - 1, self.btn_idx))
            return self.buttons[self.btn_idx].rect

        return None

    def _focused_target_pos(self, engine: GameEngine) -> tuple[int, int] | None:
        """Return the exact pointer center corresponding to the focused slot, cell, or button."""
        r = self._focused_target_rect(engine)
        return r.center if r is not None else None

    def _effective_pointer_pos(self, engine: GameEngine, mouse_pos: tuple[int, int]) -> tuple[int, int]:
        """Use the spatial cursor center when navigating via keyboard/gamepad, else live mouse_pos."""
        if self.kb_focus_active:
            fp = self._focused_target_pos(engine)
            if fp is not None:
                return fp
        return mouse_pos

    def handle_ui_action(self, action: Any, engine: GameEngine) -> tuple[bool, list[str]]:
        """Handle semantic keyboard & Steam Deck / gamepad `UIAction` commands inside InventoryOverlay."""
        from sauengard.gfx.focus import UIAction, step_2d_focus, step_focus_id, step_focus_index

        if not self.is_open or engine.player is None:
            return (False, [])

        if action == UIAction.BACK:
            if self.held is not None:
                self._restore_held_item(engine)
                self.set_status("Returned item cleanly.", TEXT_MUTED, 1.8)
                return (True, ["sfx:scroll_read"])
            self.close(engine)
            return (True, ["close_inventory"])

        if action == UIAction.INVENTORY and self.mode == "gear":
            self.close(engine)
            return (True, ["close_inventory"])

        self.kb_focus_active = True
        zones = self._focus_zones()
        if self.focus_zone not in zones:
            self.focus_zone = zones[0]

        # Zone jumping (Tab / Shift+Tab / RB / LB)
        if action in (UIAction.NEXT_ZONE, UIAction.PREV_ZONE):
            delta = 1 if action == UIAction.NEXT_ZONE else -1
            self.focus_zone = step_focus_id(self.focus_zone, zones, delta)
            return (True, [])

        # Directional movement inside active pane
        if action in (UIAction.NAV_UP, UIAction.NAV_DOWN, UIAction.NAV_LEFT, UIAction.NAV_RIGHT):
            dx = -1 if action == UIAction.NAV_LEFT else (1 if action == UIAction.NAV_RIGHT else 0)
            dy = -1 if action == UIAction.NAV_UP else (1 if action == UIAction.NAV_DOWN else 0)

            if self.focus_zone in ("pack", "stash"):
                self._step_grid_cursor(self.focus_zone, dx, dy, engine)
                return (True, [])

            if self.focus_zone == "paperdoll":
                keys = list(self.equip_slot_rects.keys())
                if keys:
                    rects = [self.equip_slot_rects[k] for k in keys]
                    if action == UIAction.NAV_RIGHT and self.equip_idx < len(rects):
                        # Pressing Right from rightmost paper-doll column hops naturally into Pack!
                        cur_x = rects[self.equip_idx].centerx
                        if all(r.centerx <= cur_x + 4 for r in rects):
                            self.focus_zone = "pack"
                            self.pack_cx = 0
                            return (True, [])
                    self.equip_idx = step_2d_focus(rects, self.equip_idx, action)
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

            if self.focus_zone == "satchel":
                items = self._active_satchel_items(engine)
                if action == UIAction.NAV_RIGHT:
                    self.focus_zone = "pack"
                    self.pack_cx = 0
                    return (True, [])
                if items and dy != 0:
                    self.satchel_idx = max(0, min(len(items) - 1, self.satchel_idx + dy))
                    # Keep focused satchel row scrolled cleanly inside the visible tray window
                    vis_rows = max(1, len(self.satchel_item_rects))
                    if self.satchel_idx < self.satchel_scroll:
                        self.satchel_scroll = self.satchel_idx
                    elif self.satchel_idx >= self.satchel_scroll + vis_rows:
                        self.satchel_scroll = self.satchel_idx - vis_rows + 1
                return (True, [])

            if self.focus_zone == "buttons":
                if self.buttons:
                    delta = 1 if action in (UIAction.NAV_RIGHT, UIAction.NAV_DOWN) else -1
                    mask = [bool(b.enabled) for b in self.buttons]
                    self.btn_idx = step_focus_index(self.btn_idx, len(self.buttons), delta, mask)
                return (True, [])

            if self.focus_zone == "drop":
                if action in (UIAction.NAV_UP, UIAction.NAV_LEFT):
                    self.focus_zone = "pack"
                elif action in (UIAction.NAV_DOWN, UIAction.NAV_RIGHT):
                    self.focus_zone = "buttons"
                return (True, [])

        # Confirm (Enter / Gamepad A): Pick up / Place / Swap / Activate Button
        if action == UIAction.CONFIRM:
            if self.focus_zone == "buttons" and self.buttons:
                self.btn_idx = max(0, min(len(self.buttons) - 1, self.btn_idx))
                btn = self.buttons[self.btn_idx]
                if btn.enabled:
                    return self._handle_button(btn.action_id, engine)
                return (True, [])
            pos = self._focused_target_pos(engine)
            if pos is not None:
                was_holding = (self.held is not None)
                consumed, acts = self.handle_left_down(pos, engine)
                # Anchor grid cursor to top-left origin when picking up a multi-cell item
                if not was_holding and self.held is not None:
                    if self.held.origin_kind == "pack":
                        self.pack_cx, self.pack_cy = self.held.origin_gx, self.held.origin_gy
                    elif self.held.origin_kind == "stash":
                        self.stash_cx, self.stash_cy = self.held.origin_gx, self.held.origin_gy
                return (consumed, acts)
            return (True, [])

        # Quick-Action (Space / Gamepad X): Same as Right-Click (Equip/Unequip/Drink/Transfer/Take)
        if action == UIAction.QUICK_ACTION:
            if self.focus_zone == "buttons" and self.buttons:
                self.btn_idx = max(0, min(len(self.buttons) - 1, self.btn_idx))
                btn = self.buttons[self.btn_idx]
                if btn.enabled:
                    return self._handle_button(btn.action_id, engine)
                return (True, [])
            pos = self._focused_target_pos(engine)
            if pos is not None:
                return self.handle_right_click(pos, engine)
            return (True, [])

        return (True, [])

    def handle_key(self, ev: pygame.event.Event, engine: GameEngine) -> tuple[bool, list[str]]:
        """Handle keyboard navigation, Pick-Up/Place (Enter), Quick-Action (Space), and Esc/I inside InventoryOverlay."""
        from sauengard.gfx.focus import translate_key_event

        if not self.is_open:
            return (False, [])
        if ev.key == pygame.K_i and self.mode == "gear":
            self.close(engine)
            return (True, ["close_inventory"])
        if ev.key == pygame.K_x:
            return self._handle_button("inv_swap_weapon", engine)
        if self.mode == "gear" and ev.key in (pygame.K_LEFTBRACKET, pygame.K_RIGHTBRACKET):
            self.spin_preview(-1 if ev.key == pygame.K_LEFTBRACKET else 1)
            return (True, ["sfx:scroll_read"])
        ui_act = translate_key_event(ev, allow_wasd=False, space_is_quick=True)
        if ui_act is not None:
            return self.handle_ui_action(ui_act, engine)
        return (True, [])

    def handle_mouse_motion(self, pos: tuple[int, int]) -> None:
        if self._last_mouse_pos is not None:
            mx = pos[0] - self._last_mouse_pos[0]
            my = pos[1] - self._last_mouse_pos[1]
            if mx * mx + my * my >= 16:  # Real mouse motion cleanly hands hover back to pointer
                self.kb_focus_active = False
        self._last_mouse_pos = pos
        if self.held is not None and not self.held.dragged:
            dx = pos[0] - self.held.press_pos[0]
            dy = pos[1] - self.held.press_pos[1]
            if dx * dx + dy * dy >= 36:  # 6px threshold distinguishes drag from click-pickup
                self.held.dragged = True

    def handle_left_down(self, pos: tuple[int, int], engine: GameEngine) -> tuple[bool, list[str]]:
        """Handle LMB press: button clicks, hero turntable spin, item pickup, or click-to-place/swap."""
        if not self.is_open or engine.player is None:
            return (False, [])
        p = engine.player

        # 1. Check overlay action buttons (Close, Tidy Pack, Tidy Stash, Take All)
        for btn in self.buttons:
            if btn.enabled and btn.rect.collidepoint(pos):
                return self._handle_button(btn.action_id, engine)

        # 1b. Check Wargear 8-way hero turntable spin arrows (`<` / `>`)
        if self.mode == "gear":
            if self.spin_left_rect is not None and self.spin_left_rect.collidepoint(pos):
                self.spin_preview(-1)
                return (True, ["sfx:scroll_read"])
            if self.spin_right_rect is not None and self.spin_right_rect.collidepoint(pos):
                self.spin_preview(1)
                return (True, ["sfx:scroll_read"])

        # 2. If already holding an item on cursor, attempt to place / equip / swap / drop at `pos`!
        if self.held is not None:
            return self._attempt_drop_held(pos, engine)

        # 3. Otherwise, attempt to pick up (or Shift+Click quick-move/drop) an item under `pos`!
        shift_held = bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)

        # 3a. From 10x4 Pack Grid
        if self.pack_grid_rect.collidepoint(pos):
            cell = self._grid_cell_for_pos(
                self.pack_grid_rect, self.pack_cell_px, p.pack_grid.cols, p.pack_grid.rows, pos
            )
            if cell is not None:
                entry = p.pack_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    if shift_held:
                        if self.mode == "stash":
                            ok, msg = engine.inventory_transfer_entry("pack", entry)
                            self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                            return (True, ["sfx:equip_gear"] if ok else [])
                        if self.mode == "gear" and is_consumable_item(entry.item):
                            ok, msg = engine.inventory_move_pack_to_belt(entry)
                            self.set_status(msg, EMERALD_OK if ok else TEXT_GOLD)
                            return (True, ["sfx:equip_gear"] if ok else [])
                        in_dungeon = (not p.in_town) and (engine.floor is not None)
                        if in_dungeon:
                            item_to_drop = entry.item
                            engine.inventory_remove_entry("pack", entry)
                            target_tile = self.satchel_tile if self.mode == "satchel" else None
                            ok, msg, _logs = engine.inventory_drop_item_to_floor(
                                item_to_drop,
                                open_tray=False,
                                target_tile=target_tile,
                            )
                            if ok:
                                self.set_status(msg, TEXT_GOLD, 2.2)
                                return (True, ["sfx:weapon_swap"])
                            # Restore if drop somehow failed
                            p.pack_grid.place_at(item_to_drop, entry.gx, entry.gy)
                            from sauengard.core.inventory import sync_legacy_views
                            sync_legacy_views(p)
                            self.set_status(msg, BLOOD_BRIGHT, 2.2)
                            return (True, [])
                        self.set_status(
                            "Ground drops are dungeon-only — use Iron Stash or sell in Fieldenberg.",
                            TEXT_MUTED,
                            2.4,
                        )
                        return (True, [])
                    engine.inventory_remove_entry("pack", entry)
                    self.held = HeldItem(
                        item=entry.item,
                        origin_kind="pack",
                        origin_gx=entry.gx,
                        origin_gy=entry.gy,
                        press_pos=pos,
                    )
                    return (True, ["sfx:scroll_read"])
            return (True, [])

        # 3b. From 10x8 Iron Stash Grid
        if self.mode == "stash" and self.stash_grid_rect.collidepoint(pos):
            cell = self._grid_cell_for_pos(
                self.stash_grid_rect, self.stash_cell_px, p.stash_grid.cols, p.stash_grid.rows, pos
            )
            if cell is not None:
                entry = p.stash_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    if shift_held:
                        ok, msg = engine.inventory_transfer_entry("stash", entry)
                        self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                        return (True, ["sfx:equip_gear"] if ok else [])
                    engine.inventory_remove_entry("stash", entry)
                    self.held = HeldItem(
                        item=entry.item,
                        origin_kind="stash",
                        origin_gx=entry.gx,
                        origin_gy=entry.gy,
                        press_pos=pos,
                    )
                    return (True, ["sfx:scroll_read"])
            return (True, [])

        # 3c. From Paper-Doll (removable slots: weapon, swap_weapon, shield, cloak, rings)
        for skey, rect in self.equip_slot_rects.items():
            if rect.collidepoint(pos):
                if skey == "swap_weapon":
                    sw = p.swap_weapon
                    if sw is not None and not is_placeholder_item(sw):
                        from sauengard.core.inventory import sync_legacy_views
                        p.swap_weapon = None
                        sync_legacy_views(p)
                        self.held = HeldItem(
                            item=sw,
                            origin_kind="equip",
                            origin_slot="swap_weapon",
                            press_pos=pos,
                        )
                        return (True, ["sfx:equip_gear"])
                    return (True, [])
                row = next((r for r in EQUIP_SLOTS if r[0] == skey), None)
                cur = get_equipped_for_slot(p, skey)
                if row is not None and not is_placeholder_item(cur):
                    if row[4] is None:
                        self.set_status(f"{row[3]} is always worn — drag another piece onto this slot to swap!", TEXT_GOLD)
                        return (True, [])
                    from sauengard.core.inventory import set_equipped_for_slot, sync_legacy_views
                    set_equipped_for_slot(p, skey, Item.from_catalog(engine.data, row[4]))
                    sync_legacy_views(p)
                    self.held = HeldItem(
                        item=cur,
                        origin_kind="equip",
                        origin_slot=skey,
                        press_pos=pos,
                    )
                    return (True, ["sfx:equip_gear"])
                return (True, [])

        # 3c-ii. From 6-slot Quick Belt ([1]-[6]): L-Drag to move/reorder, Shift+Click -> Pack
        for b_idx, rect in self.belt_slot_rects.items():
            if rect.collidepoint(pos):
                slots = ensure_belt_slots_len(p)
                if 0 <= b_idx < len(slots) and slots[b_idx] is not None:
                    if shift_held:
                        ok, msg = engine.inventory_move_belt_to_pack(b_idx)
                        self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                        return (True, ["sfx:equip_gear"] if ok else [])
                    ok, taken_it, _msg = engine.inventory_take_belt(b_idx)
                    if ok and taken_it is not None:
                        self.held = HeldItem(
                            item=taken_it,
                            origin_kind="belt",
                            origin_belt_idx=b_idx,
                            press_pos=pos,
                        )
                        return (True, ["sfx:scroll_read"])
                return (True, [])

        # 3d. From Floor Loot grid
        if self.mode == "satchel" and self.satchel_tile is not None and engine.floor is not None:
            for idx, take_rect in self.satchel_take_rects:
                if take_rect.collidepoint(pos):
                    ok, msg = engine.inventory_take_from_satchel(self.satchel_tile, idx)
                    if ok:
                        if not self._active_satchel_items(engine):
                            if self.focus_zone == "satchel":
                                self.focus_zone = "pack"
                            self.set_status(f"{msg} Floor pile cleared.", EMERALD_OK, 2.6)
                        else:
                            self.set_status(msg, EMERALD_OK, 2.2)
                        return (True, ["sfx:equip_gear"])
                    self.set_status(
                        "Pack full — drop a Pack item on the floor first!",
                        TEXT_GOLD,
                        3.6,
                    )
                    return (True, [])
            satchel = engine._floor_satchels.get(engine.floor.floor_key, {}).get(self.satchel_tile, [])
            for idx, rect in self.satchel_item_rects:
                if rect.collidepoint(pos) and 0 <= idx < len(satchel):
                    it = satchel.pop(idx)
                    engine.prune_empty_satchels()
                    self.held = HeldItem(
                        item=it,
                        origin_kind="satchel",
                        origin_tile=self.satchel_tile,
                        origin_satchel_idx=idx,
                        press_pos=pos,
                    )
                    return (True, ["sfx:weapon_swap"])

        return (self.panel_rect.collidepoint(pos), [])

    def handle_left_up(self, pos: tuple[int, int], engine: GameEngine) -> tuple[bool, list[str]]:
        """Complete a drag-and-drop release — or in Satchel mode, 1-click move Pack <-> Floor Loot!"""
        if not self.is_open or self.held is None:
            return (False, [])
        if self.held.dragged:
            return self._attempt_drop_held(pos, engine)
        # Dead-simple Floor Loot UX: a normal single Left-Click (without dragging) instantly moves the item across!
        if self.mode == "satchel" and self.satchel_tile is not None and engine.player is not None:
            p = engine.player
            held = self.held
            if held.origin_kind == "pack":
                ok, msg, _logs = engine.inventory_drop_item_to_floor(
                    held.item,
                    open_tray=False,
                    target_tile=self.satchel_tile,
                )
                if ok:
                    self.held = None
                    self.set_status(msg, TEXT_GOLD, 2.2)
                    return (True, ["sfx:weapon_swap"])
                self._restore_held_item(engine)
                self.set_status(msg, BLOOD_BRIGHT)
                return (True, [])
            if held.origin_kind == "satchel":
                placed, _ov = add_item_to_player_pack_or_overflow(engine.data, p, held.item)
                if placed:
                    self.held = None
                    if not self._active_satchel_items(engine):
                        if self.focus_zone == "satchel":
                            self.focus_zone = "pack"
                        self.set_status(f"Picked up {held.item.name}. Floor pile cleared.", EMERALD_OK, 2.6)
                    else:
                        self.set_status(f"Moved {held.item.name} to Pack.", EMERALD_OK, 2.2)
                    return (True, ["sfx:equip_gear"])
                gw, gh = item_grid_size(held.item)
                self._restore_held_item(engine)
                self.set_status(
                    f"Pack full (needs {gw}x{gh}) — drop a Pack item on the floor first!",
                    TEXT_GOLD,
                    3.6,
                )
                return (True, [])
        return (True, [])

    def handle_right_click(self, pos: tuple[int, int], engine: GameEngine) -> tuple[bool, list[str]]:
        """Right-click quick actions: equip / unequip / drink / load belt / stash-transfer / take-from-floor."""
        if not self.is_open or engine.player is None:
            return (False, [])
        p = engine.player

        # Right-clicking while holding an item snaps it safely back to its origin!
        if self.held is not None:
            self._restore_held_item(engine)
            self.set_status("Returned item cleanly.", TEXT_MUTED, 1.8)
            return (True, ["sfx:scroll_read"])

        # 1. Right-click Paper-Doll slot -> unequip into pack
        for skey, rect in self.equip_slot_rects.items():
            if rect.collidepoint(pos):
                if skey == "swap_weapon":
                    ok, msg = engine.inventory_unequip_swap_weapon()
                else:
                    ok, msg = engine.inventory_unequip_slot(skey)
                self.set_status(msg, EMERALD_OK if ok else TEXT_GOLD)
                return (True, ["sfx:equip_gear"] if ok else [])

        # 2. Right-click 6-slot Quick Belt socket -> use consumable in that exact slot (or warn in town)
        slots = ensure_belt_slots_len(p)
        for b_idx, rect in self.belt_slot_rects.items():
            if rect.collidepoint(pos):
                if not (0 <= b_idx < len(slots)) or slots[b_idx] is None:
                    self.set_status(f"Belt [{b_idx + 1}] is empty — drag a potion or scroll here.", TEXT_MUTED)
                    return (True, [])
                if p.in_town:
                    self.set_status("Rest at The Slumbering Bear Inn — save potions for the depths!", TEXT_GOLD)
                    return (True, [])
                return (True, [f"use_belt:{b_idx}"])

        # 3. Right-click 10x4 Pack Grid entry
        if self.pack_grid_rect.collidepoint(pos):
            cell = self._grid_cell_for_pos(
                self.pack_grid_rect, self.pack_cell_px, p.pack_grid.cols, p.pack_grid.rows, pos
            )
            if cell is not None:
                entry = p.pack_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    if self.mode == "stash":
                        ok, msg = engine.inventory_transfer_entry("pack", entry)
                        self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                        return (True, ["sfx:equip_gear"] if ok else [])
                    if self.mode == "satchel" and self.satchel_tile is not None:
                        mods = pygame.key.get_mods()
                        if mods & pygame.KMOD_SHIFT:
                            engine.inventory_remove_entry("pack", entry)
                            ok, msg, _logs = engine.inventory_drop_item_to_floor(
                                entry.item,
                                open_tray=False,
                                target_tile=self.satchel_tile,
                            )
                            self.set_status(msg, TEXT_GOLD if ok else BLOOD_BRIGHT)
                            return (True, ["sfx:weapon_swap"] if ok else [])
                    if is_consumable_item(entry.item):
                        ok, msg = engine.inventory_move_pack_to_belt(entry)
                        self.set_status(msg, EMERALD_OK if ok else TEXT_GOLD)
                        return (True, ["sfx:equip_gear"] if ok else [])
                    ok, msg = engine.inventory_quick_equip_entry(entry)
                    self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                    return (True, ["sfx:equip_gear"] if ok else [])
            return (True, [])

        # 4. Right-click 10x8 Iron Stash entry -> withdraw into Pack / Belt
        if self.mode == "stash" and self.stash_grid_rect.collidepoint(pos):
            cell = self._grid_cell_for_pos(
                self.stash_grid_rect, self.stash_cell_px, p.stash_grid.cols, p.stash_grid.rows, pos
            )
            if cell is not None:
                entry = p.stash_grid.item_at(cell[0], cell[1])
                if entry is not None:
                    ok, msg = engine.inventory_transfer_entry("stash", entry)
                    self.set_status(msg, EMERALD_OK if ok else BLOOD_BRIGHT)
                    return (True, ["sfx:equip_gear"] if ok else [])
            return (True, [])

        # 5. Right-click Floor Loot item -> take directly into Belt / Pack
        if self.mode == "satchel" and self.satchel_tile is not None:
            for idx, rect in self.satchel_item_rects:
                if rect.collidepoint(pos):
                    ok, msg = engine.inventory_take_from_satchel(self.satchel_tile, idx)
                    if ok:
                        if not self._active_satchel_items(engine):
                            if self.focus_zone == "satchel":
                                self.focus_zone = "pack"
                            self.set_status(f"{msg} Floor pile cleared.", EMERALD_OK, 2.6)
                        else:
                            self.set_status(msg, EMERALD_OK, 2.2)
                        return (True, ["sfx:equip_gear"])
                    self.set_status(
                        "Pack full — drop a Pack item on the floor first!",
                        TEXT_GOLD,
                        3.6,
                    )
                    return (True, [])

        return (self.panel_rect.collidepoint(pos), [])

    def _quick_use_consumable_attr(self, attr: str, engine: GameEngine) -> tuple[bool, list[str]]:
        """Trigger belt consumable use cleanly when exploring in the dungeon."""
        p = engine.player
        if p is None:
            return (True, [])
        if p.in_town:
            self.set_status("Rest at The Slumbering Bear Inn — save potions for the depths!", TEXT_GOLD)
            return (True, [])
        if total_consumable_count(p, attr) <= 0:
            self.set_status("None remaining.", TEXT_MUTED)
            return (True, [])
        use_key = BELT_USE_KEY_BY_ATTR.get(attr, "")
        if not use_key:
            return (True, [])
        return (True, [f"use_consumable:{use_key}"])

    def _attempt_drop_held(self, pos: tuple[int, int], engine: GameEngine) -> tuple[bool, list[str]]:
        """Place, swap, equip, or drop the currently cursor-held item at screen position `pos`."""
        held = self.held
        p = engine.player
        if held is None or p is None:
            return (False, [])

        # 1. Drop onto 10x4 Pack Grid (empty placement OR Diablo single-item swap!)
        if self.pack_grid_rect.collidepoint(pos):
            cell = self._grid_cell_for_pos(
                self.pack_grid_rect,
                self.pack_cell_px,
                p.pack_grid.cols,
                p.pack_grid.rows,
                pos,
                item=held.item,
            )
            if cell is not None:
                ok, _entry, displaced = engine.inventory_grid_place_or_swap("pack", held.item, cell[0], cell[1])
                if ok:
                    if displaced is not None:
                        self.held = HeldItem(
                            item=displaced,
                            origin_kind="pack",
                            origin_gx=cell[0],
                            origin_gy=cell[1],
                            press_pos=pos,
                            dragged=False,
                        )
                        self.set_status(f"Swapped {held.item.name} with {displaced.name}.", TEXT_GOLD, 2.2)
                    else:
                        self.held = None
                        if self.mode == "satchel" and not self._active_satchel_items(engine):
                            if self.focus_zone == "satchel":
                                self.focus_zone = "pack"
                            self.set_status(f"Placed {held.item.name} in pack. Floor pile cleared.", EMERALD_OK, 2.4)
                        else:
                            self.set_status(f"Placed {held.item.name} in pack.", TEXT_SOFT, 1.8)
                    return (True, ["sfx:equip_gear"])
            self.set_status("Blocked — move overlapping items or swap with a single item.", BLOOD_BRIGHT)
            return (True, [])

        # 2. Drop onto 10x8 Fieldenberg Iron Stash Grid
        if self.mode == "stash" and self.stash_grid_rect.collidepoint(pos):
            cell = self._grid_cell_for_pos(
                self.stash_grid_rect,
                self.stash_cell_px,
                p.stash_grid.cols,
                p.stash_grid.rows,
                pos,
                item=held.item,
            )
            if cell is not None:
                ok, _entry, displaced = engine.inventory_grid_place_or_swap("stash", held.item, cell[0], cell[1])
                if ok:
                    if displaced is not None:
                        self.held = HeldItem(
                            item=displaced,
                            origin_kind="stash",
                            origin_gx=cell[0],
                            origin_gy=cell[1],
                            press_pos=pos,
                            dragged=False,
                        )
                        self.set_status(f"Swapped {held.item.name} with {displaced.name} in Iron Coffer.", TEXT_GOLD, 2.2)
                    else:
                        self.held = None
                        self.set_status(f"Stored {held.item.name} in Iron Coffer.", EMERALD_OK, 2.0)
                    return (True, ["sfx:equip_gear"])
            self.set_status("Blocked — overlaps multiple items in Iron Coffer.", BLOOD_BRIGHT)
            return (True, [])

        # 3. Drop onto Wargear Equipment Slot (including Diablo-II Swap Weapon slot)
        for skey, rect in self.equip_slot_rects.items():
            if rect.collidepoint(pos):
                if skey == "swap_weapon":
                    if held.item.item_type != "Weapons":
                        self.set_status("Only weapons can be placed in the Swap slot.", BLOOD_BRIGHT)
                        return (True, [])
                    ok, displaced, msg = engine.inventory_equip_swap_weapon(held.item)
                    if ok:
                        if displaced is not None:
                            self.held = HeldItem(
                                item=displaced,
                                origin_kind="equip",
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
                        self.held = HeldItem(
                            item=displaced,
                            origin_kind="equip",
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

        # 4. Drop any consumable onto ANY 6-slot Quick Belt socket [1]-[6] (supports Diablo swap!)
        for b_idx, rect in self.belt_slot_rects.items():
            if rect.collidepoint(pos):
                if not is_consumable_item(held.item):
                    self.set_status("Only potions and scrolls fit on the Quick Belt.", BLOOD_BRIGHT)
                    return (True, [])
                ok, displaced, msg = engine.inventory_place_belt(b_idx, held.item)
                if ok:
                    if displaced is not None:
                        self.held = HeldItem(
                            item=displaced,
                            origin_kind="belt",
                            origin_belt_idx=b_idx,
                            press_pos=pos,
                            dragged=False,
                        )
                        self.set_status(f"Swapped {held.item.name} into Belt [{b_idx + 1}].", TEXT_GOLD, 2.0)
                    else:
                        self.held = None
                        if self.mode == "satchel" and not self._active_satchel_items(engine):
                            if self.focus_zone == "satchel":
                                self.focus_zone = "pack"
                            self.set_status(f"{msg} Floor pile cleared.", EMERALD_OK, 2.4)
                        else:
                            self.set_status(msg, EMERALD_OK, 2.0)
                    return (True, ["sfx:equip_gear"])
                self.set_status(msg, BLOOD_BRIGHT)
                return (True, [])

        # 5. Drop onto entire Left Satchel Panel OR Floor / Satchel Drop Zone (dungeon only!)
        hit_satchel_panel = (
            self.mode == "satchel"
            and self.satchel_tray_rect is not None
            and self.satchel_tray_rect.collidepoint(pos)
        )
        hit_drop_zone = self.drop_zone_rect is not None and self.drop_zone_rect.collidepoint(pos)
        if hit_satchel_panel or hit_drop_zone:
            target_tile = self.satchel_tile if self.mode == "satchel" else None
            ok, msg, _logs = engine.inventory_drop_item_to_floor(
                held.item,
                open_tray=False,
                target_tile=target_tile,
            )
            if ok:
                self.held = None
                self.set_status(msg, TEXT_GOLD, 2.2)
                return (True, ["sfx:weapon_swap"])
            self.set_status(msg, BLOOD_BRIGHT)
            return (True, [])

        # FATE / Diablo ground drop: releasing a held item OUTSIDE the inventory panel drops it onto
        # the dungeon floor (dungeon-only, RAM-only — vanishes on quit). In Fieldenberg Town, safely snap back!
        if not self.panel_rect.collidepoint(pos):
            in_dungeon = (
                engine.player is not None
                and not engine.player.in_town
                and engine.floor is not None
            )
            if in_dungeon:
                target_tile = self.satchel_tile if self.mode == "satchel" else None
                ok, msg, _logs = engine.inventory_drop_item_to_floor(
                    held.item,
                    open_tray=False,
                    target_tile=target_tile,
                )
                if ok:
                    self.held = None
                    self.set_status(msg, TEXT_GOLD, 2.2)
                    return (True, ["sfx:weapon_swap"])
                self._restore_held_item(engine)
                self.set_status(msg, BLOOD_BRIGHT, 2.2)
                return (True, [])
            self._restore_held_item(engine)
            self.set_status("Ground drops are dungeon-only — use Iron Stash or sell in Fieldenberg.", TEXT_MUTED, 2.4)
            return (True, ["sfx:equip_gear"])

        return (True, [])

    def _handle_button(self, action_id: str, engine: GameEngine) -> tuple[bool, list[str]]:
        if action_id == "inv_close":
            self.close(engine)
            return (True, ["close_inventory"])
        if action_id == "inv_swap_weapon":
            if self.held is not None:
                self._restore_held_item(engine)
            if not engine.can_quick_swap_weapon():
                self.set_status("Place a secondary weapon in the Swap slot or Pack first.", TEXT_MUTED)
                return (True, [])
            res = engine.quick_swap_weapon()
            note = next((e.text for e in res.events if hasattr(e, "text")), "Swapped weapons.")
            self.set_status(note, TEXT_GOLD, 2.4)
            return (True, ["sfx:weapon_swap"])
        if action_id == "inv_sort_pack":
            if self.held is not None:
                self._restore_held_item(engine)
            ok, msg = engine.inventory_auto_sort("pack")
            self.set_status(msg, EMERALD_OK if ok else TEXT_MUTED)
            return (True, ["sfx:equip_gear"] if ok else [])
        if action_id == "inv_sort_stash":
            if self.held is not None:
                self._restore_held_item(engine)
            ok, msg = engine.inventory_auto_sort("stash")
            self.set_status(msg, EMERALD_OK if ok else TEXT_MUTED)
            return (True, ["sfx:equip_gear"] if ok else [])
        if action_id == "inv_take_all" and self.satchel_tile is not None:
            taken = 0
            while True:
                items = self._active_satchel_items(engine)
                if not items:
                    break
                moved_any = False
                for i in range(len(items)):
                    ok, _ = engine.inventory_take_from_satchel(self.satchel_tile, i)
                    if ok:
                        taken += 1
                        moved_any = True
                        break
                if not moved_any:
                    break
            if not self._active_satchel_items(engine):
                if self.focus_zone == "satchel":
                    self.focus_zone = "pack"
                if taken > 0:
                    self.set_status(
                        f"Picked up {taken} item{'s' if taken != 1 else ''} — floor pile cleared.",
                        EMERALD_OK,
                        2.6,
                    )
                    return (True, ["sfx:equip_gear"])
                self.set_status("No items left on the floor.", TEXT_MUTED)
                return (True, [])
            if taken > 0:
                self.set_status(f"Collected {taken} item{'s' if taken != 1 else ''}; pack full for remaining spoils.", TEXT_GOLD)
                return (True, ["sfx:equip_gear"])
            self.set_status("Your 10×4 pack has no space for the remaining spoils.", BLOOD_BRIGHT)
            return (True, [])
        return (True, [])

    # -----------------------------------------------------------------------
    # Rendering (Ornate Grimdark Frames, Painted Icons, Highlights & Tooltips)
    # -----------------------------------------------------------------------

    def draw(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render the active Diablo 1 / Fate inventory overlay cleanly inside `viewport`."""
        if not self.is_open or engine.player is None:
            return
        self._compute_layout(viewport, engine)
        p = engine.player
        pr = self.panel_rect

        # Smooth optical edge-darkened dim vignette behind the ornate blackened-iron frame
        draw_modal_backdrop(surface, viewport, alpha=176)

        draw_ornate_medieval_frame(
            surface,
            pr,
            bg=(17, 14, 20),
            alpha=246,
            border_gold=BORDER_GOLD,
            rim=16,
            lighting_mood="candle",
        )

        # Header title + live stat badges (responsively fitted so 1024x700 never overlaps)
        titles = {
            "gear": "WARGEAR & PACK",
            "stash": "FIELDENBERG IRON COFFER",
            "satchel": "FLOOR LOOT",
        }
        title_str = titles.get(self.mode or "gear", "PACK")
        stats_line = f"AC {p.armor_class}   •   Stealth {p.stealth}   •   Gold {p.gold:,} GP"
        title_font = self.fonts.heading
        stats_font = self.fonts.small_bold
        avail_hdr_w = max(200, pr.width - 138)
        if title_font.size(title_str)[0] + stats_font.size(stats_line)[0] + 16 > avail_hdr_w:
            title_font = self.fonts.body_bold
            if title_font.size(title_str)[0] + stats_font.size(stats_line)[0] + 14 > avail_hdr_w:
                stats_line = f"AC {p.armor_class} • Stl {p.stealth} • {p.gold:,} GP"
                stats_font = self.fonts.micro
        title_y = pr.y + (12 if title_font is self.fonts.heading else 15)
        draw_text_shadow(surface, title_font, title_str, TEXT_GOLD, (pr.x + 20, title_y))
        st_surf = stats_font.render(stats_line, True, TEXT_BONE)
        surface.blit(st_surf, (pr.right - 114 - st_surf.get_width(), pr.y + 16))
        pygame.draw.line(surface, (68, 56, 46), (pr.x + 16, pr.y + 46), (pr.right - 16, pr.y + 46), 1)

        eff_pos = self._effective_pointer_pos(engine, mouse_pos)

        # Render mode-specific interior (effective pointer drives live footprint previews & slot hover!)
        if self.mode == "gear":
            self._draw_paper_doll(surface, engine, eff_pos)
            self._draw_quick_belt(surface, engine, eff_pos)
            self._draw_spatial_grid(
                surface,
                self.pack_grid_rect,
                self.pack_cell_px,
                p.pack_grid,
                "10×4 ADVENTURER'S PACK",
                eff_pos,
            )
            self._draw_drop_zone(surface, eff_pos)
        elif self.mode == "stash":
            self._draw_spatial_grid(
                surface,
                self.stash_grid_rect,
                self.stash_cell_px,
                p.stash_grid,
                f"IRON COFFER ({p.stash_grid.cols}×{p.stash_grid.rows})",
                eff_pos,
            )
            self._draw_compact_wargear_strip(surface, engine, eff_pos)
            self._draw_spatial_grid(
                surface,
                self.pack_grid_rect,
                self.pack_cell_px,
                p.pack_grid,
                "10×4 PACK",
                eff_pos,
            )
            self._draw_quick_belt(surface, engine, eff_pos, compact=True)
        elif self.mode == "satchel":
            # Crisp instruction ribbon reflecting unified Wargear + Pack + Satchel controls
            banner_r = pygame.Rect(pr.x + 18, pr.y + 50, pr.width - 36, 22)
            pygame.draw.rect(surface, (30, 24, 18), banner_r, border_radius=4)
            pygame.draw.rect(surface, (112, 88, 48), banner_r, 1, border_radius=4)
            b_txt = "L-Click / Drag: Floor <-> Pack <-> Wargear   •   R-Click Pack: Equip/Drink   •   R-Click Floor: Take"
            if self.fonts.micro.size(b_txt)[0] > banner_r.width - 12:
                b_txt = "Click/Drag: Floor <-> Pack <-> Wargear • R-Click Pack: Equip • R-Click Floor: Take"
            if self.fonts.micro.size(b_txt)[0] > banner_r.width - 12:
                b_txt = "Click/Drag: Move • R-Click Pack: Equip • R-Click Floor: Take"
            b_surf = self.fonts.micro.render(b_txt, True, (246, 218, 146))
            surface.blit(b_surf, (banner_r.centerx - b_surf.get_width() // 2, banner_r.centery - b_surf.get_height() // 2))

            self._draw_satchel_tray(surface, engine, eff_pos)
            self._draw_compact_wargear_strip(surface, engine, eff_pos)
            self._draw_spatial_grid(
                surface,
                self.pack_grid_rect,
                self.pack_cell_px,
                p.pack_grid,
                "10×4 PACK",
                eff_pos,
            )
            self._draw_quick_belt(surface, engine, eff_pos, compact=True)
            self._draw_drop_zone(surface, eff_pos, label="Drop on Floor")

        # Action buttons (Close, Tidy Pack, Tidy Stash, Take All)
        for idx, btn in enumerate(self.buttons):
            is_foc = (self.kb_focus_active and self.focus_zone == "buttons" and idx == self.btn_idx)
            draw_button(surface, btn, self.fonts, eff_pos, focused=is_foc)

        # Crisp gold focus reticle when navigating non-button panes via keyboard or Steam Deck / gamepad
        if self.kb_focus_active and self.focus_zone != "buttons":
            fr = self._focused_target_rect(engine)
            if fr is not None:
                pygame.draw.rect(surface, TEXT_GOLD, fr.inflate(4, 4), 2, border_radius=4)
                pygame.draw.rect(surface, (255, 244, 198), fr.inflate(2, 2), 1, border_radius=3)

        # Footer status / controls hint
        foot_y = pr.bottom - 26
        max_foot_w = max(180, pr.width - 40)
        if self.status_banner:
            st_txt = self.status_banner
            while len(st_txt) > 8 and self.fonts.small_bold.size(st_txt)[0] > max_foot_w:
                st_txt = st_txt[:-2].rstrip() + "…"
            msg_s = self.fonts.small_bold.render(st_txt, True, self.status_color)
            surface.blit(msg_s, (pr.x + 20, foot_y))
        else:
            in_dungeon_now = bool(engine.player is not None and not engine.player.in_town and engine.floor is not None)
            default_hint = {
                "gear": (
                    "Drag outside / Shift+Click: Drop on Floor • R-Click: Equip/Drink • [X]: Swap • Esc/I: Close"
                    if in_dungeon_now
                    else "Arrows/Tab + Enter (Move/Swap) • Space/R-Click (Equip/Drink) • [X]: Swap Weapon • Esc/I: Close"
                ),
                "stash": "Drag: Coffer <-> Wargear <-> Pack • Shift/R-Click: Quick Transfer • [X]: Swap • Esc: Close",
                "satchel": "Drag: Floor <-> Wargear <-> Pack • Shift+Click Pack: Drop • [X]: Swap • Floor drops vanish on quit",
            }.get(self.mode or "gear", "")
            if self.fonts.micro.size(default_hint)[0] > max_foot_w:
                default_hint = {
                    "gear": (
                        "Drag outside / Shift+Click: Drop • R-Click: Equip • [X] Swap • Esc/I: Close"
                        if in_dungeon_now
                        else "Click/Drag: Move • R-Click: Equip/Drink • [X] Swap • Esc/I: Close"
                    ),
                    "stash": "Drag: Coffer/Wargear/Pack • Shift/R-Click: Transfer • [X] Swap • Esc: Close",
                    "satchel": "Drag: Floor/Wargear/Pack • Shift+Click: Drop • [X] Swap • Lost on quit",
                }.get(self.mode or "gear", default_hint)
            hint_s = self.fonts.micro.render(default_hint, True, TEXT_MUTED)
            surface.blit(hint_s, (pr.x + 20, foot_y + 2))

        # Floating cursor-held item (follows either mouse or spatial keyboard/gamepad cursor!)
        if self.held is not None:
            self._draw_held_cursor_item(surface, eff_pos, engine=engine)
        else:
            # Rich Diablo hover tooltip (always clamped cleanly inside screen)
            h_item, h_src, h_hint = self._hovered_item_info(engine, eff_pos)
            if h_item is not None:
                self._draw_item_tooltip(surface, engine, h_item, h_src, h_hint, eff_pos)
            elif (
                (self.drop_zone_rect is not None and self.drop_zone_rect.collidepoint(eff_pos))
                or (
                    self.mode == "satchel"
                    and self.satchel_header_rect is not None
                    and self.satchel_header_rect.collidepoint(eff_pos)
                )
            ):
                self._draw_satchel_tooltip(surface, eff_pos)

    def _get_paperdoll_alcove(self, width: int, height: int) -> pygame.Surface:
        """Build and cache a recessed torchlit obsidian-stone niche behind the Gear Paper-Doll hero preview."""
        import math

        w, h = max(24, int(width)), max(24, int(height))
        cache: dict[tuple[int, int], pygame.Surface] = getattr(self, "_alcove_cache", None)
        if cache is None:
            cache = {}
            self._alcove_cache = cache
        cached = cache.get((w, h))
        if cached is not None:
            return cached
        if len(cache) > 12:
            cache.clear()

        mw, mh = 56, 72
        master = pygame.Surface((mw, mh), pygame.SRCALPHA)
        px_arr = pygame.PixelArray(master)
        inv_w = 1.0 / max(1, mw - 1)
        inv_h = 1.0 / max(1, mh - 1)
        for y in range(mh):
            ny = y * inv_h
            for x in range(mw):
                nx = x * inv_w
                # Warm overhead torchlight spotlight centering on the armored hero silhouette
                dx = (nx - 0.50) / 0.58
                dy = (ny - 0.34) / 0.62
                d2 = dx * dx + dy * dy
                spot = 0.0
                if d2 < 1.0:
                    d = math.sqrt(d2)
                    spot = ((0.5 + 0.5 * math.cos(math.pi * d)) ** 1.35) * (1.0 / (1.0 + 1.5 * d2))
                # Subtle warm stone hearth bounce near the floor plane
                fy = (ny - 0.78) / 0.24
                fx = (nx - 0.50) / 0.48
                f2 = fx * fx + fy * fy
                floor_glow = 0.0
                if f2 < 1.0:
                    floor_glow = ((0.5 + 0.5 * math.cos(math.pi * math.sqrt(f2))) ** 1.5) * 0.45
                r = min(255, int(round(11 + 42 * spot + 18 * floor_glow)))
                g = min(255, int(round(9 + 28 * spot + 11 * floor_glow)))
                b = min(255, int(round(14 + 14 * spot + 6 * floor_glow)))
                px_arr[x, y] = (r, g, b, 255)
        del px_arr
        surf = pygame.transform.smoothscale(master, (w, h))
        # Subtle recessed inner vignette along the alcove walls
        for i in range(6):
            va = int(round(42 * ((1.0 - i / 6.0) ** 1.5)))
            pygame.draw.rect(surf, (4, 3, 6, va), pygame.Rect(i, i, w - 2 * i, h - 2 * i), 1)
        cache[(w, h)] = surf
        return surf

    def _get_alcove_shadow(self, width: int, height: int) -> pygame.Surface:
        """Build and cache a continuous feathered elliptical ground contact shadow for the Paper-Doll hero."""
        import math

        w, h = max(16, int(width)), max(8, int(height))
        cache: dict[tuple[int, int], pygame.Surface] = getattr(self, "_alcove_shadow_cache", None)
        if cache is None:
            cache = {}
            self._alcove_shadow_cache = cache
        cached = cache.get((w, h))
        if cached is not None:
            return cached
        if len(cache) > 12:
            cache.clear()

        mw, mh = 56, 20
        master = pygame.Surface((mw, mh), pygame.SRCALPHA)
        hx = (mw - 1) * 0.5
        hy = (mh - 1) * 0.5
        px_arr = pygame.PixelArray(master)
        for y in range(mh):
            dy = (y - hy) / hy
            dy2 = dy * dy
            for x in range(mw):
                dx = (x - hx) / hx
                d2 = dx * dx + dy2
                if d2 >= 1.0:
                    continue
                fall = (0.5 + 0.5 * math.cos(math.pi * math.sqrt(d2))) ** 1.45
                a = max(0, min(255, int(round(178.0 * fall))))
                if a > 0:
                    px_arr[x, y] = (4, 3, 7, a)
        del px_arr
        surf = pygame.transform.smoothscale(master, (w, h))
        cache[(w, h)] = surf
        return surf

    def _draw_paper_doll(
        self,
        surface: pygame.Surface,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render the 7 visual Paper-Doll gear slots with subtle hero crest & live highlight."""
        assert engine.player is not None
        p = engine.player

        # Subtle recessed gothic backdrop behind the hero paper-doll cluster
        slots = list(self.equip_slot_rects.values())
        if slots:
            bx0 = min(r.x for r in slots) - 14
            by0 = min(r.y for r in slots) - 8
            bx1 = max(r.right for r in slots) + 14
            by1 = max(r.bottom for r in slots) + 8
            chamber = pygame.Rect(bx0, by0, bx1 - bx0, by1 - by0)
            pygame.draw.rect(surface, (13, 11, 16), chamber, border_radius=6)
            pygame.draw.rect(surface, (58, 49, 42), chamber, 1, border_radius=6)

            # Live high-res 3D hero sprite preview inside the torchlit recessed iron-and-stone alcove
            alcove_r = self.alcove_rect
            if alcove_r is not None and alcove_r.width >= 96:
                alcove_surf = self._get_paperdoll_alcove(alcove_r.width, alcove_r.height)
                surface.blit(alcove_surf, alcove_r.topleft)
                # Oil-quenched blackened-iron outer rim + recessed inner seam
                pygame.draw.rect(surface, (66, 58, 50), alcove_r, 1, border_radius=6)
                pygame.draw.rect(
                    surface,
                    (28, 24, 30),
                    alcove_r.inflate(-2, -2),
                    1,
                    border_radius=5,
                )

                # Live subtle chest-breathing + 8-way turntable facing backed by 256x256 sprites
                cur_dir = self.preview_direction
                t_sec = self._anim_time if self._anim_time > 0.0 else (pygame.time.get_ticks() / 1000.0)
                idle_f = (int(t_sec * 2.1) % 6) + 1
                preview_sz = max(96, min(214, alcove_r.width - 8, alcove_r.height - 26))
                hero_spr = self.assets.get_player_sprite(
                    p,
                    size=preview_sz,
                    direction=cur_dir,
                    idle_frame=idle_f,
                )
                hx = alcove_r.centerx - hero_spr.get_width() // 2
                hy = alcove_r.y + max(2, (alcove_r.height - 26 - hero_spr.get_height()) // 2)

                # Continuous feathered ground contact shadow directly beneath the hero's boots
                sh_surf = self._get_alcove_shadow(
                    max(42, int(preview_sz * 0.64)),
                    max(13, int(preview_sz * 0.16)),
                )
                surface.blit(
                    sh_surf,
                    (
                        alcove_r.centerx - sh_surf.get_width() // 2,
                        hy + int(hero_spr.get_height() * 0.91) - sh_surf.get_height() // 2,
                    ),
                )
                surface.blit(hero_spr, (hx, hy))

                # Subtle compass-angle pill tucked in top-right corner of the alcove
                dir_lbl = PREVIEW_DIR_LABELS.get(cur_dir, cur_dir.upper())
                dir_s = self.fonts.micro.render(dir_lbl, True, (164, 152, 134))
                pill_w = dir_s.get_width() + 10
                pill_h = dir_s.get_height() + 4
                pill_r = pygame.Rect(alcove_r.right - pill_w - 6, alcove_r.y + 6, pill_w, pill_h)
                pill_bg = pygame.Surface((pill_w, pill_h), pygame.SRCALPHA)
                pygame.draw.rect(pill_bg, (10, 9, 14, 185), (0, 0, pill_w, pill_h), border_radius=4)
                pygame.draw.rect(pill_bg, (64, 56, 48, 210), (0, 0, pill_w, pill_h), 1, border_radius=4)
                surface.blit(pill_bg, pill_r.topleft)
                surface.blit(dir_s, (pill_r.x + 5, pill_r.y + 2))

                # Bottom turntable bar: `<` spin button  |  Hero Name (Lv N)  |  `>` spin button
                for s_rect, is_left in ((self.spin_left_rect, True), (self.spin_right_rect, False)):
                    if s_rect is None:
                        continue
                    s_hov = s_rect.collidepoint(mouse_pos)
                    btn_fill = (44, 38, 34) if s_hov else (24, 21, 27)
                    btn_rim = TEXT_GOLD if s_hov else (82, 72, 62)
                    tri_col = (242, 224, 184) if s_hov else (178, 164, 142)
                    pygame.draw.rect(surface, btn_fill, s_rect, border_radius=4)
                    pygame.draw.rect(surface, btn_rim, s_rect, 1, border_radius=4)
                    mx, my = s_rect.centerx, s_rect.centery
                    if is_left:
                        pts = [(mx - 4, my), (mx + 3, my - 5), (mx + 3, my + 5)]
                    else:
                        pts = [(mx + 4, my), (mx - 3, my - 5), (mx - 3, my + 5)]
                    pygame.draw.polygon(surface, tri_col, pts)

                # Fit hero nameplate cleanly between the two spin buttons
                max_name_w = max(48, alcove_r.width - 72)
                name_txt = f"{p.name} (Lv {p.level})"
                name_s = self.fonts.small_bold.render(name_txt, True, TEXT_GOLD)
                if name_s.get_width() > max_name_w:
                    name_s = self.fonts.micro.render(name_txt, True, TEXT_GOLD)
                name_y = (
                    self.spin_left_rect.centery - name_s.get_height() // 2
                    if self.spin_left_rect is not None
                    else alcove_r.bottom - 22
                )
                surface.blit(name_s, (alcove_r.centerx - name_s.get_width() // 2, name_y))

        render_slots: list[tuple[str, str, Item | None]] = [
            (skey, label, get_equipped_for_slot(p, skey)) for skey, _attr, _itype, label, _ph in EQUIP_SLOTS
        ]
        if "swap_weapon" in self.equip_slot_rects:
            render_slots.append(("swap_weapon", "Swap", p.swap_weapon))

        for skey, label, item in render_slots:
            rect = self.equip_slot_rects.get(skey)
            if rect is None:
                continue
            empty = (item is None) or is_placeholder_item(item)
            hovered = rect.collidepoint(mouse_pos)

            # Determine border color (drag-target highlight overrides normal rarity border!)
            border_col = (74, 65, 56)
            fill_col = (19, 17, 23) if skey == "swap_weapon" else (22, 19, 25)
            if self.held is not None:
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
                border_col = RARITY_COLORS[tier][0]
                if hovered:
                    border_col = TEXT_GOLD

            pygame.draw.rect(surface, fill_col, rect, border_radius=4)
            if not empty and item is not None:
                tier = item_rarity_tier(item)
                tint = pygame.Surface((rect.width - 2, rect.height - 2), pygame.SRCALPHA)
                tint.fill(RARITY_FILLS[tier])
                surface.blit(tint, (rect.x + 1, rect.y + 1))

            pygame.draw.rect(surface, border_col, rect, 2 if hovered or not empty else 1, border_radius=4)

            short_slot_lbl = {"ring_of_reg": "Regen", "ring_of_prot": "Prot", "swap_weapon": "Swap"}.get(skey, label)
            is_slung_shield = (skey == "shield" and p.shield_stowed_by_two_hand)
            if empty or item is None:
                lbl_s = self.fonts.micro.render(short_slot_lbl.upper(), True, (96, 88, 80))
                surface.blit(lbl_s, (rect.centerx - lbl_s.get_width() // 2, rect.centery - lbl_s.get_height() // 2))
            else:
                icon = self.assets.get_item_icon(item, rect.width - 10, rect.height - 18)
                if icon is not None:
                    if is_slung_shield:
                        icon = icon.copy()
                        icon.set_alpha(105)
                    ix = rect.centerx - icon.get_width() // 2
                    iy = rect.y + 4 + max(0, (rect.height - 18 - icon.get_height()) // 2)
                    surface.blit(icon, (ix, iy))
                # Tiny condition indicator strip at bottom of worn slot when damaged
                if item.is_repairable and item.durability_ratio < 0.75:
                    bar_w = rect.width - 12
                    bar_x = rect.x + 6
                    bar_y = rect.bottom - 7
                    pygame.draw.rect(surface, (14, 12, 14), (bar_x, bar_y, bar_w, 4))
                    bcol = BLOOD_BRIGHT if item.durability_ratio <= 0.15 else (232, 168, 66)
                    pygame.draw.rect(surface, bcol, (bar_x, bar_y, max(2, int(bar_w * item.durability_ratio)), 4))
                # Subtle slot caption tag (or crisp 'Slung (2H)' reminder when 2H weapon stows shield!)
                cap_txt = "Slung (2H)" if is_slung_shield else short_slot_lbl
                cap_col = (224, 178, 108) if is_slung_shield else (152, 142, 128)
                cap = self.fonts.micro.render(cap_txt, True, cap_col)
                surface.blit(cap, (rect.centerx - cap.get_width() // 2, rect.bottom - cap.get_height() - 2))

    def _draw_compact_wargear_strip(
        self,
        surface: pygame.Surface,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render the compact 8-slot Equipped Wargear bar directly above the 10x4 Pack in Stash & Satchel modes."""
        assert engine.player is not None
        p = engine.player
        if not self.equip_slot_rects:
            return
        rects = [self.equip_slot_rects[k] for k, _ in self._COMPACT_WARGEAR_ORDER if k in self.equip_slot_rects]
        if not rects:
            return
        first_r = rects[0]
        last_r = rects[-1]
        hdr_l = self.fonts.micro.render("EQUIPPED WARGEAR", True, TEXT_GOLD)
        surface.blit(hdr_l, (first_r.x, first_r.y - 16))
        hdr_r = self.fonts.micro.render("Drag: Equip/Swap  •  [X] Swap", True, TEXT_MUTED)
        if last_r.right - hdr_r.get_width() > first_r.x + hdr_l.get_width() + 8:
            surface.blit(hdr_r, (last_r.right - hdr_r.get_width(), first_r.y - 16))

        for skey, short_lbl in self._COMPACT_WARGEAR_ORDER:
            rect = self.equip_slot_rects.get(skey)
            if rect is None:
                continue
            item = p.swap_weapon if skey == "swap_weapon" else get_equipped_for_slot(p, skey)
            empty = (item is None) or is_placeholder_item(item)
            hovered = rect.collidepoint(mouse_pos)
            is_slung = (skey == "shield" and p.shield_stowed_by_two_hand)

            border_col = (74, 65, 56)
            fill_col = (19, 17, 23) if skey == "swap_weapon" else (22, 19, 25)
            if self.held is not None:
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

            pygame.draw.rect(surface, fill_col, rect, border_radius=4)
            if not empty and item is not None:
                tier = item_rarity_tier(item)
                tint = pygame.Surface((rect.width - 2, rect.height - 2), pygame.SRCALPHA)
                tint.fill(RARITY_FILLS[tier])
                surface.blit(tint, (rect.x + 1, rect.y + 1))
            pygame.draw.rect(surface, border_col, rect, 2 if hovered or not empty else 1, border_radius=4)

            if empty or item is None:
                lbl_s = self.fonts.micro.render(short_lbl, True, (96, 88, 80))
                surface.blit(lbl_s, (rect.centerx - lbl_s.get_width() // 2, rect.centery - lbl_s.get_height() // 2))
            else:
                has_bar = item.is_repairable and item.durability_ratio < 0.99
                cap_txt = "2H" if is_slung else short_lbl
                cap_col = (224, 178, 108) if is_slung else (164, 154, 138)
                cap = self.fonts.micro.render(cap_txt, True, cap_col)
                cap_y = rect.bottom - cap.get_height() - 1
                bar_y = cap_y - 3
                icon_bottom = (bar_y - 2) if has_bar else (cap_y - 1)
                icon_h_avail = max(10, icon_bottom - (rect.y + 2))
                icon = self.assets.get_item_icon(item, max(12, rect.width - 8), icon_h_avail)
                if icon is not None:
                    if is_slung:
                        icon = icon.copy()
                        icon.set_alpha(105)
                    surface.blit(
                        icon,
                        (rect.centerx - icon.get_width() // 2, rect.y + 2 + max(0, (icon_h_avail - icon.get_height()) // 2)),
                    )
                if has_bar:
                    bar_w = max(12, rect.width - 8)
                    bar_x = rect.x + (rect.width - bar_w) // 2
                    pygame.draw.rect(surface, (14, 12, 14), (bar_x, bar_y, bar_w, 2))
                    bcol = BLOOD_BRIGHT if item.durability_ratio <= 0.25 else ((232, 168, 66) if item.durability_ratio < 0.75 else EMERALD_OK)
                    pygame.draw.rect(surface, bcol, (bar_x, bar_y, max(2, int(bar_w * item.durability_ratio)), 2))
                surface.blit(cap, (rect.centerx - cap.get_width() // 2, cap_y))

    def _draw_quick_belt(
        self,
        surface: pygame.Surface,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
        *,
        compact: bool = False,
    ) -> None:
        """Render the interactive 6-slot Diablo Quick Belt ([1]-[6]) with drag & swap highlights."""
        assert engine.player is not None
        p = engine.player
        if not self.belt_slot_rects:
            return
        slots = ensure_belt_slots_len(p)
        first_r = self.belt_slot_rects.get(0) or next(iter(self.belt_slot_rects.values()))
        hdr_txt = "QUICK BELT [1]–[6]  (DRAG / SHIFT+CLICK FROM PACK)" if not compact else "QUICK BELT [1]–[6]"
        hdr = self.fonts.micro.render(hdr_txt, True, TEXT_GOLD)
        surface.blit(hdr, (first_r.x, first_r.y - 16))

        for b_idx in range(BELT_SLOT_COUNT):
            rect = self.belt_slot_rects.get(b_idx)
            if rect is None:
                continue
            item = slots[b_idx] if b_idx < len(slots) else None
            hovered = rect.collidepoint(mouse_pos)
            border_col = BORDER_GOLD if hovered else ((122, 102, 72) if item is not None else (76, 66, 56))
            if self.held is not None:
                if is_consumable_item(self.held.item):
                    border_col = TEXT_GOLD if (hovered and item is not None) else (EMERALD_OK if item is None else (188, 156, 76))
                elif hovered:
                    border_col = BLOOD_BRIGHT

            pygame.draw.rect(surface, (22, 18, 25), rect, border_radius=4)
            if item is not None:
                tier = item_rarity_tier(item)
                tint = pygame.Surface((max(1, rect.width - 2), max(1, rect.height - 2)), pygame.SRCALPHA)
                tint.fill(RARITY_FILLS.get(tier, RARITY_FILLS["consumable"]))
                surface.blit(tint, (rect.x + 1, rect.y + 1))
            pygame.draw.rect(surface, border_col, rect, 2 if (hovered or self.held is not None and is_consumable_item(self.held.item)) else 1, border_radius=4)

            # Hotkey number pip [1]..[6] in top-left corner
            pip_col = TEXT_GOLD if item is not None else TEXT_MUTED
            pip_s = self.fonts.micro.render(str(b_idx + 1), True, pip_col)
            surface.blit(pip_s, (rect.x + 4, rect.y + 2))

            if item is not None:
                ic_h = max(16, rect.height - (16 if rect.height >= 48 else 10))
                ic_w = max(16, rect.width - 14)
                icon = self.assets.get_item_icon(item, ic_w, ic_h)
                if icon is not None:
                    ix = rect.centerx - icon.get_width() // 2 + 2
                    iy = rect.y + (rect.height - icon.get_height()) // 2 - (3 if rect.height >= 48 else 0)
                    surface.blit(icon, (ix, iy))
                if rect.height >= 48:
                    attr = BELT_ATTR_BY_ITEM_ID.get(item.id) or BELT_ATTR_BY_ITEM_TYPE.get(item.item_type) or ""
                    short_tag = BELT_SHORT_TAG_BY_ATTR.get(attr, "")
                    if short_tag:
                        tg_s = self.fonts.micro.render(short_tag, True, TEXT_SOFT)
                        surface.blit(tg_s, (rect.centerx - tg_s.get_width() // 2, rect.bottom - tg_s.get_height() - 1))

    def _draw_spatial_grid(
        self,
        surface: pygame.Surface,
        grid_rect: pygame.Rect,
        cell_px: int,
        grid: Any,
        title: str,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render a Diablo 1 recessed cell grid (`10x4` Pack or `10x8` Iron Stash) with drag-target preview."""
        # Section header with live cell occupancy
        hdr_txt = f"{title}   ({grid.used_cells()}/{grid.total_cells()} cells)"
        hdr_s = self.fonts.micro.render(hdr_txt, True, TEXT_GOLD)
        surface.blit(hdr_s, (grid_rect.x, grid_rect.y - 17))

        # Recessed obsidian frame + individual cell wells
        pygame.draw.rect(surface, (14, 12, 16), grid_rect.inflate(4, 4), border_radius=4)
        for gy in range(grid.rows):
            for gx in range(grid.cols):
                cr = pygame.Rect(grid_rect.x + gx * cell_px, grid_rect.y + gy * cell_px, cell_px, cell_px)
                pygame.draw.rect(surface, (23, 20, 24), cr)
                pygame.draw.rect(surface, (46, 40, 38), cr, 1)

        # Draw each placed item across its exact `gw x gh` footprint
        for entry in grid.entries:
            ir = pygame.Rect(
                grid_rect.x + entry.gx * cell_px + 2,
                grid_rect.y + entry.gy * cell_px + 2,
                entry.gw * cell_px - 4,
                entry.gh * cell_px - 4,
            )
            tier = item_rarity_tier(entry.item)
            hovered = (self.held is None) and ir.collidepoint(mouse_pos)
            tint = pygame.Surface((ir.width, ir.height), pygame.SRCALPHA)
            tint.fill(RARITY_FILLS[tier])
            surface.blit(tint, ir.topleft)
            border_col = TEXT_GOLD if hovered else RARITY_COLORS[tier][0]
            pygame.draw.rect(surface, border_col, ir, 2 if hovered else 1, border_radius=3)

            icon = self.assets.get_item_icon(entry.item, ir.width - 4, ir.height - 4)
            if icon is not None:
                ix = ir.centerx - icon.get_width() // 2
                iy = ir.centery - icon.get_height() // 2
                surface.blit(icon, (ix, iy))

            # Subtle enchant badge (`+1`..`+5`) in top-left corner for instant glanceability
            for tag in ("+5", "+4", "+3", "+2", "+1"):
                if tag in entry.item.name:
                    ts = self.fonts.micro.render(tag, True, RARITY_COLORS[tier][1])
                    surface.blit(ts, (ir.x + 3, ir.y + 1))
                    break

            # In Floor Loot mode, hovering any Pack item shows an obvious "<- Floor" click tag
            if hovered and self.mode == "satchel" and grid_rect == self.pack_grid_rect:
                badge_txt = "<- Floor" if ir.width >= 66 else "<-"
                bs = self.fonts.micro.render(badge_txt, True, (255, 234, 168))
                br = pygame.Rect(
                    ir.centerx - (bs.get_width() + 8) // 2,
                    ir.bottom - bs.get_height() - 4,
                    bs.get_width() + 8,
                    bs.get_height() + 2,
                )
                pygame.draw.rect(surface, (28, 20, 14), br, border_radius=3)
                pygame.draw.rect(surface, TEXT_GOLD, br, 1, border_radius=3)
                surface.blit(bs, (br.x + 4, br.y + 1))

        # Live Diablo drag-and-drop footprint highlight (green = valid, gold = single-item swap, red = blocked!)
        if self.held is not None and grid_rect.collidepoint(mouse_pos):
            cell = self._grid_cell_for_pos(grid_rect, cell_px, grid.cols, grid.rows, mouse_pos, item=self.held.item)
            if cell is not None:
                gw, gh = item_grid_size(self.held.item)
                hits = grid.overlapping(self.held.item, cell[0], cell[1])
                if hits is not None and len(hits) == 0:
                    hi_fill, hi_edge = (52, 206, 112, 86), EMERALD_OK
                elif hits is not None and len(hits) == 1:
                    hi_fill, hi_edge = (232, 186, 68, 92), TEXT_GOLD
                else:
                    hi_fill, hi_edge = (224, 58, 66, 98), BLOOD_BRIGHT
                hr = pygame.Rect(
                    grid_rect.x + cell[0] * cell_px + 1,
                    grid_rect.y + cell[1] * cell_px + 1,
                    gw * cell_px - 2,
                    gh * cell_px - 2,
                )
                ov = pygame.Surface((hr.width, hr.height), pygame.SRCALPHA)
                ov.fill(hi_fill)
                surface.blit(ov, hr.topleft)
                pygame.draw.rect(surface, hi_edge, hr, 2, border_radius=3)

        pygame.draw.rect(surface, BORDER_GOLD, grid_rect.inflate(4, 4), 1, border_radius=4)

    def _draw_drop_zone(
        self,
        surface: pygame.Surface,
        mouse_pos: tuple[int, int],
        *,
        label: str = "Drop to Floor",
    ) -> None:
        if self.drop_zone_rect is None:
            return
        r = self.drop_zone_rect
        hovered = r.collidepoint(mouse_pos)
        active = self.held is not None
        bg = (46, 32, 24) if (active and hovered) else ((28, 22, 22) if active else (20, 17, 21))
        edge = TEXT_GOLD if (active and hovered) else (BORDER_GOLD if active else (68, 58, 52))
        pygame.draw.rect(surface, bg, r, border_radius=5)
        pygame.draw.rect(surface, edge, r, 2 if (active and hovered) else 1, border_radius=5)

        if r.height >= 72:
            t1 = self.fonts.small_bold.render(label, True, TEXT_GOLD if active else TEXT_MUTED)
            surface.blit(t1, (r.centerx - t1.get_width() // 2, r.centery - 16))
            t2 = self.fonts.micro.render("(Vanishes on quit)", True, TEXT_MUTED)
            surface.blit(t2, (r.centerx - t2.get_width() // 2, r.centery + 6))
        else:
            t1 = self.fonts.small_bold.render(label, True, TEXT_GOLD if active else TEXT_MUTED)
            surface.blit(t1, (r.centerx - t1.get_width() // 2, r.centery - t1.get_height() // 2))

    def _draw_satchel_tray(
        self,
        surface: pygame.Surface,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render the left-hand Floor Loot pane with Pack-sized item tiles, auto-shrink, and scrolling (no satchel art)."""
        pr = self.panel_rect
        tray_rect = self.satchel_tray_rect or pygame.Rect(pr.x + 18, pr.y + 78, max(268, min(334, int(pr.width * 0.37))), pr.height - 114)
        dragging = self.held is not None
        drag_over = dragging and tray_rect.collidepoint(mouse_pos)
        tray_bg = (34, 26, 18) if drag_over else ((20, 17, 22) if dragging else (14, 12, 17))
        tray_edge = TEXT_GOLD if drag_over else (BORDER_GOLD if dragging else BORDER_IRON)
        pygame.draw.rect(surface, tray_bg, tray_rect, border_radius=5)
        pygame.draw.rect(surface, tray_edge, tray_rect, 2 if dragging else 1, border_radius=5)

        # Clean satchel-free header
        self.satchel_header_rect = pygame.Rect(tray_rect.x + 2, tray_rect.y + 2, tray_rect.width - 4, 42)
        items = self._active_satchel_items(engine)
        t_lbl = self.fonts.small_bold.render(f"Floor Loot ({len(items)})", True, TEXT_GOLD)
        surface.blit(t_lbl, (tray_rect.x + 12, tray_rect.y + 7))
        sub_txt = (
            "Click / Drag -> Pack  •  Wheel: Scroll"
            if self._floor_loot_max_scroll > 0
            else "Click / Drag -> Pack  •  Vanishes on quit"
        )
        sub = self.fonts.micro.render(sub_txt, True, (220, 152, 102))
        if sub.get_width() > tray_rect.width - 22:
            sub = self.fonts.micro.render("Click -> Pack  •  Lost on quit", True, (220, 152, 102))
        surface.blit(sub, (tray_rect.x + 12, tray_rect.y + 25))
        pygame.draw.line(
            surface,
            (58, 48, 42),
            (tray_rect.x + 8, tray_rect.y + 42),
            (tray_rect.right - 8, tray_rect.y + 42),
            1,
        )

        if not items:
            empty_s = self.fonts.small_bold.render("Nothing left on the floor.", True, TEXT_SOFT)
            surface.blit(empty_s, (tray_rect.centerx - empty_s.get_width() // 2, tray_rect.centery - 26))
            hint_lines = wrap_text(
                "Click or drag Pack items here to drop, or press Esc / Close when done.",
                self.fonts.micro,
                tray_rect.width - 28,
            )
            hy = tray_rect.centery - 2
            for hln in hint_lines:
                hs = self.fonts.micro.render(hln, True, TEXT_MUTED)
                surface.blit(hs, (tray_rect.centerx - hs.get_width() // 2, hy))
                hy += 16
        else:
            clip_rect = self._floor_loot_clip_rect or pygame.Rect(
                tray_rect.x + 8, tray_rect.y + 46, tray_rect.width - 16, max(40, tray_rect.height - 92)
            )
            prev_clip = surface.get_clip()
            surface.set_clip(clip_rect)

            for idx, rect in self.satchel_item_rects:
                if idx >= len(items):
                    continue
                it = items[idx]
                tier = item_rarity_tier(it)
                hovered = (self.held is None) and rect.collidepoint(mouse_pos) and clip_rect.collidepoint(mouse_pos)
                pygame.draw.rect(surface, (23, 20, 25), rect, border_radius=3)
                tint = pygame.Surface((max(1, rect.width - 2), max(1, rect.height - 2)), pygame.SRCALPHA)
                tint.fill(RARITY_FILLS[tier])
                surface.blit(tint, (rect.x + 1, rect.y + 1))
                pygame.draw.rect(surface, TEXT_GOLD if hovered else RARITY_COLORS[tier][0], rect, 2 if hovered else 1, border_radius=3)

                icon = self.assets.get_item_icon(it, max(16, rect.width - 4), max(16, rect.height - 4))
                if icon is not None:
                    surface.blit(icon, (rect.centerx - icon.get_width() // 2, rect.centery - icon.get_height() // 2))

                # Subtle enchant badge (`+1`..`+5`) in top-left corner matching Pack items
                for tag in ("+5", "+4", "+3", "+2", "+1"):
                    if tag in it.name:
                        ts = self.fonts.micro.render(tag, True, RARITY_COLORS[tier][1])
                        surface.blit(ts, (rect.x + 3, rect.y + 1))
                        break

                # Hover quick-take cue matching Pack's "<- Floor" pill
                if hovered:
                    badge_txt = "Take ->" if rect.width >= 52 else "->"
                    bs = self.fonts.micro.render(badge_txt, True, (220, 255, 228))
                    br = pygame.Rect(
                        rect.centerx - (bs.get_width() + 8) // 2,
                        rect.bottom - bs.get_height() - 3,
                        bs.get_width() + 8,
                        bs.get_height() + 2,
                    )
                    pygame.draw.rect(surface, (20, 44, 28), br, border_radius=3)
                    pygame.draw.rect(surface, EMERALD_OK, br, 1, border_radius=3)
                    surface.blit(bs, (br.x + 4, br.y + 1))

            surface.set_clip(prev_clip)

            # Crisp scrollbar track + thumb when Floor Loot pile exceeds viewport height
            if self._floor_loot_max_scroll > 0 and self._floor_loot_content_h > 0:
                sb_x = clip_rect.right - 6
                sb_track = pygame.Rect(sb_x, clip_rect.y + 2, 5, max(20, clip_rect.height - 4))
                pygame.draw.rect(surface, (30, 26, 34), sb_track, border_radius=2)
                vis_ratio = min(1.0, clip_rect.height / float(max(1, self._floor_loot_content_h)))
                thumb_h = max(20, int(round(sb_track.height * vis_ratio)))
                scroll_frac = self.satchel_scroll / float(max(1, self._floor_loot_max_scroll))
                thumb_y = sb_track.y + int(round((sb_track.height - thumb_h) * scroll_frac))
                pygame.draw.rect(surface, BORDER_GOLD, pygame.Rect(sb_x, thumb_y, 5, thumb_h), border_radius=2)

        # Big unmistakable drop-target banner when dragging an item over the Satchel panel
        if drag_over:
            ov = pygame.Surface((tray_rect.width - 4, tray_rect.height - 4), pygame.SRCALPHA)
            ov.fill((228, 178, 66, 42))
            surface.blit(ov, (tray_rect.x + 2, tray_rect.y + 2))
            pill_txt = "DROP HERE -> FLOOR"
            ps = self.fonts.small_bold.render(pill_txt, True, (255, 238, 180))
            pw = min(tray_rect.width - 20, ps.get_width() + 26)
            pr_pill = pygame.Rect(tray_rect.centerx - pw // 2, tray_rect.bottom - 92, pw, 34)
            pygame.draw.rect(surface, (28, 20, 12), pr_pill, border_radius=5)
            pygame.draw.rect(surface, TEXT_GOLD, pr_pill, 2, border_radius=5)
            surface.blit(ps, (pr_pill.centerx - ps.get_width() // 2, pr_pill.centery - ps.get_height() // 2))

    def _draw_held_cursor_item(
        self,
        surface: pygame.Surface,
        mouse_pos: tuple[int, int],
        *,
        engine: GameEngine | None = None,
    ) -> None:
        """Render the item currently floating under the player's cursor."""
        assert self.held is not None
        gw, gh = item_grid_size(self.held.item)
        cell = self.pack_cell_px
        w, h = gw * cell, gh * cell
        icon = self.assets.get_item_icon(self.held.item, w - 4, h - 4)
        if icon is not None:
            cx = mouse_pos[0] - icon.get_width() // 2
            cy = mouse_pos[1] - icon.get_height() // 2
            surface.blit(icon, (cx, cy))
            bot_y = cy + icon.get_height()
        else:
            r = pygame.Rect(mouse_pos[0] - w // 2, mouse_pos[1] - h // 2, w, h)
            pygame.draw.rect(surface, (60, 50, 40), r, border_radius=4)
            pygame.draw.rect(surface, TEXT_GOLD, r, 2, border_radius=4)
            bot_y = r.bottom

        # Tactile FATE/Diablo cue when dragging an item outside the panel in the dungeon!
        if (
            engine is not None
            and engine.player is not None
            and not engine.player.in_town
            and engine.floor is not None
            and not self.panel_rect.collidepoint(mouse_pos)
        ):
            lbl = self.fonts.micro.render("Drop on Floor", True, TEXT_GOLD)
            pr_d = pygame.Rect(mouse_pos[0] - lbl.get_width() // 2 - 7, bot_y + 4, lbl.get_width() + 14, lbl.get_height() + 6)
            sw, sh = surface.get_size()
            pr_d.clamp_ip(pygame.Rect(6, 6, sw - 12, sh - 12))
            pygame.draw.rect(surface, (20, 16, 12), pr_d, border_radius=4)
            pygame.draw.rect(surface, TEXT_GOLD, pr_d, 1, border_radius=4)
            surface.blit(lbl, (pr_d.x + 7, pr_d.y + 3))

    def _draw_item_tooltip(
        self,
        surface: pygame.Surface,
        engine: GameEngine,
        item: Item,
        source: str,
        action_hint: str,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render a Diablo-style grimdark hover tooltip with rarity color, durability, and stat deltas."""
        assert engine.player is not None
        p = engine.player
        tier = item_rarity_tier(item)
        border_col, title_col = RARITY_COLORS[tier]
        gw, gh = item_grid_size(item)

        lines: list[tuple[str, tuple[int, int, int], pygame.font.Font]] = [
            (item.name, title_col, self.fonts.body_bold),
            (f"{item.item_type}   •   Footprint {gw}×{gh}", TEXT_MUTED, self.fonts.micro),
        ]

        # Core stats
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
            cloak_bits = [f"Stealth +{item.stealth}"]
            if item.ac:
                cloak_bits.append(f"AC +{item.ac}")
            lines.append(("   |   ".join(cloak_bits), TEXT_BONE, self.fonts.small))
        elif item.item_type == "Rings of Regeneration":
            lines.append((f"Regenerates +{item.regenerate} HP per turn", EMERALD_OK, self.fonts.small))
        elif item.item_type == "Rings of Protection":
            lines.append((f"Wards against blows (+{item.protect} Protection)", QUANTUM_BRIGHT, self.fonts.small))

        # Live stat comparison deltas when hovering non-equipped gear (always shown for equippable slots, even when stats match!)
        if source != "equip" and not is_consumable_item(item):
            cmp = compare_item_to_equipped(p, item)
            if cmp.get("slot_key") is not None:
                eq_item = cmp.get("equipped")
                eq_lbl = eq_item.name if eq_item is not None else "Empty"
                deltas = cmp.get("deltas", {})
                if deltas:
                    delta_labels = {
                        "dmg": "DMG",
                        "hit": "To-Hit",
                        "ac": "AC",
                        "stealth": "Stealth",
                        "regen": "Regen",
                        "protect": "Prot",
                    }
                    parts = []
                    overall_good = 0
                    for dk, dv in deltas.items():
                        sign = "+" if dv > 0 else ""
                        parts.append(f"{sign}{dv} {delta_labels.get(dk, dk)}")
                        overall_good += dv
                    d_col = EMERALD_OK if overall_good > 0 else (BLOOD_BRIGHT if overall_good < 0 else TEXT_GOLD)
                    lines.append((f"vs. Equipped ({eq_lbl}):  " + ",  ".join(parts), d_col, self.fonts.small_bold))
                else:
                    lines.append((f"vs. Equipped ({eq_lbl}):  Same stats", TEXT_SOFT, self.fonts.small_bold))

        # Condition / Durability & Value
        if item.is_repairable:
            c_col = EMERALD_OK if item.durability_ratio >= 0.75 else (TEXT_GOLD if item.durability_ratio >= 0.35 else BLOOD_BRIGHT)
            lines.append((f"Condition: {item.condition_label} ({item.durability}/{item.max_durability})", c_col, self.fonts.micro))
        if item.sell_price > 0:
            lines.append((f"Sell Value: {item.sell_price} GP", TEXT_GOLD, self.fonts.micro))
        if action_hint:
            lines.append((action_hint, TEXT_MUTED, self.fonts.micro))

        # Measure and clamp tooltip cleanly within screen bounds
        max_w = max(font.size(txt)[0] for txt, _, font in lines)
        box_w = min(450, max(210, max_w + 26))
        box_h = 18 + sum(font.get_height() + 4 for _, _, font in lines)
        sw, sh = surface.get_size()
        tx = mouse_pos[0] + 18
        ty = mouse_pos[1] + 14
        if tx + box_w > sw - 12:
            tx = max(12, mouse_pos[0] - box_w - 14)
        if ty + box_h > sh - 12:
            ty = max(12, sh - box_h - 12)

        tr = pygame.Rect(tx, ty, box_w, box_h)
        panel = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
        panel.fill((12, 10, 16, 242))
        surface.blit(panel, tr.topleft)
        pygame.draw.rect(surface, border_col, tr, 2, border_radius=5)

        cy = tr.y + 10
        for txt, col, font in lines:
            s = font.render(txt, True, col)
            surface.blit(s, (tr.x + 12, cy))
            cy += font.get_height() + 4

    def _draw_satchel_tooltip(
        self,
        surface: pygame.Surface,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render an explicit, precise, succinct hover tooltip explaining how the Abandoned Satchel works."""
        lines: list[tuple[str, tuple[int, int, int], pygame.font.Font]] = [
            ("Dungeon Floor Drops (RAM-Only)", TEXT_GOLD, self.fonts.body_bold),
            ("Items dropped directly onto the dungeon flagstones at your feet.", TEXT_BONE, self.fonts.small),
            ("• Drop gear: Drag any item outside the Pack panel to drop it on the floor.", TEXT_SOFT, self.fonts.micro),
            ("• Overflow: Loot found while your Pack is full drops straight onto the floor.", TEXT_SOFT, self.fonts.micro),
            ("• Pick up: Click any floor item to collect it (walking over it won't interrupt).", TEXT_SOFT, self.fonts.micro),
            ("• Temporary: Vanishes if you quit — use Fieldenberg's Iron Stash to keep gear.", (218, 138, 96), self.fonts.micro),
        ]
        sw, sh = surface.get_size()
        max_w = max(font.size(txt)[0] for txt, _, font in lines)
        box_w = min(sw - 24, max(260, max_w + 26))
        box_h = 18 + sum(font.get_height() + 4 for _, _, font in lines)
        tx = mouse_pos[0] + 18
        ty = mouse_pos[1] - box_h - 12
        if tx + box_w > sw - 12:
            tx = max(12, mouse_pos[0] - box_w - 14)
        if ty < 12:
            ty = min(sh - box_h - 12, mouse_pos[1] + 16)

        tr = pygame.Rect(tx, ty, box_w, box_h)
        panel = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
        panel.fill((12, 10, 16, 244))
        surface.blit(panel, tr.topleft)
        pygame.draw.rect(surface, BORDER_GOLD, tr, 2, border_radius=5)

        cy = tr.y + 10
        for txt, col, font in lines:
            s = font.render(txt, True, col)
            surface.blit(s, (tr.x + 12, cy))
            cy += font.get_height() + 4
