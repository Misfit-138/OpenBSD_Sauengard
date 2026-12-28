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


# ---------------------------------------------------------------------------
# Wave 3: Archetype-Specific Grimdark Monster Death Collapses
# ---------------------------------------------------------------------------

DEATH_PROFILES: tuple[str, ...] = (
    "shatter_bones",
    "spectral_dissolve",
    "arcane_implode",
    "colossal_topple",
    "ichor_burst",
    "warrior_fall",
)


def death_profile_for_monster(monster_or_key: Any) -> str:
    """Classify any of Sauengard's 87 monsters into its signature death-collapse archetype."""
    if isinstance(monster_or_key, str):
        key = monster_or_key.lower()
    else:
        mid = str(getattr(monster_or_key, "id", "") or "")
        mname = str(getattr(monster_or_key, "name", "") or "")
        key = f"{mid} {mname}".lower()

    # 1. Skeletal undead — brittle bone-shard shatter & clattering skull/rib fragments
    if any(k in key for k in ("skeleton", "skeletal")):
        return "shatter_bones"

    # 2. Incorporeal / spectral spirits & ghostly kings — vertical stretch & rising soul-mist unraveling
    if any(
        k in key
        for k in (
            "specter",
            "spectre",
            "wraith",
            "shadow",
            "crimson_ghost",
            "crimsonghost",
            "crimson ghost",
            "morbid_king",
            "morbidking",
            "morbid king",
            "doppelganger",
            "wrathful",
        )
    ):
        return "spectral_dissolve"

    # 3. Arcane casters, Quantum bosses, & electric constructs — inward Quantum implosion + shock ring
    if any(
        k in key
        for k in (
            "jannbrielle",
            "wickedqueen",
            "wicked queen",
            "quantum",
            "mentor",
            "manipulator",
            "cultist",
            "cult_fanatic",
            "cultfanatic",
            "cult fanatic",
            "chaos",
            "apocryphage",
            "bolt_thrower",
            "boltthrower",
            "bolt thrower",
        )
    ):
        return "arcane_implode"

    # 4. Dragons, wyrms, giants, titans, stone & hulking brutes — heavy topple / beast slump + stone dust quake
    if any(
        k in key
        for k in (
            "dragon",
            "wyvern",
            "wyrm",
            "giant",
            "cyclops",
            "ogre",
            "minotaur",
            "troll",
            "behemoth",
            "gojira",
            "leviathan",
            "reptoranicus",
            "gargoyle",
        )
    ):
        return "colossal_topple"

    # 5. Arachnids, wasps, fleshy undead & blood-butchers — slumping collapse + corrupted ichor splatter
    if any(
        k in key
        for k in (
            "widow",
            "wasp",
            "spider",
            "stalker",
            "zombie",
            "ghoul",
            "mummy",
            "necrophag",
            "corpsegrinder",
            "corpse grinder",
        )
    ):
        return "ichor_burst"

    # 6. Armed warriors, skirmishers, humanoids & armored knights — articulated biped collapse
    return "warrior_fall"


_NON_BIPED_TOKENS: tuple[str, ...] = (
    "dragon",
    "wyvern",
    "wyrm",
    "gojira",
    "leviathan",
    "reptoranicus",
    "widow",
    "wasp",
    "spider",
    "slime",
    "ooze",
    "blob",
    "wraith",
    "shadow",
    "specter",
    "spectre",
    "crimsonghost",
    "crimson ghost",
    "crimson_ghost",
)


def is_biped_monster(monster_or_key: Any) -> bool:
    """Return True if the monster has an upright bipedal body plan suited to waist/knee collapse.

    Quadrupeds, dragons, wyrms, arachnids, wasps, slimes, and incorporeal floaters return False
    so they never awkwardly 'bend at a human waist' during death animations.
    """
    if isinstance(monster_or_key, str):
        key = monster_or_key.lower()
    else:
        mid = str(getattr(monster_or_key, "id", "") or "")
        mname = str(getattr(monster_or_key, "name", "") or "")
        key = f"{mid} {mname}".lower()
    return not any(tok in key for tok in _NON_BIPED_TOKENS)


_SHADOW_STRIP_CACHE: dict[int, tuple[pygame.Surface, pygame.Surface]] = {}
_BIPED_SLICE_CACHE: dict[tuple[int, int], tuple[pygame.Surface, dict[str, Any]]] = {}


def strip_baked_ground_shadow(surf: pygame.Surface) -> pygame.Surface:
    """Remove the baked-in dark semi-transparent floor oval under a monster's feet.

    Used during death collapses/topples so a creature's ground shadow never rotates
    through the air in an awkward arc along with its falling body.
    """
    key = id(surf)
    cached = _SHADOW_STRIP_CACHE.get(key)
    if cached is not None and cached[0] is surf:
        return cached[1]

    out = surf.copy()
    w, h = out.get_size()
    if w >= 4 and h >= 4:
        y0 = int(h * 0.66)
        y1 = int(h * 0.72)
        out.lock()
        try:
            for y in range(y0, h):
                for x in range(w):
                    r, g, b, a = out.get_at((x, y))
                    if a == 0 or a >= 238:
                        continue
                    mx = max(r, g, b)
                    if mx <= 18:
                        out.set_at((x, y), (0, 0, 0, 0))
                    elif y >= y1 and a < 230 and mx <= 32 and (mx - min(r, g, b)) <= 8:
                        out.set_at((x, y), (0, 0, 0, 0))
        finally:
            out.unlock()

    if len(_SHADOW_STRIP_CACHE) >= 64:
        _SHADOW_STRIP_CACHE.clear()
    _SHADOW_STRIP_CACHE[key] = (surf, out)
    return out


