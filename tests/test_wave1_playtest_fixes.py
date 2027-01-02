"""Regression tests for Wave 1 playtest fixes:
- F9 Playtest Sandbox climax buttons (Deaf Fall, Ghost Duel 1, Ghost Climax, Queen Fall, zero label truncation)
- Pee-wee sandbox spawn non-overlap and unlocked post-choice movement
- Boss Lairs (D20 Queen, D25 Deaf One, D26 Crimson Ghost): zero wandering/bounty spawns,
  always-present Queen on F9 warp, no bogus D20 throneroom encounter_the_party curio,
  and automatic threshold confrontation triggers
- Quantum Chest seamless retry and standing-tile re-interaction
- Multi-chest drops spreading onto distinct adjacent walkable tiles (no stacking)
- Scrying Obelisk 100% corridor/room map reveal, crisp prose, and zero Pit spawns
- Magnus Stormbringer standardized surname
"""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from sauengard.core.dungeon_gen import build_floor
from sauengard.core.engine import GameEngine, GameMode
from sauengard.core.models import Item


def _make_playtest_engine() -> GameEngine:
    eng = GameEngine(save_dir=None)
    eng.new_game("WaveOneHero")
    assert eng.player is not None
    eng.player.is_playtest = True
    eng.player.invulnerable = True
    return eng


def test_f9_climax_triggers_all_succeed_without_error() -> None:
    eng = _make_playtest_engine()
    res_deaf = eng.playtest_action("trigger_deaf_one_victory")
    assert eng.player is not None
    assert eng.player.deaf_one_slain is True
    assert eng.pending_deaf_one_fall is not None
    assert res_deaf.events

    res_g1 = eng.playtest_action("trigger_crimson_duel1_end")
    assert eng.player.crimson_ghost_stage >= 2
    assert res_g1.events

    res_g2 = eng.playtest_action("trigger_crimson_duel2_victory")
    assert res_g2.events
    # Duel 2 triggers the iconic 2-beat Cyclotrode surge prompt -> answering advances stage to 3 & grants Cyclotrode Shard!
    guard = 0
    while eng.mode == GameMode.PROMPT and eng.current_prompt is not None and guard < 6:
        eng.respond(eng.current_prompt.options[0].key)
        guard += 1
    assert eng.player.crimson_ghost_stage >= 3
    assert eng.player.has_cyclotrode_shard is True


def test_peewee_sandbox_never_overlaps_and_unlocks_movement() -> None:
    eng = _make_playtest_engine()
    eng.playtest_action("spawn_peewee")
    assert eng.player is not None and eng.floor is not None
    assert eng.peewee_actor is not None
    hero_pos = (eng.player.x, eng.player.y)
    pw_pos = tuple(eng.peewee_actor["tile"])
    assert pw_pos != hero_pos
    assert hero_pos not in [tuple(t) for t in eng.peewee_actor["patrol_tiles"]]

    # Interact and resolve choice -> current_prompt MUST be cleared & mode EXPLORING!
    eng.interact_peewee()
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None
    eng.respond("3")
    assert eng.current_prompt is None
    assert eng.mode == GameMode.EXPLORING


