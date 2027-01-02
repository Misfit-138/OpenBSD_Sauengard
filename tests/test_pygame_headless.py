"""Headless pygame-ce smoke test verifying every screen, 2.5D render, art loading, and global mute."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.gfx.app import SauengardApp


def test_pygame_ce_full_headless_loop_and_artwork(tmp_path: Path) -> None:
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=101), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)

    try:
        # 1. Title screen + loaded grimdark artwork (including medieval Town, First Descent conifers, & preserved gnarled oaks!)
        assert app.assets.get_artwork("cutscene.title_splash", 800, 500) is not None
        assert app.assets.get_artwork("cutscene.grim_reaper", 400, 500) is not None
        assert app.assets.get_artwork("cutscene.queen_throne", 400, 500) is not None
        for bkey in ("catacombs", "dwarf_tunnels", "deep_realms", "granite_sanctums", "long_hallway", "pit"):
            bd = app.assets.get_backdrop(bkey, 800, 540)
            assert bd is not None and bd.get_size() == (800, 540), f"Backdrop missing for {bkey}"
        assert app.assets.get_artwork("cutscene.town_fieldenberg", 800, 500) is not None
        assert app.assets.get_artwork("cutscene.first_descent", 500, 650) is not None
        assert app.assets.get_artwork("cutscene.gnarled_oaks", 800, 500) is not None
        assert app.assets.get_artwork("portrait.sikira", 300, 400) is not None
        app.render_frame()

        # 2. Launch flow: Splash -> Fall of Tinbar ("introduction" crawl w/ sad_cello) -> Welcome/Title -> Fieldenberg!
        assert app.splash_active is True and engine.mode == GameMode.TITLE
        app._dismiss_splash()
        assert app.splash_active is False
        assert engine.mode == GameMode.CUTSCENE
        assert engine.current_cutscene is not None and engine.current_cutscene.cutscene_id == "introduction"
        assert app.audio._current_music_id == "sad_cello", "Fall of Tinbar must play foreboding sad_cello music!"
        app.render_frame()
        assert app.modals.cutscene_crawl_active is True
        px0 = app.modals.cutscene_crawl_px
        app.update(0.1)
        app.update(0.1)
        assert app.modals.cutscene_crawl_px > px0, "Fall of Tinbar must auto-scroll upward from the bottom!"
        # Mouse wheel interrupts auto-crawl into smooth manual scrolling
        app.handle_event(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-1))
        assert app.modals.cutscene_crawl_active is False
        app.render_frame()
        skip_btn = next(b for b in app.modals.buttons if b.action_id == "skip_cutscene")
        assert skip_btn.enabled is True, "Skip Intro button must always be available!"
        app._dispatch_button("skip_cutscene")
        assert engine.mode == GameMode.TITLE and app.splash_active is False
        assert app.audio._current_music_id == "sad_cello"
        app.render_frame()
        # Welcome screen offers a Replay Intro button and drops a new hero straight into Fieldenberg
        assert any(b.action_id == "replay_intro" for b in app.modals.buttons)
        app.modals.name_input = "Kael"
        app._dispatch_button("start_default")
        assert engine.mode == GameMode.TOWN
        assert app.audio._current_music_id == "town"
        app.render_frame()

        # 3. Global instant mute works in Town, Exploration, Combat, and Prompts!
        assert app.audio.muted is False
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_m, unicode="m"))
        assert app.audio.muted is True
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_m, unicode="m"))
        assert app.audio.muted is False

        # 4. Enter Level 1 handcrafted Catacombs -> dismiss First Descent -> 2.5D Exploration
        app._dispatch_button("town:e")
        assert engine.mode == GameMode.CUTSCENE
        app.render_frame()
        while not app.modals.cutscene_reached_bottom:
            app._dispatch_button("cutscene_scroll_down")
            app.render_frame()
        app._dispatch_button("dismiss_cutscene")
        assert engine.mode == GameMode.EXPLORING
        app.update(0.016)
        app.render_frame()
        assert app.viewport.x > 0, "Hero Sheet & Chronicle sidebar should sit on the left side"
        assert app.hud.log_rect.right <= app.viewport.x, "Chronicle log should remain cleanly inside the left sidebar"
        belt_btns = [b for b in app.hud.buttons if b.action_id.startswith("use_belt:")]
        assert len(belt_btns) == 6, "All 6 Diablo Belt slots [1]-[6] must appear in the exploration bar!"
        assert all(b.rect.right <= app.screen.get_width() for b in belt_btns), "Belt sockets must never clip off-screen!"

        # 5. WASD movement (all 4 cardinal directions inside procedural Level 1 start chamber)
        start_pos = (engine.player.x, engine.player.y)
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_w, unicode="w"))
        app.handle_event(pygame.event.Event(pygame.KEYUP, key=pygame.K_w))
        assert (engine.player.x, engine.player.y) == (start_pos[0], start_pos[1] - 1)
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_s, unicode="s"))
        app.handle_event(pygame.event.Event(pygame.KEYUP, key=pygame.K_s))
        assert (engine.player.x, engine.player.y) == start_pos
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_a, unicode="a"))
        app.handle_event(pygame.event.Event(pygame.KEYUP, key=pygame.K_a))
        assert (engine.player.x, engine.player.y) == (start_pos[0] - 1, start_pos[1])
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d, unicode="d"))
        app.handle_event(pygame.event.Event(pygame.KEYUP, key=pygame.K_d))
        assert (engine.player.x, engine.player.y) == start_pos
        # Verify towering 11-ft Crimson Ghost sprite, Wave 1 monster sprites, Deaf One misty shadow, & Pry Gems
        cg_surf = app.assets.get_monster_sprite("crimson_ghost")
        assert cg_surf.get_height() >= int(app.assets.tile_size * 1.8), "Crimson Ghost must tower ~11 ft tall!"
        from sauengard.gfx.assets import pick_monster_sprite_key
        assert pick_monster_sprite_key("Kobold", "Kobold") == "kobold"
        assert pick_monster_sprite_key("WingedKobold", "Winged Kobold") == "winged_kobold"
        assert pick_monster_sprite_key("DarkElfUnderling", "Dark Elf Underling") == "dark_elf_underling"
        assert pick_monster_sprite_key("Troglodyte", "Troglodyte") == "troglodyte"
        assert pick_monster_sprite_key("Bugbear", "Bugbear") == "bugbear"
        assert pick_monster_sprite_key("HalfOgre", "Half-Ogre") == "half_ogre"
        for m_id in ("Kobold", "DarkElfUnderling", "Troglodyte", "Bugbear", "HalfOgre"):
            assert app.assets.get_monster_sprite(m_id) is not None
        assert app.assets.get_monster_sprite("Ogre").get_bounding_rect(min_alpha=12).height > app.assets.get_monster_sprite("HalfOgre").get_bounding_rect(min_alpha=12).height
        assert app.assets.get_monster_sprite("HalfOgre").get_bounding_rect(min_alpha=12).height > app.assets.get_monster_sprite("Kobold").get_bounding_rect(min_alpha=12).height
        assert app.assets.get_monster_sprite("Bugbear").get_bounding_rect(min_alpha=12).height > app.assets.get_monster_sprite("Kobold").get_bounding_rect(min_alpha=12).height
        assert app.assets.get_monster_sprite("Minotaur").get_height() >= int(app.assets.tile_size * 1.2)
        # Verify v2 modular Male & Female hero tokens visibly track all 6 armor tiers, 4 shields, and Elven Cloak
        from sauengard.gfx.paperdoll import render_player_paperdoll
        for build in ("warrior", "valkyrie"):
            armor_hashes = {
                pygame.image.tobytes(render_player_paperdoll({"build": build}, armor_id=aid, size=64), "RGBA")
                for aid in ("PaddedArmor", "LeatherArmor", "StuddedLeatherArmor", "ScaleMail", "HalfPlate", "FullPlate")
            }
            assert len(armor_hashes) == 6, f"All 6 armor tiers must look visually distinct for {build}!"
            shield_hashes = {
                pygame.image.tobytes(render_player_paperdoll({"build": build}, shield_id=sid, size=64), "RGBA")
                for sid in ("NoShield", "Buckler", "KiteShield", "TowerShield", "QuantumTowerShield")
            }
            assert len(shield_hashes) == 5, f"All 5 shield tiers must look visually distinct for {build}!"
            no_cloak = pygame.image.tobytes(render_player_paperdoll({"build": build}, cloak_id="CanvasCloak", size=64), "RGBA")
            elven_cloak = pygame.image.tobytes(render_player_paperdoll({"build": build}, cloak_id="ElvenCloak", size=64), "RGBA")
            assert no_cloak != elven_cloak, f"Elven Cloak must visibly appear on {build}!"
        assert app.assets.get_prop("encounter_deaf_one_1") is app.assets.get_prop("shadow_unknown")
        engine._prompt_throne(1)
        assert engine.current_prompt is not None
        assert any(o.label == "Pry Gems" for o in engine.current_prompt.options)
        engine._clear_prompt(GameMode.EXPLORING)
        app.update(0.05)
        app.render_frame()

        # 6. Open Quantum Wyrdness Grimoire modal via HUD Quantum button, then click it again to close!
        q_btn = next(b for b in app.hud.buttons if b.action_id == "open_grimoire")
        app._handle_left_click(q_btn.rect.center)
        assert app.modals.grimoire_open is True
        app.render_frame()
        q_btn_open = next(b for b in app.hud.buttons if b.action_id == "open_grimoire")
        app._handle_left_click(q_btn_open.rect.center)
        assert app.modals.grimoire_open is False

        # 7. Trigger turn-based combat -> Option A Encounter Intro Card -> Engage -> Combat Ticker & killing-blow FX
        engine._start_encounter("regular")
        assert engine.mode == GameMode.PROMPT and engine.current_prompt is not None
        assert engine.current_prompt.kind == "encounter_intro"
        app.render_frame()
        for btn in app.modals.buttons:
            assert app.viewport.contains(btn.rect), "Encounter Intro button overflowed viewport!"
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE, unicode=" "))
        saw_beat = False
        while engine.mode == GameMode.PROMPT and engine.current_prompt is not None and engine.current_prompt.kind == "combat_beat":
            saw_beat = True
            app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE, unicode=" "))
        assert engine.mode == GameMode.COMBAT
        assert saw_beat or engine.last_combat_summary, "Combat entry should present initiative beat or opening ticker"
        m_tile = app.renderer._resolve_combat_monster_tile(engine)
        assert engine.floor.is_walkable(*m_tile), "Combat monster must never render inside a wall"
        assert m_tile != (engine.player.x, engine.player.y)
        engine.active_monster.hit_points = 1
        engine.active_monster.armor_class = 1
        app.floating_fx.clear()
        app.render_frame()
        app._dispatch_button("combat_attack")
        monster_fx = [fx for fx in app.floating_fx if fx["target"] == "monster"]
        if monster_fx:
            assert monster_fx[0]["tile"] == m_tile, "Killing-blow FX must anchor to monster tile, not player!"
        app.update(0.05)
        app.render_frame()

        # 8. Open an interactive prompt (Altar) & verify global mute still toggles instantly!
        engine.active_monster = None
        engine.mode = GameMode.EXPLORING
        engine._prompt_altar("level 1 altar")
        assert engine.mode == GameMode.PROMPT
        app.render_frame()
        # Every prompt button must stay strictly inside the dungeon viewport (never obscuring HUD/Chronicle!)
        assert app.modals.buttons, "Altar prompt should render clickable options"
        for btn in app.modals.buttons:
            assert app.viewport.contains(btn.rect), f"Prompt button {btn.action_id} overflowed viewport!"
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_m, unicode="m"))
        assert app.audio.muted is True

        # 9. Death Save modal renders inside viewport with live roll context and updates cleanly on roll
        engine.player.hit_points = 0
        engine._begin_death_saves()
        assert engine.mode == GameMode.PROMPT
        assert engine.current_prompt is not None
        assert engine.current_prompt.kind == "death_save"
        app.render_frame()
        for btn in app.modals.buttons:
            assert app.viewport.contains(btn.rect), f"Death Save button {btn.action_id} obscured sidebar!"
        app._dispatch_button("prompt:r")
        app.render_frame()
        if engine.mode == GameMode.PROMPT and engine.current_prompt and engine.current_prompt.kind == "death_save":
            assert engine.current_prompt.context.get("last_roll"), "Death save last_roll should update after rolling"

        # 10. Fullscreen toggle (F11 & Alt+Enter) + In-Game Expedition Menu (Esc -> Save & Title)
        engine.current_prompt = None
        engine.player.hit_points = engine.player.maximum_hit_points
        engine.mode = GameMode.EXPLORING
        assert app.fullscreen is False
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F11, mod=0, unicode=""))
        assert app.fullscreen is True
        app.render_frame()
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=pygame.KMOD_ALT, unicode=""))
        assert app.fullscreen is False
        app.render_frame()

        # Open Expedition Menu in Dungeon with Esc, verify sliders & all 5 clean buttons anchor strictly inside viewport
        app.audio._settings_path = tmp_path / "audio_settings.json"
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
        assert app.modals.system_menu_open is True
        app.render_frame()
        assert len(app.modals.buttons) == 5
        btn_ids = [b.action_id for b in app.modals.buttons]
        assert btn_ids == [
            "close_system_menu",
            "open_bestiary",
            "toggle_fullscreen",
            "menu_confirm_abandon_title",
            "menu_confirm_abandon_quit",
        ]
        assert all("suspend" not in b.label.lower() and "one-shot" not in b.label.lower() for b in app.modals.buttons)
        for btn in app.modals.buttons:
            assert app.viewport.contains(btn.rect), f"Expedition Menu button {btn.action_id} obscured sidebar!"
        m_rect = app.modals.music_slider_rect
        s_rect = app.modals.sfx_slider_rect
        assert m_rect is not None and s_rect is not None
        assert app.viewport.contains(m_rect) and app.viewport.contains(s_rect)

        # Drag Music slider to ~25% and SFX slider to ~90% independently
        m_pos = (m_rect.x + int(m_rect.width * 0.25), m_rect.centery)
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=m_pos))
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=m_pos))
        assert abs(app.audio.music_volume - 0.25) < 0.05

        s_pos = (s_rect.x + int(s_rect.width * 0.90), s_rect.centery)
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=s_pos))
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=s_pos))
        assert abs(app.audio.sfx_volume - 0.90) < 0.05
        assert (tmp_path / "audio_settings.json").is_file()

        # Dungeon Return to Title Screen opens "Abandon Current Delve?" confirmation with safe Stay default
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_t, mod=0, unicode="t"))
        assert app.modals.abandon_confirm_target == "title"
        assert app.modals.focused_abandon_confirm_target() == "menu_abandon_stay"
        app.render_frame()
        assert [b.action_id for b in app.modals.buttons] == ["menu_abandon_stay", "return_title"]
        assert app.modals.buttons[0].label == "Stay"
        assert app.modals.buttons[1].label == "Abandon & Return"
        # Enter on default Stay safely returns to Expedition Menu without losing the hero
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="\r"))
        assert app.modals.abandon_confirm_target is None
        assert app.modals.system_menu_open is True
        assert engine.player is not None

        # Dungeon Quit to Desktop opens "Abandon Current Delve?" with [Stay] and [Abandon & Quit]; Esc cancels safely
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_q, mod=0, unicode="q"))
        assert app.modals.abandon_confirm_target == "quit"
        app.render_frame()
        assert [b.action_id for b in app.modals.buttons] == ["menu_abandon_stay", "quit_app"]
        assert app.modals.buttons[1].label == "Abandon & Quit"
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT, mod=0, unicode=""))
        assert app.modals.focused_abandon_confirm_target() == "quit_app"
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
        assert app.modals.abandon_confirm_target is None
        assert app.running is True
        assert app.modals.system_menu_open is True

        # Confirming Abandon & Return from dungeon does NOT save/suspend and resets cleanly to TITLE
        app._dispatch_button("menu_confirm_abandon_title")
        app._dispatch_button("return_title")
        assert engine.mode == GameMode.TITLE
        assert app.modals.system_menu_open is False
        assert app.modals.abandon_confirm_target is None
        assert engine.player is None
        hero_saves = [p for p in tmp_path.glob("*.json") if p.name != "audio_settings.json"]
        assert hero_saves == [], "Abandoning a dungeon delve must not write a hero save or suspend file"

        # In Fieldenberg (town), Expedition Menu offers Save & Return to Title Screen and persists a JSON save cleanly
        app.modals.name_input = "Kael"
        app._dispatch_button("start_default")
        app._dispatch_button("skip_cutscene")
        assert engine.mode == GameMode.TOWN and engine.player is not None and engine.player.in_town
        app._dispatch_button("toggle_system_menu")
        app.render_frame()
        assert [b.action_id for b in app.modals.buttons] == [
            "close_system_menu",
            "open_bestiary",
            "toggle_fullscreen",
            "menu_save_title",
            "menu_save_quit",
        ]
        app._dispatch_button("menu_save_title")
        assert engine.mode == GameMode.TITLE
        assert app.modals.system_menu_open is False
        assert engine.player is None
        hero_saves = [p for p in tmp_path.glob("*.json") if p.name != "audio_settings.json"]
        assert hero_saves, "Save & Return to Title from Fieldenberg should persist a JSON save file"
        app.render_frame()

        # 11. End screen hotkeys: R returns to Title Screen, Q quits Sauengard cleanly
        engine.mode = GameMode.GAME_OVER
        app.render_frame()
        ret_btn = next(b for b in app.modals.buttons if b.action_id == "return_title")
        assert ret_btn.label == "Return to Title Screen"
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_r, mod=0, unicode="r"))
        assert engine.mode == GameMode.TITLE
        app.render_frame()
        title_ids = {b.action_id for b in app.modals.buttons}
        assert "set_app:build:warrior" in title_ids and "set_app:build:valkyrie" in title_ids
        assert "start_default" in title_ids

        # Verify metallic shield_block SFX is wired and valid
        from sauengard.gfx.audio import _is_valid_audio_file
        assert _is_valid_audio_file(app.audio._resolve_track_path("shield_block"))

        engine.mode = GameMode.VICTORY
        app.render_frame()
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_q, mod=0, unicode="q"))
        assert app.running is False
    finally:
        pygame.quit()


def test_town_interiors_npc_portraits_and_merchant_banter(tmp_path: Path) -> None:
    """Verify medieval Tavern/Blacksmith/Chemist backdrops, NPC portraits, bar scenes, & merchant banter."""
    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=77), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)

    try:
        # 1. Verify all 3 medieval interior backdrops & all 7 town/bar NPC portraits load cleanly
        for bkey in ("tavern", "blacksmith", "chemist"):
            bd = app.assets.get_backdrop(bkey, 800, 600)
            assert bd is not None and bd.get_size() == (800, 600), f"Missing interior backdrop: {bkey}"
        for pkey in (
            "portrait.jenna",
            "portrait.lucino",
            "portrait.jahns",
            "portrait.torbron",
            "portrait.magnus",
            "portrait.vozzbozz",
            "portrait.sikira",
        ):
            assert app.assets.get_artwork(pkey, 220, 290) is not None, f"Missing NPC portrait: {pkey}"

        # Start hero and enter Town of Fieldenberg
        app.modals.name_input = "Alaric"
        app._dispatch_button("start_default")
        app.render_frame()
        while not app.modals.cutscene_reached_bottom:
            app._dispatch_button("cutscene_scroll_down")
            app.render_frame()
        app._dispatch_button("dismiss_cutscene")
        assert engine.mode == GameMode.TOWN and engine.player is not None
        engine.player.gold = 600

        # 2. Tavern opens with Jenna's portrait & medieval tavern backdrop
        app._consume_result(engine.open_tavern())
        assert engine.current_prompt is not None
        assert engine.current_prompt.portrait == "portrait.jenna"
        assert (engine.current_prompt.context or {}).get("backdrop") == "tavern"
        app.render_frame()
        assert all(app.viewport.contains(b.rect) for b in app.modals.buttons)

        # 3. Sit at the Bar and talk to Jenna (multi-turn chit-chat, no sticky pit hint) plus Tor'Bron, Magnus, Vozzbozz, & Si'Kira
        app._dispatch_button("prompt:t")  # Talk to Jenna directly
        assert engine.current_prompt is not None
        assert engine.current_prompt.portrait == "portrait.jenna"
        assert any(o.label == "Have another drink & keep talking" for o in engine.current_prompt.options)
        first_jenna_body = engine.current_prompt.body
        assert "Old miners whisper" in first_jenna_body
        prev_body = first_jenna_body
        for _ in range(5):
            app._dispatch_button("prompt:a")  # Have another drink & keep talking
            assert engine.current_prompt is not None and engine.current_prompt.portrait == "portrait.jenna"
            assert "Old miners whisper" not in engine.current_prompt.body, "Level 1 pit hint must NOT stick on follow-up drinks!"
            assert engine.current_prompt.body != prev_body, "Jenna must not repeat the exact same line back-to-back!"
            prev_body = engine.current_prompt.body
        app._dispatch_button("prompt:p")
        assert engine.current_prompt.kind == "tavern_bar"
        app.render_frame()
        assert all(b.hotkey == "" for b in app.modals.buttons)
        # Depth 1 gradual bar unlock: only Jenna sits at the bar before the story introduces the allies!
        depth1_keys = [o.key for o in engine.current_prompt.options]
        assert "talk:jenna" in depth1_keys
        assert "talk:vozzbozz" not in depth1_keys
        assert "talk:torbron" not in depth1_keys
        assert "talk:sikira" not in depth1_keys
        assert "talk:magnus" not in depth1_keys

        # Once met through story progression, all 5 patrons sit at the bar with full portraits
        engine.player.boss_hint_1_event = True
        engine.player.boss_hint_2_event = True
        engine.player.boss_hint_3_event = True
        engine.player.sikira_ally = True
        engine._show_bar_patrons()
        expected_patrons = [
            ("talk:jenna", "portrait.jenna"),
            ("talk:torbron", "portrait.torbron"),
            ("talk:magnus", "portrait.magnus"),
            ("talk:vozzbozz", "portrait.vozzbozz"),
            ("talk:sikira", "portrait.sikira"),
        ]
        for key, portrait_id in expected_patrons:
            app._dispatch_button(f"prompt:{key}")
            assert engine.current_prompt is not None
            assert engine.current_prompt.portrait == portrait_id
            assert (engine.current_prompt.context or {}).get("backdrop") == "tavern"
            app.render_frame()
            assert all(app.viewport.contains(b.rect) for b in app.modals.buttons)
            app._dispatch_button("prompt:p")
        app._dispatch_button("prompt:back")  # back to tavern root
        app._dispatch_button("prompt:e")  # exit tavern
        # Restore hint event flags so Section 6 can verify the tavern hint cutscenes cleanly
        engine.player.boss_hint_1_event = False
        engine.player.boss_hint_2_event = False
        engine.player.boss_hint_3_event = False

        # 4. Lucino's Blacksmith: portrait, forge backdrop, browse/buy/sell/liquidate small talk, zero overflow, zero numbering
        app._consume_result(engine.open_blacksmith())
        assert engine.current_prompt is not None
        assert engine.current_prompt.portrait == "portrait.lucino"
        assert (engine.current_prompt.context or {}).get("backdrop") == "blacksmith"
        assert "Lucino:" in engine.current_prompt.body
        app.render_frame()
        assert all(app.viewport.contains(b.rect) for b in app.modals.buttons)
        assert all(b.hotkey == "" for b in app.modals.buttons)

        # Browse & buy a Short Axe from Weapons catalog (scrollable clickable buttons, zero numbering)
        app._dispatch_button("prompt:buy:weapons")
        assert engine.current_prompt.kind == "blacksmith_buy"
        app.render_frame()
        assert all(app.viewport.contains(b.rect) for b in app.modals.buttons)
        assert all(b.hotkey == "" for b in app.modals.buttons)
        first_weapon_key = next(o.key for o in engine.current_prompt.options if o.enabled and o.key != "back")
        app._dispatch_button(f"prompt:{first_weapon_key}")  # buy cheapest purchasable weapon (Short Axe)
        assert "Lucino:" in engine.current_prompt.body
        assert len(engine.player.pack["Weapons"]) == 1

        # Sell individual item to Lucino
        app._dispatch_button("prompt:back")
        app._dispatch_button("prompt:sell")
        assert engine.current_prompt.kind == "blacksmith_sell"
        app.render_frame()
        assert all(app.viewport.contains(b.rect) for b in app.modals.buttons)
        assert all(b.hotkey == "" for b in app.modals.buttons)
        app._dispatch_button("prompt:sell:0")  # sell first pack item
        assert len(engine.player.pack["Weapons"]) == 0
        assert "Lucino:" in engine.current_prompt.body

        # Buy again & liquidate entire pack
        app._dispatch_button("prompt:back")
        app._dispatch_button("prompt:buy:weapons")
        app._dispatch_button(f"prompt:{first_weapon_key}")
        app._dispatch_button("prompt:back")
        app._dispatch_button("prompt:liquidate")
        assert len(engine.player.pack["Weapons"]) == 0
        assert "Lucino:" in engine.current_prompt.body
        app._dispatch_button("prompt:exit")

        # 5. Jahns' Quantum Chemist: custom portrait, apothecary backdrop, buy & sell small talk, zero numbering
        app._consume_result(engine.open_chemist())
        assert engine.current_prompt is not None
        assert engine.current_prompt.portrait == "portrait.jahns"
        assert (engine.current_prompt.context or {}).get("backdrop") == "chemist"
        assert "Jahns:" in engine.current_prompt.body
        app.render_frame()
        assert all(app.viewport.contains(b.rect) for b in app.modals.buttons)
        assert all(b.hotkey == "" for b in app.modals.buttons)
        prev_pots = engine.player.potions_of_healing
        app._dispatch_button("prompt:buy:healingpotion")  # buy healing potion
        assert engine.player.potions_of_healing == prev_pots + 1
        assert "Jahns:" in engine.current_prompt.body
        app._dispatch_button("prompt:sell")  # sell menu
        assert engine.current_prompt.kind == "chemist_sell"
        app.render_frame()
        assert all(app.viewport.contains(b.rect) for b in app.modals.buttons)
        assert all(b.hotkey == "" for b in app.modals.buttons)
        app._dispatch_button("prompt:sell:healingpotion")  # sell healing potion
        assert engine.player.potions_of_healing == prev_pots
        assert "Jahns:" in engine.current_prompt.body
        app._dispatch_button("prompt:back")
        app._dispatch_button("prompt:exit")

        # 6. Tavern story hint cutscenes render cleanly with Tavern backdrop & companion portraits
        for flag_attr, expected_port in (
            ("boss_hint_1", "portrait.vozzbozz"),
            ("boss_hint_2", "portrait.torbron"),
            ("boss_hint_3", "portrait.magnus"),
        ):
            setattr(engine.player, flag_attr, True)
            app._consume_result(engine.open_tavern())
            assert engine.mode == GameMode.CUTSCENE and engine.current_cutscene is not None
            assert engine.current_cutscene.portrait == expected_port
            app.render_frame()
            while not app.modals.cutscene_reached_bottom:
                app._dispatch_button("cutscene_scroll_down")
                app.render_frame()
            app._dispatch_button("dismiss_cutscene")
            assert engine.current_prompt is not None and engine.current_prompt.kind == "tavern"
            app._dispatch_button("prompt:e")
    finally:
        pygame.quit()


def test_player_initiative_banner_renders_green_not_red(monkeypatch) -> None:
    """Winning combat initiative should tag the log 'initiative' and style the HUD info bar green (not red)."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame

    from sauengard.core.combat import roll_initiative
    from sauengard.core.dice import DiceRoller
    from sauengard.core.models import MonsterInstance
    from sauengard.gfx.app import SauengardApp

    app = SauengardApp()
    try:
        eng = app.engine
        eng.new_game("InitiativeCheck")
        gob = MonsterInstance.spawn(eng.data, "Goblin", DiceRoller(seed=1))
        # Guarantee player wins initiative via huge stealth bonus
        won, ev_win = roll_initiative(eng.player, gob, DiceRoller(seed=3), stealth_bonus=50)
        assert won is True
        assert ev_win.category == "initiative"
        # Guarantee monster wins initiative via negative bonus
        lost, ev_lose = roll_initiative(eng.player, gob, DiceRoller(seed=3), stealth_bonus=-50)
        assert lost is False
        assert ev_lose.category == "combat"

        eng.mode = GameMode.COMBAT
        vp = pygame.Rect(0, 0, 820, 120)

        # Green banner when player holds initiative
        surf_green = pygame.Surface(vp.size)
        eng.last_combat_summary = [(ev_win.category, ev_win.text)]
        app.hud.draw_location_banner(surf_green, vp, eng)
        accent_green = surf_green.get_at((18 + 5, vp.bottom - 16 - 20))
        assert accent_green.g > accent_green.r + 50, f"Expected emerald green accent, got {accent_green}"

        # Crimson banner when monster strikes first / damage occurs
        surf_red = pygame.Surface(vp.size)
        eng.last_combat_summary = [(ev_lose.category, ev_lose.text), ("damage", "Goblin slashes you for 4 damage!")]
        app.hud.draw_location_banner(surf_red, vp, eng)
        accent_red = surf_red.get_at((18 + 5, vp.bottom - 16 - 20))
        assert accent_red.r > accent_red.g + 50, f"Expected crimson red accent, got {accent_red}"
    finally:
        pygame.quit()


