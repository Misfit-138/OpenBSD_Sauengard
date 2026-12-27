"""Dungeon floor loading, seeded procedural generation, OSR room stocking, FOV, and 8-way A*.

Design highlights:
- Handcrafted override: If `data/dungeons/level_XX.json` exists (such as
  Level 20 Long Hallway finale), it is loaded verbatim. Drop in any new
  `level_XX.json` to handcraft additional floors.
- Levels 1-19 use deterministic seeded procedural generation (`world_seed` +
  `floor_num`) tailored to each biome, generating a progressively larger
  dungeon (46x46 on Depth 1 up to 82x82 on Depth 19) in milliseconds and
  guaranteeing 100% connectivity from staircase to exit.
- Classic OSR 1d6 room stocking populates chambers with visible monster lairs,
  interactives, traps/caches, or eerie empty rooms. Cleared rooms stay cleared.
- Movement and A* pathfinding support clean 8-way navigation (N/S/E/W +
  NE/NW/SE/SW) with strict corner-cutting prevention across solid wall corners.
"""

from __future__ import annotations

import heapq
import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from sauengard.core.data_loader import GameData
from sauengard.core.dice import DiceRoller

# 4-way cardinal directions (used for corridor carving, connectivity, and room exit prose)
CARDINAL_DIRS: tuple[tuple[str, int, int], ...] = (
    ("n", 0, -1),
    ("s", 0, 1),
    ("w", -1, 0),
    ("e", 1, 0),
)

# Diagonal compass directions (permitted when both adjacent cardinal flanking tiles are walkable)
DIAGONAL_DIRS: tuple[tuple[str, int, int], ...] = (
    ("ne", 1, -1),
    ("nw", -1, -1),
    ("se", 1, 1),
    ("sw", -1, 1),
)

# Full 8-way compass directions (cardinal + diagonal)
ALL_DIRS: tuple[tuple[str, int, int], ...] = CARDINAL_DIRS + DIAGONAL_DIRS


