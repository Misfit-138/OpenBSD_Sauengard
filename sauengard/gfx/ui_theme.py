"""Shared grimdark gothic UI styling, stone panels, buttons, and text wrapping."""

from __future__ import annotations

from dataclasses import dataclass

import pygame

# Grimdark iron, bone, parchment, and blood color palette
BG_ABYSS = (10, 9, 13)
PANEL_DARK = (20, 18, 24)
PANEL_INNER = (28, 25, 33)
BORDER_IRON = (86, 76, 68)
BORDER_GOLD = (168, 138, 86)
TEXT_BONE = (224, 214, 194)
TEXT_MUTED = (145, 136, 126)
TEXT_GOLD = (225, 190, 105)
BLOOD_RED = (172, 34, 42)
BLOOD_BRIGHT = (225, 65, 70)
OVERAGE_GLOW = (235, 175, 80)
QUANTUM_VIOLET = (128, 72, 205)
QUANTUM_BRIGHT = (182, 135, 255)
POISON_GREEN = (100, 195, 78)
NECRO_PURPLE = (165, 82, 205)
BTN_BG = (36, 31, 42)
BTN_HOVER = (58, 48, 66)
BTN_DISABLED = (24, 22, 28)

LOG_COLORS: dict[str, tuple[int, int, int]] = {
    "info": (200, 194, 182),
    "combat": (228, 192, 140),
    "damage": (235, 88, 88),
    "heal": (110, 225, 140),
    "quantum": (175, 145, 255),
    "status": (145, 210, 105),
    "loot": (238, 202, 102),
    "lore": (212, 188, 152),
    "warning": (240, 132, 82),
    "system": (135, 185, 215),
}


@dataclass
class UIButton:
    """Clickable gothic button with keyboard shortcut hint."""

    rect: pygame.Rect
    action_id: str
    label: str
    enabled: bool = True
    hotkey: str = ""
    accent: tuple[int, int, int] = BORDER_IRON


class FontSet:
    """Cached readable serif/monospace fonts across Windows, Linux, and OpenBSD."""

    def __init__(self) -> None:
        self.title = pygame.font.SysFont("georgia,serif", 32, bold=True)
        self.heading = pygame.font.SysFont("georgia,serif", 20, bold=True)
        self.body = pygame.font.SysFont("georgia,serif", 15)
        self.body_bold = pygame.font.SysFont("georgia,serif", 15, bold=True)
        self.small = pygame.font.SysFont("dejavusans,arial,sans-serif", 13)
        self.small_bold = pygame.font.SysFont("dejavusans,arial,sans-serif", 13, bold=True)
        self.mono = pygame.font.SysFont("dejavusansmono,consolas,monospace", 13)


def draw_stone_panel(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    bg: tuple[int, int, int] = PANEL_DARK,
    border: tuple[int, int, int] = BORDER_IRON,
) -> None:
    """Draw a recessed dark-iron and stone gothic panel."""
    pygame.draw.rect(surface, bg, rect, border_radius=4)
    pygame.draw.rect(surface, border, rect, 2, border_radius=4)
    inner = rect.inflate(-6, -6)
    if inner.width > 4 and inner.height > 4:
        pygame.draw.rect(surface, (42, 37, 46), inner, 1, border_radius=2)


def draw_button(
    surface: pygame.Surface,
    btn: UIButton,
    fonts: FontSet,
    mouse_pos: tuple[int, int],
) -> None:
    """Render a clickable gothic button with hover highlight."""
    hovered = btn.enabled and btn.rect.collidepoint(mouse_pos)
    bg = BTN_HOVER if hovered else (BTN_BG if btn.enabled else BTN_DISABLED)
    border = BORDER_GOLD if hovered else (btn.accent if btn.enabled else (48, 44, 52))
    fg = TEXT_BONE if btn.enabled else (88, 82, 86)

    pygame.draw.rect(surface, bg, btn.rect, border_radius=3)
    pygame.draw.rect(surface, border, btn.rect, 1 if not hovered else 2, border_radius=3)

    text = f"[{btn.hotkey}] {btn.label}" if btn.hotkey else btn.label
    surf = fonts.small_bold.render(text, True, fg)
    tx = btn.rect.x + max(8, (btn.rect.width - surf.get_width()) // 2)
    ty = btn.rect.y + (btn.rect.height - surf.get_height()) // 2
    surface.blit(surf, (tx, ty))


def wrap_text(text: str, font: pygame.font.Font, max_width: int) -> list[str]:
    """Word-wrap text (preserving explicit newlines) to fit inside `max_width` pixels."""
    lines: list[str] = []
    for raw_para in text.splitlines():
        if not raw_para.strip():
            lines.append("")
            continue
        words = raw_para.split(" ")
        cur = ""
        for word in words:
            test = f"{cur} {word}".strip() if cur else word
            if font.size(test)[0] <= max_width or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
    return lines
