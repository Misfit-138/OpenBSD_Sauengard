"""Thin terminal wrapper over `GameEngine` for console play and testing.

All game rules live in `sauengard.core`. This module only prints `StepResult`
events/prompts and feeds user commands back into `GameEngine`.
"""

from __future__ import annotations

from pathlib import Path

from sauengard.core.engine import GameEngine
from sauengard.core.events import GameMode, LogEvent, StepResult
from sauengard.core.save_load import list_saves
from sauengard.core.spells import can_cast_spell


def _print_events(result: StepResult) -> None:
    for ev in result.events:
        if isinstance(ev, LogEvent):
            print(f"  {ev.text}")


def _print_hud(engine: GameEngine) -> None:
    """Print the compact ASCII hero status line and explored dungeon map for the terminal fallback UI."""
    p = engine.player
    if p is None:
        return
    status_flags = []
    if p.poisoned:
        status_flags.append(f"POISON({p.poisoned_turns}/{p.dot_turns})")
    if p.necrotic:
        status_flags.append(f"NECRO({p.necrotic_turns}/{p.dot_turns})")
    if p.quantum_strength_effect:
        status_flags.append("Q-STR(2x)")
    elif p.potion_of_strength_effect:
        status_flags.append("P-STR(1.33x)")
    if p.protection_effect:
        status_flags.append(f"PROT+{p.protection_effect_value}")
    st = " | " + ", ".join(status_flags) if status_flags else ""

    print("-" * 72)
    print(
        f"{p.name} | Lv {p.level} (QLv {p.quantum_level}) | HP {p.hit_points}/{p.maximum_hit_points} | "
        f"QU {p.quantum_units}/{p.maximum_quantum_units} | AC {p.armor_class} | {p.gold} GP{st}"
    )
    allies = p.active_allies()
    if allies:
        ally_str = ", ".join(
            f"{a.name} ({'RETREAT' if a.retreating else f'{a.hit_points}/{a.maximum_hit_points}'})"
            for a in allies
        )
        print(f"Allies: {ally_str}")
    print("-" * 72)


def run_cli() -> None:
    """Interactive terminal loop for Sauengard (using the decoupled core engine)."""
    engine = GameEngine()
    print("=== SAUENGARD (CLI Mode) ===")
    saves = list_saves()
    if saves:
        print("Saved games found:")
        for i, s in enumerate(saves, start=1):
            print(f"  [{i}] {s['name']} (Lv {s['level']}, Depth {s['dungeon_level']}, {s['gold']} GP)")
        pick = input("Enter save number to load, or press Enter for a new hero: ").strip()
        if pick.isdigit() and 1 <= int(pick) <= len(saves):
            res = engine.load_saved_game(Path(str(saves[int(pick) - 1]["path"])))
            _print_events(res)

    if engine.player is None:
        name = input("Enter hero name (3+ chars): ").strip() or "Wanderer"
        res = engine.new_game(name)
        _print_events(res)

    while True:
        if engine.mode == GameMode.CUTSCENE and engine.current_cutscene:
            cs = engine.current_cutscene
            print(f"\n=== {cs.title} ===\n{cs.body}\n")
            input("[Press Enter to continue]")
            _print_events(engine.dismiss_cutscene())
            continue

        if engine.mode == GameMode.PROMPT and engine.current_prompt:
            pr = engine.current_prompt
            print(f"\n[{pr.title}]\n{pr.body}")
            for opt in pr.options:
                tag = "" if opt.enabled else " (unavailable)"
                print(f"  ({opt.key.upper()}) {opt.label}{tag}")
            ans = input("> ").strip()
            _print_events(engine.respond(ans))
            continue

        if engine.mode in (GameMode.GAME_OVER, GameMode.VICTORY):
            print(f"\n=== {engine.mode.value.upper()} ===")
            break

        _print_hud(engine)

        if engine.mode == GameMode.TOWN:
            cmd = input("[Town] (E)nter Dungeon (T)avern (B)lacksmith (C)hemist (I)nventory (S)ave (Quit): ").strip().lower()
            if cmd == "quit":
                break
            _print_events(engine.town_action(cmd))
        elif engine.mode == GameMode.EXPLORING:
            if engine.current_location_note:
                print(f"  {engine.current_location_note}")
            cmd = input("[Dungeon] Move (W/A/S/D) (Q)uantum (H/G/V/C/P) (I)nv (Stay) (Quit): ").strip().lower()
            if cmd == "quit":
                break
            wasd_map = {
                "w": "north", "north": "north", "n": "north",
                "s": "south", "south": "south",
                "a": "west", "west": "west",
                "d": "east", "east": "east", "e": "east",
            }
            if cmd in wasd_map:
                _print_events(engine.move(wasd_map[cmd]))
            elif cmd == "stay":
                _print_events(engine.wait_turn())
            elif cmd in ("h", "g", "v", "c", "p"):
                _print_events(engine.use_consumable(cmd))
            elif cmd == "i":
                _print_events(engine.open_equipment_manager())
            elif cmd == "q":
                _cli_cast_menu(engine, in_combat=False)
        elif engine.mode == GameMode.COMBAT and engine.active_monster:
            m = engine.active_monster
            undead = " [UNDEAD]" if m.undead else ""
            print(f"Foe: {m.display_name} (Lv {m.level}, AC {m.armor_class}, {m.number_of_hd}d{m.hit_dice}){undead}")
            cmd = input("[Combat] (F)ight (Q)uantum (E)vade (H/G/V/C) (Quit): ").strip().lower()
            if cmd == "quit":
                break
            if cmd == "f":
                _print_events(engine.combat_attack())
            elif cmd == "e":
                _print_events(engine.combat_evade())
            elif cmd in ("h", "g", "v", "c"):
                _print_events(engine.use_consumable(cmd))
            elif cmd == "q":
                _cli_cast_menu(engine, in_combat=True)


def _cli_cast_menu(engine: GameEngine, *, in_combat: bool) -> None:
    """Prompt the terminal player to pick and cast an available Quantum spell."""
    assert engine.player is not None
    p = engine.player
    castable = []
    for sp in engine.data.spells_data["player_spells"]:
        ok, _ = can_cast_spell(p, sp, in_combat=in_combat)
        if ok:
            castable.append(sp)
    if not castable:
        print("  No Quantum Wyrdness effects available right now.")
        return
    for i, sp in enumerate(castable, start=1):
        print(f"  [{i}] T{sp['tier']} {sp['name']} ({sp['qe_cost']} QU) — {sp['target']}")
    pick = input("Select spell # (or Enter to cancel): ").strip()
    if pick.isdigit() and 1 <= int(pick) <= len(castable):
        _print_events(engine.cast_spell(castable[int(pick) - 1]["id"]))


if __name__ == "__main__":
    run_cli()