@dataclass
class Room:
    """A rectangular chamber carved during dungeon generation."""

    room_id: int
    x: int
    y: int
    w: int
    h: int
    stock_type: str = "empty"  # "monster", "special", "trap_or_cache", "empty", "start", "exit"
    has_guardian: bool = False
    guardian_pos: tuple[int, int] | None = None
    guardian_kind: str = "regular"  # "regular", "elite", "legendary"
    has_bonus_chest: bool = False

    @property
    def center(self) -> tuple[int, int]:
        return (self.x + self.w // 2, self.y + self.h // 2)

    def contains(self, px: int, py: int) -> bool:
        return self.x <= px < self.x + self.w and self.y <= py < self.y + self.h

    def intersects(self, other: "Room", pad: int = 1) -> bool:
        return not (
            self.x + self.w + pad <= other.x
            or other.x + other.w + pad <= self.x
            or self.y + self.h + pad <= other.y
            or other.y + other.h + pad <= self.y
        )


@dataclass
class DungeonFloor:
    """Complete walkable map, landmarks, OSR guardians, and biome metadata for one floor."""

    level: int
    biome_id: str
    name: str
    casual_name: str
    intro: str
    width: int
    height: int
    grid: list[list[str]]  # "*" = wall, anything else = walkable
    landmarks: dict[str, tuple[int, int]] = field(default_factory=dict)
    landmark_monsters: dict[str, str] = field(default_factory=dict)
    rooms: list[Room] = field(default_factory=list)
    guardians: dict[tuple[int, int], dict[str, Any]] = field(default_factory=dict)
    is_pit: bool = False
    pit_in_main_grid: bool = False
    handcrafted: bool = False

    @property
    def floor_key(self) -> str:
        """Unique key used to track explored fog and cleared rooms in saves."""
        return f"pit_{self.level}" if self.is_pit else f"level_{self.level}"

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def is_walkable(self, x: int, y: int) -> bool:
        return self.in_bounds(x, y) and self.grid[y][x] != "*"

    def landmark_at(self, x: int, y: int) -> list[str]:
        """Return all landmark names located at tile (x, y)."""
        return [k for k, pos in self.landmarks.items() if pos == (x, y)]

    def room_at(self, x: int, y: int) -> Room | None:
        for room in self.rooms:
            if room.contains(x, y):
                return room
        return None


# ---------------------------------------------------------------------------
# Public Floor Builder (Handcrafted Override + Seeded Procedural Generator)
# ---------------------------------------------------------------------------

def procedural_grid_size(level: int, *, in_pit: bool = False) -> tuple[int, int]:
    """Return progressively larger (width, height) as the player descends deeper.

    Main floors (Levels 1..19): 46x46 on Level 1, growing by +2x+2 every single level
    deeper up to 82x82 on Level 19 (Level 2 = 48x48, Level 10 = 64x64, Level 19 = 82x82).
    Putrid Pits (Levels 1..19): 32x32 below Level 1, growing by +1x+1 per depth up to 50x50.
    """
    lvl = max(1, min(19, int(level)))
    if in_pit:
        side = 32 + (lvl - 1)
        return (side, side)
    side = 46 + (lvl - 1) * 2
    return (side, side)


def build_floor(
    data: GameData,
    level: int,
    world_seed: int,
    *,
    in_pit: bool = False,
    cleared_room_ids: set[int] | None = None,
) -> DungeonFloor:
    """Build (or deterministically reconstruct) a dungeon level or its pit sub-area.

    Levels 1-19 (and their Pit sub-areas) are 100% procedurally generated from
    `world_seed` + `level`, growing progressively larger with each deeper floor.
    Level 20 (`The Long Hallway`) remains handcrafted for Queen Jannbrielle's finale.
    """
    cleared = cleared_room_ids or set()

    # Keep the curated Level 20 finale handcrafted (and allow custom handcrafted floors >= 20)
    if not in_pit and level >= 20:
        hc = data.handcrafted_dungeon(level)
        if hc is not None:
            return _load_handcrafted_floor(data, hc, world_seed, cleared)

    # Seeded procedural generation for Levels 1-19 and all Pits (deterministic per world_seed + floor + pit)
    salt = 900_000 if in_pit else 100_000
    rng = DiceRoller(seed=(world_seed * 7919 + level * 104729 + salt))

    if in_pit:
        return _generate_pit_floor(data, level, rng, cleared)
    return _generate_procedural_floor(data, level, rng, cleared)


def _load_handcrafted_floor(
    data: GameData,
    raw: dict[str, Any],
    world_seed: int,
    cleared: set[int],
) -> DungeonFloor:
    """Load an exact handcrafted floor JSON (e.g., Level 1 Catacombs or Level 20 Long Hallway)."""
    grid = [list(row) for row in raw["grid"]]
    landmarks = {k: (int(v[0]), int(v[1])) for k, v in raw.get("landmarks", {}).items()}
    floor = DungeonFloor(
        level=int(raw["level"]),
        biome_id=str(raw["biome"]),
        name=str(raw["name"]),
        casual_name=str(raw.get("casual_name", "the dungeon")),
        intro=str(raw.get("intro", "")),
        width=int(raw["width"]),
        height=int(raw["height"]),
        grid=grid,
        landmarks=landmarks,
        is_pit=False,
        pit_in_main_grid=bool(raw.get("pit_in_main_grid", False)),
        handcrafted=True,
    )

    # Stock a handful of OSR guardian positions in open chambers on Level 1
    # (Never on Level 20, which has its own curated boss gauntlet!)
    if floor.level == 1:
        rng = DiceRoller(seed=world_seed * 31 + 1)
        # Open 2x2 rooms in original Dungeon1 that don't overlap staircase/exit/Deaf One
        candidate_rooms = [
            Room(1, 10, 2, 2, 2, stock_type="monster"),
            Room(2, 6, 7, 2, 2, stock_type="monster"),
            Room(3, 6, 12, 2, 2, stock_type="monster"),
            Room(4, 3, 14, 2, 3, stock_type="monster"),
        ]
        for rm in candidate_rooms:
            if rm.room_id in cleared:
                rm.stock_type = "empty"
                floor.rooms.append(rm)
                continue
            # 1d6 OSR room stocking (keep guardians off & away from story NPC tiles like Deaf One at 7,14!)
            roll = rng.randint(1, 6)
            if roll <= 3:
                gx, gy = rm.x, rm.y  # top-left corner of room stays clear of corridor choke points
                story_tiles = [
                    pos for k, pos in floor.landmarks.items()
                    if k.startswith("encounter_") or k in ("staircase", "exit")
                ]
                too_close = any(abs(gx - sx) + abs(gy - sy) <= 1 for sx, sy in story_tiles)
                if floor.is_walkable(gx, gy) and not floor.landmark_at(gx, gy) and not too_close:
                    rm.has_guardian = True
                    rm.guardian_pos = (gx, gy)
                    floor.guardians[(gx, gy)] = {
                        "room_id": rm.room_id,
                        "kind": "regular",
                        "monster_id": _pick_guardian_monster_id(data, 1, rng),
                        "bonus_chest": rng.chance(0.5),
                    }
            floor.rooms.append(rm)
    # Deterministic pre-rolled elite & legendary monster_ids so map sprite ALWAYS matches the combat foe!
    boss_rng = DiceRoller(seed=world_seed * 97 + floor.level * 13 + 7)
    for bkey in ("elite_monster", "legendary_monster"):
        if bkey in landmarks:
            floor.landmark_monsters[bkey] = _pick_boss_landmark_monster_id(data, floor.level, boss_rng)
    return floor


def _pick_boss_landmark_monster_id(data: GameData, level: int, rng: DiceRoller) -> str:
    """Choose a real monster_id from the floor's elite/legendary tier so map & combat match 100%."""
    table = data.monsters_data["challenge_table"]
    tier = min(20, max(1, int(level) + 1))
    pool = table.get(str(tier)) or table["1"]
    return str(rng.choice(pool))


def _pick_guardian_monster_id(data: GameData, level: int, rng: DiceRoller) -> str:
    """Choose a real monster_id from the floor's challenge band so map sprites match combat 100%."""
    table = data.monsters_data["challenge_table"]
    center = max(1, min(20, level))
    low = max(1, center - 2) if center > 2 else 1
    tier = rng.randint(low, center)
    pool = table.get(str(tier)) or table["1"]
    return str(rng.choice(pool))


def _generate_procedural_floor(
    data: GameData,
    level: int,
    rng: DiceRoller,
    cleared: set[int],
) -> DungeonFloor:
    """Generate a claustrophobic, connected floor growing larger with each depth (32x32 -> 68x68)."""
    biome_id, biome_cfg = data.biome_for_floor(level, in_pit=False)
    width, height = procedural_grid_size(level, in_pit=False)
    grid = [["*" for _ in range(width)] for _ in range(height)]

    # 1. Carve non-overlapping chambers sized to keep corridors claustrophobic across progressively larger maps
    target_rooms = min(72, max(16, (width * height) // 90))
    rooms: list[Room] = []
    attempts = target_rooms * 18
    for _ in range(attempts):
        if len(rooms) >= target_rooms:
            break
        if biome_cfg["generator"] == "dwarven_halls":
            rw, rh = rng.randint(4, 7), rng.randint(3, 6)
        elif biome_cfg["generator"] == "limestone_caverns":
            rw, rh = rng.randint(3, 6), rng.randint(3, 6)
        else:
            rw, rh = rng.randint(3, 6), rng.randint(3, 6)

        rx = rng.randint(2, width - rw - 3)
        ry = rng.randint(2, height - rh - 3)
        cand = Room(len(rooms) + 1, rx, ry, rw, rh)
        if any(cand.intersects(existing, pad=1) for existing in rooms):
            continue

        # Carve chamber floor
        for yy in range(ry, ry + rh):
            for xx in range(rx, rx + rw):
                grid[yy][xx] = "."

        # Limestone caverns get organic rough edges
        if biome_cfg["generator"] == "limestone_caverns":
            for _ in range(rng.randint(2, 5)):
                cx, cy = rng.randint(rx, rx + rw - 1), rng.randint(ry, ry + rh - 1)
                _, dx, dy = rng.choice(CARDINAL_DIRS)
                nx, ny = cx + dx, cy + dy
                if 1 <= nx < width - 1 and 1 <= ny < height - 1:
                    grid[ny][nx] = "."
        rooms.append(cand)

    # Guarantee at least 4 rooms even on an unlucky roll
    if len(rooms) < 4:
        for idx, (rx, ry) in enumerate([(3, 3), (width - 8, 3), (3, height - 8), (width - 8, height - 8)], start=1):
            rm = Room(idx, rx, ry, 4, 4)
            for yy in range(ry, ry + 4):
                for xx in range(rx, rx + 4):
                    grid[yy][xx] = "."
            rooms.append(rm)

    # 2. Connect every room via Prim's minimum spanning tree (100% connectivity)
    #    plus a few extra loops so exploration feels like a real dungeon, not a single line
    connected = [rooms[0]]
    remaining = rooms[1:]
    while remaining:
        best_pair = None
        best_dist = 10**9
        for a in connected:
            for b in remaining:
                d = abs(a.center[0] - b.center[0]) + abs(a.center[1] - b.center[1])
                if d < best_dist:
                    best_dist = d
                    best_pair = (a, b)
        assert best_pair is not None
        _carve_corridor(grid, best_pair[0].center, best_pair[1].center, rng)
        connected.append(best_pair[1])
        remaining.remove(best_pair[1])

    # Add extra loops for tactical flanking / OSR looping architecture
    extra_loops = max(3, len(rooms) // 4)
    for _ in range(extra_loops):
        a, b = rng.choice(rooms), rng.choice(rooms)
        if a is not b:
            _carve_corridor(grid, a.center, b.center, rng)

    # 3. Pick Start (staircase) and farthest room for Exit
    start_room = rooms[0]
    start_room.stock_type = "start"
    stair_pos = start_room.center
    grid[stair_pos[1]][stair_pos[0]] = "S"

    exit_room = max(
        rooms[1:],
        key=lambda r: abs(r.center[0] - stair_pos[0]) + abs(r.center[1] - stair_pos[1]),
    )
    exit_room.stock_type = "exit"
    exit_pos = exit_room.center
    grid[exit_pos[1]][exit_pos[0]] = "E"

    landmarks: dict[str, tuple[int, int]] = {
        "staircase": stair_pos,
        "exit": exit_pos,
    }

    # 4. Place guaranteed story milestones & core interactives on distinct rooms
    free_rooms = [r for r in rooms if r not in (start_room, exit_room)]
    rng.shuffle(free_rooms)

    def _claim_tile(room: Room, marker: str) -> tuple[int, int]:
        px, py = room.center
        grid[py][px] = marker
        return (px, py)

    milestones = data.lore_data["story_milestones"]
    forced_portals = milestones.get("forced_portal_floors", {})
    if str(level) in forced_portals:
        # Place forced-portal failsafe on the very first corridor/step beside staircase
        for _, dx, dy in CARDINAL_DIRS:
            nx, ny = stair_pos[0] + dx, stair_pos[1] + dy
            if 0 <= nx < width and 0 <= ny < height and grid[ny][nx] != "*":
                landmarks["deaf_one_portal_gate"] = (nx, ny)
                break

    if level == 1 and free_rooms:
        # Place Deaf One in a chamber directly along the shortest path from staircase to exit
        # (so players naturally cross his path early on procedural Level 1; engine also enforces a failsafe at the Exit!)
        tmp_floor = DungeonFloor(
            level=1, biome_id=biome_id, name="", casual_name="", intro="",
            width=width, height=height, grid=grid,
        )
        main_path = find_path_4way(tmp_floor, stair_pos, exit_pos)
        path_rooms = [r for r in free_rooms if any(r.contains(px, py) for px, py in main_path)]
        if path_rooms:
            # Pick an early-to-mid room directly on the main path (~30% from staircase toward exit)
            def _path_idx(rm: Room) -> int:
                for idx, (px, py) in enumerate(main_path):
                    if rm.contains(px, py):
                        return idx
                return 0
            path_rooms.sort(key=_path_idx)
            deaf_room = path_rooms[min(len(path_rooms) - 1, max(0, len(path_rooms) // 3))]
        else:
            target_x = (stair_pos[0] * 2 + exit_pos[0]) // 3
            target_y = (stair_pos[1] * 2 + exit_pos[1]) // 3
            deaf_room = min(free_rooms, key=lambda r: abs(r.center[0] - target_x) + abs(r.center[1] - target_y))
        free_rooms.remove(deaf_room)
        deaf_room.stock_type = "special"
        landmarks["encounter_deaf_one_1"] = _claim_tile(deaf_room, ".")

    if level == int(milestones["sikira_floor"]) and free_rooms:
        # Place Si'Kira on a room near the midpoint between start and exit so players find her
        mid_x = (stair_pos[0] + exit_pos[0]) // 2
        mid_y = (stair_pos[1] + exit_pos[1]) // 2
        sikira_room = min(free_rooms, key=lambda r: abs(r.center[0] - mid_x) + abs(r.center[1] - mid_y))
        free_rooms.remove(sikira_room)
        sikira_room.stock_type = "special"
        landmarks["encounter_sikira"] = _claim_tile(sikira_room, ".")

    # Structural dungeon backbone (always present on their depth tiers)
    backbone_slots: list[tuple[str, str]] = [
        ("treasure_chest", "."),
        ("pit", "P"),
    ]
    if level >= 2:
        backbone_slots.append(("quantum_treasure_chest", "."))
    if level >= 3:
        backbone_slots.append(("elite_monster", "."))
    if level >= 8:
        backbone_slots.append(("legendary_monster", "."))

    for key, marker in backbone_slots:
        if len(free_rooms) <= 2:
            break
        rm = free_rooms.pop()
        rm.stock_type = "special"
        landmarks[key] = _claim_tile(rm, marker)

    # Rotating Telengard Curiosity Budget: draw 3-4 distinct curiosities per floor from a depth- & biome-gated pool
    # so every floor stays unpredictable, fresh, and tightly balanced (zero checklist fatigue or stat bloat!).
    curiosity_pool: list[tuple[str, str, int]] = [
        ("altar", ".", 16),
        ("fountain", "F", 16),
        ("fallen_adventurer", ".", 18),
        ("iron_safe", ".", 15),
    ]
    if level >= 2:
        curiosity_pool.extend([
            ("throne", ".", 13),
            ("quantum_cube", ".", 13),
            ("grey_misty_cube", ".", 14),
            ("scrying_obelisk", ".", 15),
            ("wishing_well", ".", 13),
        ])
    if level >= 5:
        forge_w = 19 if (5 <= level <= 9) else 13  # Dwarven Runic Forges shine in the Abandoned Dwarf Tunnels!
        mirror_w = 17 if level >= 10 else 13      # Black Mirrors grow more frequent in deep Granite Sanctums!
        curiosity_pool.extend([
            ("black_mirror", ".", mirror_w),
            ("runic_forge", ".", forge_w),
        ])

    curiosity_budget = 3 if level == 1 else (3 if rng.chance(0.45) else 4)
    chosen_curiosities: list[tuple[str, str]] = []
    pool_rem = list(curiosity_pool)
    while len(chosen_curiosities) < curiosity_budget and pool_rem and len(free_rooms) > 2:
        total_w = sum(w for _, _, w in pool_rem)
        pick_w = rng.randint(1, total_w)
        acc = 0
        sel_idx = len(pool_rem) - 1
        for i_c, (_ck, _cm, cw) in enumerate(pool_rem):
            acc += cw
            if pick_w <= acc:
                sel_idx = i_c
                break
        ck, cm, _ = pool_rem.pop(sel_idx)
        chosen_curiosities.append((ck, cm))

    for key, marker in chosen_curiosities:
        if len(free_rooms) <= 2:
            break
        rm = free_rooms.pop()
        rm.stock_type = "special"
        landmarks[key] = _claim_tile(rm, marker)

    # Hidden Teleporter (Depth 2+): placed stealthily in a natural corridor/doorway chokepoint
    # (never on start/exit/other landmarks) so players genuinely step onto it organically!
    if level >= 2:
        occupied_pts = set(landmarks.values())
        sx0, sy0 = landmarks["staircase"]
        ex0, ey0 = landmarks["exit"]
        corridor_tiles: list[tuple[int, int]] = []
        for ty in range(2, height - 2):
            for tx in range(2, width - 2):
                if grid[ty][tx] != "." or (tx, ty) in occupied_pts:
                    continue
                if abs(tx - sx0) + abs(ty - sy0) <= 4 or abs(tx - ex0) + abs(ty - ey0) <= 3:
                    continue
                # True corridor / doorway chokepoint: open opposite sides, walls on the perpendicular sides
                n_open = grid[ty - 1][tx] != "#"
                s_open = grid[ty + 1][tx] != "#"
                e_open = grid[ty][tx + 1] != "#"
                w_open = grid[ty][tx - 1] != "#"
                is_ns_hall = n_open and s_open and (not e_open) and (not w_open)
                is_ew_hall = e_open and w_open and (not n_open) and (not s_open)
                if is_ns_hall or is_ew_hall:
                    # Ensure it's not inside the start or exit room rectangle
                    in_reserved = any(
                        r.x <= tx < r.x + r.w and r.y <= ty < r.y + r.h
                        for r in (start_room, exit_room)
                    )
                    if not in_reserved:
                        corridor_tiles.append((tx, ty))
        if corridor_tiles:
            landmarks["teleporter"] = rng.choice(corridor_tiles)
        elif len(free_rooms) > 2:
            tp_rm = free_rooms.pop()
            tp_rm.stock_type = "special"
            landmarks["teleporter"] = _claim_tile(tp_rm, ".")

    # Rare & random ancient escape staircase leading back up to the Town of Fieldenberg!
    # Restricted strictly to Levels 1 and 2 (classic Telengard escalation — deeper levels demand Scrolls of Town Portal).
    if level in (1, 2) and len(free_rooms) > 3 and rng.chance(0.45):
        esc_rm = free_rooms.pop()
        esc_rm.stock_type = "special"
        landmarks["town_staircase"] = _claim_tile(esc_rm, "U")

    landmark_monsters: dict[str, str] = {}
    for bkey in ("elite_monster", "legendary_monster"):
        if bkey in landmarks:
            landmark_monsters[bkey] = _pick_boss_landmark_monster_id(data, level, rng)

    # Teleporter landing & elevator return landing (keep teleporter landing clear of guardians & bosses!)
    teleporter_landing_room: Room | None = None
    if "teleporter" in landmarks:
        tp_pos = landmarks["teleporter"]
        safe_landing_candidates = [
            r for r in free_rooms
            if r is not exit_room and r.center != tp_pos
        ]
        if safe_landing_candidates:
            teleporter_landing_room = rng.choice(safe_landing_candidates)
            free_rooms.remove(teleporter_landing_room)
            teleporter_landing_room.stock_type = "empty"
            landmarks["teleporter_landing"] = teleporter_landing_room.center
        else:
            landing_room = rng.choice([r for r in rooms if r is not exit_room])
            landmarks["teleporter_landing"] = landing_room.center
    if "pit" in landmarks:
        # Elevator returns player to a safe room near start
        landmarks["elevator_landing"] = start_room.center

    # 5. Classic OSR 1d6 Room Stocking for all remaining chambers
    guardians: dict[tuple[int, int], dict[str, Any]] = {}
    stock_table = data.rules["osr_encounters"]["room_stock_table"]
    bonus_chest_prob = float(data.rules["osr_encounters"]["monster_room_treasure_chance"])

    empty_candidates: list[Room] = []
    for rm in free_rooms:
        if rm.room_id in cleared:
            rm.stock_type = "empty"
            continue
        roll_key = str(rng.randint(1, 6))
        stock = stock_table.get(roll_key, "empty")
        rm.stock_type = stock
        if stock == "monster":
            gx, gy = rm.center
            rm.has_guardian = True
            rm.guardian_pos = (gx, gy)
            guardians[(gx, gy)] = {
                "room_id": rm.room_id,
                "kind": "regular",
                "monster_id": _pick_guardian_monster_id(data, level, rng),
                "bonus_chest": rng.chance(bonus_chest_prob),
            }
        elif stock == "trap_or_cache":
            gx, gy = rm.center
            rm.has_guardian = True
            rm.guardian_pos = (gx, gy)
            guardians[(gx, gy)] = {
                "room_id": rm.room_id,
                "kind": "regular",
                "monster_id": _pick_guardian_monster_id(data, level, rng),
                "bonus_chest": True,
            }
        else:
            empty_candidates.append(rm)

    # Guarantee at least 3 stocked guardian chambers on every uncleared procedural floor
    while len(guardians) < 3 and empty_candidates:
        rm = empty_candidates.pop(0)
        gx, gy = rm.center
        rm.stock_type = "monster"
        rm.has_guardian = True
        rm.guardian_pos = (gx, gy)
        guardians[(gx, gy)] = {
            "room_id": rm.room_id,
            "kind": "regular",
            "monster_id": _pick_guardian_monster_id(data, level, rng),
            "bonus_chest": rng.chance(bonus_chest_prob),
        }

    if level == 1:
        intro = (
            "Pressing onward, you soon come to a domed stone vestibule where a wide, crumbling stairway descends into the earth.\n"
            "You descend the steep, crumbling steps, finding yourself in a dense, dark atmosphere more oppressive\n"
            "than any you have ever known. Taking a moment to adjust to the thick gloom, you hear a disturbance\n"
            "from above, as the great doors are slammed and barred shut! As the echoes throughout the emptiness linger,\n"
            "you hear the muffled scraping of a mighty chain being quickly wrestled into place, and finally,\n"
            "locked and released with a thud. Blackness and the stench of filth surround you.\n\n"
            "BEWARE . . .\n\n"
        )
        floor_name = biome_cfg["name"]
    else:
        intro = (
            f"You descend into Level {level} — {biome_cfg['name']}.\n"
            f"Above you, {biome_cfg.get('stairs_up_phrase', 'a torchlit stone stairway climbs upward')}. "
            f"{biome_cfg['corridor_phrase']}\n"
            f"Your torchlight barely pierces the suffocating gloom."
        )
        floor_name = f"{biome_cfg['name']} (Depth {level})"

    return DungeonFloor(
        level=level,
        biome_id=biome_id,
        name=floor_name,
        casual_name=biome_cfg["casual_name"],
        intro=intro,
        width=width,
        height=height,
        grid=grid,
        landmarks=landmarks,
        landmark_monsters=landmark_monsters,
        rooms=rooms,
        guardians=guardians,
        is_pit=False,
        pit_in_main_grid=False,
        handcrafted=False,
    )


def _generate_pit_floor(
    data: GameData,
    level: int,
    rng: DiceRoller,
    cleared: set[int],
) -> DungeonFloor:
    """Generate a sprawling, eerie putrid pit cavern that grows deeper & wider per dungeon level."""
    _, pit_cfg = data.biome_for_floor(level, in_pit=True)
    w, h = procedural_grid_size(level, in_pit=True)
    grid = [["*" for _ in range(w)] for _ in range(h)]

    # Carve organic rough-edged earthy cavities scaled cleanly with pit area
    target_rooms = min(24, max(8, (w * h) // 82))
    rooms: list[Room] = []
    for _ in range(target_rooms * 16):
        if len(rooms) >= target_rooms:
            break
        rw, rh = rng.randint(3, 5), rng.randint(3, 5)
        rx = rng.randint(2, w - rw - 3)
        ry = rng.randint(2, h - rh - 3)
        cand = Room(len(rooms) + 1, rx, ry, rw, rh)
        if any(cand.intersects(ex, pad=1) for ex in rooms):
            continue
        for yy in range(ry, ry + rh):
            for xx in range(rx, rx + rw):
                grid[yy][xx] = "."
        # Organic eroded cavern edges
        for _ in range(rng.randint(2, 5)):
            cx, cy = rng.randint(rx, rx + rw - 1), rng.randint(ry, ry + rh - 1)
            _, dx, dy = rng.choice(CARDINAL_DIRS)
            nx, ny = cx + dx, cy + dy
            if 1 <= nx < w - 1 and 1 <= ny < h - 1:
                grid[ny][nx] = "."
        rooms.append(cand)

    if len(rooms) < 4:
        for idx, (rx, ry) in enumerate([(2, 2), (w - 6, 2), (2, h - 6), (w - 6, h - 6)], start=1):
            rm = Room(idx, rx, ry, 3, 3)
            for yy in range(ry, ry + 3):
                for xx in range(rx, rx + 3):
                    grid[yy][xx] = "."
            rooms.append(rm)

    # Connect all pit chambers via Prim's MST + 2-3 eerie loops
    connected = [rooms[0]]
    remaining = rooms[1:]
    while remaining:
        best_pair = None
        best_dist = 10**9
        for a in connected:
            for b in remaining:
                d = abs(a.center[0] - b.center[0]) + abs(a.center[1] - b.center[1])
                if d < best_dist:
                    best_dist = d
                    best_pair = (a, b)
        assert best_pair is not None
        _carve_corridor(grid, best_pair[0].center, best_pair[1].center, rng)
        connected.append(best_pair[1])
        remaining.remove(best_pair[1])

    for _ in range(max(2, len(rooms) // 4)):
        a, b = rng.choice(rooms), rng.choice(rooms)
        if a is not b:
            _carve_corridor(grid, a.center, b.center, rng)

    start_rm = rooms[0]
    start_rm.stock_type = "start"
    pit_landing = start_rm.center
    elev_rm = max(rooms[1:], key=lambda r: abs(r.center[0] - pit_landing[0]) + abs(r.center[1] - pit_landing[1]))
    elev_rm.stock_type = "exit"
    elevator_pos = elev_rm.center

    free_pit = [r for r in rooms if r not in (start_rm, elev_rm)]
    rng.shuffle(free_pit)
    chest_rm = free_pit.pop() if free_pit else start_rm
    chest_rm.stock_type = "special"
    chest_pos = chest_rm.center

    grid[pit_landing[1]][pit_landing[0]] = "L"
    grid[elevator_pos[1]][elevator_pos[0]] = "^"

    guardians: dict[tuple[int, int], dict[str, Any]] = {}
    for rm in free_pit:
        if rm.room_id in cleared:
            rm.stock_type = "empty"
            continue
        if rng.randint(1, 6) <= 3 or len(guardians) < 2:
            gx, gy = rm.center
            rm.stock_type = "monster"
            rm.has_guardian = True
            rm.guardian_pos = (gx, gy)
            guardians[(gx, gy)] = {
                "room_id": rm.room_id,
                "kind": "regular",
                "monster_id": _pick_guardian_monster_id(data, level, rng),
                "bonus_chest": rng.chance(0.5),
            }

    return DungeonFloor(
        level=level,
        biome_id="pit",
        name=f"The Putrid Pit (Below Level {level})",
        casual_name="the pit",
        intro=pit_cfg["corridor_phrase"],
        width=w,
        height=h,
        grid=grid,
        landmarks={
            "pit_landing": pit_landing,
            "elevator": elevator_pos,
            "treasure_chest": chest_pos,
        },
        rooms=rooms,
        guardians=guardians,
        is_pit=True,
        pit_in_main_grid=False,
        handcrafted=False,
    )


def _carve_corridor(
    grid: list[list[str]],
    start: tuple[int, int],
    end: tuple[int, int],
    rng: DiceRoller,
) -> None:
    """Carve a 1-tile-wide L-shaped cardinal corridor (classic claustrophobic crawl)."""
    x1, y1 = start
    x2, y2 = end
    if rng.chance(0.5):
        # Horizontal first, then vertical
        step_x = 1 if x2 >= x1 else -1
        for x in range(x1, x2 + step_x, step_x):
            grid[y1][x] = "C" if grid[y1][x] == "*" else grid[y1][x]
        step_y = 1 if y2 >= y1 else -1
        for y in range(y1, y2 + step_y, step_y):
            grid[y][x2] = "C" if grid[y][x2] == "*" else grid[y][x2]
    else:
        # Vertical first, then horizontal
        step_y = 1 if y2 >= y1 else -1
        for y in range(y1, y2 + step_y, step_y):
            grid[y][x1] = "C" if grid[y][x1] == "*" else grid[y][x1]
        step_x = 1 if x2 >= x1 else -1
        for x in range(x1, x2 + step_x, step_x):
            grid[y2][x] = "C" if grid[y2][x] == "*" else grid[y2][x]


# ---------------------------------------------------------------------------
# 8-Way & 4-Way A* Pathfinding (With Strict No-Corner-Cutting on Diagonals!)
# ---------------------------------------------------------------------------

def can_step_diagonal(floor: DungeonFloor, x: int, y: int, dx: int, dy: int) -> bool:
    """Return True if stepping from (x, y) by (dx, dy) is walkable without corner-cutting.

    Cardinal moves simply require `(x + dx, y + dy)` to be walkable.
    Diagonal moves (`dx != 0` and `dy != 0`) additionally require BOTH flanking
    cardinal tiles `(x + dx, y)` and `(x, y + dy)` to be walkable so neither the
    hero nor monsters can squeeze diagonally through solid stone wall corners.
    """
    nx, ny = x + dx, y + dy
    if not floor.is_walkable(nx, ny):
        return False
    if dx != 0 and dy != 0:
        return floor.is_walkable(x + dx, y) and floor.is_walkable(x, y + dy)
    return True


def find_path_8way(
    floor: DungeonFloor,
    start: tuple[int, int],
    goal: tuple[int, int],
    *,
    explored_only: set[tuple[int, int]] | None = None,
) -> list[tuple[int, int]]:
    """Compute shortest 8-way (N/S/E/W + NE/NW/SE/SW) A* path from start to goal.

    Uses exact integer octile costs (10 orthogonal, 14 diagonal) and enforces
    `can_step_diagonal` so paths glide cleanly across open rooms without ever
    clipping through solid wall corners.
    """
    if start == goal or not floor.is_walkable(goal[0], goal[1]):
        return []
    if explored_only is not None and goal not in explored_only:
        return []

    open_heap: list[tuple[int, int, tuple[int, int]]] = []
    heapq.heappush(open_heap, (0, 0, start))
    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    g_score: dict[tuple[int, int], int] = {start: 0}

    while open_heap:
        _, g, current = heapq.heappop(open_heap)
        if current == goal:
            path: list[tuple[int, int]] = []
            node = goal
            while node != start:
                path.append(node)
                node = came_from[node]
            path.reverse()
            return path

        if g > g_score.get(current, 10**9):
            continue

        cx, cy = current
        for _, dx, dy in ALL_DIRS:
            if not can_step_diagonal(floor, cx, cy, dx, dy):
                continue
            nx, ny = cx + dx, cy + dy
            nxt = (nx, ny)
            if explored_only is not None and nxt not in explored_only and nxt != goal:
                continue
            step_cost = 14 if (dx != 0 and dy != 0) else 10
            tentative_g = g + step_cost
            if tentative_g < g_score.get(nxt, 10**9):
                came_from[nxt] = current
                g_score[nxt] = tentative_g
                adx = abs(goal[0] - nx)
                ady = abs(goal[1] - ny)
                h = 10 * max(adx, ady) + 4 * min(adx, ady)
                heapq.heappush(open_heap, (tentative_g + h, tentative_g, nxt))

    return []


def find_path_4way(
    floor: DungeonFloor,
    start: tuple[int, int],
    goal: tuple[int, int],
    *,
    explored_only: set[tuple[int, int]] | None = None,
) -> list[tuple[int, int]]:
    """Compute shortest strictly 4-way (N/S/E/W) path from start to goal.

    Returns the list of tile coordinates AFTER `start` up to and including `goal`,
    or an empty list if unreachable.
    """
    if start == goal or not floor.is_walkable(goal[0], goal[1]):
        return []
    if explored_only is not None and goal not in explored_only:
        return []

    open_heap: list[tuple[int, int, tuple[int, int]]] = []
    heapq.heappush(open_heap, (0, 0, start))
    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    g_score: dict[tuple[int, int], int] = {start: 0}

    while open_heap:
        _, g, current = heapq.heappop(open_heap)
        if current == goal:
            path: list[tuple[int, int]] = []
            node = goal
            while node != start:
                path.append(node)
                node = came_from[node]
            path.reverse()
            return path

        if g > g_score.get(current, 10**9):
            continue

        cx, cy = current
        for _, dx, dy in CARDINAL_DIRS:
            nx, ny = cx + dx, cy + dy
            if not floor.is_walkable(nx, ny):
                continue
            nxt = (nx, ny)
            if explored_only is not None and nxt not in explored_only and nxt != goal:
                continue
            tentative_g = g + 1
            if tentative_g < g_score.get(nxt, 10**9):
                came_from[nxt] = current
                g_score[nxt] = tentative_g
                h = abs(goal[0] - nx) + abs(goal[1] - ny)
                heapq.heappush(open_heap, (tentative_g + h, tentative_g, nxt))

    return []


# ---------------------------------------------------------------------------
# Claustrophobic Torchlight Line-of-Sight / Field of View
# ---------------------------------------------------------------------------

def compute_fov(
    floor: DungeonFloor,
    origin: tuple[int, int],
    radius: int,
) -> set[tuple[int, int]]:
    """Compute visible tiles (including blocking wall faces) within torch radius.

    Uses crisp Bresenham line-of-sight rays from `origin` to every tile inside
    the bounding circle so walls cast deep claustrophobic shadows.
    """
    ox, oy = origin
    visible: set[tuple[int, int]] = {(ox, oy)}
    r_sq = radius * radius

    min_x = max(0, ox - radius)
    max_x = min(floor.width - 1, ox + radius)
    min_y = max(0, oy - radius)
    max_y = min(floor.height - 1, oy + radius)

    for ty in range(min_y, max_y + 1):
        for tx in range(min_x, max_x + 1):
            if (tx - ox) ** 2 + (ty - oy) ** 2 > r_sq:
                continue
            # Trace Bresenham ray from origin to (tx, ty)
            for rx, ry in _bresenham(ox, oy, tx, ty):
                visible.add((rx, ry))
                if (rx, ry) != (ox, oy) and not floor.is_walkable(rx, ry):
                    # Wall tile itself is visible, but blocks anything behind it
                    break
    return visible


def _bresenham(x0: int, y0: int, x1: int, y1: int) -> list[tuple[int, int]]:
    """Standard integer Bresenham line from (x0, y0) to (x1, y1)."""
    points: list[tuple[int, int]] = []
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        points.append((x, y))
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy
    return points


def verify_connectivity(floor: DungeonFloor, start: tuple[int, int], target: tuple[int, int]) -> bool:
    """BFS check verifying `target` is reachable from `start` via 4-way movement."""
    if not floor.is_walkable(start[0], start[1]) or not floor.is_walkable(target[0], target[1]):
        return False
    seen = {start}
    q: deque[tuple[int, int]] = deque([start])
    while q:
        cx, cy = q.popleft()
        if (cx, cy) == target:
            return True
        for _, dx, dy in CARDINAL_DIRS:
            nx, ny = cx + dx, cy + dy
            if floor.is_walkable(nx, ny) and (nx, ny) not in seen:
                seen.add((nx, ny))
                q.append((nx, ny))
    return False


def describe_location(data: GameData, floor: DungeonFloor, x: int, y: int) -> str:
    """Generate a concise grimdark room/corridor description for (x, y)."""
    _, biome_cfg = data.biome_for_floor(floor.level, in_pit=floor.is_pit)
    exits = [
        name for name, dx, dy in (("North", 0, -1), ("South", 0, 1), ("East", 1, 0), ("West", -1, 0))
        if floor.is_walkable(x + dx, y + dy)
    ]
    wall_count = 4 - len(exits)
    if wall_count == 3:
        shape = "You stand at a dead end."
    elif wall_count == 2:
        shape = biome_cfg["corridor_phrase"]
    elif wall_count == 1:
        shape = "You are in a shadowed chamber."
    else:
        shape = biome_cfg["large_atrium_phrase"]

    exit_text = ", ".join(exits) if exits else "none"
    extras: list[str] = []
    if floor.landmarks.get("staircase") == (x, y):
        if floor.level == 1:
            extras.append("A wide stone stairway rises behind you through a vaulted crypt arch, its great doors barred and chained shut above.")
        elif floor.level >= 20:
            extras.append("Massive iron doors stand slammed and sealed behind you at the foot of the dark-granite stairway — there is no turning back from the Wicked Queen!")
        else:
            up_phrase = biome_cfg.get("stairs_up_phrase", "a torchlit stone stairway climbs upward")
            extras.append(f"Through a torchlit stone archway, {up_phrase} toward Depth {floor.level - 1}.")
    if floor.landmarks.get("town_staircase") == (x, y):
        extras.append("A rare, moss-draped stone stairway climbs straight upward, breathing crisp pine-scented air from Fieldenberg!")
    if floor.landmarks.get("pit_landing") == (x, y) and floor.is_pit:
        extras.append("Far above, a jagged shaft of gloom marks the mouth of the pit.")
    if floor.is_pit and "elevator" in floor.landmarks:
        ex, ey = floor.landmarks["elevator"]
        if (ex, ey) == (x, y):
            extras.append("A rusted iron cage hoist hangs from heavy chains right beside you.")
        else:
            for dname, dx, dy in (("north", 0, -1), ("south", 0, 1), ("east", 1, 0), ("west", -1, 0)):
                if (x + dx, y + dy) == (ex, ey):
                    extras.append(
                        f"To the {dname}, rusted iron bars and heavy chains hang into the pit — an ancient cage hoist leading upward."
                    )
                    break
    curiosity_notes = {
        "quantum_cube": "A hovering multicolored obsidian cube drifts silently before you, its runes pulsing with crimson, emerald, violet, and gold.",
        "grey_misty_cube": "A hovering cube of swirling ash-grey mist hangs suspended in the gloom, humming faintly with cold Telengard wyrdness.",
        "iron_safe": "A squat, heavily riveted iron strongbox with a rusted brass combination dial sits bolted to the flagstones.",
        "fallen_adventurer": "The weathered remains of an ill-fated dungeon delver lie slumped beside a battered pack, cracked lantern, and torn parchment.",
        "scrying_obelisk": "A cracked basalt obelisk etched with pale teal runes cradles a misty scrying orb.",
        "wishing_well": "A moss-draped circular well bound in rusted iron chains brims with ink-black water glinting faintly with sunken coins.",
        "black_mirror": "A tall gothic-arched mirror of polished obsidian stands upright in a thorned iron frame, rippling with pale shadow.",
        "runic_forge": "A battle-scarred dwarven anvil etched with smoldering amber-cyan runes rests beside a faint glowing coal hearth.",
    }
    for ckey, cnote in curiosity_notes.items():
        if floor.landmarks.get(ckey) == (x, y):
            extras.append(cnote)
            break
    if any(floor.landmarks.get("exit") == (x + dx, y + dy) for _, dx, dy in CARDINAL_DIRS):
        down_phrase = biome_cfg.get("stairs_down_phrase", "a steep stone stairway descends deeper")
        extras.append(f"A cold draft rises from an adjacent archway where {down_phrase}!")

    coord_label = f"({x}, {y})" if not floor.is_pit else "Uncharted Pit"
    parts = [f"[{floor.name} {coord_label}] {shape} Passages: {exit_text}."]
    parts.extend(extras)
    return " ".join(parts)
