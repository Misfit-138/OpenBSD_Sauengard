"""Tests for Classic Diablo 1 Blacksmith, Two-Stage Fieldenberg Expansion, Oswin's Curio Cart, & Reactive NPC Banter."""

from __future__ import annotations

from pathlib import Path

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.core.engine import GameEngine
from sauengard.core.models import Item, PlayerState
from sauengard.core.save_load import load_game, save_game
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.town_renderer import TownRenderer
from sauengard.gfx.ui_theme import FontSet


def _make_engine(tmp_path: Path, name: str = "Aldric") -> GameEngine:
    data = load_game_data()
    eng = GameEngine(data, save_dir=tmp_path)
    eng.new_game(name, skip_intro=True, world_seed=4242)
    return eng


def test_equipment_durability_wear_never_destroys_and_scales_cleanly(tmp_path: Path) -> None:
    """Combat wear steps Pristine -> Worn -> Notched (-1) -> Battered (-2), never destroys gear, and skips bare hands/rings."""
    eng = _make_engine(tmp_path)
    p = eng.player
    assert p is not None

    sword = Item.from_catalog(eng.data, "BroadSword")
    assert sword.is_repairable
    assert sword.condition_label == "Pristine"
    assert sword.wear_penalty == 0
    assert sword.repair_cost() == 0

    # Bare fists and rings never accumulate wear
    fists = Item.from_catalog(eng.data, "BareFists")
    assert not fists.is_repairable
    assert fists.apply_wear(10) is None
    assert fists.wear_penalty == 0

    # Wearing sword down to Notched (<35%) and Battered (<=10%)
    sword.durability = max(1, int(sword.max_durability * 0.25))
    assert sword.condition_label == "Notched"
    assert sword.wear_penalty == -1
    assert "[Notched]" in sword.summary()
    assert sword.repair_cost() > 0

    sword.durability = 0
    assert sword.condition_label == "Battered"
    assert sword.wear_penalty == -2
    assert "[Battered]" in sword.summary()

    # Repairing restores full durability and clears wear penalty
    sword.repair_full()
    assert sword.durability == sword.max_durability
    assert sword.condition_label == "Pristine"
    assert sword.wear_penalty == 0
    assert "[Notched]" not in sword.summary()


def test_diablo_blacksmith_repair_hone_and_masterwork_temper(tmp_path: Path) -> None:
    """Lucino supports 1-click Repair All, 1-per-delve Whetstone Hone/Straps, and Stage-4 Masterwork Tempering (+1)."""
    eng = _make_engine(tmp_path)
    p = eng.player
    assert p is not None
    p.gold = 2000
    p.wielded_weapon = Item.from_catalog(eng.data, "BroadSword")
    p.armor = Item.from_catalog(eng.data, "LeatherArmor")

    # Wear both weapon and armor
    p.wielded_weapon.durability = 5
    p.armor.durability = 8
    ac_worn = p.armor_class
    cost_all = p.total_equipped_repair_cost()
    assert cost_all > 0

    # 1. Repair All Equipped Gear
    eng.open_blacksmith()
    res = eng.respond("repair_all")
    assert any(getattr(ev, "track_id", "") == "forge_repair" for ev in res.events)
    assert p.wielded_weapon.durability == p.wielded_weapon.max_durability
    assert p.armor.durability == p.armor.max_durability
    assert p.armor_class > ac_worn

    # 2. Whetstone Hone (1 per delve, expires on return to town)
    eng.respond("hone")
    res_h = eng.respond("hone_blade")
    assert any(getattr(ev, "track_id", "") == "forge_hone" for ev in res_h.events)
    assert p.forge_to_hit_bonus == 1
    assert p.forge_damage_bonus == 1
    # Attempting to hone a second time in the same delve is disabled
    hone_opt = next(o for o in eng.current_prompt.options if o.key == "hone")
    assert not hone_opt.enabled

    # Returning to town expires the 1-delve forge buff
    eng._expire_shrine_blessing_on_town_return()
    assert p.forge_buff is None
    assert p.forge_to_hit_bonus == 0

    # 3. Masterwork Tempering (+1) unlocks at Stage 4
    p.town_expansion_stage = 4
    eng.open_blacksmith()
    temper_opt = next(o for o in eng.current_prompt.options if o.key == "temper")
    assert temper_opt.enabled
    base_dmg = p.wielded_weapon.damage_bonus
    base_hit = p.wielded_weapon.to_hit_bonus
    base_dur = p.wielded_weapon.max_durability

    eng.respond("temper")
    res_t = eng.respond("tmp:0")
    assert any(getattr(ev, "track_id", "") == "forge_repair" for ev in res_t.events)
    assert p.wielded_weapon.tempered is True
    assert p.wielded_weapon.name.startswith("Masterwork ")
    assert p.wielded_weapon.damage_bonus == base_dmg + 1
    assert p.wielded_weapon.to_hit_bonus == base_hit + 1
    assert p.wielded_weapon.max_durability == base_dur + 15
    assert not eng._item_is_temperable(p.wielded_weapon)


