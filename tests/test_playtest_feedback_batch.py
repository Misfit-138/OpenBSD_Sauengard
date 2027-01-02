"""Automated regression & feature tests for the 12-item playtest feedback batch."""

from __future__ import annotations

import math
from pathlib import Path
import pygame
import pytest

from sauengard.core.combat import monster_turn_vs_player
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.models import Item, MonsterInstance
from sauengard.core.spells import cast_player_spell
from sauengard.gfx.app import SauengardApp


def _new_playtest_engine(seed: int = 12) -> GameEngine:
    eng = GameEngine(rng=DiceRoller(seed=seed))
    eng.new_game("Playtest")
    eng.dismiss_cutscene()
    eng.town_action("d")
    eng.dismiss_cutscene()
    return eng


def test_vozzbozz_queen_kill_never_freezes_in_combat() -> None:
    """Killing Wicked Queen while invulnerable & poisoned (including Vozzbozz Word of Kill) never strands COMBAT."""
    for seed in range(1, 25):
        eng = _new_playtest_engine(seed=seed)
        eng.playtest_action("recruit_allies")
        eng.playtest_action("spawn_monster", "WickedQueenJannbrielle")
        if eng.mode == GameMode.PROMPT:
            eng.respond("enter")
        for _ in range(80):
            if eng.mode == GameMode.PROMPT and eng.current_prompt is not None:
                eng.respond(eng.current_prompt.options[0].key)
            elif eng.mode == GameMode.COMBAT:
                eng.combat_attack()
            else:
                break
        assert eng.mode == GameMode.EXPLORING, f"Seed {seed} stranded in {eng.mode}"
        assert eng.active_monster is None

    # Direct poison-tick-at-1HP regression: lethal end-of-turn tick during victory must not strand COMBAT
    eng = _new_playtest_engine(seed=5)
    eng.playtest_action("spawn_monster", "Goblin")
    while eng.mode == GameMode.PROMPT:
        eng.respond("enter")
    assert eng.player is not None and eng.active_monster is not None
    eng.player.hit_points = 1
    eng.player.poisoned = True
    eng.player.dot_multiplier = 20
    eng.player.dot_turns = 5
    eng.active_monster.hit_points = 1
    eng.combat_attack()
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None and eng.current_prompt.kind == "combat_victory"
    eng.respond("enter")
    while eng.mode == GameMode.PROMPT and eng.current_prompt is not None:
        eng.respond(eng.current_prompt.options[-1].key)
    assert eng.mode == GameMode.EXPLORING


def test_paralyze_separates_companion_sweep_and_paginates_beats() -> None:
    """Paralysis beats isolate ally multi-attacks into a separate beat so no dialog is truncated or overlapped."""
    eng = _new_playtest_engine(seed=7)
    eng.playtest_action("recruit_allies")
    queen = MonsterInstance.spawn(eng.data, "WickedQueenJannbrielle", DiceRoller(seed=3))
    from sauengard.core.events import LogEvent

    turn_events = [
        LogEvent("Queen Jannbrielle lashes out for 22 damage!", "damage"),
        LogEvent(queen.paralyze_phrase or "Cold dread freezes your veins!", "status"),
        LogEvent("YOU ARE PARALYZED!", "warning"),
        LogEvent(queen.paralyze_free_attack_phrase or "She strikes helpless flesh!", "combat"),
        LogEvent("While paralyzed, you suffer 34 brutal damage!", "damage"),
        LogEvent("While paralyzed, you suffer 28 brutal damage!", "damage"),
        LogEvent("You fight through the numbness and regain your faculties.", "info"),
    ]
    ally_events = [
        LogEvent("The Wicked Queen blasts Tor'Bron for 40 damage!", "combat"),
        LogEvent("The Wicked Queen blasts Magnus for 35 damage!", "combat"),
        LogEvent("The Wicked Queen blasts Vozzbozz for 30 damage!", "combat"),
        LogEvent("The Wicked Queen blasts Si'Kira for 28 damage!", "combat"),
    ]
    beats = eng._build_dramatic_turn_beats(
        queen,
        turn_events,
        ally_events=ally_events,
        is_opening=False,
        init_log=None,
        player_died=False,
    )
    titles = [b[0] for b in beats]
    assert any("PARALYZED!" in t for t in titles)
    assert any("Sweeps Your Companions" in t for t in titles)
    # Every beat stays within 5 lines so the bottom Continue button can never cover text
    for _, body, _, _ in beats:
        assert len(body.splitlines()) <= 5


def test_unlimited_scrollable_equipment_manager_no_slot_8_cycling() -> None:
    """Equipment Manager exposes all >8 pack items via unnumbered clickable buttons and swaps equipped gear in-place."""
    eng = _new_playtest_engine(seed=11)
    assert eng.player is not None
    eng.open_equipment_manager()
    assert eng.current_prompt is not None
    assert eng.current_prompt.kind == "equipment"
    assert eng.current_prompt.context.get("scrollable") is True
    assert eng.current_prompt.context.get("pointer_menu") is True
    # Playtest 10x4 pack holds 9 diverse showcase gear items (>8, zero numeric keys; remainder sits in Fieldenberg Iron Stash)
    item_opts = [o for o in eng.current_prompt.options if o.key.startswith("equip:")]
    assert len(item_opts) >= 9
    assert not any(o.key.isdigit() for o in eng.current_prompt.options)

    # Equip slot index 2 (Elvish Great Axe, 1x3) then swap with slot index 1 (Quantum Sword, 1x3) so Elvish Great Axe lands in-place!
    eng.respond("equip:2")
    assert eng.player.wielded_weapon.name == "Elvish Great Axe"
    assert eng.current_prompt is not None
    opts_after = [o for o in eng.current_prompt.options if o.key.startswith("equip:")]
    slot1_before = opts_after[1].label
    slot3_before = opts_after[3].label
    eng.respond("equip:1")
    assert eng.current_prompt is not None
    new_opts = [o for o in eng.current_prompt.options if o.key.startswith("equip:")]
    assert "Elvish Great Axe" in new_opts[1].label
    assert new_opts[3].label == slot3_before
    assert new_opts[1].label != slot1_before


def test_throne_pry_gems_fair_dex_assisted_odds() -> None:
    """Pry Gems scales fairly with DEX (>=50% at DEX 10, higher at DEX 18) instead of flat 40%."""
    data = load_game_data()
    wins_dex10 = 0
    wins_dex18 = 0
    trials = 400
    for i in range(trials):
        for dex_val, is_hi in ((10, False), (18, True)):
            eng = GameEngine(data=data, rng=DiceRoller(seed=1000 + i))
            eng.new_game("Valen")
            eng.dismiss_cutscene()
            eng.town_action("d")
            eng.dismiss_cutscene()
            assert eng.player is not None
            eng.player.dexterity = dex_val
            eng._prompt_throne(2)
            eng.respond("p")
            if eng.active_monster is None:
                if is_hi:
                    wins_dex18 += 1
                else:
                    wins_dex10 += 1
    assert wins_dex10 / trials >= 0.48
    assert wins_dex18 > wins_dex10 + 40


def test_quantum_web_sets_and_decays_webbed_turns() -> None:
    """Successful quantum_web entanglement marks monster.webbed_turns and decays after the monster's turn."""
    data = load_game_data()
    eng = _new_playtest_engine(seed=21)
    assert eng.player is not None
    # Force guaranteed Stage 1 success (high WIS/level) and verify webbed_turns > 0
    got_webbed = False
    for seed in range(1, 30):
        m = MonsterInstance.spawn(data, "Goblin", DiceRoller(seed=seed))
        m.dexterity = 4
        res = cast_player_spell(data, eng.player, m, "quantum_web", DiceRoller(seed=seed))
        if m.webbed_turns > 0:
            got_webbed = True
            # Decays cleanly after monster acts
            m.webbed_turns = 1
            monster_turn_vs_player(m, eng.player, DiceRoller(seed=seed + 100))
            assert m.webbed_turns == 0
            break
    assert got_webbed


def test_killing_blow_defers_victory_modal_and_renders_ghost() -> None:
    """Killing a foe via app._dispatch_button defers Victory prompt until swing/spell animation finishes."""
    app = SauengardApp(width=1280, height=760)
    app.engine = _new_playtest_engine(seed=15)
    app.engine.playtest_action("spawn_monster", "Goblin")
    while app.engine.mode == GameMode.PROMPT:
        app.engine.respond("enter")
    assert app.engine.active_monster is not None
    app.engine.active_monster.hit_points = 1
    app.engine.player.strength = 20
    app.engine.player.dexterity = 20
    # Strike until hit kills goblin
    for _ in range(10):
        if app.engine.mode != GameMode.COMBAT:
            break
        app.combat_anim.clear()
        app._dispatch_button("combat_attack")
    assert app.engine.mode == GameMode.PROMPT
    assert app.engine.current_prompt is not None and app.engine.current_prompt.kind == "combat_victory"
    assert app._defer_prompt_timer > 0.35
    assert app._dying_monster_ghost is not None
    # Attempting to dismiss via Enter during kill animation is ignored
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, unicode="\r", mod=0))
    assert app.engine.current_prompt is not None and app.engine.current_prompt.kind == "combat_victory"
    # After animation completes, prompt timer expires and ghost clears
    app.update(1.2)
    assert app._defer_prompt_timer == 0.0
    assert app._dying_monster_ghost is None


def test_single_file_ally_trail_and_tactical_combat_lineup() -> None:
    """Recruited allies march on distinct single-file tiles and fan out cleanly in combat (never stacked on hero)."""
    app = SauengardApp(width=1280, height=760)
    app.engine = _new_playtest_engine(seed=42)
    app.engine.playtest_action("recruit_allies")
    app.renderer.snap_to_player(app.engine)
    assert app.engine.player is not None
    p_tile = (app.engine.player.x, app.engine.player.y)

    # Exploration targets: distinct walkable tiles, none stacked on the hero
    exp_targets = app.renderer._compute_ally_targets(app.engine, None)
    assert len(exp_targets) == 4
    assert p_tile not in exp_targets.values()
    assert len(set(exp_targets.values())) == 4

    # Combat formation targets: distinct walkable tiles, none on hero or monster
    m_tile = app.engine._pick_combat_tile(None)
    cmb_targets = app.renderer._compute_ally_targets(app.engine, m_tile)
    assert len(cmb_targets) == 4
    assert p_tile not in cmb_targets.values()
    assert m_tile not in cmb_targets.values()
    assert len(set(cmb_targets.values())) == 4


def test_diablo1_mouse_hold_direction_and_sprite_scales() -> None:
    """Diablo-1 LMB hold maps 8-way directions cleanly, Bolt Thrower towers over male hero, and axes face down."""
    app = SauengardApp(width=1280, height=760)
    app.viewport = pygame.Rect(420, 44, 860, 650)
    cx, cy = app.viewport.center
    # Center deadzone stops hero under cursor
    assert app._mouse_hold_direction((cx + 5, cy - 5)) is None
    assert app._mouse_hold_direction((cx + 120, cy)) == "east"
    assert app._mouse_hold_direction((cx - 120, cy)) == "west"
    assert app._mouse_hold_direction((cx, cy - 120)) == "north"
    assert app._mouse_hold_direction((cx + 120, cy + 120)) == "southeast"

    # Bolt Thrower stands visibly taller than the 6-foot male human hero
    eng = _new_playtest_engine(seed=3)
    assert eng.player is not None
    male_spr = app.assets.get_player_sprite(eng.player, direction="e", walk_frame=0)
    bolt_spr = app.assets.get_monster_sprite("bolt_thrower")
    hob_spr = app.assets.get_monster_sprite("hobgoblin_captain")
    assert bolt_spr.get_bounding_rect(min_alpha=12).height > male_spr.get_bounding_rect(min_alpha=12).height
    assert 78 <= bolt_spr.get_bounding_rect(min_alpha=12).height <= 82
    assert 44 <= hob_spr.get_bounding_rect(min_alpha=12).height <= 48

    # Webbed overlay renders white-grey webbing strictly inside monster silhouette without expanding transparent edges
    orc_spr = app.assets.get_monster_sprite("orc_warrior")
    webbed = app.renderer._apply_webbed_overlay(orc_spr)
    assert webbed.get_size() == orc_spr.get_size()
    assert webbed.get_at((0, 0)).a == 0


def test_elite_and_legendary_landmarks_are_wysiwyg_and_never_morph() -> None:
    """Pre-rolled landmark_monsters guarantee map sprite and combat monster match 100% (no fake Skeleton King)."""
    eng = _new_playtest_engine(seed=99)
    eng.playtest_action("warp_depth", "8")
    assert eng.floor is not None
    assert "elite_monster" in eng.floor.landmarks
    assert "legendary_monster" in eng.floor.landmarks
    elite_id = eng.floor.landmark_monsters.get("elite_monster")
    leg_id = eng.floor.landmark_monsters.get("legendary_monster")
    assert elite_id in eng.data.monsters
    assert leg_id in eng.data.monsters

    # Stepping onto elite_monster landmark spawns the EXACT pre-rolled monster_id (never morphs!)
    ex, ey = eng.floor.landmarks["elite_monster"]
    eng._handle_landmarks(eng.floor, ex, ey)
    assert eng.active_monster is not None
    assert eng.active_monster.id == elite_id
    assert eng.active_monster.boss_kind == "elite"


def test_teleporter_shows_main_screen_pause_modal_and_safe_landing() -> None:
    """First step on a hidden teleporter springs automatically with an unmissable centered modal; returning opens a Waypoint choice."""
    eng = _new_playtest_engine(seed=17)
    eng.playtest_action("warp_depth", "3")
    assert eng.floor is not None and eng.player is not None
    tp_pos = eng.floor.landmarks["teleporter"]
    landing = eng.floor.landmarks["teleporter_landing"]
    assert landing not in eng.floor.guardians
    assert "level 3 teleporter" not in eng.player.discovered_interactives

    # Hidden before stepping on it: never shows up as a misty shadow
    eng.visible_tiles.add(tp_pos)
    assert tp_pos not in eng.visible_misty_shadows()

    # First step springs the trap, marks it discovered, lands safely, and shows an unmissable centered modal
    eng.player.x, eng.player.y = tp_pos
    eng._handle_landmarks(eng.floor, tp_pos[0], tp_pos[1])
    assert "level 3 teleporter" in eng.player.discovered_interactives
    assert eng.floor is not None and (eng.player.x, eng.player.y) not in eng.floor.guardians
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None
    assert eng.current_prompt.kind == "teleporter_warp"
    assert "QUANTUM TELEPORTER" in eng.current_prompt.title
    assert eng.current_prompt.context.get("dock") != "bottom"
    eng.respond("enter")
    assert eng.mode == GameMode.EXPLORING

    # Returning to a revealed teleporter opens a clickable Waypoint choice instead of auto-warping
    eng.playtest_action("warp_depth", "3")
    assert eng.floor is not None
    tp_pos3 = eng.floor.landmarks["teleporter"]
    eng._handle_landmarks(eng.floor, tp_pos3[0], tp_pos3[1])
    assert eng.current_prompt is not None and eng.current_prompt.kind == "teleporter_waypoint"
    eng.respond("leave")
    assert eng.mode == GameMode.EXPLORING


