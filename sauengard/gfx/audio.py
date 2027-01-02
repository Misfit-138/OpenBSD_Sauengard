"""Cross-platform pygame.mixer audio manager with global instant mute & voice-acting channel.

Design highlights:
- Replaces OS-specific `aucat`/`aplay`/`winsound`/`wavplay` subprocess calls
  with a single cross-platform `pygame.mixer` controller (Windows, Linux, OpenBSD).
- Three dedicated channels:
  1. `music` — looping eerie dungeon/town/boss background tracks (`sound/*.wav`)
  2. `sfx`   — one-shot combat/gong/portal sound effects
  3. `voice` — future voice-acted lines (`assets/voice/<voice_id>.ogg` or `.wav`)
- Global instant mute: `toggle_mute()` works from ANY screen or modal and
  immediately silences/resumes music, SFX, and voice with zero lag.
- LFS-safe & headless-safe: detects unpulled Git LFS pointer files and missing
  audio hardware gracefully without ever crashing the game.
"""

from __future__ import annotations

from pathlib import Path
import json

import pygame

from sauengard.core.data_loader import GameData
from sauengard.core.events import AudioEvent


def _is_valid_audio_file(path: Path) -> bool:
    """Return True if file exists and is not an unpulled Git LFS text pointer."""
    if not path.is_file():
        return False
    try:
        header = path.read_bytes()[:32]
    except OSError:
        return False
    if header.startswith(b"version https://git-lfs"):
        return False
    return len(header) >= 12


