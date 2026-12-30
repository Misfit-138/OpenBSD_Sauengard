"""Cohesive grimdark gothic UI theme: beveled iron frames, typography, bars, and buttons.

Typography strategy (Windows, Linux, OpenBSD):
- Automatically loads optional drop-in TTF fonts if placed at:
    assets/fonts/display.ttf   (headings & titles)
    assets/fonts/body.ttf      (HUD, Chronicle log, buttons)
- Otherwise picks clean, legible cross-platform system fonts at generous sizes
  (14-17px with airy line spacing — never cramped 13px Arial).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

import pygame

from sauengard.core.data_loader import get_project_root

# Cohesive grimdark oil-quenched blackened wrought iron, smoked obsidian, bone parchment, and blood palette.
# Bright coin-gold (`COIN_GOLD`) is reserved strictly for literal gold coins, treasure, and mythic drops.
BG_ABYSS = (9, 8, 12)
PANEL_DARK = (18, 16, 22)
PANEL_RAISED = (26, 23, 31)
PANEL_INNER = (14, 13, 18)
BORDER_SHADOW = (8, 7, 10)
BORDER_IRON = (68, 63, 60)
BORDER_HIGHLIGHT = (114, 103, 92)
BORDER_GOLD = (134, 116, 94)
BRASS_RIVET = (106, 92, 76)

TEXT_BONE = (232, 224, 208)
TEXT_SOFT = (196, 188, 174)
TEXT_MUTED = (142, 134, 124)
TEXT_GOLD = (206, 184, 146)
COIN_GOLD = (216, 180, 98)

# Left Hero Sheet high-contrast 3-tier parchment-pewter ladder:
# Tier 1: moderately bright warm parchment-pewter labels (GOLD, STR, SHD, etc.)
HUD_LABEL = (196, 186, 168)
# Tier 2: crisp light parchment subtitles & neutral gear stat tags
HUD_SUBTITLE = (224, 216, 202)
# Tier 2+: luminous ivory values & equipped gear names (one clear shade brighter than HUD_LABEL)
HUD_VALUE = (242, 236, 224)
HUD_VALUE_BRIGHT = (252, 248, 238)
# Tier 3: gleaming minted gold for GP, positive stat modifiers, and upgraded gear bonuses
HUD_GOLD_BRIGHT = (248, 214, 122)
HUD_COIN_BRIGHT = (252, 218, 108)

BLOOD_DARK = (46, 14, 18)
BLOOD_RED = (168, 32, 42)
BLOOD_BRIGHT = (228, 68, 74)
OVERAGE_GLOW = (196, 150, 88)

QUANTUM_DARK = (24, 15, 42)
QUANTUM_VIOLET = (124, 68, 204)
QUANTUM_BRIGHT = (186, 144, 255)

EMERALD_OK = (88, 204, 124)
POISON_GREEN = (108, 205, 82)
NECRO_PURPLE = (176, 92, 218)

BTN_BG = (30, 27, 34)
BTN_HOVER = (48, 42, 52)
BTN_DISABLED = (20, 18, 24)
KEYCAP_BG = (16, 14, 20)

LOG_COLORS: dict[str, tuple[int, int, int]] = {
    "info": (208, 202, 190),
    "combat": (214, 188, 148),
    "initiative": (132, 234, 158),
    "damage": (242, 96, 96),
    "heal": (118, 228, 148),
    "quantum": (186, 154, 255),
    "status": (152, 218, 108),
    "loot": COIN_GOLD,
    "lore": (216, 198, 170),
    "warning": (236, 138, 84),
    "encounter": (255, 62, 68),
    "system": (144, 196, 228),
}


@dataclass
class UIButton:
    """Clickable gothic iron button with clean hotkey badge."""

    rect: pygame.Rect
    action_id: str
    label: str
    enabled: bool = True
    hotkey: str = ""
    accent: tuple[int, int, int] = BORDER_IRON


def _first_existing(paths: tuple[Path, ...]) -> Path | None:
    for p in paths:
        if p.is_file():
            return p
    return None


_FONT_OBJ_CACHE: dict[tuple[str, int, bool], pygame.font.Font] = {}


def _cached_ttf_font(path: Path, size: int, *, bold: bool = False) -> pygame.font.Font:
    """Load and reuse a TTF font handle by `(path, size, bold)` so SDL_ttf never leaks file descriptors."""
    key = (str(path), int(size), bool(bold))
    cached = _FONT_OBJ_CACHE.get(key)
    if cached is not None:
        try:
            cached.get_height()
            return cached
        except pygame.error:
            _FONT_OBJ_CACHE.clear()
    f = pygame.font.Font(str(path), int(size))
    if bold:
        f.set_bold(True)
    _FONT_OBJ_CACHE[key] = f
    return f


def _load_font(
    custom_paths: tuple[Path, ...],
    family_list: str,
    size: int,
    *,
    bold: bool = False,
) -> pygame.font.Font:
    """Load the first available bundled TTF font, falling back cleanly to system serif/monospace fonts."""
    chosen = _first_existing(custom_paths)
    if chosen is not None:
        try:
            return _cached_ttf_font(chosen, size, bold=bold)
        except pygame.error:
            pass
    return pygame.font.SysFont(family_list, size, bold=bold)


class SafeDisplayFont:
    """Wrapper around decorative display fonts (e.g. MISFITS_.TTF) preventing missing-glyph boxes.

    Any character missing from the primary display font (such as `/`, `(`, `)`, `+`, `&`)
    seamlessly falls back to the companion Gothica font on the same baseline, while `—` and `•`
    normalize cleanly to `-`. Full `.render()` and `.size()` compatibility with `pygame.font.Font`.
    """

    def __init__(self, primary: pygame.font.Font, fallback: pygame.font.Font) -> None:
        self._primary = primary
        self._fallback = fallback
        self._supported_cache: dict[str, bool] = {" ": True}
        # Capture the primary font's `.notdef` (tofu box) glyph bytes once for exact detection
        self._tofu_bytes = pygame.image.tobytes(primary.render("\u2603", True, (255, 255, 255)), "RGBA")

    def _is_supported(self, ch: str) -> bool:
        hit = self._supported_cache.get(ch)
        if hit is not None:
            return hit
        raw = pygame.image.tobytes(self._primary.render(ch, True, (255, 255, 255)), "RGBA")
        ok = (raw != self._tofu_bytes)
        self._supported_cache[ch] = ok
        return ok

    @staticmethod
    def _normalize(text: str) -> str:
        return text.replace("—", "-").replace("•", "-").replace("→", "->")

    def _word_space_px(self) -> int:
        """Return a legible proportional word-space width so wide gothic letters (T, Y, V) never crash into the next word."""
        return max(8, int(round(self._primary.get_height() * 0.36)))

    def _split_runs(self, text: str) -> list[tuple[str, str]]:
        """Partition `text` into contiguous `(substring, kind)` runs where kind is `'primary'`, `'fallback'`, or `'space'`."""
        norm = self._normalize(text)
        if not norm:
            return []
        runs: list[tuple[str, str]] = []
        def _kind(ch: str) -> str:
            if ch == " ":
                return "space"
            return "primary" if self._is_supported(ch) else "fallback"

        cur = norm[0]
        cur_k = _kind(norm[0])
        for ch in norm[1:]:
            k = _kind(ch)
            if k == cur_k:
                cur += ch
            else:
                runs.append((cur, cur_k))
                cur = ch
                cur_k = k
        runs.append((cur, cur_k))
        return runs

    def size(self, text: str) -> tuple[int, int]:
        """Measure combined pixel `(width, height)` across primary, fallback, and proportional space runs."""
        runs = self._split_runs(text)
        if not runs:
            return (0, self._primary.get_height())
        if len(runs) == 1 and runs[0][1] == "primary":
            return self._primary.size(runs[0][0])
        sp_w = self._word_space_px()
        total_w = 0
        max_h = self._primary.get_height()
        for seg, kind in runs:
            if kind == "space":
                total_w += sp_w * len(seg)
            else:
                f = self._primary if kind == "primary" else self._fallback
                sw, sh = f.size(seg)
                total_w += sw
                max_h = max(max_h, sh)
        return (total_w, max_h)

    def get_height(self) -> int:
        return self._primary.get_height()

    def get_linesize(self) -> int:
        return self._primary.get_linesize()

    def render(
        self,
        text: str,
        antialias: bool,
        color: tuple[int, int, int],
    ) -> pygame.Surface:
        """Render `text` seamlessly across primary medieval font, proportional spaces, and Unicode fallback font."""
        runs = self._split_runs(text)
        if not runs:
            return pygame.Surface((1, self._primary.get_height()), pygame.SRCALPHA)
        if len(runs) == 1 and runs[0][1] == "primary":
            return self._primary.render(runs[0][0], antialias, color)

        sp_w = self._word_space_px()
        pieces: list[tuple[pygame.Surface | None, int]] = []
        total_w = 0
        max_h = self._primary.get_height()
        for seg, kind in runs:
            if kind == "space":
                w = sp_w * len(seg)
                pieces.append((None, w))
                total_w += w
            else:
                f = self._primary if kind == "primary" else self._fallback
                s = f.render(seg, antialias, color)
                pieces.append((s, s.get_width()))
                total_w += s.get_width()
                max_h = max(max_h, s.get_height())

        out = pygame.Surface((max(1, total_w), max_h), pygame.SRCALPHA)
        cx = 0
        for s, w in pieces:
            if s is not None:
                out.blit(s, (cx, (max_h - s.get_height()) // 2))
            cx += w
        return out


_UNICODE_SERIF_CANDIDATES: tuple[str, ...] = (
    "palatinolinotype",
    "georgia",
    "timesnewroman",
    "dejavuserif",
    "liberationserif",
    "freeserif",
    "segoeui",
    "dejavusans",
    "serif",
)
_VERIFIED_UNICODE_SERIF_FAMILY: str | None = None


_GREEK_VERIFY_CHARS: str = "ΚΑΤΟΝΔΙΜΕΥΩ"


def _load_unicode_serif_font(size: int, *, bold: bool = False) -> pygame.font.Font:
    """Load bundled SIL OFL Liberation Serif (guaranteed Greek & Unicode on Windows/Linux/macOS), with verified SysFont fallback."""
    fonts_dir = get_project_root() / "assets" / "fonts"
    bundled = (
        (fonts_dir / "LiberationSerif-Bold.ttf", fonts_dir / "LiberationSerif-Regular.ttf")
        if bold
        else (fonts_dir / "LiberationSerif-Regular.ttf", fonts_dir / "LiberationSerif-Bold.ttf")
    )
    for path in bundled:
        if path.is_file():
            try:
                need_synth_bold = bool(bold and "Bold" not in path.name)
                return _cached_ttf_font(path, size, bold=need_synth_bold)
            except pygame.error:
                pass

    global _VERIFIED_UNICODE_SERIF_FAMILY
    if _VERIFIED_UNICODE_SERIF_FAMILY is not None:
        return pygame.font.SysFont(_VERIFIED_UNICODE_SERIF_FAMILY, size, bold=bold)
    for fam in _UNICODE_SERIF_CANDIDATES:
        try:
            if fam != "serif" and not pygame.font.match_font(fam, bold=bold):
                continue
            cand = pygame.font.SysFont(fam, size, bold=bold)
            tofu = pygame.image.tobytes(cand.render("\u2603", True, (255, 255, 255)), "RGBA")
            glyphs = [pygame.image.tobytes(cand.render(ch, True, (255, 255, 255)), "RGBA") for ch in _GREEK_VERIFY_CHARS]
            if all(g != tofu for g in glyphs) and len(set(glyphs)) >= len(_GREEK_VERIFY_CHARS) - 1:
                _VERIFIED_UNICODE_SERIF_FAMILY = fam
                return cand
        except Exception:
            continue
    return pygame.font.SysFont(",".join(_UNICODE_SERIF_CANDIDATES), size, bold=bold)


class UnicodeFallbackFont:
    """Zero-overhead wrapper around bundled TTF fonts (e.g. Gothica-Book) with Greek/Unicode serif fallback.

    ASCII text takes a direct fast-path into `primary` with zero per-character scanning.
    Non-ASCII strings (such as Greek epitaphs like ``ΚΑΤΑ ΤΟΝ ΔΑΙΜΟΝΑ ΕΑΥΤΟΥ``) check a cached
    glyph-support table and seamlessly render missing glyphs in a verified classical serif font
    aligned to the primary font's baseline.
    """

    def __init__(self, primary: pygame.font.Font, fallback: pygame.font.Font) -> None:
        self._primary = primary
        self._fallback = fallback
        self._supported_cache: dict[str, bool] = {" ": True}
        self._tofu_bytes = pygame.image.tobytes(primary.render("\u2603", True, (255, 255, 255)), "RGBA")

    def _is_supported(self, ch: str) -> bool:
        hit = self._supported_cache.get(ch)
        if hit is not None:
            return hit
        raw = pygame.image.tobytes(self._primary.render(ch, True, (255, 255, 255)), "RGBA")
        ok = (raw != self._tofu_bytes)
        self._supported_cache[ch] = ok
        return ok

    def _split_runs(self, text: str) -> list[tuple[str, bool]]:
        """Return `(substring, use_primary)` runs; keeps spaces attached to the active run for clean kerning."""
        if not text:
            return []
        if text.isascii():
            return [(text, True)]
        runs: list[tuple[str, bool]] = []
        # Find initial run mode from the first non-space character
        first_primary = True
        for ch in text:
            if ch != " ":
                first_primary = self._is_supported(ch)
                break
        cur = ""
        cur_p = first_primary
        for ch in text:
            if ch == " ":
                cur += ch
                continue
            p = self._is_supported(ch)
            if p == cur_p:
                cur += ch
            else:
                if cur:
                    runs.append((cur, cur_p))
                cur = ch
                cur_p = p
        if cur:
            runs.append((cur, cur_p))
        return runs

    def size(self, text: str) -> tuple[int, int]:
        if not text or text.isascii():
            return self._primary.size(text)
        runs = self._split_runs(text)
        if len(runs) == 1 and runs[0][1]:
            return self._primary.size(text)
        total_w = 0
        max_h = self._primary.get_height()
        for seg, use_p in runs:
            f = self._primary if use_p else self._fallback
            sw, sh = f.size(seg)
            total_w += sw
            max_h = max(max_h, sh)
        return (total_w, max_h)

    def get_height(self) -> int:
        return self._primary.get_height()

    def get_linesize(self) -> int:
        return self._primary.get_linesize()

    def get_ascent(self) -> int:
        return self._primary.get_ascent()

    def get_descent(self) -> int:
        return self._primary.get_descent()

    def set_bold(self, value: bool) -> None:
        self._primary.set_bold(value)
        self._fallback.set_bold(value)

    def set_italic(self, value: bool) -> None:
        self._primary.set_italic(value)
        self._fallback.set_italic(value)

    def render(
        self,
        text: str,
        antialias: bool,
        color: tuple[int, int, int],
    ) -> pygame.Surface:
        if not text:
            return pygame.Surface((1, self._primary.get_height()), pygame.SRCALPHA)
        if text.isascii():
            return self._primary.render(text, antialias, color)
        runs = self._split_runs(text)
        if len(runs) == 1:
            f = self._primary if runs[0][1] else self._fallback
            return f.render(text, antialias, color)

        p_asc = self._primary.get_ascent()
        f_asc = self._fallback.get_ascent()
        max_asc = max(p_asc, f_asc)
        pieces: list[tuple[pygame.Surface, int, int]] = []
        total_w = 0
        max_h = self._primary.get_height()
        for seg, use_p in runs:
            f = self._primary if use_p else self._fallback
            s = f.render(seg, antialias, color)
            dy = max_asc - (p_asc if use_p else f_asc)
            pieces.append((s, s.get_width(), dy))
            total_w += s.get_width()
            max_h = max(max_h, dy + s.get_height())

        out = pygame.Surface((max(1, total_w), max_h), pygame.SRCALPHA)
        cx = 0
        for s, w, dy in pieces:
            out.blit(s, (cx, dy))
            cx += w
        return out


class FontSet:
    """Grimdark typography set: MISFITS_.TTF for big titles/headings, Gothica-Book.ttf for UI & lore."""

    def __init__(self) -> None:
        fonts_dir = get_project_root() / "assets" / "fonts"
        disp_paths = (fonts_dir / "MISFITS_.TTF", fonts_dir / "display.ttf")
        body_paths = (fonts_dir / "Gothica-Book.ttf", fonts_dir / "body.ttf")

        serif_stack = "palatinolinotype,bookantiqua,georgia,liberationserif,dejavuserif,serif"
        sans_stack = "segoeui,trebuchetms,liberationsans,dejavusans,sans-serif"

        def _body_with_unicode(stack: str, size: int, *, bold: bool = False) -> UnicodeFallbackFont:
            primary = _load_font(body_paths, stack, size, bold=bold)
            uni_fb = _load_unicode_serif_font(max(11, size - 1), bold=bold)
            return UnicodeFallbackFont(primary, uni_fb)

        # Big display headings: MISFITS_.TTF paired with Gothica + classical Greek serif fallback
        raw_title = _load_font(disp_paths, serif_stack, 40, bold=False)
        fb_title = _body_with_unicode(serif_stack, 32, bold=True)
        self.title = SafeDisplayFont(raw_title, fb_title)

        raw_heading = _load_font(disp_paths, serif_stack, 24, bold=False)
        fb_heading = _body_with_unicode(serif_stack, 20, bold=True)
        self.heading = SafeDisplayFont(raw_heading, fb_heading)

        # Smaller lore, body, Chronicle, stat cards, and buttons: Gothica-Book.ttf + Greek/Unicode fallback
        self.lore = _body_with_unicode(serif_stack, 20, bold=False)
        self.chronicle = _body_with_unicode(sans_stack, 19, bold=False)
        self.body = _body_with_unicode(sans_stack, 17, bold=False)
        self.body_bold = _body_with_unicode(sans_stack, 17, bold=True)
        self.small = _body_with_unicode(sans_stack, 15, bold=False)
        self.small_bold = _body_with_unicode(sans_stack, 15, bold=True)
        self.micro = _body_with_unicode(sans_stack, 13, bold=True)
        self.mono = _body_with_unicode(sans_stack, 14, bold=False)



def draw_text_shadow(
    surface: pygame.Surface,
    font: pygame.font.Font,
    text: str,
    color: tuple[int, int, int],
    pos: tuple[int, int],
) -> pygame.Surface:
    """Render crisp anti-aliased text with a subtle 1px drop shadow."""
    shadow = font.render(text, True, (6, 5, 8))
    surf = font.render(text, True, color)
    surface.blit(shadow, (pos[0] + 1, pos[1] + 1))
    surface.blit(surf, pos)
    return surf


_SEMANTIC_GREEN_WORDS: frozenset[str] = frozenset({
    "INCREASES!", "INCREASED!", "INCREASES", "INCREASED",
    "RESTORED!", "HEALED!", "CURED!", "PURIFIED!", "BLESSED!",
    "DISARMED!", "VANQUISHED!", "REVIVED!", "BOLSTERED!",
    "CRITICAL", "HIT!",
})
_SEMANTIC_RED_WORDS: frozenset[str] = frozenset({
    "DECREASES!", "DECREASED!", "DECREASES", "DECREASED",
    "POISONED!", "CURSED!", "PARALYZED!", "NECROTIC!", "NECROSIS!",
    "TRAPPED!", "AMBUSHED!", "DRAINED!", "SHATTERED!",
    "UNRAVELS!", "UNRAVELS", "CRUMBLES!", "CRUMBLES", "COLLAPSES!",
    "ENCOUNTER:",
})
_RICH_GREEN = (102, 236, 134)
_RICH_RED = (248, 76, 84)
_RICH_PEWTER = (142, 148, 162)

# Tabletop dice-roll parenthetical detector (e.g. "(18 vs AC 14, d20:12)", "(Stealth d20:15+2 DEX+2 Stealth = 19 vs DC 13)")
_TABLETOP_MATH_CUES = (
    "d20",
    "d100",
    "1d",
    "vs AC",
    "vs DC",
    " vs ",
    "Stealth",
    "Ambush",
    "Opening Strike",
    "natural ",
    "poisoned",
    " DEX",
    "DEX+",
    "DEX-",
    " WIS",
    " Acu",
    " Evil",
    "Risk",
    "DC ",
    "AC ",
)


def _is_tabletop_math_inner(inner: str) -> bool:
    """Return True when parenthetical text holds tabletop dice/roll math for Weathered Pewter tinting."""
    return any(cue in inner for cue in _TABLETOP_MATH_CUES)


def draw_rich_line(
    surface: pygame.Surface,
    font: pygame.font.Font,
    text: str,
    default_color: tuple[int, int, int],
    pos: tuple[int, int],
) -> None:
    """Render a line of text with semantic green/red highlights and Weathered Pewter tabletop math.

    Preserves pure plain-text strings in the core engine while giving Chronicle & Outcome
    modals immediate visual clarity:
    - Key positive/negative words (`INCREASES!`, `POISONED!`, etc.) pop in emerald/crimson.
    - Parenthetical dice-roll math — including parentheticals wrapped across Chronicle lines
      (`(d20:14+3 DEX ...` / `... vs DC 16)`) — renders inline in Weathered Pewter `(142, 148, 162)`.
    """
    import re

    # Match (a) complete parenthetical `(...)`, (b) wrapped closing tail `^[^()]*\)`, or (c) wrapped opening head `\([^()]*$`
    segments = re.split(r"(\([^()]+\)|^[^()]*\)|\([^()]*$)", text)
    if not segments:
        return

    def _is_pewter_seg(seg: str) -> bool:
        if seg.startswith("(") and seg.endswith(")"):
            return _is_tabletop_math_inner(seg[1:-1])
        if seg.startswith("(") and ")" not in seg:
            return _is_tabletop_math_inner(seg[1:])
        if seg.endswith(")") and "(" not in seg:
            return _is_tabletop_math_inner(seg[:-1])
        return False

    # Fast path when neither tabletop math parentheticals nor uppercase semantic words appear
    has_rich = False
    for seg in segments:
        if not seg:
            continue
        if _is_pewter_seg(seg):
            has_rich = True
            break
        for tok in re.findall(r"\S+", seg):
            if tok in _SEMANTIC_GREEN_WORDS or tok in _SEMANTIC_RED_WORDS:
                has_rich = True
                break
        if has_rich:
            break
    if not has_rich:
        surface.blit(font.render(text, True, default_color), pos)
        return

    cx, cy = pos
    for seg in segments:
        if not seg:
            continue
        if _is_pewter_seg(seg):
            rendered = font.render(seg, True, _RICH_PEWTER)
            surface.blit(rendered, (cx, cy))
            cx += rendered.get_width()
            continue
        for tok in re.findall(r"\S+|\s+", seg):
            if tok in _SEMANTIC_GREEN_WORDS:
                col = _RICH_GREEN
            elif tok in _SEMANTIC_RED_WORDS:
                col = _RICH_RED
            else:
                col = default_color
            rendered = font.render(tok, True, col)
            surface.blit(rendered, (cx, cy))
            cx += rendered.get_width()


_STONE_PANEL_CACHE: dict[tuple[int, int, tuple[int, int, int]], pygame.Surface] = {}


def _get_shaded_stone_fill(width: int, height: int, bg: tuple[int, int, int]) -> pygame.Surface:
    """Build and cache a smooth smoked-obsidian stone fill with subtle top candle sheen and recessed base."""
    key = (max(4, int(width)), max(4, int(height)), bg)
    cached = _STONE_PANEL_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_STONE_PANEL_CACHE) > 64:
        _STONE_PANEL_CACHE.clear()

    w, h = key[0], key[1]
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    br, bg_c, bb = bg
    inv_h = 1.0 / max(1, h - 1)
    for row in range(h):
        t = row * inv_h
        # Gentle warm candle sheen near top bezel tapering into deep smoked iron-obsidian at base
        top_warm = max(0.0, 1.0 - t / 0.22) ** 1.4
        bot_shade = max(0.0, (t - 0.65) / 0.35) ** 1.4
        rr = max(0, min(255, int(round(br + 14.0 * top_warm - 5.0 * bot_shade))))
        rg = max(0, min(255, int(round(bg_c + 10.0 * top_warm - 5.0 * bot_shade))))
        rb = max(0, min(255, int(round(bb + 6.0 * top_warm - 4.0 * bot_shade))))
        pygame.draw.line(surf, (rr, rg, rb, 255), (0, row), (w - 1, row))

    # Subtle recessed edge vignette along left/right/bottom so sidebars feel carved in 3D stone
    vig = min(10, w // 12, h // 12)
    for i in range(vig):
        va = int(round(28 * ((1.0 - i / max(1, vig)) ** 1.5)))
        if va > 1:
            pygame.draw.rect(surf, (4, 3, 6, va), pygame.Rect(i, i, w - 2 * i, h - 2 * i), 1)

    _STONE_PANEL_CACHE[key] = surf
    return surf


def draw_stone_panel(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    bg: tuple[int, int, int] = PANEL_DARK,
    border: tuple[int, int, int] = BORDER_IRON,
    ornate: bool = False,
) -> None:
    """Draw a beveled dark-iron gothic stone panel with forged corner brackets and aged-brass rivets."""
    if rect.width <= 0 or rect.height <= 0:
        return
    # Smooth shaded smoked-obsidian interior (keeps HUD numbers and chronicle text razor-sharp)
    fill_surf = _get_shaded_stone_fill(rect.width, rect.height, bg)
    surface.blit(fill_surf, rect.topleft)
    # Subtle warm top bevel reflection along upper iron lip
    if rect.height > 10 and rect.width > 8:
        pygame.draw.line(
            surface,
            (min(255, bg[0] + 24), min(255, bg[1] + 19), min(255, bg[2] + 15)),
            (rect.x + 3, rect.y + 2),
            (rect.right - 4, rect.y + 2),
            1,
        )

    # Outer border + recessed double bevel
    pygame.draw.rect(surface, border, rect, 2 if ornate else 1, border_radius=4)
    inner = rect.inflate(-6, -6)
    if inner.width > 8 and inner.height > 8:
        pygame.draw.rect(surface, (52, 43, 38) if ornate else (36, 32, 42), inner, 1, border_radius=2)

    if ornate and rect.width > 48 and rect.height > 48:
        # Forged medieval L-shaped iron & tarnished-gold corner clasps with rivets
        arm = min(18, rect.width // 8, rect.height // 8)
        for cx, cy, sx, sy in (
            (rect.left + 2, rect.top + 2, 1, 1),
            (rect.right - 3, rect.top + 2, -1, 1),
            (rect.left + 2, rect.bottom - 3, 1, -1),
            (rect.right - 3, rect.bottom - 3, -1, -1),
        ):
            pygame.draw.line(surface, BORDER_GOLD, (cx, cy), (cx + sx * arm, cy), 2)
            pygame.draw.line(surface, BORDER_GOLD, (cx, cy), (cx, cy + sy * arm), 2)
            rx, ry = cx + sx * 5, cy + sy * 5
            pygame.draw.circle(surface, BORDER_SHADOW, (rx + 1, ry + 1), 3)
            pygame.draw.circle(surface, BRASS_RIVET, (rx, ry), 2)


def draw_divider(surface: pygame.Surface, x: int, y: int, width: int, color: tuple[int, int, int] = BORDER_GOLD) -> None:
    """Draw a tapered grimdark gothic filigree divider with flanking pips and a central lozenge crest."""
    if width < 24:
        pygame.draw.line(surface, color, (x, y), (x + width, y), 1)
        return
    mid = x + width // 2
    half = width // 2
    taper = max(12, min(48, half // 3))
    dim_col = (max(12, color[0] // 2), max(10, color[1] // 2), max(12, color[2] // 2))
    bright_col = (min(255, color[0] + 34), min(255, color[1] + 28), min(255, color[2] + 20))

    # Subtle dark carved groove beneath the brass filigree
    pygame.draw.line(surface, (8, 7, 11), (x + 4, y + 1), (x + width - 4, y + 1), 1)
    # Tapered outer wings
    pygame.draw.line(surface, dim_col, (x, y), (x + taper, y), 1)
    pygame.draw.line(surface, dim_col, (x + width - taper, y), (x + width, y), 1)
    # Core forged brass bar
    pygame.draw.line(surface, color, (x + taper, y), (mid - 14, y), 1)
    pygame.draw.line(surface, color, (mid + 14, y), (x + width - taper, y), 1)
    # Delicate parallel inner hairlines near the crest
    inner_span = min(72, max(16, half - taper - 18))
    if inner_span > 18:
        pygame.draw.line(surface, dim_col, (mid - 14 - inner_span, y - 2), (mid - 18, y - 2), 1)
        pygame.draw.line(surface, dim_col, (mid + 18, y - 2), (mid + 14 + inner_span, y - 2), 1)
    # Flanking brass diamond pips
    for px in (mid - 14, mid + 14):
        pip = [(px, y - 2), (px + 2, y), (px, y + 2), (px - 2, y)]
        pygame.draw.polygon(surface, bright_col, pip)
    # Central engraved obsidian & gold lozenge crest
    outer = [(mid, y - 5), (mid + 7, y), (mid, y + 5), (mid - 7, y)]
    inner = [(mid, y - 3), (mid + 4, y), (mid, y + 3), (mid - 4, y)]
    pygame.draw.polygon(surface, (20, 14, 22), outer)
    pygame.draw.polygon(surface, bright_col, outer, 1)
    pygame.draw.polygon(surface, (124, 28, 38), inner)


def draw_ornate_banner_title(
    surface: pygame.Surface,
    centerx: int,
    y: int,
    title: str,
    title_font: pygame.font.Font,
    *,
    subtitle: str = "",
    subtitle_font: pygame.font.Font | None = None,
    max_width: int = 520,
    title_color: tuple[int, int, int] = TEXT_GOLD,
    accent_color: tuple[int, int, int] = BORDER_GOLD,
    gem_color: tuple[int, int, int] = (128, 28, 38),
) -> int:
    """Draw a regal medieval banner header with flanking filigree crests, subtitle, and divider. Returns bottom Y."""
    tw, th = title_font.size(title)
    tx = centerx - tw // 2
    # Deep double shadow + warm forged gold lettering
    s_deep = title_font.render(title, True, (4, 3, 6))
    surface.blit(s_deep, (tx + 2, y + 2))
    draw_text_shadow(surface, title_font, title, title_color, (tx, y))

    # Flanking heraldic lance-scrollwork & crimson-gold diamonds when space permits
    cy = y + th // 2
    half_limit = max_width // 2 - 14
    flank_gap = 16
    if tw // 2 + flank_gap + 14 <= half_limit:
        bright_acc = (min(255, accent_color[0] + 32), min(255, accent_color[1] + 26), min(255, accent_color[2] + 18))
        for sign in (-1, 1):
            dx = centerx + sign * (tw // 2 + flank_gap)
            dia = [(dx, cy - 5), (dx + 6, cy), (dx, cy + 5), (dx - 6, cy)]
            pygame.draw.polygon(surface, gem_color, dia)
            pygame.draw.polygon(surface, bright_acc, dia, 1)
            wing_len = min(38, max(8, half_limit - (tw // 2 + flank_gap + 10)))
            if wing_len >= 10:
                wx0 = dx + sign * 8
                wx1 = dx + sign * (8 + wing_len)
                pygame.draw.line(surface, accent_color, (wx0, cy), (wx1, cy), 1)
                pygame.draw.line(
                    surface,
                    (max(14, accent_color[0] // 2), max(12, accent_color[1] // 2), max(12, accent_color[2] // 2)),
                    (wx0, cy + 2),
                    (wx0 + sign * (wing_len * 2 // 3), cy + 2),
                    1,
                )

    cur_y = y + th + 2
    if subtitle and subtitle_font is not None:
        sw, sh = subtitle_font.size(subtitle)
        draw_text_shadow(surface, subtitle_font, subtitle, TEXT_SOFT, (centerx - sw // 2, cur_y))
        cur_y += sh + 8
    else:
        cur_y += 6

    div_w = max(80, max_width - 28)
    draw_divider(surface, centerx - div_w // 2, cur_y, div_w, accent_color)
    return cur_y + 10


def draw_ornate_input_field(
    surface: pygame.Surface,
    rect: pygame.Rect,
    text: str,
    font: pygame.font.Font,
    *,
    border_color: tuple[int, int, int] = BORDER_GOLD,
    alpha: int = 198,
) -> None:
    """Draw a forged recessed iron-and-brass nameplate cartouche instead of a flat web input box."""
    well = pygame.Surface(rect.size, pygame.SRCALPHA)
    # Recessed dark forged-iron interior gradient (darker at top to convey physical depth)
    for row in range(rect.height):
        t = row / max(1, rect.height - 1)
        r = int(10 + 9 * t)
        g = int(9 + 8 * t)
        b = int(13 + 10 * t)
        pygame.draw.line(well, (r, g, b, alpha), (2, row), (rect.width - 3, row))
    # Subtle warm oil-quenched iron bottom bevel
    pygame.draw.line(well, (98, 82, 64, 110), (4, rect.height - 3), (rect.width - 5, rect.height - 3), 1)
    # Outer obsidian groove & double oil-quenched iron rim
    pygame.draw.rect(well, (6, 5, 8, 235), well.get_rect(), 2, border_radius=4)
    pygame.draw.rect(well, (*border_color, 235), well.get_rect().inflate(-2, -2), 1, border_radius=3)
    pygame.draw.rect(well, (56, 48, 42, 185), well.get_rect().inflate(-6, -6), 1, border_radius=2)
    # Four tiny forged iron corner rivets + side diamond clasps
    for rx, ry in ((6, 6), (rect.width - 7, 6), (6, rect.height - 7), (rect.width - 7, rect.height - 7)):
        pygame.draw.circle(well, (6, 5, 8, 220), (rx + 1, ry + 1), 2)
        pygame.draw.circle(well, (156, 136, 108, 235), (rx, ry), 2)
    mid_y = rect.height // 2
    for sx in (2, rect.width - 3):
        dia = [(sx, mid_y - 4), (sx + 3, mid_y), (sx, mid_y + 4), (sx - 3, mid_y)]
        pygame.draw.polygon(well, (*border_color, 235), dia)
    surface.blit(well, rect.topleft)

    txt_surf = font.render(text, True, TEXT_GOLD)
    ty = rect.centery - txt_surf.get_height() // 2
    draw_text_shadow(surface, font, text, TEXT_GOLD, (rect.x + 16, ty))


_ORNATE_FRAME_RAW: pygame.Surface | None = None
_ORNATE_FRAME_TRIED: bool = False
_ORNATE_FRAME_9SLICE_CACHE: dict[tuple[int, int, int, bool], pygame.Surface] = {}
_SMOKED_CARD_CACHE: dict[tuple[int, int, tuple[int, int, int], int], pygame.Surface] = {}


def _get_smoked_obsidian_card(
    width: int,
    height: int,
    bg: tuple[int, int, int],
    alpha: int,
) -> pygame.Surface:
    """Build and cache a translucent smoked-obsidian carved stone interior with subtle candlelight & patina."""
    key = (max(8, int(width)), max(8, int(height)), bg, max(0, min(255, int(alpha))))
    cached = _SMOKED_CARD_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_SMOKED_CARD_CACHE) > 48:
        _SMOKED_CARD_CACHE.clear()

    w, h = key[0], key[1]
    card = pygame.Surface((w, h), pygame.SRCALPHA)
    br, bg_c, bb = bg

    # Vertical smoked-stone gradient: slightly richer near edges, airy translucent center so background art breathes
    for row in range(h):
        t = row / max(1, h - 1)
        # Subtle warm hearth glow near top (0..0.18), deep cool obsidian toward bottom
        warm = max(0.0, 1.0 - t / 0.24)
        edge_v = 1.0 + 0.14 * (abs(t - 0.5) * 2.0) ** 2
        ra = min(255, int(round(alpha * min(1.12, edge_v))))
        rr = min(255, int(br + 18 * warm))
        rg = min(255, int(bg_c + 13 * warm))
        rb = min(255, int(bb + 7 * warm))
        pygame.draw.line(card, (rr, rg, rb, ra), (0, row), (w - 1, row))

    # Subtle carved masonry / dark parchment patina grain (deterministic, ultra-low-contrast — zero visual clutter!)
    step = 18
    for gy in range(8, h - 8, step):
        row_shift = (gy // step) % 2
        for gx in range(8 + row_shift * (step // 2), w - 8, step):
            hval = ((gx * 37 + gy * 73) ^ (gx * gy)) & 31
            if hval < 5:
                card.fill((min(255, br + 24), min(255, bg_c + 20), min(255, bb + 16), min(32, alpha // 7)), (gx, gy, 3, 2))
            elif hval > 27:
                card.fill((4, 3, 6, min(38, alpha // 6)), (gx, gy, 4, 2))

    # Subtle inner edge vignette so the wrought-iron frame sits over a physically recessed glass/stone recess
    vig_band = min(18, w // 10, h // 10)
    for i in range(vig_band):
        va = int(round(46 * ((1.0 - i / max(1, vig_band)) ** 1.6)))
        if va > 1:
            pygame.draw.rect(card, (4, 3, 6, va), pygame.Rect(i, i, w - 2 * i, h - 2 * i), 1)

    _SMOKED_CARD_CACHE[key] = card
    return card


def _load_ornate_frame_raw() -> pygame.Surface | None:
    """Load once and cache the raw 800x600 wrought-iron & stone gothic border (`assets/ui/ornate_frame.png`)."""
    global _ORNATE_FRAME_RAW, _ORNATE_FRAME_TRIED
    if not _ORNATE_FRAME_TRIED:
        _ORNATE_FRAME_TRIED = True
        fpath = get_project_root() / "assets" / "ui" / "ornate_frame.png"
        if fpath.is_file():
            try:
                raw = pygame.image.load(str(fpath))
                _ORNATE_FRAME_RAW = raw.convert_alpha() if pygame.display.get_surface() else raw
            except pygame.error:
                _ORNATE_FRAME_RAW = None
    return _ORNATE_FRAME_RAW


def _tile_edge_h(dst: pygame.Surface, tile: pygame.Surface, x0: int, x1: int, y: int) -> None:
    """Tile a horizontal carved border strip cleanly across [x0, x1) without distorting stonework."""
    tw, th = tile.get_size()
    if tw <= 0 or x1 <= x0:
        return
    cx = x0
    while cx < x1:
        rem = x1 - cx
        if rem >= tw:
            dst.blit(tile, (cx, y))
        else:
            dst.blit(tile, (cx, y), pygame.Rect(0, 0, rem, th))
        cx += tw


def _tile_edge_v(dst: pygame.Surface, tile: pygame.Surface, x: int, y0: int, y1: int) -> None:
    """Tile a vertical carved border strip cleanly down [y0, y1) without distorting stonework."""
    tw, th = tile.get_size()
    if th <= 0 or y1 <= y0:
        return
    cy = y0
    while cy < y1:
        rem = y1 - cy
        if rem >= th:
            dst.blit(tile, (x, cy))
        else:
            dst.blit(tile, (x, cy), pygame.Rect(0, 0, tw, rem))
        cy += th


def _get_ornate_frame_surface(
    width: int,
    height: int,
    *,
    rim: int = 28,
    show_crest: bool = True,
) -> pygame.Surface | None:
    """Compose a crisp, undistorted 9-slice medieval gothic border of exact `rim` thickness."""
    raw = _load_ornate_frame_raw()
    if raw is None:
        return None
    fw = max(16, int(width))
    fh = max(16, int(height))
    r = max(10, min(int(rim), fw // 3, fh // 3))
    key = (fw, fh, r, bool(show_crest))
    cached = _ORNATE_FRAME_9SLICE_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_ORNATE_FRAME_9SLICE_CACHE) > 40:
        _ORNATE_FRAME_9SLICE_CACHE.clear()

    rw, rh = raw.get_size()
    # Native 800x600 border geometry: 67px side/bottom bars, 68px top bar, 112px ornate corners, 240x84 top ruby crest
    scale = r / 67.0
    cs_src = min(112, rw // 3, rh // 3)
    c = max(r + 4, min(int(round(cs_src * scale)), fw // 2, fh // 2))

    out = pygame.Surface((fw, fh), pygame.SRCALPHA)

    # 1. Tiled horizontal top & bottom stone-and-iron bars (drawn first so corners & crest overlap seamlessly)
    top_src = raw.subsurface(pygame.Rect(112, 0, min(168, rw - 224), min(68, rh))).copy()
    bot_src = raw.subsurface(pygame.Rect(112, max(0, rh - 67), min(168, rw - 224), min(67, rh))).copy()
    tw_h = max(16, int(round(top_src.get_width() * scale)))
    top_tile = pygame.transform.smoothscale(top_src, (tw_h, r))
    bot_tile = pygame.transform.smoothscale(bot_src, (tw_h, r))
    _tile_edge_h(out, top_tile, c - 2, fw - c + 2, 0)
    _tile_edge_h(out, bot_tile, c - 2, fw - c + 2, fh - r)

    # 2. Tiled vertical left & right stone-and-iron bars
    left_src = raw.subsurface(pygame.Rect(0, 112, min(67, rw), max(16, rh - 224))).copy()
    right_src = raw.subsurface(pygame.Rect(max(0, rw - 67), 112, min(67, rw), max(16, rh - 224))).copy()
    th_v = max(16, int(round(left_src.get_height() * scale)))
    left_tile = pygame.transform.smoothscale(left_src, (r, th_v))
    right_tile = pygame.transform.smoothscale(right_src, (r, th_v))
    _tile_edge_v(out, left_tile, 0, c - 2, fh - c + 2)
    _tile_edge_v(out, right_tile, fw - r, c - 2, fh - c + 2)

    # 3. Four unstretched wrought-iron gothic corner finials & bronze scrollwork
    tl = pygame.transform.smoothscale(raw.subsurface(pygame.Rect(0, 0, cs_src, cs_src)), (c, c))
    tr = pygame.transform.smoothscale(raw.subsurface(pygame.Rect(rw - cs_src, 0, cs_src, cs_src)), (c, c))
    bl = pygame.transform.smoothscale(raw.subsurface(pygame.Rect(0, rh - cs_src, cs_src, cs_src)), (c, c))
    br = pygame.transform.smoothscale(raw.subsurface(pygame.Rect(rw - cs_src, rh - cs_src, cs_src, cs_src)), (c, c))
    out.blit(tl, (0, 0))
    out.blit(tr, (fw - c, 0))
    out.blit(bl, (0, fh - c))
    out.blit(br, (fw - c, fh - c))

    # 4. Centered crimson-ruby keystone medallion on top bar when width allows
    if show_crest and rw >= 520 and rh >= 84:
        crest_w = max(28, int(round(240 * scale)))
        crest_h = max(14, int(round(84 * scale)))
        if fw >= 2 * c + crest_w - 6:
            crest_src = raw.subsurface(pygame.Rect(280, 0, 240, 84))
            crest = pygame.transform.smoothscale(crest_src, (crest_w, crest_h))
            out.blit(crest, ((fw - crest_w) // 2, 0))

    _ORNATE_FRAME_9SLICE_CACHE[key] = out
    return out


def _draw_inner_gothic_filigree(
    surface: pygame.Surface,
    rect: pygame.Rect,
    accent: tuple[int, int, int],
) -> None:
    """Draw delicate recessed gold-and-iron corner filigree scrollwork inside an ornate panel."""
    if rect.width < 120 or rect.height < 90:
        return
    tarnished = (max(48, int(accent[0] * 0.58)), max(40, int(accent[1] * 0.54)), max(30, int(accent[2] * 0.50)))
    bright = (min(255, int(accent[0] * 1.12)), min(255, int(accent[1] * 1.10)), min(255, int(accent[2] * 1.05)))
    # Double recessed hairline moulding inside the stone frame
    m_rect = rect.inflate(-10, -10)
    pygame.draw.rect(surface, tarnished, m_rect, 1, border_radius=2)
    arm = min(22, rect.width // 14, rect.height // 10)
    for cx, cy, sx, sy in (
        (m_rect.left, m_rect.top, 1, 1),
        (m_rect.right - 1, m_rect.top, -1, 1),
        (m_rect.left, m_rect.bottom - 1, 1, -1),
        (m_rect.right - 1, m_rect.bottom - 1, -1, -1),
    ):
        pygame.draw.line(surface, bright, (cx, cy), (cx + sx * arm, cy), 1)
        pygame.draw.line(surface, bright, (cx, cy), (cx, cy + sy * arm), 1)
        # Inner diagonal filigree notch + miniature brass diamond
        pygame.draw.line(surface, tarnished, (cx + sx * 4, cy + sy * 4), (cx + sx * 10, cy + sy * 4), 1)
        pygame.draw.line(surface, tarnished, (cx + sx * 4, cy + sy * 4), (cx + sx * 4, cy + sy * 10), 1)
        dx, dy = cx + sx * 7, cy + sy * 7
        dia = [(dx, dy - 2), (dx + 2, dy), (dx, dy + 2), (dx - 2, dy)]
        pygame.draw.polygon(surface, bright, dia)


_MENU_LIGHT_CACHE: dict[tuple[int, int, str], pygame.Surface] = {}
_MODAL_BACKDROP_CACHE: dict[tuple[int, int, int], pygame.Surface] = {}


def _get_menu_ambient_light(width: int, height: int, mood: str) -> pygame.Surface | None:
    """Build and cache a continuous per-pixel venue ambient light wash for ornate modal interiors.

    Supported moods:
      - 'candle'     : Warm oil-lamp glow kissing the upper wrought-iron arch (Gear, Stash, Prompts, Bestiary)
      - 'forge'      : Deep forge-ember glow rising from the lower-left hearth + warm portrait glint (Lucino)
      - 'tavern'     : Cozy golden hearth-fire radiating gently from upper-center (The Slumbering Bear Inn)
      - 'apothecary' : Subtle alchemical emerald-teal + violet alembic glow (Jahns — Quantum Chemist)
      - 'lantern'    : Swaying warm brass hand-lantern wash near upper-left (Oswin's Curio Cart)
      - 'wyrd'       : Restrained arcane violet-cyan shimmer (Grimoire, Teleporters, Cubes, Shrines)
    """
    if mood in ("", "static", "none") or width < 24 or height < 24:
        return None
    qw = max(24, int(round(width / 8.0)) * 8)
    qh = max(24, int(round(height / 8.0)) * 8)
    key = (qw, qh, mood)
    cached = _MENU_LIGHT_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_MENU_LIGHT_CACHE) > 48:
        _MENU_LIGHT_CACHE.clear()

    # Each emitter: (norm_cx, norm_cy, radius_x, radius_y, rgb, peak_intensity_01)
    emitters_map: dict[str, tuple[tuple[float, float, float, float, tuple[int, int, int], float], ...]] = {
        "candle": (
            (0.50, 0.04, 0.72, 0.56, (255, 178, 92), 0.145),
        ),
        "forge": (
            (0.12, 0.92, 0.68, 0.66, (255, 108, 36), 0.215),
            (0.14, 0.14, 0.42, 0.36, (255, 168, 72), 0.125),
        ),
        "tavern": (
            (0.50, 0.08, 0.78, 0.62, (255, 174, 78), 0.185),
            (0.86, 0.84, 0.46, 0.44, (238, 134, 54), 0.105),
        ),
        "apothecary": (
            (0.16, 0.18, 0.56, 0.52, (74, 212, 168), 0.145),
            (0.84, 0.82, 0.60, 0.56, (164, 96, 232), 0.155),
        ),
        "lantern": (
            (0.20, 0.12, 0.64, 0.58, (255, 188, 92), 0.175),
        ),
        "wyrd": (
            (0.50, 0.08, 0.72, 0.58, (158, 108, 246), 0.165),
            (0.50, 0.94, 0.58, 0.42, (84, 198, 232), 0.100),
        ),
    }
    emitters = emitters_map.get(mood, emitters_map["candle"])

    # Compute on compact 72x48 continuous grid and smoothscale -> silky smooth, <1.5ms once
    mw, mh = 72, 48
    master = pygame.Surface((mw, mh), pygame.SRCALPHA)
    px_arr = pygame.PixelArray(master)
    inv_w = 1.0 / max(1, mw - 1)
    inv_h = 1.0 / max(1, mh - 1)
    for y in range(mh):
        ny = y * inv_h
        for x in range(mw):
            nx = x * inv_w
            ar = ag = ab = 0.0
            for ecx, ecy, erx, ery, (cr, cg, cb), peak in emitters:
                dx = (nx - ecx) / max(0.05, erx)
                dy = (ny - ecy) / max(0.05, ery)
                d2 = dx * dx + dy * dy
                if d2 >= 1.0:
                    continue
                d = math.sqrt(d2)
                fall = ((0.5 + 0.5 * math.cos(math.pi * d)) ** 1.4) * (1.0 / (1.0 + 1.6 * d2))
                w_val = peak * fall
                ar += cr * w_val
                ag += cg * w_val
                ab += cb * w_val
            ir = max(0, min(255, int(round(ar))))
            ig = max(0, min(255, int(round(ag))))
            ib = max(0, min(255, int(round(ab))))
            if ir > 0 or ig > 0 or ib > 0:
                px_arr[x, y] = (ir, ig, ib, 255)
    del px_arr

    surf = pygame.transform.smoothscale(master, (qw, qh))
    _MENU_LIGHT_CACHE[key] = surf
    return surf


def draw_modal_backdrop(surface: pygame.Surface, viewport: pygame.Rect, *, alpha: int = 176) -> None:
    """Draw a smooth optical edge-darkened dim vignette behind open modals so iron frames sit forward in 3D."""
    w, h = max(8, viewport.width), max(8, viewport.height)
    qa = max(40, min(235, int(round(alpha / 8.0)) * 8))
    key = (w, h, qa)
    cached = _MODAL_BACKDROP_CACHE.get(key)
    if cached is None:
        if len(_MODAL_BACKDROP_CACHE) > 16:
            _MODAL_BACKDROP_CACHE.clear()
        mw, mh = 64, 40
        master = pygame.Surface((mw, mh), pygame.SRCALPHA)
        px_arr = pygame.PixelArray(master)
        hx = (mw - 1) * 0.5
        hy = (mh - 1) * 0.5
        for y in range(mh):
            dy = (y - hy) / hy
            dy2 = dy * dy
            for x in range(mw):
                dx = (x - hx) / hx
                d = min(1.35, math.sqrt(dx * dx + dy2))
                # Slightly lighter center so world behind glass breathes; deep dark velvet corners
                eff_a = max(0, min(245, int(round(qa * (0.76 + 0.34 * min(1.0, d * 0.85) ** 1.4)))))
                px_arr[x, y] = (5, 4, 8, eff_a)
        del px_arr
        cached = pygame.transform.smoothscale(master, (w, h))
        _MODAL_BACKDROP_CACHE[key] = cached
    surface.blit(cached, viewport.topleft)


def draw_ornate_medieval_frame(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    bg: tuple[int, int, int] = (14, 12, 18),
    alpha: int = 212,
    border_gold: tuple[int, int, int] = BORDER_GOLD,
    rim: int = 26,
    show_crest: bool = True,
    lighting_mood: str = "candle",
) -> None:
    """Draw an ornate grimdark medieval frame using translucent smoked-obsidian glass, live venue lighting & 9-sliced iron."""
    eff_rim = max(11, min(int(rim), rect.width // 4, rect.height // 3))

    # 1. Soft dark drop-shadow behind plaque (scales gently with translucency so background art breathes!)
    shadow_rect = rect.inflate(eff_rim * 2 + 12, eff_rim * 2 + 12).move(3, 5)
    sh = pygame.Surface(shadow_rect.size, pygame.SRCALPHA)
    sh_alpha = max(65, min(145, int(round(alpha * 0.62))))
    pygame.draw.rect(sh, (0, 0, 0, sh_alpha), sh.get_rect(), border_radius=8)
    surface.blit(sh, shadow_rect.topleft)

    # 2. Translucent smoked-obsidian stone interior with subtle hearth glow & patina
    card = _get_smoked_obsidian_card(rect.width, rect.height, bg, alpha)
    surface.blit(card, rect.topleft)

    # 2b. Continuous venue-matched ambient lighting with ultra-calm organic breathing (never strobes text!)
    amb = _get_menu_ambient_light(rect.width, rect.height, lighting_mood)
    if amb is not None:
        t_sec = (pygame.time.get_ticks() / 1000.0) if pygame.get_init() else 0.0
        breath = 0.86 + 0.14 * (0.65 * math.sin(t_sec * 1.9) + 0.35 * math.cos(t_sec * 3.3))
        if abs(breath - 1.0) > 0.02:
            mod_c = max(160, min(255, int(round(255 * breath))))
            lit_layer = amb.copy()
            lit_layer.fill((mod_c, mod_c, mod_c, 255), special_flags=pygame.BLEND_RGBA_MULT)
        else:
            lit_layer = amb
        if lit_layer.get_size() != rect.size:
            lit_layer = pygame.transform.smoothscale(lit_layer, rect.size)
        surface.blit(lit_layer, rect.topleft, special_flags=pygame.BLEND_RGB_ADD)

    # 3. Delicate inner gothic filigree corner scrollwork & tarnished moulding
    _draw_inner_gothic_filigree(surface, rect, border_gold)

    # 4. 9-sliced gothic stone, wrought-iron & crimson-ruby border overlay wrapping cleanly OUTSIDE `rect`
    frame_rect = rect.inflate(eff_rim * 2, eff_rim * 2)
    ornate_surf = _get_ornate_frame_surface(
        frame_rect.width,
        frame_rect.height,
        rim=eff_rim,
        show_crest=show_crest,
    )
    if ornate_surf is not None:
        # Subtle themed inner lip (crimson for danger/combat, violet for Grimoire, gold for standard)
        pygame.draw.rect(surface, border_gold, rect.inflate(2, 2), 1, border_radius=2)
        pygame.draw.rect(surface, (42, 34, 46), rect.inflate(-2, -2), 1, border_radius=2)
        surface.blit(ornate_surf, frame_rect.topleft)
        return

    # 5. Crisp procedural fallback if ornate_frame.png is unavailable
    dark_iron = (24, 22, 26)
    tarnished = (82, 74, 66)
    bright_gold = (164, 144, 114)
    pygame.draw.rect(surface, dark_iron, rect.inflate(4, 4), 2, border_radius=6)
    pygame.draw.rect(surface, border_gold, rect, 2, border_radius=5)
    inner_a = rect.inflate(-8, -8)
    pygame.draw.rect(surface, tarnished, inner_a, 1, border_radius=3)
    inner_b = rect.inflate(-14, -14)
    pygame.draw.rect(surface, (46, 39, 52), inner_b, 1, border_radius=2)

    arm = min(34, rect.width // 10, rect.height // 10)
    corners = (
        (rect.left, rect.top, 1, 1),
        (rect.right - 1, rect.top, -1, 1),
        (rect.left, rect.bottom - 1, 1, -1),
        (rect.right - 1, rect.bottom - 1, -1, -1),
    )
    for cx, cy, sx, sy in corners:
        pts_outer = [
            (cx - sx * 2, cy - sy * 2),
            (cx + sx * arm, cy - sy * 2),
            (cx + sx * (arm - 6), cy + sy * 6),
            (cx + sx * 6, cy + sy * 6),
            (cx + sx * 6, cy + sy * (arm - 6)),
            (cx - sx * 2, cy + sy * arm),
        ]
        pygame.draw.polygon(surface, (28, 23, 32), pts_outer)
        pygame.draw.polygon(surface, border_gold, pts_outer, 2)
        pygame.draw.line(surface, bright_gold, (cx + sx * 3, cy + sy * 3), (cx + sx * (arm - 5), cy + sy * 3), 1)
        pygame.draw.line(surface, bright_gold, (cx + sx * 3, cy + sy * 3), (cx + sx * 3, cy + sy * (arm - 5)), 1)
        fx, fy = cx + sx * 10, cy + sy * 10
        fleur = [(fx, fy - 4), (fx + 4, fy), (fx, fy + 4), (fx - 4, fy)]
        pygame.draw.polygon(surface, (22, 18, 26), fleur)
        pygame.draw.polygon(surface, bright_gold, fleur, 1)
        rx, ry = cx + sx * 4, cy + sy * 4
        pygame.draw.circle(surface, BORDER_SHADOW, (rx + 1, ry + 1), 3)
        pygame.draw.circle(surface, bright_gold, (rx, ry), 2)

    mx = rect.centerx
    for ky, kdir in ((rect.top, 1), (rect.bottom - 1, -1)):
        crest = [
            (mx - 28, ky),
            (mx - 12, ky - kdir * 7),
            (mx, ky - kdir * 11),
            (mx + 12, ky - kdir * 7),
            (mx + 28, ky),
            (mx + 12, ky + kdir * 6),
            (mx, ky + kdir * 9),
            (mx - 12, ky + kdir * 6),
        ]
        pygame.draw.polygon(surface, (24, 19, 28), crest)
        pygame.draw.polygon(surface, border_gold, crest, 2)
        inner_gem = [
            (mx, ky - kdir * 5),
            (mx + 6, ky),
            (mx, ky + kdir * 4),
            (mx - 6, ky),
        ]
        pygame.draw.polygon(surface, (118, 24, 34) if kdir > 0 else (72, 60, 42), inner_gem)
        pygame.draw.polygon(surface, bright_gold, inner_gem, 1)

    my = rect.centery
    for sx_pos, sdir in ((rect.left, 1), (rect.right - 1, -1)):
        stud = [
            (sx_pos - sdir * 5, my),
            (sx_pos + sdir * 2, my - 9),
            (sx_pos + sdir * 7, my),
            (sx_pos + sdir * 2, my + 9),
        ]
        pygame.draw.polygon(surface, (26, 21, 30), stud)
        pygame.draw.polygon(surface, border_gold, stud, 1)
        pygame.draw.circle(surface, bright_gold, (sx_pos + sdir * 2, my), 2)


def draw_resource_bar(
    surface: pygame.Surface,
    rect: pygame.Rect,
    current: int,
    maximum: int,
    *,
    bg_color: tuple[int, int, int],
    fill_color: tuple[int, int, int],
    label: str,
    font: pygame.font.Font,
) -> None:
    """Draw a glossy beveled HP or Quantum Units bar with centered shadowed readout."""
    ratio = max(0.0, min(1.0, current / max(1, maximum)))
    pygame.draw.rect(surface, bg_color, rect, border_radius=4)
    fill_w = int((rect.width - 2) * ratio)
    if fill_w > 0:
        fill_rect = pygame.Rect(rect.x + 1, rect.y + 1, fill_w, rect.height - 2)
        pygame.draw.rect(surface, fill_color, fill_rect, border_radius=3)
        sheen_h = max(3, (rect.height - 2) // 3)
        sheen = (min(255, fill_color[0] + 35), min(255, fill_color[1] + 28), min(255, fill_color[2] + 28))
        pygame.draw.rect(surface, sheen, (rect.x + 2, rect.y + 2, max(0, fill_w - 2), sheen_h), border_radius=2)

    pygame.draw.rect(surface, BORDER_IRON, rect, 1, border_radius=4)
    txt = font.render(label, True, TEXT_BONE)
    tx = rect.centerx - txt.get_width() // 2
    ty = rect.centery - txt.get_height() // 2
    draw_text_shadow(surface, font, label, TEXT_BONE, (tx, ty))


def _harmonize_medieval_accent(accent: tuple[int, int, int], hovered: bool) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Convert raw button accent into a rich antique-forged rim color and subtle forged-body tint."""
    r, g, b = accent
    # Detect thematic family (blood/crimson, arcane/quantum, cold steel/save, antique gold, or iron)
    if r >= 180 and g < 100 and b < 100:
        # Deep forged blood-bronze / crimson enamel
        rim = (224, 96, 86) if hovered else (164, 62, 58)
        tint = (44, 18, 22) if hovered else (30, 15, 19)
    elif b >= 190 and r >= 140:
        # Antique royal amethyst-iron (Quantum)
        rim = (196, 154, 240) if hovered else (136, 102, 176)
        tint = (38, 26, 52) if hovered else (24, 18, 34)
    elif b >= 180 and r < 140:
        # Tarnished cold steel-sapphire (Save / System)
        rim = (158, 196, 214) if hovered else (104, 136, 154)
        tint = (24, 34, 42) if hovered else (18, 24, 30)
    elif r >= 122 and g >= 104 and b <= 105 and (r - b) >= 24:
        # Oil-quenched blackened iron with warm forge-amber highlight
        rim = (196, 166, 124) if hovered else (126, 110, 92)
        tint = (40, 35, 33) if hovered else (26, 23, 24)
    else:
        # Hammered dark wrought-iron
        rim = (182, 154, 118) if hovered else (94, 86, 78)
        tint = (36, 32, 34) if hovered else (22, 20, 24)
    return rim, tint


_FORGED_BTN_CACHE: dict[tuple[int, int, tuple[int, int, int], tuple[int, int, int], bool, bool], pygame.Surface] = {}


def _get_forged_button_plate(
    w: int,
    h: int,
    rim: tuple[int, int, int],
    tint: tuple[int, int, int],
    enabled: bool,
    hovered: bool,
) -> pygame.Surface:
    """Build and cache a forged medieval oil-quenched iron button plaque with bevels and corner rivets."""
    key = (max(8, w), max(8, h), rim, tint, enabled, hovered)
    cached = _FORGED_BTN_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_FORGED_BTN_CACHE) > 96:
        _FORGED_BTN_CACHE.clear()

    surf = pygame.Surface((key[0], key[1]), pygame.SRCALPHA)
    bw, bh = key[0], key[1]
    base_alpha = 236 if hovered else (206 if enabled else 155)
    tr, tg, tb = tint if enabled else (16, 14, 20)

    # 1. Hammered metallic top-to-bottom forged gradient
    for row in range(bh):
        frac = row / max(1, bh - 1)
        if frac < 0.38:
            lift = 1.0 - frac / 0.38
            rr = min(255, int(tr + (22 if hovered else 13) * lift))
            rg = min(255, int(tg + (18 if hovered else 11) * lift))
            rb = min(255, int(tb + (14 if hovered else 9) * lift))
        else:
            drop = (frac - 0.38) / 0.62
            rr = max(6, int(tr - 9 * drop))
            rg = max(5, int(tg - 8 * drop))
            rb = max(7, int(tb - 8 * drop))
        pygame.draw.line(surf, (rr, rg, rb, base_alpha), (2, row), (bw - 3, row))

    # 2. Outer dark iron shadow, forged bevel rim, and recessed inner specular highlight
    pygame.draw.rect(surf, (6, 5, 8, 230), pygame.Rect(0, 0, bw, bh), 1, border_radius=3)
    rim_col = rim if enabled else (52, 46, 54)
    pygame.draw.rect(surf, (*rim_col, 240 if hovered else 210), pygame.Rect(1, 1, bw - 2, bh - 2), 1, border_radius=3)

    if enabled and bh >= 16 and bw >= 24:
        spec = (min(255, rim_col[0] + 35), min(255, rim_col[1] + 28), min(255, rim_col[2] + 20), 125 if hovered else 70)
        pygame.draw.line(surf, spec, (5, 2), (bw - 6, 2), 1)
        pygame.draw.line(surf, (6, 5, 8, 165), (5, bh - 3), (bw - 6, bh - 3), 1)

    # 3. Subtle inner antique hairline + corner forged iron rivets + side clasps on full-size buttons
    if enabled and bh >= 28 and bw >= 76:
        inner_col = (*rim_col, 88 if hovered else 46)
        pygame.draw.rect(surf, inner_col, pygame.Rect(4, 4, bw - 8, bh - 8), 1, border_radius=2)
        riv_col = (184, 158, 122, 225) if hovered else (114, 102, 88, 185)
        for rx, ry in ((5, 5), (bw - 6, 5), (5, bh - 6), (bw - 6, bh - 6)):
            pygame.draw.circle(surf, (6, 5, 8, 200), (rx + 1, ry + 1), 1)
            surf.set_at((rx, ry), riv_col)
            if bw >= 140:
                pygame.draw.circle(surf, riv_col, (rx, ry), 2)
        if bw >= 160 and bh >= 32:
            my = bh // 2
            for sx in (2, bw - 3):
                dia = [(sx, my - 3), (sx + 2, my), (sx, my + 3), (sx - 2, my)]
                pygame.draw.polygon(surf, (*rim_col, 220), dia)

    _FORGED_BTN_CACHE[key] = surf
    return surf