def _draw_dynamic_ground_shadow(
    surface: pygame.Surface,
    cx: int,
    cy: int,
    rx: int,
    ry: int,
    alpha: int,
) -> None:
    """Draw a soft, feathered floor-pinned elliptical shadow on the dungeon flagstones."""
    a = max(0, min(255, int(alpha)))
    if a <= 3 or rx < 3 or ry < 2:
        return
    pad = 4
    sw = rx * 2 + pad * 2
    sh = ry * 2 + pad * 2
    ov = pygame.Surface((sw, sh), pygame.SRCALPHA)
    # Soft 3-ring penumbra -> umbra falloff matching the dungeon's dark cool-slate stone shadows
    pygame.draw.ellipse(ov, (6, 5, 10, int(a * 0.32)), (pad, pad, rx * 2, ry * 2))
    irx = max(2, int(round(rx * 0.76)))
    iry = max(2, int(round(ry * 0.74)))
    pygame.draw.ellipse(ov, (5, 4, 9, int(a * 0.44)), (sw // 2 - irx, sh // 2 - iry, irx * 2, iry * 2))
    crx = max(2, int(round(rx * 0.48)))
    cry = max(1, int(round(ry * 0.48)))
    pygame.draw.ellipse(ov, (4, 3, 7, int(a * 0.48)), (sw // 2 - crx, sh // 2 - cry, crx * 2, cry * 2))
    surface.blit(ov, (cx - sw // 2, cy - sh // 2))


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    """Smooth Hermite interpolation returning 0..1 across [edge0, edge1]."""
    if edge1 <= edge0:
        return 1.0 if x >= edge1 else 0.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def _feather_slice_edges(seg: pygame.Surface, *, top_feather: int = 0, bot_feather: int = 0) -> pygame.Surface:
    """Softly feather the inner overlap band of a sliced body segment so hip/knee joints show zero harsh seam."""
    w, h = seg.get_size()
    if w <= 0 or h <= 0 or (top_feather <= 0 and bot_feather <= 0):
        return seg
    out = seg.copy()
    out.lock()
    try:
        if top_feather > 0:
            lim = min(h, top_feather)
            for row in range(lim):
                factor = (row + 0.5) / float(lim)
                for x in range(w):
                    r, g, b, a = out.get_at((x, row))
                    if a > 0:
                        out.set_at((x, row), (r, g, b, int(round(a * factor))))
        if bot_feather > 0:
            lim = min(h, bot_feather)
            for i in range(lim):
                row = h - 1 - i
                factor = (i + 0.5) / float(lim)
                for x in range(w):
                    r, g, b, a = out.get_at((x, row))
                    if a > 0:
                        out.set_at((x, row), (r, g, b, int(round(a * factor))))
    finally:
        out.unlock()
    return out


def slice_biped_segments(clean_tok: pygame.Surface, *, segments: int = 2) -> dict[str, Any]:
    """Slice a shadow-stripped biped sprite into 2 or 3 overlapping horizontal anatomical segments.

    Measures opaque bounds (`min_alpha=24`) so empty top/bottom padding never skews joint heights:
    - 2-segment (standard bipeds, opaque_h < 70px): `lower` (legs/hips) + `upper` (torso/head)
      with a soft-feathered waist overlap around ~57% down the visible height.
    - 3-segment (tall giant bipeds, opaque_h >= 70px): `shin` (feet/shins) + `thigh` (knees/hips)
      + `upper` (torso/head) with feathered overlaps at both knee (~78%) and waist (~54%).
    """
    seg_mode = 3 if segments >= 3 else 2
    cache_key = (id(clean_tok), seg_mode)
    cached = _BIPED_SLICE_CACHE.get(cache_key)
    if cached is not None and cached[0] is clean_tok:
        return cached[1]

    w, h = clean_tok.get_size()
    bb = clean_tok.get_bounding_rect(min_alpha=24)
    if bb.width < 4 or bb.height < 12:
        bb = pygame.Rect(0, 0, w, h)
    top_y = bb.top
    bot_y = bb.bottom
    vis_h = max(12, bot_y - top_y)
    cx = float(bb.centerx)

    ov = max(3, min(8, int(round(vis_h * 0.055))))

    if seg_mode == 2:
        hip_y = max(top_y + 4, min(bot_y - 4, top_y + int(round(vis_h * 0.57))))
        lo_y0 = max(0, hip_y - ov)
        lo_h = max(2, bot_y - lo_y0)
        up_y1 = min(h, hip_y + ov)
        up_h = max(2, up_y1 - top_y)

        lower_raw = clean_tok.subsurface(pygame.Rect(0, lo_y0, w, lo_h)).copy()
        upper_raw = clean_tok.subsurface(pygame.Rect(0, top_y, w, up_h)).copy()
        lower = _feather_slice_edges(lower_raw, top_feather=min(ov, lo_h // 3))
        upper = _feather_slice_edges(upper_raw, bot_feather=min(ov, up_h // 3))

        data = {
            "mode": 2,
            "vis_h": vis_h,
            "vis_w": max(8, bb.width),
            "cx": cx,
            "lower": lower,
            "lower_foot": (cx, float(bot_y - lo_y0)),
            "lower_hip": (cx, float(hip_y - lo_y0)),
            "upper": upper,
            "upper_hip": (cx, float(hip_y - top_y)),
        }
    else:
        hip_y = max(top_y + 6, min(bot_y - 10, top_y + int(round(vis_h * 0.53))))
        knee_y = max(hip_y + 6, min(bot_y - 4, top_y + int(round(vis_h * 0.77))))

        sh_y0 = max(0, knee_y - ov)
        sh_h = max(2, bot_y - sh_y0)
        th_y0 = max(0, hip_y - ov)
        th_y1 = min(h, knee_y + ov)
        th_h = max(2, th_y1 - th_y0)
        up_y1 = min(h, hip_y + ov)
        up_h = max(2, up_y1 - top_y)

        shin = _feather_slice_edges(
            clean_tok.subsurface(pygame.Rect(0, sh_y0, w, sh_h)).copy(),
            top_feather=min(ov, sh_h // 3),
        )
        thigh = _feather_slice_edges(
            clean_tok.subsurface(pygame.Rect(0, th_y0, w, th_h)).copy(),
            top_feather=min(ov, th_h // 3),
            bot_feather=min(ov, th_h // 3),
        )
        upper = _feather_slice_edges(
            clean_tok.subsurface(pygame.Rect(0, top_y, w, up_h)).copy(),
            bot_feather=min(ov, up_h // 3),
        )

        data = {
            "mode": 3,
            "vis_h": vis_h,
            "vis_w": max(8, bb.width),
            "cx": cx,
            "shin": shin,
            "shin_foot": (cx, float(bot_y - sh_y0)),
            "shin_knee": (cx, float(knee_y - sh_y0)),
            "thigh": thigh,
            "thigh_knee": (cx, float(knee_y - th_y0)),
            "thigh_hip": (cx, float(hip_y - th_y0)),
            "upper": upper,
            "upper_hip": (cx, float(hip_y - top_y)),
        }

    if len(_BIPED_SLICE_CACHE) >= 96:
        _BIPED_SLICE_CACHE.clear()
    _BIPED_SLICE_CACHE[cache_key] = (clean_tok, data)
    return data


def _rotate_screen_vec(vx: float, vy: float, angle_deg: float) -> tuple[float, float]:
    """Rotate a 2D screen-space vector (+y down) matching pygame.transform.rotozoom(angle_deg)."""
    rad = math.radians(angle_deg)
    ca = math.cos(rad)
    sa = math.sin(rad)
    return (vx * ca + vy * sa, -vx * sa + vy * ca)


def _prepare_pivoted_segment(
    seg: pygame.Surface,
    local_pivot: tuple[float, float],
    world_pivot: tuple[float, float],
    *,
    angle_deg: float = 0.0,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    local_child: tuple[float, float] | None = None,
) -> tuple[pygame.Surface, int, int, tuple[float, float] | None]:
    """Scale & rotate a body segment around `local_pivot` placed at `world_pivot`.

    Returns `(transformed_surface, blit_x, blit_y, world_child_pos)` so chained joints
    (foot -> knee -> hip -> torso) stay mathematically locked with zero drift or separation.
    """
    sw, sh = seg.get_size()
    sx = max(0.25, float(scale_x))
    sy = max(0.20, float(scale_y))
    if abs(sx - 1.0) > 0.004 or abs(sy - 1.0) > 0.004:
        nw = max(2, int(round(sw * sx)))
        nh = max(2, int(round(sh * sy)))
        work = pygame.transform.smoothscale(seg, (nw, nh))
        px = local_pivot[0] * (nw / float(max(1, sw)))
        py = local_pivot[1] * (nh / float(max(1, sh)))
        c_loc = (
            (local_child[0] * (nw / float(max(1, sw))), local_child[1] * (nh / float(max(1, sh))))
            if local_child is not None
            else None
        )
    else:
        work = seg
        nw, nh = sw, sh
        px, py = local_pivot
        c_loc = local_child

    if abs(angle_deg) > 0.05:
        rot = pygame.transform.rotozoom(work, angle_deg, 1.0)
    else:
        rot = work.copy()

    # Vector from unrotated center to pivot -> rotated in screen space
    vx = px - nw * 0.5
    vy = py - nh * 0.5
    rvx, rvy = _rotate_screen_vec(vx, vy, angle_deg)
    center_x = world_pivot[0] - rvx
    center_y = world_pivot[1] - rvy
    blit_x = int(round(center_x - rot.get_width() * 0.5))
    blit_y = int(round(center_y - rot.get_height() * 0.5))

    world_child: tuple[float, float] | None = None
    if c_loc is not None:
        cvx = c_loc[0] - px
        cvy = c_loc[1] - py
        rcx, rcy = _rotate_screen_vec(cvx, cvy, angle_deg)
        world_child = (world_pivot[0] + rcx, world_pivot[1] + rcy)

    return rot, blit_x, blit_y, world_child


def _death_variation(death_seed: int, flip_x: bool) -> dict[str, float]:
    """Compute deterministic per-kill fall variation (direction, bend angles, slide, buckle).

    `death_seed == 0` preserves a clean away-from-hero fall (backwards-compatible default).
    Non-zero seeds vary fall direction (~75% knocked back away from the strike, ~25% limp
    forward crumple), waist-bend angle (+/-7 deg), leg fold (+/-8 deg), and 2..4px slide.
    """
    away_dir = 1.0 if flip_x else -1.0
    if death_seed == 0:
        return {
            "fall_dir": away_dir,
            "torso_jitter": 0.0,
            "leg_jitter": 0.0,
            "slide_px": 3.0,
            "stagger_mul": 1.0,
        }
    # Deterministic avalanche hash -> 4 independent 0..1 floats
    h = (int(death_seed) * 2654435761) & 0xFFFFFFFF
    h ^= (h >> 16)
    u0 = ((h & 0xFF) / 255.0)
    u1 = (((h >> 8) & 0xFF) / 255.0)
    u2 = (((h >> 16) & 0xFF) / 255.0)
    u3 = (((h >> 24) & 0xFF) / 255.0)
    fall_dir = away_dir if u0 < 0.75 else -away_dir
    return {
        "fall_dir": fall_dir,
        "torso_jitter": (u1 * 2.0 - 1.0) * 7.5,
        "leg_jitter": (u2 * 2.0 - 1.0) * 8.0,
        "slide_px": 2.0 + u3 * 2.2,
        "stagger_mul": 0.8 + u1 * 0.45,
    }


def _render_biped_collapse(
    surface: pygame.Surface,
    clean_tok: pygame.Surface,
    *,
    u: float,
    anchor_cx: int,
    anchor_bot: int,
    base_sh_rx: int,
    base_sh_ry: int,
    base_sh_y: int,
    flip_x: bool,
    heavy: bool,
    death_seed: int,
) -> None:
    """Render an articulated 2-segment or 3-segment gravity-driven biped collapse.

    Phases (over active motion `c = min(1.0, u / 0.80)`, with smooth tail fade across `u = 0.72..1.00`):
      1. Initial Buckle (0%..25%): knees/legs squash downward first with subtle stagger & limp head-dip.
      2. Waist Fold & Gravity Fall (20%..80%): upper torso folds ahead of the legs under cubic-like
         gravity (`t^2.65`) while legs crumple underneath at a shallower angle — zero stiff chess-piece tip.
      3. Dead-Weight Impact & Settle (80%..100%): vertical impact flatten, critically damped heavy thud
         (no cartoony bounce), 2..4px momentum slide, dynamic floor shadow, and ground dust/debris puff.
    """
    var = _death_variation(death_seed, flip_x)
    fall_dir = var["fall_dir"]

    bb_raw = clean_tok.get_bounding_rect(min_alpha=24)
    vis_h = max(12, bb_raw.height if bb_raw.height > 0 else clean_tok.get_height())
    # Hybrid slicing: tall giant bipeds (>= 70px opaque height) get 3-segment knee+hip articulation;
    # smaller humanoids (< 70px) get crisp 2-segment hip articulation to preserve pixel clarity.
    seg_count = 3 if vis_h >= 70 else 2
    segs = slice_biped_segments(clean_tok, segments=seg_count)

    # Active physical collapse finishes at u = 0.80 (~0.52..0.62s), then fades out smoothly (keeping current fade!)
    c = min(1.0, u / 0.80)
    fade_start = 0.68 if heavy else 0.64
    fade_a = 255 if u < fade_start else int(round(255.0 * (max(0.0, 1.0 - (u - fade_start) / (1.0 - fade_start)) ** 1.35)))

    # Phase 1: Initial Buckle (0.00 .. 0.25) — knees buckle downward with slight stagger before tipping
    buckle = _smoothstep(0.0, 0.25, c)
    # Phase 2: Waist Fold & Gravity Fall (0.20 .. 0.80) — overlapping end of buckle!
    fall_t = max(0.0, min(1.0, (c - 0.20) / 0.60))
    g_torso = fall_t ** (2.75 if heavy else 2.55)  # Strong ease-in gravity acceleration
    g_legs = fall_t ** (2.25 if heavy else 2.05)   # Legs crumple slightly behind the waist fold
    # Phase 3: Dead-Weight Impact & Settle (0.80 .. 1.00) — flatten + critically damped heavy thud + slide
    settle_t = max(0.0, min(1.0, (c - 0.80) / 0.20))
    # Critically damped impact squash (peaks at contact, decays smoothly to rest with zero rubber bounce!)
    imp_pulse = math.sin(settle_t * math.pi) * math.exp(-3.4 * settle_t) if settle_t > 0.0 else 0.0
    slide_ease = 1.0 - (1.0 - settle_t) ** 2 if settle_t > 0.0 else 0.0

    # Foot pivot starts on the sprite's exact standing boot pixel row (zero pop from Phase 0!),
    # then settles smoothly flush onto the tile's stone ground plane (`anchor_bot - 2`) as the body falls.
    bottom_pad = max(0, clean_tok.get_height() - (bb_raw.bottom if bb_raw.height > 0 else clean_tok.get_height()))
    standing_foot_y = float(anchor_bot - bottom_pad)
    settled_ground_y = float(anchor_bot - 2)
    stagger_x = fall_dir * (3.2 if heavy else 2.4) * var["stagger_mul"] * math.sin(buckle * math.pi * 0.85) * (1.0 - g_legs * 0.5)
    slide_px = fall_dir * (var["slide_px"] * (1.25 if heavy else 1.0)) * slide_ease
    # Feet stay planted under the hit (zero unnatural backward slide toward the attacker), carrying slightly in fall_dir
    foot_x = float(anchor_cx) + fall_dir * (vis_h * 0.04) * g_legs + stagger_x + slide_px
    ground_y = standing_foot_y * (1.0 - g_legs) + settled_ground_y * g_legs
    # Impact compress pushes body ~1.5..2px firmly into the flagstones on dead-weight hit
    thud_dy = imp_pulse * (2.5 if heavy else 1.8)

    # Final target angles (signed so positive fall_dir (+1 = right) rotates CW = negative pygame degrees!)
    torso_target = (88.0 if heavy else 86.0) + var["torso_jitter"]
    leg_target = (46.0 if heavy else 44.0) + var["leg_jitter"]

    # Torso starts with a slight limp dip during buckle (6..9 deg) before gravity snaps it to the floor
    torso_deg = -fall_dir * (7.5 * buckle * (1.0 - g_torso * 0.4) + torso_target * g_torso)
    # Impact flatten squashes the fallen torso perpendicular to the floor (along its local width when horizontal!)
    torso_imp_sx = 1.0 - imp_pulse * (0.13 if heavy else 0.10)
    torso_imp_sy = 1.0 + imp_pulse * (0.06 if heavy else 0.05)

    # Build articulated segment sprites into a local scratch buffer so we can clamp to ground plane cleanly
    # and compute the exact composite bounding box for the floor-pinned dynamic shadow!
    comp_w = max(240, int(vis_h * 3.0))
    comp_h = max(220, int(vis_h * 2.5))
    comp = pygame.Surface((comp_w, comp_h), pygame.SRCALPHA)
    ccx = comp_w // 2
    cbot = int(comp_h * 0.72)

    local_foot_x = ccx + (foot_x - anchor_cx)
    local_foot_y = float(cbot) + thud_dy

    if segs["mode"] == 3:
        # --- 3-SEGMENT GIANT BIPED: Shins drop to knees -> Thighs crumple -> Torso jackknifes to floor ---
        shin_deg = -fall_dir * ((52.0 + var["leg_jitter"] * 0.7) * g_legs)
        thigh_deg = -fall_dir * ((24.0 + var["leg_jitter"] * 0.5) * g_legs)
        # Knees buckle downward vertically during Phase 1 before folding
        shin_sy = 1.0 - 0.18 * buckle * (1.0 - 0.35 * g_legs) - 0.06 * imp_pulse
        shin_sx = 1.0 + 0.06 * buckle
        thigh_sy = 1.0 - 0.22 * buckle * (1.0 - 0.20 * g_legs) - 0.08 * imp_pulse
        thigh_sx = 1.0 + 0.08 * buckle

        shin_rot, sx, sy, world_knee = _prepare_pivoted_segment(
            segs["shin"],
            segs["shin_foot"],
            (local_foot_x, local_foot_y),
            angle_deg=shin_deg,
            scale_x=shin_sx,
            scale_y=shin_sy,
            local_child=segs["shin_knee"],
        )
        assert world_knee is not None
        # Pull knee slightly down toward ground plane as legs crumple under full body weight
        knee_x, knee_y = world_knee
        knee_y = knee_y * (1.0 - 0.35 * g_legs) + (local_foot_y - 4.0) * (0.35 * g_legs)

        thigh_rot, tx, ty, world_hip = _prepare_pivoted_segment(
            segs["thigh"],
            segs["thigh_knee"],
            (knee_x, knee_y),
            angle_deg=thigh_deg,
            scale_x=thigh_sx,
            scale_y=thigh_sy,
            local_child=segs["thigh_hip"],
        )
        assert world_hip is not None
        hip_x, hip_y = world_hip
        # Pull hip smoothly down onto the stone plane so the corpse lies flat, never hovering!
        hip_rest_y = local_foot_y - max(6.0, vis_h * 0.10)
        hip_y = hip_y * (1.0 - 0.62 * g_torso) + hip_rest_y * (0.62 * g_torso)
        hip_x += fall_dir * (vis_h * 0.05) * g_torso

        upper_rot, ux, uy, _ = _prepare_pivoted_segment(
            segs["upper"],
            segs["upper_hip"],
            (hip_x, hip_y),
            angle_deg=torso_deg,
            scale_x=torso_imp_sx,
            scale_y=torso_imp_sy,
        )
        # Painter's order: shins behind thighs, upper torso cleanly overlapping hip joint on top
        comp.blit(shin_rot, (sx, sy))
        comp.blit(thigh_rot, (tx, ty))
        comp.blit(upper_rot, (ux, uy))
        impact_local_x = hip_x + fall_dir * (vis_h * 0.36)
    else:
        # --- 2-SEGMENT STANDARD BIPED: Lower body buckles & folds -> Upper torso jackknifes ahead ---
        leg_deg = -fall_dir * (leg_target * g_legs)
        leg_sy = 1.0 - 0.24 * buckle * (1.0 - 0.15 * g_legs) - 0.08 * imp_pulse
        leg_sx = 1.0 + 0.07 * buckle

        lower_rot, lx, ly, world_hip = _prepare_pivoted_segment(
            segs["lower"],
            segs["lower_foot"],
            (local_foot_x, local_foot_y),
            angle_deg=leg_deg,
            scale_x=leg_sx,
            scale_y=leg_sy,
            local_child=segs["lower_hip"],
        )
        assert world_hip is not None
        hip_x, hip_y = world_hip
        hip_rest_y = local_foot_y - max(5.0, vis_h * 0.11)
        hip_y = hip_y * (1.0 - 0.58 * g_torso) + hip_rest_y * (0.58 * g_torso)
        hip_x += fall_dir * (vis_h * 0.05) * g_torso

        upper_rot, ux, uy, _ = _prepare_pivoted_segment(
            segs["upper"],
            segs["upper_hip"],
            (hip_x, hip_y),
            angle_deg=torso_deg,
            scale_x=torso_imp_sx,
            scale_y=torso_imp_sy,
        )
        comp.blit(lower_rot, (lx, ly))
        comp.blit(upper_rot, (ux, uy))
        impact_local_x = hip_x + fall_dir * (vis_h * 0.34)

    # Ground-plane clamping: guarantee the lowest opaque pixel of the collapsed body NEVER drops awkwardly
    # below the tile ground plane OR hovers above it after impact!
    cbb = comp.get_bounding_rect(min_alpha=24)
    y_adjust = 0.0
    if cbb.height > 0:
        max_bot = cbot + (3 if heavy else 2)
        if cbb.bottom > max_bot:
            y_adjust = float(max_bot - cbb.bottom)
        elif g_torso > 0.65 and cbb.bottom < cbot - 1:
            # Settle any tiny residual gap onto the flagstones as the torso lands
            pull = _smoothstep(0.65, 1.0, g_torso)
            y_adjust = float(cbot - cbb.bottom) * pull

    blit_cx = anchor_cx - ccx
    blit_cy = int(round(ground_y - cbot + y_adjust))

    # Dynamic floor-pinned shadow tracks the exact collapsed silhouette span and fades cleanly with it!
    if fade_a > 4:
        g_sh = max(g_legs, g_torso)
        if cbb.width > 0 and cbb.height > 0:
            sh_cx = blit_cx + cbb.centerx + int(round(fall_dir * g_sh * 3.0))
            sh_cy = int(round(base_sh_y * (1.0 - g_sh) + (blit_cy + cbb.bottom - 2) * g_sh))
            sh_rx = max(base_sh_rx, int(round(base_sh_rx * (1.0 - g_sh) + (cbb.width * 0.48) * g_sh)))
        else:
            sh_cx = anchor_cx + int(round(fall_dir * g_sh * (vis_h * 0.28)))
            sh_cy = base_sh_y
            sh_rx = int(round(base_sh_rx + g_sh * max(6.0, vis_h * 0.38 - base_sh_rx)))
        sh_ry = int(round(base_sh_ry * (1.0 + g_sh * (0.22 if heavy else 0.16))))
        sh_alpha = int(round((152.0 + 44.0 * g_sh) * ((fade_a / 255.0) ** 1.25)))
        _draw_dynamic_ground_shadow(surface, sh_cx, sh_cy, sh_rx, sh_ry, sh_alpha)

        if fade_a < 255:
            comp.set_alpha(max(0, fade_a))
        surface.blit(comp, (blit_cx, blit_cy))

    # Soft painterly ground-contact dust cloud & stone-debris specks right when the upper torso slams the floor (c >= 0.79)!
    if c >= 0.79:
        du = min(1.0, (u - 0.63) / 0.37)
        if du > 0.0:
            da = int(round((185 if heavy else 145) * ((1.0 - du) ** 1.15)))
            ov = pygame.Surface((220, 220), pygame.SRCALPHA)
            ocx, ocy = 110, 148
            imp_x = ocx + int(round(impact_local_x - ccx))
            # Soft filled ground-haze plume (zero harsh wireframe outline!)
            rx = int(round((14 if heavy else 10) + du * (36 if heavy else 20)))
            ry = int(round((5 if heavy else 3) + du * (12 if heavy else 7)))
            pygame.draw.ellipse(ov, (168, 154, 134, max(0, int(da * 0.26))), (imp_x - rx, ocy - ry, rx * 2, ry * 2))
            n_puffs = 9 if heavy else 6
            for k in range(n_puffs):
                spread = ((k - (n_puffs - 1) * 0.5) / max(1.0, (n_puffs - 1) * 0.5))
                px = imp_x + int(round(spread * ((14 if heavy else 8) + du * (26 if heavy else 16)) + fall_dir * du * 6.0))
                py = ocy - int(round(2 + du * ((15 if heavy else 9) + (k % 3) * 4)))
                pr = int((5 if heavy else 3) + du * (6 if heavy else 3))
                pygame.draw.circle(ov, (152, 142, 126, max(0, int(da * 0.42))), (px, py), pr)
                if k % 2 == 0:
                    # Tiny stone-debris grit speck hopping off the flagstones
                    gx = imp_x + int(round(spread * (10 + du * (30 if heavy else 18)) + fall_dir * du * 9.0))
                    gy = ocy - int(round(max(0.0, math.sin(du * math.pi) * (10 if heavy else 6))))
                    pygame.draw.circle(ov, (198, 184, 158, max(0, int(da * 0.80))), (gx, gy), 1 if not heavy else 2)
            surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


def _render_beast_slump_collapse(
    surface: pygame.Surface,
    clean_tok: pygame.Surface,
    *,
    u: float,
    anchor_cx: int,
    anchor_bot: int,
    base_sh_rx: int,
    base_sh_ry: int,
    base_sh_y: int,
    flip_x: bool,
    death_seed: int,
) -> None:
    """Render a non-biped colossal beast slump-and-slam (Dragons, Wyvern, Deep Wyrm, Gojira, Leviathan).

    Avoids bending quadrupeds/serpents at a human waist or tipping them stiffly like chess pieces:
    haunches buckle wide, massive bulk drops under gravity straight into the flagstones with a slight
    head/neck sag, critically damped dead-weight squash, short skid, and billowing stone-rubble dust.
    """
    var = _death_variation(death_seed, flip_x)
    fall_dir = var["fall_dir"]
    w, h = clean_tok.get_size()
    bb_raw = clean_tok.get_bounding_rect(min_alpha=24)
    vis_h = max(16, bb_raw.height if bb_raw.height > 0 else h)
    bottom_pad = max(0, h - (bb_raw.bottom if bb_raw.height > 0 else h))

    c = min(1.0, u / 0.80)
    fade_a = 255 if u < 0.68 else int(round(255.0 * (max(0.0, 1.0 - (u - 0.68) / 0.32) ** 1.35)))

    buckle = _smoothstep(0.0, 0.25, c)
    fall_t = max(0.0, min(1.0, (c - 0.20) / 0.60))
    g = fall_t ** 2.65
    settle_t = max(0.0, min(1.0, (c - 0.80) / 0.20))
    imp_pulse = math.sin(settle_t * math.pi) * math.exp(-3.4 * settle_t) if settle_t > 0.0 else 0.0
    slide_ease = 1.0 - (1.0 - settle_t) ** 2 if settle_t > 0.0 else 0.0

    # Haunches splay outward and bulk compresses heavily onto the stone floor with slight neck/flank sag
    scale_x = 1.0 + 0.05 * buckle + 0.20 * g + 0.08 * imp_pulse
    scale_y = 1.0 - 0.12 * buckle - 0.42 * g - 0.10 * imp_pulse
    pitch_deg = -fall_dir * (18.0 + var["torso_jitter"] * 0.6) * g
    shift_x = fall_dir * (vis_h * 0.12 * g + var["slide_px"] * 1.15 * slide_ease)
    ground_y = float(anchor_bot - bottom_pad) * (1.0 - g) + float(anchor_bot - 2) * g

    if fade_a > 4:
        nw = max(6, int(round(w * scale_x)))
        nh = max(6, int(round(h * max(0.32, scale_y))))
        squashed = pygame.transform.smoothscale(clean_tok, (nw, nh))
        rot = pygame.transform.rotozoom(squashed, pitch_deg, 1.0)
        bb = rot.get_bounding_rect(min_alpha=24)
        spr_x = int(round(anchor_cx - rot.get_width() * 0.5 + shift_x))
        if bb.height > 0:
            spr_y = int(round(ground_y - bb.bottom + imp_pulse * 2.0))
        else:
            spr_y = anchor_bot - rot.get_height()

        # Ground shadow widens beneath the splayed beast and fades cleanly with it
        sh_cx = spr_x + (bb.centerx if bb.width > 0 else rot.get_width() // 2)
        sh_cy = base_sh_y
        sh_rx = max(base_sh_rx, int(round(base_sh_rx * (1.0 - g) + (max(bb.width, nw) * 0.48) * g)))
        sh_ry = int(round(base_sh_ry * (1.0 + g * 0.34)))
        sh_alpha = int(round((160.0 + 46.0 * g) * ((fade_a / 255.0) ** 1.25)))
        _draw_dynamic_ground_shadow(surface, sh_cx, sh_cy, sh_rx, sh_ry, sh_alpha)

        if fade_a < 255:
            rot.set_alpha(max(0, fade_a))
        surface.blit(rot, (spr_x, spr_y))

    # Heavy painterly ground-slam dust & rubble wave right on impact (c >= 0.79)
    if c >= 0.79:
        du = min(1.0, (u - 0.63) / 0.37)
        if du > 0.0:
            da = int(round(205 * ((1.0 - du) ** 1.15)))
            ov = pygame.Surface((220, 220), pygame.SRCALPHA)
            ocx, ocy = 110, 148
            imp_x = ocx + int(round(fall_dir * 10.0))
            rx = int(round(18 + du * 44))
            ry = int(round(7 + du * 16))
            pygame.draw.ellipse(ov, (172, 156, 134, max(0, int(da * 0.30))), (imp_x - rx, ocy - ry, rx * 2, ry * 2))
            for k in range(10):
                spread = (k - 4.5) / 4.5
                px = imp_x + int(round(spread * (18 + du * 34)))
                py = ocy - int(round(3 + du * (18 + (k % 3) * 7)))
                pygame.draw.circle(ov, (152, 140, 124, max(0, int(da * 0.48))), (px, py), int(6 + du * 7))
                if k % 2 == 0:
                    gx = imp_x + int(round(spread * (14 + du * 38)))
                    gy = ocy - int(round(max(0.0, math.sin(du * math.pi) * 12.0)))
                    pygame.draw.circle(ov, (204, 188, 160, max(0, int(da * 0.82))), (gx, gy), 2)
            surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


def render_monster_death_collapse(
    surface: pygame.Surface,
    base_tok: pygame.Surface,
    *,
    profile: str,
    frac: float,
    tile_x: int,
    tile_y: int,
    ts: int,
    flip_x: bool = False,
    anim_dx: int = 0,
    anim_dy: int = 0,
    is_crimson_ghost: bool = False,
    is_biped: bool | None = None,
    death_seed: int = 0,
) -> None:
    """Render a dramatic archetype-specific monster death collapse & dissipation particles.

    `frac` progresses from `0.0` (killing blow connects) to `1.0` (fully vanished).
    Bipeds (`warrior_fall` and giant bipeds in `colossal_topple`) collapse via hybrid 2/3-segment
    waist/knee articulation driven by gravity; non-biped colossi slump heavily into the flagstones.
    """
    f = max(0.0, min(1.0, float(frac)))
    w, h = base_tok.get_size()
    if w < 4 or h < 4:
        return

    # Strip the baked-in sprite shadow so it never rotates into midair; instead we render a
    # separate floor-pinned dynamic shadow that tracks and slides beneath the falling body!
    if profile != "spectral_dissolve":
        base_tok = strip_baked_ground_shadow(base_tok)

    # Fall direction tips AWAY from the attacking hero (`flip_x=True` means monster faces left -> falls right)
    fall_dir = 1.0 if flip_x else -1.0
    anchor_cx = tile_x + ts // 2 + anim_dx
    anchor_bot = tile_y + ts + anim_dy
    base_sh_rx = max(10, int(round(w * 0.28)))
    base_sh_ry = max(4, int(round(ts * 0.095)))
    base_sh_y = anchor_bot - 5

    # Phase 0 (0.00..0.16): crisp impact flash & stagger recoil while the player's killing swing lands!
    phase0_end = 0.16 if profile in ("warrior_fall", "colossal_topple") else 0.24
    if f < phase0_end:
        p0 = f / phase0_end
        stagger_x = int(round(fall_dir * math.sin(p0 * math.pi) * 5.0))
        if profile != "spectral_dissolve":
            _draw_dynamic_ground_shadow(surface, anchor_cx + stagger_x, base_sh_y, base_sh_rx, base_sh_ry, 155)
        tok = base_tok.copy()
        if p0 < 0.65:
            tok.fill((255, 185, 185, 255), special_flags=pygame.BLEND_RGBA_MULT)
        surface.blit(tok, (anchor_cx - w // 2 + stagger_x, anchor_bot - h))
        return

    u = (f - phase0_end) / (1.0 - phase0_end)  # 0..1 across active death collapse
    ov = pygame.Surface((220, 220), pygame.SRCALPHA)
    ocx, ocy = 110, 148  # Anchor near bottom-center so tall topples & rising mists stay inside overlay

    if profile == "shatter_bones":
        # Grounded shadow widens slightly under the scattering bone heap and fades cleanly with it
        sh_fade = 1.0 - max(0.0, (u - 0.42) / 0.58)
        _draw_dynamic_ground_shadow(
            surface,
            anchor_cx,
            base_sh_y,
            int(round(base_sh_rx * (1.0 + u * 0.36))),
            int(round(base_sh_ry * (1.0 + u * 0.22))),
            int(round(150 * sh_fade)),
        )
        # Brittle bone collapse + 14 tumbling ivory splinters & skull fragments clattering onto stone!
        if u < 0.62:
            bu = u / 0.62
            sq_h = max(4, int(round(h * (1.0 - bu * 0.72))))
            sq_w = max(4, int(round(w * (1.0 + bu * 0.24))))
            tok = pygame.transform.smoothscale(base_tok, (sq_w, sq_h))
            tok.set_alpha(max(0, int(round(255 * (1.0 - bu * 0.85)))))
            jitter_x = int(round(math.sin(bu * 36.0) * 3.0 * (1.0 - bu)))
            surface.blit(tok, (anchor_cx - sq_w // 2 + jitter_x, anchor_bot - sq_h))

        # Bursting ivory bone splinters & ribs bouncing downward onto the flagstones
        pa = int(round(245 * (1.0 - max(0.0, (u - 0.55) / 0.45))))
        for k in range(14):
            seed_a = -math.pi * 0.88 + (k / 13.0) * (math.pi * 0.76)
            speed = 24.0 + (k % 4) * 11.0
            vx = math.cos(seed_a) * speed
            vy = math.sin(seed_a) * speed - 18.0
            bx = ocx + vx * u
            by = ocy - h * 0.42 + vy * u + 78.0 * (u * u)
            if by > ocy + 6:
                by = ocy + 6 - abs(math.sin(u * 12.0 + k)) * 4.0 * (1.0 - u)
            bone_ang = u * (8.0 + (k % 3) * 3.0) * (1 if k % 2 == 0 else -1)
            blen = 6.0 if k % 3 != 0 else 8.5
            x1, y1 = bx - math.cos(bone_ang) * blen, by - math.sin(bone_ang) * blen
            x2, y2 = bx + math.cos(bone_ang) * blen, by + math.sin(bone_ang) * blen
            col = (238, 226, 196) if k % 3 != 0 else (206, 192, 162)
            pygame.draw.line(ov, (*col, pa), (x1, y1), (x2, y2), 3 if k % 3 == 0 else 2)
            pygame.draw.circle(ov, (252, 244, 222, pa), (int(x1), int(y1)), 2)
            pygame.draw.circle(ov, (252, 244, 222, pa), (int(x2), int(y2)), 2)
        # Dust ring at bone heap
        if u > 0.25:
            du = (u - 0.25) / 0.75
            pygame.draw.ellipse(
                ov,
                (178, 168, 148, int(round(140 * (1.0 - du)))),
                (ocx - int(16 + du * 24), ocy - int(5 + du * 6), int(32 + du * 48), int(10 + du * 12)),
                2,
            )
        surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))
        return

    if profile == "spectral_dissolve":
        # Eerie vertical spectral stretch & shred into swirling rising mist wisps!
        mist_c1 = (210, 48, 56) if is_crimson_ghost else (112, 206, 232)
        mist_c2 = (255, 168, 122) if is_crimson_ghost else (188, 242, 255)
        if u < 0.85:
            su = u / 0.85
            st_w = max(4, int(round(w * (1.0 - su * 0.42))))
            st_h = max(4, int(round(h * (1.0 + su * 0.35))))
            tok = pygame.transform.smoothscale(base_tok, (st_w, st_h))
            tint = (255, 150, 150, 255) if is_crimson_ghost else (155, 228, 255, 255)
            tok.fill(tint, special_flags=pygame.BLEND_RGBA_MULT)
            tok.set_alpha(max(0, int(round(235 * (1.0 - su) ** 1.25))))
            lift_y = int(round(su * 26.0))
            wobble_x = int(round(math.sin(su * 14.0) * 5.0 * su))
            surface.blit(tok, (anchor_cx - st_w // 2 + wobble_x, anchor_bot - st_h - lift_y))

        # 16 swirling rising soul-mist ribbons & motes
        fade = math.sin(u * math.pi)
        pa = int(round(235 * fade))
        for k in range(16):
            ang = k * (math.tau / 16.0) + u * 4.5
            rad = (8.0 + (k % 4) * 7.0) * (1.0 - u * 0.45)
            mx = ocx + math.cos(ang) * rad
            my = ocy - 10.0 - ((k % 5) * 11.0) - u * (46.0 + (k % 3) * 12.0)
            col = mist_c1 if k % 2 == 0 else mist_c2
            pygame.draw.circle(ov, (*col, max(0, int(pa * 0.65))), (int(mx), int(my)), max(2, int(6 - u * 4)))
        # Fading spirit ring at feet
        pygame.draw.ellipse(
            ov,
            (*mist_c2, max(0, int(190 * (1.0 - u)))),
            (ocx - int(24 * (1.0 - u * 0.5)), ocy - 8, max(8, int(48 * (1.0 - u * 0.5))), 14),
            2,
        )
        surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))
        return

    if profile == "arcane_implode":
        # Quantum energy pulls inward toward a blazing violet core, snapping into a sharp implosion ring!
        mid_y = ocy - max(18, h // 2)
        if u < 0.66:
            iu = u / 0.66
            sc = max(0.08, 1.0 - iu ** 1.6 * 0.90)
            _draw_dynamic_ground_shadow(
                surface,
                anchor_cx,
                base_sh_y,
                max(3, int(round(base_sh_rx * sc))),
                max(2, int(round(base_sh_ry * sc))),
                int(round(150 * (1.0 - iu))),
            )
            nw = max(4, int(round(w * sc)))
            nh = max(4, int(round(h * sc)))
            tok = pygame.transform.smoothscale(base_tok, (nw, nh))
            tok.fill((215, 145, 255, 255), special_flags=pygame.BLEND_RGBA_MULT)
            tok.set_alpha(max(0, int(round(255 * (1.0 - iu * 0.45)))))
            surface.blit(tok, (anchor_cx - nw // 2, anchor_bot - h // 2 - nh // 2))

            # 12 Quantum motes spiraling violently inward
            for k in range(12):
                a = k * (math.tau / 12.0) + iu * 6.5
                r = (38.0 - iu * 34.0)
                px = ocx + math.cos(a) * r
                py = mid_y + math.sin(a) * r
                col = (195, 102, 255) if k % 2 == 0 else (130, 232, 255)
                pygame.draw.circle(ov, (*col, int(240 * (0.4 + 0.6 * iu))), (int(px), int(py)), 3)
            # Growing core singularity
            pygame.draw.circle(ov, (190, 95, 255, int(190 * iu)), (ocx, mid_y), int(4 + iu * 12))
            pygame.draw.circle(ov, (248, 234, 255, int(245 * iu)), (ocx, mid_y), int(2 + iu * 5))
        else:
            # Final Quantum snap implosion shockwave ring!
            eu = (u - 0.66) / 0.34
            ea = int(round(250 * (1.0 - eu)))
            pygame.draw.circle(ov, (195, 108, 255, ea), (ocx, mid_y), int(8 + eu * 44), 4)
            pygame.draw.circle(ov, (138, 238, 255, max(0, ea // 2)), (ocx, mid_y), int(5 + eu * 30), 2)
            for k in range(8):
                sa = k * (math.tau / 8.0) + 0.2
                pygame.draw.line(
                    ov,
                    (242, 218, 255, ea),
                    (ocx + int(math.cos(sa) * (6 + eu * 12)), mid_y + int(math.sin(sa) * (6 + eu * 12))),
                    (ocx + int(math.cos(sa) * (14 + eu * 36)), mid_y + int(math.sin(sa) * (14 + eu * 36))),
                    2,
                )
        surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))
        return

    if profile == "colossal_topple":
        # Non-biped colossi (Dragons, Wyvern, Deep Wyrm, Gojira, Leviathan, Reptoranicus) slump flat with
        # heavy dust quake; giant bipeds (Giants, Cyclops, Ogres, Trolls, Minotaur, Gargoyle, Behemoths)
        # collapse via our articulated heavy biped waist/knee hinge!
        if is_biped is False:
            _render_beast_slump_collapse(
                surface,
                base_tok,
                u=u,
                anchor_cx=anchor_cx,
                anchor_bot=anchor_bot,
                base_sh_rx=base_sh_rx,
                base_sh_ry=base_sh_ry,
                base_sh_y=base_sh_y,
                flip_x=flip_x,
                death_seed=death_seed,
            )
            return
        _render_biped_collapse(
            surface,
            base_tok,
            u=u,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            base_sh_rx=base_sh_rx,
            base_sh_ry=base_sh_ry,
            base_sh_y=base_sh_y,
            flip_x=flip_x,
            heavy=True,
            death_seed=death_seed,
        )
        return

    if profile == "ichor_burst":
        # Grounded contact shadow widens gently under the collapsing body & fades with the ooze
        pa = int(round(238 * (1.0 - max(0.0, (u - 0.50) / 0.50))))
        _draw_dynamic_ground_shadow(
            surface,
            anchor_cx,
            base_sh_y,
            int(round(base_sh_rx * (1.0 + u * 0.35))),
            int(round(base_sh_ry * (1.0 + u * 0.24))),
            int(round(145 * (pa / 238.0))),
        )
        # Visceral downward slump-squash + all-green corrupted slime splatter, dripping streaks & bubbling ooze pool!
        if u < 0.78:
            su = u / 0.78
            sq_w = max(4, int(round(w * (1.0 + su * 0.28))))
            sq_h = max(4, int(round(h * max(0.18, 1.0 - su * 0.76))))
            tok = pygame.transform.smoothscale(base_tok, (sq_w, sq_h))
            tok.fill((158, 224, 134, 255), special_flags=pygame.BLEND_RGBA_MULT)
            tok.set_alpha(max(0, int(round(255 * (1.0 - su * 0.85)))))
            surface.blit(tok, (anchor_cx - sq_w // 2, anchor_bot - sq_h))

        # Dark viscous green slime puddle spreading on the flagstones
        prx = int(round(12 + u * 28))
        pry = int(round(5 + u * 11))
        pygame.draw.ellipse(ov, (44, 112, 34, max(0, int(pa * 0.72))), (ocx - prx, ocy - pry, prx * 2, pry * 2))
        pygame.draw.ellipse(ov, (118, 206, 62, max(0, int(pa * 0.82))), (ocx - prx, ocy - pry, prx * 2, pry * 2), 2)
        # Organic dripping green slime splatters & viscous streaks (zero red!)
        slime_palette = ((132, 218, 64), (86, 174, 44), (168, 234, 88), (64, 146, 36))
        for k in range(14):
            a = -math.pi * 0.90 + (k / 13.0) * (math.pi * 0.80)
            spd = 18.0 + (k % 4) * 10.0
            vx = math.cos(a) * spd
            vy = math.sin(a) * spd - 12.0
            dx_i = ocx + vx * u
            dy_i = ocy - h * 0.34 + vy * u + 64.0 * (u * u)
            if dy_i > ocy + 4:
                dy_i = ocy + 4
            col = slime_palette[k % len(slime_palette)]
            # Trailing viscous slime streak behind each glob
            prev_u = max(0.0, u - 0.08)
            px_i = ocx + vx * prev_u
            py_i = min(ocy + 4, ocy - h * 0.34 + vy * prev_u + 64.0 * (prev_u * prev_u))
            pygame.draw.line(ov, (*col, max(0, int(pa * 0.75))), (px_i, py_i), (dx_i, dy_i), 2)
            # Irregular flattened slime splat blob
            rx_s = 4 if k % 3 == 0 else 3
            ry_s = 2 if dy_i >= ocy else 3
            pygame.draw.ellipse(ov, (*col, pa), (int(dx_i) - rx_s, int(dy_i) - ry_s, rx_s * 2, ry_s * 2))
        surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))
        return

    # Default: `warrior_fall` — hybrid articulated biped collapse (knee buckle -> waist fold -> dead-weight settle!)
    if is_biped is False:
        _render_beast_slump_collapse(
            surface,
            base_tok,
            u=u,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            base_sh_rx=base_sh_rx,
            base_sh_ry=base_sh_ry,
            base_sh_y=base_sh_y,
            flip_x=flip_x,
            death_seed=death_seed,
        )
        return
    _render_biped_collapse(
        surface,
        base_tok,
        u=u,
        anchor_cx=anchor_cx,
        anchor_bot=anchor_bot,
        base_sh_rx=base_sh_rx,
        base_sh_ry=base_sh_ry,
        base_sh_y=base_sh_y,
        flip_x=flip_x,
        heavy=False,
        death_seed=death_seed,
    )



