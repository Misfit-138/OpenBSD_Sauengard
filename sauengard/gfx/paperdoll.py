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
    """Map Sauengard's 5 shield tiers onto Flare 3D (layer, tint_rgb, arcane_glow_rgb)."""
    sl = (shield_id or "NoShield").lower()
    if sl in ("", "noshield", "none"):
        return (None, None, None)
    if "quantum" in sl:
        return ("shield", (196, 176, 255), (150, 96, 255))
    if "tower" in sl:
        return ("shield", (180, 184, 192), None)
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
    if "quantum" in sl:
        return "shd_quantum_tower"
    if "tower" in sl:
        return "shd_tower"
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

# Per-direction gear anchor offsets in 128px reference coordinates (auto-scaled to 256x256 native sprites).
# Keys: wpn=(dx, dy, flip_x, behind), shd=(dx, dy, flip_x, behind),
#       cloak_back=(dx, dy, over_body), cloak_front=(dx, dy, show), boots=(dx, dy, show)
_V2_GEAR_LAYOUT: dict[str, dict[str, dict[str, tuple]]] = {
    "male": {
        "se": {
            "wpn": (-27, 0, True, False),
            "shd": (2, -1, False, False),
            "cloak_back": (0, 0, False),
            "cloak_front": (0, 0, False),  # Pure subtractive removal: keep full billowing back cloak without front chest flaps
            "boots": (0, 0, False),
        },
        "s": {
            "wpn": (-4, 7, False, False),
            "shd": (-5, 23, False, False),
            "cloak_back": (0, 0, False),
            "cloak_front": (3, 1, False),
            "boots": (0, 0, False),
        },
        "e": {
            "wpn": (-11, 8, True, False),
            "shd": (-13, 21, False, True),
            "cloak_back": (0, 0, False),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "ne": {
            "wpn": (-4, 6, True, True),
            "shd": (5, 22, True, True),
            "cloak_back": (0, 0, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "n": {
            "wpn": (4, 7, True, True),
            "shd": (4, 23, True, True),
            "cloak_back": (0, 0, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
    },
    "female": {
        "se": {
            "wpn": (-23, 1, True, False),
            "shd": (-6, 7, False, True),
            "cloak_back": (0, 0, False),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "s": {
            "wpn": (4, 2, False, False),
            "shd": (-11, 7, False, False),
            "cloak_back": (0, 0, False),
            "cloak_front": (1, 1, False),
            "boots": (0, 0, False),
        },
        "e": {
            "wpn": (-25, 2, True, False),
            "shd": (-15, 5, False, True),
            "cloak_back": (0, 0, False),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "ne": {
            "wpn": (-11, 2, True, True),
            "shd": (9, 6, True, True),
            "cloak_back": (0, 0, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "n": {
            "wpn": (-5, 2, True, True),
            "shd": (10, 7, True, True),
            "cloak_back": (0, 0, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
    },
}

# ---------------------------------------------------------------------------
# Male Hero Explicit Grip-Pivot Rig, 5-Angle Foreshortening & Closed-Fist Layering
# ---------------------------------------------------------------------------
# Measured in native 128x128 weapon sprite coordinates (auto-scaled to 256x256 canvas).
# Swords pivot at exact center of the wrapped leather hilt (pommel visibly extending below fist);
# IronMace, Morningstar, BattleAxe, ShortAxe & Flails grip ~18-20% up from the butt end;
# GreatAxe & War Mauls grip ~21-22% up from the butt end so they balance cleanly without poking behind the hip in Right (E).
_MALE_V2_WEAPON_GRIPS: dict[str, tuple[float, float]] = {
    "wpn_shortsword": (48.8, 69.8),
    "wpn_broadsword": (48.8, 69.8),
    "wpn_greatsword": (48.8, 69.8),
    "wpn_elvish_sword": (48.8, 69.8),
    "wpn_quantum_sword": (48.8, 69.8),
    "wpn_wyrd_sword": (48.8, 69.8),
    "wpn_short_axe": (46.0, 67.2),
    "wpn_battle_axe": (45.2, 67.5),
    "wpn_great_axe": (42.8, 66.8),
    "wpn_elvish_axe": (42.8, 66.8),
    "wpn_quantum_axe": (42.8, 66.8),
    "wpn_iron_mace": (51.6, 71.7),
    "wpn_morningstar": (50.5, 71.8),
    "wpn_spiked_flail": (50.5, 72.5),
    "wpn_elven_flail": (51.0, 74.0),
    "wpn_quantum_flail": (51.0, 74.0),
    "wpn_iron_war_maul": (56.6, 76.6),
    "wpn_obsidian_maul": (56.6, 75.6),
}

# Exact native shaft orientation (degrees CCW from +X in unflipped PNG) so local-space foreshortening
# aligns EVERY weapon shaft dead-horizontal before shortening ONLY along its length axis.
_MALE_V2_WEAPON_NATIVE_DEG: dict[str, float] = {
    "wpn_shortsword": 143.0,
    "wpn_broadsword": 143.0,
    "wpn_greatsword": 143.0,
    "wpn_elvish_sword": 143.0,
    "wpn_quantum_sword": 143.0,
    "wpn_wyrd_sword": 143.0,
    "wpn_short_axe": 142.0,
    "wpn_battle_axe": 142.0,
    "wpn_great_axe": 140.0,
    "wpn_elvish_axe": 140.0,
    "wpn_quantum_axe": 140.0,
    "wpn_iron_mace": 140.5,
    "wpn_morningstar": 140.0,
    "wpn_spiked_flail": 138.0,
    "wpn_elven_flail": 138.0,
    "wpn_quantum_flail": 138.0,
    "wpn_iron_war_maul": 139.0,
    "wpn_obsidian_maul": 139.0,
}

# Consistent UPWARD combat-ready 5-angle rig (Male Hero, 128px reference sockets):
# Every yaw angle keeps the weapon tip/head ABOVE the hand (never pointing at the floor!) and
# applies distortion-free LOCAL-SPACE foreshortening (`length_scale` along shaft, `width_scale` perpendicular):
#   - S  (0 deg):   UP-AND-LEFT  at 140 deg (40 deg above -X, ~10:30 o'clock), len=0.88, wid=1.00, closed fist
#   - SE (45 deg):  UP-AND-RIGHT at  29 deg (~2:00 o'clock), len=0.94, wid=1.00, IN FRONT of torso & shield, closed fist
#   - E  (90 deg):  UP-AND-RIGHT at  20 deg (~2:15 o'clock), len=1.00, wid=1.00, near-side closed fist
#   - NE (135 deg): UP-AND-RIGHT at  45 deg (~1:30 o'clock), len=0.84, wid=0.96, behind torso/right shoulder
#   - N  (180 deg): STEEP UP-RIGHT at 68 deg (~12:30-12:45 o'clock), len=0.76, wid=0.92, behind right arm/torso/backpack
_MALE_V2_WEAPON_RIG: dict[str, dict[str, object]] = {
    "s": {
        "hand": (43.5, 73.5),
        "flip_x": False,
        "target_angle_deg": 140.0,
        "length_scale": 0.88,
        "width_scale": 1.00,
        "depth_shade": 1.00,
        "behind": False,
        "weapon_over_shield": True,
        "closed_fist": True,
        "fist_angle_deg": 50.0,
    },
    "se": {
        "hand": (44.5, 69.0),
        "flip_x": True,
        "target_angle_deg": 29.0,
        "length_scale": 0.94,
        "width_scale": 1.00,
        "depth_shade": 1.00,
        "behind": False,
        "weapon_over_shield": True,
        "closed_fist": True,
        "fist_angle_deg": -61.0,
    },
    "e": {
        "hand": (68.5, 76.6),
        "flip_x": True,
        "target_angle_deg": 20.0,
        "length_scale": 1.00,
        "width_scale": 1.00,
        "depth_shade": 1.00,
        "behind": False,
        "weapon_over_shield": True,
        "closed_fist": True,
        "fist_angle_deg": -70.0,
    },
    "ne": {
        "hand": (79.5, 73.5),
        "flip_x": True,
        "target_angle_deg": 45.0,
        "length_scale": 0.84,
        "width_scale": 0.96,
        "depth_shade": 0.95,
        "behind": True,
        "weapon_over_shield": False,
        "closed_fist": False,
        "fist_angle_deg": 0.0,
    },
    "n": {
        "hand": (84.0, 73.0),
        "flip_x": True,
        "target_angle_deg": 68.0,
        "length_scale": 0.76,
        "width_scale": 0.92,
        "depth_shade": 0.90,
        "behind": True,
        "weapon_over_shield": False,
        "closed_fist": False,
        "fist_angle_deg": 0.0,
    },
}

# Male SE-only clearance override for blunt/axe/flail/maul heads (keeps ShortSword & GreatSword as-is,
# and NEVER touches Male S, E, NE, or N which are approved and locked).
_MALE_SE_HEAVY_WEAPON_KEYS: frozenset[str] = frozenset({
    "wpn_iron_mace",
    "wpn_morningstar",
    "wpn_battle_axe",
    "wpn_short_axe",
    "wpn_great_axe",
    "wpn_elvish_axe",
    "wpn_quantum_axe",
    "wpn_spiked_flail",
    "wpn_elven_flail",
    "wpn_quantum_flail",
    "wpn_iron_war_maul",
    "wpn_obsidian_maul",
})
_MALE_SE_HEAVY_HAND: tuple[float, float] = (42.5, 70.8)
_MALE_SE_HEAVY_ANGLE_DEG: float = 19.0
_MALE_SE_HEAVY_FIST_ANGLE_DEG: float = -71.0

# ---------------------------------------------------------------------------
# Female Hero Explicit Grip-Pivot Rig, 5-Angle Foreshortening & Closed-Fist Layering
# ---------------------------------------------------------------------------
# Measured in native 128x128 female_v2 weapon sprite coordinates (auto-scaled to 256x256 canvas).
# Swords pivot at exact center of wrapped leather grip (t=7.5px from butt, right below crossguard);
# IronMace, Morningstar, BattleAxe, Flails & Mauls pivot ~18-20% up from butt (capped <=7.5px butt
# extension so zero shaft pokes behind her sleek hip in Right (E) while leaving a crisp butt below fist in S).
_FEMALE_V2_WEAPON_GRIPS: dict[str, tuple[float, float]] = {
    "wpn_shortsword": (45.2, 72.7),
    "wpn_broadsword": (45.2, 72.7),
    "wpn_greatsword": (45.2, 72.7),
    "wpn_elvish_sword": (45.2, 72.7),
    "wpn_quantum_sword": (45.2, 72.7),
    "wpn_wyrd_sword": (45.2, 72.7),
    "wpn_short_axe": (44.6, 71.8),
    "wpn_battle_axe": (44.6, 72.5),
    "wpn_great_axe": (44.8, 71.6),
    "wpn_elvish_axe": (44.8, 71.6),
    "wpn_quantum_axe": (44.8, 71.6),
    "wpn_iron_mace": (50.3, 75.5),
    "wpn_morningstar": (51.5, 77.0),
    "wpn_spiked_flail": (49.4, 76.6),
    "wpn_elven_flail": (50.4, 78.9),
    "wpn_quantum_flail": (50.4, 78.9),
    "wpn_iron_war_maul": (56.8, 82.1),
    "wpn_obsidian_maul": (56.2, 80.5),
}

_FEMALE_V2_WEAPON_NATIVE_DEG: dict[str, float] = {
    "wpn_shortsword": 138.4,
    "wpn_broadsword": 138.1,
    "wpn_greatsword": 138.0,
    "wpn_elvish_sword": 138.0,
    "wpn_quantum_sword": 138.0,
    "wpn_wyrd_sword": 138.0,
    "wpn_short_axe": 139.9,
    "wpn_battle_axe": 145.1,
    "wpn_great_axe": 129.2,
    "wpn_elvish_axe": 131.0,
    "wpn_quantum_axe": 131.0,
    "wpn_iron_mace": 138.8,
    "wpn_morningstar": 139.3,
    "wpn_spiked_flail": 136.7,
    "wpn_elven_flail": 137.2,
    "wpn_quantum_flail": 136.5,
    "wpn_iron_war_maul": 136.9,
    "wpn_obsidian_maul": 137.1,
}

# Exact same UPWARD 5-angle combat-ready progression & local-space foreshortening ported to Female Hero:
#   - S  (0 deg):   UP-AND-LEFT  at 140 deg (~10:30 o'clock), len=0.88, wid=1.00, closed fist
#   - SE (45 deg):  UP-AND-RIGHT at  24 deg (~2:05 o'clock), len=0.94, wid=1.00, IN FRONT of torso & shield, closed fist
#   - E  (90 deg):  UP-AND-RIGHT at  20 deg (~2:15 o'clock), len=1.00, wid=1.00, near-side closed fist
#   - NE (135 deg): UP-AND-RIGHT at  45 deg (~1:30 o'clock), len=0.84, wid=0.96, behind torso/right shoulder
#   - N  (180 deg): STEEP UP-RIGHT at 68 deg (~12:30 o'clock), len=0.76, wid=0.92, behind right arm/torso/hair
_FEMALE_V2_WEAPON_RIG: dict[str, dict[str, object]] = {
    "s": {
        "hand": (48.0, 71.2),
        "flip_x": False,
        "target_angle_deg": 140.0,
        "length_scale": 0.88,
        "width_scale": 1.00,
        "depth_shade": 1.00,
        "behind": False,
        "weapon_over_shield": True,
        "closed_fist": True,
        "fist_angle_deg": 50.0,
    },
    "se": {
        "hand": (52.0, 73.6),
        "flip_x": True,
        "target_angle_deg": 24.0,
        "length_scale": 0.94,
        "width_scale": 1.00,
        "depth_shade": 1.00,
        "behind": False,
        "weapon_over_shield": True,
        "closed_fist": True,
        "fist_angle_deg": -66.0,
    },
    "e": {
        "hand": (63.5, 74.0),
        "flip_x": True,
        "target_angle_deg": 20.0,
        "length_scale": 1.00,
        "width_scale": 1.00,
        "depth_shade": 1.00,
        "behind": False,
        "weapon_over_shield": True,
        "closed_fist": True,
        "fist_angle_deg": -70.0,
    },
    "ne": {
        "hand": (73.5, 72.5),
        "flip_x": True,
        "target_angle_deg": 45.0,
        "length_scale": 0.84,
        "width_scale": 0.96,
        "depth_shade": 0.95,
        "behind": True,
        "weapon_over_shield": False,
        "closed_fist": False,
        "fist_angle_deg": 0.0,
    },
    "n": {
        "hand": (79.5, 71.5),
        "flip_x": True,
        "target_angle_deg": 68.0,
        "length_scale": 0.76,
        "width_scale": 0.92,
        "depth_shade": 0.90,
        "behind": True,
        "weapon_over_shield": False,
        "closed_fist": False,
        "fist_angle_deg": 0.0,
    },
}

# Exact hand/glove/gauntlet palettes sampled from each male & female armor tier's native sprites:
# (outline, dark_shadow, midtone, highlight, is_armored_gauntlet)
_MALE_V2_FIST_PALETTES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], bool]] = {
    "armor_padded": ((26, 16, 10), (62, 42, 30), (114, 83, 64), (156, 122, 96), False),
    "armor_leather": ((24, 15, 10), (54, 36, 26), (104, 75, 58), (144, 112, 90), False),
    "armor_studded": ((22, 15, 11), (46, 34, 26), (92, 71, 57), (128, 104, 86), False),
    "armor_scale": ((22, 20, 22), (54, 46, 42), (98, 94, 89), (158, 152, 144), True),
    "armor_half_plate": ((22, 21, 24), (56, 48, 44), (102, 98, 92), (158, 156, 150), True),
    "armor_full_plate": ((20, 21, 24), (50, 50, 48), (104, 106, 104), (172, 174, 170), True),
}

# Female SE-only clearance override for blunt/axe/flail/maul heads (keeps ShortSword, ElvishSword,
# GreatSword, Diagonal SE Walk, and Female S/E/NE/N 100% untouched).
_FEMALE_SE_HEAVY_HAND: tuple[float, float] = (51.5, 72.8)
_FEMALE_SE_HEAVY_ANGLE_DEG: float = 26.0
_FEMALE_SE_HEAVY_FIST_ANGLE_DEG: float = -64.0

_FEMALE_V2_FIST_PALETTES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], bool]] = {
    "armor_padded": ((64, 48, 38), (118, 94, 78), (158, 134, 118), (186, 162, 144), False),
    "armor_leather": ((18, 12, 9), (40, 27, 18), (68, 48, 33), (96, 70, 50), False),
    "armor_studded": ((16, 12, 10), (36, 28, 22), (62, 48, 38), (88, 70, 56), False),
    "armor_scale": ((12, 14, 16), (26, 29, 33), (48, 53, 59), (82, 88, 96), True),
    "armor_half_plate": ((14, 15, 18), (28, 31, 36), (52, 57, 64), (88, 94, 102), True),
    "armor_full_plate": ((12, 14, 16), (26, 29, 33), (50, 55, 61), (90, 96, 104), True),
}

_MALE_FIST_CACHE: dict[tuple[str, str, str, int, int], pygame.Surface] = {}


def _get_hero_rig_and_pose(
    gender: str,
    base_dir: str,
    wpn_key: str | None,
) -> tuple[dict[str, object] | None, tuple[float, float], float, float]:
    """Return `(rig_dict, hand_128, target_angle_deg, fist_angle_deg)` for Male or Female v2 heroes."""
    rigs = _FEMALE_V2_WEAPON_RIG if gender == "female" else _MALE_V2_WEAPON_RIG
    rig = rigs.get(base_dir)
    if rig is None:
        return None, (0.0, 0.0), 0.0, 0.0
    hand = rig["hand"]
    target_deg = float(rig["target_angle_deg"])
    fist_deg = float(rig["fist_angle_deg"])
    # SE-only clearance touch-up on blunt/axe/flail/maul heads (swords & all S/E/NE/N angles unchanged)
    if base_dir == "se" and wpn_key in _MALE_SE_HEAVY_WEAPON_KEYS:
        if gender == "male":
            hand = _MALE_SE_HEAVY_HAND
            target_deg = _MALE_SE_HEAVY_ANGLE_DEG
            fist_deg = _MALE_SE_HEAVY_FIST_ANGLE_DEG
        elif gender == "female":
            hand = _FEMALE_SE_HEAVY_HAND
            target_deg = _FEMALE_SE_HEAVY_ANGLE_DEG
            fist_deg = _FEMALE_SE_HEAVY_FIST_ANGLE_DEG
    return rig, (float(hand[0]), float(hand[1])), target_deg, fist_deg


def _rotate_surface_track_pivot(
    surf: pygame.Surface,
    angle_deg: float,
    pivot: tuple[float, float],
) -> tuple[pygame.Surface, tuple[float, float]]:
    """Rotate `surf` by `angle_deg` CCW (Pygame convention) and return `(rotated_surf, (new_px, new_py))`."""
    import math

    if abs(angle_deg) <= 0.05:
        return surf, pivot
    sw, sh = surf.get_size()
    vx = pivot[0] - sw * 0.5
    vy = pivot[1] - sh * 0.5
    rad = math.radians(-angle_deg)
    rx = vx * math.cos(rad) - vy * math.sin(rad)
    ry = vx * math.sin(rad) + vy * math.cos(rad)
    rot = pygame.transform.rotozoom(surf, angle_deg, 1.0)
    rw, rh = rot.get_size()
    return rot, (rw * 0.5 + rx, rh * 0.5 + ry)


_FEMALE_WPN_XFORM_CACHE: dict[tuple[int, str, str, int, bool, int], tuple[pygame.Surface, float, float]] = {}


def _transform_female_weapon_crisp_pil(
    w_surf: pygame.Surface,
    wpn_key: str,
    *,
    w_can: int,
    base_dir: str,
    is_2h_wpn: bool,
    w_flip: bool,
    gx_128: float,
    gy_128: float,
    native_deg: float,
    target_deg: float,
    len_scale: float,
    wid_scale: float,
    depth_shade: float,
    extra_angle_deg: float,
) -> tuple[pygame.Surface, float, float]:
    """Single-pass 2x-supersampled PIL affine + crisp unsharp weapon transform (eliminates 4x bilinear smearing)."""
    import math
    from PIL import Image, ImageFilter

    ang_key = int(round(extra_angle_deg * 10.0))
    ckey = (id(w_surf), wpn_key, base_dir, w_can, is_2h_wpn, ang_key)
    cached = _FEMALE_WPN_XFORM_CACHE.get(ckey)
    if cached is not None:
        return cached

    sw, sh = w_surf.get_size()
    raw_bytes = pygame.image.tobytes(w_surf, "RGBA")
    src = Image.frombytes("RGBA", (sw, sh), raw_bytes)

    gx_src = gx_128 * (sw / 128.0)
    gy_src = gy_128 * (sh / 128.0)
    if w_flip:
        src = src.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        gx_src = float(sw) - gx_src
        shaft_deg = 180.0 - native_deg
    else:
        shaft_deg = native_deg

    scale_total = (float(w_can) / float(max(1, sw))) * (1.06 if is_2h_wpn else 1.0)
    sx = len_scale * scale_total
    sy = wid_scale * scale_total

    # Forward linear map A = R_ccw(final_rot) @ diag(sx, sy) @ R_ccw(-shaft_deg) in screen (+Y down) coords
    t1 = math.radians(-shaft_deg)
    c1, s1 = math.cos(t1), math.sin(t1)
    # R_ccw(-shaft_deg) = [[c1, s1], [-s1, c1]]
    t2 = math.radians(target_deg + float(extra_angle_deg))
    c2, s2 = math.cos(t2), math.sin(t2)
    # R_ccw(t2) = [[c2, s2], [-s2, c2]]
    # M21 = diag(sx, sy) @ R_ccw(t1)
    m00, m01 = sx * c1, sx * s1
    m10, m11 = -sy * s1, sy * c1
    # A = R_ccw(t2) @ M21
    a00 = c2 * m00 + s2 * m10
    a01 = c2 * m01 + s2 * m11
    a10 = -s2 * m00 + c2 * m10
    a11 = -s2 * m01 + c2 * m11

    corners = ((0.0, 0.0), (float(sw), 0.0), (0.0, float(sh)), (float(sw), float(sh)))
    xs_out, ys_out = [], []
    for cx, cy in corners:
        vx, vy = cx - gx_src, cy - gy_src
        xs_out.append(a00 * vx + a01 * vy)
        ys_out.append(a10 * vx + a11 * vy)

    pad = 4.0
    min_x, max_x = min(xs_out), max(xs_out)
    min_y, max_y = min(ys_out), max(ys_out)
    out_w = max(8, int(math.ceil(max_x - min_x + 2.0 * pad)))
    out_h = max(8, int(math.ceil(max_y - min_y + 2.0 * pad)))
    gx_out = -min_x + pad
    gy_out = -min_y + pad

    det = a00 * a11 - a01 * a10
    inv00, inv01 = a11 / det, -a01 / det
    inv10, inv11 = -a10 / det, a00 / det

    # 2x supersampled single-pass BICUBIC affine warp -> crisp RGB UnsharpMask -> LANCZOS downsample
    ss = 2
    ss_w, ss_h = out_w * ss, out_h * ss
    inv_ss = 1.0 / float(ss)
    # Map (x_ss, y_ss) -> (xd, yd) = (x_ss * inv_ss, y_ss * inv_ss) -> source (xs, ys)
    aff = (
        inv00 * inv_ss,
        inv01 * inv_ss,
        gx_src - inv00 * gx_out - inv01 * gy_out,
        inv10 * inv_ss,
        inv11 * inv_ss,
        gy_src - inv10 * gx_out - inv11 * gy_out,
    )
    warped = src.transform((ss_w, ss_h), Image.Transform.AFFINE, aff, resample=Image.Resampling.BICUBIC)
    r_ch, g_ch, b_ch, a_ch = warped.split()
    rgb = Image.merge("RGB", (r_ch, g_ch, b_ch)).filter(
        ImageFilter.UnsharpMask(radius=1.0, percent=155, threshold=2)
    )
    warped = Image.merge("RGBA", (*rgb.split(), a_ch))
    final_im = warped.resize((out_w, out_h), Image.Resampling.LANCZOS)

    # Subtle alpha edge tightening so crisp weapon silhouettes match pixel-art armor with zero hazy halo
    r_f, g_f, b_f, a_f = final_im.split()
    a_f = a_f.point(lambda v: 0 if v < 18 else (255 if v > 224 else min(255, int(round((v - 18) * (255.0 / 206.0))))))
    final_im = Image.merge("RGBA", (r_f, g_f, b_f, a_f))

    surf = pygame.image.frombytes(final_im.tobytes(), (out_w, out_h), "RGBA")
    if pygame.display.get_surface() is not None:
        surf = surf.convert_alpha()
    if depth_shade < 0.995:
        sh_v = max(140, min(255, int(round(255.0 * depth_shade))))
        surf = surf.copy()
        surf.fill((sh_v, sh_v, min(255, sh_v + 6), 255), special_flags=pygame.BLEND_RGBA_MULT)

    if len(_FEMALE_WPN_XFORM_CACHE) > 256:
        _FEMALE_WPN_XFORM_CACHE.clear()
    _FEMALE_WPN_XFORM_CACHE[ckey] = (surf, gx_out, gy_out)
    return surf, gx_out, gy_out


def _transform_hero_v2_weapon(
    w_surf: pygame.Surface,
    wpn_key: str,
    *,
    gender: str = "male",
    w_can: int,
    sc: float,
    base_dir: str,
    is_2h_wpn: bool,
    hand_dest: tuple[float, float],
    extra_angle_deg: float = 0.0,
) -> tuple[pygame.Surface, tuple[int, int], tuple[float, float]]:
    """Transform a Male or Female Hero weapon in LOCAL shaft space around `(grip_x, grip_y)` and lock onto `hand_dest`.

    Pipeline order (distortion-free — NEVER squashes weapon heads in screen-X!):
      1. Optional horizontal flip (`flip_x`)
      2. Optional 2H scale (`1.06x`)
      3. Rotate weapon shaft to local horizontal `+X` (`-shaft_deg`) so length = X and perpendicular head width = Y
      4. Apply local foreshortening (`length_scale` along shaft X, `width_scale` along head Y)
      5. Rotate directly to `target_angle_deg + extra_angle_deg` around the tracked `(grip_x, grip_y)`
      6. Optional subtle depth darkening for rear angles (`NE`, `N`)
      7. Translate so `(grip_x, grip_y)` lands on `hand_dest` to the exact pixel

    Returns `(transformed_surf, (pos_x, pos_y), (world_grip_x, world_grip_y))`.
    """
    rig, _, target_deg, _ = _get_hero_rig_and_pose(gender, base_dir, wpn_key)
    assert rig is not None
    w_flip = bool(rig["flip_x"])
    len_scale = float(rig["length_scale"])
    wid_scale = float(rig["width_scale"])
    depth_shade = float(rig.get("depth_shade", 1.0))

    grips_tbl = _FEMALE_V2_WEAPON_GRIPS if gender == "female" else _MALE_V2_WEAPON_GRIPS
    native_tbl = _FEMALE_V2_WEAPON_NATIVE_DEG if gender == "female" else _MALE_V2_WEAPON_NATIVE_DEG
    default_grip = (44.4, 72.0) if gender == "female" else (48.8, 69.8)
    gx_128, gy_128 = grips_tbl.get(wpn_key, default_grip)
    native_deg = native_tbl.get(wpn_key, 138.0 if gender == "female" else 141.0)

    if gender == "female":
        surf, gx, gy = _transform_female_weapon_crisp_pil(
            w_surf,
            wpn_key,
            w_can=w_can,
            base_dir=base_dir,
            is_2h_wpn=is_2h_wpn,
            w_flip=w_flip,
            gx_128=gx_128,
            gy_128=gy_128,
            native_deg=native_deg,
            target_deg=target_deg,
            len_scale=len_scale,
            wid_scale=wid_scale,
            depth_shade=depth_shade,
            extra_angle_deg=extra_angle_deg,
        )
        pos_x = int(round(hand_dest[0] - gx))
        pos_y = int(round(hand_dest[1] - gy))
        world_grip = (float(pos_x) + gx, float(pos_y) + gy)
        return surf, (pos_x, pos_y), world_grip

    gx = gx_128 * sc
    gy = gy_128 * sc
    surf = w_surf

    if w_flip:
        surf = pygame.transform.flip(surf, True, False)
        gx = float(surf.get_width()) - gx
        shaft_deg = 180.0 - native_deg
    else:
        shaft_deg = native_deg

    if is_2h_wpn:
        ww, wh = surf.get_size()
        scale_2h = 1.06
        nww = max(4, int(round(ww * scale_2h)))
        nwh = max(4, int(round(wh * scale_2h)))
        surf = pygame.transform.smoothscale(surf, (nww, nwh))
        gx *= nww / float(max(1, ww))
        gy *= nwh / float(max(1, wh))

    # Apply local-space shaft-axis foreshortening BEFORE rotating to world angle so weapon heads stay solid & round!
    if abs(len_scale - 1.0) > 0.004 or abs(wid_scale - 1.0) > 0.004:
        # Step A: align shaft dead-horizontal along +X (tip at +X, head width along Y)
        surf, (gx, gy) = _rotate_surface_track_pivot(surf, -shaft_deg, (gx, gy))
        # Step B: shorten ONLY along shaft X (`len_scale`) while keeping perpendicular head width (`wid_scale`) intact
        rw, rh = surf.get_size()
        fw = max(4, int(round(rw * len_scale)))
        fh = max(4, int(round(rh * wid_scale)))
        surf = pygame.transform.smoothscale(surf, (fw, fh))
        gx *= fw / float(max(1, rw))
        gy *= fh / float(max(1, rh))
        # Step C: rotate directly from +X (0 deg) to desired world angle
        final_rot = target_deg + float(extra_angle_deg)
    else:
        # Full 1.0x length/width (Right E): single clean rotation directly from shaft_deg -> target_deg
        final_rot = (target_deg - shaft_deg) + float(extra_angle_deg)

    surf, (gx, gy) = _rotate_surface_track_pivot(surf, final_rot, (gx, gy))

    if depth_shade < 0.995:
        sh_v = max(140, min(255, int(round(255.0 * depth_shade))))
        surf = surf.copy()
        surf.fill((sh_v, sh_v, min(255, sh_v + 6), 255), special_flags=pygame.BLEND_RGBA_MULT)

    pos_x = int(round(hand_dest[0] - gx))
    pos_y = int(round(hand_dest[1] - gy))
    world_grip = (float(pos_x) + gx, float(pos_y) + gy)
    return surf, (pos_x, pos_y), world_grip


def _transform_male_v2_weapon(
    w_surf: pygame.Surface,
    wpn_key: str,
    *,
    w_can: int,
    sc: float,
    base_dir: str,
    is_2h_wpn: bool,
    hand_dest: tuple[float, float],
    extra_angle_deg: float = 0.0,
) -> tuple[pygame.Surface, tuple[int, int], tuple[float, float]]:
    """Backwards-compatible wrapper for Male Hero local-space weapon transform."""
    return _transform_hero_v2_weapon(
        w_surf,
        wpn_key,
        gender="male",
        w_can=w_can,
        sc=sc,
        base_dir=base_dir,
        is_2h_wpn=is_2h_wpn,
        hand_dest=hand_dest,
        extra_angle_deg=extra_angle_deg,
    )


def _get_hero_closed_fist_overlay(
    armor_key: str,
    base_dir: str,
    sc: float,
    *,
    gender: str = "male",
    fist_angle_deg: float | None = None,
) -> pygame.Surface:
    """Build and cache a sculpted 3D closed-fist / wrapped-fingers foreground overlay matched to `armor_key` and `gender`."""
    rigs = _FEMALE_V2_WEAPON_RIG if gender == "female" else _MALE_V2_WEAPON_RIG
    fist_ang = float(rigs[base_dir]["fist_angle_deg"]) if fist_angle_deg is None else float(fist_angle_deg)
    sc_key = int(round(sc * 10.0))
    ang_key = int(round(fist_ang))
    cache_key = (gender, armor_key, base_dir, sc_key, ang_key)
    cached = _MALE_FIST_CACHE.get(cache_key)
    if cached is not None:
        return cached

    pal_tbl = _FEMALE_V2_FIST_PALETTES if gender == "female" else _MALE_V2_FIST_PALETTES
    outline, dark, mid, hi, armored = pal_tbl.get(armor_key, pal_tbl["armor_padded"])

    # Draw crisp clenched fist at canonical 256px scale (30x30 centered at (15, 15)) with horizontal finger ridges
    # designed to wrap perpendicular to a vertical 90-deg shaft, then rotate by `target_angle_deg - 90`!
    sz = 30
    raw = pygame.Surface((sz, sz), pygame.SRCALPHA)
    cx, cy = 15, 15

    if gender == "female":
        if armored:
            fw, fh = (11, 12)
        else:
            fw, fh = (10, 11) if base_dir == "s" else (11, 12)
    else:
        if base_dir == "s":
            fw, fh = 13, 14
        elif base_dir == "se":
            fw, fh = 12, 13
        else:
            fw, fh = 13, 14

    x0 = cx - fw // 2
    y0 = cy - fh // 2

    # 1. Outer grimdark silhouette border + shadowed base
    pygame.draw.rect(raw, (*outline, 255), pygame.Rect(x0 - 1, y0 - 1, fw + 2, fh + 2), border_radius=4)
    pygame.draw.rect(raw, (*dark, 255), pygame.Rect(x0, y0, fw, fh), border_radius=3)
    pygame.draw.rect(raw, (*mid, 255), pygame.Rect(x0, y0, fw - 1, fh - 1), border_radius=3)

    # 2. Three distinct curled finger ridges separated by crisp dark creases wrapping tightly across the handle
    step_y = 3 if gender == "female" else 4
    finger_ys = (y0 + 1, y0 + 1 + step_y, y0 + 1 + step_y * 2)
    ridge_h = 2 if gender == "female" else 3
    for fi, fy in enumerate(finger_ys):
        if fy + ridge_h > y0 + fh:
            continue
        f_col = hi if (fi == 0 or (armored and fi == 1)) else mid
        pygame.draw.rect(raw, (*f_col, 255), pygame.Rect(x0 + 1, fy, max(2, fw - 3), min(ridge_h, y0 + fh - fy)), border_radius=1)
        if fi in (0, 1):
            if gender == "female" and armored:
                glint = (
                    min(255, hi[0] + 14),
                    min(255, hi[1] + 15),
                    min(255, hi[2] + 18),
                )
            elif gender == "female":
                glint = (
                    min(255, hi[0] + 6),
                    min(255, hi[1] + 5),
                    min(255, hi[2] + 4),
                )
            else:
                glint = (
                    min(255, hi[0] + (28 if armored else 16)),
                    min(255, hi[1] + (28 if armored else 14)),
                    min(255, hi[2] + (30 if armored else 12)),
                )
            pygame.draw.line(raw, (*glint, 255), (x0 + 2, fy), (x0 + max(3, fw - 4), fy), 1)
        crease_y = fy + ridge_h
        if crease_y < y0 + fh - 1:
            pygame.draw.line(raw, (*dark, 245), (x0 + 1, crease_y), (x0 + fw - 2, crease_y), 1)

    # 3. Wrapped thumb cap locking firmly across the top-inner corner of the curled knuckles
    tw, th = (5, 4) if gender == "female" else (6, 5)
    thumb_x = (x0 + fw - tw + 1) if base_dir == "s" else (x0 + 1)
    thumb_rect = pygame.Rect(thumb_x, y0 - 1, tw, th)
    pygame.draw.ellipse(raw, (*outline, 255), thumb_rect.inflate(2, 2))
    pygame.draw.ellipse(raw, (*mid, 255), thumb_rect)
    pygame.draw.line(raw, (*hi, 255), (thumb_x + 1, y0), (thumb_x + max(2, tw - 2), y0), 1)

    if abs(fist_ang) > 0.5:
        raw = pygame.transform.rotozoom(raw, fist_ang, 1.0)

    if abs(sc - 2.0) > 0.02:
        rw, rh = raw.get_size()
        tw_s = max(4, int(round(rw * (sc / 2.0))))
        th_s = max(4, int(round(rh * (sc / 2.0))))
        raw = pygame.transform.smoothscale(raw, (tw_s, th_s))

    _MALE_FIST_CACHE[cache_key] = raw
    return raw


def _get_male_closed_fist_overlay(
    armor_key: str,
    base_dir: str,
    sc: float,
) -> pygame.Surface:
    """Backwards-compatible wrapper for Male Hero closed fist overlay."""
    return _get_hero_closed_fist_overlay(armor_key, base_dir, sc, gender="male")


def _erase_front_hanging_fingers(
    body_surf: pygame.Surface,
    sc: float,
    *,
    gender: str = "male",
    hand_dx: int = 0,
    hand_dy: int = 0,
) -> pygame.Surface:
    """Trim 100% of the relaxed dangling right fingertips in Front (S) so only the clenched fist grips the weapon."""
    out = body_surf.copy()
    w, h = out.get_size()
    if gender == "female":
        # Verified pixel map across all 6 female armors: hanging fingers end at x<=50.5, hip/tasset begins at x>=51.0
        rx0, ry0, rx1, ry1 = 44.0, 71.5, 50.6, 79.0
    else:
        # Verified pixel map across all 6 male armors: hanging fingers end at x<=48.5, tunic begins at x>=49.0
        rx0, ry0, rx1, ry1 = 39.5, 74.5, 48.9, 82.0
    x0 = max(0, int(round(rx0 * sc)) + hand_dx)
    y0 = max(0, int(round(ry0 * sc)) + hand_dy)
    x1 = min(w, int(round(rx1 * sc)) + hand_dx)
    y1 = min(h, int(round(ry1 * sc)) + hand_dy)
    if x1 > x0 and y1 > y0:
        out.fill((0, 0, 0, 0), pygame.Rect(x0, y0, x1 - x0, y1 - y0))
    return out


def _tint_female_gloved_right_hand(
    body_surf: pygame.Surface,
    armor_key: str,
    base_dir: str,
    sc: float,
    *,
    hand_dx: int = 0,
    hand_dy: int = 0,
) -> pygame.Surface:
    """Mask/erase ghost hanging fingertips under Female gauntlets (S/SE/E) and match wrist pixels to steel, leather, or shaded skin."""
    if base_dir not in ("s", "se", "e"):
        return body_surf
    pal = _FEMALE_V2_FIST_PALETTES.get(armor_key)
    if pal is None:
        return body_surf
    _, dark, mid, hi, is_armored = pal

    # Tight 128px-ref bounding box around ONLY the Female right hand/lower wrist (never touching upper arm!)
    if base_dir == "s":
        rx0, ry0, rx1, ry1 = 44.0, 66.2, 51.2, 79.5
    elif base_dir == "se":
        rx0, ry0, rx1, ry1 = 48.0, 67.0, 56.0, 80.5
    else:  # "e"
        rx0, ry0, rx1, ry1 = 59.5, 67.5, 68.5, 80.5

    out = body_surf.copy()
    w, h = out.get_size()
    x0 = max(0, int(round(rx0 * sc)) + hand_dx)
    y0 = max(0, int(round(ry0 * sc)) + hand_dy)
    x1 = min(w, int(round(rx1 * sc)) + hand_dx)
    y1 = min(h, int(round(ry1 * sc)) + hand_dy)
    y_ghost_cut = int(round(74.2 * sc)) + hand_dy

    for py in range(y0, y1):
        # Find nearest cool-toned armor/skirt donor pixel to the left of the finger column for seamless ghost-finger erasure
        donor_col = (dark[0], dark[1], dark[2], 255)
        if is_armored and py >= y_ghost_cut and base_dir in ("e", "se"):
            for dx_probe in range(1, int(round(7.0 * sc))):
                sx = x0 - dx_probe
                if sx < 0:
                    break
                dc = out.get_at((sx, py))
                if dc.a > 180 and abs(dc.r - dc.b) <= 10 and (0.299 * dc.r + 0.587 * dc.g + 0.114 * dc.b) < 95:
                    donor_col = (dc.r, dc.g, dc.b, 255)
                    break

        for px_i in range(x0, x1):
            c = out.get_at((px_i, py))
            if c.a < 40:
                continue
            lum = 0.299 * c.r + 0.587 * c.g + 0.114 * c.b
            warm = c.r - c.b

            # 1. Below closed fist on armored tiers (ScaleMail/HalfPlate/FullPlate) in E/SE:
            #    completely erase/inpaint hanging ghost fingertips (including dark-shaded skin down to lum>=45!)
            if is_armored and base_dir in ("e", "se") and py >= y_ghost_cut:
                if warm >= 4 and lum >= 45.0:
                    out.set_at((px_i, py), (donor_col[0], donor_col[1], donor_col[2], c.a))
                    continue

            # 2. Upper wrist / palm skin pixels -> match tier steel gauntlet, brown leather glove, or shaded Padded skin
            min_lum = 78.0 if is_armored else 100.0
            if lum > min_lum and warm >= 4:
                t = max(0.0, min(1.0, (lum - min_lum) / (220.0 - min_lum)))
                if t < 0.5:
                    u = t * 2.0
                    nr = int(round(dark[0] * (1.0 - u) + mid[0] * u))
                    ng = int(round(dark[1] * (1.0 - u) + mid[1] * u))
                    nb = int(round(dark[2] * (1.0 - u) + mid[2] * u))
                else:
                    u = (t - 0.5) * 2.0
                    nr = int(round(mid[0] * (1.0 - u) + hi[0] * u))
                    ng = int(round(mid[1] * (1.0 - u) + hi[1] * u))
                    nb = int(round(mid[2] * (1.0 - u) + hi[2] * u))
                out.set_at((px_i, py), (nr, ng, nb, c.a))
    return out


def _erase_male_front_hanging_fingers(
    body_surf: pygame.Surface,
    sc: float,
    *,
    hand_dx: int = 0,
    hand_dy: int = 0,
) -> pygame.Surface:
    """Backwards-compatible wrapper for Male Front (S) finger eraser."""
    return _erase_front_hanging_fingers(body_surf, sc, gender="male", hand_dx=hand_dx, hand_dy=hand_dy)


WALK_CYCLE_FRAMES: int = 8
IDLE_BREATH_FRAMES: int = 6
_CLEFT_CACHE: dict[int, tuple[float, float, bool]] = {}


def _find_leg_cleft_line(surf: pygame.Surface, base_dir: str, gender: str) -> tuple[float, float, bool]:
    """Locate the linear inter-leg gap (x_at_hip, x_at_boot, has_real_cleft) at any hero sprite resolution."""
    key = id(surf)
    if key in _CLEFT_CACHE:
        return _CLEFT_CACHE[key]
    w, h = surf.get_size()
    sc = w / 128.0
    default_128 = (61.0, 59.0)
    if base_dir == "se":
        default_128 = (64.0, 62.0) if gender == "female" else (61.0, 45.0)
    elif base_dir == "ne":
        default_128 = (64.0, 62.0) if gender == "female" else (62.0, 58.0)
    elif base_dir == "e":
        default_128 = (63.0, 59.0)
    default = (default_128[0] * sc, default_128[1] * sc)

    y_start = int(round(86 * sc))
    y_end = min(h - int(round(10 * sc)), int(round(118 * sc)))
    y_ref = 82.0 * sc
    y_span = max(1.0, 34.0 * sc)
    step = max(2, int(round(2 * sc)))

    pts: list[tuple[int, float]] = []
    for y in range(y_start, y_end, step):
        t = (y - y_ref) / y_span
        est = default[0] + (default[1] - default[0]) * t
        lo = max(int(round(36 * sc)), int(est - 10 * sc))
        hi = min(w - int(round(36 * sc)), int(est + 10 * sc))
        # Verify solid leg pixels exist on BOTH sides of the candidate gap
        pad_x = int(round(12 * sc))
        margin = int(round(24 * sc))
        xs = [x for x in range(max(margin, lo - pad_x), min(w - margin, hi + pad_x), max(1, int(round(sc)))) if surf.get_at((x, y)).a > 90]
        if len(xs) < 6:
            continue
        inner_lo = max(lo, xs[0] + int(round(4 * sc)))
        inner_hi = min(hi, xs[-1] - int(round(4 * sc)))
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
        n = float(len(pts))
        sy = sum(p[0] for p in pts)
        sx = sum(p[1] for p in pts)
        syy = sum(p[0] * p[0] for p in pts)
        sxy = sum(p[0] * p[1] for p in pts)
        denom = n * syy - sy * sy
        if abs(denom) > 1e-4:
            m = (n * sxy - sy * sx) / denom
            b = (sx - m * sy) / n
            res = (m * y_ref + b, m * (116.0 * sc) + b, True)
            _CLEFT_CACHE[key] = res
            return res

    res = (default[0], default[1], False)
    _CLEFT_CACHE[key] = res
    return res


def _animate_v2_idle(
    body_surf: pygame.Surface,
    boots_surf: pygame.Surface | None,
    idle_frame: int,
) -> tuple[pygame.Surface, int, int, float]:
    """Synthesize subtle planted chest-breathing (boots stay 100% locked to the floor; torso & shoulders heave gently).

    Returns (animated_body_surface, torso_dx, torso_dy, breath_01).
    """
    import math

    w, h = body_surf.get_size()
    sc = w / 128.0
    theta = 2.0 * math.pi * ((idle_frame - 1) % IDLE_BREATH_FRAMES) / float(IDLE_BREATH_FRAMES)
    # Smooth inhale/exhale wave in [0.0, 1.0] (slightly slower dwell at exhale for natural human rhythm)
    breath = 0.5 - 0.5 * math.cos(theta)
    breath = breath ** 1.25

    out = pygame.Surface((w, h), pygame.SRCALPHA)
    y_hip = int(round(82 * sc))
    y_overlap = int(round(87 * sc))

    # 1. Lower body & boots stay 100% planted on the ground plane (zero vertical jitter!)
    lower_rect = pygame.Rect(0, y_hip, w, h - y_hip)
    out.blit(body_surf, (0, y_hip), lower_rect)
    if boots_surf is not None:
        out.blit(boots_surf, (0, y_hip), lower_rect)

    # 2. Upper torso, chest & head gently expand upward by up to ~1.35px (in 128px space -> ~2.7px at 256px)
    lift_px = int(round(breath * 1.45 * sc))
    upper = body_surf.subsurface(pygame.Rect(0, 0, w, y_overlap))
    if lift_px > 0:
        # Subtle vertical chest expansion keeping waist seam continuously overlapped
        new_uh = y_overlap + lift_px
        stretched = pygame.transform.smoothscale(upper, (w, new_uh))
        out.blit(stretched, (0, -lift_px))
    else:
        out.blit(upper, (0, 0))

    return out, 0, -lift_px, breath


def _animate_v2_body(
    body_surf: pygame.Surface,
    boots_surf: pygame.Surface | None,
    base_dir: str,
    gender: str,
    walk_frame: int,
) -> tuple[pygame.Surface, int, int, float]:
    """Synthesize a fluid 8-frame articulated 3D walking stride at full native sprite resolution (256x256).

    Features:
      - Two-segment thigh + bent-knee shin articulation on side (E) & 3/4 (SE/NE) views with far-leg depth shading.
      - True perspective stepping foreshortening + darkened trailing boot on front (S) & back (N) views.
      - Natural forward walking lean (E/SE/NE) and hip/shoulder counter-roll (S/N) around the hip pivot.

    Returns (animated_body_surface, torso_dx, torso_dy, torso_tilt_deg) so weapons, shields, and cloaks
    lock smoothly onto the hero's real locomotion cadence.
    """
    import math

    w, h = body_surf.get_size()
    sc = w / 128.0
    out = pygame.Surface((w, h), pygame.SRCALPHA)

    theta = 2.0 * math.pi * ((walk_frame - 1) % WALK_CYCLE_FRAMES) / float(WALK_CYCLE_FRAMES)
    stride = math.sin(theta)
    lift_a = max(0.0, stride)
    lift_b = max(0.0, -stride)
    # Crisp double-bounce vertical cadence: lowest on heel strike, highest on mid-stance pass
    bob_f = (-abs(math.cos(theta)) * 3.1 + 0.55) * sc
    torso_dy = int(round(bob_f))

    y_hip = int(round(79 * sc))
    y_upper_end = int(round(88 * sc))  # 9px*sc waist/tunic overlap hides the hip pivot seamlessly during forward lean!
    y_foot_end = int(round(123 * sc))
    row_step = max(2, int(round(2 * sc)))

    # 1. Any baked ground strip below boots stays anchored on the stone
    if h > y_foot_end:
        sh_h = h - y_foot_end
        shadow_strip = body_surf.subsurface(pygame.Rect(0, y_foot_end, w, sh_h))
        sh_scale = 1.0 + 0.08 * abs(stride)
        sh_w = max(w, int(round(w * sh_scale)))
        if sh_w != w:
            sh_scaled = pygame.transform.smoothscale(shadow_strip, (sh_w, sh_h))
            out.blit(sh_scaled, ((w - sh_w) // 2, y_foot_end))
        else:
            out.blit(shadow_strip, (0, y_foot_end))

    x_top, x_bot, has_cleft = _find_leg_cleft_line(body_surf, base_dir, gender)
    torso_tilt_deg = 0.0

    # 2. Articulated Two-Segment Leg Stride tailored to compass perspective
    if base_dir == "e":
        # Pure side profile: true two-leg scissoring with trailing knee bend & far-leg 3D depth shading!
        torso_dx = int(round(1.6 * sc))
        # Natural forward walking momentum lean (~4.0 deg forward + subtle stride pitch!)
        torso_tilt_deg = -(3.8 + 1.1 * abs(stride))
        leg_src = body_surf.subsurface(pygame.Rect(0, y_hip, w, y_foot_end - y_hip))
        far_leg = _tint_surface(leg_src, (176, 172, 186))
        leg_span = float(max(1, y_foot_end - y_hip))

        def _knee_curve(t: float, s_val: float, lift_val: float) -> tuple[int, int]:
            # Upper thigh swings forward/back; below knee (t > 0.46), trailing shin bends backward naturally!
            dx_base = s_val * 12.2 * sc * t
            if t > 0.46 and s_val < 0.0:
                knee_u = (t - 0.46) / 0.54
                dx_base -= abs(s_val) * 5.4 * sc * (knee_u ** 1.35)
            elif t > 0.46 and s_val > 0.0:
                # Leading shin extends gently forward toward heel strike
                knee_u = (t - 0.46) / 0.54
                dx_base += s_val * 2.0 * sc * knee_u
            dy_lift = -lift_val * 4.4 * sc * (t ** 1.18)
            return int(round(dx_base)), int(round(dy_lift))

        # Far leg first (behind), then near leg (in front)
        for dy_row in range(0, y_foot_end - y_hip, row_step):
            rh = min(row_step, (y_foot_end - y_hip) - dy_row)
            t = dy_row / leg_span
            fdx, fdy = _knee_curve(t, -stride, lift_a)
            out.blit(far_leg, (fdx, y_hip + dy_row + fdy), pygame.Rect(0, dy_row, w, rh))

        for dy_row in range(0, y_foot_end - y_hip, row_step):
            rh = min(row_step, (y_foot_end - y_hip) - dy_row)
            t = dy_row / leg_span
            ndx, ndy = _knee_curve(t, stride, lift_b)
            out.blit(leg_src, (ndx, y_hip + dy_row + ndy), pygame.Rect(0, dy_row, w, rh))

    elif base_dir in ("se", "ne"):
        # 3/4 diagonal views: true along-diagonal passing stride with zero sideways crab-straddle!
        torso_dx = int(round((stride * 0.9 + 0.6) * sc))
        torso_tilt_deg = -(2.0 + 0.7 * abs(stride))
        leg_span = float(max(1, y_foot_end - y_hip))

        leg_combined = body_surf.copy()
        if boots_surf is not None:
            leg_combined.blit(boots_surf, (0, 0))
        leg_shaded = _tint_surface(leg_combined, (206, 202, 214))

        y_ref = 82.0 * sc
        y_cleft_span = max(1.0, 34.0 * sc)
        # Draw receding/far leg first, leading/near leg in front so legs cross cleanly like a real stride!
        for dy_row in range(0, y_foot_end - y_hip, row_step):
            rh = min(row_step, (y_foot_end - y_hip) - dy_row)
            y = y_hip + dy_row
            t = dy_row / leg_span
            u_cleft = max(0.0, min(1.0, (y - y_ref) / y_cleft_span))
            cx = int(round(x_top + (x_bot - x_top) * u_cleft))
            cx = max(int(round(12 * sc)), min(w - int(round(12 * sc)), cx))
            # Below the trailing ankle (sole rows where only one boot extends lower), keep the entire boot sole on its owning leg
            if y >= int(round(114 * sc)):
                y_end_strip = min(h, y + rh)
                row_xs = [
                    xx for xx in range(max(0, int(round(36 * sc))), min(w, int(round(92 * sc))))
                    if any(leg_combined.get_at((xx, yy)).a > 30 for yy in range(y, y_end_strip))
                ]
                if row_xs:
                    # Check if there is an interior transparent gap (>= 3px) separating two boots on this strip
                    gap_x = None
                    for i in range(len(row_xs) - 1):
                        if row_xs[i + 1] - row_xs[i] >= max(3, int(round(2 * sc))):
                            gap_x = (row_xs[i] + row_xs[i + 1]) // 2
                            break
                    if gap_x is not None:
                        cx = gap_x
                    else:
                        # Only one boot extends this low: assign the entire sole cleanly to Left (A) or Right (B)
                        sole_mid = 0.5 * (row_xs[0] + row_xs[-1])
                        if sole_mid < w * 0.5:
                            cx = min(w - 1, row_xs[-1] + 2)
                        else:
                            cx = max(1, row_xs[0] - 2)
            knee_u = max(0.0, (t - 0.48) / 0.52)

            if base_dir == "se":
                if gender == "female":
                    # Sleek upright SE stance: natural narrow-track diagonal scissoring along down-right vector
                    dx_a = int(round(stride * 5.2 * sc * t - (lift_b * 1.8 * sc * (knee_u ** 1.3))))
                    dx_b = int(round(-stride * 5.2 * sc * t - (lift_a * 1.8 * sc * (knee_u ** 1.3))))
                    # Perspective diagonal depth: forward foot steps slightly lower (+y), trailing foot lifts & recedes (-y)
                    lift_ya = int(round(-lift_a * 3.6 * sc * t + lift_b * 1.4 * sc * t + stride * 1.4 * sc * t))
                    lift_yb = int(round(-lift_b * 3.6 * sc * t + lift_a * 1.4 * sc * t - stride * 1.4 * sc * t))
                else:
                    # Male SE pose starts in wide combat stride: swing strongly inward on pass, cap outward splay!
                    amp_a = (8.8 if stride > 0 else 1.8) * sc
                    amp_b = (1.8 if stride > 0 else 8.8) * sc
                    dx_a = int(round(stride * amp_a * t - (lift_b * 2.0 * sc * (knee_u ** 1.3))))
                    dx_b = int(round(-stride * amp_b * t - (lift_a * 2.0 * sc * (knee_u ** 1.3))))
                    lift_ya = int(round(-lift_a * 3.8 * sc * t + lift_b * 1.0 * sc * t))
                    lift_yb = int(round(-lift_b * 3.8 * sc * t + lift_a * 1.0 * sc * t))
            else:
                # NE (3/4 back-right, walking diagonally away up-right): tight horizontal swing + receding depth foreshortening
                dx_a = int(round(stride * 3.6 * sc * t))
                dx_b = int(round(-stride * 3.6 * sc * t))
                lift_ya = int(round(-lift_a * 4.4 * sc * t + lift_b * 1.3 * sc * t))
                lift_yb = int(round(-lift_b * 4.4 * sc * t + lift_a * 1.3 * sc * t))

            src_a = leg_shaded if lift_b > 0.22 else leg_combined
            src_b = leg_shaded if lift_a > 0.22 else leg_combined
            if lift_a >= lift_b:
                # Leg B trailing/planted, Leg A crossing in front or lifting
                out.blit(src_b, (cx + dx_b, y + lift_yb), pygame.Rect(cx, y, w - cx, rh))
                out.blit(src_a, (dx_a, y + lift_ya), pygame.Rect(0, y, cx, rh))
            else:
                out.blit(src_a, (dx_a, y + lift_ya), pygame.Rect(0, y, cx, rh))
                out.blit(src_b, (cx + dx_b, y + lift_yb), pygame.Rect(cx, y, w - cx, rh))

    else:
        # Front (S) and Back (N) views: unmistakable perspective stepping stride + hip/shoulder counter-roll!
        torso_dx = int(round(-stride * 2.1 * sc))
        # Subtle weight-shift counter-tilt across shoulders & head over the planted foot
        torso_tilt_deg = stride * 2.7
        cx = max(int(round(20 * sc)), min(w - int(round(20 * sc)), int(round((x_top + x_bot) * 0.5))))
        leg_h = y_foot_end - y_hip

        left_half = body_surf.subsurface(pygame.Rect(0, y_hip, cx, leg_h))
        right_half = body_surf.subsurface(pygame.Rect(cx, y_hip, w - cx, leg_h))

        # Stepping leg plants forward slightly wider/lower; lifted trailing leg bends knee, rises & darkens into depth!
        lh_src = _tint_surface(left_half, (198, 194, 208)) if lift_a > 0.22 else left_half
        lh_h = max(8, int(round(leg_h * (1.0 - lift_a * 0.22 + lift_b * 0.05))))
        lh_w = max(8, int(round(cx * (1.0 - lift_a * 0.06 + lift_b * 0.04))))
        lh_surf = pygame.transform.smoothscale(lh_src, (lh_w, lh_h))
        lh_dx = int(round((cx - lh_w) + lift_a * 1.4 * sc - lift_b * 0.6 * sc))
        lh_dy = int(round(-lift_a * 4.8 * sc + lift_b * 1.8 * sc))

        rh_src = _tint_surface(right_half, (198, 194, 208)) if lift_b > 0.22 else right_half
        rh_h = max(8, int(round(leg_h * (1.0 - lift_b * 0.22 + lift_a * 0.05))))
        rh_w = max(8, int(round((w - cx) * (1.0 - lift_b * 0.06 + lift_a * 0.04))))
        rh_surf = pygame.transform.smoothscale(rh_src, (rh_w, rh_h))
        rh_dx = int(round(-lift_b * 1.4 * sc + lift_a * 0.6 * sc))
        rh_dy = int(round(-lift_b * 4.8 * sc + lift_a * 1.8 * sc))

        # Draw receding/lifted leg behind planted leg for crisp 3D overlap
        if lift_a >= lift_b:
            out.blit(lh_surf, (lh_dx, y_hip + lh_dy))
            out.blit(rh_surf, (cx + rh_dx, y_hip + rh_dy))
        else:
            out.blit(rh_surf, (cx + rh_dx, y_hip + rh_dy))
            out.blit(lh_surf, (lh_dx, y_hip + lh_dy))

    # 3. Upper Body (head, shoulders, armored torso & waist overlap) pivots naturally with lean / counter-roll!
    upper_crop = body_surf.subsurface(pygame.Rect(0, 0, w, y_upper_end))
    if abs(torso_tilt_deg) > 0.35:
        piv_x = w * 0.5
        piv_y = float(y_hip)
        rot_upper, rot_pos = _rotate_around_pivot(
            upper_crop,
            torso_tilt_deg,
            (piv_x, piv_y),
            (piv_x + torso_dx, piv_y + torso_dy),
        )
        out.blit(rot_upper, rot_pos)
    else:
        out.blit(upper_crop, (torso_dx, torso_dy))
    return out, torso_dx, torso_dy, torso_tilt_deg


def _animate_v2_cloak(
    cloak_surf: pygame.Surface,
    base_dir: str,
    torso_dx: int,
    torso_dy: int,
    walk_frame: int,
    *,
    idle_breath: float = 0.0,
) -> pygame.Surface:
    """Animate an Elven Cloak with shoulders pinned to the hero while the lower hem billows or drifts naturally."""
    import math

    w, h = cloak_surf.get_size()
    sc = w / 128.0
    out = pygame.Surface((w, h), pygame.SRCALPHA)

    # Top collar & shoulder mantle stays 100% locked to (torso_dx, torso_dy) — ZERO shoulder detachment!
    y_pin = int(round(48 * sc))
    out.blit(cloak_surf, (torso_dx, torso_dy), pygame.Rect(0, 0, w, y_pin))

    y_end = min(h, int(round(118 * sc)))
    span = float(max(1, y_end - y_pin))
    row_step = max(2, int(round(2 * sc)))

    if walk_frame > 0:
        theta = 2.0 * math.pi * ((walk_frame - 1) % WALK_CYCLE_FRAMES) / float(WALK_CYCLE_FRAMES)
        stride = math.sin(theta)
    else:
        theta = idle_breath * math.pi * 2.0
        stride = 0.0

    for dy_row in range(0, y_end - y_pin, row_step):
        rh = min(row_step, (y_end - y_pin) - dy_row)
        y = y_pin + dy_row
        t = dy_row / span
        flex = (t ** 1.65) * sc
        if walk_frame <= 0:
            # Subtle alpine draft / dungeon air current ripple while standing still
            wave = (math.sin(theta - 1.4 * t) * 1.6) * flex
            lift = 0.0
        elif base_dir == "e":
            wave = -(1.8 + 3.2 * abs(stride) + 1.2 * math.sin(theta - 1.5 * t)) * flex
            lift = -(1.3 * abs(stride)) * (t ** 1.45) * sc
        elif base_dir in ("se", "ne"):
            wave = (-1.0 + stride * 2.6 + 1.0 * math.sin(theta - 1.8 * t)) * flex
            lift = -(0.6 * abs(stride)) * (t ** 1.5) * sc
        else:
            wave = (stride * 2.9 + 0.9 * math.sin(theta - 2.0 * t)) * flex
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
    idle_frame: int = 0,
    combat_pose: str = "",
    debug_sockets: bool = False,
    root: Path | None = None,
) -> pygame.Surface:
    """Composite a pre-rendered 3D grimdark hero sprite matching portrait, gear, 8-way facing, walk, idle & combat poses."""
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
    idf = int(idle_frame)
    if idf > 0 and wf == 0 and not combat_pose:
        idf = ((idf - 1) % IDLE_BREATH_FRAMES) + 1
    else:
        idf = 0

    # Primary v2 modular grimdark miniature pipeline (256x256 high-res hero canvases!)
    v2_folder = f"{gender}_v2"
    armor_key = _resolve_v2_armor(armor_id)
    v2_armor: pygame.Surface | None = None
    if base_dir != "se":
        v2_armor = _load_layer(base_root, f"{v2_folder}/dirs", f"{armor_key}_{base_dir}")
    if v2_armor is None:
        v2_armor = _load_layer(base_root, v2_folder, armor_key)
        base_dir = "se"

    if v2_armor is not None:
        w_can, h_can = v2_armor.get_size()
        sc = w_can / 128.0
        canvas = pygame.Surface((w_can, h_can), pygame.SRCALPHA)
        layout = _V2_GEAR_LAYOUT[gender][base_dir]
        wpn_key = _resolve_v2_weapon(weapon_id)
        is_2h_wpn = _is_two_handed_weapon_id(weapon_id)
        hero_rig, hero_hand_128, _, hero_fist_ang = _get_hero_rig_and_pose(gender, base_dir, wpn_key)

        def _fit_canvas(surf: pygame.Surface | None) -> pygame.Surface | None:
            if surf is None:
                return None
            if surf.get_size() != (w_can, h_can):
                return pygame.transform.smoothscale(surf, (w_can, h_can))
            return surf

        def _spx(val: float) -> int:
            return int(round(val * sc))

        c_back_dx, c_back_dy, cloak_over_body = layout["cloak_back"]
        c_front_dx, c_front_dy, show_cloak_front = layout["cloak_front"]
        w_dx, w_dy, w_flip, w_behind = layout["wpn"]
        if hero_rig is not None:
            w_flip = bool(hero_rig["flip_x"])
            w_behind = bool(hero_rig["behind"])
        s_dx, s_dy, s_flip, s_behind = layout["shd"]
        b_dx, b_dy, show_boots = layout["boots"]

        # Scale all 128px-reference gear anchor offsets cleanly into native canvas pixels
        c_back_dx, c_back_dy = _spx(c_back_dx), _spx(c_back_dy)
        c_front_dx, c_front_dy = _spx(c_front_dx), _spx(c_front_dy)
        w_dx, w_dy = _spx(w_dx), _spx(w_dy)
        s_dx, s_dy = _spx(s_dx), _spx(s_dy)
        b_dx, b_dy = _spx(b_dx), _spx(b_dy)

        boots_surf: pygame.Surface | None = None
        if show_boots:
            boots_key = _resolve_v2_boots(boots_id)
            if boots_key:
                boots_surf = _fit_canvas(_load_layer(base_root, v2_folder, boots_key))

        # Compute articulated walk body, planted idle breathing, or combat pose offsets (all in canvas px!)
        torso_dx = 0
        torso_dy = 0
        torso_tilt_deg = 0.0
        wpn_anim_dx = wpn_anim_dy = 0
        shd_anim_dx = shd_anim_dy = 0
        wpn_angle = 0.0
        shd_angle = 0.0
        shd_scale = 1.0
        idle_breath = 0.0
        hit_tint = False
        cast_aura = False
        body_to_draw = v2_armor
        boots_baked = False

        if wf > 0:
            body_to_draw, torso_dx, torso_dy, torso_tilt_deg = _animate_v2_body(
                v2_armor, boots_surf, base_dir, gender, wf
            )
            boots_baked = (base_dir in ("se", "ne"))
            theta = 2.0 * math.pi * (wf - 1) / float(WALK_CYCLE_FRAMES)
            stride = math.sin(theta)
            if hero_rig is not None:
                # Keep closed-fist + weapon grip locked to the hero's moving torso/arm with subtle combat sway
                if base_dir in ("s", "n"):
                    wpn_anim_dx = torso_dx
                    wpn_anim_dy = torso_dy - _spx(stride * 0.9)
                    wpn_angle = -stride * 5.5 + torso_tilt_deg * 0.6
                    shd_anim_dx = torso_dx
                    shd_anim_dy = torso_dy + _spx(stride * 1.1)
                    shd_angle = stride * 3.5 + torso_tilt_deg * 0.45
                elif base_dir == "e":
                    wpn_anim_dx = torso_dx - _spx(stride * 1.0)
                    wpn_anim_dy = torso_dy + _spx(stride * 0.7)
                    wpn_angle = -stride * 7.5 + torso_tilt_deg * 0.55
                    shd_anim_dx = torso_dx + _spx(stride * 1.2)
                    shd_anim_dy = torso_dy - _spx(stride * 0.8)
                    shd_angle = stride * 4.0 + torso_tilt_deg * 0.4
                else:
                    wpn_anim_dx = torso_dx - _spx(stride * 0.8)
                    wpn_anim_dy = torso_dy + _spx(stride * 0.6)
                    wpn_angle = -stride * 6.5 + torso_tilt_deg * 0.5
                    shd_anim_dx = torso_dx + _spx(stride * 1.1)
                    shd_anim_dy = torso_dy - _spx(stride * 0.8)
                    shd_angle = stride * 3.8 + torso_tilt_deg * 0.4
            elif base_dir in ("s", "n"):
                wpn_anim_dx = torso_dx
                wpn_anim_dy = torso_dy - _spx(stride * 2.1)
                wpn_angle = -stride * 8.0 + torso_tilt_deg * 0.6
                shd_anim_dx = torso_dx
                shd_anim_dy = torso_dy + _spx(stride * 1.7)
                shd_angle = stride * 4.2 + torso_tilt_deg * 0.45
            elif base_dir == "e":
                wpn_anim_dx = torso_dx - _spx(stride * 3.8)
                wpn_anim_dy = torso_dy + _spx(stride * 1.6)
                wpn_angle = -stride * 13.5 + torso_tilt_deg * 0.55
                shd_anim_dx = torso_dx + _spx(stride * 2.2)
                shd_anim_dy = torso_dy - _spx(stride * 1.4)
                shd_angle = stride * 5.0 + torso_tilt_deg * 0.4
            else:
                wpn_anim_dx = torso_dx - _spx(stride * 3.0)
                wpn_anim_dy = torso_dy + _spx(stride * 1.5)
                wpn_angle = -stride * 10.5 + torso_tilt_deg * 0.5
                shd_anim_dx = torso_dx + _spx(stride * 2.0)
                shd_anim_dy = torso_dy - _spx(stride * 1.3)
                shd_angle = stride * 4.5 + torso_tilt_deg * 0.4
        elif idf > 0:
            # Subtle planted chest-breathing: sync weapon & shield EXACTLY to each hand's vertical displacement
            # inside `_animate_v2_idle`'s linear [0..y_overlap] stretch so hilt & shield never slide out of the fist!
            body_to_draw, torso_dx, torso_dy, idle_breath = _animate_v2_idle(v2_armor, boots_surf, idf)
            boots_baked = (boots_surf is not None)
            y_ov_idle = 87.0 * sc
            if hero_rig is not None:
                wpn_hand_y = float(hero_hand_128[1]) * sc
            else:
                wpn_hand_y = (73.0 if gender == "female" else 70.0) * sc + float(w_dy)
            shd_hand_y = (63.0 if gender == "female" else 49.0) * sc + float(s_dy)
            wpn_breath_frac = max(0.0, min(1.0, (y_ov_idle - wpn_hand_y) / y_ov_idle))
            shd_breath_frac = max(0.0, min(1.0, (y_ov_idle - shd_hand_y) / y_ov_idle))
            wpn_anim_dx = torso_dx
            wpn_anim_dy = int(round(torso_dy * wpn_breath_frac))
            wpn_angle = 0.0
            shd_anim_dx = torso_dx
            shd_anim_dy = int(round(torso_dy * shd_breath_frac))
            shd_angle = 0.0
        elif combat_pose:
            # Directional sign: flipped weapons point right (SE/E/NE/N), unflipped point left (S)
            fwd = 1 if w_flip else -1
            if combat_pose == "slash_windup":
                torso_dx = _spx(-2 * fwd)
                torso_dy = _spx(-1)
                wpn_angle = 32.0 * fwd
                wpn_anim_dx = _spx(-4 * fwd)
                wpn_anim_dy = _spx(-5)
                shd_anim_dx = _spx(-2 * fwd)
            elif combat_pose == "slash_strike":
                torso_dx = _spx(3 * fwd)
                torso_dy = _spx(1)
                wpn_angle = -54.0 * fwd
                wpn_anim_dx = _spx(9 * fwd)
                wpn_anim_dy = _spx(5)
                shd_anim_dx = _spx(-2 * fwd)
            elif combat_pose == "chop_windup":
                torso_dx = _spx(-2 * fwd)
                torso_dy = _spx(-2)
                wpn_angle = 58.0 * fwd
                wpn_anim_dx = _spx(-3 * fwd)
                wpn_anim_dy = _spx(-11)
                shd_anim_dx = _spx(-2 * fwd)
            elif combat_pose == "chop_strike":
                torso_dx = _spx(3 * fwd)
                torso_dy = _spx(2)
                wpn_angle = -66.0 * fwd
                wpn_anim_dx = _spx(9 * fwd)
                wpn_anim_dy = _spx(8)
                shd_anim_dx = _spx(-2 * fwd)
            elif combat_pose == "jab_strike":
                torso_dx = _spx(4 * fwd)
                torso_dy = _spx(1)
                wpn_anim_dx = _spx(8 * fwd)
            elif combat_pose == "cast_channel":
                torso_dy = _spx(-2)
                wpn_angle = 18.0 * fwd
                wpn_anim_dy = _spx(-4)
                shd_anim_dy = _spx(-3)
                cast_aura = True
            elif combat_pose == "shield_block":
                torso_dx = _spx(-1 * fwd)
                torso_dy = _spx(1)
                shd_anim_dx = _spx(4 * (-1 if s_flip else 1))
                shd_anim_dy = _spx(-5)
                shd_scale = 1.12
                wpn_angle = 14.0 * fwd
            elif combat_pose == "hit_recoil":
                torso_dx = _spx(-3 * fwd)
                torso_dy = _spx(-1)
                wpn_angle = 12.0 * fwd
                hit_tint = True
            elif combat_pose == "victory_salute":
                # Grounded martial salute: boots planted firmly on stone, weapon raised steadily skyward!
                torso_dx = 0
                torso_dy = _spx(-1)
                wpn_angle = 48.0 * fwd
                wpn_anim_dx = _spx(1 * fwd)
                wpn_anim_dy = _spx(-14)
                shd_anim_dy = _spx(-2)

        c_back: pygame.Surface | None = None
        if is_elven_cloak:
            c_back = _load_layer(base_root, v2_folder, f"cloak_elven_{base_dir}")
            if c_back is None:
                c_back = _load_layer(base_root, v2_folder, "cloak_elven_back")
            c_back = _fit_canvas(c_back)
            if c_back is not None and (wf > 0 or idf > 0):
                c_back = _animate_v2_cloak(c_back, base_dir, torso_dx, torso_dy, wf, idle_breath=idle_breath)
        c_front = (
            _fit_canvas(_load_layer(base_root, v2_folder, "cloak_elven"))
            if (is_elven_cloak and show_cloak_front)
            else None
        )

        raw_w_surf = _load_layer(base_root, v2_folder, wpn_key) if wpn_key else None
        w_surf = raw_w_surf if (gender == "female" and hero_rig is not None) else _fit_canvas(raw_w_surf)

        hero_hand_dest: tuple[float, float] | None = None
        hero_world_grip: tuple[float, float] | None = None
        gx_raw, gy_raw = ((44.4 * sc, 72.0 * sc) if gender == "female" else (48.0 * sc, 70.0 * sc))
        w_pos = (w_dx + wpn_anim_dx, w_dy + wpn_anim_dy)

        if hero_rig is not None and wpn_key is not None:
            hx_128, hy_128 = hero_hand_128
            hero_hand_dest = (float(hx_128) * sc + float(wpn_anim_dx), float(hy_128) * sc + float(wpn_anim_dy))
            if w_surf is not None:
                w_surf, w_pos, hero_world_grip = _transform_hero_v2_weapon(
                    w_surf,
                    wpn_key,
                    gender=gender,
                    w_can=w_can,
                    sc=sc,
                    base_dir=base_dir,
                    is_2h_wpn=is_2h_wpn,
                    hand_dest=hero_hand_dest,
                    extra_angle_deg=wpn_angle,
                )
        else:
            if w_surf is not None and w_flip:
                w_surf = pygame.transform.flip(w_surf, True, False)
            grip_x = (float(w_can) - gx_raw) if w_flip else gx_raw
            grip_y = gy_raw
            if w_surf is not None and is_2h_wpn:
                ww, wh = w_surf.get_size()
                scale_2h = 1.16
                nww, nwh = int(round(ww * scale_2h)), int(round(wh * scale_2h))
                w_surf = pygame.transform.smoothscale(w_surf, (nww, nwh))
                grip_x *= scale_2h
                grip_y *= scale_2h
                w_pos = (
                    int(round(w_pos[0] + (float(w_can) - gx_raw if w_flip else gx_raw) - grip_x)),
                    int(round(w_pos[1] + gy_raw - grip_y)),
                )
            if w_surf is not None and abs(wpn_angle) > 0.45:
                target_gx = (float(w_can) - gx_raw) if w_flip else gx_raw
                w_surf, w_pos = _rotate_around_pivot(
                    w_surf,
                    wpn_angle,
                    (grip_x, grip_y),
                    (target_gx + w_dx + wpn_anim_dx, gy_raw + w_dy + wpn_anim_dy),
                )

        # Two-handed weapons automatically sling the off-hand shield onto the hero's back (hidden in hand!)
        shd_key = None if is_2h_wpn else _resolve_v2_shield(shield_id)
        s_surf = _fit_canvas(_load_layer(base_root, v2_folder, shd_key)) if shd_key else None
        if s_surf is not None and s_flip:
            s_surf = pygame.transform.flip(s_surf, True, False)
        extra_shd_dy = _spx(7) if (gender == "female" and base_dir == "se" and shd_key == "shd_buckler") else 0
        s_pos = (s_dx + shd_anim_dx, s_dy + shd_anim_dy + extra_shd_dy)
        if s_surf is not None and shd_scale != 1.0:
            sw, sh = s_surf.get_size()
            nsw, nsh = int(round(sw * shd_scale)), int(round(sh * shd_scale))
            s_surf = pygame.transform.smoothscale(s_surf, (nsw, nsh))
            s_pos = (s_pos[0] - (nsw - sw) // 2, s_pos[1] - (nsh - sh) // 2)
        if s_surf is not None and abs(shd_angle) > 0.45:
            sb = s_surf.get_bounding_rect()
            if sb.width > 0 and sb.height > 0:
                spiv = (float(sb.centerx), float(sb.centery))
                s_surf, s_pos = _rotate_around_pivot(
                    s_surf,
                    shd_angle,
                    spiv,
                    (s_pos[0] + spiv[0], s_pos[1] + spiv[1]),
                )

        body_draw_pos = (torso_dx, torso_dy) if (combat_pose and wf == 0) else (0, 0)
        if hero_rig is not None and w_surf is not None:
            if base_dir == "s":
                # Replace/trim the relaxed hanging right fingers in Front (S) so the closed fist cleanly grips the handle
                body_to_draw = _erase_front_hanging_fingers(
                    body_to_draw,
                    sc,
                    gender=gender,
                    hand_dx=wpn_anim_dx - body_draw_pos[0],
                    hand_dy=wpn_anim_dy - body_draw_pos[1],
                )
            if gender == "female" and base_dir in ("s", "se", "e"):
                # Match exposed pale right wrist/hand pixels beneath Female gauntlets/gloves to armor tier steel/leather
                body_to_draw = _tint_female_gloved_right_hand(
                    body_to_draw,
                    armor_key,
                    base_dir,
                    sc,
                    hand_dx=wpn_anim_dx - body_draw_pos[0],
                    hand_dy=wpn_anim_dy - body_draw_pos[1],
                )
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

        # 2. Hero armored body (exact 8-direction turnaround sprite, articulated when walking or breathing!)
        canvas.blit(body_to_draw, body_draw_pos)

        # 3. Boots overlay (aligned for SE; already baked into animated legs during SE walk & idle breathing)
        if boots_surf is not None and not boots_baked:
            canvas.blit(boots_surf, (b_dx + body_draw_pos[0], b_dy + body_draw_pos[1]))

        # 4. Elven cloak over shoulders/back (3D hooded mantle & pleats pinned cleanly to shoulders!)
        if c_back is not None and cloak_over_body:
            cb_ox, cb_oy = body_draw_pos if (combat_pose and wf == 0) else (0, 0)
            canvas.blit(c_back, (c_back_dx + cb_ox, c_back_dy + cb_oy))
        if c_front is not None:
            canvas.blit(c_front, (c_front_dx + torso_dx, c_front_dy + torso_dy))

        # 5. Foreground weapon & shield (+ 3-layer closed-fist grip overlay for S/SE/E!)
        wpn_over_shd = bool(hero_rig is not None and hero_rig.get("weapon_over_shield"))
        if s_surf is not None and not s_behind and wpn_over_shd:
            canvas.blit(s_surf, s_pos)
        if w_surf is not None and not w_behind:
            canvas.blit(w_surf, w_pos)
            if hero_rig is not None and hero_hand_dest is not None:
                if bool(hero_rig["closed_fist"]):
                    fist_ov = _get_hero_closed_fist_overlay(
                        armor_key,
                        base_dir,
                        sc,
                        gender=gender,
                        fist_angle_deg=hero_fist_ang + wpn_angle,
                    )
                    fx = int(round(hero_hand_dest[0])) - fist_ov.get_width() // 2
                    fy = int(round(hero_hand_dest[1])) - fist_ov.get_height() // 2
                    canvas.blit(fist_ov, (fx, fy))
            elif wf == 0 and not combat_pose:
                # Female hero untouched: preserve existing hand patch behavior
                hand_cx = int(round(((float(w_can) - gx_raw) if w_flip else gx_raw) + w_dx + wpn_anim_dx))
                hand_cy = int(round(gy_raw + w_dy + wpn_anim_dy))
                rad = max(2, int(round(2.7 * sc)))
                x0 = max(0, hand_cx - rad)
                y0 = max(0, hand_cy - rad)
                x1 = min(w_can, hand_cx + rad + 1)
                y1 = min(h_can, hand_cy + rad + 1)
                pw, ph = x1 - x0, y1 - y0
                if pw > 0 and ph > 0:
                    patch = pygame.Surface((pw, ph), pygame.SRCALPHA)
                    patch.blit(body_to_draw, (0, 0), pygame.Rect(x0 - body_draw_pos[0], y0 - body_draw_pos[1], pw, ph))
                    mask = pygame.Surface((pw, ph), pygame.SRCALPHA)
                    pygame.draw.ellipse(mask, (255, 255, 255, 255), pygame.Rect(0, 0, pw, ph))
                    patch.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
                    canvas.blit(patch, (x0, y0))
        if s_surf is not None and not s_behind and not wpn_over_shd:
            canvas.blit(s_surf, s_pos)

        # Subtle arcane casting glow halo around shoulders when channeling a Quantum Spell
        if cast_aura:
            aura_sz = max(32, _spx(64))
            ac = aura_sz // 2
            aura = pygame.Surface((aura_sz, aura_sz), pygame.SRCALPHA)
            pygame.draw.circle(aura, (165, 120, 255, 58), (ac, ac), max(4, _spx(28)))
            pygame.draw.circle(aura, (220, 200, 255, 92), (ac, ac), max(3, _spx(18)), max(1, _spx(2)))
            canvas.blit(aura, (_spx(32) + torso_dx, _spx(28) + torso_dy))

        # Optional diagnostic socket overlay (3px cyan crosshair at hand socket + 3px magenta dot at transformed grip)
        if debug_sockets and hero_hand_dest is not None:
            hx_i, hy_i = int(round(hero_hand_dest[0])), int(round(hero_hand_dest[1]))
            arm_len = max(3, int(round(3.0 * (sc / 2.0))))
            pygame.draw.line(canvas, (0, 255, 255, 255), (hx_i - arm_len, hy_i), (hx_i + arm_len, hy_i), 1)
            pygame.draw.line(canvas, (0, 255, 255, 255), (hx_i, hy_i - arm_len), (hx_i, hy_i + arm_len), 1)
            if hero_world_grip is not None:
                gx_i, gy_i = int(round(hero_world_grip[0])), int(round(hero_world_grip[1]))
                pygame.draw.rect(canvas, (255, 0, 255, 255), pygame.Rect(gx_i - 1, gy_i - 1, 3, 3))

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
