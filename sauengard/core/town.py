"""Extensible, pure-Python data-driven Town Map model & 8-way navigation for Sauengard.

Design principles:
- Zero I/O in core: `TownMap.from_dict(raw)` parses JSON data loaded by `GameData`.
- Extensible by construction: adding a new building (Guild Hall, Chapel, Stash, etc.),
  outdoor NPC, interactive landmark, or an entirely new town requires only adding an
  entry to `data/towns/<town_id>.json` and an asset in `assets/manifest.json` — zero
  hardcoded coordinates or geometry in engine or renderer code.
- Reuses Sauengard's exact 8-way movement rules (strict no-corner-cutting across solid
  footprints) and deterministic A* pathfinding for Diablo-1 Tristram-style click-to-door
  navigation.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from typing import Any


CARDINAL_DIRS: tuple[tuple[str, int, int], ...] = (
    ("n", 0, -1),
    ("s", 0, 1),
    ("w", -1, 0),
    ("e", 1, 0),
)

DIAGONAL_DIRS: tuple[tuple[str, int, int], ...] = (
    ("ne", 1, -1),
    ("nw", -1, -1),
    ("se", 1, 1),
    ("sw", -1, 1),
)

ALL_DIRS: tuple[tuple[str, int, int], ...] = CARDINAL_DIRS + DIAGONAL_DIRS


@dataclass(frozen=True)
class TownBuilding:
    """One interactive building or exterior landmark structure inside a town."""

    id: str
    name: str
    subtitle: str
    sprite: str
    action: str  # e.g. "tavern", "blacksmith", "chemist", "dungeon", "cairn", "well", or future plugin action
    x: int  # Top-left footprint tile X
    y: int  # Top-left footprint tile Y
    w: int  # Footprint width in tiles (collision)
    h: int  # Footprint height in tiles (collision)
    door_tiles: tuple[tuple[int, int], ...]
    exit_tile: tuple[int, int]  # Safe tile where the hero stands upon leaving this building
    accent_rgb: tuple[int, int, int] = (212, 174, 96)
    light_rgb: tuple[int, int, int] | None = None
    light_offset_tiles: tuple[float, float] = (0.5, 0.85)
    render_scale: float = 1.0
    render_offset_y_px: int = 0
    chimney_offset_tiles: tuple[float, float] | None = None
    enter_sfx: str = ""
    ambient_sfx: str = ""
    unlock_stairway_level: int = 0  # 0 = always visible; >0 = hidden until that floor's town_staircase is used

    def is_unlocked(self, unlocked_stairways: Any = None) -> bool:
        """Return True when this structure is visible & interactive in town."""
        if self.unlock_stairway_level <= 0:
            return True
        if not unlocked_stairways:
            return False
        return self.unlock_stairway_level in unlocked_stairways

    def contains_footprint(self, tx: int, ty: int) -> bool:
        return self.x <= tx < self.x + self.w and self.y <= ty < self.y + self.h

    def contains_visual_bounds(self, tx: int, ty: int) -> bool:
        """Slightly expanded roof hit-box (1 tile upward) so clicking a building's roof walks to its door."""
        return self.x <= tx < self.x + self.w and (self.y - 1) <= ty < self.y + self.h

    @property
    def sort_y(self) -> float:
        return float(self.y + self.h - 1)

    @property
    def primary_door(self) -> tuple[int, int]:
        return self.door_tiles[0] if self.door_tiles else self.exit_tile

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TownBuilding":
        """Parse a building definition from town JSON data."""
        doors = tuple((int(pt[0]), int(pt[1])) for pt in raw.get("door_tiles", []))
        ex_raw = raw.get("exit_tile") or (doors[0] if doors else [raw["x"], raw["y"] + raw["h"]])
        light_raw = raw.get("light_rgb")
        chim_raw = raw.get("chimney_offset_tiles")
        return cls(
            id=str(raw["id"]),
            name=str(raw["name"]),
            subtitle=str(raw.get("subtitle", "")),
            sprite=str(raw["sprite"]),
            action=str(raw["action"]),
            x=int(raw["x"]),
            y=int(raw["y"]),
            w=int(raw["w"]),
            h=int(raw["h"]),
            door_tiles=doors,
            exit_tile=(int(ex_raw[0]), int(ex_raw[1])),
            accent_rgb=tuple(int(c) for c in raw.get("accent_rgb", [212, 174, 96])),  # type: ignore[arg-type]
            light_rgb=tuple(int(c) for c in light_raw) if light_raw else None,  # type: ignore[arg-type]
            light_offset_tiles=(
                float(raw.get("light_offset_tiles", [0.5, 0.85])[0]),
                float(raw.get("light_offset_tiles", [0.5, 0.85])[1]),
            ),
            render_scale=float(raw.get("render_scale", 1.0)),
            render_offset_y_px=int(raw.get("render_offset_y_px", 0)),
            chimney_offset_tiles=(float(chim_raw[0]), float(chim_raw[1])) if chim_raw else None,
            enter_sfx=str(raw.get("enter_sfx", "")),
            ambient_sfx=str(raw.get("ambient_sfx", "")),
            unlock_stairway_level=int(raw.get("unlock_stairway_level", 0)),
        )