def test_dragon_vastator_initiate_scales_and_verbose_theft_no_cutoff() -> None:
    """Adult Green Dragon towers over giants, Morbid Vastator > male hero, Diamond Initiate ~male hero, theft never clips."""
    app = SauengardApp(width=1280, height=760)
    eng = _new_playtest_engine(seed=42)
    assert eng.player is not None
    def _vis_h(surf: pygame.Surface) -> int:
        r = surf.get_bounding_rect(min_alpha=12)
        return r.height if r.width > 0 else 0

    male_h = _vis_h(app.assets.get_player_sprite(eng.player, direction="e", walk_frame=0))
    init_h = _vis_h(app.assets.get_monster_sprite("DiamondKingInitiate"))
    vast_h = _vis_h(app.assets.get_monster_sprite("MorbidVastator"))
    frost_h = _vis_h(app.assets.get_monster_sprite("FrostGiant"))
    crimson_h = _vis_h(app.assets.get_monster_sprite("CrimsonGhost"))
    adult_green_h = _vis_h(app.assets.get_monster_sprite("AdultGreenDragon"))
    ancient_h = _vis_h(app.assets.get_monster_sprite("AncientDragon"))

    # Diamond King Initiate is close to male hero height
    assert male_h - 10 <= init_h <= male_h + 10
    # Morbid Vastator stands visibly taller than the 6-foot male hero (78px vs 65px)
    assert vast_h > male_h
    # Adult Green Dragon & Ancient Dragon are colossal — towering over Frost Giant and Crimson Ghost
    assert adult_green_h > frost_h * 1.4
    assert adult_green_h > crimson_h
    assert ancient_h > frost_h * 1.25 and ancient_h > crimson_h

    # Verbose Absconditus Manipulator thief ambush fits completely without clipping its final lunge line
    from sauengard.core.events import LogEvent
    m = MonsterInstance.spawn(app.data, "AbsconditusManipulator", DiceRoller(seed=10))
    app.engine = eng
    eng.active_monster = m
    eng.last_combat_tile = eng._pick_combat_tile(None)
    eng._present_theft_sequence(
        m,
        m.introduction,
        LogEvent("The Absconditus Manipulator makes a quick move...", "warning"),
        [LogEvent("...he steals your Short Sword from your pack!", "warning")],
    )
    app.render_frame()
    assert app.modals.buttons
    assert app.modals.buttons[0].rect.top > app.viewport.centery


def test_option_b_stat_cap_shrines_break_to_22_and_wyrd_overflow_never_noops() -> None:
    """Option B: Level-up stays capped at 20, shrines/fountains break 20->22, and all-22 triggers Wyrd Overflow."""
    eng = _new_playtest_engine(seed=99)
    assert eng.player is not None
    p = eng.player

    # Set all 6 attributes to mortal cap 20
    for stat in ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"):
        setattr(p, stat, 20)

    # Default apply_ability_delta (level-up augmentation) stays strictly capped at 20
    old_v, new_v, _ = p.apply_ability_delta("strength", 1)
    assert (old_v, new_v) == (20, 20)

    # Rare shrine/altar/fountain rewards break 20 -> 21 -> 22 without ever logging "20 -> 20"
    evs1 = eng._adjust_random_ability(1)
    assert any("20 -> 21" in e.text and "beyond mortal limits" in e.text for e in evs1)
    assert not any("20 -> 20" in e.text for e in evs1)

    # Debuff from 21 or 22 drops by 1 cleanly without clamping down to 20
    p.constitution = 22
    old_c, new_c, _ = p.apply_ability_delta("constitution", -1, max_cap=20)
    assert (old_c, new_c) == (22, 21)

    # When ALL 6 attributes stand at 22, both random and lowest shrine boosts grant Wyrd Overflow (+10 Max HP & heal)
    for stat in ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"):
        setattr(p, stat, 22)
    p.hit_points = max(1, p.maximum_hit_points - 15)
    before_max_hp = p.maximum_hit_points
    ov_rand = eng._adjust_random_ability(1)
    assert p.maximum_hit_points == before_max_hp + 10
    assert p.hit_points == p.maximum_hit_points
    assert any("Wyrd Overflow" in e.text for e in ov_rand)
    assert not any("22 -> 22" in e.text for e in ov_rand)

    ov_low = eng._adjust_lowest_ability(1)
    assert p.maximum_hit_points == before_max_hp + 20
    assert any("Wyrd Overflow" in e.text for e in ov_low)

    # Level-up augmentation disables all stats >= 20 and labels them MAX
    p.strength = 19
    eng._pending_augment_points = 1
    eng._open_augment_prompt()
    assert eng.current_prompt is not None and eng.current_prompt.kind == "augment"
    enabled_opts = [o for o in eng.current_prompt.options if o.enabled]
    disabled_opts = [o for o in eng.current_prompt.options if not o.enabled]
    assert len(enabled_opts) == 1 and "Strength" in enabled_opts[0].label
    assert all("MAX" in o.label for o in disabled_opts)


def test_reworked_ally_tokens_proportions_opaque_recovery_and_walk_frames() -> None:
    """All 4 companion tokens match portraits with Magnus short & thick, zero translucency on recovery, and smooth walk frames."""
    app = SauengardApp(width=1280, height=760)
    eng = _new_playtest_engine(seed=17)
    assert eng.player is not None
    p = eng.player
    p.appearance = {"build": "warrior", "portrait": "warrior_grim"}

    male_vis = app.assets.get_player_sprite(p, direction="se").get_bounding_rect(min_alpha=25)
    mag_vis = app.assets.get_ally_sprite("magnus").get_bounding_rect(min_alpha=25)
    tor_vis = app.assets.get_ally_sprite("torbron").get_bounding_rect(min_alpha=25)
    sik_vis = app.assets.get_ally_sprite("sikira").get_bounding_rect(min_alpha=25)
    voz_vis = app.assets.get_ally_sprite("vozzbozz").get_bounding_rect(min_alpha=25)

    # Magnus (~5'1", 250 lbs thick dwarf): clearly shorter than 6'0" male hero AND broad/thick!
    assert mag_vis.height < male_vis.height - 5
    assert mag_vis.width >= male_vis.width - 2
    # Tor'Bron (barbarian titan): clearly taller than 6'0" male hero!
    assert tor_vis.height > male_vis.height + 4
    # Si'Kira & Vozzbozz have crisp human/elven scale
    assert 58 <= sik_vis.height <= 68
    assert 62 <= voz_vis.height <= 72

    # Backwards compatibility: get_entity("ally.*") stays (tile_size, tile_size)
    for aid in ("magnus", "torbron", "sikira", "vozzbozz"):
        assert app.assets.get_entity(f"ally.{aid}").get_size() == (app.assets.tile_size, app.assets.tile_size)

    # Retreating/recovering pose stays 100% SOLID/OPAQUE (no ghost translucency!)
    for aid in ("magnus", "torbron", "sikira", "vozzbozz"):
        rec_surf = app.assets.get_ally_sprite(aid, combat_pose="recovering")
        assert rec_surf.get_alpha() in (None, 255)
        # Walk frames differ cleanly from idle frame
        idle_s = app.assets.get_ally_sprite(aid, walk_frame=0)
        stride_s = app.assets.get_ally_sprite(aid, walk_frame=3)
        assert pygame.image.tobytes(idle_s, "RGBA") != pygame.image.tobytes(stride_s, "RGBA")

    # Walking step updates companion walk phase & settles to idle when stopped
    eng.playtest_action("recruit_allies")
    app.engine = eng
    app.renderer.snap_to_player(eng)
    assert app.renderer.current_ally_walk_frame("magnus") == 0
    # Force a trail move by stepping the hero onto an open neighbor
    assert eng.floor is not None
    moved = False
    for dname, (dx, dy) in (("e", (1, 0)), ("w", (-1, 0)), ("s", (0, 1)), ("n", (0, -1))):
        if eng.floor.is_walkable(p.x + dx, p.y + dy):
            eng.move(dname)
            moved = True
            break
    if moved:
        app.renderer.update(eng, 0.06)
        assert any(app.renderer.current_ally_walk_frame(a.id) > 0 for a in p.active_allies())
        for _ in range(60):
            app.renderer.update(eng, 0.05)
        assert all(app.renderer.current_ally_walk_frame(a.id) == 0 for a in p.active_allies())


def test_ally_battle_animations_corridor_dash_and_crimson_ghost_recovery() -> None:
    """Allies animate melee lunges, corridor turn-taking dashes, Vozzbozz spell casts, and hit recoil without turning translucent."""
    from sauengard.core.combat import monster_turn_vs_allies
    from sauengard.core.events import CombatFxEvent
    from sauengard.gfx.combat_anim import CombatAnimManager

    app = SauengardApp(width=1280, height=760)
    eng = _new_playtest_engine(seed=42)
    eng.playtest_action("recruit_allies")
    eng.playtest_action("spawn_monster", "CrimsonGhost")
    if eng.mode == GameMode.PROMPT:
        eng.respond("enter")
    assert eng.player is not None and eng.active_monster is not None

    # Ensure allies are standing (Crimson Ghost may have already won opening initiative!) then verify hit FX
    for a in eng.player.active_allies():
        a.retreating = False
        a.hit_points = a.maximum_hit_points
    hit_evs = monster_turn_vs_allies(eng.active_monster, eng.player, DiceRoller(seed=3))
    ally_hit_fx = [e for e in hit_evs if isinstance(e, CombatFxEvent) and e.target.startswith("ally:")]
    assert len(ally_hit_fx) >= 1

    # CombatAnimManager drives adjacent melee, narrow-corridor dash (>1.55 tiles), Vozzbozz cast, and ally hit recoil
    anim = CombatAnimManager()
    anim.enqueue_from_events(
        [
            CombatFxEvent("damage", "monster", 28, (210, 175, 110), "-28", source="ally:torbron", effect_id="GreatSword"),
            CombatFxEvent("spell", "monster", 55, (195, 145, 255), "-55", source="ally:vozzbozz", effect_id="moon_crusher"),
            CombatFxEvent("damage", "ally:magnus", 22, (240, 82, 82), "-22", source="monster", effect_id="melee_hit"),
        ],
        player_tile=(5, 5),
        monster_tile=(6, 5),
        ally_tiles={"torbron": (3, 5), "vozzbozz": (4, 5), "magnus": (4, 6)},
    )
    assert anim.is_blocking_input()

    # Corridor-queued Tor'Bron (3 tiles away from monster at (6,5)) dashes boldly forward on his strike beat!
    anim.update(0.18)
    t_pose, t_dx, _ = anim.ally_pose_and_offset("torbron", (3.0, 5.0), 56)
    assert t_pose == "melee_strike"
    assert t_dx > 40

    # Vozzbozz enters cast_channel with upward arcane hover
    anim.update(0.24)
    v_pose, _, v_dy = anim.ally_pose_and_offset("vozzbozz", (4.0, 5.0), 56)
    assert v_pose == "cast_channel"
    assert v_dy <= 0

    # Magnus plays hit_recoil when Crimson Ghost strikes him
    anim.update(0.32)
    m_pose, m_dx, _ = anim.ally_pose_and_offset("magnus", (4.0, 6.0), 56)
    assert m_pose == "hit_recoil"
    assert m_dx <= 0

    # Rendering a full Crimson Ghost battle with retreating allies succeeds cleanly with zero exceptions
    eng.player.allies["magnus"].retreating = True
    app.engine = eng
    app.combat_anim = anim
    app.renderer.snap_to_player(eng)
    app.render_frame()


def test_allies_have_8dir_sprites_and_face_north_when_walking_up_hallway() -> None:
    """All 4 companions load dedicated 8-way directional sprites and turn their backs when marching North."""
    app = SauengardApp(width=1280, height=760)
    comp_dir = app.data.root / "assets" / "sprites" / "companions"

    for aid in ("magnus", "torbron", "sikira", "vozzbozz"):
        for d in ("n", "ne", "e", "s"):
            assert (comp_dir / f"{aid}_{d}.png").is_file(), f"Missing {aid}_{d}.png"
        # All 5 base views + mirrored W/NW/SW produce distinct visual sprites
        n_bytes = pygame.image.tobytes(app.assets.get_ally_sprite(aid, direction="n"), "RGBA")
        s_bytes = pygame.image.tobytes(app.assets.get_ally_sprite(aid, direction="s"), "RGBA")
        e_bytes = pygame.image.tobytes(app.assets.get_ally_sprite(aid, direction="e"), "RGBA")
        w_bytes = pygame.image.tobytes(app.assets.get_ally_sprite(aid, direction="w"), "RGBA")
        se_bytes = pygame.image.tobytes(app.assets.get_ally_sprite(aid, direction="se"), "RGBA")
        assert len({n_bytes, s_bytes, e_bytes, w_bytes, se_bytes}) == 5

    # Marching North turns companions North ('n') so they show their backs instead of moonwalking
    eng = _new_playtest_engine(seed=42)
    eng.playtest_action("recruit_allies")
    assert eng.player is not None and eng.floor is not None
    p = eng.player
    floor = eng.floor
    start = None
    for y in range(6, floor.height - 2):
        for x in range(2, floor.width - 2):
            if all(floor.is_walkable(x, y - k) for k in range(6)):
                start = (x, y)
                break
        if start:
            break
    assert start is not None
    p.x, p.y = start
    eng._update_fov()
    app.engine = eng
    app.renderer.snap_to_player(eng)

    for _ in range(4):
        eng.move("n")
        for _ in range(12):
            app.renderer.update(eng, 1 / 30.0)
    # Let trailing allies settle onto the vertical line
    for _ in range(20):
        app.renderer.update(eng, 1 / 30.0)

    assert app.renderer.facing_dir == "n"
    for a in p.active_allies():
        assert app.renderer._ally_facing_dir.get(a.id) == "n", f"{a.id} facing {app.renderer._ally_facing_dir.get(a.id)}"


