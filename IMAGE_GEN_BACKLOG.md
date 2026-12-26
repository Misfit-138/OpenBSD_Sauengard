# Sauengard Image Generation Backlog

**Quota Reset Estimate:** ~**Thursday, December 31, 2026 at ~4:20 PM PT** (~7:20 PM ET / Jan 1, 2027 00:20 UTC)  
*(Based on the `~133h20m` weekly cooldown returned on Dec 26, 2026 around 3:00 AM PT.)*

**Style Rules (Non-Negotiable):**
- Grimdark, gritty realism — weathered iron, shadowed stone, blood-stained parchment, chiaroscuro torchlight.
- Zero cutesy / cartoon / anime / Nintendo aesthetics.
- Female characters (heroine, Queen Jannbrielle, Si'Kira, Jenna) stay voluptuous, sultry, and alluring; male warriors stay rugged, chiseled, and badass.

---

## Queued Art Tasks (In Priority Order)

1. **Ornate Medieval Welcome Screen & Town of Fieldenberg Inner Frames**
   - Generate rich, carved gothic stone / tarnished wrought-iron / weathered antique-gold medieval architectural frames (transparent center) to surround both the inner Welcome / Title screen panel (`assets/ui/welcome_frame.png`) and the Town of Fieldenberg hub plaque (`assets/ui/town_frame.png`) — enhancing the procedural wrought-iron filigree frames currently drawn in `modals.py`.

2. **Male Hero `v2` — 3/4 Side-Facing Combat Stance**
   - Rework `male_v2` so he stands in a natural **3/4 side-facing combat stance** (instead of facing straight at the camera) so `flip_x` looks completely natural moving and fighting left/right.
   - Keep face/clothes aligned with the `NPC-Voyager-FC` portrait, and rebuild the modular armor tiers (`padded`, `leather`, `studded`, `scale`, `half_plate`, `full_plate`), weapons, shields, boots, and flowing Elven Cloak to match.

3. **Female Hero `v2` — Bespoke 3D Miniature + Matching Goth Portrait**
   - Rework the female 3D token (`female_v2`) in a natural **3/4 side-facing stance** based on the uploaded grimdark adventurer reference (`female.jpg`) and Goth girl face reference so her 3D miniature and HUD portrait match closely (hair, face, clothing).
   - Keep an ample, noticeable bust across all armor tiers (including armor), starting in Padded Armor and upgrading through Leather, Studded, Scale, Half Plate, and Full Plate.

4. **Tor'Bron Tavern & Companion Portrait Rework**
   - Rework Tor'Bron (human Barbarian — NOT a dwarf) with titanic muscles larger than a Mr. Olympia champion, fierce grimdark expression, and dark moody tavern lighting matching Magnus, Vozzbozz, and Si'Kira.

5. **Monster Roster — Wave 2+ Bespoke Grimdark Sprites**
   - Continue replacing remaining fallback/generic monster tokens from low-level dungeon foes upward (e.g., Giant Rat, Stirge, Dire Bat, Lizardfolk, Harpy, Skeleton Captain, and deeper mid/high-tier beasts and bosses) in the unified grimdark 3D miniature style.
