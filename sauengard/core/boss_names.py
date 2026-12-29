"""Grimdark boss name & epithet generators for Sauengard.

Preserves 100% of the creator's original authored names and epithets from
`player_module.py` (L3029-L3225) across all 5 boss classes — Legendary, Elite,
Undead Prophet, Stairway Exit Guardian, and Throne King — and expands them
exponentially with matching dark-fantasy syllable combinators and epithets so
repeated boss names virtually never occur across an entire campaign or endless delve.

Zero I/O and zero pygame imports (pure core logic).
"""

from __future__ import annotations

from sauengard.core.dice import DiceRoller

# ---------------------------------------------------------------------------
# 100% Preserved Original Authored Name & Epithet Lists (player_module.py)
# ---------------------------------------------------------------------------

ORIGINAL_LEGENDARY_NAMES: tuple[str, ...] = (
    "Sarlen", "Sinedor", "Birlendor", "Lichtor", "Renburr",
    "Belorg", "Sirlak", "Gruldirren", "Falldorren", "Tilenbor", "Durjinn",
    "Morgenoth", "Tergoam", "Terdannor", "Lorenqor", "Worgoth",
    "Hahrbinnor", "Korrendor", "Karbrath", "Qintar", "Wobard",
    "Sorrikon", "Dellbrion", "Selanius", "Qorron", "Sorrendir",
    "Mawleon", "Sador", "Qardormirr", "Bendorn", "Vallqedon",
    "Merlkandon",
)

ORIGINAL_ELITE_NAMES: tuple[str, ...] = (
    "Sarlongrath", "Sundor", "Birrenol", "Sontor", "Marburr",
    "Belok", "Sorlak", "Grildorren", "Falaur", "Tildor", "Durj",
    "Morgenor", "Talgram", "Teldanoth", "Linmat", "Worcon",
    "Hahrmon", "Kardon", "Corbrath", "Willentor", "Weggard",
    "Norrikon", "Fellbrion", "Sajanus", "Qorrat", "Sorenmir",
    "Kraw", "Kullador", "Qardrommir", "Wiltendorn", "Valwark",
    "Morluk",
)

ORIGINAL_EXIT_NAMES: tuple[str, ...] = (
    "Gwarlek", "Srentor", "Borrnol", "Sentollor", "Morluk",
    "Twinbelor", "Sornog", "Grenyor", "Fallraur", "Timboth", "Surj",
    "Morozzor", "Tharbor", "Tenbrok", "Lorrius", "Filwor",
    "Hahrmon", "Kardon", "Corbrin", "Billentor", "Weggard",
    "Norrus", "Fellbrion", "Sajanus", "Qorag", "Sorenmor",
    "Kraw", "Kullador", "Qendor", "Willenbor", "Valwar",
    "Moonror",
)

ORIGINAL_PROPHET_NAMES: tuple[str, ...] = (
    "Tacium", "Amarrik", "Arynd", "Beldonnor", "Forrg",
    "Sambressorr", "Jornav", "Tyrnenn", "Fenlor", "Yagoddish", "Borell",
    "Ehrnador", "Thaymorro", "Gorrel", "Aureor", "Linus", "Mattheus",
    "Hahrus", "Astorem", "Chardast", "Brendorin", "Meradorn",
    "Gorrikor", "Nannukis", "Torrolom", "Ornelius", "Geffenmor",
    "Jorrbrialus", "Koffengen", "Jyrus", "Jybrius", "Tyrrendor",
    "Forendilus",
)

ORIGINAL_PROPHET_EPITHETS: tuple[str, ...] = (
    "of the Evil Wisdom", "the Lesser", "the Elder", "the Fierce",
    "of the Eleven Elders", "of the Twelve", "of the Fell Elders",
    "the Mad", "the Blasphemous", "the Fallen", "the Insane",
    "the Mad Magistrate", "the Grand King-Priest", "of the Seven Minds",
    "the Bloodsoaked", "the Accursed", "the Abandoned", "the Absolutionist",
    "the Avenger", "of the Seven Horns", "the Blackhearted", "the Blind",
    "the Bloodthirsty", "the Cruel", "the Damned", "the Foul",
    "the Foulest", "the Feared", "the Fear-Inspiring",
)

