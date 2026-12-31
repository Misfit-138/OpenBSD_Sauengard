"""Regression & feature tests for equipped-gear thief ambush, Bare Fists, 8-way diagonals,
Depth 2 FOV isolation, safe [Space] wait re-interaction, plural loot grouping, double Elven Cloak
stacking, simplified chest traps, new encounter snarls/grunt, pursuit scaling, and reworked chests.
"""

from __future__ import annotations

from pathlib import Path

import pygame
from PIL import Image

from sauengard.core.combat import (
    check_pre_combat_reaction,
    pick_monster_encounter_sfx,
    player_melee,
    spawn_monster_for_encounter,
)
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import AudioEvent, GameMode, LogEvent
from sauengard.core.models import Item, PlayerState
from sauengard.gfx.app import SauengardApp
from sauengard.gfx.paperdoll import _resolve_v2_weapon


class _ScriptedRoller(DiceRoller):
    """Deterministic dice roller returning scripted d20 / randint results."""

    def __init__(self, d20_rolls: list[int], randint_rolls: list[int] | None = None, seed: int = 1) -> None:
        super().__init__(seed=seed)
        self._d20 = list(d20_rolls)
        self._ri = list(randint_rolls or [])

    def d20(self) -> int:
        return self._d20.pop(0) if self._d20 else super().d20()

    def roll(self, count: int, sides: int) -> int:
        return sum(self.randint(1, sides) for _ in range(count))

    def randint(self, a: int, b: int) -> int:
        if self._ri:
            v = self._ri.pop(0)
            return max(a, min(b, v))
        return super().randint(a, b)


def test_equipped_weapon_theft_bare_fists_classic_dnd_and_paperdoll() -> None:
    data = load_game_data()
    p = PlayerState.create_new(data, "Brawler", stats=data.rules["starting_stats"]["defaults"], world_seed=1)
    p.pack.clear()
    p.potions_of_healing = 0
    p.elixirs = 0
    p.antidotes = 0
    p.potions_of_strength = 0
    p.town_portals = 0
    # Only equipped Weapon is stealable (Armor/Boots/Rings MUST NEVER be stolen!)
    gnoll = spawn_monster_for_encounter(data, p, "regular", DiceRoller(seed=1), monster_id="Gnoll")

    # d20 rolls: [5 (not friendly), 20 (thief ambush), 18 (>=16 bold snatch!), 2 (player grip fails), 19 (foe wins)]
    rng = _ScriptedRoller(d20_rolls=[5, 20, 18, 2, 19])
    ended_peacefully, logs = check_pre_combat_reaction(data, p, gnoll, rng)
    assert ended_peacefully is True
    assert p.wielded_weapon.id == "BareFists"
    assert p.wielded_weapon.name == "Bare Fists"
    assert p.wielded_weapon.to_hit_bonus == -1
    full_theft = " ".join(lg.text for lg in logs)
    assert "makes a quick move" in full_theft and "your hand" in full_theft
    assert _resolve_v2_weapon("BareFists") is None, "Disarmed hero must render visibly empty-handed!"

    # Classic D&D unarmed attack: 1d4 + STR_mod with -1 To-Hit penalty and fist_hit SFX!
    # STR 15 (+2 mod), Gnoll AC 15 -> d20=16 + 2 - 1 = 17 >= 15 (hit); 1d4=3 + 2 = 5 dmg!
    combat_rng = _ScriptedRoller(d20_rolls=[16], randint_rolls=[3])
    dmg, evs = player_melee(p, gnoll, combat_rng)
    assert dmg == 5
    assert any(isinstance(e, AudioEvent) and e.track_id == "fist_hit" for e in evs)
    assert any(isinstance(e, LogEvent) and "bare-knuckle" in e.text.lower() for e in evs)

    # Verify Armor / Boots / Rings are NEVER stolen even when player has no other stealable items or gold!
    p.gold = 0
    p.armor = Item.from_catalog(data, "FullPlate")
    p.boots = Item.from_catalog(data, "ElvenBoots")
    p.ring_of_reg = Item.from_catalog(data, "RingOfRegeneration")
    rng_empty = _ScriptedRoller(d20_rolls=[5, 20, 20, 1, 20])
    ended2, logs2 = check_pre_combat_reaction(data, p, gnoll, rng_empty)
    assert ended2 is True
    assert any("nothing loose to steal" in lg.text.lower() for lg in logs2)
    assert p.armor.id == "FullPlate"
    assert p.boots.id == "ElvenBoots"
    assert p.ring_of_reg.id == "RingOfRegeneration"

    # Anti-softlock: Lucino stocks ShortSword so a disarmed hero can always buy a blade
    assert "ShortSword" in data.items_data["blacksmith_stock"]["Weapons"]