def test_boss_lairs_zero_stray_spawns_and_auto_threshold_triggers() -> None:
    eng = _make_playtest_engine()
    p = eng.player
    assert p is not None

    # 1. Queen's Hallway (D20): even after triggering Queen Fall earlier, F9 warp_lair restores her
    eng.playtest_action("trigger_queen_demise")
    assert "wicked_queen" in p.discovered_interactives
    eng.playtest_action("warp_lair", "queen_hallway")
    assert eng.floor is not None and eng.floor.level == 20
    assert "wicked_queen" not in p.discovered_interactives
    assert "encounter_the_party" not in eng.floor.landmarks
    # Zero wandering monsters allowed on D20
    assert eng._check_osr_wandering_monster(eng.floor, noise=True, die_override=1) == []
    # Crossing throneroom threshold (y=12 -> y=11) automatically triggers Queen confrontation
    p.x, p.y = 9, 12
    eng.step_to_tile(9, 11)
    assert eng.mode == GameMode.CUTSCENE
    assert eng.current_cutscene is not None
    assert eng.current_cutscene.cutscene_id.startswith("queen_confrontation")

    # 2. Deaf One's Rotunda (D25): first step north from (9, 13) -> (9, 12) triggers Deaf One confrontation immediately
    eng.playtest_action("warp_lair", "deaf_sanctum")
    assert eng.floor is not None and eng.floor.level == 25
    assert eng._check_osr_wandering_monster(eng.floor, noise=True, die_override=1) == []
    assert (p.x, p.y) == (9, 13)
    eng.step_to_tile(9, 12)
    assert eng.mode in (GameMode.COMBAT, GameMode.PROMPT)
    assert (p.x, p.y) == (9, 7)
    guard = 0
    while eng.mode == GameMode.PROMPT and eng.current_prompt is not None and guard < 12:
        eng.respond(eng.current_prompt.options[0].key)
        guard += 1
    assert eng.mode == GameMode.COMBAT
    assert eng.active_monster is not None and eng.active_monster.id == "TheDeafOne"

    # 3. Crimson Sanctum (D26): zero wandering monsters & first step north (9, 13) -> (9, 12) triggers Crimson Ghost
    eng.playtest_action("warp_lair", "crimson_sanctum")
    assert eng.floor is not None and eng.floor.level == 26
    assert eng._check_osr_wandering_monster(eng.floor, noise=True, die_override=1) == []
    assert (p.x, p.y) == (9, 13)
    eng.step_to_tile(9, 12)
    assert eng.mode in (GameMode.COMBAT, GameMode.PROMPT)
    assert (p.x, p.y) == (9, 7)
    guard = 0
    while eng.mode == GameMode.PROMPT and eng.current_prompt is not None and guard < 12:
        eng.respond(eng.current_prompt.options[0].key)
        guard += 1
    assert eng.mode == GameMode.COMBAT
    assert eng.active_monster is not None and eng.active_monster.id == "CrimsonGhost"


def test_two_dropped_chests_spread_onto_distinct_tiles() -> None:
    eng = _make_playtest_engine()
    eng.playtest_action("warp_depth", "3")
    assert eng.floor is not None and eng.player is not None
    fl = eng.floor
    # Find a walkable room tile with at least 2 walkable neighbors
    base_tile = None
    for rm in fl.rooms:
        cx, cy = rm.center
        if fl.is_walkable(cx, cy) and (cx, cy) != (eng.player.x, eng.player.y):
            base_tile = (cx, cy)
            break
    assert base_tile is not None
    t1 = eng._drop_hoard_chest(fl.floor_key, base_tile, "First chest")
    t2 = eng._drop_hoard_chest(fl.floor_key, base_tile, "Second chest")
    assert t1 != t2
    chests = eng.dropped_chests_on_floor()
    assert t1 in chests and t2 in chests
    assert chests[t1]["count"] == 1
    assert chests[t2]["count"] == 1


def test_scrying_obelisk_reveals_100pct_and_never_spawns_in_pits() -> None:
    eng = _make_playtest_engine()
    # 1. Verify NO pit archetype across 30 seeds/depths spawns scrying_obelisk
    for depth in range(1, 16):
        for seed in (101, 202, 303):
            pit_fl = build_floor(eng.data, depth, seed, in_pit=True)
            assert "scrying_obelisk" not in pit_fl.landmarks

    # 2. Verify Obelisk on a regular floor maps 100% of walkable tiles (rooms + corridors)
    eng.playtest_action("warp_depth", "4")
    assert eng.floor is not None and eng.player is not None
    fl = eng.floor
    p = eng.player
    p.quantum_units = max(p.quantum_units, 10)
    eng._prompt_scrying_obelisk(f"level {fl.level} scrying obelisk")
    res = eng.respond("channel")
    explored = {tuple(pt) for pt in p.explored_tiles.get(fl.floor_key, [])}
    walkable = {(x, y) for y in range(fl.height) for x in range(fl.width) if fl.is_walkable(x, y)}
    assert walkable.issubset(explored)
    # Verify crisp non-run-on punctuation
    q_logs = [ev.text for ev in res.events if hasattr(ev, "text") and "Pale cyan vision" in ev.text]
    assert q_logs and "shapes, The" not in q_logs[0]


def test_quantum_chest_standing_tile_reinteract_without_walking_away() -> None:
    eng = _make_playtest_engine()
    eng.playtest_action("warp_depth", "2")
    assert eng.floor is not None and eng.player is not None
    fl = eng.floor
    p = eng.player
    qpos = fl.landmarks.get("quantum_treasure_chest")
    if qpos is None:
        qpos = (p.x, p.y)
        fl.landmarks["quantum_treasure_chest"] = qpos
    p.x, p.y = qpos
    eng.mode = GameMode.EXPLORING
    eng.interact_current_tile()
    assert eng.mode == GameMode.PROMPT
    assert eng.current_prompt is not None
    assert eng.current_prompt.kind == "quantum_chest"


