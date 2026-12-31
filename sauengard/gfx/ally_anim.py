"""Articulated 8-Frame Walking & Combat Pose Synthesizer for Sauengard's 4 Companions.

Drives crisp, grounded 2.5D movement and battle animations directly from the high-res 192x192
pre-rendered grimdark companion tokens (`assets/sprites/companions/{magnus,torbron,sikira,vozzbozz}.png`):
- Authentic height & build scaling relative to the 6'0" male hero (67px visible height):
  - Magnus: ~5'1", 250-lb broad barrel-chested dwarven warrior (short & very thick!)
  - Tor'Bron: ~6'8" towering hyper-muscular barbarian titan
  - Si'Kira: ~5'8" lithe, voluptuous dark-elf shadow-blade
  - Vozzbozz: ~6'0" weathered elder Quantum Master with raven & arcane staff
- 8-frame articulated walking cycle (leg-cleft stride for warriors/rogue, flowing robe stride for Vozzbozz)
- Dynamic combat poses (`melee_windup`, `melee_strike`, `cast_channel`, `hit_recoil`, `recovering`)
- Retreating/recovering allies stay 100% SOLID/OPAQUE (never ghost-translucent!).
"""

from __future__ import annotations

import math
from typing import Any

import pygame

ALLY_WALK_FRAMES: int = 8

# Map any 8-way compass facing onto one of our 5 native pre-rendered 3D views + horizontal mirror
_DIR_TO_BASE_FLIP: dict[str, tuple[str, bool]] = {
    "n":  ("n",  False),
    "ne": ("ne", False),
    "e":  ("e",  False),
    "se": ("se", False),
    "s":  ("s",  False),
    "sw": ("se", True),
    "w":  ("e",  True),
    "nw": ("ne", True),
}


def resolve_ally_base_dir_and_flip(direction: str | None, flip_x: bool = False) -> tuple[str, bool]:
    """Resolve an optional 8-way compass facing (`n,ne,e,se,s,sw,w,nw`) to `(base_dir, eff_flip_x)`."""
    if direction:
        d = direction.strip().lower()
        if d in _DIR_TO_BASE_FLIP:
            return _DIR_TO_BASE_FLIP[d]
    return ("se", bool(flip_x))

# Tuned against male hero visible height (67px on 56px tile):
# Each companion PNG occupies ~95.8% of its 192x192 height, so height_scale * 56 * 0.958 = visible px.
ALLY_SPRITE_SPECS: dict[str, dict[str, Any]] = {
    "magnus": {
        "height_scale": 1.06,  # ~57px visible (~5'1" dwarf vs 67px 6'0" human!)
        "width_mult": 1.12,    # ~50px wide — dense, 250-lb wall-of-muscle build!
        "hip_ratio": 0.67,
        "robed": False,
        "bob_px": 3.4,
        "stride_px": 10.0,
        "role": "melee",
    },
    "torbron": {
        "height_scale": 1.40,  # ~75px visible (~6'8" barbarian titan!)
        "width_mult": 1.06,
        "hip_ratio": 0.63,
        "robed": False,
        "bob_px": 4.4,
        "stride_px": 13.0,
        "role": "melee",
    },
    "sikira": {
        "height_scale": 1.18,  # ~63px visible (~5'8" athletic dark elf)
        "width_mult": 1.00,
        "hip_ratio": 0.60,
        "robed": False,
        "bob_px": 3.8,
        "stride_px": 13.5,
        "role": "melee",
    },
    "vozzbozz": {
        "height_scale": 1.24,  # ~66px visible (~5'11"-6'0" human elder wizard)
        "width_mult": 1.00,
        "hip_ratio": 0.64,
        "robed": True,
        "bob_px": 3.0,
        "stride_px": 8.5,
        "role": "caster",
    },
}

_CLEFT_X_CACHE: dict[int, int] = {}


