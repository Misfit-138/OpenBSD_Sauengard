# Sauengard — Third-Party Licenses & Commercial Readiness Ledger

> **Maintained for Commercial / Steam Release Readiness**  
> **Game Source Code License:** 3-Clause BSD ([LICENSE.txt](LICENSE.txt), Copyright 2022, 2023, 2025 by Jules Pitsker / J.P.)  
> **Last Audited:** 2026-12-30 (branch `Sauengard-graphical-pygame`)

This file is the single source of truth for **every third-party audio track, sound effect, sprite, font, and software library** in *Sauengard* — combining the original repository's `text/credits*.txt` records with every external asset pulled in during the graphical Pygame overhaul.

---

## 1. Steam Commercial Release Scorecard (Action List Before Paid Launch)

| Priority | Category | Affected Files | License / Issue | Recommended Action Before Paid Steam Launch |
| :--- | :--- | :--- | :--- | :--- |
| **🚨 BLOCKER** | Music (Pre-existing) | `assets/audio/queen_confrontation.ogg` (`sound/queen_confrontation.wav`) | **"Free for Any non-commercial use"** (*"Shadow"* by Artem Grebenshchikov / Argsound) | Purchase a commercial license from the author **or** replace with a CC-BY / CC0 / original boss track. |
| **🚨 BLOCKER** | Music (Pre-existing) | `assets/audio/final_victory.ogg` (`sound/final_victory.wav`) | **Unverified terms** (*"Epic Victory Music"* by MUSIC4VIDEO, YouTube link only) | Obtain written commercial license proof **or** replace with a CC-BY / CC0 / original victory track. |
| **🚨 BLOCKER** | SFX (Overhaul Wave 3) | `assets/sfx/enc_ghoul.ogg`, `assets/sfx/enc_giant.ogg`, `assets/sfx/enc_dragon.ogg`, `assets/sfx/enc_queen.ogg` | **GNU GPL-2.0-or-later** (incorporates audio samples from *The Battle for Wesnoth*) | Strong copyleft (`GPL-2.0+`). **Replace** these 4 encounter intros with pure Python synth + CC0 samples (quick swap) to keep the Steam build free of GPL asset obligations. |
| **⚠️ DECISION** | Sprites (Overhaul) | **Only 2 live files:** `assets/sprites/monsters/dark_warrior.png`, `assets/sprites/monsters/spider.png` | **CC-BY-SA 3.0** (*Flare RPG* by Clint Bellanger & Flare Team) | Commercial use **is allowed** with attribution, **but** ShareAlike (`SA`) applies to those 2 PNGs. Easy to replace these last 2 sprites with bespoke art if you want zero ShareAlike files. |
| **⚠️ DECISION** | SFX (Overhaul Waves 1–2) | 34 SFX files derived from or layered with *Flare RPG* foley (exact list in Section 3B below) | **CC-BY-SA 3.0** (*Flare RPG* by Clint Bellanger & Flare Team) | Commercial use **is allowed** with attribution, **but** ShareAlike (`SA`) applies to those specific `.ogg` files (buyers may redistribute those `.ogg` files under CC-BY-SA 3.0). Keep with attribution in Steam credits/licenses **or** replace with CC0/synth if you want 100% proprietary SFX. |
| **⚠️ VERIFY** | Font (Overhaul) | `assets/fonts/MISFITS_.TTF` | Bundled `public-domain.txt` (**CC0 1.0**), **but** mimics a famous band logo | Copyright waiver does **not** waive trademark rights. Consider replacing with a clean SIL OFL 1.1 gothic display font before a paid Steam release. |
| **ℹ️ DISCLOSURE** | AI-Generated Visuals | Custom sprites, portraits, tiles, town buildings, cemetery, backdrops | Original to *Sauengard* | Allowed on Steam; must be declared in **Steamworks Pre-Generated AI Content Disclosure**. |
| **ℹ️ IP CHECK** | Likeness / Homage | Fieldenberg Cemetery Jim Morrison bust & Crimson Ghost boss styling | Publicity/estate & trademark nuance | Edgar Allan Poe (d. 1849) & Poe Toaster folklore are public domain. Before paid commercial sale, consider subtly de-identifying the Morrison bust (estate enforces commercial likeness) and verifying Crimson Ghost stays closer to the 1946 serial than band trademarks. |

---

## 2. Music & Legacy Audio (`assets/audio/` & `sound/`)