def test_magnus_stormbringer_standardized() -> None:
    eng = _make_playtest_engine()
    beats = eng.data.lore_data["cutscenes"]["queen_confrontation"]["beats"]
    titles = [b.get("title", "") for b in beats]
    assert "Magnus Stormbringer" in titles
    assert "Magnus Ironbrow" not in titles


def test_ash_crucible_deaf_cathedral_and_animated_climax_march(monkeypatch) -> None:
    """Verify D24 Ash Autokrator Crucible, reworked D25 Cathedral of Silence, all 6 bespoke props, and animated climax march with control freeze/unfreeze."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.gfx.app import SauengardApp

    app = SauengardApp(width=1280, height=760)
    try:
        app._consume_result(app.engine.new_game("Champion", world_seed=42))
        app.splash_active = False
        p = app.engine.player
        assert p is not None
        p.is_playtest = True

        # 1. All 6 new bespoke D24/D25 architectural props load cleanly
        for pkey in (
            "lair_cinder_furnace",
            "lair_imperial_standard",
            "lair_slag_cauldron",
            "lair_silence_bell_arch",
            "lair_organ_spire",
            "lair_mute_censer",
        ):
            s = app.assets.get_lair_prop(pkey)
            assert s.get_width() >= 28 and s.get_height() >= 48

        # 2. D24 Ash Autokrator Crucible loads handcrafted with AshAutokrator, zero stray spawns, and animated climax march!
        app._consume_result(app.engine.playtest_action("warp_lair", "ash_crucible"))
        assert app.engine.floor is not None and app.engine.floor.level == 24 and app.engine.floor.handcrafted
        assert app.engine.floor.landmark_monsters.get("exit_guardian") == "AshAutokrator"
        assert app.engine._check_osr_wandering_monster(app.engine.floor, noise=True, die_override=1) == []
        assert (p.x, p.y) == (9, 13)

        # Crossing threshold (9, 13) -> (9, 12) starts animated march (does NOT teleport immediately!)
        app._consume_result(app.engine.step_to_tile(9, 12))
        assert app._boss_march is not None
        assert (p.x, p.y) == (9, 12), "Hero must walk step-by-step instead of teleporting directly to (9, 7)!"

        # Controls are frozen while marching (keydowns ignored)
        app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_s, unicode="s", mod=0))
        assert (p.x, p.y) == (9, 12), "Movement keys must stay frozen during climax approach march"

        # Stepping time smoothly advances hero North step-by-step and unconditionally unfreezes controls on arrival!
        seen_ys = {p.y}
        for _ in range(120):
            app.update(1.0 / 30.0)
            seen_ys.add(p.y)
            if app._boss_march is None:
                break
        assert app._boss_march is None, "Controls MUST unfreeze when climax march finishes!"
        assert len(seen_ys) >= 4, f"Expected multi-tile walking progression, saw y-coords {sorted(seen_ys)}"
        assert (p.x, p.y) == (9, 7)
        assert app.engine.mode in (GameMode.COMBAT, GameMode.PROMPT)

        # 3. Reworked D25 Cathedral of Silence & preserved D26 Crimson Sanctum also march smoothly & unfreeze!
        for lair_id, expected_lvl in (("deaf_sanctum", 25), ("crimson_sanctum", 26)):
            app._consume_result(app.engine.playtest_action("warp_lair", lair_id))
            assert app.engine.floor is not None and app.engine.floor.level == expected_lvl
            app._consume_result(app.engine.step_to_tile(9, 12))
            assert app._boss_march is not None
            for _ in range(120):
                app.update(1.0 / 30.0)
                if app._boss_march is None:
                    break
            assert app._boss_march is None, f"Controls must unfreeze after {lair_id} march!"
            assert (p.x, p.y) == (9, 7)
            assert app.engine.mode in (GameMode.COMBAT, GameMode.PROMPT)
    finally:
        pygame.quit()


def test_phantasm_horror_vfx_and_climax_automap_hidden(monkeypatch) -> None:
    """Verify bespoke painted Phantasm horror VFX (tremor, camera shiver, hit/miss beats) and hidden automap in all 4 climax lairs."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.core.combat import spawn_monster_for_encounter
    from sauengard.gfx.app import SauengardApp
    from sauengard.gfx.combat_anim import CombatAnimBeat, SPELL_VFX_SPECS

    app = SauengardApp(width=1280, height=760)
    try:
        app._consume_result(app.engine.new_game("Champion", world_seed=42))
        app.splash_active = False
        p = app.engine.player
        assert p is not None
        p.is_playtest = True
        app._consume_result(app.engine.enter_dungeon())
        while app.engine.mode == GameMode.CUTSCENE:
            app.engine.dismiss_cutscene()

        # 1. Bespoke painted looming + shrieking apparition sprites load cleanly
        loom_s, shriek_s = app.assets.get_phantasm_vfx_frames()
        assert loom_s is not None and loom_s.get_width() >= 100 and loom_s.get_height() >= 100
        assert shriek_s is not None and shriek_s.get_width() >= 100 and shriek_s.get_height() >= 100

        # 2. Phantasm spec duration, monster terror tremor, camera shiver, and multi-beat live rendering
        spec = SPELL_VFX_SPECS["phantasm"]
        assert spec[0] == "phantasm" and spec[3] >= 1.0
        dur = spec[3]
        floor = app.engine.floor
        assert floor is not None
        ogre = spawn_monster_for_encounter(app.engine.data, p, "regular", app.engine.rng, monster_id="Ogre")
        ogre.x, ogre.y = p.x + 1, p.y
        app.engine.active_monster = ogre
        app.engine.last_combat_tile = (ogre.x, ogre.y)
        app.engine.mode = GameMode.COMBAT

        # Peak shriek hit: triggers terrified tremor AND camera micro-shiver
        app.combat_anim.clear()
        app.combat_anim.beats.append(
            CombatAnimBeat(
                kind="player_spell",
                effect_id="phantasm",
                outcome="hit",
                src_tile=(p.x, p.y),
                dst_tile=(ogre.x, ogre.y),
                delay=0.0,
                duration=dur,
                color=spec[1],
                age=dur * 0.46,
            )
        )
        tx, ty, flash = app.combat_anim.monster_impact_offset()
        sx, sy = app.combat_anim.blast_shake_offset()
        assert (tx, ty) != (0, 0) and flash is True
        assert (sx, sy) != (0, 0)
        for frac in (0.18, 0.35, 0.46, 0.84):
            app.combat_anim.beats[0].age = dur * frac
            app.render_frame()

        # Resisted (miss) Phantasm still renders cleanly without camera shake or hit recoil
        app.combat_anim.beats[0].outcome = "miss"
        app.combat_anim.beats[0].age = dur * 0.46
        assert app.combat_anim.monster_impact_offset() == (0, 0, False)
        assert app.combat_anim.blast_shake_offset() == (0, 0)
        app.render_frame()

        # 3. Automap renders on normal Depth 1 floor, but is COMPLETELY suppressed on all 4 climax boss lairs!
        app.combat_anim.clear()
        app.engine.active_monster = None
        app.engine.mode = GameMode.EXPLORING
        app.show_automap = True

        automap_calls: list[int] = []
        orig_draw_automap = app.renderer._draw_automap

        def _spy_draw_automap(surface, viewport, engine):
            automap_calls.append(engine.floor.level if engine.floor else -1)
            return orig_draw_automap(surface, viewport, engine)

        monkeypatch.setattr(app.renderer, "_draw_automap", _spy_draw_automap)

        # Normal floor (Depth 1): automap MUST render when show_automap=True
        app.render_frame()
        assert 1 in automap_calls, "Automap should still render on standard dungeon floors!"

        # All 4 climax boss lairs (D20 Queen, D24 Ash Crucible, D25 Deaf One, D26 Crimson Ghost): ZERO automap!
        automap_calls.clear()
        for lair_id, expected_lvl in (
            ("queen_hallway", 20),
            ("ash_crucible", 24),
            ("deaf_sanctum", 25),
            ("crimson_sanctum", 26),
        ):
            app._consume_result(app.engine.playtest_action("warp_lair", lair_id))
            assert app.engine.floor is not None and app.engine.floor.level == expected_lvl
            app._boss_march = None
            app.engine.pending_boss_march = None
            app.render_frame()
            assert expected_lvl not in automap_calls, f"Automap must be hidden in climax lair {lair_id} (D{expected_lvl})!"
            # Also confirm direct renderer.draw(..., show_automap=True) enforces suppression
            app.renderer.draw(app.screen, app.viewport, app.engine, show_automap=True)
            assert expected_lvl not in automap_calls, f"Direct renderer.draw must hide automap on D{expected_lvl}!"
    finally:
        pygame.quit()


