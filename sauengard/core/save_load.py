"""Cross-platform JSON save & load manager for Sauengard.

Replaces the fragile pickle format with clean, human-readable JSON files
under `saves/<safe_name>.json` storing the character, allies, world seed,
explored fog-of-war tiles, cleared OSR rooms, and campaign flags.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from sauengard.core.data_loader import get_save_directory
from sauengard.core.models import PlayerState


def sanitize_save_name(name: str) -> str:
    """Convert a character name into a safe cross-platform filename stem."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")
    return cleaned or "hero"


def save_path_for(name: str, save_dir: Path | None = None) -> Path:
    directory = save_dir or get_save_directory()
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{sanitize_save_name(name)}.json"


def save_game(player: PlayerState, save_dir: Path | None = None) -> Path:
    """Write player and campaign state atomically to a JSON save file."""
    target = save_path_for(player.name, save_dir=save_dir)
    tmp = target.with_suffix(".json.tmp")
    payload = json.dumps(player.to_dict(), indent=2) + "\n"
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(target)
    return target


def load_game(path: Path) -> PlayerState:
    """Load and validate a PlayerState from a JSON save file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "name" not in raw:
        raise ValueError(f"Invalid Sauengard save file: {path.name}")
    return PlayerState.from_dict(raw)


def list_saves(save_dir: Path | None = None) -> list[dict[str, str | int]]:
    """Return metadata summaries for all valid JSON saves found on disk."""
    directory = save_dir or get_save_directory()
    if not directory.exists():
        return []
    entries: list[dict[str, str | int]] = []
    for path in sorted(directory.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            entries.append(
                {
                    "path": str(path),
                    "filename": path.name,
                    "name": str(raw["name"]),
                    "level": int(raw.get("level", 1)),
                    "dungeon_level": int(raw.get("dungeon_level", 1)),
                    "gold": int(raw.get("gold", 0)),
                }
            )
        except (OSError, ValueError, KeyError):
            continue
    return entries
