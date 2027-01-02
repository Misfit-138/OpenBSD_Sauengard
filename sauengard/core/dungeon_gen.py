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
    pit_archetype: str = ""
    blocked_tiles: set[tuple[int, int]] = field(default_factory=set)

    @property
    def floor_key(self) -> str:
        """Unique key used to track explored fog and cleared rooms in saves."""
        return f"pit_{self.level}" if self.is_pit else f"level_{self.level}"

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def is_walkable(self, x: int, y: int) -> bool:
        return self.in_bounds(x, y) and self.grid[y][x] != "*" and (x, y) not in self.blocked_tiles

    def landmark_at(self, x: int, y: int) -> list[str]:
        """Return all landmark names located at tile (x, y)."""
        return [k for k, pos in self.landmarks.items() if pos == (x, y)]

    def room_at(self, x: int, y: int) -> Room | None:
        for room in self.rooms:
            if room.contains(x, y):
                return room
        return None


# ---------------------------------------------------------------------------
# High-Risk / High-Reward Pit Archetypes (4 distinct subterranean sub-biomes)
# ---------------------------------------------------------------------------

PIT_ARCHETYPE_ORDER: tuple[str, ...] = (
    "sunken_ossuary",
    "collapsed_vault",
    "wyrdness_sinkhole",
    "predators_lair",
)

PIT_ARCHETYPES: dict[str, dict[str, Any]] = {
    "sunken_ossuary": {
        "name": "The Sunken Ossuary",
        "rim_clue": (
            "Cold grave-drafts and the dry rattle of shifting femurs rise from the yawning crypt shaft below. "
            "Ancient funerary relics glint deep within the bone-choked dark."
        ),
        "corridor_phrase": "Rib-lined earthen tunnels and collapsed burial alcoves choke the stale gloom.",
        "atrium_phrase": "You stand in a sunken ossuary chamber piled with yellowed femurs and shattered burial urns.",
        "accent_rgb": (148, 178, 172),
        "affinity": {
            "Skeleton", "Zombie", "Ghoul", "Specter", "Shadow",
            "ZombieOgre", "Mummy", "Wraith", "Necrophagist",
            "MorbidDefender", "MorbidKnight", "MorbidBehemoth",
            "CorpseGrinder", "Apocryphage", "MorbidTroll", "MorbidVastator",
        },
    },
    "collapsed_vault": {
        "name": "The Collapsed Vault",
        "rim_clue": (
            "The metallic tang of old dwarven iron, damp soot, and scattered bullion drifts up from a fractured "
            "treasury ceiling below. Heavy footsteps echo between ruined strongrooms."
        ),
        "corridor_phrase": "Shattered vault arches, buckled iron strongdoors, and splintered masonry crowd the dark.",
        "atrium_phrase": "You stand inside a collapsed underground vault where cracked stone pillars guard ruined strongrooms.",
        "accent_rgb": (212, 168, 88),
        "affinity": {
            "Goblin", "Orc", "Bugbear", "Gargoyle", "HobgoblinCaptain", "BugbearCaptain",
            "DarkDwarf", "Minotaur", "HobgoblinWarlord", "BoltThrower",
            "DarkDwarfVeteran", "BoltThrowerCaptain", "DarkDwarfWarlord",
            "BoltThrowerChampion", "DiamondKingInitiate", "DiamondKingPatrician",
        },
    },
    "wyrdness_sinkhole": {
        "name": "The Wyrdness Sinkhole",
        "rim_clue": (
            "Sharp ozone crackles upward from the chasm; violet-grey mist curls around the broken flagstones "
            "like living smoke, whispering of unstable Quantum relics buried below."
        ),
        "corridor_phrase": "Jagged obsidian fissures pulse with unstable Quantum Wyrdness, bending sound and torchlight.",
        "atrium_phrase": "You stand in a crackling Wyrdness cavern where fractured violet veins glow through slick black rock.",
        "accent_rgb": (182, 128, 232),
        "affinity": {
            "Cultist", "Shadow", "DarkElfUnderling", "CultFanatic", "Doppelganger", "Harpy",
            "DarkElfManipulator", "Assassin", "ChaosMonster", "TorinManipulator",
            "AbsconditusManipulator", "AltiorManipulator", "BerserkDoppelganger",
            "Mentor", "QuantumMaster",
        },
    },
    "predators_lair": {
        "name": "The Predator's Lair",
        "rim_clue": (
            "A copper reek of fresh blood, crushed armor, and low guttural breathing rumbles up from the jagged "
            "sinkhole. Spoils of fallen delvers litter the feeding cavern below."
        ),
        "corridor_phrase": "Gnawed bones, torn cloaks, and deep claw-gouges scar the slick walls of this subterranean den.",
        "atrium_phrase": "You stand in a blood-slicked lair strewn with battered shields and the picked-clean remains of delvers.",
        "accent_rgb": (218, 92, 86),
        "affinity": {
            "Gnoll", "Kobold", "WingedKobold", "Troglodyte", "HalfOgre",
            "WhiteDragonWyrmling", "GreenDragonWyrmling", "Ogre", "Troll",
            "HillGiant", "Cyclops", "Wyvern", "Reptoranicus", "FrostGiant",
            "YoungBlackDragon", "YoungGreenDragon", "FireGiant", "Widow",
            "YoungBlueDragon", "YoungRedDragon", "Leviathan", "Gojira",
            "QueenWasp", "SheStalker", "AdultBlackDragon", "AdultGreenDragon",
        },
    },
}


