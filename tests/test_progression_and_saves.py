"""Tests for Bugs 1, 5, 6, JSON save/load, Town shops, progression, and ring fusion."""

from __future__ import annotations

from pathlib import Path

from sauengard.core.combat import apply_found_item_auto, apply_xp_and_level_up
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.models import Item
from sauengard.core.save_load import list_saves, load_game, save_game


def test_bug5_allies_independent_of_sikira() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=10))
    engine.new_game("Valen", world_seed=10, skip_intro=True)
    assert engine.player is not None

    # Recruit Tor'Bron, Magnus, Vozzbozz WITHOUT Si'Kira
    engine.player.sikira_ally = False
    engine.player.torbron_ally = True
    engine.player.magnus_ally = True
    engine.player.vozzbozz_ally = True

    active_ids = [a.id for a in engine.player.active_allies()]
    assert active_ids == ["torbron", "magnus", "vozzbozz"]


def test_bug6_quantum_chest_prompt_is_case_insensitive(tmp_path: Path) -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=12), save_dir=tmp_path)
    engine.new_game("Valen", world_seed=12, skip_intro=True)
    engine.enter_dungeon()
    engine._prompt_quantum_chest("level 2 quantum treasure chest")
    assert engine.mode == GameMode.PROMPT

    # Uppercase 'I' must work cleanly!
    res = engine.respond("I")
    assert res.mode == GameMode.EXPLORING
    assert any("undisturbed" in getattr(e, "text", "") for e in res.events)


def test_bug1_victory_save_and_json_roundtrip(tmp_path: Path) -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=5), save_dir=tmp_path)
    engine.new_game("Conqueror", world_seed=5555, skip_intro=True)
    assert engine.player is not None
    engine.player.gold = 999
    engine.player.torbron_ally = True

    # Simulate beating Wicked Queen Jannbrielle -> clean JSON save with Wyrd Sword
    engine.enter_dungeon()
    engine._start_encounter("queen")
    assert engine.active_monster is not None
    engine.active_monster.hit_points = 1
    engine._resolve_combat_victory(grant_loot=True)

    saves = list_saves(save_dir=tmp_path)
    assert len(saves) == 1
    loaded = load_game(Path(str(saves[0]["path"])))
    assert loaded.name == "Conqueror"
    assert loaded.wielded_weapon.name == "Wyrd Sword"
    assert loaded.world_seed == 5555
    assert loaded.in_town is True


def test_progression_augmentation_ring_fusion_and_town_shops(tmp_path: Path) -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=3), save_dir=tmp_path)
    engine.new_game("Arcanist", world_seed=3, skip_intro=True)
    assert engine.player is not None
    p = engine.player

    # Level jump from 1 -> 5 triggers Extra Attack + Level 4 Augmentation (2 points)
    aug_pts, _ = apply_xp_and_level_up(data, p, 7000, 500, engine.rng)
    assert p.level == 5
    assert p.extra_attack is True
    assert aug_pts == 2

    # Ring fusion auto-fuses and upgrades on duplicate
    ring1 = Item.from_catalog(data, "RingOfRegeneration")
    ring2 = Item.from_catalog(data, "RingOfRegeneration")
    needs_prompt, _ = apply_found_item_auto(p, ring1)
    assert not needs_prompt and p.ring_of_reg.regenerate == 1
    needs_prompt2, _ = apply_found_item_auto(p, ring2)
    assert not needs_prompt2 and p.ring_of_reg.regenerate == 2

    # Town Chemist buy + Tavern rest + JSON save
    engine.open_chemist()
    assert engine.mode == GameMode.PROMPT
    before_potions = p.potions_of_healing
    engine.respond("buy:healingpotion")  # Buy Potion of Healing (50 GP)
    assert p.potions_of_healing == before_potions + 1
    engine.respond("exit")
    assert engine.mode == GameMode.TOWN

    p.hit_points = 1
    p.poisoned = True
    engine.open_tavern()
    engine.respond("r")  # Rent a room (10 GP)
    assert p.hit_points == p.maximum_hit_points
    assert p.poisoned is False
    saved_path = save_game(p, save_dir=tmp_path)
    assert saved_path.exists()
