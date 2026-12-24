"""Application preferences in an INI file under the application-data directory."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings

DEFAULTS = {
    "volume": 70, "speed": "1.0", "subtitle_language": "", "audio_language": "",
    "subtitles_on": True, "resume": "ask", "theme": "dark", "playlist_visible": True,
}
# action id -> (label, default key)
SHORTCUTS = {
    "play": ("Play / pause", "Space"), "back": ("Seek back", "Left"),
    "forward": ("Seek forward", "Right"), "volume_up": ("Volume up", "Up"),
    "volume_down": ("Volume down", "Down"), "mute": ("Mute", "M"),
    "fullscreen": ("Fullscreen", "F"), "exit_fullscreen": ("Exit fullscreen", "Escape"),
    "next": ("Next file", "N"), "previous": ("Previous file", "P"),
    "settings": ("Playback settings", "S"), "screenshot": ("Screenshot", "C"),
    "frame_next": ("Next frame", "."), "frame_previous": ("Previous frame", ","),
    "loop_a": ("Set loop A", "["), "loop_b": ("Set loop B", "]"),
    "loop_clear": ("Clear loop", "\\"), "subtitle_earlier": ("Subtitles earlier", "Z"),
    "subtitle_later": ("Subtitles later", "X"), "bookmark": ("Add bookmark", "B"),
    "favorite": ("Toggle favorite", "D"), "library": ("Open library", "L"),
}


class Preferences:
    def __init__(self, path: str | Path) -> None:
        self._store = QSettings(str(path), QSettings.Format.IniFormat)

    def get(self, key: str):
        default = DEFAULTS[key]
        try:
            return self._store.value(key, default, type=type(default))
        except (TypeError, ValueError):
            return default

    def set(self, key: str, value) -> None:
        self._store.setValue(key, value)

    def shortcut(self, action: str) -> str:
        return str(self._store.value(f"shortcuts/{action}", SHORTCUTS[action][1]))

    def set_shortcuts(self, keys: dict[str, str]) -> None:
        used = [k.lower() for k in keys.values() if k]
        if len(used) != len(set(used)):
            raise ValueError("Two actions use the same key.")
        for action, key in keys.items():
            self._store.setValue(f"shortcuts/{action}", key)

    def reset_shortcuts(self) -> None:
        self._store.remove("shortcuts")

    def blob(self, key: str):
        return self._store.value(key)

    def sync(self) -> None:
        self._store.sync()
