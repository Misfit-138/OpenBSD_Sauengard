"""Regression tests for Machine Gunn monster stats, lore, SFX routing, sprite scaling, and combat VFX."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from sauengard.core.combat import (
    classify_monster_attack_anim,
    pick_monster_attack_sfx,
    pick_monster_encounter_sfx,
)
from sauengard.core.data_loader import load_game_data
from sauengard.core.dice import DiceRoller
from sauengard.core.models import MonsterInstance
from sauengard.gfx.assets import AssetManager, pick_monster_sprite_key
from sauengard.gfx.combat_anim import CombatAnimBeat, CombatAnimManager


def _make_machine_gunn() -> MonsterInstance:
    data = load_game_data()
    return MonsterInstance.spawn(data, "MachineGunn", DiceRoller(42))


def test_machine_gunn_tier10_catalog_and_lore() -> None:
    data = load_game_data()
    assert "MachineGunn" in data.monsters
    assert "MachineGunn" in data.monsters_data["challenge_table"]["10"]
    raw = data.monsters["MachineGunn"]
    assert raw["name"] == "Machine Gunn"
    assert raw["level"] == 10
    assert raw["armor_class"] == 18
    assert raw["hit_points"] == 135
    assert raw["experience_award"] == 2750
    assert raw["hit_dice"] == 10
    assert raw["number_of_hd"] == 4
    assert raw["multi_attack"] is True

    # Bestiary & encounter phrases wired
    assert "MachineGunn" in data.bestiary_notes["monsters"]
    assert "Quantum improbability" in data.bestiary_notes["monsters"]["MachineGunn"]["ecology"]
    assert "MachineGunn" in data.encounter_phrases["monster_profiles"]
    assert len(data.encounter_phrases["monster_profiles"]["MachineGunn"]["intros"]) >= 3

    # Scaled body archetype (weak to Cleaving +20%)
    mg = _make_machine_gunn()
    assert mg.body_archetype == "scaled"


def test_machine_gunn_sfx_and_attack_routing() -> None:
    data = load_game_data()
    mg = _make_machine_gunn()
    assert pick_monster_encounter_sfx(mg) == "enc_machine_gunn"
    assert "enc_machine_gunn" in data.rules["audio_tracks"]
    assert "monster_machine_gun" in data.rules["audio_tracks"]
    assert os.path.isfile(data.rules["audio_tracks"]["enc_machine_gunn"])
    assert os.path.isfile(data.rules["audio_tracks"]["monster_machine_gun"])

    mg_count = 0
    tail_count = 0
    for atk in mg.attacks:
        phrase = atk["phrase"]
        sfx = pick_monster_attack_sfx(phrase, monster_id=mg.id, monster_name=mg.name)
        anim = classify_monster_attack_anim(phrase)
        if anim == "mon_machine_gun":
            assert sfx == "monster_machine_gun"
            mg_count += 1
        elif anim == "mon_tail_spin":
            assert sfx == "monster_tail"
            tail_count += 1
        else:
            raise AssertionError(f"Unexpected MachineGunn attack routing: {phrase!r} -> ({sfx}, {anim})")
    assert mg_count == 4
    assert tail_count == 2


def test_machine_gunn_sprites_height_and_tailspin_frame() -> None:
    pygame.init()
    pygame.display.set_mode((1, 1))
    data = load_game_data()
    assets = AssetManager(data)
    mg = _make_machine_gunn()

    assert pick_monster_sprite_key(mg.id, mg.name) == "machine_gunn"
    idle_r = assets.get_monster_sprite(mg, flip_x=False)
    idle_l = assets.get_monster_sprite(mg, flip_x=True)
    tail_r = assets.get_monster_attack_sprite(mg, "tail_spin", flip_x=False)
    tail_l = assets.get_monster_attack_sprite(mg, "tail_spin", flip_x=True)

    assert tail_r is not None and tail_l is not None
    # Visible opaque height = 78px total (true skull crown = 68px = +3" over 65px Male Hero)
    assert 76 <= idle_r.get_bounding_rect().height <= 80
    assert idle_r.get_size() == idle_l.get_size()
    assert abs(tail_r.get_bounding_rect().height - idle_r.get_bounding_rect().height) <= 2
    assert tail_r.get_width() > idle_r.get_width()  # extended tail reaches wider cleanly


def test_machine_gunn_combat_anim_kinematics_and_vfx_draw() -> None:
    pygame.init()
    pygame.display.set_mode((1, 1))
    surf = pygame.Surface((320, 240), pygame.SRCALPHA)
    anim = CombatAnimManager()

    # 1. Machine gun burst: mg_burst pose + axial recoil + draws cleanly in both directions
    for flip_x, dst_x in ((False, 3), (True, 1)):
        anim.beats = [
            CombatAnimBeat(
                kind="monster_attack",
                effect_id="mon_machine_gun",
                outcome="hit",
                src_tile=(2, 2),
                dst_tile=(dst_x, 2),
                delay=0.0,
                duration=0.64,
                age=0.04,
            )
        ]
        pose, dx, dy = anim.monster_pose_and_offset()
        assert pose == "mg_burst"
        assert (dx > 0) if flip_x else (dx < 0)  # recoil kicks opposite facing direction
        assert dy <= 0  # recoil kicks slightly up-back along +17.71° barrel bore
        anim.draw_world_vfx(
            surf,
            lambda tx, ty: (int(tx * 56), int(ty * 56)),
            56,
            monster_sprite_box=(100, 70, 81, 81, flip_x),
        )

    # 2. Tail spin: hard snap-cut windup -> tail_spin -> "" and draws HIT (blood) & MISS (lines only) cleanly
    for outcome in ("hit", "miss"):
        beat = CombatAnimBeat(
            kind="monster_attack",
            effect_id="mon_tail_spin",
            outcome=outcome,
            src_tile=(2, 2),
            dst_tile=(1, 2),
            delay=0.0,
            duration=0.50,
            age=0.03,
        )
        anim.beats = [beat]
        assert anim.monster_pose_and_offset()[0] == "windup"
        beat.age = 0.22
        assert anim.monster_pose_and_offset()[0] == "tail_spin"
        anim.draw_world_vfx(
            surf,
            lambda tx, ty: (int(tx * 56), int(ty * 56)),
            56,
            monster_sprite_box=(84, 70, 111, 81, True),
        )
        beat.age = 0.42
        assert anim.monster_pose_and_offset()[0] == ""
