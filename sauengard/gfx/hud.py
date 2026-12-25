"""Grimdark HUD: Hero stats, HP/Quantum bars, allies, monster plate, action bar, & scrollable log."""

from __future__ import annotations

import pygame

from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.ui_theme import (
    BLOOD_BRIGHT,
    BLOOD_RED,
    BORDER_GOLD,
    BORDER_IRON,
    LOG_COLORS,
    NECRO_PURPLE,
    OVERAGE_GLOW,
    PANEL_DARK,
    PANEL_INNER,
    POISON_GREEN,
    QUANTUM_BRIGHT,
    QUANTUM_VIOLET,
    TEXT_BONE,
    TEXT_GOLD,
    TEXT_MUTED,
    FontSet,
    UIButton,
    draw_button,
    draw_stone_panel,
    wrap_text,
)


class GameHUD:
    """Renders the top status bar, right-side character/log panel, and bottom action bar."""

    def __init__(self, fonts: FontSet, assets: AssetManager) -> None:
        self.fonts = fonts
        self.assets = assets
        self.buttons: list[UIButton] = []
        self.log_scroll_offset: int = 0  # lines scrolled up from bottom (0 = newest)
        self.log_rect: pygame.Rect = pygame.Rect(0, 0, 1, 1)

    def scroll_log(self, delta_lines: int) -> None:
        self.log_scroll_offset = max(0, min(180, self.log_scroll_offset + delta_lines))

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
        mouse_pos: tuple[int, int],
    ) -> pygame.Rect:
        """Draw the complete HUD and return the central dungeon viewport Rect."""
        self.buttons.clear()
        top_h = 40
        bottom_h = 68
        sidebar_w = min(380, max(310, int(screen_w * 0.30)))

        viewport = pygame.Rect(0, top_h, screen_w - sidebar_w, screen_h - top_h - bottom_h)
        top_rect = pygame.Rect(0, 0, screen_w, top_h)
        side_rect = pygame.Rect(screen_w - sidebar_w, top_h, sidebar_w, screen_h - top_h)
        bot_rect = pygame.Rect(0, screen_h - bottom_h, screen_w - sidebar_w, bottom_h)

        self._draw_top_bar(surface, top_rect, engine, muted=muted, show_automap=show_automap, mouse_pos=mouse_pos)
        self._draw_sidebar(surface, side_rect, engine)
        self._draw_action_bar(surface, bot_rect, engine, mouse_pos=mouse_pos)
        return viewport

    def _draw_top_bar(
        self,
        surface: pygame.Surface,
        rect: pygame.Rect,
        engine: GameEngine,
        *,
        muted: bool,
        show_automap: bool,
        mouse_pos: tuple[int, int],
    ) -> None:
        draw_stone_panel(surface, rect, bg=(16, 14, 20), border=BORDER_IRON)
        p = engine.player
        if p is not None:
            if p.in_town:
                loc = "Town of Fieldenberg"
            elif engine.floor is not None:
                loc = f"{engine.floor.name}  ({p.x}, {p.y})" if not engine.floor.is_pit else engine.floor.name
            else:
                loc = f"Depth {p.dungeon_level}"
            title_surf = self.fonts.body_bold.render(f"SAUENGARD  |  {loc}", True, TEXT_GOLD)
            surface.blit(title_surf, (14, rect.y + 10))

            gp_surf = self.fonts.small_bold.render(f"Gold: {p.gold} GP   Foes Slain: {p.vanquished_foes}", True, TEXT_BONE)
            surface.blit(gp_surf, (rect.right - 465, rect.y + 12))

        # Global Instant Mute Button (works in every mode!)
        mute_btn = UIButton(
            rect=pygame.Rect(rect.right - 118, rect.y + 6, 108, 28),
            action_id="toggle_mute",
            label="UNMUTE" if muted else "MUTE",
            hotkey="M",
            accent=BLOOD_BRIGHT if muted else BORDER_IRON,
        )
        self.buttons.append(mute_btn)
        draw_button(surface, mute_btn, self.fonts, mouse_pos)

        if p is not None and not p.in_town:
            map_btn = UIButton(
                rect=pygame.Rect(rect.right - 246, rect.y + 6, 120, 28),
                action_id="toggle_map",
                label="MAP ON" if show_automap else "MAP",
                hotkey="Tab",
                accent=BORDER_GOLD if show_automap else BORDER_IRON,
            )
            self.buttons.append(map_btn)
            draw_button(surface, map_btn, self.fonts, mouse_pos)

    def _draw_sidebar(self, surface: pygame.Surface, rect: pygame.Rect, engine: GameEngine) -> None:
        draw_stone_panel(surface, rect, bg=PANEL_DARK, border=BORDER_IRON)
        p = engine.player
        if p is None:
            return

        x = rect.x + 12
        w = rect.width - 24
        y = rect.y + 10

        # Hero Identity & Level
        header = self.fonts.heading.render(f"{p.name}", True, TEXT_GOLD)
        surface.blit(header, (x, y))
        y += 24
        sub = self.fonts.small.render(
            f"Level {p.level} ({p.level}d{p.hit_dice})  |  QLv {p.quantum_level}  |  AC {p.armor_class}  |  XP {p.experience}",
            True,
            TEXT_BONE,
        )
        surface.blit(sub, (x, y))
        y += 22

        # HP Bar (with golden glow when player has fountain HP overage!)
        hp_ratio = max(0.0, min(1.0, p.hit_points / max(1, p.maximum_hit_points)))
        hp_rect = pygame.Rect(x, y, w, 20)
        pygame.draw.rect(surface, (28, 12, 16), hp_rect, border_radius=3)
        fill_col = OVERAGE_GLOW if p.hit_points > p.maximum_hit_points else BLOOD_RED
        pygame.draw.rect(surface, fill_col, (x, y, int(w * hp_ratio), 20), border_radius=3)
        pygame.draw.rect(surface, BORDER_IRON, hp_rect, 1, border_radius=3)
        hp_lbl = self.fonts.small_bold.render(f"HP: {p.hit_points} / {p.maximum_hit_points}", True, TEXT_BONE)
        surface.blit(hp_lbl, (x + 8, y + 2))
        y += 25

        # Quantum Units Bar
        qu_ratio = max(0.0, min(1.0, p.quantum_units / max(1, p.maximum_quantum_units)))
        qu_rect = pygame.Rect(x, y, w, 18)
        pygame.draw.rect(surface, (20, 14, 34), qu_rect, border_radius=3)
        pygame.draw.rect(surface, QUANTUM_VIOLET, (x, y, int(w * qu_ratio), 18), border_radius=3)
        pygame.draw.rect(surface, BORDER_IRON, qu_rect, 1, border_radius=3)
        qu_lbl = self.fonts.small_bold.render(f"Quantum Units: {p.quantum_units} / {p.maximum_quantum_units}", True, TEXT_BONE)
        surface.blit(qu_lbl, (x + 8, y + 1))
        y += 24

        # Core 6 Ability Scores (compact 2-row grid)
        stat_row1 = f"STR {p.strength}({p.strength_modifier:+d})  DEX {p.dexterity}({p.dexterity_modifier:+d})  CON {p.constitution}({p.constitution_modifier:+d})"
        stat_row2 = f"INT {p.intelligence}({p.intelligence_modifier:+d})  WIS {p.wisdom}({p.wisdom_modifier:+d})  CHA {p.charisma}({p.charisma_modifier:+d})"
        surface.blit(self.fonts.mono.render(stat_row1, True, TEXT_MUTED), (x, y))
        y += 16
        surface.blit(self.fonts.mono.render(stat_row2, True, TEXT_MUTED), (x, y))
        y += 18

        # Equipped summary
        wpn = self.fonts.small.render(f"Weapon: {p.wielded_weapon.summary()}", True, TEXT_BONE)
        arm = self.fonts.small.render(f"Armor: {p.armor.name} | Shd: {p.shield.name}", True, TEXT_MUTED)
        surface.blit(wpn, (x, y))
        y += 16
        surface.blit(arm, (x, y))
        y += 18

        # Active Buff / Affliction Badges
        badges: list[tuple[str, tuple[int, int, int]]] = []
        if p.poisoned:
            badges.append((f"POISON {p.poisoned_turns}/{p.dot_turns}", POISON_GREEN))
        if p.necrotic:
            badges.append((f"NECROTIC {p.necrotic_turns}/{p.dot_turns}", NECRO_PURPLE))
        if p.quantum_strength_effect:
            badges.append(("Q-STR 2x", BLOOD_BRIGHT))
        elif p.potion_of_strength_effect:
            badges.append(("P-STR 1.33x", (235, 155, 75)))
        if p.protection_effect:
            badges.append((f"PROT +{p.protection_effect_value}", TEXT_GOLD))
        if p.ring_of_reg.regenerate > 0:
            badges.append((f"REGEN +{p.ring_of_reg.regenerate}", (110, 215, 130)))
        if p.ring_of_prot.protect > 0:
            badges.append((f"RING +{p.ring_of_prot.protect}", QUANTUM_BRIGHT))

        if badges:
            bx = x
            for text, col in badges:
                bw = self.fonts.small_bold.size(text)[0] + 10
                if bx + bw > x + w:
                    bx = x
                    y += 20
                pill = pygame.Rect(bx, y, bw, 18)
                pygame.draw.rect(surface, (32, 28, 38), pill, border_radius=3)
                pygame.draw.rect(surface, col, pill, 1, border_radius=3)
                surface.blit(self.fonts.small_bold.render(text, True, col), (bx + 5, y + 1))
                bx += bw + 6
            y += 24

        # Recruited Allies (Bug 5 fixed: renders every active ally independently!)
        allies = p.active_allies()
        if allies:
            surface.blit(self.fonts.small_bold.render("ALLIES:", True, TEXT_GOLD), (x, y))
            y += 17
            for ally in allies:
                st_txt = "RETREATING" if ally.retreating else f"HP {ally.hit_points}/{ally.maximum_hit_points}  AC {ally.armor_class}"
                col = TEXT_MUTED if ally.retreating else TEXT_BONE
                surface.blit(self.fonts.small.render(f"  {ally.name}: {st_txt}", True, col), (x, y))
                y += 16
            y += 4

        # Active Combat Monster Plate (preserves original rule: shows AC/HD/tags, hides raw HP)
        if engine.mode == GameMode.COMBAT and engine.active_monster is not None:
            m = engine.active_monster
            m_lines = [
                f"{m.display_name}{' [UNDEAD]' if m.undead else ''}",
                f"Challenge Lv {m.level}  |  AC {m.armor_class}  |  {m.number_of_hd}d{m.hit_dice}",
            ]
            if m.immunities:
                m_lines.append("Imm: " + ", ".join(m.immunities))
            if m.resistances:
                m_lines.append("Res: " + ", ".join(m.resistances))
            if m.vulnerabilities:
                m_lines.append("Vuln: " + ", ".join(m.vulnerabilities))

            plate_h = 14 + len(m_lines) * 16
            plate = pygame.Rect(x, y, w, plate_h)
            draw_stone_panel(surface, plate, bg=(36, 16, 22), border=BLOOD_BRIGHT)
            my = y + 7
            for idx, line in enumerate(m_lines):
                c = BLOOD_BRIGHT if idx == 0 else TEXT_BONE
                fnt = self.fonts.small_bold if idx == 0 else self.fonts.small
                surface.blit(fnt.render(line[:48], True, c), (x + 8, my))
                my += 16
            y += plate_h + 8

        # Scrollable Combat & Adventure Log
        log_h = max(80, rect.bottom - y - 10)
        self.log_rect = pygame.Rect(x, y, w, log_h)
        draw_stone_panel(surface, self.log_rect, bg=PANEL_INNER, border=BORDER_IRON)

        wrapped_rows: list[tuple[str, tuple[int, int, int]]] = []
        for entry in engine.log_history[-100:]:
            col = LOG_COLORS.get(entry.category, TEXT_BONE)
            for ln in wrap_text(entry.text, self.fonts.small, w - 18):
                wrapped_rows.append((ln, col))

        line_h = 17
        max_visible = max(1, (log_h - 14) // line_h)
        max_scroll = max(0, len(wrapped_rows) - max_visible)
        self.log_scroll_offset = min(self.log_scroll_offset, max_scroll)

        end_idx = len(wrapped_rows) - self.log_scroll_offset
        start_idx = max(0, end_idx - max_visible)
        ly = self.log_rect.y + 7
        for ln, col in wrapped_rows[start_idx:end_idx]:
            surface.blit(self.fonts.small.render(ln, True, col), (self.log_rect.x + 8, ly))
            ly += line_h

        if self.log_scroll_offset > 0:
            ind = self.fonts.small.render(f"▲ scrolled +{self.log_scroll_offset}", True, TEXT_GOLD)
            surface.blit(ind, (self.log_rect.right - ind.get_width() - 8, self.log_rect.y + 4))

    def _draw_action_bar(
        self,
        surface: pygame.Surface,
        rect: pygame.Rect,
        engine: GameEngine,
        *,
        mouse_pos: tuple[int, int],
    ) -> None:
        draw_stone_panel(surface, rect, bg=(18, 16, 22), border=BORDER_IRON)
        p = engine.player
        if p is None:
            return

        y = rect.y + 16
        x = rect.x + 12

        if engine.mode == GameMode.COMBAT:
            can_evade = (not p.has_allies()) and (engine.active_monster is not None and not engine.active_monster.is_boss)
            specs = [
                ("combat_attack", "MELEE", "F", True, BLOOD_BRIGHT, 108),
                ("open_grimoire", "QUANTUM", "Q", p.quantum_units > 0, QUANTUM_BRIGHT, 122),
                ("combat_evade", "EVADE", "E", can_evade, BORDER_IRON, 98),
                ("use_h", f"Heal({p.potions_of_healing})", "H", p.potions_of_healing > 0, (95, 190, 115), 104),
                ("use_g", f"Str({p.potions_of_strength})", "G", p.potions_of_strength > 0, (215, 130, 65), 94),
                ("use_v", f"Anti({p.antidotes})", "V", p.antidotes > 0 and p.poisoned, POISON_GREEN, 96),
                ("use_c", f"Elix({p.elixirs})", "C", p.elixirs > 0 and p.necrotic, NECRO_PURPLE, 94),
            ]
        elif engine.mode == GameMode.EXPLORING:
            specs = [
                ("open_grimoire", "QUANTUM", "Q", p.quantum_units > 0, QUANTUM_BRIGHT, 118),
                ("open_equip", "GEAR", "I", True, BORDER_GOLD, 90),
                ("wait_turn", "WAIT", "Spc", True, BORDER_IRON, 104),
                ("use_h", f"Heal({p.potions_of_healing})", "H", p.potions_of_healing > 0, (95, 190, 115), 98),
                ("use_g", f"Str({p.potions_of_strength})", "G", p.potions_of_strength > 0, (215, 130, 65), 90),
                ("use_v", f"Anti({p.antidotes})", "V", p.antidotes > 0 and p.poisoned, POISON_GREEN, 92),
                ("use_c", f"Elix({p.elixirs})", "C", p.elixirs > 0 and p.necrotic, NECRO_PURPLE, 90),
                ("use_p", f"Portal({p.town_portals})", "P", p.town_portals > 0, (110, 200, 235), 112),
            ]
        else:
            hint = self.fonts.small.render("WASD / Arrows or Left-Click to move (4-way cardinal)  |  M = Global Mute", True, TEXT_MUTED)
            surface.blit(hint, (x, rect.y + 24))
            return

        for aid, lbl, hk, en, acc, bw in specs:
            if x + bw > rect.right - 8:
                break
            btn = UIButton(pygame.Rect(x, y, bw, 36), aid, lbl, enabled=en, hotkey=hk, accent=acc)
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            x += bw + 8
