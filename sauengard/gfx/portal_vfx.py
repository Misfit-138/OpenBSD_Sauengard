"""Volumetric Diablo-1 / Grimdark Wyrd-Rift Town Portal Renderer & VFX helpers.

Shared cleanly between Fieldenberg's standing Town Portal gateway (`town_renderer.py`)
and the multi-phase cinematic Town Portal warp animation (`app.py`) so both share the
exact same hand-painted granite dais, dual counter-rotating painted plasma vortex,
soft-blurred sapphire arcane rim flames, crackling Wyrd arcs, smooth zero-banding
radial light blooms, soft-glow embers, and inscribed occult rune circles.
"""

from __future__ import annotations

import math
from typing import Any

import pygame


_VORTEX_CACHE: dict[tuple[int, str], pygame.Surface] = {}
_RADIAL_BURST_CACHE: dict[tuple[tuple[int, int, int], int], pygame.Surface] = {}
_EMBER_SPRITE_CACHE: dict[tuple[tuple[int, int, int], int], pygame.Surface] = {}
_ELLIPSE_MASK_CACHE: dict[tuple[int, int], pygame.Surface] = {}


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
    """Blit a soft radial-glow ember mote using additive blending (never looks like a hard polka dot)."""
    if alpha <= 6 or radius < 2:
        return
    spr = _get_ember_sprite(rgb, radius)
    if alpha < 248:
        spr = spr.copy()
        spr.set_alpha(max(0, min(255, int(alpha))))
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


