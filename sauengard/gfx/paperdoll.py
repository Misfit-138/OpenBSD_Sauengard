"""Grimdark Paper-Doll Sprite Compositor for Sauengard (Wave 2).

Renders high-craft 4x-supersampled (224x224 -> target size) dark-fantasy hero tokens
that reflect BOTH:
1. The player's customized appearance (Build, Skin Tone, Hair Style, Hair Color, Cloak Trim).
2. Every equipped piece of gear live on the dungeon map:
   - All 6 Armors: Padded Armor (starting default), Leather, Studded Leather, Scale Mail,
     Half Plate, Full Plate.
   - All 11 Weapons: Short Sword, Broad Sword, Great Sword, Elvish Great Sword, Weird Sword,
     Quantum Sword, Short Axe, Battle Axe, Great Axe, Elvish Great Axe, Quantum Axe.
   - All 4 Shields: None, Buckler, Kite Shield, Quantum Tower Shield.
   - All 3 Boots: Leather Boots, Elven Boots, Ancestral Footsteps.
   - All 2 Cloaks: Canvas Cloak, Elven Cloak.

Pure pygame-ce implementation (zero extra runtime dependencies — 100% portable across
Windows, Linux, OpenBSD, Steam Deck, and future Web/PWA builds).
"""

from __future__ import annotations

import math
from typing import Mapping

import pygame

# ---------------------------------------------------------------------------
# Customization Palettes & Choices (Ordered for Character Creation UI)
# ---------------------------------------------------------------------------

APPEARANCE_OPTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "build": (
        ("warrior", "Warrior (M)"),
        ("valkyrie", "Valkyrie (F)"),
    ),
    "skin": (
        ("pale", "Pale"),
        ("fair", "Fair"),
        ("bronze", "Bronze"),
        ("umber", "Umber"),
        ("ash", "Ash"),
    ),
    "hair_style": (
        ("long", "Long"),
        ("short", "Short"),
        ("braided", "Braided"),
        ("shaved", "Shaved"),
        ("hooded", "Hooded"),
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
        ("charcoal", "Charcoal"),
        ("forest", "Forest"),
        ("violet", "Violet"),
        ("ochre", "Ochre"),
    ),
}

SKIN_PALETTES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    # (base, shadow, highlight)
    "pale": ((214, 198, 188), (154, 136, 128), (242, 230, 222)),
    "fair": ((212, 174, 146), (154, 114, 90), (238, 206, 180)),
    "bronze": ((184, 134, 96), (126, 82, 54), (216, 168, 126)),
    "umber": ((124, 82, 58), (78, 48, 32), (158, 110, 82)),
    "ash": ((152, 150, 158), (98, 96, 108), (188, 186, 196)),
}

HAIR_PALETTES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    "raven": ((28, 26, 34), (12, 10, 16), (68, 66, 82)),
    "blood": ((128, 34, 26), (72, 16, 14), (178, 66, 48)),
    "blonde": ((196, 162, 92), (132, 102, 48), (236, 208, 138)),
    "iron": ((118, 122, 132), (68, 72, 80), (168, 172, 184)),
    "bone": ((214, 208, 196), (146, 140, 130), (244, 240, 232)),
}

CLOAK_PALETTES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    "crimson": ((116, 22, 30), (62, 10, 16), (168, 44, 52)),
    "charcoal": ((48, 48, 56), (24, 24, 30), (88, 86, 98)),
    "forest": ((34, 74, 48), (16, 40, 26), (64, 116, 78)),
    "violet": ((78, 38, 108), (42, 18, 62), (124, 72, 168)),
    "ochre": ((126, 88, 38), (70, 46, 18), (176, 132, 66)),
}

INK = (14, 11, 16)


def _shade(c: tuple[int, int, int], f: float) -> tuple[int, int, int]:
    return (max(0, min(255, int(c[0] * f))), max(0, min(255, int(c[1] * f))), max(0, min(255, int(c[2] * f))))


