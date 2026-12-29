"""Grimdark Oil-Quenched Blackened Wrought Iron animated splash screen for Sauengard.

Features:
  - Monolithic single-piece cast wrought-iron relief title plaque positioned cleanly ABOVE
    the painting so Queen Jannbrielle's crown and head are NEVER obscured and all six
    foreground heroes remain 100% intact
  - Raised cast-relief "SAUENGARD" lettering emerging seamlessly from the same hammered
    charcoal-iron slab (`assets/fonts/Gothica-Book.ttf`), with subtle recessed forge-scale
    patina tucked in the crevices and sharp warm torch-amber bevel highlights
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


def _dilate_alpha(mask_surf: pygame.Surface, steps: int = 2) -> pygame.Surface:
    """Fast 4-neighbor morphological dilation of a glyph alpha mask for cast root fillets & crevice patina."""
    cur = mask_surf.copy()
    for _ in range(max(1, int(steps))):
        nxt = cur.copy()
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nxt.blit(cur, (ox, oy), special_flags=pygame.BLEND_RGBA_MAX)
        cur = nxt
    return cur


def _lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    """Linearly interpolate between two RGB color tuples clamped to `[0.0, 1.0]`."""
    u = max(0.0, min(1.0, float(t)))
    return (
        int(round(a[0] + (b[0] - a[0]) * u)),
        int(round(a[1] + (b[1] - a[1]) * u)),
        int(round(a[2] + (b[2] - a[2]) * u)),
    )


def render_forged_iron_title(text: str, font_path: Path, size: int) -> pygame.Surface:
    """Render `text` as standalone oil-quenched blackened wrought-iron relief lettering.

    Dark charcoal-forged walls rise into satin hammered iron-steel crowns caught by warm
    torch-amber specular bevel ridges (warm R > G > B forge patina, never cold chrome).
    """
    font = _load_gothica_font(font_path, size, bold=True)
    tracking = max(4, int(round(size * 0.105)))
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

    pad_l, pad_t, pad_r, pad_b = 12, 8, 16, 12
    out = pygame.Surface((gw + pad_l + pad_r, gh + pad_t + pad_b), pygame.SRCALPHA)

    # 1. Deep oil-quenched undercut shadow pooled strictly lower-right
    dark_glyph = mask_surf.copy()
    dark_glyph.fill((12, 10, 9, 255), special_flags=pygame.BLEND_RGBA_MULT)
    for ox, oy, a in ((5, 6, 85), (3, 4, 165), (2, 3, 225), (1, 2, 248)):
        sh = dark_glyph.copy()
        sh.set_alpha(a)
        out.blit(sh, (pad_l + ox, pad_t + oy))

    # 2. Sculpted 3-ring morphological cast bevel (charcoal-iron slope -> rubbed steel-iron crown)
    rings: list[pygame.Surface] = [mask_surf]
    cur = mask_surf
    for _ in range(3):
        cur = _erode_alpha(cur)
        rings.append(cur)

    iron = pygame.Surface((gw, gh), pygame.SRCALPHA)
    ring_colors = (
        (54, 50, 47),     # Ring 0: cast sloped outer wall
        (92, 85, 79),     # Ring 1: rising forged shoulder
        (136, 125, 113),  # Ring 2: rubbed blackened-iron crown plateau
        (170, 146, 118),  # Ring 3: torch-warmed central cast spine
    )
    for idx, r_mask in enumerate(rings):
        layer = r_mask.copy()
        layer.fill((*ring_colors[idx], 255), special_flags=pygame.BLEND_RGBA_MULT)
        ox = -1 if idx >= 2 else 0
        oy = -1 if idx >= 1 else 0
        iron.blit(layer, (ox, oy))

    # Overhead torchlight metallic sheen gradient
    shade = pygame.Surface((gw, gh), pygame.SRCALPHA)
    for y in range(gh):
        t = y / max(1, gh - 1)
        if t < 0.38:
            val = int(252 - 14 * (t / 0.38))
        elif t < 0.80:
            val = int(238 - 44 * ((t - 0.38) / 0.42))
        else:
            val = int(194 + 18 * ((t - 0.80) / 0.20))
        pygame.draw.line(shade, (val, val, val, 255), (0, y), (gw - 1, y))
    iron.blit(shade, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    iron.blit(mask_surf, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(iron, (pad_l, pad_t))

    # 3. Sharp upper-left warm torch-amber specular bevel ridge & dark lower-right chamfer
    top_edge = mask_surf.copy()
    cut_dn = pygame.Surface((gw, gh), pygame.SRCALPHA)
    cut_dn.blit(mask_surf, (1, 2))
    top_edge.blit(cut_dn, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
    top_edge.fill((232, 184, 126, 225), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(top_edge, (pad_l, pad_t))

    bot_edge = mask_surf.copy()
    cut_up = pygame.Surface((gw, gh), pygame.SRCALPHA)
    cut_up.blit(mask_surf, (-1, -2))
    bot_edge.blit(cut_up, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
    bot_edge.fill((12, 10, 9, 200), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(bot_edge, (pad_l, pad_t))

    return out


def render_blackened_iron_banner(
    title_text: str,
    font_path: Path,
    banner_w: int,
    banner_h: int,
) -> pygame.Surface:
    """Render a monolithic single-piece oil-quenched blackened wrought-iron cast-relief banner.

    The recessed slab, stepped outer frame molding, corner bosses, flanking bars, and raised
    "SAUENGARD" lettering are cast from one continuous forged charcoal-iron alloy — sharing
    the exact same sand-cast hammer grain, subtle recessed warm forge-scale patina in the
    deepest grooves/roots, and crisp torch-amber upper-left bevel highlights (no subtitle).
    """
    bw = max(320, int(banner_w))
    bh = max(72, int(banner_h))
    surf = pygame.Surface((bw, bh), pygame.SRCALPHA)

    # Oil-quenched blackened wrought iron material ramp
    deep_shadow = (10, 9, 9)
    slab_top = (38, 35, 33)
    slab_mid = (50, 46, 43)
    slab_bot = (26, 24, 23)
    relief_base = (54, 50, 47)
    relief_mid = (92, 85, 79)
    relief_crown = (136, 125, 113)
    bevel_hi = (232, 184, 126)
    patina_col = (88, 48, 24)  # subtle warm forge-scale rust tucked strictly into deep seams
    patina_alpha = 132
    hi_alpha = 228

    # 1. Build tracked "SAUENGARD" glyph mask centered inside the monolithic iron slab
    font_sz = max(36, int(round(bh * 0.72)))
    font = _load_gothica_font(font_path, font_sz, bold=True)
    tracking = max(5, int(round(font_sz * 0.11)))
    glyphs = [font.render(ch, True, (255, 255, 255)).convert_alpha() for ch in title_text]
    tw = sum(g.get_width() for g in glyphs) + tracking * max(0, len(glyphs) - 1)
    th = max((g.get_height() for g in glyphs), default=1)
    mask_s = pygame.Surface((max(1, tw), max(1, th)), pygame.SRCALPHA)
    cx_g = 0
    for g in glyphs:
        mask_s.blit(g, (cx_g, (th - g.get_height()) // 2))
        cx_g += g.get_width() + tracking

    max_tw = max(120, bw - max(120, int(round(bw * 0.18))))
    max_th = max(28, bh - max(26, int(round(bh * 0.28))))
    if tw > max_tw or th > max_th:
        sc = min(max_tw / float(tw), max_th / float(th))
        mask_s = pygame.transform.smoothscale(
            mask_s,
            (max(16, int(round(tw * sc))), max(12, int(round(th * sc)))),
        )
        tw, th = mask_s.get_size()

    tx = (bw - tw) // 2
    ty = (bh - th) // 2 + 1
    title_rect = pygame.Rect(tx, ty, tw, th)
    full_mask = pygame.Surface((bw, bh), pygame.SRCALPHA)
    full_mask.blit(mask_s, (tx, ty))

    # 2. Recessed charcoal-forged slab gradient with darkened overhead-torch falloff at ends
    for y in range(bh):
        t = y / max(1, bh - 1)
        col = _lerp_rgb(slab_top, slab_mid, t / 0.36) if t < 0.36 else _lerp_rgb(slab_mid, slab_bot, (t - 0.36) / 0.64)
        pygame.draw.line(surf, (*col, 255), (0, y), (bw - 1, y))

    vig = pygame.Surface((bw, bh), pygame.SRCALPHA)
    edge_w = max(48, int(bw * 0.24))
    for x in range(edge_w):
        k = (1.0 - x / float(edge_w)) ** 1.5
        a = int(round(112 * k))
        pygame.draw.line(vig, (*deep_shadow, a), (x, 0), (x, bh - 1))
        pygame.draw.line(vig, (*deep_shadow, a), (bw - 1 - x, 0), (bw - 1 - x, bh - 1))
    surf.blit(vig, (0, 0))

    # 3. Continuous sand-cast & hammered iron micro-grain shared across slab AND raised letters
    rng = random.Random(1381991)
    grain = pygame.Surface((bw, bh), pygame.SRCALPHA)
    for _ in range(max(140, int(bw * bh / 115))):
        gx = rng.randint(4, bw - 5)
        gy = rng.randint(4, bh - 5)
        rw = rng.randint(3, 14)
        rh = rng.randint(2, 7)
        if rng.random() < 0.58:
            pygame.draw.ellipse(grain, (*deep_shadow, rng.randint(20, 44)), (gx, gy, rw, rh))
        else:
            pygame.draw.ellipse(grain, (*relief_crown, rng.randint(10, 24)), (gx, gy, rw, rh))
    for _ in range(max(40, bh // 2)):
        sy = rng.randint(6, bh - 7)
        c = (*bevel_hi, rng.randint(7, 16)) if rng.random() < 0.45 else (*deep_shadow, rng.randint(12, 24))
        pygame.draw.line(grain, c, (8, sy), (bw - 9, sy), 1)
    if hasattr(pygame.transform, "box_blur"):
        grain = pygame.transform.box_blur(grain, 2)
    surf.blit(grain, (0, 0))

    # 4. Heavy stepped cast-iron frame molding + recessed channel groove
    frame_in = max(10, min(14, bh // 8))
    inner_f = pygame.Rect(frame_in, frame_in, bw - frame_in * 2, bh - frame_in * 2)
    pygame.draw.rect(surf, (*deep_shadow, 225), inner_f.inflate(4, 4), 3)
    pygame.draw.rect(surf, (*relief_mid, 255), (2, 2, bw - 4, bh - 4), 6)
    pygame.draw.line(surf, (*bevel_hi, hi_alpha), (2, 2), (bw - 3, 2), 2)
    pygame.draw.line(surf, (*bevel_hi, int(hi_alpha * 0.85)), (2, 2), (2, bh - 3), 2)
    pygame.draw.line(surf, (*deep_shadow, 245), (2, bh - 3), (bw - 3, bh - 3), 2)
    pygame.draw.line(surf, (*deep_shadow, 245), (bw - 3, 2), (bw - 3, bh - 3), 2)
    # Recessed inner lip (dark shadow top/left, caught light bottom/right)
    pygame.draw.line(surf, (*deep_shadow, 225), (inner_f.left, inner_f.top), (inner_f.right, inner_f.top), 2)
    pygame.draw.line(surf, (*deep_shadow, 215), (inner_f.left, inner_f.top), (inner_f.left, inner_f.bottom), 2)
    pygame.draw.line(surf, (*relief_crown, 145), (inner_f.left, inner_f.bottom), (inner_f.right, inner_f.bottom), 1)
    pygame.draw.line(surf, (*relief_crown, 130), (inner_f.right, inner_f.top), (inner_f.right, inner_f.bottom), 1)
    pygame.draw.rect(surf, (8, 7, 7, 255), (0, 0, bw, bh), 2)

    # 5. Cast-relief flanking ornamental bars & 4 corner diamond bosses in the same wrought iron
    bar_y = bh // 2
    boss_off = frame_in + 9
    l0, l1 = boss_off + 12, title_rect.left - 20
    r0, r1 = title_rect.right + 20, bw - boss_off - 12
    if l1 - l0 >= 22:
        for sx, ex in ((l0, l1), (r0, r1)):
            pygame.draw.line(surf, (*deep_shadow, 215), (sx + 2, bar_y + 3), (ex + 2, bar_y + 3), 3)
            pygame.draw.line(surf, (*relief_mid, 255), (sx, bar_y), (ex, bar_y), 3)
            pygame.draw.line(surf, (*bevel_hi, int(hi_alpha * 0.85)), (sx, bar_y - 1), (ex, bar_y - 1), 1)
            dcx = ex if sx == l0 else sx
            pts = [(dcx, bar_y - 5), (dcx + 5, bar_y), (dcx, bar_y + 5), (dcx - 5, bar_y)]
            pygame.draw.polygon(surf, (*deep_shadow, 210), [(x + 2, y + 2) for x, y in pts])
            pygame.draw.polygon(surf, (*relief_crown, 255), pts)
            pygame.draw.line(surf, (*bevel_hi, hi_alpha), (dcx - 5, bar_y), (dcx, bar_y - 5), 1)
            pygame.draw.line(surf, (*deep_shadow, 215), (dcx + 5, bar_y), (dcx, bar_y + 5), 1)

    for cx, cy in (
        (boss_off, boss_off),
        (bw - boss_off - 1, boss_off),
        (boss_off, bh - boss_off - 1),
        (bw - boss_off - 1, bh - boss_off - 1),
    ):
        pts = [(cx, cy - 5), (cx + 5, cy), (cx, cy + 5), (cx - 5, cy)]
        pygame.draw.polygon(surf, (*deep_shadow, 220), [(x + 2, y + 2) for x, y in pts])
        pygame.draw.polygon(surf, (*relief_mid, 255), pts)
        pygame.draw.polygon(surf, (*relief_crown, 255), [(cx, cy - 3), (cx + 3, cy), (cx, cy + 3), (cx - 3, cy)])
        pygame.draw.line(surf, (*bevel_hi, hi_alpha), (cx - 5, cy), (cx, cy - 5), 1)

    # 6. Subtle warm forge-scale rust patina pooled organically in frame crevices & letter roots
    pat = pygame.Surface((bw, bh), pygame.SRCALPHA)
    pygame.draw.rect(pat, (*patina_col, int(patina_alpha * 0.95)), inner_f.inflate(2, 2), 6)
    for cx, cy in (
        (boss_off + 2, boss_off + 2),
        (bw - boss_off - 3, boss_off + 2),
        (boss_off + 2, bh - boss_off - 3),
        (bw - boss_off - 3, bh - boss_off - 3),
    ):
        pygame.draw.circle(pat, (*patina_col, patina_alpha), (cx, cy), 14)
    dil = _dilate_alpha(full_mask, steps=4)
    dil.fill((*patina_col, patina_alpha), special_flags=pygame.BLEND_RGBA_MULT)
    pat.blit(dil, (0, 0))
    if hasattr(pygame.transform, "box_blur"):
        pat = pygame.transform.box_blur(pat, 3)
    rng_p = random.Random(7731)
    for _ in range(max(45, bw // 12)):
        px_n = rng_p.randint(0, bw - 1)
        py_n = rng_p.randint(0, bh - 1)
        pygame.draw.ellipse(pat, (0, 0, 0, 0), (px_n - 11, py_n - 7, 22, 14))
    surf.blit(pat, (0, 0))

    # 7. Raised single-piece cast-relief "SAUENGARD" lettering
    # 7a. Undercut casting shadow pooled tightly lower-right where letters extrude out of the slab
    sh_base = full_mask.copy()
    sh_base.fill((*deep_shadow, 255), special_flags=pygame.BLEND_RGBA_MULT)
    for ox, oy, a in ((5, 6, 85), (3, 4, 165), (2, 3, 230), (1, 2, 250)):
        s_l = sh_base.copy()
        s_l.set_alpha(a)
        surf.blit(s_l, (ox, oy))

    fillet = _dilate_alpha(full_mask, steps=1)
    fillet.fill((*deep_shadow, 155), special_flags=pygame.BLEND_RGBA_MULT)
    surf.blit(fillet, (0, 0))

    # 7b. 3-ring sculpted bevel climbing from charcoal-iron root -> hammered iron-steel plateau
    rings = [full_mask]
    cur = full_mask
    for _ in range(3):
        cur = _erode_alpha(cur)
        rings.append(cur)

    letters = pygame.Surface((bw, bh), pygame.SRCALPHA)
    ring_cols = (
        relief_base,
        relief_mid,
        relief_crown,
        _lerp_rgb(relief_crown, bevel_hi, 0.35),
    )
    for idx, r_mask in enumerate(rings):
        layer = r_mask.copy()
        layer.fill((*ring_cols[idx], 255), special_flags=pygame.BLEND_RGBA_MULT)
        ox = -1 if idx >= 2 else 0
        oy = -1 if idx >= 1 else 0
        letters.blit(layer, (ox, oy))

    v_sheen = pygame.Surface((bw, bh), pygame.SRCALPHA)
    for y in range(title_rect.top, min(bh, title_rect.bottom + 2)):
        t = (y - title_rect.top) / max(1, title_rect.height - 1)
        if t < 0.38:
            val = int(252 - 14 * (t / 0.38))
        elif t < 0.80:
            val = int(238 - 44 * ((t - 0.38) / 0.42))
        else:
            val = int(194 + 18 * ((t - 0.80) / 0.20))
        pygame.draw.line(v_sheen, (val, val, val, 255), (0, y), (bw - 1, y))
    letters.blit(v_sheen, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

    # Shared sand-cast grain on raised faces so letters and slab visibly come from 1 solid mold
    letters.blit(grain, (0, 0))
    letters.blit(full_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    surf.blit(letters, (0, 0))

    # 7c. Crisp upper-left torch-amber specular ridge & lower-right dark cast chamfer
    top_edge = full_mask.copy()
    cut_dn = pygame.Surface((bw, bh), pygame.SRCALPHA)
    cut_dn.blit(full_mask, (1, 2))
    top_edge.blit(cut_dn, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
    top_edge.fill((*bevel_hi, hi_alpha), special_flags=pygame.BLEND_RGBA_MULT)
    surf.blit(top_edge, (0, 0))

    bot_edge = full_mask.copy()
    cut_up = pygame.Surface((bw, bh), pygame.SRCALPHA)
    cut_up.blit(full_mask, (-1, -2))
    bot_edge.blit(cut_up, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
    bot_edge.fill((*deep_shadow, 200), special_flags=pygame.BLEND_RGBA_MULT)
    surf.blit(bot_edge, (0, 0))

    return surf


def render_eob_gold_banner(
    title_surf: pygame.Surface,
    sub_text: str,
    font_path: Path,
    banner_w: int,
    banner_h: int,
) -> pygame.Surface:
    """Backwards-compatible alias delegating to the monolithic oil-quenched blackened iron banner."""
    _ = (title_surf, sub_text)
    return render_blackened_iron_banner("SAUENGARD", font_path, banner_w, banner_h)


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

        # Oil-Quenched Blackened Iron framing:
        # 1) Top monolithic cast-iron banner sits cleanly ABOVE the painting so Queen Jannbrielle's
        #    crown & head are NEVER obscured and Si'Kira's dagger & all 6 heroes stay 100% visible.
        outer_pad_y = max(8, int(round(h * 0.013)))
        gap_y = max(6, int(round(h * 0.010)))
        banner_h = max(78, min(116, int(round(h * 0.132))))
        art_top = outer_pad_y + banner_h + gap_y
        art_h = max(160, h - art_top - outer_pad_y)

        # Fit painting full-height (zero top crop -> Queen's crown 100% safe; zero bottom crop -> heroes safe)
        # Allow a subtle, natural horizontal fill up to 1.14x to fit standard 16:10 / 16:9 screens edge-to-edge
        # inside the forged iron cover frame without distorting faces.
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

        title_sz = max(52, min(116, int(round(banner_h * 0.72))))
        prompt_sz = max(15, min(25, int(round(h * 0.028))))

        self._title_surf = render_forged_iron_title("SAUENGARD", self.font_path, title_sz)
        self._banner_surf = render_blackened_iron_banner("SAUENGARD", self.font_path, art_w, banner_h)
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
        """Composite the animated splash screen (backdrop, mist, torchlight, blackened iron banner, and prompt)."""
        w, h = surface.get_size()
        self._ensure_layout(w, h)
        assert self._scaled_bg is not None
        art = self._art_rect

        # 0. Deep charcoal-iron backdrop + subtle oil-quenched forged outer screen rule
        surface.fill((12, 11, 11))
        pygame.draw.rect(surface, (62, 56, 52), (2, 2, w - 4, h - 4), 1)
        pygame.draw.rect(surface, (28, 25, 24), (4, 4, w - 8, h - 8), 1)

        # 1. Painting canvas positioned cleanly BELOW the cast-iron banner (zero overlap with Queen's crown!)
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

        # Crisp beveled oil-quenched wrought-iron frame around the painting viewport
        pygame.draw.rect(surface, (16, 14, 14), art.inflate(4, 4), 2)
        pygame.draw.rect(surface, (98, 88, 78), art.inflate(2, 2), 1)
        pygame.draw.rect(surface, (40, 36, 34), art, 1)

        # 4. Monolithic Oil-Quenched Blackened Wrought Iron "SAUENGARD" relief banner at top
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
            fg_s = self._prompt_font.render(prompt_txt, True, (216, 194, 158)).convert_alpha()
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
