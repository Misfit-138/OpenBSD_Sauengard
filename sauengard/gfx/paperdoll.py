"""Pre-Rendered 3D Diablo-1 Paper-Doll Compositor for Sauengard (Clint Bellanger Flare RPG, CC-BY-SA 3.0).

Composites pixel-aligned 160x160 pre-rendered 3D dark-fantasy hero layers from
`assets/sprites/hero/{male,female}/*.png` in exact Flare SE (`direction=5`) draw order:
    feet -> legs -> hands -> main (weapon) -> chest -> head -> off (shield)

Clean, simple customization:
- Male (`warrior`): No Hood (Scarred Warrior or Bald Veteran) or Hooded (`leather_hood`).
- Female (`valkyrie`): 3 Valkyries with true hair-only recolored 3D heads (skin tone never tinted!):
  Raven Valkyrie, Auburn Valkyrie, Blonde Shieldmaiden.
- Tunic & Hood Trim accent color.
- Horizontal mirror flip (`flip_x=True`) when walking West or facing a foe to the left!
- Dynamically reflects all 6 Armors, 11 Weapons, 4 Shields, 3 Boots, and Elven Cloak.
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping

import pygame

# ---------------------------------------------------------------------------
# Simple Grimdark Hero Presets (3 Male + 3 Female; portraits used in-game only)
# ---------------------------------------------------------------------------

# portrait_id -> (display_label, build, default_hair_style, default_hair_color, manifest_portrait_key)
HERO_PORTRAITS: dict[str, tuple[str, str, str, str, str]] = {
    "warrior_grim": ("No Hood", "warrior", "short", "raven", "portrait.hero_warrior_grim"),
    "warrior_hooded": ("Hooded", "warrior", "hooded", "raven", "portrait.hero_warrior_hooded"),
    "valkyrie_raven": ("Raven Hair", "valkyrie", "long", "raven", "portrait.hero_valkyrie_raven"),
    "valkyrie_auburn": ("Auburn Hair", "valkyrie", "long", "blood", "portrait.hero_valkyrie_auburn"),
    "valkyrie_blonde": ("Blonde Hair", "valkyrie", "long", "blonde", "portrait.hero_valkyrie_blonde"),
}

MALE_PRESETS: tuple[tuple[str, str], ...] = (
    ("warrior_grim", "No Hood"),
    ("warrior_hooded", "Hooded"),
)

FEMALE_PRESETS: tuple[tuple[str, str], ...] = (
    ("valkyrie_raven", "Raven Hair"),
    ("valkyrie_auburn", "Auburn Hair"),
    ("valkyrie_blonde", "Blonde Hair"),
)

APPEARANCE_OPTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "build": (
        ("warrior", "Male"),
        ("valkyrie", "Female"),
    ),
    "portrait": tuple((pid, meta[0]) for pid, meta in HERO_PORTRAITS.items()),
    "cloak_color": (
        ("crimson", "Crimson"),
        ("charcoal", "Iron"),
        ("forest", "Forest"),
        ("violet", "Arcane"),
        ("ochre", "Bronze"),
    ),
}

_CLOTH_TINTS: dict[str, tuple[int, int, int]] = {
    "crimson": (232, 165, 168),
    "charcoal": (176, 178, 188),
    "forest": (172, 212, 182),
    "violet": (202, 176, 232),
    "ochre": (236, 206, 162),
}

_DEFAULT_ROOT = Path(__file__).resolve().parents[2]
_LAYER_CACHE: dict[tuple[str, str, str], pygame.Surface | None] = {}


def portrait_key_for_appearance(appearance: Mapping[str, str]) -> str:
    """Resolve the in-game oil-painted portrait key for the hero's chosen appearance."""
    pid = appearance.get("portrait", "")
    if pid in HERO_PORTRAITS:
        return HERO_PORTRAITS[pid][4]
    if appearance.get("build") == "valkyrie":
        hc = appearance.get("hair_color", "raven")
        if hc == "blood":
            return HERO_PORTRAITS["valkyrie_auburn"][4]
        if hc in ("blonde", "bone"):
            return HERO_PORTRAITS["valkyrie_blonde"][4]
        return HERO_PORTRAITS["valkyrie_raven"][4]
    if appearance.get("hair_style") == "hooded":
        return HERO_PORTRAITS["warrior_hooded"][4]
    return HERO_PORTRAITS["warrior_grim"][4]


def _load_layer(root: Path, gender: str, layer_name: str) -> pygame.Surface | None:
    """Load and cache a single 160x160 pre-rendered 3D Flare hero layer PNG."""
    key = (str(root), gender, layer_name)
    if key in _LAYER_CACHE:
        return _LAYER_CACHE[key]
    path = root / "assets" / "sprites" / "hero" / gender / f"{layer_name}.png"
    if not path.is_file():
        _LAYER_CACHE[key] = None
        return None
    try:
        surf = pygame.image.load(str(path))
        loaded = surf.convert_alpha() if pygame.display.get_surface() else surf
        _LAYER_CACHE[key] = loaded
        return loaded
    except pygame.error:
        _LAYER_CACHE[key] = None
        return None


def _tint_surface(surf: pygame.Surface, rgb: tuple[int, int, int]) -> pygame.Surface:
    """Return a subtly multiplied copy of `surf` preserving alpha and 3D shading."""
    out = surf.copy()
    out.fill((rgb[0], rgb[1], rgb[2], 255), special_flags=pygame.BLEND_RGBA_MULT)
    return out