ORIGINAL_KING_NAMES: tuple[str, ...] = (
    "Tartyrtum", "Amarrok", "Aaryn", "Baldrick", "Farrendal",
    "Dinenlell", "Jorn", "Tyrne", "Fen", "Jagod", "Bevel",
    "Elrik", "Thayadore", "Grummthel", "Aureus", "Sylgor",
    "Hahr", "Astor", "Cordast", "Breckenborn", "Megarrd",
    "Gorrik", "Nannuk", "Borrodred", "Metalbeard", "Geffen",
    "Jortindale", "Koffgen", "Tyrus", "Tybrius", "Tyr",
    "Hammersthorn",
)

ORIGINAL_KING_EPITHETS: tuple[str, ...] = (
    "the Wise", "the Lesser", "the Elder", "the Fierce", "of the Eleven",
    "of the Twelve", "of the Elders", "the Brave", "the Insane", "the Great",
    "the Grand Magistrate", "the Grand King-Priest", "of the Seven Riddles",
    "the Strong", "the Able", "the Bloodsoaked", "the Accursed",
    "the Abandoned", "the Absolutist", "the Avenger", "the Battle-weary",
    "the Blackhearted", "the Blind", "the Bloodthirsty", "the Conqueror",
    "the Cruel", "the Crusader", "the Damned",
)

# ---------------------------------------------------------------------------
# Exponential Expansion Pools (Same Old-School Grimdark Phonology!)
# ---------------------------------------------------------------------------

# 48 prefixes x 20 optional medials x 40 suffixes = 38,400+ martial/warden first names
_MARTIAL_PREFIXES: tuple[str, ...] = (
    "Sar", "Sin", "Birl", "Lich", "Ren", "Bel", "Sirl", "Grul",
    "Fall", "Til", "Dur", "Morg", "Terg", "Lor", "Worg", "Hahr",
    "Korr", "Kar", "Qint", "Sorr", "Dell", "Qorr", "Mawl", "Qard",
    "Vall", "Merl", "Gwar", "Sren", "Borr", "Thar", "Tenb", "Fell",
    "Kull", "Valw", "Dren", "Krag", "Vorr", "Skar", "Mald", "Drak",
    "Bael", "Vex", "Rath", "Norr", "Grim", "Sarn", "Vorn", "Durn",
)

_MARTIAL_MEDIALS: tuple[str, ...] = (
    "", "", "", "",  # Favor crisp 2-syllable names alongside 3-syllable ones
    "en", "or", "ir", "al", "un", "ar", "ol", "el",
    "ra", "da", "ri", "mo", "ka", "br", "dr", "gr",
)

_MARTIAL_SUFFIXES: tuple[str, ...] = (
    "dor", "goth", "rath", "brion", "mirr", "kon", "dorn", "luk",
    "tor", "bor", "vorn", "grath", "morr", "lak", "qor", "ius",
    "orim", "drak", "fang", "thorn", "born", "helm", "scar", "bane",
    "maw", "rek", "zul", "gorn", "vash", "burr", "nosh", "dir",
    "rok", "gar", "thak", "morn", "kesh", "vol", "nard", "bain",
)

# 36 arcane/regal prefixes x 16 medials x 32 suffixes = 18,432+ prophet/monarch names
_REGAL_PREFIXES: tuple[str, ...] = (
    "Tac", "Amar", "Ar", "Beld", "Sam", "Jorn", "Tyr", "Fen",
    "Bor", "Ehrn", "Thay", "Gorr", "Aur", "Hahr", "Ast", "Chard",
    "Brend", "Mer", "Nann", "Torr", "Orn", "Geff", "Jorr", "Koff",
    "Tart", "Bald", "Farr", "Din", "Elr", "Grumm", "Syl", "Cord",
    "Breck", "Meg", "Mal", "Vael",
)

_REGAL_MEDIALS: tuple[str, ...] = (
    "", "", "", "",
    "en", "ar", "or", "il", "ad", "er", "ul", "om",
    "ri", "an", "al", "ev",
)

_REGAL_SUFFIXES: tuple[str, ...] = (
    "ium", "rik", "onnor", "av", "nenn", "lor", "ell", "ador",
    "orro", "eor", "us", "orem", "ast", "orin", "adorn", "ikor",
    "ukis", "olom", "elius", "enmor", "ialus", "engen", "yrius", "endor",
    "ilus", "ick", "endal", "ell", "adore", "thel", "gor", "dred",
)

