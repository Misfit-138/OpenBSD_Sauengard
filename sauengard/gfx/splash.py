"""Classic 1990s SSI AD&D Gold Box style animated splash screen for Sauengard.

Features:
  - Aspect-ratio-preserving cover scaling for `assets/splash_bg.png` on any window/fullscreen size
  - Heavy forged weathered-iron title ("SAUENGARD") rendered with `assets/fonts/Gothica-Book.ttf`
    featuring dark gunmetal gradient, hammered/pitted texture, beveled edges, steel specular rim,
    and heavy drop shadow
  - Clean subtitle ("A Tactical Dungeon Crawler of Quantum Wyrdness")
  - Slow initial fade-in, flickering amber torchlight glows, subtle drifting subterranean mist
    particles, and a pulsing "PRESS ANY KEY TO START" prompt positioned clear of hero faces
"""

from __future__ import annotations

import math
from pathlib import Path
import random
import pygame


def _load_gothica_font(font_path: Path, size: int, *, bold: bool = False) -> pygame.font.Font:
    """Load `Gothica-Book.ttf` at the requested pixel size with a clean serif fallback."""
    sz = max(12, int(size))
    if font_path.is_file():
        try:
            f = pygame.font.Font(str(font_path), sz)
            if bold:
                f.set_bold(True)
            return f
        except pygame.error:
            pass
    return pygame.font.SysFont("dejavuserif", sz, bold=bold)


