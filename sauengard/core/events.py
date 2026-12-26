"""Typed engine events, prompts, and modes shared between core and frontends.

The core engine NEVER prints or reads input directly. Instead, every call to
`GameEngine.step(...)` returns a `StepResult` containing:
- `mode`: current high-level screen/state (Town, Exploring, Combat, Prompt, etc.)
- `events`: ordered list of log entries, audio cues (music/sfx/voice), and combat VFX
- `prompt`: an optional non-blocking choice menu when the game needs player input
- `cutscene`: an optional full-screen lore/portrait cutscene payload
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class GameMode(str, Enum):
    """High-level finite state machine modes for Sauengard."""

    TITLE = "title"
    CHAR_CREATE = "char_create"
    TOWN = "town"
    EXPLORING = "exploring"
    COMBAT = "combat"
    PROMPT = "prompt"
    CUTSCENE = "cutscene"
    GAME_OVER = "game_over"
    VICTORY = "victory"


@dataclass
class LogEvent:
    """A single line emitted to the combat/adventure log."""

    text: str
    category: str = "info"  # info, combat, damage, heal, quantum, status, loot, lore, warning, system


@dataclass
class AudioEvent:
    """Cross-platform audio cue for music, SFX, or future voice acting.

    Channels:
    - 'music': looping background track (replaces currently playing track)
    - 'sfx': one-shot sound effect (gong, hit, spell, portal)
    - 'voice': optional voice-acted line keyed by `track_id` (silently skipped if no file)
    """

    channel: str  # "music" | "sfx" | "voice"
    track_id: str
    loop: bool = False


@dataclass
class CombatFxEvent:
    """Visual feedback hint for the graphical frontend (ignored by CLI)."""

    kind: str  # "damage", "crit", "heal", "spell", "miss", "status", "death"
    target: str  # "player", "monster", "ally:<name>"
    amount: int = 0
    color: tuple[int, int, int] = (220, 220, 220)
    label: str = ""
    source: str = ""  # "player", "monster", "ally:<id>", "trap"
    effect_id: str = ""  # weapon_id, spell_id, or defense kind ("shield_block", "armor_absorb")


@dataclass
class PromptOption:
    """One selectable button/choice inside a PendingPrompt."""

    key: str
    label: str
    enabled: bool = True
    detail: str = ""


@dataclass
class PendingPrompt:
    """Non-blocking interactive choice presented by the engine.

    Frontends render this as a gothic modal (pygame) or numbered/lettered menu
    (CLI) and pass the selected option `key` back via `engine.respond(key)`.
    """

    kind: str  # e.g. "altar", "throne", "fountain", "chest", "equip_sub", "augment", "death_save", "shop_*"
    title: str
    body: str
    options: list[PromptOption] = field(default_factory=list)
    portrait: str = ""
    voice_id: str = ""
    allow_cancel: bool = False
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class CutscenePayload:
    """Full-screen grimdark narrative plate (lore text + portrait + optional voice)."""

    cutscene_id: str
    title: str
    body: str
    portrait: str = ""
    voice_id: str = ""


@dataclass
class StepResult:
    """Return value from every GameEngine command/action."""

    mode: GameMode
    events: list[LogEvent | AudioEvent | CombatFxEvent] = field(default_factory=list)
    prompt: PendingPrompt | None = None
    cutscene: CutscenePayload | None = None
