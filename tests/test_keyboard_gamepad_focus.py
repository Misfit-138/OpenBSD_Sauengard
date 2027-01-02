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
    app.combat_anim.update(2.0)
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
    app.audio.set_music_volume(0.50, persist=False)
    app.audio.set_sfx_volume(0.50, persist=False)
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


def test_wave2_inventory_gear_spatial_cursor_pickup_place_swap_and_space_equip() -> None:
    """Wave 2 Gear overlay supports Arrows/Tab/Enter pickup-place-swap and Space/Gamepad X quick-equip/unequip."""
    app = _make_town_app(seed=919)
    p = app.engine.player
    assert p is not None
    p.gold = 3000
    p.level = 6
    wpn_id = next(it.id for it in app.engine.merchant_blacksmith_stock("Weapons") if p.wielded_weapon is None or it.id != p.wielded_weapon.id)
    arm_id = next(it.id for it in app.engine.merchant_blacksmith_stock("Armor") if p.armor is None or it.id != p.armor.id)
    ok_buy1, _, _ = app.engine.merchant_buy_gear(wpn_id, target_xy=(0, 0))
    ok_buy2, _, _ = app.engine.merchant_buy_gear(arm_id, target_xy=(2, 0))
    assert ok_buy1 and ok_buy2

    # Open Gear via keyboard 'I'
    app.handle_event(_key(pygame.K_i))
    app.render_frame()
    inv = app.inventory_ui
    assert inv.is_open and inv.mode == "gear"

    # Pick up weapon at (0,0) with Enter, move right 4 cells to (4,0), place with Enter!
    app.handle_event(_key(pygame.K_RETURN))
    assert inv.kb_focus_active and inv.held is not None and inv.held.item.id == wpn_id
    for _ in range(4):
        app.handle_event(_key(pygame.K_RIGHT))
    app.handle_event(_key(pygame.K_RETURN))
    assert inv.held is None
    placed = p.pack_grid.item_at(4, 0)
    assert placed is not None and placed.item.id == wpn_id

    # Quick-equip weapon directly from (4,0) using Space (Option A Quick-Action)!
    app.handle_event(_key(pygame.K_SPACE))
    assert p.wielded_weapon is not None and p.wielded_weapon.id == wpn_id

    # Tab (RB) to Paper-Doll (starts on center Armor), step Left onto Weapon slot, press Gamepad X (2) -> unequips weapon!
    app.handle_event(_pad_btn(5))  # RB -> paperdoll (center Armor)
    assert inv.focus_zone == "paperdoll"
    app.handle_event(_key(pygame.K_LEFT))  # 2D Paper-Doll step: Armor -> Weapon!
    app.handle_event(_pad_btn(2))  # X -> quick unequip weapon
    assert p.wielded_weapon is not None and p.wielded_weapon.id == "BareFists"
    assert any(e.item.id == wpn_id for e in p.pack_grid.entries)

    # Gamepad B closes Gear overlay cleanly
    app.handle_event(_pad_btn(1))
    assert not inv.is_open