Originals recorded in [text/credits2.txt](text/credits2.txt) and [text/credits3.txt](text/credits3.txt). Runtime playback loads OGG conversions from `assets/audio/` (configured in [data/rules.json](data/rules.json)).

| Game File (`assets/audio/` / `sound/`) | Track Title | Author / Source | License | Steam Commercial Status |
| :--- | :--- | :--- | :--- | :--- |
| `sad_cello.ogg` / `sad_cello_darren_curtis.wav` | *"Soul's Departure"* | Darren Curtis | **CC BY 4.0** | ✅ OK (attribute author + license) |
| `blacksmith.ogg` / `blacksmith_theme_2.wav` | *"Viking Intro loop"* | Alexander Nakarada | **CC BY 4.0** | ✅ OK (attribute author + license) |
| `dungeon.ogg` / `dungeon_theme_2.wav` / `creepy_dungeon_theme_loop.wav` | *"Dragon Quest"*, *"Dragon Song"*, *"Medieval Metal"*, *"Cinematic Celtic Metal"* | Alexander Nakarada | **CC BY 4.0** | ✅ OK (attribute author + license) |
| `chemist.ogg` / `chemist_theme.wav` | *"Might and Magic"* | Alexander Nakarada | **CC BY 4.0** | ✅ OK (attribute author + license) |
| `town.ogg` / `town_(tavern)_loop_by_alexander_nakarada.wav` | *"Tavern Loop 1"* | Alexander Nakarada | **CC BY 4.0** | ✅ OK (attribute author + license) |
| `boss.ogg` / `boss_battle_2.wav` | *"Dragon Castle"* / Epic Orchestral Battle Music | Makai Symphony | **CC BY 4.0** | ✅ OK (attribute author + license) |
| `tavern.ogg` / `silvermansound_the medieval_banquet.wav` | *"The Medieval Banquet"* | Silverman Sound (`bit.ly/Silvermansound_Medieval`) | **CC BY 3.0** | ✅ OK (attribute author + license) |
| `pit.ogg` / *(original pit theme)* | *"Epic 39"* | Jules Pitsker (Project Author) | **CC BY 4.0 / Original** | ✅ OK (owned by project author) |
| `king_boss.ogg` / `mountain_king.wav` | *"Hall of the Mountain King"* | Kevin MacLeod (`incompetech.com`) | **CC BY 4.0** | ✅ OK (attribute author + license) |
| `gong.ogg` / `gong.wav` | Gong | `juskiddink` (Freesound.org) | **CC BY 3.0** | ✅ OK (attribute author + license) |
| `queen_confrontation.ogg` / `queen_confrontation.wav` | *"Shadow"* (Album: *"The Net"*, 2020) | Artem Grebenshchikov (Argsound) — `youtu.be/k-DJUohjcKo` | **Non-Commercial Only** | 🚨 **BLOCKER** — must license commercially or replace |
| `final_victory.ogg` / `final_victory.wav` | *"Epic Victory Music"* | MUSIC4VIDEO — `youtube.com/watch?v=5JeU0pYk0dg` | **Unverified** | 🚨 **BLOCKER** — verify commercial license or replace |
| `sound/pc_powerup.wav` *(legacy CLI)* | PC Boot up sounds | `Eirikr` (Freesound.org) | **CC BY 3.0** | ✅ OK (attribute if shipped) |
| `sound/floppy_insert*.wav` *(legacy CLI)* | Floppy Disk Insert Sound | Joseph Sardin (`BigSoundBank.com`) | **CC0 1.0** | ✅ OK (public domain) |
| `sound/floppy_rw*.wav` *(legacy CLI)* | Floppy Disk Drive R/W Sounds | Dennis Johansson / `MrAuralization` (Freesound.org) | **CC BY 3.0** | ✅ OK (attribute if shipped) |
| `sound/clacky_keyboard_short*.wav` *(legacy CLI)* | Clacky Keyboard | Denis McDonald / `denismcdonald` (Freesound.org) | **CC BY 3.0** | ✅ OK (attribute if shipped) |
| `sound/hd-spinup.wav` *(legacy CLI)* | Hard drive spin up and head alignment | `micropolis` (`freesound.org/s/637063/`) | **CC0 1.0** | ✅ OK (public domain) |
| `sound/hd-powerup.wav` *(legacy CLI)* | External storage enclosure switch on & spin up | `micropolis` (`freesound.org/s/637061/`) | **CC BY 4.0** | ✅ OK (attribute if shipped) |