def test_slain_monster_hoarding_chest_displays_until_looted(monkeypatch, tmp_path: Path) -> None:
    """Slaying a monster hoarding a chest must show a chest on its tile until its contents are looted."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=42), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)
    try:
        engine.new_game("ChestSeeker", skip_intro=True)
        # Enter Level 1 dungeon directly
        engine.player.in_town = False
        engine.mode = GameMode.EXPLORING
        engine._load_current_floor()
        app.renderer.snap_to_player(engine)

        # Start an encounter with a monster hoarding a chest (bonus_chest=True)
        enc_evs = engine._start_encounter("regular", monster_id="Goblin", bonus_chest=True)
        assert engine.active_monster is not None
        # Dismiss encounter intro and any monster-initiative beat so we are in active combat
        while engine.current_prompt is not None and engine.current_prompt.kind in ("encounter_intro", "combat_beat"):
            app._dispatch_button("prompt:enter")
        slain_tile = engine.last_combat_tile
        assert slain_tile is not None

        # Finish the monster off cleanly via _resolve_victory through _consume_result
        pre_m = engine.active_monster
        pre_t = engine.last_combat_tile
        vic_evs = engine._resolve_combat_victory(grant_loot=True)
        res_vic = engine._finish(vic_evs)
        app._consume_result(res_vic, pre_monster=pre_m, pre_tile=pre_t)

        # 1. Chest is immediately dropped onto the slain monster's tile as the monster collapses
        assert engine.hoard_chest_tile == slain_tile
        assert slain_tile in engine.dropped_chests_on_floor()
        app.render_frame()
        # Advance past monster death fade & click Continue on "Goblin Slain!"
        app.update(1.2)
        assert engine.current_prompt is not None and engine.current_prompt.kind == "combat_victory"
        app._dispatch_button("prompt:enter")

        # 2. Drain any non-hoard level-up/loose-loot prompt; the hoarded chest MUST NOT force-open or jump the camera!
        safety = 0
        while engine.current_prompt is not None and safety < 6:
            assert not (engine.current_prompt.context or {}).get("hoard_chest"), (
                "Option B hoarded chest must stay on the floor until walked onto or clicked!"
            )
            app._dispatch_button(f"prompt:{engine.current_prompt.options[0].key}")
            safety += 1

        assert engine.mode == GameMode.EXPLORING
        assert engine.hoard_chest_tile == slain_tile
        app.render_frame()
        assert app.renderer._target_dock_offset_px == 0.0, "Camera must stay completely still with zero jump!"

        # 3. Walk onto the gleaming chest tile (or click it) -> opens cleanly with ZERO camera jump!
        dx = slain_tile[0] - engine.player.x
        dy = slain_tile[1] - engine.player.y
        step_dir = next(
            d
            for d, (ddx, ddy) in {
                "north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0),
                "northeast": (1, -1), "northwest": (-1, -1), "southeast": (1, 1), "southwest": (-1, 1),
            }.items()
            if (ddx, ddy) == (dx, dy)
        )
        app._consume_result(engine.move(step_dir))
        assert engine.current_prompt is not None and engine.current_prompt.kind == "chest_outcome"
        assert engine.current_prompt.context.get("hoard_chest") is True
        # Synchronized chest-opening animation plays to match chest_open.ogg before the content screen opens!
        assert app._chest_open_fx is not None and app._chest_open_fx["tile"] == slain_tile
        assert app._defer_prompt_timer >= 0.75
        app.render_frame()
        # Advance past chest-opening animation -> content screen appears with ZERO camera jump!
        app.update(1.0)
        assert app._defer_prompt_timer <= 0.0
        assert app._chest_open_fx is not None, "Opened chest stays gleaming visibly while reading its contents"
        app.render_frame()
        assert app.renderer._target_dock_offset_px == 0.0, "Looting chest must keep dungeon camera completely steady!"

        # 4. Dismiss spoils & any follow-up equip prompts (and re-interact if stacked chests dropped) until fully looted
        guard = 0
        while (engine.hoard_chest_tile is not None or engine.current_prompt is not None) and guard < 8:
            app.update(1.0)
            if engine.current_prompt is not None:
                app._dispatch_button(f"prompt:{engine.current_prompt.options[0].key}")
            else:
                evs, _ = engine._handle_landmarks(engine.floor, engine.player.x, engine.player.y, reinteract=True)
                app._consume_result(engine._finish(evs))
            guard += 1

        # Once all contents are looted, both the chest and its open-animation clear cleanly from the floor!
        app.update(0.1)
        assert engine.hoard_chest_tile is None
        assert engine.dropped_chests_on_floor() == {}
        assert app._chest_open_fx is None
        app.render_frame()

        # 5. Also verify regular & Quantum floor chests trigger synchronized opening animations before their content screens!
        for is_q in (False, True):
            res_c = engine._finish(engine._open_treasure_chest(quantum=is_q))
            app._consume_result(res_c)
            assert app._chest_open_fx is not None and app._chest_open_fx["quantum"] is is_q
            assert app._chest_open_fx.get("has_gold") is True
            assert app._defer_prompt_timer >= 0.75
            app.render_frame()
            app.update(1.0)
            assert app._defer_prompt_timer <= 0.0
            while engine.current_prompt is not None:
                app._dispatch_button(f"prompt:{engine.current_prompt.options[0].key}")
            app.update(0.1)
            assert app._chest_open_fx is None

        # 6. Verify chest interior renders warm gold glow when has_gold=True, dark empty interior when has_gold=False,
        #    and zero floating gold dots above the chest lid!
        tile = (engine.player.x, engine.player.y)
        ts = app.renderer.ts
        app.renderer.cam_x = tile[0] * ts + ts * 0.5
        app.renderer.cam_y = tile[1] * ts + ts * 0.5
        vp = pygame.Rect(0, 0, 180, 180)
        s_gold = pygame.Surface((180, 180))
        s_dark = pygame.Surface((180, 180))
        s_gold.fill((0, 0, 0))
        s_dark.fill((0, 0, 0))
        app.renderer._draw_opening_chest(
            s_gold, vp, {"tile": tile, "quantum": False, "has_gold": True, "age": 0.90, "duration": 0.94}
        )
        app.renderer._draw_opening_chest(
            s_dark, vp, {"tile": tile, "quantum": False, "has_gold": False, "age": 0.90, "duration": 0.94}
        )
        cx_t, cy_t = app.renderer.tile_to_screen(vp, tile[0], tile[1])
        # Sample open cavity band right above the lid split line
        cav_y0 = cy_t + int(ts * 0.42)
        cav_y1 = cy_t + int(ts * 0.58)
        gold_warm = 0
        dark_warm = 0
        for yy in range(cav_y0, cav_y1):
            for xx in range(cx_t + int(ts * 0.22), cx_t + int(ts * 0.78)):
                rg, gg, bg, _ = s_gold.get_at((xx, yy))
                rd, gd, bd, _ = s_dark.get_at((xx, yy))
                gold_warm += rg + gg
                dark_warm += rd + gd
        assert gold_warm > dark_warm * 2, f"Expected gold chest interior ({gold_warm}) much warmer than dark interior ({dark_warm})"
        # Verify zero floating gold particles above the raised lid
        above_lid_bright = 0
        for yy in range(max(0, cy_t - 40), max(0, cy_t - 12)):
            for xx in range(cx_t - 10, cx_t + ts + 10):
                r, g, b, _ = s_gold.get_at((xx, yy))
                if r + g + b > 20:
                    above_lid_bright += 1
        assert above_lid_bright == 0, f"Found {above_lid_bright} stray bright pixels floating above open chest lid!"
    finally:
        pygame.quit()


def test_death_collapse_strips_baked_ground_shadow(monkeypatch) -> None:
    """Baked floor shadows on monster sprites must be stripped before death topples so no shadow swings in an arc."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame

    from sauengard.gfx.assets import AssetManager
    from sauengard.gfx.monster_motion import render_monster_death_collapse, strip_baked_ground_shadow

    pygame.init()
    try:
        pygame.display.set_mode((200, 200))
        assets = AssetManager(load_game_data())
        for mkey in ("goblin", "orc_warrior", "troll"):
            raw = assets.get_monster_sprite(mkey)
            # Wave A stripped baked floor shadows off early sprites on disk; stamp a synthetic
            # baked shadow oval onto a copy when raw_sh is already clean so we still verify stripping!
            w, h = raw.get_size()

            def _count_shadow_and_body(s: pygame.Surface) -> tuple[int, int]:
                sh, body = 0, 0
                for y in range(int(h * 0.72), h):
                    for x in range(w):
                        r, g, b, a = s.get_at((x, y))
                        if 5 < a < 235 and max(r, g, b) <= 18:
                            sh += 1
                        elif a >= 238:
                            body += 1
                return sh, body

            raw_sh, raw_body = _count_shadow_and_body(raw)
            probe = raw.copy()
            if raw_sh <= 40:
                sh_layer = pygame.Surface((w, h), pygame.SRCALPHA)
                pygame.draw.ellipse(sh_layer, (4, 4, 6, 120), (int(w * 0.2), int(h * 0.84), int(w * 0.6), int(h * 0.12)))
                sh_layer.blit(raw, (0, 0))
                probe = sh_layer
                raw_sh, raw_body = _count_shadow_and_body(probe)

            clean = strip_baked_ground_shadow(probe)
            clean_sh, clean_body = _count_shadow_and_body(clean)
            assert raw_sh > 40, f"Expected {mkey} probe sprite to have baked floor shadow"
            assert clean_sh == 0, f"Expected all baked floor shadow pixels stripped for {mkey}, left {clean_sh}"
            assert clean_body == raw_body, f"Solid body/boot pixels must remain untouched for {mkey}"

            # Exercise active death topple rendering cleanly across impact -> fall -> fade
            for prof in ("warrior_fall", "colossal_topple"):
                c_early = pygame.Surface((220, 220), pygame.SRCALPHA)
                c_fall = pygame.Surface((220, 220), pygame.SRCALPHA)
                c_end = pygame.Surface((220, 220), pygame.SRCALPHA)
                render_monster_death_collapse(c_early, raw, profile=prof, frac=0.05, tile_x=68, tile_y=68, ts=64, flip_x=True)
                render_monster_death_collapse(c_fall, raw, profile=prof, frac=0.66, tile_x=68, tile_y=68, ts=64, flip_x=True)
                render_monster_death_collapse(c_end, raw, profile=prof, frac=0.99, tile_x=68, tile_y=68, ts=64, flip_x=True)

                def _shadow_centroid_and_count(s: pygame.Surface) -> tuple[float, int]:
                    xs: list[int] = []
                    for y in range(114, 152):
                        for x in range(40, 190):
                            r, g, b, a = s.get_at((x, y))
                            if 8 <= a < 220 and max(r, g, b) <= 14:
                                xs.append(x)
                    return (sum(xs) / len(xs) if xs else 0.0), len(xs)

                cx_early, n_early = _shadow_centroid_and_count(c_early)
                cx_fall, n_fall = _shadow_centroid_and_count(c_fall)
                _cx_end, n_end = _shadow_centroid_and_count(c_end)
                assert n_early > 30 and n_fall > 30, f"Expected dynamic floor shadow for {mkey}/{prof}"
                # flip_x=True falls right (+x), so the shadow centroid must slide rightward under the upper torso!
                assert cx_fall > cx_early + 4.0, f"Expected shadow to slide right under falling body ({cx_early:.1f} -> {cx_fall:.1f})"
                assert n_end < n_fall * 0.25, f"Expected shadow to fade away rapidly with corpse ({n_fall} -> {n_end})"
    finally:
        pygame.quit()


