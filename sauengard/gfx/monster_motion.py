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

    if pose == "tail_spin":
        # Dedicated roaring rear-turn tail-sweep frame: full 100% solid width (zero cardboard squash)
        return surf, 0, 0

    if pose == "mg_burst":
        # Braced hip-fire stance: keep M60 locked squarely on the +17.7° bore axis while combat_anim applies axial recoil
        return surf, 0, 0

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
    "bandage_unravel",
    "rot_collapse",
    "ichor_burst",
    "spectral_dissolve",
    "water_melt",
    "arcane_implode",
    "cultist_fall",
    "colossal_topple",
    "warrior_fall",
)

SPELL_EXIT_PROFILES: tuple[str, ...] = (
    "banish_rift",
    "flee_terror",
    "gravity_crush",
    "quantum_disentangle",
    "petrify_crumble",
)


def death_profile_for_monster(monster_or_key: Any) -> str:
    """Classify any of Sauengard's 94 monsters into its signature death-collapse archetype."""
    if isinstance(monster_or_key, str):
        key = monster_or_key.lower()
    else:
        mid = str(getattr(monster_or_key, "id", "") or "")
        mname = str(getattr(monster_or_key, "name", "") or "")
        key = f"{mid} {mname}".lower()

    # 1. Skeletal undead — true joint-collapse, clattering ribcage, & rolling painted skull!
    if any(k in key for k in ("skeleton", "skeletal", "bonebehemoth", "bone behemoth", "bone_behemoth")):
        return "shatter_bones"

    # 2. Bandaged mummies — dry linen strips unraveling off a brittle husk into swirling tomb dust!
    if "mummy" in key:
        return "bandage_unravel"

    # 3. Doppelgangers — canon AD&D blackened-water melt & dark liquid ripples!
    if "doppelganger" in key:
        return "water_melt"

    # 4. Incorporeal / spectral spirits & ghostly kings — horizontal tattered-shroud smoke ribbons & lingering eyes!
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
            "wrathful",
        )
    ):
        return "spectral_dissolve"

    # 5. Mortal robed cultists & dark elf manipulators — articulated biped collapse + faint Wyrd spark fizzle!
    if any(
        k in key
        for k in (
            "cultist",
            "cult_fanatic",
            "cultfanatic",
            "cult fanatic",
            "manipulator",
        )
    ):
        return "cultist_fall"

    # 6. High-tier Quantum bosses, liches, & eldritch constructs — inward Quantum implosion + shock ring!
    if any(
        k in key
        for k in (
            "jannbrielle",
            "wickedqueen",
            "wicked queen",
            "quantum",
            "mentor",
            "chaos",
            "apocryphage",
            "obsidianlich",
            "obsidian lich",
            "obsidian_lich",
            "bolt_thrower",
            "boltthrower",
            "bolt thrower",
        )
    ):
        return "arcane_implode"

    # 7. Fleshy undead & carrion butchers — heavy rotting biped collapse + dark necrotic mist (no neon slime!)
    if any(
        k in key
        for k in (
            "zombie",
            "ghoul",
            "necrophag",
            "corpsegrinder",
            "corpse grinder",
        )
    ):
        # Note: ZombieOgre stays in colossal_topple below if matched first? Check giant/ogre explicitly!
        if "ogre" not in key:
            return "rot_collapse"

    # 8. Arachnids, wasps, & void/chitinous stalkers — curling insectoid/spider slump + dark venom ichor!
    if any(
        k in key
        for k in (
            "widow",
            "wasp",
            "spider",
            "stalker",
        )
    ):
        return "ichor_burst"

    # 9. Dragons, wyrms, giants, titans, stone & hulking brutes — heavy giant biped collapse or beast slump!
    if any(
        k in key
        for k in (
            "dragon",
            "wyvern",
            "wyrm",
            "wyrmling",
            "drake",
            "giant",
            "cyclops",
            "ogre",
            "minotaur",
            "troll",
            "behemoth",
            "colossus",
            "gojira",
            "leviathan",
            "reptoranicus",
            "gargoyle",
        )
    ):
        return "colossal_topple"

    # 10. Armed warriors, skirmishers, humanoids & armored knights — articulated biped collapse!
    return "warrior_fall"