---

## 3. Graphical Overhaul Sound Effects (`assets/sfx/`)

### 3A. 🚨 GPL-2.0-or-later Derived SFX (*The Battle for Wesnoth*) — Recommended to Replace Before Steam
These **4 files** (committed in `225da3f`) layer samples from *The Battle for Wesnoth* (`github.com/wesnoth/wesnoth`, **GNU GPL-2.0-or-later**):
- `assets/sfx/enc_ghoul.ogg` (uses Wesnoth `zombie-hit`, `lich-hit`, `hiss`)
- `assets/sfx/enc_giant.ogg` (uses Wesnoth `yeti-hit`, `troll-hit`, `ogre-hit` + Flare `quake.ogg`)
- `assets/sfx/enc_dragon.ogg` (uses Wesnoth `drake-hit`, `drake-die`, `flame-big`)
- `assets/sfx/enc_queen.ogg` (original Python gothic pipe organ + Kenney CC0 bell + Wesnoth `magic-dark-big`, `wail-long`)

### 3B. ⚠️ CC-BY-SA 3.0 Derived SFX (*Flare RPG*) — Commercial OK with Attribution & ShareAlike
Derived from Clint Bellanger & the Flare Team's *Flare RPG* (`github.com/flareteam/flare-game`, **CC-BY-SA 3.0**, originally imported in commits `5f7eb75`, `d53dbf2`, `42e926b`, and remastered/layered in `6d7c42c`):
- **Combat & Gear (14 files):** `armor_leather.ogg`, `armor_metal.ogg`, `armor_padded.ogg`, `block_shield_metal.ogg`, `block_shield_wood.ogg`, `block_stone.ogg`, `block_sword.ogg`, `equip_gear.ogg`, `gold_coins.ogg`, `monster_weapon.ogg`, `shield_block.ogg`, `sword_crit.ogg`, `sword_hit.ogg`, `sword_miss.ogg`
- **Magic, Traps & Traversal (17 files):** `chest_trap.ogg`, `monster_fire.ogg`, `monster_ice.ogg`, `monster_lightning.ogg`, `quantum_zap.ogg`, `scroll_read.ogg`, `spell_bind.ogg`, `spell_buff.ogg`, `spell_death.ogg`, `spell_fire.ogg`, `spell_heal.ogg`, `spell_ice.ogg`, `spell_lightning.ogg`, `spell_mind.ogg`, `spell_stone.ogg`, `spell_void.ogg`, `stairs_descend.ogg`
- **Layered with CC0 Real Foley in Wave 2 (3 files):**
  - `potion_drink.ogg` (layered CC0 bottle/swallow foley + Flare `inv_potion.ogg`)
  - `forge_hone.ogg` (layered Kenney CC0 + OpenGameArt CC0 metal scrapes/hammer + Flare `anvil_loop.ogg`)
  - `forge_repair.ogg` (layered Kenney CC0 + OpenGameArt CC0 hammer/forger + Flare `anvil_loop.ogg`)

*(Note: `portal_warp.ogg`, `level_up.ogg`, `victory_stinger.ogg`, `spell_missile.ogg`, `status_necrotic.ogg`, `status_paralyze.ogg`, `status_poison.ogg` were subsequently replaced by 100% original Python synthesis in later commits `97941f6`, `a1281a2`, `44fe416`, `909baf2`.)*

### 3C. ✅ CC0 1.0 Public Domain Real Foley SFX (100% Commercial-Safe)
- **`enc_skeleton.ogg`:** *Virtuosity Drums* (`58-VibraSlap-Virtuosity`, Versilian Studios & Karoryfer Samples, **CC0 1.0**, `github.com/sfzinstruments/virtuosity_drums`) + OpenGameArt bone-rattle (`CC0 1.0`).
- **`enc_cultist.ogg`:** OpenGameArt dark chanting (`oga_chant_preview_mixdown`, **CC0 1.0**) + Kenney RPG Audio blade draw (**CC0 1.0**).
- **`weapon_swap.ogg`:** Kenney RPG Audio / Impact Sounds (`kenney.nl`, **CC0 1.0**).
- **CC0 Supporting Layers** used inside `potion_drink.ogg`, `forge_hone.ogg`, `forge_repair.ogg`: Kenney RPG Audio (`kenney.nl`, **CC0 1.0**) and OpenGameArt CC0 foley (`opengameart.org`, **CC0 1.0**).

