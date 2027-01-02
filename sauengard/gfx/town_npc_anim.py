"""Articulated 8-Frame Walking, 6-Frame Celebratory Cheer & 6-Frame Planted Idle Breathing
for Fieldenberg's Townsfolk, Tavern Patrons, and Shannon the Hound.

Mirrors the grounded 2.5D visual craft of `paperdoll.py` and `ally_anim.py`:
- Authentic garment-aware articulation from our 4-direction 3D turnaround PNGs (`_s`, `_n`, `_e`, `_w`):
  - Bipedal boots & trousers (`npc_lucino`, `npc_jahns`, `npc_watchman`, `npc_peddler`, `npc_patron_male`):
    parted inter-leg cleft stride (alternating knee-lift on N/S; smooth two-leg scissor stride on E/W)
    plus subtle counter-swaying shoulders/tools/lanterns.
  - Flowing skirts & tavern aprons (`npc_jenna`, `npc_refugee`, `npc_patron_female`):
    continuous cloth-wave skirt ripple with peeking boot steps underneath (never splits dresses!).
  - Quadruped bounding (`critter_hound` / Shannon):
    anti-phase fore/hind gallop stride with gentle spine pitch on E/W and eager paw steps on N/S.
- Celebratory Cheer (`cheer_frame 1..6`): grounded knee-dip anticipation -> proud joyful spring &
  rocking torso lift (no rigid paper-cutout bouncing!).
- Planted Idle Chest-Breathing (`idle_frame 1..6`): boots stay 100% locked flat to the cobblestones
  while chest & shoulders rise gently in sync with the Hero's idle breath rhythm.
- Bounded frame cache guarantees ZERO per-frame `smoothscale`/`rotozoom` in steady state (60+ FPS).
"""

from __future__ import annotations

import math
from typing import Any

import pygame

TOWN_WALK_FRAMES: int = 8
TOWN_CHEER_FRAMES: int = 6
TOWN_IDLE_FRAMES: int = 6
HOUND_TROT_FRAMES: int = 4
LUCINO_HAMMER_FRAMES: int = 4

# Padding added around raw source PNG during articulation so swinging boots/tools/skirts never clip
_PAD_X: int = 16
_PAD_TOP: int = 18
_PAD_BOT: int = 10

TOWN_NPC_SPECS: dict[str, dict[str, Any]] = {
    "npc_lucino": {
        "mode": "biped",
        "hip_ratio": 0.68,
        "stride_px": 11.0,
        "bob_px": 3.4,
        "breath_px": 2.3,
        "cheer_lift": 7.5,
        "cheer_tilt": 3.6,
    },
    "npc_jahns": {
        "mode": "biped",
        "hip_ratio": 0.66,
        "stride_px": 11.5,
        "bob_px": 3.4,
        "breath_px": 2.1,
        "cheer_lift": 7.2,
        "cheer_tilt": 3.2,
    },
    "npc_watchman": {
        "mode": "biped",
        "hip_ratio": 0.69,
        "stride_px": 10.0,
        "bob_px": 3.0,
        "breath_px": 2.1,
        "cheer_lift": 6.8,
        "cheer_tilt": 2.8,
    },
    "npc_peddler": {
        "mode": "biped",
        "hip_ratio": 0.66,
        "stride_px": 11.0,
        "bob_px": 3.2,
        "breath_px": 2.1,
        "cheer_lift": 7.4,
        "cheer_tilt": 3.5,
    },
    "npc_patron_male": {
        "mode": "biped",
        "hip_ratio": 0.66,
        "stride_px": 12.0,
        "bob_px": 3.6,
        "breath_px": 2.2,
        "cheer_lift": 8.4,
        "cheer_tilt": 4.4,
    },
    "npc_refugee": {
        "mode": "skirt",
        "hip_ratio": 0.55,
        "hem_ratio": 0.86,
        "stride_px": 9.0,
        "bob_px": 2.8,
        "breath_px": 2.0,
        "cheer_lift": 6.5,
        "cheer_tilt": 3.0,
    },
    "npc_jenna": {
        "mode": "skirt",
        "hip_ratio": 0.55,
        "hem_ratio": 0.85,
        "stride_px": 9.8,
        "bob_px": 3.2,
        "breath_px": 2.1,
        "cheer_lift": 7.8,
        "cheer_tilt": 4.0,
    },
    "npc_patron_female": {
        "mode": "skirt",
        "hip_ratio": 0.55,
        "hem_ratio": 0.85,
        "stride_px": 9.6,
        "bob_px": 3.0,
        "breath_px": 2.0,
        "cheer_lift": 7.6,
        "cheer_tilt": 3.8,
    },
    "critter_hound": {
        "mode": "quadruped",
        "hip_ratio": 0.56,
        "stride_px": 10.5,
        "bob_px": 4.2,
        "breath_px": 1.9,
        "cheer_lift": 8.5,
        "cheer_tilt": 5.5,
    },
    "npc_poe_toaster": {
        "mode": "cane_coat",
        "hip_ratio": 0.58,
        "hem_ratio": 0.79,
        "stride_px": 12.5,
        "bob_px": 2.4,
        "breath_px": 1.8,
        "cheer_lift": 4.0,
        "cheer_tilt": 1.8,
    },
}