def test_paralyzed_requires_continue_then_replaces_banner_with_recovery(monkeypatch, tmp_path: Path) -> None:
    """PARALYZED! must block Melee/Quantum behind Continue and swap cleanly to the recovery line afterward."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame

    from sauengard.core.events import AudioEvent, CombatFxEvent, LogEvent

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=19), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)
    try:
        engine.new_game("SteadyHero", skip_intro=True)
        engine.player.in_town = False
        engine.mode = GameMode.EXPLORING
        engine._load_current_floor()
        engine._start_encounter("regular", monster_id="Ghoul")
        if engine.current_prompt is not None and engine.current_prompt.kind == "encounter_intro":
            app._dispatch_button("prompt:enter")
        assert engine.active_monster is not None
        m = engine.active_monster
        engine.player.hit_points = 40

        turn_events = [
            AudioEvent("sfx", "status_paralyze", loop=False),
            LogEvent("YOU ARE PARALYZED!", "warning"),
            CombatFxEvent("status", "player", 0, (225, 198, 255), "PARALYZED!", source="monster", effect_id="mon_paralyze"),
            LogEvent("While paralyzed, you suffer 9 brutal damage!", "damage"),
            LogEvent("You fight through the numbness and regain your faculties.", "info"),
        ]
        beats = engine._build_dramatic_turn_beats(
            m,
            turn_events,
            is_opening=False,
            init_log=None,
            player_died=False,
        )
        evs = engine._present_combat_beats(beats)
        app._consume_result(engine._finish(evs))
        app.render_frame()

        # 1. While paralyzed: requires Continue, blocks Melee/Quantum, and hides recovery text until Continue!
        assert engine.mode == GameMode.PROMPT
        assert engine.current_prompt is not None
        assert engine.current_prompt.kind == "combat_beat"
        assert engine.current_prompt.title == "PARALYZED!"
        assert engine.current_prompt.allow_cancel is False
        assert "YOU ARE PARALYZED!" in engine.current_prompt.body
        assert "9 brutal damage" in engine.current_prompt.body
        assert "regain your faculties" not in engine.current_prompt.body.lower()
        assert not any(b.action_id in ("combat_attack", "open_grimoire") for b in app.hud.buttons)

        # 2. Clicking Continue dismisses PARALYZED!, enables Melee/Quantum, and replaces banner ONLY with recovery!
        app._dispatch_button("prompt:enter")
        app.render_frame()
        assert engine.mode == GameMode.COMBAT
        assert engine.current_prompt is None
        assert any(b.action_id == "combat_attack" for b in app.hud.buttons)
        assert len(engine.last_combat_summary) == 1
        cat, txt = engine.last_combat_summary[0]
        assert cat == "info"
        assert "regain your faculties" in txt.lower()
        assert not any("PARALYZED" in t or "brutal damage" in t for _, t in engine.last_combat_summary)
    finally:
        pygame.quit()


def test_gear_menu_keeps_greyed_action_strip_and_toggles_closed_on_second_click(monkeypatch, tmp_path: Path) -> None:
    """Opening Gear keeps the bottom action strip with non-Gear buttons greyed out, and clicking Gear again closes it."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=23), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)
    try:
        engine.new_game("GearToggle", skip_intro=True)
        # 1. In Dungeon Exploration
        engine.player.in_town = False
        engine.player.potions_of_healing = 2
        engine.player.potions_of_strength = 1
        engine.player.town_portals = 1
        engine.mode = GameMode.EXPLORING
        engine._load_current_floor()
        app.render_frame()

        def _click(pt: tuple[int, int]) -> None:
            app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pt))

        gear_btn = next(b for b in app.hud.buttons if b.action_id == "open_equip")
        _click(gear_btn.rect.center)
        assert engine.mode == GameMode.PROMPT
        assert engine.current_prompt is not None and engine.current_prompt.kind == "equipment"
        app.render_frame()

        # Full strip stays visible: Gear enabled; Quantum, Wait, and Belt [1]-[6] all greyed out
        strip_by_id = {b.action_id: b for b in app.hud.buttons}
        for aid in ("open_grimoire", "open_equip", "wait_turn", "use_belt:0", "use_belt:1", "use_belt:2", "use_belt:3", "use_belt:4", "use_belt:5"):
            assert aid in strip_by_id, f"Expected {aid} button to stay visible in Gear menu"
        assert strip_by_id["open_equip"].enabled is True
        for aid in ("open_grimoire", "wait_turn", "use_belt:0", "use_belt:1", "use_belt:2", "use_belt:3", "use_belt:4", "use_belt:5"):
            assert strip_by_id[aid].enabled is False, f"Expected {aid} to be greyed out in Gear menu"

        # Clicking a greyed-out belt socket does nothing while in Gear menu
        hp_before = engine.player.potions_of_healing
        _click(strip_by_id["use_belt:0"].rect.center)
        assert engine.player.potions_of_healing == hp_before
        assert engine.current_prompt is not None and engine.current_prompt.kind == "equipment"

        # Clicking Gear a second time returns directly to Exploration
        _click(strip_by_id["open_equip"].rect.center)
        assert engine.mode == GameMode.EXPLORING
        assert engine.current_prompt is None

        # Pressing I opens Gear and pressing I again closes it
        app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, unicode="i", mod=0))
        assert engine.mode == GameMode.PROMPT and engine.current_prompt.kind == "equipment"
        app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, unicode="i", mod=0))
        assert engine.mode == GameMode.EXPLORING and engine.current_prompt is None

        # 2. In Town of Fieldenberg: Gear stays enabled, Bestiary greyed out, second click returns to Town
        engine.player.in_town = True
        engine.mode = GameMode.TOWN
        app.render_frame()
        town_gear = next(b for b in app.hud.buttons if b.action_id == "open_equip")
        _click(town_gear.rect.center)
        assert engine.mode == GameMode.PROMPT and engine.current_prompt.kind == "equipment"
        app.render_frame()
        town_strip = {b.action_id: b for b in app.hud.buttons}
        assert town_strip["open_equip"].enabled is True
        assert town_strip["open_bestiary"].enabled is False
        _click(town_strip["open_equip"].rect.center)
        assert engine.mode == GameMode.TOWN and engine.current_prompt is None
    finally:
        pygame.quit()


