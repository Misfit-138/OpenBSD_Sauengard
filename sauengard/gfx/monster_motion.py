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
