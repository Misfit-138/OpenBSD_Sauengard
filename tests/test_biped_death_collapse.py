"""Tests for hybrid 2/3-segment biped death collapse, non-biped beast slump, and per-kill variation."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from sauengard.core.data_loader import load_game_data
from sauengard.gfx.assets import AssetManager
from sauengard.gfx.monster_motion import (
    DEATH_PROFILES,
    _death_variation,
    death_profile_for_monster,
    is_biped_monster,
    render_monster_death_collapse,
    slice_biped_segments,
    slice_skeleton_parts,
    strip_baked_ground_shadow,
)


def test_biped_vs_non_biped_body_plan_classification() -> None:
    """Bipeds (humanoids & giants) route to biped collapse; dragons, wyrms, arachnids, & spirits do not."""
    for mid in ("Goblin", "Orc", "Gnoll", "Bugbear", "HobgoblinCaptain", "MorbidKnight", "FireGiant", "Cyclops", "Ogre", "Troll", "Minotaur", "BoneBehemoth", "AshAutokrator", "TheDeafOne"):
        assert is_biped_monster(mid) is True, f"Expected {mid} to be classified as biped"

    for mid in ("AdultRedDragon", "AncientDragon", "Wyvern", "DeepWyrm", "Gojira", "Leviathan", "Reptoranicus", "Widow", "QueenWasp", "Wraith", "CrimsonGhost"):
        assert is_biped_monster(mid) is False, f"Expected {mid} to be classified as non-biped"

    assert death_profile_for_monster("DeepWyrm") == "colossal_topple"


def test_hybrid_segment_slicing_and_overlap_integrity() -> None:
    """Standard bipeds (<70px opaque) slice into 2 overlapping segments; giant bipeds (>=70px) slice into 3."""
    pygame.init()
    try:
        pygame.display.set_mode((200, 200))
        assets = AssetManager(load_game_data())

        orc_clean = strip_baked_ground_shadow(assets.get_monster_sprite("Orc"))
        s2 = slice_biped_segments(orc_clean, segments=2)
        assert s2["mode"] == 2
        assert s2["lower"].get_height() > 6 and s2["upper"].get_height() > 6
        # Overlapping waist height must strictly exceed total opaque height (no gap possible)
        assert s2["lower"].get_height() + s2["upper"].get_height() > s2["vis_h"]

        giant_clean = strip_baked_ground_shadow(assets.get_monster_sprite("FireGiant"))
        s3 = slice_biped_segments(giant_clean, segments=3)
        assert s3["mode"] == 3
        assert s3["shin"].get_height() > 6 and s3["thigh"].get_height() > 6 and s3["upper"].get_height() > 6
        assert s3["shin"].get_height() + s3["thigh"].get_height() + s3["upper"].get_height() > s3["vis_h"]
    finally:
        pygame.quit()


def test_biped_buckle_gravity_ground_pin_and_variation() -> None:
    """Bipeds drop downward first during buckle, accelerate into ground plane without clipping/floating, and vary across seeds."""
    pygame.init()
    try:
        pygame.display.set_mode((240, 240))
        assets = AssetManager(load_game_data())

        # Per-kill variation produces both fall directions and distinct bend angles across seeds
        dirs = {_death_variation(s, flip_x=True)["fall_dir"] for s in range(1, 30)}
        angles = {round(_death_variation(s, flip_x=True)["torso_jitter"], 2) for s in range(1, 15)}
        assert dirs == {-1.0, 1.0}
        assert len(angles) >= 8

        ts = 64
        tx, ty = 88, 96
        ground_y = ty + ts

        for mid in ("Goblin", "Orc", "FireGiant", "MorbidKnight", "AdultRedDragon", "DeepWyrm"):
            tok = assets.get_monster_sprite(mid, flip_x=True)
            prof = death_profile_for_monster(mid)
            biped = is_biped_monster(mid)

            # Sample buckle -> mid-fall -> landed -> fade
            c_start = pygame.Surface((240, 240), pygame.SRCALPHA)
            c_buckle = pygame.Surface((240, 240), pygame.SRCALPHA)
            c_land = pygame.Surface((240, 240), pygame.SRCALPHA)
            c_fade = pygame.Surface((240, 240), pygame.SRCALPHA)

            render_monster_death_collapse(c_start, tok, profile=prof, frac=0.04, tile_x=tx, tile_y=ty, ts=ts, flip_x=True, is_biped=biped, death_seed=0)
            render_monster_death_collapse(c_buckle, tok, profile=prof, frac=0.30, tile_x=tx, tile_y=ty, ts=ts, flip_x=True, is_biped=biped, death_seed=0)
            render_monster_death_collapse(c_land, tok, profile=prof, frac=0.82, tile_x=tx, tile_y=ty, ts=ts, flip_x=True, is_biped=biped, death_seed=0)
            render_monster_death_collapse(c_fade, tok, profile=prof, frac=0.99, tile_x=tx, tile_y=ty, ts=ts, flip_x=True, is_biped=biped, death_seed=0)

            bb_start = c_start.get_bounding_rect(min_alpha=40)
            bb_buckle = c_buckle.get_bounding_rect(min_alpha=40)
            bb_land = c_land.get_bounding_rect(min_alpha=40)
            assert bb_start.height > 10 and bb_buckle.height > 10 and bb_land.height > 8
            # Buckle drops top of silhouette downward before full fall; landed corpse rests lower/wider than standing!
            assert bb_buckle.top >= bb_start.top, f"{mid}: expected knees/torso to drop during initial buckle"
            assert bb_land.height < bb_start.height, f"{mid}: landed corpse did not drop in height ({bb_land.height} vs {bb_start.height})"
            assert (
                bb_land.height < bb_start.height * 0.85 or bb_land.width > bb_land.height
            ), f"{mid}: landed corpse stayed too tall/narrow ({bb_land.width}x{bb_land.height} vs {bb_start.width}x{bb_start.height})"
            # Ground-plane integrity: landed body rests near tile ground plane (neither floating high nor clipped far below)
            assert abs(bb_land.bottom - ground_y) <= 14, f"{mid}: landed bottom {bb_land.bottom} drifted from ground {ground_y}"

            # Two distinct seeds render visibly different corpse pixels
            c_seed_a = pygame.Surface((240, 240), pygame.SRCALPHA)
            c_seed_b = pygame.Surface((240, 240), pygame.SRCALPHA)
            render_monster_death_collapse(c_seed_a, tok, profile=prof, frac=0.78, tile_x=tx, tile_y=ty, ts=ts, flip_x=True, is_biped=biped, death_seed=3)
            render_monster_death_collapse(c_seed_b, tok, profile=prof, frac=0.78, tile_x=tx, tile_y=ty, ts=ts, flip_x=True, is_biped=biped, death_seed=17)
            assert pygame.image.tobytes(c_seed_a, "RGBA") != pygame.image.tobytes(c_seed_b, "RGBA")
    finally:
        pygame.quit()


def test_bespoke_non_warrior_death_profiles_and_skeleton_slicing() -> None:
    """Verify all 10 DEATH_PROFILES are represented across the roster, skeleton skull slicing rolls outward, and every profile renders cleanly."""
    pygame.init()
    try:
        pygame.display.set_mode((240, 240))
        data = load_game_data()
        assets = AssetManager(data)

        # Every monster maps to a valid profile and all 10 profiles are represented across the roster
        seen = {death_profile_for_monster(mid) for mid in data.monsters_data["monsters"]}
        assert seen == set(DEATH_PROFILES)
        assert len(DEATH_PROFILES) == 10

        # Skeleton anatomical slicing produces tight skull, ribcage, and legs chunks
        for sk_id in ("Skeleton", "SkeletonKing", "BoneBehemoth"):
            assert death_profile_for_monster(sk_id) == "shatter_bones"
            clean = strip_baked_ground_shadow(assets.get_monster_sprite(sk_id, flip_x=True))
            parts = slice_skeleton_parts(clean)
            assert parts["skull"].get_width() >= 4 and parts["skull"].get_height() >= 4
            assert parts["rib"].get_height() >= 6 and parts["legs"].get_height() >= 6
            # Skull is trimmed tightly horizontally relative to the full sprite canvas
            assert parts["skull"].get_width() <= clean.get_width()

        # Rolling skull expands the silhouette cleanly outward in fall_dir (+x when death_seed=0, flip_x=True)
        sk_tok = assets.get_monster_sprite("Skeleton", flip_x=True)
        c_early = pygame.Surface((240, 240), pygame.SRCALPHA)
        c_roll = pygame.Surface((240, 240), pygame.SRCALPHA)
        render_monster_death_collapse(c_early, sk_tok, profile="shatter_bones", frac=0.22, tile_x=88, tile_y=96, ts=64, flip_x=True, death_seed=0)
        render_monster_death_collapse(c_roll, sk_tok, profile="shatter_bones", frac=0.78, tile_x=88, tile_y=96, ts=64, flip_x=True, death_seed=0)
        bb_early = c_early.get_bounding_rect(min_alpha=40)
        bb_roll = c_roll.get_bounding_rect(min_alpha=40)
        assert bb_roll.right > bb_early.right + 8, f"Expected rolling skull to extend rightward ({bb_roll.right} vs {bb_early.right})"

        # Every bespoke archetype renders cleanly across the entire 0.0..1.0 timeline with visible non-empty frames
        exemplars = [
            ("Skeleton", "shatter_bones"),
            ("Mummy", "bandage_unravel"),
            ("Ghoul", "rot_collapse"),
            ("Widow", "ichor_burst"),
            ("Wraith", "spectral_dissolve"),
            ("Doppelganger", "water_melt"),
            ("Cultist", "cultist_fall"),
            ("WickedQueenJannbrielle", "arcane_implode"),
        ]
        for mid, expected_prof in exemplars:
            assert death_profile_for_monster(mid) == expected_prof
            tok = assets.get_monster_sprite(mid, flip_x=True)
            biped = is_biped_monster(mid)
            for frac in (0.05, 0.25, 0.45, 0.65, 0.82, 0.96):
                frame = pygame.Surface((240, 240), pygame.SRCALPHA)
                render_monster_death_collapse(
                    frame,
                    tok,
                    profile=expected_prof,
                    frac=frac,
                    tile_x=88,
                    tile_y=96,
                    ts=64,
                    flip_x=True,
                    is_biped=biped,
                    death_seed=11,
                )
                if frac <= 0.82:
                    assert frame.get_bounding_rect(min_alpha=24).width > 4, f"{mid} ({expected_prof}) empty at frac={frac}"
    finally:
        pygame.quit()


def test_banish_and_spell_exit_animations_replace_corpse_fall() -> None:
    """Banish, Fear/Turn, Gravity Well, Disentangle, and Petrify play bespoke non-corpse exit animations."""
    from sauengard.core.dice import DiceRoller
    from sauengard.core.engine import GameEngine, GameMode
    from sauengard.core.models import MonsterInstance
    from sauengard.gfx.app import SauengardApp
    from sauengard.gfx.monster_motion import SPELL_EXIT_PROFILES

    # 1. All 5 spell-exit profiles render non-empty frames across AncientDragon's exit timeline
    pygame.init()
    try:
        pygame.display.set_mode((240, 240))
        assets = AssetManager(load_game_data())
        dragon = assets.get_monster_sprite("AncientDragon", flip_x=True)
        for prof in SPELL_EXIT_PROFILES:
            for frac in (0.08, 0.30, 0.55, 0.78):
                frame = pygame.Surface((240, 240), pygame.SRCALPHA)
                render_monster_death_collapse(
                    frame,
                    dragon,
                    profile=prof,
                    frac=frac,
                    tile_x=88,
                    tile_y=96,
                    ts=64,
                    flip_x=True,
                    is_biped=False,
                    death_seed=42,
                )
                assert frame.get_bounding_rect(min_alpha=20).width > 4, f"AncientDragon ({prof}) empty at frac={frac}"
    finally:
        pygame.quit()

    # 2. End-to-end: casting Banish on an AncientDragon routes to banish_rift profile override & Banished! prompt
    app = SauengardApp(width=1280, height=720)
    app.engine = GameEngine(rng=DiceRoller(seed=7))
    app.engine.new_game("Aldric", skip_intro=True)
    app.splash_active = False
    p = app.engine.player
    assert p is not None
    p.level = 30
    p.quantum_level = 6
    p.acumen = 12
    p.wisdom = 24
    p.quantum_units = 200
    p.maximum_quantum_units = 200
    app.engine.enter_dungeon()
    app.engine.current_cutscene = None
    app.engine.current_prompt = None
    dragon_inst = MonsterInstance.spawn(app.engine.data, "AncientDragon", app.engine.rng)
    dragon_inst.charisma = 1
    app.engine.active_monster = dragon_inst
    app.engine.mode = GameMode.COMBAT
    app.engine.last_combat_tile = (p.x + 1, p.y)

    pre_m = app.engine.active_monster
    pre_tile = app.engine.last_combat_tile
    res = app.engine.cast_spell("banish")
    app._consume_result(res, pre_monster=pre_m, pre_tile=pre_tile)

    assert app.engine.active_monster is None
    assert app.engine.current_prompt is not None
    assert app.engine.current_prompt.kind == "combat_victory"
    assert "Banished!" in app.engine.current_prompt.title
    assert app.engine.current_prompt.context.get("death_profile") == "banish_rift"
    assert app._dying_monster_ghost is not None
    assert app._dying_monster_ghost.get("profile_override") == "banish_rift"
    app.render_frame()
    pygame.quit()