def test_depth2_descent_has_zero_disconnected_explored_blob() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=17))
    engine.new_game("Explorer", world_seed=17, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None and engine.floor is not None

    # Move player to Depth 1 exit (far from Depth 2 staircase!) and descend
    ex, ey = engine.floor.landmarks["exit"]
    engine.player.x, engine.player.y = ex, ey
    engine.player.discovered_interactives.append("level 1 exit guardian")
    engine.player.met_deaf_one_1 = True
    engine._prompt_descend_exit(1)
    assert engine.current_prompt is not None
    engine.respond(engine.current_prompt.options[0].key)  # Descend
    assert engine.player.dungeon_level == 2
    assert engine.floor is not None and engine.floor.level == 2

    # Every explored tile on Depth 2 MUST lie strictly within the torchlit core of initial FOV around the Depth 2 staircase!
    sx, sy = engine.floor.landmarks["staircase"]
    assert (engine.player.x, engine.player.y) == (sx, sy)
    explored = engine.explored_set()
    assert explored and explored <= set(engine.visible_tiles)
    for tx, ty in explored:
        assert max(abs(tx - sx), abs(ty - sy)) <= 6, (
            f"Disconnected explored tile ({tx},{ty}) far from Depth 2 staircase ({sx},{sy})!"
        )


def test_wait_over_pit_is_safe_and_wait_over_quantum_chest_reprompts() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=33))
    engine.new_game("Delver", world_seed=33, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None and engine.floor is not None
    engine.floor.guardians.clear()
    engine.player.steps_since_wandering_check = -50

    # 1. Stand over Pit and [Space] wait -> keeps dripping dark prose + offers descent WITHOUT falling!
    if "pit" not in engine.floor.landmarks:
        pit_pos = engine.floor.rooms[-1].center
        engine.floor.landmarks["pit"] = pit_pos
    else:
        pit_pos = engine.floor.landmarks["pit"]
    engine.player.x, engine.player.y = pit_pos
    hp_before = engine.player.hit_points
    # Even with terrible d20=1 roll, waiting on the pit rim MUST NOT slip and fall!
    engine.rng = _ScriptedRoller(d20_rolls=[1, 1, 1], randint_rolls=[6, 6, 6])
    res = engine.wait_turn()
    assert any("dripping dark" in getattr(e, "text", "").lower() for e in res.events)
    assert engine.player.in_a_pit is False
    assert engine.player.hit_points == hp_before
    assert engine.mode == GameMode.PROMPT and engine.current_prompt is not None
    assert engine.current_prompt.kind == "pit"
    engine.respond("n")

    # 2. On Depth 2, stand over Quantum Chest and [Space] wait -> re-prompts cleanly with dripping dark prose!
    engine.player.dungeon_level = 2
    engine._load_current_floor(update_fov=False)
    assert engine.floor is not None
    engine.floor.guardians.clear()
    qpos = engine.floor.landmarks["quantum_treasure_chest"]
    engine.player.x, engine.player.y = qpos
    engine._update_fov()
    engine.rng = _ScriptedRoller(d20_rolls=[1, 1, 1], randint_rolls=[6, 6, 6])
    res_q = engine.wait_turn()
    assert any("dripping dark" in getattr(e, "text", "").lower() for e in res_q.events)
    assert engine.mode == GameMode.PROMPT and engine.current_prompt is not None
    assert engine.current_prompt.kind == "quantum_chest"


def test_option_a_tiered_gear_upgrades_stowing_and_plural_loot() -> None:
    from sauengard.core.combat import apply_enchantment_tier, apply_found_item_auto, equip_found_item

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=55))
    engine.new_game("Shadow", world_seed=55, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None
    p = engine.player

    # 1. Two Potions of Healing + two Scrolls of Town Portal coalesce cleanly in BOTH Chronicle and modal bullets!
    drops = [
        Item.from_catalog(data, "HealingPotion"),
        Item.from_catalog(data, "HealingPotion"),
        Item.from_catalog(data, "TownPortalImplements"),
        Item.from_catalog(data, "TownPortalImplements"),
    ]
    logs, summaries, _ = engine._describe_found_items(drops)
    log_texts = [lg.text for lg in logs]
    assert "Found 2 Potions of Healing!" in log_texts
    assert "Found 2 Scrolls of Wyrd Reprieve!" in log_texts
    bullets = engine._coalesce_loot_bullets(summaries)
    assert "2 Potions of Healing" in bullets
    assert "2 Scrolls of Wyrd Reprieve" in bullets

    # 2. Option A: Two identical Elven Cloaks dropped in same battle -> equip #1, #2 stows cleanly in pack!
    c1 = Item.from_catalog(data, "ElvenCloak")
    c2 = Item.from_catalog(data, "ElvenCloak")
    assert p.cloak.id == "CanvasCloak"
    engine._open_equip_prompt(c1)
    assert engine.mode == GameMode.PROMPT and engine.current_prompt is not None
    engine._post_prompt_queue.append(lambda item=c2: engine._open_equip_prompt(item))
    engine.respond("e")  # Equip Cloak #1 -> #2 re-evaluates and stows cleanly as spare in pack!
    assert p.cloak.id == "ElvenCloak" and p.cloak.stealth == 1
    assert any(it.id == "ElvenCloak" for it in p.pack["Cloaks"]), "Spare equal-tier cloak must stow cleanly in pack!"

    # 3. Tiered +1/+2/+3 upgrades: Elven Boots +1 -> Elven Boots +2 prompts and stows old +1 in pack!
    b1 = Item.from_catalog(data, "ElvenBoots")
    apply_enchantment_tier(data, p, b1, DiceRoller(seed=1), forced_tier=1)
    assert b1.name == "Elven Boots +1" and b1.ac == 2
    needs_p, _ = apply_found_item_auto(p, b1)
    assert needs_p is True
    equip_found_item(p, b1, accept=True)
    assert p.boots.name == "Elven Boots +1" and p.boots.ac == 2

    b2 = Item.from_catalog(data, "ElvenBoots")
    apply_enchantment_tier(data, p, b2, DiceRoller(seed=1), forced_tier=2)
    assert b2.name == "Elven Boots +2" and b2.ac == 3 and b2.sell_price > b1.sell_price
    needs_p2, _ = apply_found_item_auto(p, b2)
    assert needs_p2 is True
    equip_found_item(p, b2, accept=True)
    assert p.boots.name == "Elven Boots +2" and p.boots.ac == 3
    assert any(it.name == "Elven Boots +1" for it in p.pack["Boots"])

    # 4. Quantum Chest (level_bonus=2) on Depth 2+ guarantees at least +1 on eligible equipment drops
    p.dungeon_level = 3
    q_sword = Item.from_catalog(data, "BroadSword")
    tier = apply_enchantment_tier(data, p, q_sword, _ScriptedRoller([], [99, 99, 99]), level_bonus=2)
    assert tier >= 1 and q_sword.name.endswith(f"+{tier}")
    assert (data.root / "assets/ui/ornate_frame.png").is_file()


def test_simplified_regular_chest_random_victory_chest_header_and_deaf_one_exit_prose() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=61))
    engine.new_game("Relic", world_seed=61, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None and engine.floor is not None

    # 1. Regular chest offers ONLY 2 clean options (Open / Ignore — no silly separate Examine!)
    engine._prompt_regular_chest("level 1 test chest", 1)
    assert engine.current_prompt is not None
    keys = [o.key for o in engine.current_prompt.options]
    assert keys == ["o", "i"]
    engine.respond("i")

    # 2. Random victory chest drop announces spotting the chest cleanly!
    engine.active_monster = spawn_monster_for_encounter(data, engine.player, "regular", DiceRoller(seed=61), monster_id="Cultist")
    engine.active_guardian_bonus_chest = False
    # d20s: [20 (regular_chest_dc hit!), 10 (chest gold), 1 (chest loot miss)]
    engine.rng = _ScriptedRoller(d20_rolls=[20, 10, 1, 1], randint_rolls=[5, 5])
    evs = engine._resolve_combat_victory(grant_loot=True)
    # Check Victory card, then open the floor-dropped chest (Option B) and confirm the header prose!
    all_texts = [getattr(e, "text", "").lower() for e in evs]
    while engine.mode == GameMode.PROMPT and engine.current_prompt is not None:
        all_texts.append(engine.current_prompt.body.lower())
        res = engine.respond(engine.current_prompt.options[0].key)
        all_texts.extend(getattr(e, "text", "").lower() for e in res.events)
    assert engine.hoard_chest_tile is not None
    hx, hy = engine.hoard_chest_tile
    open_evs, _ = engine._handle_landmarks(engine.floor, hx, hy)
    all_texts.extend(getattr(e, "text", "").lower() for e in open_evs)
    while engine.mode == GameMode.PROMPT and engine.current_prompt is not None:
        all_texts.append(engine.current_prompt.body.lower())
        res = engine.respond(engine.current_prompt.options[0].key)
        all_texts.extend(getattr(e, "text", "").lower() for e in res.events)
    assert any("spot a battered treasure chest" in t for t in all_texts)

    # 3. Deaf One triggered at Level 1 exit prepends "As you begin to descend, " naturally!
    if "deaf_one_1" in engine.player.discovered_interactives:
        engine.player.discovered_interactives.remove("deaf_one_1")
    engine._finish(engine._trigger_deaf_one_1(at_exit=True))
    assert engine.current_cutscene is not None
    assert engine.current_cutscene.body.startswith("As you begin to descend, ")


def test_encounter_sfx_routing_assets_and_reworked_chests() -> None:
    from sauengard.gfx.assets import AssetManager

    data = load_game_data()
    p = PlayerState.create_new(data, "Scout", stats=data.rules["starting_stats"]["defaults"], world_seed=1)
    expected = {
        "Gnoll": "enc_gnoll",              # Weakest foe -> highest-pitched snarl
        "Kobold": "enc_kobold",            # High-pitched snarl
        "WingedKobold": "enc_kobold",
        "Goblin": "enc_goblin",            # Mid-pitched feral snarl
        "Bugbear": "enc_brute",            # Deeper brute snarl
        "HobgoblinCaptain": "enc_brute",
        "Minotaur": "enc_brute",
        "Orc": "enc_orc",                  # Brutal low Orc grunt
    }
    for mid, track in expected.items():
        m = spawn_monster_for_encounter(data, p, "regular", DiceRoller(seed=1), monster_id=mid)
        assert pick_monster_encounter_sfx(m) == track
        rel = data.rules["audio_tracks"][track]
        path = data.root / rel
        assert path.is_file() and path.stat().st_size > 2000, f"Missing or tiny SFX: {path}"

    for sfx_key in ("potion_drink", "chest_open"):
        p_sfx = data.root / data.rules["audio_tracks"][sfx_key]
        assert p_sfx.is_file() and p_sfx.stat().st_size > 4000, f"Missing or tiny SFX: {p_sfx}"

    # Verify calibrated RPG Gnoll (~46px) stands taller than Goblin (~42px)
    pygame.display.init()
    try:
        assets = AssetManager(data)
        gnoll_h = assets.get_monster_sprite("Gnoll").get_bounding_rect(min_alpha=12).height
        goblin_h = assets.get_monster_sprite("Goblin").get_bounding_rect(min_alpha=12).height
        assert gnoll_h > goblin_h
    finally:
        pygame.display.quit()

    # Verify reworked high-detail RGBA chest sprites exist and Quantum Chest has glossy black + purple highlights/glow
    reg = Image.open(data.root / "assets/props/chest.png").convert("RGBA")
    qnt = Image.open(data.root / "assets/props/quantum_chest.png").convert("RGBA")
    assert reg.width == reg.height and reg.width >= 128
    assert qnt.width == qnt.height and qnt.width >= 128
    pixels = list(qnt.get_flattened_data()) if hasattr(qnt, "get_flattened_data") else list(qnt.getdata())
    purple_px = sum(1 for r, g, b, a in pixels if a > 70 and b > 120 and b > g + 35)
    obsidian_px = sum(1 for r, g, b, a in pixels if a > 220 and r < 40 and g < 35 and b < 55)
    assert purple_px > 500, f"Quantum chest must feature purple highlights & glow (got {purple_px})"
    assert obsidian_px > 2500, f"Quantum chest body must be deep glossy obsidian black (got {obsidian_px})"


def test_evade_primary_pursuit_scales_with_depth() -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=77))
    engine.new_game("Runner", world_seed=77, skip_intro=True)
    engine.enter_dungeon()
    engine.dismiss_cutscene()
    assert engine.player is not None and engine.floor is not None

    # On Depth 10, depth bonus (+4) lets a mid-d20 roll reliably trigger pursuit on successful [E]vade
    engine.player.dungeon_level = 10
    engine._load_current_floor(update_fov=True)
    m = spawn_monster_for_encounter(data, engine.player, "regular", DiceRoller(seed=77), monster_id="Gnoll")
    engine.active_monster = m
    engine.mode = GameMode.COMBAT
    engine.last_combat_tile = (engine.player.x + 1, engine.player.y)
    # attempt_evade uses 2 d20s (player=20 vs monster=1 -> escape succeeds!),
    # then chase_roll=8 + depth_bonus(4) + wis/int(0) = 12 >= base(7) + DEX(2) = 9 -> pursuit starts!
    engine.rng = _ScriptedRoller(d20_rolls=[20, 1, 8])
    res = engine.combat_evade()
    assert engine.mode == GameMode.EXPLORING
    assert engine.pursuer is not None and engine.pursuer["monster"].id == "Gnoll"
    assert any("giving chase" in getattr(e, "text", "").lower() for e in res.events)