def render_player_paperdoll(
    appearance: Mapping[str, str],
    *,
    armor_id: str = "PaddedArmor",
    weapon_id: str = "ShortSword",
    shield_id: str = "NoShield",
    boots_id: str = "LeatherBoots",
    cloak_id: str = "CanvasCloak",
    size: int = 56,
) -> pygame.Surface:
    """Render a 4x-supersampled grimdark player token matching appearance + equipped gear."""
    S = 224
    surf = pygame.Surface((S, S), pygame.SRCALPHA)
    cx = S // 2  # 112

    build = appearance.get("build", "warrior")
    is_fem = (build == "valkyrie")
    skin_b, skin_s, skin_h = SKIN_PALETTES.get(appearance.get("skin", "fair"), SKIN_PALETTES["fair"])
    hair_b, hair_s, hair_h = HAIR_PALETTES.get(appearance.get("hair_color", "raven"), HAIR_PALETTES["raven"])
    hair_style = appearance.get("hair_style", "long")

    # Elven Cloak overrides canvas cloak with deep shadow-emerald cloak & silver trim
    is_elven_cloak = ("elven" in cloak_id.lower())
    if is_elven_cloak:
        clk_b, clk_s, clk_h = ((26, 78, 52), (12, 40, 26), (78, 152, 110))
    else:
        clk_b, clk_s, clk_h = CLOAK_PALETTES.get(appearance.get("cloak_color", "crimson"), CLOAK_PALETTES["crimson"])

    # 1. Soft dark ground contact shadow
    pygame.draw.ellipse(surf, (4, 3, 6, 155), (cx - 56, 184, 112, 28))
    pygame.draw.ellipse(surf, (0, 0, 0, 110), (cx - 42, 190, 84, 18))

    # 2. Rear Flowing Cloak / Cape (wider and dramatic behind shoulders)
    cape_w = 50 if is_fem else 56
    cape_pts = [
        (cx - 28, 72),
        (cx + 28, 72),
        (cx + cape_w, 182),
        (cx + 18, 194),
        (cx - 18, 194),
        (cx - cape_w, 182),
    ]
    pygame.draw.polygon(surf, clk_s, cape_pts)
    inner_cape = [
        (cx - 22, 76),
        (cx + 22, 76),
        (cx + cape_w - 10, 178),
        (cx, 188),
        (cx - cape_w + 10, 178),
    ]
    pygame.draw.polygon(surf, clk_b, inner_cape)
    # Cloak vertical folds & tattered hem highlight
    pygame.draw.line(surf, clk_h, (cx - 16, 86), (cx - 28, 176), 4)
    pygame.draw.line(surf, clk_h, (cx + 16, 86), (cx + 28, 176), 4)
    if is_elven_cloak:
        # Silver-leaf Elven cloak border filigree
        pygame.draw.polygon(surf, (176, 204, 194), cape_pts, 3)
    else:
        pygame.draw.polygon(surf, INK, cape_pts, 4)

    # 3. Rear Long / Braided Hair flowing behind shoulders (for long/braided styles)
    if hair_style in ("long", "braided") and not is_elven_cloak:
        hair_w = 34 if is_fem else 28
        hair_bot = 128 if is_fem else 112
        h_back = [
            (cx - 24, 46),
            (cx + 24, 46),
            (cx + hair_w, hair_bot),
            (cx + 12, hair_bot + 10),
            (cx - 12, hair_bot + 10),
            (cx - hair_w, hair_bot),
        ]
        pygame.draw.polygon(surf, hair_s, h_back)
        pygame.draw.polygon(surf, INK, h_back, 3)

    # 4. Legs & Equipped Boots
    _draw_legs_and_boots(surf, cx, is_fem, skin_b, skin_s, armor_id, boots_id)

    # 5. Torso & Equipped Armor Tier (Padded -> Leather -> Studded -> Scale -> Half Plate -> Full Plate)
    _draw_torso_and_armor(surf, cx, is_fem, skin_b, skin_s, skin_h, armor_id, clk_b, clk_h, is_elven_cloak)

    # 6. Head, Face, Grim Eyes, Hair / Hood / Full-Plate Gorget
    _draw_head_and_hair(
        surf, cx, is_fem, skin_b, skin_s, skin_h, hair_b, hair_s, hair_h,
        hair_style, clk_b, clk_s, clk_h, is_elven_cloak, armor_id,
    )

    # 7. Equipped Weapon (Right Hand — viewer's right)
    _draw_weapon(surf, cx, is_fem, weapon_id)

    # 8. Equipped Shield (Left Hand — viewer's left)
    if shield_id and shield_id != "NoShield":
        _draw_shield(surf, cx, is_fem, shield_id)

    return pygame.transform.smoothscale(surf, (size, size))