def test_tiered_victory_audio_and_left_panel_gold_slain() -> None:
    """Bosses & Level-Ups play victory_stinger choir (gong stays on appearance only); come-from-behind/Elites play victory_heroic; routine kills play victory_minor."""
    from sauengard.core.events import AudioEvent

    app = SauengardApp(width=1280, height=760)
    assert "victory_minor" in app.data.rules["audio_tracks"]
    assert "victory_heroic" in app.data.rules["audio_tracks"]
    minor_path = app.data.root / app.data.rules["audio_tracks"]["victory_minor"]
    heroic_path = app.data.root / app.data.rules["audio_tracks"]["victory_heroic"]
    assert minor_path.is_file() and minor_path.stat().st_size > 2048
    assert heroic_path.is_file() and heroic_path.stat().st_size > 2048

    def _sfx_for_kill(
        kind: str,
        *,
        monster_id: str | None = None,
        hp_frac: float = 1.0,
        start_hp_frac: float = 1.0,
        trigger_level_up: bool = False,
    ) -> tuple[list[str], list[str]]:
        eng = _new_playtest_engine(seed=11)
        assert eng.player is not None
        p = eng.player
        if trigger_level_up:
            p.level = 1
            p.experience = 290  # Next kill crosses Level 2 threshold (300 XP)
        else:
            p.level = 20
            p.experience = eng.data.level_row(20)["min_xp"]  # Keep at Lv 20 so routine kills test pure victory SFX without level-up
        p.maximum_hit_points = 100
        p.hit_points = max(1, int(100 * start_hp_frac))
        intro_evs = eng._start_encounter(kind, monster_id=monster_id)
        intro_sfx = [e.track_id for e in intro_evs if isinstance(e, AudioEvent) and e.channel == "sfx"]
        if eng.mode == GameMode.PROMPT:
            eng.respond("enter")
        assert eng.active_monster is not None
        p.hit_points = max(1, int(100 * hp_frac))
        eng.active_monster.hit_points = 0
        evs = eng._resolve_combat_victory(grant_loot=True)
        win_sfx = [e.track_id for e in evs if isinstance(e, AudioEvent) and e.channel == "sfx"]
        return intro_sfx, win_sfx

    # 1. Everyday slaying (Gnoll at full HP) -> muted medieval drum-thump & chord (victory_minor)
    _, routine_sfx = _sfx_for_kill("regular", monster_id="Gnoll", hp_frac=1.0)
    assert "victory_minor" in routine_sfx
    assert "victory_heroic" not in routine_sfx and "victory_stinger" not in routine_sfx

    # 2. Come-from-behind win (<= 25% HP remaining) & Dungeon Elites -> Option B mid-tier (victory_heroic)
    _, cfb_sfx = _sfx_for_kill("regular", monster_id="Gnoll", hp_frac=0.20)
    assert "victory_heroic" in cfb_sfx and "victory_stinger" not in cfb_sfx and "gong" not in cfb_sfx
    _, elite_sfx = _sfx_for_kill("elite", monster_id="Orc", hp_frac=1.0)
    assert "victory_heroic" in elite_sfx and "victory_stinger" not in elite_sfx and "gong" not in elite_sfx

    # 3. Level-Up on regular kill -> "Ahhhhhhh" choir (victory_stinger, zero overlap!)
    _, lvl_sfx = _sfx_for_kill("regular", monster_id="Gnoll", hp_frac=1.0, trigger_level_up=True)
    assert "victory_stinger" in lvl_sfx and "level_up" not in lvl_sfx and "victory_minor" not in lvl_sfx

    # 4. Bosses (Kings, Prophets, Exit Guardians, Legendaries):
    #    gong rings on appearance, victory plays pure "Ahhhhhhh" choir (NO gong on victory!)
    for boss_kind, mid in (("king", None), ("prophet", None), ("exit", "Orc"), ("legendary", "Orc")):
        intro_sfx, win_sfx = _sfx_for_kill(boss_kind, monster_id=mid, hp_frac=1.0)
        assert "gong" in intro_sfx, f"{boss_kind} appearance should still ring gong, got {intro_sfx}"
        assert "victory_stinger" in win_sfx, f"{boss_kind}/{mid} victory expected victory_stinger, got {win_sfx}"
        assert "gong" not in win_sfx, f"{boss_kind}/{mid} victory must NOT play gong, got {win_sfx}"
        assert "level_up" not in win_sfx
    #    The Crimson Ghost is beyond death: dropping him to <=10% triggers crimson_dematerialize, never a kill!
    _, cg_sfx = _sfx_for_kill("crimson_ghost_duel1", monster_id="CrimsonGhost", hp_frac=1.0)
    assert "crimson_dematerialize" in cg_sfx and "gong" not in cg_sfx


def test_wave1_monster_combat_animations_and_all_physical_families() -> None:
    """All 87 monsters' physical attack phrases classify cleanly and drive monster poses + 5 melee VFX families."""
    from sauengard.core.combat import classify_monster_attack_anim
    from sauengard.core.events import CombatFxEvent
    from sauengard.gfx.combat_anim import CombatAnimManager, _MONSTER_PHYSICAL_FAMILIES
    from sauengard.gfx.monster_motion import apply_monster_combat_pose

    app = SauengardApp(width=1280, height=760)
    # Representative phrase checks across every Wave-1 family
    assert classify_monster_attack_anim("It strikes with gnarled and hairy claws..") == "mon_claw"
    assert classify_monster_attack_anim("It thrusts forward, jaws gaping..") == "mon_bite"
    assert classify_monster_attack_anim("It whips its tail!") == "mon_tail"
    assert classify_monster_attack_anim("It strikes with both dry, bony fists.") == "mon_slam"
    assert classify_monster_attack_anim("He thrusts mightily forward with its javelin!..") == "mon_thrust"
    assert classify_monster_attack_anim("It cleaves downward with its battleaxe!") == "mon_chop"
    assert classify_monster_attack_anim("It slashes cleanly with a rusted sword!") == "mon_slash"
    assert classify_monster_attack_anim("Arcane lightning", is_quantum=True) == "mon_lightning"
    assert classify_monster_attack_anim("Quantum Storm", is_quantum=True) == "mon_quantum"

    # Every physical attack phrase across all 87 monsters maps cleanly into a valid monster VFX family
    from sauengard.gfx.combat_anim import _MONSTER_ALL_FAMILIES
    seen_families: set[str] = set()
    for m in app.data.monsters_data["monsters"].values():
        for slot in m.get("attacks", []):
            fam = classify_monster_attack_anim(slot.get("phrase", ""), is_quantum=False)
            assert fam in _MONSTER_ALL_FAMILIES
            seen_families.add(fam)
    assert _MONSTER_PHYSICAL_FAMILIES.issubset(seen_families)

    # Each family queues a monster_attack beat, drives windup -> strike poses, and renders VFX with zero errors
    surf = pygame.Surface((240, 180), pygame.SRCALPHA)
    for eff in sorted(_MONSTER_PHYSICAL_FAMILIES):
        anim = CombatAnimManager()
        anim.enqueue_from_events(
            [CombatFxEvent("damage", "player", 12, (220, 50, 50), "-12", source="monster", effect_id=eff)],
            player_tile=(1, 1),
            monster_tile=(2, 1),
        )
        assert any(b.kind == "monster_attack" and b.effect_id == eff for b in anim.beats)
        assert anim.is_blocking_input()
        anim.update(0.05)
        p_wind, _, _ = anim.monster_pose_and_offset()
        assert p_wind in ("windup", "slam_up")
        anim.update(0.16)
        p_strike, mdx, _ = anim.monster_pose_and_offset()
        assert p_strike in ("lunge", "bite", "tail_whip", "tail_spin", "slam_down")
        assert mdx < 0  # Lunging left from tile (2,1) toward player at (1,1)
        anim.draw_world_vfx(surf, lambda tx, ty: (int(tx * 56), int(ty * 56)), 56)

    # Blocked attacks ALSO trigger monster_attack + delayed player_block!
    anim_blk = CombatAnimManager()
    anim_blk.enqueue_from_events(
        [CombatFxEvent("miss", "player", 0, (195, 208, 225), "BLOCKED", source="monster", effect_id="shield_block:mon_claw")],
        player_tile=(1, 1),
        monster_tile=(2, 1),
    )
    assert any(b.kind == "monster_attack" and b.effect_id == "mon_claw" for b in anim_blk.beats)
    assert any(b.kind == "player_block" and b.effect_id == "shield_block" for b in anim_blk.beats)

    # All monster combat poses transform sprites cleanly with zero exceptions
    gnoll = app.assets.get_monster_sprite("Gnoll", flip_x=True)
    for pose_name in ("windup", "lunge", "bite", "tail_whip", "slam_up", "slam_down", "hit_flash"):
        posed, _, _ = apply_monster_combat_pose(gnoll, pose_name, flip_x=True)
        assert posed.get_width() > 0 and posed.get_height() > 0


def test_wave2_monster_ranged_breath_quantum_and_status_animations() -> None:
    """Wave 2: All 10 ranged, elemental breath, lightning, Quantum, spectral & status VFX families + 3 poses."""
    from sauengard.core.combat import classify_monster_attack_anim
    from sauengard.core.events import CombatFxEvent
    from sauengard.gfx.combat_anim import (
        CombatAnimManager,
        _MONSTER_ALL_FAMILIES,
        _MONSTER_WAVE2_FAMILIES,
    )
    from sauengard.gfx.monster_motion import apply_monster_combat_pose

    app = SauengardApp(width=1280, height=760)

    # 1. Classification across all Wave-2 families + false-positive guards
    assert classify_monster_attack_anim("It breathes forth a torrent of roaring fire!") == "mon_breath_fire"
    assert classify_monster_attack_anim("A frigid blast of ice and hail tears through the air!", is_quantum=True) == "mon_breath_frost"
    assert classify_monster_attack_anim("It spews a gout of corrosive green acid!") == "mon_breath_acid"
    assert classify_monster_attack_anim("Forked lightning crackles from its claws!") == "mon_lightning"
    assert classify_monster_attack_anim("It unleashes a devastating Quantum Torrent!", is_quantum=True) == "mon_quantum"
    assert classify_monster_attack_anim("Its cold spectral embrace drains your warmth!") == "mon_spectral"
    assert classify_monster_attack_anim("It hurls a massive jagged boulder at you!") == "mon_ranged"

    # False-positive guards: melee phrases containing misleading words stay physical!
    assert classify_monster_attack_anim("It strikes with lightning speed and iron claws!") == "mon_claw"
    assert classify_monster_attack_anim("It swings its sling to bludgeon your helm!") == "mon_slam"
    assert classify_monster_attack_anim("It darts forward and hacks with a rusted blade!") == "mon_slash"

    # 2. Every single attack + quantum_attack across all 87 monsters maps cleanly into _MONSTER_ALL_FAMILIES
    seen_all: set[str] = set()
    for m in app.data.monsters_data["monsters"].values():
        for slot in m.get("attacks", []):
            fam = classify_monster_attack_anim(slot.get("phrase", ""), is_quantum=False)
            assert fam in _MONSTER_ALL_FAMILIES
            seen_all.add(fam)
        for q_slot in m.get("quantum_attacks", []):
            q_phrase = q_slot.get("phrase", "") if isinstance(q_slot, dict) else str(q_slot)
            fam = classify_monster_attack_anim(q_phrase, is_quantum=True)
            assert fam in _MONSTER_ALL_FAMILIES
            seen_all.add(fam)
    # All non-status Wave-2 families must be hit across the 87-monster catalog
    expected_catalog_w2 = {
        "mon_breath_fire",
        "mon_breath_frost",
        "mon_breath_acid",
        "mon_lightning",
        "mon_quantum",
        "mon_spectral",
        "mon_ranged",
    }
    assert expected_catalog_w2.issubset(seen_all), f"Missing families: {expected_catalog_w2 - seen_all}"

    # 3. Every Wave-2 family sequences cleanly in CombatAnimManager, drives proper poses, and renders without error
    surf = pygame.Surface((280, 200), pygame.SRCALPHA)
    for eff in sorted(_MONSTER_WAVE2_FAMILIES):
        anim = CombatAnimManager()
        kind = "status" if eff == "mon_paralyze" else "damage"
        anim.enqueue_from_events(
            [CombatFxEvent(kind, "player", 18, (220, 90, 220), "-18", source="monster", effect_id=eff)],
            player_tile=(1, 1),
            monster_tile=(3, 1),
        )
        assert any(b.kind == "monster_attack" and b.effect_id == eff for b in anim.beats), f"No beat for {eff}"
        assert anim.is_blocking_input()
        anim.update(0.06)
        p_early, _, _ = anim.monster_pose_and_offset()
        if eff in ("mon_breath_fire", "mon_breath_frost", "mon_breath_acid"):
            assert p_early == "breath_rear"
        elif eff == "mon_ranged":
            assert p_early == "windup"
        elif eff == "mon_machine_gun":
            assert p_early == "mg_burst"
        else:
            assert p_early == "cast_windup"

        anim.update(0.22)
        p_peak, _, _ = anim.monster_pose_and_offset()
        if eff in ("mon_breath_fire", "mon_breath_frost", "mon_breath_acid"):
            assert p_peak == "breath_blast"
        elif eff == "mon_ranged":
            assert p_peak == "lunge"
        elif eff == "mon_machine_gun":
            assert p_peak == "mg_burst"
        else:
            assert p_peak == "cast_arcane"
        anim.draw_world_vfx(surf, lambda tx, ty: (int(tx * 56), int(ty * 56)), 56)

    # 4. Resisted Wave-2 spells and follow-up paralysis cues both queue cleanly
    anim_res = CombatAnimManager()
    anim_res.enqueue_from_events(
        [CombatFxEvent("miss", "player", 0, (165, 215, 255), "RESISTED", source="monster", effect_id="resist:mon_quantum")],
        player_tile=(1, 1),
        monster_tile=(2, 1),
    )
    assert any(b.kind == "monster_attack" and b.effect_id == "mon_quantum" and b.outcome == "miss" for b in anim_res.beats)

    anim_para = CombatAnimManager()
    anim_para.enqueue_from_events(
        [
            CombatFxEvent("damage", "player", 9, (220, 50, 50), "-9", source="monster", effect_id="mon_claw"),
            CombatFxEvent("status", "player", 0, (240, 215, 145), "PARALYZED!", source="monster", effect_id="mon_paralyze"),
        ],
        player_tile=(1, 1),
        monster_tile=(2, 1),
    )
    assert any(b.kind == "monster_attack" and b.effect_id == "mon_claw" for b in anim_para.beats)
    assert any(b.kind == "monster_attack" and b.effect_id == "mon_paralyze" for b in anim_para.beats)

    # 5. All new Wave-2 poses transform sprites cleanly with zero exceptions
    dragon = app.assets.get_monster_sprite("AdultRedDragon", flip_x=True)
    for pose_name in ("cast_windup", "cast_arcane", "breath_rear", "breath_blast"):
        posed, _, _ = apply_monster_combat_pose(dragon, pose_name, flip_x=True)
        assert posed.get_width() > 0 and posed.get_height() > 0


