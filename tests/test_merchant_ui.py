"""End-to-end headless GUI test suite for Phase 2 Diablo 1 / Fate Town Merchant UIs.

Verifies Lucino's Forge (Blacksmith), Jahns' Quantum Chemist, and Oswin's Curio Cart through
real `SauengardApp` mouse & keyboard events:
- Drag-to-buy into exact `10x4` pack cells & right-click quick-buy
- Drag-to-sell onto merchant counter & right-click instant sell
- Wrong-merchant polite refusal with safe snap-back (no item loss!)
- Repair All, Open Paper-Doll round-trip, and Liquidate Pack preserving 1x1 pack potions
- Chemist belt/pack buy & sell (selling pack reserves before ready belt slots)
- Oswin's Lockpicks, discounted consumables, Mystery Curio unwrap, and Escape exit
"""

from __future__ import annotations

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode
from sauengard.core.inventory import pack_consumable_count, total_consumable_count
from sauengard.gfx.app import SauengardApp


def _make_town_app(seed: int = 123) -> tuple[SauengardApp, GameEngine]:
    data = load_game_data()
    eng = GameEngine(data=data, rng=DiceRoller(seed=seed))
    eng.new_game("Playtest", world_seed=seed, skip_intro=True)
    assert eng.player is not None
    eng.player.town_expansion_stage = 4
    eng.player.gold = 5000
    app = SauengardApp(width=1280, height=760, engine=eng)
    app.splash_active = False
    return app, eng


