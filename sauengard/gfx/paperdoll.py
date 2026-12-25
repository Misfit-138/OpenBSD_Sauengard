"""Pre-Rendered 3D Diablo-1 Paper-Doll Compositor for Sauengard (Clint Bellanger Flare RPG, CC-BY-SA 3.0).

Composites pixel-aligned 160x160 pre-rendered 3D dark-fantasy hero layers from
`assets/sprites/hero/{male,female}/*.png` in exact Flare SE (`direction=5`) draw order:
    feet -> legs -> hands -> main (weapon) -> chest -> head -> off (shield)

Reflects BOTH:
1. The player's chosen grimdark Hero Portrait & customization (Warrior M / Valkyrie F,
   Headgear/Hair style, Hair Tone, Tunic/Cloak Accent).
2. Every equipped piece of gear live on the dungeon map:
   - All 6 Armors: Padded Armor (starting default), Leather, Studded Leather, Scale Mail,
     Half Plate, Full Plate.
   - All 11 Weapons: Short Sword, Broad Sword, Great Sword, Elvish Great Sword, Weird Sword,
     Quantum Sword, Short Axe, Battle Axe, Great Axe, Elvish Great Axe, Quantum Axe.
   - All 4 Shields: None, Buckler, Kite Shield, Quantum Tower Shield.
   - All 3 Boots: Leather Boots, Elven Boots, Ancestral Footsteps.
   - All 2 Cloaks: Canvas Cloak, Elven Cloak.

Pure Python 3 + pygame-ce + pathlib (zero Pillow runtime dependency — 100% portable across
Windows, Linux, OpenBSD, Steam Deck, and future Web/PWA builds).
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping

import pygame

# ---------------------------------------------------------------------------
# Grimdark Hero Portraits & Customization Choices (Matches Tor'Bron & Magnus)
# ---------------------------------------------------------------------------

# portrait_id -> (display_label, build, default_hair_style, default_hair_color, manifest_portrait_key)
HERO_PORTRAITS: dict[str, tuple[str, str, str, str, str]] = {
    "warrior_grim": ("Scarred Warrior", "warrior", "short", "raven", "portrait.hero_warrior_grim"),
    "warrior_veteran": ("Bald Veteran", "warrior", "shaved", "iron", "portrait.hero_warrior_veteran"),
    "warrior_hooded": ("Hooded Rogue", "warrior", "hooded", "raven", "portrait.hero_warrior_hooded"),
    "valkyrie_raven": ("Raven Valkyrie", "valkyrie", "long", "raven", "portrait.hero_valkyrie_raven"),
    "valkyrie_auburn": ("Auburn Valkyrie", "valkyrie", "long", "blood", "portrait.hero_valkyrie_auburn"),
    "valkyrie_blonde": ("Shieldmaiden", "valkyrie", "long", "blonde", "portrait.hero_valkyrie_blonde"),
}

APPEARANCE_OPTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "portrait": tuple((pid, meta[0]) for pid, meta in HERO_PORTRAITS.items()),
    "build": (
        ("warrior", "Warrior (M)"),
        ("valkyrie", "Valkyrie (F)"),
    ),
    "hair_style": (
        ("short", "Bare"),
        ("long", "Long"),
        ("shaved", "Shaved"),
        ("hooded", "Hooded"),
        ("helm", "Iron Helm"),
    ),
    "hair_color": (
        ("raven", "Raven"),
        ("blood", "Auburn"),
        ("blonde", "Blonde"),
        ("iron", "Iron"),
        ("bone", "Bone"),
    ),
    "cloak_color": (
        ("crimson", "Crimson"),
        ("charcoal", "Iron"),
        ("forest", "Forest"),
        ("violet", "Arcane"),
        ("ochre", "Bronze"),
    ),
}

# Subtle grimdark multiplicative tints (keeps realistic 3D shading intact — never neon/cartoon)
_HAIR_TINTS: dict[str, tuple[int, int, int]] = {
    "raven": (205, 202, 212),
    "blood": (245, 188, 172),
    "blonde": (255, 240, 198),
    "iron": (215, 220, 228),
    "bone": (248, 244, 236),
}

_CLOTH_TINTS: dict[str, tuple[int, int, int]] = {
    "crimson": (232, 165, 168),
    "charcoal": (176, 178, 188),
    "forest": (172, 212, 182),
    "violet": (202, 176, 232),
    "ochre": (236, 206, 162),
}

# Default repository root inferred from this module path (overridable via `root=` argument)
_DEFAULT_ROOT = Path(__file__).resolve().parents[2]
_LAYER_CACHE: dict[tuple[str, str, str], pygame.Surface | None] = {}


def portrait_key_for_appearance(appearance: Mapping[str, str]) -> str:
    """Resolve the manifest portrait key for the hero's chosen appearance."""
    pid = appearance.get("portrait", "")
    if pid in HERO_PORTRAITS:
        return HERO_PORTRAITS[pid][4]
    # Backwards-compatible fallback for older saves without an explicit `portrait` key
    if appearance.get("build") == "valkyrie":
        hc = appearance.get("hair_color", "raven")
        if hc == "blood":
            return HERO_PORTRAITS["valkyrie_auburn"][4]
        if hc in ("blonde", "bone"):
            return HERO_PORTRAITS["valkyrie_blonde"][4]
        return HERO_PORTRAITS["valkyrie_raven"][4]
    if appearance.get("hair_style") == "hooded":
        return HERO_PORTRAITS["warrior_hooded"][4]
    if appearance.get("hair_style") == "shaved":
        return HERO_PORTRAITS["warrior_veteran"][4]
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
    """Apply a crisp subtle magical aura behind an arcane weapon/shield layer (Elvish/Weird/Quantum)."""
    # Build a soft colored silhouette halo from the item's own alpha mask (1-2px dilated)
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
        return ("plate_cuirass", "chain_greaves", "leather_gloves", (222, 224, 232))
    if "scale" in al:
        return ("chain_cuirass", "chain_greaves", "chain_gloves", None)
    if "studded" in al:
        # Darkened iron-studded boiled leather + chain-reinforced gloves
        return ("leather_chest", "leather_pants", "chain_gloves", (188, 174, 168))
    if "leather" in al:
        return ("leather_chest", "leather_pants", "leather_gloves", None)
    # Default starting Padded Armor: quilted tunic & breeches accented by chosen cloak/trim tone
    tint = (176, 214, 186) if is_elven_cloak else _CLOTH_TINTS.get(cloak_color, (218, 206, 198))
    return ("cloth_shirt", "cloth_pants", "cloth_gloves", tint)


