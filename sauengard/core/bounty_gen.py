"""Pure, deterministic generator for unique named Village Bounty contracts.

Every bounty targets ONE unique named Elite, Captain, or Legendary foe on a
specific dungeon level (`target_level`). The unique monster does not exist in
the dungeon until the player accepts the contract, and spawns only when the
player enters `target_level` (and despawns cleanly if abandoned).

Zero filesystem I/O — consumes `GameData.bounties_data` and `GameData.monsters`.
"""

from __future__ import annotations

import re
from typing import Any

from sauengard.core.data_loader import GameData
from sauengard.core.dice import DiceRoller
from sauengard.core.models import MonsterInstance


_EXCLUDED_BOUNTY_MONSTERS: frozenset[str] = frozenset({
    "CrimsonGhost",
    "WickedQueenJannbrielle",
    "TheDeafOne",
})


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "foe"


def race_for_monster(data: GameData, monster_id: str) -> tuple[str, dict[str, Any]]:
    """Return `(race_key, race_cfg)` for `monster_id`, falling back to `beast`."""
    races = data.bounties_data.get("races", {})
    for rkey, rcfg in races.items():
        if monster_id in (rcfg.get("monster_ids") or ()):
            return str(rkey), dict(rcfg)
    fallback = races.get("beast") or next(iter(races.values()), {})
    return "beast", dict(fallback)


def eligible_monsters_for_level(data: GameData, target_level: int) -> list[str]:
    """Return canonical non-boss monster IDs appropriate for a unique bounty on `target_level`."""
    raw_d = max(1, int(target_level))
    d = 19 if raw_d == 20 else min(25, raw_d)
    all_valid = [
        mid
        for mid in sorted(data.monsters.keys())
        if mid not in _EXCLUDED_BOUNTY_MONSTERS
    ]
    # Primary window: natural floor band [d - 1 .. d] (and Depths 21+ pull exclusively from Act II horrors!)
    min_band = 21 if d >= 21 else max(1, d - 1)
    natural = [
        mid for mid in all_valid
        if min_band <= int(data.monsters[mid].get("level", 1)) <= d
    ]
    if len(natural) >= 3:
        return natural
    # Slightly wider fallback [d - 2 .. d] for sparse deep bands
    wider = [
        mid for mid in all_valid
        if max(1, d - 2) <= int(data.monsters[mid].get("level", 1)) <= d
    ]
    if wider:
        return wider
    # Closest available monster not exceeding d + 1
    closest = sorted(all_valid, key=lambda mid: abs(int(data.monsters[mid].get("level", 1)) - d))
    return closest[:4]


def _pick_rank(data: GameData, target_level: int, rng: DiceRoller, *, forced_rank: str | None = None) -> dict[str, Any]:
    """Select a weighted bounty rank tier (Elite, Captain, etc.) unlocked at `target_level`."""
    ranks = list(data.bounties_data.get("ranks") or [])
    if not ranks:
        return {
            "id": "elite",
            "label": "Elite",
            "article": "an",
            "hp_mult": 1.35,
            "to_hit_bonus": 1,
            "ac_bonus": 1,
            "dmg_bonus": 1,
            "reward_mult": 1.0,
            "bonus_chest": False,
        }
    if forced_rank:
        for rk in ranks:
            if str(rk.get("id")) == forced_rank:
                return dict(rk)
    elig = [rk for rk in ranks if int(rk.get("min_depth", 1)) <= target_level] or ranks
    total_w = sum(max(1, int(rk.get("weight", 10))) for rk in elig)
    roll = rng.randint(1, total_w)
    acc = 0
    for rk in elig:
        acc += max(1, int(rk.get("weight", 10)))
        if roll <= acc:
            return dict(rk)
    return dict(elig[0])


def _pick_hook(data: GameData, race_key: str, rng: DiceRoller) -> dict[str, Any]:
    """Pick a lore-appropriate Fieldenberg bounty notice hook for the target monster's race."""
    hooks = list(data.bounties_data.get("hooks") or [])
    matched = [h for h in hooks if race_key in (h.get("races") or ())]
    pool = matched or hooks
    if not pool:
        return {
            "issuer_id": "bramwell",
            "issuer": "Bramwell, Crypt Watchman",
            "description": "{full_name}, {article} {rank_label} {species} prowling Level {level}, has been terrorizing Fieldenberg. Bring back proof of its demise.",
            "encounter_intro": "Before you stands {full_name}, {article} {rank_label} {species}!",
        }
    return dict(rng.choice(pool))


