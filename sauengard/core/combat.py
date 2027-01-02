"""Pure combat math, boss scaling, OSR reactions, death saves, and loot tables.

Bugs fixed from the original monolith:
- Bug 2: Every boss (including Undead Prophets & King Bosses) is spawned fresh
  from data/monsters.json — zero shared-instance mutation across encounters.
- Bug 3: `try_monster_likes_you` checks `(armor.ac + armor.armor_bonus) < 18`
  consistently, eliminating the infinite-loop edge case.
- Bug 4: `ally_melee` uses the ally's own acumen/dex_mod/to_hit_bonus for
  critical hit calculations instead of the player's stats.
"""

from __future__ import annotations

import math
from typing import Any

from sauengard.core.boss_names import pick_unique_boss_name
from sauengard.core.data_loader import GameData
from sauengard.core.dice import DiceRoller
from sauengard.core.events import AudioEvent, CombatFxEvent, LogEvent
from sauengard.core.models import Ally, Item, MonsterInstance, PlayerState
from sauengard.core.spells import cast_vozzbozz_spell


# ---------------------------------------------------------------------------
# Monster & Boss Spawners (Fresh instances every time — Bug 2 fixed!)
# ---------------------------------------------------------------------------

def boost_monster_for_allies(monster: MonsterInstance, player: PlayerState) -> None:
    """Scale monster HP, XP, to-hit, and boss title proportionally when fighting alongside allies."""
    active = player.active_allies()
    if not active:
        return
    # Add 35% of each active ally's max HP so party fights stay punchy without turning foes into 1,500-HP sponges
    hp_boost = sum(max(4, round(ally.maximum_hit_points * 0.35)) for ally in active)
    monster.hit_points += hp_boost
    monster.max_hit_points += hp_boost
    # Gentle XP scaling (+8% per companion) keeps heroes hitting Lv 19-20 right around Depths 19-20
    monster.experience_award = round(monster.experience_award * (1.0 + 0.08 * len(active)))
    if monster.to_hit_bonus < player.acumen:
        monster.to_hit_bonus = min(player.acumen, monster.to_hit_bonus + 2)
    # Reserve the Dreadnought epithet for bosses/elites instead of cluttering every regular mob
    # (The Crimson Ghost is always simply "The Crimson Ghost" — never "Dreadnought"!)
    if monster.is_boss and monster.id != "CrimsonGhost" and "Dreadnought" not in monster.name:
        monster.name = f"{monster.name} Dreadnought"
        if monster.proper_name and monster.proper_name != "None" and "Dreadnought" not in monster.proper_name:
            monster.proper_name = f"{monster.proper_name} Dreadnought"


# Pure Tier-2 preview Stairway Guardians for Depth 1 (zero Tier-1 fodder, no unfair Lv 1 Ghoul paralysis / Shadow drain)
_DEPTH1_EXIT_GUARDIANS: tuple[str, ...] = ("Skeleton", "Orc", "Troglodyte", "DarkElfUnderling", "Zombie")
_DEPTH20_HALLWAY_CHAMPIONS: tuple[str, ...] = ("QuantumMaster", "AncientDragon", "AdultRedDragon", "AdultBlueDragon")


