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

    # 4. Dragons, giants, titans, stone & hulking brutes — heavy sideways topple + stone dust quake
    if any(
        k in key
        for k in (
            "dragon",
            "wyvern",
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

    # 6. Armed warriors, skirmishers, humanoids & armored knights — crisp stagger & sideways fall
    return "warrior_fall"


_SHADOW_STRIP_CACHE: dict[int, tuple[pygame.Surface, pygame.Surface]] = {}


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

    # Phase 0 (0.00..0.24): solid impact flash & stagger recoil while the player's killing swing lands!
    if f < 0.24:
        p0 = f / 0.24
        stagger_x = int(round(fall_dir * math.sin(p0 * math.pi) * 6.0))
        if profile != "spectral_dissolve":
            _draw_dynamic_ground_shadow(surface, anchor_cx + stagger_x, base_sh_y, base_sh_rx, base_sh_ry, 155)
        tok = base_tok.copy()
        if p0 < 0.65:
            tok.fill((255, 185, 185, 255), special_flags=pygame.BLEND_RGBA_MULT)
        surface.blit(tok, (anchor_cx - w // 2 + stagger_x, anchor_bot - h))
        return

    u = (f - 0.24) / 0.76  # 0..1 across active death collapse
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
        # Heavy gravity-accelerated sideways topple (0 -> 78 deg) slamming into the floor with dust shockwave!
        fall_u = min(1.0, u / 0.65)
        angle = -fall_dir * (fall_u ** 1.85) * 78.0
        fade_a = 255 if u < 0.66 else int(round(255 * (1.0 - (u - 0.66) / 0.34)))
        if fade_a > 4:
            rot = pygame.transform.rotozoom(base_tok, angle, 1.0)
            rot.set_alpha(max(0, fade_a))
            shift_x = int(round(fall_dir * fall_u * (h * 0.28)))
            drop_y = int(round((fall_u ** 2) * (h * 0.16)))
            spr_x = anchor_cx - rot.get_width() // 2 + shift_x
            spr_y = anchor_bot - rot.get_height() + drop_y

            # Floor-pinned shadow tracks the rotated silhouette's exact ground projection, sliding
            # beneath the falling upper torso, stretching to match its landed span, and fading rapidly with it!
            g_u = fall_u ** 1.45
            bb = rot.get_bounding_rect(min_alpha=24)
            if bb.width > 0 and bb.height > 0:
                sh_cx = spr_x + bb.centerx + int(round(fall_dir * g_u * 4.0))
                sh_cy = int(round(base_sh_y * (1.0 - g_u) + (spr_y + bb.bottom - 3) * g_u))
                sh_rx = max(base_sh_rx, int(round(base_sh_rx * (1.0 - g_u) + (bb.width * 0.48) * g_u)))
            else:
                sh_cx = anchor_cx + int(round(fall_dir * g_u * (h * 0.34)))
                sh_cy = base_sh_y
                sh_rx = int(round(base_sh_rx + g_u * max(8.0, h * 0.44 - base_sh_rx)))
            sh_ry = int(round(base_sh_ry * (1.0 + g_u * 0.18)))
            sh_alpha = int(round((152.0 + 44.0 * g_u) * ((fade_a / 255.0) ** 1.25)))
            _draw_dynamic_ground_shadow(surface, sh_cx, sh_cy, sh_rx, sh_ry, sh_alpha)

            surface.blit(rot, (spr_x, spr_y))

        # Ground-slam dust shockwave & stone rubble plume upon impact (`u >= 0.56`)!
        if u >= 0.56:
            du = (u - 0.56) / 0.44
            da = int(round(235 * (1.0 - du)))
            imp_x = ocx + int(round(fall_dir * 16.0))
            rx = int(round(16 + du * 44))
            ry = int(round(7 + du * 18))
            pygame.draw.ellipse(ov, (198, 178, 146, da), (imp_x - rx, ocy - ry, rx * 2, ry * 2), 3)
            for k in range(8):
                px = imp_x + int(round(((k - 3.5) / 3.5) * (18 + du * 30)))
                py = ocy - int(round(4 + du * (18 + (k % 3) * 8)))
                pygame.draw.circle(ov, (152, 140, 124, max(0, int(da * 0.65))), (px, py), int(6 + du * 7))
        surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))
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

    # Default: `warrior_fall` — crisp combat stagger-back, 74 deg sideways topple & impact dust puff
    fall_u = min(1.0, u / 0.60)
    angle = -fall_dir * (fall_u ** 1.65) * 74.0
    fade_a = 255 if u < 0.60 else int(round(255 * (1.0 - (u - 0.60) / 0.40)))
    if fade_a > 4:
        rot = pygame.transform.rotozoom(base_tok, angle, 1.0)
        rot.set_alpha(max(0, fade_a))
        shift_x = int(round(fall_dir * fall_u * (h * 0.24)))
        drop_y = int(round((fall_u ** 2) * (h * 0.14)))
        spr_x = anchor_cx - rot.get_width() // 2 + shift_x
        spr_y = anchor_bot - rot.get_height() + drop_y

        # Floor-pinned shadow tracks the rotated silhouette's exact ground projection, sliding
        # beneath the falling upper torso, widening to match its landed span, and fading rapidly with it!
        g_u = fall_u ** 1.40
        bb = rot.get_bounding_rect(min_alpha=24)
        if bb.width > 0 and bb.height > 0:
            sh_cx = spr_x + bb.centerx + int(round(fall_dir * g_u * 3.0))
            sh_cy = int(round(base_sh_y * (1.0 - g_u) + (spr_y + bb.bottom - 2) * g_u))
            sh_rx = max(base_sh_rx, int(round(base_sh_rx * (1.0 - g_u) + (bb.width * 0.46) * g_u)))
        else:
            sh_cx = anchor_cx + int(round(fall_dir * g_u * (h * 0.30)))
            sh_cy = base_sh_y
            sh_rx = int(round(base_sh_rx + g_u * max(6.0, h * 0.42 - base_sh_rx)))
        sh_ry = int(round(base_sh_ry * (1.0 + g_u * 0.15)))
        sh_alpha = int(round((150.0 + 42.0 * g_u) * ((fade_a / 255.0) ** 1.25)))
        _draw_dynamic_ground_shadow(surface, sh_cx, sh_cy, sh_rx, sh_ry, sh_alpha)

        surface.blit(rot, (spr_x, spr_y))
    if u >= 0.48:
        du = (u - 0.48) / 0.52
        da = int(round(205 * (1.0 - du)))
        imp_x = ocx + int(round(fall_dir * 12.0))
        rx = int(round(12 + du * 26))
        ry = int(round(5 + du * 11))
        pygame.draw.ellipse(ov, (192, 168, 138, da), (imp_x - rx, ocy - ry, rx * 2, ry * 2), 2)
    surface.blit(ov, (anchor_cx - ocx, anchor_bot - ocy))


