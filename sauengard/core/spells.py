"""Quantum Wyrdness magic system (all 29 player spells + 4 Vozzbozz spells).

Every single formula, QE cost, saving throw, immunity, `evil_bonus` resistance,
`acumen` / 2x-crit vulnerability, instant-kill vs turning/banishing no-loot rule,
and utility effect from the original Sauengard is preserved verbatim—with zero
terminal I/O and clean extensibility via `SPELL_HANDLERS`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

from sauengard.core.data_loader import GameData
from sauengard.core.dice import DiceRoller, ability_modifier
from sauengard.core.events import AudioEvent, CombatFxEvent, LogEvent
from sauengard.core.models import Ally, MonsterInstance, PlayerState


# Dedicated grimdark SFX for every single Quantum Wyrdness spell (extensible via data/rules.json)
SPELL_SFX: dict[str, str] = {
    "quantum_missile": "spell_missile",
    "quantum_sleep": "spell_mind",
    "quantum_medicine": "spell_heal",
    "protection_from_evil": "spell_buff",
    "turn_undead": "spell_death",
    "quantum_web": "spell_bind",
    "quantum_purify": "spell_heal",
    "quantum_strength": "spell_buff",
    "quantum_blaze": "spell_fire",
    "quantum_charm": "spell_mind",
    "quantum_lightning": "spell_lightning",
    "hold_monster": "spell_bind",
    "phantasm": "spell_mind",
    "immolation": "spell_fire",
    "vortex": "spell_void",
    "quantum_medicine_enhanced": "spell_heal",
    "firewall": "spell_fire",
    "quantum_petrifaction": "spell_stone",
    "fear": "spell_mind",
    "finger_of_death": "spell_death",
    "banish": "spell_void",
    "quantum_disentangle": "spell_void",
    "ice_storm": "spell_ice",
    "fire_storm": "spell_fire",
    "gravity_well": "spell_void",
    "quantum_spoken_word": "spell_death",
    "moon_crusher": "spell_void",
    "skeletal_remains": "spell_death",
    "negative_energy_plague": "spell_death",
}


@dataclass
class SpellResult:
    """Structured outcome returned by casting any Quantum Wyrdness spell."""

    consumed_turn: bool = True
    damage: int = 0
    # True when spell removed the foe without gold/loot (Turn, Fear, Banish, Petrifaction, Gravity Well, Disentangle kill)
    banished_or_erased: bool = False
    # True when a cast consumed a turn/QU yet completely failed (plays `spell_fail` SFX instead of normal spell SFX)
    failed: bool = False
    # Failure category: "" | "fizzle" | "immune" | "unaffected" | "resisted"
    failure_kind: str = ""
    events: list[LogEvent | AudioEvent | CombatFxEvent] = field(default_factory=list)


SpellHandler = Callable[[PlayerState, MonsterInstance | None, dict, DiceRoller], SpellResult]
SPELL_HANDLERS: dict[str, SpellHandler] = {}


def register_spell(spell_id: str) -> Callable[[SpellHandler], SpellHandler]:
    """Decorator registering a spell implementation by its data/spells.json ID."""
    def _wrap(fn: SpellHandler) -> SpellHandler:
        SPELL_HANDLERS[spell_id] = fn
        return fn
    return _wrap


def can_cast_spell(
    player: PlayerState,
    spell_meta: dict,
    in_combat: bool,
) -> tuple[bool, str]:
    """Check whether the player can currently cast this spell."""
    tier = int(spell_meta["tier"])
    cost = int(spell_meta["qe_cost"])
    if player.quantum_level < tier:
        return False, f"Requires Quantum Knowledge Level {tier}."
    if player.quantum_units < cost:
        return False, f"Requires {cost} Quantum Units (have {player.quantum_units})."
    if spell_meta.get("battle_only") and not in_combat:
        return False, "Battle Effect only."
    return True, ""


def cast_player_spell(
    data: GameData,
    player: PlayerState,
    monster: MonsterInstance | None,
    spell_id: str,
    rng: DiceRoller,
) -> SpellResult:
    """Validate and cast a player Quantum Wyrdness spell by ID."""
    meta = data.spells_by_id.get(spell_id)
    if meta is None:
        return SpellResult(consumed_turn=False, events=[LogEvent(f"Unknown Quantum Effect: {spell_id}", "warning")])

    ok, reason = can_cast_spell(player, meta, in_combat=(monster is not None))
    if not ok:
        return SpellResult(consumed_turn=False, events=[LogEvent(reason, "warning")])

    handler = SPELL_HANDLERS.get(spell_id)
    if handler is None:
        return SpellResult(consumed_turn=False, events=[LogEvent(f"No handler for {spell_id}.", "warning")])

    result = handler(player, monster, meta, rng)
    if result.consumed_turn:
        sfx_id = "spell_fail" if result.failed else SPELL_SFX.get(spell_id, "spell_missile")
        result.events.insert(0, AudioEvent("sfx", sfx_id, loop=False))
        has_fx = False
        for ev in result.events:
            if isinstance(ev, CombatFxEvent):
                if not ev.source:
                    ev.source = "player"
                if not ev.effect_id:
                    ev.effect_id = spell_id
                has_fx = True
        if not has_fx:
            tgt = "monster" if monster is not None else "player"
            if result.failed:
                fail_label = (
                    "FIZZLE" if result.failure_kind == "fizzle"
                    else "IMMUNE" if result.failure_kind == "immune"
                    else "UNAFFECTED" if result.failure_kind == "unaffected"
                    else "RESISTED"
                )
                result.events.append(
                    CombatFxEvent("miss", tgt, 0, (170, 162, 185), fail_label, source="player", effect_id=spell_id)
                )
            else:
                result.events.append(
                    CombatFxEvent("spell", tgt, 0, _vfx_color(meta), "", source="player", effect_id=spell_id)
                )
    return result


# ---------------------------------------------------------------------------
# Shared Helpers (exact original immunities / resistances / vulnerabilities)
# ---------------------------------------------------------------------------

def _is_immune(monster: MonsterInstance, tag: str) -> bool:
    return tag in monster.immunities or "All" in monster.immunities


def _resistance_bonus(monster: MonsterInstance, tag: str) -> int:
    return monster.evil_bonus if (tag in monster.resistances or "All" in monster.resistances) else 0


def _is_vulnerable(monster: MonsterInstance, tag: str) -> bool:
    return tag in monster.vulnerabilities


def _level_advantage(player: PlayerState, monster: MonsterInstance) -> int:
    return max(0, player.level - monster.level)


def _monster_stat_mod(monster: MonsterInstance, stat: str) -> int:
    """Return the monster's ability modifier for the given 3-letter save stat code."""
    if stat == "STR":
        return monster.strength_modifier
    if stat == "DEX":
        return monster.dexterity_modifier
    if stat == "CON":
        return monster.constitution_modifier
    if stat == "INT":
        return monster.intelligence_modifier
    if stat == "WIS":
        return monster.wisdom_modifier
    if stat == "CHA":
        return monster.charisma_modifier
    return 0