def test_bounty_spawn_certainty_and_toggleable_quest_journal_hud(monkeypatch, tmp_path: Path) -> None:
    """Unique procedural bounties spawn ONLY after accepting on Level X, despawn on abandon, and update HUD/Journal cleanly."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.core.bounty_gen import generate_bounty_board

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=77), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)
    try:
        engine.new_game("BountyHunter", skip_intro=True)
        p = engine.player
        assert p is not None

        # 1. Exhaustive audit: every race table references canonical monsters, and every depth 1..19 generates valid unique contracts
        races = data.bounties_data.get("races", {})
        assert len(races) >= 8
        for rkey, rcfg in races.items():
            assert rcfg.get("names") and rcfg.get("epithets") and rcfg.get("proofs"), f"Incomplete race {rkey}"
            for mid in rcfg.get("monster_ids", []):
                assert mid in data.monsters, f"Unknown monster {mid} in race {rkey}"
        for d in range(1, 20):
            board = generate_bounty_board(data, max_depth_reached=d, world_seed=77, completed_count=0, count=3)
            assert len(board) == 3
            assert len({b["unique_name"] for b in board}) == 3
            for b in board:
                assert b["kind"] == "unique_hunt"
                assert b["monster_id"] in data.monsters
                assert 1 <= int(b["target_level"]) <= 19
                assert b["proof_name"] and b["reward_gp"] >= 75

        # 2. Before accepting any bounty: top bar shows [J WRITS], and ZERO unique bounty guardians exist on Floor 1!
        app.render_frame()
        q_btn = next(b for b in app.hud.buttons if b.action_id == "toggle_quest_log")
        assert q_btn.label == "WRITS"
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=q_btn.rect.center))
        assert app.modals.quest_log_open is True
        app.render_frame()
        q_btn2 = next(b for b in app.hud.buttons if b.action_id == "toggle_quest_log")
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=q_btn2.rect.center))
        assert app.modals.quest_log_open is False

        p.in_town = False
        p.dungeon_level = 1
        fl_before = engine._load_current_floor()
        assert not any(g.get("kind") == "bounty" for g in fl_before.guardians.values())

        # 3. Accept a generated Level 1 unique bounty -> unique target now spawns ONLY on Level 1 (even if all rooms were cleared!)
        p.in_town = True
        avail = engine._available_bounties()
        assert len(avail) == 3
        chosen_b = avail[0]
        assert int(chosen_b["target_level"]) == 1
        engine._accept_bounty_contract(chosen_b)
        engine._clear_prompt(GameMode.EXPLORING)

        # Simulate all rooms on Level 1 previously cleared -> unique target STILL spawns cleanly in a far room!
        p.in_town = False
        p.dungeon_level = 1
        p.cleared_rooms["level_1"] = list(range(50))
        fl = engine._load_current_floor()
        bounty_guards = [(pos, g) for pos, g in fl.guardians.items() if g.get("kind") == "bounty"]
        assert len(bounty_guards) == 1
        bpos, bginfo = bounty_guards[0]
        assert bginfo["bounty_id"] == chosen_b["id"]
        assert bginfo["bounty_name"] == chosen_b["unique_name"]

        # 4. Top-bar button shows WRIT Lv 1, floor aura renders when identified, and abandoning despawns it cleanly!
        app.render_frame()
        b_btn = next(b for b in app.hud.buttons if b.action_id == "toggle_quest_log")
        assert b_btn.label == "WRIT Lv 1"

        # Render with the unique bounty guardian identified in Wyrd-Sight (tests pulsing floor aura)
        engine.visible_tiles.add(bpos)
        engine._perception_rolls[(fl.floor_key, bpos[0], bpos[1])] = True
        app.render_frame()

        # Pressing J opens the Oath & Writs Journal showing Main Oath + Active Unique Hunt-Writ, and J again closes it
        app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_j, unicode="j", mod=0))
        assert app.modals.quest_log_open is True
        app.render_frame()
        assert any(b.action_id == "abandon_bounty" for b in app.modals.buttons)
        app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_j, unicode="j", mod=0))
        assert app.modals.quest_log_open is False

        # Engage the unique bounty guardian -> promotes MonsterInstance with unique name, rank buffs & BOUNTY TARGET intro
        engine._start_encounter("bounty", guardian_pos=bpos, bonus_chest=bool(bginfo.get("bonus_chest")), monster_id=bginfo["monster_id"])
        assert engine.active_monster is not None
        assert engine.active_monster.display_name == chosen_b["unique_name"]
        assert engine.active_monster.bounty_id == chosen_b["id"]
        assert engine.current_prompt is not None and engine.current_prompt.kind == "encounter_intro"
        assert "BOUNTY TARGET:" in engine.current_prompt.title
        app.render_frame()
        app._dispatch_button("prompt:enter")

        # Slay the unique target -> Victory card shows BOUNTY COMPLETE + proof secured, top-bar flips to emerald WRIT DONE!
        engine._finish(engine._resolve_combat_victory(grant_loot=True))
        assert engine.current_prompt is not None and engine.current_prompt.kind == "combat_victory"
        assert "BOUNTY COMPLETE" in engine.current_prompt.body
        assert chosen_b["proof_name"] in engine.current_prompt.body
        app._dispatch_button("prompt:enter")
        for _ in range(4):
            if engine.mode != GameMode.PROMPT or engine.current_prompt is None:
                break
            app._dispatch_button(f"prompt:{engine.current_prompt.options[-1].key}")
        assert engine.mode == GameMode.EXPLORING

        app.render_frame()
        b_btn_done = next(b for b in app.hud.buttons if b.action_id == "toggle_quest_log")
        assert b_btn_done.label == "WRIT DONE!"

        # 5. Also verify abandoning an active bounty despawns its unique guardian from the current floor immediately!
        p.active_bounty = None
        second_b = engine._available_bounties()[1]
        engine._accept_bounty_contract(second_b)
        engine._clear_prompt(GameMode.EXPLORING)
        assert any(g.get("kind") == "bounty" for g in engine.floor.guardians.values())
        engine.abandon_active_bounty()
        assert p.active_bounty is None
        assert not any(g.get("kind") == "bounty" for g in engine.floor.guardians.values())
    finally:
        pygame.quit()


def test_monster_initiative_requires_continue_before_attack_result(monkeypatch, tmp_path: Path) -> None:
    """When the monster wins initiative, show a crimson Continue prompt first, then clear it and run/show its attack."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    import sauengard.core.engine as engine_mod
    from sauengard.core.events import LogEvent

    data = load_game_data()
    engine = GameEngine(data=data, rng=DiceRoller(seed=19), save_dir=tmp_path)
    app = SauengardApp(width=1280, height=760, engine=engine)
    try:
        engine.new_game("InitHero", skip_intro=True)
        p = engine.player
        assert p is not None
        p.in_town = False
        p.dungeon_level = 1
        engine._load_current_floor()
        hp_before = p.hit_points

        # Force monster to win initiative deterministically
        monkeypatch.setattr(
            engine_mod,
            "roll_initiative",
            lambda _pl, mon, _rng, stealth_bonus=0: (
                False,
                LogEvent(f"Initiative: You 6 vs {mon.display_name} 17 — the {mon.display_name} strikes first!", "combat"),
            ),
        )

        engine._start_encounter("regular", monster_id="Goblin")
        assert engine.current_prompt is not None and engine.current_prompt.kind == "encounter_intro"

        # Continue past encounter intro -> MUST land on crimson Monster Initiative prompt BEFORE any attack happens!
        app._dispatch_button("prompt:enter")
        assert engine.mode == GameMode.PROMPT
        assert engine.current_prompt is not None
        assert engine.current_prompt.kind == "combat_beat"
        assert engine.current_prompt.context.get("danger") is True
        assert engine.current_prompt.context.get("dock") == "bottom"
        assert "Seizes Initiative" in engine.current_prompt.title
        assert "Initiative:" in engine.current_prompt.body
        assert [o.label for o in engine.current_prompt.options] == ["Continue"]
        assert p.hit_points == hp_before, "Monster must NOT deal damage before Continue is clicked!"
        assert engine.last_combat_summary == []

        # Render frame: Continue button visible, combat action buttons (Melee/Quantum) NOT active yet
        app.render_frame()
        cont_btn = next(b for b in app.modals.buttons if b.action_id == "prompt:enter")
        assert not any(b.action_id == "combat_attack" for b in app.hud.buttons)

        # Clicking Continue clears the initiative prompt, executes the monster's opening attack, and shows ONLY the attack result!
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=cont_btn.rect.center))
        assert engine.mode == GameMode.COMBAT
        assert engine.current_prompt is None
        assert engine.last_combat_summary, "Monster opening attack result should appear on the combat ticker!"
        assert all("Initiative:" not in txt for _cat, txt in engine.last_combat_summary), (
            f"Initiative message should be cleared after Continue, got {engine.last_combat_summary}"
        )
    finally:
        pygame.quit()


