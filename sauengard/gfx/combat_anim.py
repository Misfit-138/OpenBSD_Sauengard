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
    style: str  # "slash", "heavy_slash", "chop", "jab"
    trail_rgb: tuple[int, int, int]
    glow_rgb: tuple[int, int, int]
    duration: float
    arc_radius: float


def weapon_anim_spec(weapon_id: str) -> WeaponAnimSpec:
    """Resolve melee swing style, enchantment blade trail color, and timing for any weapon ID."""
    wl = (weapon_id or "").lower()
    if not wl or "bare" in wl or "fist" in wl:
        return WeaponAnimSpec("jab", (245, 225, 190), (225, 180, 120), 0.28, 22.0)
    if "quantum" in wl and "axe" in wl:
        return WeaponAnimSpec("chop", (205, 155, 255), (145, 78, 255), 0.36, 40.0)
    if "quantum" in wl:
        return WeaponAnimSpec("heavy_slash", (175, 188, 255), (125, 95, 255), 0.36, 42.0)
    if "weird" in wl or "wyrd" in wl:
        return WeaponAnimSpec("heavy_slash", (222, 136, 255), (168, 52, 240), 0.36, 41.0)
    if "elvish" in wl and "axe" in wl:
        return WeaponAnimSpec("chop", (180, 252, 248), (88, 224, 218), 0.35, 39.0)
    if "elvish" in wl:
        return WeaponAnimSpec("heavy_slash", (182, 252, 250), (92, 228, 222), 0.35, 41.0)
    if "greataxe" in wl or "battleaxe" in wl or "axe" in wl:
        return WeaponAnimSpec("chop", (236, 224, 206), (208, 165, 115), 0.33, 37.0)
    if "greatsword" in wl:
        return WeaponAnimSpec("heavy_slash", (238, 242, 248), (195, 208, 226), 0.34, 40.0)
    if "broadsword" in wl:
        return WeaponAnimSpec("slash", (230, 236, 244), (185, 200, 220), 0.30, 35.0)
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
    "phantasm": ("phantasm", (195, 130, 255), (125, 225, 255), 0.50, False),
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
    "negative_energy_plague": ("plague", (120, 222, 98), (155, 68, 215), 0.58, False),
}


@dataclass
class CombatAnimBeat:
    """One sequenced animation beat (player/ally/monster attack, Quantum spell, shield block, or hit recoil)."""

    kind: str  # "player_melee", "player_spell", "player_block", "player_hit", "ally_melee", "ally_spell", "ally_hit", "monster_attack"
    effect_id: str
    outcome: str  # "damage", "crit", "miss", "spell", "heal", "status"
    src_tile: tuple[int, int]
    dst_tile: tuple[int, int]
    delay: float
    duration: float
    age: float = 0.0
    color: tuple[int, int, int] = (235, 235, 245)
    actor_id: str = ""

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
    {"mon_slash", "mon_chop", "mon_thrust", "mon_claw", "mon_bite", "mon_tail", "mon_slam"}
)


