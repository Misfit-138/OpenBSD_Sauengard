"""Comprehensive tests for Wave 1-3:
- End-to-end balance & magical weapon theft protection
- 36 directional 4-view NPC, Jenna, bar patron, & Barnaby turnaround sprites
- Live Fieldenberg Victory Celebration (rush, cheers, Barnaby, Jenna & patrons from Inn, soaring ravens, dispersal)
- Act II ("The Deaf One's Sanctum", Depths 21-25) -> Depth 25 The Deaf One boss -> Endless ("The Shattered Depths", Depths 26+)
- Veteran Levels 21-30, +4/+5 Relic Drops, Abyssal Bounties, Depth 21 town ascent, & Save/Load persistence
"""

from __future__ import annotations

from pathlib import Path

import pygame

from sauengard.core.combat import (
    apply_enchantment_tier,
    apply_xp_and_level_up,
    check_pre_combat_reaction,
    player_melee,
    spawn_monster_for_encounter,
)
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.models import Item
from sauengard.core.save_load import load_game, save_game
from sauengard.gfx.assets import AssetManager, pick_monster_sprite_key
from sauengard.gfx.town_renderer import TownRenderer
from sauengard.gfx.ui_theme import FontSet


class _ScriptedRoller(DiceRoller):
    """Deterministic dice roller for repeatable thief / combat checks."""

    def __init__(self, d20_rolls: list[int], randint_rolls: list[int] | None = None) -> None:
        super().__init__(seed=7)
        self._d20 = list(d20_rolls)
        self._ri = list(randint_rolls or [])

    def d20(self) -> int:
        return self._d20.pop(0) if self._d20 else super().d20()

    def randint(self, a: int, b: int) -> int:
        if self._ri:
            return max(a, min(b, self._ri.pop(0)))
        return super().randint(a, b)


def test_all_36_directional_town_sprites_exist_and_load(monkeypatch) -> None:
    """Every outdoor NPC, Jenna, male/female bar patron, and Barnaby hound has 4 crisp directional frames."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((320, 240))
    data = load_game_data(force_reload=True)
    assets = AssetManager(data)

    bases = (
        "npc_lucino",
        "npc_jahns",
        "npc_watchman",
        "npc_refugee",
        "npc_peddler",
        "npc_jenna",
        "npc_patron_male",
        "npc_patron_female",
        "critter_hound",
    )
    for base in bases:
        for d in ("s", "n", "w", "e"):
            key = f"{base}_{d}"
            spr = assets.get_town_sprite(key, 64, 96)
            assert spr is not None, f"Missing directional town sprite: {key}"
            assert spr.get_width() > 8 and spr.get_height() > 8


def test_fieldenberg_victory_celebration_rush_cheers_and_dispersal(monkeypatch, tmp_path: Path) -> None:
    """Victory celebration mobilizes all NPCs, Jenna + 4 bar patrons from the Inn, Barnaby, allies, and ravens."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    surf = pygame.display.set_mode((1100, 720))

    eng = GameEngine(save_dir=tmp_path)
    eng.new_game("Triumph", world_seed=42)
    assert eng.player is not None
    eng.player.is_playtest = True
    eng.playtest_action("set_town_stage", "4")
    eng.playtest_action("recruit_allies")
    eng.playtest_action("trigger_celebration")
    assert eng.pending_town_celebration is True
    assert eng.mode == GameMode.TOWN

    assets = AssetManager(eng.data)
    fonts = FontSet()
    tr = TownRenderer(assets, fonts)
    tr.snap_to_player(eng)
    tr.trigger_victory_celebration(eng)
    assert tr.is_celebrating is True

    cel = tr._celebration
    assert cel is not None
    actor_ids = {a["id"] for a in cel["actors"]}
    # All 5 outdoor NPCs + Jenna + 4 bar patrons + Barnaby the Hound
    assert {"lucino", "jahns", "crypt_watchman", "tinbar_refugee", "oswin_peddler"} <= actor_ids
    assert "celebrate_jenna" in actor_ids
    assert {"patron_1", "patron_2", "patron_3", "patron_4"} <= actor_ids
    assert "critter:barnaby_hound" in actor_ids
    # All 4 active companions assigned honor-guard slots
    assert len(cel["ally_slots"]) == 4

    # Advance through rush & cheering phases, rendering frames without error
    vp = pygame.Rect(0, 0, 1100, 720)
    for _ in range(110):
        tr.update(eng, 1.0 / 30.0)
    tr.draw(surf, vp, eng)
    assert len(tr._active_barks) <= 3, "Celebration speech bubbles must stay cleanly staggered (never stacked clutter)"
    assert tr.is_celebrating is True

    # Advance through graceful dispersal back to posts & inn doorway
    for _ in range(500):
        tr.update(eng, 1.0 / 30.0)
        if not tr.is_celebrating:
            break
    assert tr.is_celebrating is False, "Celebration must disperse gracefully back to normal Fieldenberg state"