def test_option_c_multiframe_boss_swings_and_specter_king_fixes() -> None:
    """Option C: True multi-frame Windup/Strike sprites for marquee bosses & Skeleton + SpecterKing spectral phrases."""
    from sauengard.core.combat import classify_monster_attack_anim

    app = SauengardApp(width=1280, height=760)

    # SpecterKing's immaterial hand & wicked energies classify cleanly as mon_spectral (never mon_slash)
    assert classify_monster_attack_anim("He places a cold, yet immaterial hand upon you for just a moment..") == "mon_spectral"
    assert classify_monster_attack_anim("He silently raises his hands, releasing dreadfully wicked energies!!") == "mon_spectral"

    # All 6 multi-frame characters load distinct Idle, Windup, and Strike sprites with height >= base height (no body shrink)
    for mid in ("SkeletonKing", "SpecterKing", "MorbidKing", "CrimsonGhost", "WickedQueenJannbrielle", "Skeleton"):
        idle = app.assets.get_monster_sprite(mid, flip_x=True)
        wind = app.assets.get_monster_attack_sprite(mid, "windup", flip_x=True)
        strike = app.assets.get_monster_attack_sprite(mid, "strike", flip_x=True)
        assert wind is not None and strike is not None, f"Missing multi-frame attack sprites for {mid}"
        assert wind.get_height() >= idle.get_height()
        assert strike.get_height() >= idle.get_height()
        assert pygame.image.tobytes(idle, "RGBA") != pygame.image.tobytes(wind, "RGBA")
        assert pygame.image.tobytes(wind, "RGBA") != pygame.image.tobytes(strike, "RGBA")

    # Single-frame monsters cleanly return None from get_monster_attack_sprite and fall back to pose + Option A blade VFX
    assert app.assets.get_monster_attack_sprite("Gnoll", "windup", flip_x=True) is None

    # Renderer draws both multi-frame boss poses and single-frame fallback poses with zero errors
    surf = pygame.Surface((240, 200), pygame.SRCALPHA)
    for mid in ("SkeletonKing", "SpecterKing", "Orc"):
        for pose in ("", "windup", "lunge", "cast_windup", "cast_arcane"):
            app.renderer._draw_monster_token(surf, 80, 90, mid, flip_x=True, in_combat=True, combat_pose=pose)


def test_wave3_boss_party_sweeps_and_archetype_death_collapses() -> None:
    """Wave 3: Multi-attack boss party sweeps (2+ victims) & all 6 archetype death collapses across all 87 monsters."""
    from sauengard.core.events import CombatFxEvent
    from sauengard.gfx.combat_anim import CombatAnimManager
    from sauengard.gfx.monster_motion import (
        DEATH_PROFILES,
        death_profile_for_monster,
        render_monster_death_collapse,
    )

    app = SauengardApp(width=1280, height=760)

    # 1. All 87 monsters map into the 6 death-collapse archetypes, and every archetype is represented
    seen_profiles: set[str] = set()
    for mid, mdata in app.data.monsters_data["monsters"].items():
        prof = death_profile_for_monster(mid)
        assert prof in DEATH_PROFILES
        seen_profiles.add(prof)
    assert seen_profiles == set(DEATH_PROFILES)

    # Spot-check iconic archetypes across all 10 bespoke death profiles
    assert death_profile_for_monster("SkeletonKing") == "shatter_bones"
    assert death_profile_for_monster("BoneBehemoth") == "shatter_bones"
    assert death_profile_for_monster("Mummy") == "bandage_unravel"
    assert death_profile_for_monster("Ghoul") == "rot_collapse"
    assert death_profile_for_monster("SpecterKing") == "spectral_dissolve"
    assert death_profile_for_monster("CrimsonGhost") == "spectral_dissolve"
    assert death_profile_for_monster("Doppelganger") == "water_melt"
    assert death_profile_for_monster("Cultist") == "cultist_fall"
    assert death_profile_for_monster("WickedQueenJannbrielle") == "arcane_implode"
    assert death_profile_for_monster("ObsidianLich") == "arcane_implode"
    assert death_profile_for_monster("AdultRedDragon") == "colossal_topple"
    assert death_profile_for_monster("Widow") == "ichor_burst"
    assert death_profile_for_monster("Orc") == "warrior_fall"

    # 2. Every death collapse renders cleanly across frac = 0.0..1.0 with zero errors
    surf = pygame.Surface((320, 260), pygame.SRCALPHA)
    samples = [
        ("SkeletonKing", "shatter_bones", False),
        ("Mummy", "bandage_unravel", False),
        ("Ghoul", "rot_collapse", False),
        ("SpecterKing", "spectral_dissolve", False),
        ("CrimsonGhost", "spectral_dissolve", True),
        ("Doppelganger", "water_melt", False),
        ("Cultist", "cultist_fall", False),
        ("WickedQueenJannbrielle", "arcane_implode", False),
        ("AdultRedDragon", "colossal_topple", False),
        ("Widow", "ichor_burst", False),
        ("Orc", "warrior_fall", False),
    ]
    for mid, expected_prof, is_cg in samples:
        tok = app.assets.get_monster_sprite(mid, flip_x=True)
        for frac in (0.05, 0.22, 0.45, 0.72, 0.95):
            render_monster_death_collapse(
                surf,
                tok,
                profile=expected_prof,
                frac=frac,
                tile_x=120,
                tile_y=120,
                ts=56,
                flip_x=True,
                is_crimson_ghost=is_cg,
            )

    # 3. Multi-attack boss hitting Hero + Allies promotes into a single unified `monster_sweep` beat across all sweep styles
    ally_tiles = {"torbron": (1, 0), "magnus": (1, 2), "sikira": (2, 2)}
    for eff in ("mon_breath_fire", "mon_lightning", "mon_quantum", "mon_slash", "mon_slam"):
        anim = CombatAnimManager()
        anim.enqueue_from_events(
            [
                CombatFxEvent("damage", "player", 18, (220, 60, 60), "-18", source="monster", effect_id=eff),
                CombatFxEvent("damage", "ally:torbron", 16, (220, 60, 60), "-16", source="monster", effect_id=eff),
                CombatFxEvent("crit", "ally:magnus", 26, (255, 190, 90), "-26", source="monster", effect_id=eff),
            ],
            player_tile=(1, 1),
            monster_tile=(3, 1),
            ally_tiles=ally_tiles,
        )
        sweeps = [b for b in anim.beats if b.kind == "monster_sweep"]
        assert len(sweeps) == 1, f"Expected 1 unified monster_sweep for {eff}, got {sweeps}"
        assert sweeps[0].effect_id == eff
        assert len(sweeps[0].extra_dst_tiles) == 2
        assert anim.is_blocking_input()
        anim.update(0.08)
        p_wind, _, _ = anim.monster_pose_and_offset()
        assert p_wind in ("windup", "slam_up", "breath_rear", "cast_windup")
        anim.update(0.24)
        p_act, _, _ = anim.monster_pose_and_offset()
        assert p_act in ("lunge", "slam_down", "breath_blast", "cast_arcane")
        anim.draw_world_vfx(surf, lambda tx, ty: (int(tx * 56), int(ty * 56)), 56)


def test_troglodyte_facing_and_spiral_stairs_descent_transition() -> None:
    """Verify Troglodyte/normalized sprites and all 3 Eye of the Beholder straight-staircase cutscenes (down, up-level, up-town)."""
    from sauengard.core.dungeon_gen import describe_location
    from sauengard.core.events import AudioEvent, LogEvent, StepResult

    app = SauengardApp(width=1280, height=760)
    for ckey in ("cutscene.stairs_descend", "cutscene.stairs_ascend_level", "cutscene.stairs_ascend_town"):
        assert ckey in app.assets.manifest.get("cutscenes", {}), f"Missing {ckey}"
        art = app.assets.get_artwork(ckey, 640, 360)
        assert art is not None and art.get_width() > 0

    # AudioManager exposes sfx_duration synced to stairs_descend.ogg (~1.35s)
    dur = app.audio.sfx_duration("stairs_descend", default=1.35)
    assert 1.1 <= dur <= 2.2

    # 1. Descending a level -> transition_kind='descend'
    eng = _new_playtest_engine(seed=21)
    app.engine = eng
    app.splash_active = False
    app.renderer.snap_to_player(eng)
    res = StepResult(
        mode=GameMode.EXPLORING,
        events=[AudioEvent("sfx", "stairs_descend", loop=False)],
    )
    app._consume_result(res)
    assert app._stairs_transition is not None
    assert app._stairs_transition["transition_kind"] == "descend"
    assert app._stairs_transition["depth"] == eng.floor.level

    # Mid-transition renders cleanly with zero exceptions and pauses movement
    app.update(0.45)
    assert app._stairs_transition is not None
    app.render_frame()

    # Auto-completes cleanly once the SFX duration elapses
    app.update(1.50)
    assert app._stairs_transition is None

    # Skipping early with Enter dismisses immediately
    app._consume_result(res)
    assert app._stairs_transition is not None
    assert app._stairs_transition["direction"] == "descend"
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="\r"))
    assert app._stairs_transition is None

    # 2. Ascending a dungeon floor (e.g. Depth 8 Dwarf Tunnels -> Depth 7) uses ascend_level & biome prose (zero 'spiral'!)
    eng.playtest_action("warp_depth", 8)
    sx8, sy8 = eng.floor.landmarks["staircase"]
    d8 = describe_location(eng.data, eng.floor, sx8, sy8)
    assert "spiral" not in d8.lower()
    assert "dwarven" in d8.lower()
    res_up_lvl = StepResult(
        mode=GameMode.EXPLORING,
        events=[
            AudioEvent("sfx", "stairs_descend", loop=False),
            LogEvent("You ascend the dwarven stairway back to Depth 7: The Abandoned Dwarf Tunnels (Depth 7).", "lore"),
        ],
    )
    app._consume_result(res_up_lvl)
    assert app._stairs_transition is not None
    assert app._stairs_transition["direction"] == "ascend"
    assert app._stairs_transition["transition_kind"] == "ascend_level"
    app.update(0.45)
    app.render_frame()
    app.update(1.50)
    assert app._stairs_transition is None

    # 3. Ascending back to the Town of Fieldenberg uses ascend_town (sunlit surface portal) & direction='ascend'
    eng.mode = GameMode.TOWN
    assert eng.player is not None
    eng.player.in_town = True
    app._consume_result(StepResult(mode=GameMode.TOWN, events=[AudioEvent("sfx", "stairs_descend", loop=False)]))
    assert app._stairs_transition is not None
    assert app._stairs_transition["direction"] == "ascend"
    assert app._stairs_transition["transition_kind"] == "ascend_town"
    app.update(0.45)
    app.render_frame()
    app.update(1.50)
    assert app._stairs_transition is None

    # Ghoul (rot_collapse) & Widow (ichor_burst) use muted dark-olive/venom tones (zero bright-red blood!)
    from sauengard.gfx.monster_motion import death_profile_for_monster, render_monster_death_collapse

    assert death_profile_for_monster("Ghoul") == "rot_collapse"
    assert death_profile_for_monster("Widow") == "ichor_burst"
    for prof_check in ("rot_collapse", "ichor_burst"):
        g_surf = pygame.Surface((220, 220), pygame.SRCALPHA)
        g_tok = pygame.Surface((40, 56), pygame.SRCALPHA)
        g_tok.fill((60, 90, 55, 255))
        render_monster_death_collapse(g_surf, g_tok, profile=prof_check, frac=0.65, tile_x=80, tile_y=80, ts=56)
        red_px = 0
        for y in range(g_surf.get_height()):
            for x in range(g_surf.get_width()):
                r, g, b, a = g_surf.get_at((x, y))
                if a > 40 and r > 150 and r > g + 60:
                    red_px += 1
        assert red_px == 0, f"Expected muted dark-olive/venom tones in {prof_check}, found {red_px} red pixels"


def test_ssi_splash_screen_forged_iron_and_level12_town_stairs() -> None:
    """Verify SSI Gold Box splash screen, forged iron Gothica-Book title, resize scaling, press-any-key, & torchlit staircase."""
    from sauengard.core.dungeon_gen import build_floor
    from sauengard.gfx.splash import render_forged_iron_title

    app = SauengardApp(width=1280, height=760)
    assert app.splash_active is True
    assert (app.data.root / "assets" / "splash_bg.png").is_file()
    assert (app.data.root / "assets" / "fonts" / "Gothica-Book.ttf").is_file()

    # Eiffel-Tower-colored bronze-iron ("Brun Tour Eiffel") title renders crisply with warm R > G > B metallic palette
    title_surf = render_forged_iron_title("SAUENGARD", app.data.root / "assets" / "fonts" / "Gothica-Book.ttf", 88)
    assert title_surf.get_width() > 200 and title_surf.get_height() > 50
    opaque_px = [
        title_surf.get_at((x, y))
        for y in range(0, title_surf.get_height(), 3)
        for x in range(0, title_surf.get_width(), 3)
        if title_surf.get_at((x, y)).a > 200
    ]
    assert opaque_px
    avg_r = sum(c.r for c in opaque_px) / len(opaque_px)
    avg_g = sum(c.g for c in opaque_px) / len(opaque_px)
    avg_b = sum(c.b for c in opaque_px) / len(opaque_px)
    assert avg_r > avg_g > avg_b, f"Expected warm Eiffel-Tower bronze-iron palette (R>G>B), got ({avg_r:.1f},{avg_g:.1f},{avg_b:.1f})"

    # Splash advances fade-in, drifting mist, & handles arbitrary window resizes cleanly with zero banner/artwork overlap
    app.update(0.8)
    app.render_frame()
    assert app.splash._banner_rect.bottom <= app.splash._art_rect.top, "Iron banner must sit above artwork so Queen's head is never obscured"
    # Verify oil-quenched blackened wrought iron slab background (dark charcoal-iron, warm R>=G>=B, never bright yellow-gold)
    bg_sample = app.splash._banner_surf.get_at((app.splash._banner_rect.width // 8, app.splash._banner_rect.height // 3))
    assert 18 <= bg_sample.r <= 80 and bg_sample.r >= bg_sample.g >= bg_sample.b, (
        f"Expected oil-quenched blackened iron slab background, got {bg_sample}"
    )
    # Verify raised cast-iron relief lettering in the center catches brighter rubbed iron-steel/torch highlights
    bw, bh = app.splash._banner_surf.get_size()
    center_peak = max(
        app.splash._banner_surf.get_at((x, y)).r
        for y in range(bh // 4, (bh * 3) // 4, 2)
        for x in range(bw // 3, (bw * 2) // 3, 2)
    )
    assert center_peak > bg_sample.r + 45, f"Expected raised iron relief highlight above slab, got peak R={center_peak} vs slab R={bg_sample.r}"
    app.screen = pygame.display.set_mode((1600, 900), pygame.RESIZABLE)
    app.update(1.2)
    app.render_frame()
    assert app.splash._banner_rect.bottom <= app.splash._art_rect.top
    assert app.splash_active is True

    # Modifier-only keys do not dismiss; pressing any regular key transitions to The Fall of Tinbar -> Welcome Screen
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_LSHIFT, mod=0, unicode=""))
    assert app.splash_active is True
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE, mod=0, unicode=" "))
    assert app.splash_active is False
    assert app.engine.mode == GameMode.CUTSCENE
    assert app.engine.current_cutscene is not None and app.engine.current_cutscene.cutscene_id == "introduction"
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    assert app.engine.mode == GameMode.TITLE
    app.render_frame()

    # Town staircases never spawn past Depth 2 across multiple seeds
    for seed in (11, 42, 138, 777):
        for lvl in range(3, 10):
            fl = build_floor(app.data, level=lvl, world_seed=seed)
            assert "town_staircase" not in fl.landmarks