def _resolve_boots_layer(boots_id: str) -> tuple[str, tuple[int, int, int] | None]:
    """Map Sauengard's 3 boot tiers onto Flare 3D feet layers."""
    bl = boots_id.lower()
    if "ancestral" in bl:
        return ("plate_boots", (250, 224, 164))
    if "elven" in bl:
        return ("mage_boots_alt2", (175, 230, 192))
    return ("leather_boots", None)


def _resolve_weapon_layer(
    weapon_id: str,
) -> tuple[str, tuple[int, int, int] | None, tuple[int, int, int] | None]:
    """Map Sauengard's 11 weapons onto Flare 3D (layer, tint_rgb, arcane_glow_rgb)."""
    wl = weapon_id.lower()
    if "quantum" in wl and "axe" in wl:
        return ("infantry_axe", (210, 195, 255), (155, 92, 255))
    if "quantum" in wl:
        return ("zweihander", (208, 218, 255), (145, 115, 255))
    if "weird" in wl:
        return ("greatsword", (214, 178, 255), (172, 72, 240))
    if "elvish" in wl and "axe" in wl:
        return ("infantry_axe", (210, 242, 242), (105, 220, 215))
    if "elvish" in wl:
        return ("zweihander", (215, 244, 245), (110, 225, 220))
    if "greataxe" in wl:
        return ("infantry_axe", None, None)
    if "battleaxe" in wl:
        return ("battle_axe", None, None)
    if "axe" in wl:
        return ("hand_axe", None, None)
    if "greatsword" in wl:
        return ("greatsword", None, None)
    if "broadsword" in wl:
        return ("longsword", None, None)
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
    hair_style: str,
    hair_color: str,
    cloak_color: str,
    armor_id: str,
    is_elven_cloak: bool,
) -> tuple[str, tuple[int, int, int] | None]:
    """Choose the authentic Flare 3D head/hood/helm layer."""
    al = armor_id.lower()
    if is_elven_cloak:
        return ("mage_hood_alt2", (170, 222, 186))
    if hair_style == "hooded":
        return ("leather_hood", _CLOTH_TINTS.get(cloak_color))
    if hair_style == "helm" or "fullplate" in al:
        if "scale" in al:
            return ("chain_coif", None)
        return ("plate_helm", None)
    if gender == "female":
        return ("head_long", _HAIR_TINTS.get(hair_color))
    if hair_style == "shaved":
        return ("head_bald", None)
    return ("head_short", _HAIR_TINTS.get(hair_color))