def test_two_stage_town_expansion_lifecycle_and_save_roundtrip(tmp_path: Path) -> None:
    """Fieldenberg progresses 0 -> 1 (scaffolding) -> 2 (Oswin) -> 3 (forge framing) -> 4 (Tempering Forge & lanterns)."""
    eng = _make_engine(tmp_path)
    p = eng.player
    assert p is not None
    town = eng.town
    cart = town.building_by_id("curio_cart")
    annex = town.building_by_id("forge_annex")
    oswin = next(n for n in town.npcs if n.id == "oswin_peddler")
    assert cart is not None and annex is not None

    # Stage 0: both expansion buildings and Oswin are hidden and walkable
    assert p.town_expansion_stage == 0
    assert not cart.is_unlocked(town_stage=0)
    assert not oswin.is_unlocked(0)
    assert town.is_walkable(cart.x, cart.y, town_stage=0)

    # Reaching Depth 3 and returning to town triggers Stage 1 (Curio Cart scaffolding + carpentry SFX)
    p.max_depth_reached = 3
    logs_1 = eng._expire_shrine_blessing_on_town_return()
    assert p.town_expansion_stage == 1
    assert any("FIELDENBERG EXPANDING" in lg.text for lg in logs_1)
    assert cart.is_under_construction(1)
    assert cart.active_sprite(1) == "bldg_scaffolding"
    assert cart.active_ambient_sfx(1) == "ambient_carpentry"
    assert not oswin.is_unlocked(1)
    # Clicking scaffolding shows construction dialogue
    res_site = eng.town_action("curio_cart")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "construction_site"
    assert any(getattr(ev, "track_id", "") == "ambient_carpentry" for ev in res_site.events)
    eng.respond("leave")

    # Delving once while at Stage 1 and returning finishes Stage 2 (Oswin's Curio Cart Open!)
    eng.enter_dungeon()
    assert p.delved_since_construction is True
    p.in_town = True
    logs_2 = eng._expire_shrine_blessing_on_town_return()
    assert p.town_expansion_stage == 2
    assert any("OSWIN'S CURIO CART OPEN" in lg.text for lg in logs_2)
    assert cart.active_sprite(2) == "bldg_curio_cart"
    assert oswin.is_unlocked(2)

    # Reaching Depth 6 (or 4 bounties) and returning triggers Stage 3 (Forge Annex scaffolding)
    p.max_depth_reached = 6
    logs_3 = eng._expire_shrine_blessing_on_town_return()
    assert p.town_expansion_stage == 3
    assert any("FORGE EXPANSION BEGUN" in lg.text for lg in logs_3)
    assert annex.is_under_construction(3)
    assert annex.active_sprite(3) == "bldg_scaffolding"
    assert annex.active_ambient_sfx(3) == "ambient_carpentry"

    # One more delve completes Stage 4 (Lucino's Tempering Forge & southern road lanterns)
    eng.enter_dungeon()
    p.in_town = True
    logs_4 = eng._expire_shrine_blessing_on_town_return()
    assert p.town_expansion_stage == 4
    assert any("FIELDENBERG PROSPERING" in lg.text for lg in logs_4)
    assert annex.active_sprite(4) == "bldg_forge_annex"
    stage4_lanterns = [pr for pr in town.props if pr.kind == "lantern" and pr.min_town_stage == 4]
    assert len(stage4_lanterns) >= 1
    assert all(pr.is_unlocked(4) and not pr.is_unlocked(3) for pr in stage4_lanterns)

    # Full save/load round-trip preserves all new fields
    p.lockpicks = 3
    p.last_slain_boss = "Skeleton King"
    p.last_bounty_victim = "Grak the Scarred"
    save_path = save_game(p, save_dir=tmp_path)
    loaded = load_game(save_path)
    assert loaded.town_expansion_stage == 4
    assert loaded.lockpicks == 3
    assert loaded.last_slain_boss == "Skeleton King"
    assert loaded.last_bounty_victim == "Grak the Scarred"
    assert loaded.max_depth_reached >= 6


