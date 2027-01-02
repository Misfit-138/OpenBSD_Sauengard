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

from sauengard.core.bestiary import BestiaryEntry, build_bestiary, filter_bestiary, format_bestiary_slain_label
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
    NECRO_PURPLE,
    PANEL_DARK,
    PANEL_INNER,
    PANEL_RAISED,
    POISON_GREEN,
    QUANTUM_BRIGHT,
    TEXT_BONE,
    TEXT_GOLD,
    TEXT_MUTED,
    TEXT_SOFT,
    FontSet,
    UIButton,
    draw_button,
    draw_divider,
    draw_ornate_banner_title,
    draw_ornate_input_field,
    draw_ornate_medieval_frame,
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
        self.sandbox_open: bool = False

        # Illustrated Bestiary state
        self.bestiary_open: bool = False
        self.bestiary_filter: str = "all"
        self.bestiary_selected_id: str = ""
        self.bestiary_list_scroll: int = 0
        self.bestiary_list_max_scroll: int = 0
        self.bestiary_list_visible_rows: int = 10
        self.bestiary_lore_scroll: int = 0
        self.bestiary_lore_max_scroll: int = 0
        self.bestiary_list_rect: pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self.bestiary_lore_rect: pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self._bestiary_cache: list[BestiaryEntry] | None = None
        self._bestiary_cache_source_id: int = 0
        self.quest_log_open: bool = False

        # Scrollable & pointer-driven prompt list state (Inventory, Blacksmith, Chemist, controller-ready focus)
        self.prompt_list_scroll: int = 0
        self.prompt_list_max_scroll: int = 0
        self.prompt_list_visible_rows: int = 8
        self.prompt_list_rect: pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self.prompt_focus_idx: int = -1
        self._last_prompt_kind: str = ""
        self._last_prompt_title: str = ""

        # Unified keyboard & gamepad focus state across Title, Grimoire, System Menu, Journal, Sandbox, & End Screen
        self.title_focus_id: str = "name_input"
        self.title_name_rect: pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self.title_focus_targets: list[tuple[str, pygame.Rect]] = []
        self.grimoire_focus_idx: int = 0
        self.system_focus_idx: int = 2  # Defaults to "Resume Expedition" button (sliders are 0 & 1)
        self.system_menu_order: list[tuple[str, bool]] = []
        self.abandon_confirm_target: str | None = None  # None | "title" | "quit"
        self.abandon_confirm_focus_idx: int = 0  # 0 = Stay (safe default), 1 = Abandon & Return/Quit
        self.quest_focus_idx: int = -1
        self.sandbox_focus_idx: int = -1
        self.end_focus_idx: int = 0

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
            "cloak_color": "charcoal",
        }
        self.preview_gear_idx: int = 0

        self.cutscene_id_active: str = ""
        self.cutscene_scroll: int = 0
        self.cutscene_max_scroll: int = 0
        self.cutscene_page_lines: int = 12
        self.cutscene_reached_bottom: bool = False
        self.cutscene_crawl_active: bool = False
        self.cutscene_crawl_px: float = 0.0
        self.cutscene_crawl_max_px: float = 0.0
        self.cutscene_crawl_speed: float = 34.0
        self.cutscene_crawl_line_h: int = 27
        self.last_bottom_dock_h: int = 0

    @staticmethod
    def is_crawl_cutscene_id(cutscene_id: str) -> bool:
        """Return True for cinematic auto-crawling story cutscenes ('The Fall of Tinbar' and 'The Deaf One')."""
        return cutscene_id in ("introduction", "deaf_one_1")

    def update_cutscene_crawl(self, dt: float) -> None:
        """Advance smooth bottom-up crawl automatically during 'The Fall of Tinbar' and 'The Deaf One'."""
        if not self.is_crawl_cutscene_id(self.cutscene_id_active) or not self.cutscene_crawl_active:
            return
        step = max(0.0, min(0.1, float(dt)))
        self.cutscene_crawl_px += self.cutscene_crawl_speed * step
        if self.cutscene_crawl_max_px > 0.0 and self.cutscene_crawl_px >= self.cutscene_crawl_max_px:
            self.cutscene_crawl_px = self.cutscene_crawl_max_px
            self.cutscene_crawl_active = False
            self.cutscene_reached_bottom = True

    def interrupt_cutscene_crawl(self, delta_lines: int) -> None:
        """Hand smooth manual scroll control to the player on mouse-wheel or key input."""
        self.cutscene_crawl_active = False
        if self.cutscene_crawl_max_px <= 0.0:
            return
        self.cutscene_crawl_px = max(
            0.0,
            min(self.cutscene_crawl_max_px, self.cutscene_crawl_px + delta_lines * self.cutscene_crawl_line_h),
        )
        if self.cutscene_crawl_px >= self.cutscene_crawl_max_px - 6.0:
            self.cutscene_reached_bottom = True

    def toggle_cutscene_crawl(self) -> None:
        """Pause or resume the auto-scrolling story crawl."""
        if not self.is_crawl_cutscene_id(self.cutscene_id_active):
            return
        if self.cutscene_crawl_active:
            self.cutscene_crawl_active = False
        else:
            if self.cutscene_crawl_max_px > 0.0 and self.cutscene_crawl_px >= self.cutscene_crawl_max_px - 2.0:
                self.cutscene_crawl_px = 0.0
            self.cutscene_crawl_active = True

    def button_at(self, pos: tuple[int, int]) -> UIButton | None:
        for btn in self.buttons:
            if btn.enabled and btn.rect.collidepoint(pos):
                return btn
        return None

    def get_bestiary_entries(self, engine: GameEngine) -> list[BestiaryEntry]:
        """Return cached weakest-to-strongest Bestiary entries for engine.data."""
        src_id = id(engine.data)
        if self._bestiary_cache is None or self._bestiary_cache_source_id != src_id:
            self._bestiary_cache = build_bestiary(engine.data)
            self._bestiary_cache_source_id = src_id
        return self._bestiary_cache

    def bestiary_discovered_ids(self, engine: GameEngine) -> set[str]:
        """Return canonical monster IDs discovered (encountered or slain) by the active hero."""
        p = engine.player
        if p is None:
            return set()
        seen: set[str] = set(p.encountered_monsters)
        for mid, cnt in p.slain_counts.items():
            if int(cnt) > 0:
                seen.add(mid)
        if int(p.crimson_ghost_stage) >= 1:
            seen.add("CrimsonGhost")
        return seen

    def is_bestiary_discovered(self, engine: GameEngine, monster_id: str) -> bool:
        """Return True only if the active hero has already encountered or slain `monster_id`."""
        return monster_id in self.bestiary_discovered_ids(engine)

    def get_filtered_bestiary(self, engine: GameEngine) -> list[BestiaryEntry]:
        """Return currently filtered Bestiary entries, falling back if hero-only filters are unavailable."""
        all_entries = self.get_bestiary_entries(engine)
        slain = engine.player.slain_counts if engine.player is not None else None
        discovered = self.bestiary_discovered_ids(engine)
        if self.bestiary_filter in ("slain", "discovered") and engine.player is None:
            self.bestiary_filter = "all"
        return filter_bestiary(all_entries, self.bestiary_filter, slain, discovered)

    def selected_bestiary_entry(self, engine: GameEngine) -> BestiaryEntry | None:
        """Return the currently selected BestiaryEntry within the active filter."""
        filtered = self.get_filtered_bestiary(engine)
        if not filtered:
            return None
        for entry in filtered:
            if entry.id == self.bestiary_selected_id:
                return entry
        self.bestiary_selected_id = filtered[0].id
        self.bestiary_lore_scroll = 0
        return filtered[0]

    def open_bestiary(self, engine: GameEngine) -> None:
        """Open the illustrated Bestiary, preferring the first discovered beast when available."""
        self.bestiary_open = True
        if self.bestiary_filter in ("slain", "discovered") and engine.player is None:
            self.bestiary_filter = "all"
        filtered = self.get_filtered_bestiary(engine)
        discovered = self.bestiary_discovered_ids(engine)
        if filtered:
            cur_valid = any(e.id == self.bestiary_selected_id for e in filtered)
            if not cur_valid or (discovered and self.bestiary_selected_id not in discovered):
                first_disc = next((e for e in filtered if e.id in discovered), None)
                self.bestiary_selected_id = first_disc.id if first_disc is not None else filtered[0].id
                self.bestiary_list_scroll = 0
                self.bestiary_lore_scroll = 0

    def set_bestiary_filter(self, filter_id: str, engine: GameEngine) -> None:
        """Switch the active Bestiary filter tab and reset scroll cleanly."""
        self.bestiary_filter = filter_id
        self.bestiary_list_scroll = 0
        self.bestiary_lore_scroll = 0
        filtered = self.get_filtered_bestiary(engine)
        if filtered and not any(e.id == self.bestiary_selected_id for e in filtered):
            self.bestiary_selected_id = filtered[0].id

    def select_bestiary_monster(self, monster_id: str) -> None:
        """Select a monster in the Bestiary and reset the lore pane scroll."""
        if monster_id != self.bestiary_selected_id:
            self.bestiary_selected_id = monster_id
            self.bestiary_lore_scroll = 0

    def step_bestiary_selection(self, delta: int, engine: GameEngine) -> None:
        """Move selection up/down by `delta` entries and keep the selected row in view."""
        filtered = self.get_filtered_bestiary(engine)
        if not filtered:
            return
        cur_idx = 0
        for i, e in enumerate(filtered):
            if e.id == self.bestiary_selected_id:
                cur_idx = i
                break
        new_idx = max(0, min(len(filtered) - 1, cur_idx + delta))
        if new_idx != cur_idx or not self.bestiary_selected_id:
            self.bestiary_selected_id = filtered[new_idx].id
            self.bestiary_lore_scroll = 0
        vis = max(1, self.bestiary_list_visible_rows)
        if new_idx < self.bestiary_list_scroll:
            self.bestiary_list_scroll = new_idx
        elif new_idx >= self.bestiary_list_scroll + vis:
            self.bestiary_list_scroll = new_idx - vis + 1
        self.bestiary_list_scroll = max(0, min(self.bestiary_list_max_scroll, self.bestiary_list_scroll))

    def scroll_bestiary_list(self, delta_rows: int) -> None:
        self.bestiary_list_scroll = max(
            0, min(self.bestiary_list_max_scroll, self.bestiary_list_scroll + delta_rows)
        )

    def scroll_bestiary_lore(self, delta_lines: int) -> None:
        self.bestiary_lore_scroll = max(
            0, min(self.bestiary_lore_max_scroll, self.bestiary_lore_scroll + delta_lines)
        )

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
        """Render the Character Creation & Load Hero title screen over the atmospheric title backdrop."""
        self.buttons.clear()
        w, h = surface.get_size()
        surface.fill(BG_ABYSS)

        # Cover-scale crumbling, burning Tinbar edge-to-edge with only a whisper-light atmospheric tint
        # so the moon, ravaged spires, blazing braziers, and great iron gates shine vividly!
        art = self.assets.get_artwork("cutscene.title_splash", w + 160, h + 160)
        if art is not None:
            scale = max(w / max(1, art.get_width()), h / max(1, art.get_height()))
            sw = max(w, int(round(art.get_width() * scale)))
            sh = max(h, int(round(art.get_height() * scale)))
            bg_scaled = pygame.transform.smoothscale(art, (sw, sh))
            surface.blit(bg_scaled, ((w - sw) // 2, (h - sh) // 2))
            shade = pygame.Surface((w, h), pygame.SRCALPHA)
            shade.fill((8, 6, 10, 44))
            surface.blit(shade, (0, 0))

        # Top-right forged medieval utility buttons: [INTRO] [SETTINGS] [BESTIARY] [M MUTE] [F11 FULL/WIN] [QUIT]
        quit_btn = UIButton(pygame.Rect(w - 104, 14, 90, 32), "quit_app", "QUIT", accent=BLOOD_BRIGHT)
        fs_btn = UIButton(
            pygame.Rect(w - 216, 14, 102, 32),
            "toggle_fullscreen",
            "WIN" if fullscreen else "FULL",
            hotkey="F11",
            accent=BORDER_GOLD if fullscreen else BORDER_IRON,
        )
        mute_btn = UIButton(
            pygame.Rect(w - 338, 14, 112, 32),
            "toggle_mute",
            "UNMUTE" if muted else "MUTE",
            hotkey="M",
            accent=BLOOD_BRIGHT if muted else BORDER_IRON,
        )
        bestiary_btn = UIButton(
            pygame.Rect(w - 466, 14, 118, 32),
            "open_bestiary",
            "BESTIARY",
            accent=BORDER_GOLD,
        )
        settings_btn = UIButton(
            pygame.Rect(w - 604, 14, 128, 32),
            "toggle_system_menu",
            "SETTINGS",
            hotkey="Esc",
            accent=BORDER_GOLD if self.system_menu_open else BORDER_IRON,
        )
        intro_btn = UIButton(
            pygame.Rect(w - 702, 14, 88, 32),
            "replay_intro",
            "INTRO",
            accent=BORDER_IRON,
        )
        for btn in (intro_btn, settings_btn, bestiary_btn, mute_btn, fs_btn, quit_btn):
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos, focused=(self.title_focus_id == btn.action_id))

        saves = list_saves(save_dir=engine.save_dir)[:4]
        save_block_h = (len(saves) * 38 + 42) if saves else 58
        stat_block_h = 128 if self.custom_stats_mode else 108
        box_w = min(612, w - 88)
        box_h = min(h - 110, 260 + stat_block_h + save_block_h)
        box = pygame.Rect((w - box_w) // 2, max(64, (h - box_h) // 2 + 12), box_w, box_h)
        # Translucent smoked-obsidian plaque so crumbling Tinbar & its iron gates remain visible right through!
        draw_ornate_medieval_frame(surface, box, bg=(12, 10, 16), alpha=146, border_gold=BORDER_GOLD, rim=28)

        y = draw_ornate_banner_title(
            surface,
            box.centerx,
            box.y + 18,
            "S A U E N G A R D",
            self.fonts.title,
            subtitle="Welcome to Sauengard",
            subtitle_font=self.fonts.body_bold,
            max_width=box.width - 44,
            title_color=TEXT_GOLD,
            accent_color=BORDER_GOLD,
        )
        y += 4

        focus_targets: list[tuple[str, pygame.Rect]] = []

        pad_x = 34
        inner_w = box.width - pad_x * 2
        draw_text_shadow(surface, self.fonts.small_bold, "INSCRIBE YOUR NAME:", TEXT_GOLD, (box.x + pad_x, y))
        trimmed_name = self.name_input.strip()
        if (0 < len(trimmed_name) <= 2) or (getattr(self, "name_too_short_error", False) and len(trimmed_name) <= 2):
            draw_text_shadow(surface, self.fonts.small_bold, "At least 3 letters required.", BLOOD_BRIGHT, (box.x + pad_x + 178, y))
        y += 22

        # Hero Name field + compact grimdark Random Name generator button (mouse-only & Steam Deck friendly!)
        rand_w = 96
        rand_gap = 8
        inp_rect = pygame.Rect(box.x + pad_x, y, inner_w - rand_w - rand_gap, 38)
        self.title_name_rect = inp_rect
        name_focused = (self.title_focus_id == "name_input")
        draw_ornate_input_field(
            surface,
            inp_rect,
            (self.name_input + "_") if name_focused else self.name_input,
            self.fonts.body_bold,
            border_color=TEXT_GOLD if name_focused else BORDER_IRON,
            alpha=194 if name_focused else 172,
        )
        if name_focused:
            pygame.draw.rect(surface, TEXT_GOLD, inp_rect.inflate(4, 4), 2, border_radius=5)
        focus_targets.append(("name_input", inp_rect))

        rand_btn = UIButton(
            pygame.Rect(inp_rect.right + rand_gap, y, rand_w, 38),
            "random_name",
            "Roll Name",
            accent=BORDER_GOLD,
        )
        self.buttons.append(rand_btn)
        draw_button(surface, rand_btn, self.fonts, mouse_pos, focused=(self.title_focus_id == "random_name"))
        focus_targets.append(("random_name", rand_btn.rect))
        y += 48

        # Male / Female forged choice plaques (dungeon sprite evolves with armor, weapons & helms!)
        cur_build = self.appearance.get("build", "warrior")
        sex_gap = 12
        sex_w = (inner_w - sex_gap) // 2
        for idx, (bid, blbl) in enumerate((("warrior", "Male"), ("valkyrie", "Female"))):
            selected = (cur_build == bid)
            aid = f"set_app:build:{bid}"
            sbtn = UIButton(
                pygame.Rect(box.x + pad_x + idx * (sex_w + sex_gap), y, sex_w, 36),
                aid,
                blbl,
                accent=BLOOD_BRIGHT if selected else BORDER_IRON,
            )
            self.buttons.append(sbtn)
            draw_button(surface, sbtn, self.fonts, mouse_pos, focused=(self.title_focus_id == aid))
            if selected:
                pygame.draw.rect(surface, TEXT_GOLD, sbtn.rect.inflate(-6, -6), 1, border_radius=2)
            focus_targets.append((aid, sbtn.rect))
        y += 48

        if not self.custom_stats_mode:
            # Six forged brass-rimmed medieval attribute shields instead of a plain text line
            defs = engine.data.rules["starting_stats"]["defaults"]
            stat_keys = ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma")
            chip_gap = 8
            chip_w = (inner_w - chip_gap * 5) // 6
            for i_st, sk in enumerate(stat_keys):
                cx = box.x + pad_x + i_st * (chip_w + chip_gap)
                crect = pygame.Rect(cx, y, chip_w, 36)
                chip = pygame.Surface(crect.size, pygame.SRCALPHA)
                chip.fill((14, 12, 18, 178))
                pygame.draw.rect(chip, (132, 108, 68, 200), chip.get_rect(), 1, border_radius=3)
                pygame.draw.line(chip, (206, 172, 104, 90), (3, 1), (chip_w - 4, 1), 1)
                surface.blit(chip, crect.topleft)
                k_txt = sk[:3].upper()
                v_txt = str(defs[sk])
                kw = self.fonts.micro.size(k_txt)[0]
                vw = self.fonts.small_bold.size(v_txt)[0]
                draw_text_shadow(surface, self.fonts.micro, k_txt, TEXT_MUTED, (crect.centerx - kw // 2, crect.y + 3))
                draw_text_shadow(surface, self.fonts.small_bold, v_txt, TEXT_GOLD, (crect.centerx - vw // 2, crect.y + 16))
            y += 46

            btn_gap = 12
            half_w = (inner_w - btn_gap) // 2
            start_btn = UIButton(
                pygame.Rect(box.x + pad_x, y, half_w, 42),
                "start_default",
                "Begin Descent",
                hotkey="Enter",
                enabled=True,
                accent=BLOOD_BRIGHT,
            )
            cust_btn = UIButton(
                pygame.Rect(box.x + pad_x + half_w + btn_gap, y, inner_w - half_w - btn_gap, 42),
                "toggle_custom_stats",
                "Customize Stat Pool [15..9]",
                accent=QUANTUM_BRIGHT,
            )
            self.buttons.extend([start_btn, cust_btn])
            draw_button(surface, start_btn, self.fonts, mouse_pos, focused=(self.title_focus_id == "start_default"))
            draw_button(surface, cust_btn, self.fonts, mouse_pos, focused=(self.title_focus_id == "toggle_custom_stats"))
            focus_targets.append(("start_default", start_btn.rect))
            focus_targets.append(("toggle_custom_stats", cust_btn.rect))
            y += 54
        else:
            next_idx = len(self.assigned_stats)
            if next_idx < len(self.stat_order):
                cur_stat = self.stat_order[next_idx].upper()
                draw_text_shadow(surface, self.fonts.body_bold, f"Assign value for {cur_stat}:", QUANTUM_BRIGHT, (box.x + pad_x, y))
                y += 26
                bx = box.x + pad_x
                for idx, val in enumerate(self.stat_pool):
                    aid = f"pick_stat:{idx}"
                    b = UIButton(pygame.Rect(bx, y, 68, 34), aid, str(val), accent=BORDER_GOLD)
                    self.buttons.append(b)
                    draw_button(surface, b, self.fonts, mouse_pos, focused=(self.title_focus_id == aid))
                    focus_targets.append((aid, b.rect))
                    bx += 76
                y += 42
            else:
                start_btn = UIButton(
                    pygame.Rect(box.x + pad_x, y, 326, 40),
                    "start_custom",
                    "Begin Descent",
                    hotkey="Enter",
                    enabled=True,
                    accent=BLOOD_BRIGHT,
                )
                self.buttons.append(start_btn)
                draw_button(surface, start_btn, self.fonts, mouse_pos, focused=(self.title_focus_id == "start_custom"))
                focus_targets.append(("start_custom", start_btn.rect))
                y += 48

            assigned_str = "   ".join(f"{k[:3].upper()} {v}" for k, v in self.assigned_stats.items())
            if assigned_str:
                draw_text_shadow(surface, self.fonts.small_bold, assigned_str, TEXT_GOLD, (box.x + pad_x, y))
                y += 22
            rst_btn = UIButton(pygame.Rect(box.x + pad_x, y, 195, 30), "toggle_custom_stats", "Reset / Use Defaults")
            self.buttons.append(rst_btn)
            draw_button(surface, rst_btn, self.fonts, mouse_pos, focused=(self.title_focus_id == "toggle_custom_stats"))
            focus_targets.append(("toggle_custom_stats", rst_btn.rect))
            y += 40

        draw_divider(surface, box.x + pad_x, y, inner_w, BORDER_GOLD)
        y += 12
        draw_text_shadow(surface, self.fonts.small_bold, "LOAD SAVED EXPEDITION:", TEXT_GOLD, (box.x + pad_x, y))
        y += 24
        if not saves:
            draw_text_shadow(surface, self.fonts.small, "No saved characters found yet.", TEXT_MUTED, (box.x + pad_x, y))
        else:
            for s in saves:
                if y + 34 > box.bottom - 12:
                    break
                aid = f"load_save:{s['path']}"
                if s.get("suspended"):
                    loc = f"SUSPENDED • Depth {s['dungeon_level']}"
                    acc = (132, 190, 224)
                elif s.get("in_town", True):
                    loc = "Fieldenberg"
                    acc = BORDER_GOLD
                else:
                    loc = f"Depth {s['dungeon_level']}"
                    acc = BORDER_GOLD
                lbl = f"{s['name']}  •  Lv {s['level']}  •  {loc}  •  {s['gold']} GP"
                b = UIButton(pygame.Rect(box.x + pad_x, y, inner_w, 34), aid, lbl, accent=acc)
                self.buttons.append(b)
                draw_button(surface, b, self.fonts, mouse_pos, focused=(self.title_focus_id == aid))
                focus_targets.append((aid, b.rect))
                y += 38

        # Top-right utility buttons sit at the end of the Tab cycle so Tab starts right on Hero creation
        for btn in (intro_btn, settings_btn, bestiary_btn, mute_btn, fs_btn, quit_btn):
            focus_targets.append((btn.action_id, btn.rect))
        self.title_focus_targets = focus_targets
        valid_ids = {tid for tid, _ in focus_targets}
        if self.title_focus_id not in valid_ids:
            self.title_focus_id = "name_input"

    def step_title_focus(self, delta: int) -> None:
        """Cycle focus across Title Screen controls via Tab / Shift+Tab (or LB / RB)."""
        from sauengard.gfx.focus import step_focus_id

        ids = [tid for tid, _ in self.title_focus_targets]
        if not ids:
            return
        self.title_focus_id = step_focus_id(self.title_focus_id, ids, delta)

    def step_title_focus_2d(self, direction: Any) -> None:
        """Move Title Screen focus spatially with Arrow keys / Gamepad D-pad."""
        from sauengard.gfx.focus import step_2d_focus

        if not self.title_focus_targets:
            return
        ids = [tid for tid, _ in self.title_focus_targets]
        rects = [r for _, r in self.title_focus_targets]
        cur = ids.index(self.title_focus_id) if self.title_focus_id in ids else 0
        nxt = step_2d_focus(rects, cur, direction)
        if 0 <= nxt < len(ids):
            self.title_focus_id = ids[nxt]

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
        """Render the legacy fallback Fieldenberg hub card menu (superseded by navigable 2.5D town)."""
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
            # Light atmospheric veil so medieval Fieldenberg lanterns, gables & gnarled trees glow richly through!
            veil = pygame.Surface(viewport.size, pygame.SRCALPHA)
            veil.fill((8, 7, 12, 48))
            surface.blit(veil, viewport.topleft)
        surface.set_clip(prev_clip)

        # Translucent smoked-obsidian & wrought-iron plaque centered over the medieval town scene
        pad_x = max(72, min(124, viewport.width // 8))
        panel_w = max(420, viewport.width - pad_x * 2)
        panel_h = min(max(468, viewport.height - 52), 532)
        panel = pygame.Rect(
            viewport.centerx - panel_w // 2,
            viewport.centery - panel_h // 2,
            panel_w,
            panel_h,
        )
        draw_ornate_medieval_frame(surface, panel, bg=(13, 11, 17), alpha=168, border_gold=BORDER_GOLD)

        y = draw_ornate_banner_title(
            surface,
            panel.centerx,
            panel.y + 18,
            "Town of Fieldenberg",
            self.fonts.title,
            subtitle="Shadowed hamlet beneath the Black Mountain.",
            subtitle_font=self.fonts.body,
            max_width=panel.width - 44,
            title_color=TEXT_GOLD,
            accent_color=BORDER_GOLD,
        )
        y += 6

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
            ("open_bestiary", "Bestiary", "F", (196, 146, 76)),
            ("town:s", "Save Character", "S", (110, 185, 220)),
        ]
        y = panel.y + 108
        bw = min(468, panel.width - 64)
        bx = panel.centerx - bw // 2
        avail_h = max(240, panel.bottom - 20 - y)
        gap = 7 if panel.height >= 490 else 5
        btn_h = min(42, max(32, (avail_h - gap * (len(choices) - 1)) // len(choices)))
        step_y = btn_h + gap
        for aid, lbl, hk, acc in choices:
            if y + btn_h > panel.bottom - 14:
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
        """Render the Quantum Spellbook modal listing unlocked spells, QE costs, and cast buttons."""
        self.buttons.clear()
        if engine.player is None:
            return
        p = engine.player
        in_combat = (engine.mode == GameMode.COMBAT)

        # Dim ONLY the viewport so the right-hand Hero Sheet & Chronicle remain 100% readable!
        dim = pygame.Surface(viewport.size, pygame.SRCALPHA)
        dim.fill((0, 0, 0, 175))
        surface.blit(dim, viewport.topleft)

        box_w = min(716, viewport.width - 56)
        box_h = min(520, viewport.height - 54)
        box = pygame.Rect(viewport.centerx - box_w // 2, viewport.centery - box_h // 2, box_w, box_h)
        draw_ornate_medieval_frame(surface, box, bg=(16, 13, 24), alpha=202, border_gold=QUANTUM_BRIGHT, rim=22)

        hdr = f"CODEX OF WYRDNESS   •   QLv {p.quantum_level}   •   QU {p.quantum_units}/{p.maximum_quantum_units}"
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
        if spells:
            if not (0 <= self.grimoire_focus_idx < len(spells)):
                self.grimoire_focus_idx = 0
        else:
            self.grimoire_focus_idx = -1

        sy = box.y + 100
        self.hovered_spell_desc = ""
        focused_desc = ""
        for sp_idx, sp in enumerate(spells):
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
            is_foc = (sp_idx == self.grimoire_focus_idx)
            draw_button(surface, btn, self.fonts, mouse_pos, focused=is_foc)
            if is_foc:
                focused_desc = sp["description"]
            if btn.rect.collidepoint(mouse_pos):
                self.hovered_spell_desc = sp["description"]
            sy += 48

        desc_rect = pygame.Rect(box.x + 20, box.bottom - 108, box.width - 40, 92)
        draw_stone_panel(surface, desc_rect, bg=PANEL_INNER, border=BORDER_IRON, ornate=True)
        desc = self.hovered_spell_desc or focused_desc or (spells[0]["description"] if spells else "Hover a Quantum Effect to read its rules.")
        dy = desc_rect.y + 10
        for ln in wrap_text(desc, self.fonts.small, desc_rect.width - 20)[:4]:
            surface.blit(self.fonts.small.render(ln, True, TEXT_SOFT), (desc_rect.x + 12, dy))
            dy += 19

    def step_grimoire_tier(self, engine: GameEngine, delta: int) -> None:
        """Cycle across unlocked Quantum Grimoire tiers (Left/Right or Tab/Shift+Tab / LB/RB)."""
        if engine.player is None:
            return
        max_tier = max(1, min(6, int(engine.player.quantum_level)))
        if max_tier <= 1:
            self.grimoire_tier = 1
            return
        cur = max(1, min(max_tier, self.grimoire_tier))
        self.grimoire_tier = ((cur - 1 + delta) % max_tier) + 1
        spells = engine.data.spells_by_tier.get(self.grimoire_tier, [])
        in_combat = (engine.mode == GameMode.COMBAT)
        first_ok = next((i for i, sp in enumerate(spells) if can_cast_spell(engine.player, sp, in_combat=in_combat)[0]), 0)
        self.grimoire_focus_idx = first_ok if spells else -1

    def step_grimoire_spell(self, engine: GameEngine, delta: int) -> None:
        """Step keyboard/gamepad focus up/down across spells in the currently open Grimoire tier."""
        spells = engine.data.spells_by_tier.get(self.grimoire_tier, [])
        if not spells:
            self.grimoire_focus_idx = -1
            return
        if not (0 <= self.grimoire_focus_idx < len(spells)):
            self.grimoire_focus_idx = 0 if delta >= 0 else len(spells) - 1
        else:
            self.grimoire_focus_idx = (self.grimoire_focus_idx + delta) % len(spells)

    def focused_grimoire_action(self, engine: GameEngine) -> str | None:
        """Return `cast_spell:<id>` if the focused Grimoire spell is currently castable."""
        if engine.player is None:
            return None
        spells = engine.data.spells_by_tier.get(self.grimoire_tier, [])
        if not (0 <= self.grimoire_focus_idx < len(spells)):
            return None
        sp = spells[self.grimoire_focus_idx]
        ok, _reason = can_cast_spell(engine.player, sp, in_combat=(engine.mode == GameMode.COMBAT))
        return f"cast_spell:{sp['id']}" if ok else None

    # -----------------------------------------------------------------------
    # 4. Non-Obscuring Interactive Prompt Modal (Anchored inside Viewport!)
    # -----------------------------------------------------------------------

    _DUNGEON_BOTTOM_DOCK_KINDS: frozenset[str] = frozenset(
        {
            "encounter_intro",
            "combat_beat",
            "theft_spotted",
            "theft_vanished",
            "treasure_chest",
            "quantum_chest",
            "altar",
            "throne",
            "fountain",
            "quantum_cube",
            "grey_misty_cube",
            "iron_safe",
            "fallen_adventurer",
            "scrying_obelisk",
            "wishing_well",
            "black_mirror",
            "runic_forge",
            "pit",
            "pit_rope",
            "elevator",
            "teleporter_waypoint",
            "town_staircase",
            "ascend_staircase",
            "outcome",
            "chest_outcome",
            "safe_outcome",
            "cube_outcome",
            "equip_item",
        }
    )

    _PROMPT_PROP_ART: dict[str, str] = {
        "fallen_adventurer": "fallen_adventurer",
        "iron_safe": "iron_safe",
        "quantum_cube": "quantum_cube",
        "grey_misty_cube": "grey_misty_cube",
        "scrying_obelisk": "scrying_obelisk",
        "wishing_well": "wishing_well",
        "black_mirror": "black_mirror",
        "runic_forge": "runic_forge",
        "altar": "altar",
        "throne": "throne",
        "fountain": "fountain",
        "treasure_chest": "treasure_chest",
        "quantum_chest": "quantum_treasure_chest",
        "pit": "pit",
        "pit_rope": "pit",
        "elevator": "elevator",
        "teleporter_waypoint": "teleporter",
        "town_staircase": "staircase",
        "ascend_staircase": "staircase",
    }

    def _build_monster_portrait_card(
        self,
        monster_id: str,
        size: int,
        *,
        crimson: bool = True,
        is_boss: bool = False,
        is_bounty: bool = False,
        mimic_form: dict[str, Any] | None = None,
        player: Any = None,
    ) -> pygame.Surface:
        """Build a blackened-iron framed grimdark Monster Portrait Vignette for encounter, robbery & reaction cards."""
        sz = max(56, int(size))
        card = pygame.Surface((sz, sz), pygame.SRCALPHA)
        pygame.draw.rect(card, (16, 12, 17, 246), card.get_rect(), border_radius=6)

        # Continuous soft radial aura behind creature (crimson for hostile/robbery, warm amber for friendly)
        aura_r = int(sz * 0.56)
        aura_col = (135, 30, 36) if crimson else (126, 86, 44)
        aura = self._get_camp_radial_glow(aura_r, aura_col, power=2.2)
        card.blit(aura, (sz // 2 - aura_r, int(sz * 0.54) - aura_r), special_flags=pygame.BLEND_RGB_ADD)

        # Resolve Doppelgänger shifted likeness if present, else the monster's high-res painted sprite
        spr: pygame.Surface | None = None
        if isinstance(mimic_form, dict):
            mk = str(mimic_form.get("kind", ""))
            if mk == "player" and player is not None:
                spr = self.assets.get_player_sprite(player, size=sz, direction="se")
            elif mk == "ally" and mimic_form.get("ally_id"):
                spr = self.assets.get_ally_sprite(str(mimic_form["ally_id"]), size=sz, direction="se")
            elif mk == "monster" and mimic_form.get("monster_id"):
                spr = self.assets.get_monster_sprite(str(mimic_form["monster_id"]), size=sz)
        if spr is None:
            spr = self.assets.get_monster_sprite(monster_id, size=sz)

        if spr is not None:
            mb = spr.get_bounding_rect(min_alpha=24)
            trimmed = spr.subsurface(mb) if (mb.width > 4 and mb.height > 4) else spr
            tw, th = trimmed.get_size()
            pad = 10
            scale = min((sz - pad * 2) / max(1, tw), (sz - pad * 2) / max(1, th))
            fw, fh = max(1, int(round(tw * scale))), max(1, int(round(th * scale)))
            scaled = pygame.transform.smoothscale(trimmed, (fw, fh))
            sh = self._get_camp_contact_shadow(max(24, int(fw * 0.85)), max(8, int(sz * 0.12)), peak_alpha=170)
            card.blit(sh, (sz // 2 - sh.get_width() // 2, sz - 8 - sh.get_height() // 2))
            card.blit(scaled, (sz // 2 - fw // 2, sz - 7 - fh))

        # Double-beveled oil-quenched blackened-iron frame with crimson/gold inner rim + corner rivets
        outer_col = (54, 52, 58, 255)
        inner_col = (224, 182, 92, 235) if (is_boss or is_bounty) else ((196, 60, 68, 235) if crimson else (164, 132, 86, 225))
        pygame.draw.rect(card, outer_col, card.get_rect(), 2, border_radius=6)
        pygame.draw.rect(card, inner_col, card.get_rect().inflate(-4, -4), 1, border_radius=4)
        for rx, ry in ((5, 5), (sz - 6, 5), (5, sz - 6), (sz - 6, sz - 6)):
            pygame.draw.circle(card, (118, 114, 120, 230), (rx, ry), 2)
        return card

    def draw_prompt(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        prompt: PendingPrompt,
        mouse_pos: tuple[int, int],
        *,
        player: Any = None,
    ) -> None:
        """Render interactive prompts cleanly inside `viewport` (never obscuring Hero/Props or Chronicle Log!)."""
        self.buttons.clear()

        if prompt.kind == "camp_diorama":
            self._draw_camp_diorama(surface, viewport, prompt, mouse_pos, player=player)
            return

        ctx = prompt.context or {}
        backdrop_id = ctx.get("backdrop")
        if not backdrop_id and ctx.get("dock") != "bottom":
            if prompt.kind.startswith("tavern"):
                backdrop_id = "tavern"
            elif prompt.kind.startswith("blacksmith"):
                backdrop_id = "blacksmith"
            elif prompt.kind.startswith("chemist"):
                backdrop_id = "chemist"

        scene_bg = self.assets.get_backdrop(str(backdrop_id), viewport.width, viewport.height) if backdrop_id else None
        has_scene_bg = scene_bg is not None
        is_teleporter_event = bool(ctx.get("teleporter_event"))
        is_bottom_dock = (
            (ctx.get("dock") == "bottom")
            or (
                prompt.kind in self._DUNGEON_BOTTOM_DOCK_KINDS
                and not has_scene_bg
                and not is_teleporter_event
            )
        )

        if scene_bg is not None:
            # Show the full-bleed medieval Tavern / Blacksmith / Chemist interior right in the main pane!
            surface.blit(scene_bg, viewport.topleft)
            scrim = pygame.Surface(viewport.size, pygame.SRCALPHA)
            scrim.fill((8, 6, 11, 24))
            surface.blit(scrim, viewport.topleft)
        elif not is_bottom_dock:
            # Dim ONLY centered full-screen prompts (Death Save / Teleporter Warp / Equipment Pack) —
            # Bottom-docked dungeon prompts NEVER dim the dungeon so Hero + Prop + Monster stay 100% bright!
            dim = pygame.Surface(viewport.size, pygame.SRCALPHA)
            dim.fill((0, 0, 0, 155))
            surface.blit(dim, viewport.topleft)

        is_death = (prompt.kind == "death_save")
        is_encounter = (prompt.kind == "encounter_intro")
        is_boss_enc = is_encounter and bool(ctx.get("is_boss"))
        is_theft = prompt.kind in ("theft_spotted", "theft_vanished")
        is_combat_beat = (prompt.kind == "combat_beat")
        is_combat_danger = is_combat_beat and bool(ctx.get("danger"))
        is_combat_initiative = is_combat_beat and bool(ctx.get("initiative"))
        is_scrollable = bool(ctx.get("scrollable"))
        is_pointer_menu = bool(ctx.get("pointer_menu"))
        is_crimson = (
            is_death
            or is_encounter
            or is_theft
            or (is_combat_beat and not is_combat_initiative)
            or prompt.kind.startswith("crimson_ghost_")
        )
        frame_rim = 14 if is_bottom_dock else 22
        box_w = (viewport.width - (frame_rim * 2 + 16)) if is_bottom_dock else min(706 if has_scene_bg else 656, viewport.width - (frame_rim * 2 + 16))

        if prompt.kind != self._last_prompt_kind or prompt.title != self._last_prompt_title:
            self._last_prompt_kind = prompt.kind
            self._last_prompt_title = prompt.title
            self.prompt_list_scroll = 0
            self.prompt_focus_idx = -1

        if is_scrollable and len(prompt.options) >= 1:
            scroll_opts = prompt.options[:-1]
            footer_opt = prompt.options[-1]
        else:
            scroll_opts = []
            footer_opt = None

        n_opts = len(prompt.options)
        use_two_col = is_bottom_dock and (not is_scrollable) and (2 <= n_opts <= 4)
        if is_scrollable:
            btn_h, gap = 31, 4
        elif is_bottom_dock:
            btn_h, gap = 34, 6
        elif n_opts >= 9:
            btn_h, gap = 28, 4
        elif n_opts >= 7:
            btn_h, gap = 31, 5
        elif n_opts >= 5:
            btn_h, gap = 35, 6
        else:
            btn_h, gap = 39, 7

        body_line_h = 20 if is_bottom_dock else 23
        if is_scrollable:
            vis_rows_target = min(max(1, len(scroll_opts)), 7)
            options_block = vis_rows_target * (btn_h + gap) + 28 + 38
        elif use_two_col:
            n_rows = (n_opts + 1) // 2
            options_block = n_rows * (btn_h + gap) - gap
        else:
            options_block = max(1, n_opts) * (btn_h + gap) - gap

        max_box_h = min(268, int(viewport.height * 0.44)) if is_bottom_dock else (viewport.height - (frame_rim * 2 + 16))
        # Compute how much vertical space remains for the portrait/prop emblem + prose above the option buttons
        max_header_h = max(68 if is_bottom_dock else 124, max_box_h - 94 - options_block)

        monster_spr_id = str(ctx.get("monster_sprite_id", "") or "")
        if is_bottom_dock:
            if monster_spr_id:
                emb_sz = max(64, min(86, max_header_h))
                art = self._build_monster_portrait_card(
                    monster_spr_id,
                    emb_sz,
                    crimson=is_crimson,
                    is_boss=is_boss_enc,
                    is_bounty=bool(ctx.get("monster_is_bounty")),
                    mimic_form=ctx.get("monster_mimic"),
                    player=player,
                )
            else:
                prop_key = self._PROMPT_PROP_ART.get(prompt.kind)
                if prop_key:
                    raw_prop = self.assets.get_prop(prop_key)
                    emb_sz = max(56, min(74, max_header_h))
                    emblem = pygame.Surface((emb_sz, emb_sz), pygame.SRCALPHA)
                    emblem.fill((18, 15, 22, 230))
                    scaled_p = pygame.transform.smoothscale(raw_prop, (emb_sz - 6, emb_sz - 6))
                    emblem.blit(scaled_p, (3, 3))
                    art = emblem
                else:
                    art = None
        elif monster_spr_id:
            card_sz = max(84, min(116, max_header_h))
            art = self._build_monster_portrait_card(
                monster_spr_id,
                card_sz,
                crimson=is_crimson,
                is_boss=is_boss_enc,
                is_bounty=bool(ctx.get("monster_is_bounty")),
                mimic_form=ctx.get("monster_mimic"),
                player=player,
            )
        elif ctx.get("crimson_skull_relief"):
            # Carved weathered-granite stone medallion showcasing the unexplained overnight Crimson Ghost skull etching
            med_sz = min(136, max_header_h)
            med = pygame.Surface((med_sz, med_sz), pygame.SRCALPHA)
            pygame.draw.rect(med, (44, 42, 46, 244), med.get_rect(), border_radius=8)
            pygame.draw.rect(med, (132, 34, 46, 235), med.get_rect(), 2, border_radius=8)
            pygame.draw.rect(med, (78, 74, 80, 200), med.get_rect().inflate(-8, -8), 1, border_radius=6)
            sk_relief = self.assets.get_town_sprite("cairn_crimson_skull_relief", med_sz - 16, med_sz - 16)
            if sk_relief is not None:
                med.blit(sk_relief, ((med_sz - sk_relief.get_width()) // 2, (med_sz - sk_relief.get_height()) // 2))
            art = med
        elif has_scene_bg:
            target_port_h = min(265 if n_opts <= 5 else 218, max_header_h)
            target_port_w = max(108, int(target_port_h * 0.75))
            art = self.assets.get_artwork(prompt.portrait, target_port_w, target_port_h) if prompt.portrait else None
        else:
            target_port_h = min(210, max_header_h)
            target_port_w = max(108, int(target_port_h * 0.77))
            art = self.assets.get_artwork(prompt.portrait, target_port_w, target_port_h) if prompt.portrait else None

        # Responsive modal header layout: ensure long titles (e.g., Latin epitaphs + subtitles) NEVER spill past the ornate gold frame!
        title_max_w = max(160, box_w - 44)
        raw_title = prompt.title or ""
        title_render_lines: list[tuple[Any, str, bool]] = []  # (font, text, is_subtitle)
        if self.fonts.heading.size(raw_title)[0] <= title_max_w:
            title_render_lines.append((self.fonts.heading, raw_title, False))
        else:
            sep = "  —  " if "  —  " in raw_title else (" — " if " — " in raw_title else None)
            if sep is not None:
                main_t, sub_t = [seg.strip() for seg in raw_title.split(sep, 1)]
                main_font = self.fonts.heading if self.fonts.heading.size(main_t)[0] <= title_max_w else self.fonts.body_bold
                for ln in wrap_text(main_t, main_font, title_max_w)[:2]:
                    title_render_lines.append((main_font, ln, False))
                for ln in wrap_text(sub_t, self.fonts.small, title_max_w)[:2]:
                    title_render_lines.append((self.fonts.small, ln, True))
            else:
                t_font = self.fonts.body_bold
                for ln in wrap_text(raw_title, t_font, title_max_w)[:2]:
                    title_render_lines.append((t_font, ln, False))
        if not title_render_lines:
            title_render_lines.append((self.fonts.heading, raw_title, False))
        title_block_h = sum((26 if fnt is self.fonts.heading else (21 if fnt is self.fonts.body_bold else 18)) for fnt, _, _ in title_render_lines)
        title_extra_h = max(0, title_block_h - 26)

        text_w = box_w - 48 - ((art.get_width() + 20) if art is not None else 0)
        enc_stats = str(ctx.get("stats_line", "")) if is_encounter else ""
        enc_traits = str(ctx.get("traits_line", "")) if is_encounter else ""
        enc_extra_h = (34 if enc_stats else 0) + (22 if enc_traits else 0)

        status_note_txt = str(ctx.get("status_note", "") or "").strip()
        note_lines = wrap_text(status_note_txt, self.fonts.small, max(160, box_w - 64))[:4] if status_note_txt else []
        note_block_h = (len(note_lines) * 18 + 20) if note_lines else 0

        body_font = self.fonts.body
        if is_bottom_dock:
            # Dynamically fit dungeon & guardian descriptions cleanly above the option buttons with zero truncation!
            fixed_dock_h = 82 + title_extra_h + enc_extra_h + options_block + note_block_h
            avail_text_h = max(body_line_h * 2, max_box_h - fixed_dock_h)
            wrapped_regular = wrap_text(prompt.body, self.fonts.body, text_w)
            if len(wrapped_regular) * body_line_h > avail_text_h:
                body_font = self.fonts.small
                body_line_h = 17
                wrapped_small = wrap_text(prompt.body, body_font, text_w)
                if len(wrapped_small) * body_line_h > (max_box_h - fixed_dock_h):
                    # Expand bottom dock cleanly so long boss/guardian prose never truncates or collides with Continue
                    max_box_h = min(
                        int(viewport.height * 0.56),
                        max(max_box_h, fixed_dock_h + len(wrapped_small) * body_line_h + 6),
                    )
                avail_text_h = max(body_line_h * 2, max_box_h - fixed_dock_h)
                max_body = max(3, avail_text_h // body_line_h)
                body_lines = wrapped_small[:max_body]
            else:
                max_body = max(3, avail_text_h // body_line_h)
                body_lines = wrapped_regular[:max_body]
        elif is_scrollable:
            max_body = 9
            body_lines = wrap_text(prompt.body, body_font, text_w)[:max_body]
        else:
            avail_text_h = max(body_line_h * 4, max_box_h - 106 - title_extra_h - options_block - enc_extra_h - note_block_h)
            wrapped_regular = wrap_text(prompt.body, body_font, text_w)
            if len(wrapped_regular) * body_line_h <= avail_text_h:
                body_lines = wrapped_regular
            else:
                body_font = self.fonts.small
                body_line_h = 18
                wrapped_small = wrap_text(prompt.body, body_font, text_w)
                if len(wrapped_small) * body_line_h > avail_text_h:
                    body_line_h = 16
                max_body = max(6, avail_text_h // body_line_h)
                body_lines = wrapped_small[:max_body]

        header_block = max(
            (art.get_height() + 6) if art is not None else 0,
            len(body_lines) * body_line_h + enc_extra_h + note_block_h + (112 if is_death else (8 if is_bottom_dock else 14)),
        )
        min_box_h = (132 if is_bottom_dock else 240) + title_extra_h
        box_h = min(max_box_h, max(min_box_h, (66 if is_bottom_dock else 76) + title_extra_h + header_block + options_block + 16))

        if is_bottom_dock:
            # Dock cleanly along the bottom edge of the viewport so Hero, Allies, Prop & Monster stay 100% unobstructed!
            box_y = viewport.bottom - box_h - (frame_rim + 4)
            self.last_bottom_dock_h = box_h + frame_rim + 4
        else:
            self.last_bottom_dock_h = 0
            # Anchor slightly lower on interior scenes so the upper rafters, hearth, or forge glow visibly above!
            box_y = viewport.centery - box_h // 2
            if has_scene_bg and (viewport.height - box_h) > (frame_rim * 2 + 40):
                box_y = min(viewport.bottom - box_h - (frame_rim + 10), box_y + min(28, (viewport.height - box_h) // 5))
            box_y = max(viewport.top + frame_rim + 8, min(viewport.bottom - box_h - frame_rim - 8, box_y))
        box = pygame.Rect(viewport.centerx - box_w // 2, box_y, box_w, box_h)
        is_cube_event = prompt.kind in (
            "quantum_cube",
            "cube_outcome",
            "grey_misty_cube",
            "scrying_obelisk",
            "black_mirror",
            "runic_forge",
        )
        is_level_drop = is_teleporter_event and int(ctx.get("level_delta", 0)) > 0
        emerald_border = (86, 204, 124)
        emerald_title = (132, 234, 158)
        poison_border = (84, 214, 102)
        poison_title = (128, 242, 138)
        necro_border = (176, 86, 230)
        necro_title = (212, 136, 250)
        spell_fail_border = (156, 126, 198)
        spell_fail_title = (212, 186, 244)
        aff_theme = str(ctx.get("affliction_theme", "")) if is_combat_beat else ""
        if aff_theme == "poison":
            border = poison_border
        elif aff_theme == "necrotic":
            border = necro_border
        elif aff_theme == "spell_fail":
            border = spell_fail_border
        elif is_combat_initiative:
            border = emerald_border
        elif is_crimson or is_level_drop:
            border = BLOOD_BRIGHT
        elif is_teleporter_event or is_cube_event:
            border = QUANTUM_BRIGHT
        else:
            border = BORDER_GOLD

        title_low = (prompt.title or "").lower()
        if aff_theme == "spell_fail":
            prompt_mood = "wyrd"
        elif any(k in title_low for k in ("slumbering bear", "tavern", "at the bar", "jenna")):
            prompt_mood = "tavern"
        elif any(k in title_low for k in ("lucino", "blacksmith", "forge", "anvil")):
            prompt_mood = "forge"
        elif any(k in title_low for k in ("jahns", "chemist", "apothecary")):
            prompt_mood = "apothecary"
        elif is_teleporter_event or is_cube_event or any(k in title_low for k in ("wyrd", "quantum", "obelisk", "mirror", "shrine")):
            prompt_mood = "wyrd"
        else:
            prompt_mood = "candle"

        if is_bottom_dock:
            if aff_theme == "poison":
                panel_bg = (12, 27, 15)
            elif aff_theme == "necrotic":
                panel_bg = (24, 11, 32)
            elif aff_theme == "spell_fail":
                panel_bg = (21, 14, 28)
            elif is_combat_initiative:
                panel_bg = (11, 24, 16)
            elif is_theft or is_combat_danger:
                panel_bg = (26, 11, 16)
            else:
                panel_bg = (13, 10, 16)
            draw_ornate_medieval_frame(
                surface,
                box,
                bg=panel_bg,
                alpha=206,
                border_gold=border,
                rim=frame_rim,
                show_crest=False,
                lighting_mood=prompt_mood,
            )
        elif has_scene_bg:
            draw_ornate_medieval_frame(
                surface,
                box,
                bg=(13, 10, 16),
                alpha=178,
                border_gold=border,
                rim=frame_rim,
                show_crest=True,
                lighting_mood=prompt_mood,
            )
        else:
            if is_level_drop:
                panel_bg = (30, 12, 24)
            elif is_teleporter_event or is_cube_event:
                panel_bg = (18, 12, 28)
            else:
                panel_bg = (30, 12, 16) if is_boss_enc else ((24, 13, 17) if is_encounter else PANEL_DARK)
            draw_ornate_medieval_frame(
                surface,
                box,
                bg=panel_bg,
                alpha=212 if (is_teleporter_event or is_cube_event) else 202,
                border_gold=border,
                rim=frame_rim,
                show_crest=True,
                lighting_mood=prompt_mood,
            )
            if is_boss_enc or is_teleporter_event or is_cube_event:
                # Extra gold inner trim around Bosses, Quantum Teleporter shifts, and Multicolored Cube events!
                pygame.draw.rect(surface, BORDER_GOLD, box.inflate(-8, -8), 1, border_radius=3)

        if aff_theme == "poison":
            title_col = poison_title
        elif aff_theme == "necrotic":
            title_col = necro_title
        elif aff_theme == "spell_fail":
            title_col = spell_fail_title
        elif is_combat_initiative:
            title_col = emerald_title
        elif is_crimson or is_level_drop:
            title_col = BLOOD_BRIGHT
        elif is_teleporter_event or is_cube_event:
            title_col = QUANTUM_BRIGHT
        else:
            title_col = TEXT_GOLD
        ty_cur = box.y + 15
        sub_col = (196, 178, 146) if title_col == TEXT_GOLD else tuple(max(40, int(c * 0.82)) for c in title_col)
        for t_fnt, t_ln, is_sub in title_render_lines:
            draw_text_shadow(surface, t_fnt, t_ln, sub_col if is_sub else title_col, (box.x + 22, ty_cur))
            ty_cur += 26 if t_fnt is self.fonts.heading else (21 if t_fnt is self.fonts.body_bold else 18)
        draw_divider(surface, box.x + 22, box.y + 47 + title_extra_h, box.width - 44, BORDER_GOLD if (is_boss_enc or is_teleporter_event or is_cube_event) else border)

        content_top = box.y + 58 + title_extra_h
        text_x = box.x + 22
        if art is not None:
            pr = pygame.Rect(box.x + 22, content_top, art.get_width(), art.get_height())
            surface.blit(art, pr.topleft)
            pygame.draw.rect(surface, border, pr, 2)
            pygame.draw.rect(surface, (28, 22, 18), pr.inflate(-4, -4), 1)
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

        # Hard text-bottom ceiling above the status callout + option buttons so buttons NEVER cover a single line of text
        text_bottom_limit = box.bottom - options_block - note_block_h - 20
        for ln in body_lines:
            if by + body_line_h > text_bottom_limit and not is_death:
                break
            draw_rich_line(surface, body_font, ln, TEXT_BONE, (text_x, by))
            by += body_line_h

        # Dedicated Death Save Pips & Live Roll Readout right inside the modal!
        if is_death:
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

        # Dedicated warm-gold callout box for interactive action feedback (e.g. cemetery epitaph responses)
        if note_lines:
            note_h = len(note_lines) * 18 + 12
            note_y = min(max(by + 6, (content_top + art.get_height() + 6) if art is not None else by + 6), box.bottom - options_block - note_h - 18)
            note_rect = pygame.Rect(box.x + 22, note_y, box.width - 44, note_h)
            pygame.draw.rect(surface, (28, 22, 16), note_rect, border_radius=4)
            pygame.draw.rect(surface, BORDER_GOLD, note_rect, 1, border_radius=4)
            ny = note_rect.y + 6
            for nln in note_lines:
                draw_rich_line(surface, self.fonts.small, nln, (248, 224, 152), (note_rect.x + 10, ny))
                ny += 18
            by = note_rect.bottom + 2

        opt_y = max(by + 10, (content_top + art.get_height() + 10) if art is not None else by + 10)

        if is_scrollable and footer_opt is not None:
            # Scrollable List Pane (unlimited items!) with scrollbar & pinned Back/Exit button
            footer_h = 36
            footer_y = box.bottom - footer_h - 14
            list_top = min(opt_y, footer_y - 68)
            list_h = max(44, footer_y - 10 - list_top)
            list_rect = pygame.Rect(box.x + 20, list_top, box.width - 40, list_h)
            self.prompt_list_rect = list_rect
            draw_stone_panel(surface, list_rect, bg=PANEL_INNER, border=BORDER_IRON)

            # Header strip inside list pane showing item range & mouse/controller hint
            row_step = btn_h + gap
            hdr_h = 20
            inner_h = max(row_step, list_rect.height - hdr_h - 10)
            vis_rows = max(1, inner_h // row_step)
            self.prompt_list_visible_rows = vis_rows
            total_items = len(scroll_opts)
            max_scroll = max(0, total_items - vis_rows)
            self.prompt_list_max_scroll = max_scroll
            self.prompt_list_scroll = max(0, min(max_scroll, self.prompt_list_scroll))
            if self.prompt_focus_idx >= len(prompt.options):
                self.prompt_focus_idx = max(-1, len(prompt.options) - 1)

            list_label = str(ctx.get("list_label", "Items"))
            empty_text = str(ctx.get("empty_text", "No entries available."))
            action_hint = str(ctx.get("action_hint", "Click to select"))

            if total_items == 0:
                empty_s = self.fonts.small.render(empty_text, True, TEXT_MUTED)
                surface.blit(empty_s, (list_rect.x + 12, list_rect.y + 12))
            else:
                start_i = self.prompt_list_scroll
                end_i = min(total_items, start_i + vis_rows)
                hdr_left = f"{list_label} ({start_i + 1}-{end_i} of {total_items})"
                if is_pointer_menu:
                    hdr_right = f"{action_hint}  •  Wheel / Up/Down to scroll" if max_scroll > 0 else f"{action_hint}  •  Up/Down + Enter"
                else:
                    hdr_right = "Mouse Wheel / Up / Down to scroll" if max_scroll > 0 else "Click to select"
                surface.blit(self.fonts.micro.render(hdr_left, True, TEXT_GOLD), (list_rect.x + 10, list_rect.y + 4))
                hr_s = self.fonts.micro.render(hdr_right, True, TEXT_MUTED)
                surface.blit(hr_s, (list_rect.right - hr_s.get_width() - 16, list_rect.y + 4))

                bar_pad = 18 if max_scroll > 0 else 10
                ry = list_rect.y + hdr_h + 4
                for offset, opt in enumerate(scroll_opts[start_i:end_i]):
                    opt_idx = start_i + offset
                    hk_label = "" if is_pointer_menu else opt.key.upper()
                    btn = UIButton(
                        pygame.Rect(list_rect.x + 8, ry, list_rect.width - 8 - bar_pad, btn_h),
                        f"prompt:{opt.key}",
                        opt.label,
                        enabled=opt.enabled,
                        hotkey=hk_label,
                        accent=BORDER_GOLD if opt.enabled else BORDER_IRON,
                    )
                    self.buttons.append(btn)
                    draw_button(
                        surface,
                        btn,
                        self.fonts,
                        mouse_pos,
                        focused=(self.prompt_focus_idx == opt_idx),
                    )
                    ry += row_step

                # Crisp vertical scrollbar thumb when list exceeds visible rows
                if max_scroll > 0:
                    track = pygame.Rect(list_rect.right - 10, list_rect.y + hdr_h + 4, 5, list_rect.height - hdr_h - 10)
                    pygame.draw.rect(surface, (28, 25, 34), track, border_radius=2)
                    thumb_h = max(22, int(track.height * (vis_rows / max(1, total_items))))
                    thumb_y = track.y + int((track.height - thumb_h) * (self.prompt_list_scroll / max(1, max_scroll)))
                    pygame.draw.rect(surface, BORDER_GOLD, (track.x, thumb_y, track.width, thumb_h), border_radius=2)

            footer_idx = len(prompt.options) - 1
            f_btn = UIButton(
                pygame.Rect(box.x + 22, footer_y, box.width - 44, footer_h),
                f"prompt:{footer_opt.key}",
                footer_opt.label,
                enabled=footer_opt.enabled,
                hotkey="" if is_pointer_menu else footer_opt.key.upper(),
                accent=BORDER_IRON,
            )
            self.buttons.append(f_btn)
            draw_button(
                surface,
                f_btn,
                self.fonts,
                mouse_pos,
                focused=(self.prompt_focus_idx == footer_idx),
            )
            return

        self.prompt_list_rect = pygame.Rect(0, 0, 0, 0)
        self.prompt_list_max_scroll = 0
        if self.prompt_focus_idx >= len(prompt.options):
            self.prompt_focus_idx = max(-1, len(prompt.options) - 1)

        if use_two_col:
            # Sleek 2-column button grid keeps bottom-docked dungeon choices compact & unobtrusive!
            n_rows = (n_opts + 1) // 2
            avail_h = max(32, box.bottom - 14 - opt_y)
            if n_rows * (btn_h + gap) - gap > avail_h:
                btn_h = max(26, (avail_h - gap * (n_rows - 1)) // n_rows)
            options_block_actual = n_rows * (btn_h + gap) - gap
            opt_y = min(opt_y, box.bottom - options_block_actual - 14)
            col_gap = 10
            full_w = box.width - 44
            col_w = (full_w - col_gap) // 2
            for opt_idx, opt in enumerate(prompt.options):
                row = opt_idx // 2
                col = opt_idx % 2
                # If an odd 3rd button is alone on the last row, span full width cleanly!
                is_last_solo = (n_opts % 2 == 1) and (opt_idx == n_opts - 1)
                bx_btn = box.x + 22 + (0 if is_last_solo else col * (col_w + col_gap))
                bw_btn = full_w if is_last_solo else col_w
                by_btn = opt_y + row * (btn_h + gap)
                if is_pointer_menu:
                    hk_label = ""
                else:
                    hk_label = "Enter" if opt.key.lower() == "enter" else opt.key.upper()
                btn_accent = emerald_border if is_combat_initiative else (BLOOD_BRIGHT if is_crimson else BORDER_GOLD)
                btn = UIButton(
                    pygame.Rect(bx_btn, by_btn, bw_btn, btn_h),
                    f"prompt:{opt.key}",
                    opt.label,
                    enabled=opt.enabled,
                    hotkey=hk_label,
                    accent=btn_accent if opt.enabled else BORDER_IRON,
                )
                self.buttons.append(btn)
                draw_button(
                    surface,
                    btn,
                    self.fonts,
                    mouse_pos,
                    focused=(self.prompt_focus_idx == opt_idx),
                )
            return

        # Ensure ALL non-scrollable options always fit cleanly inside box bottom without clipping!
        n_btn = max(1, n_opts)
        avail_h = max(32, box.bottom - 14 - opt_y)
        if n_btn * (btn_h + gap) - gap > avail_h:
            btn_h = max(25, (avail_h - gap * (n_btn - 1)) // n_btn)
        options_block_actual = n_btn * (btn_h + gap) - gap
        max_opt_start = box.bottom - options_block_actual - 14
        opt_y = min(opt_y, max_opt_start)
        for opt_idx, opt in enumerate(prompt.options):
            if is_pointer_menu:
                hk_label = ""
            else:
                hk_label = "Enter" if opt.key.lower() == "enter" else opt.key.upper()
            btn_accent = emerald_border if is_combat_initiative else (BLOOD_BRIGHT if is_crimson else BORDER_GOLD)
            btn = UIButton(
                pygame.Rect(box.x + 22, opt_y, box.width - 44, btn_h),
                f"prompt:{opt.key}",
                opt.label,
                enabled=opt.enabled,
                hotkey=hk_label,
                accent=btn_accent if opt.enabled else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(
                surface,
                btn,
                self.fonts,
                mouse_pos,
                focused=(self.prompt_focus_idx == opt_idx),
            )
            opt_y += btn_h + gap

    def _get_camp_radial_glow(self, radius: int, color: tuple[int, int, int], *, power: float = 2.1) -> pygame.Surface:
        """Build and cache a continuous cosine-feathered premultiplied RGB radial glow for BLEND_RGB_ADD (zero rings!)."""
        import math

        r = max(16, int(radius))
        key = (r, color, round(power, 2))
        cache: dict[tuple[Any, ...], pygame.Surface] = getattr(self, "_camp_glow_cache", None)
        if cache is None:
            cache = {}
            self._camp_glow_cache = cache
        cached = cache.get(key)
        if cached is not None:
            return cached
        if len(cache) > 24:
            cache.clear()

        msz = 72
        master = pygame.Surface((msz, msz))
        master.fill((0, 0, 0))
        half = (msz - 1) * 0.5
        cr, cg, cb = color
        px = pygame.PixelArray(master)
        for y in range(msz):
            dy = (y - half) / half
            dy2 = dy * dy
            for x in range(msz):
                dx = (x - half) / half
                d2 = dx * dx + dy2
                if d2 >= 1.0:
                    continue
                fall = (0.5 + 0.5 * math.cos(math.pi * math.sqrt(d2))) ** power
                rr = max(0, min(255, int(round(cr * fall))))
                gg = max(0, min(255, int(round(cg * fall))))
                bb = max(0, min(255, int(round(cb * fall))))
                if rr or gg or bb:
                    px[x, y] = (rr, gg, bb)
        del px
        surf = pygame.transform.smoothscale(master, (r * 2, r * 2))
        cache[key] = surf
        return surf

    def _get_camp_contact_shadow(self, width: int, height: int, *, peak_alpha: int = 162) -> pygame.Surface:
        """Build and cache a continuous feathered elliptical ground contact shadow for campfire figures."""
        import math

        w, h = max(16, int(width)), max(8, int(height))
        key = (w, h, peak_alpha)
        cache: dict[tuple[int, int, int], pygame.Surface] = getattr(self, "_camp_shadow_cache", None)
        if cache is None:
            cache = {}
            self._camp_shadow_cache = cache
        cached = cache.get(key)
        if cached is not None:
            return cached
        if len(cache) > 24:
            cache.clear()

        mw, mh = 56, 20
        master = pygame.Surface((mw, mh), pygame.SRCALPHA)
        hx = (mw - 1) * 0.5
        hy = (mh - 1) * 0.5
        px = pygame.PixelArray(master)
        for y in range(mh):
            dy = (y - hy) / hy
            dy2 = dy * dy
            for x in range(mw):
                dx = (x - hx) / hx
                d2 = dx * dx + dy2
                if d2 >= 1.0:
                    continue
                fall = (0.5 + 0.5 * math.cos(math.pi * math.sqrt(d2))) ** 1.55
                a = max(0, min(255, int(round(peak_alpha * fall))))
                if a > 0:
                    px[x, y] = (4, 3, 7, a)
        del px
        surf = pygame.transform.smoothscale(master, (w, h))
        cache[key] = surf
        return surf

    def _get_grounded_figure_assets(
        self,
        spr: pygame.Surface,
        *,
        cache_tag: str,
        standing: bool,
        away_x: float,
        away_y: float,
    ) -> tuple[pygame.Surface, pygame.Surface, tuple[int, int]]:
        """Build and cache `(grounded_sprite, shadow_surface, (pad_left, pad_top))` with true per-column floor contact.

        Unlike a centered bounding-box ellipse (which hangs below raised bedrolls or between wide-stance boots
        and creates a levitation illusion), this scans every column's exact lowest opaque pixel `y_bot[x]` and:
          1) Projects a soft directional campfire shadow strictly AWAY from the fire starting flush at `(x, y_bot[x])`.
          2) Paints a tight zero-gap ambient-occlusion contact crease right along every sole & bedroll underside.
          3) Gently darkens the bottom 2px of touching sprite pixels so the figure welds seamlessly into the flagstones.
        """
        import math

        mb = spr.get_bounding_rect(min_alpha=24)
        trimmed = spr.subsurface(mb) if (mb.width > 4 and mb.height > 4) else spr
        sw, sh = trimmed.get_size()
        norm = math.hypot(away_x, away_y) or 1.0
        ux = away_x / norm
        # Keep cast shadow flat/slightly backward on the floor plane (never sprawling downward in front of bedrolls!)
        uy = max(-0.42, min(0.10, away_y / norm))

        key = (cache_tag, sw, sh, bool(standing), int(round(ux * 10)), int(round(uy * 10)))
        cache: dict[tuple[Any, ...], tuple[pygame.Surface, pygame.Surface, tuple[int, int]]] = getattr(
            self, "_camp_grounded_cache", None
        )
        if cache is None:
            cache = {}
            self._camp_grounded_cache = cache
        cached = cache.get(key)
        if cached is not None:
            return cached
        if len(cache) > 64:
            cache.clear()

        grounded = trimmed.copy().convert_alpha()
        # Scan per-column bottom-most and top-most opaque pixels
        y_bot = [-1] * sw
        y_top = [sh] * sw
        for x in range(sw):
            for y in range(sh - 1, -1, -1):
                if grounded.get_at((x, y)).a >= 85:
                    y_bot[x] = y
                    break
            if y_bot[x] >= 0:
                for y in range(0, y_bot[x] + 1):
                    if grounded.get_at((x, y)).a >= 85:
                        y_top[x] = y
                        break

        # Floor-contact vertical band:
        # Standing figures touch the floor only in their lower ~24% (boots); seated figures touch across ~42% (bedroll + boots).
        min_contact_y = int(sh * (0.76 if standing else 0.58))
        # Extra guard for seated/standing poses with a thin dangling weapon/staff below boots:
        # every real floor-contact column hugs ITS OWN exact `y_bot[x]` with zero gap!
        pad_l = 34
        pad_r = 34
        pad_t = 18
        pad_b = 12
        sh_w = sw + pad_l + pad_r
        sh_h = sh + pad_t + pad_b

        cast_layer = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
        crease_layer = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)

        for x in range(sw):
            yb = y_bot[x]
            if yb < min_contact_y:
                continue
            col_h = max(6, yb - y_top[x])
            # 1) Directional cast shadow projected cleanly AWAY from the campfire starting flush at `(x, yb)`
            cast_len = max(8, min(32, int(round(col_h * (0.28 if standing else 0.24)))))
            for step in range(cast_len):
                t_s = step / float(max(1, cast_len))
                sx = int(round(pad_l + x + ux * step))
                sy = int(round(pad_t + yb + uy * step))
                if 0 <= sx < sh_w and 0 <= sy < sh_h:
                    a_cast = int(round(112 * ((1.0 - t_s) ** 1.65)))
                    if a_cast > 2:
                        # Slightly thicken vertically by 1px upward/downward for smooth stone coverage
                        for dy_k, w_k in ((-1, 0.72), (0, 1.0), (1, 0.65)):
                            yy = sy + dy_k
                            if 0 <= yy < sh_h:
                                prev = cast_layer.get_at((sx, yy)).a
                                na = min(145, max(prev, int(a_cast * w_k)))
                                cast_layer.set_at((sx, yy), (5, 4, 8, na))

            # 2) Tight, zero-gap ambient-occlusion contact crease hugging EVERY boot sole & bedroll underside
            # Extends only 2px below `yb` (never a floating detached pancake underneath!)
            for dy_c, a_c in ((-1, 130), (0, 215), (1, 175), (2, 95), (3, 32)):
                yy = pad_t + yb + dy_c
                if 0 <= yy < sh_h:
                    for dx_c, w_x in ((-1, 0.75), (0, 1.0), (1, 0.75)):
                        xx = pad_l + x + dx_c
                        if 0 <= xx < sh_w:
                            prev = crease_layer.get_at((xx, yy)).a
                            na = min(225, max(prev, int(a_c * w_x)))
                            crease_layer.set_at((xx, yy), (4, 3, 6, na))

            # 3) Subtle bottom-edge ambient occlusion on the sprite's own lowest 2 touching pixels
            for dy_s, mul_s in ((0, 0.76), (-1, 0.89)):
                ys = yb + dy_s
                if 0 <= ys < sh:
                    c = grounded.get_at((x, ys))
                    if c.a >= 60:
                        grounded.set_at(
                            (x, ys),
                            (int(c.r * mul_s), int(c.g * mul_s), int(c.b * mul_s), c.a),
                        )

        # Smooth-feather the directional cast shadow on the flagstones while keeping the contact crease tight & crisp
        soft_cast = pygame.transform.smoothscale(
            pygame.transform.smoothscale(cast_layer, (max(1, sh_w // 2), max(1, sh_h // 2))),
            (sh_w, sh_h),
        )
        combined = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
        combined.blit(soft_cast, (0, 0))
        combined.blit(crease_layer, (0, 0))

        result = (grounded, combined, (pad_l, pad_t))
        cache[key] = result
        return result

    def _draw_camp_diorama(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        prompt: PendingPrompt,
        mouse_pos: tuple[int, int],
        *,
        player: Any = None,
    ) -> None:
        """Render the large live-animated grimdark Dungeon Camp Diorama with hero loadout, all active allies & firelight."""
        import math

        ctx = prompt.context or {}
        phase = str(ctx.get("phase", "setup"))
        assess = ctx.get("assessment") or {}
        watch_opts = list(ctx.get("watch_options") or [])
        watch_keeper = str(ctx.get("watch_keeper", "solo"))
        kits_left = int(ctx.get("kits_left", 0))
        ambush_mid = str(ctx.get("ambush_monster_id", ""))
        backdrop_key = str(ctx.get("backdrop", "camp_catacombs"))
        biome_tint = str(ctx.get("biome_tint", ""))
        is_ambush = (phase == "ambush")

        # Subtle dungeon backdrop dim so the warm torchlit camp frame commands the entire viewport
        dim = pygame.Surface(viewport.size, pygame.SRCALPHA)
        dim.fill((0, 0, 0, 172))
        surface.blit(dim, viewport.topleft)

        frame_rim = 18
        box_w = min(848, viewport.width - (frame_rim * 2 + 12))
        box_h = min(668, viewport.height - (frame_rim * 2 + 8))
        box = pygame.Rect(viewport.centerx - box_w // 2, viewport.centery - box_h // 2, box_w, box_h)

        if prompt.kind != self._last_prompt_kind or prompt.title != self._last_prompt_title:
            self._last_prompt_kind = prompt.kind
            self._last_prompt_title = prompt.title
            self.prompt_focus_idx = -1

        draw_ornate_medieval_frame(
            surface,
            box,
            bg=(13, 11, 16),
            alpha=238,
            border_gold=BLOOD_BRIGHT if is_ambush else BORDER_GOLD,
            rim=frame_rim,
        )

        # 1. Header Banner
        title_col = (248, 128, 122) if is_ambush else TEXT_GOLD
        accent_col = BLOOD_BRIGHT if is_ambush else BORDER_GOLD
        title_h = draw_ornate_banner_title(
            surface,
            box.centerx,
            box.y + 10,
            prompt.title,
            self.fonts.heading,
            max_width=box.width - 40,
            title_color=title_col,
            accent_color=accent_col,
        )

        # 2. Compute vertical budget cleanly so nothing ever clips or overlaps at 1280x760!
        show_watch_row = (phase in ("setup", "watch1_safe")) and len(watch_opts) > 1
        risk_bar_h = 28
        watch_row_h = 30 if show_watch_row else 0
        btn_row_h = 40
        prose_h = 74
        fixed_below = risk_bar_h + watch_row_h + prose_h + btn_row_h + 32

        diorama_x = box.x + 18
        diorama_y = box.y + 12 + title_h
        diorama_w = box.width - 36
        diorama_h = max(210, min(352, box.bottom - 14 - fixed_below - diorama_y))
        diorama_r = pygame.Rect(diorama_x, diorama_y, diorama_w, diorama_h)

        # 3. Compose the Large Live-Animated Campfire Portrait Surface
        t = pygame.time.get_ticks() / 1000.0
        flicker = 0.88 + 0.12 * math.sin(t * 7.4) * math.cos(t * 3.1 + 0.7)
        fire_power = 1.15 if is_ambush else (0.58 if phase in ("watch1_safe", "watch2_safe") else 1.0)
        dw, dh = diorama_r.width, diorama_r.height
        scene = pygame.Surface((dw, dh), pygame.SRCALPHA)

        bg = self.assets.get_scene_backdrop(backdrop_key, dw, dh, biome_tint=biome_tint)
        if bg is not None:
            scene.blit(bg, (0, 0))
        else:
            scene.fill((18, 15, 21))

        # Exact normalized anchors on each 16:9 (960x540) open-floor biome backdrop:
        # (fire_x, fire_y, arch_cx, arch_floor_y, sentry_x, sentry_y)
        # All 5 open-floor backdrops share one unified ~15-deg eye-level floor plane with zero side furniture!
        _SCENE_ANCHORS: dict[str, tuple[float, float, float, float, float, float]] = {
            "camp_telengard_l1":     (0.50, 0.65, 0.50, 0.53, 0.64, 0.59),
            "camp_ironstone":        (0.50, 0.65, 0.50, 0.53, 0.64, 0.59),
            "camp_catacombs":        (0.50, 0.68, 0.50, 0.57, 0.64, 0.62),
            "camp_dwarf_tunnels":    (0.50, 0.66, 0.50, 0.58, 0.64, 0.63),
            "camp_deep_realms":      (0.50, 0.70, 0.50, 0.58, 0.65, 0.63),
            "camp_granite_obsidian": (0.50, 0.70, 0.50, 0.58, 0.64, 0.63),
        }
        a_fx, a_fy, a_ax, a_ay, a_sx, a_sy = _SCENE_ANCHORS.get(
            backdrop_key,
            (0.50, 0.68, 0.50, 0.57, 0.64, 0.62),
        )

        # Map 16:9 source coordinates through the exact aspect-cover crop used by `get_scene_backdrop`
        raw_w, raw_h = 960.0, 540.0
        cov_scale = max(dw / raw_w, dh / raw_h)
        cov_sw, cov_sh = raw_w * cov_scale, raw_h * cov_scale
        cov_cx = (cov_sw - dw) * 0.5
        cov_cy = (cov_sh - dh) * 0.5

        def _map_bg(nx: float, ny: float) -> tuple[int, int]:
            px = max(8, min(dw - 8, int(round(nx * cov_sw - cov_cx))))
            py = max(8, min(dh - 4, int(round(ny * cov_sh - cov_cy))))
            return (px, py)

        fx, fy = _map_bg(a_fx, a_fy)
        arch_x, arch_floor_y = _map_bg(a_ax, a_ay)
        sentry_x, sentry_foot_y = _map_bg(a_sx, a_sy)

        # Continuous photorealistic premultiplied blackbody firelight bloom pooling across the flat flagstones
        glow_r = int(min(dw, dh) * 0.76)
        base_col = (
            int(round(122 * flicker * fire_power)),
            int(round((34 if is_ambush else 62) * flicker * fire_power)),
            int(round((22 if is_ambush else 16) * flicker * fire_power)),
        )
        glow_surf = self._get_camp_radial_glow(glow_r, base_col, power=2.3)
        scene.blit(glow_surf, (fx - glow_r, fy - int(glow_r * 1.04)), special_flags=pygame.BLEND_RGB_ADD)

        # Warm tight hearthstone hot-core glow right on the logs & coals
        core_r = int(min(dw, dh) * 0.20)
        core_col = (
            int(round(112 * flicker * fire_power)),
            int(round(56 * flicker * fire_power)),
            int(round(16 * flicker * fire_power)),
        )
        core_glow = self._get_camp_radial_glow(core_r, core_col, power=1.9)
        scene.blit(core_glow, (fx - core_r, fy - core_r), special_flags=pygame.BLEND_RGB_ADD)

        # Helper to blit a character WELDED FLAT to the stone floor using true per-column silhouette contact shadows!
        # Zero bounding-box oval pancakes and zero vertical breathing lift (which created levitation illusions!).
        def _blit_hearth_figure(
            spr: pygame.Surface,
            cx: int,
            foot_y: int,
            *,
            cache_tag: str,
            on_watch: bool = False,
            warmth: float = 1.0,
        ) -> pygame.Rect:
            away_x = float(cx - fx)
            away_y = float(foot_y - fy)
            grounded, sh_surf, (pad_l, pad_t) = self._get_grounded_figure_assets(
                spr,
                cache_tag=cache_tag,
                standing=on_watch,
                away_x=away_x,
                away_y=away_y,
            )
            sw, sh = grounded.get_size()
            draw_x = cx - sw // 2
            draw_y = foot_y - sh

            # 1) Blit contour-hugging floor shadow & fire-projected cast shadow directly flush with every boot & bedroll
            scene.blit(sh_surf, (draw_x - pad_l, draw_y - pad_t))

            # 2) Warm firelight shimmer masked strictly to opaque figure pixels
            lit_spr = grounded.copy()
            g_mul = int(255 - (22 - 10 * flicker) * warmth)
            b_mul = int(255 - (46 - 12 * flicker) * warmth)
            lit_spr.fill((255, max(195, min(255, g_mul)), max(170, min(255, b_mul)), 255), special_flags=pygame.BLEND_RGBA_MULT)
            scene.blit(lit_spr, (draw_x, draw_y))
            drawn_rect = pygame.Rect(draw_x, draw_y, sw, sh)

            if on_watch:
                w_txt = self.fonts.micro.render("ON WATCH", True, (248, 214, 134))
                pw = w_txt.get_width() + 10
                ph = w_txt.get_height() + 4
                px = max(6, min(dw - pw - 6, cx - pw // 2))
                py = max(6, draw_y - ph - 3)
                pill = pygame.Surface((pw, ph), pygame.SRCALPHA)
                pygame.draw.rect(pill, (16, 12, 10, 222), (0, 0, pw, ph), border_radius=4)
                pygame.draw.rect(pill, (226, 168, 78, 240), (0, 0, pw, ph), 1, border_radius=4)
                scene.blit(pill, (px, py))
                scene.blit(w_txt, (px + 5, py + 2))
            return drawn_rect

        # 3a. BACK ROW (Behind the central fire plane): Ambushing Monster + Upright Companion Sentry
        if is_ambush and ambush_mid:
            from sauengard.gfx.monster_motion import strip_baked_ground_shadow

            low_id = ambush_mid.lower()
            if any(k in low_id for k in ("dwarf", "goblin", "kobold", "troglodyte", "wasp")):
                h_frac = 0.23
            elif any(k in low_id for k in ("giant", "ogre", "troll", "minotaur", "cyclops", "dragon", "behemoth", "colossus", "wyvern", "leviathan", "gojira", "wyrm")):
                h_frac = 0.39
            else:
                h_frac = 0.30

            # Anchor every ambushing creature solidly on the stone camp floor plane (matching sentry_foot_y,
            # never hovering 4 feet up on the distant back archway wall!).
            mon_foot_y = min(fy - 8, max(sentry_foot_y + int(round(dh * 0.015)), arch_floor_y + int(round(dh * 0.075))))
            mon_cx = arch_x

            arch_r = int(dh * 0.28)
            arch_glow = self._get_camp_radial_glow(arch_r, (118, 22, 26), power=2.3)
            scene.blit(arch_glow, (mon_cx - arch_r, mon_foot_y - int(dh * 0.15) - arch_r), special_flags=pygame.BLEND_RGB_ADD)

            mon_sz = max(58, int(round(dh * h_frac)))
            raw_mon = strip_baked_ground_shadow(self.assets.get_monster_sprite(ambush_mid, size=mon_sz))
            mon_g, mon_sh, (mpl, mpt) = self._get_grounded_figure_assets(
                raw_mon,
                cache_tag=f"ambush_g2:{ambush_mid}",
                standing=True,
                away_x=0.0,
                away_y=-1.0,
            )
            mw, mh = mon_g.get_size()
            mdx = mon_cx - mw // 2
            mdy = mon_foot_y - mh
            scene.blit(mon_sh, (mdx - mpl, mdy - mpt))
            mon_lit = mon_g.copy()
            mon_lit.fill((236, 212, 206, 255), special_flags=pygame.BLEND_RGBA_MULT)
            scene.blit(mon_lit, (mdx, mdy))

        active_by_id: dict[str, Any] = {}
        if player is not None:
            active_allies = [a for a in player.active_allies() if a.hit_points > 0]
            active_by_id = {a.id: a for a in active_allies}
            # Active Companion ON WATCH stands solidly with both boots welded to flat stone beside the archway pillar
            if watch_keeper != "solo" and watch_keeper in active_by_id:
                sentry_hf = 0.29 if watch_keeper == "magnus" else (0.37 if watch_keeper == "torbron" else 0.34)
                sentry_sz = max(68, int(round(dh * sentry_hf)))
                sentry_dir = "sw" if sentry_x >= arch_x else "se"
                sentry_spr = self.assets.get_ally_sprite(watch_keeper, size=sentry_sz, direction=sentry_dir)
                _blit_hearth_figure(
                    sentry_spr,
                    sentry_x,
                    sentry_foot_y,
                    cache_tag=f"sentry:{watch_keeper}:{sentry_dir}",
                    on_watch=True,
                    warmth=0.72,
                )

        # 3b. CENTRAL CAMPFIRE PLANE (Smoke, Flames & Rising Embers — naturally between back archway & foreground campers!)
        for s_i in range(6):
            age = (t * 0.26 + s_i / 6.0) % 1.0
            sx = fx + int(math.sin(t * 1.3 + s_i * 1.9) * (5 + age * 14))
            sy = fy - 10 - int(age * dh * 0.42)
            s_rad = int(7 + age * 18)
            s_alpha = int(max(0.0, math.sin(age * math.pi) * (22 if not is_ambush else 32)))
            if s_alpha > 2:
                sm = pygame.Surface((s_rad * 2, s_rad * 2), pygame.SRCALPHA)
                pygame.draw.circle(sm, (142, 132, 128, s_alpha), (s_rad, s_rad), s_rad)
                scene.blit(sm, (sx - s_rad, sy - s_rad))

        f_surf = pygame.Surface((dw, dh), pygame.SRCALPHA)
        tongues = (
            (-7, 0.66, 1.4, (226, 76, 18, 150)),
            (7, 0.62, 2.7, (222, 82, 20, 145)),
            (-3, 0.90, 0.6, (246, 138, 34, 180)),
            (3, 0.84, 3.8, (248, 152, 42, 175)),
            (0, 0.56, 1.9, (255, 224, 138, 205)),
        )
        for ox, h_mul, ph, fcol in tongues:
            fh = max(8, int(22 * fire_power * h_mul * (0.86 + 0.18 * math.sin(t * 9.2 + ph))))
            fw = max(4, int(10 * fire_power * h_mul))
            sw = int(math.sin(t * 7.8 + ph) * 2.5)
            bx = fx + ox
            by = fy + 2
            pts = [
                (bx - fw // 2, by),
                (bx - fw // 2 - 1, by - fh // 3),
                (bx - fw // 4 + sw // 2, by - int(fh * 0.72)),
                (bx + sw, by - fh),
                (bx + fw // 4 + sw // 2, by - int(fh * 0.68)),
                (bx + fw // 2 + 1, by - fh // 3),
                (bx + fw // 2, by),
            ]
            pygame.draw.polygon(f_surf, fcol, pts)
        scene.blit(f_surf, (0, 0))

        for e_i in range(14):
            age = (t * (0.45 + (e_i % 5) * 0.08) + e_i * 0.173) % 1.0
            ex = fx + int(math.sin(e_i * 2.7 + t * 2.2) * (7 + age * 20))
            ey = fy - 6 - int(age * dh * 0.52)
            ea = int(max(0.0, (1.0 - age) * 225))
            if ea > 12:
                er = 2 if age < 0.42 else 1
                ecol = (255, 108, 64, ea) if is_ambush else (255, 196, 88, ea)
                sp = pygame.Surface((er * 2 + 2, er * 2 + 2), pygame.SRCALPHA)
                pygame.draw.circle(sp, ecol, (er + 1, er + 1), er)
                scene.blit(sp, (ex - er - 1, ey - er - 1))

        # 3c. FOREGROUND SEMICIRCLE OF RESTING CAMPERS WELDED FLAT TO THE STONE FLOOR (strictly depth-sorted back-to-front!)
        if player is not None:
            camper_draws: list[tuple[int, int, pygame.Surface, float, str]] = []

            # Companions seated cleanly on open flagstones around the semicircular hearth arc
            # (ally_id, src_nx, src_ny, size_frac)
            seated_ally_slots = [
                ("vozzbozz", 0.25, 0.70, 0.30),
                ("magnus",   0.75, 0.71, 0.30),
                ("torbron",  0.14, 0.785, 0.365),
                ("sikira",   0.85, 0.78, 0.345),
            ]
            for aid, snx, sny, sf in seated_ally_slots:
                if aid not in active_by_id or aid == watch_keeper:
                    continue
                asz = max(72, int(round(dh * sf)))
                aspr = self.assets.get_camp_seated_ally(aid, size=asz)
                if aspr is None:
                    aspr = self.assets.get_ally_sprite(aid, size=asz, direction="se" if snx < 0.5 else "sw")
                cx_p, fy_p = _map_bg(snx, sny)
                camper_draws.append((fy_p, cx_p, aspr, 0.96, f"seated_ally:{aid}"))

            # Primary Hero seated comfortably on open flat flagstones well to the left of the small central fire ring
            is_solo_camp = (len(active_by_id) == 0)
            hero_nx = 0.33 if is_solo_camp else 0.35
            hero_ny = 0.775 if is_solo_camp else 0.785
            hcx, hfy = _map_bg(hero_nx, hero_ny)
            hsz = max(108, int(round(dh * 0.385)))
            hero_seated = self.assets.get_camp_seated_hero(player, size=hsz)
            if hero_seated is None:
                hero_seated = self.assets.get_player_sprite(player, size=hsz, direction="se", idle_frame=1)
            armor_tag = getattr(getattr(player, "armor", None), "id", "leather")
            build_tag = str((getattr(player, "appearance", {}) or {}).get("build", "warrior"))
            camper_draws.append((hfy, hcx, hero_seated, 1.06, f"seated_hero:{build_tag}:{armor_tag}"))

            # Draw strictly back-to-front by floor contact Y for true 3D occlusion
            camper_draws.sort(key=lambda item: item[0])
            for fy_p, cx_p, cspr, warm_k, ctag in camper_draws:
                _blit_hearth_figure(
                    cspr,
                    cx_p,
                    fy_p,
                    cache_tag=ctag,
                    on_watch=False,
                    warmth=warm_k,
                )

            # Subtle 'UNWATCHED' muted warning whisper badge in the top-left when camping alone / unwatched
            if watch_keeper == "solo":
                uw_txt = self.fonts.micro.render("UNWATCHED • NO SENTRY AT ARCHWAY", True, (236, 178, 126))
                uw_w = uw_txt.get_width() + 12
                uw_h = uw_txt.get_height() + 4
                uw_pill = pygame.Surface((uw_w, uw_h), pygame.SRCALPHA)
                pygame.draw.rect(uw_pill, (22, 12, 10, 198), (0, 0, uw_w, uw_h), border_radius=4)
                pygame.draw.rect(uw_pill, (196, 118, 72, 210), (0, 0, uw_w, uw_h), 1, border_radius=4)
                scene.blit(uw_pill, (10, 32))
                scene.blit(uw_txt, (16, 34))

        # Subtle dark atmospheric border vignette around diorama edges
        for vi in range(10):
            va = int(round(68 * ((1.0 - vi / 10.0) ** 1.45)))
            pygame.draw.rect(scene, (5, 4, 8, va), pygame.Rect(vi, vi, dw - 2 * vi, dh - 2 * vi), 1)

        # Top-Left & Top-Right in-diorama atmospheric vitals / quiet loadout / clock pills
        if player is not None:
            wpn_nm = getattr(getattr(player, "wielded_weapon", None), "name", "")
            shd = getattr(player, "shield", None)
            shd_nm = getattr(shd, "name", "") if (shd is not None and getattr(shd, "id", "NoShield") != "NoShield") else ""
            gear_seg = f"  •  {wpn_nm}" + (f" + {shd_nm}" if shd_nm else "") if wpn_nm else ""
            v_txt = f"HP {player.hit_points}/{player.maximum_hit_points}  •  QU {player.quantum_units}/{player.maximum_quantum_units}  •  Kits: {kits_left}{gear_seg}"
            vs = self.fonts.micro.render(v_txt, True, (236, 224, 202))
            vp_r = pygame.Rect(8, 8, vs.get_width() + 14, vs.get_height() + 6)
            vp_bg = pygame.Surface(vp_r.size, pygame.SRCALPHA)
            pygame.draw.rect(vp_bg, (10, 9, 14, 198), vp_bg.get_rect(), border_radius=4)
            pygame.draw.rect(vp_bg, (74, 64, 54, 220), vp_bg.get_rect(), 1, border_radius=4)
            scene.blit(vp_bg, vp_r.topleft)
            scene.blit(vs, (vp_r.x + 7, vp_r.y + 3))

            c_txt = player.formatted_world_clock()
            cs = self.fonts.micro.render(c_txt, True, (218, 198, 162))
            cp_r = pygame.Rect(dw - cs.get_width() - 22, 8, cs.get_width() + 14, cs.get_height() + 6)
            cp_bg = pygame.Surface(cp_r.size, pygame.SRCALPHA)
            pygame.draw.rect(cp_bg, (10, 9, 14, 198), cp_bg.get_rect(), border_radius=4)
            pygame.draw.rect(cp_bg, (74, 64, 54, 220), cp_bg.get_rect(), 1, border_radius=4)
            scene.blit(cp_bg, cp_r.topleft)
            scene.blit(cs, (cp_r.x + 7, cp_r.y + 3))

        surface.blit(scene, diorama_r.topleft)
        pygame.draw.rect(surface, BLOOD_BRIGHT if is_ambush else (84, 72, 60), diorama_r, 2, border_radius=5)

        # 4. Transparent OSR Ambush Risk Breakdown Strip
        y = diorama_r.bottom + 7
        risk_r = pygame.Rect(diorama_x, y, diorama_w, risk_bar_h)
        pygame.draw.rect(surface, (18, 15, 22), risk_r, border_radius=4)
        pygame.draw.rect(surface, (58, 49, 44), risk_r, 1, border_radius=4)

        amb_pct = int(assess.get("ambush_pct", 30))
        risk_tier = str(assess.get("risk_tier", "HIGH"))
        if amb_pct <= 24:
            risk_col = (144, 214, 154)
        elif amb_pct <= 40:
            risk_col = (238, 192, 92)
        elif amb_pct <= 58:
            risk_col = (242, 132, 72)
        else:
            risk_col = (244, 88, 92)

        parts = [f"{assess.get('site_label', 'Camp')}: {assess.get('site_base', 30)}%"]
        if int(assess.get("depth_mod", 0)) > 0:
            parts.append(f"Depth +{assess['depth_mod']}%")
        if int(assess.get("smoke_mod", 0)) > 0:
            parts.append(f"Prior Fire +{assess['smoke_mod']}%")
        if int(assess.get("watch2_mod", 0)) > 0:
            parts.append(f"Watch II +{assess['watch2_mod']}%")
        if int(assess.get("watch_mod", 0)) != 0:
            parts.append(f"{assess.get('watch_name', 'Watch')} {assess['watch_mod']:+d}%")
        if int(assess.get("stealth_mod", 0)) != 0:
            parts.append(f"Stealth {assess['stealth_mod']:+d}%")
        bd_txt = "  •  ".join(parts)
        bd_s = self.fonts.micro.render(bd_txt, True, (194, 184, 168))
        surface.blit(bd_s, (risk_r.x + 10, risk_r.centery - bd_s.get_height() // 2))

        rb_s = self.fonts.small_bold.render(f"AMBUSH RISK: {amb_pct}% ({risk_tier})", True, risk_col)
        surface.blit(rb_s, (risk_r.right - rb_s.get_width() - 10, risk_r.centery - rb_s.get_height() // 2))
        y = risk_r.bottom + 6

        # 5. Clickable Watch-Keeper Selector Pills (when allies can stand watch!)
        if show_watch_row:
            wl = self.fonts.micro.render("WATCH:", True, TEXT_GOLD)
            surface.blit(wl, (diorama_x + 2, y + (watch_row_h - wl.get_height()) // 2))
            wx = diorama_x + wl.get_width() + 10
            avail_w = diorama_r.right - wx
            pill_gap = 6
            pill_w = max(84, min(168, (avail_w - pill_gap * (len(watch_opts) - 1)) // max(1, len(watch_opts))))
            for wid, wname, _wperk in watch_opts:
                is_sel = (wid == watch_keeper)
                p_rect = pygame.Rect(wx, y, pill_w, watch_row_h - 2)
                w_btn = UIButton(
                    p_rect,
                    f"prompt:watch:{wid}",
                    f"[ {wname} ]" if is_sel else wname,
                    enabled=True,
                    hotkey="",
                    accent=TEXT_GOLD if is_sel else BORDER_IRON,
                )
                self.buttons.append(w_btn)
                draw_button(surface, w_btn, self.fonts, mouse_pos, focused=is_sel)
                wx += pill_w + pill_gap
            y += watch_row_h + 5

        # 6. Banter / OSR Watch Outcome Prose Well (generous 4-line budget — zero text clipping!)
        prose_r = pygame.Rect(diorama_x, y, diorama_w, prose_h)
        pygame.draw.rect(surface, (16, 13, 20), prose_r, border_radius=4)
        pygame.draw.rect(surface, BLOOD_RED if is_ambush else (52, 45, 42), prose_r, 1, border_radius=4)
        lines = wrap_text(prompt.body, self.fonts.small, prose_r.width - 20)[:4]
        py = prose_r.y + 6
        for ln in lines:
            ls = self.fonts.small.render(ln, True, (246, 204, 198) if is_ambush else TEXT_BONE)
            surface.blit(ls, (prose_r.x + 10, py))
            py += 16

        # 7. Primary Camp Action Buttons (anchored cleanly at bottom!)
        btn_y = box.bottom - 14 - btn_row_h
        n_opts = len(prompt.options)
        if n_opts >= 2:
            gap = 12
            bw = (diorama_w - gap * (n_opts - 1)) // n_opts
            for idx, opt in enumerate(prompt.options):
                bx = diorama_x + idx * (bw + gap)
                acc = BLOOD_BRIGHT if is_ambush else (TEXT_GOLD if idx == 0 else BORDER_IRON)
                btn = UIButton(
                    pygame.Rect(bx, btn_y, bw, btn_row_h),
                    f"prompt:{opt.key}",
                    opt.label,
                    enabled=opt.enabled,
                    hotkey=str(idx + 1),
                    accent=acc,
                )
                self.buttons.append(btn)
                draw_button(surface, btn, self.fonts, mouse_pos, focused=(self.prompt_focus_idx == len(self.buttons) - 1))
        elif n_opts == 1:
            opt = prompt.options[0]
            btn = UIButton(
                pygame.Rect(diorama_x, btn_y, diorama_w, btn_row_h),
                f"prompt:{opt.key}",
                opt.label,
                enabled=opt.enabled,
                hotkey="Enter",
                accent=BLOOD_BRIGHT if is_ambush else BORDER_GOLD,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos, focused=True)

    def scroll_prompt_list(self, delta: int) -> None:
        """Scroll the active scrollable prompt list (Equipment, Blacksmith Buy/Sell) within bounds."""
        self.prompt_list_scroll = max(0, min(self.prompt_list_max_scroll, self.prompt_list_scroll + delta))

    def step_prompt_focus(self, prompt: PendingPrompt, delta: int) -> None:
        """Move keyboard/controller focus across enabled buttons and keep scrollable rows in view."""
        opts = prompt.options
        if not opts:
            self.prompt_focus_idx = -1
            return
        enabled_indices = [i for i, o in enumerate(opts) if o.enabled]
        if not enabled_indices:
            self.prompt_focus_idx = -1
            return
        if self.prompt_focus_idx not in enabled_indices:
            new_idx = enabled_indices[0] if delta >= 0 else enabled_indices[-1]
        else:
            pos = enabled_indices.index(self.prompt_focus_idx)
            new_idx = enabled_indices[(pos + delta) % len(enabled_indices)]
        self.prompt_focus_idx = new_idx

        # Keep focused scrollable row cleanly inside the visible scroll window
        if (prompt.context or {}).get("scrollable") and len(opts) > 1:
            scroll_count = len(opts) - 1
            if 0 <= new_idx < scroll_count:
                vis = max(1, self.prompt_list_visible_rows)
                if new_idx < self.prompt_list_scroll:
                    self.prompt_list_scroll = new_idx
                elif new_idx >= self.prompt_list_scroll + vis:
                    self.prompt_list_scroll = new_idx - vis + 1
                self.prompt_list_scroll = max(0, min(self.prompt_list_max_scroll, self.prompt_list_scroll))

    def step_prompt_focus_2d(self, prompt: PendingPrompt, direction: Any) -> None:
        """Move prompt focus spatially (handles 2-column bottom-docked grids cleanly)."""
        from sauengard.gfx.focus import UIAction, step_2d_focus

        opts = prompt.options
        if not opts:
            self.prompt_focus_idx = -1
            return
        # Scrollable lists are 1-column; delegate directly to vertical step_prompt_focus
        if (prompt.context or {}).get("scrollable") or len(self.buttons) != len(opts):
            delta = 1 if direction in (UIAction.NAV_DOWN, UIAction.NAV_RIGHT) else -1
            self.step_prompt_focus(prompt, delta)
            return
        rects = [b.rect for b in self.buttons]
        mask = [bool(o.enabled) for o in opts]
        self.prompt_focus_idx = step_2d_focus(rects, self.prompt_focus_idx, direction, mask)

    def focused_prompt_key(self, prompt: PendingPrompt) -> str | None:
        """Return the active focused option key if valid & enabled (or sole enabled option)."""
        opts = prompt.options
        if 0 <= self.prompt_focus_idx < len(opts) and opts[self.prompt_focus_idx].enabled:
            return opts[self.prompt_focus_idx].key
        enabled = [o for o in opts if o.enabled]
        if len(enabled) == 1:
            return enabled[0].key
        return None

    # -----------------------------------------------------------------------
    # 5. Full-Screen Grimdark Cutscene / Lore Scroll Viewer
    # -----------------------------------------------------------------------

    def draw_cutscene(
        self,
        surface: pygame.Surface,
        cutscene: CutscenePayload,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render full-screen illustrated story cutscenes with smooth auto-crawl and manual scroll support."""
        self.buttons.clear()
        w, h = surface.get_size()
        surface.fill(BG_ABYSS)

        # Render the medieval Slumbering Bear Tavern behind bar story cutscenes (Vozzbozz, Tor'Bron, Magnus)
        is_tavern_cutscene = cutscene.cutscene_id in ("hint_event_1", "hint_event_2", "hint_event_3")
        is_queen_throne = cutscene.cutscene_id.startswith(("queen_confrontation", "end_game"))
        tavern_bg = self.assets.get_backdrop("tavern", w, h) if is_tavern_cutscene else None
        if tavern_bg is not None:
            surface.blit(tavern_bg, (0, 0))
            scrim = pygame.Surface((w, h), pygame.SRCALPHA)
            scrim.fill((8, 6, 11, 118))
            surface.blit(scrim, (0, 0))
        elif is_queen_throne:
            # Crimson-and-obsidian Bone Throneroom backdrop matching Queen Jannbrielle's Depth 20 Cathedral
            throne_bg = self.assets.get_scene_backdrop("camp_granite_obsidian", w, h)
            if throne_bg is not None:
                tinted = throne_bg.copy()
                tinted.fill((176, 92, 96, 255), special_flags=pygame.BLEND_RGBA_MULT)
                surface.blit(tinted, (0, 0))
            scrim = pygame.Surface((w, h), pygame.SRCALPHA)
            scrim.fill((22, 6, 12, 148))
            surface.blit(scrim, (0, 0))
            # Subtle twin flickering brazier glows flanking the throne chamber frame
            for bx_f in (0.14, 0.86):
                br_g = self._get_camp_radial_glow(int(h * 0.34), (168, 42, 24), power=2.2)
                surface.blit(br_g, (int(w * bx_f) - br_g.get_width() // 2, int(h * 0.38) - br_g.get_height() // 2), special_flags=pygame.BLEND_RGB_ADD)

        is_intro_crawl = self.is_crawl_cutscene_id(cutscene.cutscene_id)
        if cutscene.cutscene_id != self.cutscene_id_active:
            self.cutscene_id_active = cutscene.cutscene_id
            self.cutscene_scroll = 0
            self.cutscene_reached_bottom = False
            self.cutscene_crawl_active = is_intro_crawl
            self.cutscene_crawl_px = 0.0
            self.cutscene_crawl_max_px = 0.0

        box = pygame.Rect(46, 40, w - 92, h - 80)
        draw_ornate_medieval_frame(
            surface,
            box,
            bg=(18, 8, 13) if is_queen_throne else ((14, 11, 18) if tavern_bg is not None else (15, 13, 19)),
            alpha=192 if (tavern_bg is not None or is_queen_throne) else 214,
            border_gold=(216, 142, 92) if is_queen_throne else BORDER_GOLD,
            rim=28,
        )

        draw_ornate_banner_title(
            surface,
            box.centerx,
            box.y + 18,
            cutscene.title,
            self.fonts.title,
            max_width=box.width - 72,
            title_color=(248, 206, 168) if is_queen_throne else TEXT_GOLD,
            accent_color=(196, 74, 62) if is_queen_throne else BORDER_GOLD,
        )

        content_top = box.y + 78
        content_h = box.height - (180 if is_intro_crawl else 156)
        text_x = box.x + 34
        text_w = box.width - 68

        if cutscene.portrait.startswith("item."):
            item_id = cutscene.portrait.split(".", 1)[1]
            pw_plate = min(330, box.width // 2 - 56)
            ph_plate = min(content_h, 390)
            ar = pygame.Rect(box.x + 30, content_top + (content_h - ph_plate) // 2, pw_plate, ph_plate)
            plate = pygame.Surface((ar.width, ar.height), pygame.SRCALPHA)
            plate.fill((18, 10, 22, 245))
            # Radiant Wyrd-violet & warm-gold relic aura behind the claimed artifact
            g_outer = self._get_camp_radial_glow(int(min(ar.width, ar.height) * 0.48), (146, 86, 232), power=1.9)
            g_inner = self._get_camp_radial_glow(int(min(ar.width, ar.height) * 0.28), (242, 198, 118), power=2.2)
            plate.blit(g_outer, (ar.width // 2 - g_outer.get_width() // 2, ar.height // 2 - g_outer.get_height() // 2), special_flags=pygame.BLEND_RGB_ADD)
            plate.blit(g_inner, (ar.width // 2 - g_inner.get_width() // 2, ar.height // 2 - g_inner.get_height() // 2), special_flags=pygame.BLEND_RGB_ADD)
            icon_s = self.assets.get_item_icon(item_id, ar.width - 42, ar.height - 54)
            if icon_s is not None:
                plate.blit(icon_s, (ar.width // 2 - icon_s.get_width() // 2, ar.height // 2 - icon_s.get_height() // 2 - 6))
            surface.blit(plate, ar.topleft)
            pygame.draw.rect(surface, (196, 134, 244), ar, 2)
            pygame.draw.rect(surface, BORDER_GOLD, ar.inflate(-5, -5), 1)
            lbl_s = self.fonts.small_bold.render("THE WYRD SWORD", True, TEXT_GOLD)
            surface.blit(lbl_s, (ar.centerx - lbl_s.get_width() // 2, ar.bottom - lbl_s.get_height() - 10))
            text_x = ar.right + 30
            text_w = box.right - text_x - 34
        else:
            art = self.assets.get_artwork(cutscene.portrait, min(420, box.width // 2 - 40), content_h)
            if art is not None:
                ar = pygame.Rect(box.x + 30, content_top + (content_h - art.get_height()) // 2, art.get_width(), art.get_height())
                if is_queen_throne:
                    # Re-grade speaker portrait edges into Queen Jannbrielle's warm crimson-obsidian Bone Throneroom lighting
                    aw, ah = ar.width, ar.height
                    p_surf = art.copy()
                    # Warm brazier firelight color-grade so tavern/neutral portraits share the throneroom atmosphere
                    p_surf.fill((255, 226, 214, 255), special_flags=pygame.BLEND_RGBA_MULT)
                    # Deep crimson-obsidian throneroom edge vignette masking outer default portrait background corners
                    vig = pygame.Surface((aw, ah), pygame.SRCALPHA)
                    for ring in range(20):
                        frac_r = ring / 19.0
                        edge_a = int(round(215 * ((1.0 - frac_r) ** 1.85)))
                        pad_x = int(ring * aw * 0.017)
                        pad_y = int(ring * ah * 0.017)
                        rr = pygame.Rect(pad_x, pad_y, max(2, aw - pad_x * 2), max(2, ah - pad_y * 2))
                        pygame.draw.rect(vig, (28, 8, 14, edge_a), rr, max(2, int(min(aw, ah) * 0.022)))
                    p_surf.blit(vig, (0, 0))
                    # Subtle warm ember firelight rim along bottom-left/right matching the flanking braziers
                    b_glow = self._get_camp_radial_glow(int(min(aw, ah) * 0.42), (140, 38, 18), power=2.4)
                    p_surf.blit(b_glow, (aw - b_glow.get_width() // 2, ah - b_glow.get_height() // 2), special_flags=pygame.BLEND_RGB_ADD)
                    surface.blit(p_surf, ar.topleft)
                    pygame.draw.rect(surface, (186, 68, 56), ar, 2)
                    pygame.draw.rect(surface, BORDER_GOLD, ar.inflate(-4, -4), 1)
                else:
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
        self.cutscene_crawl_line_h = line_h
        max_lines = max(1, (content_h - 14) // line_h)
        max_scroll = max(0, len(lines) - max_lines)
        self.cutscene_max_scroll = max_scroll
        self.cutscene_page_lines = max_lines

        if is_intro_crawl:
            # Smooth bottom-up cinematic crawl for "The Fall of Tinbar" (interruptible by mouse wheel or skip!)
            clip_rect = pygame.Rect(pane.x + 6, pane.y + 8, pane.width - 20, pane.height - 16)
            total_text_h = len(lines) * line_h
            max_crawl_px = float(max(clip_rect.height, total_text_h + 24))
            self.cutscene_crawl_max_px = max_crawl_px
            self.cutscene_crawl_px = max(0.0, min(max_crawl_px, self.cutscene_crawl_px))
            if self.cutscene_crawl_px >= max_crawl_px - 4.0:
                self.cutscene_reached_bottom = True
                self.cutscene_crawl_active = False

            prev_clip = surface.get_clip()
            surface.set_clip(clip_rect)
            base_y = clip_rect.bottom - int(round(self.cutscene_crawl_px))
            for idx, ln in enumerate(lines):
                ly = base_y + idx * line_h
                if ly + line_h < clip_rect.top or ly > clip_rect.bottom:
                    continue
                surface.blit(self.fonts.lore.render(ln, True, TEXT_BONE), (text_x + 2, ly))

            # Soft top & bottom dark shadow feathers so crawling lines emerge & fade organically
            fade_h = 26
            top_fade = pygame.Surface((clip_rect.width, fade_h), pygame.SRCALPHA)
            bot_fade = pygame.Surface((clip_rect.width, fade_h), pygame.SRCALPHA)
            for fy in range(fade_h):
                a_top = int(round(235 * (1.0 - fy / max(1, fade_h - 1))))
                a_bot = int(round(235 * (fy / max(1, fade_h - 1))))
                pygame.draw.line(top_fade, (*PANEL_INNER, a_top), (0, fy), (clip_rect.width - 1, fy))
                pygame.draw.line(bot_fade, (*PANEL_INNER, a_bot), (0, fy), (clip_rect.width - 1, fy))
            surface.blit(top_fade, (clip_rect.x, clip_rect.top))
            surface.blit(bot_fade, (clip_rect.x, clip_rect.bottom - fade_h))
            surface.set_clip(prev_clip)

            # Vertical progress track
            track = pygame.Rect(pane.right - 10, pane.y + 10, 4, pane.height - 20)
            pygame.draw.rect(surface, (28, 25, 34), track, border_radius=2)
            frac = self.cutscene_crawl_px / max(1.0, max_crawl_px)
            thumb_h = max(28, int(track.height * min(1.0, clip_rect.height / max(1.0, float(total_text_h)))))
            thumb_y = track.y + int((track.height - thumb_h) * frac)
            pygame.draw.rect(surface, BORDER_GOLD, (track.x, thumb_y, track.width, thumb_h), border_radius=2)

            if self.cutscene_reached_bottom:
                hint_txt = "Chronicle complete — click Continue or press Enter"
                hint_col = EMERALD_OK
            elif self.cutscene_crawl_active:
                hint_txt = "Auto-crawling — Mouse Wheel to scroll, Esc/Enter to Skip"
                hint_col = TEXT_GOLD
            else:
                hint_txt = "Manual scroll — Mouse Wheel / Arrows, Esc/Enter to Skip"
                hint_col = TEXT_GOLD
            sh_surf = self.fonts.small_bold.render(hint_txt, True, hint_col)
            # Place hint centered neatly in its own dedicated row above the footer buttons (zero overlap!)
            hint_y = pane.bottom + 8
            surface.blit(sh_surf, (box.centerx - sh_surf.get_width() // 2, hint_y))

            toggle_lbl = "Pause Crawl" if self.cutscene_crawl_active else "Resume Crawl"
            toggle_btn = UIButton(
                pygame.Rect(box.centerx - 242, box.bottom - 52, 224, 38),
                "toggle_cutscene_crawl",
                toggle_lbl,
                enabled=True,
                accent=BORDER_IRON,
            )
            skip_lbl = "Continue" if self.cutscene_reached_bottom else "Skip Intro"
            skip_btn = UIButton(
                pygame.Rect(box.centerx + 18, box.bottom - 52, 224, 38),
                "skip_cutscene",
                skip_lbl,
                enabled=True,
                hotkey="Esc",
                accent=BORDER_GOLD,
            )
            self.buttons.extend([toggle_btn, skip_btn])
            draw_button(surface, toggle_btn, self.fonts, mouse_pos)
            draw_button(surface, skip_btn, self.fonts, mouse_pos)
            return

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
        focused: bool = False,
    ) -> None:
        """Render a tactile grimdark iron-and-brass horizontal volume slider (mouse or keyboard/gamepad)."""
        if focused:
            glow_r = pygame.Rect(track_rect.x - 8, track_rect.y - 25, track_rect.width + 16, track_rect.height + 34)
            pygame.draw.rect(surface, (28, 22, 18), glow_r, border_radius=5)
            pygame.draw.rect(surface, TEXT_GOLD, glow_r, 1, border_radius=5)
        lbl_col = TEXT_GOLD if focused else (TEXT_BONE if not muted else TEXT_MUTED)
        lbl_surf = self.fonts.small_bold.render(label, True, lbl_col)
        surface.blit(lbl_surf, (track_rect.x, track_rect.y - 22))
        pct_base = "MUTED" if muted else f"{int(round(value * 100))}%"
        pct_txt = f"< {pct_base} >" if focused else pct_base
        pct_col = BLOOD_BRIGHT if muted else TEXT_GOLD
        pct_surf = self.fonts.small_bold.render(pct_txt, True, pct_col)
        surface.blit(pct_surf, (track_rect.right - pct_surf.get_width(), track_rect.y - 22))

        # Recessed forged-iron trough with beveled brass lip
        pygame.draw.rect(surface, (10, 9, 13), track_rect, border_radius=3)
        fill_w = max(0, int(round(track_rect.width * max(0.0, min(1.0, value)))))
        if fill_w > 0:
            active_fill = (68, 60, 70) if muted else fill_color
            pygame.draw.rect(
                surface,
                active_fill,
                pygame.Rect(track_rect.x + 1, track_rect.y + 1, max(1, fill_w - 2), track_rect.height - 2),
                border_radius=2,
            )
            sheen = (min(255, active_fill[0] + 40), min(255, active_fill[1] + 32), min(255, active_fill[2] + 32))
            pygame.draw.line(surface, sheen, (track_rect.x + 2, track_rect.y + 2), (track_rect.x + max(2, fill_w - 3), track_rect.y + 2), 1)
        hovered = focused or track_rect.inflate(10, 14).collidepoint(mouse_pos)
        pygame.draw.rect(surface, BORDER_GOLD if hovered else (112, 96, 74), track_rect, 1, border_radius=3)

        # Forged diamond-faceted brass slider crest
        knob_x = track_rect.x + fill_w
        knob_y = track_rect.centery
        sh_pts = [(knob_x + 1, knob_y - 9), (knob_x + 9, knob_y + 1), (knob_x + 1, knob_y + 10), (knob_x - 7, knob_y + 1)]
        outer_pts = [(knob_x, knob_y - 9), (knob_x + 8, knob_y), (knob_x, knob_y + 9), (knob_x - 8, knob_y)]
        inner_pts = [(knob_x, knob_y - 4), (knob_x + 4, knob_y), (knob_x, knob_y + 4), (knob_x - 4, knob_y)]
        pygame.draw.polygon(surface, BORDER_SHADOW, sh_pts)
        pygame.draw.polygon(surface, TEXT_GOLD if (hovered and not muted) else BRASS_RIVET, outer_pts)
        pygame.draw.polygon(surface, (245, 218, 148) if hovered else BORDER_GOLD, outer_pts, 1)
        pygame.draw.polygon(surface, (116, 26, 36) if not muted else PANEL_DARK, inner_pts)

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
        title_mode: bool = False,
    ) -> None:
        """Render the Expedition Menu (in-game) or Settings Menu (Title Screen) inside `viewport`."""
        self.buttons.clear()

        dim = pygame.Surface(viewport.size, pygame.SRCALPHA)
        dim.fill((0, 0, 0, 148 if title_mode else 128))
        surface.blit(dim, viewport.topleft)

        # Abandon Current Delve confirmation sub-modal (dungeon exits)
        if not title_mode and self.abandon_confirm_target in ("title", "quit"):
            self.music_slider_rect = None
            self.sfx_slider_rect = None
            self.system_menu_order = []
            confirm_is_quit = self.abandon_confirm_target == "quit"

            box_w = min(512, viewport.width - 56)
            box_h = min(244, viewport.height - 64)
            box = pygame.Rect(viewport.centerx - box_w // 2, viewport.centery - box_h // 2, box_w, box_h)
            draw_ornate_medieval_frame(
                surface,
                box,
                bg=(18, 11, 14),
                alpha=232,
                border_gold=BLOOD_BRIGHT,
                rim=22,
            )
            draw_ornate_banner_title(
                surface,
                box.centerx,
                box.y + 18,
                "ABANDON CURRENT DELVE?",
                self.fonts.heading,
                subtitle=None,
                max_width=box.width - 36,
                title_color=(244, 186, 152),
                accent_color=BLOOD_BRIGHT,
            )

            warn_text = (
                "Everything gained since leaving town will be lost. "
                "Your chronicle is only recorded in town."
            )
            lines = wrap_text(warn_text, self.fonts.body, box.width - 68)
            line_h = self.fonts.body.get_linesize() + 4
            text_y = box.y + 84
            for ln in lines:
                surf = self.fonts.body.render(ln, True, TEXT_BONE)
                tx = box.centerx - surf.get_width() // 2
                draw_text_shadow(surface, self.fonts.body, ln, TEXT_BONE, (tx, text_y))
                text_y += line_h

            btn_h = 44
            btn_y = box.bottom - 22 - btn_h
            draw_divider(surface, box.x + 28, btn_y - 16, box.width - 56, BORDER_IRON)

            gap = 18
            inner_w = box.width - 56
            stay_w = int(inner_w * 0.42)
            abandon_w = inner_w - stay_w - gap
            stay_btn = UIButton(
                pygame.Rect(box.x + 28, btn_y, stay_w, btn_h),
                "menu_abandon_stay",
                "Stay",
                enabled=True,
                hotkey="Esc",
                accent=BORDER_GOLD,
            )
            abandon_btn = UIButton(
                pygame.Rect(box.x + 28 + stay_w + gap, btn_y, abandon_w, btn_h),
                "quit_app" if confirm_is_quit else "return_title",
                "Abandon & Quit" if confirm_is_quit else "Abandon & Return",
                enabled=True,
                hotkey="",
                accent=BLOOD_BRIGHT,
            )
            self.buttons.extend([stay_btn, abandon_btn])
            self.abandon_confirm_focus_idx = 1 if self.abandon_confirm_focus_idx == 1 else 0
            draw_button(surface, stay_btn, self.fonts, mouse_pos, focused=(self.abandon_confirm_focus_idx == 0))
            draw_button(surface, abandon_btn, self.fonts, mouse_pos, focused=(self.abandon_confirm_focus_idx == 1))
            return

        # Permanent saving is available in Fieldenberg while alive and outside active combat / death saves
        in_death_save = (
            engine.mode == GameMode.PROMPT
            and engine.current_prompt is not None
            and engine.current_prompt.kind == "death_save"
        )
        in_town = engine.player is not None and bool(engine.player.in_town)
        alive_safe = (
            engine.player is not None
            and engine.player.hit_points > 0
            and engine.mode != GameMode.COMBAT
            and not in_death_save
        )
        can_save = alive_safe and in_town

        box_w = min(484, viewport.width - 56)
        box_h = min(492 if title_mode else 496, viewport.height - 54)
        box = pygame.Rect(viewport.centerx - box_w // 2, viewport.centery - box_h // 2, box_w, box_h)
        draw_ornate_medieval_frame(surface, box, bg=(14, 12, 18), alpha=216 if title_mode else 204, border_gold=BORDER_GOLD, rim=22)

        if title_mode:
            banner_title = "S E T T I N G S"
            sub_txt = "Audio, display & preferences — saved automatically."
        else:
            banner_title = "EXPEDITION MENU"
            if can_save:
                sub_txt = "Fieldenberg hearth — your chronicle is recorded safely."
            else:
                sub_txt = "Your chronicle is only recorded in town."
        draw_ornate_banner_title(
            surface,
            box.centerx,
            box.y + 16,
            banner_title,
            self.fonts.heading,
            subtitle=sub_txt,
            subtitle_font=self.fonts.small,
            max_width=box.width - 36,
            title_color=TEXT_GOLD,
            accent_color=BORDER_GOLD,
        )

        # Separate Music Volume & Sound FX Volume Sliders (click/drag or Up/Down + Left/Right!)
        order: list[tuple[str, bool]] = [("slider:music", True), ("slider:sfx", True)]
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
            focused=(self.system_focus_idx == 0),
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
            focused=(self.system_focus_idx == 1),
        )
        draw_divider(surface, box.x + 24, box.y + 178, box.width - 48, BORDER_IRON)

        fs_lbl = "Switch to Windowed Mode" if fullscreen else "Switch to Fullscreen"
        if title_mode:
            mute_lbl = "Unmute All Audio" if muted else "Mute All Audio"
            test_lbl = "Test Sound Effect (Muted)" if muted else "Test Sound Effect"
            specs = [
                ("toggle_mute", mute_lbl, "M", True, BLOOD_BRIGHT if muted else BORDER_IRON),
                ("toggle_fullscreen", fs_lbl, "F11", True, BORDER_GOLD if fullscreen else BORDER_IRON),
                ("test_sfx_preview", test_lbl, "T", not muted, QUANTUM_BRIGHT),
                ("reset_audio_defaults", "Reset Audio Defaults (55% / 75%)", "R", True, BORDER_IRON),
                ("close_system_menu", "Back to Title Screen", "Esc", True, BORDER_GOLD),
            ]
        else:
            if can_save:
                title_exit_spec = ("menu_save_title", "Save & Return to Title Screen", "T", True, (110, 185, 220))
                quit_exit_spec = ("menu_save_quit", "Save & Quit to Desktop", "Q", True, BLOOD_BRIGHT)
            elif not in_town:
                title_exit_spec = ("menu_confirm_abandon_title", "Return to Title Screen", "T", True, (175, 118, 96))
                quit_exit_spec = ("menu_confirm_abandon_quit", "Quit to Desktop", "Q", True, BLOOD_BRIGHT)
            else:
                title_exit_spec = ("return_title", "Return to Title Screen", "T", True, BORDER_IRON)
                quit_exit_spec = ("quit_app", "Quit to Desktop", "Q", True, BLOOD_BRIGHT)

            specs = [
                ("close_system_menu", "Resume Expedition", "Esc", True, BORDER_GOLD),
                ("open_bestiary", "Bestiary", "B", True, (196, 146, 76)),
                ("toggle_fullscreen", fs_lbl, "F11", True, BORDER_IRON),
                title_exit_spec,
                quit_exit_spec,
            ]
            if engine.player is not None and engine.player.is_playtest:
                specs.insert(1, ("open_sandbox", "Playtest Sandbox", "F9", True, QUANTUM_BRIGHT))

        for aid, _lbl, _hk, en, _acc in specs:
            order.append((aid, bool(en)))
        self.system_menu_order = order
        if not (0 <= self.system_focus_idx < len(order)) or not order[self.system_focus_idx][1]:
            self.system_focus_idx = 0 if title_mode else (2 if len(order) > 2 else 0)

        y = box.y + 190
        btn_w = box.width - 48
        avail = max(210, box.bottom - 14 - y)
        gap = 8
        btn_h = min(44 if title_mode else 42, max(28, (avail - gap * (len(specs) - 1)) // len(specs)))
        for idx, (aid, lbl, hk, en, acc) in enumerate(specs):
            btn = UIButton(
                pygame.Rect(box.x + 24, y, btn_w, btn_h),
                aid,
                lbl,
                enabled=en,
                hotkey=hk,
                accent=acc if en else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos, focused=(self.system_focus_idx == idx + 2))
            y += btn_h + gap

    def step_system_focus(self, delta: int) -> None:
        """Step focus across Expedition Menu sliders and enabled action buttons."""
        from sauengard.gfx.focus import step_focus_index

        if not self.system_menu_order:
            return
        mask = [en for _, en in self.system_menu_order]
        self.system_focus_idx = step_focus_index(self.system_focus_idx, len(mask), delta, mask)

    def focused_system_target(self) -> str | None:
        """Return the focused System Menu target id (`slider:music`, `slider:sfx`, or button action_id)."""
        if 0 <= self.system_focus_idx < len(self.system_menu_order):
            tid, en = self.system_menu_order[self.system_focus_idx]
            return tid if en else None
        return None

    def step_abandon_confirm_focus(self, delta: int) -> None:
        """Toggle keyboard/gamepad focus between Stay (0) and Abandon (1)."""
        if self.abandon_confirm_target is None:
            return
        self.abandon_confirm_focus_idx = (self.abandon_confirm_focus_idx + (1 if delta >= 0 else -1)) % 2

    def focused_abandon_confirm_target(self) -> str | None:
        """Return the currently focused action_id inside the Abandon Current Delve confirmation dialog."""
        if self.abandon_confirm_target is None:
            return None
        if self.abandon_confirm_focus_idx == 0:
            return "menu_abandon_stay"
        return "quit_app" if self.abandon_confirm_target == "quit" else "return_title"

    def draw_playtest_sandbox(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render the ornate Playtest Sandbox modal (F9 — only available for playtest heroes)."""
        self.buttons.clear()
        p = engine.player
        if p is None or not p.is_playtest:
            return

        dim = pygame.Surface(viewport.size, pygame.SRCALPHA)
        dim.fill((0, 0, 0, 185))
        surface.blit(dim, viewport.topleft)

        box_w = min(700, viewport.width - 28)
        box_h = min(580, viewport.height - 20)
        box = pygame.Rect(viewport.centerx - box_w // 2, viewport.centery - box_h // 2, box_w, box_h)
        draw_ornate_medieval_frame(surface, box, bg=(14, 12, 19), alpha=208, border_gold=QUANTUM_BRIGHT, rim=22)

        hdr = "PLAYTEST  SANDBOX"
        hw = self.fonts.heading.size(hdr)[0]
        draw_text_shadow(surface, self.fonts.heading, hdr, TEXT_GOLD, (box.centerx - hw // 2, box.y + 14))

        inv_txt = "ON" if p.invulnerable else "OFF"
        loc_txt = "Town" if p.in_town else f"Depth {p.dungeon_level}"
        status = f"{p.name}  |  {loc_txt}  |  HP {p.hit_points}/{p.maximum_hit_points}  |  QP {p.quantum_units}/{p.maximum_quantum_units}  |  Invulnerable: {inv_txt}"
        s_surf = self.fonts.small.render(status, True, (165, 225, 190) if p.invulnerable else TEXT_SOFT)
        surface.blit(s_surf, (box.centerx - s_surf.get_width() // 2, box.y + 42))
        draw_divider(surface, box.x + 22, box.y + 62, box.width - 44, BORDER_GOLD)

        # Row 1: Core Hero Toggles & Utility Actions
        y = box.y + 72
        pad_x = box.x + 22
        inner_w = box.width - 44
        quick_specs = [
            ("playtest:toggle_invulnerable", f"Invulnerable: {inv_txt}", "G", (95, 215, 135) if p.invulnerable else BLOOD_BRIGHT),
            ("playtest:full_restore", "Full Heal & QP", "H", (110, 210, 165)),
            ("playtest:stock_all_gear", "Restock Arsenal", "E", BORDER_GOLD),
            ("playtest:recruit_allies", "Recruit All Allies", "A", QUANTUM_BRIGHT),
        ]
        qw = (inner_w - 18) // 2
        for idx, (aid, lbl, hk, acc) in enumerate(quick_specs):
            r, c = divmod(idx, 2)
            btn = UIButton(pygame.Rect(pad_x + c * (qw + 18), y + r * 34, qw, 28), aid, lbl, hotkey=hk, accent=acc)
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos, focused=(self.sandbox_focus_idx == len(self.buttons) - 1))
        y += 74

        # Row 2: Instant Depth Warper (Town, Depths 1..30, & Expansion Stage)
        lbl_w = self.fonts.small.render("WARP TO DEPTH (1-30) OR TOWN EXPANSION STAGE:", True, TEXT_GOLD)
        surface.blit(lbl_w, (pad_x, y))
        y += 20
        warps = [
            ("playtest:warp_town", "Town"),
            ("playtest:warp_depth:1", "D1"),
            ("playtest:warp_depth:5", "D5"),
            ("playtest:warp_depth:10", "D10"),
            ("playtest:warp_depth:15", "D15"),
            ("playtest:warp_depth:20", "D20"),
            ("playtest:warp_depth:21", "D21"),
            ("playtest:warp_depth:25", "D25"),
            ("playtest:warp_depth:26", "D26"),
            (f"playtest:warp_depth:{max(1, p.dungeon_level - 1)}", "Prev -1"),
            (f"playtest:warp_depth:{min(30, p.dungeon_level + 1)}", "Next +1"),
            ("playtest:set_town_stage:next", f"Stage {p.town_expansion_stage}"),
        ]
        cols = 6
        gap = 6
        cell_w = (inner_w - gap * (cols - 1)) // cols
        for idx, (aid, lbl) in enumerate(warps):
            r, c = divmod(idx, cols)
            btn = UIButton(
                pygame.Rect(pad_x + c * (cell_w + gap), y + r * 30, cell_w, 25),
                aid,
                lbl,
                accent=BORDER_GOLD if lbl in ("Town", "D20", "D25") else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos, focused=(self.sandbox_focus_idx == len(self.buttons) - 1))
        rows_used = (len(warps) + cols - 1) // cols
        y += rows_used * 30 + 6

        # Row 2a: Act I-III Climaxes, Celebrations & Rare Easter Eggs (4 wide columns — zero text truncation!)
        lbl_c = self.fonts.small.render("CLIMAX VICTORIES, CELEBRATIONS & EASTER EGGS:", True, TEXT_GOLD)
        surface.blit(lbl_c, (pad_x, y))
        y += 20
        climax_specs = [
            ("playtest:trigger_queen_demise", "Queen Fall", BLOOD_BRIGHT),
            ("playtest:trigger_deaf_one_victory", "Deaf Fall", BLOOD_BRIGHT),
            ("playtest:trigger_crimson_duel1_end", "Ghost Duel 1", BLOOD_BRIGHT),
            ("playtest:trigger_crimson_duel2_victory", "Ghost Climax", BLOOD_BRIGHT),
            ("playtest:trigger_celebration", "Celebrate!", BORDER_GOLD),
            ("playtest:trigger_poe_toaster", "Poe Toaster", BLOOD_BRIGHT),
            ("playtest:spawn_peewee", "Pee-wee", BORDER_GOLD),
            ("playtest:spawn_monster:MachineGunn", "Machine Gunn", BORDER_GOLD),
        ]
        c_cols = 4
        c_w = (inner_w - gap * (c_cols - 1)) // c_cols
        for idx, (aid, lbl, acc) in enumerate(climax_specs):
            r, c = divmod(idx, c_cols)
            btn = UIButton(
                pygame.Rect(pad_x + c * (c_w + gap), y + r * 30, c_w, 25),
                aid,
                lbl,
                accent=acc,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos, focused=(self.sandbox_focus_idx == len(self.buttons) - 1))
        y += ((len(climax_specs) + c_cols - 1) // c_cols) * 30 + 6

        # Row 2b: Dedicated 2.5D Boss Lair Showcases (South -> North approach!)
        lbl_l = self.fonts.small.render("VISIT 2.5D BOSS LAIRS (SOUTH → NORTH):", True, TEXT_GOLD)
        surface.blit(lbl_l, (pad_x, y))
        y += 20
        lair_specs = [
            ("playtest:warp_lair:queen_hallway", "Queen (D20)", BLOOD_BRIGHT),
            ("playtest:warp_lair:ash_crucible", "Ash Crucible (D24)", (236, 152, 62)),
            ("playtest:warp_lair:deaf_sanctum", "Deaf One (D25)", QUANTUM_BRIGHT),
            ("playtest:warp_lair:crimson_sanctum", "Crimson (D26)", BLOOD_BRIGHT),
        ]
        lw = (inner_w - 18) // 4
        for idx, (aid, lbl, acc) in enumerate(lair_specs):
            btn = UIButton(
                pygame.Rect(pad_x + idx * (lw + 6), y, lw, 28),
                aid,
                lbl,
                accent=acc,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos, focused=(self.sandbox_focus_idx == len(self.buttons) - 1))
        y += 34

        # Row 3: Quick-Spawn Showcase Foes (Test Weapons, Spells, Floating/Hovering/Grounded Foes & Bosses!)
        lbl_m = self.fonts.small.render("SPAWN FOE FOR COMBAT & SPELL TESTING:", True, TEXT_GOLD)
        surface.blit(lbl_m, (pad_x, y))
        y += 20
        spawns = [
            ("Gnoll", "Gnoll"),
            ("Wraith", "Wraith (Float)"),
            ("Harpy", "Harpy (Hover)"),
            ("FireGiant", "Fire Giant"),
            ("AncientDragon", "Ancient Dragon"),
            ("AshAutokrator", "Ash Autokrator"),
            ("CrimsonGhost", "The Crimson Ghost"),
            ("WickedQueenJannbrielle", "Wicked Queen"),
            ("TheDeafOne", "The Deaf One"),
        ]
        scols = 3
        sw = (inner_w - 12) // scols
        for idx, (mid, lbl) in enumerate(spawns):
            r, c = divmod(idx, scols)
            btn = UIButton(
                pygame.Rect(pad_x + c * (sw + 6), y + r * 31, sw, 26),
                f"playtest:spawn_monster:{mid}",
                lbl,
                accent=BLOOD_BRIGHT if mid in ("AshAutokrator", "CrimsonGhost", "WickedQueenJannbrielle", "TheDeafOne") else BORDER_IRON,
            )
            self.buttons.append(btn)
            draw_button(surface, btn, self.fonts, mouse_pos, focused=(self.sandbox_focus_idx == len(self.buttons) - 1))

        # Close footer button
        close_btn = UIButton(
            pygame.Rect(box.centerx - 110, box.bottom - 42, 220, 30),
            "close_sandbox",
            "Close Sandbox",
            hotkey="F9",
            accent=BORDER_GOLD,
        )
        self.buttons.append(close_btn)
        draw_button(surface, close_btn, self.fonts, mouse_pos, focused=(self.sandbox_focus_idx == len(self.buttons) - 1))

    def step_sandbox_focus(self, direction: Any) -> None:
        """Move focus across Playtest Sandbox buttons using 2D arrows or linear Tab/Shift+Tab."""
        from sauengard.gfx.focus import UIAction, step_2d_focus, step_focus_index

        if not self.buttons:
            self.sandbox_focus_idx = -1
            return
        mask = [bool(b.enabled) for b in self.buttons]
        if direction in (UIAction.NEXT_ZONE, UIAction.PREV_ZONE):
            delta = 1 if direction == UIAction.NEXT_ZONE else -1
            self.sandbox_focus_idx = step_focus_index(self.sandbox_focus_idx, len(self.buttons), delta, mask)
        else:
            self.sandbox_focus_idx = step_2d_focus([b.rect for b in self.buttons], self.sandbox_focus_idx, direction, mask)

    def focused_sandbox_action(self) -> str | None:
        """Return the focused Playtest Sandbox button's action_id if valid."""
        if 0 <= self.sandbox_focus_idx < len(self.buttons) and self.buttons[self.sandbox_focus_idx].enabled:
            return self.buttons[self.sandbox_focus_idx].action_id
        return None

    # -----------------------------------------------------------------------
    # 7. The Bestiary of Sauengard
    # -----------------------------------------------------------------------

    @staticmethod
    def _trunc_ascii(font: pygame.font.Font, text: str, max_w: int) -> str:
        """Truncate text cleanly using ASCII '...' (Gothica-Book lacks Unicode ellipsis)."""
        if max_w <= 12 or font.size(text)[0] <= max_w:
            return text
        out = text
        while len(out) > 2 and font.size(out + "...")[0] > max_w:
            out = out[:-1]
        return out.rstrip() + "..."

    @staticmethod
    def _blit_fitted_sprite(
        surface: pygame.Surface,
        sprite: pygame.Surface,
        box: pygame.Rect,
        pad: int = 4,
    ) -> None:
        """Scale and center a 3D monster sprite inside `box` preserving aspect ratio."""
        sw, sh = sprite.get_size()
        if sw <= 0 or sh <= 0:
            return
        max_w = max(8, box.width - pad * 2)
        max_h = max(8, box.height - pad * 2)
        scale = min(max_w / sw, max_h / sh)
        nw = max(1, int(round(sw * scale)))
        nh = max(1, int(round(sh * scale)))
        scaled = pygame.transform.smoothscale(sprite, (nw, nh))
        surface.blit(scaled, (box.centerx - nw // 2, box.centery - nh // 2))

    def draw_bestiary(
        self,
        surface: pygame.Surface,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render the full-screen illustrated Two-Page Bestiary of Sauengard."""
        self.buttons.clear()
        w, h = surface.get_size()

        # Deep obsidian veil behind the open tome
        veil = pygame.Surface((w, h), pygame.SRCALPHA)
        veil.fill((6, 5, 9, 172))
        surface.blit(veil, (0, 0))

        fw = min(1224, w - 16)
        fh = min(734, h - 14)
        folio = pygame.Rect((w - fw) // 2, (h - fh) // 2, fw, fh)
        draw_ornate_medieval_frame(surface, folio, bg=(15, 13, 19), alpha=216, border_gold=BORDER_GOLD)

        all_entries = self.get_bestiary_entries(engine)
        slain_counts = engine.player.slain_counts if engine.player is not None else {}
        cg_stage = int(engine.player.crimson_ghost_stage) if engine.player is not None else 0
        discovered_ids = self.bestiary_discovered_ids(engine)
        discovered_cnt = sum(1 for e in all_entries if e.id in discovered_ids)
        # The Crimson Ghost is beyond death — exclude him from Slain totals & Slain species denominator.
        total_slain = sum(int(v) for k, v in slain_counts.items() if k != "CrimsonGhost")
        species_slain = sum(1 for k, v in slain_counts.items() if k != "CrimsonGhost" and int(v) > 0)
        slain_species_cap = sum(1 for e in all_entries if e.id != "CrimsonGhost")
        filtered = self.get_filtered_bestiary(engine)
        selected = self.selected_bestiary_entry(engine)

        def _cg_standing(stage: int) -> tuple[str, str, tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
            """Return (row_badge, detail_badge, bg, border, fg) for the Crimson Ghost's unique standing."""
            if stage >= 3:
                return ("BEYOND DEATH", "UNCONQUERED • RESPECTED", (78, 16, 28), BORDER_GOLD, (255, 214, 154))
            if stage == 1:
                return ("SIGHTED", "PHANTOM • SIGHTED", (42, 30, 38), (196, 134, 96), (242, 206, 152))
            return ("UNCONQUERED", "UNCONQUERED", (64, 18, 28), BLOOD_BRIGHT, (255, 206, 206))

        # ---- Header Band (inset cleanly inside the carved gothic frame pillars & ruby crest) ----
        inner_l = folio.x + 56
        inner_r = folio.right - 56
        hdr_y = folio.y + 42

        title_str = "THE BESTIARY"
        draw_text_shadow(surface, self.fonts.title, title_str, TEXT_GOLD, (inner_l, hdr_y))
        tw = self.fonts.title.size(title_str)[0]
        # Crimson heraldic diamond beside title
        dia_x = inner_l + tw + 16
        dia_y = hdr_y + self.fonts.title.get_height() // 2
        if dia_x < inner_r - 220:
            dia = [(dia_x, dia_y - 5), (dia_x + 5, dia_y), (dia_x, dia_y + 5), (dia_x - 5, dia_y)]
            pygame.draw.polygon(surface, (148, 28, 38), dia)
            pygame.draw.polygon(surface, BORDER_GOLD, dia, 1)

        sub_parts = [f"Discovered: {discovered_cnt}/{len(all_entries)} Creatures"]
        if engine.player is not None:
            sub_parts.append(f"Slain: {total_slain} ({species_slain}/{slain_species_cap} Species)")
        else:
            sub_parts.append("Encounter beasts in the dungeon to unlock their pages")
        sub_txt = "   |   ".join(sub_parts)
        sub_surf = self.fonts.small_bold.render(sub_txt, True, TEXT_SOFT)
        surface.blit(sub_surf, (inner_l, hdr_y + self.fonts.title.get_height() + 1))

        close_btn = UIButton(
            pygame.Rect(inner_r - 114, hdr_y + 4, 114, 34),
            "close_bestiary",
            "Close",
            hotkey="Esc",
            accent=BLOOD_BRIGHT,
        )
        self.buttons.append(close_btn)
        draw_button(surface, close_btn, self.fonts, mouse_pos)

        div_y = hdr_y + self.fonts.title.get_height() + 23
        draw_divider(surface, inner_l, div_y, inner_r - inner_l, BORDER_GOLD)

        # ---- Filter Bar ----
        filt_y = div_y + 9
        filter_specs: list[tuple[str, str]] = [
            ("all", f"All ({len(all_entries)})"),
            ("lv1_4", "Lv 1-4"),
            ("lv5_9", "Lv 5-9"),
            ("lv10_14", "Lv 10-14"),
            ("lv15_20", "Lv 15+"),
            ("bosses", "Bosses"),
        ]
        if engine.player is not None:
            filter_specs.append(("discovered", f"Seen ({discovered_cnt})"))
            filter_specs.append(("slain", f"Slain ({species_slain})"))

        fx = inner_l
        for fid, flbl in filter_specs:
            bw = max(72, self.fonts.small_bold.size(flbl)[0] + 22)
            if fx + bw > inner_r:
                break
            active = (self.bestiary_filter == fid)
            acc = BLOOD_BRIGHT if (active and fid in ("bosses", "slain")) else (BORDER_GOLD if active else BORDER_IRON)
            fbtn = UIButton(pygame.Rect(fx, filt_y, bw, 28), f"bestiary_filter:{fid}", flbl, accent=acc)
            self.buttons.append(fbtn)
            draw_button(surface, fbtn, self.fonts, mouse_pos)
            if active:
                pygame.draw.rect(surface, TEXT_GOLD, fbtn.rect.inflate(-4, -4), 1, border_radius=3)
            fx += bw + 6

        # ---- Two-Page Open Tome Body ----
        body_y = filt_y + 36
        body_bottom = folio.bottom - 44
        body_h = max(240, body_bottom - body_y)

        spine_w = 18
        total_body_w = inner_r - inner_l
        left_w = max(270, min(398, int((total_body_w - spine_w) * 0.37)))
        right_w = total_body_w - spine_w - left_w

        left_page = pygame.Rect(inner_l, body_y, left_w, body_h)
        spine_rect = pygame.Rect(left_page.right, body_y, spine_w, body_h)
        right_page = pygame.Rect(spine_rect.right, body_y, right_w, body_h)

        # Recessed gothic page backgrounds
        draw_stone_panel(surface, left_page, bg=(14, 12, 18), border=BORDER_IRON, ornate=False)
        draw_stone_panel(surface, right_page, bg=(18, 15, 22), border=BORDER_GOLD, ornate=False)

        # Dark leather book-spine gutter with subtle shadow lines & brass binding rivets
        pygame.draw.rect(surface, (10, 8, 12), spine_rect)
        pygame.draw.line(surface, (44, 38, 34), (spine_rect.centerx, spine_rect.y + 8), (spine_rect.centerx, spine_rect.bottom - 8), 2)
        for ry_frac in (0.14, 0.50, 0.86):
            ry = spine_rect.y + int(spine_rect.height * ry_frac)
            pygame.draw.circle(surface, BRASS_RIVET, (spine_rect.centerx, ry), 3)
            pygame.draw.circle(surface, BORDER_SHADOW, (spine_rect.centerx, ry), 1)

        # ---- LEFT PAGE: Power-Ranked Monster Index ----
        list_pad = 8
        footer_h = 22
        list_area = pygame.Rect(
            left_page.x + list_pad,
            left_page.y + list_pad,
            left_page.width - list_pad * 2 - 8,
            max(80, left_page.height - list_pad * 2 - footer_h),
        )
        self.bestiary_list_rect = left_page

        row_h = 44
        row_gap = 4
        step_h = row_h + row_gap
        vis_rows = max(1, (list_area.height + row_gap) // step_h)
        self.bestiary_list_visible_rows = vis_rows
        self.bestiary_list_max_scroll = max(0, len(filtered) - vis_rows)
        self.bestiary_list_scroll = max(0, min(self.bestiary_list_max_scroll, self.bestiary_list_scroll))

        if not filtered:
            empty_msg = "No beasts discovered here yet."
            esurf = self.fonts.body.render(empty_msg, True, TEXT_MUTED)
            surface.blit(esurf, (list_area.centerx - esurf.get_width() // 2, list_area.y + 40))
        else:
            start_i = self.bestiary_list_scroll
            end_i = min(len(filtered), start_i + vis_rows)
            ry = list_area.y
            for idx in range(start_i, end_i):
                entry = filtered[idx]
                is_disc = (entry.id in discovered_ids)
                row_rect = pygame.Rect(list_area.x, ry, list_area.width, row_h)
                is_sel = (selected is not None and entry.id == selected.id)
                is_hov = row_rect.collidepoint(mouse_pos)

                # Register invisible click target button for crisp selection
                self.buttons.append(UIButton(row_rect, f"bestiary_select:{entry.id}", ""))

                bg_col = (42, 33, 46) if is_sel else ((30, 26, 36) if is_hov else (20, 18, 26))
                bdr_col = BORDER_GOLD if is_sel else (BORDER_IRON if is_hov else (44, 39, 46))
                pygame.draw.rect(surface, bg_col, row_rect, border_radius=4)
                pygame.draw.rect(surface, bdr_col, row_rect, 1, border_radius=4)
                if is_sel:
                    pygame.draw.rect(
                        surface,
                        (BLOOD_BRIGHT if (is_disc and entry.is_boss) else BORDER_GOLD),
                        pygame.Rect(row_rect.x + 1, row_rect.y + 3, 3, row_rect.height - 6),
                        border_radius=2,
                    )

                # Rank numeral (1..87 — avoids Gothica-Book's cross-like '#' glyph)
                rk_txt = f"{entry.rank}."
                rk_surf = self.fonts.micro.render(rk_txt, True, TEXT_GOLD if is_sel else TEXT_MUTED)
                surface.blit(rk_surf, (row_rect.x + 8, row_rect.centery - rk_surf.get_height() // 2))

                # 34x34 Sprite Thumbnail (shrouded '?' shadow veil until encountered!)
                thumb_box = pygame.Rect(row_rect.x + 34, row_rect.y + 5, 34, 34)
                pygame.draw.rect(surface, (12, 10, 16), thumb_box, border_radius=3)
                pygame.draw.rect(surface, (52, 46, 56), thumb_box, 1, border_radius=3)
                if is_disc:
                    spr = self.assets.get_monster_sprite(entry.id, size=64)
                    self._blit_fitted_sprite(surface, spr, thumb_box, pad=2)
                else:
                    pygame.draw.circle(surface, (28, 24, 36), thumb_box.center, 11)
                    q_s = self.fonts.small_bold.render("?", True, (118, 102, 74))
                    surface.blit(q_s, (thumb_box.centerx - q_s.get_width() // 2, thumb_box.centery - q_s.get_height() // 2))

                tx = thumb_box.right + 8
                if not is_disc:
                    nm_col = TEXT_SOFT if is_sel else TEXT_MUTED
                    surface.blit(self.fonts.small_bold.render("???", True, nm_col), (tx, row_rect.y + 4))
                    meta_trunc = self._trunc_ascii(self.fonts.micro, "Undiscovered — Encounter to reveal", max(60, row_rect.right - 8 - tx))
                    surface.blit(self.fonts.micro.render(meta_trunc, True, (96, 90, 104)), (tx, row_rect.y + 24))
                else:
                    # Right-side Slain badge, Boss tag, or Crimson Ghost unique standing
                    kills = int(slain_counts.get(entry.id, 0))
                    right_reserve = 8
                    if entry.id == "CrimsonGhost":
                        rb_txt, _, rb_bg, rb_bd, rb_fg = _cg_standing(cg_stage)
                        pw = self.fonts.micro.size(rb_txt)[0] + 12
                        pill_rect = pygame.Rect(row_rect.right - pw - 6, row_rect.y + 5, pw, 17)
                        pygame.draw.rect(surface, rb_bg, pill_rect, border_radius=3)
                        pygame.draw.rect(surface, rb_bd, pill_rect, 1, border_radius=3)
                        ps = self.fonts.micro.render(rb_txt, True, rb_fg)
                        surface.blit(ps, (pill_rect.x + 6, pill_rect.y + 2))
                        right_reserve = pw + 12
                    elif kills > 0:
                        pill_txt = "Slain" if entry.is_unique_boss else f"Slain: {kills}"
                        pw = self.fonts.micro.size(pill_txt)[0] + 12
                        pill_rect = pygame.Rect(row_rect.right - pw - 6, row_rect.y + 5, pw, 17)
                        pygame.draw.rect(surface, (56, 16, 22), pill_rect, border_radius=3)
                        pygame.draw.rect(surface, BLOOD_BRIGHT, pill_rect, 1, border_radius=3)
                        ps = self.fonts.micro.render(pill_txt, True, (255, 198, 198))
                        surface.blit(ps, (pill_rect.x + 6, pill_rect.y + 2))
                        right_reserve = pw + 12
                    elif entry.is_boss:
                        btxt = "BOSS"
                        bw_p = self.fonts.micro.size(btxt)[0] + 10
                        brect = pygame.Rect(row_rect.right - bw_p - 6, row_rect.y + 5, bw_p, 17)
                        pygame.draw.rect(surface, (52, 18, 26), brect, border_radius=3)
                        pygame.draw.rect(surface, BORDER_GOLD, brect, 1, border_radius=3)
                        bs = self.fonts.micro.render(btxt, True, TEXT_GOLD)
                        surface.blit(bs, (brect.x + 5, brect.y + 2))
                        right_reserve = bw_p + 12
                    else:
                        stxt = "Seen"
                        sw_p = self.fonts.micro.size(stxt)[0] + 12
                        srect = pygame.Rect(row_rect.right - sw_p - 6, row_rect.y + 5, sw_p, 17)
                        pygame.draw.rect(surface, (28, 25, 34), srect, border_radius=3)
                        pygame.draw.rect(surface, BORDER_IRON, srect, 1, border_radius=3)
                        ss = self.fonts.micro.render(stxt, True, TEXT_MUTED)
                        surface.blit(ss, (srect.x + 6, srect.y + 2))
                        right_reserve = sw_p + 12

                    # Name + mini combat vitals (hidden as Sighting Recorded until first duel!)
                    max_name_w = max(60, row_rect.right - right_reserve - tx)
                    name_col = BLOOD_BRIGHT if (entry.is_boss and is_sel) else (TEXT_GOLD if is_sel else TEXT_BONE)
                    nm = self._trunc_ascii(self.fonts.small_bold, entry.display_name, max_name_w)
                    surface.blit(self.fonts.small_bold.render(nm, True, name_col), (tx, row_rect.y + 4))

                    if entry.id == "CrimsonGhost" and cg_stage == 1:
                        meta_txt = "Phantom  •  Sighting Recorded  (Stats ???)"
                    else:
                        meta_txt = f"Lv {entry.level}   HP {entry.hp_range.format()}   AC {entry.ac_range.format()}"
                    meta_col = TEXT_SOFT if is_sel else TEXT_MUTED
                    meta_trunc = self._trunc_ascii(self.fonts.micro, meta_txt, max(60, row_rect.right - 8 - tx))
                    surface.blit(self.fonts.micro.render(meta_trunc, True, meta_col), (tx, row_rect.y + 24))

                ry += step_h

        # Left page scrollbar track & brass thumb
        if self.bestiary_list_max_scroll > 0:
            sb_x = left_page.right - 10
            sb_track = pygame.Rect(sb_x, list_area.y, 5, list_area.height)
            pygame.draw.rect(surface, (28, 24, 34), sb_track, border_radius=3)
            thumb_h = max(24, int(sb_track.height * (vis_rows / max(1, len(filtered)))))
            ratio = self.bestiary_list_scroll / max(1, self.bestiary_list_max_scroll)
            thumb_y = sb_track.y + int((sb_track.height - thumb_h) * ratio)
            pygame.draw.rect(surface, BORDER_GOLD, pygame.Rect(sb_x, thumb_y, 5, thumb_h), border_radius=3)

        # Left page compact controls hint
        hint_surf = self.fonts.micro.render("Up/Down or Wheel: Browse  |  C: Cry  |  Esc: Close", True, TEXT_MUTED)
        surface.blit(hint_surf, (left_page.x + 10, left_page.bottom - 18))

        # ---- RIGHT PAGE: Specimen Plate, Full Stat Ranges, & Field Notes ----
        if selected is None:
            self.bestiary_lore_rect = pygame.Rect(0, 0, 0, 0)
            self.bestiary_lore_max_scroll = 0
            return

        sel_discovered = (selected.id in discovered_ids)
        rx = right_page.x + 16
        rw = right_page.width - 32
        cur_y = right_page.y + 14

        # Top Plate + Identity Block
        plate_size = 148 if right_page.height >= 480 else 120
        plate_rect = pygame.Rect(rx, cur_y, plate_size, plate_size)
        plate_border = (BLOOD_BRIGHT if selected.is_boss else BORDER_GOLD) if sel_discovered else BORDER_IRON
        draw_stone_panel(surface, plate_rect, bg=(12, 10, 16), border=plate_border, ornate=False)

        if sel_discovered:
            # Subtle torchlight / crimson aura behind specimen
            glow = pygame.Surface(plate_rect.size, pygame.SRCALPHA)
            g_col = (140, 26, 38) if selected.is_boss else ((94, 48, 160) if selected.quantum_energy else (112, 82, 42))
            for rad, alp in ((plate_size // 2 - 4, 24), (plate_size // 3, 38), (plate_size // 5, 48)):
                pygame.draw.circle(glow, (*g_col, alp), (plate_size // 2, plate_size // 2), max(6, rad))
            surface.blit(glow, plate_rect.topleft)

            big_spr = self.assets.get_monster_sprite(selected.id, size=144)
            self._blit_fitted_sprite(surface, big_spr, plate_rect, pad=8)
        else:
            # Shrouded misty shadow veil for undiscovered beast (ZERO artwork spoiler!)
            veil_p = pygame.Surface(plate_rect.size, pygame.SRCALPHA)
            for rad, alp in ((plate_size // 2 - 6, 30), (plate_size // 3, 46), (plate_size // 5, 58)):
                pygame.draw.circle(veil_p, (48, 40, 64, alp), (plate_size // 2, plate_size // 2), max(8, rad))
            surface.blit(veil_p, plate_rect.topleft)
            q_big = self.fonts.title.render("?", True, (132, 114, 82))
            surface.blit(q_big, (plate_rect.centerx - q_big.get_width() // 2, plate_rect.centery - q_big.get_height() // 2))

        # Identity column beside Specimen Plate
        ix = plate_rect.right + 16
        iw = max(160, right_page.right - 16 - ix)
        iy = cur_y

        if not sel_discovered:
            draw_text_shadow(surface, self.fonts.heading, "Unknown Denizen", TEXT_MUTED, (ix, iy))
            iy += self.fonts.heading.get_height() + 3
            rank_sub = f"Rank {selected.rank} of {len(all_entries)}   |   Undiscovered Specimen"
            surface.blit(self.fonts.small_bold.render(rank_sub, True, TEXT_SOFT), (ix, iy + 2))
            iy += 24
            surface.blit(self.fonts.small.render("Pursuit: ???", True, TEXT_MUTED), (ix, iy + 2))
            cry_y = max(iy + 28, plate_rect.bottom - 32)
            cry_btn = UIButton(
                pygame.Rect(ix, cry_y, min(230, iw), 30),
                "bestiary_play_cry",
                "Encounter to Unlock Cry",
                enabled=False,
                accent=BORDER_IRON,
            )
            self.buttons.append(cry_btn)
            draw_button(surface, cry_btn, self.fonts, mouse_pos)
        else:
            name_col = BLOOD_BRIGHT if selected.is_boss else TEXT_GOLD
            name_lines = wrap_text(selected.display_name, self.fonts.heading, iw)[:2]
            for nl in name_lines:
                draw_text_shadow(surface, self.fonts.heading, nl, name_col, (ix, iy))
                iy += self.fonts.heading.get_height() + 1

            is_cg = (selected.id == "CrimsonGhost")
            cg_stats_hidden = is_cg and (cg_stage == 1)

            # Row 1: Rank & Challenge Level on left, Slain / Crimson Ghost standing pill cleanly on right
            if is_cg:
                _, det_lbl, det_bg, det_bd, det_fg = _cg_standing(cg_stage)
                slain_w = max(116, self.fonts.small_bold.size(det_lbl)[0] + 18)
                slain_rect = pygame.Rect(right_page.right - 16 - slain_w, iy, slain_w, 22)
                pygame.draw.rect(surface, det_bg, slain_rect, border_radius=4)
                pygame.draw.rect(surface, det_bd, slain_rect, 1, border_radius=4)
                sl_surf = self.fonts.small_bold.render(det_lbl, True, det_fg)
                surface.blit(sl_surf, (slain_rect.centerx - sl_surf.get_width() // 2, slain_rect.y + 3))
            else:
                kills = int(slain_counts.get(selected.id, 0))
                slain_lbl = format_bestiary_slain_label(selected, kills)
                slain_w = max(78, self.fonts.small_bold.size(slain_lbl)[0] + 18)
                slain_rect = pygame.Rect(right_page.right - 16 - slain_w, iy, slain_w, 22)
                pygame.draw.rect(surface, (52, 16, 22) if kills > 0 else (24, 21, 30), slain_rect, border_radius=4)
                pygame.draw.rect(surface, BLOOD_BRIGHT if kills > 0 else BORDER_IRON, slain_rect, 1, border_radius=4)
                sl_surf = self.fonts.small_bold.render(slain_lbl, True, (255, 206, 206) if kills > 0 else TEXT_MUTED)
                surface.blit(sl_surf, (slain_rect.centerx - sl_surf.get_width() // 2, slain_rect.y + 3))

            rank_sub = self._trunc_ascii(
                self.fonts.small_bold,
                f"Rank {selected.rank} of {len(all_entries)}  |  Lv {selected.level}",
                max(100, iw - slain_w - 8),
            )
            surface.blit(self.fonts.small_bold.render(rank_sub, True, TEXT_BONE), (ix, iy + 3))
            iy += 24

            # Row 2: Full-width Pursuit Tier (never clipped by standing badge!)
            pursuit_txt = self._trunc_ascii(self.fonts.small, f"Pursuit: {selected.pursuit_tier}", max(120, iw))
            surface.blit(self.fonts.small.render(pursuit_txt, True, TEXT_SOFT), (ix, iy + 1))
            iy += 24

            # Trait badges (Boss Role, Undead, Wyrd Caster, Paralyze, Poison, Necrotic, Multi-Attack)
            if selected.traits:
                bx = ix
                by = iy
                for tr in selected.traits:
                    tl = tr.lower()
                    if "boss" in tl or "sovereign" in tl or "terror" in tl or "phantom" in tl:
                        bg_t, bd_t, fg_t = (58, 18, 24), BLOOD_BRIGHT, TEXT_GOLD
                    elif "wyrd" in tl:
                        bg_t, bd_t, fg_t = (34, 20, 56), QUANTUM_BRIGHT, QUANTUM_BRIGHT
                    elif "poison" in tl:
                        bg_t, bd_t, fg_t = (20, 42, 22), POISON_GREEN, POISON_GREEN
                    elif "necrotic" in tl or "undead" in tl:
                        bg_t, bd_t, fg_t = (38, 20, 48), NECRO_PURPLE, (226, 178, 246)
                    elif "paralyze" in tl:
                        bg_t, bd_t, fg_t = (54, 34, 14), BORDER_GOLD, TEXT_GOLD
                    else:
                        bg_t, bd_t, fg_t = (28, 25, 34), BORDER_IRON, TEXT_SOFT
                    tw_p = self.fonts.micro.size(tr)[0] + 12
                    if bx + tw_p > right_page.right - 16:
                        bx = ix
                        by += 21
                        if by > plate_rect.bottom - 38:
                            break
                    prect = pygame.Rect(bx, by, tw_p, 18)
                    pygame.draw.rect(surface, bg_t, prect, border_radius=3)
                    pygame.draw.rect(surface, bd_t, prect, 1, border_radius=3)
                    tsurf = self.fonts.micro.render(tr, True, fg_t)
                    surface.blit(tsurf, (prect.x + 6, prect.y + 2))
                    bx += tw_p + 5
                iy = by + 23

            # [C] Hear Encounter Cry button anchored cleanly near bottom of plate
            cry_y = max(iy, plate_rect.bottom - 32)
            cry_btn = UIButton(
                pygame.Rect(ix, cry_y, min(206, iw), 30),
                "bestiary_play_cry",
                "Hear Encounter Cry",
                hotkey="C",
                accent=QUANTUM_BRIGHT if selected.quantum_energy else BORDER_GOLD,
            )
            self.buttons.append(cry_btn)
            draw_button(surface, cry_btn, self.fonts, mouse_pos)

        cur_y = max(plate_rect.bottom, cry_btn.rect.bottom) + 10
        draw_divider(surface, rx, cur_y, rw, BORDER_IRON)
        cur_y += 9

        # ---- Stat Range Table (2 Crisp Rows of 6 Gothic Cells; all '?' while undiscovered or CG Stage 1) ----
        cell_gap = 6
        cell_w = (rw - cell_gap * 5) // 6
        cell_h = 39
        show_stats = sel_discovered and not (selected.id == "CrimsonGhost" and cg_stage == 1)

        if show_stats:
            row1_stats = [
                ("HP", selected.hp_range.format(), BLOOD_BRIGHT),
                ("AC", selected.ac_range.format(), TEXT_GOLD),
                ("HIT DICE", selected.hit_dice_str, TEXT_BONE),
                ("XP", str(selected.xp_award), EMERALD_OK),
                ("GOLD (GP)", selected.gold_range.format(), TEXT_GOLD),
                ("HIDE / ARM", selected.armor_name.title(), TEXT_SOFT),
            ]
            row2_stats = [
                ("STR", selected.str_range.format(), TEXT_BONE),
                ("DEX", selected.dex_range.format(), TEXT_BONE),
                ("CON", selected.con_range.format(), TEXT_BONE),
                ("INT", selected.int_range.format(), QUANTUM_BRIGHT if selected.quantum_energy else TEXT_BONE),
                ("WIS", selected.wis_range.format(), TEXT_BONE),
                ("CHA", selected.cha_range.format(), TEXT_BONE),
            ]
        else:
            row1_stats = [
                ("HP", "?", TEXT_MUTED),
                ("AC", "?", TEXT_MUTED),
                ("HIT DICE", "?", TEXT_MUTED),
                ("XP", "?", TEXT_MUTED),
                ("GOLD (GP)", "?", TEXT_MUTED),
                ("HIDE / ARM", "?", TEXT_MUTED),
            ]
            row2_stats = [
                ("STR", "?", TEXT_MUTED),
                ("DEX", "?", TEXT_MUTED),
                ("CON", "?", TEXT_MUTED),
                ("INT", "?", TEXT_MUTED),
                ("WIS", "?", TEXT_MUTED),
                ("CHA", "?", TEXT_MUTED),
            ]

        for row_items in (row1_stats, row2_stats):
            cx = rx
            for col_idx, (lbl, val, vcol) in enumerate(row_items):
                cw = (rx + rw - cx) if col_idx == 5 else cell_w
                crect = pygame.Rect(cx, cur_y, cw, cell_h)
                pygame.draw.rect(surface, PANEL_INNER, crect, border_radius=4)
                pygame.draw.rect(surface, (52, 46, 54), crect, 1, border_radius=4)
                lsurf = self.fonts.micro.render(lbl, True, TEXT_MUTED)
                surface.blit(lsurf, (crect.centerx - lsurf.get_width() // 2, crect.y + 4))
                vtxt = self._trunc_ascii(self.fonts.small_bold, val, cw - 8)
                vsurf = self.fonts.small_bold.render(vtxt, True, vcol)
                surface.blit(vsurf, (crect.centerx - vsurf.get_width() // 2, crect.y + 18))
                cx += cw + cell_gap
            cur_y += cell_h + 6

        # Defenses & Physical Body Archetype Strip (revealed only once encountered!)
        if show_stats:
            from sauengard.core.models import BODY_ARCHETYPE_WEAKNESS_HINT

            body_hint = BODY_ARCHETYPE_WEAKNESS_HINT.get(selected.body_archetype, "")
            body_line = f"Body: {selected.body_archetype_label}" + (f"  •  {body_hint}" if body_hint else "")
            bsurf = self.fonts.small_bold.render(
                self._trunc_ascii(self.fonts.small_bold, body_line, rw),
                True,
                (218, 194, 144),
            )
            surface.blit(bsurf, (rx, cur_y + 1))
            cur_y += 20

            def_parts: list[tuple[str, tuple[int, int, int]]] = []
            if selected.immunities:
                def_parts.append((f"Immune: {', '.join(selected.immunities)}", TEXT_GOLD))
            if selected.resistances:
                def_parts.append((f"Resist: {', '.join(selected.resistances)}", EMERALD_OK))
            if selected.vulnerabilities:
                def_parts.append((f"Vulnerable: {', '.join(selected.vulnerabilities)}", BLOOD_BRIGHT))
            if def_parts:
                dx = rx
                for dtxt, dcol in def_parts:
                    avail_d = max(80, rx + rw - dx)
                    dsurf = self.fonts.small_bold.render(self._trunc_ascii(self.fonts.small_bold, dtxt, avail_d), True, dcol)
                    surface.blit(dsurf, (dx, cur_y + 1))
                    dx += dsurf.get_width() + 18
                    if dx > rx + rw - 60:
                        break
                cur_y += 21

        cur_y += 3
        # ---- Scrollable Bestiary Field Notes Pane (Habitat, Ecology, Tactics — sealed until encountered!) ----
        lore_box = pygame.Rect(rx, cur_y, rw, max(92, right_page.bottom - 12 - cur_y))
        self.bestiary_lore_rect = lore_box
        pygame.draw.rect(surface, PANEL_INNER, lore_box, border_radius=5)
        pygame.draw.rect(surface, BORDER_IRON, lore_box, 1, border_radius=5)

        text_w = lore_box.width - 28
        lore_lines: list[tuple[str, tuple[int, int, int], bool]] = []

        def _add_section(heading: str, body: str, head_col: tuple[int, int, int], body_col: tuple[int, int, int]) -> None:
            if not body:
                return
            if lore_lines:
                lore_lines.append(("", TEXT_SOFT, False))
            lore_lines.append((heading, head_col, True))
            for line in wrap_text(body, self.fonts.small, text_w):
                lore_lines.append((line, body_col, False))

        if not sel_discovered:
            _add_section(
                "SEALED BESTIARY PAGE",
                (
                    "This creature has not yet been encountered in the depths beneath Fieldenberg. "
                    "Meet this foe in the dungeon to unveil its likeness, encounter cry, vital stat ranges, "
                    "defenses, ecology, and combat tactics in your Bestiary."
                ),
                TEXT_GOLD,
                TEXT_SOFT,
            )
        else:
            if selected.habitat:
                lore_lines.append((f"HABITAT:  {selected.habitat}", TEXT_GOLD, True))
            if len(selected.armor_name) > 13:
                lore_lines.append((f"DEFENSE:  {selected.armor_name.title()}", TEXT_SOFT, False))
            _add_section("ECOLOGY & LORE", selected.ecology, QUANTUM_BRIGHT, TEXT_BONE)
            _add_section("COMBAT & TACTICS", selected.tactics, BLOOD_BRIGHT, TEXT_SOFT)
            if selected.id == "CrimsonGhost":
                if cg_stage >= 3:
                    _add_section(
                        "CHRONICLER'S POSTSCRIPT — BEYOND DEATH",
                        (
                            "Never slain, nor ever truly endangered. Driven to a tenth of his strength in the Shattered Depths, "
                            "The Crimson Ghost snapped his gloved fingers and surged effortlessly back to 100% full might — "
                            "proving he could have ended the duel at any heartbeat. Instead, he bowed in genuine respect, "
                            "gifted the passive Cyclotrode Shard, and vanished. By dawn, his grinning skull stood chiseled deep "
                            "into Fieldenberg's Memorial Cairn, unclaimed by any living mason."
                        ),
                        (255, 214, 154),
                        TEXT_BONE,
                    )
                elif cg_stage == 2:
                    _add_section(
                        "CHRONICLER'S POSTSCRIPT — UNCONQUERED",
                        (
                            "Fought once in the Shattered Depths and driven to a tenth of his vitality, yet he neither bled nor fell — "
                            "chuckling softly before dissolving into red static and inviting a rematch deeper in the abyss."
                        ),
                        BLOOD_BRIGHT,
                        TEXT_BONE,
                    )
                elif cg_stage == 1:
                    _add_section(
                        "CHRONICLER'S POSTSCRIPT — PHANTOM SIGHTING",
                        (
                            "Sighted raising a brass lantern in the lower vaults before dematerializing in blinding crimson static "
                            "without trading a single blow. His true combat metrics remain unmeasured."
                        ),
                        TEXT_GOLD,
                        TEXT_BONE,
                    )

        line_h = self.fonts.small.get_height() + 4
        vis_lore = max(1, (lore_box.height - 16) // line_h)
        self.bestiary_lore_max_scroll = max(0, len(lore_lines) - vis_lore)
        self.bestiary_lore_scroll = max(0, min(self.bestiary_lore_max_scroll, self.bestiary_lore_scroll))

        prev_clip = surface.get_clip()
        surface.set_clip(lore_box.inflate(-6, -6))
        ly = lore_box.y + 8
        for ltxt, lcol, is_hdr in lore_lines[self.bestiary_lore_scroll : self.bestiary_lore_scroll + vis_lore + 1]:
            if ltxt:
                fnt = self.fonts.small_bold if is_hdr else self.fonts.small
                surface.blit(fnt.render(ltxt, True, lcol), (lore_box.x + 12, ly))
            ly += line_h
        surface.set_clip(prev_clip)

        # Lore pane scrollbar if scrollable
        if self.bestiary_lore_max_scroll > 0:
            lsb_x = lore_box.right - 9
            lsb_track = pygame.Rect(lsb_x, lore_box.y + 8, 4, lore_box.height - 16)
            pygame.draw.rect(surface, (28, 24, 34), lsb_track, border_radius=2)
            lthumb_h = max(20, int(lsb_track.height * (vis_lore / max(1, len(lore_lines)))))
            lratio = self.bestiary_lore_scroll / max(1, self.bestiary_lore_max_scroll)
            lthumb_y = lsb_track.y + int((lsb_track.height - lthumb_h) * lratio)
            pygame.draw.rect(surface, BORDER_GOLD, pygame.Rect(lsb_x, lthumb_y, 4, lthumb_h), border_radius=2)

    # -----------------------------------------------------------------------
    # 10. Split Main Quest & Village Bounty Journal Overlay (Anchored in Viewport)
    # -----------------------------------------------------------------------

    def draw_quest_journal(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        engine: GameEngine,
        mouse_pos: tuple[int, int],
    ) -> None:
        """Render the clean two-section Main Quest & Village Bounty progress overlay inside `viewport`."""
        self.buttons.clear()
        p = engine.player
        if p is None:
            return

        dim = pygame.Surface(viewport.size, pygame.SRCALPHA)
        dim.fill((0, 0, 0, 155))
        surface.blit(dim, viewport.topleft)

        box_w = min(680, viewport.width - 44)
        box_h = min(560, viewport.height - 34)
        box = pygame.Rect(
            viewport.x + (viewport.width - box_w) // 2,
            viewport.y + (viewport.height - box_h) // 2,
            box_w,
            box_h,
        )
        draw_ornate_medieval_frame(
            surface,
            box,
            bg=(15, 13, 20),
            alpha=246,
            border_gold=BORDER_GOLD,
            rim=22,
            show_crest=True,
        )

        # Header
        draw_text_shadow(surface, self.fonts.heading, "OATH & WRITS", TEXT_GOLD, (box.x + 24, box.y + 18))
        draw_divider(surface, box.x + 22, box.y + 52, box.width - 44, BORDER_GOLD)

        ix = box.x + 22
        iw = box.width - 44
        y = box.y + 64

        # --- SECTION 1: MAIN OATH ---
        mq = engine.main_quest_summary()
        mq_hdr_rect = pygame.Rect(ix, y, iw, 24)
        draw_text_shadow(surface, self.fonts.small_bold, f"MAIN OATH  •  {mq['title']}", TEXT_GOLD, (ix + 4, y))
        depth_lbl = self.fonts.small.render(f"Depth {mq['depth']} / {mq.get('final_depth', 20)}", True, TEXT_MUTED)
        surface.blit(depth_lbl, (ix + iw - depth_lbl.get_width() - 4, y + 1))
        y = mq_hdr_rect.bottom + 4

        obj_lines = wrap_text(str(mq["objective"]), self.fonts.body, iw - 24)[:2]
        clues = list(mq.get("clues", []))
        mq_card_h = 16 + len(obj_lines) * 21 + 8 + len(clues) * 20 + 8
        mq_card = pygame.Rect(ix, y, iw, mq_card_h)
        pygame.draw.rect(surface, (22, 19, 29), mq_card, border_radius=6)
        pygame.draw.rect(surface, (92, 76, 118), mq_card, 1, border_radius=6)

        cy = mq_card.y + 10
        for ln in obj_lines:
            surface.blit(self.fonts.body.render(ln, True, TEXT_BONE), (mq_card.x + 12, cy))
            cy += 21
        cy += 6
        for found, found_txt, hidden_txt in clues:
            col = EMERALD_OK if found else TEXT_MUTED
            txt = found_txt if found else hidden_txt
            chk_r = pygame.Rect(mq_card.x + 14, cy + 3, 12, 12)
            pygame.draw.rect(surface, (16, 26, 20) if found else (18, 16, 24), chk_r, border_radius=2)
            pygame.draw.rect(surface, EMERALD_OK if found else BORDER_IRON, chk_r, 1, border_radius=2)
            if found:
                pygame.draw.lines(
                    surface,
                    EMERALD_OK,
                    False,
                    [(chk_r.x + 2, chk_r.y + 6), (chk_r.x + 5, chk_r.y + 9), (chk_r.x + 10, chk_r.y + 3)],
                    2,
                )
            row_lines = wrap_text(txt, self.fonts.small, iw - 44)[:1]
            surface.blit(self.fonts.small.render(row_lines[0], True, col), (chk_r.right + 8, cy))
            cy += 20

        y = mq_card.bottom + 14

        # --- SECTION 2: ACTIVE VILLAGE HUNT-WRIT ---
        ab = p.active_bounty if isinstance(p.active_bounty, dict) else None
        done_cnt = len(p.completed_bounties)
        draw_text_shadow(surface, self.fonts.small_bold, "VILLAGE HUNT-WRIT", TEXT_GOLD, (ix + 4, y))
        comp_lbl = self.fonts.small.render(f"Completed: {done_cnt}", True, TEXT_MUTED)
        surface.blit(comp_lbl, (ix + iw - comp_lbl.get_width() - 4, y + 1))
        y += 26

        footer_h = 54
        b_card_h = max(130, box.bottom - footer_h - y - 10)
        b_card = pygame.Rect(ix, y, iw, b_card_h)
        pygame.draw.rect(surface, (22, 19, 27), b_card, border_radius=6)

        if ab is not None:
            prog = int(ab.get("progress", 0))
            cnt = max(1, int(ab.get("count", 1)))
            is_done = prog >= cnt
            rgp = int(ab.get("reward_gp", 0))
            rxp = int(ab.get("reward_xp", 0))
            min_d, max_d = engine._bounty_depth_bounds(ab)
            in_band = (not p.in_town) and (min_d <= p.dungeon_level <= max_d)
            is_unique = (ab.get("kind") == "unique_hunt")

            pygame.draw.rect(surface, EMERALD_OK if is_done else BORDER_GOLD, b_card, 1, border_radius=6)
            by = b_card.y + 12

            title_str = str(ab.get("unique_name") or ab.get("title") or "Village Hunt-Writ")
            draw_text_shadow(surface, self.fonts.body_bold, title_str, EMERALD_OK if is_done else TEXT_GOLD, (b_card.x + 14, by))
            issuer_s = self.fonts.small.render(f"Posted by {ab.get('issuer', 'Fieldenberg Watch')}", True, TEXT_MUTED)
            surface.blit(issuer_s, (b_card.right - issuer_s.get_width() - 14, by + 2))
            by += 25

            desc = str(ab.get("description", "")).strip()
            if desc:
                for dln in wrap_text(f"\"{desc}\"", self.fonts.small, iw - 28)[:2]:
                    surface.blit(self.fonts.small.render(dln, True, TEXT_SOFT), (b_card.x + 14, by))
                    by += 18
                by += 6

            if is_unique:
                rank_lbl = str(ab.get("rank_label") or "Elite")
                species = str(ab.get("species_name") or "Monster")
                proof = str(ab.get("proof_name") or f"{title_str}'s Trophy")
                tgt_txt = f"Quarry:  {rank_lbl} {species}   •   Proof: {proof}"
            else:
                tgt_txt = f"Targets:  {ab.get('target_label', 'Dungeon Foes')}"
            for tln in wrap_text(tgt_txt, self.fonts.small_bold, iw - 28)[:2]:
                surface.blit(self.fonts.small_bold.render(tln, True, TEXT_BONE), (b_card.x + 14, by))
                by += 19

            if is_unique:
                band_status = (
                    "Quarry slain!"
                    if is_done
                    else (
                        "Prowling this floor"
                        if in_band
                        else (f"Descend to Level {min_d}" if p.in_town or p.dungeon_level < min_d else f"Return to Level {min_d}")
                    )
                )
                band_col = EMERALD_OK if (in_band or is_done) else TEXT_GOLD
                band_txt = f"Location:  Dungeon Level {min_d}   •   {band_status}"
            else:
                band_status = "In hunting grounds" if in_band else (
                    f"Descend to Depths {min_d}–{max_d}" if p.in_town or p.dungeon_level < min_d else f"Return to Depths {min_d}–{max_d}"
                )
                band_col = EMERALD_OK if (in_band or is_done) else TEXT_GOLD
                band_txt = f"Hunting Grounds:  Depths {min_d} – {max_d}   •   {band_status}"
            surface.blit(self.fonts.small.render(band_txt, True, band_col), (b_card.x + 14, by))
            by += 22

            # Crisp visual progress / proof status bar
            bar_r = pygame.Rect(b_card.x + 14, by, iw - 28, 22)
            pygame.draw.rect(surface, (14, 12, 18), bar_r, border_radius=4)
            fill_frac = max(0.0, min(1.0, prog / float(cnt)))
            if fill_frac > 0.0:
                fill_w = max(6, int(round((bar_r.width - 2) * fill_frac)))
                fill_col = (44, 146, 86) if is_done else (154, 118, 52)
                pygame.draw.rect(surface, fill_col, (bar_r.x + 1, bar_r.y + 1, fill_w, bar_r.height - 2), border_radius=3)
            pygame.draw.rect(surface, EMERALD_OK if is_done else BORDER_IRON, bar_r, 1, border_radius=4)
            if is_unique:
                proof_lbl = str(ab.get("proof_name") or "Proof")
                prog_txt = (
                    f"PROOF SECURED ({proof_lbl}) — Return to Fieldenberg!"
                    if is_done
                    else f"HUNT ACTIVE — Slay {title_str} on Level {min_d}"
                )
            else:
                prog_txt = (
                    f"COMPLETE ({prog} / {cnt}) — Return to Fieldenberg's Notice Board!"
                    if is_done
                    else f"Progress:  {prog} / {cnt} slain"
                )
            pt_s = self.fonts.small_bold.render(prog_txt, True, (248, 245, 232))
            surface.blit(pt_s, (bar_r.centerx - pt_s.get_width() // 2, bar_r.y + 3))
            by = bar_r.bottom + 9

            hoard_txt = "   •   Hoarded Chest Rumored" if ab.get("bonus_chest") else ""
            rew_s = self.fonts.small_bold.render(f"Reward:  +{rgp} GP   •   +{rxp} XP{hoard_txt}", True, TEXT_GOLD)
            surface.blit(rew_s, (b_card.x + 14, by))
        else:
            pygame.draw.rect(surface, BORDER_IRON, b_card, 1, border_radius=6)
            empty_lines = wrap_text(
                "No active village hunt-writ.\n\n"
                "Visit the Notice Board & Memorial Cairn in Fieldenberg to inspect posted writs, "
                "view target creatures and hunting depths, and claim Gold & XP rewards.",
                self.fonts.body,
                iw - 32,
            )
            ey = b_card.y + 18
            for eln in empty_lines:
                surface.blit(self.fonts.body.render(eln, True, TEXT_SOFT), (b_card.x + 16, ey))
                ey += 22

        # Footer action buttons (focus defaults safely to Close so Enter never accidentally abandons a writ!)
        btn_y = box.bottom - 48
        footer_btns: list[UIButton] = []
        if ab is not None and int(ab.get("progress", 0)) < max(1, int(ab.get("count", 1))):
            ab_btn = UIButton(
                pygame.Rect(ix, btn_y, 198, 34),
                "abandon_bounty",
                "Abandon Writ",
                accent=BLOOD_RED,
            )
            footer_btns.append(ab_btn)

        close_w = 156
        close_btn = UIButton(
            pygame.Rect(ix + iw - close_w, btn_y, close_w, 34),
            "close_quest_log",
            "Close",
            hotkey="J / Esc",
            accent=BORDER_GOLD,
        )
        footer_btns.append(close_btn)

        if not (0 <= self.quest_focus_idx < len(footer_btns)):
            self.quest_focus_idx = len(footer_btns) - 1  # Default to Close
        for f_idx, fbtn in enumerate(footer_btns):
            self.buttons.append(fbtn)
            draw_button(surface, fbtn, self.fonts, mouse_pos, focused=(self.quest_focus_idx == f_idx))

    def step_quest_focus(self, delta: int) -> None:
        """Cycle focus across Quest Journal footer buttons (Abandon Contract / Close)."""
        from sauengard.gfx.focus import step_focus_index

        if not self.buttons:
            self.quest_focus_idx = -1
            return
        self.quest_focus_idx = step_focus_index(self.quest_focus_idx, len(self.buttons), delta)

    def focused_quest_action(self) -> str | None:
        """Return the focused Quest Journal button action_id (defaults to Close)."""
        if 0 <= self.quest_focus_idx < len(self.buttons):
            return self.buttons[self.quest_focus_idx].action_id
        return "close_quest_log"

    def cycle_bestiary_filter(self, engine: GameEngine, delta: int) -> None:
        """Cycle Bestiary category filter tabs via Tab/Shift+Tab, Left/Right, or LB/RB."""
        order = ["all", "lv1_4", "lv5_9", "lv10_14", "lv15_20", "bosses"]
        if engine.player is not None:
            order.extend(["discovered", "slain"])
        cur = order.index(self.bestiary_filter) if self.bestiary_filter in order else 0
        nxt = order[(cur + delta) % len(order)]
        self.set_bestiary_filter(nxt, engine)



