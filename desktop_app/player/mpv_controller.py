"""Qt playback service around libmpv.

python-mpv invokes callbacks on its own event thread. Those callbacks only emit
``_mpv_message``, a queued signal, so all state changes and public signals happen
on the thread that owns the controller (the Qt main thread).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal, Slot

from desktop_app.player.mpv_runtime import load_mpv_module, require_c_numeric_locale

OBSERVED = ("time-pos", "duration", "pause", "mute", "eof-reached",
            "track-list", "aid", "sid", "hwdec-current")
TRACK_KEYS = ("id", "type", "title", "lang", "codec", "selected", "external",
              "external-filename", "demux-channel-count", "demux-channels")


class PlaybackError(RuntimeError):
    """A playback command failed."""


class LibMPVController(QObject):
    """Owns exactly one libmpv instance."""

    file_started = Signal()
    file_loaded = Signal()
    file_ended = Signal()
    playback_error = Signal(str)
    position_changed = Signal(float)
    duration_changed = Signal(float)
    paused_changed = Signal(bool)
    muted_changed = Signal(bool)
    tracks_changed = Signal(list)
    hwdec_changed = Signal(str)

    mouse_action = Signal(str)  # "click", "fullscreen" or "context"

    _mpv_message = Signal(str, object)

    def __init__(self, native_window_id: int, parent: QObject | None = None,
                 mpv_module: Any = None) -> None:
        super().__init__(parent)
        module = mpv_module or load_mpv_module()
        self._events = module.MpvEventID
        self._mpv = None
        self._path: Path | None = None
        self._active = False  # a file is opening or open
        self._loaded = False
        self._eof = False
        self._paused = False
        self._position = 0.0
        self._duration = 0.0
        self._tracks: list[dict[str, Any]] = []
        self._mpv_message.connect(self._handle_message, Qt.ConnectionType.QueuedConnection)

        try:
            require_c_numeric_locale()
            self._mpv = module.MPV(
                wid=str(int(native_window_id)), osc=False,
                input_default_bindings=False, input_vo_keyboard=False,
                terminal="no", idle="yes", keep_open="yes", vo="gpu",
                hwdec="auto", osd_level=0, msg_level="all=warn",
            )
            self._mpv.register_event_callback(self._on_event)
            for name in OBSERVED:
                self._mpv.observe_property(name, self._on_property)
            # The embedded video window receives the mouse, so libmpv reports it.
            for button, action in (("MBTN_LEFT", "click"), ("MBTN_LEFT_DBL", "fullscreen"),
                                   ("MBTN_RIGHT", "context")):
                self._mpv.command("keybind", button, f"script-message vtc {action}")
        except Exception as exc:
            self.close()
            raise PlaybackError(f"libmpv could not initialize: {exc}") from exc

    # --- libmpv event thread: forward only, never touch state or widgets ---
    def _on_event(self, event: Any) -> None:
        kind = event.event_id.value
        if kind == self._events.START_FILE:
            self._mpv_message.emit("start-file", None)
        elif kind == self._events.FILE_LOADED:
            self._mpv_message.emit("file-loaded", None)
        elif kind == self._events.END_FILE:
            # Copy now: the event memory is only valid during this callback.
            data = event.data
            self._mpv_message.emit("end-file", (data.reason, data.error))

        elif kind == getattr(self._events, "CLIENT_MESSAGE", None):
            args = [a.decode() if isinstance(a, bytes) else a for a in event.data.args]
            if len(args) == 2 and args[0] == "vtc":
                self._mpv_message.emit("mouse", args[1])

    def _on_property(self, name: str, value: Any) -> None:
        # Strings and track data are re-read on the main thread.
        if name in ("time-pos", "duration", "pause", "mute", "eof-reached"):
            self._mpv_message.emit(name, value)
        else:
            self._mpv_message.emit(name, None)

    # --- Qt main thread ---
    @Slot(str, object)
    def _handle_message(self, name: str, value: Any) -> None:
        if self._mpv is None:
            return  # queued message arriving after close()
        if name == "time-pos":
            self._position = max(0.0, float(value or 0))
            self.position_changed.emit(self._position)
        elif name == "duration":
            self._duration = max(0.0, float(value or 0))
            self.duration_changed.emit(self._duration)
        elif name == "pause":
            self._paused = bool(value)
            self.paused_changed.emit(self._paused)
        elif name == "mute":
            self.muted_changed.emit(bool(value))
        elif name == "eof-reached":
            # With keep_open, natural completion does not produce end-file.
            self._eof = bool(value)
            if self._eof:
                self.file_ended.emit()
        elif name in ("track-list", "aid", "sid"):
            self._update_tracks()
        elif name == "hwdec-current":
            current = self._read("hwdec_current")
            self.hwdec_changed.emit(str(current) if current else "software / not reported")
        elif name == "mouse":
            self.mouse_action.emit(value)
        elif name == "start-file":
            self._loaded = False
            self.file_started.emit()
        elif name == "file-loaded":
            self._loaded = True
            self._update_tracks()
            self.file_loaded.emit()
        elif name == "end-file":
            self._handle_end_file(*value)

    def _handle_end_file(self, reason: int, error: int) -> None:
        # 0 = EOF, 4 = error. Stop/replace/quit reasons are intentional.
        if reason not in (0, 4):
            return
        self._active = self._loaded = False
        if reason == 4:
            name = self._path.name if self._path else "media"
            self.playback_error.emit(f"Could not play {name} (mpv error {error}).")
        else:
            self.file_ended.emit()

    def _read(self, attribute: str) -> Any:
        try:
            return getattr(self._mpv, attribute)
        except Exception:
            return None  # temporarily unavailable during file transitions

    def _update_tracks(self) -> None:
        raw = self._read("track_list")
        tracks = [{key: item.get(key) for key in TRACK_KEYS}
                  for item in (raw or []) if isinstance(item, dict)]
        if tracks != self._tracks:
            self._tracks = tracks
            self.tracks_changed.emit(self.tracks)

    def _run(self, action) -> None:
        if self._mpv is None:
            raise PlaybackError("The player is closed.")
        try:
            action(self._mpv)
        except Exception as exc:
            raise PlaybackError(str(exc)) from exc

    # --- commands ---
    def open(self, file_path: str | Path) -> None:
        path = Path(file_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Media file does not exist: {path}")

        def load(player):
            player.loadfile(str(path), mode="replace")
            player.pause = False

        self._run(load)
        self._path = path
        self._active = True
        self._loaded = self._eof = False
        self._position = self._duration = 0.0
        self._tracks = []
        self._paused = False
        self.paused_changed.emit(False)

    def play(self) -> None:
        if not self._active:
            if self._path:
                self.open(self._path)  # replay after stop or error
            return
        if self._eof:
            self.seek(0)
            self._eof = False
        self._run(lambda player: setattr(player, "pause", False))
        self._paused = False

    def pause(self) -> None:
        self._run(lambda player: setattr(player, "pause", True))
        self._paused = True

    def toggle_pause(self) -> None:
        if not self._active or self._paused or self._eof:
            self.play()
        else:
            self.pause()

    def stop(self) -> None:
        self._run(lambda player: player.command("stop"))
        self._active = self._loaded = self._eof = False
        self._position = self._duration = 0.0
        self.position_changed.emit(0.0)
        self.duration_changed.emit(0.0)
        self._update_tracks()

    def seek(self, seconds: float, relative: bool = False) -> None:
        if not self._loaded:
            return
        target = float(seconds) if relative else max(0.0, float(seconds))
        self._run(lambda player: player.seek(target, "relative" if relative else "absolute"))

    def set_speed(self, speed: float) -> None:
        value = max(0.1, min(4.0, float(speed)))
        self._run(lambda player: setattr(player, "speed", value))

    def set_volume(self, volume: int) -> None:
        value = max(0, min(100, int(volume)))
        self._run(lambda player: setattr(player, "volume", value))

    def set_muted(self, muted: bool) -> None:
        self._run(lambda player: setattr(player, "mute", bool(muted)))

    def set_audio_track(self, track_id: int | str) -> None:
        self._run(lambda player: setattr(player, "aid", track_id))

    def set_subtitle_track(self, track_id: int | str) -> None:
        self._run(lambda player: setattr(player, "sid", track_id))

    def add_subtitle(self, subtitle_path: str | Path) -> None:
        path = Path(subtitle_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Subtitle file does not exist: {path}")
        self._run(lambda player: player.sub_add(str(path), flags="select"))

    # --- generic access for the feature services ---
    def set_property(self, name: str, value: Any) -> None:
        self._run(lambda player: setattr(player, name.replace("-", "_"), value))

    def get_property(self, name: str) -> Any:
        return self._read(name.replace("-", "_"))

    def command(self, *args: Any) -> None:
        self._run(lambda player: player.command(*args))

    # --- cached state ---
    @property
    def position(self) -> float:
        return self._position

    @property
    def duration(self) -> float:
        return self._duration

    @property
    def tracks(self) -> list[dict[str, Any]]:
        return [dict(track) for track in self._tracks]

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def close(self) -> None:
        """Terminate libmpv. Safe to call repeatedly; main thread only."""
        player, self._mpv = self._mpv, None
        self._active = self._loaded = False
        if player is not None:
            try:
                player.terminate()
            except Exception:
                pass
