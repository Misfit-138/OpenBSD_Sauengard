"""Comprehensive test suite for Maces, Flails, Damage-Type Matchups, Quick-Swap, and 3D Hero Weapons."""

from __future__ import annotations

import pathlib

import pygame
import pytest

from sauengard.core.bestiary import build_bestiary
from sauengard.core.combat import (
    WEAPON_MATCHUP_TABLE,
    player_melee,
    weapon_matchup_multiplier,
)
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import AudioEvent, CombatFxEvent, GameMode, LogEvent
from sauengard.core.inventory import item_grid_size
from sauengard.core.models import (
    BODY_ARCHETYPE_LABELS,
    BODY_ARCHETYPE_WEAKNESS_HINT,
    Item,
    MonsterInstance,
    PlayerState,
    classify_monster_body,
)
from sauengard.gfx.app import SauengardApp
from sauengard.gfx.assets import AssetManager


ROOT = pathlib.Path(__file__).resolve().parents[1]
NEW_CRUSHING_WEAPONS = (
    "IronMace",
    "SpikedFlail",
    "Morningstar",
    "ElvenFlail",
    "QuantumFlail",
)


def test_crushing_weapons_catalog_assets_and_grid_sizes() -> None:
    """All 5 Maces & Flails exist in items.json, blacksmith stock, loot, icons, 3D overlays, and SFX."""
    data = load_game_data()

    bs_weapons = data.items_data["blacksmith_stock"]["Weapons"]
    loot_weapons = data.items_data["loot_categories"]["Weapons"]

    for wid in NEW_CRUSHING_WEAPONS:
        assert wid in data.items, f"{wid} missing from data/items.json"
        assert wid in bs_weapons, f"{wid} missing from Lucino's blacksmith_stock"
        assert wid in loot_weapons, f"{wid} missing from dungeon loot_categories"

        it = Item.from_catalog(data, wid)
        assert it.item_type == "Weapons"
        assert it.weapon_damage_type == "crushing"
        assert it.weapon_type_label == "Crushing"
        assert it.buy_price > it.sell_price > 0
        assert (ROOT / "assets" / "items" / f"{wid}.png").is_file()

        gw, gh = item_grid_size(it)
        if wid in ("IronMace", "SpikedFlail"):
            assert (gw, gh) == (1, 2)
        else:
            assert (gw, gh) == (1, 3)

    # Check 3D hero hand weapon overlays exist for both male_v2 and female_v2
    v2_keys = (
        "wpn_iron_mace.png",
        "wpn_spiked_flail.png",
        "wpn_morningstar.png",
        "wpn_elven_flail.png",
        "wpn_quantum_flail.png",
    )
    for folder in ("male_v2", "female_v2"):
        for fname in v2_keys:
            assert (ROOT / "assets" / "sprites" / "hero" / folder / fname).is_file()

    # Check all 4 new blunt/flail/swap SFX tracks are registered and exist on disk
    sfx_map = data.rules["audio_tracks"]
    for key in ("mace_hit", "flail_hit", "bone_crunch", "weapon_swap"):
        assert key in sfx_map
        assert (ROOT / sfx_map[key]).is_file()


def test_weapon_damage_types_and_flags() -> None:
    """Swords are Slashing, Axes are Cleaving, Maces/Flails/Fists are Crushing, Wyrd Sword bypasses penalties."""
    data = load_game_data()

    assert Item.from_catalog(data, "ShortSword").weapon_damage_type == "slashing"
    assert Item.from_catalog(data, "BroadSword").weapon_damage_type == "slashing"
    assert Item.from_catalog(data, "ShortAxe").weapon_damage_type == "cleaving"
    assert Item.from_catalog(data, "BattleAxe").weapon_damage_type == "cleaving"
    assert Item.from_catalog(data, "IronMace").weapon_damage_type == "crushing"
    assert Item.from_catalog(data, "SpikedFlail").is_flail is True
    assert Item.from_catalog(data, "IronMace").is_flail is False
    assert Item.from_catalog(data, "BareFists").weapon_damage_type == "crushing"

    wyrd = Item.from_catalog(data, "WeirdSword")
    assert wyrd.ignores_physical_resistance is True
    assert wyrd.is_magic_or_enchanted is True

    qflail = Item.from_catalog(data, "QuantumFlail")
    assert qflail.is_flail is True
    assert qflail.is_magic_or_enchanted is True
    assert "+15% Spectral" in qflail.weapon_matchup_summary


