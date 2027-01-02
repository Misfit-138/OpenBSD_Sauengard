"""Top-level pure state machine (`GameEngine`) for Sauengard.

Both the thin CLI wrapper (`sauengard/cli/terminal_ui.py`) and the `pygame-ce`
2.5D graphical app (`sauengard/gfx/app.py`) drive the exact same `GameEngine`
instance. Zero terminal or graphics I/O lives in this module.
"""

from __future__ import annotations

import math
from collections import Counter, deque
from pathlib import Path
from typing import Any, Callable

from sauengard.core.bounty_gen import (
    apply_unique_bounty_to_monster,
    generate_bounty_board,
)
from sauengard.core.combat import (
    allies_attack_turn,
    apply_found_item_auto,
    apply_xp_and_level_up,
    attempt_evade,
    check_pre_combat_reaction,
    equip_found_item,
    monster_turn_vs_allies,
    monster_turn_vs_player,
    player_melee,
    roll_death_save,
    roll_initiative,
    roll_loot_drops,
    spawn_monster_for_encounter,
)
from sauengard.core.data_loader import GameData, load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.dungeon_gen import (
    ALL_DIRS,
    PIT_ARCHETYPES,
    DungeonFloor,
    build_floor,
    can_step_diagonal,
    compute_fov,
    describe_location,
    find_path_8way,
    pit_archetype_for_floor,
)
from sauengard.core.encounter_text import EncounterDescriptionGenerator
from sauengard.core.events import (
    AudioEvent,
    CombatFxEvent,
    CutscenePayload,
    GameMode,
    LogEvent,
    PendingPrompt,
    PromptOption,
    StepResult,
)
from sauengard.core.inventory import (
    BELT_ATTR_BY_ITEM_ID,
    BELT_ATTR_BY_ITEM_TYPE,
    BELT_ITEM_ID_BY_ATTR,
    BELT_SLOTS,
    BELT_SLOT_CAP,
    BELT_SLOT_COUNT,
    GridEntry,
    _stash_add_lossless,
    add_consumable_to_player,
    add_item_to_player_pack_or_overflow,
    backfill_belt_from_pack,
    belt_consumable_count,
    consume_belt_slot,
    consume_belt_slot_at,
    ensure_belt_slots_len,
    equip_item_into_slot,
    is_consumable_item,
    is_placeholder_item,
    item_grid_size,
    migrate_legacy_consumables_to_pack,
    move_belt_slot_to_pack,
    move_pack_entry_to_belt,
    place_item_in_belt_slot,
    quick_equip_pack_entry,
    reconcile_grids_from_legacy,
    remove_consumable_from_player,
    remove_item_from_belt_slot,
    sync_belt_counts,
    sync_legacy_views,
    total_consumable_count,
    unequip_slot_to_pack,
)
from sauengard.core.models import Item, MonsterInstance, PACK_CATEGORIES, PlayerState
from sauengard.core.save_load import is_suspend_path, load_game, save_game, save_suspend_game
from sauengard.core.spells import cast_player_spell
from sauengard.core.town import TownMap, find_town_path_8way

# Full 8-way compass directions (cardinal N/S/E/W + diagonal NE/NW/SE/SW).
# Keyboard/UI layers translate WASD/Arrows/Numpad/Gamepad -> compass names before calling engine.move().
DIR_DELTAS: dict[str, tuple[int, int]] = {
    "n": (0, -1),
    "north": (0, -1),
    "s": (0, 1),
    "south": (0, 1),
    "w": (-1, 0),
    "west": (-1, 0),
    "e": (1, 0),
    "east": (1, 0),
    "ne": (1, -1),
    "northeast": (1, -1),
    "nw": (-1, -1),
    "northwest": (-1, -1),
    "se": (1, 1),
    "southeast": (1, 1),
    "sw": (-1, 1),
    "southwest": (-1, 1),
}

FOUNTAIN_COLORS = (
    "eerie violet",
    "pale silver",
    "murky emerald",
    "blood-dark crimson",
    "phosphorescent blue",
    "smoky amber",
    "midnight black",
    "crystalline clear",
)

CHEMIST_AROMAS = (
    "crushed wormwood and myrrh",
    "burnt sage and sulfur",
    "nightshade and cold copper",
    "dried lavender and ozone",
    "bitter frankincense",
    "elderberry and wet stone",
)


class GameEngine:
    """Pure, non-blocking Sauengard game engine."""

    def __init__(
        self,
        data: GameData | None = None,
        rng: DiceRoller | None = None,
        save_dir: Path | None = None,
    ) -> None:
        self.data: GameData = data or load_game_data()
        self.rng: DiceRoller = rng or DiceRoller()
        self.save_dir: Path | None = save_dir
        self.encounter_text: EncounterDescriptionGenerator = EncounterDescriptionGenerator(
            self.data.encounter_phrases
        )

        self.mode: GameMode = GameMode.TITLE
        self.player: PlayerState | None = None
        self.floor: DungeonFloor | None = None
        self.town: TownMap = self.data.town("fieldenberg")
        self.visible_tiles: set[tuple[int, int]] = set()
        self.pending_ui_action: str | None = None

        # Active encounter state
        self.active_monster: MonsterInstance | None = None
        self.active_guardian_pos: tuple[int, int] | None = None
        self.active_guardian_bonus_chest: bool = False
        self.last_combat_tile: tuple[int, int] | None = None
        # Floor-persisted hoarded/spoils chests dropped by slain foes (click or step onto to loot!)
        self._floor_dropped_chests: dict[str, dict[tuple[int, int], dict[str, Any]]] = {}
        # Option 2-Lite floor-session Abandoned Satchels (unclaimed overflow / dropped items; RAM-only per run)
        self._floor_satchels: dict[str, dict[tuple[int, int], list[Item]]] = {}
        # Signal for graphical UI to open the side-by-side Spoils / Satchel tray for a dungeon tile
        self.pending_spoils_tray: dict[str, Any] | None = None
        # Per-merchant Buyback buffer (last 8 sold items per town visit; exact GP refund, cleared on delve)
        self._merchant_buyback: dict[str, list[tuple[Item, int]]] = {"lucino": [], "jahns": []}
        self._combat_start_hp: int = 0
        self._swapped_weapon_this_turn: bool = False

        # Non-blocking prompt & cutscene queues
        self.current_prompt: PendingPrompt | None = None
        self._prompt_handler: Callable[[str], list[LogEvent | AudioEvent | CombatFxEvent]] | None = None
        self._post_prompt_queue: deque[Callable[[], list[LogEvent | AudioEvent | CombatFxEvent]]] = deque()
        self.current_cutscene: CutscenePayload | None = None
        self._cutscene_queue: deque[tuple[CutscenePayload, Callable[[], list[LogEvent | AudioEvent | CombatFxEvent]] | None]] = deque()
        self._cutscene_after: Callable[[], list[LogEvent | AudioEvent | CombatFxEvent]] | None = None
        self._return_mode: GameMode = GameMode.TOWN

        # Death save counters & last roll summary (shown live inside Death Save modal)
        self._ds_successes: int = 0
        self._ds_failures: int = 0
        self._ds_last_roll: str = ""

        # Live room/corridor banner text (displayed cleanly in HUD without spamming the Chronicle Log)
        self.current_location_note: str = ""

        # OSR distant-shadow Perception cache: (floor_key, x, y) -> True if identified, False if still shadowed
        self._perception_rolls: dict[tuple[str, int, int], bool] = {}
        # Misty-shadow & identified-monster Chronicle sighting caches: (floor_key, x, y) announced on this floor visit
        self._announced_shadows: set[tuple[str, int, int]] = set()
        self._announced_monsters: set[tuple[str, int, int]] = set()
        self._recent_shadow_phrases: deque[int] = deque(maxlen=3)

        # Telengard-style active non-boss pursuer (bosses NEVER pursue!)
        self.pursuer: dict[str, Any] | None = None
        self._stalk_rolled: set[tuple[str, int, int]] = set()
        self.active_pursuer_room_id: int | None = None

        # Ability augmentation points currently waiting to be spent (shown clearly in modal!)
        self._pending_augment_points: int = 0

        # Option A Eye-Flow: latest combat turn lines shown right in the main viewport ticker
        self.last_combat_summary: list[tuple[str, str]] = []
        self._pending_beat_recovery_events: list[LogEvent | AudioEvent | CombatFxEvent] = []

        # Tavern bar banter memory (prevents stale hints or back-to-back identical lines)
        self._bar_chat_turns: dict[str, int] = {}
        self._last_bar_line: dict[str, str] = {}

        # 2-phase Teleporter & Town Portal animation payloads + Multicolored Cube per-floor resonance/study memory
        self.pending_teleporter_fx: dict[str, Any] | None = None
        self.pending_town_portal_fx: dict[str, Any] | None = None
        self.pending_chest_open_fx: dict[str, Any] | None = None
        self.pending_exit_unseal_fx: dict[str, Any] | None = None
        self.pending_hero_aura_fx: dict[str, Any] | None = None
        self.pending_town_bell_ring: bool = False
        self.pending_town_celebration: bool = False
        self.pending_poe_toaster: bool = False
        self.pending_crimson_vanish_fx: dict[str, Any] | None = None
        self.pending_queen_demise: dict[str, Any] | None = None
        self.pending_deaf_one_fall: dict[str, Any] | None = None
        self.peewee_actor: dict[str, Any] | None = None
        self.pending_peewee_cutscene: dict[str, Any] | None = None
        self.deferred_boss_march: bool = False
        self.pending_boss_march: dict[str, Any] | None = None
        self._last_finished_hero_level: tuple[str, int] | None = None
        self._cube_resonance: dict[str, str] = {}
        self._cube_studied: dict[str, str | None] = {}
        self._pending_quantum_chest_reprompt: tuple[str, tuple[int, int], str] | None = None
        self._bounty_board_nonce: int = 0

        # Persistent recent adventure log (last 200 entries)
        self.log_history: list[LogEvent] = []

    def _record_combat_ticker(self, events: list[LogEvent | AudioEvent | CombatFxEvent]) -> None:
        """Snapshot the current combat turn's prose into the main-viewport Live Combat Ticker."""
        lines = [
            (ev.category, ev.text)
            for ev in events
            if isinstance(ev, LogEvent) and ev.text.strip()
        ]
        if lines:
            self.last_combat_summary = lines[-4:]

    # -----------------------------------------------------------------------
    # Internal Helpers
    # -----------------------------------------------------------------------

    def _finish(self, events: list[LogEvent | AudioEvent | CombatFxEvent]) -> StepResult:
        """Record log events, advance any queued cutscene/prompt, and return StepResult."""
        if self.player is not None and self.player.invulnerable and self.player.hit_points <= 0:
            self.player.hit_points = 1
        # Universal level-up choir invariant: ANY XP source (combat, torn journal, field salvage,
        # cube epiphany, black mirror, bounty, Crimson Ghost) that raises the hero's level emits the
        # "Ahhhhhh!" choir (victory_stinger) once, synchronized with the golden level-up light column.
        if self.player is not None:
            cur_lvl_tag = (self.player.name, int(self.player.level))
            if (
                self._last_finished_hero_level is not None
                and self._last_finished_hero_level[0] == cur_lvl_tag[0]
                and cur_lvl_tag[1] > self._last_finished_hero_level[1]
            ):
                already_has_choir = any(
                    isinstance(ev, AudioEvent)
                    and ev.channel == "sfx"
                    and ev.track_id in ("victory_stinger", "victory_boss", "queen_final_victory", "level_up")
                    for ev in events
                )
                if not already_has_choir:
                    events.append(AudioEvent("sfx", "victory_stinger", loop=False))
            self._last_finished_hero_level = cur_lvl_tag
        for ev in events:
            if isinstance(ev, LogEvent):
                self.log_history.append(ev)
        if len(self.log_history) > 250:
            self.log_history = self.log_history[-250:]

        # Drain queued cutscenes before prompts
        if self.current_cutscene is None and self._cutscene_queue:
            cs, after_cb = self._cutscene_queue.popleft()
            self.current_cutscene = cs
            self._cutscene_after = after_cb
            self.mode = GameMode.CUTSCENE
            cs_meta = self.data.lore_data["cutscenes"].get(cs.cutscene_id.split(":")[0], {})
            if cs_meta.get("music"):
                events.append(AudioEvent("music", cs_meta["music"], loop=True))
            if cs.voice_id:
                events.append(AudioEvent("voice", cs.voice_id, loop=False))

        # Drain queued prompts if not in cutscene or already prompting
        while self.current_cutscene is None and self.current_prompt is None and self._post_prompt_queue:
            nxt = self._post_prompt_queue.popleft()
            nxt_events = nxt()
            events.extend(nxt_events)
            for ev in nxt_events:
                if isinstance(ev, LogEvent):
                    self.log_history.append(ev)
            if self.current_cutscene is None and self._cutscene_queue:
                cs, after_cb = self._cutscene_queue.popleft()
                self.current_cutscene = cs
                self._cutscene_after = after_cb
                self.mode = GameMode.CUTSCENE
                cs_meta = self.data.lore_data["cutscenes"].get(cs.cutscene_id.split(":")[0], {})
                if cs_meta.get("music"):
                    events.append(AudioEvent("music", cs_meta["music"], loop=True))
                if cs.voice_id:
                    events.append(AudioEvent("voice", cs.voice_id, loop=False))
                break

        # Always keep the Location Banner synchronized with the player's actual floor & tile
        # (prevents stale Catacombs passages after dropping into a Pit, fighting, or teleporting!)
        if self.player is not None and not self.player.in_town and self.floor is not None:
            self.current_location_note = self._describe_floor_tile(self.floor, self.player.x, self.player.y)
        else:
            self.current_location_note = ""
            if self.player is not None and self.player.in_town:
                self.pursuer = None

        # Defensive invariant: never leave the player stranded in COMBAT with no monster and no active modal/cutscene
        if (
            self.mode == GameMode.COMBAT
            and self.active_monster is None
            and self.current_prompt is None
            and self.current_cutscene is None
        ):
            self.mode = GameMode.TOWN if (self.player is not None and self.player.in_town) else GameMode.EXPLORING

        return StepResult(
            mode=self.mode,
            events=events,
            prompt=self.current_prompt,
            cutscene=self.current_cutscene,
        )

    def _set_prompt(
        self,
        prompt: PendingPrompt,
        handler: Callable[[str], list[LogEvent | AudioEvent | CombatFxEvent]],
        *,
        return_mode: GameMode | None = None,
    ) -> None:
        """Activate a modal prompt and register the callback that handles player choices."""
        if return_mode is not None:
            self._return_mode = return_mode
        elif self.mode not in (GameMode.PROMPT, GameMode.CUTSCENE):
            self._return_mode = self.mode
        self.current_prompt = prompt
        self._prompt_handler = handler
        self.mode = GameMode.PROMPT

    def _clear_prompt(self, next_mode: GameMode | None = None) -> None:
        """Dismiss the active modal prompt and restore the previous (or requested) game mode."""
        self.current_prompt = None
        self._prompt_handler = None
        if next_mode is not None:
            self.mode = next_mode
        elif self.active_monster is not None:
            self.mode = GameMode.COMBAT
        elif self.player is not None and not self.player.in_town:
            self.mode = GameMode.EXPLORING
        elif self.player is not None:
            self.mode = GameMode.TOWN

    def _queue_cutscene(
        self,
        cutscene_id: str,
        *,
        custom_body: str | None = None,
        after: Callable[[], list[LogEvent | AudioEvent | CombatFxEvent]] | None = None,
    ) -> list[AudioEvent]:
        """Build and activate a story cutscene payload (with optional continuation callback after dismissal)."""
        meta = self.data.lore_data["cutscenes"][cutscene_id]
        music = meta.get("music")
        audio_ev = [AudioEvent("music", music, loop=True)] if music else []

        beats = meta.get("beats") if custom_body is None else None
        if isinstance(beats, list) and beats:
            p = self.player
            if cutscene_id == "queen_confrontation" and p is not None:
                if not p.vozzbozz_ally:
                    # Without Vozzbozz in the company, use Queen Jannbrielle's classic solo confrontation plate
                    beats = None
                else:
                    ally_portrait_flags = {
                        "portrait.sikira": bool(p.sikira_ally),
                        "portrait.torbron": bool(p.torbron_ally),
                        "portrait.magnus": bool(p.magnus_ally),
                        "portrait.vozzbozz": bool(p.vozzbozz_ally),
                    }
                    beats = [
                        b for b in beats
                        if ally_portrait_flags.get(str(b.get("portrait") or ""), True)
                    ]
        if isinstance(beats, list) and beats:
            pname = self.player.name if self.player else "Adventurer"
            wname = self.player.wielded_weapon.name if self.player else "weapon"
            total_b = len(beats)
            for idx_b, beat in enumerate(beats):
                raw_b = str(beat.get("body", ""))
                if cutscene_id == "queen_confrontation" and self.player is not None and idx_b == total_b - 1:
                    # Trim individual battle-cries of unrecruited allies from the final rallying beat
                    lines_b = raw_b.splitlines()
                    filtered_lines: list[str] = []
                    for ln in lines_b:
                        if "roars Tor'Bron" in ln and not self.player.torbron_ally:
                            continue
                        if "grunts Magnus" in ln and not self.player.magnus_ally:
                            continue
                        if "hisses Si'Kira" in ln and not self.player.sikira_ally:
                            continue
                        filtered_lines.append(ln)
                    raw_b = "\n".join(filtered_lines)
                body_b = (
                    raw_b.replace("{player_name}", pname)
                    .replace("{weapon_name}", wname)
                    .replace("{orientation}", "shadows ahead")
                )
                payload = CutscenePayload(
                    cutscene_id=f"{cutscene_id}:beat_{idx_b + 1}",
                    title=str(beat.get("title") or meta["title"]),
                    body=body_b,
                    portrait=str(beat.get("portrait") or meta.get("portrait", "")),
                    voice_id=str(beat.get("voice_id") or (meta.get("voice_id", "") if idx_b == 0 else "")),
                )
                self._cutscene_queue.append((payload, after if idx_b == total_b - 1 else None))
            return audio_ev

        if custom_body is not None:
            body = custom_body
        elif meta.get("dialogue"):
            raw = str(meta["dialogue"])
            pname = self.player.name if self.player else "Adventurer"
            wname = self.player.wielded_weapon.name if self.player else "weapon"
            body = (
                raw.replace("{player_name}", pname)
                .replace("{weapon_name}", wname)
                .replace("{orientation}", "shadows ahead")
            )
        else:
            body = self.data.read_lore_file(meta["text_file"])
            if "secondary_text_file" in meta:
                body = body + "\n\n" + self.data.read_lore_file(meta["secondary_text_file"])

        payload = CutscenePayload(
            cutscene_id=cutscene_id,
            title=meta["title"],
            body=body,
            portrait=meta.get("portrait", ""),
            voice_id=meta.get("voice_id", ""),
        )
        self._cutscene_queue.append((payload, after))
        return audio_ev

    def _load_current_floor(self, *, update_fov: bool = True) -> DungeonFloor:
        """Generate or retrieve the active dungeon/pit floor, restore cleared rooms, and place active bounties."""
        assert self.player is not None
        p = self.player
        p.max_depth_reached = max(int(p.max_depth_reached), int(p.dungeon_level))
        if not p.in_town and p.town_expansion_stage in (1, 3):
            p.delved_since_construction = True
        floor_key = f"pit_{p.dungeon_level}" if p.in_a_pit else f"level_{p.dungeon_level}"
        cleared = set(p.cleared_rooms.get(floor_key, []))
        self.floor = build_floor(
            self.data,
            p.dungeon_level,
            p.world_seed,
            in_pit=p.in_a_pit,
            cleared_room_ids=cleared,
        )
        # Legacy-save safety net: only if a hero reaches Depth 20 WITHOUT Tor'Bron/Magnus/Vozzbozz,
        # stage them at the south hallway entrance (NEVER inside Queen Jannbrielle's throneroom!).
        allies_already_joined = bool(p.torbron_ally and p.magnus_ally and p.vozzbozz_ally)
        if (
            self.floor.level == 20
            and not self.floor.is_pit
            and not allies_already_joined
            and "encounter_the_party" not in p.discovered_interactives
            and not p.act1_companions_retired
            and "encounter_the_party" not in self.floor.landmarks
        ):
            self.floor.landmarks["encounter_the_party"] = (9, 31)
        self._ensure_bounty_targets_on_floor(self.floor)
        self._ensure_crimson_ghost_on_floor(self.floor)
        self._ensure_peewee_on_floor(self.floor)
        self.pursuer = None
        self._stalk_rolled.clear()
        self._announced_shadows.clear()
        self._announced_monsters.clear()
        if update_fov:
            self._update_fov()
        return self.floor

    @staticmethod
    def _is_boss_lair_floor(floor: DungeonFloor | None) -> bool:
        """True for dedicated handcrafted boss sanctums (Depth 20 Queen, Depth 24 Ash Autokrator, Depth 25 Deaf One, Depth 26 Crimson Ghost)."""
        return (
            floor is not None
            and not floor.is_pit
            and bool(floor.handcrafted)
            and int(floor.level) in (20, 24, 25, 26)
        )

    @staticmethod
    def _build_boss_march_path(
        floor: DungeonFloor,
        start: tuple[int, int],
        target: tuple[int, int],
    ) -> list[tuple[int, int]]:
        """Return a short walkable step-by-step path from `start` to `target` (excluding `start`) for animated climax walk-ins."""
        if start == target:
            return []
        from collections import deque

        q: deque[tuple[int, int]] = deque([start])
        parent: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
        # Prefer straight cardinal North/East/West then diagonals for crisp marching choreography
        dirs = ((0, -1), (-1, 0), (1, 0), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1))
        while q:
            cx, cy = q.popleft()
            if (cx, cy) == target:
                break
            for dx, dy in dirs:
                nx, ny = cx + dx, cy + dy
                if (nx, ny) in parent:
                    continue
                if not floor.is_walkable(nx, ny):
                    continue
                if dx != 0 and dy != 0:
                    if not (floor.is_walkable(cx + dx, cy) and floor.is_walkable(cx, cy + dy)):
                        continue
                parent[(nx, ny)] = (cx, cy)
                q.append((nx, ny))
        if target not in parent:
            return [target]
        path: list[tuple[int, int]] = []
        cur: tuple[int, int] | None = target
        while cur is not None and cur != start:
            path.append(cur)
            cur = parent.get(cur)
        path.reverse()
        return path

    def _launch_boss_climax(
        self,
        kind: str,
        target: tuple[int, int],
        boss_pos: tuple[int, int],
        events: list[LogEvent | AudioEvent | CombatFxEvent],
    ) -> None:
        """Position hero cleanly at `target`, refresh FOV, and launch the climactic showdown for `kind`."""
        assert self.player is not None
        p = self.player
        p.x, p.y = target
        self._update_fov()
        if kind == "queen":
            if "wicked_queen" not in p.discovered_interactives:
                p.discovered_interactives.append("wicked_queen")
            events.extend(
                self._queue_cutscene(
                    "queen_confrontation",
                    after=lambda pos=boss_pos: self._start_encounter("queen", guardian_pos=pos),
                )
            )
        elif kind == "ash_autokrator":
            events.append(
                LogEvent(
                    "Searing cinders storm across the iron war-bridge — the Ash Autokrator steps forward from the blast furnace!",
                    "warning",
                )
            )
            events.extend(self._start_encounter("exit", guardian_pos=boss_pos, monster_id="AshAutokrator"))
        elif kind == "deaf_one":
            events.append(
                LogEvent(
                    "All sound vanishes beneath the silent cathedral — The Deaf One, Architect of Silence, rises to meet you!",
                    "warning",
                )
            )
            events.extend(self._start_encounter("deaf_one", guardian_pos=boss_pos, monster_id="TheDeafOne"))
        elif kind == "crimson_ghost":
            cg_kind = "crimson_ghost_duel2" if int(p.crimson_ghost_stage) >= 2 else "crimson_ghost_duel1"
            events.extend(self._start_encounter(cg_kind, guardian_pos=boss_pos, monster_id="CrimsonGhost"))

    def complete_boss_march(self, march: dict[str, Any]) -> EngineResult:
        """Finalize an animated graphical climax walk-in and launch the boss confrontation."""
        self.pending_boss_march = None
        if self.player is None or self.floor is None:
            return self._finish([])
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []
        kind = str(march.get("kind", ""))
        target = tuple(march.get("target", (self.player.x, self.player.y)))
        boss_pos = tuple(march.get("boss_pos", target))
        self._launch_boss_climax(kind, (int(target[0]), int(target[1])), (int(boss_pos[0]), int(boss_pos[1])), events)
        return self._finish(events)

    def dropped_chests_on_floor(self) -> dict[tuple[int, int], dict[str, Any]]:
        """Return unlooted hoarded/spoils chests currently sitting on the active floor."""
        if self.floor is None:
            return {}
        return self._floor_dropped_chests.get(self.floor.floor_key, {})

    @property
    def hoard_chest_tile(self) -> tuple[int, int] | None:
        """Most recently dropped unlooted chest tile on the active floor, or None."""
        chests = self.dropped_chests_on_floor()
        if not chests:
            return None
        return next(reversed(chests))

    _CHEST_AVOID_LANDMARKS: frozenset[str] = frozenset({
        "exit",
        "staircase",
        "town_staircase",
        "pit",
        "pit_landing",
        "elevator",
        "teleporter",
        "fountain",
        "altar",
        "runic_forge",
        "wishing_well",
        "scrying_obelisk",
        "black_mirror",
        "throne",
        "treasure_chest",
        "quantum_treasure_chest",
        "quantum_cube",
        "grey_misty_cube",
        "iron_safe",
    })

    def _pick_chest_drop_tile(self, preferred: tuple[int, int]) -> tuple[int, int]:
        """Choose a clean bare flagstone tile for a dropped chest so it never covers stairs, landmarks, or another chest."""
        floor = self.floor
        if floor is None:
            return preferred
        existing_chests = set(self._floor_dropped_chests.get(floor.floor_key, {}).keys())
        avoid_pos = (
            {pos for lk, pos in floor.landmarks.items() if lk in self._CHEST_AVOID_LANDMARKS}
            | existing_chests
        )
        if preferred not in avoid_pos:
            return preferred

        px, py = (self.player.x, self.player.y) if self.player is not None else (-999, -999)
        guardians = set(floor.guardians.keys())
        bx, by = preferred

        # Tier 1: adjacent open tile beside the stairs/landmark (cardinal preferred, never on hero/wall/guardian/landmark)
        tier1: list[tuple[int, int, tuple[int, int]]] = []
        for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (-1, 1), (1, -1), (-1, -1)):
            nx, ny = bx + dx, by + dy
            if not floor.is_walkable(nx, ny):
                continue
            if (nx, ny) == (px, py) or (nx, ny) in avoid_pos or (nx, ny) in guardians:
                continue
            is_diag = 1 if (dx != 0 and dy != 0) else 0
            dist_p = abs(nx - px) + abs(ny - py)
            tier1.append((is_diag, dist_p, (nx, ny)))
        if tier1:
            tier1.sort()
            return tier1[0][2]

        # Tier 2: dead-end 1-tile corridor fallback — check radius-2 walkable tiles near the stairs/hero
        tier2: list[tuple[int, tuple[int, int]]] = []
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                if abs(dx) <= 1 and abs(dy) <= 1:
                    continue
                nx, ny = bx + dx, by + dy
                if not floor.is_walkable(nx, ny):
                    continue
                if (nx, ny) == (px, py) or (nx, ny) in avoid_pos or (nx, ny) in guardians:
                    continue
                tier2.append((abs(nx - px) + abs(ny - py), (nx, ny)))
        if tier2:
            tier2.sort()
            return tier2[0][1]

        return preferred

    def _drop_hoard_chest(self, floor_key: str, tile: tuple[int, int], header_note: str) -> tuple[int, int]:
        """Leave a gleaming ironbound chest sitting on the dungeon floor until the hero walks onto or clicks it."""
        if self.floor is not None and self.floor.floor_key == floor_key:
            tile = self._pick_chest_drop_tile(tile)
        bucket = self._floor_dropped_chests.setdefault(floor_key, {})
        existing = bucket.get(tile)
        if existing is not None:
            existing["count"] = int(existing.get("count", 1)) + 1
            if header_note and not existing.get("note"):
                existing["note"] = header_note
        else:
            bucket[tile] = {"note": header_note, "count": 1}
        return tile

    def _open_dropped_hoard_chest(
        self,
        floor_key: str,
        tile: tuple[int, int],
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Open a floor-persisted hoarded chest when the hero steps onto or clicks it."""
        bucket = self._floor_dropped_chests.get(floor_key)
        if not bucket or tile not in bucket:
            return []
        entry = bucket[tile]
        note = str(entry.get("note") or "You pry open the fallen foe's ironbound chest.")

        def _on_dismiss() -> None:
            b = self._floor_dropped_chests.get(floor_key)
            if not b or tile not in b:
                return
            rem = int(b[tile].get("count", 1)) - 1
            if rem <= 0:
                b.pop(tile, None)
                if not b:
                    self._floor_dropped_chests.pop(floor_key, None)
            else:
                b[tile]["count"] = rem
                b[tile]["note"] = "Another shadowed chest waits among the slain foe's spoils."

        evs: list[LogEvent | AudioEvent | CombatFxEvent] = [LogEvent(note, "loot")]
        evs.extend(
            self._open_treasure_chest(
                quantum=False,
                header_note=note,
                hoard_chest=True,
                chest_tile=tile,
                on_dismiss=_on_dismiss,
            )
        )
        return evs

    # -----------------------------------------------------------------------
    # Option 2-Lite Abandoned Satchels & Spatial Inventory API
    # -----------------------------------------------------------------------

    def floor_satchels_on_floor(self) -> dict[tuple[int, int], list[Item]]:
        """Return non-empty Abandoned Satchels sitting on the active dungeon floor."""
        if self.floor is None:
            return {}
        self.prune_empty_satchels()
        return self._floor_satchels.get(self.floor.floor_key, {})

    def prune_empty_satchels(self) -> None:
        """Delete any Abandoned Satchels whose item list is empty (and clear stale tray signals)."""
        empty_floors: list[str] = []
        for fkey, bucket in self._floor_satchels.items():
            dead_tiles = [pos for pos, items in bucket.items() if not items]
            for pos in dead_tiles:
                bucket.pop(pos, None)
            if not bucket:
                empty_floors.append(fkey)
        for fkey in empty_floors:
            self._floor_satchels.pop(fkey, None)
        if self.pending_spoils_tray is not None:
            tfkey = self.pending_spoils_tray.get("floor_key")
            ttile = self.pending_spoils_tray.get("tile")
            if not self._floor_satchels.get(tfkey, {}).get(ttile):
                self.pending_spoils_tray = None

    def pick_satchel_tile(self, preferred_xy: tuple[int, int] | None = None) -> tuple[int, int] | None:
        """Pick an unobstructed walkable dungeon tile for an Abandoned Satchel (never colliding with landmarks).

        Reuses an existing satchel on `preferred_xy` (or adjacent within 2 steps) so multiple drops
        consolidate neatly into one satchel rather than littering tiles.
        """
        if self.floor is None or self.player is None or self.player.in_town:
            return None
        fl = self.floor
        origin = preferred_xy if preferred_xy is not None else (self.player.x, self.player.y)
        bucket = self._floor_satchels.get(fl.floor_key, {})

        # Reuse an already-placed satchel on the hero's tile immediately
        if origin in bucket and bucket[origin]:
            return origin

        # Build set of tiles occupied by interactive landmarks, guardians, or dropped hoard chests
        blocked: set[tuple[int, int]] = set(fl.landmarks.values())
        blocked.update(fl.guardians.keys())
        blocked.update(self.dropped_chests_on_floor().keys())

        def _is_clear(tx: int, ty: int) -> bool:
            if not (0 <= tx < fl.width and 0 <= ty < fl.height):
                return False
            if not fl.is_walkable(tx, ty):
                return False
            return (tx, ty) not in blocked

        if _is_clear(origin[0], origin[1]):
            return origin

        # Compact BFS up to radius 2 so satchels sit beside stairs/chests/altars without blocking them
        visited: set[tuple[int, int]] = {origin}
        queue: deque[tuple[int, int, int]] = deque([(origin[0], origin[1], 0)])
        while queue:
            cx, cy, dist = queue.popleft()
            if dist >= 2:
                continue
            for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (-1, 1), (1, -1), (-1, -1)):
                nx, ny = cx + dx, cy + dy
                if (nx, ny) in visited:
                    continue
                visited.add((nx, ny))
                if not (0 <= nx < fl.width and 0 <= ny < fl.height) or not fl.is_walkable(nx, ny):
                    continue
                if (nx, ny) in bucket and bucket[(nx, ny)]:
                    return (nx, ny)
                if _is_clear(nx, ny):
                    return (nx, ny)
                queue.append((nx, ny, dist + 1))

        # Absolute last resort if hero stands in a 1-tile pocket surrounded by landmarks
        return origin

    def drop_items_to_floor_satchel(
        self,
        items: list[Item],
        *,
        preferred_xy: tuple[int, int] | None = None,
        open_tray: bool = False,
        reason: str = "",
    ) -> list[LogEvent]:
        """Drop overflow or discarded items onto the dungeon floor (RAM-only — vanishes on quit/reload).

        In Fieldenberg (Town), overflow is routed safely to the Iron Coffer so nothing is ever lost.
        In the dungeon, items rest directly on the floor tile for instant click-to-pickup without a modal popup.
        """
        if not items or self.player is None:
            return []
        p = self.player
        if p.in_town or self.floor is None:
            for it in items:
                _stash_add_lossless(p.stash_grid, it)
            sync_legacy_views(p)
            names = ", ".join(it.name for it in items[:3])
            more = f" (+{len(items) - 3} more)" if len(items) > 3 else ""
            return [
                LogEvent(
                    f"Pack full — {names}{more} stored safely in Fieldenberg's Iron Coffer.",
                    "loot",
                )
            ]

        tile = self.pick_satchel_tile(preferred_xy)
        if tile is None:
            return []
        fkey = self.floor.floor_key
        bucket = self._floor_satchels.setdefault(fkey, {})
        satchel = bucket.setdefault(tile, [])
        satchel.extend(items)
        if open_tray:
            self.pending_spoils_tray = {
                "floor_key": fkey,
                "tile": tile,
                "reason": reason or "Floor loot — click any item to move it into your Pack.",
            }
        names = ", ".join(it.name for it in items[:3])
        more = f" (+{len(items) - 3} more)" if len(items) > 3 else ""
        return [
            LogEvent(
                f"Your pack is full — {names}{more} remain on the flagstones. "
                "(Click to pick up; floor drops vanish if you quit.)",
                "warning",
            )
        ]

    def pickup_floor_drop(self, tile: tuple[int, int]) -> tuple[int, int, list[LogEvent | AudioEvent]]:
        """Direct FATE/Diablo-style pickup from a dungeon floor tile straight into Belt/Pack (no modal)."""
        if self.player is None or self.floor is None:
            return (0, 0, [])
        p = self.player
        fkey = self.floor.floor_key
        items = self._floor_satchels.get(fkey, {}).get(tile)
        if not items:
            return (0, 0, [])

        slots = ensure_belt_slots_len(p)
        picked_names: list[str] = []
        remaining: list[Item] = []
        for it in items:
            if is_consumable_item(it):
                open_idx = next((i for i, s in enumerate(slots) if s is None), None)
                if open_idx is not None:
                    slots[open_idx] = it
                    picked_names.append(it.name)
                    continue
            if p.pack_grid.add_auto(it) is not None:
                picked_names.append(it.name)
            else:
                remaining.append(it)

        if remaining:
            self._floor_satchels[fkey][tile] = remaining
        else:
            self._floor_satchels[fkey].pop(tile, None)
            self.prune_empty_satchels()
        sync_belt_counts(p)
        sync_legacy_views(p)

        events: list[LogEvent | AudioEvent] = []
        if picked_names:
            events.append(AudioEvent("sfx", "weapon_swap", loop=False))
            summary = ", ".join(picked_names[:3])
            more = f" (+{len(picked_names) - 3} more)" if len(picked_names) > 3 else ""
            if remaining:
                events.append(
                    LogEvent(
                        f"Picked up {summary}{more} ({len(remaining)} item{'s' if len(remaining) != 1 else ''} remain on floor — Pack full).",
                        "warning",
                    )
                )
            else:
                events.append(LogEvent(f"Picked up {summary}{more} from the floor.", "loot"))
        elif remaining:
            events.append(
                LogEvent(
                    f"Pack full — cannot pick up {remaining[0].name} (drop or sell gear to free space).",
                    "warning",
                )
            )
        return (len(picked_names), len(remaining), events)

    def open_floor_satchel(self, tile: tuple[int, int]) -> list[LogEvent]:
        """Signal the UI to open the side-by-side floor loot tray for a dungeon drop tile."""
        if self.floor is None:
            return []
        fkey = self.floor.floor_key
        satchel = self._floor_satchels.get(fkey, {}).get(tile)
        if not satchel:
            return []
        self.pending_spoils_tray = {
            "floor_key": fkey,
            "tile": tile,
            "reason": "Floor Loot — click any item to move it into your Pack.",
        }
        return [LogEvent(f"You inspect the dropped loot ({len(satchel)} item{'s' if len(satchel) != 1 else ''}).", "loot")]

    def inventory_grid_place_or_swap(
        self,
        target: str,
        item: Item,
        gx: int,
        gy: int,
    ) -> tuple[bool, GridEntry | None, Item | None]:
        """Place `item` into `'pack'` or `'stash'` at `(gx, gy)` using Diablo 1 single-item swap semantics."""
        if self.player is None:
            return (False, None, None)
        p = self.player
        grid = p.pack_grid if target == "pack" else p.stash_grid
        ok, entry, displaced = grid.place_or_swap(item, gx, gy)
        if ok:
            if target == "pack" and is_consumable_item(item):
                # Automatically slide newly packed consumables onto the belt if a Quick Belt slot has room
                backfill_belt_from_pack(p)
            sync_legacy_views(p)
        return (ok, entry, displaced)

    def inventory_equip_from_item(self, item: Item) -> tuple[bool, Item | None, str]:
        """Equip `item` (already lifted onto the UI cursor) into its matching paper-doll slot."""
        if self.player is None:
            return (False, None, "No active hero.")
        ok, displaced, msg = equip_item_into_slot(self.data, self.player, item)
        return (ok, displaced, msg)

    def inventory_quick_equip_entry(self, entry: GridEntry) -> tuple[bool, str]:
        """Right-click quick-equip an equipment entry from `pack_grid` (atomic rollback if pack is too full)."""
        if self.player is None:
            return (False, "No active hero.")
        return quick_equip_pack_entry(self.data, self.player, entry)

    def inventory_unequip_slot(
        self,
        slot_key: str,
        *,
        target_xy: tuple[int, int] | None = None,
    ) -> tuple[bool, str]:
        """Unequip a removable gear slot (`weapon`, `shield`, `cloak`, `ring_*`) into `pack_grid`."""
        if self.player is None:
            return (False, "No active hero.")
        return unequip_slot_to_pack(self.data, self.player, slot_key, target_xy=target_xy)

    def inventory_equip_swap_weapon(self, item: Item) -> tuple[bool, Item | None, str]:
        """Place a weapon into the Diablo-II secondary Swap slot (displacing any prior swap weapon)."""
        if self.player is None:
            return (False, None, "No active hero.")
        if item.item_type != "Weapons" or is_placeholder_item(item):
            return (False, None, f"{item.name} cannot be placed in the Swap weapon slot.")
        p = self.player
        old_swap = p.swap_weapon if (p.swap_weapon is not None and not is_placeholder_item(p.swap_weapon)) else None
        p.swap_weapon = item
        sync_legacy_views(p)
        if old_swap is not None:
            return (True, old_swap, f"Stowed {item.name} in Swap slot (displaced {old_swap.name}).")
        return (True, None, f"Stowed {item.name} in Swap slot — press [X] to quick-swap.")

    def inventory_unequip_swap_weapon(self) -> tuple[bool, str]:
        """Move the secondary Swap weapon back into `pack_grid`."""
        if self.player is None:
            return (False, "No active hero.")
        p = self.player
        cur = p.swap_weapon
        if cur is None or is_placeholder_item(cur):
            return (False, "Swap weapon slot is empty.")
        if p.pack_grid.add_auto(cur) is None:
            return (False, f"Not enough space in your pack for {cur.name}.")
        p.swap_weapon = None
        sync_legacy_views(p)
        return (True, f"Moved {cur.name} from Swap slot into pack.")

    def inventory_transfer_entry(self, source: str, entry: GridEntry) -> tuple[bool, str]:
        """Right-click transfer a placed entry between `pack_grid` and Fieldenberg's `10x8` `stash_grid`."""
        if self.player is None:
            return (False, "No active hero.")
        p = self.player
        if source == "pack":
            if not p.pack_grid.remove_entry(entry):
                return (False, "Item no longer in pack.")
            _stash_add_lossless(p.stash_grid, entry.item)
            sync_legacy_views(p)
            return (True, f"Stored {entry.item.name} in your Iron Coffer.")
        if source == "stash":
            if entry not in p.stash_grid.entries:
                return (False, "Item no longer in Iron Coffer.")
            placed, _ov = add_item_to_player_pack_or_overflow(self.data, p, entry.item)
            if not placed:
                gw, gh = item_grid_size(entry.item)
                return (False, f"No {gw}×{gh} space in your pack for {entry.item.name}.")
            p.stash_grid.remove_entry(entry)
            sync_legacy_views(p)
            return (True, f"Withdrew {entry.item.name} into your pack.")
        return (False, "Unknown container.")

    def inventory_drop_item_to_floor(
        self,
        item: Item,
        *,
        open_tray: bool = False,
        target_tile: tuple[int, int] | None = None,
    ) -> tuple[bool, str, list[LogEvent]]:
        """Drop an item (already removed from pack/cursor) onto the dungeon floor's Abandoned Satchel."""
        if self.player is None:
            return (False, "No active hero.", [])
        if self.player.in_town or self.floor is None:
            return (False, "Store unwanted gear in Fieldenberg's Iron Coffer or sell it to Lucino.", [])
        if target_tile is not None:
            fkey = self.floor.floor_key
            bucket = self._floor_satchels.setdefault(fkey, {})
            bucket.setdefault(target_tile, []).append(item)
            return (True, f"Dropped {item.name} onto the floor.", [])
        logs = self.drop_items_to_floor_satchel([item], open_tray=open_tray)
        return (True, f"Dropped {item.name} onto the dungeon floor.", logs)

    def inventory_take_from_satchel(
        self,
        tile: tuple[int, int],
        index: int,
        *,
        target_xy: tuple[int, int] | None = None,
    ) -> tuple[bool, str]:
        """Move item `index` from a dungeon floor drop pile into the player's belt/pack."""
        if self.player is None or self.floor is None:
            return (False, "No active floor.")
        p = self.player
        fkey = self.floor.floor_key
        satchel = self._floor_satchels.get(fkey, {}).get(tile)
        if not satchel or not (0 <= index < len(satchel)):
            return (False, "That item is no longer on the floor.")
        it = satchel[index]
        if target_xy is not None:
            if not p.pack_grid.can_place(it, target_xy[0], target_xy[1]):
                return (False, "That pack space is blocked.")
            p.pack_grid.place_at(it, target_xy[0], target_xy[1])
            if is_consumable_item(it):
                backfill_belt_from_pack(p)
            sync_legacy_views(p)
        else:
            placed, _ov = add_item_to_player_pack_or_overflow(self.data, p, it)
            if not placed:
                gw, gh = item_grid_size(it)
                return (False, f"No {gw}×{gh} space in your pack for {it.name}.")
        satchel.pop(index)
        self.prune_empty_satchels()
        return (True, f"Collected {it.name}.")

    def inventory_auto_sort(self, target: str = "pack") -> tuple[bool, str]:
        """Repack `'pack'` or `'stash'` largest-footprint-first to remove fragmentation."""
        if self.player is None:
            return (False, "No active hero.")
        p = self.player
        grid = p.pack_grid if target == "pack" else p.stash_grid
        grid.auto_sort()
        sync_legacy_views(p)
        label = "Pack" if target == "pack" else "Iron Coffer"
        return (True, f"{label} tidied cleanly.")

    def inventory_remove_entry(self, source: str, entry: GridEntry) -> bool:
        """Remove a specific `GridEntry` from `'pack'` or `'stash'` (e.g., when lifting onto UI cursor)."""
        if self.player is None:
            return False
        p = self.player
        grid = p.pack_grid if source == "pack" else p.stash_grid
        removed = grid.remove_entry(entry)
        if removed:
            sync_legacy_views(p)
        return removed

    # -----------------------------------------------------------------------
    # Phase 2 Diablo Merchant API (Blacksmith, Chemist, & Curio Cart)
    # -----------------------------------------------------------------------

    def merchant_blacksmith_stock(self, category: str) -> list[Item]:
        """Return Lucino's sorted catalog stock for `'Weapons'`, `'Armor'`, `'Shields'`, or `'BootsCloaks'`."""
        stock = self.data.items_data["blacksmith_stock"]
        item_ids = (
            list(stock["Boots"]) + list(stock["Cloaks"])
            if category == "BootsCloaks"
            else list(stock.get(category, []))
        )
        return sorted(
            [Item.from_catalog(self.data, iid) for iid in item_ids if iid in self.data.items],
            key=lambda it: (it.minimum_level, it.buy_price),
        )

    def merchant_buy_gear(
        self,
        item_id: str,
        *,
        target_xy: tuple[int, int] | None = None,
    ) -> tuple[bool, str, list[LogEvent | AudioEvent]]:
        """Purchase a piece of equipment from Lucino's Forge into `10x4` `pack_grid` (honoring `target_xy` on drag)."""
        if self.player is None or item_id not in self.data.items:
            return (False, "Not available.", [])
        p = self.player
        it = Item.from_catalog(self.data, item_id)
        if p.has_duplicate_item(it.item_type, it.name):
            return (False, "You already carry one of these.", [])
        if p.level < it.minimum_level:
            return (False, f"Not ready for that yet — return at Level {it.minimum_level}.", [])
        if p.gold < it.buy_price:
            return (False, f"Short on coin — {it.name} costs {it.buy_price} GP.", [])

        if target_xy is not None:
            if not p.pack_grid.can_place(it, target_xy[0], target_xy[1]):
                return (False, "That pack space is blocked — drop onto open cells.", [])
            p.pack_grid.place_at(it, target_xy[0], target_xy[1])
        else:
            if p.pack_grid.add_auto(it) is None:
                gw, gh = item_grid_size(it)
                return (False, f"No {gw}×{gh} room left in your pack! Store spare steel in your Iron Coffer first.", [])

        p.gold -= it.buy_price
        sync_legacy_views(p)
        say = self._merchant_quip("lucino", "buy", "Aye, well traded. Swing the right iron at the right throat.")
        evs: list[LogEvent | AudioEvent] = [
            AudioEvent("sfx", "gold_coins", loop=False),
            LogEvent(f"Purchased {it.name} from Lucino for {it.buy_price} GP.", "loot"),
        ]
        return (True, say, evs)

    def merchant_sell_pack_entry(
        self,
        entry: GridEntry,
        *,
        merchant: str = "lucino",
    ) -> tuple[bool, str, list[LogEvent | AudioEvent]]:
        """Sell a placed `10x4` pack entry to Lucino (equipment) or Jahns (consumables)."""
        if self.player is None:
            return (False, "No active hero.", [])
        p = self.player
        if entry not in p.pack_grid.entries:
            return (False, "Item is no longer in your pack.", [])
        it = entry.item
        is_cons = is_consumable_item(it)
        if merchant == "lucino" and is_cons:
            return (False, "I forge iron, friend — sell phials and scrolls to Jahns down the lane!", [])
        if merchant == "jahns" and not is_cons:
            return (False, "Keep the steel for Lucino's forge — I only reclaim alchemical phials and scrolls!", [])

        p.pack_grid.remove_entry(entry)
        sync_legacy_views(p)
        p.gold += it.sell_price
        self.record_merchant_buyback(merchant, it, it.sell_price)
        if merchant == "lucino":
            say = self._merchant_quip("lucino", "sell", "Aye, fair trade. Coin is yours, steel is mine.")
            log = LogEvent(f"Sold {it.name} to Lucino for {it.sell_price} GP.", "loot")
        else:
            say = self._merchant_quip("jahns", "sell", "Ah, always glad to reclaim a good corked phial!")
            log = LogEvent(f"Sold {it.name} to Jahns for {it.sell_price} GP.", "loot")
        return (True, say, [AudioEvent("sfx", "gold_coins", loop=False), log])

    def merchant_sell_stash_entry(
        self,
        entry: GridEntry,
        *,
        merchant: str = "lucino",
    ) -> tuple[bool, str, list[LogEvent | AudioEvent]]:
        """Sell a placed `10x8` Fieldenberg Iron Stash entry directly to Lucino (equipment) or Jahns (consumables)."""
        if self.player is None:
            return (False, "No active hero.", [])
        p = self.player
        if entry not in p.stash_grid.entries:
            return (False, "Item is no longer in your Iron Stash.", [])
        it = entry.item
        is_cons = is_consumable_item(it)
        if merchant == "lucino" and is_cons:
            return (False, "I forge iron, friend — sell phials and scrolls to Jahns down the lane!", [])
        if merchant == "jahns" and not is_cons:
            return (False, "Keep the steel for Lucino's forge — I only reclaim alchemical phials and scrolls!", [])

        p.stash_grid.remove_entry(entry)
        sync_legacy_views(p)
        p.gold += it.sell_price
        self.record_merchant_buyback(merchant, it, it.sell_price)
        if merchant == "lucino":
            say = self._merchant_quip("lucino", "sell", "Aye, fair trade. Coin is yours, steel is mine.")
            log = LogEvent(f"Sold {it.name} from Iron Stash to Lucino for {it.sell_price} GP.", "loot")
        else:
            say = self._merchant_quip("jahns", "sell", "Ah, always glad to reclaim a good corked phial!")
            log = LogEvent(f"Sold {it.name} from Iron Stash to Jahns for {it.sell_price} GP.", "loot")
        return (True, say, [AudioEvent("sfx", "gold_coins", loop=False), log])

    MERCHANT_BUYBACK_CAP: int = 8

    def record_merchant_buyback(self, merchant: str, item: Item, price_paid: int) -> None:
        """Push a recently sold item onto the merchant's Buyback stack (exact GP refund, up to 8 items)."""
        mkey = "jahns" if merchant in ("jahns", "chemist") else "lucino"
        bucket = self._merchant_buyback.setdefault(mkey, [])
        bucket.insert(0, (item, max(0, int(price_paid))))
        if len(bucket) > self.MERCHANT_BUYBACK_CAP:
            del bucket[self.MERCHANT_BUYBACK_CAP :]

    def merchant_buyback_items(self, merchant: str) -> list[tuple[Item, int]]:
        """Return list of `(Item, exact_price_gp)` currently available for Buyback from `merchant` (newest first)."""
        mkey = "jahns" if merchant in ("jahns", "chemist") else "lucino"
        return list(self._merchant_buyback.get(mkey, []))

    def merchant_buyback(
        self,
        merchant: str,
        idx: int = 0,
        *,
        target_xy: tuple[int, int] | None = None,
    ) -> tuple[bool, str, list[LogEvent | AudioEvent]]:
        """Reclaim a recently sold item from `merchant` at index `idx` for the exact GP received."""
        if self.player is None:
            return (False, "No active hero.", [])
        p = self.player
        mkey = "jahns" if merchant in ("jahns", "chemist") else "lucino"
        bucket = self._merchant_buyback.get(mkey, [])
        if not (0 <= idx < len(bucket)):
            return (False, "Nothing left to buy back.", [])
        it, price = bucket[idx]
        if p.gold < price:
            return (False, f"Need {price} GP to buy back {it.name}.", [])

        if target_xy is not None:
            if not p.pack_grid.can_place(it, target_xy[0], target_xy[1]):
                return (False, "That pack space is blocked—drop onto open cells.", [])
            p.pack_grid.place_at(it, target_xy[0], target_xy[1])
        else:
            if is_consumable_item(it):
                # Prefer an open Quick Belt slot if available, otherwise auto-place into 10x4 Pack!
                slots = ensure_belt_slots_len(p)
                open_b = next((bi for bi, s in enumerate(slots) if s is None), None)
                if open_b is not None:
                    slots[open_b] = it
                    sync_belt_counts(p)
                elif p.pack_grid.add_auto(it) is None:
                    return (False, "Belt and pack are both full—free a 1×1 slot first.", [])
            else:
                if p.pack_grid.add_auto(it) is None:
                    gw, gh = item_grid_size(it)
                    return (False, f"No {gw}×{gh} room left in your pack to buy back {it.name}!", [])

        bucket.pop(idx)
        p.gold -= price
        sync_legacy_views(p)
        who = "Jahns" if mkey == "jahns" else "Lucino"
        say = (
            "There you go—cork still tight and untouched!"
            if mkey == "jahns"
            else "No harm done, friend—kept it warm right behind the counter."
        )
        evs: list[LogEvent | AudioEvent] = [
            AudioEvent("sfx", "gold_coins", loop=False),
            LogEvent(f"Bought back {it.name} from {who} for {price} GP.", "loot"),
        ]
        return (True, say, evs)

    # Small-batch Fieldenberg merchant stock caps (restocks on a new in-game day or after >= 12 delve turns).
    # Prevents 30-potion / 15-scroll hoarding so Potions, Dungeon Camp, and Fieldenberg Town remain a real triad!
    MERCHANT_BATCH_CAPS: dict[str, int] = {
        "jahns:potions_of_healing": 4,
        "jahns:potions_of_strength": 2,
        "jahns:antidotes": 3,
        "jahns:elixirs": 2,
        "jahns:town_portals": 2,
        "oswin:town_portals": 1,
        "oswin:potions_of_healing": 2,
        "fieldenberg:camp_kits": 3,
    }

    def ensure_merchant_stock(self) -> bool:
        """Initialize or refresh Fieldenberg merchant small-batch stock on a new day or after a dungeon delve.

        Returns True if a fresh restock just occurred.
        """
        if self.player is None:
            return False
        p = self.player
        needs_refresh = (
            p.merchant_restock_day <= 0
            or not p.merchant_stock
            or p.world_day > p.merchant_restock_day
            or p.delve_turns_since_restock >= 12
        )
        if needs_refresh:
            p.merchant_stock = dict(self.MERCHANT_BATCH_CAPS)
            p.merchant_restock_day = p.world_day
            p.delve_turns_since_restock = 0
            return True
        # Backfill any newly added stock keys cleanly for older saves
        for k, cap in self.MERCHANT_BATCH_CAPS.items():
            if k not in p.merchant_stock:
                p.merchant_stock[k] = cap
        return False

    def merchant_stock_cap(self, stock_key: str) -> int:
        return int(self.MERCHANT_BATCH_CAPS.get(stock_key, 0))

    def merchant_stock_left(self, stock_key: str) -> int:
        if self.player is None:
            return 0
        self.ensure_merchant_stock()
        return max(0, int(self.player.merchant_stock.get(stock_key, 0)))

    def _consume_merchant_stock(self, stock_key: str) -> bool:
        if self.player is None:
            return False
        self.ensure_merchant_stock()
        cur = int(self.player.merchant_stock.get(stock_key, 0))
        if cur <= 0:
            return False
        self.player.merchant_stock[stock_key] = cur - 1
        return True

    def merchant_buy_camp_kit(
        self,
        *,
        target_xy: tuple[int, int] | None = None,
        merchant: str = "oswin",
    ) -> tuple[bool, str, list[LogEvent | AudioEvent]]:
        """Purchase one `2x1` Camp Kit (dry kindling, oilcloth bedroll & striker) from Oswin or the Tavern."""
        if self.player is None:
            return (False, "No active hero.", [])
        p = self.player
        stock_key = "fieldenberg:camp_kits"
        if self.merchant_stock_left(stock_key) <= 0:
            return (
                False,
                "Out of dry kindling & oilcloth for now—check back tomorrow or after your next delve.",
                [],
            )
        it = Item.from_catalog(self.data, "CampKit")
        cost = int(it.buy_price)
        if p.gold < cost:
            return (False, f"Short on coin—a Camp Kit costs {cost} GP.", [])

        if target_xy is not None:
            if not p.pack_grid.can_place(it, target_xy[0], target_xy[1]):
                return (False, "Need an open 2×1 space in your pack for a Camp Kit.", [])
            p.pack_grid.place_at(it, target_xy[0], target_xy[1])
        else:
            if p.pack_grid.add_auto(it) is None:
                return (False, "Pack needs a free 2×1 horizontal space for a Camp Kit!", [])

        sync_legacy_views(p)
        self._consume_merchant_stock(stock_key)
        p.gold -= cost
        who = "Jenna" if merchant == "tavern" else "Oswin"
        say = (
            "Dry split pine and waxed oilcloth — mind ye do not kindle it in an open hall if ye wish to wake."
            if merchant == "tavern"
            else "Seasoned birch and flint, a grand bundle — burns low and quiet, so long as the dark does not scent the smoke!"
        )
        evs: list[LogEvent | AudioEvent] = [
            AudioEvent("sfx", "gold_coins", loop=False),
            LogEvent(f"Bought a Camp Kit from {who} for {cost} GP (packed 2×1).", "loot"),
        ]
        return (True, say, evs)

    def merchant_buy_consumable(
        self,
        attr: str,
        *,
        price: int | None = None,
        target_xy: tuple[int, int] | None = None,
        merchant: str = "jahns",
    ) -> tuple[bool, str, list[LogEvent | AudioEvent]]:
        """Purchase 1 belt/pack consumable from Jahns or Oswin (enforcing realistic small-batch stock)."""
        if self.player is None or attr not in BELT_ITEM_ID_BY_ATTR:
            return (False, "Unknown consumable.", [])
        p = self.player
        stock_key = f"{'oswin' if merchant == 'oswin' else 'jahns'}:{attr}"
        if stock_key in self.MERCHANT_BATCH_CAPS and self.merchant_stock_left(stock_key) <= 0:
            sold_quip = (
                "Sold my whole batch for today, friend — return tomorrow or after a delve!"
                if merchant == "jahns"
                else "Clean sold out of those until my next cart rolls up the pass!"
            )
            return (False, sold_quip, [])
        iid = BELT_ITEM_ID_BY_ATTR[attr]
        it = Item.from_catalog(self.data, iid)
        cost = int(price) if price is not None else int(it.buy_price)
        if p.gold < cost:
            quip = "Ah now, a touch light in the purse there, friend!" if merchant == "jahns" else "Short a few coins for that bargain!"
            return (False, quip, [])

        if target_xy is not None:
            if not p.pack_grid.can_place(it, target_xy[0], target_xy[1]):
                return (False, "That pack cell is already occupied.", [])
            p.pack_grid.place_at(it, target_xy[0], target_xy[1])
            backfill_belt_from_pack(p, attr)
            sync_legacy_views(p)
            where = "pack"
        else:
            to_belt, _to_pack, overflow = add_consumable_to_player(self.data, p, attr, 1)
            if overflow:
                return (False, "Belt and pack are both full! Clear a 1×1 cell first.", [])
            where = "belt" if to_belt else "pack reserve"

        if stock_key in self.MERCHANT_BATCH_CAPS:
            self._consume_merchant_stock(stock_key)
        p.gold -= cost
        if merchant == "jahns":
            say = self._merchant_quip("jahns", "buy", "A grand choice, friend — mind you keep the cork seated tight!")
            who = "Jahns"
        else:
            say = "A grand bargain — cheaper than Jahns's counter, only mind you do not tell him I undercut his ink!" if attr == "town_portals" else "Tastes of crushed juniper and mountain iron, and works a charm."
            who = "Oswin"
        evs: list[LogEvent | AudioEvent] = [
            AudioEvent("sfx", "gold_coins", loop=False),
            LogEvent(f"Bought {it.name} from {who} for {cost} GP (placed in {where}).", "loot"),
        ]
        return (True, say, evs)

    def inventory_place_belt(self, slot_idx: int, item: Item) -> tuple[bool, Item | None, str]:
        """Place or swap a held consumable into freeform belt slot `slot_idx` (`0..5`)."""
        if self.player is None:
            return (False, None, "No active hero.")
        ok, prev, msg = place_item_in_belt_slot(self.player, slot_idx, item)
        return (ok, prev, msg)

    def inventory_take_belt(self, slot_idx: int) -> tuple[bool, Item | None, str]:
        """Pick up the consumable in freeform belt slot `slot_idx` (`0..5`) onto the drag cursor."""
        if self.player is None:
            return (False, None, "No active hero.")
        it = remove_item_from_belt_slot(self.player, slot_idx)
        if it is None:
            return (False, None, "Belt slot is empty.")
        return (True, it, f"Picked up {it.name} from Belt [{slot_idx + 1}].")

    def inventory_move_pack_to_belt(
        self,
        entry: GridEntry,
        target_slot: int | None = None,
    ) -> tuple[bool, str]:
        """Quick-move (Shift-click) or place a pack consumable into the 6-slot Diablo Belt."""
        if self.player is None:
            return (False, "No active hero.")
        return move_pack_entry_to_belt(self.player, entry, target_slot=target_slot)

    def inventory_move_belt_to_pack(
        self,
        slot_idx: int,
        target_xy: tuple[int, int] | None = None,
    ) -> tuple[bool, str]:
        """Quick-move (Shift-click) a belt consumable back into the 10x4 Pack Grid."""
        if self.player is None:
            return (False, "No active hero.")
        return move_belt_slot_to_pack(self.player, slot_idx, target_xy=target_xy)

    def merchant_sell_belt_slot(self, slot_idx: int) -> tuple[bool, str, list[LogEvent | AudioEvent]]:
        """Sell the exact consumable sitting in belt slot `slot_idx` (`0..5`) to Jahns."""
        if self.player is None:
            return (False, "No active hero.", [])
        p = self.player
        slots = ensure_belt_slots_len(p)
        if not (0 <= slot_idx < BELT_SLOT_COUNT) or slots[slot_idx] is None:
            return (False, "That belt slot is empty.", [])
        it = slots[slot_idx]
        assert it is not None
        val = max(1, int(it.sell_price or (int(it.buy_price) // 2)))
        slots[slot_idx] = None
        sync_belt_counts(p)
        sync_legacy_views(p)
        p.gold += val
        self.record_merchant_buyback("jahns", it, val)
        say = self._merchant_quip("jahns", "sell", "Ah, grand! I shall restore that straight onto my shelf!")
        evs: list[LogEvent | AudioEvent] = [
            AudioEvent("sfx", "gold_coins", loop=False),
            LogEvent(f"Sold {it.name} from Belt [{slot_idx + 1}] to Jahns for {val} GP.", "loot"),
        ]
        return (True, say, evs)

    def merchant_sell_belt_consumable(self, attr: str) -> tuple[bool, str, list[LogEvent | AudioEvent]]:
        """Sell 1 consumable of type `attr` to Jahns (selling 1x1 pack reserves before ready belt slots)."""
        if self.player is None or attr not in BELT_ITEM_ID_BY_ATTR:
            return (False, "Unknown consumable.", [])
        p = self.player
        if total_consumable_count(p, attr) <= 0:
            return (False, "You have none of these remaining to sell.", [])
        iid = BELT_ITEM_ID_BY_ATTR[attr]
        it = Item.from_catalog(self.data, iid)
        removed = remove_consumable_from_player(p, attr, 1)
        if removed <= 0:
            return (False, "Nothing left to sell.", [])
        p.gold += it.sell_price
        self.record_merchant_buyback("jahns", it, it.sell_price)
        say = self._merchant_quip("jahns", "sell", "A fair trade, friend — uncracked glass is dear as silver!")
        evs: list[LogEvent | AudioEvent] = [
            AudioEvent("sfx", "gold_coins", loop=False),
            LogEvent(f"Sold {it.name} to Jahns for {it.sell_price} GP.", "loot"),
        ]
        return (True, say, evs)

    def effective_wyrd_sight(self, floor: DungeonFloor | None = None) -> float:
        """Compute active Wyrd-Sight threat-perception radius (tiles) after biome gloom modifiers."""
        if self.player is None:
            return 2.75
        base_sight = self.player.wyrd_sight
        fl = floor if floor is not None else self.floor
        if fl is None:
            return base_sight
        biome_id, _ = self.data.biome_for_floor(fl.level, in_pit=fl.is_pit)
        gloom = 0.0
        if fl.is_pit or biome_id == "pit":
            gloom = -0.55
        elif biome_id in ("deep_realms", "granite_sanctums"):
            gloom = -0.45
        return round(max(2.15, min(6.25, base_sight + gloom)), 2)

    def effective_torch_radius(self, floor: DungeonFloor | None = None) -> float:
        """Compute active physical torchlight pool radius (tiles) after biome gloom modifiers."""
        if self.player is None:
            return 2.10
        base_torch = self.player.torch_radius
        fl = floor if floor is not None else self.floor
        if fl is None:
            return base_torch
        biome_id, _ = self.data.biome_for_floor(fl.level, in_pit=fl.is_pit)
        gloom = 0.0
        if fl.is_pit or biome_id == "pit":
            gloom = -0.18
        elif biome_id in ("deep_realms", "granite_sanctums"):
            gloom = -0.22
        return round(max(1.75, min(3.20, base_torch + gloom)), 2)

    def _update_fov(self) -> None:
        """Recompute shadowcast visibility (Wyrd-Sight threat fringe) and torchlit explored tiles."""
        if self.player is None or self.floor is None:
            return
        p = self.player
        floor = self.floor
        sight = self.effective_wyrd_sight(floor)
        torch_r = self.effective_torch_radius(floor)
        # Wyrd-Sight threat fringe reaches ~3.6+ tiles on dungeon floors (scaled by WIS/INT/Level/allies)
        # so distant monsters glint with fair warning in the pitch-black beyond the tight torch pool.
        fov_radius = max(sight + 0.30, torch_r + 1.35) if floor.is_pit else max(3.65, sight + 0.65)
        fov_radius = min(6.25, fov_radius)
        in_boss_lair_chamber = (
            not floor.is_pit
            and floor.handcrafted
            and floor.level in (20, 24, 25, 26)
            and p.y <= 14
        )
        if in_boss_lair_chamber:
            fov_radius = 13.5
        self.visible_tiles = compute_fov(floor, (p.x, p.y), fov_radius)

        # Persist explored tiles (remembered fog-of-war) strictly within what the hero's torch actually
        # illuminated (+0.95 rim) — or the full illuminated boss lair chamber when crossing its threshold!
        fkey = floor.floor_key
        if not floor.is_pit:
            map_r_sq = (14.0 ** 2) if in_boss_lair_chamber else ((torch_r + 0.95) ** 2)
            existing = {tuple(pt) for pt in p.explored_tiles.get(fkey, [])}
            for tx, ty in self.visible_tiles:
                if (tx - p.x) ** 2 + (ty - p.y) ** 2 <= map_r_sq:
                    existing.add((tx, ty))
            p.explored_tiles[fkey] = [[tx, ty] for tx, ty in sorted(existing)]

        # Fair OSR Distant Shadow Perception: objects at distance >= dim_distance get ONE
        # 1d20 + WIS_mod + INT_mod//2 check against DC (10 + 3*(dist-2) + depth + pit).
        # Closing within 2 tiles always reveals clearly in close torchlight.
        pcfg = self.data.rules.get("osr_perception", {})
        dim_dist = int(pcfg.get("dim_distance", 3))
        base_dc = int(pcfg.get("base_dc", 10))
        dc_per_tile = int(pcfg.get("dc_per_tile_beyond_close", 3))
        pit_pen = int(pcfg.get("pit_dc_penalty", 2)) if floor.is_pit else 0
        depth_step = max(1, int(pcfg.get("depth_step_floors", 5)))
        max_depth_pen = int(pcfg.get("max_depth_dc_penalty", 3))
        depth_pen = min(max_depth_pen, floor.level // depth_step)
        perc_bonus = p.wisdom_modifier + (p.intelligence_modifier // 2)

        poi_tiles: set[tuple[int, int]] = set(floor.guardians.keys())
        for name, pos in floor.landmarks.items():
            if name not in ("staircase", "pit_landing", "elevator_landing", "teleporter_landing", "teleporter", "crimson_ghost_focal"):
                poi_tiles.add(pos)

        for tx, ty in poi_tiles:
            if (tx, ty) not in self.visible_tiles:
                continue
            dist = abs(tx - p.x) + abs(ty - p.y)
            key = (fkey, tx, ty)
            if in_boss_lair_chamber or dist < dim_dist:
                self._perception_rolls[key] = True
            elif key not in self._perception_rolls:
                roll = self.rng.d20()
                dc = base_dc + max(1, dist - (dim_dist - 1)) * dc_per_tile + depth_pen + pit_pen
                self._perception_rolls[key] = (roll == 20) or (roll != 1 and (roll + perc_bonus) >= dc)

    def is_tile_identified(self, tx: int, ty: int) -> bool:
        """Return True if an object at (tx, ty) is clearly identified vs an ambiguous distant shadow."""
        if self.player is None or self.floor is None:
            return True
        if (
            not self.floor.is_pit
            and self.floor.handcrafted
            and self.floor.level in (20, 24, 25, 26)
            and self.player.y <= 14
            and ty <= 13
        ):
            return True
        pcfg = self.data.rules.get("osr_perception", {})
        dim_dist = int(pcfg.get("dim_distance", 3))
        dist = abs(tx - self.player.x) + abs(ty - self.player.y)
        if dist < dim_dist:
            return True
        return self._perception_rolls.get((self.floor.floor_key, tx, ty), False)

    @staticmethod
    def _compass_direction(dx: int, dy: int) -> str:
        """Convert grid delta (dx, dy) into a true 16-point compass heading (22.5° sectors)."""
        if dx == 0 and dy == 0:
            return "shadows nearby"
        # Screen/grid coordinates: +x = east (0°), +y = south (90°), -x = west (180°), -y = north (270°)
        deg = math.degrees(math.atan2(dy, dx)) % 360.0
        sectors = (
            "east",
            "east-southeast",
            "southeast",
            "south-southeast",
            "south",
            "south-southwest",
            "southwest",
            "west-southwest",
            "west",
            "west-northwest",
            "northwest",
            "north-northwest",
            "north",
            "north-northeast",
            "northeast",
            "east-northeast",
        )
        idx = int((deg + 11.25) // 22.5) % 16
        return sectors[idx]

    def visible_misty_shadows(self) -> set[tuple[int, int]]:
        """Return all currently visible tile coordinates rendering as an unidentified misty shadow."""
        if self.player is None or self.floor is None:
            return set()
        p = self.player
        floor = self.floor
        visible = self.visible_tiles
        discovered = set(p.discovered_interactives)
        shadows: set[tuple[int, int]] = set()

        story_tag_map = {
            "encounter_sikira": "encounter_sikira",
            "encounter_the_party": "encounter_the_party",
        }
        skip_landmarks = {
            "teleporter",
            "teleporter_landing",
            "elevator_landing",
            "pit_landing",
            "deaf_one_portal_gate",
            "encounter_deaf_one_1",
            "encounter_deaf_one_2",
        }

        pit_pfx = "pit " if floor.is_pit else ""
        for lkey, (lx, ly) in floor.landmarks.items():
            if lkey in skip_landmarks or (lx, ly) not in visible:
                continue
            if lkey == "treasure_chest" and f"level {floor.level} {pit_pfx}treasure chest" in discovered:
                continue
            if lkey == "quantum_treasure_chest" and f"level {floor.level} {pit_pfx}quantum treasure chest" in discovered:
                continue
            if lkey == "altar" and f"level {floor.level} {pit_pfx}altar" in discovered:
                continue
            if lkey in (
                "quantum_cube",
                "grey_misty_cube",
                "iron_safe",
                "fallen_adventurer",
                "scrying_obelisk",
                "wishing_well",
                "black_mirror",
                "runic_forge",
            ) and f"level {floor.level} {pit_pfx}{lkey.replace('_', ' ')}" in discovered:
                continue
            if lkey in story_tag_map:
                if story_tag_map[lkey] not in discovered:
                    shadows.add((lx, ly))
                continue
            if lkey in ("elite_monster", "legendary_monster", "wicked_queen"):
                tag = "wicked_queen" if lkey == "wicked_queen" else f"level {floor.level} {'elite' if lkey == 'elite_monster' else 'legendary'}"
                if tag not in discovered and not self.is_tile_identified(lx, ly):
                    shadows.add((lx, ly))
                continue
            is_open_exit = (lkey == "exit" and self.is_exit_cleared(floor.level))
            if lkey in ("staircase", "town_staircase") or is_open_exit:
                continue
            if not self.is_tile_identified(lx, ly):
                shadows.add((lx, ly))

        active_gpos = self.active_guardian_pos if self.mode in (GameMode.COMBAT, GameMode.PROMPT) else None
        for gx, gy in floor.guardians.keys():
            if (gx, gy) in visible and (gx, gy) != active_gpos and not self.is_tile_identified(gx, gy):
                shadows.add((gx, gy))

        if self.pursuer is not None and self.mode != GameMode.COMBAT:
            px_m, py_m = self.pursuer["pos"]
            if (px_m, py_m) in visible and not self.is_tile_identified(px_m, py_m):
                shadows.add((px_m, py_m))

        return shadows

    def _collect_misty_shadow_sightings(self) -> list[LogEvent]:
        """Emit evocative directional Chronicle prose when newly sighted misty shadows enter view."""
        if self.player is None or self.floor is None:
            return []
        p = self.player
        fkey = self.floor.floor_key
        current_shadows = self.visible_misty_shadows()

        # Find shadows newly entering view on this floor visit (nearest first)
        unannounced = [
            pos for pos in current_shadows
            if (fkey, pos[0], pos[1]) not in self._announced_shadows
        ]
        if not unannounced:
            return []

        unannounced.sort(key=lambda pos: abs(pos[0] - p.x) + abs(pos[1] - p.y))

        templates = self.data.lore_data.get("misty_shadow_sightings") or [
            "To the {direction}, a shroud of black mist conceals either fortune or peril.",
            "A ring of dark fog lingers to the {direction}—too dim to tell treasure, trap, or threat.",
            "Something sits hidden in a knot of shadow to the {direction}, refusing to yield its shape.",
            "To the {direction}, a smear of creeping gloom blurs whatever occupies that space.",
            "You catch the faint outline of something to the {direction}, cloaked in impenetrable mist.",
        ]

        logs: list[LogEvent] = []
        used_dirs: set[str] = set()
        for tx, ty in unannounced:
            self._announced_shadows.add((fkey, tx, ty))
            direction = self._compass_direction(tx - p.x, ty - p.y)
            # Keep Chronicle crisp: at most 1 line per distinct compass direction (max 2 per step)
            if direction in used_dirs or len(logs) >= 2:
                continue
            used_dirs.add(direction)
            candidates = [i for i in range(len(templates)) if i not in self._recent_shadow_phrases]
            if not candidates:
                candidates = list(range(len(templates)))
            pick = self.rng.choice(candidates)
            self._recent_shadow_phrases.append(pick)
            logs.append(LogEvent(templates[pick].format(direction=direction), "lore"))

        return logs

    def _collect_identified_monster_sightings(self) -> list[LogEvent]:
        """Emit 'To the {direction} you see a {monster_name}.' when a monster is clearly spotted from afar."""
        if self.player is None or self.floor is None:
            return []
        p = self.player
        floor = self.floor
        fkey = floor.floor_key
        visible = self.visible_tiles
        active_gpos = self.active_guardian_pos if self.mode in (GameMode.COMBAT, GameMode.PROMPT) else None

        spotted: list[tuple[int, int, str, str]] = []
        for (gx, gy), ginfo in floor.guardians.items():
            if (gx, gy) not in visible or (gx, gy) == active_gpos:
                continue
            if not self.is_tile_identified(gx, gy):
                continue
            if (fkey, gx, gy) in self._announced_monsters:
                continue
            if ginfo.get("kind") == "bounty" and ginfo.get("bounty_name"):
                b_name = str(ginfo["bounty_name"])
                b_rank = str(ginfo.get("bounty_rank_label") or "Elite")
                b_spec = str(ginfo.get("bounty_species") or "")
                b_label = f"{b_name} ({b_rank} {b_spec})".strip() if b_spec else b_name
                spotted.append((gx, gy, "your bounty quarry:", b_label))
                continue
            mid = str(ginfo.get("monster_id") or "")
            mdata = self.data.monsters.get(mid, {})
            m_name = str(mdata.get("name") or mid or "monster")
            a_an = str(mdata.get("a_an") or ("an" if m_name[:1].lower() in "aeiou" else "a"))
            spotted.append((gx, gy, a_an, m_name))

        discovered = set(p.discovered_interactives)
        for lkey in ("elite_monster", "legendary_monster", "wicked_queen"):
            pos = floor.landmarks.get(lkey)
            if pos is None or pos not in visible or not self.is_tile_identified(pos[0], pos[1]):
                continue
            tag = "wicked_queen" if lkey == "wicked_queen" else f"level {floor.level} {'elite' if lkey == 'elite_monster' else 'legendary'}"
            if tag in discovered or (fkey, pos[0], pos[1]) in self._announced_monsters:
                continue
            if lkey == "wicked_queen":
                spotted.append((pos[0], pos[1], "", "Queen Jannbrielle the Wicked"))
            else:
                mid = floor.landmark_monsters.get(lkey, "")
                mdata = self.data.monsters.get(mid, {})
                base_name = str(mdata.get("name") or mid or "monster")
                prefix = "Elite" if lkey == "elite_monster" else "Legendary"
                a_an = "an" if prefix == "Elite" else "a"
                spotted.append((pos[0], pos[1], a_an, f"{prefix} {base_name}"))

        if self.pursuer is not None and self.mode != GameMode.COMBAT:
            px_m, py_m = self.pursuer["pos"]
            if (px_m, py_m) in visible and self.is_tile_identified(px_m, py_m) and (fkey, px_m, py_m) not in self._announced_monsters:
                pm = self.pursuer["monster"]
                m_name = pm.display_name
                a_an = getattr(pm, "a_an", "") or ("an" if m_name[:1].lower() in "aeiou" else "a")
                spotted.append((px_m, py_m, a_an, m_name))

        if not spotted:
            return []

        spotted.sort(key=lambda item: abs(item[0] - p.x) + abs(item[1] - p.y))
        logs: list[LogEvent] = []
        for tx, ty, a_an, m_name in spotted:
            self._announced_monsters.add((fkey, tx, ty))
            direction = self._compass_direction(tx - p.x, ty - p.y)
            noun = f"{a_an} {m_name}".strip()
            logs.append(LogEvent(f"To the {direction} you see {noun}.", "lore"))
        return logs

    def _guardian_approach_log(self, ginfo: dict[str, Any], *, was_seen_clearly: bool) -> LogEvent:
        """Use shadow-ambush prose only when the guardian emerged unseen; otherwise narrate closing in."""
        if ginfo.get("kind") == "bounty" and ginfo.get("bounty_name"):
            b_name = str(ginfo["bounty_name"])
            b_rank = str(ginfo.get("bounty_rank_label") or "Elite")
            b_spec = str(ginfo.get("bounty_species") or "")
            tag = f", the {b_rank} {b_spec}," if b_spec else ""
            return LogEvent(f"{b_name}{tag} snarls and steps forward to meet you!", "warning")
        if not was_seen_clearly:
            return LogEvent("A lurking guardian steps out from the shadows of the chamber!", "warning")
        mid = str(ginfo.get("monster_id") or "")
        mdata = self.data.monsters.get(mid, {})
        m_name = str(mdata.get("name") or mid or "monster")
        return LogEvent(f"The {m_name} closes in to block your path!", "warning")

    def explored_set(self) -> set[tuple[int, int]]:
        """Return explored (memory) tiles for the current floor."""
        if self.player is None or self.floor is None or self.floor.is_pit:
            return set(self.visible_tiles)
        return {tuple(pt) for pt in self.player.explored_tiles.get(self.floor.floor_key, [])}

    def _describe_floor_tile(self, floor: DungeonFloor, x: int, y: int) -> str:
        """Describe `(x, y)` on `floor` using only tiles discovered or currently in Wyrd-Sight."""
        if self.floor is not None and floor.floor_key == self.floor.floor_key:
            known = self.explored_set() | self.visible_tiles
        elif self.player is not None and not floor.is_pit:
            known = {tuple(pt) for pt in self.player.explored_tiles.get(floor.floor_key, [])}
        else:
            known = set(self.visible_tiles)
        base = describe_location(self.data, floor, x, y, known_tiles=known)
        if (
            self.player is not None
            and not floor.is_pit
            and floor.landmarks.get("elevator_landing") == (x, y)
            and f"level {floor.level} elevator grate revealed" in self.player.discovered_interactives
        ):
            return f"{base} A rusted iron elevator grate lies flush and bolted shut beneath your boots."
        return base

    def can_step_direction(self, direction: str) -> bool:
        """Return True if the player can currently step 1 tile in `direction` without hitting a wall/corner."""
        if self.player is None:
            return False
        delta = DIR_DELTAS.get(direction.strip().lower())
        if delta is None:
            return False
        if self.mode == GameMode.TOWN:
            return self.town.can_step(
                self.player.town_x,
                self.player.town_y,
                delta[0],
                delta[1],
                town_stage=self.player.town_expansion_stage,
                unlocked_stairways=self.player.unlocked_town_stairways,
            )
        if self.floor is None or self.mode != GameMode.EXPLORING:
            return False
        return can_step_diagonal(self.floor, self.player.x, self.player.y, delta[0], delta[1])

    def compute_path_to(self, goal: tuple[int, int]) -> list[tuple[int, int]]:
        """Compute clean 8-way A* path (with no corner-cutting) for left-click movement in Town or Dungeon."""
        if self.player is None:
            return []
        if self.mode == GameMode.TOWN:
            p = self.player
            st = p.town_expansion_stage
            ust = p.unlocked_town_stairways
            origin = (p.town_x, p.town_y)
            target = goal
            if not self.town.is_walkable(target[0], target[1], town_stage=st, unlocked_stairways=ust):
                b = self.town.building_at_click(
                    target[0], target[1], unlocked_stairways=ust, town_stage=st
                )
                if b is not None:
                    target = self.town.nearest_walkable_door(b, origin, town_stage=st, unlocked_stairways=ust)
                else:
                    npc = self.town.npc_at_click(target[0], target[1], town_stage=st)
                    if npc is not None:
                        target = self.town.nearest_talk_tile(npc, origin, town_stage=st, unlocked_stairways=ust)
            steps = find_town_path_8way(self.town, origin, target, town_stage=st, unlocked_stairways=ust)
            return [(tx, ty) for _, tx, ty in steps]
        if self.floor is None or self.mode != GameMode.EXPLORING:
            return []
        return find_path_8way(
            self.floor,
            (self.player.x, self.player.y),
            goal,
            explored_only=self.explored_set() | self.visible_tiles,
        )

    # -----------------------------------------------------------------------
    # Session Lifecycle: New Game, Load Game, Save Game
    # -----------------------------------------------------------------------

    def _reset_session_state(self) -> None:
        """Clear all transient per-run engine caches before starting or loading a character."""
        self.active_monster = None
        self.last_combat_tile = None
        self._floor_dropped_chests.clear()
        self._floor_satchels.clear()
        self._merchant_buyback = {"lucino": [], "jahns": []}
        self.pending_spoils_tray = None
        self.current_prompt = None
        self.current_cutscene = None
        self._cutscene_queue.clear()
        self._post_prompt_queue.clear()
        self._perception_rolls.clear()
        self._announced_shadows.clear()
        self._announced_monsters.clear()
        self._recent_shadow_phrases.clear()
        self.pursuer = None
        self._stalk_rolled.clear()
        self.active_pursuer_room_id = None
        self._pending_augment_points = 0
        self._last_finished_hero_level = (
            (self.player.name, int(self.player.level)) if self.player is not None else None
        )
        self.last_combat_summary.clear()
        self._pending_beat_recovery_events.clear()
        self._bar_chat_turns.clear()
        self._last_bar_line.clear()
        self.pending_teleporter_fx = None
        self.pending_town_portal_fx = None
        self.pending_chest_open_fx = None
        self.pending_exit_unseal_fx = None
        self.pending_hero_aura_fx = None
        self.pending_town_bell_ring = False
        self.pending_town_celebration = False
        self.pending_crimson_vanish_fx = None
        self.pending_queen_demise = None
        self._cube_resonance.clear()
        self._cube_studied.clear()
        self._bounty_board_nonce = 0
        self.encounter_text.reset_history()
        self.log_history.clear()

    def play_intro_prologue(self) -> StepResult:
        """Queue 'The Fall of Tinbar' intro crawl from the Splash/Title screen and return cleanly to Title."""
        self._queue_cutscene("introduction", after=lambda: [AudioEvent("music", "sad_cello", loop=True)])
        return self._finish([])

    def new_game(
        self,
        name: str,
        stats: dict[str, int] | None = None,
        world_seed: int | None = None,
        *,
        skip_intro: bool = True,
        appearance: dict[str, str] | None = None,
    ) -> StepResult:
        """Create a new character and enter the Town of Fieldenberg."""
        cleaned = name.strip()
        min_len = int(self.data.rules["starting_stats"]["min_name_length"])
        if len(cleaned) < min_len:
            return self._finish([LogEvent(f"Character name must be at least {min_len} characters.", "warning")])

        chosen_stats = stats or dict(self.data.rules["starting_stats"]["defaults"])
        seed = world_seed if world_seed is not None else self.rng.randint(1000, 9_999_999)
        self.player = PlayerState.create_new(self.data, cleaned, chosen_stats, seed, appearance=appearance)
        is_playtest = cleaned.lower() in {"playtest", "misfit", "godmode", "sandbox"}
        if is_playtest:
            self._apply_playtest_loadout(self.player)
        self._reset_session_state()

        # Prepare Level 1 staircase start coordinates (do not cast FOV until seated on staircase!)
        f1 = self._load_current_floor(update_fov=False)
        sx, sy = f1.landmarks["staircase"]
        self.player.x, self.player.y = sx, sy
        self._update_fov()
        self.player.in_town = True
        self.mode = GameMode.TOWN
        self._place_in_town(self.data.town(self.player.town_id).spawn_tile)

        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            LogEvent(f"{self.player.name} of Tinbar arrives at the town of Fieldenberg.", "lore"),
        ]
        if is_playtest:
            events.append(
                LogEvent(
                    "PLAYTEST SANDBOX ACTIVE — Invulnerable ON, all 29 Quantum Spells unlocked, and full arsenal stowed in pack! Press [F9] anytime to warp depths, spawn foes, or toggle godmode.",
                    "system",
                )
            )
            events.append(AudioEvent("music", "town", loop=True))
        elif skip_intro:
            events.append(AudioEvent("music", "town", loop=True))
        else:
            self._queue_cutscene("introduction", after=lambda: [AudioEvent("music", "town", loop=True)])
        return self._finish(events)

    def load_saved_game(self, path: Path) -> StepResult:
        """Load a permanent Fieldenberg save or consume a one-shot dungeon suspend file."""
        was_suspend = is_suspend_path(path)
        self.player = load_game(path, consume_suspend=True)
        self._reset_session_state()
        overflowed_gear = reconcile_grids_from_legacy(self.player)
        migrated_cons = migrate_legacy_consumables_to_pack(self.data, self.player)
        # v1.0 save compatibility: smoothly convert legacy Lv 20 max_qu=1000 saves & backfill Stealth on saved boots
        if not self.player.is_playtest and self.player.maximum_quantum_units >= 999:
            ratio = (
                self.player.quantum_units / float(self.player.maximum_quantum_units)
                if self.player.maximum_quantum_units > 0
                else 1.0
            )
            self.player.recalculate_max_qu(self.data)
            self.player.quantum_units = max(0, min(self.player.maximum_quantum_units, int(round(self.player.maximum_quantum_units * ratio))))
        for it in (
            [self.player.boots]
            + list(self.player.pack.get("Boots", []))
            + [e.item for e in (self.player.pack_grid.entries if self.player.pack_grid else []) if e.item.item_type == "Boots"]
            + [e.item for e in (self.player.stash_grid.entries if self.player.stash_grid else []) if e.item.item_type == "Boots"]
        ):
            if it.id in self.data.items and it.stealth == 0:
                cat_st = int(self.data.items[it.id].get("stealth", 0))
                if cat_st > 0:
                    it.stealth = cat_st
        self._load_current_floor()
        self.town = self.data.town(self.player.town_id)

        if self.player.in_town:
            self.mode = GameMode.TOWN
            self._place_in_town()
            music = "town"
            msg = f"Loaded {self.player.name} (Lv {self.player.level}) in Fieldenberg."
        else:
            if not self._is_valid_town_position((self.player.town_x, self.player.town_y)):
                self.player.town_x, self.player.town_y = self.town.spawn_tile
            self.mode = GameMode.EXPLORING
            music = "pit" if self.player.in_a_pit else "dungeon"
            if was_suspend:
                msg = (
                    f"Resumed suspended delve for {self.player.name} (Lv {self.player.level}) on Depth {self.player.dungeon_level} "
                    f"— one-shot suspend consumed. Return to Fieldenberg to forge a permanent save."
                )
            else:
                msg = f"Loaded {self.player.name} (Lv {self.player.level}) on Depth {self.player.dungeon_level}."
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            LogEvent(msg, "system"),
            AudioEvent("music", music, loop=True),
        ]
        if overflowed_gear or migrated_cons:
            events.append(
                LogEvent(
                    "Your gear and belt reserves were neatly packed into your 10×4 pack and Fieldenberg's Iron Coffer (nothing lost).",
                    "info",
                )
            )
        return self._finish(events)

    def save_current_game(self, *, allow_dungeon: bool = False) -> StepResult:
        """Persist permanent player + world state to JSON (Fieldenberg Town only unless milestone-allowed)."""
        if self.player is None:
            return self._finish([LogEvent("No active character to save.", "warning")])
        if (not self.player.in_town) and (not allow_dungeon):
            return self._finish(
                [
                    LogEvent(
                        "Permanent saves can only be forged in Fieldenberg (use Suspend & Quit to pause mid-delve).",
                        "warning",
                    )
                ]
            )
        save_game(self.player, save_dir=self.save_dir)
        return self._finish([LogEvent(f"{self.player.name} saved to disk.", "system")])

    def suspend_current_game(self) -> StepResult:
        """Write a single-use dungeon suspend snapshot that auto-deletes when resumed (prevents save-scumming)."""
        if self.player is None:
            return self._finish([LogEvent("No active character to suspend.", "warning")])
        save_suspend_game(self.player, save_dir=self.save_dir)
        return self._finish(
            [
                LogEvent(
                    f"Suspended {self.player.name} on Depth {self.player.dungeon_level} (one-shot resume — deletes on load).",
                    "system",
                )
            ]
        )

    def dismiss_cutscene(self) -> StepResult:
        """Advance past the active cutscene plate."""
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []
        if self.current_cutscene is None:
            return self._finish(events)

        after_cb = self._cutscene_after
        self.current_cutscene = None
        self._cutscene_after = None

        # Restore default mode before running callback (which may start combat or prompt)
        if self.mode == GameMode.CUTSCENE:
            if self.active_monster is not None:
                self.mode = GameMode.COMBAT
            elif self.player is None:
                self.mode = GameMode.TITLE
            elif self.player.hit_points <= 0 and self._ds_failures >= 3:
                self.mode = GameMode.GAME_OVER
            elif self.player.in_town:
                self.mode = GameMode.TOWN
            else:
                self.mode = GameMode.EXPLORING

        if after_cb is not None:
            events.extend(after_cb())
        return self._finish(events)

    def respond(self, choice_key: str) -> StepResult:
        """Feed a user's choice into the active PendingPrompt (case-insensitive — Bug 6 fixed!)."""
        if self.current_prompt is None or self._prompt_handler is None:
            return self._finish([])
        key = choice_key.strip().lower()
        handler = self._prompt_handler
        events = handler(key)
        return self._finish(events)

    # -----------------------------------------------------------------------
    # Town of Fieldenberg (Navigable Tristram-Style Hub + Buildings & Landmarks)
    # -----------------------------------------------------------------------

    def _is_valid_town_position(self, tile: tuple[int, int]) -> bool:
        """Return True if `tile` is walkable in `self.town` and reachable from `spawn_tile`."""
        assert self.player is not None
        p = self.player
        st = p.town_expansion_stage
        ust = p.unlocked_town_stairways
        if not self.town.is_walkable(tile[0], tile[1], town_stage=st, unlocked_stairways=ust):
            return False
        if tile == self.town.spawn_tile:
            return True
        from sauengard.core.town import find_town_path_8way
        return bool(find_town_path_8way(self.town, self.town.spawn_tile, tile, town_stage=st, unlocked_stairways=ust))

    def _place_in_town(self, tile: tuple[int, int] | None = None) -> None:
        """Load the hero's current town map and place them on a guaranteed walkable, reachable tile."""
        assert self.player is not None
        p = self.player
        p.floor_camps_used.clear()
        p.caught_unawares_turns = 0
        self.ensure_merchant_stock()
        st = p.town_expansion_stage
        ust = p.unlocked_town_stairways
        self.town = self.data.town(p.town_id)
        if tile is not None and self._is_valid_town_position(tile):
            p.town_x, p.town_y = tile
        elif not self._is_valid_town_position((p.town_x, p.town_y)):
            p.town_x, p.town_y = self.town.spawn_tile
        self.current_location_note = self.town.describe_tile(
            p.town_x, p.town_y, portal_active=p.town_portal_exists, unlocked_stairways=ust, town_stage=st
        )
        if p.celebration_pending and self.mode == GameMode.TOWN:
            p.celebration_pending = False
            self.pending_town_celebration = True

    def _leave_town_building(self, action: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Close a town interior/landmark prompt and step the hero cleanly onto the building's exit tile."""
        assert self.player is not None
        p = self.player
        st = p.town_expansion_stage
        ust = p.unlocked_town_stairways
        b = self.town.building_by_action(action)
        if b is not None and not action.startswith("cemetery_") and (p.town_x, p.town_y) in b.door_tiles:
            if self.town.is_walkable(b.exit_tile[0], b.exit_tile[1], town_stage=st, unlocked_stairways=ust):
                p.town_x, p.town_y = b.exit_tile
        self._clear_prompt(GameMode.TOWN)
        self.current_location_note = self.town.describe_tile(
            p.town_x, p.town_y, portal_active=p.town_portal_exists, unlocked_stairways=ust, town_stage=st
        )
        return [AudioEvent("music", "town", loop=True)]

    def _building_enter_sfx(self, action: str) -> list[AudioEvent]:
        """Return the active doorway or construction-site SFX cue for a town building."""
        b = self.town.building_by_action(action)
        if b is None:
            return []
        st = self.player.town_expansion_stage if self.player is not None else 0
        if b.is_under_construction(st):
            return [AudioEvent("sfx", b.construction_sfx, loop=False)] if b.construction_sfx else []
        if b.enter_sfx:
            return [AudioEvent("sfx", b.enter_sfx, loop=False)]
        return []

    def interact_town_critter(self, critter_id: str) -> StepResult:
        """Interact with an outdoor town critter (e.g. pet Shannon the tavern hound or greet a perched raven)."""
        if self.player is None:
            return self._finish([])
        cr = self.town.critter_by_id(critter_id)
        if cr is None:
            return self._finish([])
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []
        if cr.interact_sfx:
            events.append(AudioEvent("sfx", cr.interact_sfx, loop=False))
        line = self._pick_fresh_line(
            f"critter:{cr.id}",
            list(cr.interact_lines),
            fallback=f"You pause quietly beside {cr.name}.",
        )
        events.append(LogEvent(line, "lore"))
        return self._finish(events)

    def town_action(self, action: str) -> StepResult:
        """Dispatch an extensible town building, NPC, landmark, critter, or service action."""
        assert self.player is not None
        act = action.strip().lower()
        if self.player.forced_portal:
            self.player.forced_portal = False
            return self.open_tavern()

        if act.startswith("critter:"):
            return self.interact_town_critter(act.split(":", 1)[1])
        if act.startswith("npc:"):
            return self.talk_to_town_npc(act.split(":", 1)[1])
        if act.startswith("ally:"):
            return self.talk_to_town_ally(act.split(":", 1)[1])
        if act.startswith("side_stairway:"):
            try:
                lvl = int(act.split(":", 1)[1])
            except ValueError:
                return self._finish([])
            if lvl not in self.player.unlocked_town_stairways:
                return self._finish([])
            res = self._prompt_side_stairway(lvl)
            res.events.extend(self._building_enter_sfx(act))
            return res
        if act in ("d", "descend", "e", "enter", "dungeon"):
            return self.enter_dungeon()
        if act == "crypt":
            res = self._prompt_crypt_entrance()
            res.events.extend(self._building_enter_sfx("dungeon"))
            return res
        if act == "portal":
            if self.player.town_portal_exists:
                return self.enter_dungeon()
            return self._finish([LogEvent("The plaza runes lie quiet — no Town Portal is open.", "info")])
        if act in ("t", "tavern"):
            res = self.open_tavern()
            res.events.extend(self._building_enter_sfx("tavern"))
            return res
        if act in ("b", "blacksmith"):
            res = self.open_blacksmith()
            res.events.extend(self._building_enter_sfx("blacksmith"))
            return res
        if act == "forge_annex":
            st = self.player.town_expansion_stage
            b = self.town.building_by_action("forge_annex")
            if b is not None and b.is_under_construction(st):
                res = self._prompt_construction_site(b)
                res.events.extend(self._building_enter_sfx("forge_annex"))
                return res
            if st >= 4:
                res = self.open_blacksmith(
                    quip="Aye, welcome to the new tempering hearth! Bring me honest mundane steel, and I shall forge it Masterwork."
                )
                res.events.extend(self._building_enter_sfx("forge_annex"))
                return res
            return self._finish([])
        if act == "curio_cart":
            st = self.player.town_expansion_stage
            b = self.town.building_by_action("curio_cart")
            if b is not None and b.is_under_construction(st):
                res = self._prompt_construction_site(b)
                res.events.extend(self._building_enter_sfx("curio_cart"))
                return res
            if st >= 2:
                res = self.open_curio_cart()
                res.events.extend(self._building_enter_sfx("curio_cart"))
                return res
            return self._finish([])
        if act in ("c", "chemist"):
            res = self.open_chemist()
            res.events.extend(self._building_enter_sfx("chemist"))
            return res
        if act == "well":
            return self._prompt_village_well()
        if act == "cairn":
            return self._prompt_memorial_cairn()
        if act == "stash":
            res = self._prompt_town_stash()
            res.events.extend(self._building_enter_sfx("stash"))
            return res
        if act == "shrine":
            return self._prompt_tinbar_shrine()
        if act in (
            "cemetery_mausoleum",
            "cemetery_obelisk",
            "cemetery_sarcophagus",
            "cemetery_morrison_slab",
            "cemetery_poe_monument",
        ):
            return self._prompt_cemetery_epitaph(act)
        if act in ("s", "save"):
            return self.save_current_game()
        if act in ("i", "inventory", "m", "manage"):
            return self.open_equipment_manager()
        return self._finish([LogEvent("Walk to a building doorway or click any structure in Fieldenberg.", "info")])

    def talk_to_town_npc(self, npc_id: str) -> StepResult:
        """Open a reactive outdoor conversation with a Fieldenberg townsfolk NPC."""
        if self.player is None:
            return self._finish([])
        if npc_id == "crypt_watchman":
            return self._prompt_watchman_dialogue()
        if npc_id == "tinbar_refugee":
            return self._prompt_refugee_dialogue()
        return self._finish([])

    def _prompt_watchman_dialogue(self, *, reply_note: str | None = None) -> StepResult:
        """Old Crypt Watchman Bramwell — counts delvers, tracks your kill tally, & warns of the current biome."""
        assert self.player is not None
        p = self.player
        _, bcfg = self.data.biome_for_floor(p.dungeon_level, in_pit=False)
        biome_name = str(bcfg.get("name", "the Catacombs"))
        hurt = p.hit_points < max(1, int(p.maximum_hit_points * 0.55)) or p.poisoned or p.necrotic

        if reply_note:
            body = reply_note
        elif hurt:
            body = (
                "Bramwell lifts his flickering lantern-staff, squinting at the blood and soot on your gear.\n\n"
                "\"Aye — ye still stand upright, at least. Do not bleed upon my cobbles, friend. "
                "Jenna keeps a warm bed and clean bandages at the Slumbering Bear — mind ye do not descend again in rags.\""
            )
        elif p.last_slain_boss:
            body = (
                "Bramwell taps his iron lantern-staff on the cobbles and lets out a rare, approving bark of laughter.\n\n"
                f"\"Word reached the gate before ye did — ye truly laid {p.last_slain_boss} in the dirt! "
                f"Folk in the square no longer bolt their shutters at dusk. Forty winters upon this watch, {p.name}, "
                "and I never thought I should see the mountain lose its grip.\""
            )
        elif p.town_expansion_stage in (1, 3):
            body = (
                "Bramwell tilts his head toward the rhythmic sawing and hammering ringing across the square.\n\n"
                "\"Hear that din? Timber rising in Fieldenberg instead of funeral cairns. "
                f"Folk reckon the road stands safe enough to build anew — and we both ken whose blade paid for it, {p.name}.\""
            )
        elif p.town_expansion_stage >= 4:
            body = (
                "Bramwell looks south across the newly lit road lanterns and the bright blaze of Lucino's expanded forge.\n\n"
                f"\"Look upon this hamlet now, {p.name}. Trade wagons, warm iron, and folk laughing past sunset. "
                f"Forty-seven went down before ye — 'tis ye who brought Fieldenberg back to life.\""
            )
        elif p.last_bounty_victim:
            body = (
                "Bramwell nods slowly, resting his gauntleted hands on his lantern-staff.\n\n"
                f"\"Aye, I saw {p.last_bounty_victim} struck from the Notice Board. The draft off the stairs has been quieter ever since. "
                f"Keep pressing into Depth {p.dungeon_level} ({biome_name}), and do not let yer guard falter.\""
            )
        elif p.dungeon_level >= 10:
            body = (
                "Bramwell lowers his hood as pale mist curls past the iron portcullis behind him.\n\n"
                f"\"Depth {p.dungeon_level} — {biome_name}. Forty winters I have kept watch upon this gate, {p.name}, "
                "and never seen the stone sweat Wyrd frost like tonight. Whatever waits beneath, end it.\""
            )
        elif p.vanquished_foes >= 20:
            body = (
                "Bramwell taps a notched slate hanging from his belt and lets out a dry chuckle.\n\n"
                f"\"Aye, {p.vanquished_foes} beasts laid low in the dark — and ye still walk out upon yer own two feet. "
                f"Down at Depth {p.dungeon_level} ({biome_name}), is it? Ye are forged of sterner iron than most.\""
            )
        else:
            body = (
                "The weathered watchman leans on his tall iron lantern-staff beside the Black Mountain Crypt.\n\n"
                "\"Bramwell is my name. I tally who passes beneath the portcullis, and I tally who climbs back up. "
                "The second column is ever shorter. Keep yer blade keen and yer wits sharp.\""
            )

        prompt = PendingPrompt(
            kind="town_npc_watchman",
            title="BRAMWELL — OLD CRYPT WATCHMAN",
            body=body,
            portrait="portrait.watchman",
            options=[
                PromptOption("depths", f"Ask about Depth {p.dungeon_level} ({biome_name})"),
                PromptOption("tally", "Ask about his tally of delvers"),
                PromptOption("leave", "Bid Bramwell farewell"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True, "accent": [218, 166, 94]},
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice in ("depths", "d"):
                if p.dungeon_level <= 3:
                    pool = [
                        "\"The upper Catacombs look plain enough until a pack of goblins corners ye or a pit gives way beneath yer boots. Mind the corners — and watch for old stairs leading back up.\"",
                        "\"Hear whispers in the mist on Level 1 or 2? Do not pursue every shadow blindly. Some hoards guard iron safes, and some shadows bite back.\"",
                    ]
                elif p.dungeon_level <= 6:
                    pool = [
                        "\"The Dwarf Tunnels below Depth 4? Heavy stone, heavier brutes. Dark dwarves, trolls, and hobgoblin captains strike like cart-horses. Lucino's finest steel pays for itself down there.\"",
                        "\"Mind the old dwarven forges and shimmering cubes in those tunnels. Half the relics below shall bless yer blade; the other half shall chew yer fingers off.\"",
                    ]
                elif p.dungeon_level <= 10:
                    pool = [
                        "\"Deep Realms — where the dark elves weave Quantum snares and giants shake the ceilings. Keep a Scroll of Wyrd Reprieve dry upon yer belt. Pride carries naught a corpse up ten flights.\"",
                        "\"Folk say a Crimson Ghost haunts the lower halls from time to time. Should ye spy a grinning red skull floating from the dark, strike it with all the strength ye command.\"",
                    ]
                else:
                    pool = [
                        "\"Past Depth 10, the Granite Sanctums belong to Queen Jannbrielle's court. Bring every ally who will stand beside ye — and do not hesitate when the final door locks behind ye.\"",
                        "\"Ancient dragons, morbid kings, and Wyrdness thick enough to taste of copper. If any soul can break the Wicked Queen's hold upon these hills, 'tis ye.\"",
                    ]
                line = self._pick_fresh_line(f"bramwell_depths_{min(4, (p.dungeon_level - 1) // 3)}", pool)
                self._prompt_watchman_dialogue(reply_note=line)
                return [LogEvent(f"Bramwell: {line}", "lore")]
            if choice in ("tally", "t"):
                if p.vanquished_foes == 0:
                    tally_line = (
                        "Bramwell holds up his chalk-slate. \"Forty-seven delvers went down since first frost. "
                        "Nine climbed back up. Ye have not bloodied yer blade below yet — see that ye become the tenth.\""
                    )
                else:
                    allies_n = len(p.active_allies())
                    ally_note = (
                        f" Having {allies_n} loyal {'companion' if allies_n == 1 else 'companions'} at yer back tilts the odds nicely."
                        if allies_n > 0
                        else " If ye have not yet spoken with the wanderers in the Slumbering Bear, do so — lone heroes fill the cairn fastest."
                    )
                    tally_line = (
                        f"Bramwell scratches a neat mark onto his slate. \"Level {p.level}, {p.vanquished_foes} beasts laid low, "
                        f"and ye still breathe mountain air.{ally_note}\""
                    )
                self._prompt_watchman_dialogue(reply_note=tally_line)
                return [LogEvent(tally_line, "lore")]
            self._clear_prompt(GameMode.TOWN)
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _prompt_refugee_dialogue(self, *, reply_note: str | None = None) -> StepResult:
        """Tinbar Refugee Maren — remembers Tinbar before the fall & reflects hope back to the hero."""
        assert self.player is not None
        p = self.player
        hurt = p.hit_points < max(1, int(p.maximum_hit_points * 0.55)) or p.poisoned or p.necrotic
        hints_found = sum(1 for flag in (p.boss_hint_1, p.boss_hint_2, p.boss_hint_3) if flag)

        if reply_note:
            body = reply_note
        elif hurt:
            body = (
                "Maren draws her patched blue shawl tighter and looks up from the glowing brazier in alarm.\n\n"
                f"\"Ah, {p.name}! You are pale as birch-ash and bleeding through your armor. "
                "Please — let Jenna tend your wounds at the Slumbering Bear before you go near that mountain again.\""
            )
        elif p.last_slain_boss:
            body = (
                "Maren clasps her hands warmly as embers rise from the brazier, an unguarded smile brightening her face.\n\n"
                f"\"Every soul in the square heard you felled {p.last_slain_boss}, {p.name}! "
                "For the first night since we fled Tinbar, I slept straight through without waking to nightmares.\""
            )
        elif p.town_expansion_stage >= 4:
            body = (
                "Maren gazes fondly across the lantern-lit square toward Oswin's wagon and Lucino's roaring tempering annex.\n\n"
                f"\"Look upon Fieldenberg tonight, {p.name}. Warm lanterns down the south road, honest trade, and folk speaking of spring again. "
                "You did not merely fight the dark below — you restored to us a home.\""
            )
        elif p.town_expansion_stage in (1, 3):
            body = (
                "Maren breathes in the scent of fresh-sawn pine drifting over the brazier smoke.\n\n"
                f"\"That scent of sawed timber and hammering... my husband kept a carpenter's stall in Tinbar, {p.name}. "
                "Hearing Fieldenberg build anew makes my heart ache — in the very best way.\""
            )
        elif p.last_bounty_victim:
            body = (
                "Maren smiles gently over the amber coals.\n\n"
                f"\"Jenna told us you put an end to {p.last_bounty_victim}. "
                "Folk in the Slumbering Bear truly laughed over their supper tonight — every soul here knows you watch over us.\""
            )
        elif p.dungeon_level >= 10 or hints_found >= 2:
            body = (
                "Firelight dances across Maren's tired eyes as she warms her hands above the iron brazier.\n\n"
                f"\"Word travels swiftly round Fieldenberg, {p.name} of Tinbar. Folk say you have uncovered the Wicked Queen's "
                "trail deep beneath the Black Mountain. Even the widows light candles in their windows tonight.\""
            )
        else:
            body = (
                "Maren stands beside the crackling iron brazier, holding her hands over the amber coals.\n\n"
                f"\"Warm yourself a moment, {p.name}. There are few of us left who still remember the scent of "
                "Tinbar's bakeries before the black smoke rolled down the ridge.\""
            )

        prompt = PendingPrompt(
            kind="town_npc_refugee",
            title="MAREN — REFUGEE OF FALLEN TINBAR",
            body=body,
            portrait="portrait.refugee",
            options=[
                PromptOption("tinbar", "Remember Tinbar together"),
                PromptOption("village", "Ask how Fieldenberg is holding up"),
                PromptOption("leave", "Share a warm word and step away"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True, "accent": [146, 178, 214]},
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice in ("tinbar", "t"):
                pool = [
                    "\"On autumn evenings in Tinbar, the bell-tower chimed at dusk and children raced past the stone fountain with lanterns. We never imagined Queen Jannbrielle's shadow could cross the river in a single night.\"",
                    "\"My husband kept a carpenter's stall near Tinbar's north gate. All I managed to carry out through the ash was this wool shawl and a brass thimble. Still — we live yet, and someone has walked up the Black Mountain to answer back.\"",
                    "\"When the wind blows south off the pines, I almost think I hear Tinbar's old mill-wheel turning. Bring an end to the Wyrdness below, and perhaps we shall rebuild along the river someday.\"",
                ]
                line = self._pick_fresh_line("maren_tinbar", pool)
                self._prompt_refugee_dialogue(reply_note=line)
                return [LogEvent(f"Maren: {line}", "lore")]
            if choice in ("village", "v"):
                if p.dungeon_level >= 6:
                    pool = [
                        "\"The nights have grown colder since the mist began spilling from the Crypt. Even Shannon sleeps closer to the Inn door now — though Lucino's forge fire keeps every heart warm.\"",
                        "\"Jahns says the water in the square well still tastes pure, the stars be thanked. Every soul in Fieldenberg knows your name now — only promise you shall climb back up those stairs.\"",
                    ]
                else:
                    pool = [
                        "\"Fieldenberg is a rough little mountain hamlet, yet it bears a warm heart. Jenna shares extra stew with the folk who lost everything in Tinbar, and Lucino mends broken hinges for naught between forging blades.\"",
                        "\"Have you met Shannon by the Inn porch? That old hound walked all the way up from the valley with the first refugees. Give him a scratch behind the ears — it brings grand luck before a delve.\"",
                    ]
                line = self._pick_fresh_line("maren_village", pool)
                self._prompt_refugee_dialogue(reply_note=line)
                return [LogEvent(f"Maren: {line}", "lore")]
            self._clear_prompt(GameMode.TOWN)
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def talk_to_town_ally(self, ally_id: str) -> StepResult:
        """Chat with a recruited companion relaxing at their signature spot in Fieldenberg."""
        if self.player is None:
            return self._finish([])
        p = self.player
        ally = next((a for a in p.active_allies() if a.id == ally_id), None)
        if ally is None:
            return self._finish([])
        spot = self.town.ally_spot(ally.id)
        pool = list(spot.chat_lines) if (spot and spot.chat_lines) else [
            f"{ally.name} nods steadily. \"Whenever you are ready to descend, I stand right behind you.\""
        ]
        if ally.id == "vozzbozz" and p.quantum_units >= p.maximum_quantum_units:
            pool = [ln for ln in pool if "replenish your quantum units" not in ln.lower()]
            pool.append(
                "Vozzbozz eyes the faint violet crackle around your gauntlets and smiles. "
                "\"Your Quantum reserves are brim-full—whenever you give the word, we are ready to descend.\""
            )
        accent = list(spot.accent_rgb) if spot is not None else [212, 174, 96]
        subtitle = spot.subtitle if spot is not None else f"Lv {ally.level} Companion"

        def _open_chat(line: str) -> None:
            body = (
                f"{line}\n\n"
                f"Readiness: HP {ally.hit_points}/{ally.maximum_hit_points}  •  "
                f"AC {ally.armor_class}  •  Weapon: {ally.wielded_weapon.name}\n"
                "Will automatically rejoin your party formation the moment you descend."
            )
            prompt = PendingPrompt(
                kind="town_ally_chat",
                title=f"{ally.name.upper()} — {subtitle.split('—')[0].strip().upper()}",
                body=body,
                portrait=ally.portrait,
                options=[
                    PromptOption("chat", "Talk a while longer"),
                    PromptOption("leave", "See you at the gate"),
                ],
                allow_cancel=True,
                context={"pointer_menu": True, "accent": accent},
            )

            def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                if choice in ("chat", "c", "t"):
                    nxt = self._pick_fresh_line(f"town_ally:{ally.id}", pool)
                    _open_chat(nxt)
                    return [LogEvent(nxt, "lore")]
                self._clear_prompt(GameMode.TOWN)
                return []

            self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

        first_line = self._pick_fresh_line(f"town_ally:{ally.id}", pool)
        _open_chat(first_line)
        return self._finish([LogEvent(first_line, "lore")])

    def _prompt_crypt_entrance(self) -> StepResult:
        """Show the grimdark Black Mountain Crypt archway confirmation prompt before descending."""
        assert self.player is not None
        p = self.player
        if p.town_portal_exists:
            body = (
                "Cold drafts sigh out from beneath the ancient portcullis of the Black Mountain Crypt. "
                "Twin iron sconces flicker over worn granite steps leading down into the dark.\n\n"
                f"Note: Your shimmering Town Portal to Depth {p.dungeon_level} still stands open in the village square "
                "if you wish to step straight back to where you left off."
            )
            descend_label = f"Descend the Crypt Stairs (Depth {p.dungeon_level})"
        elif p.queen_slain and p.dungeon_level >= 26:
            body = (
                "Both Queen Jannbrielle and the Architect of Silence have fallen by your hand, yet a fractured "
                "obsidian stairwell still plunges endlessly beneath the Black Mountain.\n\n"
                f"The Shattered Depths await at Depth {p.dungeon_level}—yielding Veteran Levels (21-30), "
                "Abyssal Bounties, and +5 Mythic Relics for legends who dare push further."
            )
            descend_label = f"Plunge into The Shattered Depths (Depth {p.dungeon_level})"
        elif p.queen_slain and p.dungeon_level >= 21:
            body = (
                "Queen Jannbrielle's crown lies shattered, yet an unnatural hush rises from beneath her broken throne. "
                "The Deaf One's cold trail descends into black obsidian vaults beyond Depth 20.\n\n"
                f"Follow the Architect of Silence into The Deaf One's Sanctum (Depth {p.dungeon_level} of 25)."
            )
            descend_label = f"Enter The Deaf One's Sanctum (Depth {p.dungeon_level})"
        else:
            body = (
                "The towering stone archway of the Black Mountain Crypt yawns open before you, "
                "its rusted portcullis raised just enough for a single adventurer to slip beneath. "
                "From below rises the scent of damp slate, tallow, and old iron."
            )
            descend_label = (
                "Descend into the Black Mountain Crypt"
                if not p.first_descent_done
                else f"Descend into the Crypt (Depth {p.dungeon_level})"
            )

        options = [PromptOption("descend", descend_label)]
        if p.queen_slain and p.dungeon_level >= 21:
            options.append(PromptOption("revisit_1", "Revisit Depth 1 (Catacombs)"))
        options.append(PromptOption("leave", "Step Back into Fieldenberg"))

        prompt = PendingPrompt(
            kind="town_crypt",
            title="BLACK MOUNTAIN CRYPT",
            body=body,
            options=options,
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "accent": [186, 152, 255] if (p.queen_slain and p.dungeon_level >= 21) else [224, 96, 84],
                "icon_prop": "staircase",
            },
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice in ("descend", "d", "y"):
                self._clear_prompt(GameMode.TOWN)
                p.town_portal_exists = False
                res = self.enter_dungeon()
                return list(res.events)
            if choice == "revisit_1":
                self._clear_prompt(GameMode.TOWN)
                p.town_portal_exists = False
                p.dungeon_level = 1
                p.in_a_pit = False
                res = self.enter_dungeon()
                return list(res.events)
            return self._leave_town_building("dungeon")

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _prompt_side_stairway(self, level: int) -> StepResult:
        """Revealed hidden cliffside stairway beside the Black Mountain Crypt (2-way shortcut to Level 1/2)."""
        assert self.player is not None
        p = self.player
        side_action = f"side_stairway:{level}"
        b = self.town.building_by_action(side_action)
        title = (b.name if b is not None else f"ANCIENT CLIFFSIDE STAIRWAY (LV {level})").upper()
        flank = "west" if level == 1 else "east"
        body = (
            f"Tucked into the dark granite {flank} of the Black Mountain Crypt, the moss-draped stone stairway "
            f"you uncovered from below yawns open into the rock.\n\n"
            f"Worn steps plunge straight down to the ancient landing on Depth {level}."
        )
        if p.town_portal_exists:
            body += (
                f"\n\nNote: Descending these stairs will close your active Town Portal in the village square "
                f"(currently anchored on Depth {p.dungeon_level})."
            )

        prompt = PendingPrompt(
            kind="town_side_stairway",
            title=title,
            body=body,
            options=[
                PromptOption("descend", f"Descend the Cliffside Stairway (Depth {level})"),
                PromptOption("leave", "Step Back into Fieldenberg"),
            ],
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "accent": [224, 178, 96],
                "icon_prop": "staircase",
            },
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice in ("descend", "d", "y"):
                self._clear_prompt(GameMode.TOWN)
                res = self.enter_side_stairway(level)
                return list(res.events)
            return self._leave_town_building(side_action)

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _prompt_village_well(self, *, status_note: str | None = None) -> StepResult:
        """Fieldenberg Village Well — atmospheric alpine spring, dark-water omens, and wishing coin folklore (no healing)."""
        assert self.player is not None
        p = self.player
        needs_aid = (
            p.hit_points < p.maximum_hit_points
            or p.quantum_units < p.maximum_quantum_units
            or p.poisoned
            or p.necrotic
        )
        body = (
            "Moss-slicked ashlar stones ring the ancient well at the heart of Fieldenberg. "
            "Far below, meltwater from the high peaks of the Black Mountain gleams like dark silver.\n\n"
            + (
                "The alpine spring is crisp and pure, though cold water alone cannot mend torn flesh "
                "or purge dungeon rot—for real rest, Jenna keeps warm beds at the Slumbering Bear."
                if needs_aid
                else "A wooden bucket hangs from a tarred rope above the cold black shaft, smelling faintly of wet granite and pine."
            )
        )
        if status_note:
            body += f"\n\n{status_note}"

        prompt = PendingPrompt(
            kind="town_well",
            title="FIELDENBERG VILLAGE WELL",
            body=body,
            options=[
                PromptOption("drink", "Draw & Drink Cold Spring Water"),
                PromptOption("gaze", "Gaze Into the Dark Water"),
                PromptOption("toss", "Toss a Coin Into the Well (1 GP)", enabled=(p.gold >= 1)),
                PromptOption("leave", "Step Away"),
            ],
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "accent": [132, 198, 232],
                "icon_prop": "fountain",
            },
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice in ("drink", "d"):
                if needs_aid:
                    sips = [
                        "You haul up the cedar bucket and drink deeply. The icy alpine meltwater cuts the crypt dust from your throat, though your wounds still ache for a warm bed at the Slumbering Bear.",
                        "Cold mountain spring water washes the ash and iron tang from your mouth. Refreshing—but only proper rest at Jenna's Inn will knit bone and quiet the Wyrd.",
                    ]
                else:
                    sips = [
                        "You haul up the cedar bucket and drink deeply. Ice-cold alpine meltwater cuts the road dust from your throat and steadies your nerves.",
                        "You cup a handful of crisp mountain spring water—cold enough to ache your teeth, tasting faintly of slate and high snow.",
                    ]
                sip_line = self._pick_fresh_line("village_well_drink", sips)
                self._prompt_village_well(status_note=sip_line)
                return [
                    AudioEvent("sfx", "potion_drink", loop=False),
                    LogEvent(sip_line, "info"),
                ]
            if choice in ("gaze", "g"):
                visions = [
                    "Ripples cross the black mirror below. For a heartbeat you swear you see iron crowns sinking in green mist.",
                    "A pine needle drifts across the surface. Locals say the spring taps a vein older than Tinbar itself.",
                    "Your reflection stares back—steel-eyed and grim—before vanishing into the chill shadow of the mountain.",
                    "Far down the shaft, a pale blue spark flickers once against wet granite, like a lantern carried through flooded catacombs.",
                    "Cold air rises off the dark water, carrying the faint metallic tang of ancient dwarven stonework miles below.",
                ]
                if p.queen_slain:
                    visions.append(
                        "The water trembles to a silent subterranean pulse—far beneath the ruins, a deaf stillness listens back."
                    )
                elif p.dungeon_level >= 10:
                    visions.append(
                        "A pale silhouette crowned in black frost lingers behind your reflection for a single heartbeat, then dissolves into ripples."
                    )
                elif p.dungeon_level >= 5:
                    visions.append(
                        "Beneath your reflection, ghostly pale eyes open briefly in the emerald-black depths—and then the water stills."
                    )
                whisper = self._pick_fresh_line("village_well", visions)
                self._prompt_village_well(status_note=whisper)
                return [LogEvent(whisper, "lore")]
            if choice in ("toss", "t"):
                if p.gold < 1:
                    self._prompt_village_well(status_note="Your purse holds not a single copper to spare.")
                    return []
                p.gold -= 1
                coin_lines = [
                    "Your gold piece flashes once in the lanternlight before vanishing into the black shaft. Seconds later, a hollow plink echoes up from miles below.",
                    "The coin turns end-over-end into the dark water, sending pale silver rings widening against the moss-grown stone. Old Tinbar folk call it paying the mountain's toll.",
                    "A faint splash rises from the depths. For a breath, the draft from the shaft smells less of crypt-rot and more of high pine.",
                ]
                toss_note = self._pick_fresh_line("village_well_toss", coin_lines)
                self._prompt_village_well(status_note=toss_note)
                return [
                    AudioEvent("sfx", "gold_coins", loop=False),
                    LogEvent(toss_note, "lore"),
                ]
            return self._leave_town_building("well")

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _prompt_cemetery_epitaph(
        self,
        kind: str,
        *,
        status_note: str | None = None,
        poe_facing_reverse: bool | None = None,
    ) -> StepResult:
        """Interactive Carved Epitaph curios inside Fieldenberg's Southwest Necropolis."""
        assert self.player is not None
        p = self.player
        trophies = self.carved_boss_trophies()

        if kind == "cemetery_mausoleum":
            title = "Vault of the First Delvers"
            subtitle = "Fieldenberg Necropolis — Weathered Bronze Epitaph"
            body = (
                "Moss clings to the ashlar gable and hourglass-and-wreath pediment of Fieldenberg's oldest stone sepulchre. "
                "Beside the rusted wrought-iron grille, a verdigris bronze plaque remembers the first four delvers who entered "
                "the Black Mountain before Tinbar burned:\n\n"
                "  \"HERE LIE NO BONES—ONLY NAMES CARVED AGAINST THE FORGETTING.\n"
                "   • Captain Halvar Stone — Claimed by the Skeleton King's Ossuary (Depth 5)\n"
                "   • Mira the Lantern-Bearer — Lost to the Dwarven Deep-Faults (Depth 11)\n"
                "   • Brother Corvin — Silenced in the Long Hallway (Depth 20)\n"
                "   Walk soft beneath the mountain, traveler; stone remembers every footfall.\""
            )
            opts = [
                PromptOption("trace", "Trace the lower bronze warning"),
                PromptOption("peer", "Peer through the rusted iron grille"),
                PromptOption("leave", "Step back onto the cobbled lane"),
            ]
        elif kind == "cemetery_obelisk":
            title = "Obelisk of the Fallen"
            subtitle = "Fieldenberg Necropolis — Roll of the Black Mountain"
            deepest = max(1, int(getattr(p, "max_dungeon_level", p.dungeon_level) or p.dungeon_level))
            deed_line = (
                f"Your Own Living Mark: {p.name} (Lv {p.level}) — Deepest Reached: Depth {deepest}  •  "
                f"Foes Felled: {p.vanquished_foes}  •  Boss Trophies: {len(trophies)}"
            )
            if p.deaf_one_slain:
                deed_line += "\nBeneath the wreath, fresh chisel-strokes read: \"SILENCED THE ARCHITECT OF SILENCE.\""
            elif p.queen_slain:
                deed_line += "\nBeneath the wreath, fresh chisel-strokes read: \"BROKE THE REIGN OF QUEEN JANNBRIELLE.\""
            body = (
                "A tapering limestone obelisk rises above rusted iron bollards and creeping ivy. Beneath a carved "
                "winged hourglass and laurel wreath, shallow chiselled rows preserve the epitaphs of forgotten delvers:\n\n"
                "  • Ser Aldric of the Ash — \"He held the stair so two novices might climb home.\"\n"
                "  • Lyra of Tinbar — \"Her candle failed on Depth 12; her map still guides the living.\"\n"
                "  • Torin Flint-Hand — \"Broke his warhammer on an iron dragon and laughed at the dark.\"\n\n"
                f"{deed_line}"
            )
            opts = [
                PromptOption("stone", "Set a quiet river stone upon the plinth"),
                PromptOption("read", "Read the worn inscription along the base"),
                PromptOption("leave", "Step back onto the cobbled lane"),
            ]
        elif kind == "cemetery_morrison_slab":
            title = "ΚΑΤΑ ΤΟΝ ΔΑΙΜΟΝΑ ΕΑΥΤΟΥ"
            subtitle = "Fieldenberg Necropolis — Marble Bust & Weathered Slab"
            body = (
                "Beside the mossy gravel lane stands a weathered white-marble bust of a young poet with wind-swept curls, "
                "set upon a low pedestal at the head of a cracked flat grey ledger slab. Smooth river pebbles and two dried "
                "crimson petals rest near the tarnished bronze plaque:\n\n"
                "  \"ΚΑΤΑ ΤΟΝ ΔΑΙΜΟΝΑ ΕΑΥΤΟΥ\""
            )
            opts = [
                PromptOption("pebble", "Leave a smooth pebble beside the bronze plaque"),
                PromptOption("leave", "Step quietly back onto the lane"),
            ]
        elif kind == "cemetery_poe_monument":
            poe_bldg = self.town.building_by_id("cemetery_poe_monument") if hasattr(self.town, "building_by_id") else None
            poe_y = poe_bldg.y if poe_bldg is not None else 29
            facing_reverse = (p.town_y < poe_y) if poe_facing_reverse is None else bool(poe_facing_reverse)
            if facing_reverse:
                title = "Jam parce sepulto"
                subtitle = "Fieldenberg Necropolis — Reverse of the Raven-Carved Stone"
                body = (
                    "Standing behind the weathered pale-marble monument, you read the terse Latin plea cut cleanly "
                    "into the north face beneath creeping alpine moss:\n\n"
                    "  \"Jam parce sepulto\""
                )
            else:
                title = "Hic Tandem Felicis Conduntur Reliquae"
                subtitle = "Fieldenberg Necropolis — Raven-Carved Marble Stone"
                body = (
                    "Across the quiet graveyard stands an upright, gracefully arched pale-marble stone carved with a "
                    "solemn bas-relief raven above faded lines of chisel-work, dry autumn leaves gathered at its foot:\n\n"
                    "  \"Hic Tandem Felicis Conduntur Reliquae\""
                )
            opts = []
            if bool(getattr(p, "poe_offering_ready", False)):
                body += (
                    "\n\nFresh upon the mossy plinth rests a half-full dark bottle of aged cognac, a small crystal glass, "
                    "and three deep crimson roses—left in silence by the midnight visitor.\n"
                    "  • Amontillado's Edge — A sip of cellar fire that steadies the blade to strike first (+2 Initiative & +1 To-Hit).\n"
                    "  • Masque of the Red Death — A crimson rose holding pestilence and venom at bay (absorbs next poison or necrotic affliction)."
                )
                opts.append(
                    PromptOption(
                        "amontillado",
                        "Raise the Glass — Amontillado's Edge (+2 Init, +1 Hit)",
                    )
                )
                opts.append(
                    PromptOption(
                        "masque",
                        "Take a Crimson Rose — Masque of the Red Death (Venom/Rot Ward)",
                    )
                )
            opts.extend([
                PromptOption("other_side", "Step around to read the reverse face" if not facing_reverse else "Step around to read the front face"),
                PromptOption("leave", "Step quietly back onto the lane"),
            ])
        else:
            title = "Tomb of the Pale Alchemist"
            subtitle = "Fieldenberg Necropolis — Draped Urn & Carved Sarcophagus"
            body = (
                "Just beyond Jahns's garden wall rests a cracked limestone sarcophagus crowned by a shrouded stone urn. "
                "Dark ivy threads through deeply cut lettering along the side panel:\n\n"
                "  \"MASTER VAELEN — FIRST KEEPER OF FIELDENBERG'S ALEMBIC\n"
                "   He distilled cold starlight against the Wyrd, and walked the catacombs ten winters unharmed—\n"
                "   until a red-lit phantom crackling with dead lightning met him in the lower halls.\n"
                "   Heed his final ledger: when the torchlight turns to crimson static, strike hard or flee.\""
            )
            opts = [
                PromptOption("relief", "Examine the carved laurel & hourglass relief"),
                PromptOption("listen", "Pause in silence beside the draped urn"),
                PromptOption("leave", "Step back onto the cobbled lane"),
            ]

        prompt = PendingPrompt(
            kind=f"town_{kind}",
            title=f"{title}  —  {subtitle}" if kind in ("cemetery_morrison_slab", "cemetery_poe_monument") else f"{title.upper()}  —  {subtitle}",
            body=body,
            options=opts,
            context={
                "pointer_menu": True,
                "status_note": status_note or "",
            },
        )

        def _handle(choice: str) -> list[Any]:
            if choice in ("leave", "q", "esc") or (choice == "l" and kind != "cemetery_sarcophagus"):
                return self._leave_town_building(kind)
            if kind == "cemetery_morrison_slab":
                if choice in ("pebble", "p"):
                    lines = [
                        "You set a small grey river pebble beside the dried crimson petals. The marble bust answers only with quiet mountain wind.",
                        "The pebble settles gently against the mossy bronze edge beneath the chiselled Greek letters—ΚΑΤΑ ΤΟΝ ΔΑΙΜΟΝΑ ΕΑΥΤΟΥ.",
                    ]
                    note = self._pick_fresh_line("cemetery_morrison_pebble", lines)
                    self._prompt_cemetery_epitaph(kind, status_note=note)
                    return [AudioEvent("sfx", "scroll_read", loop=False), LogEvent(note, "lore")]
            elif kind == "cemetery_poe_monument":
                if choice in ("amontillado", "a") and bool(getattr(p, "poe_offering_ready", False)):
                    p.poe_offering_ready = False
                    p.poe_boon = {
                        "id": "amontillados_edge",
                        "name": "Amontillado's Edge",
                        "tagline": "A sip of cellar fire that steadies the blade to strike first.",
                        "initiative": 2,
                        "to_hit": 1,
                        "summary": "+2 INIT +1 HIT",
                    }
                    note = (
                        "You raise the small glass toward the carved stone raven and take a quiet sip of aged cognac. "
                        "Amontillado's Edge — A sip of cellar fire that steadies the blade to strike first (+2 Initiative, +1 To-Hit for your next delve)!"
                    )
                    self._prompt_cemetery_epitaph(kind, status_note=note, poe_facing_reverse=facing_reverse)
                    return [AudioEvent("sfx", "poe_amontillado", loop=False), LogEvent(note, "lore")]
                if choice in ("masque", "m") and bool(getattr(p, "poe_offering_ready", False)):
                    p.poe_offering_ready = False
                    p.poe_boon = {
                        "id": "masque_of_the_red_death",
                        "name": "Masque of the Red Death",
                        "tagline": "A crimson rose holding pestilence and venom at bay.",
                        "charges": 1,
                        "summary": "ROSE WARD",
                    }
                    note = (
                        "You lift one crimson rose from the mossy plinth and tuck it beneath your cloak. "
                        "Masque of the Red Death — A crimson rose holding pestilence and venom at bay!"
                    )
                    self._prompt_cemetery_epitaph(kind, status_note=note, poe_facing_reverse=facing_reverse)
                    return [AudioEvent("sfx", "poe_masque_pickup", loop=False), LogEvent(note, "lore")]
                if choice in ("other_side", "o", "r"):
                    poe_b = self.town.building_by_id("cemetery_poe_monument") if hasattr(self.town, "building_by_id") else None
                    px = poe_b.x if poe_b is not None else 13
                    py = poe_b.y if poe_b is not None else 29
                    new_reverse = not facing_reverse
                    target_tx, target_ty = (px, py - 1) if new_reverse else (px, py + 1)
                    if hasattr(self.town, "is_walkable") and self.town.is_walkable(
                        target_tx, target_ty, town_stage=int(getattr(p, "town_expansion_stage", 0) or 0)
                    ):
                        p.town_x, p.town_y = target_tx, target_ty
                    log_line = (
                        "You step around behind the pale-marble monument to read its north face: \"Jam parce sepulto\"."
                        if new_reverse
                        else "You step around to the front of the raven-carved monument: \"Hic Tandem Felicis Conduntur Reliquae\"."
                    )
                    self._prompt_cemetery_epitaph(kind, poe_facing_reverse=new_reverse)
                    return [AudioEvent("sfx", "scroll_read", loop=False), LogEvent(log_line, "lore")]
            elif kind == "cemetery_mausoleum":
                if choice in ("trace", "t"):
                    lines = [
                        "Your fingertips trace the tarnished bottom verse: \"Count your torches before Depth 10; the dark beneath the dwarf-halls drinks oil twice as fast.\"",
                        "Under a smear of lichen, a hurried scratch reads: \"Do not face Queen Jannbrielle alone—seek Sikira and the lost company first.\"",
                        "Cold bronze bites through your glove as you read the final line: \"No cross marks our rest—only iron, stone, and the mountain's long memory.\"",
                    ]
                    note = self._pick_fresh_line("cemetery_mausoleum_trace", lines)
                    self._prompt_cemetery_epitaph(kind, status_note=note)
                    return [AudioEvent("sfx", "scroll_read", loop=False), LogEvent(note, "lore")]
                if choice in ("peer", "p"):
                    lines = [
                        "Through the rusted iron bars, narrow moss-slick steps descend into dry darkness. Neat stone niches hold sealed ash urns—undisturbed for generations.",
                        "A chill draft rises from the stone stair inside, smelling faintly of dried cedar, candle-wax, and ancient mountain limestone.",
                    ]
                    note = self._pick_fresh_line("cemetery_mausoleum_peer", lines)
                    self._prompt_cemetery_epitaph(kind, status_note=note)
                    return [AudioEvent("sfx", "scroll_read", loop=False), LogEvent(note, "lore")]
            elif kind == "cemetery_obelisk":
                if choice in ("stone", "s"):
                    lines = [
                        "You place a smooth grey river pebble beside the carved laurel wreath. The necropolis raven watches silently from the far tomb.",
                        "The small stone clicks softly against the mossy plinth—an old Fieldenberg custom wishing safe footing to those who still walk below.",
                    ]
                    note = self._pick_fresh_line("cemetery_obelisk_stone", lines)
                    self._prompt_cemetery_epitaph(kind, status_note=note)
                    return [AudioEvent("sfx", "scroll_read", loop=False), LogEvent(note, "lore")]
                if choice in ("read", "r"):
                    lines = [
                        "Along the cracked lower step, an older hand carved: \"Hourglass empties, laurel fades; only the chronicle endures.\"",
                        "Half-buried in moss at the base, weathered runes mark the year Fieldenberg was founded atop the Black Mountain's shoulder.",
                    ]
                    note = self._pick_fresh_line("cemetery_obelisk_read", lines)
                    self._prompt_cemetery_epitaph(kind, status_note=note)
                    return [AudioEvent("sfx", "scroll_read", loop=False), LogEvent(note, "lore")]
            else:
                if choice in ("relief", "r"):
                    lines = [
                        "Beneath the carved laurel wreath, a tiny alembic and winged hourglass are chiseled side-by-side—Jahns still stamps the same mark on his elixir corks.",
                        "Someone—likely Jahns himself—recently brushed the dead pine needles from Master Vaelen's epitaph and tucked a sprig of dried silverleaf into the crack.",
                    ]
                    note = self._pick_fresh_line("cemetery_sarcophagus_relief", lines)
                    self._prompt_cemetery_epitaph(kind, status_note=note)
                    return [AudioEvent("sfx", "scroll_read", loop=False), LogEvent(note, "lore")]
                if choice in ("listen", "l"):
                    lines = [
                        "Only mountain wind moving through the wrought-iron railings and the distant, rhythmic ring of Lucino's hammer across the square.",
                        "For a fleeting moment, a faint violet hum drifts over the wall from Jahns's neighboring cottage—as though the old apprentice still keeps his master's vigil.",
                    ]
                    note = self._pick_fresh_line("cemetery_sarcophagus_listen", lines)
                    self._prompt_cemetery_epitaph(kind, status_note=note)
                    return [AudioEvent("sfx", "scroll_read", loop=False), LogEvent(note, "lore")]
            return self._leave_town_building(kind)

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def carved_boss_trophies(self) -> list[dict[str, Any]]:
        """Return carved Memorial Cairn trophy entries for major vanquished bosses & wyrms."""
        if self.player is None:
            return []
        epitaphs: dict[str, str] = {
            "SkeletonKing": "Shattered Crown of the Ossuary",
            "SpecterKing": "Silenced Sovereign of the Cold Drift",
            "MorbidKing": "Broken Banner of the Black Crypt",
            "SkeletalProphet": "Silenced Oracle of Ash & Bone",
            "ZombieProphet": "Hushed Herald of the Grave",
            "Gojira": "Felled Leviathan of the Deep Fault",
            "Leviathan": "Stilled Terror of the Sunken Vaults",
            "MorbidBehemoth": "Toppled Colossus of the Morbid Guard",
            "QuantumMaster": "Unraveled Savant of the Wyrd",
            "AncientDragon": "Crown-Skull of the Ancient Wyrm",
            "WickedQueenJannbrielle": "Shattered Scepter of Queen Jannbrielle",
            "AshAutokrator": "Cinder-Crown of the Ash Autokrator",
            "DeepWyrm": "Obsidian Fang of the Deep Wyrm",
            "TheDeafOne": "Shattered Tuning-Crown of the Architect of Silence",
        }
        trophies: list[dict[str, Any]] = []
        for mid, count in sorted(self.player.slain_counts.items()):
            # The Crimson Ghost is beyond death and never counted among slain trophies;
            # once respected (stage >= 3), his skull appears etched overnight on the monolith itself.
            if mid == "CrimsonGhost":
                continue
            cnt = int(count)
            if cnt <= 0:
                continue
            m_cfg = self.data.monsters.get(mid, {})
            m_name = str(m_cfg.get("name") or mid)
            low = f"{mid} {m_name}".lower()
            is_notable = (
                mid in epitaphs
                or "king" in low
                or "queen" in low
                or "dragon" in low
                or "prophet" in low
            )
            if not is_notable:
                continue
            epitaph = epitaphs.get(mid)
            if not epitaph:
                if "dragon" in low:
                    epitaph = f"Charred Scale-Mark of the {m_name}"
                elif "queen" in low:
                    epitaph = f"Broken Sigil of the {m_name}"
                else:
                    epitaph = f"Carved Cairn-Stone of the {m_name}"
            trophies.append(
                {
                    "id": mid,
                    "name": m_name,
                    "count": cnt,
                    "level": int(m_cfg.get("level", 1)),
                    "epitaph": epitaph,
                }
            )
        trophies.sort(key=lambda t: (-t["level"], t["name"]))
        return trophies

    def _bounty_depth_reference(self) -> int:
        """Return the deepest dungeon level reached by the active hero (unlocks Depths 21+ after Queen is slain)."""
        if self.player is None:
            return 1
        p = self.player
        best = max(1, int(p.dungeon_level), int(p.max_depth_reached))
        for k in list(p.explored_tiles.keys()) + list(p.cleared_rooms.keys()):
            if isinstance(k, str) and k.startswith("level_"):
                try:
                    best = max(best, int(k.split("_", 1)[1]))
                except ValueError:
                    pass
        if not p.queen_slain:
            return min(19, best)
        return 21 if best == 20 else best

    def _bounty_depth_bounds(self, bounty: dict[str, Any]) -> tuple[int, int]:
        """Return canonical (min_depth, max_depth) bounds for a bounty contract."""
        if "target_level" in bounty:
            raw_lvl = max(1, int(bounty["target_level"]))
            lvl = 19 if raw_lvl == 20 else raw_lvl
            return lvl, lvl
        if "min_depth" in bounty and "max_depth" in bounty:
            return int(bounty["min_depth"]), int(bounty["max_depth"])
        return 1, 1

    def _bounty_targets_for_depth(self, bounty: dict[str, Any], depth: int) -> list[str]:
        """Return canonical target monster ID(s) for `bounty` on dungeon `depth`."""
        min_d, max_d = self._bounty_depth_bounds(bounty)
        d = max(1, int(depth))
        if not (min_d <= d <= max_d):
            return []
        mid = str(bounty.get("monster_id", ""))
        if mid and mid in self.data.monsters:
            return [mid]
        return [str(tid) for tid in bounty.get("target_ids", []) if str(tid) in self.data.monsters]

    def _despawn_bounty_from_current_floor(self, bounty_id: str | None = None) -> None:
        """Remove any active unique bounty guardian from the currently loaded floor."""
        if self.floor is None:
            return
        to_remove = [
            pos
            for pos, ginfo in self.floor.guardians.items()
            if ginfo.get("kind") == "bounty"
            and (bounty_id is None or str(ginfo.get("bounty_id", "")) == bounty_id)
        ]
        for pos in to_remove:
            self.floor.guardians.pop(pos, None)

    def _ensure_bounty_targets_on_floor(self, floor: DungeonFloor) -> None:
        """Spawn the player's accepted unique bounty target ONLY when entering its assigned Level X."""
        if self.player is None or floor.is_pit or self._is_boss_lair_floor(floor):
            return
        p = self.player
        ab = p.active_bounty if isinstance(p.active_bounty, dict) else None
        active_bid = str(ab.get("id", "")) if ab is not None else ""

        # Strip any stale bounty guardian belonging to an abandoned/completed/other contract
        stale = [
            pos
            for pos, ginfo in floor.guardians.items()
            if ginfo.get("kind") == "bounty" and str(ginfo.get("bounty_id", "")) != active_bid
        ]
        for pos in stale:
            floor.guardians.pop(pos, None)

        if ab is None:
            return
        need = max(1, int(ab.get("count", 1)))
        cur = int(ab.get("progress", 0))
        if cur >= need:
            self._despawn_bounty_from_current_floor(active_bid)
            return

        target_lvl, _ = self._bounty_depth_bounds(ab)
        if floor.level != target_lvl:
            return

        mid = str(ab.get("monster_id") or (ab.get("target_ids") or [""])[0])
        if not mid or mid not in self.data.monsters:
            return

        # Already spawned on this floor?
        for ginfo in floor.guardians.values():
            if ginfo.get("kind") == "bounty" and str(ginfo.get("bounty_id", "")) == active_bid:
                return

        origin = floor.landmarks.get("entrance") or (p.x, p.y)
        det_rng = DiceRoller(seed=p.world_seed * 41 + floor.level * 19 + sum(ord(ch) for ch in active_bid))

        # Prefer replacing a stocked regular room guardian far from the entrance stairs
        reg_positions = [
            pos for pos, ginfo in sorted(floor.guardians.items())
            if ginfo.get("kind", "regular") == "regular"
        ]
        chosen_pos: tuple[int, int] | None = None
        chosen_rid: int = -1

        if reg_positions:
            reg_positions.sort(key=lambda pos: abs(pos[0] - origin[0]) + abs(pos[1] - origin[1]), reverse=True)
            top_slice = reg_positions[: max(1, (len(reg_positions) + 1) // 2)]
            chosen_pos = det_rng.choice(top_slice)
            chosen_rid = int(floor.guardians[chosen_pos].get("room_id", -1))
        else:
            # Level X was already cleared earlier — spawn the unique target in an open room tile far from entry!
            blocked = set(floor.landmarks.values()) | set(floor.guardians.keys()) | {(p.x, p.y)}
            room_tiles: list[tuple[tuple[int, int], int]] = []
            for room in floor.rooms:
                for ry in range(room.y + 1, room.y + room.h - 1):
                    for rx in range(room.x + 1, room.x + room.w - 1):
                        if (rx, ry) not in blocked and floor.is_walkable(rx, ry):
                            room_tiles.append(((rx, ry), int(room.room_id)))
            if not room_tiles:
                for ry in range(1, floor.height - 1):
                    for rx in range(1, floor.width - 1):
                        if (rx, ry) not in blocked and floor.is_walkable(rx, ry):
                            room_tiles.append(((rx, ry), -1))
            if room_tiles:
                room_tiles.sort(
                    key=lambda item: abs(item[0][0] - origin[0]) + abs(item[0][1] - origin[1]),
                    reverse=True,
                )
                far_slice = room_tiles[: max(1, min(12, len(room_tiles) // 3 or 1))]
                chosen_pos, chosen_rid = det_rng.choice(far_slice)

        if chosen_pos is None:
            return

        floor.guardians[chosen_pos] = {
            "monster_id": mid,
            "room_id": chosen_rid,
            "kind": "bounty",
            "bonus_chest": bool(ab.get("bonus_chest", False)),
            "bounty_id": active_bid,
            "bounty_name": str(ab.get("unique_name") or ab.get("title") or "Bounty Target"),
            "bounty_rank": str(ab.get("rank", "elite")),
            "bounty_rank_label": str(ab.get("rank_label", "Elite")),
            "bounty_species": str(ab.get("species_name") or self.data.monsters[mid].get("name", mid)),
        }

    def _ensure_crimson_ghost_on_floor(self, floor: DungeonFloor) -> None:
        """Place the secret Crimson Ghost Easter egg across his 3-stage arc (D15-19 apparition -> D26+ duels -> D32+ salutes)."""
        if self.player is None or floor.is_pit or floor.level == 20 or "CrimsonGhost" not in self.data.monsters:
            return
        p = self.player
        stage = int(p.crimson_ghost_stage)
        lvl = int(floor.level)

        # Strip any stale Crimson Ghost guardian before placing the appropriate stage encounter
        for pos in [pos for pos, g in floor.guardians.items() if str(g.get("kind", "")).startswith("crimson_ghost_")]:
            floor.guardians.pop(pos, None)

        cg_kind: str | None = None
        det_rng = DiceRoller(seed=p.world_seed * 1946 + lvl * 31 + stage * 13)
        if stage == 0 and 15 <= lvl <= 19:
            # Foreshadowing apparition on one of Depths 15-19 (guaranteed on Depth 17+ if not yet sighted!)
            if lvl >= 17 or det_rng.chance(0.55):
                cg_kind = "crimson_ghost_apparition"
        elif stage <= 1 and lvl >= 26:
            cg_kind = "crimson_ghost_duel1"
        elif stage == 2 and lvl >= max(28, int(p.crimson_ghost_duel1_depth) + 2):
            cg_kind = "crimson_ghost_duel2"
        elif stage >= 3 and lvl >= 32 and det_rng.chance(0.35):
            cg_kind = "crimson_ghost_salute"

        # Dedicated handcrafted Crimson Sanctum (Depth 26): always anchor The Crimson Ghost before the Rift Arch!
        focal_pos = floor.landmarks.get("crimson_ghost_focal")
        if focal_pos is not None:
            if stage <= 1:
                sanctum_kind = "crimson_ghost_duel1"
            elif stage == 2:
                sanctum_kind = "crimson_ghost_duel2"
            else:
                sanctum_kind = "crimson_ghost_salute"
            floor.guardians[focal_pos] = {
                "monster_id": "CrimsonGhost",
                "room_id": -1,
                "kind": sanctum_kind,
                "bonus_chest": False,
            }
            return

        if cg_kind is None:
            return

        # Choose a dramatic chamber well away from the staircase entrance (never overwriting a bounty!)
        origin = floor.landmarks.get("staircase") or (p.x, p.y)
        reg_positions = [
            pos for pos, ginfo in sorted(floor.guardians.items())
            if ginfo.get("kind", "regular") == "regular"
        ]
        chosen_pos: tuple[int, int] | None = None
        chosen_rid: int = -1
        if reg_positions:
            reg_positions.sort(key=lambda pos: abs(pos[0] - origin[0]) + abs(pos[1] - origin[1]), reverse=True)
            mid_slice = reg_positions[: max(1, min(6, len(reg_positions)))]
            chosen_pos = det_rng.choice(mid_slice)
            chosen_rid = int(floor.guardians[chosen_pos].get("room_id", -1))
        else:
            blocked = set(floor.landmarks.values()) | set(floor.guardians.keys()) | {(p.x, p.y)}
            cands: list[tuple[tuple[int, int], int]] = []
            for room in floor.rooms:
                cx, cy = room.center
                if (cx, cy) not in blocked and floor.is_walkable(cx, cy):
                    cands.append(((cx, cy), int(room.room_id)))
            if cands:
                cands.sort(key=lambda item: abs(item[0][0] - origin[0]) + abs(item[0][1] - origin[1]), reverse=True)
                chosen_pos, chosen_rid = det_rng.choice(cands[: max(1, min(5, len(cands)))])

        if chosen_pos is None:
            return

        floor.guardians[chosen_pos] = {
            "monster_id": "CrimsonGhost",
            "room_id": chosen_rid,
            "kind": cg_kind,
            "bonus_chest": False,
        }

    # -----------------------------------------------------------------------
    # Rare One-Off Dungeon Easter Egg: Pee-wee (5% per floor, once per quest)
    # -----------------------------------------------------------------------

    _PEEWEE_FLOOR_CHANCE: float = 0.05
    _PEEWEE_EXCLUDED_LEVELS: frozenset[int] = frozenset({20, 24, 25, 26})
    _PEEWEE_PROMPT_BODY: str = (
        "A remarkably short figure in an oversized trenchcoat and cap stands on the flagstones, "
        "clutching a 1950s hickory yardstick. He regards you as though you smell faintly rancid."
    )

    def _build_peewee_patrol_tiles(
        self,
        floor: DungeonFloor,
        home: tuple[int, int],
        *,
        exclude: set[tuple[int, int]] | None = None,
    ) -> list[tuple[int, int]]:
        """Collect 2-6 unobstructed walkable tiles near `home` for Pee-wee's calm corridor patrol."""
        blocked = set(floor.landmarks.values()) | set(floor.guardians.keys())
        if exclude:
            blocked |= exclude
        if self.player is not None and not self.player.in_town:
            blocked.add((self.player.x, self.player.y))
        patrol: list[tuple[int, int]] = [home]
        visited: set[tuple[int, int]] = {home}
        q: deque[tuple[int, int, int]] = deque([(home[0], home[1], 0)])
        while q and len(patrol) < 6:
            cx, cy, dist = q.popleft()
            if dist >= 2:
                continue
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1)):
                nx, ny = cx + dx, cy + dy
                if (nx, ny) in visited:
                    continue
                visited.add((nx, ny))
                if not (0 <= nx < floor.width and 0 <= ny < floor.height):
                    continue
                if not floor.is_walkable(nx, ny) or (nx, ny) in blocked:
                    continue
                patrol.append((nx, ny))
                q.append((nx, ny, dist + 1))
                if len(patrol) >= 6:
                    break
        return patrol

    def _pick_peewee_spawn_tile(
        self,
        floor: DungeonFloor,
        *,
        near_player: bool = False,
        rng_override: DiceRoller | None = None,
    ) -> tuple[int, int] | None:
        """Pick an unobstructed walkable tile for Pee-wee (far from stairs on regular roll, nearby in F9 sandbox)."""
        assert self.player is not None
        p = self.player
        origin = (p.x, p.y)
        blocked = (
            set(floor.landmarks.values())
            | set(floor.guardians.keys())
            | self.dropped_chests_on_floor().keys()
            | {origin}
        )

        if near_player:
            # BFS 1-4 tiles from the hero so F9 sandbox spawns Pee-wee right in view!
            visited: set[tuple[int, int]] = {origin}
            q: deque[tuple[int, int, int]] = deque([(origin[0], origin[1], 0)])
            cands: list[tuple[int, tuple[int, int]]] = []
            while q:
                cx, cy, dist = q.popleft()
                if dist >= 4:
                    continue
                for dx, dy in ((0, -1), (1, 0), (-1, 0), (0, 1), (1, -1), (-1, -1), (1, 1), (-1, 1)):
                    nx, ny = cx + dx, cy + dy
                    if (nx, ny) in visited:
                        continue
                    visited.add((nx, ny))
                    if not (0 <= nx < floor.width and 0 <= ny < floor.height):
                        continue
                    if not floor.is_walkable(nx, ny):
                        continue
                    if (nx, ny) not in blocked:
                        # Prefer 2 tiles away (visible and immediately approachable without overlapping)
                        score = abs((dist + 1) - 2)
                        cands.append((score, (nx, ny)))
                    q.append((nx, ny, dist + 1))
            if cands:
                cands.sort(key=lambda item: item[0])
                return cands[0][1]
            return None

        # Regular dungeon spawn: choose a clear corridor or room tile at least 5 tiles from hero/stairs
        stair = floor.landmarks.get("staircase") or origin
        candidates: list[tuple[int, int]] = []
        for y in range(1, floor.height - 1):
            for x in range(1, floor.width - 1):
                if (x, y) in blocked or not floor.is_walkable(x, y):
                    continue
                if abs(x - stair[0]) + abs(y - stair[1]) < 5:
                    continue
                if abs(x - origin[0]) + abs(y - origin[1]) < 5:
                    continue
                # Ensure at least 2 open adjacent walkable neighbors so he has space to patrol & exit cleanly
                open_nbrs = sum(
                    1
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                    if floor.is_walkable(x + dx, y + dy) and (x + dx, y + dy) not in blocked
                )
                if open_nbrs >= 2:
                    candidates.append((x, y))
        if not candidates:
            return None
        return (rng_override or self.rng).choice(candidates)

    def _peewee_floor_roll(self, floor: DungeonFloor) -> bool:
        """Isolated 5% per-floor roll keyed to world_seed + floor level (never perturbs main combat/loot RNG)."""
        assert self.player is not None
        pw_rng = DiceRoller(seed=int(self.player.world_seed) * 1955 + int(floor.level) * 47 + 7919)
        return pw_rng.chance(self._PEEWEE_FLOOR_CHANCE)

    def _ensure_peewee_on_floor(self, floor: DungeonFloor) -> None:
        """Roll the rare 5% per-floor Pee-wee spawn (strictly one-off per regular quest; never re-rolls a floor)."""
        if self.player is None:
            self.peewee_actor = None
            return
        p = self.player

        # Keep an already-active Pee-wee on the same floor (including F9 sandbox spawns)
        if self.peewee_actor is not None and self.peewee_actor.get("floor_key") == floor.floor_key:
            return

        # Clear any Pee-wee belonging to a different floor
        self.peewee_actor = None

        # Never spawn in pits, dedicated boss sanctums, or once already encountered in this quest
        if floor.is_pit or int(floor.level) in self._PEEWEE_EXCLUDED_LEVELS or p.peewee_encountered:
            return

        # Roll each floor at most once (prevents stair-scumming / reload-farming)
        if floor.floor_key in p.peewee_rolled_floors:
            return
        p.peewee_rolled_floors.append(floor.floor_key)

        if not self._peewee_floor_roll(floor):
            return

        pw_rng = DiceRoller(seed=int(p.world_seed) * 1955 + int(floor.level) * 47 + 12347)
        tile = self._pick_peewee_spawn_tile(floor, near_player=False, rng_override=pw_rng)
        if tile is None:
            return
        self.peewee_actor = {
            "floor_key": floor.floor_key,
            "tile": tile,
            "home_tile": tile,
            "patrol_tiles": self._build_peewee_patrol_tiles(floor, tile),
            "sandbox": False,
        }

    @staticmethod
    def _tile_has_los(floor: DungeonFloor, a: tuple[int, int], b: tuple[int, int]) -> bool:
        """Return True iff no solid wall blocks straight line-of-sight between tile centers `a` and `b`."""
        ax, ay = a
        bx, by = b
        dx = bx - ax
        dy = by - ay
        steps = max(abs(dx), abs(dy)) * 2
        if steps <= 0:
            return True
        for i in range(1, steps):
            t = i / float(steps)
            tx = int(round(ax + dx * t))
            ty = int(round(ay + dy * t))
            if (tx, ty) == a or (tx, ty) == b:
                continue
            if not floor.is_walkable(tx, ty):
                return False
        return True

    def _pick_peewee_escape_path(
        self,
        floor: DungeonFloor,
        start_tile: tuple[int, int],
        hero_tile: tuple[int, int],
        steps: int | None = None,
    ) -> list[tuple[int, int]]:
        """BFS escape path to the nearest walkable tile hidden in darkness (wall-occluded OR beyond Wyrd Sight).

        Appends 1-2 deeper darkness continuation tiles so Pee-wee disappears organically into pitch blackness
        under the real lightmap instead of fading out in mid-air.
        """
        hx, hy = hero_tile
        dark_r = max(5.6, float(self.effective_torch_radius(floor)) * 1.58 + 0.85)
        max_depth = 15 if steps is None else max(4, int(steps))
        blocked = set(floor.guardians.keys())

        def _is_in_darkness(tile: tuple[int, int]) -> bool:
            dist = math.hypot(tile[0] - hx, tile[1] - hy)
            if dist >= dark_r:
                return True
            if dist >= 2.2 and not self._tile_has_los(floor, hero_tile, tile):
                return True
            return False

        def _bfs(avoid_hero: bool) -> list[tuple[int, int]] | None:
            q: deque[tuple[tuple[int, int], list[tuple[int, int]]]] = deque([(start_tile, [])])
            seen: set[tuple[int, int]] = {start_tile}
            if avoid_hero:
                seen.add(hero_tile)
            best_far: tuple[float, list[tuple[int, int]]] = (math.hypot(start_tile[0] - hx, start_tile[1] - hy), [])

            while q:
                (cx, cy), cur_path = q.popleft()
                if cur_path and _is_in_darkness((cx, cy)):
                    return cur_path
                if len(cur_path) >= max_depth:
                    continue
                # Order neighbors to prefer stepping away from the hero first
                nbrs: list[tuple[float, tuple[int, int]]] = []
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1)):
                    nx, ny = cx + dx, cy + dy
                    if (nx, ny) in seen or (nx, ny) in blocked:
                        continue
                    if not can_step_diagonal(floor, cx, cy, dx, dy):
                        continue
                    if "pit" in floor.landmark_at(nx, ny):
                        continue
                    nbrs.append((math.hypot(nx - hx, ny - hy), (nx, ny)))
                nbrs.sort(key=lambda pair: pair[0], reverse=True)
                for dist_h, nxt in nbrs:
                    seen.add(nxt)
                    npath = cur_path + [nxt]
                    if dist_h > best_far[0]:
                        best_far = (dist_h, npath)
                    q.append((nxt, npath))
            return best_far[1] if best_far[1] else None

        path = _bfs(avoid_hero=True)
        # Dead-end guardrail: if cornered with no dark exit behind him, allow slipping past hero toward doorway
        if not path or not _is_in_darkness(path[-1]):
            alt = _bfs(avoid_hero=False)
            if alt and (not path or _is_in_darkness(alt[-1]) or len(alt) > len(path)):
                path = alt

        path = list(path or [])
        # Step 1-2 tiles deeper into blackness so he clears the dim rim completely
        if path and _is_in_darkness(path[-1]):
            used = {start_tile, hero_tile, *path}
            for _ in range(2):
                cx, cy = path[-1]
                best_ext: tuple[float, tuple[int, int]] | None = None
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1)):
                    nx, ny = cx + dx, cy + dy
                    if (nx, ny) in used or (nx, ny) in blocked:
                        continue
                    if not can_step_diagonal(floor, cx, cy, dx, dy):
                        continue
                    if not _is_in_darkness((nx, ny)):
                        continue
                    d_h = math.hypot(nx - hx, ny - hy)
                    if best_ext is None or d_h > best_ext[0]:
                        best_ext = (d_h, (nx, ny))
                if best_ext is None:
                    break
                path.append(best_ext[1])
                used.add(best_ext[1])

        if not path:
            vx = 1 if start_tile[0] >= hx else -1
            vy = 1 if start_tile[1] >= hy else -1
            path.append((start_tile[0] + vx, start_tile[1] + vy))
        return path

    def _roll_peewee_treasure(
        self,
        *,
        level_bonus: int = 2,
        extra_quality: bool = False,
    ) -> tuple[int, list[Item]]:
        """Roll treasure-chest+ high-quality canonical in-world gear & gold (weapons, armor, shields, elixirs, etc.)."""
        assert self.player is not None
        p = self.player
        from sauengard.core.combat import apply_enchantment_tier, apply_weapon_affixes

        depth = max(1, int(p.dungeon_level))
        base_gold = self.rng.d20() * depth + 16
        if extra_quality:
            base_gold += self.rng.randint(15, 30)

        dc = 9 if extra_quality else 10
        drops = roll_loot_drops(self.data, p, self.rng, loot_dc=dc, level_bonus=level_bonus)

        # Guarantee at least 1 high-quality canonical in-world gear item (weapons/armor/shields/boots/cloaks/rings)
        if not drops:
            cats = self.data.items_data["loot_categories"]
            gear_cats = [
                c for c in ("Weapons", "Armors", "Shields", "Boots", "Cloaks", "Elixirs")
                if c in cats and cats[c]
            ]
            chosen_cat = self.rng.choice(gear_cats) if gear_cats else next(iter(cats))
            eligible = []
            max_req = max(1, int(p.level) + level_bonus)
            for iid in cats[chosen_cat]:
                cand = Item.from_catalog(self.data, iid)
                if cand.minimum_level <= max_req:
                    eligible.append(cand)
            if not eligible:
                eligible = [Item.from_catalog(self.data, cats[chosen_cat][0])]
            # Bias toward the upper half of level-appropriate gear for authentic chest+ quality
            eligible.sort(key=lambda it: (it.minimum_level, it.buy_price))
            upper = eligible[len(eligible) // 2 :] or eligible
            item = self.rng.choice(upper)
            apply_enchantment_tier(self.data, p, item, self.rng, level_bonus=level_bonus)
            if item.item_type == "Weapons":
                apply_weapon_affixes(self.data, p, item, self.rng, level_bonus=level_bonus)
            drops.append(item)

        # On high-quality rolls, ensure at least one equipment drop has an enchantment or affix upgrade when possible
        for it in drops:
            if it.item_type in ("Weapons", "Armors", "Shields", "Boots", "Cloaks"):
                if it.enchant_tier <= 0 and not it.has_affixes:
                    if extra_quality or self.rng.chance(0.60):
                        apply_enchantment_tier(self.data, p, it, self.rng, level_bonus=level_bonus + 1)
                        if it.item_type == "Weapons" and not it.has_affixes:
                            apply_weapon_affixes(self.data, p, it, self.rng, level_bonus=level_bonus + 1)
                break

        return base_gold, drops

    def interact_peewee(self) -> StepResult:
        """Trigger Pee-wee's 1B encounter modal if he is present on the active floor."""
        if self.player is None or self.floor is None or self.peewee_actor is None:
            return self._finish([])
        if self.peewee_actor.get("floor_key") != self.floor.floor_key:
            return self._finish([])
        if self.mode != GameMode.EXPLORING:
            return self._finish([])
        self._open_peewee_prompt()
        return self._finish([LogEvent("You step up to the peculiar little figure on the flagstones.", "lore")])

    def _open_peewee_prompt(self) -> None:
        """Open the 1B encounter modal for Pee-wee (with portrait and 3 choices)."""
        assert self.player is not None
        p = self.player
        can_bribe = int(p.gold) >= 15
        prompt = PendingPrompt(
            kind="peewee_encounter",
            title="A Peculiar Figure",
            body=self._PEEWEE_PROMPT_BODY,
            portrait="portrait.peewee",
            options=[
                PromptOption(
                    "1",
                    "Shake Him Down",
                    enabled=True,
                    detail="Demand whatever he conceals within that oversized trenchcoat.",
                ),
                PromptOption(
                    "2",
                    "Offer Him 15 Gold",
                    enabled=can_bribe,
                    detail=(
                        "Slip him 15 GP for a peek inside his coat."
                        if can_bribe
                        else "Requires 15 GP."
                    ),
                ),
                PromptOption(
                    "3",
                    "Let Him Waddle On",
                    enabled=True,
                    detail="Step aside and mind your own business.",
                ),
            ],
        )
        self._set_prompt(prompt, self._resolve_peewee_choice)

    def _resolve_peewee_choice(self, key: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Resolve Pee-wee's 1B modal choice: he ALWAYS cracks your shins (SW1) and waddles into the shadows."""
        assert self.player is not None and self.floor is not None
        self._clear_prompt(GameMode.EXPLORING)
        p = self.player
        floor = self.floor
        actor = self.peewee_actor
        start_tile = tuple(actor["tile"]) if actor is not None else (p.x, p.y)
        is_sandbox = bool(actor.get("sandbox", False)) if actor is not None else False

        choice = key.strip().lower()
        if choice not in ("1", "2", "3"):
            choice = "3"
        if choice == "2" and int(p.gold) < 15:
            choice = "1"

        # Lock one-off regular-quest appearance permanently
        if not is_sandbox:
            p.peewee_encountered = True

        # Clear active patrolling actor immediately (handed off to the ~1.85s mini-cutscene)
        self.peewee_actor = None

        # Non-lethal cheeky shin-whack (1-3 HP sting, NEVER kills a hero at 1 HP!)
        raw_dmg = self.rng.randint(1, 3)
        actual_dmg = 0 if p.invulnerable else min(raw_dmg, max(0, int(p.hit_points) - 1))
        if actual_dmg > 0:
            p.hit_points = max(1, int(p.hit_points) - actual_dmg)

        dmg_tag = f"-{actual_dmg} HP" if actual_dmg > 0 else "glancing sting"
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            AudioEvent("sfx", "peewee_yardstick_crack", loop=False),
            CombatFxEvent(
                kind="damage",
                target="player",
                amount=actual_dmg,
                color=(255, 212, 118),
                label=f"-{actual_dmg} CRACK!" if actual_dmg > 0 else "CRACK!",
                source="peewee",
                effect_id="peewee_yardstick",
            ),
        ]

        drop_tile: tuple[int, int] | None = None
        dropped_labels: list[str] = []

        if choice == "1":
            gold, items = self._roll_peewee_treasure(level_bonus=2, extra_quality=False)
            p.gold += gold
            events.append(AudioEvent("sfx", "gold_coins", loop=False))
            drop_tile = self.pick_satchel_tile(start_tile)
            if drop_tile is not None and items:
                bucket = self._floor_satchels.setdefault(floor.floor_key, {})
                bucket.setdefault(drop_tile, []).extend(items)
                dropped_labels = [it.name for it in items]
            loot_desc = ", ".join(dropped_labels[:3]) if dropped_labels else "a heavy coin pouch"
            events.append(
                LogEvent(
                    f"Before you can lay a hand on him, Pee-wee whips his hickory yardstick across your shins "
                    f"({dmg_tag})! {gold} GP and {loot_desc} tumble from his coat onto the flagstones as he "
                    f"waddles briskly into the shadows.",
                    "loot",
                )
            )
            choice_tag = "shake"
        elif choice == "2":
            p.gold = max(0, int(p.gold) - 15)
            gold, items = self._roll_peewee_treasure(level_bonus=3, extra_quality=True)
            p.gold += gold
            events.append(AudioEvent("sfx", "gold_coins", loop=False))
            drop_tile = self.pick_satchel_tile(start_tile)
            if drop_tile is not None and items:
                bucket = self._floor_satchels.setdefault(floor.floor_key, {})
                bucket.setdefault(drop_tile, []).extend(items)
                dropped_labels = [it.name for it in items]
            loot_desc = ", ".join(dropped_labels[:3]) if dropped_labels else "a heavy coin pouch"
            events.append(
                LogEvent(
                    f"He pockets your 15 GP without altering his disgusted scowl, cracks you across the shins "
                    f"with his yardstick anyway ({dmg_tag}), shakes {loot_desc} and {gold} GP loose onto the "
                    f"flagstones, and waddles briskly into the shadows.",
                    "loot",
                )
            )
            choice_tag = "bribe"
        else:
            # 2B: Even when you politely step aside, he STILL whacks your shins out of pure spite (no loot!)
            events.append(
                LogEvent(
                    f"You politely step aside—and he whips his hickory yardstick across your shins anyway "
                    f"({dmg_tag}) out of sheer spite, then waddles briskly into the shadows.",
                    "warning",
                )
            )
            choice_tag = "pass"

        escape_path = self._pick_peewee_escape_path(floor, start_tile, (p.x, p.y))
        dark_r = max(5.6, float(self.effective_torch_radius(floor)) * 1.58 + 0.85)
        swing_end = 0.54
        walk_dur = max(0.85, min(3.10, len(escape_path) / 3.15))
        total_dur = min(4.0, swing_end + walk_dur + 0.30)
        self.pending_peewee_cutscene = {
            "floor_key": floor.floor_key,
            "start_tile": start_tile,
            "hero_tile": (p.x, p.y),
            "escape_path": escape_path,
            "damage": actual_dmg,
            "dropped_tile": drop_tile,
            "dropped_labels": dropped_labels,
            "choice": choice_tag,
            "age": 0.0,
            "swing_end": swing_end,
            "walk_dur": walk_dur,
            "dark_radius": dark_r,
            "duration": total_dur,
            "last_step_idx": -1,
            "crack_fx_spawned": False,
            "shuffle_played": False,
        }
        self.mode = GameMode.EXPLORING
        return events

    def _available_bounties(self) -> list[dict[str, Any]]:
        """Return 3 freshly generated unique named Village Bounty contracts anchored near reached depth."""
        assert self.player is not None
        p = self.player
        return generate_bounty_board(
            self.data,
            max_depth_reached=self._bounty_depth_reference(),
            world_seed=p.world_seed,
            completed_count=len(p.completed_bounties),
            board_nonce=self._bounty_board_nonce,
            count=3,
        )

    def _advance_bounty_on_kill(
        self,
        monster_id: str,
        monster_name: str,
        *,
        bounty_id: str = "",
    ) -> list[LogEvent]:
        """Complete the player's active unique Village Bounty when its named quarry is slain."""
        if self.player is None:
            return []
        ab = self.player.active_bounty
        if not isinstance(ab, dict):
            return []
        need = max(1, int(ab.get("count", 1)))
        cur = int(ab.get("progress", 0))
        if cur >= need:
            return []

        if ab.get("kind") == "unique_hunt":
            expected_bid = str(ab.get("id", ""))
            if not bounty_id or bounty_id != expected_bid:
                return []
            ab["progress"] = 1
            ab["proof_collected"] = True
            uname = str(ab.get("unique_name") or ab.get("title") or monster_name)
            self.player.last_bounty_victim = uname
            proof = str(ab.get("proof_name") or f"{uname}'s Trophy")
            rgp = int(ab.get("reward_gp", 0))
            rxp = int(ab.get("reward_xp", 0))
            return [
                LogEvent(
                    f"BOUNTY COMPLETE — {uname} slain! Proof secured: {proof}. "
                    f"Return to Fieldenberg's Notice Board to claim +{rgp} GP & +{rxp} XP.",
                    "loot",
                )
            ]

        # Backward compatibility for pre-upgrade saved contracts
        targets = set(str(t) for t in ab.get("target_ids", []))
        if monster_id not in targets:
            return []
        cur = min(need, cur + 1)
        ab["progress"] = cur
        title = str(ab.get("title") or "Village Bounty")
        if cur >= need:
            self.player.last_bounty_victim = title
            return [
                LogEvent(
                    f"BOUNTY COMPLETE — {title} ({cur}/{need})! Return to Fieldenberg's Notice Board to claim your reward.",
                    "loot",
                )
            ]
        return [
            LogEvent(
                f"Bounty Progress — {title}: {cur}/{need} slain ({monster_name}).",
                "info",
            )
        ]

    def abandon_active_bounty(self) -> StepResult:
        """Abandon the player's currently carried Village Bounty contract and despawn its unique quarry."""
        if self.player is None or not isinstance(self.player.active_bounty, dict):
            return self._finish([])
        old_id = str(self.player.active_bounty.get("id", ""))
        old_title = str(self.player.active_bounty.get("title") or "Village Bounty")
        self._despawn_bounty_from_current_floor(old_id or None)
        self.player.active_bounty = None
        self._bounty_board_nonce += 1
        return self._finish([LogEvent(f"Abandoned village bounty: {old_title}.", "info")])

    def main_quest_summary(self) -> dict[str, Any]:
        """Return structured Main Quest objective & 3-clue trail toward Queen Jannbrielle."""
        if self.player is None:
            return {
                "title": "The Wicked Queen of Black Mountain",
                "objective": "Enter the Black Mountain Crypt beneath Fieldenberg.",
                "depth": 1,
                "clues": [],
            }
        p = self.player
        m = self.data.lore_data["story_milestones"]
        f1 = int(m.get("boss_clue_1_floor", 5))
        f2 = int(m.get("boss_clue_2_floor", 10))
        f3 = int(m.get("boss_clue_3_floor", 15))
        f_final = int(m.get("final_boss_floor", 20))

        dagger_done_lbl = (
            f"Depth {f2} Clue — Ornate Runed Dagger (Delivered to Tor'Bron)"
            if p.boss_hint_2_event
            else f"Key Item: Ornate Runed Dagger — Deliver to the Slumbering Bear Inn"
        )
        clues = [
            (
                p.boss_hint_1,
                f"Depth {f1} Clue — Crowned Woman Ringed by Skulls",
                f"Defeat the Exit Guardian on Depth {f1} to uncover the first sign.",
            ),
            (
                p.boss_hint_2,
                dagger_done_lbl,
                f"Defeat the Exit Guardian on Depth {f2} to recover Vozzbozz's ornate dagger.",
            ),
            (
                p.boss_hint_3,
                f"Depth {f3} Clue — Dark Winged Emblem",
                f"Defeat the Exit Guardian on Depth {f3} to pierce the Queen's veil.",
            ),
        ]

        if p.deaf_one_slain:
            deepest = max(int(p.dungeon_level), int(p.max_depth_reached), 26)
            return {
                "title": "The Shattered Depths (Endless)",
                "objective": (
                    f"Both Queen Jannbrielle and The Deaf One lie vanquished! Plunge endlessly into Depth {p.dungeon_level} "
                    f"(deepest reached: Depth {deepest}) for Veteran Mastery (Lv 21-30), Abyssal Bounties, and +5 Mythic Relics."
                ),
                "depth": p.dungeon_level,
                "final_depth": deepest,
                "clues": [
                    (True, "Act I Cleared — Queen Jannbrielle the Wicked Slain (Wyrd Sword claimed)", ""),
                    (True, "Act II Cleared — The Deaf One, Architect of Silence Vanquished (Depth 25)", ""),
                    (p.level >= 25, f"Veteran Mastery — Hero Level {p.level} / 30", "Reach Veteran Level 25+ in the Shattered Depths."),
                ],
            }

        if p.queen_slain:
            act2_goal = 25
            if p.dungeon_level >= act2_goal:
                obj2 = (
                    "You stand inside the Throne of Silence (Depth 25). "
                    "Confront and vanquish The Deaf One, Architect of Silence, at the Sanctum Exit!"
                )
            else:
                obj2 = (
                    f"Queen Jannbrielle is slain, yet The Deaf One's cold trail descends past Depth 20. "
                    f"Push through The Deaf One's Sanctum (currently Depth {p.dungeon_level} of {act2_goal}) and silence him forever."
                )
            return {
                "title": "Act II: The Deaf One's Sanctum",
                "objective": obj2,
                "depth": p.dungeon_level,
                "final_depth": act2_goal,
                "clues": [
                    (True, "Act I Cleared — Queen Jannbrielle Vanquished & Fieldenberg Freed", ""),
                    (p.max_depth_reached >= 21 or p.dungeon_level >= 21, "Trail into Obsidian — Descend to Depth 21+", "Enter the Black Mountain Crypt to descend into Depth 21."),
                    (p.deaf_one_slain, "Throne of Silence — Slay The Deaf One on Depth 25", "Defeat the Architect of Silence guarding the Depth 25 Sanctum Exit."),
                ],
            }

        if p.dungeon_level >= f_final:
            objective = f"You stand in the Final Sanctum (Depth {f_final}). Confront and vanquish Queen Jannbrielle!"
        elif p.boss_hint_3:
            objective = f"All three clues uncovered. Descend to Depth {f_final} and break Queen Jannbrielle's reign."
        elif p.boss_hint_2:
            objective = f"Delve to Depth {f3} and defeat its Exit Guardian to uncover the final clue (and speak with Vozzbozz at the Tavern)."
        elif p.boss_hint_1:
            objective = f"Delve to Depth {f2} and defeat its Exit Guardian for the second clue (ask Jenna at the Slumbering Bear about the skull-ringed cloak)."
        else:
            objective = f"Delve beneath Fieldenberg to Depth {f1} and defeat the Catacombs Exit Guardian for the first trail toward Tinbar's destroyer."

        return {
            "title": "The Wicked Queen of Black Mountain",
            "objective": objective,
            "depth": p.dungeon_level,
            "final_depth": f_final,
            "clues": clues,
        }

    def _advance_town_expansion_on_return(self) -> list[LogEvent]:
        """Advance Fieldenberg's 2-stage town expansion (scaffolding -> completion) when milestones are met."""
        if self.player is None:
            return []
        p = self.player
        p.max_depth_reached = max(int(p.max_depth_reached), int(p.dungeon_level))
        bounties_done = len(p.completed_bounties)
        events: list[LogEvent] = []

        if p.town_expansion_stage == 0:
            if p.max_depth_reached >= 3 or bounties_done >= 2:
                p.town_expansion_stage = 1
                p.delved_since_construction = False
                events.append(
                    LogEvent(
                        "FIELDENBERG EXPANDING — Saw-horses and fresh pine timbers stand in the south-east square! "
                        "Word of your deeds has drawn carpenters to raise a traveling curio stall.",
                        "lore",
                    )
                )
        elif p.town_expansion_stage == 1 and p.delved_since_construction:
            p.town_expansion_stage = 2
            p.delved_since_construction = False
            events.append(
                LogEvent(
                    "OSWIN'S CURIO CART OPEN — The scaffolding is down in the south-east square! "
                    "Oswin the Peddler now trades lockpicks, delve supplies, and a rotating Mystery Curio.",
                    "lore",
                )
            )
        elif p.town_expansion_stage == 2:
            if p.max_depth_reached >= 6 or bounties_done >= 4:
                p.town_expansion_stage = 3
                p.delved_since_construction = False
                events.append(
                    LogEvent(
                        "FORGE EXPANSION BEGUN — Timber scaffolding now flanks Lucino's Blacksmith! "
                        "Buoyed by renewed trade, Lucino is raising a Masterwork Tempering Forge.",
                        "lore",
                    )
                )
        elif p.town_expansion_stage == 3 and p.delved_since_construction:
            p.town_expansion_stage = 4
            p.delved_since_construction = False
            events.append(
                LogEvent(
                    "FIELDENBERG PROSPERING — Lucino's Tempering Forge roars to life and warm lanterns line the southern road! "
                    "Masterwork Tempering (+1) is now unlocked at the Blacksmith.",
                    "lore",
                )
            )

        if events and not self.town.is_walkable(
            p.town_x,
            p.town_y,
            town_stage=p.town_expansion_stage,
            unlocked_stairways=p.unlocked_town_stairways,
        ):
            p.town_x, p.town_y = self.town.spawn_tile
        return events

    def _expire_shrine_blessing_on_town_return(self) -> list[LogEvent]:
        """Clear 1-delve Wyrd-Bell & Blacksmith buffs, rotate Oswin's Curio offer, and progress town expansion."""
        if self.player is None:
            return []
        p = self.player
        events: list[LogEvent] = []
        if isinstance(p.shrine_blessing, dict):
            name = str(p.shrine_blessing.get("name") or "Wyrd Resonance")
            p.shrine_blessing = None
            events.append(
                LogEvent(
                    f"Your {name} dissipates into faint static as you return to the mountain air of Fieldenberg.",
                    "lore",
                )
            )
        if isinstance(p.forge_buff, dict):
            fname = str(p.forge_buff.get("name") or "Forge Preparation")
            p.forge_buff = None
            events.append(
                LogEvent(
                    f"Lucino's {fname} wears off after the delve — visit the forge before descending again.",
                    "info",
                )
            )
        if isinstance(p.poe_boon, dict):
            pb_name = str(p.poe_boon.get("name") or "Poe Toaster Boon")
            pb_id = str(p.poe_boon.get("id", ""))
            p.poe_boon = None
            if pb_id == "masque_of_the_red_death":
                fade_msg = f"The crimson rose of {pb_name} sheds its last petal in the cold mountain wind of Fieldenberg."
            else:
                fade_msg = f"The dark clarity of {pb_name} fades in the cold mountain air of Fieldenberg."
            events.append(LogEvent(fade_msg, "lore"))
        p.poe_toaster_rolled_this_visit = False
        # Refresh Oswin's 1-per-delve Mystery Curio stock on return to town
        p.curio_offer = None
        events.extend(self._advance_town_expansion_on_return())
        return events

    def _prompt_memorial_cairn(self, *, status_note: str | None = None) -> StepResult:
        """Town Notice Board & Memorial Cairn — Village Bounties, Boss Trophies, Bestiary, and Chronicle saves."""
        assert self.player is not None
        p = self.player
        seen_count = len(set(p.encountered_monsters) | set(p.slain_counts.keys()))
        total_monsters = len(self.data.monsters)
        trophies = self.carved_boss_trophies()
        ab = p.active_bounty if isinstance(p.active_bounty, dict) else None

        body = (
            "Weathered parchment notices flutter beneath a flickering iron lantern beside Fieldenberg's "
            "memorial cairn—stacked with river stones for every delver who never climbed back up from the Black Mountain.\n\n"
            f"Bestiary Field Notes: {seen_count} / {total_monsters} creatures encountered  •  "
            f"Foes Vanquished: {p.vanquished_foes}  •  "
            f"Boss Trophies Carved: {len(trophies)}"
        )
        if ab is not None:
            prog = int(ab.get("progress", 0))
            cnt = max(1, int(ab.get("count", 1)))
            tgt_lvl, _ = self._bounty_depth_bounds(ab)
            lbl = str(ab.get("target_label") or ab.get("title") or "Village Bounty")
            if prog >= cnt:
                proof = str(ab.get("proof_name") or "Proof secured")
                body += f"\nActive Bounty: {lbl} — READY TO CLAIM! ({proof})"
            else:
                body += f"\nActive Bounty: {lbl} — Level {tgt_lvl}"
        if status_note:
            body += f"\n\n{status_note}"

        if ab is not None:
            prog = int(ab.get("progress", 0))
            cnt = max(1, int(ab.get("count", 1)))
            tgt_lvl, _ = self._bounty_depth_bounds(ab)
            bounty_label = (
                "Village Bounties — CLAIM REWARD!"
                if prog >= cnt
                else f"Village Bounties (Hunt: Lv {tgt_lvl})"
            )
        else:
            bounty_label = "Village Bounties"

        trophy_label = (
            f"Inspect Boss Trophy Stones ({len(trophies)} carved)"
            if trophies
            else "Inspect Boss Trophy Stones (None yet)"
        )

        prompt = PendingPrompt(
            kind="town_cairn",
            title="NOTICE BOARD & MEMORIAL CAIRN",
            body=body,
            options=[
                PromptOption("bounties", bounty_label),
                PromptOption("trophies", trophy_label),
                PromptOption("bestiary", "Consult Bestiary"),
                PromptOption("save", "Save Character to Disk"),
                PromptOption("notices", "Read Posted Notices"),
                PromptOption("leave", "Step Away"),
            ],
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "accent": [216, 182, 108],
            },
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice == "bounties":
                self._prompt_village_bounties()
                return []
            if choice == "trophies":
                self._prompt_cairn_trophies()
                return []
            if choice in ("bestiary", "b"):
                ev = self._leave_town_building("cairn")
                self.pending_ui_action = "open_bestiary"
                return ev
            if choice in ("save", "s"):
                save_game(p, save_dir=self.save_dir)
                self._prompt_memorial_cairn(status_note=f"{p.name} saved to disk.")
                return [
                    AudioEvent("sfx", "scroll_read", loop=False),
                    LogEvent(f"{p.name} saved to disk.", "system"),
                ]
            if choice in ("notices", "n"):
                notice = self._pick_fresh_line(
                    "town_notices",
                    [
                        "POSTED BY ORDER OF FIELDENBERG: 'Whoever delves past the first stair—beware the Deaf One's silence and trust no shimmering cube.'",
                        "SCRAWLED IN CHARCOAL: 'Lucino pays fair coin for dungeon iron. Jahns buys spare vials and sells Scrolls of Wyrd Reprieve.'",
                        "FADED PARCHMENT: 'Four wanderers drink at the Slumbering Bear when dusk falls—ask Jenna who lingers in the corner booths.'",
                        "NAILED WITH AN IRON SPIKE: 'Queen Jannbrielle's Wyrdness thickens beneath Depth 10. Bring cold steel and allies.'",
                        "TINBAR PILLAR NOTICE: 'Drop fifteen gold into the east Wyrd-Bell basin for a single delve's Quantum tuning, or strike the cracked bell to rally companions.'",
                    ],
                )
                self._prompt_memorial_cairn(status_note=notice)
                return [LogEvent(notice, "lore")]
            return self._leave_town_building("cairn")

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _prompt_cairn_trophies(self) -> StepResult:
        """Inspect the evolving Boss Trophy stones carved into Fieldenberg's Memorial Cairn."""
        assert self.player is not None
        p = self.player
        trophies = self.carved_boss_trophies()
        has_crimson_etching = int(p.crimson_ghost_stage) >= 3
        if trophies:
            lines = [
                "Pale runic embers glow softly along the base of Fieldenberg's cairn, lighting each stone "
                "chiseled in memory of a fallen terror of the Black Mountain:\n"
            ]
            for t in trophies:
                slain_str = f"×{t['count']}" if t["count"] > 1 else "Slain"
                lines.append(f"• {t['name']} ({slain_str}) — {t['epitaph']}")
            body = "\n".join(lines)
        elif has_crimson_etching:
            body = "The lower plinth's grey river-stones remain blank — yet something impossible mars the upright monolith above."
        else:
            body = (
                "Smooth grey river-stones ring the cairn's mossy plinth, bearing blank recessed plaques.\n\n"
                "Vanquish a Skeleton King, Specter King, Morbid King, Undead Prophet, Dragon, "
                "or Queen Jannbrielle below—and Fieldenberg's masons will carve a glowing trophy stone here in your honor."
            )

        if has_crimson_etching:
            body += (
                "\n\n--- UNEXPLAINED MARK ON THE MONOLITH ---\n"
                "• The Crimson Ghost (UNCONQUERED • RESPECTED) — High on the upright granite face, "
                "a grinning, hollow-eyed skull stands chiseled in deep relief. Not a single mason in Fieldenberg "
                "claims to have carved it; Watchman Bramwell swears the stone was smooth at dusk and bore that "
                "grinning face by dawn, still faintly warm with the tang of red ozone."
            )

        prompt = PendingPrompt(
            kind="town_cairn_trophies",
            title="MEMORIAL CAIRN — BOSS TROPHIES",
            body=body,
            options=[PromptOption("back", "Back to Notice Board")],
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "accent": [224, 52, 64] if has_crimson_etching else [224, 194, 118],
                "crimson_skull_relief": has_crimson_etching,
            },
        )

        def _handle(_choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._prompt_memorial_cairn()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _accept_bounty_contract(self, b: dict[str, Any]) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Store a verified unique bounty contract onto the player and spawn on Level X if currently there."""
        assert self.player is not None
        p = self.player
        lvl = max(1, min(19, int(b.get("target_level", b.get("min_depth", 1)))))
        mid = str(b.get("monster_id") or (b.get("target_ids") or [""])[0])
        uname = str(b.get("unique_name") or b.get("title") or "Wanted Foe")
        rank_lbl = str(b.get("rank_label") or str(b.get("rank", "elite")).title())
        species = str(b.get("species_name") or self.data.monsters.get(mid, {}).get("name", mid))
        p.active_bounty = {
            "id": str(b["id"]),
            "kind": str(b.get("kind", "unique_hunt")),
            "title": uname,
            "unique_name": uname,
            "given_name": str(b.get("given_name", uname.split()[0])),
            "rank": str(b.get("rank", "elite")),
            "rank_label": rank_lbl,
            "race": str(b.get("race", "")),
            "monster_id": mid,
            "species_name": species,
            "target_level": lvl,
            "min_depth": lvl,
            "max_depth": lvl,
            "issuer_id": str(b.get("issuer_id", "bramwell")),
            "issuer": str(b.get("issuer", "Fieldenberg Watch")),
            "description": str(b.get("description", "")),
            "encounter_intro": str(b.get("encounter_intro", "")),
            "proof_name": str(b.get("proof_name", f"{uname}'s Trophy")),
            "proof_collected": False,
            "bonus_chest": bool(b.get("bonus_chest", False)),
            "stat_mods": dict(b.get("stat_mods") or {}),
            "target_ids": [mid] if mid else list(b.get("target_ids", [])),
            "target_label": str(b.get("target_label") or f"{uname} ({rank_lbl} {species})"),
            "count": 1,
            "progress": 0,
            "reward_gp": int(b.get("reward_gp", 100)),
            "reward_xp": int(b.get("reward_xp", 180)),
        }
        if self.floor is not None and not p.in_town:
            self._ensure_bounty_targets_on_floor(self.floor)
        self._prompt_village_bounties(
            status_note=f"Contract accepted! {uname} now stalks Level {lvl}. Press [J] or click BOUNTY anytime to review."
        )
        return [
            AudioEvent("sfx", "scroll_read", loop=False),
            LogEvent(
                f"Accepted Bounty: {uname} ({rank_lbl} {species}, Level {lvl}) — "
                f"bring back {p.active_bounty['proof_name']} for +{p.active_bounty['reward_gp']} GP & +{p.active_bounty['reward_xp']} XP.",
                "lore",
            ),
        ]

    def _prompt_bounty_preview(self, b: dict[str, Any]) -> StepResult:
        """Preview full unique quarry, target level, proof, and reward BEFORE accepting a Village Bounty."""
        lvl = int(b.get("target_level", b.get("min_depth", 1)))
        rgp = int(b.get("reward_gp", 100))
        rxp = int(b.get("reward_xp", 180))
        uname = str(b.get("unique_name") or b.get("title") or "Wanted Foe")
        rank_lbl = str(b.get("rank_label") or "Elite")
        species = str(b.get("species_name") or "Monster")
        proof = str(b.get("proof_name") or f"{uname}'s Trophy")
        hoard_note = "  •  Hoarded Chest Rumored" if b.get("bonus_chest") else ""
        body = (
            f"WANTED: {uname} ({rank_lbl} {species})\n"
            f"Posted by: {b.get('issuer', 'Fieldenberg Watch')}\n\n"
            f"\"{b.get('description', '')}\"\n\n"
            f"Last Sighted: Dungeon Level {lvl}{hoard_note}\n"
            f"Proof Required: {proof}\n"
            f"Reward: +{rgp} GP  •  +{rxp} XP"
        )
        prompt = PendingPrompt(
            kind="town_bounties",
            title="INSPECT BOUNTY CONTRACT",
            body=body,
            options=[
                PromptOption(f"accept:{b['id']}", "Accept this bounty"),
                PromptOption("decline", "Decline for now"),
            ],
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "accent": [216, 182, 108],
            },
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice == f"accept:{b['id']}" or choice == "accept":
                return self._accept_bounty_contract(b)
            self._prompt_village_bounties()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _prompt_village_bounties(self, *, status_note: str | None = None) -> StepResult:
        """Village Notice Board Bounty Contracts — inspect, accept, track, abandon, or claim GP & XP rewards."""
        assert self.player is not None
        p = self.player
        ab = p.active_bounty if isinstance(p.active_bounty, dict) else None

        if ab is not None:
            prog = int(ab.get("progress", 0))
            cnt = max(1, int(ab.get("count", 1)))
            done = prog >= cnt
            rgp = int(ab.get("reward_gp", 0))
            rxp = int(ab.get("reward_xp", 0))
            lvl, _ = self._bounty_depth_bounds(ab)
            uname = str(ab.get("unique_name") or ab.get("title") or "Wanted Foe")
            tlabel = str(ab.get("target_label") or uname)
            proof = str(ab.get("proof_name") or f"{uname}'s Trophy")
            status_line = (
                f"Proof Secured: {proof}  —  READY TO CLAIM!"
                if done
                else f"Status: At large on Dungeon Level {lvl} (bring back {proof})"
            )
            body = (
                f"WANTED: {tlabel}\n"
                f"Posted by: {ab.get('issuer', 'Fieldenberg Watch')}\n\n"
                f"\"{ab.get('description', '')}\"\n\n"
                f"{status_line}\n"
                f"Reward: +{rgp} GP  •  +{rxp} XP"
            )
            if status_note:
                body += f"\n\n{status_note}"

            opts: list[PromptOption] = []
            if done:
                opts.append(PromptOption("claim", f"Turn In Proof & Claim Reward (+{rgp} GP, +{rxp} XP)"))
            else:
                opts.append(PromptOption("abandon", "Abandon Current Contract"))
            opts.append(PromptOption("back", "Back to Notice Board"))

            prompt = PendingPrompt(
                kind="town_bounties",
                title="VILLAGE BOUNTY CONTRACT",
                body=body,
                options=opts,
                allow_cancel=True,
                context={
                    "pointer_menu": True,
                    "accent": [216, 182, 108],
                },
            )

            def _handle_active(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                if choice == "claim" and done:
                    bid = str(ab.get("id", ""))
                    title = str(ab.get("unique_name") or ab.get("title") or "Village Bounty")
                    proof_lbl = str(ab.get("proof_name") or "proof of demise")
                    p.active_bounty = None
                    if bid and bid not in p.completed_bounties:
                        p.completed_bounties.append(bid)
                    prev_lvl = p.level
                    aug_points, lvl_logs = apply_xp_and_level_up(self.data, p, rxp, rgp, self.rng)
                    bounty_sfx = "victory_stinger" if p.level > prev_lvl else "victory_minor"
                    ev: list[LogEvent | AudioEvent | CombatFxEvent] = [
                        AudioEvent("sfx", "gold_coins", loop=False),
                        AudioEvent("sfx", bounty_sfx, loop=False),
                        LogEvent(
                            f"Bounty claimed: handed over {proof_lbl} for {title}! Fieldenberg awards you +{rgp} GP and +{rxp} XP.",
                            "loot",
                        ),
                        *lvl_logs,
                    ]
                    if aug_points > 0:
                        self._clear_prompt(GameMode.TOWN)
                        self._queue_augmentation(aug_points)
                    else:
                        self._prompt_village_bounties(
                            status_note=f"Proof accepted for '{title}'! Claimed +{rgp} GP and +{rxp} XP. Fresh notices posted below."
                        )
                    return ev
                if choice == "abandon":
                    old_id = str(ab.get("id", ""))
                    old_title = str(ab.get("unique_name") or ab.get("title") or "Contract")
                    self._despawn_bounty_from_current_floor(old_id or None)
                    p.active_bounty = None
                    self._bounty_board_nonce += 1
                    self._prompt_village_bounties(status_note=f"You tore down '{old_title}' from your pack.")
                    return [LogEvent(f"Abandoned village bounty: {old_title}.", "info")]
                self._prompt_memorial_cairn()
                return []

            self._set_prompt(prompt, _handle_active, return_mode=GameMode.TOWN)
            return self._finish([])

        # No active bounty: display 3 freshly rolled unique named contracts
        avail = self._available_bounties()
        body = (
            "Pinned beneath the cairn lantern are wax-sealed warrants for notorious foes prowling the depths. "
            "Inspect any warrant to learn who posted it, which floor the quarry stalks, and the bounty paid for proof.\n\n"
            f"Completed Contracts: {len(p.completed_bounties)}"
        )
        if status_note:
            body += f"\n\n{status_note}"

        opts = [
            PromptOption(
                f"preview:{b['id']}",
                f"{b['unique_name']} ({b['rank_label']} {b['species_name']}, Lv {b['target_level']}) — {b['reward_gp']} GP / {b['reward_xp']} XP",
            )
            for b in avail
        ]
        opts.append(PromptOption("back", "Back to Notice Board"))

        prompt = PendingPrompt(
            kind="town_bounties",
            title="FIELDENBERG VILLAGE BOUNTIES",
            body=body,
            options=opts,
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "scrollable": True,
                "list_label": "Bounty Contracts",
                "empty_text": "No bounty warrants currently posted.",
                "action_hint": "Click to inspect",
                "accent": [216, 182, 108],
            },
        )

        by_id = {str(b["id"]): b for b in avail}

        def _handle_pick(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice.startswith("preview:"):
                bid = choice.split(":", 1)[1]
                b = by_id.get(bid)
                if b is not None:
                    self._prompt_bounty_preview(b)
                    return []
            if choice.startswith("accept:"):
                bid = choice.split(":", 1)[1]
                b = by_id.get(bid)
                if b is not None:
                    return self._accept_bounty_contract(b)
            self._prompt_memorial_cairn()
            return []

        self._set_prompt(prompt, _handle_pick, return_mode=GameMode.TOWN)
        return self._finish([])

    def _prompt_town_stash(self, *, status_note: str | None = None) -> StepResult:
        """Fieldenberg Iron Coffer beside The Slumbering Bear Inn — persistent gear storage."""
        assert self.player is not None
        p = self.player
        pack_total = sum(len(p.pack.get(cat, [])) for cat in PACK_CATEGORIES)
        stash_total = len(p.town_stash)
        body = (
            "Your iron-strapped oak strongbox rests beneath the dry eaves of The Slumbering Bear Inn—its "
            "heavy warded lock keeping spare blades, shields, plate, boots, and cloaks safe between delves.\n\n"
            f"Items in Iron Coffer: {stash_total}  •  Spare Gear in Pack: {pack_total}"
        )
        if status_note:
            body += f"\n\n{status_note}"

        prompt = PendingPrompt(
            kind="town_stash",
            title="PERSONAL IRON STASH CHEST",
            body=body,
            options=[
                PromptOption(
                    "deposit",
                    f"Deposit Gear from Pack ({pack_total} in pack)",
                    enabled=(pack_total > 0),
                ),
                PromptOption(
                    "withdraw",
                    f"Withdraw Gear to Pack ({stash_total} stored)",
                    enabled=(stash_total > 0),
                ),
                PromptOption("leave", "Close Iron Coffer"),
            ],
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "accent": [196, 168, 116],
            },
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice == "deposit":
                self._prompt_stash_deposit()
                return []
            if choice == "withdraw":
                self._prompt_stash_withdraw()
                return []
            return self._leave_town_building("stash")

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _prompt_stash_deposit(self, *, status_note: str | None = None) -> StepResult:
        """Deposit spare pack items into the Fieldenberg Iron Coffer."""
        assert self.player is not None
        p = self.player
        entries: list[tuple[str, int, Item]] = []
        for cat in PACK_CATEGORIES:
            for idx, it in enumerate(p.pack.get(cat, [])):
                entries.append((cat, idx, it))

        if not entries:
            return self._prompt_town_stash(status_note="Your pack holds no spare equipment to deposit.")

        body = (
            "Select an item from your pack to lock safely inside your Fieldenberg Iron Coffer.\n"
            f"Stored in Stash: {len(p.town_stash)}  •  In Pack: {len(entries)}"
        )
        if status_note:
            body += f"\n\n{status_note}"

        opts = [
            PromptOption(f"dep:{i}", f"[{cat}] {it.summary()}")
            for i, (cat, _idx, it) in enumerate(entries)
        ]
        opts.append(PromptOption("back", "Back to Iron Coffer"))

        prompt = PendingPrompt(
            kind="town_stash_deposit",
            title="IRON STASH — DEPOSIT FROM PACK",
            body=body,
            options=opts,
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "scrollable": True,
                "accent": [196, 168, 116],
            },
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice.startswith("dep:"):
                try:
                    pos = int(choice.split(":", 1)[1])
                except ValueError:
                    pos = -1
                if 0 <= pos < len(entries):
                    cat, idx, _it = entries[pos]
                    if 0 <= idx < len(p.pack.get(cat, [])):
                        moved = p.pack[cat].pop(idx)
                        p.pack_grid.remove_item_ref(moved)
                        _stash_add_lossless(p.stash_grid, moved)
                        sync_legacy_views(p)
                        self._prompt_stash_deposit(status_note=f"Stored {moved.name} safely in your Iron Coffer.")
                        return [
                            AudioEvent("sfx", "equip_gear", loop=False),
                            LogEvent(f"Deposited {moved.name} into Fieldenberg's Iron Coffer.", "loot"),
                        ]
            self._prompt_town_stash()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _prompt_stash_withdraw(self, *, status_note: str | None = None) -> StepResult:
        """Withdraw stored items from the Fieldenberg Iron Coffer back into the hero's pack."""
        assert self.player is not None
        p = self.player
        if not p.town_stash:
            return self._prompt_town_stash(status_note="Your Iron Coffer is empty.")

        body = (
            "Select stored gear to withdraw into your pack (open [I] Equipment Manager to equip it).\n"
            f"Stored in Stash: {len(p.town_stash)}"
        )
        if status_note:
            body += f"\n\n{status_note}"

        opts = [
            PromptOption(f"wdr:{i}", f"[{it.item_type}] {it.summary()}")
            for i, it in enumerate(p.town_stash)
        ]
        opts.append(PromptOption("back", "Back to Iron Coffer"))

        prompt = PendingPrompt(
            kind="town_stash_withdraw",
            title="IRON STASH — WITHDRAW TO PACK",
            body=body,
            options=opts,
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "scrollable": True,
                "accent": [196, 168, 116],
            },
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice.startswith("wdr:"):
                try:
                    pos = int(choice.split(":", 1)[1])
                except ValueError:
                    pos = -1
                if 0 <= pos < len(p.town_stash):
                    moved = p.town_stash[pos]
                    placed, _ov = add_item_to_player_pack_or_overflow(self.data, p, moved)
                    if not placed:
                        gw, gh = item_grid_size(moved)
                        self._prompt_stash_withdraw(
                            status_note=f"Not enough {gw}×{gh} room in your 10×4 pack for {moved.name}!"
                        )
                        return [LogEvent(f"Your pack has no room for {moved.name} ({gw}×{gh}).", "warning")]
                    p.stash_grid.remove_item_ref(moved)
                    sync_legacy_views(p)
                    self._prompt_stash_withdraw(status_note=f"Withdrew {moved.name} into your pack.")
                    return [
                        AudioEvent("sfx", "equip_gear", loop=False),
                        LogEvent(f"Withdrew {moved.name} from Fieldenberg's Iron Coffer.", "loot"),
                    ]
            self._prompt_town_stash()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _prompt_tinbar_shrine(self, *, status_note: str | None = None) -> StepResult:
        """Tinbar Wyrd-Bell Pillar — strictly 1 Quantum Wyrd tuning per delve (15 GP) or free cracked bell strike."""
        assert self.player is not None
        p = self.player
        tune_cost = 15
        tunings: dict[str, dict[str, Any]] = {
            "omen_blade": {
                "id": "blade",
                "name": "Edge Resonance",
                "to_hit": 1,
                "ac": 0,
                "stealth": 0,
                "summary": "+1 To-Hit (1 delve)",
            },
            "omen_bulwark": {
                "id": "bulwark",
                "name": "Shell Resonance",
                "to_hit": 0,
                "ac": 1,
                "stealth": 0,
                "summary": "+1 AC (1 delve)",
            },
            "omen_shroud": {
                "id": "shroud",
                "name": "Phase Resonance",
                "to_hit": 0,
                "ac": 0,
                "stealth": 2,
                "summary": "+2 Stealth (1 delve)",
            },
        }

        already_attuned = isinstance(p.shrine_blessing, dict)
        active_id = str(p.shrine_blessing.get("id", "")) if already_attuned else ""
        active_line = (
            f"Active Wyrd Tuning: {p.shrine_blessing.get('name')} ({p.shrine_blessing.get('summary')}) — basin spent until next return"
            if already_attuned
            else "Active Wyrd Tuning: None (1 tuning per delve; dissipates upon returning to town)"
        )
        body = (
            "On the mossy eastern rise of Fieldenberg stands a weathered granite pillar hauled up from the "
            "ruins of Fallen Tinbar. Faint Quantum static hums over its rainwater basin beneath a cracked, "
            "verdigris-streaked bronze bell—still thrumming with stray Wyrdness from the mountain below.\n\n"
            f"Your Gold: {p.gold} GP  •  {active_line}"
        )
        if status_note:
            body += f"\n\n{status_note}"

        can_tune = (not already_attuned) and (p.gold >= tune_cost)
        allies_count = len(p.active_allies())
        bell_label = (
            f"Strike the Cracked Tinbar Bell (Free — Rally {allies_count} {'Ally' if allies_count == 1 else 'Allies'})"
            if allies_count > 0
            else "Strike the Cracked Tinbar Bell (Free)"
        )

        def _tune_label(key: str, stat_txt: str) -> str:
            t = tunings[key]
            if already_attuned and t["id"] == active_id:
                return f"[ATTUNED] {t['name']} ({stat_txt})"
            if already_attuned:
                return f"{t['name']} ({stat_txt}) — 1 Per Delve"
            return f"Drop {tune_cost} GP — {t['name']} ({stat_txt})"

        prompt = PendingPrompt(
            kind="town_shrine",
            title="TINBAR WYRD-BELL PILLAR",
            body=body,
            options=[
                PromptOption("omen_blade", _tune_label("omen_blade", "+1 To-Hit"), enabled=can_tune),
                PromptOption("omen_bulwark", _tune_label("omen_bulwark", "+1 AC"), enabled=can_tune),
                PromptOption("omen_shroud", _tune_label("omen_shroud", "+2 Stealth"), enabled=can_tune),
                PromptOption("ring_bell", bell_label),
                PromptOption("leave", "Step Away"),
            ],
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "accent": [156, 206, 178],
            },
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice in tunings:
                if isinstance(p.shrine_blessing, dict):
                    self._prompt_tinbar_shrine(
                        status_note="The resonant basin is already spent—only one Wyrd tuning holds per delve. Return from below to tune it anew."
                    )
                    return [LogEvent("The Wyrd-Bell basin only holds one tuning per delve.", "warning")]
                if p.gold < tune_cost:
                    self._prompt_tinbar_shrine(status_note=f"You need {tune_cost} GP to seed the resonant basin.")
                    return [LogEvent("Not enough gold to seed the Wyrd-Bell basin.", "warning")]
                chosen = dict(tunings[choice])
                p.gold -= tune_cost
                p.shrine_blessing = chosen
                self._prompt_tinbar_shrine(
                    status_note=(
                        f"Your gold sinks into the dark basin with a crisp Quantum hum. Blue-green static crawls "
                        f"up your gauntlets—{chosen['name']} ({chosen['summary']}) locks in for your next delve."
                    )
                )
                return [
                    AudioEvent("sfx", "gold_coins", loop=False),
                    AudioEvent("sfx", "cube_chime", loop=False),
                    LogEvent(f"Tinbar Wyrd-Bell Pillar attuned {chosen['name']} ({chosen['summary']}).", "quantum"),
                ]
            if choice == "ring_bell":
                self.pending_town_bell_ring = True
                rallied = 0
                for ally in p.active_allies():
                    ally.heal_full_and_rally()
                    rallied += 1
                if rallied > 0:
                    note = (
                        "A deep, resonant bronze tone rolls through the pines of Fieldenberg! "
                        f"The Wyrd harmonic steadies your {rallied} "
                        f"{'companion' if rallied == 1 else 'companions'} back to full strength."
                    )
                else:
                    note = "A deep, hollow bronze tone rolls across the cold valley from the cracked bell of Fallen Tinbar."
                leave_evs = self._leave_town_building("shrine")
                return [
                    *leave_evs,
                    AudioEvent("sfx", "bell_toll", loop=False),
                    LogEvent(note, "lore"),
                ]
            return self._leave_town_building("shrine")

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _maybe_retire_act1_companions_for_act2(self) -> list[LogEvent]:
        """Warmly part ways with the Act I Fellowship when descending into Act II (Depth 21+), returning to solo delving."""
        assert self.player is not None
        p = self.player
        if p.dungeon_level < 21 or not p.queen_slain or p.act1_companions_retired:
            return []
        if not p.has_allies():
            p.act1_companions_retired = True
            return []
        p.act1_companions_retired = True
        p.sikira_ally = False
        p.torbron_ally = False
        p.magnus_ally = False
        p.vozzbozz_ally = False
        return [
            LogEvent(
                "At the obsidian threshold of Depth 21, your companions lower their weapons — their blood-oath against Queen Jannbrielle fulfilled. "
                "Tor'Bron and Magnus raise a farewell salute toward Jenna's hearth, Si'Kira inclines her pale head in quiet respect, and Vozzbozz murmurs: "
                "'The Deaf One's Sanctum is a trial meant for the Bearer of the Wyrd Sword alone.' You descend into the silence solo.",
                "lore",
            )
        ]

    def enter_dungeon(self) -> StepResult:
        """Leave Fieldenberg and enter (or re-enter via portal) the current dungeon floor."""
        assert self.player is not None
        p = self.player
        farewell_events = self._maybe_retire_act1_companions_for_act2()
        self._merchant_buyback = {"lucino": [], "jahns": []}
        p.in_town = False
        reentering = p.town_portal_exists
        p.town_portal_exists = False
        floor = self._load_current_floor()
        if not reentering and not p.in_a_pit and (p.x, p.y) == floor.landmarks.get("town_staircase"):
            p.x, p.y = floor.landmarks["staircase"]
            self._update_fov()
        self.mode = GameMode.EXPLORING

        events: list[LogEvent | AudioEvent | CombatFxEvent] = list(farewell_events)
        music = "pit" if p.in_a_pit else "dungeon"
        events.append(AudioEvent("music", music, loop=True))

        if not p.first_descent_done:
            p.first_descent_done = True
            self._queue_cutscene("first_descent", after=lambda: [AudioEvent("music", music, loop=True)])
            events.append(LogEvent(floor.intro, "lore"))
        elif reentering:
            self.pending_town_portal_fx = {
                "direction": "to_dungeon",
                "level": p.dungeon_level,
                "in_pit": p.in_a_pit,
                "floor_name": floor.name,
                "forced": False,
            }
            events.append(AudioEvent("sfx", "portal_warp", loop=False))
            events.append(LogEvent("You step back through the shimmering Town Portal into the gloom.", "quantum"))
        else:
            events.append(LogEvent(floor.intro, "lore"))

        self.current_location_note = self._describe_floor_tile(floor, p.x, p.y)
        return self._finish(events)

    def enter_side_stairway(self, level: int) -> StepResult:
        """Descend from a revealed cliffside stairway beside the Black Mountain Crypt straight to that floor's ancient stairway."""
        assert self.player is not None
        p = self.player
        p.dungeon_level = max(1, int(level))
        farewell_events = self._maybe_retire_act1_companions_for_act2()
        p.in_town = False
        p.in_a_pit = False
        p.town_portal_exists = False
        p.first_descent_done = True
        floor = self._load_current_floor()
        landing = floor.landmarks.get("town_staircase", floor.landmarks["staircase"])
        p.x, p.y = landing
        self._update_fov()
        self.mode = GameMode.EXPLORING
        self.current_location_note = self._describe_floor_tile(floor, p.x, p.y)
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            *farewell_events,
            AudioEvent("sfx", "stairs_descend", loop=False),
            AudioEvent("music", "dungeon", loop=True),
            LogEvent(
                f"You descend the hidden cliffside stairway back into {floor.name} (Depth {floor.level}).",
                "lore",
            ),
        ]
        return self._finish(events)

    def _build_hint_event_body(self, hint_id: str) -> str:
        """Assemble the full story prose for hint_event_1/2/3 including restored original OpenBSD dynamic scenes."""
        assert self.player is not None
        p = self.player
        meta = self.data.lore_data["cutscenes"][hint_id]
        base_parts: list[str] = []
        if meta.get("text_file"):
            txt1 = self.data.read_lore_file(meta["text_file"]).strip()
            if txt1:
                base_parts.append(txt1)
        if meta.get("secondary_text_file"):
            txt2 = self.data.read_lore_file(meta["secondary_text_file"]).strip()
            if txt2:
                base_parts.append(txt2)
        base_body = "\n\n".join(base_parts)

        if hint_id == "hint_event_1":
            _, d10_cfg = self.data.biome_for_floor(10)
            d10_name = str(d10_cfg.get("name") or "the Dwarf Tunnels")
            sealed_note = (
                f"\"{p.name},\n"
                f"The guardian of {d10_name} has, in its possession, an ornate dagger of very fine craftsmanship. "
                f"It is imperative you retrieve it. Return here with it so that matters may progress.\n\n"
                f"                                                  — V\""
            )
            return f"{base_body}\n\n{sealed_note}" if base_body else sealed_note

        if hint_id == "hint_event_2":
            armor_nm = p.armor.name.lower() if p.armor and p.armor.id != "NoArmor" else "leather tunic"
            sikira_beat = (
                f"\n\nBoth you and Si'Kira turn to behold him. With a curt slap on the back, Si'Kira says, "
                f"\"Fortune favor you, {p.name}! By the look of him, you shall need it!\" She leaves your side and makes for the bar."
                if p.sikira_ally
                else ""
            )
            vanq_beat = ""
            notable_foes = [str(n) for n in (getattr(p, "notable_slain_bosses", None) or []) if n]
            if not notable_foes and getattr(p, "last_slain_boss", ""):
                notable_foes = [str(p.last_slain_boss)]
            if notable_foes:
                foes_str = ", ".join(notable_foes[:4])
                vanq_beat = f"\"The slayer of {foes_str}... and others besides!\"\n\n"
            elif int(getattr(p, "vanquished_foes", 0) or 0) > 0:
                vanq_beat = f"\"The slayer of {int(p.vanquished_foes)} beasts of the deep... and counting!\"\n\n"
            opener = (
                "As soon as she sees you, Jenna directs your attention to the opposite side of the room by raising her chin "
                "in that general direction. At the very same booth as last time sits the hulking barbarian, Tor'Bron."
                f"{sikira_beat}\n\n"
                f"You cautiously approach him...\n\n"
                f"\"Well! {p.name}!\" he bellows in his booming voice. \"Sit!\" Something in his dour demeanor tells you it is "
                f"not an invitation, but an order. You marvel at the size and strength of the man—his jet-black hair slicked "
                f"back, his long beard framing a strong jawbone, and his deep-set amber eyes burning with gripping intensity.\n"
                f"\"And where is it? Do you have it?\" he asks, his tone tense and distrustful.\n\n"
                f"You carefully retrieve the ornate runed dagger and pass it to him across the table. Roughly and without regard, "
                f"he swipes it from you, yanks it from its sheath, and launches it across the room—over the heads of all the "
                f"patrons on this side of the bar—until it abruptly lodges in the oak wall with a deafening bang.\n\n"
                f"{vanq_beat}"
                f"\"When first I saw you, I was...\" he searches for the word, \"...skeptical! But now, things are different! "
                f"Now I know you are able-bodied and strong! Good! Very good, this!\" He nods.\n\n"
                f"A sting of disrespect hits you. After the toil and struggle to retrieve the prized dagger, you realize it was "
                f"nothing more than a test to prove your mettle to this stranger!\n"
                f"\"You must be Tor'Bron!\" you say as you slide into the booth. His eyes narrow slightly and he takes a sip of ale. "
                f"Continuing, you say, \"I heard Vozzbozz address you the last time we saw each other. And may I add, I never doubted "
                f"your abilities!\"\n\n"
                f"Still alert, he thinks about your words. His glowering slowly turns to what must be a smile. Then he laughs—a deep "
                f"and hearty laugh—and fiercely slams the table with his fist so that the entire room shakes and falls silent. "
                f"\"Good! Never doubt them!\" Reaching his tree-trunk arm toward you, he slams you on the shoulder with a heavy hand. "
                f"You are thankful for the {armor_nm} you wear; without it, the blow would undoubtedly have been an injury! "
                f"Instinctively rubbing your aching shoulder, you reply plainly, \"I certainly shall not...\""
            )
            return f"{opener}\n\n{base_body}" if base_body else opener

        if hint_id == "hint_event_3":
            sikira_pre = (
                "\n\n\"Your friends await you,\" says Si'Kira with cool disinterest.\n"
                "\"Join us, will you?\" you ask, gesturing to the booth.\n"
                "Shaking her head and striding toward the bar she says, \"I choose my own friends.\""
                if p.sikira_ally
                else ""
            )
            armor_line = (
                f"The heavily-armored dwarf looks you over seemingly uninterested and rumbles, "
                f"\"'Tis decent {p.armor.name.lower()} ye wear there, friend.\" He takes a sip of his ale.\n\n"
                if (p.armor and p.armor.ac > 11)
                else ""
            )
            opener = (
                "Upon entering, you are met with the familiar sights, sounds, and smells of the inn. Scanning the bar area, "
                "you immediately notice the nasty-looking ornate dagger still lodged deep in the oak wall. Before you even "
                "have time to react, Lazarus swiftly glides down and lands on your shoulder. \"The master awaits you!\" he says "
                "plainly in his smooth tone. Off to your left, Vozzbozz sits in his regular booth across from a proud-looking "
                f"and rather stout dwarf.{sikira_pre}\n\n"
                "You approach the booth, and as you arrive, Lazarus deftly glides to Vozzbozz's shoulder.\n\n"
                f"{armor_line}"
                "The dwarf slides out of the booth and motions that you should take his place, then slides in next to Vozzbozz "
                "across from you.\n"
                f"\"Ah, {p.name}! Meet my good friend, Magnus Stormbringer,\" says Vozzbozz curtly. The dwarf promptly reaches "
                "his hand across the table and takes yours with a firm, brief grip and a nod.\n"
                "\"Well met,\" he says sincerely, in an alarmingly deep voice."
            )
            outro_parts: list[str] = []
            if p.sikira_ally:
                outro_parts.append(
                    "\"The Dark She-Elf makes five...\" interjects the raven.\n"
                    "Magnus briefly glances at Lazarus, and you suddenly deduce it has been the raven eavesdropping in the "
                    "dungeon depths below and reporting on your victories all this time. Motioning toward Si'Kira, Magnus asks, "
                    "\"Ye reckon yer friend yonder will lend her blade?\"\n"
                    "With a smirk, you respond immediately, \"Without a doubt.\""
                )
            outro_parts.append(
                "Magnus looks at you gravely. \"We shall meet Tor'Bron outside, and join ye in the depths presently!\"\n"
                "\"Well then, until we meet again...\" you say, draining your mug.\n"
                "\"Until then!\" your companions say in unison as they drink. You rise to your feet and approach the bar."
            )
            if p.sikira_ally:
                outro_parts.append(
                    "With a tall mug in a smooth, slender hand, Si'Kira remarks, \"That was quick. I have not yet finished my ale!\"\n"
                    "You set aside the pressing urgency weighing on you and reply, \"Please, take your time. In fact, I shall join you.\"\n"
                    "Jenna glides over and sets a mug on the oak bar. For a quiet moment, you share a drink and a smile beneath "
                    "the warm hearthlight, and forget the dark below for a little while..."
                )
            outro = "\n\n".join(outro_parts)
            return "\n\n".join(part for part in (opener, base_body, outro) if part)

        return base_body

    def open_tavern(self) -> StepResult:
        """Enter the Slumbering Bear Inn, triggering any unlocked story hint cutscenes."""
        assert self.player is not None
        p = self.player
        self._bar_chat_turns.clear()
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [AudioEvent("music", "tavern", loop=True)]

        # Check pending boss-clue tavern cutscenes (restored with full original dynamic prose!)
        if p.boss_hint_1 and not p.boss_hint_1_event:
            p.boss_hint_1_event = True
            self._queue_cutscene(
                "hint_event_1",
                custom_body=self._build_hint_event_body("hint_event_1"),
                after=lambda: self._show_tavern_menu(),
            )
            return self._finish(events)
        if p.boss_hint_2 and not p.boss_hint_2_event:
            p.boss_hint_2_event = True
            self._queue_cutscene(
                "hint_event_2",
                custom_body=self._build_hint_event_body("hint_event_2"),
                after=lambda: self._show_tavern_menu(),
            )
            return self._finish(events)
        if p.boss_hint_3 and not p.boss_hint_3_event:
            p.boss_hint_3_event = True
            self._queue_cutscene(
                "hint_event_3",
                custom_body=self._build_hint_event_body("hint_event_3"),
                after=lambda: self._show_tavern_menu(),
            )
            return self._finish(events)

        events.extend(self._show_tavern_menu())
        return self._finish(events)

    def _pick_fresh_line(self, key: str, pool: list[str], fallback: str = "") -> str:
        """Pick a random line from `pool` without repeating the exact previous line back-to-back."""
        if not pool:
            return fallback
        last = self._last_bar_line.get(key)
        candidates = [s for s in pool if str(s) != last] if len(pool) > 1 else pool
        chosen = str(self.rng.choice(candidates or pool))
        self._last_bar_line[key] = chosen
        return chosen

    def _merchant_quip(self, merchant: str, category: str, fallback: str = "") -> str:
        """Pick a random small-talk line for Lucino or Jahns from data/lore_events.json."""
        pool = (
            self.data.lore_data.get("merchant_banter", {})
            .get(merchant, {})
            .get(category, [])
        )
        return self._pick_fresh_line(f"merchant:{merchant}:{category}", list(pool), fallback)

    def _tavern_room_cost(self, p: PlayerState) -> int:
        """Compute economy-scaled Slumbering Bear Inn room & board cost by hero tier and active companion count."""
        base_cost = int(self.data.rules["town"]["tavern_room_cost"])
        tier_lvl = max(1, int(p.level), int(p.dungeon_level))
        # Scales smoothly from 10 GP (Lv 1 solo) -> 30 GP (Lv 5 solo) -> 70 GP (Lv 10 + 3 allies) -> 125 GP (Lv 20 + 4 allies)
        ally_board = len(p.active_allies()) * 5
        return base_cost + (tier_lvl - 1) * 5 + ally_board

    @staticmethod
    def _format_ally_names(allies: list[Any]) -> str:
        """Join companion names into natural English prose (e.g. 'Tor'Bron, Magnus, and Si'kira')."""
        names = [str(getattr(a, "name", "your companion")) for a in allies]
        if not names:
            return ""
        if len(names) == 1:
            return names[0]
        if len(names) == 2:
            return f"{names[0]} and {names[1]}"
        return ", ".join(names[:-1]) + f", and {names[-1]}"

    def _available_bar_patrons(self, p: PlayerState) -> list[tuple[str, str, str]]:
        """Return currently introduced tavern regulars `(npc_id, short_name, menu_label)` in gradual story cadence."""
        patrons: list[tuple[str, str, str]] = [
            ("jenna", "Jenna", "Talk to Jenna behind the bar"),
        ]
        if p.boss_hint_1_event or p.vozzbozz_ally:
            patrons.append(("vozzbozz", "Vozzbozz", "Chat with Vozzbozz (Human Wizard)"))
        if p.boss_hint_2_event or p.torbron_ally:
            patrons.append(("torbron", "Tor'Bron", "Drink with Tor'Bron (Barbarian)"))
        if p.sikira_ally:
            patrons.append(("sikira", "Si'Kira", "Talk to Si'Kira (Child of the Waning Moon)"))
        if p.boss_hint_3_event or p.magnus_ally:
            patrons.append(("magnus", "Magnus", "Speak with Magnus Stormbringer (Dwarven Warrior)"))
        return patrons

    def _show_tavern_menu(self, *, status_note: str | None = None) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Open The Slumbering Bear Inn drawer (resting, saving to disk, bar rumors, and tavern talk)."""
        assert self.player is not None
        p = self.player
        cost = self._tavern_room_cost(p)
        active_allies = p.active_allies()
        allies_need_rest = any(
            (a.hit_points < a.maximum_hit_points) or a.retreating
            for a in active_allies
        )
        needs_rest = (
            p.hit_points < p.maximum_hit_points
            or p.quantum_units < p.maximum_quantum_units
            or p.poisoned
            or p.necrotic
            or allies_need_rest
        )
        mercy_cot = needs_rest and p.gold < cost
        if status_note:
            lead = status_note
        elif p.last_slain_boss:
            lead = (
                f"A warm cheer rises from the tables as you step inside—word of {p.last_slain_boss}'s fall has reached "
                "every corner of the Slumbering Bear. Jenna pours you a fresh mug with a broad grin."
            )
        elif p.town_expansion_stage >= 4:
            lead = (
                "The Slumbering Bear hums with merchants, warm stew, and laughter—Fieldenberg's hearth has not known "
                "such warmth and hope in years. Jenna waves warmly from behind the oak bar."
            )
        elif p.town_expansion_stage in (1, 3):
            lead = (
                "Sawdust clings to the boots of two carpenters resting by the hearth. Jenna smiles from behind the bar: "
                "\"Hear those hammers outside? Folk are finally building again.\""
            )
        elif p.last_bounty_victim:
            lead = (
                f"Jenna nods approvingly as she wipes down the scarred oak bar. "
                f"\"Heard you settled {p.last_bounty_victim}'s account—the patrons have been toasting your name all evening.\""
            )
        else:
            lead = "Jenna wipes down the scarred oak bar as hearthlight flickers across weary patrons."

        can_rent = needs_rest or (p.gold >= cost)
        if mercy_cot:
            room_label = "Rest by the Hearth (0 GP — Jenna's Mercy)"
            room_detail = (
                "Jenna waives the fee while your purse is empty (restores party)"
                if active_allies
                else "Jenna waives the fee while your purse is empty"
            )
        elif active_allies:
            room_label = f"Rent Rooms for Party ({cost} GP)"
            if needs_rest:
                room_detail = "Full HP, QU, cure afflictions, rally companions • Sleep until Dawn"
            elif p.gold >= cost:
                room_detail = "Party is hale — sleep until Dawn & restock town shops"
            else:
                room_detail = f"Party is hale (need {cost} GP to sleep until Dawn)"
        else:
            room_label = f"Rent a Room ({cost} GP)"
            if needs_rest:
                room_detail = "Full HP, QU & cure afflictions • Sleep until Dawn"
            elif p.gold >= cost:
                room_detail = "Already hale — sleep until Dawn & restock town shops"
            else:
                room_detail = f"Already hale (need {cost} GP to sleep until Dawn)"

        kit_stock = self.merchant_stock_left("fieldenberg:camp_kits")
        kit_cap = self.merchant_stock_cap("fieldenberg:camp_kits")
        from sauengard.core.inventory import camp_kit_count as _ck_cnt
        kit_have = _ck_cnt(p)
        kit_cost = int(Item.from_catalog(self.data, "CampKit").buy_price) if "CampKit" in self.data.items else 45
        kit_lbl = (
            f"Buy Camp Kit ({kit_cost} GP) [Stock: {kit_stock}/{kit_cap}]"
            if kit_stock > 0
            else f"Buy Camp Kit (Sold Out — Restocks Tomorrow)"
        )
        kit_detail = f"2×1 pack bundle for dungeon camping • Have: {kit_have}"

        bar_patrons = self._available_bar_patrons(p)
        bar_names_lbl = ", ".join(short for _, short, _ in bar_patrons)

        prompt = PendingPrompt(
            kind="tavern",
            title="The Slumbering Bear Inn — Bar",
            body=(
                f"{lead}\n\n"
                f"Gold: {p.gold} GP  |  HP: {p.hit_points}/{p.maximum_hit_points}  |  QU: {p.quantum_units}/{p.maximum_quantum_units}"
            ),
            portrait="portrait.jenna",
            context={"backdrop": "tavern"},
            options=[
                PromptOption("r", room_label, enabled=can_rent, detail=room_detail),
                PromptOption("k", kit_lbl, enabled=(kit_stock > 0 and p.gold >= kit_cost), detail=kit_detail),
                PromptOption("t", "Talk to Jenna", enabled=True),
                PromptOption("b", f"Sit at the Bar ({bar_names_lbl})", enabled=True),
                PromptOption("s", "Save Character to Disk", enabled=True),
                PromptOption("e", "Exit Tavern", enabled=True),
            ],
            allow_cancel=True,
        )

        def _do_rent_room() -> list[LogEvent | AudioEvent | CombatFxEvent]:
            paid_coin = p.gold >= cost
            if paid_coin:
                p.gold -= cost
            if p.hit_points < p.maximum_hit_points:
                p.hit_points = p.maximum_hit_points
            p.quantum_units = p.maximum_quantum_units
            p.clear_afflictions()
            for ally in active_allies:
                ally.heal_full_and_rally()
            p.potion_of_strength_effect = False
            p.potion_of_strength_uses = 0
            p.quantum_strength_effect = False
            p.quantum_strength_uses = 0
            p.clear_protection_effect()
            p.advance_to_dawn()
            refreshed = self.ensure_merchant_stock()

            ally_names = self._format_ally_names(active_allies)
            restock_note = " Village merchants have restocked their shelves." if refreshed else ""
            if paid_coin:
                if not needs_rest:
                    if ally_names:
                        rest_msg = (
                            f"Jenna sets out hot venison stew and turns down warm beds upstairs. {ally_names} trade "
                            f"quiet stories beside the hearth before turning in—dawn breaks crisp over Fieldenberg.{restock_note}"
                        )
                    else:
                        rest_msg = (
                            "You turn in beneath heavy wool blankets upstairs while hearth-smoke curls past the "
                            f"rafters. Dawn breaks crisp over Fieldenberg.{restock_note}"
                        )
                elif ally_names:
                    rest_msg = (
                        f"Jenna sets out hot venison stew and turns down warm beds upstairs. {ally_names} trade "
                        "quiet stories beside the hearth before turning in—by dawn, your HP, Quantum Units, "
                        f"afflictions, and companions are fully restored!{restock_note}"
                    )
                else:
                    rest_msg = (
                        "You sleep deeply beneath heavy wool blankets upstairs while hearth-smoke curls past the "
                        f"rafters. HP, Quantum Units, and all afflictions fully restored!{restock_note}"
                    )
                sfx_ev = AudioEvent("sfx", "gold_coins", loop=False)
            else:
                if ally_names:
                    rest_msg = (
                        f"Seeing your empty purse and battered company, Jenna waves off the coin and banks up the "
                        f"hearth. You and {ally_names} rest on wool blankets beside the embers—'Pay me when you "
                        f"climb back out alive,' she murmurs. Full HP, QU, afflictions, and companions restored!{restock_note}"
                    )
                else:
                    rest_msg = (
                        "Seeing your empty purse and bruised face, Jenna waves off the coin and points to a warm "
                        "cot beside the hearth. 'Pay me when you climb back out alive.' HP, Quantum Units, and "
                        f"all afflictions fully restored!{restock_note}"
                    )
                sfx_ev = AudioEvent("sfx", "spell_heal", loop=False)

            self._show_tavern_menu(status_note=rest_msg)
            return [
                sfx_ev,
                LogEvent(rest_msg, "heal"),
            ]

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice == "k":
                ok, msg, evs = self.merchant_buy_camp_kit(merchant="tavern")
                self._show_tavern_menu(status_note=msg)
                return evs if ok else [LogEvent(msg, "warning")]
            if choice == "r":
                if not can_rent:
                    return [LogEvent(
                        f"You and your companions are already rested and hale, and a night's stay costs {cost} GP."
                        if active_allies
                        else f"You are already rested and hale, and a room for the night costs {cost} GP.",
                        "info",
                    )]
                if (not needs_rest) and p.gold >= cost:
                    ally_names = self._format_ally_names(active_allies)
                    if ally_names:
                        confirm_quote = (
                            f"Jenna glances over you and {ally_names}, setting a mug on the oak bar.\n\n"
                            f"\"Not a scratch on any of you, and your spirits are steady. Sure you want to spend "
                            f"{cost} GP on rooms just to pass the night until dawn and let the village shops restock?\""
                        )
                    else:
                        confirm_quote = (
                            "Jenna tilts her head, wiping down a tankard behind the bar.\n\n"
                            f"\"You look fresh as mountain snow—no cuts, no shakes, and your Wyrd's full. "
                            f"Sure you want to spend {cost} GP on a room just to sleep until dawn and let the village shops restock?\""
                        )
                    confirm_prompt = PendingPrompt(
                        kind="tavern_room_confirm",
                        title="The Slumbering Bear Inn — Confirm Room",
                        body=(
                            f"{confirm_quote}\n\n"
                            f"Gold: {p.gold} GP  |  HP: {p.hit_points}/{p.maximum_hit_points}  |  QU: {p.quantum_units}/{p.maximum_quantum_units}"
                        ),
                        portrait="portrait.jenna",
                        context={"backdrop": "tavern"},
                        options=[
                            PromptOption(
                                "y",
                                f"Yes, rent for the night ({cost} GP)",
                                enabled=True,
                                detail="Pass the night until Dawn & restock town shops",
                            ),
                            PromptOption(
                                "n",
                                "Never mind — save my coin",
                                enabled=True,
                                detail="Return to Jenna's Tavern Menu",
                            ),
                        ],
                        allow_cancel=True,
                    )

                    def _handle_confirm(c2: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                        if c2 == "y":
                            return _do_rent_room()
                        note = "\"Smart choice—keep your coin for steel and tonics,\" Jenna smiles."
                        self._show_tavern_menu(status_note=note)
                        return [LogEvent(note, "info")]

                    self._set_prompt(confirm_prompt, _handle_confirm, return_mode=GameMode.TOWN)
                    return []
                return _do_rent_room()
            if choice == "t":
                return self._show_bar_conversation("jenna")
            if choice == "b":
                self._show_bar_patrons()
                return []
            if choice == "s":
                save_game(p, save_dir=self.save_dir)
                self._show_tavern_menu(status_note=f"{p.name} saved to disk.")
                return [LogEvent(f"{p.name} saved to disk.", "system")]
            return self._leave_town_building("tavern")

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return []

    def _show_bar_patrons(self) -> None:
        """Let the player sit at the Slumbering Bear bar with Jenna and any companions already met in the story."""
        assert self.player is not None
        p = self.player
        patrons = self._available_bar_patrons(p)
        allowed_ids = {npc_id for npc_id, _, _ in patrons}
        opts = [PromptOption(f"talk:{npc_id}", lbl) for npc_id, _, lbl in patrons]
        opts.append(PromptOption("back", "Back to Tavern Menu"))
        bar_body = (
            "Firelight dances across oak stools and pewter tankards. The common room is quiet tonight—only Jenna "
            "tends the counter while a few cloaked strangers keep to the corners."
            if len(patrons) == 1
            else "Firelight dances across oak stools and pewter tankards. Who do you share a drink with?"
        )
        prompt = PendingPrompt(
            kind="tavern_bar",
            title="The Slumbering Bear — At the Bar",
            body=bar_body,
            portrait="portrait.jenna",
            context={"backdrop": "tavern", "pointer_menu": True},
            options=opts,
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice.startswith("talk:"):
                npc_id = choice.split(":", 1)[1]
                if npc_id in allowed_ids:
                    return self._show_bar_conversation(npc_id)
            self._show_tavern_menu()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

    def _show_bar_conversation(self, npc_id: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Show an interactive bar-scene conversation with the chosen patron's portrait on the main screen."""
        assert self.player is not None
        p = self.player
        bar_banter = self.data.lore_data.get("bar_banter", {})
        turn = self._bar_chat_turns.get(npc_id, 0)
        self._bar_chat_turns[npc_id] = turn + 1

        if npc_id == "jenna":
            title = "At the Bar — Jenna"
            portrait = "portrait.jenna"
            if turn == 0:
                opener = self._pick_fresh_line(
                    "bar:jenna_greet",
                    list(bar_banter.get("jenna", [])),
                    "Jenna leans over the scarred oak bar with a warm smile.",
                )
                if p.dungeon_level == 1:
                    if "level 1 treasure chest" in p.discovered_interactives:
                        tip = "Jenna grins: 'So you found that hidden hoard down in the catacombs! Careful—deeper floors hold far worse.'"
                    else:
                        tip = "Jenna leans in quietly: 'Old miners whisper of a pit in the Catacombs that hides a forgotten treasure hoard... and an iron cage to climb back out.'"
                else:
                    raw_tip = self._pick_fresh_line("bar:jenna_tips", list(self.data.lore_data.get("tavern_tips", [])), "")
                    tip = f"Jenna whispers: '{raw_tip}'" if raw_tip else ""
                body = f"{opener}\n\n{tip}" if tip else opener
                log_line = tip or opener
            else:
                # Subsequent drinks: clear the opening hint so it never sticks on screen; cycle fresh chit-chat & busy-barmaid lines!
                busy_pool = list(bar_banter.get("jenna_busy", []))
                chat_pool = list(bar_banter.get("jenna_chat", [])) + list(bar_banter.get("jenna", []))
                if turn >= 2 and busy_pool and self.rng.randint(1, 100) <= 30:
                    body = self._pick_fresh_line("bar:jenna_busy", busy_pool, "Jenna waves apologetically as she rushes to pour another table's mugs.")
                elif p.dungeon_level > 1 and self.rng.randint(1, 100) <= 35:
                    raw_tip = self._pick_fresh_line("bar:jenna_tips", list(self.data.lore_data.get("tavern_tips", [])), "")
                    body = f"Jenna refills your tankard and lowers her voice. '{raw_tip}'" if raw_tip else self._pick_fresh_line("bar:jenna_chat", chat_pool, "")
                else:
                    body = self._pick_fresh_line(
                        "bar:jenna_chat",
                        chat_pool,
                        "Jenna wipes down the scarred oak bar with a knowing smile.",
                    )
                log_line = body
        elif npc_id == "torbron":
            title = "At the Bar — Tor'Bron"
            portrait = "portrait.torbron"
            body = self._pick_fresh_line(
                "bar:torbron",
                list(bar_banter.get("torbron", [])),
                "Tor'Bron raises a heavy stout mug across the bar.",
            )
            log_line = body
        elif npc_id == "magnus":
            title = "At the Bar — Magnus"
            portrait = "portrait.magnus"
            body = self._pick_fresh_line(
                "bar:magnus",
                list(bar_banter.get("magnus", [])),
                "Magnus nods quietly from the shadows of the bar.",
            )
            log_line = body
        elif npc_id == "vozzbozz":
            title = "At the Bar — Vozzbozz"
            portrait = "portrait.vozzbozz"
            body = self._pick_fresh_line(
                "bar:vozzbozz",
                list(bar_banter.get("vozzbozz", [])),
                "Vozzbozz grins wildly over a foaming mug.",
            )
            log_line = body
        else:
            title = "At the Bar — Si'Kira"
            portrait = "portrait.sikira"
            pool_key = "sikira_ally" if p.sikira_ally else "sikira_early"
            raw_line = self._pick_fresh_line(
                f"bar:{pool_key}",
                list(bar_banter.get(pool_key, [])),
                "Si'Kira watches you quietly over a goblet of dark wine.",
            )
            body = raw_line.format(player_name=p.name)
            log_line = body

        prompt = PendingPrompt(
            kind="tavern_talk",
            title=title,
            body=body,
            portrait=portrait,
            context={"backdrop": "tavern"},
            options=[
                PromptOption("a", "Have another drink & keep talking"),
                PromptOption("p", "Speak with someone else at the bar"),
                PromptOption("b", "Back to Tavern Menu"),
            ],
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice == "a":
                return self._show_bar_conversation(npc_id)
            if choice == "p":
                self._show_bar_patrons()
                return []
            self._show_tavern_menu()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return [LogEvent(log_line, "lore")]

    def open_blacksmith(self, *, quip: str | None = None) -> StepResult:
        """Open Lucino's Forge menu (Repair / Whetstone Hone / Masterwork Temper / Buy / Sell / Manage)."""
        assert self.player is not None
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [AudioEvent("music", "blacksmith", loop=True)]
        self._show_blacksmith_root(quip=quip)
        return self._finish(events)

    def _blacksmith_reactive_greet(self) -> str:
        """Pick a grounded Lucino greeting reflecting slain bosses, bounties, and forge expansion."""
        assert self.player is not None
        p = self.player
        if p.last_slain_boss:
            return f"Word reached the anvil before you did — you felled {p.last_slain_boss}! Aye, let us inspect that edge."
        if p.town_expansion_stage >= 4:
            return "The new tempering furnace roars white-hot! Repairs, honing, or Masterwork Tempering — name it."
        if p.town_expansion_stage in (1, 3):
            return "Hear those saws and mallets outside? First honest building Fieldenberg has seen in ten winters!"
        if p.last_bounty_victim:
            return f"Saw {p.last_bounty_victim} struck from the Notice Board. Honest steel pays off, friend."
        return self._merchant_quip("lucino", "greet", "Aye, sound steel keeps you breathing below.")

    @staticmethod
    def _item_is_temperable(item: Item) -> bool:
        """Return True if an equipped piece of combat gear is mundane, untempered, and eligible for +1 Masterwork Tempering."""
        if not item.is_repairable or item.tempered:
            return False
        low = item.name.lower()
        if "+" in item.name or "masterwork" in low or "weird" in low or "wyrd" in low:
            return False
        if item.item_type == "Armor" and item.armor_bonus > 0:
            return False
        return item.item_type in ("Weapons", "Armor", "Shields", "Boots")

    @staticmethod
    def _temper_cost(item: Item) -> int:
        """Compute earned gold fee for Lucino's permanent +1 Masterwork Tempering."""
        base_val = max(160, int(item.buy_price or (item.sell_price * 3)))
        return max(120, int(round(base_val * 0.75)))

    def _all_worn_items(self) -> list[tuple[str, Item]]:
        """Collect all equipped and pack repairable items currently missing durability."""
        assert self.player is not None
        p = self.player
        worn: list[tuple[str, Item]] = []
        for slot_lbl, it in p.equipped_repairable_items():
            if it.durability < it.max_durability:
                worn.append((f"Equipped {slot_lbl}", it))
        for cat in ("Weapons", "Armor", "Shields", "Boots"):
            for it in p.pack.get(cat, []):
                if it.is_repairable and it.durability < it.max_durability:
                    worn.append((f"Pack {cat[:-1] if cat.endswith('s') else cat}", it))
        return worn

    def _show_blacksmith_root(self, *, quip: str | None = None) -> None:
        """Open Lucino's classic Diablo 1 Blacksmith menu (Repair, Hone, Temper, Buy, Sell, Manage)."""
        assert self.player is not None
        p = self.player
        pack_total = sum(len(v) for v in p.pack.values())
        repair_all_cost = p.total_equipped_repair_cost()
        worn_any = self._all_worn_items()
        line = quip or self._blacksmith_reactive_greet()

        # Compact status lines for equipped gear wear and active delve forge prep
        worn_eq = [
            f"{it.name} ({it.condition_label} {it.durability}/{it.max_durability})"
            for _, it in p.equipped_repairable_items()
            if it.durability < it.max_durability
        ]
        wear_line = (
            "Equipped Wear: " + ", ".join(worn_eq[:3])
            if worn_eq
            else "Equipped Gear: All Pristine"
        )
        if isinstance(p.forge_buff, dict):
            buff_line = f"Forge Prep: {p.forge_buff.get('name')} ({p.forge_buff.get('summary')}) — active this delve"
        else:
            buff_line = "Forge Prep: None (1 Whetstone Hone or Strap Tighten per delve)"

        repair_all_lbl = (
            f"Repair All Equipped Gear ({repair_all_cost} GP)"
            if repair_all_cost > 0
            else "Repair All Equipped Gear (All Pristine)"
        )
        hone_lbl = (
            "Whetstone Hone / Tighten Straps (Applied for this delve)"
            if isinstance(p.forge_buff, dict)
            else "Whetstone Hone / Tighten Straps (25 GP — 1 per delve)"
        )

        options: list[PromptOption] = [
            PromptOption(
                "repair_all",
                repair_all_lbl,
                enabled=(repair_all_cost > 0 and p.gold >= repair_all_cost),
            ),
            PromptOption(
                "repair_one",
                f"Repair Specific Item... ({len(worn_any)} worn)",
                enabled=(len(worn_any) > 0),
            ),
            PromptOption(
                "hone",
                hone_lbl,
                enabled=(not isinstance(p.forge_buff, dict)),
            ),
        ]
        if p.town_expansion_stage >= 4:
            temperables = [
                it for _, it in p.equipped_repairable_items() if self._item_is_temperable(it)
            ]
            options.append(
                PromptOption(
                    "temper",
                    f"Masterwork Temper (+1) [Expanded Forge] ({len(temperables)} eligible)",
                    enabled=(len(temperables) > 0),
                )
            )
        elif p.town_expansion_stage == 3:
            options.append(
                PromptOption(
                    "temper",
                    "Masterwork Temper (+1) — Forge Annex Under Construction",
                    enabled=False,
                )
            )

        options.extend([
            PromptOption("buy:weapons", "Buy Weapons"),
            PromptOption("buy:armor", "Buy Armor"),
            PromptOption("buy:shields", "Buy Shields"),
            PromptOption("buy:bootscloaks", "Buy Boots & Cloaks"),
            PromptOption("sell", f"Sell Individual Pack Items ({pack_total} items)", enabled=(pack_total > 0)),
            PromptOption("liquidate", f"Liquidate Entire Pack ({pack_total} items)", enabled=(pack_total > 0)),
            PromptOption("manage", "Manage / Equip Gear"),
            PromptOption("exit", "Exit Blacksmith"),
        ])

        title = "Lucino's Expanded Blacksmith" if p.town_expansion_stage >= 4 else "Lucino's Blacksmith"
        prompt = PendingPrompt(
            kind="blacksmith",
            title=title,
            body=(
                f"Lucino: \"{line}\"\n\n"
                f"Gold: {p.gold} GP  |  Pack items: {pack_total}\n"
                f"{wear_line}\n{buff_line}"
            ),
            portrait="portrait.lucino",
            context={"backdrop": "blacksmith", "pointer_menu": True},
            options=options,
            allow_cancel=True,
        )

        cat_map = {
            "weapons": "Weapons",
            "armor": "Armor",
            "shields": "Shields",
            "bootscloaks": "BootsCloaks",
        }

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice == "repair_all":
                cost_now = p.total_equipped_repair_cost()
                if cost_now <= 0:
                    self._show_blacksmith_root(quip="Your steel is already true — keep your coin.")
                    return []
                if p.gold < cost_now:
                    self._show_blacksmith_root(quip="Short on coin, friend. Bring back a little more gold.")
                    return [LogEvent(f"You need {cost_now} GP to repair all equipped gear.", "warning")]
                p.gold -= cost_now
                repaired_names: list[str] = []
                for _, it in p.equipped_repairable_items():
                    if it.durability < it.max_durability:
                        it.repair_full()
                        repaired_names.append(it.name)
                say = "Sound as the day it left the quench-barrel! Swing true below."
                self._show_blacksmith_root(quip=say)
                return [
                    AudioEvent("sfx", "forge_repair", loop=False),
                    LogEvent(
                        f"Lucino repairs {', '.join(repaired_names)} to Pristine condition for {cost_now} GP.",
                        "loot",
                    ),
                ]
            if choice == "repair_one":
                self._show_blacksmith_repair()
                return []
            if choice == "hone":
                self._show_blacksmith_hone()
                return []
            if choice == "temper" and p.town_expansion_stage >= 4:
                self._show_blacksmith_temper()
                return []
            if choice.startswith("buy:"):
                cat = cat_map.get(choice.split(":", 1)[1].lower())
                if cat is not None:
                    self._show_blacksmith_buy(cat)
                    return []
            if choice == "sell":
                self._show_blacksmith_sell()
                return []
            if choice == "liquidate":
                earned = 0
                count = 0
                # Sell only equipment entries — spare 1x1 potions & portal scrolls in pack_grid are preserved!
                kept_entries = []
                for entry in p.pack_grid.entries:
                    if is_consumable_item(entry.item):
                        kept_entries.append(entry)
                    else:
                        earned += entry.item.sell_price
                        self.record_merchant_buyback("lucino", entry.item, entry.item.sell_price)
                        count += 1
                p.pack_grid.entries = kept_entries
                sync_legacy_views(p)
                p.gold += earned
                say = self._merchant_quip("lucino", "liquidate", "Aye, well traded. I shall smelt this heap into something honest.")
                self._show_blacksmith_root(quip=say)
                return [
                    AudioEvent("sfx", "gold_coins", loop=False),
                    LogEvent(f"Liquidated {count} pack items for {earned} GP!", "loot"),
                    LogEvent(f"Lucino: \"{say}\"", "info"),
                ]
            if choice == "manage":
                self._show_equipment_manager(on_close=self._show_blacksmith_root)
                return []
            # Handle clean step-out whether entered via main smithy door or expanded Forge Annex door
            annex = self.town.building_by_action("forge_annex")
            if annex is not None and (p.town_x, p.town_y) in annex.door_tiles:
                return self._leave_town_building("forge_annex")
            return self._leave_town_building("blacksmith")

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

    def _show_blacksmith_repair(self, *, quip: str | None = None) -> None:
        """Open Lucino's individual item repair workbench (equipped & pack combat gear)."""
        assert self.player is not None
        p = self.player
        worn = self._all_worn_items()
        if not worn:
            self._show_blacksmith_root(quip="Every blade and buckle you carry is clean and sound.")
            return
        options: list[PromptOption] = []
        for idx, (slot_lbl, it) in enumerate(worn):
            cost = it.repair_cost()
            options.append(
                PromptOption(
                    f"rep:{idx}",
                    f"[{slot_lbl}] {it.name} — {it.condition_label} ({it.durability}/{it.max_durability}) — {cost} GP",
                    enabled=(p.gold >= cost),
                )
            )
        options.append(PromptOption("back", "Back to Blacksmith Menu"))
        line = quip or "Lay the notched steel upon the anvil, and I shall hammer it true."
        prompt = PendingPrompt(
            kind="blacksmith_repair",
            title="Lucino's Anvil — Repair Item",
            body=f"Lucino: \"{line}\"\n\nGold: {p.gold} GP",
            portrait="portrait.lucino",
            context={"backdrop": "blacksmith", "pointer_menu": True},
            options=options,
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice.startswith("rep:"):
                try:
                    idx = int(choice.split(":", 1)[1])
                except ValueError:
                    idx = -1
                if 0 <= idx < len(worn):
                    _, it = worn[idx]
                    cost = it.repair_cost()
                    if p.gold < cost:
                        self._show_blacksmith_repair(quip="Your purse falls short for that mending.")
                        return [LogEvent(f"You need {cost} GP to repair {it.name}.", "warning")]
                    p.gold -= cost
                    it.repair_full()
                    self._show_blacksmith_repair(quip=f"There — {it.name} rings true once more.")
                    return [
                        AudioEvent("sfx", "forge_repair", loop=False),
                        LogEvent(f"Lucino repairs {it.name} to Pristine condition for {cost} GP.", "loot"),
                    ]
            self._show_blacksmith_root()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

    def _show_blacksmith_hone(self, *, quip: str | None = None) -> None:
        """Offer Lucino's 1-per-delve Whetstone Hone (+1 Hit/+1 Dmg) or Armor Strap Tighten (+1 AC)."""
        assert self.player is not None
        p = self.player
        cost = 25
        already = isinstance(p.forge_buff, dict)
        has_weapon = p.wielded_weapon.is_repairable
        has_armor = p.armor.is_repairable or p.shield.is_repairable or p.boots.is_repairable
        line = quip or (
            "Five minutes upon the oilstone or a fresh leather buckle can mean the difference between climbing back up or remaining below."
        )
        prompt = PendingPrompt(
            kind="blacksmith_hone",
            title="Lucino's Workbench — Delve Preparation",
            body=(
                f"Lucino: \"{line}\"\n\n"
                f"Gold: {p.gold} GP  |  Limit: 1 preparation per delve (fades upon returning to Fieldenberg)"
            ),
            portrait="portrait.lucino",
            context={"backdrop": "blacksmith", "pointer_menu": True},
            options=[
                PromptOption(
                    "hone_blade",
                    f"Whetstone Hone on {p.wielded_weapon.name} (+1 Hit, +1 Dmg — {cost} GP)",
                    enabled=(not already and has_weapon and p.gold >= cost),
                ),
                PromptOption(
                    "tighten_armor",
                    f"Tighten Armor Straps & Rivets (+1 AC — {cost} GP)",
                    enabled=(not already and has_armor and p.gold >= cost),
                ),
                PromptOption("back", "Back to Blacksmith Menu"),
            ],
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice == "hone_blade" and not already and has_weapon:
                if p.gold < cost:
                    self._show_blacksmith_hone(quip="Need 25 GP for fresh oilstone work.")
                    return [LogEvent("Not enough gold.", "warning")]
                p.gold -= cost
                p.forge_buff = {
                    "id": "whetstone_hone",
                    "name": "Whetstone Hone",
                    "to_hit": 1,
                    "damage": 1,
                    "ac": 0,
                    "summary": "+1 Hit / +1 Dmg",
                }
                self._show_blacksmith_root(quip=f"Razor keen! {p.wielded_weapon.name} shall bite deep this delve.")
                return [
                    AudioEvent("sfx", "forge_hone", loop=False),
                    LogEvent(
                        f"Lucino draws your {p.wielded_weapon.name} across the oilstone (+1 Hit / +1 Dmg for this delve).",
                        "loot",
                    ),
                ]
            if choice == "tighten_armor" and not already and has_armor:
                if p.gold < cost:
                    self._show_blacksmith_hone(quip="Need 25 GP for fresh harness rivets and oil.")
                    return [LogEvent("Not enough gold.", "warning")]
                p.gold -= cost
                p.forge_buff = {
                    "id": "armor_straps",
                    "name": "Tightened Straps",
                    "to_hit": 0,
                    "damage": 0,
                    "ac": 1,
                    "summary": "+1 AC",
                }
                self._show_blacksmith_root(quip="Aye, snug plates, fresh oil, and zero rattle. That shall turn a wicked blow.")
                return [
                    AudioEvent("sfx", "forge_hone", loop=False),
                    LogEvent(
                        "Lucino tightens your armor straps and rivets (+1 AC for this delve).",
                        "loot",
                    ),
                ]
            self._show_blacksmith_root()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

    def _show_blacksmith_temper(self, *, quip: str | None = None) -> None:
        """Masterwork Tempering (+1) unlocked by Lucino's Stage-4 Expanded Forge Annex."""
        assert self.player is not None
        p = self.player
        eligible = [
            (slot_lbl, it)
            for slot_lbl, it in p.equipped_repairable_items()
            if self._item_is_temperable(it)
        ]
        if not eligible:
            self._show_blacksmith_root(
                quip="Every piece you wear is already enchanted or masterwork. Bring me a mundane piece when you desire it forged anew."
            )
            return
        options: list[PromptOption] = []
        for idx, (slot_lbl, it) in enumerate(eligible):
            cost = self._temper_cost(it)
            gain_txt = "+1 Hit / +1 Dmg" if it.item_type == "Weapons" else "+1 AC"
            options.append(
                PromptOption(
                    f"tmp:{idx}",
                    f"Temper [{slot_lbl}] {it.name} -> Masterwork (+1, {gain_txt}) — {cost} GP",
                    enabled=(p.gold >= cost),
                )
            )
        options.append(PromptOption("back", "Back to Blacksmith Menu"))
        line = quip or (
            "With the new tempering bellows roaring, I can fold and quench any mundane blade, mail, or shield into permanent Masterwork steel."
        )
        prompt = PendingPrompt(
            kind="blacksmith_temper",
            title="Lucino's Tempering Forge — Masterwork (+1)",
            body=f"Lucino: \"{line}\"\n\nGold: {p.gold} GP  |  Permanent +1 upgrade & +15 Max Durability (once per item)",
            portrait="portrait.lucino",
            context={"backdrop": "blacksmith", "pointer_menu": True},
            options=options,
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice.startswith("tmp:"):
                try:
                    idx = int(choice.split(":", 1)[1])
                except ValueError:
                    idx = -1
                if 0 <= idx < len(eligible):
                    _, it = eligible[idx]
                    cost = self._temper_cost(it)
                    if p.gold < cost:
                        self._show_blacksmith_temper(quip="White-hot coal and Tinbar alloy are not cheap, friend.")
                        return [LogEvent(f"You need {cost} GP to temper {it.name}.", "warning")]
                    p.gold -= cost
                    old_name = it.name
                    it.tempered = True
                    it.name = f"Masterwork {old_name} (+1)"
                    if it.item_type == "Weapons":
                        it.damage_bonus += 1
                        it.to_hit_bonus += 1
                    elif it.item_type == "Armor":
                        it.armor_bonus += 1
                    else:
                        it.ac += 1
                    it.max_durability += 15
                    it.repair_full()
                    it.sell_price = max(it.sell_price + 30, int(round(it.sell_price * 1.4)))
                    self._show_blacksmith_root(
                        quip=f"Aye, the finest work I have hammered all year! Wield {it.name} with pride."
                    )
                    return [
                        AudioEvent("sfx", "forge_repair", loop=False),
                        LogEvent(
                            f"MASTERWORK TEMPERED — Lucino reforges your {old_name} into {it.name} for {cost} GP!",
                            "loot",
                        ),
                    ]
            self._show_blacksmith_root()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

    def _prompt_construction_site(self, building: Any) -> StepResult:
        """Describe an active Fieldenberg carpentry site while timber scaffolding is up (Stages 1 & 3)."""
        assert self.player is not None
        p = self.player
        st = p.town_expansion_stage
        is_forge = (building.id == "forge_annex")
        if is_forge:
            body = (
                "Carpenters haul seasoned pine beams and firebrick beside Lucino's smithy, filling the crisp air "
                "with hand-saws, mallet blows, and pine shavings.\n\n"
                "A mason wipes soot from his brow and grins: \"With the road safer and trade rolling back into Fieldenberg, "
                "Lucino is raising a proper Masterwork Tempering Forge. Take one more delve beneath the Black Mountain, "
                "and it shall be lit and roaring when you climb back up!\""
            )
        else:
            body = (
                "Two village carpenters saw pine timbers and drive iron pegs along the south-east edge of the plaza, "
                "framing out a sturdy covered merchant stand.\n\n"
                "One of them calls down from the ladder: \"Word of your delving reached down the valley! A curio peddler "
                "named Oswin paid us to ready his pitch before nightfall. Make one more delve into the mountain, and his "
                "wagon shall stand open for trade when you return.\""
            )
        prompt = PendingPrompt(
            kind="construction_site",
            title=building.active_name(st).upper(),
            body=body,
            options=[PromptOption("leave", "Step back and let the carpenters work")],
            allow_cancel=True,
            context={"pointer_menu": True, "accent": [224, 178, 96]},
        )

        def _handle(_choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            return self._leave_town_building(building.action)

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _ensure_oswin_curio_offer(self) -> dict[str, Any]:
        """Return or roll Oswin's 1-per-delve wrapped Mystery Curio (classic Diablo 1 Wirt/Gheed gamble)."""
        assert self.player is not None
        p = self.player
        if isinstance(p.curio_offer, dict) and p.curio_offer.get("slot"):
            return p.curio_offer
        depth = max(1, int(p.max_depth_reached), int(p.dungeon_level))
        slot_specs = [
            ("Weapons", "Wrapped Oilcloth Parcel — Heavy Blade or Hafted Weapon?", 115 + depth * 28),
            ("Armor", "Iron-Strapped Crate — Scaled Mail or Fitted Breastplate?", 125 + depth * 30),
            ("Shields", "Canvas-Bound Bundle — Rim-Shod Buckler or Heater Shield?", 95 + depth * 24),
            ("Boots", "Waxed Leather Satchel — Reinforced Delver Boots?", 90 + depth * 22),
            ("Rings", "Velvet-Lined Tin Case — Tarnished Signet or Wyrd Ring?", 165 + depth * 36),
        ]
        slot, label, base_price = self.rng.choice(slot_specs)
        # Round nicely to nearest 5 GP for crisp tabletop pricing
        price = max(85, int(round(base_price / 5.0)) * 5)
        offer = {
            "slot": slot,
            "label": label,
            "price": price,
            "depth": depth,
            "purchased": False,
        }
        p.curio_offer = offer
        return offer

    def _reveal_oswin_curio_item(self, offer: dict[str, Any]) -> Item:
        """Unwrap Oswin's Mystery Curio into a depth-scaled item with genuine +1/+2 upside."""
        slot = str(offer.get("slot", "Weapons"))
        depth = max(1, int(offer.get("depth", 1)))
        # Target item level window slightly generous for gambling excitement
        max_lvl = min(20, depth + 3)
        min_lvl = max(1, depth - 2)

        def _valid_curio(it_raw: dict[str, Any]) -> bool:
            iid = str(it_raw.get("id", "")).lower()
            iname = str(it_raw.get("name", "")).lower()
            if iid.startswith(("no", "bare")) or iname.startswith(("no ", "bare ")) or iid == "weirdsword":
                return False
            return int(it_raw.get("buy_price", 0)) > 0 or int(it_raw.get("sell_price", 0)) > 0

        if slot == "Rings":
            candidates = [
                it_raw for it_raw in self.data.items.values()
                if it_raw.get("item_type") in ("Rings of Protection", "Rings of Regeneration", "Cloaks")
                and int(it_raw.get("minimum_level", 1)) <= max_lvl
                and _valid_curio(it_raw)
            ]
        else:
            candidates = [
                it_raw for it_raw in self.data.items.values()
                if it_raw.get("item_type") == slot
                and int(it_raw.get("minimum_level", 1)) <= max_lvl
                and _valid_curio(it_raw)
            ]

        if not candidates:
            return Item.from_catalog(self.data, "BroadSword")

        tier_matched = [c for c in candidates if int(c.get("minimum_level", 1)) >= min_lvl]
        pool = tier_matched or candidates
        # Weight slightly toward higher minimum_level & enhanced gear (Wirt/Gheed thrill)
        enhanced = [c for c in pool if "+" in str(c.get("name", ""))]
        if enhanced and self.rng.chance(0.55):
            chosen_raw = self.rng.choice(enhanced)
        else:
            chosen_raw = self.rng.choice(pool)
        item = Item.from_catalog(self.data, str(chosen_raw["id"]))
        # Oswin's Mystery Curio weapons have an enhanced chance to unveil Diablo-1 Prefixes & Suffixes!
        if item.item_type == "Weapons" and self.player is not None:
            from sauengard.core.combat import apply_weapon_affixes
            apply_weapon_affixes(self.data, self.player, item, self.rng, level_bonus=2)
        # Bonus surprise polish: 20% chance a mundane curio turns out to be a forgotten Masterwork (+1) relic!
        if not item.has_affixes and self._item_is_temperable(item) and self.rng.chance(0.20):
            item.tempered = True
            item.name = f"Fine {item.name} (+1)"
            if item.item_type == "Weapons":
                item.damage_bonus += 1
                item.to_hit_bonus += 1
            elif item.item_type == "Armor":
                item.armor_bonus += 1
            else:
                item.ac += 1
            item.max_durability += 10
            item.repair_full()
            item.sell_price = max(item.sell_price + 25, int(round(item.sell_price * 1.35)))
        return item

    def open_curio_cart(self) -> StepResult:
        """Open Oswin's Traveling Curio Cart (Thieves' Lockpicks, delve provisions, and 1 Mystery Curio per delve)."""
        assert self.player is not None
        self._show_curio_cart_menu()
        return self._finish([])

    def _show_curio_cart_menu(self, *, quip: str | None = None) -> None:
        """Render Oswin's Curio Cart merchant drawer with lockpicks, provisions, and mystery relic gambling."""
        assert self.player is not None
        p = self.player
        offer = self._ensure_oswin_curio_offer()
        lockpick_price = 35
        max_lockpicks = 5
        portal_price = 85
        potion_price = 35

        if quip:
            line = quip
        elif p.last_slain_boss:
            line = f"They are singing in the taproom of how you felled {p.last_slain_boss}! Let me draw something grand from the bottom crate."
        elif p.town_expansion_stage >= 4:
            line = "Warm road lanterns, Lucino's forge booming — Fieldenberg is the grandest trade post north of old Tinbar!"
        elif p.last_bounty_victim:
            line = f"My mule has not shied once upon the mountain switchbacks since you dealt with {p.last_bounty_victim}!"
        else:
            line = "Keep your coin purse close and your lockpicks closer, friend. Care to try your fortune on today's wrapped curio?"

        curio_bought = bool(offer.get("purchased", False))
        curio_price = int(offer.get("price", 120))
        curio_lbl = (
            "Mystery Curio — Sold Out (Fresh relic arrives after your next delve)"
            if curio_bought
            else f"Gamble Mystery Curio: {offer['label']} ({curio_price} GP)"
        )

        options = [
            PromptOption(
                "buy:lockpick",
                f"Buy Thieves' Lockpick / Prybar ({lockpick_price} GP) [Have: {p.lockpicks}/{max_lockpicks}]",
                enabled=(p.lockpicks < max_lockpicks and p.gold >= lockpick_price),
                detail="+4 bonus to Iron Safe dials & Chest trap disarming (consumed on use)",
            ),
            PromptOption(
                "buy:curio",
                curio_lbl,
                enabled=(not curio_bought and p.gold >= curio_price),
                detail="1 wrapped relic per delve — chance of enchanted +1/+2 gear or rare ring",
            ),
            PromptOption(
                "buy:portal",
                f"Buy Trader's Scroll of Wyrd Reprieve ({portal_price} GP) [Have: {total_consumable_count(p, 'town_portals')}]",
                enabled=(p.gold >= portal_price),
            ),
            PromptOption(
                "buy:potion",
                f"Buy Road-Brewed Healing Draught ({potion_price} GP) [Have: {total_consumable_count(p, 'potions_of_healing')}]",
                enabled=(p.gold >= potion_price),
            ),
            PromptOption("gossip", "Ask Oswin about trade & the mountain road"),
            PromptOption("exit", "Step away from Oswin's Cart"),
        ]

        prompt = PendingPrompt(
            kind="curio_cart",
            title="OSWIN'S CURIO CART",
            body=(
                f"Oswin: \"{line}\"\n\n"
                f"Gold: {p.gold} GP  |  Lockpicks: {p.lockpicks}/{max_lockpicks}  |  "
                f"Portals: {total_consumable_count(p, 'town_portals')}  |  Healing: {total_consumable_count(p, 'potions_of_healing')}"
            ),
            portrait="portrait.oswin",
            context={"pointer_menu": True, "accent": [224, 178, 96]},
            options=options,
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice == "buy:lockpick":
                if p.lockpicks >= max_lockpicks:
                    self._show_curio_cart_menu(quip="Your belt is already bristling with five picks — leave room for spoil!")
                    return []
                if p.gold < lockpick_price:
                    self._show_curio_cart_menu(quip="Good spring-steel costs 35 GP — no credit upon the mountain road!")
                    return [LogEvent("Not enough gold for a Thieves' Lockpick.", "warning")]
                p.gold -= lockpick_price
                p.lockpicks += 1
                self._show_curio_cart_menu(
                    quip="Fine tempered brass and steel — a grand tool for an iron safe dial or chest latch (+4)!"
                )
                return [
                    AudioEvent("sfx", "gold_coins", loop=False),
                    LogEvent(f"Bought a Thieves' Lockpick for {lockpick_price} GP (Carry: {p.lockpicks}).", "loot"),
                ]
            if choice == "buy:curio":
                if offer.get("purchased"):
                    self._show_curio_cart_menu(quip="Today's parcel is already claimed — I shall unearth another after your next delve.")
                    return []
                if p.gold < curio_price:
                    self._show_curio_cart_menu(quip="A mystery relic takes real coin, friend.")
                    return [LogEvent(f"You need {curio_price} GP for Oswin's Mystery Curio.", "warning")]
                p.gold -= curio_price
                offer["purchased"] = True
                found = self._reveal_oswin_curio_item(offer)
                evs: list[LogEvent | AudioEvent | CombatFxEvent] = [
                    AudioEvent("sfx", "gold_coins", loop=False),
                    LogEvent(
                        f"You unwrap Oswin's Mystery Curio ({curio_price} GP) and uncover: {found.summary()}!",
                        "loot",
                    ),
                ]
                self._open_equip_prompt(found)
                return evs
            if choice == "buy:portal":
                if p.gold < portal_price:
                    self._show_curio_cart_menu(quip="Short a few coins for that scroll.")
                    return [LogEvent("Not enough gold.", "warning")]
                to_belt, to_pack, overflow = add_consumable_to_player(self.data, p, "town_portals", 1)
                if overflow:
                    self._show_curio_cart_menu(quip="Your belt and pack are full to the brim! Free a 1×1 slot first.")
                    return [LogEvent("No space left on belt or in pack for a Scroll of Wyrd Reprieve.", "warning")]
                p.gold -= portal_price
                where = "belt" if to_belt else "pack"
                self._show_curio_cart_menu(quip="A grand bargain — cheaper than Jahns's counter, only mind you do not tell him I undercut his ink!")
                return [
                    AudioEvent("sfx", "gold_coins", loop=False),
                    LogEvent(f"Bought a Scroll of Wyrd Reprieve from Oswin for {portal_price} GP (placed in {where}).", "loot"),
                ]
            if choice == "buy:potion":
                if p.gold < potion_price:
                    self._show_curio_cart_menu(quip="Not quite enough coin for that draught.")
                    return [LogEvent("Not enough gold.", "warning")]
                to_belt, to_pack, overflow = add_consumable_to_player(self.data, p, "potions_of_healing", 1)
                if overflow:
                    self._show_curio_cart_menu(quip="Nowhere to tuck that phial — your belt and pack are packed solid!")
                    return [LogEvent("No space left on belt or in pack for a Potion of Healing.", "warning")]
                p.gold -= potion_price
                where = "belt" if to_belt else "pack"
                self._show_curio_cart_menu(quip="Tastes of crushed juniper and mountain iron, and works a charm.")
                return [
                    AudioEvent("sfx", "gold_coins", loop=False),
                    LogEvent(f"Bought a Potion of Healing from Oswin for {potion_price} GP (placed in {where}).", "loot"),
                ]
            if choice == "gossip":
                if p.town_expansion_stage >= 4:
                    g = (
                        "\"When first I wheeled up this pass, half the shutters in Fieldenberg stood nailed shut. "
                        "Now look — Lucino's tempering forge glows half the night, road lanterns guide wagons in, "
                        "and folk sleep soundly once more. All upon the back of your delves.\""
                    )
                elif p.town_expansion_stage == 3:
                    g = (
                        "\"Hear Lucino's carpenters hammering away? Once that tempering annex fires up, "
                        "he shall be able to reforge mundane blades and mail into genuine Masterwork gear!\""
                    )
                else:
                    g = (
                        "\"I trade between the valley river-towns and whatever mountain hamlets still stand. "
                        "Word reached the tollhouse that someone was clearing the Black Mountain — so I hitched the mule "
                        "and brought lockpicks and curios straight to your square.\""
                    )
                self._show_curio_cart_menu(quip=g.strip('"'))
                return [LogEvent(f"Oswin: {g}", "lore")]
            return self._leave_town_building("curio_cart")

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

    def _show_blacksmith_sell(self, *, quip: str | None = None) -> None:
        """Sell individual pack items to Lucino with live blacksmith banter (unlimited scrollable list, duplicates grouped ×N)."""
        assert self.player is not None
        p = self.player
        # Group identical items (same category + stat summary) so duplicate loot stays tidy
        grouped: list[tuple[str, int, Item, int]] = []
        seen_idx: dict[tuple[str, str], int] = {}
        total_items = 0
        for cat in PACK_CATEGORIES:
            for idx, it in enumerate(p.pack[cat]):
                total_items += 1
                gkey = (cat, it.summary())
                if gkey in seen_idx:
                    pos = seen_idx[gkey]
                    c0, i0, it0, cnt = grouped[pos]
                    grouped[pos] = (c0, i0, it0, cnt + 1)
                else:
                    seen_idx[gkey] = len(grouped)
                    grouped.append((cat, idx, it, 1))

        options: list[PromptOption] = []
        for slot_i, (_cat, _idx, it, cnt) in enumerate(grouped):
            qty = f" ×{cnt}" if cnt > 1 else ""
            options.append(PromptOption(f"sell:{slot_i}", f"Sell {it.summary()}{qty}  (+{it.sell_price} GP)"))
        options.append(PromptOption("back", "Back to Forge"))

        line = quip or self._merchant_quip("lucino", "browse", "Show me what you hauled up from the dark.")
        extra = f"  |  Pack Items: {total_items}" if total_items else ""
        body = f"Lucino: \"{line}\"\n\nYour Gold: {p.gold} GP{extra}"
        prompt = PendingPrompt(
            kind="blacksmith_sell",
            title="Sell Gear to Lucino",
            body=body,
            portrait="portrait.lucino",
            context={
                "backdrop": "blacksmith",
                "pointer_menu": True,
                "scrollable": True,
                "list_label": "Pack Items to Sell",
                "empty_text": "Your pack has nothing left to sell.",
                "action_hint": "Click to sell",
            },
            options=options,
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice.startswith("sell:"):
                raw_i = choice.split(":", 1)[1]
                if raw_i.isdigit():
                    pick = int(raw_i)
                    if 0 <= pick < len(grouped):
                        cat, idx, _it, _cnt = grouped[pick]
                        sold = p.pack[cat].pop(idx)
                        p.pack_grid.remove_item_ref(sold)
                        sync_legacy_views(p)
                        p.gold += sold.sell_price
                        say = self._merchant_quip("lucino", "sell", "Aye, fair trade. Coin is yours, steel is mine.")
                        self._show_blacksmith_sell(quip=say)
                        return [
                            AudioEvent("sfx", "gold_coins", loop=False),
                            LogEvent(f"Sold {sold.name} to Lucino for {sold.sell_price} GP.", "loot"),
                            LogEvent(f"Lucino: \"{say}\"", "info"),
                        ]
            self._show_blacksmith_root()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

    def _show_blacksmith_buy(self, category: str, *, quip: str | None = None) -> None:
        """Display level-gated weapons, armor, shields, or boots/cloaks available for purchase from Lucino."""
        assert self.player is not None
        p = self.player
        stock = self.data.items_data["blacksmith_stock"]
        item_ids = list(stock["Boots"]) + list(stock["Cloaks"]) if category == "BootsCloaks" else list(stock[category])
        catalog_items = sorted(
            [Item.from_catalog(self.data, iid) for iid in item_ids],
            key=lambda it: it.buy_price,
        )

        options: list[PromptOption] = []
        for it in catalog_items:
            dup = p.has_duplicate_item(it.item_type, it.name)
            can_buy = (p.gold >= it.buy_price) and (p.level >= it.minimum_level) and (not dup)
            note = "Owned" if dup else f"Lv {it.minimum_level} | {it.buy_price} GP"
            options.append(PromptOption(f"purchase:{it.id.lower()}", f"{it.summary()} — {note}", enabled=can_buy))
        options.append(PromptOption("back", "Back to Forge"))

        line = quip or self._merchant_quip("lucino", "browse", "Take your time. Cheap steel gets good folk buried.")
        cat_lbl = "Boots & Cloaks" if category == "BootsCloaks" else category
        prompt = PendingPrompt(
            kind="blacksmith_buy",
            title=f"Lucino's Forge — {cat_lbl}",
            body=f"Lucino: \"{line}\"\n\nYour Gold: {p.gold} GP  |  Your Level: {p.level}",
            portrait="portrait.lucino",
            context={
                "backdrop": "blacksmith",
                "pointer_menu": True,
                "scrollable": True,
                "list_label": f"{cat_lbl} in Stock",
                "empty_text": "Nothing currently forged in this category.",
                "action_hint": "Click to buy",
            },
            options=options,
            allow_cancel=True,
        )

        by_id = {it.id.lower(): it for it in catalog_items}

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice in ("back", "exit", "cancel"):
                self._show_blacksmith_root()
                return []
            if choice.startswith("purchase:"):
                iid = choice.split(":", 1)[1].lower()
                it = by_id.get(iid)
                if it is not None:
                    if p.has_duplicate_item(it.item_type, it.name):
                        self._show_blacksmith_buy(category, quip="You already carry one of these.")
                        return [LogEvent(f"You already own {it.name}.", "warning")]
                    if p.level < it.minimum_level:
                        self._show_blacksmith_buy(category, quip=f"Not ready for that yet — return at Level {it.minimum_level}.")
                        return [LogEvent(f"{it.name} requires Level {it.minimum_level}.", "warning")]
                    if p.gold < it.buy_price:
                        self._show_blacksmith_buy(category, quip="Short on coin. Bring back more spoil from the crypts.")
                        return [LogEvent(f"Not enough gold for {it.name} ({it.buy_price} GP).", "warning")]
                    if p.pack_grid.add_auto(it) is None:
                        gw, gh = item_grid_size(it)
                        self._show_blacksmith_buy(
                            category,
                            quip=f"No {gw}×{gh} room left in that pack! Store spare steel in your Iron Coffer first.",
                        )
                        return [LogEvent(f"Not enough space ({gw}×{gh}) in your 10×4 pack for {it.name}.", "warning")]
                    sync_legacy_views(p)
                    p.gold -= it.buy_price
                    say = self._merchant_quip("lucino", "buy", "Aye, well traded. Swing the right iron at the right throat.")
                    self._show_blacksmith_buy(category, quip=say)
                    return [
                        AudioEvent("sfx", "gold_coins", loop=False),
                        LogEvent(f"Purchased {it.name} for {it.buy_price} GP (placed in pack).", "loot"),
                        LogEvent(f"Lucino: \"{say}\"", "info"),
                    ]
            self._show_blacksmith_buy(category)
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

    def open_chemist(self) -> StepResult:
        """Open Jahns' Quantum Chemist shop (buy/sell belt potions & scrolls)."""
        assert self.player is not None
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [AudioEvent("music", "chemist", loop=True)]
        self._show_chemist_menu()
        return self._finish(events)

    def _show_chemist_menu(self, *, quip: str | None = None) -> None:
        """Open Jahns's Quantum Chemist shop menu for buying potions, elixirs, and Scrolls of Wyrd Reprieve."""
        assert self.player is not None
        p = self.player
        aroma = self.rng.choice(CHEMIST_AROMAS)
        stock_map = [
            ("buy:healingpotion", "HealingPotion", "potions_of_healing", "Buy Potion of Healing"),
            ("buy:strengthpotion", "StrengthPotion", "potions_of_strength", "Buy Potion of Strength"),
            ("buy:antidote", "Antidote", "antidotes", "Buy Antivenom"),
            ("buy:elixir", "Elixir", "elixirs", "Buy Clarifying Elixir"),
            ("buy:townportalimplements", "TownPortalImplements", "town_portals", "Buy Scroll of Wyrd Reprieve"),
        ]
        options: list[PromptOption] = []
        for key, iid, attr, label in stock_map:
            it = Item.from_catalog(self.data, iid)
            owned = total_consumable_count(p, attr)
            options.append(
                PromptOption(
                    key,
                    f"{label} ({it.buy_price} GP) [Have: {owned}]",
                    enabled=(p.gold >= it.buy_price),
                )
            )
        options.append(PromptOption("sell", "Sell Excess Consumables (20-25 GP each)"))
        options.append(PromptOption("exit", "Exit Chemist"))

        if quip:
            line = quip
        elif p.last_slain_boss:
            line = f"My barometers steadied the very hour you felled {p.last_slain_boss}! Remarkable work!"
        elif p.town_expansion_stage >= 4:
            line = "Fieldenberg has not hummed with such trade and lanternlight since before Tinbar fell!"
        elif p.town_expansion_stage in (1, 3):
            line = "Sawdust drifting into my reagent trays — yet I cannot find it in myself to be cross! The town is rebuilding!"
        elif p.last_bounty_victim:
            line = f"With {p.last_bounty_victim} cleared from the dark, my herb-runners can cross the south ridge safely again!"
        else:
            line = self._merchant_quip("jahns", "greet", "Welcome, welcome! Pray do not inhale beside the blue alembic.")
        prompt = PendingPrompt(
            kind="chemist",
            title="Jahns — Quantum Chemist",
            body=f"Jahns: \"{line}\"\nThe shop smells faintly of {aroma}.   |   Gold: {p.gold} GP",
            portrait="portrait.jahns",
            context={"backdrop": "chemist", "pointer_menu": True},
            options=options,
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            for key, iid, attr, _ in stock_map:
                if choice == key:
                    it = Item.from_catalog(self.data, iid)
                    if p.gold < it.buy_price:
                        self._show_chemist_menu(quip="Ah now, a touch light in the purse there, friend!")
                        return [LogEvent("Not enough gold.", "warning")]
                    to_belt, to_pack, overflow = add_consumable_to_player(self.data, p, attr, 1)
                    if overflow:
                        self._show_chemist_menu(
                            quip="Belt and pack are both stuffed to the seams! Clear a 1×1 cell first!"
                        )
                        return [LogEvent(f"No room left on belt or in pack for {it.name}.", "warning")]
                    p.gold -= it.buy_price
                    where = "belt" if to_belt else "pack reserve"
                    say = self._merchant_quip("jahns", "buy", "A grand choice, friend — mind you keep the cork seated tight!")
                    self._show_chemist_menu(quip=say)
                    return [
                        AudioEvent("sfx", "gold_coins", loop=False),
                        LogEvent(f"Bought {it.name} for {it.buy_price} GP (placed in {where}).", "loot"),
                        LogEvent(f"Jahns: \"{say}\"", "info"),
                    ]
            if choice == "sell":
                self._show_chemist_sell()
                return []
            return self._leave_town_building("chemist")

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

    def _show_chemist_sell(self, *, quip: str | None = None) -> None:
        """Open Jahns's buyback menu for selling spare belt/pack potions, antidotes, elixirs, and portal scrolls."""
        assert self.player is not None
        p = self.player
        sell_map = [
            ("sell:healingpotion", "HealingPotion", "potions_of_healing"),
            ("sell:strengthpotion", "StrengthPotion", "potions_of_strength"),
            ("sell:antidote", "Antidote", "antidotes"),
            ("sell:elixir", "Elixir", "elixirs"),
            ("sell:townportalimplements", "TownPortalImplements", "town_portals"),
        ]
        options = []
        for key, iid, attr in sell_map:
            it = Item.from_catalog(self.data, iid)
            cnt = total_consumable_count(p, attr)
            options.append(PromptOption(key, f"Sell 1 {it.name} (+{it.sell_price} GP) [Have: {cnt}]", enabled=(cnt > 0)))
        options.append(PromptOption("back", "Back to Chemist"))

        line = quip or self._merchant_quip("jahns", "browse_sell", "Ah, always glad to reclaim a good corked phial!")
        prompt = PendingPrompt(
            kind="chemist_sell",
            title="Sell to Jahns",
            body=f"Jahns: \"{line}\"\n\nGold: {p.gold} GP",
            portrait="portrait.jahns",
            context={"backdrop": "chemist", "pointer_menu": True},
            options=options,
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            for key, iid, attr in sell_map:
                if choice == key.lower() and total_consumable_count(p, attr) > 0:
                    it = Item.from_catalog(self.data, iid)
                    removed = remove_consumable_from_player(p, attr, 1)
                    if removed <= 0:
                        continue
                    p.gold += it.sell_price
                    say = self._merchant_quip("jahns", "sell", "A fair trade, friend — uncracked glass is dear as silver!")
                    self._show_chemist_sell(quip=say)
                    return [
                        AudioEvent("sfx", "gold_coins", loop=False),
                        LogEvent(f"Sold {it.name} for {it.sell_price} GP.", "loot"),
                        LogEvent(f"Jahns: \"{say}\"", "info"),
                    ]
            self._show_chemist_menu()
            return []

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)

    def open_equipment_manager(self) -> StepResult:
        """Open equipment swap prompt from Town or Exploration."""
        self._show_equipment_manager(on_close=None)
        return self._finish([])

    def _show_equipment_manager(self, on_close: Callable[[], None] | None) -> None:
        """Open the Hero Gear & Pack drawer allowing instant equipping, swapping, or dropping of items."""
        assert self.player is not None
        p = self.player
        grouped: list[tuple[str, int, Item, int]] = []
        seen_idx: dict[tuple[str, str], int] = {}
        total_pack = 0
        for cat in PACK_CATEGORIES:
            for idx, it in enumerate(p.pack[cat]):
                total_pack += 1
                gkey = (cat, it.summary())
                if gkey in seen_idx:
                    pos = seen_idx[gkey]
                    c0, i0, it0, cnt = grouped[pos]
                    grouped[pos] = (c0, i0, it0, cnt + 1)
                else:
                    seen_idx[gkey] = len(grouped)
                    grouped.append((cat, idx, it, 1))

        body = (
            f"Equipped:\n"
            f"  Weapon: {p.wielded_weapon.summary()}\n"
            f"  Armor:  {p.armor.summary()}\n"
            f"  Shield: {p.shield.summary()}\n"
            f"  Boots:  {p.boots.summary()}\n"
            f"  Cloak:  {p.cloak.summary()}\n"
            f"  Rings:  {p.ring_of_reg.summary()} | {p.ring_of_prot.summary()}\n"
            f"Total AC: {p.armor_class} | Stealth: {p.stealth} | Pack: {total_pack} item{'s' if total_pack != 1 else ''}"
        )
        options = [
            PromptOption(
                f"equip:{i}",
                f"Equip {it.summary()}{' ×' + str(cnt) if cnt > 1 else ''} [{cat}]",
            )
            for i, (cat, _, it, cnt) in enumerate(grouped)
        ]
        options.append(PromptOption("exit", "Exit Inventory"))

        prompt = PendingPrompt(
            kind="equipment",
            title="Equipment & Pack",
            body=body,
            options=options,
            allow_cancel=True,
            context={
                "pointer_menu": True,
                "scrollable": True,
                "total_pack": total_pack,
                "list_label": "Pack Items",
                "empty_text": "Your pack is currently empty.",
                "action_hint": "Click to equip",
            },
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice.startswith("equip:"):
                raw_i = choice.split(":", 1)[1]
                if raw_i.isdigit():
                    pick = int(raw_i)
                    if 0 <= pick < len(grouped):
                        _cat, _idx, new_item, _cnt = grouped[pick]
                        entry = next((e for e in p.pack_grid.entries if e.item is new_item), None)
                        if entry is not None:
                            ok, msg = quick_equip_pack_entry(self.data, p, entry)
                            self._show_equipment_manager(on_close=on_close)
                            if not ok:
                                return [LogEvent(msg, "warning")]
                            return [
                                AudioEvent("sfx", "equip_gear", loop=False),
                                LogEvent(f"Equipped {new_item.summary()}. AC is now {p.armor_class}.", "info"),
                            ]
                        # Fallback if legacy pack was mutated directly by a test
                        reconcile_grids_from_legacy(p)
                        entry = next((e for e in p.pack_grid.entries if e.item is new_item), None)
                        if entry is not None:
                            ok, msg = quick_equip_pack_entry(self.data, p, entry)
                            self._show_equipment_manager(on_close=on_close)
                            if not ok:
                                return [LogEvent(msg, "warning")]
                            return [
                                AudioEvent("sfx", "equip_gear", loop=False),
                                LogEvent(f"Equipped {new_item.summary()}. AC is now {p.armor_class}.", "info"),
                            ]
            if on_close is not None:
                on_close()
            else:
                self._clear_prompt()
            return []

        self._set_prompt(prompt, _handle)

    # -----------------------------------------------------------------------
    # Dungeon Exploration (8-Way N/S/E/W + NE/NW/SE/SW + OSR Encounters + Landmarks)
    # -----------------------------------------------------------------------

    def move(self, direction: str) -> StepResult:
        """Move 1 tile in any 8-way compass direction (N/S/E/W or NE/NW/SE/SW) in Town or Dungeon."""
        if self.player is None:
            return self._finish([])
        key = direction.strip().lower()
        if key not in DIR_DELTAS:
            return self._finish([LogEvent("Invalid movement direction (use N, S, E, W, NE, NW, SE, or SW).", "warning")])

        dx, dy = DIR_DELTAS[key]
        if self.mode == GameMode.TOWN:
            return self.step_to_town_tile(self.player.town_x + dx, self.player.town_y + dy)
        if self.mode != GameMode.EXPLORING or self.floor is None:
            return self._finish([])
        return self.step_to_tile(self.player.x + dx, self.player.y + dy)

    def step_to_town_tile(self, nx: int, ny: int, *, trigger_doors: bool = False) -> StepResult:
        """Step 1 tile (8-way, no corner-cutting) in the navigable Town of Fieldenberg.

        Passive movement (WASD/Arrows/Gamepad, hold-LMB steering, open-ground clicks) is pure
        navigation and never auto-opens shops/landmarks or warps through the Town Portal.
        Pass `trigger_doors=True` only when explicitly requesting doorway/portal entry on step.
        """
        if self.mode != GameMode.TOWN or self.player is None:
            return self._finish([])

        p = self.player
        dx = nx - p.town_x
        dy = ny - p.town_y
        if max(abs(dx), abs(dy)) != 1:
            return self._finish([LogEvent("Cannot skip tiles.", "warning")])

        st = p.town_expansion_stage
        ust = p.unlocked_town_stairways
        if not self.town.can_step(p.town_x, p.town_y, dx, dy, town_stage=st, unlocked_stairways=ust):
            return self._finish([AudioEvent("sfx", "wall_bump")])

        p.town_x, p.town_y = nx, ny
        self.current_location_note = self.town.describe_tile(
            nx, ny, portal_active=p.town_portal_exists, unlocked_stairways=ust, town_stage=st
        )
        ch = self.town.terrain_at(nx, ny)
        if ch in (".", "s"):
            step_sfx = "footstep_cobble" if ((nx + ny) % 2 == 0) else "footstep_cobble_alt"
        else:
            step_sfx = "footstep_grass" if ((nx + ny) % 2 == 0) else "footstep_grass_alt"

        if trigger_doors:
            if p.town_portal_exists and (nx, ny) == self.town.portal_tile:
                return self.enter_dungeon()
            b = self.town.door_building_at(nx, ny, unlocked_stairways=ust, town_stage=st)
            if b is not None and not b.action.startswith("cemetery_"):
                if b.action == "dungeon":
                    return self.town_action("crypt")
                return self.town_action(b.action)

        return self._finish([AudioEvent("sfx", step_sfx, loop=False)])

    def _dungeon_footstep_sfx(self, floor: DungeonFloor, nx: int, ny: int) -> str:
        """Select a light, surface-appropriate footstep SFX for the current dungeon biome or pit."""
        biome_id, _ = self.data.biome_for_floor(floor.level, in_pit=floor.is_pit)
        if floor.is_pit or biome_id == "pit":
            base = "footstep_slime"
        elif biome_id == "deep_realms":
            base = "footstep_cavern"
        elif biome_id in ("granite_sanctums", "long_hallway", "deaf_one_sanctum", "shattered_depths"):
            base = "footstep_granite"
        else:
            base = "footstep_stone"
        return base if ((nx + ny) % 2 == 0) else f"{base}_alt"

    def step_to_tile(self, nx: int, ny: int) -> StepResult:
        """Attempt to step onto an adjacent cardinal or diagonal tile (nx, ny) with no corner-cutting."""
        if self.mode == GameMode.TOWN:
            return self.step_to_town_tile(nx, ny)
        if self.mode != GameMode.EXPLORING or self.player is None or self.floor is None:
            return self._finish([])

        p = self.player
        floor = self.floor
        dx = nx - p.x
        dy = ny - p.y
        if max(abs(dx), abs(dy)) != 1:
            return self._finish([LogEvent("Cannot skip tiles.", "warning")])

        events: list[LogEvent | AudioEvent | CombatFxEvent] = []
        if not can_step_diagonal(floor, p.x, p.y, dx, dy):
            _, bcfg = self.data.biome_for_floor(floor.level, in_pit=floor.is_pit)
            events.append(AudioEvent("sfx", "wall_bump"))
            events.append(LogEvent(f"Your way is blocked by {bcfg['barrier_name']}.", "info"))
            return self._finish(events)

        old_x, old_y = p.x, p.y
        prev_visible = set(self.visible_tiles)
        prev_identified = dict(self._perception_rolls)

        # 0a. Walking directly into an active pursuer's tile: hold position facing it (never swap places!)
        if self.pursuer is not None and self.pursuer["pos"] == (nx, ny):
            events.extend(self._start_pursuer_ambush())
            return self._finish(events)

        # 0b. Walking directly onto a stocked guardian's tile: engage from (old_x, old_y) so tokens never overlap/swap!
        if (nx, ny) in floor.guardians:
            ginfo = floor.guardians[(nx, ny)]
            was_seen = (nx, ny) in prev_visible and prev_identified.get((floor.floor_key, nx, ny), False)
            events.append(self._guardian_approach_log(ginfo, was_seen_clearly=was_seen))
            events.extend(
                self._start_encounter(
                    ginfo.get("kind", "regular"),
                    guardian_pos=(nx, ny),
                    bonus_chest=bool(ginfo.get("bonus_chest", False)),
                    monster_id=ginfo.get("monster_id"),
                )
            )
            return self._finish(events)

        # 0b2. Walking directly onto Pee-wee's tile: hold position facing him and open the 1B encounter modal!
        if (
            self.peewee_actor is not None
            and self.peewee_actor.get("floor_key") == floor.floor_key
            and tuple(self.peewee_actor["tile"]) == (nx, ny)
        ):
            self._open_peewee_prompt()
            events.append(LogEvent("You step up to the peculiar little figure on the flagstones.", "lore"))
            return self._finish(events)

        # 0c. Walking directly onto an undefeated Exit Guardian or stationary floor boss:
        # keep player on (old_x, old_y) facing the boss anchored squarely on (nx, ny) (prevents dead-end icon swaps!).
        max_lvl = int(self.data.rules["progression"]["max_dungeon_level"])
        can_descend_step = (p.dungeon_level < max_lvl) or bool(p.queen_slain)
        if floor.landmarks.get("exit") == (nx, ny) and can_descend_step and not self.is_exit_cleared(floor.level):
            if floor.level == 24 and "AshAutokrator" in self.data.monsters:
                events.append(LogEvent("Furnace heat surges from the basalt dais — the Ash Autokrator raises his smoldering glaive to bar the descent!", "warning"))
                events.extend(self._start_encounter("exit", guardian_pos=(nx, ny), monster_id="AshAutokrator"))
            elif floor.level == 25 and not p.deaf_one_slain and "TheDeafOne" in self.data.monsters:
                events.append(LogEvent("All sound vanishes beneath the silent cathedral — The Deaf One, Architect of Silence, bars the abyssal descent!", "warning"))
                events.extend(self._start_encounter("deaf_one", guardian_pos=(nx, ny), monster_id="TheDeafOne"))
            else:
                events.append(LogEvent("A dreadful guardian bars the descending passage!", "warning"))
                events.extend(self._start_encounter("exit", guardian_pos=(nx, ny)))
            return self._finish(events)
        for bkey, bkind in (("elite_monster", "elite"), ("legendary_monster", "legendary")):
            if floor.landmarks.get(bkey) == (nx, ny):
                tag = f"level {floor.level} {bkind}"
                if tag not in p.discovered_interactives:
                    p.discovered_interactives.append(tag)
                    events.extend(
                        self._start_encounter(
                            bkind,
                            guardian_pos=(nx, ny),
                            monster_id=floor.landmark_monsters.get(bkey),
                        )
                    )
                    return self._finish(events)
        if floor.landmarks.get("wicked_queen") == (nx, ny) and "wicked_queen" not in p.discovered_interactives:
            p.discovered_interactives.append("wicked_queen")
            events.extend(
                self._queue_cutscene(
                    "queen_confrontation",
                    after=lambda pos=(nx, ny): self._start_encounter("queen", guardian_pos=pos),
                )
            )
            return self._finish(events)

        p.x, p.y = nx, ny
        p.steps_since_wandering_check += 1
        events.append(AudioEvent("sfx", self._dungeon_footstep_sfx(floor, nx, ny), loop=False))
        self._update_fov()

        # 0d. Automatic Boss Lair Threshold Triggers (no clicking needed — crossing the chamber threshold
        # marches hero & allies smoothly into battle positions facing North, then launches the climax!)
        if self._is_boss_lair_floor(floor):
            climax_spec: tuple[str, tuple[int, int], tuple[int, int], str] | None = None
            if (
                floor.level == 20
                and not p.queen_slain
                and "wicked_queen" not in p.discovered_interactives
                and p.y <= 11
            ):
                qx, qy = floor.landmarks.get("wicked_queen", (9, 5))
                hx, hy = (qx, qy + 2) if floor.is_walkable(qx, qy + 2) else ((qx, qy + 1) if floor.is_walkable(qx, qy + 1) else (p.x, p.y))
                climax_spec = ("queen", (hx, hy), (qx, qy), "Advancing toward the Throne of Bone...")
            elif (
                floor.level == 24
                and not self.is_exit_cleared(24)
                and "AshAutokrator" in self.data.monsters
                and p.y <= 12
            ):
                ex, ey = floor.landmarks.get("exit", (9, 6))
                hx, hy = (ex, ey + 1) if floor.is_walkable(ex, ey + 1) else (p.x, p.y)
                climax_spec = ("ash_autokrator", (hx, hy), (ex, ey), "Advancing into the Cinder-Iron Crucible...")
            elif (
                floor.level == 25
                and not p.deaf_one_slain
                and "TheDeafOne" in self.data.monsters
                and p.y <= 12
            ):
                ex, ey = floor.landmarks.get("exit", (9, 6))
                hx, hy = (ex, ey + 1) if floor.is_walkable(ex, ey + 1) else (p.x, p.y)
                climax_spec = ("deaf_one", (hx, hy), (ex, ey), "Advancing into the Cathedral of Silence...")
            elif (
                floor.level == 26
                and "crimson_ghost_focal" in floor.landmarks
                and int(p.crimson_ghost_stage) < 3
                and p.y <= 12
            ):
                fx, fy = floor.landmarks["crimson_ghost_focal"]
                hx, hy = (fx, fy + 1) if floor.is_walkable(fx, fy + 1) else (p.x, p.y)
                climax_spec = ("crimson_ghost", (hx, hy), (fx, fy), "Advancing toward the Cyclotrode Rift...")

            if climax_spec is not None:
                c_kind, c_target, c_boss_pos, c_caption = climax_spec
                if self.deferred_boss_march and (p.x, p.y) != c_target:
                    march_path = self._build_boss_march_path(floor, (p.x, p.y), c_target)
                    self.pending_boss_march = {
                        "kind": c_kind,
                        "level": int(floor.level),
                        "path": march_path,
                        "target": c_target,
                        "boss_pos": c_boss_pos,
                        "caption": c_caption,
                    }
                    return self._finish(events)
                self._launch_boss_climax(c_kind, c_target, c_boss_pos, events)
                return self._finish(events)

        # 0c. Unmissable Act I Story Guardrail: on Depths 6, 11, and 16, if the hero holds the prior
        #     clue/dagger and has not yet viewed the Slumbering Bear Inn cutscene, a forced Quantum Portal
        #     tears open as soon as they step off the entry staircase so story beats never go off the rails!
        if not floor.is_pit:
            forced_ev = self._maybe_trigger_forced_story_portal(floor)
            if forced_ev:
                events.extend(forced_ev)
                return self._finish(events)

        # 1. Check OSR stocked room guardians (stepping adjacent with clear sightline inside their room)
        guardian_trigger = self._find_triggered_guardian(floor, nx, ny)
        if guardian_trigger is not None:
            gpos, ginfo = guardian_trigger
            was_seen = gpos in prev_visible and prev_identified.get((floor.floor_key, gpos[0], gpos[1]), False)
            events.append(self._guardian_approach_log(ginfo, was_seen_clearly=was_seen))
            events.extend(
                self._start_encounter(
                    ginfo.get("kind", "regular"),
                    guardian_pos=gpos,
                    bonus_chest=bool(ginfo.get("bonus_chest", False)),
                    monster_id=ginfo.get("monster_id"),
                )
            )
            return self._finish(events)

        # 2. Check handcrafted/procedural landmarks at (nx, ny)
        landmark_events, triggered_combat_or_prompt = self._handle_landmarks(floor, nx, ny)
        events.extend(landmark_events)

        # 3. End-of-turn ticks (regen every 4 exploration steps, buff decay, poison/necrosis DoT)
        for cat, msg in p.apply_end_of_turn_ticks(in_combat=False):
            events.append(LogEvent(msg, cat))
        if p.hit_points <= 0:
            events.extend(self._begin_death_saves())
            return self._finish(events)

        # 4. Telengard-style Monster Pursuit tick (or distant shadow noticing you back away)
        if not triggered_combat_or_prompt and self.mode == GameMode.EXPLORING and self.current_cutscene is None:
            if self.pursuer is not None:
                px_m, py_m = self.pursuer["pos"]
                old_dist_sq = (px_m - old_x) ** 2 + (py_m - old_y) ** 2
                new_dist_sq = (px_m - nx) ** 2 + (py_m - ny) ** 2
                events.extend(self._tick_pursuit(moved_away=(new_dist_sq >= old_dist_sq)))
            else:
                events.extend(self._check_distant_stalker(floor, (old_x, old_y), (nx, ny)))

        # 5. OSR Wandering Monster Check (only if tile/pursuit didn't already trigger combat/prompt/town)
        if (
            not triggered_combat_or_prompt
            and self.pursuer is None
            and self.mode == GameMode.EXPLORING
            and self.current_cutscene is None
        ):
            events.extend(self._check_osr_wandering_monster(floor, noise=False))

        # 6. Chronicle atmospheric sightings: clearly identified monsters + unidentified misty shadows
        if (
            not triggered_combat_or_prompt
            and self.mode == GameMode.EXPLORING
            and self.current_cutscene is None
            and self.current_prompt is None
        ):
            events.extend(self._collect_identified_monster_sightings())
            events.extend(self._collect_misty_shadow_sightings())

        self.current_location_note = self._describe_floor_tile(floor, p.x, p.y)
        return self._finish(events)

    def interact_current_tile(self) -> StepResult:
        """Re-interact immediately with any landmark, dropped chest, or satchel on the hero's current tile."""
        if self.mode != GameMode.EXPLORING or self.player is None or self.floor is None:
            return self._finish([])
        p = self.player
        l_events, triggered = self._handle_landmarks(self.floor, p.x, p.y, reinteract=True)
        if triggered:
            return self._finish(l_events)
        return self._finish(l_events)

    def wait_turn(self) -> StepResult:
        """Hold position for 1 dungeon turn (pursuers close in, OSR wandering check, regen/DoT, re-interact)."""
        if self.mode != GameMode.EXPLORING or self.player is None or self.floor is None:
            return self._finish([])
        p = self.player
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [LogEvent("You pause and listen to the dripping dark...", "info")]
        for cat, msg in p.apply_end_of_turn_ticks(in_combat=False):
            events.append(LogEvent(msg, cat))
        if p.hit_points <= 0:
            events.extend(self._begin_death_saves())
            return self._finish(events)
        if self.pursuer is not None:
            events.extend(self._tick_pursuit(moved_away=False))
            return self._finish(events)
        p.steps_since_wandering_check += 2  # Waiting draws wandering beasts faster
        p.advance_world_time(5.5)  # +4.5 from end-of-turn tick = 10 in-game minutes passed while waiting
        events.extend(self._check_osr_wandering_monster(self.floor, noise=False))
        # If nothing interrupted your pause, re-present any interactive landmark beneath your feet
        # WITHOUT re-rolling initial entry hazards (pits, snapped elevators, teleporters)!
        if self.mode == GameMode.EXPLORING and self.current_prompt is None and self.current_cutscene is None:
            lm_evs, _ = self._handle_landmarks(self.floor, p.x, p.y, reinteract=True)
            events.extend(lm_evs)
        return self._finish(events)

    # -----------------------------------------------------------------------
    # Telengard-Style Non-Boss Monster Pursuit (Bosses NEVER Pursue!)
    # -----------------------------------------------------------------------

    def _pursuit_tier(self, monster: MonsterInstance) -> tuple[int, int]:
        """Return (required_steps_away_before_roll, base_shake_dc) based on monster cunning.

        Dregs (e.g. Gnolls, Goblins, Kobolds) allow a shake-off roll after 1 step;
        mid-tier hunters after 2 steps; wise/intelligent monsters require 3 steps first.
        """
        pcfg = self.data.rules.get("osr_pursuit", {})
        cunning = max(monster.wisdom, monster.intelligence)
        if cunning <= int(pcfg.get("dreg_max_cunning", 9)):
            return int(pcfg.get("dreg_steps", 1)), int(pcfg.get("dreg_shake_dc", 9))
        if cunning <= int(pcfg.get("hunter_max_cunning", 13)):
            return int(pcfg.get("hunter_steps", 2)), int(pcfg.get("hunter_shake_dc", 11))
        return int(pcfg.get("wise_steps", 3)), int(pcfg.get("wise_shake_dc", 13))

    def _begin_pursuit(
        self,
        monster: MonsterInstance,
        start_pos: tuple[int, int],
        *,
        guardian_room_id: int | None = None,
        guardian_bonus_chest: bool = False,
    ) -> bool:
        """Start Telengard-style pursuit for a regular (non-boss) monster."""
        if monster.is_boss or self.floor is None:
            return False
        req_steps, shake_dc = self._pursuit_tier(monster)
        self.pursuer = {
            "monster": monster,
            "pos": start_pos,
            "steps_fled": 0,
            "required_steps": req_steps,
            "shake_dc": shake_dc,
            "guardian_room_id": guardian_room_id,
            "guardian_bonus_chest": guardian_bonus_chest,
        }
        return True

    def _check_distant_stalker(
        self,
        floor: DungeonFloor,
        old_pos: tuple[int, int],
        new_pos: tuple[int, int],
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Fair OSR monster awareness roll when player backs away from a regular distant guardian.

        Rare on the upper levels (Depth 1-2), scaling up with dungeon depth so deeper
        denizens grow increasingly predatory as you descend.
        """
        assert self.player is not None
        if self.pursuer is not None:
            return []
        p = self.player
        pcfg = self.data.rules.get("osr_pursuit", {})
        base_dc = int(pcfg.get("shadow_stalk_base_dc", 15))
        depth_div = max(1, int(pcfg.get("shadow_stalk_depth_bonus_divisor", 3)))
        depth_bonus = max(0, floor.level - 1) // depth_div
        fkey = floor.floor_key

        for (gx, gy), ginfo in list(floor.guardians.items()):
            # Strictly ONLY regular monsters stalk; bosses stay guarding their posts!
            if ginfo.get("kind", "regular") != "regular":
                continue
            if (gx, gy) not in self.visible_tiles:
                continue
            old_dist = max(abs(gx - old_pos[0]), abs(gy - old_pos[1]))
            new_dist = max(abs(gx - new_pos[0]), abs(gy - new_pos[1]))
            if not (2 <= old_dist <= 4 and new_dist > old_dist):
                continue
            key = (fkey, gx, gy)
            if key in self._stalk_rolled:
                continue
            self._stalk_rolled.add(key)

            m = spawn_monster_for_encounter(
                self.data, p, "regular", self.rng, monster_id=ginfo.get("monster_id")
            )
            if m.is_boss:
                continue
            roll = self.rng.d20()
            dc = base_dc + p.dexterity_modifier + p.stealth
            if roll == 20 or (roll != 1 and (roll + m.wisdom_modifier + depth_bonus) >= dc):
                removed = floor.guardians.pop((gx, gy), None)
                rid = int(removed["room_id"]) if removed else None
                bchest = bool(removed.get("bonus_chest", False)) if removed else False
                if self._begin_pursuit(m, (gx, gy), guardian_room_id=rid, guardian_bonus_chest=bchest):
                    return [LogEvent("Something detaches from the distant shadows and begins stalking your trail!", "warning")]
        return []

    def _tick_pursuit(self, *, moved_away: bool) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Advance active pursuer 1 step along 8-way path or resolve a fair OSR Shake-Off check."""
        assert self.player is not None and self.floor is not None
        if self.pursuer is None:
            return []
        p = self.player
        floor = self.floor
        m: MonsterInstance = self.pursuer["monster"]
        if m.is_boss:
            self.pursuer = None
            return []

        if moved_away:
            self.pursuer["steps_fled"] += 1

        # Once the player has put enough steps between them (1 for dregs, 2 for hunters, 3 for wise foes),
        # roll the OSR Shake-Off check (scaling slightly tougher in the deep dungeon)!
        if moved_away and self.pursuer["steps_fled"] >= self.pursuer["required_steps"]:
            pcfg = self.data.rules.get("osr_pursuit", {})
            shake_div = max(1, int(pcfg.get("shake_depth_bonus_divisor", 4)))
            depth_dc = max(0, floor.level - 1) // shake_div
            r = self.rng.d20()
            dc = self.pursuer["shake_dc"] + max(0, m.wisdom_modifier) + depth_dc
            tot = r + p.dexterity_modifier + p.stealth
            st_bit = f"{p.stealth:+d} Stealth" if p.stealth else ""
            if r == 20 or (r != 1 and tot >= dc):
                self.pursuer = None
                return [
                    LogEvent(
                        f"You slip around a dark bend and lose the stalking footsteps behind you! "
                        f"(Stealth d20:{r}{p.dexterity_modifier:+d} DEX{st_bit} = {tot} vs DC {dc})",
                        "info",
                    )
                ]

        # Pursuer advances 1 tile along shortest 8-way path toward the player (no corner-cutting)
        cur_pos = self.pursuer["pos"]
        path = find_path_8way(floor, cur_pos, (p.x, p.y))
        if path:
            self.pursuer["pos"] = path[0]

        nx_m, ny_m = self.pursuer["pos"]
        cheb_dist = max(abs(nx_m - p.x), abs(ny_m - p.y))
        if cheb_dist == 0 or (not moved_away and cheb_dist <= 1):
            return self._start_pursuer_ambush()
        if cheb_dist <= 2:
            return [LogEvent("Heavy footsteps echo close behind you in the gloom...", "warning")]
        return []

    def _start_pursuer_ambush(self) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Re-engage combat with the pursuing monster, preserving its exact wounded HP!"""
        assert self.player is not None and self.pursuer is not None
        p = self.player
        p.opening_ambush_bonus = 0
        m: MonsterInstance = self.pursuer["monster"]
        m_pos = self.pursuer["pos"]
        self.active_pursuer_room_id = self.pursuer.get("guardian_room_id")
        bonus_chest = bool(self.pursuer.get("guardian_bonus_chest", False))
        self.pursuer = None

        self.active_monster = m
        self.active_guardian_pos = None
        self.active_guardian_bonus_chest = bonus_chest
        self.last_combat_tile = m_pos if m_pos != (p.x, p.y) else self._pick_combat_tile(None)
        self._combat_start_hp = p.hit_points
        self.last_combat_summary.clear()

        ambush_line = f"The pursuing {m.display_name} catches up to you out of the darkness!"
        intro_desc, _is_first = self.encounter_text.build_description(m, p, self.rng)
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            LogEvent(f"ENCOUNTER: {m.display_name} (Challenge Lv {m.level}, AC {m.armor_class})!", "encounter"),
            LogEvent(ambush_line, "warning"),
        ]
        if intro_desc:
            events.append(LogEvent(intro_desc, "lore"))
        self._present_encounter_intro(m, stealth_bonus=0, opening_note=ambush_line, intro_text=intro_desc)
        return events

    def _find_triggered_guardian(self, floor: DungeonFloor, px: int, py: int) -> tuple[tuple[int, int], dict[str, Any]] | None:
        if (px, py) in floor.guardians:
            return (px, py), floor.guardians[(px, py)]
        # Trigger if player steps adjacent (cardinally or diagonally with clear open corner) to a guardian token
        for _, dx, dy in ALL_DIRS:
            pos = (px + dx, py + dy)
            if pos in floor.guardians and can_step_diagonal(floor, px, py, dx, dy):
                return pos, floor.guardians[pos]
        return None

    def _check_osr_wandering_monster(
        self,
        floor: DungeonFloor,
        *,
        noise: bool,
        die_override: int | None = None,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Classic OSR wandering monster roll (1d6 / 1d8 every N steps, or immediately on noise)."""
        assert self.player is not None
        if self._is_boss_lair_floor(floor):
            return []
        p = self.player
        _, bcfg = self.data.biome_for_floor(floor.level, in_pit=floor.is_pit)
        interval = int(bcfg["wandering_step_interval"])
        if die_override is not None:
            die = max(1, int(die_override))
        else:
            die = int(self.data.rules["osr_encounters"]["noise_check_die"]) if noise else int(bcfg["wandering_die"])

        if not noise and p.steps_since_wandering_check < interval:
            return []
        if not noise:
            p.steps_since_wandering_check = 0

        roll = self.rng.randint(1, die)
        if roll != 1:
            return []

        # Contested Stealth Awareness vs the spawned monster's WIS + depth runs inside _start_encounter
        return self._start_encounter("regular", stealth_bonus=0)

    # -----------------------------------------------------------------------
    # Landmarks & Interactive Dungeon Events
    # -----------------------------------------------------------------------

    def _maybe_trigger_forced_story_portal(
        self,
        floor: DungeonFloor,
        *,
        require_clue: bool = True,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Pull the hero back to Fieldenberg on Depth 6/11/16 if the prior clue's tavern cutscene hasn't played yet."""
        if self.player is None:
            return []
        p = self.player
        required = self.data.lore_data["story_milestones"]["forced_portal_floors"].get(str(floor.level))
        if not required:
            return []
        if getattr(p, f"{required}_event", False):
            return []
        if require_clue and not getattr(p, required, False):
            return []

        hint_map = {
            "boss_hint_1": "hint_event_1",
            "boss_hint_2": "hint_event_2",
            "boss_hint_3": "hint_event_3",
        }
        hint_id = hint_map.get(str(required), "")
        p.forced_portal = True
        p.in_town = True
        p.town_portal_exists = True
        self.mode = GameMode.TOWN
        self._place_in_town(self.town.portal_return_tile)
        self.pending_town_portal_fx = {
            "direction": "to_town",
            "level": floor.level,
            "in_pit": p.in_a_pit,
            "floor_name": floor.name,
            "forced": True,
            "forced_story_hint": hint_id,
        }
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            AudioEvent("sfx", "portal_warp", loop=False),
            LogEvent(
                "A crackling Quantum Portal tears open before you, pulling you back to Fieldenberg!",
                "quantum",
            ),
        ]
        events.extend(self._expire_shrine_blessing_on_town_return())
        events.append(AudioEvent("music", "town", loop=True))
        return events

    def trigger_forced_portal_arrival_interception(self, hint_id: str) -> StepResult:
        """Meet the hero right at Fieldenberg's portal dais after a forced story return and escort them into the Inn."""
        assert self.player is not None
        p = self.player
        if hint_id == "hint_event_1" and p.boss_hint_1 and not p.boss_hint_1_event:
            title = "At the Portal Stones — Vozzbozz & Lazarus"
            portrait = "portrait.vozzbozz"
            body = (
                "As the violet rift steadies behind your boots, a tall figure in deep-purple robes steps forward from "
                "the flagstones—a glossy black raven perched motionless upon his shoulder.\n\n"
                f"\"Well returned, {p.name},\" says Vozzbozz quietly, his eyes catching the faint mark you bore from "
                "the Catacombs below. \"The dark beneath Fieldenberg has already taken notice of you.\"\n\n"
                "\"Ale is pouring at the Slumbering Bear!\" calls Lazarus in a surprisingly smooth, mellow baritone, "
                "hopping once upon his master's collar.\n\n"
                "Vozzbozz gestures down the lantern-lit lane toward the inn. \"Walk with me to the Slumbering Bear—there "
                "are matters we must speak of behind thick oak walls.\""
            )
            btn_lbl = "Walk with Vozzbozz to the Slumbering Bear Inn"
        elif hint_id == "hint_event_2" and p.boss_hint_2 and not p.boss_hint_2_event:
            title = "At the Portal Stones — Lazarus"
            portrait = "portrait.torbron"
            body = (
                "Before the last sparks of the Quantum Portal fade from your cloak, dark wings beat down out of the "
                "dusk and Lazarus lands squarely upon your shoulder!\n\n"
                f"\"Caw—you carry the ornate blade, {p.name}!\" the raven murmurs smoothly into your ear, eyeing the "
                "runed hilt tucked into your belt. \"Tor'Bron waits in the back booth at the Slumbering Bear, and his "
                "patience grows thinner by the tankard.\"\n\n"
                "Lazarus lifts off your shoulder and banks straight toward the glowing tavern doorway, glancing back to "
                "make certain you follow."
            )
            btn_lbl = "Follow Lazarus into the Slumbering Bear Inn"
        elif hint_id == "hint_event_3" and p.boss_hint_3 and not p.boss_hint_3_event:
            title = "At the Portal Stones — Lazarus"
            portrait = "portrait.magnus"
            body = (
                "As you step clear of Fieldenberg's carved portal stones, Lazarus swoops silently from the eaves and "
                "settles upon your shoulder with a soft rustle of black feathers.\n\n"
                f"\"The master awaits you at the Slumbering Bear, {p.name},\" Lazarus says gravely. \"And he does not "
                "sit alone—a stout son of the mountain has come to take your measure before the final descent.\"\n\n"
                "Taking wing toward the inn's hearth-lit windows, the raven calls back: \"Come—the hour of the deep "
                "halls is upon us!\""
            )
            btn_lbl = "Enter the Slumbering Bear Inn"
        else:
            return self._finish([])

        prompt = PendingPrompt(
            kind="story_portal_arrival",
            title=title,
            body=body,
            portrait=portrait,
            context={"backdrop": "tavern"},
            options=[
                PromptOption("enter", btn_lbl, enabled=True, detail="Proceed directly into the Slumbering Bear Inn"),
                PromptOption("later", "Remain in Fieldenberg Square for now", enabled=True, detail="Visit the Tavern whenever you are ready"),
            ],
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice == "enter":
                # Place hero right outside the tavern door and enter directly into the pending hint cutscene!
                if "tavern" in self.town.buildings:
                    self._place_in_town(self.town.buildings["tavern"].door)
                res = self.open_tavern()
                return list(res.events)
            return [LogEvent("The Slumbering Bear Inn awaits in Fieldenberg Square whenever you are ready.", "lore")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.TOWN)
        return self._finish([])

    def _handle_landmarks(
        self,
        floor: DungeonFloor,
        x: int,
        y: int,
        *,
        reinteract: bool = False,
    ) -> tuple[list[LogEvent | AudioEvent | CombatFxEvent], bool]:
        """Dispatch interactive dungeon landmarks at `(x, y)` (stairs, chests, shrines, safes, cubes, pits, bosses)."""
        assert self.player is not None
        p = self.player
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []

        # Floor-persisted hoarded/spoils chests dropped by slain foes open cleanly when stepped onto or clicked!
        dropped_map = self._floor_dropped_chests.get(floor.floor_key)
        if dropped_map and (x, y) in dropped_map:
            return self._open_dropped_hoard_chest(floor.floor_key, (x, y)), True

        hit = floor.landmark_at(x, y)
        if not hit:
            satchel_map = self._floor_satchels.get(floor.floor_key)
            if reinteract and satchel_map and satchel_map.get((x, y)):
                return self.open_floor_satchel((x, y)), True
            return events, False

        triggered = False
        pit_pfx = "pit " if floor.is_pit else ""
        for key in hit:
            if key == "deaf_one_portal_gate":
                forced_ev = self._maybe_trigger_forced_story_portal(floor, require_clue=False)
                if forced_ev:
                    events.extend(forced_ev)
                    return events, True

            elif key == "treasure_chest":
                tag = f"level {floor.level} {pit_pfx}treasure chest"
                if tag not in p.discovered_interactives:
                    self._prompt_regular_chest(tag, floor.level, is_pit=floor.is_pit)
                    triggered = True

            elif key == "quantum_treasure_chest":
                tag = f"level {floor.level} {pit_pfx}quantum treasure chest"
                if tag not in p.discovered_interactives:
                    self._prompt_quantum_chest(tag)
                    triggered = True

            elif key == "altar":
                tag = f"level {floor.level} {pit_pfx}altar"
                if tag not in p.discovered_interactives:
                    self._prompt_altar(tag)
                    triggered = True

            elif key == "throne":
                self._prompt_throne(floor.level)
                triggered = True

            elif key == "fountain":
                ftag = f"level {floor.level} {pit_pfx}fountain"
                if ftag in p.discovered_interactives:
                    if reinteract:
                        events.append(
                            LogEvent(
                                "The stone fountain stands parched and silent, its cracked basin encrusted with pale mineral salt.",
                                "info",
                            )
                        )
                else:
                    self._prompt_fountain(ftag)
                    triggered = True

            elif key == "teleporter":
                tp_tag = f"level {floor.level} teleporter"
                if tp_tag not in p.discovered_interactives:
                    if not reinteract:
                        p.discovered_interactives.append(tp_tag)
                        events.extend(
                            self._execute_teleporter_warp(
                                (p.x, p.y),
                                allow_level_shift=True,
                                source_label="Quantum Teleporter",
                                revealed_now=True,
                            )
                        )
                        triggered = True
                else:
                    self._prompt_teleporter_waypoint()
                    triggered = True

            elif key == "quantum_cube":
                cube_tag = f"level {floor.level} {pit_pfx}quantum cube"
                if cube_tag not in p.discovered_interactives:
                    if not reinteract:
                        events.append(AudioEvent("sfx", "cube_chime", loop=False))
                    self._prompt_quantum_cube(cube_tag)
                    triggered = True

            elif key == "grey_misty_cube":
                tag = f"level {floor.level} {pit_pfx}grey misty cube"
                if tag not in p.discovered_interactives:
                    if not reinteract:
                        events.append(AudioEvent("sfx", "spell_mind", loop=False))
                    self._prompt_grey_misty_cube(tag)
                    triggered = True

            elif key == "iron_safe":
                tag = f"level {floor.level} {pit_pfx}iron safe"
                if tag not in p.discovered_interactives:
                    self._prompt_iron_safe(tag)
                    triggered = True

            elif key == "fallen_adventurer":
                tag = f"level {floor.level} {pit_pfx}fallen adventurer"
                if tag not in p.discovered_interactives:
                    self._prompt_fallen_adventurer(tag)
                    triggered = True

            elif key == "scrying_obelisk":
                tag = f"level {floor.level} {pit_pfx}scrying obelisk"
                if tag not in p.discovered_interactives:
                    if not reinteract:
                        events.append(AudioEvent("sfx", "cube_chime", loop=False))
                    self._prompt_scrying_obelisk(tag)
                    triggered = True

            elif key == "wishing_well":
                tag = f"level {floor.level} {pit_pfx}wishing well"
                if tag not in p.discovered_interactives:
                    self._prompt_wishing_well(tag)
                    triggered = True

            elif key == "black_mirror":
                tag = f"level {floor.level} {pit_pfx}black mirror"
                if tag not in p.discovered_interactives:
                    if not reinteract:
                        events.append(AudioEvent("sfx", "spell_mind", loop=False))
                    self._prompt_black_mirror(tag)
                    triggered = True

            elif key == "runic_forge":
                tag = f"level {floor.level} {pit_pfx}runic forge"
                if tag not in p.discovered_interactives:
                    self._prompt_runic_forge(tag)
                    triggered = True

            elif key == "pit" and not floor.is_pit:
                events.extend(self._trigger_pit(floor, safe_edge=reinteract))
                triggered = True

            elif key == "pit_landing" and floor.is_pit:
                rope_tag = f"level {floor.level} pit rope used"
                if rope_tag not in p.discovered_interactives:
                    self._prompt_pit_rope_climb(floor)
                    triggered = True
                elif reinteract:
                    rappelled = f"level {floor.level} pit rappelled" in p.discovered_interactives
                    spent_msg = (
                        "The frayed rope lies snapped at the base of the slick shaft — only the Rusted Iron Cage Elevator can carry you out now."
                        if rappelled
                        else "Sheared stone handholds litter the base of the slick shaft — only the Rusted Iron Cage Elevator can carry you out now."
                    )
                    events.append(LogEvent(spent_msg, "warning"))
                    triggered = True

            elif key == "elevator" and floor.is_pit:
                events.extend(self._trigger_elevator(floor, safe_entry=reinteract))
                triggered = True

            elif key == "town_staircase" and not floor.is_pit:
                self._prompt_town_staircase()
                triggered = True

            elif key == "staircase" and not floor.is_pit:
                if 2 <= floor.level <= 19:
                    self._prompt_ascend_staircase(floor.level)
                    triggered = True
                elif floor.level == 1:
                    events.append(
                        LogEvent(
                            "The heavy doors at the top of the stairs remain barred and chained shut from above.",
                            "info",
                        )
                    )
                    triggered = True
                elif floor.level >= 20:
                    events.append(
                        LogEvent(
                            "The iron doors behind you are sealed tight by the Wicked Queen's Wyrdness — there is no retreat!",
                            "warning",
                        )
                    )
                    triggered = True

            elif key == "encounter_deaf_one_1":
                if "deaf_one_1" not in p.discovered_interactives:
                    events.extend(self._trigger_deaf_one_1())
                    triggered = True

            elif key == "encounter_deaf_one_2":
                tag = "deaf_one_2"
                if tag not in p.discovered_interactives:
                    p.discovered_interactives.append(tag)
                    orient = self.rng.choice(("north", "south", "east", "west"))
                    ally_reaction = (
                        "With nearly perfectly synchronized actions, your allies ready themselves toward the perceived threat, "
                        "as Deaf One remains perfectly still, relaxed, and disaffected.\n"
                        "'Peace, my friends! Peace!' you cry out, gesturing to the party to calm themselves. 'He is not an enemy!'\n"
                        "Deaf One nods, and you detect the hint of a smile forming on his gray flesh.\n\n"
                        if len(p.active_allies()) > 1
                        else ""
                    )
                    tpl = self.data.lore_data["cutscenes"]["deaf_one_2"]["dialogue"]
                    body = tpl.format(
                        orientation=orient,
                        ally_reaction=ally_reaction,
                        player_name=p.name,
                    )
                    if p.hit_points < p.maximum_hit_points:
                        events.append(LogEvent("The remnants of the low-lying fog pulse with Wyrdness...", "quantum"))
                        events.extend(self._apply_heal_event())
                    events.extend(
                        self._queue_cutscene(
                            "deaf_one_2",
                            custom_body=body,
                            after=lambda: [AudioEvent("music", "dungeon", loop=True)],
                        )
                    )
                    triggered = True

            elif key == "encounter_sikira":
                if not p.sikira_ally and "encounter_sikira" not in p.discovered_interactives:
                    events.extend(self._trigger_sikira_encounter())
                    triggered = True

            elif key == "encounter_the_party":
                if "encounter_the_party" not in p.discovered_interactives:
                    events.extend(self._trigger_party_reunion(floor))
                    triggered = True

            elif key == "elite_monster":
                tag = f"level {floor.level} elite"
                if tag not in p.discovered_interactives:
                    p.discovered_interactives.append(tag)
                    events.extend(self._start_encounter("elite", monster_id=floor.landmark_monsters.get("elite_monster")))
                    triggered = True

            elif key == "legendary_monster":
                tag = f"level {floor.level} legendary"
                if tag not in p.discovered_interactives:
                    p.discovered_interactives.append(tag)
                    events.extend(self._start_encounter("legendary", monster_id=floor.landmark_monsters.get("legendary_monster")))
                    triggered = True

            elif key == "wicked_queen":
                tag = "wicked_queen"
                if tag not in p.discovered_interactives:
                    p.discovered_interactives.append(tag)
                    events.extend(
                        self._queue_cutscene(
                            "queen_confrontation",
                            after=lambda: self._start_encounter("queen"),
                        )
                    )
                    triggered = True

            elif key == "exit":
                max_lvl = int(self.data.rules["progression"]["max_dungeon_level"])
                can_descend_here = (p.dungeon_level < max_lvl) or bool(p.queen_slain)
                if can_descend_here:
                    # Guarantee players ALWAYS encounter Deaf One on procedural Level 1 before descending!
                    if floor.level == 1 and "deaf_one_1" not in p.discovered_interactives:
                        def _after_deaf_one_at_exit() -> list[LogEvent | AudioEvent | CombatFxEvent]:
                            if not self.is_exit_cleared(1):
                                return [
                                    AudioEvent("music", "dungeon", loop=True),
                                    LogEvent("A dreadful guardian bars the descending passage!", "warning"),
                                ] + self._start_encounter("exit")
                            return [AudioEvent("music", "dungeon", loop=True)] + self._prompt_descend_exit(1)

                        events.extend(self._trigger_deaf_one_1(after=_after_deaf_one_at_exit, at_exit=True))
                        triggered = True
                    # Guarantee players ALWAYS meet Si'Kira on Depth 12 even if they speedrun to the exit!
                    elif floor.level == int(self.data.lore_data["story_milestones"].get("sikira_floor", 12)) and not p.sikira_ally:
                        lvl_s = floor.level

                        def _after_sikira_at_exit() -> list[LogEvent | AudioEvent | CombatFxEvent]:
                            if not self.is_exit_cleared(lvl_s):
                                return [
                                    AudioEvent("music", "dungeon", loop=True),
                                    LogEvent("A dreadful guardian bars the descending passage!", "warning"),
                                ] + self._start_encounter("exit")
                            return [AudioEvent("music", "dungeon", loop=True)] + self._prompt_descend_exit(lvl_s)

                        events.extend(self._trigger_sikira_encounter(after=_after_sikira_at_exit))
                        triggered = True
                    # Guarantee players ALWAYS reunite with Tor'Bron, Magnus Stormbringer & Vozzbozz on Depth 17!
                    elif (
                        floor.level == int(self.data.lore_data["story_milestones"].get("party_reunion_floor", 17))
                        and "encounter_the_party" not in p.discovered_interactives
                    ):
                        lvl_p = floor.level

                        def _after_party_at_exit() -> list[LogEvent | AudioEvent | CombatFxEvent]:
                            if not self.is_exit_cleared(lvl_p):
                                return [
                                    AudioEvent("music", "dungeon", loop=True),
                                    LogEvent("A dreadful guardian bars the descending passage!", "warning"),
                                ] + self._start_encounter("exit")
                            return [AudioEvent("music", "dungeon", loop=True)] + self._prompt_descend_exit(lvl_p)

                        events.extend(self._trigger_party_reunion(floor, after=_after_party_at_exit))
                        triggered = True
                    elif floor.level == 25 and not p.deaf_one_slain and "TheDeafOne" in self.data.monsters:
                        events.append(
                            LogEvent(
                                "All sound vanishes beneath the obsidian vault — The Deaf One, Architect of Silence, bars the abyssal descent!",
                                "warning",
                            )
                        )
                        events.extend(self._start_encounter("deaf_one", monster_id="TheDeafOne"))
                        triggered = True
                    elif "crimson_ghost_focal" in floor.landmarks:
                        if self._post_prompt_queue or self.current_prompt is not None:
                            lvl_now = floor.level
                            self._post_prompt_queue.append(lambda l=lvl_now: self._prompt_descend_exit(l))
                        else:
                            self._prompt_descend_exit(floor.level)
                        triggered = True
                    elif not self.is_exit_cleared(floor.level):
                        events.append(LogEvent("A dreadful guardian bars the descending passage!", "warning"))
                        events.extend(self._start_encounter("exit"))
                        triggered = True
                    else:
                        if self._post_prompt_queue or self.current_prompt is not None:
                            lvl_now = floor.level
                            self._post_prompt_queue.append(lambda l=lvl_now: self._prompt_descend_exit(l))
                        else:
                            self._prompt_descend_exit(floor.level)
                        triggered = True

        return events, triggered

    def _trigger_sikira_encounter(
        self,
        *,
        after: Callable[[], list[LogEvent | AudioEvent | CombatFxEvent]] | None = None,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Trigger the mandatory Depth 12 dungeon introduction of Si'Kira (in her room or as exit failsafe)."""
        assert self.player is not None
        p = self.player
        if "encounter_sikira" not in p.discovered_interactives:
            p.discovered_interactives.append("encounter_sikira")
        p.sikira_ally = True
        self._update_fov()
        tier = str(min(20, max(1, p.level + 1)))
        foe_id = self.rng.choice(self.data.monsters_data["challenge_table"][tier])
        foe_name = self.data.monsters[foe_id]["name"]
        flank = self.rng.choice(("left", "right", "rear"))
        tpl = self.data.lore_data["cutscenes"]["sikira_join"]["dialogue"]
        body = tpl.format(
            monster_name=foe_name,
            weapon_name=p.wielded_weapon.name,
            flank=flank,
            player_name=p.name,
        )
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            LogEvent("Si'Kira, Child of the Waning Moon, joins your quest!", "lore"),
        ]
        after_cb = after if after is not None else (lambda: [AudioEvent("music", "dungeon", loop=True)])
        events.extend(self._queue_cutscene("sikira_join", custom_body=body, after=after_cb))
        return events

    def _trigger_party_reunion(
        self,
        floor: DungeonFloor,
        *,
        after: Callable[[], list[LogEvent | AudioEvent | CombatFxEvent]] | None = None,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Reunite the hero with Tor'Bron, Magnus Stormbringer, and Vozzbozz cleanly on Depth 17."""
        assert self.player is not None
        p = self.player
        if "encounter_the_party" not in p.discovered_interactives:
            p.discovered_interactives.append("encounter_the_party")
        p.torbron_ally = True
        p.magnus_ally = True
        p.vozzbozz_ally = True
        self._update_fov()
        sikira_line = (
            " 'And I speak for us all when I say you are a welcome ally, Si'Kira!'"
            if p.sikira_ally
            else ""
        )
        party_txt = self.data.read_lore_file("encounter_the_party.txt")
        if floor.level < 20:
            lead_in = (
                f"Right beside the granite stair landing of Depth {floor.level}, Tor'Bron, Magnus Stormbringer, "
                "and Vozzbozz step forward from the torchlit vestibule with steel drawn!\n"
                f"'Well met, {p.name},' says Vozzbozz.{sikira_line}\n\n"
            )
            party_txt = party_txt.replace(
                "This tunnel will bring us to her lair.",
                "These outer granite sanctums lead down to her lair.",
            )
        else:
            lead_in = (
                "Tor'Bron, Magnus Stormbringer, and Vozzbozz fall in beside you along the torchlit flagstones!\n"
                f"'Well met, {p.name},' says Vozzbozz.{sikira_line}\n\n"
            )
        intro = lead_in + party_txt
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            LogEvent("Tor'Bron, Magnus Stormbringer, and Vozzbozz join your party!", "lore"),
        ]
        after_cb = after if after is not None else (lambda: [AudioEvent("music", "dungeon", loop=True)])
        events.extend(self._queue_cutscene("party_reunion", custom_body=intro, after=after_cb))
        return events

    def _trigger_deaf_one_1(
        self,
        *,
        after: Callable[[], list[LogEvent | AudioEvent | CombatFxEvent]] | None = None,
        at_exit: bool = False,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Trigger the mandatory Level 1 Deaf One encounter & cutscene (on his tile or as exit failsafe)."""
        assert self.player is not None
        p = self.player
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []
        if "deaf_one_1" in p.discovered_interactives:
            return events
        p.discovered_interactives.append("deaf_one_1")
        orient = self.rng.choice(("north", "south", "east", "west"))
        tpl = self.data.lore_data["cutscenes"]["deaf_one_1"]["dialogue"]
        body = tpl.format(
            orientation=orient,
            weapon_name=p.wielded_weapon.name,
            player_name=p.name,
        )
        if at_exit:
            lead = body[0].lower() + body[1:] if body else ""
            body = f"As you begin to descend, {lead}"
        else:
            # Sidestep compass direction when approaching his misty shadow from any side
            prefix = f"From the {orient}, "
            if body.startswith(prefix):
                body = "Out of the swirling gloom before you, " + body[len(prefix):]
        if p.hit_points < p.maximum_hit_points:
            events.append(LogEvent("The remnants of the low-lying fog pulse with Wyrdness...", "quantum"))
            events.extend(self._apply_heal_event())
        after_cb = after or (lambda: [AudioEvent("music", "dungeon", loop=True)])
        events.extend(self._queue_cutscene("deaf_one_1", custom_body=body, after=after_cb))
        return events

    def is_exit_cleared(self, level: int | None = None) -> bool:
        """Return True if the exit guardian on `level` (or current floor) has been slain."""
        if self.player is None:
            return False
        lvl = level if level is not None else self.player.dungeon_level
        return f"level {lvl} exit guardian" in self.player.discovered_interactives

    def _prompt_descend_exit(self, level: int) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Offer to descend to the next floor or remain on the current level to keep exploring."""
        assert self.player is not None
        p = self.player
        next_lvl = level + 1
        _, bcfg = self.data.biome_for_floor(level, in_pit=False)
        down_phrase = bcfg.get("stairs_down_phrase", "a steep stone stairway descends deeper")
        if next_lvl == 20:
            final_warn = (
                "\n\nWARNING: Beyond this descent lies the Long Hallway of Wicked Queen Jannbrielle — "
                "once you descend to Depth 20, the iron doors will seal behind you with no retreat!"
            )
        elif next_lvl == 25:
            final_warn = (
                "\n\nOMEN: An absolute hush rises from below — Depth 25 holds the Throne of Silence "
                "and The Deaf One himself."
            )
        elif next_lvl == 26:
            final_warn = (
                "\n\nBEYOND THE SANCTUM: The Shattered Depths plunge endlessly below, yielding Veteran XP "
                "and +5 Mythic Relics as foes grow ever deadlier."
            )
        else:
            final_warn = ""
        prompt = PendingPrompt(
            kind="exit_descend",
            title=f"Unsealed Exit — Depth {level}",
            body=(
                f"The exit guardian lies slain. Beyond the open archway, {down_phrase} toward Depth {next_lvl}.\n\n"
                f"This exit is now marked on your map — descend whenever you are ready, or remain on Depth {level} "
                f"to keep hunting monsters and gathering spoils.{final_warn}"
            ),
            options=[
                PromptOption("d", f"Descend to Depth {next_lvl}"),
                PromptOption("r", f"Remain on Depth {level} to explore"),
            ],
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.EXPLORING)
            if choice != "d":
                return [LogEvent(f"You linger on Depth {level}. The unsealed exit stays marked on your map.", "info")]
            p.dungeon_level = next_lvl
            p.max_depth_reached = max(int(p.max_depth_reached), next_lvl)
            p.in_a_pit = False
            # Load floor with update_fov=False so old Depth-1 coordinates NEVER paint a disconnected blob on Depth 2!
            new_floor = self._load_current_floor(update_fov=False)
            p.x, p.y = new_floor.landmarks["staircase"]
            self._update_fov()
            out_evs: list[LogEvent | AudioEvent | CombatFxEvent] = [
                AudioEvent("sfx", "stairs_descend", loop=False),
                LogEvent(f"You descend to Depth {p.dungeon_level}: {new_floor.name}!", "lore"),
                AudioEvent("music", "dungeon", loop=True),
            ]
            if next_lvl == 20:
                out_evs.append(
                    LogEvent(
                        "Behind you, massive iron doors thunder shut and seal with cold Quantum Wyrdness! There is no turning back from the Wicked Queen.",
                        "warning",
                    )
                )
            elif next_lvl == 25:
                out_evs.append(
                    LogEvent(
                        "Every echo dies across the obsidian vault. The Architect of Silence awaits at the heart of Depth 25.",
                        "lore",
                    )
                )
            elif next_lvl == 26:
                out_evs.append(
                    LogEvent(
                        "You step beyond the broken Sanctum into The Shattered Depths — an endless abyss of ancient horrors and +5 Mythic Relics!",
                        "quantum",
                    )
                )
            return out_evs

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)
        return []

    def _prompt_ascend_staircase(self, level: int) -> None:
        """Offer to climb the floor's straight stone stairway back up to Depth `level - 1` (or Fieldenberg from Depth 21)."""
        assert self.player is not None
        p = self.player
        to_town_from_act2 = (level == 21)
        prev_lvl = max(1, level - 1)
        _, bcfg = self.data.biome_for_floor(level, in_pit=False)
        stairs_title = bcfg.get("stairs_title", "Stone Stairway")
        up_phrase = bcfg.get("stairs_up_phrase", "a torchlit stone stairway climbs upward")
        if to_town_from_act2:
            body = (
                f"Through the silent obsidian archway, {up_phrase} all the way back to the Town of Fieldenberg.\n\n"
                "Return to Fieldenberg (preserving your Sanctum entry at Depth 21), or remain on Depth 21?"
            )
            asc_lbl = "Return to Fieldenberg"
        else:
            body = (
                f"Through the torchlit archway, {up_phrase} back to Depth {prev_lvl}.\n\n"
                f"Ascend back to Depth {prev_lvl}, or remain on Depth {level}?"
            )
            asc_lbl = f"Ascend to Depth {prev_lvl}"
        prompt = PendingPrompt(
            kind="staircase_ascend",
            title=f"{stairs_title} — Depth {level}",
            body=body,
            options=[
                PromptOption("a", asc_lbl),
                PromptOption("r", f"Remain on Depth {level}"),
            ],
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.EXPLORING)
            if choice not in ("a", "y"):
                return [LogEvent(f"You step away from the stairway and remain on Depth {level}.", "info")]
            if to_town_from_act2:
                p.in_town = True
                p.in_a_pit = False
                self.pursuer = None
                p.advance_world_time(12.0)
                self.mode = GameMode.TOWN
                self._place_in_town(self.town.building_by_action("dungeon").exit_tile if self.town.building_by_action("dungeon") else self.town.spawn_tile)
                return [
                    AudioEvent("sfx", "stairs_descend", loop=False),
                    AudioEvent("music", "town", loop=True),
                    LogEvent(f"You climb the obsidian passage back out into Fieldenberg ({p.time_of_day_label().lower()}).", "lore"),
                ] + self._expire_shrine_blessing_on_town_return()
            p.dungeon_level = prev_lvl
            p.in_a_pit = False
            p.advance_world_time(12.0)
            self.pursuer = None
            upper_floor = self._load_current_floor(update_fov=False)
            # Re-emerge directly at the upper floor's unsealed exit stairway!
            p.x, p.y = upper_floor.landmarks.get("exit", upper_floor.landmarks["staircase"])
            self._update_fov()
            return [
                AudioEvent("sfx", "stairs_descend", loop=False),
                LogEvent(f"You ascend the {stairs_title.lower()} back to Depth {prev_lvl}: {upper_floor.name}.", "lore"),
                AudioEvent("music", self._current_ambient_music_track(), loop=True),
            ]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _stat_gut_feeling(self, stat_value: int, *, aspect: str = "mind") -> str:
        """Return clear, plain-spoken grimdark intuition scaled to a hero's stat.

        Replaces raw mechanical spoilers (like 'd20 > 12' or 'INT > 14') with
        grounded instincts that honestly tell the player their odds.
        """
        if aspect == "might":
            if stat_value <= 9:
                pool = (
                    "The stone appears thick and unyielding; to strike it risks grave misfortune.",
                    "This slab is heavy obsidian; breaking it will demand more strength than you possess.",
                    "Attempting to shatter this stonework looks to be a hard and perilous trial.",
                )
            elif stat_value <= 13:
                pool = (
                    "The stone is heavy, yet a solid blow might crack it — though the din could draw trouble.",
                    "You may yet cleave it apart if your strike lands true.",
                    "Cleaving this slab appears possible, though it remains a perilous gamble.",
                )
            elif stat_value <= 16:
                pool = (
                    "Your strength suffices to shatter this stone, though the din shall surely echo.",
                    "With your might, a heavy blow should split this slab wide open.",
                    "The stonework appears thick, yet you feel confident you can break it.",
                )
            else:
                pool = (
                    "With your strength, you could shatter this slab to rubble in a single blow.",
                    "Heavy stone or no, this altar shall not withstand your might.",
                )
        elif aspect == "climb":
            if stat_value <= 9:
                pool = (
                    "The wet stone looks steep and unforgiving — climbing out will be perilous indeed.",
                    "Your grip feels unsteady upon the damp hemp; this ascent looks treacherous.",
                )
            elif stat_value <= 13:
                pool = (
                    "The ascent is rough and slick, yet you judge you have a fair chance of reaching the rim.",
                    "The shaft is steep and damp, yet with steady footing you might pull yourself clear.",
                )
            elif stat_value <= 16:
                pool = (
                    "Your grip is sure — steep as it is, you feel confident you can haul yourself up.",
                    "You weigh the ledges and the rope; a grueling ascent, yet well within your grasp.",
                )
            else:
                pool = (
                    "With your strength and balance, you stand ready to haul yourself straight out of this pit.",
                    "Slick rock or no, you have the muscle and nerve to make this ascent.",
                )
        elif aspect == "luck":
            pool = (
                "The gems sit fast in tight iron settings — prying them loose looks perilous.",
                "The loose jewels beckon, though disturbing this throne could invite calamity.",
                "An ill aura clings to the throne's jewels; prying them loose is a dangerous wager.",
                "The jewels gleam in the dark, yet the hairline cracks around them bespeak a snare.",
            )
        else:  # "mind" — INT / WIS arcane & ward intuition
            if stat_value <= 9:
                pool = (
                    "The markings make little sense to you — tampering with them appears gravely perilous.",
                    "These runes elude your comprehension; a single misstep may loose a ward.",
                    "Instinct bids you leave the markings undisturbed — they appear perilous and arcane.",
                )
            elif stat_value <= 13:
                pool = (
                    "You discern a few of the markings, yet tampering with them remains a gamble.",
                    "The runes are intricate and hazardous, though a steady hand may decipher them.",
                    "You can trace part of the pattern, yet a single slip could end ill.",
                )
            elif stat_value <= 16:
                pool = (
                    "You follow the pattern of the runes — hazardous, yet well within your grasp.",
                    "The markings hold clear meaning to you; you feel confident you can master them.",
                    "You discern how the ward is bound, though caution remains wise.",
                )
            else:
                pool = (
                    "You read the markings effortlessly — these wards hold few surprises for you.",
                    "You see clear through the mechanism; disarming it should prove straightforward.",
                )
        return self.rng.choice(pool)

    def _queue_outcome_prompt(
        self,
        title: str,
        lines: list[str],
        *,
        kind: str = "outcome",
        front: bool = False,
        context: dict[str, Any] | None = None,
        on_dismiss: Callable[[], None] | None = None,
    ) -> None:
        """Queue a clean summary modal so spoils & dungeon outcomes appear in BOTH viewport and Chronicle."""
        body = "\n".join(ln for ln in lines if ln is not None).strip()
        if not body:
            if on_dismiss is not None:
                on_dismiss()
            return

        def _open() -> list[LogEvent | AudioEvent | CombatFxEvent]:
            prompt = PendingPrompt(
                kind=kind,
                title=title,
                body=body,
                options=[PromptOption("enter", "Continue")],
                allow_cancel=True,
                context=dict(context) if context else {},
            )

            def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                self._clear_prompt()
                if on_dismiss is not None:
                    on_dismiss()
                return []

            self._set_prompt(prompt, _handle)
            return []

        if front:
            self._post_prompt_queue.appendleft(_open)
        else:
            self._post_prompt_queue.append(_open)

    def _describe_found_items(
        self, items: list[Item]
    ) -> tuple[list[LogEvent], list[str], list[Item]]:
        """Apply auto-looted items, returning (chronicle_logs, clean_modal_bullets, equip_prompt_items)."""
        assert self.player is not None
        p = self.player
        logs: list[LogEvent] = []
        summaries: list[str] = []
        equip_items: list[Item] = []

        belt_labels = {
            "Healing": "Potion of Healing",
            "Potions of Strength": "Potion of Strength",
            "Antidotes": "Antivenom",
            "Elixirs": "Clarifying Elixir",
            "Town Portal Implements": "Scroll of Wyrd Reprieve",
        }

        overflow_items: list[Item] = []
        for it in items:
            # Capture pre-apply state so ring fusion / merge bullets read naturally
            had_reg = p.ring_of_reg.name != "No Ring of Regeneration"
            prev_reg = p.ring_of_reg.regenerate
            had_prot = p.ring_of_prot.name != "No Ring of Protection"
            prev_prot = p.ring_of_prot.protect

            ov_before = len(overflow_items)
            needs_prompt, auto_logs = apply_found_item_auto(p, it, overflow=overflow_items)
            logs.extend(auto_logs)
            overflowed_this = len(overflow_items) > ov_before

            if needs_prompt:
                equip_items.append(it)
                summaries.append(it.summary())
            elif overflowed_this:
                summaries.append(f"{it.summary()} — pack full (dropped on floor)")
            elif it.item_type in belt_labels:
                summaries.append(belt_labels[it.item_type])
            elif it.item_type == "Rings of Regeneration":
                if not had_reg:
                    summaries.append(f"Ring of Regeneration — fuses to your finger (+{p.ring_of_reg.regenerate} HP/turn)")
                elif p.ring_of_reg.regenerate > prev_reg:
                    summaries.append(f"Ring of Regeneration — merges into yours (now +{p.ring_of_reg.regenerate} HP/turn)")
                else:
                    summaries.append("Ring of Regeneration — fused ring already at peak resonance")
            elif it.item_type == "Rings of Protection":
                if not had_prot:
                    summaries.append(f"Ring of Protection — fuses to your finger (+{p.ring_of_prot.protect} Protection)")
                elif p.ring_of_prot.protect > prev_prot:
                    summaries.append(f"Ring of Protection — merges into yours (now +{p.ring_of_prot.protect} Protection)")
                else:
                    summaries.append("Ring of Protection — fused ring already at peak resonance")
            else:
                # Weapon/cloak auto-enhancement or stowed gear
                raw_txt = auto_logs[0].text if auto_logs else ""
                if "Damage Bonus" in raw_txt:
                    summaries.append(f"{it.name} — salvaged (+1 Damage Bonus to your equipped weapon)")
                elif "To-Hit Bonus" in raw_txt:
                    summaries.append(f"{it.name} — salvaged (+1 To-Hit Bonus to your equipped weapon)")
                elif "Stealth" in raw_txt:
                    summaries.append(f"{it.name} — woven into your cloak (+1 Stealth)")
                else:
                    summaries.append(f"{it.summary()} — stowed in pack")
        if overflow_items:
            logs.extend(self.drop_items_to_floor_satchel(overflow_items, open_tray=False))
        return self._coalesce_loot_logs(logs), summaries, equip_items

    @staticmethod
    def _coalesce_loot_logs(logs: list[LogEvent]) -> list[LogEvent]:
        """Collapse identical Chronicle loot lines like 'Found a Potion of Healing!' × 2 -> 'Found 2 Potions of Healing!'."""
        singular_to_plural = {
            "Found a Potion of Healing!": "Potions of Healing",
            "Found a Potion of Strength!": "Potions of Strength",
            "Found an Antivenom!": "Antivenom",
            "Found Antivenom!": "Antivenom",
            "Found a Clarifying Elixir!": "Clarifying Elixirs",
            "Found an Clarifying Elixir!": "Clarifying Elixirs",
            "Found a Scroll of Wyrd Reprieve!": "Scrolls of Wyrd Reprieve",
        }
        counts = Counter((lg.text, lg.category) for lg in logs)
        seen: set[tuple[str, str]] = set()
        out: list[LogEvent] = []
        for lg in logs:
            key = (lg.text, lg.category)
            if lg.text in singular_to_plural:
                if key in seen:
                    continue
                seen.add(key)
                n = counts[key]
                if n > 1:
                    out.append(LogEvent(f"Found {n} {singular_to_plural[lg.text]}!", lg.category))
                else:
                    out.append(lg)
            else:
                out.append(lg)
        return out

    @staticmethod
    def _coalesce_loot_bullets(bullets: list[str]) -> list[str]:
        """Group duplicate loot lines cleanly ('2 Potions of Healing', '2 Scrolls of Wyrd Reprieve', '2 × Buckler...')."""
        plural_map = {
            "Potion of Healing": "Potions of Healing",
            "Potion of Strength": "Potions of Strength",
            "Antivenom": "Antivenom",
            "Clarifying Elixir": "Clarifying Elixirs",
            "Scroll of Wyrd Reprieve": "Scrolls of Wyrd Reprieve",
        }
        counts = Counter(bullets)
        seen: set[str] = set()
        out: list[str] = []
        for b in bullets:
            if b in seen:
                continue
            seen.add(b)
            n = counts[b]
            if n == 1:
                out.append(b)
            elif b in plural_map:
                out.append(f"{n} {plural_map[b]}")
            else:
                out.append(f"{n} × {b}")
        return out

    @staticmethod
    def _classify_loot_glow(gold: int, drops: list[Item]) -> str:
        """Classify container interior glow telegraph: purple (Quantum/Wyrd/Ring) > green (+1/+2/+3) > gold > dark."""
        for it in drops:
            id_low = (it.id or "").lower()
            name_low = (it.name or "").lower()
            if (
                "quantum" in id_low
                or "quantum" in name_low
                or "wyrd" in name_low
                or "weird" in id_low
                or it.item_type in ("Rings of Regeneration", "Rings of Protection")
            ):
                return "purple"
        for it in drops:
            if " +" in (it.name or ""):
                return "green"
        if gold > 0:
            return "gold"
        return "dark"

    def _open_treasure_chest(
        self,
        *,
        quantum: bool,
        header_note: str = "",
        hoard_chest: bool = False,
        chest_tile: tuple[int, int] | None = None,
        on_dismiss: Callable[[], None] | None = None,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Roll gold, supplies, and equipment for an opened chest and trigger its animated 4-tier glow FX."""
        assert self.player is not None
        p = self.player
        in_pit = bool(self.floor is not None and self.floor.is_pit)
        fx_tile = chest_tile if chest_tile is not None else (p.x, p.y)
        gold = self.rng.d20() * p.dungeon_level + 1
        if in_pit:
            gold = max(gold + 15, int(round(gold * 1.75)))
        dc = int(self.data.rules["loot"]["chest_loot_dc"])
        if in_pit:
            dc = max(8, dc - 2)
        bonus = int(self.data.rules["loot"]["quantum_chest_level_bonus"]) if quantum else 0
        if in_pit:
            bonus += 1
        drops = roll_loot_drops(self.data, p, self.rng, loot_dc=dc, level_bonus=bonus)
        glow_tier = self._classify_loot_glow(gold, drops)
        self.pending_chest_open_fx = {
            "kind": "chest",
            "sfx": "chest_open",
            "tile": fx_tile,
            "quantum": bool(quantum),
            "floor_key": (self.floor.floor_key if self.floor is not None else ""),
            "has_gold": bool(gold > 0),
            "glow_tier": glow_tier,
        }
        p.gold += gold
        label = ("Pit Quantum Hoard" if in_pit else "Quantum Treasure Chest") if quantum else ("Pit Treasure Chest" if in_pit else "Treasure Chest")
        claim_line = f"You open the {label} and claim {gold} GP!"
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            AudioEvent("sfx", "chest_open", loop=False),
            AudioEvent("sfx", "gold_coins", loop=False),
            LogEvent(claim_line, "loot"),
        ]

        modal_lines: list[str] = []
        if header_note:
            modal_lines.append(header_note)
            modal_lines.append("")
        modal_lines.append(claim_line)

        chest_ctx = {"hoard_chest": True} if hoard_chest else None
        if not drops:
            empty_line = "Besides the gold are nought but cobwebs and dust..."
            events.append(LogEvent(empty_line, "info"))
            modal_lines.append("")
            modal_lines.append(empty_line)
            self._queue_outcome_prompt(
                f"{label} Opened!",
                modal_lines,
                kind="chest_outcome",
                context=chest_ctx,
                on_dismiss=on_dismiss,
            )
        else:
            item_logs, item_summaries, equip_items = self._describe_found_items(drops)
            events.extend(item_logs)
            modal_lines.append("")
            modal_lines.append("Inside the chest you uncover:")
            for sl in self._coalesce_loot_bullets(item_summaries):
                modal_lines.append(f"  - {sl}")
            # Queue the Chest Opened modal BEFORE any equip-comparison prompts so spoils show first!
            self._queue_outcome_prompt(
                f"{label} Opened!",
                modal_lines,
                kind="chest_outcome",
                context=chest_ctx,
                on_dismiss=on_dismiss,
            )
            for eq_it in equip_items:
                self._post_prompt_queue.append(lambda item=eq_it: self._open_equip_prompt(item))
        return events

    def _prompt_regular_chest(self, tag: str, level: int, *, is_pit: bool = False) -> None:
        """OSR regular treasure chest prompt: Open (automatic dice check to spot/avoid traps) or Ignore."""
        assert self.player is not None
        p = self.player
        lcfg = self.data.rules["loot"]
        trap_chance = float(lcfg.get("regular_chest_trap_chance", 0.40))
        disarm_dc = int(lcfg.get("regular_chest_disarm_dc", 12))

        # Deterministic per-chest trap state so walking away & returning stays consistent
        trap_rng = DiceRoller(seed=p.world_seed * 97 + level * 19 + (7 if is_pit else 0))
        is_trapped = (trap_rng.randint(1, 100) <= int(round(trap_chance * 100)))
        trap_kind = trap_rng.choice(("blade", "dart", "powder", "poison_needle"))

        # Stat-reactive gut feeling based on hero's DEX & INT (zero mechanical DC spoilers!)
        skill_stat = (p.dexterity + p.intelligence) // 2
        gut = self._stat_gut_feeling(skill_stat, aspect="mind")
        prompt = PendingPrompt(
            kind="treasure_chest",
            title="Ironbound Treasure Chest",
            body=(
                "A heavy, iron-banded chest sits waiting in the gloom. Deep tool marks around "
                "the rusted hasp suggest its former owner did not leave its contents unguarded.\n\n"
                f"{gut}"
            ),
            options=[
                PromptOption("o", "Open the chest"),
                PromptOption("i", "Ignore"),
            ],
            allow_cancel=True,
        )

        def _spring_trap() -> tuple[list[LogEvent | AudioEvent | CombatFxEvent], str]:
            evs: list[LogEvent | AudioEvent | CombatFxEvent] = [AudioEvent("sfx", "chest_trap", loop=False)]
            if trap_kind == "poison_needle":
                dmg = max(1, self.rng.randint(1, 4) * max(1, level))
                p.hit_points -= dmg
                if p.apply_poison(max(1, level), self.rng.randint(2, 4)):
                    evs.append(AudioEvent("sfx", "status_poison", loop=False))
                    note = f"A concealed poisoned needle springs from the lock for {dmg} damage — venom seeps into your hand!"
                else:
                    evs.append(AudioEvent("sfx", "spell_cast", loop=False))
                    note = f"A concealed poisoned needle springs from the lock for {dmg} damage — MASQUE OF THE RED DEATH! Your crimson rose drinks the venom whole and scatters to ash!"
                evs.append(LogEvent(note, "damage"))
                evs.append(CombatFxEvent("damage", "player", dmg, (110, 210, 80), f"TRAP -{dmg}"))
            elif trap_kind == "powder":
                dmg = max(2, self.rng.roll(max(1, level), 6) + level)
                p.hit_points -= dmg
                evs.append(AudioEvent("sfx", "powder_blast", loop=False))
                note = f"BOOM! A black-powder charge detonates inside the chest clasp for {dmg} scorching damage!"
                evs.append(LogEvent(note, "damage"))
                evs.append(
                    CombatFxEvent(
                        "damage",
                        "player",
                        dmg,
                        (255, 146, 52),
                        f"BLAST -{dmg}",
                        source="trap",
                        effect_id="powder_blast",
                    )
                )
            elif trap_kind == "dart":
                dmg = max(2, self.rng.roll(max(1, level), 6))
                p.hit_points -= dmg
                note = f"A spring-loaded iron dart snaps from the keyhole, piercing you for {dmg} damage!"
                evs.append(LogEvent(note, "damage"))
                evs.append(CombatFxEvent("damage", "player", dmg, (225, 65, 65), f"TRAP -{dmg}"))
            else:
                dmg = max(2, self.rng.roll(max(1, level), 6) + 1)
                p.hit_points -= dmg
                note = f"A rusted scythe blade whips out from beneath the lid, slashing you for {dmg} damage!"
                evs.append(LogEvent(note, "damage"))
                evs.append(CombatFxEvent("damage", "player", dmg, (225, 65, 65), f"TRAP -{dmg}"))
            return evs, note

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.EXPLORING)
            if choice not in ("o", "e"):
                return [LogEvent("You quietly walk away from the chest.", "info")]

            p.discovered_interactives.append(tag)
            if not is_trapped:
                return self._open_treasure_chest(quantum=False)

            # Automatic OSR dice check to notice & disarm/avoid the hidden trap as you open the lid!
            pick_bonus = 0
            if p.lockpicks > 0:
                p.lockpicks -= 1
                pick_bonus = 4
            roll = self.rng.d20() + max(p.dexterity_modifier, p.intelligence_modifier) + pick_bonus
            if roll >= disarm_dc:
                trap_names = {
                    "poison_needle": "poisoned needle trap",
                    "powder": "black-powder flash charge",
                    "dart": "spring-loaded iron dart",
                    "blade": "concealed scythe blade",
                }
                if pick_bonus > 0:
                    avoid_note = (
                        f"Using a Thieves' Lockpick (+4), you deftly disarm a {trap_names[trap_kind]} before lifting the lid! "
                        f"({p.lockpicks} remaining)"
                    )
                else:
                    avoid_note = f"Your sharp eyes spot and disarm a {trap_names[trap_kind]} before lifting the lid!"
                return [LogEvent(avoid_note, "loot")] + self._open_treasure_chest(quantum=False, header_note=avoid_note)

            # Failed check -> trap springs!
            trap_evs, trap_note = _spring_trap()
            if pick_bonus > 0:
                trap_evs.insert(0, LogEvent(f"Your Thieves' Lockpick snaps inside the latch ({p.lockpicks} remaining).", "warning"))
            if p.hit_points <= 0:
                trap_evs.extend(self._begin_death_saves())
                return trap_evs
            return trap_evs + self._open_treasure_chest(quantum=False, header_note=trap_note)

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _prompt_quantum_chest(self, tag: str, *, blast_note: str | None = None) -> None:
        """Present the Quantum Treasure Chest encounter (ward disarm or leave; retries seamlessly after non-ambushed blasts)."""
        assert self.player is not None
        p = self.player
        gut = self._stat_gut_feeling(p.wisdom, aspect="mind")
        if blast_note:
            body_text = (
                f"{blast_note}\n\n"
                "The ironbound chest still hums before you, its lock flickering between realities "
                f"under unstable Quantum sigils.\n\n{gut}"
            )
            options = [
                PromptOption("u", "Try unbinding the Quantum seals again"),
                PromptOption("i", "Step back and leave it"),
            ]
        else:
            body_text = (
                "A heavy ironbound chest hums before you, its lock flickering between realities "
                "under unstable Quantum sigils. The air crackles with perilous energy — a misstep "
                f"could unleash a violent discharge.\n\n{gut}"
            )
            options = [
                PromptOption("u", "Unbind the Quantum seals"),
                PromptOption("i", "Ignore"),
            ]
        prompt = PendingPrompt(
            kind="quantum_chest",
            title="Quantum Treasure Chest",
            body=body_text,
            options=options,
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.EXPLORING)
            if choice != "u":
                return [LogEvent("You quietly walk away, leaving the humming chest undisturbed.", "info")]
            dc = int(self.data.rules["loot"]["quantum_chest_unlock_dc"])
            total = self.rng.d20() + p.wisdom_modifier
            if total >= dc:
                p.discovered_interactives.append(tag)
                return self._open_treasure_chest(quantum=True)
            dmg = self.rng.roll(p.level, p.hit_dice)
            p.hit_points -= dmg
            det_line = f"The unstable Quantum seals flare violet and detonate for {dmg} damage!"
            evs: list[LogEvent | AudioEvent | CombatFxEvent] = [
                AudioEvent("sfx", "quantum_zap", loop=False),
                LogEvent(det_line, "damage"),
                CombatFxEvent("damage", "player", dmg, (180, 90, 255), f"-{dmg}"),
            ]
            if p.hit_points <= 0:
                evs.extend(self._begin_death_saves())
            elif self.floor is not None:
                det_die = int(self.data.rules["osr_encounters"].get("quantum_detonation_noise_die", 4))
                evs.extend(self._check_osr_wandering_monster(self.floor, noise=True, die_override=det_die))
                note_txt = f"{det_line}\nRemaining Health: {p.hit_points} / {p.maximum_hit_points} HP"
                if self.mode == GameMode.EXPLORING and self.active_monster is None and self.current_prompt is None:
                    self._prompt_quantum_chest(tag, blast_note=note_txt)
                elif self.mode == GameMode.PROMPT and self.active_monster is None:
                    # Friendly/quick-move wandering reaction opened a prompt — seamlessly re-open the chest right after!
                    chest_pos = (p.x, p.y)
                    chest_fkey = self.floor.floor_key

                    def _reopen_after_reaction() -> list[LogEvent | AudioEvent | CombatFxEvent]:
                        if (
                            self.player is not None
                            and self.floor is not None
                            and self.floor.floor_key == chest_fkey
                            and (self.player.x, self.player.y) == chest_pos
                            and tag not in self.player.discovered_interactives
                            and self.mode == GameMode.EXPLORING
                        ):
                            self._prompt_quantum_chest(tag, blast_note=note_txt)
                        return []

                    self._post_prompt_queue.append(_reopen_after_reaction)
                elif self.mode == GameMode.COMBAT:
                    # Wandering monster ambushed you right on the chest — remember to re-open once you survive the fight!
                    self._pending_quantum_chest_reprompt = (self.floor.floor_key, (p.x, p.y), tag)
            return evs

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _prompt_altar(self, tag: str) -> None:
        """Present the Bloodstained Altar choices (examine runes, offer gold, smash into rubble, or depart)."""
        assert self.player is not None
        p = self.player
        gut_ward = self._stat_gut_feeling(p.intelligence, aspect="mind")
        gut_smash = self._stat_gut_feeling(p.strength, aspect="might")
        prompt = PendingPrompt(
            kind="altar",
            title="Blood-Stained Altar",
            body=(
                "An ancient obsidian altar glistens with offerings of gold and ominous runes.\n\n"
                f"{gut_ward}\n{gut_smash}"
            ),
            options=[
                PromptOption("r", "Remove the gold offerings"),
                PromptOption("d", "Demolish the unholy altar"),
                PromptOption("v", "Vandalize the carved sigils"),
                PromptOption("i", "Ignore"),
            ],
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.EXPLORING)
            if choice == "r":
                if self.rng.d20() + p.intelligence_modifier > 14:
                    gp = self.rng.randint(7, 10) * p.dungeon_level * p.acumen
                    p.gold += gp
                    msg = f"You deftly lift {gp} GP from the altar without waking its ward!"
                    self._queue_outcome_prompt("Altar Offerings Claimed", [msg], kind="outcome")
                    return [AudioEvent("sfx", "gold_coins", loop=False), LogEvent(msg, "loot")]
                return [LogEvent("The altar shrieks—an Undead Prophet rises to punish your greed!", "warning")] + self._start_encounter("prophet")
            if choice == "d":
                if self.rng.d20() + p.strength_modifier > 15:
                    p.discovered_interactives.append(tag)
                    xp = p.level * 600
                    prev_lvl = p.level
                    aug, logs = apply_xp_and_level_up(self.data, p, xp, 0, self.rng)
                    smash_msg = "You smash the unholy altar to rubble!"
                    evs: list[LogEvent | AudioEvent | CombatFxEvent] = [
                        AudioEvent("sfx", "spell_stone", loop=False),
                        LogEvent(smash_msg, "quantum"),
                    ] + logs
                    if p.level > prev_lvl:
                        evs.append(AudioEvent("sfx", "victory_stinger", loop=False))
                    stat_evs = self._adjust_random_ability(1)
                    evs.extend(stat_evs)
                    modal_lines = [smash_msg, ""] + [lg.text for lg in logs] + [e.text for e in stat_evs if isinstance(e, LogEvent)]
                    self._queue_outcome_prompt("Unholy Altar Shattered!", modal_lines, kind="outcome")
                    if aug > 0:
                        self._queue_augmentation(aug)
                    return evs
                return [LogEvent("Your blow wakes the dead—an Undead Prophet materializes!", "warning")] + self._start_encounter("prophet")
            if choice == "v":
                roll = self.rng.randint(1, 9)
                if roll <= 4:
                    return [LogEvent("Dark power answers your mockery—an Undead Prophet appears!", "warning")] + self._start_encounter("prophet")
                if roll == 5:
                    evs = self._adjust_random_ability(1)
                elif roll == 6:
                    evs = self._adjust_random_ability(-1)
                elif roll == 7:
                    evs = self._adjust_lowest_ability(1)
                elif roll == 8:
                    evs = self._lose_random_item()
                else:
                    evs = self._apply_heal_event()
                self._queue_outcome_prompt(
                    "The Altar Answers",
                    [e.text for e in evs if isinstance(e, LogEvent)],
                    kind="outcome",
                )
                return evs
            return [LogEvent("You quietly walk away from the altar.", "info")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _prompt_throne(self, level: int) -> None:
        """Present the Jeweled Throne encounter (sit for a random boon/curse, pry loose gems, or leave)."""
        assert self.player is not None
        p = self.player
        pried_tag = f"level {level} throne gems"
        can_pry = pried_tag not in p.discovered_interactives
        # Combine WIS & INT intuition without ever spoiling dice math or stat thresholds
        rune_stat = (p.wisdom + p.intelligence) // 2
        gut_runes = self._stat_gut_feeling(rune_stat, aspect="mind")
        body_parts = [
            "A towering throne encrusted with ancient gems and carved with forgotten runes dominates the chamber.",
            "",
            gut_runes,
        ]
        if can_pry:
            body_parts.append(self._stat_gut_feeling(p.dexterity, aspect="luck"))
        prompt = PendingPrompt(
            kind="throne",
            title="Ancient Stone Throne",
            body="\n".join(body_parts),
            options=[
                PromptOption("p", "Pry Gems", enabled=can_pry),
                PromptOption("r", "Read the carved runes"),
                PromptOption("s", "Sit upon the ancient throne"),
                PromptOption("i", "Ignore"),
            ],
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.EXPLORING)
            if choice == "p" and can_pry:
                pry_roll = self.rng.d20()
                pry_ok = (pry_roll == 20) or (pry_roll != 1 and (pry_roll + p.dexterity_modifier) >= 10)
                if pry_ok:
                    p.discovered_interactives.append(pried_tag)
                    gp = self.rng.randint(7, 15) * p.dungeon_level * p.acumen
                    p.gold += gp
                    msg = f"You pry loose precious gems worth {gp} GP!"
                    self._queue_outcome_prompt("Throne Gems Claimed", [msg], kind="outcome")
                    return [AudioEvent("sfx", "gold_coins", loop=False), LogEvent(msg, "loot")]
                return [LogEvent("A spectral sovereign rises to defend its throne!", "warning")] + self._start_encounter("king")
            if choice == "r":
                if self.rng.d20() + p.wisdom_modifier <= 15:
                    return [LogEvent("You misread the royal ward—a spectral King awakens!", "warning")] + self._start_encounter("king")
                if self.rng.d20() + p.intelligence_modifier <= 8:
                    return [LogEvent("The translation falters—a spectral King rises in fury!", "warning")] + self._start_encounter("king")
                xp = p.level * 700
                prev_lvl = p.level
                aug, logs = apply_xp_and_level_up(self.data, p, xp, 0, self.rng)
                proverb_msg = "You decipher the ancient royal proverb—insight and hidden treasure reward you!"
                evs: list[LogEvent | AudioEvent | CombatFxEvent] = [LogEvent(proverb_msg, "lore")] + logs
                if p.level > prev_lvl:
                    evs.insert(0, AudioEvent("sfx", "victory_stinger", loop=False))
                stat_evs = self._adjust_random_ability(1)
                evs.extend(stat_evs)
                drops = roll_loot_drops(self.data, p, self.rng, loot_dc=int(self.data.rules["loot"]["regular_loot_dc"]))
                item_logs, item_summaries, equip_items = self._describe_found_items(drops)
                evs.extend(item_logs)
                modal_lines = [proverb_msg, ""] + [lg.text for lg in logs] + [e.text for e in stat_evs if isinstance(e, LogEvent)]
                if item_summaries:
                    modal_lines.append("")
                    modal_lines.append("Hidden beneath the dais you uncover:")
                    for sl in self._coalesce_loot_bullets(item_summaries):
                        modal_lines.append(f"  - {sl}")
                self._queue_outcome_prompt("Ancient Runes Deciphered!", modal_lines, kind="outcome")
                if aug > 0:
                    self._queue_augmentation(aug)
                for eq_it in equip_items:
                    self._post_prompt_queue.append(lambda item=eq_it: self._open_equip_prompt(item))
                return evs
            if choice == "s":
                roll = self.rng.randint(1, 14)
                if roll <= 4:
                    return [LogEvent("The dead monarch rejects your claim!", "warning")] + self._start_encounter("king")
                if roll <= 7:
                    evs = [LogEvent("Cold stone greets you. Nothing happens.", "info")]
                elif roll == 8:
                    evs = self._adjust_random_ability(1)
                elif roll == 9:
                    evs = self._adjust_random_ability(-1)
                elif roll == 10:
                    evs = self._adjust_lowest_ability(1)
                elif roll == 11:
                    evs = self._adjust_lowest_ability(-1)
                elif roll == 12 and self.floor is not None:
                    landing = self.floor.landmarks.get("teleporter_landing", self.floor.landmarks["staircase"])
                    p.x, p.y = landing
                    self._update_fov()
                    evs = [LogEvent("The throne flashes and teleports you elsewhere on this floor!", "quantum")]
                elif roll == 13:
                    evs = self._lose_random_item()
                else:
                    evs = self._apply_heal_event()
                self._queue_outcome_prompt(
                    "The Throne's Judgment",
                    [e.text for e in evs if isinstance(e, LogEvent)],
                    kind="outcome",
                )
                return evs
            return [LogEvent("You quietly walk away from the ancient throne.", "info")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _prompt_fountain(self, tag: str | None = None) -> None:
        """Present the Dungeon Fountain encounter with OSR finite-drink depletion (eventually drying up)."""
        assert self.player is not None
        p = self.player
        if tag is None:
            if self.floor is not None:
                pit_pfx = "pit " if self.floor.is_pit else ""
                tag = f"level {self.floor.level} {pit_pfx}fountain"
            else:
                tag = f"level {p.dungeon_level} fountain"
        # Deterministic eerie water hue per fountain so returning to the same basin stays consistent across saves
        color_idx = (int(p.world_seed) + sum((i + 1) * ord(ch) for i, ch in enumerate(tag))) % len(FOUNTAIN_COLORS)
        color = FOUNTAIN_COLORS[color_idx]
        drinks = int(p.fountain_drinks.get(tag, 0))
        if drinks <= 0:
            body = f"A cracked stone basin brims with {color} water, fed by a steady subterranean trickle. Dare you drink?"
        elif drinks == 1:
            body = f"The {color} water sits noticeably lower in the cracked basin, its trickle faltering. Dare you drink again?"
        elif drinks == 2:
            body = f"Only a shallow pool of {color} water remains; the stone pipe coughs and sputters. Dare you tempt fate once more?"
        else:
            body = f"Barely a cupped handful of {color} dregs clings to the bottom of the cracked basin. Dare you drink the last?"

        prompt = PendingPrompt(
            kind="fountain",
            title="Eerie Dungeon Fountain",
            body=body,
            options=[
                PromptOption("d", "Drink from the fountain"),
                PromptOption("i", "Ignore"),
            ],
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.EXPLORING)
            if choice not in ("d", "y"):
                return [LogEvent("You quietly walk away from the strange water.", "info")]
            roll = self.rng.randint(1, 10)
            if roll <= 2:
                evs: list[LogEvent | AudioEvent | CombatFxEvent] = [
                    AudioEvent("sfx", "potion_drink", loop=False),
                    LogEvent("The water tastes stale and metallic. Nothing happens.", "info"),
                ]
            elif roll == 3:
                p.quantum_units = p.maximum_quantum_units
                evs = [
                    AudioEvent("sfx", "spell_heal", loop=False),
                    LogEvent("Wyrd luminescence courses through you — your Quantum Units are completely RESTORED!", "quantum"),
                ]
            elif roll == 4:
                if p.apply_poison(max(1, p.dungeon_level), self.rng.randint(1, 5)):
                    evs = [
                        AudioEvent("sfx", "status_poison", loop=False),
                        LogEvent(
                            "Vile toxin sears your throat — you are POISONED!",
                            "status",
                        ),
                    ]
                else:
                    evs = [
                        AudioEvent("sfx", "spell_cast", loop=False),
                        LogEvent(
                            "MASQUE OF THE RED DEATH! Your crimson rose drinks the fountain's venom whole—its petals blacken and scatter to ash, leaving you unscathed!",
                            "lore",
                        ),
                    ]
            elif roll == 5:
                evs = [AudioEvent("sfx", "spell_heal", loop=False)] + self._apply_heal_event()
            elif roll == 6:
                evs = [AudioEvent("sfx", "potion_drink", loop=False)] + self._lose_random_item()
            elif roll == 7:
                evs = [AudioEvent("sfx", "spell_buff", loop=False)] + self._adjust_random_ability(1)
            elif roll == 8:
                evs = [AudioEvent("sfx", "status_necrotic", loop=False)] + self._adjust_random_ability(-1)
            elif roll == 9:
                evs = [AudioEvent("sfx", "spell_buff", loop=False)] + self._adjust_lowest_ability(1)
            else:
                evs = [AudioEvent("sfx", "status_necrotic", loop=False)] + self._adjust_lowest_ability(-1)

            # Classic OSR escalating depletion roll (1-in-6, 2-in-6, 3-in-6, 4-in-6, dry by 5th drink)
            # plus dungeon-turn clock pressure for lingering at the spring.
            new_drinks = int(p.fountain_drinks.get(tag, 0)) + 1
            p.fountain_drinks[tag] = new_drinks
            p.steps_since_wandering_check += 2
            deplete_roll = self.rng.randint(1, 6)
            if new_drinks >= 5 or deplete_roll <= new_drinks:
                if tag not in p.discovered_interactives:
                    p.discovered_interactives.append(tag)
                evs.append(
                    LogEvent(
                        "With a hollow, rattling gasp from the stonework below, the subterranean spring fails—the basin drains dry.",
                        "warning",
                    )
                )
            elif new_drinks == 1:
                evs.append(LogEvent("The water level drops noticeably inside the cracked basin.", "info"))
            else:
                evs.append(LogEvent("The stone pipe coughs and slows—only shallow dregs remain.", "info"))

            self._queue_outcome_prompt(
                "Waters of the Fountain",
                [e.text for e in evs if isinstance(e, LogEvent)],
                kind="outcome",
            )
            return evs

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    # -----------------------------------------------------------------------
    # Hidden Ambush / Waypoint Teleporter (±1 Level Shift & 2-Phase Warp FX)
    # -----------------------------------------------------------------------

    def _safe_floor_landing(self, floor: DungeonFloor, *, avoid: tuple[int, int] | None = None) -> tuple[int, int]:
        """Choose a guardian-free walkable landing tile for teleporter arrivals."""
        for lkey in ("teleporter_landing", "staircase"):
            cand = floor.landmarks.get(lkey)
            if cand is not None and cand != avoid and cand not in floor.guardians and floor.is_walkable(cand[0], cand[1]):
                return cand
        for rm in floor.rooms:
            c = rm.center
            if c != avoid and c not in floor.guardians and floor.is_walkable(c[0], c[1]):
                return c
        return floor.landmarks["staircase"]

    def _execute_teleporter_warp(
        self,
        from_pos: tuple[int, int],
        *,
        allow_level_shift: bool = True,
        source_label: str = "Quantum Teleporter",
        revealed_now: bool = False,
        forced_level_delta: int | None = None,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Execute a Quantum Teleporter warp (same floor or ±1 dungeon depth) with 2-phase VFX & unmissable event card."""
        assert self.player is not None and self.floor is not None
        p = self.player
        old_floor = self.floor
        from_level = old_floor.level
        from_floor_key = old_floor.floor_key

        # Determine floor delta: ~14% deeper (+1, up to Depth 19), ~10% upward (-1, down to Depth 1), ~76% same floor
        # Never bypasses or escapes the locked Depth 20 Queen Jannbrielle sanctum.
        level_delta = 0
        if forced_level_delta is not None:
            cand_lvl = from_level + forced_level_delta
            if 1 <= cand_lvl <= 19 and from_level < 20:
                level_delta = forced_level_delta
        elif allow_level_shift and not old_floor.is_pit and from_level < 20:
            shift_roll = self.rng.randint(1, 100)
            if shift_roll <= 14 and from_level < 19:
                level_delta = 1
            elif shift_roll <= 24 and from_level > 1:
                level_delta = -1

        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            AudioEvent("sfx", "teleporter_trap", loop=False),
        ]

        if level_delta != 0:
            p.dungeon_level = from_level + level_delta
            p.in_a_pit = False
            new_floor = self._load_current_floor(update_fov=False)
            landing = self._safe_floor_landing(new_floor)
            p.x, p.y = landing
            self._update_fov()
            events.append(AudioEvent("music", "pit" if p.in_a_pit else "dungeon", loop=True))
        else:
            new_floor = old_floor
            landing = self._safe_floor_landing(new_floor, avoid=from_pos)
            p.x, p.y = landing
            self._update_fov()

        self.pending_teleporter_fx = {
            "from_pos": from_pos,
            "to_pos": (p.x, p.y),
            "from_level": from_level,
            "to_level": new_floor.level,
            "level_delta": level_delta,
            "from_floor_key": from_floor_key,
            "to_floor_key": new_floor.floor_key,
            "source_label": source_label,
        }

        loc_summary = self._describe_floor_tile(new_floor, p.x, p.y)
        self.current_location_note = loc_summary

        if level_delta > 0:
            title = f"{source_label.upper()} — DRAGGED TO DEPTH {new_floor.level}!"
            lead = (
                f"SPACE RIPS OPEN BENEATH YOUR BOOTS! Blinding violet Quantum Wyrdness wrenches you "
                f"DOWNWARD from Depth {from_level} into DEPTH {new_floor.level}: {new_floor.name}!"
            )
            banner_line = f"SHIFTED DEEPER: Depth {from_level} -> Depth {new_floor.level} ({new_floor.name})"
            log_cat = "warning"
        elif level_delta < 0:
            title = f"{source_label.upper()} — FLUNG UPWARD TO DEPTH {new_floor.level}!"
            lead = (
                f"SPACE RIPS OPEN BENEATH YOUR BOOTS! Searing cyan-violet Quantum Wyrdness hurls you "
                f"UPWARD from Depth {from_level} back to DEPTH {new_floor.level}: {new_floor.name}!"
            )
            banner_line = f"SHIFTED UPWARD: Depth {from_level} -> Depth {new_floor.level} ({new_floor.name})"
            log_cat = "quantum"
        else:
            title = f"{source_label.upper()} — SPATIAL DISPLACEMENT!"
            opener = (
                "Hidden runes flare violently beneath your boots! "
                if revealed_now
                else "The Quantum sigils flare in a blinding vortex! "
            )
            lead = f"{opener}Space folds inward and hurls you into a distant chamber on Depth {new_floor.level}."
            banner_line = f"DISPLACED ACROSS DEPTH {new_floor.level}: {new_floor.name}"
            log_cat = "quantum"

        waypoint_note = (
            "\n\nThe teleporter sigil behind you is now permanently revealed — you may use it as a waypoint or walk past it."
            if revealed_now and level_delta == 0
            else (
                f"\n\nThe teleporter back on Depth {from_level} is now permanently revealed on your map."
                if revealed_now
                else ""
            )
        )

        events.append(LogEvent(f"[{banner_line}] {lead}", log_cat))
        tp_body = f"{banner_line}\n\n{lead}{waypoint_note}\n\n{loc_summary}"
        tp_prompt = PendingPrompt(
            kind="teleporter_warp",
            title=title,
            body=tp_body,
            options=[PromptOption("enter", "Continue")],
            allow_cancel=True,
            context={
                "teleporter_event": True,
                "level_delta": level_delta,
                "danger": (level_delta > 0),
            },
        )
        self._set_prompt(
            tp_prompt,
            lambda _c: (self._clear_prompt(GameMode.EXPLORING) or []),
            return_mode=GameMode.EXPLORING,
        )
        return events

    def _prompt_teleporter_waypoint(self) -> None:
        """Let the player choose whether to activate a revealed Teleporter waypoint or keep exploring."""
        assert self.player is not None and self.floor is not None
        p = self.player
        floor = self.floor
        prompt = PendingPrompt(
            kind="teleporter_waypoint",
            title="Revealed Quantum Teleporter",
            body=(
                f"Pulsing violet sigils hum softly in the carved stone of Depth {floor.level}.\n\n"
                "Now that this teleporter is revealed, you may step deliberately into its rift — "
                "which may fling you across this floor or wrench you up or down one dungeon depth — "
                "or step past it and continue exploring."
            ),
            options=[
                PromptOption("warp", "Step into the Quantum Teleporter"),
                PromptOption("leave", "Step past and continue exploring"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True},
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.EXPLORING)
            if choice == "warp":
                return self._execute_teleporter_warp(
                    (p.x, p.y),
                    allow_level_shift=True,
                    source_label="Quantum Teleporter",
                    revealed_now=False,
                )
            return [LogEvent("You skirt carefully around the pulsing teleporter sigils.", "info")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    # -----------------------------------------------------------------------
    # The Multicolored Cube (Telengard Homage — Study + 34% Boon / 33% Twist / 33% Bane)
    # -----------------------------------------------------------------------

    def _get_cube_resonance(self, floor_key: str) -> str:
        """Return (and cache per floor) this cube's exact 34% Boon / 33% Twist / 33% Bane resonance."""
        existing = self._cube_resonance.get(floor_key)
        if existing is not None:
            return existing
        roll = self.rng.randint(1, 100)
        if roll <= 34:
            res = "boon"
        elif roll <= 67:
            res = "twist"
        else:
            res = "bane"
        self._cube_resonance[floor_key] = res
        return res

    def _prompt_quantum_cube(self, cube_tag: str, *, study_note: str = "") -> None:
        """Present the hovering Multicolored Cube with Study, Reach In, and Step Back clickable buttons."""
        assert self.player is not None and self.floor is not None
        floor = self.floor
        fkey = floor.floor_key
        resonance = self._get_cube_resonance(fkey)
        studied_state = self._cube_studied.get(fkey)

        base_desc = (
            "Suspended motionless in midair before you hovers a palm-sized cube of smoked obsidian glass "
            "bound in tarnished iron runes. Within its faceted core, jewel-toned light shifts endlessly "
            "between crimson, emerald, violet, molten gold, and sapphire."
        )
        if study_note:
            body = f"{base_desc}\n\n{study_note}"
        elif studied_state == "success":
            body = f"{base_desc}\n\n{self._cube_study_reading(resonance)}"
        elif studied_state == "fail":
            body = f"{base_desc}\n\nThe kaleidoscopic facets dazzle your eyes, concealing the cube's true nature."
        else:
            body = f"{base_desc}\n\nAn ancient Telengard-era relic of raw Quantum Wyrdness. Do you dare touch it?"

        prompt = PendingPrompt(
            kind="quantum_cube",
            title="The Multicolored Cube",
            body=body,
            options=[
                PromptOption("touch", "Reach into the Multicolored Cube"),
                PromptOption("study", "Study its Shifting Facets (INT / WIS)", enabled=(studied_state is None)),
                PromptOption("leave", "Step back and leave it alone"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True},
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None and self.floor is not None
            p = self.player
            if choice == "study" and self._cube_studied.get(fkey) is None:
                stat_mod = max(p.intelligence_modifier, p.wisdom_modifier)
                dc = 11 + (self.floor.level // 3)
                d20 = self.rng.d20()
                ok = (d20 == 20) or (d20 != 1 and (d20 + stat_mod) >= dc)
                if ok:
                    self._cube_studied[fkey] = "success"
                    reading = self._cube_study_reading(resonance)
                    note = (
                        f"STUDY SUCCESS (rolled {d20 + stat_mod} vs DC {dc}, +2 Insight if touched):\n{reading}"
                    )
                    self._prompt_quantum_cube(cube_tag, study_note=note)
                    return [
                        AudioEvent("sfx", "cube_chime", loop=False),
                        LogEvent(f"You study the Multicolored Cube ({d20 + stat_mod} vs DC {dc}): {reading}", "quantum"),
                    ]
                self._cube_studied[fkey] = "fail"
                fail_msg = "The shifting prismatic facets dazzle your mind — crimson bleeds into gold and violet, yielding no certainty."
                self._prompt_quantum_cube(cube_tag, study_note=f"STUDY FAILED (rolled {d20 + stat_mod} vs DC {dc}):\n{fail_msg}")
                return [LogEvent(fail_msg, "info")]

            if choice == "touch":
                self._clear_prompt(GameMode.EXPLORING)
                studied_ok = (self._cube_studied.get(fkey) == "success")
                return self._resolve_quantum_cube_touch(cube_tag, resonance, studied_ok=studied_ok)

            self._clear_prompt(GameMode.EXPLORING)
            return [LogEvent("You step carefully away from the hovering Multicolored Cube.", "info")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    @staticmethod
    def _cube_study_reading(resonance: str) -> str:
        """Return atmospheric prose revealing a Multicolored Cube's true resonance after an INT study check."""
        if resonance == "boon":
            return (
                "Through the smoked crystal, a warm chord of emerald and molten gold harmonizes within the iron runes — "
                "this cube hums with benevolent, restorative power."
            )
        if resonance == "twist":
            return (
                "Violet and sapphire fractals fold inward like an endless hall of mirrors — "
                "space, fate, and form itself bend chaotically inside this cube."
            )
        return (
            "Jagged crimson static and void-black fractures spit behind the glass panes — "
            "this cube reeks of volatile malice and peril!"
        )

    def _resolve_quantum_cube_touch(
        self,
        cube_tag: str,
        resonance: str,
        *,
        studied_ok: bool = False,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Resolve touching the Multicolored Cube (34% Boon / 33% Wild Twist / 33% Bane) and consume it."""
        assert self.player is not None and self.floor is not None
        p = self.player
        floor = self.floor
        if cube_tag not in p.discovered_interactives:
            p.discovered_interactives.append(cube_tag)

        insight = 2 if studied_ok else 0
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []

        if resonance == "boon":
            pick = self.rng.randint(1, 4)
            if pick == 1:
                # 1. Prismatic Surge: Permanent +1 stat (or +10 Max HP if capped)
                events.append(AudioEvent("sfx", "spell_buff", loop=False))
                events.extend(self._adjust_random_ability(1))
                title = "Multicolored Cube — Prismatic Surge!"
                lead = "Golden-emerald warmth floods up your arm as the cube dissolves into radiant sparks!"
            elif pick == 2:
                # 2. Quantum Epiphany: Big XP burst + full QU refill
                xp_gain = max(120, floor.level * 140)
                aug_pts, lvl_logs = apply_xp_and_level_up(self.data, p, xp_gain, 0, self.rng)
                p.quantum_units = p.maximum_quantum_units
                if aug_pts > 0:
                    self._queue_augmentation(aug_pts)
                events.append(AudioEvent("sfx", "cube_chime", loop=False))
                events.append(LogEvent(f"Quantum Epiphany! Forgotten battle-lore floods your mind (+{xp_gain} XP) and your Quantum Units refill to {p.maximum_quantum_units}!", "quantum"))
                events.extend(lvl_logs)
                title = "Multicolored Cube — Quantum Epiphany!"
                lead = "A blinding prism of ancient memory unspools inside your skull before the cube vanishes in a chime."
            elif pick == 3:
                # 3. Alchemical Transmutation: Gold hoard + +1 enchant on equipped gear (or magic treasure)
                gold_gain = self.rng.randint(35, 75) * max(1, floor.level)
                p.gold += gold_gain
                events.append(AudioEvent("sfx", "gold_coins", loop=False))
                enchanted_msg = ""
                enchant_targets: list[tuple[str, Item]] = []
                if p.wielded_weapon.name != "Bare Fists" and self._item_enchant_tier(p.wielded_weapon) < 5:
                    enchant_targets.append(("weapon", p.wielded_weapon))
                if max(p.armor.armor_bonus, self._item_enchant_tier(p.armor)) < 5:
                    enchant_targets.append(("armor", p.armor))
                if p.shield.name != "No Shield" and self._item_enchant_tier(p.shield) < 5:
                    enchant_targets.append(("shield", p.shield))
                if enchant_targets:
                    _, it_e = self.rng.choice(enchant_targets)
                    old_name = it_e.name
                    self._enchant_equipped_item(it_e)
                    enchanted_msg = f" Molten gold light gilds your {old_name}, permanently enchanting it ({it_e.summary()})!"
                events.append(LogEvent(f"Alchemical Transmutation! The cube bursts into {gold_gain} Gold Pieces!{enchanted_msg}", "loot"))
                title = "Multicolored Cube — Alchemical Transmutation!"
                lead = "The iron filigree melts into shimmering bullion as prismatic fire tempers your war-gear."
            else:
                # 4. Emerald Restoration: Full HP & QU, cure afflictions, +2 AC Protection ward
                p.hit_points = p.maximum_hit_points
                p.quantum_units = p.maximum_quantum_units
                p.clear_afflictions()
                p.apply_protection_buff(save_bonus=2, turns=8, ac_bonus=2, source="QUANTUM WARD")
                events.append(AudioEvent("sfx", "spell_heal", loop=False))
                events.append(LogEvent("Emerald Restoration! Your HP & Quantum Units are fully RESTORED, all afflictions CURED, and a +2 AC Quantum Ward surrounds you!", "heal"))
                title = "Multicolored Cube — Emerald Restoration!"
                lead = "Cool emerald mist envelopes your body, knitting wounds closed and sheathing you in warded light."

            lines = [lead, ""] + [e.text for e in events if isinstance(e, LogEvent)]
            self._queue_outcome_prompt(title, lines, kind="cube_outcome")
            return events

        if resonance == "twist":
            pick = self.rng.randint(1, 3)
            if pick == 1:
                # 5. Dimensional Fold: Full 2-phase teleporter warp (can shift floors ±1!)
                return self._execute_teleporter_warp(
                    (p.x, p.y),
                    allow_level_shift=True,
                    source_label="Multicolored Cube",
                    revealed_now=False,
                )
            if pick == 2:
                # 6. Chaotic Bargain: -1 to one attribute in exchange for +2 to another!
                stats = ["strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"]
                drain_pool = [s for s in stats if getattr(p, s) > 6]
                drain_s = self.rng.choice(drain_pool) if drain_pool else self.rng.choice(stats)
                gain_pool = [s for s in stats if s != drain_s and getattr(p, s) < 20]
                gain_s = self.rng.choice(gain_pool) if gain_pool else next(s for s in stats if s != drain_s)
                old_d = getattr(p, drain_s)
                new_d = max(6, old_d - 1)
                setattr(p, drain_s, new_d)
                old_g = getattr(p, gain_s)
                new_g = min(20, old_g + 2)
                overflow = (old_g + 2) - new_g
                setattr(p, gain_s, new_g)
                hp_extra = ""
                if overflow > 0:
                    bonus_hp = overflow * 5
                    p.maximum_hit_points += bonus_hp
                    p.hit_points = min(p.maximum_hit_points, p.hit_points + bonus_hp)
                    hp_extra = f" (+{bonus_hp} Max HP from stat overflow!)"
                events.append(AudioEvent("sfx", "spell_mind", loop=False))
                events.append(
                    LogEvent(
                        f"Chaotic Bargain! Your {drain_s.capitalize()} DECREASES ({old_d} -> {new_d}), "
                        f"while your {gain_s.capitalize()} INCREASES ({old_g} -> {new_g})!{hp_extra}",
                        "quantum",
                    )
                )
                self._queue_outcome_prompt(
                    "Multicolored Cube — Chaotic Bargain!",
                    [
                        "Violet and gold arcs twist through your veins, trading one facet of your being for another!",
                        "",
                        events[-1].text,
                    ],
                    kind="cube_outcome",
                )
                return events

            # 7. Prismatic Whisper: Rare consumables + cryptic lore
            ov_cube: list[Item] = []
            _, _, ov1 = add_consumable_to_player(self.data, p, "town_portals", 1)
            ov_cube.extend(ov1)
            extra_pick = self.rng.choice(("strength", "elixir", "heal"))
            if extra_pick == "strength":
                _, _, ov2 = add_consumable_to_player(self.data, p, "potions_of_strength", 1)
                ov_cube.extend(ov2)
                extra_name = "a Potion of Strength"
            elif extra_pick == "elixir":
                _, _, ov2 = add_consumable_to_player(self.data, p, "elixirs", 1)
                ov_cube.extend(ov2)
                extra_name = "a Clarifying Elixir"
            else:
                _, _, ov2 = add_consumable_to_player(self.data, p, "potions_of_healing", 1)
                ov_cube.extend(ov2)
                extra_name = "a Potion of Healing"
            events.append(AudioEvent("sfx", "cube_chime", loop=False))
            events.append(
                LogEvent(
                    f"The cube chimes and dissolves into rainbow dust, leaving behind a Scroll of Wyrd Reprieve and {extra_name}!",
                    "loot",
                )
            )
            if ov_cube:
                events.extend(self.drop_items_to_floor_satchel(ov_cube, open_tray=False))
            self._queue_outcome_prompt(
                "Multicolored Cube — Prismatic Whisper",
                [
                    "A chorus of glass bells echoes through the dark as the cube unravels into pale starlight.",
                    "",
                    events[-1].text,
                ],
                kind="cube_outcome",
            )
            return events

        # resonance == "bane" (33%)
        pick = self.rng.randint(1, 3)
        if pick == 1:
            # 8. Crimson Backlash: Volatile Quantum arc (WIS/CON save for half)
            save_mod = max(p.wisdom_modifier, p.constitution_modifier) + insight
            dc = 11 + (floor.level // 2)
            d20 = self.rng.d20()
            saved = (d20 == 20) or (d20 != 1 and (d20 + save_mod) >= dc)
            raw_dmg = self.rng.roll(max(1, floor.level // 2 + 1), 6) + floor.level
            dmg = max(1, raw_dmg // 2) if saved else raw_dmg
            # Never cheaply instakill a healthy (>50% HP) hero from a single cube shock
            if p.hit_points > max(1, p.maximum_hit_points // 2) and dmg >= p.hit_points:
                dmg = max(1, p.hit_points - 1)
            p.hit_points -= dmg
            if p.invulnerable and p.hit_points <= 0:
                p.hit_points = 1
            events.append(AudioEvent("sfx", "quantum_zap", loop=False))
            save_txt = f"You brace against the blast (save {d20 + save_mod} vs DC {dc}, half damage)" if saved else f"You fail to recoil in time (save {d20 + save_mod} vs DC {dc})"
            events.append(LogEvent(f"Crimson Backlash! {save_txt} — searing prismatic arcs sear you for {dmg} damage!", "damage"))
            if p.hit_points <= 0:
                events.extend(self._begin_death_saves())
                return events
            self._queue_outcome_prompt(
                "Multicolored Cube — Crimson Backlash!",
                ["The obsidian facets fracture in a violent flare of ruby lightning!", "", events[-1].text],
                kind="cube_outcome",
            )
            return events

        if pick == 2:
            # 9. Void Siphon: Drains QU + inflicts Poison/Necrosis (save resists affliction; nat 1 drains -1 stat)
            qu_lost = max(1, p.quantum_units // 2) if p.quantum_units > 0 else 0
            p.quantum_units = max(0, p.quantum_units - qu_lost)
            save_mod = max(p.wisdom_modifier, p.constitution_modifier) + insight
            dc = 11 + (floor.level // 2)
            d20 = self.rng.d20()
            saved = (d20 == 20) or (d20 != 1 and (d20 + save_mod) >= dc)
            events.append(AudioEvent("sfx", "status_necrotic", loop=False))
            parts: list[str] = []
            if qu_lost > 0:
                parts.append(f"Void Siphon drains {qu_lost} Quantum Units!")
            else:
                parts.append("Cold void-fire claws painfully at your mind!")
            if not saved:
                if self.rng.chance(0.5):
                    if p.apply_poison(max(1, floor.level), self.rng.randint(2, 4)):
                        parts.append("Venomous prismatic mist seeps into your veins — you are POISONED!")
                    else:
                        events.append(AudioEvent("sfx", "spell_cast", loop=False))
                        parts.append("MASQUE OF THE RED DEATH! Your crimson rose drinks the venomous mist whole and scatters to ash, leaving you unscathed!")
                else:
                    if p.apply_necrosis(max(1, floor.level), self.rng.randint(2, 4)):
                        parts.append("Withering black-violet rot clings to your flesh — you are afflicted by NECROSIS!")
                    else:
                        events.append(AudioEvent("sfx", "spell_cast", loop=False))
                        parts.append("MASQUE OF THE RED DEATH! Your crimson rose drinks the necrotic rot whole and scatters to ash, leaving you unscathed!")
                if d20 == 1:
                    stat_evs = self._adjust_random_ability(-1)
                    events.extend(stat_evs)
                    parts.extend(e.text for e in stat_evs if isinstance(e, LogEvent))
            else:
                parts.append(f"You steel your will ({d20 + save_mod} vs DC {dc}) and shrug off the cube's lingering curse!")
            msg = " ".join(parts)
            events.append(LogEvent(msg, "status"))
            self._queue_outcome_prompt(
                "Multicolored Cube — Void Siphon!",
                ["The cube turns pitch-black and drinks greedily from your life-force before crumbling to ash.", "", msg],
                kind="cube_outcome",
            )
            return events

        # 10. Rift Ambush: Cube shatters, summoning a Doppelganger or Elite/tough foe with bonus loot!
        events.append(AudioEvent("sfx", "spell_void", loop=False))
        events.append(
            LogEvent(
                "RIFT AMBUSH! The Multicolored Cube shatters violently in midair, tearing open a jagged portal as a hostile creature lunges from the shards!",
                "warning",
            )
        )
        if floor.level >= 3 and self.rng.chance(0.45):
            enc_evs = self._start_encounter("regular", monster_id="Doppelganger", bonus_chest=True, allow_stealth=False)
        else:
            enc_evs = self._start_encounter("elite", bonus_chest=True, allow_stealth=False)
        events.extend(enc_evs)
        return events

    # -----------------------------------------------------------------------
    # Extended Telengard Curiosities (Depth- & Biome-Gated Pool)
    # -----------------------------------------------------------------------

    def _prompt_grey_misty_cube(self, tag: str, *, probe_note: str = "") -> None:
        """Classic Telengard Grey Misty Cube: hover-mist anomaly with torch probe, mist blessing, warp, or spectral ambush."""
        assert self.player is not None and self.floor is not None
        floor = self.floor
        fkey = floor.floor_key
        probe_key = f"{fkey}:grey_probe"
        probed = self._cube_studied.get(probe_key)

        # Pre-roll this cube's hidden nature once per floor so torch-probing gives genuine intel!
        nature_key = f"{fkey}:grey_nature"
        nature = self._cube_resonance.get(nature_key)
        if nature is None:
            r = self.rng.randint(1, 100)
            nature = "blessing" if r <= 35 else ("warp" if r <= 70 else "peril")
            self._cube_resonance[nature_key] = nature

        base = (
            "Suspended silently in the gloom hovers a crisp geometric cube of swirling ash-grey mist, "
            "bound by barely visible threads of tarnished silver-iron. Cold fog coils lazily within its borders."
        )
        body = f"{base}\n\n{probe_note}" if probe_note else (
            f"{base}\n\n{probed}" if probed else f"{base}\n\nClassic Telengard wyrdness clings to this fog. Dare you step inside?"
        )
        prompt = PendingPrompt(
            kind="grey_misty_cube",
            title="The Grey Misty Cube",
            body=body,
            options=[
                PromptOption("enter_mist", "Step into the Grey Misty Cube"),
                PromptOption("probe", "Pass Your Bare Hand Through the Mist", enabled=(probed is None)),
                PromptOption("leave", "Walk around it"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True},
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None and self.floor is not None
            p = self.player
            if choice == "probe" and self._cube_studied.get(probe_key) is None:
                if self.rng.chance(0.18):
                    # Sudden mist tug pulls the hero right inside!
                    self._clear_prompt(GameMode.EXPLORING)
                    if tag not in p.discovered_interactives:
                        p.discovered_interactives.append(tag)
                    return [LogEvent("As your fingertips graze the border, the grey mist lunges outward and swallows you whole!", "warning")] + self._resolve_grey_misty_cube(nature)
                hint_map = {
                    "blessing": "Your fingers tingle with cool silver warmth inside the mist — a soothing stillness hums within.",
                    "warp": "An invisible draft tugs gently at your wrist — space itself pulls through this fog.",
                    "peril": "Biting grave-cold numbs your palm as hollow whispers hiss from deep inside the vapor!",
                }
                hint = hint_map[nature]
                self._cube_studied[probe_key] = hint
                self._prompt_grey_misty_cube(tag, probe_note=f"MIST PROBE:\n{hint}")
                return [LogEvent(hint, "info")]

            if choice == "enter_mist":
                self._clear_prompt(GameMode.EXPLORING)
                if tag not in p.discovered_interactives:
                    p.discovered_interactives.append(tag)
                return self._resolve_grey_misty_cube(nature)

            self._clear_prompt(GameMode.EXPLORING)
            return [LogEvent("You give the swirling Grey Misty Cube a wide berth.", "info")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _resolve_grey_misty_cube(self, nature: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Resolve stepping into a Grey Misty Cube (warp, boon, restoration, or ambush depending on `nature`)."""
        assert self.player is not None and self.floor is not None
        p = self.player
        floor = self.floor
        if nature == "warp":
            return self._execute_teleporter_warp(
                (p.x, p.y),
                allow_level_shift=True,
                source_label="Grey Misty Cube",
                revealed_now=False,
            )
        if nature == "blessing":
            heal_amt = max(4, p.maximum_hit_points // 2)
            p.hit_points = min(p.maximum_hit_points, p.hit_points + heal_amt)
            p.quantum_units = p.maximum_quantum_units
            p.apply_protection_buff(save_bonus=2, turns=6, ac_bonus=2, source="MIST WARD")
            msg = (
                f"Cool silver fog washes through your lungs — you recover {heal_amt} HP, "
                f"your Quantum Units refill to {p.maximum_quantum_units}, and a Shroud of Mist grants +2 AC for 6 turns!"
            )
            evs: list[LogEvent | AudioEvent | CombatFxEvent] = [
                AudioEvent("sfx", "spell_heal", loop=False),
                LogEvent(msg, "heal"),
            ]
            self._queue_outcome_prompt(
                "Grey Misty Cube — Shroud of Silver Fog",
                ["The mist coils gently around your shoulders before fading into quiet air.", "", msg],
                kind="cube_outcome",
            )
            return evs

        # peril: spectral ambush OR icy chill
        if self.rng.chance(0.55):
            foe_id = "Wraith" if floor.level >= 8 else ("Specter" if floor.level >= 3 else "Shadow")
            lead = LogEvent("The Grey Misty Cube collapses inward with a freezing wail — a spectral horror emerges!", "warning")
            return [lead] + self._start_encounter("regular", monster_id=foe_id, bonus_chest=True, allow_stealth=False)
        save_ok = (self.rng.d20() + p.constitution_modifier) >= (11 + floor.level // 3)
        raw_dmg = self.rng.roll(max(1, floor.level // 2 + 1), 5) + 2
        dmg = max(1, raw_dmg // 2) if save_ok else raw_dmg
        if p.hit_points > max(1, p.maximum_hit_points // 2) and dmg >= p.hit_points:
            dmg = max(1, p.hit_points - 1)
        p.hit_points -= dmg
        if p.invulnerable and p.hit_points <= 0:
            p.hit_points = 1
        qu_loss = min(p.quantum_units, max(1, p.quantum_units // 3)) if p.quantum_units > 0 else 0
        p.quantum_units -= qu_loss
        msg = f"Graveyard cold bites straight through your armor for {dmg} damage" + (f" and drains {qu_loss} QU!" if qu_loss else "!")
        evs = [AudioEvent("sfx", "status_necrotic", loop=False), LogEvent(msg, "damage")]
        if p.hit_points <= 0:
            evs.extend(self._begin_death_saves())
            return evs
        self._queue_outcome_prompt(
            "Grey Misty Cube — Spectral Chill!",
            ["Freezing ash-grey vapor claws at your marrow before dispersing.", "", msg],
            kind="cube_outcome",
        )
        return evs

    def _prompt_iron_safe(self, tag: str, *, note: str = "") -> None:
        """Classic Telengard Combination Iron Safe: crack with INT/DEX or force open with STR."""
        assert self.player is not None and self.floor is not None
        floor = self.floor
        dial_key = f"{floor.floor_key}:safe_dial_tried"
        dial_tried = self._cube_studied.get(dial_key) is not None
        base = (
            "Bolted squarely into the flagstones sits a squat, thick-walled iron strongbox reinforced with "
            "tarnished brass rivets and a rusted mechanical combination dial."
        )
        body = f"{base}\n\n{note}" if note else f"{base}\n\nHeavy coin shifts inside when you tap its iron flank."
        p_open = self.player
        pick_lbl = f" +4 Lockpick (Have: {p_open.lockpicks})" if p_open.lockpicks > 0 else ""
        prompt = PendingPrompt(
            kind="iron_safe",
            title="Locked Iron Safe",
            body=body,
            options=[
                PromptOption("crack", f"Crack the Combination Dial (INT / DEX{pick_lbl})", enabled=(not dial_tried)),
                PromptOption("force", "Force the Iron Bolts Open (STR)"),
                PromptOption("leave", "Leave the safe locked"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True},
        )

        def _resolve_safe_open(
            *,
            forced: bool,
            roll_total: int,
            dc: int,
        ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None and self.floor is not None
            p_now = self.player
            lvl_now = self.floor.level
            safe_tile = self.floor.landmarks.get("iron_safe") or (p_now.x, p_now.y)

            # Option A Vault Treasure Table:
            # ~10% (crack) / ~12% (force) raided/empty coin compartment (dark interior unless magic gear tucked inside)
            has_coin = not self.rng.chance(0.12 if forced else 0.10)
            gold = (
                self.rng.randint(40, 75) * max(1, lvl_now)
                if forced
                else self.rng.randint(45, 85) * max(1, lvl_now)
            ) if has_coin else 0

            # Chance for tucked-away vault gear (can roll +1/+2/+3 -> green glow, or Quantum/Wyrd/Ring -> purple glow!)
            drops: list[Item] = []
            gear_chance = 0.16 if forced else 0.28
            if self.rng.chance(gear_chance):
                rolled = roll_loot_drops(
                    self.data,
                    p_now,
                    self.rng,
                    loot_dc=(12 if forced else 10),
                    level_bonus=(0 if forced else 1),
                )
                drops = rolled[:2]
            elif (not forced) and self.rng.chance(0.55):
                # Classic velvet pouch supply bonus when no separate vault gear rolled
                bonus_id = "TownPortalImplements" if self.rng.chance(0.5) else "HealingPotion"
                drops = [Item.from_catalog(self.data, bonus_id)]

            glow_tier = self._classify_loot_glow(gold, drops)
            sfx_id = "safe_force" if forced else "safe_open"
            self.pending_chest_open_fx = {
                "kind": "iron_safe",
                "forced": bool(forced),
                "sfx": sfx_id,
                "tile": safe_tile,
                "quantum": (glow_tier == "purple"),
                "floor_key": self.floor.floor_key,
                "has_gold": bool(gold > 0),
                "glow_tier": glow_tier,
            }

            evs: list[LogEvent | AudioEvent | CombatFxEvent] = [
                AudioEvent("sfx", sfx_id, loop=False),
            ]
            if gold > 0:
                p_now.gold += gold
                evs.append(AudioEvent("sfx", "gold_coins", loop=False))

            if forced:
                if gold > 0:
                    lead = f"With a deafening shriek of shearing iron ({roll_total} vs DC {dc}), you pry the safe door open and claim {gold} GP!"
                else:
                    lead = f"With a deafening shriek of shearing iron ({roll_total} vs DC {dc}), you pry the heavy safe door open — the coin tray lies empty and dark."
            else:
                if gold > 0:
                    lead = f"Click! The combination tumbler drops cleanly ({roll_total} vs DC {dc}). Inside the iron vault you claim {gold} Gold Pieces!"
                else:
                    lead = f"Click! The combination tumbler drops cleanly ({roll_total} vs DC {dc}) — though someone already cleaned out the coin tray."

            evs.append(LogEvent(lead, "loot" if (gold > 0 or drops) else "info"))
            modal_lines: list[str] = [lead]
            equip_items: list[Item] = []
            if drops:
                item_logs, item_summaries, equip_items = self._describe_found_items(drops)
                evs.extend(item_logs)
                modal_lines.append("")
                modal_lines.append("Tucked inside the iron vault you uncover:")
                for sl in self._coalesce_loot_bullets(item_summaries):
                    modal_lines.append(f"  - {sl}")
            elif gold == 0:
                modal_lines.append("")
                modal_lines.append("Only cold dust and a faint smell of old brass remain inside.")

            if forced and self.rng.chance(0.50):
                evs.append(LogEvent("The thunderous clang echoes down the halls — a monster charges toward the noise!", "warning"))
                ambush_overflow: list[Item] = []
                for eq_it in equip_items:
                    _ok, ov = add_item_to_player_pack_or_overflow(self.data, p_now, eq_it)
                    ambush_overflow.extend(ov)
                if ambush_overflow:
                    evs.extend(self.drop_items_to_floor_satchel(ambush_overflow, open_tray=False))
                evs.extend(self._start_encounter("regular", allow_stealth=False))
                return evs

            title = "Iron Safe Forced Open!" if forced else "Iron Safe Cracked!"
            self._queue_outcome_prompt(title, modal_lines, kind="safe_outcome")
            for eq_it in equip_items:
                self._post_prompt_queue.append(lambda item=eq_it: self._open_equip_prompt(item))
            return evs

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None and self.floor is not None
            p = self.player
            lvl = self.floor.level
            if choice == "crack" and self._cube_studied.get(dial_key) is None:
                self._cube_studied[dial_key] = "1"
                pick_bonus = 0
                if p.lockpicks > 0:
                    p.lockpicks -= 1
                    pick_bonus = 4
                mod = max(p.intelligence_modifier, p.dexterity_modifier) + pick_bonus
                dc = 12 + (lvl // 3)
                d20 = self.rng.d20()
                ok = (d20 == 20) or (d20 != 1 and (d20 + mod) >= dc)
                if ok:
                    self._clear_prompt(GameMode.EXPLORING)
                    if tag not in p.discovered_interactives:
                        p.discovered_interactives.append(tag)
                    evs = _resolve_safe_open(forced=False, roll_total=d20 + mod, dc=dc)
                    if pick_bonus > 0:
                        evs.insert(0, LogEvent(f"Your Thieves' Lockpick (+4) slips the tumbler neatly ({p.lockpicks} remaining).", "info"))
                    return evs
                # Failed dial -> poison needle trap!
                dmg = self.rng.roll(1, max(4, lvl + 2))
                if p.hit_points > 2 and dmg >= p.hit_points:
                    dmg = p.hit_points - 1
                p.hit_points -= dmg
                if p.invulnerable and p.hit_points <= 0:
                    p.hit_points = 1
                pois_txt = ""
                if (self.rng.d20() + p.constitution_modifier) < (11 + lvl // 3):
                    if p.apply_poison(max(1, lvl), self.rng.randint(2, 3)):
                        pois_txt = " Venom burns in your veins — you are POISONED!"
                    else:
                        pois_txt = " MASQUE OF THE RED DEATH! Your crimson rose drinks the needle's venom whole and scatters to ash!"
                if p.hit_points <= 0:
                    self._clear_prompt(GameMode.EXPLORING)
                    return [AudioEvent("sfx", "chest_trap", loop=False), LogEvent(f"A hidden needle springs from the dial for {dmg} damage!{pois_txt}", "damage")] + self._begin_death_saves()
                if d20 == 1:
                    self._clear_prompt(GameMode.EXPLORING)
                    if tag not in p.discovered_interactives:
                        p.discovered_interactives.append(tag)
                    msg = f"SNAP! The dial jams permanently (nat 1) and a needle jabs you for {dmg} damage!{pois_txt}"
                    self._queue_outcome_prompt("Safe Jammed & Trapped!", [msg], kind="outcome")
                    return [AudioEvent("sfx", "chest_trap", loop=False), LogEvent(msg, "damage")]
                warn = f"Wrong tumbler ({d20 + mod} vs DC {dc})! A hidden needle pricks your thumb for {dmg} damage!{pois_txt} You may still try forcing the bolts or leave."
                self._prompt_iron_safe(tag, note=warn)
                return [AudioEvent("sfx", "chest_trap", loop=False), LogEvent(warn, "warning")]

            if choice == "force":
                self._clear_prompt(GameMode.EXPLORING)
                if tag not in p.discovered_interactives:
                    p.discovered_interactives.append(tag)
                dc = 13 + (lvl // 3)
                d20 = self.rng.d20()
                ok = (d20 == 20) or (d20 != 1 and (d20 + p.strength_modifier) >= dc)
                if ok:
                    return _resolve_safe_open(forced=True, roll_total=d20 + p.strength_modifier, dc=dc)
                msg = f"The heavy bolts refuse to yield ({d20 + p.strength_modifier} vs DC {dc}), and the ringing clang draws danger from the dark!"
                return [AudioEvent("sfx", "armor_metal", loop=False), LogEvent(msg, "warning")] + self._start_encounter("regular", allow_stealth=False)

            self._clear_prompt(GameMode.EXPLORING)
            return [LogEvent("You leave the heavy iron safe untouched.", "info")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _prompt_fallen_adventurer(self, tag: str, *, journal_note: str = "") -> None:
        """Grimdark Fallen Adventurer's Remains: read torn journal clue, search pack, or salvage field kit."""
        assert self.player is not None and self.floor is not None
        p = self.player
        floor = self.floor
        origin = floor.landmarks.get("fallen_adventurer") or (p.x, p.y)
        j_key = f"{p.world_seed}:{floor.floor_key}:{origin[0]},{origin[1]}:fallen_journal"
        read_already = self._cube_studied.get(j_key)
        base = (
            "Slumped against the damp flagstones lie the skeletal remains of an ill-fated dungeon delver, "
            "beside a battered leather pack, a cracked brass lantern, and a stained parchment journal."
        )
        body = f"{base}\n\n{journal_note}" if journal_note else (
            f"{base}\n\n{read_already}" if read_already else base
        )
        prompt = PendingPrompt(
            kind="fallen_adventurer",
            title="Fallen Adventurer's Remains",
            body=body,
            options=[
                PromptOption("search", "Search the Pack & Pockets"),
                PromptOption("read", "Read the Torn Journal", enabled=(read_already is None)),
                PromptOption("salvage", "Salvage Field Kit & Patch Up"),
                PromptOption("leave", "Leave in silence"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True},
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None and self.floor is not None
            p = self.player
            lvl = self.floor.level
            ox, oy = self.floor.landmarks.get("fallen_adventurer") or (p.x, p.y)
            if choice == "read" and self._cube_studied.get(j_key) is None:
                if self.floor.is_pit:
                    el_pos = self.floor.landmarks.get("elevator")
                    hd_pos = self.floor.landmarks.get("quantum_treasure_chest")
                    parts_j: list[str] = []
                    if el_pos is not None:
                        edir = self._compass_direction(el_pos[0] - ox, el_pos[1] - oy)
                        parts_j.append(f"'The rusted iron cage hoist hangs somewhere to the {edir}...'")
                    if hd_pos is not None:
                        hdir = self._compass_direction(hd_pos[0] - ox, hd_pos[1] - oy)
                        parts_j.append(f"'A dread warden guards a glowing Quantum hoard to the {hdir}...'")
                    clue = "TORN JOURNAL: " + (" ".join(parts_j) if parts_j else "'My rope snapped. Do not linger in the dark.'")
                else:
                    ex_pos = self.floor.landmarks.get("exit")
                    if ex_pos is not None:
                        cdir = self._compass_direction(ex_pos[0] - ox, ex_pos[1] - oy)
                        if self.is_exit_cleared(lvl):
                            clue = f"TORN JOURNAL: 'We found the stairway descending deeper somewhere to the {cdir}...'"
                        else:
                            clue = f"TORN JOURNAL: 'We heard the stairway guardian prowling somewhere to the {cdir}...'"
                    else:
                        clue = "TORN JOURNAL: 'Do not trust the shifting faces in the dark. Keep steel close.'"
                if "teleporter" in self.floor.landmarks and f"level {lvl} teleporter" not in p.discovered_interactives:
                    clue += " 'Watch the corridor stones—an invisible Quantum teleporter hurled Marek clear off the floor!'"
                xp_gain = max(25, lvl * 25)
                prev_lvl = p.level
                aug_pts, lvl_logs = apply_xp_and_level_up(self.data, p, xp_gain, 0, self.rng)
                if aug_pts > 0:
                    self._queue_augmentation(aug_pts)
                self._cube_studied[j_key] = clue
                note_lines = [f"{clue}\n(+{xp_gain} XP)"]
                if p.level > prev_lvl:
                    lvl_banner = next((lg.text for lg in lvl_logs if lg.text.startswith("LEVEL UP!")), f"LEVEL UP! You reached Level {p.level}!")
                    note_lines.append(lvl_banner)
                self._prompt_fallen_adventurer(tag, journal_note="\n".join(note_lines))
                return [AudioEvent("sfx", "scroll_read", loop=False), LogEvent(clue, "lore")] + lvl_logs

            if choice == "search":
                self._clear_prompt(GameMode.EXPLORING)
                if tag not in p.discovered_interactives:
                    p.discovered_interactives.append(tag)
                roll = self.rng.randint(1, 100)
                if roll <= 55:
                    gold = self.rng.randint(20, 48) * max(1, lvl)
                    p.gold += gold
                    found_items: list[str] = []
                    pick_c = self.rng.choice(("heal", "antidote", "elixir", "portal"))
                    if pick_c == "heal":
                        _, _, ov_fa = add_consumable_to_player(self.data, p, "potions_of_healing", 1)
                        found_items.append("a Potion of Healing")
                    elif pick_c == "antidote":
                        _, _, ov_fa = add_consumable_to_player(self.data, p, "antidotes", 1)
                        found_items.append("a vial of Antivenom")
                    elif pick_c == "elixir":
                        _, _, ov_fa = add_consumable_to_player(self.data, p, "elixirs", 1)
                        found_items.append("a Clarifying Elixir")
                    else:
                        _, _, ov_fa = add_consumable_to_player(self.data, p, "town_portals", 1)
                        found_items.append("a Scroll of Wyrd Reprieve")
                    msg = f"Rummaging through the weathered pack, you salvage {gold} Gold Pieces and {found_items[0]}."
                    self._queue_outcome_prompt("Salvaged Supplies", [msg], kind="outcome")
                    evs_fa: list[LogEvent | AudioEvent | CombatFxEvent] = [
                        AudioEvent("sfx", "gold_coins", loop=False),
                        LogEvent(msg, "loot"),
                    ]
                    if ov_fa:
                        evs_fa.extend(self.drop_items_to_floor_satchel(ov_fa, open_tray=False))
                    return evs_fa
                if roll <= 80:
                    foe_id = "Wraith" if lvl >= 8 else ("Ghoul" if lvl >= 2 else "Skeleton")
                    lead = LogEvent("Bony fingers snap shut around your wrist — the restless dead rises to guard its gear!", "warning")
                    return [lead] + self._start_encounter("regular", monster_id=foe_id, bonus_chest=True, allow_stealth=False)
                if roll <= 90:
                    gold = self.rng.randint(5, 16) * max(1, lvl)
                    p.gold += gold
                    msg = f"Tucked inside a torn inner pocket, you recover {gold} Gold Pieces."
                    self._queue_outcome_prompt("Torn Coin Pouch", [msg], kind="outcome")
                    return [AudioEvent("sfx", "gold_coins", loop=False), LogEvent(msg, "loot")]
                msg = "Only moth-eaten wool and dust remain in the rotted satchel."
                self._queue_outcome_prompt("Rotted Remnants", [msg], kind="outcome")
                return [LogEvent(msg, "info")]

            if choice == "salvage":
                self._clear_prompt(GameMode.EXPLORING)
                if tag not in p.discovered_interactives:
                    p.discovered_interactives.append(tag)
                heal_amt = max(4, round(p.maximum_hit_points * 0.30))
                qu_amt = max(1, round(p.maximum_quantum_units * 0.25))
                hp_before = p.hit_points
                qu_before = p.quantum_units
                p.hit_points = min(p.maximum_hit_points, p.hit_points + heal_amt)
                p.quantum_units = min(p.maximum_quantum_units, p.quantum_units + qu_amt)
                actual_hp = max(0, p.hit_points - hp_before)
                actual_qu = max(0, p.quantum_units - qu_before)
                cured_poison = bool(p.poisoned)
                if p.poisoned:
                    p.clear_poison()
                p.apply_protection_buff(save_bonus=1, turns=6, ac_bonus=1, source="BRACING")
                xp_gain = max(35, lvl * 35)
                aug_pts, lvl_logs = apply_xp_and_level_up(self.data, p, xp_gain, 0, self.rng)
                if aug_pts > 0:
                    self._queue_augmentation(aug_pts)
                gains: list[str] = []
                if actual_hp > 0:
                    gains.append(f"+{actual_hp} HP restored")
                if actual_qu > 0:
                    gains.append(f"+{actual_qu} QU restored")
                if actual_hp == 0 and actual_qu == 0:
                    gains.append("HP & QU already full")
                elif actual_hp == 0:
                    gains.append("HP already full")
                elif actual_qu == 0:
                    gains.append("QU already full")
                if cured_poison:
                    gains.append("poison poulticed & CURED")
                gains.append("+1 AC Bracing (6 turns)")
                gains.append(f"+{xp_gain} XP")
                summary_txt = ", ".join(gains[:-1]) + f", and {gains[-1]}."
                msg = (
                    "Working carefully around the bones, you strip clean linen bandages, strap a spare leather "
                    "vambrace over your guard arm, and siphon residual Wyrd charge from the cracked brass lantern — "
                    + summary_txt
                )
                self._queue_outcome_prompt("Field Kit Salvaged", [msg], kind="outcome")
                return [AudioEvent("sfx", "equip_gear", loop=False), LogEvent(msg, "heal")] + lvl_logs

            self._clear_prompt(GameMode.EXPLORING)
            return [LogEvent("You leave the fallen delver to rest in the dark.", "info")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _prompt_scrying_obelisk(self, tag: str, *, note: str = "") -> None:
        """Pure exploration & intel interactive: maps the floor, reveals hidden teleporters & misty shadows."""
        assert self.player is not None and self.floor is not None
        p = self.player
        floor = self.floor
        att_key = f"{floor.floor_key}:obelisk_attune"
        att_tried = self._cube_studied.get(att_key) is not None
        qu_cost = 2
        base = (
            "A cracked pillar of dark volcanic basalt rises before you, etched with glowing pale-teal runes "
            "beneath an iron cradle holding a swirling misty scrying orb."
        )
        body = f"{base}\n\n{note}" if note else (
            f"{base}\n\nAttuning the orb can map distant corridors, pierce misty shadows, and expose hidden teleporters."
        )
        prompt = PendingPrompt(
            kind="scrying_obelisk",
            title="Runic Scrying Obelisk",
            body=body,
            options=[
                PromptOption("attune", "Attune the Scrying Orb (INT / WIS — Free)", enabled=(not att_tried)),
                PromptOption("channel", f"Channel {qu_cost} Quantum Units (Guaranteed)", enabled=(p.quantum_units >= qu_cost)),
                PromptOption("leave", "Step away from the obelisk"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True},
        )

        def _do_scry_reveal() -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None and self.floor is not None
            fl = self.floor
            fkey = fl.floor_key
            if tag not in p.discovered_interactives:
                p.discovered_interactives.append(tag)

            # 1. Reveal 100% of the floor's walkable chambers, corridors, and bordering walls on the automap!
            existing = {tuple(pt) for pt in p.explored_tiles.get(fkey, [])}
            for ty in range(fl.height):
                for tx in range(fl.width):
                    if fl.is_walkable(tx, ty):
                        for dy in (-1, 0, 1):
                            for dx in (-1, 0, 1):
                                nx_t, ny_t = tx + dx, ty + dy
                                if 0 <= nx_t < fl.width and 0 <= ny_t < fl.height:
                                    existing.add((nx_t, ny_t))
            if not fl.is_pit:
                p.explored_tiles[fkey] = [[tx, ty] for tx, ty in sorted(existing)]

            # 2. Identify every guardian & landmark currently on this floor (piercing distant shadows!)
            for gpos in fl.guardians.keys():
                self._perception_rolls[(fkey, gpos[0], gpos[1])] = True
            for lpos in fl.landmarks.values():
                self._perception_rolls[(fkey, lpos[0], lpos[1])] = True

            # 3. Expose the floor's Hidden Teleporter as a safe visible Waypoint!
            tp_note = ""
            tp_tag = f"level {fl.level} teleporter"
            if "teleporter" in fl.landmarks and tp_tag not in p.discovered_interactives:
                p.discovered_interactives.append(tp_tag)
                tpx, tpy = fl.landmarks["teleporter"]
                if not fl.is_pit:
                    existing.add((tpx, tpy))
                    p.explored_tiles[fkey] = [[tx, ty] for tx, ty in sorted(existing)]
                tp_note = " A hidden corridor Teleporter flares into view on your map as a safe Waypoint."

            if fl.is_pit:
                el_pos = fl.landmarks.get("elevator")
                hd_pos = fl.landmarks.get("quantum_treasure_chest")
                pit_bits: list[str] = []
                if el_pos is not None:
                    pit_bits.append(f"the Rusted Iron Cage Elevator lies to the {self._compass_direction(el_pos[0] - p.x, el_pos[1] - p.y)}")
                if hd_pos is not None:
                    pit_bits.append(f"the Pit's Quantum Hoard pulses to the {self._compass_direction(hd_pos[0] - p.x, hd_pos[1] - p.y)}")
                ex_note = (" Through the uncharted dark, you sense " + " and ".join(pit_bits) + ".") if pit_bits else ""
                msg = (
                    f"Pale cyan vision sweeps across {fl.name}. "
                    f"Lurking shadows reveal their true shapes.{ex_note}"
                )
            else:
                ex_pos = fl.landmarks.get("exit")
                ex_note = (
                    f" The descent stairway lies to the {self._compass_direction(ex_pos[0] - p.x, ex_pos[1] - p.y)}."
                    if ex_pos is not None
                    else ""
                )
                msg = (
                    f"Pale cyan vision sweeps across {fl.name}. "
                    f"Every chamber and corridor maps itself in your mind, and lurking shadows reveal their true shapes."
                    f"{ex_note}{tp_note}"
                )
            self._queue_outcome_prompt("Vision of the Scrying Obelisk", [msg], kind="cube_outcome")
            return [AudioEvent("sfx", "cube_chime", loop=False), LogEvent(msg, "quantum")]

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None and self.floor is not None
            if choice == "channel" and p.quantum_units >= qu_cost:
                self._clear_prompt(GameMode.EXPLORING)
                p.quantum_units -= qu_cost
                return _do_scry_reveal()
            if choice == "attune" and self._cube_studied.get(att_key) is None:
                self._cube_studied[att_key] = "1"
                mod = max(p.intelligence_modifier, p.wisdom_modifier)
                dc = 11 + (self.floor.level // 3)
                d20 = self.rng.d20()
                if (d20 == 20) or (d20 != 1 and (d20 + mod) >= dc):
                    self._clear_prompt(GameMode.EXPLORING)
                    return _do_scry_reveal()
                dmg = self.rng.randint(1, 4)
                if p.hit_points > 1:
                    p.hit_points = max(1, p.hit_points - dmg)
                warn = f"Psychic static jolts your temples ({d20 + mod} vs DC {dc}, -{dmg} HP) — the orb resists your unaided mind. You may still channel {qu_cost} QU or step away."
                self._prompt_scrying_obelisk(tag, note=warn)
                return [AudioEvent("sfx", "quantum_zap", loop=False), LogEvent(warn, "warning")]

            self._clear_prompt(GameMode.EXPLORING)
            return [LogEvent("You step away from the Runic Scrying Obelisk.", "info")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _prompt_wishing_well(self, tag: str) -> None:
        """Cursed Wishing Well: sacrifice gold or a pack item for proportional gamble."""
        assert self.player is not None and self.floor is not None
        p = self.player
        lvl = max(1, self.floor.level)
        small_gp = 15 * lvl
        big_gp = 45 * lvl
        pack_items = [(cat, idx, it) for cat in PACK_CATEGORIES for idx, it in enumerate(p.pack[cat])]
        first_pack_lbl = f"Toss {pack_items[0][2].name} from Pack" if pack_items else "Toss an Unwanted Pack Item (Pack Empty)"

        prompt = PendingPrompt(
            kind="wishing_well",
            title="Cursed Wishing Well",
            body=(
                "A moss-choked stone well bound in rusted chains brims with ink-black water. "
                f"Faint golden coin glints beckon from the depths.\n\nYour Gold: {p.gold} GP"
            ),
            options=[
                PromptOption("small", f"Toss a Modest Offering ({small_gp} GP)", enabled=(p.gold >= small_gp)),
                PromptOption("generous", f"Toss a Generous Offering ({big_gp} GP)", enabled=(p.gold >= big_gp)),
                PromptOption("item", first_pack_lbl, enabled=bool(pack_items)),
                PromptOption("leave", "Step away from the well"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True},
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None and self.floor is not None
            self._clear_prompt(GameMode.EXPLORING)
            if choice == "leave" or choice == "cancel":
                return [LogEvent("You keep your coin and turn away from the dark water.", "info")]

            if tag not in p.discovered_interactives:
                p.discovered_interactives.append(tag)

            if choice == "generous" and p.gold >= big_gp:
                p.gold -= big_gp
                r = self.rng.randint(1, 100)
                if r <= 30:
                    evs = [AudioEvent("sfx", "spell_buff", loop=False)] + self._adjust_random_ability(1)
                    self._queue_outcome_prompt("The Well Answers!", ["Golden light rises from the abyssal water!", ""] + [e.text for e in evs if isinstance(e, LogEvent)], kind="outcome")
                    return evs
                if r <= 72:
                    p.hit_points = p.maximum_hit_points
                    p.quantum_units = p.maximum_quantum_units
                    p.quantum_strength_effect = True
                    p.quantum_strength_uses = max(p.quantum_strength_uses, 8)
                    msg = "The well drinks your gold in warm radiance — HP & QU fully RESTORED, and Quantum Strength (1.33x melee) surges through your arms!"
                    self._queue_outcome_prompt("Boon of the Deep Well!", [msg], kind="outcome")
                    return [AudioEvent("sfx", "spell_heal", loop=False), LogEvent(msg, "heal")]
                msg = "Your coins vanish silently into the black depths. Only a mocking hollow echo answers."
                self._queue_outcome_prompt("Silent Depths", [msg], kind="outcome")
                return [AudioEvent("sfx", "gold_coins", loop=False), LogEvent(msg, "info")]

            if choice == "small" and p.gold >= small_gp:
                p.gold -= small_gp
                r = self.rng.randint(1, 100)
                if r <= 50:
                    heal = max(4, round(p.maximum_hit_points * 0.40))
                    p.hit_points = min(p.maximum_hit_points, p.hit_points + heal)
                    _, _, ov_ww = add_consumable_to_player(self.data, p, "potions_of_healing", 1)
                    msg = f"A pale ripple rewards your modest tithe: +{heal} HP restored, and a corked Potion of Healing surfaces at the rim!"
                    self._queue_outcome_prompt("Modest Boon", [msg], kind="outcome")
                    evs_ww: list[LogEvent | AudioEvent | CombatFxEvent] = [
                        AudioEvent("sfx", "spell_heal", loop=False),
                        LogEvent(msg, "heal"),
                    ]
                    if ov_ww:
                        evs_ww.extend(self.drop_items_to_floor_satchel(ov_ww, open_tray=False))
                    return evs_ww
                if r <= 80:
                    msg = "The coins plink softly and sink out of sight. Nothing answers."
                    self._queue_outcome_prompt("Quiet Water", [msg], kind="outcome")
                    return [AudioEvent("sfx", "gold_coins", loop=False), LogEvent(msg, "info")]
                well_sfx = "status_poison"
                if (self.rng.d20() + p.constitution_modifier) < (11 + lvl // 3):
                    if p.apply_poison(max(1, lvl), self.rng.randint(2, 3)):
                        msg = "Insulted by your meager offering, black mire erupts over your face — you are POISONED!"
                    else:
                        well_sfx = "spell_cast"
                        msg = "Black mire erupts from the well — MASQUE OF THE RED DEATH! Your crimson rose drinks the venom whole and scatters to ash, leaving you unscathed!"
                else:
                    msg = "Foul water splashes angrily from the well, though you leap back in time!"
                self._queue_outcome_prompt("Wrath of the Well!", [msg], kind="outcome")
                return [AudioEvent("sfx", well_sfx, loop=False), LogEvent(msg, "status")]

            if choice == "item" and pack_items:
                cat, idx, sac = pack_items[0]
                p.pack[cat].pop(idx)
                p.pack_grid.remove_item_ref(sac)
                sync_legacy_views(p)
                r = self.rng.randint(1, 100)
                if r <= 60:
                    payout = max(25 * lvl, round(sac.sell_price * 1.8))
                    p.gold += payout
                    msg = f"You cast your {sac.name} into the dark water — a fountain of {payout} Gold Pieces clatters onto the stone rim!"
                    self._queue_outcome_prompt("Transmuted Offering!", [msg], kind="outcome")
                    return [AudioEvent("sfx", "gold_coins", loop=False), LogEvent(msg, "loot")]
                if r <= 82:
                    ov_w2: list[Item] = []
                    _, _, o1 = add_consumable_to_player(self.data, p, "potions_of_strength", 1)
                    _, _, o2 = add_consumable_to_player(self.data, p, "town_portals", 1)
                    ov_w2.extend(o1)
                    ov_w2.extend(o2)
                    msg = f"The well swallows your {sac.name} and yields a Potion of Strength and a Scroll of Wyrd Reprieve!"
                    self._queue_outcome_prompt("Alchemical Exchange!", [msg], kind="outcome")
                    evs_w2: list[LogEvent | AudioEvent | CombatFxEvent] = [
                        AudioEvent("sfx", "cube_chime", loop=False),
                        LogEvent(msg, "loot"),
                    ]
                    if ov_w2:
                        evs_w2.extend(self.drop_items_to_floor_satchel(ov_w2, open_tray=False))
                    return evs_w2
                lead = LogEvent(f"The well rejects your {sac.name} with a guttural roar — a guardian claws out from the dark!", "warning")
                return [lead] + self._start_encounter("regular", bonus_chest=True, allow_stealth=False)

            return [LogEvent("You step away from the well.", "info")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _prompt_black_mirror(self, tag: str) -> None:
        """Depth 5+ Obsidian Black Mirror: gaze deeply (clarity / fight your mirror-twin / drain) or shatter it."""
        assert self.player is not None and self.floor is not None
        prompt = PendingPrompt(
            kind="black_mirror",
            title="Obsidian Black Mirror",
            body=(
                "A tall gothic-arched mirror of volcanic obsidian stands framed in thorned blackened iron. "
                "Your reflection stares back from the glossy glass — half a heartbeat out of sync with your own breathing."
            ),
            options=[
                PromptOption("gaze", "Gaze Deeply into Your Reflection"),
                PromptOption("shatter", "Shatter the Obsidian Glass"),
                PromptOption("leave", "Turn away from the mirror"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True},
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None and self.floor is not None
            p = self.player
            lvl = self.floor.level
            self._clear_prompt(GameMode.EXPLORING)
            if choice == "leave" or choice == "cancel":
                return [LogEvent("You avert your eyes from the unsettling Black Mirror.", "info")]

            if tag not in p.discovered_interactives:
                p.discovered_interactives.append(tag)

            if choice == "gaze":
                r = self.rng.randint(1, 100)
                if r <= 40:
                    xp_gain = max(110, lvl * 115)
                    aug_pts, lvl_logs = apply_xp_and_level_up(self.data, p, xp_gain, 0, self.rng)
                    p.quantum_units = p.maximum_quantum_units
                    if aug_pts > 0:
                        self._queue_augmentation(aug_pts)
                    msg = f"Clarity of Self! Your reflection nods in grim resolve before fading — +{xp_gain} XP and Quantum Units refilled ({p.maximum_quantum_units})!"
                    self._queue_outcome_prompt("Clarity of the Black Mirror", [msg], kind="cube_outcome")
                    return [AudioEvent("sfx", "cube_chime", loop=False), LogEvent(msg, "quantum")] + lvl_logs
                if r <= 75:
                    lead = LogEvent("YOUR REFLECTION GRINS AND STEPS OUT OF THE OBSIDIAN GLASS!", "warning")
                    evs = [lead] + self._start_encounter("regular", monster_id="Doppelganger", bonus_chest=True, allow_stealth=False)
                    # Pre-shift the spawned Doppelganger immediately into the hero's exact mirror image!
                    if self.active_monster is not None and self.active_monster.is_doppelganger:
                        self.active_monster.mimic_form = {"kind": "player", "id": "hero", "label": p.name}
                        self.active_monster.last_mimic_key = "player:hero"
                    return evs
                # Shadow Drain (WIS save)
                saved = (self.rng.d20() + p.wisdom_modifier) >= 13
                if saved:
                    dmg = self.rng.randint(2, 6)
                    if p.hit_points > 1:
                        p.hit_points = max(1, p.hit_points - dmg)
                    msg = f"Cold dread claws at your mind, but your will holds! You wrench free with only {dmg} psychic shock."
                    self._queue_outcome_prompt("Shadow Dread Resisted", [msg], kind="cube_outcome")
                    return [AudioEvent("sfx", "spell_mind", loop=False), LogEvent(msg, "warning")]
                qu_lost = max(1, p.quantum_units // 2) if p.quantum_units > 0 else 0
                p.quantum_units = max(0, p.quantum_units - qu_lost)
                stat_evs = self._adjust_random_ability(-1)
                msg = f"The black glass drinks your shadow! Lost {qu_lost} QU."
                lines = [msg] + [e.text for e in stat_evs if isinstance(e, LogEvent)]
                self._queue_outcome_prompt("Shadow Drain!", lines, kind="cube_outcome")
                return [AudioEvent("sfx", "status_necrotic", loop=False), LogEvent(msg, "status")] + stat_evs

            # Shatter the glass
            saved = (self.rng.d20() + p.dexterity_modifier) >= 12
            dmg = max(1, self.rng.roll(2, 4) // (2 if saved else 1))
            if p.hit_points > 1:
                p.hit_points = max(1, p.hit_points - dmg)
            if self.rng.chance(0.50):
                gold = self.rng.randint(55, 95) * max(1, lvl)
                p.gold += gold
                msg = f"Obsidian shards explode outward (-{dmg} HP), exposing a velvet niche behind the frame holding {gold} Gold Pieces!"
                self._queue_outcome_prompt("Hidden Stash Behind the Glass!", [msg], kind="outcome")
                return [AudioEvent("sfx", "chest_trap", loop=False), AudioEvent("sfx", "gold_coins", loop=False), LogEvent(msg, "loot")]
            lead = LogEvent(f"The obsidian explodes (-{dmg} HP) and unleashes a bound Wraith from the shattered frame!", "warning")
            return [AudioEvent("sfx", "chest_trap", loop=False), lead] + self._start_encounter("regular", monster_id="Wraith", bonus_chest=True, allow_stealth=False)

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    @staticmethod
    def _item_enchant_tier(item: Item) -> int:
        parts = item.name.rsplit(" +", 1)
        if len(parts) == 2 and parts[1].isdigit():
            return int(parts[1])
        return 0

    @classmethod
    def _enchant_equipped_item(cls, item: Item) -> None:
        """Permanently temper/enchant an equipped Weapon, Armor, or Shield by +1."""
        tier = cls._item_enchant_tier(item)
        base_name = item.name.rsplit(" +", 1)[0] if tier > 0 else item.name
        item.name = f"{base_name} +{tier + 1}"
        if item.item_type == "Weapons":
            item.damage_bonus += 1
            item.to_hit_bonus += 1
        elif item.item_type == "Armor":
            item.armor_bonus += 1
        elif item.item_type in ("Shields", "Boots"):
            item.ac += 1
        if item.sell_price > 0:
            item.sell_price = int(round(item.sell_price * 1.25)) + 15

    def _prompt_runic_forge(self, tag: str) -> None:
        """Depth 5+ Ancient Dwarven Runic Forge: guaranteed +1 gear temper at a real HP + QU blood-price."""
        assert self.player is not None and self.floor is not None
        p = self.player
        lvl = self.floor.level
        hp_cost = max(4, round(p.maximum_hit_points * 0.25))
        qu_cost = min(3, max(1, lvl // 3))
        can_pay = (p.hit_points > hp_cost) and (p.quantum_units >= qu_cost)

        can_wpn = can_pay and (p.wielded_weapon.name != "Bare Fists") and (self._item_enchant_tier(p.wielded_weapon) < 5)
        can_arm = can_pay and (max(p.armor.armor_bonus, self._item_enchant_tier(p.armor)) < 5)
        can_shd = can_pay and (p.shield.name != "No Shield") and (self._item_enchant_tier(p.shield) < 5)

        cost_txt = f"Costs {hp_cost} HP & {qu_cost} QU"
        prompt = PendingPrompt(
            kind="runic_forge",
            title="Ancient Runic Forge",
            body=(
                "A massive battle-scarred dwarven anvil glows with smoldering amber-cyan runes beside a banked coal hearth. "
                "Its ancient runes demand a toll of mortal vigor and Wyrdness, but will permanently temper one piece of equipped war-gear by +1.\n\n"
                f"Required Toll: {hp_cost} HP & {qu_cost} QU  (You have {p.hit_points}/{p.maximum_hit_points} HP, {p.quantum_units} QU)"
            ),
            options=[
                PromptOption("weapon", f"Temper {p.wielded_weapon.name} (+1 Weapon) — {cost_txt}", enabled=can_wpn),
                PromptOption("armor", f"Reinforce {p.armor.name} (+1 Armor) — {cost_txt}", enabled=can_arm),
                PromptOption("shield", f"Reinforce {p.shield.name} (+1 Shield) — {cost_txt}", enabled=can_shd),
                PromptOption("leave", "Leave the anvil cold"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True},
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None
            self._clear_prompt(GameMode.EXPLORING)
            if choice not in ("weapon", "armor", "shield") or not can_pay:
                return [LogEvent("You leave the ancient dwarven anvil to its smoldering embers.", "info")]

            if tag not in p.discovered_interactives:
                p.discovered_interactives.append(tag)
            p.hit_points -= hp_cost
            p.quantum_units -= qu_cost
            if choice == "weapon" and can_wpn:
                self._enchant_equipped_item(p.wielded_weapon)
                item_lbl = p.wielded_weapon.summary()
            elif choice == "armor" and can_arm:
                self._enchant_equipped_item(p.armor)
                item_lbl = p.armor.summary()
            elif choice == "shield" and can_shd:
                self._enchant_equipped_item(p.shield)
                item_lbl = p.shield.summary()
            else:
                return []

            msg = (
                f"Dwarven runes flare white-hot, drinking your vigor and Wyrdness (-{hp_cost} HP, -{qu_cost} QU) "
                f"to temper your gear permanently into {item_lbl}! (AC: {p.armor_class})"
            )
            self._queue_outcome_prompt("Runic Tempering Complete!", [msg], kind="cube_outcome")
            return [AudioEvent("sfx", "armor_metal", loop=False), AudioEvent("sfx", "spell_buff", loop=False), LogEvent(msg, "loot")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _trigger_pit(self, floor: DungeonFloor, *, safe_edge: bool = False) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Handle stepping onto a dungeon pit edge (DEX/INT save to avoid tumbling in, or optional descent)."""
        assert self.player is not None
        p = self.player
        check = 20 if safe_edge else (self.rng.d20() + p.dexterity_modifier + p.intelligence_modifier)
        if check > 9:
            arch_key = pit_archetype_for_floor(floor.level, p.world_seed)
            acfg = PIT_ARCHETYPES[arch_key]
            prompt = PendingPrompt(
                kind="pit",
                title=f"Yawning Chasm — {acfg['name']}",
                body=(
                    f"{acfg['rim_clue']}\n\n"
                    "You catch your footing at the crumbling rim. Sliding down the rope means delving blind without "
                    "your automap against deadlier foes — yet rich forgotten hoards and ancient curiosities lie below."
                ),
                options=[
                    PromptOption("d", "Anchor your rope and slide into the pit"),
                    PromptOption("s", "Step back from the chasm"),
                ],
                allow_cancel=True,
                context={"pointer_menu": True},
            )

            def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                self._clear_prompt(GameMode.EXPLORING)
                if choice not in ("d", "y"):
                    return [LogEvent("You step back from the pit's edge.", "info")]
                return self._enter_pit_now(fell=False)

            self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)
            return []

        return self._enter_pit_now(fell=True)

    def _enter_pit_now(self, *, fell: bool) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Load the current level's Putrid Pit sub-floor, apply fall damage if tumbled, and play pit ambiance."""
        assert self.player is not None
        p = self.player
        p.in_a_pit = True
        pit_floor = self._load_current_floor(update_fov=False)
        p.x, p.y = pit_floor.landmarks["pit_landing"]
        self._update_fov()
        acfg = PIT_ARCHETYPES.get(pit_floor.pit_archetype, {})
        pit_title = acfg.get("name", "the Pit")
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [AudioEvent("music", "pit", loop=True)]
        if fell:
            rap_tag = f"level {p.dungeon_level} pit rappelled"
            if rap_tag in p.discovered_interactives:
                p.discovered_interactives.remove(rap_tag)
            # Brutal OSR pit fall damage: 2d6+1 on Depth 1, scaling steeply by depth!
            dmg = max(5, self.rng.roll(max(2, p.dungeon_level + 1), 6) + p.dungeon_level)
            p.hit_points -= dmg
            if p.invulnerable and p.hit_points <= 0:
                p.hit_points = 1
            fall_line = (
                f"The crumbling stonework gives way! You plummet hard into {pit_title} for {dmg} crushing damage!"
            )
            events.append(AudioEvent("sfx", "pit_fall", loop=False))
            events.append(LogEvent(fall_line, "damage"))
            events.append(CombatFxEvent("damage", "player", dmg, (220, 60, 60), f"FALL -{dmg}"))
            if p.hit_points <= 0:
                events.extend(self._begin_death_saves())
                return events
            self._queue_outcome_prompt(
                f"Plummeted into {pit_title}!",
                [
                    fall_line,
                    "",
                    acfg.get("corridor_phrase", "Stifling darkness closes around you."),
                    "",
                    f"Remaining Health: {p.hit_points} / {p.maximum_hit_points} HP. Your automap is useless here, "
                    "and without a secured rope any desperate climb back up the slick shaft will be treacherous. "
                    "Seek the Hoard — or find the Rusted Iron Cage Elevator to escape!",
                ],
                kind="outcome",
            )
        else:
            rap_tag = f"level {p.dungeon_level} pit rappelled"
            if rap_tag not in p.discovered_interactives:
                p.discovered_interactives.append(rap_tag)
            events.append(AudioEvent("sfx", "pit_rappel", loop=False))
            events.append(
                LogEvent(
                    f"You anchor the hemp line and slide fast down into {pit_title}. Your map is useless here — "
                    "your knotted line hangs overhead for one desperate climb back up if you need to bail out.",
                    "lore",
                )
            )
        return events

    def _prompt_pit_rope_climb(self, floor: DungeonFloor) -> None:
        """One-time hard shaft climb bailout at the pit landing (DC 14 on rappelled rope, DC 16 unroped free-climb)."""
        assert self.player is not None
        p = self.player
        rappelled = f"level {floor.level} pit rappelled" in p.discovered_interactives
        climb_dc = 14 if rappelled else 16
        best_stat = max(p.strength, p.dexterity)
        gut = self._stat_gut_feeling(best_stat, aspect="climb")

        if rappelled:
            prompt_title = "Pit Shaft — One-Time Rope Climb"
            climb_label = "Attempt the Rope Climb (One-Time Bailout)"
            body = (
                "Your knotted hemp rope still dangles from a crumbling stone anchor high overhead. "
                "The stonework is slick with seepage and the anchor groans under tension — you will only get "
                "ONE chance to haul yourself back out before the rope frays and snaps.\n\n"
                f"{gut}"
            )
        else:
            prompt_title = "Pit Shaft — Desperate Free-Climb"
            climb_label = "Attempt to Scale the Slick Shaft (One-Time Bailout)"
            body = (
                "Far overhead, a jagged lip of dungeon stonework frames the mouth of the shaft. "
                "You fell in without tying off a rope — you have ONE treacherous chance to claw your way "
                "up the slime-slicked rock ledges before the handholds shear away.\n\n"
                f"{gut}"
            )

        prompt = PendingPrompt(
            kind="pit_rope",
            title=prompt_title,
            body=body,
            options=[
                PromptOption("climb", climb_label),
                PromptOption("stay", "Stay in the pit and hunt the hoard"),
            ],
            allow_cancel=True,
            context={"pointer_menu": True},
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None
            self._clear_prompt(GameMode.EXPLORING)
            if choice not in ("climb", "c", "y"):
                return [
                    LogEvent(
                        "You leave the dangling rope behind and press deeper into the uncharted dark."
                        if rappelled
                        else "You turn away from the slick shaft and press deeper into the uncharted dark.",
                        "info",
                    )
                ]

            rope_tag = f"level {floor.level} pit rope used"
            if rope_tag not in p.discovered_interactives:
                p.discovered_interactives.append(rope_tag)

            climb_mod = max(p.strength_modifier, p.dexterity_modifier)
            roll = self.rng.d20() + climb_mod
            if roll >= climb_dc:
                return self._exit_pit_now(auto=False, via_rope=True)

            # Failed hard climb: rope snaps / ledges shear away -> painful slip damage + elevator is now ONLY way out!
            slip_dmg = max(4, self.rng.roll(max(2, floor.level), 6))
            p.hit_points -= slip_dmg
            if p.invulnerable and p.hit_points <= 0:
                p.hit_points = 1
            fail_line = (
                f"Halfway up the slime-slicked shaft, the frayed hemp snaps! You slam back onto the pit floor "
                f"for {slip_dmg} bruising damage!"
                if rappelled
                else f"Halfway up the slime-slicked shaft, the wet stone handholds shear away! You slam back onto the pit floor "
                f"for {slip_dmg} bruising damage!"
            )
            evs: list[LogEvent | AudioEvent | CombatFxEvent] = [
                AudioEvent("sfx", "chest_trap", loop=False),
                LogEvent(fail_line, "damage"),
                CombatFxEvent("damage", "player", slip_dmg, (220, 75, 65), f"SLIP -{slip_dmg}"),
            ]
            if p.hit_points <= 0:
                evs.extend(self._begin_death_saves())
                return evs
            self._queue_outcome_prompt(
                "The Rope Snaps!",
                [
                    fail_line,
                    "",
                    f"Remaining Health: {p.hit_points} / {p.maximum_hit_points} HP.",
                    "The severed line coils uselessly at your feet — the shaft can no longer be climbed. "
                    "Only the Rusted Iron Cage Elevator can carry you back up to the main dungeon now!",
                ],
                kind="outcome",
            )
            return evs

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _trigger_elevator(self, floor: DungeonFloor, *, safe_entry: bool = False) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Offer the rusted iron cage elevator back up from a Putrid Pit (or trigger automatic hoist on low INT)."""
        assert self.player is not None
        p = self.player
        if safe_entry or (self.rng.d20() + p.intelligence_modifier >= 9):
            prompt = PendingPrompt(
                kind="elevator",
                title="Rusted Iron Cage Elevator",
                body=(
                    "You feel a slight whirring beneath the flagstones and recognize a "
                    "counterweighted iron cage hoist ascending into the gloom above.\n\n"
                    "Do you wish to ride it back up to the main dungeon level, or stay in the pit?"
                ),
                options=[
                    PromptOption("a", "Ascend back to the main dungeon"),
                    PromptOption("s", "Stay in the pit"),
                ],
                allow_cancel=True,
                context={"pointer_menu": True},
            )

            def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                self._clear_prompt(GameMode.EXPLORING)
                if choice not in ("a", "u"):
                    return [LogEvent("You step clear of the iron cage and remain in the pit.", "info")]
                return self._exit_pit_now(auto=False)

            self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)
            return []

        # Failed DC 9 INT check: preserve original rule (cage snaps shut & draws you upward),
        # but present a clear modal explanation before moving the player back up!
        trap_prompt = PendingPrompt(
            kind="elevator",
            title="The Iron Cage Snaps Shut!",
            body=(
                "You hear a faint mechanical whirring beneath your boots — too late to recognize "
                "the hidden hoist!\n\n"
                "Heavy rusted iron bars slam shut around you. Ancient counterweights groan to life "
                "and begin winching the cage inexorably upward out of the pit."
            ),
            options=[PromptOption("enter", "Continue")],
            allow_cancel=False,
        )

        def _handle_auto(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.EXPLORING)
            return self._exit_pit_now(auto=True)

        self._set_prompt(trap_prompt, _handle_auto, return_mode=GameMode.EXPLORING)
        return []

    def _pit_proximity_exit_tile(self, main_floor: DungeonFloor) -> tuple[int, int]:
        """Choose a safe, walkable, guardian-free tile right beside the pit entrance (never back at level start)."""
        pit_pos = main_floor.landmarks.get("pit")
        if pit_pos is not None:
            px, py = pit_pos
            # Pass 1: clean tile adjacent/near the pit with no other landmark or guardian
            for dist in range(1, 5):
                for dy in range(-dist, dist + 1):
                    for dx in range(-dist, dist + 1):
                        if abs(dx) + abs(dy) != dist:
                            continue
                        nx, ny = px + dx, py + dy
                        if (
                            main_floor.is_walkable(nx, ny)
                            and (nx, ny) != pit_pos
                            and (nx, ny) not in main_floor.guardians
                            and not main_floor.landmark_at(nx, ny)
                        ):
                            return (nx, ny)
            # Pass 2: any walkable non-pit tile within 4 steps (even if a benign landmark is nearby)
            for dist in range(1, 5):
                for dy in range(-dist, dist + 1):
                    for dx in range(-dist, dist + 1):
                        if abs(dx) + abs(dy) != dist:
                            continue
                        nx, ny = px + dx, py + dy
                        if main_floor.is_walkable(nx, ny) and (nx, ny) != pit_pos and (nx, ny) not in main_floor.guardians:
                            return (nx, ny)
            return pit_pos
        return main_floor.landmarks.get("elevator_landing", main_floor.landmarks["staircase"])

    def _elevator_grate_exit_tile(self, main_floor: DungeonFloor) -> tuple[int, int]:
        """Return the concealed Option A iron floor grate tile (~6-14 tiles from pit, guardian-free)."""
        pit_pos = main_floor.landmarks.get("pit")
        start_pos = main_floor.landmarks.get("staircase")
        grate = main_floor.landmarks.get("elevator_landing")
        if (
            grate is not None
            and main_floor.is_walkable(*grate)
            and grate != pit_pos
            and grate != start_pos
            and grate not in main_floor.guardians
        ):
            if pit_pos is None or abs(grate[0] - pit_pos[0]) + abs(grate[1] - pit_pos[1]) >= 5:
                return grate
        # Fallback for legacy saves or cramped floors: pick a safe non-landmark tile 6..14 tiles from the pit
        if pit_pos is not None:
            px, py = pit_pos
            used = set(main_floor.landmarks.values()) | set(main_floor.guardians.keys())
            best: tuple[int, int] | None = None
            best_score = 10_000
            for ty in range(1, main_floor.height - 1):
                for tx in range(1, main_floor.width - 1):
                    if not main_floor.is_walkable(tx, ty) or (tx, ty) in used:
                        continue
                    d = abs(tx - px) + abs(ty - py)
                    if 6 <= d <= 14:
                        sc = abs(d - 10)
                        if sc < best_score:
                            best_score = sc
                            best = (tx, ty)
            if best is not None:
                main_floor.landmarks["elevator_landing"] = best
                return best
        return self._pit_proximity_exit_tile(main_floor)

    def _exit_pit_now(self, *, auto: bool, via_rope: bool = False) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Return from a Putrid Pit (rope -> pit rim; Iron Cage Elevator -> revealed iron floor grate in another wing)."""
        assert self.player is not None
        p = self.player
        p.in_a_pit = False
        main_floor = self._load_current_floor(update_fov=False)
        if via_rope:
            p.x, p.y = self._pit_proximity_exit_tile(main_floor)
            self._update_fov()
            self.current_location_note = self._describe_floor_tile(main_floor, p.x, p.y)
            rappelled = f"level {p.dungeon_level} pit rappelled" in p.discovered_interactives
            msg = (
                "Muscles burning, you haul yourself hand-over-hand out of the shaft and collapse beside the pit rim "
                "as the frayed rope slips into the blackness behind you!"
                if rappelled
                else "Muscles burning, you claw your way up the slime-slicked ledges and haul yourself over the pit rim "
                "as loose stones clatter back into the blackness behind you!"
            )
            return [
                AudioEvent("sfx", "stairs_descend", loop=False),
                LogEvent(msg, "info"),
                AudioEvent("music", "dungeon", loop=True),
            ]
        grate_pos = self._elevator_grate_exit_tile(main_floor)
        p.x, p.y = grate_pos
        grate_tag = f"level {p.dungeon_level} elevator grate revealed"
        if grate_tag not in p.discovered_interactives:
            p.discovered_interactives.append(grate_tag)
        self._update_fov()
        self.current_location_note = self._describe_floor_tile(main_floor, p.x, p.y)
        msg = (
            "The rusted iron cage slams shut and its ancient winch hoists you up through a concealed iron floor grate, which clangs locked beneath your boots!"
            if auto
            else "Counterweights groan and iron gears clank as the cage hoists you up through a concealed iron floor grate in another wing of the dungeon!"
        )
        return [
            AudioEvent("sfx", "elevator_hoist", loop=False),
            LogEvent(msg, "info"),
            AudioEvent("music", "dungeon", loop=True),
        ]

    def _prompt_town_staircase(self) -> None:
        """Offer safe ascent back to the Town of Fieldenberg via a rare ancient surface stairway."""
        assert self.player is not None
        p = self.player
        prompt = PendingPrompt(
            kind="town_staircase",
            title="Ancient Stairway to Fieldenberg",
            body=(
                "A narrow, moss-draped stone stairway climbs straight upward through the cold rock. "
                "A faint draft of pine-scented surface air drifts down from Fieldenberg above.\n\n"
                "Do you wish to ascend safely back to town, or remain in the dungeon?"
            ),
            options=[
                PromptOption("a", "Ascend to the Town of Fieldenberg"),
                PromptOption("i", "Ignore"),
            ],
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            if choice in ("a", "y"):
                from_level = self.floor.level if self.floor is not None else p.dungeon_level
                newly_opened = from_level not in p.unlocked_town_stairways
                if newly_opened:
                    p.unlocked_town_stairways.append(from_level)
                self._clear_prompt(GameMode.TOWN)
                p.in_town = True
                p.in_a_pit = False
                p.town_portal_exists = False
                self.pursuer = None
                side_bldg = self.town.building_by_action(f"side_stairway:{from_level}")
                if side_bldg is not None:
                    self._place_in_town(side_bldg.exit_tile)
                else:
                    crypt = self.town.building_by_action("dungeon")
                    self._place_in_town(crypt.exit_tile if crypt is not None else self.town.spawn_tile)
                flank = "west" if from_level == 1 else "east"
                if newly_opened and side_bldg is not None:
                    msg = (
                        "Pushing aside moss and loose shale at the top of the stairs, you emerge through a formerly hidden "
                        f"stone stairway {flank} of the Black Mountain Crypt! This passage to Depth {from_level} now stands open from Fieldenberg."
                    )
                else:
                    msg = (
                        f"You climb the narrow ancient stairway and emerge {flank} of the Black Mountain Crypt "
                        "into the chill mountain air of Fieldenberg!"
                    )
                return [
                    AudioEvent("sfx", "stairs_descend", loop=False),
                    AudioEvent("music", "town", loop=True),
                    LogEvent(msg, "lore"),
                    *self._expire_shrine_blessing_on_town_return(),
                ]
            self._clear_prompt(GameMode.EXPLORING)
            return [LogEvent("You quietly walk away from the surface stairway and keep exploring.", "info")]

        self._set_prompt(prompt, _handle, return_mode=GameMode.EXPLORING)

    def _apply_heal_event(self) -> list[LogEvent | CombatFxEvent]:
        """Fully restore player HP/QE and cleanse poison and necrotic rot (used by shrines, fountains, and boons)."""
        assert self.player is not None
        p = self.player
        p.clear_afflictions()
        if p.hit_points < p.maximum_hit_points:
            p.hit_points = p.maximum_hit_points
            return [
                LogEvent("A wave of restorative Wyrdness — all afflictions are CURED! and your Hit Points are RESTORED!", "heal"),
                CombatFxEvent("heal", "player", p.maximum_hit_points, (100, 240, 150), "FULL HP"),
            ]
        overage = 6 * p.dungeon_level + 1
        p.hit_points += overage
        return [
            LogEvent(f"Overflowing vitality surges through you — you are HEALED! (+{overage} bonus overage HP)", "heal"),
            CombatFxEvent("heal", "player", overage, (130, 255, 190), f"+{overage} OVERAGE"),
        ]

    def _apply_wyrd_stat_overflow(self, max_cap: int = 22) -> list[LogEvent]:
        """Convert a shrine/fountain +1 stat reward when all 6 attributes are already at `max_cap`."""
        assert self.player is not None
        p = self.player
        hp_gain = 10
        p.maximum_hit_points += hp_gain
        p.hit_points = p.maximum_hit_points
        return [
            LogEvent(
                f"Transcendent Wyrd Overflow! Every attribute already stands at the legendary zenith ({max_cap}) "
                f"— raw vitality surges through your frame! (+{hp_gain} permanent Max HP & full heal!)",
                "quantum",
            )
        ]

    def _adjust_random_ability(self, delta: int, *, max_cap: int = 22) -> list[LogEvent]:
        """Permanently raise or drain one random primary ability score within `[3, max_cap]`."""
        assert self.player is not None
        stats = ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma")
        if delta > 0:
            eligible = [s for s in stats if getattr(self.player, s) < max_cap]
            if not eligible:
                return self._apply_wyrd_stat_overflow(max_cap=max_cap)
            stat = self.rng.choice(eligible)
        else:
            eligible = [s for s in stats if getattr(self.player, s) > 3] or list(stats)
            stat = self.rng.choice(eligible)
        old_v, new_v, con_boost = self.player.apply_ability_delta(stat, delta, max_cap=max_cap)
        if delta > 0:
            if new_v > 20:
                logs = [LogEvent(f"Wyrd transcendence! Your {stat.capitalize()} surges beyond mortal limits! ({old_v} -> {new_v})", "quantum")]
            else:
                logs = [LogEvent(f"Wyrd fortune! Your {stat.capitalize()} INCREASES! ({old_v} -> {new_v})", "quantum")]
        else:
            logs = [LogEvent(f"Foul fortune! Your {stat.capitalize()} DECREASES! ({old_v} -> {new_v})", "warning")]
        if con_boost:
            logs.append(LogEvent("Higher Constitution — your Maximum Hit Points are BOLSTERED!", "heal"))
        return logs

    def _adjust_lowest_ability(self, delta: int, *, max_cap: int = 22) -> list[LogEvent]:
        """Adjust the hero's lowest primary ability score by `delta` (respecting `max_cap`)."""
        assert self.player is not None
        stats = ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma")
        lowest = min(stats, key=lambda s: getattr(self.player, s))
        if delta > 0 and getattr(self.player, lowest) >= max_cap:
            return self._apply_wyrd_stat_overflow(max_cap=max_cap)
        old_v, new_v, con_boost = self.player.apply_ability_delta(lowest, delta, max_cap=max_cap)
        if delta > 0:
            if new_v > 20:
                logs = [LogEvent(f"Wyrd transcendence! Your lowest trait, {lowest.capitalize()}, surges beyond mortal limits! ({old_v} -> {new_v})", "quantum")]
            else:
                logs = [LogEvent(f"Your lowest trait, {lowest.capitalize()}, INCREASES! ({old_v} -> {new_v})", "quantum")]
        else:
            logs = [LogEvent(f"Your lowest trait, {lowest.capitalize()}, DECREASES! ({old_v} -> {new_v})", "warning")]
        if con_boost:
            logs.append(LogEvent("Higher Constitution — your Maximum Hit Points are BOLSTERED!", "heal"))
        return logs

    def _lose_random_item(self) -> list[LogEvent]:
        """Unravel one random pack item or belt consumable as a cursed Quantum/Wyrd penalty."""
        assert self.player is not None
        p = self.player
        non_empty = [cat for cat in PACK_CATEGORIES if p.pack[cat]]
        if non_empty:
            cat = self.rng.choice(non_empty)
            lost = p.pack[cat].pop(self.rng.randint(0, len(p.pack[cat]) - 1))
            p.pack_grid.remove_item_ref(lost)
            sync_legacy_views(p)
            return [LogEvent(f"Quantum instability UNRAVELS! Your {lost.name} vanishes from your pack!", "warning")]
        belt = [
            ("potions_of_healing", "Potion of Healing"),
            ("potions_of_strength", "Potion of Strength"),
            ("antidotes", "Antivenom"),
            ("elixirs", "Clarifying Elixir"),
            ("town_portals", "Scroll of Wyrd Reprieve"),
        ]
        avail = [(a, lbl) for a, lbl in belt if getattr(p, a) > 0]
        if avail:
            a, lbl = self.rng.choice(avail)
            setattr(p, a, getattr(p, a) - 1)
            backfill_belt_from_pack(p, a)
            return [LogEvent(f"A {lbl} CRUMBLES! It turns to dust upon your belt!", "warning")]
        return [LogEvent("Wyrd mist probes your empty pack and fades.", "info")]

    # -----------------------------------------------------------------------
    # Consumables & Anytime Spells (Both Exploration & Combat)
    # -----------------------------------------------------------------------

    def use_belt_slot(self, slot_idx: int) -> StepResult:
        """Activate the exact consumable slotted in Diablo Belt slot `slot_idx` (`0..5`, keys 1-6)."""
        if self.player is None or self.mode not in (GameMode.EXPLORING, GameMode.COMBAT):
            return self._finish([])
        p = self.player
        slots = ensure_belt_slots_len(p)
        if not (0 <= slot_idx < BELT_SLOT_COUNT):
            return self._finish([])
        it = slots[slot_idx]
        if it is None:
            return self._finish([LogEvent(f"Belt slot [{slot_idx + 1}] is empty. Open Gear [I] to slot potions.", "info")])
        attr = BELT_ATTR_BY_ITEM_ID.get(it.id) or BELT_ATTR_BY_ITEM_TYPE.get(it.item_type)
        kind_map = {
            "potions_of_healing": "h",
            "potions_of_strength": "g",
            "antidotes": "v",
            "elixirs": "c",
            "town_portals": "p",
        }
        kind = kind_map.get(attr or "")
        if not kind:
            return self._finish([LogEvent(f"Cannot activate {it.name} from belt.", "warning")])
        return self.use_consumable(kind, slot_idx=slot_idx)

    def use_consumable(self, kind: str, *, slot_idx: int | None = None) -> StepResult:
        """Use a ready belt potion or Scroll of Wyrd Reprieve (NO auto-backfill from pack reserves)."""
        if self.player is None or self.mode not in (GameMode.EXPLORING, GameMode.COMBAT):
            return self._finish([])
        p = self.player
        k = kind.strip().lower()
        in_combat = (self.mode == GameMode.COMBAT)
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []

        def _consume(attr: str) -> bool:
            if slot_idx is not None:
                return consume_belt_slot_at(p, slot_idx) is not None
            consumed, _ = consume_belt_slot(p, attr)
            return consumed

        if k in ("p", "portal", "town_portal"):
            if in_combat:
                return self._finish([LogEvent("You cannot open a Town Portal in the heat of battle!", "warning")])
            if slot_idx is None and belt_consumable_count(p, "town_portals") <= 0:
                return self._finish([LogEvent("You have no Scrolls of Wyrd Reprieve on your belt.", "warning")])
            if not _consume("town_portals"):
                return self._finish([LogEvent("You have no Scrolls of Wyrd Reprieve on your belt.", "warning")])
            p.in_town = True
            p.town_portal_exists = True
            self.mode = GameMode.TOWN
            self._place_in_town(self.town.portal_return_tile)
            self.pending_town_portal_fx = {
                "direction": "to_town",
                "level": p.dungeon_level,
                "in_pit": p.in_a_pit,
                "floor_name": self.floor.name if self.floor is not None else f"Depth {p.dungeon_level}",
                "forced": False,
            }
            events.append(AudioEvent("sfx", "scroll_read", loop=False))
            events.append(AudioEvent("sfx", "portal_warp", loop=False))
            events.append(LogEvent("You read a Scroll of Wyrd Reprieve and step back into Fieldenberg!", "quantum"))
            events.extend(self._expire_shrine_blessing_on_town_return())
            events.append(AudioEvent("music", "town", loop=True))
            return self._finish(events)

        used = False
        if k in ("h", "heal", "healing"):
            if slot_idx is None and belt_consumable_count(p, "potions_of_healing") <= 0:
                return self._finish([LogEvent("You have no Potions of Healing on your belt.", "warning")])
            if p.hit_points >= p.maximum_hit_points:
                return self._finish([LogEvent("Your Hit Points are already full.", "info")])
            if not _consume("potions_of_healing"):
                return self._finish([LogEvent("You have no Potions of Healing on your belt.", "warning")])
            heal = math.ceil(p.maximum_hit_points * 0.66)
            necrotic_cut = p.necrotic
            if necrotic_cut:
                heal = max(1, math.ceil(heal * 0.5))
            before = p.hit_points
            p.hit_points = min(p.maximum_hit_points, p.hit_points + heal)
            gained = p.hit_points - before
            events.append(AudioEvent("sfx", "potion_drink", loop=False))
            suffix = " (halved by necrotic rot!)" if necrotic_cut else "!"
            events.append(LogEvent(f"You drink a Potion of Healing and recover {gained} HP{suffix}", "heal"))
            events.append(CombatFxEvent("heal", "player", gained, (90, 230, 120), f"+{gained} HP"))
            self.pending_hero_aura_fx = {"kind": "potion_heal", "color": (232, 84, 96), "duration": 0.65}
            used = True
        elif k in ("g", "strength"):
            if slot_idx is None and belt_consumable_count(p, "potions_of_strength") <= 0:
                return self._finish([LogEvent("You have no Potions of Strength on your belt.", "warning")])
            if not _consume("potions_of_strength"):
                return self._finish([LogEvent("You have no Potions of Strength on your belt.", "warning")])
            p.potion_of_strength_effect = True
            p.potion_of_strength_uses = -1
            necrotic_note = ""
            if p.hit_points < p.maximum_hit_points:
                if p.necrotic:
                    missing = p.maximum_hit_points - p.hit_points
                    gained = max(1, math.ceil(missing * 0.5))
                    p.hit_points = min(p.maximum_hit_points, p.hit_points + gained)
                    necrotic_note = f" (+{gained} HP, halved by necrotic rot!)"
                else:
                    p.hit_points = p.maximum_hit_points
            events.append(AudioEvent("sfx", "potion_drink", loop=False))
            events.append(LogEvent(f"Giant strength surges through your arms (1.33x melee damage)!{necrotic_note}", "quantum"))
            events.append(CombatFxEvent("spell", "player", 0, (240, 150, 70), "STR POTION"))
            self.pending_hero_aura_fx = {"kind": "potion_strength", "color": (246, 178, 64), "duration": 0.72}
            used = True
        elif k in ("v", "antidote", "antivenom"):
            if slot_idx is None and belt_consumable_count(p, "antidotes") <= 0:
                return self._finish([LogEvent("You have no Antivenom on your belt.", "warning")])
            if not p.poisoned:
                return self._finish([LogEvent("You are not poisoned.", "info")])
            if not _consume("antidotes"):
                return self._finish([LogEvent("You have no Antivenom on your belt.", "warning")])
            p.clear_poison()
            events.append(AudioEvent("sfx", "potion_drink", loop=False))
            events.append(LogEvent("The Antivenom neutralizes the poison in your veins!", "heal"))
            self.pending_hero_aura_fx = {"kind": "potion_antidote", "color": (86, 224, 134), "duration": 0.65}
            used = True
        elif k in ("c", "elixir"):
            if slot_idx is None and belt_consumable_count(p, "elixirs") <= 0:
                return self._finish([LogEvent("You have no Clarifying Elixirs on your belt.", "warning")])
            if not p.necrotic:
                return self._finish([LogEvent("You are not afflicted by necrosis.", "info")])
            if not _consume("elixirs"):
                return self._finish([LogEvent("You have no Clarifying Elixirs on your belt.", "warning")])
            p.clear_necrosis()
            events.append(AudioEvent("sfx", "potion_drink", loop=False))
            events.append(LogEvent("The Clarifying Elixir banishes the necrotic rot!", "heal"))
            self.pending_hero_aura_fx = {"kind": "potion_elixir", "color": (176, 114, 248), "duration": 0.65}
            used = True

        if not used:
            return self._finish([LogEvent(f"Unknown consumable: {kind}", "warning")])

        if in_combat:
            events.extend(self._finish_player_combat_turn())
            if self.mode == GameMode.COMBAT:
                self._record_combat_ticker(events)
        else:
            for cat, msg in p.apply_end_of_turn_ticks(in_combat=False):
                events.append(LogEvent(msg, cat))
            if p.hit_points <= 0:
                events.extend(self._begin_death_saves())
        return self._finish(events)

    def cast_spell(self, spell_id: str) -> StepResult:
        """Cast any Quantum Wyrdness spell (anytime utility or combat attack)."""
        if self.player is None or self.mode not in (GameMode.EXPLORING, GameMode.COMBAT):
            return self._finish([])
        p = self.player
        monster = self.active_monster if self.mode == GameMode.COMBAT else None
        res = cast_player_spell(self.data, p, monster, spell_id, self.rng)
        events: list[LogEvent | AudioEvent | CombatFxEvent] = list(res.events)

        if not res.consumed_turn:
            return self._finish(events)

        high_stakes_fail = res.failed and res.failure_kind in ("fizzle", "immune", "unaffected")
        fail_title = (
            "SPELL FIZZLED!" if res.failure_kind == "fizzle"
            else "IMMUNE!" if res.failure_kind == "immune"
            else "NO EFFECT!"
        )
        fail_body = "\n".join(e.text for e in res.events if isinstance(e, LogEvent))

        if self.mode == GameMode.EXPLORING:
            for cat, msg in p.apply_end_of_turn_ticks(in_combat=False):
                events.append(LogEvent(msg, cat))
            if p.hit_points <= 0:
                events.extend(self._begin_death_saves())
            elif high_stakes_fail and fail_body:
                prompt = PendingPrompt(
                    kind="combat_beat",
                    title=fail_title,
                    body=fail_body,
                    options=[PromptOption("enter", "Continue")],
                    allow_cancel=False,
                    context={"dock": "bottom", "danger": True, "affliction_theme": "spell_fail"},
                )

                def _dismiss_explore_fail(_c: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                    self._clear_prompt(GameMode.EXPLORING)
                    return []

                self._set_prompt(prompt, _dismiss_explore_fail, return_mode=GameMode.EXPLORING)
            return self._finish(events)

        # In combat:
        assert monster is not None
        if res.banished_or_erased:
            if monster.id == "CrimsonGhost":
                monster.hit_points = max(1, int(monster.max_hit_points * 0.10))
                if self._check_crimson_ghost_threshold(events):
                    return self._finish(events)
            spell_exit_styles = {
                "banish": "banish_rift",
                "turn_undead": "flee_terror",
                "fear": "flee_terror",
                "gravity_well": "gravity_crush",
                "quantum_disentangle": "quantum_disentangle",
                "quantum_petrifaction": "petrify_crumble",
            }
            events.extend(
                self._resolve_combat_victory(
                    grant_loot=False,
                    exit_style=spell_exit_styles.get(spell_id),
                )
            )
            return self._finish(events)

        if res.damage > 0:
            monster.reduce_health(res.damage)
        if self._check_crimson_ghost_threshold(events):
            return self._finish(events)
        if monster.is_dead:
            events.extend(self._resolve_combat_victory(grant_loot=True))
            return self._finish(events)

        if high_stakes_fail and fail_body:
            # Pause cleanly on Nat-1 focus collapse or Immunity/Unaffected so the player sees why
            # their spell & QU failed before allies strike and the monster retaliates.
            self.last_combat_summary.clear()
            prompt = PendingPrompt(
                kind="combat_beat",
                title=fail_title,
                body=fail_body,
                options=[PromptOption("enter", "Continue")],
                allow_cancel=False,
                context={
                    "dock": "bottom",
                    "danger": True,
                    "affliction_theme": "spell_fail",
                    "monster_sprite_id": monster.id,
                    "monster_is_bounty": bool(monster.bounty_id),
                    "monster_mimic": getattr(monster, "mimic_form", None),
                },
            )

            def _continue_after_spell_fail(_c: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                self._clear_prompt(GameMode.COMBAT)
                turn_evs = self._finish_player_combat_turn()
                if self.mode == GameMode.COMBAT:
                    self._record_combat_ticker(turn_evs)
                return turn_evs

            self._set_prompt(prompt, _continue_after_spell_fail, return_mode=GameMode.COMBAT)
            return self._finish(events)

        events.extend(self._finish_player_combat_turn())
        if self.mode == GameMode.COMBAT:
            self._record_combat_ticker(events)
        return self._finish(events)

    # -----------------------------------------------------------------------
    # Perilous Two-Watch OSR Dungeon Camp (4h = 50% -> optional 8h = 100%)
    # -----------------------------------------------------------------------

    _CAMP_WATCH_SPECS: dict[str, tuple[str, int, bool, int, str]] = {
        # keeper_id -> (display_name, ambush_mod_pct, blocks_surprise_ac, bonus_qu, short_perk)
        "solo": ("Unwatched (Solo)", 0, False, 0, "No sentry • sleeping unwatched (-2 AC if ambushed)"),
        "sikira": ("Si'Kira", -12, False, 0, "-12% ambush (darkvision scout)"),
        "magnus": ("Magnus", -6, True, 0, "-6% ambush • blocks -2 AC surprise"),
        "torbron": ("Tor'Bron", -6, True, 0, "-6% ambush • blocks -2 AC surprise"),
        "vozzbozz": ("VozzBozz", -8, False, 1, "-8% ambush • +1 QU if watch safe"),
    }

    _CAMP_BANTER: dict[str, tuple[str, ...]] = {
        "sikira": (
            "\"Keep the flame low,\" Si'Kira whispers, peering past the archway. \"Light travels farther down wet stone than you think.\"",
            "\"You sleep. My eyes were bred for tunnels blacker than this,\" Si'Kira murmurs, Elven blade drawn at the dark mouth.",
            "Si'Kira tightens her cloak-clasp and checks your boot-laces before taking the arch. \"My kin fled these black passes. I did not.\"",
        ),
        "magnus": (
            "\"Keep yer hand near the hilt, friend. Stone echoes strangely this deep,\" Magnus grunts, axe resting ready at the archway.",
            "By low firelight, Magnus scores another fine tally-notch along his inner shield-rim. \"One mark for every dwarven hall the dark took. Sleep easy.\"",
            "\"Never ask a greybeard how he kens the lock-wards of Sauengard so well,\" Magnus mutters toward the dark. \"Folk do not learn a fortress's hinges from the outside.\"",
        ),
        "torbron": (
            "\"Let something step out of that dark,\" Tor'Bron growls, greatsword lifted at the archway threshold. \"I welcome the warmth.\"",
            "\"Rest while the embers last. I hate quiet stone rooms — give me wind, pine smoke, and clear steel,\" Tor'Bron mutters, eyes never leaving the dark.",
            "Tor'Bron tests his blade edge with a scarred thumb. \"Anya used to say I laughed loudest when the winter grew worst. Sleep — I shall keep the dark back.\"",
        ),
        "vozzbozz": (
            "\"I have drawn a salt-and-ash sigil across the threshold,\" VozzBozz murmurs. \"If wyrd-things cross it, the sparks will hiss.\"",
            "\"Breathe slow by the hearth, friend—the Wyrdness mends fastest when iron is still,\" VozzBozz says softly.",
            "By the dying coals, VozzBozz slowly turns the cracked bronze-and-onyx medallion at his throat, gazing north into the black tunnel without a word.",
        ),
        "solo": (
            "With no sentry at the archway, you curl beside the embers with steel at arm's reach, sleeping light against the dark.",
            "Unwatched, you rest beside the low coals while woodsmoke curls toward the dark tunnel mouth behind your back.",
        ),
    }

    def can_camp_here(self) -> tuple[bool, str]:
        """Return `(True, "")` if the hero may pitch a dungeon camp right now, else `(False, reason)`."""
        from sauengard.core.inventory import camp_kit_count

        if self.player is None:
            return (False, "No active hero.")
        p = self.player
        if p.in_town or self.floor is None:
            return (False, "You are safely in Fieldenberg—rest at The Slumbering Bear Inn instead.")
        if self.mode != GameMode.EXPLORING or self.active_monster is not None:
            return (False, "You cannot pitch camp during active combat or an encounter!")
        if p.poisoned or p.necrotic:
            aff = "venom and necrotic rot" if (p.poisoned and p.necrotic) else ("venom" if p.poisoned else "necrotic rot")
            return (False, f"You cannot sleep off {aff}—purge the affliction before making camp.")
        if camp_kit_count(p) <= 0:
            return (
                False,
                "You have no Camp Kit (2×1 bedroll & dry kindling). Restock at Oswin's Cart or The Slumbering Bear in Fieldenberg.",
            )
        return (True, "")

    def _eligible_watch_keepers(self) -> list[tuple[str, str, str]]:
        """Return available watch-keeper choices `(keeper_id, label, short_perk)` for the current party."""
        assert self.player is not None
        p = self.player
        opts: list[tuple[str, str, str]] = []
        active_by_id = {a.id: a for a in p.active_allies() if a.hit_points > 0 and not a.retreating}
        for aid in ("sikira", "magnus", "torbron", "vozzbozz"):
            if aid in active_by_id:
                disp, _mod, _blk, _bqu, perk = self._CAMP_WATCH_SPECS[aid]
                opts.append((aid, disp, perk))
        disp, _mod, _blk, _bqu, perk = self._CAMP_WATCH_SPECS["solo"]
        opts.append(("solo", disp, perk))
        return opts

    def assess_camp_site(self, watch_keeper: str = "solo", *, watch_num: int = 1) -> dict[str, Any]:
        """Compute exact OSR per-watch ambush odds & atmospheric context for the hero's current dungeon tile."""
        assert self.player is not None and self.floor is not None
        p = self.player
        fl = self.floor

        # Count open cardinal exits around the hero to reward scouting tucked-away alcoves!
        exits = 0
        for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
            if fl.is_walkable(p.x + dx, p.y + dy):
                exits += 1
        if exits <= 1:
            site_label = "Sheltered Dead-End Alcove"
            site_base = 22
        elif exits == 2:
            site_label = "Narrow Corridor / Corner"
            site_base = 32
        else:
            site_label = "Exposed Open Chamber"
            site_base = 44

        depth_mod = min(25, int(round(max(0, p.dungeon_level - 1) * 1.5)))
        prior_camps = int(p.floor_camps_used.get(fl.floor_key, 0))
        # During Watch II of the SAME fire, `prior_camps` was already incremented when Watch I lit!
        effective_prior = max(0, prior_camps - 1) if watch_num >= 2 else prior_camps
        smoke_mod = effective_prior * 15
        watch2_mod = 6 if watch_num >= 2 else 0

        active_ids = {a.id for a in p.active_allies() if a.hit_points > 0 and not a.retreating}
        keeper = watch_keeper if (watch_keeper == "solo" or watch_keeper in active_ids) else "solo"
        k_name, watch_mod, blocks_surprise_ac, bonus_qu, k_perk = self._CAMP_WATCH_SPECS[keeper]

        # Grounded Stealth Camp Concealment: Stealth >= 2 modestly masks camp traces (-4%..max -10%),
        # while the 15% floor guarantees dungeon camping always carries genuine OSR peril.
        stealth_mod = -min(10, int(p.stealth) * 2) if int(p.stealth) >= 2 else 0

        raw_pct = site_base + depth_mod + smoke_mod + watch2_mod + watch_mod + stealth_mod
        ambush_pct = max(15, min(85, raw_pct))

        if ambush_pct <= 24:
            risk_tier = "MODERATE"
        elif ambush_pct <= 40:
            risk_tier = "HIGH"
        elif ambush_pct <= 58:
            risk_tier = "PERILOUS"
        else:
            risk_tier = "EXTREME"

        # Match the campfire chamber's walls, arches, and flagstones to the EXACT current dungeon level & biome!
        biome_id, _ = self.data.biome_for_floor(p.dungeon_level, in_pit=bool(p.in_a_pit or fl.is_pit))
        if p.in_a_pit or fl.is_pit or biome_id == "pit":
            backdrop_key = "camp_deep_realms"
            biome_tint = "pit"
        elif p.dungeon_level == 1 and biome_id == "catacombs":
            backdrop_key = "camp_telengard_l1"
            biome_tint = ""
        elif biome_id == "catacombs":
            backdrop_key = "camp_catacombs"
            biome_tint = ""
        elif biome_id == "dwarf_tunnels":
            backdrop_key = "camp_dwarf_tunnels"
            biome_tint = ""
        elif biome_id == "deep_realms":
            backdrop_key = "camp_deep_realms"
            biome_tint = ""
        else:
            backdrop_key = "camp_granite_obsidian"
            biome_tint = biome_id

        banter_pool = self._CAMP_BANTER.get(keeper, self._CAMP_BANTER["solo"])
        banter_idx = (p.x * 7 + p.y * 13 + p.dungeon_level + watch_num) % len(banter_pool)

        return {
            "site_label": site_label,
            "exits": exits,
            "site_base": site_base,
            "depth_mod": depth_mod,
            "prior_camps": effective_prior,
            "smoke_mod": smoke_mod,
            "watch2_mod": watch2_mod,
            "watch_keeper": keeper,
            "watch_name": k_name,
            "watch_mod": watch_mod,
            "stealth_mod": stealth_mod,
            "watch_perk": k_perk,
            "blocks_surprise_ac": blocks_surprise_ac,
            "bonus_qu": bonus_qu,
            "ambush_pct": ambush_pct,
            "risk_tier": risk_tier,
            "backdrop_key": backdrop_key,
            "biome_id": biome_id,
            "biome_tint": biome_tint,
            "banter": banter_pool[banter_idx],
            "watch_num": watch_num,
        }

    def _pick_camp_ambusher_id(self) -> str:
        """Select a level-appropriate roaming predator drawn to the hero's campfire (never a fixed story boss)."""
        assert self.player is not None
        p = self.player
        d = max(1, int(p.dungeon_level))
        # Use standard roaming monster table for current depth (level-gated, never unique story bosses)
        excluded_bosses = {
            "WickedQueenJannbrielle",
            "QueenJannbrielle",
            "CrimsonGhost",
            "TheDeafOne",
            "SkeletonKing",
            "SpecterKing",
            "MorbidKing",
            "ZombieProphet",
            "AshAutokrator",
        }
        candidates: list[str] = []
        for mid, raw in self.data.monsters.items():
            if raw.get("is_boss") or raw.get("boss_kind") or mid in excluded_bosses:
                continue
            min_lv = int(raw.get("minimum_level", raw.get("level", 1)))
            max_lv = int(raw.get("maximum_level", min_lv + 4))
            if min_lv <= d <= max(max_lv, min_lv + 3):
                candidates.append(mid)
        if not candidates:
            # Fallback to any non-boss monster closest to current depth
            pool = [
                (abs(int(raw.get("level", 1)) - d), mid)
                for mid, raw in self.data.monsters.items()
                if not raw.get("is_boss") and not raw.get("boss_kind") and mid not in excluded_bosses
            ]
            pool.sort(key=lambda pair: pair[0])
            candidates = [mid for _dist, mid in pool[:6]] or ["Goblin"]
        return self.rng.choice(candidates)

    def _apply_camp_recovery(self, fraction: float, *, bonus_qu: int = 0) -> tuple[int, int, int]:
        """Restore `fraction` of Max HP, Max QU, and active companion Max HP (rallying retreating allies)."""
        assert self.player is not None
        p = self.player
        hp_before = p.hit_points
        qu_before = p.quantum_units
        if fraction >= 0.99:
            p.hit_points = p.maximum_hit_points
            p.quantum_units = p.maximum_quantum_units
        else:
            hp_gain = max(1, int(round(p.maximum_hit_points * fraction)))
            qu_gain = max(1, int(round(p.maximum_quantum_units * fraction))) if p.maximum_quantum_units > 0 else 0
            p.hit_points = min(p.maximum_hit_points, p.hit_points + hp_gain)
            p.quantum_units = min(p.maximum_quantum_units, p.quantum_units + qu_gain)
        if bonus_qu > 0:
            p.quantum_units = min(p.maximum_quantum_units, p.quantum_units + bonus_qu)

        allies_healed = 0
        for ally in p.active_allies():
            if fraction >= 0.99:
                ally.heal_full_and_rally()
                allies_healed += 1
            else:
                ag = max(1, int(round(ally.maximum_hit_points * fraction)))
                ally.hit_points = min(ally.maximum_hit_points, ally.hit_points + ag)
                ally.retreating = False
                allies_healed += 1
        return (p.hit_points - hp_before, p.quantum_units - qu_before, allies_healed)

    def open_camp_prompt(self, watch_keeper: str | None = None) -> StepResult:
        """Open the large atmospheric Dungeon Camp Diorama for two-watch OSR resting (4h -> optional 8h)."""
        from sauengard.core.inventory import camp_kit_count, consume_camp_kit

        ok, reason = self.can_camp_here()
        if not ok:
            return self._finish([LogEvent(reason, "warning")])

        assert self.player is not None and self.floor is not None
        p = self.player
        fl = self.floor
        watch_opts = self._eligible_watch_keepers()
        default_keeper = watch_opts[0][0] if watch_opts else "solo"
        state: dict[str, Any] = {
            "phase": "setup",  # "setup" | "watch1_safe" | "watch2_safe" | "ambush"
            "watch_keeper": watch_keeper if watch_keeper in {w[0] for w in watch_opts} else default_keeper,
            "watch_num": 1,
            "watch1_roll": None,
            "watch2_roll": None,
            "ambush_monster_id": "",
            "ambush_monster_name": "",
            "ambush_watch_num": 0,
            "ambush_caught_unawares": False,
            "ambush_watch_note": "",
            "status_note": "",
        }

        def _build_and_set_prompt() -> None:
            phase = str(state["phase"])
            w_num = 2 if phase == "watch1_safe" else int(state["watch_num"])
            assess = self.assess_camp_site(str(state["watch_keeper"]), watch_num=w_num)
            kits_left = camp_kit_count(p)

            if phase == "setup":
                title = f"MAKE CAMP — DEPTH {p.dungeon_level} ({assess['site_label'].upper()})"
                body = (
                    f"{assess['banter']}\n\n"
                    f"1 Camp Kit lights your fire (Carry: {kits_left}). "
                    f"Watch I (4h) restores 50% HP/QU & allies; if safe, you may risk Watch II (+4h) for 100%."
                )
                opts = [
                    PromptOption(
                        "rest1",
                        f"Light Fire & Take Watch I (4h • {assess['ambush_pct']}% Risk)",
                        enabled=kits_left > 0,
                        detail="Consumes 1 Camp Kit • +50% HP, QU & Allies if safe",
                    ),
                    PromptOption("cancel", "Pack Up & Resume Delve", enabled=True),
                ]
                allow_cancel = True
            elif phase == "watch1_safe":
                title = f"WATCH I COMPLETE — {p.time_of_day_label().upper()} (DAY {p.world_day})"
                body = (
                    f"{state['status_note']}\n"
                    f"Same Camp Kit still burns low: break camp safely now, or risk Watch II (+4h for 100% HP/QU & Allies, "
                    f"{assess['ambush_pct']}% lingering-smoke risk)."
                )
                opts = [
                    PromptOption(
                        "rest2",
                        f"Stoke Fire for Watch II (+4h • {assess['ambush_pct']}% Risk)",
                        enabled=True,
                        detail="Same Camp Kit • Full 100% HP, QU & Allies if safe",
                    ),
                    PromptOption("break_camp", "Break Camp Safely (Keep +50% Recovery)", enabled=True),
                ]
                allow_cancel = False
            elif phase == "watch2_safe":
                title = f"FULL REST COMPLETE — {p.time_of_day_label().upper()} (DAY {p.world_day})"
                body = (
                    f"{state['status_note']}\n\n"
                    "Eight hours pass beneath the vaults undisturbed. You kick ash over the dying coals, "
                    "shoulder your pack, and turn back toward the dark."
                )
                opts = [
                    PromptOption("break_camp", "Break Camp & Resume Delve", enabled=True),
                ]
                allow_cancel = False
            else:
                # phase == "ambush"
                m_name = str(state["ambush_monster_name"] or "Dungeon Prowler")
                title = f"CAMP AMBUSH! — {m_name.upper()} EMERGES FROM THE DARK!"
                body = str(state["status_note"])
                opts = [
                    PromptOption("engage_ambush", f"Draw Steel! (Confront {m_name})", enabled=True),
                ]
                allow_cancel = False

            ctx = {
                "phase": phase,
                "assessment": assess,
                "watch_options": watch_opts,
                "watch_keeper": assess["watch_keeper"],
                "kits_left": kits_left,
                "watch1_roll": state["watch1_roll"],
                "watch2_roll": state["watch2_roll"],
                "ambush_monster_id": state["ambush_monster_id"],
                "ambush_monster_name": state["ambush_monster_name"],
                "backdrop": assess["backdrop_key"],
                "biome_tint": assess.get("biome_tint", ""),
            }
            prompt = PendingPrompt(
                kind="camp_diorama",
                title=title,
                body=body,
                options=opts,
                allow_cancel=allow_cancel,
                context=ctx,
            )
            self._set_prompt(prompt, _handle_camp, return_mode=GameMode.EXPLORING)

        def _handle_camp(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            phase = str(state["phase"])
            if choice.startswith("watch:") and phase in ("setup", "watch1_safe"):
                cand = choice.split(":", 1)[1].strip()
                if cand in {w[0] for w in watch_opts}:
                    state["watch_keeper"] = cand
                    _build_and_set_prompt()
                return [AudioEvent("sfx", "scroll_read", loop=False)]

            if choice in ("cancel", "break_camp"):
                if phase == "ambush":
                    return []
                self._clear_prompt(GameMode.EXPLORING)
                return [
                    LogEvent(
                        "You scatter the ash and step back into the corridor."
                        if phase != "setup"
                        else "You stow your flint and press on without lighting a fire.",
                        "info",
                    )
                ]

            if choice == "rest1" and phase == "setup":
                assess = self.assess_camp_site(str(state["watch_keeper"]), watch_num=1)
                if not consume_camp_kit(p):
                    self._clear_prompt(GameMode.EXPLORING)
                    return [LogEvent("No Camp Kit available in your pack.", "warning")]
                p.floor_camps_used[fl.floor_key] = int(p.floor_camps_used.get(fl.floor_key, 0)) + 1
                p.advance_world_time(240.0)  # +4 hours on 24h world clock
                roll = self.rng.randint(1, 100)
                thresh = int(assess["ambush_pct"])
                state["watch1_roll"] = (roll, thresh)
                if roll <= thresh:
                    # AMBUSH during Watch I!
                    hp_g, qu_g, _ah = self._apply_camp_recovery(0.20)
                    mid = self._pick_camp_ambusher_id()
                    m_name = str(self.data.monsters.get(mid, {}).get("name", mid))
                    caught = not bool(assess["blocks_surprise_ac"])
                    w_note = (
                        f"{assess['watch_name']} shouts the alarm and intercepts the lunge (no -2 AC surprise penalty!)."
                        if not caught
                        else "Caught unawares around the fire — -2 AC on the opening blow!"
                    )
                    state["phase"] = "ambush"
                    state["ambush_monster_id"] = mid
                    state["ambush_monster_name"] = m_name
                    state["ambush_watch_num"] = 1
                    state["ambush_caught_unawares"] = caught
                    state["ambush_watch_note"] = w_note
                    state["status_note"] = (
                        f"Watch I Check: rolled {roll} vs {thresh}% — AMBUSHED!\n"
                        f"A {m_name} lunges out of the dark archway, kicking sparks across the stone! "
                        f"Interrupted rest grants only +{hp_g} HP / +{qu_g} QU.\n{w_note}"
                    )
                    _build_and_set_prompt()
                    return [
                        AudioEvent("sfx", "camp_ambush", loop=False),
                        LogEvent(f"CAMP AMBUSH — {m_name} strikes out of the dark! (Watch I d100:{roll} vs {thresh}% Ambush Risk)", "danger"),
                    ]

                # SAFE Watch I! (+50% HP/QU/Allies)
                b_qu = int(assess["bonus_qu"])
                hp_g, qu_g, _ah = self._apply_camp_recovery(0.50, bonus_qu=b_qu)
                qu_note = f" (+{b_qu} VozzBozz ward)" if b_qu > 0 else ""
                state["phase"] = "watch1_safe"
                state["watch_num"] = 2
                state["status_note"] = (
                    f"Watch I Check: rolled {roll} vs {thresh}% — SAFE! (+4 hours)\n"
                    f"Restored +{hp_g} HP and +{qu_g} QU{qu_note} (companions rallied to half-rest)."
                )
                _build_and_set_prompt()
                return [
                    AudioEvent("sfx", "spell_heal", loop=False),
                    LogEvent(f"Camp Watch I safe: +{hp_g} HP, +{qu_g} QU (+4h) (d100:{roll} vs {thresh}% Ambush Risk).", "heal"),
                ]

            if choice == "rest2" and phase == "watch1_safe":
                assess = self.assess_camp_site(str(state["watch_keeper"]), watch_num=2)
                p.advance_world_time(240.0)  # +4 more hours (8 hours total!)
                roll = self.rng.randint(1, 100)
                thresh = int(assess["ambush_pct"])
                state["watch2_roll"] = (roll, thresh)
                if roll <= thresh:
                    # AMBUSH during Watch II (keeps Watch I's 50% + 20% partial Watch II)
                    hp_g, qu_g, _ah = self._apply_camp_recovery(0.20)
                    mid = self._pick_camp_ambusher_id()
                    m_name = str(self.data.monsters.get(mid, {}).get("name", mid))
                    caught = not bool(assess["blocks_surprise_ac"])
                    w_note = (
                        f"{assess['watch_name']} slams steel forward and blocks the ambush rush (no -2 AC surprise penalty!)."
                        if not caught
                        else "Caught unawares during the late watch — -2 AC on the opening blow!"
                    )
                    state["phase"] = "ambush"
                    state["ambush_monster_id"] = mid
                    state["ambush_monster_name"] = m_name
                    state["ambush_watch_num"] = 2
                    state["ambush_caught_unawares"] = caught
                    state["ambush_watch_note"] = w_note
                    state["status_note"] = (
                        f"Watch II Check: rolled {roll} vs {thresh}% — AMBUSHED!\n"
                        f"Drawn by lingering woodsmoke, a {m_name} charges through the archway! "
                        f"Watch I recovery holds (+{hp_g} HP / +{qu_g} QU from Watch II).\n{w_note}"
                    )
                    _build_and_set_prompt()
                    return [
                        AudioEvent("sfx", "camp_ambush", loop=False),
                        LogEvent(f"CAMP AMBUSH — {m_name} strikes out of the dark! (Watch II d100:{roll} vs {thresh}% Ambush Risk)", "danger"),
                    ]

                # SAFE Watch II -> Full 100% Restore!
                hp_g, qu_g, _ah = self._apply_camp_recovery(1.0)
                state["phase"] = "watch2_safe"
                state["status_note"] = (
                    f"Watch II Check: rolled {roll} vs {thresh}% — SAFE! (+4 hours, 8h total)\n"
                    f"Full rest complete: restored to 100% HP ({p.hit_points}/{p.maximum_hit_points}), "
                    f"100% QU ({p.quantum_units}/{p.maximum_quantum_units}), and all companions fully rallied!"
                )
                _build_and_set_prompt()
                return [
                    AudioEvent("sfx", "spell_heal", loop=False),
                    LogEvent(f"Camp Watch II safe: Full 100% HP, QU & companions restored (+8h total) (d100:{roll} vs {thresh}% Ambush Risk).", "heal"),
                ]

            if choice == "engage_ambush" and phase == "ambush":
                mid = str(state["ambush_monster_id"] or "Goblin")
                caught = bool(state["ambush_caught_unawares"])
                w_note = str(state["ambush_watch_note"] or "")
                self._clear_prompt(GameMode.EXPLORING)
                return self._start_encounter(
                    "regular",
                    monster_id=mid,
                    camp_ambush=True,
                    caught_unawares=caught,
                    ambush_watch_note=w_note,
                )

            return []

        _build_and_set_prompt()
        return self._finish([AudioEvent("sfx", "camp_ignite", loop=False)])

    # -----------------------------------------------------------------------
    # Turn-Based Combat Engine
    # -----------------------------------------------------------------------

    def _present_encounter_intro(
        self,
        monster: MonsterInstance,
        *,
        stealth_bonus: int = 0,
        opening_note: str = "",
        intro_text: str | None = None,
        camp_ambush: bool = False,
        caught_unawares: bool = False,
        ambush_watch_note: str = "",
        roll_stealth: bool = False,
    ) -> None:
        """Show Option A's crimson Main-Screen Encounter Card before initiative rolls (or instant ambush strike)."""
        assert self.player is not None
        p = self.player

        tags = []
        if monster.bounty_id:
            b_rk = (monster.bounty_rank or "elite").upper()
            tags.append(f"[{b_rk} BOUNTY]")
        elif monster.is_boss:
            tags.append("[BOSS]")
        if monster.undead:
            tags.append("[UNDEAD]")
        tag_str = ("   " + " ".join(tags)) if tags else ""
        stats_line = (
            f"Challenge Lv {monster.level}   •   AC {monster.armor_class}   •   "
            f"{monster.number_of_hd}d{monster.hit_dice}{tag_str}"
        )

        trait_parts: list[str] = []
        if monster.immunities:
            trait_parts.append("Immune: " + ", ".join(monster.immunities))
        if monster.resistances:
            trait_parts.append("Resist: " + ", ".join(monster.resistances))
        if monster.vulnerabilities:
            trait_parts.append("Vulnerable: " + ", ".join(monster.vulnerabilities))
        traits_line = "   |   ".join(trait_parts)

        # Dramatic boss / guardian / bounty encounter headers so major confrontations feel weighty on the main screen
        if monster.bounty_id:
            card_title = f"BOUNTY TARGET: {monster.display_name}"
            if not opening_note and monster.bounty_title:
                opening_note = f"YOUR QUARRY STANDS BEFORE YOU! ({monster.bounty_title})"
        elif monster.boss_kind == "exit":
            card_title = f"STAIRWAY GUARDIAN: {monster.display_name} ({monster.name})"
            if not opening_note:
                if getattr(monster, "escalated_warden", False):
                    opening_note = (
                        "THE QUIET SLAUGHTER ABOVE HAS DRAWN A DEEPER PREDATOR UP THE STAIR! "
                        f"{monster.display_name} bars the descent — none pass without spilling blood!"
                    )
                else:
                    opening_note = (
                        f"THE WAY DOWN IS BARRED! {monster.display_name} rises before the stairwell "
                        "to the deeper dark — none descend without spilling blood!"
                    )
        elif monster.boss_kind == "king":
            card_title = f"THRONE MONARCH: {monster.display_name}"
            if not opening_note:
                opening_note = (
                    "THE DEAD SOVEREIGN AWAKENS! Freezing fury erupts around the ancient throne as "
                    "its undying ruler rises to strike down the usurper!"
                )
        elif monster.boss_kind == "prophet":
            card_title = f"UNDEAD PROPHET: {monster.display_name}"
            if not opening_note:
                opening_note = (
                    "THE ALTAR CRIES OUT! An Undead Prophet tears free from the cursed stone to "
                    "exact vengeance for your sacrilege!"
                )
        elif monster.boss_kind == "queen":
            card_title = f"FINAL RECKONING: {monster.display_name}"
        elif monster.boss_kind in ("elite", "legendary"):
            card_title = f"DREAD FOE: {monster.display_name}"
        else:
            card_title = f"ENCOUNTER: {monster.display_name}"

        body_parts: list[str] = []
        if opening_note:
            body_parts.append(opening_note)
        intro_txt = (intro_text if intro_text is not None else (monster.introduction or "")).strip()
        if intro_txt:
            if body_parts:
                body_parts.append("")
            body_parts.append(intro_txt)
        if not body_parts:
            body_parts.append(f"A hostile {monster.display_name} emerges from the torchlit gloom!")

        prompt = PendingPrompt(
            kind="encounter_intro",
            title=card_title,
            body="\n".join(body_parts),
            options=[PromptOption("enter", "Continue")],
            allow_cancel=False,
            context={
                "stats_line": stats_line,
                "traits_line": traits_line,
                "is_boss": monster.is_boss,
                "boss_kind": monster.boss_kind,
                "monster_sprite_id": monster.id,
                "monster_is_bounty": bool(monster.bounty_id),
                "monster_mimic": getattr(monster, "mimic_form", None),
            },
        )

        def _engage(_choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.COMBAT)
            pre_events: list[LogEvent | AudioEvent | CombatFxEvent] = []
            eff_stealth_bonus = stealth_bonus
            won_stealth = False
            stealth_math = ""

            if camp_ambush:
                player_first = False
                if caught_unawares:
                    p.caught_unawares_turns = 1
                note_txt = ambush_watch_note or (
                    "Caught unawares around the fire (-2 AC on the opening blow)!"
                    if caught_unawares
                    else "Your watch-keeper breaks the surprise — normal AC!"
                )
                init_log = LogEvent(
                    f"CAMP AMBUSH! {monster.display_name} surges out of the dark with guaranteed first strike! {note_txt}",
                    "danger",
                )
            else:
                if roll_stealth:
                    depth_num = self.floor.level if self.floor is not None else p.dungeon_level
                    depth_dc = max(0, int(depth_num)) // 3
                    dc = 12 + max(0, monster.wisdom_modifier) + depth_dc
                    raw_d20 = self.rng.d20()
                    tot = raw_d20 + p.dexterity_modifier + p.stealth
                    st_bit = f"{p.stealth:+d} Stealth" if p.stealth else ""
                    stealth_math = f"(Stealth d20:{raw_d20}{p.dexterity_modifier:+d} DEX{st_bit} = {tot} vs DC {dc})"
                    won_stealth = (raw_d20 == 20) or (raw_d20 != 1 and tot >= dc)
                    if won_stealth:
                        eff_stealth_bonus = 4
                        p.opening_ambush_bonus = 2
                    else:
                        pre_events.append(
                            LogEvent(
                                f"{monster.cap_named_ref} catches your movement in the dark! {stealth_math}",
                                "info",
                            )
                        )
                player_first, init_log = roll_initiative(p, monster, self.rng, stealth_bonus=eff_stealth_bonus)

            if player_first:
                # Player won initiative: show a symmetric emerald-green Continue card (with stealth prose if earned!)
                self.last_combat_summary.clear()
                if won_stealth:
                    stealth_line = (
                        f"You slip unseen through the gloom — +4 Initiative & +2 Opening Strike! {stealth_math}"
                    )
                    pre_events.append(LogEvent(stealth_line, "initiative"))
                    beat_body = f"{stealth_line}\n\n{init_log.text}"
                else:
                    beat_body = init_log.text
                p_init_prompt = PendingPrompt(
                    kind="combat_beat",
                    title="You Seize Initiative!",
                    body=beat_body,
                    options=[PromptOption("enter", "Continue")],
                    allow_cancel=False,
                    context={"dock": "bottom", "initiative": True},
                )

                def _enter_player_turn(_c2: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                    self._clear_prompt(GameMode.COMBAT)
                    return []

                self._set_prompt(p_init_prompt, _enter_player_turn, return_mode=GameMode.COMBAT)
                return pre_events + [init_log]

            # Monster won initiative: show a crimson Continue prompt first, then resolve & display its attack cleanly
            self.last_combat_summary.clear()
            if won_stealth:
                # Non-contradictory Option A prose: hero crept low & keeps +2 Opening Strike, yet foe still reacted faster
                stealth_line = (
                    f"You creep low through the gloom — +4 Initiative & +2 Opening Strike! {stealth_math} "
                    f"Yet {monster.named_ref} reacts a split-second faster!"
                )
                pre_events.append(LogEvent(stealth_line, "combat"))
                beat_body = f"{stealth_line}\n\n{init_log.text}"
            else:
                beat_body = init_log.text
            init_prompt = PendingPrompt(
                kind="combat_beat",
                title=(
                    f"CAMP AMBUSH: {monster.display_name} Strikes First!"
                    if camp_ambush
                    else f"{monster.display_name} Seizes Initiative!"
                ),
                body=beat_body,
                options=[PromptOption("enter", "Continue")],
                allow_cancel=False,
                context={
                    "dock": "bottom",
                    "danger": True,
                    "monster_sprite_id": monster.id,
                    "monster_is_bounty": bool(monster.bounty_id),
                    "monster_mimic": getattr(monster, "mimic_form", None),
                },
            )

            def _resolve_monster_opening(_c2: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                self._clear_prompt(GameMode.COMBAT)
                was_unawares = p.caught_unawares_turns > 0
                m_events = monster_turn_vs_player(monster, p, self.rng, data=self.data)
                if was_unawares:
                    p.caught_unawares_turns = 0
                    m_events.append(LogEvent("You scramble back into full guard (AC restored for Round 2).", "status"))
                if p.invulnerable and p.hit_points <= 0:
                    p.hit_points = 1
                    m_events.append(LogEvent("Playtest Invulnerability catches you at 1 HP!", "system"))
                player_died = (p.hit_points <= 0)
                ally_events: list[LogEvent | AudioEvent | CombatFxEvent] = []
                if not player_died:
                    ally_events = monster_turn_vs_allies(monster, p, self.rng)

                beats = self._build_dramatic_turn_beats(
                    monster,
                    m_events,
                    ally_events=ally_events,
                    is_opening=True,
                    init_log=None,
                    player_died=player_died,
                )
                if beats:
                    return self._present_combat_beats(
                        beats,
                        after=(self._begin_death_saves if player_died else None),
                    )

                evs = m_events + ally_events
                if player_died:
                    evs.extend(self._begin_death_saves())
                self._record_combat_ticker(evs)
                return evs

            self._set_prompt(init_prompt, _resolve_monster_opening, return_mode=GameMode.COMBAT)
            return pre_events + [init_log]

        if camp_ambush:
            # Camp Diorama already revealed the ambusher — skip redundant intro card and fire the ambush beat immediately!
            _engage("enter")
            return

        self._set_prompt(prompt, _engage, return_mode=GameMode.COMBAT)

    @staticmethod
    def _paginate_beat(
        title: str,
        lines: list[str],
        events: list[LogEvent | AudioEvent | CombatFxEvent],
        is_danger: bool,
        max_lines: int = 5,
    ) -> list[tuple[str, str, list[LogEvent | AudioEvent | CombatFxEvent], bool]]:
        """Split a verbose beat cleanly into <= max_lines sequential cards so no text is ever truncated."""
        clean = [ln for ln in lines if ln is not None]
        if len(clean) <= max_lines:
            return [(title, "\n".join(clean), events, is_danger)]
        chunks = [clean[i : i + max_lines] for i in range(0, len(clean), max_lines)]
        total = len(chunks)
        out: list[tuple[str, str, list[LogEvent | AudioEvent | CombatFxEvent], bool]] = []
        for idx, ch in enumerate(chunks):
            page_title = f"{title} ({idx + 1}/{total})"
            # Emit SFX/VFX/logs on the first page so nothing duplicates in the Chronicle
            out.append((page_title, "\n".join(ch), events if idx == 0 else [], is_danger))
        return out

    def _build_dramatic_turn_beats(
        self,
        monster: MonsterInstance,
        turn_events: list[LogEvent | AudioEvent | CombatFxEvent],
        *,
        ally_events: list[LogEvent | AudioEvent | CombatFxEvent] | None = None,
        is_opening: bool,
        init_log: LogEvent | None,
        player_died: bool,
    ) -> list[tuple[str, str, list[LogEvent | AudioEvent | CombatFxEvent], bool]]:
        """Split high-stakes boss ambush / affliction / paralysis / companion sweep / mortal-blow turns into readable beats.

        Returns a list of `(title, body, beat_events, is_danger)` tuples, or an empty list for routine
        turns so regular skirmishes stay snappy.
        """
        log_events = [e for e in turn_events if isinstance(e, LogEvent)]
        self._pending_beat_recovery_events = []
        morph_idx = next(
            (i for i, e in enumerate(turn_events) if isinstance(e, CombatFxEvent) and e.effect_id == "mon_shapeshift"),
            None,
        )
        has_morph = morph_idx is not None
        para_idx = next(
            (i for i, e in enumerate(turn_events) if isinstance(e, LogEvent) and "YOU ARE PARALYZED!" in e.text),
            None,
        )
        has_paralyze = para_idx is not None
        has_poison = any(
            isinstance(e, CombatFxEvent) and e.effect_id == "mon_poison"
            for e in turn_events
        )
        has_necrotic = any(
            isinstance(e, CombatFxEvent) and e.effect_id == "mon_necrotic"
            for e in turn_events
        )
        boss_opening = is_opening and monster.is_boss

        if not (has_morph or has_paralyze or has_poison or has_necrotic or boss_opening or player_died):
            return []

        beats: list[tuple[str, str, list[LogEvent | AudioEvent | CombatFxEvent], bool]] = []
        rem_events = list(turn_events)

        if has_morph and morph_idx is not None:
            morph_events: list[LogEvent | AudioEvent | CombatFxEvent] = []
            if init_log is not None:
                morph_events.append(init_log)
                init_log = None
            morph_events.extend(turn_events[: morph_idx + 1])
            morph_lines = [
                (e.text[len("METAMORPHOSIS! "):] if e.text.startswith("METAMORPHOSIS! ") else e.text)
                for e in morph_events
                if isinstance(e, LogEvent)
            ]
            beats.extend(self._paginate_beat("METAMORPHOSIS!", morph_lines, morph_events, True))
            rem_events = list(turn_events[morph_idx + 1 :])
            para_idx = next(
                (i for i, e in enumerate(rem_events) if isinstance(e, LogEvent) and "YOU ARE PARALYZED!" in e.text),
                None,
            )
            has_paralyze = para_idx is not None
            has_poison = any(
                isinstance(e, CombatFxEvent) and e.effect_id == "mon_poison"
                for e in rem_events
            )
            has_necrotic = any(
                isinstance(e, CombatFxEvent) and e.effect_id == "mon_necrotic"
                for e in rem_events
            )

        if has_paralyze and para_idx is not None:
            # Walk back over the paralysis SFX and paralysis-attempt flavor line so Beat 2 starts cleanly
            split_idx = para_idx
            if split_idx > 0:
                prev = rem_events[split_idx - 1]
                if isinstance(prev, AudioEvent) and prev.track_id == "status_paralyze":
                    split_idx -= 1
            if split_idx > 0:
                prev = rem_events[split_idx - 1]
                if isinstance(prev, LogEvent) and prev.category == "status" and monster.paralyze_phrase and prev.text == monster.paralyze_phrase:
                    split_idx -= 1

            pre_events: list[LogEvent | AudioEvent | CombatFxEvent] = []
            if init_log is not None:
                pre_events.append(init_log)
            pre_events.extend(rem_events[:split_idx])
            pre_lines = [e.text for e in pre_events if isinstance(e, LogEvent)]
            if pre_lines:
                pre_has_poison = any(isinstance(e, CombatFxEvent) and e.effect_id == "mon_poison" for e in pre_events)
                pre_has_necro = any(isinstance(e, CombatFxEvent) and e.effect_id == "mon_necrotic" for e in pre_events)
                if pre_has_poison:
                    pre_title = "POISONED!"
                    pre_danger = True
                elif pre_has_necro:
                    pre_title = "NECROTIC!"
                    pre_danger = True
                else:
                    pre_title = f"{monster.display_name} Strikes First!" if is_opening else f"{monster.display_name}'s Assault"
                    pre_danger = False
                beats.extend(self._paginate_beat(pre_title, pre_lines, pre_events, pre_danger))

            # Hold back the post-paralysis recovery message until the player clicks Continue on PARALYZED!
            raw_para_events = list(rem_events[split_idx:])
            recovery_events = [
                e for e in raw_para_events
                if isinstance(e, LogEvent) and "regain your faculties" in e.text.lower()
            ]
            para_events = [e for e in raw_para_events if e not in recovery_events]
            if recovery_events and not player_died:
                self._pending_beat_recovery_events = recovery_events

            para_lines = [e.text for e in para_events if isinstance(e, LogEvent)]
            if player_died:
                para_lines.append("")
                para_lines.append("You collapse beneath the onslaught — brace for Death Saving Throws!")
            beats.extend(self._paginate_beat("PARALYZED!", para_lines, para_events, True))
        elif rem_events or init_log is not None or player_died:
            all_events: list[LogEvent | AudioEvent | CombatFxEvent] = []
            if init_log is not None:
                all_events.append(init_log)
            all_events.extend(rem_events)
            lines = [e.text for e in all_events if isinstance(e, LogEvent)]
            if not lines and log_events and not has_morph:
                lines = [e.text for e in log_events]
            is_danger_beat = player_died
            if player_died:
                lines.append("")
                lines.append("Your strength gives out — brace for Death Saving Throws!")
                title = "Mortal Blow!"
            elif has_poison:
                title = "POISONED!"
                is_danger_beat = True
                lines.append("Drink Antivenom from your belt [1-6] or cast Quantum Purify to cleanse the venom.")
            elif has_necrotic:
                title = "NECROTIC!"
                is_danger_beat = True
                lines.append("Drink a Clarifying Elixir [C] or cast Quantum Purify — healing is halved until cleansed!")
            elif is_opening:
                title = f"{monster.display_name} Strikes First!"
            else:
                title = f"{monster.display_name}'s Assault"
            if lines or all_events:
                beats.extend(self._paginate_beat(title, lines, all_events, is_danger_beat))

        # Keep companion multi-attack results on their own clean beat so paralysis dialog is never crowded or clipped!
        if ally_events:
            ally_lines = [e.text for e in ally_events if isinstance(e, LogEvent)]
            if ally_lines:
                beats.extend(
                    self._paginate_beat(
                        f"{monster.display_name} Sweeps Your Companions!",
                        ally_lines,
                        list(ally_events),
                        False,
                    )
                )

        return beats

    def _present_combat_beats(
        self,
        beats: list[tuple[str, str, list[LogEvent | AudioEvent | CombatFxEvent], bool]],
        *,
        after: Callable[[], list[LogEvent | AudioEvent | CombatFxEvent]] | None = None,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Step through dramatic combat beats one at a time in a non-obscuring bottom strip.

        Each beat returns ONLY its own Chronicle logs, SFX, and floating combat VFX right when it appears.
        """
        assert beats
        recovery_events = list(self._pending_beat_recovery_events)
        self._pending_beat_recovery_events.clear()
        # Keep the live combat ticker clear while modal beats are on-screen so PARALYZED! never lingers above Melee/Quantum
        self.last_combat_summary.clear()
        first_title, first_body, first_evs, first_danger = beats[0]

        def _show_step(idx: int) -> None:
            title, body, _evs, is_danger = beats[idx]
            ctx: dict[str, Any] = {"dock": "bottom", "danger": is_danger}
            if title.startswith("POISONED!"):
                ctx["affliction_theme"] = "poison"
            elif title.startswith("NECROTIC!"):
                ctx["affliction_theme"] = "necrotic"
            prompt = PendingPrompt(
                kind="combat_beat",
                title=title,
                body=body,
                options=[PromptOption("enter", "Continue")],
                allow_cancel=False,
                context=ctx,
            )

            def _on_continue(_choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                nxt = idx + 1
                if nxt < len(beats):
                    _show_step(nxt)
                    return beats[nxt][2]
                self._clear_prompt(GameMode.COMBAT)
                if after is not None:
                    self.last_combat_summary.clear()
                    return after()
                if recovery_events:
                    # Right after dismissing PARALYZED!, display ONLY the recovery message above Melee/Quantum
                    self._record_combat_ticker(recovery_events)
                    return list(recovery_events)
                # For non-paralysis dramatic beats (e.g. boss opening strike), keep the final exchange on the ticker
                last_evs = beats[-1][2]
                if not any(isinstance(e, LogEvent) and "YOU ARE PARALYZED!" in e.text for e in last_evs):
                    self._record_combat_ticker(last_evs)
                return []

            self._set_prompt(prompt, _on_continue, return_mode=GameMode.COMBAT)

        _show_step(0)
        return list(first_evs)

    def _present_theft_sequence(
        self,
        monster: MonsterInstance,
        intro_desc: str,
        lunge_log: LogEvent,
        vanish_logs: list[LogEvent],
    ) -> None:
        """Stage a 2-beat non-obscuring theft interaction:
        Beat 1: Thieving monster's 3D sprite stands face-to-face with the hero on the map while lunging.
        Beat 2: Monster vanishes from the tile cleanly; player reads what was stolen and presses Continue.
        """
        beat1_body = f"{intro_desc}\n\n{lunge_log.text}" if intro_desc else lunge_log.text
        prompt_spot = PendingPrompt(
            kind="theft_spotted",
            title=f"THIEF AMBUSH: {monster.display_name}",
            body=beat1_body,
            options=[PromptOption("enter", "Continue")],
            allow_cancel=False,
            context={"dock": "bottom", "monster_sprite_id": monster.id},
        )

        def _on_spot_continue(_choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            # Beat 2: the thieving monster disappears from the map tile right before the player's eyes!
            self.active_monster = None
            self.last_combat_tile = None
            vanish_body = "\n".join(lg.text for lg in vanish_logs) or f"{monster.cap_named_ref} vanishes into the shadows!"
            prompt_vanish = PendingPrompt(
                kind="theft_vanished",
                title=f"{monster.display_name} Vanishes!",
                body=vanish_body,
                options=[PromptOption("enter", "Continue")],
                allow_cancel=False,
                context={"dock": "bottom", "monster_sprite_id": monster.id},
            )

            def _on_vanish_continue(_c2: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                self._clear_prompt(GameMode.EXPLORING)
                return []

            self._set_prompt(prompt_vanish, _on_vanish_continue, return_mode=GameMode.EXPLORING)
            evs: list[LogEvent | AudioEvent | CombatFxEvent] = [AudioEvent("sfx", "evade", loop=False)]
            evs.extend(vanish_logs)
            return evs

        self._set_prompt(prompt_spot, _on_spot_continue, return_mode=GameMode.EXPLORING)

    def _pick_pack_swap_candidate(self) -> Item | None:
        """Pick the strongest backup weapon in Pack (preferring a different damage type than wielded_weapon)."""
        p = self.player
        if p is None:
            return None
        cur_type = p.wielded_weapon.weapon_damage_type
        pack_wpns: list[Item] = []
        if p.pack_grid is not None:
            pack_wpns = [e.item for e in p.pack_grid.entries if e.item.item_type == "Weapons" and not is_placeholder_item(e.item)]
        else:
            pack_wpns = [it for it in p.pack.get("Weapons", []) if not is_placeholder_item(it)]
        if not pack_wpns:
            return None
        # Prefer an alternate damage type (e.g. Iron Mace when holding Short Sword), breaking ties by power
        pack_wpns.sort(
            key=lambda it: (
                1 if it.weapon_damage_type != cur_type else 0,
                it.damage_bonus * 2 + it.to_hit_bonus,
                it.buy_price,
            ),
            reverse=True,
        )
        return pack_wpns[0]

    def _in_equipment_prompt(self) -> bool:
        """Return True when the hero is viewing the Wargear & Pack or a town merchant counter."""
        return (
            self.mode == GameMode.PROMPT
            and self.current_prompt is not None
            and self.current_prompt.kind in ("equipment", "blacksmith", "chemist", "curio_cart")
        )

    def can_quick_swap_weapon(self) -> bool:
        """Return True if the hero has a secondary weapon in the Swap slot or Pack ready for [X] Quick-Swap."""
        p = self.player
        if p is None:
            return False
        if self.mode not in (GameMode.TOWN, GameMode.EXPLORING, GameMode.COMBAT) and not self._in_equipment_prompt():
            return False
        if self.mode == GameMode.COMBAT and self._swapped_weapon_this_turn:
            return False
        if p.swap_weapon is not None and not is_placeholder_item(p.swap_weapon):
            return True
        return self._pick_pack_swap_candidate() is not None

    def quick_swap_weapon(self) -> StepResult:
        """Diablo-II style [X] Quick-Swap between primary weapon and secondary Swap slot (or best Pack weapon).

        Free in Town, Dungeon, and Wargear, and free once per combat turn so players can pivot from
        Sword -> Mace/Flail/Axe on the fly when facing Skeletons, Gargoyles, Plate Knights, or Dragons!
        """
        if self.player is None:
            return self._finish([])
        p = self.player
        if self.mode not in (GameMode.TOWN, GameMode.EXPLORING, GameMode.COMBAT) and not self._in_equipment_prompt():
            return self._finish([])
        if self.mode == GameMode.COMBAT and self._swapped_weapon_this_turn:
            return self._finish([LogEvent("You already swapped weapons this turn — strike or act first.", "info")])

        old_wpn = p.wielded_weapon
        if p.swap_weapon is not None and not is_placeholder_item(p.swap_weapon):
            new_wpn = p.swap_weapon
            p.wielded_weapon = new_wpn
            p.swap_weapon = None if is_placeholder_item(old_wpn) else old_wpn
        else:
            cand = self._pick_pack_swap_candidate()
            if cand is None:
                return self._finish(
                    [LogEvent("No backup weapon ready — place a Mace, Flail, Axe, or Sword in your Swap slot or Pack.", "info")]
                )
            if p.pack_grid is not None:
                p.pack_grid.remove_item_ref(cand)
            if cand in p.pack.get("Weapons", []):
                p.pack["Weapons"].remove(cand)
            p.wielded_weapon = cand
            p.swap_weapon = None if is_placeholder_item(old_wpn) else old_wpn
            sync_legacy_views(p)
            new_wpn = cand

        if self.mode == GameMode.COMBAT:
            self._swapped_weapon_this_turn = True

        shield_note = ""
        if p.shield.ac > 0 and p.shield.id not in ("", "NoShield"):
            if new_wpn.two_handed and not old_wpn.two_handed:
                shield_note = f" — {p.shield.name} slung on back"
            elif (not new_wpn.two_handed) and old_wpn.two_handed:
                shield_note = f" — {p.shield.name} raised (+{p.shield.ac} AC)"

        hand_tag = "2H " if new_wpn.two_handed else ""
        stowed_note = (
            f" ({p.swap_weapon.name} ready in Swap)"
            if p.swap_weapon is not None and not is_placeholder_item(p.swap_weapon)
            else ""
        )
        msg = (
            f"Quick-Swap: Wielding {new_wpn.name} [{hand_tag}{new_wpn.weapon_type_label} "
            f"{new_wpn.damage_bonus:+d}/{new_wpn.to_hit_bonus:+d}]{shield_note}{stowed_note}."
        )
        evs: list[LogEvent | AudioEvent | CombatFxEvent] = [
            AudioEvent("sfx", "weapon_swap", loop=False),
            LogEvent(msg, "info"),
        ]
        if self.mode == GameMode.COMBAT:
            self._record_combat_ticker(evs)
        return self._finish(evs)

    def _start_encounter(
        self,
        kind: str,
        *,
        guardian_pos: tuple[int, int] | None = None,
        bonus_chest: bool = False,
        stealth_bonus: int = 0,
        monster_id: str | None = None,
        bounty_contract: dict[str, Any] | None = None,
        camp_ambush: bool = False,
        caught_unawares: bool = False,
        ambush_watch_note: str = "",
        allow_stealth: bool = True,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Spawn an encounter monster (normal, boss, guardian, or unique bounty), run initiative, and enter combat."""
        assert self.player is not None
        p = self.player
        self._swapped_weapon_this_turn = False

        # Secret Crimson Ghost Stage 0 -> 1 (Depths 15-19 Foreshadowing Apparition):
        # Stands like a real monster until you draw near, then smirks & dematerializes in crimson static!
        if kind == "crimson_ghost_apparition":
            vanish_tile = guardian_pos or self._pick_combat_tile(guardian_pos)
            if guardian_pos is not None:
                self._mark_guardian_cleared(guardian_pos)
            if "CrimsonGhost" not in p.encountered_monsters:
                p.encountered_monsters.append("CrimsonGhost")
            p.crimson_ghost_stage = max(int(p.crimson_ghost_stage), 1)
            self.pending_crimson_vanish_fx = {
                "tile": vanish_tile,
                "kind": "dematerialize",
                "duration": 1.15,
            }
            taunt = (
                "The towering eleven-foot figure slowly lifts its brass lantern, revealing wide human eyes gleaming "
                "behind a stark, grinning skull-mask.\n\n"
                "\"Not yet, hero... Enjoy the Queen's little theater while it lasts. "
                "When you have outgrown her shadows — and the silent fool beneath her — seek me where the abyss truly begins.\"\n\n"
                "With a dry, theatrical chuckle, his crimson cloak dissolves into blinding red static and vanishes into thin air — "
                "leaving only the tang of ozone in the dark."
            )
            prompt = PendingPrompt(
                kind="crimson_ghost_event",
                title="THE CRIMSON GHOST",
                body=taunt,
                options=[PromptOption("enter", "Continue")],
                allow_cancel=False,
                context={"accent": [224, 52, 64]},
            )
            self._set_prompt(prompt, lambda _c: self._clear_prompt(GameMode.EXPLORING) or [], return_mode=GameMode.EXPLORING)
            return [
                AudioEvent("sfx", "crimson_dematerialize", loop=False),
                LogEvent("A towering skull-masked figure in a crimson cloak raises a brass lantern — and dematerializes in a crackle of red static!", "lore"),
            ]

        # Secret Crimson Ghost Stage 3+ (Depth 32+ Respectful Abyssal Salute):
        if kind == "crimson_ghost_salute":
            vanish_tile = guardian_pos or self._pick_combat_tile(guardian_pos)
            if guardian_pos is not None:
                self._mark_guardian_cleared(guardian_pos)
            p.clear_afflictions()
            p.hit_points = p.maximum_hit_points
            p.quantum_units = p.maximum_quantum_units
            for ally in p.active_allies():
                ally.heal_full_and_rally()
            self.pending_crimson_vanish_fx = {
                "tile": vanish_tile,
                "kind": "dematerialize",
                "duration": 1.15,
            }
            salute = (
                "A familiar brass lantern flares out of the abyssal gloom. The Crimson Ghost tips his hooded skull-mask in a slow, mocking salute.\n\n"
                "\"Still carving your name into the bottom of the world, old friend? That Cyclotrode Shard suits you. "
                "Draw breath by my leave — the dark ahead knows no mercy.\"\n\n"
                "Warm crimson static washes over you and your companions, restoring full Hit Points and Quantum Units before he dissolves into mist."
            )
            prompt = PendingPrompt(
                kind="crimson_ghost_event",
                title="A SALUTE IN THE DARK",
                body=salute,
                options=[PromptOption("enter", "Continue")],
                allow_cancel=False,
                context={"accent": [224, 52, 64]},
            )
            self._set_prompt(prompt, lambda _c: self._clear_prompt(GameMode.EXPLORING) or [], return_mode=GameMode.EXPLORING)
            return [
                AudioEvent("sfx", "crimson_dematerialize", loop=False),
                LogEvent("The Crimson Ghost salutes you from the gloom — restoring your party to full HP & QP before vanishing!", "quantum"),
            ]

        active_b_contract = bounty_contract
        if kind == "bounty" and active_b_contract is None and isinstance(p.active_bounty, dict):
            active_b_contract = p.active_bounty
        spawn_kind = "regular" if kind == "bounty" else kind
        if kind == "bounty" and monster_id is None and isinstance(active_b_contract, dict):
            monster_id = str(active_b_contract.get("monster_id") or "") or None
        monster = spawn_monster_for_encounter(self.data, p, spawn_kind, self.rng, monster_id=monster_id)
        if kind == "bounty" and isinstance(active_b_contract, dict):
            apply_unique_bounty_to_monster(monster, active_b_contract)
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []

        # Unique monster encounter sound cue + boss/bounty gong
        from sauengard.core.combat import pick_monster_encounter_sfx

        events.append(AudioEvent("sfx", pick_monster_encounter_sfx(monster), loop=False))
        if monster.bounty_id:
            events.append(AudioEvent("sfx", "gong", loop=False))
        if monster.is_boss:
            events.append(AudioEvent("sfx", "gong", loop=False))
            if monster.boss_kind == "king":
                events.append(AudioEvent("music", "king_boss", loop=True))
            elif monster.boss_kind == "queen":
                events.append(AudioEvent("music", "queen_confrontation", loop=True))
            else:
                events.append(AudioEvent("music", "boss", loop=True))

        # Unique bounty targets & Crimson Ghost duels always lead with their bespoke pulp-noir story intro!
        if monster.bounty_id or kind in ("crimson_ghost_duel1", "crimson_ghost_duel2"):
            if monster.id not in p.encountered_monsters:
                p.encountered_monsters.append(monster.id)
            intro_desc = (monster.introduction or "").strip()
        else:
            # First-encounter preserves full original prose; repeat encounters generate concise + flavor text!
            intro_desc, _is_first = self.encounter_text.build_description(monster, p, self.rng)
        if monster.bounty_id:
            enc_header = (
                f"BOUNTY TARGET: {monster.display_name} ({monster.bounty_title or monster.name}, "
                f"Challenge Lv {monster.level}, AC {monster.armor_class})!"
            )
        elif monster.boss_kind == "exit":
            enc_header = (
                f"STAIRWAY GUARDIAN: {monster.display_name} ({monster.name}) bars the descent! "
                f"(Challenge Lv {monster.level}, AC {monster.armor_class})"
            )
        elif monster.boss_kind == "king":
            enc_header = f"THRONE MONARCH: {monster.display_name} rises in fury! (Challenge Lv {monster.level}, AC {monster.armor_class})"
        elif monster.boss_kind == "prophet":
            enc_header = f"UNDEAD PROPHET: {monster.display_name} manifests! (Challenge Lv {monster.level}, AC {monster.armor_class})"
        else:
            enc_header = f"ENCOUNTER: {monster.display_name} (Challenge Lv {monster.level}, AC {monster.armor_class})!"
        events.append(LogEvent(enc_header, "encounter"))
        if getattr(monster, "escalated_warden", False):
            events.append(LogEvent("The quiet slaughter above has drawn a deeper predator up the stair...", "warning"))
        if intro_desc:
            events.append(LogEvent(intro_desc, "lore"))

        # Anchor the monster's 3D sprite on an adjacent walkable tile BEFORE pre-combat reactions
        # so the player ALWAYS sees the creature (including thieving or friendly monsters!) face-to-face.
        self.active_monster = monster
        self.active_guardian_pos = guardian_pos
        self.active_guardian_bonus_chest = bonus_chest
        self.last_combat_tile = self._pick_combat_tile(guardian_pos, monster_id=monster.id)
        self._combat_start_hp = p.hit_points
        self.last_combat_summary.clear()

        # Pre-combat OSR reaction checks (friendly gift or pickpocket escape — never skip a marked bounty quarry or camp ambush!)
        peaceful, react_logs = (
            (False, [])
            if (monster.bounty_id or camp_ambush)
            else check_pre_combat_reaction(self.data, p, monster, self.rng)
        )
        if peaceful:
            if guardian_pos is not None:
                self._mark_guardian_cleared(guardian_pos)
            self.active_guardian_pos = None
            self.active_guardian_bonus_chest = False

            log_items = [lg for lg in react_logs if isinstance(lg, LogEvent)]
            is_theft = any("makes a quick move..." in lg.text for lg in log_items)
            if is_theft and log_items:
                # Beat 1 logs the lunge right away; Beat 2 vanishes the sprite & logs what was stolen!
                events.append(log_items[0])
                self._present_theft_sequence(monster, intro_desc, log_items[0], log_items[1:])
                return events

            # Friendly peaceful reaction: show non-obscuring bottom banner while creature stands in view!
            events.extend(react_logs)
            friendly_body = "\n".join(lg.text for lg in log_items)
            prompt_peace = PendingPrompt(
                kind="peaceful_reaction",
                title=f"Unexpected Encounter: {monster.display_name}",
                body=friendly_body,
                options=[PromptOption("enter", "Continue")],
                allow_cancel=False,
                context={"dock": "bottom", "monster_sprite_id": monster.id},
            )

            def _clear_peaceful(_choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                self.active_monster = None
                self.last_combat_tile = None
                self._clear_prompt(GameMode.EXPLORING)
                return []

            self._set_prompt(prompt_peace, _clear_peaceful, return_mode=GameMode.EXPLORING)
            return events

        # Standard hostile encounter (or instant campfire ambush strike!)
        # Beat 1 (red ENCOUNTER card) stays clean; contested Stealth Ambush resolves on Beat 2 (Initiative card)
        # and is disabled on provoked trap/well/mirror/safe summons (`allow_stealth=False`).
        p.opening_ambush_bonus = 0
        roll_stealth = (
            allow_stealth
            and spawn_kind == "regular"
            and not monster.is_boss
            and not monster.bounty_id
            and not camp_ambush
            and stealth_bonus == 0
        )

        self._present_encounter_intro(
            monster,
            stealth_bonus=stealth_bonus,
            opening_note="",
            intro_text=intro_desc,
            camp_ambush=camp_ambush,
            caught_unawares=caught_unawares,
            ambush_watch_note=ambush_watch_note,
            roll_stealth=roll_stealth,
        )
        return events

    _COLOSSAL_COMBAT_MONSTERS: frozenset[str] = frozenset({
        "AdultBlackDragon", "AdultBlueDragon", "AdultGreenDragon", "AdultRedDragon",
        "AncientDragon", "DeepWyrm",
        "YoungBlackDragon", "YoungBlueDragon", "YoungGreenDragon", "YoungRedDragon",
        "Wyvern", "HillGiant", "FrostGiant", "FrostGiantChampion", "FireGiant", "FireGiantCaptain",
        "Cyclops", "MorbidBehemoth", "BoneBehemoth", "WyrdColossus", "Leviathan", "Gojira",
    })

    def _pick_combat_tile(
        self,
        guardian_pos: tuple[int, int] | None,
        *,
        monster_id: str | None = None,
    ) -> tuple[int, int]:
        """Choose the exact walkable tile where the enemy stands for combat & VFX (never player's tile!)."""
        assert self.player is not None
        px, py = self.player.x, self.player.y
        if guardian_pos is not None and guardian_pos != (px, py):
            return guardian_pos
        fl = self.floor
        if fl is not None:
            is_colossal = bool(monster_id and monster_id in self._COLOSSAL_COMBAT_MONSTERS)
            if is_colossal:
                best_score = -10**9
                best_tile: tuple[int, int] | None = None
                # Score walkable tiles 1-2 steps away (requiring clear open line between hero & 2-step tile)
                cands: list[tuple[int, int, int]] = []
                for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
                    tx, ty = px + dx, py + dy
                    if fl.is_walkable(tx, ty):
                        cands.append((tx, ty, 1))
                        tx2, ty2 = px + dx * 2, py + dy * 2
                        if fl.is_walkable(tx2, ty2):
                            cands.append((tx2, ty2, 2))
                for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                    tx, ty = px + dx, py + dy
                    if fl.is_walkable(tx, ty) and (fl.is_walkable(px + dx, py) or fl.is_walkable(px, py + dy)):
                        cands.append((tx, ty, 1))
                for tx, ty, dist in cands:
                    left_ok = fl.is_walkable(tx - 1, ty)
                    right_ok = fl.is_walkable(tx + 1, ty)
                    up_ok = fl.is_walkable(tx, ty - 1)
                    down_ok = fl.is_walkable(tx, ty + 1)
                    open_nbrs = int(left_ok) + int(right_ok) + int(up_ok) + int(down_ok)
                    score = open_nbrs * 12
                    if left_ok and right_ok:
                        score += 24  # Full wingspan clearance on both flanks!
                    if up_ok:
                        score += 8
                    if dist == 2 and (left_ok and right_ok):
                        score += 14  # Dramatic 2-tile standoff in open chambers / wide avenues
                    if ty < py:
                        score += 6   # Classic north-south framing looking up at the beast
                    if score > best_score:
                        best_score = score
                        best_tile = (tx, ty)
                if best_tile is not None:
                    return best_tile
            for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
                if fl.is_walkable(px + dx, py + dy):
                    return (px + dx, py + dy)
        return (px, max(0, py - 1)) if py > 0 else (px, py + 1)

    def _check_crimson_ghost_threshold(self, events: list[LogEvent | AudioEvent | CombatFxEvent]) -> bool:
        """Intercept the Crimson Ghost at <= 10% HP so he can NEVER be slain and runs his pulp-noir arc.

        Duel #1 (Shattered Depths, Stage 1 -> 2):
            Clamps at 10% HP, mocks the hero in 1946 pulp-noir style, awards +12,000 XP,
            records `crimson_ghost_stage = 2` and `crimson_ghost_duel1_depth`, and dematerializes.
        Duel #2 (Shattered Depths, Stage 2 -> 3):
            Beat 1: Clamps at 10% HP, then visibly surges right back to 100% HP (`crimson_surge.ogg`)
            so the player realizes he was holding back the entire time.
            Beat 2: Lowers his brass lantern in genuine respect, gifts the passive `Cyclotrode Shard`,
            awards +25,000 XP, sets `crimson_ghost_stage = 3`, saves to disk, and dematerializes.
        """
        if self.player is None or self.active_monster is None:
            return False
        p = self.player
        m = self.active_monster
        if m.id != "CrimsonGhost":
            return False

        threshold = max(1, int(m.max_hit_points * 0.10))
        if m.hit_points > threshold:
            return False

        # Clamp strictly above 0 so even massive crits or spells can never kill him or touch slain_counts.
        m.hit_points = threshold
        is_duel2 = (m.boss_kind == "crimson_ghost_duel2") or (
            int(p.crimson_ghost_stage) >= 2 and m.boss_kind != "crimson_ghost_duel1"
        )
        vanish_tile = self.active_guardian_pos or self.last_combat_tile or self._pick_combat_tile(self.active_guardian_pos)

        if not is_duel2:
            # --- DUEL #1 CONCLUSION: Amusement & Dematerialization ---
            if self.active_guardian_pos is not None:
                self._mark_guardian_cleared(self.active_guardian_pos)
            if "CrimsonGhost" not in p.encountered_monsters:
                p.encountered_monsters.append("CrimsonGhost")
            p.crimson_ghost_stage = max(int(p.crimson_ghost_stage), 2)
            p.crimson_ghost_duel1_depth = max(int(p.crimson_ghost_duel1_depth), int(p.dungeon_level))

            xp_award = 12000
            aug_points, lvl_logs = apply_xp_and_level_up(self.data, p, xp_award, 0, self.rng)
            events.extend(lvl_logs)
            for ally in p.active_allies():
                ally.heal_full_and_rally()

            self.active_monster = None
            self.active_guardian_pos = None
            self.active_guardian_bonus_chest = False
            self.last_combat_summary.clear()
            self.pending_crimson_vanish_fx = {
                "tile": vanish_tile,
                "kind": "dematerialize",
                "duration": 1.15,
            }
            events.append(CombatFxEvent("status", "monster", 0, (244, 68, 86), "DEMATERIALIZED!", source="monster", effect_id="crimson_dematerialize"))
            events.append(AudioEvent("sfx", "crimson_dematerialize", loop=False))
            events.append(AudioEvent("music", "pit" if p.in_a_pit else "dungeon", loop=True))
            events.append(
                LogEvent(
                    "At the brink of defeat, The Crimson Ghost laughs softly and dematerializes in blinding red static! (+12,000 XP)",
                    "lore",
                )
            )

            level_up_lines = [
                lg.text for lg in lvl_logs
                if not lg.text.startswith("Looted ") and not lg.text.startswith("Gained ")
            ]
            body_lines = [
                "Your steel bites deep — yet The Crimson Ghost does not stagger. He merely lowers his brass lantern and chuckles behind that grinning skull-mask.",
                "",
                "\"Splendid form! Truly splendid — a keener edge than I have tasted in half a century. "
                "Let us call an intermission before you spoil my cloak. Delve a few depths further, and we shall see of what mettle you are truly made...\"",
                "",
                "Red static tears across his eleven-foot frame and he snaps out of existence, leaving only warm ozone in the dark.",
                "",
                f"Experience Gained: +{xp_award:,} XP",
            ]
            if level_up_lines:
                body_lines.append("")
                body_lines.extend(level_up_lines[:3])

            prompt = PendingPrompt(
                kind="crimson_ghost_event",
                title="THE CRIMSON GHOST — VANISHED!",
                body="\n".join(body_lines),
                options=[PromptOption("enter", "Continue")],
                allow_cancel=False,
                context={"accent": [224, 52, 64]},
            )

            def _after_duel1(_choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                self._clear_prompt(GameMode.EXPLORING)
                if aug_points > 0:
                    self._queue_augmentation(aug_points)
                return []

            self._set_prompt(prompt, _after_duel1, return_mode=GameMode.EXPLORING)
            return True

        # --- DUEL #2 CLIMAX: 2-Beat Reveal (100% Full-Might Surge -> Cyclotrode Shard Gift) ---
        # Beat 1: Keep active_monster on screen in COMBAT mode and surge his HP visibly to 100%!
        m.hit_points = m.max_hit_points
        events.append(CombatFxEvent("status", "monster", 0, (244, 68, 86), "100% FULL MIGHT!", source="monster", effect_id="crimson_surge"))
        events.append(AudioEvent("sfx", "crimson_surge", loop=False))
        events.append(
            LogEvent(
                "The Crimson Ghost snaps his gloved fingers — blinding crimson light erupts and his vitality surges instantaneously back to 100%!",
                "quantum",
            )
        )

        beat1_body = (
            "You drive The Crimson Ghost down to a sliver of his vitality — and then he stops parrying altogether.\n\n"
            "Slowly, deliberately, he raises one gloved hand and snaps his fingers.\n\n"
            "A blinding column of crimson Cyclotrode fire engulfs his towering silhouette. Every slash across his cloak knits shut in a single heartbeat — "
            "his vitality surges effortlessly back to 100% FULL MIGHT.\n\n"
            "\"You believed yourself victorious? Charming. Had I desired your bones upon these flagstones, hero, you would not have endured three heartbeats...\""
        )
        beat1_prompt = PendingPrompt(
            kind="crimson_ghost_surge",
            title="THE CRIMSON GHOST — UNTOUCHED",
            body=beat1_body,
            options=[PromptOption("enter", "Continue")],
            allow_cancel=False,
            context={"accent": [224, 52, 64], "dock": "bottom"},
        )

        def _after_beat1(_choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            b2_events: list[LogEvent | AudioEvent | CombatFxEvent] = []
            if self.active_guardian_pos is not None:
                self._mark_guardian_cleared(self.active_guardian_pos)
            if "CrimsonGhost" not in p.encountered_monsters:
                p.encountered_monsters.append("CrimsonGhost")
            p.crimson_ghost_stage = 3
            p.has_cyclotrode_shard = True

            xp_award = 25000
            aug_points, lvl_logs = apply_xp_and_level_up(self.data, p, xp_award, 0, self.rng)
            b2_events.extend(lvl_logs)
            for ally in p.active_allies():
                ally.heal_full_and_rally()

            self.active_monster = None
            self.active_guardian_pos = None
            self.active_guardian_bonus_chest = False
            self.last_combat_summary.clear()
            self.pending_crimson_vanish_fx = {
                "tile": vanish_tile,
                "kind": "dematerialize",
                "duration": 1.15,
            }
            save_game(p, save_dir=self.save_dir)

            b2_events.append(CombatFxEvent("status", "monster", 0, (244, 68, 86), "DEMATERIALIZED!", source="monster", effect_id="crimson_dematerialize"))
            b2_events.append(AudioEvent("sfx", "crimson_dematerialize", loop=False))
            b2_events.append(AudioEvent("music", "pit" if p.in_a_pit else "dungeon", loop=True))
            b2_events.append(
                LogEvent(
                    f"The Crimson Ghost tips his lantern in respect, gifts you the passive Cyclotrode Shard (+25,000 XP), and vanishes! {p.name} saved to disk.",
                    "quantum",
                )
            )

            level_up_lines = [
                lg.text for lg in lvl_logs
                if not lg.text.startswith("Looted ") and not lg.text.startswith("Gained ")
            ]
            b2_lines = [
                "Yet instead of striking you down, The Crimson Ghost dips his brass lantern in an unmistakably theatrical bow.",
                "",
                "\"...And yet you never blinked. Not once. Nerve like that is rarer than gold down here. "
                "Take this small keepsake of mine — the deeper dark ahead fights without honor, and I would be loath to lose my finest audience.\"",
                "",
                "He flicks a humming ruby-glass prism into your palm before dissolving into red static and vanishing into the abyss.",
                "",
                "RELIC ACQUIRED: CYCLOTRODE SHARD (Passive — occupies no gear slot)",
                "• Every melee hit crackles with crimson lightning (+1d10 + Depth/2 bonus damage, bypassing Magic Immunity).",
                "• Permanent passive Immunity to Paralysis.",
                "",
                f"Experience Gained: +{xp_award:,} XP   •   {p.name} saved to disk.",
            ]
            if level_up_lines:
                b2_lines.append("")
                b2_lines.extend(level_up_lines[:3])

            beat2_prompt = PendingPrompt(
                kind="crimson_ghost_reward",
                title="A GIFT FROM THE PHANTOM",
                body="\n".join(b2_lines),
                options=[PromptOption("enter", "Claim the Cyclotrode Shard")],
                allow_cancel=False,
                context={"accent": [224, 52, 64]},
            )

            def _after_beat2(_c2: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
                self._clear_prompt(GameMode.EXPLORING)
                if aug_points > 0:
                    self._queue_augmentation(aug_points)
                return []

            self._set_prompt(beat2_prompt, _after_beat2, return_mode=GameMode.EXPLORING)
            return b2_events

        self._set_prompt(beat1_prompt, _after_beat1, return_mode=GameMode.COMBAT)
        return True

    def combat_attack(self) -> StepResult:
        """Execute a player melee attack during turn-based combat."""
        if self.mode != GameMode.COMBAT or self.player is None or self.active_monster is None:
            return self._finish([])
        p = self.player
        m = self.active_monster

        dmg, events = player_melee(p, m, self.rng)
        if dmg > 0:
            m.reduce_health(dmg)
        if self._check_crimson_ghost_threshold(events):
            return self._finish(events)
        if m.is_dead:
            events.extend(self._resolve_combat_victory(grant_loot=True))
            return self._finish(events)

        events.extend(self._finish_player_combat_turn())
        if self.mode == GameMode.COMBAT:
            self._record_combat_ticker(events)
        return self._finish(events)

    def combat_evade(self) -> StepResult:
        """Attempt to evade a solo, non-boss encounter (evaded regular monsters may give chase!)."""
        if self.mode != GameMode.COMBAT or self.player is None or self.active_monster is None:
            return self._finish([])
        p = self.player
        m = self.active_monster
        ok, log = attempt_evade(p, m, self.rng)
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [log]
        if ok:
            gpos = self.active_guardian_pos
            bchest = self.active_guardian_bonus_chest
            combat_tile = self.last_combat_tile or self._pick_combat_tile(gpos)
            self.active_monster = None
            self.active_guardian_pos = None
            self.active_guardian_bonus_chest = False
            self.last_combat_summary.clear()
            self.mode = GameMode.EXPLORING

            # Telengard-style pursuit roll for non-boss monsters (bosses & unique bounty targets stay anchored in their lairs!)
            if not m.is_boss and not m.bounty_id and self.floor is not None:
                pcfg = self.data.rules.get("osr_pursuit", {})
                base_dc = int(pcfg.get("evade_chase_base_dc", 7))
                depth_div = max(1, int(pcfg.get("evade_depth_bonus_divisor", 2)))
                depth_bonus = max(0, self.floor.level - 1) // depth_div
                chase_roll = self.rng.d20()
                chase_bonus = max(m.wisdom_modifier, m.intelligence_modifier) + depth_bonus
                chase_dc = base_dc + p.dexterity_modifier + p.stealth
                if chase_roll == 20 or (chase_roll != 1 and (chase_roll + chase_bonus) >= chase_dc):
                    rid = self.active_pursuer_room_id
                    if gpos is not None:
                        removed = self.floor.guardians.pop(gpos, None)
                        if removed is not None:
                            rid = int(removed["room_id"])
                    if self._begin_pursuit(m, combat_tile, guardian_room_id=rid, guardian_bonus_chest=bchest):
                        events.append(LogEvent(f"Footsteps scrape behind you — {m.named_ref} is giving chase!", "warning"))
            self.active_pursuer_room_id = None
            return self._finish(events)

        if not p.has_allies() and not m.is_boss:
            prefix = "You're rooted to the spot! "
            subline = log.text[len(prefix):] if log.text.startswith(prefix) else log.text
            beat_evs: list[LogEvent | AudioEvent | CombatFxEvent] = [
                log,
                AudioEvent("sfx", "spell_bind", loop=False),
                CombatFxEvent("status", "player", 0, (242, 108, 96), "ROOTED!"),
            ]

            def _after_rooted() -> list[LogEvent | AudioEvent | CombatFxEvent]:
                turn_evs = self._finish_player_combat_turn()
                if self.mode == GameMode.COMBAT:
                    self._record_combat_ticker(turn_evs)
                return turn_evs

            presented = self._present_combat_beats(
                [("You're rooted to the spot!", subline, beat_evs, True)],
                after=_after_rooted,
            )
            return self._finish(presented)

        events.extend(self._finish_player_combat_turn())
        if self.mode == GameMode.COMBAT:
            self._record_combat_ticker(events)
        return self._finish(events)

    def _finish_player_combat_turn(self) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """After player acts (and monster survived), run ally attacks then monster turn."""
        assert self.player is not None and self.active_monster is not None
        self._swapped_weapon_this_turn = False
        p = self.player
        m = self.active_monster
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []

        # 1. Active allies attack
        events.extend(allies_attack_turn(p, m, self.rng))
        if self._check_crimson_ghost_threshold(events):
            return events
        if m.is_dead:
            events.extend(self._resolve_combat_victory(grant_loot=True))
            return events

        # 2. Monster strikes player (+ end-of-turn ticks + paralyze)
        m_events = monster_turn_vs_player(m, p, self.rng, data=self.data)
        if p.invulnerable and p.hit_points <= 0:
            p.hit_points = 1
            m_events.append(LogEvent("Playtest Invulnerability catches you at 1 HP!", "system"))
        player_died = (p.hit_points <= 0)
        ally_events: list[LogEvent | AudioEvent | CombatFxEvent] = []
        if not player_died:
            # 3. Monster multi-attack vs allies
            ally_events = monster_turn_vs_allies(m, p, self.rng)

        beats = self._build_dramatic_turn_beats(
            m,
            m_events,
            ally_events=ally_events,
            is_opening=False,
            init_log=None,
            player_died=player_died,
        )
        if beats:
            events.extend(
                self._present_combat_beats(
                    beats,
                    after=(self._begin_death_saves if player_died else None),
                )
            )
            return events

        events.extend(m_events)
        events.extend(ally_events)
        if player_died:
            events.extend(self._begin_death_saves())
        return events

    def _mark_guardian_cleared(self, gpos: tuple[int, int]) -> None:
        """Remove a defeated room guardian from the floor and record its room ID as permanently cleared."""
        if self.player is None or self.floor is None:
            return
        ginfo = self.floor.guardians.pop(gpos, None)
        if ginfo is not None:
            rid = int(ginfo["room_id"])
            fkey = self.floor.floor_key
            cleared = self.player.cleared_rooms.setdefault(fkey, [])
            if rid not in cleared:
                cleared.append(rid)

    def _resolve_combat_victory(
        self,
        *,
        grant_loot: bool,
        exit_style: str | None = None,
    ) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Handle victory rewards, ally recovery, boss clues, loot prompts, and Queen finale."""
        assert self.player is not None and self.active_monster is not None
        p = self.player
        m = self.active_monster
        is_queen = (m.boss_kind == "queen")
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []

        # Hard invariant: The Crimson Ghost is beyond death and can NEVER be slain or counted in slain_counts.
        if m.id == "CrimsonGhost":
            m.hit_points = max(1, int(m.max_hit_points * 0.10))
            self._check_crimson_ghost_threshold(events)
            return events

        # End-of-turn ticks still apply unless final boss defeated
        if not is_queen:
            for cat, msg in p.apply_end_of_turn_ticks():
                events.append(LogEvent(msg, cat))
            if p.hit_points <= 0:
                if p.invulnerable:
                    # Playtest invulnerability catches lethal post-kill DoT at 1 HP and completes victory cleanly!
                    p.hit_points = 1
                    events.append(LogEvent("Playtest Invulnerability catches you at 1 HP!", "system"))
                else:
                    self.active_monster = None
                    self.active_guardian_pos = None
                    self.active_guardian_bonus_chest = False
                    self.mode = GameMode.EXPLORING
                    events.extend(self._begin_death_saves())
                    return events

        # Classic AD&D Doppelganger death reversion: stolen guise melts into its true body on death!
        if m.is_doppelganger and m.mimic_form is not None:
            stolen_lbl = str(m.mimic_form.get("label") or "its stolen guise")
            events.append(
                LogEvent(
                    f"As the killing blow lands, the stolen form of {stolen_lbl} dissolves into blackened water—revealing the Doppelganger's true, hideous corpse!",
                    "lore",
                )
            )
            m.mimic_form = None

        p.vanquished_foes += 1
        p.slain_counts[m.id] = int(p.slain_counts.get(m.id, 0)) + 1
        # Track notable boss kills so Fieldenberg townsfolk react to your deeds on return
        if m.is_boss or (m.boss_kind in ("exit", "queen", "mini", "guardian")) or m.id in (
            "SkeletonKing",
            "MorbidKing",
            "SpecterKing",
            "AncientDragon",
            "Leviathan",
            "WickedQueenJannbrielle",
            "TheDeafOne",
        ):
            p.last_slain_boss = m.display_name
            if m.display_name not in p.notable_slain_bosses:
                p.notable_slain_bosses.append(m.display_name)
        events.append(LogEvent(f"VICTORY! You vanquished {m.named_ref}!", "loot"))
        bounty_logs = self._advance_bounty_on_kill(m.id, m.display_name, bounty_id=m.bounty_id)
        events.extend(bounty_logs)
        bounty_completed_now = any("BOUNTY COMPLETE" in lg.text for lg in bounty_logs)

        # Allies heal to full and rally
        for ally in p.active_allies():
            ally.heal_full_and_rally()

        # Clear OSR guardian room so cleared chambers stay cleared (including pursuing guardians!)
        bonus_chest = self.active_guardian_bonus_chest
        if self.active_guardian_pos is not None:
            self._mark_guardian_cleared(self.active_guardian_pos)
        elif self.active_pursuer_room_id is not None and self.floor is not None:
            cleared = p.cleared_rooms.setdefault(self.floor.floor_key, [])
            if self.active_pursuer_room_id not in cleared:
                cleared.append(self.active_pursuer_room_id)
        self.active_pursuer_room_id = None

        # XP & Gold & Level Up (recorded immediately, with augmentation & spoils segmented after Victory pause)
        gold_award = m.gold if grant_loot else 0
        aug_points, lvl_logs = apply_xp_and_level_up(self.data, p, m.experience_award, gold_award, self.rng)
        events.extend(lvl_logs)

        # Exit guardian (or Depth 25 Act II boss The Deaf One) defeated: unseal & mark the floor exit!
        was_deaf_one = (m.id == "TheDeafOne" or m.boss_kind == "deaf_one")
        was_exit_guardian = (m.boss_kind == "exit") or (was_deaf_one and p.dungeon_level == 25)
        clue_events: list[LogEvent] = []
        if was_exit_guardian:
            exit_tag = f"level {p.dungeon_level} exit guardian"
            if exit_tag not in p.discovered_interactives:
                p.discovered_interactives.append(exit_tag)
            if self.floor is not None and "exit" in self.floor.landmarks:
                self.pending_exit_unseal_fx = {
                    "tile": self.floor.landmarks["exit"],
                    "floor_key": self.floor.floor_key,
                }
            if was_deaf_one:
                events.append(
                    LogEvent(
                        "The obsidian tuning-rings shatter into stardust! The abyssal stairway to Depth 26 — The Shattered Depths (Endless) — stands unsealed!",
                        "quantum",
                    )
                )
            else:
                events.append(
                    LogEvent(
                        f"The exit to Depth {p.dungeon_level + 1} is unsealed and marked on your map! You may continue exploring Depth {p.dungeon_level} or descend whenever ready.",
                        "lore",
                    )
                )
                clue_events = self._award_boss_clue()
                events.extend(clue_events)

        # Clear encounter state & capture victory metadata for the segmented Victory pause
        was_boss = m.is_boss
        boss_kind = (m.boss_kind or "").lower()
        slain_bounty_id = m.bounty_id
        slain_bounty_rank = (m.bounty_rank or "").lower()
        slain_id = m.id
        slain_level = m.level
        slain_name = m.display_name
        slain_ref = m.named_ref
        xp_award = m.experience_award
        self.active_monster = None
        self.active_guardian_pos = None
        self.active_guardian_bonus_chest = False

        if was_deaf_one and not p.deaf_one_slain:
            p.deaf_one_slain = True
            p.celebration_pending = True
            p.last_slain_boss = "The Deaf One, Architect of Silence"
            p.max_depth_reached = max(int(p.max_depth_reached), 25)
            p.clear_afflictions()
            p.hit_points = p.maximum_hit_points
            p.quantum_units = p.maximum_quantum_units
            # Award mythic Act II heirloom cloak (+5 Mantle of Silence)
            mantle = Item.from_catalog(self.data, "ElvenCloak")
            mantle.name = "Mantle of Silence +5"
            mantle.stealth += 5
            mantle.ac += 3
            mantle.buy_price = 4500
            mantle.sell_price = 2250
            placed_m, _ov_m = add_item_to_player_pack_or_overflow(self.data, p, mantle)
            if not placed_m:
                _stash_add_lossless(p.stash_grid, mantle)
                sync_legacy_views(p)
            save_game(p, save_dir=self.save_dir)
            events.append(
                LogEvent(
                    f"ACT II TRIUMPH — The Deaf One is silenced forever! Claimed the mythic Mantle of Silence +5. "
                    f"The Endless Shattered Depths (Depth 26+) are now open, and Fieldenberg awaits your triumphant return — {p.name} saved to disk.",
                    "quantum",
                )
            )

        if is_queen:
            # Final Act I Victory! Keep the live Depth 20 Throneroom rendered underneath the 4-act Queen Demise
            # -> Wyrd Sword Claim -> Vozzbozz Town Portal opening -> Close in Town -> Fieldenberg Celebration!
            queen_tile = self.last_combat_tile
            if queen_tile is None or queen_tile == (p.x, p.y):
                queen_tile = self._pick_combat_tile(None)
            self.pending_queen_demise = {
                "monster": m,
                "tile": queen_tile,
                "hero_tile": (p.x, p.y),
                "flip_x": (p.x < queen_tile[0]),
            }
            if p.wielded_weapon.id not in ("BareFists", "WeirdSword"):
                old_wep = p.wielded_weapon
                placed_w, _ov_w = add_item_to_player_pack_or_overflow(self.data, p, old_wep)
                if not placed_w:
                    _stash_add_lossless(p.stash_grid, old_wep)
                    sync_legacy_views(p)
            p.wielded_weapon = Item.from_catalog(self.data, "WeirdSword")
            p.clear_afflictions()
            p.hit_points = p.maximum_hit_points
            p.quantum_units = p.maximum_quantum_units
            for ally in p.active_allies():
                ally.heal_full_and_rally()
            p.queen_slain = True
            p.celebration_pending = True
            p.last_slain_boss = "Queen Jannbrielle the Wicked"
            p.max_depth_reached = max(int(p.max_depth_reached), 20)
            p.dungeon_level = 21
            p.in_a_pit = False
            p.town_portal_exists = False
            p.town_x, p.town_y = self.town.portal_return_tile
            # Save a safe Fieldenberg-arrival snapshot to disk immediately, then stay in Depth 20 in memory
            # so Vozzbozz's Town Portal visibly tears open in the throneroom before transporting the heroes home!
            p.in_town = True
            save_game(p, save_dir=self.save_dir)
            p.in_town = False
            events.append(
                LogEvent(
                    f"Queen Jannbrielle falls! You claim the legendary Wyrd Sword! Vozzbozz prepares a Town Portal home — {p.name} saved to disk.",
                    "quantum",
                )
            )
            events.extend(self._queue_cutscene("end_game", after=lambda: self._trigger_vozzbozz_victory_portal()))
            return events

        # Include any Level-Up / HP / Quantum gain lines cleanly in the Victory summary
        level_up_lines = [
            lg.text for lg in lvl_logs
            if not lg.text.startswith("Looted ") and not lg.text.startswith("Gained ")
        ]

        # 3-Tier Combat Victory Audio (zero overlap; bronze gong is reserved strictly for Boss Appearance intros):
        # 1. Choir ("Ahhhhhhh!" — victory_stinger): Boss victories (Kings, Prophets, Crimson Ghost, Stairway
        #    Guardians, Legendaries) AND Level-Ups
        # 2. Heroic mid-tier (victory_heroic — Dark Cello/Strings + Forged Iron Chime): come-from-behind wins
        #    (<=25% HP left or >=50% HP lost), over-leveled tough foes, dungeon Elites, & Elite/Captain bounties
        # 3. Everyday kills (victory_minor — muted medieval drum-thump & D minor chord)
        is_boss_victory = (
            (was_boss and boss_kind != "elite")
            or (slain_id == "CrimsonGhost")
            or (slain_bounty_rank == "legendary")
        )
        max_hp = max(1, p.maximum_hit_points)
        hp_lost = max(0, self._combat_start_hp - p.hit_points)
        is_come_from_behind = (p.hit_points / float(max_hp) <= 0.25) or (hp_lost >= max(1, int(max_hp * 0.50)))
        is_tough_foe = (slain_level >= p.level + 2)
        is_heroic_victory = (
            (boss_kind == "elite")
            or (bool(slain_bounty_id) and slain_bounty_rank != "legendary")
            or is_come_from_behind
            or is_tough_foe
        )

        if is_boss_victory or level_up_lines:
            events.append(AudioEvent("sfx", "victory_stinger", loop=False))
        elif is_heroic_victory:
            events.append(AudioEvent("sfx", "victory_heroic", loop=False))
        else:
            events.append(AudioEvent("sfx", "victory_minor", loop=False))

        if was_boss:
            events.append(AudioEvent("music", "pit" if p.in_a_pit else "dungeon", loop=True))

        if bounty_completed_now:
            events.append(AudioEvent("sfx", "gold_coins", loop=False))

        # Segmented Turn-Based Pacing: show a clean Victory pause BEFORE spoils/level-up/landmarks pop up!
        exit_copy = {
            "banish_rift": (f"{slain_name} Banished!", f"A Quantum Tunnel tears open and banishes {slain_ref} offworld!"),
            "flee_terror": (f"{slain_name} Routed!", f"{slain_name} flees in terror into the dark!"),
            "gravity_crush": (f"{slain_name} Erased!", f"{slain_name} is crushed into the Quantum singularity!"),
            "quantum_disentangle": (f"{slain_name} Disentangled!", f"{slain_name} is disentangled across all realities!"),
            "petrify_crumble": (f"{slain_name} Petrified!", f"{slain_name} is turned to lifeless stone!"),
        }
        v_title, v_lead = exit_copy.get(
            exit_style or "",
            (f"{slain_name} Slain!", f"You have vanquished {slain_ref}!"),
        )
        summary_lines = [
            v_lead,
            "",
            f"Experience Gained: +{xp_award} XP",
        ]
        if gold_award > 0:
            summary_lines.append(f"Gold Recovered: +{gold_award} GP")
        if level_up_lines:
            summary_lines.append("")
            summary_lines.extend(level_up_lines[:3])
        if bounty_logs:
            summary_lines.append("")
            summary_lines.append(bounty_logs[0].text)
        if was_exit_guardian:
            summary_lines.append("")
            summary_lines.append(f"The exit to Depth {p.dungeon_level + 1} is now unsealed and marked on your map!")
        slain_tile = self.last_combat_tile
        if slain_tile is None or slain_tile == (p.x, p.y):
            slain_tile = self._pick_combat_tile(None)

        # Option B (Diablo / Faery Tale Adventure style): drop any hoarded or spoils chest right onto
        # the dungeon flagstones where the monster fell so the player can click or walk onto it freely
        # with zero forced popup and zero jarring camera shift!
        dropped_chest_count = 0
        dropped_spoils_chest = False
        if grant_loot and self.floor is not None:
            lcfg = self.data.rules["loot"]
            fk = self.floor.floor_key
            if was_boss:
                if self.rng.d20() >= int(lcfg["boss_chest_dc"]):
                    dropped_spoils_chest = True
                    self._drop_hoard_chest(fk, slain_tile, "Among the fallen foe's spoils you spot a battered treasure chest!")
                    dropped_chest_count += 1
            else:
                if self.rng.d20() >= int(lcfg["regular_chest_dc"]):
                    dropped_spoils_chest = True
                    self._drop_hoard_chest(fk, slain_tile, "Among the fallen foe's spoils you spot a battered treasure chest!")
                    dropped_chest_count += 1
            if bonus_chest:
                hoard_msg = (
                    "In the slain guardian's remains is another chest!"
                    if dropped_spoils_chest
                    else "The slain guardian was hoarding a chest!"
                )
                self._drop_hoard_chest(fk, slain_tile, hoard_msg)
                dropped_chest_count += 1

        chest_loc_phrase = "beside the unsealed stairs" if was_exit_guardian else "where the foe fell"
        if dropped_chest_count == 1:
            summary_lines.append("")
            summary_lines.append(f"A shadowed ironbound chest glints on the flagstones {chest_loc_phrase}.")
        elif dropped_chest_count >= 2:
            summary_lines.append("")
            summary_lines.append(f"{dropped_chest_count} shadowed ironbound chests glint on the flagstones {chest_loc_phrase}.")
        if clue_events:
            summary_lines.append("")
            summary_lines.append(clue_events[0].text)

        victory_ctx = {"death_profile": exit_style} if exit_style else {}
        victory_prompt = PendingPrompt(
            kind="combat_victory",
            title=v_title,
            body="\n".join(summary_lines),
            options=[PromptOption("enter", "Continue")],
            allow_cancel=True,
            context=victory_ctx,
        )

        def _after_victory(choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            self._clear_prompt(GameMode.EXPLORING)
            after_events: list[LogEvent | AudioEvent | CombatFxEvent] = []
            if aug_points > 0:
                self._queue_augmentation(aug_points)
            if grant_loot:
                lcfg = self.data.rules["loot"]
                if was_boss:
                    drops = roll_loot_drops(self.data, p, self.rng, loot_dc=int(lcfg["boss_loot_dc"]))
                    after_events.extend(self._process_loot_items(drops, announce_auto=True))
                elif not dropped_spoils_chest:
                    drops = roll_loot_drops(self.data, p, self.rng, loot_dc=int(lcfg["regular_loot_dc"]))
                    after_events.extend(self._process_loot_items(drops, announce_auto=True))
                if dropped_chest_count > 0:
                    after_events.append(
                        LogEvent(
                            "A gleaming ironbound chest rests where the fallen foe stood — click or step onto it to claim its spoils.",
                            "loot",
                        )
                    )

            # If a guardian/ambush interrupted stepping onto a landmark, trigger it safely AFTER spoils/equip prompts
            if self.floor is not None:
                if self._post_prompt_queue or self.current_prompt is not None:
                    fl_now = self.floor
                    px_now, py_now = p.x, p.y
                    def _deferred_landmark() -> list[LogEvent | AudioEvent | CombatFxEvent]:
                        if self.floor is fl_now and (p.x, p.y) == (px_now, py_now):
                            lm_evs, _ = self._handle_landmarks(fl_now, px_now, py_now, reinteract=True)
                            return lm_evs
                        return []
                    self._post_prompt_queue.append(_deferred_landmark)
                else:
                    lm_events, _ = self._handle_landmarks(self.floor, p.x, p.y, reinteract=True)
                    after_events.extend(lm_events)
            return after_events

        self._set_prompt(victory_prompt, _after_victory, return_mode=GameMode.EXPLORING)
        return events

    def _enter_victory_mode(self) -> list[LogEvent]:
        """Enter the classic static victory state (kept for legacy tests & direct hooks)."""
        self.mode = GameMode.VICTORY
        return []

    def _trigger_vozzbozz_victory_portal(self) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Open Vozzbozz's automatic Town Portal in Depth 20, carry the heroes to Fieldenberg, and close it in town."""
        assert self.player is not None
        p = self.player
        p.in_town = True
        p.in_a_pit = False
        p.town_portal_exists = False
        p.celebration_pending = True
        self.mode = GameMode.TOWN
        self._place_in_town(self.town.portal_return_tile)
        save_game(p, save_dir=self.save_dir)
        self.pending_town_portal_fx = {
            "direction": "to_town",
            "level": 20,
            "in_pit": False,
            "floor_name": "Queen's Throne Chamber",
            "forced": False,
            "vozzbozz_victory_portal": True,
            "close_in_town": True,
        }
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            AudioEvent("sfx", "portal_warp", loop=False),
            LogEvent(
                "Vozzbozz sweeps his staff—a shimmering Town Portal tears open, carrying you and your companions "
                "straight to Fieldenberg Square before sealing shut behind you!",
                "quantum",
            ),
        ]
        events.extend(self._expire_shrine_blessing_on_town_return())
        return events

    def trigger_post_queen_celebration(self) -> StepResult:
        """Public hook fired by the graphical client once Vozzbozz's victory portal closes in Fieldenberg."""
        return self._finish(self._enter_post_queen_town_celebration())

    def _enter_post_queen_town_celebration(self) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Return the victorious hero and companions to Fieldenberg square and trigger the full-town celebration."""
        assert self.player is not None
        p = self.player
        p.in_town = True
        p.in_a_pit = False
        p.celebration_pending = False
        self.mode = GameMode.TOWN
        self._place_in_town(self.town.spawn_tile)
        self.pending_town_celebration = True
        events: list[LogEvent | AudioEvent | CombatFxEvent] = [
            AudioEvent("music", "final_victory", loop=True),
            AudioEvent("sfx", "victory_stinger", loop=False),
            LogEvent(
                f"TRIUMPH IN FIELDENBERG! As {p.name} and companions step into the square bearing the Wyrd Sword, "
                "townsfolk, Jenna, tavern patrons, Shannon, Lazarus, and the mountain ravens rush out in wild celebration!",
                "quantum",
            ),
            LogEvent(
                "ACT II UNLOCKED — Beneath the fallen Queen's Long Hallway, the Deaf One's Sanctum (Depths 21-25) beckons from the Black Mountain Crypt.",
                "lore",
            ),
        ]
        events.extend(self._expire_shrine_blessing_on_town_return())
        return events

    def _award_boss_clue(self) -> list[LogEvent]:
        """Unlock the next main-story Queen Jannbrielle clue & queue a crisp discovery modal on Floors 5, 10, and 15."""
        assert self.player is not None
        p = self.player
        m = self.data.lore_data["story_milestones"]
        # Trigger clues when slaying the biome exit guardians on Floors 5, 10, and 15 (or deeper if still missing)
        if not p.boss_hint_1 and p.dungeon_level >= int(m["boss_clue_1_floor"]):
            p.boss_hint_1 = True
            self._queue_outcome_prompt(
                "Story Clue Uncovered — The Crowned Sigil",
                [
                    "Stitched in coppery thread across the fallen guardian's cloak is a grim emblem: a crowned woman ringed by tiny skulls.",
                    "",
                    "Return to the Slumbering Bear Inn in Fieldenberg—Jenna or a keen-eyed stranger there may know whose banner you have crossed.",
                ],
                kind="story_clue",
            )
            return [LogEvent("CLUE FOUND: On the guardian's cloak is stitched a crowned woman ringed by skulls! Return to the Tavern in Fieldenberg.", "lore")]
        if p.boss_hint_1 and not p.boss_hint_2 and p.dungeon_level >= int(m["boss_clue_2_floor"]):
            p.boss_hint_2 = True
            self._queue_outcome_prompt(
                "Key Item Recovered — Ornate Runed Dagger",
                [
                    "Tucked into the fallen guardian's belt is an ornate dagger of remarkably fine craftsmanship—matching Vozzbozz's sealed parchment to the letter.",
                    "",
                    "You secure the Ornate Runed Dagger safely in your pack. Return to the Slumbering Bear Inn in Fieldenberg so matters may progress!",
                ],
                kind="story_clue",
            )
            return [LogEvent("KEY ITEM FOUND: You recover the Ornate Runed Dagger! Return to the Slumbering Bear Inn in Fieldenberg.", "lore")]
        if p.boss_hint_2 and not p.boss_hint_3 and p.dungeon_level >= int(m["boss_clue_3_floor"]):
            p.boss_hint_3 = True
            self._queue_outcome_prompt(
                "Story Clue Uncovered — The Winged Emblem",
                [
                    "Etched into the guardian's iron signet is a dark winged creature encircling the Queen's skull crown—its cold runes burning sharply into your memory.",
                    "",
                    "Seek Vozzbozz at the Slumbering Bear Inn in Fieldenberg before descending into the final vaults!",
                ],
                kind="story_clue",
            )
            return [LogEvent("CLUE FOUND: A dark emblem of a winged creature burns into your memory. Seek Vozzbozz at the Tavern!", "lore")]
        return []

    def _process_loot_items(self, items: list[Item], *, announce_auto: bool = False) -> list[LogEvent]:
        """Add rolled consumables directly to the belt and queue dropped equipment into the loot equip flow."""
        assert self.player is not None
        logs, summaries, equip_items = self._describe_found_items(items)
        equip_counts = Counter(eq.summary() for eq in equip_items)
        auto_bullets: list[str] = []
        for s in summaries:
            if equip_counts[s] > 0:
                equip_counts[s] -= 1
            else:
                auto_bullets.append(s)
        if announce_auto and auto_bullets:
            grouped = self._coalesce_loot_bullets(auto_bullets)
            self._queue_outcome_prompt(
                "Spoils Recovered!",
                ["Among the fallen foe's belongings you recover:", ""]
                + [f"  - {b}" for b in grouped],
                kind="chest_outcome",
            )
        for eq_it in equip_items:
            self._post_prompt_queue.append(lambda item=eq_it: self._open_equip_prompt(item))
        return logs

    def _open_equip_prompt(self, item: Item) -> list[LogEvent]:
        """Show a side-by-side comparison drawer allowing the player to equip, pack, or leave a found item."""
        assert self.player is not None
        p = self.player
        # Re-evaluate against currently equipped gear (and auto-apply rings/consumables) before opening prompt!
        ov_recheck: list[Item] = []
        still_upgrade, auto_logs = apply_found_item_auto(p, item, overflow=ov_recheck)
        if not still_upgrade:
            if ov_recheck:
                auto_logs.extend(self.drop_items_to_floor_satchel(ov_recheck, open_tray=False))
            body_lines = [lg.text for lg in auto_logs] or [f"{item.summary()} stowed in your pack."]
            prompt = PendingPrompt(
                kind="chest_outcome",
                title="Spoils Stowed",
                body="\n".join(body_lines),
                options=[PromptOption("enter", "Continue")],
                allow_cancel=True,
            )
            self._set_prompt(prompt, lambda _c: (self._clear_prompt() or []))
            return auto_logs

        current_map = {
            "Weapons": p.wielded_weapon,
            "Armor": p.armor,
            "Shields": p.shield,
            "Boots": p.boots,
            "Cloaks": p.cloak,
            "Rings of Regeneration": p.ring_of_reg,
            "Rings of Protection": p.ring_of_prot,
        }
        cur = current_map.get(item.item_type, p.wielded_weapon)

        prompt = PendingPrompt(
            kind="equip_sub",
            title="Treasure Found!",
            body=f"You have discovered {item.a_an} {item.summary()}!\nCurrently equipped: {cur.summary()}\nEquip it now?",
            options=[
                PromptOption("e", f"Equip {item.name}"),
                PromptOption("k", "Keep current loadout (stow in pack)"),
            ],
            allow_cancel=True,
        )

        def _handle(choice: str) -> list[LogEvent | AudioEvent]:
            self._clear_prompt()
            accept = choice in ("e", "y")
            ov_eq: list[Item] = []
            evs: list[LogEvent | AudioEvent] = list(equip_found_item(p, item, accept=accept, overflow=ov_eq))
            if ov_eq:
                evs.extend(self.drop_items_to_floor_satchel(ov_eq, open_tray=False))
            if accept:
                evs.insert(0, AudioEvent("sfx", "equip_gear", loop=False))
            return evs

        self._set_prompt(prompt, _handle)
        return []

    def _queue_augmentation(self, points: int) -> None:
        self._pending_augment_points += points
        for _ in range(points):
            self._post_prompt_queue.append(self._open_augment_prompt)

    def _open_augment_prompt(self) -> list[LogEvent]:
        """Present the level-up Ability Augmentation drawer letting the player permanently boost one core stat."""
        assert self.player is not None
        p = self.player
        stat_cap = p.effective_max_ability_score()
        stats = ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma")
        options = [
            PromptOption(
                str(i),
                (
                    f"{s.capitalize()} ({getattr(p, s)} -> {getattr(p, s) + 1})"
                    if getattr(p, s) < stat_cap
                    else f"{s.capitalize()} ({getattr(p, s)} — MAX)"
                ),
                enabled=(getattr(p, s) < stat_cap),
            )
            for i, s in enumerate(stats, start=1)
        ]
        if not any(o.enabled for o in options):
            self._pending_augment_points = 0
            return []

        rem = max(1, self._pending_augment_points)
        pts_word = "Point" if rem == 1 else "Points"
        prompt = PendingPrompt(
            kind="augment",
            title=f"Ability Augmentation ({rem} {pts_word} Left)",
            body=(
                "Your understanding of Quantum Wyrdness and battle deepens.\n"
                f"Attribute Points Remaining to Spend: {rem}\n\n"
                f"Choose an attribute to raise by +1 (max {stat_cap}):"
            ),
            options=options,
            context={"points_remaining": rem},
        )

        def _handle(choice: str) -> list[LogEvent]:
            if choice.isdigit():
                idx = int(choice) - 1
                if 0 <= idx < len(stats):
                    stat = stats[idx]
                    if getattr(p, stat) < stat_cap:
                        old_v, new_v, con_b = p.apply_ability_delta(stat, 1, max_cap=stat_cap)
                        self._pending_augment_points = max(0, self._pending_augment_points - 1)
                        self._clear_prompt()
                        if not p.in_town:
                            self._update_fov()
                        logs = [LogEvent(f"Augmented {stat.capitalize()}: {old_v} -> {new_v}!", "quantum")]
                        if con_b:
                            logs.append(LogEvent("Increased Constitution raised your Max HP and restored you to full health!", "heal"))
                        if stat in ("intelligence", "wisdom"):
                            qu_delta = p.recalculate_max_qu(self.data)
                            if qu_delta > 0:
                                logs.append(
                                    LogEvent(
                                        f"Deepened {stat.capitalize()} expanded your Quantum reserve by +{qu_delta} Max QU ({p.maximum_quantum_units} total)!",
                                        "quantum",
                                    )
                                )
                        return logs
            return [LogEvent(f"Select an attribute below {stat_cap}.", "warning")]

        self._set_prompt(prompt, _handle, return_mode=(GameMode.TOWN if p.in_town else GameMode.EXPLORING))
        return []

    # -----------------------------------------------------------------------
    # Non-Blocking D&D 5e Death Saves
    # -----------------------------------------------------------------------

    def _current_ambient_music_track(self) -> str:
        """Return the music track matching the player's active encounter or location."""
        if self.active_monster is not None and self.active_monster.is_boss:
            if self.active_monster.boss_kind == "king":
                return "king_boss"
            if self.active_monster.boss_kind == "queen":
                return "queen_confrontation"
            return "boss"
        if self.player is not None:
            if self.player.in_a_pit:
                return "pit"
            if self.player.in_town:
                return "town"
        return "dungeon"

    def _begin_death_saves(self) -> list[LogEvent | AudioEvent | CombatFxEvent]:
        """Initialize the 3-success / 3-failure OSR Death Saving Throw sequence when HP drops to 0."""
        if self.player is not None and self.player.invulnerable:
            self.player.hit_points = 1
            return [LogEvent("Playtest Invulnerability catches you at 1 HP!", "system")]
        self._ds_successes = 0
        self._ds_failures = 0
        self._ds_last_roll = "Awaiting first Death Saving Throw..."
        self._show_death_save_prompt()
        return [
            AudioEvent("sfx", "death_save_enter", loop=False),
            AudioEvent("music", "sad_cello", loop=True),
            LogEvent("You collapse to the cold stone! Roll Death Saving Throws to cling to life!", "warning"),
        ]

    def _show_death_save_prompt(self) -> None:
        """Render the Death Saving Throw drawer and resolve stabilize vs. permanent fall on each d20 roll."""
        prompt = PendingPrompt(
            kind="death_save",
            title="On the Brink of Death",
            body=(
                "You lie bleeding on the cold stone.\n"
                "Roll 1d20: 10+ succeeds, Nat 20 revives at 1 HP, Nat 1 counts as 2 failures."
            ),
            portrait="cutscene.grim_reaper",
            options=[PromptOption("r", "Roll Death Saving Throw (1d20)")],
            context={
                "successes": self._ds_successes,
                "failures": self._ds_failures,
                "last_roll": self._ds_last_roll,
            },
        )

        def _handle(_choice: str) -> list[LogEvent | AudioEvent | CombatFxEvent]:
            assert self.player is not None
            prev_s = self._ds_successes
            status, self._ds_successes, self._ds_failures, log = roll_death_save(
                self._ds_successes, self._ds_failures, self.rng
            )
            self._ds_last_roll = log.text
            passed = (status == "revived" or self._ds_successes > prev_s)
            events: list[LogEvent | AudioEvent | CombatFxEvent] = [
                AudioEvent("sfx", "death_save_pass" if passed else "death_save_fail", loop=False),
                log,
            ]
            if status == "revived":
                self.player.hit_points = 1
                self._clear_prompt()
                events.append(AudioEvent("music", self._current_ambient_music_track(), loop=True))
                return events
            if status == "dead":
                self.current_prompt = None
                self._prompt_handler = None
                self.active_monster = None
                self.mode = GameMode.GAME_OVER
                events.extend(self._queue_cutscene("death", after=lambda: self._enter_game_over()))
                return events
            self._show_death_save_prompt()
            return events

        self._set_prompt(prompt, _handle)

    def _enter_game_over(self) -> list[LogEvent]:
        self.mode = GameMode.GAME_OVER
        return []

    # -----------------------------------------------------------------------
    # Playtest Sandbox Mode (activated only for magic playtest hero names)
    # -----------------------------------------------------------------------

    def _apply_playtest_loadout(self, p: PlayerState) -> None:
        """Equip a Playtest Sandbox hero with all 29 spells, full arsenal, and godmode safety."""
        p.is_playtest = True
        p.invulnerable = True
        p.level = 10
        p.quantum_level = 6
        p.acumen = 4
        p.extra_attack = True
        p.strength = 20
        p.dexterity = 20
        p.constitution = 20
        p.intelligence = 20
        p.wisdom = 20
        p.charisma = 20
        p.maximum_hit_points = 360
        p.hit_points = 360
        p.maximum_quantum_units = 260
        p.quantum_units = 260
        p.gold = 5000
        p.town_portals = BELT_SLOT_CAP
        p.potions_of_healing = BELT_SLOT_CAP
        p.elixirs = BELT_SLOT_CAP
        p.antidotes = BELT_SLOT_CAP
        p.potions_of_strength = BELT_SLOT_CAP
        p.wielded_weapon = Item.from_catalog(self.data, "ShortSword")
        p.armor = Item.from_catalog(self.data, "ScaleMail")
        p.shield = Item.from_catalog(self.data, "KiteShield")
        p.boots = Item.from_catalog(self.data, "ElvenBoots")
        p.cloak = Item.from_catalog(self.data, "ElvenCloak")
        p.pack_grid.entries.clear()
        self._stock_playtest_arsenal(p)
        # Keep 2 tidy 1x1 reserves + 1 starter 2x1 CampKit in the 10x4 pack (leaving a clean 2x2 bay at (8,2) open!)
        add_consumable_to_player(self.data, p, "potions_of_healing", 1)
        add_consumable_to_player(self.data, p, "town_portals", 1)
        if "CampKit" in self.data.items:
            p.pack_grid.add_auto(Item.from_catalog(self.data, "CampKit"))
        sync_legacy_views(p)

    def _stock_playtest_arsenal(self, p: PlayerState) -> None:
        """Place a diverse showcase in the Playtest hero's 10×4 pack and the rest in Fieldenberg's 10×8 Iron Coffer."""
        # First 9 items occupy 31/40 cells across all 5 gear types (leaving 9 free cells for reserve potions & dragging!)
        pack_showcase = [
            "WeirdSword",
            "QuantumSword",
            "ElvishGreatAxe",
            "BroadSword",
            "BattleAxe",
            "FullPlate",
            "QuantumTowerShield",
            "AncestralFootsteps",
            "ElvenCloak",
        ]
        stash_showcase = [
            "ShortSword",
            "GreatSword",
            "ShortAxe",
            "GreatAxe",
            "ElvishGreatSword",
            "QuantumAxe",
            "PaddedArmor",
            "LeatherArmor",
            "StuddedLeatherArmor",
            "ScaleMail",
            "HalfPlate",
            "Buckler",
            "KiteShield",
            "TowerShield",
            "LeatherBoots",
            "ElvenBoots",
            "CanvasCloak",
        ]
        existing_ids = {e.item.id for e in p.pack_grid.entries} | {e.item.id for e in p.stash_grid.entries}
        for item_id in pack_showcase:
            if item_id not in self.data.items or item_id in existing_ids:
                continue
            it = Item.from_catalog(self.data, item_id)
            if p.pack_grid.add_auto(it) is None:
                _stash_add_lossless(p.stash_grid, it)
            existing_ids.add(item_id)
        for item_id in stash_showcase:
            if item_id not in self.data.items or item_id in existing_ids:
                continue
            it = Item.from_catalog(self.data, item_id)
            _stash_add_lossless(p.stash_grid, it)
            existing_ids.add(item_id)
        sync_legacy_views(p)

    def playtest_action(self, action: str, arg: str = "") -> StepResult:
        """Execute a Playtest Sandbox command (warp depth, spawn monster, heal, toggle invulnerable, recruit allies)."""
        if self.player is None or not self.player.is_playtest:
            return self._finish([])
        p = self.player
        events: list[LogEvent | AudioEvent | CombatFxEvent] = []

        if action == "toggle_invulnerable":
            p.invulnerable = not p.invulnerable
            state_txt = "ON (cannot die — HP floors at 1)" if p.invulnerable else "OFF (mortality & Death Saves active)"
            events.append(LogEvent(f"Playtest Invulnerability: {state_txt}.", "system"))
            return self._finish(events)

        if action == "full_restore":
            p.hit_points = p.maximum_hit_points
            p.quantum_units = p.maximum_quantum_units
            p.clear_afflictions()
            events.append(AudioEvent("sfx", "spell_heal", loop=False))
            events.append(CombatFxEvent("heal", "player", p.maximum_hit_points, (110, 245, 165), "FULL RESTORE", source="player", effect_id="quantum_medicine"))
            events.append(LogEvent(f"Playtest Restore: {p.hit_points} HP & {p.quantum_units} QP restored.", "system"))
            return self._finish(events)

        if action == "recruit_allies":
            p.torbron_ally = True
            p.magnus_ally = True
            p.vozzbozz_ally = True
            p.sikira_ally = True
            for ally in p.allies.values():
                ally.recruited = True
                ally.alive = True
                ally.retreating = False
                ally.hit_points = ally.maximum_hit_points
            events.append(AudioEvent("sfx", "level_up", loop=False))
            events.append(LogEvent("Playtest Sandbox: Tor'Bron, Magnus, Vozzbozz, and Si'kira join your party!", "system"))
            return self._finish(events)

        if action == "stock_all_gear":
            self._stock_playtest_arsenal(p)
            for attr in ("town_portals", "potions_of_healing", "elixirs"):
                need = max(0, 4 - total_consumable_count(p, attr))
                if need > 0:
                    add_consumable_to_player(self.data, p, attr, need)
            p.gold = max(p.gold, 5000)
            events.append(AudioEvent("sfx", "equip_gear", loop=False))
            events.append(LogEvent("Playtest Arsenal restocked across your 10×4 pack & Fieldenberg Iron Coffer! Press [I] to open Gear.", "system"))
            return self._finish(events)

        if action == "warp_town":
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.pursuer = None
            self.current_prompt = None
            self._prompt_handler = None
            p.in_town = True
            p.in_a_pit = False
            self.mode = GameMode.TOWN
            self._place_in_town(self.town.spawn_tile)
            events.append(AudioEvent("sfx", "portal_warp", loop=False))
            events.append(AudioEvent("music", "town", loop=True))
            events.append(LogEvent("Playtest Warp: Returned to the town of Fieldenberg.", "system"))
            events.extend(self._expire_shrine_blessing_on_town_return())
            return self._finish(events)

        if action == "warp_depth":
            target_lvl = max(1, min(30, int(arg or "1")))
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.pursuer = None
            self.current_prompt = None
            self._prompt_handler = None
            p.in_town = False
            p.in_a_pit = False
            p.first_descent_done = True
            if target_lvl >= 21:
                p.queen_slain = True
            if target_lvl >= 26:
                p.deaf_one_slain = True
            p.dungeon_level = target_lvl
            fl = self._load_current_floor(update_fov=False)
            sx, sy = fl.landmarks.get("staircase", (fl.width // 2, fl.height // 2))
            p.x, p.y = sx, sy
            self._update_fov()
            self.mode = GameMode.EXPLORING
            events.append(AudioEvent("sfx", "stairs_descend", loop=False))
            events.append(AudioEvent("music", self._current_ambient_music_track(), loop=True))
            events.append(LogEvent(f"Playtest Warp: Arrived at Dungeon Depth {target_lvl}.", "system"))
            return self._finish(events)

        if action == "warp_lair":
            lair_id = (arg or "").strip().lower()
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.pursuer = None
            self.current_prompt = None
            self._prompt_handler = None
            self.current_cutscene = None
            self._cutscene_after = None
            self._cutscene_queue.clear()
            self.pending_queen_demise = None
            p.in_town = False
            p.in_a_pit = False
            p.first_descent_done = True
            # Ensure full Fellowship is present so 5-wide abreast march shines right away!
            if not p.active_allies():
                p.torbron_ally = p.magnus_ally = p.vozzbozz_ally = p.sikira_ally = True
                for ally in p.allies.values():
                    ally.recruited = True
                    ally.alive = True
                    ally.retreating = False
                    ally.hit_points = ally.maximum_hit_points
            if lair_id == "ash_crucible":
                p.queen_slain = True
                p.discovered_interactives = [t for t in p.discovered_interactives if t != "level 24 exit"]
                p.dungeon_level = 24
                fl = self._load_current_floor(update_fov=False)
                p.x, p.y = (9, 13) if fl.is_walkable(9, 13) else fl.landmarks.get("staircase", (9, 20))
                self._update_fov()
                self.mode = GameMode.EXPLORING
                events.append(AudioEvent("sfx", "stairs_descend", loop=False))
                events.append(AudioEvent("music", self._current_ambient_music_track(), loop=True))
                events.append(LogEvent("Playtest Lair: Arrived on the iron war-bridge of The Ash Autokrator's Cinder-Iron Crucible (Depth 24).", "quantum"))
                return self._finish(events)
            if lair_id == "deaf_sanctum":
                p.queen_slain = True
                p.deaf_one_slain = False
                p.discovered_interactives = [t for t in p.discovered_interactives if t != "level 25 exit"]
                p.dungeon_level = 25
                fl = self._load_current_floor(update_fov=False)
                # Place at southern Alabaster Stairway threshold looking straight North into the Sunken Cathedral of Silence!
                p.x, p.y = (9, 13) if fl.is_walkable(9, 13) else fl.landmarks.get("staircase", (9, 20))
                self._update_fov()
                self.mode = GameMode.EXPLORING
                events.append(AudioEvent("sfx", "stairs_descend", loop=False))
                events.append(AudioEvent("music", self._current_ambient_music_track(), loop=True))
                events.append(LogEvent("Playtest Lair: Arrived at the threshold of The Deaf One's Sunken Cathedral of Silence (Depth 25).", "quantum"))
                return self._finish(events)
            if lair_id == "crimson_sanctum":
                p.queen_slain = True
                p.deaf_one_slain = True
                if int(p.crimson_ghost_stage) >= 3:
                    p.crimson_ghost_stage = 1
                p.dungeon_level = 26
                fl = self._load_current_floor(update_fov=False)
                # Place at northern end of Shattered Bridge looking straight North across the Cyclotrode Rift Sanctum!
                p.x, p.y = (9, 13) if fl.is_walkable(9, 13) else fl.landmarks.get("staircase", (9, 19))
                self._update_fov()
                self.mode = GameMode.EXPLORING
                events.append(AudioEvent("sfx", "crimson_surge", loop=False))
                events.append(AudioEvent("music", self._current_ambient_music_track(), loop=True))
                events.append(LogEvent("Playtest Lair: Arrived at The Crimson Ghost's Cyclotrode Rift Sanctum (Depth 26).", "quantum"))
                return self._finish(events)
            # Default: Queen's Hallway (Depth 20) — start right at the Southern staircase so you can walk the 5-wide approach!
            p.queen_slain = False
            p.discovered_interactives = [t for t in p.discovered_interactives if t != "wicked_queen"]
            for done_tag in ("encounter_the_party", "level 20 elite", "level 20 legendary"):
                if done_tag not in p.discovered_interactives:
                    p.discovered_interactives.append(done_tag)
            p.dungeon_level = 20
            fl = self._load_current_floor(update_fov=False)
            sx, sy = fl.landmarks.get("staircase", (9, 32))
            p.x, p.y = sx, sy
            self._update_fov()
            self.mode = GameMode.EXPLORING
            events.append(AudioEvent("sfx", "stairs_descend", loop=False))
            events.append(AudioEvent("music", self._current_ambient_music_track(), loop=True))
            events.append(LogEvent("Playtest Lair: Arrived at the southern entrance of the 5-wide Long Hallway (Depth 20). March north toward the Throne of Bone!", "quantum"))
            return self._finish(events)

        if action == "spawn_monster":
            mid = arg.strip()
            if mid not in self.data.monsters:
                events.append(LogEvent(f"Unknown playtest monster: {mid}", "warning"))
                return self._finish(events)
            # Ensure we are in dungeon exploration so the encounter renders right on the dungeon floor
            if p.in_town or self.floor is None:
                p.in_town = False
                p.in_a_pit = False
                p.first_descent_done = True
                fl = self._load_current_floor(update_fov=False)
                sx, sy = fl.landmarks.get("staircase", (fl.width // 2, fl.height // 2))
                p.x, p.y = sx, sy
                self._update_fov()
            self.current_prompt = None
            self._prompt_handler = None
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.mode = GameMode.EXPLORING
            if mid == "CrimsonGhost":
                cg_kind = "crimson_ghost_duel2" if int(p.crimson_ghost_stage) >= 2 else "crimson_ghost_duel1"
                events.extend(self._start_encounter(cg_kind, monster_id="CrimsonGhost"))
            else:
                events.extend(self._start_encounter("regular", monster_id=mid))
            return self._finish(events)

        if action == "crimson_ghost_apparition":
            if p.in_town or self.floor is None:
                p.in_town = False
                p.in_a_pit = False
                p.first_descent_done = True
                fl = self._load_current_floor(update_fov=False)
                sx, sy = fl.landmarks.get("staircase", (fl.width // 2, fl.height // 2))
                p.x, p.y = sx, sy
                self._update_fov()
            self.current_prompt = None
            self._prompt_handler = None
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.mode = GameMode.EXPLORING
            events.extend(self._start_encounter("crimson_ghost_apparition", monster_id="CrimsonGhost"))
            return self._finish(events)

        if action == "crimson_ghost_respect":
            if "CrimsonGhost" not in p.encountered_monsters:
                p.encountered_monsters.append("CrimsonGhost")
            p.crimson_ghost_stage = 3
            p.has_cyclotrode_shard = True
            events.append(AudioEvent("sfx", "crimson_surge", loop=False))
            events.append(
                LogEvent(
                    "Playtest Sandbox: Crimson Ghost arc set to BEYOND DEATH (Stage 3) — Cyclotrode Shard acquired and Memorial Cairn skull etched!",
                    "quantum",
                )
            )
            return self._finish(events)

        if action == "set_town_stage":
            if arg.strip().lower() == "next":
                nxt = (p.town_expansion_stage + 1) % 5
            else:
                try:
                    nxt = max(0, min(4, int(arg or "0")))
                except ValueError:
                    nxt = 0
            p.town_expansion_stage = nxt
            p.delved_since_construction = False
            if p.in_town:
                self._place_in_town((p.town_x, p.town_y))
            stage_names = {
                0: "Stage 0 (Besieged Fieldenberg)",
                1: "Stage 1 (Curio Stall Scaffolding)",
                2: "Stage 2 (Oswin's Curio Cart Open)",
                3: "Stage 3 (Forge Annex Scaffolding)",
                4: "Stage 4 (Prospering Fieldenberg & Masterwork Tempering)",
            }
            events.append(LogEvent(f"Playtest Town Expansion: {stage_names[nxt]}.", "system"))
            return self._finish(events)

        if action == "trigger_celebration":
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.pursuer = None
            self.current_prompt = None
            self._prompt_handler = None
            p.in_town = True
            p.in_a_pit = False
            p.queen_slain = True
            self.mode = GameMode.TOWN
            self._place_in_town(self.town.spawn_tile)
            self.pending_town_celebration = True
            events.append(AudioEvent("sfx", "victory_boss", loop=False))
            events.append(AudioEvent("music", "town", loop=True))
            events.append(LogEvent("Fieldenberg erupts in jubilant celebration! Townsfolk, Jenna, bar patrons, Shannon, Lazarus, and the ravens rush to greet you!", "victory"))
            return self._finish(events)

        if action == "trigger_poe_toaster":
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.pursuer = None
            self.current_prompt = None
            self._prompt_handler = None
            p.in_town = True
            p.in_a_pit = False
            self.mode = GameMode.TOWN
            # Set Fieldenberg clock to 01:19 AM (January 19 pre-dawn vigil) and place hero beside the cemetery lane
            day_base = (int(p.world_minutes) // 1440) * 1440
            p.world_minutes = float(day_base + 79)
            p.poe_offering_ready = False
            p.poe_toaster_rolled_this_visit = True
            self._place_in_town((9, 30))
            self.pending_poe_toaster = True
            events.append(AudioEvent("music", "town", loop=True))
            events.append(
                LogEvent(
                    "In the hushed pre-dawn chill of the necropolis, a tall figure in a black greatcoat and white scarf emerges from the western pines...",
                    "lore",
                )
            )
            return self._finish(events)

        if action == "spawn_peewee":
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.pursuer = None
            self.current_prompt = None
            self._prompt_handler = None
            self.pending_peewee_cutscene = None
            if p.in_town or self.floor is None:
                p.in_town = False
                p.in_a_pit = False
                p.first_descent_done = True
                p.dungeon_level = max(1, int(p.dungeon_level))
                fl = self._load_current_floor(update_fov=False)
                sx, sy = fl.landmarks.get("staircase") or fl.spawn_tile
                p.x, p.y = sx, sy
                self._update_fov()
            else:
                fl = self.floor
            self.mode = GameMode.EXPLORING
            tile = self._pick_peewee_spawn_tile(fl, near_player=True)
            if tile is not None:
                self.peewee_actor = {
                    "floor_key": fl.floor_key,
                    "tile": tile,
                    "home_tile": tile,
                    "patrol_tiles": self._build_peewee_patrol_tiles(fl, tile, exclude={(p.x, p.y)}),
                    "sandbox": True,
                }
                events.append(AudioEvent("sfx", "peewee_shuffle", loop=False))
                events.append(
                    LogEvent(
                        "Playtest Sandbox: A remarkably short figure in an oversized grey-green trenchcoat "
                        "shuffles into view nearby!",
                        "lore",
                    )
                )
            else:
                events.append(LogEvent("Playtest Sandbox: No clear tile nearby to spawn Pee-wee.", "warning"))
            return self._finish(events)

        if action == "trigger_queen_demise":
            # Stage the full Depth 20 Long Hallway Queen Demise climax -> Companion Rally -> end_game -> Town Celebration!
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.pursuer = None
            self.current_prompt = None
            self._prompt_handler = None
            p.in_town = False
            p.in_a_pit = False
            p.first_descent_done = True
            p.dungeon_level = 20
            fl = self._load_current_floor(update_fov=False)
            qx, qy = fl.landmarks.get("wicked_queen", (9, 5))
            # Stage South of Queen Jannbrielle looking North up onto her Bone & Obsidian Throne Dais!
            hx, hy = (qx, qy + 1) if fl.is_walkable(qx, qy + 1) else (qx, qy)
            p.x, p.y = hx, hy
            if "wicked_queen" not in p.discovered_interactives:
                p.discovered_interactives.append("wicked_queen")
            # Ensure the full iconic party stands beside the Hero in the Throne Chamber for the Act IV Victory Rally
            if not p.active_allies():
                p.torbron_ally = p.magnus_ally = p.vozzbozz_ally = p.sikira_ally = True
                for ally in p.allies.values():
                    ally.recruited = True
                    ally.alive = True
                    ally.retreating = False
                    ally.hit_points = ally.maximum_hit_points
            self._update_fov()
            q_tile = (qx, qy) if fl.is_walkable(qx, qy) else self._pick_combat_tile(None)
            queen = spawn_monster_for_encounter(self.data, p, "queen", self.rng, monster_id="WickedQueenJannbrielle")
            queen.hit_points = 0
            self.pending_queen_demise = {
                "monster": queen,
                "tile": q_tile,
                "hero_tile": (p.x, p.y),
                "flip_x": (p.x < q_tile[0]),
            }
            if p.wielded_weapon.id not in ("BareFists", "WeirdSword"):
                old_wep = p.wielded_weapon
                placed_w, _ov_w = add_item_to_player_pack_or_overflow(self.data, p, old_wep)
                if not placed_w:
                    _stash_add_lossless(p.stash_grid, old_wep)
                    sync_legacy_views(p)
            p.wielded_weapon = Item.from_catalog(self.data, "WeirdSword")
            p.queen_slain = True
            p.celebration_pending = True
            p.last_slain_boss = "Queen Jannbrielle the Wicked"
            p.max_depth_reached = max(int(p.max_depth_reached), 20)
            p.dungeon_level = 21
            p.in_town = False
            p.town_portal_exists = False
            p.town_x, p.town_y = self.town.portal_return_tile
            events.append(
                LogEvent(
                    "Playtest Climax: Wicked Queen Jannbrielle falls in the Long Hallway! Watch her scepter drop, ash-cloaked collapse, Wyrd Sword claim, Vozzbozz Town Portal, and Fieldenberg celebration!",
                    "quantum",
                )
            )
            events.extend(self._queue_cutscene("end_game", after=lambda: self._trigger_vozzbozz_victory_portal()))
            return self._finish(events)

        if action == "trigger_deaf_one_victory":
            # Stage the Act II Deaf One Rotunda (Depth 25) victory: collapse FX -> Depth 26 unseal -> Mantle of Silence +5!
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.pursuer = None
            self.current_prompt = None
            self._prompt_handler = None
            p.in_town = False
            p.in_a_pit = False
            p.first_descent_done = True
            p.queen_slain = True
            p.deaf_one_slain = False
            p.dungeon_level = 25
            fl = self._load_current_floor(update_fov=False)
            ex, ey = fl.landmarks.get("exit", (9, 5))
            hx, hy = (ex, ey + 1) if fl.is_walkable(ex, ey + 1) else (ex, ey)
            p.x, p.y = hx, hy
            self._update_fov()
            self.mode = GameMode.EXPLORING
            events.extend(self._start_encounter("deaf_one", guardian_pos=(ex, ey), monster_id="TheDeafOne"))
            if self.active_monster is not None:
                m_deaf = self.active_monster
                self.pending_deaf_one_fall = {"monster": m_deaf, "tile": (ex, ey)}
                m_deaf.hit_points = 0
                events.extend(self._resolve_combat_victory(grant_loot=True))
            return self._finish(events)

        if action in ("trigger_crimson_duel1_end", "trigger_crimson_duel2_victory"):
            # Stage the Act III Crimson Sanctum (Depth 26) Duel 1 Dematerialize or Duel 2 Full-Might Surge & Respect Climax!
            is_duel2 = action == "trigger_crimson_duel2_victory"
            self.active_monster = None
            self.active_guardian_pos = None
            self.last_combat_tile = None
            self.pursuer = None
            self.current_prompt = None
            self._prompt_handler = None
            p.in_town = False
            p.in_a_pit = False
            p.first_descent_done = True
            p.queen_slain = True
            p.deaf_one_slain = True
            p.crimson_ghost_stage = 2 if is_duel2 else 1
            if is_duel2:
                p.has_cyclotrode_shard = False
            p.dungeon_level = 26
            fl = self._load_current_floor(update_fov=False)
            fx, fy = fl.landmarks.get("crimson_ghost_focal", (9, 5))
            hx, hy = (fx, fy + 1) if fl.is_walkable(fx, fy + 1) else (fx, fy)
            p.x, p.y = hx, hy
            self._update_fov()
            self.mode = GameMode.EXPLORING
            cg_kind = "crimson_ghost_duel2" if is_duel2 else "crimson_ghost_duel1"
            events.extend(self._start_encounter(cg_kind, guardian_pos=(fx, fy), monster_id="CrimsonGhost"))
            if self.active_monster is not None:
                self.active_monster.hit_points = 1
                self._check_crimson_ghost_threshold(events)
            return self._finish(events)

        return self._finish(events)