def render_forged_iron_title(text: str, font_path: Path, size: int) -> pygame.Surface:
    """Render `text` as heavy, forged, weathered iron letters with hammered pitting, bevels & steel highlights."""
    font = _load_gothica_font(font_path, size, bold=True)
    # Base crisp white glyph mask
    mask_surf = font.render(text, True, (255, 255, 255)).convert_alpha()
    gw, gh = mask_surf.get_size()
    if gw <= 0 or gh <= 0:
        return pygame.Surface((16, 16), pygame.SRCALPHA)

    pad_l, pad_t, pad_r, pad_b = 14, 10, 18, 18
    out = pygame.Surface((gw + pad_l + pad_r, gh + pad_t + pad_b), pygame.SRCALPHA)

    # 1. Heavy soft multi-pass drop shadow so iron title pops off the oil painting
    dark_glyph = mask_surf.copy()
    dark_glyph.fill((6, 5, 8, 255), special_flags=pygame.BLEND_RGBA_MULT)
    for ox, oy, a in (
        (7, 9, 120),
        (5, 7, 175),
        (3, 5, 220),
        (-2, 0, 145),
        (2, 0, 145),
        (0, -2, 145),
        (0, 3, 165),
    ):
        sh = dark_glyph.copy()
        sh.set_alpha(a)
        out.blit(sh, (pad_l + ox, pad_t + oy))

    # 2. Chiseled steel specular top-left bevel & dark forged lower-right bevel
    spec_rim = mask_surf.copy()
    spec_rim.fill((224, 234, 246, 255), special_flags=pygame.BLEND_RGBA_MULT)
    spec_rim.set_alpha(235)
    out.blit(spec_rim, (pad_l - 2, pad_t - 2))
    spec_rim_soft = mask_surf.copy()
    spec_rim_soft.fill((176, 188, 204, 255), special_flags=pygame.BLEND_RGBA_MULT)
    spec_rim_soft.set_alpha(180)
    out.blit(spec_rim_soft, (pad_l - 1, pad_t - 1))

    dark_bevel = mask_surf.copy()
    dark_bevel.fill((18, 20, 26, 255), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(dark_bevel, (pad_l + 2, pad_t + 2))
    out.blit(dark_bevel, (pad_l + 1, pad_t + 2))

    # 3. Build forged gunmetal vertical gradient + hammered/pitted iron texture
    metal = pygame.Surface((gw, gh), pygame.SRCALPHA)
    for y in range(gh):
        t = y / max(1, gh - 1)
        if t < 0.22:
            # Bright cold steel upper bevel reflection
            k = t / 0.22
            r = int(172 - 64 * k)
            g = int(182 - 66 * k)
            b = int(196 - 68 * k)
        elif t < 0.56:
            # Brushed weathered gunmetal face
            k = (t - 0.22) / 0.34
            r = int(108 - 46 * k)
            g = int(116 - 48 * k)
            b = int(128 - 50 * k)
        elif t < 0.84:
            # Deep heavy forged iron shadow band
            k = (t - 0.56) / 0.28
            r = int(62 - 22 * k)
            g = int(68 - 25 * k)
            b = int(78 - 28 * k)
        else:
            # Subtle warm torchlight reflection kissing the forged lower lip
            k = (t - 0.84) / 0.16
            r = int(40 + 58 * k)
            g = int(43 + 30 * k)
            b = int(50 + 10 * k)
        pygame.draw.line(metal, (r, g, b, 255), (0, y), (gw - 1, y))

    # Deterministic hammered/pitted forged iron weathering
    rng = random.Random(1381991)
    # Horizontal brushed forge striations
    for _ in range(max(24, gh // 2)):
        sy = rng.randint(0, gh - 1)
        sx0 = rng.randint(0, max(0, gw - 20))
        slen = rng.randint(14, min(gw, 88))
        if rng.random() < 0.55:
            pygame.draw.line(metal, (24, 26, 32, 90), (sx0, sy), (min(gw - 1, sx0 + slen), sy), 1)
        else:
            pygame.draw.line(metal, (198, 208, 222, 68), (sx0, sy), (min(gw - 1, sx0 + slen), sy), 1)

    # Hammered dimples, slag pits, & subtle rust/burnished steel nicks
    pit_count = max(140, (gw * gh) // 130)
    for _ in range(pit_count):
        px = rng.randint(0, gw - 1)
        py = rng.randint(0, gh - 1)
        rad = rng.randint(1, 3)
        roll = rng.random()
        if roll < 0.52:
            # Dark hammered pit
            pygame.draw.circle(metal, (16, 18, 22, 135), (px, py), rad)
            if px + 1 < gw and py + 1 < gh:
                metal.set_at((px + 1, py + 1), (156, 166, 180, 125))
        elif roll < 0.82:
            # Bright specular steel nick
            pygame.draw.circle(metal, (226, 234, 246, 110), (px, py), max(1, rad - 1))
        else:
            # Faint weathered rust/soot fleck
            pygame.draw.circle(metal, (94, 52, 34, 88), (px, py), rad)

    # Clip the textured metal strictly inside the exact glyph alpha mask
    metal.blit(mask_surf, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(metal, (pad_l, pad_t))

    # 4. Crisp upper specular ridge gleam along top edge of each letter
    ridge = mask_surf.copy()
    ridge_grad = pygame.Surface((gw, gh), pygame.SRCALPHA)
    for y in range(min(gh, max(6, gh // 5))):
        a = int(round(135 * (1.0 - y / max(1, gh // 5))))
        pygame.draw.line(ridge_grad, (240, 246, 255, a), (0, y), (gw - 1, y))
    ridge.blit(ridge_grad, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(ridge, (pad_l, pad_t))

    return out


class SplashScreen:
    """Animated classic 1990s SSI AD&D Gold Box splash screen controller."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.bg_path = root / "assets" / "splash_bg.png"
        self.font_path = root / "assets" / "fonts" / "Gothica-Book.ttf"

        self._raw_bg: pygame.Surface | None = None
        if self.bg_path.is_file():
            try:
                self._raw_bg = pygame.image.load(str(self.bg_path)).convert()
            except pygame.error:
                self._raw_bg = None

        self.elapsed: float = 0.0
        self.fade_in_duration: float = 1.45
        self._cached_size: tuple[int, int] = (0, 0)
        self._scaled_bg: pygame.Surface | None = None
        self._title_surf: pygame.Surface | None = None
        self._sub_surf: pygame.Surface | None = None
        self._prompt_font: pygame.font.Font | None = None
        self._mist_surf_cache: dict[int, pygame.Surface] = {}

        # Subtle drifting subterranean mist particles (normalized coordinates 0..1)
        rng = random.Random(9001)
        self._mist_particles: list[dict[str, float]] = [
            {
                "x": rng.random(),
                "y": rng.uniform(0.10, 0.64),
                "vx": rng.uniform(0.006, 0.017) * (1.0 if i % 3 != 0 else -1.0),
                "amp_y": rng.uniform(0.004, 0.012),
                "phase": rng.uniform(0.0, math.tau),
                "radius": rng.uniform(34.0, 86.0),
                "alpha": rng.uniform(14.0, 30.0),
                "tint": 1.0 if i % 2 == 0 else 0.0,  # 1 = ghostly queen cyan-mist, 0 = warm dungeon smoke
            }
            for i in range(20)
        ]

    def reset(self) -> None:
        self.elapsed = 0.0

    def update(self, dt: float) -> None:
        step = max(0.0, min(0.1, float(dt)))
        self.elapsed += step
        for p in self._mist_particles:
            p["x"] += p["vx"] * step
            if p["x"] > 1.12:
                p["x"] = -0.12
            elif p["x"] < -0.12:
                p["x"] = 1.12

    def _ensure_layout(self, w: int, h: int) -> None:
        if self._cached_size == (w, h):
            return
        self._cached_size = (w, h)

        # Aspect-ratio-preserving cover scaling (zero distortion or ugly letterboxing at any resolution)
        if self._raw_bg is not None:
            bw, bh = self._raw_bg.get_size()
            scale = max(w / max(1, bw), h / max(1, bh))
            nw = max(w, int(round(bw * scale)))
            nh = max(h, int(round(bh * scale)))
            scaled = pygame.transform.smoothscale(self._raw_bg, (nw, nh))
            crop_x = max(0, (nw - w) // 2)
            # Bias crop slightly toward the bottom so all 6 hero faces stay cleanly framed on ultrawide monitors
            crop_y = max(0, int(round((nh - h) * 0.58)))
            self._scaled_bg = scaled.subsurface(pygame.Rect(crop_x, crop_y, w, h)).copy()
        else:
            bg = pygame.Surface((w, h))
            bg.fill((14, 11, 18))
            self._scaled_bg = bg

        title_sz = max(54, min(118, int(round(h * 0.128))))
        sub_sz = max(18, min(32, int(round(h * 0.033))))
        prompt_sz = max(16, min(26, int(round(h * 0.029))))

        self._title_surf = render_forged_iron_title("SAUENGARD", self.font_path, title_sz)

        sub_font = _load_gothica_font(self.font_path, sub_sz, bold=False)
        sub_text = "A Tactical Dungeon Crawler of Quantum Wyrdness"
        sw, sh = sub_font.size(sub_text)
        sub_surf = pygame.Surface((sw + 10, sh + 10), pygame.SRCALPHA)
        for ox, oy, a in ((2, 3, 225), (-1, 1, 150), (1, -1, 120)):
            s_sh = sub_font.render(sub_text, True, (6, 5, 8)).convert_alpha()
            s_sh.set_alpha(a)
            sub_surf.blit(s_sh, (4 + ox, 3 + oy))
        s_fg = sub_font.render(sub_text, True, (226, 214, 188)).convert_alpha()
        sub_surf.blit(s_fg, (4, 3))
        self._sub_surf = sub_surf

        self._prompt_font = _load_gothica_font(self.font_path, prompt_sz, bold=True)

    def _get_mist_puff(self, radius: int, is_cyan: bool) -> pygame.Surface:
        r = max(16, int(radius // 8) * 8)
        key = r * 2 + (1 if is_cyan else 0)
        cached = self._mist_surf_cache.get(key)
        if cached is not None:
            return cached
        w, h = r * 2, int(r * 1.15)
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        base_col = (124, 178, 184) if is_cyan else (152, 134, 118)
        for step in range(5, 0, -1):
            frac = step / 5.0
            rx = max(4, int(w * 0.5 * frac))
            ry = max(3, int(h * 0.5 * frac))
            a = int(round(28 * (1.0 - frac * 0.72)))
            pygame.draw.ellipse(surf, (*base_col, a), (w // 2 - rx, h // 2 - ry, rx * 2, ry * 2))
        self._mist_surf_cache[key] = surf
        return surf

    def _get_torch_glow(self, radius: int) -> pygame.Surface:
        """Build a silky smooth radial-falloff amber glow surface (0 at outer edge, zero hard rings)."""
        r = max(24, int(radius // 8) * 8)
        key = -r
        cached = self._mist_surf_cache.get(key)
        if cached is not None:
            return cached
        surf = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
        steps = 22
        for i in range(steps, 0, -1):
            frac = i / float(steps)
            rad_i = max(2, int(round(r * frac)))
            # Smooth quadratic falloff fading cleanly to 0 before the outer edge
            falloff = (1.0 - frac) ** 1.8
            a = max(0, min(255, int(round(14.0 * falloff + 2.0))))
            pygame.draw.circle(surf, (245, 138, 38, a), (r, r), rad_i)
        self._mist_surf_cache[key] = surf
        return surf

    def draw(self, surface: pygame.Surface) -> None:
        w, h = surface.get_size()
        self._ensure_layout(w, h)
        assert self._scaled_bg is not None

        surface.blit(self._scaled_bg, (0, 0))

        # 1. Faint silky flickering warm amber torchlight glows aligned to painted dungeon wall sconces
        t = self.elapsed
        flicker_a = 0.72 + 0.16 * math.sin(t * 8.7) + 0.12 * math.cos(t * 15.3)
        flicker_b = 0.72 + 0.15 * math.sin(t * 10.4 + 1.4) + 0.13 * math.cos(t * 17.9)
        torch_nodes = (
            (0.252, 0.285, 0.14, flicker_a, 135),
            (0.400, 0.355, 0.10, flicker_b, 110),
            (0.960, 0.275, 0.15, flicker_b, 140),
            (0.490, 0.760, 0.14, flicker_a, 95),
        )
        for nx, ny, nrad, flk, peak_a in torch_nodes:
            rad = max(32, int(round(min(w, h) * nrad)))
            glow = self._get_torch_glow(rad).copy()
            glow.set_alpha(max(0, min(255, int(round(peak_a * flk)))))
            surface.blit(glow, (int(round(w * nx)) - glow.get_width() // 2, int(round(h * ny)) - glow.get_height() // 2))

        # 2. Subtle drifting subterranean mist wisps across the arches and spectral Queen
        for p in self._mist_particles:
            px = int(round(p["x"] * w))
            py = int(round((p["y"] + math.sin(t * 0.7 + p["phase"]) * p["amp_y"]) * h))
            puff = self._get_mist_puff(int(p["radius"]), p["tint"] > 0.5)
            puff_copy = puff.copy()
            puff_copy.set_alpha(int(round(p["alpha"])))
            surface.blit(puff_copy, (px - puff.get_width() // 2, py - puff.get_height() // 2))

        # 3. Subtle top & bottom dark atmospheric vignettes so title and bottom prompt read cleanly
        top_vig_h = max(90, int(round(h * 0.24)))
        top_vig = pygame.Surface((w, top_vig_h), pygame.SRCALPHA)
        for y in range(top_vig_h):
            a = int(round(145 * (1.0 - y / float(top_vig_h)) ** 1.5))
            pygame.draw.line(top_vig, (6, 5, 9, a), (0, y), (w, y))
        surface.blit(top_vig, (0, 0))

        bot_vig_h = max(62, int(round(h * 0.11)))
        bot_vig = pygame.Surface((w, bot_vig_h), pygame.SRCALPHA)
        for y in range(bot_vig_h):
            a = int(round(195 * (y / float(bot_vig_h)) ** 1.4))
            pygame.draw.line(bot_vig, (6, 5, 9, a), (0, y), (w, y))
        surface.blit(bot_vig, (0, h - bot_vig_h))

        # 4. Forged weathered iron "SAUENGARD" title centered near top + subtitle directly beneath
        if self._title_surf is not None:
            title_y = max(14, int(round(h * 0.025)))
            title_x = (w - self._title_surf.get_width()) // 2
            surface.blit(self._title_surf, (title_x, title_y))
            sub_y = title_y + self._title_surf.get_height() - 10
        else:
            sub_y = int(round(h * 0.16))

        if self._sub_surf is not None:
            sub_x = (w - self._sub_surf.get_width()) // 2
            surface.blit(self._sub_surf, (sub_x, sub_y))
            # Subtle weathered iron horizontal hairlines flanking the subtitle
            line_y = sub_y + self._sub_surf.get_height() // 2
            line_w = max(24, min(110, (sub_x - 36)))
            if line_w >= 28:
                pygame.draw.line(surface, (142, 148, 158), (sub_x - line_w - 14, line_y), (sub_x - 14, line_y), 1)
                pygame.draw.line(surface, (142, 148, 158), (sub_x + self._sub_surf.get_width() + 14, line_y), (sub_x + self._sub_surf.get_width() + 14 + line_w, line_y), 1)

        # 5. Subtle pulsing "PRESS ANY KEY TO START" safely positioned at bottom edge (clear of all hero faces!)
        if self._prompt_font is not None and self.elapsed >= 0.45:
            intro_ramp = min(1.0, (self.elapsed - 0.45) / 0.80)
            pulse = 0.60 + 0.40 * (0.5 + 0.5 * math.sin(t * 2.8))
            p_alpha = max(0, min(255, int(round(255 * intro_ramp * pulse))))
            prompt_txt = "PRESS ANY KEY TO START"
            pw, ph = self._prompt_font.size(prompt_txt)
            py = h - ph - max(14, int(round(h * 0.024)))
            px = (w - pw) // 2

            # Soft obsidian shadow + warm silver-gold forged text
            sh_s = self._prompt_font.render(prompt_txt, True, (4, 3, 6)).convert_alpha()
            sh_s.set_alpha(p_alpha)
            for ox, oy in ((2, 2), (-1, 1), (1, -1)):
                surface.blit(sh_s, (px + ox, py + oy))
            fg_s = self._prompt_font.render(prompt_txt, True, (236, 224, 194)).convert_alpha()
            fg_s.set_alpha(p_alpha)
            surface.blit(fg_s, (px, py))

        # 6. Slow initial fade-in from black (1.45s ease-out)
        if self.elapsed < self.fade_in_duration:
            fade_frac = 1.0 - (self.elapsed / self.fade_in_duration)
            fade_a = max(0, min(255, int(round(255 * (fade_frac ** 1.6)))))
            if fade_a > 0:
                black = pygame.Surface((w, h), pygame.SRCALPHA)
                black.fill((4, 3, 6, fade_a))
                surface.blit(black, (0, 0))