def test_monster_body_classification_across_entire_catalog() -> None:
    """Every monster maps to a valid archetype, with key canon monsters classified accurately."""
    data = load_game_data()
    rng = DiceRoller(seed=42)

    for mid in data.monsters:
        m = MonsterInstance.spawn(data, mid, rng)
        assert m.body_archetype in BODY_ARCHETYPE_LABELS
        assert m.body_archetype in BODY_ARCHETYPE_WEAKNESS_HINT
        assert m.body_archetype in WEAPON_MATCHUP_TABLE

    expected = {
        "Skeleton": "bone",
        "SkeletonKing": "bone",
        "Gargoyle": "bone",
        "BoneBehemoth": "bone",
        "MorbidKnight": "armored",
        "AshAutokrator": "armored",
        "AdultRedDragon": "scaled",
        "DeepWyrm": "scaled",
        "Shadow": "spectral",
        "Wraith": "spectral",
        "SpecterKing": "spectral",
        "CrimsonGhost": "spectral",
        "Goblin": "flesh",
        "Orc": "flesh",
        "Troll": "flesh",
    }
    for mid, arch in expected.items():
        if mid in data.monsters:
            m = MonsterInstance.spawn(data, mid, rng)
            assert m.body_archetype == arch, f"{mid} classified as {m.body_archetype}, expected {arch}"

    # Regression check: 'exoskeleton' contains 'skelet' and must classify as armored, not bone
    assert classify_monster_body("GiantBeetle", "Giant Beetle", "chitin exoskeleton") == "armored"
    # Regression check: 'scale mail' armor on a humanoid is armored/flesh, not dragon-scaled
    assert classify_monster_body("DarkGuard", "Dark Guard", "scale mail") == "flesh"


