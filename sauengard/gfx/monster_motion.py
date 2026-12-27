"""Monster idle motion profiles & planted-foot breathing helpers for Sauengard.

Separates the 87-monster roster into three distinct, grimdark-authentic idle behaviors:
1. `float`    — True spectral/ethereal levitators (Wraith, Shadow, Specter, Specter King,
                Crimson Ghost): slow eerie hovering above the stone floor with an anchored shadow.
2. `hover`    — Winged airborne flyers (Winged Kobold, Harpy, Queen Wasp, Wyvern):
                brisker buoyant hover above the floor with an anchored ground shadow.
3. `grounded` — All other monsters (~78 heavy/legged foes, dragons, gargoyles, giants, undead):
                feet stay 100% planted on the dungeon stone (offset_y == 0) with a calm,
                weighty upper-chest breathing cycle that never lifts or slides their feet.

Designed cleanly so future combat animations (melee lunges, recoil flinches, spell-cast auras,
and player weapon-swing frames) can compose directly on top of `MonsterIdlePose`.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

import pygame


SPECTRAL_FLOATERS: frozenset[str] = frozenset(
    {
        "wraith",
        "shadow",
        "specter",
        "specterking",
        "crimsonghost",
    }
)

WINGED_HOVERERS: frozenset[str] = frozenset(
    {
        "wingedkobold",
        "harpy",
        "queenwasp",
        "wyvern",
    }
)


@dataclass(frozen=True)
class MonsterIdlePose:
    """Evaluated per-frame idle pose for a dungeon monster token."""

    profile: str  # "float", "hover", or "grounded"
    offset_y: int  # Whole-sprite vertical offset (ALWAYS 0 for grounded!)
    breath_px: int  # Upper-torso inhale rise in px (0..2 for grounded, 0 for float/hover)
    hover_shadow_scale: float  # Anchored ground-shadow scale (>0 only for float/hover)
    hover_shadow_alpha: int  # Anchored ground-shadow opacity (0 for grounded)


def _normalize_monster_token(raw: str) -> str:
    """Normalize a monster ID, display name, or sprite key into compact lowercase alphanumerics."""
    return "".join(ch for ch in (raw or "").lower() if ch.isalnum())


def motion_profile_for_monster(monster_or_key: Any) -> str:
    """Return 'float', 'hover', or 'grounded' for any MonsterInstance, monster_id, or sprite key."""
    candidates: list[str] = []
    if isinstance(monster_or_key, str):
        candidates.append(monster_or_key)
    else:
        mid = getattr(monster_or_key, "id", "")
        mname = getattr(monster_or_key, "name", "")
        if mid:
            candidates.append(str(mid))
        if mname:
            candidates.append(str(mname))

    for raw in candidates:
        norm = _normalize_monster_token(raw)
        if norm in SPECTRAL_FLOATERS:
            return "float"
        if norm in WINGED_HOVERERS:
            return "hover"
    return "grounded"


def sample_monster_idle_motion(
    profile: str,
    time_sec: float,
    *,
    phase_seed: float = 0.0,
    in_combat: bool = False,
    sprite_h: int = 64,
) -> MonsterIdlePose:
    """Evaluate smooth, deterministic idle pose for the given motion profile at `time_sec`."""
    if profile == "float":
        # Slow, eerie, weightless spectral levitation floating cleanly off the dungeon stone
        speed = 2.5 if in_combat else 2.0
        amp = 3.5 if in_combat else 3.0
        wave = math.sin(time_sec * speed + phase_seed)  # -1 (high) .. +1 (low)
        # Raised slightly above tile base (-3px baseline) so spectral foes truly hover
        offset_y = int(round(-3.5 + wave * amp))
        # Shadow narrows slightly as entity drifts higher, widens as it drifts lower
        sh_scale = 0.86 + 0.14 * wave
        sh_alpha = int(round(78 + 20 * wave))
        return MonsterIdlePose(
            profile="float",
            offset_y=offset_y,
            breath_px=0,
            hover_shadow_scale=sh_scale,
            hover_shadow_alpha=sh_alpha,
        )

    if profile == "hover":
        # Brisker winged hovering above the floor (Winged Kobold, Harpy, Queen Wasp, Wyvern)
        speed = 5.2 if in_combat else 4.3
        amp = 3.0 if in_combat else 2.6
        wave = math.sin(time_sec * speed + phase_seed)
        offset_y = int(round(-4.0 + wave * amp))
        sh_scale = 0.84 + 0.16 * wave
        sh_alpha = int(round(92 + 22 * wave))
        return MonsterIdlePose(
            profile="hover",
            offset_y=offset_y,
            breath_px=0,
            hover_shadow_scale=sh_scale,
            hover_shadow_alpha=sh_alpha,
        )

    # Grounded monsters: feet NEVER leave the stone floor (offset_y == 0 always)!
    # Slow, heavy upper-chest breathing cycle (weightier/slower for colossal monsters, slightly tenser in combat).
    is_large = sprite_h >= 84
    base_speed = 1.65 if is_large else 2.05
    speed = base_speed * (1.25 if in_combat else 1.0)
    # 0.0 (exhaled/resting) -> 1.0 (full inhale)
    breath_wave = 0.5 - 0.5 * math.cos(time_sec * speed + phase_seed)
    max_rise = 2 if is_large else 1
    if max_rise == 2:
        if breath_wave >= 0.78:
            breath_px = 2
        elif breath_wave >= 0.34:
            breath_px = 1
        else:
            breath_px = 0
    else:
        breath_px = 1 if breath_wave >= 0.50 else 0

    return MonsterIdlePose(
        profile="grounded",
        offset_y=0,
        breath_px=breath_px,
        hover_shadow_scale=0.0,
        hover_shadow_alpha=0,
    )


def apply_planted_breath(surf: pygame.Surface, breath_px: int) -> pygame.Surface:
    """Return a crisp breathing variant with feet 100% locked at the bottom and only upper torso rising.

    Pads height by `breath_px` at the top so:
    - Blitting at `sy + ts - out.get_height()` keeps the feet on the EXACT same stone pixel row!
    - The head/horns/weapon never clip against the top edge!
    - A small waist overlap band ensures zero seam gaps with zero scaling blur!
    """
    rise = int(breath_px)
    if rise <= 0:
        return surf

    w, h = surf.get_size()
    if h < 12:
        return surf

    out = pygame.Surface((w, h + rise), pygame.SRCALPHA)
    # Keep bottom ~38% (legs, boots, claws, tail base, ground contact) 100% planted at the bottom
    split_y = max(4, min(h - 4, int(round(h * 0.62))))

    # 1. Planted lower body (feet locked at y = h + rise - 1)
    lower_rect = pygame.Rect(0, split_y, w, h - split_y)
    out.blit(surf, (0, split_y + rise), lower_rect)

    # 2. Seamless waist bridge (covers the 1..2px stretch zone right at the diaphragm/waist)
    bridge_h = min(h - split_y, rise + 2)
    bridge_y = max(0, split_y - 1)
    for step in range(1, rise + 1):
        out.blit(surf, (0, bridge_y + step), pygame.Rect(0, bridge_y, w, bridge_h))

    # 3. Upper torso / chest / shoulders / head rises cleanly by `rise` pixels
    upper_rect = pygame.Rect(0, 0, w, split_y)
    out.blit(surf, (0, 0), upper_rect)
    return out


def apply_monster_combat_pose(
    surf: pygame.Surface,
    combat_pose: str,
    *,
    flip_x: bool = False,
) -> tuple[pygame.Surface, int, int]:
    """Synthesize a crisp monster combat pose (`windup`, `lunge`, `bite`, `tail_whip`, `slam_up`, `slam_down`, `hit_flash`).

    Returns `(posed_surface, extra_dx_px, extra_dy_px)` anchored cleanly to the sprite's foot baseline.
    `flip_x=False` faces viewer-right (forward lean is CW negative angle); `flip_x=True` faces viewer-left
    (forward lean is CCW positive angle).
    """
    pose = (combat_pose or "").strip()
    if not pose:
        return surf, 0, 0

    w, h = surf.get_size()
    if w < 8 or h < 8:
        return surf, 0, 0

    # `sign` = +1 when facing right (forward = CW negative), -1 when facing left (forward = CCW positive)
    sign = -1.0 if flip_x else 1.0

    if pose == "hit_flash":
        out = surf.copy()
        out.fill((255, 195, 195, 255), special_flags=pygame.BLEND_RGBA_MULT)
        # Bright crisp rim highlight via gentle additive boost
        rim = surf.copy()
        rim.fill((55, 28, 28, 0), special_flags=pygame.BLEND_RGBA_ADD)
        out.blit(rim, (0, 0), special_flags=pygame.BLEND_RGBA_MAX)
        return out, 0, 0

    if pose == "windup":
        # Coil back away from target, tensing muscles slightly downward
        comp_h = max(8, int(round(h * 0.95)))
        comp = pygame.transform.smoothscale(surf, (w, comp_h))
        rot = pygame.transform.rotozoom(comp, 8.0 * sign, 1.0)
        return rot, int(round(-3.0 * sign)), 2

    if pose == "lunge":
        # Aggressive forward weapon/claw lunge toward target
        rot = pygame.transform.rotozoom(surf, -11.5 * sign, 1.04)
        return rot, int(round(4.0 * sign)), 0

    if pose == "bite":
        # Predatory forward jaw snap: stretched forward & leaning boldly into the chomp
        stretch_w = max(8, int(round(w * 1.07)))
        stretched = pygame.transform.smoothscale(surf, (stretch_w, h))
        rot = pygame.transform.rotozoom(stretched, -14.0 * sign, 1.02)
        return rot, int(round(5.0 * sign)), 1

    if pose == "tail_whip":
        # Whipping body pivot that snaps the hindquarters/tail through the arc
        rot = pygame.transform.rotozoom(surf, 12.5 * sign, 1.03)
        return rot, int(round(3.0 * sign)), 0

    if pose == "slam_up":
        # Heavy menacing rear-up / jump lift before slamming down
        tall_h = max(8, int(round(h * 1.06)))
        lifted = pygame.transform.smoothscale(surf, (w, tall_h))
        rot = pygame.transform.rotozoom(lifted, 6.5 * sign, 1.0)
        return rot, int(round(-2.0 * sign)), -7

    if pose == "slam_down":
        # Heavy ground-shaking slam squash on impact
        sq_w = max(8, int(round(w * 1.09)))
        sq_h = max(8, int(round(h * 0.90)))
        squashed = pygame.transform.smoothscale(surf, (sq_w, sq_h))
        rot = pygame.transform.rotozoom(squashed, -6.0 * sign, 1.0)
        return rot, int(round(3.0 * sign)), 3

    if pose in ("cast_windup", "cast_arcane"):
        # Arcane / quantum / status channeling: subtle levitation lift + eerie violet-cyan silhouette aura
        out = pygame.Surface((w + 8, h + 8), pygame.SRCALPHA)
        halo = surf.copy()
        halo.fill((0, 0, 0, 255), special_flags=pygame.BLEND_RGBA_MULT)
        halo.fill((175, 115, 255, 0), special_flags=pygame.BLEND_RGBA_ADD)
        halo.set_alpha(75 if pose == "cast_windup" else 98)
        for ox, oy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
            out.blit(halo, (4 + ox, 4 + oy))
        out.blit(surf, (4, 4))
        return out, int(round(-2.0 * sign)) if pose == "cast_windup" else 0, -2 if pose == "cast_windup" else -4

    if pose == "breath_rear":
        # Dragon / elemental beast rearing up & drawing breath back before unleashing cone
        tall_h = max(8, int(round(h * 1.05)))
        lifted = pygame.transform.smoothscale(surf, (w, tall_h))
        rot = pygame.transform.rotozoom(lifted, 7.5 * sign, 1.0)
        return rot, int(round(-3.0 * sign)), -5

    if pose == "breath_blast":
        # Dragon / elemental beast lunging head forward while roaring out breath weapon
        wide_w = max(8, int(round(w * 1.05)))
        stretched = pygame.transform.smoothscale(surf, (wide_w, h))
        rot = pygame.transform.rotozoom(stretched, -8.5 * sign, 1.02)
        return rot, int(round(4.0 * sign)), 0

    return surf, 0, 0

