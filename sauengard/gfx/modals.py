"""Graphical overlays & modals: Title/CharCreate, Town Hub, Quantum Grimoire, Prompts, & Cutscenes."""

from __future__ import annotations

from pathlib import Path

import pygame

from sauengard.core.engine import GameEngine
from sauengard.core.events import CutscenePayload, GameMode, PendingPrompt
from sauengard.core.save_load import list_saves
from sauengard.core.spells import can_cast_spell
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.ui_theme import (
    BG_ABYSS,
    BLOOD_BRIGHT,
    BORDER_GOLD,
    BORDER_IRON,
    PANEL_DARK,
    PANEL_INNER,
    QUANTUM_BRIGHT,
    TEXT_BONE,
    TEXT_GOLD,
    TEXT_MUTED,
    FontSet,
    UIButton,
    draw_button,
    draw_stone_panel,
    wrap_text,
)


class ModalRenderer:
    """Draws full-screen screens and centered gothic modals, collecting clickable buttons."""

    def __init__(self, fonts: FontSet, assets: AssetManager) -> None:
        self.fonts = fonts
        self.assets = assets
        self.buttons: list[UIButton] = []

        # Grimoire UI state
        self.grimoire_open: bool = False
        self.grimoire_tier: int = 1
        self.hovered_spell_desc: str = ""

        # Title / Character creation input state
        self.name_input: str = ""
        self.custom_stats_mode: bool = False
        self.stat_pool: list[int] = [15, 14, 13, 12, 10, 9]
        self.stat_order: tuple[str, ...] = ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma")
        self.assigned_stats: dict[str, int] = {}

        # Cutscene scroll
        self.cutscene_scroll: int = 0

    def button_at(self, pos: tuple[int, int]) -> UIButton | None:
        for btn in self.buttons:
            if btn.enabled and btn.rect.collidepoint(pos):
                return btn
        return None

    def reset_char_create(self, data_defaults: list[int]) -> None:
        self.custom_stats_mode = False
        self.stat_pool = list(data_defaults)
        self.assigned_stats = {}

    # -----------------------------------------------------------------------
    # 1. Title & Character Creation Screen
    # -----------------------------------------------------------------------

    def draw_title_screen(
        self,
        surface: pygame.Surface,
        engine: GameEngine,
        *,
        muted: bool,
        mouse_pos: tuple[int, int],
    ) -> None:
        self.buttons.clear()
        w, h = surface.get_size()
        surface.fill(BG_ABYSS)

        # Optional grimdark splash backdrop
        art = self.assets.get_artwork("cutscene.title_splash", w, h)
        if art is not None:
            surface.blit(art, ((w - art.get_width()) // 2, (h - art.get_height()) // 2))
            shade = pygame.Surface((w, h), pygame.SRCALPHA)
            shade.fill((8, 6, 10, 175))
            surface.blit(shade, (0, 0))

        # Global mute button top-right
        mute_btn = UIButton(pygame.Rect(w - 124, 14, 110, 30), "toggle_mute", "UNMUTE" if muted else "MUTE", hotkey="M")
        self.buttons.append(mute_btn)
        draw_button(surface, mute_btn, self.fonts, mouse_pos)

        # Centered gothic title frame
        box = pygame.Rect((w - 640) // 2, max(40, (h - 540) // 2), 640, 520)
        draw_stone_panel(surface, box, bg=(18, 15, 22), border=BORDER_GOLD)

        title = self.fonts.title.render("S A U E N G A R D", True, TEXT_GOLD)
        sub = self.fonts.body.render("Grimdark 2.5D Spiritual Successor to Telengard", True, TEXT_MUTED)
        surface.blit(title, (box.centerx - title.get_width() // 2, box.y + 22))
        surface.blit(sub, (box.centerx - sub.get_width() // 2, box.y + 62))

        y = box.y + 104
        # Hero Name Input Field
        surface.blit(self.fonts.body_bold.render("Hero Name (type 3+ letters):", True, TEXT_BONE), (box.x + 36, y))
        y += 24
        inp_rect = pygame.Rect(box.x + 36, y, box.width - 72, 34)
        pygame.draw.rect(surface, PANEL_INNER, inp_rect, border_radius=3)
        pygame.draw.rect(surface, BORDER_GOLD, inp_rect, 2, border_radius=3)
        display_name = self.name_input + "_"
        surface.blit(self.fonts.body_bold.render(display_name, True, TEXT_GOLD), (inp_rect.x + 10, inp_rect.y + 7))
        y += 48

        # Stat allocation toggle
        if not self.custom_stats_mode:
            defs = engine.data.rules["starting_stats"]["defaults"]
            st_txt = f"Default Stats: STR {defs['strength']} DEX {defs['dexterity']} CON {defs['constitution']} INT {defs['intelligence']} WIS {defs['wisdom']} CHA {defs['charisma']}"
            surface.blit(self.fonts.small.render(st_txt, True, TEXT_MUTED), (box.x + 36, y))
            y += 24
            start_btn = UIButton(
                pygame.Rect(box.x + 36, y, 270, 38),
                "start_default",
                "Begin Descent (Default Stats)",
                enabled=(len(self.name_input.strip()) >= 3),
                accent=BLOOD_BRIGHT,
            )
            cust_btn = UIButton(
                pygame.Rect(box.x + 324, y, 280, 38),
                "toggle_custom_stats",
                "Customize Stat Pool [15..9]",
                accent=QUANTUM_BRIGHT,
            )
            self.buttons.extend([start_btn, cust_btn])
            draw_button(surface, start_btn, self.fonts, mouse_pos)
            draw_button(surface, cust_btn, self.fonts, mouse_pos)
            y += 56
        else:
            next_idx = len(self.assigned_stats)
            if next_idx < len(self.stat_order):
                cur_stat = self.stat_order[next_idx].upper()
                surface.blit(
                    self.fonts.body_bold.render(f"Assign value for {cur_stat}:", True, QUANTUM_BRIGHT),
                    (box.x + 36, y),
                )
                y += 28
                bx = box.x + 36
                for idx, val in enumerate(self.stat_pool):
                    b = UIButton(pygame.Rect(bx, y, 64, 34), f"pick_stat:{idx}", str(val), accent=BORDER_GOLD)
                    self.buttons.append(b)
                    draw_button(surface, b, self.fonts, mouse_pos)
                    bx += 72
                y += 44
            else:
                start_btn = UIButton(
                    pygame.Rect(box.x + 36, y, 300, 38),
                    "start_custom",
                    "Begin Descent (Custom Stats)",
                    enabled=(len(self.name_input.strip()) >= 3),
                    accent=BLOOD_BRIGHT,
                )
                self.buttons.append(start_btn)
                draw_button(surface, start_btn, self.fonts, mouse_pos)
                y += 46

            assigned_str = "  ".join(f"{k[:3].upper()}:{v}" for k, v in self.assigned_stats.items())
            if assigned_str:
                surface.blit(self.fonts.mono.render(assigned_str, True, TEXT_BONE), (box.x + 36, y))
                y += 22
            rst_btn = UIButton(pygame.Rect(box.x + 36, y, 170, 30), "toggle_custom_stats", "Reset / Use Defaults")
            self.buttons.append(rst_btn)
            draw_button(surface, rst_btn, self.fonts, mouse_pos)
            y += 42

        # Existing JSON Saves List
        pygame.draw.line(surface, BORDER_IRON, (box.x + 30, y), (box.right - 30, y), 1)
        y += 12
        surface.blit(self.fonts.body_bold.render("Load Saved Expedition:", True, TEXT_GOLD), (box.x + 36, y))
        y += 26
        saves = list_saves(save_dir=engine.save_dir)[:4]
        if not saves:
            surface.blit(self.fonts.small.render("No saved characters found yet.", True, TEXT_MUTED), (box.x + 36, y))
        else:
            for s in saves:
                lbl = f"{s['name']} — Level {s['level']}  |  Depth {s['dungeon_level']}  |  {s['gold']} GP"
                b = UIButton(pygame.Rect(box.x + 36, y, box.width - 72, 32), f"load_save:{s['path']}", lbl)
                self.buttons.append(b)
                draw_button(surface, b, self.fonts, mouse_pos)
                y += 38

    # -----------------------------------------------------------------------
    # 2. Town of Fieldenberg Hub (Drawn inside central viewport)
    # -----------------------------------------------------------------------

    def draw_town_hub(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        self.buttons.clear()
        surface.fill((14, 12, 18), viewport)
        panel = pygame.Rect(viewport.x + 40, viewport.y + 32, viewport.width - 80, viewport.height - 64)
        draw_stone_panel(surface, panel, bg=(20, 17, 24), border=BORDER_GOLD)

        title = self.fonts.title.render("Town of Fieldenberg", True, TEXT_GOLD)
        sub = self.fonts.body.render(
            "Gateway beneath the Black Mountain. Rest, resupply, and steel yourself before descending.",
            True,
            TEXT_MUTED,
        )
        surface.blit(title, (panel.x + 28, panel.y + 24))
        surface.blit(sub, (panel.x + 28, panel.y + 66))

        p = engine.player
        enter_lbl = "Re-Enter Dungeon via Town Portal" if (p and p.town_portal_exists) else f"Descend into Sauengard (Depth {p.dungeon_level if p else 1})"
        choices = [
            ("town:e", enter_lbl, "E", BLOOD_BRIGHT),
            ("town:t", "The Slumbering Bear Inn (Rest, Jenna, Story Hints, Save)", "T", BORDER_GOLD),
            ("town:b", "Lucino's Blacksmith (Buy/Sell Weapons, Armor, Shields, Boots)", "B", BORDER_IRON),
            ("town:c", "Jahns — Quantum Chemist (Potions, Antidotes, Elixirs, Portals)", "C", QUANTUM_BRIGHT),
            ("town:i", "Manage Equipment & Pack", "I", BORDER_IRON),
            ("town:s", "Quick Save Character (JSON)", "S", (100, 180, 210)),
        ]
        y = panel.y + 114
        bw = min(560, panel.width - 56)
        for aid, lbl, hk, acc in choices:
            btn = UIButton(pygame.Rect(panel.x + 28, y, bw, 44), aid, lbl, hotkey=hk, accent=acc)
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            y += 54

    # -----------------------------------------------------------------------
    # 3. Quantum Weirdness Grimoire Modal (Tiers 1-6)
    # -----------------------------------------------------------------------

    def draw_grimoire(
        self,
        surface: pygame.Surface,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        self.buttons.clear()
        if engine.player is None:
            return
        p = engine.player
        in_combat = (engine.mode == GameMode.COMBAT)
        w, h = surface.get_size()

        dim = pygame.Surface((w, h), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 185))
        surface.blit(dim, (0, 0))

        box = pygame.Rect((w - 740) // 2, (h - 520) // 2, 740, 520)
        draw_stone_panel(surface, box, bg=(18, 15, 26), border=QUANTUM_BRIGHT)

        hdr = self.fonts.heading.render(
            f"QUANTUM WEIRDNESS GRIMOIRE  |  Knowledge Lv {p.quantum_level}  |  Units: {p.quantum_units}/{p.maximum_quantum_units}",
            True,
            QUANTUM_BRIGHT,
        )
        surface.blit(hdr, (box.x + 20, box.y + 16))

        close_btn = UIButton(pygame.Rect(box.right - 104, box.y + 12, 88, 28), "close_grimoire", "Close", hotkey="Esc")
        self.buttons.append(close_btn)
        draw_button(surface, close_btn, self.fonts, mouse_pos)

        # Tier 1..6 Tabs
        tx = box.x + 20
        ty = box.y + 54
        for tier in range(1, 7):
            unlocked = p.quantum_level >= tier
            active = (self.grimoire_tier == tier)
            lbl = f"Tier {tier} ({tier} QU)"
            tab = UIButton(
                pygame.Rect(tx, ty, 110, 32),
                f"grimoire_tier:{tier}",
                lbl,
                enabled=unlocked,
                accent=BORDER_GOLD if active else BORDER_IRON,
            )
            self.buttons.append(tab)
            draw_button(surface, tab, self.fonts, mouse_pos)
            tx += 116

        # Spells in active tier
        spells = engine.data.spells_by_tier.get(self.grimoire_tier, [])
        sy = box.y + 102
        self.hovered_spell_desc = ""
        for sp in spells:
            ok, reason = can_cast_spell(p, sp, in_combat=in_combat)
            tag_txt = "BATTLE" if sp.get("battle_only") else "ANYTIME"
            lbl = f"{sp['name']}  [{tag_txt} | Target: {sp['target']}]" + (f" — {reason}" if not ok else "")
            btn = UIButton(
                pygame.Rect(box.x + 20, sy, box.width - 40, 42),
                f"cast_spell:{sp['id']}",
                lbl,
                enabled=ok,
                hotkey=str(sp["slot"]),
                accent=QUANTUM_BRIGHT if ok else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            if btn.rect.collidepoint(mouse_pos):
                self.hovered_spell_desc = sp["description"]
            sy += 48

        # Lore description box at bottom of grimoire
        desc_rect = pygame.Rect(box.x + 20, box.bottom - 108, box.width - 40, 92)
        draw_stone_panel(surface, desc_rect, bg=PANEL_INNER, border=BORDER_IRON)
        desc = self.hovered_spell_desc or (spells[0]["description"] if spells else "Hover a Quantum Effect to inspect its weird mechanics.")
        dy = desc_rect.y + 10
        for ln in wrap_text(desc, self.fonts.small, desc_rect.width - 20)[:4]:
            surface.blit(self.fonts.small.render(ln, True, TEXT_BONE), (desc_rect.x + 10, dy))
            dy += 18

    # -----------------------------------------------------------------------
    # 4. Non-Blocking Interactive Prompt Modal (Altar, Shops, Chests, Death Saves, etc.)
    # -----------------------------------------------------------------------

    def draw_prompt(
        self,
        surface: pygame.Surface,
        prompt: PendingPrompt,
        mouse_pos: tuple[int, int],
    ) -> None:
        self.buttons.clear()
        w, h = surface.get_size()
        dim = pygame.Surface((w, h), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 175))
        surface.blit(dim, (0, 0))

        box_w = min(760, w - 80)
        box_h = min(560, h - 70)
        box = pygame.Rect((w - box_w) // 2, (h - box_h) // 2, box_w, box_h)
        border = BLOOD_BRIGHT if prompt.kind == "death_save" else BORDER_GOLD
        draw_stone_panel(surface, box, bg=PANEL_DARK, border=border)

        title = self.fonts.heading.render(prompt.title, True, TEXT_GOLD)
        surface.blit(title, (box.x + 22, box.y + 18))

        # Optional portrait on left side of modal
        text_x = box.x + 22
        text_w = box.width - 44
        if prompt.portrait:
            art = self.assets.get_artwork(prompt.portrait, 180, 210)
            if art is not None:
                pr = pygame.Rect(box.x + 22, box.y + 54, art.get_width(), art.get_height())
                surface.blit(art, pr.topleft)
                pygame.draw.rect(surface, BORDER_IRON, pr, 2)
                text_x = pr.right + 18
                text_w = box.right - text_x - 22

        # Body text
        by = box.y + 56
        for ln in wrap_text(prompt.body, self.fonts.body, text_w)[:9]:
            surface.blit(self.fonts.body.render(ln, True, TEXT_BONE), (text_x, by))
            by += 20

        # Clickable Options
        opt_y = max(by + 16, box.y + 200)
        btn_h = 34 if len(prompt.options) > 6 else 38
        gap = 6 if len(prompt.options) > 6 else 8
        for opt in prompt.options:
            if opt_y + btn_h > box.bottom - 14:
                break
            btn = UIButton(
                pygame.Rect(box.x + 22, opt_y, box.width - 44, btn_h),
                f"prompt:{opt.key}",
                opt.label,
                enabled=opt.enabled,
                hotkey=opt.key.upper(),
                accent=BORDER_GOLD if opt.enabled else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            opt_y += btn_h + gap

    # -----------------------------------------------------------------------
    # 5. Full-Screen Grimdark Cutscene / Death / Victory Plate
    # -----------------------------------------------------------------------

    def draw_cutscene(
        self,
        surface: pygame.Surface,
        cutscene: CutscenePayload,
        mouse_pos: tuple[int, int],
    ) -> None:
        self.buttons.clear()
        w, h = surface.get_size()
        surface.fill((8, 7, 10))

        box = pygame.Rect(42, 34, w - 84, h - 68)
        draw_stone_panel(surface, box, bg=(16, 14, 20), border=BORDER_GOLD)

        title = self.fonts.title.render(cutscene.title, True, TEXT_GOLD)
        surface.blit(title, (box.centerx - title.get_width() // 2, box.y + 18))

        content_top = box.y + 68
        content_h = box.height - 134
        text_x = box.x + 28
        text_w = box.width - 56

        # If grimdark artwork exists for this cutscene, display it prominently on the left
        art = self.assets.get_artwork(cutscene.portrait, min(420, box.width // 2 - 30), content_h)
        if art is not None:
            ar = pygame.Rect(box.x + 26, content_top + (content_h - art.get_height()) // 2, art.get_width(), art.get_height())
            surface.blit(art, ar.topleft)
            pygame.draw.rect(surface, BORDER_GOLD, ar, 2)
            text_x = ar.right + 26
            text_w = box.right - text_x - 26

        # Scrollable lore text (skip raw ASCII blocks if high-res portrait art is already shown!)
        body_text = cutscene.body
        if art is not None and cutscene.cutscene_id in ("death", "sikira_join", "deaf_one_1"):
            # Show atmospheric caption alongside generated dark art instead of raw ASCII density chars
            captions = {
                "death": "The cold embrace of the Grim Reaper closes around your failing breath.\n\nYour expedition into the depths of Sauengard has ended.",
                "sikira_join": "Pale as moonlight, crimson-eyed and blade drawn, Si'Kira — Child of the Waning Moon — binds her fate to yours.\n\nTogether you hunt Queen Jannbrielle the Wicked.",
                "deaf_one_1": "Out of low-lying, pulsing fog steps the hooded apparition known as The Deaf One.\n\nHe speaks in Quantum riddles of uncertainty, healing your wounds before vanishing back into mist.",
            }
            body_text = captions.get(cutscene.cutscene_id, body_text)

        lines = wrap_text(body_text, self.fonts.body, text_w)
        line_h = 22
        max_lines = max(1, content_h // line_h)
        self.cutscene_scroll = max(0, min(max(0, len(lines) - max_lines), self.cutscene_scroll))
        ly = content_top
        for ln in lines[self.cutscene_scroll : self.cutscene_scroll + max_lines]:
            surface.blit(self.fonts.body.render(ln, True, TEXT_BONE), (text_x, ly))
            ly += line_h

        cont_btn = UIButton(
            pygame.Rect(box.centerx - 130, box.bottom - 52, 260, 38),
            "dismiss_cutscene",
            "Continue",
            hotkey="Space",
            accent=BORDER_GOLD,
        )
        self.buttons.append(cont_btn)
        draw_button(surface, cont_btn, self.fonts, mouse_pos)