def pit_archetype_for_floor(level: int, world_seed: int) -> str:
    """Deterministically select one of the 4 Pit Archetypes for `(world_seed, level)`."""
    arch_rng = DiceRoller(seed=(world_seed * 131 + level * 29 + 7))
    return str(arch_rng.choice(PIT_ARCHETYPE_ORDER))


# ---------------------------------------------------------------------------
# Public Floor Builder (Handcrafted Override + Seeded Procedural Generator)
# ---------------------------------------------------------------------------

def procedural_grid_size(level: int, *, in_pit: bool = False) -> tuple[int, int]:
    """Return progressively larger (width, height) as the player descends deeper.

    Main floors (Levels 1..16): 46x46 on Level 1, growing by +2x+2 every level up to 76x76 on Level 16.
    Fellowship Sanctums (Levels 17..19): sprawling 92x92, 96x96, and 100x100 grand halls shared with
    the reunited party before Queen Jannbrielle's Level 20 Throne Chamber!
    Putrid Pits (Levels 1..19): 32x32 below Level 1, growing by +1x+1 per depth up to 50x50.
    """
    raw_lvl = max(1, int(level))
    if raw_lvl >= 21:
        if in_pit:
            return (46, 46)
        side = 80 if raw_lvl <= 25 else 84
        return (side, side)
    lvl = max(1, min(19, raw_lvl))
    if in_pit:
        side = 32 + (lvl - 1)
        return (side, side)
    if lvl == 17:
        return (92, 92)
    if lvl == 18:
        return (96, 96)
    if lvl == 19:
        return (100, 100)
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
        return _generate_pit_floor(data, level, rng, cleared, world_seed=world_seed)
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
    blocked_tiles = {(int(pt[0]), int(pt[1])) for pt in raw.get("blocked_tiles", [])}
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
        blocked_tiles=blocked_tiles,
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
    if floor.level == 24 and "AshAutokrator" in data.monsters:
        floor.landmark_monsters["exit_guardian"] = "AshAutokrator"
    if floor.level == 25 and "TheDeafOne" in data.monsters:
        floor.landmark_monsters["exit_guardian"] = "TheDeafOne"
    return floor


def _pick_boss_landmark_monster_id(data: GameData, level: int, rng: DiceRoller) -> str:
    """Choose a real monster_id from the floor's elite/legendary tier so map & combat match 100%."""
    table = data.monsters_data["challenge_table"]
    lvl = max(1, int(level))
    if lvl == 20:
        pool = [m for m in ("QuantumMaster", "AncientDragon", "AdultRedDragon", "AdultBlueDragon") if m in data.monsters]
        return str(rng.choice(pool or table["19"]))
    if lvl >= 21:
        max_tier = max((int(k) for k in table.keys()), default=20)
        hi = min(max_tier, lvl)
        lo = max(21, min(hi, lvl - 1)) if max_tier >= 21 else 19
        tier = rng.randint(lo, hi) if lo <= hi else max_tier
        pool = table.get(str(tier)) or table.get(str(max_tier)) or table["19"]
        return str(rng.choice(pool))
    tier = min(19, max(1, lvl + 1))
    pool = table.get(str(tier)) or table["1"]
    return str(rng.choice(pool))