### 3D. ✅ 100% Original Python-Synthesized SFX (Owned by Sauengard)
All remaining files in `assets/sfx/` — including `enc_arcane.ogg`, `enc_brute.ogg`, `enc_electric.ogg`, `enc_ghost.ogg`, `enc_gnoll.ogg`, `enc_goblin.ogg`, `enc_kobold.ogg`, `enc_orc.ogg`, `enc_spider.ogg`, `cultist_shriek.ogg`, `monster_acid.ogg`, `monster_bite.ogg`, `monster_claw.ogg`, `monster_hit.ogg`, `monster_shriek.ogg`, `monster_tail.ogg`, `bone_crunch.ogg`, `mace_hit.ogg`, `flail_hit.ogg`, `fist_hit.ogg`, `block_arcane.ogg`, `block_chitin.ogg`, `block_ethereal.ogg`, `block_scales.ogg`, `chest_open.ogg`, `powder_blast.ogg`, `safe_open.ogg`, `safe_force.ogg`, `cube_chime.ogg`, `teleporter_trap.ogg`, `portal_warp.ogg`, `spell_missile.ogg`, `spell_fail.ogg`, `status_necrotic.ogg`, `status_paralyze.ogg`, `status_poison.ogg`, `pit_fall.ogg`, `pit_rappel.ogg`, `camp_*.ogg`, `death_save_*.ogg`, `victory_*.ogg`, `level_up.ogg`, `queen_demise.ogg`, `crimson_*.ogg`, `footstep_*.ogg`, `door_*.ogg`, `ambient_*.ogg`, `bell_toll.ogg`, `elevator_hoist.ogg`, `hound_happy.ogg`, `raven_caw.ogg`, `wall_bump.ogg`, `poe_amontillado.ogg`, `poe_masque_pickup.ogg`, `poe_masque_ward.ogg`, `rat_scurry.ogg`, `bat_flap.ogg` — were procedurally synthesized in Python specifically for *Sauengard*.

---

## 4. Sprites, Portraits, Tiles & Visual Art (`assets/`)

| Asset Group | Files | Source / Author | License | Steam Commercial Status |
| :--- | :--- | :--- | :--- | :--- |
| **Remaining Flare RPG Monsters** | `assets/sprites/monsters/dark_warrior.png`, `assets/sprites/monsters/spider.png` **(2 files only)** | Clint Bellanger & Flare Team (`github.com/flareteam/flare-game`) | **CC-BY-SA 3.0** | ⚠️ Commercial OK with attribution & ShareAlike (or swap these last 2 sprites) |
| **All Other Visual Assets** | All heroes (`male_v2`, `female_v2`), companions, bosses, 40+ other monsters, town buildings, NPCs, cemetery, critters, items, portraits, tiles, backdrops, splash art, portal vortex & dais | Original AI-generated + custom Python-composited art for *Sauengard* (plus original user reference photographs for Jahns's Cottage & Lucino's Forge) | Project Original | ✅ Commercial OK (**must check Steamworks Pre-Generated AI Content Disclosure**) |

*(Note: Legacy Flare hero sprites and the OpenGameArt Orc Warrior pack originally cited in `assets/sprites/CREDITS.txt` were completely pruned/replaced with custom art by commit `cb552b9`.)*

---

## 5. Fonts (`assets/fonts/`)

| File | Font Name | License File Included | License | Steam Commercial Status |
| :--- | :--- | :--- | :--- | :--- |
| `assets/fonts/Gothica-Book.ttf` | Gothica Book | [SIL - Open Font License.txt](assets/fonts/SIL%20-%20Open%20Font%20License.txt) | **SIL OFL 1.1** | ✅ 100% Commercial-Safe (ship OFL text with build) |
| `assets/fonts/LiberationSerif-Regular.ttf` & `LiberationSerif-Bold.ttf` | Liberation Serif (Google / Red Hat, `github.com/liberationfonts`) | [SIL - Open Font License.txt](assets/fonts/SIL%20-%20Open%20Font%20License.txt) | **SIL OFL 1.1** | ✅ 100% Commercial-Safe (bundled Greek/Unicode serif fallback; ship OFL text with build) |
| `assets/fonts/MISFITS_.TTF` | Misfits Display Font | [public-domain.txt](assets/fonts/public-domain.txt) | **CC0 1.0 (Public Domain)** | ⚠️ Copyright-free, **but** band-logo fan font carries potential trademark risk in commercial sales; verify or swap to an OFL gothic font before Steam |

