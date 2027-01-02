"""Main 60 FPS pygame-ce application loop for Sauengard.

Wiring highlights:
- Global instant mute (`M` key or top-right button) works in EVERY mode
  (title, cutscenes, town, exploration, combat, prompts, grimoire), except
  while typing a hero name on the title screen.
- Exploration supports 8-way WASD / Arrow chords, Numpad 1-9, 8-way Gamepad
  D-pad / Left Stick, AND Left-Click 8-way A* pathfinding with constant-velocity
  tile glide and strict no-corner-cutting. Any encounter, prompt, cutscene,
  or death immediately cancels the remaining A* path and locks exploration.
- Combat is 100% turn-based through `GameEngine`.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import sys
from typing import Any

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.core.engine import DIR_DELTAS, GameEngine
from sauengard.core.events import AudioEvent, CombatFxEvent, GameMode, LogEvent, StepResult
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.audio import AudioManager
from sauengard.gfx.combat_anim import CombatAnimManager
from sauengard.gfx.hud import GameHUD
from sauengard.gfx.modals import ModalRenderer
from sauengard.gfx.renderer import DungeonRenderer
from sauengard.gfx.town_renderer import TownRenderer

_DIAG_COMPONENTS: dict[str, tuple[str, str]] = {
    "northeast": ("north", "east"),
    "northwest": ("north", "west"),
    "southeast": ("south", "east"),
    "southwest": ("south", "west"),
}
_STICK_8WAY_SECTORS: tuple[str, ...] = (
    "east",
    "southeast",
    "south",
    "southwest",
    "west",
    "northwest",
    "north",
    "northeast",
)


class SauengardApp:
    """Cross-platform pygame-ce graphical frontend driving `GameEngine`."""

    def __init__(
        self,
        *,
        width: int = 1280,
        height: int = 760,
        engine: GameEngine | None = None,
        fullscreen: bool | None = None,
    ) -> None:
        pygame.init()
        pygame.display.set_caption("SAUENGARD — Depths of Quantum Wyrdness")
        if fullscreen is None:
            is_dummy = os.environ.get("SDL_VIDEODRIVER", "").lower() == "dummy"
            cli_windowed = any(arg in ("--windowed", "-w") for arg in sys.argv[1:])
            start_fullscreen = (not is_dummy) and (not cli_windowed)
        else:
            start_fullscreen = bool(fullscreen)

        if start_fullscreen:
            try:
                surf = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
                if surf.get_width() < 640 or surf.get_height() < 480:
                    surf = pygame.display.set_mode((width, height), pygame.FULLSCREEN)
                self.screen = surf
            except pygame.error:
                self.screen = pygame.display.set_mode((width, height), pygame.RESIZABLE)
                start_fullscreen = False
        else:
            self.screen = pygame.display.set_mode((width, height), pygame.RESIZABLE)
        self.clock = pygame.time.Clock()

        self.data = load_game_data()
        self.engine = engine or GameEngine(data=self.data)
        self.assets = AssetManager(self.data)
        self._custom_cursor_active: bool = False
        self._apply_custom_cursor()
        self.audio = AudioManager(self.data)
        self.fonts = None  # Initialized after pygame.font.init()

        from sauengard.gfx.inventory_ui import InventoryOverlay
        from sauengard.gfx.merchant_ui import MerchantOverlay
        from sauengard.gfx.splash import SplashScreen
        from sauengard.gfx.ui_theme import FontSet
        self.fonts = FontSet()
        self.renderer = DungeonRenderer(self.assets)
        self.town_renderer = TownRenderer(self.assets, self.fonts)
        self.hud = GameHUD(self.fonts, self.assets)
        self.modals = ModalRenderer(self.fonts, self.assets)
        self.inventory_ui = InventoryOverlay(self.fonts, self.assets)
        self.merchant_ui = MerchantOverlay(self.fonts, self.assets)
        self.splash = SplashScreen(self.data.root)
        self.splash_active: bool = (self.engine.mode == GameMode.TITLE)
        if self.engine.mode == GameMode.TITLE:
            self.audio.play_music("sad_cello", loop=True)

        # Navigation, window, & animation state
        self.running: bool = True
        self.fullscreen: bool = bool(start_fullscreen)
        self.windowed_size: tuple[int, int] = (width, height)
        self._fullscreen_notice_timer: float = 5.5 if self.fullscreen else 0.0
        self._splash_fs_btn_rect: pygame.Rect | None = None
        self.show_automap: bool = True
        self.path_queue: list[tuple[int, int]] = []
        self._pending_town_action: str | None = None
        self._pending_dungeon_satchel: tuple[int, int] | None = None
        self._town_hover_armed: bool = False
        self._was_in_town_view: bool = False
        self.step_cooldown: float = 0.0
        # Unified 8-way hold-to-move state (WASD/Arrow chords + Numpad 1-9 + Steam Deck / gamepad D-pad & stick)
        self._key_to_dir: dict[int, str] = {
            pygame.K_w: "north",
            pygame.K_UP: "north",
            pygame.K_KP8: "north",
            pygame.K_s: "south",
            pygame.K_DOWN: "south",
            pygame.K_KP2: "south",
            pygame.K_a: "west",
            pygame.K_LEFT: "west",
            pygame.K_KP4: "west",
            pygame.K_d: "east",
            pygame.K_RIGHT: "east",
            pygame.K_KP6: "east",
            pygame.K_KP7: "northwest",
            pygame.K_KP9: "northeast",
            pygame.K_KP1: "southwest",
            pygame.K_KP3: "southeast",
        }
        self._held_move_keys: list[int] = []  # Ordered stack so newest held axis wins & chords combine cleanly
        self._buffered_tap_dir: str | None = None
        self._blocked_hold_dir: str | None = None
        self._pad_last_dir: str | None = None
        self._stick_deadzone: float = 0.55
        self._joysticks: dict[int, pygame.joystick.JoystickType] = {}
        self._init_joysticks()
        from sauengard.gfx.focus import GamepadMenuRepeater

        self._pad_menu_repeater = GamepadMenuRepeater()
        self._combat_focus_action: str = "combat_attack"
        self.viewport: pygame.Rect = pygame.Rect(420, 44, width - 420, height - 110)
        self.floating_fx: list[dict[str, Any]] = []
        self.combat_anim = CombatAnimManager()
        self._dying_monster_ghost: dict[str, Any] | None = None
        self._defer_prompt_timer: float = 0.0
        self._stairs_transition: dict[str, Any] | None = None
        self._teleporter_fx: dict[str, Any] | None = None
        self._town_portal_fx: dict[str, Any] | None = None
        self._portal_veil_surf: pygame.Surface | None = None
        self._pending_town_music: list[Any] | None = None  # [remaining_sec, AudioEvent] after arriving in Fieldenberg
        self._chest_open_fx: dict[str, Any] | None = None
        self._exit_unseal_fx: dict[str, Any] | None = None
        self._crimson_vanish_fx: dict[str, Any] | None = None
        self._queen_demise_fx: dict[str, Any] | None = None
        self._peewee_cutscene: dict[str, Any] | None = None
        self._boss_march: dict[str, Any] | None = None
        self.engine.deferred_boss_march = True
        self._hero_aura_fx: dict[str, Any] | None = None
        self._last_seen_hero_level: tuple[str, int] | None = None
        self._delayed_audio: list[list[Any]] = []  # [remaining_sec, AudioEvent] for crisp turn-based SFX pacing
        self._wall_bump_sfx_cd: float = 0.0  # Smooth rate-limit so rapid wall taps never machine-gun thuds
        # Diablo 1 style point-and-hold Left Mouse Button steering state
        self._mouse_hold_active: bool = False
        self._mouse_hold_time: float = 0.0
        self._mouse_hold_moved: bool = False
        self._mouse_press_pos: tuple[int, int] | None = None
        self._last_in_town: bool = False

    def _is_hero_gliding(self) -> bool:
        """Return True while the active world renderer (Town or Dungeon) is gliding between tiles."""
        if self.engine.mode == GameMode.TOWN:
            return self.town_renderer.is_gliding(self.engine)
        return self.renderer.is_gliding(self.engine)

    def _init_joysticks(self) -> None:
        """Safely initialize connected gamepads / Steam Deck controllers (no-op in headless setups)."""
        try:
            if not pygame.joystick.get_init():
                pygame.joystick.init()
            for idx in range(pygame.joystick.get_count()):
                joy = pygame.joystick.Joystick(idx)
                if not joy.get_init():
                    joy.init()
                self._joysticks[joy.get_instance_id()] = joy
        except pygame.error:
            pass

    def _clear_held_movement(self) -> None:
        """Immediately cancel any held directional repeat or mouse steering (safe when entering combat/prompts/menus)."""
        self._held_move_keys.clear()
        self._buffered_tap_dir = None
        self._blocked_hold_dir = None
        self._pad_last_dir = None
        self._mouse_hold_active = False
        self._mouse_hold_time = 0.0
        self._mouse_hold_moved = False
        self._mouse_press_pos = None

    def _mouse_hold_direction(self, mouse_pos: tuple[int, int]) -> str | None:
        """Convert cursor offset from hero screen center into an 8-way Diablo-1 walk direction."""
        if not self.viewport.collidepoint(mouse_pos):
            return None
        if self.engine.mode == GameMode.TOWN:
            hx, hy = self.town_renderer.tile_to_screen(
                self.viewport, self.engine.town, self.town_renderer.visual_x, self.town_renderer.visual_y
            )
            hero_cx = hx + self.town_renderer.ts * 0.5
            hero_cy = hy + self.town_renderer.ts * 0.5
        else:
            hero_cx = float(self.viewport.centerx)
            hero_cy = float(self.viewport.centery)
        dx_px = float(mouse_pos[0] - hero_cx)
        dy_px = float(mouse_pos[1] - hero_cy)
        # Stop smoothly once the cursor hovers over the hero's own center tile
        if math.hypot(dx_px, dy_px) < self.renderer.ts * 0.42:
            return None
        ang = math.atan2(dy_px, dx_px)
        idx = int(math.floor((ang + math.pi / 8.0) / (math.pi / 4.0))) % 8
        return _STICK_8WAY_SECTORS[idx]

    @staticmethod
    def _combine_axes(v_dir: str | None, h_dir: str | None) -> str | None:
        """Combine independent vertical ('north'/'south') and horizontal ('east'/'west') axes into an 8-way direction."""
        if v_dir and h_dir:
            return f"{v_dir}{h_dir}"
        return v_dir or h_dir

    def _poll_gamepad_direction(self) -> str | None:
        """Read 8-way directional intent from a connected Steam Deck / gamepad D-pad or left stick."""
        for joy in self._joysticks.values():
            try:
                # 1. D-pad hat takes priority (supports all 8 directions including diagonals)
                if joy.get_numhats() > 0:
                    hx, hy = joy.get_hat(0)
                    v_dir = "north" if hy > 0 else ("south" if hy < 0 else None)
                    h_dir = "east" if hx > 0 else ("west" if hx < 0 else None)
                    hat_dir = self._combine_axes(v_dir, h_dir)
                    if hat_dir is not None:
                        return hat_dir
                # 2. Left analog stick (8-sector quantization beyond radial deadzone)
                if joy.get_numaxes() >= 2:
                    ax = float(joy.get_axis(0))
                    ay = float(joy.get_axis(1))
                    if math.hypot(ax, ay) >= self._stick_deadzone:
                        ang = math.atan2(ay, ax)
                        idx = int(math.floor((ang + math.pi / 8.0) / (math.pi / 4.0))) % 8
                        return _STICK_8WAY_SECTORS[idx]
            except pygame.error:
                continue
        return None

    def _active_held_direction(self) -> tuple[str | None, bool]:
        """Return (direction, from_gamepad) for the currently held 8-way directional input."""
        if self._held_move_keys:
            # Direct single-key Numpad diagonal (7/9/1/3) takes immediate precedence when newest
            newest_dir = self._key_to_dir.get(self._held_move_keys[-1])
            if newest_dir in _DIAG_COMPONENTS:
                return newest_dir, False
            # Otherwise combine the newest held vertical & horizontal WASD/Arrow keys into a clean chord
            v_dir: str | None = None
            h_dir: str | None = None
            for k in self._held_move_keys:
                d = self._key_to_dir.get(k)
                if d in ("north", "south"):
                    v_dir = d
                elif d in ("east", "west"):
                    h_dir = d
            combined = self._combine_axes(v_dir, h_dir)
            if combined is not None:
                return combined, False
        pad_dir = self._poll_gamepad_direction()
        if pad_dir is not None:
            return pad_dir, True
        return None, False

    def _step_held_direction(
        self,
        direction: str,
        *,
        is_repeat: bool,
        prefer_axis: str | None = None,
    ) -> None:
        """Execute a single 8-way exploration step with smooth diagonal obstacle-sliding and zero wall-spam."""
        # If moving diagonally into a wall or single-tile obstacle (like a town lamppost):
        # - When one cardinal axis is open, slide cleanly along that corridor.
        # - When BOTH cardinal axes are open (a 1x1 post directly on the diagonal), sidestep around it
        #   along the preferred axis instead of deadlocking head-on against the post!
        step_dir = direction
        if direction in _DIAG_COMPONENTS and not self.engine.can_step_direction(direction):
            v_dir, h_dir = _DIAG_COMPONENTS[direction]
            can_v = self.engine.can_step_direction(v_dir)
            can_h = self.engine.can_step_direction(h_dir)
            if can_v and not can_h:
                step_dir = v_dir
            elif can_h and not can_v:
                step_dir = h_dir
            elif can_v and can_h:
                step_dir = v_dir if prefer_axis == "v" else h_dir

        if is_repeat and self._blocked_hold_dir == step_dir:
            return
        self.path_queue.clear()
        self._pending_town_action = None
        self._pending_dungeon_satchel = None
        p = self.engine.player
        in_town = (self.engine.mode == GameMode.TOWN)
        before_pos = ((p.town_x, p.town_y) if in_town else (p.x, p.y)) if p is not None else None
        res = self.engine.move(step_dir)
        self._consume_result(res)
        after_pos = (
            ((self.engine.player.town_x, self.engine.player.town_y) if res.mode == GameMode.TOWN else (self.engine.player.x, self.engine.player.y))
            if self.engine.player is not None
            else None
        )
        if res.mode == GameMode.TOWN and before_pos == after_pos:
            self._blocked_hold_dir = step_dir
            dmap = {
                "north": "n", "south": "s", "east": "e", "west": "w",
                "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw",
            }
            self.town_renderer.trigger_wall_bump(dmap.get(step_dir, step_dir))
        elif res.mode == GameMode.EXPLORING and before_pos == after_pos:
            self._blocked_hold_dir = step_dir
            dx, dy = DIR_DELTAS.get(step_dir, (0, 0))
            self.renderer.trigger_wall_bump(dx, dy)
        else:
            self._blocked_hold_dir = None

    def _apply_custom_cursor(self) -> None:
        """Install Sauengard's grimdark skeleton hand as the native hardware RGBA mouse cursor (zero input lag)."""
        loaded = self.assets.get_ui_cursor("cursor_skeleton_hand", size=40)
        if loaded is None:
            self._custom_cursor_active = False
            return
        surf, hotspot = loaded
        try:
            pygame.mouse.set_cursor(pygame.cursors.Cursor(hotspot, surf))
            self._custom_cursor_active = True
        except pygame.error:
            # Headless / dummy SDL video drivers without hardware cursor support fall back cleanly
            self._custom_cursor_active = False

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
            self._fullscreen_notice_timer = 3.5
        else:
            self.screen = pygame.display.set_mode(self.windowed_size, pygame.RESIZABLE)
            self.fullscreen = False
            self._fullscreen_notice_timer = 0.0
        self._apply_custom_cursor()

    def _can_save_now(self) -> bool:
        """Return True when a permanent save is permitted (alive, in Fieldenberg Town, outside combat/death saves)."""
        in_death_save = (
            self.engine.mode == GameMode.PROMPT
            and self.engine.current_prompt is not None
            and self.engine.current_prompt.kind == "death_save"
        )
        return (
            self.engine.player is not None
            and bool(self.engine.player.in_town)
            and self.engine.player.hit_points > 0
            and self.engine.mode != GameMode.COMBAT
            and not in_death_save
        )

    def _can_suspend_now(self) -> bool:
        """Return True when a one-shot dungeon suspend snapshot is permitted (in dungeon, outside combat/death saves)."""
        in_death_save = (
            self.engine.mode == GameMode.PROMPT
            and self.engine.current_prompt is not None
            and self.engine.current_prompt.kind == "death_save"
        )
        return (
            self.engine.player is not None
            and (not bool(self.engine.player.in_town))
            and self.engine.player.hit_points > 0
            and self.engine.mode != GameMode.COMBAT
            and not in_death_save
        )

    def _return_to_title(self, *, save_first: bool = False, suspend_first: bool = False) -> None:
        """Optionally save (in town) or suspend if explicitly requested, then reset cleanly to Title."""
        if save_first and self._can_save_now():
            self.engine.save_current_game()
        elif suspend_first and self._can_suspend_now():
            self.engine.suspend_current_game()
        self.audio.stop_voice()
        self._delayed_audio.clear()
        self._clear_held_movement()
        if self.inventory_ui.is_open:
            self.inventory_ui.close(self.engine)
        if self.merchant_ui.is_open:
            self.merchant_ui.close(self.engine)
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
        self.combat_anim.clear()
        self._dying_monster_ghost = None
        self._defer_prompt_timer = 0.0
        self._stairs_transition = None
        self._teleporter_fx = None
        self._town_portal_fx = None
        self._pending_town_music = None
        self._chest_open_fx = None
        self._exit_unseal_fx = None
        self._crimson_vanish_fx = None
        self._queen_demise_fx = None
        self._peewee_cutscene = None
        self._boss_march = None
        self._hero_aura_fx = None
        self._last_seen_hero_level = None
        self._last_in_town = False
        self.engine.pending_teleporter_fx = None
        self.engine.pending_town_portal_fx = None
        self.engine.pending_chest_open_fx = None
        self.engine.pending_exit_unseal_fx = None
        self.engine.pending_crimson_vanish_fx = None
        self.engine.pending_queen_demise = None
        self.engine.pending_peewee_cutscene = None
        self.engine.pending_boss_march = None
        self.engine.pending_hero_aura_fx = None
        self.engine.pending_town_celebration = False
        self.engine.pending_poe_toaster = False
        self.renderer.lighting.clear_floor_cache()
        self.renderer._peewee_vis = None
        self.renderer._peewee_dust.clear()
        self.town_renderer._poe_toaster = None
        self.town_renderer._poe_toaster_rect = None
        self.town_renderer._celebration = None
        self.town_renderer._celebration_embers.clear()
        self.town_renderer._forge_sparks.clear()
        self.town_renderer._bootprints.clear()
        self.hud.reset_log_scroll()
        self.modals.grimoire_open = False
        self.modals.system_menu_open = False
        self.modals.abandon_confirm_target = None
        self.modals.abandon_confirm_focus_idx = 0
        self.modals.bestiary_open = False
        self.modals.quest_log_open = False
        self.modals.sandbox_open = False
        self.modals.reset_char_create(self.data.rules["starting_stats"]["pool"])
        self.audio.play_music("sad_cello", loop=True)

    def _finish_town_portal_fx(self) -> None:
        """Complete the town portal animation and chain any automatic victory celebration or story arrival interception."""
        pt = self._town_portal_fx
        self._town_portal_fx = None
        if isinstance(pt, dict):
            if pt.get("vozzbozz_victory_portal"):
                # Vozzbozz's victory portal has now closed in Fieldenberg — launch the live Town Celebration immediately!
                res = self.engine.trigger_post_queen_celebration()
                self._consume_result(res)
                return
            forced_hint = str(pt.get("forced_story_hint") or "")
            if forced_hint:
                res = self.engine.trigger_forced_portal_arrival_interception(forced_hint)
                self._consume_result(res)
                return
            deferred = pt.get("deferred_music")
            if isinstance(deferred, AudioEvent):
                self._pending_town_music = [1.5, deferred]

    def _consume_result(
        self,
        res: StepResult,
        *,
        pre_monster: Any = None,
        pre_tile: tuple[int, int] | None = None,
    ) -> None:
        """Process audio cues, player/ally weapon & spell animations, floating VFX, and path cancellations."""
        fx_index = 0
        sfx_index = 0
        p_tile = (self.engine.player.x, self.engine.player.y) if self.engine.player else (0, 0)
        m_tile = pre_tile or self.engine.last_combat_tile or p_tile
        ally_tiles = self.renderer.ally_combat_tiles(self.engine)
        impact_beat = self.combat_anim.enqueue_from_events(
            res.events,
            player_tile=p_tile,
            monster_tile=m_tile,
            ally_tiles=ally_tiles,
        )
        first_fx_delay = min(0.16, impact_beat * 0.42) if impact_beat > 0.0 else 0.0

        # If a killing blow just ended combat, hold back the "Monster Slain!" modal briefly so the full
        # swing/spell animation + dying monster recoil & fade-out play 100% unobstructed!
        if (
            pre_monster is not None
            and self.engine.active_monster is None
            and res.mode == GameMode.PROMPT
            and self.engine.current_prompt is not None
            and self.engine.current_prompt.kind == "combat_victory"
        ):
            exit_profile = (self.engine.current_prompt.context or {}).get("death_profile")
            off_dur = self.combat_anim.total_offensive_duration()
            if exit_profile in ("banish_rift", "quantum_disentangle", "gravity_crush", "petrify_crumble"):
                kill_dur = max(1.18, min(1.38, off_dur + 0.70))
            elif exit_profile == "flee_terror":
                kill_dur = max(0.95, min(1.15, off_dur + 0.52))
            elif self.assets.get_monster_death_frames(pre_monster) is not None:
                kill_dur = max(1.26, min(1.42, off_dur + 0.80))
            else:
                kill_dur = max(0.98, min(1.16, off_dur + 0.56))
            kill_seq = getattr(self, "_death_anim_seq", 0) + 1
            self._death_anim_seq = kill_seq
            death_seed = ((kill_seq * 73856093) ^ (m_tile[0] * 19349663) ^ (m_tile[1] * 83492791) ^ len(pre_monster.id)) & 0x7FFFFFFF
            if death_seed == 0:
                death_seed = kill_seq
            self._dying_monster_ghost = {
                "monster": pre_monster,
                "tile": m_tile,
                "flip_x": (p_tile[0] < m_tile[0]),
                "age": 0.0,
                "duration": kill_dur,
                "death_seed": death_seed,
                "profile_override": exit_profile,
            }
            self._defer_prompt_timer = kill_dur
        elif self.engine.mode != GameMode.PROMPT or (
            self.engine.current_prompt is not None and self.engine.current_prompt.kind != "combat_victory"
        ):
            self._dying_monster_ghost = None
            self._defer_prompt_timer = 0.0
            # When the hero just walked/glided onto a dungeon interactive prop (e.g. clicking a misty shadow
            # that turns out to be Fallen Adventurer's Remains), give a crisp 0.46s arrival beat so the hero
            # finishes stepping beside the prop and the player clearly sees the artwork before the drawer opens!
            if (
                res.mode == GameMode.PROMPT
                and self.engine.current_prompt is not None
                and self.engine.player is not None
                and not self.engine.player.in_town
                and self.renderer.is_gliding(self.engine)
                and self.engine.current_prompt.kind in {
                    "fallen_adventurer",
                    "iron_safe",
                    "quantum_cube",
                    "grey_misty_cube",
                    "scrying_obelisk",
                    "wishing_well",
                    "black_mirror",
                    "runic_forge",
                    "altar",
                    "throne",
                    "fountain",
                    "treasure_chest",
                    "quantum_chest",
                    "pit",
                    "elevator",
                    "teleporter_waypoint",
                }
            ):
                self._defer_prompt_timer = 0.46

            # Let a black-powder chest trap explosion blast outward cleanly before the spoils/outcome card opens!
            if any(
                isinstance(ev, CombatFxEvent) and ev.effect_id == "powder_blast"
                for ev in res.events
            ):
                self._defer_prompt_timer = max(self._defer_prompt_timer, 0.88)

        if self.engine.pending_teleporter_fx is not None:
            tp_fx = dict(self.engine.pending_teleporter_fx)
            self.engine.pending_teleporter_fx = None
            dur = max(1.10, min(1.50, self.audio.sfx_duration("teleporter_trap", default=1.30)))
            tp_fx["age"] = 0.0
            tp_fx["duration"] = dur
            self._teleporter_fx = tp_fx
            self._defer_prompt_timer = max(self._defer_prompt_timer, dur * 0.84)
            self._clear_held_movement()
            self.path_queue.clear()

        if self.engine.pending_town_portal_fx is not None:
            pt_fx = dict(self.engine.pending_town_portal_fx)
            self.engine.pending_town_portal_fx = None
            if pt_fx.get("vozzbozz_victory_portal"):
                dur = 2.65
            else:
                dur = max(1.25, min(1.65, self.audio.sfx_duration("portal_warp", default=1.45)))
            from_bg = None
            try:
                vp = self.viewport
                sw, sh = self.screen.get_size()
                if vp.width > 16 and vp.height > 16 and vp.right <= sw and vp.bottom <= sh:
                    from_bg = self.screen.subsurface(vp).copy()
            except pygame.error:
                from_bg = None
            pt_fx["age"] = 0.0
            pt_fx["duration"] = dur
            pt_fx["from_bg"] = from_bg
            self._town_portal_fx = pt_fx
            self._clear_held_movement()
            self.path_queue.clear()

        chest_fx_dur = 0.0
        if self.engine.pending_chest_open_fx is not None:
            ch_fx = dict(self.engine.pending_chest_open_fx)
            self.engine.pending_chest_open_fx = None
            sfx_key = str(ch_fx.get("sfx") or "chest_open")
            dur = max(0.86, min(1.12, self.audio.sfx_duration(sfx_key, default=0.98)))
            ch_fx["age"] = 0.0
            ch_fx["duration"] = dur
            self._chest_open_fx = ch_fx
            chest_fx_dur = dur
            self._defer_prompt_timer = max(self._defer_prompt_timer, dur * 0.94)
            self._clear_held_movement()
            self.path_queue.clear()

        if self.engine.pending_exit_unseal_fx is not None:
            unseal_fx = dict(self.engine.pending_exit_unseal_fx)
            self.engine.pending_exit_unseal_fx = None
            unseal_fx["age"] = 0.0
            unseal_fx["duration"] = float(unseal_fx.get("duration") or 1.10)
            self._exit_unseal_fx = unseal_fx

        if self.engine.pending_crimson_vanish_fx is not None:
            cv_fx = dict(self.engine.pending_crimson_vanish_fx)
            self.engine.pending_crimson_vanish_fx = None
            cv_fx["age"] = 0.0
            cv_fx["duration"] = float(cv_fx.get("duration") or 1.15)
            cv_fx["floor_key"] = self.engine.floor.floor_key if self.engine.floor is not None else ""
            self._crimson_vanish_fx = cv_fx
            # Let the player watch the Crimson Ghost dissolve in crimson static before the taunt/reward card appears!
            self._defer_prompt_timer = max(self._defer_prompt_timer, 0.72)
            self._clear_held_movement()
            self.path_queue.clear()

        if self.engine.pending_hero_aura_fx is not None:
            aura_fx = dict(self.engine.pending_hero_aura_fx)
            self.engine.pending_hero_aura_fx = None
            aura_fx["age"] = 0.0
            aura_fx["duration"] = float(aura_fx.get("duration") or 0.65)
            # Never overwrite an active regal level-up light column with a brief potion shimmer
            if self._hero_aura_fx is None or self._hero_aura_fx.get("kind") != "level_up":
                self._hero_aura_fx = aura_fx

        if self.engine.player is not None:
            cur_hero = (self.engine.player.name, int(self.engine.player.level))
            if (
                self._last_seen_hero_level is not None
                and self._last_seen_hero_level[0] == cur_hero[0]
                and cur_hero[1] > self._last_seen_hero_level[1]
            ):
                self._hero_aura_fx = {
                    "kind": "level_up",
                    "color": (244, 206, 112),
                    "age": 0.0,
                    "duration": 1.48,
                }
            self._last_seen_hero_level = cur_hero

        if self.engine.pending_town_bell_ring:
            self.engine.pending_town_bell_ring = False
            self.town_renderer.trigger_bell_ring(self.engine.town)

        if getattr(self.engine, "pending_queen_demise", None) is not None:
            from sauengard.gfx.monster_motion import QUEEN_DEMISE_TOTAL_DURATION

            qd = dict(self.engine.pending_queen_demise)
            self.engine.pending_queen_demise = None
            qd["age"] = 0.0
            qd["duration"] = QUEEN_DEMISE_TOTAL_DURATION
            qd["victory_music_started"] = False
            qd["deferred_music"] = AudioEvent("music", "final_victory", loop=True)
            self._queen_demise_fx = qd
            self._dying_monster_ghost = None
            self._defer_prompt_timer = 0.0
            self._pending_town_music = None
            self._clear_held_movement()
            self.path_queue.clear()
            # Silence boss combat track immediately and fire Take 2 (4.90s Hollow Dread & Stone Collapse)!
            self.audio.stop_music()
            self.audio.play_sfx("queen_demise")
            q_tile_lock = tuple(qd["tile"]) if qd.get("tile") is not None else None
            self.renderer.snap_to_player(self.engine, combat_tile=q_tile_lock)

        if getattr(self.engine, "pending_town_celebration", False):
            self.engine.pending_town_celebration = False
            self.town_renderer.snap_to_player(self.engine, facing_dir="s")
            self.town_renderer.trigger_victory_celebration(self.engine)

        if getattr(self.engine, "pending_poe_toaster", False):
            self.engine.pending_poe_toaster = False
            self.town_renderer.snap_to_player(self.engine, facing_dir="e")
            self.town_renderer.trigger_poe_toaster(self.engine)

        if getattr(self.engine, "pending_peewee_cutscene", None) is not None:
            pw = dict(self.engine.pending_peewee_cutscene)
            self.engine.pending_peewee_cutscene = None
            pw["age"] = 0.0
            pw["shuffle_played"] = False
            self._peewee_cutscene = pw
            self.renderer._peewee_dust.clear()
            self._clear_held_movement()
            self.path_queue.clear()

        if getattr(self.engine, "pending_boss_march", None) is not None:
            bm = dict(self.engine.pending_boss_march)
            self.engine.pending_boss_march = None
            bm["path"] = [tuple(pt) for pt in bm.get("path", [])]
            bm["step_timer"] = 0.0
            bm["step_interval"] = 0.24
            bm["settle_timer"] = 0.0
            bm["settle_duration"] = 0.36
            bm["elapsed"] = 0.0
            bm["max_duration"] = 4.8
            self._boss_march = bm
            self._stairs_transition = None
            self._clear_held_movement()
            self.path_queue.clear()
            self._mouse_hold_active = False

        if getattr(self.engine, "pending_deaf_one_fall", None) is not None:
            df = dict(self.engine.pending_deaf_one_fall)
            self.engine.pending_deaf_one_fall = None
            dm = df.get("monster")
            dtile = tuple(df["tile"]) if df.get("tile") is not None else None
            if dm is not None and dtile is not None and self.engine.player is not None:
                self._dying_monster_ghost = {
                    "monster": dm,
                    "tile": dtile,
                    "flip_x": (self.engine.player.x < dtile[0]),
                    "age": 0.0,
                    "duration": 1.25,
                    "death_seed": 2525,
                    "profile_override": "quantum_disentangle",
                }
                self._defer_prompt_timer = 1.25
                self.renderer.snap_to_player(self.engine, combat_tile=dtile)

        has_portal_warp = any(
            isinstance(e, AudioEvent) and e.channel == "sfx" and e.track_id == "portal_warp"
            for e in res.events
        )
        is_portal_to_town = (
            (self._town_portal_fx is not None and self._town_portal_fx.get("direction") == "to_town")
            or has_portal_warp
        )

        for ev in res.events:
            if isinstance(ev, AudioEvent):
                if ev.channel == "music":
                    if self._queen_demise_fx is not None and ev.track_id == "final_victory":
                        # Hold final_victory.ogg until Act IV Companion Rally after the 4.90s demise SFX + stillness!
                        self._queen_demise_fx["deferred_music"] = ev
                        continue
                    if ev.track_id == "town" and is_portal_to_town:
                        # Stop dungeon music while the portal warp SFX plays; start Fieldenberg music 1.5s after arriving in town
                        self.audio.stop_music()
                        self._pending_town_music = None
                        if self._town_portal_fx is not None:
                            self._town_portal_fx["deferred_music"] = ev
                        else:
                            warp_dur = max(1.25, min(1.65, self.audio.sfx_duration("portal_warp", default=1.45)))
                            self._pending_town_music = [warp_dur + 1.5, ev]
                        continue
                    # Any other explicit music switch cancels any stale post-portal town music countdown
                    self._pending_town_music = None
                if ev.channel == "sfx" and ev.track_id == "wall_bump":
                    if self._wall_bump_sfx_cd > 0.0:
                        continue
                    self._wall_bump_sfx_cd = 0.34
                if (
                    ev.channel == "sfx"
                    and ev.track_id == "elevator_hoist"
                    and self.engine.mode != GameMode.CUTSCENE
                    and self.engine.floor is not None
                ):
                    dur = max(1.65, min(2.45, self.audio.sfx_duration("elevator_hoist", default=2.05)))
                    self._stairs_transition = {
                        "age": 0.0,
                        "duration": dur,
                        "direction": "ascend",
                        "transition_kind": "elevator_ascend",
                        "depth": int(self.engine.floor.level),
                        "floor_name": f"{self.engine.floor.name} — Concealed Iron Grate",
                    }
                    self._clear_held_movement()
                    self.path_queue.clear()
                if (
                    ev.channel == "sfx"
                    and ev.track_id == "pit_rappel"
                    and self.engine.mode != GameMode.CUTSCENE
                    and self.engine.floor is not None
                ):
                    dur = max(1.35, min(1.75, self.audio.sfx_duration("pit_rappel", default=1.50)))
                    self._stairs_transition = {
                        "age": 0.0,
                        "duration": dur,
                        "direction": "descend",
                        "transition_kind": "pit_rappel",
                        "depth": int(self.engine.floor.level),
                        "floor_name": str(self.engine.floor.name or "The Putrid Pit"),
                    }
                    self._clear_held_movement()
                    self.path_queue.clear()
                if (
                    ev.channel == "sfx"
                    and ev.track_id == "stairs_descend"
                    and self.engine.mode != GameMode.CUTSCENE
                ):
                    is_town_ascend = (
                        self.engine.mode == GameMode.TOWN
                        or (self.engine.player is not None and self.engine.player.in_town)
                    )
                    is_floor_ascend = any(
                        "you ascend" in str(getattr(lev, "text", "")).lower()
                        for lev in res.events
                    )
                    is_ascend = is_town_ascend or is_floor_ascend
                    transition_kind = (
                        "ascend_town"
                        if is_town_ascend
                        else ("ascend_level" if is_floor_ascend else "descend")
                    )
                    if is_town_ascend or self.engine.floor is not None:
                        dur = max(1.15, min(2.20, self.audio.sfx_duration("stairs_descend", default=1.35)))
                        self._stairs_transition = {
                            "age": 0.0,
                            "duration": dur,
                            "direction": "ascend" if is_ascend else "descend",
                            "transition_kind": transition_kind,
                            "depth": 0 if is_town_ascend else int(self.engine.floor.level),
                            "floor_name": (
                                "Returning to the Town of Fieldenberg"
                                if is_town_ascend
                                else str(self.engine.floor.name)
                            ),
                        }
                        self._clear_held_movement()
                        self.path_queue.clear()
                if ev.channel == "sfx" and ev.track_id.startswith("footstep_"):
                    # Play player footsteps immediately at light volume without delaying combat/trap SFX on the same step
                    self.audio.handle_event(ev)
                    # Trailing companions add 1–2 whisper-light staggered steps behind the hero on the exact same surface!
                    if (
                        self.engine.player is not None
                        and not self.engine.player.in_town
                        and self.engine.mode == GameMode.EXPLORING
                    ):
                        ally_count = len(self.engine.player.active_allies())
                        if ally_count > 0:
                            alt_step = (
                                ev.track_id[:-4]
                                if ev.track_id.endswith("_alt")
                                else f"{ev.track_id}_alt"
                            )
                            self._delayed_audio.append([0.10, AudioEvent("sfx", alt_step, loop=False), 0.20])
                            if ally_count >= 3:
                                self._delayed_audio.append([0.18, AudioEvent("sfx", ev.track_id, loop=False), 0.14])
                    continue
                if ev.channel == "sfx" and ev.track_id == "gold_coins" and chest_fx_dur > 0.0:
                    self._delayed_audio.append([chest_fx_dur * 0.56, ev])
                    sfx_index += 1
                    continue
                if ev.channel == "sfx" and sfx_index > 0:
                    # Stagger subsequent combat SFX (e.g. enemy counterattack / victory stinger) cleanly
                    self._delayed_audio.append([max(0.38, impact_beat + 0.06) * sfx_index if sfx_index == 1 else 0.38 * sfx_index, ev])
                else:
                    self.audio.handle_event(ev)
                if ev.channel == "sfx":
                    sfx_index += 1
            elif isinstance(ev, CombatFxEvent):
                if not ev.label and ev.amount == 0:
                    continue  # Pure visual spell cue with no floating text
                # Snapshot exact world tile NOW so even a killing blow (after active_monster clears)
                # floats up from the slain monster's actual tile rather than the player!
                if ev.target == "player":
                    tile = p_tile
                elif ev.target.startswith("ally:"):
                    aid = ev.target.split(":", 1)[1]
                    tile = ally_tiles.get(aid, p_tile)
                else:
                    tile = m_tile
                delay = first_fx_delay if fx_index == 0 else (max(0.35, impact_beat + 0.08) + 0.30 * (fx_index - 1))
                self.floating_fx.append(
                    {
                        "target": ev.target,
                        "tile": tile,
                        "label": ev.label or str(ev.amount),
                        "color": ev.color,
                        "age": -delay,
                        "ttl": 1.15,
                    }
                )
                fx_index += 1

        # Handle engine-requested UI overlays (e.g. clicking 'Consult Bestiary' at Fieldenberg's Memorial Cairn)
        if self.engine.pending_ui_action:
            ui_act = self.engine.pending_ui_action
            self.engine.pending_ui_action = None
            if ui_act == "open_bestiary":
                self._dispatch_button("open_bestiary")

        # Entering combat, prompt, cutscene, or death immediately halts queued walking & held keys!
        if res.mode not in (GameMode.EXPLORING, GameMode.TOWN):
            self.path_queue.clear()
            self._pending_town_action = None
            self._pending_dungeon_satchel = None
            self._clear_held_movement()
        now_in_town = bool(self.engine.player is not None and self.engine.player.in_town)
        if now_in_town and (
            self.engine.town.id != self.town_renderer._last_town_id or not self._last_in_town
        ):
            # Returning from the dungeon (cliffside stairs, crypt, or town portal), starting a
            # new expedition, or loading a town save snaps cleanly to the landing tile facing
            # forward away from the mountain.
            self.town_renderer.snap_to_player(self.engine, facing_dir="s")
        self._last_in_town = now_in_town
        if (
            self.engine.floor is not None
            and self.engine.floor.floor_key != self.renderer._last_floor_key
            and self._queen_demise_fx is None
        ):
            self.renderer.snap_to_player(self.engine)
        if not self._has_active_modal_buttons():
            self.modals.buttons.clear()
        if res.mode == GameMode.CUTSCENE:
            self.modals.cutscene_id_active = ""
            self.modals.cutscene_scroll = 0
            self.modals.cutscene_reached_bottom = False
            self.modals.cutscene_crawl_active = False
            self.modals.cutscene_crawl_px = 0.0
            self.modals.cutscene_crawl_max_px = 0.0
        # Crawl new Chronicle lines smoothly upward into view ONLY when new log entries actually arrive!
        if any(isinstance(ev, LogEvent) for ev in res.events):
            self.hud.notify_log_activity()

    def _finish_queen_demise_fx(self) -> None:
        """Complete the 4-act Queen Demise floor climax and hand off seamlessly into end_game with final_victory.ogg."""
        qd = self._queen_demise_fx
        self._queen_demise_fx = None
        self.renderer._locked_combat_tile = None
        if isinstance(qd, dict) and not qd.get("victory_music_started"):
            mus = qd.get("deferred_music") or AudioEvent("music", "final_victory", loop=True)
            self.audio.handle_event(mus)
        if self.engine.mode == GameMode.CUTSCENE:
            # Ensure the end_game chronicle scroll begins cleanly at line 1 once the velvet fade completes
            self.modals.cutscene_scroll_y = 0.0
            self.modals._cutscene_crawl_id = None

    def update(self, dt: float) -> None:
        """Advance constant-velocity glide, combat animations, Chronicle scroll, held/mouse/gamepad/A* movement, and VFX."""
        if self._fullscreen_notice_timer > 0.0:
            self._fullscreen_notice_timer = max(0.0, self._fullscreen_notice_timer - dt)
        if self.splash_active and self.engine.mode == GameMode.TITLE:
            self.splash.update(dt)
            return

        if self._queen_demise_fx is not None:
            from sauengard.gfx.monster_motion import QUEEN_DEMISE_VICTORY_MUSIC_AT

            if self._queen_demise_fx.get("tile") is not None:
                self.renderer._locked_combat_tile = tuple(self._queen_demise_fx["tile"])
            self._queen_demise_fx["age"] = float(self._queen_demise_fx.get("age", 0.0)) + dt
            age_q = self._queen_demise_fx["age"]
            if age_q >= QUEEN_DEMISE_VICTORY_MUSIC_AT and not self._queen_demise_fx.get("victory_music_started"):
                self._queen_demise_fx["victory_music_started"] = True
                mus = self._queen_demise_fx.get("deferred_music") or AudioEvent("music", "final_victory", loop=True)
                self.audio.handle_event(mus)
            if age_q >= float(self._queen_demise_fx.get("duration", 7.60)):
                self._finish_queen_demise_fx()
        elif self.engine.mode == GameMode.CUTSCENE:
            self.modals.update_cutscene_crawl(dt)

        if self._peewee_cutscene is not None:
            pw = self._peewee_cutscene
            pw["age"] = float(pw.get("age", 0.0)) + dt
            swing_end = float(pw.get("swing_end", 0.54))
            walk_dur = float(pw.get("walk_dur", max(0.8, float(pw.get("duration", 1.85)) - swing_end)))
            dur = float(pw.get("duration", swing_end + walk_dur + 0.30))
            if swing_end <= pw["age"] <= swing_end + walk_dur + 0.22:
                # 1:1 phase-locked footfall on EVERY left/right waddle peak!
                phase = (pw["age"] - swing_end) * 5.3 * math.pi
                step_idx = int((phase + math.pi * 0.5) / math.pi)
                if step_idx > int(pw.get("last_step_idx", -1)):
                    pw["last_step_idx"] = step_idx
                    pw["shuffle_played"] = True
                    st_x, st_y = tuple(pw.get("start_tile", (0, 0)))
                    hx, hy = tuple(pw.get("hero_tile", (st_x, st_y)))
                    ep = pw.get("escape_path") or []
                    pts = [(float(st_x), float(st_y))] + [(float(tx), float(ty)) for tx, ty in ep]
                    wt = max(0.0, min(1.0, (pw["age"] - swing_end) / max(0.25, walk_dur)))
                    segs = max(1, len(pts) - 1)
                    pf = wt * segs
                    si = min(segs - 1, int(pf))
                    sf = pf - si
                    cur_x = pts[si][0] + (pts[si + 1][0] - pts[si][0]) * sf
                    cur_y = pts[si][1] + (pts[si + 1][1] - pts[si][1]) * sf
                    dist = math.hypot(cur_x - hx, cur_y - hy)
                    dark_r = max(5.5, float(pw.get("dark_radius", 6.5)))
                    vol = max(0.10, min(0.76, 0.76 * (1.0 - dist / (dark_r + 2.8))))
                    sfx_id = "peewee_step_l" if (step_idx % 2 == 0) else "peewee_step_r"
                    self.audio.play_sfx(sfx_id, volume_scale=vol)
            if pw["age"] >= dur:
                self._peewee_cutscene = None

        if self._boss_march is not None:
            bm = self._boss_march
            bm["elapsed"] = float(bm.get("elapsed", 0.0)) + dt
            p_m = self.engine.player
            fl_m = self.engine.floor
            # Safety guard: if player/floor disappeared or level changed, unfreeze immediately!
            if p_m is None or fl_m is None or int(fl_m.level) != int(bm.get("level", fl_m.level)):
                self._boss_march = None
                self._clear_held_movement()
            else:
                path_m: list[tuple[int, int]] = bm.get("path") or []
                if path_m and bm["elapsed"] < float(bm.get("max_duration", 4.8)):
                    bm["step_timer"] = float(bm.get("step_timer", 0.0)) + dt
                    step_int = max(0.08, float(bm.get("step_interval", 0.24)))
                    while path_m and bm["step_timer"] >= step_int:
                        bm["step_timer"] -= step_int
                        nx, ny = path_m.pop(0)
                        p_m.x, p_m.y = int(nx), int(ny)
                        self.engine._update_fov()
                        try:
                            self.audio.play_sfx(self.engine._dungeon_footstep_sfx(fl_m, int(nx), int(ny)), volume_scale=0.72)
                        except Exception:
                            pass
                else:
                    # Hero reached battle position — face North & let allies step cleanly into flanking formation!
                    self.renderer.facing_dir = "n"
                    bm["settle_timer"] = float(bm.get("settle_timer", 0.0)) + dt
                    if bm["settle_timer"] >= float(bm.get("settle_duration", 0.36)) or bm["elapsed"] >= float(bm.get("max_duration", 4.8)):
                        # GUARANTEED UNFREEZE FIRST before triggering the climax encounter/cutscene!
                        self._boss_march = None
                        self._clear_held_movement()
                        self._mouse_hold_active = False
                        self._consume_result(self.engine.complete_boss_march(bm))

        if self._wall_bump_sfx_cd > 0.0:
            self._wall_bump_sfx_cd = max(0.0, self._wall_bump_sfx_cd - dt)
        if self._defer_prompt_timer > 0.0:
            self._defer_prompt_timer = max(0.0, self._defer_prompt_timer - dt)
        if self._dying_monster_ghost is not None:
            self._dying_monster_ghost["age"] += dt
            if self._dying_monster_ghost["age"] >= self._dying_monster_ghost["duration"]:
                self._dying_monster_ghost = None
        if self._stairs_transition is not None:
            self._stairs_transition["age"] += dt
            if self._stairs_transition["age"] >= self._stairs_transition["duration"]:
                self._stairs_transition = None
        if self._teleporter_fx is not None:
            self._teleporter_fx["age"] += dt
            if self._teleporter_fx["age"] >= self._teleporter_fx["duration"]:
                self._teleporter_fx = None
        if self._town_portal_fx is not None:
            self._town_portal_fx["age"] += dt
            if self._town_portal_fx["age"] >= self._town_portal_fx["duration"]:
                self._finish_town_portal_fx()
        elif self._pending_town_music is not None:
            self._pending_town_music[0] -= dt
            if self._pending_town_music[0] <= 0.0:
                mus_ev = self._pending_town_music[1]
                self._pending_town_music = None
                still_in_town = (
                    self.engine.mode == GameMode.TOWN
                    or (
                        self.engine.player is not None
                        and self.engine.player.in_town
                        and self.engine.mode == GameMode.PROMPT
                    )
                )
                if still_in_town:
                    self.audio.handle_event(mus_ev)
        if self._chest_open_fx is not None:
            self._chest_open_fx["age"] += dt
            same_floor = (
                self.engine.floor is not None
                and self.engine.floor.floor_key == self._chest_open_fx.get("floor_key")
            )
            loot_prompt_active = (
                self.engine.mode == GameMode.PROMPT
                and self.engine.current_prompt is not None
                and self.engine.current_prompt.kind in ("chest_outcome", "safe_outcome", "equip_sub", "equip_item")
            )
            if (not same_floor) or (
                self._chest_open_fx["age"] >= self._chest_open_fx["duration"] and not loot_prompt_active
            ):
                self._chest_open_fx = None
        if self._exit_unseal_fx is not None:
            same_floor = (
                self.engine.floor is not None
                and self.engine.floor.floor_key == self._exit_unseal_fx.get("floor_key")
            )
            if not same_floor:
                self._exit_unseal_fx = None
            else:
                # Hold the unseal beat until the defeated Stairway Guardian has finished collapsing
                guardian_clearing = (
                    self._dying_monster_ghost is not None
                    and self._dying_monster_ghost.get("age", 0.0)
                    < self._dying_monster_ghost.get("duration", 0.68) * 0.85
                )
                if not guardian_clearing:
                    self._exit_unseal_fx["age"] += dt
                    if self._exit_unseal_fx["age"] >= self._exit_unseal_fx["duration"]:
                        self._exit_unseal_fx = None
        if self._crimson_vanish_fx is not None:
            same_floor = (
                self.engine.floor is not None
                and self.engine.floor.floor_key == self._crimson_vanish_fx.get("floor_key")
            )
            if not same_floor:
                self._crimson_vanish_fx = None
            else:
                self._crimson_vanish_fx["age"] += dt
                if self._crimson_vanish_fx["age"] >= self._crimson_vanish_fx["duration"]:
                    self._crimson_vanish_fx = None
        if self._hero_aura_fx is not None:
            self._hero_aura_fx["age"] += dt
            if self._hero_aura_fx["age"] >= self._hero_aura_fx["duration"]:
                self._hero_aura_fx = None
        self.combat_anim.update(dt)
        in_town_view = (
            self.engine.mode == GameMode.TOWN
            or (self.engine.player is not None and self.engine.player.in_town and self.engine.mode == GameMode.PROMPT)
        )
        if in_town_view:
            leftover_dt = self.town_renderer.update(self.engine, dt)
            # Play subtle positional ambient foley (hearth, forge clink, alembic, crypt draft, raven) only while outdoors
            ambient_cues = self.town_renderer.pop_ambient_sfx()
            if (
                ambient_cues
                and self.engine.mode == GameMode.TOWN
                and not self.modals.bestiary_open
                and not self.modals.quest_log_open
                and not self.modals.system_menu_open
                and not self.modals.sandbox_open
                and not self.modals.grimoire_open
            ):
                for sfx_id, vol_scale in ambient_cues:
                    self.audio.play_sfx(sfx_id, volume_scale=vol_scale)
        else:
            leftover_dt = self.renderer.update(self.engine, dt)
            # Play whisper-quiet ambient dungeon fauna cues (rat scurry & Pit cave bat swoop) while exploring
            dungeon_ambient = self.renderer.pop_ambient_sfx()
            if (
                dungeon_ambient
                and self.engine.mode == GameMode.EXPLORING
                and self._stairs_transition is None
                and not self.modals.bestiary_open
                and not self.modals.quest_log_open
                and not self.modals.system_menu_open
                and not self.modals.sandbox_open
                and not self.modals.grimoire_open
            ):
                for sfx_id, vol_scale in dungeon_ambient:
                    self.audio.play_sfx(sfx_id, volume_scale=vol_scale)
        camp_fire_on = (
            self.engine.mode == GameMode.PROMPT
            and self.engine.current_prompt is not None
            and self.engine.current_prompt.kind == "camp_diorama"
            and str(self.engine.current_prompt.context.get("phase", "")) != "ambush"
        )
        self.audio.set_looping_sfx("camp_fire" if camp_fire_on else None, volume_scale=0.30)
        self.audio.set_music_duck(self.engine.mode == GameMode.COMBAT)
        self.hud.update(dt)

        # Fire staggered combat & trailing-companion SFX cleanly in sequence
        if self._delayed_audio:
            remaining: list[list[Any]] = []
            for item in self._delayed_audio:
                item[0] -= dt
                if item[0] <= 0.0:
                    if len(item) >= 3 and item[1].channel == "sfx":
                        self.audio.play_sfx(item[1].track_id, volume_scale=float(item[2]))
                    else:
                        self.audio.handle_event(item[1])
                else:
                    remaining.append(item)
            self._delayed_audio = remaining

        # Update floating damage/heal numbers
        if self.floating_fx:
            for fx in self.floating_fx:
                fx["age"] += dt
            self.floating_fx = [fx for fx in self.floating_fx if fx["age"] < fx["ttl"]]

        # Seamless tile-arrival-driven movement in BOTH Dungeon and navigable Fieldenberg!
        self.inventory_ui.update(dt)
        self.merchant_ui.update(dt)
        self._sync_inventory_overlay()
        can_explore = (
            self.engine.mode in (GameMode.EXPLORING, GameMode.TOWN)
            and self._stairs_transition is None
            and self._teleporter_fx is None
            and self._town_portal_fx is None
            and self._peewee_cutscene is None
            and self._boss_march is None
            and not self.modals.grimoire_open
            and not self.modals.system_menu_open
            and not self.modals.bestiary_open
            and not self.modals.quest_log_open
            and not self.modals.sandbox_open
            and not self.inventory_ui.is_open
            and not self.merchant_ui.is_open
        )
        if not can_explore:
            self._pad_last_dir = None
            self._mouse_hold_active = False
            if self._joysticks and self._queen_demise_fx is None and self._peewee_cutscene is None and self._boss_march is None:
                pad_ui_act = self._pad_menu_repeater.poll(self._joysticks, dt)
                if pad_ui_act is not None:
                    self._handle_ui_action(pad_ui_act)
            else:
                self._pad_menu_repeater.reset()
            return
        self._pad_menu_repeater.reset()

        active_renderer = self.town_renderer if self.engine.mode == GameMode.TOWN else self.renderer

        # Advance Diablo-1 point-and-hold timer while Left Mouse Button stays pressed
        if self._mouse_hold_active:
            if not pygame.mouse.get_pressed(3)[0]:
                self._mouse_hold_active = False
            else:
                self._mouse_hold_time += dt
                cur_mpos = pygame.mouse.get_pos()
                if (
                    not self._mouse_hold_moved
                    and (
                        self._mouse_hold_time >= 0.14
                        or (
                            self._mouse_press_pos is not None
                            and math.hypot(cur_mpos[0] - self._mouse_press_pos[0], cur_mpos[1] - self._mouse_press_pos[1]) >= 16.0
                        )
                    )
                ):
                    self._mouse_hold_moved = True
                    self.path_queue.clear()
                    self._pending_town_action = None
                    self._pending_dungeon_satchel = None

        # Step onto the next tile the exact frame the hero lands on tile center (0 ms gap, zero lilt!)
        if not active_renderer.is_gliding(self.engine):
            held_dir, from_pad = self._active_held_direction()
            if held_dir is not None:
                is_new_pad = from_pad and (held_dir != self._pad_last_dir)
                if from_pad:
                    self._pad_last_dir = held_dir
                if is_new_pad:
                    self._blocked_hold_dir = None
                self._step_held_direction(held_dir, is_repeat=(not is_new_pad))
                if leftover_dt > 0.0 and self.engine.mode in (GameMode.EXPLORING, GameMode.TOWN) and self._is_hero_gliding():
                    (self.town_renderer if self.engine.mode == GameMode.TOWN else self.renderer).update(self.engine, leftover_dt)
                return

            # Diablo 1 continuous point-and-hold Left Mouse Button steering
            if self._mouse_hold_active and self._mouse_hold_moved:
                cur_mpos = pygame.mouse.get_pos()
                if self.engine.mode == GameMode.EXPLORING:
                    target_tile, target_is_monster = self.renderer.pick_world_target(self.viewport, cur_mpos, self.engine)
                    if target_is_monster and target_tile is not None:
                        m_path = self.engine.compute_path_to(target_tile)
                        if m_path:
                            nx, ny = m_path[0]
                            self._blocked_hold_dir = None
                            res = self.engine.step_to_tile(nx, ny)
                            self._consume_result(res)
                            if leftover_dt > 0.0 and self.engine.mode == GameMode.EXPLORING and self.renderer.is_gliding(self.engine):
                                self.renderer.update(self.engine, leftover_dt)
                            return
                else:
                    # Pure ground-tile hold-LMB steering in Town (never snaps to or auto-enters
                    # shops, graves, NPCs, or the Town Portal; monotonic A* eliminates ping-pong).
                    p_cur = self.engine.player
                    cur_tile = self.town_renderer.screen_to_tile(self.viewport, self.engine.town, cur_mpos)
                    m_dir = self._mouse_hold_direction(cur_mpos)
                    if p_cur is not None and m_dir is not None and cur_tile is not None:
                        orig = (p_cur.town_x, p_cur.town_y)
                        st_c = p_cur.town_expansion_stage
                        ust_c = p_cur.unlocked_town_stairways
                        nav_target: tuple[int, int] | None = None
                        if self.engine.town.is_walkable(cur_tile[0], cur_tile[1], town_stage=st_c, unlocked_stairways=ust_c):
                            nav_target = cur_tile
                        else:
                            adj_walkable: list[tuple[int, tuple[int, int]]] = []
                            for adx in (-1, 0, 1):
                                for ady in (-1, 0, 1):
                                    if adx == 0 and ady == 0:
                                        continue
                                    ax, ay = cur_tile[0] + adx, cur_tile[1] + ady
                                    if self.engine.town.is_walkable(ax, ay, town_stage=st_c, unlocked_stairways=ust_c):
                                        adj_walkable.append((abs(ax - orig[0]) + abs(ay - orig[1]), (ax, ay)))
                            if adj_walkable:
                                adj_walkable.sort()
                                best_adj = adj_walkable[0][1]
                                if best_adj == orig:
                                    # Already standing right next to the blocked wall/tomb under the pointer -> rest cleanly
                                    return
                                nav_target = best_adj
                        if nav_target is not None:
                            if nav_target == orig:
                                return
                            t_path = self.engine.compute_path_to(nav_target)
                            if t_path:
                                nx, ny = t_path[0]
                                self._blocked_hold_dir = None
                                res = self.engine.step_to_town_tile(nx, ny, trigger_doors=False)
                                self._consume_result(res)
                                if leftover_dt > 0.0 and self.engine.mode == GameMode.TOWN and self.town_renderer.is_gliding(self.engine):
                                    self.town_renderer.update(self.engine, leftover_dt)
                                return
                        # Deep map-edge blocked area: pure 8-way wall slide (never mixed with A*)
                        hsx, hsy = self.town_renderer.tile_to_screen(self.viewport, self.engine.town, self.town_renderer.visual_x, self.town_renderer.visual_y)
                        hcx, hcy = hsx + self.town_renderer.ts // 2, hsy + self.town_renderer.ts // 2
                        pref_ax = "v" if abs(cur_mpos[1] - hcy) > abs(cur_mpos[0] - hcx) else "h"
                        self._step_held_direction(m_dir, is_repeat=True, prefer_axis=pref_ax)
                        if leftover_dt > 0.0 and self.engine.mode == GameMode.TOWN and self.town_renderer.is_gliding(self.engine):
                            self.town_renderer.update(self.engine, leftover_dt)
                        return
                    return
                m_dir = self._mouse_hold_direction(cur_mpos)
                if m_dir is not None:
                    # Only treat a diagonal as directly steerable if the diagonal itself is clear OR
                    # strictly one cardinal axis is open (straight wall slide). When BOTH cardinal axes
                    # are open around a 1x1 obstacle, invoke A* pathfinding to route cleanly around it.
                    if self.engine.can_step_direction(m_dir):
                        can_direct = True
                    elif m_dir in _DIAG_COMPONENTS:
                        can_v = self.engine.can_step_direction(_DIAG_COMPONENTS[m_dir][0])
                        can_h = self.engine.can_step_direction(_DIAG_COMPONENTS[m_dir][1])
                        can_direct = (can_v != can_h)
                    else:
                        can_direct = False
                    if not can_direct and target_tile is not None:
                        fallback_path = self.engine.compute_path_to(target_tile)
                        if fallback_path:
                            nx, ny = fallback_path[0]
                            self._blocked_hold_dir = None
                            res = self.engine.step_to_tile(nx, ny)
                            self._consume_result(res)
                            if leftover_dt > 0.0 and self.engine.mode == GameMode.EXPLORING and self.renderer.is_gliding(self.engine):
                                self.renderer.update(self.engine, leftover_dt)
                            return
                    # Pick natural sidestep axis toward the cursor if still sidestepping a 1x1 obstacle
                    pref_ax = "h"
                    if self.engine.player is not None:
                        hsx, hsy = self.renderer.tile_to_screen(self.viewport, self.renderer.visual_x, self.renderer.visual_y)
                        hcx, hcy = hsx + self.renderer.ts // 2, hsy + self.renderer.ts // 2
                        pref_ax = "v" if abs(cur_mpos[1] - hcy) > abs(cur_mpos[0] - hcx) else "h"
                    self._step_held_direction(m_dir, is_repeat=True, prefer_axis=pref_ax)
                    if leftover_dt > 0.0 and self.engine.mode == GameMode.EXPLORING and self.renderer.is_gliding(self.engine):
                        self.renderer.update(self.engine, leftover_dt)
                    return

            self._pad_last_dir = None
            self._blocked_hold_dir = None

            if self._buffered_tap_dir is not None:
                tap_dir = self._buffered_tap_dir
                self._buffered_tap_dir = None
                self._step_held_direction(tap_dir, is_repeat=False)
                if leftover_dt > 0.0 and self.engine.mode in (GameMode.EXPLORING, GameMode.TOWN) and self._is_hero_gliding():
                    (self.town_renderer if self.engine.mode == GameMode.TOWN else self.renderer).update(self.engine, leftover_dt)
                return

            if self.path_queue:
                nx, ny = self.path_queue.pop(0)
                if self.engine.mode == GameMode.TOWN:
                    res = self.engine.step_to_town_tile(nx, ny, trigger_doors=False)
                else:
                    res = self.engine.step_to_tile(nx, ny)
                self._consume_result(res)
                if (
                    not self.path_queue
                    and self._pending_town_action is not None
                    and self.engine.mode == GameMode.TOWN
                ):
                    act = self._pending_town_action
                    self._pending_town_action = None
                    if act == "portal":
                        if self.engine.player is not None and self.engine.player.town_portal_exists:
                            self._consume_result(self.engine.enter_dungeon())
                    else:
                        if act.startswith("critter:"):
                            cr = self.engine.town.critter_by_id(act.split(":", 1)[1])
                            if cr is not None:
                                self.town_renderer.trigger_critter_reaction(cr)
                        self._consume_result(self.engine.town_action(act))
                elif (
                    not self.path_queue
                    and self._pending_dungeon_satchel is not None
                    and self.engine.mode == GameMode.EXPLORING
                ):
                    sat_tile = self._pending_dungeon_satchel
                    self._pending_dungeon_satchel = None
                    p_arr = self.engine.player
                    if (
                        p_arr is not None
                        and sat_tile in self.engine.floor_satchels_on_floor()
                        and max(abs(sat_tile[0] - p_arr.x), abs(sat_tile[1] - p_arr.y)) <= 1
                    ):
                        _picked, _rem, evs = self.engine.pickup_floor_drop(sat_tile)
                        for ev_p in evs:
                            if isinstance(ev_p, AudioEvent):
                                self.audio.handle_event(ev_p)
                            elif isinstance(ev_p, LogEvent):
                                self.engine.log_history.append(ev_p)
                elif leftover_dt > 0.0 and self.engine.mode in (GameMode.EXPLORING, GameMode.TOWN) and self._is_hero_gliding():
                    (self.town_renderer if self.engine.mode == GameMode.TOWN else self.renderer).update(self.engine, leftover_dt)

    def _sync_inventory_overlay(self) -> None:
        """Keep `self.inventory_ui` and `self.merchant_ui` cleanly synced with engine prompts & satchels."""
        eng = self.engine
        if eng.player is None or eng.mode in (GameMode.TITLE, GameMode.CUTSCENE, GameMode.GAME_OVER, GameMode.VICTORY, GameMode.COMBAT):
            if self.inventory_ui.is_open:
                self.inventory_ui.close(eng)
            if self.merchant_ui.is_open:
                self.merchant_ui.close(eng)
            return

        if eng.mode == GameMode.PROMPT and eng.current_prompt is not None:
            pk = eng.current_prompt.kind
            if pk in ("blacksmith", "chemist", "curio_cart"):
                if self.inventory_ui.is_open:
                    self.inventory_ui.close(eng)
                # Extract the merchant's live quoted banter from the first line of prompt.body
                body_first = (eng.current_prompt.body or "").splitlines()[0] if eng.current_prompt.body else ""
                quip = ""
                if "\"" in body_first:
                    parts = body_first.split("\"")
                    if len(parts) >= 2:
                        quip = parts[1].strip()
                self.merchant_ui.open_merchant(pk, quip=quip if self.merchant_ui.merchant != pk or not self.merchant_ui.quip else "")
                return

            if self.merchant_ui.is_open:
                self.merchant_ui.close(eng)
            if pk == "equipment":
                if self.inventory_ui.mode != "gear":
                    self.inventory_ui.open_mode("gear")
                return
            if pk == "town_stash":
                if self.inventory_ui.mode != "stash":
                    self.inventory_ui.open_mode("stash")
                return
            if self.inventory_ui.is_open:
                self.inventory_ui.close(eng)
            return

        if self.merchant_ui.is_open:
            self.merchant_ui.close(eng)

        if eng.mode == GameMode.EXPLORING and eng.pending_spoils_tray is not None:
            tile = eng.pending_spoils_tray.get("tile")
            reason = str(eng.pending_spoils_tray.get("reason", ""))
            if tile is not None and eng.floor_satchels_on_floor().get(tile):
                if self.inventory_ui.mode != "satchel" or self.inventory_ui.satchel_tile != tile:
                    self.inventory_ui.open_mode("satchel", satchel_tile=tile, reason=reason)
                    self.audio.play_sfx("weapon_swap")
                return
            eng.pending_spoils_tray = None

        if self.inventory_ui.mode in ("gear", "stash"):
            self.inventory_ui.close(eng)
        elif self.inventory_ui.mode == "satchel":
            # Keep the screen open even after taking the last item so the player can keep managing Pack/Satchel!
            if self.inventory_ui.satchel_tile is None:
                self.inventory_ui.close(eng)

    def _apply_merchant_actions(self, actions: list[str]) -> None:
        """Execute UI actions emitted by `MerchantOverlay` (SFX, leave, or delegating forge/curio services)."""
        for act in actions:
            if act.startswith("sfx:"):
                self.audio.play_sfx(act.split(":", 1)[1])
            elif act == "merch_leave":
                if self.engine.mode == GameMode.PROMPT and self.engine.current_prompt is not None:
                    self._consume_result(self.engine.respond("exit"))
            elif act.startswith("prompt:"):
                pkey = act.split(":", 1)[1]
                self._consume_result(self.engine.respond(pkey))
                # Pull fresh quip from the updated prompt body (e.g. after Repair All, Liquidate, or Gossip!)
                if (
                    self.engine.mode == GameMode.PROMPT
                    and self.engine.current_prompt is not None
                    and self.engine.current_prompt.kind in ("blacksmith", "chemist", "curio_cart")
                ):
                    body_first = (self.engine.current_prompt.body or "").splitlines()[0] if self.engine.current_prompt.body else ""
                    if "\"" in body_first:
                        parts = body_first.split("\"")
                        if len(parts) >= 2:
                            self.merchant_ui.quip = parts[1].strip()
                self._sync_inventory_overlay()

    def _apply_inventory_actions(self, actions: list[str]) -> None:
        """Execute UI actions emitted by `InventoryOverlay` (SFX, consumable drink, or clean close)."""
        for act in actions:
            if act.startswith("sfx:"):
                self.audio.play_sfx(act.split(":", 1)[1])
            elif act.startswith("use_belt:"):
                try:
                    slot_idx = int(act.split(":", 1)[1])
                except ValueError:
                    slot_idx = -1
                if slot_idx >= 0:
                    reopen_gear = (
                        self.engine.mode == GameMode.PROMPT
                        and self.engine.current_prompt is not None
                        and self.engine.current_prompt.kind == "equipment"
                    )
                    if reopen_gear:
                        self._consume_result(self.engine.respond("exit"))
                    res = self.engine.use_belt_slot(slot_idx)
                    self._consume_result(res)
                    if reopen_gear and self.engine.mode == GameMode.EXPLORING:
                        self._consume_result(self.engine.open_equipment_manager())
                        self._sync_inventory_overlay()
            elif act.startswith("use_consumable:"):
                ck = act.split(":", 1)[1]
                reopen_gear = (
                    self.engine.mode == GameMode.PROMPT
                    and self.engine.current_prompt is not None
                    and self.engine.current_prompt.kind == "equipment"
                )
                if reopen_gear:
                    self._consume_result(self.engine.respond("exit"))
                res = self.engine.use_consumable(ck)
                self._consume_result(res)
                if reopen_gear and self.engine.mode == GameMode.EXPLORING:
                    self._consume_result(self.engine.open_equipment_manager())
                    self._sync_inventory_overlay()
            elif act == "close_inventory":
                if self.engine.mode == GameMode.PROMPT and self.engine.current_prompt is not None:
                    pk = self.engine.current_prompt.kind
                    if pk == "equipment":
                        self._consume_result(self.engine.respond("exit"))
                    elif pk == "town_stash":
                        self._consume_result(self.engine.respond("leave"))
                self.engine.pending_spoils_tray = None

    def _draw_fullscreen_banner(self, mouse_pos: tuple[int, int], *, on_splash: bool = False) -> None:
        """Render the immediate top-right [F11] Windowed button on Splash and brief fading F11 hint toast."""
        from sauengard.gfx.ui_theme import BORDER_GOLD, TEXT_BONE, TEXT_GOLD, TEXT_SOFT

        assert self.fonts is not None
        w, _h = self.screen.get_size()
        self._splash_fs_btn_rect = None

        if on_splash:
            lbl = "[F11] Windowed" if self.fullscreen else "[F11] Fullscreen"
            ts = self.fonts.small_bold.render(lbl, True, TEXT_GOLD)
            bw = ts.get_width() + 22
            bh = 28
            banner_r = getattr(self.splash, "_banner_rect", None)
            by = (banner_r.centery - bh // 2) if (banner_r is not None and banner_r.height >= bh + 8) else 14
            br = pygame.Rect(w - bw - 22, by, bw, bh)
            self._splash_fs_btn_rect = br
            hov = br.collidepoint(mouse_pos)
            pill = pygame.Surface(br.size, pygame.SRCALPHA)
            pill.fill((34, 28, 38, 228) if hov else (16, 14, 20, 210))
            self.screen.blit(pill, br.topleft)
            pygame.draw.rect(self.screen, TEXT_GOLD if hov else BORDER_GOLD, br, 2 if hov else 1, border_radius=5)
            self.screen.blit(ts, (br.centerx - ts.get_width() // 2, br.centery - ts.get_height() // 2))

        if self.fullscreen and self._fullscreen_notice_timer > 0.0:
            fade = min(1.0, self._fullscreen_notice_timer / 1.2)
            alpha = max(0, min(255, int(round(230 * fade))))
            if alpha > 4:
                msg = "Fullscreen — Press F11 or Alt+Enter for Windowed"
                ms = self.fonts.small.render(msg, True, TEXT_BONE if on_splash else TEXT_SOFT).convert_alpha()
                nw = ms.get_width() + 24
                nh = 26
                if on_splash:
                    art_r = getattr(self.splash, "_art_rect", None)
                    nx = w - nw - 18
                    ny = (art_r.top + 10) if (art_r is not None and art_r.height > 100) else 64
                else:
                    nx = w - nw - 14
                    ny = 46
                toast = pygame.Surface((nw, nh), pygame.SRCALPHA)
                toast.fill((14, 12, 18, int(round(212 * fade))))
                pygame.draw.rect(toast, (*BORDER_GOLD, alpha), toast.get_rect(), 1, border_radius=5)
                ms.set_alpha(alpha)
                toast.blit(ms, (12, (nh - ms.get_height()) // 2))
                self.screen.blit(toast, (nx, ny))

    def render_frame(self) -> None:
        """Render one complete frame for the current engine mode."""
        self._sync_inventory_overlay()
        w, h = self.screen.get_size()
        mouse_pos = pygame.mouse.get_pos()

        if self.engine.mode == GameMode.TITLE:
            if self.splash_active:
                self.modals.buttons.clear()
                self.splash.draw(self.screen)
                self._draw_fullscreen_banner(mouse_pos, on_splash=True)
                pygame.display.flip()
                return
            self.modals.draw_title_screen(
                self.screen,
                self.engine,
                muted=self.audio.muted,
                fullscreen=self.fullscreen,
                mouse_pos=mouse_pos,
            )
            if self.modals.bestiary_open:
                self.modals.draw_bestiary(self.screen, self.engine, mouse_pos)
            elif self.modals.system_menu_open:
                self.modals.draw_system_menu(
                    self.screen,
                    self.screen.get_rect(),
                    self.engine,
                    fullscreen=self.fullscreen,
                    mouse_pos=mouse_pos,
                    music_volume=self.audio.music_volume,
                    sfx_volume=self.audio.sfx_volume,
                    muted=self.audio.muted,
                    title_mode=True,
                )
            self._draw_fullscreen_banner(mouse_pos, on_splash=False)
            pygame.display.flip()
            return

        if self.engine.mode == GameMode.CUTSCENE and self.engine.current_cutscene is not None and self._queen_demise_fx is None:
            self.modals.draw_cutscene(self.screen, self.engine.current_cutscene, mouse_pos)
            self._draw_fullscreen_banner(mouse_pos, on_splash=False)
            pygame.display.flip()
            return

        if self.engine.mode in (GameMode.GAME_OVER, GameMode.VICTORY):
            self._draw_end_screen(mouse_pos)
            self._draw_fullscreen_banner(mouse_pos, on_splash=False)
            pygame.display.flip()
            return

        # Standard HUD layout (Town, Exploring, Combat, Prompt, or live Queen Demise Climax)
        loc_override: str | None = None
        if self._queen_demise_fx is not None and self.engine.floor is not None and self.engine.player is not None:
            loc_override = f"{self.engine.floor.name}  ({self.engine.player.x}, {self.engine.player.y})"
        in_climax_lair = bool(
            self.engine.floor is not None
            and not self.engine.floor.is_pit
            and self.engine.floor.level in (20, 24, 25, 26)
            and (self.engine.player is None or not self.engine.player.in_town)
        )
        in_climax_scene = (
            in_climax_lair
            or self._boss_march is not None
            or self._queen_demise_fx is not None
            or self._crimson_vanish_fx is not None
        )
        self.viewport = self.hud.draw(
            self.screen,
            w,
            h,
            self.engine,
            muted=self.audio.muted,
            show_automap=(self.show_automap and not in_climax_scene and not self.town_renderer.is_celebrating),
            fullscreen=self.fullscreen,
            menu_open=self.modals.system_menu_open,
            quest_log_open=self.modals.quest_log_open,
            inventory_open=self.inventory_ui.is_open,
            combat_focus_action=(
                self._valid_combat_focus_action()
                if (
                    self.engine.mode == GameMode.COMBAT
                    and not self.modals.grimoire_open
                    and not self.modals.system_menu_open
                    and not self.modals.quest_log_open
                    and not self.modals.bestiary_open
                )
                else None
            ),
            mouse_pos=mouse_pos,
            location_override=loc_override,
        )

        if self._queen_demise_fx is None and (
            self.engine.mode == GameMode.TOWN
            or (self.engine.player and self.engine.player.in_town and self.engine.mode == GameMode.PROMPT)
        ):
            self.modals.buttons.clear()
            town_overlay_open = (
                self.engine.mode == GameMode.PROMPT
                or self.modals.bestiary_open
                or self.modals.quest_log_open
                or self.modals.sandbox_open
                or self.modals.system_menu_open
                or self.modals.grimoire_open
                or self.inventory_ui.is_open
            )
            active_town_view = (self.engine.mode == GameMode.TOWN and not town_overlay_open)
            if active_town_view and not self._was_in_town_view:
                # Never auto-expand a building sign on the first frame entering Town until the mouse moves
                self._town_hover_armed = False
            self._was_in_town_view = active_town_view
            hover_info = (
                self.town_renderer.pick_town_target(self.viewport, mouse_pos, self.engine)
                if (active_town_view and self._town_hover_armed)
                else (None, "none", None)
            )
            self.town_renderer.draw(
                self.screen,
                self.viewport,
                self.engine,
                mouse_pos=mouse_pos,
                path_queue=self.path_queue if self.engine.mode == GameMode.TOWN else None,
                hover_info=hover_info,
                hero_aura_fx=self._hero_aura_fx,
                show_automap=(
                    self.show_automap
                    and not town_overlay_open
                    and not self.town_renderer.is_celebrating
                    and self._town_portal_fx is None
                ),
                suppress_live_portal=(self._town_portal_fx is not None),
            )
            if not town_overlay_open:
                self.hud.draw_location_banner(self.screen, self.viewport, self.engine)
        else:
            self._was_in_town_view = False
            # Clear stale buttons from prior prompts/menus so invisible ghost hitboxes NEVER swallow dungeon clicks!
            self.modals.buttons.clear()
            hover_tile, hover_is_monster = self.renderer.pick_world_target(self.viewport, mouse_pos, self.engine)
            # Only show the yellow floor-tile target square from a standstill (hide while holding LMB or moving!)
            lmb_held = self._mouse_hold_active or bool(pygame.mouse.get_pressed(3)[0])
            is_moving = (
                self.renderer.is_gliding(self.engine)
                or bool(self.path_queue)
                or bool(self._held_move_keys)
            )
            if self._queen_demise_fx is not None or (not hover_is_monster and (lmb_held or is_moving)):
                hover_tile = None
            self.renderer.draw(
                self.screen,
                self.viewport,
                self.engine,
                path_queue=self.path_queue,
                hover_tile=hover_tile,
                hover_is_monster=hover_is_monster,
                show_automap=(self.show_automap and not in_climax_scene),
                floating_fx=self.floating_fx,
                combat_anim=self.combat_anim,
                dying_monster=self._dying_monster_ghost,
                chest_open_fx=self._chest_open_fx,
                exit_unseal_fx=self._exit_unseal_fx,
                hero_aura_fx=self._hero_aura_fx,
                crimson_vanish_fx=self._crimson_vanish_fx,
                queen_demise_fx=self._queen_demise_fx,
                peewee_cutscene=self._peewee_cutscene,
            )
            prompt_overlay_visible = (
                self.engine.mode == GameMode.PROMPT
                and self.engine.current_prompt is not None
                and self._defer_prompt_timer <= 0.0
                and not self.modals.bestiary_open
                and not self.modals.quest_log_open
                and not self.modals.sandbox_open
                and not self.modals.system_menu_open
                and not self.modals.grimoire_open
            )
            if not prompt_overlay_visible and not self.modals.quest_log_open and not self.inventory_ui.is_open and self._queen_demise_fx is None:
                self.hud.draw_location_banner(self.screen, self.viewport, self.engine)

        # Eerie pulsing peripheral vignette around the viewport while Poisoned and/or Necrotic
        if self._queen_demise_fx is None:
            self.hud.draw_affliction_vignette(self.screen, self.viewport, self.engine)
            if self._boss_march is not None:
                bm_el = float(self._boss_march.get("elapsed", 0.0))
                bar_t = min(1.0, bm_el / 0.28)
                bar_h = max(18, int(round(30 * bar_t)))
                bar_s = pygame.Surface((self.viewport.width, bar_h), pygame.SRCALPHA)
                bar_s.fill((6, 5, 10, int(round(205 * bar_t))))
                self.screen.blit(bar_s, (self.viewport.left, self.viewport.top))
                self.screen.blit(bar_s, (self.viewport.left, self.viewport.bottom - bar_h))
                cap = str(self._boss_march.get("caption", "") or "")
                if cap and bar_t > 0.35:
                    cap_s = self.fonts.small_bold.render(cap, True, (232, 206, 146))
                    self.screen.blit(
                        cap_s,
                        (
                            self.viewport.centerx - cap_s.get_width() // 2,
                            self.viewport.bottom - bar_h + (bar_h - cap_s.get_height()) // 2,
                        ),
                    )

        # Gameplay overlays anchor cleanly inside self.viewport so the Hero Sheet & Chronicle Log stay visible!
        self.modals.last_bottom_dock_h = 0
        if self.modals.bestiary_open:
            self.modals.draw_bestiary(self.screen, self.engine, mouse_pos)
        elif self.modals.sandbox_open:
            self.modals.draw_playtest_sandbox(self.screen, self.viewport, self.engine, mouse_pos)
        elif self.modals.system_menu_open:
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
        elif self.modals.quest_log_open:
            self.modals.draw_quest_journal(self.screen, self.viewport, self.engine, mouse_pos)
        elif self.modals.grimoire_open:
            self.modals.draw_grimoire(self.screen, self.viewport, self.engine, mouse_pos)
        elif self.inventory_ui.is_open:
            self.inventory_ui.draw(self.screen, self.viewport, self.engine, mouse_pos)
        elif self.merchant_ui.is_open:
            self.merchant_ui.draw(self.screen, self.viewport, self.engine, mouse_pos)
        elif (
            self.engine.mode == GameMode.PROMPT
            and self.engine.current_prompt is not None
            and (
                self._defer_prompt_timer <= 0.0
                or self.engine.current_prompt.kind not in (
                    "combat_victory",
                    "combat_beat",
                    "chest_outcome",
                    "safe_outcome",
                    "crimson_ghost_event",
                    "crimson_ghost_reward",
                )
            )
        ):
            self.modals.draw_prompt(
                self.screen,
                self.viewport,
                self.engine.current_prompt,
                mouse_pos,
                player=self.engine.player,
            )
        elif self._town_portal_fx is not None:
            self._draw_town_portal_fx(self.viewport)
        elif self._teleporter_fx is not None:
            self._draw_teleporter_fx(self.viewport)
        elif self._stairs_transition is not None:
            self._draw_stairs_transition(self.viewport)

        dock_h_for_cam = self.modals.last_bottom_dock_h
        if (
            self.engine.mode == GameMode.PROMPT
            and self.engine.current_prompt is not None
            and self.engine.current_prompt.kind in ("chest_outcome", "safe_outcome", "outcome")
        ):
            dock_h_for_cam = 0
        self.renderer.set_dock_offset(dock_h_for_cam)
        self._draw_fullscreen_banner(mouse_pos, on_splash=False)
        pygame.display.flip()

    def _draw_teleporter_fx(self, viewport: pygame.Rect) -> None:
        """Render the 2-phase Quantum Teleporter vortex (departure ignition -> dimensional flash -> arrival implosion)."""
        from sauengard.gfx.ui_theme import BLOOD_BRIGHT, BORDER_GOLD, QUANTUM_BRIGHT, TEXT_GOLD, draw_text_shadow

        tfx = self._teleporter_fx
        if tfx is None:
            return
        age = float(tfx.get("age", 0.0))
        dur = max(0.35, float(tfx.get("duration", 1.30)))
        u = max(0.0, min(1.0, age / dur))
        delta = int(tfx.get("level_delta", 0))
        to_lvl = int(tfx.get("to_level", 1))

        # Anchor vortex right over the hero's center on screen (fallback to viewport center)
        if self.engine.player is not None:
            hx, hy = self.renderer.tile_to_screen(viewport, self.renderer.visual_x, self.renderer.visual_y)
            cx = hx + self.renderer.ts // 2
            cy = hy + self.renderer.ts // 2
        else:
            cx, cy = viewport.centerx, viewport.centery

        ov = pygame.Surface(viewport.size, pygame.SRCALPHA)
        lcx, lcy = cx - viewport.x, cy - viewport.y

        # Primary palette: crimson-violet if dragged deeper, cyan-violet if flung upward, royal violet-gold on same floor
        if delta > 0:
            ring_col = (232, 72, 132)
            arc_col = (255, 138, 178)
            flash_col = (242, 175, 220)
            banner_txt = f"QUANTUM RIFT — DRAGGED DEEPER TO DEPTH {to_lvl}!"
            banner_col = BLOOD_BRIGHT
        elif delta < 0:
            ring_col = (94, 212, 248)
            arc_col = (182, 242, 255)
            flash_col = (196, 244, 255)
            banner_txt = f"QUANTUM RIFT — FLUNG UPWARD TO DEPTH {to_lvl}!"
            banner_col = (146, 234, 255)
        else:
            ring_col = (182, 108, 255)
            arc_col = (224, 186, 255)
            flash_col = (232, 206, 255)
            banner_txt = "QUANTUM TELEPORTER TRIGGERED!"
            banner_col = QUANTUM_BRIGHT

        # Subtle dark atmospheric dim so the glowing rift pops dramatically
        dim_a = int(148 * math.sin(u * math.pi))
        ov.fill((8, 4, 16, max(0, min(180, dim_a))))

        if u < 0.54:
            # Phase 1: Departure — expanding ignited rune circles & spiraling rising energy arcs
            p1 = u / 0.54
            for ri in range(3):
                rp = max(0.0, min(1.0, (p1 - ri * 0.12) / 0.88))
                if rp <= 0.0:
                    continue
                rad_x = int(28 + 118 * rp)
                rad_y = max(12, int(rad_x * 0.48))
                a = int(225 * (1.0 - rp * 0.35))
                pygame.draw.ellipse(ov, (*ring_col, a), (lcx - rad_x, lcy - rad_y + 12, rad_x * 2, rad_y * 2), 3)
            # Spiraling vertical Quantum vortex ribbons
            for ai in range(4):
                ang0 = p1 * 11.0 + ai * (math.tau / 4.0)
                pts: list[tuple[int, int]] = []
                for s in range(9):
                    tf = s / 8.0
                    ang = ang0 + tf * 2.4
                    rx = (52 - 22 * tf) * (1.0 - 0.35 * p1)
                    px = int(lcx + math.cos(ang) * rx)
                    py = int(lcy + 26 - tf * (115 + 65 * p1))
                    pts.append((px, py))
                pygame.draw.lines(ov, (*arc_col, int(215 * p1)), False, pts, 3)
            # Rising particle motes
            for mi in range(18):
                ang = mi * (math.tau / 18.0) + p1 * 4.2
                rad = 18 + 44 * (1.0 - p1 * 0.4)
                mx = int(lcx + math.cos(ang) * rad)
                my = int(lcy + 18 - p1 * (90 + (mi % 5) * 28))
                pygame.draw.circle(ov, (*flash_col, int(220 * p1)), (mx, my), 3 if mi % 2 == 0 else 2)
        else:
            # Phase 2: Arrival — reverse implosion shockwave rings converging & scattering sparks
            p2 = (u - 0.54) / 0.46
            fade = max(0.0, 1.0 - p2)
            for ri in range(3):
                rp = max(0.0, min(1.0, p2 + ri * 0.14))
                rad = max(8, int(145 * (1.0 - rp) + 18))
                a = int(215 * fade)
                pygame.draw.circle(ov, (*ring_col, a), (lcx, lcy), rad, 3)
            for mi in range(16):
                ang = mi * (math.tau / 16.0) - p2 * 3.0
                dist = 18 + p2 * (110 + (mi % 4) * 22)
                mx = int(lcx + math.cos(ang) * dist)
                my = int(lcy + math.sin(ang) * dist * 0.72)
                pygame.draw.circle(ov, (*arc_col, int(210 * fade)), (mx, my), 3 if mi % 3 == 0 else 2)

        # Blinding violet-white dimensional flash peak bridging Departure -> Arrival
        flash_dist = abs(u - 0.52)
        if flash_dist < 0.18:
            fu = 1.0 - (flash_dist / 0.18)
            fa = int(205 * (fu ** 1.4))
            flash_s = pygame.Surface(viewport.size, pygame.SRCALPHA)
            flash_s.fill((*flash_col, max(0, min(225, fa))))
            ov.blit(flash_s, (0, 0))

        self.screen.blit(ov, viewport.topleft)

        # Unmissable animated banner across upper-middle viewport during the warp
        if 0.12 <= u <= 0.94:
            bw_surf = self.fonts.heading.render(banner_txt, True, banner_col)
            pad_w = bw_surf.get_width() + 44
            bar_r = pygame.Rect(viewport.centerx - pad_w // 2, viewport.y + 52, pad_w, 42)
            bar_ov = pygame.Surface(bar_r.size, pygame.SRCALPHA)
            bar_ov.fill((14, 8, 22, 218))
            pygame.draw.rect(bar_ov, (*BORDER_GOLD, 235), bar_ov.get_rect(), 2, border_radius=4)
            self.screen.blit(bar_ov, bar_r.topleft)
            draw_text_shadow(
                self.screen,
                self.fonts.heading,
                banner_txt,
                banner_col if delta != 0 else TEXT_GOLD,
                (bar_r.centerx - bw_surf.get_width() // 2, bar_r.centery - bw_surf.get_height() // 2),
            )

    def _draw_town_portal_fx(self, viewport: pygame.Rect) -> None:
        """Render a 4-phase Quantum Wyrd-purple Town Portal animation (ignition, doorway tear, threshold flash, arrival)."""
        from sauengard.gfx.portal_vfx import (
            _blur_fast,
            draw_ground_rune_circle,
            draw_radial_threshold_burst,
            draw_soft_ember,
            draw_volumetric_portal_rift,
        )
        from sauengard.gfx.ui_theme import BORDER_GOLD, TEXT_GOLD, draw_ornate_medieval_frame, draw_text_shadow

        pt = self._town_portal_fx
        if pt is None:
            return
        age = float(pt.get("age", 0.0))
        dur = max(0.55, float(pt.get("duration", 1.55)))
        u = max(0.0, min(1.0, age / dur))
        direction = str(pt.get("direction", "to_town"))
        level = int(pt.get("level", 1))
        in_pit = bool(pt.get("in_pit", False))
        forced = bool(pt.get("forced", False))
        from_bg = pt.get("from_bg")

        # Phase 1-2 (u < 0.54) show the captured departure scene; Phase 3-4 (u >= 0.54) reveal the live destination!
        cross_u = 0.54
        if u < cross_u and isinstance(from_bg, pygame.Surface):
            if from_bg.get_size() == viewport.size:
                self.screen.blit(from_bg, viewport.topleft)
            else:
                self.screen.blit(pygame.transform.smoothscale(from_bg, viewport.size), viewport.topleft)

        # Anchor portal cleanly over the hero or Fieldenberg's carved granite rune dais (matching standing doorway height!)
        ts_ref = self.town_renderer.ts if direction == "to_town" else self.renderer.ts
        if direction == "to_dungeon" and u >= cross_u and self.engine.player is not None and self.engine.floor is not None:
            hx, hy = self.renderer.tile_to_screen(viewport, self.renderer.visual_x, self.renderer.visual_y)
            cx = hx + self.renderer.ts // 2
            cy = hy + self.renderer.ts // 2 - int(round(self.renderer.ts * 0.28))
        elif direction == "to_town" and u >= cross_u and self.engine.player is not None:
            ptx, pty = self.engine.town.portal_tile
            px, py = self.town_renderer.tile_to_screen(viewport, self.engine.town, ptx, pty)
            cx = px + self.town_renderer.ts // 2
            cy = py + self.town_renderer.ts // 2 - int(round(self.town_renderer.ts * 0.38))
        else:
            cx, cy = viewport.centerx, viewport.centery - 6

        vozz_victory = bool(pt.get("vozzbozz_victory_portal", False))
        close_in_town = bool(pt.get("close_in_town", False))
        if vozz_victory:
            palette = "wyrd"
            if u < cross_u:
                banner_txt = "VOZZBOZZ'S TOWN PORTAL — STEPPING HOME TO FIELDENBERG"
            elif u < 0.78:
                banner_txt = "THE FELLOWSHIP EMERGES IN FIELDENBERG SQUARE"
            else:
                banner_txt = "VOZZBOZZ'S PORTAL SEALS SHUT BEHIND THE HEROES"
            banner_col = (248, 214, 146)
            spark_rgb = (224, 168, 255)
            veil_rgb = (14, 6, 26)
        elif forced:
            palette = "violet"
            banner_txt = "QUANTUM PORTAL — PULLED TO FIELDENBERG"
            banner_col = (248, 152, 224)
            spark_rgb = (244, 128, 212)
            veil_rgb = (22, 5, 18)
        elif direction == "to_town":
            palette = "wyrd"
            banner_txt = "TOWN PORTAL — RETURNING TO FIELDENBERG"
            banner_col = (218, 174, 255)
            spark_rgb = (204, 140, 255)
            veil_rgb = (12, 5, 24)
        else:
            palette = "return"
            dest_lbl = f"THE PIT (BELOW DEPTH {level})" if in_pit else f"DEPTH {level}"
            banner_txt = f"TOWN PORTAL — RE-ENTERING {dest_lbl}"
            banner_col = (206, 178, 255)
            spark_rgb = (188, 142, 255)
            veil_rgb = (10, 6, 26)

        prev_clip = self.screen.get_clip()
        self.screen.set_clip(viewport)

        # Atmospheric Wyrd twilight veil (reuses cached scratch surface — zero per-frame alloc!)
        dim_a = int(round(108 * (math.sin(u * math.pi) ** 0.85)))
        if dim_a > 4:
            veil = self._portal_veil_surf
            if veil is None or veil.get_size() != viewport.size:
                veil = pygame.Surface(viewport.size, pygame.SRCALPHA)
                self._portal_veil_surf = veil
            veil.fill((*veil_rgb, max(0, min(140, dim_a))))
            self.screen.blit(veil, viewport.topleft)

        # Hero-proportioned doorway dimensions (~1.5-2 heads taller than Male Hero, subtle ~14% cast swell — zero giant surge!)
        end_rx = max(20, int(round(ts_ref * 0.42)) & ~1)
        end_ry = max(32, int(round(ts_ref * 0.68)) & ~1)
        peak_rx = max(end_rx + 3, int(round(end_rx * 1.16)) & ~1)
        peak_ry = max(end_ry + 4, int(round(end_ry * 1.14)) & ~1)
        mid_rx = max(10, int(round(end_rx * 0.56)))

        # 4-Phase doorway envelope:
        # 1. Ignition & vertical seam tear to doorway height (0.00 -> 0.20)
        # 2. Doorway widening with subtle ~14% energetic swell (0.20 -> 0.54)
        # 3. Radial threshold flash + doorway shockwave (0.46 -> 0.68)
        # 4. Seamless settle onto Fieldenberg's dais / close behind hero in dungeon or victory return (0.54 -> 1.00)
        if u < 0.20:
            p1 = u / 0.20
            ease_h = 1.0 - (1.0 - p1) ** 2.3
            rx = max(3, int(round(3 + (mid_rx - 3) * (p1 ** 1.5))))
            ry = max(10, int(round(10 + (end_ry - 10) * ease_h)))
            intensity = min(1.0, 0.40 + 0.60 * p1)
            ground_k = p1
            spin_mult = 1.15 + 0.55 * p1
            flame_scale = 0.90 + 0.14 * p1
        elif u < cross_u:
            p2 = (u - 0.20) / (cross_u - 0.20)
            ease_w = 1.0 - (1.0 - p2) ** 2.0
            rx = int(round(mid_rx + (peak_rx - mid_rx) * ease_w))
            ry = int(round(end_ry + (peak_ry - end_ry) * math.sin(p2 * math.pi * 0.5)))
            intensity = 1.0
            ground_k = 1.0
            spin_mult = 1.7 + 0.7 * p2
            flame_scale = 1.04 + 0.08 * math.sin(p2 * math.pi * 0.5)
        else:
            p4 = (u - cross_u) / (1.0 - cross_u)
            ease_c = max(0.0, 1.0 - (p4 ** 1.45))
            if direction == "to_town" and close_in_town:
                # Hold open while the heroes emerge in town (p4 < 0.48), then visibly contract & snap shut!
                if p4 < 0.48:
                    settle_k = p4 / 0.48
                    rx = max(end_rx, int(round(peak_rx - (peak_rx - end_rx) * settle_k)))
                    ry = max(end_ry, int(round(peak_ry - (peak_ry - end_ry) * settle_k)))
                    intensity = 1.0
                    flame_scale = 1.04 - 0.08 * settle_k
                    spin_mult = 1.8 - 0.6 * settle_k
                else:
                    shut_k = (p4 - 0.48) / 0.52
                    shut_ease = max(0.0, 1.0 - (shut_k ** 1.55))
                    rx = max(2, int(round(end_rx * shut_ease)))
                    ry = max(6, int(round(end_ry * (shut_ease ** 0.75))))
                    intensity = max(0.0, 1.0 - shut_k * 0.96)
                    flame_scale = max(0.65, 0.96 * shut_ease)
                    spin_mult = 1.2 + 1.4 * shut_k
            elif direction == "to_town":
                # Regular town return: settle seamlessly into Fieldenberg's exact standing portal size & intensity!
                rx = max(end_rx, int(round(end_rx + (peak_rx - end_rx) * ease_c)))
                ry = max(end_ry, int(round(end_ry + (peak_ry - end_ry) * ease_c)))
                intensity = 1.0
                flame_scale = 0.96 + (1.12 - 0.96) * ease_c
                spin_mult = 1.0 + 1.1 * ease_c
            else:
                rx = max(2, int(round(peak_rx * ease_c)))
                ry = max(8, int(round(peak_ry * ease_c)))
                intensity = max(0.0, 1.0 - p4 * 0.94)
                flame_scale = max(0.75, 1.12 * ease_c)
                spin_mult = 2.1 - 0.9 * p4
            ground_k = max(0.0, 1.0 - p4 * 1.25)

        # 1. Rotating occult scroll-gold & Wyrd-purple rune circle beneath the doorway
        foot_y = cy + ry + 6
        if ground_k > 0.03:
            grx = max(24, int(round((rx + 20) * (0.78 + 0.28 * ground_k))))
            gry = max(11, int(round(grx * 0.44)))
            draw_ground_rune_circle(
                self.screen,
                cx,
                min(viewport.bottom - 16, foot_y),
                grx,
                gry,
                age,
                ground_k,
                palette=palette,
            )

        # 2. Phase 1-2 inward-pulling Wyrd stardust trails (soft feathered ember comets — zero hard stick lines, zero full-screen surface!)
        if 0.08 <= u < cross_u + 0.06:
            pull_k = math.sin(min(1.0, (u - 0.08) / (cross_u - 0.02)) * math.pi)
            if pull_k > 0.05:
                for si in range(14):
                    ang = si * (math.tau / 14.0) + age * (0.9 if si % 2 == 0 else -0.7)
                    sp_ph = (age * 1.9 + si * 0.19) % 1.0
                    d_head = (1.0 - sp_ph) * 76.0 + 18.0
                    sa = max(0, min(255, int(round(math.sin(sp_ph * math.pi) * 185 * pull_k))))
                    if sa <= 12:
                        continue
                    rgb_s = (248, 214, 146) if si % 3 == 0 else spark_rgb
                    ca, sa_ang = math.cos(ang) * 0.85, math.sin(ang) * 1.08
                    for step_i, (off_d, rad_b, a_mul) in enumerate(((0.0, 4, 1.0), (8.0, 3, 0.62), (16.0, 2, 0.34))):
                        dd = d_head + off_d
                        bx = cx + int(round(ca * dd))
                        by = cy + int(round(sa_ang * dd))
                        draw_soft_ember(self.screen, bx, by, rgb_s, rad_b, int(sa * a_mul))

        # 3. Main volumetric Quantum Wyrd-purple doorway
        if intensity > 0.03:
            draw_volumetric_portal_rift(
                self.screen,
                self.assets,
                cx,
                cy,
                rx,
                ry,
                age,
                intensity=intensity,
                palette=palette,
                hovered=False,
                flame_scale=flame_scale,
                spin_mult=spin_mult,
            )

        # Phase 1 razor-bright vertical ignition seam core (0.00 -> 0.24)
        if u < 0.24:
            seam_k = math.sin((u / 0.24) * math.pi)
            seam_h = max(14, int(round(ry * 1.06)))
            seam_s = pygame.Surface((28, seam_h * 2 + 12), pygame.SRCALPHA)
            scx, scy = 14, seam_h + 6
            pygame.draw.line(seam_s, (*spark_rgb, int(155 * seam_k)), (scx, scy - seam_h), (scx, scy + seam_h), 7)
            pygame.draw.line(seam_s, (248, 238, 255, int(238 * seam_k)), (scx, scy - seam_h + 3), (scx, scy + seam_h - 3), 2)
            seam_s = _blur_fast(seam_s, 2)
            self.screen.blit(seam_s, (cx - scx, cy - scy), special_flags=pygame.BLEND_RGBA_ADD)

        # 4. Phase 4 organic soft-glowing arrival embers drifting gently outward & upward
        if u >= cross_u:
            p4 = (u - cross_u) / (1.0 - cross_u)
            fade = max(0.0, (1.0 - p4) ** 1.15)
            golden_angle = 2.399963229728653
            for si in range(16):
                ang = si * golden_angle - p4 * (0.9 + (si % 3) * 0.25)
                speed_k = 0.55 + ((si * 37) % 100) / 115.0
                dist = 14.0 + (p4 ** 0.72) * (74.0 * speed_k)
                sx_m = cx + int(round(math.cos(ang) * dist * 0.88))
                sy_m = cy + int(round(math.sin(ang) * dist * 1.02 - p4 * (24.0 + (si % 5) * 9.0)))
                ea = max(0, min(255, int(round((170 + (si % 3) * 26) * fade))))
                if ea > 10:
                    rgb_e = (248, 214, 146) if si % 3 == 0 else spark_rgb
                    rad_e = 4 if si % 4 == 0 else 3
                    draw_soft_ember(self.screen, sx_m, sy_m, rgb_e, rad_e, ea)

        # 5. Feathered radial light threshold burst + doorway shockwave ripple at crossing (u ~= 0.54)
        burst_dist = abs(u - cross_u)
        burst_u = max(0.0, 1.0 - (burst_dist / 0.14)) if burst_dist < 0.14 else 0.0
        shock_u = ((u - (cross_u - 0.02)) / 0.36) if u >= (cross_u - 0.02) else 0.0
        if burst_u > 0.01 or (0.0 < shock_u < 1.0):
            draw_radial_threshold_burst(
                self.screen,
                viewport,
                cx,
                cy,
                burst_u,
                shock_u,
                palette=palette,
            )

        self.screen.set_clip(prev_clip)

        # 6. Ornate medieval destination banner with smooth alpha fade-in / fade-out (cached per warp text!)
        if 0.06 <= u <= 0.96:
            if u < 0.18:
                b_alpha = (u - 0.06) / 0.12
            elif u > 0.84:
                b_alpha = (0.96 - u) / 0.12
            else:
                b_alpha = 1.0
            b_alpha = max(0.0, min(1.0, b_alpha))
            txt_col = banner_col if direction == "to_town" or forced else TEXT_GOLD
            banner_key = (banner_txt, txt_col, viewport.width)
            cached_banner = pt.get("_banner_cache")
            if cached_banner is None or cached_banner[0] != banner_key:
                bw_surf = self.fonts.heading.render(banner_txt, True, banner_col)
                pad_w = min(viewport.width - 40, bw_surf.get_width() + 52)
                bar_surf = pygame.Surface((pad_w, 44), pygame.SRCALPHA)
                local_r = pygame.Rect(0, 0, pad_w, 44)
                draw_ornate_medieval_frame(
                    bar_surf,
                    local_r,
                    bg=(14, 10, 26),
                    alpha=228,
                    border_gold=BORDER_GOLD,
                    rim=10,
                    show_crest=False,
                )
                draw_text_shadow(
                    bar_surf,
                    self.fonts.heading,
                    banner_txt,
                    txt_col,
                    (local_r.centerx - bw_surf.get_width() // 2, local_r.centery - bw_surf.get_height() // 2),
                )
                pt["_banner_cache"] = (banner_key, bar_surf)
            else:
                bar_surf = cached_banner[1]
            bar_x = viewport.centerx - bar_surf.get_width() // 2
            bar_surf.set_alpha(int(round(255 * b_alpha)))
            self.screen.blit(bar_surf, (bar_x, viewport.y + 30))
            bar_surf.set_alpha(255)

    def _draw_stairs_transition(self, viewport: pygame.Rect) -> None:
        """Render an Eye of the Beholder-style animated straight staircase cutscene synced to stairs_descend.ogg."""
        from sauengard.gfx.ui_theme import BORDER_GOLD, TEXT_BONE, TEXT_GOLD, TEXT_MUTED, draw_ornate_medieval_frame, draw_text_shadow

        st = self._stairs_transition
        if st is None:
            return
        age = float(st.get("age", 0.0))
        dur = max(0.25, float(st.get("duration", 1.35)))
        u = max(0.0, min(1.0, age / dur))

        # Smooth fade-in (0..0.14) and seamless fade-out onto the new dungeon floor (0.80..1.00)
        if u < 0.14:
            alpha_f = u / 0.14
        elif u > 0.80:
            alpha_f = max(0.0, (1.0 - u) / 0.20)
        else:
            alpha_f = 1.0
        ov_alpha = max(0, min(255, int(round(255 * alpha_f))))
        if ov_alpha <= 2:
            return

        # Render inside an Eye-of-the-Beholder viewport panel (keeping Hero Sheet & Chronicle Log visible!)
        ov = pygame.Surface((viewport.width, viewport.height), pygame.SRCALPHA)
        ov.fill((8, 6, 10, ov_alpha))

        is_ascend = (str(st.get("direction", "descend")) == "ascend")
        depth_num = int(st.get("depth", 1))
        t_kind = str(
            st.get(
                "transition_kind",
                "ascend_town" if (is_ascend and depth_num <= 0) else ("ascend_level" if is_ascend else "descend"),
            )
        )
        art_map = {
            "ascend_town": "cutscene.stairs_ascend_town",
            "ascend_level": "cutscene.stairs_ascend_level",
            "descend": "cutscene.stairs_descend",
            "elevator_ascend": "cutscene.elevator_ascend",
            "pit_rappel": "cutscene.pit_rappel",
        }
        art_key = art_map.get(t_kind, "cutscene.stairs_descend")
        is_elevator = (t_kind == "elevator_ascend")
        is_rappel = (t_kind == "pit_rappel")

        # Straight-ahead forward zoom with motion synced to SFX (stairs footstep bob, winch ratchet, or fast-rope plunge + boot-thud jolt!)
        if is_rappel:
            # R7 exact audio sync: 0.00->0.76 (0.00-1.14s) continuous fast-rope plunge; 0.76 (1.14s) heavy boot thud impact; 0.80->1.00 settle reveal
            slide_u = min(1.0, u / 0.76)
            plunge = slide_u ** 1.32
            zoom = 1.00 + 0.28 * plunge
            base_zoom = 1.30
        elif is_elevator:
            zoom = 1.02 + 0.14 * (u ** 1.15)
            base_zoom = 1.18
        else:
            zoom = 1.00 + 0.16 * u
            base_zoom = 1.18
        base_w = max(64, int(round(viewport.width * base_zoom)))
        base_h = max(64, int(round(viewport.height * base_zoom)))
        art = self.assets.get_artwork(art_key, base_w, base_h)
        if art is not None:
            cur_w = max(viewport.width, int(round(viewport.width * zoom)))
            cur_h = max(viewport.height, int(round(viewport.height * zoom)))
            scaled = pygame.transform.smoothscale(art, (cur_w, cur_h))
            if is_rappel:
                # One continuous badass slide straight down the center rope -> heavy grounded landing impact at u=0.76 (1.14s)!
                slide_u = min(1.0, u / 0.76)
                plunge = slide_u * slide_u * (3.0 - 2.0 * slide_u)
                thud_down = math.exp(-((u - 0.76) / 0.026) ** 2) * 12.0
                thud_rebound = math.exp(-((u - 0.815) / 0.028) ** 2) * 3.0
                jolt_y = int(round(-thud_down + thud_rebound))
                jolt_x = int(round(math.sin(age * 62.0) * 1.4 * math.exp(-((u - 0.76) / 0.030) ** 2)))
                pan_x = (viewport.width - cur_w) // 2 + jolt_x
                # Start high near the torchlit shaft rim and plunge smoothly down toward the rubble pit floor!
                pan_y = (viewport.height - cur_h) // 2 + int(round((0.36 - 0.82 * plunge) * 58.0)) + jolt_y
            elif is_elevator:
                # Mechanical iron-winch ascent: steady rise toward upper torchlit landing + rhythmic ratchet-pawl jolt + final landing thud!
                hoist_ease = u * u * (3.0 - 2.0 * u)
                ratchet_phase = (age / 0.185) % 1.0
                ratchet_jolt = math.exp(-ratchet_phase * 10.0) * (1.0 if (0.10 < u < 0.84) else 0.0)
                landing_thud = math.exp(-((u - 0.86) / 0.035) ** 2) * 5.5
                jolt_x = int(round(math.sin(age * 46.0) * 1.8 * ratchet_jolt))
                jolt_y = int(round(ratchet_jolt * 3.2 + landing_thud))
                pan_x = (viewport.width - cur_w) // 2 + jolt_x
                # Start lower in the deep shaft and steadily hoist upward toward the glowing upper landing!
                pan_y = (viewport.height - cur_h) // 2 + int(round((hoist_ease - 0.45) * 44.0)) + jolt_y
            else:
                step_bob = int(round(abs(math.sin(u * math.pi * 4.5)) * 5.0))
                pan_x = (viewport.width - cur_w) // 2
                pan_y = (
                    (viewport.height - cur_h) // 2 + int(round(u * 20.0)) - step_bob
                    if is_ascend
                    else (viewport.height - cur_h) // 2 - int(round(u * 16.0)) + step_bob
                )
            if ov_alpha < 255:
                scaled = scaled.copy()
                scaled.set_alpha(ov_alpha)
            ov.blit(scaled, (pan_x, pan_y))

        # Flickering atmospheric lighting wash tailored to destination (daylight, torches, elevator hoist, or deep pit gloom + landing dust)
        flicker = int(round((14.0 + 9.0 * math.sin(age * 17.0) + 5.0 * math.cos(age * 29.0)) * alpha_f))
        if is_rappel:
            # Upper amber torch warmth fades as you plunge into cold shadowy pit depths, then a brief dust-kick mist on the 1.14s landing!
            gloom_a = max(0, min(52, int(round((10.0 + 34.0 * min(1.0, u / 0.76)) * alpha_f))))
            if gloom_a > 0:
                gloom = pygame.Surface((viewport.width, viewport.height), pygame.SRCALPHA)
                gloom.fill((14, 18, 24, gloom_a))
                ov.blit(gloom, (0, 0))
            dust_pulse = math.exp(-((u - 0.78) / 0.055) ** 2) * alpha_f
            dust_a = max(0, min(38, int(round(36.0 * dust_pulse))))
            if dust_a > 2:
                dust = pygame.Surface((viewport.width, viewport.height), pygame.SRCALPHA)
                dust.fill((118, 112, 104, dust_a))
                ov.blit(dust, (0, 0))
        elif flicker > 0:
            warm = pygame.Surface((viewport.width, viewport.height), pygame.SRCALPHA)
            if t_kind == "ascend_town":
                wash_col = (212, 224, 234)
            elif is_elevator:
                # Warm amber upper-dungeon torchlight intensifies smoothly as the cage rises out of the dark pit!
                wash_col = (238, 152, 62)
                flicker = int(round(flicker * (0.55 + 0.85 * u)))
            elif t_kind == "ascend_level":
                wash_col = (232, 162, 74)
            else:
                wash_col = (215, 118, 36)
            warm.fill((*wash_col, max(0, min(42, flicker))))
            ov.blit(warm, (0, 0))

        # Crisp Eye-of-the-Beholder bottom title strip announcing target destination
        band_h = 84
        band_rect = pygame.Rect(24, viewport.height - band_h - 18, viewport.width - 48, band_h)
        draw_ornate_medieval_frame(
            ov,
            band_rect,
            bg=(14, 11, 18),
            alpha=max(0, min(238, int(round(238 * alpha_f)))),
            border_gold=BORDER_GOLD,
            rim=18,
        )
        depth_num = int(st.get("depth", 1))
        floor_name = str(st.get("floor_name", "The Depths"))
        if is_rappel:
            t_str = "SLIDING INTO THE PIT"
        elif is_elevator:
            t_str = f"HOISTING TO DEPTH {depth_num}"
        elif is_ascend:
            t_str = "ASCENDING TO FIELDENBERG" if depth_num <= 0 else f"ASCENDING TO DEPTH {depth_num}"
        else:
            t_str = f"DESCENDING TO DEPTH {depth_num}"
        t_w = self.fonts.title.size(t_str)[0]
        draw_text_shadow(ov, self.fonts.title, t_str, TEXT_GOLD, (band_rect.centerx - t_w // 2, band_rect.y + 12))
        s_w = self.fonts.body.size(floor_name)[0]
        draw_text_shadow(ov, self.fonts.body, floor_name, TEXT_BONE, (band_rect.centerx - s_w // 2, band_rect.y + 46))
        hint = "[ENTER / Click to skip]"
        h_surf = self.fonts.small.render(hint, True, TEXT_MUTED)
        ov.blit(h_surf, (band_rect.right - h_surf.get_width() - 16, band_rect.bottom - h_surf.get_height() - 8))

        # Outer medieval gold border around the descending viewport
        pygame.draw.rect(ov, (*BORDER_GOLD, ov_alpha), (0, 0, viewport.width, viewport.height), 3)
        self.screen.blit(ov, viewport.topleft)

    def _draw_end_screen(self, mouse_pos: tuple[int, int]) -> None:
        """Render the full-screen Victory or Game Over epitaph modal with Return-to-Title controls."""
        from sauengard.gfx.ui_theme import BLOOD_BRIGHT, BORDER_GOLD, TEXT_BONE, TEXT_GOLD, UIButton, draw_button, draw_ornate_medieval_frame

        w, h = self.screen.get_size()
        self.screen.fill((8, 7, 10))
        self.modals.buttons.clear()
        box = pygame.Rect((w - 540) // 2, (h - 320) // 2, 540, 320)
        is_vic = (self.engine.mode == GameMode.VICTORY)
        draw_ornate_medieval_frame(
            self.screen,
            box,
            bg=(16, 13, 20),
            alpha=210,
            border_gold=BORDER_GOLD if is_vic else BLOOD_BRIGHT,
            rim=28,
        )
        title_txt = "VICTORY OVER SAUENGARD!" if is_vic else "YOU HAVE PERISHED"
        t_surf = self.fonts.title.render(title_txt, True, TEXT_GOLD if is_vic else BLOOD_BRIGHT)
        self.screen.blit(t_surf, (box.centerx - t_surf.get_width() // 2, box.y + 34))

        p = self.engine.player
        if p is not None:
            stat_txt = f"{p.name} — Level {p.level} | Depth {p.dungeon_level} | Foes Slain: {p.vanquished_foes}"
            s_surf = self.fonts.body.render(stat_txt, True, TEXT_BONE)
            self.screen.blit(s_surf, (box.centerx - s_surf.get_width() // 2, box.y + 104))

        b1 = UIButton(pygame.Rect(box.centerx - 155, box.y + 170, 310, 42), "return_title", "Return to Title Screen", hotkey="R", accent=BORDER_GOLD)
        b2 = UIButton(pygame.Rect(box.centerx - 155, box.y + 226, 310, 42), "quit_app", "Quit Sauengard", hotkey="Q", accent=BLOOD_BRIGHT)
        self.modals.buttons.extend([b1, b2])
        self.modals.end_focus_idx = 0 if self.modals.end_focus_idx not in (0, 1) else self.modals.end_focus_idx
        draw_button(self.screen, b1, self.fonts, mouse_pos, focused=(self.modals.end_focus_idx == 0))
        draw_button(self.screen, b2, self.fonts, mouse_pos, focused=(self.modals.end_focus_idx == 1))

    # -----------------------------------------------------------------------
    # Input Handling (Global Mute, Fullscreen, System Menu, & Click-to-Move A*)
    # -----------------------------------------------------------------------

    def handle_event(self, ev: pygame.event.Event) -> None:
        """Route pygame window, mouse, wheel, gamepad, and keyboard events to the active mode handler."""
        if ev.type == pygame.QUIT:
            self.running = False
            return

        if ev.type == pygame.VIDEORESIZE and not self.fullscreen:
            self.windowed_size = (max(800, ev.w), max(600, ev.h))
            return

        if ev.type == pygame.MOUSEWHEEL:
            mouse_pos = pygame.mouse.get_pos()
            if self.modals.bestiary_open:
                if self.modals.bestiary_lore_rect.collidepoint(mouse_pos):
                    self.modals.scroll_bestiary_lore(-ev.y * 2)
                else:
                    self.modals.scroll_bestiary_list(-ev.y * 3)
            elif self.engine.mode == GameMode.CUTSCENE:
                self._scroll_cutscene(-ev.y * 2)
            elif self.inventory_ui.is_open and not self.hud.log_rect.collidepoint(mouse_pos):
                self.inventory_ui.handle_scroll(-ev.y, self.engine)
            elif self.merchant_ui.is_open and not self.hud.log_rect.collidepoint(mouse_pos):
                self.merchant_ui.handle_scroll(-ev.y)
            elif (
                self.engine.mode == GameMode.PROMPT
                and self.engine.current_prompt is not None
                and self.engine.current_prompt.context.get("scrollable")
                and self._defer_prompt_timer <= 0.0
                and not self.hud.log_rect.collidepoint(mouse_pos)
            ):
                self.modals.scroll_prompt_list(-ev.y * 2)
            elif self.hud.log_rect.collidepoint(mouse_pos):
                self.hud.scroll_log(ev.y * 3)
            return

        if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            self._handle_left_click(ev.pos)
            return

        if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 3:
            if (
                not self.modals.bestiary_open
                and not self.modals.system_menu_open
                and not self.modals.quest_log_open
                and not self.modals.sandbox_open
                and not self.modals.grimoire_open
            ):
                if self.inventory_ui.is_open:
                    _consumed, acts = self.inventory_ui.handle_right_click(ev.pos, self.engine)
                    self._apply_inventory_actions(acts)
                elif self.merchant_ui.is_open:
                    _consumed, acts = self.merchant_ui.handle_right_click(ev.pos, self.engine)
                    self._apply_merchant_actions(acts)
            return

        if ev.type == pygame.MOUSEMOTION:
            if self.engine.mode == GameMode.TOWN:
                self._town_hover_armed = True
            if self.inventory_ui.is_open:
                self.inventory_ui.handle_mouse_motion(ev.pos)
            elif self.merchant_ui.is_open:
                self.merchant_ui.handle_mouse_motion(ev.pos)
            dragging = getattr(self.modals, "dragging_slider", None)
            if dragging and self.modals.system_menu_open and not self.modals.bestiary_open:
                val = self.modals.slider_value_for_x(dragging, ev.pos[0])
                if dragging == "music":
                    self.audio.set_music_volume(val, persist=False)
                elif dragging == "sfx":
                    self.audio.set_sfx_volume(val, persist=False)
            return

        if ev.type == pygame.MOUSEBUTTONUP and ev.button == 1:
            if (
                not self.modals.bestiary_open
                and not self.modals.system_menu_open
                and not self.modals.quest_log_open
                and not self.modals.sandbox_open
                and not self.modals.grimoire_open
            ):
                if self.inventory_ui.is_open:
                    consumed, acts = self.inventory_ui.handle_left_up(ev.pos, self.engine)
                    if acts:
                        self._apply_inventory_actions(acts)
                    if consumed:
                        return
                elif self.merchant_ui.is_open:
                    consumed, acts = self.merchant_ui.handle_left_up(ev.pos, self.engine)
                    if acts:
                        self._apply_merchant_actions(acts)
                    if consumed:
                        return
            dragging = getattr(self.modals, "dragging_slider", None)
            if dragging:
                self.modals.dragging_slider = None
                if dragging == "music":
                    self.audio.set_music_volume(self.audio.music_volume, persist=True)
                elif dragging == "sfx":
                    self.audio.set_sfx_volume(self.audio.sfx_volume, persist=True)
                    # Crisp audible feedback so the player immediately hears their chosen SFX level
                    self.audio.play_sfx("sword_hit")
            if self._mouse_hold_active:
                was_holding = self._mouse_hold_moved
                self._mouse_hold_active = False
                self._mouse_hold_time = 0.0
                self._mouse_hold_moved = False
                self._mouse_press_pos = None
                self._blocked_hold_dir = None
                if was_holding:
                    # Released after Diablo-1 continuous hold steering -> halt cleanly on current tile
                    self.path_queue.clear()
            return

        if ev.type == pygame.KEYDOWN:
            self._handle_key(ev)
            return

        if ev.type == pygame.KEYUP:
            if ev.key in self._held_move_keys:
                self._held_move_keys = [k for k in self._held_move_keys if k != ev.key]
                self._blocked_hold_dir = None
            return

        if ev.type == getattr(pygame, "WINDOWFOCUSLOST", -1):
            self._clear_held_movement()
            return

        if ev.type == getattr(pygame, "JOYDEVICEADDED", -1):
            try:
                joy = pygame.joystick.Joystick(ev.device_index)
                if not joy.get_init():
                    joy.init()
                self._joysticks[joy.get_instance_id()] = joy
            except pygame.error:
                pass
            return

        if ev.type == getattr(pygame, "JOYDEVICEREMOVED", -1):
            self._joysticks.pop(getattr(ev, "instance_id", -1), None)
            self._pad_last_dir = None
            self._pad_menu_repeater.reset()
            return

        if ev.type == getattr(pygame, "JOYBUTTONDOWN", -1):
            from sauengard.gfx.focus import translate_gamepad_button

            act = translate_gamepad_button(getattr(ev, "button", -1))
            if act is not None:
                self._handle_ui_action(act, from_gamepad=True)
            return

    def _scroll_cutscene(self, delta_lines: int) -> None:
        """Scroll active cutscene cleanly within [0, max_scroll] and unlock Continue at bottom."""
        if self.modals.is_crawl_cutscene_id(self.modals.cutscene_id_active):
            self.modals.interrupt_cutscene_crawl(delta_lines)
            return
        new_scroll = max(0, min(self.modals.cutscene_max_scroll, self.modals.cutscene_scroll + delta_lines))
        self.modals.cutscene_scroll = new_scroll
        if new_scroll >= self.modals.cutscene_max_scroll:
            self.modals.cutscene_reached_bottom = True

    def _has_active_modal_buttons(self) -> bool:
        """Return True only when a modal/title/cutscene/end-screen button layer is actually visible."""
        if (
            self.modals.bestiary_open
            or self.modals.quest_log_open
            or self.modals.sandbox_open
            or self.modals.system_menu_open
            or self.modals.grimoire_open
        ):
            return True
        if self.engine.mode in (
            GameMode.TITLE,
            GameMode.CUTSCENE,
            GameMode.GAME_OVER,
            GameMode.VICTORY,
        ):
            return True
        if (
            self.engine.mode == GameMode.PROMPT
            and self.engine.current_prompt is not None
            and self._defer_prompt_timer <= 0.0
        ):
            return True
        return False

    def _dismiss_splash(self) -> None:
        """Dismiss the opening Splash Screen directly into 'The Fall of Tinbar' prologue crawl."""
        if not self.splash_active:
            return
        self.splash_active = False
        if self.engine.mode == GameMode.TITLE and self.engine.player is None:
            self._consume_result(self.engine.play_intro_prologue())

    def _handle_left_click(self, pos: tuple[int, int]) -> None:
        """Dispatch left-clicks across HUD buttons, modal drawers, town targets, and 8-way dungeon A* pathing."""
        if self.splash_active and self.engine.mode == GameMode.TITLE:
            if self._splash_fs_btn_rect is not None and self._splash_fs_btn_rect.collidepoint(pos):
                self.toggle_fullscreen()
                return
            self._dismiss_splash()
            return

        if self._queen_demise_fx is not None or self._peewee_cutscene is not None or self._boss_march is not None:
            return

        if self._stairs_transition is not None:
            st = self._stairs_transition
            u = float(st.get("age", 0.0)) / max(0.25, float(st.get("duration", 1.35)))
            self._stairs_transition = None
            self.audio.stop_sfx("stairs_descend")
            self.audio.stop_sfx("elevator_hoist")
            self.audio.stop_sfx("pit_rappel")
            if u < 0.78:
                return

        if self._town_portal_fx is not None:
            pt = self._town_portal_fx
            u = float(pt.get("age", 0.0)) / max(0.25, float(pt.get("duration", 1.45)))
            self._finish_town_portal_fx()
            if u < 0.72:
                return

        # 0. When the full-screen Bestiary is open, only its own buttons are clickable
        if self.modals.bestiary_open:
            m_btn = self.modals.button_at(pos)
            if m_btn is not None:
                self._dispatch_button(m_btn.action_id)
            return

        if self.modals.sandbox_open:
            m_btn = self.modals.button_at(pos)
            if m_btn is not None:
                self._dispatch_button(m_btn.action_id)
            return

        # 0a. Check Settings / ESC Expedition Menu Music & SFX volume sliders first (works on Title & in-game!)
        if self.modals.system_menu_open and self.modals.abandon_confirm_target is None:
            hit = self.modals.slider_at(pos)
            if hit is not None:
                sname, sval = hit
                self.modals.dragging_slider = sname
                self.modals.system_focus_idx = 0 if sname == "music" else 1
                if sname == "music":
                    self.audio.set_music_volume(sval, persist=False)
                else:
                    self.audio.set_sfx_volume(sval, persist=False)
                return

        # 0b. Clicking the Title Screen Hero Name input box refocuses text entry cleanly (only when Settings is closed)
        if self.engine.mode == GameMode.TITLE and not self.modals.system_menu_open and self.modals.title_name_rect.collidepoint(pos):
            self.modals.title_focus_id = "name_input"
            return

        # 0c. Clicking during a brief interactive prop arrival beat opens its choice drawer immediately!
        if (
            self.engine.mode == GameMode.PROMPT
            and self.engine.current_prompt is not None
            and self._defer_prompt_timer > 0.0
            and self._dying_monster_ghost is None
            and self._teleporter_fx is None
            and self._chest_open_fx is None
            and self.viewport.collidepoint(pos)
        ):
            self._defer_prompt_timer = 0.0
            return

        # 1. Check active modal/title/cutscene/system-menu buttons ONLY when a modal layer is actually visible
        if self._has_active_modal_buttons():
            m_btn = self.modals.button_at(pos)
            if m_btn is not None:
                self._dispatch_button(m_btn.action_id)
                return

        # 2. Always allow clicking top-bar global utility buttons (Quests/Bounty, Mute, Fullscreen, Menu) even when a modal/prompt is open
        if self.engine.mode not in (GameMode.TITLE, GameMode.CUTSCENE, GameMode.GAME_OVER, GameMode.VICTORY):
            for btn in self.hud.buttons:
                if btn.action_id in ("toggle_quest_log", "toggle_mute", "toggle_fullscreen", "toggle_system_menu") and btn.rect.collidepoint(pos):
                    self._dispatch_button(btn.action_id)
                    return

        # Block clicks underneath the Expedition Menu or Quest Journal when open
        if self.modals.system_menu_open or self.modals.quest_log_open:
            return

        # Allow clicking the Quantum HUD button a second time to toggle the Grimoire closed (same as Esc/Q)
        if self.modals.grimoire_open:
            for btn in self.hud.buttons:
                if btn.action_id == "open_grimoire" and btn.rect.collidepoint(pos):
                    self._dispatch_button("open_grimoire")
                    return

        # Allow clicking the Gear HUD button a second time to close the Gear/Inventory overlay (same as Exit / Esc / I)
        if self.inventory_ui.is_open:
            for btn in self.hud.buttons:
                if btn.action_id == "open_equip" and btn.rect.collidepoint(pos):
                    self._dispatch_button("open_equip")
                    return
            consumed, acts = self.inventory_ui.handle_left_down(pos, self.engine)
            if acts:
                self._apply_inventory_actions(acts)
            if consumed:
                return
            return

        if self.merchant_ui.is_open:
            consumed, acts = self.merchant_ui.handle_left_down(pos, self.engine)
            if acts:
                self._apply_merchant_actions(acts)
            if consumed:
                return
            return

        if (
            self.engine.mode == GameMode.PROMPT
            and self.engine.current_prompt is not None
            and self.engine.current_prompt.kind == "equipment"
        ):
            for btn in self.hud.buttons:
                if btn.action_id == "open_equip" and btn.rect.collidepoint(pos):
                    self._dispatch_button("open_equip")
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

        # 4a. Navigable Fieldenberg: click any building/NPC/portal to walk there & interact, or hold LMB on ground to stroll!
        if self.engine.mode == GameMode.TOWN and not self.modals.grimoire_open and self.viewport.collidepoint(pos):
            self._mouse_hold_active = False
            self._mouse_hold_time = 0.0
            self._mouse_hold_moved = False
            self._mouse_press_pos = pos
            self._blocked_hold_dir = None
            self._pending_town_action = None
            p = self.engine.player
            if p is None:
                return
            tile, hkind, hobj = self.town_renderer.pick_town_target(self.viewport, pos, self.engine)
            origin = (p.town_x, p.town_y)
            if hkind == "portal" and p.town_portal_exists:
                if origin == self.engine.town.portal_tile:
                    self._consume_result(self.engine.enter_dungeon())
                else:
                    path = self.engine.compute_path_to(self.engine.town.portal_tile)
                    if path:
                        self.path_queue = path
                        self._pending_town_action = "portal"
                return
            st = p.town_expansion_stage
            ust = p.unlocked_town_stairways
            if hkind == "building" and hobj is not None:
                act = "crypt" if hobj.action == "dungeon" else hobj.action
                if origin in hobj.door_tiles:
                    self._consume_result(self.engine.town_action(act))
                else:
                    door = self.engine.town.nearest_walkable_door(hobj, origin, town_stage=st, unlocked_stairways=ust)
                    path = self.engine.compute_path_to(door)
                    if path:
                        self.path_queue = path
                        self._pending_town_action = act
                return
            if hkind == "npc" and hobj is not None:
                talk_tile = self.engine.town.nearest_talk_tile(hobj, origin, town_stage=st, unlocked_stairways=ust)
                if origin == talk_tile:
                    self._consume_result(self.engine.town_action(hobj.action))
                else:
                    path = self.engine.compute_path_to(talk_tile)
                    if path:
                        self.path_queue = path
                        self._pending_town_action = hobj.action
                return
            if hkind == "ally" and hobj is not None:
                spot = self.engine.town.ally_spot(hobj.id)
                ax, ay = (spot.x, spot.y) if spot is not None else origin
                chat_tile = self.engine.town.nearest_adjacent_tile(ax, ay, origin, town_stage=st, unlocked_stairways=ust)
                if origin == chat_tile or max(abs(origin[0] - ax), abs(origin[1] - ay)) <= 1:
                    self._consume_result(self.engine.town_action(f"ally:{hobj.id}"))
                else:
                    path = self.engine.compute_path_to(chat_tile)
                    if path:
                        self.path_queue = path
                        self._pending_town_action = f"ally:{hobj.id}"
                return
            if hkind == "critter" and hobj is not None:
                cx_live, cy_live = self.town_renderer.critter_live_tile(self.engine.town, hobj)
                c_tile = self.engine.town.nearest_adjacent_tile(cx_live, cy_live, origin, town_stage=st, unlocked_stairways=ust)
                if origin == c_tile or max(abs(origin[0] - cx_live), abs(origin[1] - cy_live)) <= 1:
                    self.town_renderer.trigger_critter_reaction(hobj)
                    self._consume_result(self.engine.town_action(f"critter:{hobj.id}"))
                else:
                    path = self.engine.compute_path_to(c_tile)
                    if path:
                        self.path_queue = path
                        self._pending_town_action = f"critter:{hobj.id}"
                return
            if hkind == "poe_toaster":
                self._push_log(
                    "The cloaked figure does not answer—only the pale gleam of a silver cane-head shifts beneath his hat brim.",
                    "lore",
                )
                return
            # Clicking open ground enables Diablo-1 continuous hold-to-stroll alongside click-to-move
            self._mouse_hold_active = True
            if tile is not None:
                path = self.engine.compute_path_to(tile)
                if path:
                    self.path_queue = path
                elif not self.town_renderer.is_gliding(self.engine):
                    m_dir = self._mouse_hold_direction(pos)
                    if m_dir is not None:
                        self._step_held_direction(m_dir, is_repeat=False)
            return

        # 4b. Left-click / point-and-hold inside dungeon viewport:
        #    Quick click-and-release -> 8-way A* Click-to-Move; holding LMB -> Diablo 1 continuous steering!
        if self.engine.mode == GameMode.EXPLORING and not self.modals.grimoire_open and self.viewport.collidepoint(pos):
            self._mouse_hold_active = True
            self._mouse_hold_time = 0.0
            self._mouse_hold_moved = False
            self._mouse_press_pos = pos
            self._blocked_hold_dir = None
            self._pending_dungeon_satchel = None
            tile, _is_monster = self.renderer.pick_world_target(self.viewport, pos, self.engine)
            if tile is not None:
                p_cur = self.engine.player
                # Clicking directly on Pee-wee: interact immediately if adjacent, or stop cleanly on an adjacent tile (never superimpose!)
                pw_act = getattr(self.engine, "peewee_actor", None)
                if (
                    p_cur is not None
                    and pw_act is not None
                    and self.engine.floor is not None
                    and pw_act.get("floor_key") == self.engine.floor.floor_key
                    and tuple(pw_act["tile"]) == tile
                ):
                    if max(abs(tile[0] - p_cur.x), abs(tile[1] - p_cur.y)) <= 1:
                        self._mouse_hold_active = False
                        self.path_queue.clear()
                        self._consume_result(self.engine.interact_peewee())
                        return
                is_satchel = (p_cur is not None and tile in self.engine.floor_satchels_on_floor())
                if is_satchel and max(abs(tile[0] - p_cur.x), abs(tile[1] - p_cur.y)) <= 1:
                    self._mouse_hold_active = False
                    self.path_queue.clear()
                    _picked, _rem, evs = self.engine.pickup_floor_drop(tile)
                    for ev_p in evs:
                        if isinstance(ev_p, AudioEvent):
                            self.audio.handle_event(ev_p)
                        elif isinstance(ev_p, LogEvent):
                            self.engine.log_history.append(ev_p)
                    return
                # Clicking directly on your own standing tile: immediately re-interact with Quantum Chest / landmark under your boots!
                if p_cur is not None and tile == (p_cur.x, p_cur.y):
                    self._mouse_hold_active = False
                    self.path_queue.clear()
                    self._consume_result(self.engine.interact_current_tile())
                    return
                path = self.engine.compute_path_to(tile)
                if path:
                    self.path_queue = path
                    if is_satchel:
                        self._pending_dungeon_satchel = tile
                elif not self.renderer.is_gliding(self.engine):
                    m_dir = self._mouse_hold_direction(pos)
                    if m_dir is not None:
                        self._step_held_direction(m_dir, is_repeat=False)

    def _dispatch_button(self, action_id: str) -> None:
        """Execute a clicked UIButton action across title, HUD, overlays, prompts, combat, and playtest tools."""
        if action_id not in ("toggle_mute", "toggle_fullscreen"):
            self.splash_active = False
        if action_id == "toggle_mute":
            self.audio.toggle_mute()
        elif action_id == "toggle_fullscreen":
            self.toggle_fullscreen()
        elif action_id == "toggle_system_menu":
            self.modals.system_menu_open = not self.modals.system_menu_open
            self.modals.abandon_confirm_target = None
            self.modals.abandon_confirm_focus_idx = 0
            if self.modals.system_menu_open:
                self.modals.bestiary_open = False
                # On Title screen start directly on Music Volume slider; in-game default safely to Resume Expedition
                self.modals.system_focus_idx = 0 if self.engine.mode == GameMode.TITLE else 2
                self.path_queue.clear()
                self._clear_held_movement()
        elif action_id == "close_system_menu":
            self.modals.system_menu_open = False
            self.modals.abandon_confirm_target = None
            self.modals.abandon_confirm_focus_idx = 0
        elif action_id == "test_sfx_preview":
            if not self.audio.muted:
                self.audio.play_sfx("sword_hit")
        elif action_id == "reset_audio_defaults":
            if self.audio.muted:
                self.audio.toggle_mute()
            self.audio.set_music_volume(0.55, persist=True)
            self.audio.set_sfx_volume(0.75, persist=True)
            self.audio.play_sfx("sword_hit")
        elif action_id == "toggle_quest_log":
            self.modals.quest_log_open = not self.modals.quest_log_open
            if self.modals.quest_log_open:
                self.modals.quest_focus_idx = -1  # Default focus safely to Close
                self.modals.grimoire_open = False
                self.modals.system_menu_open = False
                self.modals.abandon_confirm_target = None
                self.path_queue.clear()
                self._clear_held_movement()
                self.audio.play_sfx("scroll_read")
        elif action_id == "close_quest_log":
            self.modals.quest_log_open = False
        elif action_id == "abandon_bounty":
            self._consume_result(self.engine.abandon_active_bounty())
            self.audio.play_sfx("scroll_read")
        elif action_id == "toggle_map":
            self.show_automap = not self.show_automap
        elif action_id == "quit_app":
            self.running = False
        elif action_id == "menu_confirm_abandon_title":
            self.modals.abandon_confirm_target = "title"
            self.modals.abandon_confirm_focus_idx = 0
        elif action_id == "menu_confirm_abandon_quit":
            self.modals.abandon_confirm_target = "quit"
            self.modals.abandon_confirm_focus_idx = 0
        elif action_id == "menu_abandon_stay":
            self.modals.abandon_confirm_target = None
            self.modals.abandon_confirm_focus_idx = 0
        elif action_id == "menu_save_quit":
            if self._can_save_now():
                self.engine.save_current_game()
            self.running = False
        elif action_id == "menu_suspend_quit":
            if self._can_suspend_now():
                self.engine.suspend_current_game()
            self.running = False
        elif action_id == "menu_save_title":
            self._return_to_title(save_first=True)
        elif action_id == "menu_suspend_title":
            self._return_to_title(suspend_first=True)
        elif action_id == "return_title":
            self._return_to_title(save_first=False)
        elif action_id == "replay_intro":
            if self.engine.mode == GameMode.TITLE and self.engine.player is None:
                self._consume_result(self.engine.play_intro_prologue())
        elif action_id == "random_name":
            from sauengard.gfx.focus import pick_random_hero_name

            build = self.modals.appearance.get("build", "warrior")
            self.modals.name_input = pick_random_hero_name(build, exclude=self.modals.name_input)
            self.modals.name_too_short_error = False
            self.audio.play_sfx("scroll_read")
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
                self._dispatch_button("start_default")
        elif action_id == "goto_appearance_custom":
            if len(self.modals.name_input.strip()) >= 3 and len(self.modals.assigned_stats) == 6:
                self._dispatch_button("start_custom")
        elif action_id.startswith("set_app:"):
            _, fkey, fval = action_id.split(":", 2)
            self.modals.appearance[fkey] = fval
            if fkey == "build":
                if fval == "valkyrie":
                    self.modals.appearance["portrait"] = "valkyrie_raven"
                    self.modals.appearance["hair_style"] = "long"
                    self.modals.appearance["hair_color"] = "raven"
                    self.modals.appearance["cloak_color"] = "crimson"
                else:
                    self.modals.appearance["portrait"] = "warrior_grim"
                    self.modals.appearance["hair_style"] = "short"
                    self.modals.appearance["hair_color"] = "raven"
                    self.modals.appearance["cloak_color"] = "charcoal"
        elif action_id == "start_default":
            if len(self.modals.name_input.strip()) >= 3:
                self.modals.name_too_short_error = False
                self.renderer.lighting.clear_floor_cache()
                res = self.engine.new_game(self.modals.name_input, appearance=dict(self.modals.appearance))
                self._consume_result(res)
                self.renderer.snap_to_player(self.engine)
            else:
                self.modals.name_too_short_error = True
        elif action_id == "start_custom":
            if len(self.modals.name_input.strip()) >= 3 and len(self.modals.assigned_stats) == 6:
                self.modals.name_too_short_error = False
                self.renderer.lighting.clear_floor_cache()
                res = self.engine.new_game(
                    self.modals.name_input,
                    stats=dict(self.modals.assigned_stats),
                    appearance=dict(self.modals.appearance),
                )
                self._consume_result(res)
                self.renderer.snap_to_player(self.engine)
            elif len(self.modals.name_input.strip()) < 3:
                self.modals.name_too_short_error = True
        elif action_id.startswith("load_save:"):
            path = Path(action_id.split(":", 1)[1])
            self.renderer.lighting.clear_floor_cache()
            try:
                res = self.engine.load_saved_game(path)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self.engine.log_history.append(LogEvent(f"Could not load {path.name}: {exc}", "warning"))
                return
            self._consume_result(res)
            self.renderer.snap_to_player(self.engine)
        elif action_id == "cutscene_scroll_down":
            page_step = max(4, self.modals.cutscene_page_lines - 2)
            self._scroll_cutscene(page_step)
        elif action_id == "toggle_cutscene_crawl":
            self.modals.toggle_cutscene_crawl()
        elif action_id == "skip_cutscene":
            self.audio.stop_voice()
            self._consume_result(self.engine.dismiss_cutscene())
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
        elif action_id == "open_bestiary":
            self.path_queue.clear()
            self._clear_held_movement()
            self.modals.open_bestiary(self.engine)
            self.audio.play_sfx("scroll_read")
        elif action_id == "open_camp":
            self.path_queue.clear()
            self._clear_held_movement()
            self._consume_result(self.engine.open_camp_prompt())
        elif action_id == "close_bestiary":
            self.modals.bestiary_open = False
        elif action_id.startswith("bestiary_filter:"):
            self.modals.set_bestiary_filter(action_id.split(":", 1)[1], self.engine)
        elif action_id.startswith("bestiary_select:"):
            self.modals.select_bestiary_monster(action_id.split(":", 1)[1])
        elif action_id == "bestiary_play_cry":
            entry = self.modals.selected_bestiary_entry(self.engine)
            if entry is not None and self.modals.is_bestiary_discovered(self.engine, entry.id):
                self.audio.play_sfx(entry.encounter_sfx)
        elif action_id == "open_sandbox":
            if self.engine.player is not None and self.engine.player.is_playtest:
                self.path_queue.clear()
                self._clear_held_movement()
                self.modals.system_menu_open = False
                self.modals.grimoire_open = False
                self.modals.sandbox_open = True
                self.modals.sandbox_focus_idx = 0
        elif action_id == "close_sandbox":
            self.modals.sandbox_open = False
        elif action_id.startswith("playtest:"):
            parts = action_id.split(":", 2)
            p_act = parts[1] if len(parts) > 1 else ""
            p_arg = parts[2] if len(parts) > 2 else ""
            res = self.engine.playtest_action(p_act, p_arg)
            self._consume_result(res)
            if p_act in (
                "warp_depth",
                "warp_lair",
                "warp_town",
                "spawn_monster",
                "trigger_celebration",
                "trigger_queen_demise",
                "trigger_deaf_one_victory",
                "trigger_crimson_duel1_end",
                "trigger_crimson_duel2_victory",
                "trigger_poe_toaster",
                "spawn_peewee",
            ):
                self.modals.sandbox_open = False
                self.path_queue.clear()
                self._clear_held_movement()
                self._boss_march = None
                self.engine.pending_boss_march = None
                if p_act == "spawn_peewee":
                    self._peewee_cutscene = None
                    self.renderer._peewee_vis = None
                    self.renderer._peewee_dust.clear()
                if p_act not in ("trigger_queen_demise", "trigger_celebration", "trigger_poe_toaster"):
                    self.renderer.snap_to_player(self.engine)
                    if p_act in ("warp_lair", "trigger_deaf_one_victory", "trigger_crimson_duel1_end", "trigger_crimson_duel2_victory"):
                        self.renderer._set_facing("n")
                        for aid in list(self.renderer._ally_facing_dir.keys()):
                            self.renderer._ally_facing_dir[aid] = "n"
                            self.renderer._ally_facing_left[aid] = False
        elif action_id == "open_grimoire":
            if self.modals.grimoire_open:
                self.modals.grimoire_open = False
                return
            if self.engine.mode == GameMode.COMBAT and self.combat_anim.is_blocking_input():
                return
            self._clear_held_movement()
            self.modals.grimoire_open = True
            self.modals.grimoire_tier = min(self.modals.grimoire_tier, self.engine.player.quantum_level if self.engine.player else 1)
            self.modals.grimoire_focus_idx = 0
        elif action_id == "close_grimoire":
            self.modals.grimoire_open = False
        elif action_id.startswith("grimoire_tier:"):
            self.modals.grimoire_tier = int(action_id.split(":")[1])
        elif action_id.startswith("cast_spell:"):
            if self.engine.mode == GameMode.COMBAT and self.combat_anim.is_blocking_input():
                return
            spell_id = action_id.split(":", 1)[1]
            self.modals.grimoire_open = False
            pre_m = self.engine.active_monster
            pre_t = self.engine.last_combat_tile
            self._consume_result(self.engine.cast_spell(spell_id), pre_monster=pre_m, pre_tile=pre_t)
        elif action_id == "combat_attack":
            if self.combat_anim.is_blocking_input():
                return
            pre_m = self.engine.active_monster
            pre_t = self.engine.last_combat_tile
            self._consume_result(self.engine.combat_attack(), pre_monster=pre_m, pre_tile=pre_t)
        elif action_id == "combat_evade":
            if self.combat_anim.is_blocking_input():
                return
            pre_m = self.engine.active_monster
            pre_t = self.engine.last_combat_tile
            self._consume_result(self.engine.combat_evade(), pre_monster=pre_m, pre_tile=pre_t)
        elif action_id == "swap_weapon":
            if self.engine.mode == GameMode.COMBAT and self.combat_anim.is_blocking_input():
                return
            self._consume_result(self.engine.quick_swap_weapon())
        elif action_id == "wait_turn":
            self._consume_result(self.engine.wait_turn())
        elif action_id == "open_equip":
            if self.inventory_ui.is_open:
                self.inventory_ui.close(self.engine)
                self._apply_inventory_actions(["close_inventory"])
            elif (
                self.engine.mode == GameMode.PROMPT
                and self.engine.current_prompt is not None
                and self.engine.current_prompt.kind == "equipment"
            ):
                self._consume_result(self.engine.respond("exit"))
            else:
                self._consume_result(self.engine.open_equipment_manager())
                self._sync_inventory_overlay()
        elif action_id.startswith("use_belt:"):
            if self.engine.mode == GameMode.COMBAT and self.combat_anim.is_blocking_input():
                return
            try:
                slot_idx = int(action_id.split(":", 1)[1])
            except ValueError:
                return
            pre_m = self.engine.active_monster
            pre_t = self.engine.last_combat_tile
            self._consume_result(self.engine.use_belt_slot(slot_idx), pre_monster=pre_m, pre_tile=pre_t)
        elif action_id.startswith("use_"):
            if self.engine.mode == GameMode.COMBAT and self.combat_anim.is_blocking_input():
                return
            pre_m = self.engine.active_monster
            pre_t = self.engine.last_combat_tile
            self._consume_result(self.engine.use_consumable(action_id.split("_")[1]), pre_monster=pre_m, pre_tile=pre_t)

    # -----------------------------------------------------------------------
    # Unified Keyboard & Gamepad Focus Helpers (Wave 1)
    # -----------------------------------------------------------------------

    def _enabled_combat_actions(self) -> list[str]:
        """Return ordered list of currently enabled Combat action-bar button IDs."""
        from sauengard.core.inventory import ensure_belt_slots_len

        p = self.engine.player
        if p is None:
            return ["combat_attack"]
        can_evade = (not p.has_allies()) and (
            self.engine.active_monster is not None and not self.engine.active_monster.is_boss
        )
        candidates: list[tuple[str, bool]] = [
            ("combat_attack", True),
            ("open_grimoire", p.quantum_units > 0),
            ("combat_evade", can_evade),
            ("swap_weapon", self.engine.can_quick_swap_weapon()),
        ]
        for idx, it in enumerate(ensure_belt_slots_len(p)):
            if it is None:
                continue
            iid = it.id
            en = True
            if iid == "TownPortalImplements":
                en = False
            elif iid == "Antidote":
                en = bool(p.poisoned)
            elif iid == "Elixir":
                en = bool(p.necrotic)
            candidates.append((f"use_belt:{idx}", en))
        return [aid for aid, en in candidates if en]

    def _valid_combat_focus_action(self) -> str:
        """Ensure the Combat bar focus always rests on an enabled action (defaults to Melee)."""
        enabled = self._enabled_combat_actions()
        if not enabled:
            return "combat_attack"
        if self._combat_focus_action not in enabled:
            self._combat_focus_action = enabled[0]
        return self._combat_focus_action

    def _step_combat_focus(self, delta: int) -> None:
        """Cycle the Combat action-bar focus ring circularly across enabled buttons."""
        from sauengard.gfx.focus import step_focus_id

        enabled = self._enabled_combat_actions()
        if not enabled:
            self._combat_focus_action = "combat_attack"
            return
        self._combat_focus_action = step_focus_id(self._valid_combat_focus_action(), enabled, delta)

    def _interact_adjacent_world(self) -> bool:
        """Trigger context-sensitive Enter/A interaction in Town or Dungeon.

        Town priority: active Portal -> building doorway -> adjacent unlocked NPC ->
        adjacent recruited Ally -> adjacent Critter (dog/ravens).
        Dungeon priority: underfoot or adjacent Abandoned Floor Satchel.
        """
        p = self.engine.player
        if p is None:
            return False

        if self.engine.mode == GameMode.TOWN:
            origin = (p.town_x, p.town_y)
            st = p.town_expansion_stage
            ust = p.unlocked_town_stairways

            if p.town_portal_exists and origin == self.engine.town.portal_tile:
                self._consume_result(self.engine.enter_dungeon())
                return True

            bldg = self.engine.town.door_building_at(origin[0], origin[1], unlocked_stairways=ust, town_stage=st)
            if bldg is not None:
                act = "crypt" if bldg.action == "dungeon" else bldg.action
                self._consume_result(self.engine.town_action(act))
                return True

            if p.town_portal_exists and max(
                abs(origin[0] - self.engine.town.portal_tile[0]),
                abs(origin[1] - self.engine.town.portal_tile[1]),
            ) <= 1:
                self._consume_result(self.engine.enter_dungeon())
                return True

            # Adjacent unlocked Town NPCs (sorted by Manhattan distance so closest wins cleanly)
            near_npcs = [
                npc
                for npc in self.engine.town.npcs
                if npc.is_unlocked(st) and max(abs(origin[0] - npc.x), abs(origin[1] - npc.y)) <= 1
            ]
            if near_npcs:
                near_npcs.sort(key=lambda n: abs(origin[0] - n.x) + abs(origin[1] - n.y))
                self._consume_result(self.engine.town_action(near_npcs[0].action))
                return True

            # Adjacent recruited Allies standing around the square
            near_allies: list[tuple[int, str]] = []
            for ally in p.active_allies():
                spot = self.engine.town.ally_spot(ally.id)
                if spot is not None and max(abs(origin[0] - spot.x), abs(origin[1] - spot.y)) <= 1:
                    near_allies.append((abs(origin[0] - spot.x) + abs(origin[1] - spot.y), ally.id))
            if near_allies:
                near_allies.sort()
                self._consume_result(self.engine.town_action(f"ally:{near_allies[0][1]}"))
                return True

            # Adjacent Critters (hound / ravens)
            near_critters = [
                cr
                for cr in self.engine.town.active_critters(depth=p.max_depth_reached)
                if max(abs(origin[0] - cr.x), abs(origin[1] - cr.y)) <= 1
            ]
            if near_critters:
                near_critters.sort(key=lambda c: abs(origin[0] - c.x) + abs(origin[1] - c.y))
                self.town_renderer.trigger_critter_reaction(near_critters[0])
                self._consume_result(self.engine.town_action(f"critter:{near_critters[0].id}"))
                return True
            return False

        if self.engine.mode == GameMode.EXPLORING:
            satchels = self.engine.floor_satchels_on_floor()
            if satchels:
                origin = (p.x, p.y)
                near_tiles = [
                    tile
                    for tile in satchels
                    if max(abs(tile[0] - origin[0]), abs(tile[1] - origin[1])) <= 1
                ]
                if near_tiles:
                    near_tiles.sort(key=lambda t: abs(t[0] - origin[0]) + abs(t[1] - origin[1]))
                    self.path_queue.clear()
                    logs = self.engine.open_floor_satchel(near_tiles[0])
                    for lg in logs:
                        self.engine.log_history.append(lg)
                    self._sync_inventory_overlay()
                    return True
        return False

    def _adjust_focused_volume(self, delta: float) -> None:
        """Nudge Music or SFX volume slider cleanly via Left/Right arrows or Gamepad D-pad."""
        tgt = self.modals.focused_system_target()
        if tgt == "slider:music":
            nv = max(0.0, min(1.0, round((self.audio.music_volume + delta) * 20.0) / 20.0))
            self.audio.set_music_volume(nv, persist=True)
        elif tgt == "slider:sfx":
            nv = max(0.0, min(1.0, round((self.audio.sfx_volume + delta) * 20.0) / 20.0))
            self.audio.set_sfx_volume(nv, persist=True)
            self.audio.play_sfx("sword_hit")

    def _handle_ui_action(self, action: Any, *, from_gamepad: bool = False) -> bool:
        """Route a semantic keyboard or Steam Deck / Gamepad `UIAction` to the active screen.

        Returns True when the action was consumed by the active layer.
        """
        from sauengard.gfx.focus import UIAction

        # 0. Queen demise / Splash / Staircase & Portal transitions
        if self._queen_demise_fx is not None:
            if action == UIAction.BACK and float(self._queen_demise_fx.get("age", 0.0)) >= 3.8:
                self.audio.stop_sfx("queen_demise")
                self._finish_queen_demise_fx()
            return True

        if self._peewee_cutscene is not None or self._boss_march is not None:
            return True

        if self.splash_active and self.engine.mode == GameMode.TITLE:
            self._dismiss_splash()
            return True

        if self._stairs_transition is not None:
            if action in (UIAction.CONFIRM, UIAction.BACK):
                self._stairs_transition = None
                self.audio.stop_sfx("stairs_descend")
                self.audio.stop_sfx("elevator_hoist")
                self.audio.stop_sfx("pit_rappel")
            return True

        if self._town_portal_fx is not None:
            if action in (UIAction.CONFIRM, UIAction.BACK):
                self._finish_town_portal_fx()
            return True

        # 1. Playtest Sandbox
        if self.modals.sandbox_open:
            if action == UIAction.BACK:
                self.modals.sandbox_open = False
                return True
            if action in (UIAction.NAV_UP, UIAction.NAV_DOWN, UIAction.NAV_LEFT, UIAction.NAV_RIGHT, UIAction.NEXT_ZONE, UIAction.PREV_ZONE):
                self.modals.step_sandbox_focus(action)
                return True
            if action == UIAction.CONFIRM:
                aid = self.modals.focused_sandbox_action()
                if aid is not None:
                    self._dispatch_button(aid)
                return True
            return True

        # 2. Bestiary
        if self.modals.bestiary_open:
            if action == UIAction.BACK:
                self.modals.bestiary_open = False
                return True
            if action == UIAction.NAV_UP:
                self.modals.step_bestiary_selection(-1, self.engine)
                return True
            if action == UIAction.NAV_DOWN:
                self.modals.step_bestiary_selection(1, self.engine)
                return True
            if action in (UIAction.NAV_LEFT, UIAction.PREV_ZONE):
                self.modals.cycle_bestiary_filter(self.engine, -1)
                return True
            if action in (UIAction.NAV_RIGHT, UIAction.NEXT_ZONE):
                self.modals.cycle_bestiary_filter(self.engine, 1)
                return True
            if action == UIAction.CONFIRM:
                self._dispatch_button("bestiary_play_cry")
                return True
            return True

        # 3. Settings / Expedition System Menu (Sliders + Buttons — works on Title Screen & in-game!)
        if self.modals.system_menu_open:
            if self.modals.abandon_confirm_target is not None:
                if action in (UIAction.BACK, UIAction.MENU):
                    self._dispatch_button("menu_abandon_stay")
                    return True
                if action in (UIAction.NAV_LEFT, UIAction.NAV_UP, UIAction.PREV_ZONE):
                    self.modals.step_abandon_confirm_focus(-1)
                    return True
                if action in (UIAction.NAV_RIGHT, UIAction.NAV_DOWN, UIAction.NEXT_ZONE):
                    self.modals.step_abandon_confirm_focus(1)
                    return True
                if action == UIAction.CONFIRM:
                    tgt = self.modals.focused_abandon_confirm_target()
                    if tgt:
                        self._dispatch_button(tgt)
                    return True
                return True
            if action in (UIAction.BACK, UIAction.MENU):
                self.modals.system_menu_open = False
                self.modals.abandon_confirm_target = None
                return True
            if action in (UIAction.NAV_UP, UIAction.PREV_ZONE):
                self.modals.step_system_focus(-1)
                return True
            if action in (UIAction.NAV_DOWN, UIAction.NEXT_ZONE):
                self.modals.step_system_focus(1)
                return True
            if action == UIAction.NAV_LEFT:
                self._adjust_focused_volume(-0.05)
                return True
            if action == UIAction.NAV_RIGHT:
                self._adjust_focused_volume(0.05)
                return True
            if action == UIAction.CONFIRM:
                tgt = self.modals.focused_system_target()
                if tgt and not tgt.startswith("slider:"):
                    self._dispatch_button(tgt)
                return True
            return True

        # 4. Title / Character Creation Screen
        if self.engine.mode == GameMode.TITLE:
            if action == UIAction.MENU:
                self._dispatch_button("toggle_system_menu")
                return True
            if action == UIAction.NEXT_ZONE:
                self.modals.step_title_focus(1)
                return True
            if action == UIAction.PREV_ZONE:
                self.modals.step_title_focus(-1)
                return True
            if action in (UIAction.NAV_UP, UIAction.NAV_DOWN, UIAction.NAV_LEFT, UIAction.NAV_RIGHT):
                self.modals.step_title_focus_2d(action)
                return True
            if action == UIAction.CONFIRM:
                fid = self.modals.title_focus_id
                if fid == "name_input":
                    if not self.modals.custom_stats_mode:
                        self._dispatch_button("start_default")
                    elif len(self.modals.assigned_stats) == 6:
                        self._dispatch_button("start_custom")
                elif fid:
                    self._dispatch_button(fid)
                return True
            if action == UIAction.BACK:
                if self.modals.custom_stats_mode:
                    self._dispatch_button("toggle_custom_stats")
                    return True
                if self.modals.title_focus_id != "name_input":
                    self.modals.title_focus_id = "name_input"
                    return True
                self._dispatch_button("toggle_system_menu")
                return True
            return False

        # 5. Quest & Bounty Journal
        if self.modals.quest_log_open:
            if action in (UIAction.BACK, UIAction.MAP_OR_JOURNAL):
                self.modals.quest_log_open = False
                return True
            if action in (UIAction.NAV_LEFT, UIAction.NAV_UP, UIAction.PREV_ZONE):
                self.modals.step_quest_focus(-1)
                return True
            if action in (UIAction.NAV_RIGHT, UIAction.NAV_DOWN, UIAction.NEXT_ZONE):
                self.modals.step_quest_focus(1)
                return True
            if action == UIAction.CONFIRM:
                aid = self.modals.focused_quest_action()
                if aid:
                    self._dispatch_button(aid)
                return True
            return True

        # 6. Wave 2 Spatial Inventory / Stash / Satchel & Town Merchant overlays (full keyboard & Steam Deck cursor!)
        if self.inventory_ui.is_open and not self.modals.grimoire_open:
            consumed, acts = self.inventory_ui.handle_ui_action(action, self.engine)
            if acts:
                self._apply_inventory_actions(acts)
            return consumed

        if self.merchant_ui.is_open and not self.modals.grimoire_open:
            consumed, acts = self.merchant_ui.handle_ui_action(action, self.engine)
            if acts:
                self._apply_merchant_actions(acts)
            return consumed

        # 7. Victory / Game Over End Screen
        if self.engine.mode in (GameMode.GAME_OVER, GameMode.VICTORY):
            if action in (UIAction.NAV_UP, UIAction.NAV_DOWN, UIAction.NAV_LEFT, UIAction.NAV_RIGHT, UIAction.NEXT_ZONE, UIAction.PREV_ZONE):
                self.modals.end_focus_idx = 1 - (0 if self.modals.end_focus_idx == 0 else 1)
                return True
            if action == UIAction.CONFIRM:
                self._dispatch_button("return_title" if self.modals.end_focus_idx == 0 else "quit_app")
                return True
            return False

        # 8. Cutscenes
        if self.engine.mode == GameMode.CUTSCENE:
            page_step = max(4, self.modals.cutscene_page_lines - 2)
            is_intro = (
                self.engine.current_cutscene is not None
                and self.modals.is_crawl_cutscene_id(self.engine.current_cutscene.cutscene_id)
            )
            if is_intro and action in (UIAction.BACK, UIAction.CONFIRM):
                self._dispatch_button("skip_cutscene")
                return True
            if action == UIAction.CONFIRM:
                if not self.modals.cutscene_reached_bottom:
                    self._scroll_cutscene(page_step)
                else:
                    self._dispatch_button("dismiss_cutscene")
                return True
            if action == UIAction.NAV_UP:
                self._scroll_cutscene(-2)
                return True
            if action == UIAction.NAV_DOWN:
                self._scroll_cutscene(2)
                return True
            return False

        # 9. Quantum Grimoire
        if self.modals.grimoire_open:
            if action == UIAction.BACK:
                self.modals.grimoire_open = False
                return True
            if action in (UIAction.NAV_LEFT, UIAction.PREV_ZONE):
                self.modals.step_grimoire_tier(self.engine, -1)
                return True
            if action in (UIAction.NAV_RIGHT, UIAction.NEXT_ZONE):
                self.modals.step_grimoire_tier(self.engine, 1)
                return True
            if action == UIAction.NAV_UP:
                self.modals.step_grimoire_spell(self.engine, -1)
                return True
            if action == UIAction.NAV_DOWN:
                self.modals.step_grimoire_spell(self.engine, 1)
                return True
            if action == UIAction.CONFIRM:
                aid = self.modals.focused_grimoire_action(self.engine)
                if aid is not None:
                    self._dispatch_button(aid)
                return True
            return True

        # 10. All GameMode.PROMPT screens (universal focus ring + 2D grid & scrollable support!)
        if self.engine.mode == GameMode.PROMPT and self.engine.current_prompt is not None:
            if self._defer_prompt_timer > 0.0:
                return True
            pr = self.engine.current_prompt
            if action == UIAction.BACK:
                if pr.allow_cancel and pr.options:
                    self._consume_result(self.engine.respond(pr.options[-1].key))
                else:
                    self._dispatch_button("toggle_system_menu")
                return True
            if action == UIAction.NEXT_ZONE:
                self.modals.step_prompt_focus(pr, 1)
                return True
            if action == UIAction.PREV_ZONE:
                self.modals.step_prompt_focus(pr, -1)
                return True
            if action in (UIAction.NAV_UP, UIAction.NAV_DOWN, UIAction.NAV_LEFT, UIAction.NAV_RIGHT):
                self.modals.step_prompt_focus_2d(pr, action)
                return True
            if action == UIAction.CONFIRM:
                focused_key = self.modals.focused_prompt_key(pr)
                if focused_key is not None:
                    self._consume_result(self.engine.respond(focused_key))
                return True
            if action == UIAction.MENU:
                self._dispatch_button("toggle_system_menu")
                return True
            return False

        # 11. Combat Action Bar (Option A: focus ring + hotkeys + gamepad!)
        if self.engine.mode == GameMode.COMBAT:
            if action in (UIAction.BACK, UIAction.MENU):
                self._dispatch_button("toggle_system_menu")
                return True
            if action in (UIAction.NAV_LEFT, UIAction.PREV_ZONE):
                self._step_combat_focus(-1)
                return True
            if action in (UIAction.NAV_RIGHT, UIAction.NEXT_ZONE):
                self._step_combat_focus(1)
                return True
            if action == UIAction.CONFIRM:
                self._dispatch_button(self._valid_combat_focus_action())
                return True
            if action == UIAction.QUICK_ACTION and from_gamepad:
                self._dispatch_button("open_grimoire")
                return True
            if action == UIAction.MAP_OR_JOURNAL:
                self._dispatch_button("toggle_quest_log")
                return True
            return False

        # 12. Free Exploration (Town & Dungeon)
        if self.engine.mode in (GameMode.TOWN, GameMode.EXPLORING):
            if action == UIAction.MENU:
                self._dispatch_button("toggle_system_menu")
                return True
            if action == UIAction.INVENTORY:
                self._dispatch_button("open_equip")
                return True
            if action == UIAction.MAP_OR_JOURNAL:
                if self.engine.mode == GameMode.EXPLORING:
                    self.show_automap = not self.show_automap
                else:
                    self._dispatch_button("toggle_quest_log")
                return True
            if action == UIAction.CONFIRM:
                if self._interact_adjacent_world():
                    return True
                if from_gamepad and self.engine.mode == GameMode.EXPLORING:
                    self.path_queue.clear()
                    self._consume_result(self.engine.wait_turn())
                    return True
            if action == UIAction.QUICK_ACTION and from_gamepad and self.engine.mode == GameMode.EXPLORING:
                self._dispatch_button("open_grimoire")
                return True
            if action == UIAction.BACK and from_gamepad:
                self._dispatch_button("toggle_system_menu")
                return True
        return False

    def _handle_key(self, ev: pygame.event.Event) -> None:
        """Process global hotkeys, movement keys, modal shortcuts, and unified Wave 1 focus navigation."""
        from sauengard.gfx.focus import UIAction, translate_key_event

        # GLOBAL FULLSCREEN TOGGLE — works everywhere via F11 or Alt+Enter!
        mods = getattr(ev, "mod", 0)
        if ev.key == pygame.K_F11 or (ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and (mods & pygame.KMOD_ALT)):
            self.toggle_fullscreen()
            return

        if self._queen_demise_fx is not None:
            if ev.key == pygame.K_ESCAPE and float(self._queen_demise_fx.get("age", 0.0)) >= 3.8:
                self.audio.stop_sfx("queen_demise")
                self._finish_queen_demise_fx()
            return

        if self._peewee_cutscene is not None or self._boss_march is not None:
            return

        # Classic "PRESS ANY KEY TO START" transition from SSI Gold Box splash screen into the main menu
        if self.splash_active and self.engine.mode == GameMode.TITLE:
            modifier_keys = {
                pygame.K_LSHIFT,
                pygame.K_RSHIFT,
                pygame.K_LCTRL,
                pygame.K_RCTRL,
                pygame.K_LALT,
                pygame.K_RALT,
                pygame.K_LMETA,
                pygame.K_RMETA,
                pygame.K_CAPSLOCK,
                pygame.K_NUMLOCK,
                pygame.K_SCROLLOCK,
            }
            if ev.key not in modifier_keys:
                self._dismiss_splash()
            return

        # Allow skipping the Eye of the Beholder spiral staircase descent transition cleanly
        if self._stairs_transition is not None:
            if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_ESCAPE):
                self._stairs_transition = None
                self.audio.stop_sfx("stairs_descend")
                self.audio.stop_sfx("elevator_hoist")
                self.audio.stop_sfx("pit_rappel")
            return

        if self._town_portal_fx is not None:
            if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_ESCAPE):
                self._finish_town_portal_fx()
            return

        # Playtest Sandbox hotkey (F9 — ONLY active for playtest heroes!)
        if ev.key == pygame.K_F9 and self.engine.player is not None and self.engine.player.is_playtest:
            if self.modals.sandbox_open:
                self.modals.sandbox_open = False
            else:
                self._dispatch_button("open_sandbox")
            return

        # Playtest Sandbox modal keyboard shortcuts + unified focus navigation
        if self.modals.sandbox_open:
            if ev.key in (pygame.K_ESCAPE, pygame.K_F9):
                self.modals.sandbox_open = False
                return
            ui_act = translate_key_event(ev, allow_wasd=False)
            if ui_act is not None:
                self._handle_ui_action(ui_act)
                return
            if ev.unicode and ev.unicode.lower() == "g":
                self._dispatch_button("playtest:toggle_invulnerable")
            elif ev.unicode and ev.unicode.lower() == "h":
                self._dispatch_button("playtest:full_restore")
            elif ev.unicode and ev.unicode.lower() == "e":
                self._dispatch_button("playtest:stock_all_gear")
            elif ev.unicode and ev.unicode.lower() == "a":
                self._dispatch_button("playtest:recruit_allies")
            return

        # Bestiary keyboard navigation (works cleanly from Title, Town, & ESC Menu!)
        if self.modals.bestiary_open:
            page_step = max(4, self.modals.bestiary_list_visible_rows - 1)
            if ev.key == pygame.K_m:
                self.audio.toggle_mute()
                return
            if ev.key == pygame.K_PAGEUP:
                self.modals.step_bestiary_selection(-page_step, self.engine)
                return
            if ev.key == pygame.K_PAGEDOWN:
                self.modals.step_bestiary_selection(page_step, self.engine)
                return
            if ev.key == pygame.K_HOME:
                self.modals.step_bestiary_selection(-9999, self.engine)
                return
            if ev.key == pygame.K_END:
                self.modals.step_bestiary_selection(9999, self.engine)
                return
            if ev.key == pygame.K_c or (ev.unicode and ev.unicode.lower() == "c"):
                self._dispatch_button("bestiary_play_cry")
                return
            ui_act = translate_key_event(ev, allow_wasd=True)
            if ui_act is not None:
                self._handle_ui_action(ui_act)
            return

        # Settings (Title Screen) / In-Game Expedition Menu: hotkeys + Up/Down/Tab focus + Left/Right volume sliders + Enter/Space
        if self.modals.system_menu_open:
            if self.modals.abandon_confirm_target is not None:
                ui_act = translate_key_event(ev, allow_wasd=False)
                if ui_act is not None:
                    self._handle_ui_action(ui_act)
                return
            if ev.key == pygame.K_m:
                self.audio.toggle_mute()
                return
            ui_act = translate_key_event(ev, allow_wasd=False)
            if ui_act is not None:
                self._handle_ui_action(ui_act)
                return
            ch = ev.unicode.lower() if ev.unicode else ""
            if self.engine.mode == GameMode.TITLE:
                if ch == "t":
                    self._dispatch_button("test_sfx_preview")
                elif ch == "r":
                    self._dispatch_button("reset_audio_defaults")
            else:
                in_dungeon = self.engine.player is not None and not bool(self.engine.player.in_town)
                if ch == "b":
                    self._dispatch_button("open_bestiary")
                elif ch == "t":
                    if self._can_save_now():
                        self._dispatch_button("menu_save_title")
                    elif in_dungeon:
                        self._dispatch_button("menu_confirm_abandon_title")
                    else:
                        self._dispatch_button("return_title")
                elif ch == "q":
                    if self._can_save_now():
                        self._dispatch_button("menu_save_quit")
                    elif in_dungeon:
                        self._dispatch_button("menu_confirm_abandon_quit")
                    else:
                        self._dispatch_button("quit_app")
            return

        # Title screen character creation input (typing in Name box + Tab/Arrows/Enter/Space across all controls!)
        if self.engine.mode == GameMode.TITLE:
            on_name = (self.modals.title_focus_id == "name_input")
            if ev.key == pygame.K_BACKSPACE and on_name:
                self.modals.name_input = self.modals.name_input[:-1]
                if len(self.modals.name_input.strip()) == 0:
                    self.modals.name_too_short_error = False
                return
            if ev.key == pygame.K_TAB:
                self._handle_ui_action(UIAction.PREV_ZONE if (mods & pygame.KMOD_SHIFT) else UIAction.NEXT_ZONE)
                return
            if ev.key in (pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT):
                ui_act = translate_key_event(ev, allow_wasd=False)
                if ui_act is not None:
                    self._handle_ui_action(ui_act)
                return
            if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._handle_ui_action(UIAction.CONFIRM)
                return
            if ev.key == pygame.K_ESCAPE:
                self._handle_ui_action(UIAction.BACK)
                return
            if ev.key == pygame.K_SPACE and not on_name:
                self._handle_ui_action(UIAction.CONFIRM)
                return
            if on_name and ev.unicode and ev.unicode.isprintable() and len(self.modals.name_input) < 20:
                self.modals.name_input += ev.unicode
                if len(self.modals.name_input.strip()) >= 3:
                    self.modals.name_too_short_error = False
            elif not on_name and ev.key == pygame.K_m:
                self.audio.toggle_mute()
            return

        # GLOBAL INSTANT MUTE — works anywhere outside title name entry!
        if ev.key == pygame.K_m:
            self.audio.toggle_mute()
            return

        # Quest & Bounty Journal overlay (Tab/Arrows + Enter/Space + Esc/J)
        if self.modals.quest_log_open:
            if ev.key == pygame.K_j:
                self.modals.quest_log_open = False
                return
            ui_act = translate_key_event(ev, allow_wasd=True)
            if ui_act is not None:
                self._handle_ui_action(ui_act)
            return

        # Diablo / Fate spatial InventoryOverlay hotkeys (Esc restores held item or closes; I toggles Gear closed; M mutes)
        if self.inventory_ui.is_open and not self.modals.grimoire_open:
            if ev.key == pygame.K_m:
                self.audio.toggle_mute()
                return
            consumed, acts = self.inventory_ui.handle_key(ev, self.engine)
            if acts:
                self._apply_inventory_actions(acts)
            if consumed:
                return

        # Diablo / Fate Town Merchant hotkeys (Esc cancels drag or leaves shop; M mutes; digit keys ignored)
        if self.merchant_ui.is_open and not self.modals.grimoire_open:
            if ev.key == pygame.K_m:
                self.audio.toggle_mute()
                return
            consumed, acts = self.merchant_ui.handle_key(ev, self.engine)
            if acts:
                self._apply_merchant_actions(acts)
            if consumed:
                return

        # End-of-game screen (R / Q hotkeys + Tab/Arrows + Enter/Space focus)
        if self.engine.mode in (GameMode.GAME_OVER, GameMode.VICTORY):
            ui_act = translate_key_event(ev, allow_wasd=False)
            if ui_act is not None and self._handle_ui_action(ui_act):
                return
            if ev.key == pygame.K_r or (ev.unicode and ev.unicode.lower() == "r"):
                self._dispatch_button("return_title")
            elif ev.key == pygame.K_q or (ev.unicode and ev.unicode.lower() == "q"):
                self._dispatch_button("quit_app")
            return

        if self.engine.mode == GameMode.CUTSCENE:
            page_step = max(4, self.modals.cutscene_page_lines - 2)
            is_intro = (
                self.engine.current_cutscene is not None
                and self.modals.is_crawl_cutscene_id(self.engine.current_cutscene.cutscene_id)
            )
            if ev.key == pygame.K_PAGEUP:
                self._scroll_cutscene(-page_step)
                return
            if ev.key == pygame.K_PAGEDOWN:
                self._scroll_cutscene(page_step)
                return
            if ev.key == pygame.K_HOME:
                if is_intro:
                    self.modals.cutscene_crawl_active = False
                    self.modals.cutscene_crawl_px = 0.0
                else:
                    self.modals.cutscene_scroll = 0
                return
            if ev.key == pygame.K_END:
                if is_intro:
                    self.modals.cutscene_crawl_active = False
                    self.modals.cutscene_crawl_px = self.modals.cutscene_crawl_max_px
                    self.modals.cutscene_reached_bottom = True
                else:
                    self._scroll_cutscene(self.modals.cutscene_max_scroll)
                return
            ui_act = translate_key_event(ev, allow_wasd=True)
            if ui_act is not None:
                self._handle_ui_action(ui_act)
            return

        if self.modals.grimoire_open:
            if ev.key == pygame.K_q:
                self.modals.grimoire_open = False
                return
            ui_act = translate_key_event(ev, allow_wasd=True)
            if ui_act is not None:
                self._handle_ui_action(ui_act)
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
            # Wait for killing-blow swing/spell animation to complete before accepting Victory prompt dismissal
            if self._defer_prompt_timer > 0.0:
                return
            pr = self.engine.current_prompt
            pr_ctx = pr.context or {}
            is_pointer_menu = bool(pr_ctx.get("pointer_menu"))
            is_scrollable = bool(pr_ctx.get("scrollable"))

            if is_scrollable:
                page_step = max(3, self.modals.prompt_list_visible_rows - 1)
                if ev.key == pygame.K_PAGEUP:
                    self.modals.scroll_prompt_list(-page_step)
                    return
                if ev.key == pygame.K_PAGEDOWN:
                    self.modals.scroll_prompt_list(page_step)
                    return
                if ev.key == pygame.K_HOME:
                    self.modals.prompt_list_scroll = 0
                    return
                if ev.key == pygame.K_END:
                    self.modals.prompt_list_scroll = self.modals.prompt_list_max_scroll
                    return

            if is_pointer_menu and pr.kind == "equipment" and ev.key == pygame.K_i:
                self._dispatch_button("open_equip")
                return

            # Pointer menus also accept WASD; standard prompts use Arrows + Tab/Shift+Tab so letter keys (w/s/a/d) never collide with option keys!
            ui_act = translate_key_event(ev, allow_wasd=is_pointer_menu)
            if ui_act is not None:
                self._handle_ui_action(ui_act)
                return

            if is_pointer_menu:
                # Number keys & letter shortcuts remain disabled in pointer-driven prompts
                return

            ch = ev.unicode.lower() if ev.unicode else ""
            if not ch:
                kname = pygame.key.name(ev.key).lower()
                if len(kname) == 1:
                    ch = kname
            if ch:
                for opt in pr.options:
                    if opt.enabled and opt.key.lower() == ch:
                        self._consume_result(self.engine.respond(opt.key))
                        return
            return

        if self.engine.mode == GameMode.TOWN:
            if ev.key == pygame.K_ESCAPE:
                self._dispatch_button("toggle_system_menu")
            elif ev.key == pygame.K_TAB:
                self.show_automap = not self.show_automap
            elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self._interact_adjacent_world()
            elif ev.key in self._key_to_dir:
                self._held_move_keys = [k for k in self._held_move_keys if k != ev.key]
                self._held_move_keys.append(ev.key)
                direction, _ = self._active_held_direction()
                self._blocked_hold_dir = None
                self.path_queue.clear()
                self._pending_town_action = None
                if direction is not None:
                    if self.town_renderer.is_gliding(self.engine) and (
                        direction in _DIAG_COMPONENTS or not self.engine.can_step_direction(direction)
                    ):
                        self._buffered_tap_dir = direction
                    else:
                        self._buffered_tap_dir = None
                        self._step_held_direction(direction, is_repeat=False)
            elif ev.key == pygame.K_i:
                self._dispatch_button("open_equip")
            elif ev.key == pygame.K_x:
                self._dispatch_button("swap_weapon")
            elif ev.key == pygame.K_b:
                self._dispatch_button("open_bestiary")
            elif ev.key == pygame.K_j:
                self._dispatch_button("toggle_quest_log")
            return

        if self.engine.mode == GameMode.EXPLORING:
            if ev.key == pygame.K_ESCAPE:
                self._dispatch_button("toggle_system_menu")
            elif ev.key == pygame.K_TAB:
                # Option A: Tab stays Automap toggle during free dungeon walking!
                self.show_automap = not self.show_automap
            elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._interact_adjacent_world()
            elif ev.key in self._key_to_dir:
                self._held_move_keys = [k for k in self._held_move_keys if k != ev.key]
                self._held_move_keys.append(ev.key)
                direction, _ = self._active_held_direction()
                self._blocked_hold_dir = None
                self.path_queue.clear()
                if direction is not None:
                    if self.renderer.is_gliding(self.engine) and (
                        direction in _DIAG_COMPONENTS or not self.engine.can_step_direction(direction)
                    ):
                        self._buffered_tap_dir = direction
                    else:
                        self._buffered_tap_dir = None
                        self._step_held_direction(direction, is_repeat=False)
            elif ev.key in (pygame.K_SPACE, pygame.K_KP5):
                self.path_queue.clear()
                self._consume_result(self.engine.wait_turn())
            elif ev.key == pygame.K_q:
                self._dispatch_button("open_grimoire")
            elif ev.key == pygame.K_i:
                self._dispatch_button("open_equip")
            elif ev.key == pygame.K_r:
                self._dispatch_button("open_camp")
            elif ev.key == pygame.K_x:
                self._dispatch_button("swap_weapon")
            elif ev.key == pygame.K_j:
                self._dispatch_button("toggle_quest_log")
            elif ev.key == pygame.K_b:
                self._dispatch_button("open_bestiary")
            elif ev.key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4, pygame.K_5, pygame.K_6):
                self._dispatch_button(f"use_belt:{ev.key - pygame.K_1}")
            return

        if self.engine.mode == GameMode.COMBAT:
            ui_act = translate_key_event(ev, allow_wasd=False)
            if ui_act is not None and self._handle_ui_action(ui_act):
                return
            if ev.key == pygame.K_f:
                self._dispatch_button("combat_attack")
            elif ev.key == pygame.K_q:
                self._dispatch_button("open_grimoire")
            elif ev.key == pygame.K_j:
                self._dispatch_button("toggle_quest_log")
            elif ev.key == pygame.K_b:
                self._dispatch_button("open_bestiary")
            elif ev.key == pygame.K_e:
                self._dispatch_button("combat_evade")
            elif ev.key in (pygame.K_x, pygame.K_w):
                self._dispatch_button("swap_weapon")
            elif ev.key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4, pygame.K_5, pygame.K_6):
                self._dispatch_button(f"use_belt:{ev.key - pygame.K_1}")

    def run(self) -> None:
        """Run the main 60 FPS graphical loop until the user closes the window."""
        while self.running:
            dt = min(0.05, self.clock.tick(60) / 1000.0)
            for ev in pygame.event.get():
                self.handle_event(ev)
            self.update(dt)
            self.render_frame()
        pygame.quit()
