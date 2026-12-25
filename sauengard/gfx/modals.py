"""Cohesive gothic modals: Title, Town Hub, Quantum Grimoire, Non-Obscuring Prompts, Death Saves, & Cutscenes.

Key UX improvement:
- Gameplay modals (Death Saves, Altar, Throne, Fountain, Chests, Shops, Grimoire)
  center cleanly inside the LEFT dungeon `viewport`, keeping the right-hand Hero
  Sheet and Chronicle Log 100% visible at all times!
- Death Save modal renders live 3-Success / 3-Failure pips and the exact last d20
  roll directly inside the modal card alongside the Grim Reaper portrait.
"""

from __future__ import annotations

import pygame

from sauengard.core.engine import GameEngine
from sauengard.core.events import CutscenePayload, GameMode, PendingPrompt
from sauengard.core.save_load import list_saves
from sauengard.core.spells import can_cast_spell
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.ui_theme import (
    BG_ABYSS,
    BLOOD_BRIGHT,
    BLOOD_RED,
    BORDER_GOLD,
    BORDER_IRON,
    BORDER_SHADOW,
    BRASS_RIVET,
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
    draw_divider,
    draw_rich_line,
    draw_stone_panel,
    draw_text_shadow,
    wrap_text,
)


class ModalRenderer:
    """Draws full-screen screens and viewport-anchored gothic modals."""

    def __init__(self, fonts: FontSet, assets: AssetManager) -> None:
        self.fonts = fonts
        self.assets = assets
        self.buttons: list[UIButton] = []

        self.grimoire_open: bool = False
        self.grimoire_tier: int = 1
        self.hovered_spell_desc: str = ""
        self.system_menu_open: bool = False

        self.name_input: str = ""
        self.custom_stats_mode: bool = False
        self.stat_pool: list[int] = [15, 14, 13, 12, 10, 9]
        self.stat_order: tuple[str, ...] = ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma")
        self.assigned_stats: dict[str, int] = {}

        # Wave 2: Appearance Customization step (grimdark portrait + pre-rendered 3D gear-matched hero!)
        self.appearance_step: bool = False
        self.use_custom_stats_for_start: bool = False
        self.appearance: dict[str, str] = {
            "portrait": "warrior_grim",
            "build": "warrior",
            "skin": "fair",
            "hair_style": "short",
            "hair_color": "raven",
            "cloak_color": "crimson",
        }
        self.preview_gear_idx: int = 0

        self.cutscene_id_active: str = ""
        self.cutscene_scroll: int = 0
        self.cutscene_max_scroll: int = 0
        self.cutscene_page_lines: int = 12
        self.cutscene_reached_bottom: bool = False

    def button_at(self, pos: tuple[int, int]) -> UIButton | None:
        for btn in self.buttons:
            if btn.enabled and btn.rect.collidepoint(pos):
                return btn
        return None

    def reset_char_create(self, data_defaults: list[int]) -> None:
        self.custom_stats_mode = False
        self.appearance_step = False
        self.use_custom_stats_for_start = False
        self.preview_gear_idx = 0
        self.stat_pool = list(data_defaults)
        self.assigned_stats = {}

    # -----------------------------------------------------------------------
    # 1. Title, Stat Assignment, & Grimdark Appearance Customization Screen
    # -----------------------------------------------------------------------

    def draw_title_screen(
        self,
        surface: pygame.Surface,
        engine: GameEngine,
        *,
        muted: bool,
        fullscreen: bool = False,
        mouse_pos: tuple[int, int],
    ) -> None:
        self.buttons.clear()
        w, h = surface.get_size()
        surface.fill(BG_ABYSS)

        art = self.assets.get_artwork("cutscene.title_splash", w, h)
        if art is not None:
            surface.blit(art, ((w - art.get_width()) // 2, (h - art.get_height()) // 2))
            shade = pygame.Surface((w, h), pygame.SRCALPHA)
            shade.fill((8, 6, 10, 170))
            surface.blit(shade, (0, 0))

        # Top-right Title controls: [M MUTE] [F11 FULL/WIN] [QUIT]
        quit_btn = UIButton(pygame.Rect(w - 104, 14, 90, 32), "quit_app", "QUIT", accent=BLOOD_BRIGHT)
        fs_btn = UIButton(
            pygame.Rect(w - 216, 14, 104, 32),
            "toggle_fullscreen",
            "WIN" if fullscreen else "FULL",
            hotkey="F11",
            accent=BORDER_GOLD if fullscreen else BORDER_IRON,
        )
        mute_btn = UIButton(
            pygame.Rect(w - 338, 14, 114, 32),
            "toggle_mute",
            "UNMUTE" if muted else "MUTE",
            hotkey="M",
            accent=BLOOD_BRIGHT if muted else BORDER_IRON,
        )
        for btn in (mute_btn, fs_btn, quit_btn):
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)

        if self.appearance_step:
            self._draw_appearance_panel(surface, w, h, mouse_pos)
            return

        box = pygame.Rect((w - 660) // 2, max(54, (h - 540) // 2), 660, 535)
        draw_stone_panel(surface, box, bg=(18, 15, 22), border=BORDER_GOLD, ornate=True)

        title = self.fonts.title.render("S A U E N G A R D", True, TEXT_GOLD)
        draw_text_shadow(surface, self.fonts.title, "S A U E N G A R D", TEXT_GOLD, (box.centerx - title.get_width() // 2, box.y + 22))
        sub = self.fonts.body.render("Grimdark 2.5D Spiritual Successor to Telengard", True, TEXT_MUTED)
        surface.blit(sub, (box.centerx - sub.get_width() // 2, box.y + 64))
        draw_divider(surface, box.x + 40, box.y + 92, box.width - 80)

        y = box.y + 108
        surface.blit(self.fonts.body_bold.render("Hero Name (3+ letters):", True, TEXT_BONE), (box.x + 36, y))
        y += 26
        inp_rect = pygame.Rect(box.x + 36, y, box.width - 72, 36)
        pygame.draw.rect(surface, PANEL_INNER, inp_rect, border_radius=4)
        pygame.draw.rect(surface, BORDER_GOLD, inp_rect, 2, border_radius=4)
        surface.blit(self.fonts.body_bold.render(self.name_input + "_", True, TEXT_GOLD), (inp_rect.x + 12, inp_rect.y + 8))
        y += 50

        if not self.custom_stats_mode:
            defs = engine.data.rules["starting_stats"]["defaults"]
            st_txt = f"Default Stats: STR {defs['strength']}  DEX {defs['dexterity']}  CON {defs['constitution']}  INT {defs['intelligence']}  WIS {defs['wisdom']}  CHA {defs['charisma']}"
            surface.blit(self.fonts.small.render(st_txt, True, TEXT_SOFT), (box.x + 36, y))
            y += 26
            start_btn = UIButton(
                pygame.Rect(box.x + 36, y, 286, 40),
                "goto_appearance_default",
                "Customize Appearance ->",
                enabled=(len(self.name_input.strip()) >= 3),
                accent=BLOOD_BRIGHT,
            )
            cust_btn = UIButton(
                pygame.Rect(box.x + 334, y, 290, 40),
                "toggle_custom_stats",
                "Customize Stat Pool [15..9]",
                accent=QUANTUM_BRIGHT,
            )
            self.buttons.extend([start_btn, cust_btn])
            draw_button(surface, start_btn, self.fonts, mouse_pos)
            draw_button(surface, cust_btn, self.fonts, mouse_pos)
            y += 58
        else:
            next_idx = len(self.assigned_stats)
            if next_idx < len(self.stat_order):
                cur_stat = self.stat_order[next_idx].upper()
                surface.blit(self.fonts.body_bold.render(f"Assign value for {cur_stat}:", True, QUANTUM_BRIGHT), (box.x + 36, y))
                y += 28
                bx = box.x + 36
                for idx, val in enumerate(self.stat_pool):
                    b = UIButton(pygame.Rect(bx, y, 68, 36), f"pick_stat:{idx}", str(val), accent=BORDER_GOLD)
                    self.buttons.append(b)
                    draw_button(surface, b, self.fonts, mouse_pos)
                    bx += 76
                y += 46
            else:
                start_btn = UIButton(
                    pygame.Rect(box.x + 36, y, 326, 40),
                    "goto_appearance_custom",
                    "Customize Appearance ->",
                    enabled=(len(self.name_input.strip()) >= 3),
                    accent=BLOOD_BRIGHT,
                )
                self.buttons.append(start_btn)
                draw_button(surface, start_btn, self.fonts, mouse_pos)
                y += 48

            assigned_str = "   ".join(f"{k[:3].upper()} {v}" for k, v in self.assigned_stats.items())
            if assigned_str:
                surface.blit(self.fonts.small_bold.render(assigned_str, True, TEXT_GOLD), (box.x + 36, y))
                y += 24
            rst_btn = UIButton(pygame.Rect(box.x + 36, y, 185, 32), "toggle_custom_stats", "Reset / Use Defaults")
            self.buttons.append(rst_btn)
            draw_button(surface, rst_btn, self.fonts, mouse_pos)
            y += 44

        draw_divider(surface, box.x + 36, y, box.width - 72)
        y += 14
        surface.blit(self.fonts.body_bold.render("Load Saved Expedition:", True, TEXT_GOLD), (box.x + 36, y))
        y += 28
        saves = list_saves(save_dir=engine.save_dir)[:4]
        if not saves:
            surface.blit(self.fonts.small.render("No saved characters found yet.", True, TEXT_MUTED), (box.x + 36, y))
        else:
            for s in saves:
                lbl = f"{s['name']}  •  Level {s['level']}  •  Depth {s['dungeon_level']}  •  {s['gold']} GP"
                b = UIButton(pygame.Rect(box.x + 36, y, box.width - 72, 34), f"load_save:{s['path']}", lbl)
                self.buttons.append(b)
                draw_button(surface, b, self.fonts, mouse_pos)
                y += 40

    def _draw_appearance_panel(
        self,
        surface: pygame.Surface,
        w: int,
        h: int,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Step 2 of Character Creation: Simple Male/Female 3D hero selection & live gear preview."""
        from sauengard.gfx.paperdoll import (
            APPEARANCE_OPTIONS,
            FEMALE_PRESETS,
            MALE_PRESETS,
            render_player_paperdoll,
        )

        box_w = min(840, w - 48)
        box_h = min(540, h - 96)
        box = pygame.Rect((w - box_w) // 2, max(56, (h - box_h) // 2), box_w, box_h)
        draw_stone_panel(surface, box, bg=(18, 15, 22), border=BORDER_GOLD, ornate=True)

        hdr = f"FORGE YOUR HERO  —  {self.name_input.strip()}"
        t_w = self.fonts.title.size(hdr)[0]
        draw_text_shadow(surface, self.fonts.title, hdr, TEXT_GOLD, (box.centerx - t_w // 2, box.y + 18))
        sub = self.fonts.small.render(
            "Your 3D dungeon sprite updates live as you equip Leather Armor, Scale, Full Plate, Axes, Greatswords & Shields.",
            True,
            TEXT_SOFT,
        )
        surface.blit(sub, (box.centerx - sub.get_width() // 2, box.y + 60))
        draw_divider(surface, box.x + 28, box.y + 86, box.width - 56, BORDER_GOLD)

        # Left Showcase Pedestal: Live Pre-Rendered 3D Map Sprite ONLY (portraits appear in-game beside your name)
        ped_w = 266
        ped_rect = pygame.Rect(box.x + 28, box.y + 102, ped_w, box.height - 184)
        draw_stone_panel(surface, ped_rect, bg=PANEL_INNER, border=BORDER_IRON)

        preview_loadouts = (
            ("Starting: Padded + Short Sword", "PaddedArmor", "ShortSword", "NoShield", "LeatherBoots", "CanvasCloak"),
            ("Mercenary: Leather + Broad Sword", "LeatherArmor", "BroadSword", "Buckler", "LeatherBoots", "CanvasCloak"),
            ("Raider: Studded + Short Axe", "StuddedLeatherArmor", "ShortAxe", "Buckler", "LeatherBoots", "CanvasCloak"),
            ("Veteran: Scale + Battle Axe", "ScaleMail", "BattleAxe", "KiteShield", "ElvenBoots", "ElvenCloak"),
            ("Legend: Full Plate + Quantum", "FullPlate", "QuantumSword", "QuantumTowerShield", "AncestralFootsteps", "CanvasCloak"),
        )
        plbl, p_arm, p_wpn, p_shd, p_bts, p_clk = preview_loadouts[self.preview_gear_idx % len(preview_loadouts)]

        stage = pygame.Rect(ped_rect.centerx - 94, ped_rect.y + 20, 188, 188)
        fl_tile = self.assets.get_floor_tile("catacombs", tx=0, ty=0)
        for gy in range(0, stage.height, fl_tile.get_height()):
            for gx in range(0, stage.width, fl_tile.get_width()):
                surface.blit(
                    fl_tile,
                    (stage.x + gx, stage.y + gy),
                    pygame.Rect(0, 0, min(fl_tile.get_width(), stage.width - gx), min(fl_tile.get_height(), stage.height - gy)),
                )
        glow = pygame.Surface(stage.size, pygame.SRCALPHA)
        pygame.draw.circle(glow, (255, 165, 80, 46), (stage.width // 2, stage.height // 2 + 6), 82)
        surface.blit(glow, stage.topleft)
        pygame.draw.rect(surface, BORDER_GOLD, stage, 2)

        hero_preview = render_player_paperdoll(
            self.appearance,
            armor_id=p_arm,
            weapon_id=p_wpn,
            shield_id=p_shd,
            boots_id=p_bts,
            cloak_id=p_clk,
            size=178,
            root=self.assets.root,
        )
        surface.blit(hero_preview, (stage.centerx - 89, stage.centery - 89))

        gl_surf = self.fonts.small_bold.render(plbl, True, TEXT_GOLD)
        surface.blit(gl_surf, (ped_rect.centerx - gl_surf.get_width() // 2, stage.bottom + 14))

        cyc_btn = UIButton(
            pygame.Rect(ped_rect.x + 16, stage.bottom + 44, ped_rect.width - 32, 36),
            "cycle_preview_gear",
            "Preview Armor / Weapons",
            accent=QUANTUM_BRIGHT,
        )
        self.buttons.append(cyc_btn)
        draw_button(surface, cyc_btn, self.fonts, mouse_pos)

        note_surf = self.fonts.micro.render("(Starts in Padded Armor)", True, TEXT_MUTED)
        surface.blit(note_surf, (ped_rect.centerx - note_surf.get_width() // 2, cyc_btn.rect.bottom + 12))

        # Right Column: Simple, Rock-Solid Choices (Male/Female -> Hooded or 3 Females -> Trim)
        rx = ped_rect.right + 24
        rw = box.right - rx - 28
        ry = box.y + 114

        # 1. Male or Female
        surface.blit(self.fonts.small_bold.render("Sex", True, TEXT_GOLD), (rx, ry))
        ry += 24
        cur_build = self.appearance.get("build", "warrior")
        sex_opts = APPEARANCE_OPTIONS["build"]
        s_gap = 12
        s_bw = (rw - s_gap) // 2
        for idx, (bid, blbl) in enumerate(sex_opts):
            selected = (cur_build == bid)
            btn = UIButton(
                pygame.Rect(rx + idx * (s_bw + s_gap), ry, s_bw, 40),
                f"set_app:build:{bid}",
                blbl,
                accent=BLOOD_BRIGHT if selected else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            if selected:
                pygame.draw.rect(surface, TEXT_GOLD, btn.rect.inflate(-4, -4), 1, border_radius=3)
        ry += 64

        # 2. Contextual Appearance Preset (Male: No Hood / Hooded | Female: 3 Hair Colors)
        if cur_build == "valkyrie":
            heading = "Hair"
            presets = FEMALE_PRESETS
            default_pid = "valkyrie_raven"
        else:
            heading = "Hood"
            presets = MALE_PRESETS
            default_pid = "warrior_grim"

        surface.blit(self.fonts.small_bold.render(heading, True, TEXT_GOLD), (rx, ry))
        ry += 24
        cur_port = self.appearance.get("portrait", default_pid)
        p_gap = 10
        p_bw = (rw - p_gap * (len(presets) - 1)) // len(presets)
        for idx, (pid, plbl) in enumerate(presets):
            selected = (cur_port == pid)
            btn = UIButton(
                pygame.Rect(rx + idx * (p_bw + p_gap), ry, p_bw, 40),
                f"set_app:portrait:{pid}",
                plbl,
                accent=BLOOD_BRIGHT if selected else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            if selected:
                pygame.draw.rect(surface, TEXT_GOLD, btn.rect.inflate(-4, -4), 1, border_radius=3)
        ry += 68

        # 3. Tunic & Hood Trim Accent
        surface.blit(self.fonts.small_bold.render("Tunic & Hood Trim", True, TEXT_GOLD), (rx, ry))
        ry += 24
        t_opts = APPEARANCE_OPTIONS["cloak_color"]
        t_gap = 8
        t_bw = (rw - t_gap * (len(t_opts) - 1)) // len(t_opts)
        cur_cloak = self.appearance.get("cloak_color", "crimson")
        for idx, (cid, clbl) in enumerate(t_opts):
            selected = (cur_cloak == cid)
            btn = UIButton(
                pygame.Rect(rx + idx * (t_bw + t_gap), ry, t_bw, 36),
                f"set_app:cloak_color:{cid}",
                clbl,
                accent=BLOOD_BRIGHT if selected else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            if selected:
                pygame.draw.rect(surface, TEXT_GOLD, btn.rect.inflate(-4, -4), 1, border_radius=3)

        # Bottom Navigation Bar
        draw_divider(surface, box.x + 28, box.bottom - 70, box.width - 56, BORDER_IRON)
        back_btn = UIButton(
            pygame.Rect(box.x + 28, box.bottom - 56, 190, 42),
            "back_to_stats",
            "<- Back to Stats",
            accent=BORDER_IRON,
        )
        go_btn = UIButton(
            pygame.Rect(box.right - 344, box.bottom - 56, 316, 42),
            "confirm_new_hero",
            "Begin Descent into Sauengard",
            hotkey="Enter",
            accent=BLOOD_BRIGHT,
        )
        self.buttons.extend([back_btn, go_btn])
        draw_button(surface, back_btn, self.fonts, mouse_pos)
        draw_button(surface, go_btn, self.fonts, mouse_pos)

    # -----------------------------------------------------------------------
    # 2. Town of Fieldenberg Hub
    # -----------------------------------------------------------------------

    def draw_town_hub(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        self.buttons.clear()
        surface.fill((10, 9, 14), viewport)

        # Render grimdark gnarled-trees forest backdrop framing all four outer edges of the Town viewport
        prev_clip = surface.get_clip()
        surface.set_clip(viewport)
        bg_art = self.assets.get_artwork("cutscene.town_fieldenberg", viewport.width + 160, viewport.height + 160)
        if bg_art is not None:
            # Cover-scale so the gnarled trunks & canopy hug the outer edges cleanly at any aspect ratio
            scale = max(viewport.width / max(1, bg_art.get_width()), viewport.height / max(1, bg_art.get_height()))
            sw = max(viewport.width, int(bg_art.get_width() * scale))
            sh = max(viewport.height, int(bg_art.get_height() * scale))
            scaled = pygame.transform.smoothscale(bg_art, (sw, sh))
            surface.blit(scaled, (viewport.centerx - sw // 2, viewport.centery - sh // 2))
            # Soft dark veil over the misty center while leaving the outer gnarled trees richly visible
            veil = pygame.Surface(viewport.size, pygame.SRCALPHA)
            veil.fill((8, 7, 12, 95))
            surface.blit(veil, viewport.topleft)
        surface.set_clip(prev_clip)

        # Recessed semi-transparent gothic stone plaque centered in the clearing between the gnarled oaks
        pad_x = max(72, min(124, viewport.width // 8))
        pad_y = max(36, min(64, viewport.height // 11))
        panel = pygame.Rect(
            viewport.x + pad_x,
            viewport.y + pad_y,
            max(400, viewport.width - pad_x * 2),
            max(420, viewport.height - pad_y * 2),
        )
        card_bg = pygame.Surface(panel.size, pygame.SRCALPHA)
        card_bg.fill((14, 12, 18, 224))
        surface.blit(card_bg, panel.topleft)
        pygame.draw.rect(surface, BORDER_GOLD, panel, 2, border_radius=4)
        inner = panel.inflate(-6, -6)
        pygame.draw.rect(surface, (44, 38, 50), inner, 1, border_radius=2)
        for rx, ry in (
            (panel.x + 8, panel.y + 8),
            (panel.right - 9, panel.y + 8),
            (panel.x + 8, panel.bottom - 9),
            (panel.right - 9, panel.bottom - 9),
        ):
            pygame.draw.circle(surface, BORDER_SHADOW, (rx + 1, ry + 1), 3)
            pygame.draw.circle(surface, BRASS_RIVET, (rx, ry), 2)

        t_w = self.fonts.title.size("Town of Fieldenberg")[0]
        draw_text_shadow(surface, self.fonts.title, "Town of Fieldenberg", TEXT_GOLD, (panel.centerx - t_w // 2, panel.y + 20))
        sub = self.fonts.body.render("Shadowed hamlet beneath the Black Mountain.", True, TEXT_SOFT)
        surface.blit(sub, (panel.centerx - sub.get_width() // 2, panel.y + 64))
        draw_divider(surface, panel.x + 32, panel.y + 92, panel.width - 64, BORDER_GOLD)

        p = engine.player
        if p and p.town_portal_exists:
            enter_aid, enter_lbl, enter_hk = ("town:e", "Enter Dungeon via Town Portal", "E")
        else:
            enter_aid, enter_lbl, enter_hk = ("town:d", f"Descend into Sauengard (Depth {p.dungeon_level if p else 1})", "D")
        choices = [
            (enter_aid, enter_lbl, enter_hk, BLOOD_BRIGHT),
            ("town:t", "The Slumbering Bear Inn", "T", BORDER_GOLD),
            ("town:b", "Lucino's Blacksmith", "B", BORDER_IRON),
            ("town:c", "Jahns — Quantum Chemist", "C", QUANTUM_BRIGHT),
            ("town:i", "Manage Equipment & Pack", "I", BORDER_IRON),
            ("town:s", "Save Character", "S", (110, 185, 220)),
        ]
        y = panel.y + 112
        bw = min(460, panel.width - 56)
        bx = panel.centerx - bw // 2
        btn_h = 44 if panel.height >= 480 else 38
        step_y = btn_h + (10 if panel.height >= 480 else 7)
        for aid, lbl, hk, acc in choices:
            if y + btn_h > panel.bottom - 12:
                break
            btn = UIButton(pygame.Rect(bx, y, bw, btn_h), aid, lbl, hotkey=hk, accent=acc)
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            y += step_y

    # -----------------------------------------------------------------------
    # 3. Quantum Wyrdness Grimoire Modal (Anchored inside Dungeon Viewport!)
    # -----------------------------------------------------------------------

    def draw_grimoire(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        self.buttons.clear()
        if engine.player is None:
            return
        p = engine.player
        in_combat = (engine.mode == GameMode.COMBAT)

        # Dim ONLY the viewport so the right-hand Hero Sheet & Chronicle remain 100% readable!
        dim = pygame.Surface(viewport.size, pygame.SRCALPHA)
        dim.fill((0, 0, 0, 175))
        surface.blit(dim, viewport.topleft)

        box_w = min(740, viewport.width - 32)
        box_h = min(530, viewport.height - 28)
        box = pygame.Rect(viewport.centerx - box_w // 2, viewport.centery - box_h // 2, box_w, box_h)
        draw_stone_panel(surface, box, bg=(18, 15, 26), border=QUANTUM_BRIGHT, ornate=True)

        hdr = f"QUANTUM WYRDNESS GRIMOIRE   •   QLv {p.quantum_level}   •   QU {p.quantum_units}/{p.maximum_quantum_units}"
        draw_text_shadow(surface, self.fonts.heading, hdr, QUANTUM_BRIGHT, (box.x + 20, box.y + 16))

        close_btn = UIButton(pygame.Rect(box.right - 108, box.y + 12, 90, 30), "close_grimoire", "Close", hotkey="Esc")
        self.buttons.append(close_btn)
        draw_button(surface, close_btn, self.fonts, mouse_pos)

        # Tier 1..6 Tabs
        tab_w = (box.width - 40 - 30) // 6
        tx = box.x + 20
        ty = box.y + 54
        for tier in range(1, 7):
            unlocked = p.quantum_level >= tier
            active = (self.grimoire_tier == tier)
            tab = UIButton(
                pygame.Rect(tx, ty, tab_w, 34),
                f"grimoire_tier:{tier}",
                f"T{tier} ({tier} QU)",
                enabled=unlocked,
                accent=BORDER_GOLD if active else BORDER_IRON,
            )
            self.buttons.append(tab)
            draw_button(surface, tab, self.fonts, mouse_pos)
            tx += tab_w + 6

        # Spells in active tier
        spells = engine.data.spells_by_tier.get(self.grimoire_tier, [])
        sy = box.y + 100
        self.hovered_spell_desc = ""
        for sp in spells:
            ok, reason = can_cast_spell(p, sp, in_combat=in_combat)
            tag_txt = "BATTLE" if sp.get("battle_only") else "ANYTIME"
            lbl = f"{sp['name']}   [{tag_txt} • {sp['target']}]" + (f"  — {reason}" if not ok else "")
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

        desc_rect = pygame.Rect(box.x + 20, box.bottom - 108, box.width - 40, 92)
        draw_stone_panel(surface, desc_rect, bg=PANEL_INNER, border=BORDER_IRON)
        desc = self.hovered_spell_desc or (spells[0]["description"] if spells else "Hover a Quantum Effect to read its rules.")
        dy = desc_rect.y + 10
        for ln in wrap_text(desc, self.fonts.small, desc_rect.width - 20)[:4]:
            surface.blit(self.fonts.small.render(ln, True, TEXT_SOFT), (desc_rect.x + 12, dy))
            dy += 19

    # -----------------------------------------------------------------------
    # 4. Non-Obscuring Interactive Prompt Modal (Anchored inside Viewport!)
    # -----------------------------------------------------------------------

    def draw_prompt(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        prompt: PendingPrompt,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render interactive prompts cleanly inside `viewport` (never obscuring the Chronicle Log!)."""
        self.buttons.clear()

        # Dim ONLY the dungeon viewport — right-hand Hero Sheet & Chronicle Log stay crystal clear!
        dim = pygame.Surface(viewport.size, pygame.SRCALPHA)
        dim.fill((0, 0, 0, 155))
        surface.blit(dim, viewport.topleft)

        is_death = (prompt.kind == "death_save")
        is_encounter = (prompt.kind == "encounter_intro")
        is_crimson = is_death or is_encounter
        box_w = min(680, viewport.width - 36)

        # Dynamically calculate crisp modal height so short prompts aren't giant empty slabs
        art = self.assets.get_artwork(prompt.portrait, 165, 215) if prompt.portrait else None
        text_w = box_w - 48 - ((art.get_width() + 20) if art is not None else 0)
        max_body = 12 if len(prompt.options) <= 2 else 10
        body_lines = wrap_text(prompt.body, self.fonts.body, text_w)[:max_body]

        enc_stats = str((prompt.context or {}).get("stats_line", "")) if is_encounter else ""
        enc_traits = str((prompt.context or {}).get("traits_line", "")) if is_encounter else ""
        enc_extra_h = (34 if enc_stats else 0) + (22 if enc_traits else 0)

        btn_h = 36 if len(prompt.options) > 6 else 40
        gap = 7
        header_block = max(
            (art.get_height() + 10) if art is not None else 0,
            len(body_lines) * 23 + enc_extra_h + (112 if is_death else 16),
        )
        options_block = len(prompt.options) * (btn_h + gap)
        box_h = min(viewport.height - 28, max(240, 74 + header_block + options_block + 24))

        box = pygame.Rect(viewport.centerx - box_w // 2, viewport.centery - box_h // 2, box_w, box_h)
        border = BLOOD_BRIGHT if is_crimson else BORDER_GOLD
        panel_bg = (24, 13, 17) if is_encounter else PANEL_DARK
        draw_stone_panel(surface, box, bg=panel_bg, border=border, ornate=True)

        draw_text_shadow(surface, self.fonts.heading, prompt.title, BLOOD_BRIGHT if is_crimson else TEXT_GOLD, (box.x + 22, box.y + 16))
        draw_divider(surface, box.x + 22, box.y + 48, box.width - 44, border)

        content_top = box.y + 60
        text_x = box.x + 22
        if art is not None:
            pr = pygame.Rect(box.x + 22, content_top, art.get_width(), art.get_height())
            surface.blit(art, pr.topleft)
            pygame.draw.rect(surface, border, pr, 2)
            text_x = pr.right + 20

        by = content_top + 2
        if is_encounter and enc_stats:
            pill = pygame.Rect(text_x, by, box.right - text_x - 22, 26)
            pygame.draw.rect(surface, (38, 16, 22), pill, border_radius=3)
            pygame.draw.rect(surface, BLOOD_RED, pill, 1, border_radius=3)
            surface.blit(self.fonts.small_bold.render(enc_stats, True, TEXT_GOLD), (pill.x + 10, pill.y + 4))
            by += 34
            if enc_traits:
                surface.blit(self.fonts.small_bold.render(enc_traits, True, (235, 170, 120)), (text_x, by))
                by += 22

        for ln in body_lines:
            draw_rich_line(surface, self.fonts.body, ln, TEXT_BONE, (text_x, by))
            by += 23

        # Dedicated Death Save Pips & Live Roll Readout right inside the modal!
        if is_death:
            ctx = prompt.context or {}
            succ = int(ctx.get("successes", 0))
            fail = int(ctx.get("failures", 0))
            last_roll = str(ctx.get("last_roll", ""))

            by += 10
            # Success pips row
            surface.blit(self.fonts.small_bold.render("SUCCESSES:", True, EMERALD_OK), (text_x, by))
            for i in range(3):
                px = text_x + 108 + i * 28
                filled = i < succ
                pygame.draw.circle(surface, EMERALD_OK if filled else PANEL_INNER, (px, by + 9), 8)
                pygame.draw.circle(surface, EMERALD_OK, (px, by + 9), 8, 2)
            by += 28

            # Failure pips row
            surface.blit(self.fonts.small_bold.render("FAILURES:", True, BLOOD_BRIGHT), (text_x, by))
            for i in range(3):
                px = text_x + 108 + i * 28
                filled = i < fail
                pygame.draw.circle(surface, BLOOD_BRIGHT if filled else PANEL_INNER, (px, by + 9), 8)
                pygame.draw.circle(surface, BLOOD_BRIGHT, (px, by + 9), 8, 2)
            by += 32

            # Prominent Last Roll Readout Box inside the Death Save modal
            roll_box = pygame.Rect(text_x, by, box.right - text_x - 22, 46)
            draw_stone_panel(surface, roll_box, bg=PANEL_RAISED, border=BORDER_IRON)
            r_lines = wrap_text(last_roll, self.fonts.small_bold, roll_box.width - 16)[:2]
            ry = roll_box.y + 6
            r_col = EMERALD_OK if ("SUCCESS" in last_roll or "20" in last_roll) else (BLOOD_BRIGHT if "FAIL" in last_roll else TEXT_GOLD)
            for rl in r_lines:
                surface.blit(self.fonts.small_bold.render(rl, True, r_col), (roll_box.x + 10, ry))
                ry += 18
            by = roll_box.bottom + 10

        opt_y = max(by + 12, (content_top + art.get_height() + 12) if art is not None else by + 12)
        # Ensure ALL options (including the final Ignore button) always fit cleanly inside box bottom!
        n_opts = max(1, len(prompt.options))
        avail_h = max(32, box.bottom - 14 - opt_y)
        if n_opts * (btn_h + gap) - gap > avail_h:
            btn_h = max(28, (avail_h - gap * (n_opts - 1)) // n_opts)
        options_block_actual = n_opts * (btn_h + gap) - gap
        max_opt_start = box.bottom - options_block_actual - 14
        opt_y = min(opt_y, max_opt_start)
        for opt in prompt.options:
            hk_label = "Enter" if opt.key.lower() == "enter" else opt.key.upper()
            btn = UIButton(
                pygame.Rect(box.x + 22, opt_y, box.width - 44, btn_h),
                f"prompt:{opt.key}",
                opt.label,
                enabled=opt.enabled,
                hotkey=hk_label,
                accent=(BLOOD_BRIGHT if is_crimson else BORDER_GOLD) if opt.enabled else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            opt_y += btn_h + gap

    # -----------------------------------------------------------------------
    # 5. Full-Screen Grimdark Cutscene / Lore Scroll Viewer
    # -----------------------------------------------------------------------

    def draw_cutscene(
        self,
        surface: pygame.Surface,
        cutscene: CutscenePayload,
        mouse_pos: tuple[int, int],
    ) -> None:
        self.buttons.clear()
        w, h = surface.get_size()
        surface.fill(BG_ABYSS)

        if cutscene.cutscene_id != self.cutscene_id_active:
            self.cutscene_id_active = cutscene.cutscene_id
            self.cutscene_scroll = 0
            self.cutscene_reached_bottom = False

        box = pygame.Rect(48, 36, w - 96, h - 72)
        draw_stone_panel(surface, box, bg=(16, 14, 20), border=BORDER_GOLD, ornate=True)

        t_w = self.fonts.title.size(cutscene.title)[0]
        draw_text_shadow(surface, self.fonts.title, cutscene.title, TEXT_GOLD, (box.centerx - t_w // 2, box.y + 18))
        draw_divider(surface, box.x + 36, box.y + 62, box.width - 72, BORDER_GOLD)

        content_top = box.y + 78
        content_h = box.height - 156
        text_x = box.x + 34
        text_w = box.width - 68

        art = self.assets.get_artwork(cutscene.portrait, min(420, box.width // 2 - 40), content_h)
        if art is not None:
            ar = pygame.Rect(box.x + 30, content_top + (content_h - art.get_height()) // 2, art.get_width(), art.get_height())
            surface.blit(art, ar.topleft)
            pygame.draw.rect(surface, BORDER_GOLD, ar, 2)
            text_x = ar.right + 30
            text_w = box.right - text_x - 34

        body_text = cutscene.body

        # Clean recessed parchment-dark reading pane for lore legibility
        pane = pygame.Rect(text_x - 12, content_top - 6, text_w + 24, content_h + 12)
        draw_stone_panel(surface, pane, bg=PANEL_INNER, border=BORDER_IRON)

        lines = wrap_text(body_text, self.fonts.lore, text_w - 14)
        line_h = 27
        max_lines = max(1, (content_h - 14) // line_h)
        max_scroll = max(0, len(lines) - max_lines)
        self.cutscene_max_scroll = max_scroll
        self.cutscene_page_lines = max_lines
        self.cutscene_scroll = max(0, min(max_scroll, self.cutscene_scroll))
        if max_scroll == 0 or self.cutscene_scroll >= max_scroll:
            self.cutscene_reached_bottom = True

        ly = content_top + 4
        for ln in lines[self.cutscene_scroll : self.cutscene_scroll + max_lines]:
            surface.blit(self.fonts.lore.render(ln, True, TEXT_BONE), (text_x + 2, ly))
            ly += line_h

        # Subtle bottom-of-pane cue when unread text continues below
        if self.cutscene_scroll < max_scroll:
            cue = self.fonts.micro.render("More text below — scroll with Mouse Wheel, Arrows, or Page Down", True, TEXT_GOLD)
            cue_bg = pygame.Rect(pane.x + 4, pane.bottom - 24, pane.width - 18, 20)
            ov = pygame.Surface(cue_bg.size, pygame.SRCALPHA)
            ov.fill((14, 12, 18, 224))
            surface.blit(ov, cue_bg.topleft)
            cx = cue_bg.centerx - cue.get_width() // 2
            surface.blit(cue, (cx, cue_bg.y + 2))
            # Crisp vector downward arrows flanking the cue (never relies on Unicode arrow glyphs)
            for ax in (cx - 14, cx + cue.get_width() + 10):
                ay = cue_bg.centery
                pygame.draw.polygon(surface, TEXT_GOLD, [(ax - 4, ay - 3), (ax + 4, ay - 3), (ax, ay + 3)])

        if max_scroll > 0:
            track = pygame.Rect(pane.right - 10, pane.y + 10, 4, pane.height - 20)
            pygame.draw.rect(surface, (28, 25, 34), track, border_radius=2)
            thumb_h = max(28, int(track.height * (max_lines / max(1, len(lines)))))
            thumb_y = track.y + int((track.height - thumb_h) * (self.cutscene_scroll / max(1, max_scroll)))
            pygame.draw.rect(surface, BORDER_GOLD, (track.x, thumb_y, track.width, thumb_h), border_radius=2)

            pct = 100 if self.cutscene_scroll >= max_scroll else int(100 * self.cutscene_scroll / max(1, max_scroll))
            scroll_hint = (
                "End of scroll — ready to Continue"
                if self.cutscene_reached_bottom
                else f"Wheel / Up / Down / PgDn  ({pct}%)"
            )
            sh_surf = self.fonts.small_bold.render(scroll_hint, True, EMERALD_OK if self.cutscene_reached_bottom else TEXT_GOLD)
            surface.blit(sh_surf, (box.right - sh_surf.get_width() - 30, box.bottom - 44))

            # Pair Scroll Down button with Continue (Continue stays greyed out until user reaches the bottom!)
            scroll_btn = UIButton(
                pygame.Rect(box.centerx - 242, box.bottom - 54, 224, 40),
                "cutscene_scroll_down",
                "Scroll Down",
                enabled=(self.cutscene_scroll < max_scroll),
                hotkey="PgDn",
                accent=BORDER_GOLD,
            )
            cont_btn = UIButton(
                pygame.Rect(box.centerx + 18, box.bottom - 54, 224, 40),
                "dismiss_cutscene",
                "Continue",
                enabled=self.cutscene_reached_bottom,
                hotkey="Enter",
                accent=BORDER_GOLD,
            )
            self.buttons.extend([scroll_btn, cont_btn])
            draw_button(surface, scroll_btn, self.fonts, mouse_pos)
            draw_button(surface, cont_btn, self.fonts, mouse_pos)
        else:
            cont_btn = UIButton(
                pygame.Rect(box.centerx - 135, box.bottom - 54, 270, 40),
                "dismiss_cutscene",
                "Continue",
                enabled=True,
                hotkey="Enter",
                accent=BORDER_GOLD,
            )
            self.buttons.append(cont_btn)
            draw_button(surface, cont_btn, self.fonts, mouse_pos)

    # -----------------------------------------------------------------------
    # 6. In-Game System / Pause / Title / Exit Menu (Anchored inside Viewport!)
    # -----------------------------------------------------------------------

    def slider_at(self, pos: tuple[int, int]) -> tuple[str, float] | None:
        """Return ('music'|'sfx', 0.0..1.0) if `pos` hits either ESC menu volume slider."""
        if not self.system_menu_open:
            return None
        for name, rect in (("music", getattr(self, "music_slider_rect", None)), ("sfx", getattr(self, "sfx_slider_rect", None))):
            if rect is not None and rect.inflate(10, 16).collidepoint(pos):
                return name, self.slider_value_for_x(name, pos[0])
        return None

    def slider_value_for_x(self, name: str, x: int) -> float:
        """Convert screen X pixel coordinate into a clamped [0.0, 1.0] volume level."""
        rect = getattr(self, "music_slider_rect", None) if name == "music" else getattr(self, "sfx_slider_rect", None)
        if rect is None or rect.width <= 0:
            return 0.5
        return max(0.0, min(1.0, (x - rect.x) / float(rect.width)))

    def _draw_volume_slider(
        self,
        surface: pygame.Surface,
        label: str,
        value: float,
        track_rect: pygame.Rect,
        *,
        fill_color: tuple[int, int, int],
        muted: bool,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render a tactile grimdark iron-and-brass horizontal volume slider."""
        lbl_surf = self.fonts.small_bold.render(label, True, TEXT_BONE if not muted else TEXT_MUTED)
        surface.blit(lbl_surf, (track_rect.x, track_rect.y - 22))
        pct_txt = "MUTED" if muted else f"{int(round(value * 100))}%"
        pct_col = BLOOD_BRIGHT if muted else TEXT_GOLD
        pct_surf = self.fonts.small_bold.render(pct_txt, True, pct_col)
        surface.blit(pct_surf, (track_rect.right - pct_surf.get_width(), track_rect.y - 22))

        # Recessed dark iron trough
        pygame.draw.rect(surface, PANEL_INNER, track_rect, border_radius=5)
        fill_w = max(0, int(round(track_rect.width * max(0.0, min(1.0, value)))))
        if fill_w > 0:
            active_fill = (68, 60, 70) if muted else fill_color
            pygame.draw.rect(
                surface,
                active_fill,
                pygame.Rect(track_rect.x, track_rect.y, fill_w, track_rect.height),
                border_radius=5,
            )
        hovered = track_rect.inflate(10, 14).collidepoint(mouse_pos)
        pygame.draw.rect(surface, BORDER_GOLD if hovered else BORDER_IRON, track_rect, 1, border_radius=5)

        # Tactile beveled brass slider knob
        knob_x = track_rect.x + fill_w
        knob_y = track_rect.centery
        pygame.draw.circle(surface, BORDER_SHADOW, (knob_x + 1, knob_y + 1), 9)
        pygame.draw.circle(surface, TEXT_GOLD if (hovered and not muted) else BRASS_RIVET, (knob_x, knob_y), 8)
        pygame.draw.circle(surface, PANEL_DARK, (knob_x, knob_y), 3)

    def draw_system_menu(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        *,
        fullscreen: bool,
        mouse_pos: tuple[int, int],
        music_volume: float = 0.55,
        sfx_volume: float = 0.75,
        muted: bool = False,
    ) -> None:
        """Render the in-game Expedition Menu cleanly inside `viewport` without obscuring the Chronicle Log."""
        self.buttons.clear()

        dim = pygame.Surface(viewport.size, pygame.SRCALPHA)
        dim.fill((0, 0, 0, 175))
        surface.blit(dim, viewport.topleft)

        # Saving is safe anytime the hero is alive and outside an active combat / death-save prompt
        in_death_save = (
            engine.mode == GameMode.PROMPT
            and engine.current_prompt is not None
            and engine.current_prompt.kind == "death_save"
        )
        can_save = (
            engine.player is not None
            and engine.player.hit_points > 0
            and engine.mode != GameMode.COMBAT
            and not in_death_save
        )

        box_w = min(470, viewport.width - 36)
        box_h = min(492, viewport.height - 20)
        box = pygame.Rect(viewport.centerx - box_w // 2, viewport.centery - box_h // 2, box_w, box_h)
        draw_stone_panel(surface, box, bg=PANEL_DARK, border=BORDER_GOLD, ornate=True)

        hdr = "EXPEDITION MENU"
        hdr_w = self.fonts.heading.size(hdr)[0]
        draw_text_shadow(surface, self.fonts.heading, hdr, TEXT_GOLD, (box.centerx - hdr_w // 2, box.y + 16))

        sub_txt = (
            "Save before leaving so your descent is preserved."
            if can_save
            else "Saving is unavailable during combat or death saves."
        )
        sub_surf = self.fonts.small.render(sub_txt, True, TEXT_SOFT if can_save else BLOOD_BRIGHT)
        surface.blit(sub_surf, (box.centerx - sub_surf.get_width() // 2, box.y + 44))
        draw_divider(surface, box.x + 24, box.y + 68, box.width - 48, BORDER_GOLD)

        # Separate Music Volume & Sound FX Volume Sliders (click or drag smoothly!)
        slider_w = box.width - 56
        slider_x = box.x + 28
        self.music_slider_rect = pygame.Rect(slider_x, box.y + 104, slider_w, 12)
        self._draw_volume_slider(
            surface,
            "Music Volume",
            music_volume,
            self.music_slider_rect,
            fill_color=BLOOD_RED,
            muted=muted,
            mouse_pos=mouse_pos,
        )

        self.sfx_slider_rect = pygame.Rect(slider_x, box.y + 150, slider_w, 12)
        self._draw_volume_slider(
            surface,
            "Sound FX Volume",
            sfx_volume,
            self.sfx_slider_rect,
            fill_color=QUANTUM_BRIGHT,
            muted=muted,
            mouse_pos=mouse_pos,
        )
        draw_divider(surface, box.x + 24, box.y + 178, box.width - 48, BORDER_IRON)

        fs_lbl = "Switch to Windowed Mode" if fullscreen else "Switch to Fullscreen"
        specs = [
            ("close_system_menu", "Resume Expedition", "Esc", True, BORDER_GOLD),
            ("toggle_fullscreen", fs_lbl, "F11", True, BORDER_IRON),
            (
                "menu_save_title",
                "Save & Return to Title" if can_save else "Save & Return to Title (Unavailable)",
                "S",
                can_save,
                (110, 185, 220),
            ),
            ("return_title", "Return to Title (Without Saving)", "T", True, BORDER_IRON),
            (
                "menu_save_quit" if can_save else "quit_app",
                "Save & Quit Sauengard" if can_save else "Quit Sauengard (Without Saving)",
                "Q",
                True,
                BLOOD_BRIGHT,
            ),
        ]

        y = box.y + 192
        btn_w = box.width - 48
        avail = max(180, box.bottom - 14 - y)
        btn_h = min(42, max(32, (avail - 8 * (len(specs) - 1)) // len(specs)))
        for aid, lbl, hk, en, acc in specs:
            btn = UIButton(
                pygame.Rect(box.x + 24, y, btn_w, btn_h),
                aid,
                lbl,
                enabled=en,
                hotkey=hk,
                accent=acc if en else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos)
            y += btn_h + 8