def render_player_paperdoll(
    appearance: Mapping[str, str],
    *,
    armor_id: str = "PaddedArmor",
    weapon_id: str = "ShortSword",
    shield_id: str = "NoShield",
    boots_id: str = "LeatherBoots",
    cloak_id: str = "CanvasCloak",
    size: int = 56,
    root: Path | None = None,
) -> pygame.Surface:
    """Composite a pre-rendered 3D Diablo-1 hero sprite matching appearance + equipped gear."""
    base_root = root or _DEFAULT_ROOT
    build = appearance.get("build", "warrior")
    gender = "female" if build == "valkyrie" else "male"
    hair_style = appearance.get("hair_style", "long" if gender == "female" else "short")
    hair_color = appearance.get("hair_color", "raven")
    cloak_color = appearance.get("cloak_color", "crimson")
    is_elven_cloak = "elven" in (cloak_id or "").lower()

    # All Flare layers share exact 160x160 pixel alignment (feet anchored at (80, 152))
    canvas = pygame.Surface((160, 160), pygame.SRCALPHA)

    # Soft grounded contact shadow beneath the hero's boots
    pygame.draw.ellipse(canvas, (0, 0, 0, 130), (50, 138, 60, 18))
    pygame.draw.ellipse(canvas, (0, 0, 0, 90), (58, 141, 44, 12))

    # Resolve each Flare equipment slot
    feet_name, feet_tint = _resolve_boots_layer(boots_id)
    chest_name, legs_name, hands_name, armor_tint = _resolve_armor_layers(armor_id, cloak_color, is_elven_cloak)
    wpn_name, wpn_tint, wpn_glow = _resolve_weapon_layer(weapon_id)
    head_name, head_tint = _resolve_head_layer(gender, hair_style, hair_color, cloak_color, armor_id, is_elven_cloak)
    shd_name, shd_tint, shd_glow = _resolve_shield_layer(shield_id)

    # Exact Flare SE (`direction=5`) composite order: feet -> legs -> hands -> main -> chest -> head -> off
    ordered_slots: list[tuple[str | None, tuple[int, int, int] | None, tuple[int, int, int] | None]] = [
        (feet_name, feet_tint, None),
        (legs_name, armor_tint, None),
        (hands_name, armor_tint, None),
        (wpn_name, wpn_tint, wpn_glow),
        (chest_name, armor_tint, None),
        (head_name, head_tint, None),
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

    # Tight canonical framing around the standing 3D hero (clean headroom for Plate helms & greatswords)
    framed = pygame.Surface((136, 136), pygame.SRCALPHA)
    framed.blit(canvas, (0, 0), pygame.Rect(12, 18, 136, 136))
    return pygame.transform.smoothscale(framed, (size, size))