def test_8way_wasd_chord_numpad_gamepad_and_welcome_title(tmp_path: Path) -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=91), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)
    try:
        # Title screen renders cleanly with "Welcome to Sauengard" (no Telengard subtitle)
        app.render_frame()
        modals_src = (data.root / "sauengard/gfx/modals.py").read_text(encoding="utf-8")
        assert "Welcome to Sauengard" in modals_src
        assert "Spiritual Successor to Telengard" not in modals_src

        engine.new_game("Strider", world_seed=91, skip_intro=True)
        # Render ornate Town of Fieldenberg hub cleanly
        app.render_frame()

        engine.enter_dungeon()
        engine.dismiss_cutscene()
        assert engine.player is not None and engine.floor is not None
        floor = engine.floor
        floor.guardians.clear()
        floor.landmarks.clear()
        engine.player.steps_since_wandering_check = -50

        # Carve an open 5x5 arena around player for clean 8-way input checks
        px, py = engine.player.x, engine.player.y
        for yy in range(py - 2, py + 3):
            for xx in range(px - 2, px + 3):
                if floor.in_bounds(xx, yy):
                    floor.grid[yy][xx] = "."
        app.renderer.snap_to_player(engine)

        # 1. Numpad 9 (NE) steps diagonally immediately from rest
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_KP9))
        assert (engine.player.x, engine.player.y) == (px + 1, py - 1)
        app.handle_event(pygame.event.Event(pygame.KEYUP, key=pygame.K_KP9))
        app.renderer.snap_to_player(engine)

        # 2. Simultaneous WASD chord (S + A -> SW) resolves cleanly
        app._held_move_keys = [pygame.K_s, pygame.K_a]
        hdir, from_pad = app._active_held_direction()
        assert hdir == "southwest" and from_pad is False
        app.update(0.016)
        assert (engine.player.x, engine.player.y) == (px, py)
        app._clear_held_movement()
        app.renderer.snap_to_player(engine)

        # 3. Simulated 8-way gamepad left stick pushed SE (+0.8, +0.8) glides diagonally SE!
        class FakeDiagPad:
            def get_numhats(self) -> int:
                return 1
            def get_hat(self, _i: int) -> tuple[int, int]:
                return (0, 0)
            def get_numaxes(self) -> int:
                return 2
            def get_axis(self, idx: int) -> float:
                return 0.85 if idx in (0, 1) else 0.0

        app._joysticks = {0: FakeDiagPad()}  # type: ignore[assignment]
        assert app._poll_gamepad_direction() == "southeast"
        app.update(0.016)
        assert (engine.player.x, engine.player.y) == (px + 1, py + 1)
    finally:
        pygame.quit()
