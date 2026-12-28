"""Unified Keyboard & Steam Deck / Gamepad UI focus and intent translation.

First-principles design:
- Every screen (Title, Prompts, Combat Bar, Grimoire, System Menu, Bestiary,
  Quest Journal, Sandbox, and Phase 1/2 Inventory & Merchant overlays) speaks
  the same small vocabulary of semantic `UIAction` intents instead of writing
  duplicate keyboard and joystick branches.
- Mouse interaction remains 100% seamless alongside keyboard & gamepad focus.
- Strictly UI-layer only (zero coupling with `sauengard/core/`).
"""

from __future__ import annotations

from enum import Enum
import random

import pygame


class UIAction(str, Enum):
    """Semantic UI navigation & interaction intents shared by keyboard and gamepad."""

    NAV_UP = "nav_up"
    NAV_DOWN = "nav_down"
    NAV_LEFT = "nav_left"
    NAV_RIGHT = "nav_right"
    NEXT_ZONE = "next_zone"        # Tab / RB (R1)
    PREV_ZONE = "prev_zone"        # Shift+Tab / LB (L1)
    CONFIRM = "confirm"            # Enter / Space (buttons/prompts) / Gamepad A
    QUICK_ACTION = "quick_action"  # Space (spatial overlays) / Gamepad X
    BACK = "back"                  # Esc / Gamepad B
    INVENTORY = "inventory"        # Gamepad Y (Gear toggle)
    MAP_OR_JOURNAL = "map_or_journal"  # Gamepad Back / View
    MENU = "menu"                  # Gamepad Start


# Standard SDL2 / XInput / Steam Deck face & shoulder button indices
_SDL_GAMEPAD_BUTTON_MAP: dict[int, UIAction] = {
    0: UIAction.CONFIRM,         # A / South
    1: UIAction.BACK,            # B / East
    2: UIAction.QUICK_ACTION,    # X / West
    3: UIAction.INVENTORY,       # Y / North
    4: UIAction.PREV_ZONE,       # LB / L1
    5: UIAction.NEXT_ZONE,       # RB / R1
    6: UIAction.MAP_OR_JOURNAL,  # Back / View / Select
    7: UIAction.MENU,            # Start / Options
}


def translate_gamepad_button(button_idx: int) -> UIAction | None:
    """Translate a pygame `JOYBUTTONDOWN` button index into a semantic `UIAction`."""
    return _SDL_GAMEPAD_BUTTON_MAP.get(int(button_idx))


def translate_key_event(
    ev: pygame.event.Event,
    *,
    allow_wasd: bool = False,
    space_is_quick: bool = False,
) -> UIAction | None:
    """Translate a `KEYDOWN` event into a semantic `UIAction` when applicable."""
    key = getattr(ev, "key", None)
    mods = int(getattr(ev, "mod", 0))
    if key == pygame.K_TAB:
        return UIAction.PREV_ZONE if (mods & pygame.KMOD_SHIFT) else UIAction.NEXT_ZONE
    if key == pygame.K_UP or (allow_wasd and key == pygame.K_w):
        return UIAction.NAV_UP
    if key == pygame.K_DOWN or (allow_wasd and key == pygame.K_s):
        return UIAction.NAV_DOWN
    if key == pygame.K_LEFT or (allow_wasd and key == pygame.K_a):
        return UIAction.NAV_LEFT
    if key == pygame.K_RIGHT or (allow_wasd and key == pygame.K_d):
        return UIAction.NAV_RIGHT
    if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
        return UIAction.CONFIRM
    if key == pygame.K_SPACE:
        return UIAction.QUICK_ACTION if space_is_quick else UIAction.CONFIRM
    if key == pygame.K_ESCAPE:
        return UIAction.BACK
    return None


class GamepadMenuRepeater:
    """Converts held gamepad D-pad / Left-Stick directions into crisp menu focus pulses.

    Prevents analog sticks from scrolling 60 items per second inside menus while
    feeling snappy and responsive on Steam Deck and standard controllers.
    """

    def __init__(
        self,
        *,
        deadzone: float = 0.48,
        initial_delay: float = 0.28,
        repeat_interval: float = 0.11,
    ) -> None:
        self.deadzone = float(deadzone)
        self.initial_delay = float(initial_delay)
        self.repeat_interval = float(repeat_interval)
        self._held_action: UIAction | None = None
        self._timer: float = 0.0
        self._repeating: bool = False

    def reset(self) -> None:
        """Clear repeat timers cleanly when switching screens or leaving a menu."""
        self._held_action = None
        self._timer = 0.0
        self._repeating = False

    def poll(self, joysticks: dict[int, pygame.joystick.JoystickType], dt: float) -> UIAction | None:
        """Poll connected gamepads and return a directional `UIAction` pulse when due."""
        cur = self._read_cardinal(joysticks)
        if cur is None:
            self.reset()
            return None
        if cur != self._held_action:
            self._held_action = cur
            self._timer = 0.0
            self._repeating = False
            return cur
        self._timer += max(0.0, float(dt))
        threshold = self.repeat_interval if self._repeating else self.initial_delay
        if self._timer >= threshold:
            self._timer -= threshold
            self._repeating = True
            return cur
        return None

    def _read_cardinal(self, joysticks: dict[int, pygame.joystick.JoystickType]) -> UIAction | None:
        for joy in joysticks.values():
            try:
                if joy.get_numhats() > 0:
                    hx, hy = joy.get_hat(0)
                    if hy > 0:
                        return UIAction.NAV_UP
                    if hy < 0:
                        return UIAction.NAV_DOWN
                    if hx < 0:
                        return UIAction.NAV_LEFT
                    if hx > 0:
                        return UIAction.NAV_RIGHT
                if joy.get_numaxes() >= 2:
                    ax = float(joy.get_axis(0))
                    ay = float(joy.get_axis(1))
                    if abs(ax) >= self.deadzone or abs(ay) >= self.deadzone:
                        if abs(ay) >= abs(ax):
                            return UIAction.NAV_UP if ay < 0 else UIAction.NAV_DOWN
                        return UIAction.NAV_LEFT if ax < 0 else UIAction.NAV_RIGHT
            except pygame.error:
                continue
        return None


