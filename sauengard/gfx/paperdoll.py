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


def _resolve_v2_weapon(weapon_id: str) -> str | None:
    wl = (weapon_id or "ShortSword").lower()
    if "bare" in wl or "fist" in wl or wl in ("", "none"):
        return None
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
    if "battleaxe" in wl:
        return "wpn_battle_axe"
    if "axe" in wl:
        return "wpn_short_axe"
    if "greatsword" in wl:
        return "wpn_greatsword"
    if "broadsword" in wl:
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
            "cloak_back": (14, 0, False),
            "cloak_front": (5, 0, True),
            "boots": (0, 0, False),
        },
        "e": {
            "wpn": (-11, 3, True, False),
            "shd": (-4, 12, False, True),
            "cloak_back": (-8, 0, False),
            "cloak_front": (2, 0, True),
            "boots": (0, 0, False),
        },
        "ne": {
            "wpn": (1, 2, True, False),
            "shd": (3, 12, True, True),
            "cloak_back": (11, 2, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "n": {
            "wpn": (4, 2, True, True),
            "shd": (1, 12, True, True),
            "cloak_back": (14, 2, True),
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
            "cloak_back": (11, 0, False),
            "cloak_front": (3, 0, True),
            "boots": (0, 0, False),
        },
        "e": {
            "wpn": (-13, 0, True, False),
            "shd": (-3, 1, False, True),
            "cloak_back": (-8, 0, False),
            "cloak_front": (0, 0, True),
            "boots": (0, 0, False),
        },
        "ne": {
            "wpn": (-2, 0, True, False),
            "shd": (3, 1, True, True),
            "cloak_back": (9, 1, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
        "n": {
            "wpn": (0, 0, True, True),
            "shd": (0, 1, True, True),
            "cloak_back": (11, 1, True),
            "cloak_front": (0, 0, False),
            "boots": (0, 0, False),
        },
    },
}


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
    root: Path | None = None,
) -> pygame.Surface:
    """Composite a pre-rendered 3D grimdark hero sprite matching portrait, gear, & 8-way facing."""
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

        c_back = _load_layer(base_root, v2_folder, "cloak_elven_back") if is_elven_cloak else None
        c_front = _load_layer(base_root, v2_folder, "cloak_elven") if (is_elven_cloak and show_cloak_front) else None

        wpn_key = _resolve_v2_weapon(weapon_id)
        w_surf = _load_layer(base_root, v2_folder, wpn_key) if wpn_key else None
        if w_surf is not None and w_flip:
            w_surf = pygame.transform.flip(w_surf, True, False)

        shd_key = _resolve_v2_shield(shield_id)
        s_surf = _load_layer(base_root, v2_folder, shd_key) if shd_key else None
        if s_surf is not None and s_flip:
            s_surf = pygame.transform.flip(s_surf, True, False)

        # 1. Behind-body layers (cloak drape when facing front/side, far-side shield/weapon)
        if c_back is not None and not cloak_over_body:
            canvas.blit(c_back, (c_back_dx, c_back_dy))
        if s_surf is not None and s_behind:
            canvas.blit(s_surf, (s_dx, s_dy))
        if w_surf is not None and w_behind:
            canvas.blit(w_surf, (w_dx, w_dy))

        # 2. Hero armored body (exact 8-direction turnaround sprite)
        canvas.blit(v2_armor, (0, 0))

        # 3. Boots overlay (aligned for SE; rear/side views display armored/leather boots natively)
        if show_boots:
            boots_key = _resolve_v2_boots(boots_id)
            if boots_key:
                b_surf = _load_layer(base_root, v2_folder, boots_key)
                if b_surf is not None:
                    canvas.blit(b_surf, (b_dx, b_dy))

        # 4. Elven cloak over shoulders/back (drapes visibly across back on N / NE / NW!)
        if c_back is not None and cloak_over_body:
            canvas.blit(c_back, (c_back_dx, c_back_dy))
        if c_front is not None:
            canvas.blit(c_front, (c_front_dx, c_front_dy))

        # 5. Foreground weapon & shield
        if w_surf is not None and not w_behind:
            canvas.blit(w_surf, (w_dx, w_dy))
        if s_surf is not None and not s_behind:
            canvas.blit(s_surf, (s_dx, s_dy))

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