def _pick_guardian_monster_id(data: GameData, level: int, rng: DiceRoller) -> str:
    """Choose a real monster_id from the floor's challenge band so map sprites match combat 100%."""
    table = data.monsters_data["challenge_table"]
    lvl = max(1, int(level))
    if lvl >= 21:
        max_tier = max((int(k) for k in table.keys()), default=20)
        hi = min(max_tier, lvl)
        lo = max(21, min(hi, lvl - 2)) if max_tier >= 21 else 19
        tier = rng.randint(lo, hi) if lo <= hi else max_tier
        pool = table.get(str(tier)) or table.get(str(max_tier)) or table["19"]
        return str(rng.choice(pool))
    center = max(1, min(19, lvl))
    low = max(1, center - 2) if center > 2 else 1
    tier = rng.randint(low, center)
    pool = table.get(str(tier)) or table["1"]
    return str(rng.choice(pool))


def _pick_pit_monster_id(
    data: GameData,
    level: int,
    archetype: str,
    rng: DiceRoller,
    *,
    apex: bool = False,
) -> str:
    """Pick a tougher (+1 depth band), archetype-themed monster for a high-risk pit."""
    table = data.monsters_data["challenge_table"]
    acfg = PIT_ARCHETYPES.get(archetype, {})
    affinity: set[str] = set(acfg.get("affinity", set()))
    max_tier = max((int(k) for k in table.keys()), default=20)
    cap = max_tier if level >= 21 else 19

    if apex:
        tiers = [min(cap, max(1, level + 1)), max(1, min(cap, level))]
    else:
        hi = min(cap, max(1, level + 1))
        lo = max(1, min(cap, level))
        tiers = [hi, lo] if rng.chance(0.55) else [lo, hi]

    candidates: list[str] = []
    for t in tiers:
        candidates.extend(table.get(str(t)) or [])
    if not candidates:
        candidates = list(table["1"])

    themed = [m for m in candidates if m in affinity]
    if themed and (apex or rng.chance(0.75)):
        return str(rng.choice(themed))
    return str(rng.choice(candidates))


def _graduated_architecture_for_depth(level: int) -> tuple[int, tuple[int, int], tuple[int, int], int, int]:
    """Return `(corridor_width, rw_range, rh_range, room_pad, area_per_room)` scaling with dungeon depth.

    - Depths 1-5  (Catacombs):         1-tile tight claustrophobic corridors, 3x3..6x6 rooms
    - Depths 6-11 (Dwarf Tunnels):     2-tile carved dwarven haul-ways, 5x4..8x7 halls
    - Depths 12-16 (Deep Realms):      3-tile wide cavern passages, 6x5..10x8 caverns
    - Depths 17+  (Granite / Abyssal): 5-tile monumental dragon avenues, 7x6..12x10 vaults
    """
    lvl = max(1, int(level))
    if lvl <= 5:
        return (1, (3, 6), (3, 6), 1, 95)
    if lvl <= 11:
        return (2, (5, 8), (4, 7), 2, 155)
    if lvl <= 16:
        return (3, (6, 10), (5, 8), 2, 225)
    return (5, (7, 12), (6, 10), 3, 350)