def test_staircase_zork_level1_ascent_levels2_to_19_and_level20_lockin() -> None:
    """Level 1 stays barred (Zork 1 homage); Levels 2-19 allow ascending to N-1 with reverse cutscene; Level 20 locks you in."""
    from sauengard.core.dungeon_gen import describe_location

    app = SauengardApp(width=1280, height=760)
    eng = _new_playtest_engine(seed=33)
    assert eng.player is not None and eng.floor is not None

    # 1. Level 1 keeps Zork-1 barred & chained door prose and does NOT offer an ascent prompt (nor bogus iron cage prose)
    sx1, sy1 = eng.floor.landmarks["staircase"]
    d1 = describe_location(eng.data, eng.floor, sx1, sy1)
    assert "barred" in d1.lower() and "chained" in d1.lower()
    assert "iron cage" not in d1.lower()
    eng.player.x, eng.player.y = sx1, sy1
    res1 = eng.wait_turn()
    assert eng.current_prompt is None or eng.current_prompt.kind != "staircase_ascend"

    # 2. Level 4 opens a torchlit spiral staircase rising back to Depth 3 (NOT barred!)
    eng.playtest_action("warp_depth", 4)
    assert eng.floor is not None and eng.floor.level == 4
    sx4, sy4 = eng.floor.landmarks["staircase"]
    d4 = describe_location(eng.data, eng.floor, sx4, sy4)
    assert "barred" not in d4.lower()
    assert "depth 3" in d4.lower()

    # Waiting or stepping back onto Depth 4's staircase prompts [A] Ascend to Depth 3
    eng.player.x, eng.player.y = sx4, sy4
    eng.wait_turn()
    assert eng.current_prompt is not None and eng.current_prompt.kind == "staircase_ascend"

    # Choosing 'a' ascends cleanly to Depth 3's exit tile AND triggers reverse-angle ascending staircase cutscene!
    app.engine = eng
    app.splash_active = False
    res_up = eng.respond("a")
    app._consume_result(res_up)
    assert eng.floor.level == 3
    assert (eng.player.x, eng.player.y) == eng.floor.landmarks["exit"]
    assert app._stairs_transition is not None
    assert app._stairs_transition["direction"] == "ascend"
    assert app._stairs_transition["depth"] == 3
    app.update(0.45)
    app.render_frame()

    # 3. Level 20 (Wicked Queen Jannbrielle) slams & seals doors behind you — NO ascent prompt!
    eng.playtest_action("warp_depth", 20)
    assert eng.floor is not None and eng.floor.level == 20
    sx20, sy20 = eng.floor.landmarks["staircase"]
    d20 = describe_location(eng.data, eng.floor, sx20, sy20)
    assert "sealed" in d20.lower() and "wicked queen" in d20.lower()
    eng.player.x, eng.player.y = sx20, sy20
    eng.wait_turn()
    assert eng.current_prompt is None or eng.current_prompt.kind != "staircase_ascend"


def test_sad_cello_plays_from_launch_through_welcome_to_fall_of_tinbar(monkeypatch) -> None:
    """Verify sad_cello starts immediately on launch and carries seamlessly through Splash -> Welcome -> Fall of Tinbar."""
    loaded_tracks: list[str] = []
    orig_load = pygame.mixer.music.load

    def spy_load(path: str, *args, **kwargs):
        loaded_tracks.append(str(path))
        return orig_load(path, *args, **kwargs)

    monkeypatch.setattr(pygame.mixer.music, "load", spy_load)

    app = SauengardApp(width=1280, height=760)
    # 1. Immediately active as soon as the game opens on the splash screen
    assert app.splash_active is True
    assert app.audio._current_music_id == "sad_cello"
    loads_at_launch = len(loaded_tracks)

    # 2. Dismissing splash -> The Fall of Tinbar keeps sad_cello playing uninterrupted (no reload)
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE, mod=0, unicode=" "))
    assert app.splash_active is False
    assert app.engine.mode == GameMode.CUTSCENE
    assert app.engine.current_cutscene is not None
    assert app.engine.current_cutscene.cutscene_id == "introduction"
    assert app.audio._current_music_id == "sad_cello"
    assert len(loaded_tracks) == loads_at_launch

    # 3. Completing/dismissing The Fall of Tinbar -> Welcome Screen keeps the exact same sad_cello without restarting
    app.render_frame()
    while not app.modals.cutscene_reached_bottom:
        app._dispatch_button("cutscene_scroll_down")
        app.render_frame()
    app._dispatch_button("dismiss_cutscene")
    assert app.engine.mode == GameMode.TITLE
    assert app.splash_active is False
    assert app.audio._current_music_id == "sad_cello"
    assert len(loaded_tracks) == loads_at_launch

    # 4. Creating a hero on the Welcome Screen drops straight into Town of Fieldenberg with town music
    app.modals.name_input = "Alaric"
    app._dispatch_button("start_default")
    assert app.engine.mode == GameMode.TOWN
    assert app.audio._current_music_id == "town"

    # 5. Returning to Title Screen skips Splash/Intro and resumes sad_cello cleanly on Welcome Screen
    app._return_to_title(save_first=False)
    assert app.engine.mode == GameMode.TITLE
    assert app.splash_active is False
    assert app.audio._current_music_id == "sad_cello"