def draw_button(
    surface: pygame.Surface,
    btn: UIButton,
    fonts: FontSet,
    mouse_pos: tuple[int, int],
    *,
    focused: bool = False,
) -> None:
    """Render a forged grimdark medieval plaque button with optional hotkey medallion, focus ring, and shadowed lettering."""
    hovered = btn.enabled and (btn.rect.collidepoint(mouse_pos) or focused)
    rim, tint = _harmonize_medieval_accent(btn.accent, hovered)
    fg = TEXT_GOLD if hovered else (TEXT_BONE if btn.enabled else (96, 90, 96))

    plate = _get_forged_button_plate(btn.rect.width, btn.rect.height, rim, tint, btn.enabled, hovered)
    surface.blit(plate, btn.rect.topleft)

    if focused and btn.enabled:
        # Subtle warm torch-amber iron focus border so keyboard / controller selection reads unmistakably
        pygame.draw.rect(surface, (208, 176, 128), btn.rect.inflate(-4, -4), 1, border_radius=2)

    def _draw_fitted_label(area_x: int, area_w: int) -> None:
        if fonts.small_bold.size(btn.label)[0] <= area_w:
            lbl_font = fonts.small_bold
            lbl_surf = lbl_font.render(btn.label, True, fg)
            tx = area_x + max(0, (area_w - lbl_surf.get_width()) // 2)
            ty = btn.rect.centery - lbl_surf.get_height() // 2
            draw_text_shadow(surface, lbl_font, btn.label, fg, (tx, ty))
            return
        if fonts.micro.size(btn.label)[0] <= area_w:
            lbl_font = fonts.micro
            lbl_surf = lbl_font.render(btn.label, True, fg)
            tx = area_x + max(0, (area_w - lbl_surf.get_width()) // 2)
            ty = btn.rect.centery - lbl_surf.get_height() // 2
            draw_text_shadow(surface, lbl_font, btn.label, fg, (tx, ty))
            return
        # Still wider than available button interior: try clean 2-line wrap if height permits, else trim with ellipsis
        if btn.rect.height >= 34:
            wrapped = wrap_text(btn.label, fonts.micro, area_w)
            if len(wrapped) == 2 and all(fonts.micro.size(ln)[0] <= area_w for ln in wrapped):
                lh = fonts.micro.get_height()
                tot_h = lh * 2
                y0 = btn.rect.centery - tot_h // 2
                for i, ln in enumerate(wrapped):
                    lw = fonts.micro.size(ln)[0]
                    tx = area_x + max(0, (area_w - lw) // 2)
                    draw_text_shadow(surface, fonts.micro, ln, fg, (tx, y0 + i * lh))
                return
        trimmed = btn.label
        while len(trimmed) > 3 and fonts.micro.size(trimmed + "…")[0] > area_w:
            trimmed = trimmed[:-1].rstrip()
        final_txt = (trimmed + "…") if trimmed != btn.label else trimmed
        lbl_surf = fonts.micro.render(final_txt, True, fg)
        tx = area_x + max(0, (area_w - lbl_surf.get_width()) // 2)
        ty = btn.rect.centery - lbl_surf.get_height() // 2
        draw_text_shadow(surface, fonts.micro, final_txt, fg, (tx, ty))

    if btn.hotkey:
        compact = (btn.rect.width <= 120)
        hk_col = (222, 194, 150) if hovered else (TEXT_GOLD if btn.enabled else (88, 82, 88))
        hk_surf = fonts.micro.render(btn.hotkey, True, hk_col)
        cap_w = max(20 if compact else 24, hk_surf.get_width() + (8 if compact else 12))
        cap_h = min(22, max(16, btn.rect.height - 10))
        cap_rect = pygame.Rect(btn.rect.x + (5 if compact else 9), btn.rect.centery - cap_h // 2, cap_w, cap_h)
        cap = pygame.Surface(cap_rect.size, pygame.SRCALPHA)
        cap.fill((12, 10, 15, 225))
        cap_rim = (186, 158, 118, 235) if hovered else ((*rim, 185) if btn.enabled else (48, 44, 52, 160))
        pygame.draw.rect(cap, cap_rim, cap.get_rect(), 1, border_radius=2)
        if btn.enabled:
            pygame.draw.line(cap, (158, 136, 106, 85), (2, 1), (cap_rect.width - 3, 1), 1)
        surface.blit(cap, cap_rect.topleft)
        draw_text_shadow(
            surface,
            fonts.micro,
            btn.hotkey,
            hk_col,
            (cap_rect.centerx - hk_surf.get_width() // 2, cap_rect.centery - hk_surf.get_height() // 2),
        )

        avail_x = cap_rect.right + (4 if compact else 8)
        avail_w = max(24, btn.rect.right - avail_x - (4 if compact else 10))
        _draw_fitted_label(avail_x, avail_w)
    else:
        avail_x = btn.rect.x + 12
        avail_w = max(24, btn.rect.width - 24)
        _draw_fitted_label(avail_x, avail_w)


def wrap_text(text: str, font: pygame.font.Font, max_width: int) -> list[str]:
    """Word-wrap text (preserving explicit newlines) cleanly within `max_width` pixels."""
    if max_width < 20:
        return [text]
    lines: list[str] = []
    for raw_para in text.splitlines():
        if not raw_para.strip():
            lines.append("")
            continue
        words = raw_para.split(" ")
        cur = ""
        for word in words:
            test = f"{cur} {word}".strip() if cur else word
            if font.size(test)[0] <= max_width or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
    return lines