def test_weapon_matchup_multipliers_and_combat_sfx() -> None:
    """Verify 1A matchup multipliers, Wyrd Sword bypass, Spectral bonus, and blunt/bone-crunch SFX."""
    data = load_game_data()
    rng = DiceRoller(seed=7)

    skel = MonsterInstance.spawn(data, "Skeleton", rng)
    dragon = MonsterInstance.spawn(data, "AdultRedDragon", rng)
    goblin = MonsterInstance.spawn(data, "Goblin", rng)
    wraith = MonsterInstance.spawn(data, "Wraith", rng)
    knight = MonsterInstance.spawn(data, "MorbidKnight", rng)

    sword = Item.from_catalog(data, "BroadSword")
    axe = Item.from_catalog(data, "BattleAxe")
    mace = Item.from_catalog(data, "IronMace")
    flail = Item.from_catalog(data, "SpikedFlail")
    qflail = Item.from_catalog(data, "QuantumFlail")
    wyrd = Item.from_catalog(data, "WeirdSword")

    # Bone & Stone: Crushing 1.30x (SHATTER!), Cleaving 1.00x, Slashing 0.75x (GLANCED)
    assert weapon_matchup_multiplier(mace, skel)[:2] == (1.30, "SHATTER!")
    assert weapon_matchup_multiplier(axe, skel)[0] == 1.00
    assert weapon_matchup_multiplier(sword, skel)[:2] == (0.75, "GLANCED")

    # Chitin & Plate: Crushing 1.20x (CRUSH!), Cleaving 1.10x, Slashing 0.85x (GLANCED)
    assert weapon_matchup_multiplier(flail, knight)[:2] == (1.20, "CRUSH!")
    assert weapon_matchup_multiplier(axe, knight)[0] == 1.10
    assert weapon_matchup_multiplier(sword, knight)[:2] == (0.85, "GLANCED")

    # Flesh: Slashing 1.15x, Cleaving 1.10x, Crushing 1.00x
    assert weapon_matchup_multiplier(sword, goblin)[0] == 1.15
    assert weapon_matchup_multiplier(axe, goblin)[0] == 1.10
    assert weapon_matchup_multiplier(mace, goblin)[0] == 1.00

    # Scaled: Cleaving 1.20x (CLEAVE!), Crushing 1.00x, Slashing 0.90x
    assert weapon_matchup_multiplier(axe, dragon)[:2] == (1.20, "CLEAVE!")
    assert weapon_matchup_multiplier(mace, dragon)[0] == 1.00
    assert weapon_matchup_multiplier(sword, dragon)[0] == 0.90

    # Spectral: Enchanted/Quantum/Wyrd gets 1.15x (WYRD-BITE), mundane stays 1.00x
    assert weapon_matchup_multiplier(mace, wraith)[0] == 1.00
    assert weapon_matchup_multiplier(qflail, wraith)[:2] == (1.15, "WYRD-BITE")
    assert weapon_matchup_multiplier(wyrd, wraith)[:2] == (1.15, "WYRD-BITE")

    # Mythic Wyrd Sword never suffers physical resistance penalties!
    assert weapon_matchup_multiplier(wyrd, skel)[0] == 1.00
    assert weapon_matchup_multiplier(wyrd, knight)[0] == 1.00
    assert weapon_matchup_multiplier(wyrd, dragon)[0] == 1.00

    # Live player_melee hit with Iron Mace vs Skeleton emits bone_crunch SFX + SHATTER! callout
    eng = GameEngine(data, rng=DiceRoller(seed=99))
    eng.new_game("Crusher")
    eng.dismiss_cutscene()
    p = eng.player
    assert p is not None
    p.level = 4
    p.dexterity = 20
    p.strength = 18
    p.wielded_weapon = Item.from_catalog(data, "Morningstar")

    skel_target = MonsterInstance.spawn(data, "Skeleton", DiceRoller(seed=1))
    skel_target.armor_class = 5
    skel_target.hit_points = skel_target.max_hit_points = 500
    dmg, evs = player_melee(p, skel_target, DiceRoller(seed=3))
    assert dmg > 0
    sfx_ids = [e.track_id for e in evs if isinstance(e, AudioEvent)]
    fx_labels = [e.label for e in evs if isinstance(e, CombatFxEvent)]
    assert "bone_crunch" in sfx_ids
    assert any("SHATTER!" in t for t in fx_labels)

    # Flail vs Goblin emits flail_hit SFX
    p.wielded_weapon = Item.from_catalog(data, "SpikedFlail")
    gob_target = MonsterInstance.spawn(data, "Goblin", DiceRoller(seed=1))
    gob_target.armor_class = 5
    gob_target.hit_points = gob_target.max_hit_points = 500
    dmg2, evs2 = player_melee(p, gob_target, DiceRoller(seed=3))
    assert dmg2 > 0
    assert "flail_hit" in [e.track_id for e in evs2 if isinstance(e, AudioEvent)]


def test_quick_swap_weapon_pack_fallback_combat_limit_and_save_roundtrip() -> None:
    """Verify [X] Quick-Swap with Swap slot, auto-Pack alternate-type pick, once-per-turn rule, & serialization."""
    data = load_game_data()
    eng = GameEngine(data, rng=DiceRoller(seed=12))
    eng.new_game("Swapper")
    eng.dismiss_cutscene()
    p = eng.player
    assert p is not None

    # Starting hero has only Short Sword and no backup weapon
    assert eng.can_quick_swap_weapon() is False

    # Add an Iron Mace + Broad Sword to Pack; Quick-Swap should prefer Iron Mace (alternate damage type!)
    p.pack_grid.add_auto(Item.from_catalog(data, "BroadSword"))
    p.pack_grid.add_auto(Item.from_catalog(data, "IronMace"))
    assert eng.can_quick_swap_weapon() is True

    res = eng.quick_swap_weapon()
    assert p.wielded_weapon.id == "IronMace"
    assert p.swap_weapon is not None and p.swap_weapon.id == "ShortSword"
    assert any(isinstance(e, AudioEvent) and e.track_id == "weapon_swap" for e in res.events)

    # Second Quick-Swap flips directly between IronMace <-> ShortSword
    eng.quick_swap_weapon()
    assert p.wielded_weapon.id == "ShortSword"
    assert p.swap_weapon is not None and p.swap_weapon.id == "IronMace"

    # Save/load round-trip preserves swap_weapon cleanly
    raw = p.to_dict()
    loaded = PlayerState.from_dict(raw)
    assert loaded.swap_weapon is not None
    assert loaded.swap_weapon.id == "IronMace"
    assert loaded.swap_weapon.weapon_damage_type == "crushing"

    # In Combat, Quick-Swap is free ONCE per turn, then disabled until next player turn
    p.is_playtest = True
    eng.playtest_action("warp_depth", "1")
    eng.playtest_action("spawn_monster", "Skeleton")
    while eng.mode == GameMode.PROMPT and eng.current_prompt is not None:
        eng.respond(eng.current_prompt.options[0].key)
    assert eng.mode == GameMode.COMBAT
    assert eng.can_quick_swap_weapon() is True

    eng.quick_swap_weapon()
    assert p.wielded_weapon.id == "IronMace"
    assert eng.can_quick_swap_weapon() is False

    # Trying to swap a second time on the same combat turn is politely blocked
    blocked = eng.quick_swap_weapon()
    assert p.wielded_weapon.id == "IronMace"
    assert any(isinstance(e, LogEvent) and "already swapped" in e.text.lower() for e in blocked.events)