class AudioManager:
    """Global audio controller supporting music, SFX, voice acting, volume sliders, and instant mute."""

    def __init__(self, data: GameData) -> None:
        self.data = data
        self.sound_dir = data.root / "sound"
        self.voice_dir = data.root / "assets" / "voice"
        self.tracks: dict[str, str] = dict(data.rules.get("audio_tracks", {}))
        self._settings_path = data.root / "saves" / "audio_settings.json"

        self.muted: bool = False
        self.music_volume: float = 0.55
        self.sfx_volume: float = 0.75
        self.voice_volume: float = 0.90
        self._load_volume_settings()

        self._ready: bool = False
        self._current_music_id: str | None = None
        self._music_ducked: bool = False
        self._sfx_cache: dict[str, pygame.mixer.Sound] = {}
        self._loop_sfx_channel: pygame.mixer.Channel | None = None
        self._loop_sfx_id: str | None = None
        self._loop_sfx_scale: float = 1.0
        self._voice_channel: pygame.mixer.Channel | None = None

        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.set_num_channels(8)
            self._loop_sfx_channel = pygame.mixer.Channel(6)
            self._voice_channel = pygame.mixer.Channel(7)
            self._ready = True
        except pygame.error:
            # Headless environment or missing audio device — degrade silently
            self._ready = False

    # Quiet atmospheric tracks (e.g. Deaf One's eerie 'pit' motif) receive a gentle makeup boost
    _MUSIC_TRACK_GAIN: dict[str, float] = {
        "pit": 1.55,
        "deaf_one": 1.55,
    }

    def _effective_music_gain(self) -> float:
        """Perceptual music bus curve (M2) + gentle -3 dB combat ducking (M3) + per-track makeup gain.

        Maps the user's [0.0, 1.0] Music slider smoothly via `(level ** 1.8) * 0.42`
        so 50-65% sits naturally beneath SFX instead of crowding usable range into 1-12%.
        """
        lvl = max(0.0, min(1.0, float(self.music_volume)))
        if lvl <= 0.0:
            return 0.0
        gain = (lvl ** 1.8) * 0.42
        track_boost = self._MUSIC_TRACK_GAIN.get(str(self._current_music_id or ""), 1.0)
        gain *= track_boost
        if self._music_ducked:
            gain *= 0.708  # -3.0 dB automatic combat ducking
        return max(0.0, min(1.0, gain))

    def _apply_music_volume(self) -> None:
        """Push the current effective music gain to pygame.mixer.music."""
        if self._ready and not self.muted:
            try:
                pygame.mixer.music.set_volume(self._effective_music_gain())
            except pygame.error:
                pass

    def set_music_duck(self, ducked: bool) -> None:
        """Toggle gentle -3 dB automatic music ducking during active combat (M3)."""
        flag = bool(ducked)
        if flag == self._music_ducked:
            return
        self._music_ducked = flag
        self._apply_music_volume()

    def _load_volume_settings(self) -> None:
        """Restore persisted Music & Sound FX slider levels if present."""
        if not self._settings_path.is_file():
            return
        try:
            raw = json.loads(self._settings_path.read_text(encoding="utf-8"))
            if "music_volume" in raw:
                self.music_volume = max(0.0, min(1.0, float(raw["music_volume"])))
            if "sfx_volume" in raw:
                self.sfx_volume = max(0.0, min(1.0, float(raw["sfx_volume"])))
        except (OSError, ValueError, TypeError):
            pass

    def _save_volume_settings(self) -> None:
        """Persist Music & Sound FX slider levels cross-platform."""
        try:
            self._settings_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "music_volume": round(self.music_volume, 3),
                "sfx_volume": round(self.sfx_volume, 3),
            }
            self._settings_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError:
            pass

    def set_music_volume(self, level: float, *, persist: bool = True) -> float:
        """Set background music volume in [0.0, 1.0] and apply immediately."""
        self.music_volume = max(0.0, min(1.0, float(level)))
        self._apply_music_volume()
        if persist:
            self._save_volume_settings()
        return self.music_volume

    def set_sfx_volume(self, level: float, *, persist: bool = True) -> float:
        """Set sound effects volume in [0.0, 1.0] and update all cached SFX immediately."""
        self.sfx_volume = max(0.0, min(1.0, float(level)))
        for snd in self._sfx_cache.values():
            try:
                snd.set_volume(self.sfx_volume)
            except pygame.error:
                pass
        if self._ready and self._loop_sfx_channel is not None and self._loop_sfx_id and not self.muted:
            try:
                self._loop_sfx_channel.set_volume(max(0.0, min(1.0, self.sfx_volume * self._loop_sfx_scale)))
            except pygame.error:
                pass
        if persist:
            self._save_volume_settings()
        return self.sfx_volume

    def handle_event(self, event: AudioEvent) -> None:
        """Dispatch an engine AudioEvent to the appropriate channel."""
        if event.channel == "music":
            self.play_music(event.track_id, loop=event.loop)
        elif event.channel == "sfx":
            if event.track_id.startswith("footstep_grass"):
                self.play_sfx(event.track_id, volume_scale=0.24)
            elif event.track_id.startswith("footstep_cobble"):
                self.play_sfx(event.track_id, volume_scale=0.42)
            elif event.track_id.startswith("footstep_"):
                self.play_sfx(event.track_id, volume_scale=0.36)
            elif event.track_id == "hound_happy":
                self.play_sfx(event.track_id, volume_scale=0.68)
            elif event.track_id == "wall_bump":
                self.play_sfx(event.track_id, volume_scale=0.90)
            else:
                self.play_sfx(event.track_id)
        elif event.channel == "voice":
            self.play_voice(event.track_id)

    def _resolve_track_path(self, track_id: str) -> Path:
        """Resolve a track ID to a repo-relative asset path (e.g. assets/audio/*.ogg) or sound/ file."""
        filename = self.tracks.get(track_id, track_id)
        if "/" in filename or "\\" in filename:
            return self.data.root / filename
        return self.sound_dir / filename

    def play_music(self, track_id: str, *, loop: bool = True) -> None:
        """Switch looping background music track cleanly."""
        if track_id == self._current_music_id and not self.muted:
            return
        self._current_music_id = track_id
        if not self._ready or self.muted:
            return
        path = self._resolve_track_path(track_id)
        if not _is_valid_audio_file(path):
            return
        try:
            pygame.mixer.music.load(str(path))
            pygame.mixer.music.set_volume(self._effective_music_gain())
            pygame.mixer.music.play(-1 if loop else 0)
        except pygame.error:
            pass

    def play_sfx(self, track_id: str, *, volume_scale: float = 1.0) -> None:
        """Play a one-shot sound effect if not muted (supports optional distance/ambient attenuation)."""
        if not self._ready or self.muted or self.sfx_volume <= 0.0 or volume_scale <= 0.0:
            return
        path = self._resolve_track_path(track_id)
        if not _is_valid_audio_file(path):
            return
        snd = self._sfx_cache.get(track_id)
        if snd is None:
            try:
                snd = pygame.mixer.Sound(str(path))
                self._sfx_cache[track_id] = snd
            except pygame.error:
                return
        # Gentle mix trim for Shannon's cozy breathing/huff SFX (0.72x across petting, proximity, & celebration)
        track_trim = 0.72 if track_id == "hound_happy" else 1.0
        vol = max(0.0, min(1.0, self.sfx_volume * float(volume_scale) * track_trim))
        ch = snd.play()
        if ch is not None:
            ch.set_volume(vol)
        else:
            snd.set_volume(vol)

    def sfx_duration(self, track_id: str, default: float = 1.35) -> float:
        """Return exact duration in seconds of an SFX track (or default if mixer unavailable)."""
        if not self._ready:
            return default
        snd = self._sfx_cache.get(track_id)
        if snd is None:
            path = self._resolve_track_path(track_id)
            if not _is_valid_audio_file(path):
                return default
            try:
                snd = pygame.mixer.Sound(str(path))
                self._sfx_cache[track_id] = snd
            except pygame.error:
                return default
        try:
            length = float(snd.get_length())
            return length if length > 0.05 else default
        except pygame.error:
            return default

    def stop_sfx(self, track_id: str) -> None:
        """Immediately stop any active playback of a cached SFX track (e.g. skipped stairs transition)."""
        if not self._ready:
            return
        snd = self._sfx_cache.get(track_id)
        if snd is not None:
            try:
                snd.stop()
            except pygame.error:
                pass

    def play_voice(self, voice_id: str) -> None:
        """Play an optional voice-acted line (.ogg, .wav, or .mp3) if present."""
        if not self._ready or self.muted or self._voice_channel is None:
            return
        for ext in (".ogg", ".wav", ".mp3"):
            path = self.voice_dir / f"{voice_id}{ext}"
            if _is_valid_audio_file(path):
                try:
                    self._voice_channel.stop()
                    snd = pygame.mixer.Sound(str(path))
                    snd.set_volume(self.voice_volume)
                    self._voice_channel.play(snd)
                except pygame.error:
                    pass
                return

    def stop_voice(self) -> None:
        """Stop any playing voice line (e.g., when dismissing a cutscene early)."""
        if self._ready and self._voice_channel is not None:
            self._voice_channel.stop()

    def stop_music(self) -> None:
        """Stop active background music and clear the active track ID (e.g., returning to Title)."""
        self._current_music_id = None
        if self._ready:
            pygame.mixer.music.stop()

    def set_looping_sfx(self, track_id: str | None, *, volume_scale: float = 1.0) -> None:
        """Start, update, or stop a gentle looping ambient SFX (e.g., dungeon campfire crackle)."""
        if not track_id:
            self._loop_sfx_id = None
            if self._ready and self._loop_sfx_channel is not None:
                try:
                    self._loop_sfx_channel.stop()
                except pygame.error:
                    pass
            return

        scale = max(0.0, min(1.0, float(volume_scale)))
        already_active = (
            self._loop_sfx_id == track_id
            and self._ready
            and self._loop_sfx_channel is not None
            and self._loop_sfx_channel.get_busy()
        )
        self._loop_sfx_id = track_id
        self._loop_sfx_scale = scale

        if not self._ready or self.muted or self._loop_sfx_channel is None or self.sfx_volume <= 0.0:
            if self._ready and self._loop_sfx_channel is not None:
                try:
                    self._loop_sfx_channel.stop()
                except pygame.error:
                    pass
            return

        vol = max(0.0, min(1.0, self.sfx_volume * scale))
        if already_active:
            try:
                self._loop_sfx_channel.set_volume(vol)
            except pygame.error:
                pass
            return

        path = self._resolve_track_path(track_id)
        if not _is_valid_audio_file(path):
            return
        snd = self._sfx_cache.get(track_id)
        if snd is None:
            try:
                snd = pygame.mixer.Sound(str(path))
                self._sfx_cache[track_id] = snd
            except pygame.error:
                return
        try:
            self._loop_sfx_channel.stop()
            self._loop_sfx_channel.set_volume(vol)
            self._loop_sfx_channel.play(snd, loops=-1)
        except pygame.error:
            pass

    def toggle_mute(self) -> bool:
        """Instantly toggle global audio mute across music, SFX, and voice."""
        self.muted = not self.muted
        if not self._ready:
            return self.muted
        if self.muted:
            pygame.mixer.music.stop()
            pygame.mixer.stop()
        else:
            if self._current_music_id:
                # Restart current music track immediately when unmuted
                track = self._current_music_id
                self._current_music_id = None
                self.play_music(track, loop=True)
            if self._loop_sfx_id:
                loop_id = self._loop_sfx_id
                loop_scale = self._loop_sfx_scale
                self._loop_sfx_id = None
                self.set_looping_sfx(loop_id, volume_scale=loop_scale)
        return self.muted
