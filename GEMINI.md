# GEMINI.md — Sauengard Manifesto & First Principles

## Project Identity & First Principles
- **Game:** Sauengard — a **visually stunning, deeply atmospheric, immersive, and endearing**, grimdark, eerie, haunting graphical spiritual successor to *Telengard* and *Eye of the Beholder* built in Python 3 + `pygame-ce`.
- **Visual Craftsmanship Standard ("Visually Stunning, Atmospheric & Grounded"):**
  - Every frame — dungeon, town, menus, tokens, lighting, dioramas, and animation — must feel handcrafted, painterly, atmospheric, and **physically believable** (never flat, stiff, banded, or programmer-art).
  - **Simple Can Be Visually Stunning:** Favor clean, uncluttered silhouettes, generous negative space, true per-column contour ground-contact shadows, and consistent perspective planes over busy pasted-together cutouts. Never paste 2D inventory/UI icons onto painted scenes where they break physical grounding.
  - **Material Palette:** Use **oil-quenched blackened iron** metalwork and weathered carved stone across UI chrome, frames, and titles — never loud bright gold or gaudy neon.
- **Immersive ("Never Break the Spell"):**
  - Every system should pull the player deeper into Fieldenberg and the Black Mountain rather than reminding them they are clicking a program: continuous blackbody torchlight & Wyrd-Sight glints, the accelerated 24-hour day/night clock, biome-matched dungeon campfires, surface-matched footsteps, distinct weapon audio/VFX (e.g., chain-whirl flails), and framed monster portrait vignettes during combat, robberies, and encounters.