def test_oswin_curio_cart_lockpicks_and_mystery_curio(tmp_path: Path) -> None:
    """Oswin sells Thieves' Lockpicks (+4 bonus) and 1 rotating Mystery Curio per delve."""
    eng = _make_engine(tmp_path)
    p = eng.player
    assert p is not None
    p.town_expansion_stage = 2
    p.gold = 1500

    eng.town_action("curio_cart")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "curio_cart"

    # Buy a Thieves' Lockpick
    eng.respond("buy:lockpick")
    assert p.lockpicks == 1

    # Gamble today's 1-per-delve Mystery Curio
    assert isinstance(p.curio_offer, dict) and not p.curio_offer["purchased"]
    eng.respond("buy:curio")
    assert p.curio_offer["purchased"] is True
    # Equip or stow prompt opens with the freshly revealed real relic (never a dummy No* placeholder!)
    assert eng.current_prompt is not None and eng.current_prompt.kind in ("equip", "equip_sub", "chest_outcome")
    assert "No Cloak" not in eng.current_prompt.body and "No Ring" not in eng.current_prompt.body

    # Returning to town rotates Oswin's Mystery Curio stock for the next delve
    eng._expire_shrine_blessing_on_town_return()
    assert p.curio_offer is None


def test_reactive_npc_banter_references_slain_bosses_bounties_and_expansion(tmp_path: Path) -> None:
    """Town NPCs react dynamically in speech barks and dialogue greetings to slain bosses, bounties, and town growth."""
    pygame.init()
    pygame.display.set_mode((320, 240))
    eng = _make_engine(tmp_path)
    p = eng.player
    assert p is not None
    p.last_slain_boss = "Skeleton King"
    p.last_bounty_victim = "Vexik the Flayer"
    p.town_expansion_stage = 4

    # Direct dialogue greetings react to boss slay
    eng.talk_to_town_npc("crypt_watchman")
    assert eng.current_prompt is not None and "Skeleton King" in eng.current_prompt.body
    eng.talk_to_town_npc("tinbar_refugee")
    assert eng.current_prompt is not None and "Skeleton King" in eng.current_prompt.body
    eng.open_blacksmith()
    assert eng.current_prompt is not None and "Skeleton King" in eng.current_prompt.body
    eng.open_chemist()
    assert eng.current_prompt is not None and "Skeleton King" in eng.current_prompt.body
    eng.open_tavern()
    assert eng.current_prompt is not None and "Skeleton King" in eng.current_prompt.body
    eng.open_curio_cart()
    assert eng.current_prompt is not None and "Skeleton King" in eng.current_prompt.body

    # Overhead proximity barks format {boss} and {bounty} cleanly without raw placeholders
    assets = AssetManager(eng.data)
    fonts = FontSet.build() if hasattr(FontSet, "build") else FontSet()
    tr = TownRenderer(assets, fonts)
    lucino = next(n for n in eng.town.npcs if n.id == "lucino")
    seen_barks = [tr._select_npc_bark(lucino, eng) for _ in range(40)]
    assert all("{boss}" not in b and "{bounty}" not in b for b in seen_barks)
    assert any("Skeleton King" in b for b in seen_barks)
