"""Classic 1990s SSI AD&D Eye of the Beholder / Gold Box style animated splash screen for Sauengard.

Features:
  - Authentic SSI Gold Box cover framing: ornate beveled antique-gold title banner plaque
    positioned cleanly ABOVE the painting so Queen Jannbrielle's crown and head are NEVER
    obscured and all six foreground heroes remain 100% intact
  - Eiffel-Tower-colored bronze-iron ("Brun Tour Eiffel") chiseled 3D title ("SAUENGARD")
    rendered with `assets/fonts/Gothica-Book.ttf` over a brushed burnished-gold background
  - Clean engraved subtitle ribbon ("A Tactical Dungeon Crawler of Quantum Wyrdness")
  - Slow initial fade-in, flickering amber torchlight glows locked to the painted wall sconces,
    subtle drifting subterranean mist particles, and a pulsing "PRESS ANY KEY TO START" prompt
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
    """Render `text` as chiseled Eiffel-Tower-colored bronze-iron ("Brun Tour Eiffel") lettering.

    Designed specifically to pop against an SSI Eye of the Beholder burnished-gold banner:
    warm espresso-bronze shadows rising to classic weathered Eiffel Tower brown-iron ridges
    and burnished antique-bronze spine highlights (never cold blue-grey steel).
    """
    font = _load_gothica_font(font_path, size, bold=True)
    # Classic SSI Gold Box tracked lettering: slight inter-letter spacing for monumental plaque presence
    tracking = max(3, int(round(size * 0.085)))
    if len(text) > 1:
        glyphs = [font.render(ch, True, (255, 255, 255)).convert_alpha() for ch in text]
        gw = sum(g.get_width() for g in glyphs) + tracking * (len(glyphs) - 1)
        gh = max((g.get_height() for g in glyphs), default=0)
        mask_surf = pygame.Surface((max(1, gw), max(1, gh)), pygame.SRCALPHA)
        cx = 0
        for g in glyphs:
            mask_surf.blit(g, (cx, (gh - g.get_height()) // 2))
            cx += g.get_width() + tracking
    else:
        mask_surf = font.render(text, True, (255, 255, 255)).convert_alpha()
        gw, gh = mask_surf.get_size()
    if gw <= 0 or gh <= 0:
        return pygame.Surface((16, 16), pygame.SRCALPHA)

    pad_l, pad_t, pad_r, pad_b = 14, 8, 18, 14
    out = pygame.Surface((gw + pad_l + pad_r, gh + pad_t + pad_b), pygame.SRCALPHA)

    # 1. Grounded warm dark-umber drop shadow onto the metallic gold banner plaque
    dark_glyph = mask_surf.copy()
    dark_glyph.fill((26, 16, 9, 255), special_flags=pygame.BLEND_RGBA_MULT)
    for ox, oy, a in (
        (6, 7, 72),
        (4, 5, 130),
        (2, 3, 195),
        (1, 2, 230),
    ):
        sh = dark_glyph.copy()
        sh.set_alpha(a)
        out.blit(sh, (pad_l + ox, pad_t + oy))

    # Crisp 2px dark espresso-iron outer outline so every Gothic serif reads cleanly on gold
    outline_glyph = mask_surf.copy()
    outline_glyph.fill((34, 22, 14, 255), special_flags=pygame.BLEND_RGBA_MULT)
    for ox, oy in (
        (-2, 0), (2, 0), (0, -2), (0, 2),
        (-2, -1), (2, -1), (-2, 1), (2, 1),
        (-1, -2), (1, -2), (-1, 2), (1, 2),
        (-1, -1), (1, -1), (-1, 1), (1, 1),
    ):
        rim = outline_glyph.copy()
        rim.set_alpha(230)
        out.blit(rim, (pad_l + ox, pad_t + oy))

    # 2. Inward morphological bevel rings — true 3D chiseled bronze-iron relief ("Brun Tour Eiffel")
    max_rings = max(4, min(7, gh // 14))
    rings: list[pygame.Surface] = [mask_surf]
    cur = mask_surf
    for _ in range(max_rings):
        cur = _erode_alpha(cur)
        rings.append(cur)

    iron = pygame.Surface((gw, gh), pygame.SRCALPHA)
    # Classic Eiffel Tower painted brown-iron palette: warm umber -> bronze-brown -> champagne-bronze spine
    ring_colors = [
        (42, 30, 22),    # Ring 0: deep espresso-bronze forged outer edge
        (62, 46, 34),    # Ring 1: deep Brun Tour Eiffel chamfer shadow
        (82, 63, 47),    # Ring 2: rich weathered Eiffel bronze-brown
        (104, 81, 61),   # Ring 3: signature Parisian bronze-iron slope
        (126, 100, 75),  # Ring 4: warm hammered bronze-iron mid-ridge
        (148, 119, 89),  # Ring 5: chiseled antique-bronze spine
        (168, 138, 104), # Ring 6+: warm sunlit bronze-iron crest
        (182, 152, 116),
    ]
    for idx, r_mask in enumerate(rings):
        col = ring_colors[min(idx, len(ring_colors) - 1)]
        layer = r_mask.copy()
        layer.fill((*col, 255), special_flags=pygame.BLEND_RGBA_MULT)
        ox = -1 if idx >= 3 else 0
        oy = -1 if idx >= 2 else 0
        iron.blit(layer, (ox, oy))

    # Warm vertical metallic lighting gradient (bright top-third sheen tapering to deep rich bronze-brown base)
    shade = pygame.Surface((gw, gh), pygame.SRCALPHA)
    for y in range(gh):
        t = y / max(1, gh - 1)
        if t < 0.34:
            k = t / 0.34
            r = int(248 - 18 * k)
            g = int(238 - 22 * k)
            b = int(222 - 26 * k)
        elif t < 0.78:
            k = (t - 0.34) / 0.44
            r = int(230 - 52 * k)
            g = int(216 - 56 * k)
            b = int(196 - 58 * k)
        else:
            # Subtle warm reflected gold-plaque bounce kissing the lower chamfer
            k = (t - 0.78) / 0.22
            r = int(178 + 38 * k)
            g = int(160 + 26 * k)
            b = int(138 + 8 * k)
        pygame.draw.line(shade, (r, g, b, 255), (0, y), (gw - 1, y))
    iron.blit(shade, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

    # 3. Hand-forged Eiffel bronze-iron grain: fine directional streaks & angular hammer facets (zero dots)
    rng = random.Random(1381991)
    tex = pygame.Surface((gw, gh), pygame.SRCALPHA)
    for _ in range(max(65, gw // 6)):
        x0 = rng.randint(0, gw - 1)
        y0 = rng.randint(0, gh - 1)
        dy = rng.randint(8, max(16, gh // 2))
        dx = rng.randint(-5, 5)
        roll = rng.random()
        if roll < 0.54:
            pygame.draw.line(tex, (28, 19, 13, rng.randint(36, 78)), (x0, y0), (x0 + dx, y0 + dy), 1)
        elif roll < 0.86:
            pygame.draw.line(tex, (186, 156, 118, rng.randint(24, 52)), (x0, y0), (x0 + dx, y0 + dy), 1)
        else:
            pygame.draw.line(tex, (112, 68, 34, rng.randint(30, 62)), (x0, y0), (x0 + dx, y0 + dy), 1)

    for _ in range(max(22, gw // 24)):
        fx = rng.randint(0, gw - 1)
        fy = rng.randint(0, gh - 1)
        fw = rng.randint(7, 20)
        fh = rng.randint(4, 11)
        poly = [(fx, fy), (fx + fw, fy - fh // 2), (fx + fw - 3, fy + fh), (fx - 2, fy + fh // 2)]
        if rng.random() < 0.55:
            pygame.draw.polygon(tex, (30, 20, 14, 38), poly)
        else:
            pygame.draw.polygon(tex, (178, 148, 110, 24), poly)

    iron.blit(tex, (0, 0))
    iron.blit(mask_surf, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(iron, (pad_l, pad_t))

    # 4. Crisp upper-left warm antique-bronze bevel glint & subtle warm gold bounce along bottom edge
    top_edge = mask_surf.copy()
    cut_down = pygame.Surface((gw, gh), pygame.SRCALPHA)
    cut_down.blit(mask_surf, (1, 2))
    top_edge.blit(cut_down, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
    top_edge.fill((224, 198, 154, 165), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(top_edge, (pad_l, pad_t))

    bot_edge = mask_surf.copy()
    cut_up = pygame.Surface((gw, gh), pygame.SRCALPHA)
    cut_up.blit(mask_surf, (-1, -2))
    bot_edge.blit(cut_up, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
    bot_edge.fill((214, 166, 78, 110), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(bot_edge, (pad_l, pad_t))

    return out


def render_eob_gold_banner(
    title_surf: pygame.Surface,
    sub_text: str,
    font_path: Path,
    banner_w: int,
    banner_h: int,
) -> pygame.Surface:
    """Render an authentic 1990 SSI AD&D Eye of the Beholder framed metallic gold title banner.

    Features a brushed burnished-gold metallic plaque, layered dark-bronze & gold mitered
    bevel border with corner bosses, the Eiffel-Tower-iron title centered prominently, and a
    recessed dark-bronze engraved subtitle bar tucked along the bottom trim.
    """
    bw = max(320, int(banner_w))
    bh = max(84, int(banner_h))
    surf = pygame.Surface((bw, bh), pygame.SRCALPHA)

    # Split banner height cleanly: upper gold title plaque + sleek dark-bronze subtitle strip
    sub_strip_h = max(22, min(30, int(round(bh * 0.22))))
    plaque_h = bh - sub_strip_h

    # 1. Rich brushed antique-gold metallic gradient across the main title plaque
    plaque_rect = pygame.Rect(4, 4, bw - 8, plaque_h - 4)
    for y in range(plaque_rect.top, plaque_rect.bottom):
        t = (y - plaque_rect.top) / max(1, plaque_rect.height - 1)
        # Authentic brushed gold leaf sheen: rich amber top -> luminous sunlit gold band -> warm burnished gold base
        if t < 0.28:
            k = t / 0.28
            r = int(196 + 44 * k)
            g = int(148 + 56 * k)
            b = int(52 + 52 * k)
        elif t < 0.62:
            k = (t - 0.28) / 0.34
            r = int(240 - 16 * k)
            g = int(204 - 24 * k)
            b = int(104 - 28 * k)
        else:
            k = (t - 0.62) / 0.38
            r = int(224 - 44 * k)
            g = int(180 - 50 * k)
            b = int(76 - 32 * k)
        pygame.draw.line(surf, (r, g, b, 255), (plaque_rect.left, y), (plaque_rect.right - 1, y))

    # Subtle horizontal brushed-gold metallic sheen & soft antique edge patina (left/right edges darker)
    rng = random.Random(199002)
    sheen = pygame.Surface((plaque_rect.width, plaque_rect.height), pygame.SRCALPHA)
    for _ in range(max(45, plaque_rect.height // 2)):
        sy = rng.randint(0, plaque_rect.height - 1)
        a = rng.randint(10, 26)
        col = (255, 236, 174, a) if rng.random() < 0.55 else (138, 96, 26, a)
        pygame.draw.line(sheen, col, (0, sy), (plaque_rect.width - 1, sy), 1)
    # Soft warm-bronze edge vignette on left/right ends of the gold plaque for realistic depth
    edge_w = max(36, int(plaque_rect.width * 0.16))
    for x in range(edge_w):
        k = (1.0 - x / float(edge_w)) ** 1.6
        a = int(round(88 * k))
        pygame.draw.line(sheen, (96, 62, 16, a), (x, 0), (x, plaque_rect.height - 1))
        pygame.draw.line(
            sheen,
            (96, 62, 16, a),
            (plaque_rect.width - 1 - x, 0),
            (plaque_rect.width - 1 - x, plaque_rect.height - 1),
        )
    surf.blit(sheen, plaque_rect.topleft)

    # 2. Recessed dark Eiffel-bronze subtitle ribbon along the bottom of the framed banner
    sub_rect = pygame.Rect(4, plaque_h, bw - 8, sub_strip_h - 4)
    for y in range(sub_rect.top, sub_rect.bottom):
        t = (y - sub_rect.top) / max(1, sub_rect.height - 1)
        r = int(42 - 12 * t)
        g = int(31 - 10 * t)
        b = int(22 - 8 * t)
        pygame.draw.line(surf, (r, g, b, 255), (sub_rect.left, y), (sub_rect.right - 1, y))

    # Crisp gold separator rail between the gold title field and the dark-bronze subtitle strip
    pygame.draw.line(surf, (94, 64, 20), (4, plaque_h - 1), (bw - 5, plaque_h - 1), 1)
    pygame.draw.line(surf, (238, 198, 102), (4, plaque_h), (bw - 5, plaque_h), 2)
    pygame.draw.line(surf, (72, 48, 16), (4, plaque_h + 2), (bw - 5, plaque_h + 2), 1)

    # 3. Ornate layered SSI Gold Box frame (outer dark iron -> beveled gold rail -> recessed dark bronze -> inner gold rule)
    pygame.draw.rect(surf, (24, 16, 10), (0, 0, bw, bh), 2)
    # Beveled metallic gold outer molding
    pygame.draw.line(surf, (248, 222, 146), (2, 2), (bw - 3, 2), 2)
    pygame.draw.line(surf, (244, 212, 130), (2, 2), (2, bh - 3), 2)
    pygame.draw.line(surf, (124, 84, 26), (2, bh - 3), (bw - 3, bh - 3), 2)
    pygame.draw.line(surf, (132, 90, 28), (bw - 3, 2), (bw - 3, bh - 3), 2)
    # Dark Eiffel-iron inner frame groove around the gold title field
    inner_f = pygame.Rect(7, 7, bw - 14, plaque_h - 10)
    pygame.draw.rect(surf, (58, 42, 28), inner_f, 2)
    pygame.draw.rect(surf, (246, 214, 126), inner_f.inflate(-4, -4), 1)

    # Four subtle forged Eiffel-iron corner bosses/diamonds on the gold plaque corners
    boss_r = max(4, min(6, bh // 22))
    for cx, cy in (
        (inner_f.left + 8, inner_f.top + 8),
        (inner_f.right - 9, inner_f.top + 8),
        (inner_f.left + 8, inner_f.bottom - 9),
        (inner_f.right - 9, inner_f.bottom - 9),
    ):
        pts = [(cx, cy - boss_r), (cx + boss_r, cy), (cx, cy + boss_r), (cx - boss_r, cy)]
        pygame.draw.polygon(surf, (54, 39, 28), pts)
        pygame.draw.polygon(surf, (158, 128, 92), pts, 1)
        pygame.draw.circle(surf, (226, 194, 126), (cx - 1, cy - 1), 1)

    # 4. Fit & center the Eiffel-Tower-iron "SAUENGARD" title cleanly inside the gold plaque
    max_tw = inner_f.width - 42
    max_th = inner_f.height - 6
    tw, th = title_surf.get_size()
    draw_title = title_surf
    if tw > max_tw or th > max_th:
        sc = min(max_tw / max(1, tw), max_th / max(1, th))
        draw_title = pygame.transform.smoothscale(
            title_surf,
            (max(16, int(round(tw * sc))), max(12, int(round(th * sc)))),
        )
    tx = (bw - draw_title.get_width()) // 2
    ty = inner_f.top + (inner_f.height - draw_title.get_height()) // 2 + 1
    surf.blit(draw_title, (tx, ty))

    # Flanking antique bronze ornamental rules inside the gold plaque beside the title
    rule_y = inner_f.centery
    left_end = tx - 14
    left_start = inner_f.left + 22
    right_start = tx + draw_title.get_width() + 14
    right_end = inner_f.right - 22
    if left_end - left_start >= 24:
        for sx, ex in ((left_start, left_end), (right_start, right_end)):
            pygame.draw.line(surf, (78, 56, 36), (sx, rule_y - 2), (ex, rule_y - 2), 1)
            pygame.draw.line(surf, (52, 36, 24), (sx + 6, rule_y), (ex - 6, rule_y), 2)
            pygame.draw.line(surf, (242, 210, 124), (sx, rule_y + 2), (ex, rule_y + 2), 1)

    # 5. Engraved antique-gold subtitle centered inside the dark-bronze bottom ribbon
    sub_sz = max(13, min(20, int(round(sub_strip_h * 0.68))))
    sub_font = _load_gothica_font(font_path, sub_sz, bold=False)
    s_sh = sub_font.render(sub_text, True, (12, 8, 5)).convert_alpha()
    s_fg = sub_font.render(sub_text, True, (234, 204, 134)).convert_alpha()
    sx = (bw - s_fg.get_width()) // 2
    sy = sub_rect.top + (sub_rect.height - s_fg.get_height()) // 2
    surf.blit(s_sh, (sx + 1, sy + 1))
    surf.blit(s_fg, (sx, sy))
    # Subtle antique-gold flanking hairlines in the subtitle ribbon
    sub_line_y = sub_rect.centery
    if sx - 28 > sub_rect.left + 16:
        pygame.draw.line(surf, (156, 122, 58), (sub_rect.left + 18, sub_line_y), (sx - 14, sub_line_y), 1)
        pygame.draw.line(
            surf,
            (156, 122, 58),
            (sx + s_fg.get_width() + 14, sub_line_y),
            (sub_rect.right - 18, sub_line_y),
            1,
        )

    return surf


class SplashScreen:
    """Animated classic 1990s SSI AD&D Eye of the Beholder Gold Box splash screen controller."""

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
        self._banner_surf: pygame.Surface | None = None
        self._banner_rect: pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self._art_rect: pygame.Rect = pygame.Rect(0, 0, 0, 0)
        self._title_surf: pygame.Surface | None = None
        self._prompt_font: pygame.font.Font | None = None
        self._mist_surf_cache: dict[int, pygame.Surface] = {}

        # Subtle drifting subterranean mist particles (normalized 0..1 inside the painting rect)
        rng = random.Random(9001)
        self._mist_particles: list[dict[str, float]] = [
            {
                "x": rng.random(),
                "y": rng.uniform(0.08, 0.56),
                "vx": rng.uniform(0.006, 0.017) * (1.0 if i % 3 != 0 else -1.0),
                "amp_y": rng.uniform(0.004, 0.012),
                "phase": rng.uniform(0.0, math.tau),
                "radius": rng.uniform(32.0, 82.0),
                "alpha": rng.uniform(14.0, 28.0),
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
        """Cache viewport-scaled background artwork, Gold Box banner geometry, and mist layer for `(w, h)`."""
        if self._cached_size == (w, h):
            return
        self._cached_size = (w, h)

        # Classic SSI Gold Box framing:
        # 1) Top framed Gold Banner sits cleanly ABOVE the painting so Queen Jannbrielle's spiked
        #    crown & head are NEVER obscured and Si'Kira's dagger & all 6 heroes stay 100% visible.
        outer_pad_y = max(8, int(round(h * 0.013)))
        gap_y = max(6, int(round(h * 0.010)))
        banner_h = max(88, min(142, int(round(h * 0.168))))
        art_top = outer_pad_y + banner_h + gap_y
        art_h = max(160, h - art_top - outer_pad_y)

        # Fit painting full-height (zero top crop -> Queen's crown 100% safe; zero bottom crop -> heroes safe)
        # Allow a subtle, natural horizontal fill up to 1.14x to fit standard 16:10 / 16:9 screens edge-to-edge
        # inside classic antique Gold Box side framing without distorting faces.
        if self._raw_bg is not None:
            bw, bh = self._raw_bg.get_size()
            src_aspect = bw / max(1.0, float(bh))
        else:
            src_aspect = 16.0 / 9.0

        max_content_w = max(320, w - max(16, int(round(w * 0.024))))
        nat_art_w = int(round(art_h * src_aspect))
        max_stretch_w = int(round(nat_art_w * 1.14))
        art_w = min(max_content_w, max_stretch_w) if max_content_w >= nat_art_w else max_content_w
        art_x = (w - art_w) // 2
        self._art_rect = pygame.Rect(art_x, art_top, art_w, art_h)
        self._banner_rect = pygame.Rect(art_x, outer_pad_y, art_w, banner_h)

        if self._raw_bg is not None:
            # If the window is narrower than natural aspect, gently center-crop horizontally rather than squishing
            if art_w < int(round(nat_art_w * 0.94)):
                scale = art_h / max(1.0, float(self._raw_bg.get_height()))
                sw = max(art_w, int(round(self._raw_bg.get_width() * scale)))
                scaled = pygame.transform.smoothscale(self._raw_bg, (sw, art_h))
                cx = max(0, (sw - art_w) // 2)
                self._scaled_bg = scaled.subsurface(pygame.Rect(cx, 0, art_w, art_h)).copy()
            else:
                self._scaled_bg = pygame.transform.smoothscale(self._raw_bg, (art_w, art_h))
        else:
            bg = pygame.Surface((art_w, art_h))
            bg.fill((14, 11, 18))
            self._scaled_bg = bg

        title_sz = max(52, min(116, int(round(banner_h * 0.78))))
        prompt_sz = max(15, min(25, int(round(h * 0.028))))

        self._title_surf = render_forged_iron_title("SAUENGARD", self.font_path, title_sz)
        self._banner_surf = render_eob_gold_banner(
            self._title_surf,
            "A Tactical Dungeon Crawler of Quantum Wyrdness",
            self.font_path,
            art_w,
            banner_h,
        )
        self._prompt_font = _load_gothica_font(self.font_path, prompt_sz, bold=True)

    def _get_mist_puff(self, radius: int, is_cyan: bool) -> pygame.Surface:
        """Return a cached soft radial mist puff surface (cool cyan or alpine silver)."""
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
            falloff = (1.0 - frac) ** 1.8
            a = max(0, min(255, int(round(14.0 * falloff + 2.0))))
            pygame.draw.circle(surf, (245, 138, 38, a), (r, r), rad_i)
        self._mist_surf_cache[key] = surf
        return surf

    def draw(self, surface: pygame.Surface) -> None:
        """Composite the animated splash screen (backdrop, mist, embers, Gold Box banner, and prompt)."""
        w, h = surface.get_size()
        self._ensure_layout(w, h)
        assert self._scaled_bg is not None
        art = self._art_rect

        # 0. Deep dark-bronze SSI Gold Box cover backdrop + crisp antique gold outer screen rule
        surface.fill((18, 13, 10))
        pygame.draw.rect(surface, (82, 58, 24), (2, 2, w - 4, h - 4), 1)
        pygame.draw.rect(surface, (42, 30, 18), (4, 4, w - 8, h - 8), 1)

        # 1. Painting canvas positioned cleanly BELOW the framed gold banner (zero overlap with Queen's crown!)
        surface.blit(self._scaled_bg, art.topleft)

        # Clip atmospheric glows & mist strictly to the framed painting viewport
        prev_clip = surface.get_clip()
        surface.set_clip(art)

        # 2. Flickering warm amber torchlight glows locked to the painted dungeon wall sconces
        t = self.elapsed
        flicker_a = 0.72 + 0.16 * math.sin(t * 8.7) + 0.12 * math.cos(t * 15.3)
        flicker_b = 0.72 + 0.15 * math.sin(t * 10.4 + 1.4) + 0.13 * math.cos(t * 17.9)
        torch_nodes = (
            (0.252, 0.285, 0.14, flicker_a, 130),
            (0.400, 0.355, 0.10, flicker_b, 105),
            (0.960, 0.275, 0.15, flicker_b, 135),
            (0.490, 0.760, 0.14, flicker_a, 90),
        )
        for nx, ny, nrad, flk, peak_a in torch_nodes:
            rad = max(28, int(round(min(art.width, art.height) * nrad)))
            glow = self._get_torch_glow(rad).copy()
            glow.set_alpha(max(0, min(255, int(round(peak_a * flk)))))
            gx = art.left + int(round(art.width * nx)) - glow.get_width() // 2
            gy = art.top + int(round(art.height * ny)) - glow.get_height() // 2
            surface.blit(glow, (gx, gy))

        # 3. Subtle drifting subterranean mist wisps across the arches and spectral Queen
        for p in self._mist_particles:
            px = art.left + int(round(p["x"] * art.width))
            py = art.top + int(round((p["y"] + math.sin(t * 0.7 + p["phase"]) * p["amp_y"]) * art.height))
            puff = self._get_mist_puff(int(p["radius"]), p["tint"] > 0.5)
            puff_copy = puff.copy()
            puff_copy.set_alpha(int(round(p["alpha"])))
            surface.blit(puff_copy, (px - puff.get_width() // 2, py - puff.get_height() // 2))

        # Subtle bottom atmospheric vignette so the bottom prompt reads cleanly without hiding faces
        bot_vig_h = max(46, int(round(art.height * 0.10)))
        bot_vig = pygame.Surface((art.width, bot_vig_h), pygame.SRCALPHA)
        for y in range(bot_vig_h):
            a = int(round(190 * (y / float(bot_vig_h)) ** 1.4))
            pygame.draw.line(bot_vig, (8, 6, 9, a), (0, y), (art.width, y))
        surface.blit(bot_vig, (art.left, art.bottom - bot_vig_h))

        surface.set_clip(prev_clip)

        # Crisp beveled gold & dark-bronze SSI frame around the painting viewport
        pygame.draw.rect(surface, (28, 19, 12), art.inflate(4, 4), 2)
        pygame.draw.rect(surface, (186, 144, 62), art.inflate(2, 2), 1)
        pygame.draw.rect(surface, (58, 42, 24), art, 1)

        # 4. Framed SSI Eye of the Beholder Gold Banner with Eiffel-Tower-iron "SAUENGARD" at top
        if self._banner_surf is not None:
            surface.blit(self._banner_surf, self._banner_rect.topleft)

        # 5. Subtle pulsing "PRESS ANY KEY TO START" at the bottom edge of the framed artwork
        if self._prompt_font is not None and self.elapsed >= 0.45:
            intro_ramp = min(1.0, (self.elapsed - 0.45) / 0.80)
            pulse = 0.60 + 0.40 * (0.5 + 0.5 * math.sin(t * 2.8))
            p_alpha = max(0, min(255, int(round(255 * intro_ramp * pulse))))
            prompt_txt = "PRESS ANY KEY TO START"
            pw, ph = self._prompt_font.size(prompt_txt)
            py = art.bottom - ph - max(8, int(round(art.height * 0.018)))
            px = art.centerx - pw // 2

            sh_s = self._prompt_font.render(prompt_txt, True, (4, 3, 6)).convert_alpha()
            sh_s.set_alpha(p_alpha)
            for ox, oy in ((2, 2), (-1, 1), (1, -1)):
                surface.blit(sh_s, (px + ox, py + oy))
            fg_s = self._prompt_font.render(prompt_txt, True, (242, 220, 162)).convert_alpha()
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