def test_highres_hero_tokens_walk_idle_and_wargear_turntable() -> None:
    """Verify 256x256 hero assets, 8-frame articulated stride, planted idle breathing, and Wargear turntable spin."""
    from pathlib import Path
    import pygame

    from sauengard.core.engine import GameEngine
    from sauengard.gfx.assets import AssetManager
    from sauengard.gfx.inventory_ui import InventoryOverlay, PREVIEW_SPIN_DIRS
    from sauengard.gfx.paperdoll import IDLE_BREATH_FRAMES, WALK_CYCLE_FRAMES, render_player_paperdoll
    from sauengard.gfx.ui_theme import FontSet

    root = Path(__file__).resolve().parents[1]
    armors = ("padded", "leather", "studded", "scale", "half_plate", "full_plate")

    pygame.init()
    try:
        pygame.display.set_mode((1280, 760))

        # 1. All 60 Male & Female armor sprites must be crisp 256x256 native assets
        for gender in ("male_v2", "female_v2"):
            for arm in armors:
                se_path = root / "assets" / "sprites" / "hero" / gender / f"armor_{arm}.png"
                assert se_path.is_file(), f"Missing hero SE sprite: {se_path}"
                assert pygame.image.load(str(se_path)).get_size() == (256, 256), f"{se_path} must be 256x256"
                for d in ("s", "e", "ne", "n"):
                    dp = root / "assets" / "sprites" / "hero" / gender / "dirs" / f"armor_{arm}_{d}.png"
                    assert dp.is_file(), f"Missing hero dir sprite: {dp}"
                    assert pygame.image.load(str(dp)).get_size() == (256, 256), f"{dp} must be 256x256"

        # 2. Articulated 8-frame walk produces distinct stride silhouettes on S, E, SE, and N for both builds
        for build, portrait in (("warrior", "warrior_grim"), ("valkyrie", "valkyrie_raven")):
            app = {"portrait": portrait, "build": build}
            for d in ("s", "e", "se", "n"):
                f1 = render_player_paperdoll(
                    app, armor_id="FullPlate", weapon_id="LongSword", shield_id="KiteShield",
                    cloak_id="ElvenCloak", size=128, direction=d, walk_frame=1, root=root,
                )
                f3 = render_player_paperdoll(
                    app, armor_id="FullPlate", weapon_id="LongSword", shield_id="KiteShield",
                    cloak_id="ElvenCloak", size=128, direction=d, walk_frame=3, root=root,
                )
                f7 = render_player_paperdoll(
                    app, armor_id="FullPlate", weapon_id="LongSword", shield_id="KiteShield",
                    cloak_id="ElvenCloak", size=128, direction=d, walk_frame=7, root=root,
                )
                assert WALK_CYCLE_FRAMES == 8
                assert pygame.image.tobytes(f1, "RGBA") != pygame.image.tobytes(f3, "RGBA"), f"{build} {d} F1 == F3"
                assert pygame.image.tobytes(f3, "RGBA") != pygame.image.tobytes(f7, "RGBA"), f"{build} {d} F3 == F7"

        # 3. Planted 6-frame idle breathing shifts upper torso while keeping bottom boot strip locked to ground!
        assert IDLE_BREATH_FRAMES == 6
        idle_exhale = render_player_paperdoll(
            {"portrait": "warrior_grim", "build": "warrior"},
            armor_id="FullPlate", weapon_id="LongSword", shield_id="KiteShield",
            size=200, direction="se", idle_frame=1, root=root,
        )
        idle_inhale = render_player_paperdoll(
            {"portrait": "warrior_grim", "build": "warrior"},
            armor_id="FullPlate", weapon_id="LongSword", shield_id="KiteShield",
            size=200, direction="se", idle_frame=4, root=root,
        )
        upper_rect = pygame.Rect(0, 0, 200, 120)
        boots_rect = pygame.Rect(0, 174, 200, 26)
        assert pygame.image.tobytes(idle_exhale.subsurface(upper_rect), "RGBA") != pygame.image.tobytes(
            idle_inhale.subsurface(upper_rect), "RGBA"
        ), "Idle breathing should gently animate the hero's chest & weapon"
        assert pygame.image.tobytes(idle_exhale.subsurface(boots_rect), "RGBA") == pygame.image.tobytes(
            idle_inhale.subsurface(boots_rect), "RGBA"
        ), "Idle breathing must keep the hero's boots 100% planted on the ground"

        # 4. Enlarged Wargear alcove + clickable 8-way turntable spin arrows & [ / ] keyboard rotation
        engine = GameEngine()
        engine.new_game("Aldric", appearance={"portrait": "warrior_grim", "build": "warrior"})
        inv = InventoryOverlay(FontSet(), AssetManager(engine.data))
        inv.open_mode("gear")
        vp = pygame.Rect(0, 0, 960, 760)
        surf = pygame.Surface((960, 760))
        inv.draw(surf, vp, engine, (0, 0))

        assert inv.alcove_rect is not None and inv.alcove_rect.width >= 190
        assert inv.spin_left_rect is not None and inv.spin_right_rect is not None
        assert inv.preview_direction == "se"

        # Spin full 360 degrees via right button clicks
        seen_dirs = [inv.preview_direction]
        for _ in range(len(PREVIEW_SPIN_DIRS) - 1):
            consumed, _ = inv.handle_left_down(inv.spin_right_rect.center, engine)
            assert consumed is True
            seen_dirs.append(inv.preview_direction)
        assert len(set(seen_dirs)) == 8, f"Expected all 8 turntable directions, got {seen_dirs}"

        # Click left button once -> steps back cleanly
        prev_dir = inv.preview_direction
        consumed, _ = inv.handle_left_down(inv.spin_left_rect.center, engine)
        assert consumed is True and inv.preview_direction != prev_dir

        # Keyboard [ / ] spin shortcuts also work cleanly
        before_kb = inv.preview_direction
        inv.handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHTBRACKET, mod=0, unicode="]"), engine)
        assert inv.preview_direction != before_kb
        inv.handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_LEFTBRACKET, mod=0, unicode="["), engine)
        assert inv.preview_direction == before_kb
    finally:
        pygame.quit()