_NON_BIPED_TOKENS: tuple[str, ...] = (
    "dragon",
    "wyvern",
    "wyrm",
    "wyrmling",
    "drake",
    "gojira",
    "leviathan",
    "reptoranicus",
    "morbidbehemoth",
    "morbid behemoth",
    "colossus",
    "gargoyle",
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


def slice_ragdoll_biped(clean_tok: pygame.Surface) -> dict[str, Any]:
    """Slice any shadow-stripped biped (compact goblin to towering giant) into 3 ragdoll joints:
    `legs` (feet/knees/hips) + `torso` (waist/chest/shoulders) + `head` (neck/head/crown).

    Uses soft feathered vertical overlaps at both waist (~58% down) and neck (~27% down) so
    bending knees, jackknifing the waist, and whipping the head never tear open transparent seams.
    """
    cache_key = (id(clean_tok), 99)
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

    ov_hip = max(3, min(8, int(round(vis_h * 0.065))))
    ov_neck = max(2, min(6, int(round(vis_h * 0.050))))

    neck_y = max(top_y + 4, min(bot_y - 10, top_y + int(round(vis_h * 0.27))))
    hip_y = max(neck_y + 6, min(bot_y - 5, top_y + int(round(vis_h * 0.58))))

    # 1. Legs / lower body (feet -> hip + overlap)
    lg_y0 = max(0, hip_y - ov_hip)
    lg_h = max(2, bot_y - lg_y0)
    legs_raw = clean_tok.subsurface(pygame.Rect(0, lg_y0, w, lg_h)).copy()
    legs = _feather_slice_edges(legs_raw, top_feather=min(ov_hip, lg_h // 3))

    # 2. Mid torso / chest / arms (neck - overlap -> hip + overlap)
    tr_y0 = max(0, neck_y - ov_neck)
    tr_y1 = min(h, hip_y + ov_hip)
    tr_h = max(2, tr_y1 - tr_y0)
    torso_raw = clean_tok.subsurface(pygame.Rect(0, tr_y0, w, tr_h)).copy()
    torso = _feather_slice_edges(
        torso_raw,
        top_feather=min(ov_neck, tr_h // 3),
        bot_feather=min(ov_hip, tr_h // 3),
    )

    # 3. Head / upper shoulders (top -> neck + overlap)
    hd_y1 = min(h, neck_y + ov_neck)
    hd_h = max(2, hd_y1 - top_y)
    head_raw = clean_tok.subsurface(pygame.Rect(0, top_y, w, hd_h)).copy()
    head = _feather_slice_edges(head_raw, bot_feather=min(ov_neck, hd_h // 3))

    data = {
        "vis_h": vis_h,
        "vis_w": max(8, bb.width),
        "cx": cx,
        "legs": legs,
        "legs_foot": (cx, float(bot_y - lg_y0)),
        "legs_hip": (cx, float(hip_y - lg_y0)),
        "torso": torso,
        "torso_hip": (cx, float(hip_y - tr_y0)),
        "torso_neck": (cx, float(neck_y - tr_y0)),
        "head": head,
        "head_neck": (cx, float(neck_y - top_y)),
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
    keep_fallen: bool = False,
) -> None:
    """Render an articulated 3-joint gravity-driven ragdoll collapse for ALL bipeds (Goblin -> Giant).

    Phases (over active motion `c = min(1.0, u / 0.72)`, holding solid on the stone through `u = 0.84`
    before a smooth tail fade across `u = 0.84..1.00`, unless `keep_fallen=True`):
      1. Muscle Failure / Knee-Drop (0%..28%): knees collapse straight downward (`legs_sy` compresses to
         ~0.56 with slight knee splay) while torso hunches limp and head dips forward.
      2. Gravity Waist-Fold & Grounded Crumple (20%..78%): readable quadratic-gravity acceleration
         (`fall_t^1.90`); legs fold all the way down flat/crumpled on the stone (ZERO airborne kick-up),
         torso jackknifes ahead at a natural 14-20 deg waist bend, and head/shoulders lag behind with
         secondary momentum before whipping down onto the flagstones right after chest impact.
      3. Dead-Weight Impact, Settle & Hold (78%..100% + solid rest): critically damped vertical flatten,
         3..5px slide across the floor, dynamic floor-pinned shadow, and dust/pebble puff at contact.
    """
    var = _death_variation(death_seed, flip_x)
    fall_dir = var["fall_dir"]

    bb_raw = clean_tok.get_bounding_rect(min_alpha=24)
    vis_h = max(12, bb_raw.height if bb_raw.height > 0 else clean_tok.get_height())
    segs = slice_ragdoll_biped(clean_tok)

    # Active physical collapse runs across u = 0.00..0.72, then the slumped corpse rests SOLID on the stone
    # through u = 0.84 so the player clearly registers the dead-weight impact & dust settle before fade-out!
    c = min(1.0, u / 0.72)
    fade_start = 0.85 if heavy else 0.83
    if keep_fallen:
        fade_a = 255
    else:
        fade_a = 255 if u < fade_start else int(round(255.0 * (max(0.0, 1.0 - (u - fade_start) / (1.0 - fade_start)) ** 1.35)))

    # Phase 1: Immediate Heavy Knee-Drop (0.00 .. 0.28) — knees buckle straight downward before full fall
    buckle = _smoothstep(0.0, 0.28, c)
    # Phase 2: Gravity Fall & Waist Jackknife (0.18 .. 0.78) — smooth readable acceleration (not a 5-frame snap!)
    fall_t = max(0.0, min(1.0, (c - 0.18) / 0.60))
    g_torso = fall_t ** (2.05 if heavy else 1.88)
    g_legs = fall_t ** (1.72 if heavy else 1.58)
    # Phase 3: Dead-Weight Impact & Critically Damped Settle (0.78 .. 1.00)
    settle_t = max(0.0, min(1.0, (c - 0.78) / 0.22))
    imp_pulse = math.sin(settle_t * math.pi) * math.exp(-3.8 * settle_t) if settle_t > 0.0 else 0.0
    slide_ease = 1.0 - (1.0 - settle_t) ** 2 if settle_t > 0.0 else 0.0

    # Secondary head/shoulders whip: lags behind the torso during free-fall, then snaps onto the stone
    # ~55ms after chest impact and settles into a limp downward droop!
    head_fall_t = max(0.0, min(1.0, (c - 0.24) / 0.64))
    g_head = head_fall_t ** (2.15 if heavy else 1.98)
    head_settle_t = max(0.0, min(1.0, (c - 0.86) / 0.14))
    head_imp_pulse = math.sin(head_settle_t * math.pi) * math.exp(-3.6 * head_settle_t) if head_settle_t > 0.0 else 0.0

    # Foot pivot begins flush with standing boots (zero pop from Phase 0), then settles onto tile ground plane
    bottom_pad = max(0, clean_tok.get_height() - (bb_raw.bottom if bb_raw.height > 0 else clean_tok.get_height()))
    standing_foot_y = float(anchor_bot - bottom_pad)
    settled_ground_y = float(anchor_bot - 2)
    stagger_x = fall_dir * (3.2 if heavy else 2.4) * var["stagger_mul"] * math.sin(buckle * math.pi * 0.85) * (1.0 - g_legs * 0.6)
    slide_px = fall_dir * ((var["slide_px"] + 1.0) * (1.25 if heavy else 1.0)) * slide_ease
    foot_x = float(anchor_cx) + fall_dir * (vis_h * 0.03) * g_legs + stagger_x + slide_px
    ground_y = standing_foot_y * (1.0 - g_legs) + settled_ground_y * g_legs
    thud_dy = imp_pulse * (2.6 if heavy else 1.9)

    # Grounded target angles (signed: fall_dir=+1 rotates CW = negative pygame degrees):
    # - Legs compress vertically during knee-drop, then fold ALL THE WAY down onto the stone (~80..84 deg)
    #   while foreshortening `leg_sx` inward (~0.54) so wide-stance sprites (Orc, Goblin, Gnoll) bring
    #   both boots together flat on the flagstones instead of levering the back foot up into midair!
    # - Torso jackknifes cleanly ahead (~90..94 deg) -> natural bent-waist crumpled ragdoll posture!
    # - Head lags behind mid-fall then whips down onto the floor (~96..103 deg limp neck droop).
    leg_target = (82.0 if heavy else 80.0) + var["leg_jitter"] * 0.55
    torso_target = (91.0 if heavy else 89.0) + var["torso_jitter"] * 0.80
    head_target = torso_target + 7.5 + var["torso_jitter"] * 0.45

    leg_deg = -fall_dir * (leg_target * g_legs)
    # Strong vertical knee-collapse drop during buckle (0.58), relaxing slightly along the floor (0.76) as legs lay flat
    leg_sy = 1.0 - 0.42 * buckle * (1.0 - 0.42 * g_legs) - 0.06 * imp_pulse
    # Splay knees outward slightly (+12%) during upright buckle, then foreshorten stance width inward (0.52)
    # as the body rolls onto its side/front so neither foot sticks up in the air!
    leg_sx = (1.0 + 0.12 * buckle * (1.0 - g_legs)) * (1.0 - 0.48 * g_legs)

    # Torso hunches forward noticeably (~14 deg) during knee-drop, then accelerates into the floor
    torso_hunch = 14.0 * buckle * (1.0 - g_torso * 0.85)
    torso_deg = -fall_dir * (torso_hunch + torso_target * g_torso)
    # Subtle side-roll foreshortening + dead-weight impact flatten perpendicular to the stone floor
    torso_imp_sx = (1.0 - 0.16 * g_torso) * (1.0 - imp_pulse * (0.14 if heavy else 0.11))
    torso_imp_sy = 1.0 + imp_pulse * (0.06 if heavy else 0.05)

    # Head pitches forward slightly during unconscious knee-drop, lags behind the falling chest due to inertia,
    # then whips down onto the stone right after chest impact!
    head_droop_buckle = 9.0 * buckle * (1.0 - g_head)
    head_inertia_lag = -16.0 * math.sin(fall_t * math.pi) * (1.0 - head_settle_t)
    head_deg = -fall_dir * (head_droop_buckle + head_target * g_head + head_inertia_lag)
    head_imp_sx = 1.0 - head_imp_pulse * (0.12 if heavy else 0.09)
    head_imp_sy = 1.0 + head_imp_pulse * (0.05 if heavy else 0.04)

    # Build articulated ragdoll composite in local scratch buffer for exact ground-plane clamping & dynamic shadow
    comp_w = max(240, int(vis_h * 3.2))
    comp_h = max(220, int(vis_h * 2.6))
    comp = pygame.Surface((comp_w, comp_h), pygame.SRCALPHA)
    ccx = comp_w // 2
    cbot = int(comp_h * 0.72)

    local_foot_x = ccx + (foot_x - anchor_cx)
    local_foot_y = float(cbot) + thud_dy

    # 1. Legs / Knees (pivoted at boots, compressed & folded flat onto the stone floor)
    legs_rot, lx, ly, world_hip = _prepare_pivoted_segment(
        segs["legs"],
        segs["legs_foot"],
        (local_foot_x, local_foot_y),
        angle_deg=leg_deg,
        scale_x=leg_sx,
        scale_y=leg_sy,
        local_child=segs["legs_hip"],
    )
    assert world_hip is not None
    hip_x, hip_y = world_hip
    # Pull crumpled pelvis smoothly down to rest flush on the flagstones as the body collapses
    hip_rest_y = local_foot_y - max(4.0, vis_h * 0.085)
    hip_y = hip_y * (1.0 - 0.55 * g_torso) + hip_rest_y * (0.55 * g_torso)
    hip_x += fall_dir * (vis_h * 0.03) * g_torso

    # 2. Mid Torso / Chest / Arms (hinged at pelvis/waist, jackknifing ahead of the folded legs)
    torso_rot, tx, ty, world_neck = _prepare_pivoted_segment(
        segs["torso"],
        segs["torso_hip"],
        (hip_x, hip_y),
        angle_deg=torso_deg,
        scale_x=torso_imp_sx,
        scale_y=torso_imp_sy,
        local_child=segs["torso_neck"],
    )
    assert world_neck is not None
    neck_x, neck_y = world_neck
    # Pull fallen shoulders/neck gently flush onto the ground plane at full rest
    neck_rest_y = local_foot_y - max(4.0, vis_h * 0.08)
    neck_y = neck_y * (1.0 - 0.35 * g_head) + neck_rest_y * (0.35 * g_head)

    # 3. Head / Crown (hinged at neck, lagging during free-fall and slapping down onto stone last!)
    head_rot, hx, hy, _ = _prepare_pivoted_segment(
        segs["head"],
        segs["head_neck"],
        (neck_x, neck_y),
        angle_deg=head_deg,
        scale_x=head_imp_sx,
        scale_y=head_imp_sy,
    )

    # Painter's order: crumpled legs underneath -> torso overlapping waist -> head overlapping neck/shoulders
    comp.blit(legs_rot, (lx, ly))
    comp.blit(torso_rot, (tx, ty))
    comp.blit(head_rot, (hx, hy))
    impact_local_x = neck_x + fall_dir * (vis_h * 0.14)

    # Ground-plane clamping: guarantee the lowest opaque pixel rests flush on the tile's stone plane
    cbb = comp.get_bounding_rect(min_alpha=24)
    y_adjust = 0.0
    if cbb.height > 0:
        max_bot = cbot + (3 if heavy else 2)
        if cbb.bottom > max_bot:
            y_adjust = float(max_bot - cbb.bottom)
        elif g_torso > 0.55 and cbb.bottom < cbot - 1:
            pull = _smoothstep(0.55, 1.0, g_torso)
            y_adjust = float(cbot - cbb.bottom) * pull

    blit_cx = anchor_cx - ccx
    blit_cy = int(round(ground_y - cbot + y_adjust))

    # Dynamic floor-pinned shadow tracks the exact collapsed silhouette span and fades cleanly with it!
    if fade_a > 4:
        g_sh = max(g_legs, g_torso)
        if cbb.width > 0 and cbb.height > 0:
            sh_cx = blit_cx + cbb.centerx + int(round(fall_dir * g_sh * 3.0))
            sh_cy = int(round(base_sh_y * (1.0 - g_sh) + (blit_cy + cbb.bottom - 2) * g_sh))
            sh_rx = max(base_sh_rx, int(round(base_sh_rx * (1.0 - g_sh) + (cbb.width * 0.50) * g_sh)))
        else:
            sh_cx = anchor_cx + int(round(fall_dir * g_sh * (vis_h * 0.28)))
            sh_cy = base_sh_y
            sh_rx = int(round(base_sh_rx + g_sh * max(6.0, vis_h * 0.38 - base_sh_rx)))
        sh_ry = int(round(base_sh_ry * (1.0 + g_sh * (0.24 if heavy else 0.18))))
        sh_alpha = int(round((152.0 + 48.0 * g_sh) * ((fade_a / 255.0) ** 1.25)))
        _draw_dynamic_ground_shadow(surface, sh_cx, sh_cy, sh_rx, sh_ry, sh_alpha)

        if fade_a < 255:
            comp.set_alpha(max(0, fade_a))
        surface.blit(comp, (blit_cx, blit_cy))

    # Soft painterly ground-contact dust cloud & stone-debris specks right when the torso slams the floor (c >= 0.76)!
    if c >= 0.76 and not keep_fallen:
        du = min(1.0, (u - 0.54) / 0.46)
        if du > 0.0:
            da = int(round((190 if heavy else 155) * ((1.0 - du) ** 1.15)))
            ov = pygame.Surface((220, 220), pygame.SRCALPHA)
            ocx, ocy = 110, 148
            imp_x = ocx + int(round(impact_local_x - ccx))
            # Soft blurred ground-haze dust puffs first, then crisp tiny hopping stone-debris specks on top
            rx = int(round((14 if heavy else 10) + du * (36 if heavy else 20)))
            ry = int(round((5 if heavy else 3) + du * (12 if heavy else 7)))
            pygame.draw.ellipse(ov, (168, 154, 134, max(0, int(da * 0.28))), (imp_x - rx, ocy - ry, rx * 2, ry * 2))
            n_puffs = 9 if heavy else 6
            for k in range(n_puffs):
                spread = ((k - (n_puffs - 1) * 0.5) / max(1.0, (n_puffs - 1) * 0.5))
                px = imp_x + int(round(spread * ((14 if heavy else 8) + du * (26 if heavy else 16)) + fall_dir * du * 6.0))
                py = ocy - int(round(2 + du * ((15 if heavy else 9) + (k % 3) * 4)))
                pr = int((5 if heavy else 3) + du * (6 if heavy else 3))
                pygame.draw.circle(ov, (152, 142, 126, max(0, int(da * 0.44))), (px, py), pr)
            if hasattr(pygame.transform, "box_blur"):
                ov = pygame.transform.box_blur(ov, 3 if heavy else 2)
            for k in range(n_puffs):
                if k % 2 == 0:
                    spread = ((k - (n_puffs - 1) * 0.5) / max(1.0, (n_puffs - 1) * 0.5))
                    gx = imp_x + int(round(spread * (10 + du * (30 if heavy else 18)) + fall_dir * du * 9.0))
                    gy = ocy - int(round(max(0.0, math.sin(du * math.pi) * (10 if heavy else 6))))
                    pygame.draw.circle(ov, (198, 184, 158, max(0, int(da * 0.80))), (gx, gy), 1 if not heavy else 2)
            surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


_BEAST_ZONE_CACHE: dict[int, tuple[pygame.Surface, dict[str, Any]]] = {}


def _slice_beast_zones(clean_tok: pygame.Surface) -> dict[str, Any]:
    """Slice a colossal winged/quadruped beast into 3 overlapping feathered anatomical zones.

    - `legs`: bottom haunches & claws (planted on flagstones, buckle straight down)
    - `torso`: mid body & wide wings (drops onto buckled legs & folds inward as lift fails)
    - `head`: upper crown, horns & neck (lags behind torso and slumps heavy onto the floor)
    """
    key = id(clean_tok)
    cached = _BEAST_ZONE_CACHE.get(key)
    if cached is not None and cached[0] is clean_tok:
        return cached[1]

    w, h = clean_tok.get_size()
    bb = clean_tok.get_bounding_rect(min_alpha=24)
    if bb.width < 4 or bb.height < 12:
        bb = pygame.Rect(0, 0, w, h)
    top_y, bot_y = bb.top, bb.bottom
    vis_h = max(12, bot_y - top_y)
    ov = max(3, min(7, int(round(vis_h * 0.06))))

    # Cut points along opaque height: upper head/crest (0..35%), mid torso/wings (35..70%), legs/claws (70..100%)
    neck_y = max(top_y + 4, min(bot_y - 10, top_y + int(round(vis_h * 0.36))))
    haunch_y = max(neck_y + 4, min(bot_y - 4, top_y + int(round(vis_h * 0.69))))

    head_y0 = top_y
    head_y1 = min(h, neck_y + ov)
    torso_y0 = max(0, neck_y - ov)
    torso_y1 = min(h, haunch_y + ov)
    legs_y0 = max(0, haunch_y - ov)
    legs_y1 = bot_y

    head_surf = clean_tok.subsurface(pygame.Rect(0, head_y0, w, max(2, head_y1 - head_y0))).copy()
    torso_surf = clean_tok.subsurface(pygame.Rect(0, torso_y0, w, max(2, torso_y1 - torso_y0))).copy()
    legs_surf = clean_tok.subsurface(pygame.Rect(0, legs_y0, w, max(2, legs_y1 - legs_y0))).copy()

    data = {
        "w": w,
        "h": h,
        "top_y": top_y,
        "bot_y": bot_y,
        "vis_h": vis_h,
        "bottom_pad": max(0, h - bot_y),
        "head": _feather_slice_edges(head_surf, bot_feather=min(4, head_surf.get_height() // 3)),
        "torso": _feather_slice_edges(
            torso_surf,
            top_feather=min(4, torso_surf.get_height() // 3),
            bot_feather=min(4, torso_surf.get_height() // 3),
        ),
        "legs": _feather_slice_edges(legs_surf, top_feather=min(4, legs_surf.get_height() // 3)),
        "head_off_y": float(head_y0 - top_y),
        "torso_off_y": float(torso_y0 - top_y),
        "legs_off_y": float(legs_y0 - top_y),
    }
    if len(_BEAST_ZONE_CACHE) >= 32:
        _BEAST_ZONE_CACHE.clear()
    _BEAST_ZONE_CACHE[key] = (clean_tok, data)
    return data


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
    """Render an articulated 3-zone colossal beast collapse (Dragons, Wyvern, Deep Wyrm, Gojira, Leviathan).

    Instead of tilting a single flat sprite like a cardboard standee:
      1. Haunches & claws stay planted on the flagstones and buckle straight downward.
      2. Wide wings & chest drop heavily onto the collapsed legs while folding inward slightly.
      3. Horned head & neck lag slightly behind the torso and slump heavy onto the floor,
         raising a billowing cloud of stone dust and dying fire-ash embers.
    """
    var = _death_variation(death_seed, flip_x)
    fall_dir = var["fall_dir"]
    parts = _slice_beast_zones(clean_tok)
    w = parts["w"]
    vis_h = parts["vis_h"]
    bottom_pad = parts["bottom_pad"]

    c = min(1.0, u / 0.80)
    fade_a = 255 if u < 0.68 else int(round(255.0 * (max(0.0, 1.0 - (u - 0.68) / 0.32) ** 1.35)))

    # 3 staggered anatomical phases: haunches buckle -> torso/wings drop -> head slumps last!
    buckle = _smoothstep(0.0, 0.28, c)
    body_t = max(0.0, min(1.0, (c - 0.16) / 0.60))
    body_g = body_t ** 2.45
    head_t = max(0.0, min(1.0, (c - 0.26) / 0.56))
    head_g = head_t ** 2.60
    settle_t = max(0.0, min(1.0, (c - 0.78) / 0.22))
    imp_pulse = math.sin(settle_t * math.pi) * math.exp(-3.4 * settle_t) if settle_t > 0.0 else 0.0
    slide_ease = 1.0 - (1.0 - settle_t) ** 2 if settle_t > 0.0 else 0.0

    ground_y = float(anchor_bot - bottom_pad) * (1.0 - body_g) + float(anchor_bot - 2) * body_g
    base_shift_x = fall_dir * (vis_h * 0.04 * body_g + var["slide_px"] * 0.85 * slide_ease)

    if fade_a > 4:
        legs_src: pygame.Surface = parts["legs"]
        torso_src: pygame.Surface = parts["torso"]
        head_src: pygame.Surface = parts["head"]

        # 1. Lower legs/haunches: planted firmly on flagstones, compressing straight downward (no cardboard tilt!)
        legs_sx = 1.0 + 0.06 * buckle + 0.08 * body_g
        legs_sy = max(0.36, 1.0 - 0.16 * buckle - 0.42 * body_g - 0.05 * imp_pulse)
        lw = max(4, int(round(legs_src.get_width() * legs_sx)))
        lh = max(4, int(round(legs_src.get_height() * legs_sy)))
        legs_s = pygame.transform.smoothscale(legs_src, (lw, lh))
        legs_x = int(round(anchor_cx - lw * 0.5 + base_shift_x * 0.45))
        legs_y = int(round(ground_y - lh + imp_pulse * 1.5))

        # 2. Mid wings/torso: drops heavily onto haunches while wings fold inward (narrowing, not flat-pancaking!)
        seed_sx_var = (var["leg_jitter"] / 45.0) * body_g
        seed_sy_var = (var["torso_jitter"] / 90.0) * body_g
        torso_sx = max(0.76, 1.0 - 0.03 * buckle - 0.11 * body_g + 0.02 * imp_pulse + seed_sx_var * 0.45)
        torso_sy = max(0.44, 1.0 - 0.10 * buckle - 0.34 * body_g - 0.06 * imp_pulse + seed_sy_var * 0.45)
        tw = max(4, int(round(torso_src.get_width() * torso_sx)))
        th = max(4, int(round(torso_src.get_height() * torso_sy)))
        torso_s = pygame.transform.smoothscale(torso_src, (tw, th))
        # Subtle dead-weight shading as the beast collapses into the dungeon floor shadow
        if body_g > 0.12:
            shade = int(round(255 - 42 * body_g))
            torso_s.fill((shade, shade, min(255, shade + 6), 255), special_flags=pygame.BLEND_RGBA_MULT)
        torso_x = int(round(anchor_cx - tw * 0.5 + base_shift_x * 0.90 + var["leg_jitter"] * 0.35 * body_g))
        # Overlap cleanly over the buckling haunches so no seam ever appears
        torso_y = int(round(legs_y - th * (0.64 - 0.20 * body_g) + imp_pulse * 2.0))

        # 3. Upper horned head/neck: lags slightly behind torso and drops straight down into the fallen bulk
        #    (ZERO rigid cardboard tilt — pure vertical gravitational slump & darkening into shadow!)
        head_sx = max(0.82, 1.0 - 0.08 * head_g - seed_sx_var * 0.35)
        head_sy = max(0.44, 1.0 - 0.12 * buckle - 0.36 * head_g - seed_sy_var * 0.40)
        hw = max(4, int(round(head_src.get_width() * head_sx)))
        hh = max(4, int(round(head_src.get_height() * head_sy)))
        head_s = pygame.transform.smoothscale(head_src, (hw, hh))
        if head_g > 0.12:
            hshade = int(round(255 - 58 * head_g))
            head_s.fill((hshade, hshade, min(255, hshade + 4), 255), special_flags=pygame.BLEND_RGBA_MULT)
        head_dx = fall_dir * (vis_h * 0.03 * head_g) + (var["slide_px"] * 0.70 + var["torso_jitter"] * 0.45) * head_g
        head_x = int(round(anchor_cx - head_s.get_width() * 0.5 + base_shift_x * 0.65 + head_dx))
        head_y = int(round(torso_y - head_s.get_height() * (0.60 - 0.38 * head_g) + imp_pulse * 2.4))

        # Ground shadow widens beneath the fallen bulk and fades cleanly with it
        sh_cx = int(round(anchor_cx + base_shift_x * 0.5))
        sh_cy = base_sh_y
        sh_rx = max(base_sh_rx, int(round(base_sh_rx * (1.0 + 0.38 * body_g))))
        sh_ry = int(round(base_sh_ry * (1.0 + body_g * 0.44)))
        sh_alpha = int(round((168.0 + 52.0 * body_g) * ((fade_a / 255.0) ** 1.25)))
        _draw_dynamic_ground_shadow(surface, sh_cx, sh_cy, sh_rx, sh_ry, sh_alpha)

        for part_surf, px, py in ((legs_s, legs_x, legs_y), (torso_s, torso_x, torso_y), (head_s, head_x, head_y)):
            if fade_a < 255:
                part_surf.set_alpha(max(0, fade_a))
            surface.blit(part_surf, (px, py))

    # Heavy painterly ground-slam stone dust & dying fire-ash embers right on impact (c >= 0.76)
    if c >= 0.76:
        du = min(1.0, (u - 0.61) / 0.39)
        if du > 0.0:
            da = int(round(205 * ((1.0 - du) ** 1.15)))
            ov = pygame.Surface((220, 220), pygame.SRCALPHA)
            ocx, ocy = 110, 148
            imp_x = ocx + int(round(fall_dir * 8.0))
            rx = int(round(18 + du * 44))
            ry = int(round(7 + du * 16))
            pygame.draw.ellipse(ov, (162, 148, 128, max(0, int(da * 0.28))), (imp_x - rx, ocy - ry, rx * 2, ry * 2))
            for k in range(10):
                spread = (k - 4.5) / 4.5
                px = imp_x + int(round(spread * (18 + du * 34)))
                py = ocy - int(round(3 + du * (18 + (k % 3) * 7)))
                pygame.draw.circle(ov, (136, 126, 114, max(0, int(da * 0.44))), (px, py), int(6 + du * 7))
                if k % 2 == 0:
                    gx = imp_x + int(round(spread * (14 + du * 38)))
                    gy = ocy - int(round(max(0.0, math.sin(du * math.pi) * 14.0) + du * 8.0))
                    # Warm ash/ember flecks fading out of the beast's collapse
                    col = (232, 134, 62) if k % 4 == 0 else (196, 180, 154)
                    pygame.draw.circle(ov, (*col, max(0, int(da * 0.80))), (gx, gy), 2)
            surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


_SKELETON_SLICE_CACHE: dict[int, tuple[pygame.Surface, dict[str, Any]]] = {}


def slice_skeleton_parts(clean_tok: pygame.Surface) -> dict[str, Any]:
    """Slice a skeleton sprite into actual painted `skull`, `ribcage`, and `legs` chunks.

    Used by `_render_shatter_bones` so the necromantic magic fails cleanly at the joints:
    legs drop first, ribcage caves in on top, and the actual painted skull bounces & rolls away.
    """
    key = id(clean_tok)
    cached = _SKELETON_SLICE_CACHE.get(key)
    if cached is not None and cached[0] is clean_tok:
        return cached[1]

    w, h = clean_tok.get_size()
    bb = clean_tok.get_bounding_rect(min_alpha=24)
    if bb.width < 4 or bb.height < 12:
        bb = pygame.Rect(0, 0, w, h)
    top_y, bot_y = bb.top, bb.bottom
    vis_h = max(12, bot_y - top_y)
    ov = max(2, min(5, int(round(vis_h * 0.04))))

    neck_y = max(top_y + 4, min(bot_y - 8, top_y + int(round(vis_h * 0.27))))
    pelvis_y = max(neck_y + 4, min(bot_y - 4, top_y + int(round(vis_h * 0.59))))

    skull_raw = clean_tok.subsurface(pygame.Rect(0, top_y, w, max(2, min(h, neck_y + ov) - top_y))).copy()
    rib_y0 = max(0, neck_y - ov)
    rib_y1 = min(h, pelvis_y + ov)
    rib_raw = clean_tok.subsurface(pygame.Rect(0, rib_y0, w, max(2, rib_y1 - rib_y0))).copy()
    leg_y0 = max(0, pelvis_y - ov)
    leg_raw = clean_tok.subsurface(pygame.Rect(0, leg_y0, w, max(2, bot_y - leg_y0))).copy()

    # Trim skull horizontally to its tight opaque bounds so it rolls around its true center!
    sbb = skull_raw.get_bounding_rect(min_alpha=24)
    if sbb.width >= 4 and sbb.height >= 4:
        skull = skull_raw.subsurface(sbb).copy()
        skull_cx_off = sbb.centerx - w * 0.5
        skull_top_off = top_y + sbb.top
    else:
        skull = skull_raw
        skull_cx_off = 0.0
        skull_top_off = top_y

    data = {
        "vis_h": vis_h,
        "top_y": top_y,
        "bot_y": bot_y,
        "bottom_pad": max(0, h - bot_y),
        "neck_y": neck_y,
        "pelvis_y": pelvis_y,
        "skull": _feather_slice_edges(skull, bot_feather=min(2, skull.get_height() // 4)),
        "skull_cx_off": skull_cx_off,
        "skull_cy_from_bot": float(bot_y - (skull_top_off + skull.get_height() * 0.5)),
        "rib": _feather_slice_edges(rib_raw, top_feather=2, bot_feather=2),
        "rib_cy_from_bot": float(bot_y - (rib_y0 + rib_raw.get_height() * 0.5)),
        "legs": _feather_slice_edges(leg_raw, top_feather=2),
    }
    if len(_SKELETON_SLICE_CACHE) >= 32:
        _SKELETON_SLICE_CACHE.clear()
    _SKELETON_SLICE_CACHE[key] = (clean_tok, data)
    return data


def _render_shatter_bones(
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
    """Skeleton joint-collapse: legs cave, ribcage clatters down, actual painted skull bounces & rolls away!"""
    var = _death_variation(death_seed, flip_x)
    fall_dir = var["fall_dir"]
    parts = slice_skeleton_parts(clean_tok)
    vis_h = parts["vis_h"]
    ground_y = float(anchor_bot - 2)

    fade_a = 255 if u < 0.68 else int(round(255.0 * (max(0.0, 1.0 - (u - 0.68) / 0.32) ** 1.35)))
    sh_fade = (fade_a / 255.0) ** 1.2
    _draw_dynamic_ground_shadow(
        surface,
        anchor_cx + int(round(fall_dir * 4.0 * min(1.0, u / 0.65))),
        base_sh_y,
        int(round(base_sh_rx * (1.0 + min(1.0, u / 0.65) * 0.42))),
        int(round(base_sh_ry * (1.0 + min(1.0, u / 0.65) * 0.24))),
        int(round(152 * sh_fade)),
    )

    # Phase A (0.00..0.16): necromantic spark snaps — brittle joint rattle before collapsing
    rattle = math.sin(u * 68.0) * 2.5 * max(0.0, 1.0 - u / 0.22)
    drop_t = max(0.0, min(1.0, (u - 0.06) / 0.48))
    g_legs = drop_t ** 2.1
    g_rib = max(0.0, min(1.0, (u - 0.12) / 0.48)) ** 2.4

    if fade_a > 4:
        # 1. Pelvis & legs collapse straight down into a splayed heap
        legs = parts["legs"]
        lw, lh = legs.get_size()
        nlw = max(4, int(round(lw * (1.0 + 0.20 * g_legs))))
        nlh = max(3, int(round(lh * (1.0 - 0.62 * g_legs))))
        legs_s = pygame.transform.smoothscale(legs, (nlw, nlh))
        if fade_a < 255:
            legs_s.set_alpha(fade_a)
        surface.blit(legs_s, (int(round(anchor_cx - nlw * 0.5 + rattle)), int(round(ground_y - nlh))))

        # 2. Ribcage drops straight onto the collapsed pelvis, tipping slightly as ribs scatter
        rib = parts["rib"]
        rw, rh = rib.get_size()
        nrw = max(4, int(round(rw * (1.0 + 0.10 * g_rib))))
        nrh = max(4, int(round(rh * (1.0 - 0.34 * g_rib))))
        rib_s = pygame.transform.smoothscale(rib, (nrw, nrh))
        rib_ang = -fall_dir * (24.0 + var["torso_jitter"] * 0.9) * g_rib
        rib_rot = pygame.transform.rotozoom(rib_s, rib_ang, 1.0)
        if fade_a < 255:
            rib_rot.set_alpha(fade_a)
        rib_start_cy = ground_y - parts["rib_cy_from_bot"]
        rib_end_cy = ground_y - max(4.0, nrh * 0.46)
        rib_cy = rib_start_cy * (1.0 - g_rib) + rib_end_cy * g_rib
        rib_cx = anchor_cx - fall_dir * (3.5 * g_rib) - rattle * 0.7
        surface.blit(rib_rot, (int(round(rib_cx - rib_rot.get_width() * 0.5)), int(round(rib_cy - rib_rot.get_height() * 0.5))))

        # 3. Actual painted Skull detaches, arcs down onto the stone, bounces once softly, & rolls outward!
        skull = parts["skull"]
        sk_r = max(4.0, skull.get_height() * 0.46)
        sk_t = max(0.0, min(1.0, (u - 0.08) / 0.72))
        start_sx = anchor_cx + parts["skull_cx_off"]
        start_sy = ground_y - parts["skull_cy_from_bot"]
        land_sy = ground_y - sk_r
        if sk_t < 0.50:
            # Parabolic drop to first ground contact
            ft = sk_t / 0.50
            sk_y = start_sy + (land_sy - start_sy) * (ft ** 2.05) - math.sin(ft * math.pi) * 4.5
            sk_x = start_sx + fall_dir * (9.5 * ft)
            sk_ang = -fall_dir * (105.0 * ft)
        elif sk_t < 0.72:
            # Small realistic clatter-hop off the flagstones
            bt = (sk_t - 0.50) / 0.22
            sk_y = land_sy - math.sin(bt * math.pi) * max(4.0, vis_h * 0.11)
            sk_x = start_sx + fall_dir * (9.5 + 8.0 * bt)
            sk_ang = -fall_dir * (105.0 + 115.0 * bt)
        else:
            # Final damped roll cleanly clear of the ribcage pile
            rt = (sk_t - 0.72) / 0.28
            re = 1.0 - (1.0 - rt) ** 2
            sk_y = land_sy
            sk_x = start_sx + fall_dir * (17.5 + (5.5 + var["slide_px"]) * re)
            sk_ang = -fall_dir * (220.0 + 80.0 * re)

        # Tiny floor shadow under the rolling skull once it detaches
        if sk_t > 0.18:
            _draw_dynamic_ground_shadow(
                surface,
                int(round(sk_x)),
                int(round(ground_y)),
                max(4, int(round(sk_r * 1.15))),
                max(2, int(round(sk_r * 0.42))),
                int(round(125 * sh_fade)),
            )
        sk_rot = pygame.transform.rotozoom(skull, sk_ang, 1.0)
        if fade_a < 255:
            sk_rot.set_alpha(fade_a)
        surface.blit(sk_rot, (int(round(sk_x - sk_rot.get_width() * 0.5)), int(round(sk_y - sk_rot.get_height() * 0.5))))

    # 8 aged-ivory bone splinters scattering outward from the joints + soft dry bone-dust puff
    ov = pygame.Surface((220, 220), pygame.SRCALPHA)
    ocx, ocy = 110, 148
    if u >= 0.14:
        bu = (u - 0.14) / 0.86
        pa = int(round(205 * (1.0 - max(0.0, (bu - 0.50) / 0.50))))
        if pa > 6:
            for k in range(8):
                seed_a = -math.pi * 0.88 + (k / 7.0) * (math.pi * 0.76)
                spd = 20.0 + (k % 3) * 10.0
                # Start slightly offset outward from the joints so splinters frame rather than obscure the ribcage
                start_ox = math.cos(seed_a) * 6.0
                vx = math.cos(seed_a) * spd + fall_dir * 3.0
                vy = math.sin(seed_a) * spd - 11.0
                bx = ocx + start_ox + vx * bu
                by = ocy - vis_h * 0.34 + vy * bu + 68.0 * (bu * bu)
                if by > ocy + 2:
                    by = ocy + 2 - abs(math.sin(bu * 10.0 + k)) * 2.5 * (1.0 - bu)
                bone_ang = bu * (6.8 + (k % 3) * 2.2) * (1 if k % 2 == 0 else -1)
                blen = 3.5 if k % 3 != 0 else 5.0
                x1, y1 = bx - math.cos(bone_ang) * blen, by - math.sin(bone_ang) * blen
                x2, y2 = bx + math.cos(bone_ang) * blen, by + math.sin(bone_ang) * blen
                col = (204, 190, 156) if k % 2 == 0 else (172, 158, 128)
                pygame.draw.line(ov, (*col, pa), (x1, y1), (x2, y2), 2)
                pygame.draw.circle(ov, (226, 214, 184, int(pa * 0.85)), (int(x1), int(y1)), 1)
    if u > 0.30:
        du = (u - 0.30) / 0.70
        da = int(round(135 * ((1.0 - du) ** 1.15)))
        for k in range(6):
            spread = (k - 2.5) / 2.5
            px = ocx + int(round(spread * (9 + du * 18)))
            py = ocy - int(round(2 + du * (10 + (k % 3) * 3)))
            pygame.draw.circle(ov, (186, 174, 150, max(0, int(da * 0.34))), (px, py), int(4 + du * 4))
    surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


def _render_bandage_unravel(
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
    """Mummy death: brittle biped husk collapses into dry tomb sand as linen bandage strips unwind in the air!"""
    var = _death_variation(death_seed, flip_x)
    fall_dir = var["fall_dir"]
    vis_h = max(16, clean_tok.get_bounding_rect(min_alpha=24).height)

    # Gently desaturate/warm the mummy sprite toward dry tomb-parchment ash as it crumbles
    dusty_tok = clean_tok.copy()
    if u > 0.15:
        dry_t = min(1.0, (u - 0.15) / 0.65)
        dusty_tok.fill(
            (
                int(round(255 - 18 * dry_t)),
                int(round(255 - 30 * dry_t)),
                int(round(255 - 56 * dry_t)),
                255,
            ),
            special_flags=pygame.BLEND_RGBA_MULT,
        )

    _render_biped_collapse(
        surface,
        dusty_tok,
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

    # 8 fluttering parchment-linen bandage ribbons unwinding & drifting off the collapsing husk + tomb sand cloud!
    ov = pygame.Surface((220, 220), pygame.SRCALPHA)
    ocx, ocy = 110, 148
    fade = math.sin(min(1.0, u * 1.05) * math.pi)
    ra = int(round(230 * max(0.0, fade)))
    if ra > 6:
        linen_cols = ((226, 208, 166), (198, 178, 136), (238, 224, 186))
        for k in range(8):
            side = 1.0 if (k % 2 == 0) else -1.0
            base_h = ocy - vis_h * (0.20 + (k / 7.0) * 0.62) * (1.0 - 0.55 * u)
            pts: list[tuple[int, int]] = []
            seg_len = 20.0 + (k % 3) * 8.0
            for si in range(6):
                sf = si / 5.0
                # Ribbon spirals away from the body and flutters sinusoidally like dry cloth in a draft
                rx = ocx + side * (4.0 + u * (14.0 + sf * seg_len)) + fall_dir * (u * 8.0 * sf)
                ry = base_h - u * (10.0 + (k % 3) * 5.0) * sf + math.sin(u * 14.0 + sf * 4.2 + k) * (3.5 + 2.5 * sf)
                pts.append((int(round(rx)), int(round(ry))))
            col = linen_cols[k % len(linen_cols)]
            pygame.draw.lines(ov, (*col, ra), False, pts, 3 if k % 3 == 0 else 2)

    # Soft golden-ochre tomb sand haze & fine drifting dust grains tightly hugging the fallen husk
    da = int(round(175 * ((1.0 - max(0.0, (u - 0.18) / 0.82)) ** 1.25)))
    if da > 6:
        hx = ocx + int(round(fall_dir * 8.0 * u))
        hrx = int(round(14 + u * 22))
        hry = int(round(6 + u * 8))
        pygame.draw.ellipse(ov, (194, 168, 120, max(0, int(da * 0.24))), (hx - hrx, ocy - hry - 2, hrx * 2, hry * 2))
        for k in range(10):
            ang = k * (math.tau / 10.0) + u * 2.0
            rad = 6.0 + u * (14.0 + (k % 3) * 5.0)
            px = hx + int(round(math.cos(ang) * rad))
            py = ocy - int(round(3 + u * (13 + (k % 4) * 4)))
            col = (206, 182, 134) if k % 2 == 0 else (182, 158, 114)
            pygame.draw.circle(ov, (*col, max(0, int(da * 0.28))), (px, py), int(4 + u * 4))
            pygame.draw.circle(ov, (232, 212, 164, max(0, int(da * 0.78))), (px + (k % 3) - 1, py - 1), 1)
    surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


def _render_rot_collapse(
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
    """Fleshy undead (Ghoul, Zombie, Necrophagist, Corpse Grinder): heavy biped collapse + dark necrotic rot mist."""
    var = _death_variation(death_seed, flip_x)
    fall_dir = var["fall_dir"]

    # Articulated biped collapse (no melting neon jelly!)
    _render_biped_collapse(
        surface,
        clean_tok,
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

    # Subdued dark-olive / sickly necrotic rot mist & muted dark bile droplets on impact (zero bright red, zero neon!)
    if u >= 0.45:
        du = min(1.0, (u - 0.45) / 0.55)
        da = int(round(190 * ((1.0 - du) ** 1.1)))
        if da > 5:
            ov = pygame.Surface((220, 220), pygame.SRCALPHA)
            ocx, ocy = 110, 148
            imp_x = ocx + int(round(fall_dir * 12.0))
            # Thin dark-olive necrotic seepage beneath the fallen corpse
            prx = int(round(13 + du * 20))
            pry = int(round(4 + du * 7))
            pygame.draw.ellipse(ov, (34, 62, 28, max(0, int(da * 0.50))), (imp_x - prx, ocy - pry, prx * 2, pry * 2))
            # Soft layered corpse-miasma plume + small muted dark-green rot droplets
            for k in range(8):
                spread = (k - 3.5) / 3.5
                mx = imp_x + int(round(spread * (10 + du * 18)))
                my = ocy - int(round(3 + du * (17 + (k % 3) * 6)))
                col = (78, 118, 56) if k % 2 == 0 else (56, 88, 42)
                pygame.draw.circle(ov, (*col, max(0, int(da * 0.34))), (mx, my), int(5 + du * 5))
                if k % 2 == 0:
                    dx_b = imp_x + int(round(spread * (8 + du * 22)))
                    dy_b = ocy - int(round(max(0.0, math.sin(du * math.pi) * 8.0)))
                    pygame.draw.circle(ov, (92, 134, 60, max(0, int(da * 0.78))), (dx_b, dy_b), 2)
            surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


def _render_ichor_burst(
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
    """Arachnids, wasps, & chitinous stalkers: legs/wings curl inward & flip onto stone + dark venom ichor burst."""
    var = _death_variation(death_seed, flip_x)
    fall_dir = var["fall_dir"]
    w, h = clean_tok.get_size()
    bb_raw = clean_tok.get_bounding_rect(min_alpha=24)
    vis_h = max(12, bb_raw.height if bb_raw.height > 0 else h)
    bottom_pad = max(0, h - (bb_raw.bottom if bb_raw.height > 0 else h))

    c = min(1.0, u / 0.78)
    fade_a = 255 if u < 0.66 else int(round(255.0 * (max(0.0, 1.0 - (u - 0.66) / 0.34) ** 1.35)))

    # Phase 1: spasm upward slightly as spider legs curl inward; Phase 2: roll onto back/flank & thud onto stone!
    curl_t = _smoothstep(0.0, 0.35, c)
    drop_t = max(0.0, min(1.0, (c - 0.18) / 0.62))
    g = drop_t ** 2.35
    settle_t = max(0.0, min(1.0, (c - 0.80) / 0.20))
    imp_pulse = math.sin(settle_t * math.pi) * math.exp(-3.4 * settle_t) if settle_t > 0.0 else 0.0

    # Narrow slightly as legs draw inward, then flatten slightly on back-impact
    sx = 1.0 - 0.16 * curl_t + 0.14 * g + 0.07 * imp_pulse
    sy = 1.0 - 0.10 * curl_t - 0.36 * g - 0.09 * imp_pulse
    roll_deg = -fall_dir * (155.0 + var["torso_jitter"] * 1.4) * g
    hop_y = -math.sin(min(1.0, c / 0.75) * math.pi) * max(4.0, vis_h * 0.16)
    shift_x = fall_dir * (6.0 * g + var["slide_px"] * settle_t)
    ground_y = float(anchor_bot - bottom_pad) * (1.0 - g) + float(anchor_bot - 2) * g

    _draw_dynamic_ground_shadow(
        surface,
        anchor_cx + int(round(shift_x)),
        base_sh_y,
        int(round(base_sh_rx * (1.0 + g * 0.30))),
        int(round(base_sh_ry * (1.0 + g * 0.22))),
        int(round(148 * ((fade_a / 255.0) ** 1.2))),
    )

    if fade_a > 4:
        nw = max(4, int(round(w * max(0.55, sx))))
        nh = max(4, int(round(h * max(0.35, sy))))
        curled = pygame.transform.smoothscale(clean_tok, (nw, nh))
        curled.fill((210, 232, 198, 255), special_flags=pygame.BLEND_RGBA_MULT)
        rot = pygame.transform.rotozoom(curled, roll_deg, 1.0)
        rot.set_alpha(max(0, fade_a))
        rbb = rot.get_bounding_rect(min_alpha=24)
        spr_x = int(round(anchor_cx - rot.get_width() * 0.5 + shift_x))
        spr_y = int(round(ground_y - (rbb.bottom if rbb.height > 0 else rot.get_height()) + hop_y))
        surface.blit(rot, (spr_x, spr_y))

    # Dark forest/emerald venom ichor spatter & subdued glistening puddle timed to impact (zero bright red!)
    if u >= 0.16:
        iu = (u - 0.16) / 0.84
        pa = int(round(210 * (1.0 - max(0.0, (iu - 0.45) / 0.55))))
        if pa > 6:
            ov = pygame.Surface((220, 220), pygame.SRCALPHA)
            ocx, ocy = 110, 148
            pool_x = ocx + int(round(shift_x * 0.6))
            prx = int(round(8 + iu * 24))
            pry = int(round(3 + iu * 9))
            pygame.draw.ellipse(ov, (26, 72, 24, max(0, int(pa * 0.65))), (pool_x - prx, ocy - pry, prx * 2, pry * 2))
            pygame.draw.ellipse(ov, (44, 104, 34, max(0, int(pa * 0.45))), (pool_x - int(prx * 0.68), ocy - int(pry * 0.62), int(prx * 1.36), int(pry * 1.24)))
            venom_palette = ((78, 146, 42), (54, 110, 32), (104, 168, 52), (42, 92, 28))
            for k in range(10):
                a = -math.pi * 0.90 + (k / 9.0) * (math.pi * 0.80)
                spd = 20.0 + (k % 4) * 9.0
                vx = math.cos(a) * spd
                vy = math.sin(a) * spd - 9.0
                dx_i = pool_x + math.cos(a) * 5.0 + vx * iu
                dy_i = min(ocy + 2, ocy - vis_h * 0.26 + vy * iu + 58.0 * (iu * iu))
                col = venom_palette[k % len(venom_palette)]
                prev_iu = max(0.0, iu - 0.08)
                px_i = pool_x + math.cos(a) * 5.0 + vx * prev_iu
                py_i = min(ocy + 2, ocy - vis_h * 0.26 + vy * prev_iu + 58.0 * (prev_iu * prev_iu))
                pygame.draw.line(ov, (*col, max(0, int(pa * 0.60))), (px_i, py_i), (dx_i, dy_i), 2)
                pygame.draw.ellipse(ov, (*col, pa), (int(dx_i) - 2, int(dy_i) - 2, 5, 3))
            surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


def _render_spectral_dissolve(
    surface: pygame.Surface,
    base_tok: pygame.Surface,
    *,
    u: float,
    anchor_cx: int,
    anchor_bot: int,
    is_crimson_ghost: bool,
) -> None:
    """Wraiths, Shadows, Specters: horizontal tattered-shroud smoke ribbons curling upward + lingering hollow eyes!"""
    w, h = base_tok.get_size()
    bb = base_tok.get_bounding_rect(min_alpha=24)
    if bb.width < 4 or bb.height < 12:
        bb = pygame.Rect(0, 0, w, h)
    vis_h = max(12, bb.height)

    mist_c1 = (212, 46, 58) if is_crimson_ghost else (84, 174, 212)
    mist_c2 = (255, 164, 128) if is_crimson_ghost else (188, 240, 255)
    tint_rgb = (255, 148, 152, 255) if is_crimson_ghost else (148, 218, 252, 255)

    # 1. Soft layered vertical spectral haze wisps curling upward (feathered ellipses & thin vertical ribbons, zero polka dots!)
    ov = pygame.Surface((220, 220), pygame.SRCALPHA)
    ocx, ocy = 110, 148
    fade = math.sin(u * math.pi)
    pa = int(round(175 * fade))
    if pa > 6:
        # Soft diffuse core aura rising with the dissipating shroud
        core_y = ocy - int(round(vis_h * 0.45 + u * 26.0))
        for layer_r, layer_a in ((26, 0.11), (18, 0.16), (11, 0.22)):
            rx = int(round(layer_r * (1.0 - 0.25 * u)))
            ry = int(round(layer_r * (1.45 + 0.45 * u)))
            pygame.draw.ellipse(ov, (*mist_c1, max(0, int(pa * layer_a))), (ocx - rx, core_y - ry, rx * 2, ry * 2))
        # 7 thin sinuous rising smoke-tendrils curling upward off the shoulders & hem
        for k in range(7):
            spread = (k - 3.0) / 3.0
            pts: list[tuple[int, int]] = []
            base_x = ocx + spread * (14.0 - 4.0 * u)
            base_y = ocy - 10.0 - (k % 3) * 8.0 - u * (24.0 + (k % 3) * 8.0)
            for si in range(6):
                sf = si / 5.0
                wx = base_x + math.sin(u * 8.5 + sf * 3.8 + k * 1.1) * (3.5 + 4.5 * sf)
                wy = base_y - sf * (18.0 + u * 22.0)
                pts.append((int(round(wx)), int(round(wy))))
            col = mist_c1 if k % 2 == 0 else mist_c2
            pygame.draw.lines(ov, (*col, max(0, int(pa * 0.34))), False, pts, 3 if k % 2 == 0 else 2)
    surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))

    # 2. Shred the actual sprite into 14 horizontal tattered shroud ribbons curling upward into smoke!
    if u < 0.92:
        su = u / 0.92
        bands = 14
        band_h = max(1, h // bands)
        base_x = anchor_cx - w // 2
        base_y = anchor_bot - h
        for bi in range(bands):
            by = bi * band_h
            bh = (h - by) if bi == bands - 1 else band_h
            if bh <= 0:
                continue
            # Lower hem shreds away earliest; hood/shoulders linger briefly as rising smoke curls
            frac_down = bi / float(max(1, bands - 1))  # 0 = top hood, 1 = bottom tattered hem
            band_u = max(0.0, min(1.0, su * 1.22 - (1.0 - frac_down) * 0.22))
            band_alpha = int(round(238 * max(0.0, (1.0 - band_u) ** 1.25)))
            if band_alpha <= 6:
                continue
            shear = int(round(math.sin(su * 9.0 + bi * 0.72) * (2.0 + 15.0 * band_u) * (0.42 + 0.58 * frac_down)))
            rise = int(round((12.0 + 30.0 * (1.0 - frac_down * 0.40)) * (band_u ** 1.30)))
            sl = base_tok.subsurface(pygame.Rect(0, by, w, bh)).copy()
            sl.fill(tint_rgb, special_flags=pygame.BLEND_RGBA_MULT)
            sl.set_alpha(band_alpha)
            surface.blit(sl, (base_x + shear, base_y + by - rise))

    # 3. Eerie lingering hollow eye-glints hovering in the rising mist for a beat longer before snuffing out!
    if 0.12 <= u <= 0.94:
        eye_env = math.sin(((u - 0.12) / 0.82) * math.pi)
        eye_a = int(round(240 * (eye_env ** 0.7)))
        if eye_a > 8:
            eye_y = int(round(anchor_bot - h + bb.top + vis_h * 0.19 - u * 24.0))
            eye_cx = anchor_cx + int(round(math.sin(u * 6.5) * 3.0))
            eye_dx = max(3, int(round(bb.width * 0.11)))
            es = pygame.Surface((14, 14), pygame.SRCALPHA)
            pygame.draw.circle(es, (*mist_c1, int(eye_a * 0.45)), (7, 7), 6)
            pygame.draw.circle(es, (*mist_c2, eye_a), (7, 7), 2)
            surface.blit(es, (eye_cx - eye_dx - 7, eye_y - 7))
            surface.blit(es, (eye_cx + eye_dx - 7, eye_y - 7))


def _render_water_melt(
    surface: pygame.Surface,
    clean_tok: pygame.Surface,
    *,
    u: float,
    anchor_cx: int,
    anchor_bot: int,
    base_sh_rx: int,
    base_sh_ry: int,
    base_sh_y: int,
) -> None:
    """Doppelganger canon AD&D death: stolen form ripples and melts downward into blackened water!"""
    w, h = clean_tok.get_size()
    bb = clean_tok.get_bounding_rect(min_alpha=24)
    vis_h = max(12, bb.height if bb.height > 0 else h)
    ground_y = anchor_bot - 2

    fade_a = 255 if u < 0.72 else int(round(255.0 * (max(0.0, 1.0 - (u - 0.72) / 0.28) ** 1.35)))

    # Expanding dark obsidian / blackened-water pool & concentric liquid ripples on the flagstones
    ov = pygame.Surface((220, 220), pygame.SRCALPHA)
    ocx, ocy = 110, 148
    pool_u = min(1.0, u / 0.72)
    pool_a = int(round(215 * (fade_a / 255.0)))
    if pool_a > 6:
        prx = int(round(max(base_sh_rx, 14) + pool_u * 26))
        pry = int(round(max(base_sh_ry, 5) + pool_u * 10))
        pygame.draw.ellipse(ov, (10, 14, 22, int(pool_a * 0.85)), (ocx - prx, ocy - pry, prx * 2, pry * 2))
        pygame.draw.ellipse(ov, (24, 32, 46, int(pool_a * 0.72)), (ocx - int(prx * 0.80), ocy - int(pry * 0.76), int(prx * 1.60), int(pry * 1.52)))
        # Subtle specular sheen across the blackened water surface
        pygame.draw.ellipse(ov, (68, 86, 114, int(pool_a * 0.24)), (ocx - int(prx * 0.45), ocy - int(pry * 0.42), int(prx * 0.90), int(pry * 0.62)))
        # Two staggered concentric liquid ripples glistening softly across the blackened water
        for ri in range(2):
            ru = (u * 1.45 + ri * 0.45) % 1.0
            rrx = max(6, int(round(prx * (0.28 + 0.74 * ru))))
            rry = max(3, int(round(pry * (0.28 + 0.74 * ru))))
            ra = int(round(pool_a * math.sin(ru * math.pi) * 0.52))
            if ra > 6:
                pygame.draw.ellipse(ov, (104, 128, 158, ra), (ocx - rrx, ocy - rry, rrx * 2, rry * 2), 1)
    surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))

    # Melting body: horizontal liquid-wobble bands sinking smoothly INTO the blackened water plane!
    if u < 0.76:
        mu = u / 0.76
        sink_px = int(round((mu ** 1.65) * (vis_h + 6)))
        bands = 12
        band_h = max(1, h // bands)
        base_x = anchor_cx - w // 2
        base_y = anchor_bot - h + sink_px
        melt_alpha = int(round(245 * (1.0 - mu * 0.55)))
        for bi in range(bands):
            by = bi * band_h
            bh = (h - by) if bi == bands - 1 else band_h
            dest_y = base_y + by
            # Clip strictly at the water surface (`ground_y`) so the body melts INTO the puddle!
            if dest_y >= ground_y or bh <= 0:
                continue
            draw_h = min(bh, ground_y - dest_y)
            if draw_h <= 0:
                continue
            wobble = int(round(math.sin(mu * 18.0 + bi * 0.95) * (1.5 + 5.5 * mu)))
            sl = clean_tok.subsurface(pygame.Rect(0, by, w, draw_h)).copy()
            # Darken toward wet blackened mercury as it melts
            dark = max(0, min(255, int(round(255 - 155 * mu))))
            sl.fill((dark, min(255, int(dark * 1.05)), min(255, int(dark * 1.18)), 255), special_flags=pygame.BLEND_RGBA_MULT)
            sl.set_alpha(melt_alpha)
            surface.blit(sl, (base_x + wobble, dest_y))

    # Small dark ink droplets splashing upward where the torso collapses into the pool
    if 0.18 <= u <= 0.84:
        du = (u - 0.18) / 0.66
        da = int(round(195 * (1.0 - du)))
        if da > 6:
            splash = pygame.Surface((160, 120), pygame.SRCALPHA)
            scx, scy = 80, 96
            for k in range(8):
                ang = -math.pi * 0.85 + (k / 7.0) * (math.pi * 0.70)
                spd = 14.0 + (k % 3) * 8.0
                dx_d = scx + math.cos(ang) * spd * du
                dy_d = min(scy, scy + math.sin(ang) * spd * du + 38.0 * (du * du))
                pygame.draw.circle(splash, (42, 54, 72, da), (int(dx_d), int(dy_d)), 2)
                pygame.draw.circle(splash, (124, 146, 174, int(da * 0.75)), (int(dx_d), int(dy_d) - 1), 1)
            surface.blit(splash, (anchor_cx - scx, ground_y - scy))


def _render_cultist_fall(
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
    """Mortal robed Cultists & Dark Elf Manipulators: articulated biped collapse + faint Wyrd spark fizzle."""
    var = _death_variation(death_seed, flip_x)
    fall_dir = var["fall_dir"]

    _render_biped_collapse(
        surface,
        clean_tok,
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

    # Restrained faint violet Wyrd-spark & dark incense wisp fizzling out of the fallen robes
    if u >= 0.42:
        du = min(1.0, (u - 0.42) / 0.58)
        sa = int(round(195 * ((1.0 - du) ** 1.25)))
        if sa > 6:
            ov = pygame.Surface((200, 180), pygame.SRCALPHA)
            ocx, ocy = 100, 134
            imp_x = ocx + int(round(fall_dir * 12.0))
            for k in range(7):
                ang = k * (math.tau / 7.0) + du * 2.1
                px = imp_x + int(round(math.cos(ang) * (6.0 + du * 16.0)))
                py = ocy - int(round(5.0 + du * (18.0 + (k % 3) * 6.0)))
                col = (182, 118, 242) if k % 2 == 0 else (126, 204, 238)
                pygame.draw.circle(ov, (*col, max(0, int(sa * 0.42))), (px, py), 3)
                pygame.draw.circle(ov, (236, 214, 255, sa), (px, py), 1)
            surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


def _render_banish_rift(
    surface: pygame.Surface,
    clean_tok: pygame.Surface,
    *,
    f: float,
    anchor_cx: int,
    anchor_bot: int,
    base_sh_rx: int,
    base_sh_ry: int,
    base_sh_y: int,
    flip_x: bool,
    death_seed: int,
) -> None:
    """Tear open a vertical Quantum Tunnel rift and pull the creature wingtip-last offworld.

    Zero melee stagger, zero cardboard tip-over:
      - Beat 1 (0.00..0.22): Jagged vertical Quantum Tunnel splits open behind the creature as gravity lifts it slightly.
      - Beat 2 (0.22..0.80): 18 horizontal strips whip inward core-first into the glowing abyssal throat with spatial lightning.
      - Beat 3 (0.80..1.00): Rift pinches into a razor cyan-white seam and snaps shut with an offworld shockwave ring.
    """
    w, h = clean_tok.get_size()
    bb = clean_tok.get_bounding_rect(min_alpha=24)
    if bb.width < 4 or bb.height < 8:
        bb = pygame.Rect(0, 0, w, h)
    vis_h = max(16, bb.height)
    bottom_pad = max(0, h - bb.bottom)

    fall_dir = 1.0 if flip_x else -1.0
    rift_cx = anchor_cx + int(round(fall_dir * 4.0))
    rift_cy = anchor_bot - bottom_pad - int(round(vis_h * 0.52))

    # Rift envelope: tears open (0.00..0.24), holds roaring open (0.24..0.78), pinches shut (0.78..0.96)
    max_rift_h = vis_h * 0.50
    max_rift_w = max(16.0, min(32.0, w * 0.22))
    if f < 0.24:
        open_t = _smoothstep(0.0, 0.24, f)
        rift_h = max(8.0, max_rift_h * open_t)
        rift_w = max(2.0, max_rift_w * (open_t ** 1.35))
        rift_alpha = min(1.0, open_t * 1.35)
    elif f < 0.78:
        pulse = 1.0 + 0.06 * math.sin(f * 32.0 + death_seed)
        rift_h = max_rift_h * pulse
        rift_w = max_rift_w * pulse
        rift_alpha = 1.0
    else:
        close_t = max(0.0, min(1.0, (f - 0.78) / 0.18))
        rift_h = max_rift_h * max(0.10, 1.0 - close_t * 0.65)
        rift_w = max(1.0, max_rift_w * ((1.0 - close_t) ** 1.9))
        rift_alpha = max(0.0, 1.0 - max(0.0, (f - 0.86) / 0.14))

    ov_w = max(240, w + 120)
    ov_h = max(240, h + 120)
    ov_back = pygame.Surface((ov_w, ov_h), pygame.SRCALPHA)
    ocx = ov_w // 2
    ocy = ov_h // 2

    def _rift_poly(rx: float, ry: float, jag_amp: float, phase: float) -> list[tuple[int, int]]:
        """Build a razor-tipped vertical almond/spindle dimensional tear (widest at belly, pointed at top & bottom)."""
        pts: list[tuple[int, int]] = []
        n_pts = 24
        for i in range(n_pts):
            a = (i / float(n_pts)) * math.tau
            ca = math.cos(a)
            sa = math.sin(a)
            # Pinch horizontal width smoothly to 0 at top/bottom tips (|sa| -> 1), widest at equator (sa == 0)
            belly = max(0.0, 1.0 - abs(sa) ** 1.65)
            jag = 1.0 + jag_amp * math.sin(i * 3.1 + phase) * belly
            px = ocx + int(round(math.copysign(1.0, ca) * (abs(ca) ** 0.85) * rx * (0.28 + 0.72 * belly) * jag))
            py = ocy + int(round(sa * ry * (1.0 + jag_amp * 0.18 * math.cos(i * 2.3 + phase))))
            pts.append((px, py))
        return pts

    # 1. Ground shadow stretches & shrinks inward beneath the levitating creature
    pull_all = max(0.0, min(1.0, (f - 0.20) / 0.58))
    if f < 0.80:
        sh_scale = max(0.12, 1.0 - pull_all ** 1.4)
        sh_a = int(round(155.0 * sh_scale))
        if sh_a > 6:
            _draw_dynamic_ground_shadow(
                surface,
                int(round(anchor_cx * (1.0 - pull_all) + rift_cx * pull_all)),
                base_sh_y,
                max(4, int(round(base_sh_rx * sh_scale))),
                max(2, int(round(base_sh_ry * sh_scale))),
                sh_a,
            )

    # 2. Back layer of the Quantum Tunnel (feathered deep violet corona -> electric-cyan rim -> pitch-black abyssal throat)
    if rift_alpha > 0.02 and f < 0.96:
        phase = f * 16.0 + (death_seed % 19) * 0.4
        halo_pts = _rift_poly(rift_w * 2.15 + 10.0, rift_h * 1.18 + 8.0, 0.14, phase * 0.8)
        outer_pts = _rift_poly(rift_w * 1.55 + 4.0, rift_h * 1.08 + 4.0, 0.12, phase)
        mid_pts = _rift_poly(rift_w * 1.12 + 1.5, rift_h * 1.02 + 1.5, 0.09, phase * 1.25 + 1.1)
        core_pts = _rift_poly(rift_w * 0.84, rift_h * 0.90, 0.06, phase * 0.9 + 2.2)
        pygame.draw.polygon(ov_back, (88, 34, 176, int(round(52 * rift_alpha))), halo_pts)
        pygame.draw.polygon(ov_back, (124, 58, 224, int(round(98 * rift_alpha))), outer_pts)
        pygame.draw.polygon(ov_back, (158, 108, 255, int(round(165 * rift_alpha))), mid_pts)
        pygame.draw.polygon(ov_back, (7, 4, 16, int(round(244 * rift_alpha))), core_pts)
        pygame.draw.polygon(ov_back, (132, 232, 255, int(round(215 * rift_alpha))), mid_pts, 2)
        # Subtle inner abyssal star-glints inside the offworld void
        if rift_w > 6.0:
            for gi in range(5):
                gy = ocy + int(round(((gi - 2) / 2.6) * rift_h * 0.65))
                gx = ocx + int(round(math.sin(f * 14.0 + gi * 2.1) * rift_w * 0.35))
                pygame.draw.circle(ov_back, (165, 228, 255, int(round(145 * rift_alpha))), (gx, gy), 1)
        if f >= 0.78:
            # Blazing razor seam right before snap-shut
            seam_a = int(round(250 * rift_alpha))
            pygame.draw.line(
                ov_back,
                (238, 250, 255, seam_a),
                (ocx, int(round(ocy - rift_h))),
                (ocx, int(round(ocy + rift_h))),
                2,
            )
        surface.blit(ov_back, (rift_cx - ocx, rift_cy - ocy))

    # 3. Monster sucked core-first into the Quantum Tunnel via 18 horizontal scan-ribbons
    if f < 0.82:
        lift_y = -int(round(_smoothstep(0.0, 0.24, f) * 5.0 * (1.0 - pull_all * 0.5)))
        shudder_x = int(round(math.sin(f * 58.0) * 2.2 * (1.0 - pull_all))) if f < 0.28 else 0
        n_strips = 18
        top_y = bb.top
        bot_y = bb.bottom
        strip_span = max(1.0, float(bot_y - top_y))

        for si in range(n_strips):
            y0 = top_y + int(round((si * strip_span) / n_strips))
            y1 = top_y + int(round(((si + 1) * strip_span) / n_strips))
            sh_px = y1 - y0
            if sh_px <= 0:
                continue
            yn = (si + 0.5) / float(n_strips)
            # Core/chest pulls into the tunnel first; wingtips, horns & tail trail slightly behind!
            mid_weight = 0.48 + 0.52 * math.sin(yn * math.pi)
            if pull_all <= 0.0:
                su = 0.0
            else:
                su = max(0.0, min(1.0, (pull_all * (0.86 + 0.44 * mid_weight) - (1.0 - mid_weight) * 0.18)))
            if su >= 0.995:
                continue

            sub = clean_tok.subsurface(pygame.Rect(0, y0, w, sh_px))
            # Horizontal pinch as the strip enters the narrow vertical rift throat
            width_scale = max(0.03, (1.0 - su ** 1.45))
            nw = max(2, int(round(w * width_scale)))
            nh = max(1, int(round(sh_px * (1.0 - (su ** 2.2) * 0.35))))
            strip_s = pygame.transform.smoothscale(sub, (nw, nh))

            # Progressive violet-cyan phase shift as flesh crosses the event horizon
            if su > 0.14 or f < 0.22:
                tint_t = max(su, 0.28 * math.sin(min(1.0, f / 0.22) * math.pi) if f < 0.22 else 0.0)
                r_m = int(round(255 - 70 * tint_t))
                g_m = int(round(255 - 55 * tint_t))
                b_m = 255
                strip_s.fill((r_m, g_m, b_m, 255), special_flags=pygame.BLEND_RGBA_MULT)
                if su > 0.52:
                    glow = int(round((su - 0.52) / 0.48 * 155))
                    strip_s.fill((glow // 2, min(255, int(glow * 0.85)), min(255, glow), 0), special_flags=pygame.BLEND_RGB_ADD)

            if su > 0.65:
                strip_a = int(round(255.0 * max(0.0, 1.0 - (su - 0.65) / 0.35)))
                strip_s.set_alpha(strip_a)

            # Pull strip center laterally into rift_cx & gently toward rift_cy
            base_cx = float(anchor_cx + shudder_x)
            wave_x = math.sin(yn * 9.0 + f * 22.0) * 3.5 * su * (1.0 - su)
            strip_cx = base_cx * (1.0 - su ** 1.25) + float(rift_cx) * (su ** 1.25) + wave_x
            orig_y = float(anchor_bot - h + y0 + lift_y)
            strip_y = orig_y * (1.0 - (su ** 2.0) * 0.48) + float(rift_cy - nh // 2) * ((su ** 2.0) * 0.48)
            surface.blit(strip_s, (int(round(strip_cx - nw * 0.5)), int(round(strip_y))))

    # 4. Foreground spatial lightning arcs, inward offworld motes & final snap-shut shockwave!
    ov_front = pygame.Surface((ov_w, ov_h), pygame.SRCALPHA)
    if f < 0.86:
        # Inward spiraling offworld motes & spatial suction streaks
        for k in range(14):
            kt = (f * 2.1 + k * 0.17 + (death_seed % 7) * 0.09) % 1.0
            ang = k * (math.tau / 14.0) + kt * 3.2
            rad_start = max(28.0, w * 0.54)
            r = rad_start * ((1.0 - kt) ** 1.25)
            mx = ocx + int(round(math.cos(ang) * r))
            my = ocy + int(round(math.sin(ang) * r * 0.66))
            tx = ocx + int(round(math.cos(ang) * min(rad_start, r + 9.0)))
            ty = ocy + int(round(math.sin(ang) * min(rad_start, r + 9.0) * 0.66))
            ma = int(round(230 * math.sin(kt * math.pi) * min(1.0, (0.86 - f) / 0.14)))
            if ma > 8:
                col = (138, 236, 255) if k % 2 == 0 else (196, 128, 255)
                pygame.draw.line(ov_front, (*col, ma), (tx, ty), (mx, my), 2)
                pygame.draw.circle(ov_front, (245, 248, 255, ma), (mx, my), 1)

        # Jagged spatial lightning crackles along the rift rim
        if rift_alpha > 0.25:
            for li in range(5):
                side = -1 if li % 2 == 0 else 1
                la = int(round(195 * rift_alpha * (0.55 + 0.45 * math.sin(f * 41.0 + li * 2.3))))
                y_frac = -0.58 + li * 0.29
                rim_x = rift_w * max(0.25, 1.0 - abs(y_frac) ** 1.5)
                p_start = (ocx + int(round(side * rim_x)), ocy + int(round(y_frac * rift_h)))
                p_mid = (
                    p_start[0] + int(round(side * (6 + (li % 3) * 4))),
                    p_start[1] + int(round(math.sin(f * 36.0 + li * 1.9) * 7)),
                )
                p_end = (
                    p_mid[0] + int(round(side * (7 + (li % 2) * 5))),
                    p_mid[1] + int(round(math.cos(f * 29.0 + li * 2.7) * 8)),
                )
                pygame.draw.lines(ov_front, (148, 236, 255, la), False, [p_start, p_mid, p_end], 2)
                pygame.draw.lines(ov_front, (244, 248, 255, la), False, [p_start, p_mid, p_end], 1)

    if f >= 0.78:
        # Final offworld snap-shut shockwave ring & fading quantum stardust
        eu = max(0.0, min(1.0, (f - 0.78) / 0.22))
        ea = int(round(248 * ((1.0 - eu) ** 1.25)))
        if ea > 6:
            r1 = int(round(6 + eu * max(38.0, w * 0.38)))
            r2 = int(round(4 + eu * max(24.0, w * 0.26)))
            pygame.draw.circle(ov_front, (158, 92, 248, int(ea * 0.85)), (ocx, ocy), r1, 2)
            pygame.draw.circle(ov_front, (138, 238, 255, int(ea * 0.75)), (ocx, ocy), r2, 1)
            if eu < 0.44:
                flash_r = max(3, int(round(14 * (1.0 - eu / 0.44))))
                pygame.draw.circle(ov_front, (246, 250, 255, int(round(235 * (1.0 - eu / 0.44)))), (ocx, ocy), flash_r)
            for k in range(10):
                sa = k * (math.tau / 10.0) + 0.18 + (k % 3) * 0.08
                d0 = 7.0 + eu * 16.0
                d1 = 14.0 + eu * (30.0 + (k % 3) * 6.0)
                pygame.draw.line(
                    ov_front,
                    (206, 240, 255, int(ea * 0.88)),
                    (ocx + int(round(math.cos(sa) * d0)), ocy + int(round(math.sin(sa) * d0))),
                    (ocx + int(round(math.cos(sa) * d1)), ocy + int(round(math.sin(sa) * d1))),
                    1,
                )

    surface.blit(ov_front, (rift_cx - ocx, rift_cy - ocy))


def _render_flee_terror(
    surface: pygame.Surface,
    clean_tok: pygame.Surface,
    *,
    f: float,
    anchor_cx: int,
    anchor_bot: int,
    base_sh_rx: int,
    base_sh_ry: int,
    base_sh_y: int,
    flip_x: bool,
) -> None:
    """Render a monster recoiling in terror, turning away, and bolting rapidly into the dungeon gloom."""
    w, h = clean_tok.get_size()
    away_dir = 1.0 if flip_x else -1.0
    if f < 0.18:
        rt = f / 0.18
        shudder = int(round(math.sin(rt * math.pi * 6.0) * 3.5))
        _draw_dynamic_ground_shadow(surface, anchor_cx + shudder, base_sh_y, base_sh_rx, base_sh_ry, 150)
        tok = clean_tok.copy()
        tok.fill((255, 210, 215, 255), special_flags=pygame.BLEND_RGBA_MULT)
        surface.blit(tok, (anchor_cx - w // 2 + shudder, anchor_bot - h))
        return

    fu = (f - 0.18) / 0.82
    run_e = fu ** 1.35
    # Flip horizontally so the routed creature turns its back and bolts away!
    flee_tok = pygame.transform.flip(clean_tok, True, False)
    sc = max(0.24, 1.0 - run_e * 0.72)
    nw = max(4, int(round(w * sc)))
    nh = max(4, int(round(h * sc)))
    scaled = pygame.transform.smoothscale(flee_tok, (nw, nh))
    # Darken into dungeon shadow as it recedes into the corridor
    shade = max(55, int(round(255 - run_e * 170)))
    scaled.fill((shade, shade, min(255, shade + 12), 255), special_flags=pygame.BLEND_RGBA_MULT)
    alpha = int(round(255.0 * max(0.0, 1.0 - max(0.0, (fu - 0.48) / 0.52) ** 1.2)))

    dx = int(round(away_dir * (run_e * 54.0)))
    dy = -int(round(run_e * 24.0 + abs(math.sin(fu * math.pi * 5.0)) * 5.5 * (1.0 - run_e * 0.5)))
    if alpha > 6:
        _draw_dynamic_ground_shadow(
            surface,
            anchor_cx + dx,
            base_sh_y - int(round(run_e * 20.0)),
            max(4, int(round(base_sh_rx * sc))),
            max(2, int(round(base_sh_ry * sc))),
            int(round(135 * (alpha / 255.0))),
        )
        scaled.set_alpha(alpha)
        surface.blit(scaled, (anchor_cx + dx - nw // 2, anchor_bot + dy - nh))


def _render_gravity_crush(
    surface: pygame.Surface,
    clean_tok: pygame.Surface,
    *,
    f: float,
    anchor_cx: int,
    anchor_bot: int,
    base_sh_rx: int,
    base_sh_ry: int,
    base_sh_y: int,
) -> None:
    """Crush the creature violently into a pitch-black obsidian Quantum singularity and snap out of existence."""
    w, h = clean_tok.get_size()
    bb = clean_tok.get_bounding_rect(min_alpha=24)
    vis_h = max(16, bb.height if bb.height > 0 else h)
    bottom_pad = max(0, h - (bb.bottom if bb.height > 0 else h))
    core_x = anchor_cx
    core_y = anchor_bot - bottom_pad - int(round(vis_h * 0.48))

    ov_w = max(240, w + 100)
    ov_h = max(240, h + 100)
    ov = pygame.Surface((ov_w, ov_h), pygame.SRCALPHA)
    ocx, ocy = ov_w // 2, ov_h // 2

    if f < 0.72:
        cu = f / 0.72
        sc = max(0.05, 1.0 - cu ** 1.65 * 0.94)
        _draw_dynamic_ground_shadow(
            surface,
            anchor_cx,
            base_sh_y,
            max(3, int(round(base_sh_rx * sc))),
            max(2, int(round(base_sh_ry * sc))),
            int(round(155 * (1.0 - cu))),
        )
        nw = max(4, int(round(w * sc)))
        nh = max(4, int(round(h * sc)))
        tok = pygame.transform.smoothscale(clean_tok, (nw, nh))
        rot = pygame.transform.rotozoom(tok, cu * 24.0, 1.0)
        dark = max(85, int(round(255 - cu * 145)))
        rot.fill((min(255, dark + 35), dark, min(255, dark + 75), 255), special_flags=pygame.BLEND_RGBA_MULT)
        rot.set_alpha(max(0, int(round(255 * (1.0 - cu * 0.35)))))
        surface.blit(rot, (core_x - rot.get_width() // 2, core_y - rot.get_height() // 2))

        # Obsidian black-hole event horizon & warped violet accretion ring
        eh_r = max(4, int(round(6 + math.sin(cu * math.pi) * 16)))
        pygame.draw.circle(ov, (112, 48, 208, int(round(95 * cu))), (ocx, ocy), eh_r + 12)
        pygame.draw.circle(ov, (154, 86, 255, int(round(185 * cu))), (ocx, ocy), eh_r + 5, 2)
        pygame.draw.circle(ov, (7, 3, 15, int(round(246 * cu))), (ocx, ocy), eh_r)
        pygame.draw.circle(ov, (215, 180, 255, int(round(220 * cu))), (ocx, ocy), eh_r + 1, 1)
        for k in range(14):
            kt = (cu * 1.9 + k * 0.19) % 1.0
            a = k * (math.tau / 14.0) + kt * 5.2
            r = max(3.0, (48.0 * ((1.0 - kt) ** 1.3)))
            px = ocx + int(round(math.cos(a) * r))
            py = ocy + int(round(math.sin(a) * r))
            tx = ocx + int(round(math.cos(a - 0.18) * (r + 7.0)))
            ty = ocy + int(round(math.sin(a - 0.18) * (r + 7.0)))
            ma = int(round(220 * math.sin(kt * math.pi)))
            pygame.draw.line(ov, (190, 126, 255, ma), (tx, ty), (px, py), 2)
    else:
        eu = (f - 0.72) / 0.28
        ea = int(round(250 * ((1.0 - eu) ** 1.25)))
        if ea > 6:
            pygame.draw.circle(ov, (162, 86, 255, ea), (ocx, ocy), int(round(8 + eu * 48)), 3)
            pygame.draw.circle(ov, (238, 224, 255, ea), (ocx, ocy), max(2, int(round(14 * (1.0 - eu)))))
    surface.blit(ov, (core_x - ocx, core_y - ocy))


def _render_quantum_disentangle(
    surface: pygame.Surface,
    clean_tok: pygame.Surface,
    *,
    f: float,
    anchor_cx: int,
    anchor_bot: int,
    base_sh_rx: int,
    base_sh_ry: int,
    base_sh_y: int,
) -> None:
    """Split the creature into shimmering parallel-reality phase echoes and unweave it into quantum dust."""
    w, h = clean_tok.get_size()
    bb = clean_tok.get_bounding_rect(min_alpha=24)
    if bb.width < 4 or bb.height < 8:
        bb = pygame.Rect(0, 0, w, h)
    fade = max(0.0, 1.0 - max(0.0, (f - 0.35) / 0.65) ** 1.15)
    if fade > 0.03:
        _draw_dynamic_ground_shadow(surface, anchor_cx, base_sh_y, base_sh_rx, base_sh_ry, int(round(145 * fade)))

    # 3 phase-split echoes drifting apart horizontally with horizontal scan-band unweaving
    spread = (f ** 1.2) * 34.0
    echoes = (
        (-spread, (118, 242, 255), int(round(175 * fade))),
        (spread, (198, 118, 255), int(round(175 * fade))),
        (0.0, (240, 248, 255), int(round(245 * max(0.0, 1.0 - f * 1.15)))),
    )
    n_bands = 14
    span = max(1.0, float(bb.bottom - bb.top))
    for ex_dx, tint, base_a in echoes:
        if base_a <= 6:
            continue
        for bi in range(n_bands):
            # Alternating bands phase out asynchronously like a breaking quantum waveform
            band_thresh = 0.25 + ((bi * 7) % n_bands) / float(n_bands) * 0.62
            if f > band_thresh + 0.22:
                continue
            bu = max(0.0, min(1.0, (f - band_thresh) / 0.22)) if f > band_thresh else 0.0
            ba = int(round(base_a * (1.0 - bu)))
            if ba <= 6:
                continue
            y0 = bb.top + int(round((bi * span) / n_bands))
            y1 = bb.top + int(round(((bi + 1) * span) / n_bands))
            bh = y1 - y0
            if bh <= 0:
                continue
            sub = clean_tok.subsurface(pygame.Rect(0, y0, w, bh)).copy()
            sub.fill((*tint, 255), special_flags=pygame.BLEND_RGBA_MULT)
            sub.set_alpha(ba)
            jit = math.sin(bi * 2.1 + f * 30.0) * (2.5 + 10.0 * bu)
            surface.blit(sub, (int(round(anchor_cx - w * 0.5 + ex_dx + jit)), anchor_bot - h + y0 - int(round(bu * 6.0))))

    # Rising cyan-violet quantum motes
    ov = pygame.Surface((220, 220), pygame.SRCALPHA)
    ocx, ocy = 110, 148
    ma = int(round(220 * math.sin(min(1.0, f) * math.pi)))
    if ma > 8:
        for k in range(14):
            ang = k * 1.9 + f * 4.0
            px = ocx + int(round(math.sin(ang) * (16 + f * 36)))
            py = ocy - int(round(12 + ((k * 17) % 44) + f * 32))
            col = (128, 244, 255) if k % 2 == 0 else (196, 126, 255)
            pygame.draw.circle(ov, (*col, ma), (px, py), 2)
        surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


def _render_petrify_crumble(
    surface: pygame.Surface,
    clean_tok: pygame.Surface,
    *,
    f: float,
    anchor_cx: int,
    anchor_bot: int,
    base_sh_rx: int,
    base_sh_ry: int,
    base_sh_y: int,
    death_seed: int,
) -> None:
    """Turn the creature to cold carved granite, flash fracture cracks, and crumble into falling stone rubble."""
    w, h = clean_tok.get_size()
    bb = clean_tok.get_bounding_rect(min_alpha=24)
    vis_h = max(16, bb.height if bb.height > 0 else h)
    bottom_pad = max(0, h - (bb.bottom if bb.height > 0 else h))
    ov = pygame.Surface((240, 240), pygame.SRCALPHA)
    ocx, ocy = 120, 168

    if f < 0.56:
        # Phase 1: Stone creeps across flesh -> cold granite statue with glowing white-grey fracture cracks
        st = min(1.0, f / 0.34)
        _draw_dynamic_ground_shadow(surface, anchor_cx, base_sh_y, base_sh_rx, base_sh_ry, 155)
        tok = clean_tok.copy()
        # Shift toward cool lifeless granite grey
        r_m = int(round(255 - 102 * st))
        g_m = int(round(255 - 98 * st))
        b_m = int(round(255 - 92 * st))
        tok.fill((r_m, g_m, b_m, 255), special_flags=pygame.BLEND_RGBA_MULT)
        tok.fill((int(round(46 * st)), int(round(48 * st)), int(round(54 * st)), 0), special_flags=pygame.BLEND_RGB_ADD)
        shudder = int(round(math.sin(f * 64.0) * 2.0)) if f > 0.36 else 0
        surface.blit(tok, (anchor_cx - w // 2 + shudder, anchor_bot - h))

        if f >= 0.32:
            ct = min(1.0, (f - 0.32) / 0.24)
            ca = int(round(235 * ct))
            mid_y = ocy - bottom_pad - int(round(vis_h * 0.48))
            for ci in range(5):
                ang = (ci - 2) * 0.55 + (death_seed % 5) * 0.1
                r_c = vis_h * 0.36 * ct
                p0 = (ocx + int(round((ci - 2) * 4)), mid_y + (ci % 2) * 6 - 3)
                p1 = (p0[0] + int(round(math.cos(ang) * r_c * 0.55)), p0[1] + int(round(math.sin(ang) * r_c * 0.55)))
                p2 = (p1[0] + int(round(math.cos(ang + 0.4) * r_c * 0.5)), p1[1] + int(round(math.sin(ang + 0.4) * r_c * 0.5)))
                pygame.draw.lines(ov, (230, 236, 244, ca), False, [p0, p1, p2], 2)
            surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))
        return

    # Phase 2 (0.56..1.00): Granite statue shatters into tumbling stone rubble & grey dust cloud!
    ru = (f - 0.56) / 0.44
    ra = int(round(240 * ((1.0 - ru) ** 1.25)))
    if ra > 6:
        _draw_dynamic_ground_shadow(
            surface,
            anchor_cx,
            base_sh_y,
            int(round(base_sh_rx * (1.0 + ru * 0.35))),
            base_sh_ry,
            int(round(145 * (1.0 - ru))),
        )
        # Billowing granite dust
        for k in range(8):
            spread = (k - 3.5) / 3.5
            dx = ocx + int(round(spread * (14 + ru * 34)))
            dy = ocy - int(round(6 + ru * (16 + (k % 3) * 8)))
            pygame.draw.circle(ov, (148, 152, 160, max(0, int(ra * 0.42))), (dx, dy), int(round(7 + ru * 8)))
        # 14 tumbling stone rubble chunks falling under gravity
        for k in range(14):
            h_k = ((k + 1) * 2654435761 ^ death_seed) & 0xFFFF
            vx = (((h_k & 0xFF) / 255.0) * 2.0 - 1.0) * 44.0
            start_h = 10.0 + (((h_k >> 8) & 0xFF) / 255.0) * (vis_h * 0.78)
            cy_k = max(0.0, start_h - (ru ** 1.9) * (start_h + 10.0))
            cx_k = ocx + int(round(vx * ru))
            py_k = ocy - int(round(cy_k)) - 2
            sz = 3 + (k % 4)
            col = (128, 132, 140) if k % 2 == 0 else (168, 172, 180)
            pts = [(cx_k - sz, py_k), (cx_k, py_k - sz), (cx_k + sz, py_k + 1), (cx_k - 1, py_k + sz)]
            pygame.draw.polygon(ov, (*col, ra), pts)
        surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


def _pick_dying_exhale_style(monster_key: str) -> tuple[tuple[int, int, int], tuple[int, int, int], str]:
    """Return (primary_rgb, core_rgb, style) for Option C dying elemental breath exhale from a fallen dragon/beast."""
    k = (monster_key or "").lower()
    if "white" in k or "frost" in k or "ice" in k:
        return ((155, 224, 255), (232, 248, 255), "frost")
    if "blue" in k or "leviathan" in k:
        return ((105, 192, 255), (225, 245, 255), "spark")
    if "green" in k or "wyvern" in k or "gojira" in k:
        if "red" not in k and "black" not in k and "blue" not in k and "white" not in k:
            return ((126, 186, 98), (195, 232, 148), "acid")
    if "black" in k or "deepwyrm" in k or "deep_wyrm" in k or "deep wyrm" in k:
        return ((118, 92, 152), (176, 162, 196), "ash")
    if "reptoranicus" in k:
        return ((132, 158, 178), (196, 212, 224), "mist")
    # Red dragons & Ancient Dragon: warm dying ember-cinder exhale
    return ((242, 118, 42), (255, 218, 124), "fire")


def _render_painted_beast_death(
    surface: pygame.Surface,
    death_frames: list[pygame.Surface],
    *,
    u: float,
    anchor_cx: int,
    anchor_bot: int,
    base_sh_rx: int,
    base_sh_ry: int,
    base_sh_y: int,
    flip_x: bool,
    monster_key: str,
) -> None:
    """Option C: True 3-frame hand-painted Diablo-style crash (ZERO squash/tilt/cardboard math) + dying elemental exhale!

    Phases across active death progress `u` (0..1):
      - 0.00..0.24: Pose 0 (Fatal Death Throe — head flung back, jaws agape)
      - 0.24..0.48: Pose 1 (Heavy Collapsing Crash — legs folding, wings crumpling downward)
      - 0.48..1.00: Pose 2 (Slam Impact -> Sprawled Dead Corpse resting solid on the flagstones +
                    low stone-dust shockwave + dying element-matched breath exhale from slack jaws -> clean fade)
    """
    u = max(0.0, min(1.0, float(u)))
    if u < 0.24:
        frame_idx = 0
        # Subtle fatal agony shiver on the killing blow
        jit_x = int(round(math.sin(u * 135.0) * 2.2 * (1.0 - u / 0.24)))
        settle_y = 0
        sprawl_k = 0.0
    elif u < 0.48:
        frame_idx = 1
        jit_x = 0
        settle_y = 0
        sprawl_k = 0.45
    else:
        frame_idx = 2
        su = (u - 0.48) / 0.52
        # Crisp dead-weight thud settle in the first 14% after hitting the stone (zero sprite warping!)
        imp = math.sin(min(1.0, su / 0.16) * math.pi) * math.exp(-3.0 * min(1.0, su / 0.16)) if su < 0.16 else 0.0
        jit_x = 0
        settle_y = int(round(imp * 2.5))
        sprawl_k = 1.0

    # Keep sprawled dead beast 100% solid through u=0.78 so the player savors the kill, then fade smoothly!
    fade_a = 255 if u < 0.78 else int(round(255.0 * (max(0.0, 1.0 - (u - 0.78) / 0.22) ** 1.35)))
    spr = death_frames[min(len(death_frames) - 1, frame_idx)]
    sw, sh = spr.get_size()

    # Dynamic floor-pinned ground shadow widens as the colossal beast sprawls flat onto the flagstones
    sh_rx = max(base_sh_rx, int(round(base_sh_rx * (1.0 + 0.58 * sprawl_k))))
    sh_ry = max(base_sh_ry, int(round(base_sh_ry * (1.0 + 0.34 * sprawl_k))))
    sh_alpha = int(round((165.0 + 48.0 * sprawl_k) * ((fade_a / 255.0) ** 1.25)))
    if sh_alpha > 4:
        _draw_dynamic_ground_shadow(surface, anchor_cx, base_sh_y, sh_rx, sh_ry, sh_alpha)

    # Blit the pure, undistorted painted death pose anchored flush on the floor!
    if fade_a > 4:
        draw_s = spr
        if fade_a < 252:
            draw_s = spr.copy()
            draw_s.fill((255, 255, 255, fade_a), special_flags=pygame.BLEND_RGBA_MULT)
        # Subtle darkening into dungeon floor shadow once dead on the ground
        elif frame_idx == 2:
            draw_s = spr.copy()
            draw_s.fill((236, 232, 238, 255), special_flags=pygame.BLEND_RGBA_MULT)
        surface.blit(draw_s, (anchor_cx - sw // 2 + jit_x, anchor_bot - sh + settle_y))

    # Impact Stone-Dust Shockwave & Option C Dying Elemental Breath Exhale (u >= 0.48)
    if u >= 0.48:
        du = (u - 0.48) / 0.52
        inv_d = max(0.0, 1.0 - du)
        ov_w, ov_h = 260, 200
        ov = pygame.Surface((ov_w, ov_h), pygame.SRCALPHA)
        ocx, ocy = ov_w // 2, ov_h - 46

        # 1. Heavy stone-dust billow kicking out from beneath the crashing carcass (du = 0..0.68)
        if du < 0.72:
            dust_u = du / 0.72
            da = int(round(165 * ((1.0 - dust_u) ** 1.25)))
            if da > 6:
                rx = int(round(24 + dust_u * 64))
                ry = int(round(9 + dust_u * 20))
                pygame.draw.ellipse(ov, (148, 138, 124, max(0, int(da * 0.24))), (ocx - rx, ocy - ry, rx * 2, ry * 2))
                for k in range(10):
                    spread = (k - 4.5) / 4.5
                    px = ocx + int(round(spread * (26 + dust_u * 48)))
                    py = ocy - int(round(3 + dust_u * (16 + (k % 3) * 6)))
                    pygame.draw.circle(ov, (124, 114, 102, max(0, int(da * 0.36))), (px, py), int(6 + dust_u * 7))

        # 2. Option C — Dying Elemental Breath Exhale curling gently out of the fallen beast's slack mouth!
        pcol, ccol, bstyle = _pick_dying_exhale_style(monster_key)
        # Native facing: deep_wyrm faces left natively; all other 5 beasts face right natively; flip_x mirrors!
        native_left = "deep" in (monster_key or "").lower() and "wyrm" in (monster_key or "").lower()
        mouth_dir = -1.0 if (flip_x ^ native_left) else 1.0
        mouth_x = ocx + int(round(mouth_dir * (sw * 0.28)))
        mouth_y = ocy - int(round(sh * 0.14))

        ex_env = math.sin(min(1.0, du * 1.15) * math.pi) * inv_d
        if ex_env > 0.04:
            # 6 curling translucent breath-smoke wisps drifting forward & gently upward from the slack jaw
            for wi in range(6):
                wu = max(0.0, min(1.0, du * 1.35 - wi * 0.08))
                if wu <= 0.0:
                    continue
                wa = int(round(135 * math.sin(wu * math.pi) * inv_d))
                if wa <= 5:
                    continue
                wx = mouth_x + int(round(mouth_dir * (6.0 + wu * (34.0 + wi * 5.0))))
                wy = mouth_y - int(round(wu * (14.0 + (wi % 3) * 6.0) - math.sin(wu * 5.0 + wi) * 3.0))
                wrad = int(round(5.0 + wu * (8.0 + (wi % 2) * 3.0)))
                pygame.draw.circle(ov, (*pcol, int(wa * 0.52)), (wx, wy), wrad)
                pygame.draw.circle(ov, (*ccol, int(wa * 0.42)), (wx, wy), max(2, wrad // 2))
            # Accent flecks: glowing fire embers (Red/Ancient), electric micro-sparks (Blue/Leviathan), or frost/ash motes
            for ei in range(8):
                eu = (du * 1.45 + ei * 0.11) % 1.0
                ea = int(round(215 * math.sin(eu * math.pi) * inv_d))
                if ea <= 8:
                    continue
                ex = mouth_x + int(round(mouth_dir * (4.0 + eu * (42.0 + (ei % 3) * 10.0))))
                ey = mouth_y - int(round(eu * (22.0 + (ei % 4) * 5.0) + math.sin(eu * 8.0 + ei) * 4.0))
                if bstyle == "spark" and ei % 2 == 0:
                    pygame.draw.line(ov, (*ccol, ea), (ex, ey), (ex + int(mouth_dir * 5), ey - 3), 1)
                else:
                    pygame.draw.circle(ov, (*(ccol if ei % 2 == 0 else pcol), ea), (ex, ey), 2 if ei % 3 == 0 else 1)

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
    death_frames: list[pygame.Surface] | None = None,
    monster_key: str = "",
) -> None:
    """Render a dramatic archetype-specific monster death collapse & dissipation particles.

    `frac` progresses from `0.0` (killing blow connects) to `1.0` (fully vanished).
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

    # Bespoke non-corpse spell exits run across the full 0.0..1.0 timeline with zero red melee hit flash!
    if profile == "banish_rift":
        _render_banish_rift(
            surface,
            base_tok,
            f=f,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            base_sh_rx=base_sh_rx,
            base_sh_ry=base_sh_ry,
            base_sh_y=base_sh_y,
            flip_x=flip_x,
            death_seed=death_seed,
        )
        return
    if profile == "flee_terror":
        _render_flee_terror(
            surface,
            base_tok,
            f=f,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            base_sh_rx=base_sh_rx,
            base_sh_ry=base_sh_ry,
            base_sh_y=base_sh_y,
            flip_x=flip_x,
        )
        return
    if profile == "gravity_crush":
        _render_gravity_crush(
            surface,
            base_tok,
            f=f,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            base_sh_rx=base_sh_rx,
            base_sh_ry=base_sh_ry,
            base_sh_y=base_sh_y,
        )
        return
    if profile == "quantum_disentangle":
        _render_quantum_disentangle(
            surface,
            base_tok,
            f=f,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            base_sh_rx=base_sh_rx,
            base_sh_ry=base_sh_ry,
            base_sh_y=base_sh_y,
        )
        return
    if profile == "petrify_crumble":
        _render_petrify_crumble(
            surface,
            base_tok,
            f=f,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            base_sh_rx=base_sh_rx,
            base_sh_ry=base_sh_ry,
            base_sh_y=base_sh_y,
            death_seed=death_seed,
        )
        return

    # Phase 0 (0.00..0.10): crisp impact flash & stagger recoil while the killing blow lands!
    phase0_end = (
        0.10
        if profile in ("warrior_fall", "colossal_topple", "rot_collapse", "bandage_unravel", "cultist_fall", "shatter_bones", "ichor_burst")
        else 0.18
    )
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

    if death_frames and len(death_frames) >= 3 and profile not in ("banish_rift", "flee_terror", "spectral_dissolve"):
        _render_painted_beast_death(
            surface,
            death_frames,
            u=u,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            base_sh_rx=base_sh_rx,
            base_sh_ry=base_sh_ry,
            base_sh_y=base_sh_y,
            flip_x=flip_x,
            monster_key=monster_key,
        )
        return

    if profile == "shatter_bones":
        _render_shatter_bones(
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

    if profile == "bandage_unravel":
        _render_bandage_unravel(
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

    if profile == "rot_collapse":
        _render_rot_collapse(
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

    if profile == "water_melt":
        _render_water_melt(
            surface,
            base_tok,
            u=u,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            base_sh_rx=base_sh_rx,
            base_sh_ry=base_sh_ry,
            base_sh_y=base_sh_y,
        )
        return

    if profile == "spectral_dissolve":
        _render_spectral_dissolve(
            surface,
            base_tok,
            u=u,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            is_crimson_ghost=is_crimson_ghost,
        )
        return

    if profile == "cultist_fall":
        _render_cultist_fall(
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

    if profile == "arcane_implode":
        ov = pygame.Surface((220, 220), pygame.SRCALPHA)
        ocx, ocy = 110, 148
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
        _render_ichor_burst(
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


# ---------------------------------------------------------------------------
# Grand Act I Climax — Wicked Queen Jannbrielle's 4-Act Grimdark Demise
# ---------------------------------------------------------------------------
# Synchronized millisecond-for-millisecond to `assets/sfx/queen_demise.ogg` (4.90s):
#   Act I   (0.00..0.90s): Lethal blow recoil + dark-iron scepter slips, falls, & clatters onto the flagstones
#                          right on the opening iron strike/groan (0.00..0.72s).
#   Act II  (0.85..2.65s): Hollow dread & ash unraveling — knees weaken, dark Wyrd hairline fractures pulse,
#                          charcoal ash & crimson-violet wisps peel off her mantle as the chamber dims.
#   Act III (2.65..3.90s): Dead-heavy stone collapse — synced to the 2.65s seismic boom & 2.88s settling dust;
#                          articulated biped collapse slams her visible ash-cloaked remains onto the floor.
#   Act IV  (3.85..7.60s): Cold stillness over her fallen remains & scepter -> dim pulsing gold-violet glow of
#                          the Wyrd Sword emerges beneath her cloak -> at 5.30s `final_victory.ogg` swells in
#                          while companions rally on the hallway floor -> velvety fade (7.00..7.60s) into end_game.

QUEEN_DEMISE_TOTAL_DURATION = 7.60
QUEEN_DEMISE_VICTORY_MUSIC_AT = 5.30
QUEEN_DEMISE_RALLY_START = 5.20


def queen_demise_camera_shake(age: float) -> tuple[int, int]:
    """Return synchronized `(dx, dy)` screen-tremor pixels for Queen Jannbrielle's demise beats."""
    t = max(0.0, float(age))
    amp = 0.0
    if t < 0.36:
        # Sharp impact recoil on killing blow + scepter release
        amp = 4.5 * ((1.0 - t / 0.36) ** 1.5)
    elif 0.40 <= t < 0.56:
        # Subtle micro-jolt when the iron scepter strikes the flagstones
        amp = 1.6 * (1.0 - (t - 0.40) / 0.16)
    elif 1.40 <= t < 2.65:
        # Low, creeping subterranean tremor as the Queen's power unravels
        amp = 1.3 * ((t - 1.40) / 1.25)
    elif 2.65 <= t < 3.40:
        # Heavy dead-weight seismic slam right on the 2.65s boom!
        amp = 6.5 * ((1.0 - (t - 2.65) / 0.75) ** 1.6)
    if amp <= 0.25:
        return (0, 0)
    dx = int(round(math.sin(t * 78.0) * amp))
    dy = int(round(math.cos(t * 63.0 + 0.9) * amp * 0.72))
    return (dx, dy)


def _draw_queen_scepter(
    surface: pygame.Surface,
    *,
    cx: float,
    cy: float,
    angle_deg: float,
    ember_strength: float,
    alpha: int = 255,
) -> None:
    """Paint Queen Jannbrielle's blackened-iron scepter with spiked bronze sunburst finial at `(cx, cy)`."""
    if alpha <= 4:
        return
    # Local vertical staff canvas (length ~34px, finial at top y=8, pommel tip at y=40)
    sw, sh = 24, 46
    staff = pygame.Surface((sw, sh), pygame.SRCALPHA)
    mx = sw // 2
    # Blackened-iron shaft with subtle metallic edge highlight
    pygame.draw.line(staff, (34, 30, 38, 255), (mx, 11), (mx, 42), 3)
    pygame.draw.line(staff, (92, 86, 98, 235), (mx - 1, 12), (mx - 1, 40), 1)
    # Forged grip collars
    for cy_band in (16, 26, 36):
        pygame.draw.line(staff, (132, 110, 74, 240), (mx - 2, cy_band), (mx + 2, cy_band), 1)
    # Spiked dark-bronze sunburst finial matching her painted token
    fy = 9
    for ang_i in range(6):
        a = ang_i * (math.tau / 6.0) - math.pi * 0.5
        sx = mx + int(round(math.cos(a) * 6.0))
        sy = fy + int(round(math.sin(a) * 6.0))
        pygame.draw.line(staff, (152, 130, 88, 245), (mx, fy), (sx, sy), 1)
    pygame.draw.circle(staff, (64, 52, 42, 255), (mx, fy), 4)
    pygame.draw.circle(staff, (164, 138, 92, 245), (mx, fy), 4, 1)
    # Dying ember core inside the scepter sunburst (subtle warm-violet glint, zero purple blob!)
    if ember_strength > 0.06:
        ea = int(round(195 * max(0.0, min(1.0, ember_strength))))
        pygame.draw.circle(staff, (158, 118, 178, int(ea * 0.34)), (mx, fy), 4)
        pygame.draw.circle(staff, (238, 198, 134, ea), (mx, fy), 1)

    rot = pygame.transform.rotozoom(staff, angle_deg, 1.0)
    if alpha < 255:
        rot.set_alpha(max(0, min(255, alpha)))
    surface.blit(rot, (int(round(cx - rot.get_width() * 0.5)), int(round(cy - rot.get_height() * 0.5))))


def _strip_queen_painted_scepter(clean_tok: pygame.Surface, *, flip_x: bool) -> pygame.Surface:
    """Erase the protruding painted scepter finial & upper shaft from Queen Jannbrielle's sprite once she drops it.

    Leaves her outstretched hand, crown, hair, and crimson cloak 100% intact so there is never a duplicate scepter.
    """
    out = clean_tok.copy()
    w, h = out.get_size()
    x_cut = int(round(w * 0.59))
    y_cut = int(round(h * 0.37))
    if flip_x:
        rect = pygame.Rect(x_cut, 0, max(1, w - x_cut), max(1, y_cut))
    else:
        rect = pygame.Rect(0, 0, max(1, w - x_cut), max(1, y_cut))
    out.fill((0, 0, 0, 0), rect)
    return out


def render_queen_demise_sequence(
    surface: pygame.Surface,
    base_tok: pygame.Surface,
    *,
    age: float,
    tile_x: int,
    tile_y: int,
    ts: int,
    flip_x: bool = False,
    death_seed: int = 138,
) -> None:
    """Render Wicked Queen Jannbrielle's 4-act grimdark demise right on the Depth 20 Long Hallway floor.

    Matches `assets/sfx/queen_demise.ogg` (Take 2 — Hollow Dread & Stone Collapse) and `text/end_game.txt`:
    - Act I  (0.00..0.90s): Lethal impact recoil; her blackened-iron scepter slips from her hand, drops,
                            strikes the flagstones at 0.42s with sparks/dust, hops once, & rests on the stone.
    - Act II (0.85..2.65s): Knees weaken under hollow dread; dark Wyrd hairline fractures pulse briefly while
                            charcoal ash & crimson-violet wisps peel off her cloak into the dimming hall.
    - Act III(2.65..3.90s): Dead-heavy articulated collapse slams her visible ash-cloaked body onto the stone
                            floor on the 2.65s seismic boom, raising settling ash & stone-dust clouds.
    - Act IV (3.85..7.60s): Her collapsed body and fallen scepter remain visible on the flagstones as a dim,
                            steady, pulsing gold-violet glow (the Wyrd Sword) emerges from beneath her remains!
    """
    t = max(0.0, float(age))
    w, h = base_tok.get_size()
    if w < 4 or h < 4:
        return

    clean_tok = strip_baked_ground_shadow(base_tok)
    if t >= 0.06:
        clean_tok = _strip_queen_painted_scepter(clean_tok, flip_x=flip_x)
    bb_raw = clean_tok.get_bounding_rect(min_alpha=24)
    vis_h = max(16, bb_raw.height if bb_raw.height > 0 else h)
    bottom_pad = max(0, h - (bb_raw.bottom if bb_raw.height > 0 else h))

    # Tip consistently away from the attacking hero (flip_x=True => hero is left, Queen falls right)
    fall_dir = 1.0 if flip_x else -1.0
    anchor_cx = tile_x + ts // 2
    anchor_bot = tile_y + ts
    ground_y = float(anchor_bot - 2)
    base_sh_rx = max(12, int(round(w * 0.28)))
    base_sh_ry = max(5, int(round(ts * 0.095)))
    base_sh_y = anchor_bot - 5

    # 1. Pre-compute Queen's falling scepter trajectory (viewed from the SOUTH looking NORTH up onto her Dais!)
    # Her blackened-iron scepter slips forward from her grip and clatters DOWN/SOUTH onto the front dais step toward the viewer.
    s_side = 1.0 if flip_x else -1.0
    hand_x = float(anchor_cx) + s_side * 11.0
    hand_y = float(anchor_bot) - vis_h * 0.60
    rest_x = float(anchor_cx) + s_side * 9.0
    rest_y = ground_y + 11.0  # Lands forward/south on the lower obsidian dais step facing the party!
    scep_ember = max(0.0, 1.0 - t / 3.2)

    if t < 0.06:
        scep_x, scep_y = hand_x, hand_y
        scep_ang = -s_side * 18.0
    elif t < 0.42:
        # Gravity drop forward-south onto the lower dais step, coinciding with Take 2's 0.42s metallic clatter!
        ft = (t - 0.06) / 0.36
        scep_x = hand_x + (rest_x - hand_x) * ft - s_side * 2.5 * math.sin(ft * math.pi)
        scep_y = hand_y + (rest_y - hand_y) * (ft ** 2.05)
        scep_ang = -s_side * (18.0 + 56.0 * (ft ** 1.30))
    elif t < 0.64:
        # Crisp metallic clatter-hop rolling a couple pixels further south across the obsidian step
        bt = (t - 0.42) / 0.22
        scep_x = rest_x - s_side * (1.8 * bt)
        scep_y = rest_y + 2.5 * bt - math.sin(bt * math.pi) * 5.5
        scep_ang = -s_side * (74.0 + math.sin(bt * math.pi) * 8.0)
    else:
        # Rests diagonally across the front obsidian step between the fallen Queen and the watching Fellowship
        scep_x = rest_x - s_side * 1.8
        scep_y = rest_y + 2.5
        scep_ang = -s_side * 74.0

    # Ground shadow beneath the fallen scepter on the front dais step once it leaves her hand
    if t >= 0.16:
        sh_t = min(1.0, (t - 0.16) / 0.35)
        _draw_dynamic_ground_shadow(
            surface,
            int(round(scep_x)),
            int(round(scep_y + 3.0)),
            int(round(7 + 11 * sh_t)),
            4,
            int(round(132 * sh_t)),
        )

    # 2. Act IV Underneath Glow: Dim, pulsing otherworldly Wyrd Sword glow emerging BENEATH her fallen remains!
    if t >= 3.65:
        glow_in = _smoothstep(3.65, 4.75, t)
        # Slow, solemn breathing pulse matching "a dim, pulsing glow beneath the remains of the fallen queen"
        pulse = 0.74 + 0.26 * math.sin((t - 3.65) * 3.1)
        ga = glow_in * pulse
        glow_cx = int(round(anchor_cx + fall_dir * 14.0))
        glow_cy = int(round(ground_y - 3.0))
        ov_g = pygame.Surface((180, 140), pygame.SRCALPHA)
        gcx, gcy = 90, 88
        # Outer arcane violet-gold halo softly washing over the flagstones beneath her cloak
        for rx, ry, col, mult in (
            (40, 16, (124, 78, 178), 0.24),
            (28, 11, (206, 164, 96), 0.32),
            (16, 7, (248, 224, 156), 0.46),
        ):
            pygame.draw.ellipse(
                ov_g,
                (*col, int(round(255 * mult * ga))),
                (gcx - rx, gcy - ry, rx * 2, ry * 2),
            )
        surface.blit(ov_g, (glow_cx - gcx, glow_cy - gcy))

    # 3. Queen Body Rendering across Acts I -> IV (South-to-North dais perspective: staggers slightly northward toward Throne!)
    if t < 2.65:
        # Acts I & II: Standing -> slight northward impact recoil -> hollow dread buckle & ash-desaturation!
        recoil_y = 0.0
        if t < 0.32:
            recoil_y = -math.sin((t / 0.32) * math.pi) * 4.5
        tremor = 0.0
        if 0.65 <= t < 2.65:
            trem_amp = 1.6 * ((t - 0.65) / 2.0)
            tremor = math.sin(t * 48.0) * trem_amp

        dread_t = _smoothstep(0.75, 2.65, t)
        # Knees gradually sag downward (15% vertical crouch) & tilt subtly as her strength drains
        sy = 1.0 - 0.15 * dread_t
        sx = 1.0 + 0.05 * dread_t
        lean_deg = -fall_dir * (8.0 * dread_t)

        # Gently tint toward charred ashen pallor as her dark vitality drains
        tok = clean_tok.copy()
        if t < 0.18:
            tok.fill((255, 195, 195, 255), special_flags=pygame.BLEND_RGBA_MULT)
        elif dread_t > 0.0:
            ash_r = int(round(255 - 52 * dread_t))
            ash_g = int(round(255 - 66 * dread_t))
            ash_b = int(round(255 - 48 * dread_t))
            tok.fill((ash_r, ash_g, ash_b, 255), special_flags=pygame.BLEND_RGBA_MULT)

        nw = max(8, int(round(w * sx)))
        nh = max(8, int(round(h * sy)))
        scaled = pygame.transform.smoothscale(tok, (nw, nh))
        rot = pygame.transform.rotozoom(scaled, lean_deg, 1.0)
        rbb = rot.get_bounding_rect(min_alpha=24)
        body_x = int(round(anchor_cx - rot.get_width() * 0.5 + tremor + fall_dir * 2.5 * dread_t))
        foot_y = float(anchor_bot - bottom_pad) * (1.0 - dread_t) + ground_y * dread_t + recoil_y
        body_y = int(round(foot_y - (rbb.bottom if rbb.height > 0 else rot.get_height())))

        _draw_dynamic_ground_shadow(
            surface,
            int(round(anchor_cx + fall_dir * 2.5 * dread_t)),
            int(round(base_sh_y + recoil_y)),
            int(round(base_sh_rx * (1.0 + 0.10 * dread_t))),
            base_sh_ry,
            158,
        )
        surface.blit(rot, (body_x, body_y))

        # Subtle dark-violet/crimson hairline Wyrd fractures & peeling ash wisps during Act II (0.85..2.65s)
        if t >= 0.85:
            au = (t - 0.85) / 1.80
            ov_a = pygame.Surface((220, 220), pygame.SRCALPHA)
            ocx, ocy = 110, 152
            # 4 brief jagged Wyrd fracture cracks across her mantle (dark, grimdark — never neon laser!)
            if 0.12 <= au <= 0.96:
                f_env = math.sin(((au - 0.12) / 0.84) * math.pi)
                fa = int(round(195 * f_env))
                for k in range(4):
                    ang = -math.pi * 0.72 + k * 0.48 + math.sin(t * 4.0 + k) * 0.12
                    r0 = 6.0
                    r1 = 14.0 + au * 14.0
                    cy0 = ocy - int(vis_h * (0.36 + (k % 2) * 0.22))
                    p0 = (ocx + int(math.cos(ang) * r0), cy0 + int(math.sin(ang) * r0))
                    pm = (ocx + int(math.cos(ang + 0.18) * ((r0 + r1) * 0.52)), cy0 + int(math.sin(ang - 0.15) * ((r0 + r1) * 0.52)))
                    p1 = (ocx + int(math.cos(ang) * r1), cy0 + int(math.sin(ang) * r1))
                    pygame.draw.lines(ov_a, (148, 72, 178, int(fa * 0.65)), False, [p0, pm, p1], 2)
                    pygame.draw.lines(ov_a, (222, 186, 232, fa), False, [p0, pm, p1], 1)

            # 12 slow peeling charcoal ash flakes & tattered dark-crimson wisps lifting off her shoulders
            for k in range(12):
                seed_x = ((k * 37) % 29) - 14
                phase = (au * 1.45 + (k / 12.0)) % 1.0
                wa = int(round(185 * math.sin(phase * math.pi) * min(1.0, au * 2.2)))
                if wa <= 8:
                    continue
                wx = ocx + seed_x + int(round(math.sin(phase * 5.0 + k) * 7.0))
                wy = ocy - int(round(vis_h * (0.20 + (k % 4) * 0.18) + phase * 34.0))
                col = (58, 52, 62) if k % 3 != 0 else (112, 34, 46)
                pygame.draw.circle(ov_a, (*col, wa), (wx, wy), 2 if k % 2 == 0 else 1)
                if k % 4 == 0:
                    pygame.draw.circle(ov_a, (186, 134, 172, int(wa * 0.7)), (wx, wy), 1)
            surface.blit(ov_a, (anchor_cx - ocx, anchor_bot - ocy))
    else:
        # Acts III & IV (2.65..7.60s): Dead-heavy articulated collapse leaving VISIBLE ash-cloaked remains!
        # Map 2.65..3.38s onto active collapse u = 0.22..0.80 so knees buckle -> waist folds -> slams hard at ~3.20s!
        col_t = max(0.0, min(1.0, (t - 2.65) / 0.78))
        u_col = 0.18 + 0.62 * col_t
        ash_tok = clean_tok.copy()
        # Charred grimdark ashen mantle tint on the fallen Queen's remains (still unmistakably Queen Jannbrielle!)
        ash_fade = min(1.0, 0.45 + 0.55 * col_t)
        ash_tok.fill(
            (
                int(round(255 - 82 * ash_fade)),
                int(round(255 - 92 * ash_fade)),
                int(round(255 - 78 * ash_fade)),
                255,
            ),
            special_flags=pygame.BLEND_RGBA_MULT,
        )
        # Force consistent fall away from hero (`death_seed=0` locks fall_dir cleanly to flip_x)
        _render_biped_collapse(
            surface,
            ash_tok,
            u=u_col,
            anchor_cx=anchor_cx,
            anchor_bot=anchor_bot,
            base_sh_rx=base_sh_rx,
            base_sh_ry=base_sh_ry,
            base_sh_y=base_sh_y,
            flip_x=flip_x,
            heavy=True,
            death_seed=0,
            keep_fallen=True,
        )

    # 4. Draw the detached iron scepter once it slips from her grip at t >= 0.06s (zero duplicate overlap!)
    if t >= 0.06:
        _draw_queen_scepter(
            surface,
            cx=scep_x,
            cy=scep_y,
            angle_deg=scep_ang,
            ember_strength=scep_ember,
            alpha=255,
        )

    # Scepter stone-strike sparks & tiny grit puff right at 0.42s!
    if 0.40 <= t <= 0.76:
        su = (t - 0.40) / 0.36
        sa = int(round(220 * (1.0 - su)))
        if sa > 6:
            sp = pygame.Surface((80, 60), pygame.SRCALPHA)
            scx, scy = 40, 44
            for k in range(5):
                ang = -math.pi * 0.85 + (k / 4.0) * (math.pi * 0.70)
                dist = 4.0 + su * (14.0 + (k % 2) * 6.0)
                sx_p = scx + int(round(math.cos(ang) * dist))
                sy_p = scy + int(round(math.sin(ang) * dist * 0.7 + 12.0 * su * su))
                col = (232, 196, 128) if k % 2 == 0 else (174, 162, 146)
                pygame.draw.circle(sp, (*col, sa), (sx_p, sy_p), 2 if k % 2 == 0 else 1)
            surface.blit(sp, (int(round(scep_x)) - scx, int(round(scep_y + 2.0)) - scy))

    # 5. Act III Rolling Dark-Ash Shockwave & Settling Stone Dust (2.65..4.25s, synced to boom + gravel whisper!)
    if 2.65 <= t <= 4.30:
        wu = (t - 2.65) / 1.65
        ov_w = pygame.Surface((260, 220), pygame.SRCALPHA)
        wcx, wcy = 130, 152
        # Rolling dark-violet & ash floor shockwave ring (2.65..3.55s)
        if wu < 0.58:
            ru = wu / 0.58
            ra = int(round(170 * ((1.0 - ru) ** 1.3)))
            rx = int(round(16 + ru * 76))
            ry = int(round(6 + ru * 28))
            pygame.draw.ellipse(ov_w, (132, 82, 162, int(ra * 0.65)), (wcx - rx, wcy - ry, rx * 2, ry * 2), 2)
            pygame.draw.ellipse(ov_w, (186, 168, 148, int(ra * 0.35)), (wcx - int(rx * 0.85), wcy - int(ry * 0.85), int(rx * 1.7), int(ry * 1.7)), 1)
        # Billowing stone-dust & dark ash settling across the flagstones (synced to 2.88..4.15s grit whisper)
        da = int(round(165 * math.sin(min(1.0, wu) * math.pi) * (1.0 - wu * 0.35)))
        if da > 6:
            imp_x = wcx + int(round(fall_dir * 14.0))
            for k in range(10):
                spread = (k - 4.5) / 4.5
                px = imp_x + int(round(spread * (14.0 + wu * 34.0)))
                py = wcy - int(round(3.0 + wu * (18.0 + (k % 3) * 6.0)))
                col = (128, 118, 112) if k % 2 == 0 else (86, 78, 84)
                pygame.draw.circle(ov_w, (*col, max(0, int(da * 0.36))), (px, py), int(5 + wu * 7))
        surface.blit(ov_w, (anchor_cx - wcx, anchor_bot - wcy))

    # 6. Act IV Foreground Gleam: Tiny skull-pommel glint & slow golden-violet Wyrd motes drifting up from the fallen Queen!
    if t >= 3.90:
        mu = min(1.0, (t - 3.90) / 1.15)
        pulse = 0.72 + 0.28 * math.sin((t - 3.90) * 3.4)
        gx = int(round(anchor_cx + fall_dir * 15.0))
        gy = int(round(ground_y - 6.0))
        ov_m = pygame.Surface((120, 120), pygame.SRCALPHA)
        mcx, mcy = 60, 88
        # Subtle star-glint peeking out from beneath her cloak (hinting at the Wyrd Sword hilt!)
        glint_a = int(round(215 * mu * pulse))
        if glint_a > 10:
            pygame.draw.line(ov_m, (252, 232, 168, glint_a), (mcx - 5, mcy), (mcx + 5, mcy), 1)
            pygame.draw.line(ov_m, (252, 232, 168, glint_a), (mcx, mcy - 5), (mcx, mcy + 5), 1)
            pygame.draw.circle(ov_m, (255, 246, 206, glint_a), (mcx, mcy), 2)
        # 6 slow, solemn rising gold-violet motes drifting up into the gloom
        for k in range(6):
            ph = ((t - 3.90) * 0.42 + k / 6.0) % 1.0
            ma = int(round(190 * mu * math.sin(ph * math.pi)))
            if ma <= 8:
                continue
            mx_p = mcx + int(round(math.sin(ph * 4.5 + k * 1.4) * 14.0 + (k - 2.5) * 3.0))
            my_p = mcy - int(round(ph * 42.0))
            col = (244, 212, 128) if k % 2 == 0 else (186, 138, 236)
            pygame.draw.circle(ov_m, (*col, int(ma * 0.45)), (mx_p, my_p), 3)
            pygame.draw.circle(ov_m, (255, 244, 210, ma), (mx_p, my_p), 1)
        surface.blit(ov_m, (gx - mcx, gy - mcy))


def render_queen_demise_atmosphere(
    surface: pygame.Surface,
    viewport: pygame.Rect,
    *,
    age: float,
    total_duration: float = QUEEN_DEMISE_TOTAL_DURATION,
) -> None:
    """Render full-viewport grimdark lighting shifts & velvet end-fade for Queen Jannbrielle's demise."""
    t = max(0.0, float(age))
    vw, vh = viewport.width, viewport.height
    if vw <= 0 or vh <= 0:
        return

    # 1. Act II oppressive torch-dimming dread (0.85..3.50s), lifting cleanly as the curse breaks
    dim_alpha = 0
    if 0.65 <= t < 2.65:
        dim_alpha = int(round(78 * _smoothstep(0.65, 2.55, t)))
    elif 2.65 <= t < 4.10:
        dim_alpha = int(round(78 * (1.0 - _smoothstep(2.75, 4.10, t))))
    if dim_alpha > 4:
        veil = pygame.Surface((vw, vh), pygame.SRCALPHA)
        veil.fill((6, 4, 12, dim_alpha))
        surface.blit(veil, viewport.topleft)

    # 2. Brief muted bone-violet flash right on the 2.65s seismic slam (restrained, grimdark — never blinding!)
    if 2.65 <= t <= 3.05:
        fu = (t - 2.65) / 0.40
        fa = int(round(72 * ((1.0 - fu) ** 2.0)))
        if fa > 4:
            fl = pygame.Surface((vw, vh), pygame.SRCALPHA)
            fl.fill((176, 148, 198, fa))
            surface.blit(fl, viewport.topleft)

    # 3. Warm, subtle golden relief wash during Act IV Companion Rally & final_victory.ogg (5.25..7.00s)
    if 5.20 <= t <= 7.10:
        ru = (t - 5.20) / 1.90
        ra = int(round(28 * math.sin(min(1.0, ru) * math.pi)))
        if ra > 2:
            warm = pygame.Surface((vw, vh), pygame.SRCALPHA)
            warm.fill((224, 186, 108, ra))
            surface.blit(warm, viewport.topleft)

    # 4. Dignified velvet fade-to-black into the `end_game` chronicle plate (final 0.65s)
    fade_start = max(0.5, total_duration - 0.65)
    if t >= fade_start:
        fu = min(1.0, (t - fade_start) / max(0.05, total_duration - fade_start))
        fa = int(round(255 * (fu * fu)))
        black = pygame.Surface((vw, vh), pygame.SRCALPHA)
        black.fill((4, 3, 7, fa))
        surface.blit(black, viewport.topleft)