def _compute_bounty_rewards(
    raw_monster: dict[str, Any],
    target_level: int,
    rank_cfg: dict[str, Any],
) -> tuple[int, int]:
    """Scale Gold & XP rewards cleanly by floor depth, base monster threat, and rank."""
    d = max(1, int(target_level))
    base_xp = max(40, int(raw_monster.get("experience_award", 60)))
    rmult = float(rank_cfg.get("reward_mult", 1.0))

    # Grounded early rewards (~100 GP for L1 Elite, ~145 GP Captain, ~210 GP Legendary) scaling smoothly downward
    raw_gp = (75 + d * 25 + int(base_xp * 0.14)) * rmult
    reward_gp = max(75, int(round(raw_gp / 5.0)) * 5)

    raw_xp = max(150, int(round((base_xp * 1.65 + d * 45) * rmult)))
    reward_xp = max(120, int(round(raw_xp / 10.0)) * 10)
    return reward_gp, reward_xp


def generate_unique_bounty(
    data: GameData,
    *,
    target_level: int,
    rng: DiceRoller,
    used_names: set[str] | None = None,
    used_monster_ids: set[str] | None = None,
    forced_rank: str | None = None,
    forced_monster_id: str | None = None,
) -> dict[str, Any]:
    """Generate one unique named Elite / Captain / Legendary bounty contract for `target_level`."""
    raw_d = max(1, int(target_level))
    d = 19 if raw_d == 20 else raw_d
    cands = eligible_monsters_for_level(data, d)
    if forced_monster_id and forced_monster_id in data.monsters:
        monster_id = forced_monster_id
    else:
        fresh = [m for m in cands if used_monster_ids is None or m not in used_monster_ids]
        monster_id = rng.choice(fresh or cands)

    raw_m = data.monsters[monster_id]
    species_name = str(raw_m.get("name", monster_id))
    race_key, race_cfg = race_for_monster(data, monster_id)

    names = list(race_cfg.get("names") or ["Warven", "Krag", "Malakor"])
    epithets = list(race_cfg.get("epithets") or ["the Terrible", "the Cruel", "Blood-Eye"])
    proofs = list(race_cfg.get("proofs") or ["{given}'s Bloodied Trophy"])

    # Pick a fresh race-flavored unique name + sobriquet
    given = rng.choice(names)
    epithet = rng.choice(epithets)
    full_name = f"{given} {epithet}"
    if used_names is not None:
        for _ in range(12):
            if full_name not in used_names:
                break
            given = rng.choice(names)
            epithet = rng.choice(epithets)
            full_name = f"{given} {epithet}"
        used_names.add(full_name)
    if used_monster_ids is not None:
        used_monster_ids.add(monster_id)

    rank_cfg = _pick_rank(data, d, rng, forced_rank=forced_rank)
    rank_id = str(rank_cfg.get("id", "elite"))
    rank_label = str(rank_cfg.get("label", "Elite"))
    article = str(rank_cfg.get("article") or ("an" if rank_label[:1].lower() in "aeiou" else "a"))

    hook = _pick_hook(data, race_key, rng)
    fmt = {
        "full_name": full_name,
        "given": given,
        "rank_label": rank_label,
        "rank_lower": rank_label.lower(),
        "article": article,
        "species": species_name,
        "level": d,
    }
    description = str(hook.get("description", "")).format(**fmt)
    encounter_intro = str(hook.get("encounter_intro", "")).format(**fmt)
    proof_name = str(rng.choice(proofs)).format(**fmt)

    reward_gp, reward_xp = _compute_bounty_rewards(raw_m, d, rank_cfg)
    tag_num = rng.randint(100, 999)
    bounty_id = f"bounty_l{d}_{_slug(monster_id)}_{_slug(full_name)}_{tag_num}"

    return {
        "id": bounty_id,
        "kind": "unique_hunt",
        "title": full_name,
        "unique_name": full_name,
        "given_name": given,
        "rank": rank_id,
        "rank_label": rank_label,
        "race": race_key,
        "monster_id": monster_id,
        "species_name": species_name,
        "target_level": d,
        "min_depth": d,
        "max_depth": d,
        "issuer_id": str(hook.get("issuer_id", "bramwell")),
        "issuer": str(hook.get("issuer", "Bramwell, Crypt Watchman")),
        "description": description,
        "encounter_intro": encounter_intro,
        "proof_name": proof_name,
        "proof_collected": False,
        "bonus_chest": bool(rank_cfg.get("bonus_chest", False)),
        "stat_mods": {
            "hp_mult": float(rank_cfg.get("hp_mult", 1.35)),
            "to_hit_bonus": int(rank_cfg.get("to_hit_bonus", 1)),
            "ac_bonus": int(rank_cfg.get("ac_bonus", 1)),
            "dmg_bonus": int(rank_cfg.get("dmg_bonus", 1)),
        },
        "count": 1,
        "progress": 0,
        "target_ids": [monster_id],
        "target_label": f"{full_name} ({rank_label} {species_name})",
        "reward_gp": reward_gp,
        "reward_xp": reward_xp,
    }