def spawn_monster_for_encounter(
    data: GameData,
    player: PlayerState,
    kind: str,
    rng: DiceRoller,
    *,
    monster_id: str | None = None,
) -> MonsterInstance:
    """Spawn a regular, elite, legendary, prophet, king, exit, Deaf One, or Wicked Queen encounter."""
    table = data.monsters_data["challenge_table"]

    if kind == "queen":
        m = MonsterInstance.spawn(data, data.monsters_data["final_boss"], rng)
        m.is_boss = True
        m.boss_kind = "queen"
        # Queen Jannbrielle is tuned directly for the endgame climax (no ally HP bloat)
        return m

    if kind == "deaf_one":
        boss_id = data.monsters_data.get("act2_final_boss", "TheDeafOne")
        m = MonsterInstance.spawn(data, boss_id, rng)
        m.is_boss = True
        m.boss_kind = "deaf_one"
        return m

    if kind == "prophet":
        mid = rng.choice(data.monsters_data["undead_prophets"])
        m = MonsterInstance.spawn(data, mid, rng)
        m.hit_points = m.max_hit_points = math.ceil(player.maximum_hit_points * 1.35)
        m.level = m.number_of_hd = player.level
        m.weapon_bonus = player.wielded_weapon.damage_bonus
        m.dot_multiplier = player.acumen
        m.experience_award = 350 * player.level
        m.proper_name = pick_unique_boss_name("prophet", m.name, player.used_boss_names, rng)
        m.is_boss = True
        m.boss_kind = "prophet"
        boost_monster_for_allies(m, player)
        return m

    if kind == "king":
        mid = rng.choice(data.monsters_data["king_bosses"])
        m = MonsterInstance.spawn(data, mid, rng)
        m.hit_points = m.max_hit_points = math.ceil(player.maximum_hit_points * 1.25)
        m.level = m.number_of_hd = player.level
        m.weapon_bonus = player.wielded_weapon.damage_bonus
        m.dot_multiplier = max(1, player.dungeon_level)
        m.experience_award = 350 * player.level
        m.proper_name = pick_unique_boss_name("king", m.name, player.used_boss_names, rng)
        m.is_boss = True
        m.boss_kind = "king"
        boost_monster_for_allies(m, player)
        return m

    depth = max(1, int(player.dungeon_level))
    max_table_tier = max((int(k) for k in table.keys()), default=20)
    expected_lvl = max(2, depth + 1)
    surplus_lvl = max(0, int(player.level) - expected_lvl)
    escalated_exit = False

    # Use pre-assigned stocked-room monster_id when provided (100% WYSIWYG map-to-combat match!)
    if kind in ("crimson_ghost_duel1", "crimson_ghost_duel2") and "CrimsonGhost" in data.monsters:
        mid = "CrimsonGhost"
    elif monster_id and monster_id in data.monsters:
        mid = monster_id
    elif kind == "exit":
        # Option C Hybrid Stairway Guardian:
        # Normal delve pulls from Tier (depth + 1) (preview from below, zero Tier-1 fodder);
        # Over-leveled grinders (+2 levels above floor expectation) escalate one tier deeper to Tier (depth + 2)!
        if surplus_lvl >= 2:
            esc_tier = min(max_table_tier, depth + 2)
            if depth < 20:
                esc_tier = min(19, esc_tier)
            tier_pool = [cid for cid in table.get(str(esc_tier), table["19"]) if cid != "CrimsonGhost"]
            mid = rng.choice(tier_pool or list(table["19"]))
            escalated_exit = True
        elif depth == 1:
            pool = [cid for cid in _DEPTH1_EXIT_GUARDIANS if cid in data.monsters]
            mid = rng.choice(pool or list(table["2"]))
        else:
            base_tier = min(max_table_tier, depth + 1)
            if depth < 20:
                base_tier = min(19, base_tier)
            tier_pool = [cid for cid in table.get(str(base_tier), table["19"]) if cid != "CrimsonGhost"]
            mid = rng.choice(tier_pool or list(table["19"]))
    elif kind in ("elite", "legendary") and depth == 20:
        # Depth 20 Long Hallway champions (avoids spamming AC-27 Crimson Ghost wall before the Queen)
        pool = [cid for cid in _DEPTH20_HALLWAY_CHAMPIONS if cid in data.monsters]
        mid = rng.choice(pool or list(table["19"]))
    else:
        # Challenge tier anchored cleanly to dungeon depth (CrimsonGhost is reserved exclusively for his secret arc!)
        if depth >= 21:
            tier = min(max_table_tier, depth)
            if str(tier) not in table:
                tier = max_table_tier
        elif kind == "regular":
            if rng.d20() == 1:
                tier = min(19, max(1, depth + 1))
            else:
                low = max(1, depth - 1) if depth > 1 else 1
                tier = rng.randint(low, min(19, depth))
        else:
            tier = min(19, max(1, depth + 1))
        tier_pool = [cid for cid in table.get(str(tier), table["19"]) if cid != "CrimsonGhost"]
        mid = rng.choice(tier_pool or list(table["19"]))

    m = MonsterInstance.spawn(data, mid, rng)

    # Endless Shattered Depths scaling beyond authored monster tiers (Depths 26+)
    if depth > 25 and kind not in ("crimson_ghost_duel1", "crimson_ghost_duel2"):
        extra = depth - 25
        scale = 1.0 + extra * 0.14
        m.hit_points = m.max_hit_points = max(m.hit_points + extra * 18, int(round(m.hit_points * scale)))
        m.armor_class += min(8, (extra + 1) // 2)
        m.to_hit_bonus += min(8, (extra + 1) // 2)
        m.weapon_bonus += extra * 2
        m.experience_award = int(round(m.experience_award * (1.0 + extra * 0.12)))
        m.gold = int(round(max(m.gold, 80) * (1.0 + extra * 0.15)))
        m.level = max(m.level, depth)

    # Smooth early-depth gold floor (Depths 1-6) so early players can realistically upgrade out of Padded Armor
    if depth <= 6:
        floor_gp = rng.randint(5, 11) * depth
        if m.gold < floor_gp:
            m.gold = floor_gp

    if kind == "crimson_ghost_duel1":
        # Shattered Depths Secret Duel #1: balanced around ~10-14 tense solo rounds against a post-Deaf-One Wyrd-Sword hero
        m.hit_points = m.max_hit_points = 1950
        m.armor_class = 23
        m.to_hit_bonus = 8
        m.weapon_bonus = 3
        m.level = max(26, depth)
        m.is_boss = True
        m.boss_kind = "crimson_ghost_duel1"
        m.introduction = (
            "A brass lantern swings up out of the obsidian gloom, casting stark crimson shadows across a grinning skull-mask. "
            "\"Well, well... you survived the Queen and the silent fool upon twenty-five. Step into the light, hero — let us see of what mettle you are truly wrought!\""
        )
    elif kind == "crimson_ghost_duel2":
        # Shattered Depths Secret Duel #2: fiercer rematch (~12-15 tense solo rounds) testing grit before the 100% Full-Might Reveal
        m.hit_points = m.max_hit_points = 2450
        m.armor_class = 24
        m.to_hit_bonus = 10
        m.weapon_bonus = 14
        m.level = max(28, depth)
        m.is_boss = True
        m.boss_kind = "crimson_ghost_duel2"
        m.introduction = (
            "Static crackles across the flagstones as the towering eleven-foot phantom steps out of the dark, Cyclotrode humming softly beneath his crimson robe. "
            "\"Still walking, still breathing — and deeper than any mortal has right to tread. Let us settle whether that first bout was valor... or mere blind fortune.\""
        )
    elif kind == "elite":
        m.hit_points = m.max_hit_points = int(round(m.hit_points * 1.55))
        for attr in ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"):
            setattr(m, attr, getattr(m, attr) + 2)
        m.armor_class += 1
        m.dot_multiplier = player.acumen
        m.experience_award = max(m.experience_award, 350 * depth)
        m.weapon_bonus = max(m.weapon_bonus, math.ceil(depth * 1.1))
        if m.id != "CrimsonGhost":
            m.proper_name = pick_unique_boss_name("elite", m.name, player.used_boss_names, rng)
        m.is_boss = True
        m.boss_kind = "elite"
    elif kind == "legendary":
        m.hit_points = m.max_hit_points = int(round(m.hit_points * 1.75))
        m.experience_award = int(round(m.experience_award * 1.8))
        for attr in ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"):
            setattr(m, attr, getattr(m, attr) + 3)
        m.armor_class += 2
        m.resistances = ["All"]
        m.weapon_bonus = max(m.weapon_bonus, math.ceil(player.acumen * 2.0))
        if m.id != "CrimsonGhost":
            m.proper_name = pick_unique_boss_name("legendary", m.name, player.used_boss_names, rng)
        m.is_boss = True
        m.boss_kind = "legendary"
    elif kind == "exit":
        # Option C Hybrid "Cheater" Stairway Guardian:
        # 1. Firm floor baseline punishes under-leveled stair-rushing (e.g. Lv 1 rushing Depth 1 exit).
        # 2. Strong soft-rubberband Dread-Warden scaling (~85% of surplus player power when over-leveled)
        #    ensures shallow-floor grinders never hack through a paper tiger, while still rewarding growth!
        expected_hero_hp = 15 + expected_lvl * 8
        floor_hp_min = 10 + expected_lvl * 9 + (expected_lvl * expected_lvl) // 3
        raw_scaled_hp = math.ceil(m.hit_points * (1.35 if depth <= 3 else 1.48))
        # Prevent early outlier species (e.g. Doppelganger on Depth 2) from spiking past fair floor ceiling
        hp_ceiling = math.ceil(floor_hp_min * 1.32) if depth <= 4 else math.ceil(floor_hp_min * 1.75)
        base_warden_hp = min(hp_ceiling, max(raw_scaled_hp, floor_hp_min))
        rubber_mult = 1.05 if surplus_lvl >= 2 else 0.65
        surplus_hp = round(max(0, player.maximum_hit_points - expected_hero_hp) * rubber_mult) if surplus_lvl >= 1 else 0
        m.hit_points = m.max_hit_points = base_warden_hp + surplus_hp

        stat_bump = (1 if depth <= 3 else 2) + min(6, surplus_lvl if surplus_lvl >= 2 else 0)
        for attr in ("strength", "dexterity", "constitution"):
            setattr(m, attr, getattr(m, attr) + stat_bump)
        m.armor_class += (1 if depth >= 3 else 0) + min(5, 1 + (surplus_lvl // 2) if surplus_lvl >= 2 else 0)
        m.to_hit_bonus += (0 if depth <= 2 else 1) + min(6, 1 + (surplus_lvl // 2) if surplus_lvl >= 2 else 0)

        expected_wpn_dmg = max(2, expected_lvl // 2 + 1)
        surplus_wpn = max(0, player.wielded_weapon.damage_bonus - expected_wpn_dmg)
        m.weapon_bonus = max(m.weapon_bonus, (1 if depth >= 3 else 0) + depth // 3 + round(surplus_wpn * 0.65))

        m.level = max(m.level, expected_lvl + round(surplus_lvl * 0.70))
        # Preserve species natural HD on-curve so Depth 1-3 bosses don't 1-shot; add HD teeth when over-leveled!
        if surplus_lvl >= 2:
            m.number_of_hd = max(m.number_of_hd, min(max(1, expected_lvl), m.number_of_hd + 1 + (surplus_lvl // 2)))
        m.dot_multiplier = max(1, depth)
        m.experience_award = max(m.experience_award, 360 * depth + surplus_lvl * 140)
        if m.id != "CrimsonGhost":
            m.proper_name = pick_unique_boss_name("exit", m.name, player.used_boss_names, rng)
        m.is_boss = True
        m.boss_kind = "exit"
        m.escalated_warden = escalated_exit

    boost_monster_for_allies(m, player)
    return m


# ---------------------------------------------------------------------------
# Pre-Combat OSR Reaction Checks (`monster_likes_you` & `quick_move`)
# ---------------------------------------------------------------------------

def check_pre_combat_reaction(
    data: GameData,
    player: PlayerState,
    monster: MonsterInstance,
    rng: DiceRoller,
) -> tuple[bool, list[LogEvent]]:
    """Run original non-boss friendly gift / pickpocket reaction checks.

    Returns (encounter_ended_peacefully, log_events).
    """
    if monster.is_boss:
        return False, []

    # 1. Monster likes you (Bug 3 fixed: consistent `armor.ac + armor.armor_bonus < 18`)
    if (
        rng.d20() == 20
        and monster.intelligence > 12
        and monster.charisma > 14
        and player.charisma > 11
    ):
        logs = [
            LogEvent(
                f"Remarkably, {monster.named_ref} takes a liking to you and offers a boon instead of bloodshed!",
                "loot",
            )
        ]
        # Build list of currently eligible upgrades so the selection can NEVER infinite-loop
        eligible: list[str] = []
        if (player.armor.ac + player.armor.armor_bonus) < 18:
            eligible.append("armor")
        if player.shield.ac < 4:
            eligible.append("shield")
        if player.wielded_weapon.damage_bonus < 15:
            eligible.append("weapon_dmg")
        if player.wielded_weapon.to_hit_bonus < 6:
            eligible.append("weapon_hit")
        if player.boots.ac < 3:
            eligible.append("boots")
        if player.hit_points < player.maximum_hit_points:
            eligible.append("heal")

        if not eligible:
            gift = rng.randint(100, 5000)
            player.gold += gift
            logs.append(LogEvent(f"Finding your gear peerless, it gifts you {gift} GP and departs!", "loot"))
        else:
            pick = rng.choice(eligible)
            if pick == "armor":
                if player.armor.name == "Padded Armor":
                    player.armor = Item.from_catalog(data, "LeatherArmor")
                    logs.append(LogEvent("It hands you a set of Leather Armor!", "loot"))
                else:
                    player.armor.armor_bonus += 1
                    logs.append(LogEvent(f"It reinforces your {player.armor.name} (+1 Armor Bonus)!", "loot"))
            elif pick == "shield":
                if player.shield.name == "No Shield":
                    player.shield = Item.from_catalog(data, "Buckler")
                    logs.append(LogEvent("It gifts you a sturdy Buckler!", "loot"))
                else:
                    player.shield.ac += 1
                    logs.append(LogEvent(f"It fortifies your {player.shield.name} (+1 AC)!", "loot"))
            elif pick == "weapon_dmg":
                if player.wielded_weapon.name == "Short Sword":
                    player.wielded_weapon = Item.from_catalog(data, "BroadSword")
                    logs.append(LogEvent("It gifts you a finely balanced Broad Sword!", "loot"))
                else:
                    player.wielded_weapon.damage_bonus += 1
                    logs.append(LogEvent(f"It hones your {player.wielded_weapon.name} (+1 Damage Bonus)!", "loot"))
            elif pick == "weapon_hit":
                if player.wielded_weapon.name == "Short Sword":
                    player.wielded_weapon = Item.from_catalog(data, "BroadSword")
                    logs.append(LogEvent("It gifts you a Broad Sword!", "loot"))
                else:
                    player.wielded_weapon.to_hit_bonus += 1
                    logs.append(LogEvent(f"It balances your {player.wielded_weapon.name} (+1 To-Hit Bonus)!", "loot"))
            elif pick == "boots":
                if player.boots.name == "Leather Boots":
                    player.boots = Item.from_catalog(data, "ElvenBoots")
                    logs.append(LogEvent("It gifts you a pair of Elven Boots!", "loot"))
                else:
                    player.boots.ac += 1
                    logs.append(LogEvent(f"It reinforces your {player.boots.name} (+1 AC)!", "loot"))
            elif pick == "heal":
                player.hit_points = player.maximum_hit_points
                logs.append(LogEvent("It tends your wounds, restoring you to full Hit Points!", "heal"))
        return True, logs

    # 2. Quick-move pickpocket & escape (homage to classic Telengard!)
    if rng.d20() == 20:
        pronoun = _monster_pronoun(monster)
        logs = [LogEvent(f"{monster.cap_named_ref} makes a quick move...", "warning")]

        # Helper to snatch a loose pack or belt item (used on normal theft or aborted equipped snatch)
        def _steal_loose() -> tuple[str | None, str | None]:
            from sauengard.core.inventory import backfill_belt_from_pack, sync_legacy_views

            non_empty_pack = [cat for cat, items in player.pack.items() if items]
            if non_empty_pack:
                cat = rng.choice(non_empty_pack)
                stolen = player.pack[cat].pop(rng.randint(0, len(player.pack[cat]) - 1))
                player.pack_grid.remove_item_ref(stolen)
                sync_legacy_views(player)
                return stolen.name, "pack"
            belt_fields = [
                ("potions_of_healing", "Potion of Healing"),
                ("potions_of_strength", "Potion of Strength"),
                ("antidotes", "Vial of Antidote"),
                ("elixirs", "Clarifying Elixir"),
                ("town_portals", "Scroll of Town Portal"),
            ]
            available = [(k, lbl) for k, lbl in belt_fields if getattr(player, k) > 0]
            if available:
                k, lbl = rng.choice(available)
                setattr(player, k, getattr(player, k) - 1)
                backfill_belt_from_pack(player, k)
                return lbl, "belt"
            return None, None

        # Bold snatch (d20 >= 16) can disarm a MUNDANE unenchanted equipped weapon if nothing is loose,
        # while permanently protecting magical, enchanted (+1..+5), or legendary (Wyrd Sword) blades!
        w = player.wielded_weapon
        mundane_wielded = (
            w.id not in ("BareFists", "WeirdSword")
            and not getattr(w, "is_magical", False)
            and "+" not in w.name
        )
        loose_name, loose_where = _steal_loose()
        if loose_name and loose_where == "pack":
            logs.append(LogEvent(f"...{pronoun} steals your {loose_name} from your pack and vanishes into the shadows!", "warning"))
        elif loose_name and loose_where == "belt":
            logs.append(LogEvent(f"...{pronoun} steals a {loose_name} from your belt and vanishes into the dark!", "warning"))
        elif mundane_wielded and rng.d20() >= 16:
            p_grip = rng.d20() + player.strength_modifier + player.dexterity_modifier
            m_pull = rng.d20() + monster.dexterity_modifier
            if m_pull > p_grip:
                stolen_w = w.name
                player.wielded_weapon = Item.from_catalog(data, "BareFists")
                logs.append(
                    LogEvent(
                        f"...{pronoun} wrenches your {stolen_w} right out of your hand and bolts into the dark! You are left with Bare Fists!",
                        "warning",
                    )
                )
            else:
                logs.append(
                    LogEvent(
                        f"...{pronoun} lunges for your {w.name}, but your iron grip holds fast and {pronoun} flees empty-handed!",
                        "info",
                    )
                )
        elif player.gold > 0:
            stolen_gp = min(player.gold, rng.randint(10, 22) + max(0, player.dungeon_level * 3))
            player.gold -= stolen_gp
            logs.append(LogEvent(f"...{pronoun} slices your coin purse for {stolen_gp} GP and bolts into the dark!", "warning"))
        else:
            logs.append(LogEvent(f"...finding nothing loose to steal, {pronoun} hisses and flees into the dark!", "info"))
        return True, logs

    return False, []


def _monster_pronoun(monster: MonsterInstance) -> str:
    """Return natural third-person pronoun ('she', 'he', or 'it') for classic narrative prose."""
    key = f"{monster.id} {monster.name} {monster.display_name}".lower()
    if any(k in key for k in ("harpy", "she-stalker", "shestalker", "widow", "queen wasp", "wicked queen", "jannbrielle")):
        return "she"
    if any(
        k in key
        for k in (
            "cultist",
            "cult fanatic",
            "assassin",
            "manipulator",
            "mentor",
            "quantum master",
            "dark dwarf",
            "darkdwarf",
            "hobgoblin",
            "goblin",
            "kobold",
            "orc",
            "gnoll",
            "bugbear",
            "dark elf",
            "darkelf",
            "diamond king",
            "skeleton",
            "skeletal",
            "zombie",
            "mummy",
            "ghoul",
            "bolt thrower",
            "boltthrower",
            "corpsegrinder",
            "giant",
            "ogre",
            "cyclops",
            "minotaur",
            "necrophagist",
            "king",
            "prophet",
            "knight",
            "defender",
            "vastator",
            "avenger",
            "crimson ghost",
            "crimsonghost",
        )
    ):
        return "he"
    return "it"


# ---------------------------------------------------------------------------
# Initiative, Player Melee, Ally Melee, and Evade
# ---------------------------------------------------------------------------

def roll_initiative(player: PlayerState, monster: MonsterInstance, rng: DiceRoller, *, stealth_bonus: int = 0) -> tuple[bool, LogEvent]:
    """Roll player vs monster initiative (ties go to player)."""
    p_roll = rng.d20()
    m_roll = rng.d20()
    p_acu = player.acumen if player.level > 6 else 0
    m_evil = monster.evil_bonus if monster.level > 6 else 0
    p_poe = player.poe_initiative_bonus
    p_tot = p_roll + player.dexterity_modifier + p_acu + stealth_bonus + p_poe
    m_tot = m_roll + monster.dexterity_modifier + m_evil
    player_first = p_tot >= m_tot
    p_math = f"d20:{p_roll}{player.dexterity_modifier:+d} DEX"
    if p_acu:
        p_math += f"+{p_acu} Acu"
    if stealth_bonus:
        p_math += f"+{stealth_bonus} Ambush"
    if p_poe:
        p_math += f"+{p_poe} Amontillado"
    m_math = f"d20:{m_roll}{monster.dexterity_modifier:+d} DEX"
    if m_evil:
        m_math += f"+{m_evil} Evil"
    msg = (
        f"Initiative: You {p_tot} vs {monster.display_name} {m_tot} — "
        + ("you seize the initiative!" if player_first else f"{monster.named_ref} strikes first!")
        + f" ({p_math} vs {m_math})"
    )
    return player_first, LogEvent(msg, "initiative" if player_first else "combat")


def _maybe_wear_item(item: Item, rng: DiceRoller, *, chance_denom: int = 4) -> LogEvent | None:
    """Occasionally apply 1 point of Diablo 1-style combat wear, logging only when crossing Notched/Battered."""
    if not item.is_repairable or item.durability <= 0:
        return None
    if rng.randint(1, max(1, chance_denom)) != 1:
        return None
    crossed = item.apply_wear(1)
    if crossed == "Notched":
        return LogEvent(f"Your {item.name} is growing notched — visit Lucino to mend it.", "warning")
    if crossed == "Battered":
        return LogEvent(f"Your {item.name} is badly battered! Have Lucino repair it soon.", "warning")
    return None


# Physical weapon damage-type matchup table:
#   archetype -> {damage_type: multiplier}
#   Option 1A (Classic Balanced Matrix): modest glancing penalties (0.75x-0.90x) + punchy
#   tactical bonuses (1.10x-1.30x). Axes split the difference (never penalized); the mythic
#   Wyrd Sword ignores physical resistances (clamped >= 1.0x).
WEAPON_MATCHUP_TABLE: dict[str, dict[str, float]] = {
    "bone": {"slashing": 0.75, "cleaving": 1.00, "crushing": 1.30},
    "armored": {"slashing": 0.85, "cleaving": 1.10, "crushing": 1.20},
    "flesh": {"slashing": 1.15, "cleaving": 1.10, "crushing": 1.00},
    "scaled": {"slashing": 0.90, "cleaving": 1.20, "crushing": 1.00},
    "spectral": {"slashing": 1.00, "cleaving": 1.00, "crushing": 1.00},
}


def weapon_matchup_multiplier(weapon: Item, monster: MonsterInstance) -> tuple[float, str, str]:
    """Compute `(multiplier, fx_tag, log_note)` for `weapon` striking `monster`'s body archetype.

    - Bone & Stone: Crushing 1.30x (SHATTER!), Cleaving 1.00x, Slashing 0.75x (GLANCED)
    - Chitin & Plate: Crushing 1.20x (CRUSH!), Cleaving 1.10x, Slashing 0.85x (GLANCED)
    - Flesh: Slashing 1.15x, Cleaving 1.10x, Crushing 1.00x
    - Scaled: Cleaving 1.20x (CLEAVE!), Crushing 1.00x, Slashing 0.90x
    - Spectral: +15% (1.15x) for enchanted / Elven / Quantum / Obsidian / Wyrd weapons, else 1.00x
    - Mythic Wyrd Sword ignores physical resistances (never < 1.00x).
    - Weapon bane prefixes (`Bone-Breaker`, `Wyrm-Bane`, `Grave-Iron`) stack cleanly on matching foes.
    """
    arch = monster.body_archetype
    wtype = weapon.weapon_damage_type
    mods = weapon.affix_mods if isinstance(weapon.affix_mods, dict) else {}

    # Curated bane prefix bonuses (+15% vs matching body/undead types)
    bane_bonus = 0.0
    bane_notes: list[str] = []
    if arch in ("bone", "armored") and float(mods.get("vs_bone_plate_mult", 0.0)) > 0:
        bane_bonus += float(mods["vs_bone_plate_mult"])
        bane_notes.append("Bone-Breaker +15%")
    if arch == "scaled" and float(mods.get("vs_scaled_mult", 0.0)) > 0:
        bane_bonus += float(mods["vs_scaled_mult"])
        bane_notes.append("Wyrm-Bane +15%")
    if monster.undead and float(mods.get("vs_undead_mult", 0.0)) > 0:
        bane_bonus += float(mods["vs_undead_mult"])
        bane_notes.append("Grave-Iron +15%")

    if arch == "spectral":
        base_mult = 1.15 if weapon.is_magic_or_enchanted else 1.00
        mult = round(base_mult + bane_bonus, 3)
        if mult > 1.00:
            extra = (f", {', '.join(bane_notes)}" if bane_notes else "")
            pct = int(round((mult - 1.0) * 100))
            return mult, "WYRD-BITE", f" [enchanted +{pct}%{extra}]"
        return 1.00, "", ""

    mult = WEAPON_MATCHUP_TABLE.get(arch, {}).get(wtype, 1.00)
    if weapon.ignores_physical_resistance and mult < 1.00:
        mult = 1.00
    mult = round(mult + bane_bonus, 3)
    bane_suffix = f", {', '.join(bane_notes)}" if bane_notes else ""

    if mult >= 1.25:
        pct = int(round((mult - 1.0) * 100))
        return mult, "SHATTER!", f" [crushing {monster.body_archetype_label} +{pct}%{bane_suffix}]"
    if mult >= 1.18:
        tag = "CRUSH!" if wtype == "crushing" else ("CLEAVE!" if wtype == "cleaving" else "BANE!")
        pct = int(round((mult - 1.0) * 100))
        return mult, tag, f" [{weapon.weapon_type_label.lower()} vs {monster.body_archetype_label} +{pct}%{bane_suffix}]"
    if mult >= 1.12:
        pct = int(round((mult - 1.0) * 100))
        return mult, "", f" [{weapon.weapon_type_label.lower()} +{pct}%{bane_suffix}]"
    if mult >= 1.08:
        pct = int(round((mult - 1.0) * 100))
        return mult, "", f" [{weapon.weapon_type_label.lower()} +{pct}%{bane_suffix}]"
    if mult <= 0.78:
        return mult, "GLANCED", f" [glances off {monster.body_archetype_label} -25%{bane_suffix}]"
    if mult <= 0.88:
        return mult, "GLANCED", f" [resisted by {monster.body_archetype_label} -15%{bane_suffix}]"
    if mult <= 0.94:
        return mult, "", f" [skids on {monster.body_archetype_label} -10%{bane_suffix}]"
    if bane_notes:
        return mult, "", f" [{', '.join(bane_notes)}]"
    return 1.00, "", ""


def _pick_player_hit_sfx(weapon: Item, monster: MonsterInstance, *, is_crit: bool, mult: float) -> str:
    """Choose tactile impact audio matching weapon family (crushing mace/flail/bone-crunch vs blade)."""
    if weapon.id == "BareFists" or weapon.name == "Bare Fists":
        return "fist_hit"
    if weapon.weapon_damage_type == "crushing":
        if monster.body_archetype == "bone" and mult >= 1.20:
            return "bone_crunch"
        if weapon.is_flail:
            return "flail_hit"
        return "mace_hit"
    return "sword_crit" if is_crit else "sword_hit"


def _apply_weapon_hit_affixes(
    player: PlayerState,
    monster: MonsterInstance,
    weapon: Item,
    rng: DiceRoller,
    *,
    is_crit: bool,
    base_dmg: int,
) -> tuple[int, list[LogEvent | AudioEvent | CombatFxEvent]]:
    """Resolve tactile Diablo-1 weapon suffix perks on a landed strike (Siphoning, Venom, Wyrd-Tap)."""
    mods = weapon.affix_mods if isinstance(weapon.affix_mods, dict) else {}
    if not mods:
        return 0, []

    extra_dmg = 0
    evs: list[LogEvent | AudioEvent | CombatFxEvent] = []

    # 1. of Siphoning: leech 1..3 HP on melee hit (respecting Necrosis 50% healing reduction)
    lmin = int(mods.get("lifesteal_min", 0))
    lmax = int(mods.get("lifesteal_max", 0))
    if lmax > 0 and player.hit_points < player.maximum_hit_points:
        leech = rng.randint(max(1, lmin), max(1, lmax))
        if player.necrotic:
            leech = max(1, leech // 2)
        actual = min(leech, player.maximum_hit_points - player.hit_points)
        if actual > 0:
            player.hit_points += actual
            evs.append(LogEvent(f"Your {weapon.name} siphons +{actual} HP!", "heal"))
            evs.append(CombatFxEvent("heal", "player", actual, (98, 224, 134), f"+{actual} SIPHON", source="player"))

    # 2. of Venom: chance to inject +3..6 venom damage into non-undead, non-immune foes
    v_chance = float(mods.get("venom_chance", 0.0))
    if v_chance > 0.0 and not monster.undead and "Poison" not in monster.immunities:
        if rng.chance(v_chance):
            vmin = max(1, int(mods.get("venom_min", 3)))
            vmax = max(vmin, int(mods.get("venom_max", 6)))
            vdmg = rng.randint(vmin, vmax)
            extra_dmg += vdmg
            evs.append(LogEvent(f"Venom seeps from your {weapon.name} for +{vdmg} poison damage!", "damage"))
            evs.append(CombatFxEvent("damage", "monster", vdmg, (88, 214, 102), f"+{vdmg} VENOM", source="player"))

    # 3. of Wyrd-Tap: recover +1 Quantum Unit on critical hit or killing blow
    tap_chance = float(mods.get("wyrd_tap_chance", 0.0))
    if tap_chance > 0.0 and player.quantum_units < player.maximum_quantum_units:
        is_kill = (monster.hit_points - (base_dmg + extra_dmg)) <= 0
        if (is_crit or is_kill) and rng.chance(tap_chance):
            player.quantum_units = min(player.maximum_quantum_units, player.quantum_units + 1)
            evs.append(LogEvent(f"Wyrd-Tap drinks the impact — +1 Quantum Unit restored!", "quantum"))
            evs.append(CombatFxEvent("heal", "player", 1, (188, 128, 252), "+1 WYRD", source="player"))

    return extra_dmg, evs


def player_melee(
    player: PlayerState,
    monster: MonsterInstance,
    rng: DiceRoller,
) -> tuple[int, list[LogEvent | AudioEvent | CombatFxEvent]]:
    """Resolve player melee attack (DEX-to-hit, 2H heft, crit margin, Lv5 extra attack, forge, wear, matchups & affixes)."""
    events: list[LogEvent | AudioEvent | CombatFxEvent] = []
    if player.quantum_strength_effect:
        str_mult = 2.0
    elif player.potion_of_strength_effect:
        str_mult = 1.33
    else:
        str_mult = 1.0

    wpn = player.wielded_weapon
    wpn_id = wpn.id or "BareFists"
    # Consume Stealth Opening Strike (+2 To-Hit on first swing only; zero damage/crit inflation)
    ambush_hit = max(0, int(getattr(player, "opening_ambush_bonus", 0)))
    player.opening_ambush_bonus = 0
    ambush_note = f", +{ambush_hit} Opening Strike" if ambush_hit > 0 else ""

    roll = rng.d20()
    if roll == 1:
        events.append(AudioEvent("sfx", "sword_miss", loop=False))
        events.append(LogEvent("You swing wildly (natural 1) and miss!", "combat"))
        events.append(CombatFxEvent("miss", "monster", 0, (170, 170, 180), "MISS", source="player", effect_id=wpn_id))
        return 0, events

    forge_hit = player.forge_to_hit_bonus
    forge_dmg = player.forge_damage_bonus
    wpn_wear = wpn.wear_penalty
    poison_pen = player.poison_to_hit_penalty
    poison_note = ", poisoned -2" if poison_pen < 0 else ""
    base_total = (
        roll
        + player.acumen
        + player.dexterity_modifier
        + wpn.to_hit_bonus
        + player.shrine_to_hit_bonus
        + player.poe_to_hit_bonus
        + forge_hit
        + poison_pen
    )
    total = base_total + ambush_hit
    # Two-Handed weapons & `of Slaughter` narrow the crit margin (default 10 -> 9 -> 8); opening_ambush_bonus never widens crit!
    crit_margin = max(7, 10 - (1 if wpn.two_handed else 0) + wpn.affix_crit_margin_delta)
    is_crit = (roll == 20) or ((base_total - monster.armor_class) >= crit_margin)
    crit_mult = 2 if is_crit else 1
    is_unarmed = (wpn.id == "BareFists" or wpn.name == "Bare Fists")
    eff_wpn = "BareFists" if is_unarmed else wpn_id
    match_mult, match_tag, match_note = weapon_matchup_multiplier(wpn, monster)

    # Classic D&D Two-Handed Heft: 1.5x STR modifier + 15% heavy leverage rewards giving up shield AC!
    eff_str_mod = (
        math.ceil(player.strength_modifier * 1.5)
        if (wpn.two_handed and player.strength_modifier > 0)
        else player.strength_modifier
    )
    heft_mult = 1.22 if (wpn.two_handed and not is_unarmed) else 1.0
    wear_denom = 8 if wpn.affix_wear_resist > 0.0 else 4

    if roll == 20 or total >= monster.armor_class:
        if is_unarmed:
            # Classic D&D unarmed strike: 1d4 + STR modifier (2d4 on crit), scaled by strength buffs & matchup
            dmg_roll = rng.roll(crit_mult, 4)
            raw_dmg = max(1, math.ceil((dmg_roll + player.strength_modifier) * str_mult))
            dmg = max(1, math.ceil(raw_dmg * match_mult))
            crit_str = "CRITICAL HIT! " if is_crit else ""
            events.append(AudioEvent("sfx", "fist_hit", loop=False))
            events.append(
                LogEvent(
                    f"{crit_str}You land a bare-knuckle blow on {monster.named_ref} "
                    f"({total} vs AC {monster.armor_class}, d20:{roll}{ambush_note}{poison_note}) for {dmg} damage{match_note}!",
                    "damage",
                )
            )
        else:
            dmg_roll = rng.roll(player.level * crit_mult, player.hit_dice)
            raw_dmg = max(1, math.ceil((dmg_roll + eff_str_mod + wpn.damage_bonus + forge_dmg + wpn_wear) * str_mult * heft_mult))
            dmg = max(1, math.ceil(raw_dmg * match_mult))
            crit_str = "CRITICAL HIT! " if is_crit else ""
            hit_sfx = _pick_player_hit_sfx(wpn, monster, is_crit=is_crit, mult=match_mult)
            events.append(AudioEvent("sfx", hit_sfx, loop=False))
            events.append(
                LogEvent(
                    f"{crit_str}You strike {monster.named_ref} with your {wpn.name} "
                    f"({total} vs AC {monster.armor_class}, d20:{roll}{ambush_note}{poison_note}) for {dmg} damage{match_note}!",
                    "damage",
                )
            )
            wear_ev = _maybe_wear_item(wpn, rng, chance_denom=wear_denom)
            if wear_ev is not None:
                events.append(wear_ev)
        fx_lbl = f"{match_tag} -{dmg}" if match_tag else f"-{dmg}"
        fx_col = (
            (255, 190, 90)
            if is_crit
            else ((248, 210, 108) if match_mult >= 1.18 else ((185, 175, 192) if match_mult <= 0.85 else (235, 90, 80)))
        )
        events.append(
            CombatFxEvent(
                "crit" if is_crit else "damage",
                "monster",
                dmg,
                fx_col,
                fx_lbl,
                source="player",
                effect_id=eff_wpn,
            )
        )
        if not is_unarmed:
            aff_dmg, aff_evs = _apply_weapon_hit_affixes(player, monster, wpn, rng, is_crit=is_crit, base_dmg=dmg)
            dmg += aff_dmg
            events.extend(aff_evs)
        if getattr(player, "has_cyclotrode_shard", False):
            shock = rng.roll(1, 10) + max(1, int(player.dungeon_level) // 2)
            dmg += shock
            events.append(LogEvent(f"Cyclotrode Shard crackles with crimson lightning for +{shock} bonus damage (pierces immunity)!", "quantum"))
            events.append(CombatFxEvent("damage", "monster", shock, (244, 88, 118), f"+{shock} CYCLOTRODE", source="player", effect_id="cyclotrode_shard"))
        return dmg, events

    # Level 5+ Extra Attack triggers on non-nat-1 miss
    if player.extra_attack:
        roll2 = rng.d20()
        total2 = (
            roll2
            + player.acumen
            + player.dexterity_modifier
            + wpn.to_hit_bonus
            + player.shrine_to_hit_bonus
            + player.poe_to_hit_bonus
            + forge_hit
            + poison_pen
        )
        if roll2 == 20 or total2 >= monster.armor_class:
            if is_unarmed:
                dmg_roll = rng.roll(1, 4)
                raw_dmg = max(1, math.ceil((dmg_roll + player.strength_modifier) * str_mult))
                dmg = max(1, math.ceil(raw_dmg * match_mult))
                events.append(AudioEvent("sfx", "fist_hit", loop=False))
            else:
                dmg_roll = rng.roll(player.level, player.hit_dice)
                raw_dmg = max(1, math.ceil((dmg_roll + eff_str_mod + wpn.damage_bonus + forge_dmg + wpn_wear) * str_mult * heft_mult))
                dmg = max(1, math.ceil(raw_dmg * match_mult))
                hit_sfx = _pick_player_hit_sfx(wpn, monster, is_crit=False, mult=match_mult)
                events.append(AudioEvent("sfx", hit_sfx, loop=False))
                wear_ev = _maybe_wear_item(wpn, rng, chance_denom=wear_denom)
                if wear_ev is not None:
                    events.append(wear_ev)
            events.append(
                LogEvent(
                    f"Your first swing misses, but your Extra Attack lands ({total2} vs AC {monster.armor_class}{poison_note}) for {dmg} damage{match_note}!",
                    "damage",
                )
            )
            fx_lbl2 = f"{match_tag} -{dmg}" if match_tag else f"-{dmg}"
            events.append(CombatFxEvent("damage", "monster", dmg, (235, 110, 80), fx_lbl2, source="player", effect_id=eff_wpn))
            if not is_unarmed:
                aff_dmg2, aff_evs2 = _apply_weapon_hit_affixes(player, monster, wpn, rng, is_crit=False, base_dmg=dmg)
                dmg += aff_dmg2
                events.extend(aff_evs2)
            if getattr(player, "has_cyclotrode_shard", False):
                shock = rng.roll(1, 10) + max(1, int(player.dungeon_level) // 2)
                dmg += shock
                events.append(LogEvent(f"Cyclotrode Shard crackles with crimson lightning for +{shock} bonus damage (pierces immunity)!", "quantum"))
                events.append(CombatFxEvent("damage", "monster", shock, (244, 88, 118), f"+{shock} CYCLOTRODE", source="player", effect_id="cyclotrode_shard"))
            return dmg, events

    if total >= 10:
        def_sfx, def_msg, def_lbl = pick_monster_defense_feedback(monster, total=total)
        events.append(AudioEvent("sfx", def_sfx, loop=False))
        events.append(LogEvent(f"{def_msg}{poison_note}", "combat"))
        events.append(CombatFxEvent("miss", "monster", 0, (195, 208, 225), def_lbl, source="player", effect_id=eff_wpn))
    else:
        events.append(AudioEvent("sfx", "sword_miss", loop=False))
        events.append(LogEvent(f"Your strike misses {monster.named_ref} ({total} vs AC {monster.armor_class}{poison_note}).", "combat"))
        events.append(CombatFxEvent("miss", "monster", 0, (170, 170, 180), "MISS", source="player", effect_id=eff_wpn))
    return 0, events


def ally_melee(
    ally: Ally,
    monster: MonsterInstance,
    rng: DiceRoller,
) -> tuple[int, list[LogEvent | CombatFxEvent]]:
    """Resolve NPC ally melee (Bug 4 fixed: uses ally's own stats for crits)."""
    events: list[LogEvent | CombatFxEvent] = []
    roll = rng.d20()
    if roll == 1:
        events.append(LogEvent(f"{ally.name} swings awkwardly (nat 1) and misses!", "combat"))
        events.append(
            CombatFxEvent(
                "miss",
                "monster",
                0,
                (170, 170, 180),
                "MISS",
                source=f"ally:{ally.id}",
                effect_id=ally.wielded_weapon.id,
            )
        )
        return 0, events

    total = roll + ally.acumen + ally.dexterity_modifier + ally.wielded_weapon.to_hit_bonus
    is_crit = (roll == 20) or ((total - monster.armor_class) >= 10)
    crit_mult = 2 if is_crit else 1

    ally_dice = max(1, round(ally.level * 0.50))
    if roll == 20 or total >= monster.armor_class:
        dmg_roll = rng.roll(ally_dice * crit_mult, ally.hit_dice)
        dmg = max(1, math.ceil((dmg_roll + ally.strength_modifier + ally.wielded_weapon.damage_bonus) * ally.strength_bonus))
        crit_str = "CRITICAL! " if is_crit else ""
        events.append(LogEvent(f"{crit_str}{ally.name} strikes {monster.named_ref} for {dmg} damage!", "combat"))
        events.append(
            CombatFxEvent(
                "crit" if is_crit else "damage",
                "monster",
                dmg,
                (210, 175, 110),
                f"-{dmg}",
                source=f"ally:{ally.id}",
                effect_id=ally.wielded_weapon.id,
            )
        )
        return dmg, events

    if ally.level > 4:
        roll2 = rng.d20()
        total2 = roll2 + ally.acumen + ally.dexterity_modifier + ally.wielded_weapon.to_hit_bonus
        if roll2 == 20 or total2 >= monster.armor_class:
            dmg_roll = rng.roll(ally_dice, ally.hit_dice)
            dmg = max(1, math.ceil((dmg_roll + ally.strength_modifier + ally.wielded_weapon.damage_bonus) * ally.strength_bonus))
            events.append(LogEvent(f"{ally.name} lands a follow-up strike for {dmg} damage!", "combat"))
            events.append(
                CombatFxEvent(
                    "damage",
                    "monster",
                    dmg,
                    (210, 175, 110),
                    f"-{dmg}",
                    source=f"ally:{ally.id}",
                    effect_id=ally.wielded_weapon.id,
                )
            )
            return dmg, events

    events.append(LogEvent(f"{ally.name} misses {monster.named_ref}.", "combat"))
    events.append(
        CombatFxEvent(
            "miss",
            "monster",
            0,
            (170, 170, 180),
            "MISS",
            source=f"ally:{ally.id}",
            effect_id=ally.wielded_weapon.id,
        )
    )
    return 0, events


def allies_attack_turn(
    player: PlayerState,
    monster: MonsterInstance,
    rng: DiceRoller,
) -> list[LogEvent | CombatFxEvent]:
    """Let every active, non-retreating ally strike the monster in order."""
    events: list[LogEvent | CombatFxEvent] = []
    for ally in player.active_allies():
        if monster.is_dead:
            break
        if ally.retreating:
            if ally.tick_retreat():
                events.append(LogEvent(f"{ally.name} recovers and rushes back into battle!", "heal"))
            continue
        if ally.uses_quantum_spells:
            dmg, a_events = cast_vozzbozz_spell(ally, monster, rng)
        else:
            dmg, a_events = ally_melee(ally, monster, rng)
        events.extend(a_events)
        if dmg > 0:
            monster.reduce_health(dmg)
    return events


def attempt_evade(player: PlayerState, monster: MonsterInstance, rng: DiceRoller) -> tuple[bool, LogEvent]:
    """Attempt to flee a non-boss encounter when fighting solo."""
    if player.has_allies():
        return False, LogEvent("You cannot abandon your allies mid-battle!", "warning")
    if monster.is_boss:
        return False, LogEvent(f"There is no escaping {monster.named_ref}!", "warning")

    p_roll = rng.d20()
    m_roll = rng.d20()
    extra_acu = player.acumen if player.level > 3 else 0
    evade_total = p_roll + player.dexterity_modifier + player.stealth + player.acumen + extra_acu
    m_total = m_roll + monster.dexterity_modifier
    p_math = f"d20:{p_roll}{player.dexterity_modifier:+d} DEX"
    if player.stealth:
        p_math += f"{player.stealth:+d} Stealth"
    p_math += f"+{player.acumen + extra_acu} Acu"
    m_math = f"d20:{m_roll}{monster.dexterity_modifier:+d} DEX"
    if evade_total >= m_total or p_roll == 20:
        return True, LogEvent(f"You slip away from {monster.named_ref} into the darkness! ({evade_total} [{p_math}] vs {m_total} [{m_math}])", "info")
    return False, LogEvent(f"You're rooted to the spot! {monster.cap_named_ref} blocks your escape! ({evade_total} [{p_math}] vs {m_total} [{m_math}])", "warning")


# ---------------------------------------------------------------------------
# Monster Turn (Melee, Quantum Attack, Poison, Necrotic, Paralyze, vs Allies)
# ---------------------------------------------------------------------------

def _pick_attack_slot(attacks: list[dict[str, Any]], rng: DiceRoller) -> tuple[int, str]:
    """Select one of the 5 weighted attack slots using original d20 thresholds."""
    if not attacks:
        return 0, "strikes viciously!"
    r = rng.d20()
    if r <= 10:
        idx = 0
    elif r <= 15:
        idx = 1
    elif r <= 17:
        idx = 2
    elif r <= 19:
        idx = 3
    else:
        idx = 4
    slot = attacks[min(idx, len(attacks) - 1)]
    return int(slot.get("bonus", 0)), str(slot.get("phrase", ""))


_DOPPEL_EXCLUDED_MONSTERS: frozenset[str] = frozenset({
    "Doppelganger",
    "BerserkDoppelganger",
    "CrimsonGhost",
    "WickedQueenJannbrielle",
})

_DOPPEL_MORPH_PLAYER_LINES: tuple[str, ...] = (
    "METAMORPHOSIS! The Doppelganger's blackened flesh ripples like boiling oil—twisting with sickening cracks into the spitting image of {player_name}!",
    "METAMORPHOSIS! Bones snap and reknit in a heartbeat as the Doppelganger steals your own face, raising a mocking replica of your {weapon}!",
    "METAMORPHOSIS! Like a cursed mirror come to life, the fiend swells and shifts—staring back at you with your own hollow, grinning eyes!",
    "METAMORPHOSIS! A shuddering veil of black water washes over the Doppelganger, leaving an uncanny mirror-image of {player_name} standing before you!",
)

_DOPPEL_MORPH_ALLY_LINES: tuple[str, ...] = (
    "METAMORPHOSIS! With a wet, hideous wrenching of bone, the Doppelganger twists itself into a twisted mockery of {ally_name}!",
    "METAMORPHOSIS! Blackened flesh flows like molten wax—suddenly a grinning impostor wearing {ally_name}'s face lunges forward!",
    "METAMORPHOSIS! The Doppelganger's silhouette fractures and reforms into {ally_name}, taunting you in a stolen, echoing voice!",
)

_DOPPEL_MORPH_MONSTER_LINES: tuple[str, ...] = (
    "METAMORPHOSIS! The Doppelganger's body churns like tempestuous black water, swelling and hardening into the shape of {a_an} {mon_name}!",
    "METAMORPHOSIS! With a grotesque snap of cartilage and shadow, the Doppelganger morphs mid-stride into {a_an} {mon_name}!",
    "METAMORPHOSIS! Dark Quantum wyrdness ripples down its spine as its limbs warp violently into the likeness of {a_an} {mon_name}!",
    "METAMORPHOSIS! Its stolen skin sloughs into black smoke, revealing the hulking counterfeit form of {a_an} {mon_name}!",
)

_DOPPEL_PLAYER_ATTACK_LINES: tuple[str, ...] = (
    "Wearing your own grinning face, the Doppelganger mirrors your stance and slashes with a shadowy {weapon}!",
    "In a chilling echo of your own voice, your dark twin cries out and drives a phantom {weapon} straight at your ribs!",
    "Your own stolen visage sneers back at you as the Doppelganger swings a black-mist replica of your {weapon}!",
)

_DOPPEL_ALLY_ATTACK_LINES: tuple[str, ...] = (
    "Mocking {ally_name}'s battle cry, the Doppelganger surges forward in stolen skin to strike you!",
    "Wearing {ally_name}'s cold, twisted grin, the impostor lashes out with a treacherous blow!",
    "In a warped parody of {ally_name}'s fighting stance, the Doppelganger lunges savagely at you!",
)


def maybe_doppelganger_shapeshift(
    data: GameData,
    monster: MonsterInstance,
    player: PlayerState,
    rng: DiceRoller,
) -> list[LogEvent | AudioEvent | CombatFxEvent]:
    """Trigger mid-battle Doppelganger metamorphosis into the hero, an active ally, or a dungeon monster."""
    if not monster.is_doppelganger or monster.hit_points <= 0:
        return []

    is_bloodied_trigger = (
        monster.hit_points <= max(1, monster.max_hit_points // 2)
        and not monster.bloodied_shifted
    )
    if is_bloodied_trigger:
        monster.bloodied_shifted = True
    else:
        shift_chance = 0.70 if ("berserk" in monster.id.lower()) else 0.45
        if not rng.chance(shift_chance):
            return []

    # Build Option A candidate pool: Player mirror-image, active allies, & dungeon monsters up to ~current depth
    max_lvl = max(int(player.dungeon_level) + 2, int(monster.level) + 2)
    monster_candidates = [
        (mid, raw)
        for mid, raw in data.monsters.items()
        if mid not in _DOPPEL_EXCLUDED_MONSTERS and int(raw.get("level", 1)) <= max_lvl
    ]
    if not monster_candidates:
        monster_candidates = [
            (mid, raw) for mid, raw in data.monsters.items() if mid not in _DOPPEL_EXCLUDED_MONSTERS
        ]

    active_allies = [a for a in player.active_allies() if not a.retreating]
    buckets: list[tuple[str, int]] = []
    if monster.last_mimic_key != "player:hero":
        buckets.append(("player", 34))
    ally_pool = [a for a in active_allies if f"ally:{a.id}" != monster.last_mimic_key]
    if ally_pool:
        buckets.append(("ally", 24))
    mon_pool = [(mid, raw) for mid, raw in monster_candidates if f"monster:{mid}" != monster.last_mimic_key]
    if mon_pool:
        buckets.append(("monster", 42))
    if not buckets:
        return []

    total_w = sum(w for _, w in buckets)
    roll_w = rng.randint(1, total_w)
    chosen_kind = buckets[-1][0]
    acc = 0
    for bkind, bw in buckets:
        acc += bw
        if roll_w <= acc:
            chosen_kind = bkind
            break

    bloodied_prefix = (
        rng.choice(("Wounded and bleeding black ichor, ", "Snarling in desperate fury, "))
        if is_bloodied_trigger
        else ""
    )

    if chosen_kind == "player":
        wname = player.wielded_weapon.name if player.wielded_weapon is not None else "Bare Fists"
        monster.mimic_form = {"kind": "player", "id": "hero", "label": player.name}
        monster.last_mimic_key = "player:hero"
        tmpl = rng.choice(_DOPPEL_MORPH_PLAYER_LINES)
        body_msg = tmpl.format(player_name=player.name, weapon=wname)
    elif chosen_kind == "ally":
        ally = rng.choice(ally_pool)
        monster.mimic_form = {"kind": "ally", "id": ally.id, "label": ally.name}
        monster.last_mimic_key = f"ally:{ally.id}"
        tmpl = rng.choice(_DOPPEL_MORPH_ALLY_LINES)
        body_msg = tmpl.format(ally_name=ally.name)
    else:
        mid, raw = rng.choice(mon_pool)
        m_name = str(raw.get("name", mid))
        default_art = "an" if m_name[:1].lower() in ("a", "e", "i", "o", "u") else "a"
        a_an = str(raw.get("a_an") or default_art)
        monster.mimic_form = {"kind": "monster", "id": mid, "label": m_name}
        monster.last_mimic_key = f"monster:{mid}"
        tmpl = rng.choice(_DOPPEL_MORPH_MONSTER_LINES)
        body_msg = tmpl.format(a_an=a_an, mon_name=m_name)

    if bloodied_prefix and body_msg.startswith("METAMORPHOSIS! "):
        rest = body_msg[len("METAMORPHOSIS! "):]
        if rest:
            rest = rest[0].lower() + rest[1:]
        msg = f"METAMORPHOSIS! {bloodied_prefix}{rest}"
    else:
        msg = body_msg

    return [
        AudioEvent("sfx", "spell_mind", loop=False),
        LogEvent(msg, "warning"),
        CombatFxEvent("status", "monster", 0, (192, 130, 255), "MORPH!", source="monster", effect_id="mon_shapeshift"),
    ]


def monster_turn_vs_player(
    monster: MonsterInstance,
    player: PlayerState,
    rng: DiceRoller,
    *,
    data: GameData | None = None,
) -> list[LogEvent | AudioEvent | CombatFxEvent]:
    """Execute one full monster turn against the player (plus Doppelganger shapeshift, paralyze & ticks)."""
    events: list[LogEvent | AudioEvent | CombatFxEvent] = []
    if data is not None and monster.is_doppelganger:
        events.extend(maybe_doppelganger_shapeshift(data, monster, player, rng))

    # Eligible special actions on a 50% special roll (d20 > 10):
    # - Poison / Necrotic no longer require quantum_energy, so physical venomous/undead foes
    #   (Mummy, Wyvern, Wraith, Green Dragons, Morbid Assassin, Bone Behemoth) actually afflict!
    # - Dual-affliction foes (Wicked Queen, Morbid Assassin) can layer Poison AND Necrosis independently.
    # - Bosses with both afflictions and Quantum spells can weave both instead of dead-coding Quantum attacks.
    was_poisoned = player.poisoned
    was_necrotic = player.necrotic
    specials: list[str] = []
    if monster.can_poison and not player.poisoned:
        specials.append("poison")
    if monster.necrotic and not player.necrotic:
        specials.append("necrotic")
    if monster.quantum_energy and monster.quantum_attacks:
        specials.append("quantum")

    if specials and rng.d20() > 10:
        pick = specials[0] if len(specials) == 1 else rng.choice(specials)
        if pick == "poison":
            events.extend(_monster_poison_attack(monster, player, rng))
        elif pick == "necrotic":
            events.extend(_monster_necrotic_attack(monster, player, rng))
        else:
            events.extend(_monster_quantum_attack(monster, player, rng))
    else:
        events.extend(_monster_melee_attack(monster, player, rng, data=data))

    # End-of-turn ticks (regen -> buffs -> poison -> necrotic).
    # Do not tick or expire a freshly applied affliction on the exact same monster turn;
    # the hero must get their turn to react with Quantum Purify, Antidote, or Elixir first.
    for cat, msg in player.apply_end_of_turn_ticks(
        skip_poison=(not was_poisoned and player.poisoned),
        skip_necrotic=(not was_necrotic and player.necrotic),
    ):
        events.append(LogEvent(msg, cat))

    # Paralyze follow-up if player is still standing
    if player.hit_points > 0 and monster.can_paralyze:
        events.extend(_monster_paralyze(monster, player, rng))

    if monster.webbed_turns > 0:
        monster.webbed_turns = max(0, monster.webbed_turns - 1)

    return events


def pick_monster_attack_sfx(
    phrase: str,
    *,
    is_quantum: bool = False,
    monster_id: str = "",
    monster_name: str = "",
) -> str:
    """Select the most fitting grimdark foley SFX for a monster's attack phrase."""
    p = (phrase or "").lower()
    who = f"{monster_id} {monster_name}".lower()
    is_cultist = ("cult" in who) or ("fanatic" in who)
    if any(k in p for k in ("machine gun", "machine-gun", "belt-fed", "muzzle flash", "hail of lead", "hot brass")):
        return "monster_machine_gun"
    if any(k in p for k in ("lightning", "shock", "thunder", "bolt", "electric")):
        return "monster_lightning"
    if any(k in p for k in ("ice", "cold", "frost", "freez")):
        return "monster_ice"
    if any(k in p for k in ("acid", "slime", "ooze", "sting", "venom", "poison")):
        return "monster_acid"
    if any(k in p for k in ("fire", "flame", "burn", "scorch", "breath")):
        return "monster_fire"
    if any(k in p for k in ("necrot", "drain", "wither", "soul", "rot")):
        return "status_necrotic"
    if is_cultist and ("crying out" in p or any(k in p for k in ("scream", "shriek", "wail", "howl"))):
        return "cultist_shriek"
    if any(k in p for k in ("scream", "shriek", "wail", "howl", "gaze")):
        return "monster_shriek"
    if any(k in p for k in ("tail", "whip", "tentacle", "lash")):
        return "monster_tail"
    if any(k in p for k in ("bite", "fang", "teeth", "tooth", "jaw", "chomp")):
        return "monster_bite"
    if any(k in p for k in ("claw", "talon", "rake", "scratch", "rend", "slash")):
        return "monster_claw"
    if any(k in p for k in ("sword", "axe", "blade", "dagger", "spear", "halberd", "scythe")):
        return "monster_weapon"
    return "quantum_zap" if is_quantum else "monster_hit"


def pick_monster_encounter_sfx(monster: MonsterInstance) -> str:
    """Choose a unique, thematic grimdark encounter SFX for any monster type."""
    key = f"{monster.id} {monster.display_name}".lower()
    if "machinegunn" in key or "machine gunn" in key:
        return "enc_machine_gunn"
    if "darkdwarf" in key or "dark dwarf" in key or "dwarf" in key:
        return "enc_dark_dwarf"
    if "jannbrielle" in key or monster.boss_kind == "queen":
        return "enc_queen"
    if any(k in key for k in ("bolt", "chaos")):
        return "enc_electric"
    if any(k in key for k in ("dragon", "wyvern", "leviathan", "gojira", "reptoranicus")):
        return "enc_dragon"
    if any(k in key for k in ("skeleton", "skeletal")):
        return "enc_skeleton"
    if any(k in key for k in ("ghost", "specter", "spectre", "wraith", "shadow")):
        return "enc_ghost"
    if any(k in key for k in ("widow", "wasp", "stalker", "spider")):
        return "enc_spider"
    if any(k in key for k in ("ghoul", "zombie", "mummy", "corpse", "necrophag", "morbid", "apocryphage")):
        return "enc_ghoul"
    if "orc" in key:
        return "enc_orc"
    if "gnoll" in key:
        return "enc_gnoll"
    if "kobold" in key:
        return "enc_kobold"
    if any(k in key for k in ("hobgoblin", "bugbear", "troglodyte", "minotaur")):
        return "enc_brute"
    if any(k in key for k in ("goblin", "harpy")):
        return "enc_goblin"
    if any(k in key for k in ("giant", "ogre", "troll", "cyclops", "gargoyle")):
        return "enc_giant"
    if any(k in key for k in ("manipulator", "quantum")):
        return "enc_arcane"
    if monster.undead:
        return "enc_ghoul"
    return "enc_cultist"


def _monster_prose_ref(monster_name: str, *, capitalize: bool = False) -> str:
    """Format a monster name cleanly in English prose without awkward proper-noun 'the'."""
    nm = (monster_name or "foe").strip()
    low = nm.lower()
    if low.startswith(("the ", "a ", "an ")):
        return (nm[0].upper() + nm[1:]) if capitalize else nm
    is_proper_named = (
        " the " in low
        or " of " in low
        or low.startswith(("queen ", "king ", "lord ", "lady ", "baron ", "sir ", "deaf one"))
        or low in {"gojira", "leviathan", "reptoranicus", "machine gunn", "pee-wee", "apocryphage", "necrophagist"}
    )
    if is_proper_named:
        return nm
    return f"The {nm}" if capitalize else f"the {nm}"


def pick_player_defense_feedback(
    player: PlayerState,
    monster_name: str,
    *,
    total: int,
    absorbed: bool = False,
    nat1: bool = False,
) -> tuple[str, str, str]:
    """Select material-accurate SFX, prose, and floating label for the player's equipped gear.

    Differentiates wooden Buckler vs steel Kite/Tower Shield vs weapon parry (no shield)
    vs Padded / Leather / Studded / Scale / Half-Plate / Full-Plate armor deflections.
    """
    ac = player.armor_class
    shield_id = (player.shield.id or "").lower()
    shield_name = player.shield.name
    has_shield = (
        (not player.wielded_weapon.two_handed)
        and player.shield.ac > 0
        and "noshield" not in shield_id
        and shield_name != "No Shield"
    )
    is_wood_shield = has_shield and ("buckler" in shield_id or "buckler" in shield_name.lower())

    armor_id = (player.armor.id or "").lower()
    armor_name = player.armor.name
    is_metal_armor = any(k in armor_id for k in ("scale", "halfplate", "fullplate", "plate", "chain"))
    is_leather_armor = (not is_metal_armor) and any(k in armor_id for k in ("leather", "studded"))

    weapon_name = player.wielded_weapon.name
    is_unarmed = (player.wielded_weapon.id == "BareFists" or weapon_name == "Bare Fists")
    m_cap = _monster_prose_ref(monster_name, capitalize=True)
    m_low = _monster_prose_ref(monster_name, capitalize=False)

    # 1. Blow hit AC, but armor absorbed 0-damage impact
    if absorbed:
        if is_metal_armor:
            return ("armor_metal", f"{m_cap} strikes, but your {armor_name} deflects the blow!", "DEFLECTED")
        if is_leather_armor:
            return ("armor_leather", f"{m_cap} strikes, but your {armor_name} absorbs the blow!", "ABSORBED")
        return ("armor_padded", f"{m_cap} strikes, but your {armor_name} cushions the blow!", "ABSORBED")

    # 2. Monster rolled a natural 1 awkward lunge -> active block/parry with shield, weapon, or nimble dodge
    if nat1:
        if is_wood_shield:
            return ("block_shield_wood", f"{m_cap} lunges awkwardly (nat 1) and you turn it aside with your {shield_name}.", "BLOCKED")
        if has_shield:
            return ("block_shield_metal", f"{m_cap} lunges awkwardly (nat 1) and you block cleanly with your {shield_name}.", "BLOCKED")
        if is_unarmed:
            return ("sword_miss", f"{m_cap} lunges awkwardly (nat 1) and you slip cleanly aside.", "DODGED")
        return ("block_sword", f"{m_cap} lunges awkwardly (nat 1) and you parry easily with your {weapon_name}.", "PARRIED")

    # 3. On-target swing (10 <= total < AC) stopped by shield band, armor band, weapon parry, or dodge
    if has_shield and total >= (ac - player.shield.ac):
        if is_wood_shield:
            return ("block_shield_wood", f"You block {m_low}'s blow with your {shield_name} ({total} vs AC {ac})!", "BLOCKED")
        return ("block_shield_metal", f"{m_cap}'s strike clangs off your {shield_name} ({total} vs AC {ac})!", "BLOCKED")

    if (is_metal_armor or is_leather_armor) and total >= (10 + max(0, player.dexterity_modifier)):
        if is_metal_armor:
            return ("armor_metal", f"{m_cap}'s strike scrapes harmlessly off your {armor_name} ({total} vs AC {ac})!", "DEFLECTED")
        return ("armor_leather", f"{m_cap}'s blow glances off your {armor_name} ({total} vs AC {ac})!", "DEFLECTED")

    if has_shield:
        if is_wood_shield:
            return ("block_shield_wood", f"You turn aside {m_low}'s blow with your {shield_name} ({total} vs AC {ac})!", "BLOCKED")
        return ("block_shield_metal", f"You block {m_low}'s blow with your {shield_name} ({total} vs AC {ac})!", "BLOCKED")

    if "padded" in armor_id and total >= (ac - 1):
        return ("armor_padded", f"Your {armor_name} cushions {m_low}'s glancing blow ({total} vs AC {ac})!", "ABSORBED")

    if is_unarmed:
        return ("sword_miss", f"You duck aside from {m_low}'s strike ({total} vs AC {ac})!", "DODGED")

    return ("block_sword", f"You parry {m_low}'s strike with your {weapon_name} ({total} vs AC {ac})!", "PARRIED")


def pick_monster_defense_feedback(monster: MonsterInstance, *, total: int) -> tuple[str, str, str]:
    """Select canon-accurate defense SFX, prose, and floating label when a monster turns aside a blow."""
    key = f"{monster.id} {monster.name} {monster.display_name}".lower()
    intro = (monster.introduction or "").lower()
    m = monster.display_name
    ac = monster.armor_class

    # 1. Living stone (Gargoyle)
    if "gargoyle" in key or " statue " in f" {intro} " or " statue." in intro or " statue," in intro:
        return ("block_stone", f"Sparks fly as your strike rebounds off the {m}'s stone hide ({total} vs AC {ac})!", "DEFLECTED")

    # 2. Hard insectoid / arachnid carapace (Widow, Queen Wasp)
    if any(k in key for k in ("wasp", "widow", "spider")) or any(k in intro for k in ("carapace", "chitin")):
        return ("block_chitin", f"Your blow clacks off the {m}'s hard carapace ({total} vs AC {ac})!", "DEFLECTED")

    # 3. Armored scales & reptilian hides (Dragons, Wyvern, Leviathan, Gojira, Kobolds, Troglodyte, Reptoranicus, Trolls)
    if (
        any(k in key for k in ("dragon", "wyvern", "leviathan", "gojira", "kobold", "troglodyte", "reptoranicus", "troll"))
        or any(k in intro for k in ("armored scales", "scaly", "jagged scales", "reptilian", "lizard-like"))
    ):
        return ("block_scales", f"Your blow scrapes harshly across the {m}'s tough scales ({total} vs AC {ac})!", "DEFLECTED")

    # 4. Incorporeal / spectral / shifting forms (Shadow, Specter, Wraith, Crimson Ghost, Morbid King, Doppelgangers)
    if (
        any(k in key for k in ("shadow", "specter", "spectre", "wraith", "crimson ghost", "crimsonghost", "morbid king", "morbidking", "wrathful", "doppelganger"))
        or any(k in intro for k in ("without form", "black mist", "absorbing all ambient light"))
    ):
        return ("block_ethereal", f"Your weapon shears through the {m}'s shadowy form ({total} vs AC {ac})!", "PHASED")

    # 5. Quantum / arcane wards (Manipulators, Mentor, Quantum Master, Cultists, Apocryphage, Chaos Monster, Wicked Queen)
    if (
        any(k in key for k in ("manipulator", "mentor", "quantum master", "quantummaster", "cult", "apocryphage", "chaos", "jannbrielle", "wicked queen"))
        or "schooled in the wyrd arts" in intro
    ):
        return ("block_arcane", f"A shimmer of Quantum Wyrdness turns your strike aside ({total} vs AC {ac})!", "WARDED")

    # 6. Heavy metal armor (Hobgoblins, Dark Dwarves, Knights/Defenders/Vastators, Bolt Throwers, Fire/Frost Giants, Diamond Kings, Skeleton King)
    if (
        any(k in key for k in ("hobgoblin", "dark dwarf", "darkdwarf", "knight", "defender", "vastator", "bolt thrower", "boltthrower", "fire giant", "firegiant", "frost giant", "frostgiant", "diamond king", "diamondking", "skeleton king", "skeletonking"))
        or any(k in intro for k in ("heavy armor", "gleaming armor", "plate armor"))
    ):
        return ("armor_metal", f"Your strike clangs off the {m}'s heavy armor ({total} vs AC {ac})!", "ARMOR")

    # 7. Armed warriors / skirmishers parrying with blade or weapon (Orc, Goblin, Gnoll, Bugbear, Dark Elf, Assassin, Corpsegrinder, Skeleton, Minotaur)
    if (
        any(k in key for k in ("orc", "goblin", "gnoll", "bugbear", "dark elf", "darkelf", "assassin", "corpsegrinder", "corpse grinder", "skeleton", "skeletal", "stalker", "minotaur"))
        or "weaponry" in intro
    ):
        return ("block_sword", f"The {m} parries your strike with its weapon ({total} vs AC {ac})!", "PARRIED")

    # 8. Thick brutal hide / leathery undead flesh (Ogre, Half-Ogre, Hill Giant, Cyclops, Behemoth, Harpy, Ghoul, Zombie, Mummy, Necrophagist)
    return ("armor_leather", f"Your blow glances off the {m}'s tough hide ({total} vs AC {ac})!", "DEFLECTED")


def classify_monster_attack_anim(phrase: str, *, is_quantum: bool = False) -> str:
    """Classify any of Sauengard's 505 monster attack phrases into a visual animation family.

    Wave 1 physical melee families:
      - `mon_tail`   : tails, whips, tentacles, stingers
      - `mon_bite`   : bites, fangs, jaws, teeth, beaks, mandibles
      - `mon_claw`   : claws, talons, rakes, rends
      - `mon_slam`   : slams, fists, crushes, stomps, gores, horns, clubs, maces, hammers
      - `mon_thrust` : spears, javelins, pikes, daggers, stabs, thrusts
      - `mon_chop`   : axes, cleavers, halberds, scythes, heavy cleaves
      - `mon_slash`  : swords, blades, scimitars, glaives, generic physical strikes
    Wave 2 ranged, elemental breath, arcane & spectral families:
      - `mon_breath_fire`  : fire cones, columns of flames, wyrd flames, scorching blasts
      - `mon_breath_frost` : ice storms, frigid wind, hail, frost breath
      - `mon_breath_acid`  : acid blasts, caustic sprays
      - `mon_lightning`    : electrical breath, arcing lightning, arcflash chains/bolts
      - `mon_spectral`     : phase-shifts, cold ghostly embraces, draining energies, nightmares
      - `mon_quantum`      : dark Quantum torrents, walls, blasts, maelstroms
      - `mon_ranged`       : hurled rocks/boulders, thrown projectiles, acrid powder, arrows/bolts
    """
    import re

    p = (phrase or "").lower()

    # 0. Bespoke anachronistic ballistic bursts & spinning tail sweeps (checked before elemental keywords)
    if any(k in p for k in ("machine gun", "machine-gun", "belt-fed", "muzzle flash", "hail of lead", "hot brass")):
        return "mon_machine_gun"
    if "tail" in p and any(k in p for k in ("spins around", "whirls around", "spinning tail")):
        return "mon_tail_spin"

    # 1. Elemental breath, lightning & arcane/spectral assaults (can appear in both `quantum_attacks` and dragon/boss `attacks`)
    if re.search(r"\b(?:cone of fire|column of hot flames|flames?|fire|scorch\w*|smoulder\w*|inferno)\b", p):
        return "mon_breath_fire"
    if re.search(r"\b(?:ice|frost|frigid|hail|blizzard)\b", p):
        return "mon_breath_frost"
    if re.search(r"\b(?:acid|foul innards|corrosive|caustic)\b", p):
        return "mon_breath_acid"
    if re.search(r"\b(?:electrical|electric\w*|arcflash|thunder\w*|shock\w*)\b", p) or (
        "lightning" in p and "lightning speed" not in p
    ):
        return "mon_lightning"
    if re.search(r"\b(?:phase-?shift\w*|drain\w*|spectral|ghostly|immaterial|wicked energies|cold,\s*dreadful|dark energies|nightmarish|wither\w*|soul)\b", p):
        return "mon_spectral"
    if is_quantum or re.search(r"\b(?:quantum|maelstrom)\b", p):
        return "mon_quantum"

    # 2. Ranged & thrown projectiles (excluding melee 'sling to bludgeon' and 'darts forward')
    if "bludgeon" not in p and re.search(
        r"\b(?:hurl\w*|throws?\s+(?:a|an)\b|projectile\w*|acrid powder|arrow\w*|crossbow\w*|bow)\b",
        p,
    ):
        return "mon_ranged"

    # 3. Physical melee families (Wave 1)
    if re.search(r"\b(?:tail\w*|whip\w*|tentacle\w*|lash(?:es|ed|ing)?|stinger\w*)\b", p):
        return "mon_tail"
    if re.search(r"\b(?:bit(?:e|es|ing|ten)|fang\w*|teeth|tooth|jaw\w*|gnaw\w*|chomp\w*|maw\w*|beak\w*|sting(?:s|ing)?|mandible\w*|sink(?:s|ing)?)\b", p):
        return "mon_bite"
    if re.search(r"\b(?:claw\w*|talon\w*|rak(?:e|es|ing)|rend\w*|rip(?:s|ping)?|tear(?:s|ing)?|scratch\w*|swip(?:e|es|ing))\b", p):
        return "mon_claw"
    if re.search(r"\b(?:slam\w*|bash\w*|crush\w*|stomp\w*|fist\w*|punch\w*|gor(?:e|es|ing)|horn\w*|charg(?:e|es|ing)|ram(?:s|ming)?|trampl\w*|smash\w*|pound\w*|kick\w*|headbutt\w*|bludgeon\w*|club\w*|mace\w*|hammer\w*|boulder\w*)\b", p):
        return "mon_slam"
    if re.search(r"\b(?:spear\w*|javelin\w*|pike\w*|stab\w*|thrust\w*|pierc\w*|dagger\w*|lance\w*|impal\w*)\b", p):
        return "mon_thrust"
    if re.search(r"\b(?:axe\w*|battleaxe\w*|greataxe\w*|cleaver\w*|halberd\w*|scythe\w*|chop\w*|cleav\w*)\b", p):
        return "mon_chop"
    return "mon_slash"


def _monster_melee_attack(
    monster: MonsterInstance,
    player: PlayerState,
    rng: DiceRoller,
    *,
    data: GameData | None = None,
) -> list[LogEvent | AudioEvent | CombatFxEvent]:
    """Resolve one physical monster melee strike against the player's AC (including Doppelganger mimic prose)."""
    events: list[LogEvent | AudioEvent | CombatFxEvent] = []
    atk_bonus, phrase = _pick_attack_slot(monster.attacks, rng)
    mimic = monster.mimic_form if monster.is_doppelganger else None
    mimic_to_hit_bonus = 0
    override_sfx: str | None = None

    # While disguised, always match the attack prose 100% to the stolen form currently shown on screen
    if mimic is not None:
        mkind = str(mimic.get("kind", ""))
        mlabel = str(mimic.get("label", ""))
        mid = str(mimic.get("id", ""))
        if mkind == "player":
            mimic_to_hit_bonus = 1
            wname = player.wielded_weapon.name if player.wielded_weapon is not None else "Bare Fists"
            phrase = rng.choice(_DOPPEL_PLAYER_ATTACK_LINES).format(weapon=wname)
            override_sfx = "fist_hit" if wname.lower() in ("bare fists", "fists") else "sword_hit"
        elif mkind == "ally":
            mimic_to_hit_bonus = 1
            phrase = rng.choice(_DOPPEL_ALLY_ATTACK_LINES).format(ally_name=mlabel)
        elif mkind == "monster":
            m_phrase = ""
            if data is not None and mid in data.monsters:
                m_atks = [
                    str(slot.get("phrase", "")).strip()
                    for slot in (data.monsters[mid].get("attacks") or [])
                    if str(slot.get("phrase", "")).strip()
                ]
                if m_atks:
                    m_phrase = rng.choice(m_atks)
            if m_phrase:
                phrase = f"In the stolen guise of {mlabel}: {m_phrase}"
            else:
                phrase = f"In the stolen guise of {mlabel}, the Doppelganger lunges savagely at you!"

    anim_id = classify_monster_attack_anim(phrase, is_quantum=False)
    roll = rng.d20()
    if roll == 1:
        # Natural 1 always misses cleanly and triggers a player parry/block/deflect cue
        def_sfx, def_msg, def_lbl = pick_player_defense_feedback(player, monster.display_name, total=1, nat1=True)
        def_eff = "shield_block" if ("shield" in def_sfx) else ("parry" if "sword" in def_sfx else "armor_absorb")
        events.append(AudioEvent("sfx", def_sfx, loop=False))
        events.append(LogEvent(def_msg, "combat"))
        events.append(CombatFxEvent("miss", "player", 0, (195, 208, 225), def_lbl, source="monster", effect_id=f"{def_eff}:{anim_id}"))
        return events

    total = roll + monster.dexterity_modifier + monster.to_hit_bonus + monster.evil_bonus + mimic_to_hit_bonus
    # Critical hit on natural 20 or overwhelming beat of player AC by 12+ (doubles rolled hit dice)
    is_crit = (roll == 20) or ((total - player.armor_class) >= 12)
    crit = 2 if is_crit else 1

    if total >= player.armor_class:
        dmg_roll = rng.roll(monster.number_of_hd * crit, monster.hit_dice)
        dmg = round(dmg_roll + monster.strength_modifier + atk_bonus + monster.weapon_bonus)
        if roll == 20 and dmg < 1:
            dmg = 1
        if dmg > 0:
            player.hit_points -= dmg
            crit_txt = "CRITICAL HIT! " if is_crit else ""
            atk_sfx = override_sfx or pick_monster_attack_sfx(
                phrase, is_quantum=False, monster_id=monster.id, monster_name=monster.name
            )
            events.append(AudioEvent("sfx", atk_sfx, loop=False))
            if phrase:
                events.append(LogEvent(phrase, "combat"))
            events.append(LogEvent(f"{crit_txt}{monster.cap_named_ref} hits ({total} vs AC {player.armor_class}) for {dmg} damage!", "damage"))
            events.append(CombatFxEvent("crit" if is_crit else "damage", "player", dmg, (220, 50, 50), f"-{dmg}", source="monster", effect_id=anim_id))
            # Gentle Diablo 1 defensive gear wear on landed blows (armor/active shield/boots)
            active_def = (player.armor, player.boots) if player.wielded_weapon.two_handed else (player.armor, player.shield, player.boots)
            def_gear = [it for it in active_def if it.is_repairable]
            if def_gear:
                wear_ev = _maybe_wear_item(rng.choice(def_gear), rng, chance_denom=4)
                if wear_ev is not None:
                    events.append(wear_ev)
        else:
            def_sfx, def_msg, def_lbl = pick_player_defense_feedback(player, monster.display_name, total=total, absorbed=True)
            def_eff = "shield_block" if ("shield" in def_sfx) else "armor_absorb"
            events.append(AudioEvent("sfx", def_sfx, loop=False))
            events.append(LogEvent(def_msg, "combat"))
            events.append(CombatFxEvent("miss", "player", 0, (195, 208, 225), def_lbl, source="monster", effect_id=f"{def_eff}:{anim_id}"))
    else:
        if total >= 10:
            # Close miss (>= 10): armor, shield, or blade turned the blow aside
            def_sfx, def_msg, def_lbl = pick_player_defense_feedback(player, monster.display_name, total=total)
            def_eff = "shield_block" if ("shield" in def_sfx) else ("parry" if "sword" in def_sfx else "armor_absorb")
            events.append(AudioEvent("sfx", def_sfx, loop=False))
            events.append(LogEvent(def_msg, "combat"))
            events.append(CombatFxEvent("miss", "player", 0, (195, 208, 225), def_lbl, source="monster", effect_id=f"{def_eff}:{anim_id}"))
        else:
            events.append(AudioEvent("sfx", "sword_miss", loop=False))
            events.append(LogEvent(f"{monster.cap_named_ref} misses you ({total} vs AC {player.armor_class}).", "combat"))
            events.append(CombatFxEvent("miss", "player", 0, (170, 170, 180), "MISS", source="monster", effect_id=f"melee_miss:{anim_id}"))
    return events


def _monster_quantum_attack(monster: MonsterInstance, player: PlayerState, rng: DiceRoller) -> list[LogEvent | AudioEvent | CombatFxEvent]:
    """Resolve an enemy Quantum energy assault contested by the player's WIS + Protection bonuses."""
    events: list[LogEvent | AudioEvent | CombatFxEvent] = []
    atk_bonus, phrase = _pick_attack_slot(monster.quantum_attacks or monster.attacks, rng)
    anim_id = classify_monster_attack_anim(phrase, is_quantum=True)
    roll = rng.d20()
    if roll == 1:
        events.append(LogEvent(f"{monster.cap_named_ref}'s Quantum assault fails miserably (nat 1)!", "quantum"))
        events.append(CombatFxEvent("miss", "player", 0, (175, 145, 225), "FIZZLED", source="monster", effect_id=f"resist:{anim_id}"))
        return events

    crit = 2 if roll == 20 else 1
    m_total = roll + monster.wisdom_modifier + monster.evil_bonus
    p_total = rng.d20() + player.wisdom_modifier + player.ring_of_prot.protect + player.protection_effect_value

    if m_total >= p_total:
        dmg_roll = rng.roll(monster.number_of_hd * crit, monster.hit_dice)
        dmg = round(dmg_roll + monster.wisdom_modifier + atk_bonus)
        if dmg > 0:
            player.hit_points -= dmg
            events.append(
                AudioEvent(
                    "sfx",
                    pick_monster_attack_sfx(
                        phrase, is_quantum=True, monster_id=monster.id, monster_name=monster.name
                    ),
                    loop=False,
                )
            )
            if phrase:
                events.append(LogEvent(phrase, "quantum"))
            crit_txt = "CRITICAL! " if crit == 2 else ""
            events.append(LogEvent(f"{crit_txt}Quantum Energy tears into you ({m_total} vs {p_total}) for {dmg} damage!", "damage"))
            events.append(CombatFxEvent("crit" if crit == 2 else "damage", "player", dmg, (180, 70, 230), f"-{dmg}", source="monster", effect_id=anim_id))
        else:
            events.append(LogEvent(f"You dodge {monster.named_ref}'s Quantum assault!", "combat"))
            events.append(CombatFxEvent("miss", "player", 0, (180, 155, 230), "DODGED", source="monster", effect_id=f"resist:{anim_id}"))
    else:
        events.append(LogEvent(f"You resist {monster.named_ref}'s Quantum Energy ({p_total} vs {m_total}).", "quantum"))
        events.append(CombatFxEvent("miss", "player", 0, (185, 155, 235), "RESISTED", source="monster", effect_id=f"resist:{anim_id}"))
    return events


def _monster_poison_attack(monster: MonsterInstance, player: PlayerState, rng: DiceRoller) -> list[LogEvent | AudioEvent | CombatFxEvent]:
    """Attempt to inflict recurring poison damage + -2 To-Hit (monster INT vs player CON save)."""
    events: list[LogEvent | AudioEvent | CombatFxEvent] = []
    if monster.poison_phrase:
        events.append(LogEvent(monster.poison_phrase, "status"))
    roll = rng.d20()
    if roll == 1:
        events.append(AudioEvent("sfx", "sword_miss", loop=False))
        events.append(LogEvent(f"You easily dodge {monster.named_ref}'s poison!", "combat"))
        events.append(CombatFxEvent("miss", "player", 0, (130, 200, 110), "DODGED", source="monster", effect_id="resist:mon_poison"))
        return events

    crit = 2 if roll == 20 else 1
    m_total = roll + monster.intelligence_modifier
    p_total = rng.d20() + player.constitution_modifier
    if roll == 20 or m_total >= p_total:
        ward_msg = player.consume_masque_ward("venom")
        if ward_msg is not None:
            events.append(AudioEvent("sfx", "poe_masque_ward", loop=False))
            events.append(LogEvent(ward_msg, "lore"))
            events.append(CombatFxEvent("miss", "player", 0, (218, 62, 78), "MASQUE WARD", source="player", effect_id="resist:masque"))
        else:
            player.apply_poison(monster.dot_multiplier * crit, monster.dot_turns)
            p_dmg = player.effective_poison_dmg()
            p_rem = player.effective_poison_remaining()
            events.append(AudioEvent("sfx", "status_poison", loop=False))
            events.append(
                LogEvent(
                    f"YOU ARE POISONED! Venom bites deep (-{p_dmg} HP/turn for {p_rem}t, -2 To-Hit)!",
                    "status",
                )
            )
            events.append(CombatFxEvent("status", "player", 0, (110, 210, 80), "POISONED", source="monster", effect_id="mon_poison"))
    else:
        events.append(AudioEvent("sfx", "sword_miss", loop=False))
        events.append(LogEvent(f"You resist {monster.named_ref}'s poison ({p_total} vs {m_total})!", "combat"))
        events.append(CombatFxEvent("miss", "player", 0, (130, 200, 110), "RESISTED", source="monster", effect_id="resist:mon_poison"))
    return events


def _monster_necrotic_attack(monster: MonsterInstance, player: PlayerState, rng: DiceRoller) -> list[LogEvent | AudioEvent | CombatFxEvent]:
    """Attempt to inflict recurring necrotic rot + healing halving & regen suppression (monster WIS vs player CON save)."""
    events: list[LogEvent | AudioEvent | CombatFxEvent] = []
    if monster.necrotic_phrase:
        events.append(LogEvent(monster.necrotic_phrase, "status"))
    roll = rng.d20()
    if roll == 1:
        events.append(AudioEvent("sfx", "spell_fail", loop=False))
        events.append(LogEvent(f"You evade {monster.named_ref}'s necrotic mist!", "combat"))
        events.append(CombatFxEvent("miss", "player", 0, (165, 115, 205), "EVADED", source="monster", effect_id="resist:mon_necrotic"))
        return events

    crit = 2 if roll == 20 else 1
    m_total = roll + monster.wisdom_modifier
    p_total = rng.d20() + player.constitution_modifier
    if roll == 20 or m_total >= p_total:
        ward_msg = player.consume_masque_ward("necrotic pestilence")
        if ward_msg is not None:
            events.append(AudioEvent("sfx", "poe_masque_ward", loop=False))
            events.append(LogEvent(ward_msg, "lore"))
            events.append(CombatFxEvent("miss", "player", 0, (218, 62, 78), "MASQUE WARD", source="player", effect_id="resist:masque"))
        else:
            player.apply_necrosis(monster.dot_multiplier * crit, monster.dot_turns)
            n_dmg = player.effective_necrotic_dmg()
            n_rem = player.effective_necrotic_remaining()
            events.append(AudioEvent("sfx", "status_necrotic", loop=False))
            events.append(
                LogEvent(
                    f"YOU ARE NECROTIC! Necrotic rot seeps into your flesh (-{n_dmg} HP/turn for {n_rem}t, healing halved & regen suppressed)!",
                    "status",
                )
            )
            events.append(CombatFxEvent("status", "player", 0, (165, 90, 210), "NECROTIC", source="monster", effect_id="mon_necrotic"))
    else:
        events.append(AudioEvent("sfx", "spell_fail", loop=False))
        events.append(LogEvent(f"You ward off {monster.named_ref}'s necrotic rot ({p_total} vs {m_total})!", "combat"))
        events.append(CombatFxEvent("miss", "player", 0, (165, 115, 205), "WARDED", source="monster", effect_id="resist:mon_necrotic"))
    return events


def _monster_paralyze(monster: MonsterInstance, player: PlayerState, rng: DiceRoller) -> list[LogEvent | AudioEvent | CombatFxEvent]:
    """Roll for enemy paralysis; if failed, the monster lands an unblocked paralyzed blow."""
    events: list[LogEvent | AudioEvent | CombatFxEvent] = []
    if rng.d20() < 14:
        return events
    if getattr(player, "has_cyclotrode_shard", False):
        if monster.paralyze_phrase:
            events.append(LogEvent(monster.paralyze_phrase, "status"))
        events.append(LogEvent("The Cyclotrode Shard hums sharply at your belt — you shrug off the paralyzing shock!", "quantum"))
        events.append(CombatFxEvent("miss", "player", 0, (240, 108, 128), "SHARD IMMUNE", source="monster", effect_id="resist:mon_paralyze"))
        return events
    if monster.paralyze_phrase:
        events.append(LogEvent(monster.paralyze_phrase, "status"))
    m_total = rng.d20() + monster.wisdom_modifier
    p_total = rng.d20() + player.constitution_modifier + player.ring_of_prot.protect + player.protection_effect_value
    if m_total >= p_total:
        events.append(AudioEvent("sfx", "status_paralyze", loop=False))
        events.append(LogEvent("YOU ARE PARALYZED!", "warning"))
        events.append(CombatFxEvent("status", "player", 0, (225, 198, 255), "PARALYZED!", source="monster", effect_id="mon_paralyze"))
        if monster.paralyze_free_attack_phrase:
            events.append(LogEvent(monster.paralyze_free_attack_phrase, "combat"))
        free_anim = classify_monster_attack_anim(monster.paralyze_free_attack_phrase, is_quantum=False)
        free_dice = max(1, int(round(monster.number_of_hd * 1.25)))
        for _ in range(monster.paralyze_turns):
            dmg = rng.roll(free_dice, monster.hit_dice) - (player.ring_of_prot.protect + player.protection_effect_value)
            if dmg < 1:
                dmg = max(1, monster.level)
            player.hit_points -= dmg
            events.append(
                AudioEvent(
                    "sfx",
                    pick_monster_attack_sfx(
                        monster.paralyze_free_attack_phrase,
                        is_quantum=False,
                        monster_id=monster.id,
                        monster_name=monster.name,
                    ),
                    loop=False,
                )
            )
            events.append(LogEvent(f"While paralyzed, you suffer {dmg} brutal damage!", "damage"))
            events.append(CombatFxEvent("crit", "player", dmg, (220, 45, 75), f"PARALYZED -{dmg}", source="monster", effect_id=free_anim))
        if player.hit_points > 0:
            events.append(LogEvent("You fight through the numbness and regain your faculties.", "info"))
    else:
        events.append(LogEvent(f"You break free from {monster.named_ref}'s paralyzing grip!", "combat"))
    return events


def monster_turn_vs_allies(
    monster: MonsterInstance,
    player: PlayerState,
    rng: DiceRoller,
) -> list[LogEvent | AudioEvent | CombatFxEvent]:
    """If the monster has multi-attack, let it strike active non-retreating allies."""
    events: list[LogEvent | AudioEvent | CombatFxEvent] = []
    standing = [a for a in player.active_allies() if not a.retreating]
    if not standing:
        return events

    if monster.multi_attack:
        targets = standing
    elif monster.lesser_multi_attack:
        targets = [rng.choice(standing)]
    else:
        return events

    for ally in targets:
        if monster.quantum_energy and rng.d20() > 10:
            atk_bonus, phrase = _pick_attack_slot(monster.quantum_attacks or monster.attacks, rng)
            roll = rng.d20()
            m_tot = roll + monster.wisdom_modifier + monster.evil_bonus
            a_tot = rng.d20() + ally.wisdom_modifier + ally.protect
            if roll != 1 and m_tot >= a_tot:
                crit = 2 if roll == 20 else 1
                dmg = max(0, round(rng.roll(monster.number_of_hd * crit, monster.hit_dice) + monster.wisdom_modifier + atk_bonus))
                ally.hit_points -= dmg
                events.append(
                    AudioEvent(
                        "sfx",
                        pick_monster_attack_sfx(
                            phrase, is_quantum=True, monster_id=monster.id, monster_name=monster.name
                        ),
                        loop=False,
                    )
                )
                events.append(LogEvent(f"{monster.cap_named_ref} blasts {ally.name} with Quantum Energy for {dmg} damage!", "combat"))
                events.append(
                    CombatFxEvent(
                        "crit" if crit > 1 else "damage",
                        f"ally:{ally.id}",
                        dmg,
                        (210, 125, 255),
                        f"-{dmg}",
                        source="monster",
                        effect_id=classify_monster_attack_anim(phrase, is_quantum=True),
                    )
                )
        else:
            atk_bonus, phrase = _pick_attack_slot(monster.attacks, rng)
            roll = rng.d20()
            m_tot = roll + monster.dexterity_modifier + monster.to_hit_bonus + monster.evil_bonus
            if roll != 1 and m_tot >= ally.armor_class:
                crit = 2 if (roll == 20 or (m_tot - ally.armor_class) >= 10) else 1
                dmg = max(1 if roll == 20 else 0, round(rng.roll(monster.number_of_hd * crit, monster.hit_dice) + monster.strength_modifier + atk_bonus + monster.weapon_bonus))
                ally.hit_points -= dmg
                events.append(
                    AudioEvent(
                        "sfx",
                        pick_monster_attack_sfx(
                            phrase, is_quantum=False, monster_id=monster.id, monster_name=monster.name
                        ),
                        loop=False,
                    )
                )
                events.append(LogEvent(f"{monster.cap_named_ref} strikes {ally.name} for {dmg} damage!", "combat"))
                events.append(
                    CombatFxEvent(
                        "crit" if crit > 1 else "damage",
                        f"ally:{ally.id}",
                        dmg,
                        (240, 82, 82),
                        f"-{dmg}",
                        source="monster",
                        effect_id=classify_monster_attack_anim(phrase, is_quantum=False),
                    )
                )

        if ally.hit_points < 1:
            ally.hit_points = 1
            ally.retreating = True
            ally.retreat_counter = 0
            events.append(LogEvent(f"{ally.name} is badly wounded and retreats briefly to recover!", "warning"))
    return events


# ---------------------------------------------------------------------------
# D&D 5e Death Saves (Non-blocking per-roll helper)
# ---------------------------------------------------------------------------

def roll_death_save(
    successes: int,
    failures: int,
    rng: DiceRoller,
) -> tuple[str, int, int, LogEvent]:
    """Roll one death saving throw.

    Returns (status: 'ongoing'|'revived'|'dead', new_successes, new_failures, log).
    """
    roll = rng.d20()
    if roll == 20:
        return "revived", 3, failures, LogEvent("NATURAL 20! You gasp back to consciousness with 1 Hit Point!", "heal")
    if roll == 1:
        failures += 2
        if failures >= 3:
            return "dead", successes, failures, LogEvent(f"Natural 1! Two Death Save failures ({failures}/3). Darkness claims you...", "damage")
        return "ongoing", successes, failures, LogEvent(f"Natural 1! Two Death Save failures ({successes}/3 pass, {failures}/3 fail).", "warning")
    if roll >= 10:
        successes += 1
        if successes >= 3:
            return "revived", successes, failures, LogEvent(f"Rolled {roll}! Three Death Saves passed—you claw back to life at 1 HP!", "heal")
        return "ongoing", successes, failures, LogEvent(f"Rolled {roll} — Death Save SUCCESS ({successes}/3 pass, {failures}/3 fail).", "info")

    failures += 1
    if failures >= 3:
        return "dead", successes, failures, LogEvent(f"Rolled {roll} — Third Death Save failure. The Grim Reaper claims you...", "damage")
    return "ongoing", successes, failures, LogEvent(f"Rolled {roll} — Death Save FAILURE ({successes}/3 pass, {failures}/3 fail).", "warning")


# ---------------------------------------------------------------------------
# Progression, Loot & Ring Fusion
# ---------------------------------------------------------------------------

def apply_xp_and_level_up(
    data: GameData,
    player: PlayerState,
    xp_gain: int,
    gold_gain: int,
    rng: DiceRoller,
) -> tuple[int, list[LogEvent]]:
    """Award XP & gold, process level gains, and return pending augmentation points."""
    logs: list[LogEvent] = []
    if gold_gain > 0:
        player.gold += gold_gain
        logs.append(LogEvent(f"Looted {gold_gain} Gold Pieces.", "loot"))
    if xp_gain > 0:
        player.experience += xp_gain
        logs.append(LogEvent(f"Gained {xp_gain} Experience.", "loot"))

    before_level = player.level
    row = data.level_row_for_xp(player.experience)
    after_level = int(row["level"])
    player.level = after_level
    player.quantum_level = int(row["quantum_level"])
    player.maximum_quantum_units = int(row["max_qu"]) + player.stat_qu_bonus()
    player.acumen = int(row["acumen"])

    pending_aug_points = 0
    if after_level > before_level:
        mult = after_level - before_level
        hp_floor = int(data.rules["progression"]["min_hp_roll_floor"])
        hp_gain = max(
            (rng.roll(1, player.hit_dice) + player.constitution_modifier) * mult,
            (hp_floor + player.constitution_modifier) * mult,
        )
        hp_gain = max(1, hp_gain)
        player.maximum_hit_points += hp_gain
        player.hit_points += hp_gain
        player.quantum_units = player.maximum_quantum_units
        logs.append(
            LogEvent(
                f"LEVEL UP! You reached Level {after_level} (Quantum Level {player.quantum_level})! "
                f"+{hp_gain} Max HP, Quantum Units refilled ({player.maximum_quantum_units}).",
                "quantum",
            )
        )

        extra_lvl = int(data.rules["progression"]["extra_attack_level"])
        aug_levels = set(int(x) for x in data.rules["progression"]["augmentation_levels"])
        aug_pts = int(data.rules["progression"]["augmentation_points_per_tier"])
        stat_cap = player.effective_max_ability_score()
        for crossed in range(before_level + 1, after_level + 1):
            if crossed == extra_lvl and not player.extra_attack:
                player.extra_attack = True
                logs.append(LogEvent("You mastered EXTRA ATTACK (automatic follow-up swing on a miss)!", "quantum"))
            if crossed in aug_levels or (crossed > 30 and (crossed - 30) % 4 == 0):
                # Grant augmentation points while any ability remains below current veteran cap (20 in Act I, up to 30 endless)
                if any(getattr(player, s) < stat_cap for s in ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma")):
                    pending_aug_points += aug_pts

    return pending_aug_points, logs


_TIERABLE_EQUIPMENT_TYPES: frozenset[str] = frozenset(
    {"Weapons", "Armor", "Shields", "Boots", "Cloaks"}
)


def apply_enchantment_tier(
    data: GameData,
    player: PlayerState,
    item: Item,
    rng: DiceRoller,
    *,
    level_bonus: int = 0,
    forced_tier: int | None = None,
) -> int:
    """Apply a classic D&D/Diablo enchantment tier (+1/+2/+3) to looted equipment.

    Depth and Quantum Chest bonuses govern how often higher-tier gear drops.
    Returns the applied tier (0 if mundane, or 1..3 if enchanted).
    """
    if item.item_type not in _TIERABLE_EQUIPMENT_TYPES:
        return 0

    tcfg = data.rules.get("loot", {}).get("tiered_gear", {})
    t1_depth = int(tcfg.get("tier1_min_depth", 2))
    t2_depth = int(tcfg.get("tier2_min_depth", 6))
    t3_depth = int(tcfg.get("tier3_min_depth", 11))
    t1_pct = int(round(float(tcfg.get("tier1_chance", 0.30)) * 100))
    t2_pct = int(round(float(tcfg.get("tier2_chance", 0.16)) * 100))
    t3_pct = int(round(float(tcfg.get("tier3_chance", 0.08)) * 100))
    q_min = int(tcfg.get("quantum_chest_min_tier", 1))

    if forced_tier is not None:
        tier = max(0, min(5, int(forced_tier)))
    else:
        eff_depth = max(player.dungeon_level, player.level) + level_bonus
        tier = 0
        # Act II Sanctum (Depth 21+) unlocks +4 relics; Endless Shattered Depths (26+) unlocks +5 mythic relics
        if player.dungeon_level >= 26 and rng.randint(1, 100) <= (18 if level_bonus > 0 else 8):
            tier = 5
        elif player.dungeon_level >= 21 and rng.randint(1, 100) <= (24 if level_bonus > 0 else 12):
            tier = 4
        elif eff_depth >= t3_depth and rng.randint(1, 100) <= t3_pct:
            tier = 3
        elif eff_depth >= t2_depth and rng.randint(1, 100) <= t2_pct:
            tier = 2
        elif eff_depth >= t1_depth and rng.randint(1, 100) <= t1_pct:
            tier = 1
        if level_bonus > 0 and eff_depth >= t1_depth and tier < q_min:
            tier = q_min

    if tier <= 0:
        return 0

    item.name = f"{item.name} +{tier}"
    if item.item_type == "Weapons":
        item.damage_bonus += tier
        item.to_hit_bonus += tier
    elif item.item_type == "Armor":
        item.armor_bonus += tier
    elif item.item_type in ("Shields", "Boots"):
        item.ac += tier
    elif item.item_type == "Cloaks":
        item.stealth += tier

    mult = 1.0 + 0.65 * tier
    if item.buy_price > 0:
        item.buy_price = int(round(item.buy_price * mult))
    if item.sell_price > 0:
        item.sell_price = int(round(item.sell_price * mult))
    return tier


def _weighted_pick_affix(pool: list[dict[str, Any]], rng: DiceRoller) -> dict[str, Any] | None:
    """Pick one affix spec from `pool` weighted by its integer `weight` field."""
    if not pool:
        return None
    total = sum(max(1, int(a.get("weight", 1))) for a in pool)
    roll = rng.randint(1, total)
    acc = 0
    for aff in pool:
        acc += max(1, int(aff.get("weight", 1)))
        if roll <= acc:
            return aff
    return pool[-1]


def apply_weapon_affixes(
    data: GameData,
    player: PlayerState,
    item: Item,
    rng: DiceRoller,
    *,
    level_bonus: int = 0,
    forced_prefix: str | None = None,
    forced_suffix: str | None = None,
) -> tuple[str, str]:
    """Roll curated Diablo-1 weapon Prefix and/or Suffix from `data/affixes.json` onto dungeon-looted weapons.

    - Lucino's shop stock stays clean base steel; dungeon chests, elites, bounties, bosses, and Oswin's
      Mystery Curios roll Prefixes/Suffixes cleanly scaled by depth & `level_bonus`.
    - Never modifies non-weapons, Bare Fists, mythic Wyrd Sword, or already-affixed items.
    Returns `(prefix_id, suffix_id)`.
    """
    if item.item_type != "Weapons" or item.id in ("BareFists", "WeirdSword") or item.has_affixes:
        return ("", "")

    prefixes = data.weapon_prefixes
    suffixes = data.weapon_suffixes
    if not prefixes and not suffixes:
        return ("", "")

    eff_depth = max(1, max(player.dungeon_level, player.level) + max(0, level_bonus))

    chosen_pre: dict[str, Any] | None = None
    chosen_suf: dict[str, Any] | None = None

    if forced_prefix is not None or forced_suffix is not None:
        if forced_prefix:
            chosen_pre = prefixes.get(forced_prefix)
        if forced_suffix:
            chosen_suf = suffixes.get(forced_suffix)
    else:
        # Clean Diablo-1 drop odds: ~32% single-affix, ~8% double-affix on regular drops;
        # boosted to ~55% single / ~22% double on Quantum Chests, Safes, Bounties & Bosses!
        double_pct = min(30, 8 + max(0, level_bonus) * 7 + (eff_depth // 4))
        single_pct = min(65, 32 + max(0, level_bonus) * 11 + (eff_depth // 3))
        roll = rng.randint(1, 100)
        elig_pre = [a for a in prefixes.values() if int(a.get("min_depth", 1)) <= eff_depth]
        elig_suf = [a for a in suffixes.values() if int(a.get("min_depth", 1)) <= eff_depth]
        if roll <= double_pct and elig_pre and elig_suf:
            chosen_pre = _weighted_pick_affix(elig_pre, rng)
            chosen_suf = _weighted_pick_affix(elig_suf, rng)
        elif roll <= double_pct + single_pct:
            if elig_pre and elig_suf:
                if rng.randint(1, 2) == 1:
                    chosen_pre = _weighted_pick_affix(elig_pre, rng)
                else:
                    chosen_suf = _weighted_pick_affix(elig_suf, rng)
            elif elig_pre:
                chosen_pre = _weighted_pick_affix(elig_pre, rng)
            elif elig_suf:
                chosen_suf = _weighted_pick_affix(elig_suf, rng)

    if chosen_pre is None and chosen_suf is None:
        return ("", "")

    # Preserve any trailing `+N` tier suffix cleanly at the end of the item name
    base_name = item.name
    tier_tail = ""
    for n in (5, 4, 3, 2, 1):
        tok = f" +{n}"
        if base_name.endswith(tok):
            base_name = base_name[: -len(tok)]
            tier_tail = tok
            break

    mods: dict[str, Any] = dict(item.affix_mods) if isinstance(item.affix_mods, dict) else {}
    summaries: list[str] = list(mods.get("summaries", [])) if isinstance(mods.get("summaries"), list) else []
    price_mult = 1.0

    for role, aff in (("prefix", chosen_pre), ("suffix", chosen_suf)):
        if aff is None:
            continue
        if role == "prefix":
            item.prefix_id = str(aff["id"])
        else:
            item.suffix_id = str(aff["id"])
        item.damage_bonus += int(aff.get("damage_bonus", 0))
        item.to_hit_bonus += int(aff.get("to_hit_bonus", 0))
        if aff.get("ac_bonus"):
            mods["ac_bonus"] = int(mods.get("ac_bonus", 0)) + int(aff["ac_bonus"])
        if aff.get("crit_margin_delta"):
            mods["crit_margin_delta"] = int(mods.get("crit_margin_delta", 0)) + int(aff["crit_margin_delta"])
        if aff.get("enchanted"):
            mods["enchanted"] = True
        if aff.get("rarity_violet"):
            mods["rarity_violet"] = True
        for fkey in ("vs_bone_plate_mult", "vs_scaled_mult", "vs_undead_mult", "wear_resist", "venom_chance", "wyrd_tap_chance"):
            if aff.get(fkey):
                mods[fkey] = round(float(mods.get(fkey, 0.0)) + float(aff[fkey]), 3)
        for ikey in ("lifesteal_min", "lifesteal_max", "venom_min", "venom_max"):
            if aff.get(ikey):
                mods[ikey] = max(int(mods.get(ikey, 0)), int(aff[ikey]))
        if aff.get("durability_mult"):
            dmult = float(aff["durability_mult"])
            if item.max_durability > 0:
                item.max_durability = int(round(item.max_durability * dmult))
                item.repair_full()
        lbl = str(aff.get("label", ""))
        summ = str(aff.get("summary", ""))
        if lbl and summ:
            summaries.append(f"{lbl}: {summ}")
        price_mult *= float(aff.get("price_mult", 1.25))

    mods["summaries"] = summaries
    item.affix_mods = mods

    parts = []
    if chosen_pre is not None:
        parts.append(str(chosen_pre["label"]))
    parts.append(base_name)
    if chosen_suf is not None:
        parts.append(str(chosen_suf["label"]))
    item.name = " ".join(parts) + tier_tail

    # Update grammatical article (`a` vs `an`) cleanly to match new leading word
    if item.name and item.name[0].lower() in ("a", "e", "i", "o", "u"):
        item.a_an = "an"
    else:
        item.a_an = "a"

    if item.buy_price > 0:
        item.buy_price = int(round(item.buy_price * price_mult))
    if item.sell_price > 0:
        item.sell_price = int(round(item.sell_price * price_mult))
    return (item.prefix_id, item.suffix_id)


_CONSUMABLE_LOOT_CATEGORIES: tuple[str, ...] = (
    "Healing",
    "Elixirs",
    "Antidotes",
    "Potions of Strength",
    "Town Portal Implements",
)


def roll_loot_drops(
    data: GameData,
    player: PlayerState,
    rng: DiceRoller,
    *,
    loot_dc: int,
    level_bonus: int = 0,
) -> list[Item]:
    """Roll repeating 1d20 >= loot_dc item drops (with +1/+2/+3 tiers & Diablo-1 weapon Prefixes/Suffixes)."""
    cats = data.items_data["loot_categories"]
    cat_keys = list(cats.keys())
    ring_cats = {"Rings of Regeneration", "Rings of Protection"}
    non_ring_keys = [k for k in cat_keys if k not in ring_cats] or cat_keys
    consumable_keys = [k for k in _CONSUMABLE_LOOT_CATEGORIES if k in cats] or non_ring_keys
    loot_rules = data.rules.get("loot", {})
    ring_keep_pct = int(round(float(loot_rules.get("ring_keep_chance", 0.35)) * 100))
    regen_keep_base = float(loot_rules.get("regen_ring_keep_chance", 0.10))
    # Stacking additional fused Rings of Regeneration is extra rare so passive healing stays earned
    if player.ring_of_reg.regenerate > 0:
        regen_keep_base *= 0.5
    regen_keep_pct = max(1, int(round(regen_keep_base * 100)))
    equip_keep_pct = int(round(float(loot_rules.get("equipment_keep_chance", 1.0)) * 100))
    found: list[Item] = []

    while rng.d20() >= loot_dc:
        cat = rng.choice(cat_keys)
        if cat == "Rings of Regeneration":
            if rng.randint(1, 100) > regen_keep_pct:
                cat = rng.choice(non_ring_keys)
        elif cat in ring_cats and rng.randint(1, 100) > ring_keep_pct:
            cat = rng.choice(non_ring_keys)

        # Keep gear upgrades genuinely earned by steering a share of raw equipment drops into belt consumables
        if cat in _TIERABLE_EQUIPMENT_TYPES and equip_keep_pct < 100:
            if rng.randint(1, 100) > equip_keep_pct:
                cat = rng.choice(consumable_keys)

        item_id = rng.choice(cats[cat])
        item = Item.from_catalog(data, item_id)
        if item.minimum_level <= player.level + level_bonus:
            apply_enchantment_tier(data, player, item, rng, level_bonus=level_bonus)
            if item.item_type == "Weapons":
                apply_weapon_affixes(data, player, item, rng, level_bonus=level_bonus)
            found.append(item)
    return found


def apply_found_item_auto(
    player: PlayerState,
    item: Item,
    *,
    overflow: list[Item] | None = None,
) -> tuple[bool, list[LogEvent]]:
    """Apply automatic item gains (consumables, ring fusion) or evaluate tiered equipment upgrades.

    Returns (needs_equip_prompt, log_events). When `needs_equip_prompt` is True,
    the caller presents a non-blocking Equip / Stow prompt. Equal or lower-tier
    duplicates stow cleanly in the player's `10x4` spatial pack (overflowing into
    `overflow` for the Option 2-Lite Abandoned Satchel when the grid is full).
    """
    from sauengard.core.inventory import BELT_SLOT_CAP, sync_legacy_views

    # Bandolier consumables: fill Bandolier up to BELT_SLOT_CAP (2), overflow extras to 1x1 pack cells, then floor satchel!
    belt_map = {
        "Healing": ("potions_of_healing", "Potion of Healing"),
        "Potions of Strength": ("potions_of_strength", "Potion of Strength"),
        "Antidotes": ("antidotes", "Antivenom"),
        "Elixirs": ("elixirs", "Clarifying Elixir"),
        "Town Portal Implements": ("town_portals", "Scroll of Wyrd Reprieve"),
    }
    if item.item_type in belt_map:
        attr, label = belt_map[item.item_type]
        cur = int(getattr(player, attr, 0))
        if cur < BELT_SLOT_CAP:
            setattr(player, attr, cur + 1)
            return False, [LogEvent(f"Found {item.a_an} {label}!", "loot")]
        if player.pack_grid.add_auto(item) is not None:
            sync_legacy_views(player)
            return False, [LogEvent(f"Found {item.a_an} {label}!", "loot")]
        if overflow is not None:
            overflow.append(item)
            return False, [LogEvent(f"Found {item.a_an} {label} — pack full, dropped on the floor!", "warning")]
        return False, [LogEvent(f"Found {item.a_an} {label}, but your belt and pack are full!", "warning")]

    # Permanently fused Ring of Regeneration (capped +2..+5 HP/turn so passive regen cushions fights without obsoleting Camp or Potions)
    if item.item_type == "Rings of Regeneration":
        if player.ring_of_reg.name == "No Ring of Regeneration":
            player.ring_of_reg = item
            player.hit_points = min(player.maximum_hit_points, player.hit_points + item.regenerate)
            return False, [LogEvent("You found a Ring of Regeneration! It fuses permanently to your finger (+1 HP/turn).", "loot")]
        cap = min(5, max(2, 1 + player.level // 5))
        if player.ring_of_reg.regenerate < cap:
            player.ring_of_reg.regenerate += 1
            return False, [LogEvent(f"Another Ring of Regeneration merges into yours (+{player.ring_of_reg.regenerate} HP/turn)!", "loot")]
        return False, [LogEvent("You found another Ring of Regeneration, but your fused ring is already at peak resonance.", "info")]

    # Permanently fused Ring of Protection
    if item.item_type == "Rings of Protection":
        if player.ring_of_prot.name == "No Ring of Protection":
            player.ring_of_prot = item
            return False, [LogEvent("You found a Ring of Protection! It fuses permanently to your finger (+1 Protection).", "loot")]
        cap = math.ceil(player.wisdom * 0.20)
        if player.ring_of_prot.protect < cap:
            player.ring_of_prot.protect += 1
            return False, [LogEvent(f"Another Ring of Protection merges into yours (+{player.ring_of_prot.protect} Protection)!", "loot")]
        return False, [LogEvent("You found another Ring of Protection, but your fused ring is already at peak resonance.", "info")]

    # Tiered Equipment Upgrades (+1/+2/+3): prompt when strictly better (or a different equal-tier weapon),
    # otherwise stow cleanly in the 10x4 spatial pack (or overflow to the floor satchel if full)!
    if item.item_type == "Weapons":
        cur = player.wielded_weapon
        if cur.id == "BareFists" or cur.name == "Bare Fists":
            return True, []
        new_pwr = item.damage_bonus + item.to_hit_bonus
        cur_pwr = cur.damage_bonus + cur.to_hit_bonus
        if new_pwr > cur_pwr or (item.id != cur.id and new_pwr >= cur_pwr):
            return True, []
        return False, _stow_in_pack(player, item, overflow=overflow)

    if item.item_type == "Armor":
        if (item.ac + item.armor_bonus) > (player.armor.ac + player.armor.armor_bonus):
            return True, []
        return False, _stow_in_pack(player, item, overflow=overflow)

    if item.item_type == "Shields":
        if item.ac > player.shield.ac:
            return True, []
        return False, _stow_in_pack(player, item, overflow=overflow)

    if item.item_type == "Boots":
        if item.ac > player.boots.ac:
            return True, []
        return False, _stow_in_pack(player, item, overflow=overflow)

    if item.item_type == "Cloaks":
        if item.stealth > player.cloak.stealth:
            return True, []
        return False, _stow_in_pack(player, item, overflow=overflow)

    return False, []


def _player_already_owns(player: PlayerState, item: Item) -> bool:
    """Return True if the player already owns an equal-or-better copy of `item` (equipped or in pack)."""
    owned: list[Item] = [
        player.wielded_weapon,
        player.armor,
        player.shield,
        player.boots,
        player.cloak,
    ]
    if player.swap_weapon is not None:
        owned.append(player.swap_weapon)
    owned.extend(entry.item for entry in player.pack_grid.entries)
    for cur in owned:
        if cur.name == item.name:
            return True
        if item.id and cur.id == item.id and item.enchant_tier <= cur.enchant_tier:
            return True
    return False


def _duplicate_article(a_an: str) -> str:
    """Convert 'a' / 'an' / 'a set of' / 'a pair of' into natural 'another ...' phrasing."""
    s = (a_an or "").strip()
    if s.lower() in ("", "a", "an"):
        return "another"
    if s.lower().startswith("a "):
        return f"another {s[2:]}"
    if s.lower().startswith("an "):
        return f"another {s[3:]}"
    return f"another {s}"


def _stow_in_pack(
    player: PlayerState,
    item: Item,
    *,
    overflow: list[Item] | None = None,
) -> list[LogEvent]:
    """Stow looted gear in the `10x4` spatial pack (or collect into `overflow` for the floor satchel when full)."""
    from sauengard.core.inventory import sync_legacy_views

    article = _duplicate_article(item.a_an) if _player_already_owns(player, item) else item.a_an
    lead = f"Found {article} {item.name}" if article else f"Found {item.name}"
    if player.pack_grid.add_auto(item) is not None:
        sync_legacy_views(player)
        return [LogEvent(f"{lead} — stowed in your pack.", "loot")]
    if overflow is not None:
        overflow.append(item)
        return [LogEvent(f"{lead} — pack full, dropped on the floor nearby!", "warning")]
    return [LogEvent(f"{lead}, but your 10x4 pack has no room!", "warning")]


def equip_found_item(
    player: PlayerState,
    item: Item,
    accept: bool,
    *,
    overflow: list[Item] | None = None,
) -> list[LogEvent]:
    """Complete a player's Yes/No decision on a newly looted piece of equipment."""
    if not accept:
        return _stow_in_pack(player, item, overflow=overflow)

    slot_attr = {
        "Weapons": "wielded_weapon",
        "Armor": "armor",
        "Shields": "shield",
        "Boots": "boots",
        "Cloaks": "cloak",
    }[item.item_type]

    old_item: Item = getattr(player, slot_attr)
    setattr(player, slot_attr, item)
    logs = [LogEvent(f"Equipped {item.summary()}!", "loot")]
    if old_item.name not in ("No Shield", "Bare Fists", "No Cloak"):
        from sauengard.core.inventory import sync_legacy_views

        if player.pack_grid.add_auto(old_item) is not None:
            sync_legacy_views(player)
            logs.append(LogEvent(f"Stowed your old {old_item.name} in your pack.", "info"))
        elif overflow is not None:
            overflow.append(old_item)
            logs.append(LogEvent(f"Pack full — dropped your old {old_item.name} on the floor nearby!", "warning"))
        else:
            logs.append(LogEvent(f"Pack full — could not stow your old {old_item.name}.", "warning"))
    return logs