def test_blacksmith_drag_buy_drag_sell_repair_paperdoll_and_liquidate() -> None:
    """Lucino's Forge supports category tabs, drag-buy into exact cells, R-click/drag sell, Repair All, Paper-Doll, & Liquidate."""
    app, eng = _make_town_app(seed=101)
    p = eng.player
    assert p is not None
    p.wielded_weapon.durability = max(1, p.wielded_weapon.max_durability - 10)

    app._consume_result(eng.open_blacksmith())
    app.render_frame()
    m_ui = app.merchant_ui
    assert m_ui.is_open and m_ui.merchant == "blacksmith"
    assert all(b.hotkey == "" for b in m_ui.buttons)

    # 1. Repair All button mends worn weapon immediately
    rep_btn = next(b for b in m_ui.buttons if b.action_id == "bs_repair_all")
    assert rep_btn.enabled
    app._handle_left_click(rep_btn.rect.center)
    assert p.wielded_weapon.durability == p.wielded_weapon.max_durability

    # 2. Switch to Armor tab: Right-clicking ElvenCloak in Pack equips/swaps it (NEVER sells!)
    app.render_frame()
    arm_tab = next(t for t in m_ui.tab_buttons if t.action_id == "bs_tab:Armor")
    app._handle_left_click(arm_tab.rect.center)
    app.render_frame()
    clk = next(e for e in p.pack_grid.entries if e.item.id == "ElvenCloak")
    clk_pos = (
        m_ui.pack_grid_rect.x + clk.gx * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
        m_ui.pack_grid_rect.y + clk.gy * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
    )
    gold_before_rclick = p.gold
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=clk_pos))
    assert p.gold == gold_before_rclick, "Right-Click on Pack at Blacksmith must NEVER accidentally sell!"
    assert p.cloak.id == "ElvenCloak", "Right-Click on Pack at Blacksmith must equip/swap gear!"
    # Now Shift+Left-Click the swapped-in cloak sitting in pack to free columns 8-9 (verifying intentional Shift+Click sell!)
    app.render_frame()
    old_clk = p.pack_grid.item_at(clk.gx, clk.gy)
    if old_clk is not None:
        orig_mods = pygame.key.get_mods
        pygame.key.get_mods = lambda: pygame.KMOD_SHIFT  # type: ignore[method-assign]
        try:
            app._handle_left_click(clk_pos)
        finally:
            pygame.key.get_mods = orig_mods  # type: ignore[method-assign]
        assert p.gold > gold_before_rclick

    # Drag LeatherArmor (2x3) from Lucino's shelf directly into freed cells (8, 0)
    app.render_frame()
    lth_slot = next(s for s in m_ui.ware_slots if s[1] == "LeatherArmor")
    drop_pt = (
        m_ui.pack_grid_rect.x + 9 * m_ui.pack_cell_px,
        m_ui.pack_grid_rect.y + 1 * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
    )
    gold_before_buy = p.gold
    app._handle_left_click(lth_slot[5].center)
    assert m_ui.held is not None and m_ui.held.item.id == "LeatherArmor"
    app.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=drop_pt, rel=(10, 0), buttons=(1, 0, 0)))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=drop_pt))
    assert m_ui.held is None
    assert p.gold == gold_before_buy - lth_slot[3]
    assert p.pack_grid.item_at(8, 0) is not None and p.pack_grid.item_at(8, 0).item.id == "LeatherArmor"

    # 3. Drag LeatherArmor back left onto Lucino's counter -> sells AND adds to Lucino's Buyback tab!
    app.render_frame()
    lth_pos = (
        m_ui.pack_grid_rect.x + 8 * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
        m_ui.pack_grid_rect.y + 0 * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
    )
    gold_before_drag_sell = p.gold
    app._handle_left_click(lth_pos)
    assert m_ui.held is not None and m_ui.held.item.id == "LeatherArmor"
    app.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=m_ui.counter_rect.center, rel=(-20, 0), buttons=(1, 0, 0)))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=m_ui.counter_rect.center))
    assert m_ui.held is None
    assert p.gold > gold_before_drag_sell
    assert not any(e.item.id == "LeatherArmor" for e in p.pack_grid.entries)
    assert any(it.id == "LeatherArmor" for it, _pr in eng.merchant_buyback_items("lucino"))

    # 3b. Open Lucino's Buyback tab and reclaim LeatherArmor at the exact gold received!
    app.render_frame()
    bb_tab = next(t for t in m_ui.tab_buttons if t.action_id == "bs_tab:Buyback")
    app._handle_left_click(bb_tab.rect.center)
    app.render_frame()
    bb_slot = next(s for s in m_ui.ware_slots if s[0] == "ware_buyback" and s[2] is not None and s[2].id == "LeatherArmor")
    app._handle_left_click(bb_slot[5].center)
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=bb_slot[5].center))
    assert p.gold == gold_before_drag_sell, "Buyback must cost the exact GP received on sale!"
    assert any(e.item.id == "LeatherArmor" for e in p.pack_grid.entries)

    # 4. Right-clicking a 1x1 Healing Potion in pack at Lucino's Forge loads it into Belt (NEVER sells!)
    from sauengard.core.models import Item
    if not any(e.item.id == "HealingPotion" for e in p.pack_grid.entries):
        p.pack_grid.add_auto(Item.from_catalog(eng.data, "HealingPotion"))
    app.render_frame()
    pot_e = next(e for e in p.pack_grid.entries if e.item.id == "HealingPotion")
    pot_pos = (
        m_ui.pack_grid_rect.x + pot_e.gx * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
        m_ui.pack_grid_rect.y + pot_e.gy * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
    )
    gold_pre_pot = p.gold
    heals_pre_pot = total_consumable_count(p, "potions_of_healing")
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=pot_pos))
    assert p.gold == gold_pre_pot
    assert total_consumable_count(p, "potions_of_healing") == heals_pre_pot

    # 5. Open Paper-Doll from Forge -> jumps to Gear Paper-Doll, Escape returns seamlessly to Lucino's Forge!
    app.render_frame()
    pd_btn = next(b for b in m_ui.buttons if b.action_id == "merch_manage_gear")
    app._handle_left_click(pd_btn.rect.center)
    app.render_frame()
    assert app.inventory_ui.is_open and app.inventory_ui.mode == "gear" and not m_ui.is_open
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    app.render_frame()
    assert m_ui.is_open and m_ui.merchant == "blacksmith"

    # 6. Liquidate Pack sells all remaining equipment while preserving 1x1 pack potions!
    pots_before = pack_consumable_count(p, "potions_of_healing")
    liq_btn = next(b for b in m_ui.buttons if b.action_id == "bs_liquidate")
    app._handle_left_click(liq_btn.rect.center)
    assert sum(len(v) for v in p.pack.values()) == 0
    assert pack_consumable_count(p, "potions_of_healing") == pots_before