def generate_bounty_board(
    data: GameData,
    *,
    max_depth_reached: int,
    world_seed: int,
    completed_count: int,
    board_nonce: int = 0,
    count: int = 3,
) -> list[dict[str, Any]]:
    """Generate a deterministic slate of `count` unique named contracts for Fieldenberg's Notice Board."""
    raw_ref = max(1, int(max_depth_reached))
    d_ref = 19 if raw_ref == 20 else raw_ref
    seed = int(world_seed) * 1009 + d_ref * 97 + int(completed_count) * 313 + int(board_nonce) * 71 + 17
    rng = DiceRoller(seed=seed)

    # Choose approachable target levels anchored around the hero's deepest explored depth (skipping Depth 20 Long Hallway)
    if d_ref == 1:
        levels = [1, 1, 1]
    elif d_ref == 2:
        levels = [1, 2, 2]
    elif d_ref == 21:
        levels = [21, 21, 21]
    else:
        prev_d = max(1, d_ref - 1)
        if prev_d == 20:
            prev_d = 21
        levels = [d_ref, prev_d, d_ref]

    # Ensure variety across the 3 board slots: slot 0 is always approachable Elite, slot 1 Captain/Elite, slot 2 wild (can roll Legendary)
    forced_ranks: list[str | None] = ["elite", None, None]
    used_names: set[str] = set()
    used_mids: set[str] = set()
    board: list[dict[str, Any]] = []
    for idx in range(max(1, count)):
        lvl = levels[idx % len(levels)]
        fr = forced_ranks[idx] if idx < len(forced_ranks) else None
        board.append(
            generate_unique_bounty(
                data,
                target_level=lvl,
                rng=rng,
                used_names=used_names,
                used_monster_ids=used_mids,
                forced_rank=fr,
            )
        )
    return board


def apply_unique_bounty_to_monster(monster: MonsterInstance, bounty: dict[str, Any]) -> MonsterInstance:
    """Promote a spawned `MonsterInstance` into the unique named bounty target with rank stat buffs."""
    unique_name = str(bounty.get("unique_name") or bounty.get("title") or monster.name)
    rank_id = str(bounty.get("rank") or "elite")
    rank_label = str(bounty.get("rank_label") or rank_id.title())
    species = str(bounty.get("species_name") or monster.name)
    mods = bounty.get("stat_mods") if isinstance(bounty.get("stat_mods"), dict) else {}

    hp_mult = max(1.0, float(mods.get("hp_mult", 1.35)))
    to_hit_b = int(mods.get("to_hit_bonus", 1))
    ac_b = int(mods.get("ac_bonus", 1))
    dmg_b = int(mods.get("dmg_bonus", 1))

    new_hp = max(monster.hit_points + 4, int(round(monster.hit_points * hp_mult)))
    monster.proper_name = unique_name
    monster.hit_points = new_hp
    monster.max_hit_points = new_hp
    monster.to_hit_bonus += to_hit_b
    monster.armor_class += ac_b
    monster.weapon_bonus += dmg_b
    monster.experience_award = max(monster.experience_award, int(round(monster.experience_award * (1.25 + 0.25 * dmg_b))))
    monster.gold = max(monster.gold + 8, int(round(monster.gold * hp_mult)))

    monster.bounty_id = str(bounty.get("id", ""))
    monster.bounty_rank = rank_id
    monster.bounty_title = f"{rank_label} {species}"

    custom_intro = str(bounty.get("encounter_intro", "")).strip()
    if custom_intro:
        monster.introduction = custom_intro
    return monster
