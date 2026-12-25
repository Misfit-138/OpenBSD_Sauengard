"""Main 60 FPS pygame-ce application loop for Sauengard.

Wiring highlights:
- Global instant mute (`M` key or top-right button) works in EVERY mode
  (title, cutscenes, town, exploration, combat, prompts, grimoire), except
  while typing a hero name on the title screen.
- Exploration supports BOTH WASD / Arrow keys AND Left-Click 4-way cardinal A*
  pathfinding with smooth tile interpolation. Any encounter, prompt, cutscene,
  or death immediately cancels the remaining A* path and locks exploration.
- Combat is 100% turn-based through `GameEngine`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.core.engine import GameEngine
from sauengard.core.events import AudioEvent, CombatFxEvent, GameMode, StepResult
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.audio import AudioManager
from sauengard.gfx.hud import GameHUD
from sauengard.gfx.modals import ModalRenderer
from sauengard.gfx.renderer import DungeonRenderer


class SauengardApp:
    """Cross-platform pygame-ce graphical frontend driving `GameEngine`."""

    def __init__(
        self,
        *,
        width: int = 1280,
        height: int = 760,
        engine: GameEngine | None = None,
    ) -> None:
        pygame.init()
        pygame.display.set_caption("SAUENGARD — Depths of Quantum Wyrdness")
        self.screen = pygame.display.set_mode((width, height), pygame.RESIZABLE)
        self.clock = pygame.time.Clock()

        self.data = load_game_data()
        self.engine = engine or GameEngine(data=self.data)
        self.assets = AssetManager(self.data)
        self.audio = AudioManager(self.data)
        self.fonts = None  # Initialized after pygame.font.init()

        from sauengard.gfx.ui_theme import FontSet
        self.fonts = FontSet()
        self.renderer = DungeonRenderer(self.assets)
        self.hud = GameHUD(self.fonts, self.assets)
        self.modals = ModalRenderer(self.fonts, self.assets)

        # Navigation, window, & animation state
        self.running: bool = True
        self.fullscreen: bool = False
        self.windowed_size: tuple[int, int] = (width, height)
        self.show_automap: bool = True
        self.path_queue: list[tuple[int, int]] = []
        self.step_cooldown: float = 0.0
        self.viewport: pygame.Rect = pygame.Rect(420, 44, width - 420, height - 110)
        self.floating_fx: list[dict[str, Any]] = []
        self._delayed_audio: list[list[Any]] = []  # [remaining_sec, AudioEvent] for crisp turn-based SFX pacing

    def toggle_fullscreen(self) -> None:
        """Toggle seamlessly between Fullscreen and Resizable Windowed mode (F11 / Alt+Enter)."""
        if not self.fullscreen:
            cur_w, cur_h = self.screen.get_size()
            if cur_w >= 640 and cur_h >= 480:
                self.windowed_size = (cur_w, cur_h)
            try:
                surf = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
                if surf.get_width() < 640 or surf.get_height() < 480:
                    surf = pygame.display.set_mode(self.windowed_size, pygame.FULLSCREEN)
                self.screen = surf
            except pygame.error:
                self.screen = pygame.display.set_mode(self.windowed_size, pygame.FULLSCREEN)
            self.fullscreen = True
        else:
            self.screen = pygame.display.set_mode(self.windowed_size, pygame.RESIZABLE)
            self.fullscreen = False

    def _can_save_now(self) -> bool:
        """Return True when saving to JSON is safe (alive, outside combat and death saves)."""
        in_death_save = (
            self.engine.mode == GameMode.PROMPT
            and self.engine.current_prompt is not None
            and self.engine.current_prompt.kind == "death_save"
        )
        return (
            self.engine.player is not None
            and self.engine.player.hit_points > 0
            and self.engine.mode != GameMode.COMBAT
            and not in_death_save
        )

    def _return_to_title(self, *, save_first: bool = False) -> None:
        """Optionally save progress, stop active audio, and reset cleanly back to the Title Screen."""
        if save_first and self._can_save_now():
            self.engine.save_current_game()
        self.audio.stop_voice()
        self.audio.stop_music()
        self._delayed_audio.clear()
        self.engine.mode = GameMode.TITLE
        self.engine.player = None
        self.engine.floor = None
        self.engine.active_monster = None
        self.engine.active_guardian_pos = None
        self.engine.last_combat_tile = None
        self.engine.current_prompt = None
        self.engine.current_cutscene = None
        self.engine.current_location_note = ""
        self.engine.pursuer = None
        self.path_queue.clear()
        self.floating_fx.clear()
        self.hud.reset_log_scroll()
        self.modals.grimoire_open = False
        self.modals.system_menu_open = False
        self.modals.reset_char_create(self.data.rules["starting_stats"]["pool"])

    def _consume_result(self, res: StepResult) -> None:
        """Process audio cues, floating combat VFX, and path cancellations from a StepResult."""
        fx_index = 0
        sfx_index = 0
        p_tile = (self.engine.player.x, self.engine.player.y) if self.engine.player else (0, 0)
        m_tile = self.engine.last_combat_tile or p_tile
        for ev in res.events:
            if isinstance(ev, AudioEvent):
                if ev.channel == "sfx" and sfx_index > 0:
                    # Stagger subsequent combat SFX (e.g. enemy counterattack / victory stinger) cleanly
                    self._delayed_audio.append([0.38 * sfx_index, ev])
                else:
                    self.audio.handle_event(ev)
                if ev.channel == "sfx":
                    sfx_index += 1
            elif isinstance(ev, CombatFxEvent):
                # Snapshot exact world tile NOW so even a killing blow (after active_monster clears)
                # floats up from the slain monster's actual tile rather than the player!
                tile = p_tile if ev.target == "player" else m_tile
                self.floating_fx.append(
                    {
                        "target": ev.target,
                        "tile": tile,
                        "label": ev.label or str(ev.amount),
                        "color": ev.color,
                        "age": -0.35 * fx_index,
                        "ttl": 1.15,
                    }
                )
                fx_index += 1

        # Entering combat, prompt, cutscene, town, or death immediately halts queued A* walking!
        if res.mode != GameMode.EXPLORING:
            self.path_queue.clear()
        if res.mode == GameMode.CUTSCENE:
            self.modals.cutscene_id_active = ""
            self.modals.cutscene_scroll = 0
            self.modals.cutscene_reached_bottom = False
        # Crawl new Chronicle lines smoothly upward into view
        self.hud.notify_log_activity()

    def update(self, dt: float) -> None:
        """Advance smooth interpolation, eerie Chronicle crawl, queued A* walking, staggered SFX, and VFX."""
        self.renderer.update(self.engine, dt)
        self.hud.update(dt)

        # Fire staggered turn-based combat SFX cleanly in sequence
        if self._delayed_audio:
            remaining: list[list[Any]] = []
            for item in self._delayed_audio:
                item[0] -= dt
                if item[0] <= 0.0:
                    self.audio.handle_event(item[1])
                else:
                    remaining.append(item)
            self._delayed_audio = remaining

        # Update floating damage/heal numbers
        if self.floating_fx:
            for fx in self.floating_fx:
                fx["age"] += dt
            self.floating_fx = [fx for fx in self.floating_fx if fx["age"] < fx["ttl"]]

        # Step through queued 4-way A* path smoothly when exploring
        if self.step_cooldown > 0.0:
            self.step_cooldown = max(0.0, self.step_cooldown - dt)

        if (
            self.engine.mode == GameMode.EXPLORING
            and not self.modals.grimoire_open
            and not self.modals.system_menu_open
            and self.path_queue
            and self.step_cooldown <= 0.0
        ):
            nx, ny = self.path_queue.pop(0)
            res = self.engine.step_to_tile(nx, ny)
            self._consume_result(res)
            self.step_cooldown = 0.13

    def render_frame(self) -> None:
        """Render one complete frame for the current engine mode."""
        w, h = self.screen.get_size()
        mouse_pos = pygame.mouse.get_pos()

        if self.engine.mode == GameMode.TITLE:
            self.modals.draw_title_screen(
                self.screen,
                self.engine,
                muted=self.audio.muted,
                fullscreen=self.fullscreen,
                mouse_pos=mouse_pos,
            )
            pygame.display.flip()
            return

        if self.engine.mode == GameMode.CUTSCENE and self.engine.current_cutscene is not None:
            self.modals.draw_cutscene(self.screen, self.engine.current_cutscene, mouse_pos)
            pygame.display.flip()
            return

        if self.engine.mode in (GameMode.GAME_OVER, GameMode.VICTORY):
            self._draw_end_screen(mouse_pos)
            pygame.display.flip()
            return

        # Standard HUD layout (Town, Exploring, Combat, Prompt)
        self.viewport = self.hud.draw(
            self.screen,
            w,
            h,
            self.engine,
            muted=self.audio.muted,
            show_automap=self.show_automap,
            fullscreen=self.fullscreen,
            menu_open=self.modals.system_menu_open,
            mouse_pos=mouse_pos,
        )

        if self.engine.mode == GameMode.TOWN or (self.engine.player and self.engine.player.in_town and self.engine.mode == GameMode.PROMPT):
            self.modals.draw_town_hub(self.screen, self.viewport, self.engine, mouse_pos)
        else:
            hover_tile = self.renderer.screen_to_tile(self.viewport, mouse_pos)
            self.renderer.draw(
                self.screen,
                self.viewport,
                self.engine,
                path_queue=self.path_queue,
                hover_tile=hover_tile,
                show_automap=self.show_automap,
                floating_fx=self.floating_fx,
            )
            self.hud.draw_location_banner(self.screen, self.viewport, self.engine)

        # Gameplay overlays anchor cleanly inside self.viewport so the right-hand Hero Sheet & Chronicle Log stay visible!
        if self.modals.system_menu_open:
            self.modals.draw_system_menu(
                self.screen,
                self.viewport,
                self.engine,
                fullscreen=self.fullscreen,
                mouse_pos=mouse_pos,
                music_volume=self.audio.music_volume,
                sfx_volume=self.audio.sfx_volume,
                muted=self.audio.muted,
            )
        elif self.modals.grimoire_open:
            self.modals.draw_grimoire(self.screen, self.viewport, self.engine, mouse_pos)
        elif self.engine.mode == GameMode.PROMPT and self.engine.current_prompt is not None:
            self.modals.draw_prompt(self.screen, self.viewport, self.engine.current_prompt, mouse_pos)

        pygame.display.flip()

    def _draw_end_screen(self, mouse_pos: tuple[int, int]) -> None:
        from sauengard.gfx.ui_theme import BLOOD_BRIGHT, BORDER_GOLD, TEXT_BONE, TEXT_GOLD, UIButton, draw_button, draw_stone_panel

        w, h = self.screen.get_size()
        self.screen.fill((8, 7, 10))
        self.modals.buttons.clear()
        box = pygame.Rect((w - 520) // 2, (h - 320) // 2, 520, 320)
        is_vic = (self.engine.mode == GameMode.VICTORY)
        draw_stone_panel(self.screen, box, bg=(18, 15, 22), border=BORDER_GOLD if is_vic else BLOOD_BRIGHT)
        title_txt = "VICTORY OVER SAUENGARD!" if is_vic else "YOU HAVE PERISHED"
        t_surf = self.fonts.title.render(title_txt, True, TEXT_GOLD if is_vic else BLOOD_BRIGHT)
        self.screen.blit(t_surf, (box.centerx - t_surf.get_width() // 2, box.y + 34))

        p = self.engine.player
        if p is not None:
            stat_txt = f"{p.name} — Level {p.level} | Depth {p.dungeon_level} | Foes Slain: {p.vanquished_foes}"
            s_surf = self.fonts.body.render(stat_txt, True, TEXT_BONE)
            self.screen.blit(s_surf, (box.centerx - s_surf.get_width() // 2, box.y + 104))

        b1 = UIButton(pygame.Rect(box.centerx - 135, box.y + 170, 270, 42), "return_title", "Return to Title", hotkey="R", accent=BORDER_GOLD)
        b2 = UIButton(pygame.Rect(box.centerx - 135, box.y + 226, 270, 42), "quit_app", "Quit Sauengard", hotkey="Q", accent=BLOOD_BRIGHT)
        self.modals.buttons.extend([b1, b2])
        draw_button(self.screen, b1, self.fonts, mouse_pos)
        draw_button(self.screen, b2, self.fonts, mouse_pos)

    # -----------------------------------------------------------------------
    # Input Handling (Global Mute, Fullscreen, System Menu, & Click-to-Move A*)
    # -----------------------------------------------------------------------

    def handle_event(self, ev: pygame.event.Event) -> None:
        if ev.type == pygame.QUIT:
            self.running = False
            return

        if ev.type == pygame.VIDEORESIZE and not self.fullscreen:
            self.windowed_size = (max(800, ev.w), max(600, ev.h))
            return

        if ev.type == pygame.MOUSEWHEEL:
            mouse_pos = pygame.mouse.get_pos()
            if self.engine.mode == GameMode.CUTSCENE:
                self._scroll_cutscene(-ev.y * 2)
            elif self.hud.log_rect.collidepoint(mouse_pos):
                self.hud.scroll_log(ev.y * 3)
            return

        if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            self._handle_left_click(ev.pos)
            return

        if ev.type == pygame.MOUSEMOTION:
            dragging = getattr(self.modals, "dragging_slider", None)
            if dragging and self.modals.system_menu_open:
                val = self.modals.slider_value_for_x(dragging, ev.pos[0])
                if dragging == "music":
                    self.audio.set_music_volume(val, persist=False)
                elif dragging == "sfx":
                    self.audio.set_sfx_volume(val, persist=False)
            return

        if ev.type == pygame.MOUSEBUTTONUP and ev.button == 1:
            dragging = getattr(self.modals, "dragging_slider", None)
            if dragging:
                self.modals.dragging_slider = None
                if dragging == "music":
                    self.audio.set_music_volume(self.audio.music_volume, persist=True)
                elif dragging == "sfx":
                    self.audio.set_sfx_volume(self.audio.sfx_volume, persist=True)
                    # Crisp audible feedback so the player immediately hears their chosen SFX level
                    self.audio.play_sfx("sword_hit")
            return

        if ev.type == pygame.KEYDOWN:
            self._handle_key(ev)

    def _scroll_cutscene(self, delta_lines: int) -> None:
        """Scroll active cutscene cleanly within [0, max_scroll] and unlock Continue at bottom."""
        new_scroll = max(0, min(self.modals.cutscene_max_scroll, self.modals.cutscene_scroll + delta_lines))
        self.modals.cutscene_scroll = new_scroll
        if new_scroll >= self.modals.cutscene_max_scroll:
            self.modals.cutscene_reached_bottom = True

    def _handle_left_click(self, pos: tuple[int, int]) -> None:
        # 0. Check ESC Expedition Menu Music / SFX volume sliders first
        if self.modals.system_menu_open:
            hit = self.modals.slider_at(pos)
            if hit is not None:
                sname, sval = hit
                self.modals.dragging_slider = sname
                if sname == "music":
                    self.audio.set_music_volume(sval, persist=False)
                else:
                    self.audio.set_sfx_volume(sval, persist=False)
                return

        # 1. Check active modal/title/cutscene/town/system-menu buttons first
        m_btn = self.modals.button_at(pos)
        if m_btn is not None:
            self._dispatch_button(m_btn.action_id)
            return

        # 2. Always allow clicking top-bar global utility buttons (Mute, Fullscreen, Menu) even when a modal/prompt is open
        if self.engine.mode not in (GameMode.TITLE, GameMode.CUTSCENE, GameMode.GAME_OVER, GameMode.VICTORY):
            for btn in self.hud.buttons:
                if btn.action_id in ("toggle_mute", "toggle_fullscreen", "toggle_system_menu") and btn.rect.collidepoint(pos):
                    self._dispatch_button(btn.action_id)
                    return

        # Block clicks underneath the Expedition Menu when it is open
        if self.modals.system_menu_open:
            return

        # 3. Check remaining HUD buttons (automap & bottom action bar)
        if (
            self.engine.mode not in (GameMode.TITLE, GameMode.CUTSCENE, GameMode.GAME_OVER, GameMode.VICTORY)
            and not self.modals.grimoire_open
            and self.engine.mode != GameMode.PROMPT
        ):
            h_btn = self.hud.button_at(pos)
            if h_btn is not None:
                self._dispatch_button(h_btn.action_id)
                return

        # 4. Left-click inside dungeon viewport -> 4-way cardinal A* Click-to-Move!
        if self.engine.mode == GameMode.EXPLORING and not self.modals.grimoire_open:
            tile = self.renderer.screen_to_tile(self.viewport, pos)
            if tile is not None:
                path = self.engine.compute_path_to(tile)
                if path:
                    self.path_queue = path

    def _dispatch_button(self, action_id: str) -> None:
        if action_id == "toggle_mute":
            self.audio.toggle_mute()
        elif action_id == "toggle_fullscreen":
            self.toggle_fullscreen()
        elif action_id == "toggle_system_menu":
            self.modals.system_menu_open = not self.modals.system_menu_open
            if self.modals.system_menu_open:
                self.path_queue.clear()
        elif action_id == "close_system_menu":
            self.modals.system_menu_open = False
        elif action_id == "toggle_map":
            self.show_automap = not self.show_automap
        elif action_id == "quit_app":
            self.running = False
        elif action_id == "menu_save_quit":
            if self._can_save_now():
                self.engine.save_current_game()
            self.running = False
        elif action_id == "menu_save_title":
            self._return_to_title(save_first=True)
        elif action_id == "return_title":
            self._return_to_title(save_first=False)
        elif action_id == "toggle_custom_stats":
            if self.modals.custom_stats_mode:
                self.modals.reset_char_create(self.data.rules["starting_stats"]["pool"])
            else:
                self.modals.reset_char_create(self.data.rules["starting_stats"]["pool"])
                self.modals.custom_stats_mode = True
        elif action_id.startswith("pick_stat:"):
            idx = int(action_id.split(":")[1])
            if 0 <= idx < len(self.modals.stat_pool) and len(self.modals.assigned_stats) < len(self.modals.stat_order):
                val = self.modals.stat_pool.pop(idx)
                stat_name = self.modals.stat_order[len(self.modals.assigned_stats)]
                self.modals.assigned_stats[stat_name] = val
        elif action_id == "goto_appearance_default":
            if len(self.modals.name_input.strip()) >= 3:
                self.modals.use_custom_stats_for_start = False
                self.modals.appearance_step = True
        elif action_id == "goto_appearance_custom":
            if len(self.modals.name_input.strip()) >= 3 and len(self.modals.assigned_stats) == 6:
                self.modals.use_custom_stats_for_start = True
                self.modals.appearance_step = True
        elif action_id == "back_to_stats":
            self.modals.appearance_step = False
        elif action_id == "cycle_preview_gear":
            self.modals.preview_gear_idx += 1
        elif action_id.startswith("set_app:"):
            _, fkey, fval = action_id.split(":", 2)
            self.modals.appearance[fkey] = fval
            if fkey == "build":
                if fval == "valkyrie":
                    if not self.modals.appearance.get("portrait", "").startswith("valkyrie_"):
                        self.modals.appearance["portrait"] = "valkyrie_raven"
                        self.modals.appearance["hair_style"] = "long"
                        self.modals.appearance["hair_color"] = "raven"
                else:
                    if not self.modals.appearance.get("portrait", "").startswith("warrior_"):
                        self.modals.appearance["portrait"] = "warrior_grim"
                        self.modals.appearance["hair_style"] = "short"
                        self.modals.appearance["hair_color"] = "raven"
            elif fkey == "portrait":
                from sauengard.gfx.paperdoll import HERO_PORTRAITS

                meta = HERO_PORTRAITS.get(fval)
                if meta is not None:
                    _, p_build, p_style, p_color, _ = meta
                    self.modals.appearance["build"] = p_build
                    self.modals.appearance["hair_style"] = p_style
                    self.modals.appearance["hair_color"] = p_color
        elif action_id == "confirm_new_hero":
            stats_arg = dict(self.modals.assigned_stats) if self.modals.use_custom_stats_for_start else None
            res = self.engine.new_game(
                self.modals.name_input,
                stats=stats_arg,
                appearance=dict(self.modals.appearance),
            )
            self.modals.appearance_step = False
            self._consume_result(res)
            self.renderer.snap_to_player(self.engine)
        elif action_id == "start_default":
            res = self.engine.new_game(self.modals.name_input, appearance=dict(self.modals.appearance))
            self._consume_result(res)
            self.renderer.snap_to_player(self.engine)
        elif action_id == "start_custom":
            res = self.engine.new_game(
                self.modals.name_input,
                stats=dict(self.modals.assigned_stats),
                appearance=dict(self.modals.appearance),
            )
            self._consume_result(res)
            self.renderer.snap_to_player(self.engine)
        elif action_id.startswith("load_save:"):
            path = Path(action_id.split(":", 1)[1])
            res = self.engine.load_saved_game(path)
            self._consume_result(res)
            self.renderer.snap_to_player(self.engine)
        elif action_id == "cutscene_scroll_down":
            page_step = max(4, self.modals.cutscene_page_lines - 2)
            self._scroll_cutscene(page_step)
        elif action_id == "dismiss_cutscene":
            # Guard against cutting off unread lore: only dismiss once user has scrolled to the bottom
            if not self.modals.cutscene_reached_bottom:
                page_step = max(4, self.modals.cutscene_page_lines - 2)
                self._scroll_cutscene(page_step)
                return
            self.audio.stop_voice()
            self._consume_result(self.engine.dismiss_cutscene())
        elif action_id.startswith("town:"):
            self._consume_result(self.engine.town_action(action_id.split(":")[1]))
            self.renderer.snap_to_player(self.engine)
        elif action_id.startswith("prompt:"):
            self._consume_result(self.engine.respond(action_id.split(":", 1)[1]))
        elif action_id == "open_grimoire":
            self.modals.grimoire_open = True
            self.modals.grimoire_tier = min(self.modals.grimoire_tier, self.engine.player.quantum_level if self.engine.player else 1)
        elif action_id == "close_grimoire":
            self.modals.grimoire_open = False
        elif action_id.startswith("grimoire_tier:"):
            self.modals.grimoire_tier = int(action_id.split(":")[1])
        elif action_id.startswith("cast_spell:"):
            spell_id = action_id.split(":", 1)[1]
            self.modals.grimoire_open = False
            self._consume_result(self.engine.cast_spell(spell_id))
        elif action_id == "combat_attack":
            self._consume_result(self.engine.combat_attack())
        elif action_id == "combat_evade":
            self._consume_result(self.engine.combat_evade())
        elif action_id == "wait_turn":
            self._consume_result(self.engine.wait_turn())
        elif action_id == "open_equip":
            self._consume_result(self.engine.open_equipment_manager())
        elif action_id.startswith("use_"):
            self._consume_result(self.engine.use_consumable(action_id.split("_")[1]))

    def _handle_key(self, ev: pygame.event.Event) -> None:
        # GLOBAL FULLSCREEN TOGGLE — works everywhere via F11 or Alt+Enter!
        mods = getattr(ev, "mod", 0)
        if ev.key == pygame.K_F11 or (ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and (mods & pygame.KMOD_ALT)):
            self.toggle_fullscreen()
            return

        # Title screen & Appearance Customization input
        if self.engine.mode == GameMode.TITLE:
            if self.modals.appearance_step:
                if ev.key == pygame.K_ESCAPE:
                    self._dispatch_button("back_to_stats")
                elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self._dispatch_button("confirm_new_hero")
                elif ev.key == pygame.K_m:
                    self.audio.toggle_mute()
                return
            if ev.key == pygame.K_BACKSPACE:
                self.modals.name_input = self.modals.name_input[:-1]
            elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and len(self.modals.name_input.strip()) >= 3:
                if not self.modals.custom_stats_mode:
                    self._dispatch_button("goto_appearance_default")
                elif len(self.modals.assigned_stats) == 6:
                    self._dispatch_button("goto_appearance_custom")
            elif ev.unicode and ev.unicode.isprintable() and len(self.modals.name_input) < 20:
                self.modals.name_input += ev.unicode
            return

        # GLOBAL INSTANT MUTE — works anywhere outside title name entry!
        if ev.key == pygame.K_m:
            self.audio.toggle_mute()
            return

        # In-Game Expedition Menu hotkeys when open
        if self.modals.system_menu_open:
            if ev.key == pygame.K_ESCAPE:
                self.modals.system_menu_open = False
            elif ev.unicode and ev.unicode.lower() == "s" and self._can_save_now():
                self._dispatch_button("menu_save_title")
            elif ev.unicode and ev.unicode.lower() == "t":
                self._dispatch_button("return_title")
            elif ev.unicode and ev.unicode.lower() == "q":
                self._dispatch_button("menu_save_quit" if self._can_save_now() else "quit_app")
            return

        # End-of-game screen hotkeys (R = Return to Title, Q = Quit Sauengard)
        if self.engine.mode in (GameMode.GAME_OVER, GameMode.VICTORY):
            if ev.key == pygame.K_r or (ev.unicode and ev.unicode.lower() == "r"):
                self._dispatch_button("return_title")
            elif ev.key == pygame.K_q or (ev.unicode and ev.unicode.lower() == "q"):
                self._dispatch_button("quit_app")
            return

        if self.engine.mode == GameMode.CUTSCENE:
            page_step = max(4, self.modals.cutscene_page_lines - 2)
            if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                # Enter/Space advances one screen when unread text remains, and dismisses once at bottom
                if not self.modals.cutscene_reached_bottom:
                    self._scroll_cutscene(page_step)
                else:
                    self._dispatch_button("dismiss_cutscene")
            elif ev.key in (pygame.K_UP, pygame.K_w):
                self._scroll_cutscene(-2)
            elif ev.key in (pygame.K_DOWN, pygame.K_s):
                self._scroll_cutscene(2)
            elif ev.key == pygame.K_PAGEUP:
                self._scroll_cutscene(-page_step)
            elif ev.key == pygame.K_PAGEDOWN:
                self._scroll_cutscene(page_step)
            elif ev.key == pygame.K_HOME:
                self.modals.cutscene_scroll = 0
            elif ev.key == pygame.K_END:
                self._scroll_cutscene(self.modals.cutscene_max_scroll)
            return

        if self.modals.grimoire_open:
            if ev.key in (pygame.K_ESCAPE, pygame.K_q):
                self.modals.grimoire_open = False
                return
            if ev.unicode and ev.unicode.isdigit():
                slot = int(ev.unicode)
                spells = self.data.spells_by_tier.get(self.modals.grimoire_tier, [])
                for sp in spells:
                    if int(sp["slot"]) == slot:
                        self._dispatch_button(f"cast_spell:{sp['id']}")
                        return
            return

        if self.engine.mode == GameMode.PROMPT and self.engine.current_prompt is not None:
            if ev.key == pygame.K_ESCAPE:
                if self.engine.current_prompt.allow_cancel:
                    # Pick last option (exit/ignore/back) cleanly
                    self._consume_result(self.engine.respond(self.engine.current_prompt.options[-1].key))
                else:
                    # Non-cancelable prompts (e.g. Death Saves) still allow opening the Expedition Menu
                    self._dispatch_button("toggle_system_menu")
                return
            if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE) and len(self.engine.current_prompt.options) == 1:
                only = self.engine.current_prompt.options[0]
                if only.enabled:
                    self._consume_result(self.engine.respond(only.key))
                return
            ch = ev.unicode.lower() if ev.unicode else ""
            if not ch:
                kname = pygame.key.name(ev.key).lower()
                if len(kname) == 1:
                    ch = kname
            if ch:
                for opt in self.engine.current_prompt.options:
                    if opt.enabled and opt.key.lower() == ch:
                        self._consume_result(self.engine.respond(opt.key))
                        return
            return

        if self.engine.mode == GameMode.TOWN:
            if ev.key == pygame.K_ESCAPE:
                self._dispatch_button("toggle_system_menu")
            elif ev.unicode and ev.unicode.lower() in ("d", "e", "t", "b", "c", "i", "s"):
                self._dispatch_button(f"town:{ev.unicode.lower()}")
            return

        if self.engine.mode == GameMode.EXPLORING:
            if ev.key == pygame.K_ESCAPE:
                self._dispatch_button("toggle_system_menu")
            elif ev.key == pygame.K_TAB:
                self.show_automap = not self.show_automap
            elif ev.key in (pygame.K_w, pygame.K_UP):
                self.path_queue.clear()
                self._consume_result(self.engine.move("north"))
            elif ev.key in (pygame.K_s, pygame.K_DOWN):
                self.path_queue.clear()
                self._consume_result(self.engine.move("south"))
            elif ev.key in (pygame.K_a, pygame.K_LEFT):
                self.path_queue.clear()
                self._consume_result(self.engine.move("west"))
            elif ev.key in (pygame.K_d, pygame.K_RIGHT):
                self.path_queue.clear()
                self._consume_result(self.engine.move("east"))
            elif ev.key == pygame.K_SPACE:
                self.path_queue.clear()
                self._consume_result(self.engine.wait_turn())
            elif ev.key == pygame.K_q:
                self._dispatch_button("open_grimoire")
            elif ev.key == pygame.K_i:
                self._dispatch_button("open_equip")
            elif ev.unicode and ev.unicode.lower() in ("h", "g", "v", "c", "p"):
                self._dispatch_button(f"use_{ev.unicode.lower()}")
            return

        if self.engine.mode == GameMode.COMBAT:
            if ev.key == pygame.K_ESCAPE:
                self._dispatch_button("toggle_system_menu")
            elif ev.key == pygame.K_f:
                self._dispatch_button("combat_attack")
            elif ev.key == pygame.K_q:
                self._dispatch_button("open_grimoire")
            elif ev.key == pygame.K_e:
                self._dispatch_button("combat_evade")
            elif ev.unicode and ev.unicode.lower() in ("h", "g", "v", "c"):
                self._dispatch_button(f"use_{ev.unicode.lower()}")

    def run(self) -> None:
        """Run the main 60 FPS graphical loop until the user closes the window."""
        while self.running:
            dt = min(0.05, self.clock.tick(60) / 1000.0)
            for ev in pygame.event.get():
                self.handle_event(ev)
            self.update(dt)
            self.render_frame()
        pygame.quit()
