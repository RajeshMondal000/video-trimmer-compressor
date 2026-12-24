"""Application-level libmpv controller.

This module owns libmpv initialization and exposes a Qt-friendly interface. UI
pages should not access the python-mpv object directly except for advanced
features that are deliberately added to this controller later.
"""
from __future__ import annotations

import locale
import os
from pathlib import Path
import threading
from typing import Any

from PySide6.QtCore import QObject, Signal

# python-mpv/libmpv expects LC_NUMERIC=C. Set it after Qt has been imported and
# before constructing the first mpv.MPV instance (python-mpv's documented Qt
# embedding requirement).
try:
    locale.setlocale(locale.LC_NUMERIC, "C")
except locale.Error:
    # Locale changes are platform-dependent; libmpv initialization will provide
    # the actionable error if the runtime cannot operate correctly.
    pass

_DLL_DIRECTORY_HANDLES: list[Any] = []


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def configure_libmpv_runtime() -> Path | None:
    """Configure Windows DLL lookup and return the selected runtime directory.

    Resolution order:
      1. MPV_HOME environment variable
      2. project-local resources/mpv or runtime/mpv directories
      3. the previous prototype's local runtime directory
      4. C:\\tools\\libmpv (used by the setup instructions)
      5. normal Windows DLL/PATH lookup
    """
    root = _project_root()
    candidates: list[Path] = []
    configured = os.environ.get("MPV_HOME", "").strip()
    if configured:
        candidates.append(Path(configured).expanduser())

    candidates.extend([
        root / "resources" / "mpv",
        root / "runtime" / "mpv",
        root / "libmpv-player-prototype" / "runtime",
        Path(r"C:\tools\libmpv"),
    ])

    checked: set[str] = set()
    for folder in candidates:
        try:
            resolved = folder.resolve()
        except OSError:
            continue
        key = os.path.normcase(str(resolved))
        if key in checked:
            continue
        checked.add(key)
        if not resolved.is_dir():
            continue

        dll_names = ("libmpv-2.dll", "mpv-2.dll", "mpv-1.dll")
        if not any((resolved / dll_name).is_file() for dll_name in dll_names):
            continue

        folder_text = str(resolved)
        os.environ["PATH"] = folder_text + os.pathsep + os.environ.get("PATH", "")
        if os.name == "nt" and hasattr(os, "add_dll_directory"):
            try:
                _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(folder_text))
            except OSError:
                pass
        return resolved

    return None


def _load_mpv_module():
    """Import python-mpv only after configuring native DLL search paths."""
    runtime_dir = configure_libmpv_runtime()
    try:
        import mpv  # type: ignore
    except Exception as exc:
        hint = (
            "Install the desktop dependencies with `pip install -r "
            "desktop_requirements.txt`, then set MPV_HOME to the folder "
            "containing libmpv-2.dll and its dependent DLLs."
        )
        if runtime_dir is None:
            hint += " No project-local runtime or C:\\tools\\libmpv runtime was detected."
        raise RuntimeError(f"Could not load python-mpv/libmpv. {hint}\n\nUnderlying error: {exc}") from exc
    return mpv


class LibMPVController(QObject):
    """Thin Qt-aware controller around python-mpv."""

    file_loaded = Signal()
    file_started = Signal()
    file_ended = Signal()
    playback_error = Signal(str)

    def __init__(self, native_window_id: int, parent: QObject | None = None) -> None:
        super().__init__(parent)
        mpv_module = _load_mpv_module()
        self._loaded_event = threading.Event()
        self._closed = False

        try:
            self._mpv = mpv_module.MPV(
                wid=str(int(native_window_id)),
                osc=False,
                input_default_bindings=False,
                input_vo_keyboard=False,
                terminal="no",
                idle="yes",
                keep_open="yes",
                vo="gpu",
                hwdec="auto",
                osd_level=0,
                msg_level="all=warn",
            )
            self._mpv.event_callback("start-file")(self._on_start_file)
            self._mpv.event_callback("file-loaded")(self._on_file_loaded)
            self._mpv.event_callback("end-file")(self._on_file_ended)
        except Exception as exc:
            raise RuntimeError(f"libmpv could not initialize: {exc}") from exc

    @property
    def raw(self):
        """Advanced escape hatch; prefer controller methods for normal UI code."""
        return self._mpv

    def _on_start_file(self, _event) -> None:
        self._loaded_event.clear()
        self.file_started.emit()

    def _on_file_loaded(self, _event) -> None:
        self._loaded_event.set()
        self.file_loaded.emit()

    def _on_file_ended(self, _event) -> None:
        self.file_ended.emit()

    def open_file(self, file_path: str | Path) -> None:
        path = Path(file_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Media file does not exist: {path}")
        self._loaded_event.clear()
        self._mpv.loadfile(str(path), mode="replace")

    def play(self) -> None:
        self._mpv.pause = False

    def pause(self) -> None:
        self._mpv.pause = True

    def toggle_pause(self) -> None:
        self._mpv.pause = not bool(self._mpv.pause)

    def stop(self) -> None:
        self._mpv.command("stop")
        self._loaded_event.clear()

    def seek_absolute(self, seconds: float) -> None:
        self._mpv.seek(max(0.0, float(seconds)), "absolute")

    def seek_relative(self, seconds: float) -> None:
        self._mpv.seek(float(seconds), "relative")

    def set_speed(self, speed: float) -> None:
        self._mpv.speed = max(0.1, min(4.0, float(speed)))

    def set_volume(self, volume: int) -> None:
        self._mpv.volume = max(0, min(100, int(volume)))

    def set_muted(self, muted: bool) -> None:
        self._mpv.mute = bool(muted)

    def add_subtitle(self, subtitle_path: str | Path) -> None:
        path = Path(subtitle_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Subtitle file does not exist: {path}")
        self._mpv.sub_add(str(path), flags="select")

    def set_audio_track(self, track_id: int | str) -> None:
        self._mpv.aid = track_id

    def set_subtitle_track(self, track_id: int | str) -> None:
        self._mpv.sid = track_id

    def get_tracks(self) -> list[dict[str, Any]]:
        tracks = self._mpv.track_list
        return tracks if isinstance(tracks, list) else []

    def get_position(self) -> float:
        value = self._mpv.time_pos
        return max(0.0, float(value)) if value is not None else 0.0

    def get_duration(self) -> float:
        value = self._mpv.duration
        return max(0.0, float(value)) if value is not None else 0.0

    def is_paused(self) -> bool:
        return bool(self._mpv.pause)

    def is_file_loaded(self) -> bool:
        return self._loaded_event.is_set()

    def get_hwdec_status(self) -> str:
        value = self._mpv.hwdec_current
        return str(value) if value else "software / not reported"

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._mpv.terminate()
        except Exception:
            pass