def _get_vortex_disc(assets: Any, size: int, palette: str = "sapphire") -> pygame.Surface | None:
    """Load and cache the hand-painted 256x256 swirling plasma vortex disk, tinted cleanly by palette."""
    sz = max(48, int(size))
    key = (sz, palette)
    cached = _VORTEX_CACHE.get(key)
    if cached is not None:
        return cached
    raw = assets.get_town_sprite("portal_vortex_core", sz, sz)
    if raw is None:
        return None
    disc = raw.copy()
    if palette == "violet":
        # Shift sapphire plasma smoothly toward royal Wyrd-violet for forced Quantum Portals
        tint = pygame.Surface(disc.get_size(), pygame.SRCALPHA)
        tint.fill((214, 152, 255, 255))
        disc.blit(tint, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    elif palette == "return":
        # Subtle cool silver-azure undertone when re-entering the deep dungeon
        tint = pygame.Surface(disc.get_size(), pygame.SRCALPHA)
        tint.fill((218, 224, 255, 255))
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
    palette: str = "sapphire",
) -> None:
    """Render Fieldenberg's carved granite rune dais inlaid in the plaza, igniting when a portal is open."""
    dais_w = max(72, int(round(ts * 1.92)))
    dais_h = max(48, int(round(dais_w * (168.0 / 256.0))))

    # Soft recessed stone ground shadow so the carved granite ring sits flush in the cobbles
    sh = pygame.Surface((dais_w + 14, dais_h + 10), pygame.SRCALPHA)
    pygame.draw.ellipse(sh, (5, 5, 9, 138), (2, 3, dais_w + 10, dais_h + 4))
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

    # Ignite the carved outer rune band + center pool with breathing sapphire/violet Wyrd luminescence!
    if palette == "violet":
        glow_rgb = (168, 96, 255)
        rune_rgb = (224, 178, 255)
    else:
        glow_rgb = (68, 186, 255)
        rune_rgb = (176, 240, 255)

    pulse = (0.76 + 0.24 * math.sin(time_s * 3.8)) * max(0.0, min(1.0, intensity))
    gw, gh = dais_w + 26, dais_h + 20
    glow_s = pygame.Surface((gw, gh), pygame.SRCALPHA)
    gcx, gcy = gw // 2, gh // 2

    # Illuminated outer carved rune track (12 individual pulsing arcane rune nodes around the stone ring)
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
        wave = 0.45 + 0.55 * math.sin(time_s * 4.4 - ri * 0.55)
        rx_p = gcx + int(round(math.cos(ang) * ring_rx))
        ry_p = gcy + int(round(math.sin(ang) * ring_ry))
        a_n = max(12, min(255, int(round(190 * pulse * wave))))
        pygame.draw.circle(glow_s, (*rune_rgb, a_n), (rx_p, ry_p), 3)

    # Shimmering sapphire bounce-reflection on the inner stone medallion directly beneath the floating portal
    in_rx = int(dais_w * 0.24)
    in_ry = int(dais_h * 0.22)
    pygame.draw.ellipse(
        glow_s,
        (*glow_rgb, int(round(112 * pulse))),
        (gcx - in_rx, gcy - in_ry, in_rx * 2, in_ry * 2),
    )
    glow_s = _blur_fast(glow_s, 4)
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
    palette: str = "sapphire",
) -> None:
    """Render an occult rotating Diablo-1 scroll-gold & sapphire Wyrd summoning sigil on the floor."""
    if intensity <= 0.02 or rx < 6 or ry < 4:
        return
    if palette == "violet":
        outer_rgb = (182, 118, 255)
        inner_rgb = (242, 206, 255)
        pool_rgb = (138, 66, 224)
    else:
        outer_rgb = (78, 194, 255)
        inner_rgb = (248, 214, 134)  # ancient Scroll of Wyrd Reprieve gold
        pool_rgb = (44, 148, 238)

    k = max(0.0, min(1.0, intensity))

    # 1. Soft elliptical ground illumination pool under the sigil
    pool_rad = max(32, int(round(rx * 1.45)))
    pool_src = _get_radial_burst(pool_rgb, pool_rad)
    pool_w = max(16, int(round(rx * 2.75)))
    pool_h = max(10, int(round(ry * 2.75)))
    pool = pygame.transform.smoothscale(pool_src, (pool_w, pool_h))
    pool.set_alpha(max(0, min(255, int(round(125 * k)))))
    surface.blit(pool, (cx - pool_w // 2, cy - pool_h // 2), special_flags=pygame.BLEND_RGBA_ADD)

    pad = 24
    w, h = rx * 2 + pad * 2, ry * 2 + pad * 2
    gcx, gcy = w // 2, h // 2
    layer = pygame.Surface((w, h), pygame.SRCALPHA)

    # 2. Concentric double rune tracks (outer sapphire + inner scroll-gold)
    pygame.draw.ellipse(layer, (*outer_rgb, int(115 * k)), (gcx - rx, gcy - ry, rx * 2, ry * 2), 2)
    irx, iry = max(4, int(rx * 0.78)), max(3, int(ry * 0.78))
    pygame.draw.ellipse(layer, (*inner_rgb, int(135 * k)), (gcx - irx, gcy - iry, irx * 2, iry * 2), 2)

    # 3. Counter-rotating inscribed occult hexagram (two interlocked gold triangles in isometric perspective)
    hex_spin = -time_s * 0.85
    hrx, hry = rx * 0.76, ry * 0.76
    for tri in range(2):
        pts_tri: list[tuple[int, int]] = []
        base_a = hex_spin + tri * (math.pi / 3.0)
        for v in range(3):
            a = base_a + v * (math.tau / 3.0)
            pts_tri.append((gcx + int(round(math.cos(a) * hrx)), gcy + int(round(math.sin(a) * hry))))
        pygame.draw.polygon(layer, (*inner_rgb, int(88 * k)), pts_tri, 1)

    # 4. 12 orbiting carved angular rune glyphs nestled inside the outer track (never bicycle spokes!)
    spin = time_s * 1.15
    mid_rx, mid_ry = rx * 0.89, ry * 0.89
    for i in range(12):
        ang = spin + i * (math.tau / 12.0)
        wave = 0.55 + 0.45 * math.sin(time_s * 5.2 + i * 0.85)
        gx = gcx + math.cos(ang) * mid_rx
        gy = gcy + math.sin(ang) * mid_ry
        # Tangent & radial mini-vectors to sketch tiny angular Elder-style rune strokes
        tx = -math.sin(ang) * max(2.2, rx * 0.055)
        ty = math.cos(ang) * max(1.2, ry * 0.055)
        nx = math.cos(ang) * max(2.5, rx * 0.075)
        ny = math.sin(ang) * max(1.4, ry * 0.075)
        col_g = inner_rgb if i % 2 == 0 else outer_rgb
        ga = max(12, min(255, int(round(185 * k * wave))))
        p0 = (int(gx - nx), int(gy - ny))
        p1 = (int(gx + nx), int(gy + ny))
        p2 = (int(gx + tx), int(gy + ty))
        pygame.draw.line(layer, (*col_g, ga), p0, p1, 2)
        if i % 3 != 2:
            pygame.draw.line(layer, (*col_g, ga), p1, p2, 1)

    # Soft wide optical bloom + subtler crisp inscription pass
    bloom = _blur_fast(layer, 5)
    surface.blit(bloom, (cx - gcx, cy - gcy), special_flags=pygame.BLEND_RGBA_ADD)
    soft_crisp = _blur_fast(layer, 1)
    surface.blit(soft_crisp, (cx - gcx, cy - gcy), special_flags=pygame.BLEND_RGBA_ADD)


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
    palette: str = "sapphire",
    hovered: bool = False,
    flame_scale: float = 1.0,
    spin_mult: float = 1.0,
) -> pygame.Rect:
    """Render the layered Diablo-1 painterly Wyrd-Rift gateway (dual painted vortices + blurred blue-fire rim + arcs).

    Used identically by both Fieldenberg's standing Town Portal gateway and the full-screen travel animation.
    Returns the interactive hover/click bounding rect around the gateway.
    """
    if intensity <= 0.02 or rx < 2 or ry < 4:
        return pygame.Rect(cx - 4, cy - 4, 8, 8)

    k = max(0.0, min(1.0, intensity))
    if palette == "violet":
        bloom_rgb = (138, 66, 238)
        flame_outer = (118, 52, 224)
        flame_mid = (188, 128, 255)
        flame_core = (242, 224, 255)
        void_rgb = (14, 6, 30)
        spark_gold = (252, 214, 142)
    elif palette == "return":
        bloom_rgb = (62, 138, 248)
        flame_outer = (44, 104, 232)
        flame_mid = (138, 212, 255)
        flame_core = (238, 248, 255)
        void_rgb = (6, 12, 34)
        spark_gold = (246, 214, 138)
    else:
        bloom_rgb = (48, 168, 255)
        flame_outer = (24, 108, 232)
        flame_mid = (108, 214, 255)
        flame_core = (232, 250, 255)
        void_rgb = (5, 13, 32)
        spark_gold = (255, 222, 136)

    # 1. Silky zero-banding atmospheric radial light spill onto the scene behind the rift
    halo_rad = max(48, int(round(max(rx, ry) * 2.25)))
    halo = _get_radial_burst(bloom_rgb, halo_rad)
    halo_copy = halo.copy()
    halo_copy.set_alpha(int(round(168 * k)))
    surface.blit(
        halo_copy,
        (cx - halo_copy.get_width() // 2, cy - halo_copy.get_height() // 2),
        special_flags=pygame.BLEND_RGBA_ADD,
    )

    # Local offscreen canvas sized generously for licking rim flames & orbiting sparks
    pad_x = max(26, int(round(28 * flame_scale)))
    pad_y = max(32, int(round(38 * flame_scale)))
    cw = rx * 2 + pad_x * 2
    ch = ry * 2 + pad_y * 2
    lcx, lcy = cw // 2, ch // 2

    # 2. Deep midnight-indigo abyssal tear with subtly drifting interior stardust/embers
    core_layer = pygame.Surface((cw, ch), pygame.SRCALPHA)
    pygame.draw.ellipse(
        core_layer,
        (*void_rgb, int(round(234 * k))),
        (lcx - rx, lcy - ry, rx * 2, ry * 2),
    )
    # Rich sapphire inner depth gradient so the dimensional window looks bottomless
    inner_rx = max(2, int(rx * 0.88))
    inner_ry = max(3, int(ry * 0.88))
    pygame.draw.ellipse(
        core_layer,
        (void_rgb[0] + 10, void_rgb[1] + 28, min(255, void_rgb[2] + 68), int(round(148 * k))),
        (lcx - inner_rx, lcy - inner_ry, inner_rx * 2, inner_ry * 2),
    )
    core_layer = _blur_fast(core_layer, max(3, int(round(3.0 * flame_scale))))
    surface.blit(core_layer, (cx - lcx, cy - lcy))

    # 3. Dual counter-rotating hand-painted plasma vortex textures feathered smoothly to the oval rift!
    disc_sz = 192 if max(rx, ry) >= 64 else 128
    vortex_disc = _get_vortex_disc(assets, disc_sz, palette=palette)
    if vortex_disc is not None:
        # Fill slightly beyond oval bounds and multiply by feathered elliptical mask so ZERO dark rim gap appears!
        v_w1 = max(6, int(round(rx * 2.38)))
        v_h1 = max(10, int(round(ry * 2.34)))
        ang1 = -(time_s * 54.0 * spin_mult) % 360.0
        rot1 = pygame.transform.rotozoom(vortex_disc, ang1, 1.0)
        rcx1, rcy1 = rot1.get_width() // 2, rot1.get_height() // 2
        half1 = disc_sz // 2
        sub1 = rot1.subsurface(pygame.Rect(rcx1 - half1, rcy1 - half1, disc_sz, disc_sz))
        ov1 = pygame.transform.smoothscale(sub1, (v_w1, v_h1))

        # Apply feathered elliptical mask matching the rift opening so swirled nebula fills edge-to-edge cleanly
        mask1 = _get_ellipse_feather_mask(v_w1, v_h1)
        if mask1.get_size() != (v_w1, v_h1):
            mask1 = pygame.transform.smoothscale(mask1, (v_w1, v_h1))
        ov1.blit(mask1, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        ov1.set_alpha(int(round(240 * k)))
        surface.blit(ov1, (cx - v_w1 // 2, cy - v_h1 // 2), special_flags=pygame.BLEND_RGBA_ADD)

        # Second counter-rotating plasma layer for churning three-dimensional turbulence
        v_w2 = max(4, int(round(rx * 1.92)))
        v_h2 = max(8, int(round(ry * 1.96)))
        ang2 = (time_s * 34.0 * spin_mult + 42.0) % 360.0
        rot2 = pygame.transform.rotozoom(vortex_disc, ang2, 1.0)
        rcx2, rcy2 = rot2.get_width() // 2, rot2.get_height() // 2
        sub2 = rot2.subsurface(pygame.Rect(rcx2 - half1, rcy2 - half1, disc_sz, disc_sz))
        ov2 = pygame.transform.smoothscale(sub2, (v_w2, v_h2))
        mask2 = _get_ellipse_feather_mask(v_w2, v_h2)
        if mask2.get_size() != (v_w2, v_h2):
            mask2 = pygame.transform.smoothscale(mask2, (v_w2, v_h2))
        ov2.blit(mask2, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        ov2.set_alpha(int(round(178 * k)))
        surface.blit(ov2, (cx - v_w2 // 2, cy - v_h2 // 2), special_flags=pygame.BLEND_RGBA_ADD)

    # 4. Soft-blurred roaring Diablo-1 blue-fire rim flames licking upward around the rift edge
    flame_layer = pygame.Surface((cw, ch), pygame.SRCALPHA)
    num_tongues = 26 if rx >= 36 else 18
    rise_px = max(8.0, 16.5 * flame_scale)
    for fi in range(num_tongues):
        base_ang = fi * (math.tau / num_tongues) + math.sin(time_s * 2.1 + fi) * 0.06
        bx = lcx + math.cos(base_ang) * rx * 0.96
        by = lcy + math.sin(base_ang) * ry * 0.96
        flick = 0.62 + 0.38 * math.sin(time_s * 11.5 + fi * 1.73)
        plume_h = rise_px * (0.70 + 0.56 * flick)
        sway = math.sin(time_s * 8.4 + fi * 2.1) * (3.4 * flame_scale)
        nx = math.cos(base_ang)
        ny = math.sin(base_ang)
        tx_v, ty_v = -ny, nx
        bw = max(3.2, (6.0 if rx >= 36 else 4.4) * flame_scale)
        p_l = (int(bx - tx_v * bw), int(by - ty_v * bw))
        p_r = (int(bx + tx_v * bw), int(by + ty_v * bw))
        p_tip = (int(bx + nx * (4.8 * flame_scale) + sway), int(by + ny * (3.0 * flame_scale) - plume_h))
        p_mid = (int(bx + nx * (2.4 * flame_scale) + sway * 0.45), int(by - plume_h * 0.50))
        pygame.draw.polygon(flame_layer, (*flame_outer, int(round(150 * k * flick))), [p_l, p_tip, p_r])
        pygame.draw.polygon(flame_layer, (*flame_mid, int(round(178 * k * flick))), [p_l, p_mid, p_r])

    # Luminous breathing elliptical rim ring (soft-blurred — NO hard 1px vector outline!)
    rim_w = max(3, int(round(4.5 * flame_scale)))
    pygame.draw.ellipse(
        flame_layer,
        (*flame_mid, int(round(185 * k))),
        (lcx - rx, lcy - ry, rx * 2, ry * 2),
        rim_w,
    )
    # Soft white-hot inner fire lip (blurred gently so it glows organically instead of looking drawn in MS Paint)
    lip_layer = pygame.Surface((cw, ch), pygame.SRCALPHA)
    pygame.draw.ellipse(
        lip_layer,
        (*flame_core, int(round(155 * k))),
        (lcx - rx, lcy - ry, rx * 2, ry * 2),
        max(2, int(round(2.5 * flame_scale))),
    )
    flame_bloom = _blur_fast(flame_layer, max(4, int(round(5.0 * flame_scale))))
    lip_bloom = _blur_fast(lip_layer, max(2, int(round(2.5 * flame_scale))))
    surface.blit(flame_bloom, (cx - lcx, cy - lcy), special_flags=pygame.BLEND_RGBA_ADD)
    surface.blit(lip_bloom, (cx - lcx, cy - lcy), special_flags=pygame.BLEND_RGBA_ADD)

    # 5. Intermittent crackling Wyrd lightning arcs dancing along the fiery rim (softly bloomed)
    arc_layer = pygame.Surface((cw, ch), pygame.SRCALPHA)
    for ai in range(3):
        arc_phase = (time_s * 3.2 + ai * 1.37) % 1.0
        if arc_phase > 0.56:
            continue
        arc_a = int(round(math.sin((arc_phase / 0.56) * math.pi) * 210 * k))
        a_start = (math.floor(time_s * 3.2 + ai * 1.37) * 2.39 + ai * 2.1) % math.tau
        arc_pts: list[tuple[int, int]] = []
        for seg in range(7):
            sf = seg / 6.0
            aa = a_start + sf * 0.72
            jit = math.sin(time_s * 38.0 + seg * 4.3 + ai * 7.0) * (4.0 * flame_scale) * math.sin(sf * math.pi)
            ax = lcx + int(round(math.cos(aa) * (rx + jit)))
            ay = lcy + int(round(math.sin(aa) * (ry + jit)))
            arc_pts.append((ax, ay))
        if len(arc_pts) >= 2 and arc_a > 12:
            pygame.draw.lines(arc_layer, (*flame_mid, arc_a // 2), False, arc_pts, 3)
            pygame.draw.lines(arc_layer, (*flame_core, arc_a), False, arc_pts, 1)

    # Refined golden-cyan hover halo when the player points at the standing portal in town
    if hovered:
        hov_a = int(round((155 + 60 * math.sin(time_s * 7.0)) * k))
        pygame.draw.ellipse(
            arc_layer,
            (255, 228, 152, hov_a),
            (lcx - rx - 4, lcy - ry - 4, (rx + 4) * 2, (ry + 4) * 2),
            3,
        )

    arc_bloom = _blur_fast(arc_layer, 2)
    surface.blit(arc_bloom, (cx - lcx, cy - lcy), special_flags=pygame.BLEND_RGBA_ADD)
    surface.blit(arc_layer, (cx - lcx, cy - lcy), special_flags=pygame.BLEND_RGBA_ADD)

    # 6. Delicate soft-glowing sapphire & parchment-gold embers drifting gently upward (zero hard polka dots!)
    ember_cnt = 14 if rx >= 36 else 10
    for ei in range(ember_cnt):
        ep = (time_s * (0.40 + (ei % 4) * 0.08) + ei / float(ember_cnt)) % 1.0
        ea = int(round(math.sin(ep * math.pi) * 225 * k))
        if ea <= 10:
            continue
        ang_e = ei * 1.93 + math.sin(time_s * 1.8 + ei) * 0.35
        ex = cx + int(round(math.cos(ang_e) * rx * (0.62 + 0.44 * math.sin(ep * math.pi))))
        ey = cy + int(round(ry * (0.85 - ep * 1.98)))
        ecol = spark_gold if ei % 3 == 0 else flame_mid
        er = (5 if rx >= 54 else 4) if (ei % 4 == 0) else 3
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
    palette: str = "sapphire",
) -> None:
    """Render a silky zero-banding radial light threshold bloom + soft wispy expanding shockwave."""
    if palette == "violet":
        burst_rgb = (206, 152, 255)
        ring_rgb = (212, 168, 255)
        ring_outer = (146, 86, 238)
    else:
        burst_rgb = (148, 222, 255)
        ring_rgb = (188, 240, 255)
        ring_outer = (76, 178, 255)

    # 1. Silky-smooth radial light flash centered on the portal (zero concentric banding!)
    if burst_u > 0.01:
        rad = max(96, int(round(max(viewport.width, viewport.height) * (0.42 + 0.48 * burst_u))))
        burst = _get_radial_burst(burst_rgb, min(rad, 440))
        if rad > 440:
            burst = pygame.transform.smoothscale(burst, (rad * 2, rad * 2))
        else:
            burst = burst.copy()
        burst.set_alpha(max(0, min(255, int(round(230 * (burst_u ** 1.3))))))
        surface.blit(
            burst,
            (cx - burst.get_width() // 2, cy - burst.get_height() // 2),
            special_flags=pygame.BLEND_RGBA_ADD,
        )

    # 2. Soft feathered multi-layered dimensional shockwave ripple (never a hard crisp 2px ellipse!)
    if 0.0 < shock_u < 1.0:
        srx = max(16, int(round(26 + (shock_u ** 0.82) * 245)))
        sry = max(12, int(round(18 + (shock_u ** 0.82) * 195)))
        fade = (1.0 - shock_u) ** 1.55
        sa = max(0, min(255, int(round(fade * 175))))
        if sa > 6:
            pad = 24
            sw = srx * 2 + pad * 2
            sh = sry * 2 + pad * 2
            ring_s = pygame.Surface((sw, sh), pygame.SRCALPHA)
            rcx, rcy = sw // 2, sh // 2
            # Outer soft sapphire wake + brighter inner ripple core
            pygame.draw.ellipse(
                ring_s,
                (*ring_outer, int(sa * 0.65)),
                (rcx - srx - 3, rcy - sry - 3, (srx + 3) * 2, (sry + 3) * 2),
                max(4, int(round(10 * (1.0 - shock_u * 0.45)))),
            )
            pygame.draw.ellipse(
                ring_s,
                (*ring_rgb, sa),
                (rcx - srx, rcy - sry, srx * 2, sry * 2),
                max(2, int(round(5 * (1.0 - shock_u * 0.55)))),
            )
            # Generous optical blur so the shockwave reads as shimmering displaced air
            ring_s = _blur_fast(ring_s, max(5, int(round(5 + shock_u * 6))))
            surface.blit(ring_s, (cx - rcx, cy - rcy), special_flags=pygame.BLEND_RGBA_ADD)