def test_mouse_navigation_targets_and_moves_to_monsters(monkeypatch) -> None:
    """Pointing/clicking/holding on a monster (including its upper body over a wall) targets and walks to engage it."""
    eng = _new_playtest_engine(seed=55)
    assert eng.player is not None and eng.floor is not None
    app = SauengardApp(width=1280, height=760, engine=eng)
    app.splash_active = False

    # Find a walkable tile with a wall directly north so a tall monster's head overlaps the wall tile!
    floor = eng.floor
    target_pair = None
    for y in range(2, floor.height - 2):
        for x in range(2, floor.width - 3):
            if (
                floor.is_walkable(x, y)
                and floor.is_walkable(x + 1, y)
                and floor.is_walkable(x + 2, y)
                and not floor.is_walkable(x + 2, y - 1)
            ):
                target_pair = ((x, y), (x + 2, y))
                break
        if target_pair is not None:
            break
    assert target_pair is not None
    (px, py), (gx, gy) = target_pair

    eng.player.x, eng.player.y = px, py
    floor.guardians.clear()
    floor.landmarks = {k: v for k, v in floor.landmarks.items() if v not in ((px, py), (px + 1, py), (gx, gy))}
    floor.guardians[(gx, gy)] = {"monster_id": "FrostGiant", "kind": "regular", "bonus_chest": False}
    eng._update_fov()
    eng._perception_rolls[(floor.floor_key, gx, gy)] = True
    app.renderer.snap_to_player(eng)
    app.render_frame()

    # 1. Pick a screen pixel on the tall monster's upper body overlapping the WALL tile (gx, gy - 1)
    sx, sy = app.renderer.tile_to_screen(app.viewport, gx, gy)
    tok = app.assets.get_monster_sprite("FrostGiant", flip_x=(px < gx))
    tw, th = tok.get_size()
    spr_x = sx + (app.renderer.ts - tw) // 2
    spr_y = sy + app.renderer.ts - th
    # Find an opaque pixel strictly above the base tile (inside wall tile gy - 1)
    head_pos = None
    for ly in range(0, max(1, sy - spr_y)):
        for lx in range(tw):
            if tok.get_at((lx, ly)).a > 128:
                head_pos = (spr_x + lx, spr_y + ly)
                break
        if head_pos is not None:
            break
    assert head_pos is not None, "Expected tall FrostGiant sprite to extend above its base tile onto the northern wall"
    assert app.renderer.screen_to_tile(app.viewport, head_pos) == (gx, gy - 1)

    # pick_world_target must lock onto (gx, gy) with is_monster=True even though raw tile is a wall!
    picked_tile, is_mon = app.renderer.pick_world_target(app.viewport, head_pos, eng)
    assert picked_tile == (gx, gy)
    assert is_mon is True

    # Hover rendering with crimson target reticle succeeds cleanly
    monkeypatch.setattr(pygame.mouse, "get_pos", lambda: head_pos)
    app.render_frame()

    # 2. Left-clicking the monster's upper body queues an A* path directly to (gx, gy) and engages the monster!
    app._handle_left_click(head_pos)
    assert app.path_queue and app.path_queue[-1] == (gx, gy)
    monkeypatch.setattr(pygame.mouse, "get_pressed", lambda _n=3: (False, False, False))
    for _ in range(30):
        app.update(0.05)
        if eng.active_monster is not None:
            break
    assert eng.active_monster is not None
    assert eng.mode in (GameMode.COMBAT, GameMode.PROMPT)

    # 3. Unidentified distant shadow_unknown monster must NOT leak is_monster=True
    eng.active_monster = None
    eng.active_guardian_pos = None
    eng.current_prompt = None
    eng.mode = GameMode.EXPLORING
    eng.player.x, eng.player.y = px, py
    floor.guardians[(gx, gy)] = {"monster_id": "FrostGiant", "kind": "regular", "bonus_chest": False}
    monkeypatch.setattr(eng, "is_tile_identified", lambda _x, _y: False)
    app.renderer.snap_to_player(eng)
    base_center = (sx + app.renderer.ts // 2, sy + app.renderer.ts // 2)
    picked_unid, is_mon_unid = app.renderer.pick_world_target(app.viewport, base_center, eng)
    assert picked_unid == (gx, gy)
    assert is_mon_unid is False


def test_no_ghost_modal_buttons_swallow_clicks_after_stairs_or_battle() -> None:
    """First mouse click immediately navigates after descending a staircase or dismissing a post-battle modal."""
    eng = _new_playtest_engine(seed=71)
    assert eng.player is not None and eng.floor is not None
    app = SauengardApp(width=1280, height=760, engine=eng)
    app.splash_active = False

    # 1. Trigger exit-descend prompt, render it (creating modal buttons right in the middle of the viewport), then descend!
    eng._prompt_descend_exit(1)
    assert eng.mode == GameMode.PROMPT
    app.render_frame()
    assert len(app.modals.buttons) >= 2
    old_btn_rects = [b.rect.copy() for b in app.modals.buttons]

    res = eng.respond("d")
    app._consume_result(res)
    assert eng.mode == GameMode.EXPLORING
    assert eng.floor.level == 2
    # Stale modal buttons must be cleared immediately and camera already snapped to Depth 2 staircase!
    assert app.modals.buttons == []
    assert app.renderer.is_gliding(eng) is False

    # During the fade-out tail (u >= 0.78) of the staircase cutscene, the VERY FIRST click both clears the overlay AND moves!
    assert app._stairs_transition is not None
    app._stairs_transition["age"] = app._stairs_transition["duration"] * 0.85
    app.render_frame()
    assert app.modals.buttons == []

    # Pick an adjacent walkable tile on Depth 2 and click it — even if its screen position overlaps old prompt rects!
    px, py = eng.player.x, eng.player.y
    adj_tile = next(
        (px + dx, py + dy)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
        if eng.floor.is_walkable(px + dx, py + dy)
    )
    ax, ay = app.renderer.tile_to_screen(app.viewport, adj_tile[0], adj_tile[1])
    click_pos = (ax + app.renderer.ts // 2, ay + app.renderer.ts // 2)
    app._handle_left_click(click_pos)
    assert app._stairs_transition is None
    assert app.path_queue == [adj_tile]

    # 2. Simulate post-battle victory prompt modal dismissed -> stale ghost rect in viewport must NEVER eat first click!
    from sauengard.core.events import PendingPrompt, PromptOption

    eng._set_prompt(
        PendingPrompt(
            kind="combat_victory",
            title="Victory!",
            body="You vanquished the Goblin!",
            options=[PromptOption("continue", "Continue")],
        ),
        lambda _c: (eng._clear_prompt(GameMode.EXPLORING) or []),
        return_mode=GameMode.EXPLORING,
    )
    app.render_frame()
    assert app.modals.buttons, "Victory prompt should populate Continue button"
    victory_btn_center = app.modals.buttons[0].rect.center

    # Dismiss victory prompt and immediately verify modals.buttons is empty and first click works!
    app._consume_result(eng.respond("continue"))
    assert eng.mode == GameMode.EXPLORING
    assert app.modals.buttons == []
    app.render_frame()
    assert app.modals.buttons == []

    # Even clicking directly on the exact pixel where the old Continue button sat (if walkable) routes to dungeon navigation!
    app.path_queue.clear()
    app._handle_left_click(click_pos)
    assert app.path_queue == [adj_tile]
    # Also verify old button rects don't hijack clicks even before render_frame runs
    assert all(app.modals.button_at(r.center) is None for r in old_btn_rects)
    assert app.modals.button_at(victory_btn_center) is None


def test_floor_hover_reticle_only_shown_at_standstill(monkeypatch) -> None:
    """Yellow floor target square appears only from a standstill; hidden while holding LMB or moving."""
    eng = _new_playtest_engine(seed=73)
    assert eng.player is not None and eng.floor is not None
    app = SauengardApp(width=1280, height=760, engine=eng)
    app.splash_active = False
    app.renderer.snap_to_player(eng)
    app.render_frame()

    px, py = eng.player.x, eng.player.y
    adj_tile = next(
        (px + dx, py + dy)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
        if eng.floor.is_walkable(px + dx, py + dy)
    )
    ax, ay = app.renderer.tile_to_screen(app.viewport, adj_tile[0], adj_tile[1])
    hover_pos = (ax + app.renderer.ts // 2, ay + app.renderer.ts // 2)

    captured_hovers: list[tuple[tuple[int, int] | None, bool]] = []
    orig_draw = app.renderer.draw

    def spy_draw(*args, **kwargs):
        captured_hovers.append((kwargs.get("hover_tile"), bool(kwargs.get("hover_is_monster", False))))
        return orig_draw(*args, **kwargs)

    monkeypatch.setattr(app.renderer, "draw", spy_draw)
    monkeypatch.setattr(pygame.mouse, "get_pos", lambda: hover_pos)

    # 1. At standstill with LMB released -> yellow floor hover tile IS shown
    monkeypatch.setattr(pygame.mouse, "get_pressed", lambda _n=3: (False, False, False))
    app._mouse_hold_active = False
    app.path_queue.clear()
    app._held_move_keys.clear()
    app.render_frame()
    assert captured_hovers[-1] == (adj_tile, False)

    # 2. Holding Left Mouse Button -> yellow floor hover tile is suppressed (None)
    monkeypatch.setattr(pygame.mouse, "get_pressed", lambda _n=3: (True, False, False))
    app._mouse_hold_active = True
    app.render_frame()
    assert captured_hovers[-1] == (None, False)

    # 3. Moving along path_queue with LMB released -> yellow floor hover tile stays hidden until standstill
    monkeypatch.setattr(pygame.mouse, "get_pressed", lambda _n=3: (False, False, False))
    app._mouse_hold_active = False
    app.path_queue = [adj_tile]
    app.render_frame()
    assert captured_hovers[-1] == (None, False)


def test_doppelganger_midbattle_shapeshift_rendering_vfx_and_reversion() -> None:
    """Verify Doppelganger & BerserkDoppelganger mid-battle shapeshifting, Option A forms, Option B +1 Hit, VFX, & death reversion."""
    from sauengard.core.combat import (
        _DOPPEL_EXCLUDED_MONSTERS,
        maybe_doppelganger_shapeshift,
        monster_turn_vs_player,
        spawn_monster_for_encounter,
    )
    from sauengard.core.dice import DiceRoller
    from sauengard.core.events import AudioEvent, CombatFxEvent, LogEvent

    app = SauengardApp(width=1280, height=760)
    app.splash_active = False
    eng = _new_playtest_engine(seed=138)
    app.engine = eng
    assert eng.player is not None and eng.floor is not None
    p = eng.player
    p.dungeon_level = 4
    # Recruit allies so all three Option A buckets (player, ally, monster) are active
    eng.playtest_action("recruit_allies")
    assert len(p.active_allies()) > 0

    rng = DiceRoller(seed=909)
    doppel = spawn_monster_for_encounter(eng.data, p, "regular", rng, monster_id="Doppelganger")
    berserk = spawn_monster_for_encounter(eng.data, p, "regular", rng, monster_id="BerserkDoppelganger")

    # 1. Both start in true form with is_doppelganger=True
    assert doppel.is_doppelganger is True
    assert berserk.is_doppelganger is True
    assert doppel.mimic_form is None
    assert berserk.mimic_form is None

    # 1b. Pure grimdark prose check: zero legacy absurd joke lines on Doppelganger or BerserkDoppelganger
    banned_jokes = ("rubber snake", "badminton", "saab 9000", "geodesic dome", "del toro", "stupid planes", "gray wig", "lizard hanging")
    for mid in ("Doppelganger", "BerserkDoppelganger"):
        raw_m = eng.data.monsters[mid]
        blob = " ".join(
            [str(a.get("phrase", "")) for a in (raw_m.get("attacks") or [])]
            + [str(f) for f in (raw_m.get("forms") or [])]
        ).lower()
        for joke in banned_jokes:
            assert joke not in blob, f"Legacy joke phrase {joke!r} found on {mid}"

    # 2. Bloodied (<50% HP) guarantees an immediate shift on the very next check
    doppel.hit_points = max(1, doppel.max_hit_points // 2)
    b_evs = maybe_doppelganger_shapeshift(eng.data, doppel, p, DiceRoller(seed=7))
    assert doppel.bloodied_shifted is True
    assert doppel.mimic_form is not None
    assert any(isinstance(e, AudioEvent) and e.track_id == "spell_mind" for e in b_evs)
    assert any(isinstance(e, LogEvent) and "METAMORPHOSIS!" in e.text for e in b_evs)
    assert any(isinstance(e, CombatFxEvent) and e.effect_id == "mon_shapeshift" for e in b_evs)

    # 3. Across repeated shifts: hits all 3 buckets (player, ally, monster), never repeats consecutively, never picks excluded bosses
    seen_kinds: set[str] = set()
    prev_key = doppel.last_mimic_key
    for _ in range(80):
        evs = maybe_doppelganger_shapeshift(eng.data, doppel, p, rng)
        if evs:
            assert doppel.mimic_form is not None
            cur_key = doppel.last_mimic_key
            assert cur_key != prev_key, f"Shifted into identical form twice in a row: {cur_key}"
            prev_key = cur_key
            kind = str(doppel.mimic_form["kind"])
            seen_kinds.add(kind)
            if kind == "monster":
                assert str(doppel.mimic_form["id"]) not in _DOPPEL_EXCLUDED_MONSTERS
    assert seen_kinds == {"player", "ally", "monster"}

    # 4. 100% form-matched attacks + distinct METAMORPHOSIS! combat beat before the newly shifted attack
    eng.active_monster = doppel
    eng.mode = GameMode.COMBAT
    eng.last_combat_tile = eng._pick_combat_tile(None)
    p.hit_points = p.maximum_hit_points
    p.invulnerable = True
    # Force a deterministic metamorphosis turn via bloodied trigger on a fresh Doppelganger
    d2 = spawn_monster_for_encounter(eng.data, p, "regular", DiceRoller(seed=11), monster_id="Doppelganger")
    d2.hit_points = max(1, d2.max_hit_points // 2)
    eng.active_monster = d2
    turn_evs = monster_turn_vs_player(d2, p, DiceRoller(seed=13), data=eng.data)
    assert len(turn_evs) > 0
    beats = eng._build_dramatic_turn_beats(
        d2, turn_evs, ally_events=[], is_opening=False, init_log=None, player_died=False
    )
    assert len(beats) >= 2, f"Expected separate METAMORPHOSIS! beat before strike, got {len(beats)}"
    assert beats[0][0] == "METAMORPHOSIS!"
    assert any(isinstance(e, CombatFxEvent) and e.effect_id == "mon_shapeshift" for e in beats[0][2])
    assert not any(isinstance(e, CombatFxEvent) and e.target == "player" for e in beats[0][2])
    assert beats[1][0] != "METAMORPHOSIS!"

    # Verify disguised melee attacks ALWAYS match the active disguise (never fallback to base monster.attacks)
    from sauengard.core.combat import _monster_melee_attack

    base_phrases = {str(a.get("phrase", "")) for a in d2.attacks}
    d2.to_hit_bonus = 40  # guarantee non-nat1 rolls hit so attack flavor logs emit
    for test_form in (
        {"kind": "player", "id": "hero", "label": p.name},
        {"kind": "ally", "id": "torbron", "label": "Tor'Bron"},
        {"kind": "monster", "id": "Minotaur", "label": "Minotaur"},
    ):
        d2.mimic_form = test_form
        checked_hits = 0
        for seed_i in range(1, 15):
            hit_evs = _monster_melee_attack(d2, p, DiceRoller(seed=seed_i), data=eng.data)
            if not any(isinstance(e, CombatFxEvent) and e.kind in ("damage", "crit") for e in hit_evs):
                continue
            checked_hits += 1
            combat_logs = [e.text for e in hit_evs if isinstance(e, LogEvent) and e.category == "combat"]
            assert combat_logs
            for line in combat_logs:
                assert line not in base_phrases, f"Disguised Doppelganger fell back to base attack: {line!r}"
                if test_form["kind"] == "monster":
                    assert "In the stolen guise of Minotaur" in line
        assert checked_hits >= 5

    eng.active_monster = doppel

    # 5. Visual rendering + HUD combat card + monster_morph VFX work cleanly for EVERY disguise kind (incl. webbed!)
    doppel.webbed_turns = 2
    for form in (
        None,
        {"kind": "player", "id": "hero", "label": p.name},
        {"kind": "ally", "id": "torbron", "label": "Tor'Bron"},
        {"kind": "monster", "id": "Minotaur", "label": "Minotaur"},
    ):
        doppel.mimic_form = form
        app.combat_anim.enqueue_from_events(
            [CombatFxEvent("status", "monster", 0, (192, 130, 255), "MORPH!", source="monster", effect_id="mon_shapeshift")],
            player_tile=(p.x, p.y),
            monster_tile=eng.last_combat_tile,
        )
        assert any(b.kind == "monster_morph" for b in app.combat_anim.beats)
        app.combat_anim.update(0.24)
        app.render_frame()
        app.combat_anim.clear()

    # 6. Classic AD&D death reversion in _resolve_combat_victory resets mimic_form to None and logs reversion
    doppel.mimic_form = {"kind": "player", "id": "hero", "label": p.name}
    doppel.hit_points = 0
    vic_evs = eng._resolve_combat_victory(grant_loot=True)
    assert doppel.mimic_form is None
    assert any(
        isinstance(e, LogEvent) and "dissolves into blackened water" in e.text and "true, hideous corpse" in e.text
        for e in vic_evs
    )


def test_inventory_and_shops_mouse_clickable_zero_numbering_and_controller_focus() -> None:
    """Inventory & Shops have zero numbered badges, ignore digit keys, respond to direct mouse clicks, and support Up/Down+Enter focus."""
    app = SauengardApp(width=1280, height=760)
    app.splash_active = False
    eng = _new_playtest_engine(seed=404)
    app.engine = eng
    assert eng.player is not None
    p = eng.player
    p.gold = 5000

    # 1. Equipment & Pack: Diablo/Fate spatial InventoryOverlay (zero hotkey badges, digit keys ignored, R-click equips, Esc exits)
    app._consume_result(eng.open_equipment_manager())
    app.render_frame()
    assert eng.current_prompt is not None and eng.current_prompt.kind == "equipment"
    assert app.inventory_ui.is_open and app.inventory_ui.mode == "gear"
    assert len(app.inventory_ui.buttons) >= 2
    assert all(b.hotkey == "" for b in app.inventory_ui.buttons)
    prev_weapon = p.wielded_weapon.name
    # Pressing '1' must do nothing (numbering system removed!)
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1, mod=0, unicode="1"))
    assert p.wielded_weapon.name == prev_weapon
    # Right-click the first weapon in the 10x4 pack grid to equip it directly
    first_entry = next(e for e in p.pack_grid.entries if e.item.item_type == "Weapons")
    inv = app.inventory_ui
    fx = inv.pack_grid_rect.x + first_entry.gx * inv.pack_cell_px + inv.pack_cell_px // 2
    fy = inv.pack_grid_rect.y + first_entry.gy * inv.pack_cell_px + inv.pack_cell_px // 2
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=(fx, fy)))
    assert p.wielded_weapon.name != prev_weapon
    # Escape exits cleanly
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    assert eng.current_prompt is None and not app.inventory_ui.is_open

    # 2. Lucino's Blacksmith: Diablo MerchantOverlay (Option 1: R-click on Pack equips/swaps safely; Shift+L-click sells!)
    app._consume_result(eng.open_blacksmith())
    app.render_frame()
    assert app.merchant_ui.is_open and app.merchant_ui.merchant == "blacksmith"
    assert all(b.hotkey == "" for b in app.merchant_ui.buttons)
    gold_before = p.gold
    w_before = p.wielded_weapon.name
    pe = next(e for e in p.pack_grid.entries if e.item.item_type == "Weapons")
    px = app.merchant_ui.pack_grid_rect.x + pe.gx * app.merchant_ui.pack_cell_px + app.merchant_ui.pack_cell_px // 2
    py = app.merchant_ui.pack_grid_rect.y + pe.gy * app.merchant_ui.pack_cell_px + app.merchant_ui.pack_cell_px // 2
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=(px, py)))
    assert p.gold == gold_before  # Option 1 guardrail: R-click never accidentally sells!
    assert p.wielded_weapon.name != w_before
    # Shift+Left-Click sells the swapped weapon in Pack cleanly
    app.merchant_ui.handle_left_down((px, py), eng, shift=True)
    assert p.gold > gold_before

    # 3. Jahns' Quantum Chemist: Diablo MerchantOverlay (zero numbering, direct click buys potion, portrait loads cleanly)
    app._consume_result(eng.open_chemist())
    app.render_frame()
    assert app.merchant_ui.is_open and app.merchant_ui.merchant == "chemist"
    assert all(b.hotkey == "" for b in app.merchant_ui.buttons)
    jahns_art = app.assets.get_artwork("portrait.jahns", 200, 260)
    assert jahns_art is not None and jahns_art.get_width() > 100
    from sauengard.core.inventory import total_consumable_count

    pots_before = total_consumable_count(p, "potions_of_healing")
    heal_slot = next(s for s in app.merchant_ui.ware_slots if s[1] == "potions_of_healing")
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=heal_slot[5].center))
    assert total_consumable_count(p, "potions_of_healing") == pots_before + 1


