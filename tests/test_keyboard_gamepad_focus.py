"""Wave 1 Unified Keyboard & Steam Deck / Gamepad Focus Tests.

Verifies end-to-end keyboard-only (Arrows, Tab/Shift+Tab, Enter, Space, Esc) and
synthetic SDL2/Steam Deck gamepad (`JOYBUTTONDOWN` + `GamepadMenuRepeater`) control
across Title/Char-Create, Prompts, Combat Bar, Grimoire, System Menu sliders,
Bestiary filters, Quest Journal, End Screen, and Town/Dungeon Interact.
"""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from sauengard.core.events import GameMode
from sauengard.gfx.app import SauengardApp
from sauengard.gfx.focus import GamepadMenuRepeater, UIAction


def _key(k: int, *, shift: bool = False, unicode: str = "") -> pygame.event.Event:
    mod = pygame.KMOD_SHIFT if shift else 0
    return pygame.event.Event(pygame.KEYDOWN, key=k, mod=mod, unicode=unicode)


def _pad_btn(btn_idx: int) -> pygame.event.Event:
    return pygame.event.Event(pygame.JOYBUTTONDOWN, button=btn_idx)


def _make_town_app(seed: int = 515) -> SauengardApp:
    from sauengard.core.dice import DiceRoller

    app = SauengardApp(width=1280, height=760)
    app.splash_active = False
    app.engine.rng = DiceRoller(seed=seed)
    res = app.engine.new_game("Aldric")
    app._consume_result(res)
    if app.engine.mode == GameMode.CUTSCENE:
        app._consume_result(app.engine.dismiss_cutscene())
    app.render_frame()
    return app


def test_title_screen_random_name_tab_and_gamepad_start() -> None:
    """Title Screen supports Random Name, Tab/Shift+Tab, Arrows, and Gamepad A/RB without typing."""
    app = SauengardApp(width=1280, height=760)
    app.splash_active = False
    app.render_frame()

    assert app.engine.mode == GameMode.TITLE
    assert app.modals.title_focus_id == "name_input"
    assert app.modals.name_input == ""

    # Tab -> Random Name button; Enter generates a grimdark Warrior name
    app.handle_event(_key(pygame.K_TAB))
    assert app.modals.title_focus_id == "random_name"
    app.handle_event(_key(pygame.K_RETURN))
    first_name = app.modals.name_input
    assert len(first_name) >= 3

    # Tab -> Male -> Tab -> Female; Space selects Valkyrie build
    app.handle_event(_key(pygame.K_TAB))
    assert app.modals.title_focus_id == "set_app:build:warrior"
    app.handle_event(_key(pygame.K_TAB))
    assert app.modals.title_focus_id == "set_app:build:valkyrie"
    app.handle_event(_key(pygame.K_SPACE))
    assert app.modals.appearance["build"] == "valkyrie"

    # Shift+Tab back to Random Name via Gamepad LB (4) twice, then A (0) rolls a fresh Valkyrie name
    app.handle_event(_pad_btn(4))  # warrior
    app.handle_event(_pad_btn(4))  # random_name
    assert app.modals.title_focus_id == "random_name"
    app.handle_event(_pad_btn(0))  # A -> random_name
    assert len(app.modals.name_input) >= 3
    assert app.modals.name_input != first_name

    # Navigate to Begin Descent and confirm via Gamepad A
    while app.modals.title_focus_id != "start_default":
        app.handle_event(_key(pygame.K_TAB))
    app.handle_event(_pad_btn(0))
    assert app.engine.mode != GameMode.TITLE
    assert app.engine.player is not None
    assert app.engine.player.name == app.modals.name_input