def _generate_procedural_floor(
    data: GameData,
    level: int,
    rng: DiceRoller,
    cleared: set[int],
) -> DungeonFloor:
    """Generate a connected floor whose architecture scales from 1-tile catacombs to 5-tile dragon vaults."""
    biome_id, biome_cfg = data.biome_for_floor(level, in_pit=False)
    width, height = procedural_grid_size(level, in_pit=False)
    grid = [["*" for _ in range(width)] for _ in range(height)]
    corr_w, rw_rng, rh_rng, room_pad, area_div = _graduated_architecture_for_depth(level)

    # 1. Carve non-overlapping chambers scaled to the current architectural tier
    target_rooms = min(96, max(12, (width * height) // area_div))
    rooms: list[Room] = []
    attempts = target_rooms * 22
    for _ in range(attempts):
        if len(rooms) >= target_rooms:
            break
        rw = rng.randint(rw_rng[0], rw_rng[1])
        rh = rng.randint(rh_rng[0], rh_rng[1])

        rx = rng.randint(2, max(2, width - rw - 3))
        ry = rng.randint(2, max(2, height - rh - 3))
        cand = Room(len(rooms) + 1, rx, ry, rw, rh)
        if any(cand.intersects(existing, pad=room_pad) for existing in rooms):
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
        fb_s = min(6, max(4, rw_rng[0]))
        for idx, (rx, ry) in enumerate(
            [(3, 3), (width - fb_s - 4, 3), (3, height - fb_s - 4), (width - fb_s - 4, height - fb_s - 4)],
            start=1,
        ):
            rm = Room(idx, rx, ry, fb_s, fb_s)
            for yy in range(ry, ry + fb_s):
                for xx in range(rx, rx + fb_s):
                    grid[yy][xx] = "."
            rooms.append(rm)

    # 2. Connect every room via Prim's minimum spanning tree (100% connectivity)
    #    plus extra loops so exploration feels like a true dungeon (fewer redundant cuts on 5-wide floors)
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
        _carve_corridor(grid, best_pair[0].center, best_pair[1].center, rng, corridor_width=corr_w)
        connected.append(best_pair[1])
        remaining.remove(best_pair[1])

    # Add extra loops for tactical flanking / OSR looping architecture
    loop_div = 4 if corr_w <= 2 else (5 if corr_w == 3 else 7)
    extra_loops = max(2, len(rooms) // loop_div)
    for _ in range(extra_loops):
        a, b = rng.choice(rooms), rng.choice(rooms)
        if a is not b:
            _carve_corridor(grid, a.center, b.center, rng, corridor_width=corr_w)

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

    party_floor = int(milestones.get("party_reunion_floor", 17))
    if level == party_floor:
        # Place Tor'Bron, Magnus Stormbringer & Vozzbozz right in the Depth 17 entry vestibule beside the
        # staircase so stepping off the stairs greets the Fellowship naturally instead of hunting a random room!
        sx, sy = stair_pos
        vestibule_candidates: list[tuple[int, int]] = []
        for rad in (1, 2, 3):
            for dy in range(-rad, rad + 1):
                for dx in range(-rad, rad + 1):
                    if abs(dx) + abs(dy) != rad:
                        continue
                    cx, cy = sx + dx, sy + dy
                    if (
                        1 <= cx < width - 1
                        and 1 <= cy < height - 1
                        and grid[cy][cx] == "."
                        and (cx, cy) != stair_pos
                        and (cx, cy) != exit_pos
                        and (cx, cy) not in landmarks.values()
                    ):
                        vestibule_candidates.append((cx, cy))
            if vestibule_candidates:
                break
        if vestibule_candidates:
            # Prefer a tile along the first step toward the exit so the player meets them organically!
            best_tile = min(
                vestibule_candidates,
                key=lambda pt: abs(pt[0] - exit_pos[0]) + abs(pt[1] - exit_pos[1]),
            )
            landmarks["encounter_the_party"] = best_tile
        elif free_rooms:
            party_room = min(free_rooms, key=lambda r: abs(r.center[0] - sx) + abs(r.center[1] - sy))
            free_rooms.remove(party_room)
            party_room.stock_type = "special"
            landmarks["encounter_the_party"] = _claim_tile(party_room, ".")

    # Structural dungeon backbone (always present on their depth tiers)
    backbone_slots: list[tuple[str, str]] = [
        ("treasure_chest", "."),
    ]
    if level <= 19 and rng.chance(0.25):
        # Pits are now rare (25% of floors) — finding a yawning chasm is a high-risk/high-reward event!
        backbone_slots.append(("pit", "P"))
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
    # (or open corridor lane on wide 2..5-tile floors, never on start/exit/other landmarks)!
    if level >= 2:
        occupied_pts = set(landmarks.values())
        sx0, sy0 = landmarks["staircase"]
        ex0, ey0 = landmarks["exit"]
        corridor_tiles: list[tuple[int, int]] = []
        wide_corridor_tiles: list[tuple[int, int]] = []
        for ty in range(2, height - 2):
            for tx in range(2, width - 2):
                if grid[ty][tx] not in (".", "C") or (tx, ty) in occupied_pts:
                    continue
                if abs(tx - sx0) + abs(ty - sy0) <= 4 or abs(tx - ex0) + abs(ty - ey0) <= 3:
                    continue
                in_reserved = any(
                    r.x <= tx < r.x + r.w and r.y <= ty < r.y + r.h
                    for r in (start_room, exit_room)
                )
                if in_reserved:
                    continue
                # True 1-tile corridor / doorway chokepoint: open opposite sides, walls on perpendicular sides
                n_open = grid[ty - 1][tx] != "*"
                s_open = grid[ty + 1][tx] != "*"
                e_open = grid[ty][tx + 1] != "*"
                w_open = grid[ty][tx - 1] != "*"
                is_ns_hall = n_open and s_open and (not e_open) and (not w_open)
                is_ew_hall = e_open and w_open and (not n_open) and (not s_open)
                if is_ns_hall or is_ew_hall:
                    corridor_tiles.append((tx, ty))
                elif grid[ty][tx] == "C":
                    wide_corridor_tiles.append((tx, ty))
        if corridor_tiles:
            landmarks["teleporter"] = rng.choice(corridor_tiles)
        elif wide_corridor_tiles:
            landmarks["teleporter"] = rng.choice(wide_corridor_tiles)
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
    if level == 25 and "TheDeafOne" in data.monsters:
        landmark_monsters["exit_guardian"] = "TheDeafOne"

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

    # Option A: Concealed Iron Elevator Grate in another chamber/wing (~6-14 tiles from the Pit, guaranteed guardian-free!)
    if "pit" in landmarks:
        px, py = landmarks["pit"]
        occupied = set(landmarks.values()) | set(guardians.keys())
        grate_pos: tuple[int, int] | None = None

        # Priority 1: center/floor of an empty non-start/non-exit chamber 6..14 tiles from the Pit
        empty_room_cands: list[tuple[int, tuple[int, int]]] = []
        for rm in rooms:
            if rm is start_room or rm is exit_room or rm.has_guardian:
                continue
            rc = rm.center
            if rc in occupied or grid[rc[1]][rc[0]] == "*":
                continue
            d = abs(rc[0] - px) + abs(rc[1] - py)
            if 6 <= d <= 14:
                empty_room_cands.append((abs(d - 10), rc))
        if empty_room_cands:
            empty_room_cands.sort(key=lambda item: item[0])
            grate_pos = empty_room_cands[0][1]

        # Priority 2: any walkable non-landmark, non-guardian tile 6..14 tiles from Pit (preferring >=2 tiles from guardians)
        if grate_pos is None:
            tile_cands: list[tuple[int, int, tuple[int, int]]] = []
            for ty in range(1, height - 1):
                for tx in range(1, width - 1):
                    if grid[ty][tx] == "*" or (tx, ty) in occupied:
                        continue
                    d = abs(tx - px) + abs(ty - py)
                    if 6 <= d <= 14:
                        near_g = 1 if any(abs(tx - gx2) + abs(ty - gy2) <= 1 for gx2, gy2 in guardians) else 0
                        tile_cands.append((near_g, abs(d - 10), (tx, ty)))
            if tile_cands:
                tile_cands.sort(key=lambda item: (item[0], item[1]))
                grate_pos = tile_cands[0][2]

        # Priority 3: widen distance 5..20 tiles if level geometry is tight
        if grate_pos is None:
            wide_cands: list[tuple[int, tuple[int, int]]] = []
            for ty in range(1, height - 1):
                for tx in range(1, width - 1):
                    if grid[ty][tx] == "*" or (tx, ty) in occupied:
                        continue
                    d = abs(tx - px) + abs(ty - py)
                    if 5 <= d <= 20:
                        wide_cands.append((abs(d - 10), (tx, ty)))
            if wide_cands:
                wide_cands.sort(key=lambda item: item[0])
                grate_pos = wide_cands[0][1]

        # Final fallback: any walkable non-pit, non-guardian tile
        if grate_pos is None:
            for dist in range(1, 8):
                for dy in range(-dist, dist + 1):
                    for dx in range(-dist, dist + 1):
                        if abs(dx) + abs(dy) != dist:
                            continue
                        nx, ny = px + dx, py + dy
                        if 0 <= nx < width and 0 <= ny < height and grid[ny][nx] != "*" and (nx, ny) not in occupied:
                            grate_pos = (nx, ny)
                            break
                    if grate_pos is not None:
                        break
                if grate_pos is not None:
                    break
        landmarks["elevator_landing"] = grate_pos if grate_pos is not None else (px, py)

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
    *,
    world_seed: int = 0,
) -> DungeonFloor:
    """Generate a high-risk / high-reward themed pit cavern (one of 4 Pit Archetypes)."""
    archetype = pit_archetype_for_floor(level, world_seed)
    acfg = PIT_ARCHETYPES[archetype]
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

    # Dedicated Hoard Chamber: deep inside the pit, anchored by a Quantum Treasure Chest + Elite Pit Apex Warden!
    if free_pit:
        hoard_rm = max(free_pit, key=lambda r: abs(r.center[0] - pit_landing[0]) + abs(r.center[1] - pit_landing[1]))
        free_pit.remove(hoard_rm)
    else:
        hoard_rm = start_rm
    hoard_rm.stock_type = "special"
    hoard_pos = hoard_rm.center

    landmarks: dict[str, tuple[int, int]] = {
        "pit_landing": pit_landing,
        "elevator": elevator_pos,
        "quantum_treasure_chest": hoard_pos,
    }
    grid[pit_landing[1]][pit_landing[0]] = "L"
    grid[elevator_pos[1]][elevator_pos[0]] = "^"

    # Archetype-tailored high-reward caches & curiosities (each in its own chamber)
    rng.shuffle(free_pit)
    if archetype == "sunken_ossuary":
        pit_specials = ["fallen_adventurer", "treasure_chest"]
        if level >= 2:
            pit_specials.append("altar")
    elif archetype == "collapsed_vault":
        pit_specials = ["iron_safe", "treasure_chest"]
        pit_specials.append("runic_forge" if level >= 5 else "fallen_adventurer")
    elif archetype == "wyrdness_sinkhole":
        pit_specials = ["quantum_cube", "grey_misty_cube"]
        if level >= 5 and rng.chance(0.45):
            pit_specials.append("black_mirror")
        else:
            pit_specials.append("fallen_adventurer")
        pit_specials.append("treasure_chest")
    else:  # predators_lair
        pit_specials = ["treasure_chest", "fallen_adventurer"]
        if level >= 2:
            pit_specials.append("iron_safe" if rng.chance(0.5) else "wishing_well")

    for skey in pit_specials:
        if len(free_pit) <= 1:
            break
        srm = free_pit.pop()
        srm.stock_type = "special"
        landmarks[skey] = srm.center

    guardians: dict[tuple[int, int], dict[str, Any]] = {}

    # Station the Elite Pit Apex Warden guarding the Hoard Chamber (distinct walkable tile in hoard_rm)
    if hoard_rm is not start_rm and hoard_rm.room_id not in cleared:
        warden_tile: tuple[int, int] | None = None
        for wy in range(hoard_rm.y, hoard_rm.y + hoard_rm.h):
            for wx in range(hoard_rm.x, hoard_rm.x + hoard_rm.w):
                if (wx, wy) != hoard_pos and grid[wy][wx] != "*" and (wx, wy) not in landmarks.values():
                    warden_tile = (wx, wy)
                    break
            if warden_tile is not None:
                break
        if warden_tile is not None:
            hoard_rm.has_guardian = True
            hoard_rm.guardian_pos = warden_tile
            hoard_rm.guardian_kind = "elite"
            guardians[warden_tile] = {
                "room_id": hoard_rm.room_id,
                "kind": "elite",
                "monster_id": _pick_pit_monster_id(data, level, archetype, rng, apex=True),
                "bonus_chest": True,
                "pit_warden": True,
            }

    # Stock remaining pit rooms with denser, tougher (+1 depth band) archetype-biased guardians
    for rm in free_pit:
        if rm.room_id in cleared:
            rm.stock_type = "empty"
            continue
        if rng.randint(1, 6) <= 4 or len(guardians) < 3:
            gx, gy = rm.center
            is_elite = rng.chance(0.25)
            rm.stock_type = "monster"
            rm.has_guardian = True
            rm.guardian_pos = (gx, gy)
            rm.guardian_kind = "elite" if is_elite else "regular"
            guardians[(gx, gy)] = {
                "room_id": rm.room_id,
                "kind": "elite" if is_elite else "regular",
                "monster_id": _pick_pit_monster_id(data, level, archetype, rng, apex=is_elite),
                "bonus_chest": rng.chance(0.60),
            }

    return DungeonFloor(
        level=level,
        biome_id="pit",
        name=f"{acfg['name']} (Pit Below Depth {level})",
        casual_name=acfg["name"].lower(),
        intro=acfg["corridor_phrase"],
        width=w,
        height=h,
        grid=grid,
        landmarks=landmarks,
        rooms=rooms,
        guardians=guardians,
        is_pit=True,
        pit_in_main_grid=False,
        handcrafted=False,
        pit_archetype=archetype,
    )


def _carve_corridor(
    grid: list[list[str]],
    start: tuple[int, int],
    end: tuple[int, int],
    rng: DiceRoller,
    corridor_width: int = 1,
) -> None:
    """Carve an L-shaped cardinal corridor of width `corridor_width` (1, 2, 3, or 5 tiles) with clean elbows."""
    x1, y1 = start
    x2, y2 = end
    h = len(grid)
    w = len(grid[0]) if h else 0
    cw = max(1, int(corridor_width))
    lo = -(cw // 2)
    hi = lo + cw  # half-open range [lo, hi) of length cw

    def _paint(cx: int, cy: int) -> None:
        if cw == 1:
            if 1 <= cx < w - 1 and 1 <= cy < h - 1 and grid[cy][cx] == "*":
                grid[cy][cx] = "C"
            return
        for oy in range(lo, hi):
            yy = cy + oy
            if not (1 <= yy < h - 1):
                continue
            for ox in range(lo, hi):
                xx = cx + ox
                if 1 <= xx < w - 1 and grid[yy][xx] == "*":
                    grid[yy][xx] = "C"

    if rng.chance(0.5):
        # Horizontal first, then vertical
        step_x = 1 if x2 >= x1 else -1
        for x in range(x1, x2 + step_x, step_x):
            _paint(x, y1)
        step_y = 1 if y2 >= y1 else -1
        for y in range(y1, y2 + step_y, step_y):
            _paint(x2, y)
    else:
        # Vertical first, then horizontal
        step_y = 1 if y2 >= y1 else -1
        for y in range(y1, y2 + step_y, step_y):
            _paint(x1, y)
        step_x = 1 if x2 >= x1 else -1
        for x in range(x1, x2 + step_x, step_x):
            _paint(x, y2)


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
    radius: float,
) -> set[tuple[int, int]]:
    """Compute visible tiles (including blocking wall faces) within Wyrd-Sight / torch radius.

    Uses crisp Bresenham line-of-sight rays from `origin` to every tile inside
    the bounding circle so walls cast deep claustrophobic shadows.
    """
    ox, oy = origin
    visible: set[tuple[int, int]] = {(ox, oy)}
    rad_f = max(1.0, float(radius))
    r_ceil = max(1, int(math.ceil(rad_f)))
    r_sq = rad_f * rad_f

    min_x = max(0, ox - r_ceil)
    max_x = min(floor.width - 1, ox + r_ceil)
    min_y = max(0, oy - r_ceil)
    max_y = min(floor.height - 1, oy + r_ceil)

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


def _format_dir_list(dirs: list[str]) -> str:
    """Format 1–4 compass directions as natural prose ('North', 'North and East', 'North, East, and West')."""
    if not dirs:
        return ""
    if len(dirs) == 1:
        return dirs[0]
    if len(dirs) == 2:
        return f"{dirs[0]} and {dirs[1]}"
    return f"{', '.join(dirs[:-1])}, and {dirs[-1]}"


def _room_perimeter_exits(
    floor: DungeonFloor,
    room: Room,
    known_tiles: set[tuple[int, int]] | None,
) -> tuple[list[str], bool]:
    """Scan a room's four outer walls for actual corridor openings/archways.

    When `known_tiles` is provided (fog-of-war / Wyrd-Sight honesty), only openings whose
    threshold or doorway tile has been seen/explored are listed; unseen openings flip
    `has_unseen = True` so large dark chambers never spoil hidden exits across the gloom.
    """
    x0, y0 = room.x, room.y
    x1, y1 = room.x + room.w - 1, room.y + room.h - 1
    sides: tuple[tuple[str, list[tuple[tuple[int, int], tuple[int, int]]]], ...] = (
        ("North", [((rx, y0 - 1), (rx, y0)) for rx in range(x0, x1 + 1)]),
        ("South", [((rx, y1 + 1), (rx, y1)) for rx in range(x0, x1 + 1)]),
        ("East", [((x1 + 1, ry), (x1, ry)) for ry in range(y0, y1 + 1)]),
        ("West", [((x0 - 1, ry), (x0, ry)) for ry in range(y0, y1 + 1)]),
    )
    known_dirs: list[str] = []
    has_unseen = False
    for dname, pairs in sides:
        saw_open = False
        saw_known_open = False
        for outside, inside in pairs:
            if floor.is_walkable(outside[0], outside[1]) and floor.is_walkable(inside[0], inside[1]):
                saw_open = True
                if known_tiles is None or outside in known_tiles or inside in known_tiles:
                    saw_known_open = True
                    break
        if saw_known_open:
            known_dirs.append(dname)
        elif saw_open:
            has_unseen = True
    return known_dirs, has_unseen


def _in_open_chamber_fallback(floor: DungeonFloor, x: int, y: int) -> bool:
    """Fallback room check for handcrafted floors without `Room` metadata: True if (x, y) sits in any 2x2 open block."""
    for ox in (-1, 0):
        for oy in (-1, 0):
            if (
                floor.is_walkable(x + ox, y + oy)
                and floor.is_walkable(x + ox + 1, y + oy)
                and floor.is_walkable(x + ox, y + oy + 1)
                and floor.is_walkable(x + ox + 1, y + oy + 1)
            ):
                return True
    return False


def describe_location(
    data: GameData,
    floor: DungeonFloor,
    x: int,
    y: int,
    *,
    known_tiles: set[tuple[int, int]] | None = None,
) -> str:
    """Generate concise, room-aware grimdark OSR navigation prose for `(x, y)`.

    Inside a room (`floor.room_at(x, y)`), keeps chamber prose stable even in corners and
    lists only real perimeter archways rather than interior floor tiles (filtering to seen/
    explored openings whenever `known_tiles` is supplied). Outside rooms, distinguishes dead
    ends, straight corridors, bends, T-junctions, and four-way crossroads cleanly.
    """
    _, biome_cfg = data.biome_for_floor(floor.level, in_pit=floor.is_pit)
    pit_acfg = PIT_ARCHETYPES.get(floor.pit_archetype) if floor.is_pit else None
    exits = [
        name for name, dx, dy in (("North", 0, -1), ("South", 0, 1), ("East", 1, 0), ("West", -1, 0))
        if floor.is_walkable(x + dx, y + dy)
    ]

    room = floor.room_at(x, y)
    if room is not None:
        is_large = (room.w * room.h >= 25) or (room.w >= 6) or (room.h >= 6)
        if pit_acfg is not None:
            shape = pit_acfg["atrium_phrase"]
        elif is_large:
            shape = biome_cfg["large_atrium_phrase"]
        else:
            shape = "You are in a shadowed chamber."

        known_dirs, has_unseen = _room_perimeter_exits(floor, room, known_tiles)
        if len(known_dirs) == 1:
            if has_unseen:
                nav_sentence = f"An archway opens to the {known_dirs[0]}; the far walls fade into darkness."
            else:
                nav_sentence = f"A single archway opens to the {known_dirs[0]}."
        elif len(known_dirs) >= 2:
            if has_unseen:
                nav_sentence = (
                    f"Archways lead out to the {_format_dir_list(known_dirs)}; "
                    "deeper shadows cling to the far walls."
                )
            else:
                nav_sentence = f"Archways lead out to the {_format_dir_list(known_dirs)}."
        else:
            if has_unseen:
                nav_sentence = "The chamber walls recede into gloom beyond your torchlight."
            else:
                nav_sentence = "Solid stone walls enclose the chamber on all sides."
    elif (not floor.rooms) and _in_open_chamber_fallback(floor, x, y):
        # Handcrafted floors without explicit Room rectangles: describe each boss lair's unique architecture cleanly.
        lair_phrases = {
            24: "You stand inside a blazing volcanic forge-colosseum ringed by molten slag cauldrons and smoldering imperial standards.",
            25: "You stand in a moonlit cruciform cathedral of pale alabaster, flanked by black-mirror basins and silent pipe-organ spires.",
            26: "You stand inside an octagonal iron-and-basalt sanctum crackling with crimson Wyrd-Arc pylons.",
        }
        if floor.handcrafted and not floor.is_pit and int(floor.level) in lair_phrases:
            shape = lair_phrases[int(floor.level)]
        else:
            shape = pit_acfg["atrium_phrase"] if pit_acfg else biome_cfg["large_atrium_phrase"]
        nav_sentence = (
            f"Open space stretches to the {_format_dir_list(exits)}."
            if exits
            else "Solid stone walls enclose you on all sides."
        )
    else:
        # True hallway / corridor / junction geometry
        corridor_prose = pit_acfg["corridor_phrase"] if pit_acfg else biome_cfg["corridor_phrase"]
        if len(exits) == 1:
            shape = "You stand at a dead end."
            nav_sentence = f"The only passage leads {exits[0]}."
        elif len(exits) == 2:
            shape = corridor_prose
            is_straight = (set(exits) == {"North", "South"}) or (set(exits) == {"East", "West"})
            verb = "runs" if is_straight else "bends"
            nav_sentence = f"The passage {verb} {exits[0]} and {exits[1]}."
        elif len(exits) == 3:
            shape = corridor_prose
            nav_sentence = f"A shadowed junction branches {_format_dir_list(exits)}."
        elif len(exits) == 4:
            shape = corridor_prose
            nav_sentence = f"A four-way crossroads branches {_format_dir_list(exits)}."
        else:
            shape = "You are hemmed in by solid stone."
            nav_sentence = ""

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
    lead = f"[{floor.name} {coord_label}] {shape}"
    if nav_sentence:
        lead = f"{lead} {nav_sentence}"
    parts = [lead]
    parts.extend(extras)
    return " ".join(parts)
