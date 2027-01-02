"""Manifest-driven AssetManager with procedural grimdark 3/4 top-down 2.5D placeholders.

How extensibility works:
- Every tile, prop, entity token, portrait, and cutscene is resolved by logical
  key through `assets/manifest.json`.
- If the real PNG file exists on disk, it is loaded, converted with alpha, and
  cached automatically.
- If the PNG file does not exist yet, this module procedurally generates crisp,
  moody 2.5D stonework, extruded walls, carved dungeon props, and grimdark tokens
  so the game looks atmospheric right out of the box—and dropping in real art
  later requires ZERO changes to rendering code.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pygame

from sauengard.core.data_loader import GameData


def _clamp(v: float) -> int:
    return max(0, min(255, int(v)))


def _shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return (_clamp(rgb[0] * factor), _clamp(rgb[1] * factor), _clamp(rgb[2] * factor))


class AssetManager:
    """Loads drop-in PNG assets from assets/manifest.json with grimdark 2.5D fallbacks."""

    def __init__(self, data: GameData) -> None:
        self.data = data
        self.root = data.root
        manifest_path = self.root / "assets" / "manifest.json"
        self.manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.tile_size: int = int(self.manifest.get("tile_size", 56))
        self.wall_height: int = int(self.manifest.get("wall_height", 22))

        self._surface_cache: dict[str, pygame.Surface] = {}
        self._image_cache: dict[tuple[str, int, int], pygame.Surface | None] = {}
        self._raw_png_cache: dict[str, pygame.Surface | None] = {}

    def _try_load_png(self, rel_path: str | None) -> pygame.Surface | None:
        """Load and cache a raw PNG surface from `rel_path` (returning None gracefully if missing or unreadable)."""
        if not rel_path:
            return None
        if rel_path in self._raw_png_cache:
            return self._raw_png_cache[rel_path]
        path = self.root / rel_path
        if not path.is_file():
            self._raw_png_cache[rel_path] = None
            return None
        try:
            surf = pygame.image.load(str(path))
            loaded = surf.convert_alpha() if pygame.display.get_surface() else surf
            self._raw_png_cache[rel_path] = loaded
            return loaded
        except pygame.error:
            self._raw_png_cache[rel_path] = None
            return None

    def _slice_tile_quadrant(self, png: pygame.Surface, qx: int, qy: int, target_size: int) -> pygame.Surface:
        """Extract a seamless 2x2 quadrant from a tile sheet, or scale a single-tile PNG directly."""
        w, h = png.get_size()
        if w >= target_size * 3 and h >= target_size * 3:
            hw, hh = w // 2, h // 2
            sub = png.subsurface(pygame.Rect((qx % 2) * hw, (qy % 2) * hh, hw, hh)).copy()
            return pygame.transform.smoothscale(sub, (target_size, target_size))
        return pygame.transform.smoothscale(png, (target_size, target_size))

    # -----------------------------------------------------------------------
    # Portraits & Cutscene Plates (loads real generated PNGs if present!)
    # -----------------------------------------------------------------------

    def get_artwork(self, key: str, max_w: int, max_h: int) -> pygame.Surface | None:
        """Load and aspect-fit a portrait or cutscene image by manifest key."""
        cache_key = (key, max_w, max_h)
        if cache_key in self._image_cache:
            return self._image_cache[cache_key]

        rel = self.manifest.get("portraits", {}).get(key) or self.manifest.get("cutscenes", {}).get(key)
        raw = self._try_load_png(rel)
        if raw is None:
            self._image_cache[cache_key] = None
            return None

        rw, rh = raw.get_size()
        scale = min(max_w / max(1, rw), max_h / max(1, rh))
        nw, nh = max(1, int(rw * scale)), max(1, int(rh * scale))
        fitted = pygame.transform.smoothscale(raw, (nw, nh))
        self._image_cache[cache_key] = fitted
        return fitted

    def get_item_icon(self, item_or_id: Any, target_w: int, target_h: int) -> pygame.Surface | None:
        """Load and aspect-fit a painted grimdark Diablo/Fate inventory icon (`assets/items/<id>.png`).

        Accepts either an `Item` instance or a catalog item ID string (e.g. `'FullPlate'`, `'HealingPotion'`).
        Returns a transparent RGBA surface scaled cleanly inside `(target_w, target_h)`, or `None` for
        placeholder empty-slot sentinels (`BareFists`, `NoShield`, `NoCloak`, etc.).
        """
        item_id = item_or_id if isinstance(item_or_id, str) else getattr(item_or_id, "id", "")
        if not item_id:
            return None
        w, h = max(1, int(target_w)), max(1, int(target_h))
        cache_key = (f"item_icon:{item_id}", w, h)
        if cache_key in self._image_cache:
            return self._image_cache[cache_key]

        raw = self._try_load_png(f"assets/items/{item_id}.png")
        if raw is None:
            self._image_cache[cache_key] = None
            return None

        rw, rh = raw.get_size()
        scale = min(w / max(1, rw), h / max(1, rh))
        nw, nh = max(1, int(round(rw * scale))), max(1, int(round(rh * scale)))
        fitted = pygame.transform.smoothscale(raw, (nw, nh))
        self._image_cache[cache_key] = fitted
        return fitted

    def get_ui_cursor(
        self,
        key: str = "cursor_skeleton_hand",
        size: int = 40,
    ) -> tuple[pygame.Surface, tuple[int, int]] | None:
        """Load a custom RGBA mouse cursor sprite and detect its exact top-left fingertip hotspot."""
        s = max(16, int(size))
        cache_key = (f"ui_cursor:{key}", s, s)
        cached = self._image_cache.get(cache_key)
        if cached is not None:
            surf = cached
        else:
            rel = self.manifest.get("ui", {}).get(key) or f"assets/ui/{key}.png"
            raw = self._try_load_png(rel)
            if raw is None:
                self._image_cache[cache_key] = None
                return None
            surf = pygame.transform.smoothscale(raw, (s, s))
            self._image_cache[cache_key] = surf

        # Locate the exact top-leftmost opaque pixel so clicks align dead-on with the skeletal fingertip
        best_pt = (1, 1)
        best_score = s * 4
        for py in range(s):
            for px in range(s):
                if surf.get_at((px, py)).a >= 128:
                    sc = px + py
                    if sc < best_score:
                        best_score = sc
                        best_pt = (px, py)
        return surf, best_pt

    def get_backdrop(self, biome_id: str, width: int, height: int) -> pygame.Surface | None:
        """Load and aspect-cover a grimdark biome wall backdrop with a dark atmospheric veil.

        The veil preserves the carved stonework / slimy pit texture around the dungeon
        margins while keeping foreground torchlit tiles, props, and tokens unmistakably clear.
        """
        w, h = max(1, int(width)), max(1, int(height))
        cache_key = (f"backdrop:{biome_id}", w, h)
        if cache_key in self._image_cache:
            return self._image_cache[cache_key]

        rel = self.manifest.get("backdrops", {}).get(biome_id)
        raw = self._try_load_png(rel)
        if raw is None:
            self._image_cache[cache_key] = None
            return None

        # Cover-scale and center-crop so there are never black letterbox bars
        rw, rh = raw.get_size()
        scale = max(w / max(1, rw), h / max(1, rh))
        sw, sh = max(w, int(math.ceil(rw * scale))), max(h, int(math.ceil(rh * scale)))
        scaled = pygame.transform.smoothscale(raw, (sw, sh))
        crop_x = (sw - w) // 2
        crop_y = (sh - h) // 2
        surf = pygame.Surface((w, h))
        surf.blit(scaled, (0, 0), (crop_x, crop_y, w, h))

        # Apply subtle biome-tinted dark veil so masonry/slime texture frames the void cleanly
        pal = self.data.biomes_data["biomes"].get(biome_id, {}).get("palette", {})
        bg_rgb = tuple(pal.get("bg", (9, 8, 12)))
        veil = pygame.Surface((w, h), pygame.SRCALPHA)
        veil.fill((bg_rgb[0], bg_rgb[1], bg_rgb[2], 168))
        surf.blit(veil, (0, 0))

        self._image_cache[cache_key] = surf
        return surf

    def get_scene_backdrop(
        self,
        scene_id: str,
        width: int,
        height: int,
        *,
        biome_tint: str = "",
    ) -> pygame.Surface | None:
        """Load and aspect-cover a full-richness painted scene backdrop (e.g. Campfire Diorama) without dark veil.

        Optional `biome_tint` applies a gentle multiplicative/additive stone grade so deep sanctum
        sub-biomes (`deaf_one_sanctum`, `long_hallway`, `shattered_depths`, `pit`) faithfully echo
        their exact floor stone hue from `biomes.json`.
        """
        w, h = max(1, int(width)), max(1, int(height))
        cache_key = (f"scene_backdrop:{scene_id}:{biome_tint}", w, h)
        if cache_key in self._image_cache:
            return self._image_cache[cache_key]

        rel = self.manifest.get("backdrops", {}).get(scene_id)
        raw = self._try_load_png(rel)
        if raw is None:
            self._image_cache[cache_key] = None
            return None

        rw, rh = raw.get_size()
        scale = max(w / max(1, rw), h / max(1, rh))
        sw, sh = max(w, int(math.ceil(rw * scale))), max(h, int(math.ceil(rh * scale)))
        scaled = pygame.transform.smoothscale(raw, (sw, sh))
        crop_x = (sw - w) // 2
        crop_y = (sh - h) // 2
        surf = pygame.Surface((w, h))
        surf.blit(scaled, (0, 0), (crop_x, crop_y, w, h))

        # Subtle stone hue grading for deep sanctum variants sharing the granite/obsidian architecture
        _TINTS: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
            "granite_sanctums": ((244, 228, 246), (10, 4, 10)),
            "long_hallway": ((255, 224, 224), (16, 4, 5)),
            "deaf_one_sanctum": ((222, 214, 255), (8, 5, 22)),
            "shattered_depths": ((248, 218, 236), (14, 4, 12)),
            "pit": ((226, 242, 206), (6, 12, 4)),
        }
        if biome_tint in _TINTS:
            mul_col, add_col = _TINTS[biome_tint]
            surf.fill(mul_col, special_flags=pygame.BLEND_RGB_MULT)
            surf.fill(add_col, special_flags=pygame.BLEND_RGB_ADD)

        self._image_cache[cache_key] = surf
        return surf

    def get_camp_seated_hero(self, player: Any, size: int = 136) -> pygame.Surface | None:
        """Load the bespoke seated/reclining campfire sprite matching the hero's build and equipped armor tier."""
        sz = max(32, int(size))
        app = getattr(player, "appearance", {}) or {}
        build = str(app.get("build", "")).lower()
        portrait = str(app.get("portrait", "")).lower()
        is_female = ("valkyrie" in build) or ("female" in build) or ("valkyrie" in portrait)
        gender = "female" if is_female else "male"

        armor_id = str(getattr(getattr(player, "armor", None), "id", "") or "").lower()
        if "fullplate" in armor_id or "full_plate" in armor_id:
            tier = "full_plate"
        elif "halfplate" in armor_id or "half_plate" in armor_id:
            tier = "half_plate"
        elif "scale" in armor_id or "chain" in armor_id:
            tier = "scale"
        elif "studded" in armor_id:
            tier = "studded"
        elif "padded" in armor_id:
            tier = "padded"
        else:
            tier = "leather"

        rel = f"assets/sprites/camp/hero_{gender}_{tier}.png"
        cache_key = (f"camp_seated:{rel}", sz, sz)
        if cache_key in self._image_cache:
            return self._image_cache[cache_key]

        raw = self._try_load_png(rel)
        if raw is None:
            self._image_cache[cache_key] = None
            return None
        surf = pygame.transform.smoothscale(raw, (sz, sz)).convert_alpha()
        self._image_cache[cache_key] = surf
        return surf

    def get_camp_seated_ally(self, ally_id: str, size: int = 128) -> pygame.Surface | None:
        """Load the bespoke seated/reclining campfire sprite for an active companion (`torbron`, `magnus`, `sikira`, `vozzbozz`)."""
        sz = max(32, int(size))
        aid = str(ally_id).lower().strip()
        rel = f"assets/sprites/camp/ally_{aid}.png"
        cache_key = (f"camp_seated:{rel}", sz, sz)
        if cache_key in self._image_cache:
            return self._image_cache[cache_key]

        raw = self._try_load_png(rel)
        if raw is None:
            self._image_cache[cache_key] = None
            return None
        surf = pygame.transform.smoothscale(raw, (sz, sz)).convert_alpha()
        self._image_cache[cache_key] = surf
        return surf

    # -----------------------------------------------------------------------
    # Navigable Town Assets (Extensible via manifest["town"])
    # -----------------------------------------------------------------------

    def get_town_tile(self, tile_key: str, *, tx: int = 0, ty: int = 0) -> pygame.Surface:
        """Load a seamless town ground tile (cobblestone, moss, plaza stone) with fallback."""
        cache_key = f"town_tile:{tile_key}:seamless"
        if cache_key in self._surface_cache:
            return self._surface_cache[cache_key]

        ts = self.tile_size
        rel = self.manifest.get("town", {}).get(tile_key)
        raw = self._try_load_png(rel)
        if raw is not None:
            # Keep the native seamless wrap intact (never flip individual tiles, which creates grid seams!)
            surf = pygame.transform.smoothscale(raw, (ts, ts)).convert()
            self._surface_cache[cache_key] = surf
            return surf

        surf = pygame.Surface((ts, ts))
        base = (52, 48, 44) if "cobble" in tile_key else (28, 36, 26)
        surf.fill(base)
        self._surface_cache[cache_key] = surf
        return surf

    def get_town_tile_scaled(self, tile_key: str, size_px: int) -> pygame.Surface:
        """Load a seamless town ground texture scaled to `size_px x size_px` for continuous ground baking."""
        sz = max(16, int(size_px))
        cache_key = f"town_tile_scaled:{tile_key}:{sz}"
        if cache_key in self._surface_cache:
            return self._surface_cache[cache_key]
        rel = self.manifest.get("town", {}).get(tile_key)
        raw = self._try_load_png(rel)
        if raw is not None:
            surf = (
                raw.convert()
                if raw.get_size() == (sz, sz)
                else pygame.transform.smoothscale(raw, (sz, sz)).convert()
            )
            self._surface_cache[cache_key] = surf
            return surf
        base = self.get_town_tile(tile_key)
        surf = pygame.transform.smoothscale(base, (sz, sz)).convert()
        self._surface_cache[cache_key] = surf
        return surf

    def get_town_sprite(
        self,
        sprite_key: str,
        target_w: int,
        target_h: int,
        *,
        flip_x: bool = False,
    ) -> pygame.Surface | None:
        """Load and aspect-fit a town building, NPC, or exterior prop sprite by manifest key."""
        w, h = max(1, int(target_w)), max(1, int(target_h))
        cache_key = (f"town_sprite:{sprite_key}:{'L' if flip_x else 'R'}", w, h)
        if cache_key in self._image_cache:
            return self._image_cache[cache_key]

        rel = self.manifest.get("town", {}).get(sprite_key)
        raw = self._try_load_png(rel)
        if raw is None:
            self._image_cache[cache_key] = None
            return None

        rw, rh = raw.get_size()
        scale = min(w / max(1, rw), h / max(1, rh))
        nw, nh = max(1, int(round(rw * scale))), max(1, int(round(rh * scale)))
        fitted = pygame.transform.smoothscale(raw, (nw, nh))
        if flip_x:
            fitted = pygame.transform.flip(fitted, True, False)
        self._image_cache[cache_key] = fitted
        return fitted

    def get_town_sprite_raw(self, sprite_key: str) -> pygame.Surface | None:
        """Return the cached unscaled source PNG for a town NPC, patron, or critter sprite."""
        rel = self.manifest.get("town", {}).get(sprite_key)
        return self._try_load_png(rel)

    # -----------------------------------------------------------------------
    # 3/4 Top-Down 2.5D Tiles (Floors + Tall Extruded Masonry Walls)
    # -----------------------------------------------------------------------

    # Per-biome floor stage calibration: (brightness_gain, contrast_keep).
    # Gently pulls noisy floor speculars back into the disciplined Diablo-I foreground-supporting
    # stage (~39-44 luminance) so standing characters, monsters, loot, and walls read with crisp depth.
    FLOOR_STAGE_CALIBRATION: dict[str, tuple[float, float]] = {
        "catacombs": (0.78, 0.84),
        "dwarf_tunnels": (0.88, 0.90),
        "deep_realms": (0.74, 0.68),
        "granite_sanctums": (0.84, 0.88),
        "long_hallway": (0.85, 0.88),
        "deaf_one_sanctum": (0.84, 0.86),
        "shattered_depths": (0.84, 0.86),
        "pit": (0.78, 0.76),
    }

    def _calibrate_floor_stage(self, png: pygame.Surface, biome_id: str) -> pygame.Surface:
        """Calibrate a full floor tile sheet once per biome (zero quadrant seams) for figure-ground pop."""
        sheet_key = f"tile_sheet:{biome_id}:floor_cal"
        cached = self._surface_cache.get(sheet_key)
        if cached is not None:
            return cached

        gain, contrast = self.FLOOR_STAGE_CALIBRATION.get(biome_id, (0.84, 0.86))
        # Downscale first to 2x tile_size so calibration operates on a compact sheet (e.g. 112x112) in <3ms
        sheet_sz = max(32, self.tile_size * 2)
        cal = pygame.transform.smoothscale(png, (sheet_sz, sheet_sz)).convert()
        w, h = cal.get_size()

        # Sample full-sheet mean RGB so all four 2x2 quadrants share the exact same anchor (zero tile seams)
        sr = sg = sb = cnt = 0
        for y in range(0, h, 2):
            for x in range(0, w, 2):
                c = cal.get_at((x, y))
                sr += c.r
                sg += c.g
                sb += c.b
                cnt += 1
        mr = sr / max(1, cnt)
        mg = sg / max(1, cnt)
        mb = sb / max(1, cnt)

        # Precompute 256-entry LUTs per channel for fast exact pixel mapping
        lut_r = [max(0, min(255, int(round((mr + (v - mr) * contrast) * gain)))) for v in range(256)]
        lut_g = [max(0, min(255, int(round((mg + (v - mg) * contrast) * gain)))) for v in range(256)]
        lut_b = [max(0, min(255, int(round((mb + (v - mb) * contrast) * gain)))) for v in range(256)]

        px_arr = pygame.PixelArray(cal)
        for y in range(h):
            for x in range(w):
                r, g, b, _ = cal.unmap_rgb(px_arr[x, y])
                px_arr[x, y] = (lut_r[r], lut_g[g], lut_b[b])
        del px_arr

        self._surface_cache[sheet_key] = cal
        return cal

    # Optional per-depth seamless stone color-grading variants (e.g. Level 1 Telengard homage).
    # Each entry maps variant_id -> dict of floor/wall luminance-preserving duotone grading params
    # plus matching wall_top and wall_trim RGB colors for 2.5D bevels and cornice highlights.
    TILE_STYLE_VARIANTS: dict[str, dict[str, Any]] = {
        "telengard_l1": {
            # Option C — Ironstone / Terracotta-Brown (classic 1982 C64 Telengard Level 1 homage)
            "floor_mult": (1.34, 0.86, 0.58),
            "floor_contrast": 0.84,
            "floor_gain": 0.78,
            "wall_mult": (1.42, 0.90, 0.60),
            "wall_contrast": 0.96,
            "wall_gain": 1.04,
            "wall_top": (40, 24, 18),
            "wall_trim": (118, 78, 56),
        },
    }

    def _grade_stone_sheet(
        self,
        png: pygame.Surface,
        sheet_key: str,
        *,
        mult_rgb: tuple[float, float, float],
        contrast: float,
        gain: float,
    ) -> pygame.Surface:
        """Apply a seamless luminance-preserving stone tint across a full 2x2 tile sheet once.

        Deep mortar cracks stay dark charcoal-umber (never muddy or flat orange) while carved
        stone faces shift cleanly into the target warm ironstone/umber register.
        """
        cached = self._surface_cache.get(sheet_key)
        if cached is not None:
            return cached

        sheet_sz = max(32, self.tile_size * 2)
        out = pygame.transform.smoothscale(png, (sheet_sz, sheet_sz)).convert()
        w, h = out.get_size()
        sr = sg = sb = cnt = 0
        for y in range(0, h, 2):
            for x in range(0, w, 2):
                c = out.get_at((x, y))
                sr += c.r
                sg += c.g
                sb += c.b
                cnt += 1
        mr = sr / max(1, cnt)
        mg = sg / max(1, cnt)
        mb = sb / max(1, cnt)
        mlum = 0.299 * mr + 0.587 * mg + 0.114 * mb
        rm, gm, bm = mult_rgb

        px_arr = pygame.PixelArray(out)
        for y in range(h):
            for x in range(w):
                r, g, b, _ = out.unmap_rgb(px_arr[x, y])
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                adj = max(0.0, (mlum + (lum - mlum) * contrast) * gain)
                mortar_t = max(0.0, min(1.0, (adj - 14.0) / 36.0))
                eff_r = 1.0 + (rm - 1.0) * (0.45 + 0.55 * mortar_t)
                eff_g = 1.0 + (gm - 1.0) * (0.45 + 0.55 * mortar_t)
                eff_b = 1.0 + (bm - 1.0) * (0.45 + 0.55 * mortar_t)
                nr = max(0, min(255, int(round(adj * eff_r))))
                ng = max(0, min(255, int(round(adj * eff_g))))
                nb = max(0, min(255, int(round(adj * eff_b))))
                px_arr[x, y] = (nr, ng, nb)
        del px_arr

        self._surface_cache[sheet_key] = out
        return out

    def get_floor_tile(
        self,
        biome_id: str,
        variant: int = 0,
        *,
        tx: int | None = None,
        ty: int | None = None,
        style_variant: str = "",
    ) -> pygame.Surface:
        """Return a seamless floor tile surface (calibrated PNG sheet quadrant or procedural stone)."""
        qx = (tx % 2) if tx is not None else (variant % 2)
        qy = (ty % 2) if ty is not None else ((variant // 2) % 2)
        vcfg = self.TILE_STYLE_VARIANTS.get(style_variant) if style_variant else None
        vtag = f":{style_variant}" if vcfg is not None else ""
        key = f"tile:{biome_id}{vtag}:floor:{qx}:{qy}"
        if key in self._surface_cache:
            return self._surface_cache[key]

        ts = self.tile_size
        png = self._try_load_png(self.manifest.get("tiles", {}).get(f"{biome_id}.floor"))
        if png is not None:
            if vcfg is not None:
                cal_sheet = self._grade_stone_sheet(
                    png,
                    f"tile_sheet:{biome_id}:{style_variant}:floor",
                    mult_rgb=vcfg["floor_mult"],
                    contrast=vcfg["floor_contrast"],
                    gain=vcfg["floor_gain"],
                )
            else:
                cal_sheet = self._calibrate_floor_stage(png, biome_id)
            surf = self._slice_tile_quadrant(cal_sheet, qx, qy, ts)
            self._surface_cache[key] = surf
            return surf

        pal = self.data.biomes_data["biomes"][biome_id]["palette"]
        base = tuple(pal["floor"] if (qx + qy) % 2 == 0 else pal["floor_alt"])
        surf = pygame.Surface((ts, ts))
        surf.fill(base)

        # Mortar grid lines + weathered stone seams for tactile grimdark floor
        mortar = _shade(base, 0.65)
        hi = _shade(base, 1.16)
        pygame.draw.rect(surf, mortar, (0, 0, ts, ts), 1)
        mid = ts // 2
        pygame.draw.line(surf, mortar, (0, mid), (ts, mid), 1)
        seam_x = (ts // 3) if (qx + qy) % 2 == 0 else (2 * ts // 3)
        pygame.draw.line(surf, mortar, (seam_x, 0), (seam_x, mid), 1)
        pygame.draw.line(surf, mortar, (ts - seam_x, mid), (ts - seam_x, ts), 1)
        # Subtle bevel highlight on top-left stone edge
        pygame.draw.line(surf, hi, (1, 1), (ts - 2, 1), 1)
        # Tiny dark crack
        pygame.draw.line(surf, _shade(base, 0.45), (mid - 4, mid + 5), (mid + 3, mid + 11), 1)

        self._surface_cache[key] = surf
        return surf

    def get_wall_tile(
        self,
        biome_id: str,
        has_floor_below: bool,
        *,
        tx: int | None = None,
        ty: int | None = None,
        style_variant: str = "",
    ) -> pygame.Surface:
        """Return a 3/4 top-down 2.5D extruded wall surface.

        When `has_floor_below` is True, composites a darkened stone wall cap over a
        brighter south-facing vertical masonry face with a carved cornice ledge and
        base contact shadow—creating true claustrophobic 2.5D depth from real wall art.
        """
        qx = (tx % 2) if tx is not None else 0
        qy = (ty % 2) if ty is not None else 0
        vcfg = self.TILE_STYLE_VARIANTS.get(style_variant) if style_variant else None
        vtag = f":{style_variant}" if vcfg is not None else ""
        key = f"tile:{biome_id}{vtag}:wall:{int(has_floor_below)}:{qx}:{qy}"
        if key in self._surface_cache:
            return self._surface_cache[key]

        ts = self.tile_size
        wh = self.wall_height
        pal = self.data.biomes_data["biomes"][biome_id]["palette"]
        w_top = tuple(vcfg["wall_top"]) if vcfg is not None else tuple(pal["wall_top"])
        w_face = tuple(pal["wall_face"])
        w_trim = tuple(vcfg["wall_trim"]) if vcfg is not None else tuple(pal["wall_trim"])

        png = self._try_load_png(self.manifest.get("tiles", {}).get(f"{biome_id}.wall"))
        if png is not None:
            if vcfg is not None:
                graded_wall = self._grade_stone_sheet(
                    png,
                    f"tile_sheet:{biome_id}:{style_variant}:wall",
                    mult_rgb=vcfg["wall_mult"],
                    contrast=vcfg["wall_contrast"],
                    gain=vcfg["wall_gain"],
                )
                raw_tile = self._slice_tile_quadrant(graded_wall, qx, qy, ts).convert()
            else:
                raw_tile = self._slice_tile_quadrant(png, qx, qy, ts).convert()
            # Dark recessed wall-top cap mass so solid rock separates cleanly from corridors
            cap = raw_tile.copy()
            cap_tint = pygame.Surface((ts, ts), pygame.SRCALPHA)
            cap_tint.fill((w_top[0] // 2, w_top[1] // 2, w_top[2] // 2, 168))
            cap.blit(cap_tint, (0, 0))

            if not has_floor_below:
                self._surface_cache[key] = cap
                return cap

            # Extruded 3/4 south-facing vertical masonry wall face
            face_top = ts - wh
            surf = cap
            # Sample clean masonry courses from the wall texture for the vertical front face
            face_src_y = (ts - wh) // 2
            surf.blit(raw_tile, (0, face_top), pygame.Rect(0, face_src_y, ts, wh))

            # Subtle vertical ambient-occlusion gradient at base where wall meets floor
            ao = pygame.Surface((ts, wh), pygame.SRCALPHA)
            pygame.draw.rect(ao, (0, 0, 0, 48), (0, 0, ts, 3))          # Lip undercut
            pygame.draw.rect(ao, (0, 0, 0, 55), (0, wh - 5, ts, 3))     # Lower grime
            pygame.draw.rect(ao, (0, 0, 0, 140), (0, wh - 2, ts, 2))    # Contact shadow
            surf.blit(ao, (0, face_top))

            # Carved cornice ridge highlight separating roof cap from vertical masonry face
            ridge = _shade(w_trim, 1.25)
            pygame.draw.line(surf, _shade(w_top, 0.5), (0, face_top - 1), (ts, face_top - 1), 1)
            pygame.draw.line(surf, ridge, (0, face_top), (ts, face_top), 2)

            self._surface_cache[key] = surf
            return surf

        surf = pygame.Surface((ts, ts))
        surf.fill(w_top)

        # Subtle dark stone cap texture
        pygame.draw.rect(surf, _shade(w_top, 0.72), (0, 0, ts, ts), 1)

        if has_floor_below:
            # Extruded 3/4 south-facing stone masonry wall
            face_top = ts - wh
            pygame.draw.rect(surf, w_face, (0, face_top, ts, wh))
            # Top ridge highlight separating roof cap from vertical masonry
            pygame.draw.line(surf, w_trim, (0, face_top), (ts, face_top), 2)
            # Horizontal & staggered vertical stone courses
            course_y = face_top + wh // 2
            dark_line = _shade(w_face, 0.50)
            pygame.draw.line(surf, dark_line, (0, course_y), (ts, course_y), 1)
            pygame.draw.line(surf, dark_line, (ts // 3, face_top + 1), (ts // 3, course_y), 1)
            pygame.draw.line(surf, dark_line, (2 * ts // 3, course_y), (2 * ts // 3, ts - 1), 1)
            # Dark base shadow where wall meets floor
            pygame.draw.line(surf, _shade(w_face, 0.35), (0, ts - 1), (ts, ts - 1), 2)
        else:
            # Deep interior wall mass — subtle inner frame so wall edges stay legible
            pygame.draw.rect(surf, _shade(w_top, 1.15), (3, 3, ts - 6, ts - 6), 1)

        self._surface_cache[key] = surf
        return surf

    # -----------------------------------------------------------------------
    # Dungeon Props (Altars, Thrones, Fountains, Chests, Stairs, Pits, etc.)
    # -----------------------------------------------------------------------

    def get_prop(self, prop_id: str) -> pygame.Surface:
        """Return a transparent 2.5D prop surface for a dungeon landmark."""
        key = f"prop:{prop_id}"
        if key in self._surface_cache:
            return self._surface_cache[key]

        ts = self.tile_size
        png = self._try_load_png(self.manifest.get("props", {}).get(prop_id))
        if png is not None:
            surf = pygame.transform.smoothscale(png, (ts, ts))
            self._surface_cache[key] = surf
            return surf

        surf = pygame.Surface((ts, ts), pygame.SRCALPHA)
        cx, cy = ts // 2, ts // 2

        if prop_id == "staircase":
            # Open stone stairs ascending
            pygame.draw.rect(surf, (80, 75, 85), (10, 10, ts - 20, ts - 20), border_radius=4)
            for i in range(4):
                y = 14 + i * 7
                pygame.draw.line(surf, (130, 125, 138), (13, y), (ts - 14, y), 2)
            pygame.draw.rect(surf, (160, 145, 110), (10, 10, ts - 20, ts - 20), 2, border_radius=4)

        elif prop_id == "staircase_barred":
            # Barred & chained stone archway doors
            pygame.draw.rect(surf, (64, 46, 32), (10, 10, ts - 20, ts - 20), border_radius=4)
            pygame.draw.line(surf, (112, 84, 54), (10, cy), (ts - 10, cy), 4)
            pygame.draw.line(surf, (150, 152, 160), (12, 14), (ts - 12, ts - 14), 2)
            pygame.draw.line(surf, (150, 152, 160), (ts - 12, 14), (12, ts - 14), 2)
            pygame.draw.rect(surf, (132, 110, 92), (cx - 4, cy - 3, 8, 9), border_radius=2)
            pygame.draw.rect(surf, (96, 94, 102), (10, 10, ts - 20, ts - 20), 2, border_radius=4)

        elif prop_id == "exit":
            # Dark descending spiral abyss with ominous cold rim
            pygame.draw.circle(surf, (10, 10, 14), (cx, cy), ts // 3)
            pygame.draw.circle(surf, (125, 165, 185), (cx, cy), ts // 3, 2)
            for i in range(3):
                r = ts // 3 - 4 - i * 4
                pygame.draw.arc(surf, (95, 115, 130), (cx - r, cy - r, r * 2, r * 2), 0.3 + i, 3.8 + i, 2)

        elif prop_id == "treasure_chest":
            # Iron-bound grim wooden chest
            pygame.draw.rect(surf, (92, 58, 30), (12, 18, ts - 24, ts - 30), border_radius=3)
            pygame.draw.rect(surf, (140, 92, 46), (12, 18, ts - 24, 9), border_radius=2)
            pygame.draw.rect(surf, (185, 155, 75), (12, 18, ts - 24, ts - 30), 2, border_radius=3)
            pygame.draw.rect(surf, (220, 190, 95), (cx - 3, cy - 1, 6, 7))

        elif prop_id == "quantum_treasure_chest":
            # Crackling violet-silver arcane chest
            pygame.draw.circle(surf, (125, 70, 215, 75), (cx, cy), ts // 2 - 4)
            pygame.draw.rect(surf, (46, 36, 68), (12, 18, ts - 24, ts - 30), border_radius=3)
            pygame.draw.rect(surf, (150, 110, 245), (12, 18, ts - 24, ts - 30), 2, border_radius=3)
            pygame.draw.circle(surf, (195, 165, 255), (cx, cy + 2), 4)

        elif prop_id == "altar":
            # Blood-stained obsidian altar slab
            pygame.draw.rect(surf, (38, 34, 42), (9, 15, ts - 18, ts - 26), border_radius=2)
            pygame.draw.rect(surf, (95, 86, 102), (9, 15, ts - 18, ts - 26), 2, border_radius=2)
            pygame.draw.ellipse(surf, (155, 24, 32), (cx - 8, cy - 4, 16, 10))
            pygame.draw.circle(surf, (235, 195, 90), (14, 19), 2)
            pygame.draw.circle(surf, (235, 195, 90), (ts - 15, 19), 2)

        elif prop_id == "throne":
            # High-backed carved stone throne with dull crimson cushion
            pygame.draw.rect(surf, (78, 72, 82), (14, 8, ts - 28, ts - 16), border_radius=2)
            pygame.draw.rect(surf, (125, 32, 42), (18, 22, ts - 36, ts - 34))
            pygame.draw.rect(surf, (185, 155, 85), (14, 8, ts - 28, ts - 16), 2, border_radius=2)

        elif prop_id == "fountain":
            # Cracked stone basin with shimmering eerie water
            pygame.draw.circle(surf, (82, 82, 90), (cx, cy), ts // 3 + 2)
            pygame.draw.circle(surf, (58, 125, 155), (cx, cy), ts // 3 - 3)
            pygame.draw.circle(surf, (130, 210, 235), (cx - 3, cy - 3), 4)

        elif prop_id == "pit":
            # Jagged black chasm opening
            pts = [(12, 16), (cx, 10), (ts - 12, 18), (ts - 10, ts - 15), (cx + 3, ts - 10), (14, ts - 16)]
            pygame.draw.polygon(surf, (6, 8, 6), pts)
            pygame.draw.polygon(surf, (96, 98, 68), pts, 2)

        elif prop_id == "elevator":
            # Rusted iron cage shaft
            pygame.draw.rect(surf, (65, 52, 44), (11, 11, ts - 22, ts - 22), 3)
            for x in range(17, ts - 14, 7):
                pygame.draw.line(surf, (118, 92, 74), (x, 12), (x, ts - 13), 2)

        elif prop_id == "teleporter":
            # Concentric Quantum Wyrdness rings
            pygame.draw.circle(surf, (95, 220, 215, 70), (cx, cy), ts // 3 + 2)
            pygame.draw.circle(surf, (110, 245, 235), (cx, cy), ts // 3, 2)
            pygame.draw.circle(surf, (185, 125, 255), (cx, cy), ts // 5, 2)

        elif prop_id == "shadow_unknown":
            # Soft, natural cast-shadow darkness hanging over a section of the floor texture
            # (pronounced ominous floor-shadow blotch — lets stone faintly breathe at edges, zero igloo/arch outline!)
            offsets = (
                (0, 2, 25, 20, 68),
                (-2, 1, 21, 17, 94),
                (3, 3, 19, 15, 106),
                (-1, 2, 15, 12, 134),
                (1, 3, 11, 9, 158),
                (0, 2, 7, 6, 176),
            )
            for ox, oy, rx, ry, alpha in offsets:
                pygame.draw.ellipse(surf, (2, 1, 4, alpha), (cx + ox - rx, cy + oy - ry, rx * 2, ry * 2))

        elif prop_id.startswith("encounter_"):
            # Use the exact same eerie misty shadow as every other unidentified presence in the dungeon (no bullseye!)
            sh = self.get_prop("shadow_unknown")
            self._surface_cache[key] = sh
            return sh

        else:
            # Generic arcane rune marker
            pygame.draw.circle(surf, (165, 130, 210, 110), (cx, cy), ts // 4)
            pygame.draw.circle(surf, (215, 185, 250), (cx, cy), ts // 4, 2)

        self._surface_cache[key] = surf
        return surf

    # -----------------------------------------------------------------------
    # Entity Tokens (Player, OSR Guardians, Bosses, Allies)
    # -----------------------------------------------------------------------

    def get_entity(self, entity_id: str, label: str = "") -> pygame.Surface:
        """Return a 2.5D character/monster token with ground drop-shadow."""
        key = f"entity:{entity_id}:{label}"
        if key in self._surface_cache:
            return self._surface_cache[key]

        ts = self.tile_size
        png = self._try_load_png(self.manifest.get("entities", {}).get(entity_id))
        if png is not None:
            surf = pygame.transform.smoothscale(png, (ts, ts))
            self._surface_cache[key] = surf
            return surf

        surf = pygame.Surface((ts, ts), pygame.SRCALPHA)
        cx, cy = ts // 2, ts // 2
        # Soft ground shadow
        pygame.draw.ellipse(surf, (0, 0, 0, 140), (cx - 15, cy + 8, 30, 12))

        if entity_id == "player":
            # Cloaked grim warrior silhouette with steel glint & warm lantern core
            pygame.draw.polygon(surf, (58, 66, 84), [(cx, cy - 18), (cx - 14, cy + 12), (cx + 14, cy + 12)])
            pygame.draw.circle(surf, (205, 195, 175), (cx, cy - 12), 7)
            pygame.draw.polygon(surf, (180, 190, 210), [(cx, cy - 18), (cx - 14, cy + 12), (cx + 14, cy + 12)], 2)
            # Blade glint
            pygame.draw.line(surf, (220, 230, 245), (cx + 10, cy + 6), (cx + 17, cy - 12), 2)
        elif entity_id == "boss":
            # Towering crimson-crowned horror silhouette
            pygame.draw.polygon(surf, (85, 18, 28), [(cx, cy - 22), (cx - 18, cy + 14), (cx + 18, cy + 14)])
            pygame.draw.polygon(surf, (220, 65, 75), [(cx, cy - 22), (cx - 18, cy + 14), (cx + 18, cy + 14)], 2)
            # Glowing eyes
            pygame.draw.circle(surf, (255, 225, 110), (cx - 5, cy - 7), 2)
            pygame.draw.circle(surf, (255, 225, 110), (cx + 5, cy - 7), 2)
        elif entity_id == "guardian":
            # Ominous shadowy OSR lair guardian with glowing red eyes
            pygame.draw.circle(surf, (35, 20, 26), (cx, cy - 2), 14)
            pygame.draw.circle(surf, (175, 48, 56), (cx, cy - 2), 14, 2)
            pygame.draw.circle(surf, (255, 70, 60), (cx - 5, cy - 4), 2)
            pygame.draw.circle(surf, (255, 70, 60), (cx + 5, cy - 4), 2)
        else:
            # Ally token with distinct grimdark color accent
            ally_colors = {
                "ally.sikira": (165, 55, 85),
                "ally.torbron": (150, 115, 65),
                "ally.magnus": (105, 125, 155),
                "ally.vozzbozz": (135, 85, 195),
            }
            col = ally_colors.get(entity_id, (130, 140, 150))
            pygame.draw.circle(surf, _shade(col, 0.55), (cx, cy - 2), 12)
            pygame.draw.circle(surf, col, (cx, cy - 2), 12, 2)

        self._surface_cache[key] = surf
        return surf

    # Dungeon map height multipliers for the v2 pre-rendered 3D hero sprites
    # Proportionately bold 2.5D presence while preserving exact +10% male-over-female height ratio
    PLAYER_HEIGHT_SCALE: dict[str, float] = {
        "valkyrie": 1.32,
        "warrior": 1.45,
    }

    def get_player_sprite(
        self,
        player: Any,
        *,
        size: int | None = None,
        flip_x: bool = False,
        direction: str | None = None,
        walk_frame: int = 0,
        idle_frame: int = 0,
        combat_pose: str = "",
    ) -> pygame.Surface:
        """Return a cached pre-rendered 3D Diablo-1 player token matching appearance, gear, facing, walk, idle & combat poses."""
        from sauengard.gfx.paperdoll import (
            HERO_PORTRAITS,
            IDLE_BREATH_FRAMES,
            WALK_CYCLE_FRAMES,
            render_player_paperdoll,
        )

        app = getattr(player, "appearance", None) or {}
        portrait_id = app.get("portrait", "warrior_grim")
        build = app.get("build", "warrior")
        if portrait_id in HERO_PORTRAITS:
            build = HERO_PORTRAITS[portrait_id][1]

        if size is not None:
            target = int(size)
        else:
            p_scale = self.PLAYER_HEIGHT_SCALE.get(build, 1.21)
            target = max(1, int(round(self.tile_size * p_scale)))

        arm_id = getattr(getattr(player, "armor", None), "id", "PaddedArmor")
        wpn_id = getattr(getattr(player, "wielded_weapon", None), "id", "ShortSword")
        shd_id = getattr(getattr(player, "shield", None), "id", "NoShield")
        bts_id = getattr(getattr(player, "boots", None), "id", "LeatherBoots")
        clk_id = getattr(getattr(player, "cloak", None), "id", "CanvasCloak")
        eff_dir = (direction or ("sw" if flip_x else "se")).lower()
        cpose = (combat_pose or "").strip()
        wf = 0 if cpose else ((((int(walk_frame) - 1) % WALK_CYCLE_FRAMES) + 1) if int(walk_frame) > 0 else 0)
        idf = (
            0
            if (cpose or wf > 0)
            else ((((int(idle_frame) - 1) % IDLE_BREATH_FRAMES) + 1) if int(idle_frame) > 0 else 0)
        )

        key = (
            f"player_3d:{target}:{eff_dir}:wf{wf}:if{idf}:cp{cpose}:{portrait_id}:{build}:"
            f"{app.get('hair_style','short')}:{app.get('hair_color','raven')}:"
            f"{app.get('cloak_color','crimson')}:{arm_id}:{wpn_id}:{shd_id}:{bts_id}:{clk_id}"
        )
        cached = self._surface_cache.get(key)
        if cached is not None:
            return cached

        surf = render_player_paperdoll(
            app,
            armor_id=arm_id,
            weapon_id=wpn_id,
            shield_id=shd_id,
            boots_id=bts_id,
            cloak_id=clk_id,
            size=target,
            flip_x=flip_x,
            direction=eff_dir,
            walk_frame=wf,
            idle_frame=idf,
            combat_pose=cpose,
            root=self.root,
        )
        self._surface_cache[key] = surf
        return surf

    def get_ally_sprite(
        self,
        ally_id: str,
        *,
        size: int | None = None,
        flip_x: bool = False,
        direction: str | None = None,
        walk_frame: int = 0,
        combat_pose: str = "",
    ) -> pygame.Surface:
        """Return a cached aspect-scaled, articulated 8-way 3D companion sprite with walking & combat poses.

        Loads high-res 192x192 directional PNGs (`assets/sprites/companions/<id>[_<dir>].png`) so
        Magnus, Tor'Bron, Si'Kira, and Vozzbozz turn their backs when walking North up hallways,
        show true side profiles when walking East/West, and face enemies cleanly in combat.
        """
        from sauengard.gfx.ally_anim import ALLY_WALK_FRAMES, render_ally_sprite, resolve_ally_base_dir_and_flip

        aid = (ally_id or "").strip().lower()
        ts = int(size or self.tile_size)
        base_dir, eff_flip = resolve_ally_base_dir_and_flip(direction, flip_x)
        cpose = (combat_pose or "").strip()
        wf = 0 if cpose else ((((int(walk_frame) - 1) % ALLY_WALK_FRAMES) + 1) if int(walk_frame) > 0 else 0)
        key = f"ally_3d:{aid}:{ts}:{base_dir}:{int(eff_flip)}:wf{wf}:cp{cpose}"
        cached = self._surface_cache.get(key)
        if cached is not None:
            return cached

        raw: pygame.Surface | None = None
        if base_dir != "se":
            raw = self._try_load_png(f"assets/sprites/companions/{aid}_{base_dir}.png")
        if raw is None:
            rel = self.manifest.get("entities", {}).get(f"ally.{aid}")
            raw = self._try_load_png(rel)
        if raw is None:
            raw = self.get_entity(f"ally.{aid}")

        surf = render_ally_sprite(
            raw,
            aid,
            tile_size=ts,
            flip_x=eff_flip,
            base_dir=base_dir,
            walk_frame=wf,
            combat_pose=cpose,
        )
        self._surface_cache[key] = surf
        return surf

    # Per-portrait HUD bust framing `(cx_frac, cy_frac, side_frac_of_width)` and exposure polish `(gamma, gain, lift)`
    # Fixes very dark male warrior portraits (`hero_warrior_grim` / `hero_warrior_hooded`, raw lum ~28/255)
    # and tightens waist-wide portraits so every face reads crisply in the 44x44 Hero Sheet frame!
    _HERO_PORTRAIT_TUNING: dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]] = {
        "portrait.hero_warrior_grim": ((0.47, 0.34, 0.66), (0.82, 1.09, 4.0)),
        "portrait.hero_warrior_hooded": ((0.47, 0.37, 0.68), (0.80, 1.10, 5.0)),
        "portrait.hero_warrior_veteran": ((0.50, 0.31, 0.84), (0.92, 1.04, 2.0)),
        "portrait.hero_valkyrie_raven": ((0.50, 0.24, 0.68), (0.80, 1.08, 4.0)),
        "portrait.hero_valkyrie_auburn": ((0.50, 0.20, 0.56), (0.84, 1.06, 3.0)),
        "portrait.hero_valkyrie_blonde": ((0.50, 0.20, 0.56), (0.86, 1.05, 2.0)),
    }

    @staticmethod
    def _lift_portrait_exposure(
        surf: pygame.Surface,
        gamma: float,
        gain: float,
        lift: float,
    ) -> pygame.Surface:
        """Apply a one-time cached warm torchlight gamma/exposure lift (0 per-frame cost once cached)."""
        if abs(gamma - 1.0) < 0.01 and abs(gain - 1.0) < 0.01 and abs(lift) < 0.5:
            return surf
        # Subtle warm torchlight bias (+3R, +1G, -1B on midtones) keeps oil-painted skin & steel rich, never washed-out grey
        lut_r = [max(0, min(255, int(round((((i / 255.0) ** gamma) * 255.0) * gain + lift + (3.0 if 18 < i < 210 else 0.0))))) for i in range(256)]
        lut_g = [max(0, min(255, int(round((((i / 255.0) ** gamma) * 255.0) * gain + lift + (1.0 if 18 < i < 210 else 0.0))))) for i in range(256)]
        lut_b = [max(0, min(255, int(round((((i / 255.0) ** gamma) * 255.0) * gain + lift)))) for i in range(256)]
        w, h = surf.get_size()
        raw_bytes = bytearray(pygame.image.tobytes(surf, "RGBA"))
        for idx in range(0, len(raw_bytes), 4):
            if raw_bytes[idx + 3] == 0:
                continue
            raw_bytes[idx] = lut_r[raw_bytes[idx]]
            raw_bytes[idx + 1] = lut_g[raw_bytes[idx + 1]]
            raw_bytes[idx + 2] = lut_b[raw_bytes[idx + 2]]
        return pygame.image.frombytes(bytes(raw_bytes), (w, h), "RGBA").convert_alpha()

    def get_hero_portrait(
        self,
        player_or_appearance: Any,
        max_w: int,
        max_h: int,
        *,
        square_crop: bool = False,
    ) -> pygame.Surface | None:
        """Load the hero's grimdark oil-painted portrait (with exposure lift & tight HUD bust crop)."""
        from sauengard.gfx.paperdoll import portrait_key_for_appearance

        app = player_or_appearance if isinstance(player_or_appearance, dict) else (getattr(player_or_appearance, "appearance", None) or {})
        pkey = portrait_key_for_appearance(app)
        tuning = self._HERO_PORTRAIT_TUNING.get(pkey)
        crop_spec = tuning[0] if tuning is not None else (0.50, 0.28, 0.85)
        exp_spec = tuning[1] if tuning is not None else (1.0, 1.0, 0.0)

        cache_key = (f"{'sq' if square_crop else 'full'}:{pkey}", max_w, max_h)
        if cache_key in self._image_cache:
            return self._image_cache[cache_key]

        if not square_crop:
            base = self.get_artwork(pkey, max_w, max_h)
            if base is None:
                self._image_cache[cache_key] = None
                return None
            # Apply a gentler lift on full-size Title portraits so dark male heroes read crisply everywhere
            g_full = 1.0 - (1.0 - exp_spec[0]) * 0.72
            polished = self._lift_portrait_exposure(base, g_full, 1.0 + (exp_spec[1] - 1.0) * 0.65, exp_spec[2] * 0.65)
            self._image_cache[cache_key] = polished
            return polished

        rel = self.manifest.get("portraits", {}).get(pkey)
        raw = self._try_load_png(rel)
        if raw is None:
            self._image_cache[cache_key] = None
            return None
        rw, rh = raw.get_size()
        cx_frac, cy_frac, side_frac = crop_spec
        side = max(16, min(rw, rh, int(round(rw * side_frac))))
        crop_x = max(0, min(rw - side, int(round(rw * cx_frac - side * 0.5))))
        crop_y = max(0, min(rh - side, int(round(rh * cy_frac - side * 0.5))))
        sub = raw.subsurface(pygame.Rect(crop_x, crop_y, side, side)).copy()
        scaled = pygame.transform.smoothscale(sub, (max(1, max_w), max(1, max_h)))
        polished = self._lift_portrait_exposure(scaled, exp_spec[0], exp_spec[1], exp_spec[2])
        self._image_cache[cache_key] = polished
        return polished

    # Towering & relative monster scales (male hero visible opaque height = 65px inside 81px canvas)
    MONSTER_HEIGHT_SCALE: dict[str, float] = {
        "ancient_dragon": 3.10,
        "crimson_ghost": 1.85,
        "bolt_thrower": 1.46,
        "morbid_knight": 1.44,
        "morbid_behemoth": 1.84,
        "fire_giant": 1.92,
        "frost_giant": 1.82,
        "deep_wyrm": 2.15,
        "bone_behemoth": 1.84,
        "wyrd_colossus": 1.69,
        "the_deaf_one": 1.56,
        "ash_autokrator": 1.48,
        "gojira": 1.82,
        "leviathan": 1.82,
        "queen_jannbrielle": 1.42,
        "obsidian_lich": 1.41,
        "void_stalker": 1.30,
        "hill_giant": 2.09,
        "chaos_monster": 1.38,
        "cyclops": 1.67,
        "quantum_master": 1.38,
        "diamond_king_patrician": 1.38,
        "diamond_king_initiate": 1.34,
        "doppelganger": 1.36,
        "cultist": 1.16,
        "cult_fanatic": 1.12,
        "corpsegrinder": 1.46,
        "hobgoblin_captain": 0.85,
        "wyvern": 1.67,
        "giant_ogre": 1.53,
        "zombie_ogre": 1.50,
        "specter_king": 1.30,
        "morbid_king": 1.32,
        "troll": 1.41,
        "half_ogre": 1.30,
        "minotaur": 1.32,
        "queen_wasp": 1.24,
        "she_stalker": 1.24,
        "widow": 1.24,
        "reptoranicus": 1.37,
        "machine_gunn": 1.45,
        "mentor": 1.18,
        "necrophagist": 1.37,
        "apocryphage": 1.26,
        "harpy": 1.14,
        "wrathful_avenger": 1.26,
        "bugbear": 1.34,
        "dark_elf_manipulator": 1.10,
        "dark_elf_underling": 1.10,
        "assassin": 1.10,
        "mummy": 1.12,
        "skeleton": 1.25,
        "skeleton_mage": 1.25,
        "skeleton_king": 1.36,
        "zombie": 1.19,
        "zombie_prophet": 1.21,
        "shadow": 1.19,
        "wraith": 1.09,
        "specter": 1.10,
        "troglodyte": 1.09,
        "gargoyle": 1.03,
        "ghoul": 1.03,
        "winged_kobold": 1.03,
        "goblin": 1.03,
        "kobold": 0.91,
        "dark_dwarf": 0.94,
        "gnoll": 1.05,
    }

    # Per-monster_id scale overrides so Wyrmlings, Young Dragons, and ENORMOUS Adult Dragons
    # scale dramatically by age even when sharing a color dragon sprite!
    MONSTER_ID_HEIGHT_SCALE: dict[str, float] = {
        "AncientDragon": 3.10,
        "AdultBlackDragon": 2.89,
        "AdultGreenDragon": 2.89,
        "AdultBlueDragon": 2.89,
        "AdultRedDragon": 2.85,
        "YoungBlackDragon": 2.16,
        "YoungGreenDragon": 2.16,
        "YoungBlueDragon": 2.16,
        "YoungRedDragon": 2.14,
        "GreenDragonWyrmling": 1.44,
        "WhiteDragonWyrmling": 1.44,
        "MorbidVastator": 1.44,
        "DiamondKingInitiate": 1.34,
        "DiamondKingPatrician": 1.38,
    }

    def get_monster_sprite(
        self,
        monster_or_key: Any,
        *,
        size: int | None = None,
        flip_x: bool = False,
        breath_px: int = 0,
    ) -> pygame.Surface:
        """Return the pre-rendered 3D Diablo-1 sprite for any Sauengard monster or sprite key."""
        target = int(size or self.tile_size)
        mid_hint = ""
        if isinstance(monster_or_key, str):
            # Allow passing either a manifest sprite key ('gnoll') OR a catalog monster_id ('AdultGreenDragon')!
            if monster_or_key in self.manifest.get("monsters", {}) or monster_or_key in self.manifest.get("entities", {}):
                mkey = monster_or_key
            else:
                mid_hint = monster_or_key
                mkey = pick_monster_sprite_key(monster_or_key)
            fallback_ent = "queen_jannbrielle" if mkey == "queen_jannbrielle" else "guardian"
        else:
            mid = getattr(monster_or_key, "id", "")
            mid_hint = str(mid or "")
            mname = getattr(monster_or_key, "name", "")
            is_boss = bool(getattr(monster_or_key, "is_boss", False))
            boss_kind = str(getattr(monster_or_key, "boss_kind", "") or "")
            mkey = pick_monster_sprite_key(mid, mname, is_boss=is_boss, boss_kind=boss_kind)
            fallback_ent = "queen_jannbrielle" if mkey == "queen_jannbrielle" else ("boss" if is_boss else "guardian")

        h_scale = self.MONSTER_ID_HEIGHT_SCALE.get(mid_hint, self.MONSTER_HEIGHT_SCALE.get(mkey, 1.0))
        scale_tag = int(round(h_scale * 100))
        bpx = max(0, int(breath_px))
        cache_key = f"monster:{mkey}:s{scale_tag}:{target}:{int(flip_x)}:b{bpx}"
        cached = self._surface_cache.get(cache_key)
        if cached is not None:
            return cached

        # Load/build base neutral sprite (b0) first so breathing variants share the exact base pixels
        base_key = f"monster:{mkey}:s{scale_tag}:{target}:{int(flip_x)}:b0"
        base_surf = self._surface_cache.get(base_key)
        if base_surf is None:
            rel = self.manifest.get("monsters", {}).get(mkey) or self.manifest.get("entities", {}).get(mkey)
            png = self._try_load_png(rel)
            if png is not None:
                pw, ph = png.get_size()
                if h_scale != 1.0 or (ph > 0 and pw != ph):
                    out_h = max(1, int(round(target * h_scale)))
                    out_w = max(1, int(round(out_h * (pw / max(1, ph)))))
                    surf = pygame.transform.smoothscale(png, (out_w, out_h))
                else:
                    surf = pygame.transform.smoothscale(png, (target, target))
                if flip_x:
                    surf = pygame.transform.flip(surf, True, False)
                base_surf = surf
            else:
                base = self.get_entity(fallback_ent)
                base_surf = pygame.transform.flip(base, True, False) if flip_x else base
            self._surface_cache[base_key] = base_surf

        if bpx <= 0:
            return base_surf

        from sauengard.gfx.monster_motion import apply_planted_breath

        animated = apply_planted_breath(base_surf, bpx)
        self._surface_cache[cache_key] = animated
        return animated

    def get_monster_death_frames(
        self,
        monster_or_key: Any,
        *,
        size: int | None = None,
        flip_x: bool = False,
    ) -> list[pygame.Surface] | None:
        """Return cached 3-frame hand-painted Option C death sequence for colossal beasts/dragons, or None."""
        target = int(size or self.tile_size)
        mid_hint = ""
        if isinstance(monster_or_key, str):
            if monster_or_key in self.manifest.get("monsters", {}):
                mkey = monster_or_key
            else:
                mid_hint = monster_or_key
                mkey = pick_monster_sprite_key(monster_or_key)
        else:
            mid = getattr(monster_or_key, "id", "")
            mid_hint = str(mid or "")
            mname = getattr(monster_or_key, "name", "")
            is_boss = bool(getattr(monster_or_key, "is_boss", False))
            boss_kind = str(getattr(monster_or_key, "boss_kind", "") or "")
            mkey = pick_monster_sprite_key(mid, mname, is_boss=is_boss, boss_kind=boss_kind)

        deaths_map = self.manifest.get("monster_deaths", {})
        if f"{mkey}_death_0" not in deaths_map:
            return None

        h_scale = self.MONSTER_ID_HEIGHT_SCALE.get(mid_hint, self.MONSTER_HEIGHT_SCALE.get(mkey, 1.0))
        scale_tag = int(round(h_scale * 100))
        cache_key = f"monster_death:{mkey}:s{scale_tag}:{target}:{int(flip_x)}"
        cached = self._surface_cache.get(cache_key)
        if cached is not None:
            return cached  # type: ignore[return-value]

        frames: list[pygame.Surface] = []
        for fi in (0, 1, 2):
            rel = deaths_map.get(f"{mkey}_death_{fi}")
            png = self._try_load_png(rel)
            if png is None:
                return None
            pw, ph = png.get_size()
            out_h = max(1, int(round(target * h_scale)))
            out_w = max(1, int(round(out_h * (pw / max(1, ph)))))
            surf = pygame.transform.smoothscale(png, (out_w, out_h))
            if flip_x:
                surf = pygame.transform.flip(surf, True, False)
            frames.append(surf)

        self._surface_cache[cache_key] = frames  # type: ignore[assignment]
        return frames

    def get_monster_attack_sprite(
        self,
        monster_or_key: Any,
        phase: str,
        *,
        size: int | None = None,
        flip_x: bool = False,
    ) -> pygame.Surface | None:
        """Return a dedicated multi-frame monster attack sprite (`windup` or `strike`) if registered in manifest.

        Scales the attack PNG by the exact same pixel-per-unit ratio as the monster's base idle sprite so
        the body never shrinks when a sword, greatsword, or staff is raised high overhead.
        """
        ph_tag = (phase or "").strip().lower()
        if ph_tag not in ("windup", "strike", "tail_spin"):
            return None

        target = int(size or self.tile_size)
        mid_hint = ""
        if isinstance(monster_or_key, str):
            if monster_or_key in self.manifest.get("monsters", {}) or monster_or_key in self.manifest.get("entities", {}):
                mkey = monster_or_key
            else:
                mid_hint = monster_or_key
                mkey = pick_monster_sprite_key(monster_or_key)
        else:
            mid = getattr(monster_or_key, "id", "")
            mid_hint = str(mid or "")
            mname = getattr(monster_or_key, "name", "")
            is_boss = bool(getattr(monster_or_key, "is_boss", False))
            boss_kind = str(getattr(monster_or_key, "boss_kind", "") or "")
            mkey = pick_monster_sprite_key(mid, mname, is_boss=is_boss, boss_kind=boss_kind)

        atk_map = self.manifest.get("monster_attacks", {})
        rel = atk_map.get(f"{mkey}.{ph_tag}")
        if not rel:
            return None

        h_scale = self.MONSTER_ID_HEIGHT_SCALE.get(mid_hint, self.MONSTER_HEIGHT_SCALE.get(mkey, 1.0))
        scale_tag = int(round(h_scale * 100))
        cache_key = f"monster_atk:{mkey}:{ph_tag}:s{scale_tag}:{target}:{int(flip_x)}"
        if cache_key in self._surface_cache:
            return self._surface_cache[cache_key]

        atk_png = self._try_load_png(rel)
        if atk_png is None:
            return None

        # Anchor scale to the base idle PNG height so raised weapons extend naturally above the head!
        base_rel = self.manifest.get("monsters", {}).get(mkey) or self.manifest.get("entities", {}).get(mkey)
        base_png = self._try_load_png(base_rel) if base_rel else None
        base_h = base_png.get_height() if base_png is not None else atk_png.get_height()
        px_scale = (target * h_scale) / max(1.0, float(base_h))

        aw, ah = atk_png.get_size()
        out_w = max(1, int(round(aw * px_scale)))
        out_h = max(1, int(round(ah * px_scale)))
        surf = pygame.transform.smoothscale(atk_png, (out_w, out_h))
        if flip_x:
            surf = pygame.transform.flip(surf, True, False)
        self._surface_cache[cache_key] = surf
        return surf

    def get_dungeon_rat_frames(
        self,
        direction: str,
        *,
        flip_x: bool = False,
    ) -> list[pygame.Surface]:
        """Return cached 2-frame stride surfaces for a harmless ambient dungeon rat.

        Accepts either canonical 5-way keys ('s', 'se', 'e', 'ne', 'n') with optional `flip_x`,
        or full 8-way compass keys ('sw', 'w', 'nw') which automatically mirror their eastern pair.
        All scaled & flipped variants are cached in `_surface_cache` for zero per-frame transforms.
        """
        raw_dir = (direction or "e").strip().lower()
        mirror_map = {"sw": ("se", True), "w": ("e", True), "nw": ("ne", True)}
        if raw_dir in mirror_map:
            base_dir, auto_flip = mirror_map[raw_dir]
            eff_flip = bool(flip_x) ^ auto_flip
        else:
            base_dir = raw_dir if raw_dir in ("s", "se", "e", "ne", "n") else "e"
            eff_flip = bool(flip_x)

        critters_map = self.manifest.get("critters", {})
        scale = float(self.tile_size) / 56.0
        frames: list[pygame.Surface] = []
        for idx in (0, 1):
            cache_key = f"critter:rat:{base_dir}:{idx}:{int(eff_flip)}:{self.tile_size}"
            cached = self._surface_cache.get(cache_key)
            if cached is not None:
                frames.append(cached)
                continue

            rel = critters_map.get(f"rat_{base_dir}_{idx}")
            surf = self._try_load_png(rel) if rel else None
            if surf is None:
                # Minimal fallback silhouette if asset missing
                surf = pygame.Surface((24, 12), pygame.SRCALPHA)
                pygame.draw.ellipse(surf, (132, 118, 102, 235), (4, 2, 16, 8))
            elif abs(scale - 1.0) > 0.02:
                w = max(4, int(round(surf.get_width() * scale)))
                h = max(4, int(round(surf.get_height() * scale)))
                surf = pygame.transform.smoothscale(surf, (w, h))

            if eff_flip:
                surf = pygame.transform.flip(surf, True, False)
            self._surface_cache[cache_key] = surf
            frames.append(surf)
        return frames

    def get_dungeon_bat_frames(self, *, flip_x: bool = False) -> list[pygame.Surface]:
        """Return cached 3-frame wing-flap surfaces (upstroke, mid-glide, downstroke) for Pit cave bats."""
        eff_flip = bool(flip_x)
        critters_map = self.manifest.get("critters", {})
        scale = float(self.tile_size) / 56.0
        frames: list[pygame.Surface] = []
        for idx in (0, 1, 2):
            cache_key = f"critter:bat:{idx}:{int(eff_flip)}:{self.tile_size}"
            cached = self._surface_cache.get(cache_key)
            if cached is not None:
                frames.append(cached)
                continue

            rel = critters_map.get(f"bat_{idx}")
            surf = self._try_load_png(rel) if rel else None
            if surf is None:
                surf = pygame.Surface((26, 20), pygame.SRCALPHA)
                pygame.draw.polygon(surf, (46, 40, 56, 235), [(2, 10), (13, 6), (24, 10), (13, 14)])
            elif abs(scale - 1.0) > 0.02:
                w = max(6, int(round(surf.get_width() * scale)))
                h = max(6, int(round(surf.get_height() * scale)))
                surf = pygame.transform.smoothscale(surf, (w, h))

            if eff_flip:
                surf = pygame.transform.flip(surf, True, False)
            self._surface_cache[cache_key] = surf
            frames.append(surf)
        return frames

    def get_lair_prop(self, prop_key: str, *, scale_mult: float = 1.0) -> pygame.Surface:
        """Return a cached 2.5D grandiose boss-lair architectural prop surface (`lair_bone_throne`, etc.)."""
        key = (prop_key or "").strip()
        s_tag = int(round(max(0.25, float(scale_mult)) * 100))
        cache_key = f"lair_prop:{key}:s{s_tag}:{self.tile_size}"
        cached = self._surface_cache.get(cache_key)
        if cached is not None:
            return cached

        rel = self.manifest.get("props", {}).get(key)
        surf = self._try_load_png(rel) if rel else None
        if surf is None:
            surf = pygame.Surface((48, 84), pygame.SRCALPHA)
            pygame.draw.rect(surf, (62, 52, 68, 220), (8, 8, 32, 68), border_radius=4)
        else:
            scale = (float(self.tile_size) / 56.0) * max(0.25, float(scale_mult))
            if abs(scale - 1.0) > 0.02:
                w = max(8, int(round(surf.get_width() * scale)))
                h = max(8, int(round(surf.get_height() * scale)))
                surf = pygame.transform.smoothscale(surf, (w, h))

        self._surface_cache[cache_key] = surf
        return surf

    def get_crawling_skeleton_frames(self) -> list[pygame.Surface]:
        """Return cached 3-frame south-crawling broken-backed fallen-adventurer skeleton frames."""
        critters_map = self.manifest.get("critters", {})
        scale = float(self.tile_size) / 56.0
        frames: list[pygame.Surface] = []
        for idx in (0, 1, 2):
            cache_key = f"critter:crawling_skeleton:{idx}:{self.tile_size}"
            cached = self._surface_cache.get(cache_key)
            if cached is not None:
                frames.append(cached)
                continue

            rel = critters_map.get(f"crawling_skeleton_{idx}")
            surf = self._try_load_png(rel) if rel else None
            if surf is None:
                surf = pygame.Surface((28, 44), pygame.SRCALPHA)
                pygame.draw.ellipse(surf, (218, 208, 186, 235), (8, 24, 12, 14))
            elif abs(scale - 1.0) > 0.02:
                w = max(6, int(round(surf.get_width() * scale)))
                h = max(8, int(round(surf.get_height() * scale)))
                surf = pygame.transform.smoothscale(surf, (w, h))

            self._surface_cache[cache_key] = surf
            frames.append(surf)
        return frames

    def get_hallway_wisp_frames(self) -> list[pygame.Surface]:
        """Return cached 3-frame hand-painted fleeing ghostly soul-wisp sprites for the Depth 20 Long Hallway."""
        scale = float(self.tile_size) / 56.0
        frames: list[pygame.Surface] = []
        for idx in (0, 1, 2):
            cache_key = f"critter:hallway_wisp:{idx}:{self.tile_size}"
            cached = self._surface_cache.get(cache_key)
            if cached is not None:
                frames.append(cached)
                continue

            surf = self._try_load_png(f"assets/sprites/critters/hallway_wisp_{idx}.png")
            if surf is None:
                surf = pygame.Surface((48, 32), pygame.SRCALPHA)
                pygame.draw.ellipse(surf, (175, 222, 248, 175), (8, 4, 32, 24))
            else:
                # Raiders Death Angel vertical sprite (112x144) -> target ~72px tall (~56x72) at 56px tile size
                th = max(24, int(round(72.0 * scale)))
                tw = max(18, int(round(surf.get_width() * (th / float(max(1, surf.get_height()))))))
                surf = pygame.transform.smoothscale(surf, (tw, th))
            self._surface_cache[cache_key] = surf
            frames.append(surf)
        return frames

    def get_peewee_layers(self, dir8: str = "s") -> tuple[pygame.Surface, pygame.Surface]:
        """Return cached 45px-scaled (body_with_intact_yardstick, black_wingtip_shoes) surfaces for 8-way W1 waddle."""
        d = (dir8 or "s").strip().lower()
        mirror_map = {"nw": ("ne", True), "w": ("e", True), "sw": ("se", True)}
        base_dir, flip_x = mirror_map.get(d, (d if d in ("s", "se", "e", "ne", "n") else "s", False))

        target_h = max(24, int(round(45.0 * (float(self.tile_size) / 56.0))))
        cache_key = f"critter:peewee_layers:{base_dir}:{int(flip_x)}:{target_h}"
        cached = self._surface_cache.get(cache_key)
        if cached is not None:
            return cached  # type: ignore[return-value]

        critters_map = self.manifest.get("critters", {})
        res_pair: list[pygame.Surface] = []
        for suffix in ("body", "shoes"):
            rel = critters_map.get(f"peewee_{base_dir}_{suffix}")
            surf = self._try_load_png(rel) if rel else None
            if surf is None:
                surf = pygame.Surface((int(round(target_h * 0.9)), target_h), pygame.SRCALPHA)
                if suffix == "body":
                    pygame.draw.ellipse(surf, (108, 122, 110, 235), (6, 6, surf.get_width() - 12, target_h - 10))
            else:
                sc = float(target_h) / max(1.0, float(surf.get_height()))
                nw = max(6, int(round(surf.get_width() * sc)))
                surf = pygame.transform.smoothscale(surf, (nw, target_h))
                if flip_x:
                    surf = pygame.transform.flip(surf, True, False)
            res_pair.append(surf)

        pair = (res_pair[0], res_pair[1])
        self._surface_cache[cache_key] = pair  # type: ignore[assignment]
        return pair

    def get_peewee_swing(self, *, face_right: bool = False) -> pygame.Surface:
        """Return cached 45px-scaled one-handed yardstick swing sprite (native art swings left; flipped for right)."""
        target_h = max(24, int(round(45.0 * (float(self.tile_size) / 56.0))))
        cache_key = f"critter:peewee_swing:{int(face_right)}:{target_h}"
        cached = self._surface_cache.get(cache_key)
        if cached is not None:
            return cached

        critters_map = self.manifest.get("critters", {})
        rel = critters_map.get("peewee_swing")
        surf = self._try_load_png(rel) if rel else None
        if surf is None:
            surf = pygame.Surface((target_h, target_h), pygame.SRCALPHA)
            pygame.draw.ellipse(surf, (108, 122, 110, 235), (6, 6, target_h - 12, target_h - 10))
        else:
            sc = float(target_h) / max(1.0, float(surf.get_height()))
            nw = max(8, int(round(surf.get_width() * sc)))
            surf = pygame.transform.smoothscale(surf, (nw, target_h))
            if face_right:
                surf = pygame.transform.flip(surf, True, False)

        self._surface_cache[cache_key] = surf
        return surf

    def get_phantasm_vfx_frames(self) -> tuple[pygame.Surface | None, pygame.Surface | None]:
        """Return cached (looming_dread, screaming_lunge) painted nightmare apparition sprites for Phantasm."""
        cache_key = "vfx:phantasm_pair"
        cached = self._surface_cache.get(cache_key)
        if cached is not None:
            return cached  # type: ignore[return-value]

        vfx_map = self.manifest.get("vfx", {})
        loom_rel = vfx_map.get("phantasm_loom", "assets/sprites/vfx/vfx_phantasm_loom.png")
        shriek_rel = vfx_map.get("phantasm_shriek", "assets/sprites/vfx/vfx_phantasm_shriek.png")
        pair = (self._try_load_png(loom_rel), self._try_load_png(shriek_rel))
        self._surface_cache[cache_key] = pair  # type: ignore[assignment]
        return pair

    def get_vfx_sprite(self, vfx_key: str) -> pygame.Surface | None:
        """Return a cached bespoke painted VFX sprite registered under manifest['vfx']."""
        cache_key = f"vfx:{vfx_key}"
        if cache_key in self._surface_cache:
            return self._surface_cache[cache_key]
        vfx_map = self.manifest.get("vfx", {})
        rel = vfx_map.get(vfx_key, f"assets/sprites/vfx/vfx_{vfx_key}.png")
        surf = self._try_load_png(rel)
        if surf is not None:
            self._surface_cache[cache_key] = surf
        return surf


def pick_monster_sprite_key(
    monster_id: str,
    display_name: str = "",
    *,
    is_boss: bool = False,
    boss_kind: str = "",
) -> str:
    """Map every monster in data/monsters.json to its matching pre-rendered 3D grimdark sprite key."""
    s = f"{monster_id} {display_name}".lower()

    # Wicked Queen Jannbrielle (Level 20 Act I final boss) & The Deaf One (Level 25 Act II final boss)
    if boss_kind == "deaf_one" or "thedeafone" in s or "deaf one" in s:
        return "the_deaf_one"
    if boss_kind == "queen" or "jannbrielle" in s or "wickedqueen" in s or "wicked queen" in s:
        return "queen_jannbrielle"

    # Act II Sanctum & Shattered Depths Endgame Horrors (Depths 21+)
    if "ashautokrator" in s or "ash autokrator" in s:
        return "ash_autokrator"
    if "obsidianlich" in s or "obsidian lich" in s:
        return "obsidian_lich"
    if "voidstalker" in s or "void stalker" in s:
        return "void_stalker"
    if "wyrdcolossus" in s or "wyrd colossus" in s:
        return "wyrd_colossus"
    if "bonebehemoth" in s or "bone behemoth" in s:
        return "bone_behemoth"
    if "deepwyrm" in s or "deep wyrm" in s:
        return "deep_wyrm"

    # Bespoke Abyssal & Quantum Titans (distinct from winged dragons/wyverns!)
    if "machinegunn" in s or "machine gunn" in s:
        return "machine_gunn"
    if "reptoranicus" in s:
        return "reptoranicus"
    if "gojira" in s:
        return "gojira"
    if "leviathan" in s:
        return "leviathan"

    # Colossal Ancient Dragon vs Spiked Barbed-Tail Wyvern vs Chromatic Dragons
    if "ancientdragon" in s or "ancient dragon" in s:
        return "ancient_dragon"
    if "wyvern" in s:
        return "wyvern"
    if "dragon" in s:
        if "white" in s:
            return "wyvern_white"
        if "red" in s:
            return "wyvern_red"
        if "blue" in s:
            return "wyvern_blue"
        if "green" in s:
            return "wyvern_green"
        return "wyvern_black"

    # Undead Kings & Prophets (each with its own bespoke grimdark 3D sprite!)
    if "morbidking" in s or "morbid king" in s:
        return "morbid_king"
    if "skeletonking" in s or "skeleton king" in s:
        return "skeleton_king"
    if "skeletalprophet" in s or "skeletal prophet" in s:
        return "skeleton_mage"
    if "zombieprophet" in s or "zombie prophet" in s:
        return "zombie_prophet"
    if "skeleton" in s or "skeletal" in s:
        return "skeleton"

    # The Crimson Ghost (1946 Republic Pictures skull & crimson hood replica!)
    if "crimsonghost" in s or "crimson ghost" in s:
        return "crimson_ghost"

    # Spectral Undead & Living Shadows (distinct Specter, Specter King, Wraith, & Shadow!)
    if "shadow" in s:
        return "shadow"
    if "specterking" in s or "specter king" in s:
        return "specter_king"
    if "specter" in s:
        return "specter"
    if any(k in s for k in ("wraith", "ghost")):
        return "wraith"

    # Shapeshifters (Doppelganger & Berserk Doppelganger)
    if "doppelganger" in s:
        return "doppelganger"

    # Necrotic Horrors & Rotting Undead
    if "corpsegrinder" in s:
        return "corpsegrinder"
    if "apocryphage" in s:
        return "apocryphage"
    if "necrophagist" in s:
        return "necrophagist"
    if "zombieogre" in s or "zombie ogre" in s:
        return "zombie_ogre"
    if "mummy" in s:
        return "mummy"
    if "zombie" in s:
        return "zombie"
    if "ghoul" in s:
        return "ghoul"

    # Winged Seductress (She-Stalker), Drider (Widow), Queen Wasp, & Spiders
    if any(k in s for k in ("shestalker", "she-stalker", "she stalker")):
        return "she_stalker"
    if "widow" in s:
        return "widow"
    if "wasp" in s:
        return "queen_wasp"
    if "spider" in s:
        return "spider"

    # Electric / Arcane Construct Shooters
    if "boltthrower" in s or "bolt thrower" in s:
        return "bolt_thrower"

    # Horned Minotaurs
    if "minotaur" in s:
        return "minotaur"

    # Winged Harpies vs Stone Gargoyles
    if "harpy" in s:
        return "harpy"
    if "gargoyle" in s:
        return "gargoyle"

    # Gnolls & Orcs
    if "gnoll" in s:
        return "gnoll"
    if "orc" in s:
        return "orc_warrior"

    # Winged Kobolds (distinct reddish winged kobold!) vs olive-scaled Kobolds & Troglodytes
    if "wingedkobold" in s or "winged kobold" in s:
        return "winged_kobold"
    if "kobold" in s:
        return "kobold"
    if "troglodyte" in s:
        return "troglodyte"

    # Bugbears, Hobgoblin Captains/Warlords, & Goblins
    if "bugbear" in s:
        return "bugbear"
    if "hobgoblin" in s:
        return "hobgoblin_captain"
    if "goblin" in s:
        return "goblin"

    # High-Born Diamond Kings (Initiate & Patrician), Quantum Master, Mentor, Manipulators, & Cultists
    if "diamondking" in s or "diamond king" in s:
        if "patrician" in s:
            return "diamond_king_patrician"
        return "diamond_king_initiate"
    if "quantummaster" in s or "quantum master" in s:
        return "quantum_master"
    if "mentor" in s:
        return "mentor"
    if "underling" in s and ("darkelf" in s or "dark elf" in s):
        return "dark_elf_underling"
    if "manipulator" in s:
        return "dark_elf_manipulator"
    if "fanatic" in s:
        return "cult_fanatic"
    if any(k in s for k in ("cult", "quantum", "darkelf", "dark elf")):
        return "cultist"

    # Towering Brutes & Eldritch Horrors: Morbid Behemoth, Giants, Chaos Monster, Cyclops, Trolls, Half-Ogres, Ogres
    if "behemoth" in s:
        return "morbid_behemoth"
    if "firegiant" in s or "fire giant" in s:
        return "fire_giant"
    if "frostgiant" in s or "frost giant" in s:
        return "frost_giant"
    if "hillgiant" in s or "hill giant" in s:
        return "hill_giant"
    if "chaosmonster" in s or "chaos monster" in s:
        return "chaos_monster"
    if "cyclops" in s:
        return "cyclops"
    if "troll" in s:
        return "troll"
    if "halfogre" in s or "half-ogre" in s or "half ogre" in s:
        return "half_ogre"
    if any(k in s for k in ("giant", "ogre")):
        return "giant_ogre"

    # Tenebris Dark Dwarves (Dark Dwarf, Veteran, & Warlord)
    if "dwarf" in s:
        return "dark_dwarf"

    # Masked Shadow Assassins (Assassin & Morbid Assassin)
    if "assassin" in s:
        return "assassin"

    # Wrathful Avengers (Quantum-infused undead revenants in splint mail)
    if "avenger" in s:
        return "wrathful_avenger"

    # Undead Royal Sentinels (Morbid Knight, Morbid Defender, Morbid Vastator)
    if any(k in s for k in ("knight", "defender", "vastator", "morbid")):
        return "morbid_knight"

    return "skeleton_king" if is_boss else "orc_warrior"