def _add_arcane_glow(
    canvas: pygame.Surface,
    layer: pygame.Surface,
    glow_rgb: tuple[int, int, int],
    *,
    tint_rgb: tuple[int, int, int] | None = None,
) -> pygame.Surface:
    """Apply a crisp subtle magical aura behind an arcane weapon/shield layer (Elvish/Wyrd/Quantum)."""
    halo = layer.copy()
    halo.fill((0, 0, 0, 255), special_flags=pygame.BLEND_RGBA_MULT)
    halo.fill((glow_rgb[0], glow_rgb[1], glow_rgb[2], 0), special_flags=pygame.BLEND_RGBA_ADD)
    halo.set_alpha(88)
    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)):
        canvas.blit(halo, (dx, dy))
    return _tint_surface(layer, tint_rgb) if tint_rgb is not None else layer


def _resolve_armor_layers(
    armor_id: str,
    cloak_color: str,
    is_elven_cloak: bool,
) -> tuple[str, str, str, tuple[int, int, int] | None]:
    """Map Sauengard's 6 armor tiers onto Flare 3D (chest, legs, hands, optional_tint)."""
    al = armor_id.lower()
    if "fullplate" in al:
        return ("plate_cuirass", "plate_greaves", "plate_gauntlets", None)
    if "halfplate" in al:
        return ("plate_cuirass", "chain_greaves", "leather_gloves", (214, 218, 228))
    if "scale" in al:
        return ("chain_cuirass", "chain_greaves", "chain_gloves", None)
    if "studded" in al:
        return ("leather_chest", "leather_pants", "chain_gloves", (188, 174, 168))
    if "leather" in al:
        return ("leather_chest", "leather_pants", "leather_gloves", None)
    # Starting Padded Armor: natural olive-green when paired with Elven Cloak, otherwise grimdark quilted gambeson
    tint = None if is_elven_cloak else _CLOTH_TINTS.get(cloak_color, (194, 178, 168))
    return ("cloth_shirt", "cloth_pants", "cloth_gloves", tint)


def _resolve_boots_layer(boots_id: str) -> tuple[str, tuple[int, int, int] | None]:
    """Map Sauengard's 3 boot tiers onto Flare 3D feet layers (muted grimdark palette — never loud!)."""
    bl = boots_id.lower()
    if "ancestral" in bl:
        return ("plate_boots", (206, 192, 162))
    if "elven" in bl:
        # Subtle shadowed forest-leather tone (understated, never neon green!)
        return ("leather_boots", (134, 152, 138))
    return ("leather_boots", None)


def _resolve_weapon_layer(
    weapon_id: str,
) -> tuple[str | None, tuple[int, int, int] | None, tuple[int, int, int] | None]:
    """Map Sauengard's 11 weapons onto bold Flare 3D (layer, tint_rgb, arcane_glow_rgb)."""
    wl = (weapon_id or "").lower()
    if not wl or "bare" in wl or "fist" in wl or "none" in wl:
        return (None, None, None)
    if "quantum" in wl and "axe" in wl:
        return ("great_axe", (212, 196, 255), (155, 92, 255))
    if "quantum" in wl:
        return ("zweihander", (208, 218, 255), (145, 115, 255))
    if "weird" in wl or "wyrd" in wl:
        return ("greatsword_clean", (214, 178, 255), (172, 72, 240))
    if "elvish" in wl and "axe" in wl:
        return ("great_axe", (210, 244, 244), (105, 220, 215))
    if "elvish" in wl:
        return ("zweihander", (215, 244, 245), (110, 225, 220))
    if "greataxe" in wl:
        return ("great_axe", None, None)
    if "battleaxe" in wl:
        return ("battle_axe_bling", None, None)
    if "axe" in wl:
        return ("short_axe", None, None)
    if "greatsword" in wl:
        return ("greatsword_clean", None, None)
    if "broadsword" in wl:
        return ("broadsword", None, None)
    return ("shortsword", None, None)


def _resolve_shield_layer(
    shield_id: str,
) -> tuple[str | None, tuple[int, int, int] | None, tuple[int, int, int] | None]:
    """Map Sauengard's 4 shield tiers onto Flare 3D (layer, tint_rgb, arcane_glow_rgb)."""
    sl = (shield_id or "NoShield").lower()
    if sl in ("", "noshield", "none"):
        return (None, None, None)
    if "quantum" in sl or "tower" in sl:
        return ("shield", (196, 176, 255), (150, 96, 255))
    if "kite" in sl:
        return ("kite_shield", None, None)
    return ("buckler", None, None)


def _resolve_head_layer(
    gender: str,
    portrait_id: str,
    hair_style: str,
    hair_color: str,
    cloak_color: str,
    armor_id: str,
    is_elven_cloak: bool,
    helm_id: str = "",
) -> tuple[str, tuple[int, int, int] | None]:
    """Choose the authentic Flare 3D head/helm/hood layer — placing helms on the head as armor upgrades!"""
    hl = (helm_id or "").lower()
    if hl and hl not in ("nohelm", "none"):
        if "coif" in hl or "chain" in hl or "mail" in hl:
            return ("chain_coif", None)
        if "hood" in hl or "leather" in hl:
            return ("elven_hood", None)
        return ("plate_helm", None)

    al = armor_id.lower()
    # Heavy armor tiers visibly place an authentic steel/mail helm on the hero's head!
    if "fullplate" in al:
        return ("plate_helm", None)
    if "halfplate" in al:
        return ("plate_helm", (198, 204, 218))
    if "scale" in al:
        return ("chain_coif", None)

    if is_elven_cloak:
        # Natural forest-green Elven hood matching the green shirt with the hero's face clearly showing
        return ("elven_hood", None)

    if gender == "female":
        if portrait_id == "valkyrie_auburn" or hair_color == "blood":
            return ("head_long_auburn", None)
        if portrait_id == "valkyrie_blonde" or hair_color in ("blonde", "bone"):
            return ("head_long_blonde", None)
        return ("head_long_raven", None)
    if portrait_id == "warrior_hooded" or hair_style == "hooded":
        return ("leather_hood", _CLOTH_TINTS.get(cloak_color))
    return ("head_short", None)


