# GEMINI.md — Sauengard Graphical Upgrade Rules

## Project Identity & First Principles
- **Game:** Sauengard — a **visually stunning, deeply atmospheric**, grimdark, eerie, haunting graphical spiritual successor to *Telengard* and *Eye of the Beholder* built in Python 3 + `pygame-ce`.
- **Visual Craftsmanship Standard ("Visually Stunning & Atmospheric"):** Every frame — dungeon, town, menus, tokens, lighting, and animation — should feel handcrafted, painterly, deeply atmospheric, and physically believable (never flat, stiff, banded, or programmer-art).
- **Tone & Lore:** Preserve 100% of existing lore (`text/*.txt`), **Wyrdness** terminology (never rename to generic "magic" or "mana", and lean into *Wyrdness* over gratuitous new "Quantum" coinages while preserving existing iconic Quantum Wyrdness mechanics), heavy-metal monster roster, and oppressive dungeon atmosphere. Never introduce cutesy or JRPG aesthetics.
- **Distinctive Voice, Instant Clarity ("Grounded Iron, Strange Wyrdness"):**
  1. **Readability never bends to flavor:** Core combat math and glanceable HUD readouts (`HP`, `AC`, `Lv`, `QU`, `GP`, `Elven`, `Melee`, `Evade`, `Heal`, `Str`, `Anti`, `Elix`, `Reprieve`) remain scannable in under half a second.
  2. **Ban borrowed Diablo / RPG dev boilerplate in player-facing UI:** Always prefer tactile, self-explanatory Sauengard nomenclature over generic clones:
     - `Wargear` *(not "Paper-Doll")*
     - `Iron Coffer` *(not "Iron Stash")*
     - `Bandolier` *(not "Quick Belt")*
     - `Oath & Writs` / `WRITS` *(not "Quests & Bounties" / "QUESTS")*
     - `Codex of Wyrdness` *(not "Grimoire")*
     - `Scroll of Wyrd Reprieve` *(not "Scroll of Town Portal")*
     - `Potion of Healing`, `Potion of Strength`, `Venom-Purge Vial`, `Clarifying Elixir` *(Jahns' alchemical brews)*
     - `Sell All Scrap` *(not "Liquidate Pack")* and `Roll Name` *(not "Random")*
  3. **Earned strangeness:** Keep everyday steel (`Short Sword`, `Scale Mail`, `Full Plate`) grounded so rare Wyrdness relics, bosses, and deep-sanctum discoveries feel genuinely uncanny.
  4. **Never break save compatibility:** Nomenclature updates apply strictly to display labels and copy—preserve all internal JSON item IDs and save keys.

## Git & Workflow
- Active development branch: `Sauengard-graphical-pygame`.
- **Never modify `master`.** Keep commits clean and phase-scoped.
- **Code Style:** Simplify relentlessly, aim for the cleanest readable Python possible, and write clear, thoughtful comments explaining game rules and *why* logic works the way it does.

## Architecture Constraints (Non-Negotiable)
1. **Preserve Core Mechanics 100% (With All Latent Bugs Squashed):**
   - Keep all intentional combat math (DEX-based to-hit, crit thresholds, level-5 extra attack, strength potion `1.33x` vs Quantum Strength `2x`, D&D 5e death saves), status tick order (`regenerate -> potion_of_strength -> quantum_strength -> protection_effect -> poison -> necrosis`), 6-tier Quantum Wyrdness spells (all 29 spells + 4 Vozzbozz spells), loot/chest/ring-fusion logic, 4 NPC allies (`Si'Kira`, `Tor'Bron`, `Magnus`, `Vozzbozz`), Blacksmith/Chemist/Tavern flows, and story progression intact.
   - All 6 audited latent bugs are fixed:
     1. Victory save uses the same clean JSON save path as normal saves.
     2. Boss generators always instantiate fresh monster copies (no shared-instance mutation).
     3. `monster_likes_you` checks `(armor.ac + armor.armor_bonus) < 18` consistently (no infinite loop).
     4. `npc_melee` critical hits use the ally's own stats, not the player's.
     5. Ally display and loops iterate over `player.active_allies()` (never nested under `sikira_ally`), and Vozzbozz's Si'Kira greeting is guarded by `sikira_ally`.
     6. All prompt inputs are case-insensitive.
2. **Strict Core / I/O Separation (`sauengard/core/`):**
   - **Zero** calls to `print()`, `input()`, `time.sleep()`, `os.system()`, `subprocess`, `termios`, `msvcrt`, `winsound`, or `pygame` inside `sauengard/core/`.
   - All game state transitions run through `GameEngine.step(action) -> StepResult(events, snapshot, pending_prompt)`.
   - Every interactive choice (altars, thrones, fountains, chests, gear substitution, augmentation, shops, death saves, character creation) is a non-blocking `PendingPrompt` state.
   - Use injectable RNG (`sauengard/core/dice.py`) so combat, spells, OSR rolls, and loot are deterministically testable.
3. **Extensibility First (Data-Driven Design):**
   - All game content lives in clean, human-editable JSON under `data/`:
     - `data/rules.json`, `data/monsters.json`, `data/items.json`, `data/spells.json`, `data/biomes.json`, `data/lore_events.json`
     - `data/dungeons/level_01.json` (handcrafted nostalgic 20x20 Catacombs tutorial) and `data/dungeons/level_20.json` (handcrafted Long Hallway finale). Dropping `data/dungeons/level_XX.json` overrides any procedural floor automatically.
   - Levels 2–19 use deterministic, seeded procedural generation (`world_seed + floor`) across the 4 biomes (Catacombs, Dwarf Tunnels, Deep Realms, Granite Sanctums) + separate Pit sub-areas, scaling from 32x32 up to 44x44 with guaranteed connectivity.
   - Lore files remain plain `.txt` under `text/`.
4. **Gameplay Loop & Navigation:**
   - **Perspective & Movement:** Claustrophobic **3/4 Top-Down 2.5D** dungeon view, **strictly 4-way cardinal (N/S/E/W, NO diagonals)**. Seamlessly supports both **WASD / Arrow keys** and **Left-Click 4-way A\* pathfinding** with smooth tile interpolation, camera tracking, and shadowcast torchlight fog-of-war.
   - **OSR Encounter System:** Two-layer OSR dungeon encounters:
     1. Keyed room stocking (`1d6` B/X table on generation — monster lairs with visible ominous tokens, interactives, traps, or eerie empty rooms; cleared rooms stay cleared).
     2. Periodic OSR wandering monster checks (`1d6`/`1d8` every N steps + noise triggers on reckless actions, with `cloak.stealth` awareness rolls).
   - **Combat:** Strictly 100% turn-based. Triggering an encounter cancels any active A\* path, locks exploration movement, and runs exclusively through the core combat engine with HUD + scrollable combat log.
5. **Placeholder-First Asset Loader & Voice-Ready Audio:**
   - `sauengard/gfx/assets.py` resolves all tiles, props, tokens, portraits, and cutscenes via `assets/manifest.json` with automatic fallback to procedural grimdark 2.5D art.
   - `sauengard/gfx/audio.py` uses `pygame.mixer` with **three dedicated channels**: `music` (looping BGM), `sfx` (combat/UI/dungeon), and `voice` (future voice acting keyed by `lore_event` / line ID, silently skipped if absent).
   - **Global Instant Mute:** Pressing `M` (or clicking the mute icon) works immediately from *any* screen or state (title, cutscene, town, dungeon, combat, prompts) and instantly silences/restores audio.
6. **Cross-Platform Portability (Windows, Linux Wayland/X11, OpenBSD):**
   - Standard Python 3 + `pygame-ce` + `pathlib.Path` only.
   - Clean cross-platform JSON saves (no pickle).
   - No OS-specific shell commands, terminal ioctls, or hardcoded path separators.
   - Audio degrades silently if Git LFS `.wav` files are missing or no audio device is present.

## Verification Standards
- Run the test suite after every change to `sauengard/core/`:
  - `tests/test_no_io_in_core.py` (AST check enforcing zero I/O in `sauengard/core/`).
  - Deterministic unit/smoke tests for combat math, all 6 Quantum Wyrdness tiers, status ticks, OSR encounters, procedural dungeon solvability, loot/chests/shops, and JSON save/load.
- Run headless `pygame-ce` smoke tests (`SDL_VIDEODRIVER=dummy`) for Phases 2 and 3.
