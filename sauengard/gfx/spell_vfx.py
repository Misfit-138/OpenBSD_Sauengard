"""High-craft grimdark 2.5D Quantum Spell VFX renderer for Sauengard.

All 29 Quantum Spells use pixel-smooth Gaussian additive light bloom
(`BLEND_RGB_ADD`), volumetric light-shafts, branching Tesla lightning,
monster-anchored targeting, and 11 bespoke hand-painted dark-fantasy VFX
sprites — eliminating flat placeholder geometry and hard circular halos.
"""

from __future__ import annotations

import math
from typing import Any

import pygame

# ---------------------------------------------------------------------------
# Precomputed Smooth Gaussian Bloom & Volumetric Light-Shaft Textures
# ---------------------------------------------------------------------------

_GAUSSIAN_GLOW_BASE: pygame.Surface | None = None
_VOLUMETRIC_BEAM_BASE: pygame.Surface | None = None
_SCALED_GLOW_CACHE: dict[tuple[int, int, int, int], pygame.Surface] = {}


def _clamp8(v: float) -> int:
    return 0 if v <= 0.0 else (255 if v >= 255.0 else int(round(v)))


def _get_gaussian_glow_base() -> pygame.Surface:
    """Return a cached 64x64 pixel-smooth radial Gaussian white glow texture (true 0 at edges)."""
    global _GAUSSIAN_GLOW_BASE
    if _GAUSSIAN_GLOW_BASE is None:
        sz = 64
        surf = pygame.Surface((sz, sz))
        half = (sz - 1) * 0.5
        for y in range(sz):
            dy = (y - half) / half
            for x in range(sz):
                dx = (x - half) / half
                r2 = dx * dx + dy * dy
                if r2 >= 1.0:
                    v = 0
                else:
                    # Smooth bell curve reaching exact 0 at r = 1.0 (zero circular halo seam!)
                    fall = (1.0 - r2) ** 2.6 * math.exp(-r2 * 1.65)
                    v = _clamp8(255.0 * fall)
                surf.set_at((x, y), (v, v, v))
        _GAUSSIAN_GLOW_BASE = surf
    return _GAUSSIAN_GLOW_BASE


def _get_volumetric_beam_base() -> pygame.Surface:
    """Return a cached 64x64 horizontal-Gaussian vertical light-shaft texture with feathered top/bottom."""
    global _VOLUMETRIC_BEAM_BASE
    if _VOLUMETRIC_BEAM_BASE is None:
        sz = 64
        surf = pygame.Surface((sz, sz))
        half = (sz - 1) * 0.5
        for y in range(sz):
            ty = y / float(sz - 1)
            # Soft fade-in at top, brightest near floor impact, soft feather at very bottom
            v_env = min(1.0, ty * 2.4) * (1.0 if ty < 0.88 else max(0.0, (1.0 - ty) / 0.12))
            for x in range(sz):
                nx = abs(x - half) / half
                if nx >= 1.0:
                    v = 0
                else:
                    h_env = (1.0 - nx * nx) ** 2.5 * math.exp(-nx * nx * 2.2)
                    v = _clamp8(255.0 * h_env * v_env)
                surf.set_at((x, y), (v, v, v))
        _VOLUMETRIC_BEAM_BASE = surf
    return _VOLUMETRIC_BEAM_BASE