def test_hidden_teleporter_vfx_level_shift_and_multicolored_cube_34_33_33() -> None:
    """Verify 2-phase Teleporter VFX, ±1 depth warp modals, and Multicolored Cube (prop art, Study, 34/33/33 outcomes)."""
    from sauengard.core.events import AudioEvent, StepResult

    app = SauengardApp(width=1280, height=760)
    app.splash_active = False
    eng = _new_playtest_engine(seed=777)
    app.engine = eng
    assert eng.player is not None
    p = eng.player

    # 1. Depth 3 has a hidden teleporter; bespoke SFX & prop PNGs exist
    eng.playtest_action("warp_depth", "3")
    assert eng.floor is not None
    assert "teleporter" in eng.floor.landmarks
    assert (app.data.root / "assets" / "props" / "quantum_cube.png").is_file()
    assert (app.data.root / "assets" / "sfx" / "teleporter_trap.ogg").is_file()
    assert (app.data.root / "assets" / "sfx" / "cube_chime.ogg").is_file()

    # 2. ±1 level warps (down to Depth 4, then up to Depth 3) trigger 2-phase VFX, teleporter_trap SFX, & unmissable centered modal
    for delta, expected_lvl, expected_phrase in (
        (1, 4, "DRAGGED TO DEPTH 4"),
        (-1, 3, "FLUNG UPWARD TO DEPTH 3"),
    ):
        evs = eng._execute_teleporter_warp(
            (p.x, p.y),
            allow_level_shift=True,
            source_label="Quantum Teleporter",
            revealed_now=True,
            forced_level_delta=delta,
        )
        assert eng.floor is not None and eng.floor.level == expected_lvl
        assert p.dungeon_level == expected_lvl
        assert any(isinstance(e, AudioEvent) and e.track_id == "teleporter_trap" for e in evs)
        assert eng.current_prompt is not None and eng.current_prompt.kind == "teleporter_warp"
        assert expected_phrase in eng.current_prompt.title
        assert eng.current_prompt.context.get("dock") != "bottom"
        # Feed through SauengardApp to verify 2-phase Departure & Arrival VFX rendering + deferred modal reveal
        app._consume_result(StepResult(mode=eng.mode, events=evs, prompt=eng.current_prompt))
        assert app._teleporter_fx is not None
        app.update(0.30)  # Phase 1 Departure vortex
        app.render_frame()
        app.update(0.55)  # Phase 2 Arrival implosion
        app.render_frame()
        app.update(0.80)  # Animation finishes & unmissable modal renders cleanly
        assert app._teleporter_fx is None
        app.render_frame()
        eng.respond("enter")
        assert eng.mode == GameMode.EXPLORING

    # 3. Multicolored Cube: Study button reveals resonance & disables re-study; cube renders while hovering
    eng.playtest_action("warp_depth", "4")
    assert eng.floor is not None
    cube_pos = eng.floor.landmarks.get("quantum_cube") or eng.floor.landmarks["staircase"]
    eng.floor.landmarks["quantum_cube"] = cube_pos
    p.x, p.y = cube_pos
    eng._update_fov()
    app.render_frame()  # Renders hovering multicolored cube + prismatic glow + automap marker cleanly!

    evs_cube, trig_cube = eng._handle_landmarks(eng.floor, cube_pos[0], cube_pos[1])
    assert trig_cube is True
    assert any(isinstance(e, AudioEvent) and e.track_id == "cube_chime" for e in evs_cube)
    assert eng.current_prompt is not None and eng.current_prompt.kind == "quantum_cube"
    assert eng.current_prompt.context.get("pointer_menu") is True
    app.render_frame()
    assert all(b.hotkey == "" for b in app.modals.buttons)

    # Study facets -> disables the Study option while leaving Touch & Leave active
    eng.respond("study")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "quantum_cube"
    study_opt = next(o for o in eng.current_prompt.options if o.key == "study")
    assert study_opt.enabled is False

    # Touching consumes the cube permanently on this floor
    eng.respond("touch")
    assert "level 4 quantum cube" in p.discovered_interactives
    app.render_frame()

    # 4. Verify 34% Boon / 33% Twist / 33% Bane statistical distribution cleanly
    counts = {"boon": 0, "twist": 0, "bane": 0}
    for i in range(600):
        res_bucket = eng._get_cube_resonance(f"sim_floor_{i}")
        counts[res_bucket] += 1
    assert 160 <= counts["boon"] <= 255, f"Unexpected boon count: {counts}"
    assert 155 <= counts["twist"] <= 250, f"Unexpected twist count: {counts}"
    assert 155 <= counts["bane"] <= 250, f"Unexpected bane count: {counts}"


def test_telengard_curiosity_budget_depth_gating_all_7_interactives_and_jenna_hints() -> None:
    """Verify rotating Curiosity Budget, Depth 5+ gating, all 7 new interactives (art, prompts, rendering), and Jenna rumors."""
    from sauengard.core.dungeon_gen import build_floor

    app = SauengardApp(width=1280, height=760)
    app.splash_active = False
    eng = _new_playtest_engine(seed=512)
    app.engine = eng
    assert eng.player is not None
    p = eng.player
    p.gold = 2000
    p.quantum_units = p.maximum_quantum_units

    all_curiosities = {
        "altar", "fountain", "throne", "quantum_cube",
        "grey_misty_cube", "iron_safe", "fallen_adventurer",
        "scrying_obelisk", "wishing_well", "black_mirror", "runic_forge",
    }
    new_seven = (
        "grey_misty_cube",
        "iron_safe",
        "fallen_adventurer",
        "scrying_obelisk",
        "wishing_well",
        "black_mirror",
        "runic_forge",
    )

    # 1. All 7 new grimdark RGBA prop PNGs exist and load cleanly
    for key in new_seven:
        assert (app.data.root / "assets" / "props" / f"{key}.png").is_file()
        assert app.assets.get_prop(key) is not None

    # 2. Rotating Curiosity Budget & Depth Gating across many seeds
    seen_d1: set[str] = set()
    seen_d3: set[str] = set()
    seen_d6: set[str] = set()
    for seed in range(1, 35):
        f1 = build_floor(app.data, level=1, world_seed=seed)
        c1 = set(f1.landmarks.keys()) & all_curiosities
        assert 2 <= len(c1) <= 3
        assert not (c1 & {"black_mirror", "runic_forge", "grey_misty_cube", "scrying_obelisk", "wishing_well", "quantum_cube"})
        seen_d1 |= c1

        f3 = build_floor(app.data, level=3, world_seed=seed)
        c3 = set(f3.landmarks.keys()) & all_curiosities
        assert 3 <= len(c3) <= 4
        assert not (c3 & {"black_mirror", "runic_forge"})
        seen_d3 |= c3

        f6 = build_floor(app.data, level=6, world_seed=seed)
        c6 = set(f6.landmarks.keys()) & all_curiosities
        assert 3 <= len(c6) <= 4
        seen_d6 |= c6

    assert {"fallen_adventurer", "iron_safe"} <= seen_d1
    assert {"grey_misty_cube", "scrying_obelisk", "wishing_well", "quantum_cube"} <= seen_d3
    assert {"black_mirror", "runic_forge"} <= seen_d6

    # 3. Exercise every one of the 7 interactives end-to-end (modal render, zero numbering, action resolution!)
    eng.playtest_action("warp_depth", "6")
    assert eng.floor is not None
    spot = eng.floor.landmarks["staircase"]
    p.x, p.y = spot

    # Grey Misty Cube: probe + render + enter_mist
    eng.floor.landmarks["grey_misty_cube"] = spot
    eng._update_fov()
    app.render_frame()
    eng._prompt_grey_misty_cube("level 6 grey misty cube")
    app.render_frame()
    assert all(b.hotkey == "" for b in app.modals.buttons)
    eng.respond("leave")

    # Iron Safe: render + leave
    eng.floor.landmarks["iron_safe"] = spot
    app.render_frame()
    eng._prompt_iron_safe("level 6 iron safe")
    app.render_frame()
    assert all(b.hotkey == "" for b in app.modals.buttons)
    eng.respond("leave")

    # Fallen Adventurer: read journal clue + salvage field kit (grounded secular recovery, no Spirit's Gratitude)
    eng.floor.landmarks["fallen_adventurer"] = spot
    app.render_frame()
    eng._prompt_fallen_adventurer("level 6 fallen adventurer")
    app.render_frame()
    assert all(b.hotkey == "" for b in app.modals.buttons)
    eng.respond("read")
    assert eng.current_prompt is not None and eng.current_prompt.kind == "fallen_adventurer"
    p.poisoned = True
    eng.respond("salvage")
    assert "level 6 fallen adventurer" in p.discovered_interactives
    assert p.poisoned is False
    assert eng.current_prompt is not None and eng.current_prompt.title == "Field Kit Salvaged"
    eng.respond("enter")

    # Scrying Obelisk: channel 2 QU reveals hidden teleporter & maps chambers!
    eng.floor.landmarks["scrying_obelisk"] = spot
    app.render_frame()
    eng._prompt_scrying_obelisk("level 6 scrying obelisk")
    app.render_frame()
    eng.respond("channel")
    assert "level 6 scrying obelisk" in p.discovered_interactives
    if "teleporter" in eng.floor.landmarks:
        assert "level 6 teleporter" in p.discovered_interactives
    eng.respond("enter")

    # Wishing Well: generous offering
    eng.floor.landmarks["wishing_well"] = spot
    app.render_frame()
    eng._prompt_wishing_well("level 6 wishing well")
    app.render_frame()
    eng.respond("generous")
    assert "level 6 wishing well" in p.discovered_interactives
    eng.respond("enter")

    # Black Mirror: render + leave
    eng.floor.landmarks["black_mirror"] = spot
    app.render_frame()
    eng._prompt_black_mirror("level 6 black mirror")
    app.render_frame()
    eng.respond("leave")

    # Ancient Runic Forge: temper equipped armor permanently +1 for HP + QU tithe!
    eng.floor.landmarks["runic_forge"] = spot
    app.render_frame()
    old_arm_bonus = p.armor.armor_bonus
    p.armor.armor_bonus = min(old_arm_bonus, 3)
    before_b = p.armor.armor_bonus
    p.hit_points = p.maximum_hit_points
    p.quantum_units = p.maximum_quantum_units
    eng._prompt_runic_forge("level 6 runic forge")
    app.render_frame()
    eng.respond("armor")
    assert p.armor.armor_bonus == before_b + 1
    assert "level 6 runic forge" in p.discovered_interactives
    eng.respond("enter")

    # 4. Jenna's tavern tips & banter include organic hints for the new Telengard interactives
    all_jenna_text = " ".join(
        list(app.data.lore_data.get("tavern_tips", []))
        + list(app.data.lore_data.get("bar_banter", {}).get("jenna_chat", []))
    ).lower()
    for phrase in ("grey misty cube", "multicolored", "iron safe", "obelisk", "wishing well", "black mirror", "runic"):
        assert phrase in all_jenna_text, f"Missing Jenna hint for {phrase}"


def test_pit_overhaul_archetypes_brutal_falls_rope_climb_ironwork_and_tinbar_crawl() -> None:
    """Verify 25% pit rarity, 4 pit archetypes + hoard/warden, brutal falls, 1-time hard rope climb, forged ironwork, & Tinbar crawl."""
    from sauengard.core.dungeon_gen import PIT_ARCHETYPES, build_floor, pit_archetype_for_floor, verify_connectivity
    from sauengard.gfx.splash import render_forged_iron_title

    app = SauengardApp(width=1280, height=760)
    data = app.data

    # 1. Pit rarity ~25% across a wide sample of regular floors (never 0%, never 100%)
    pit_hits = 0
    total_floors = 0
    for seed in range(1, 21):
        for lvl in range(1, 10):
            fl = build_floor(data, level=lvl, world_seed=seed, in_pit=False)
            total_floors += 1
            if "pit" in fl.landmarks:
                pit_hits += 1
    rate = pit_hits / total_floors
    assert 0.12 <= rate <= 0.40, f"Expected ~25% pit spawn rate, got {rate:.2%} ({pit_hits}/{total_floors})"

    # 2. All 4 Pit Archetypes generate connected floors with Quantum Hoard, Elite Pit Apex Warden, & themed prose
    seen_archetypes: set[str] = set()
    for seed in range(1, 25):
        for lvl in (1, 3, 6):
            arch = pit_archetype_for_floor(lvl, seed)
            if arch in seen_archetypes:
                continue
            pit = build_floor(data, level=lvl, world_seed=seed, in_pit=True)
            assert pit.is_pit is True
            assert pit.pit_archetype == arch
            assert PIT_ARCHETYPES[arch]["name"] in pit.name
            assert "pit_landing" in pit.landmarks and "elevator" in pit.landmarks
            assert "quantum_treasure_chest" in pit.landmarks
            assert verify_connectivity(pit, pit.landmarks["pit_landing"], pit.landmarks["elevator"])
            assert verify_connectivity(pit, pit.landmarks["pit_landing"], pit.landmarks["quantum_treasure_chest"])
            assert any(g.get("pit_warden") and g.get("kind") == "elite" for g in pit.guardians.values())
            seen_archetypes.add(arch)
            if len(seen_archetypes) == 4:
                break
        if len(seen_archetypes) == 4:
            break
    assert seen_archetypes == set(PIT_ARCHETYPES.keys())

    # 3. Brutal pit fall damage & 1-time hard Rope Climb (fail snaps rope; fresh pit succeeds back to main floor!)
    eng = GameEngine(data=data, rng=DiceRoller(seed=77))
    eng.new_game("Delver", world_seed=77, skip_intro=True)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    assert eng.player is not None and eng.floor is not None
    p = eng.player
    p.maximum_hit_points = 80
    p.hit_points = 80
    # Ensure pit exists on this test floor
    if "pit" not in eng.floor.landmarks:
        eng.floor.landmarks["pit"] = eng.floor.rooms[-1].center

    class _FixedRoller(DiceRoller):
        def __init__(self, d20_val: int) -> None:
            super().__init__(seed=77)
            self._d20_val = d20_val

        def d20(self) -> int:
            return self._d20_val

    # Rim check pass -> previews archetype sensory clue with clickable pointer_menu
    eng.rng = _FixedRoller(18)
    eng._trigger_pit(eng.floor, safe_edge=False)
    assert eng.current_prompt is not None and eng.current_prompt.kind == "pit"
    assert eng.current_prompt.context.get("pointer_menu") is True
    expected_arch = PIT_ARCHETYPES[pit_archetype_for_floor(1, 77)]["name"]
    assert expected_arch in eng.current_prompt.title
    eng.respond("s")

    # Failed footing -> brutal fall damage (>= 5 on Depth 1) + dramatic outcome card
    hp_before_fall = p.hit_points
    eng._finish(eng._enter_pit_now(fell=True))
    assert p.in_a_pit is True
    assert hp_before_fall - p.hit_points >= 5, "Pit falls must hurt much harder!"
    assert eng.current_prompt is not None and "Plummeted" in eng.current_prompt.title
    eng.respond("enter")

    # Render pit with dangling rope visual & themed Uncharted Pit banner
    app.engine = eng
    app.splash_active = False
    app.renderer.snap_to_player(eng)
    app.render_frame()

    # Wait on pit_landing -> offers 1-time hard Rope Climb (fail snaps rope & prevents retry!)
    eng.floor.guardians.clear()
    p.steps_since_wandering_check = -50
    eng.rng = _FixedRoller(2)
    eng.wait_turn()
    assert eng.current_prompt is not None and eng.current_prompt.kind == "pit_rope"
    hp_pre_slip = p.hit_points
    eng.respond("climb")
    assert p.in_a_pit is True
    assert p.hit_points < hp_pre_slip, "Failing the rope climb must deal bruising slip damage!"
    assert "level 1 pit rope used" in p.discovered_interactives
    eng.respond("enter")
    # Render again to verify snapped-rope coil path
    app.render_frame()
    # Waiting on pit_landing again does NOT re-offer the 1-time rope climb!
    eng.wait_turn()
    assert eng.current_prompt is None or eng.current_prompt.kind != "pit_rope"

    # Fresh Level 2 pit: rappel down -> succeed on DC 14 1-time Rope Climb -> back on main floor!
    p.in_a_pit = False
    p.dungeon_level = 2
    eng._load_current_floor(update_fov=False)
    eng._enter_pit_now(fell=False)
    assert p.in_a_pit is True
    assert "level 2 pit rappelled" in p.discovered_interactives
    eng.rng = _FixedRoller(20)
    eng._prompt_pit_rope_climb(eng.floor)
    eng.respond("climb")
    assert p.in_a_pit is False
    assert "level 2 pit rope used" in p.discovered_interactives

    # 4. Reworked grimdark forged ironwork title renders cleanly across sizes
    for sz in (64, 96):
        surf = render_forged_iron_title("SAUENGARD", data.root / "assets" / "fonts" / "Gothica-Book.ttf", sz)
        assert surf.get_width() > 200 and surf.get_height() > 40

    # 5. Fall of Tinbar crawl: Splash -> auto-crawl -> Pause/Resume toggle + Esc instant skip to Welcome Screen
    app2 = SauengardApp(width=1280, height=760)
    app2._dismiss_splash()
    assert app2.engine.mode == GameMode.CUTSCENE
    app2.render_frame()
    assert app2.modals.cutscene_crawl_active is True
    app2._dispatch_button("toggle_cutscene_crawl")
    assert app2.modals.cutscene_crawl_active is False
    app2._dispatch_button("toggle_cutscene_crawl")
    assert app2.modals.cutscene_crawl_active is True
    app2._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    assert app2.engine.mode == GameMode.TITLE
    assert app2.splash_active is False