---

## 6. Software Dependencies & Runtime Libraries

Runtime third-party Python packages imported by `sauengard/`:

| Package | Purpose | License | Steam Commercial Requirements |
| :--- | :--- | :--- | :--- |
| **`pygame-ce`** | 2D rendering, windowing, audio mixer, input/gamepad (`SDL2`, `SDL_mixer`, `SDL_ttf`, `SDL_image`) | **LGPL-2.1** (SDL2 libs: **zlib**) | ✅ Commercial-Safe. Include LGPL-2.1 license text and ship `pygame-ce` / SDL as standard dynamically linked libraries (standard PyInstaller `--onedir` or wheel packaging satisfies LGPL-2.1). |
| **`Pillow` (`PIL`)** | Startup image transforms / sprite processing | **MIT-CMU (HPND)** | ✅ Commercial-Safe. Include Pillow copyright/license notice in credits/licenses folder. |
| **Python 3.12 Runtime** | Embedded runtime if bundled for Steam | **PSF License 2.0** | ✅ Commercial-Safe. Include PSF license notice if bundling Python. |

---

## 7. Ready-to-Ship Attribution Block (For In-Game Credits & Steam Build)

```text
Sauengard — Third-Party Credits & Licenses

Music:
- "Soul's Departure" by Darren Curtis (CC BY 4.0)
- "Viking Intro loop", "Dragon Quest", "Dragon Song", "Medieval Metal",
  "Cinematic Celtic Metal", "Might and Magic", "Tavern Loop 1"
  by Alexander Nakarada (CC BY 4.0)
- "Dragon Castle" by Makai Symphony (CC BY 4.0)
- "The Medieval Banquet" by Silverman Sound (CC BY 3.0)
- "Hall of the Mountain King" by Kevin MacLeod (incompetech.com, CC BY 4.0)
- "Epic 39" by Jules Pitsker (CC BY 4.0)

Sound Effects:
- Gong by juskiddink (Freesound.org, CC BY 3.0)
- Select combat/magic/environment foley derived from Flare RPG by
  Clint Bellanger & Flare Contributors (github.com/flareteam/flare-game, CC-BY-SA 3.0)
- Select UI/metal/percussion foley from Kenney (kenney.nl, CC0 1.0),
  Versilian Studios Virtuosity Drums (CC0 1.0), and OpenGameArt.org (CC0 1.0)
  [Remove Wesnoth GPL-2.0+ SFX & Non-Commercial music tracks prior to commercial release]

Sprites:
- Dark Warrior & Spider sprites derived from Flare RPG by
  Clint Bellanger & Flare Contributors (github.com/flareteam/flare-game, CC-BY-SA 3.0)

Fonts & Libraries:
- Gothica-Book and Liberation Serif fonts licensed under SIL Open Font License 1.1
- Built with Python (PSF 2.0), pygame-ce (LGPL-2.1), and Pillow (MIT-CMU)
```

---

## 8. Maintenance Policy

Whenever any new external audio file, sprite, font, or Python dependency is added to — or removed/replaced from — this repository, **update this file in the same commit** so the Steam commercial readiness ledger stays 100% accurate.

---

## 9. Commercial Steam Release Strategy & Complete Pre-Launch Checklist

**Agreed Release Strategy:** Keep the current `Sauengard-graphical-pygame` branch as the original/tribute edition, and cut a dedicated **Commercial Steam Build** branch when ready to ship, executing every item below so the paid build ($1.99) is 100% legally and technically clean.

### 9A. Visual, Character & IP Cleanups (Commercial Build Only)
- [ ] **The Crimson Ghost + Cyclotrode Shard:** Swap in a bespoke grimdark skull sprite, rename the boss, and rename the **Cyclotrode Shard** relic (the *Cyclotrode* and *The Crimson Ghost* originate from the 1946 Republic Pictures serial, under corporate copyright until 2041, and the Fiend skull is trademarked by the Misfits).
- [ ] **Jim Morrison Grave & Bust:** Remove Jim Morrison's bust and Greek epitaph (`ΚΑΤΑ ΤΟΝ ΔΑΙΜΟΝΑ ΕΑΥΤΟΥ`) from Fieldenberg Cemetery (estate enforces commercial likeness/publicity rights). *(Edgar Allan Poe, d. 1849, his 1860 epitaph, Amontillado / Masque of the Red Death references, and Poe Toaster folklore are 100% public domain and safe to keep.)*
- [ ] **Gojira (HIGH PRIORITY):** Rename the `Gojira` monster (plus bounties/bestiary/encounter lines) to an original abyssal titan name — `Gojira` is fiercely trademarked by Toho Co., Ltd. (*Godzilla*) and by the band Gojira.
- [ ] **Metal Band Homage Monsters (Recommended Cleanup):**
  - Rename `Corpsegrinder` / `Berserk Corpsegrinder` (registered stage name/trademark of George Fisher) to e.g. *Bonegrinder* / *Marrow-Hewer*.
  - Optional low-risk cleanup: `Bolt Thrower` (band name, though descriptive crossbow term) and `Necrophagist` (band name, though English dictionary word).