def _find_ally_leg_cleft_x(surf: pygame.Surface, y_hip: int) -> int:
    """Locate the clearest horizontal inter-leg dividing column below `y_hip`."""
    sid = id(surf)
    if sid in _CLEFT_X_CACHE:
        return _CLEFT_X_CACHE[sid]

    w, h = surf.get_size()
    y0 = max(0, min(h - 4, y_hip + int(h * 0.05)))
    y1 = max(y0 + 2, h - 10)
    x_min = int(w * 0.36)
    x_max = int(w * 0.64)

    best_x = w // 2
    best_score = 10**9
    for x in range(x_min, x_max + 1):
        opaque_cnt = 0
        for y in range(y0, y1, 2):
            if surf.get_at((x, y)).a > 30:
                opaque_cnt += 1
        # Slight center bias breaks ties cleanly when both legs are far apart
        score = opaque_cnt * 10 + abs(x - w // 2)
        if score < best_score:
            best_score = score
            best_x = x

    _CLEFT_X_CACHE[sid] = best_x
    return best_x


def _tint_rgb(surf: pygame.Surface, rgb: tuple[int, int, int]) -> pygame.Surface:
    """Multiply RGB channels while keeping alpha 100% intact (zero transparency leaks!)."""
    out = surf.copy()
    out.fill((rgb[0], rgb[1], rgb[2], 255), special_flags=pygame.BLEND_RGBA_MULT)
    return out


def _compose_walk_frame(
    raw: pygame.Surface,
    spec: dict[str, Any],
    walk_frame: int,
    base_dir: str = "se",
) -> pygame.Surface:
    """Build one smooth articulated walking frame on a padded 224x224 canvas from a 192x192 token."""
    rw, rh = raw.get_size()
    pad = 16
    cw, ch = rw + pad * 2, rh + pad * 2
    out = pygame.Surface((cw, ch), pygame.SRCALPHA)

    theta = math.tau * ((walk_frame - 1) % ALLY_WALK_FRAMES) / float(ALLY_WALK_FRAMES)
    stride = math.sin(theta)
    lift_a = max(0.0, stride)
    lift_b = max(0.0, -stride)

    bob_px = float(spec.get("bob_px", 3.8))
    stride_px = float(spec.get("stride_px", 12.0))
    hip_ratio = float(spec.get("hip_ratio", 0.64))
    robed = bool(spec.get("robed", False))

    torso_dy = int(round(-abs(math.cos(theta)) * bob_px + bob_px * 0.22))
    torso_dx = int(round(-stride * 2.4)) if base_dir in ("n", "s") else int(round(stride * 2.2))

    y_hip = int(round(rh * hip_ratio))
    y_upper_end = min(rh, y_hip + 8)  # 8px waist/belt overlap hides the hip pivot cleanly
    leg_span = float(max(1, rh - y_hip))

    if robed:
        # Robed caster (Vozzbozz): flowing lower-robe ripple & gentle stride sway without splitting the robe!
        amp = stride_px * (0.65 if base_dir in ("n", "s") else 1.0)
        for dy_row in range(0, rh - y_hip, 2):
            sh = min(2, (rh - y_hip) - dy_row)
            y = y_hip + dy_row
            t = dy_row / leg_span
            sway = (stride * amp * (t ** 1.35)) + math.sin(theta - 1.6 * t) * 2.0 * t
            lift = -abs(stride) * 2.8 * (t ** 1.2)
            out.blit(
                raw,
                (pad + int(round(torso_dx * (1.0 - t) + sway)), pad + y + int(round(lift))),
                pygame.Rect(0, y, rw, sh),
            )
    elif base_dir in ("n", "s"):
        # Rear (N) and Front (S) views: alternating knee-lift & foreshortened foot raise + natural hip sway!
        cx = _find_ally_leg_cleft_x(raw, y_hip)
        leg_h = max(8, rh - y_hip)
        left_half = raw.subsurface(pygame.Rect(0, y_hip, cx, leg_h))
        right_half = raw.subsurface(pygame.Rect(cx, y_hip, rw - cx, leg_h))

        lh_h = max(8, int(round(leg_h * (1.0 - lift_a * 0.14))))
        lh_surf = pygame.transform.smoothscale(left_half, (cx, lh_h))
        lh_dy = int(round(-lift_a * 4.5 + lift_b * 1.6))
        lh_dx = int(round(lift_a * 1.5))
        out.blit(lh_surf, (pad + lh_dx, pad + y_hip + lh_dy))

        rh_h = max(8, int(round(leg_h * (1.0 - lift_b * 0.14))))
        rh_surf = pygame.transform.smoothscale(right_half, (rw - cx, rh_h))
        rh_dy = int(round(-lift_b * 4.5 + lift_a * 1.6))
        rh_dx = int(round(-lift_b * 1.5))
        out.blit(rh_surf, (pad + cx + rh_dx, pad + y_hip + rh_dy))
    elif base_dir == "e":
        # Strict side profile (E/W): smooth two-leg scissoring shear (depth-shaded far leg + crisp near leg)!
        leg_src = raw.subsurface(pygame.Rect(0, y_hip, rw, rh - y_hip))
        far_leg = _tint_rgb(leg_src, (186, 182, 194))
        for dy_row in range(0, rh - y_hip, 2):
            sh = min(2, (rh - y_hip) - dy_row)
            t = dy_row / leg_span
            src_r = pygame.Rect(0, dy_row, rw, sh)
            out.blit(far_leg, (pad + int(round(-stride * stride_px * t)), pad + y_hip + dy_row + int(round(-lift_a * 5.0 * t))), src_r)
        for dy_row in range(0, rh - y_hip, 2):
            sh = min(2, (rh - y_hip) - dy_row)
            t = dy_row / leg_span
            src_r = pygame.Rect(0, dy_row, rw, sh)
            out.blit(leg_src, (pad + int(round(stride * stride_px * t)), pad + y_hip + dy_row + int(round(-lift_b * 5.0 * t))), src_r)
    else:
        # 3/4 views (SE/SW/NE/NW): parted alternating two-leg stride along inter-leg cleft!
        cx = _find_ally_leg_cleft_x(raw, y_hip)
        for dy_row in range(0, rh - y_hip, 2):
            sh = min(2, (rh - y_hip) - dy_row)
            y = y_hip + dy_row
            t = dy_row / leg_span

            # Viewer-left leg
            dx_a = int(round(stride * stride_px * t))
            dy_a = int(round(-lift_a * 6.5 * t + lift_b * 1.4 * t))
            out.blit(raw, (pad + dx_a, pad + y + dy_a), pygame.Rect(0, y, cx, sh))

            # Viewer-right leg
            dx_b = int(round(-stride * stride_px * t))
            dy_b = int(round(-lift_b * 6.5 * t + lift_a * 1.4 * t))
            out.blit(raw, (pad + cx + dx_b, pad + y + dy_b), pygame.Rect(cx, y, rw - cx, sh))

    # Upper torso (head, shoulders, weapons, shield) rides smoothly over hip pivot with tiny stride sway
    upper = raw.subsurface(pygame.Rect(0, 0, rw, y_upper_end))
    sway_deg = -stride * 1.6
    if abs(sway_deg) >= 0.4:
        rot_upper = pygame.transform.rotozoom(upper, sway_deg, 1.0)
        rx = pad + torso_dx + (rw - rot_upper.get_width()) // 2
        ry = pad + torso_dy + (y_upper_end - rot_upper.get_height()) // 2
        out.blit(rot_upper, (rx, ry))
    else:
        out.blit(upper, (pad + torso_dx, pad + torso_dy))

    return out


def _compose_combat_pose(
    raw: pygame.Surface,
    ally_id: str,
    combat_pose: str,
    base_dir: str = "se",
) -> pygame.Surface:
    """Build a crisp high-res combat pose on a padded 224x224 canvas (native right-facing orientation).

    Supported poses:
    - `melee_windup`: coiled back swing preparation
    - `melee_strike`: aggressive forward lunge & weapon cleave lean
    - `cast_channel`: upward arcane poise with violet-gold Quantum aura around Vozzbozz's staff & hand
    - `hit_recoil`: sharp backward flinch with brief crimson impact rim
    - `recovering`: 100% SOLID/OPAQUE crouched defensive breath-catching stance (zero translucency!)
    """
    rw, rh = raw.get_size()
    pad = 16
    cw, ch = rw + pad * 2, rh + pad * 2
    out = pygame.Surface((cw, ch), pygame.SRCALPHA)

    if combat_pose == "melee_windup":
        # Coil back (rotate CCW +8.5 deg away from right-facing target, settle weight down)
        rot = pygame.transform.rotozoom(raw, 8.5, 1.0)
        ox = (cw - rot.get_width()) // 2 - 6
        oy = ch - pad - rot.get_height() + 4
        out.blit(rot, (ox, oy))
        return out

    if combat_pose == "melee_strike":
        # Drive aggressively forward (rotate CW -12 deg toward target, slight forward power scale)
        rot = pygame.transform.rotozoom(raw, -12.0, 1.04)
        ox = (cw - rot.get_width()) // 2 + 8
        oy = ch - pad - rot.get_height() + 2
        out.blit(rot, (ox, oy))
        return out

    if combat_pose == "cast_channel":
        # Arcane casting poise: subtle lift + glowing purple/gold Quantum rings behind staff & hand!
        aura = pygame.Surface((cw, ch), pygame.SRCALPHA)
        if base_dir == "n":
            orb_pts = ((int(cw * 0.78), int(ch * 0.24), 28, (230, 175, 255)), (int(cw * 0.22), int(ch * 0.44), 32, (195, 125, 255)))
        elif base_dir == "ne":
            orb_pts = ((int(cw * 0.78), int(ch * 0.24), 28, (230, 175, 255)), (int(cw * 0.72), int(ch * 0.44), 26, (195, 125, 255)))
        elif base_dir == "e":
            orb_pts = ((int(cw * 0.72), int(ch * 0.24), 28, (230, 175, 255)), (int(cw * 0.74), int(ch * 0.44), 30, (195, 125, 255)))
        else:
            orb_pts = ((int(cw * 0.78), int(ch * 0.42), 34, (195, 125, 255)), (int(cw * 0.24), int(ch * 0.24), 26, (230, 175, 255)))
        for cx_a, cy_a, r_max, col in orb_pts:
            for step in range(5, 0, -1):
                r = int(r_max * (step / 5.0))
                alpha = int(28 + (5 - step) * 24)
                pygame.draw.circle(aura, (*col, alpha), (cx_a, cy_a), r)
        # Subtle ground rune ring beneath caster
        pygame.draw.ellipse(
            aura,
            (185, 120, 255, 125),
            pygame.Rect(pad + 22, ch - pad - 24, rw - 44, 20),
            3,
        )
        out.blit(aura, (0, 0))

        rot = pygame.transform.rotozoom(raw, 4.0, 1.02)
        ox = (cw - rot.get_width()) // 2 + 2
        oy = ch - pad - rot.get_height() - 5
        out.blit(rot, (ox, oy))
        return out

    if combat_pose == "hit_recoil":
        # Sharp backward recoil + brief crimson-tinted impact flash (still 100% opaque!)
        tinted = _tint_rgb(raw, (255, 178, 178))
        rot = pygame.transform.rotozoom(tinted, 10.5, 0.98)
        ox = (cw - rot.get_width()) // 2 - 7
        oy = ch - pad - rot.get_height() + 3
        out.blit(rot, (ox, oy))
        return out

    if combat_pose == "recovering":
        # Wounded & catching breath in rear formation: 100% OPAQUE crouched/guarded stance!
        hunched_h = max(16, int(round(rh * 0.91)))
        crouched = pygame.transform.smoothscale(raw, (rw, hunched_h))
        # Subtle cool/shadowed dim so recovery state reads at a glance without EVER going ghost-transparent
        crouched = _tint_rgb(crouched, (214, 198, 202))
        rot = pygame.transform.rotozoom(crouched, -4.5, 1.0)
        ox = (cw - rot.get_width()) // 2
        oy = ch - pad - rot.get_height() + 3
        out.blit(rot, (ox, oy))
        return out

    if combat_pose == "victory_salute":
        # Grounded martial salute: boots anchored flush on stone, upper torso & weapon raised proudly skyward!
        y_hip = int(round(rh * 0.62))
        lower = raw.subsurface(pygame.Rect(0, y_hip, rw, rh - y_hip))
        upper = raw.subsurface(pygame.Rect(0, 0, rw, min(rh, y_hip + 8)))
        out.blit(lower, (pad, pad + y_hip))
        rot_u = pygame.transform.rotozoom(upper, 7.5, 1.03)
        rx = pad + (rw - rot_u.get_width()) // 2 + 2
        ry = pad + (min(rh, y_hip + 8) - rot_u.get_height()) // 2 - 5
        out.blit(rot_u, (rx, ry))
        return out

    if combat_pose == "victory_bow":
        # Solemn wizard pose (Vozzbozz): robe hem & boots planted, staff lowered, head & shoulders bowed in relief and sorrow.
        y_hip = int(round(rh * 0.58))
        lower = raw.subsurface(pygame.Rect(0, y_hip, rw, rh - y_hip))
        upper = raw.subsurface(pygame.Rect(0, 0, rw, min(rh, y_hip + 10)))
        upper_dim = _tint_rgb(upper, (226, 220, 232))
        out.blit(_tint_rgb(lower, (232, 228, 236)), (pad, pad + y_hip))
        bow_h = max(12, int(round(upper_dim.get_height() * 0.92)))
        bowed = pygame.transform.smoothscale(upper_dim, (rw, bow_h))
        rot_u = pygame.transform.rotozoom(bowed, -7.5, 1.0)
        rx = pad + (rw - rot_u.get_width()) // 2 + 3
        ry = pad + (min(rh, y_hip + 10) - rot_u.get_height()) // 2 + 7
        out.blit(rot_u, (rx, ry))
        return out

    # Fallback neutral pose
    out.blit(raw, (pad, pad))
    return out


def render_ally_sprite(
    raw_token: pygame.Surface,
    ally_id: str,
    *,
    tile_size: int = 56,
    flip_x: bool = False,
    base_dir: str = "se",
    walk_frame: int = 0,
    combat_pose: str = "",
) -> pygame.Surface:
    """Render an aspect-scaled, articulated 8-directional companion sprite with walking & combat poses.

    Always returns a 100% opaque (per-pixel alpha cutout) Surface sized cleanly for bottom-aligned
    blitting onto a `tile_size` dungeon tile.
    """
    spec = ALLY_SPRITE_SPECS.get(
        ally_id,
        {"height_scale": 1.22, "width_mult": 1.0, "hip_ratio": 0.64, "robed": False, "bob_px": 3.6, "stride_px": 11.0},
    )
    rw, rh = raw_token.get_size()
    pad = 16
    cw, ch = rw + pad * 2, rh + pad * 2

    cpose = (combat_pose or "").strip()
    wf = 0 if cpose else ((((int(walk_frame) - 1) % ALLY_WALK_FRAMES) + 1) if int(walk_frame) > 0 else 0)

    if cpose:
        composed = _compose_combat_pose(raw_token, ally_id, cpose, base_dir=base_dir)
    elif wf > 0:
        composed = _compose_walk_frame(raw_token, spec, wf, base_dir=base_dir)
    else:
        composed = pygame.Surface((cw, ch), pygame.SRCALPHA)
        composed.blit(raw_token, (pad, pad))

    # Scale so the inner `rh` core matches `tile_size * height_scale`, preserving exact padded proportions
    h_scale = float(spec.get("height_scale", 1.22))
    w_mult = float(spec.get("width_mult", 1.0))
    core_h = tile_size * h_scale
    scale_y = core_h / float(max(1, rh))
    scale_x = scale_y * w_mult

    out_w = max(16, int(round(cw * scale_x)))
    out_h = max(16, int(round(ch * scale_y)))
    surf = pygame.transform.smoothscale(composed, (out_w, out_h))
    if flip_x:
        surf = pygame.transform.flip(surf, True, False)
    return surf
