"""Cross-platform JSON save & load manager for Sauengard.

Replaces the fragile pickle format with clean, human-readable JSON files
under `saves/<safe_name>.json` storing the character, allies, world seed,
explored fog-of-war tiles, cleared OSR rooms, and campaign flags.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from sauengard.core.data_loader import get_save_directory
from sauengard.core.models import PlayerState


SUSPEND_SUFFIX = ".suspend.json"


def sanitize_save_name(name: str) -> str:
    """Convert a character name into a safe cross-platform filename stem."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")
    return cleaned or "hero"


def is_suspend_path(path: Path) -> bool:
    """Return True if `path` is a single-use dungeon suspend file (`*.suspend.json`)."""
    return path.name.endswith(SUSPEND_SUFFIX)


def save_path_for(name: str, save_dir: Path | None = None) -> Path:
    directory = save_dir or get_save_directory()
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{sanitize_save_name(name)}.json"


def suspend_path_for(name: str, save_dir: Path | None = None) -> Path:
    directory = save_dir or get_save_directory()
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{sanitize_save_name(name)}{SUSPEND_SUFFIX}"


def _atomic_write_text(target: Path, payload: str, *, keep_backup: bool = False) -> None:
    """Flush & fsync to a temporary sibling file before atomically replacing `target`."""
    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(payload)
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    if keep_backup and target.is_file():
        bak = target.with_name(target.name + ".bak")
        try:
            shutil.copy2(target, bak)
        except OSError:
            pass
    tmp.replace(target)


def save_game(player: PlayerState, save_dir: Path | None = None) -> Path:
    """Write permanent player + campaign state atomically to JSON and clear any stale suspend file."""
    target = save_path_for(player.name, save_dir=save_dir)
    payload = json.dumps(player.to_dict(), indent=2) + "\n"
    _atomic_write_text(target, payload, keep_backup=True)
    # A permanent Fieldenberg save supersedes any prior mid-delve suspend snapshot
    susp = suspend_path_for(player.name, save_dir=save_dir)
    if susp.exists():
        try:
            susp.unlink()
        except OSError:
            pass
    return target


def save_suspend_game(player: PlayerState, save_dir: Path | None = None) -> Path:
    """Write a single-use dungeon suspend snapshot that auto-deletes the moment it is resumed."""
    target = suspend_path_for(player.name, save_dir=save_dir)
    payload = json.dumps(player.to_dict(), indent=2) + "\n"
    _atomic_write_text(target, payload, keep_backup=False)
    return target


def load_game(path: Path, *, consume_suspend: bool = True) -> PlayerState:
    """Load and validate a PlayerState from a JSON save or one-shot suspend file.

    When loading a `.suspend.json` file with `consume_suspend=True` (the default), the file is
    atomically deleted once parsed so mid-dungeon suspends respect real life without allowing
    save-scumming.
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Corrupted Sauengard save file: {path.name}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
        raise ValueError(f"Invalid Sauengard save file: {path.name}")
    try:
        player = PlayerState.from_dict(raw)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Malformed Sauengard save data in {path.name}: {exc}") from exc
    if consume_suspend and is_suspend_path(path):
        try:
            path.unlink()
        except OSError:
            pass
    return player


def list_saves(save_dir: Path | None = None) -> list[dict[str, str | int | bool]]:
    """Return metadata summaries for all valid saves, prioritizing active one-shot suspend files per hero."""
    directory = save_dir or get_save_directory()
    if not directory.exists():
        return []

    by_stem: dict[str, dict[str, str | int | bool]] = {}

    def _read_entry(path: Path, *, suspended: bool) -> dict[str, str | int | bool] | None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
                return None
            return {
                "path": str(path),
                "filename": path.name,
                "name": str(raw["name"]),
                "level": int(raw.get("level", 1)),
                "dungeon_level": int(raw.get("dungeon_level", 1)),
                "gold": int(raw.get("gold", 0)),
                "in_town": bool(raw.get("in_town", True)),
                "suspended": suspended,
            }
        except (OSError, ValueError, KeyError, TypeError):
            return None

    # First index permanent town saves (`*.json` excluding `*.suspend.json`)
    for path in sorted(directory.glob("*.json")):
        if is_suspend_path(path):
            continue
        entry = _read_entry(path, suspended=False)
        if entry is not None:
            by_stem[path.stem] = entry

    # Overlay active one-shot suspend snapshots (takes precedence until resumed & consumed)
    for path in sorted(directory.glob(f"*{SUSPEND_SUFFIX}")):
        stem = path.name[: -len(SUSPEND_SUFFIX)]
        entry = _read_entry(path, suspended=True)
        if entry is not None:
            by_stem[stem] = entry

    return [by_stem[k] for k in sorted(by_stem.keys())]