# Expanded Exit Guardian epithets (paired with ~38,400 first names -> >2,000,000 combinations!)
EXIT_EPITHETS: tuple[str, ...] = (
    "the Stair-Warden",
    "the Threshold-Keeper",
    "the Gate-Breaker",
    "the Descent-Bane",
    "the Iron Sentinel",
    "the Pit-Warden",
    "the Oath-Bound",
    "the Bone-Toll Keeper",
    "the Torch-Quencher",
    "the Dread Gatekeeper",
    "the Silent Sentinel",
    "the Blood-Toll Warden",
    "the Abyssal Usher",
    "the Stone-Watcher",
    "the Grim Interdictor",
    "the Ash-Warden",
    "the Chain-Bearer",
    "the Vault-Stalker",
    "the Hollow Sentinel",
    "the Black-Step Warden",
    "the Last Hurdle",
    "the Relentless",
    "the Grave-Warden",
    "the Lantern-Snuffer",
    "the Unyielding",
    "the Depth-Keeper",
    "the Crypt-Warden",
    "the Shadow-Sentinel",
    "the Fang of the Stair",
    "the Hammer of the Gate",
    "of the Sealed Descent",
    "of the Sunken Arch",
    "of the Black Steps",
    "of the Weeping Vault",
    "of the Broken Torch",
    "of the Iron Archway",
    "of the Deep Watch",
    "of the Bone Threshold",
    "of the Dark Landing",
    "of the Cold Stairs",
    "of the Charnel Gate",
    "of the Red Toll",
    "of the Hollow Arch",
    "of the Pale Lantern",
    "of the Under-Gate",
    "of the Cinder Steps",
    "of the Silent Arch",
    "of the Stone Barricade",
    "of the Dread Descent",
    "of the First Seal",
    "of the Final Step",
    "of the Whispering Stair",
)

EXPANDED_PROPHET_EPITHETS: tuple[str, ...] = ORIGINAL_PROPHET_EPITHETS + (
    "of the Ashen Scripture",
    "of the Sunken Choir",
    "of the Hollow Bell",
    "of the Black Liturgy",
    "of the Weeping Censer",
    "of the Bone Synod",
    "of the Pale Covenant",
    "of the Ninth Omen",
    "of the Shattered Seal",
    "of the Whispering Crypt",
    "the Grave-Scribe",
    "the Ash-Preacher",
    "the Worm-Tongued",
    "the Unburied",
    "the Riven Oracle",
    "the Marrow-Seer",
    "the False Shepherd",
    "the Dirge-Singer",
    "the Cinder-Cantor",
    "the Silent Hierophant",
    "the Oath-Breaker",
    "the Shroud-Weaver",
    "the Tomb-herald",
    "the Pestilent",
    "the Withered",
    "the Grim Witness",
    "the Bleak Confessor",
    "the Hollow Pontiff",
    "the Crypt-Oracle",
    "the Undying Voice",
)

EXPANDED_KING_EPITHETS: tuple[str, ...] = ORIGINAL_KING_EPITHETS + (
    "the Iron-Crowned",
    "the Ash-Sovereign",
    "the Hollow Monarch",
    "the Bone-Regent",
    "the Unbroken",
    "the Usurper",
    "the Ruin-Lord",
    "the Pale Tyrant",
    "the Red Sovereign",
    "the Crypt-Lord",
    "the Barrow-King",
    "the Sundered",
    "the Undying",
    "the Dread Regent",
    "the Fell Sovereign",
    "the Grave-Emperor",
    "the Relentless",
    "the Cold-Hearted",
    "the Scarred",
    "the War-Battered",
    "of the Sunken Throne",
    "of the Shattered Crown",
    "of the Obsidian Dais",
    "of the Cinder Court",
    "of the Nine Barrows",
    "of the Iron Sepulture",
    "of the Weeping Spire",
    "of the Black Banner",
    "of the Frozen Hall",
    "of the Bleak Dynasty",
)

