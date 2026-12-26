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
from pathlib import Path

import pygame

from sauengard.core.data_loader import get_project_root

# Cohesive grimdark obsidian, aged brass, bone parchment, and blood palette
BG_ABYSS = (9, 8, 12)
PANEL_DARK = (18, 16, 22)
PANEL_RAISED = (26, 23, 31)
PANEL_INNER = (14, 13, 18)
BORDER_SHADOW = (8, 7, 10)
BORDER_IRON = (74, 67, 64)
BORDER_HIGHLIGHT = (112, 100, 90)
BORDER_GOLD = (184, 148, 86)
BRASS_RIVET = (148, 120, 74)

TEXT_BONE = (232, 224, 208)
TEXT_SOFT = (196, 188, 174)
TEXT_MUTED = (142, 134, 124)
TEXT_GOLD = (232, 196, 112)

BLOOD_DARK = (46, 14, 18)
BLOOD_RED = (168, 32, 42)
BLOOD_BRIGHT = (228, 68, 74)
OVERAGE_GLOW = (232, 176, 74)

QUANTUM_DARK = (24, 15, 42)
QUANTUM_VIOLET = (124, 68, 204)
QUANTUM_BRIGHT = (186, 144, 255)

EMERALD_OK = (88, 204, 124)
POISON_GREEN = (108, 205, 82)
NECRO_PURPLE = (176, 92, 218)

BTN_BG = (32, 28, 38)
BTN_HOVER = (52, 44, 60)
BTN_DISABLED = (20, 18, 24)
KEYCAP_BG = (16, 14, 20)