# Measured 104x148 anatomical bounds for Poe Toaster's rigid silver-tipped cane & coat hem per direction:
# (cane_x0, cane_x1, cane_y0, hand_x, hand_y, hem_y, leg_cleft_x)
_POE_TOASTER_DIR_META: dict[str, tuple[int, int, int, int, int, int, int]] = {
    "e":  (63, 68, 88, 65, 86, 117, 52),
    "ne": (70, 77, 86, 74, 83, 119, 46),
    "se": (47, 52, 86, 49, 84, 119, 51),
    "s":  (26, 33, 85, 30, 82, 118, 53),
    "n":  (70, 76, 85, 73, 82, 118, 50),
}

_DEFAULT_SPEC: dict[str, Any] = {
    "mode": "biped",
    "hip_ratio": 0.66,
    "stride_px": 10.5,
    "bob_px": 3.2,
    "breath_px": 2.0,
    "cheer_lift": 7.0,
    "cheer_tilt": 3.4,
}

_CLEFT_X_CACHE: dict[tuple[int, int], int] = {}
_FRAME_CACHE: dict[tuple[str, str, int, int, str, int, bool], tuple[pygame.Surface, int]] = {}
_MAX_FRAME_CACHE: int = 2400


def _find_leg_cleft_x(surf: pygame.Surface, y_start: int) -> int:
    """Locate the clearest vertical gap between the actor's two legs below `y_start`."""
    key = (id(surf), y_start)
    cached = _CLEFT_X_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_CLEFT_X_CACHE) > 256:
        _CLEFT_X_CACHE.clear()

    w, h = surf.get_size()
    y0 = max(0, min(h - 4, y_start + int(h * 0.04)))
    y1 = max(y0 + 2, h - 6)
    x_min = max(4, int(w * 0.30))
    x_max = min(w - 5, int(w * 0.70))

    best_x = w // 2
    best_score = 10**9
    for x in range(x_min, x_max + 1):
        opaque_cnt = 0
        for y in range(y0, y1, 2):
            if surf.get_at((x, y)).a > 36:
                opaque_cnt += 1
        score = opaque_cnt * 12 + abs(x - w // 2)
        if score < best_score:
            best_score = score
            best_x = x

    _CLEFT_X_CACHE[key] = best_x
    return best_x


def _compose_idle_breath(raw: pygame.Surface, spec: dict[str, Any], idle_frame: int) -> pygame.Surface:
    """Synthesize gentle planted chest-breathing: boots stay 100% locked flat on cobbles."""
    rw, rh = raw.get_size()
    cw, ch = rw + _PAD_X * 2, rh + _PAD_TOP + _PAD_BOT
    out = pygame.Surface((cw, ch), pygame.SRCALPHA)

    theta = math.tau * ((idle_frame - 1) % TOWN_IDLE_FRAMES) / float(TOWN_IDLE_FRAMES)
    breath = (0.5 - 0.5 * math.cos(theta)) ** 1.25
    lift_px = int(round(breath * float(spec.get("breath_px", 2.0))))

    mode = str(spec.get("mode", "biped"))
    y_hip = int(round(rh * float(spec.get("hip_ratio", 0.66))))
    y_overlap = min(rh, y_hip + 8)

    # 1. Lower body & boots/paws remain 100% planted on the ground plane (zero vertical jitter!)
    out.blit(raw, (_PAD_X, _PAD_TOP + y_hip), pygame.Rect(0, y_hip, rw, rh - y_hip))

    # 2. Upper torso, chest & shoulders expand smoothly upward by 0..2px
    upper = raw.subsurface(pygame.Rect(0, 0, rw, y_overlap))
    if lift_px > 0:
        new_uh = y_overlap + lift_px
        if mode == "quadruped":
            # Subtle ribcage swell for Shannon while paws stay completely planted
            stretched = pygame.transform.smoothscale(upper, (rw, new_uh))
            out.blit(stretched, (_PAD_X, _PAD_TOP - lift_px))
        else:
            stretched = pygame.transform.smoothscale(upper, (rw, new_uh))
            out.blit(stretched, (_PAD_X, _PAD_TOP - lift_px))
    else:
        out.blit(upper, (_PAD_X, _PAD_TOP))

    return out


def _compose_cane_coat_walk(
    raw: pygame.Surface,
    spec: dict[str, Any],
    walk_frame: int,
    dir_key: str,
) -> pygame.Surface:
    """Synthesize an authentic 8-frame Victorian gentleman cane-stride walk cycle.

    Separates the rigid silver-tipped walking cane below the gloved hand from the
    flowing black Inverness overcoat and stepping boots so:
      1. Both legs visibly stride in anti-phase beneath the coat hem (with far-leg
         depth shading on side profile so near/far boots read clearly).
      2. The long wool coat trails and billows softly with the stride.
      3. The straight silver-tipped cane pivots rigidly around the gloved hand
         without ever bending or detaching.
    """
    rw, rh = raw.get_size()
    cw, ch = rw + _PAD_X * 2, rh + _PAD_TOP + _PAD_BOT
    out = pygame.Surface((cw, ch), pygame.SRCALPHA)

    theta = math.tau * ((walk_frame - 1) % TOWN_WALK_FRAMES) / float(TOWN_WALK_FRAMES)
    stride = math.sin(theta)
    lift_a = max(0.0, stride)
    lift_b = max(0.0, -stride)

    bob_px = float(spec.get("bob_px", 2.4))
    stride_px = float(spec.get("stride_px", 12.5))
    hip_ratio = float(spec.get("hip_ratio", 0.58))

    sx = rw / 104.0
    sy = rh / 148.0
    mx0, mx1, my0, mhx, mhy, mhem, mcleft = _POE_TOASTER_DIR_META.get(
        dir_key, _POE_TOASTER_DIR_META["e"]
    )
    cane_x0 = max(0, int(round(mx0 * sx)))
    cane_x1 = min(rw - 1, int(round(mx1 * sx)))
    cane_y0 = max(0, int(round(my0 * sy)))
    hand_x = int(round(mhx * sx))
    hand_y = int(round(mhy * sy))
    y_hem = min(rh - 6, max(int(round(rh * hip_ratio)) + 8, int(round(mhem * sy))))
    cleft_x = max(4, min(rw - 5, int(round(mcleft * sx))))

    y_hip = int(round(rh * hip_ratio))
    y_upper_end = min(rh, y_hip + 10)
    torso_dy = int(round(-abs(math.cos(theta)) * bob_px + bob_px * 0.25))
    torso_dx = int(round(-stride * 1.4)) if dir_key in ("n", "s") else int(round(stride * 1.6))

    # Separate rigid cane shaft (below hand) from body/coat/boots
    body = raw.copy()
    cane_rect = pygame.Rect(cane_x0, cane_y0, max(1, cane_x1 - cane_x0 + 1), max(1, rh - cane_y0))
    cane_strip = raw.subsurface(cane_rect).copy()
    body.fill((0, 0, 0, 0), cane_rect)

    # 1. Stepping boots & trousers below the Inverness coat hem (1px step + 2px overlap -> ZERO horizontal slits!)
    leg_top = max(y_hip + 4, y_hem - 6)
    leg_h = max(6, rh - leg_top)
    leg_span = float(max(1, leg_h))
    if dir_key == "e":
        # Extract clean single trouser+shoe silhouette (trim far-foot toe nub behind knee)
        lx0 = max(0, int(round(38 * sx)))
        lx1 = min(rw, int(round(58 * sx)))
        leg_src = body.subsurface(pygame.Rect(lx0, leg_top, max(1, lx1 - lx0), rh - leg_top)).copy()
        nub_x = int(round(53 * sx)) - lx0
        nub_y1 = int(round(133 * sy)) - leg_top
        if 0 < nub_x < leg_src.get_width() and nub_y1 > 0:
            leg_src.fill((0, 0, 0, 0), pygame.Rect(nub_x, 0, leg_src.get_width() - nub_x, min(leg_src.get_height(), nub_y1)))

        # Depth-shaded far leg (~26% darker so near vs far boots separate clearly at 1x gameplay scale)
        far_leg = leg_src.copy()
        shade = pygame.Surface(far_leg.get_size(), pygame.SRCALPHA)
        shade.fill((180, 180, 194, 255))
        far_leg.blit(shade, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

        lh_tot = leg_src.get_height()
        l_span_e = float(max(1, lh_tot))
        # Draw far leg first (behind), then near leg (in front) with bold anti-phase stride & heel lift
        for lsurf, s_val, l_val, y_persp in (
            (far_leg, -stride, lift_b, -2),
            (leg_src, stride, lift_a, 0),
        ):
            for dy_row in range(0, lh_tot):
                sh = min(2, lh_tot - dy_row)
                t = dy_row / l_span_e
                dx_l = int(round(s_val * stride_px * (0.16 + 0.96 * t)))
                dy_l = int(round(-l_val * 5.2 * t + (0.0 if l_val > 0.0 else 0.8 * t))) + y_persp
                out.blit(
                    lsurf,
                    (_PAD_X + lx0 + dx_l, _PAD_TOP + leg_top + dy_row + dy_l),
                    pygame.Rect(0, dy_row, lsurf.get_width(), sh),
                )
    elif dir_key in ("ne", "se"):
        # 3/4 diagonal views: left & right boots tucked smoothly under coat hem, striding in anti-phase!
        diag_stride = stride_px * 0.68
        for dy_row in range(0, leg_h):
            sh = min(2, leg_h - dy_row)
            y = leg_top + dy_row
            t = dy_row / leg_span
            dx_a = int(round(stride * diag_stride * t))
            dy_a = int(round(-lift_a * 4.8 * t + lift_b * 1.0 * t))
            dx_b = int(round(-stride * diag_stride * t))
            dy_b = int(round(-lift_b * 4.8 * t + lift_a * 1.0 * t))
            out.blit(body, (_PAD_X + dx_a, _PAD_TOP + y + dy_a), pygame.Rect(0, y, cleft_x, sh))
            out.blit(body, (_PAD_X + cleft_x + dx_b, _PAD_TOP + y + dy_b), pygame.Rect(cleft_x, y, rw - cleft_x, sh))
    else:
        # Front (S) & Back (N): alternating foreshortened knee-lift & hip sway
        left_half = body.subsurface(pygame.Rect(0, leg_top, cleft_x, leg_h))
        right_half = body.subsurface(pygame.Rect(cleft_x, leg_top, rw - cleft_x, leg_h))
        lh_a = max(4, int(round(leg_h * (1.0 - lift_a * 0.16))))
        lh_b = max(4, int(round(leg_h * (1.0 - lift_b * 0.16))))
        out.blit(
            pygame.transform.smoothscale(left_half, (cleft_x, lh_a)),
            (_PAD_X + int(round(lift_a * 1.4)), _PAD_TOP + leg_top + int(round(-lift_a * 4.8 + lift_b * 1.2))),
        )
        out.blit(
            pygame.transform.smoothscale(right_half, (rw - cleft_x, lh_b)),
            (_PAD_X + cleft_x - int(round(lift_b * 1.4)), _PAD_TOP + leg_top + int(round(-lift_b * 4.8 + lift_a * 1.2))),
        )

    # 2. Flowing black Victorian overcoat skirt (y_hip .. y_hem + 1) — 1px step + 2px overlap -> ZERO slits!
    coat_end = min(rh, y_hem + 1)
    coat_h = max(1, coat_end - y_hip)
    coat_span = float(coat_h)
    coat_amp = 4.8 if dir_key == "e" else (3.6 if dir_key in ("ne", "se") else 2.4)
    for dy_row in range(0, coat_h):
        sh = min(2, coat_h - dy_row)
        y = y_hip + dy_row
        t = dy_row / coat_span
        sway = (-stride * coat_amp * (t ** 1.25)) + math.sin(theta - 1.35 * t) * 1.3 * t
        lift_c = -abs(stride) * 1.6 * (t ** 1.15)
        out.blit(
            body,
            (_PAD_X + int(round(torso_dx * (1.0 - t) + sway)), _PAD_TOP + y + int(round(torso_dy * (1.0 - t * 0.7) + lift_c))),
            pygame.Rect(0, y, rw, sh),
        )

    # 3. Upper torso, capelet, white scarf & wide-brimmed fedora riding smoothly with stately cadence
    upper = body.subsurface(pygame.Rect(0, 0, rw, y_upper_end))
    sway_deg = -stride * 1.45
    if abs(sway_deg) >= 0.30:
        rot_upper = pygame.transform.rotozoom(upper, sway_deg, 1.0)
        rx = _PAD_X + torso_dx + (rw - rot_upper.get_width()) // 2
        ry = _PAD_TOP + torso_dy + (y_upper_end - rot_upper.get_height()) // 2
        out.blit(rot_upper, (rx, ry))
    else:
        out.blit(upper, (_PAD_X + torso_dx, _PAD_TOP + torso_dy))

    # 4. Rigid silver-tipped walking cane pivoting strictly around his gloved hand (realistic forward-biased plant!)
    if dir_key == "e":
        # Forward reach (+12.5 deg) as he plants ahead; gentle back-pass (-4.5 deg) so cane never clips front boot
        cane_deg = (stride * 12.5) if stride >= 0.0 else (stride * 4.5)
    elif dir_key in ("ne", "se"):
        cane_deg = (stride * 8.5) if stride >= 0.0 else (stride * 3.5)
    else:
        cane_deg = stride * 2.8

    # Place cane into a pivot-centered square canvas so rotozoom locks (hand_x, hand_y) to exact center!
    max_r = max(cane_strip.get_height() + 8, cane_strip.get_width() + 8)
    piv_sz = max_r * 2
    piv_surf = pygame.Surface((piv_sz, piv_sz), pygame.SRCALPHA)
    off_x = cane_x0 - hand_x
    off_y = cane_y0 - hand_y
    piv_surf.blit(cane_strip, (max_r + off_x, max_r + off_y))
    rot_cane = pygame.transform.rotozoom(piv_surf, cane_deg, 1.0) if abs(cane_deg) >= 0.35 else piv_surf
    hand_dst_x = _PAD_X + torso_dx + hand_x
    hand_dst_y = _PAD_TOP + torso_dy + hand_y
    out.blit(rot_cane, (hand_dst_x - rot_cane.get_width() // 2, hand_dst_y - rot_cane.get_height() // 2))

    return out


def _compose_walk_frame(
    raw: pygame.Surface,
    spec: dict[str, Any],
    walk_frame: int,
    cardinal_dir: str,
) -> pygame.Surface:
    """Synthesize one articulated 8-frame walking stride on a padded canvas."""
    mode = str(spec.get("mode", "biped"))
    if mode == "cane_coat":
        return _compose_cane_coat_walk(raw, spec, walk_frame, cardinal_dir)

    rw, rh = raw.get_size()
    cw, ch = rw + _PAD_X * 2, rh + _PAD_TOP + _PAD_BOT
    out = pygame.Surface((cw, ch), pygame.SRCALPHA)

    theta = math.tau * ((walk_frame - 1) % TOWN_WALK_FRAMES) / float(TOWN_WALK_FRAMES)
    stride = math.sin(theta)
    lift_a = max(0.0, stride)
    lift_b = max(0.0, -stride)

    bob_px = float(spec.get("bob_px", 3.2))
    stride_px = float(spec.get("stride_px", 10.5))
    hip_ratio = float(spec.get("hip_ratio", 0.66))

    torso_dy = int(round(-abs(math.cos(theta)) * bob_px + bob_px * 0.25))
    torso_dx = int(round(-stride * 2.2)) if cardinal_dir in ("n", "s") else int(round(stride * 2.0))

    y_hip = int(round(rh * hip_ratio))
    y_upper_end = min(rh, y_hip + 8)
    leg_span = float(max(1, rh - y_hip))

    if mode == "quadruped":
        if cardinal_dir in ("e", "w"):
            # Authentic quadruped gallop: forelimbs & hindlimbs reach in anti-phase with spine pitch!
            cx_mid = rw // 2
            y_belly = int(round(rh * 0.56))
            leg_h = max(4, rh - y_belly)
            l_span = float(max(1, leg_h))
            hind_stride = math.sin(theta)
            fore_stride = math.sin(theta + 2.25)
            hind_lift = max(0.0, hind_stride)
            fore_lift = max(0.0, fore_stride)

            # Hind legs (left half for E, right half for W)
            left_is_hind = (cardinal_dir == "e")
            for dy_row in range(0, leg_h, 2):
                sh = min(2, leg_h - dy_row)
                y = y_belly + dy_row
                t = dy_row / l_span
                if left_is_hind:
                    dx_l = int(round(hind_stride * stride_px * t))
                    dy_l = int(round(-hind_lift * 6.0 * t))
                    dx_r = int(round(fore_stride * stride_px * t))
                    dy_r = int(round(-fore_lift * 6.5 * t))
                else:
                    dx_l = int(round(fore_stride * stride_px * t))
                    dy_l = int(round(-fore_lift * 6.5 * t))
                    dx_r = int(round(hind_stride * stride_px * t))
                    dy_r = int(round(-hind_lift * 6.0 * t))
                out.blit(raw, (_PAD_X + dx_l, _PAD_TOP + y + dy_l), pygame.Rect(0, y, cx_mid, sh))
                out.blit(raw, (_PAD_X + cx_mid + dx_r, _PAD_TOP + y + dy_r), pygame.Rect(cx_mid, y, rw - cx_mid, sh))

            # Upper hound torso + head + tail pitches naturally with the bounding gallop
            upper = raw.subsurface(pygame.Rect(0, 0, rw, min(rh, y_belly + 6)))
            pitch_deg = math.cos(theta) * (3.6 if left_is_hind else -3.6)
            rot_u = pygame.transform.rotozoom(upper, pitch_deg, 1.0)
            rx = _PAD_X + torso_dx + (rw - rot_u.get_width()) // 2
            ry = _PAD_TOP + torso_dy + (upper.get_height() - rot_u.get_height()) // 2
            out.blit(rot_u, (rx, ry))
            return out

        # Front / Rear hound bounding: alternating left & right paw lift + cheerful head bob
        y_paw = int(round(rh * 0.60))
        leg_h = max(4, rh - y_paw)
        cx = rw // 2
        left_half = raw.subsurface(pygame.Rect(0, y_paw, cx, leg_h))
        right_half = raw.subsurface(pygame.Rect(cx, y_paw, rw - cx, leg_h))
        lh = max(4, int(round(leg_h * (1.0 - lift_a * 0.16))))
        rh_s = max(4, int(round(leg_h * (1.0 - lift_b * 0.16))))
        out.blit(pygame.transform.smoothscale(left_half, (cx, lh)), (_PAD_X + int(round(lift_a * 1.4)), _PAD_TOP + y_paw - int(round(lift_a * 5.0))))
        out.blit(pygame.transform.smoothscale(right_half, (rw - cx, rh_s)), (_PAD_X + cx - int(round(lift_b * 1.4)), _PAD_TOP + y_paw - int(round(lift_b * 5.0))))
        upper = raw.subsurface(pygame.Rect(0, 0, rw, min(rh, y_paw + 6)))
        rot_u = pygame.transform.rotozoom(upper, -stride * 2.4, 1.0)
        rx = _PAD_X + torso_dx + (rw - rot_u.get_width()) // 2
        ry = _PAD_TOP + torso_dy + (upper.get_height() - rot_u.get_height()) // 2
        out.blit(rot_u, (rx, ry))
        return out

    if mode == "skirt":
        # Continuous flowing skirt/apron cloth ripple + peeking alternating boot steps at the hem!
        hem_ratio = float(spec.get("hem_ratio", 0.85))
        y_hem = min(rh - 4, max(y_hip + 8, int(round(rh * hem_ratio))))
        skirt_span = float(max(1, y_hem - y_hip))
        amp = stride_px * (0.58 if cardinal_dir in ("n", "s") else 0.78)

        # Peeking boots underneath the skirt hem (parted cleanly so boots step naturally!)
        boot_h = max(2, rh - y_hem)
        cx_b = _find_leg_cleft_x(raw, y_hem - 6)
        for dy_row in range(0, boot_h, 2):
            sh = min(2, boot_h - dy_row)
            y = y_hem + dy_row
            tb = (y - y_hip) / leg_span
            dx_a = int(round(stride * stride_px * 0.72 * tb))
            dy_a = int(round(-lift_a * 5.0 * tb + lift_b * 1.2 * tb))
            dx_b = int(round(-stride * stride_px * 0.72 * tb))
            dy_b = int(round(-lift_b * 5.0 * tb + lift_a * 1.2 * tb))
            out.blit(raw, (_PAD_X + dx_a, _PAD_TOP + y + dy_a), pygame.Rect(0, y, cx_b, sh))
            out.blit(raw, (_PAD_X + cx_b + dx_b, _PAD_TOP + y + dy_b), pygame.Rect(cx_b, y, rw - cx_b, sh))

        # Flowing skirt body drawn over the top of the boot ankles
        for dy_row in range(0, y_hem - y_hip, 2):
            sh = min(2, (y_hem - y_hip) - dy_row)
            y = y_hip + dy_row
            t = dy_row / skirt_span
            sway = (stride * amp * (t ** 1.3)) + math.sin(theta - 1.5 * t) * 1.9 * t
            lift = -abs(stride) * 2.4 * (t ** 1.15)
            out.blit(
                raw,
                (_PAD_X + int(round(torso_dx * (1.0 - t) + sway)), _PAD_TOP + y + int(round(lift))),
                pygame.Rect(0, y, rw, sh),
            )
    elif cardinal_dir in ("n", "s"):
        # Front (S) and Rear (N) bipedal views: alternating foreshortened knee-lift & hip sway
        cx = _find_leg_cleft_x(raw, y_hip)
        leg_h = max(8, rh - y_hip)
        left_half = raw.subsurface(pygame.Rect(0, y_hip, cx, leg_h))
        right_half = raw.subsurface(pygame.Rect(cx, y_hip, rw - cx, leg_h))

        lh_h = max(8, int(round(leg_h * (1.0 - lift_a * 0.14))))
        out.blit(
            pygame.transform.smoothscale(left_half, (cx, lh_h)),
            (_PAD_X + int(round(lift_a * 1.6)), _PAD_TOP + y_hip + int(round(-lift_a * 5.0 + lift_b * 1.5))),
        )
        rh_h = max(8, int(round(leg_h * (1.0 - lift_b * 0.14))))
        out.blit(
            pygame.transform.smoothscale(right_half, (rw - cx, rh_h)),
            (_PAD_X + cx - int(round(lift_b * 1.6)), _PAD_TOP + y_hip + int(round(-lift_b * 5.0 + lift_a * 1.5))),
        )
    else:
        # Side profiles (E/W): town NPCs already have visibly parted front/back legs — swing cleanly along cleft!
        cx = _find_leg_cleft_x(raw, y_hip)
        for dy_row in range(0, rh - y_hip, 2):
            sh = min(2, (rh - y_hip) - dy_row)
            y = y_hip + dy_row
            t = dy_row / leg_span
            dx_a = int(round(stride * stride_px * t))
            dy_a = int(round(-lift_a * 6.0 * t + lift_b * 1.4 * t))
            dx_b = int(round(-stride * stride_px * t))
            dy_b = int(round(-lift_b * 6.0 * t + lift_a * 1.4 * t))
            out.blit(raw, (_PAD_X + dx_a, _PAD_TOP + y + dy_a), pygame.Rect(0, y, cx, sh))
            out.blit(raw, (_PAD_X + cx + dx_b, _PAD_TOP + y + dy_b), pygame.Rect(cx, y, rw - cx, sh))

    # Upper torso (head, shoulders, hammers, mugs, flasks, lanterns) rides smoothly over hip pivot
    upper = raw.subsurface(pygame.Rect(0, 0, rw, y_upper_end))
    sway_deg = -stride * 2.0
    if abs(sway_deg) >= 0.35:
        rot_upper = pygame.transform.rotozoom(upper, sway_deg, 1.0)
        rx = _PAD_X + torso_dx + (rw - rot_upper.get_width()) // 2
        ry = _PAD_TOP + torso_dy + (y_upper_end - rot_upper.get_height()) // 2
        out.blit(rot_upper, (rx, ry))
    else:
        out.blit(upper, (_PAD_X + torso_dx, _PAD_TOP + torso_dy))

    return out


def _compose_cheer_frame(
    raw: pygame.Surface,
    spec: dict[str, Any],
    cheer_frame: int,
    cardinal_dir: str,
) -> pygame.Surface:
    """Synthesize one articulated 6-frame celebratory cheer (knee-dip -> joyful lift & rock -> settle)."""
    rw, rh = raw.get_size()
    cw, ch = rw + _PAD_X * 2, rh + _PAD_TOP + _PAD_BOT
    out = pygame.Surface((cw, ch), pygame.SRCALPHA)

    theta = math.tau * ((cheer_frame - 1) % TOWN_CHEER_FRAMES) / float(TOWN_CHEER_FRAMES)
    wave = math.sin(theta)
    mode = str(spec.get("mode", "biped"))
    cheer_lift = float(spec.get("cheer_lift", 7.2))
    cheer_tilt = float(spec.get("cheer_tilt", 3.4))
    hip_ratio = float(spec.get("hip_ratio", 0.66))

    if mode == "quadruped":
        # Shannon's playful celebratory paw-bounce: keep torso horizontal & level (zero seesaw rocking!)
        hop = max(0.0, wave) ** 1.35
        dip = max(0.0, -wave)
        dy_body = int(round(-hop * min(5.0, cheer_lift * 0.55) + dip * 1.4))
        out.blit(raw, (_PAD_X, _PAD_TOP + dy_body))
        return out

    y_hip = int(round(rh * hip_ratio))
    y_upper_end = min(rh, y_hip + 8)
    leg_h = max(8, rh - y_hip)

    if wave < 0.0:
        # Grounded knee-bend anticipation: feet stay flat on cobbles, legs compress gently!
        dip = -wave
        comp_h = max(6, int(round(leg_h * (1.0 - dip * 0.08))))
        lower = raw.subsurface(pygame.Rect(0, y_hip, rw, leg_h))
        lower_s = pygame.transform.smoothscale(lower, (rw, comp_h))
        dy_drop = leg_h - comp_h
        out.blit(lower_s, (_PAD_X, _PAD_TOP + y_hip + dy_drop))

        upper = raw.subsurface(pygame.Rect(0, 0, rw, y_upper_end))
        rot_u = pygame.transform.rotozoom(upper, -dip * (cheer_tilt * 0.5), 1.0)
        rx = _PAD_X + (rw - rot_u.get_width()) // 2
        ry = _PAD_TOP + dy_drop + (y_upper_end - rot_u.get_height()) // 2
        out.blit(rot_u, (rx, ry))
    else:
        # Joyful celebratory lift: energetic upward spring, proud torso stretch & mug/lantern hoist tilt!
        hop = wave ** 1.25
        lift_y = int(round(hop * cheer_lift))
        lower = raw.subsurface(pygame.Rect(0, y_hip, rw, leg_h))
        stretch_lw = max(4, int(round(rw * (1.0 + (0.04 if mode == "skirt" else -0.02) * hop))))
        lower_s = pygame.transform.smoothscale(lower, (stretch_lw, leg_h))
        out.blit(lower_s, (_PAD_X + (rw - stretch_lw) // 2, _PAD_TOP + y_hip - lift_y))

        upper = raw.subsurface(pygame.Rect(0, 0, rw, y_upper_end))
        up_h = max(8, int(round(y_upper_end * (1.0 + hop * 0.04))))
        upper_st = pygame.transform.smoothscale(upper, (rw, up_h))
        tilt_deg = math.cos(theta * 0.5) * cheer_tilt * hop
        rot_u = pygame.transform.rotozoom(upper_st, tilt_deg, 1.0)
        rx = _PAD_X + (rw - rot_u.get_width()) // 2
        ry = _PAD_TOP - lift_y - (up_h - y_upper_end) + (up_h - rot_u.get_height()) // 2
        out.blit(rot_u, (rx, ry))

    return out


def render_hound_trot_frame(
    sheet: pygame.Surface,
    max_w: int,
    max_h: int,
    frame_idx: int,
    *,
    flip_x: bool = False,
    dir_key: str = "e",
) -> tuple[pygame.Surface, int]:
    """Slice, scale, and cache one frame (1..4) from Shannon's 8-directional 4-column trot sheets."""
    mw, mh = max(1, int(max_w)), max(1, int(max_h))
    f_idx = 1 + ((int(frame_idx) - 1) % HOUND_TROT_FRAMES) if frame_idx > 0 else 1
    d_norm = str(dir_key or "e").lower()
    cache_key = ("critter_hound_trot_4f", d_norm, mw, mh, "walk", f_idx, bool(flip_x))
    cached = _FRAME_CACHE.get(cache_key)
    if cached is not None:
        return cached
    if len(_FRAME_CACHE) >= _MAX_FRAME_CACHE:
        for old_k in list(_FRAME_CACHE.keys())[: _MAX_FRAME_CACHE // 4]:
            _FRAME_CACHE.pop(old_k, None)

    sw, sh = sheet.get_size()
    cell_w = max(1, sw // HOUND_TROT_FRAMES)
    col = (f_idx - 1) % HOUND_TROT_FRAMES
    cell = sheet.subsurface(pygame.Rect(col * cell_w, 0, cell_w, sh))
    scale = min(mw / max(1, cell_w), mh / max(1, sh))
    tw = max(1, int(round(cell_w * scale)))
    th = max(1, int(round(sh * scale)))
    fitted = pygame.transform.smoothscale(cell, (tw, th))
    if flip_x:
        fitted = pygame.transform.flip(fitted, True, False)
    # 4px bottom margin in the 112px sheet cell sits flush on the cobbles
    foot_pad_px = int(round(4.0 * scale))
    res = (fitted, foot_pad_px)
    _FRAME_CACHE[cache_key] = res
    return res


def sample_lucino_forge_frame(elapsed_s: float) -> tuple[int, bool]:
    """Return `(frame_idx 1..4, is_impact_frame)` for Lucino's weighted 3-strike + inspect anvil cadence.

    Organic blacksmith rhythm (~4.8s cycle):
      - 3 rhythmic strikes (`1.28s` each): wind-up (1) -> fast downswing (2) -> anvil IMPACT (3) -> rebound (4)
      - Brief `0.96s` pause holding Frame 4 inspecting the glowing steel before the next 3-blow burst.
    """
    strike_dur = 1.28
    inspect_dur = 0.96
    cycle = strike_dur * 3.0 + inspect_dur
    t = float(elapsed_s) % cycle
    if t >= strike_dur * 3.0:
        return (4, False)
    u = (t % strike_dur) / strike_dur
    if u < 0.42:
        return (1, False)  # Heavy wind-up raise
    if u < 0.56:
        return (2, False)  # Fast crisp downswing
    if u < 0.74:
        return (3, True)   # ANVIL IMPACT!
    return (4, False)      # Muscular rebound


def render_lucino_hammer_frame(
    sheet: pygame.Surface,
    target_h: int,
    frame_idx: int,
) -> pygame.Surface:
    """Slice, scale, and cache one frame (1..4) from Lucino's 4-column anvil hammering sheet."""
    th = max(1, int(target_h))
    f_idx = 1 + ((int(frame_idx) - 1) % LUCINO_HAMMER_FRAMES) if frame_idx > 0 else 4
    cache_key = ("npc_lucino_hammer_4f", "e", th, th, "hammer", f_idx, False)
    cached = _FRAME_CACHE.get(cache_key)
    if cached is not None:
        return cached[0]
    if len(_FRAME_CACHE) >= _MAX_FRAME_CACHE:
        for old_k in list(_FRAME_CACHE.keys())[: _MAX_FRAME_CACHE // 4]:
            _FRAME_CACHE.pop(old_k, None)

    sw, sh = sheet.get_size()
    cell_w = max(1, sw // LUCINO_HAMMER_FRAMES)
    col = (f_idx - 1) % LUCINO_HAMMER_FRAMES
    cell = sheet.subsurface(pygame.Rect(col * cell_w, 0, cell_w, sh))
    tw = max(1, int(round(th * (cell_w / max(1.0, float(sh))))))
    fitted = pygame.transform.smoothscale(cell, (tw, th))
    _FRAME_CACHE[cache_key] = (fitted, 0)
    return fitted


def render_town_npc_frame(
    raw: pygame.Surface,
    sprite_key: str,
    cardinal_dir: str,
    max_w: int,
    max_h: int,
    *,
    anim_mode: str = "idle",  # "idle" | "walk" | "cheer"
    frame_idx: int = 0,
    flip_x: bool = False,
) -> tuple[pygame.Surface, int]:
    """Return a cached, scaled `(surface, foot_pad_px)` for a town NPC, patron, or Shannon the Hound.

    - Scales using the raw unpadded `(rw, rh)` aspect ratio so actors keep their exact authored heights!
    - `foot_pad_px` tells `TownRenderer` how many transparent bottom-padding pixels sit beneath the boots
      so every actor remains anchored flush on their cobblestone contact shadow.
    """
    mw, mh = max(1, int(max_w)), max(1, int(max_h))
    if anim_mode == "walk":
        f_idx = 1 + ((int(frame_idx) - 1) % TOWN_WALK_FRAMES) if frame_idx > 0 else 0
    elif anim_mode == "cheer":
        f_idx = 1 + ((int(frame_idx) - 1) % TOWN_CHEER_FRAMES) if frame_idx > 0 else 0
    else:
        anim_mode = "idle"
        f_idx = 1 + ((int(frame_idx) - 1) % TOWN_IDLE_FRAMES) if frame_idx > 0 else 0

    cache_key = (sprite_key, cardinal_dir, mw, mh, anim_mode, f_idx, bool(flip_x))
    cached = _FRAME_CACHE.get(cache_key)
    if cached is not None:
        return cached
    if len(_FRAME_CACHE) >= _MAX_FRAME_CACHE:
        # Evict oldest quarter instead of wiping the whole active village cache
        for old_k in list(_FRAME_CACHE.keys())[: _MAX_FRAME_CACHE // 4]:
            _FRAME_CACHE.pop(old_k, None)

    spec = TOWN_NPC_SPECS.get(sprite_key, _DEFAULT_SPEC)
    rw, rh = raw.get_size()
    if f_idx <= 0:
        composed = raw
        pad_bot = 0
    elif anim_mode == "walk":
        composed = _compose_walk_frame(raw, spec, f_idx, cardinal_dir)
        pad_bot = _PAD_BOT
    elif anim_mode == "cheer":
        composed = _compose_cheer_frame(raw, spec, f_idx, cardinal_dir)
        pad_bot = _PAD_BOT
    else:
        composed = _compose_idle_breath(raw, spec, f_idx)
        pad_bot = _PAD_BOT

    # Scale using the RAW sprite's aspect ratio so padding never shrinks the character!
    scale = min(mw / max(1, rw), mh / max(1, rh))
    cw, ch = composed.get_size()
    tw = max(1, int(round(cw * scale)))
    th = max(1, int(round(ch * scale)))
    fitted = pygame.transform.smoothscale(composed, (tw, th))
    if flip_x:
        fitted = pygame.transform.flip(fitted, True, False)
    foot_pad_px = int(round(pad_bot * scale))

    res = (fitted, foot_pad_px)
    _FRAME_CACHE[cache_key] = res
    return res