def _draw_legs_and_boots(
    surf: pygame.Surface,
    cx: int,
    is_fem: bool,
    skin_b: tuple[int, int, int],
    skin_s: tuple[int, int, int],
    armor_id: str,
    boots_id: str,
) -> None:
    al = armor_id.lower()
    bl = boots_id.lower()

    # Boot colors by equipped boot item
    if "ancestral" in bl:
        boot_b, boot_s, boot_trim = (76, 74, 86), (38, 36, 46), (222, 186, 94)
    elif "elven" in bl:
        boot_b, boot_s, boot_trim = (44, 92, 62), (22, 50, 34), (178, 210, 192)
    else:  # Leather Boots
        boot_b, boot_s, boot_trim = (92, 58, 36), (52, 32, 18), (144, 102, 64)

    # Thighs / greaves
    if is_fem:
        # Sculpted hourglass thighs (bare dark-fantasy warrior thigh peek on Padded/Leather/Studded, armored on Scale/Plate)
        if any(k in al for k in ("plate", "scale")):
            leg_b, leg_s = (86, 88, 98), (48, 50, 58)
        else:
            leg_b, leg_s = skin_b, skin_s
        for side in (-1, 1):
            lx = cx + side * 16
            thigh = [
                (lx - 13, 134), (lx + 13, 134),
                (lx + 11, 166), (lx - 11, 166),
            ]
            pygame.draw.polygon(surf, leg_b, thigh)
            pygame.draw.line(surf, leg_s, (lx + side * 8, 138), (lx + side * 7, 164), 4)
            pygame.draw.polygon(surf, INK, thigh, 3)
    else:
        leg_b = (82, 84, 94) if any(k in al for k in ("plate", "scale")) else (54, 48, 46)
        for side in (-1, 1):
            lx = cx + side * 18
            pygame.draw.rect(surf, leg_b, (lx - 13, 136, 26, 36), border_radius=5)
            pygame.draw.rect(surf, INK, (lx - 13, 136, 26, 36), 3, border_radius=5)

    # High grimdark boots (knee-high on Valkyrie, heavy cuffed greaves on Warrior)
    boot_top = 158 if is_fem else 164
    for side in (-1, 1):
        lx = cx + side * (16 if is_fem else 18)
        brect = pygame.Rect(lx - 13, boot_top, 26, 198 - boot_top)
        pygame.draw.rect(surf, boot_b, brect, border_radius=6)
        pygame.draw.rect(surf, boot_s, (lx - 13, 186, 26, 12), border_radius=4)
        # Boot cuff trim
        pygame.draw.rect(surf, boot_trim, (lx - 14, boot_top, 28, 7), border_radius=2)
        if "ancestral" in bl:
            # Faint ancestral gold aura on relic boots
            pygame.draw.rect(surf, (242, 212, 120), brect, 2, border_radius=6)
        pygame.draw.rect(surf, INK, brect, 3, border_radius=6)


