"""Volumetric Grimdark Wyrd-Rift Town Portal Renderer & VFX helpers.

Shared cleanly between Fieldenberg's standing Town Portal gateway (`town_renderer.py`)
and the multi-phase cinematic Town Portal warp animation (`app.py`) so both share the
exact same hand-painted granite dais, dual counter-rotating painted plasma vortex,
soft-blurred Quantum Wyrd-purple arcane rim flames, crackling Wyrd arcs, smooth
zero-banding radial light blooms, soft-glow embers, and inscribed occult rune circles.
"""

from __future__ import annotations

import math
from typing import Any

import pygame


_VORTEX_CACHE: dict[tuple[int, str], pygame.Surface] = {}
_RADIAL_BURST_CACHE: dict[tuple[tuple[int, int, int], int], pygame.Surface] = {}
_EMBER_SPRITE_CACHE: dict[tuple[tuple[int, int, int], int], pygame.Surface] = {}
_ELLIPSE_MASK_CACHE: dict[tuple[int, int], pygame.Surface] = {}
_POOL_ELLIPSE_CACHE: dict[tuple[tuple[int, int, int], int, int], pygame.Surface] = {}
_RUNE_DAIS_CACHE: dict[tuple[str, int, int, int], pygame.Surface] = {}
_PORTAL_CORE_CACHE: dict[tuple[int, int, int, int, tuple[int, int, int], int, int], pygame.Surface] = {}
_PORTAL_LIP_CACHE: dict[tuple[int, int, int, int, tuple[int, int, int], int, int], pygame.Surface] = {}
_PORTAL_FLAME_CACHE: dict[tuple[str, int, int, int, int, int, int], pygame.Surface] = {}
_PORTAL_VORTEX_FRAME_CACHE: dict[tuple[str, int, int, int, int], pygame.Surface] = {}
_DAIS_SHADOW_CACHE: dict[tuple[int, int], pygame.Surface] = {}
_DAIS_GLOW_CACHE: dict[tuple[str, int, int, int], pygame.Surface] = {}
_ARC_SCRATCH_CACHE: dict[tuple[int, int], pygame.Surface] = {}


def _evict_oldest(cache: dict, max_size: int, keep_size: int) -> None:
    """Softly evict only the oldest entries instead of clearing the whole cache."""
    if len(cache) <= max_size:
        return
    for k_old in list(cache.keys()):
        cache.pop(k_old, None)
        if len(cache) <= keep_size:
            break


def _blur_fast(surf: pygame.Surface, radius: int) -> pygame.Surface:
    """Apply fast C-accelerated box blur when available (pygame-ce 2.5+), graceful fallback otherwise."""
    r = max(1, int(radius))
    if hasattr(pygame.transform, "box_blur"):
        return pygame.transform.box_blur(surf, r)
    if hasattr(pygame.transform, "gaussian_blur"):
        return pygame.transform.gaussian_blur(surf, r)
    return surf


def _make_smooth_radial_surface(
    rgb: tuple[int, int, int],
    base_size: int = 96,
    power: float = 2.05,
    core_boost: float = 0.28,
) -> pygame.Surface:
    """Build a silky-smooth per-pixel radial falloff RGBA surface with zero concentric banding."""
    sz = max(16, int(base_size))
    half = (sz - 1) * 0.5
    inv_half = 1.0 / max(1.0, half)
    r0, g0, b0 = rgb
    buf = bytearray(sz * sz * 4)
    idx = 0
    for y in range(sz):
        dy = (y - half) * inv_half
        dy2 = dy * dy
        for x in range(sz):
            dx = (x - half) * inv_half
            d2 = dx * dx + dy2
            if d2 >= 1.0:
                idx += 4
                continue
            d = math.sqrt(d2)
            # Smooth quintic-like rim feather + power falloff so edge reaches true 0 cleanly
            edge_fade = 1.0 - d
            k = (edge_fade ** power) * (1.0 - d2 * 0.35)
            # Subtle white-hot core highlight near center
            hot = (max(0.0, 1.0 - d * 2.2) ** 2.0) * core_boost
            pr = min(255, int((r0 + (255 - r0) * hot) * k))
            pg = min(255, int((g0 + (255 - g0) * hot) * k))
            pb = min(255, int((b0 + (255 - b0) * hot) * k))
            pa = min(255, int(255.0 * k))
            buf[idx] = pr
            buf[idx + 1] = pg
            buf[idx + 2] = pb
            buf[idx + 3] = pa
            idx += 4
    return pygame.image.frombytes(bytes(buf), (sz, sz), "RGBA")


