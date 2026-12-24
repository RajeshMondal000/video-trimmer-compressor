"""Windows-first PySide6 + libmpv local media player prototype.

This is an isolated prototype. It does not modify or import the existing Flask editor.
The video is rendered by libmpv into a native Qt child window (wid embedding).
"""
from __future__ import annotations

import locale
import os
import sys
import threading
import traceback
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

# PySide/Qt may change numeric locale state. python-mpv documents that libmpv
# requires LC_NUMERIC=C, set after importing Qt and before constructing MPV.
locale.setlocale(locale.LC_NUMERIC, "C")

_DLL_DIRECTORY_HANDLES: list[Any] = []

MEDIA_FILTER = (
    "Media files (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.ts *.mts *.mpg *.mpeg "
    "*.wmv *.flv *.ogv *.mp3 *.flac *.wav *.m4a *.aac *.opus *.ogg);;"
    "All files (*.*)"
)
SUBTITLE_FILTER = "Subtitle files (*.srt *.ass *.ssa *.vtt *.sup *.idx);;All files (*.*)"


def configure_libmpv_runtime() -> Path | None:
    """Add MPV_HOME (or a nearby runtime directory) to Windows DLL lookup paths."""
    candidates: list[Path] = []
    if os.environ.get("MPV_HOME"):
        candidates.append(Path(os.environ["MPV_HOME"]).expanduser())

    app_dir = Path(__file__).resolve().parent
    candidates.extend([app_dir / "runtime", app_dir / "resources" / "mpv"])

    for folder in candidates:
        if not folder.is_dir():
            continue
        dlls = list(folder.glob("libmpv-2.dll")) + list(folder.glob("mpv-2.dll")) + list(folder.glob("mpv-1.dll"))
        if not dlls:
            continue

        folder_text = str(folder.resolve())
        os.environ["PATH"] = folder_text + os.pathsep + os.environ.get("PATH", "")
        if os.name == "nt" and hasattr(os, "add_dll_directory"):
            try:
                _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(folder_text))
            except OSError:
                pass
        return folder.resolve()

    # Do not silently assume the system has a usable DLL. Let the import below
    # provide a useful error if no matching runtime exists in normal DLL paths.
    return None


def import_mpv():
    """Import the python-mpv binding only after Windows DLL paths are configured."""
    configure_libmpv_runtime()
    try:
        import mpv  # type: ignore
    except Exception as exc:
        raise RuntimeError(
            "Could not load the python-mpv binding or libmpv DLL.\n\n"
            "Install the Python requirements, then set MPV_HOME to the folder "
            "containing libmpv-2.dll and its dependent DLLs.\n\n"
            f"Underlying error: {exc}"
        ) from exc
    return mpv