def test_combat_bar_focus_and_grimoire_tier_spell_navigation() -> None:
    """Combat bar cycles enabled actions (skipping disabled ones) and Grimoire switches tiers & casts via keyboard/gamepad."""
    app = _make_town_app(seed=616)
    p = app.engine.player
    assert p is not None
    p.quantum_level = 3
    p.quantum_units = 10
    p.maximum_quantum_units = 10
    p.potions_of_healing = 2
    p.poisoned = False
    p.necrotic = False
    p.is_playtest = True

    # Enter dungeon & spawn a Goblin directly into combat
    app._consume_result(app.engine.enter_dungeon())
    app._consume_result(app.engine.playtest_action("spawn_monster", "Goblin"))
    # Dismiss encounter intro / initiative prompts via Enter/A cleanly
    for _ in range(4):
        app.render_frame()
        if app.engine.mode == GameMode.PROMPT:
            app._defer_prompt_timer = 0.0
            app.handle_event(_key(pygame.K_RETURN))
    app.render_frame()

    assert app.engine.mode == GameMode.COMBAT
    assert app._valid_combat_focus_action() == "combat_attack"

    # Right / Tab moves focus from Melee -> Quantum (and skips disabled Antidote/Elixir)
    app.handle_event(_key(pygame.K_RIGHT))
    assert app._valid_combat_focus_action() == "open_grimoire"

    # Confirm opens Grimoire; Right / RB switches T1 -> T2; Down steps spell; Enter casts!
    app.handle_event(_key(pygame.K_RETURN))
    app.render_frame()
    assert app.modals.grimoire_open
    assert app.modals.grimoire_tier == 1

    app.handle_event(_pad_btn(5))  # RB -> Tier 2
    assert app.modals.grimoire_tier == 2
    app.handle_event(_key(pygame.K_TAB))  # Tab -> Tier 3
    assert app.modals.grimoire_tier == 3
    app.handle_event(_key(pygame.K_TAB, shift=True))  # Shift+Tab -> Tier 2
    assert app.modals.grimoire_tier == 2
    app.handle_event(_key(pygame.K_LEFT))  # Left -> Tier 1
    assert app.modals.grimoire_tier == 1

    app.handle_event(_key(pygame.K_DOWN))
    assert app.modals.grimoire_focus_idx == 1
    # Back to slot 0 (Quantum Missile) and cast with Gamepad A
    app.handle_event(_key(pygame.K_UP))
    qu_before = p.quantum_units
    app.handle_event(_pad_btn(0))
    assert not app.modals.grimoire_open
    assert p.quantum_units < qu_before


def test_system_menu_sliders_bestiary_filters_and_quest_journal_safe_focus() -> None:
    """System Menu sliders adjust via Left/Right, Bestiary filters cycle via Tab/RB, and Quest Journal defaults safely to Close."""
    app = _make_town_app(seed=717)
    p = app.engine.player
    assert p is not None

    # 1. System Menu: Esc opens focused on Resume Expedition; Up moves to SFX & Music sliders
    app.handle_event(_key(pygame.K_ESCAPE))
    app.render_frame()
    assert app.modals.system_menu_open
    assert app.modals.focused_system_target() == "close_system_menu"

    app.handle_event(_key(pygame.K_UP))
    assert app.modals.focused_system_target() == "slider:sfx"
    sfx_before = app.audio.sfx_volume
    app.handle_event(_key(pygame.K_LEFT))
    assert app.audio.sfx_volume < sfx_before

    app.handle_event(_key(pygame.K_UP))
    assert app.modals.focused_system_target() == "slider:music"
    mus_before = app.audio.music_volume
    app.handle_event(_key(pygame.K_RIGHT))
    assert app.audio.music_volume > mus_before

    # Move down to Bestiary button and press Enter to open Bestiary
    app.handle_event(_key(pygame.K_DOWN))  # sfx
    app.handle_event(_key(pygame.K_DOWN))  # Resume
    app.handle_event(_key(pygame.K_DOWN))  # Bestiary
    assert app.modals.focused_system_target() == "open_bestiary"
    app.handle_event(_key(pygame.K_RETURN))
    app.render_frame()
    assert app.modals.bestiary_open
    assert app.modals.bestiary_filter == "all"

    # 2. Bestiary: Tab / RB cycles category filters; B / Esc closes
    app.handle_event(_key(pygame.K_TAB))
    assert app.modals.bestiary_filter == "lv1_4"
    app.handle_event(_pad_btn(5))  # RB
    assert app.modals.bestiary_filter == "lv5_9"
    app.handle_event(_pad_btn(4))  # LB
    assert app.modals.bestiary_filter == "lv1_4"
    app.handle_event(_pad_btn(1))  # B closes Bestiary
    assert not app.modals.bestiary_open
    app.handle_event(_pad_btn(1))  # B closes System Menu
    assert not app.modals.system_menu_open

    # 3. Quest Journal with active bounty: defaults safely to Close so Enter doesn't abandon it!
    p.active_bounty = {
        "id": "b_test",
        "kind": "unique_hunt",
        "unique_name": "Grishnak the Ironjaw",
        "species_name": "Goblin",
        "rank_label": "Captain",
        "title": "Hunt Grishnak",
        "count": 1,
        "progress": 0,
        "min_depth": 1,
        "max_depth": 1,
        "reward_gp": 120,
        "reward_xp": 80,
    }
    app.handle_event(_key(pygame.K_j))
    app.render_frame()
    assert app.modals.quest_log_open
    assert app.modals.focused_quest_action() == "close_quest_log"
    app.handle_event(_key(pygame.K_RETURN))
    assert not app.modals.quest_log_open
    assert p.active_bounty is not None  # Safe default preserved the bounty!

    # Re-open, Tab to Abandon Contract, press Enter -> bounty abandoned cleanly
    app.handle_event(_key(pygame.K_j))
    app.render_frame()
    app.handle_event(_key(pygame.K_LEFT))
    assert app.modals.focused_quest_action() == "abandon_bounty"
    app.handle_event(_key(pygame.K_RETURN))
    assert p.active_bounty is None