def test_wave2_stash_and_satchel_keyboard_gamepad_transfer() -> None:
    """Wave 2 Iron Stash & Dungeon Satchel support Tab/Arrows/Enter spatial moves and Space/X instant transfers."""
    app = _make_town_app(seed=929)
    p = app.engine.player
    assert p is not None
    p.gold = 2000
    p.level = 6
    wpn_id = next(it.id for it in app.engine.merchant_blacksmith_stock("Weapons") if p.wielded_weapon is None or it.id != p.wielded_weapon.id)
    ok_buy, _, _ = app.engine.merchant_buy_gear(wpn_id, target_xy=(0, 0))
    assert ok_buy

    # 1. Open Fieldenberg Iron Stash, Tab to Pack, press Space -> transfers weapon into 10x8 Stash!
    app._consume_result(app.engine.town_action("stash"))
    app.render_frame()
    inv = app.inventory_ui
    assert inv.is_open and inv.mode == "stash"
    assert inv.focus_zone == "stash"

    app.handle_event(_key(pygame.K_TAB))  # -> pack
    assert inv.focus_zone == "pack"
    app.handle_event(_key(pygame.K_RETURN, shift=True))  # Option 1: Shift+Enter quick-transfers to stash!
    assert any(e.item.id == wpn_id for e in p.stash_grid.entries)
    assert not any(e.item.id == wpn_id for e in p.pack_grid.entries)

    # Shift+Tab back to Stash, press Gamepad X -> transfers weapon back into Pack!
    app.handle_event(_key(pygame.K_TAB, shift=True))
    assert inv.focus_zone == "stash"
    app.handle_event(_pad_btn(2))
    assert any(e.item.id == wpn_id for e in p.pack_grid.entries)
    app.handle_event(_key(pygame.K_ESCAPE))
    assert not inv.is_open

    # 2. Dungeon Satchel: drop weapon to floor, open via Enter, press Space to take it back (auto-closes!)
    app._consume_result(app.engine.enter_dungeon())
    app._stairs_transition = None
    for _ in range(4):
        app.render_frame()
        if app.engine.mode == GameMode.CUTSCENE:
            app.handle_event(_pad_btn(0))
    app.render_frame()

    entry = next(e for e in p.pack_grid.entries if e.item.id == wpn_id)
    app.engine.inventory_remove_entry("pack", entry)
    ok_d, _, _ = app.engine.inventory_drop_item_to_floor(entry.item, open_tray=False)
    assert ok_d

    app.handle_event(_key(pygame.K_RETURN))  # Enter opens adjacent floor satchel
    app.render_frame()
    assert inv.is_open and inv.mode == "satchel" and inv.focus_zone == "satchel"
    app.handle_event(_key(pygame.K_SPACE))  # Space quick-takes spoil & keeps screen open for Pack management
    app.render_frame()
    assert inv.is_open and inv.mode == "satchel" and inv.focus_zone == "pack"
    assert any(e.item.id == wpn_id for e in p.pack_grid.entries)
    app.handle_event(_key(pygame.K_ESCAPE))  # Player closes explicitly when done
    assert not inv.is_open


def test_wave2_merchants_keyboard_gamepad_buy_place_sell_and_tabs() -> None:
    """Wave 2 Town Merchants (Lucino, Jahns, Oswin) are 100% operable via Keyboard & Steam Deck Gamepad."""
    from sauengard.core.inventory import total_consumable_count

    app = _make_town_app(seed=939)
    p = app.engine.player
    assert p is not None
    p.gold = 5000
    p.level = 6
    p.town_expansion_stage = 2  # Unlocks Oswin's Curio Cart in Fieldenberg

    # 1. Lucino's Blacksmith: Up -> Tabs -> Right to Armor -> Down to Wares -> Enter picks up & jumps to Pack -> place at (3,0) -> Shift+Enter instant-sells!
    app._consume_result(app.engine.open_blacksmith())
    app.render_frame()
    m_ui = app.merchant_ui
    assert m_ui.is_open and m_ui.merchant == "blacksmith"

    app.handle_event(_key(pygame.K_UP))  # wares top row -> tabs
    assert m_ui.focus_zone == "tabs"
    app.handle_event(_key(pygame.K_RIGHT))  # Weapons -> Armor
    assert m_ui.bs_tab == "Armor"
    app.render_frame()

    app.handle_event(_key(pygame.K_DOWN))  # tabs -> wares
    assert m_ui.focus_zone == "wares"
    gold_before = p.gold
    app.handle_event(_key(pygame.K_RETURN))  # Lift first armor onto cursor -> auto-jumps into Pack!
    assert m_ui.held is not None and m_ui.focus_zone == "pack"
    for _ in range(3):
        app.handle_event(_key(pygame.K_RIGHT))
    app.handle_event(_key(pygame.K_RETURN))  # Place & buy at exact (3, 0)!
    assert m_ui.held is None
    assert p.gold < gold_before
    bought = p.pack_grid.item_at(3, 0)
    assert bought is not None

    # Option 1: Shift+Enter on the bought armor in Pack instant-sells it to Lucino (Space equips safely without selling!)
    gold_mid = p.gold
    app.handle_event(_key(pygame.K_RETURN, shift=True))
    assert p.gold > gold_mid
    assert p.pack_grid.item_at(3, 0) is None

    # Leave Lucino via Gamepad B
    app.handle_event(_pad_btn(1))
    assert not m_ui.is_open

    # 2. Jahns' Quantum Chemist: Gamepad X instant-buys Healing Potion; Tab -> Pack -> Tab -> Belt -> Shift+Enter sells 1 back!
    app._consume_result(app.engine.town_action("chemist"))
    app.render_frame()
    assert m_ui.is_open and m_ui.merchant == "chemist"
    heals_0 = total_consumable_count(p, "potions_of_healing")
    app.handle_event(_pad_btn(2))  # Gamepad X instant-buy focused ware (Healing Potion)
    assert total_consumable_count(p, "potions_of_healing") == heals_0 + 1

    app.handle_event(_pad_btn(5))  # RB -> pack
    app.handle_event(_pad_btn(5))  # RB -> belt
    assert m_ui.focus_zone == "belt"
    app.handle_event(_key(pygame.K_RETURN, shift=True))  # Option 1: Shift+Enter sells 1 Healing Potion from Belt!
    assert total_consumable_count(p, "potions_of_healing") == heals_0
    app.handle_event(_pad_btn(1))  # B leaves Chemist
    assert not m_ui.is_open

    # 3. Oswin's Curio Cart: Enter on Thieves' Lockpick buys Lockpick immediately; Esc leaves!
    app._consume_result(app.engine.town_action("curio_cart"))
    app.render_frame()
    assert m_ui.is_open and m_ui.merchant == "curio_cart"
    lp_before = p.lockpicks
    app.handle_event(_key(pygame.K_RETURN))
    assert p.lockpicks == lp_before + 1
    app.handle_event(_key(pygame.K_ESCAPE))
    assert not m_ui.is_open