def test_doppelganger_taller_than_male_player(monkeypatch) -> None:
    """Doppelganger and BerserkDoppelganger should stand ~4 inches (+3..+6px crown height) taller than the male hero."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from sauengard.gfx.assets import AssetManager

    pygame.init()
    try:
        pygame.display.set_mode((320, 240))
        engine = GameEngine()
        engine.new_game("Aldric", appearance={"portrait": "warrior_grim", "build": "warrior"})
        am = AssetManager(engine.data)
        p_surf = am.get_player_sprite(engine.player, direction="se")
        p_bb = p_surf.get_bounding_rect(min_alpha=140)
        p_crown = p_surf.get_height() - p_bb.top
        for mid in ("Doppelganger", "BerserkDoppelganger"):
            d_surf = am.get_monster_sprite(mid)
            d_bb = d_surf.get_bounding_rect(min_alpha=140)
            d_crown = d_surf.get_height() - d_bb.top
            assert 3 <= (d_crown - p_crown) <= 6, (
                f"Expected {mid} crown ~4px taller than male hero ({p_crown}px), got {d_crown}px"
            )
            assert d_bb.height > p_bb.height
    finally:
        pygame.quit()


def test_male_hero_explicit_grip_pivot_closed_fist_and_5angle_progression(monkeypatch) -> None:
    """Male Hero locks every weapon's (grip_x, grip_y) onto (hand_x, hand_y), uses upward 5-angle stance, local-space foreshortening, and closed fists."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from pathlib import Path
    from sauengard.gfx.paperdoll import (
        _MALE_V2_WEAPON_GRIPS,
        _MALE_V2_WEAPON_NATIVE_DEG,
        _MALE_V2_WEAPON_RIG,
        _load_layer,
        _transform_male_v2_weapon,
        render_player_paperdoll,
    )

    pygame.init()
    try:
        pygame.display.set_mode((256, 256))
        root = Path(__file__).resolve().parents[1]

        # 1. Every male_v2 weapon PNG has an explicit grip pivot & native angle and locks to <=0.5px of (hand_x, hand_y) across all 5 angles
        wpn_files = sorted((root / "assets" / "sprites" / "hero" / "male_v2").glob("wpn_*.png"))
        assert len(wpn_files) == 18
        for wf_path in wpn_files:
            wkey = wf_path.stem
            assert wkey in _MALE_V2_WEAPON_GRIPS, f"Missing explicit grip pivot for {wkey}"
            assert wkey in _MALE_V2_WEAPON_NATIVE_DEG, f"Missing native shaft angle for {wkey}"
            raw = _load_layer(root, "male_v2", wkey)
            assert raw is not None
            raw256 = pygame.transform.smoothscale(raw, (256, 256))
            for d in ("s", "se", "e", "ne", "n"):
                hx, hy = _MALE_V2_WEAPON_RIG[d]["hand"]
                hand_dest = (float(hx) * 2.0, float(hy) * 2.0)
                _, _, world_grip = _transform_male_v2_weapon(
                    raw256, wkey, w_can=256, sc=2.0, base_dir=d, is_2h_wpn=("great" in wkey or "maul" in wkey), hand_dest=hand_dest
                )
                assert abs(world_grip[0] - hand_dest[0]) <= 0.51
                assert abs(world_grip[1] - hand_dest[1]) <= 0.51

        # 2. Consistent UPWARD ready stance across all 5 angles + distortion-free local-space foreshortening
        for d in ("s", "se", "e", "ne", "n"):
            ang = float(_MALE_V2_WEAPON_RIG[d]["target_angle_deg"])
            assert 0.0 < ang < 180.0, f"{d} weapon must point UPWARD, got {ang}"
        assert 135.0 <= float(_MALE_V2_WEAPON_RIG["s"]["target_angle_deg"]) <= 145.0
        assert 25.0 <= float(_MALE_V2_WEAPON_RIG["se"]["target_angle_deg"]) <= 30.0
        assert 18.0 <= float(_MALE_V2_WEAPON_RIG["e"]["target_angle_deg"]) <= 22.0
        assert 42.0 <= float(_MALE_V2_WEAPON_RIG["ne"]["target_angle_deg"]) <= 48.0
        assert 65.0 <= float(_MALE_V2_WEAPON_RIG["n"]["target_angle_deg"]) <= 72.0
        assert (
            float(_MALE_V2_WEAPON_RIG["e"]["target_angle_deg"])
            < float(_MALE_V2_WEAPON_RIG["ne"]["target_angle_deg"])
            < float(_MALE_V2_WEAPON_RIG["n"]["target_angle_deg"])
        )

        # Exact local-space (length_scale, width_scale) foreshortening (no screen-X pancake squashing)
        assert (float(_MALE_V2_WEAPON_RIG["s"]["length_scale"]), float(_MALE_V2_WEAPON_RIG["s"]["width_scale"])) == (0.88, 1.00)
        assert (float(_MALE_V2_WEAPON_RIG["se"]["length_scale"]), float(_MALE_V2_WEAPON_RIG["se"]["width_scale"])) == (0.94, 1.00)
        assert (float(_MALE_V2_WEAPON_RIG["e"]["length_scale"]), float(_MALE_V2_WEAPON_RIG["e"]["width_scale"])) == (1.00, 1.00)
        assert (float(_MALE_V2_WEAPON_RIG["ne"]["length_scale"]), float(_MALE_V2_WEAPON_RIG["ne"]["width_scale"])) == (0.84, 0.96)
        assert (float(_MALE_V2_WEAPON_RIG["n"]["length_scale"]), float(_MALE_V2_WEAPON_RIG["n"]["width_scale"])) == (0.76, 0.92)

        assert _MALE_V2_WEAPON_RIG["s"]["closed_fist"] is True
        assert _MALE_V2_WEAPON_RIG["se"]["closed_fist"] is True
        assert _MALE_V2_WEAPON_RIG["se"]["weapon_over_shield"] is True
        assert _MALE_V2_WEAPON_RIG["e"]["closed_fist"] is True
        assert _MALE_V2_WEAPON_RIG["ne"]["behind"] is True
        assert _MALE_V2_WEAPON_RIG["n"]["behind"] is True

        # 3. Male SE heavy-weapon clearance keeps ShortSword & GreatSword unchanged while clearing shield rim for blunt/axe/maul
        from sauengard.gfx.paperdoll import _get_hero_rig_and_pose
        _, h_sw, a_sw, _ = _get_hero_rig_and_pose("male", "se", "wpn_shortsword")
        _, h_gs, a_gs, _ = _get_hero_rig_and_pose("male", "se", "wpn_greatsword")
        _, h_mc, a_mc, _ = _get_hero_rig_and_pose("male", "se", "wpn_iron_mace")
        assert h_sw == h_gs == (44.5, 69.0) and a_sw == a_gs == 29.0
        assert h_mc[0] < h_sw[0] and h_mc[1] > h_sw[1] and a_mc < a_sw

        # 4. Clean + debug rendering succeeds across all key weapons & armors and produces distinct E/NE/N silhouettes
        appear = {"build": "warrior", "portrait": "warrior_grim"}
        e_img = pygame.image.tobytes(render_player_paperdoll(appear, armor_id="ScaleMail", weapon_id="BattleAxe", shield_id="KiteShield", size=128, direction="e", root=root), "RGBA")
        ne_img = pygame.image.tobytes(render_player_paperdoll(appear, armor_id="ScaleMail", weapon_id="BattleAxe", shield_id="KiteShield", size=128, direction="ne", root=root), "RGBA")
        n_img = pygame.image.tobytes(render_player_paperdoll(appear, armor_id="ScaleMail", weapon_id="BattleAxe", shield_id="KiteShield", size=128, direction="n", root=root), "RGBA")
        assert len({e_img, ne_img, n_img}) == 3
        dbg_s = render_player_paperdoll(appear, armor_id="PaddedArmor", weapon_id="IronMace", shield_id="Buckler", size=256, direction="s", debug_sockets=True, root=root)
        assert dbg_s.get_size() == (256, 256)
    finally:
        pygame.quit()