def _add_glow_disc(
    glow_surf: pygame.Surface,
    cx: int,
    cy: int,
    radius: float,
    rgb: tuple[int, int, int],
    intensity: float = 1.0,
) -> None:
    """Blit a velvety smooth Gaussian additive light bloom onto an RGB glow canvas (zero hard halo edges!)."""
    if radius < 3.0 or intensity <= 0.02:
        return
    diam = max(6, int(round(radius * 2.2)))
    # Quantize diam & color slightly to keep small LRU cache blazing fast at 60fps
    q_d = max(8, (diam // 4) * 4)
    r0 = _clamp8(rgb[0] * intensity)
    g0 = _clamp8(rgb[1] * intensity)
    b0 = _clamp8(rgb[2] * intensity)
    if (r0, g0, b0) == (0, 0, 0):
        return
    key = (q_d, r0 >> 3, g0 >> 3, b0 >> 3)
    tinted = _SCALED_GLOW_CACHE.get(key)
    if tinted is None:
        base = pygame.transform.smoothscale(_get_gaussian_glow_base(), (q_d, q_d))
        base.fill((r0, g0, b0), special_flags=pygame.BLEND_RGB_MULT)
        if len(_SCALED_GLOW_CACHE) > 256:
            _SCALED_GLOW_CACHE.clear()
        _SCALED_GLOW_CACHE[key] = base
        tinted = base
    glow_surf.blit(tinted, (cx - q_d // 2, cy - q_d // 2), special_flags=pygame.BLEND_RGB_ADD)


def _add_volumetric_beam(
    glow_surf: pygame.Surface,
    cx: int,
    top_y: int,
    bot_y: int,
    width: float,
    rgb: tuple[int, int, int],
    intensity: float = 1.0,
) -> None:
    """Blit a smooth horizontal-Gaussian volumetric cathedral light-shaft onto an RGB glow canvas."""
    bw = max(6, int(round(width)))
    bh = max(8, int(round(bot_y - top_y)))
    r0 = _clamp8(rgb[0] * intensity)
    g0 = _clamp8(rgb[1] * intensity)
    b0 = _clamp8(rgb[2] * intensity)
    if (r0, g0, b0) == (0, 0, 0):
        return
    beam = pygame.transform.smoothscale(_get_volumetric_beam_base(), (bw, bh))
    beam.fill((r0, g0, b0), special_flags=pygame.BLEND_RGB_MULT)
    glow_surf.blit(beam, (cx - bw // 2, int(top_y)), special_flags=pygame.BLEND_RGB_ADD)


def _draw_jagged_bolt(
    surface: pygame.Surface,
    glow: pygame.Surface | None,
    glow_off: tuple[int, int],
    a: tuple[int, int],
    b: tuple[int, int],
    *,
    segs: int,
    jitter: float,
    seed: float,
    outer_col: tuple[int, int, int],
    core_col: tuple[int, int, int],
    width: int = 3,
    alpha: int = 235,
    fork: bool = True,
) -> list[tuple[int, int]]:
    """Draw a sharp multi-segment Tesla lightning bolt with optional secondary fork branches."""
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    dist = max(1.0, math.hypot(dx, dy))
    px, py = -dy / dist, dx / dist
    pts: list[tuple[int, int]] = [a]
    for i in range(1, segs):
        t = i / float(segs)
        env = math.sin(t * math.pi)
        off = math.sin(i * 4.9 + seed) * jitter * env + math.cos(i * 8.3 - seed * 1.3) * (jitter * 0.35) * env
        pts.append((int(round(a[0] + dx * t + px * off)), int(round(a[1] + dy * t + py * off))))
    pts.append(b)
    if len(pts) >= 2:
        pygame.draw.lines(surface, (*outer_col, alpha), False, pts, width + 2)
        pygame.draw.lines(surface, (*core_col, min(255, alpha + 20)), False, pts, max(1, width - 1))
        if glow is not None:
            gx0, gy0 = glow_off
            for pt in pts[1::2]:
                _add_glow_disc(glow, pt[0] - gx0, pt[1] - gy0, 18.0, outer_col, 0.42 * (alpha / 255.0))
        if fork and len(pts) >= 5:
            for fi, idx in enumerate((len(pts) // 3, (len(pts) * 2) // 3)):
                src = pts[idx]
                f_ang = math.atan2(dy, dx) + (0.62 if fi % 2 == 0 else -0.62) + math.sin(seed + fi) * 0.22
                f_len = dist * 0.28
                mid = (
                    src[0] + int(round(math.cos(f_ang + 0.18) * f_len * 0.52)),
                    src[1] + int(round(math.sin(f_ang + 0.18) * f_len * 0.52)),
                )
                end = (
                    src[0] + int(round(math.cos(f_ang - 0.10) * f_len)),
                    src[1] + int(round(math.sin(f_ang - 0.10) * f_len)),
                )
                pygame.draw.lines(surface, (*outer_col, int(alpha * 0.72)), False, [src, mid, end], 2)
                pygame.draw.lines(surface, (*core_col, int(alpha * 0.85)), False, [src, mid, end], 1)
    return pts


def _get_vfx_sprite(assets: Any, key: str) -> pygame.Surface | None:
    if assets is None or not hasattr(assets, "get_vfx_sprite"):
        return None
    return assets.get_vfx_sprite(key)


def _blit_vfx_sprite(
    ov: pygame.Surface,
    spr: pygame.Surface,
    cx: int,
    cy: int,
    target_h: float,
    alpha: int,
    *,
    tint: tuple[int, int, int] | None = None,
    angle: float = 0.0,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    flip_x: bool = False,
) -> tuple[int, int]:
    """Scale, optionally flip/rotate/tint, and center-blit a bespoke painted VFX sprite onto `ov`."""
    if alpha <= 4 or target_h < 8.0:
        return (0, 0)
    sc = target_h / max(1.0, float(spr.get_height()))
    tw = max(4, int(round(spr.get_width() * sc * scale_x)))
    th = max(4, int(round(spr.get_height() * sc * scale_y)))
    img = pygame.transform.smoothscale(spr, (tw, th))
    if flip_x:
        img = pygame.transform.flip(img, True, False)
    if abs(angle) > 0.5:
        img = pygame.transform.rotozoom(img, angle, 1.0)
    if tint is not None or alpha < 252:
        r, g, b = tint if tint is not None else (255, 255, 255)
        img = img.copy()
        img.fill((r, g, b, _clamp8(alpha)), special_flags=pygame.BLEND_RGBA_MULT)
    ov.blit(img, (cx - img.get_width() // 2, cy - img.get_height() // 2))
    return img.get_size()


def _draw_rune_sigil(
    ov: pygame.Surface,
    glow: pygame.Surface,
    assets: Any,
    cx: int,
    cy: int,
    *,
    diameter: float,
    alpha: int,
    tint: tuple[int, int, int],
    angle: float = 0.0,
    perspective_y: float = 0.56,
) -> None:
    """Project our painted gothic rune circle flat onto the dungeon flagstones (rotates IN-PLANE first!)."""
    if alpha <= 5 or diameter < 10.0:
        return
    spr = _get_vfx_sprite(assets, "celestial_sigil")
    if spr is not None:
        # Make square first so in-plane rotation stays perfectly circular, THEN squash Y for 2.5D floor perspective!
        sq = max(12, int(round(diameter)))
        img = pygame.transform.smoothscale(spr, (sq, sq))
        if abs(angle) > 0.5:
            img = pygame.transform.rotozoom(img, angle, 1.0)
        fw = max(8, img.get_width())
        fh = max(6, int(round(img.get_height() * perspective_y)))
        img = pygame.transform.smoothscale(img, (fw, fh))
        img = img.copy()
        img.fill((tint[0], tint[1], tint[2], _clamp8(alpha)), special_flags=pygame.BLEND_RGBA_MULT)
        ov.blit(img, (cx - fw // 2, cy - fh // 2))
    else:
        rx = max(6, int(round(diameter * 0.5)))
        ry = max(4, int(round(rx * perspective_y)))
        pygame.draw.ellipse(ov, (*tint, alpha), (cx - rx, cy - ry, rx * 2, ry * 2), 2)
    _add_glow_disc(glow, cx, cy, diameter * 0.55, tint, (alpha / 255.0) * 0.58)


def _draw_painted_flame(
    ov: pygame.Surface,
    glow: pygame.Surface,
    assets: Any,
    bx: int,
    by: int,
    *,
    height: float,
    width_mult: float = 1.0,
    alpha: int = 235,
    flip_x: bool = False,
    tint: tuple[int, int, int] | None = None,
    glow_mult: float = 0.72,
) -> None:
    """Blit our bespoke hand-painted Diablo roaring inferno flame anchored at base `(bx, by)`."""
    if height < 10.0 or alpha <= 6:
        return
    spr = _get_vfx_sprite(assets, "inferno_flame")
    if spr is not None:
        _blit_vfx_sprite(
            ov,
            spr,
            bx,
            by - int(round(height * 0.44)),
            target_h=height,
            alpha=alpha,
            scale_x=width_mult,
            flip_x=flip_x,
            tint=tint,
        )
    else:
        pygame.draw.circle(ov, (255, 130, 36, alpha), (bx, by - int(height * 0.35)), max(5, int(height * 0.25)))
    _add_glow_disc(glow, bx, by - int(round(height * 0.32)), max(18.0, height * 0.56), tint or (255, 118, 34), (alpha / 255.0) * glow_mult)


# ---------------------------------------------------------------------------
# Main High-Craft Spell VFX Dispatcher (28 non-Phantasm Quantum Spells)
# ---------------------------------------------------------------------------


def draw_enhanced_spell_vfx(
    surface: pygame.Surface,
    *,
    family: str,
    outcome: str,
    u: float,
    p0: tuple[int, int],
    p1: tuple[int, int],
    c1: tuple[int, int, int],
    c2: tuple[int, int, int],
    ts: int = 56,
    monster_sprite_box: tuple[int, int, int, int, bool] | None = None,
    assets: Any = None,
    viewport: pygame.Rect | None = None,
) -> None:
    """Render studio-grade grimdark 2.5D VFX for all Quantum spell families."""
    u = max(0.0, min(1.0, u))
    sc = max(0.75, float(ts) / 56.0)
    resisted = outcome == "miss"
    w_mult = 0.58 if resisted else 1.0

    # Anchor precisely onto the monster's actual painted sprite box when targeting a foe!
    self_target = family in ("heal_motes", "heal_motes_big", "purify", "ward_ring", "power_aura")
    if not self_target and monster_sprite_box is not None and p1 != p0:
        mx, my, mw, mh, _ = monster_sprite_box
        ax = mx + mw // 2
        ay = my + int(mh * 0.46)
        foot_y = my + mh - int(4 * sc)
        head_y = my + int(mh * 0.22)
    else:
        ax, ay = p1[0], p1[1] - int(6 * sc)
        foot_y = p1[1] + int(18 * sc)
        head_y = p1[1] - int(22 * sc)

    dim = int(round(290 * sc))
    ov = pygame.Surface((dim, dim), pygame.SRCALPHA)
    glow = pygame.Surface((dim, dim))
    glow.fill((0, 0, 0))
    cx, cy = dim // 2, dim // 2
    ox, oy = ax - cx, ay - cy
    foot_ly = cy + (foot_y - ay)
    head_ly = cy + (head_y - ay)
    ang = math.atan2(ay - p0[1], ax - p0[0])
    perp_x, perp_y = -math.sin(ang), math.cos(ang)

    # -----------------------------------------------------------------------
    # 1. QUANTUM MISSILE (T1) & QUANTUM BLAZE (T2)
    # -----------------------------------------------------------------------
    if family == "bolt":
        if u < 0.60:
            t = u / 0.60
            for strand in (-1, 1):
                pts: list[tuple[int, int]] = []
                for step in range(9, -1, -1):
                    tt = max(0.0, t - step * 0.045)
                    helix = math.sin(tt * 12.5 + strand * 1.57) * (10.0 * sc) * math.sin(tt * math.pi)
                    px = int(round(p0[0] + (ax - p0[0]) * tt + perp_x * helix))
                    py = int(round(p0[1] + (ay - p0[1]) * tt + perp_y * helix))
                    pts.append((px, py))
                if len(pts) >= 2:
                    pygame.draw.lines(surface, c1, False, pts, 3)
                    pygame.draw.lines(surface, c2, False, pts[-5:], 2)
                hx, hy = pts[-1]
                pygame.draw.circle(surface, (245, 250, 255), (hx, hy), max(3, int(4 * sc)))
                _add_glow_disc(glow, hx - ox, hy - oy, 26.0 * sc, c1 if strand < 0 else c2, 0.85)
        else:
            eu = (u - 0.60) / 0.40
            inv = 1.0 - eu
            _add_glow_disc(glow, cx, cy, (28.0 + eu * 48.0) * sc, c1, inv * 1.05 * w_mult)
            _add_glow_disc(glow, cx, cy, (18.0 + eu * 26.0) * sc, c2, inv * 0.95 * w_mult)
            for k in range(12):
                a = k * (math.tau / 12.0) + eu * 0.85
                d1 = (6.0 + eu * 16.0) * sc
                d2 = (20.0 + eu * 46.0) * sc
                p_a = (cx + int(math.cos(a) * d1), cy + int(math.sin(a) * d1))
                p_b = (cx + int(math.cos(a) * d2), cy + int(math.sin(a) * d2))
                pygame.draw.line(ov, (*(c2 if k % 2 == 0 else c1), _clamp8(230 * inv * w_mult)), p_a, p_b, 2)
                pygame.draw.circle(ov, (240, 248, 255, _clamp8(220 * inv * w_mult)), p_b, 2)

    elif family == "fire_lance":
        # Blazing dragonfire bolt streaking from hero -> foe, exploding into painted Diablo flame burst!
        if u < 0.50:
            t = u / 0.50
            for step in range(9, -1, -1):
                tt = max(0.0, t - step * 0.045)
                wobble = math.sin(tt * 16.0 + step) * (3.5 * sc) * (step / 9.0)
                bx = int(round(p0[0] + (ax - p0[0]) * tt + perp_x * wobble))
                by = int(round(p0[1] + (ay - p0[1]) * tt + perp_y * wobble))
                if step >= 5:
                    pygame.draw.circle(ov, (26, 16, 14, _clamp8(95 * (1.0 - step / 10.0))), (bx - ox, by - oy), int((6 + step * 0.7) * sc))
                else:
                    rr = max(3, int(round((10 - step * 1.4) * sc)))
                    pygame.draw.circle(ov, (*(c1 if step >= 2 else c2), _clamp8(225 - step * 24)), (bx - ox, by - oy), rr)
                if step <= 3:
                    _add_glow_disc(glow, bx - ox, by - oy, (24 - step * 4) * sc, (255, 126, 34), 0.72)
        else:
            eu = (u - 0.50) / 0.50
            inv = max(0.0, 1.0 - eu)
            _draw_painted_flame(ov, glow, assets, cx, foot_ly, height=(62.0 + eu * 48.0) * sc, width_mult=1.25, alpha=_clamp8(245 * inv * w_mult), flip_x=(int(u * 14) % 2 == 1), glow_mult=0.95)
            for k in range(14):
                a = k * (math.tau / 14.0) + 0.3
                md = (12.0 + eu * (46.0 + (k % 3) * 14.0)) * sc
                ex = cx + int(math.cos(a) * md)
                ey = cy + int(math.sin(a) * md * 0.72 - eu * 28.0 * sc)
                pygame.draw.circle(ov, (*(c2 if k % 2 == 0 else c1), _clamp8(235 * inv * w_mult)), (ex, ey), 2)

    # -----------------------------------------------------------------------
    # 2. QUANTUM LIGHTNING (T3)
    # -----------------------------------------------------------------------
    elif family == "lightning":
        j_seed = math.floor(u * 26.0) * 1.73
        flash_env = math.sin(u * math.pi) * (0.68 + 0.32 * abs(math.sin(u * 42.0))) * w_mult
        _draw_jagged_bolt(
            surface, glow, (ox, oy), p0, (ax, ay),
            segs=9, jitter=17.0 * sc, seed=j_seed,
            outer_col=c1, core_col=(245, 252, 255), width=4, alpha=_clamp8(245 * flash_env), fork=True,
        )
        _draw_jagged_bolt(
            surface, None, (ox, oy), p0, (ax, head_y),
            segs=7, jitter=22.0 * sc, seed=j_seed + 3.1,
            outer_col=(140, 120, 255), core_col=c2, width=2, alpha=_clamp8(190 * flash_env), fork=False,
        )
        _add_glow_disc(glow, cx, cy, 62.0 * sc, c1, flash_env * 0.92)
        for k in range(5):
            a1 = k * (math.tau / 5.0) + j_seed * 0.6
            a2 = a1 + 1.15
            r_c = (22.0 + (k % 3) * 8.0) * sc
            pa = (cx + int(math.cos(a1) * r_c), cy + int(math.sin(a1) * r_c * 0.9))
            pb = (cx + int(math.cos(a2) * r_c), cy + int(math.sin(a2) * r_c * 0.9))
            _draw_jagged_bolt(ov, None, (0, 0), pa, pb, segs=4, jitter=7.0 * sc, seed=j_seed + k, outer_col=c1, core_col=(250, 255, 255), width=2, alpha=_clamp8(220 * flash_env), fork=False)

    # -----------------------------------------------------------------------
    # 3. FINGER OF DEATH (T4 — PAINTED SCREAMING SOUL-REND!) & DISENTANGLE (T5)
    # -----------------------------------------------------------------------
    elif family == "death_beam":
        env = math.sin(u * math.pi) * w_mult
        soul_spr = _get_vfx_sprite(assets, "death_soul_rend")
        # Torchlight-draining obsidian shroud behind victim
        _add_glow_disc(glow, cx, cy, 58.0 * sc, (78, 222, 92), env * 0.72)
        # Jagged obsidian-and-emerald death ray striking straight into the target's chest
        reach = min(1.0, u / 0.26)
        tip_x = int(round(p0[0] + (ax - p0[0]) * reach))
        tip_y = int(round(p0[1] + (ay - p0[1]) * reach))
        _draw_jagged_bolt(
            surface, glow, (ox, oy), p0, (tip_x, tip_y),
            segs=8, jitter=8.0 * sc, seed=u * 22.0,
            outer_col=(28, 12, 42), core_col=(118, 248, 122), width=5, alpha=_clamp8(245 * env), fork=True,
        )
        # Terrifying painted spectral skull-and-ribcage spirit ripped upward out of the victim!
        if u >= 0.18:
            su = (u - 0.18) / 0.82
            s_env = math.sin(su * math.pi) * w_mult
            soul_y = cy - int(round(12.0 * sc + su * 54.0 * sc))
            soul_x = cx + int(round(math.sin(su * 10.0) * 5.0 * sc))
            if soul_spr is not None:
                _blit_vfx_sprite(
                    ov,
                    soul_spr,
                    soul_x,
                    soul_y,
                    target_h=(82.0 + su * 44.0) * sc,
                    alpha=_clamp8(248 * s_env),
                    tint=(198, 255, 206),
                )
            _add_glow_disc(glow, soul_x, soul_y - int(12 * sc), 42.0 * sc, (105, 242, 122), s_env * 0.78)

    elif family == "disentangle":
        env = math.sin(u * math.pi) * w_mult
        if u < 0.65:
            for bi in range(3):
                pts_b: list[tuple[int, int]] = []
                for si in range(9):
                    t = si / 8.0
                    wave = math.sin(t * 10.0 + u * 24.0 + bi * 2.09) * (13.0 * sc) * math.sin(t * math.pi)
                    pts_b.append((int(round(p0[0] + (ax - p0[0]) * t + perp_x * wave)), int(round(p0[1] + (ay - p0[1]) * t + perp_y * wave))))
                pygame.draw.lines(surface, c1 if bi != 1 else c2, False, pts_b, 3 if bi == 1 else 2)
        _add_glow_disc(glow, cx, cy, 66.0 * sc, c1, env * 0.92)
        _add_glow_disc(glow, cx, cy, 42.0 * sc, c2, env * 0.85)
        for si in range(9):
            sy = cy + int(round((si - 4) * 11.0 * sc))
            shear = math.sin(u * 26.0 + si * 1.9) * (24.0 + u * 22.0) * sc
            sw = int(round((34.0 - abs(si - 4) * 4.0) * sc))
            col_s = c2 if si % 2 == 0 else c1
            pygame.draw.line(ov, (*col_s, _clamp8(220 * env)), (cx - sw + int(shear), sy), (cx + sw + int(shear), sy), 3)
            pygame.draw.line(ov, (240, 252, 255, _clamp8(190 * env)), (cx - sw // 2 + int(shear), sy), (cx + sw // 2 + int(shear), sy), 1)
        for k in range(20):
            ka = k * (math.tau / 20.0) + u * 3.8
            kd = (12.0 + u * (48.0 + (k % 4) * 12.0)) * sc
            pygame.draw.circle(ov, (*(c2 if k % 2 == 0 else c1), _clamp8(230 * env)), (cx + int(math.cos(ka) * kd), cy + int(math.sin(ka) * kd * 0.82)), 3 if k % 3 == 0 else 2)

    # -----------------------------------------------------------------------
    # 4. IMMOLATION (T3), FIREWALL (T4), FIRE STORM (T5) — PAINTED DIABLO FIRE!
    # -----------------------------------------------------------------------
    elif family == "fire_pillar":
        # Winding ring of real painted flame closing inward around enemy into an engulfing furnace vortex!
        env = math.sin(u * math.pi) * w_mult
        ring_r = max(10.0, (48.0 - u * 34.0) * sc)
        # Rear ring flames
        for k in range(6):
            ka = k * (math.tau / 6.0) + u * 5.4
            fx = cx + int(round(math.cos(ka) * ring_r))
            fy = foot_ly + int(round(math.sin(ka) * ring_r * 0.42))
            fh = (48.0 + 48.0 * min(1.0, u * 1.4) + 12.0 * math.sin(u * 16.0 + k)) * sc * env
            _draw_painted_flame(ov, glow, assets, fx, fy, height=fh, width_mult=0.95, alpha=_clamp8(225 * env), flip_x=(k % 2 == 0), glow_mult=0.32)
        # Central roaring inferno column as ring closes
        if u >= 0.22:
            cu = math.sin(((u - 0.22) / 0.78) * math.pi) * w_mult
            _draw_painted_flame(ov, glow, assets, cx, foot_ly + 4, height=132.0 * sc * (0.65 + 0.35 * cu), width_mult=1.22, alpha=_clamp8(248 * cu), flip_x=(int(u * 12) % 2 == 1), glow_mult=0.95)
        for ei in range(14):
            ex = cx + int(round(math.sin(u * 8.0 + ei * 1.7) * 38.0 * sc))
            ey = foot_ly - int(round(((u * 1.3 + ei * 0.09) % 1.0) * 110.0 * sc))
            pygame.draw.circle(ov, (255, 226, 128, _clamp8(230 * env)), (ex, ey), 2)

    elif family == "fire_wall":
        # Wide roaring curtain of 5 layered painted Diablo inferno plumes + flying cinders!
        env = math.sin(u * math.pi) * w_mult
        for k in range(-2, 3):
            fx = cx + int(round(k * 30.0 * sc))
            h_var = 1.0 - abs(k) * 0.12 + 0.14 * math.sin(u * 15.0 + k * 1.6)
            _draw_painted_flame(
                ov, glow, assets, fx, foot_ly + 4,
                height=112.0 * sc * h_var * (0.55 + 0.45 * env),
                width_mult=1.08,
                alpha=_clamp8(242 * env),
                flip_x=((k + int(u * 10)) % 2 == 0),
                glow_mult=0.45,
            )
        for ei in range(18):
            ex = cx + int(round(((ei - 8.5) / 8.5) * 76.0 * sc + math.sin(u * 12.0 + ei) * 8.0))
            ey = foot_ly - int(round(((u * 1.35 + ei * 0.08) % 1.0) * 114.0 * sc))
            pygame.draw.circle(ov, (255, 224, 118, _clamp8(230 * env)), (ex, ey), 2)

    elif family == "fire_storm":
        # Cataclysmic diagonal meteor barrage detonating into painted Diablo inferno explosions!
        env = math.sin(u * math.pi) * w_mult
        for k in range(5):
            ku = u * 1.42 - k * 0.12
            tx = cx + int(round(((k % 3) - 1) * 34.0 * sc + (12 if k >= 3 else -8) * sc))
            ty = foot_ly - int(round((14 if k >= 3 else 0) * sc))
            if 0.0 <= ku <= 0.62:
                ft = ku / 0.62
                mx = tx - int(round((1.0 - ft) * 66.0 * sc))
                my = ty - int(round((1.0 - ft) * 106.0 * sc))
                # Diagonal blazing painted meteor streak
                for st in range(5, -1, -1):
                    stt = max(0.0, ft - st * 0.065)
                    smx = tx - int(round((1.0 - stt) * 66.0 * sc))
                    smy = ty - int(round((1.0 - stt) * 106.0 * sc))
                    if st >= 3:
                        pygame.draw.circle(ov, (26, 16, 14, _clamp8(120 * (1.0 - st / 6.5))), (smx, smy), int((6 + st * 0.8) * sc))
                    else:
                        pygame.draw.circle(ov, (*(c1 if st > 0 else (255, 246, 206)), 235), (smx, smy), int((8 - st * 1.8) * sc))
                _add_glow_disc(glow, mx, my, 28.0 * sc, (255, 118, 28), 0.88 * w_mult)
            elif 0.62 < ku <= 1.20:
                eu = (ku - 0.62) / 0.58
                einv = max(0.0, 1.0 - eu)
                _draw_painted_flame(ov, glow, assets, tx, ty + 4, height=(84.0 + eu * 30.0) * sc, width_mult=1.18, alpha=_clamp8(245 * einv * w_mult), flip_x=(k % 2 == 0), glow_mult=0.68)
        for ei in range(18):
            ea = ei * (math.tau / 18.0) + u * 2.2
            ed = (18.0 + u * 64.0) * sc
            pygame.draw.circle(ov, (255, 210, 96, _clamp8(220 * env)), (cx + int(math.cos(ea) * ed), cy + int(math.sin(ea) * ed * 0.68 - u * 30.0 * sc)), 2)

    # -----------------------------------------------------------------------
    # 5. ICE STORM (T5 — BESPOKE PAINTED CRYSTALLINE BLIZZARD!)
    # -----------------------------------------------------------------------
    elif family == "ice_storm":
        ice_spr = _get_vfx_sprite(assets, "ice_blizzard")
        env = math.sin(u * math.pi) * w_mult
        burst = min(1.0, u / 0.28)
        ease_b = 1.0 - (1.0 - burst) ** 3
        inv_end = 1.0 if u < 0.70 else max(0.0, 1.0 - (u - 0.70) / 0.30)
        _add_glow_disc(glow, cx, cy, 74.0 * sc, (118, 216, 255), env * 0.88)
        if ice_spr is not None:
            _blit_vfx_sprite(
                ov,
                ice_spr,
                cx,
                cy - int(4 * sc),
                target_h=(68.0 + 78.0 * ease_b) * sc,
                alpha=_clamp8(246 * min(1.0, burst * 1.6) * inv_end * w_mult),
                angle=u * 32.0,
            )
        # Orbiting crisp diamond snow/ice-crystal motes
        for k in range(16):
            a = k * (math.tau / 16.0) + u * 5.8
            dist = (24.0 + u * (54.0 + (k % 3) * 12.0)) * sc
            sx = cx + int(math.cos(a) * dist)
            sy = cy + int(math.sin(a) * dist * 0.78)
            pygame.draw.circle(ov, (232, 248, 255, _clamp8(225 * env)), (sx, sy), 3 if k % 3 == 0 else 2)

    # -----------------------------------------------------------------------
    # 6. VORTEX (T3 — PAINTED SAPPHIRE WATER MAELSTROM!) & GRAVITY WELL (T5 — PAINTED SINGULARITY!)
    # -----------------------------------------------------------------------
    elif family == "vortex":
        water_spr = _get_vfx_sprite(assets, "water_vortex")
        env = math.sin(u * math.pi) * w_mult
        rise = min(1.0, u / 0.28)
        ease_r = 1.0 - (1.0 - rise) ** 2
        inv_end = 1.0 if u < 0.72 else max(0.0, 1.0 - (u - 0.72) / 0.28)
        _add_glow_disc(glow, cx, cy, 68.0 * sc, (55, 168, 245), env * 0.85)
        if water_spr is not None:
            th = (64.0 + 82.0 * ease_r) * sc
            wob = math.sin(u * 22.0) * 0.08
            _blit_vfx_sprite(
                ov,
                water_spr,
                cx,
                foot_ly - int(round(th * 0.42)),
                target_h=th,
                alpha=_clamp8(248 * min(1.0, rise * 1.5) * inv_end * w_mult),
                scale_x=1.0 + wob,
                flip_x=(int(u * 10) % 2 == 1),
            )
        # Dynamic translucent sea-spray droplets flying off the spinning vortex
        for di in range(18):
            da = di * (math.tau / 18.0) + u * 5.2
            dd = (20.0 + u * 54.0 + (di % 3) * 8.0) * sc
            pygame.draw.circle(ov, (215, 246, 255, _clamp8(225 * env)), (cx + int(math.cos(da) * dd), cy + int(math.sin(da) * dd * 0.70 - math.sin(u * math.pi) * 24.0 * sc)), 3 if di % 3 == 0 else 2)

    elif family == "gravity":
        # Bespoke painted cosmic black-hole singularity spinning & pulling matter inward!
        void_spr = _get_vfx_sprite(assets, "void_singularity")
        if u < 0.74:
            gu = u / 0.74
            g_env = math.sin(min(1.0, gu * 1.35) * (math.pi * 0.5)) * w_mult
            sz_m = 0.55 + 0.65 * gu
        else:
            cu = (u - 0.74) / 0.26
            g_env = max(0.0, 1.0 - cu) * w_mult
            sz_m = max(0.22, 1.20 * (1.0 - cu * 0.85))
        _add_glow_disc(glow, cx, cy, 74.0 * sc * sz_m, (148, 66, 248), g_env * 0.95)
        if void_spr is not None:
            _blit_vfx_sprite(ov, void_spr, cx, cy, target_h=124.0 * sc * sz_m, alpha=_clamp8(252 * g_env), angle=u * 145.0)
        # Inward-pulled stardust streaks vanishing into the event horizon
        for ki in range(16):
            ku = (u * 2.2 + ki * 0.13) % 1.0
            ka = ki * (math.tau / 16.0) + u * 2.6
            r_out = 86.0 * sc * (1.0 - ku * 0.76)
            r_in = max(12.0 * sc, r_out - 20.0 * sc)
            ka_a = _clamp8(195 * math.sin(ku * math.pi) * g_env)
            if ka_a > 8:
                pa = (cx + int(math.cos(ka) * r_out), cy + int(math.sin(ka) * r_out * 0.80))
                pb = (cx + int(math.cos(ka + 0.18) * r_in), cy + int(math.sin(ka + 0.18) * r_in * 0.80))
                pygame.draw.line(ov, (*(c1 if ki % 2 == 0 else c2), ka_a), pa, pb, 2)

    # -----------------------------------------------------------------------
    # 7. BANISH (T4 — PAINTED VERTICAL DIMENSIONAL RIFT!)
    # -----------------------------------------------------------------------
    elif family == "banish":
        void_spr = _get_vfx_sprite(assets, "void_singularity")
        env = math.sin(u * math.pi) * w_mult
        if u < 0.48:
            _draw_jagged_bolt(surface, glow, (ox, oy), p0, (ax, ay), segs=6, jitter=8.0 * sc, seed=u * 20.0, outer_col=(142, 76, 248), core_col=(205, 245, 255), width=3, alpha=_clamp8(225 * env), fork=False)
        _add_glow_disc(glow, cx, cy, 68.0 * sc, (148, 86, 255), env * 0.95)
        _add_glow_disc(glow, cx, cy, 40.0 * sc, (132, 232, 255), env * 0.85)
        # Stretched vertical dimensional rift using our painted singularity sprite!
        if void_spr is not None:
            tear_w_sc = max(0.28, 0.62 * math.sin(min(1.0, u * 1.15) * math.pi))
            _blit_vfx_sprite(ov, void_spr, cx, cy, target_h=(84.0 + min(1.0, u * 1.5) * 62.0) * sc, alpha=_clamp8(250 * env), scale_x=tear_w_sc, angle=-u * 65.0)
        # Velvety cyan-white dimensional seam flare inside the painted void rift (no hard line stick)
        seam_h = int(round((18.0 + min(1.0, u * 1.5) * 46.0) * sc))
        _add_volumetric_beam(glow, cx, cy - seam_h, cy + seam_h, 18.0 * sc, (185, 242, 255), env * 0.92)

    # -----------------------------------------------------------------------
    # 8. MOON CRUSHER (T6 — PAINTED CRACKED ELDRITCH MOON!)
    # -----------------------------------------------------------------------
    elif family == "moon_crusher":
        moon_spr = _get_vfx_sprite(assets, "moon_crusher")
        if u < 0.56:
            tu = u / 0.56
            sh_rx = int(round((14.0 + tu * 48.0) * sc))
            sh_ry = int(round(sh_rx * 0.44))
            pygame.draw.ellipse(ov, (8, 4, 18, _clamp8(175 * tu)), (cx - sh_rx, foot_ly - sh_ry, sh_rx * 2, sh_ry * 2))
            my = cy - int(round((1.0 - tu * tu) * 112.0 * sc)) - int(10 * sc)
            _add_glow_disc(glow, cx, my, (44.0 + tu * 32.0) * sc, (162, 118, 255), (0.52 + 0.52 * tu) * w_mult)
            if moon_spr is not None:
                _blit_vfx_sprite(ov, moon_spr, cx, my, target_h=(84.0 + tu * 36.0) * sc, alpha=_clamp8(min(255, 85 + tu * 210)), angle=-14.0 + tu * 18.0)
        else:
            eu = (u - 0.56) / 0.44
            inv = max(0.0, 1.0 - eu)
            _add_glow_disc(glow, cx, cy, (52.0 + eu * 80.0) * sc, (175, 132, 255), inv * 1.25 * w_mult)
            _add_glow_disc(glow, cx, cy, (30.0 + eu * 40.0) * sc, (235, 242, 255), inv * 1.05 * w_mult)
            if moon_spr is not None and eu < 0.52:
                m_inv = 1.0 - (eu / 0.52)
                _blit_vfx_sprite(ov, moon_spr, cx, cy - int(6 * sc), target_h=(120.0 + eu * 26.0) * sc, alpha=_clamp8(230 * m_inv * w_mult), angle=4.0 + eu * 12.0)
            for ri in range(2):
                ru = min(1.0, eu * 1.25 - ri * 0.16)
                if ru > 0.0:
                    rx = int(round((22.0 + ru * 94.0) * sc))
                    ry = int(round(rx * 0.46))
                    pygame.draw.ellipse(ov, (*(c1 if ri == 0 else c2), _clamp8(205 * (1.0 - ru) * w_mult)), (cx - rx, foot_ly - ry, rx * 2, ry * 2), 3 if ri == 0 else 2)
            for k in range(18):
                ka = k * (math.tau / 18.0) + 0.15
                kd = (14.0 + eu * (68.0 + (k % 3) * 20.0)) * sc
                kx = cx + int(math.cos(ka) * kd)
                ky = cy + int(math.sin(ka) * kd * 0.65 - math.sin(eu * math.pi) * 26.0 * sc)
                col_k = (225, 224, 245) if k % 3 == 0 else ((155, 118, 232) if k % 3 == 1 else (92, 86, 110))
                pygame.draw.circle(ov, (*col_k, _clamp8(230 * inv * w_mult)), (kx, ky), 4 if k % 4 == 0 else 2)

    # -----------------------------------------------------------------------
    # 9. SKELETAL REMAINS (T6 — PAINTED ERUPTING RIBCAGE & CLAWS!)
    # -----------------------------------------------------------------------
    elif family == "bone_shards":
        bone_spr = _get_vfx_sprite(assets, "skeletal_remains")
        rise = min(1.0, u / 0.30)
        ease_r = 1.0 - (1.0 - rise) ** 3
        inv_end = 1.0 if u < 0.70 else max(0.0, 1.0 - (u - 0.70) / 0.30)
        b_alpha = _clamp8(248 * min(1.0, rise * 1.4) * inv_end * w_mult)
        _add_glow_disc(glow, cx, foot_ly - int(18 * sc), 68.0 * sc * ease_r, (96, 212, 102), inv_end * 0.80 * w_mult)
        if bone_spr is not None and b_alpha > 8:
            th = (56.0 + 78.0 * ease_r) * sc
            _blit_vfx_sprite(ov, bone_spr, cx, foot_ly - int(round(th * 0.34)), target_h=th, alpha=b_alpha)
        for k in range(14):
            ka = -math.pi * 0.15 - (k / 13.0) * (math.pi * 0.70)
            kd = (14.0 + u * (56.0 + (k % 3) * 14.0)) * sc
            bx = cx + int(math.cos(ka) * kd)
            by = foot_ly + int(math.sin(ka) * kd)
            if k % 2 == 0:
                pygame.draw.line(ov, (234, 224, 198, _clamp8(225 * inv_end * w_mult)), (bx, by), (bx + int(math.cos(ka) * 9 * sc), by + int(math.sin(ka) * 9 * sc)), 2)
            else:
                pygame.draw.circle(ov, (124, 232, 118, _clamp8(210 * inv_end * w_mult)), (bx, by), 2)

    # -----------------------------------------------------------------------
    # 10. QUANTUM PETRIFACTION (T4 — CRISP UNOBSTRUCTED PAINTED BASALT SPIKES!)
    # -----------------------------------------------------------------------
    elif family == "petrify":
        stone_spr = _get_vfx_sprite(assets, "petrify_stone")
        rise = min(1.0, u / 0.34)
        ease_r = 1.0 - (1.0 - rise) ** 2
        inv_end = 1.0 if u < 0.72 else max(0.0, 1.0 - (u - 0.72) / 0.28)
        s_alpha = _clamp8(248 * min(1.0, rise * 1.5) * inv_end * w_mult)
        _add_glow_disc(glow, cx, cy, 56.0 * sc, (190, 202, 224), math.sin(u * math.pi) * 0.65 * w_mult)
        if stone_spr is not None and s_alpha > 8:
            th = (48.0 + 78.0 * ease_r) * sc
            _blit_vfx_sprite(ov, stone_spr, cx, foot_ly - int(round(th * 0.32)), target_h=th, alpha=s_alpha)
        # Fine crisp mineral stone-chips & subtle silver calcifying dust flecks (never obscures the basalt art!)
        for k in range(14):
            ka = k * (math.tau / 14.0)
            kd = (22.0 + u * 48.0) * sc
            dx_k = cx + int(math.cos(ka) * kd)
            dy_k = foot_ly - int(round(u * (34.0 + (k % 3) * 12.0) * sc)) + int(math.sin(ka) * 12.0 * sc)
            pygame.draw.circle(ov, (205, 210, 222, _clamp8(185 * inv_end * w_mult)), (dx_k, dy_k), 2)

    # -----------------------------------------------------------------------
    # 11. QUANTUM WEB (T2 — PAINTED GOTHIC WEB SNARE!)
    # -----------------------------------------------------------------------
    elif family == "web":
        web_spr = _get_vfx_sprite(assets, "quantum_web")
        if u < 0.28:
            wt = u / 0.28
            wx = int(round(p0[0] + (ax - p0[0]) * wt))
            wy = int(round(p0[1] + (ay - p0[1]) * wt))
            pygame.draw.line(surface, (215, 224, 244), p0, (wx, wy), 2)
            pygame.draw.line(surface, (165, 145, 235), (p0[0], p0[1] + 2), (wx, wy - 2), 1)
        if u >= 0.16:
            wu = (u - 0.16) / 0.84
            snap = min(1.0, wu / 0.24)
            w_inv = 1.0 if wu < 0.68 else max(0.0, 1.0 - (wu - 0.68) / 0.32)
            w_alpha = _clamp8(238 * snap * w_inv * w_mult)
            _add_glow_disc(glow, cx, cy, 56.0 * sc * snap, (162, 178, 242), w_inv * 0.55 * w_mult)
            if web_spr is not None and w_alpha > 8:
                _blit_vfx_sprite(ov, web_spr, cx, cy, target_h=(38.0 + 78.0 * snap) * sc, alpha=w_alpha, angle=math.sin(wu * 3.0) * 4.0)
            for k in range(10):
                ka = k * (math.tau / 10.0) + 0.3
                kd = (14.0 + (k % 3) * 14.0) * sc * snap
                pygame.draw.circle(ov, (235, 242, 255, _clamp8(220 * w_inv * w_mult)), (cx + int(math.cos(ka) * kd), cy + int(math.sin(ka) * kd * 0.88)), 2)

    # -----------------------------------------------------------------------
    # 12. HOLD MONSTER (T3), SLEEP (T1), CHARM (T2)
    # -----------------------------------------------------------------------
    elif family == "hold":
        env = math.sin(u * math.pi) * w_mult
        clamp = min(1.0, u / 0.34)
        ease_c = 1.0 - (1.0 - clamp) ** 3
        _draw_rune_sigil(ov, glow, assets, cx, foot_ly, diameter=(68.0 + 34.0 * ease_c) * sc, alpha=_clamp8(240 * env), tint=(242, 198, 108), angle=u * 45.0)
        for k in range(4):
            ka = k * (math.pi * 0.5) + math.pi * 0.25
            r_far = (74.0 - 18.0 * ease_c) * sc
            r_near = (44.0 - 28.0 * ease_c) * sc
            p_far = (cx + int(math.cos(ka) * r_far), cy + int(math.sin(ka) * r_far * 0.82))
            p_near = (cx + int(math.cos(ka) * r_near), cy + int(math.sin(ka) * r_near * 0.82))
            pygame.draw.line(ov, (118, 72, 195, _clamp8(220 * env)), p_far, p_near, 5)
            pygame.draw.line(ov, (248, 212, 128, _clamp8(240 * env)), p_far, p_near, 2)
            for lk in (0.25, 0.55, 0.85):
                lx = int(round(p_far[0] + (p_near[0] - p_far[0]) * lk))
                ly = int(round(p_far[1] + (p_near[1] - p_far[1]) * lk))
                pygame.draw.circle(ov, (255, 240, 185, _clamp8(235 * env)), (lx, ly), 3)

    elif family == "sleep":
        env = math.sin(u * math.pi) * w_mult
        _add_glow_disc(glow, cx, cy, 62.0 * sc, (128, 146, 245), env * 0.78)
        for k in range(16):
            phase = (u * 1.15 + k * 0.095) % 1.0
            px = cx + int(math.sin(u * 4.5 + k * 1.6) * (30.0 * sc))
            py = foot_ly - int(round(phase * 88.0 * sc))
            pa = _clamp8(228 * math.sin(phase * math.pi) * env)
            pygame.draw.circle(ov, (175, 192, 255, pa), (px, py), 4 if k % 3 == 0 else 2)
            if k % 3 == 0:
                pygame.draw.circle(ov, (240, 246, 255, pa), (px, py), 2)

    elif family == "charm":
        env = math.sin(u * math.pi) * w_mult
        _add_glow_disc(glow, cx, head_ly, 56.0 * sc, (238, 108, 212), env * 0.85)
        for ri in range(3):
            pts_c: list[tuple[int, int]] = []
            for si in range(14):
                frac = si / 13.0
                ang_c = ri * (math.tau / 3.0) + frac * 5.2 + u * 7.0
                rad_c = (38.0 - frac * 16.0) * sc
                pts_c.append((cx + int(math.cos(ang_c) * rad_c), cy + int(round((14.0 - frac * 54.0) * sc)) + int(math.sin(ang_c) * rad_c * 0.35)))
            pygame.draw.lines(ov, (235, 96, 205, _clamp8(195 * env)), False, pts_c, 3)
            pygame.draw.lines(ov, (255, 210, 248, _clamp8(220 * env)), False, pts_c[-6:], 1)
        for k in range(12):
            ka = k * (math.tau / 12.0) + u * 3.0
            kd = (14.0 + u * 34.0) * sc
            pygame.draw.circle(ov, (255, 195, 245, _clamp8(225 * env)), (cx + int(math.cos(ka) * kd), head_ly + int(math.sin(ka) * kd * 0.7)), 2)

    # -----------------------------------------------------------------------
    # 13. TURN UNDEAD (T1), FEAR (T4), QUANTUM SPOKEN WORD (T6)
    # -----------------------------------------------------------------------
    elif family == "holy_wave":
        env = math.sin(u * math.pi)
        h_lx = cx + (p0[0] - ax)
        h_ly = cy + (p0[1] - ay) + int(16 * sc)
        _draw_rune_sigil(ov, glow, assets, h_lx, h_ly, diameter=(66.0 + u * 44.0) * sc, alpha=_clamp8(238 * env), tint=(255, 224, 132), angle=-u * 35.0)
        for ri in range(2):
            ru = min(1.0, u * 1.25 - ri * 0.18)
            if ru > 0.0:
                rx = int(round((20.0 + ru * 88.0) * sc))
                ry = int(round(rx * 0.50))
                pygame.draw.ellipse(ov, (255, 234, 152, _clamp8(185 * (1.0 - ru))), (h_lx - rx, h_ly - ry, rx * 2, ry * 2), 3 if ri == 0 else 2)
        # Smooth volumetric golden sunlight shaft & radiance searing the undead foe (ZERO vertical jail-bars!)
        _add_volumetric_beam(glow, cx, max(0, cy - int(115 * sc)), foot_ly + 8, 66.0 * sc, (255, 224, 132), env * 0.88 * w_mult)
        _add_glow_disc(glow, cx, cy, 62.0 * sc, (255, 228, 138), env * 0.95 * w_mult)
        for k in range(12):
            kx = cx + int(round(math.sin(k * 2.1 + u * 4.0) * 28.0 * sc))
            ky = foot_ly - int(round(((u * 1.25 + k * 0.09) % 1.0) * 92.0 * sc))
            pygame.draw.circle(ov, (255, 248, 208, _clamp8(225 * env * w_mult)), (kx, ky), 2)

    elif family == "fear_wave":
        fear_spr = _get_vfx_sprite(assets, "fear_dread")
        if viewport is not None and not resisted and 0.08 <= u <= 0.88:
            v_env = math.sin(((u - 0.08) / 0.80) * math.pi)
            vig = pygame.Surface((viewport.width, viewport.height), pygame.SRCALPHA)
            pygame.draw.rect(vig, (92, 8, 16, _clamp8(38 * v_env)), pygame.Rect(0, 0, viewport.width, viewport.height), width=max(18, int(min(viewport.width, viewport.height) * 0.10)))
            surface.blit(vig, viewport.topleft)
        env = math.sin(u * math.pi) * w_mult
        _add_glow_disc(glow, cx, cy - int(10 * sc), 74.0 * sc, (218, 36, 52), env * 0.95)
        for ri in range(2):
            ru = (u * 1.35 - ri * 0.24)
            if 0.0 < ru < 1.0:
                rr = int(round((24.0 + ru * 74.0) * sc))
                pygame.draw.circle(ov, (215, 38, 58, _clamp8(135 * (1.0 - ru) * w_mult)), (cx, cy - int(10 * sc)), rr, 2)
        if fear_spr is not None:
            lunge = min(1.0, u / 0.34)
            ease_l = 1.0 - (1.0 - lunge) ** 3
            f_inv = 1.0 if u < 0.68 else max(0.0, 1.0 - (u - 0.68) / 0.32)
            jit_x = int(round(math.sin(u * 120.0) * 3.0 * sc)) if u >= 0.25 else 0
            _blit_vfx_sprite(ov, fear_spr, cx + jit_x, cy - int(16 * sc), target_h=(58.0 + 78.0 * ease_l) * sc, alpha=_clamp8(250 * min(1.0, lunge * 1.5) * f_inv * w_mult))

    elif family == "spoken_word":
        # Tier 6 Cataclysm: flat isometric golden-violet rune seal + velvety volumetric heaven-shaft (ZERO hard bars!)
        env = math.sin(u * math.pi) * w_mult
        _draw_rune_sigil(ov, glow, assets, cx, foot_ly, diameter=(84.0 + u * 54.0) * sc, alpha=_clamp8(248 * env), tint=(255, 226, 138), angle=u * 55.0)
        top_y = max(0, cy - int(140 * sc))
        _add_volumetric_beam(glow, cx, top_y, foot_ly + 10, 118.0 * sc * (0.55 + 0.45 * env), (185, 118, 255), env * 0.85)
        _add_volumetric_beam(glow, cx, top_y, foot_ly + 8, 72.0 * sc * (0.55 + 0.45 * env), (255, 218, 124), env * 1.05)
        _add_volumetric_beam(glow, cx, top_y, foot_ly + 6, 30.0 * sc * (0.55 + 0.45 * env), (255, 250, 232), env * 1.15)
        _add_glow_disc(glow, cx, foot_ly - int(6 * sc), 78.0 * sc, (255, 220, 128), env * 1.10)
        for ri in range(2):
            ru = min(1.0, u * 1.3 - ri * 0.22)
            if ru > 0.0:
                rx = int(round((24.0 + ru * 96.0) * sc))
                ry = int(round(rx * 0.44))
                pygame.draw.ellipse(ov, (*(c1 if ri == 0 else c2), _clamp8(215 * (1.0 - ru) * w_mult)), (cx - rx, foot_ly - ry, rx * 2, ry * 2), 3 if ri == 0 else 2)
        for k in range(20):
            ka = k * (math.tau / 20.0) + u * 3.4
            kd = (14.0 + (k % 4) * 14.0) * sc
            sx = cx + int(math.cos(ka) * kd)
            sy = foot_ly - int(round(((u * 1.4 + k * 0.08) % 1.0) * 124.0 * sc))
            pygame.draw.circle(ov, (*(c1 if k % 2 == 0 else (255, 250, 232)), _clamp8(230 * env)), (sx, sy), 3 if k % 4 == 0 else 2)

    # -----------------------------------------------------------------------
    # 14. NEGATIVE ENERGY PLAGUE (T6 — POLISHED CHARNEL ECLIPSE)
    # -----------------------------------------------------------------------
    elif family == "plague":
        ty_c = cy - int(8 * sc)
        if u < 0.92:
            if u < 0.36:
                b_env = math.sin((u / 0.36) * (math.pi * 0.5))
                b_scale = 0.35 + 0.65 * b_env
            elif u < 0.64:
                b_env = 1.0
                b_scale = 1.0 + 0.05 * math.sin((u - 0.36) * 26.0)
            else:
                cu = (u - 0.64) / 0.28
                b_env = max(0.0, 1.0 - cu * cu)
                b_scale = max(0.18, 1.0 - cu * 0.82)

            lobes = ((0, 0, 40, 165), (-14, -9, 28, 124), (15, -7, 27, 118), (-10, 12, 26, 112), (12, 11, 25, 108))
            for lx, ly, lrad, la in lobes:
                pygame.draw.circle(ov, (8, 5, 14, _clamp8(la * b_env)), (cx + int(round(lx * sc * b_scale)), ty_c + int(round(ly * sc * b_scale))), max(4, int(round(lrad * sc * b_scale))))
            _add_glow_disc(glow, cx, ty_c, 64.0 * sc * b_scale, (118, 44, 188), b_env * 0.82)

            if u < 0.68:
                for wi in range(7):
                    wu = (u * 1.9 + wi * 0.15) % 1.0
                    wa = wi * (math.tau / 7.0) + 0.35 + u * 0.45
                    r_out = 68.0 * sc * (1.0 - wu * 0.72)
                    r_in = max(8.0, r_out - 18.0 * sc)
                    w_alpha = _clamp8(135 * math.sin(wu * math.pi) * b_env)
                    if w_alpha > 8:
                        pa = (cx + int(math.cos(wa) * r_out), ty_c + int(math.sin(wa) * r_out))
                        pb = (cx + int(math.cos(wa + 0.14) * r_in), ty_c + int(math.sin(wa + 0.14) * r_in))
                        pygame.draw.line(ov, (18, 10, 28, w_alpha), pa, pb, 3)
                        pygame.draw.line(ov, (*c1, int(w_alpha * 0.85)), pa, pb, 1)

        if 0.14 <= u <= 0.82:
            t_env = math.sin(((u - 0.14) / 0.68) * math.pi)
            snap_in = 1.0 if u < 0.62 else max(0.15, 1.0 - ((u - 0.62) / 0.20) * 0.85)
            for ti, ba in enumerate((-2.65, -1.85, -0.95, -0.25, 0.72, 2.15)):
                pts_t: list[tuple[int, int]] = []
                r_start = (52.0 + (ti % 3) * 8.0) * sc * snap_in
                for si in range(7):
                    frac = si / 6.0
                    rad = r_start * (1.0 - frac * 0.78)
                    curl = ba + frac * (0.52 if ti % 2 == 0 else -0.52) + math.sin(frac * 5.2 + u * 11.0 + ti * 1.7) * 0.18
                    pts_t.append((cx + int(round(math.cos(curl) * rad)), ty_c - int(round(frac * 10.0 * sc)) + int(round(math.sin(curl) * rad * 0.85))))
                pygame.draw.lines(ov, (10, 6, 16, _clamp8(220 * t_env)), False, pts_t, 4)
                pygame.draw.lines(ov, (*c1, _clamp8(175 * t_env)), False, pts_t, 2)
                pygame.draw.lines(ov, (*c2, _clamp8(115 * t_env)), False, pts_t[-3:], 1)

            j_tick = int(u * 24.0)
            for pi in range(5):
                pa_a = pi * (math.tau / 5.0) + (j_tick * 0.63 + pi * 1.1)
                p_a = (cx + int(math.cos(pa_a) * 8 * sc * snap_in), head_ly + int(math.sin(pa_a) * 6 * sc * snap_in))
                p_b = (cx + int(math.cos(pa_a + 0.24) * 20 * sc * snap_in), head_ly + int(math.sin(pa_a + 0.24) * 15 * sc * snap_in))
                p_c = (cx + int(math.cos(pa_a - 0.14) * 32 * sc * snap_in), head_ly + int(math.sin(pa_a - 0.14) * 24 * sc * snap_in))
                pygame.draw.lines(ov, (*(c2 if pi % 2 == 0 else (164, 112, 232)), _clamp8(215 * t_env)), False, [p_a, p_b, p_c], 1)

        if u >= 0.64:
            iu = (u - 0.64) / 0.36
            inv_fade = max(0.0, 1.0 - iu)
            _add_glow_disc(glow, cx, ty_c, (28.0 + iu * 48.0) * sc, c1, inv_fade * 0.90)
            ash_pal = ((20, 14, 28), (188, 180, 202), (132, 92, 176), (118, 142, 118))
            for mi in range(18):
                ma = mi * (math.tau / 18.0) + (mi % 3) * 0.21
                md = (8.0 + (mi % 4) * 6.0 + iu * (30.0 + (mi % 3) * 12.0)) * sc
                mx = cx + int(round(math.cos(ma) * md))
                my = ty_c + int(round(math.sin(ma) * md * 0.78 - iu * (18.0 + (mi % 3) * 6.0) * sc))
                pygame.draw.circle(ov, (*ash_pal[mi % 4], _clamp8(215 * inv_fade)), (mx, my), 3 if mi % 4 == 0 else 2)

    # -----------------------------------------------------------------------
    # 15. SELF-BUFFS & HEALING (Medicine, Enhanced Medicine, Purify, Protection, Strength)
    # -----------------------------------------------------------------------
    elif family == "ward_ring":
        env = math.sin(u * math.pi)
        _draw_rune_sigil(ov, glow, assets, cx, foot_ly, diameter=82.0 * sc, alpha=_clamp8(240 * env), tint=(248, 220, 138), angle=u * 40.0)
        _add_glow_disc(glow, cx, cy, 56.0 * sc, (245, 215, 130), env * 0.78)
        hex_r = (34.0 + 4.0 * math.sin(u * math.pi)) * sc
        hex_pts = [(cx + int(math.cos(k * (math.tau / 6.0) + 0.52) * hex_r), cy - int(4 * sc) + int(math.sin(k * (math.tau / 6.0) + 0.52) * hex_r * 1.08)) for k in range(6)]
        pygame.draw.polygon(ov, (255, 232, 150, _clamp8(42 * env)), hex_pts)
        pygame.draw.polygon(ov, (255, 238, 172, _clamp8(225 * env)), hex_pts, 2)
        for pt in hex_pts:
            pygame.draw.circle(ov, (255, 252, 228, _clamp8(240 * env)), pt, 3)

    elif family == "purify":
        env = math.sin(u * math.pi)
        ry = foot_ly - int(round(u * 76.0 * sc))
        _draw_rune_sigil(ov, glow, assets, cx, foot_ly, diameter=70.0 * sc, alpha=_clamp8(210 * env), tint=(130, 245, 248), angle=-u * 50.0)
        _add_glow_disc(glow, cx, ry, 52.0 * sc, (125, 245, 250), env * 0.88)
        for dr, a_r, th in ((34, 215, 3), (26, 235, 2)):
            rx = int(round(dr * sc))
            eh = int(round(rx * 0.34))
            pygame.draw.ellipse(ov, (*(c1 if th == 3 else (238, 255, 255)), _clamp8(a_r * env)), (cx - rx, ry - eh, rx * 2, eh * 2), th)
        for k in range(14):
            ka = k * (math.tau / 14.0) + u * 4.2
            pygame.draw.circle(ov, (232, 255, 255, _clamp8(225 * env)), (cx + int(math.cos(ka) * (24.0 + (k % 3) * 6.0) * sc), ry + int(round((k % 5 - 2) * 8.0 * sc))), 2)

    elif family == "power_aura":
        env = math.sin(u * math.pi)
        _draw_rune_sigil(ov, glow, assets, cx, foot_ly, diameter=78.0 * sc, alpha=_clamp8(236 * env), tint=(255, 138, 64), angle=u * 65.0)
        _draw_painted_flame(ov, glow, assets, cx - int(18 * sc), foot_ly + 2, height=74.0 * sc * env, width_mult=0.72, alpha=_clamp8(210 * env), flip_x=False, glow_mult=0.45)
        _draw_painted_flame(ov, glow, assets, cx + int(18 * sc), foot_ly + 2, height=74.0 * sc * env, width_mult=0.72, alpha=_clamp8(210 * env), flip_x=True, glow_mult=0.45)
        _add_glow_disc(glow, cx, cy, 58.0 * sc, (255, 128, 52), env * 0.85)
        for k in range(10):
            kx = cx + int(round(((k - 4.5) / 4.5) * 32.0 * sc))
            ky = foot_ly - int(round(((u * 1.6 + k * 0.12) % 1.0) * 84.0 * sc))
            pygame.draw.line(ov, (255, 224, 128, _clamp8(215 * env)), (kx, ky), (kx, ky - int(14 * sc)), 2)

    else:
        big = family == "heal_motes_big"
        env = math.sin(u * math.pi)
        _draw_rune_sigil(ov, glow, assets, cx, foot_ly, diameter=(86.0 if big else 68.0) * sc, alpha=_clamp8((238 if big else 205) * env), tint=(115, 245, 158), angle=u * 45.0)
        _add_glow_disc(glow, cx, cy, (68.0 if big else 50.0) * sc, c1, env * (0.95 if big else 0.78))
        strands = 3 if big else 2
        for si in range(strands):
            pts_h: list[tuple[int, int]] = []
            for step in range(12):
                frac = step / 11.0
                ang_h = si * (math.tau / strands) + frac * 4.4 + u * 6.5
                rad_h = (28.0 if big else 22.0) * sc * (1.0 - frac * 0.25)
                pts_h.append((cx + int(math.cos(ang_h) * rad_h), foot_ly - int(round(frac * (84.0 if big else 64.0) * sc))))
            pygame.draw.lines(ov, (*c1, _clamp8(195 * env)), False, pts_h, 3 if big else 2)
            pygame.draw.lines(ov, (*c2, _clamp8(225 * env)), False, pts_h[-6:], 1)
        for k in range(16 if big else 10):
            phase = (u * 1.3 + k * 0.09) % 1.0
            ka = k * (math.tau / (16 if big else 10)) + u * 3.0
            rad_m = (18.0 + (k % 3) * 8.0) * sc
            ma = _clamp8(235 * math.sin(phase * math.pi) * env)
            pygame.draw.circle(ov, (*(c2 if k % 2 == 0 else c1), ma), (cx + int(math.cos(ka) * rad_m), foot_ly - int(round(phase * (86.0 if big else 64.0) * sc))), 3 if (big and k % 3 == 0) else 2)

    # Composite velvety Gaussian additive light bloom first, then crisp painted sprites & details!
    surface.blit(glow, (ox, oy), special_flags=pygame.BLEND_RGB_ADD)
    surface.blit(ov, (ox, oy))
