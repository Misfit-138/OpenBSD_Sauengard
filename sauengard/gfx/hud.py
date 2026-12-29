"""Cohesive grimdark HUD: Hero Sheet, 6-Stat Grid, Allies, Monster Card, Location Strip, & Chronicle Log."""

from __future__ import annotations

import math

import pygame

from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.ui_theme import (
    BLOOD_BRIGHT,
    BLOOD_DARK,
    BLOOD_RED,
    BORDER_GOLD,
    BORDER_IRON,
    COIN_GOLD,
    EMERALD_OK,
    LOG_COLORS,
    NECRO_PURPLE,
    OVERAGE_GLOW,
    PANEL_DARK,
    PANEL_INNER,
    PANEL_RAISED,
    POISON_GREEN,
    QUANTUM_BRIGHT,
    QUANTUM_DARK,
    QUANTUM_VIOLET,
    TEXT_BONE,
    TEXT_GOLD,
    TEXT_MUTED,
    TEXT_SOFT,
    FontSet,
    UIButton,
    draw_button,
    draw_divider,
    draw_resource_bar,
    draw_rich_line,
    draw_stone_panel,
    draw_text_shadow,
    wrap_text,
)


class GameHUD:
    """Renders the top bar, left Hero/Chronicle sidebar, viewport location strip, and action bar."""

    def __init__(self, fonts: FontSet, assets: AssetManager) -> None:
        self.fonts = fonts
        self.assets = assets
        self.buttons: list[UIButton] = []
        # Smooth sub-pixel Chronicle scrolling (distance in pixels ABOVE the newest bottom edge)
        self.log_scroll_px: float = 0.0
        self.log_target_px: float = 0.0
        self._log_max_scroll_px: float = 0.0
        self._log_last_total_h: int = 0
        self._log_fast_scroll: bool = False
        self.log_scroll_offset: int = 0  # Legacy integer mirror kept in sync
        self.log_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)
        # Cached peripheral viewport vignette overlays keyed by (w, h, mode)
        self._vignette_cache: dict[tuple[int, int, str], pygame.Surface] = {}

    def update(self, dt: float) -> None:
        """Advance the eerie smooth Chronicle crawl toward the target scroll position."""
        diff = self.log_target_px - self.log_scroll_px
        if abs(diff) < 0.5:
            self.log_scroll_px = self.log_target_px
            self._log_fast_scroll = False
            return
        # Smooth, readable Chronicle glide (~118 px/sec) for incoming events; brisk (~440 px/sec) for mouse wheel
        speed = 440.0 if self._log_fast_scroll else 118.0
        # Gentle ease-out in the final 20 pixels so lines settle with weight
        if abs(diff) < 20.0 and not self._log_fast_scroll:
            speed = max(36.0, speed * (abs(diff) / 20.0))
        step = speed * dt
        if abs(diff) <= step:
            self.log_scroll_px = self.log_target_px
            self._log_fast_scroll = False
        else:
            self.log_scroll_px += step if diff > 0 else -step

    def notify_log_activity(self) -> None:
        """Target the bottom of the Chronicle so new lines crawl smoothly into view."""
        self.log_target_px = 0.0
        self._log_fast_scroll = False
        self.log_scroll_offset = 0

    def reset_log_scroll(self) -> None:
        """Immediately snap Chronicle scroll to bottom (e.g. starting a new game)."""
        self.log_scroll_px = 0.0
        self.log_target_px = 0.0
        self._log_last_total_h = 0
        self._log_fast_scroll = False
        self.log_scroll_offset = 0

    def scroll_log(self, delta_lines: int) -> None:
        line_h = 26.0
        self.log_target_px = max(0.0, min(self._log_max_scroll_px, self.log_target_px + delta_lines * line_h))
        self._log_fast_scroll = True
        self.log_scroll_offset = int(round(self.log_target_px / line_h))

    def button_at(self, pos: tuple[int, int]) -> UIButton | None:
        for btn in self.buttons:
            if btn.enabled and btn.rect.collidepoint(pos):
                return btn
        return None

    def draw(
        self,
        surface: pygame.Surface,
        screen_w: int,
        screen_h: int,
        engine: GameEngine,
        *,
        muted: bool,
        show_automap: bool,
        fullscreen: bool = False,
        menu_open: bool = False,
        quest_log_open: bool = False,
        inventory_open: bool = False,
        combat_focus_action: str | None = None,
        mouse_pos: tuple[int, int],
        location_override: str | None = None,
    ) -> pygame.Rect:
        """Draw the cohesive HUD chrome and return the central dungeon viewport Rect."""
        self.buttons.clear()
        top_h = 44
        bottom_h = 66
        sidebar_w = min(460, max(390, int(screen_w * 0.35)))

        # Left-hand Hero Sheet & Chronicle column; right-hand Dungeon Viewport & Action Bar
        top_rect = pygame.Rect(0, 0, screen_w, top_h)
        side_rect = pygame.Rect(0, top_h, sidebar_w, screen_h - top_h)
        viewport = pygame.Rect(sidebar_w, top_h, screen_w - sidebar_w, screen_h - top_h - bottom_h)
        bot_rect = pygame.Rect(sidebar_w, screen_h - bottom_h, screen_w - sidebar_w, bottom_h)

        self._draw_top_bar(
            surface,
            top_rect,
            engine,
            muted=muted,
            show_automap=show_automap,
            fullscreen=fullscreen,
            menu_open=menu_open,
            quest_log_open=quest_log_open,
            mouse_pos=mouse_pos,
            location_override=location_override,
        )
        self._draw_sidebar(surface, side_rect, engine)
        self._draw_action_bar(
            surface,
            bot_rect,
            engine,
            mouse_pos=mouse_pos,
            inventory_open=inventory_open,
            combat_focus_action=combat_focus_action,
        )
        return viewport

    def _get_affliction_vignette_surface(self, w: int, h: int, mode: str) -> pygame.Surface:
        """Build and cache a soft quadratic-falloff peripheral edge vignette for Poison/Necrosis."""
        key = (w, h, mode)
        cached = self._vignette_cache.get(key)
        if cached is not None:
            return cached
        if len(self._vignette_cache) > 12:
            self._vignette_cache.clear()

        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        band_depth = max(34, min(62, int(min(w, h) * 0.09)))
        steps = 12
        # Grimdark palettes: restrained toxic emerald and sickly grave-violet (never neon)
        pois_rgb = (44, 166, 68)
        necr_rgb = (138, 52, 192)
        for i in range(steps):
            t = i / float(steps)
            falloff = (1.0 - t) ** 2.1
            inset = int(round(t * band_depth))
            thick = max(2, int(math.ceil(band_depth / float(steps))) + 1)
            alpha = max(3, int(round(88 * falloff)))
            rw = w - inset * 2
            rh = h - inset * 2
            if rw <= 4 or rh <= 4:
                break
            if mode == "both":
                # Dual-tone curse: toxic emerald creeping from top/left, necrotic violet from bottom/right
                top_r = pygame.Rect(inset, inset, rw, thick)
                left_r = pygame.Rect(inset, inset, thick, rh)
                bot_r = pygame.Rect(inset, h - inset - thick, rw, thick)
                right_r = pygame.Rect(w - inset - thick, inset, thick, rh)
                pygame.draw.rect(surf, (*pois_rgb, alpha), top_r)
                pygame.draw.rect(surf, (*pois_rgb, alpha), left_r)
                pygame.draw.rect(surf, (*necr_rgb, alpha), bot_r)
                pygame.draw.rect(surf, (*necr_rgb, alpha), right_r)
            else:
                rgb = pois_rgb if mode == "poison" else necr_rgb
                pygame.draw.rect(surf, (*rgb, alpha), pygame.Rect(inset, inset, rw, rh), thick)

        # Subtle corner deepening for eerie optical vignette feel
        corner_r = max(44, int(min(w, h) * 0.12))
        corners = ((0, 0), (w, 0), (0, h), (w, h))
        for idx, (cx, cy) in enumerate(corners):
            if mode == "both":
                rgb = pois_rgb if idx in (0, 1) else necr_rgb
            else:
                rgb = pois_rgb if mode == "poison" else necr_rgb
            for ring in range(3):
                rad = int(corner_r * (1.0 - ring * 0.25))
                ca = int(26 * (ring + 1) / 3.0)
                pygame.draw.circle(surf, (*rgb, ca), (cx, cy), rad)

        self._vignette_cache[key] = surf
        return surf

    def draw_affliction_vignette(self, surface: pygame.Surface, viewport: pygame.Rect, engine: GameEngine) -> None:
        """Render a pulsing peripheral toxic-emerald / necrotic-violet vignette around the viewport when afflicted."""
        p = engine.player
        if p is None or not (p.poisoned or p.necrotic):
            return
        if viewport.width <= 8 or viewport.height <= 8:
            return
        mode = "both" if (p.poisoned and p.necrotic) else ("poison" if p.poisoned else "necrotic")
        vig = self._get_affliction_vignette_surface(viewport.width, viewport.height, mode)
        pulse = 0.62 + 0.38 * (0.5 + 0.5 * math.sin(pygame.time.get_ticks() / 340.0))
        vig.set_alpha(int(round(255 * pulse)))
        surface.blit(vig, viewport.topleft)

        # Crisp pulsing 2px edge hairline so affliction dread reads immediately
        if mode == "both":
            p_col = (int(78 + 44 * pulse), int(196 + 44 * pulse), int(92 + 30 * pulse))
            n_col = (int(156 + 44 * pulse), int(76 + 34 * pulse), int(214 + 34 * pulse))
            pygame.draw.line(surface, p_col, viewport.topleft, (viewport.right - 1, viewport.top), 2)
            pygame.draw.line(surface, p_col, viewport.topleft, (viewport.left, viewport.bottom - 1), 2)
            pygame.draw.line(surface, n_col, (viewport.left, viewport.bottom - 1), (viewport.right - 1, viewport.bottom - 1), 2)
            pygame.draw.line(surface, n_col, (viewport.right - 1, viewport.top), (viewport.right - 1, viewport.bottom - 1), 2)
        elif mode == "poison":
            edge = (int(74 + 44 * pulse), int(188 + 48 * pulse), int(88 + 32 * pulse))
            pygame.draw.rect(surface, edge, viewport, 2)
        else:
            edge = (int(148 + 46 * pulse), int(72 + 34 * pulse), int(206 + 38 * pulse))
            pygame.draw.rect(surface, edge, viewport, 2)

    def draw_location_banner(self, surface: pygame.Surface, viewport: pygame.Rect, engine: GameEngine) -> None:
        """Draw the bottom-of-viewport prose strip: Room/Passages while exploring, or Live Combat Ticker in battle!"""
        from sauengard.gfx.ui_theme import draw_ornate_medieval_frame

        # Option A Eye-Flow: during Combat, show the latest exchange right above the Melee/Quantum bar!
        if engine.mode == GameMode.COMBAT and engine.last_combat_summary:
            recent_summary = engine.last_combat_summary[-4:]
            has_player_initiative = any(
                cat == "initiative" or "seize the initiative" in txt.lower()
                for cat, txt in recent_summary
            ) and not any(cat in ("damage", "warning") for cat, _ in recent_summary)
            is_recovery_only = (
                all(cat == "info" for cat, _ in recent_summary)
                and any("regain your faculties" in txt.lower() for _, txt in recent_summary)
            )
            wrapped_rows: list[tuple[str, tuple[int, int, int]]] = []
            max_w = viewport.width - 68
            for cat, txt in recent_summary:
                col = LOG_COLORS.get(cat, TEXT_BONE)
                for ln in wrap_text(txt, self.fonts.body, max_w):
                    wrapped_rows.append((ln, col))
            # Keep the most recent 4 wrapped lines so the ticker stays sleek and uncrowded
            rows = wrapped_rows[-4:]
            if rows:
                bar_h = 18 + len(rows) * 23
                bar_rect = pygame.Rect(viewport.x + 18, viewport.bottom - bar_h - 16, viewport.width - 36, bar_h)
                if has_player_initiative:
                    banner_bg = (11, 24, 16)
                    banner_accent = EMERALD_OK
                elif is_recovery_only:
                    banner_bg = (16, 15, 22)
                    banner_accent = BORDER_GOLD
                else:
                    banner_bg = (22, 11, 15)
                    banner_accent = BLOOD_BRIGHT
                draw_ornate_medieval_frame(
                    surface,
                    bar_rect,
                    bg=banner_bg,
                    alpha=236,
                    border_gold=banner_accent,
                    rim=12,
                    show_crest=False,
                )
                pygame.draw.rect(surface, banner_accent, (bar_rect.x + 4, bar_rect.y + 6, 3, bar_rect.height - 12), border_radius=1)
                ly = bar_rect.y + 8
                for ln, col in rows:
                    draw_rich_line(surface, self.fonts.body, ln, col, (bar_rect.x + 15, ly))
                    ly += 23
            return

        if not engine.current_location_note or engine.mode != GameMode.EXPLORING:
            return
        # Top bar already shows Biome + (x, y), so strip the redundant bracket prefix for cleaner prose
        note = engine.current_location_note
        if note.startswith("[") and "] " in note:
            note = note.split("] ", 1)[1]
        lines = wrap_text(note, self.fonts.body, viewport.width - 68)[:3]
        bar_h = 16 + len(lines) * 23
        bar_rect = pygame.Rect(viewport.x + 18, viewport.bottom - bar_h - 16, viewport.width - 36, bar_h)
        draw_ornate_medieval_frame(
            surface,
            bar_rect,
            bg=(14, 12, 19),
            alpha=228,
            border_gold=BORDER_GOLD,
            rim=12,
            show_crest=False,
        )
        pygame.draw.rect(surface, BORDER_GOLD, (bar_rect.x + 4, bar_rect.y + 6, 3, bar_rect.height - 12), border_radius=1)
        ly = bar_rect.y + 7
        for ln in lines:
            surface.blit(self.fonts.body.render(ln, True, TEXT_BONE), (bar_rect.x + 15, ly))
            ly += 23

    def _draw_top_bar(
        self,
        surface: pygame.Surface,
        rect: pygame.Rect,
        engine: GameEngine,
        *,
        muted: bool,
        show_automap: bool,
        fullscreen: bool,
        menu_open: bool,
        quest_log_open: bool = False,
        mouse_pos: tuple[int, int],
        location_override: str | None = None,
    ) -> None:
        """Render the top banner showing floor depth/biome and global controls (Quests, Map, Mute, Fullscreen, Menu)."""
        draw_stone_panel(surface, rect, bg=(15, 13, 19), border=BORDER_IRON)
        p = engine.player

        # Right-to-left utility buttons: [Esc MENU] [F11 FULL/WIN] [M MUTE] [Tab MAP] [J QUESTS/BOUNTY]
        cursor_x = rect.right - 10
        gap = 6

        menu_w = 104
        cursor_x -= menu_w
        menu_btn = UIButton(
            rect=pygame.Rect(cursor_x, rect.y + 7, menu_w, 30),
            action_id="toggle_system_menu",
            label="MENU",
            hotkey="Esc",
            accent=BORDER_GOLD if menu_open else BLOOD_RED,
        )
        self.buttons.append(menu_btn)
        draw_button(surface, menu_btn, self.fonts, mouse_pos)

        fs_w = 104
        cursor_x -= (fs_w + gap)
        fs_btn = UIButton(
            rect=pygame.Rect(cursor_x, rect.y + 7, fs_w, 30),
            action_id="toggle_fullscreen",
            label="WIN" if fullscreen else "FULL",
            hotkey="F11",
            accent=BORDER_GOLD if fullscreen else BORDER_IRON,
        )
        self.buttons.append(fs_btn)
        draw_button(surface, fs_btn, self.fonts, mouse_pos)

        mute_w = 112
        cursor_x -= (mute_w + gap)
        mute_btn = UIButton(
            rect=pygame.Rect(cursor_x, rect.y + 7, mute_w, 30),
            action_id="toggle_mute",
            label="UNMUTE" if muted else "MUTE",
            hotkey="M",
            accent=BLOOD_BRIGHT if muted else BORDER_IRON,
        )
        self.buttons.append(mute_btn)
        draw_button(surface, mute_btn, self.fonts, mouse_pos)

        if p is not None:
            map_w = 112
            cursor_x -= (map_w + gap)
            map_btn = UIButton(
                rect=pygame.Rect(cursor_x, rect.y + 7, map_w, 30),
                action_id="toggle_map",
                label="MAP ON" if show_automap else "MAP",
                hotkey="Tab",
                accent=BORDER_GOLD if show_automap else BORDER_IRON,
            )
            self.buttons.append(map_btn)
            draw_button(surface, map_btn, self.fonts, mouse_pos)

        if p is not None:
            ab = p.active_bounty if isinstance(p.active_bounty, dict) else None
            if ab is not None:
                prog = int(ab.get("progress", 0))
                cnt = max(1, int(ab.get("count", 1)))
                if prog >= cnt:
                    q_lbl = "WRIT DONE!"
                    q_acc = EMERALD_OK
                    q_w = 136
                elif ab.get("kind") == "unique_hunt":
                    tgt_lvl = int(ab.get("target_level", ab.get("min_depth", 1)))
                    q_lbl = f"WRIT Lv {tgt_lvl}"
                    q_acc = BORDER_GOLD
                    q_w = 126
                else:
                    q_lbl = f"WRIT {prog}/{cnt}"
                    q_acc = BORDER_GOLD
                    q_w = 122
            else:
                q_lbl = "WRITS"
                q_acc = BORDER_GOLD if quest_log_open else BORDER_IRON
                q_w = 100
            cursor_x -= (q_w + gap)
            quest_btn = UIButton(
                rect=pygame.Rect(cursor_x, rect.y + 7, q_w, 30),
                action_id="toggle_quest_log",
                label=q_lbl,
                hotkey="J",
                accent=q_acc,
            )
            self.buttons.append(quest_btn)
            draw_button(surface, quest_btn, self.fonts, mouse_pos)

            if location_override:
                loc = location_override
            elif p.in_town:
                loc = f"Town of Fieldenberg  —  {p.formatted_world_clock()}"
            elif engine.floor is not None:
                loc = f"{engine.floor.name}  ({p.x}, {p.y})" if not engine.floor.is_pit else engine.floor.name
            else:
                loc = f"Depth {p.dungeon_level}"

            brand_surf = draw_text_shadow(surface, self.fonts.heading, "SAUENGARD", TEXT_GOLD, (16, rect.y + 9))
            loc_x = 16 + brand_surf.get_width() + 14
            max_loc_w = max(80, cursor_x - loc_x - 10)
            loc_txt = f"•   {loc}"
            if self.fonts.body_bold.size(loc_txt)[0] > max_loc_w:
                while len(loc_txt) > 8 and self.fonts.body_bold.size(loc_txt + "...")[0] > max_loc_w:
                    loc_txt = loc_txt[:-1]
                loc_txt += "..."
            draw_text_shadow(surface, self.fonts.body_bold, loc_txt, TEXT_BONE, (loc_x, rect.y + 12))

    def _draw_sidebar(self, surface: pygame.Surface, rect: pygame.Rect, engine: GameEngine) -> None:
        """Render the left Hero Sheet (portrait, HP/QE/XP bars, stats, gear slots, active buffs, and chronicle log)."""
        draw_stone_panel(surface, rect, bg=PANEL_DARK, border=BORDER_IRON, ornate=True)
        p = engine.player
        if p is None:
            return

        x = rect.x + 14
        w = rect.width - 28
        y = rect.y + 10

        # Hero Identity Header (Oil-painted grimdark Hero portrait + Misfits name + Gothica subtitle)
        aff_pulse = 0.5 + 0.5 * math.sin(pygame.time.get_ticks() / 320.0)
        p_box = pygame.Rect(x, y, 48, 48)
        pygame.draw.rect(surface, PANEL_INNER, p_box, border_radius=4)
        hero_port = self.assets.get_hero_portrait(p, 44, 44, square_crop=True)
        if hero_port is not None:
            surface.blit(hero_port, (p_box.x + 2, p_box.y + 2))
        else:
            surface.blit(self.assets.get_player_sprite(p, size=44), (p_box.x + 2, p_box.y + 2))
        if p.poisoned or p.necrotic:
            # Subtle pulsing toxic-emerald / necrotic-violet tint & glowing border on portrait
            tint_surf = pygame.Surface((44, 44), pygame.SRCALPHA)
            if p.poisoned and p.necrotic:
                use_p = (math.sin(pygame.time.get_ticks() / 480.0) >= 0.0)
                t_rgb = (68, 212, 92) if use_p else (178, 86, 236)
                bdr_col = (
                    int(78 + (178 - 78) * (1.0 - aff_pulse)),
                    int(218 + (88 - 218) * (1.0 - aff_pulse)),
                    int(96 + (236 - 96) * (1.0 - aff_pulse)),
                )
            elif p.poisoned:
                t_rgb = (68, 212, 92)
                bdr_col = (int(66 + 46 * aff_pulse), int(186 + 52 * aff_pulse), int(78 + 38 * aff_pulse))
            else:
                t_rgb = (178, 86, 236)
                bdr_col = (int(146 + 52 * aff_pulse), int(68 + 36 * aff_pulse), int(196 + 44 * aff_pulse))
            tint_surf.fill((*t_rgb, int(20 + 22 * aff_pulse)))
            surface.blit(tint_surf, (p_box.x + 2, p_box.y + 2))
            pygame.draw.rect(surface, bdr_col, p_box, 2, border_radius=4)
        else:
            pygame.draw.rect(surface, BORDER_GOLD, p_box, 1, border_radius=4)

        hdr_x = p_box.right + 10
        draw_text_shadow(surface, self.fonts.heading, p.name, TEXT_GOLD, (hdr_x, y))
        lvl_txt = f"Lv {p.level} ({p.level}d{p.hit_dice}) • QLv {p.quantum_level} • AC {p.armor_class} • XP {p.experience}"
        surface.blit(self.fonts.small.render(lvl_txt, True, TEXT_SOFT), (hdr_x, y + 28))
        y += 54

        # Glossy Beveled HP & Quantum Resource Bars
        hp_rect = pygame.Rect(x, y, w, 24)
        hp_fill = OVERAGE_GLOW if p.hit_points > p.maximum_hit_points else BLOOD_RED
        draw_resource_bar(
            surface,
            hp_rect,
            p.hit_points,
            p.maximum_hit_points,
            bg_color=BLOOD_DARK,
            fill_color=hp_fill,
            label=f"HP   {p.hit_points} / {p.maximum_hit_points}",
            font=self.fonts.small_bold,
        )
        if p.poisoned or p.necrotic:
            glow_r = hp_rect.inflate(2, 2)
            if p.poisoned and p.necrotic:
                p_bdr = (int(76 + 42 * aff_pulse), int(196 + 46 * aff_pulse), int(86 + 32 * aff_pulse))
                n_bdr = (int(154 + 46 * aff_pulse), int(76 + 36 * aff_pulse), int(212 + 34 * aff_pulse))
                pygame.draw.line(surface, p_bdr, (glow_r.left + 2, glow_r.top), (glow_r.right - 2, glow_r.top), 2)
                pygame.draw.line(surface, n_bdr, (glow_r.left + 2, glow_r.bottom - 1), (glow_r.right - 2, glow_r.bottom - 1), 2)
                pygame.draw.line(surface, p_bdr, (glow_r.left, glow_r.top + 2), (glow_r.left, glow_r.centery), 2)
                pygame.draw.line(surface, n_bdr, (glow_r.left, glow_r.centery), (glow_r.left, glow_r.bottom - 2), 2)
                pygame.draw.line(surface, p_bdr, (glow_r.right - 1, glow_r.top + 2), (glow_r.right - 1, glow_r.centery), 2)
                pygame.draw.line(surface, n_bdr, (glow_r.right - 1, glow_r.centery), (glow_r.right - 1, glow_r.bottom - 2), 2)
            elif p.poisoned:
                p_bdr = (int(74 + 44 * aff_pulse), int(194 + 48 * aff_pulse), int(86 + 34 * aff_pulse))
                pygame.draw.rect(surface, p_bdr, glow_r, 2, border_radius=4)
            else:
                n_bdr = (int(152 + 48 * aff_pulse), int(74 + 36 * aff_pulse), int(208 + 38 * aff_pulse))
                pygame.draw.rect(surface, n_bdr, glow_r, 2, border_radius=4)
        y += 28

        # Prominent Pulsing Affliction Alert Banner(s) directly beneath the HP bar!
        if p.poisoned or p.necrotic:
            from sauengard.core.inventory import total_consumable_count

            can_click_cure = engine.mode in (GameMode.EXPLORING, GameMode.COMBAT)
            affliction_rows: list[tuple[str, str, str, str, str, int, tuple[int, int, int], tuple[int, int, int]]] = []
            if p.poisoned:
                p_dmg = p.effective_poison_dmg()
                p_rem = max(1, p.effective_poison_remaining())
                v_cnt = total_consumable_count(p, "antidotes")
                affliction_rows.append(
                    (
                        "poison",
                        "POISONED",
                        f"-{p_dmg} HP/t ({p_rem}t) • -2 Hit",
                        "use_v",
                        "V",
                        v_cnt,
                        (20, 44, 24),
                        POISON_GREEN,
                    )
                )
            if p.necrotic:
                n_dmg = p.effective_necrotic_dmg()
                n_rem = max(1, p.effective_necrotic_remaining())
                c_cnt = total_consumable_count(p, "elixirs")
                affliction_rows.append(
                    (
                        "necrotic",
                        "NECROTIC",
                        f"-{n_dmg} HP/t ({n_rem}t) • 1/2 Heal",
                        "use_c",
                        "C",
                        c_cnt,
                        (38, 18, 48),
                        NECRO_PURPLE,
                    )
                )

            banner_h = 23
            for kind, title_txt, detail_txt, act_id, hotkey, cnt, base_bg, accent in affliction_rows:
                br = pygame.Rect(x, y, w, banner_h)
                bg_col = (
                    min(255, int(base_bg[0] + accent[0] * (0.10 + 0.14 * aff_pulse))),
                    min(255, int(base_bg[1] + accent[1] * (0.10 + 0.14 * aff_pulse))),
                    min(255, int(base_bg[2] + accent[2] * (0.10 + 0.14 * aff_pulse))),
                )
                bdr_c = (
                    min(255, int(accent[0] * (0.72 + 0.28 * aff_pulse))),
                    min(255, int(accent[1] * (0.72 + 0.28 * aff_pulse))),
                    min(255, int(accent[2] * (0.72 + 0.28 * aff_pulse))),
                )
                pygame.draw.rect(surface, bg_col, br, border_radius=3)
                # Left pulsing urgency bar
                pygame.draw.rect(surface, bdr_c, pygame.Rect(br.x, br.y, 4, br.height), border_radius=2)
                pygame.draw.rect(surface, bdr_c, br, 1, border_radius=3)

                # Compact crisp icon (venom drop for Poison, skull-orb for Necrosis)
                icx = br.x + 13
                icy = br.centery
                if kind == "poison":
                    pts = [(icx, icy - 6), (icx + 4, icy + 1), (icx, icy + 6), (icx - 4, icy + 1)]
                    pygame.draw.polygon(surface, bdr_c, pts)
                    pygame.draw.circle(surface, (220, 255, 224), (icx - 1, icy), 1)
                else:
                    pygame.draw.circle(surface, bdr_c, (icx, icy - 1), 5)
                    pygame.draw.rect(surface, bdr_c, pygame.Rect(icx - 3, icy + 2, 6, 3))
                    pygame.draw.circle(surface, (24, 12, 32), (icx - 2, icy - 1), 1)
                    pygame.draw.circle(surface, (24, 12, 32), (icx + 2, icy - 1), 1)

                # Right cure hotkey pill ([V] xN or [C] xN)
                cure_lbl = f"[{hotkey}] x{cnt}" if cnt > 0 else f"[{hotkey}] 0"
                cure_col = TEXT_GOLD if cnt > 0 else TEXT_MUTED
                cure_surf = self.fonts.micro.render(cure_lbl, True, cure_col)
                pill_w = cure_surf.get_width() + 10
                pill_r = pygame.Rect(br.right - pill_w - 5, br.y + 3, pill_w, br.height - 6)
                pygame.draw.rect(surface, (24, 20, 28) if cnt > 0 else (28, 26, 32), pill_r, border_radius=3)
                pygame.draw.rect(surface, bdr_c if cnt > 0 else (72, 66, 78), pill_r, 1, border_radius=3)
                surface.blit(cure_surf, (pill_r.x + 5, pill_r.y + 1))

                # Left title + middle tactical breakdown
                t_surf = self.fonts.small_bold.render(title_txt, True, bdr_c)
                surface.blit(t_surf, (br.x + 23, br.y + 4))
                det_x = br.x + 23 + t_surf.get_width() + 7
                max_det_w = max(40, pill_r.left - det_x - 6)
                d_txt = detail_txt
                if self.fonts.micro.size(d_txt)[0] > max_det_w:
                    # Graceful compact fallback on narrow screens
                    d_txt = d_txt.replace(" HP/t", "/t").replace(" • ", " ")
                d_surf = self.fonts.micro.render(d_txt, True, TEXT_BONE)
                surface.blit(d_surf, (det_x, br.y + 5))

                # Allow clicking the danger banner directly to drink the cure vial/elixir
                if can_click_cure and cnt > 0:
                    self.buttons.append(UIButton(br, act_id, title_txt, enabled=True))

                y += banner_h + 4
            y += 1
        else:
            y += 2

        draw_resource_bar(
            surface,
            pygame.Rect(x, y, w, 22),
            p.quantum_units,
            p.maximum_quantum_units,
            bg_color=QUANTUM_DARK,
            fill_color=QUANTUM_VIOLET,
            label=f"Quantum Units   {p.quantum_units} / {p.maximum_quantum_units}",
            font=self.fonts.small_bold,
        )
        y += 27

        # Gold Pieces & Foes Slain 2-Card Summary Row (lives cleanly in the left Hero Sheet!)
        summary_h = 22
        sum_half = (w - 6) // 2
        gold_r = pygame.Rect(x, y, sum_half, summary_h)
        slain_r = pygame.Rect(x + sum_half + 6, y, w - sum_half - 6, summary_h)
        for card_r, lbl, val_str, val_col, bdr in (
            (gold_r, "GOLD", f"{p.gold:,} GP", COIN_GOLD, (66, 60, 56)),
            (slain_r, "FOES SLAIN", f"{p.vanquished_foes}", TEXT_BONE, (66, 44, 48)),
        ):
            pygame.draw.rect(surface, PANEL_INNER, card_r, border_radius=3)
            pygame.draw.rect(surface, bdr, card_r, 1, border_radius=3)
            surface.blit(self.fonts.micro.render(lbl, True, TEXT_MUTED), (card_r.x + 7, card_r.y + 4))
            vs = self.fonts.micro.render(val_str, True, val_col)
            surface.blit(vs, (card_r.right - vs.get_width() - 7, card_r.y + 4))
        y += summary_h + 6

        # Clean 2x3 Stat Card Grid
        stat_pairs = (
            ("STR", p.strength, p.strength_modifier),
            ("DEX", p.dexterity, p.dexterity_modifier),
            ("CON", p.constitution, p.constitution_modifier),
            ("INT", p.intelligence, p.intelligence_modifier),
            ("WIS", p.wisdom, p.wisdom_modifier),
            ("CHA", p.charisma, p.charisma_modifier),
        )
        col_gap = 6
        card_w = (w - col_gap * 2) // 3
        card_h = 24
        for idx, (lbl, val, mod) in enumerate(stat_pairs):
            row, col = divmod(idx, 3)
            cx = x + col * (card_w + col_gap)
            cy = y + row * (card_h + 5)
            card_r = pygame.Rect(cx, cy, card_w, card_h)
            pygame.draw.rect(surface, PANEL_RAISED, card_r, border_radius=3)
            pygame.draw.rect(surface, (52, 47, 56), card_r, 1, border_radius=3)
            surface.blit(self.fonts.micro.render(lbl, True, TEXT_MUTED), (cx + 6, cy + 5))
            v_str = f"{val} ({mod:+d})"
            v_col = TEXT_GOLD if mod > 0 else (BLOOD_BRIGHT if mod < 0 else TEXT_BONE)
            v_surf = self.fonts.micro.render(v_str, True, v_col)
            surface.blit(v_surf, (card_r.right - v_surf.get_width() - 6, cy + 5))
        y += card_h * 2 + 10

        # Derived Senses Row: Wyrd-Sight (scales torchlight from Lv + WIS/INT + Allies) & Stealth
        sense_h = 21
        sense_half = (w - 6) // 2
        ws_val = engine.effective_wyrd_sight() if engine.mode != GameMode.TOWN else p.wyrd_sight
        ws_r = pygame.Rect(x, y, sense_half, sense_h)
        st_r = pygame.Rect(x + sense_half + 6, y, w - sense_half - 6, sense_h)
        ws_col = QUANTUM_BRIGHT if ws_val >= 4.0 else (TEXT_GOLD if ws_val >= 3.1 else TEXT_SOFT)
        st_col = EMERALD_OK if p.stealth > 0 else TEXT_SOFT
        for card_r, lbl, val_str, val_col, bdr in (
            (ws_r, "WYRD-SIGHT", f"{ws_val:.1f}", ws_col, (76, 56, 98)),
            (st_r, "STEALTH", f"{p.stealth:+d}" if p.stealth != 0 else "0", st_col, (52, 68, 58)),
        ):
            pygame.draw.rect(surface, PANEL_INNER, card_r, border_radius=3)
            pygame.draw.rect(surface, bdr, card_r, 1, border_radius=3)
            surface.blit(self.fonts.micro.render(lbl, True, TEXT_MUTED), (card_r.x + 6, card_r.y + 4))
            vs = self.fonts.micro.render(val_str, True, val_col)
            surface.blit(vs, (card_r.right - vs.get_width() - 6, card_r.y + 4))
        y += sense_h + 6

        # Equipped Gear Mini-Grid (Weapon, Armor, Shield, Boots, Cloak — every slot with live stats!)
        gear_h = 22
        half_w = (w - 6) // 2

        def _gear_slot(
            rx: int,
            ry: int,
            rw: int,
            tag: str,
            name: str,
            stat: str,
            highlight: bool = False,
            wear_penalty: int = 0,
        ) -> None:
            r = pygame.Rect(rx, ry, rw, gear_h)
            pygame.draw.rect(surface, PANEL_INNER, r, border_radius=3)
            if wear_penalty <= -2:
                bdr_col = BLOOD_BRIGHT
                stat_col = BLOOD_BRIGHT
                stat_txt = f"{stat} !"
            elif wear_penalty == -1:
                bdr_col = (218, 154, 62)
                stat_col = (236, 174, 78)
                stat_txt = f"{stat} *"
            else:
                bdr_col = (62, 54, 68) if highlight else (44, 40, 50)
                stat_col = TEXT_GOLD if highlight else TEXT_SOFT
                stat_txt = stat
            pygame.draw.rect(surface, bdr_col, r, 1, border_radius=3)
            t_surf = self.fonts.micro.render(tag, True, TEXT_MUTED)
            s_surf = self.fonts.micro.render(stat_txt, True, stat_col)
            surface.blit(t_surf, (rx + 5, ry + 4))
            surface.blit(s_surf, (r.right - s_surf.get_width() - 5, ry + 4))
            max_name_w = rw - t_surf.get_width() - s_surf.get_width() - 16
            disp = name
            if tag == "ARM" and " Armor" in disp:
                disp = disp.replace(" Armor", "")
            if self.fonts.micro.size(disp)[0] > max_name_w:
                trimmed = disp
                while len(trimmed) > 4 and self.fonts.micro.size(trimmed + "...")[0] > max_name_w:
                    trimmed = trimmed[:-1].rstrip()
                disp = trimmed + "..."
            name_col = stat_col if wear_penalty < 0 else (TEXT_BONE if highlight else TEXT_SOFT)
            n_surf = self.fonts.micro.render(disp, True, name_col)
            surface.blit(n_surf, (rx + 5 + t_surf.get_width() + 5, ry + 4))

        wpn_short = {"crushing": "Crush", "cleaving": "Cleave", "slashing": "Slash"}[p.wielded_weapon.weapon_damage_type]
        hand_pfx = "2H " if p.wielded_weapon.two_handed else ""
        wpn_stat = f"{hand_pfx}{wpn_short} {p.wielded_weapon.damage_bonus:+d}/{p.wielded_weapon.to_hit_bonus:+d}"
        _gear_slot(
            x,
            y,
            w,
            "WPN",
            p.wielded_weapon.name,
            wpn_stat,
            highlight=(p.wielded_weapon.damage_bonus > 0 or p.wielded_weapon.to_hit_bonus > 0),
            wear_penalty=p.wielded_weapon.wear_penalty,
        )
        y += gear_h + 4

        arm_ac = p.armor.ac + p.armor.armor_bonus
        _gear_slot(
            x,
            y,
            half_w,
            "ARM",
            p.armor.name,
            f"AC {arm_ac}",
            highlight=(p.armor.armor_bonus > 0 or arm_ac > 11),
            wear_penalty=p.armor.wear_penalty,
        )
        shd_slung = p.shield_stowed_by_two_hand
        _gear_slot(
            x + half_w + 6,
            y,
            w - half_w - 6,
            "SHD",
            p.shield.name,
            "Slung (2H)" if shd_slung else f"+{p.shield.ac} AC",
            highlight=(p.shield.ac > 0 and not shd_slung),
            wear_penalty=(0 if shd_slung else p.shield.wear_penalty),
        )
        y += gear_h + 4

        bts_tag = f"+{p.boots.ac} AC +{p.boots.stealth} Stl" if p.boots.stealth > 0 else f"+{p.boots.ac} AC"
        _gear_slot(
            x,
            y,
            half_w,
            "BTS",
            p.boots.name,
            bts_tag,
            highlight=(p.boots.ac > 0 or p.boots.stealth > 0),
            wear_penalty=p.boots.wear_penalty,
        )
        _gear_slot(x + half_w + 6, y, w - half_w - 6, "CLK", p.cloak.name, f"+{p.cloak.stealth} Stl", highlight=(p.cloak.stealth > 0))
        y += gear_h + 7

        # Passive Buff, Pursuit, Forge Prep, Lockpick & Ring Pills
        # (POISONED & NECROTIC now live in the bold pulsing danger banner directly beneath the HP bar!)
        badges: list[tuple[str, tuple[int, int, int]]] = []
        if engine.pursuer is not None:
            badges.append(("TRACKED!", BLOOD_BRIGHT))
        worn_labels = [
            it.condition_label
            for _, it in p.equipped_repairable_items()
            if it.wear_penalty < 0
        ]
        if "Battered" in worn_labels:
            badges.append(("GEAR BATTERED", BLOOD_BRIGHT))
        elif "Notched" in worn_labels:
            badges.append(("GEAR NOTCHED", (236, 174, 78)))
        if isinstance(p.forge_buff, dict):
            badges.append((f"FORGE: {p.forge_buff.get('summary', 'HONED')}", (246, 176, 84)))
        if isinstance(p.shrine_blessing, dict):
            badges.append((f"WYRD: {p.shrine_blessing.get('summary', 'TUNED')}", (142, 212, 186)))
        if p.lockpicks > 0:
            badges.append((f"PICKS x{p.lockpicks}", TEXT_GOLD))
        if p.quantum_strength_effect:
            q_rem = max(1, p.max_quantum_strength_uses - max(0, p.quantum_strength_uses))
            badges.append((f"QUANTUM STR ({q_rem}t)", BLOOD_BRIGHT))
        elif p.potion_of_strength_effect:
            s_rem = max(1, p.max_quantum_strength_uses - max(0, p.potion_of_strength_uses))
            badges.append((f"STR POTION ({s_rem}t)", (238, 158, 76)))
        if p.protection_effect:
            pr_rem = p.effective_protection_remaining()
            if p.protection_ac_bonus > 0:
                src_lbl = p.protection_source or "WARD"
                badges.append((f"{src_lbl} +{p.protection_ac_bonus} AC ({pr_rem}t)", TEXT_GOLD))
            else:
                badges.append((f"WARD +{p.protection_effect_value} SAVES ({pr_rem}t)", TEXT_GOLD))
        if p.ring_of_reg.regenerate > 0:
            if p.necrotic:
                badges.append(("REGEN SUPPRESSED", (158, 118, 182)))
            else:
                badges.append((f"REGEN +{p.ring_of_reg.regenerate}", EMERALD_OK))
        if p.ring_of_prot.protect > 0:
            badges.append((f"PROT +{p.ring_of_prot.protect}", QUANTUM_BRIGHT))
        if p.has_cyclotrode_shard:
            badges.append(("RELIC: CYCLOTRODE SHARD", (244, 72, 92)))
        if p.swap_weapon is not None and p.swap_weapon.id not in ("", "BareFists"):
            sw_short = {"crushing": "Crush", "cleaving": "Cleave", "slashing": "Slash"}[p.swap_weapon.weapon_damage_type]
            badges.append((f"SWAP [X]: {p.swap_weapon.name} ({sw_short})", (214, 188, 128)))

        if badges:
            bx = x
            for text, col in badges:
                bw = self.fonts.micro.size(text)[0] + 12
                if bx + bw > x + w:
                    bx = x
                    y += 22
                pill = pygame.Rect(bx, y, bw, 19)
                pygame.draw.rect(surface, PANEL_INNER, pill, border_radius=3)
                pygame.draw.rect(surface, col, pill, 1, border_radius=3)
                surface.blit(self.fonts.micro.render(text, True, col), (bx + 6, y + 2))
                bx += bw + 6
            y += 25

        # Recruited Allies (Bug 5 fixed — every active ally shown independently!)
        allies = p.active_allies()
        if allies:
            surface.blit(self.fonts.micro.render("COMPANIONS", True, TEXT_GOLD), (x, y))
            y += 17
            for ally in allies:
                st_txt = "RETREATING" if ally.retreating else f"HP {ally.hit_points}/{ally.maximum_hit_points}  AC {ally.armor_class}"
                col = TEXT_MUTED if ally.retreating else TEXT_BONE
                surface.blit(self.fonts.small.render(f"• {ally.name}: {st_txt}", True, col), (x + 4, y))
                y += 18
            y += 4

        # Active Enemy Combat Card (cleanly wraps long boss names & trait lists inside sidebar width)
        # Active Enemy Combat Card (keep visible during Beat 1 crimson_ghost_surge so 100% HP surge is unmistakable!)
        show_enemy_card = (
            engine.active_monster is not None
            and (
                engine.mode == GameMode.COMBAT
                or (
                    engine.mode == GameMode.PROMPT
                    and engine.current_prompt is not None
                    and engine.current_prompt.kind in ("crimson_ghost_surge", "combat_beat")
                )
            )
        )
        if show_enemy_card and engine.active_monster is not None:
            from sauengard.core.models import BODY_ARCHETYPE_WEAKNESS_HINT

            m = engine.active_monster
            port_sz = 74
            port_gap = 10
            hdr_w = max(96, w - 20 - port_sz - port_gap)
            m_inner_w = max(120, w - 20)
            hdr_txt = f"{m.display_name}{'  [UNDEAD]' if m.undead else ''}"
            hdr_lines = wrap_text(hdr_txt, self.fonts.body_bold, hdr_w)
            side_rows: list[tuple[str, tuple[int, int, int]]] = []
            if getattr(m, "bounty_id", ""):
                b_sub = f"{m.bounty_title or m.name}  •  Bounty"
                for wln in wrap_text(b_sub, self.fonts.micro, hdr_w):
                    side_rows.append((wln, TEXT_GOLD))
            for wln in wrap_text(f"Lv {m.level}  •  AC {m.armor_class}  •  {m.number_of_hd}d{m.hit_dice}", self.fonts.small, hdr_w):
                side_rows.append((wln, TEXT_BONE))

            raw_rows: list[tuple[str, tuple[int, int, int]]] = []
            body_hint = BODY_ARCHETYPE_WEAKNESS_HINT.get(m.body_archetype, "")
            body_txt = f"Body: {m.body_archetype_label}" + (f"  •  {body_hint}" if body_hint else "")
            raw_rows.append((body_txt, (218, 194, 144)))
            mimic = getattr(m, "mimic_form", None)
            if isinstance(mimic, dict):
                mkind = str(mimic.get("kind", ""))
                mlbl = str(mimic.get("label", ""))
                if mkind == "player":
                    raw_rows.append((f"Shifted: Mirror of {mlbl} (+1 Hit)", (206, 152, 255)))
                elif mkind == "ally":
                    raw_rows.append((f"Shifted: {mlbl}'s Likeness (+1 Hit)", (206, 152, 255)))
                elif mlbl:
                    raw_rows.append((f"Shifted: {mlbl}", (206, 152, 255)))
            if m.immunities:
                raw_rows.append(("Immune: " + ", ".join(m.immunities), (235, 130, 130)))
            if m.resistances:
                raw_rows.append(("Resist: " + ", ".join(m.resistances), (235, 185, 110)))
            if m.vulnerabilities:
                raw_rows.append(("Vulnerable: " + ", ".join(m.vulnerabilities), EMERALD_OK))
            wrapped_rows: list[tuple[str, tuple[int, int, int]]] = []
            for rtxt, rcol in raw_rows:
                for wln in wrap_text(rtxt, self.fonts.small, m_inner_w):
                    wrapped_rows.append((wln, rcol))

            hdr_line_h = 20
            side_line_h = 17
            row_line_h = 18
            top_block_h = max(port_sz, len(hdr_lines) * hdr_line_h + 2 + len(side_rows) * side_line_h)
            show_cg_bar = (m.id == "CrimsonGhost" and m.max_hit_points > 0)
            bar_block_h = 26 if show_cg_bar else 0
            plate_h = 16 + top_block_h + 6 + bar_block_h + len(wrapped_rows) * row_line_h + 6
            plate = pygame.Rect(x, y, w, plate_h)
            draw_stone_panel(surface, plate, bg=(34, 15, 20), border=BLOOD_BRIGHT, ornate=True)

            # Framed grimdark Monster Portrait Vignette (top-left of Enemy Combat Card)
            p_rect = pygame.Rect(x + 10, y + 8, port_sz, port_sz)
            pygame.draw.rect(surface, (16, 11, 16), p_rect, border_radius=5)
            # Subtle warm crimson/ember halo behind creature silhouette
            halo = pygame.Surface((port_sz, port_sz), pygame.SRCALPHA)
            hc = port_sz // 2
            for rr, aa in ((int(port_sz * 0.44), 26), (int(port_sz * 0.30), 34), (int(port_sz * 0.18), 42)):
                pygame.draw.circle(halo, (192, 46, 54, aa), (hc, hc + 4), rr)
            surface.blit(halo, p_rect.topleft)

            # Pick Doppelgänger shifted likeness if active, else the monster's painted grimdark sprite
            mon_art: pygame.Surface | None = None
            if isinstance(mimic, dict):
                mk = str(mimic.get("kind", ""))
                if mk == "player":
                    mon_art = self.assets.get_player_sprite(p, size=port_sz - 6, direction="se")
                elif mk == "ally" and mimic.get("ally_id"):
                    mon_art = self.assets.get_ally_sprite(str(mimic["ally_id"]), size=port_sz - 6, direction="se")
                elif mk == "monster" and mimic.get("monster_id"):
                    mon_art = self.assets.get_monster_sprite(str(mimic["monster_id"]), size=port_sz - 6)
            if mon_art is None:
                mon_art = self.assets.get_monster_sprite(m.id, size=port_sz - 4)
            if mon_art is not None:
                mb = mon_art.get_bounding_rect(min_alpha=24)
                trimmed = mon_art.subsurface(mb) if (mb.width > 4 and mb.height > 4) else mon_art
                tw, th = trimmed.get_size()
                fit_s = min((port_sz - 10) / max(1, tw), (port_sz - 10) / max(1, th))
                fw, fh = max(1, int(round(tw * fit_s))), max(1, int(round(th * fit_s)))
                scaled_m = pygame.transform.smoothscale(trimmed, (fw, fh))
                # Soft floor contact shadow inside vignette
                sh_r = pygame.Rect(p_rect.centerx - fw // 2, p_rect.bottom - 11, max(18, fw), 7)
                sh_s = pygame.Surface(sh_r.size, pygame.SRCALPHA)
                pygame.draw.ellipse(sh_s, (0, 0, 0, 145), sh_s.get_rect())
                surface.blit(sh_s, sh_r.topleft)
                surface.blit(scaled_m, (p_rect.centerx - fw // 2, p_rect.bottom - 6 - fh))

            # Oil-quenched blackened-iron frame + crimson/bounty inner rim
            border_c = TEXT_GOLD if getattr(m, "bounty_id", "") else (186, 62, 68)
            pygame.draw.rect(surface, (42, 40, 46), p_rect, 2, border_radius=5)
            pygame.draw.rect(surface, border_c, p_rect.inflate(-2, -2), 1, border_radius=4)

            # Right-side header next to portrait vignette
            tx = p_rect.right + port_gap
            ty = y + 8
            for hln in hdr_lines:
                draw_text_shadow(surface, self.fonts.body_bold, hln, BLOOD_BRIGHT, (tx, ty))
                ty += hdr_line_h
            ty += 2
            for stxt, scol in side_rows:
                surface.blit(self.fonts.small.render(stxt, True, scol), (tx, ty))
                ty += side_line_h

            my = y + 8 + top_block_h + 6
            if show_cg_bar:
                pct = max(0, min(100, int(round((m.hit_points / float(max(1, m.max_hit_points))) * 100.0))))
                is_surge = (
                    engine.current_prompt is not None
                    and engine.current_prompt.kind == "crimson_ghost_surge"
                )
                bar_lbl = (
                    f"VITALITY  {m.hit_points:,} / {m.max_hit_points:,}  (100% FULL!)"
                    if is_surge
                    else f"VITALITY  {m.hit_points:,} / {m.max_hit_points:,}  ({pct}%)"
                )
                draw_resource_bar(
                    surface,
                    pygame.Rect(x + 10, my, w - 20, 20),
                    m.hit_points,
                    m.max_hit_points,
                    bg_color=BLOOD_DARK,
                    fill_color=(236, 46, 68) if is_surge else BLOOD_RED,
                    label=bar_lbl,
                    font=self.fonts.micro,
                )
                my += bar_block_h
            for txt, col in wrapped_rows:
                surface.blit(self.fonts.small.render(txt, True, col), (x + 10, my))
                my += row_line_h
            y += plate_h + 10

        draw_divider(surface, x, y + 2, w, BORDER_GOLD)
        y += 8
        draw_text_shadow(surface, self.fonts.heading, "CHRONICLE", TEXT_GOLD, (x + 2, y))
        scroll_hint = self.fonts.micro.render("scroll with wheel", True, TEXT_MUTED)
        surface.blit(scroll_hint, (x + w - scroll_hint.get_width() - 2, y + 8))
        y += 30

        # Smooth Eerie-Crawl Chronicle Log (sub-pixel scrolling with clipped parchment pane!)
        log_h = max(100, rect.bottom - y - 12)
        self.log_rect = pygame.Rect(x, y, w, log_h)
        draw_stone_panel(surface, self.log_rect, bg=PANEL_INNER, border=BORDER_IRON, ornate=True)

        inner_w = w - 28  # Reserve room for left accent bar & right scrollbar
        visual_rows: list[tuple[str, tuple[int, int, int], int]] = []
        for e_idx, entry in enumerate(engine.log_history[-80:]):
            col = LOG_COLORS.get(entry.category, TEXT_BONE)
            wrapped = wrap_text(entry.text, self.fonts.chronicle, inner_w)
            for ln in wrapped:
                visual_rows.append((ln, col, e_idx))
            visual_rows.append(("", col, -1))  # Clean breathing space between entries

        line_h = 26
        view_h = max(line_h, log_h - 14)
        total_h = len(visual_rows) * line_h
        max_scroll_px = float(max(0, total_h - view_h))
        self._log_max_scroll_px = max_scroll_px

        # When new entries append, hold the previous visual position so new lines crawl smoothly upward!
        if self._log_last_total_h > 0 and total_h > self._log_last_total_h and max_scroll_px > 0:
            delta_h = total_h - self._log_last_total_h
            self.log_scroll_px = min(max_scroll_px, self.log_scroll_px + delta_h)
        elif total_h < self._log_last_total_h:
            self.log_scroll_px = min(max_scroll_px, self.log_scroll_px)
        self._log_last_total_h = total_h

        self.log_target_px = max(0.0, min(max_scroll_px, self.log_target_px))
        self.log_scroll_px = max(0.0, min(max_scroll_px, self.log_scroll_px))
        self.log_scroll_offset = int(round(self.log_scroll_px / line_h))

        # Top content pixel currently visible inside the Chronicle pane
        top_px = max(0.0, max_scroll_px - self.log_scroll_px)
        inner_clip = pygame.Rect(self.log_rect.x + 3, self.log_rect.y + 6, self.log_rect.width - 15, view_h)
        prev_clip = surface.get_clip()
        surface.set_clip(inner_clip)

        first_row = max(0, int(top_px // line_h) - 1)
        last_row = min(len(visual_rows), int((top_px + view_h) // line_h) + 2)
        for idx in range(first_row, last_row):
            ln, col, e_idx = visual_rows[idx]
            if not ln:
                continue
            ly = int(round(self.log_rect.y + 7 + idx * line_h - top_px))
            same_prev = (idx > 0 and visual_rows[idx - 1][2] == e_idx)
            same_next = (idx + 1 < len(visual_rows) and visual_rows[idx + 1][2] == e_idx)
            bar_top = ly if same_prev else ly + 3
            bar_bot = (ly + line_h) if same_next else (ly + 22)
            pygame.draw.rect(surface, col, (self.log_rect.x + 8, bar_top, 3, max(4, bar_bot - bar_top)))
            draw_rich_line(surface, self.fonts.chronicle, ln, col, (self.log_rect.x + 17, ly))

        surface.set_clip(prev_clip)

        # Crisp Scrollbar Track & Thumb (tracks smooth pixel scroll!)
        if max_scroll_px > 0:
            track = pygame.Rect(self.log_rect.right - 9, self.log_rect.y + 8, 4, log_h - 16)
            pygame.draw.rect(surface, (28, 25, 34), track, border_radius=2)
            thumb_h = max(22, int(track.height * (view_h / max(1, total_h))))
            scroll_frac = 1.0 - (self.log_scroll_px / max(1.0, max_scroll_px))
            thumb_y = track.y + int((track.height - thumb_h) * scroll_frac)
            pygame.draw.rect(surface, BORDER_GOLD, (track.x, thumb_y, track.width, thumb_h), border_radius=2)

    def _draw_action_bar(
        self,
        surface: pygame.Surface,
        rect: pygame.Rect,
        engine: GameEngine,
        *,
        mouse_pos: tuple[int, int],
        inventory_open: bool = False,
        combat_focus_action: str | None = None,
    ) -> None:
        """Render the bottom action strip (Melee/Run/Swap in combat, Quantum, Gear, Swap, Wait, and belt consumables)."""
        from sauengard.core.inventory import pack_consumable_count, total_consumable_count

        draw_stone_panel(surface, rect, bg=(16, 14, 20), border=BORDER_IRON)
        p = engine.player
        if p is None:
            return

        y = rect.y + 14
        x = rect.x + 12

        in_gear_menu = inventory_open or (
            engine.mode == GameMode.PROMPT
            and engine.current_prompt is not None
            and engine.current_prompt.kind == "equipment"
        )

        def _belt_lbl(short: str, attr: str) -> str:
            b = int(getattr(p, attr, 0))
            pk = pack_consumable_count(p, attr)
            return f"{short} ({b}+{pk})" if pk > 0 else f"{short} ({b})"

        if engine.mode == GameMode.COMBAT:
            can_evade = (not p.has_allies()) and (engine.active_monster is not None and not engine.active_monster.is_boss)
            specs = [
                ("combat_attack", "Melee", "F", True, BLOOD_BRIGHT, 102),
                ("open_grimoire", "Quantum", "Q", p.quantum_units > 0, QUANTUM_BRIGHT, 114),
                ("combat_evade", "Evade", "E", can_evade, BORDER_IRON, 90),
                ("swap_weapon", "Swap", "X", engine.can_quick_swap_weapon(), (198, 172, 118), 88),
                ("use_h", _belt_lbl("Heal", "potions_of_healing"), "H", total_consumable_count(p, "potions_of_healing") > 0, EMERALD_OK, 110),
                ("use_g", _belt_lbl("Str", "potions_of_strength"), "G", total_consumable_count(p, "potions_of_strength") > 0, (220, 138, 70), 98),
                ("use_v", _belt_lbl("Anti", "antidotes"), "V", total_consumable_count(p, "antidotes") > 0 and p.poisoned, POISON_GREEN, 98),
                ("use_c", _belt_lbl("Elix", "elixirs"), "C", total_consumable_count(p, "elixirs") > 0 and p.necrotic, NECRO_PURPLE, 96),
            ]
        elif engine.mode == GameMode.EXPLORING or (in_gear_menu and not p.in_town):
            from sauengard.core.inventory import camp_kit_count as _hud_camp_kits

            kits_n = _hud_camp_kits(p)
            can_camp, _camp_reason = engine.can_camp_here()
            specs = [
                ("open_grimoire", "Quantum", "Q", (not in_gear_menu) and p.quantum_units > 0, QUANTUM_BRIGHT, 98),
                ("open_equip", "Gear", "I", True, BORDER_GOLD, 76),
                ("open_camp", f"Camp ({kits_n})", "R", (not in_gear_menu) and can_camp, (226, 146, 72), 98),
                ("swap_weapon", "Swap", "X", (not in_gear_menu) and engine.can_quick_swap_weapon(), (198, 172, 118), 76),
                ("wait_turn", "Wait", "Spc", not in_gear_menu, BORDER_IRON, 78),
                ("use_h", _belt_lbl("Heal", "potions_of_healing"), "H", (not in_gear_menu) and total_consumable_count(p, "potions_of_healing") > 0, EMERALD_OK, 98),
                ("use_g", _belt_lbl("Str", "potions_of_strength"), "G", (not in_gear_menu) and total_consumable_count(p, "potions_of_strength") > 0, (220, 138, 70), 86),
                ("use_v", _belt_lbl("Anti", "antidotes"), "V", (not in_gear_menu) and total_consumable_count(p, "antidotes") > 0 and p.poisoned, POISON_GREEN, 86),
                ("use_c", _belt_lbl("Elix", "elixirs"), "C", (not in_gear_menu) and total_consumable_count(p, "elixirs") > 0 and p.necrotic, NECRO_PURPLE, 84),
                ("use_p", _belt_lbl("Reprieve", "town_portals"), "P", (not in_gear_menu) and total_consumable_count(p, "town_portals") > 0, (118, 206, 238), 108),
            ]
        elif engine.mode == GameMode.TOWN or (in_gear_menu and p.in_town):
            specs = [
                ("open_equip", "Gear", "I", True, BORDER_GOLD, 92),
                ("swap_weapon", "Swap", "X", (not in_gear_menu) and engine.can_quick_swap_weapon(), (198, 172, 118), 92),
                ("open_bestiary", "Bestiary", "F", not in_gear_menu, (186, 152, 92), 120),
            ]
            # Draw the global utility buttons then a clean walkable-town guidance note
            bx = rect.x + 10
            for aid, lbl, hk, en, acc, bw in specs:
                btn = UIButton(pygame.Rect(bx, y, bw, 38), aid, lbl, enabled=en, hotkey=hk, accent=acc)
                self.buttons.append(btn)
                draw_button(surface, btn, self.fonts, mouse_pos)
                bx += bw + 8
            if in_gear_menu:
                hint_candidates = (
                    "Click Gear again or press Esc to return to Fieldenberg",
                    "Press Esc or [I] to return to Fieldenberg",
                )
            else:
                hint_candidates = (
                    "WASD / Arrows or Click any Building, NPC, or Portal   •   Tab: Map",
                    "WASD / Arrows or Click any Building, NPC, or Portal",
                    "WASD / Arrows or Click to explore Fieldenberg",
                    "WASD / Arrows or Click to walk",
                )
            avail_hint_w = max(80, rect.right - bx - 18)
            hint_txt = hint_candidates[-1]
            for cand in hint_candidates:
                if self.fonts.small.size(cand)[0] <= avail_hint_w:
                    hint_txt = cand
                    break
            hint = self.fonts.small.render(hint_txt, True, TEXT_MUTED)
            surface.blit(hint, (bx + 10, rect.y + 23))
            return
        else:
            if engine.mode == GameMode.PROMPT:
                hint_txt = "Click an option above   •   Esc = Back / Menu   •   M = Global Instant Mute"
            else:
                hint_txt = "WASD / Arrows or Left-Click to explore   •   M = Global Instant Mute"
            hint = self.fonts.small.render(hint_txt, True, TEXT_MUTED)
            surface.blit(hint, (x, rect.y + 23))
            return

        gap = 6
        avail_w = max(200, rect.width - 20 - gap * (len(specs) - 1))
        total_w = sum(s[5] for s in specs)
        scale = min(1.0, avail_w / max(1, total_w))

        x = rect.x + 10
        for aid, lbl, hk, en, acc, raw_bw in specs:
            bw = max(62, int(round(raw_bw * scale)))
            if x + bw > rect.right - 8:
                bw = max(56, rect.right - 8 - x)
            btn = UIButton(pygame.Rect(x, y, bw, 38), aid, lbl, enabled=en, hotkey=hk, accent=acc)
            self.buttons.append(btn)
            is_foc = (engine.mode == GameMode.COMBAT and combat_focus_action == aid and en)
            draw_button(surface, btn, self.fonts, mouse_pos, focused=is_foc)
            x += bw + gap