def _vfx_color(meta: dict) -> tuple[int, int, int]:
    """Extract the RGB tuple used for floating combat text and spell flash effects."""
    c = meta.get("vfx_color", [140, 210, 255])
    return (int(c[0]), int(c[1]), int(c[2]))


# ---------------------------------------------------------------------------
# 1. Utility / Healing / Buff Spells (Anytime)
# ---------------------------------------------------------------------------

@register_spell("quantum_medicine")
def _spell_quantum_medicine(player: PlayerState, monster: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Restore 75% of the player's maximum Hit Points (halved while necrotic; refunds turn if already full)."""
    if player.hit_points >= player.maximum_hit_points:
        return SpellResult(consumed_turn=False, events=[LogEvent("Your Hit Points are already at maximum.", "info")])
    player.quantum_units -= int(meta["qe_cost"])
    heal = math.ceil(player.maximum_hit_points * 0.75)
    necrotic_cut = player.necrotic
    if necrotic_cut:
        heal = max(1, math.ceil(heal * 0.5))
    before = player.hit_points
    player.hit_points = min(player.maximum_hit_points, player.hit_points + heal)
    gained = player.hit_points - before
    suffix = " (halved by necrotic rot!)" if necrotic_cut else "!"
    return SpellResult(
        events=[
            LogEvent(f"Quantum Medicine knits your flesh, restoring {gained} Hit Points{suffix}", "heal"),
            CombatFxEvent("heal", "player", gained, _vfx_color(meta), f"+{gained} HP"),
        ]
    )


@register_spell("protection_from_evil")
def _spell_protection_from_evil(player: PlayerState, monster: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Grant a temporary AC and Quantum-save protection ward scaling with Acumen (fails on nat 1)."""
    player.quantum_units -= int(meta["qe_cost"])
    roll = rng.d20()
    if roll == 1:
        return SpellResult(
            failed=True,
            failure_kind="fizzle",
            events=[LogEvent("Your focus wavers (rolled 1)—Protection from Evil fails!", "warning")],
        )
    ac_ward = 3 if player.quantum_level >= 4 else 2
    player.protection_effect = True
    player.protection_effect_uses = -1
    player.protection_effect_value = max(int(player.protection_effect_value), 1 + player.acumen)
    player.protection_max_turns = 0
    player.protection_ac_bonus = max(int(player.protection_ac_bonus), ac_ward)
    player.protection_source = ""
    return SpellResult(
        events=[
            LogEvent(
                f"Wyrd protective probabilities shimmer around you (+{ac_ward} AC, +{player.protection_effect_value} Save Ward)!",
                "quantum",
            ),
            CombatFxEvent("spell", "player", player.protection_effect_value, _vfx_color(meta), f"+{ac_ward} AC WARD"),
        ]
    )


@register_spell("quantum_purify")
def _spell_quantum_purify(player: PlayerState, monster: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Cleanse active poison and necrotic rot FIRST, then restore 66%-75% of maximum HP at full strength if wounded."""
    if not (player.poisoned or player.necrotic):
        return SpellResult(consumed_turn=False, events=[LogEvent("You are neither poisoned nor necrotic.", "info")])
    player.quantum_units -= int(meta["qe_cost"])
    player.clear_afflictions()
    events: list[LogEvent | CombatFxEvent] = [
        LogEvent("Quantum Purify scours every trace of poison and necrotic rot from your body!", "heal")
    ]
    if player.hit_points < player.maximum_hit_points:
        pct = 0.75 if player.quantum_level >= 3 else 0.66
        before = player.hit_points
        player.hit_points = min(player.maximum_hit_points, player.hit_points + math.ceil(player.maximum_hit_points * pct))
        gained = player.hit_points - before
        events.append(LogEvent(f"Your purified body regains {gained} Hit Points.", "heal"))
        events.append(CombatFxEvent("heal", "player", gained, _vfx_color(meta), f"PURIFY +{gained}"))
    else:
        events.append(CombatFxEvent("spell", "player", 0, _vfx_color(meta), "PURIFIED"))
    return SpellResult(events=events)


@register_spell("quantum_strength")
def _spell_quantum_strength(player: PlayerState, monster: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Double melee damage for the encounter and top off the player's Hit Points (HP top-off halved while necrotic)."""
    player.quantum_units -= int(meta["qe_cost"])
    player.quantum_strength_effect = True
    player.quantum_strength_uses = -1
    events: list[LogEvent | CombatFxEvent] = [
        LogEvent("Quantum Strength surges through your limbs! Melee damage is DOUBLED!", "quantum"),
        CombatFxEvent("spell", "player", 0, _vfx_color(meta), "2x STR"),
    ]
    if player.hit_points < player.maximum_hit_points:
        missing = player.maximum_hit_points - player.hit_points
        if player.necrotic:
            gained = max(1, math.ceil(missing * 0.5))
            player.hit_points = min(player.maximum_hit_points, player.hit_points + gained)
            events.append(LogEvent(f"The surge of energy restores {gained} Hit Points (halved by necrotic rot!).", "heal"))
        else:
            player.hit_points = player.maximum_hit_points
            events.append(LogEvent("The surge of energy restores your Hit Points to maximum!", "heal"))
    return SpellResult(events=events)


@register_spell("quantum_medicine_enhanced")
def _spell_quantum_medicine_enhanced(player: PlayerState, monster: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Rally and fully heal all active allies while restoring 90% of the hero's maximum HP (hero heal halved while necrotic)."""
    events: list[LogEvent | CombatFxEvent] = []
    healed_any = False

    # Heal all wounded or retreating allies to full HP and rally them
    for ally in player.active_allies():
        if ally.hit_points < ally.maximum_hit_points or ally.retreating:
            ally.heal_full_and_rally()
            healed_any = True
            events.append(LogEvent(f"{ally.name} is restored to full health and returns to the fray!", "heal"))
            events.append(CombatFxEvent("heal", f"ally:{ally.id}", ally.maximum_hit_points, _vfx_color(meta), "FULL HP"))

    # Heal player 90% of max HP if wounded (halved while afflicted by necrotic rot)
    if player.hit_points < player.maximum_hit_points:
        heal = math.ceil(player.maximum_hit_points * 0.90)
        necrotic_cut = player.necrotic
        if necrotic_cut:
            heal = max(1, math.ceil(heal * 0.5))
        before = player.hit_points
        player.hit_points = min(player.maximum_hit_points, player.hit_points + heal)
        gained = player.hit_points - before
        healed_any = True
        suffix = " (halved by necrotic rot!)" if necrotic_cut else "!"
        events.append(LogEvent(f"Enhanced Quantum Medicine restores {gained} Hit Points{suffix}", "heal"))
        events.append(CombatFxEvent("heal", "player", gained, _vfx_color(meta), f"+{gained} HP"))

    if not healed_any:
        return SpellResult(consumed_turn=False, events=[LogEvent("You and all allies are already at full health.", "info")])

    player.quantum_units -= int(meta["qe_cost"])
    return SpellResult(events=events)


# ---------------------------------------------------------------------------
# 2. Turning / Fear / Banishing (ends fight with XP ONLY, no gold/loot)
# ---------------------------------------------------------------------------

def _resolve_banish_family(
    player: PlayerState,
    monster: MonsterInstance,
    meta: dict,
    rng: DiceRoller,
    *,
    save_stat: str,
    strict_gt: bool,
    success_text: str,
    fail_text: str,
) -> SpellResult:
    """Shared resolver for Turn Undead / Fear / Banish spells (awards XP only, forfeits gold and drops)."""
    player.quantum_units -= int(meta["qe_cost"])
    tag = meta["tag"]
    if meta.get("undead_only") and not monster.undead:
        return SpellResult(
            failed=True,
            failure_kind="unaffected",
            events=[LogEvent(f"The {monster.display_name} is not undead!", "warning")],
        )
    if meta.get("living_only") and monster.undead:
        return SpellResult(
            failed=True,
            failure_kind="unaffected",
            events=[LogEvent(f"The undead {monster.display_name} is unaffected by {meta['name']}!", "warning")],
        )
    if _is_immune(monster, tag):
        return SpellResult(
            failed=True,
            failure_kind="immune",
            events=[LogEvent(f"The {monster.display_name} is IMMUNE to {meta['name']}!", "warning")],
        )

    vuln = player.acumen if _is_vulnerable(monster, tag) else 0
    res = _resistance_bonus(monster, tag)
    lvl_adv = _level_advantage(player, monster)
    player_dc = player.base_dc + player.acumen + player.wisdom_modifier + vuln + lvl_adv
    m_roll = rng.d20()
    monster_total = m_roll + _monster_stat_mod(monster, save_stat) + res

    succeeded = (player_dc > monster_total) if strict_gt else (player_dc >= monster_total)
    events: list[LogEvent | CombatFxEvent] = [
        LogEvent(
            f"You invoke {meta['name']} (DC {player_dc}) vs {monster.display_name} {save_stat} save {monster_total} (d20={m_roll}).",
            "quantum",
        )
    ]
    if succeeded:
        monster.gold = 0
        events.append(LogEvent(success_text.format(name=monster.display_name), "quantum"))
        events.append(CombatFxEvent("spell", "monster", 0, _vfx_color(meta), meta["name"].upper()))
        return SpellResult(banished_or_erased=True, events=events)

    events.append(LogEvent(fail_text.format(name=monster.display_name), "combat"))
    events.append(CombatFxEvent("miss", "monster", 0, (170, 170, 180), "RESISTED"))
    return SpellResult(failed=True, failure_kind="resisted", events=events)


@register_spell("turn_undead")
def _spell_turn_undead(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _resolve_banish_family(
        p, m, meta, rng,
        save_stat="WIS",
        strict_gt=True,
        success_text="The {name} shrieks and flees into the dark! (XP gained, no gold or loot.)",
        fail_text="The {name} defies your Quantum repulsion!",
    )


@register_spell("fear")
def _spell_fear(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _resolve_banish_family(
        p, m, meta, rng,
        save_stat="WIS",
        strict_gt=False,
        success_text="Primal terror seizes the {name}; it flees into the abyss! (XP gained, no gold or loot.)",
        fail_text="The {name} steels its mind against your Fear!",
    )


@register_spell("banish")
def _spell_banish(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _resolve_banish_family(
        p, m, meta, rng,
        save_stat="CHA",
        strict_gt=False,
        success_text="A Quantum Tunnel tears open and banishes the {name} offworld! (XP gained, no gold or loot.)",
        fail_text="The {name} anchors itself to this reality!",
    )


# ---------------------------------------------------------------------------
# 3. Incapacitate + Finishing-Move Instant Kill (returns full monster HP -> normal loot!)
# ---------------------------------------------------------------------------

def _resolve_incapacitate_kill(
    player: PlayerState,
    monster: MonsterInstance,
    meta: dict,
    rng: DiceRoller,
    *,
    player_stat_mod: int,
    monster_save_stat: str,
    use_lvl_adv: bool,
    stage1_strict_gt: bool,
    stage2_strict_gt: bool,
    incap_text: str,
    finish_text: str,
) -> SpellResult:
    """Two-stage crowd-control execution: monster save vs spell DC, then weapon coup-de-grace vs AC."""
    player.quantum_units -= int(meta["qe_cost"])
    tag = meta["tag"]
    if meta.get("living_only") and monster.undead:
        return SpellResult(
            failed=True,
            failure_kind="unaffected",
            events=[LogEvent(f"The undead {monster.display_name} cannot be affected by {meta['name']}!", "warning")],
        )
    if _is_immune(monster, tag):
        return SpellResult(
            failed=True,
            failure_kind="immune",
            events=[LogEvent(f"The {monster.display_name} is IMMUNE to {meta['name']}!", "warning")],
        )

    vuln = player.acumen if _is_vulnerable(monster, tag) else 0
    res = _resistance_bonus(monster, tag)
    lvl_adv = _level_advantage(player, monster) if use_lvl_adv else 0
    player_dc = player.base_dc + player.acumen + player_stat_mod + vuln + lvl_adv

    save_roll = rng.d20()
    monster_total = save_roll + _monster_stat_mod(monster, monster_save_stat) + res
    stage1_ok = (player_dc > monster_total) if stage1_strict_gt else (player_dc >= monster_total)

    events: list[LogEvent | CombatFxEvent] = [
        LogEvent(
            f"You cast {meta['name']} (DC {player_dc}) vs {monster.display_name} {monster_save_stat} {monster_total} (d20={save_roll}).",
            "quantum",
        )
    ]
    if not stage1_ok:
        events.append(LogEvent(f"The {monster.display_name} shakes off {meta['name']}!", "combat"))
        events.append(CombatFxEvent("miss", "monster", 0, (170, 170, 180), "RESISTED"))
        return SpellResult(failed=True, failure_kind="resisted", events=events)

    events.append(LogEvent(incap_text.format(name=monster.display_name), "quantum"))
    is_web_spell = (meta.get("id") == "quantum_web" or meta.get("tag") == "Web")
    if is_web_spell:
        monster.webbed_turns = 2

    # Stage 2: Finishing strike against monster AC
    strike_roll = rng.d20()
    strike_total = strike_roll + player.wielded_weapon.to_hit_bonus + player.dexterity_modifier + player.poison_to_hit_penalty
    stage2_ok = (strike_total > monster.armor_class) if stage2_strict_gt else (strike_total >= monster.armor_class)
    if stage2_ok:
        dmg = max(1, monster.hit_points)
        events.append(
            LogEvent(
                finish_text.format(name=monster.display_name, weapon=player.wielded_weapon.name)
                + f" (Roll {strike_total} vs AC {monster.armor_class} -> {dmg} fatal damage!)",
                "damage",
            )
        )
        events.append(CombatFxEvent("crit", "monster", dmg, _vfx_color(meta), f"EXECUTION -{dmg}"))
        return SpellResult(damage=dmg, events=events)

    if is_web_spell:
        # Leave lingering spiderwebbing strands draped on the monster through its turn so the player sees it webbed!
        monster.webbed_turns = 1
    events.append(
        LogEvent(
            f"Your finishing strike glances off its {monster.armor_name} ({strike_total} vs AC {monster.armor_class})—it breaks free!",
            "combat",
        )
    )
    events.append(CombatFxEvent("miss", "monster", 0, (170, 170, 180), "GLANCED"))
    return SpellResult(events=events)


@register_spell("quantum_sleep")
def _spell_sleep(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Incapacitate living foes via INT vs WIS save, then attempt an instant execution strike."""
    assert m is not None
    return _resolve_incapacitate_kill(
        p, m, meta, rng,
        player_stat_mod=p.intelligence_modifier,
        monster_save_stat="WIS",
        use_lvl_adv=True,
        stage1_strict_gt=False,
        stage2_strict_gt=False,
        incap_text="The {name} slumps into an unnatural Quantum slumber!",
        finish_text="You drive your {weapon} cleanly through the helpless {name}!",
    )


@register_spell("quantum_web")
def _spell_web(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Entangle the foe via WIS vs DEX save (leaving visible webbing if the coup-de-grace glances)."""
    assert m is not None
    return _resolve_incapacitate_kill(
        p, m, meta, rng,
        player_stat_mod=p.wisdom_modifier,
        monster_save_stat="DEX",
        use_lvl_adv=False,
        stage1_strict_gt=False,
        stage2_strict_gt=True,
        incap_text="Thick Quantum webbing entangles the {name} completely!",
        finish_text="You finish the immobilized {name} with your {weapon}!",
    )


@register_spell("quantum_charm")
def _spell_charm(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Entrance living foes via CHA vs WIS save, followed by a finishing strike."""
    assert m is not None
    return _resolve_incapacitate_kill(
        p, m, meta, rng,
        player_stat_mod=p.charisma_modifier,
        monster_save_stat="WIS",
        use_lvl_adv=True,
        stage1_strict_gt=False,
        stage2_strict_gt=False,
        incap_text="The {name} gazes blankly, lulled by your Quantum Charm!",
        finish_text="You strike the entranced {name} down with your {weapon}!",
    )


@register_spell("hold_monster")
def _spell_hold_monster(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Freeze any vulnerable monster in place via WIS vs STR save, then attempt execution."""
    assert m is not None
    return _resolve_incapacitate_kill(
        p, m, meta, rng,
        player_stat_mod=p.wisdom_modifier,
        monster_save_stat="STR",
        use_lvl_adv=True,
        stage1_strict_gt=True,
        stage2_strict_gt=False,
        incap_text="Invisible Quantum chains lock the {name} completely frozen!",
        finish_text="You execute the paralyzed {name} with your {weapon}!",
    )


# ---------------------------------------------------------------------------
# 4. Guaranteed-CC Multi-Crit Loops (NO gold/loot on kill)
# ---------------------------------------------------------------------------

@register_spell("quantum_petrifaction")
def _spell_petrifaction(player: PlayerState, monster: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Turn the foe to stone and shatter it repeatedly until it passes a CON save, dies, or fails 3 saves."""
    assert monster is not None
    player.quantum_units -= int(meta["qe_cost"])
    if _is_immune(monster, "Petrifaction"):
        return SpellResult(
            failed=True,
            failure_kind="immune",
            events=[LogEvent(f"The {monster.display_name} is IMMUNE to Petrifaction!", "warning")],
        )

    vuln_dc = player.acumen if _is_vulnerable(monster, "Petrifaction") else 0
    dmg_mod = 3 if _is_vulnerable(monster, "Quantum Petrifaction") else 2
    res = _resistance_bonus(monster, "Petrifaction")
    player_dc = player.base_dc + player.acumen + player.wisdom_modifier + vuln_dc + _level_advantage(player, monster)

    events: list[LogEvent | CombatFxEvent] = [
        LogEvent(f"Stone creeps across the {monster.display_name}'s flesh—it is PETRIFIED!", "quantum")
    ]
    total_fails = 0
    total_dmg = 0
    while True:
        dmg = rng.roll(player.level * dmg_mod, player.hit_dice)
        monster.reduce_health(dmg)
        total_dmg += dmg
        events.append(LogEvent(f"You shatter its stone shell for {dmg} critical damage!", "damage"))
        events.append(CombatFxEvent("crit", "monster", dmg, _vfx_color(meta), f"PETRIFY -{dmg}"))
        if monster.is_dead:
            monster.gold = 0
            events.append(LogEvent(f"The {monster.display_name} crumbles into lifeless rubble! (XP only, no gold or loot.)", "quantum"))
            return SpellResult(banished_or_erased=True, events=events)

        total_fails += 1
        if total_fails >= 3:
            monster.gold = 0
            events.append(LogEvent(f"The {monster.display_name} turns permanently to solid stone! (XP only, no gold or loot.)", "quantum"))
            return SpellResult(banished_or_erased=True, events=events)

        save = rng.d20() + monster.constitution_modifier + res
        if save >= player_dc:
            events.append(LogEvent(f"The {monster.display_name} cracks free of the stone (CON {save} vs DC {player_dc})!", "combat"))
            return SpellResult(events=events)
        events.append(LogEvent(f"The {monster.display_name} remains frozen in stone (CON {save} vs DC {player_dc})!", "quantum"))


@register_spell("gravity_well")
def _spell_gravity_well(player: PlayerState, monster: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Crush the foe inside a repeating singularity loop until it passes a STR save or is erased (XP only)."""
    assert monster is not None
    player.quantum_units -= int(meta["qe_cost"])
    if _is_immune(monster, "Gravity Well"):
        return SpellResult(
            failed=True,
            failure_kind="immune",
            events=[LogEvent(f"The {monster.display_name} is IMMUNE to Gravity Well!", "warning")],
        )

    vuln = _is_vulnerable(monster, "Gravity Well")
    res = ("Gravity Well" in monster.resistances or "All" in monster.resistances)
    dmg_mod = 4 if vuln else (1 if res else 3)
    vuln_dc = player.acumen if vuln else 0
    player_dc = player.base_dc + player.acumen + player.wisdom_modifier + vuln_dc + _level_advantage(player, monster)

    events: list[LogEvent | CombatFxEvent] = [
        LogEvent(f"A crushing Quantum Gravity Singularity collapses around the {monster.display_name}!", "quantum")
    ]
    initial = rng.roll(10, 10)
    monster.reduce_health(initial)
    events.append(LogEvent(f"Initial singularity crush deals {initial} damage!", "damage"))
    events.append(CombatFxEvent("spell", "monster", initial, _vfx_color(meta), f"GRAVITY -{initial}"))
    if monster.is_dead:
        monster.gold = 0
        events.append(LogEvent(f"The {monster.display_name} is crushed out of existence! (XP only, no gold or loot.)", "quantum"))
        return SpellResult(banished_or_erased=True, events=events)

    while True:
        dmg = rng.roll(player.level * dmg_mod, player.hit_dice)
        monster.reduce_health(dmg)
        events.append(LogEvent(f"You strike into the gravity well for {dmg} crushing damage!", "damage"))
        events.append(CombatFxEvent("crit", "monster", dmg, _vfx_color(meta), f"CRUSH -{dmg}"))
        if monster.is_dead:
            monster.gold = 0
            events.append(LogEvent(f"The {monster.display_name} vanishes into the singularity! (XP only, no gold or loot.)", "quantum"))
            return SpellResult(banished_or_erased=True, events=events)

        save = rng.d20() + monster.strength_modifier
        if save >= player_dc:
            events.append(LogEvent(f"The {monster.display_name} tears free of the singularity (STR {save} vs DC {player_dc})!", "combat"))
            return SpellResult(events=events)
        events.append(LogEvent(f"Gravity pins the {monster.display_name} down (STR {save} vs DC {player_dc})!", "quantum"))


# ---------------------------------------------------------------------------
# 5. Direct Offensive Spells (exact AC-targeted & Save-targeted original math)
# ---------------------------------------------------------------------------

def _direct_offensive(
    player: PlayerState,
    monster: MonsterInstance,
    meta: dict,
    rng: DiceRoller,
    *,
    mode: str,  # "ac" or "save"
    save_stat: str = "",
    use_lvl_adv: bool = True,
    vuln_adds_dc: bool = False,
    nat20_auto_hits: bool = True,
    calc_full: Callable[[int, int, int], int],
    calc_partial: Callable[[int, int, int], int],
    custom_n: Callable[[int], int] | None = None,
    erase_on_kill: bool = False,
) -> SpellResult:
    """Shared resolver for AC-targeted and save-targeted offensive Quantum spells (handles crit/vuln/resist)."""
    player.quantum_units -= int(meta["qe_cost"])
    tag = meta["tag"]
    if meta.get("living_only") and monster.undead:
        return SpellResult(
            failed=True,
            failure_kind="unaffected",
            events=[LogEvent(f"The undead {monster.display_name} is unbelieving and unaffected by {meta['name']}!", "warning")],
        )
    if _is_immune(monster, tag):
        return SpellResult(
            failed=True,
            failure_kind="immune",
            events=[LogEvent(f"The {monster.display_name} is IMMUNE to {meta['name']}!", "warning")],
        )

    q_roll = rng.d20()
    if q_roll == 1:
        return SpellResult(
            failed=True,
            failure_kind="fizzle",
            events=[
                LogEvent(f"Your Quantum focus collapses (rolled 1)—{meta['name']} fizzles!", "warning"),
                CombatFxEvent("miss", "monster", 0, (160, 160, 170), "FIZZLE"),
            ],
        )

    vulnerable = _is_vulnerable(monster, tag)
    crit = 2 if (q_roll == 20 or vulnerable) else 1
    res = _resistance_bonus(monster, tag)
    n_val = custom_n(crit) if custom_n else (player.level + player.acumen) * crit
    int_res = max(0, player.intelligence_modifier)
    bonus = rng.roll(player.acumen, player.hit_dice) + (int_res * 2)

    events: list[LogEvent | CombatFxEvent] = []
    if crit == 2:
        events.append(LogEvent(f"CRITICAL QUANTUM SURGE on {meta['name']}!", "quantum"))

    if mode == "ac":
        attack_total = player.base_dc + player.wisdom_modifier + int_res + player.acumen
        target_ac = monster.armor_class + res
        full_hit = (q_roll == 20 and nat20_auto_hits) or (attack_total >= target_ac)
        events.append(LogEvent(f"{meta['name']} (Power {attack_total} vs AC {target_ac}, Focus d20={q_roll})", "quantum"))
    else:
        vuln_dc = player.acumen if (vulnerable and vuln_adds_dc) else 0
        lvl_adv = _level_advantage(player, monster) if use_lvl_adv else 0
        player_dc = player.base_dc + player.acumen + player.wisdom_modifier + (int_res // 2) + vuln_dc + lvl_adv
        if save_stat == "INT_ROUND":
            m_mod = round((monster.intelligence - 10) / 2)
        else:
            m_mod = _monster_stat_mod(monster, save_stat)
        m_roll = rng.d20()
        monster_total = m_roll + m_mod + res
        full_hit = (q_roll == 20 and nat20_auto_hits) or (player_dc > monster_total)
        events.append(LogEvent(f"{meta['name']} (DC {player_dc} vs {save_stat.replace('_ROUND', '')} {monster_total}, Focus d20={q_roll})", "quantum"))

    if full_hit:
        dmg = calc_full(n_val, crit, bonus)
        events.append(LogEvent(f"{meta['name']} engulfs the {monster.display_name} for {dmg} damage!", "damage"))
    else:
        dmg = calc_partial(n_val, crit, bonus)
        if dmg > 0:
            events.append(LogEvent(f"The {monster.display_name} partially resists {meta['name']}, taking {dmg} damage.", "combat"))
        else:
            events.append(LogEvent(f"The {monster.display_name} completely evades {meta['name']}!", "combat"))

    if dmg > 0:
        events.append(CombatFxEvent("crit" if crit == 2 else "spell", "monster", dmg, _vfx_color(meta), f"-{dmg}"))
    else:
        events.append(CombatFxEvent("miss", "monster", 0, (170, 170, 180), "EVADED"))

    if erase_on_kill and dmg > 0:
        monster.reduce_health(dmg)
        if monster.is_dead:
            monster.gold = 0
            events.append(
                LogEvent(
                    f"The {monster.display_name} is DISENTANGLED across all realities—nothing remains! (XP only, no gold or loot.)",
                    "quantum",
                )
            )
            return SpellResult(banished_or_erased=True, events=events)
        return SpellResult(damage=0, events=events)  # damage already applied

    return SpellResult(damage=dmg, events=events)


@register_spell("quantum_missile")
def _spell_missile(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="ac",
        custom_n=lambda crit: (1 + p.acumen) * crit,
        calc_full=lambda n, c, b: rng.roll(n, 6) + n + b,
        calc_partial=lambda n, c, b: rng.roll(n, 6) + n,
    )


@register_spell("quantum_blaze")
def _spell_blaze(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="ac",
        calc_full=lambda n, c, b: rng.roll(n, 6) + n + b,
        calc_partial=lambda n, c, b: (lambda n2: rng.roll(n2, 6) + n2)((1 + p.acumen) * c),
    )


@register_spell("quantum_lightning")
def _spell_lightning(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="ac",
        calc_full=lambda n, c, b: rng.roll(n, 8) + n + b,
        calc_partial=lambda n, c, b: rng.roll(n, 8) + n,
    )


@register_spell("phantasm")
def _spell_phantasm(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="INT", vuln_adds_dc=True, nat20_auto_hits=False,
        calc_full=lambda n, c, b: rng.roll(n, 8) + (p.acumen * n) + b,
        calc_partial=lambda n, c, b: rng.roll(n, 8) + n,
    )


@register_spell("immolation")
def _spell_immolation(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="DEX", vuln_adds_dc=True,
        calc_full=lambda n, c, b: rng.roll(n, 8) + b,
        calc_partial=lambda n, c, b: rng.roll(n, 8),
    )


@register_spell("vortex")
def _spell_vortex(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="STR", vuln_adds_dc=True,
        calc_full=lambda n, c, b: rng.roll(n, 8) + b,
        calc_partial=lambda n, c, b: rng.roll(n, 8),
    )


@register_spell("firewall")
def _spell_firewall(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="DEX", use_lvl_adv=False,
        calc_full=lambda n, c, b: rng.roll(n, 10) + n + b,
        calc_partial=lambda n, c, b: rng.roll(n, 10) + n,
    )


@register_spell("finger_of_death")
def _spell_finger_of_death(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="CON", use_lvl_adv=False,
        calc_full=lambda n, c, b: rng.roll(n, 10) + n + b,
        calc_partial=lambda n, c, b: rng.roll(n, 10) + (4 * n),
    )


@register_spell("quantum_disentangle")
def _spell_disentangle(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="DEX", erase_on_kill=True,
        calc_full=lambda n, c, b: rng.roll(n, 12) + 40,
        calc_partial=lambda n, c, b: 0,
    )


@register_spell("ice_storm")
def _spell_ice_storm(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="CON",
        calc_full=lambda n, c, b: rng.roll(n, 12) + (p.acumen * n) + b,
        calc_partial=lambda n, c, b: rng.roll(n, 12) + (p.acumen * n),
    )


@register_spell("fire_storm")
def _spell_fire_storm(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="DEX",
        calc_full=lambda n, c, b: rng.roll(n, 12) + (p.acumen * n) + b,
        calc_partial=lambda n, c, b: rng.roll(n, 12) + (p.acumen * n),
    )


@register_spell("quantum_spoken_word")
def _spell_spoken_word(player: PlayerState, monster: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    """Instantly slay any non-immune monster under 125 HP (fails on focus nat 1 unless vulnerable)."""
    assert monster is not None
    player.quantum_units -= int(meta["qe_cost"])
    if _is_immune(monster, "Spoken Word"):
        return SpellResult(
            failed=True,
            failure_kind="immune",
            events=[LogEvent(f"The {monster.display_name} is IMMUNE to Quantum Spoken Word!", "warning")],
        )

    q_roll = rng.d20()
    vulnerable = _is_vulnerable(monster, "Spoken Word")
    if q_roll == 1 and not vulnerable:
        return SpellResult(
            failed=True,
            failure_kind="fizzle",
            events=[LogEvent("Your voice falters (rolled 1)—the Spoken Word fails!", "warning")],
        )

    if monster.hit_points < 125:
        dmg = max(1, monster.hit_points)
        return SpellResult(
            damage=dmg,
            events=[
                LogEvent(f"You utter the single impossible Word—the {monster.display_name} drops dead instantly!", "quantum"),
                CombatFxEvent("crit", "monster", dmg, _vfx_color(meta), "SPOKEN WORD"),
            ],
        )

    return SpellResult(
        failed=True,
        failure_kind="resisted",
        events=[
            LogEvent(f"The {monster.display_name} is too vital for the Spoken Word to claim it!", "combat"),
            CombatFxEvent("miss", "monster", 0, (180, 180, 190), "TOO STRONG"),
        ],
    )


@register_spell("moon_crusher")
def _spell_moon_crusher(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="DEX",
        calc_full=lambda n, c, b: rng.roll(n, 12) + n + rng.roll(n, 8) + n + b,
        calc_partial=lambda n, c, b: rng.roll(n, 12) + n + b,
    )


@register_spell("skeletal_remains")
def _spell_skeletal_remains(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="CON",
        calc_full=lambda n, c, b: rng.roll(n, 12) + n + rng.roll(n, 8) + n + b,
        calc_partial=lambda n, c, b: rng.roll(n, 12) + n + b,
    )


@register_spell("negative_energy_plague")
def _spell_neg_plague(p: PlayerState, m: MonsterInstance | None, meta: dict, rng: DiceRoller) -> SpellResult:
    assert m is not None
    return _direct_offensive(
        p, m, meta, rng, mode="save", save_stat="INT_ROUND",
        calc_full=lambda n, c, b: rng.roll(n, 12) + n + rng.roll(n, 8) + n + b,
        calc_partial=lambda n, c, b: rng.roll(n, 12) + n + b,
    )


# ---------------------------------------------------------------------------
# 6. Vozzbozz Ally Spells (exact original formulas)
# ---------------------------------------------------------------------------

def cast_vozzbozz_spell(ally: Ally, monster: MonsterInstance, rng: DiceRoller) -> tuple[int, list[LogEvent | AudioEvent | CombatFxEvent]]:
    """Execute Vozzbozz's Quantum Master attack on the active monster."""
    events: list[LogEvent | AudioEvent | CombatFxEvent] = []
    if monster.hit_points < 100:
        dmg = monster.hit_points if monster.hit_points < 125 else 0
        events.append(AudioEvent("sfx", "spell_death", loop=False))
        events.append(LogEvent(f"Vozzbozz speaks the Quantum Word of Kill—the {monster.display_name} falls dead!", "quantum"))
        events.append(
            CombatFxEvent(
                "crit",
                "monster",
                dmg,
                (255, 235, 190),
                f"-{dmg}",
                source=f"ally:{ally.id}",
                effect_id="quantum_spoken_word",
            )
        )
        return dmg, events

    dc = ally.base_dc + ally.wisdom_modifier + ally.acumen
    crit = 2 if rng.d20() == 20 else 1
    bonus = rng.roll(ally.acumen, ally.hit_dice)
    spell_choice = rng.choice(("moon_crusher", "skeletal_remains", "negative_energy_plague"))

    if spell_choice == "moon_crusher":
        n = 20 * crit
        base = 2 * (rng.roll(n, 6) + n)
        saved = (rng.d20() + monster.dexterity_modifier) >= dc
        dmg = math.ceil(base / 2 + bonus) if saved else (base + bonus)
        label = "Quantum Mooncrusher"
        color = (195, 205, 225)
    elif spell_choice == "skeletal_remains":
        n = 15 * crit
        saved = (rng.d20() + monster.constitution_modifier) >= dc
        dmg = (rng.roll(n, 12) + n + bonus) if saved else (rng.roll(n, 12) + n + rng.roll(n, 8) + n + bonus)
        label = "Skeletal Remains"
        color = (215, 210, 190)
    else:
        n = 15 * crit
        saved = (rng.d20() + round((monster.intelligence - 10) / 2)) >= dc
        dmg = (rng.roll(n, 12) + n + bonus) if saved else (rng.roll(n, 12) + n + rng.roll(n, 8) + n + bonus)
        label = "Negative Energy Plague"
        color = (145, 55, 180)

    events.append(AudioEvent("sfx", SPELL_SFX.get(spell_choice, "spell_void"), loop=False))
    events.append(LogEvent(f"Vozzbozz unleashes {label} upon the {monster.display_name} for {dmg} damage!", "quantum"))
    events.append(
        CombatFxEvent(
            "spell",
            "monster",
            dmg,
            color,
            f"-{dmg}",
            source=f"ally:{ally.id}",
            effect_id=spell_choice,
        )
    )
    return dmg, events
