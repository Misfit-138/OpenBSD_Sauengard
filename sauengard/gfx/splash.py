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


def _erode_alpha(mask_surf: pygame.Surface) -> pygame.Surface:
    """Fast 4-neighbor morphological erosion of a glyph alpha mask (pure SDL C-speed blits)."""
    w, h = mask_surf.get_size()
    out = mask_surf.copy()
    for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        shifted = pygame.Surface((w, h), pygame.SRCALPHA)
        shifted.blit(mask_surf, (ox, oy))
        out.blit(shifted, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    return out


def render_forged_iron_title(text: str, font_path: Path, size: int) -> pygame.Surface:
    """Render `text` as grimdark medieval forged wrought-iron lettering with chiseled ridge bevels."""
    font = _load_gothica_font(font_path, size, bold=True)
    # Base crisp white glyph mask
    mask_surf = font.render(text, True, (255, 255, 255)).convert_alpha()
    gw, gh = mask_surf.get_size()
    if gw <= 0 or gh <= 0:
        return pygame.Surface((16, 16), pygame.SRCALPHA)

    pad_l, pad_t, pad_r, pad_b = 16, 12, 20, 20
    out = pygame.Surface((gw + pad_l + pad_r, gh + pad_t + pad_b), pygame.SRCALPHA)

    # 1. Deep medieval chiaroscuro drop shadow & heavy cast-iron outline
    dark_glyph = mask_surf.copy()
    dark_glyph.fill((5, 4, 6, 255), special_flags=pygame.BLEND_RGBA_MULT)
    for ox, oy, a in (
        (8, 10, 95),
        (5, 7, 155),
        (3, 5, 215),
        (2, 3, 240),
    ):
        sh = dark_glyph.copy()
        sh.set_alpha(a)
        out.blit(sh, (pad_l + ox, pad_t + oy))

    # Solid 2px blackened wrought-iron outer silhouette rim around every Gothic serif
    for ox, oy in (
        (-2, 0), (2, 0), (0, -2), (0, 2),
        (-2, -1), (2, -1), (-2, 1), (2, 1),
        (-1, -2), (1, -2), (-1, 2), (1, 2),
        (-1, -1), (1, -1), (-1, 1), (1, 1),
    ):
        rim = dark_glyph.copy()
        rim.set_alpha(235)
        out.blit(rim, (pad_l + ox, pad_t + oy))

    # 2. Compute inward morphological bevel rings (true 3D chiseled blade-ridge iron relief!)
    max_rings = max(4, min(7, gh // 15))
    rings: list[pygame.Surface] = [mask_surf]
    cur = mask_surf
    for _ in range(max_rings):
        cur = _erode_alpha(cur)
        rings.append(cur)

    # Build base forged wrought-iron body (blackened iron edges rising to dark hammered steel crest)
    iron = pygame.Surface((gw, gh), pygame.SRCALPHA)
    ring_colors = [
        (22, 23, 27),    # Ring 0: blackened outer forged iron edge
        (38, 40, 46),    # Ring 1: deep chamfer shadow
        (58, 61, 68),    # Ring 2: weathered dark forged iron
        (82, 85, 93),    # Ring 3: burnished charcoal iron slope
        (108, 111, 119), # Ring 4: hammered iron mid-ridge
        (134, 137, 145), # Ring 5: chiseled forged spine
        (158, 161, 168), # Ring 6+: sharp cold-forged crest highlight
        (174, 176, 182),
    ]
    for idx, r_mask in enumerate(rings):
        col = ring_colors[min(idx, len(ring_colors) - 1)]
        layer = r_mask.copy()
        layer.fill((*col, 255), special_flags=pygame.BLEND_RGBA_MULT)
        # Slight upward-left offset on inner crest rings catches overhead chiaroscuro light
        ox = -1 if idx >= 3 else 0
        oy = -1 if idx >= 2 else 0
        iron.blit(layer, (ox, oy))

    # Subtle vertical forge-lighting modulation (moody dark charcoal iron, NOT bright 1930s chrome)
    shade = pygame.Surface((gw, gh), pygame.SRCALPHA)
    for y in range(gh):
        t = y / max(1, gh - 1)
        if t < 0.30:
            # Cold muted iron upper light
            k = t / 0.30
            r = int(238 - 32 * k)
            g = int(236 - 34 * k)
            b = int(234 - 36 * k)
        elif t < 0.78:
            # Heavy darkened wrought-iron mid & lower shadow (kept crisp on bottom serifs)
            k = (t - 0.30) / 0.48
            r = int(208 - 48 * k)
            g = int(204 - 50 * k)
            b = int(200 - 52 * k)
        else:
            # Subtle warm dungeon torchlight kissing the forged lower chamfer
            k = (t - 0.78) / 0.22
            r = int(160 + 54 * k)
            g = int(154 + 22 * k)
            b = int(148 - 10 * k)
        pygame.draw.line(shade, (r, g, b, 255), (0, y), (gw - 1, y))
    iron.blit(shade, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

    # 3. Hand-forged wrought-iron grain: fine vertical/diagonal slag seams & subtle rust patina (ZERO dots!)
    rng = random.Random(1381991)
    tex = pygame.Surface((gw, gh), pygame.SRCALPHA)
    # Fine wrought-iron directional fiber grain (steep diagonal & vertical forge-drawn streaks)
    for _ in range(max(70, gw // 6)):
        x0 = rng.randint(0, gw - 1)
        y0 = rng.randint(0, gh - 1)
        dy = rng.randint(10, max(18, gh // 2))
        dx = rng.randint(-6, 6)
        roll = rng.random()
        if roll < 0.56:
            # Dark drawn-iron slag seam
            pygame.draw.line(tex, (12, 13, 16, rng.randint(45, 95)), (x0, y0), (x0 + dx, y0 + dy), 1)
        elif roll < 0.86:
            # Muted hand-burnished steel grain
            pygame.draw.line(tex, (176, 178, 184, rng.randint(24, 54)), (x0, y0), (x0 + dx, y0 + dy), 1)
        else:
            # Subtle ancient oxidized iron-rust vein tucked into the wrought metal
            pygame.draw.line(tex, (96, 44, 24, rng.randint(36, 72)), (x0, y0), (x0 + dx, y0 + dy), 1)

    # Broad angular hammer-flat facets (crisp short diagonal creases, never circular dots)
    for _ in range(max(26, gw // 22)):
        fx = rng.randint(0, gw - 1)
        fy = rng.randint(0, gh - 1)
        fw = rng.randint(8, 22)
        fh = rng.randint(4, 12)
        poly = [(fx, fy), (fx + fw, fy - fh // 2), (fx + fw - 3, fy + fh), (fx - 2, fy + fh // 2)]
        if rng.random() < 0.55:
            pygame.draw.polygon(tex, (14, 15, 19, 44), poly)
        else:
            pygame.draw.polygon(tex, (162, 164, 170, 26), poly)

    # Fine oxidized iron-rust patina kissing the lower crevices
    patina = pygame.Surface((gw, gh), pygame.SRCALPHA)
    y_start = int(gh * 0.62)
    for y in range(y_start, gh):
        k = max(0.0, (y - y_start) / max(1.0, gh - y_start))
        a = max(0, min(255, int(round(42 * k))))
        pygame.draw.line(patina, (118, 52, 22, a), (0, y), (gw - 1, y))
    tex.blit(patina, (0, 0))

    iron.blit(tex, (0, 0))
    # Clip strictly to the crisp Gothic glyph mask
    iron.blit(mask_surf, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(iron, (pad_l, pad_t))

    # 4. Directional upper-left forged steel edge-glint & subtle lower-right warm torch rim
    top_edge = mask_surf.copy()
    cut_down = pygame.Surface((gw, gh), pygame.SRCALPHA)
    cut_down.blit(mask_surf, (1, 2))
    # Highlight ONLY the crisp upper-left 1-2px chamfer edge of every letter stroke
    top_edge.blit(cut_down, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
    top_edge.fill((214, 212, 206, 175), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(top_edge, (pad_l, pad_t))

    bot_edge = mask_surf.copy()
    cut_up = pygame.Surface((gw, gh), pygame.SRCALPHA)
    cut_up.blit(mask_surf, (-1, -2))
    bot_edge.blit(cut_up, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
    bot_edge.fill((188, 102, 42, 115), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(bot_edge, (pad_l, pad_t))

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