- **Endearing ("Warmth & Human Heart — Never Cutesy"):**
  - Darkness hits hardest when the player has something warm, witty, and human worth surviving for: Shannon breathing quietly in Fieldenberg, Jenna's hearth, Lucino's practical smithy counsel, Oswin's road-weary curio cart, Bramwell keeping count at the gate, your companions' campfire chemistry (Vozzbozz & his raven Lazarus, Magnus ribbing Tor'Bron, Si'Kira's dry edge), and affectionate classic homages (Level 1 Telengard-brown stone, the 1946 pulp-noir Crimson Ghost, the Multicolored Cube, the skeleton-hand cursor).
  - **Guardrail:** *Endearing* means lived-in, heartfelt, nostalgic, and characterful — **never** cutesy, goofy, or JRPG-styled.
- **Tone, Lore & Canonical Fidelity:**
  - Preserve 100% of existing lore (`text/*.txt`), **Wyrdness** terminology (never rename to generic "magic" or "mana", and lean into *Wyrdness* over gratuitous new "Quantum" coinages while preserving existing iconic Quantum Wyrdness mechanics), heavy-metal monster roster, and oppressive dungeon atmosphere.
  - **Verify Canon Before Painting or Writing Allies:** Always check `player_module.py`, `sauengard/core/models.py`, and `data/lore_events.json` before depicting companions:
    - **Si'Kira** (*Child of the Waning Moon*): curved **Elven greatsword** (`ElvishGreatSword`) — *never* a bow.
    - **Magnus**: **bareheaded** braided-beard dwarf in Half-Plate with **Quantum Battle-Axe** & **Kite Shield** — *never* a warhammer or horned helm.
    - **Tor'Bron**: **Quantum Greatsword** (`QuantumSword`) — *never* an axe.
    - **Vozzbozz**: elder robed caster wielding **Quantum Wyrdness spells**, crystal-tipped staff, and his raven **Lazarus**.
  - **No Religious Preaching:** Avoid sanctimonious or divine/spirit-blessing tropes (natural human speech like *"I pray someone comes back through"* is fine).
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
- **Cohesive Risk/Reward DNA & Dual-Input Playability:**
  - **Hard-Earned Tension:** Town-Only permanent saving in Fieldenberg + one-shot auto-deleting dungeon Suspend (`*.suspend.json`), perilous two-watch OSR Dungeon Camp (4h = 50% / 8h = 100%, unwatched solo penalty vs. companion watch perks), `2×1` Camp Kits, scarce `165 GP` Scrolls of Wyrd Reprieve, small-batch merchant restocking, gear durability, and tactical weapon-vs-body-archetype matchups (`Slashing`, `Crushing`, `Cleaving`).
  - **100% Unified Mouse + Keyboard/Gamepad Control:** Every screen, shop, inventory grid, modal, and combat flow must be seamlessly playable with nearly 100% mouse *and* 100% keyboard/Steam Deck gamepad via unified focus navigation.

## Git & Workflow
- Active development branch: `Sauengard-graphical-pygame`.
- **Never modify `master`.** Keep commits clean and phase-scoped.
- **Code Style:** Simplify relentlessly, aim for the cleanest readable Python possible, and write clear, thoughtful comments explaining game rules and *why* logic works the way it does.

## Architecture Constraints (Non-Negotiable)
1. **Preserve Core Mechanics 100% (With All Latent Bugs Squashed):**
   - Keep all intentional combat math (DEX-based to-hit, crit thresholds, level-5 extra attack, strength potion `1.33x` vs Quantum Strength `2x`, D&D 5e death saves), status tick order (`regenerate -> potion_of_strength -> quantum_strength -> protection_effect -> poison -> necrosis`), 6-tier Quantum Wyrdness spells (all 29 spells + 4 Vozzbozz spells), loot/chest/ring-fusion logic, 4 NPC allies (`Si'Kira`, `Tor'Bron`, `Magnus`, `Vozzbozz`), Blacksmith/Chemist/Tavern/Curio Cart flows, and story progression intact.
   - All 6 audited latent bugs remain permanently fixed:
     1. Victory save uses the same clean JSON save path as normal saves.
     2. Boss generators always instantiate fresh monster copies (no shared-instance mutation).
     3. `monster_likes_you` checks `(armor.ac + armor.armor_bonus) < 18` consistently (no infinite loop).
     4. `npc_melee` critical hits use the ally's own stats, not the player's.
     5. Ally display and loops iterate over `player.active_allies()` (never nested under `sikira_ally`), and Vozzbozz's Si'Kira greeting is guarded by `sikira_ally`.
     6. All prompt inputs are case-insensitive.
2. **Strict Core / I/O Separation (`sauengard/core/`):**
   - **Zero** calls to `print()`, `input()`, `time.sleep()`, `os.system()`, `subprocess`, `termios`, `msvcrt`, `winsound`, or `pygame` inside `sauengard/core/`.
   - All game state transitions run through `GameEngine.step(action) -> StepResult(events, snapshot, pending_prompt)`.
   - Every interactive choice (altars, thrones, fountains, chests, gear substitution, augmentation, shops, camping, death saves, character creation) is a non-blocking `PendingPrompt` state.
   - Use injectable RNG (`sauengard/core/dice.py`) so combat, spells, OSR rolls, camping, and loot are deterministically testable.
3. **Extensibility First (Data-Driven Design):**
   - All game content lives in clean, human-editable JSON under `data/`:
     - `data/rules.json`, `data/monsters.json`, `data/items.json`, `data/spells.json`, `data/biomes.json`, `data/lore_events.json`, `data/towns/fieldenberg.json`
     - `data/dungeons/level_01.json` (handcrafted nostalgic 20x20 Telengard-brown Catacombs tutorial) and `data/dungeons/level_20.json` (handcrafted Long Hallway finale). Dropping `data/dungeons/level_XX.json` overrides any procedural floor automatically.
   - Procedural floors span **Depths 2–19** (*Catacombs*, *Abandoned Dwarf Tunnels*, *Deep Realms*, *Outer Granite Sanctums*), **Depths 21–25** (*The Deaf One's Sanctum*), **Depths 26+** (*The Shattered Depths* endless descent + Crimson Ghost arc), and separate Pit sub-areas, scaling cleanly up to `62x62` with guaranteed connectivity.
   - Navigable multi-screen **Fieldenberg Town** with an accelerated 24-hour world clock that advances across dungeon turns and camps.
   - Lore files remain plain `.txt` under `text/`.
4. **Gameplay Loop & Navigation:**
   - **Perspective & Movement:** Claustrophobic **3/4 Top-Down 2.5D** dungeon view, **strictly 4-way cardinal (N/S/E/W, NO diagonals)**. Seamlessly supports **WASD / Arrow keys**, **Left-Click 4-way A\* pathfinding**, and **Gamepad** with smooth tile interpolation, camera tracking, and continuous shadowcast torchlight + Wyrd-Sight threat fringe.
   - **OSR Encounter System:** Two-layer OSR dungeon encounters:
     1. Keyed room stocking (`1d6` B/X table on generation — monster lairs with visible ominous tokens, interactives, traps, or eerie empty rooms; cleared rooms stay cleared).
     2. Periodic OSR wandering monster checks (`1d6`/`1d8` every N steps + noise triggers on reckless actions, with `cloak.stealth` awareness rolls).
   - **Combat:** Strictly 100% turn-based. Triggering an encounter cancels any active A\* path, locks exploration movement, and runs exclusively through the core combat engine with HUD, framed enemy portrait card, and scrollable Chronicle log.
5. **Manifest-Driven Painterly Asset Pipeline & Voice-Ready Audio:**
   - `sauengard/gfx/assets.py` resolves all tiles, props, `256x256` articulated hero sprites, painted monsters, seated camp sprites, biome backdrops, item icons, portraits, and cutscenes via `assets/manifest.json` with clean procedural fallback if an asset is absent.
   - `sauengard/gfx/audio.py` uses `pygame.mixer` with **three dedicated channels**: `music` (looping BGM), `sfx` (combat/UI/dungeon), and `voice` (voice acting keyed by `lore_event` / line ID, silently skipped if absent).
   - **Global Instant Mute:** Pressing `M` (or clicking the mute icon) works immediately from *any* screen or state (title, cutscene, town, dungeon, combat, prompts) and instantly silences/restores audio.
6. **Cross-Platform Portability (Windows, Linux Wayland/X11, OpenBSD):**
   - Standard Python 3 + `pygame-ce` + `pathlib.Path` only.
   - Clean cross-platform JSON saves (no pickle).
   - No OS-specific shell commands, terminal ioctls, or hardcoded path separators.
   - Audio degrades silently if Git LFS `.wav` files are missing or no audio device is present.

## Verification Standards
- **Pre-Flight Check:** Re-read this `GEMINI.md` manifesto before starting any new feature, art pass, or narrative edit.
- **Automated Regression Suite:** Run the full `pytest` suite (`SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m pytest -q`) including `tests/test_no_io_in_core.py` (zero I/O or `pygame` in `sauengard/core/`), deterministic combat/spell/economy/camping/save tests, and headless `pygame-ce` GUI/focus tests.
- **Zoomed Visual QA:** For any UI, lighting, sprite, or diorama change, render headless screenshots and **inspect zoomed crops pixel-by-pixel** (checking alignment, floor grounding, contrast, and typography) before committing.