def _draw_torso_and_armor(
    surf: pygame.Surface,
    cx: int,
    is_fem: bool,
    skin_b: tuple[int, int, int],
    skin_s: tuple[int, int, int],
    skin_h: tuple[int, int, int],
    armor_id: str,
    clk_b: tuple[int, int, int],
    clk_h: tuple[int, int, int],
    is_elven_cloak: bool,
) -> None:
    al = armor_id.lower()

    # Palette per armor tier
    if "fullplate" in al:
        arm_b, arm_s, arm_h, trim = (118, 122, 134), (62, 66, 78), (194, 200, 214), (196, 160, 82)
        tier = "fullplate"
    elif "halfplate" in al:
        arm_b, arm_s, arm_h, trim = (104, 108, 118), (56, 58, 68), (174, 180, 194), (164, 134, 78)
        tier = "halfplate"
    elif "scale" in al:
        arm_b, arm_s, arm_h, trim = (78, 84, 92), (42, 46, 54), (138, 146, 158), (156, 130, 84)
        tier = "scale"
    elif "studded" in al:
        arm_b, arm_s, arm_h, trim = (62, 44, 38), (34, 22, 20), (104, 74, 62), (196, 162, 86)
        tier = "studded"
    elif "leather" in al:
        arm_b, arm_s, arm_h, trim = (108, 66, 38), (64, 36, 20), (152, 100, 62), (168, 132, 74)
        tier = "leather"
    else:  # Default Padded Armor (quilted dark canvas gambeson)
        arm_b, arm_s, arm_h, trim = (76, 72, 68), (44, 41, 39), (112, 106, 98), (114, 84, 52)
        tier = "padded"

    # Arms & Gauntlets
    sh_y = 84
    if is_fem:
        arm_x = 30
        arm_w = 13
    else:
        arm_x = 36
        arm_w = 17

    for side in (-1, 1):
        ax = cx + side * arm_x
        # Upper arm (bare muscular skin on Valkyrie light armor, armored sleeves on heavy/Warrior)
        if is_fem and tier in ("padded", "leather", "studded"):
            pygame.draw.ellipse(surf, skin_b, (ax - arm_w // 2, sh_y, arm_w, 46))
            pygame.draw.ellipse(surf, INK, (ax - arm_w // 2, sh_y, arm_w, 46), 3)
            # Leather/iron vambrace on forearm
            pygame.draw.rect(surf, arm_b, (ax - arm_w // 2 - 1, sh_y + 24, arm_w + 2, 22), border_radius=5)
            pygame.draw.rect(surf, INK, (ax - arm_w // 2 - 1, sh_y + 24, arm_w + 2, 22), 3, border_radius=5)
        else:
            pygame.draw.ellipse(surf, arm_b, (ax - arm_w // 2, sh_y, arm_w, 50))
            pygame.draw.line(surf, arm_h, (ax - side * 2, sh_y + 8), (ax - side * 2, sh_y + 42), 3)
            pygame.draw.ellipse(surf, INK, (ax - arm_w // 2, sh_y, arm_w, 50), 3)
        # Hand / Gauntlet fist
        hand_col = arm_s if tier in ("halfplate", "fullplate") else skin_b
        pygame.draw.circle(surf, hand_col, (ax, sh_y + 48), 9 if is_fem else 10)
        pygame.draw.circle(surf, INK, (ax, sh_y + 48), 9 if is_fem else 10, 3)

    # Torso silhouette
    if is_fem:
        # Unapologetically voluptuous classic dark-fantasy hourglass silhouette!
        # Exposed collar / plunging neckline skin on Padded/Leather/Studded/HalfPlate
        if tier != "fullplate":
            neck_pts = [(cx - 22, 74), (cx + 22, 74), (cx + 16, 104), (cx, 110), (cx - 16, 104)]
            pygame.draw.polygon(surf, skin_b, neck_pts)
            pygame.draw.line(surf, skin_s, (cx, 92), (cx, 106), 3)
            pygame.draw.ellipse(surf, skin_h, (cx - 15, 86, 13, 11))
            pygame.draw.ellipse(surf, skin_h, (cx + 2, 86, 13, 11))

        # Hourglass bodice / cuirass (full bust -> narrow cinched waist -> flared hips)
        torso_pts = [
            (cx - 27, 82), (cx - 14, 88), (cx, 98 if tier != "fullplate" else 80),
            (cx + 14, 88), (cx + 27, 82),
            (cx + 24, 104), (cx + 15, 120), (cx + 27, 144),
            (cx + 14, 152), (cx, 148), (cx - 14, 152), (cx - 27, 144),
            (cx - 15, 120), (cx - 24, 104),
        ]
        pygame.draw.polygon(surf, arm_b, torso_pts)
        # Sculpted bust cups & contour highlights
        pygame.draw.ellipse(surf, arm_h, (cx - 22, 89, 20, 18))
        pygame.draw.ellipse(surf, arm_h, (cx + 2, 89, 20, 18))
        pygame.draw.arc(surf, arm_s, (cx - 23, 91, 21, 18), math.pi * 1.05, math.pi * 1.95, 3)
        pygame.draw.arc(surf, arm_s, (cx + 2, 91, 21, 18), math.pi * 1.05, math.pi * 1.95, 3)
        pygame.draw.polygon(surf, INK, torso_pts, 4)

        # Cinched war-belt & dangling loin-tasset sash
        pygame.draw.rect(surf, (44, 28, 20), (cx - 17, 118, 34, 10), border_radius=3)
        pygame.draw.rect(surf, trim, (cx - 6, 117, 12, 12), border_radius=2)
        pygame.draw.rect(surf, INK, (cx - 17, 118, 34, 10), 2, border_radius=3)
        sash = [(cx - 11, 128), (cx + 11, 128), (cx + 14, 160), (cx, 168), (cx - 14, 160)]
        pygame.draw.polygon(surf, clk_b, sash)
        pygame.draw.polygon(surf, trim, sash, 2)
    else:
        # Broad-shouldered heroic dark-fantasy male warrior torso
        torso_pts = [
            (cx - 34, 78), (cx + 34, 78),
            (cx + 28, 126), (cx + 30, 150),
            (cx - 30, 150), (cx - 28, 126),
        ]
        pygame.draw.polygon(surf, arm_b, torso_pts)
        # Chest shading & metallic highlight
        pygame.draw.polygon(surf, arm_h, [(cx - 26, 84), (cx - 4, 84), (cx - 6, 114), (cx - 22, 112)])
        pygame.draw.polygon(surf, arm_h, [(cx + 4, 84), (cx + 26, 84), (cx + 22, 112), (cx + 6, 114)])
        pygame.draw.polygon(surf, INK, torso_pts, 4)
        # Heavy leather/iron war belt & buckle
        pygame.draw.rect(surf, (44, 28, 20), (cx - 29, 122, 58, 12), border_radius=3)
        pygame.draw.rect(surf, trim, (cx - 8, 120, 16, 16), border_radius=2)
        pygame.draw.rect(surf, INK, (cx - 29, 122, 58, 12), 2, border_radius=3)

    # Armor-Tier Signature Details (so Padded vs Leather vs Studded vs Scale vs Plate is unmistakable!)
    if tier == "padded":
        # Diamond-stitched cloth gambeson quilting + cross leather strap
        for dy in (94, 108):
            pygame.draw.line(surf, arm_s, (cx - 18, dy), (cx + 18, dy), 2)
        pygame.draw.line(surf, (68, 44, 26), (cx - 24, 80), (cx + 18, 122), 6)
        pygame.draw.line(surf, (118, 84, 52), (cx - 24, 80), (cx + 18, 122), 2)
    elif tier == "leather":
        # Laced leather V-front & stitched hide panels
        for ly in (94, 104, 112):
            pygame.draw.line(surf, trim, (cx - 6, ly), (cx + 6, ly), 3)
        pygame.draw.line(surf, arm_s, (cx - 20, 82), (cx - 14, 120), 3)
        pygame.draw.line(surf, arm_s, (cx + 20, 82), (cx + 14, 120), 3)
    elif tier == "studded":
        # Gleaming brass studs across leather cuirass & shoulders
        for sx, sy in (
            (cx - 18, 92), (cx - 8, 96), (cx + 8, 96), (cx + 18, 92),
            (cx - 15, 108), (cx, 110), (cx + 15, 108),
            (cx - 22, 136), (cx + 22, 136),
        ):
            pygame.draw.circle(surf, trim, (sx, sy), 3)
            pygame.draw.circle(surf, INK, (sx, sy), 3, 1)
    elif tier == "scale":
        # Overlapping dark iron scales
        for row, sy in enumerate((92, 104, 114, 134)):
            off = 6 if row % 2 else 0
            for sx in range(cx - 20 + off, cx + 22, 12):
                pygame.draw.arc(surf, arm_h, (sx - 6, sy - 5, 12, 10), math.pi, math.tau, 2)
    elif tier in ("halfplate", "fullplate"):
        # Fluted gothic steel breastplate ridge & bold pauldrons
        pygame.draw.line(surf, arm_h, (cx, 84), (cx, 120), 4)
        pygame.draw.line(surf, arm_s, (cx + 3, 86), (cx + 3, 120), 2)
        p_rad = 18 if tier == "fullplate" else 14
        for side in (-1, 1):
            px = cx + side * (32 if is_fem else 38)
            pygame.draw.ellipse(surf, arm_b, (px - p_rad, 72, p_rad * 2, 24))
            pygame.draw.arc(surf, arm_h, (px - p_rad + 2, 74, p_rad * 2 - 4, 20), 0.3, 2.8, 3)
            pygame.draw.ellipse(surf, INK, (px - p_rad, 72, p_rad * 2, 24), 3)
            if tier == "fullplate":
                # Wicked gothic shoulder spikes + royal chest trim
                spike = [(px + side * (p_rad - 4), 76), (px + side * (p_rad + 14), 62), (px + side * (p_rad - 2), 86)]
                pygame.draw.polygon(surf, arm_h, spike)
                pygame.draw.polygon(surf, INK, spike, 2)
        if tier == "fullplate":
            # Crimson/gold war tabard center stripe
            pygame.draw.rect(surf, clk_b, (cx - 10, 128, 20, 34), border_radius=3)
            pygame.draw.rect(surf, trim, (cx - 10, 128, 20, 34), 2, border_radius=3)

    # Cloak shoulder clasp at throat
    clasp_col = (195, 224, 214) if is_elven_cloak else (206, 170, 84)
    pygame.draw.circle(surf, clasp_col, (cx - 16, 78), 5)
    pygame.draw.circle(surf, clasp_col, (cx + 16, 78), 5)
    pygame.draw.circle(surf, INK, (cx - 16, 78), 5, 2)
    pygame.draw.circle(surf, INK, (cx + 16, 78), 5, 2)


def _draw_head_and_hair(
    surf: pygame.Surface,
    cx: int,
    is_fem: bool,
    skin_b: tuple[int, int, int],
    skin_s: tuple[int, int, int],
    skin_h: tuple[int, int, int],
    hair_b: tuple[int, int, int],
    hair_s: tuple[int, int, int],
    hair_h: tuple[int, int, int],
    hair_style: str,
    clk_b: tuple[int, int, int],
    clk_s: tuple[int, int, int],
    clk_h: tuple[int, int, int],
    is_elven_cloak: bool,
    armor_id: str,
) -> None:
    hy = 52
    hr = 21 if is_fem else 22

    # Neck
    pygame.draw.rect(surf, skin_s, (cx - 8, 66, 16, 14))

    # Head base
    pygame.draw.ellipse(surf, skin_b, (cx - hr, hy - hr, hr * 2, hr * 2 + 4))
    # Subtle cheekbone & brow shading
    pygame.draw.arc(surf, skin_h, (cx - hr + 4, hy - hr + 4, hr * 2 - 8, hr * 2 - 4), 0.3, 2.7, 3)
    pygame.draw.ellipse(surf, INK, (cx - hr, hy - hr, hr * 2, hr * 2 + 4), 3)

    # Grimdark piercing eyes + brow + lips
    eye_y = hy + 2
    for side in (-1, 1):
        ex = cx + side * 8
        pygame.draw.ellipse(surf, (238, 232, 224), (ex - 4, eye_y - 3, 8, 5))
        pygame.draw.circle(surf, (24, 22, 30), (ex, eye_y), 2)
        # Fierce dark brow
        pygame.draw.line(surf, hair_s, (ex - 5, eye_y - 5), (ex + 5, eye_y - 4), 2)
    if is_fem:
        # Full dark-crimson lips on Valkyrie
        pygame.draw.ellipse(surf, (158, 36, 46), (cx - 5, hy + 11, 10, 5))
    else:
        # Rugged grim mouth & faint stubble shadow
        pygame.draw.line(surf, skin_s, (cx - 6, hy + 13), (cx + 6, hy + 13), 2)

    # Hair or Hood
    if hair_style == "hooded" or is_elven_cloak:
        hood = [
            (cx, 20), (cx + 28, 38), (cx + 29, 76), (cx + 16, 78),
            (cx + 19, 48), (cx, 38), (cx - 19, 48), (cx - 16, 78),
            (cx - 29, 76), (cx - 28, 38),
        ]
        pygame.draw.polygon(surf, clk_b, hood)
        pygame.draw.polygon(surf, clk_h, [(cx, 24), (cx + 23, 40), (cx + 18, 45), (cx, 34), (cx - 18, 45), (cx - 23, 40)])
        pygame.draw.polygon(surf, INK, hood, 3)
    elif hair_style == "shaved":
        # Battle scar across scalp / brow
        pygame.draw.line(surf, (148, 62, 62), (cx + 6, hy - 14), (cx + 12, hy - 2), 2)
    elif hair_style == "short":
        crown = [
            (cx - 22, hy - 4), (cx - 20, hy - 22), (cx - 6, hy - 27),
            (cx + 8, hy - 26), (cx + 21, hy - 20), (cx + 22, hy - 4),
            (cx + 14, hy - 12), (cx, hy - 14), (cx - 14, hy - 12),
        ]
        pygame.draw.polygon(surf, hair_b, crown)
        pygame.draw.line(surf, hair_h, (cx - 10, hy - 20), (cx + 8, hy - 20), 3)
        pygame.draw.polygon(surf, INK, crown, 3)
    elif hair_style == "braided":
        crown = [
            (cx - 22, hy - 2), (cx - 20, hy - 24), (cx, hy - 28),
            (cx + 20, hy - 24), (cx + 22, hy - 2),
            (cx + 15, hy - 11), (cx, hy - 15), (cx - 15, hy - 11),
        ]
        pygame.draw.polygon(surf, hair_b, crown)
        pygame.draw.polygon(surf, INK, crown, 3)
        # Twin heavy front braids draping over chest
        for side in (-1, 1):
            bx = cx + side * 20
            for k in range(5):
                pygame.draw.circle(surf, hair_b, (bx, hy + 4 + k * 11), 6)
                pygame.draw.circle(surf, INK, (bx, hy + 4 + k * 11), 6, 2)
            pygame.draw.circle(surf, (196, 162, 82), (bx, hy + 54), 4)
    else:  # "long" wild grimdark mane
        mane_top = [
            (cx - 24, hy + 10), (cx - 24, hy - 18), (cx - 10, hy - 29),
            (cx + 10, hy - 29), (cx + 24, hy - 18), (cx + 24, hy + 10),
            (cx + 18, hy + 28), (cx + 14, hy - 8), (cx, hy - 15),
            (cx - 14, hy - 8), (cx - 18, hy + 28),
        ]
        pygame.draw.polygon(surf, hair_b, mane_top)
        pygame.draw.line(surf, hair_h, (cx - 12, hy - 22), (cx + 10, hy - 22), 3)
        pygame.draw.polygon(surf, INK, mane_top, 3)

    # Full-Plate gothic brow circlet/half-helm accent (keeps custom face/hair visible!)
    if "fullplate" in armor_id.lower():
        brow = [(cx - 23, hy - 8), (cx - 18, hy - 22), (cx, hy - 28), (cx + 18, hy - 22), (cx + 23, hy - 8), (cx, hy - 14)]
        pygame.draw.polygon(surf, (152, 158, 172), brow)
        pygame.draw.polygon(surf, (206, 174, 92), brow, 2)
        pygame.draw.polygon(surf, INK, brow, 3)


def _draw_weapon(surf: pygame.Surface, cx: int, is_fem: bool, weapon_id: str) -> None:
    wl = weapon_id.lower()
    hx = cx + (32 if is_fem else 38)
    hy = 132

    is_quantum = ("quantum" in wl)
    is_weird = ("weird" in wl)
    is_elvish = ("elvish" in wl)
    is_axe = ("axe" in wl)
    is_great = ("great" in wl or "battle" in wl or "quantum" in wl or "weird" in wl)
    is_broad = ("broad" in wl)

    if is_quantum:
        steel, hi, glow = (150, 128, 224), (228, 244, 255), (156, 86, 255, 110)
    elif is_weird:
        steel, hi, glow = (122, 82, 168), (224, 178, 255), (168, 72, 235, 95)
    elif is_elvish:
        steel, hi, glow = (182, 208, 212), (240, 252, 255), (105, 220, 215, 65)
    else:
        steel, hi, glow = (164, 170, 182), (232, 238, 246), None

    if is_axe:
        # Axe wooden/iron haft (kept cleanly inside 224x224 bounds so wide double-bitted blades never clip)
        top_y = 34 if is_great else 66
        bot_y = 166 if is_great else 156
        pygame.draw.line(surf, (88, 54, 30), (hx + 4, bot_y), (hx + 14, top_y), 7)
        pygame.draw.line(surf, INK, (hx + 4, bot_y), (hx + 14, top_y), 2)
        bx, by = hx + 12, top_y + 18
        if glow:
            gsurf = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
            pygame.draw.circle(gsurf, glow, (bx + 4, by + 6), 34)
            surf.blit(gsurf, (0, 0))
        if is_great:
            # Massive double-bitted war axe / Great Axe / Quantum Axe
            blade_r = [(bx, by - 14), (bx + 28, by - 25), (bx + 33, by + 4), (bx + 23, by + 29), (bx, by + 16)]
            blade_l = [(bx, by - 10), (bx - 22, by - 19), (bx - 26, by + 4), (bx - 18, by + 23), (bx, by + 12)]
            pygame.draw.polygon(surf, steel, blade_r)
            pygame.draw.polygon(surf, steel, blade_l)
            pygame.draw.line(surf, hi, (bx + 28, by - 21), (bx + 31, by + 4), 4)
            pygame.draw.line(surf, hi, (bx - 20, by - 15), (bx - 24, by + 4), 3)
            pygame.draw.polygon(surf, INK, blade_r, 3)
            pygame.draw.polygon(surf, INK, blade_l, 3)
        else:
            # Brutal single-bladed Short Axe
            blade = [(bx, by - 10), (bx + 26, by - 18), (bx + 30, by + 6), (bx + 20, by + 22), (bx, by + 12)]
            pygame.draw.polygon(surf, steel, blade)
            pygame.draw.line(surf, hi, (bx + 26, by - 14), (bx + 28, by + 6), 4)
            pygame.draw.polygon(surf, INK, blade, 3)
    else:
        # Sword (Short Sword / Broad Sword / Great Sword / Elvish / Weird / Quantum)
        length = 104 if is_great else (78 if is_broad else 58)
        width_b = 11 if is_great else (9 if is_broad else 7)
        tx, ty = hx + 20, hy - length
        if glow:
            gsurf = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
            pygame.draw.line(gsurf, glow, (hx + 4, hy - 8), (tx, ty), width_b + 16)
            surf.blit(gsurf, (0, 0))
        blade_pts = [
            (hx + 2 - width_b // 2, hy - 8),
            (tx - width_b // 2 + 2, ty + 14),
            (tx + 2, ty),
            (tx + width_b // 2 + 3, ty + 14),
            (hx + 4 + width_b // 2, hy - 6),
        ]
        pygame.draw.polygon(surf, steel, blade_pts)
        pygame.draw.line(surf, hi, (hx + 3, hy - 10), (tx + 1, ty + 4), 3)
        pygame.draw.polygon(surf, INK, blade_pts, 3)
        # Crossguard & pommel
        guard_col = (196, 162, 82) if (is_great or is_broad or is_quantum) else (108, 108, 118)
        pygame.draw.line(surf, guard_col, (hx - 12, hy - 4), (hx + 18, hy - 10), 6)
        pygame.draw.line(surf, INK, (hx - 12, hy - 4), (hx + 18, hy - 10), 2)
        pygame.draw.line(surf, (64, 40, 26), (hx + 2, hy - 4), (hx - 2, hy + 16), 5)
        pygame.draw.circle(surf, guard_col, (hx - 3, hy + 18), 5)
        pygame.draw.circle(surf, INK, (hx - 3, hy + 18), 5, 2)


def _draw_shield(surf: pygame.Surface, cx: int, is_fem: bool, shield_id: str) -> None:
    sl = shield_id.lower()
    sx = cx - (42 if is_fem else 48)
    sy = 128

    if "quantum" in sl or "tower" in sl:
        # Towering obsidian & violet Quantum Tower Shield
        gsurf = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
        pygame.draw.ellipse(gsurf, (145, 82, 245, 95), (sx - 28, sy - 46, 56, 94))
        surf.blit(gsurf, (0, 0))
        pts = [(sx - 20, sy - 38), (sx + 20, sy - 38), (sx + 22, sy + 20), (sx, sy + 44), (sx - 22, sy + 20)]
        pygame.draw.polygon(surf, (38, 30, 56), pts)
        pygame.draw.polygon(surf, (176, 128, 252), pts, 4)
        pygame.draw.polygon(surf, (112, 236, 240), [(sx, sy - 18), (sx + 10, sy), (sx, sy + 18), (sx - 10, sy)], 3)
        pygame.draw.polygon(surf, INK, pts, 3)
    elif "kite" in sl:
        # Tall medieval iron Kite Shield with crimson crest
        pts = [(sx - 18, sy - 26), (sx + 18, sy - 26), (sx + 16, sy + 8), (sx, sy + 36), (sx - 16, sy + 8)]
        pygame.draw.polygon(surf, (96, 102, 114), pts)
        pygame.draw.polygon(surf, (132, 24, 34), [(sx - 11, sy - 18), (sx + 11, sy - 18), (sx + 9, sy + 4), (sx, sy + 24), (sx - 9, sy + 4)])
        pygame.draw.polygon(surf, (192, 162, 86), pts, 3)
        pygame.draw.polygon(surf, INK, pts, 3)
    else:
        # Compact iron-rimmed round Buckler
        pygame.draw.circle(surf, (104, 72, 44), (sx, sy), 19)
        pygame.draw.circle(surf, (142, 146, 158), (sx, sy), 19, 4)
        pygame.draw.circle(surf, (186, 190, 200), (sx, sy), 6)
        pygame.draw.circle(surf, INK, (sx, sy), 19, 3)