def _parse_monster_effect(eff: str) -> tuple[str, str]:
    """Split a monster `CombatFxEvent.effect_id` into `(defense_or_miss_kind, monster_anim_family)`."""
    raw = (eff or "").strip()
    if ":" in raw:
        head, tail = raw.split(":", 1)
        return head, (tail if tail in _MONSTER_PHYSICAL_FAMILIES else "mon_slash")
    if raw in ("shield_block", "parry", "armor_absorb", "melee_miss"):
        return raw, "mon_slash"
    if raw in _MONSTER_PHYSICAL_FAMILIES:
        return "", raw
    if raw in ("quantum_hit", "mon_quantum"):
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
        ally_delay = 0.0
        ally_hit_delay = 0.0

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
                    self._lock_timer = max(self._lock_timer, min(0.48, dur * 0.85))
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

            elif src == "monster" and ev.target == "player" and not saw_monster_action:
                def_kind, mon_anim = _parse_monster_effect(eff)
                beat_delay = max(0.0, max(player_beat_dur, ally_delay) + 0.06) if (saw_player_action or ally_delay > 0.0) else 0.0
                mon_dur = 0.40 if mon_anim in ("mon_slam", "mon_tail") else 0.35

                # Always animate the monster's windup, lunge, and bespoke physical attack VFX (even on blocks/misses!)
                if mon_anim in _MONSTER_PHYSICAL_FAMILIES:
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
                    if not saw_player_action:
                        self._lock_timer = max(self._lock_timer, min(0.40, mon_dur * 0.85))

                impact_delay = beat_delay + (0.11 if mon_anim in _MONSTER_PHYSICAL_FAMILIES else 0.0)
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
                elif def_kind == "melee_miss":
                    saw_monster_action = True

            elif src == "monster" and ev.target.startswith("ally:") and ev.kind in ("damage", "crit"):
                ally_id = ev.target.split(":", 1)[1]
                a_dst = (ally_tiles or {}).get(ally_id, player_tile)
                _, mon_anim = _parse_monster_effect(eff)
                base_delay = max(0.0, max(player_beat_dur, ally_delay) + 0.06) if (saw_player_action or ally_delay > 0.0) else 0.0
                hit_delay = base_delay + ally_hit_delay
                if mon_anim in _MONSTER_PHYSICAL_FAMILIES:
                    self.beats.append(
                        CombatAnimBeat(
                            kind="monster_attack",
                            effect_id=mon_anim,
                            outcome=ev.kind,
                            src_tile=monster_tile,
                            dst_tile=a_dst,
                            delay=hit_delay,
                            duration=0.34,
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
                        delay=hit_delay + (0.10 if mon_anim in _MONSTER_PHYSICAL_FAMILIES else 0.0),
                        duration=0.28,
                        color=ev.color,
                        actor_id=ally_id,
                    )
                )
                ally_hit_delay += 0.14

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

        Prioritizes active monster offensive beats (windup -> lunge/bite/tail_whip/slam -> return),
        falling back to hit-impact recoil & flash when struck by the player or an ally.
        """
        for b in self.beats:
            if not b.active or b.kind != "monster_attack":
                continue
            p = b.progress
            dx = b.dst_tile[0] - b.src_tile[0]
            dy = b.dst_tile[1] - b.src_tile[1]
            mag = math.hypot(dx, dy) or 1.0
            ux, uy = dx / mag, dy / mag
            eff = b.effect_id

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

    def draw_world_vfx(
        self,
        surface: pygame.Surface,
        tile_to_screen: Callable[[float, float], tuple[int, int]],
        ts: int,
    ) -> None:
        """Render active weapon slash arcs, monster physical attacks, shield sparks, and all 29 Quantum Spell VFX."""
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
            elif b.kind in ("player_spell", "ally_spell"):
                self._draw_spell_vfx(surface, b, p0, p1)
            elif b.kind == "player_block":
                self._draw_block_sparks(surface, b, p1)
            elif b.kind in ("player_hit", "ally_hit"):
                self._draw_hit_flash(surface, b, p1)

    # -----------------------------------------------------------------------
    # Wave-1 Monster Physical Attack VFX (Weapons, Claws, Bites, Tails, Slams)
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
        p = b.progress
        if p < 0.24 or p > 0.90:
            return
        u = (p - 0.24) / 0.66  # 0..1 across active monster strike
        eff = b.effect_id
        is_miss = (b.outcome == "miss")
        is_crit = (b.outcome == "crit")
        fade = math.sin(u * math.pi)
        ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])

        ov = pygame.Surface((156, 156), pygame.SRCALPHA)
        cx, cy = 78, 78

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
            # Razor-sharp piercing steel spear/dagger thrust line + puncture ring!
            alpha = int(round((125 if is_miss else (248 if is_crit else 225)) * fade))
            steel = (178, 184, 195) if is_miss else ((255, 224, 138) if is_crit else (238, 225, 210))
            edge = (130, 136, 148) if is_miss else (220, 58, 52)
            mid_x = int(round(p0[0] * 0.25 + p1[0] * 0.75))
            mid_y = int(round(p0[1] * 0.25 + p1[1] * 0.75))
            len_f = 14.0 + min(1.0, u * 1.45) * 34.0
            sx_t = cx - math.cos(ang) * 22.0
            sy_t = cy - math.sin(ang) * 22.0
            ex_t = sx_t + math.cos(ang) * len_f
            ey_t = sy_t + math.sin(ang) * len_f
            pygame.draw.line(ov, (*edge, max(0, int(alpha * 0.7))), (sx_t, sy_t), (ex_t, ey_t), 6 if is_crit else 5)
            pygame.draw.line(ov, (*steel, alpha), (sx_t, sy_t), (ex_t, ey_t), 2)
            if not is_miss and u >= 0.30:
                pu = (u - 0.30) / 0.70
                pygame.draw.circle(ov, (*steel, int(220 * (1.0 - pu))), (int(ex_t), int(ey_t)), int(6 + pu * 14), 2)
            surface.blit(ov, (mid_x - cx, mid_y - cy))
            return

        # Default monster melee weapon (`mon_slash` & `mon_chop`): dark-iron crimson crescent sweep!
        is_chop = (eff == "mon_chop")
        alpha = int(round((120 if is_miss else (248 if is_crit else 220)) * fade))
        trail_col = (176, 184, 196) if is_miss else ((255, 222, 132) if is_crit else (236, 206, 196))
        glow_col = (132, 140, 155) if is_miss else ((248, 86, 58) if is_crit else (196, 48, 52))
        mid_x = int(round(p0[0] * 0.35 + p1[0] * 0.65))
        mid_y = int(round(p0[1] * 0.35 + p1[1] * 0.65))
        rad = (38.0 if is_chop else 34.0) * (1.15 if is_crit else 1.0)
        sweep = 1.95 if is_chop else 1.60
        start_a = ang - sweep * 0.55
        cur_a = start_a + sweep * min(1.0, u * 1.25)
        tail_a = max(start_a, cur_a - sweep * 0.65)
        pts_outer = []
        pts_inner = []
        for i in range(13):
            t = i / 12.0
            a = tail_a + (cur_a - tail_a) * t
            rx = rad * (0.85 if is_chop else 1.05)
            ry = rad * (1.15 if is_chop else 0.85)
            thick = (3.5 + 8.0 * t) * (1.2 if is_crit else 1.0)
            pts_outer.append((cx + math.cos(a) * rx, cy + math.sin(a) * ry))
            pts_inner.append((cx + math.cos(a) * max(4.0, rx - thick), cy + math.sin(a) * max(4.0, ry - thick)))
        poly = pts_outer + list(reversed(pts_inner))
        if len(poly) >= 3:
            pygame.draw.polygon(ov, (*glow_col, max(0, int(alpha * 0.52))), poly)
            pygame.draw.lines(ov, (*trail_col, alpha), False, pts_outer, 3 if is_crit else 2)
        surface.blit(ov, (mid_x - cx, mid_y - cy))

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
        u = b.progress
        ov = pygame.Surface((96, 96), pygame.SRCALPHA)
        cx, cy = 48, 48
        # Keep the hit ring subtle when a bespoke monster claw/bite/tail/slam/weapon VFX is already active
        peak = 65 if b.effect_id in _MONSTER_PHYSICAL_FAMILIES else 135
        alpha = int(round(peak * math.sin(u * math.pi)))
        pygame.draw.circle(ov, (*b.color, alpha), (cx, cy), int(18 + u * 14), 2 if peak < 100 else 3)
        surface.blit(ov, (p_pos[0] - cx, p_pos[1] - cy))

    # -----------------------------------------------------------------------
    # All 29 Quantum Spell Visual Effects
    # -----------------------------------------------------------------------

    def _draw_spell_vfx(
        self,
        surface: pygame.Surface,
        b: CombatAnimBeat,
        p0: tuple[int, int],
        p1: tuple[int, int],
    ) -> None:
        spec = SPELL_VFX_SPECS.get(b.effect_id, ("bolt", (165, 130, 255), (120, 235, 255), 0.45, False))
        family, c1, c2, _, _ = spec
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

        elif family in ("vortex", "gravity", "banish"):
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
                for k in range(7):
                    a = k * (math.tau / 7.0) + u * 1.8
                    dist = 8 + u * 24
                    px = cx + int(math.cos(a) * dist)
                    py = cy + int(math.sin(a) * dist) - int(u * 12)
                    pygame.draw.circle(ov, (*(c1 if k % 2 == 0 else c2), int(165 * fade)), (px, py), int(12 + u * 8))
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

        elif family in ("web", "hold", "sleep", "charm", "phantasm"):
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
            elif family == "charm":
                for k in range(3):
                    ru = (u + k * 0.25) % 1.0
                    pygame.draw.circle(ov, (*(c1 if k % 2 == 0 else c2), int(215 * (1.0 - ru))), (cx, cy), int(8 + ru * 34), 2)
            else:  # phantasm twin spectral slashes
                for sgn in (-1, 1):
                    px = cx + int(sgn * (26 - u * 52))
                    py = cy + int(math.sin(u * math.pi) * sgn * 14)
                    pygame.draw.ellipse(ov, (*c1, int(190 * fade)), (px - 14, py - 24, 28, 48))
                    pygame.draw.ellipse(ov, (*c2, int(215 * fade)), (px - 6, py - 14, 12, 28))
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
