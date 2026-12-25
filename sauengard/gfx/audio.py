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
    """Global audio controller supporting music, SFX, voice acting, and instant mute."""

    def __init__(self, data: GameData) -> None:
        self.data = data
        self.sound_dir = data.root / "sound"
        self.voice_dir = data.root / "assets" / "voice"
        self.tracks: dict[str, str] = dict(data.rules.get("audio_tracks", {}))

        self.muted: bool = False
        self.music_volume: float = 0.55
        self.sfx_volume: float = 0.75
        self.voice_volume: float = 0.90

        self._ready: bool = False
        self._current_music_id: str | None = None
        self._sfx_cache: dict[str, pygame.mixer.Sound] = {}
        self._voice_channel: pygame.mixer.Channel | None = None

        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.set_num_channels(8)
            self._voice_channel = pygame.mixer.Channel(7)
            self._ready = True
        except pygame.error:
            # Headless environment or missing audio device — degrade silently
            self._ready = False

    def handle_event(self, event: AudioEvent) -> None:
        """Dispatch an engine AudioEvent to the appropriate channel."""
        if event.channel == "music":
            self.play_music(event.track_id, loop=event.loop)
        elif event.channel == "sfx":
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
            pygame.mixer.music.set_volume(self.music_volume)
            pygame.mixer.music.play(-1 if loop else 0)
        except pygame.error:
            pass

    def play_sfx(self, track_id: str) -> None:
        """Play a one-shot sound effect if not muted (supports assets/audio, assets/sfx, and sound/ paths)."""
        if not self._ready or self.muted:
            return
        path = self._resolve_track_path(track_id)
        if not _is_valid_audio_file(path):
            return
        snd = self._sfx_cache.get(track_id)
        if snd is None:
            try:
                snd = pygame.mixer.Sound(str(path))
                snd.set_volume(self.sfx_volume)
                self._sfx_cache[track_id] = snd
            except pygame.error:
                return
        snd.play()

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

    def toggle_mute(self) -> bool:
        """Instantly toggle global audio mute across music, SFX, and voice."""
        self.muted = not self.muted
        if not self._ready:
            return self.muted
        if self.muted:
            pygame.mixer.music.stop()
            pygame.mixer.stop()
        elif self._current_music_id:
            # Restart current music track immediately when unmuted
            track = self._current_music_id
            self._current_music_id = None
            self.play_music(track, loop=True)
        return self.muted