@dataclass(frozen=True)
class TownNPC:
    """An outdoor NPC standing in town (clicking or approaching triggers their building/dialogue action)."""

    id: str
    name: str
    title: str
    sprite: str
    x: int
    y: int
    action: str
    talk_tiles: tuple[tuple[int, int], ...]
    facing_left: bool = False
    accent_rgb: tuple[int, int, int] = (212, 174, 96)
    barks: dict[str, tuple[str, ...]] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TownNPC":
        """Parse an outdoor town NPC record (including contextual ambient barks) from JSON."""
        tt = tuple((int(pt[0]), int(pt[1])) for pt in raw.get("talk_tiles", []))
        raw_barks = raw.get("barks", {})
        parsed_barks: dict[str, tuple[str, ...]] = {}
        if isinstance(raw_barks, dict):
            for cat, lines in raw_barks.items():
                if isinstance(lines, list) and lines:
                    parsed_barks[str(cat)] = tuple(str(s) for s in lines)
        return cls(
            id=str(raw["id"]),
            name=str(raw["name"]),
            title=str(raw.get("title", "")),
            sprite=str(raw["sprite"]),
            x=int(raw["x"]),
            y=int(raw["y"]),
            action=str(raw["action"]),
            talk_tiles=tt,
            facing_left=bool(raw.get("facing_left", False)),
            accent_rgb=tuple(int(c) for c in raw.get("accent_rgb", [212, 174, 96])),  # type: ignore[arg-type]
            barks=parsed_barks,
        )


@dataclass(frozen=True)
class TownCritter:
    """Ambient living wildlife in town (tavern hound, perched ravens, etc.) — 100% data-driven."""

    id: str
    kind: str  # "hound", "raven", etc.
    name: str
    subtitle: str
    sprite: str
    x: int
    y: int
    min_depth: int = 1
    blocking: bool = False
    facing_left: bool = False
    scale: float = 1.0
    offset_px: tuple[int, int] = (0, 0)
    react_sfx: str = ""
    interact_sfx: str = ""
    interact_lines: tuple[str, ...] = ()
    bark_lines: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TownCritter":
        """Parse an ambient town critter record from JSON."""
        off = raw.get("offset_px", [0, 0])
        return cls(
            id=str(raw["id"]),
            kind=str(raw.get("kind", "critter")),
            name=str(raw["name"]),
            subtitle=str(raw.get("subtitle", "")),
            sprite=str(raw["sprite"]),
            x=int(raw["x"]),
            y=int(raw["y"]),
            min_depth=int(raw.get("min_depth", 1)),
            blocking=bool(raw.get("blocking", False)),
            facing_left=bool(raw.get("facing_left", False)),
            scale=float(raw.get("scale", 1.0)),
            offset_px=(int(off[0]), int(off[1])),
            react_sfx=str(raw.get("react_sfx", "")),
            interact_sfx=str(raw.get("interact_sfx", "")),
            interact_lines=tuple(str(s) for s in raw.get("interact_lines", [])),
            bark_lines=tuple(str(s) for s in raw.get("bark_lines", [])),
        )