def _resolve_v2_armor(armor_id: str) -> str:
    """Map an equipped armor item ID to its corresponding v2 4-direction hero sprite tier key."""
    al = (armor_id or "PaddedArmor").lower()
    if "fullplate" in al:
        return "armor_full_plate"
    if "halfplate" in al:
        return "armor_half_plate"
    if "scale" in al:
        return "armor_scale"
    if "studded" in al:
        return "armor_studded"
    if "leather" in al:
        return "armor_leather"
    return "armor_padded"


_TWO_HANDED_WEAPON_IDS: frozenset[str] = frozenset(
    {
        "greatsword",
        "elvishgreatsword",
        "greataxe",
        "elvishgreataxe",
        "quantumaxe",
        "ironwarmaul",
        "obsidianmaul",
    }
)


def _is_two_handed_weapon_id(weapon_id: str) -> bool:
    """Return True only for genuinely two-handed weapon catalog IDs (keeping 1H Elvish blades/axes shield-compatible)."""
    wl = (weapon_id or "").strip().lower()
    if wl in _TWO_HANDED_WEAPON_IDS:
        return True
    return ("maul" in wl) or ("great" in wl and ("sword" in wl or "axe" in wl)) or ("quantum" in wl and "axe" in wl)


def _resolve_v2_weapon(weapon_id: str) -> str | None:
    """Map an equipped weapon item ID to its 3D v2 hand overlay (`wpn_*`) across swords, axes, maces, flails & mauls."""
    wl = (weapon_id or "ShortSword").lower()
    if "bare" in wl or "fist" in wl or wl in ("", "none"):
        return None
    if "obsidian" in wl and "maul" in wl:
        return "wpn_obsidian_maul"
    if "maul" in wl:
        return "wpn_iron_war_maul"
    if "quantum" in wl and "flail" in wl:
        return "wpn_quantum_flail"
    if "elven" in wl and "flail" in wl:
        return "wpn_elven_flail"
    if "morning" in wl:
        return "wpn_morningstar"
    if "flail" in wl:
        return "wpn_spiked_flail"
    if "mace" in wl:
        return "wpn_iron_mace"
    if "quantum" in wl and "axe" in wl:
        return "wpn_quantum_axe"
    if "quantum" in wl:
        return "wpn_quantum_sword"
    if "weird" in wl or "wyrd" in wl:
        return "wpn_wyrd_sword"
    if "elvish" in wl and "axe" in wl:
        return "wpn_elvish_axe"
    if "elvish" in wl:
        return "wpn_elvish_sword"
    if "greataxe" in wl:
        return "wpn_great_axe"
    if "battleaxe" in wl or "waraxe" in wl:
        return "wpn_battle_axe"
    if "axe" in wl:
        return "wpn_short_axe"
    if "greatsword" in wl:
        return "wpn_greatsword"
    if "broadsword" in wl or "longsword" in wl:
        return "wpn_broadsword"
    return "wpn_shortsword"


def _resolve_v2_shield(shield_id: str) -> str | None:
    sl = (shield_id or "NoShield").lower()
    if sl in ("", "noshield", "none"):
        return None
    if "quantum" in sl or "tower" in sl:
        return "shd_quantum_tower"
    if "kite" in sl:
        return "shd_kite"
    return "shd_buckler"


def _resolve_v2_boots(boots_id: str) -> str | None:
    bl = (boots_id or "LeatherBoots").lower()
    if "ancestral" in bl:
        return "boots_ancestral"
    if "elven" in bl:
        return "boots_elven"
    return None


# Canonical 8-way compass directions -> (base_dir_file, mirror_horizontally)
# SE uses the existing primary v2 pose; S/E/NE/N load dedicated turnaround sprites from `dirs/`;
# SW/W/NW cleanly mirror SE/E/NE so all 8 directions stay pixel-aligned and zero-glitched!
VALID_DIRECTIONS: tuple[str, ...] = ("n", "ne", "e", "se", "s", "sw", "w", "nw")
_DIR_CANONICAL: dict[str, tuple[str, bool]] = {
    "s": ("s", False),
    "se": ("se", False),
    "sw": ("se", True),
    "e": ("e", False),
    "w": ("e", True),
    "ne": ("ne", False),
    "nw": ("ne", True),
    "n": ("n", False),
}

