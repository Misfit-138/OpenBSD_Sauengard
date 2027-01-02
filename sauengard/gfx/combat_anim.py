"""Turn-based Player Combat Animations & All 29 Quantum Spell VFX for Sauengard.

Cleanly separates:
- Weapon archetype animation specs (all 11 weapons + Bare Fists + enchantment blade trails).
- All 29 Quantum Wyrdness spells mapped onto bespoke dark-fantasy visual effect families.
- `CombatAnimManager`: turn-beat sequencer that drives hero combat poses, lunge/recoil offsets,
  monster hit-impact recoil/flash, brief combat input lock, and world-space slash/spell VFX.

Designed so Phase 2 (monster attack animations & ally combat beats) can append directly to the
same beat queue without restructuring `DungeonRenderer` or `SauengardApp`.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Callable

import pygame

from sauengard.core.events import CombatFxEvent


# ---------------------------------------------------------------------------
# Weapon Archetype Specs (All 11 Weapons + Bare Fists)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class WeaponAnimSpec:
    """Visual animation style and trail/glow palette for a player or companion weapon class."""
    style: str  # "slash", "heavy_slash", "chop", "jab"
    trail_rgb: tuple[int, int, int]
    glow_rgb: tuple[int, int, int]
    duration: float
    arc_radius: float


def weapon_anim_spec(weapon_id: str) -> WeaponAnimSpec:
    """Resolve melee swing style, enchantment blade/blunt trail color, and timing for any weapon ID."""
    wl = (weapon_id or "").lower()
    if not wl or "bare" in wl or "fist" in wl:
        return WeaponAnimSpec("jab", (245, 225, 190), (225, 180, 120), 0.28, 22.0)
    if "obsidian" in wl and "maul" in wl:
        return WeaponAnimSpec("chop", (202, 134, 255), (126, 62, 224), 0.40, 46.0)
    if "maul" in wl:
        return WeaponAnimSpec("chop", (236, 206, 164), (186, 132, 74), 0.39, 44.0)
    if "quantum" in wl and "flail" in wl:
        return WeaponAnimSpec("chop", (212, 152, 255), (150, 74, 255), 0.37, 42.0)
    if "elven" in wl and "flail" in wl:
        return WeaponAnimSpec("chop", (195, 248, 246), (112, 218, 222), 0.35, 40.0)
    if "morning" in wl or "flail" in wl or "mace" in wl:
        return WeaponAnimSpec("chop", (238, 214, 178), (196, 148, 92), 0.34, 38.0)
    if "quantum" in wl and "axe" in wl:
        return WeaponAnimSpec("chop", (205, 155, 255), (145, 78, 255), 0.36, 40.0)
    if "quantum" in wl:
        return WeaponAnimSpec("heavy_slash", (175, 188, 255), (125, 95, 255), 0.36, 42.0)
    if "weird" in wl or "wyrd" in wl:
        return WeaponAnimSpec("heavy_slash", (222, 136, 255), (168, 52, 240), 0.36, 41.0)
    if "elvish" in wl and "axe" in wl:
        return WeaponAnimSpec("chop", (180, 252, 248), (88, 224, 218), 0.35, 39.0)
    if "elvish" in wl and "long" in wl:
        return WeaponAnimSpec("slash", (182, 252, 250), (92, 228, 222), 0.32, 38.0)
    if "elvish" in wl:
        return WeaponAnimSpec("heavy_slash", (182, 252, 250), (92, 228, 222), 0.35, 41.0)
    if "greataxe" in wl or "battleaxe" in wl or "axe" in wl:
        return WeaponAnimSpec("chop", (236, 224, 206), (208, 165, 115), 0.33, 37.0)
    if "greatsword" in wl:
        return WeaponAnimSpec("heavy_slash", (238, 242, 248), (195, 208, 226), 0.34, 40.0)
    if "broadsword" in wl or "longsword" in wl:
        return WeaponAnimSpec("slash", (230, 236, 244), (185, 200, 220), 0.30, 36.0)
    return WeaponAnimSpec("slash", (222, 230, 240), (175, 192, 214), 0.28, 32.0)


# ---------------------------------------------------------------------------
# All 29 Quantum Spell VFX Specs (Spell ID -> (family, primary_rgb, secondary_rgb, duration, self_target))
# ---------------------------------------------------------------------------

SPELL_VFX_SPECS: dict[str, tuple[str, tuple[int, int, int], tuple[int, int, int], float, bool]] = {
    # Tier 1
    "quantum_missile": ("bolt", (165, 130, 255), (120, 235, 255), 0.44, False),
    "quantum_sleep": ("sleep", (160, 175, 245), (210, 220, 255), 0.48, False),
    "quantum_medicine": ("heal_motes", (95, 235, 145), (225, 245, 165), 0.46, True),
    "protection_from_evil": ("ward_ring", (245, 218, 135), (255, 245, 200), 0.50, True),
    "turn_undead": ("holy_wave", (250, 226, 145), (255, 250, 215), 0.52, False),
    # Tier 2
    "quantum_web": ("web", (220, 228, 240), (165, 185, 215), 0.50, False),
    "quantum_purify": ("purify", (125, 242, 245), (225, 255, 255), 0.46, True),
    "quantum_strength": ("power_aura", (248, 125, 72), (255, 210, 110), 0.50, True),
    "quantum_blaze": ("fire_lance", (255, 128, 46), (255, 222, 110), 0.46, False),
    "quantum_charm": ("charm", (235, 115, 215), (255, 185, 245), 0.50, False),
    # Tier 3
    "quantum_lightning": ("lightning", (145, 225, 255), (245, 252, 255), 0.46, False),
    "hold_monster": ("hold", (235, 185, 95), (180, 120, 255), 0.50, False),
    "phantasm": ("phantasm", (162, 78, 232), (155, 238, 255), 1.08, False),
    "immolation": ("fire_pillar", (255, 88, 36), (255, 205, 88), 0.54, False),
    "vortex": ("vortex", (158, 72, 245), (215, 165, 255), 0.54, False),
    "quantum_medicine_enhanced": ("heal_motes_big", (95, 250, 168), (245, 250, 175), 0.52, True),
    # Tier 4
    "firewall": ("fire_wall", (255, 102, 34), (255, 216, 102), 0.54, False),
    "quantum_petrifaction": ("petrify", (165, 168, 178), (210, 215, 225), 0.54, False),
    "fear": ("fear_wave", (215, 42, 62), (120, 20, 48), 0.50, False),
    "finger_of_death": ("death_beam", (105, 232, 95), (42, 18, 56), 0.54, False),
    "banish": ("banish", (190, 130, 255), (255, 245, 255), 0.56, False),
    # Tier 5
    "quantum_disentangle": ("disentangle", (175, 125, 255), (110, 245, 245), 0.56, False),
    "ice_storm": ("ice_storm", (135, 225, 255), (235, 250, 255), 0.56, False),
    "fire_storm": ("fire_storm", (255, 95, 32), (255, 225, 115), 0.58, False),
    "gravity_well": ("gravity", (142, 68, 240), (205, 155, 255), 0.56, False),
    # Tier 6
    "quantum_spoken_word": ("spoken_word", (255, 228, 140), (195, 130, 255), 0.62, False),
    "moon_crusher": ("moon_crusher", (215, 220, 248), (162, 118, 255), 0.64, False),
    "skeletal_remains": ("bone_shards", (232, 224, 202), (115, 215, 110), 0.56, False),
    "negative_energy_plague": ("plague", (136, 62, 196), (214, 206, 228), 0.78, False),
}


@dataclass
class CombatAnimBeat:
    """One sequenced animation beat (player/ally/monster attack, Quantum spell, shield block, or hit recoil)."""

    kind: str  # "player_melee", "player_spell", "player_block", "player_hit", "ally_melee", "ally_spell", "ally_hit", "monster_attack", "monster_sweep"
    effect_id: str
    outcome: str  # "damage", "crit", "miss", "spell", "heal", "status"
    src_tile: tuple[int, int]
    dst_tile: tuple[int, int]
    delay: float
    duration: float
    age: float = 0.0
    color: tuple[int, int, int] = (235, 235, 245)
    actor_id: str = ""
    extra_dst_tiles: tuple[tuple[int, int], ...] = ()

    @property
    def active(self) -> bool:
        return self.age >= self.delay and self.age < (self.delay + self.duration)

    @property
    def done(self) -> bool:
        return self.age >= (self.delay + self.duration)

    @property
    def progress(self) -> float:
        if self.duration <= 1e-6:
            return 1.0
        return max(0.0, min(1.0, (self.age - self.delay) / self.duration))


_MONSTER_PHYSICAL_FAMILIES: frozenset[str] = frozenset(
    {"mon_slash", "mon_chop", "mon_thrust", "mon_claw", "mon_bite", "mon_tail", "mon_tail_spin", "mon_slam"}
)

_MONSTER_WAVE2_FAMILIES: frozenset[str] = frozenset(
    {
        "mon_ranged",
        "mon_machine_gun",
        "mon_breath_fire",
        "mon_breath_frost",
        "mon_breath_acid",
        "mon_lightning",
        "mon_quantum",
        "mon_spectral",
        "mon_poison",
        "mon_necrotic",
        "mon_paralyze",
    }
)

_MONSTER_ALL_FAMILIES: frozenset[str] = _MONSTER_PHYSICAL_FAMILIES | _MONSTER_WAVE2_FAMILIES


def _parse_monster_effect(eff: str) -> tuple[str, str]:
    """Split a monster `CombatFxEvent.effect_id` into `(defense_or_miss_kind, monster_anim_family)`."""
    raw = (eff or "").strip()
    if ":" in raw:
        head, tail = raw.split(":", 1)
        return head, (tail if tail in _MONSTER_ALL_FAMILIES else "mon_slash")
    if raw in ("shield_block", "parry", "armor_absorb", "melee_miss"):
        return raw, "mon_slash"
    if raw in _MONSTER_ALL_FAMILIES:
        return "", raw
    if raw == "quantum_hit":
        return "", "mon_quantum"
    return "", "mon_slash"


class CombatAnimManager:
    """Tracks active combat animation beats, hero/ally/monster dynamic offsets, and world-space VFX."""

    def __init__(self) -> None:
        self.beats: list[CombatAnimBeat] = []
        self._lock_timer: float = 0.0

    def clear(self) -> None:
        self.beats.clear()
        self._lock_timer = 0.0

    def is_blocking_input(self) -> bool:
        """Return True during the brief action animation beat so strikes & spells play cleanly."""
        return self._lock_timer > 0.0

    def update(self, dt: float) -> None:
        if self._lock_timer > 0.0:
            self._lock_timer = max(0.0, self._lock_timer - dt)
        if not self.beats:
            return
        for b in self.beats:
            b.age += dt
        self.beats = [b for b in self.beats if not b.done]

    def total_offensive_duration(self) -> float:
        """Return remaining seconds until all active player/ally offensive strike/spell beats complete."""
        rem = 0.0
        for b in self.beats:
            if b.kind in ("player_melee", "player_spell", "ally_melee", "ally_spell"):
                rem = max(rem, max(0.0, (b.delay + b.duration) - b.age))
        return rem

    def enqueue_from_events(
        self,
        events: list[Any],
        *,
        player_tile: tuple[int, int],
        monster_tile: tuple[int, int],
        ally_tiles: dict[str, tuple[int, int]] | None = None,
    ) -> float:
        """Inspect `CombatFxEvent`s from a turn result and queue synced player, ally, monster, block & recoil beats.

        Returns the impact delay (seconds) for any player attack beat so floating numbers/SFX align cleanly.
        """
        player_beat_dur = 0.0
        saw_player_action = False
        saw_monster_action = False
        saw_paralyze_fx = False
        ally_delay = 0.0
        ally_hit_delay = 0.0
        last_monster_delay = 0.0
        morph_extra_delay = 0.0

        for ev in events:
            if not isinstance(ev, CombatFxEvent):
                continue
            src = ev.source or ""
            eff = ev.effect_id or ""

            if src == "player" and not saw_player_action:
                if eff in SPELL_VFX_SPECS:
                    _, col1, _, dur, self_tgt = SPELL_VFX_SPECS[eff]
                    dst = player_tile if (self_tgt or ev.target == "player") else monster_tile
                    self.beats.append(
                        CombatAnimBeat(
                            kind="player_spell",
                            effect_id=eff,
                            outcome=ev.kind,
                            src_tile=player_tile,
                            dst_tile=dst,
                            delay=0.0,
                            duration=dur,
                            color=col1,
                        )
                    )
                    player_beat_dur = dur
                    saw_player_action = True
                    ally_delay = dur * 0.72
                    lock_cap = 0.88 if eff == "phantasm" else 0.48
                    self._lock_timer = max(self._lock_timer, min(lock_cap, dur * 0.85))
                elif ev.target == "monster":
                    spec = weapon_anim_spec(eff)
                    self.beats.append(
                        CombatAnimBeat(
                            kind="player_melee",
                            effect_id=eff or "ShortSword",
                            outcome=ev.kind,
                            src_tile=player_tile,
                            dst_tile=monster_tile,
                            delay=0.0,
                            duration=spec.duration,
                            color=spec.trail_rgb,
                        )
                    )
                    player_beat_dur = spec.duration
                    saw_player_action = True
                    ally_delay = spec.duration * 0.72
                    self._lock_timer = max(self._lock_timer, spec.duration * 0.90)

            elif src.startswith("ally:") and ev.target == "monster":
                ally_id = src.split(":", 1)[1]
                a_src = (ally_tiles or {}).get(ally_id, player_tile)
                if eff in SPELL_VFX_SPECS:
                    _, col1, _, dur, _ = SPELL_VFX_SPECS[eff]
                    beat_dur = min(0.50, max(0.42, dur))
                    self.beats.append(
                        CombatAnimBeat(
                            kind="ally_spell",
                            effect_id=eff,
                            outcome=ev.kind,
                            src_tile=a_src,
                            dst_tile=monster_tile,
                            delay=ally_delay,
                            duration=beat_dur,
                            color=col1,
                            actor_id=ally_id,
                        )
                    )
                    self._lock_timer = max(self._lock_timer, min(0.75, ally_delay + beat_dur * 0.65))
                    ally_delay += 0.26
                else:
                    spec = weapon_anim_spec(eff)
                    # Give corridor allies a crisp beat to dart in, cleave, and return cleanly
                    dist_t = math.hypot(monster_tile[0] - a_src[0], monster_tile[1] - a_src[1])
                    beat_dur = min(0.42, max(0.32, spec.duration + (0.08 if dist_t > 1.55 else 0.0)))
                    self.beats.append(
                        CombatAnimBeat(
                            kind="ally_melee",
                            effect_id=eff or "ShortSword",
                            outcome=ev.kind,
                            src_tile=a_src,
                            dst_tile=monster_tile,
                            delay=ally_delay,
                            duration=beat_dur,
                            color=spec.trail_rgb,
                            actor_id=ally_id,
                        )
                    )
                    self._lock_timer = max(self._lock_timer, min(0.75, ally_delay + beat_dur * 0.65))
                    ally_delay += 0.22

            elif src == "monster" and ev.target == "monster" and eff == "mon_shapeshift":
                morph_delay = (
                    max(0.0, max(player_beat_dur, ally_delay) + 0.04)
                    if (saw_player_action or ally_delay > 0.0)
                    else 0.0
                )
                self.beats.append(
                    CombatAnimBeat(
                        kind="monster_morph",
                        effect_id="mon_shapeshift",
                        outcome="status",
                        src_tile=monster_tile,
                        dst_tile=monster_tile,
                        delay=morph_delay,
                        duration=0.78,
                        color=ev.color,
                    )
                )
                morph_extra_delay = 0.28
                if not saw_player_action:
                    self._lock_timer = max(self._lock_timer, min(0.62, morph_delay + 0.56))

            elif src == "monster" and ev.target == "player":
                def_kind, mon_anim = _parse_monster_effect(eff)

                # Follow-up paralysis lock shimmer can fire AFTER the main monster attack in the same turn!
                if mon_anim == "mon_paralyze" and not saw_paralyze_fx:
                    p_delay = (last_monster_delay + 0.28) if saw_monster_action else (
                        max(0.0, max(player_beat_dur, ally_delay) + 0.06 + morph_extra_delay)
                        if (saw_player_action or ally_delay > 0.0 or morph_extra_delay > 0.0)
                        else 0.0
                    )
                    self.beats.append(
                        CombatAnimBeat(
                            kind="monster_attack",
                            effect_id="mon_paralyze",
                            outcome="status",
                            src_tile=monster_tile,
                            dst_tile=player_tile,
                            delay=p_delay,
                            duration=0.52,
                            color=ev.color,
                        )
                    )
                    if not saw_player_action:
                        self._lock_timer = max(self._lock_timer, min(0.46, p_delay + 0.42))
                    saw_paralyze_fx = True
                    continue

                if saw_monster_action:
                    continue

                beat_delay = (
                    max(0.0, max(player_beat_dur, ally_delay) + 0.06 + morph_extra_delay)
                    if (saw_player_action or ally_delay > 0.0 or morph_extra_delay > 0.0)
                    else 0.0
                )
                if mon_anim == "mon_machine_gun":
                    mon_dur = 0.64
                elif mon_anim == "mon_tail_spin":
                    mon_dur = 0.50
                elif mon_anim in ("mon_breath_fire", "mon_breath_frost", "mon_breath_acid", "mon_quantum", "mon_spectral", "mon_poison", "mon_necrotic"):
                    mon_dur = 0.52
                elif mon_anim in ("mon_lightning", "mon_ranged", "mon_slam", "mon_tail", "mon_chop"):
                    mon_dur = 0.46
                else:
                    mon_dur = 0.42

                # Always animate the monster's windup, lunge/breath/cast, and bespoke VFX (even on blocks/resists!)
                if mon_anim in _MONSTER_ALL_FAMILIES:
                    self.beats.append(
                        CombatAnimBeat(
                            kind="monster_attack",
                            effect_id=mon_anim,
                            outcome=ev.kind,
                            src_tile=monster_tile,
                            dst_tile=player_tile,
                            delay=beat_delay,
                            duration=mon_dur,
                            color=ev.color,
                        )
                    )
                    last_monster_delay = beat_delay
                    if not saw_player_action:
                        self._lock_timer = max(self._lock_timer, min(0.46, mon_dur * 0.85))

                impact_delay = beat_delay + (0.14 if mon_anim in _MONSTER_WAVE2_FAMILIES else 0.11)
                if def_kind in ("shield_block", "parry", "armor_absorb"):
                    self.beats.append(
                        CombatAnimBeat(
                            kind="player_block",
                            effect_id=def_kind,
                            outcome=ev.kind,
                            src_tile=monster_tile,
                            dst_tile=player_tile,
                            delay=impact_delay,
                            duration=0.28,
                            color=(215, 228, 250),
                        )
                    )
                    saw_monster_action = True
                elif ev.kind in ("damage", "crit"):
                    self.beats.append(
                        CombatAnimBeat(
                            kind="player_hit",
                            effect_id=mon_anim,
                            outcome=ev.kind,
                            src_tile=monster_tile,
                            dst_tile=player_tile,
                            delay=impact_delay,
                            duration=0.26,
                            color=ev.color,
                        )
                    )
                    saw_monster_action = True
                elif def_kind in ("melee_miss", "resist") or ev.kind == "status":
                    saw_monster_action = True

            elif src == "monster" and ev.target.startswith("ally:") and ev.kind in ("damage", "crit"):
                ally_id = ev.target.split(":", 1)[1]
                a_dst = (ally_tiles or {}).get(ally_id, player_tile)
                _, mon_anim = _parse_monster_effect(eff)
                base_delay = max(0.0, max(player_beat_dur, ally_delay) + 0.06) if (saw_player_action or ally_delay > 0.0) else 0.0
                hit_delay = base_delay + ally_hit_delay
                if mon_anim in _MONSTER_ALL_FAMILIES:
                    a_dur = 0.44 if mon_anim in _MONSTER_WAVE2_FAMILIES else 0.34
                    self.beats.append(
                        CombatAnimBeat(
                            kind="monster_attack",
                            effect_id=mon_anim,
                            outcome=ev.kind,
                            src_tile=monster_tile,
                            dst_tile=a_dst,
                            delay=hit_delay,
                            duration=a_dur,
                            color=ev.color,
                        )
                    )
                self.beats.append(
                    CombatAnimBeat(
                        kind="ally_hit",
                        effect_id=mon_anim,
                        outcome=ev.kind,
                        src_tile=monster_tile,
                        dst_tile=a_dst,
                        delay=hit_delay + (0.12 if mon_anim in _MONSTER_ALL_FAMILIES else 0.0),
                        duration=0.28,
                        color=ev.color,
                        actor_id=ally_id,
                    )
                )
                ally_hit_delay += 0.14

            elif src == "trap" and eff == "powder_blast":
                self.beats.append(
                    CombatAnimBeat(
                        kind="powder_explosion",
                        effect_id="powder_blast",
                        outcome=ev.kind,
                        src_tile=player_tile,
                        dst_tile=player_tile,
                        delay=0.0,
                        duration=0.95,
                        color=(255, 146, 52),
                    )
                )
                self.beats.append(
                    CombatAnimBeat(
                        kind="player_hit",
                        effect_id="powder_blast",
                        outcome="damage",
                        src_tile=player_tile,
                        dst_tile=player_tile,
                        delay=0.06,
                        duration=0.28,
                        color=(255, 130, 48),
                    )
                )
                self._lock_timer = max(self._lock_timer, 0.55)

        # Wave 3: Multi-Attack Boss Party Sweep — if a monster struck 2+ distinct party members
        # (hero + allies, or multiple allies) in the same turn, fuse their individual `monster_attack`
        # beats into one dramatic wide party-sweep beat (`monster_sweep`) spanning every victim!
        sweep_candidates = [
            b
            for b in self.beats
            if b.kind == "monster_attack"
            and b.age == 0.0
            and b.effect_id != "mon_paralyze"
            and b.src_tile == monster_tile
        ]
        if len(sweep_candidates) >= 2:
            # Order struck party tiles smoothly by angular sweep around the boss
            unique_tiles: list[tuple[int, int]] = []
            for b in sweep_candidates:
                if b.dst_tile not in unique_tiles:
                    unique_tiles.append(b.dst_tile)
            if len(unique_tiles) >= 2:
                unique_tiles.sort(
                    key=lambda pt: math.atan2(pt[1] - monster_tile[1], pt[0] - monster_tile[0])
                )
            else:
                unique_tiles = [b.dst_tile for b in sweep_candidates]

            # Prefer dramatic elemental/arcane/lightning sweep if any attack in the turn was Wave 2
            dom_beat = next(
                (b for b in sweep_candidates if b.effect_id in _MONSTER_WAVE2_FAMILIES),
                sweep_candidates[0],
            )
            sweep_delay = min(b.delay for b in sweep_candidates)
            sweep_dur = 0.66 if dom_beat.effect_id in _MONSTER_WAVE2_FAMILIES else 0.58
            any_crit = any(b.outcome == "crit" for b in sweep_candidates)
            cand_ids = {id(b) for b in sweep_candidates}
            self.beats = [b for b in self.beats if id(b) not in cand_ids]
            self.beats.append(
                CombatAnimBeat(
                    kind="monster_sweep",
                    effect_id=dom_beat.effect_id,
                    outcome="crit" if any_crit else dom_beat.outcome,
                    src_tile=monster_tile,
                    dst_tile=unique_tiles[0],
                    delay=sweep_delay,
                    duration=sweep_dur,
                    color=dom_beat.color,
                    extra_dst_tiles=tuple(unique_tiles[1:]),
                )
            )
            if not saw_player_action:
                self._lock_timer = max(self._lock_timer, min(0.62, sweep_dur * 0.85))

        return player_beat_dur

    def player_pose_and_offset(self) -> tuple[str, int, int]:
        """Return active `(combat_pose, lunge_dx_px, lunge_dy_px)` for the player sprite."""
        for b in self.beats:
            if not b.active:
                continue
            p = b.progress
            dx_tile = b.dst_tile[0] - b.src_tile[0]
            dy_tile = b.dst_tile[1] - b.src_tile[1]
            mag = math.hypot(dx_tile, dy_tile) or 1.0
            ux, uy = dx_tile / mag, dy_tile / mag

            if b.kind == "player_melee":
                spec = weapon_anim_spec(b.effect_id)
                if spec.style == "jab":
                    if p < 0.25:
                        k = -(p / 0.25) * 3.0
                        return ("", int(round(ux * k)), int(round(uy * k)))
                    if p < 0.70:
                        k = math.sin(((p - 0.25) / 0.45) * math.pi) * 11.0
                        return ("jab_strike", int(round(ux * k)), int(round(uy * k)))
                    return ("", 0, 0)
                is_chop = (spec.style == "chop")
                if p < 0.30:
                    k = -(p / 0.30) * 3.5
                    return ("chop_windup" if is_chop else "slash_windup", int(round(ux * k)), int(round(uy * k)))
                if p < 0.78:
                    k = math.sin(((p - 0.30) / 0.48) * math.pi) * (12.0 if spec.style != "slash" else 10.0)
                    return ("chop_strike" if is_chop else "slash_strike", int(round(ux * k)), int(round(uy * k)))
                return ("", 0, 0)

            if b.kind == "player_spell":
                if p < 0.65:
                    return ("cast_channel", 0, int(round(-math.sin((p / 0.65) * math.pi) * 3.0)))
                return ("", 0, 0)

            if b.kind == "player_block":
                # Subtle defensive brace away from enemy while raising shield
                k = math.sin(p * math.pi) * 3.5
                return ("shield_block", int(round(ux * k)), int(round(uy * k)))

            if b.kind == "player_hit":
                # Brief recoil flinch away from impact
                k = math.sin(p * math.pi) * 5.5
                return ("hit_recoil", int(round(ux * k)), int(round(uy * k)))

        return ("", 0, 0)

    def ally_pose_and_offset(
        self,
        ally_id: str,
        cur_tile: tuple[float, float] | None = None,
        tile_size: int = 56,
    ) -> tuple[str, int, int]:
        """Return active `(combat_pose, dx_px, dy_px)` for one companion.

        Handles:
        - Adjacent melee windup & forward strike lunge (open rooms)
        - Narrow 1-tile corridor turn-taking dart forward into strike range & smooth return
        - Vozzbozz Quantum Master arcane cast levitation & channel aura
        - Hit-recoil flinch when struck by multi-attack enemies
        """
        aid = (ally_id or "").strip().lower()
        for b in self.beats:
            if not b.active or b.actor_id != aid:
                continue
            p = b.progress
            sx, sy = cur_tile if cur_tile is not None else (float(b.src_tile[0]), float(b.src_tile[1]))
            dx_t = float(b.dst_tile[0]) - sx
            dy_t = float(b.dst_tile[1]) - sy
            dist_t = math.hypot(dx_t, dy_t) or 1.0
            ux, uy = dx_t / dist_t, dy_t / dist_t

            if b.kind == "ally_melee":
                if dist_t > 1.55:
                    # Corridor turn-taking dash: dart forward into melee reach, unleash cleave, glide back!
                    dart_px = min((dist_t - 0.68) * tile_size, tile_size * 2.45)
                    if p < 0.24:
                        frac = (p / 0.24) ** 0.85 * 0.55
                        return ("melee_windup", int(round(ux * dart_px * frac)), int(round(uy * dart_px * frac)))
                    if p < 0.68:
                        u = (p - 0.24) / 0.44
                        frac = 0.55 + math.sin(u * math.pi) * 0.45
                        return ("melee_strike", int(round(ux * dart_px * frac)), int(round(uy * dart_px * frac)))
                    u = (p - 0.68) / 0.32
                    frac = 0.55 * (1.0 - u)
                    return ("", int(round(ux * dart_px * frac)), int(round(uy * dart_px * frac)))
                # Adjacent flanking melee lunge
                if p < 0.28:
                    k = -(p / 0.28) * 4.0
                    return ("melee_windup", int(round(ux * k)), int(round(uy * k)))
                if p < 0.78:
                    k = math.sin(((p - 0.28) / 0.50) * math.pi) * 14.0
                    return ("melee_strike", int(round(ux * k)), int(round(uy * k)))
                return ("", 0, 0)

            if b.kind == "ally_spell":
                if p < 0.76:
                    lift = int(round(-math.sin((p / 0.76) * math.pi) * 4.5))
                    return ("cast_channel", 0, lift)
                return ("", 0, 0)

            if b.kind == "ally_hit":
                # Recoil away from monster (`src_tile` = monster, `dst_tile` = ally)
                rdx = float(b.dst_tile[0] - b.src_tile[0])
                rdy = float(b.dst_tile[1] - b.src_tile[1])
                rmag = math.hypot(rdx, rdy) or 1.0
                k = math.sin(p * math.pi) * 6.5
                return ("hit_recoil", int(round((rdx / rmag) * k)), int(round((rdy / rmag) * k)))

        return ("", 0, 0)

    def monster_pose_and_offset(self) -> tuple[str, int, int]:
        """Return active `(monster_combat_pose, dx_px, dy_px)` for the combat monster.

        Prioritizes active monster offensive beats (Wave 1 physical + Wave 2 ranged/breath/arcane/status),
        falling back to hit-impact recoil & flash when struck by the player or an ally.
        """
        for b in self.beats:
            if not b.active or b.kind not in ("monster_attack", "monster_sweep"):
                continue
            p = b.progress
            dx = b.dst_tile[0] - b.src_tile[0]
            dy = b.dst_tile[1] - b.src_tile[1]
            mag = math.hypot(dx, dy) or 1.0
            ux, uy = dx / mag, dy / mag
            eff = b.effect_id

            if eff in ("mon_breath_fire", "mon_breath_frost", "mon_breath_acid"):
                if p < 0.34:
                    k = -(p / 0.34) * 5.0
                    return ("breath_rear", int(round(ux * k)), int(round(uy * k)))
                if p < 0.84:
                    u = (p - 0.34) / 0.50
                    k = math.sin(u * math.pi) * 9.0
                    return ("breath_blast", int(round(ux * k)), int(round(uy * k)))
                return ("", 0, 0)

            if eff in ("mon_lightning", "mon_quantum", "mon_spectral", "mon_poison", "mon_necrotic", "mon_paralyze"):
                if p < 0.28:
                    return ("cast_windup", 0, -2)
                if p < 0.80:
                    lift = int(round(-math.sin(((p - 0.28) / 0.52) * math.pi) * 4.0))
                    return ("cast_arcane", 0, lift)
                return ("", 0, 0)

            if eff == "mon_machine_gun":
                # 5-round synchronized MG1 burst: sharp backward kick along the +17.71° barrel bore axis
                shot_ts = (0.04, 0.21, 0.38, 0.55, 0.72)
                recoil = 0.0
                for st in shot_ts:
                    dt_s = p - st
                    if 0.0 <= dt_s < 0.14:
                        recoil = max(recoil, (1.0 - dt_s / 0.14) * 3.6)
                bore_rad = math.radians(17.71)
                dir_x = -1.0 if (b.dst_tile[0] < b.src_tile[0]) else 1.0
                rec_dx = int(round(-dir_x * math.cos(bore_rad) * recoil))
                rec_dy = int(round(-math.sin(bore_rad) * recoil))
                return ("mg_burst" if p < 0.88 else "", rec_dx, rec_dy)

            if eff == "mon_tail_spin":
                # Classic Diablo hard snap-cut (zero 2D cardboard scaleX squash!):
                # 0.00-0.13 brief forward coil -> 0.13-0.72 instant snap to roaring rear-turn tail-sweep -> 0.72-1.00 snap back
                if p < 0.13:
                    u = p / 0.13
                    k = -u * 4.0
                    return ("windup", int(round(ux * k)), int(round(uy * k)))
                if p < 0.72:
                    u = (p - 0.13) / 0.59
                    whip_curve = (u / 0.24) if u < 0.24 else (1.0 - 0.35 * ((u - 0.24) / 0.76))
                    k = whip_curve * 10.0
                    return ("tail_spin", int(round(ux * k)), int(round(uy * k)))
                u = (p - 0.72) / 0.28
                k = (1.0 - u) * 2.5
                return ("", int(round(ux * k)), int(round(uy * k)))

            if eff == "mon_ranged":
                if p < 0.28:
                    k = -(p / 0.28) * 5.0
                    return ("windup", int(round(ux * k)), int(round(uy * k)))
                if p < 0.68:
                    u = (p - 0.28) / 0.40
                    k = math.sin(u * math.pi) * 8.0
                    return ("lunge", int(round(ux * k)), int(round(uy * k)))
                return ("", 0, 0)

            if eff == "mon_slam":
                if p < 0.34:
                    k = -(p / 0.34) * 4.0
                    return ("slam_up", int(round(ux * k)), int(round(uy * k)))
                if p < 0.78:
                    u = (p - 0.34) / 0.44
                    k = math.sin(u * math.pi) * 14.0
                    return ("slam_down", int(round(ux * k)), int(round(uy * k)))
                return ("", 0, 0)

            strike_pose = "bite" if eff == "mon_bite" else ("tail_whip" if eff == "mon_tail" else "lunge")
            if p < 0.30:
                k = -(p / 0.30) * 5.0
                return ("windup", int(round(ux * k)), int(round(uy * k)))
            if p < 0.76:
                u = (p - 0.30) / 0.46
                amp = 16.0 if eff in ("mon_bite", "mon_claw") else 13.5
                k = math.sin(u * math.pi) * amp
                return (strike_pose, int(round(ux * k)), int(round(uy * k)))
            return ("", 0, 0)

        rx, ry, flash = self.monster_impact_offset()
        return ("hit_flash" if flash else "", rx, ry)

    def monster_impact_offset(self) -> tuple[int, int, bool]:
        """Return `(recoil_dx, recoil_dy, flash_impact)` when player/ally strike or spell connects with the monster."""
        for b in self.beats:
            if not b.active:
                continue
            if b.outcome in ("miss", "heal"):
                continue
            if b.kind in ("player_melee", "player_spell", "ally_melee", "ally_spell") and b.dst_tile != b.src_tile:
                p = b.progress
                if b.effect_id == "phantasm":
                    # Terrified psychic convulsion & violent recoil as the nightmare shrieks into the foe's mind
                    if 0.36 <= p <= 0.82:
                        u = (p - 0.36) / 0.46
                        env = math.sin(u * math.pi)
                        amp = (7.2 if b.outcome == "crit" else 5.4) * env
                        tx = int(round(math.sin(p * 155.0) * amp))
                        ty = int(round(math.cos(p * 118.0) * (amp * 0.55) - env * 2.0))
                        flash = (0.37 <= p <= 0.48) or (0.56 <= p <= 0.63)
                        return (tx, ty, flash)
                    continue
                hit_start = 0.34 if b.kind in ("player_melee", "ally_melee") else 0.44
                hit_end = hit_start + 0.34
                if hit_start <= p <= hit_end:
                    u = (p - hit_start) / (hit_end - hit_start)
                    dx = b.dst_tile[0] - b.src_tile[0]
                    dy = b.dst_tile[1] - b.src_tile[1]
                    mag = math.hypot(dx, dy) or 1.0
                    amp = 9.0 if b.outcome == "crit" else 6.0
                    k = math.sin(u * math.pi) * amp
                    return (int(round((dx / mag) * k)), int(round((dy / mag) * k)), u < 0.45)
        return (0, 0, False)

    def blast_shake_offset(self) -> tuple[int, int]:
        """Return a crisp, damped camera jolt during explosions or the Phantasm nightmare shriek."""
        for b in self.beats:
            if not b.active:
                continue
            if b.kind == "powder_explosion":
                u = b.progress
                if u < 0.36:
                    decay = (1.0 - (u / 0.36)) ** 1.6
                    amp = 8.5 * decay
                    sx = int(round(math.sin(u * 95.0) * amp))
                    sy = int(round(math.cos(u * 118.0) * amp * 0.85))
                    return (sx, sy)
            elif b.kind in ("player_spell", "ally_spell") and b.effect_id == "phantasm" and b.outcome != "miss":
                u = b.progress
                if 0.37 <= u <= 0.64:
                    su = (u - 0.37) / 0.27
                    decay = (1.0 - su) ** 1.45
                    amp = (5.0 if b.outcome == "crit" else 3.8) * decay
                    sx = int(round(math.sin(u * 168.0) * amp))
                    sy = int(round(math.cos(u * 142.0) * amp * 0.72))
                    return (sx, sy)
        return (0, 0)

    def draw_world_vfx(
        self,
        surface: pygame.Surface,
        tile_to_screen: Callable[[float, float], tuple[int, int]],
        ts: int,
        *,
        monster_sprite_box: tuple[int, int, int, int, bool] | None = None,
        assets: Any = None,
        viewport: pygame.Rect | None = None,
    ) -> None:
        """Render active weapon slash arcs, monster physical/arcane/breath attacks, shield sparks, & Quantum Spells."""
        self._active_monster_sprite_box = monster_sprite_box
        self._active_assets = assets
        self._active_viewport = viewport
        for b in self.beats:
            if not b.active:
                continue
            sx0, sy0 = tile_to_screen(b.src_tile[0], b.src_tile[1])
            dx0, dy0 = tile_to_screen(b.dst_tile[0], b.dst_tile[1])
            p0 = (sx0 + ts // 2, sy0 + ts // 2 - 4)
            p1 = (dx0 + ts // 2, dy0 + ts // 2 - 4)

            if b.kind in ("player_melee", "ally_melee"):
                self._draw_melee_vfx(surface, b, p0, p1, ts=ts)
            elif b.kind == "monster_attack":
                self._draw_monster_attack_vfx(surface, b, p0, p1, ts=ts)
            elif b.kind == "monster_sweep":
                target_pts = [p1]
                for etx, ety in b.extra_dst_tiles:
                    ex0, ey0 = tile_to_screen(etx, ety)
                    target_pts.append((ex0 + ts // 2, ey0 + ts // 2 - 4))
                self._draw_monster_sweep_vfx(surface, b, p0, target_pts, ts=ts)
            elif b.kind == "monster_morph":
                self._draw_monster_morph_vfx(surface, b, p0, ts=ts)
            elif b.kind == "powder_explosion":
                self._draw_powder_explosion_vfx(surface, b, p0, ts=ts)
            elif b.kind in ("player_spell", "ally_spell"):
                self._draw_spell_vfx(surface, b, p0, p1, ts=ts)
            elif b.kind == "player_block":
                self._draw_block_sparks(surface, b, p1)
            elif b.kind in ("player_hit", "ally_hit"):
                self._draw_hit_flash(surface, b, p1)

    def _draw_powder_explosion_vfx(
        self,
        surface: pygame.Surface,
        b: CombatAnimBeat,
        p0: tuple[int, int],
        *,
        ts: int = 56,
    ) -> None:
        """Organic grimdark black-powder detonation: additive fire bloom, billowing flame clouds, sparks, & rolling soot smoke."""
        u = max(0.0, min(1.0, b.progress))
        cx, cy = p0
        max_r = int(ts * 2.4)
        dim = max_r * 2 + 24
        fx = pygame.Surface((dim, dim), pygame.SRCALPHA)
        glow = pygame.Surface((dim, dim))
        glow.fill((0, 0, 0))
        ocx, ocy = dim // 2, dim // 2

        # 1. Charred soot scorch mark spreading across the flagstones beneath the chest
        if u > 0.04:
            sc_u = min(1.0, (u - 0.04) / 0.22)
            sc_fade = 1.0 - max(0.0, (u - 0.55) / 0.45)
            sc_rx = int(ts * (0.48 + 0.62 * sc_u))
            sc_ry = int(sc_rx * 0.62)
            sc_a = int(145 * sc_fade)
            if sc_a > 6:
                pygame.draw.ellipse(fx, (14, 10, 8, sc_a), (ocx - sc_rx, ocy + 8 - sc_ry // 2, sc_rx * 2, sc_ry))

        # 2. Thick rolling charcoal-grey gunpowder smoke billows rising & expanding outward
        if u > 0.08:
            sm_u = (u - 0.08) / 0.92
            sm_fade = (math.sin(min(1.0, sm_u) * math.pi) ** 0.70)
            smoke_puffs = (
                (0.0, 0.0, 0.48, 0.55, 42),
                (0.42, -0.25, 0.44, 0.72, 34),
                (-0.46, -0.18, 0.46, 0.68, 38),
                (0.28, 0.34, 0.40, 0.44, 30),
                (-0.34, 0.30, 0.42, 0.48, 36),
                (0.75, -0.05, 0.36, 0.60, 48),
                (-0.72, 0.08, 0.38, 0.52, 44),
                (0.10, -0.62, 0.44, 0.92, 52),
                (-0.22, -0.58, 0.40, 0.88, 46),
                (0.54, 0.22, 0.34, 0.42, 40),
                (-0.56, -0.36, 0.36, 0.76, 50),
            )
            for idx_s, (ux, uy, rad_f, rise_f, shade) in enumerate(smoke_puffs):
                spread = 0.28 + 1.15 * (sm_u ** 0.65)
                px = ocx + int(ux * ts * spread)
                py = ocy + int(uy * ts * spread * 0.80 - sm_u * ts * rise_f)
                pr = int(ts * rad_f * (0.65 + 0.85 * sm_u))
                sa = int(max(0, min(205, (175 if idx_s < 5 else 138) * sm_fade)))
                if sa > 6 and pr > 2:
                    pygame.draw.circle(fx, (shade, shade - 2, shade - 4, sa), (px, py), pr)
                    # Subtle lighter ash-grey billow highlight along upper rim of smoke puffs
                    ha = int(sa * 0.42)
                    if ha > 6:
                        pygame.draw.circle(fx, (shade + 32, shade + 28, shade + 24, ha), (px - pr // 5, py - pr // 5), max(2, int(pr * 0.55)))

        # 3. Organic billowing fireball (layered crimson, roaring orange, and molten gold lobes)
        if u < 0.56:
            fb_u = u / 0.56
            fb_grow = math.sin(min(1.0, fb_u * 1.45) * (math.pi * 0.5))
            fb_fade = max(0.0, (1.0 - fb_u) ** 1.25)

            # Smooth multi-step radial additive firelight illuminating the dungeon room
            outer_g = int(ts * 2.15 * (0.45 + 0.68 * fb_grow))
            for step in range(10, 0, -1):
                sf = step / 10.0
                rr = max(2, int(outer_g * sf))
                inten = ((1.0 - sf) ** 1.45) * 0.62 * fb_fade
                gr = int(min(255, 255 * inten))
                gg = int(min(255, 138 * inten))
                gb = int(min(255, 36 * inten))
                if gr > 2:
                    pygame.draw.circle(glow, (gr, gg, gb), (ocx, ocy), rr)

            # Organic multi-lobe turbulent fire billows (NOT a geometric star!)
            flame_lobes = (
                (0.0, 0.0, 0.64),
                (0.44, -0.22, 0.48),
                (-0.46, -0.18, 0.50),
                (0.32, 0.30, 0.44),
                (-0.36, 0.28, 0.46),
                (0.12, -0.48, 0.42),
                (-0.18, -0.44, 0.40),
                (0.60, 0.06, 0.34),
                (-0.58, 0.04, 0.36),
            )
            for li, (lx, ly, rf) in enumerate(flame_lobes):
                exp_f = 0.25 + 1.02 * (fb_grow ** 0.85)
                px = ocx + int(lx * ts * exp_f + math.sin(u * 22.0 + li * 1.7) * 3.0)
                py = ocy + int(ly * ts * exp_f * 0.84 - fb_u * ts * 0.22)
                # Deep crimson outer flame billow
                r_out = int(ts * rf * (0.55 + 0.75 * fb_grow))
                a_out = int(225 * fb_fade)
                if a_out > 8 and r_out > 2:
                    pygame.draw.circle(fx, (186, 38, 12, a_out), (px, py), r_out)
                # Blazing orange mid flame lobe
                r_mid = max(2, int(r_out * 0.74))
                a_mid = int(240 * fb_fade)
                if a_mid > 8:
                    pygame.draw.circle(fx, (248, 118, 22, a_mid), (px, py - 2), r_mid)
                # Incandescent yellow-white molten core inside inner lobes
                if li < 5 and u < 0.38:
                    c_fade = max(0.0, 1.0 - (u / 0.38))
                    r_core = max(2, int(r_out * 0.46))
                    pygame.draw.circle(
                        glow,
                        (int(215 * c_fade), int(188 * c_fade), int(95 * c_fade)),
                        (px, py - 2),
                        r_core,
                    )

        # 4. Blazing black-powder embers & chaotic hot spark streaks flying outward on ballistic arcs
        if 0.01 < u < 0.88:
            sp_u = (u - 0.01) / 0.87
            sp_fade = max(0.0, 1.0 - (sp_u ** 1.15))
            for ki in range(24):
                # Deterministic chaotic burst angles & speeds
                ang = (ki / 24.0) * math.tau + (((ki * 31 + 7) % 11) - 5) * 0.055
                spd = 0.62 + ((ki * 37 + 3) % 13) / 11.0
                dist = ts * (0.18 + 1.95 * spd * (sp_u ** 0.62))
                grav = (sp_u * sp_u) * ts * 0.92
                sx_k = ocx + int(math.cos(ang) * dist)
                sy_k = ocy + int(math.sin(ang) * dist * 0.76 - ts * 0.28 * sp_u + grav)
                tail_d = max(0.0, dist - ts * (0.34 if ki % 3 == 0 else 0.22) * (1.0 - sp_u * 0.55))
                tx_k = ocx + int(math.cos(ang) * tail_d)
                ty_k = ocy + int(math.sin(ang) * tail_d * 0.76 - ts * 0.22 * sp_u + grav * 0.72)
                sa = int(250 * sp_fade)
                if sa > 10:
                    scol = (255, 196, 72, sa) if (ki % 3 == 0) else (246, 114, 28, sa)
                    pygame.draw.line(fx, scol, (tx_k, ty_k), (sx_k, sy_k), 2 if ki % 4 == 0 else 1)
                    pygame.draw.circle(
                        glow,
                        (int(235 * sp_fade), int(210 * sp_fade), int(128 * sp_fade)),
                        (sx_k, sy_k),
                        2 if ki % 3 == 0 else 1,
                    )

        surface.blit(fx, (cx - ocx, cy - ocy))
        surface.blit(glow, (cx - ocx, cy - ocy), special_flags=pygame.BLEND_RGB_ADD)

    def _draw_monster_morph_vfx(
        self,
        surface: pygame.Surface,
        b: CombatAnimBeat,
        p0: tuple[int, int],
        *,
        ts: int = 56,
    ) -> None:
        """Churning black-water splash rings, rising ink droplets, & violet Quantum distortion arcs."""
        p = max(0.0, min(1.0, b.progress))
        fade = math.sin(p * math.pi)
        size = max(112, int(ts * 2.3))
        half = size // 2
        fx = pygame.Surface((size, size), pygame.SRCALPHA)
        cx, cy = half, half + int(ts * 0.14)

        # 1. Expanding churning obsidian / black-water ground ripple rings
        for ring_i in range(2):
            rp = max(0.0, min(1.0, (p - ring_i * 0.14) / 0.86))
            if rp <= 0.0:
                continue
            r_fade = math.sin(rp * math.pi)
            rx = int(ts * (0.28 + 0.68 * rp))
            ry = max(6, int(rx * 0.42))
            ink_a = int(175 * r_fade)
            vio_a = int(210 * r_fade)
            pygame.draw.ellipse(fx, (14, 6, 24, ink_a), (cx - rx, cy - ry, rx * 2, ry * 2), 4)
            pygame.draw.ellipse(fx, (186, 114, 255, vio_a), (cx - rx + 2, cy - ry + 1, max(4, rx * 2 - 4), max(4, ry * 2 - 2)), 2)

        # 2. Swirling violet Quantum distortion arcs rising around the body
        body_y = half - int(ts * 0.14)
        for arc_i in range(3):
            ang_base = p * 8.5 + arc_i * (math.tau / 3.0)
            pts: list[tuple[int, int]] = []
            for seg in range(7):
                t_seg = seg / 6.0
                ang = ang_base + t_seg * 1.45
                rad_x = ts * (0.34 + 0.16 * math.sin(p * math.pi + arc_i))
                rad_y = ts * 0.46
                px = int(cx + math.cos(ang) * rad_x)
                py = int(body_y + (t_seg - 0.5) * rad_y - p * 12.0 + math.sin(ang * 2.0) * 5.0)
                pts.append((px, py))
            if len(pts) >= 2:
                pygame.draw.lines(fx, (158, 86, 245, int(195 * fade)), False, pts, 3)
                pygame.draw.lines(fx, (236, 212, 255, int(165 * fade)), False, pts, 1)

        # 3. Rising black-water ink droplets & pale violet sparks
        for drop_i in range(10):
            angle = drop_i * (math.tau / 10.0) + p * 2.2
            dist = ts * (0.18 + 0.44 * p)
            dx = int(cx + math.cos(angle) * dist)
            dy = int(cy - 6 - p * (ts * 0.85) + math.sin(drop_i * 1.7 + p * 5.0) * 8.0)
            r = max(2, int(4.5 * (1.0 - p * 0.55)))
            col = (18, 10, 28, int(220 * fade)) if (drop_i % 2 == 0) else (210, 150, 255, int(225 * fade))
            pygame.draw.circle(fx, col, (dx, dy), r)

        # 4. Upward silvery-violet shimmer veil sweeping across the newly formed silhouette
        sweep_y = int(cy - p * (ts * 0.96))
        for band_i, (dy_off, bw_scale, col_rgb, alpha_mul) in enumerate((
            (0, 0.56, (238, 224, 255), 185),
            (-5, 0.44, (186, 122, 255), 140),
            (5, 0.48, (148, 86, 232), 120),
        )):
            bw = max(12, int(ts * bw_scale * (0.65 + 0.35 * fade)))
            bh = max(4, int(ts * 0.14))
            by = sweep_y + dy_off + int(math.sin(p * 14.0 + band_i) * 2.0)
            a_band = int(alpha_mul * fade)
            if a_band > 4:
                pygame.draw.ellipse(fx, (*col_rgb, a_band), (cx - bw, by - bh // 2, bw * 2, bh))

        # 5. Brief central metamorphosis flash as the new silhouette locks in
        if 0.16 <= p <= 0.70:
            flash_u = math.sin(((p - 0.16) / 0.54) * math.pi)
            fr = max(6, int(ts * 0.40 * flash_u))
            pygame.draw.circle(fx, (224, 186, 255, int(135 * flash_u)), (cx, body_y), fr)
            pygame.draw.circle(fx, (248, 240, 255, int(105 * flash_u)), (cx, body_y), max(3, fr // 2))

        surface.blit(fx, (p0[0] - half, p0[1] - half))

    # -----------------------------------------------------------------------
    # Monster Attack VFX: Wave 1 (Physical) + Wave 2 (Ranged, Breath, Quantum, Status)
    # -----------------------------------------------------------------------

    def _draw_monster_attack_vfx(
        self,
        surface: pygame.Surface,
        b: CombatAnimBeat,
        p0: tuple[int, int],
        p1: tuple[int, int],
        *,
        ts: int = 56,
    ) -> None:
        """Render monster-originated attack VFX (claws, bites, breath, arrows, bolts, venom, and eldritch strikes)."""
        p = b.progress
        eff = b.effect_id

        # Wave 2 — Ranged, Elemental Breath Cones, Lightning, Quantum, Spectral & Status VFX
        if eff in _MONSTER_WAVE2_FAMILIES:
            self._draw_monster_wave2_vfx(surface, b, p0, p1, ts=ts)
            return

        if p < 0.20 or p > 0.92:
            return
        u = (p - 0.20) / 0.72  # 0..1 across active monster strike
        is_miss = (b.outcome == "miss")
        is_crit = (b.outcome == "crit")
        fade = math.sin(u * math.pi)
        # Lift upper-body melee strikes to torso/weapon height (keep mon_slam grounded on the floor)
        if eff != "mon_slam":
            p0 = (p0[0], p0[1] - int(round(ts * 0.48)))
            p1 = (p1[0], p1[1] - int(round(ts * 0.44)))
        ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])

        ov = pygame.Surface((164, 164), pygame.SRCALPHA)
        cx, cy = 82, 82

        if eff == "mon_claw":
            # 3 jagged parallel diagonal claw-rake gashes tearing across the target!
            base_a = 125 if is_miss else (250 if is_crit else 225)
            alpha = int(round(base_a * fade))
            blood_col = (155, 162, 175) if is_miss else ((255, 72, 66) if is_crit else (218, 44, 52))
            tip_col = (210, 215, 224) if is_miss else (252, 232, 206)
            rake_dir = ang + 0.55
            perp = rake_dir + math.pi * 0.5
            for idx, off in enumerate((-11.0, 0.0, 11.0)):
                # Stagger the 3 claws slightly for visceral tearing motion
                cu = max(0.0, min(1.0, (u - idx * 0.06) / 0.82))
                if cu <= 0.0:
                    continue
                ox = cx + math.cos(perp) * off
                oy = cy + math.sin(perp) * off
                pts = []
                steps = 9
                for s in range(steps + 1):
                    t = (s / steps) * cu
                    along = -24.0 + 48.0 * t
                    curve = math.sin(t * math.pi) * (6.5 if idx != 1 else 8.0)
                    pts.append((ox + math.cos(rake_dir) * along + math.cos(perp) * curve, oy + math.sin(rake_dir) * along + math.sin(perp) * curve))
                if len(pts) >= 2:
                    pygame.draw.lines(ov, (*blood_col, max(0, int(alpha * 0.72))), False, pts, 5 if is_crit else 4)
                    pygame.draw.lines(ov, (*tip_col, alpha), False, pts[-4:], 2)
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))
            return

        if eff == "mon_bite":
            # Upper & lower bone-ivory jagged fang arcs snapping violently shut around target!
            alpha = int(round((130 if is_miss else (250 if is_crit else 230)) * fade))
            fang_col = (200, 205, 215) if is_miss else (246, 236, 212)
            gum_col = (140, 145, 155) if is_miss else (195, 36, 46)
            # Snap shut tightly across u = 0..0.55, hold impact briefly, then dissolve
            snap = min(1.0, u / 0.52)
            jaw_gap = int(round((1.0 - snap ** 1.7) * 20.0))
            for sign in (-1, 1):  # -1 = upper jaw, +1 = lower jaw
                base_y = cy + sign * (4 + jaw_gap)
                # Curved jaw ridge
                ridge_pts = []
                for k in range(-3, 4):
                    rx = cx + k * 7
                    ry = base_y + sign * int((k * k) * 0.85)
                    ridge_pts.append((rx, ry))
                pygame.draw.lines(ov, (*gum_col, max(0, int(alpha * 0.85))), False, ridge_pts, 3)
                # 4 sharp triangular fangs pointing inward
                for fx in (-16, -6, 6, 16):
                    tip_len = 13 if abs(fx) == 16 else 9
                    fy_base = base_y + sign * (3 if abs(fx) == 16 else 0)
                    tri = [
                        (cx + fx - 4, fy_base),
                        (cx + fx + 4, fy_base),
                        (cx + fx, fy_base - sign * tip_len),
                    ]
                    pygame.draw.polygon(ov, (*fang_col, alpha), tri)
            if not is_miss and 0.42 <= u <= 0.88:
                bu = (u - 0.42) / 0.46
                pygame.draw.circle(ov, (235, 48, 56, int(210 * (1.0 - bu))), (cx, cy), int(12 + bu * 18), 3)
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))
            return

        if eff == "mon_tail_spin":
            # Machine Gunn's unique clockwise/counter-clockwise roaring tail-sweep:
            # Crisp rotational motion lines around his spin axis; crimson blood splatter on HIT, motion lines ONLY on MISS!
            box = getattr(self, "_active_monster_sprite_box", None)
            if box is not None:
                bx0, by0, bw, bh, is_flipped = box
                spine_x = bx0 + bw * 0.5
                floor_y = by0 + bh
                gunn_h = float(bh)
                dir_s = -1.0 if is_flipped else 1.0
            else:
                spine_x = float(p0[0])
                floor_y = float(p0[1] + ts // 2)
                gunn_h = float(max(64, int(round(ts * 1.45))))
                dir_s = -1.0 if (p1[0] < p0[0]) else 1.0

            min_x = int(min(spine_x, p1[0]) - gunn_h)
            min_y = int(min(floor_y - gunn_h, p1[1]) - 48)
            max_x = int(max(spine_x, p1[0]) + gunn_h)
            max_y = int(max(floor_y, p1[1]) + 32)
            spin_ov = pygame.Surface((max(16, max_x - min_x), max(16, max_y - min_y)), pygame.SRCALPHA)

            # 1. Curved rotational motion lines bridging the hard snap-cut (0.13..0.88)
            if 0.12 <= u <= 0.90:
                if u < 0.72:
                    mu = (u - 0.12) / 0.60
                    m_alpha = math.sin(min(1.0, mu / 0.82) * math.pi) if mu < 0.82 else 0.0
                else:
                    mu = 0.85 + ((u - 0.72) / 0.18) * 0.15
                    m_alpha = (1.0 - (u - 0.72) / 0.18) * 0.34
                if m_alpha > 0.02:
                    cy_arc = floor_y - gunn_h * 0.34 - min_y
                    cx_arc = spine_x - min_x
                    sweep_shift = (mu - 0.5) * 0.35
                    arc_specs = (
                        (-gunn_h * 0.25, gunn_h * 0.42, gunn_h * 0.09, -2.35, 0.45, 2, 0.48),
                        (gunn_h * 0.02, gunn_h * 0.86, gunn_h * 0.19, -1.62, 0.58, 3, 0.78),
                        (gunn_h * 0.10, gunn_h * 0.70, gunn_h * 0.14, -1.18, 0.72, 2, 0.54),
                    )
                    for y_off, rx, ry, a0, a1, lw, op in arc_specs:
                        pts = []
                        steps = 14
                        for i in range(steps + 1):
                            t = i / steps
                            a = (a0 + sweep_shift) + ((a1 - a0) * t)
                            lx = rx * 0.10 + math.cos(a) * rx
                            ly = y_off + math.sin(a) * ry
                            pts.append((cx_arc + dir_s * lx, cy_arc + ly))
                        # Taper brightness along sweep direction
                        for i in range(len(pts) - 1):
                            t = (i + 1) / len(pts)
                            al = max(0, min(255, int(round(240 * op * m_alpha * (0.20 + 0.80 * t)))))
                            col = (232, 240, 250, al) if t > 0.65 else (196, 210, 226, al)
                            pygame.draw.line(spin_ov, col, pts[i], pts[i + 1], lw)

            # 2. On HIT only: crisp directional crimson blood splatter right at tail-impact height!
            if (not is_miss) and 0.20 <= u <= 0.96:
                bu = (u - 0.20) / 0.76
                hit_x = float(p1[0]) - dir_s * 4.0 - min_x
                # Anchor impact right at waist/thigh height where the sweeping spiked tail connects!
                hit_y = (floor_y - gunn_h * 0.32) - min_y
                fl_local = floor_y - min_y
                # Sharp arterial spray streaks + 22 varied crimson droplets arcing outward & down to flagstones
                seed_base = int(b.src_tile[0] * 31 + b.dst_tile[1] * 17)
                t_sec = bu * 0.42
                if bu < 0.42:
                    sa = max(0, min(255, int(round(220 * (1.0 - bu / 0.42)))))
                    for ray_a, ray_len, col_r in (
                        (-0.42, 14.0, (198, 20, 26)),
                        (-0.14, 18.0, (152, 12, 18)),
                        (0.18, 15.0, (214, 28, 32)),
                        (0.46, 11.0, (134, 10, 14)),
                    ):
                        r_now = 4.0 + bu * ray_len * 2.1
                        ex_r = hit_x + dir_s * math.cos(ray_a) * r_now
                        ey_r = hit_y + math.sin(ray_a) * r_now
                        pygame.draw.line(
                            spin_ov,
                            (*col_r, sa),
                            (int(round(hit_x)), int(round(hit_y))),
                            (int(round(ex_r)), int(round(ey_r))),
                            2,
                        )
                for k in range(22):
                    h1 = math.sin((k + 1) * 12.9898 + seed_base * 0.7) * 43758.5453
                    f1 = h1 - math.floor(h1)
                    h2 = math.sin((k + 1) * 78.233 + seed_base * 1.3) * 24634.6345
                    f2 = h2 - math.floor(h2)
                    spread = (f1 - 0.45) * 1.25
                    spd = 46.0 + f2 * 96.0
                    vx = dir_s * math.cos(spread) * spd
                    vy = (math.sin(spread) - 0.34) * spd
                    px_d = hit_x + vx * t_sec
                    py_d = hit_y + vy * t_sec + 175.0 * (t_sec * t_sec)
                    if py_d > fl_local:
                        py_d = fl_local
                    al = max(0, min(255, int(round(240 * (1.0 - max(0.0, (bu - 0.50) / 0.50))))))
                    if al <= 4:
                        continue
                    col = (122, 10, 14, al) if (k % 3 == 0) else ((208, 22, 28, al) if (k % 3 == 1) else (168, 14, 18, al))
                    rad = 1 if (k % 3 == 0) else 2
                    if py_d < fl_local - 1.0:
                        tail_x = px_d - vx * 0.028
                        tail_y = py_d - (vy + 350.0 * t_sec) * 0.028
                        pygame.draw.line(spin_ov, col, (int(round(tail_x)), int(round(tail_y))), (int(round(px_d)), int(round(py_d))), rad)
                    else:
                        pygame.draw.ellipse(spin_ov, col, (int(round(px_d - rad)), int(round(py_d - 1)), rad * 2 + 1, 2))

            surface.blit(spin_ov, (min_x, min_y))
            return

        if eff == "mon_tail":
            # Wide sweeping sinuous tail/whip lash with bright kinetic crack at the tip!
            alpha = int(round((125 if is_miss else (248 if is_crit else 220)) * fade))
            tail_col = (168, 174, 184) if is_miss else ((248, 185, 88) if is_crit else (206, 148, 86))
            core_col = (210, 214, 222) if is_miss else (255, 238, 198)
            mid_x = int(round(p0[0] * 0.30 + p1[0] * 0.70))
            mid_y = int(round(p0[1] * 0.30 + p1[1] * 0.70))
            sweep = 2.65
            start_a = ang - sweep * 0.62
            cur_a = start_a + sweep * min(1.0, u * 1.18)
            tail_a = max(start_a, cur_a - sweep * 0.78)
            pts_outer = []
            pts_inner = []
            steps = 16
            for i in range(steps + 1):
                t = i / steps
                a = tail_a + (cur_a - tail_a) * t
                rad = 32.0 + 12.0 * math.sin(t * math.pi)
                thick = 2.0 + 7.5 * (t ** 1.3)
                pts_outer.append((cx + math.cos(a) * rad, cy + math.sin(a) * rad))
                pts_inner.append((cx + math.cos(a) * max(5.0, rad - thick), cy + math.sin(a) * max(5.0, rad - thick)))
            poly = pts_outer + list(reversed(pts_inner))
            if len(poly) >= 3:
                pygame.draw.polygon(ov, (*tail_col, max(0, int(alpha * 0.65))), poly)
                pygame.draw.lines(ov, (*core_col, alpha), False, pts_outer, 2)
            # Whip-crack starburst at the lash tip
            if not is_miss and 0.35 <= u <= 0.85 and pts_outer:
                tx_p, ty_p = int(pts_outer[-1][0]), int(pts_outer[-1][1])
                wu = (u - 0.35) / 0.50
                wa = int(230 * (1.0 - wu))
                for k in range(6):
                    sa = k * (math.tau / 6.0) + wu * 0.4
                    pygame.draw.line(
                        ov,
                        (*core_col, wa),
                        (tx_p + int(math.cos(sa) * 3), ty_p + int(math.sin(sa) * 3)),
                        (tx_p + int(math.cos(sa) * (10 + wu * 10)), ty_p + int(math.sin(sa) * (10 + wu * 10))),
                        2,
                    )
            surface.blit(ov, (mid_x - cx, mid_y - cy))
            return

        if eff == "mon_slam":
            # Heavy ground-shaking stone dust shockwave ring + flying debris flecks!
            alpha = int(round((120 if is_miss else (245 if is_crit else 220)) * fade))
            ring_col = (165, 165, 175) if is_miss else ((248, 178, 86) if is_crit else (212, 168, 112))
            dust_col = (145, 134, 118)
            rx = int(round(12 + u * (36 if is_crit else 28)))
            ry = int(round(6 + u * (18 if is_crit else 14)))
            base_y = cy + 12
            pygame.draw.ellipse(ov, (*ring_col, alpha), (cx - rx, base_y - ry, rx * 2, ry * 2), 3)
            if rx > 16:
                pygame.draw.ellipse(ov, (*dust_col, max(0, alpha // 2)), (cx - rx + 5, base_y - ry + 3, (rx - 5) * 2, max(4, (ry - 3) * 2)), 2)
            # Radial stone debris shards bursting upward/outward
            for k in range(10):
                da = k * (math.tau / 10.0) + 0.2
                d1 = 8 + u * 12
                d2 = 14 + u * (28 if is_crit else 22)
                sx_d = cx + int(math.cos(da) * d1)
                sy_d = base_y + int(math.sin(da) * d1 * 0.55) - int(u * 10)
                ex_d = cx + int(math.cos(da) * d2)
                ey_d = base_y + int(math.sin(da) * d2 * 0.55) - int(u * 16)
                pygame.draw.line(ov, (*ring_col, max(0, int(alpha * 0.85))), (sx_d, sy_d), (ex_d, ey_d), 2)
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))
            return

        if eff == "mon_thrust":
            # Razor-sharp piercing steel spear/dagger lunge with visible forged spearhead + puncture burst!
            alpha = int(round((140 if is_miss else (255 if is_crit else 240)) * fade))
            steel = (188, 196, 210) if is_miss else ((255, 232, 152) if is_crit else (242, 234, 224))
            edge = (130, 138, 154) if is_miss else (228, 62, 54)
            mid_x = int(round(p0[0] * 0.30 + p1[0] * 0.70))
            mid_y = int(round(p0[1] * 0.30 + p1[1] * 0.70))
            perp = ang + math.pi * 0.5
            len_f = 16.0 + min(1.0, u * 1.45) * 40.0
            sx_t = cx - math.cos(ang) * 24.0
            sy_t = cy - math.sin(ang) * 24.0
            ex_t = sx_t + math.cos(ang) * len_f
            ey_t = sy_t + math.sin(ang) * len_f
            pygame.draw.line(ov, (*edge, max(0, int(alpha * 0.72))), (sx_t, sy_t), (ex_t, ey_t), 7 if is_crit else 6)
            pygame.draw.line(ov, (112, 86, 62, alpha), (sx_t, sy_t), (ex_t - math.cos(ang) * 12.0, ey_t - math.sin(ang) * 12.0), 3)
            tip_pt = (ex_t + math.cos(ang) * 7.0, ey_t + math.sin(ang) * 7.0)
            base_c = (ex_t - math.cos(ang) * 10.0, ey_t - math.sin(ang) * 10.0)
            wing_l = (base_c[0] + math.cos(perp) * 5.5, base_c[1] + math.sin(perp) * 5.5)
            wing_r = (base_c[0] - math.cos(perp) * 5.5, base_c[1] - math.sin(perp) * 5.5)
            pygame.draw.polygon(ov, (*steel, alpha), [tip_pt, wing_l, wing_r])
            pygame.draw.line(ov, (255, 255, 255, alpha), base_c, tip_pt, 2)
            if not is_miss and u >= 0.28:
                pu = (u - 0.28) / 0.72
                pygame.draw.circle(ov, (*steel, int(230 * (1.0 - pu))), (int(ex_t), int(ey_t)), int(7 + pu * 16), 2)
            surface.blit(ov, (mid_x - cx, mid_y - cy))
            return

        # Monster melee weapons (`mon_slash` & `mon_chop`): bold sweeping steel-and-crimson arc + animated blade/axe!
        is_chop = (eff == "mon_chop")
        alpha = int(round((140 if is_miss else (255 if is_crit else 242)) * fade))
        trail_col = (184, 192, 206) if is_miss else ((255, 232, 148) if is_crit else (248, 226, 214))
        glow_col = (132, 140, 155) if is_miss else ((252, 92, 58) if is_crit else (214, 52, 56))
        mid_x = int(round(p0[0] * 0.38 + p1[0] * 0.62))
        mid_y = int(round(p0[1] * 0.38 + p1[1] * 0.62))
        rad = (38.0 if is_chop else 34.0) * (1.12 if is_crit else 1.0)
        sweep = 2.05 if is_chop else 1.78
        start_a = ang - sweep * 0.56
        cur_a = start_a + sweep * min(1.0, u * 1.28)
        tail_a = max(start_a, cur_a - sweep * 0.66)
        pts_outer = []
        pts_inner = []
        for i in range(15):
            t = i / 14.0
            a = tail_a + (cur_a - tail_a) * t
            rx = rad * (0.90 if is_chop else 1.05)
            ry = rad * (1.12 if is_chop else 0.88)
            thick = (4.5 + 10.5 * t) * (1.18 if is_crit else 1.0)
            pts_outer.append((cx + math.cos(a) * rx, cy + math.sin(a) * ry))
            pts_inner.append((cx + math.cos(a) * max(4.0, rx - thick), cy + math.sin(a) * max(4.0, ry - thick)))
        poly = pts_outer + list(reversed(pts_inner))
        if len(poly) >= 3:
            pygame.draw.polygon(ov, (*glow_col, max(0, int(alpha * 0.58))), poly)
            pygame.draw.lines(ov, (*trail_col, alpha), False, pts_outer, 4 if is_crit else 3)

        # Animated gleaming steel sword edge / heavy battleaxe head slicing along the leading arc!
        lead_a = cur_a
        rx_l = rad * (0.90 if is_chop else 1.05)
        ry_l = rad * (1.12 if is_chop else 0.88)
        tip_x = cx + math.cos(lead_a) * (rx_l + 2.0)
        tip_y = cy + math.sin(lead_a) * (ry_l + 2.0)
        hilt_x = cx + math.cos(lead_a) * max(4.0, rx_l - 23.0)
        hilt_y = cy + math.sin(lead_a) * max(4.0, ry_l - 23.0)
        b_ang = math.atan2(tip_y - hilt_y, tip_x - hilt_x)
        b_perp = b_ang + math.pi * 0.5
        if is_chop:
            pygame.draw.line(ov, (108, 82, 56, alpha), (hilt_x, hilt_y), (tip_x, tip_y), 3)
            head_c = (hilt_x + math.cos(b_ang) * 18.0, hilt_y + math.sin(b_ang) * 18.0)
            axe_poly = [
                (head_c[0] - math.cos(b_ang) * 3.0, head_c[1] - math.sin(b_ang) * 3.0),
                (head_c[0] + math.cos(b_ang) * 6.5 + math.cos(b_perp) * 9.5, head_c[1] + math.sin(b_ang) * 6.5 + math.sin(b_perp) * 9.5),
                (head_c[0] + math.cos(b_ang) * 1.5 + math.cos(b_perp) * 12.0, head_c[1] + math.sin(b_ang) * 1.5 + math.sin(b_perp) * 12.0),
                (head_c[0] - math.cos(b_ang) * 5.5 + math.cos(b_perp) * 8.0, head_c[1] - math.sin(b_ang) * 5.5 + math.sin(b_perp) * 8.0),
            ]
            pygame.draw.polygon(ov, (196, 204, 216, alpha), axe_poly)
            pygame.draw.polygon(ov, (255, 245, 232, alpha), axe_poly, 2)
        else:
            blade_poly = [
                (hilt_x + math.cos(b_perp) * 2.5, hilt_y + math.sin(b_perp) * 2.5),
                (tip_x, tip_y),
                (hilt_x - math.cos(b_perp) * 2.5, hilt_y - math.sin(b_perp) * 2.5),
            ]
            pygame.draw.polygon(ov, (214, 224, 236, int(alpha * 0.90)), blade_poly)
            pygame.draw.line(ov, (255, 255, 255, alpha), (hilt_x, hilt_y), (tip_x, tip_y), 2)
            cg_a = (hilt_x + math.cos(b_perp) * 5.5, hilt_y + math.sin(b_perp) * 5.5)
            cg_b = (hilt_x - math.cos(b_perp) * 5.5, hilt_y - math.sin(b_perp) * 5.5)
            pygame.draw.line(ov, (152, 134, 108, alpha), cg_a, cg_b, 2)

        if not is_miss and 0.22 <= u <= 0.80:
            su = (u - 0.22) / 0.58
            sp_alpha = int(round(240 * (1.0 - su)))
            sp_count = 9 if is_crit else 6
            for k in range(sp_count):
                sa = ang + (k / sp_count) * math.tau + 0.25
                d1 = 7 + su * 9
                d2 = 14 + su * (24 if is_crit else 17)
                pygame.draw.line(
                    ov,
                    (*trail_col, sp_alpha),
                    (cx + int(math.cos(sa) * d1), cy + int(math.sin(sa) * d1)),
                    (cx + int(math.cos(sa) * d2), cy + int(math.sin(sa) * d2)),
                    2,
                )

        surface.blit(ov, (mid_x - cx, mid_y - cy))

    def _draw_monster_wave2_vfx(
        self,
        surface: pygame.Surface,
        b: CombatAnimBeat,
        p0: tuple[int, int],
        p1: tuple[int, int],
        *,
        ts: int = 56,
    ) -> None:
        """Render Wave-2 Monster VFX: Ranged projectiles, Fire/Frost/Acid breath cones, Lightning, Quantum, Spectral, Poison, Necrotic, & Paralysis."""
        p = b.progress
        if p < 0.14 or p > 0.96:
            return
        u = (p - 0.14) / 0.82
        eff = b.effect_id
        is_miss = (b.outcome == "miss")
        is_crit = (b.outcome == "crit")
        fade = math.sin(u * math.pi)
        # Lift origin (mouth/caster hands) and target (hero torso) above tile center to match 2.5D standing sprites
        p0 = (p0[0], p0[1] - int(round(ts * 0.42)))
        p1 = (p1[0], p1[1] - int(round(ts * 0.36)))

        ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        perp = ang + math.pi * 0.5
        dist = max(24.0, math.hypot(p1[0] - p0[0], p1[1] - p0[1]))

        # Use a clean local bounding overlay spanning p0 and p1 with generous padding
        min_x = min(p0[0], p1[0]) - 64
        min_y = min(p0[1], p1[1]) - 64
        max_x = max(p0[0], p1[0]) + 64
        max_y = max(p0[1], p1[1]) + 64
        ov = pygame.Surface((max(16, max_x - min_x), max(16, max_y - min_y)), pygame.SRCALPHA)
        s0 = (p0[0] - min_x, p0[1] - min_y)
        s1 = (p1[0] - min_x, p1[1] - min_y)

        if eff == "mon_machine_gun":
            # Machine Gunn 5-round belt-fed M60 burst:
            # Exact pixel-locked flash-hider tip (0.9493, 0.6052) @ +17.71° bore angle + receiver brass ejection (0.5856, 0.5065)
            box = getattr(self, "_active_monster_sprite_box", None)
            if box is not None:
                bx0, by0, bw, bh, is_flipped = box
            else:
                bh = max(64, int(round(ts * 1.45)))
                bw = bh
                is_flipped = bool(p1[0] < p0[0])
                bx0 = int(round(p0[0] - bw * 0.5))
                by0 = int(round(p0[1] + ts * 0.5 - bh))

            dir_x = -1.0 if is_flipped else 1.0
            bore_rad = math.radians(17.71)
            ux_b = dir_x * math.cos(bore_rad)
            uy_b = math.sin(bore_rad)  # barrel always pitches slightly downward along bore axis
            px_b = -uy_b
            py_b = ux_b

            muzzle_nx = (1.0 - 0.9493) if is_flipped else 0.9493
            eject_nx = (1.0 - 0.5856) if is_flipped else 0.5856
            mx = bx0 + muzzle_nx * bw
            my = by0 + 0.6052 * bh
            ex = bx0 + eject_nx * bw
            ey = by0 + 0.5065 * bh
            floor_y = by0 + bh

            mg_min_x = int(min(mx, ex, p1[0]) - 72)
            mg_min_y = int(min(my, ey, p1[1]) - 64)
            mg_max_x = int(max(mx, ex, p1[0]) + 72)
            mg_max_y = int(max(floor_y, p1[1]) + 48)
            mg_ov = pygame.Surface((max(16, mg_max_x - mg_min_x), max(16, mg_max_y - mg_min_y)), pygame.SRCALPHA)
            lmx, lmy = mx - mg_min_x, my - mg_min_y
            lex, ley = ex - mg_min_x, ey - mg_min_y
            lfl = floor_y - mg_min_y

            shot_ts = (0.04, 0.21, 0.38, 0.55, 0.72)
            for s_idx, st in enumerate(shot_ts):
                dt_s = u - st
                if dt_s < 0.0:
                    continue

                # 1. Subtle muzzle gunsmoke puff drifting forward & upward
                if dt_s < 0.34:
                    su = dt_s / 0.34
                    sa = max(0, min(255, int(round(68 * (1.0 - su)))))
                    sr = max(2, int(round(3.5 + su * 8.0)))
                    sx_p = lmx + ux_b * (6.0 + su * 20.0)
                    sy_p = lmy + uy_b * (6.0 + su * 20.0) - su * 10.0
                    pygame.draw.circle(mg_ov, (186, 190, 200, sa), (int(round(sx_p)), int(round(sy_p))), sr)

                # 2. Hot golden tracer streak flying straight down the +17.71° bore axis
                if dt_s < 0.17:
                    tu = dt_s / 0.17
                    ta = max(0, min(255, int(round(235 * (1.0 - tu * 0.65)))))
                    head_d = 10.0 + tu * max(36.0, dist * 0.95)
                    tail_d = max(0.0, head_d - 22.0)
                    p_head = (int(round(lmx + ux_b * head_d)), int(round(lmy + uy_b * head_d)))
                    p_tail = (int(round(lmx + ux_b * tail_d)), int(round(lmy + uy_b * tail_d)))
                    pygame.draw.line(mg_ov, (255, 232, 134, ta), p_tail, p_head, 2)

                # 3. Birdcage M60 muzzle flash locked strictly onto flash-hider tip & bore axis!
                if dt_s < 0.105:
                    fi = 1.0 - (dt_s / 0.105)
                    jitter = 0.92 + ((s_idx * 37) % 13) * 0.015
                    sc = max(14.0, bh * 0.27) * fi * jitter

                    # Warm radial muzzle glow
                    for gr, ga, gc in (
                        (sc * 1.15, int(92 * fi), (255, 118, 22)),
                        (sc * 0.65, int(155 * fi), (255, 206, 92)),
                    ):
                        pygame.draw.circle(
                            mg_ov,
                            (*gc, max(0, min(255, ga))),
                            (int(round(lmx + ux_b * sc * 0.32)), int(round(lmy + uy_b * sc * 0.32))),
                            max(2, int(round(gr))),
                        )

                    # Main supersonic flame spear along +17.71° bore axis
                    spear_outer = [
                        (lmx, lmy),
                        (lmx + ux_b * sc * 0.45 + px_b * sc * 0.24, lmy + uy_b * sc * 0.45 + py_b * sc * 0.24),
                        (lmx + ux_b * sc * 1.72, lmy + uy_b * sc * 1.72),
                        (lmx + ux_b * sc * 0.45 - px_b * sc * 0.24, lmy + uy_b * sc * 0.45 - py_b * sc * 0.24),
                    ]
                    pygame.draw.polygon(mg_ov, (255, 148, 36, max(0, min(255, int(215 * fi)))), spear_outer)

                    spear_inner = [
                        (lmx, lmy),
                        (lmx + ux_b * sc * 0.38 + px_b * sc * 0.13, lmy + uy_b * sc * 0.38 + py_b * sc * 0.13),
                        (lmx + ux_b * sc * 1.18, lmy + uy_b * sc * 1.18),
                        (lmx + ux_b * sc * 0.38 - px_b * sc * 0.13, lmy + uy_b * sc * 0.38 - py_b * sc * 0.13),
                    ]
                    pygame.draw.polygon(mg_ov, (255, 244, 178, max(0, min(255, int(245 * fi)))), spear_inner)

                    # Birdcage side-port flame vents (±50° off bore axis)
                    for side in (-1.0, 1.0):
                        sa_rad = math.atan2(uy_b, ux_b) + side * 0.88
                        sux, suy = math.cos(sa_rad), math.sin(sa_rad)
                        spx, spy = -suy, sux
                        vent_poly = [
                            (lmx, lmy),
                            (lmx + sux * sc * 0.28 + spx * sc * 0.12, lmy + suy * sc * 0.28 + spy * sc * 0.12),
                            (lmx + sux * sc * 0.78, lmy + suy * sc * 0.78),
                            (lmx + sux * sc * 0.28 - spx * sc * 0.12, lmy + suy * sc * 0.28 - spy * sc * 0.12),
                        ]
                        pygame.draw.polygon(mg_ov, (255, 192, 74, max(0, min(255, int(210 * fi)))), vent_poly)

                    # White-hot bore core right at flash hider
                    pygame.draw.circle(
                        mg_ov,
                        (255, 255, 242, max(0, min(255, int(250 * fi)))),
                        (int(round(lmx + ux_b * sc * 0.14)), int(round(lmy + uy_b * sc * 0.14))),
                        max(2, int(round(sc * 0.18))),
                    )

                # 4. Spent brass 7.62mm casing arcing out of M60 receiver ejection port & bouncing on stone floor!
                if dt_s < 0.65:
                    t_c = dt_s * 0.64
                    vx_c = -dir_x * (18.0 + (s_idx % 3) * 7.0)
                    vy_c = -(56.0 + (s_idx % 2) * 14.0)
                    cx_c = lex + vx_c * t_c
                    cy_c = ley + vy_c * t_c + 195.0 * (t_c * t_c)
                    if cy_c > lfl:
                        # Single crisp floor bounce
                        over = cy_c - lfl
                        cy_c = max(lfl - 8.0, lfl - over * 0.35)
                    ca = max(0, min(255, int(round(240 * (1.0 - max(0.0, (dt_s - 0.38) / 0.27))))))
                    if ca > 8:
                        rot_c = dt_s * 24.0 + s_idx * 1.1
                        dx_c = math.cos(rot_c) * 2.4
                        dy_c = math.sin(rot_c) * 2.4
                        pygame.draw.line(
                            mg_ov,
                            (242, 204, 104, ca),
                            (int(round(cx_c - dx_c)), int(round(cy_c - dy_c))),
                            (int(round(cx_c + dx_c)), int(round(cy_c + dy_c))),
                            2,
                        )

            surface.blit(mg_ov, (mg_min_x, mg_min_y))
            return

        if eff == "mon_ranged":
            # Spinning hurled rock/iron projectile flying along a slight arc + impact burst!
            alpha = int(round((145 if is_miss else 245) * min(1.0, fade * 1.4)))
            fly_u = min(1.0, u / 0.68)
            arc_h = math.sin(fly_u * math.pi) * 14.0
            px = s0[0] + (s1[0] - s0[0]) * fly_u
            py = s0[1] + (s1[1] - s0[1]) * fly_u - arc_h
            # Streaked wind trail behind projectile
            for k in range(1, 5):
                tu = max(0.0, fly_u - k * 0.08)
                tx = s0[0] + (s1[0] - s0[0]) * tu
                ty = s0[1] + (s1[1] - s0[1]) * tu - math.sin(tu * math.pi) * 14.0
                pygame.draw.circle(ov, (195, 185, 165, max(0, int(alpha * (0.45 - k * 0.09)))), (int(tx), int(ty)), max(2, 6 - k))
            # Jagged spinning stone/iron bolt body
            spin = u * 11.0
            poly = []
            for k in range(6):
                a = spin + k * (math.tau / 6.0)
                r = 7.0 if k % 2 == 0 else 4.5
                poly.append((px + math.cos(a) * r, py + math.sin(a) * r))
            pygame.draw.polygon(ov, (158, 146, 134, alpha), poly)
            pygame.draw.polygon(ov, (238, 224, 198, alpha), poly, 2)
            if u >= 0.58:
                iu = (u - 0.58) / 0.42
                ia = int(round((110 if is_miss else 225) * (1.0 - iu)))
                pygame.draw.circle(ov, (232, 204, 152, ia), (int(s1[0]), int(s1[1])), int(8 + iu * 18), 2)
            surface.blit(ov, (min_x, min_y))
            return

        if eff in ("mon_breath_fire", "mon_breath_frost", "mon_breath_acid"):
            # Billowing triangular elemental breath cone erupting from monster mouth across target!
            if eff == "mon_breath_fire":
                outer_c, mid_c, core_c = (218, 48, 22), (255, 134, 34), (255, 232, 138)
            elif eff == "mon_breath_frost":
                outer_c, mid_c, core_c = (62, 148, 228), (146, 224, 255), (242, 252, 255)
            else:  # acid
                outer_c, mid_c, core_c = (48, 142, 34), (134, 226, 56), (222, 255, 138)

            alpha = int(round((130 if is_miss else (245 if is_crit else 225)) * fade))
            reach = min(1.0, u / 0.48) * (dist + 18.0)
            half_spread = 28.0 if is_crit else 23.0
            tip_x = s0[0] + math.cos(ang) * reach
            tip_y = s0[1] + math.sin(ang) * reach

            for spread_m, col, a_m in ((1.0, outer_c, 0.55), (0.68, mid_c, 0.72), (0.36, core_c, 0.90)):
                hs = half_spread * spread_m * (0.55 + 0.45 * min(1.0, u * 1.4))
                wobble = math.sin(u * 18.0 + spread_m * 4.0) * 3.0
                cone = [
                    (s0[0] + math.cos(ang) * 6.0, s0[1] + math.sin(ang) * 6.0),
                    (tip_x + math.cos(perp) * (hs + wobble), tip_y + math.sin(perp) * (hs + wobble)),
                    (tip_x + math.cos(ang) * 8.0, tip_y + math.sin(ang) * 8.0),
                    (tip_x - math.cos(perp) * (hs - wobble), tip_y - math.sin(perp) * (hs - wobble)),
                ]
                pygame.draw.polygon(ov, (*col, max(0, int(alpha * a_m))), cone)

            # Swirling elemental particles (embers / icicle shards / acid bubbles) along the cone
            for k in range(9):
                t = ((u * 1.5 + k * 0.13) % 1.0)
                spread = ((k % 5) - 2) * 0.42 * half_spread * t
                px = s0[0] + math.cos(ang) * (reach * t) + math.cos(perp) * spread
                py = s0[1] + math.sin(ang) * (reach * t) + math.sin(perp) * spread
                if eff == "mon_breath_frost":
                    # Jagged diamond icicle shard
                    p_ic = [
                        (px + math.cos(ang) * 6, py + math.sin(ang) * 6),
                        (px + math.cos(perp) * 3, py + math.sin(perp) * 3),
                        (px - math.cos(ang) * 5, py - math.sin(ang) * 5),
                        (px - math.cos(perp) * 3, py - math.sin(perp) * 3),
                    ]
                    pygame.draw.polygon(ov, (*core_c, alpha), p_ic)
                else:
                    r = 4 if eff == "mon_breath_acid" else 3
                    pygame.draw.circle(ov, (*core_c, alpha), (int(px), int(py)), r)
            surface.blit(ov, (min_x, min_y))
            return

        if eff == "mon_lightning":
            # Jagged forked cyan-white electric arc crackling directly from monster to target!
            alpha = int(round((135 if is_miss else 250) * fade))
            segs = 8
            pts = [s0]
            for i in range(1, segs):
                t = i / float(segs)
                jitter = math.sin(i * 4.7 + u * 26.0) * (13.0 if is_crit else 10.0)
                bx = s0[0] + (s1[0] - s0[0]) * t + math.cos(perp) * jitter
                by = s0[1] + (s1[1] - s0[1]) * t + math.sin(perp) * jitter
                pts.append((bx, by))
            pts.append(s1)
            # Outer electric violet-blue glow + bright cyan bolt + hot white core
            pygame.draw.lines(ov, (95, 165, 255, max(0, int(alpha * 0.45))), False, pts, 9 if is_crit else 7)
            pygame.draw.lines(ov, (155, 232, 255, max(0, int(alpha * 0.85))), False, pts, 4)
            pygame.draw.lines(ov, (245, 252, 255, alpha), False, pts, 2)
            # Forked side arcs branching off mid-bolt
            for b_idx in (2, 4, 6):
                bp = pts[b_idx]
                f_ang = ang + (0.65 if b_idx % 4 == 0 else -0.65)
                fp = (bp[0] + math.cos(f_ang) * 18.0, bp[1] + math.sin(f_ang) * 18.0)
                pygame.draw.line(ov, (165, 236, 255, max(0, int(alpha * 0.8))), bp, fp, 2)
            # Crackling impact flash at target
            pygame.draw.circle(ov, (175, 238, 255, max(0, int(alpha * 0.75))), (int(s1[0]), int(s1[1])), int(10 + u * 14), 2)
            surface.blit(ov, (min_x, min_y))
            return

        if eff == "mon_quantum":
            # Swirling violet-magenta Quantum Wyrdness bolt & dual energy ribbons + arcane shockwave!
            alpha = int(round((140 if is_miss else (250 if is_crit else 235)) * fade))
            fly_u = min(1.0, u / 0.58)
            qx = s0[0] + (s1[0] - s0[0]) * fly_u
            qy = s0[1] + (s1[1] - s0[1]) * fly_u
            # Twin spiraling Quantum ribbons trailing from monster to bolt head
            for sign in (-1, 1):
                r_pts = []
                for i in range(11):
                    t = (i / 10.0) * fly_u
                    wave = math.sin(t * 10.0 + u * 12.0) * 9.0 * sign
                    rx = s0[0] + (s1[0] - s0[0]) * t + math.cos(perp) * wave
                    ry = s0[1] + (s1[1] - s0[1]) * t + math.sin(perp) * wave
                    r_pts.append((rx, ry))
                if len(r_pts) >= 2:
                    col = (195, 95, 255) if sign > 0 else (125, 215, 255)
                    pygame.draw.lines(ov, (*col, max(0, int(alpha * 0.8))), False, r_pts, 3)
            # Glowing Quantum bolt core
            pygame.draw.circle(ov, (175, 78, 245, max(0, int(alpha * 0.55))), (int(qx), int(qy)), 12)
            pygame.draw.circle(ov, (240, 215, 255, alpha), (int(qx), int(qy)), 5)
            # Expanding dark-violet Quantum shockwave ring on impact
            if u >= 0.45:
                iu = (u - 0.45) / 0.55
                ia = int(round((120 if is_miss else 235) * (1.0 - iu)))
                pygame.draw.circle(ov, (195, 110, 255, ia), (int(s1[0]), int(s1[1])), int(10 + iu * 26), 3)
                pygame.draw.circle(ov, (130, 232, 255, max(0, ia // 2)), (int(s1[0]), int(s1[1])), int(6 + iu * 18), 2)
            surface.blit(ov, (min_x, min_y))
            return

        if eff == "mon_spectral":
            # 3 undulating dark-indigo & ghostly pale-cyan siphon tendrils wrapping around target!
            alpha = int(round((130 if is_miss else 235) * fade))
            for idx, spread in enumerate((-1.0, 0.0, 1.0)):
                pts = []
                reach = min(1.0, u / 0.62)
                for i in range(11):
                    t = (i / 10.0) * reach
                    swirl = math.sin(t * 7.5 - u * 10.0 + idx * 1.4) * (10.0 + 4.0 * abs(spread)) + spread * 8.0 * math.sin(t * math.pi)
                    tx = s0[0] + (s1[0] - s0[0]) * t + math.cos(perp) * swirl
                    ty = s0[1] + (s1[1] - s0[1]) * t + math.sin(perp) * swirl
                    pts.append((tx, ty))
                if len(pts) >= 2:
                    pygame.draw.lines(ov, (34, 24, 62, max(0, int(alpha * 0.78))), False, pts, 6)
                    pygame.draw.lines(ov, (132, 212, 232, alpha), False, pts, 2)
            # Eerie chill halo tightening around target
            pygame.draw.circle(ov, (145, 224, 240, max(0, int(alpha * 0.75))), (int(s1[0]), int(s1[1])), int(26 - u * 10), 2)
            surface.blit(ov, (min_x, min_y))
            return

        if eff == "mon_poison":
            # Billowing sickly emerald-chartreuse venom cloud rolling over target + dripping toxin droplets!
            alpha = int(round((125 if is_miss else 230) * fade))
            cloud_u = min(1.0, u / 0.55)
            cx_p = s0[0] + (s1[0] - s0[0]) * (0.35 + 0.65 * cloud_u)
            cy_p = s0[1] + (s1[1] - s0[1]) * (0.35 + 0.65 * cloud_u)
            puffs = ((-14, -6, 15), (12, -8, 14), (0, 2, 18), (-10, 10, 13), (14, 8, 12))
            for ox, oy, rad in puffs:
                r_cur = int(rad * (0.55 + 0.55 * u))
                px = int(cx_p + ox * (0.6 + 0.5 * u))
                py = int(cy_p + oy * (0.6 + 0.5 * u) - u * 5.0)
                pygame.draw.circle(ov, (64, 168, 42, max(0, int(alpha * 0.45))), (px, py), r_cur)
                pygame.draw.circle(ov, (152, 236, 78, max(0, int(alpha * 0.65))), (px, py), max(3, r_cur // 2), 2)
            # Bright toxic venom droplets
            for k in range(6):
                dx_d = int(s1[0] + math.cos(k * 1.1 + u * 4.0) * (14 + u * 10))
                dy_d = int(s1[1] - 10 + (k % 3) * 8 + u * 16)
                pygame.draw.circle(ov, (195, 252, 108, alpha), (dx_d, dy_d), 3)
            surface.blit(ov, (min_x, min_y))
            return

        if eff == "mon_necrotic":
            # Curling black-violet necrotic rot tendrils coiling upward around target!
            alpha = int(round((125 if is_miss else 235) * fade))
            for k in range(4):
                pts = []
                base_a = k * (math.tau / 4.0) + u * 2.2
                for step in range(9):
                    t = step / 8.0
                    rad = 22.0 * (1.0 - t * 0.45)
                    a = base_a + t * 2.4
                    nx = s1[0] + math.cos(a) * rad
                    ny = s1[1] + 18.0 - t * (34.0 * min(1.0, u * 1.4)) + math.sin(a) * 5.0
                    pts.append((nx, ny))
                if len(pts) >= 2:
                    pygame.draw.lines(ov, (32, 12, 46, max(0, int(alpha * 0.85))), False, pts, 6)
                    pygame.draw.lines(ov, (175, 86, 224, alpha), False, pts, 2)
            pygame.draw.ellipse(ov, (148, 62, 204, max(0, int(alpha * 0.7))), (int(s1[0]) - 22, int(s1[1]) + 6, 44, 14), 2)
            surface.blit(ov, (min_x, min_y))
            return

        if eff == "mon_paralyze":
            # Crystalline pale-gold / cold-violet paralysis rune cage & snapping binding chains!
            alpha = int(round(245 * fade))
            snap = min(1.0, u / 0.40)
            rad = int(round(32.0 - snap * 8.0))
            cx_p, cy_p = int(s1[0]), int(s1[1])
            # Concentric locking octagon rune cage
            oct_pts = [
                (cx_p + math.cos(k * math.tau / 8.0 + 0.39) * rad, cy_p + math.sin(k * math.tau / 8.0 + 0.39) * rad)
                for k in range(8)
            ]
            pygame.draw.polygon(ov, (180, 125, 255, max(0, int(alpha * 0.28))), oct_pts)
            pygame.draw.polygon(ov, (242, 218, 148, alpha), oct_pts, 3)
            # Crisscrossing paralysis binding arcs
            for off_y in (-10, 0, 10):
                pygame.draw.line(ov, (220, 192, 255, alpha), (cx_p - rad + 3, cy_p + off_y), (cx_p + rad - 3, cy_p - off_y), 2)
            pygame.draw.circle(ov, (255, 240, 195, max(0, int(alpha * 0.85))), (cx_p, cy_p), max(6, rad - 8), 2)
            surface.blit(ov, (min_x, min_y))
            return

    def _draw_monster_sweep_vfx(
        self,
        surface: pygame.Surface,
        b: CombatAnimBeat,
        p0: tuple[int, int],
        target_pts: list[tuple[int, int]],
        *,
        ts: int = 56,
    ) -> None:
        """Render Wave-3 Multi-Attack Boss Party Sweeps across 2+ struck party members!

        Supports:
          - Panning elemental dragon breath cones (`mon_breath_fire`, `mon_breath_frost`, `mon_breath_acid`)
          - Chained forked lightning leaping victim-to-victim (`mon_lightning`)
          - Expanding Quantum / spectral / poison / necrotic party-wide wave + connecting energy ribbons
          - Wide crimson-and-steel multi-target cleave arc / seismic shockwave across the battle line
        """
        if not target_pts:
            return
        p = b.progress
        if p < 0.14 or p > 0.96:
            return
        u = (p - 0.14) / 0.82
        eff = b.effect_id
        is_crit = (b.outcome == "crit")
        fade = math.sin(u * math.pi)

        # Lift origin and target points to torso/mouth height (keep mon_slam grounded on the floor)
        y_off_src = 0 if eff == "mon_slam" else int(round(ts * 0.42))
        y_off_dst = 0 if eff == "mon_slam" else int(round(ts * 0.38))
        o0 = (p0[0], p0[1] - y_off_src)
        pts_w = [(pt[0], pt[1] - y_off_dst) for pt in target_pts]

        xs = [o0[0]] + [pt[0] for pt in pts_w]
        ys = [o0[1]] + [pt[1] for pt in pts_w]
        min_x = min(xs) - 72
        min_y = min(ys) - 72
        max_x = max(xs) + 72
        max_y = max(ys) + 72
        ov = pygame.Surface((max(16, max_x - min_x), max(16, max_y - min_y)), pygame.SRCALPHA)
        s0 = (o0[0] - min_x, o0[1] - min_y)
        s_pts = [(pt[0] - min_x, pt[1] - min_y) for pt in pts_w]

        # 1. Sweeping Elemental Dragon Breath Cone panning smoothly from first victim to last!
        if eff in ("mon_breath_fire", "mon_breath_frost", "mon_breath_acid"):
            if eff == "mon_breath_fire":
                outer_c, mid_c, core_c = (218, 48, 22), (255, 134, 34), (255, 232, 138)
            elif eff == "mon_breath_frost":
                outer_c, mid_c, core_c = (62, 148, 228), (146, 224, 255), (242, 252, 255)
            else:
                outer_c, mid_c, core_c = (48, 142, 34), (134, 226, 56), (222, 255, 138)

            angs = [math.atan2(pt[1] - s0[1], pt[0] - s0[0]) for pt in s_pts]
            # Unwrap angles relative to angs[0] so pan sweeps across the shortest contiguous party arc
            a_base = angs[0]
            rel_angs = [a_base + ((a - a_base + math.pi) % math.tau - math.pi) for a in angs]
            a_min, a_max = min(rel_angs), max(rel_angs)
            if abs(a_max - a_min) < 0.45:
                a_mid = (a_min + a_max) * 0.5
                a_min, a_max = a_mid - 0.38, a_mid + 0.38
            cur_ang = a_min + (a_max - a_min) * min(1.0, u * 1.15)
            perp = cur_ang + math.pi * 0.5
            max_dist = max(42.0, max(math.hypot(pt[0] - s0[0], pt[1] - s0[1]) for pt in s_pts) + 20.0)
            reach = min(1.0, u / 0.32) * max_dist
            half_spread = 32.0 if is_crit else 27.0
            alpha = int(round((250 if is_crit else 232) * fade))
            tip_x = s0[0] + math.cos(cur_ang) * reach
            tip_y = s0[1] + math.sin(cur_ang) * reach

            for spread_m, col, a_m in ((1.0, outer_c, 0.55), (0.68, mid_c, 0.72), (0.36, core_c, 0.90)):
                hs = half_spread * spread_m
                cone = [
                    (s0[0] + math.cos(cur_ang) * 6.0, s0[1] + math.sin(cur_ang) * 6.0),
                    (tip_x + math.cos(perp) * hs, tip_y + math.sin(perp) * hs),
                    (tip_x + math.cos(cur_ang) * 10.0, tip_y + math.sin(cur_ang) * 10.0),
                    (tip_x - math.cos(perp) * hs, tip_y - math.sin(perp) * hs),
                ]
                pygame.draw.polygon(ov, (*col, max(0, int(alpha * a_m))), cone)

            # Lingering elemental impact scorch/frost/acid rings on every victim already swept
            for idx, pt in enumerate(s_pts):
                frac_v = idx / max(1, len(s_pts) - 1)
                if u >= frac_v * 0.65:
                    vu = min(1.0, (u - frac_v * 0.65) / 0.45)
                    va = int(round(220 * math.sin(vu * math.pi)))
                    pygame.draw.circle(ov, (*core_c, va), (int(pt[0]), int(pt[1])), int(10 + vu * 18), 3)
            surface.blit(ov, (min_x, min_y))
            return

        # 2. Forked Chain-Lightning Sweep leaping Boss -> Victim 1 -> Victim 2 -> ... -> Victim N!
        if eff == "mon_lightning":
            alpha = int(round(252 * fade))
            chain = [s0] + s_pts
            total_hops = len(chain) - 1
            for hop in range(total_hops):
                hop_start = (hop / max(1, total_hops)) * 0.55
                if u < hop_start:
                    continue
                a_pt, b_pt = chain[hop], chain[hop + 1]
                h_ang = math.atan2(b_pt[1] - a_pt[1], b_pt[0] - a_pt[0])
                h_perp = h_ang + math.pi * 0.5
                segs = 6
                j_pts = [a_pt]
                for i in range(1, segs):
                    t = i / float(segs)
                    jit = math.sin(i * 4.9 + u * 28.0 + hop * 2.1) * 11.0
                    j_pts.append((a_pt[0] + (b_pt[0] - a_pt[0]) * t + math.cos(h_perp) * jit, a_pt[1] + (b_pt[1] - a_pt[1]) * t + math.sin(h_perp) * jit))
                j_pts.append(b_pt)
                pygame.draw.lines(ov, (90, 162, 255, max(0, int(alpha * 0.45))), False, j_pts, 8)
                pygame.draw.lines(ov, (160, 236, 255, max(0, int(alpha * 0.88))), False, j_pts, 4)
                pygame.draw.lines(ov, (248, 252, 255, alpha), False, j_pts, 2)
                pygame.draw.circle(ov, (175, 238, 255, max(0, int(alpha * 0.8))), (int(b_pt[0]), int(b_pt[1])), int(10 + u * 14), 2)
            surface.blit(ov, (min_x, min_y))
            return

        # 3. Quantum / Spectral / Poison / Necrotic Party-Wide Expanding Shockwave + Tendrils!
        if eff in ("mon_quantum", "mon_spectral", "mon_poison", "mon_necrotic", "mon_paralyze"):
            pal = {
                "mon_quantum": ((188, 92, 255), (132, 224, 255)),
                "mon_spectral": ((82, 168, 212), (168, 236, 248)),
                "mon_poison": ((68, 178, 46), (178, 248, 96)),
                "mon_necrotic": ((134, 48, 188), (208, 122, 242)),
                "mon_paralyze": ((236, 206, 132), (195, 148, 255)),
            }[eff]
            c1, c2 = pal
            alpha = int(round(240 * fade))
            max_r = max(48.0, max(math.hypot(pt[0] - s0[0], pt[1] - s0[1]) for pt in s_pts) + 18.0)
            wave_r = int(round(14.0 + min(1.0, u * 1.15) * max_r))
            pygame.draw.circle(ov, (*c1, max(0, int(alpha * 0.72))), (int(s0[0]), int(s0[1])), wave_r, 4)
            pygame.draw.circle(ov, (*c2, max(0, int(alpha * 0.50))), (int(s0[0]), int(s0[1])), max(6, int(wave_r * 0.72)), 2)
            # Energy ribbons lashing out from boss to every struck party member
            for idx, pt in enumerate(s_pts):
                h_ang = math.atan2(pt[1] - s0[1], pt[0] - s0[0])
                h_perp = h_ang + math.pi * 0.5
                r_pts = []
                for i in range(9):
                    t = (i / 8.0) * min(1.0, u * 1.35)
                    sw = math.sin(t * 8.0 - u * 12.0 + idx * 1.7) * 8.0
                    r_pts.append((s0[0] + (pt[0] - s0[0]) * t + math.cos(h_perp) * sw, s0[1] + (pt[1] - s0[1]) * t + math.sin(h_perp) * sw))
                if len(r_pts) >= 2:
                    pygame.draw.lines(ov, (*c1, max(0, int(alpha * 0.78))), False, r_pts, 4)
                    pygame.draw.lines(ov, (*c2, alpha), False, r_pts, 2)
                pygame.draw.circle(ov, (*c2, max(0, int(alpha * 0.85))), (int(pt[0]), int(pt[1])), int(8 + u * 16), 2)
            surface.blit(ov, (min_x, min_y))
            return

        # 4. Physical Multi-Target Party Cleave Arc (or Heavy Ground Shockwave for `mon_slam`)!
        alpha = int(round((255 if is_crit else 242) * fade))
        if eff == "mon_slam":
            max_r = max(46.0, max(math.hypot(pt[0] - s0[0], pt[1] - s0[1]) for pt in s_pts) + 16.0)
            rx = int(round(16.0 + u * max_r))
            ry = int(round(8.0 + u * max_r * 0.52))
            pygame.draw.ellipse(ov, (238, 178, 96, alpha), (int(s0[0]) - rx, int(s0[1]) + 10 - ry, rx * 2, ry * 2), 4)
            for pt in s_pts:
                pygame.draw.circle(ov, (248, 212, 146, max(0, int(alpha * 0.8))), (int(pt[0]), int(pt[1]) + 8), int(8 + u * 16), 2)
            surface.blit(ov, (min_x, min_y))
            return

        # Wide sweeping crimson-steel party cleave arc spanning all struck targets!
        angs = [math.atan2(pt[1] - s0[1], pt[0] - s0[0]) for pt in s_pts]
        a_base = angs[0]
        rel_angs = [a_base + ((a - a_base + math.pi) % math.tau - math.pi) for a in angs]
        a_min = min(rel_angs) - 0.42
        a_max = max(rel_angs) + 0.42
        if (a_max - a_min) < 1.55:
            a_mid = (a_min + a_max) * 0.5
            a_min, a_max = a_mid - 0.88, a_mid + 0.88
        cur_a = a_min + (a_max - a_min) * min(1.0, u * 1.22)
        tail_a = max(a_min, cur_a - (a_max - a_min) * 0.68)
        rad = max(44.0, sum(math.hypot(pt[0] - s0[0], pt[1] - s0[1]) for pt in s_pts) / len(s_pts))
        glow_col = (252, 92, 58) if is_crit else (218, 48, 54)
        trail_col = (255, 232, 148) if is_crit else (248, 228, 216)

        pts_outer = []
        pts_inner = []
        for i in range(17):
            t = i / 16.0
            a = tail_a + (cur_a - tail_a) * t
            thick = 6.0 + 13.0 * t
            pts_outer.append((s0[0] + math.cos(a) * (rad + 6.0), s0[1] + math.sin(a) * (rad + 6.0)))
            pts_inner.append((s0[0] + math.cos(a) * max(6.0, rad + 6.0 - thick), s0[1] + math.sin(a) * max(6.0, rad + 6.0 - thick)))
        poly = pts_outer + list(reversed(pts_inner))
        if len(poly) >= 3:
            pygame.draw.polygon(ov, (*glow_col, max(0, int(alpha * 0.62))), poly)
            pygame.draw.lines(ov, (*trail_col, alpha), False, pts_outer, 4)

        # Impact sparks popping on every victim as the cleave sweeps across their tile!
        for idx, pt in enumerate(s_pts):
            frac_v = idx / max(1, len(s_pts) - 1)
            if u >= frac_v * 0.55:
                su = min(1.0, (u - frac_v * 0.55) / 0.45)
                sa_a = int(round(240 * (1.0 - su)))
                for k in range(6):
                    sa = k * (math.tau / 6.0) + idx * 0.4
                    pygame.draw.line(
                        ov,
                        (*trail_col, sa_a),
                        (int(pt[0] + math.cos(sa) * (5 + su * 6)), int(pt[1] + math.sin(sa) * (5 + su * 6))),
                        (int(pt[0] + math.cos(sa) * (12 + su * 18)), int(pt[1] + math.sin(sa) * (12 + su * 18))),
                        2,
                    )
        surface.blit(ov, (min_x, min_y))

    # -----------------------------------------------------------------------
    # Melee Slash Arcs, Axe Cleaves, Crit Bursts & Shield Block Sparks
    # -----------------------------------------------------------------------

    def _draw_melee_vfx(
        self,
        surface: pygame.Surface,
        b: CombatAnimBeat,
        p0: tuple[int, int],
        p1: tuple[int, int],
        *,
        ts: int = 56,
    ) -> None:
        """Render directional player and companion weapon slash, chop, jab, and cleave trails."""
        p = b.progress
        if p < 0.24 or p > 0.88:
            return
        u = (p - 0.24) / 0.64  # 0..1 across active swing arc
        spec = weapon_anim_spec(b.effect_id)
        is_miss = (b.outcome == "miss")
        is_crit = (b.outcome == "crit")

        ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        px_dist = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if px_dist > ts * 1.45:
            # Anchor corridor-dash cleave arc directly across the monster rather than mid-hallway!
            back = ts * 0.34
            mid_x = int(round(p1[0] - math.cos(ang) * back))
            mid_y = int(round(p1[1] - math.sin(ang) * back))
        else:
            mid_x = int(round(p0[0] * 0.35 + p1[0] * 0.65))
            mid_y = int(round(p0[1] * 0.35 + p1[1] * 0.65))

        ov = pygame.Surface((140, 140), pygame.SRCALPHA)
        ocx, ocy = 70, 70
        fade = math.sin(u * math.pi)
        alpha = int(round((110 if is_miss else (245 if is_crit else 210)) * fade))
        trail_col = (180, 188, 198) if is_miss else ((255, 224, 130) if is_crit else spec.trail_rgb)
        glow_col = (140, 150, 165) if is_miss else ((255, 130, 72) if is_crit else spec.glow_rgb)

        if spec.style == "jab":
            # Crisp fist impact shock-lines + burst at target
            r = int(round(10 + u * 16))
            pygame.draw.circle(ov, (*trail_col, max(0, alpha // 2)), (ocx, ocy), r, 2)
            for k in range(6):
                a = ang + (k - 2.5) * 0.45
                x_a = ocx + int(math.cos(a) * (6 + u * 8))
                y_a = ocy + int(math.sin(a) * (6 + u * 8))
                x_b = ocx + int(math.cos(a) * (14 + u * 18))
                y_b = ocy + int(math.sin(a) * (14 + u * 18))
                pygame.draw.line(ov, (*trail_col, alpha), (x_a, y_a), (x_b, y_b), 2)
        else:
            # Sweeping crescent slash / heavy cleave / overhead axe chop arc!
            rad = spec.arc_radius * (1.16 if is_crit else 1.0)
            sweep = 1.95 if spec.style != "slash" else 1.55
            start_a = ang - sweep * 0.55
            cur_a = start_a + sweep * min(1.0, u * 1.25)
            tail_a = max(start_a, cur_a - sweep * 0.65)
            steps = 12
            pts_outer = []
            pts_inner = []
            for i in range(steps + 1):
                t = i / steps
                a = tail_a + (cur_a - tail_a) * t
                # Axe chop arcs slightly higher/steeper; sword slashes sweep diagonally
                rx = rad * (0.85 if spec.style == "chop" else 1.05)
                ry = rad * (1.15 if spec.style == "chop" else 0.85)
                thickness = (3.5 + 8.5 * t) * (1.25 if is_crit else 1.0)
                pts_outer.append((ocx + math.cos(a) * rx, ocy + math.sin(a) * ry))
                pts_inner.append((ocx + math.cos(a) * max(4.0, rx - thickness), ocy + math.sin(a) * max(4.0, ry - thickness)))
            poly = pts_outer + list(reversed(pts_inner))
            if len(poly) >= 3:
                pygame.draw.polygon(ov, (*glow_col, max(0, int(alpha * 0.50))), poly)
                pygame.draw.lines(ov, (*trail_col, alpha), False, pts_outer, 3 if is_crit else 2)

            # Impact sparks at contact peak on hits / crits
            if not is_miss and 0.20 <= u <= 0.78:
                su = (u - 0.20) / 0.58
                sp_alpha = int(round(240 * (1.0 - su)))
                sp_count = 10 if is_crit else 6
                for k in range(sp_count):
                    sa = ang + (k / sp_count) * math.tau + 0.3
                    d1 = 6 + su * 10
                    d2 = 13 + su * (26 if is_crit else 18)
                    pygame.draw.line(
                        ov,
                        (*trail_col, sp_alpha),
                        (ocx + int(math.cos(sa) * d1), ocy + int(math.sin(sa) * d1)),
                        (ocx + int(math.cos(sa) * d2), ocy + int(math.sin(sa) * d2)),
                        2,
                    )

        surface.blit(ov, (mid_x - ocx, mid_y - ocy))

    def _draw_block_sparks(self, surface: pygame.Surface, b: CombatAnimBeat, p_pos: tuple[int, int]) -> None:
        """Draw metallic parry/shield-block spark bursts radiating from the defender's tile."""
        u = b.progress
        ov = pygame.Surface((110, 110), pygame.SRCALPHA)
        cx, cy = 55, 55
        fade = math.sin(u * math.pi)
        col = (195, 222, 255) if b.effect_id == "shield_block" else (245, 222, 165)
        r = int(round(14 + u * 16))
        pygame.draw.circle(ov, (*col, int(190 * fade)), (cx, cy), r, 2)
        for k in range(8):
            a = k * (math.tau / 8.0) + u * 0.5
            d1 = 10 + u * 6
            d2 = 18 + u * 18
            pygame.draw.line(
                ov,
                (255, 244, 210, int(235 * (1.0 - u))),
                (cx + int(math.cos(a) * d1), cy + int(math.sin(a) * d1)),
                (cx + int(math.cos(a) * d2), cy + int(math.sin(a) * d2)),
                2,
            )
        surface.blit(ov, (p_pos[0] - cx, p_pos[1] - cy))

    def _draw_hit_flash(self, surface: pygame.Surface, b: CombatAnimBeat, p_pos: tuple[int, int]) -> None:
        """Draw a brief translucent impact flash ring over the struck combatant."""
        u = b.progress
        ov = pygame.Surface((96, 96), pygame.SRCALPHA)
        cx, cy = 48, 48
        # Keep the hit ring subtle when any bespoke Wave 1/2 monster VFX is already active
        peak = 65 if b.effect_id in _MONSTER_ALL_FAMILIES else 135
        alpha = int(round(peak * math.sin(u * math.pi)))
        pygame.draw.circle(ov, (*b.color, alpha), (cx, cy), int(18 + u * 14), 2 if peak < 100 else 3)
        y_lift = 18 if b.effect_id in _MONSTER_ALL_FAMILIES else 0
        surface.blit(ov, (p_pos[0] - cx, p_pos[1] - cy - y_lift))

    # -----------------------------------------------------------------------
    # All 29 Quantum Spell Visual Effects
    # -----------------------------------------------------------------------

    def _draw_spell_vfx(
        self,
        surface: pygame.Surface,
        b: CombatAnimBeat,
        p0: tuple[int, int],
        p1: tuple[int, int],
        *,
        ts: int = 56,
    ) -> None:
        """Render world-space VFX for all Quantum spell families (bolts, arcs, blasts, webs, wards, singularities)."""
        spec = SPELL_VFX_SPECS.get(b.effect_id, ("bolt", (165, 130, 255), (120, 235, 255), 0.45, False))
        family, c1, c2, _, _ = spec
        if family == "phantasm":
            self._draw_phantasm_vfx(surface, b, p0, p1, c1=c1, c2=c2, ts=ts)
            return
        u = b.progress
        fade = math.sin(u * math.pi)
        ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])

        # Helper local surface centered on target tile (or hero tile for self-buffs)
        ov = pygame.Surface((160, 160), pygame.SRCALPHA)
        cx, cy = 80, 80

        if family in ("bolt", "fire_lance"):
            # Traveling glowing projectile from hero -> foe, exploding into impact sparks at u >= 0.58
            if u < 0.62:
                t = u / 0.62
                bx = int(round(p0[0] + (p1[0] - p0[0]) * t))
                by = int(round(p0[1] + (p1[1] - p0[1]) * t))
                for step in range(4, -1, -1):
                    tt = max(0.0, t - step * 0.06)
                    tx = int(round(p0[0] + (p1[0] - p0[0]) * tt))
                    ty = int(round(p0[1] + (p1[1] - p0[1]) * tt))
                    rr = max(3, 10 - step * 2)
                    pygame.draw.circle(surface, c1 if step > 0 else c2, (tx, ty), rr)
                pygame.draw.circle(surface, (255, 255, 255), (bx, by), 4)
            else:
                eu = (u - 0.62) / 0.38
                r = int(10 + eu * 36)
                pygame.draw.circle(ov, (*c1, int(210 * (1.0 - eu))), (cx, cy), r, 4)
                pygame.draw.circle(ov, (*c2, int(235 * (1.0 - eu))), (cx, cy), max(4, int(18 * (1.0 - eu))))
                for k in range(8):
                    a = k * (math.tau / 8.0) + eu * 0.7
                    pygame.draw.line(
                        ov,
                        (*c2, int(220 * (1.0 - eu))),
                        (cx + int(math.cos(a) * (8 + eu * 12)), cy + int(math.sin(a) * (8 + eu * 12))),
                        (cx + int(math.cos(a) * (18 + eu * 32)), cy + int(math.sin(a) * (18 + eu * 32))),
                        2,
                    )
                surface.blit(ov, (p1[0] - cx, p1[1] - cy))

        elif family == "lightning":
            # Jagged multi-segment forked lightning leaping directly from hero to monster!
            segs = 7
            pts = [p0]
            px_perp, py_perp = -math.sin(ang), math.cos(ang)
            for i in range(1, segs):
                t = i / segs
                jitter = math.sin(i * 4.7 + u * 24.0) * 14.0
                pts.append(
                    (
                        int(round(p0[0] + (p1[0] - p0[0]) * t + px_perp * jitter)),
                        int(round(p0[1] + (p1[1] - p0[1]) * t + py_perp * jitter)),
                    )
                )
            pts.append(p1)
            pygame.draw.lines(surface, c1, False, pts, 5)
            pygame.draw.lines(surface, c2, False, pts, 2)
            # Target electric flash
            pygame.draw.circle(ov, (*c1, int(190 * fade)), (cx, cy), int(16 + u * 24), 3)
            pygame.draw.circle(ov, (*c2, int(220 * fade)), (cx, cy), int(12 * fade))
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))

        elif family in ("death_beam", "disentangle"):
            # Crisp focused beam(s) from hero to foe
            beams = 3 if family == "disentangle" else 1
            for bi in range(beams):
                off = (bi - 1) * 10
                px_perp, py_perp = -math.sin(ang) * off, math.cos(ang) * off
                a0 = (int(p0[0] + px_perp), int(p0[1] + py_perp))
                a1 = (int(p1[0] + px_perp * (1.0 - u)), int(p1[1] + py_perp * (1.0 - u)))
                pygame.draw.line(surface, c1 if bi % 2 == 0 else c2, a0, a1, 5 if beams == 1 else 3)
                pygame.draw.line(surface, (240, 255, 240), a0, a1, 1)
            pygame.draw.circle(ov, (*c1, int(200 * fade)), (cx, cy), int(14 + u * 26), 3)
            pygame.draw.circle(ov, (*c2, int(185 * fade)), (cx, cy), int(22 * fade))
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))

        elif family in ("fire_pillar", "fire_wall", "fire_storm"):
            if family == "fire_pillar":
                h_col = int(20 + fade * 68)
                w_col = int(24 + fade * 16)
                pygame.draw.ellipse(ov, (*c1, int(175 * fade)), (cx - w_col // 2, cy - h_col + 24, w_col, h_col))
                pygame.draw.ellipse(ov, (*c2, int(220 * fade)), (cx - w_col // 3, cy - int(h_col * 0.7) + 24, (w_col * 2) // 3, int(h_col * 0.7)))
            elif family == "fire_wall":
                for k in range(-3, 4):
                    fx = cx + k * 14
                    fh = int(20 + (26 + 10 * math.sin(u * 14.0 + k)) * fade)
                    pygame.draw.ellipse(ov, (*c1, int(185 * fade)), (fx - 8, cy + 20 - fh, 16, fh))
                    pygame.draw.ellipse(ov, (*c2, int(215 * fade)), (fx - 4, cy + 20 - int(fh * 0.65), 8, int(fh * 0.65)))
            else:  # fire_storm raining fireballs
                for k in range(5):
                    ku = (u * 1.45 - k * 0.12)
                    if 0.0 <= ku <= 1.0:
                        fx = cx + (k - 2) * 18 - int((1.0 - ku) * 24)
                        fy = cy - int((1.0 - ku) * 64) + 12
                        pygame.draw.circle(ov, (*c1, int(220 * math.sin(ku * math.pi))), (fx, fy), 11)
                        pygame.draw.circle(ov, (*c2, int(245 * math.sin(ku * math.pi))), (fx, fy), 5)
                pygame.draw.circle(ov, (*c1, int(160 * fade)), (cx, cy + 6), int(18 + u * 34), 3)
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))

        elif family == "ice_storm":
            # Whirling crystalline frost shards & freezing ring
            pygame.draw.circle(ov, (*c1, int(170 * fade)), (cx, cy), int(14 + u * 38), 3)
            for k in range(8):
                a = k * (math.tau / 8.0) + u * 4.5
                dist = 10 + u * 32
                sx = cx + int(math.cos(a) * dist)
                sy = cy + int(math.sin(a) * dist)
                tip = (sx + int(math.cos(a) * 11), sy + int(math.sin(a) * 11))
                lpt = (sx + int(math.cos(a + 2.2) * 5), sy + int(math.sin(a + 2.2) * 5))
                rpt = (sx + int(math.cos(a - 2.2) * 5), sy + int(math.sin(a - 2.2) * 5))
                pygame.draw.polygon(ov, (*c2, int(230 * fade)), [tip, lpt, rpt])
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))

        elif family == "banish":
            # Crisp violet-cyan Quantum lance tearing open a vertical spatial seam at the target
            beam_env = math.sin(min(1.0, u / 0.72) * math.pi) if u < 0.72 else 0.0
            if beam_env > 0.05:
                head_x = p0[0] + (p1[0] - p0[0]) * min(1.0, u * 2.4)
                head_y = p0[1] + (p1[1] - p0[1]) * min(1.0, u * 2.4)
                pygame.draw.line(surface, (148, 86, 245), (int(p0[0]), int(p0[1])), (int(head_x), int(head_y)), 4)
                pygame.draw.line(surface, (190, 242, 255), (int(p0[0]), int(p0[1])), (int(head_x), int(head_y)), 1)
            tear_h = int(12 + min(1.0, u * 1.65) * 44)
            tear_w = max(2, int(6 * fade))
            pygame.draw.ellipse(ov, (142, 76, 248, int(155 * fade)), (cx - tear_w - 4, cy - tear_h, (tear_w + 4) * 2, tear_h * 2))
            pygame.draw.ellipse(ov, (128, 232, 255, int(185 * fade)), (cx - tear_w, cy - tear_h + 4, tear_w * 2, max(4, tear_h * 2 - 8)), 2)
            pygame.draw.line(ov, (245, 248, 255, int(230 * fade)), (cx, cy - tear_h + 6), (cx, cy + tear_h - 6), 2)
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))

        elif family in ("vortex", "gravity"):
            # Swirling imploding dark-violet rings
            rings = 3
            for r_i in range(rings):
                ru = (u + r_i * 0.22) % 1.0
                rad = int(46 * (1.0 - ru)) + 5
                pygame.draw.circle(ov, (*c1, int(215 * (1.0 - abs(ru - 0.5) * 1.6))), (cx, cy), rad, 3)
                # Spiral arms
                a = ru * math.tau * 1.5 + r_i * 2.1
                px = cx + int(math.cos(a) * rad)
                py = cy + int(math.sin(a) * rad)
                pygame.draw.circle(ov, (*c2, int(235 * fade)), (px, py), 4)
            pygame.draw.circle(ov, (18, 8, 30, int(190 * fade)), (cx, cy), int(12 * fade))
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))

        elif family == "moon_crusher":
            # Dramatic falling spectral moon slamming down from above + shockwave!
            if u < 0.55:
                tu = u / 0.55
                my = cy - int((1.0 - tu * tu) * 72)
                pygame.draw.circle(ov, (*c2, int(170 * tu)), (cx, my), 24)
                pygame.draw.circle(ov, (*c1, 240), (cx, my), 18)
                pygame.draw.circle(ov, (140, 145, 175, 180), (cx - 5, my - 4), 5)
                pygame.draw.circle(ov, (130, 135, 165, 170), (cx + 6, my + 5), 4)
            else:
                eu = (u - 0.55) / 0.45
                r = int(16 + eu * 56)
                pygame.draw.circle(ov, (*c2, int(235 * (1.0 - eu))), (cx, cy), r, 5)
                pygame.draw.circle(ov, (*c1, int(210 * (1.0 - eu))), (cx, cy), max(6, int(r * 0.68)), 3)
                pygame.draw.circle(ov, (255, 255, 255, int(220 * (1.0 - eu))), (cx, cy), max(4, int(22 * (1.0 - eu))))
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))

        elif family in ("plague", "bone_shards", "petrify"):
            if family == "plague":
                # Option 1 — Charnel Eclipse (Tier 6 Dark-Energy Siphon + Psychic Torment):
                # Beat 1 (0.00-0.36): ragged pitch-black Void Bloom sucking torchlight out of the tile
                # Beat 2 (0.18-0.76): obsidian shadow tendrils lashing inward + pale bone-ash mental agony arcs
                # Beat 3 (0.64-1.00): violent inward eclipse implosion + drifting soot & ash cinders
                ty_c = cy - 6  # Center on upper torso / head where mental agony strikes

                # 1. Ragged Void Bloom (expands 0.0 -> 0.42, holds taut, snaps inward 0.64 -> 0.90)
                if u < 0.92:
                    if u < 0.36:
                        b_env = math.sin((u / 0.36) * (math.pi * 0.5))
                        b_scale = 0.35 + 0.65 * b_env
                    elif u < 0.64:
                        b_env = 1.0
                        b_scale = 1.0 + 0.05 * math.sin((u - 0.36) * 26.0)
                    else:
                        cu = (u - 0.64) / 0.28
                        b_env = max(0.0, 1.0 - cu * cu)
                        b_scale = max(0.18, 1.0 - cu * 0.82)

                    # Soft multi-lobe dark shadow clouds (absorbs torchlight cleanly without hard circles)
                    lobes = (
                        (0, 0, 34, 158),
                        (-11, -7, 24, 118),
                        (12, -5, 23, 112),
                        (-8, 10, 22, 108),
                        (10, 9, 21, 104),
                    )
                    for lx, ly, lrad, la in lobes:
                        sx = cx + int(round(lx * b_scale))
                        sy = ty_c + int(round(ly * b_scale))
                        sr = max(4, int(round(lrad * b_scale)))
                        pygame.draw.circle(ov, (8, 5, 14, int(la * b_env)), (sx, sy), sr)
                    # Deep bruised-violet outer corona hugging the void rim
                    corona_r = max(6, int(round(40 * b_scale)))
                    pygame.draw.circle(ov, (88, 36, 138, int(92 * b_env)), (cx, ty_c), corona_r, 3)
                    pygame.draw.circle(ov, (*c1, int(68 * b_env)), (cx, ty_c), max(5, corona_r - 5), 1)

                    # Subtle dark siphon wisps pulling INWARD from outer gloom into the foe
                    if u < 0.68:
                        for wi in range(6):
                            wu = (u * 1.9 + wi * 0.17) % 1.0
                            wa = wi * (math.tau / 6.0) + 0.35 + u * 0.45
                            r_out = 58.0 * (1.0 - wu * 0.72)
                            r_in = max(8.0, r_out - 15.0)
                            w_alpha = int(125 * math.sin(wu * math.pi) * b_env)
                            if w_alpha > 8:
                                p_a = (cx + int(math.cos(wa) * r_out), ty_c + int(math.sin(wa) * r_out))
                                p_b = (cx + int(math.cos(wa + 0.14) * r_in), ty_c + int(math.sin(wa + 0.14) * r_in))
                                pygame.draw.line(ov, (18, 10, 28, w_alpha), p_a, p_b, 3)
                                pygame.draw.line(ov, (*c1, int(w_alpha * 0.85)), p_a, p_b, 1)

                # 2. Jagged Obsidian Shadow Tendrils + Pale Bone-Ash Mental Agony Arcs (Beat 2)
                if 0.14 <= u <= 0.82:
                    t_env = math.sin(((u - 0.14) / 0.68) * math.pi)
                    snap_in = 1.0 if u < 0.62 else max(0.15, 1.0 - ((u - 0.62) / 0.20) * 0.85)
                    # 6 asymmetrical jagged dark tendrils coiling inward toward the enemy's head/chest
                    base_angles = (-2.65, -1.85, -0.95, -0.25, 0.72, 2.15)
                    for ti, ba in enumerate(base_angles):
                        pts: list[tuple[int, int]] = []
                        segs = 6
                        r_start = (44.0 + (ti % 3) * 7.0) * snap_in
                        for si in range(segs + 1):
                            frac = si / float(segs)
                            rad = r_start * (1.0 - frac * 0.78)
                            curl = ba + frac * (0.52 if ti % 2 == 0 else -0.52) + math.sin(frac * 5.2 + u * 11.0 + ti * 1.7) * 0.18
                            px = cx + int(round(math.cos(curl) * rad))
                            py = ty_c - int(round(frac * 8.0)) + int(round(math.sin(curl) * rad * 0.85))
                            pts.append((px, py))
                        # Thick obsidian ink core + bruised ultraviolet edge highlight
                        pygame.draw.lines(ov, (10, 6, 16, int(220 * t_env)), False, pts, 4)
                        pygame.draw.lines(ov, (*c1, int(175 * t_env)), False, pts, 2)
                        pygame.draw.lines(ov, (*c2, int(110 * t_env)), False, pts[-3:], 1)

                    # Hairline pale-bone / ultraviolet psychic agony crackle around the foe's head
                    head_y = cy - 14
                    j_tick = int(u * 24.0)
                    for pi in range(5):
                        pa = pi * (math.tau / 5.0) + (j_tick * 0.63 + pi * 1.1)
                        r1 = 7.0 * snap_in
                        r2 = (16.0 + ((pi + j_tick) % 3) * 4.0) * snap_in
                        r3 = (25.0 + ((pi * 2 + j_tick) % 4) * 3.0) * snap_in
                        p_a = (cx + int(math.cos(pa) * r1), head_y + int(math.sin(pa) * r1 * 0.72))
                        p_b = (cx + int(math.cos(pa + 0.24) * r2), head_y + int(math.sin(pa + 0.24) * r2 * 0.72))
                        p_c = (cx + int(math.cos(pa - 0.14) * r3), head_y + int(math.sin(pa - 0.14) * r3 * 0.72))
                        p_col = c2 if pi % 2 == 0 else (164, 112, 232)
                        pygame.draw.lines(ov, (*p_col, int(215 * t_env)), False, [p_a, p_b, p_c], 1)

                # 3. Charnel Implosion & Drifting Soot / Ash Motes (Beat 3: 0.64 -> 1.00)
                if u >= 0.64:
                    iu = (u - 0.64) / 0.36
                    inv_fade = max(0.0, 1.0 - iu)
                    # Crisp eclipse implosion ring (dark violet outer, razor bone-ash inner)
                    ring_r = int(round(8 + iu * 44))
                    pygame.draw.circle(ov, (20, 10, 32, int(205 * inv_fade)), (cx, ty_c), max(4, int(24 * inv_fade)))
                    pygame.draw.circle(ov, (*c1, int(210 * inv_fade)), (cx, ty_c), ring_r, 3)
                    pygame.draw.circle(ov, (*c2, int(195 * inv_fade)), (cx, ty_c), max(4, int(ring_r * 0.74)), 1)
                    # Drifting soot, bone-ash & faint corpse-verdigris cinders rising out of the eclipse
                    ash_pal = ((20, 14, 28), (188, 180, 202), (132, 92, 176), (118, 142, 118))
                    for mi in range(16):
                        ma = mi * (math.tau / 16.0) + (mi % 3) * 0.21
                        md = (6.0 + (mi % 4) * 5.0) + iu * (24.0 + (mi % 3) * 11.0)
                        mx = cx + int(round(math.cos(ma) * md))
                        my = ty_c + int(round(math.sin(ma) * md * 0.78 - iu * (14.0 + (mi % 3) * 5.0)))
                        mcol = ash_pal[mi % len(ash_pal)]
                        mrad = 3 if (mi % 4 == 0) else (2 if mi % 2 == 0 else 1)
                        pygame.draw.circle(ov, (*mcol, int(215 * inv_fade)), (mx, my), mrad)
            elif family == "bone_shards":
                for k in range(9):
                    a = k * (math.tau / 9.0) + 0.2
                    d1 = 6 + u * 12
                    d2 = 16 + u * 34
                    pygame.draw.line(
                        ov,
                        (*c1, int(235 * fade)),
                        (cx + int(math.cos(a) * d1), cy + int(math.sin(a) * d1)),
                        (cx + int(math.cos(a) * d2), cy + int(math.sin(a) * d2)),
                        3,
                    )
                pygame.draw.circle(ov, (*c2, int(145 * fade)), (cx, cy), int(12 + u * 24), 2)
            else:  # petrify creeping stone shards
                for k in range(6):
                    a = k * (math.tau / 6.0)
                    r = int(10 + u * 20)
                    pts = [
                        (cx + int(math.cos(a) * r), cy + int(math.sin(a) * r)),
                        (cx + int(math.cos(a + 0.5) * (r + 12)), cy + int(math.sin(a + 0.5) * (r + 12))),
                        (cx + int(math.cos(a + 1.0) * r), cy + int(math.sin(a + 1.0) * r)),
                    ]
                    pygame.draw.polygon(ov, (*c1, int(215 * fade)), pts)
                    pygame.draw.polygon(ov, (*c2, int(230 * fade)), pts, 1)
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))

        elif family in ("web", "hold", "sleep", "charm"):
            if family == "web":
                r = int(10 + u * 30)
                for k in range(8):
                    a = k * (math.tau / 8.0)
                    pygame.draw.line(ov, (*c1, int(220 * fade)), (cx, cy), (cx + int(math.cos(a) * r), cy + int(math.sin(a) * r)), 2)
                for rr in (int(r * 0.45), int(r * 0.85)):
                    if rr > 3:
                        pygame.draw.circle(ov, (*c2, int(200 * fade)), (cx, cy), rr, 1)
            elif family == "hold":
                r = int(34 - u * 10)
                pygame.draw.circle(ov, (*c1, int(235 * fade)), (cx, cy), r, 3)
                pygame.draw.circle(ov, (*c2, int(210 * fade)), (cx, cy), max(6, r - 8), 2)
                for k in range(4):
                    a = k * (math.pi / 2.0) + u * 1.4
                    pygame.draw.line(
                        ov, (*c1, int(230 * fade)),
                        (cx + int(math.cos(a) * (r - 6)), cy + int(math.sin(a) * (r - 6))),
                        (cx + int(math.cos(a) * (r + 8)), cy + int(math.sin(a) * (r + 8))),
                        3,
                    )
            elif family == "sleep":
                for k in range(7):
                    px = cx + int(math.sin(u * 5.0 + k * 1.3) * 24)
                    py = cy + 16 - int(((u + k * 0.14) % 1.0) * 52)
                    pygame.draw.circle(ov, (*c1, int(215 * fade)), (px, py), 5)
                    pygame.draw.circle(ov, (*c2, int(235 * fade)), (px, py), 2)
            else:  # charm
                for k in range(3):
                    ru = (u + k * 0.25) % 1.0
                    pygame.draw.circle(ov, (*(c1 if k % 2 == 0 else c2), int(215 * (1.0 - ru))), (cx, cy), int(8 + ru * 34), 2)
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))

        elif family in ("holy_wave", "fear_wave", "spoken_word"):
            # Expanding shockwave ring from hero or across target
            origin = p0 if family == "holy_wave" else p1
            max_r = 74 if family == "spoken_word" else 56
            r = int(12 + u * max_r)
            pygame.draw.circle(ov, (*c1, int(235 * (1.0 - u))), (cx, cy), r, 4 if family == "spoken_word" else 3)
            pygame.draw.circle(ov, (*c2, int(210 * (1.0 - u))), (cx, cy), max(4, int(r * 0.65)), 2)
            if family == "spoken_word":
                pygame.draw.rect(ov, (*c1, int(170 * fade)), (cx - 12, 0, 24, 160))
                pygame.draw.rect(ov, (255, 255, 245, int(210 * fade)), (cx - 4, 0, 8, 160))
            surface.blit(ov, (origin[0] - cx, origin[1] - cy))

        else:
            # Self-buff & healing families: heal_motes, heal_motes_big, purify, ward_ring, power_aura
            cnt = 11 if family == "heal_motes_big" else 7
            if family == "ward_ring":
                r = int(26 + math.sin(u * math.pi) * 6)
                pygame.draw.circle(ov, (*c1, int(225 * fade)), (cx, cy + 4), r, 3)
                for k in range(6):
                    a = k * (math.tau / 6.0) + u * 2.4
                    pygame.draw.circle(ov, (*c2, int(240 * fade)), (cx + int(math.cos(a) * r), cy + 4 + int(math.sin(a) * r)), 3)
            elif family == "purify":
                ry = cy + 28 - int(u * 56)
                pygame.draw.ellipse(ov, (*c1, int(225 * fade)), (cx - 28, ry - 8, 56, 16), 3)
                pygame.draw.ellipse(ov, (*c2, int(240 * fade)), (cx - 22, ry - 5, 44, 10), 2)
            else:
                # Rising emerald healing motes or surging crimson-amber power flames
                for k in range(cnt):
                    a = k * (math.tau / cnt) + u * 2.2
                    rad = 18 + (k % 3) * 6
                    px = cx + int(math.cos(a) * rad)
                    py = cy + 24 - int(((u + k * 0.13) % 1.0) * 58)
                    pygame.draw.circle(ov, (*c1, int(220 * fade)), (px, py), 5 if family == "power_aura" else 4)
                    pygame.draw.circle(ov, (*c2, int(245 * fade)), (px, py), 2)
                pygame.draw.circle(ov, (*c1, int(145 * fade)), (cx, cy), int(18 + u * 18), 2)
            surface.blit(ov, (p1[0] - cx, p1[1] - cy))

    def _draw_phantasm_vfx(
        self,
        surface: pygame.Surface,
        b: CombatAnimBeat,
        p0: tuple[int, int],
        p1: tuple[int, int],
        *,
        c1: tuple[int, int, int],
        c2: tuple[int, int, int],
        ts: int = 56,
    ) -> None:
        """Render the terrifying 3-beat Phantasm nightmare sequence:
        Beat 1 (0.00-0.38): Quantum-tunneling neural filaments, torchlight-draining eclipse, reality-fracture cracks,
                            and the hooded spectral apparition rising behind the enemy.
        Beat 2 (0.38-0.78): Hard horror snap-cut to the jaw-unhinged screaming lunge with chromatic ghost-split echoes,
                            psychic scream shockwaves, eye-flame flares, and cold viewport dread vignette.
        Beat 3 (0.72-1.00): Mind-shatter singularity implosion & dissolving abyssal smoke/bone-cyan sanity shards.
        """
        u = max(0.0, min(1.0, b.progress))
        resisted = b.outcome == "miss"
        scale_t = max(0.75, float(ts) / 56.0)

        # Anchor directly on the monster's upper torso / head if available so tall bosses & small foes both frame well
        mbox = getattr(self, "_active_monster_sprite_box", None)
        if mbox is not None:
            mx, my, mw, mh, _ = mbox
            ax = mx + mw // 2
            ay = my + int(mh * 0.34)
        else:
            ax, ay = p1[0], p1[1] - int(14 * scale_t)

        # 1. Cold Viewport Dread Vignette + Subliminal Shriek Horror Strobe
        vp: pygame.Rect | None = getattr(self, "_active_viewport", None)
        if vp is not None and vp.width > 60 and vp.height > 60 and 0.04 <= u <= 0.94:
            if u < 0.22:
                v_env = (u - 0.04) / 0.18
            elif u < 0.74:
                v_env = 1.0
            else:
                v_env = max(0.0, 1.0 - (u - 0.74) / 0.20)
            if resisted:
                v_env *= 0.48

            vig = pygame.Surface((vp.width, vp.height), pygame.SRCALPHA)
            # Soft multi-band abyssal-indigo border shadow choking torchlight at the viewport perimeter
            band_w = max(24, int(min(vp.width, vp.height) * 0.16))
            for bi in range(4):
                frac = 1.0 - (bi / 4.0)
                thick = max(6, int(band_w * (0.28 + 0.18 * bi)))
                alpha = int(round((28.0 * frac * frac) * v_env))
                if alpha > 2:
                    pygame.draw.rect(
                        vig,
                        (10, 4, 22, alpha),
                        pygame.Rect(0, 0, vp.width, vp.height),
                        width=thick,
                    )
            # Two crisp subliminal horror strobe pulses right as the apparition snaps into its shriek
            if not resisted and (0.375 <= u <= 0.405 or 0.435 <= u <= 0.460):
                st_col = (145, 228, 255, 26) if u < 0.41 else (28, 8, 52, 42)
                vig.fill(st_col)
            surface.blit(vig, vp.topleft)

        # 2. Quantum-Tunneling Neural Filaments from Caster -> Enemy's Skull (Beat 1)
        if u < 0.46:
            f_env = math.sin(min(1.0, u / 0.46) * math.pi)
            reach = min(1.0, u / 0.22)
            dx_t = ax - p0[0]
            dy_t = ay - p0[1]
            dist_t = max(1.0, math.hypot(dx_t, dy_t))
            px_perp, py_perp = -dy_t / dist_t, dx_t / dist_t
            segs = 10
            for fi in range(3):
                pts: list[tuple[int, int]] = []
                phase = fi * 2.15 + u * 28.0
                spread = (fi - 1) * 14.0 * scale_t
                for si in range(segs + 1):
                    t = (si / float(segs)) * reach
                    envelope = math.sin(t * math.pi)
                    wiggle = math.sin(si * 1.65 + phase) * (9.5 * scale_t) * envelope + spread * envelope
                    pts.append(
                        (
                            int(round(p0[0] + dx_t * t + px_perp * wiggle)),
                            int(round(p0[1] + dy_t * t + py_perp * wiggle)),
                        )
                    )
                if len(pts) >= 2:
                    col_f = c2 if fi == 1 else c1
                    # Outer bruised-violet filament + razor ice-cyan neural core
                    pygame.draw.lines(surface, (42, 16, 78), False, pts, 4 if fi == 1 else 3)
                    pygame.draw.lines(surface, col_f, False, pts, 2 if fi == 1 else 1)
                    if f_env > 0.35 and fi == 1:
                        pygame.draw.lines(surface, (225, 248, 255), False, pts[-4:], 1)

        # Generous local canvas centered on the enemy's upper torso/head
        dim = int(round(320 * scale_t))
        ov = pygame.Surface((dim, dim), pygame.SRCALPHA)
        cx, cy = dim // 2, dim // 2

        # 3. Torchlight-Draining Abyssal Eclipse & Curling Shadow Shroud Tendrils
        if u < 0.94:
            if u < 0.24:
                e_env = math.sin((u / 0.24) * (math.pi * 0.5))
                e_rad = 0.42 + 0.58 * e_env
            elif u < 0.74:
                e_env = 1.0
                e_rad = 1.0 + (0.14 if u >= 0.38 else 0.0) + 0.04 * math.sin(u * 38.0)
            else:
                cu = (u - 0.74) / 0.20
                e_env = max(0.0, 1.0 - cu * cu)
                e_rad = max(0.16, 1.12 - cu * 0.96)
            if resisted:
                e_env *= 0.62

            # Multi-lobe obsidian shadow void swallowing torchlight behind the monster & apparition
            lobes = (
                (0, -10, 62, 175),
                (-28, -18, 42, 132),
                (28, -16, 42, 132),
                (-22, 16, 38, 120),
                (22, 18, 38, 118),
                (0, -34, 44, 128),
            )
            for lx, ly, lr, la in lobes:
                sx = cx + int(round(lx * scale_t * e_rad))
                sy = cy + int(round(ly * scale_t * e_rad))
                sr = max(6, int(round(lr * scale_t * e_rad)))
                pygame.draw.circle(ov, (6, 3, 14, int(la * e_env)), (sx, sy), sr)

            # Soft feathered dark-violet & corpse-cyan inner aura behind the wraith (zero hard wireframe circles!)
            aura_cy = cy - int(14 * scale_t)
            for ar_m, acol, aa in (
                (68.0, (78, 26, 148), 36),
                (48.0, (116, 48, 198), 44),
                (30.0, c2, 34),
            ):
                ar = max(6, int(round(ar_m * scale_t * e_rad)))
                pygame.draw.circle(ov, (*acol, int(aa * e_env)), (cx, aura_cy), ar)

            # 8 organic smoky obsidian shroud tendrils curling around the victim's shoulders/head
            if 0.08 <= u <= 0.84:
                t_env = math.sin(((u - 0.08) / 0.76) * math.pi) * (0.6 if resisted else 1.0)
                for ti in range(8):
                    ba = ti * (math.tau / 8.0) + 0.25 + (0.35 if u >= 0.38 else 0.0)
                    tpts: list[tuple[int, int]] = []
                    r_max = (66.0 + (ti % 3) * 12.0) * scale_t * e_rad
                    for si in range(6):
                        frac = si / 5.0
                        rad = (16.0 * scale_t) + frac * r_max
                        curl = ba + frac * (0.48 if ti % 2 == 0 else -0.48) + math.sin(frac * 5.0 + u * 14.0 + ti) * 0.18
                        tx = cx + int(round(math.cos(curl) * rad))
                        ty = cy - int(round(10 * scale_t)) + int(round(math.sin(curl) * rad * 0.78))
                        tpts.append((tx, ty))
                    pygame.draw.lines(ov, (8, 4, 16, int(180 * t_env)), False, tpts, 4)
                    pygame.draw.lines(ov, (*c1, int(92 * t_env)), False, tpts, 1)

        # 4. Shattered Reality Cracks & Expanding Psychic Scream Ripples (BEHIND the apparition!)
        if 0.06 <= u <= 0.84:
            if u < 0.38:
                cr_grow = min(1.0, (u - 0.06) / 0.24)
                cr_alpha = cr_grow * 0.72
            elif u < 0.68:
                cr_grow = 1.0 + 0.18 * math.sin(((u - 0.38) / 0.30) * math.pi)
                cr_alpha = 0.88
            else:
                cr_grow = 1.0
                cr_alpha = max(0.0, 0.88 * (1.0 - (u - 0.68) / 0.16))
            if resisted:
                cr_alpha *= 0.60

            crack_angles = (-2.75, -2.02, -1.24, -0.42, 0.36, 1.18, 2.32)
            for ci, ca in enumerate(crack_angles):
                c_len = (58.0 + (ci % 3) * 18.0) * scale_t * cr_grow
                cpts: list[tuple[int, int]] = [(cx, cy - int(12 * scale_t))]
                for si in range(1, 5):
                    frac = si / 4.0
                    bend = math.sin(ci * 3.7 + si * 2.9) * 0.22
                    r_cur = c_len * frac
                    cpts.append(
                        (
                            cx + int(round(math.cos(ca + bend) * r_cur)),
                            cy - int(round(12 * scale_t)) + int(round(math.sin(ca + bend) * r_cur * 0.84)),
                        )
                    )
                pygame.draw.lines(ov, (10, 4, 20, int(195 * cr_alpha)), False, cpts, 3)
                col_cr = c2 if (u >= 0.38 and ci % 2 == 0) else c1
                pygame.draw.lines(ov, (*col_cr, int(155 * cr_alpha)), False, cpts, 1)

        # Subtle expanding ghostly scream shockwaves radiating OUTWARD FROM BEHIND the shrieking wraith
        if 0.38 <= u <= 0.82:
            su = (u - 0.38) / 0.44
            w_mult = 0.45 if resisted else 1.0
            for ri in range(3):
                ru = su * 1.42 - ri * 0.20
                if 0.0 < ru < 1.0:
                    rx = int(round((34.0 + ru * 92.0) * scale_t))
                    ry = int(round((28.0 + ru * 76.0) * scale_t))
                    ra = int(round(115 * (1.0 - ru) * (1.0 - ru) * w_mult))
                    rcol = c2 if ri == 0 else c1
                    if ra > 5:
                        pygame.draw.ellipse(
                            ov,
                            (*rcol, ra),
                            (cx - rx, cy - int(16 * scale_t) - ry, rx * 2, ry * 2),
                            2,
                        )
            # Erratic pale-bone & spectral-cyan psychic agony bolts arcing outward behind the wraith's claws
            j_tick = int(u * 28.0)
            s_env = math.sin(su * math.pi) * w_mult
            for bi in range(6):
                ba = bi * (math.tau / 6.0) + j_tick * 0.71
                r1 = 22.0 * scale_t
                r2 = (44.0 + ((bi + j_tick) % 3) * 10.0) * scale_t
                r3 = (70.0 + ((bi * 2 + j_tick) % 4) * 9.0) * scale_t
                pa = (cx + int(math.cos(ba) * r1), cy - int(16 * scale_t) + int(math.sin(ba) * r1 * 0.75))
                pb = (cx + int(math.cos(ba + 0.24) * r2), cy - int(16 * scale_t) + int(math.sin(ba + 0.24) * r2 * 0.75))
                pc = (cx + int(math.cos(ba - 0.16) * r3), cy - int(16 * scale_t) + int(math.sin(ba - 0.16) * r3 * 0.75))
                bcol = (218, 244, 255) if bi % 2 == 0 else c1
                pygame.draw.lines(ov, (*bcol, int(175 * s_env)), False, [pa, pb, pc], 1)

        # 5. Bespoke Hand-Painted Nightmare Apparition (Unobstructed Centerpiece: Looming Dread -> Unhinged Shriek!)
        assets = getattr(self, "_active_assets", None)
        loom_s: pygame.Surface | None = None
        shriek_s: pygame.Surface | None = None
        if assets is not None and hasattr(assets, "get_phantasm_vfx_frames"):
            loom_s, shriek_s = assets.get_phantasm_vfx_frames()

        show_end = 0.60 if resisted else 0.90
        if 0.10 <= u <= show_end:
            is_shriek = u >= 0.38
            active_spr = (shriek_s if is_shriek else loom_s) or loom_s or shriek_s

            if not is_shriek:
                # Phase 2a: Rising spectral menace emerging out of the shadow rift behind the enemy
                lu = (u - 0.10) / 0.28
                ease = 1.0 - (1.0 - lu) * (1.0 - lu)
                spr_scale = (0.48 + 0.36 * ease) * scale_t
                spr_alpha = int(round(238 * min(1.0, lu * 1.45) * (0.68 if resisted else 1.0)))
                lift_y = int(round((-8.0 - 18.0 * ease) * scale_t))
                split_px = int(round((14.0 * (1.0 - ease) + 3.0) * scale_t))
                jitter_x = int(round(math.sin(u * 54.0) * 1.5))
                jitter_y = 0
            else:
                # Phase 2b: HARD HORROR SNAP-CUT! Jaw unhinged, claws lunging straight out at the victim!
                su = (u - 0.38) / max(0.01, show_end - 0.38)
                # Explosive overshoot lunge in first 18% of shriek, then taut trembling dread before dissolving
                if su < 0.18:
                    lunge = math.sin((su / 0.18) * (math.pi * 0.5))
                    spr_scale = (0.88 + 0.36 * lunge) * scale_t
                elif su < 0.72:
                    spr_scale = (1.18 + 0.04 * math.sin(su * 42.0)) * scale_t
                else:
                    du = (su - 0.72) / 0.28
                    spr_scale = (1.18 + 0.14 * du) * scale_t
                fade_out = 1.0 if su < 0.68 else max(0.0, 1.0 - (su - 0.68) / 0.32)
                spr_alpha = int(round(252 * fade_out * (0.58 if resisted else 1.0)))
                lift_y = int(round((-24.0 + (6.0 if su < 0.24 else 2.0) - (14.0 * max(0.0, su - 0.68))) * scale_t))
                split_px = int(round((8.0 + 6.0 * abs(math.sin(u * 62.0))) * scale_t))
                jitter_x = int(round(math.sin(u * 135.0) * (4.0 if su < 0.55 else 2.0) * scale_t))
                jitter_y = int(round(math.cos(u * 112.0) * (2.4 if su < 0.55 else 1.2) * scale_t))

            if active_spr is not None and spr_alpha > 8:
                base_h = 138.0 * spr_scale
                sc_ratio = base_h / max(1.0, float(active_spr.get_height()))
                tw = max(12, int(round(active_spr.get_width() * sc_ratio)))
                th = max(12, int(round(active_spr.get_height() * sc_ratio)))
                if is_shriek and u > 0.74:
                    th = int(round(th * (1.0 + (u - 0.74) * 1.15)))
                scaled = pygame.transform.smoothscale(active_spr, (tw, th))

                # Chromatic horror ghost-echo splits (cold ice-cyan left, bruised ultraviolet right)
                echo_alpha = int(spr_alpha * (0.54 if is_shriek else 0.38))
                if echo_alpha > 10:
                    left_echo = scaled.copy()
                    left_echo.fill((120, 235, 255, echo_alpha), special_flags=pygame.BLEND_RGBA_MULT)
                    right_echo = scaled.copy()
                    right_echo.fill((185, 82, 255, echo_alpha), special_flags=pygame.BLEND_RGBA_MULT)
                    ov.blit(left_echo, (cx - tw // 2 - split_px + jitter_x, cy - th // 2 + lift_y + jitter_y))
                    ov.blit(right_echo, (cx - tw // 2 + split_px - jitter_x, cy - th // 2 + lift_y - jitter_y))

                # Primary haunting apparition drawn crisp & unobstructed on top
                main_spr = scaled.copy()
                if spr_alpha < 252:
                    main_spr.fill((255, 255, 255, spr_alpha), special_flags=pygame.BLEND_RGBA_MULT)
                ov.blit(main_spr, (cx - tw // 2 + jitter_x, cy - th // 2 + lift_y + jitter_y))
            else:
                r_fb = int(28 * scale_t)
                pygame.draw.circle(ov, (215, 208, 228, spr_alpha), (cx, cy - int(16 * scale_t)), r_fb)
                pygame.draw.circle(ov, (12, 8, 20, spr_alpha), (cx - 10, cy - int(18 * scale_t)), 6)
                pygame.draw.circle(ov, (12, 8, 20, spr_alpha), (cx + 10, cy - int(18 * scale_t)), 6)
                pygame.draw.circle(ov, (*c2, spr_alpha), (cx - 10, cy - int(18 * scale_t)), 3)
                pygame.draw.circle(ov, (*c2, spr_alpha), (cx + 10, cy - int(18 * scale_t)), 3)

        # 6. Beat 3 — Mind-Shatter Abyssal Dissolve & Drifting Sanity-Glass Shards (0.72 -> 1.00)
        shatter_start = 0.56 if resisted else 0.72
        if u >= shatter_start:
            iu = (u - shatter_start) / max(0.01, 1.0 - shatter_start)
            inv = max(0.0, 1.0 - iu)
            # Soft feathered collapsing abyssal smoke core (no hard circular outline)
            for cr_m, ccol, ca in (
                (38.0 * inv, (12, 5, 24), 135),
                (22.0 * inv, (94, 38, 158), 90),
                (10.0 * inv, c2, 85),
            ):
                if cr_m >= 3.0:
                    pygame.draw.circle(ov, (*ccol, int(ca * inv)), (cx, cy - int(14 * scale_t)), int(round(cr_m * scale_t)))
            # Flying razor-thin sanity-glass shards & rising abyssal smoke cinders
            shard_pal = (c2, c1, (226, 220, 238), (22, 12, 34))
            for mi in range(22):
                ma = mi * (math.tau / 22.0) + (mi % 3) * 0.19
                md = (14.0 + (mi % 4) * 9.0 + iu * (46.0 + (mi % 3) * 18.0)) * scale_t
                sx = cx + int(round(math.cos(ma) * md))
                sy = cy - int(round(14 * scale_t)) + int(round(math.sin(ma) * md * 0.78 - iu * (22.0 + (mi % 3) * 8.0) * scale_t))
                mcol = shard_pal[mi % len(shard_pal)]
                if mi % 2 == 0:
                    s_sz = (5.5 if mi % 6 == 0 else 3.5) * scale_t
                    tri = [
                        (sx + int(math.cos(ma) * s_sz * 1.5), sy + int(math.sin(ma) * s_sz * 1.5)),
                        (sx + int(math.cos(ma + 2.35) * s_sz), sy + int(math.sin(ma + 2.35) * s_sz)),
                        (sx + int(math.cos(ma - 2.35) * s_sz), sy + int(math.sin(ma - 2.35) * s_sz)),
                    ]
                    pygame.draw.polygon(ov, (*mcol, int(215 * inv)), tri)
                else:
                    pygame.draw.circle(ov, (*mcol, int(190 * inv)), (sx, sy), 3 if mi % 4 == 1 else 2)

        surface.blit(ov, (ax - cx, ay - cy))