def step_focus_index(
    current: int,
    count: int,
    delta: int,
    enabled_mask: list[bool] | None = None,
) -> int:
    """Step a linear focus index circularly across enabled entries (returns -1 if none)."""
    if count <= 0:
        return -1
    if enabled_mask is None:
        enabled = list(range(count))
    else:
        enabled = [i for i in range(min(count, len(enabled_mask))) if enabled_mask[i]]
    if not enabled:
        return -1
    if current not in enabled:
        return enabled[0] if delta >= 0 else enabled[-1]
    pos = enabled.index(current)
    return enabled[(pos + delta) % len(enabled)]


def step_focus_id(current: str, ordered_ids: list[str], delta: int) -> str:
    """Step a string focus identifier circularly across `ordered_ids`."""
    if not ordered_ids:
        return ""
    if current not in ordered_ids:
        return ordered_ids[0] if delta >= 0 else ordered_ids[-1]
    idx = ordered_ids.index(current)
    return ordered_ids[(idx + delta) % len(ordered_ids)]


def step_2d_focus(
    rects: list[pygame.Rect],
    current: int,
    direction: UIAction,
    enabled_mask: list[bool] | None = None,
) -> int:
    """Move focus toward the nearest enabled widget in `direction` (with clean wrap fallback)."""
    count = len(rects)
    if count == 0:
        return -1
    if enabled_mask is None:
        enabled = list(range(count))
    else:
        enabled = [i for i in range(min(count, len(enabled_mask))) if enabled_mask[i]]
    if not enabled:
        return -1
    if current not in enabled:
        return enabled[0] if direction in (UIAction.NAV_DOWN, UIAction.NAV_RIGHT) else enabled[-1]

    src = rects[current]
    sx, sy = src.centerx, src.centery
    best_idx = -1
    best_score = float("inf")
    for idx in enabled:
        if idx == current:
            continue
        r = rects[idx]
        dx = float(r.centerx - sx)
        dy = float(r.centery - sy)
        if direction == UIAction.NAV_UP and dy >= -4.0:
            continue
        if direction == UIAction.NAV_DOWN and dy <= 4.0:
            continue
        if direction == UIAction.NAV_LEFT and dx >= -4.0:
            continue
        if direction == UIAction.NAV_RIGHT and dx <= 4.0:
            continue
        # Strongly favor widgets aligned on the primary travel axis
        if direction in (UIAction.NAV_UP, UIAction.NAV_DOWN):
            score = abs(dy) + abs(dx) * 2.4
        else:
            score = abs(dx) + abs(dy) * 2.4
        if score < best_score:
            best_score = score
            best_idx = idx

    if best_idx >= 0:
        return best_idx
    # Wrap cleanly along linear order when reaching an outer edge
    delta = 1 if direction in (UIAction.NAV_DOWN, UIAction.NAV_RIGHT) else -1
    return step_focus_index(current, count, delta, enabled_mask)


# ---------------------------------------------------------------------------
# Grimdark Random Hero Name Generator (Title Screen Mouse / Gamepad Convenience)
# ---------------------------------------------------------------------------

_WARRIOR_NAMES: tuple[str, ...] = (
    "Aldric",
    "Vaelen",
    "Torin",
    "Kaelen",
    "Balthor",
    "Corvus",
    "Roderic",
    "Garrick",
    "Osric",
    "Draven",
    "Fenric",
    "Lucian",
    "Ulric",
    "Dorian",
)

_VALKYRIE_NAMES: tuple[str, ...] = (
    "Morrigan",
    "Isolde",
    "Freya",
    "Rowena",
    "Ysabel",
    "Astrid",
    "Seraphina",
    "Brenna",
    "Valera",
    "Elara",
    "Katrin",
    "Ravenna",
    "Sigrid",
    "Sable",
)


def pick_random_hero_name(build: str = "warrior", *, exclude: str = "") -> str:
    """Return a grimdark fantasy hero name matched to `build`, never repeating `exclude`."""
    pool = _VALKYRIE_NAMES if build == "valkyrie" else _WARRIOR_NAMES
    choices = [n for n in pool if n.lower() != exclude.strip().lower()]
    if not choices:
        choices = list(pool)
    return random.choice(choices)
