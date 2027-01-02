"""Wave 3 regression tests:
- Deaf One Level 1 cinematic auto-crawl matching 'The Fall of Tinbar'
- Queen Demise -> Wyrd Sword Claim -> Vozzbozz Town Portal -> Close in Town -> Auto Celebrate!
- Gradual Tavern Bar ally unlocks (Jenna only D1-5, Si'Kira ONLY after dungeon meet)
- Restored dynamic hint_event_1/2/3 prose (Vozzbozz sealed note, Tor'Bron dagger throw, Magnus Stormbringer)
- Clue discovery modals & Ornate Runed Dagger Quest Journal tracker
- Unmissable D6/D11/D16 forced return portals + Town Portal Arrival Interceptions -> Tavern handoff
- Unmissable Depth 12 Si'Kira exit failsafe + Depth 17 entry-vestibule Party Reunion
"""
from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.core.engine import GameEngine, GameMode
from sauengard.gfx.app import SauengardApp
from sauengard.gfx.monster_motion import QUEEN_DEMISE_TOTAL_DURATION


def test_deaf_one_1_uses_cinematic_crawl_like_fall_of_tinbar() -> None:
    app = SauengardApp(width=1024, height=700)
    try:
        app.engine.new_game("CrawlHero")
        assert app.engine.player is not None
        assert app.modals.is_crawl_cutscene_id("introduction") is True
        assert app.modals.is_crawl_cutscene_id("deaf_one_1") is True
        assert app.modals.is_crawl_cutscene_id("hint_event_1") is False

        app._consume_result(app.engine._finish(app.engine._trigger_deaf_one_1(at_exit=False)))
        assert app.engine.mode == GameMode.CUTSCENE
        assert app.engine.current_cutscene is not None
        assert app.engine.current_cutscene.cutscene_id == "deaf_one_1"
        app.render_frame()
        assert app.modals.cutscene_id_active == "deaf_one_1"
        assert app.modals.cutscene_crawl_active is True
        px_before = app.modals.cutscene_crawl_px
        app.update(0.35)
        assert app.modals.cutscene_crawl_px > px_before
    finally:
        pygame.quit()


def test_queen_finale_wyrd_sword_vozzbozz_portal_close_in_town_and_auto_celebrate() -> None:
    app = SauengardApp(width=1024, height=700)
    try:
        app.engine.new_game("WyrdChampion")
        assert app.engine.player is not None
        app.engine.player.is_playtest = True

        # Trigger Queen Demise climax
        app._consume_result(app.engine.playtest_action("trigger_queen_demise"))
        assert app._queen_demise_fx is not None
        assert app.engine.player.wielded_weapon.id == "WeirdSword"
        assert app.engine.player.in_town is False, "Depth 20 Throneroom stays active until Vozzbozz opens the portal"

        # Finish Queen Demise -> Beat 1: Dedicated Wyrd Sword Claim plate
        app._queen_demise_fx["age"] = QUEEN_DEMISE_TOTAL_DURATION - 0.01
        app.update(0.05)
        assert app._queen_demise_fx is None
        assert app.engine.mode == GameMode.CUTSCENE
        assert app.engine.current_cutscene is not None
        assert app.engine.current_cutscene.portrait == "item.WeirdSword"
        assert "Sword of Wyrdness" in app.engine.current_cutscene.body
        app.render_frame()

        # Dismiss Beat 1 -> Beat 2: Vozzbozz Opens the Way Home
        app._consume_result(app.engine.dismiss_cutscene())
        assert app.engine.mode == GameMode.CUTSCENE
        assert app.engine.current_cutscene is not None
        assert app.engine.current_cutscene.portrait == "portrait.vozzbozz"
        assert "Town Portal" in app.engine.current_cutscene.body
        app.render_frame()

        # Dismiss Beat 2 -> Automatic Vozzbozz Town Portal FX (opens in D20 -> transports -> closes in Fieldenberg)
        app._consume_result(app.engine.dismiss_cutscene())
        assert app._town_portal_fx is not None
        assert app._town_portal_fx.get("vozzbozz_victory_portal") is True
        assert app._town_portal_fx.get("close_in_town") is True
        assert app.engine.player.in_town is True
        assert app.engine.player.town_portal_exists is False

        # Render mid-departure, arrival, and closing-in-town phases
        for frac in (0.25, 0.65, 0.90):
            app._town_portal_fx["age"] = app._town_portal_fx["duration"] * frac
            app.render_frame()

        # Finishing portal FX automatically launches Fieldenberg Celebrate!
        app._town_portal_fx["age"] = app._town_portal_fx["duration"] + 0.05
        app.update(0.05)
        assert app._town_portal_fx is None
        assert app.town_renderer.is_celebrating is True
        app.render_frame()
    finally:
        pygame.quit()