def _get_radial_burst(rgb: tuple[int, int, int], radius: int) -> pygame.Surface:
    """Return a cached, silky-smooth additive radial light bloom surface (zero onion-ring banding)."""
    r = max(24, int(radius))
    # Quantize radius slightly to maximize cache hits across breathing animation frames
    q_r = ((r + 7) // 8) * 8
    key = (rgb, q_r)
    cached = _RADIAL_BURST_CACHE.get(key)
    if cached is not None:
        return cached
    base_key = (rgb, -1)
    base = _RADIAL_BURST_CACHE.get(base_key)
    if base is None:
        base = _make_smooth_radial_surface(rgb, base_size=96, power=2.15, core_boost=0.35)
        _RADIAL_BURST_CACHE[base_key] = base
    scaled = pygame.transform.smoothscale(base, (q_r * 2, q_r * 2))
    if len(_RADIAL_BURST_CACHE) > 96:
        # Keep base entries, evict oldest scaled sizes
        for k_old in list(_RADIAL_BURST_CACHE.keys()):
            if k_old[1] != -1:
                _RADIAL_BURST_CACHE.pop(k_old, None)
                if len(_RADIAL_BURST_CACHE) <= 64:
                    break
    _RADIAL_BURST_CACHE[key] = scaled
    return scaled


def _get_ember_sprite(rgb: tuple[int, int, int], radius: int) -> pygame.Surface:
    """Return a tiny cached soft-glowing ember sprite (white-hot pinpoint core + feathered tinted halo)."""
    r = max(3, min(14, int(radius)))
    key = (rgb, r)
    cached = _EMBER_SPRITE_CACHE.get(key)
    if cached is not None:
        return cached
    sz = r * 2 + 2
    spr = _make_smooth_radial_surface(rgb, base_size=sz, power=2.35, core_boost=0.78)
    _EMBER_SPRITE_CACHE[key] = spr
    return spr


def draw_soft_ember(
    surface: pygame.Surface,
    x: int,
    y: int,
    rgb: tuple[int, int, int],
    radius: int,
    alpha: int,
) -> None:
    """Blit a soft radial-glow ember mote using additive blending (zero per-frame surface copy)."""
    if alpha <= 6 or radius < 2:
        return
    spr = _get_ember_sprite(rgb, radius)
    a = max(0, min(255, int(alpha)))
    if a < 248:
        spr.set_alpha(a)
        surface.blit(spr, (x - spr.get_width() // 2, y - spr.get_height() // 2), special_flags=pygame.BLEND_RGBA_ADD)
        spr.set_alpha(255)
    else:
        surface.blit(spr, (x - spr.get_width() // 2, y - spr.get_height() // 2), special_flags=pygame.BLEND_RGBA_ADD)


def _get_ellipse_feather_mask(w: int, h: int) -> pygame.Surface:
    """Return a cached feathered elliptical alpha mask (255 inside, smoothly fading to 0 at rim)."""
    # Quantize to 4px buckets to keep cache compact while matching breathing ovals tightly
    qw = max(8, ((int(w) + 3) // 4) * 4)
    qh = max(12, ((int(h) + 3) // 4) * 4)
    key = (qw, qh)
    cached = _ELLIPSE_MASK_CACHE.get(key)
    if cached is not None:
        return cached
    # Bake at modest resolution (64x96) then smoothscale for instant silky feathering
    bw, bh = 64, 96
    hx = (bw - 1) * 0.5
    hy = (bh - 1) * 0.5
    inv_hx = 1.0 / max(1.0, hx)
    inv_hy = 1.0 / max(1.0, hy)
    buf = bytearray(bw * bh * 4)
    idx = 0
    for y in range(bh):
        dy = (y - hy) * inv_hy
        dy2 = dy * dy
        for x in range(bw):
            dx = (x - hx) * inv_hx
            d2 = dx * dx + dy2
            if d2 >= 1.0:
                a = 0
            elif d2 <= 0.62:
                a = 255
            else:
                d = math.sqrt(d2)
                # Smoothly feather outer 21% of radius so the vortex merges seamlessly into the fire rim
                t = max(0.0, min(1.0, (1.0 - d) / (1.0 - 0.7874)))
                a = int(255.0 * (t * t * (3.0 - 2.0 * t)))
            buf[idx] = 255
            buf[idx + 1] = 255
            buf[idx + 2] = 255
            buf[idx + 3] = a
            idx += 4
    base = pygame.image.frombytes(bytes(buf), (bw, bh), "RGBA")
    mask = pygame.transform.smoothscale(base, (qw, qh))
    if len(_ELLIPSE_MASK_CACHE) > 64:
        _ELLIPSE_MASK_CACHE.clear()
    _ELLIPSE_MASK_CACHE[key] = mask
    return mask


def _get_vortex_disc(assets: Any, size: int, palette: str = "wyrd") -> pygame.Surface | None:
    """Load and cache the hand-painted 256x256 swirling Quantum Wyrd-purple plasma vortex disk."""
    sz = max(48, int(size))
    key = (sz, palette)
    cached = _VORTEX_CACHE.get(key)
    if cached is not None:
        return cached
    raw = assets.get_town_sprite("portal_vortex_core", sz, sz)
    if raw is None:
        return None
    disc = raw.copy()
    if palette in ("violet", "crimson_wyrd"):
        # Shift Wyrd-purple plasma toward ominous blood-crimson / ruby-magenta for forced Quantum Portal traps
        tint = pygame.Surface(disc.get_size(), pygame.SRCALPHA)
        tint.fill((255, 112, 152, 255))
        disc.blit(tint, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    elif palette == "return":
        # Deeper astral indigo-violet undertone when re-entering the dungeon
        tint = pygame.Surface(disc.get_size(), pygame.SRCALPHA)
        tint.fill((196, 190, 255, 255))
        disc.blit(tint, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    else:
        # Subtle cool-amethyst balance so the friendly portal reads royal purple rather than pink
        tint = pygame.Surface(disc.get_size(), pygame.SRCALPHA)
        tint.fill((224, 196, 255, 255))
        disc.blit(tint, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    _VORTEX_CACHE[key] = disc
    return disc


def draw_portal_dais(
    surface: pygame.Surface,
    assets: Any,
    cx: int,
    cy: int,
    ts: int,
    time_s: float,
    *,
    active: bool,
    intensity: float = 1.0,
    palette: str = "wyrd",
) -> None:
    """Render Fieldenberg's carved granite rune dais inlaid in the plaza, igniting when a portal is open."""
    dais_w = max(72, int(round(ts * 1.92)))
    dais_h = max(48, int(round(dais_w * (168.0 / 256.0))))

    # Soft recessed stone ground shadow so the carved granite ring sits flush in the cobbles (cached!)
    sh_key = (dais_w, dais_h)
    sh = _DAIS_SHADOW_CACHE.get(sh_key)
    if sh is None:
        sh = pygame.Surface((dais_w + 14, dais_h + 10), pygame.SRCALPHA)
        pygame.draw.ellipse(sh, (5, 5, 9, 138), (2, 3, dais_w + 10, dais_h + 4))
        _evict_oldest(_DAIS_SHADOW_CACHE, 24, 16)
        _DAIS_SHADOW_CACHE[sh_key] = sh
    surface.blit(sh, (cx - sh.get_width() // 2, cy - sh.get_height() // 2 + 2))

    # Hand-painted carved granite rune ring sprite
    dais_spr = assets.get_town_sprite("prop_portal_dais", dais_w, dais_h)
    if dais_spr is not None:
        surface.blit(dais_spr, (cx - dais_spr.get_width() // 2, cy - dais_spr.get_height() // 2))
    else:
        # Fallback carved ring if asset ever absent
        rx_f, ry_f = dais_w // 2, dais_h // 2
        pygame.draw.ellipse(surface, (68, 66, 62), (cx - rx_f, cy - ry_f, dais_w, dais_h))
        pygame.draw.ellipse(surface, (112, 108, 100), (cx - rx_f, cy - ry_f, dais_w, dais_h), 3)

    if not active or intensity <= 0.02:
        return

    # Ignite the carved outer rune band + center pool with breathing Quantum Wyrd-purple luminescence!
    # Cached across a smooth 16-frame cycle so zero per-frame box_blur runs during steady Town exploration.
    if palette in ("violet", "crimson_wyrd"):
        glow_rgb = (224, 68, 168)
        rune_rgb = (255, 182, 228)
    else:
        glow_rgb = (162, 82, 250)
        rune_rgb = (228, 184, 255)

    k = max(0.0, min(1.0, intensity))
    phase_idx = int((time_s * 11.2) % 16)
    glow_key = (palette, dais_w, dais_h, phase_idx)
    glow_s = _DAIS_GLOW_CACHE.get(glow_key)
    if glow_s is None:
        t_q = (phase_idx / 16.0) * (math.tau / 4.4)
        pulse = 0.76 + 0.24 * math.sin(t_q * 4.4)
        gw, gh = dais_w + 26, dais_h + 20
        glow_s = pygame.Surface((gw, gh), pygame.SRCALPHA)
        gcx, gcy = gw // 2, gh // 2

        ring_rx = dais_w * 0.375
        ring_ry = dais_h * 0.365
        pygame.draw.ellipse(
            glow_s,
            (*glow_rgb, int(round(88 * pulse))),
            (int(gcx - ring_rx), int(gcy - ring_ry), int(ring_rx * 2), int(ring_ry * 2)),
            5,
        )
        for ri in range(12):
            ang = ri * (math.tau / 12.0)
            wave = 0.45 + 0.55 * math.sin(t_q * 4.4 - ri * 0.55)
            rx_p = gcx + int(round(math.cos(ang) * ring_rx))
            ry_p = gcy + int(round(math.sin(ang) * ring_ry))
            a_n = max(12, min(255, int(round(190 * pulse * wave))))
            pygame.draw.circle(glow_s, (*rune_rgb, a_n), (rx_p, ry_p), 3)

        in_rx = int(dais_w * 0.24)
        in_ry = int(dais_h * 0.22)
        pygame.draw.ellipse(
            glow_s,
            (*glow_rgb, int(round(112 * pulse))),
            (gcx - in_rx, gcy - in_ry, in_rx * 2, in_ry * 2),
        )
        glow_s = _blur_fast(glow_s, 4)
        _evict_oldest(_DAIS_GLOW_CACHE, 64, 48)
        _DAIS_GLOW_CACHE[glow_key] = glow_s

    gcx, gcy = glow_s.get_width() // 2, glow_s.get_height() // 2
    if k < 0.98:
        glow_s.set_alpha(max(0, min(255, int(round(255 * k)))))
        surface.blit(glow_s, (cx - gcx, cy - gcy), special_flags=pygame.BLEND_RGBA_ADD)
        glow_s.set_alpha(255)
    else:
        surface.blit(glow_s, (cx - gcx, cy - gcy), special_flags=pygame.BLEND_RGBA_ADD)


def draw_ground_rune_circle(
    surface: pygame.Surface,
    cx: int,
    cy: int,
    rx: int,
    ry: int,
    time_s: float,
    intensity: float,
    *,
    palette: str = "wyrd",
) -> None:
    """Render an occult rotating scroll-gold & Wyrd-purple summoning sigil on the floor."""
    if intensity <= 0.02 or rx < 6 or ry < 4:
        return
    if palette in ("violet", "crimson_wyrd"):
        outer_rgb = (232, 86, 182)
        inner_rgb = (255, 198, 232)
        pool_rgb = (186, 42, 134)
    else:
        outer_rgb = (176, 98, 255)
        inner_rgb = (248, 214, 142)  # ancient Scroll of Wyrd Reprieve gold
        pool_rgb = (132, 56, 228)

    k = max(0.0, min(1.0, intensity))

    # 1. Soft elliptical ground illumination pool under the sigil (cached — zero per-frame smoothscale!)
    pool_w = max(16, ((int(round(rx * 2.75)) + 3) // 4) * 4)
    pool_h = max(10, ((int(round(ry * 2.75)) + 3) // 4) * 4)
    pool_key = (pool_rgb, pool_w, pool_h)
    pool = _POOL_ELLIPSE_CACHE.get(pool_key)
    if pool is None:
        pool_rad = max(32, int(round(rx * 1.45)))
        pool_src = _get_radial_burst(pool_rgb, pool_rad)
        pool = pygame.transform.smoothscale(pool_src, (pool_w, pool_h))
        _evict_oldest(_POOL_ELLIPSE_CACHE, 48, 32)
        _POOL_ELLIPSE_CACHE[pool_key] = pool
    pool_a = max(0, min(255, int(round(125 * k))))
    pool.set_alpha(pool_a)
    surface.blit(pool, (cx - pool_w // 2, cy - pool_h // 2), special_flags=pygame.BLEND_RGBA_ADD)
    pool.set_alpha(255)

    # 2-4. Quantized 24-frame cached rune circle + hexagram + orbiting glyphs (exact same optical bloom, 0 box_blur/frame!)
    q_rx = max(12, ((int(rx) + 1) // 2) * 2)
    q_ry = max(8, ((int(ry) + 1) // 2) * 2)
    phase_idx = int((time_s * 12.0) % 24)
    rune_key = (palette, q_rx, q_ry, phase_idx)
    rune_surf = _RUNE_DAIS_CACHE.get(rune_key)
    if rune_surf is None:
        pad = 24
        w, h = q_rx * 2 + pad * 2, q_ry * 2 + pad * 2
        gcx, gcy = w // 2, h // 2
        layer = pygame.Surface((w, h), pygame.SRCALPHA)
        t_q = (phase_idx / 24.0) * (math.tau / 1.15)

        pygame.draw.ellipse(layer, (*outer_rgb, 115), (gcx - q_rx, gcy - q_ry, q_rx * 2, q_ry * 2), 2)
        irx, iry = max(4, int(q_rx * 0.78)), max(3, int(q_ry * 0.78))
        pygame.draw.ellipse(layer, (*inner_rgb, 135), (gcx - irx, gcy - iry, irx * 2, iry * 2), 2)

        hex_spin = -t_q * 0.85
        hrx, hry = q_rx * 0.76, q_ry * 0.76
        for tri in range(2):
            pts_tri: list[tuple[int, int]] = []
            base_a = hex_spin + tri * (math.pi / 3.0)
            for v in range(3):
                a = base_a + v * (math.tau / 3.0)
                pts_tri.append((gcx + int(round(math.cos(a) * hrx)), gcy + int(round(math.sin(a) * hry))))
            pygame.draw.polygon(layer, (*inner_rgb, 88), pts_tri, 1)

        spin = t_q * 1.15
        mid_rx, mid_ry = q_rx * 0.89, q_ry * 0.89
        for i in range(12):
            ang = spin + i * (math.tau / 12.0)
            wave = 0.55 + 0.45 * math.sin(t_q * 5.2 + i * 0.85)
            gx = gcx + math.cos(ang) * mid_rx
            gy = gcy + math.sin(ang) * mid_ry
            tx = -math.sin(ang) * max(2.2, q_rx * 0.055)
            ty = math.cos(ang) * max(1.2, q_ry * 0.055)
            nx = math.cos(ang) * max(2.5, q_rx * 0.075)
            ny = math.sin(ang) * max(1.4, q_ry * 0.075)
            col_g = inner_rgb if i % 2 == 0 else outer_rgb
            ga = max(12, min(255, int(round(185 * wave))))
            p0 = (int(gx - nx), int(gy - ny))
            p1 = (int(gx + nx), int(gy + ny))
            p2 = (int(gx + tx), int(gy + ty))
            pygame.draw.line(layer, (*col_g, ga), p0, p1, 2)
            if i % 3 != 2:
                pygame.draw.line(layer, (*col_g, ga), p1, p2, 1)

        bloom = _blur_fast(layer, 5)
        soft_crisp = _blur_fast(layer, 1)
        rune_surf = bloom
        rune_surf.blit(soft_crisp, (0, 0), special_flags=pygame.BLEND_RGBA_ADD)
        _evict_oldest(_RUNE_DAIS_CACHE, 96, 64)
        _RUNE_DAIS_CACHE[rune_key] = rune_surf

    if k < 0.98:
        rune_surf.set_alpha(max(0, min(255, int(round(255 * k)))))
        surface.blit(rune_surf, (cx - rune_surf.get_width() // 2, cy - rune_surf.get_height() // 2), special_flags=pygame.BLEND_RGBA_ADD)
        rune_surf.set_alpha(255)
    else:
        surface.blit(rune_surf, (cx - rune_surf.get_width() // 2, cy - rune_surf.get_height() // 2), special_flags=pygame.BLEND_RGBA_ADD)


def draw_volumetric_portal_rift(
    surface: pygame.Surface,
    assets: Any,
    cx: int,
    cy: int,
    rx: int,
    ry: int,
    time_s: float,
    *,
    intensity: float = 1.0,
    palette: str = "wyrd",
    hovered: bool = False,
    flame_scale: float = 1.0,
    spin_mult: float = 1.0,
) -> pygame.Rect:
    """Render the layered painterly Quantum Wyrd-Rift gateway (dual painted vortices + blurred violet rim flames + arcs).

    Used identically by both Fieldenberg's standing Town Portal gateway and the full-screen travel animation.
    Returns the interactive hover/click bounding rect around the gateway.
    """
    if intensity <= 0.02 or rx < 2 or ry < 4:
        return pygame.Rect(cx - 4, cy - 4, 8, 8)

    # Quantize rx/ry to 2px buckets so dynamic warp opening/closing achieves high cache hit rates
    rx = max(2, (int(rx) + 1) & ~1)
    ry = max(4, (int(ry) + 1) & ~1)

    k = max(0.0, min(1.0, intensity))
    if palette in ("violet", "crimson_wyrd"):
        # Forced Quantum Portal trap: ominous blood-crimson / ruby-magenta rift
        bloom_rgb = (224, 34, 96)
        flame_outer = (176, 18, 62)
        flame_mid = (255, 86, 138)
        flame_core = (255, 214, 230)
        void_rgb = (32, 4, 16)
        inner_core_rgb = (88, 12, 42)
        spark_gold = (255, 194, 134)
    elif palette == "return":
        # Re-entering dungeon: deep astral indigo-violet
        bloom_rgb = (118, 62, 244)
        flame_outer = (84, 34, 208)
        flame_mid = (164, 114, 255)
        flame_core = (236, 228, 255)
        void_rgb = (14, 8, 36)
        inner_core_rgb = (42, 18, 96)
        spark_gold = (242, 206, 148)
    else:
        # Default Sauengard Quantum Wyrd-Purple Town Portal ("wyrd" & legacy "sapphire")
        bloom_rgb = (134, 52, 242)
        flame_outer = (96, 26, 210)
        flame_mid = (176, 102, 255)
        flame_core = (242, 226, 255)
        void_rgb = (18, 6, 36)
        inner_core_rgb = (52, 16, 106)
        spark_gold = (248, 214, 146)

    # 1. Silky zero-banding atmospheric radial light spill onto the scene behind the rift (zero .copy()!)
    halo_rad = max(44, int(round(max(rx, ry) * 2.15)))
    halo = _get_radial_burst(bloom_rgb, halo_rad)
    halo.set_alpha(int(round(162 * k)))
    surface.blit(
        halo,
        (cx - halo.get_width() // 2, cy - halo.get_height() // 2),
        special_flags=pygame.BLEND_RGBA_ADD,
    )
    halo.set_alpha(255)

    # Local offscreen canvas sized cleanly for licking rim flames & orbiting sparks
    pad_x = max(22, int(round(24 * flame_scale)))
    pad_y = max(26, int(round(30 * flame_scale)))
    cw = rx * 2 + pad_x * 2
    ch = ry * 2 + pad_y * 2
    lcx, lcy = cw // 2, ch // 2

    # 2. Cached blurred plum-indigo abyssal tear (0 box_blur/frame!)
    qk = max(1, min(16, int(round(k * 16))))
    core_br = max(3, int(round(3.0 * flame_scale)))
    core_key = (rx, ry, pad_x, pad_y, void_rgb, qk, core_br)
    core_layer = _PORTAL_CORE_CACHE.get(core_key)
    if core_layer is None:
        core_layer = pygame.Surface((cw, ch), pygame.SRCALPHA)
        kf = qk / 16.0
        pygame.draw.ellipse(
            core_layer,
            (*void_rgb, int(round(234 * kf))),
            (lcx - rx, lcy - ry, rx * 2, ry * 2),
        )
        inner_rx = max(2, int(rx * 0.88))
        inner_ry = max(3, int(ry * 0.88))
        pygame.draw.ellipse(
            core_layer,
            (*inner_core_rgb, int(round(154 * kf))),
            (lcx - inner_rx, lcy - inner_ry, inner_rx * 2, inner_ry * 2),
        )
        core_layer = _blur_fast(core_layer, core_br)
        _evict_oldest(_PORTAL_CORE_CACHE, 64, 48)
        _PORTAL_CORE_CACHE[core_key] = core_layer
    surface.blit(core_layer, (cx - lcx, cy - lcy))

    # 3. Dual counter-rotating hand-painted plasma vortex textures (cached at 6° steps -> 0 rotozoom/smoothscale/frame!)
    disc_sz = 192 if max(rx, ry) >= 64 else 128
    vortex_disc = _get_vortex_disc(assets, disc_sz, palette=palette)
    if vortex_disc is not None:
        half1 = disc_sz // 2
        # Quantize oval size to 4px buckets so breathing frames share cached vortex ovals cleanly
        v_w1 = max(8, ((int(round(rx * 2.38)) + 3) // 4) * 4)
        v_h1 = max(12, ((int(round(ry * 2.34)) + 3) // 4) * 4)
        q_ang1 = (int(round((-(time_s * 54.0 * spin_mult) % 360.0) / 6.0)) * 6) % 360
        vk1 = (palette, disc_sz, q_ang1, v_w1, v_h1)
        ov1 = _PORTAL_VORTEX_FRAME_CACHE.get(vk1)
        if ov1 is None:
            rot1 = pygame.transform.rotozoom(vortex_disc, float(q_ang1), 1.0)
            rcx1, rcy1 = rot1.get_width() // 2, rot1.get_height() // 2
            sub1 = rot1.subsurface(pygame.Rect(rcx1 - half1, rcy1 - half1, disc_sz, disc_sz))
            ov1 = pygame.transform.smoothscale(sub1, (v_w1, v_h1))
            mask1 = _get_ellipse_feather_mask(v_w1, v_h1)
            if mask1.get_size() != (v_w1, v_h1):
                mask1 = pygame.transform.smoothscale(mask1, (v_w1, v_h1))
            ov1.blit(mask1, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            _evict_oldest(_PORTAL_VORTEX_FRAME_CACHE, 220, 160)
            _PORTAL_VORTEX_FRAME_CACHE[vk1] = ov1
        ov1.set_alpha(int(round(240 * k)))
        surface.blit(ov1, (cx - v_w1 // 2, cy - v_h1 // 2), special_flags=pygame.BLEND_RGBA_ADD)
        ov1.set_alpha(255)

        v_w2 = max(8, ((int(round(rx * 1.92)) + 3) // 4) * 4)
        v_h2 = max(12, ((int(round(ry * 1.96)) + 3) // 4) * 4)
        q_ang2 = (int(round(((time_s * 34.0 * spin_mult + 42.0) % 360.0) / 6.0)) * 6) % 360
        vk2 = (palette, disc_sz, q_ang2, v_w2, v_h2)
        ov2 = _PORTAL_VORTEX_FRAME_CACHE.get(vk2)
        if ov2 is None:
            rot2 = pygame.transform.rotozoom(vortex_disc, float(q_ang2), 1.0)
            rcx2, rcy2 = rot2.get_width() // 2, rot2.get_height() // 2
            sub2 = rot2.subsurface(pygame.Rect(rcx2 - half1, rcy2 - half1, disc_sz, disc_sz))
            ov2 = pygame.transform.smoothscale(sub2, (v_w2, v_h2))
            mask2 = _get_ellipse_feather_mask(v_w2, v_h2)
            if mask2.get_size() != (v_w2, v_h2):
                mask2 = pygame.transform.smoothscale(mask2, (v_w2, v_h2))
            ov2.blit(mask2, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            _evict_oldest(_PORTAL_VORTEX_FRAME_CACHE, 220, 160)
            _PORTAL_VORTEX_FRAME_CACHE[vk2] = ov2
        ov2.set_alpha(int(round(178 * k)))
        surface.blit(ov2, (cx - v_w2 // 2, cy - v_h2 // 2), special_flags=pygame.BLEND_RGBA_ADD)
        ov2.set_alpha(255)

    # 4. Cached 24-frame half-res soft-blurred roaring Wyrd-purple rim flames (0 box_blur/frame after warmup!)
    flame_phase = int((time_s * 16.0) % 24)
    flame_key = (palette, rx, ry, pad_x, pad_y, int(round(flame_scale * 10)), flame_phase)
    flame_bloom = _PORTAL_FLAME_CACHE.get(flame_key)
    if flame_bloom is None:
        hw, hh = max(16, cw // 2), max(16, ch // 2)
        hcx, hcy = hw // 2, hh // 2
        hrx, hry = rx * 0.5, ry * 0.5
        flame_half = pygame.Surface((hw, hh), pygame.SRCALPHA)
        num_tongues = 20 if rx >= 32 else 16
        rise_px = max(3.5, 7.25 * flame_scale)
        t_f = (flame_phase / 24.0) * (math.tau / 2.1)
        for fi in range(num_tongues):
            base_ang = fi * (math.tau / num_tongues) + math.sin(t_f * 2.1 + fi) * 0.06
            bx = hcx + math.cos(base_ang) * hrx * 0.96
            by = hcy + math.sin(base_ang) * hry * 0.96
            flick = 0.62 + 0.38 * math.sin(t_f * 10.5 + fi * 1.73)
            plume_h = rise_px * (0.70 + 0.56 * flick)
            sway = math.sin(t_f * 8.4 + fi * 2.1) * (1.6 * flame_scale)
            nx = math.cos(base_ang)
            ny = math.sin(base_ang)
            tx_v, ty_v = -ny, nx
            bw = max(1.6, (2.6 if rx >= 32 else 2.1) * flame_scale)
            p_l = (int(bx - tx_v * bw), int(by - ty_v * bw))
            p_r = (int(bx + tx_v * bw), int(by + ty_v * bw))
            p_tip = (int(bx + nx * (2.2 * flame_scale) + sway), int(by + ny * (1.4 * flame_scale) - plume_h))
            p_mid = (int(bx + nx * (1.1 * flame_scale) + sway * 0.45), int(by - plume_h * 0.50))
            pygame.draw.polygon(flame_half, (*flame_outer, int(round(156 * flick))), [p_l, p_tip, p_r])
            pygame.draw.polygon(flame_half, (*flame_mid, int(round(182 * flick))), [p_l, p_mid, p_r])

        rim_w_h = max(2, int(round(2.2 * flame_scale)))
        pygame.draw.ellipse(
            flame_half,
            (*flame_mid, 188),
            (int(hcx - hrx), int(hcy - hry), int(hrx * 2), int(hry * 2)),
            rim_w_h,
        )
        flame_half_blur = _blur_fast(flame_half, max(2, int(round(2.2 * flame_scale))))
        flame_bloom = pygame.transform.smoothscale(flame_half_blur, (cw, ch))
        _evict_oldest(_PORTAL_FLAME_CACHE, 128, 96)
        _PORTAL_FLAME_CACHE[flame_key] = flame_bloom
    if k < 0.98:
        flame_bloom.set_alpha(max(0, min(255, int(round(255 * k)))))
        surface.blit(flame_bloom, (cx - lcx, cy - lcy), special_flags=pygame.BLEND_RGBA_ADD)
        flame_bloom.set_alpha(255)
    else:
        surface.blit(flame_bloom, (cx - lcx, cy - lcy), special_flags=pygame.BLEND_RGBA_ADD)

    # Cached blurred lavender-white inner fire lip (0 box_blur/frame!)
    lip_br = max(2, int(round(2.2 * flame_scale)))
    lip_key = (rx, ry, pad_x, pad_y, flame_core, qk, lip_br)
    lip_bloom = _PORTAL_LIP_CACHE.get(lip_key)
    if lip_bloom is None:
        lip_layer = pygame.Surface((cw, ch), pygame.SRCALPHA)
        kf = qk / 16.0
        pygame.draw.ellipse(
            lip_layer,
            (*flame_core, int(round(158 * kf))),
            (lcx - rx, lcy - ry, rx * 2, ry * 2),
            max(2, int(round(2.2 * flame_scale))),
        )
        lip_bloom = _blur_fast(lip_layer, lip_br)
        _evict_oldest(_PORTAL_LIP_CACHE, 64, 48)
        _PORTAL_LIP_CACHE[lip_key] = lip_bloom
    surface.blit(lip_bloom, (cx - lcx, cy - lcy), special_flags=pygame.BLEND_RGBA_ADD)

    # 5. Intermittent crackling Wyrd lightning arcs (reuses cached scratch surface — 0 allocs/frame!)
    active_arcs: list[tuple[list[tuple[int, int]], int]] = []
    for ai in range(3):
        arc_phase = (time_s * 3.2 + ai * 1.37) % 1.0
        if arc_phase > 0.56:
            continue
        arc_a = int(round(math.sin((arc_phase / 0.56) * math.pi) * 210 * k))
        if arc_a <= 12:
            continue
        a_start = (math.floor(time_s * 3.2 + ai * 1.37) * 2.39 + ai * 2.1) % math.tau
        arc_pts: list[tuple[int, int]] = []
        for seg in range(7):
            sf = seg / 6.0
            aa = a_start + sf * 0.72
            jit = math.sin(time_s * 38.0 + seg * 4.3 + ai * 7.0) * (3.6 * flame_scale) * math.sin(sf * math.pi)
            ax = lcx + int(round(math.cos(aa) * (rx + jit)))
            ay = lcy + int(round(math.sin(aa) * (ry + jit)))
            arc_pts.append((ax, ay))
        if len(arc_pts) >= 2:
            active_arcs.append((arc_pts, arc_a))

    if active_arcs or hovered:
        arc_key = (cw, ch)
        arc_layer = _ARC_SCRATCH_CACHE.get(arc_key)
        if arc_layer is None:
            arc_layer = pygame.Surface((cw, ch), pygame.SRCALPHA)
            _evict_oldest(_ARC_SCRATCH_CACHE, 32, 24)
            _ARC_SCRATCH_CACHE[arc_key] = arc_layer
        else:
            arc_layer.fill((0, 0, 0, 0))
        for arc_pts, arc_a in active_arcs:
            pygame.draw.lines(arc_layer, (*flame_outer, max(8, arc_a // 5)), False, arc_pts, 7)
            pygame.draw.lines(arc_layer, (*flame_mid, max(12, arc_a // 2)), False, arc_pts, 3)
            pygame.draw.lines(arc_layer, (*flame_core, arc_a), False, arc_pts, 1)
        if hovered:
            hov_a = int(round((155 + 60 * math.sin(time_s * 7.0)) * k))
            pygame.draw.ellipse(
                arc_layer,
                (255, 228, 152, max(12, hov_a // 3)),
                (lcx - rx - 6, lcy - ry - 6, (rx + 6) * 2, (ry + 6) * 2),
                6,
            )
            pygame.draw.ellipse(
                arc_layer,
                (255, 228, 152, hov_a),
                (lcx - rx - 4, lcy - ry - 4, (rx + 4) * 2, (ry + 4) * 2),
                2,
            )
        surface.blit(arc_layer, (cx - lcx, cy - lcy), special_flags=pygame.BLEND_RGBA_ADD)

    # 6. Delicate soft-glowing Wyrd-violet & parchment-gold embers drifting gently upward (zero hard polka dots!)
    ember_cnt = 12 if rx >= 32 else 10
    for ei in range(ember_cnt):
        ep = (time_s * (0.40 + (ei % 4) * 0.08) + ei / float(ember_cnt)) % 1.0
        ea = int(round(math.sin(ep * math.pi) * 220 * k))
        if ea <= 10:
            continue
        ang_e = ei * 1.93 + math.sin(time_s * 1.8 + ei) * 0.35
        ex = cx + int(round(math.cos(ang_e) * rx * (0.62 + 0.44 * math.sin(ep * math.pi))))
        ey = cy + int(round(ry * (0.85 - ep * 1.95)))
        ecol = spark_gold if ei % 3 == 0 else flame_mid
        er = 4 if (ei % 4 == 0) else 3
        draw_soft_ember(surface, ex, ey, ecol, er, ea)

    return pygame.Rect(cx - rx - 10, cy - ry - 12, (rx + 10) * 2, (ry + 10) * 2 + 14)


def draw_radial_threshold_burst(
    surface: pygame.Surface,
    viewport: pygame.Rect,
    cx: int,
    cy: int,
    burst_u: float,
    shock_u: float,
    *,
    palette: str = "wyrd",
) -> None:
    """Render a silky zero-banding doorway-scaled radial light threshold bloom + soft wispy shockwave."""
    if palette in ("violet", "crimson_wyrd"):
        burst_rgb = (242, 74, 134)
        ring_rgb = (255, 148, 186)
        ring_outer = (196, 28, 86)
    else:
        burst_rgb = (182, 114, 255)
        ring_rgb = (218, 174, 255)
        ring_outer = (128, 52, 232)

    # 1. Silky-smooth radial light flash centered on the doorway (zero .copy(), crisp doorway proportion!)
    if burst_u > 0.01:
        rad = max(64, min(176, int(round(82 + 86 * burst_u))))
        burst = _get_radial_burst(burst_rgb, rad)
        burst.set_alpha(max(0, min(255, int(round(164 * (burst_u ** 1.35))))))
        surface.blit(
            burst,
            (cx - burst.get_width() // 2, cy - burst.get_height() // 2),
            special_flags=pygame.BLEND_RGBA_ADD,
        )
        burst.set_alpha(255)

    # 2. Soft feathered dimensional shockwave ripple proportional to doorway height (never screen-blinding)
    if 0.0 < shock_u < 1.0:
        srx = max(14, int(round(20 + (shock_u ** 0.82) * 88)))
        sry = max(12, int(round(16 + (shock_u ** 0.82) * 78)))
        fade = (1.0 - shock_u) ** 1.55
        sa = max(0, min(255, int(round(fade * 155))))
        if sa > 6:
            pad = 16
            sw = srx * 2 + pad * 2
            sh = sry * 2 + pad * 2
            # Render at half-res then smoothscale up for natural optical diffusion at 4x higher speed!
            hw, hh = max(16, sw // 2), max(16, sh // 2)
            hrx, hry = max(6, srx // 2), max(5, sry // 2)
            ring_h = pygame.Surface((hw, hh), pygame.SRCALPHA)
            rcx, rcy = hw // 2, hh // 2
            pygame.draw.ellipse(
                ring_h,
                (*ring_outer, int(sa * 0.65)),
                (rcx - hrx - 1, rcy - hry - 1, (hrx + 1) * 2, (hry + 1) * 2),
                max(2, int(round(4 * (1.0 - shock_u * 0.45)))),
            )
            pygame.draw.ellipse(
                ring_h,
                (*ring_rgb, sa),
                (rcx - hrx, rcy - hry, hrx * 2, hry * 2),
                max(1, int(round(2.4 * (1.0 - shock_u * 0.55)))),
            )
            ring_h = _blur_fast(ring_h, max(2, int(round(2 + shock_u * 2))))
            ring_s = pygame.transform.smoothscale(ring_h, (sw, sh))
            surface.blit(ring_s, (cx - sw // 2, cy - sh // 2), special_flags=pygame.BLEND_RGBA_ADD)