def test_chemist_buy_sell_pack_belt_and_refusal_snapback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Jahns' Chemist buys into Belt/1x1 Pack, moves Belt->Pack on R-click (safe!), sells on Shift+Click/Drag + Buyback."""
    app, eng = _make_town_app(seed=202)
    p = eng.player
    assert p is not None

    app._consume_result(eng.open_chemist())
    app.render_frame()
    m_ui = app.merchant_ui
    assert m_ui.is_open and m_ui.merchant == "chemist"

    # 1. Single-click (down + up) Healing Potion buys 1 into Belt or 1x1 pack reserve
    heals_before = total_consumable_count(p, "potions_of_healing")
    heal_slot = next(s for s in m_ui.ware_slots if s[1] == "potions_of_healing")
    app._handle_left_click(heal_slot[5].center)
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=heal_slot[5].center))
    assert total_consumable_count(p, "potions_of_healing") == heals_before + 1

    # 2. Right-click a Healing Potion socket on Quick Belt moves it safely to Pack (NEVER sells!); Shift+Left-Click sells + Buyback!
    app.render_frame()
    heal_bidx = next(i for i, it in enumerate(p.belt_slots) if it is not None and it.id == "HealingPotion")
    belt_r = m_ui.belt_slot_rects[heal_bidx]
    gold_pre_r = p.gold
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=belt_r.center))
    assert p.gold == gold_pre_r, "Right-Click on Belt at Jahns must NEVER accidentally sell!"
    assert p.belt_slots[heal_bidx] is None
    assert total_consumable_count(p, "potions_of_healing") == heals_before + 1

    # Shift+Left-Click a remaining Healing Potion in Pack -> sells to Jahns & appears in Jahns' Buyback tab!
    app.render_frame()
    pot_e = next(e for e in p.pack_grid.entries if e.item.id == "HealingPotion")
    pot_pt = (
        m_ui.pack_grid_rect.x + pot_e.gx * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
        m_ui.pack_grid_rect.y + pot_e.gy * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
    )
    gold_pre_s = p.gold
    monkeypatch.setattr(pygame.key, "get_mods", lambda: pygame.KMOD_SHIFT)
    app._handle_left_click(pot_pt)
    monkeypatch.setattr(pygame.key, "get_mods", lambda: 0)
    assert p.gold == gold_pre_s + pot_e.item.sell_price
    assert total_consumable_count(p, "potions_of_healing") == heals_before
    assert any(it.id == "HealingPotion" for it, _pr in eng.merchant_buyback_items("jahns"))

    # Buyback from Jahns' Buyback tab restores the exact potion & exact GP!
    app.render_frame()
    j_bb_tab = next(t for t in m_ui.tab_buttons if t.action_id == "chem_tab:Buyback")
    app._handle_left_click(j_bb_tab.rect.center)
    app.render_frame()
    j_bb_slot = next(s for s in m_ui.ware_slots if s[0] == "ware_buyback")
    app._handle_left_click(j_bb_slot[5].center)
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=j_bb_slot[5].center))
    assert p.gold == gold_pre_s
    assert total_consumable_count(p, "potions_of_healing") == heals_before + 1

    # 3. Dragging WeirdSword onto Jahns' counter refuses politely and snaps WeirdSword safely back to pack!
    app.render_frame()
    ws = next(e for e in p.pack_grid.entries if e.item.id == "WeirdSword")
    ws_pos = (
        m_ui.pack_grid_rect.x + ws.gx * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
        m_ui.pack_grid_rect.y + ws.gy * m_ui.pack_cell_px + m_ui.pack_cell_px // 2,
    )
    app._handle_left_click(ws_pos)
    app.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=m_ui.counter_rect.center, rel=(-30, 0), buttons=(1, 0, 0)))
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=m_ui.counter_rect.center))
    assert m_ui.held is None
    assert any(e.item.id == "WeirdSword" for e in p.pack_grid.entries)

    # 4. Escape leaves Chemist cleanly back to Fieldenberg
    app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    app.render_frame()
    assert not m_ui.is_open and eng.mode == GameMode.TOWN