LOG_COLORS: dict[str, tuple[int, int, int]] = {
    "info": (208, 202, 190),
    "combat": (235, 198, 138),
    "damage": (242, 96, 96),
    "heal": (118, 228, 148),
    "quantum": (186, 154, 255),
    "status": (152, 218, 108),
    "loot": (244, 208, 106),
    "lore": (224, 202, 168),
    "warning": (246, 142, 86),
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


def _load_font(
    custom_paths: tuple[Path, ...],
    family_list: str,
    size: int,
    *,
    bold: bool = False,
) -> pygame.font.Font:
    chosen = _first_existing(custom_paths)
    if chosen is not None:
        try:
            f = pygame.font.Font(str(chosen), size)
            if bold:
                f.set_bold(True)
            return f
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
        return text.replace("—", "-").replace("•", "-")

    def _split_runs(self, text: str) -> list[tuple[str, bool]]:
        norm = self._normalize(text)
        if not norm:
            return []
        runs: list[tuple[str, bool]] = []
        cur = norm[0]
        cur_ok = self._is_supported(norm[0])
        for ch in norm[1:]:
            ok = self._is_supported(ch)
            if ok == cur_ok:
                cur += ch
            else:
                runs.append((cur, cur_ok))
                cur = ch
                cur_ok = ok
        runs.append((cur, cur_ok))
        return runs

    def size(self, text: str) -> tuple[int, int]:
        runs = self._split_runs(text)
        if not runs:
            return (0, self._primary.get_height())
        if len(runs) == 1 and runs[0][1]:
            return self._primary.size(runs[0][0])
        total_w = 0
        max_h = self._primary.get_height()
        for seg, use_primary in runs:
            f = self._primary if use_primary else self._fallback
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
        runs = self._split_runs(text)
        if not runs:
            return pygame.Surface((1, self._primary.get_height()), pygame.SRCALPHA)
        if len(runs) == 1 and runs[0][1]:
            return self._primary.render(runs[0][0], antialias, color)

        pieces: list[pygame.Surface] = []
        total_w = 0
        max_h = self._primary.get_height()
        for seg, use_primary in runs:
            f = self._primary if use_primary else self._fallback
            s = f.render(seg, antialias, color)
            pieces.append(s)
            total_w += s.get_width()
            max_h = max(max_h, s.get_height())

        out = pygame.Surface((max(1, total_w), max_h), pygame.SRCALPHA)
        cx = 0
        for s in pieces:
            out.blit(s, (cx, (max_h - s.get_height()) // 2))
            cx += s.get_width()
        return out


class FontSet:
    """Grimdark typography set: MISFITS_.TTF for big titles/headings, Gothica-Book.ttf for UI & lore."""

    def __init__(self) -> None:
        fonts_dir = get_project_root() / "assets" / "fonts"
        disp_paths = (fonts_dir / "MISFITS_.TTF", fonts_dir / "display.ttf")
        body_paths = (fonts_dir / "Gothica-Book.ttf", fonts_dir / "body.ttf")

        serif_stack = "palatinolinotype,bookantiqua,georgia,liberationserif,dejavuserif,serif"
        sans_stack = "segoeui,trebuchetms,liberationsans,dejavusans,sans-serif"

        # Big display headings: MISFITS_.TTF paired with Gothica fallback for rare punctuation
        raw_title = _load_font(disp_paths, serif_stack, 40, bold=False)
        fb_title = _load_font(body_paths, serif_stack, 32, bold=True)
        self.title = SafeDisplayFont(raw_title, fb_title)

        raw_heading = _load_font(disp_paths, serif_stack, 24, bold=False)
        fb_heading = _load_font(body_paths, serif_stack, 20, bold=True)
        self.heading = SafeDisplayFont(raw_heading, fb_heading)

        # Smaller lore, body, Chronicle, stat cards, and buttons: Gothica-Book.ttf
        self.lore = _load_font(body_paths, serif_stack, 20, bold=False)
        self.chronicle = _load_font(body_paths, sans_stack, 19, bold=False)
        self.body = _load_font(body_paths, sans_stack, 17, bold=False)
        self.body_bold = _load_font(body_paths, sans_stack, 17, bold=True)
        self.small = _load_font(body_paths, sans_stack, 15, bold=False)
        self.small_bold = _load_font(body_paths, sans_stack, 15, bold=True)
        self.micro = _load_font(body_paths, sans_stack, 13, bold=True)
        self.mono = _load_font(body_paths, sans_stack, 14, bold=False)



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


def draw_rich_line(
    surface: pygame.Surface,
    font: pygame.font.Font,
    text: str,
    default_color: tuple[int, int, int],
    pos: tuple[int, int],
) -> None:
    """Render a line of text with automatic green/red highlights for key positive/negative words.

    Preserves pure plain-text strings in the core engine while giving Chronicle & Outcome
    modals immediate visual clarity (e.g., `INCREASES!` in emerald green, `DECREASES!` in red).
    """
    import re

    tokens = re.findall(r"\S+|\s+", text)
    if not tokens:
        return
    # Fast path when no uppercase semantic token appears on this line
    has_rich = False
    for tok in tokens:
        if tok in _SEMANTIC_GREEN_WORDS or tok in _SEMANTIC_RED_WORDS:
            has_rich = True
            break
    if not has_rich:
        surface.blit(font.render(text, True, default_color), pos)
        return

    cx, cy = pos
    for tok in tokens:
        if tok in _SEMANTIC_GREEN_WORDS:
            col = _RICH_GREEN
        elif tok in _SEMANTIC_RED_WORDS:
            col = _RICH_RED
        else:
            col = default_color
        seg = font.render(tok, True, col)
        surface.blit(seg, (cx, cy))
        cx += seg.get_width()


def draw_stone_panel(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    bg: tuple[int, int, int] = PANEL_DARK,
    border: tuple[int, int, int] = BORDER_IRON,
    ornate: bool = False,
) -> None:
    """Draw a beveled dark-iron gothic stone panel with forged corner brackets and aged-brass rivets."""
    # Outer recessed shadow
    pygame.draw.rect(surface, bg, rect, border_radius=4)
    # Subtle lighter top strip for stone bevel depth
    if rect.height > 10:
        top_strip = pygame.Rect(rect.x + 2, rect.y + 2, rect.width - 4, min(14, rect.height // 4))
        tint = (min(255, bg[0] + 8), min(255, bg[1] + 7), min(255, bg[2] + 9))
        pygame.draw.rect(surface, tint, top_strip, border_radius=2)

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


def draw_divider(surface: pygame.Surface, x: int, y: int, width: int, color: tuple[int, int, int] = BORDER_IRON) -> None:
    """Draw a subtle gothic horizontal divider with a centered diamond."""
    mid = x + width // 2
    pygame.draw.line(surface, color, (x, y), (mid - 8, y), 1)
    pygame.draw.line(surface, color, (mid + 8, y), (x + width, y), 1)
    pts = [(mid, y - 4), (mid + 4, y), (mid, y + 4), (mid - 4, y)]
    pygame.draw.polygon(surface, BRASS_RIVET, pts)


_ORNATE_FRAME_RAW: pygame.Surface | None = None
_ORNATE_FRAME_TRIED: bool = False
_ORNATE_FRAME_9SLICE_CACHE: dict[tuple[int, int, int, bool], pygame.Surface] = {}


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


def draw_ornate_medieval_frame(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    bg: tuple[int, int, int] = (14, 12, 18),
    alpha: int = 232,
    border_gold: tuple[int, int, int] = BORDER_GOLD,
    rim: int = 26,
    show_crest: bool = True,
) -> None:
    """Draw an ornate grimdark medieval frame using 9-sliced wrought-iron gothic stonework (with procedural fallback)."""
    eff_rim = max(11, min(int(rim), rect.width // 4, rect.height // 3))

    # 1. Soft dark drop-shadow behind plaque
    shadow_rect = rect.inflate(eff_rim * 2 + 10, eff_rim * 2 + 10).move(3, 5)
    sh = pygame.Surface(shadow_rect.size, pygame.SRCALPHA)
    pygame.draw.rect(sh, (0, 0, 0, 145), sh.get_rect(), border_radius=8)
    surface.blit(sh, shadow_rect.topleft)

    # 2. Recessed dark stone interior with subtle top lantern glow gradient
    card = pygame.Surface(rect.size, pygame.SRCALPHA)
    pygame.draw.rect(card, (*bg, alpha), card.get_rect(), border_radius=4)
    glow_h = min(56, rect.height // 4)
    for row in range(glow_h):
        a = int(26 * (1.0 - row / max(1, glow_h)))
        pygame.draw.line(card, (165, 130, 72, a), (4, 3 + row), (rect.width - 5, 3 + row))
    surface.blit(card, rect.topleft)

    # 3. 9-sliced gothic stone, wrought-iron & crimson-ruby border overlay wrapping cleanly OUTSIDE `rect`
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

    # 4. Crisp procedural fallback if ornate_frame.png is unavailable
    dark_iron = (26, 22, 30)
    tarnished = (98, 82, 54)
    bright_gold = (212, 178, 108)
    pygame.draw.rect(surface, dark_iron, rect.inflate(4, 4), 2, border_radius=6)
    pygame.draw.rect(surface, border_gold, rect, 2, border_radius=5)
    inner_a = rect.inflate(-8, -8)
    pygame.draw.rect(surface, tarnished, inner_a, 1, border_radius=3)
    inner_b = rect.inflate(-14, -14)
    pygame.draw.rect(surface, (46, 39, 52), inner_b, 1, border_radius=2)

    # 4. Ornate medieval L-shaped gothic corner brackets with spiked finials and rivets
    arm = min(34, rect.width // 10, rect.height // 10)
    corners = (
        (rect.left, rect.top, 1, 1),
        (rect.right - 1, rect.top, -1, 1),
        (rect.left, rect.bottom - 1, 1, -1),
        (rect.right - 1, rect.bottom - 1, -1, -1),
    )
    for cx, cy, sx, sy in corners:
        # Outer dark iron backing plate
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
        # Inner gold filigree L-accent & pointed spear tip
        pygame.draw.line(surface, bright_gold, (cx + sx * 3, cy + sy * 3), (cx + sx * (arm - 5), cy + sy * 3), 1)
        pygame.draw.line(surface, bright_gold, (cx + sx * 3, cy + sy * 3), (cx + sx * 3, cy + sy * (arm - 5)), 1)
        # Corner filigree fleur diamond
        fx, fy = cx + sx * 10, cy + sy * 10
        fleur = [(fx, fy - 4), (fx + 4, fy), (fx, fy + 4), (fx - 4, fy)]
        pygame.draw.polygon(surface, (22, 18, 26), fleur)
        pygame.draw.polygon(surface, bright_gold, fleur, 1)
        # Brass boss rivet at the exact corner knuckle
        rx, ry = cx + sx * 4, cy + sy * 4
        pygame.draw.circle(surface, BORDER_SHADOW, (rx + 1, ry + 1), 3)
        pygame.draw.circle(surface, bright_gold, (rx, ry), 2)

    # 5. Top & bottom centered gothic keystone crest medallions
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

    # 6. Side mid-span wrought-iron lance studs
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
        # Subtle top sheen for polish
        sheen_h = max(3, (rect.height - 2) // 3)
        sheen = (min(255, fill_color[0] + 35), min(255, fill_color[1] + 28), min(255, fill_color[2] + 28))
        pygame.draw.rect(surface, sheen, (rect.x + 2, rect.y + 2, max(0, fill_w - 2), sheen_h), border_radius=2)

    pygame.draw.rect(surface, BORDER_IRON, rect, 1, border_radius=4)
    txt = font.render(label, True, TEXT_BONE)
    tx = rect.centerx - txt.get_width() // 2
    ty = rect.centery - txt.get_height() // 2
    draw_text_shadow(surface, font, label, TEXT_BONE, (tx, ty))


def draw_button(
    surface: pygame.Surface,
    btn: UIButton,
    fonts: FontSet,
    mouse_pos: tuple[int, int],
) -> None:
    """Render a beveled gothic button with optional distinct hotkey keycap badge."""
    hovered = btn.enabled and btn.rect.collidepoint(mouse_pos)
    bg = BTN_HOVER if hovered else (BTN_BG if btn.enabled else BTN_DISABLED)
    border = BORDER_GOLD if hovered else (btn.accent if btn.enabled else (46, 42, 50))
    fg = TEXT_BONE if btn.enabled else (92, 86, 92)

    pygame.draw.rect(surface, bg, btn.rect, border_radius=4)
    if btn.enabled and btn.rect.height > 12:
        top_edge = (min(255, bg[0] + 14), min(255, bg[1] + 12), min(255, bg[2] + 16))
        pygame.draw.line(surface, top_edge, (btn.rect.x + 3, btn.rect.y + 2), (btn.rect.right - 4, btn.rect.y + 2), 1)
    pygame.draw.rect(surface, border, btn.rect, 2 if hovered else 1, border_radius=4)

    if btn.hotkey:
        hk_surf = fonts.micro.render(btn.hotkey, True, TEXT_GOLD if btn.enabled else (84, 78, 84))
        cap_w = max(22, hk_surf.get_width() + 10)
        cap_h = min(22, btn.rect.height - 8)
        cap_rect = pygame.Rect(btn.rect.x + 6, btn.rect.centery - cap_h // 2, cap_w, cap_h)
        pygame.draw.rect(surface, KEYCAP_BG, cap_rect, border_radius=3)
        pygame.draw.rect(surface, BORDER_IRON if btn.enabled else (40, 36, 44), cap_rect, 1, border_radius=3)
        surface.blit(hk_surf, (cap_rect.centerx - hk_surf.get_width() // 2, cap_rect.centery - hk_surf.get_height() // 2))

        lbl_surf = fonts.small_bold.render(btn.label, True, fg)
        avail_x = cap_rect.right + 8
        avail_w = btn.rect.right - avail_x - 6
        tx = avail_x + max(0, (avail_w - lbl_surf.get_width()) // 2)
        ty = btn.rect.centery - lbl_surf.get_height() // 2
        surface.blit(lbl_surf, (tx, ty))
    else:
        lbl_surf = fonts.small_bold.render(btn.label, True, fg)
        tx = btn.rect.centerx - lbl_surf.get_width() // 2
        ty = btn.rect.centery - lbl_surf.get_height() // 2
        surface.blit(lbl_surf, (tx, ty))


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