def test_dungeon_interactive_separation_bottom_dock_camera_lift_and_reveal_beat() -> None:
    """Dungeon interactives keep upper viewport clear, step hero beside prop, lift camera, & hold a crisp arrival beat."""
    app = SauengardApp(width=1280, height=760)
    eng = GameEngine(data=app.data, rng=DiceRoller(seed=42))
    eng.new_game("Kael", world_seed=42, skip_intro=True)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    app.engine = eng
    app.splash_active = False
    assert eng.player is not None and eng.floor is not None
    p = eng.player
    fl = eng.floor
    fl.guardians.clear()
    p.steps_since_wandering_check = -50

    # Place Fallen Adventurer's Remains one walkable step away from player
    adj: tuple[int, int] | None = None
    adj_dir = "e"
    for dname, dx, dy in (("e", 1, 0), ("w", -1, 0), ("s", 0, 1), ("n", 0, -1)):
        if fl.is_walkable(p.x + dx, p.y + dy):
            adj = (p.x + dx, p.y + dy)
            adj_dir = dname
            break
    assert adj is not None
    fl.landmarks["fallen_adventurer"] = adj
    app.renderer.snap_to_player(eng)

    # 1. Step onto the prop -> hero starts gliding & arrival reveal beat holds back drawer briefly!
    res = eng.move(adj_dir)
    app._consume_result(res)
    assert eng.mode == GameMode.PROMPT and eng.current_prompt is not None
    assert eng.current_prompt.kind == "fallen_adventurer"
    assert app._defer_prompt_timer >= 0.40, "Walking onto an interactive prop must give a brief reveal beat!"

    # 2. Clicking the viewport during the reveal beat opens the drawer immediately!
    app.render_frame()
    app._handle_left_click(app.viewport.center)
    assert app._defer_prompt_timer == 0.0

    # 3. Render & update -> bottom-docked drawer (2-col buttons), hero steps beside prop, camera lifts above dock!
    for _ in range(18):
        app.render_frame()
        app.update(0.05)
    app.render_frame()

    assert app.modals.last_bottom_dock_h > 0, "Dungeon interactive prompt must dock at the bottom!"
    assert app.renderer._camera_dock_offset_px > 40.0, "Camera must lift hero & prop above the bottom drawer!"
    assert abs(app.renderer._hero_prop_shift_px[0]) >= 15.0, "Hero must visually step beside the prop, not cover it!"

    # All 4 buttons render in a compact 2x2 grid strictly in the lower half of the viewport
    assert len(app.modals.buttons) == 4
    distinct_xs = {b.rect.x for b in app.modals.buttons}
    distinct_ys = {b.rect.y for b in app.modals.buttons}
    assert len(distinct_xs) == 2 and len(distinct_ys) == 2, "4 dungeon interactive options should form a compact 2x2 grid!"
    for b in app.modals.buttons:
        assert b.rect.top > app.viewport.centery, "Bottom-docked buttons must stay cleanly below viewport center!"


def test_town_portal_animation_exiting_and_reentering_dungeon() -> None:
    """Verify 2-phase Town Portal animation & SFX when exiting dungeon via scroll and re-entering from Fieldenberg."""
    from sauengard.core.events import AudioEvent

    app = SauengardApp(width=1280, height=760)
    eng = GameEngine(data=app.data, rng=DiceRoller(seed=42))
    eng.new_game("Kael", world_seed=42, skip_intro=True)
    eng.enter_dungeon()
    eng.dismiss_cutscene()
    app.engine = eng
    app.splash_active = False
    app.renderer.snap_to_player(eng)
    app.render_frame()
    assert eng.player is not None

    # 1. Exiting dungeon via Scroll of Town Portal -> plays portal_warp & 2-phase to_town animation!
    res_exit = eng.use_consumable("p")
    assert eng.mode == GameMode.TOWN and eng.player.town_portal_exists is True
    assert any(isinstance(e, AudioEvent) and e.track_id == "portal_warp" for e in res_exit.events)
    app._consume_result(res_exit)
    assert app._town_portal_fx is not None
    assert app._town_portal_fx["direction"] == "to_town"
    app.update(0.35)  # Phase 1: portal tears open inside dungeon
    app.render_frame()
    app.update(0.65)  # Phase 2: portal closes on Fieldenberg cobblestone street
    app.render_frame()
    app.update(1.0)   # Finishes cleanly
    assert app._town_portal_fx is None

    # 2. Re-entering dungeon through the active Town Portal -> plays portal_warp & 2-phase to_dungeon animation!
    res_enter = eng.enter_dungeon()
    assert eng.mode == GameMode.EXPLORING and eng.player.town_portal_exists is False
    assert any(isinstance(e, AudioEvent) and e.track_id == "portal_warp" for e in res_enter.events)
    app._consume_result(res_enter)
    assert app._town_portal_fx is not None
    assert app._town_portal_fx["direction"] == "to_dungeon"
    app.update(0.35)  # Phase 1: stepping into portal in Fieldenberg
    app.render_frame()
    app.update(0.60)  # Phase 2: materializing in 2.5D dungeon as portal seals behind hero
    app.render_frame()
    # Pressing Space skips cleanly
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE, mod=0, unicode=" "))
    assert app._town_portal_fx is None


def test_bestiary_hides_undiscovered_beasts_until_encountered() -> None:
    """All beasts stay shrouded ('???', locked cry, '?' stats) until encountered in the dungeon."""
    app = SauengardApp(width=1280, height=760)
    eng = GameEngine(data=app.data, rng=DiceRoller(seed=42))
    eng.new_game("Kael", world_seed=42, skip_intro=True)
    app.engine = eng
    app.splash_active = False
    assert eng.player is not None

    # Fresh hero has discovered 0 beasts: Gnoll is hidden & cry button is disabled!
    app.modals.open_bestiary(eng)
    assert app.modals.is_bestiary_discovered(eng, "Gnoll") is False
    app.render_frame()
    cry_btn = next(b for b in app.modals.buttons if b.action_id == "bestiary_play_cry")
    assert cry_btn.enabled is False

    # Encountering a Goblin unlocks ONLY Goblin in the Bestiary (others remain hidden!)
    eng.player.encountered_monsters.append("Goblin")
    assert app.modals.is_bestiary_discovered(eng, "Goblin") is True
    assert app.modals.is_bestiary_discovered(eng, "Gnoll") is False
    app.modals.open_bestiary(eng)
    # Smart auto-select jumps to first discovered beast (Goblin)
    assert app.modals.selected_bestiary_entry(eng).id == "Goblin"
    app.render_frame()
    cry_btn2 = next(b for b in app.modals.buttons if b.action_id == "bestiary_play_cry")
    assert cry_btn2.enabled is True
    # Seen filter returns strictly the discovered beast(s)
    app.modals.set_bestiary_filter("discovered", eng)
    assert [e.id for e in app.modals.get_filtered_bestiary(eng)] == ["Goblin"]


def test_pit_fall_has_no_swinging_rope_and_matches_free_climb_text() -> None:
    """Falling into a pit without tying a rope shows no swinging hemp rope and uses free-climb phrasing."""
    app = SauengardApp(width=1280, height=760)
    eng = GameEngine(data=app.data, rng=DiceRoller(seed=99))
    eng.new_game("Aldric", world_seed=99, skip_intro=True)
    app.engine = eng
    app.splash_active = False
    eng.enter_dungeon()
    assert eng.player is not None
    eng.player.invulnerable = True

    # 1. Fall into the pit (fell=True) -> NO 'pit rappelled' tag, NO rope title/wording in prompt
    eng._enter_pit_now(fell=True)
    assert f"level {eng.player.dungeon_level} pit rappelled" not in eng.player.discovered_interactives
    eng._clear_prompt()
    assert eng.floor is not None and eng.floor.is_pit
    eng._prompt_pit_rope_climb(eng.floor)
    assert eng.current_prompt is not None
    assert "Free-Climb" in eng.current_prompt.title
    assert "Rope Climb" not in eng.current_prompt.title
    assert "Rope Climb" not in eng.current_prompt.options[0].label
    eng._clear_prompt()

    # Render pit_landing when fell=True vs fell=False and verify warm hemp rope pixels appear ONLY when rappelled
    plx, ply = eng.floor.landmarks["pit_landing"]
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        if eng.floor.is_walkable(plx + dx, ply + dy):
            eng.player.x, eng.player.y = plx + dx, ply + dy
            break
    eng._update_fov()
    app.renderer.snap_to_player(eng)
    app.renderer._time = 1.2
    app.render_frame()
    vp = pygame.Rect(450, 46, 830, 620)
    sx, sy = app.renderer.tile_to_screen(vp, plx, ply)
    shaft_rect = pygame.Rect(max(450, sx), max(46, sy - 44), 64, 50)

    def _count_hemp_pixels(surf: pygame.Surface) -> int:
        cnt = 0
        for px in range(surf.get_width()):
            for py in range(surf.get_height()):
                r, g, b, _ = surf.get_at((px, py))
                # Braided hemp rope has distinctly warm tan-gold chroma (r > 135, g > 105, r - b >= 45)
                if r >= 135 and g >= 105 and (r - b) >= 45:
                    cnt += 1
        return cnt

    fell_hemp = _count_hemp_pixels(app.screen.subsurface(shaft_rect).copy())

    # 2. Now rappel down with a secured rope (fell=False) -> swinging hemp rope IS rendered!
    eng._enter_pit_now(fell=False)
    assert f"level {eng.player.dungeon_level} pit rappelled" in eng.player.discovered_interactives
    eng.player.x, eng.player.y = plx + dx, ply + dy
    eng._update_fov()
    app.renderer.snap_to_player(eng)
    app.renderer._time = 1.2
    app.render_frame()
    rap_hemp = _count_hemp_pixels(app.screen.subsurface(shaft_rect).copy())

    assert fell_hemp == 0, f"Unroped pit fall should have 0 hemp rope pixels, saw {fell_hemp}"
    assert rap_hemp >= 40, f"Rappelled pit should render swinging braided rope, saw {rap_hemp} hemp pixels"


def test_non_combat_torn_journal_level_up_emits_choir() -> None:
    """Leveling up from reading a fallen adventurer's torn journal emits the 'Ahhhhhh!' choir (victory_stinger)."""
    from sauengard.core.events import AudioEvent

    eng = GameEngine(rng=DiceRoller(seed=77))
    eng.new_game("Aldric", world_seed=77, skip_intro=True)
    eng.enter_dungeon()
    assert eng.player is not None and eng.floor is not None

    # Set player 5 XP shy of Level 2 so the torn journal's +25 XP triggers a level-up!
    lvl2_xp = int(next(r["min_xp"] for r in eng.data.rules["level_table"] if int(r["level"]) == 2))
    eng.player.experience = max(0, lvl2_xp - 5)
    assert eng.player.level == 1

    eng._prompt_fallen_adventurer("level 1 fallen adventurer")
    res = eng.respond("read")
    assert eng.player.level == 2
    assert any(
        isinstance(ev, AudioEvent) and ev.channel == "sfx" and ev.track_id == "victory_stinger"
        for ev in res.events
    ), f"Expected victory_stinger choir on torn-journal level-up, got {res.events}"
    # Modal journal note should also reflect the level-up
    assert eng.current_prompt is not None and "LEVEL UP!" in eng.current_prompt.body


def test_field_kit_bracing_ac_and_exact_six_turn_duration() -> None:
    """Field Kit Salvaged genuinely adds +1 AC for 6 full turns, round-trips in saves, and reports actual HP/QU gains."""
    from sauengard.core.models import PlayerState

    eng = GameEngine(rng=DiceRoller(seed=88))
    eng.new_game("BracingHero", world_seed=88, skip_intro=True)
    eng.enter_dungeon()
    while eng.mode == GameMode.CUTSCENE:
        eng.dismiss_cutscene()
    assert eng.player is not None
    p = eng.player
    base_ac = p.armor_class

    # Case 1: Already at full HP & QU -> message honestly says already full, +1 AC Bracing lasts full 6 turns
    eng._prompt_fallen_adventurer("level 1 fallen adventurer A")
    eng.respond("salvage")
    assert eng.current_prompt is not None and eng.current_prompt.title == "Field Kit Salvaged"
    assert "HP & QU already full" in eng.current_prompt.body
    assert p.armor_class == base_ac + 1
    assert p.protection_effect is True
    assert p.protection_ac_bonus == 1
    assert p.protection_source == "BRACING"
    assert p.effective_protection_remaining() == 6

    # Save/load round-trip preserves AC bonus, remaining turns, and source label
    reloaded = PlayerState.from_dict(p.to_dict())
    assert reloaded.armor_class == base_ac + 1
    assert reloaded.effective_protection_remaining() == 6
    assert reloaded.protection_source == "BRACING"

    # Tick 5 turns: stays active with +1 AC and accurate countdown; 6th turn expires cleanly
    for expected_rem in (5, 4, 3, 2, 1):
        p.apply_end_of_turn_ticks()
        assert p.protection_effect is True
        assert p.armor_class == base_ac + 1
        assert p.effective_protection_remaining() == expected_rem

    expiry_logs = p.apply_end_of_turn_ticks()
    assert p.protection_effect is False
    assert p.armor_class == base_ac
    assert any("bracing loosens" in msg.lower() for _, msg in expiry_logs)

    # Case 2: Missing HP & QU -> message reports actual restored HP and QU
    p.hit_points = max(1, p.maximum_hit_points - 5)
    p.quantum_units = max(0, p.maximum_quantum_units - 1)
    expected_hp_gain = min(5, max(4, round(p.maximum_hit_points * 0.30)))
    eng._prompt_fallen_adventurer("level 1 fallen adventurer B")
    eng.respond("salvage")
    assert eng.current_prompt is not None
    assert f"+{expected_hp_gain} HP restored" in eng.current_prompt.body
    assert "+1 QU restored" in eng.current_prompt.body
    assert p.armor_class == base_ac + 1
    assert p.effective_protection_remaining() == 6