# Per-direction gear anchor offsets for the 128x128 v2 compositor (base_dir -> dict)
# Keys: wpn=(dx, dy, flip_x, behind), shd=(dx, dy, flip_x, behind),
#       cloak_back=(dx, dy, over_body), cloak_front=(dx, dy, show), boots=(dx, dy, show)
_V2_GEAR_LAYOUT: dict[str, dict[str, dict[str, tuple]]] = {
    "male": {
        "se": {
            "wpn": (0, 0, False, False),
            "shd": (0, 0, False, False),
            "cloak_back": (0, 0, False),
            "cloak_front": (0, 0, True),
            "boots": (0, 0, True),
        },
        "s": {
            "wpn": (0, 2, False, False),
            "shd": (-4, 12, False, False),
            "cloak_back": (0, 0, False),
            "cloak_front": (3, 1, True),
            "boots": (0, 0, False),
        },
        "e": {
            "wpn": (-11, 3, True, False),
            "shd": (-4, 12, False, True),
            "cloak_back": (0, 0, False),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "ne": {
            "wpn": (1, 2, True, False),
            "shd": (3, 12, True, True),
            "cloak_back": (0, 0, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "n": {
            "wpn": (4, 2, True, True),
            "shd": (1, 12, True, True),
            "cloak_back": (0, 0, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
    },
    "female": {
        "se": {
            "wpn": (0, 0, False, False),
            "shd": (0, 0, False, False),
            "cloak_back": (0, 0, False),
            "cloak_front": (0, 0, True),
            "boots": (0, 0, True),
        },
        "s": {
            "wpn": (1, 0, False, False),
            "shd": (-4, 2, False, False),
            "cloak_back": (0, 0, False),
            "cloak_front": (1, 1, True),
            "boots": (0, 0, False),
        },
        "e": {
            "wpn": (-13, 0, True, False),
            "shd": (-3, 1, False, True),
            "cloak_back": (0, 0, False),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "ne": {
            "wpn": (-2, 0, True, False),
            "shd": (3, 1, True, True),
            "cloak_back": (0, 0, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "n": {
            "wpn": (0, 0, True, True),
            "shd": (0, 1, True, True),
            "cloak_back": (0, 0, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
    },
}


WALK_CYCLE_FRAMES: int = 8
_CLEFT_CACHE: dict[int, tuple[float, float, bool]] = {}


def _find_leg_cleft_line(surf: pygame.Surface, base_dir: str, gender: str) -> tuple[float, float, bool]:
    """Locate the linear inter-leg gap (x_at_hip_y82, x_at_boot_y116, has_real_cleft) on a 128x128 hero body."""
    key = id(surf)
    if key in _CLEFT_CACHE:
        return _CLEFT_CACHE[key]
    w, h = surf.get_size()
    default = (61.0, 59.0)
    if base_dir == "se":
        default = (64.0, 49.0) if gender == "female" else (61.0, 45.0)
    elif base_dir == "ne":
        default = (62.0, 58.0)
    elif base_dir == "e":
        default = (63.0, 59.0)

    pts: list[tuple[int, float]] = []
    for y in range(86, min(h - 10, 118), 2):
        # Expected search window centered around default cleft interpolation
        t = (y - 82.0) / 34.0
        est = default[0] + (default[1] - default[0]) * t
        lo = max(36, int(est - 10))
        hi = min(w - 36, int(est + 10))
        # Verify solid leg pixels exist on BOTH sides of the candidate gap
        xs = [x for x in range(max(24, lo - 12), min(w - 24, hi + 12)) if surf.get_at((x, y)).a > 90]
        if len(xs) < 8:
            continue
        inner_lo = max(lo, xs[0] + 4)
        inner_hi = min(hi, xs[-1] - 4)
        if inner_lo >= inner_hi:
            continue
        best_x = None
        best_a = 256
        for x in range(inner_lo, inner_hi + 1):
            a = surf.get_at((x, y)).a
            if a < best_a:
                best_a = a
                best_x = x
        if best_x is not None and best_a < 95:
            pts.append((y, float(best_x)))

    if len(pts) >= 4:
        # Simple least-squares fit x = m*y + b
        n = float(len(pts))
        sy = sum(p[0] for p in pts)
        sx = sum(p[1] for p in pts)
        syy = sum(p[0] * p[0] for p in pts)
        sxy = sum(p[0] * p[1] for p in pts)
        denom = n * syy - sy * sy
        if abs(denom) > 1e-4:
            m = (n * sxy - sy * sx) / denom
            b = (sx - m * sy) / n
            res = (m * 82.0 + b, m * 116.0 + b, True)
            _CLEFT_CACHE[key] = res
            return res

    res = (default[0], default[1], False)
    _CLEFT_CACHE[key] = res
    return res


def _animate_v2_body(
    body_surf: pygame.Surface,
    boots_surf: pygame.Surface | None,
    base_dir: str,
    gender: str,
    walk_frame: int,
) -> tuple[pygame.Surface, int, int]:
    """Synthesize a crisp articulated 3D walking pose from the exact 128x128 directional sprite.

    Returns (animated_body_surface, torso_dx, torso_dy) so weapons, shields, and cloaks lock cleanly
    onto the hero's stride cadence with zero pixel flicker or hip-seam gaps.
    """
    import math

    w, h = body_surf.get_size()
    out = pygame.Surface((w, h), pygame.SRCALPHA)

    theta = 2.0 * math.pi * ((walk_frame - 1) % WALK_CYCLE_FRAMES) / float(WALK_CYCLE_FRAMES)
    stride = math.sin(theta)
    lift_a = max(0.0, stride)
    lift_b = max(0.0, -stride)
    bob_f = -abs(math.cos(theta)) * 2.8 + 0.4
    torso_dy = int(round(bob_f))

    y_hip = 82
    y_upper_end = 86  # 4px waist/tunic overlap hides the hip pivot seamlessly!
    y_foot_end = 122

    # 1. Ground contact shadow stays anchored firmly to the dungeon stone floor (stretches subtly with stride)
    sh_h = max(1, h - y_foot_end)
    shadow_strip = body_surf.subsurface(pygame.Rect(0, y_foot_end, w, sh_h))
    sh_scale = 1.0 + 0.08 * abs(stride)
    sh_w = max(w, int(round(w * sh_scale)))
    if sh_w != w:
        sh_scaled = pygame.transform.smoothscale(shadow_strip, (sh_w, sh_h))
        out.blit(sh_scaled, ((w - sh_w) // 2, y_foot_end))
    else:
        out.blit(shadow_strip, (0, y_foot_end))

    x_top, x_bot, has_cleft = _find_leg_cleft_line(body_surf, base_dir, gender)

    # 2. Articulated Leg Stride tailored to compass perspective (profile E vs 3/4 SE/NE vs front/back S/N)
    if base_dir == "e" and not has_cleft:
        # Single-column profile silhouette: true two-leg scissoring (depth-shaded far leg + bright near leg)!
        torso_dx = 0
        leg_src = body_surf.subsurface(pygame.Rect(0, y_hip, w, y_foot_end - y_hip))
        far_leg = _tint_surface(leg_src, (182, 178, 190))

        # Draw far leg first (behind), then near leg (in front) in 2px sheared strips from hip to boot
        leg_span = float(y_foot_end - y_hip)
        for dy_row in range(0, y_foot_end - y_hip, 2):
            rh = min(2, (y_foot_end - y_hip) - dy_row)
            t = dy_row / leg_span
            src_r = pygame.Rect(0, dy_row, w, rh)
            far_dx = int(round(-stride * 9.5 * t))
            far_dy = int(round(-lift_a * 2.8 * (t ** 1.15)))
            out.blit(far_leg, (far_dx, y_hip + dy_row + far_dy), src_r)

        for dy_row in range(0, y_foot_end - y_hip, 2):
            rh = min(2, (y_foot_end - y_hip) - dy_row)
            t = dy_row / leg_span
            src_r = pygame.Rect(0, dy_row, w, rh)
            near_dx = int(round(stride * 9.5 * t))
            near_dy = int(round(-lift_b * 2.8 * (t ** 1.15)))
            out.blit(leg_src, (near_dx, y_hip + dy_row + near_dy), src_r)

    elif base_dir in ("se", "ne", "e"):
        # Already-parted legs (SE/NE or parted-stance profile E): alternating stride along detected inter-leg cleft!
        torso_dx = 0 if base_dir == "e" else int(round(stride * 0.9))
        leg_span = float(y_foot_end - y_hip)

        # Combine body + optional SE boots overlay before slicing so Elven/Ancestral boots move with the feet!
        leg_combined = body_surf.copy()
        if boots_surf is not None:
            leg_combined.blit(boots_surf, (0, 0))

        # On SE the idle stance already has legs parted (~32px apart), so swing asymmetrically inward & outward
        if base_dir == "se":
            amp_a = 8.5 if stride > 0 else 4.2
            amp_b = 4.2 if stride > 0 else 8.5
        else:
            amp_a = 6.5
            amp_b = 6.5

        for dy_row in range(0, y_foot_end - y_hip, 2):
            rh = min(2, (y_foot_end - y_hip) - dy_row)
            y = y_hip + dy_row
            t = dy_row / leg_span
            cx = int(round(x_top + (x_bot - x_top) * ((y - 82.0) / 34.0)))
            cx = max(12, min(w - 12, cx))

            # Viewer-left leg (leg A)
            dx_a = int(round(stride * amp_a * t))
            lift_ya = int(round(-lift_a * 3.4 * t + lift_b * 0.8 * t))
            out.blit(leg_combined, (dx_a, y + lift_ya), pygame.Rect(0, y, cx, rh))

            # Viewer-right leg (leg B)
            dx_b = int(round(-stride * amp_b * t))
            lift_yb = int(round(-lift_b * 3.4 * t + lift_a * 0.8 * t))
            out.blit(leg_combined, (cx + dx_b, y + lift_yb), pygame.Rect(cx, y, w - cx, rh))

    else:
        # Front (S) and Back (N) views: crisp alternating knee-lift & foreshortened foot raise + subtle hip sway!
        torso_dx = int(round(-stride * 1.5))
        cx = max(20, min(w - 20, int(round((x_top + x_bot) * 0.5))))
        leg_h = y_foot_end - y_hip

        left_half = body_surf.subsurface(pygame.Rect(0, y_hip, cx, leg_h))
        right_half = body_surf.subsurface(pygame.Rect(cx, y_hip, w - cx, leg_h))

        # Left half lifts/bends knee on lift_a; plants firmly on lift_b
        lh_scaled_h = max(8, int(round(leg_h * (1.0 - lift_a * 0.14))))
        lh_surf = pygame.transform.smoothscale(left_half, (cx, lh_scaled_h))
        lh_dy = int(round(-lift_a * 2.2 + lift_b * 1.0))
        lh_dx = int(round(lift_a * 0.8))
        out.blit(lh_surf, (lh_dx, y_hip + lh_dy))

        # Right half lifts/bends knee on lift_b; plants firmly on lift_a
        rh_scaled_h = max(8, int(round(leg_h * (1.0 - lift_b * 0.14))))
        rh_surf = pygame.transform.smoothscale(right_half, (w - cx, rh_scaled_h))
        rh_dy = int(round(-lift_b * 2.2 + lift_a * 1.0))
        rh_dx = int(round(-lift_b * 0.8))
        out.blit(rh_surf, (cx + rh_dx, y_hip + rh_dy))

    # 3. Upper Body (head, shoulders, armored torso & waist overlap) rides smoothly over hip joint!
    upper_rect = pygame.Rect(0, 0, w, y_upper_end)
    out.blit(body_surf, (torso_dx, torso_dy), upper_rect)
    return out, torso_dx, torso_dy


def _animate_v2_cloak(
    cloak_surf: pygame.Surface,
    base_dir: str,
    torso_dx: int,
    torso_dy: int,
    walk_frame: int,
) -> pygame.Surface:
    """Animate an Elven Cloak with shoulders strictly pinned to the hero's neck/shoulders while the lower hem flows naturally."""
    import math

    w, h = cloak_surf.get_size()
    out = pygame.Surface((w, h), pygame.SRCALPHA)
    theta = 2.0 * math.pi * ((walk_frame - 1) % WALK_CYCLE_FRAMES) / float(WALK_CYCLE_FRAMES)
    stride = math.sin(theta)

    # Top collar & shoulder mantle (y < 48) stays 100% locked to (torso_dx, torso_dy) — ZERO shoulder detachment!
    y_pin = 48
    out.blit(cloak_surf, (torso_dx, torso_dy), pygame.Rect(0, 0, w, y_pin))

    # Below y_pin, progressive cloth ripple (t**1.65) sways/billows smoothly down to the hem
    y_end = min(h, 118)
    span = float(max(1, y_end - y_pin))
    for dy_row in range(0, y_end - y_pin, 2):
        rh = min(2, (y_end - y_pin) - dy_row)
        y = y_pin + dy_row
        t = dy_row / span
        flex = t ** 1.65
        if base_dir == "e":
            # Sleek trailing backward billow & gentle wave behind the striding side-profile hero
            wave = -(1.4 + 2.6 * abs(stride) + 1.0 * math.sin(theta - 1.5 * t)) * flex
            lift = -(1.1 * abs(stride)) * (t ** 1.45)
        elif base_dir in ("se", "ne"):
            # Soft 3/4 trailing sway + subtle cloth wave ripple
            wave = (-0.8 + stride * 2.2 + 0.9 * math.sin(theta - 1.8 * t)) * flex
            lift = -(0.5 * abs(stride)) * (t ** 1.5)
        else:
            # Symmetrical front/back pendulum hem sway in phase with the alternating stride
            wave = (stride * 2.5 + 0.8 * math.sin(theta - 2.0 * t)) * flex
            lift = 0.0
        dx = int(round(torso_dx + wave))
        dy = int(round(torso_dy + lift))
        out.blit(cloak_surf, (dx, y + dy), pygame.Rect(0, y, w, rh))
    return out


def _rotate_around_pivot(
    surf: pygame.Surface,
    angle_deg: float,
    pivot: tuple[float, float],
    dest_pivot: tuple[float, float],
) -> tuple[pygame.Surface, tuple[int, int]]:
    """Rotate `surf` cleanly around `pivot` so the weapon hilt stays locked inside the hero's fist."""
    import math

    w, h = surf.get_size()
    cx, cy = w * 0.5, h * 0.5
    vx = pivot[0] - cx
    vy = pivot[1] - cy
    # pygame.transform.rotozoom rotates counter-clockwise for positive angles
    rad = math.radians(-angle_deg)
    rx = vx * math.cos(rad) - vy * math.sin(rad)
    ry = vx * math.sin(rad) + vy * math.cos(rad)
    rot = pygame.transform.rotozoom(surf, angle_deg, 1.0)
    rw, rh = rot.get_size()
    pos_x = int(round(dest_pivot[0] - (rw * 0.5 + rx)))
    pos_y = int(round(dest_pivot[1] - (rh * 0.5 + ry)))
    return rot, (pos_x, pos_y)


def render_player_paperdoll(
    appearance: Mapping[str, str],
    *,
    armor_id: str = "PaddedArmor",
    weapon_id: str = "ShortSword",
    shield_id: str = "NoShield",
    boots_id: str = "LeatherBoots",
    cloak_id: str = "CanvasCloak",
    helm_id: str = "",
    size: int = 56,
    flip_x: bool = False,
    direction: str | None = None,
    walk_frame: int = 0,
    combat_pose: str = "",
    root: Path | None = None,
) -> pygame.Surface:
    """Composite a pre-rendered 3D grimdark hero sprite matching portrait, gear, 8-way facing, walk & combat poses."""
    import math

    base_root = root or _DEFAULT_ROOT
    portrait_id = appearance.get("portrait", "")
    build = appearance.get("build", "warrior")
    if portrait_id in HERO_PORTRAITS:
        build = HERO_PORTRAITS[portrait_id][1]
    gender = "female" if build == "valkyrie" else "male"
    is_elven_cloak = "elven" in (cloak_id or "").lower()

    # Resolve 8-way facing cleanly while preserving backwards compatibility with flip_x
    eff_dir = (direction or ("sw" if flip_x else "se")).lower()
    base_dir, mirror_x = _DIR_CANONICAL.get(eff_dir, ("se", bool(flip_x)))
    wf = int(walk_frame)
    if wf > 0 and not combat_pose:
        wf = ((wf - 1) % WALK_CYCLE_FRAMES) + 1
    else:
        wf = 0

    # Primary v2 modular grimdark miniature pipeline (128x128 matching Wave 1-3 monsters & portraits!)
    v2_folder = f"{gender}_v2"
    armor_key = _resolve_v2_armor(armor_id)
    v2_armor: pygame.Surface | None = None
    if base_dir != "se":
        v2_armor = _load_layer(base_root, f"{v2_folder}/dirs", f"{armor_key}_{base_dir}")
    if v2_armor is None:
        v2_armor = _load_layer(base_root, v2_folder, armor_key)
        base_dir = "se"

    if v2_armor is not None:
        canvas = pygame.Surface(v2_armor.get_size(), pygame.SRCALPHA)
        layout = _V2_GEAR_LAYOUT[gender][base_dir]

        c_back_dx, c_back_dy, cloak_over_body = layout["cloak_back"]
        c_front_dx, c_front_dy, show_cloak_front = layout["cloak_front"]
        w_dx, w_dy, w_flip, w_behind = layout["wpn"]
        s_dx, s_dy, s_flip, s_behind = layout["shd"]
        b_dx, b_dy, show_boots = layout["boots"]

        boots_surf: pygame.Surface | None = None
        if show_boots:
            boots_key = _resolve_v2_boots(boots_id)
            if boots_key:
                boots_surf = _load_layer(base_root, v2_folder, boots_key)

        # Compute articulated walk body & counter-swinging weapon/shield motion when walking
        torso_dx = 0
        torso_dy = 0
        wpn_anim_dx = wpn_anim_dy = 0
        shd_anim_dx = shd_anim_dy = 0
        wpn_angle = 0.0
        shd_scale = 1.0
        hit_tint = False
        cast_aura = False
        body_to_draw = v2_armor
        boots_baked = False
        if wf > 0:
            body_to_draw, torso_dx, torso_dy = _animate_v2_body(v2_armor, boots_surf, base_dir, gender, wf)
            boots_baked = (base_dir in ("se", "ne"))
            theta = 2.0 * math.pi * (wf - 1) / float(WALK_CYCLE_FRAMES)
            stride = math.sin(theta)
            if base_dir in ("s", "n"):
                wpn_anim_dx = torso_dx
                wpn_anim_dy = int(round(torso_dy - stride * 2.2))
                shd_anim_dx = torso_dx
                shd_anim_dy = int(round(torso_dy + stride * 1.8))
            elif base_dir == "e":
                wpn_anim_dx = int(round(-stride * 3.4))
                wpn_anim_dy = int(round(torso_dy + stride * 1.6))
                shd_anim_dx = int(round(stride * 2.2))
                shd_anim_dy = int(round(torso_dy - stride * 1.4))
            else:
                wpn_anim_dx = int(round(torso_dx - stride * 2.8))
                wpn_anim_dy = int(round(torso_dy + stride * 1.6))
                shd_anim_dx = int(round(torso_dx + stride * 2.0))
                shd_anim_dy = int(round(torso_dy - stride * 1.4))
        elif combat_pose:
            # Directional sign: flipped weapons point right (E/NE/N), unflipped point left (S/SE)
            fwd = 1 if w_flip else -1
            if combat_pose == "slash_windup":
                torso_dx = -2 * fwd
                torso_dy = -1
                wpn_angle = 32.0 * fwd
                wpn_anim_dx = -4 * fwd
                wpn_anim_dy = -5
                shd_anim_dx = -2 * fwd
            elif combat_pose == "slash_strike":
                torso_dx = 3 * fwd
                torso_dy = 1
                wpn_angle = -54.0 * fwd
                wpn_anim_dx = 9 * fwd
                wpn_anim_dy = 5
                shd_anim_dx = -2 * fwd
            elif combat_pose == "chop_windup":
                torso_dx = -2 * fwd
                torso_dy = -2
                wpn_angle = 58.0 * fwd
                wpn_anim_dx = -3 * fwd
                wpn_anim_dy = -11
                shd_anim_dx = -2 * fwd
            elif combat_pose == "chop_strike":
                torso_dx = 3 * fwd
                torso_dy = 2
                wpn_angle = -66.0 * fwd
                wpn_anim_dx = 9 * fwd
                wpn_anim_dy = 8
                shd_anim_dx = -2 * fwd
            elif combat_pose == "jab_strike":
                torso_dx = 4 * fwd
                torso_dy = 1
                wpn_anim_dx = 8 * fwd
            elif combat_pose == "cast_channel":
                torso_dy = -2
                wpn_angle = 18.0 * fwd
                wpn_anim_dy = -4
                shd_anim_dy = -3
                cast_aura = True
            elif combat_pose == "shield_block":
                torso_dx = -1 * fwd
                torso_dy = 1
                shd_anim_dx = 4 * (-1 if s_flip else 1)
                shd_anim_dy = -5
                shd_scale = 1.12
                wpn_angle = 14.0 * fwd
            elif combat_pose == "hit_recoil":
                torso_dx = -3 * fwd
                torso_dy = -1
                wpn_angle = 12.0 * fwd
                hit_tint = True

        c_back: pygame.Surface | None = None
        if is_elven_cloak:
            c_back = _load_layer(base_root, v2_folder, f"cloak_elven_{base_dir}")
            if c_back is None:
                c_back = _load_layer(base_root, v2_folder, "cloak_elven_back")
            if c_back is not None and wf > 0:
                c_back = _animate_v2_cloak(c_back, base_dir, torso_dx, torso_dy, wf)
        c_front = _load_layer(base_root, v2_folder, "cloak_elven") if (is_elven_cloak and show_cloak_front) else None

        wpn_key = _resolve_v2_weapon(weapon_id)
        is_2h_wpn = _is_two_handed_weapon_id(weapon_id)
        w_surf = _load_layer(base_root, v2_folder, wpn_key) if wpn_key else None
        if w_surf is not None and w_flip:
            w_surf = pygame.transform.flip(w_surf, True, False)

        # Compute final weapon blit surface & position (bold 1.16x grip-anchored scale for 2H weapons + strike pivot!)
        gx_raw, gy_raw = (49.0, 75.0) if gender == "female" else (51.0, 72.0)
        grip_x = (128.0 - gx_raw) if w_flip else gx_raw
        grip_y = gy_raw
        w_pos = (w_dx + wpn_anim_dx, w_dy + wpn_anim_dy)
        if w_surf is not None and is_2h_wpn:
            ww, wh = w_surf.get_size()
            scale_2h = 1.16
            nww, nwh = int(round(ww * scale_2h)), int(round(wh * scale_2h))
            w_surf = pygame.transform.smoothscale(w_surf, (nww, nwh))
            grip_x *= scale_2h
            grip_y *= scale_2h
            w_pos = (
                int(round(w_pos[0] + (128.0 - gx_raw if w_flip else gx_raw) - grip_x)),
                int(round(w_pos[1] + gy_raw - grip_y)),
            )
        if w_surf is not None and abs(wpn_angle) > 0.5:
            target_gx = (128.0 - gx_raw) if w_flip else gx_raw
            w_surf, w_pos = _rotate_around_pivot(
                w_surf,
                wpn_angle,
                (grip_x, grip_y),
                (target_gx + w_dx + wpn_anim_dx, gy_raw + w_dy + wpn_anim_dy),
            )

        # Two-handed weapons automatically sling the off-hand shield onto the hero's back (hidden in hand!)
        shd_key = None if is_2h_wpn else _resolve_v2_shield(shield_id)
        s_surf = _load_layer(base_root, v2_folder, shd_key) if shd_key else None
        if s_surf is not None and s_flip:
            s_surf = pygame.transform.flip(s_surf, True, False)
        s_pos = (s_dx + shd_anim_dx, s_dy + shd_anim_dy)
        if s_surf is not None and shd_scale != 1.0:
            sw, sh = s_surf.get_size()
            nsw, nsh = int(round(sw * shd_scale)), int(round(sh * shd_scale))
            s_surf = pygame.transform.smoothscale(s_surf, (nsw, nsh))
            s_pos = (s_pos[0] - (nsw - sw) // 2, s_pos[1] - (nsh - sh) // 2)

        body_draw_pos = (torso_dx, torso_dy) if (combat_pose and wf == 0) else (0, 0)
        if hit_tint:
            body_to_draw = _tint_surface(body_to_draw, (255, 175, 175))

        # 1. Behind-body layers (cloak drape when facing front/side, far-side shield/weapon)
        if c_back is not None and not cloak_over_body:
            cb_ox, cb_oy = body_draw_pos if (combat_pose and wf == 0) else (0, 0)
            canvas.blit(c_back, (c_back_dx + cb_ox, c_back_dy + cb_oy))
        if s_surf is not None and s_behind:
            canvas.blit(s_surf, s_pos)
        if w_surf is not None and w_behind:
            canvas.blit(w_surf, w_pos)

        # 2. Hero armored body (exact 8-direction turnaround sprite, articulated when walking!)
        canvas.blit(body_to_draw, body_draw_pos)

        # 3. Boots overlay (aligned for SE; already baked into animated legs during SE walk)
        if boots_surf is not None and not boots_baked:
            canvas.blit(boots_surf, (b_dx + body_draw_pos[0], b_dy + body_draw_pos[1]))

        # 4. Elven cloak over shoulders/back (3D hooded mantle & pleats pinned cleanly to shoulders!)
        if c_back is not None and cloak_over_body:
            cb_ox, cb_oy = body_draw_pos if (combat_pose and wf == 0) else (0, 0)
            canvas.blit(c_back, (c_back_dx + cb_ox, c_back_dy + cb_oy))
        if c_front is not None:
            canvas.blit(c_front, (c_front_dx + torso_dx, c_front_dy + torso_dy))

        # 5. Foreground weapon & shield
        if w_surf is not None and not w_behind:
            canvas.blit(w_surf, w_pos)
        if s_surf is not None and not s_behind:
            canvas.blit(s_surf, s_pos)

        # Subtle arcane casting glow halo around shoulders when channeling a Quantum Spell
        if cast_aura:
            aura = pygame.Surface((64, 64), pygame.SRCALPHA)
            pygame.draw.circle(aura, (165, 120, 255, 58), (32, 32), 28)
            pygame.draw.circle(aura, (220, 200, 255, 92), (32, 32), 18, 2)
            canvas.blit(aura, (32 + torso_dx, 28 + torso_dy))

        scaled = pygame.transform.smoothscale(canvas, (size, size))
        return pygame.transform.flip(scaled, True, False) if mirror_x else scaled

    # Fallback legacy Flare compositor (kept for backwards compatibility)
    hair_style = appearance.get("hair_style", "long" if gender == "female" else "short")
    hair_color = appearance.get("hair_color", "raven")
    cloak_color = appearance.get("cloak_color", "crimson")

    canvas = pygame.Surface((160, 160), pygame.SRCALPHA)
    pygame.draw.ellipse(canvas, (0, 0, 0, 130), (50, 138, 60, 18))
    pygame.draw.ellipse(canvas, (0, 0, 0, 90), (58, 141, 44, 12))

    feet_name, feet_tint = _resolve_boots_layer(boots_id)
    chest_name, legs_name, hands_name, armor_tint = _resolve_armor_layers(armor_id, cloak_color, is_elven_cloak)
    wpn_name, wpn_tint, wpn_glow = _resolve_weapon_layer(weapon_id)
    head_name, head_tint = _resolve_head_layer(
        gender, portrait_id, hair_style, hair_color, cloak_color, armor_id, is_elven_cloak, helm_id=helm_id
    )
    shd_name, shd_tint, shd_glow = _resolve_shield_layer(shield_id)

    ordered_slots: list[tuple[str | None, tuple[int, int, int] | None, tuple[int, int, int] | None]] = [
        (feet_name, feet_tint, None),
        (legs_name, armor_tint, None),
        (hands_name, armor_tint, None),
        (chest_name, armor_tint, None),
        (head_name, head_tint, None),
        (wpn_name, wpn_tint, wpn_glow),
        (shd_name, shd_tint, shd_glow),
    ]

    for layer_name, tint_rgb, glow_rgb in ordered_slots:
        if not layer_name:
            continue
        layer_surf = _load_layer(base_root, gender, layer_name)
        if layer_surf is None:
            continue
        if glow_rgb is not None:
            layer_surf = _add_arcane_glow(canvas, layer_surf, glow_rgb, tint_rgb=tint_rgb)
        elif tint_rgb is not None:
            layer_surf = _tint_surface(layer_surf, tint_rgb)
        canvas.blit(layer_surf, (0, 0))

    framed = pygame.Surface((150, 150), pygame.SRCALPHA)
    framed.blit(canvas, (0, 0), pygame.Rect(5, 10, 150, 150))
    scaled = pygame.transform.smoothscale(framed, (size, size))
    if flip_x:
        return pygame.transform.flip(scaled, True, False)
    return scaled