def test_all_29_quantum_spell_vfx_and_painted_sprites(monkeypatch) -> None:
    """Verify all 11 bespoke painted VFX sprites load cleanly and all 29 Quantum Spells render smoothly across early/peak/late beats."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.core.combat import spawn_monster_for_encounter
    from sauengard.gfx.app import SauengardApp
    from sauengard.gfx.combat_anim import CombatAnimBeat, SPELL_VFX_SPECS

    app = SauengardApp(width=1280, height=760)
    try:
        app._consume_result(app.engine.new_game("Champion", world_seed=42))
        app.splash_active = False
        app._consume_result(app.engine.enter_dungeon())
        while app.engine.mode == GameMode.CUTSCENE:
            app.engine.dismiss_cutscene()

        # 1. All 11 bespoke painted VFX sprites registered in manifest load cleanly
        for key in (
            "phantasm_loom",
            "phantasm_shriek",
            "moon_crusher",
            "skeletal_remains",
            "fear_dread",
            "petrify_stone",
            "quantum_web",
            "celestial_sigil",
            "inferno_flame",
            "water_vortex",
            "ice_blizzard",
            "death_soul_rend",
            "void_singularity",
        ):
            s = app.assets.get_vfx_sprite(key)
            assert s is not None and s.get_width() >= 48 and s.get_height() >= 48, f"Missing/tiny VFX sprite: {key}"

        # 2. Vortex is properly Water-colored (blue-dominant, matching data/spells.json)
        v_fam, v_c1, v_c2, _, _ = SPELL_VFX_SPECS["vortex"]
        assert v_fam == "vortex" and v_c1[2] > v_c1[0] and v_c2[2] >= v_c2[0]

        # 3. Render every single one of the 29 Quantum Spells cleanly across early, peak, & late beats
        assert len(SPELL_VFX_SPECS) == 29
        p = app.engine.player
        assert p is not None
        ogre = spawn_monster_for_encounter(app.engine.data, p, "regular", app.engine.rng, monster_id="Ogre")
        ogre.x, ogre.y = p.x + 1, p.y
        app.engine.active_monster = ogre
        app.engine.last_combat_tile = (ogre.x, ogre.y)
        app.engine.mode = GameMode.COMBAT

        for sid, (_fam, c1, _c2, dur, self_tgt) in SPELL_VFX_SPECS.items():
            dst = (p.x, p.y) if self_tgt else (ogre.x, ogre.y)
            for frac in (0.18, 0.50, 0.84):
                app.combat_anim.clear()
                app.combat_anim.beats.append(
                    CombatAnimBeat(
                        kind="player_spell",
                        effect_id=sid,
                        outcome="hit",
                        src_tile=(p.x, p.y),
                        dst_tile=dst,
                        delay=0.0,
                        duration=dur,
                        color=c1,
                        age=dur * frac,
                    )
                )
                app.render_frame()

        # 4. Heavyweight cataclysms (Moon Crusher, Spoken Word) trigger crisp camera shake at peak
        app.combat_anim.clear()
        app.combat_anim.beats.append(
            CombatAnimBeat(
                kind="player_spell",
                effect_id="moon_crusher",
                outcome="hit",
                src_tile=(p.x, p.y),
                dst_tile=(ogre.x, ogre.y),
                delay=0.0,
                duration=SPELL_VFX_SPECS["moon_crusher"][3],
                color=SPELL_VFX_SPECS["moon_crusher"][1],
                age=SPELL_VFX_SPECS["moon_crusher"][3] * 0.65,
            )
        )
        assert app.combat_anim.blast_shake_offset() != (0, 0)
    finally:
        pygame.quit()


def test_option_c_painted_dragon_and_colossal_beast_deaths(monkeypatch) -> None:
    """Verify Option C 3-frame painted deaths cover all dragons/wyverns/colossal beasts with zero accordion fallback."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.core.combat import spawn_monster_for_encounter
    from sauengard.gfx import monster_motion
    from sauengard.gfx.app import SauengardApp

    # 1. Verify element-matched dying exhale palette routing
    assert monster_motion._pick_dying_exhale_style("YoungRedDragon")[2] == "fire"
    assert monster_motion._pick_dying_exhale_style("AncientDragon")[2] == "fire"
    assert monster_motion._pick_dying_exhale_style("WhiteDragonWyrmling")[2] == "frost"
    assert monster_motion._pick_dying_exhale_style("YoungBlueDragon")[2] == "spark"
    assert monster_motion._pick_dying_exhale_style("Leviathan")[2] == "spark"
    assert monster_motion._pick_dying_exhale_style("YoungGreenDragon")[2] == "acid"
    assert monster_motion._pick_dying_exhale_style("Wyvern")[2] == "acid"
    assert monster_motion._pick_dying_exhale_style("Gojira")[2] == "acid"
    assert monster_motion._pick_dying_exhale_style("YoungBlackDragon")[2] == "ash"
    assert monster_motion._pick_dying_exhale_style("DeepWyrm")[2] == "ash"
    assert monster_motion._pick_dying_exhale_style("Reptoranicus")[2] == "mist"

    app = SauengardApp(width=1280, height=760)
    try:
        app._consume_result(app.engine.new_game("Champion", world_seed=42))
        app.splash_active = False
        app._consume_result(app.engine.enter_dungeon())
        while app.engine.mode == GameMode.CUTSCENE:
            app.engine.dismiss_cutscene()

        # 2. All 11 sprite keys and all 16 colossal dragon/beast monster IDs load 3 valid painted frames
        for skey in (
            "wyvern",
            "wyvern_red",
            "wyvern_black",
            "wyvern_blue",
            "wyvern_green",
            "wyvern_white",
            "ancient_dragon",
            "gojira",
            "leviathan",
            "deep_wyrm",
            "reptoranicus",
        ):
            frames = app.assets.get_monster_death_frames(skey)
            assert frames is not None and len(frames) == 3, f"Missing 3 painted death frames for key {skey}"
            assert all(f.get_width() >= 40 and f.get_height() >= 40 for f in frames)

        for mid in (
            "GreenDragonWyrmling",
            "WhiteDragonWyrmling",
            "Wyvern",
            "Reptoranicus",
            "YoungBlackDragon",
            "YoungGreenDragon",
            "YoungBlueDragon",
            "YoungRedDragon",
            "Leviathan",
            "Gojira",
            "AdultBlackDragon",
            "AdultGreenDragon",
            "AdultBlueDragon",
            "AdultRedDragon",
            "AncientDragon",
            "DeepWyrm",
        ):
            frames = app.assets.get_monster_death_frames(mid)
            assert frames is not None and len(frames) == 3, f"Missing painted death frames for {mid}"

        # Standard bipeds must still return None so they use their articulated ragdoll collapse
        for biped_id in ("Ogre", "Goblin", "Skeleton"):
            assert app.assets.get_monster_death_frames(biped_id) is None

        # 3. Spy to prove painted dragons NEVER fall back to procedural accordion slump collapse
        painted_calls: list[str] = []
        slump_calls: list[str] = []
        orig_painted = monster_motion._render_painted_beast_death
        orig_slump = monster_motion._render_beast_slump_collapse

        def _spy_painted(*args, **kwargs):
            painted_calls.append(str(kwargs.get("monster_key", "")))
            return orig_painted(*args, **kwargs)

        def _spy_slump(*args, **kwargs):
            slump_calls.append("slump")
            return orig_slump(*args, **kwargs)

        monkeypatch.setattr(monster_motion, "_render_painted_beast_death", _spy_painted)
        monkeypatch.setattr(monster_motion, "_render_beast_slump_collapse", _spy_slump)

        p = app.engine.player
        assert p is not None
        app.engine.active_monster = None
        app.engine.mode = GameMode.EXPLORING
        app.combat_anim.clear()

        for mid in (
            "YoungRedDragon",
            "WhiteDragonWyrmling",
            "AncientDragon",
            "Gojira",
            "Leviathan",
            "DeepWyrm",
            "Reptoranicus",
        ):
            dm = spawn_monster_for_encounter(app.engine.data, p, "regular", app.engine.rng, monster_id=mid)
            dtile = (p.x + 1, p.y)
            for frac in (0.05, 0.28, 0.50, 0.62, 0.88):
                app._dying_monster_ghost = {
                    "monster": dm,
                    "tile": dtile,
                    "flip_x": True,
                    "age": frac * 1.32,
                    "duration": 1.32,
                    "death_seed": 77,
                }
                app.render_frame()

        assert len(painted_calls) >= 7 * 4, f"Expected painted beast death calls, got {len(painted_calls)}"
        assert len(slump_calls) == 0, "Painted dragons/colossal beasts must NEVER call _render_beast_slump_collapse!"
    finally:
        pygame.quit()




