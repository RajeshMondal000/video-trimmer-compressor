"""Player page backed by the reusable libmpv controller."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QProcess, QSignalBlocker, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QInputDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSlider,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from desktop_app.runtime import find_tool
from desktop_app.library.database import Bookmark, Library
from desktop_app.library.tracker import WatchTracker
from desktop_app.preferences import SHORTCUTS, Preferences
from desktop_app.widgets.library_dialog import LibraryDialog
from desktop_app.widgets.preferences_dialog import PreferencesDialog
from desktop_app.player.mpv_controller import LibMPVController
from desktop_app.playlist.service import PLAYLIST_EXT, Item, PlaylistService, scan_folder
from desktop_app.services.audio import AudioService
from desktop_app.services.base import load_settings, save_settings
from desktop_app.services.subtitles import SubtitleService
from desktop_app.services.video import VideoService
from desktop_app.widgets.settings_dialog import SettingsDialog
from desktop_app.widgets.playlist_panel import PlaylistPanel, dropped_paths, format_time

MEDIA_FILTER = (
    "Media files (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.ts *.mts *.mpg *.mpeg "
    "*.wmv *.flv *.ogv *.mp3 *.flac *.wav *.m4a *.aac *.opus *.ogg *.m2ts *.3gp *.wma *.m3u *.m3u8);;"
    "All files (*.*)"
)
PLAYLIST_FILTER = "Playlists (*.m3u8 *.m3u)"
SPEEDS = ("0.25", "0.5", "0.75", "1.0", "1.25", "1.5", "1.75", "2.0", "2.5", "3.0", "4.0")
SEEK_STEPS = (5, 10, 30, 60)
SUBTITLE_FILTER = "Subtitle files (*.srt *.ass *.ssa *.vtt *.sup *.idx);;All files (*.*)"


class SeekSlider(QSlider):
    """Jumps to the clicked position, then drags normally."""

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.width() > 0:
            self.setValue(QStyle.sliderValueFromPosition(
                self.minimum(), self.maximum(), int(event.position().x()), self.width()))
        super().mousePressEvent(event)  # the handle is now under the cursor


class VideoSurface(QFrame):
    """Mouse handling for when libmpv has no video window over the frame."""

    double_clicked = Signal()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()


class PlayerPage(QWidget):
    home_requested = Signal()
    editor_requested = Signal()
    fullscreen_requested = Signal()
    exit_fullscreen_requested = Signal()
    preferences_changed = Signal()

    def __init__(self, parent: QWidget | None = None, state_file: Path | None = None) -> None:
        super().__init__(parent)
        self.controller: LibMPVController | None = None
        self.current_file: Path | None = None
        self._engine_start_attempted = False
        self._shut_down = False
        self._is_seeking = False
        self._muted = False
        self._state = "No media"
        self._seek_step = 10
        self._failed: set[Path] = set()
        self._probe_queue: list[Item] = []
        self._probe: QProcess | None = None
        self.playlist = PlaylistService()
        data_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
        self._state_file = state_file or Path(data_dir) / "last_playlist.m3u8"
        self._settings_file = self._state_file.with_name("settings.json")
        saved = load_settings(self._settings_file)
        self.subtitles = SubtitleService(saved.get("subtitles"))
        self.audio = AudioService(saved.get("audio"))
        self.video = VideoService(saved.get("video"))
        self._settings: SettingsDialog | None = None
        self.preferences = Preferences(self._state_file.with_name("preferences.ini"))
        self.library = Library(self._state_file.with_name("application.db"))
        self.tracker = WatchTracker(self.library)
        self._start_at = 0.0
        self.subtitles.off = not self.preferences.get("subtitles_on")
        self._watch_timer = QTimer(self)
        self._watch_timer.timeout.connect(self._count_watch_time)
        self._watch_timer.start(1000)
        # Coalesce playlist redraws (each one checks every file on disk).
        self._redraw = QTimer(self)
        self._redraw.setSingleShot(True)
        self._redraw.timeout.connect(self._refresh_playlist)

        root = self._root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(9)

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
        self.playlist_button = QPushButton("Playlist")
        self.playlist_button.setCheckable(True)
        self.playlist_button.setChecked(True)
        header.addWidget(self.playlist_button)

        self.edit_button = QPushButton("Edit Current Video ↗")
        self.edit_button.setObjectName("secondaryButton")
        self.edit_button.setToolTip("Trim, cut or compress the video that is playing")
        self.edit_button.clicked.connect(self.editor_requested.emit)
        header.addWidget(self.edit_button)
        self.header = QWidget()
        self.header.setLayout(header)
        header.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.header)

        body = QHBoxLayout()
        column = QVBoxLayout()
        body.addLayout(column, 1)
        self.panel = PlaylistPanel()
        body.addWidget(self.panel)
        root.addLayout(body, 1)

        self.video_surface = VideoSurface()
        self.video_surface.double_clicked.connect(self.fullscreen_requested.emit)
        self.video_surface.setObjectName("videoSurface")
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.video_surface.setMinimumSize(400, 225)
        column.addWidget(self.video_surface, 1)

        self.info_bar = QWidget()
        info_row = QHBoxLayout(self.info_bar)
        info_row.setContentsMargins(0, 0, 0, 0)
        self.file_label = QLabel("")
        self.file_label.setMinimumWidth(1)
        self.file_label.setObjectName("fileLabel")
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status_label = QLabel("No media loaded")
        self.status_label.setObjectName("muted")
        info_row.addWidget(self.file_label, 1)
        info_row.addWidget(self.status_label)
        column.addWidget(self.info_bar)

        self.controls_bar = QWidget()
        bar = QVBoxLayout(self.controls_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        timeline = QHBoxLayout()
        self.position_label = QLabel("00:00:00")
        self.position_label.setObjectName("timeLabel")
        self.position_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.seek_slider = SeekSlider(Qt.Orientation.Horizontal)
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
        bar.addLayout(timeline)

        transport = QHBoxLayout()
        options = QHBoxLayout()
        transport.setSpacing(5)

        def button(text, slot, row, tip="", checkable=False):
            widget = QPushButton(text)
            widget.setObjectName("transport")
            widget.setToolTip(tip)
            widget.setCheckable(checkable)
            widget.clicked.connect(lambda _=False: slot())
            row.addWidget(widget)
            return widget

        self.previous_button = button("⏮", self.play_previous, transport, "Previous (P)")
        self.back_button = button("−10s", lambda: self._seek_relative(-self._seek_step), transport)
        self.play_button = button("▶  Play", self.toggle_play, transport, "Space")
        self.play_button.setObjectName("primaryButton")
        self.play_button.setMinimumWidth(100)
        self.stop_button = button("■", self.stop, transport, "Stop")
        self.forward_button = button("+10s", lambda: self._seek_relative(self._seek_step), transport)
        self.next_button = button("⏭", self.play_next, transport, "Next (N)")
        transport.addStretch(1)
        self.mute_button = button("Mute", self.toggle_mute, transport, "M")
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(70)
        self.volume_slider.setMaximumWidth(120)
        self.volume_slider.valueChanged.connect(self.change_volume)
        transport.addWidget(self.volume_slider)
        self.fullscreen_button = button("⛶", self.fullscreen_requested.emit, transport,
                                        "Fullscreen (F)")

        self.speed_combo = QComboBox()
        self.speed_combo.addItems([f"{speed}×" for speed in SPEEDS])
        self.speed_combo.setCurrentText("1.0×")
        self.speed_combo.currentTextChanged.connect(self.change_speed)
        options.addWidget(self.speed_combo)
        for name in ("audio", "subtitle"):
            tool = QToolButton()
            tool.setText("Audio ▾" if name == "audio" else "Subtitles ▾")
            tool.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(tool)
            menu.setTitle("Audio" if name == "audio" else "Subtitles")
            tool.setMenu(menu)
            options.addWidget(tool)
            setattr(self, f"{name}_button", tool)
            setattr(self, f"{name}_menu", menu)
        button("⚙ Settings", self.show_settings, options, "Subtitles, audio, video (S)")
        options.addStretch(1)
        self.shuffle_button = button("Shuffle", self._toggle_shuffle, options, checkable=True)
        self.repeat_button = button("Repeat: off", self._cycle_repeat, options)
        self.stop_after_button = button("Stop after", self._toggle_stop_after, options,
                                        "Stop after the current file", checkable=True)
        bar.addLayout(transport)
        bar.addLayout(options)
        column.addWidget(self.controls_bar)

        # Keys always reach the shortcuts, never a focused slider or button.
        for kind in (QPushButton, QToolButton, QSlider, QComboBox):
            for widget in self.findChildren(kind):
                widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._set_media_controls_enabled(False)

        self.playlist_button.toggled.connect(self.panel.setVisible)
        self.panel.play_requested.connect(lambda i: self._play_item(self.playlist.select(i)))
        self.panel.remove_requested.connect(self._remove_items)
        self.panel.reorder_requested.connect(self._reorder_items)
        self.panel.files_dropped.connect(lambda paths: self.open_paths(paths, play=False))
        self.panel.add_files_requested.connect(self.add_files_dialog)
        self.panel.add_folder_requested.connect(self.add_folder_dialog)
        self.panel.load_requested.connect(self.load_playlist_dialog)
        self.panel.save_requested.connect(self.save_playlist_dialog)
        self.panel.clear_requested.connect(self._clear_playlist)

        self.volume_slider.setValue(self.preferences.get("volume"))
        self.speed_combo.setCurrentText(f"{self.preferences.get('speed')}×")
        self.playlist_button.setChecked(self.preferences.get("playlist_visible"))
        self._build_empty_track_menus()
        self._shortcuts: list[QShortcut] = []
        self._install_shortcuts()

        self.setAcceptDrops(True)
        self.video_surface.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.video_surface.customContextMenuRequested.connect(lambda _: self._show_context_menu())
        self.panel.setVisible(self.playlist_button.isChecked())
        self._restore_playlist()

    def activate(self) -> None:
        """Initialize libmpv after the native video widget has been realized."""
        if self.controller is not None or self._engine_start_attempted:
            return
        self._engine_start_attempted = True
        QTimer.singleShot(0, self._initialize_controller)

    def _initialize_controller(self) -> None:
        if self.controller is not None or self._shut_down:
            return
        self._engine_start_attempted = True
        try:
            controller = LibMPVController(int(self.video_surface.winId()), self)
            controller.file_started.connect(self._on_file_started)
            controller.file_loaded.connect(self._on_file_loaded)
            controller.file_ended.connect(self._on_file_ended)
            controller.playback_error.connect(self._on_playback_error)
            controller.position_changed.connect(self._on_position)
            controller.duration_changed.connect(self._on_duration)
            controller.paused_changed.connect(self._on_paused)
            controller.muted_changed.connect(self._on_muted)
            controller.tracks_changed.connect(self._refresh_track_menus)
            controller.hwdec_changed.connect(self._on_hwdec)
            controller.mouse_action.connect(self._on_mouse_action)
            controller.set_volume(self.volume_slider.value())
            controller.set_speed(float(self.speed_combo.currentText().rstrip("×")))
            for service in (self.subtitles, self.audio, self.video):
                service.attach(controller)
            self.controller = controller
            self._apply_languages()
        except Exception as exc:
            self.status_label.setText("libmpv runtime unavailable")
            QMessageBox.critical(
                self,
                "Could not initialize libmpv",
                f"The desktop player opened, but libmpv could not initialize.\n\n{exc}\n\n"
                "Check MPV_HOME and the native DLL files.",
            )

    def _set_media_controls_enabled(self, enabled: bool) -> None:
        for widget in (self.back_button, self.stop_button, self.forward_button,
                       self.audio_button, self.subtitle_button, self.seek_slider):
            widget.setEnabled(enabled)

    def _set_state(self, state: str, detail: str = "") -> None:
        self._state = state
        self.status_label.setText(f"{state} · {detail}" if detail else state)
        self.play_button.setText("Ⅱ  Pause" if state in ("Playing", "Loading") else "▶  Play")

    # --- opening and playlist ---
    def _start_dir(self) -> str:
        return str(self.current_file.parent if self.current_file else Path.home())

    def _pick_files(self, title: str) -> list[str]:
        return QFileDialog.getOpenFileNames(self, title, self._start_dir(), MEDIA_FILTER)[0]

    def open_media_dialog(self) -> None:
        self.open_paths(self._pick_files("Open media"))

    def add_files_dialog(self) -> None:
        self.open_paths(self._pick_files("Add to playlist"), play=False)

    def _pick_folder(self) -> list[str]:
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder", self._start_dir())
        return [folder] if folder else []

    def open_folder_dialog(self) -> None:
        self.open_paths(self._pick_folder())

    def add_folder_dialog(self) -> None:
        self.open_paths(self._pick_folder(), play=False)

    def load_playlist_dialog(self) -> None:
        path = QFileDialog.getOpenFileName(self, "Load playlist", self._start_dir(), PLAYLIST_FILTER)[0]
        if path:
            self.open_paths([path], play=False)

    def save_playlist_dialog(self) -> None:
        path = QFileDialog.getSaveFileName(
            self, "Save playlist", str(Path(self._start_dir()) / "playlist.m3u8"), PLAYLIST_FILTER)[0]
        if path:
            try:
                self.playlist.save(path)
            except OSError as exc:
                self._show_error("Could not save playlist", exc)

    def open_paths(self, paths, play: bool = True) -> None:
        """Add files, folders or playlists; optionally play the first new entry."""
        added: list[Item] = []
        try:
            for path in map(Path, paths):
                if path.is_dir():
                    added += self.playlist.add(scan_folder(path))
                elif path.suffix.lower() in PLAYLIST_EXT:
                    added += self.playlist.load(path)
                else:
                    added += self.playlist.add([path])
        except OSError as exc:
            self._show_error("Could not open", exc)
        self._refresh_playlist()
        self._queue_probes(added)
        if play and added:
            self._failed.clear()
            self._play_item(self.playlist.select(self.playlist.items.index(added[0])))

    def load_media(self, file_path: str | Path) -> None:
        self.open_paths([file_path])

    def _play_item(self, item: Item | None, ask: bool = True) -> None:
        if item is None:
            return
        self._refresh_playlist()
        if item.missing:
            self._set_state("Error", "file not found")
            QMessageBox.warning(self, "File not found", f"This file is unavailable:\n{item.path}")
            return
        self._initialize_controller()  # no-op when the engine already exists
        if self.controller is None:
            return
        start = self._choose_start(item, ask)
        self.tracker.end()  # save the outgoing file first
        self._start_at = start
        self.current_file = item.path
        self.file_label.setText(item.name)
        self.file_label.setToolTip(str(item.path))
        self.position_label.setText("00:00:00")
        self.duration_label.setText("00:00:00")
        self.seek_slider.setValue(0)
        self._build_empty_track_menus()
        self._set_state("Loading")
        try:
            self.subtitles.prepare(item.path)
            self.video.clear_loop()
            self.controller.open(item.path)
            self._set_media_controls_enabled(True)
        except Exception as exc:
            self._set_state("Error")
            self._show_error("Could not open media", exc)

    def _choose_start(self, item: Item, ask: bool) -> float:
        mode = self.preferences.get("resume")
        if not ask or mode == "never":
            return 0.0
        self.tracker.flush()
        point = self.tracker.resume_point(item.path, item.duration)
        if not point or mode == "always":
            return point
        if self.controller is not None and self.current_file:
            self.run("Pause failed", self.controller.pause)
        return point if self._ask_resume(point) else 0.0

    def _ask_resume(self, position: float) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Resume playback?")
        box.setText(f"Continue from {format_time(position)}")
        box.addButton("Start from beginning", QMessageBox.ButtonRole.RejectRole)
        resume = box.addButton("Resume", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(resume)
        box.exec()
        return box.clickedButton() is resume

    def play_next(self) -> None:
        self._play_item(self.playlist.next())

    def play_previous(self) -> None:
        self._play_item(self.playlist.previous())

    def _refresh_playlist(self) -> None:
        self.panel.refresh(self.playlist.items, self.playlist.current_index)

    def _remove_items(self, rows: list) -> None:
        self.playlist.remove(rows)
        self._refresh_playlist()

    def _reorder_items(self, order: list) -> None:
        self.playlist.reorder(order)
        self._refresh_playlist()

    def _clear_playlist(self) -> None:
        self.playlist.clear()
        self._probe_queue.clear()
        self._refresh_playlist()

    def _toggle_shuffle(self) -> None:
        self.playlist.shuffle = self.shuffle_button.isChecked()

    def _cycle_repeat(self) -> None:
        modes = self.playlist.REPEAT_MODES
        self.playlist.repeat = modes[(modes.index(self.playlist.repeat) + 1) % len(modes)]
        self.repeat_button.setText(f"Repeat: {self.playlist.repeat}")

    def _toggle_stop_after(self) -> None:
        self.playlist.stop_after_current = self.stop_after_button.isChecked()

    def _restore_playlist(self) -> None:
        try:
            if self._state_file.is_file():
                self._queue_probes(self.playlist.load(self._state_file))
        except OSError:
            pass
        self._refresh_playlist()

    def _queue_probes(self, items: list[Item]) -> None:
        """Read durations with ffprobe (if installed), one file at a time."""
        self._probe_queue += [i for i in items if i.duration is None and not i.missing]
        self._probe_next()

    def _probe_next(self) -> None:
        ffprobe = find_tool("ffprobe")
        if not ffprobe or self._probe is not None or not self._probe_queue or self._shut_down:
            return
        item = self._probe_queue.pop(0)
        process = self._probe = QProcess(self)

        def done(*_):
            try:
                item.duration = float(bytes(process.readAllStandardOutput()).decode().strip())
            except ValueError:
                pass
            self._probe = None
            process.deleteLater()
            self._redraw.start(200)
            self._probe_next()

        process.finished.connect(done)
        process.errorOccurred.connect(
            lambda error: done() if error == QProcess.ProcessError.FailedToStart else None)
        process.start(ffprobe, ["-v", "error", "-show_entries", "format=duration",
                                "-of", "default=nw=1:nk=1", str(item.path)])

    # --- transport ---
    def toggle_play(self) -> None:
        if self.controller is None or self.current_file is None:
            if not self.playlist.items:
                self.open_media_dialog()
                return
            index = max(0, self.playlist.current_index)
            self._play_item(self.playlist.select(index))
            return
        try:
            self.controller.toggle_pause()
        except Exception as exc:
            self._show_error("Playback control failed", exc)

    def stop(self) -> None:
        if self.controller is None or self.current_file is None:
            return
        try:
            self.controller.stop()
            self._set_state("Stopped")
            self.tracker.position = 0.0  # Stop means start over next time
            self.tracker.flush()
        except Exception as exc:
            self._show_error("Stop failed", exc)

    def _seek_relative(self, seconds: float) -> None:
        if self.controller is not None:
            try:
                self.controller.seek(seconds, relative=True)
            except Exception as exc:
                self._show_error("Seek failed", exc)

    def _begin_seek(self) -> None:
        self._is_seeking = True

    def _preview_seek(self, value: int) -> None:
        duration = self.controller.duration if self.controller else 0.0
        target = duration * value / 10000.0
        self.position_label.setText(format_time(target))

    def _finish_seek(self) -> None:
        self._is_seeking = False
        if self.controller is None:
            return
        duration = self.controller.duration
        target = duration * self.seek_slider.value() / 10000.0
        try:
            self.controller.seek(target)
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
            self.controller.set_muted(not self._muted)
            self._on_muted(not self._muted)
        except Exception as exc:
            self._show_error("Could not toggle mute", exc)

    def _need_media(self) -> bool:
        if self.controller is not None and self.controller.is_loaded:
            return True
        QMessageBox.information(self, "No media loaded", "Open a media file first.")
        return False

    def run(self, title: str, action, *args) -> None:
        """Run a feature action and show a readable error if it fails."""
        try:
            action(*args)
        except Exception as exc:
            self._show_error(title, exc)

    def _add_external(self, kind: str, title: str, file_filter: str) -> None:
        if not self._need_media():
            return
        media = self.current_file
        paths = QFileDialog.getOpenFileNames(self, title, str(media.parent), file_filter)[0]
        errors = []
        for path in paths:
            if media != self.current_file:
                return  # playback moved on while the dialog was open
            try:
                self.subtitles.add_file(media, path, kind)
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            QMessageBox.warning(self, title, "\n".join(errors))

    def open_external_subtitle(self) -> None:
        self.subtitles.off = False
        self._add_external("sub", "Load subtitles", SUBTITLE_FILTER)

    def open_external_audio(self) -> None:
        self._add_external("audio", "Load audio track",
                           "Audio (*.mp3 *.aac *.m4a *.flac *.wav *.opus *.ogg *.ac3 *.mka);;All files (*.*)")

    def remove_external(self, kind: str) -> None:
        """Remove the selected external track, or else the last one added."""
        if not self._need_media():
            return
        tracks = [t for t in self.controller.tracks if t["type"] == kind and t.get("external")]
        if not tracks:
            QMessageBox.information(self, "Remove track", "No external track is loaded.")
            return
        track = next((t for t in tracks if t.get("selected")), tracks[-1])
        self.run("Could not remove track", self.subtitles.remove_track, self.current_file, track)

    def select_track(self, key: str, track_id: Any) -> None:
        if self.controller is not None and self.current_file and track_id is not None:
            self.subtitles.select(self.current_file, key, track_id)

    # --- library and preferences ---
    def _count_watch_time(self) -> None:
        if self._state == "Playing":
            self.tracker.tick()

    def add_bookmark(self) -> None:
        if not self._need_media():
            return
        media, position = self.current_file, self.controller.position
        title, ok = QInputDialog.getText(self, "Add bookmark", "Name:",
                                         text=f"Bookmark at {format_time(position)}")
        if ok and title.strip():
            saved = self.library.add_bookmark(media, position, title.strip())
            self.status_label.setText("Bookmark saved" if saved else "Library unavailable")

    def open_bookmark(self, mark: Bookmark) -> None:
        if mark.path == self.current_file and self.controller and self.controller.is_loaded \
                and self._state != "Stopped":
            self.run("Seek failed", self.controller.seek, mark.position, False, True)
            return
        item = self.playlist.add([mark.path])[0]
        self._play_item(self.playlist.select(self.playlist.items.index(item)), ask=False)
        self._start_at = mark.position

    def toggle_favorite(self) -> None:
        if self.current_file:
            value = not self.library.is_favorite(self.current_file)
            self.library.set_favorite(self.current_file, value)
            self.status_label.setText("Added to favorites" if value else "Removed from favorites")

    def load_saved_playlist(self, name: str) -> None:
        paths = self.library.playlist_paths(name)
        self._clear_playlist()
        self.playlist.add(paths)  # missing files stay visible as missing
        self._queue_probes(self.playlist.items)
        self._refresh_playlist()
        self.playlist_button.setChecked(True)

    def show_library(self) -> None:
        self.tracker.flush()
        dialog = LibraryDialog(self)
        dialog.refresh()
        dialog.exec()
        dialog.deleteLater()

    def show_preferences(self) -> None:
        dialog = PreferencesDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def _apply_languages(self) -> None:
        for prop, key in (("slang", "subtitle_language"), ("alang", "audio_language")):
            self.run("Language preference", self.controller.set_property, prop,
                     self.preferences.get(key))

    def apply_preferences(self) -> None:
        self.volume_slider.setValue(self.preferences.get("volume"))
        self.speed_combo.setCurrentText(f"{self.preferences.get('speed')}×")
        self.subtitles.off = not self.preferences.get("subtitles_on")
        if self.controller is not None:
            self._apply_languages()
        self._install_shortcuts()
        self.preferences_changed.emit()

    # --- settings, frames, A-B loop, screenshots ---
    def show_settings(self) -> None:
        self._initialize_controller()
        if self.controller is None:
            return
        if self._settings is None:
            self._settings = SettingsDialog(self)
        else:
            self._settings.rebuild()
        self._settings.show()
        self._settings.raise_()

    def remember_delay(self) -> None:
        if self.current_file:
            self.subtitles.remember_delay(self.current_file)

    def shift_subtitles(self, seconds: float) -> None:
        if self.controller is not None:
            self.subtitles.shift(seconds)
            self.remember_delay()
            self.status_label.setText(f"Subtitle delay {self.subtitles.delay:+.1f} s")

    def step_frame(self, backward: bool = False) -> None:
        if self._need_media():
            self.run("Frame step", self.video.frame, backward)

    def mark_loop(self, index: int) -> None:
        if self._need_media():
            self.run("A-B loop", self.video.mark, index, self.controller.position)
            self.status_label.setText("A-B loop: " + " → ".join(
                "?" if t is None else format_time(t) for t in self.video.ab))

    def clear_loop(self) -> None:
        self.video.clear_loop()
        self.status_label.setText("A-B loop cleared")

    def take_screenshot(self) -> None:
        if not self._need_media():
            return
        try:
            target = self.video.screenshot(self.current_file, self.controller.position)
            self.status_label.setText(f"Saved {target.name}")
            self.status_label.setToolTip(str(target))
        except Exception as exc:
            self._show_error("Screenshot failed", exc)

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
        if language:
            parts.append(language)
        if codec:
            parts.append(codec)
        if track.get("demux-channel-count"):
            parts.append(f"{track['demux-channel-count']} ch")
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

    def _refresh_track_menus(self, tracks: list[dict[str, Any]]) -> None:
        self._build_empty_track_menus()
        if not tracks:
            return

        self.audio_menu.clear()
        audio = [t for t in tracks if t.get("type") == "audio"]
        for track in audio:
            self._add_track_action(self.audio_menu, track, self._select_audio_track)
        if not audio:
            self.audio_menu.addAction("No audio tracks").setEnabled(False)

        self.subtitle_menu.clear()
        subtitles = [t for t in tracks if t.get("type") == "sub"]
        off = QAction("Subtitles off", self.subtitle_menu)
        off.setCheckable(True)
        off.setChecked(not any(t.get("selected") for t in subtitles))
        off.triggered.connect(lambda: self._select_subtitle_track("no"))
        self.subtitle_menu.addAction(off)
        if subtitles:
            self.subtitle_menu.addSeparator()
        for track in subtitles:
            self._add_track_action(self.subtitle_menu, track, self._select_subtitle_track)
        self.subtitle_menu.addSeparator()
        external = self.subtitle_menu.addAction("Load external subtitle…")
        external.triggered.connect(self.open_external_subtitle)

    def _add_track_action(self, menu: QMenu, track: dict[str, Any], select) -> None:
        action = QAction(self._track_label(track), menu)
        action.setCheckable(True)
        action.setChecked(bool(track.get("selected")))
        action.triggered.connect(lambda checked=False, track_id=track.get("id"): select(track_id))
        menu.addAction(action)

    def _select_audio_track(self, track_id: Any) -> None:
        self.select_track("aid", track_id)

    def _select_subtitle_track(self, track_id: Any) -> None:
        self.select_track("sid", track_id)

    def _on_file_started(self) -> None:
        self._set_state("Loading")

    def _on_file_loaded(self) -> None:
        self._set_state("Paused" if self.controller.is_paused else "Playing")
        self.tracker.begin(self.current_file, self.controller.duration)
        if self._start_at:
            self.run("Resume failed", self.controller.seek, self._start_at, False, True)
            self._start_at = 0.0
        self._set_media_controls_enabled(True)
        errors = self.subtitles.restore(self.current_file)
        if errors:
            self.status_label.setToolTip("\n".join(errors))

    def _on_file_ended(self) -> None:
        self._set_state("Ended")
        self.tracker.position = 0.0  # finished: next time start over
        self.tracker.flush()
        finished = self.current_file
        # Deferred so this signal finishes before another file is opened.
        QTimer.singleShot(0, lambda: self._advance(finished))

    def _advance(self, finished: Path | None) -> None:
        if not self._shut_down and self._state == "Ended" and finished == self.current_file:
            self._play_item(self.playlist.next(auto=True), ask=False)

    def _on_playback_error(self, message: str) -> None:
        self._set_state("Error", message)
        self._failed.add(self.current_file)
        item = self.playlist.next()
        if item is not None and item.path not in self._failed:
            self._play_item(item, ask=False)  # skip the bad file and keep playing
        else:
            QMessageBox.warning(self, "Playback error", message)

    def _on_position(self, position: float) -> None:
        if self.tracker.path == self.current_file and self._state in ("Playing", "Paused"):
            self.tracker.position = position
        if self._is_seeking or self.controller is None:
            return
        self.position_label.setText(format_time(position))
        duration = self.controller.duration
        progress = int(position / duration * 10000) if duration > 0 else 0
        with QSignalBlocker(self.seek_slider):
            self.seek_slider.setValue(max(0, min(10000, progress)))

    def _on_duration(self, duration: float) -> None:
        self.duration_label.setText(format_time(duration))
        item = self.playlist.current
        if duration > 0 and item and item.path == self.current_file and item.duration != duration:
            item.duration = duration
            self._redraw.start(200)

    def _on_paused(self, paused: bool) -> None:
        if self.controller is None or not self.controller.is_loaded:
            return
        if not paused:
            self._set_state("Playing")
        elif self._state == "Playing":
            self._set_state("Paused")

    def _on_muted(self, muted: bool) -> None:
        self._muted = muted
        self.mute_button.setText("Unmute" if muted else "Mute")

    def _on_hwdec(self, hwdec: str) -> None:
        self.status_label.setToolTip(f"Hardware decoding: {hwdec}")

    # --- fullscreen and context menu ---
    def set_fullscreen(self, enabled: bool) -> None:
        for widget in (self.header, self.info_bar, self.controls_bar):
            widget.setVisible(not enabled)
        self.panel.setVisible(not enabled and self.playlist_button.isChecked())
        self._root.setContentsMargins(*((0, 0, 0, 0) if enabled else (18, 14, 18, 12)))
        self.video_surface.setProperty("fullscreen", enabled)
        self.video_surface.style().unpolish(self.video_surface)
        self.video_surface.style().polish(self.video_surface)
        self.setFocus()

    def _on_mouse_action(self, action: str) -> None:
        self.window().activateWindow()
        self.setFocus()
        if action == "fullscreen":
            self.fullscreen_requested.emit()
        elif action == "context":
            self._show_context_menu()

    def _set_seek_step(self, seconds: int) -> None:
        self._seek_step = seconds
        self.back_button.setText(f"−{seconds}s")
        self.forward_button.setText(f"+{seconds}s")

    def _build_context_menu(self) -> QMenu:
        menu = QMenu(self)

        def add(target, text, slot, checked=None):
            action = target.addAction(text)
            if checked is not None:
                action.setCheckable(True)
                action.setChecked(checked)
            action.triggered.connect(lambda _=False: slot())

        add(menu, "Play / Pause", self.toggle_play)
        add(menu, "Stop", self.stop)
        add(menu, "Previous", self.play_previous)
        add(menu, "Next", self.play_next)
        seek = menu.addMenu("Seek")
        add(seek, "Back", lambda: self._seek_relative(-self._seek_step))
        add(seek, "Forward", lambda: self._seek_relative(self._seek_step))
        seek.addSeparator()
        for step in SEEK_STEPS:
            add(seek, f"Step {step}s", lambda s=step: self._set_seek_step(s), step == self._seek_step)
        speed = menu.addMenu("Speed")
        for index, value in enumerate(SPEEDS):
            add(speed, f"{value}×", lambda i=index: self.speed_combo.setCurrentIndex(i),
                index == self.speed_combo.currentIndex())
        menu.addMenu(self.audio_menu).setEnabled(self.audio_button.isEnabled())
        menu.addMenu(self.subtitle_menu).setEnabled(self.subtitle_button.isEnabled())
        menu.addSeparator()
        video = menu.addMenu("Video")
        add(video, "Screenshot", self.take_screenshot)
        add(video, "Next frame", self.step_frame)
        add(video, "Previous frame", lambda: self.step_frame(True))
        add(video, "Set loop A", lambda: self.mark_loop(0))
        add(video, "Set loop B", lambda: self.mark_loop(1))
        add(video, "Clear loop", self.clear_loop)
        add(menu, "Settings…", self.show_settings)
        add(menu, "Add bookmark…", self.add_bookmark)
        add(menu, "Favorite", self.toggle_favorite,
            bool(self.current_file and self.library.is_favorite(self.current_file)))
        add(menu, "Library…", self.show_library)
        add(menu, "Preferences…", self.show_preferences)
        add(menu, "Fullscreen", self.fullscreen_requested.emit, self.window().isFullScreen())
        add(menu, "Open media…", self.open_media_dialog)
        add(menu, "Show playlist", self.playlist_button.toggle, self.playlist_button.isChecked())
        add(menu, "Home", self.home_requested.emit)
        return menu

    def _show_context_menu(self) -> None:
        menu = self._build_context_menu()
        menu.exec(QCursor.pos())
        menu.deleteLater()

    def _install_shortcuts(self) -> None:
        for shortcut in self._shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._shortcuts = []
        volume = self.volume_slider
        actions = {
            "play": self.toggle_play,
            "back": lambda: self._seek_relative(-self._seek_step),
            "forward": lambda: self._seek_relative(self._seek_step),
            "volume_up": lambda: volume.setValue(volume.value() + 5),
            "volume_down": lambda: volume.setValue(volume.value() - 5),
            "mute": self.toggle_mute,
            "fullscreen": self.fullscreen_requested.emit,
            "exit_fullscreen": self.exit_fullscreen_requested.emit,
            "next": self.play_next, "previous": self.play_previous,
            "settings": self.show_settings, "screenshot": self.take_screenshot,
            "frame_next": self.step_frame, "frame_previous": lambda: self.step_frame(True),
            "loop_a": lambda: self.mark_loop(0), "loop_b": lambda: self.mark_loop(1),
            "loop_clear": self.clear_loop,
            "subtitle_earlier": lambda: self.shift_subtitles(-0.1),
            "subtitle_later": lambda: self.shift_subtitles(0.1),
            "bookmark": self.add_bookmark, "favorite": self.toggle_favorite,
            "library": self.show_library,
        }
        for action in SHORTCUTS:
            key = self.preferences.shortcut(action)
            if not key:
                continue
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(actions[action])
            self._shortcuts.append(shortcut)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = dropped_paths(event)
        if paths:
            self.open_paths(paths)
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
        self._shut_down = True
        self._watch_timer.stop()
        self._redraw.stop()
        self.tracker.end()
        self.library.close()
        self.preferences.set("playlist_visible", self.playlist_button.isChecked())
        self.preferences.sync()
        try:
            save_settings(self._settings_file, {
                "subtitles": self.subtitles.state, "audio": self.audio.state,
                "video": self.video.state})
        except OSError:
            pass
        if self._settings is not None:
            self._settings.close()
        if self._probe is not None:
            self._probe.blockSignals(True)
            self._probe.kill()
            self._probe.waitForFinished(1000)
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            self.playlist.save(self._state_file)
        except OSError:
            pass
        if self.controller is not None:
            self.controller.close()
            self.controller = None

    def _show_error(self, title: str, error: Exception) -> None:
        QMessageBox.warning(self, title, str(error))