def test_bestiary_exposes_body_archetypes() -> None:
    """Every Bestiary entry exposes body_archetype and body_archetype_label cleanly."""
    data = load_game_data()
    entries = build_bestiary(data)
    by_id = {e.id: e for e in entries}
    assert by_id["Skeleton"].body_archetype == "bone"
    assert by_id["Skeleton"].body_archetype_label == "Bone & Stone"
    assert by_id["AdultRedDragon"].body_archetype == "scaled"
    assert by_id["Wraith"].body_archetype == "spectral"
    assert by_id["MorbidKnight"].body_archetype == "armored"


def test_headless_ui_quick_swap_paperdoll_forge_scroll_and_3d_sprites() -> None:
    """Verify headless UI rendering for 3D maces/flails, Gear Swap slot, [X] hotkey, and Forge scrolling."""
    app = SauengardApp()
    app._consume_result(app.engine.new_game("Aldric"))
    app._consume_result(app.engine.dismiss_cutscene())
    app.splash_active = False
    p = app.engine.player
    assert p is not None
    p.is_playtest = True
    p.level = 12
    p.wielded_weapon = Item.from_catalog(app.data, "Morningstar")
    p.swap_weapon = Item.from_catalog(app.data, "BroadSword")

    # 1. Press [X] in Town -> swaps Morningstar <-> BroadSword
    ev_x = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x, unicode="x", mod=0)
    app.handle_event(ev_x)
    assert p.wielded_weapon.id == "BroadSword"
    assert p.swap_weapon is not None and p.swap_weapon.id == "Morningstar"

    # 2. Open Gear Overlay -> swap_weapon slot exists and pressing [X] swaps while Gear is open!
    app._dispatch_button("open_equip")
    app.render_frame()
    assert "swap_weapon" in app.inventory_ui.equip_slot_rects
    app.handle_event(ev_x)
    assert p.wielded_weapon.id == "Morningstar"
    assert p.swap_weapon is not None and p.swap_weapon.id == "BroadSword"
    app._dispatch_button("open_equip")

    # 3. Lucino's Forge Weapons tab scrolls cleanly and never overlaps Forge service buttons!
    app._consume_result(app.engine.town_action("blacksmith"))
    app.render_frame()
    assert app.merchant_ui.is_open
    assert app.merchant_ui.wares_max_scroll_row > 0
    service_top = min(b.rect.top for b in app.merchant_ui.buttons if b.action_id.startswith("bs_"))
    for _k, _id, _it, _pr, _en, rect, _meta in app.merchant_ui.ware_slots:
        assert rect.bottom <= service_top, "Blacksmith ware card overlapped service buttons!"
    app.merchant_ui.handle_scroll(10)
    app.render_frame()
    assert any(key == "QuantumFlail" for _k, key, *_rest in app.merchant_ui.ware_slots)
    app.merchant_ui.close(app.engine)
    app._apply_merchant_actions(["close_merchant"])

    # 4. 3D hero sprites render cleanly for all 5 crushing weapons (both Warrior & Valkyrie)
    assets = AssetManager(app.data)
    for build in ("warrior", "valkyrie"):
        p.appearance["build"] = build
        for wid in NEW_CRUSHING_WEAPONS:
            p.wielded_weapon = Item.from_catalog(app.data, wid)
            spr = assets.get_player_sprite(p, size=96, direction="se")
            assert spr.get_width() > 0 and spr.get_height() > 0
