"""Pathlib-based loader for all extensible JSON data and text lore files.

Everything lives under `<repo_root>/data/` and `<repo_root>/text/`.
Because paths are resolved cleanly through pathlib (and handle PyInstaller
`_MEIPASS` bundles), Sauengard works identically on Windows, Linux, and OpenBSD.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sauengard.core.town import TownMap


def get_project_root() -> Path:
    """Return the root directory containing data/, text/, sound/, and assets/."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    # sauengard/core/data_loader.py -> parents[2] is the repo root
    return Path(__file__).resolve().parents[2]


def get_save_directory() -> Path:
    """Return a cross-platform directory for JSON save files."""
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else get_project_root()
    save_dir = base / "saves"
    save_dir.mkdir(parents=True, exist_ok=True)
    return save_dir


@dataclass
class GameData:
    """Read-only container holding all loaded JSON registries and lore lookup."""

    root: Path
    rules: dict[str, Any]
    monsters_data: dict[str, Any]
    items_data: dict[str, Any]
    spells_data: dict[str, Any]
    biomes_data: dict[str, Any]
    lore_data: dict[str, Any]
    encounter_phrases: dict[str, Any]
    bestiary_notes: dict[str, Any]
    towns_data: dict[str, dict[str, Any]] = field(default_factory=dict)
    bounties_data: dict[str, Any] = field(default_factory=dict)
    affixes_data: dict[str, Any] = field(default_factory=dict)

    @property
    def weapon_prefixes(self) -> dict[str, dict[str, Any]]:
        raw = self.affixes_data.get("weapon_prefixes", {})
        return raw if isinstance(raw, dict) else {}

    @property
    def weapon_suffixes(self) -> dict[str, dict[str, Any]]:
        raw = self.affixes_data.get("weapon_suffixes", {})
        return raw if isinstance(raw, dict) else {}

    @property
    def bounties(self) -> list[dict[str, Any]]:
        raw = self.bounties_data.get("bounties", [])
        return list(raw) if isinstance(raw, list) else []

    @property
    def monsters(self) -> dict[str, dict[str, Any]]:
        return self.monsters_data["monsters"]

    @property
    def items(self) -> dict[str, dict[str, Any]]:
        return self.items_data["items"]

    @property
    def spells_by_id(self) -> dict[str, dict[str, Any]]:
        return {s["id"]: s for s in self.spells_data["player_spells"]}

    @property
    def spells_by_tier(self) -> dict[int, list[dict[str, Any]]]:
        grouped: dict[int, list[dict[str, Any]]] = {t: [] for t in range(1, 7)}
        for sp in self.spells_data["player_spells"]:
            grouped.setdefault(int(sp["tier"]), []).append(sp)
        for tier_list in grouped.values():
            tier_list.sort(key=lambda s: int(s["slot"]))
        return grouped

    def biome_for_floor(self, floor_num: int, *, in_pit: bool = False) -> tuple[str, dict[str, Any]]:
        """Look up the biome ID and config dict for a given dungeon floor."""
        biomes = self.biomes_data["biomes"]
        if in_pit:
            return "pit", biomes["pit"]
        for biome_id, cfg in biomes.items():
            if biome_id == "pit":
                continue
            if int(cfg["floor_min"]) <= floor_num <= int(cfg["floor_max"]):
                return biome_id, cfg
        return "catacombs", biomes["catacombs"]

    def handcrafted_dungeon(self, floor_num: int) -> dict[str, Any] | None:
        """Load `data/dungeons/level_XX.json` if a handcrafted floor exists."""
        path = self.root / "data" / "dungeons" / f"level_{floor_num:02d}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def town(self, town_id: str = "fieldenberg") -> TownMap:
        """Construct a fresh TownMap instance for `town_id` (extensible via data/towns/*.json)."""
        raw = self.towns_data.get(town_id) or self.towns_data.get("fieldenberg")
        if raw is None:
            path = self.root / "data" / "towns" / f"{town_id}.json"
            raw = json.loads(path.read_text(encoding="utf-8"))
        return TownMap.from_dict(raw)

    def read_lore_file(self, filename: str) -> str:
        """Read a plain text lore/cutscene file from `text/`."""
        path = self.root / "text" / filename
        if not path.exists():
            return f"[Missing lore file: {filename}]"
        return path.read_text(encoding="utf-8", errors="replace").strip()

    def level_row_for_xp(self, xp: int) -> dict[str, Any]:
        """Return the highest level_table row (or endless extrapolated row past Lv 30) whose min_xp <= xp."""
        table = self.rules["level_table"]
        best = table[0]
        for row in table:
            if xp >= int(row["min_xp"]):
                best = row
        last = table[-1]
        if xp >= int(last["min_xp"]):
            lvl = int(last["level"])
            while True:
                nxt = self.level_row(lvl + 1)
                if xp < int(nxt["min_xp"]):
                    break
                best = nxt
                lvl += 1
        return best

    def level_row(self, level: int) -> dict[str, Any]:
        """Return the level_table row for any level >= 1, extrapolating smoothly past Level 30."""
        table = self.rules["level_table"]
        lvl = max(1, int(level))
        if lvl <= len(table):
            return table[lvl - 1]
        last = table[-1]
        base_lvl = int(last["level"])
        extra = lvl - base_lvl
        # Smooth quadratic XP cadence matching endless Shattered Depths scaling (185k + 20k per level past 30)
        min_xp = int(last["min_xp"]) + extra * 185_000 + (extra * (extra - 1) // 2) * 20_000
        return {
            "level": lvl,
            "min_xp": min_xp,
            "quantum_level": int(last["quantum_level"]),
            "max_qu": int(last["max_qu"]) + extra * 5,
            "acumen": int(last["acumen"]) + (extra // 4),
        }


_CACHED_DATA: GameData | None = None


def load_game_data(root: Path | None = None, *, force_reload: bool = False) -> GameData:
    """Load and cache all JSON registries from `data/`."""
    global _CACHED_DATA
    if _CACHED_DATA is not None and not force_reload and root is None:
        return _CACHED_DATA

    base = root or get_project_root()
    data_dir = base / "data"

    def _read_json(name: str, *, optional: bool = False) -> dict[str, Any]:
        path = data_dir / name
        if optional and not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    towns_data: dict[str, dict[str, Any]] = {}
    towns_dir = data_dir / "towns"
    if towns_dir.is_dir():
        for p in sorted(towns_dir.glob("*.json")):
            raw = json.loads(p.read_text(encoding="utf-8"))
            tid = str(raw.get("id") or p.stem)
            towns_data[tid] = raw

    loaded = GameData(
        root=base,
        rules=_read_json("rules.json"),
        monsters_data=_read_json("monsters.json"),
        items_data=_read_json("items.json"),
        spells_data=_read_json("spells.json"),
        biomes_data=_read_json("biomes.json"),
        lore_data=_read_json("lore_events.json"),
        encounter_phrases=_read_json("encounter_phrases.json"),
        bestiary_notes=_read_json("bestiary_notes.json", optional=True),
        towns_data=towns_data,
        bounties_data=_read_json("bounties.json", optional=True),
        affixes_data=_read_json("affixes.json", optional=True),
    )
    if root is None:
        _CACHED_DATA = loaded
    return loaded