@dataclass(frozen=True)
class TownAllySpot:
    """Data-driven outdoor spot where a recruited companion relaxes while on the surface in town."""

    ally_id: str  # "sikira", "torbron", "magnus", "vozzbozz"
    x: int
    y: int
    facing_dir: str = "s"
    facing_left: bool = False
    subtitle: str = ""
    accent_rgb: tuple[int, int, int] = (212, 174, 96)
    barks: tuple[str, ...] = ()
    chat_lines: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TownAllySpot":
        """Parse a recruited companion's town resting spot from JSON."""
        return cls(
            ally_id=str(raw["ally_id"]),
            x=int(raw["x"]),
            y=int(raw["y"]),
            facing_dir=str(raw.get("facing_dir", "s")),
            facing_left=bool(raw.get("facing_left", False)),
            subtitle=str(raw.get("subtitle", "")),
            accent_rgb=tuple(int(c) for c in raw.get("accent_rgb", [212, 174, 96])),  # type: ignore[arg-type]
            barks=tuple(str(s) for s in raw.get("barks", [])),
            chat_lines=tuple(str(s) for s in raw.get("chat_lines", [])),
        )


@dataclass(frozen=True)
class TownProp:
    """Decorative or light-emitting outdoor prop (pine trees, street lanterns, fire braziers, mountain cliffs, etc.)."""

    kind: str  # "pine", "lantern", "brazier", "mountain_peak", "cliff_flank"
    x: int
    y: int
    blocking: bool = True
    scale: float = 1.0
    flip_x: bool = False

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TownProp":
        return cls(
            kind=str(raw["kind"]),
            x=int(raw["x"]),
            y=int(raw["y"]),
            blocking=bool(raw.get("blocking", True)),
            scale=float(raw.get("scale", 1.0)),
            flip_x=bool(raw.get("flip_x", False)),
        )