def test_standard_prompt_focus_town_interact_and_dungeon_tab_automap() -> None:
    """Standard prompts navigate via Arrows/Tab + Enter/A; Town Enter talks to adjacent NPCs; Dungeon Tab stays Automap & Enter opens adjacent satchel."""
    app = _make_town_app(seed=818)
    p = app.engine.player
    assert p is not None

    # 1. Town Enter/A interacts with adjacent outdoor NPC (Watchman Bramwell / Maren)
    npc = next(
        n
        for n in app.engine.town.npcs
        if n.is_unlocked(p.town_expansion_stage) and n.action not in ("blacksmith", "chemist", "curio_cart")
    )
    talk_tile = app.engine.town.nearest_talk_tile(npc, (p.town_x, p.town_y), town_stage=p.town_expansion_stage)
    p.town_x, p.town_y = talk_tile
    app.render_frame()

    app.handle_event(_key(pygame.K_RETURN))
    app._defer_prompt_timer = 0.0
    app.render_frame()
    assert app.engine.mode == GameMode.PROMPT
    assert app.engine.current_prompt is not None
    assert not app.merchant_ui.is_open

    # Standard prompt: Tab/Down moves focus, Enter/B interacts cleanly!
    app.handle_event(_key(pygame.K_TAB))
    assert app.modals.prompt_focus_idx >= 0
    # Cancel out cleanly via Gamepad B
    app.handle_event(_pad_btn(1))
    assert app.engine.mode == GameMode.TOWN

    # 2. Dungeon Exploration: dismiss first_descent cutscene via Gamepad A, then verify Tab Automap & Enter Satchel!
    app._consume_result(app.engine.enter_dungeon())
    app._stairs_transition = None
    for _ in range(4):
        app.render_frame()
        if app.engine.mode == GameMode.CUTSCENE:
            app.handle_event(_pad_btn(0))  # Gamepad A pages / dismisses cutscene
    app.render_frame()
    assert app.engine.mode == GameMode.EXPLORING

    map_before = app.show_automap
    app.handle_event(_key(pygame.K_TAB))
    assert app.show_automap != map_before

    # Unequip starting weapon into pack & drop onto floor to create an Abandoned Satchel, then open via Enter!
    ok_un, _ = app.engine.inventory_unequip_slot("weapon")
    assert ok_un and p.pack_grid.entries
    item_to_drop = p.pack_grid.entries[0].item
    app.engine.inventory_remove_entry("pack", p.pack_grid.entries[0])
    ok_drop, _msg_drop, _evs = app.engine.inventory_drop_item_to_floor(item_to_drop, open_tray=False)
    assert ok_drop
    app.handle_event(_key(pygame.K_RETURN))
    app.render_frame()
    assert app.inventory_ui.is_open and app.inventory_ui.mode == "satchel"

    # Gamepad B closes Satchel cleanly
    app.handle_event(_pad_btn(1))
    assert not app.inventory_ui.is_open


def test_gamepad_menu_repeater_initial_delay_and_repeat_rate() -> None:
    """GamepadMenuRepeater fires immediately on stick push, waits initial_delay, then pulses smoothly."""

    class _FakeJoy:
        def __init__(self) -> None:
            self.ax = 0.0
            self.ay = 0.0

        def get_numhats(self) -> int:
            return 0

        def get_numaxes(self) -> int:
            return 2

        def get_axis(self, idx: int) -> float:
            return self.ax if idx == 0 else self.ay

    joy = _FakeJoy()
    rep = GamepadMenuRepeater(deadzone=0.45, initial_delay=0.30, repeat_interval=0.10)

    # Neutral -> None
    assert rep.poll({0: joy}, 0.05) is None
    # Push down -> immediate pulse
    joy.ay = 0.9
    assert rep.poll({0: joy}, 0.05) == UIAction.NAV_DOWN
    # Hold below initial_delay -> silent
    assert rep.poll({0: joy}, 0.15) is None
    # Cross initial_delay -> repeat pulse
    assert rep.poll({0: joy}, 0.16) == UIAction.NAV_DOWN
    # Next repeat_interval -> pulses again
    assert rep.poll({0: joy}, 0.10) == UIAction.NAV_DOWN
    # Release -> resets cleanly
    joy.ay = 0.0
    assert rep.poll({0: joy}, 0.05) is None