def test_gradual_bar_unlocks_restored_hint_prose_and_dagger_quest_journal() -> None:
    data = load_game_data()
    eng = GameEngine(data=data, save_dir=None)
    eng.new_game("StoryHero")
    p = eng.player
    assert p is not None

    # 1. Depths 1-5: only Jenna at the bar (no Si'Kira corner booth, no early companions!)
    eng.open_tavern()
    eng.respond("b")
    bar_keys = [o.key for o in eng.current_prompt.options]
    assert bar_keys == ["talk:jenna", "back"]

    # 2. Depth 5 Clue modal + hint_event_1 includes Vozzbozz's restored sealed parchment note!
    p.dungeon_level = 5
    ev1 = eng._award_boss_clue()
    assert p.boss_hint_1 is True
    assert any("crowned woman" in e.text.lower() for e in ev1)
    eng.open_tavern()
    assert eng.mode == GameMode.CUTSCENE and eng.current_cutscene is not None
    assert "ornate dagger" in eng.current_cutscene.body.lower()
    assert "— V" in eng.current_cutscene.body
    eng.dismiss_cutscene()
    # Now Vozzbozz is unlocked at the bar, still no Tor'Bron / Si'Kira / Magnus
    eng._show_bar_patrons()
    bar_keys = [o.key for o in eng.current_prompt.options]
    assert "talk:vozzbozz" in bar_keys and "talk:torbron" not in bar_keys and "talk:sikira" not in bar_keys

    # 3. Depth 10 Clue -> Ornate Runed Dagger tracked in Quest Journal until delivered to Tor'Bron
    p.dungeon_level = 10
    p.notable_slain_bosses.append("Iron Goblin King")
    ev2 = eng._award_boss_clue()
    assert p.boss_hint_2 is True
    assert any("Ornate Runed Dagger" in e.text for e in ev2)
    qdata = eng.main_quest_summary()
    assert any("Key Item: Ornate Runed Dagger" in lbl for _, lbl, _ in qdata["clues"])
    eng.open_tavern()
    assert eng.mode == GameMode.CUTSCENE and eng.current_cutscene is not None
    assert "launches it across the room" in eng.current_cutscene.body
    assert "Iron Goblin King" in eng.current_cutscene.body
    eng.dismiss_cutscene()
    qdata2 = eng.main_quest_summary()
    assert any("Delivered to Tor'Bron" in lbl for _, lbl, _ in qdata2["clues"])

    # 4. Depth 15 Clue + hint_event_3 includes Magnus Stormbringer & Lazarus outro
    p.sikira_ally = True
    p.dungeon_level = 15
    eng._award_boss_clue()
    eng.open_tavern()
    assert eng.mode == GameMode.CUTSCENE and eng.current_cutscene is not None
    assert "Magnus Stormbringer" in eng.current_cutscene.body
    assert "The Dark She-Elf makes five" in eng.current_cutscene.body
    eng.dismiss_cutscene()
    eng._show_bar_patrons()
    bar_keys = [o.key for o in eng.current_prompt.options]
    assert {"talk:jenna", "talk:vozzbozz", "talk:torbron", "talk:sikira", "talk:magnus"}.issubset(set(bar_keys))


def test_forced_story_portals_interceptions_sikira_exit_and_depth17_vestibule() -> None:
    data = load_game_data()
    eng = GameEngine(data=data, save_dir=None)
    eng.new_game("GuardrailHero")
    p = eng.player
    assert p is not None

    # 1. Depth 6 forced return portal triggers on first step when boss_hint_1 earned & hint_event_1 unseen
    p.boss_hint_1 = True
    p.boss_hint_1_event = False
    p.in_town = False
    p.dungeon_level = 6
    fl6 = eng._load_current_floor(update_fov=True)
    eng.mode = GameMode.EXPLORING
    sx, sy = fl6.landmarks["staircase"]
    p.x, p.y = sx, sy
    # Step onto any adjacent walkable tile
    adj = next(
        (sx + dx, sy + dy)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
        if fl6.is_walkable(sx + dx, sy + dy)
    )
    eng.step_to_tile(*adj)
    assert p.in_town is True
    assert eng.pending_town_portal_fx is not None
    assert eng.pending_town_portal_fx.get("forced_story_hint") == "hint_event_1"

    # Portal arrival interception greets with Vozzbozz & Lazarus and walks straight into hint_event_1!
    eng.trigger_forced_portal_arrival_interception("hint_event_1")
    assert eng.mode == GameMode.PROMPT and eng.current_prompt is not None
    assert eng.current_prompt.kind == "story_portal_arrival"
    assert eng.current_prompt.portrait == "portrait.vozzbozz"
    eng.respond("enter")
    assert eng.mode == GameMode.CUTSCENE and eng.current_cutscene is not None
    assert eng.current_cutscene.cutscene_id == "hint_event_1"
    eng.dismiss_cutscene()

    # 2. Depth 12 Exit Guardrail: speedrunning to Exit without meeting Si'Kira triggers Si'Kira right there!
    p.in_town = False
    p.sikira_ally = False
    p.dungeon_level = 12
    fl12 = eng._load_current_floor(update_fov=True)
    eng.mode = GameMode.EXPLORING
    ex12, ey12 = fl12.landmarks["exit"]
    p.x, p.y = ex12, ey12
    evs, trig = eng._handle_landmarks(fl12, ex12, ey12)
    eng._finish(evs)
    assert trig is True
    assert p.sikira_ally is True
    assert eng.mode == GameMode.CUTSCENE and eng.current_cutscene is not None
    assert eng.current_cutscene.cutscene_id == "sikira_join"

    # 3. Depth 17 Party Reunion sits right beside the entry staircase in the entry vestibule!
    p.dungeon_level = 17
    p.in_town = False
    fl17 = eng._load_current_floor(update_fov=True)
    st17 = fl17.landmarks["staircase"]
    pt17 = fl17.landmarks["encounter_the_party"]
    dist17 = abs(st17[0] - pt17[0]) + abs(st17[1] - pt17[1])
    assert dist17 <= 4, f"Expected Depth 17 party reunion right in entry vestibule, got dist={dist17}"