@dataclass
class TownMap:
    """Complete data-driven walkable town map (Fieldenberg and any future towns)."""

    id: str
    name: str
    subtitle: str
    width: int
    height: int
    terrain: list[str]  # Rows of tile chars: '.' cobble, ',' mossy grass, '#' cliff/trees boundary, 's' plaza stone
    spawn_tile: tuple[int, int]
    portal_tile: tuple[int, int]
    portal_return_tile: tuple[int, int]
    buildings: list[TownBuilding] = field(default_factory=list)
    npcs: list[TownNPC] = field(default_factory=list)
    props: list[TownProp] = field(default_factory=list)
    critters: list[TownCritter] = field(default_factory=list)
    ally_spots: dict[str, TownAllySpot] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._blocked: set[tuple[int, int]] = set()
        for y in range(self.height):
            row = self.terrain[y] if y < len(self.terrain) else ""
            for x in range(self.width):
                ch = row[x] if x < len(row) else "#"
                if ch == "#":
                    self._blocked.add((x, y))
        for b in self.buildings:
            for by in range(b.y, b.y + b.h):
                for bx in range(b.x, b.x + b.w):
                    self._blocked.add((bx, by))
        for npc in self.npcs:
            self._blocked.add((npc.x, npc.y))
        for pr in self.props:
            if pr.blocking:
                self._blocked.add((pr.x, pr.y))
        for cr in self.critters:
            if cr.blocking:
                self._blocked.add((cr.x, cr.y))
        # Door tiles, spawn tile, and portal tiles are ALWAYS guaranteed walkable
        self._blocked.discard(self.spawn_tile)
        self._blocked.discard(self.portal_tile)
        self._blocked.discard(self.portal_return_tile)
        for b in self.buildings:
            for dt in b.door_tiles:
                self._blocked.discard(dt)
            self._blocked.discard(b.exit_tile)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TownMap":
        """Construct a complete navigable `TownMap` with buildings, NPCs, props, critters, and ally spots."""
        terrain = [str(r) for r in raw["terrain"]]
        h = len(terrain)
        w = max((len(r) for r in terrain), default=0)
        sp = raw["spawn_tile"]
        pt = raw["portal_tile"]
        pr = raw.get("portal_return_tile", sp)
        spots_raw = raw.get("ally_spots", [])
        spots: dict[str, TownAllySpot] = {}
        for item in spots_raw:
            sp_obj = TownAllySpot.from_dict(item)
            spots[sp_obj.ally_id] = sp_obj
        return cls(
            id=str(raw["id"]),
            name=str(raw["name"]),
            subtitle=str(raw.get("subtitle", "")),
            width=w,
            height=h,
            terrain=terrain,
            spawn_tile=(int(sp[0]), int(sp[1])),
            portal_tile=(int(pt[0]), int(pt[1])),
            portal_return_tile=(int(pr[0]), int(pr[1])),
            buildings=[TownBuilding.from_dict(b) for b in raw.get("buildings", [])],
            npcs=[TownNPC.from_dict(n) for n in raw.get("npcs", [])],
            props=[TownProp.from_dict(p) for p in raw.get("props", [])],
            critters=[TownCritter.from_dict(c) for c in raw.get("critters", [])],
            ally_spots=spots,
        )

    def ally_spot(self, ally_id: str) -> TownAllySpot | None:
        return self.ally_spots.get(ally_id)

    def nearest_adjacent_tile(self, tx: int, ty: int, origin: tuple[int, int]) -> tuple[int, int]:
        """Return the closest walkable tile adjacent to `(tx, ty)` (for chatting with a relaxing companion)."""
        valid = []
        for _, dx, dy in ALL_DIRS:
            cand = (tx + dx, ty + dy)
            if self.is_walkable(cand[0], cand[1]):
                valid.append(cand)
        if not valid:
            return self.spawn_tile
        return min(valid, key=lambda t: abs(t[0] - origin[0]) + abs(t[1] - origin[1]))

    def active_critters(self, depth: int = 1) -> list[TownCritter]:
        """Return wildlife present in town at the hero's current deepest/active dungeon level."""
        return [c for c in self.critters if depth >= c.min_depth]

    def critter_by_id(self, cid: str) -> TownCritter | None:
        for c in self.critters:
            if c.id == cid:
                return c
        return None

    def nearest_critter_tile(self, critter: TownCritter, origin: tuple[int, int]) -> tuple[int, int]:
        if self.is_walkable(critter.x, critter.y):
            return (critter.x, critter.y)
        return self.nearest_adjacent_tile(critter.x, critter.y, origin)

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def terrain_at(self, x: int, y: int) -> str:
        if not self.in_bounds(x, y):
            return "#"
        row = self.terrain[y]
        return row[x] if x < len(row) else "#"

    def is_walkable(self, x: int, y: int) -> bool:
        return self.in_bounds(x, y) and (x, y) not in self._blocked

    def can_step(self, x: int, y: int, dx: int, dy: int) -> bool:
        nx, ny = x + dx, y + dy
        if not self.is_walkable(nx, ny):
            return False
        if dx != 0 and dy != 0:
            return self.is_walkable(x + dx, y) and self.is_walkable(x, y + dy)
        return True

    def building_by_id(self, bid: str) -> TownBuilding | None:
        for b in self.buildings:
            if b.id == bid:
                return b
        return None

    def building_by_action(self, action: str) -> TownBuilding | None:
        for b in self.buildings:
            if b.action == action:
                return b
        return None

    def door_building_at(self, x: int, y: int, *, unlocked_stairways: Any = None) -> TownBuilding | None:
        """Return the building whose interactive door threshold includes `(x, y)`."""
        for b in self.buildings:
            if not b.is_unlocked(unlocked_stairways):
                continue
            if (x, y) in b.door_tiles:
                return b
        return None

    def building_at_click(self, x: int, y: int, *, unlocked_stairways: Any = None) -> TownBuilding | None:
        """Return a building if `(x, y)` hits its door, footprint, or overhanging roof."""
        for b in self.buildings:
            if not b.is_unlocked(unlocked_stairways):
                continue
            if (x, y) in b.door_tiles or b.contains_visual_bounds(x, y):
                return b
        return None

    def npc_at_click(self, x: int, y: int) -> TownNPC | None:
        for npc in self.npcs:
            if (npc.x, npc.y) == (x, y):
                return npc
        return None

    def nearest_walkable_door(self, building: TownBuilding, origin: tuple[int, int]) -> tuple[int, int]:
        """Choose the closest walkable door tile of `building` to `origin`."""
        valid = [t for t in building.door_tiles if self.is_walkable(t[0], t[1])]
        if not valid:
            return building.exit_tile
        return min(valid, key=lambda t: abs(t[0] - origin[0]) + abs(t[1] - origin[1]))

    def nearest_talk_tile(self, npc: TownNPC, origin: tuple[int, int]) -> tuple[int, int]:
        """Choose the closest walkable conversation tile beside `npc` (falling back to adjacent tiles)."""
        valid = [t for t in npc.talk_tiles if self.is_walkable(t[0], t[1])]
        if not valid:
            for _, dx, dy in ALL_DIRS:
                cand = (npc.x + dx, npc.y + dy)
                if self.is_walkable(cand[0], cand[1]):
                    valid.append(cand)
        if not valid:
            return self.spawn_tile
        return min(valid, key=lambda t: abs(t[0] - origin[0]) + abs(t[1] - origin[1]))

    def describe_tile(
        self,
        x: int,
        y: int,
        *,
        portal_active: bool = False,
        unlocked_stairways: Any = None,
    ) -> str:
        """Generate atmospheric prose for the hero's current spot in Fieldenberg."""
        b = self.door_building_at(x, y, unlocked_stairways=unlocked_stairways)
        if b is not None:
            return f"[{self.name}] Standing before {b.name} — {b.subtitle}."
        if portal_active and abs(x - self.portal_tile[0]) <= 1 and abs(y - self.portal_tile[1]) <= 1:
            return f"[{self.name}] A roaring blue Town Portal shimmers over the ancient plaza stones, waiting to carry you back below."
        for bld in self.buildings:
            if not bld.is_unlocked(unlocked_stairways):
                continue
            cx = bld.x + bld.w / 2.0
            cy = bld.y + bld.h / 2.0
            if math.hypot(x - cx, y - cy) <= 3.3:
                return f"[{self.name}] Damp cobblestones wind past {bld.name}. {self.subtitle}"
        return f"[{self.name}] {self.subtitle} Walk to a doorway or click any building to enter."