class LibMPVPlayer:
    """Thin application-level adapter around python-mpv."""

    def __init__(self, native_window_id: int) -> None:
        mpv_module = import_mpv()
        try:
            self._mpv = mpv_module.MPV(
                wid=str(int(native_window_id)),
                # The app owns its controls; mpv's own OSC/input are disabled.
                osc=False,
                input_default_bindings=False,
                input_vo_keyboard=False,
                terminal="no",
                idle="yes",
                keep_open="yes",
                # Let mpv select a supported GPU output and hardware decoder.
                vo="gpu",
                hwdec="auto",
                osd_level=0,
                msg_level="all=warn",
            )
        except Exception as exc:
            raise RuntimeError(f"libmpv could not initialize: {exc}") from exc

        # python-mpv dispatches these callbacks on its event thread. The callbacks
        # only touch a threading.Event; Qt widgets are updated by the GUI timer.
        self._loaded_event = threading.Event()
        self._mpv.event_callback("start-file")(self._on_start_file)
        self._mpv.event_callback("file-loaded")(self._on_file_loaded)

    def _on_start_file(self, _event) -> None:
        self._loaded_event.clear()

    def _on_file_loaded(self, _event) -> None:
        self._loaded_event.set()

    @property
    def raw(self):
        return self._mpv

    def open_file(self, path: str) -> None:
        self._loaded_event.clear()
        self._mpv.loadfile(str(Path(path).resolve()), mode="replace")

    def play(self) -> None:
        self._mpv.pause = False

    def pause(self) -> None:
        self._mpv.pause = True

    def toggle_pause(self) -> None:
        self._mpv.pause = not bool(self._mpv.pause)

    def stop(self) -> None:
        self._mpv.command("stop")

    def seek_seconds(self, seconds: float) -> None:
        self._mpv.seek(max(0.0, float(seconds)), "absolute")

    def seek_relative(self, seconds: float) -> None:
        self._mpv.seek(float(seconds), "relative")

    def set_speed(self, speed: float) -> None:
        self._mpv.speed = float(speed)

    def set_volume(self, volume: int) -> None:
        self._mpv.volume = max(0, min(100, int(volume)))

    def set_muted(self, muted: bool) -> None:
        self._mpv.mute = bool(muted)

    def add_subtitle(self, path: str) -> None:
        # mpv's sub-add command selects the new subtitle by default.
        self._mpv.sub_add(str(Path(path).resolve()), flags="select")

    def set_audio_track(self, track_id: int | str) -> None:
        self._mpv.aid = track_id

    def set_subtitle_track(self, track_id: int | str) -> None:
        self._mpv.sid = track_id

    def tracks(self) -> list[dict[str, Any]]:
        value = self._mpv.track_list
        return value if isinstance(value, list) else []

    def position_seconds(self) -> float:
        value = self._mpv.time_pos
        return max(0.0, float(value)) if value is not None else 0.0

    def duration_seconds(self) -> float:
        value = self._mpv.duration
        return max(0.0, float(value)) if value is not None else 0.0

    def paused(self) -> bool:
        return bool(self._mpv.pause)

    def file_loaded(self) -> bool:
        return self._loaded_event.is_set()

    def hwdec_current(self) -> str:
        value = self._mpv.hwdec_current
        return str(value) if value else "software / not reported"

    def close(self) -> None:
        try:
            self._mpv.terminate()
        except Exception:
            pass


class PlayerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Video Trimmer & Compressor — Player Prototype")
        self.resize(1180, 780)
        self.setMinimumSize(820, 540)

        self.player: LibMPVPlayer | None = None
        self.current_file: Path | None = None
        self.pending_subtitle: Path | None = None
        self.last_track_signature: tuple[Any, ...] | None = None
        self.is_seeking = False
        self.was_muted = False
        self._initialized = False

        root = QWidget(self)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(18, 16, 18, 14)
        root_layout.setSpacing(12)
        self.setCentralWidget(root)

        # Header
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("PLAYER")
        title.setObjectName("appTitle")
        subtitle = QLabel("Local media playback powered by libmpv")
        subtitle.setObjectName("muted")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)
        self.open_button = QPushButton("Open media")
        self.open_button.clicked.connect(self.open_media)
        self.open_button.setObjectName("primaryButton")
        header.addWidget(self.open_button)
        root_layout.addLayout(header)

        # Native child surface. libmpv receives this widget's Win32 HWND as wid.
        self.video_surface = QFrame()
        self.video_surface.setObjectName("videoSurface")
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.video_surface.setMinimumSize(640, 360)
        root_layout.addWidget(self.video_surface, 1)

        # Media title/status
        metadata_row = QHBoxLayout()
        self.file_label = QLabel("No media loaded")
        self.file_label.setObjectName("fileLabel")
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("muted")
        metadata_row.addWidget(self.file_label, 1)
        metadata_row.addWidget(self.status_label)
        root_layout.addLayout(metadata_row)

        # Timeline
        timeline = QHBoxLayout()
        self.position_label = QLabel("00:00:00")
        self.position_label.setObjectName("timeLabel")
        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.sliderPressed.connect(self._begin_seek)
        self.seek_slider.sliderMoved.connect(self._preview_seek)
        self.seek_slider.sliderReleased.connect(self._finish_seek)
        self.duration_label = QLabel("00:00:00")
        self.duration_label.setObjectName("timeLabel")
        timeline.addWidget(self.position_label)
        timeline.addWidget(self.seek_slider, 1)
        timeline.addWidget(self.duration_label)
        root_layout.addLayout(timeline)

        # Main transport controls
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.back_button = QPushButton("−10s")
        self.back_button.clicked.connect(lambda: self._seek_relative(-10))
        self.play_button = QPushButton("Play")
        self.play_button.setObjectName("primaryButton")
        self.play_button.clicked.connect(self.toggle_play)
        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(self.stop)
        self.forward_button = QPushButton("+10s")
        self.forward_button.clicked.connect(lambda: self._seek_relative(10))
        for button in (self.back_button, self.play_button, self.stop_button, self.forward_button):
            controls.addWidget(button)

        controls.addSpacing(14)
        controls.addWidget(QLabel("Speed"))
        from PySide6.QtWidgets import QComboBox
        self.speed_combo = QComboBox()
        self.speed_combo.addItems(["0.25×", "0.5×", "0.75×", "1.0×", "1.25×", "1.5×", "1.75×", "2.0×"])
        self.speed_combo.setCurrentText("1.0×")
        self.speed_combo.currentTextChanged.connect(self.change_speed)
        controls.addWidget(self.speed_combo)

        controls.addSpacing(10)
        self.audio_button = QToolButton()
        self.audio_button.setText("Audio tracks ▾")
        self.audio_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.audio_menu = QMenu(self.audio_button)
        self.audio_button.setMenu(self.audio_menu)
        controls.addWidget(self.audio_button)

        self.subtitle_button = QToolButton()
        self.subtitle_button.setText("Subtitles ▾")
        self.subtitle_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.subtitle_menu = QMenu(self.subtitle_button)
        self.subtitle_button.setMenu(self.subtitle_menu)
        controls.addWidget(self.subtitle_button)

        controls.addStretch(1)
        controls.addWidget(QLabel("Volume"))
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(70)
        self.volume_slider.setMaximumWidth(130)
        self.volume_slider.valueChanged.connect(self.change_volume)
        controls.addWidget(self.volume_slider)
        self.mute_button = QPushButton("Mute")
        self.mute_button.clicked.connect(self.toggle_mute)
        controls.addWidget(self.mute_button)
        self.fullscreen_button = QPushButton("Fullscreen")
        self.fullscreen_button.clicked.connect(self.toggle_fullscreen)
        controls.addWidget(self.fullscreen_button)
        root_layout.addLayout(controls)

        self.help_label = QLabel(
            "Shortcuts: Space play/pause · ←/→ seek 5s · ↑/↓ volume · M mute · F fullscreen"
        )
        self.help_label.setObjectName("muted")
        root_layout.addWidget(self.help_label)

        self._install_shortcuts()
        self._build_empty_track_menus()

        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.refresh_player_state)
        self.timer.start()

        self.setStyleSheet("""
            QMainWindow, QWidget { background: #11151c; color: #e7ebf2; font-family: Segoe UI; font-size: 10pt; }
            #appTitle { color: #f3f6fb; font-size: 19pt; font-weight: 700; letter-spacing: 1px; }
            #muted { color: #8e9aaa; font-size: 9pt; }
            #videoSurface { background: #05070a; border: 1px solid #293342; border-radius: 8px; }
            #fileLabel { color: #e4e9f0; font-weight: 600; }
            #timeLabel { color: #c7d0dc; font-family: Consolas; font-size: 9pt; min-width: 72px; }
            QPushButton, QToolButton, QComboBox {
                background: #222b38; color: #e7ebf2; border: 1px solid #344154;
                border-radius: 6px; padding: 8px 11px; min-height: 18px;
            }
            QPushButton:hover, QToolButton:hover, QComboBox:hover { background: #2c394a; }
            QPushButton:pressed, QToolButton:pressed { background: #17212e; }
            #primaryButton { background: #2469c7; border-color: #347fdc; color: white; font-weight: 600; }
            #primaryButton:hover { background: #2d79dc; }
            QSlider::groove:horizontal { height: 5px; background: #303b4b; border-radius: 2px; }
            QSlider::sub-page:horizontal { background: #3987e8; border-radius: 2px; }
            QSlider::handle:horizontal { background: #e7f0ff; width: 13px; margin: -5px 0; border-radius: 6px; }
            QMenu { background: #202936; color: #e7ebf2; border: 1px solid #39475a; padding: 5px; }
            QMenu::item { padding: 7px 26px 7px 12px; border-radius: 4px; }
            QMenu::item:selected { background: #2e5f99; }
        """)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt event name
        super().showEvent(event)
        if not self._initialized:
            self._initialized = True
            # Create the native HWND only after Qt has shown the widget, then give
            # that HWND to libmpv using its documented Windows wid embedding path.
            QTimer.singleShot(0, self.initialize_player)

    def initialize_player(self) -> None:
        try:
            native_id = int(self.video_surface.winId())
            self.player = LibMPVPlayer(native_id)
            self.player.set_volume(self.volume_slider.value())
            self.status_label.setText(f"libmpv ready · hardware decoding: {self.player.hwdec_current()}")
        except Exception as exc:
            details = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            self.status_label.setText("libmpv runtime unavailable")
            QMessageBox.critical(
                self,
                "libmpv could not start",
                f"The player window opened, but libmpv could not initialize.\n\n{details}\n\n"
                "See README.md for the Windows runtime setup.",
            )

    def _install_shortcuts(self) -> None:
        shortcuts = [
            ("Space", self.toggle_play),
            ("Left", lambda: self._seek_relative(-5)),
            ("Right", lambda: self._seek_relative(5)),
            ("Up", lambda: self.volume_slider.setValue(min(100, self.volume_slider.value() + 5))),
            ("Down", lambda: self.volume_slider.setValue(max(0, self.volume_slider.value() - 5))),
            ("M", self.toggle_mute),
            ("F", self.toggle_fullscreen),
        ]
        for key, callback in shortcuts:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(callback)
            # Keep a reference so the shortcut remains alive.
            setattr(self, f"_shortcut_{key.replace('+', '_').replace(' ', '_')}", shortcut)

    def _build_empty_track_menus(self) -> None:
        self.audio_menu.clear()
        self.subtitle_menu.clear()
        audio_none = self.audio_menu.addAction("No audio track")
        audio_none.setEnabled(False)
        sub_none = self.subtitle_menu.addAction("No subtitle tracks")
        sub_none.setEnabled(False)
        self.subtitle_menu.addSeparator()
        add_external = self.subtitle_menu.addAction("Load external subtitle…")
        add_external.triggered.connect(self.open_external_subtitle)

    def open_media(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Open local media", str(Path.home()), MEDIA_FILTER
        )
        if not file_path:
            return
        self.load_media(file_path)

    def load_media(self, file_path: str) -> None:
        if self.player is None:
            QMessageBox.warning(self, "Player not ready", "libmpv has not initialized yet.")
            return
        path = Path(file_path).expanduser().resolve()
        if not path.is_file():
            QMessageBox.warning(self, "File not found", f"The selected media file does not exist:\n{path}")
            return
        try:
            self.player.open_file(str(path))
            self.current_file = path
            self.pending_subtitle = None
            self.file_label.setText(path.name)
            self.status_label.setText("Opening media…")
            self.last_track_signature = None
            self._build_empty_track_menus()
        except Exception as exc:
            QMessageBox.critical(self, "Could not open media", str(exc))

    def toggle_play(self) -> None:
        if self.player is None:
            return
        try:
            self.player.toggle_pause()
        except Exception as exc:
            self._show_error("Playback control failed", exc)

    def stop(self) -> None:
        if self.player is None:
            return
        try:
            self.player.stop()
            self.play_button.setText("Play")
        except Exception as exc:
            self._show_error("Stop failed", exc)

    def _seek_relative(self, seconds: float) -> None:
        if self.player is not None:
            try:
                self.player.seek_relative(seconds)
            except Exception as exc:
                self._show_error("Seek failed", exc)

    def _begin_seek(self) -> None:
        self.is_seeking = True

    def _preview_seek(self, value: int) -> None:
        self.position_label.setText(self._format_time(value))

    def _finish_seek(self) -> None:
        self.is_seeking = False
        if self.player is not None:
            try:
                self.player.seek_seconds(self.seek_slider.value() / 1000.0)
            except Exception as exc:
                self._show_error("Seek failed", exc)

    def change_speed(self, text: str) -> None:
        if self.player is None:
            return
        try:
            speed = float(text.lower().replace("×", "").replace("x", ""))
            self.player.set_speed(speed)
        except Exception as exc:
            self._show_error("Could not change playback speed", exc)

    def change_volume(self, value: int) -> None:
        if self.player is not None:
            try:
                self.player.set_volume(value)
            except Exception as exc:
                self._show_error("Could not change volume", exc)

    def toggle_mute(self) -> None:
        if self.player is None:
            return
        try:
            self.was_muted = not self.was_muted
            self.player.set_muted(self.was_muted)
            self.mute_button.setText("Unmute" if self.was_muted else "Mute")
        except Exception as exc:
            self._show_error("Could not toggle mute", exc)

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
            self.fullscreen_button.setText("Fullscreen")
        else:
            self.showFullScreen()
            self.fullscreen_button.setText("Exit fullscreen")

    def open_external_subtitle(self) -> None:
        if self.player is None or self.current_file is None:
            QMessageBox.information(self, "No media loaded", "Open a media file before adding subtitles.")
            return
        subtitle_path, _ = QFileDialog.getOpenFileName(
            self, "Load external subtitle", str(self.current_file.parent), SUBTITLE_FILTER
        )
        if not subtitle_path:
            return
        self.pending_subtitle = Path(subtitle_path).resolve()
        self.status_label.setText(f"Waiting to load subtitle: {self.pending_subtitle.name}")

    @staticmethod
    def _track_label(track: dict[str, Any]) -> str:
        track_type = str(track.get("type", "track")).upper()
        track_id = track.get("id", "?")
        title = str(track.get("title") or "")
        lang = str(track.get("lang") or "")
        codec = str(track.get("codec") or "")
        external = bool(track.get("external", False))
        parts = [f"{track_type} {track_id}"]
        if title:
            parts.append(title)
        elif lang:
            parts.append(lang)
        if codec:
            parts.append(codec)
        if external:
            parts.append("external")
        if track.get("selected"):
            parts.append("selected")
        return " · ".join(parts)

    def _refresh_track_menus(self) -> None:
        if self.player is None:
            return
        try:
            tracks = self.player.tracks()
            signature = tuple(
                (
                    item.get("id"), item.get("type"), item.get("title"), item.get("lang"),
                    item.get("codec"), item.get("selected"), item.get("external"),
                )
                for item in tracks if isinstance(item, dict)
            )
            if signature == self.last_track_signature:
                return
            self.last_track_signature = signature

            self.audio_menu.clear()
            audio_tracks = [t for t in tracks if isinstance(t, dict) and t.get("type") == "audio"]
            if not audio_tracks:
                action = self.audio_menu.addAction("No audio tracks")
                action.setEnabled(False)
            else:
                for track in audio_tracks:
                    action = QAction(self._track_label(track), self.audio_menu)
                    action.setCheckable(True)
                    action.setChecked(bool(track.get("selected")))
                    action.triggered.connect(
                        lambda checked=False, track_id=track.get("id"): self._select_audio_track(track_id)
                    )
                    self.audio_menu.addAction(action)

            self.subtitle_menu.clear()
            off_action = QAction("Subtitles off", self.subtitle_menu)
            off_action.setCheckable(True)
            try:
                off_action.setChecked(str(self.player.raw.sid) == "no")
            except Exception:
                pass
            off_action.triggered.connect(lambda: self._select_subtitle_track("no"))
            self.subtitle_menu.addAction(off_action)
            subtitle_tracks = [t for t in tracks if isinstance(t, dict) and t.get("type") == "sub"]
            if subtitle_tracks:
                self.subtitle_menu.addSeparator()
                for track in subtitle_tracks:
                    action = QAction(self._track_label(track), self.subtitle_menu)
                    action.setCheckable(True)
                    action.setChecked(bool(track.get("selected")))
                    action.triggered.connect(
                        lambda checked=False, track_id=track.get("id"): self._select_subtitle_track(track_id)
                    )
                    self.subtitle_menu.addAction(action)
            self.subtitle_menu.addSeparator()
            add_external = self.subtitle_menu.addAction("Load external subtitle…")
            add_external.triggered.connect(self.open_external_subtitle)
        except Exception:
            # Track metadata may briefly be unavailable while a file is opening.
            return

    def _select_audio_track(self, track_id: Any) -> None:
        if self.player is not None and track_id is not None:
            try:
                self.player.set_audio_track(track_id)
            except Exception as exc:
                self._show_error("Could not select audio track", exc)

    def _select_subtitle_track(self, track_id: Any) -> None:
        if self.player is not None:
            try:
                self.player.set_subtitle_track(track_id)
            except Exception as exc:
                self._show_error("Could not select subtitle track", exc)

    def _try_load_pending_subtitle(self) -> None:
        if self.player is None or self.pending_subtitle is None:
            return
        try:
            # Use mpv's file-loaded event rather than core-idle: core-idle also
            # becomes true when playback is paused, which is a valid state for
            # adding a subtitle after the media has loaded.
            if not self.player.file_loaded():
                return
            path = self.pending_subtitle
            self.player.add_subtitle(str(path))
            self.pending_subtitle = None
            self.status_label.setText(f"Loaded subtitle: {path.name}")
            self.last_track_signature = None
            self._refresh_track_menus()
        except Exception as exc:
            self.pending_subtitle = None
            self._show_error("Could not load subtitle", exc)

    def refresh_player_state(self) -> None:
        if self.player is None:
            return
        try:
            position_ms = int(self.player.position_seconds() * 1000)
            duration_ms = int(self.player.duration_seconds() * 1000)
            self.position_label.setText(self._format_time(position_ms))
            self.duration_label.setText(self._format_time(duration_ms))
            if not self.is_seeking:
                with QSignalBlocker(self.seek_slider):
                    self.seek_slider.setRange(0, max(0, duration_ms))
                    self.seek_slider.setValue(min(position_ms, duration_ms) if duration_ms else position_ms)

            self.play_button.setText("Play" if self.player.paused() else "Pause")
            self._try_load_pending_subtitle()
            self._refresh_track_menus()

            if self.current_file:
                hwdec = self.player.hwdec_current()
                self.status_label.setText(f"libmpv · {hwdec}")
        except Exception as exc:
            self.status_label.setText(f"Player state unavailable: {exc}")

    @staticmethod
    def _format_time(milliseconds: int) -> str:
        seconds = max(0, int(milliseconds / 1000))
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    def _show_error(self, title: str, error: Exception) -> None:
        QMessageBox.warning(self, title, str(error))

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt event name
        self.timer.stop()
        if self.player is not None:
            self.player.close()
            self.player = None
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Video Trimmer & Compressor — Player Prototype")
    window = PlayerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