def test_act2_sanctum_deaf_one_endless_bounties_and_save_load(tmp_path: Path) -> None:
    """Verify full Act II (Depths 21-25) -> Depth 25 Deaf One defeat -> Endless (Depth 26+) progression."""
    eng = GameEngine(save_dir=tmp_path)
    eng.new_game("Valiant", world_seed=77)
    p = eng.player
    assert p is not None

    # Act I -> Act II transition state
    p.level = 20
    p.experience = 500000
    p.queen_slain = True
    p.first_descent_done = True
    p.dungeon_level = 21
    p.in_town = False
    p.wielded_weapon = Item.from_catalog(eng.data, "WeirdSword")

    # Main Quest switches to Act II: The Deaf One's Sanctum
    mq2 = eng.main_quest_summary()
    assert "Deaf One" in mq2["title"]
    assert mq2["final_depth"] == 25

    # Depth 21 loads The Deaf One's Sanctum biome; ascending from Depth 21 returns safely to Fieldenberg (never Depth 20!)
    fl21 = eng._load_current_floor(update_fov=False)
    assert fl21.biome_id == "deaf_one_sanctum"
    eng.mode = GameMode.EXPLORING
    eng._prompt_ascend_staircase(21)
    assert eng.current_prompt is not None
    eng.respond("a")
    assert eng.mode == GameMode.TOWN and p.in_town is True and p.dungeon_level == 21

    # Depth 25 loads with TheDeafOne assigned as Sanctum exit boss
    p.in_town = False
    p.dungeon_level = 25
    fl25 = eng._load_current_floor(update_fov=False)
    assert fl25.biome_id == "deaf_one_sanctum"
    assert fl25.landmark_monsters.get("exit_guardian") == "TheDeafOne"

    # Defeating TheDeafOne awards Mantle of Silence +5, unseals Depth 25 exit, & flags Fieldenberg celebration!
    eng.mode = GameMode.EXPLORING
    eng._start_encounter("deaf_one", monster_id="TheDeafOne")
    assert eng.active_monster is not None and eng.active_monster.id == "TheDeafOne"
    assert pick_monster_sprite_key(eng.active_monster.id) == "the_deaf_one"
    # Verify zero 'the The ' double-article grammar bug
    _, melee_evs = player_melee(p, eng.active_monster, _ScriptedRoller(d20_rolls=[20], randint_rolls=[5, 5, 5]))
    for ev in melee_evs:
        if hasattr(ev, "text"):
            assert "the The " not in ev.text

    eng.active_monster.hit_points = 1
    eng._finish(eng._resolve_combat_victory(grant_loot=True))
    assert p.deaf_one_slain is True
    assert p.celebration_pending is True
    assert eng.is_exit_cleared(25) is True
    assert any("Mantle of Silence +5" in c.name for c in p.pack.get("Cloaks", []))
    assert any(t["id"] == "TheDeafOne" for t in eng.carved_boss_trophies())

    # Main Quest switches to Endless: The Shattered Depths
    mq3 = eng.main_quest_summary()
    assert "Shattered Depths" in mq3["title"]

    # Veteran Level 21+ progression unlocks after queen_slain
    _, _ = apply_xp_and_level_up(eng.data, p, 200000, 0, DiceRoller(seed=9))
    assert p.level > 20, "Veteran Levels 21-30 must unlock after Queen Jannbrielle is slain!"

    # Depth 27 Endless Shattered Depths generates cleanly with Abyssal Bounties & +4/+5 relics
    p.dungeon_level = 27
    p.max_depth_reached = 27
    fl27 = eng._load_current_floor(update_fov=False)
    assert fl27.biome_id == "shattered_depths"
    bounties = eng._available_bounties()
    assert len(bounties) == 3
    assert all(int(b["target_level"]) >= 26 for b in bounties)
    assert all(b["monster_id"] != "TheDeafOne" for b in bounties)

    rng = DiceRoller(seed=123)
    tiers = [
        apply_enchantment_tier(eng.data, p, Item.from_catalog(eng.data, "BroadSword"), rng, level_bonus=2)
        for _ in range(120)
    ]
    assert 4 in tiers and 5 in tiers, "Depth 26+ Quantum Chests must yield both +4 and +5 mythic relics!"

    # Save / Load round-trip preserves Act II & Endless flags cleanly
    saved_path = save_game(p, save_dir=tmp_path)
    loaded = load_game(saved_path)
    assert loaded.queen_slain is True
    assert loaded.deaf_one_slain is True
    assert loaded.celebration_pending is True
    assert loaded.dungeon_level == 27


def test_enchanted_and_wyrd_weapons_protected_from_thief_disarm() -> None:
    """Thieves can never permanently delete magical, enchanted (+1..+5), or Wyrd Sword blades."""
    data = load_game_data(force_reload=True)
    eng = GameEngine()
    eng.new_game("BladeKeeper", world_seed=11)
    p = eng.player
    assert p is not None
    p.pack.clear()
    p.potions_of_healing = p.elixirs = p.antidotes = p.potions_of_strength = p.town_portals = 0
    p.gold = 100
    p.wielded_weapon = Item.from_catalog(data, "WeirdSword")

    gnoll = spawn_monster_for_encounter(data, p, "regular", DiceRoller(seed=2), monster_id="Gnoll")
    ended, logs = check_pre_combat_reaction(data, p, gnoll, _ScriptedRoller(d20_rolls=[5, 20, 20, 1, 20]))
    assert ended is True
    assert p.wielded_weapon.id == "WeirdSword", "Wyrd Sword must never be stolen by thieves!"
    assert p.gold < 100, "Thief should fall back to cutting coin purse when weapon is protected"

    # Also test an enchanted +2 Broad Sword
    bs = Item.from_catalog(data, "BroadSword")
    apply_enchantment_tier(data, p, bs, DiceRoller(seed=3), forced_tier=2)
    p.wielded_weapon = bs
    p.gold = 100
    ended2, _ = check_pre_combat_reaction(data, p, gnoll, _ScriptedRoller(d20_rolls=[5, 20, 20, 1, 20]))
    assert ended2 is True
    assert p.wielded_weapon.name == bs.name, "Enchanted +2 weapon must never be stolen by thieves!"