def test_title_screen_settings_modal_mouse_keyboard_and_persistence(tmp_path) -> None:
    """Title Screen exposes a forged SETTINGS button and modal for Music, SFX, Mute, Fullscreen & Defaults."""
    app = SauengardApp(width=1280, height=760)
    app.splash_active = False
    app.audio._settings_path = tmp_path / "audio_settings.json"
    app.audio.muted = False
    app.audio.set_music_volume(0.55, persist=False)
    app.audio.set_sfx_volume(0.75, persist=False)
    app.render_frame()

    assert app.engine.mode == GameMode.TITLE
    settings_btn = next((b for b in app.modals.buttons if b.action_id == "toggle_system_menu"), None)
    assert settings_btn is not None

    # Clicking the top-right SETTINGS button opens the Title Settings modal focused on Music Volume
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=settings_btn.rect.center))
    app.render_frame()
    assert app.modals.system_menu_open is True
    assert app.modals.focused_system_target() == "slider:music"
    assert any(b.action_id == "reset_audio_defaults" for b in app.modals.buttons)
    assert any(b.action_id == "test_sfx_preview" for b in app.modals.buttons)

    # Left/Right adjusts Music Volume; Down -> Left/Right adjusts SFX Volume; neither leaks into name_input!
    app.handle_event(_key(pygame.K_RIGHT))
    assert abs(app.audio.music_volume - 0.60) < 1e-6
    app.handle_event(_key(pygame.K_DOWN))
    assert app.modals.focused_system_target() == "slider:sfx"
    app.handle_event(_key(pygame.K_LEFT))
    assert abs(app.audio.sfx_volume - 0.70) < 1e-6

    # Mouse click + drag on Music slider updates volume live and persists on mouse up
    m_rect = app.modals.music_slider_rect
    drag_pos = (m_rect.x + int(m_rect.width * 0.25), m_rect.centery)
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=drag_pos))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=drag_pos))
    assert abs(app.audio.music_volume - 0.25) < 0.02
    assert app.audio._settings_path.is_file()

    # Hotkeys M (Mute) and R (Reset Audio Defaults) work cleanly without typing into Hero Name
    app.handle_event(_key(pygame.K_m, unicode="m"))
    assert app.audio.muted is True
    assert app.modals.name_input == ""

    app.handle_event(_key(pygame.K_r, unicode="r"))
    assert app.audio.muted is False
    assert abs(app.audio.music_volume - 0.55) < 1e-6
    assert abs(app.audio.sfx_volume - 0.75) < 1e-6
    assert app.modals.name_input == ""

    # Esc closes Settings back to Title Screen; Esc again on name_input re-opens Settings
    app.handle_event(_key(pygame.K_ESCAPE))
    assert app.modals.system_menu_open is False
    assert app.engine.mode == GameMode.TITLE
    app.handle_event(_key(pygame.K_ESCAPE))
    assert app.modals.system_menu_open is True
    app.handle_event(_key(pygame.K_ESCAPE))
    assert app.modals.system_menu_open is False
    pygame.quit()


