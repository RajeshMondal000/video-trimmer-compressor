"""Player page backed by the reusable libmpv controller."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from desktop_app.player.mpv_controller import LibMPVController

MEDIA_FILTER = (
    "Media files (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.ts *.mts *.mpg *.mpeg "
    "*.wmv *.flv *.ogv *.mp3 *.flac *.wav *.m4a *.aac *.opus *.ogg);;"
    "All files (*.*)"
)
SUBTITLE_FILTER = "Subtitle files (*.srt *.ass *.ssa *.vtt *.sup *.idx);;All files (*.*)"


class PlayerPage(QWidget):
    home_requested = Signal()
    editor_requested = Signal()
    fullscreen_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller: LibMPVController | None = None
        self.current_file: Path | None = None
        self.pending_subtitle: Path | None = None
        self._engine_start_attempted = False
        self._is_seeking = False
        self._muted = False
        self._last_track_signature: tuple[Any, ...] | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 17, 22, 16)
        root.setSpacing(11)

        header = QHBoxLayout()
        self.home_button = QPushButton("← Home")
        self.home_button.setObjectName("secondaryButton")
        self.home_button.clicked.connect(self.home_requested.emit)
        header.addWidget(self.home_button)

        heading = QVBoxLayout()
        title = QLabel("VIDEO PLAYER")
        title.setObjectName("pageTitle")
        subtitle = QLabel("Local media playback powered by libmpv")
        subtitle.setObjectName("muted")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        header.addLayout(heading, 1)

        self.open_button = QPushButton("＋  Open Media")
        self.open_button.setObjectName("primaryButton")
        self.open_button.clicked.connect(self.open_media_dialog)
        header.addWidget(self.open_button)

        self.edit_button = QPushButton("Edit Video ↗")
        self.edit_button.setObjectName("secondaryButton")
        self.edit_button.setToolTip("Open the Editor destination (desktop integration is a later stage)")
        self.edit_button.clicked.connect(self.editor_requested.emit)
        header.addWidget(self.edit_button)
        root.addLayout(header)

        self.video_surface = QFrame()
        self.video_surface.setObjectName("videoSurface")
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.video_surface.setMinimumSize(480, 270)
        root.addWidget(self.video_surface, 1)

        info_row = QHBoxLayout()
        self.file_label = QLabel("No media loaded")
        self.file_label.setObjectName("fileLabel")
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status_label = QLabel("Player is ready")
        self.status_label.setObjectName("muted")
        info_row.addWidget(self.file_label, 1)
        info_row.addWidget(self.status_label)
        root.addLayout(info_row)

        timeline = QHBoxLayout()
        self.position_label = QLabel("00:00:00")
        self.position_label.setObjectName("timeLabel")
        self.position_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 10000)
        self.seek_slider.setEnabled(False)
        self.seek_slider.sliderPressed.connect(self._begin_seek)
        self.seek_slider.sliderMoved.connect(self._preview_seek)
        self.seek_slider.sliderReleased.connect(self._finish_seek)
        self.duration_label = QLabel("00:00:00")
        self.duration_label.setObjectName("timeLabel")
        self.duration_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        timeline.addWidget(self.position_label)
        timeline.addWidget(self.seek_slider, 1)
        timeline.addWidget(self.duration_label)
        root.addLayout(timeline)

        controls = QHBoxLayout()
        controls.setSpacing(7)
        self.back_button = QPushButton("−10s")
        self.back_button.clicked.connect(lambda: self._seek_relative(-10))
        self.play_button = QPushButton("▶  Play")
        self.play_button.setObjectName("primaryButton")
        self.play_button.setMinimumWidth(112)
        self.play_button.clicked.connect(self.toggle_play)
        self.stop_button = QPushButton("■  Stop")
        self.stop_button.clicked.connect(self.stop)
        self.forward_button = QPushButton("+10s")
        self.forward_button.clicked.connect(lambda: self._seek_relative(10))
        for button in (self.back_button, self.play_button, self.stop_button, self.forward_button):
            button.setEnabled(False)
            controls.addWidget(button)

        controls.addSpacing(8)
        speed_label = QLabel("Speed")
        speed_label.setObjectName("muted")
        controls.addWidget(speed_label)
        self.speed_combo = QComboBox()
        self.speed_combo.addItems([
            "0.25×", "0.5×", "0.75×", "1.0×", "1.25×", "1.5×",
            "1.75×", "2.0×", "2.5×", "3.0×", "4.0×",
        ])
        self.speed_combo.setCurrentText("1.0×")
        self.speed_combo.setEnabled(False)
        self.speed_combo.currentTextChanged.connect(self.change_speed)
        controls.addWidget(self.speed_combo)

        self.audio_button = QToolButton()
        self.audio_button.setText("Audio ▾")
        self.audio_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.audio_menu = QMenu(self.audio_button)
        self.audio_button.setMenu(self.audio_menu)
        self.audio_button.setEnabled(False)
        controls.addWidget(self.audio_button)

        self.subtitle_button = QToolButton()
        self.subtitle_button.setText("Subtitles ▾")
        self.subtitle_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.subtitle_menu = QMenu(self.subtitle_button)
        self.subtitle_button.setMenu(self.subtitle_menu)
        self.subtitle_button.setEnabled(False)
        controls.addWidget(self.subtitle_button)

        controls.addStretch(1)
        volume_label = QLabel("Volume")
        volume_label.setObjectName("muted")
        controls.addWidget(volume_label)
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(70)
        self.volume_slider.setMaximumWidth(125)
        self.volume_slider.setEnabled(False)
        self.volume_slider.valueChanged.connect(self.change_volume)
        controls.addWidget(self.volume_slider)
        self.mute_button = QPushButton("Mute")
        self.mute_button.setEnabled(False)
        self.mute_button.clicked.connect(self.toggle_mute)
        controls.addWidget(self.mute_button)
        self.fullscreen_button = QPushButton("⛶")
        self.fullscreen_button.setToolTip("Toggle fullscreen (F)")
        self.fullscreen_button.setEnabled(False)
        self.fullscreen_button.clicked.connect(self.fullscreen_requested.emit)
        controls.addWidget(self.fullscreen_button)
        root.addLayout(controls)

        help_text = QLabel(
            "Space: play/pause   ·   ←/→: seek 5s   ·   ↑/↓: volume   ·   M: mute   ·   F: fullscreen   ·   Ctrl+O: open media"
        )
        help_text.setObjectName("muted")
        root.addWidget(help_text)

        self._build_empty_track_menus()
        self._install_shortcuts()

        self._state_timer = QTimer(self)
        self._state_timer.setInterval(200)
        self._state_timer.timeout.connect(self.refresh_state)

        self.setAcceptDrops(True)

    def activate(self) -> None:
        """Initialize libmpv after the native video widget has been realized."""
        if self.controller is not None or self._engine_start_attempted:
            return
        self._engine_start_attempted = True
        QTimer.singleShot(0, self._initialize_controller)

    def _initialize_controller(self) -> None:
        try:
            native_id = int(self.video_surface.winId())
            self.controller = LibMPVController(native_id, self)
            self.controller.file_loaded.connect(self._on_file_loaded)
            self.controller.file_started.connect(self._on_file_started)
            self.controller.file_ended.connect(self._on_file_ended)
            self.controller.set_volume(self.volume_slider.value())
            self._state_timer.start()
            self._set_media_controls_enabled(False)
            self.status_label.setText("libmpv ready · open a local media file")
        except Exception as exc:
            self.status_label.setText("libmpv runtime unavailable")
            QMessageBox.critical(
                self,
                "Could not initialize libmpv",
                f"The desktop player opened, but libmpv could not initialize.\n\n{exc}\n\n"
                "Check MPV_HOME and the native DLL files. See DESKTOP_STAGE_1A.md.",
            )

    def _set_media_controls_enabled(self, enabled: bool) -> None:
        for widget in (
            self.back_button, self.play_button, self.stop_button, self.forward_button,
            self.speed_combo, self.audio_button, self.subtitle_button,
            self.volume_slider, self.mute_button, self.fullscreen_button,
        ):
            widget.setEnabled(enabled)
        self.seek_slider.setEnabled(enabled)

    def open_media_dialog(self) -> None:
        start_dir = str(self.current_file.parent) if self.current_file else str(Path.home())
        file_path, _ = QFileDialog.getOpenFileName(self, "Open local media", start_dir, MEDIA_FILTER)
        if file_path:
            self.load_media(file_path)

    def load_media(self, file_path: str | Path) -> None:
        if self.controller is None:
            self.activate()
            QMessageBox.information(self, "Player starting", "The playback engine is initializing. Please try opening the file again in a moment.")
            return
        path = Path(file_path).expanduser().resolve()
        if not path.is_file():
            QMessageBox.warning(self, "File not found", f"The selected media file does not exist:\n{path}")
            return
        try:
            self.controller.open_file(path)
            self.current_file = path
            self.pending_subtitle = None
            self.file_label.setText(path.name)
            self.file_label.setToolTip(str(path))
            self.status_label.setText("Opening media…")
            self.position_label.setText("00:00:00")
            self.duration_label.setText("00:00:00")
            self.seek_slider.setValue(0)
            self._last_track_signature = None
            self._build_empty_track_menus()
            self._set_media_controls_enabled(True)
        except Exception as exc:
            QMessageBox.critical(self, "Could not open media", str(exc))

    def toggle_play(self) -> None:
        if self.controller is None or self.current_file is None:
            self.open_media_dialog()
            return
        try:
            self.controller.toggle_pause()
        except Exception as exc:
            self._show_error("Playback control failed", exc)

    def stop(self) -> None:
        if self.controller is None:
            return
        try:
            self.controller.stop()
            self.play_button.setText("▶  Play")
        except Exception as exc:
            self._show_error("Stop failed", exc)

    def _seek_relative(self, seconds: float) -> None:
        if self.controller is not None:
            try:
                self.controller.seek_relative(seconds)
            except Exception as exc:
                self._show_error("Seek failed", exc)

    def _begin_seek(self) -> None:
        self._is_seeking = True

    def _preview_seek(self, value: int) -> None:
        duration = self.controller.get_duration() if self.controller else 0.0
        target = duration * value / 10000.0
        self.position_label.setText(self._format_time(target))

    def _finish_seek(self) -> None:
        self._is_seeking = False
        if self.controller is None:
            return
        duration = self.controller.get_duration()
        target = duration * self.seek_slider.value() / 10000.0
        try:
            self.controller.seek_absolute(target)
        except Exception as exc:
            self._show_error("Seek failed", exc)

    def change_speed(self, text: str) -> None:
        if self.controller is None:
            return
        try:
            speed = float(text.lower().replace("×", "").replace("x", ""))
            self.controller.set_speed(speed)
        except Exception as exc:
            self._show_error("Could not change playback speed", exc)

    def change_volume(self, value: int) -> None:
        if self.controller is not None:
            try:
                self.controller.set_volume(value)
            except Exception as exc:
                self._show_error("Could not change volume", exc)

    def toggle_mute(self) -> None:
        if self.controller is None:
            return
        try:
            self._muted = not self._muted
            self.controller.set_muted(self._muted)
            self.mute_button.setText("Unmute" if self._muted else "Mute")
        except Exception as exc:
            self._show_error("Could not toggle mute", exc)

    def open_external_subtitle(self) -> None:
        if self.controller is None or self.current_file is None:
            QMessageBox.information(self, "No media loaded", "Open a media file before adding subtitles.")
            return
        subtitle_path, _ = QFileDialog.getOpenFileName(
            self,
            "Load external subtitle",
            str(self.current_file.parent),
            SUBTITLE_FILTER,
        )
        if not subtitle_path:
            return
        self.pending_subtitle = Path(subtitle_path).resolve()
        if self.controller.is_file_loaded():
            self._try_load_pending_subtitle()
        else:
            self.status_label.setText(f"Waiting to load subtitle: {self.pending_subtitle.name}")

    @staticmethod
    def _track_label(track: dict[str, Any]) -> str:
        track_type = str(track.get("type", "track")).upper()
        track_id = track.get("id", "?")
        title = str(track.get("title") or "")
        language = str(track.get("lang") or "")
        codec = str(track.get("codec") or "")
        external = bool(track.get("external", False))
        parts = [f"{track_type} {track_id}"]
        if title:
            parts.append(title)
        elif language:
            parts.append(language)
        if codec:
            parts.append(codec)
        if external:
            parts.append("external")
        if track.get("selected"):
            parts.append("selected")
        return " · ".join(parts)

    def _build_empty_track_menus(self) -> None:
        self.audio_menu.clear()
        self.subtitle_menu.clear()
        audio_none = self.audio_menu.addAction("No audio tracks loaded")
        audio_none.setEnabled(False)
        subtitle_none = self.subtitle_menu.addAction("No subtitle tracks loaded")
        subtitle_none.setEnabled(False)
        self.subtitle_menu.addSeparator()
        external = self.subtitle_menu.addAction("Load external subtitle…")
        external.triggered.connect(self.open_external_subtitle)

    def _refresh_track_menus(self) -> None:
        if self.controller is None:
            return
        try:
            tracks = self.controller.get_tracks()
            signature = tuple(
                (
                    item.get("id"), item.get("type"), item.get("title"), item.get("lang"),
                    item.get("codec"), item.get("selected"), item.get("external"),
                )
                for item in tracks if isinstance(item, dict)
            )
            if signature == self._last_track_signature:
                return
            self._last_track_signature = signature

            self.audio_menu.clear()
            audio_tracks = [t for t in tracks if isinstance(t, dict) and t.get("type") == "audio"]
            if not audio_tracks:
                no_audio = self.audio_menu.addAction("No audio tracks")
                no_audio.setEnabled(False)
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
            off = QAction("Subtitles off", self.subtitle_menu)
            off.setCheckable(True)
            try:
                off.setChecked(str(self.controller.raw.sid) == "no")
            except Exception:
                pass
            off.triggered.connect(lambda: self._select_subtitle_track("no"))
            self.subtitle_menu.addAction(off)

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
            external = self.subtitle_menu.addAction("Load external subtitle…")
            external.triggered.connect(self.open_external_subtitle)
        except Exception:
            # Track metadata may be unavailable briefly during a file transition.
            return

    def _select_audio_track(self, track_id: Any) -> None:
        if self.controller is not None and track_id is not None:
            try:
                self.controller.set_audio_track(track_id)
            except Exception as exc:
                self._show_error("Could not select audio track", exc)

    def _select_subtitle_track(self, track_id: Any) -> None:
        if self.controller is not None:
            try:
                self.controller.set_subtitle_track(track_id)
            except Exception as exc:
                self._show_error("Could not select subtitle track", exc)

    def _try_load_pending_subtitle(self) -> None:
        if self.controller is None or self.pending_subtitle is None or not self.controller.is_file_loaded():
            return
        path = self.pending_subtitle
        try:
            self.controller.add_subtitle(path)
            self.pending_subtitle = None
            self.status_label.setText(f"Loaded subtitle: {path.name}")
            self._last_track_signature = None
            self._refresh_track_menus()
        except Exception as exc:
            self.pending_subtitle = None
            self._show_error("Could not load subtitle", exc)

    def _on_file_started(self) -> None:
        self._last_track_signature = None
        self.status_label.setText("Opening media…")

    def _on_file_loaded(self) -> None:
        self.status_label.setText("Media loaded")
        self._last_track_signature = None
        self._set_media_controls_enabled(True)
        self._try_load_pending_subtitle()
        self._refresh_track_menus()

    def _on_file_ended(self) -> None:
        self.play_button.setText("▶  Play")
        self.status_label.setText("Playback ended")

    def refresh_state(self) -> None:
        if self.controller is None:
            return
        try:
            position = self.controller.get_position()
            duration = self.controller.get_duration()
            if not self._is_seeking:
                self.position_label.setText(self._format_time(position))
                progress = int((position / duration) * 10000) if duration > 0 else 0
                with QSignalBlocker(self.seek_slider):
                    self.seek_slider.setValue(max(0, min(10000, progress)))
            self.duration_label.setText(self._format_time(duration))
            self.play_button.setText("▶  Play" if self.controller.is_paused() else "Ⅱ  Pause")
            self._try_load_pending_subtitle()
            self._refresh_track_menus()
            if self.current_file and self.controller.is_file_loaded():
                self.status_label.setText(f"libmpv · hwdec: {self.controller.get_hwdec_status()}")
        except Exception as exc:
            self.status_label.setText(f"Player state unavailable: {exc}")

    def _install_shortcuts(self) -> None:
        bindings = [
            ("Space", self.toggle_play),
            ("Left", lambda: self._seek_relative(-5)),
            ("Right", lambda: self._seek_relative(5)),
            ("Up", lambda: self.volume_slider.setValue(min(100, self.volume_slider.value() + 5))),
            ("Down", lambda: self.volume_slider.setValue(max(0, self.volume_slider.value() - 5))),
            ("M", self.toggle_mute),
            ("F", self.fullscreen_requested.emit),
        ]
        self._shortcuts: list[QShortcut] = []
        for key, callback in bindings:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.load_media(paths[0])
            event.acceptProposedAction()
        else:
            event.ignore()

    def deactivate(self) -> None:
        """Pause when navigating away; preserve media and its current position."""
        if self.controller is not None and self.current_file is not None:
            try:
                self.controller.pause()
            except Exception:
                pass

    def shutdown(self) -> None:
        self._state_timer.stop()
        if self.controller is not None:
            self.controller.close()
            self.controller = None

    @staticmethod
    def _format_time(seconds: float) -> str:
        total = max(0, int(seconds))
        hours, remainder = divmod(total, 3600)
        minutes, secs = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    def _show_error(self, title: str, error: Exception) -> None:
        QMessageBox.warning(self, title, str(error))