def test_female_hero_explicit_grip_pivot_closed_fist_and_5angle_progression(monkeypatch) -> None:
    """Female Hero uses the same upward 5-angle rig, local-space foreshortening, closed fists, and <=0.5px grip lock across all 18 weapons & SE walk frames."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    import pygame
    from pathlib import Path
    from sauengard.gfx.paperdoll import (
        _FEMALE_V2_WEAPON_GRIPS,
        _FEMALE_V2_WEAPON_NATIVE_DEG,
        _FEMALE_V2_WEAPON_RIG,
        _load_layer,
        _transform_hero_v2_weapon,
        render_player_paperdoll,
    )

    pygame.init()
    try:
        pygame.display.set_mode((256, 256))
        root = Path(__file__).resolve().parents[1]

        wpn_files = sorted((root / "assets" / "sprites" / "hero" / "female_v2").glob("wpn_*.png"))
        assert len(wpn_files) == 18
        for wf_path in wpn_files:
            wkey = wf_path.stem
            assert wkey in _FEMALE_V2_WEAPON_GRIPS, f"Missing Female grip pivot for {wkey}"
            assert wkey in _FEMALE_V2_WEAPON_NATIVE_DEG, f"Missing Female native shaft angle for {wkey}"
            raw = _load_layer(root, "female_v2", wkey)
            assert raw is not None
            raw256 = pygame.transform.smoothscale(raw, (256, 256))
            for d in ("s", "se", "e", "ne", "n"):
                hx, hy = _FEMALE_V2_WEAPON_RIG[d]["hand"]
                hand_dest = (float(hx) * 2.0, float(hy) * 2.0)
                _, _, world_grip = _transform_hero_v2_weapon(
                    raw256, wkey, gender="female", w_can=256, sc=2.0, base_dir=d, is_2h_wpn=("great" in wkey or "maul" in wkey), hand_dest=hand_dest
                )
                assert abs(world_grip[0] - hand_dest[0]) <= 0.51
                assert abs(world_grip[1] - hand_dest[1]) <= 0.51

        # Consistent UPWARD ready stance across all 5 angles + distortion-free local-space foreshortening
        for d in ("s", "se", "e", "ne", "n"):
            ang = float(_FEMALE_V2_WEAPON_RIG[d]["target_angle_deg"])
            assert 0.0 < ang < 180.0, f"Female {d} weapon must point UPWARD, got {ang}"
        assert 135.0 <= float(_FEMALE_V2_WEAPON_RIG["s"]["target_angle_deg"]) <= 145.0
        assert 20.0 <= float(_FEMALE_V2_WEAPON_RIG["se"]["target_angle_deg"]) <= 28.0
        assert 18.0 <= float(_FEMALE_V2_WEAPON_RIG["e"]["target_angle_deg"]) <= 22.0
        assert 42.0 <= float(_FEMALE_V2_WEAPON_RIG["ne"]["target_angle_deg"]) <= 48.0
        assert 65.0 <= float(_FEMALE_V2_WEAPON_RIG["n"]["target_angle_deg"]) <= 72.0
        assert (
            float(_FEMALE_V2_WEAPON_RIG["e"]["target_angle_deg"])
            < float(_FEMALE_V2_WEAPON_RIG["ne"]["target_angle_deg"])
            < float(_FEMALE_V2_WEAPON_RIG["n"]["target_angle_deg"])
        )
        assert (float(_FEMALE_V2_WEAPON_RIG["s"]["length_scale"]), float(_FEMALE_V2_WEAPON_RIG["s"]["width_scale"])) == (0.88, 1.00)
        assert (float(_FEMALE_V2_WEAPON_RIG["se"]["length_scale"]), float(_FEMALE_V2_WEAPON_RIG["se"]["width_scale"])) == (0.94, 1.00)
        assert (float(_FEMALE_V2_WEAPON_RIG["e"]["length_scale"]), float(_FEMALE_V2_WEAPON_RIG["e"]["width_scale"])) == (1.00, 1.00)
        assert (float(_FEMALE_V2_WEAPON_RIG["ne"]["length_scale"]), float(_FEMALE_V2_WEAPON_RIG["ne"]["width_scale"])) == (0.84, 0.96)
        assert (float(_FEMALE_V2_WEAPON_RIG["n"]["length_scale"]), float(_FEMALE_V2_WEAPON_RIG["n"]["width_scale"])) == (0.76, 0.92)
        assert _FEMALE_V2_WEAPON_RIG["s"]["closed_fist"] is True
        assert _FEMALE_V2_WEAPON_RIG["se"]["closed_fist"] is True
        assert _FEMALE_V2_WEAPON_RIG["se"]["weapon_over_shield"] is True
        assert _FEMALE_V2_WEAPON_RIG["e"]["closed_fist"] is True
        assert _FEMALE_V2_WEAPON_RIG["ne"]["behind"] is True
        assert _FEMALE_V2_WEAPON_RIG["n"]["behind"] is True

        # Female SE heavy-weapon clearance (smooth 26 deg bridging SE->E above upper-thigh behind-torso round shield) & armored steel gauntlets
        from sauengard.gfx.paperdoll import _FEMALE_V2_FIST_PALETTES, _V2_GEAR_LAYOUT, _get_hero_rig_and_pose
        _, fh_sw, fa_sw, _ = _get_hero_rig_and_pose("female", "se", "wpn_shortsword")
        _, fh_mc, fa_mc, _ = _get_hero_rig_and_pose("female", "se", "wpn_iron_mace")
        assert 24.0 <= fa_mc <= 28.0 and abs(fa_mc - fa_sw) <= 4.0
        assert _V2_GEAR_LAYOUT["female"]["se"]["shd"][3] is True  # behind torso, zero floating gap
        for ak in ("armor_padded", "armor_leather", "armor_studded"):
            assert _FEMALE_V2_FIST_PALETTES[ak][4] is False
        for ak in ("armor_scale", "armor_half_plate", "armor_full_plate"):
            assert _FEMALE_V2_FIST_PALETTES[ak][4] is True
            assert max(_FEMALE_V2_FIST_PALETTES[ak][2]) <= 70  # dark charcoal steel midtone, zero beige/skin

        # Distinct E / NE / N renders and clean 4-frame Diagonal SE Walk frames
        appear = {"build": "valkyrie", "portrait": "valkyrie_raven"}
        e_img = pygame.image.tobytes(render_player_paperdoll(appear, armor_id="ScaleMail", weapon_id="BattleAxe", shield_id="Buckler", size=128, direction="e", root=root), "RGBA")
        ne_img = pygame.image.tobytes(render_player_paperdoll(appear, armor_id="ScaleMail", weapon_id="BattleAxe", shield_id="Buckler", size=128, direction="ne", root=root), "RGBA")
        n_img = pygame.image.tobytes(render_player_paperdoll(appear, armor_id="ScaleMail", weapon_id="BattleAxe", shield_id="Buckler", size=128, direction="n", root=root), "RGBA")
        assert len({e_img, ne_img, n_img}) == 3
        walk_bytes = {
            pygame.image.tobytes(
                render_player_paperdoll(appear, armor_id="PaddedArmor", weapon_id="ShortSword", shield_id="NoShield", size=128, direction="se", walk_frame=wf, root=root),
                "RGBA",
            )
            for wf in (1, 2, 3, 7)
        }
        assert len(walk_bytes) == 4
    finally:
        pygame.quit()


def test_fullscreen_startup_splash_button_and_sell_entire_pack(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify fullscreen startup, immediate clickable Splash [F11] Windowed button, and Sell Entire Pack label."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    app = SauengardApp(width=1280, height=760, fullscreen=True)
    try:
        assert app.fullscreen is True
        assert app.splash_active is True
        assert app._fullscreen_notice_timer > 0.0

        app.update(0.5)
        app.render_frame()
        assert app._splash_fs_btn_rect is not None

        # Clicking the top-right [F11] Windowed button on Splash toggles windowed WITHOUT dismissing Splash!
        app._handle_left_click(app._splash_fs_btn_rect.center)
        assert app.fullscreen is False
        assert app.splash_active is True

        # Verify Lucino's bulk-sell button reads "Sell Entire Pack" (never "Sell All Scrap")
        app.splash_active = False
        app._consume_result(app.engine.new_game("Test", world_seed=77, skip_intro=True))
        app._consume_result(app.engine.open_blacksmith())
        app.render_frame()
        liq_btn = next(b for b in app.merchant_ui.buttons if b.action_id == "bs_liquidate")
        assert liq_btn.label == "Sell Entire Pack"
    finally:
        pygame.quit()



