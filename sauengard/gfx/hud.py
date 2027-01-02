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
    HUD_COIN_BRIGHT,
    HUD_GOLD_BRIGHT,
    HUD_LABEL,
    HUD_SUBTITLE,
    HUD_VALUE,
    HUD_VALUE_BRIGHT,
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
        # Pre-cached zero-allocation HUD/viewport affliction glow, venom drip, & grave-mist assets
        self._badge_glow_cache: dict[tuple[str, int, int], pygame.Surface] = {}
        self._portrait_tint_scratch: pygame.Surface | None = None
        self._venom_bead_surf: pygame.Surface | None = None
        self._venom_trail_surf: pygame.Surface | None = None
        self._necro_mist_surf: pygame.Surface | None = None
        self.belt_slot_rects: dict[int, pygame.Rect] = {}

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

    @staticmethod
    def _lub_dub_wave(t_sec: float, hz: float) -> float:
        """Return an organic double-beat heartbeat pulse in [0.0, 1.0] (synced with low-HP crimson dread)."""
        phase = (t_sec * hz) % 1.0
        thump1 = math.exp(-((phase - 0.14) / 0.075) ** 2)
        thump2 = 0.68 * math.exp(-((phase - 0.34) / 0.085) ** 2)
        return min(1.0, thump1 + thump2)

    @staticmethod
    def _spectral_swell(t_sec: float, hz: float) -> float:
        """Return a slower, deeper eerie grave-rot swell in [0.0, 1.0] for Necrosis."""
        w = 0.5 - 0.5 * math.cos(t_sec * math.tau * hz)
        return w ** 1.35

    def _affliction_pulses(self, p: object) -> tuple[float, float, float, float, bool]:
        """Compute `(t_sec, hp_pulse, poison_pulse, necro_pulse, low_hp_active)` with low-HP acceleration."""
        t_sec = pygame.time.get_ticks() / 1000.0
        hp = int(getattr(p, "hit_points", 1))
        max_hp = max(1, int(getattr(p, "maximum_hit_points", 1)))
        hp_ratio = max(0.0, min(1.0, hp / float(max_hp)))
        low_hp_active = 0 < hp <= max(1, int(math.ceil(max_hp * 0.35)))
        low_sev = max(0.0, min(1.0, (0.35 - hp_ratio) / 0.35)) if low_hp_active else 0.0
        # Heartbeat accelerates smoothly under 35% HP so critical danger feels urgent
        hp_pulse = self._lub_dub_wave(t_sec, 0.85 + 0.55 * low_sev)
        poison_pulse = self._lub_dub_wave(t_sec, 0.80 + 0.52 * low_sev)
        necro_pulse = self._spectral_swell(t_sec, 0.54 + 0.36 * low_sev)
        return t_sec, hp_pulse, poison_pulse, necro_pulse, low_hp_active

    def _get_badge_glow_surface(self, kind: str, w: int, h: int) -> pygame.Surface:
        """Build ONCE and cache a soft 3-ring rounded outer glow halo for HUD badges / HP bar (0 allocs/frame)."""
        key = (kind, int(w), int(h))
        cached = self._badge_glow_cache.get(key)
        if cached is not None:
            return cached
        if len(self._badge_glow_cache) > 24:
            self._badge_glow_cache.clear()
        pad = 6
        surf = pygame.Surface((w + pad * 2, h + pad * 2), pygame.SRCALPHA)
        if kind == "poison":
            rgb = (54, 224, 92)
        elif kind == "necrotic":
            rgb = (176, 84, 242)
        else:
            rgb = (232, 42, 54)
        for ring, (inflate_px, alpha) in enumerate(((5, 34), (3, 72), (1, 128))):
            rr = pygame.Rect(
                pad - inflate_px,
                pad - inflate_px,
                w + inflate_px * 2,
                h + inflate_px * 2,
            )
            pygame.draw.rect(surf, (*rgb, alpha), rr, 2, border_radius=4 + inflate_px // 2)
        self._badge_glow_cache[key] = surf
        return surf

    def _get_venom_drip_sprites(self) -> tuple[pygame.Surface, pygame.Surface]:
        """Build ONCE and cache a tiny glistening emerald venom teardrop bead + tapered vertical streak."""
        if self._venom_bead_surf is not None and self._venom_trail_surf is not None:
            return self._venom_bead_surf, self._venom_trail_surf

        # 10x18 viscous teardrop with translucent emerald body, bright bottom meniscus, & tiny specular glint
        bead = pygame.Surface((10, 18), pygame.SRCALPHA)
        # Soft outer toxic aura
        pygame.draw.ellipse(bead, (36, 152, 54, 58), pygame.Rect(0, 4, 10, 14))
        # Tapered droplet silhouette
        pts = [(5, 0), (8, 8), (9, 12), (7, 16), (5, 17), (3, 16), (1, 12), (2, 8)]
        pygame.draw.polygon(bead, (46, 184, 68, 168), pts)
        # Richer emerald bulbous core & bright pale-chartreuse bottom meniscus
        pygame.draw.ellipse(bead, (82, 226, 98, 195), pygame.Rect(2, 7, 6, 9))
        pygame.draw.ellipse(bead, (176, 255, 164, 220), pygame.Rect(3, 11, 4, 4))
        # Tiny wet specular highlight
        pygame.draw.circle(bead, (232, 255, 224, 235), (4, 10), 1)
        self._venom_bead_surf = bead

        # 6x72 alpha-tapered vertical viscous streak (drawn via clipped `area=` rect -> 0 scaling/frame!)
        trail_h = 72
        trail = pygame.Surface((6, trail_h), pygame.SRCALPHA)
        for yy in range(trail_h):
            u = yy / float(trail_h - 1)  # 0 at top root, 1 right behind the bead
            a_outer = int(round((14 + 54 * (u ** 1.3)) * (0.45 + 0.55 * math.sin(u * math.pi * 0.85 + 0.15))))
            a_core = int(round(28 + 115 * (u ** 1.5)))
            pygame.draw.line(trail, (34, 148, 52, a_outer), (1, yy), (4, yy))
            pygame.draw.line(trail, (96, 232, 108, a_core), (2, yy), (3, yy))
        self._venom_trail_surf = trail
        return bead, trail

    def _get_necro_mist_sprite(self) -> pygame.Surface:
        """Build ONCE and cache a soft radial pale-violet / grave-ash corner mist wisp (0 allocs/frame)."""
        if self._necro_mist_surf is not None:
            return self._necro_mist_surf
        mw, mh = 84, 52
        mist = pygame.Surface((mw, mh), pygame.SRCALPHA)
        cx, cy = mw // 2, mh // 2
        for ring in range(8):
            frac = 1.0 - (ring / 8.0)
            rx = max(6, int(round((mw * 0.48) * frac)))
            ry = max(4, int(round((mh * 0.46) * frac)))
            # Restrained dark-bruise violet fading toward cold pale lavender core
            r = int(116 + 52 * (1.0 - frac))
            g = int(46 + 44 * (1.0 - frac))
            b = int(166 + 48 * (1.0 - frac))
            a = int(round(24 * ((1.0 - frac) ** 0.7 + 0.28)))
            pygame.draw.ellipse(mist, (r, g, b, a), pygame.Rect(cx - rx, cy - ry, rx * 2, ry * 2))
        self._necro_mist_surf = mist
        return mist

    def _draw_poison_frame_drips(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        t_sec: float,
        poison_pulse: float,
    ) -> None:
        """Draw slow viscous emerald venom rivulets seeping down the top viewport frame (center 80% stays clear)."""
        bead, trail = self._get_venom_drip_sprites()
        bw, bh = bead.get_size()
        tw, th = trail.get_size()
        # Deterministic streams strictly hugging the top iron border & flanks (staying clear of center & automap!)
        # Tuple: (x_frac, period_s, phase_offset, max_drop_px)
        streams = (
            (0.030, 5.4, 0.12, 92),
            (0.095, 6.8, 0.58, 68),
            (0.185, 5.9, 0.34, 80),
            (0.305, 7.2, 0.79, 54),
            (0.455, 6.5, 0.21, 50),
            (0.605, 6.1, 0.67, 64),
            (0.725, 5.6, 0.44, 78),
            (0.985, 4.9, 0.88, 96),
        )
        max_reach = min(108, max(44, int(viewport.height * 0.19)))
        prev_clip = surface.get_clip()
        surface.set_clip(viewport)
        try:
            pulse_boost = 0.78 + 0.22 * poison_pulse
            for x_frac, period, off, drop_px in streams:
                u = ((t_sec / period) + off) % 1.0
                sx = viewport.left + int(round(viewport.width * x_frac))
                reach = min(max_reach, drop_px)
                if u < 0.22:
                    # Bead swelling along the top frame lip before breaking loose
                    su = u / 0.22
                    drop_y = int(round(su * 7.0))
                    trail_len = 0
                    alpha = int(round((70 + 145 * su) * pulse_boost))
                elif u < 0.84:
                    # Viscous gravity crawl down the glass/iron frame with glistening trailing thread
                    cu = (u - 0.22) / 0.62
                    drop_y = 7 + int(round((cu ** 1.55) * reach))
                    trail_len = min(th, max(6, int(round(drop_y * 0.82))))
                    alpha = int(round((215 - 35 * cu) * pulse_boost))
                else:
                    # Thins and fades cleanly before ever reaching the center dungeon floor
                    fu = (u - 0.84) / 0.16
                    drop_y = 7 + reach + int(round(fu * 14.0))
                    trail_len = min(th, max(4, int(round((1.0 - fu) * 32.0))))
                    alpha = int(round((180 * (1.0 - fu)) * pulse_boost))

                alpha = max(0, min(245, alpha))
                if alpha <= 6:
                    continue
                if trail_len >= 4:
                    trail_a = max(6, int(round(alpha * 0.78)))
                    trail.set_alpha(trail_a)
                    # Slice the bottom `trail_len` pixels of `trail` so the bright meniscus meets the bead cleanly
                    area = pygame.Rect(0, th - trail_len, tw, trail_len)
                    surface.blit(trail, (sx - tw // 2, viewport.top + max(0, drop_y - trail_len + 4)), area=area)
                bead.set_alpha(alpha)
                surface.blit(bead, (sx - bw // 2, viewport.top + drop_y - 4))
            bead.set_alpha(255)
            trail.set_alpha(255)
        finally:
            surface.set_clip(prev_clip)

    def _draw_necrotic_corner_mist(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        t_sec: float,
        necro_pulse: float,
    ) -> None:
        """Draw slow creeping violet-ash grave-mist tendrils along the bottom edge & lower corners."""
        mist = self._get_necro_mist_sprite()
        mw, mh = mist.get_size()
        # Deterministic wisps hugging the bottom frame & lower corners (0 center obstruction)
        # Tuple: (x_frac, period_s, phase_offset, drift_dir)
        wisps = (
            (0.04, 6.4, 0.05, 1.0),
            (0.14, 7.8, 0.42, 1.0),
            (0.28, 8.6, 0.71, 0.6),
            (0.72, 8.2, 0.28, -0.6),
            (0.86, 7.4, 0.63, -1.0),
            (0.96, 6.0, 0.89, -1.0),
        )
        prev_clip = surface.get_clip()
        surface.set_clip(viewport)
        try:
            swell_k = 0.52 + 0.48 * necro_pulse
            for x_frac, period, off, drift_dir in wisps:
                u = ((t_sec / period) + off) % 1.0
                env = math.sin(u * math.pi)
                a = max(0, min(175, int(round(135 * env * swell_k))))
                if a <= 6:
                    continue
                bx = viewport.left + int(round(viewport.width * x_frac + drift_dir * (u - 0.5) * 28.0))
                by = viewport.bottom - int(round(6 + u * 30.0))
                mist.set_alpha(a)
                surface.blit(mist, (bx - mw // 2, by - mh // 2))
            mist.set_alpha(255)
        finally:
            surface.set_clip(prev_clip)

    def draw_affliction_vignette(self, surface: pygame.Surface, viewport: pygame.Rect, engine: GameEngine) -> None:
        """Render synced pulsing peripheral vignette + top-frame venom drips (Poison) & corner grave-mist (Necrosis)."""
        p = engine.player
        if p is None or not (p.poisoned or p.necrotic):
            return
        if viewport.width <= 8 or viewport.height <= 8:
            return
        t_sec, _hp_pulse, poison_pulse, necro_pulse, _low_hp = self._affliction_pulses(p)
        mode = "both" if (p.poisoned and p.necrotic) else ("poison" if p.poisoned else "necrotic")
        vig = self._get_affliction_vignette_surface(viewport.width, viewport.height, mode)
        if mode == "poison":
            vig_pulse = 0.52 + 0.48 * poison_pulse
        elif mode == "necrotic":
            vig_pulse = 0.48 + 0.52 * necro_pulse
        else:
            vig_pulse = 0.52 + 0.48 * max(poison_pulse, necro_pulse)
        vig.set_alpha(int(round(255 * vig_pulse)))
        surface.blit(vig, viewport.topleft)
        vig.set_alpha(255)

        # Top-frame viscous emerald venom drips when Poisoned + creeping bottom/corner violet grave-mist when Necrotic
        if p.poisoned:
            self._draw_poison_frame_drips(surface, viewport, t_sec, poison_pulse)
        if p.necrotic:
            self._draw_necrotic_corner_mist(surface, viewport, t_sec, necro_pulse)

        # Crisp pulsing 2px edge hairline synced to each affliction's organic rhythm
        if mode == "both":
            p_col = (int(66 + 68 * poison_pulse), int(186 + 62 * poison_pulse), int(78 + 44 * poison_pulse))
            n_col = (int(142 + 68 * necro_pulse), int(64 + 52 * necro_pulse), int(202 + 50 * necro_pulse))
            pygame.draw.line(surface, p_col, viewport.topleft, (viewport.right - 1, viewport.top), 2)
            pygame.draw.line(surface, p_col, viewport.topleft, (viewport.left, viewport.bottom - 1), 2)
            pygame.draw.line(surface, n_col, (viewport.left, viewport.bottom - 1), (viewport.right - 1, viewport.bottom - 1), 2)
            pygame.draw.line(surface, n_col, (viewport.right - 1, viewport.top), (viewport.right - 1, viewport.bottom - 1), 2)
        elif mode == "poison":
            edge = (int(64 + 70 * poison_pulse), int(182 + 66 * poison_pulse), int(76 + 46 * poison_pulse))
            pygame.draw.rect(surface, edge, viewport, 2)
        else:
            edge = (int(138 + 72 * necro_pulse), int(62 + 54 * necro_pulse), int(198 + 54 * necro_pulse))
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
        _t_sec, hp_pulse, poison_pulse, necro_pulse, low_hp_active = self._affliction_pulses(p)
        p_box = pygame.Rect(x, y, 48, 48)
        pygame.draw.rect(surface, PANEL_INNER, p_box, border_radius=4)
        hero_port = self.assets.get_hero_portrait(p, 44, 44, square_crop=True)
        if hero_port is not None:
            surface.blit(hero_port, (p_box.x + 2, p_box.y + 2))
        else:
            surface.blit(self.assets.get_player_sprite(p, size=44), (p_box.x + 2, p_box.y + 2))
        if p.poisoned or p.necrotic:
            # Reused 44x44 scratch surface (0 per-frame allocations!) synced to Poison/Necrotic rhythm
            tint_surf = self._portrait_tint_scratch
            if tint_surf is None:
                tint_surf = pygame.Surface((44, 44), pygame.SRCALPHA)
                self._portrait_tint_scratch = tint_surf
            if p.poisoned and p.necrotic:
                use_p = poison_pulse >= necro_pulse
                dom_p = poison_pulse if use_p else necro_pulse
                t_rgb = (64, 214, 88) if use_p else (178, 86, 236)
                bdr_col = (
                    int(74 + (182 - 74) * (1.0 - poison_pulse * 0.65)),
                    int(224 + (86 - 224) * (1.0 - poison_pulse * 0.65)),
                    int(94 + (242 - 94) * (1.0 - poison_pulse * 0.65)),
                )
            elif p.poisoned:
                dom_p = poison_pulse
                t_rgb = (64, 214, 88)
                bdr_col = (int(58 + 72 * dom_p), int(176 + 74 * dom_p), int(72 + 54 * dom_p))
            else:
                dom_p = necro_pulse
                t_rgb = (178, 86, 236)
                bdr_col = (int(134 + 78 * dom_p), int(62 + 56 * dom_p), int(192 + 58 * dom_p))
            tint_surf.fill((*t_rgb, int(18 + 34 * dom_p)))
            surface.blit(tint_surf, (p_box.x + 2, p_box.y + 2))
            pygame.draw.rect(surface, bdr_col, p_box, 2, border_radius=4)
        else:
            pygame.draw.rect(surface, BORDER_GOLD, p_box, 1, border_radius=4)

        hdr_x = p_box.right + 10
        draw_text_shadow(surface, self.fonts.heading, p.name, (236, 212, 162), (hdr_x, y))
        lvl_txt = f"Lv {p.level} ({p.level}d{p.hit_dice}) • QLv {p.quantum_level} • AC {p.armor_class} • XP {p.experience}"
        draw_text_shadow(surface, self.fonts.small, lvl_txt, HUD_SUBTITLE, (hdr_x, y + 28))
        y += 54

        # Glossy Beveled HP & Quantum Resource Bars (with synced crimson heartbeat pulse at <= 35% HP!)
        hp_rect = pygame.Rect(x, y, w, 24)
        if low_hp_active:
            # Outer arterial crimson halo pulsing on the lub-dub heartbeat
            hp_halo = self._get_badge_glow_surface("low_hp", hp_rect.width, hp_rect.height)
            hp_halo.set_alpha(int(round(58 + 182 * hp_pulse)))
            surface.blit(hp_halo, (hp_rect.x - 6, hp_rect.y - 6))
            hp_halo.set_alpha(255)
            # Subtle 1px in-place bar pump on peak heartbeat
            hp_draw_rect = hp_rect.inflate(2, 2) if hp_pulse > 0.60 else hp_rect
            hp_fill = (
                min(255, int(BLOOD_RED[0] + (248 - BLOOD_RED[0]) * hp_pulse)),
                min(255, int(BLOOD_RED[1] + (64 - BLOOD_RED[1]) * hp_pulse)),
                min(255, int(BLOOD_RED[2] + (68 - BLOOD_RED[2]) * hp_pulse)),
            )
            hp_bg = (
                min(255, int(BLOOD_DARK[0] + 38 * hp_pulse)),
                BLOOD_DARK[1],
                BLOOD_DARK[2],
            )
        else:
            hp_draw_rect = hp_rect
            hp_fill = OVERAGE_GLOW if p.hit_points > p.maximum_hit_points else BLOOD_RED
            hp_bg = BLOOD_DARK

        draw_resource_bar(
            surface,
            hp_draw_rect,
            p.hit_points,
            p.maximum_hit_points,
            bg_color=hp_bg,
            fill_color=hp_fill,
            label=f"HP   {p.hit_points} / {p.maximum_hit_points}",
            font=self.fonts.small_bold,
        )
        if p.poisoned or p.necrotic:
            glow_r = hp_draw_rect.inflate(2, 2)
            if p.poisoned and p.necrotic:
                p_bdr = (int(66 + 70 * poison_pulse), int(186 + 66 * poison_pulse), int(78 + 48 * poison_pulse))
                n_bdr = (int(142 + 72 * necro_pulse), int(64 + 54 * necro_pulse), int(202 + 50 * necro_pulse))
                pygame.draw.line(surface, p_bdr, (glow_r.left + 2, glow_r.top), (glow_r.right - 2, glow_r.top), 2)
                pygame.draw.line(surface, n_bdr, (glow_r.left + 2, glow_r.bottom - 1), (glow_r.right - 2, glow_r.bottom - 1), 2)
                pygame.draw.line(surface, p_bdr, (glow_r.left, glow_r.top + 2), (glow_r.left, glow_r.centery), 2)
                pygame.draw.line(surface, n_bdr, (glow_r.left, glow_r.centery), (glow_r.left, glow_r.bottom - 2), 2)
                pygame.draw.line(surface, p_bdr, (glow_r.right - 1, glow_r.top + 2), (glow_r.right - 1, glow_r.centery), 2)
                pygame.draw.line(surface, n_bdr, (glow_r.right - 1, glow_r.centery), (glow_r.right - 1, glow_r.bottom - 2), 2)
            elif p.poisoned:
                p_bdr = (int(64 + 74 * poison_pulse), int(184 + 68 * poison_pulse), int(76 + 50 * poison_pulse))
                pygame.draw.rect(surface, p_bdr, glow_r, 2, border_radius=4)
            else:
                n_bdr = (int(138 + 76 * necro_pulse), int(62 + 56 * necro_pulse), int(198 + 54 * necro_pulse))
                pygame.draw.rect(surface, n_bdr, glow_r, 2, border_radius=4)
        elif low_hp_active:
            c_bdr = (min(255, int(172 + 82 * hp_pulse)), int(32 + 42 * hp_pulse), int(38 + 38 * hp_pulse))
            pygame.draw.rect(surface, c_bdr, hp_draw_rect.inflate(2, 2), 2, border_radius=4)
        y += 28

        # Prominent Throbbing Affliction Alert Banner(s) directly beneath the HP bar!
        # Poison rides an urgent lub-dub heartbeat; Necrotic rides a deeper eerie spectral swell.
        if p.poisoned or p.necrotic:
            from sauengard.core.inventory import (
                BELT_ATTR_BY_ITEM_ID,
                BELT_ATTR_BY_ITEM_TYPE,
                belt_consumable_count,
                ensure_belt_slots_len,
                pack_consumable_count,
            )

            belt_slots = ensure_belt_slots_len(p)

            def _first_belt_slot_for(target_attr: str) -> int | None:
                for b_i, b_it in enumerate(belt_slots):
                    if b_it is None:
                        continue
                    a = BELT_ATTR_BY_ITEM_ID.get(b_it.id) or BELT_ATTR_BY_ITEM_TYPE.get(b_it.item_type)
                    if a == target_attr:
                        return b_i
                return None

            can_click_cure = engine.mode in (GameMode.EXPLORING, GameMode.COMBAT)
            affliction_rows: list[
                tuple[str, str, str, str, str, int, tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], float]
            ] = []
            if p.poisoned:
                p_dmg = p.effective_poison_dmg()
                p_rem = max(1, p.effective_poison_remaining())
                v_slot = _first_belt_slot_for("antidotes")
                v_cnt = belt_consumable_count(p, "antidotes")
                v_pack = pack_consumable_count(p, "antidotes")
                v_act = f"use_belt:{v_slot}" if v_slot is not None else ""
                v_key = str(v_slot + 1) if v_slot is not None else ("Pack" if v_pack > 0 else "Belt")
                affliction_rows.append(
                    (
                        "poison",
                        "POISONED",
                        f"-{p_dmg} HP/t ({p_rem}t) • -2 Hit",
                        v_act,
                        v_key,
                        v_cnt,
                        (16, 36, 20),
                        POISON_GREEN,
                        (164, 255, 148),
                        poison_pulse,
                    )
                )
            if p.necrotic:
                n_dmg = p.effective_necrotic_dmg()
                n_rem = max(1, p.effective_necrotic_remaining())
                c_slot = _first_belt_slot_for("elixirs")
                c_cnt = belt_consumable_count(p, "elixirs")
                c_pack = pack_consumable_count(p, "elixirs")
                c_act = f"use_belt:{c_slot}" if c_slot is not None else ""
                c_key = str(c_slot + 1) if c_slot is not None else ("Pack" if c_pack > 0 else "Belt")
                affliction_rows.append(
                    (
                        "necrotic",
                        "NECROTIC",
                        f"-{n_dmg} HP/t ({n_rem}t) • 1/2 Heal",
                        c_act,
                        c_key,
                        c_cnt,
                        (32, 14, 42),
                        NECRO_PURPLE,
                        (234, 178, 255),
                        necro_pulse,
                    )
                )

            banner_h = 23
            for kind, title_txt, detail_txt, act_id, hotkey, cnt, base_bg, accent, peak_hi, b_pulse in affliction_rows:
                base_br = pygame.Rect(x, y, w, banner_h)
                # 1. Pre-cached soft 3-ring outer glow halo breathing around the badge (0 allocs/frame!)
                halo = self._get_badge_glow_surface(kind, w, banner_h)
                halo.set_alpha(int(round(46 + 196 * b_pulse)))
                surface.blit(halo, (base_br.x - 6, base_br.y - 6))
                halo.set_alpha(255)

                # 2. Subtle centered 1-2px in-place pump on beat peak (layout y stays 100% locked!)
                pump_px = 2 if b_pulse > 0.78 else (1 if b_pulse > 0.42 else 0)
                br = base_br.inflate(pump_px * 2, pump_px * 2) if pump_px > 0 else base_br

                bg_col = (
                    min(255, int(base_bg[0] + accent[0] * (0.08 + 0.34 * b_pulse))),
                    min(255, int(base_bg[1] + accent[1] * (0.08 + 0.34 * b_pulse))),
                    min(255, int(base_bg[2] + accent[2] * (0.08 + 0.34 * b_pulse))),
                )
                bdr_c = (
                    min(255, int(accent[0] * 0.62 + peak_hi[0] * (0.38 * b_pulse))),
                    min(255, int(accent[1] * 0.62 + peak_hi[1] * (0.38 * b_pulse))),
                    min(255, int(accent[2] * 0.62 + peak_hi[2] * (0.38 * b_pulse))),
                )
                title_c = (
                    min(255, int(accent[0] * (0.82 - 0.12 * b_pulse) + peak_hi[0] * (0.18 + 0.42 * b_pulse))),
                    min(255, int(accent[1] * (0.82 - 0.12 * b_pulse) + peak_hi[1] * (0.18 + 0.42 * b_pulse))),
                    min(255, int(accent[2] * (0.82 - 0.12 * b_pulse) + peak_hi[2] * (0.18 + 0.42 * b_pulse))),
                )
                pygame.draw.rect(surface, bg_col, br, border_radius=3)
                # Left pulsing urgency bar (thickens slightly on peak beat)
                bar_w = 5 if b_pulse > 0.55 else 4
                pygame.draw.rect(surface, bdr_c, pygame.Rect(br.x, br.y, bar_w, br.height), border_radius=2)
                pygame.draw.rect(surface, bdr_c, br, 2 if b_pulse > 0.45 else 1, border_radius=3)

                # Compact crisp icon pulsing with the beat (swelling venom drop / flaring skull-orb)
                icx = base_br.x + 13
                icy = base_br.centery
                ir_grow = 1 if b_pulse > 0.52 else 0
                if kind == "poison":
                    pts = [
                        (icx, icy - 6 - ir_grow),
                        (icx + 4 + ir_grow, icy + 1),
                        (icx, icy + 6 + ir_grow),
                        (icx - 4 - ir_grow, icy + 1),
                    ]
                    pygame.draw.polygon(surface, title_c, pts)
                    pygame.draw.circle(surface, (232, 255, 226), (icx - 1, icy), 1 + (1 if b_pulse > 0.72 else 0))
                else:
                    pygame.draw.circle(surface, title_c, (icx, icy - 1), 5 + ir_grow)
                    pygame.draw.rect(surface, title_c, pygame.Rect(icx - 3, icy + 2, 6, 3))
                    eye_col = (242, 212, 255) if b_pulse > 0.65 else (24, 12, 32)
                    pygame.draw.circle(surface, eye_col, (icx - 2, icy - 1), 1)
                    pygame.draw.circle(surface, eye_col, (icx + 2, icy - 1), 1)

                # Right cure hotkey pill ([1]-[6] xN on belt, or In Pack / None) — pulses warmly when ready on belt!
                cure_lbl = f"[{hotkey}] x{cnt}" if cnt > 0 else ("In Pack" if hotkey == "Pack" else "No Cure")
                if cnt > 0:
                    cure_col = (
                        min(255, int(TEXT_GOLD[0] + (255 - TEXT_GOLD[0]) * 0.45 * b_pulse)),
                        min(255, int(TEXT_GOLD[1] + (255 - TEXT_GOLD[1]) * 0.45 * b_pulse)),
                        min(255, int(TEXT_GOLD[2] + (235 - TEXT_GOLD[2]) * 0.45 * b_pulse)),
                    )
                    pill_bg = (
                        min(255, int(24 + accent[0] * 0.24 * b_pulse)),
                        min(255, int(20 + accent[1] * 0.24 * b_pulse)),
                        min(255, int(28 + accent[2] * 0.24 * b_pulse)),
                    )
                else:
                    cure_col = TEXT_MUTED
                    pill_bg = (28, 26, 32)
                cure_surf = self.fonts.micro.render(cure_lbl, True, cure_col)
                pill_w = cure_surf.get_width() + 10
                pill_r = pygame.Rect(base_br.right - pill_w - 5, base_br.y + 3, pill_w, base_br.height - 6)
                pygame.draw.rect(surface, pill_bg, pill_r, border_radius=3)
                pygame.draw.rect(surface, title_c if cnt > 0 else (72, 66, 78), pill_r, 1, border_radius=3)
                surface.blit(cure_surf, (pill_r.x + 5, pill_r.y + 1))

                # Left title + middle tactical breakdown
                t_surf = self.fonts.small_bold.render(title_txt, True, title_c)
                surface.blit(t_surf, (base_br.x + 23, base_br.y + 4))
                det_x = base_br.x + 23 + t_surf.get_width() + 7
                max_det_w = max(40, pill_r.left - det_x - 6)
                d_txt = detail_txt
                if self.fonts.micro.size(d_txt)[0] > max_det_w:
                    # Graceful compact fallback on narrow screens
                    d_txt = d_txt.replace(" HP/t", "/t").replace(" • ", " ")
                d_surf = self.fonts.micro.render(d_txt, True, TEXT_BONE)
                surface.blit(d_surf, (det_x, base_br.y + 5))

                # Allow clicking the danger banner directly to drink the belt cure vial/elixir
                if can_click_cure and cnt > 0 and act_id:
                    self.buttons.append(UIButton(base_br, act_id, title_txt, enabled=True))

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
            (gold_r, "GOLD", f"{p.gold:,} GP", HUD_COIN_BRIGHT, (88, 78, 66)),
            (slain_r, "FOES SLAIN", f"{p.vanquished_foes}", HUD_VALUE_BRIGHT, (86, 56, 62)),
        ):
            pygame.draw.rect(surface, PANEL_INNER, card_r, border_radius=3)
            pygame.draw.rect(surface, bdr, card_r, 1, border_radius=3)
            surface.blit(self.fonts.micro.render(lbl, True, HUD_LABEL), (card_r.x + 7, card_r.y + 4))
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
            pygame.draw.rect(surface, (68, 62, 74), card_r, 1, border_radius=3)
            surface.blit(self.fonts.micro.render(lbl, True, HUD_LABEL), (cx + 6, cy + 5))
            v_str = f"{val} ({mod:+d})"
            v_col = HUD_GOLD_BRIGHT if mod > 0 else ((248, 102, 108) if mod < 0 else HUD_VALUE_BRIGHT)
            v_surf = self.fonts.micro.render(v_str, True, v_col)
            surface.blit(v_surf, (card_r.right - v_surf.get_width() - 6, cy + 5))
        y += card_h * 2 + 10

        # Derived Senses Row: Wyrd-Sight (scales torchlight from Lv + WIS/INT + Allies) & Stealth
        sense_h = 21
        sense_half = (w - 6) // 2
        ws_val = engine.effective_wyrd_sight() if engine.mode != GameMode.TOWN else p.wyrd_sight
        ws_r = pygame.Rect(x, y, sense_half, sense_h)
        st_r = pygame.Rect(x + sense_half + 6, y, w - sense_half - 6, sense_h)
        ws_col = (208, 174, 255) if ws_val >= 4.0 else (HUD_GOLD_BRIGHT if ws_val >= 3.1 else HUD_VALUE)
        st_col = (116, 236, 152) if p.stealth > 0 else HUD_VALUE
        for card_r, lbl, val_str, val_col, bdr in (
            (ws_r, "WYRD-SIGHT", f"{ws_val:.1f}", ws_col, (92, 68, 118)),
            (st_r, "STEALTH", f"{p.stealth:+d}" if p.stealth != 0 else "0", st_col, (68, 92, 76)),
        ):
            pygame.draw.rect(surface, PANEL_INNER, card_r, border_radius=3)
            pygame.draw.rect(surface, bdr, card_r, 1, border_radius=3)
            surface.blit(self.fonts.micro.render(lbl, True, HUD_LABEL), (card_r.x + 6, card_r.y + 4))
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
                stat_col = (248, 92, 96)
                stat_txt = f"{stat} !"
            elif wear_penalty == -1:
                bdr_col = (228, 166, 72)
                stat_col = (248, 188, 88)
                stat_txt = f"{stat} *"
            else:
                bdr_col = (78, 70, 84) if highlight else (58, 53, 66)
                stat_col = HUD_GOLD_BRIGHT if highlight else HUD_SUBTITLE
                stat_txt = stat
            pygame.draw.rect(surface, bdr_col, r, 1, border_radius=3)
            t_surf = self.fonts.micro.render(tag, True, HUD_LABEL)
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
            is_empty_slot = name in ("No Shield", "Bare Fists")
            if wear_penalty < 0:
                name_col = stat_col
            elif highlight:
                name_col = HUD_VALUE_BRIGHT
            elif is_empty_slot:
                name_col = HUD_SUBTITLE
            else:
                name_col = HUD_VALUE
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
        clk_badge = f"+{p.cloak.ac}AC +{p.cloak.stealth}Stl" if p.cloak.ac > 0 else f"+{p.cloak.stealth} Stl"
        _gear_slot(x + half_w + 6, y, w - half_w - 6, "CLK", p.cloak.name, clk_badge, highlight=(p.cloak.stealth > 0 or p.cloak.ac > 0))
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
        if isinstance(p.poe_boon, dict):
            pb_id = str(p.poe_boon.get("id", ""))
            if pb_id == "amontillados_edge":
                badges.append(("AMONTILLADO: +2 INIT +1 HIT", (236, 178, 86)))
            elif pb_id == "masque_of_the_red_death":
                badges.append(("MASQUE OF RED DEATH: ROSE WARD", (218, 68, 82)))
            else:
                badges.append((str(p.poe_boon.get("name", "POE BOON")).upper(), (218, 172, 108)))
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
            surface.blit(self.fonts.micro.render("COMPANIONS", True, HUD_GOLD_BRIGHT), (x, y))
            y += 17
            for ally in allies:
                if ally.retreating:
                    surface.blit(
                        self.fonts.small.render(f"• {ally.name}: RETREATING", True, HUD_LABEL),
                        (x + 4, y),
                    )
                else:
                    name_s = self.fonts.small.render(f"• {ally.name}: ", True, HUD_VALUE_BRIGHT)
                    surface.blit(name_s, (x + 4, y))
                    low_ally = ally.maximum_hit_points > 0 and ally.hit_points <= max(1, int(ally.maximum_hit_points * 0.35))
                    stat_col = (248, 112, 112) if low_ally else HUD_SUBTITLE
                    st_txt = f"HP {ally.hit_points}/{ally.maximum_hit_points}  AC {ally.armor_class}"
                    surface.blit(self.fonts.small.render(st_txt, True, stat_col), (x + 4 + name_s.get_width(), y))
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
        draw_text_shadow(surface, self.fonts.heading, "CHRONICLE", (236, 212, 162), (x + 2, y))
        scroll_hint = self.fonts.micro.render("scroll with wheel", True, HUD_LABEL)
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
        """Render the bottom action strip with the always-visible 6-slot freeform Diablo Belt [1]-[6]."""
        from sauengard.core.inventory import BELT_SLOT_COUNT, ensure_belt_slots_len

        draw_stone_panel(surface, rect, bg=(16, 14, 20), border=BORDER_IRON)
        self.belt_slot_rects.clear()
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

        # Helper: draw the studded-leather 6-slot Diablo Belt [1]-[6] flush-right inside the 66px bottom bar
        hovered_belt_tip: tuple[pygame.Rect, str, str] | None = None

        def _draw_hud_belt(belt_right: int, *, allow_use: bool, in_combat_bar: bool) -> int:
            nonlocal hovered_belt_tip
            slots = ensure_belt_slots_len(p)
            compact_belt = rect.width < 700
            sw = 38 if compact_belt else 44
            sh = 44 if compact_belt else 46
            sgap = 4 if compact_belt else 5
            pad_x = 6
            plate_w = BELT_SLOT_COUNT * sw + (BELT_SLOT_COUNT - 1) * sgap + pad_x * 2
            plate_h = sh + 8
            plate_x = belt_right - plate_w
            plate_y = rect.y + (rect.height - plate_h) // 2
            plate_r = pygame.Rect(plate_x, plate_y, plate_w, plate_h)
            pygame.draw.rect(surface, (24, 18, 16), plate_r, border_radius=5)
            pygame.draw.rect(surface, (96, 76, 48), plate_r, 1, border_radius=5)

            pulse = 0.5 + 0.5 * math.sin(pygame.time.get_ticks() * 0.008)
            effect_desc = {
                "HealingPotion": "Restores ~66% HP",
                "StrengthPotion": "1.33x Melee DMG + Full Heal",
                "Antidote": "Cures Poison",
                "Elixir": "Cures Necrosis",
                "TownPortalImplements": "Opens Town Portal to Fieldenberg",
            }
            for idx in range(BELT_SLOT_COUNT):
                it = slots[idx]
                sr = pygame.Rect(plate_x + pad_x + idx * (sw + sgap), plate_y + 4, sw, sh)
                self.belt_slot_rects[idx] = sr
                hov = sr.collidepoint(mouse_pos)
                aid = f"use_belt:{idx}"

                enabled = False
                accent = BORDER_IRON
                glow = False
                if it is not None:
                    iid = it.id
                    if iid == "HealingPotion":
                        accent = EMERALD_OK
                        enabled = allow_use
                        glow = (p.hit_points < int(p.maximum_hit_points * 0.60))
                    elif iid == "StrengthPotion":
                        accent = (224, 146, 72)
                        enabled = allow_use
                    elif iid == "Antidote":
                        accent = POISON_GREEN
                        enabled = allow_use and bool(p.poisoned)
                        glow = bool(p.poisoned)
                    elif iid == "Elixir":
                        accent = NECRO_PURPLE
                        enabled = allow_use and bool(p.necrotic)
                        glow = bool(p.necrotic)
                    elif iid == "TownPortalImplements":
                        accent = (118, 206, 238)
                        enabled = allow_use and (not in_combat_bar)
                    else:
                        accent = BORDER_GOLD
                        enabled = allow_use

                is_foc = (engine.mode == GameMode.COMBAT and combat_focus_action == aid and enabled)
                bg_col = (34, 29, 38) if (hov and enabled) else ((20, 17, 24) if it is not None else (13, 11, 16))
                pygame.draw.rect(surface, bg_col, sr, border_radius=4)

                # Contextual urgency tint for low HP / Poisoned / Necrotic
                if glow and enabled:
                    tint = pygame.Surface((sr.width - 2, sr.height - 2), pygame.SRCALPHA)
                    tint.fill((*accent, int(34 + 38 * pulse)))
                    surface.blit(tint, (sr.x + 1, sr.y + 1))

                if it is not None:
                    icon = self.assets.get_item_icon(it, sw - 8, sh - 10)
                    if icon is not None:
                        ic_s = icon.copy()
                        if not enabled:
                            ic_s.set_alpha(120)
                        surface.blit(ic_s, (sr.centerx - ic_s.get_width() // 2, sr.centery - ic_s.get_height() // 2 + 2))
                else:
                    # Subtle empty leather-pocket recessed bevel
                    pygame.draw.rect(surface, (28, 23, 24), sr.inflate(-6, -6), 1, border_radius=2)

                border_col = TEXT_GOLD if (is_foc or (hov and enabled)) else (accent if (it is not None and enabled) else (58, 52, 62))
                pygame.draw.rect(surface, border_col, sr, 2 if (is_foc or glow or (hov and enabled)) else 1, border_radius=4)

                # Crisp top-left gold hotkey pip [1]-[6]
                pip = self.fonts.micro.render(str(idx + 1), True, TEXT_GOLD if (it is not None and enabled) else TEXT_MUTED)
                pip_bg = pygame.Rect(sr.x + 2, sr.y + 2, pip.get_width() + 4, pip.get_height())
                pygame.draw.rect(surface, (14, 12, 18), pip_bg, border_radius=2)
                surface.blit(pip, (sr.x + 4, sr.y + 2))

                self.buttons.append(
                    UIButton(sr, aid, it.name if it is not None else f"Belt {idx + 1}", enabled=enabled, hotkey=str(idx + 1), accent=accent)
                )

                if hov:
                    if it is not None:
                        desc = effect_desc.get(it.id, it.item_type)
                        if in_combat_bar and it.id == "TownPortalImplements":
                            desc = "Cannot cast during combat"
                        elif it.id == "Antidote" and not p.poisoned:
                            desc = "Not poisoned"
                        elif it.id == "Elixir" and not p.necrotic:
                            desc = "Not necrotic"
                        hovered_belt_tip = (sr, f"[{idx + 1}] {it.name}", desc)
                    else:
                        hovered_belt_tip = (sr, f"[{idx + 1}] Empty Belt Slot", "Open Gear [I] to slot potions")

            return plate_x

        def _draw_belt_tooltip() -> None:
            if hovered_belt_tip is None:
                return
            sr, t_head, t_sub = hovered_belt_tip
            hs = self.fonts.small_bold.render(t_head, True, TEXT_GOLD)
            ss = self.fonts.micro.render(t_sub, True, TEXT_BONE)
            tw = max(hs.get_width(), ss.get_width()) + 18
            th = hs.get_height() + ss.get_height() + 14
            tx = max(rect.x + 4, min(surface.get_width() - tw - 6, sr.centerx - tw // 2))
            ty = max(4, sr.y - th - 6)
            tr = pygame.Rect(tx, ty, tw, th)
            pygame.draw.rect(surface, (18, 15, 24), tr, border_radius=5)
            pygame.draw.rect(surface, BORDER_GOLD, tr, 1, border_radius=5)
            surface.blit(hs, (tr.x + 9, tr.y + 5))
            surface.blit(ss, (tr.x + 9, tr.y + 7 + hs.get_height()))

        if engine.mode == GameMode.COMBAT:
            can_evade = (not p.has_allies()) and (engine.active_monster is not None and not engine.active_monster.is_boss)
            specs = [
                ("combat_attack", "Melee", "F", True, BLOOD_BRIGHT, 98),
                ("open_grimoire", "Quantum", "Q", p.quantum_units > 0, QUANTUM_BRIGHT, 108),
                ("combat_evade", "Evade", "E", can_evade, BORDER_IRON, 88),
                ("swap_weapon", "Swap", "X", engine.can_quick_swap_weapon(), (198, 172, 118), 84),
            ]
            belt_left = _draw_hud_belt(rect.right - 8, allow_use=True, in_combat_bar=True)
        elif engine.mode == GameMode.EXPLORING or (in_gear_menu and not p.in_town):
            from sauengard.core.inventory import camp_kit_count as _hud_camp_kits

            kits_n = _hud_camp_kits(p)
            can_camp, _camp_reason = engine.can_camp_here()
            specs = [
                ("open_grimoire", "Quantum", "Q", (not in_gear_menu) and p.quantum_units > 0, QUANTUM_BRIGHT, 96),
                ("open_equip", "Gear", "I", True, BORDER_GOLD, 74),
                ("open_camp", f"Camp ({kits_n})", "R", (not in_gear_menu) and can_camp, (226, 146, 72), 96),
                ("swap_weapon", "Swap", "X", (not in_gear_menu) and engine.can_quick_swap_weapon(), (198, 172, 118), 74),
                ("wait_turn", "Wait", "Spc", not in_gear_menu, BORDER_IRON, 76),
            ]
            belt_left = _draw_hud_belt(rect.right - 8, allow_use=(not in_gear_menu), in_combat_bar=False)
        elif engine.mode == GameMode.TOWN or (in_gear_menu and p.in_town):
            belt_left = _draw_hud_belt(rect.right - 8, allow_use=False, in_combat_bar=False)
            specs = [
                ("open_equip", "Gear", "I", True, BORDER_GOLD, 88),
                ("swap_weapon", "Swap", "X", (not in_gear_menu) and engine.can_quick_swap_weapon(), (198, 172, 118), 88),
                ("open_bestiary", "Bestiary", "B", not in_gear_menu, (186, 152, 92), 116),
            ]
            bx = rect.x + 10
            for aid, lbl, hk, en, acc, bw in specs:
                btn = UIButton(pygame.Rect(bx, y, bw, 38), aid, lbl, enabled=en, hotkey=hk, accent=acc)
                self.buttons.append(btn)
                draw_button(surface, btn, self.fonts, mouse_pos)
                bx += bw + 6
            avail_hint_w = belt_left - bx - 14
            if avail_hint_w >= 110:
                hint_candidates = (
                    "WASD / Click Buildings • Tab: Map",
                    "WASD / Click to walk",
                )
                hint_txt = hint_candidates[-1]
                for cand in hint_candidates:
                    if self.fonts.micro.size(cand)[0] <= avail_hint_w:
                        hint_txt = cand
                        break
                if self.fonts.micro.size(hint_txt)[0] <= avail_hint_w:
                    hint = self.fonts.micro.render(hint_txt, True, TEXT_MUTED)
                    surface.blit(hint, (bx + 6, rect.y + 25))
            _draw_belt_tooltip()
            return
        else:
            if engine.mode == GameMode.PROMPT:
                hint_txt = "Click an option above   •   Esc = Back / Menu   •   M = Global Instant Mute"
            else:
                hint_txt = "WASD / Arrows or Left-Click to explore   •   M = Global Instant Mute"
            hint = self.fonts.small.render(hint_txt, True, TEXT_MUTED)
            surface.blit(hint, (x, rect.y + 23))
            return

        # Lay out left-side action buttons strictly inside [rect.x + pad_l, belt_left - 8] so they never overlap the belt
        left_zone_w = max(180, belt_left - rect.x - 8)

        def _measure_button_bounds(lbl: str, hk: str, pref_w: int) -> tuple[int, int]:
            """Return (min_non_trunc_w, ideal_single_line_w) matching ui_theme.draw_button geometry."""
            hk_text_w = self.fonts.micro.size(hk)[0] if hk else 0
            compact_cap_w = max(20, hk_text_w + 8) if hk else 0
            compact_oh = (5 + compact_cap_w + 4 + 4) if hk else 24
            wide_cap_w = max(24, hk_text_w + 12) if hk else 0
            wide_oh = (9 + wide_cap_w + 8 + 10) if hk else 24

            micro_full = self.fonts.micro.size(lbl)[0]
            bold_full = self.fonts.small_bold.size(lbl)[0]
            words = lbl.split(" ")
            if len(words) >= 2:
                best_2line = micro_full
                for split_i in range(1, len(words)):
                    ln1 = " ".join(words[:split_i])
                    ln2 = " ".join(words[split_i:])
                    best_2line = min(best_2line, max(self.fonts.micro.size(ln1)[0], self.fonts.micro.size(ln2)[0]))
                min_lbl_w = best_2line
            else:
                min_lbl_w = micro_full

            min_w = max(46, compact_oh + min_lbl_w + 4)
            ideal_c = max(pref_w, compact_oh + bold_full + 8)
            ideal_w = max(ideal_c, wide_oh + bold_full + 8) if ideal_c > 120 else ideal_c
            return min_w, max(min_w, ideal_w)

        def _layout_row(row_specs: list[tuple], row_y: int, row_h: int, row_gap: int, row_pad_l: int, row_pad_r: int) -> None:
            row_avail = max(140, left_zone_w - row_pad_l - row_pad_r - row_gap * max(0, len(row_specs) - 1))
            bounds = [_measure_button_bounds(s[1], s[2], s[5]) for s in row_specs]
            if row_h < 34:
                mins = []
                for (aid, lbl, hk, en, acc, pref_w), (mw, iw) in zip(row_specs, bounds):
                    hk_tw = self.fonts.micro.size(hk)[0] if hk else 0
                    oh = (5 + max(20, hk_tw + 8) + 8) if hk else 24
                    mins.append(max(mw, oh + self.fonts.micro.size(lbl)[0] + 4))
            else:
                mins = [b[0] for b in bounds]
            ideals = [max(m, b[1]) for m, b in zip(mins, bounds)]

            sum_min = sum(mins)
            sum_ideal = sum(ideals)
            if sum_ideal <= row_avail:
                widths = list(ideals)
            elif sum_min <= row_avail:
                extra = row_avail - sum_min
                deficits = [max(0, iw - mw) for mw, iw in zip(mins, ideals)]
                tot_def = sum(deficits)
                widths = list(mins)
                if tot_def > 0 and extra > 0:
                    for i, d in enumerate(deficits):
                        widths[i] += int(extra * d / tot_def)
                    rem = row_avail - sum(widths)
                    for i in sorted(range(len(widths)), key=lambda idx: deficits[idx], reverse=True):
                        if rem <= 0:
                            break
                        if widths[i] < ideals[i]:
                            widths[i] += 1
                            rem -= 1
            else:
                scale = row_avail / max(1, sum_min)
                widths = [max(44, int(round(mw * scale))) for mw in mins]
                overflow = sum(widths) - row_avail
                while overflow > 0:
                    shrunk = False
                    for idx in sorted(range(len(widths)), key=lambda i: widths[i], reverse=True):
                        if overflow <= 0:
                            break
                        if widths[idx] > 42:
                            widths[idx] -= 1
                            overflow -= 1
                            shrunk = True
                    if not shrunk:
                        break

            bx = rect.x + row_pad_l
            for (aid, lbl, hk, en, acc, _raw_bw), bw in zip(row_specs, widths):
                btn = UIButton(pygame.Rect(bx, row_y, bw, row_h), aid, lbl, enabled=en, hotkey=hk, accent=acc)
                self.buttons.append(btn)
                is_foc = (engine.mode == GameMode.COMBAT and combat_focus_action == aid and en)
                draw_button(surface, btn, self.fonts, mouse_pos, focused=is_foc)
                bx += bw + row_gap

        gap = 6 if left_zone_w >= 440 else 4
        pad_l = 10 if rect.width >= 760 else 6
        pad_r = 4
        single_avail = max(140, left_zone_w - pad_l - pad_r - gap * max(0, len(specs) - 1))
        single_min_total = sum(_measure_button_bounds(s[1], s[2], s[5])[0] for s in specs)

        if single_min_total > single_avail and len(specs) >= 4:
            # Narrow viewport (e.g. 1024x700): split left action buttons cleanly into 2 crisp rows beside the full-height Belt!
            mid = (len(specs) + 1) // 2
            _layout_row(specs[:mid], rect.y + 5, 26, 4, pad_l, pad_r)
            _layout_row(specs[mid:], rect.y + 35, 26, 4, pad_l, pad_r)
        else:
            _layout_row(specs, y, 38, gap, pad_l, pad_r)

        _draw_belt_tooltip()
