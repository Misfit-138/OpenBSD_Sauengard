"""Cohesive grimdark HUD: Hero Sheet, 6-Stat Grid, Allies, Monster Card, Location Strip, & Chronicle Log."""

from __future__ import annotations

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
    draw_stone_panel,
    draw_text_shadow,
    wrap_text,
)


class GameHUD:
    """Renders the top bar, right Hero/Chronicle sidebar, viewport location strip, and action bar."""

    def __init__(self, fonts: FontSet, assets: AssetManager) -> None:
        self.fonts = fonts
        self.assets = assets
        self.buttons: list[UIButton] = []
        self.log_scroll_offset: int = 0
        self.log_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)

    def scroll_log(self, delta_lines: int) -> None:
        self.log_scroll_offset = max(0, min(300, self.log_scroll_offset + delta_lines))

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
        mouse_pos: tuple[int, int],
    ) -> pygame.Rect:
        """Draw the cohesive HUD chrome and return the central dungeon viewport Rect."""
        self.buttons.clear()
        top_h = 44
        bottom_h = 66
        sidebar_w = min(430, max(360, int(screen_w * 0.33)))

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
            mouse_pos=mouse_pos,
        )
        self._draw_sidebar(surface, side_rect, engine)
        self._draw_action_bar(surface, bot_rect, engine, mouse_pos=mouse_pos)
        return viewport

    def draw_location_banner(self, surface: pygame.Surface, viewport: pygame.Rect, engine: GameEngine) -> None:
        """Draw a sleek translucent room/passage strip along the bottom edge of the dungeon viewport."""
        if not engine.current_location_note or engine.mode != GameMode.EXPLORING:
            return
        # Top bar already shows Biome + (x, y), so strip the redundant bracket prefix for cleaner prose
        note = engine.current_location_note
        if note.startswith("[") and "] " in note:
            note = note.split("] ", 1)[1]
        lines = wrap_text(note, self.fonts.small, viewport.width - 46)[:2]
        bar_h = 16 + len(lines) * 21
        bar_rect = pygame.Rect(viewport.x + 10, viewport.bottom - bar_h - 8, viewport.width - 20, bar_h)
        ov = pygame.Surface(bar_rect.size, pygame.SRCALPHA)
        ov.fill((14, 12, 19, 224))
        surface.blit(ov, bar_rect.topleft)
        pygame.draw.rect(surface, BORDER_IRON, bar_rect, 1, border_radius=4)
        pygame.draw.rect(surface, BORDER_GOLD, (bar_rect.x + 1, bar_rect.y + 4, 3, bar_rect.height - 8), border_radius=1)
        ly = bar_rect.y + 7
        for ln in lines:
            surface.blit(self.fonts.small.render(ln, True, TEXT_BONE), (bar_rect.x + 14, ly))
            ly += 21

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
        mouse_pos: tuple[int, int],
    ) -> None:
        draw_stone_panel(surface, rect, bg=(15, 13, 19), border=BORDER_IRON)
        p = engine.player

        # Right-to-left utility buttons: [Esc MENU] [F11 FULL/WIN] [M MUTE] [Tab MAP]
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

        if p is not None and not p.in_town:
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
            if p.in_town:
                loc = "Town of Fieldenberg"
            elif engine.floor is not None:
                loc = f"{engine.floor.name}  ({p.x}, {p.y})" if not engine.floor.is_pit else engine.floor.name
            else:
                loc = f"Depth {p.dungeon_level}"

            brand_surf = draw_text_shadow(surface, self.fonts.heading, "SAUENGARD", TEXT_GOLD, (16, rect.y + 9))
            loc_x = 16 + brand_surf.get_width() + 14
            loc_surf = draw_text_shadow(surface, self.fonts.body_bold, f"•   {loc}", TEXT_BONE, (loc_x, rect.y + 12))
            title_right = loc_x + loc_surf.get_width()

            # Right-aligned gold & kills summary positioned cleanly clear of utility buttons & title
            stats_txt = f"Gold: {p.gold} GP   |   Foes Slain: {p.vanquished_foes}"
            st_surf = self.fonts.small_bold.render(stats_txt, True, TEXT_GOLD)
            stats_x = cursor_x - 16 - st_surf.get_width()
            if stats_x > title_right + 16:
                surface.blit(st_surf, (stats_x, rect.y + 13))

    def _draw_sidebar(self, surface: pygame.Surface, rect: pygame.Rect, engine: GameEngine) -> None:
        draw_stone_panel(surface, rect, bg=PANEL_DARK, border=BORDER_IRON, ornate=True)
        p = engine.player
        if p is None:
            return

        x = rect.x + 14
        w = rect.width - 28
        y = rect.y + 10

        # Hero Identity Header (Misfits display name + Gothica subtitle)
        draw_text_shadow(surface, self.fonts.heading, p.name, TEXT_GOLD, (x, y))
        lvl_txt = f"Lv {p.level} ({p.level}d{p.hit_dice})  •  QLv {p.quantum_level}  •  AC {p.armor_class}  •  XP {p.experience}"
        surface.blit(self.fonts.small.render(lvl_txt, True, TEXT_SOFT), (x, y + 28))
        y += 52

        # Glossy Beveled HP & Quantum Resource Bars
        hp_fill = OVERAGE_GLOW if p.hit_points > p.maximum_hit_points else BLOOD_RED
        draw_resource_bar(
            surface,
            pygame.Rect(x, y, w, 24),
            p.hit_points,
            p.maximum_hit_points,
            bg_color=BLOOD_DARK,
            fill_color=hp_fill,
            label=f"HP   {p.hit_points} / {p.maximum_hit_points}",
            font=self.fonts.small_bold,
        )
        y += 30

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
        y += 28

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
        y += card_h * 2 + 12

        # Compact Gear Line
        gear_line = f"{p.wielded_weapon.name} (+{p.wielded_weapon.damage_bonus}/+{p.wielded_weapon.to_hit_bonus})  •  {p.armor.name}"
        surface.blit(self.fonts.small.render(gear_line[:52], True, TEXT_SOFT), (x, y))
        y += 20

        # Status & Ring Pills
        badges: list[tuple[str, tuple[int, int, int]]] = []
        if p.poisoned:
            badges.append((f"POISON {p.poisoned_turns}/{p.dot_turns}", POISON_GREEN))
        if p.necrotic:
            badges.append((f"NECRO {p.necrotic_turns}/{p.dot_turns}", NECRO_PURPLE))
        if p.quantum_strength_effect:
            badges.append(("Q-STR 2x", BLOOD_BRIGHT))
        elif p.potion_of_strength_effect:
            badges.append(("P-STR 1.33x", (238, 158, 76)))
        if p.protection_effect:
            badges.append((f"PROT +{p.protection_effect_value}", TEXT_GOLD))
        if p.ring_of_reg.regenerate > 0:
            badges.append((f"REGEN +{p.ring_of_reg.regenerate}", EMERALD_OK))
        if p.ring_of_prot.protect > 0:
            badges.append((f"RING +{p.ring_of_prot.protect}", QUANTUM_BRIGHT))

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

        # Active Enemy Combat Card
        if engine.mode == GameMode.COMBAT and engine.active_monster is not None:
            m = engine.active_monster
            m_rows: list[tuple[str, tuple[int, int, int]]] = [
                (f"Challenge Lv {m.level}   •   AC {m.armor_class}   •   {m.number_of_hd}d{m.hit_dice}", TEXT_BONE)
            ]
            if m.immunities:
                m_rows.append(("Immune: " + ", ".join(m.immunities), (235, 130, 130)))
            if m.resistances:
                m_rows.append(("Resist: " + ", ".join(m.resistances), (235, 185, 110)))
            if m.vulnerabilities:
                m_rows.append(("Vulnerable: " + ", ".join(m.vulnerabilities), EMERALD_OK))

            plate_h = 34 + len(m_rows) * 19
            plate = pygame.Rect(x, y, w, plate_h)
            draw_stone_panel(surface, plate, bg=(36, 15, 20), border=BLOOD_BRIGHT)
            hdr_txt = f"{m.display_name}{'  [UNDEAD]' if m.undead else ''}"
            draw_text_shadow(surface, self.fonts.body_bold, hdr_txt, BLOOD_BRIGHT, (x + 10, y + 7))
            my = y + 30
            for txt, col in m_rows:
                surface.blit(self.fonts.small.render(txt[:48], True, col), (x + 10, my))
                my += 19
            y += plate_h + 10

        draw_divider(surface, x, y + 2, w)
        y += 10
        surface.blit(self.fonts.micro.render("CHRONICLE  (scroll with mouse wheel)", True, TEXT_MUTED), (x, y))
        y += 18

        # High-Legibility Chronicle Log (14px sans, 20px line height, 7px entry gap, left accent stripe)
        log_h = max(100, rect.bottom - y - 12)
        self.log_rect = pygame.Rect(x, y, w, log_h)
        draw_stone_panel(surface, self.log_rect, bg=PANEL_INNER, border=BORDER_IRON)

        inner_w = w - 28  # Reserve room for left accent bar & right scrollbar
        # Flatten entries into visual rows carrying entry index + category color
        # (entry_id == -1 denotes a blank separator row between distinct log entries)
        visual_rows: list[tuple[str, tuple[int, int, int], int]] = []
        for e_idx, entry in enumerate(engine.log_history[-80:]):
            col = LOG_COLORS.get(entry.category, TEXT_BONE)
            wrapped = wrap_text(entry.text, self.fonts.small, inner_w)
            for ln in wrapped:
                visual_rows.append((ln, col, e_idx))
            visual_rows.append(("", col, -1))  # Clean breathing space between entries

        line_h = 22
        max_visible = max(1, (log_h - 14) // line_h)
        max_scroll = max(0, len(visual_rows) - max_visible)
        self.log_scroll_offset = min(self.log_scroll_offset, max_scroll)

        end_idx = len(visual_rows) - self.log_scroll_offset
        start_idx = max(0, end_idx - max_visible)
        visible_slice = visual_rows[start_idx:end_idx]
        ly = self.log_rect.y + 8
        for i, (ln, col, e_idx) in enumerate(visible_slice):
            if ln:
                # Draw one continuous 3px category accent bar spanning the entire log entry
                same_prev = (i > 0 and visible_slice[i - 1][2] == e_idx)
                same_next = (i + 1 < len(visible_slice) and visible_slice[i + 1][2] == e_idx)
                bar_top = ly if same_prev else ly + 3
                bar_bot = (ly + line_h) if same_next else (ly + 18)
                pygame.draw.rect(surface, col, (self.log_rect.x + 8, bar_top, 3, max(4, bar_bot - bar_top)))
                surface.blit(self.fonts.small.render(ln, True, col), (self.log_rect.x + 17, ly))
            ly += line_h

        # Crisp Scrollbar Track & Thumb
        if max_scroll > 0:
            track = pygame.Rect(self.log_rect.right - 9, self.log_rect.y + 8, 4, log_h - 16)
            pygame.draw.rect(surface, (28, 25, 34), track, border_radius=2)
            thumb_h = max(22, int(track.height * (max_visible / max(1, len(visual_rows)))))
            scroll_frac = 1.0 - (self.log_scroll_offset / max(1, max_scroll))
            thumb_y = track.y + int((track.height - thumb_h) * scroll_frac)
            pygame.draw.rect(surface, BORDER_GOLD, (track.x, thumb_y, track.width, thumb_h), border_radius=2)

    def _draw_action_bar(
        self,
        surface: pygame.Surface,
        rect: pygame.Rect,
        engine: GameEngine,
        *,
        mouse_pos: tuple[int, int],
    ) -> None:
        draw_stone_panel(surface, rect, bg=(16, 14, 20), border=BORDER_IRON)
        p = engine.player
        if p is None:
            return

        y = rect.y + 14
        x = rect.x + 12

        if engine.mode == GameMode.COMBAT:
            can_evade = (not p.has_allies()) and (engine.active_monster is not None and not engine.active_monster.is_boss)
            specs = [
                ("combat_attack", "Melee", "F", True, BLOOD_BRIGHT, 108),
                ("open_grimoire", "Quantum", "Q", p.quantum_units > 0, QUANTUM_BRIGHT, 120),
                ("combat_evade", "Evade", "E", can_evade, BORDER_IRON, 98),
                ("use_h", f"Heal ({p.potions_of_healing})", "H", p.potions_of_healing > 0, EMERALD_OK, 114),
                ("use_g", f"Str ({p.potions_of_strength})", "G", p.potions_of_strength > 0, (220, 138, 70), 100),
                ("use_v", f"Anti ({p.antidotes})", "V", p.antidotes > 0 and p.poisoned, POISON_GREEN, 102),
                ("use_c", f"Elix ({p.elixirs})", "C", p.elixirs > 0 and p.necrotic, NECRO_PURPLE, 100),
            ]
        elif engine.mode == GameMode.EXPLORING:
            specs = [
                ("open_grimoire", "Quantum", "Q", p.quantum_units > 0, QUANTUM_BRIGHT, 116),
                ("open_equip", "Gear", "I", True, BORDER_GOLD, 92),
                ("wait_turn", "Wait", "Spc", True, BORDER_IRON, 98),
                ("use_h", f"Heal ({p.potions_of_healing})", "H", p.potions_of_healing > 0, EMERALD_OK, 108),
                ("use_g", f"Str ({p.potions_of_strength})", "G", p.potions_of_strength > 0, (220, 138, 70), 96),
                ("use_v", f"Anti ({p.antidotes})", "V", p.antidotes > 0 and p.poisoned, POISON_GREEN, 98),
                ("use_c", f"Elix ({p.elixirs})", "C", p.elixirs > 0 and p.necrotic, NECRO_PURPLE, 96),
                ("use_p", f"Portal ({p.town_portals})", "P", p.town_portals > 0, (118, 206, 238), 116),
            ]
        else:
            if engine.mode == GameMode.TOWN:
                hint_txt = "Click a destination or press its hotkey (E / T / B / C / I / S)   •   M = Global Instant Mute"
            elif engine.mode == GameMode.PROMPT:
                hint_txt = "Click an option above or press its hotkey   •   M = Global Instant Mute"
            else:
                hint_txt = "WASD / Arrows or Left-Click to explore (4-way cardinal)   •   M = Global Instant Mute"
            hint = self.fonts.small.render(hint_txt, True, TEXT_MUTED)
            surface.blit(hint, (x, rect.y + 23))
            return

        for aid, lbl, hk, en, acc, bw in specs:
            if x + bw > rect.right - 8:
                break
            btn = UIButton(pygame.Rect(x, y, bw, 38), aid, lbl, enabled=en, hotkey=hk, accent=acc)
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            x += bw + 7