def test_oswin_curio_cart_lockpicks_scrolls_and_mystery_curio() -> None:
    """Oswin's Diablo counter buys Lockpicks, discounted scrolls, and unwraps today's Mystery Curio."""
    app, eng = _make_town_app(seed=303)
    p = eng.player
    assert p is not None

    app._consume_result(eng.town_action("curio_cart"))
    app.render_frame()
    m_ui = app.merchant_ui
    assert m_ui.is_open and m_ui.merchant == "curio_cart"

    # 1. Click Thieves' Lockpick
    lp_slot = next(s for s in m_ui.ware_slots if s[0] == "curio_lockpick")
    app._handle_left_click(lp_slot[5].center)
    assert p.lockpicks == 1

    # 2. Right-click discounted Portal Scroll
    app.render_frame()
    portals_before = total_consumable_count(p, "town_portals")
    tp_slot = next(s for s in m_ui.ware_slots if s[1] == "town_portals")
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=tp_slot[5].center))
    assert total_consumable_count(p, "town_portals") == portals_before + 1

    # 3. Click Mystery Curio -> unwraps cleanly into equip/stow prompt!
    app.render_frame()
    mc_slot = next(s for s in m_ui.ware_slots if s[0] == "curio_mystery")
    app._handle_left_click(mc_slot[5].center)
    assert isinstance(p.curio_offer, dict) and p.curio_offer["purchased"] is True


def test_merchant_shopkeeper_portraits_large_and_non_overlapping() -> None:
    """Lucino, Jahns, and Oswin shopkeeper portraits render at full tavern-like scale with zero overlap."""
    app, eng = _make_town_app(seed=404)
    m_ui = app.merchant_ui
    for open_fn, expected in (
        (eng.open_blacksmith, "blacksmith"),
        (eng.open_chemist, "chemist"),
        (lambda: eng.town_action("curio_cart"), "curio_cart"),
    ):
        app._consume_result(open_fn())
        app.render_frame()
        assert m_ui.is_open and m_ui.merchant == expected
        assert m_ui.portrait_rect.width >= 110
        assert m_ui.portrait_rect.height >= 140
        assert not m_ui.portrait_rect.colliderect(m_ui.counter_rect)
        assert not m_ui.portrait_rect.colliderect(m_ui.pack_grid_rect)
        assert all(m_ui.counter_rect.contains(slot[5]) or m_ui.counter_rect.bottom >= slot[5].bottom for slot in m_ui.ware_slots)
        app._handle_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
        app.render_frame()