- [ ] **Font Trademark Check:** Replace `assets/fonts/MISFITS_.TTF` with a clean **SIL OFL 1.1** gothic display font so zero band-logo trademark risk exists in the paid build.
- [ ] **Storefront Copy Rule:** Do **not** mention third-party game trademarks (`Diablo`, `Fate`, `Telengard`, `D&D`) on the Steam store page, capsules, or marketing blurbs. *(All current generic fantasy monsters & spells are clear of WotC Product Identity — zero Beholders, Mind Flayers, Umber Hulks, Displacer Beasts, etc.)*

### 9B. Audio & Asset License Cleanups (Commercial Build Only)
- [ ] **Replace or license Non-Commercial / Unverified Music (2 files):**
  - `assets/audio/queen_confrontation.ogg` (*"Shadow"* — non-commercial only)
  - `assets/audio/final_victory.ogg` (*"Epic Victory Music"* — unverified YouTube terms)
- [ ] **Replace GPL-2.0-or-later SFX (4 files, *Battle for Wesnoth*):**
  - `assets/sfx/enc_ghoul.ogg`, `enc_giant.ogg`, `enc_dragon.ogg`, `enc_queen.ogg` → rebuild using 100% original Python synthesis + CC0 samples.
- [ ] **Decide on CC-BY-SA 3.0 (*Flare RPG*) Assets:**
  - **2 Sprites:** `assets/sprites/monsters/dark_warrior.png`, `assets/sprites/monsters/spider.png` (easy to replace with bespoke art).
  - **34 SFX files** (listed in Section 3B): commercial sale is permitted with attribution + ShareAlike notice on those files, **or** replace with CC0/Python synth for 100% proprietary SFX.

### 9C. Technical, Packaging & Steamworks Checklist
- [ ] **Standalone Distribution (PyInstaller `--onedir` / Nuitka):** Package Windows `.exe` (and optional Linux build for Steam Deck) with dynamically linked `pygame-ce` / SDL2 shared libraries to satisfy **LGPL-2.1**.
- [ ] **User Save Directory (`sauengard/core/data_loader.py` & `audio.py`):** In frozen/Steam builds, store saves and `audio_settings.json` in `%APPDATA%\Sauengard\` (Windows) / `~/.local/share/Sauengard/` (Linux) instead of inside the install folder so Windows UAC / Steam updates never block writes and Steam Auto-Cloud works cleanly.
- [ ] **Clean Steam Depot Staging:** Exclude legacy `sound/*.wav` (~80 MB duplicates + legacy CLI files), dev `saves/`, `tests/`, `GEMINI.md`, and `IMAGE_GEN_BACKLOG.md` from the Steam depot; **include** `LICENSE.txt`, `THIRD_PARTY_LICENSES.md`, `SIL - Open Font License.txt`, and the `LGPL-2.1` notice.
- [ ] **Steamworks Admin & Disclosures:**
  - $100 Steam Direct fee + Valve tax/bank onboarding.
  - **Pre-Generated AI Content Disclosure** (mandatory on Steamworks for AI-generated static art; confirm zero runtime/live AI generation).
  - **Mature Content Survey** (honestly disclose dark fantasy violence/gore and stylized character silhouettes).
  - Storefront graphical assets (Steam capsules, 5+ 1920×1080 screenshots, gameplay trailer).
- [x] **Already Steam-Ready:** Fullscreen/windowed toggle (`F11` / `Alt+Enter`), multi-resolution support (`1024×700` to `1920×1080`), mouse + keyboard + gamepad support, volume sliders + instant mute, clean exit to desktop, and offline/DRM-free play.