EXPANDED_ELITE_TITLES: tuple[str, ...] = (
    "the Elite",
    "the Dread",
    "the Scarred",
    "the Ironbound",
    "the Blood-Sworn",
    "the Grim",
    "the Ruthless",
    "the Black-Clawed",
    "the Relentless",
    "the Cinder-Marked",
    "the Bone-Cleaver",
    "the Pit-Forged",
)

EXPANDED_LEGENDARY_TITLES: tuple[str, ...] = (
    "the Legendary",
    "the Mythic",
    "the Undying",
    "the Cataclysmic",
    "the Abyss-Born",
    "the World-Scarred",
    "the Ruin-Wrought",
    "the Dread-Crowned",
    "the Ancient",
    "the Wyrd-Touched",
    "the Unbroken",
    "the Eternal",
)


def _synthesize_first_name(style: str, rng: DiceRoller) -> str:
    """Synthesize a crisp, pronounceable grimdark boss first name matching Sauengard's original phonology."""
    if style == "regal":
        pre = rng.choice(_REGAL_PREFIXES)
        mid = rng.choice(_REGAL_MEDIALS)
        suf = rng.choice(_REGAL_SUFFIXES)
    else:
        pre = rng.choice(_MARTIAL_PREFIXES)
        mid = rng.choice(_MARTIAL_MEDIALS)
        suf = rng.choice(_MARTIAL_SUFFIXES)

    # Smooth double-consonant seams cleanly without losing the harsh dark-fantasy edge
    raw = pre + mid + suf
    if len(raw) > 13 and mid:
        raw = pre + suf
    return raw[0].upper() + raw[1:].lower()


def _pick_first_name(kind: str, rng: DiceRoller) -> str:
    """Pick a first name: 35% chance from the creator's beloved originals, 65% from exponential synthesis."""
    orig_map = {
        "legendary": ORIGINAL_LEGENDARY_NAMES,
        "elite": ORIGINAL_ELITE_NAMES,
        "exit": ORIGINAL_EXIT_NAMES,
        "prophet": ORIGINAL_PROPHET_NAMES,
        "king": ORIGINAL_KING_NAMES,
    }
    originals = orig_map.get(kind, ORIGINAL_EXIT_NAMES)
    if rng.chance(0.35):
        return rng.choice(originals)
    style = "regal" if kind in ("prophet", "king") else "martial"
    return _synthesize_first_name(style, rng)


def pick_unique_boss_name(
    kind: str,
    species_name: str,
    used_names: list[str] | set[str],
    rng: DiceRoller,
) -> str:
    """Generate a unique grimdark boss proper name for `kind` and record it in `used_names` if mutable.

    Supported `kind` values: `"exit"`, `"elite"`, `"legendary"`, `"prophet"`, `"king"`.
    """
    used_set = set(used_names)

    for _attempt in range(48):
        first = _pick_first_name(kind, rng)
        if kind == "prophet":
            ep = rng.choice(EXPANDED_PROPHET_EPITHETS)
            candidate = f"{first} {ep}"
        elif kind == "king":
            ep = rng.choice(EXPANDED_KING_EPITHETS)
            candidate = f"{first} {ep}"
        elif kind == "exit":
            ep = rng.choice(EXIT_EPITHETS)
            candidate = f"{first} {ep}"
        elif kind == "elite":
            title = "the Elite" if rng.chance(0.55) else rng.choice(EXPANDED_ELITE_TITLES)
            candidate = f"{first} {title} {species_name}"
        elif kind == "legendary":
            title = "the Legendary" if rng.chance(0.55) else rng.choice(EXPANDED_LEGENDARY_TITLES)
            candidate = f"{first} {title} {species_name}"
        else:
            candidate = f"{first} the Dread {species_name}"

        if candidate not in used_set:
            if isinstance(used_names, list):
                used_names.append(candidate)
            elif isinstance(used_names, set):
                used_names.add(candidate)
            return candidate

    # Ultra-rare collision fallback with roman/compound epithet
    first = _synthesize_first_name("martial", rng)
    ep = rng.choice(EXIT_EPITHETS)
    fallback = f"{first} {ep} ({len(used_set) + 1})"
    if isinstance(used_names, list):
        used_names.append(fallback)
    elif isinstance(used_names, set):
        used_names.add(fallback)
    return fallback