def find_town_path_8way(
    town: TownMap,
    start: tuple[int, int],
    goal: tuple[int, int],
) -> list[tuple[str, int, int]]:
    """8-way A* pathfinder across `town` returning `[(dir, x, y), ...]`."""
    if start == goal or not town.is_walkable(goal[0], goal[1]):
        return []

    def _h(a: tuple[int, int], b: tuple[int, int]) -> float:
        dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
        return max(dx, dy) + (math.sqrt(2.0) - 1.0) * min(dx, dy)

    open_heap: list[tuple[float, float, tuple[int, int]]] = [(_h(start, goal), 0.0, start)]
    came_from: dict[tuple[int, int], tuple[tuple[int, int], str]] = {}
    g_score: dict[tuple[int, int], float] = {start: 0.0}

    while open_heap:
        _, cur_g, cur = heapq.heappop(open_heap)
        if cur == goal:
            steps: list[tuple[str, int, int]] = []
            node = cur
            while node in came_from:
                prev, dname = came_from[node]
                steps.append((dname, node[0], node[1]))
                node = prev
            steps.reverse()
            return steps
        if cur_g > g_score.get(cur, 1e18):
            continue
        cx, cy = cur
        for dname, dx, dy in ALL_DIRS:
            if not town.can_step(cx, cy, dx, dy):
                continue
            nxt = (cx + dx, cy + dy)
            step_cost = math.sqrt(2.0) if (dx != 0 and dy != 0) else 1.0
            ng = cur_g + step_cost
            if ng < g_score.get(nxt, 1e18):
                g_score[nxt] = ng
                came_from[nxt] = (cur, dname)
                heapq.heappush(open_heap, (ng + _h(nxt, goal), ng, nxt))
    return []