def test_fate_paperdoll_shift_trade_and_poe_boon_sfx(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify large FATE-style Merchant Paperdoll, Swap button, Shift+Click quick buy/sell, and Poe boon SFX."""
    import json
    from pathlib import Path
    from sauengard.core.combat import _monster_poison_attack
    from sauengard.core.models import MonsterInstance
    from sauengard.core.dice import DiceRoller

    # 1. All 3 Poe boon SFX tracks are registered and present as valid .ogg files
    rules = json.loads(Path("data/rules.json").read_text(encoding="utf-8"))
    for key in ("poe_amontillado", "poe_masque_pickup", "poe_masque_ward"):
        assert key in rules["audio_tracks"], f"Missing {key} in rules.json"
        p_ogg = Path(rules["audio_tracks"][key])
        assert p_ogg.is_file() and p_ogg.stat().st_size > 2000

    app, eng = _make_town_app(seed=505)
    p = eng.player
    assert p is not None
    p.level = 6
    p.gold = 2000

    # 2. Poe boon pickup SFX (A2 Amontillado & M3 Masque) + combat ward trigger SFX (W2)
    p.poe_offering_ready = True
    eng._prompt_cemetery_epitaph("cemetery_poe_monument")
    res_a = eng.respond("amontillado")
    assert any(getattr(ev, "track_id", "") == "poe_amontillado" for ev in res_a.events)

    p.poe_offering_ready = True
    eng._prompt_cemetery_epitaph("cemetery_poe_monument")
    res_m = eng.respond("masque")
    assert any(getattr(ev, "track_id", "") == "poe_masque_pickup" for ev in res_m.events)
    assert p.has_masque_ward is True

    # Trigger Masque combat ward on venom attack (guaranteed hit via roll=20)
    from types import SimpleNamespace
    venom_foe = SimpleNamespace(
        poison_phrase="",
        intelligence_modifier=20,
        named_ref="Venom Spider",
        dot_multiplier=2,
        dot_turns=3,
    )
    class _Fixed20(DiceRoller):
        def d20(self) -> int:
            return 20
    ward_evs = _monster_poison_attack(venom_foe, p, _Fixed20(seed=1))  # type: ignore[arg-type]
    assert any(getattr(ev, "track_id", "") == "poe_masque_ward" for ev in ward_evs)
    assert p.poisoned is False and p.has_masque_ward is False

    # 3. FATE-style Blacksmith Paperdoll proportions + Swap button + Shift+Click quick buy/sell
    app._consume_result(eng.open_blacksmith())
    app.render_frame()
    m_ui = app.merchant_ui
    assert m_ui.is_open and m_ui.merchant == "blacksmith"
    assert m_ui.wargear_panel_rect.height >= 180
    assert m_ui.equip_slot_rects["weapon"].height >= 100
    assert m_ui.equip_slot_rects["armor"].width >= 60
    assert not m_ui.wargear_panel_rect.colliderect(m_ui.portrait_rect)
    assert not m_ui.wargear_panel_rect.colliderect(m_ui.pack_grid_rect)

    # Shift+Left-Click a ware -> instant Buy without dragging!
    gold_before = p.gold
    bs_slot = next(s for s in m_ui.ware_slots if s[0] == "ware_gear" and s[4])
    ware_id = bs_slot[1]
    monkeypatch.setattr(pygame.key, "get_mods", lambda: pygame.KMOD_SHIFT)
    handled, _acts = m_ui.handle_left_down(bs_slot[5].center, eng)
    assert handled and p.gold < gold_before
    bought = next((e for e in p.pack_grid.entries if e.item.id == ware_id), None)
    assert bought is not None

    # Shift+Left-Click the bought item in Pack -> instant Sell!
    gold_after_buy = p.gold
    px = m_ui.pack_grid_rect.x + bought.gx * m_ui.pack_cell_px + m_ui.pack_cell_px // 2
    py = m_ui.pack_grid_rect.y + bought.gy * m_ui.pack_cell_px + m_ui.pack_cell_px // 2
    handled, _acts = m_ui.handle_left_down((px, py), eng)
    assert handled and p.gold > gold_after_buy

    # Swap button cleanly swaps Set I <-> Set II weapons
    monkeypatch.setattr(pygame.key, "get_mods", lambda: 0)
    from sauengard.core.models import Item
    from sauengard.core.inventory import get_equipped_for_slot
    p.swap_weapon = Item.from_catalog(eng.data, "IronMace")
    app.render_frame()
    old_wpn = get_equipped_for_slot(p, "weapon").id
    swap_btn = next(b for b in m_ui.buttons if b.action_id == "merch_swap_weapon")
    assert swap_btn.enabled
    m_ui.handle_left_down(swap_btn.rect.center, eng)
    assert get_equipped_for_slot(p, "weapon").id == "IronMace" and p.swap_weapon is not None and p.swap_weapon.id == old_wpn

    # 4. Selling directly from Lucino's Iron Stash tab (Shift+Click AND Drag onto Sell Drop Bar)
    m_ui.bs_tab = "IronStash"
    p.stash_grid.entries.clear()
    st_axe = Item.from_catalog(eng.data, "ShortAxe")
    st_swd = Item.from_catalog(eng.data, "ShortSword")
    st_pot = Item.from_catalog(eng.data, "HealingPotion")
    p.stash_grid.place_at(st_axe, 0, 0)
    p.stash_grid.place_at(st_swd, 2, 0)
    p.stash_grid.place_at(st_pot, 4, 0)
    app.render_frame()
    assert m_ui.stash_sell_drop_rect.width >= 150 and not m_ui.stash_sell_drop_rect.colliderect(m_ui.stash_grid_rect)

    # Shift+Left-Click ShortAxe in Iron Stash tab -> withdraws cleanly to Pack (consistent with Town Iron Stash!)
    e_axe = next(e for e in p.stash_grid.entries if e.item.id == "ShortAxe")
    gold_pre = p.gold
    sx_a = m_ui.stash_grid_rect.x + e_axe.gx * m_ui.stash_cell_px + m_ui.stash_cell_px // 2
    sy_a = m_ui.stash_grid_rect.y + e_axe.gy * m_ui.stash_cell_px + m_ui.stash_cell_px // 2
    monkeypatch.setattr(pygame.key, "get_mods", lambda: pygame.KMOD_SHIFT)
    handled, _ = m_ui.handle_left_down((sx_a, sy_a), eng)
    assert handled and p.gold == gold_pre
    assert all(e.item.id != "ShortAxe" for e in p.stash_grid.entries)
    assert any(e.item.id == "ShortAxe" for e in p.pack_grid.entries)

    # Shift+Left-Click ShortAxe in Pack while on Iron Stash tab -> stores back into Iron Stash (zero accidental selling!)
    app.render_frame()
    pe_axe = next(e for e in p.pack_grid.entries if e.item.id == "ShortAxe")
    px_a = m_ui.pack_grid_rect.x + pe_axe.gx * m_ui.pack_cell_px + m_ui.pack_cell_px // 2
    py_a = m_ui.pack_grid_rect.y + pe_axe.gy * m_ui.pack_cell_px + m_ui.pack_cell_px // 2
    m_ui.handle_left_down((px_a, py_a), eng)
    assert p.gold == gold_pre and any(e.item.id == "ShortAxe" for e in p.stash_grid.entries)

    # Drag ShortSword from Iron Stash onto the Sell Drop Bar -> sells & records in Buyback!
    monkeypatch.setattr(pygame.key, "get_mods", lambda: 0)
    e_swd = next(e for e in p.stash_grid.entries if e.item.id == "ShortSword")
    gold_pre_drag = p.gold
    sx_s = m_ui.stash_grid_rect.x + e_swd.gx * m_ui.stash_cell_px + m_ui.stash_cell_px // 2
    sy_s = m_ui.stash_grid_rect.y + e_swd.gy * m_ui.stash_cell_px + m_ui.stash_cell_px // 2
    m_ui.handle_left_down((sx_s, sy_s), eng)
    assert m_ui.held is not None and m_ui.held.source == "stash"
    m_ui.handle_mouse_motion(m_ui.stash_sell_drop_rect.center)
    m_ui.handle_left_up(m_ui.stash_sell_drop_rect.center, eng)
    assert m_ui.held is None and p.gold == gold_pre_drag + st_swd.sell_price
    assert all(e.item.id != "ShortSword" for e in p.stash_grid.entries)
    assert any(it.id == "ShortSword" for it, _pr in eng.merchant_buyback_items("lucino"))



