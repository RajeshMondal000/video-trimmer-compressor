"""Native video editor: libmpv preview, cut timeline and FFmpeg export."""
from __future__ import annotations

import time
from bisect import bisect
from copy import copy
from datetime import datetime
from html import escape
from datetime import datetime
from html import escape
from pathlib import Path

from PySide6.QtCore import QProcess, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QListWidgetItem, QScrollArea, QSlider,
    QLabel, QListWidget, QMenu, QScrollBar, QMessageBox, QProgressBar, QPushButton, QSpinBox, QVBoxLayout,
    QSplitter, QTabWidget, QWidget)

from desktop_app.player.mpv_controller import LibMPVController
from desktop_app.runtime import data_dir, find_tool
from desktop_app.services.projects import load_slots, save_slot
from desktop_app.widgets.resources import ResourcePanel
from desktop_app.services.ingest import MediaIngestion
from desktop_app.services.export import NO_WINDOW, Settings, build_command, estimate_mb, kept_segments, probe
from desktop_app.pages.player_page import SeekSlider, VideoSurface
from desktop_app.widgets.overlay import ControlsOverlay, icon
from desktop_app.widgets.timeline import GAP, Timeline

VIDEO_FILTER = "Video files (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.wmv *.flv *.ts);;All files (*.*)"


def clock(seconds: float) -> str:
    minutes, rest = divmod(seconds, 60)
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours:02}:{minutes:02}:{rest:06.3f}"


STYLE = """
QWidget { background:#0f1115; color:#e6e6e6; font-family:Arial; }
QFrame#card, QFrame#card QLabel { background:#151922; }
QFrame#card { border:1px solid #2a2f3a; border-radius:6px; }
QFrame#card QLabel { border:0; }
QPushButton#blue { background:#2b6cb0; border-radius:5px; padding:7px 11px; font-weight:bold; }
QPushButton#blue:hover { background:#2c5282; }
QPushButton#plain { background:#202633; border:1px solid #3a4252; border-radius:4px; padding:5px 10px; }
QComboBox, QSpinBox, QListWidget { background:#202633; border:1px solid #3a4252; border-radius:4px; padding:3px; }
QSlider::groove:horizontal { height:6px; background:#2a2f3a; border-radius:3px; }
QSlider::handle:horizontal { width:14px; margin:-4px 0; border-radius:7px; background:#4ea7ff; }
QScrollArea { border:0; }
QTabWidget::pane { border:1px solid #2a2f3a; border-radius:6px; }
QTabBar::tab { background:#151922; padding:9px 6px; border:0; border-bottom:2px solid transparent; }
QSplitter::handle:horizontal { background:#2a2f3a; margin:0 3px; }
QPushButton::menu-indicator { image:none; }
QTabBar::tab:selected { border-bottom:2px solid #4ea7ff; font-weight:bold; }
"""


class Clip:
    def __init__(self, info) -> None:
        self.info, self.mode = info, "keep"
        self.markers, self.selected = [], [False]  # one flag per section
        self.undo, self.redo, self.preset = [], [], None

    @property
    def ranges(self):
        bounds = [0.0, *self.markers, self.info.duration]
        return [(bounds[i], bounds[i + 1]) for i, chosen in enumerate(self.selected) if chosen]

    def state(self):
        return list(self.markers), list(self.selected)

    def restore(self, state) -> None:
        self.markers[:], self.selected[:] = state

    def segments(self):
        return kept_segments(self.info.duration, self.ranges, self.mode)


class EditorPage(QWidget):
    home_requested = Signal()
    player_requested = Signal()
    open_in_player = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.clips: list[Clip] = []
        self.clip: Clip | None = None
        self.controller = None
        self._engine_failed = False
        self._jobs: list = []
        self._process: QProcess | None = None

        self.setStyleSheet(STYLE)

        def button(text, slot, row, name="blue"):
            widget = QPushButton(text)
            widget.setObjectName(name)
            widget.clicked.connect(lambda *_: slot())
            row.addWidget(widget)
            return widget

        def card(title, column):
            box = QFrame()
            box.setObjectName("card")
            layout = QVBoxLayout(box)
            if title:
                layout.addWidget(QLabel(f"<b>{title}</b>"))
            column.addWidget(box)
            return layout

        def combo(label, items, layout):
            widget = QComboBox()
            for text, value in items:
                widget.addItem(text, value)
            if label:
                layout.addWidget(QLabel(label))
            layout.addWidget(widget)
            return widget

        root = QVBoxLayout(self)
        self.ingest = MediaIngestion(self)
        self._after_load, self._load_errors = [], []
        self.ingest.loaded.connect(self.media_loaded)
        self.ingest.failed.connect(lambda p, e: self._load_errors.append(f"{p.name}: {e}"))
        self.ingest.progress.connect(self.media_progress)
        self.ingest.idle.connect(self.media_idle)
        self.loading_row = QWidget()
        row = QHBoxLayout(self.loading_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.loading = QLabel()
        row.addWidget(self.loading, 1)
        button("Cancel loading", self.cancel_loading, row, "plain")
        self.loading_row.hide()
        columns = QSplitter(Qt.Orientation.Horizontal)
        columns.setChildrenCollapsible(False)
        columns.setHandleWidth(8)
        root.addWidget(columns, 1)

        # Left pane: metrics, preview with overlay controls, cutting
        left_pane = QWidget()
        left = QVBoxLayout(left_pane)
        left.setContentsMargins(0, 0, 0, 0)
        columns.addWidget(left_pane)
        bar = QHBoxLayout()
        left.addLayout(bar)
        button("⌂  Home", self.home_requested.emit, bar, "plain")
        button("▶  Player", self.player_requested.emit, bar)
        bar.addStretch(1)
        button("Add Video", self.add_dialog, bar)
        self.project_button = QPushButton("Project ▾")
        self.project_button.setObjectName("blue")
        projects = QMenu(self.project_button)
        projects.aboutToShow.connect(lambda: self.fill_project_menu(projects))
        self.project_button.setMenu(projects)
        bar.addWidget(self.project_button)
        left.addWidget(self.loading_row)
        self._slot: int | None = None
        self.project_file = data_dir() / "projects.json"
        self.surface = VideoSurface()
        self.surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.surface.setStyleSheet("background: black;")
        self.surface.setMinimumSize(420, 260)
        self.surface.clicked.connect(self.video_clicked)
        left.addWidget(self.surface, 1)
        self._clicked_at = 0.0
        self.build_overlay()
        box = card("", left)
        tools = QHBoxLayout()
        box.addLayout(tools)

        def tool(text, slot, tip):
            widget = button(text, slot, tools, "plain")
            widget.setToolTip(tip)
            return widget

        tool("＋ Marker", self.add_range, "Add marker at the playhead (A)")
        tool("－ Marker", self.delete_range, "Remove the nearest marker (Delete)")
        tool("|◀", lambda: self.jump(False), "Previous marker (Up)")
        tool("▶|", lambda: self.jump(True), "Next marker (Down)")
        tool("‹ Frame", lambda: self.step_frame(True), "Previous frame (,)")
        tool("Frame ›", lambda: self.step_frame(False), "Next frame (.)")
        tool("↩", lambda: self.step(False), "Undo (Ctrl+Z)")
        tool("↪", lambda: self.step(True), "Redo (Ctrl+Y)")
        tools.addStretch(1)
        tool("－", lambda: self.timeline.zoom(2), "Zoom out timeline (-)")
        tool("＋", lambda: self.timeline.zoom(0.5), "Zoom in timeline (+)")
        tool("Fit", lambda: self.timeline.fit(), "Show the whole video (0)")
        more = QPushButton("More ▾")
        more.setObjectName("plain")
        menu = QMenu(more)
        for text, slot in (("Select all sections", lambda: self.select_sections(lambda _: True)),
                           ("Unselect all sections", lambda: self.select_sections(lambda _: False)),
                           ("Invert selection", lambda: self.select_sections(lambda on: not on)),
                           ("Remove all markers", self.clear_markers),
                           ("Save current frame as image…\tS", self.save_frame),
                           ("Keyboard and mouse help", self.show_help)):
            menu.addAction(text).triggered.connect(lambda _=False, run=slot: run())
        more.setMenu(menu)
        tools.addWidget(more)

        controls = QHBoxLayout()
        box.addLayout(controls)
        self.mode = combo("", [("Keep selected", "keep"), ("Cut selected", "cut")], controls)
        self.mode.activated.connect(self.change_mode)
        button("▶ Preview result", self.play_result, controls)
        self.result = QSlider(Qt.Orientation.Horizontal)
        self.result.setRange(0, 1000)
        self.result.sliderMoved.connect(self.seek_result)
        controls.addWidget(self.result, 1)
        self.result_label = QLabel()
        controls.addWidget(self.result_label)
        self.preview = QCheckBox()  # on while playing the final result
        self.timeline = Timeline()
        self.timeline.seek.connect(self.seek)
        self.timeline.marker_requested.connect(self.add_range)
        self.timeline.edit_started.connect(self.snapshot)
        self.timeline.edited.connect(self.refresh)
        left.addWidget(self.timeline)
        self.scrollbar = QScrollBar(Qt.Orientation.Horizontal)
        self.scrollbar.valueChanged.connect(lambda v: self.timeline.set_view(v / 1000))
        self.timeline.view_changed.connect(self.sync_scrollbar)
        left.addWidget(self.scrollbar)
        self.scrollbar.hide()

        # Right pane: settings tabs with the process button underneath
        right_pane = QWidget()
        right = QVBoxLayout(right_pane)
        right.setContentsMargins(0, 0, 0, 0)
        columns.addWidget(right_pane)
        columns.setStretchFactor(0, 1)
        columns.setSizes([800, 440])
        tabs = QTabWidget()
        tabs.tabBar().setExpanding(True)
        right.addWidget(tabs, 1)

        def page(title):
            content = QWidget()
            layout = QVBoxLayout(content)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(content)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            tabs.addTab(scroll, title)
            return layout

        mode_tab, info_tab, video_tab, audio_tab, compression_tab, merge_tab = map(
            page, ("Mode", "Info", "Video", "Audio", "Compression", "Merge"))
        tabs.addTab(ResourcePanel(), "Usage")
        tabs.tabBar().ensurePolished()
        right_pane.setMinimumWidth(max(440, tabs.tabBar().sizeHint().width() + 16))

        self.list = QListWidget()
        self.list.setIconSize(QSize(96, 54))
        self.list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.list.currentRowChanged.connect(self.select)
        self.list.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self.reordered))
        button("＋ Add videos", self.add_dialog, merge_tab)
        merge_tab.addWidget(self.list, 1)
        hint = QLabel("Two or more videos are merged in this order. Drag to reorder.")
        hint.setWordWrap(True)
        merge_tab.addWidget(hint)
        button("✕ Remove selected", self.remove_clip, merge_tab, "plain")
        self.details = QLabel("No video selected")
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.RichText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info_tab.addWidget(self.details)
        info_tab.addStretch(1)
        self.job_mode = combo("Mode:", [("Single / Merge", "single"), ("Batch processing", "batch")], mode_tab)
        upload = card("Upload Video", mode_tab)
        button("Choose Files", self.add_dialog, upload, "plain")
        self.info_label = QLabel("No file chosen")
        self.info_label.setWordWrap(True)
        upload.addWidget(self.info_label)
        self.preset = combo("Batch preset:", [("Single preset (all videos)", "single"),
                                              ("Custom per video", "custom")], upload)
        self.split = QCheckBox("Save kept sections as separate files")
        mode_tab.addWidget(self.split)
        box = card("", video_tab)
        self.video_codec = combo("Video codec:", [
            ("H.264 (AVC)", "libx264"), ("H.265 (HEVC)", "libx265"), ("VP8", "libvpx"),
            ("VP9", "libvpx-vp9"), ("AV1", "libaom-av1"), ("ProRes", "prores_ks"),
            ("DNxHD / DNxHR", "dnxhd")], box)
        self.container = combo("Container:", [(x.upper() if x != "webm" else "WebM", x)
                                              for x in ("mp4", "mov", "webm", "mkv")], box)
        box = card("", audio_tab)
        self.audio_codec = combo("Audio codec:", [
            ("AAC", "aac"), ("MP3", "libmp3lame"), ("Opus", "libopus"),
            ("Vorbis", "libvorbis"), ("FLAC (lossless)", "flac")], box)
        self.audio_kbps = combo("Audio bitrate:", [("Original (source)", 0)] + [
            (f"{n} kbps", n) for n in (32, 64, 96, 128, 160, 192, 256, 320)], box)
        box = card("", compression_tab)
        self.compress = combo("Mode:", [
            ("Copy (no re-encode)", "copy"), ("Quality % (higher is better)", "quality"),
            ("Target File Size (MB)", "size"), ("Advanced: CRF", "crf")], box)
        self.compress.setCurrentIndex(1)
        self.resolution = combo("Resolution:", [("Original", 0)] + [
            (f"{w}x{h} ({h}p)", h) for w, h in
            ((1920, 1080), (1280, 720), (854, 480), (640, 360), (426, 240))], box)
        box.addWidget(QLabel("Value (quality %, size MB or CRF):"))
        self.value = QSpinBox()
        self.value.setRange(0, 100000)
        self.value.setValue(75)
        box.addWidget(self.value)
        self.compress.currentIndexChanged.connect(lambda *_: self.value.setValue(
            {"quality": 75, "size": 100, "crf": 23}.get(self.compress.currentData(), 0)))
        for widget in (self.compress, self.value):
            signal = widget.valueChanged if widget is self.value else widget.currentIndexChanged
            signal.connect(lambda *_: self.clip and self.refresh())
        for widget in (self.video_codec, self.resolution):
            widget.currentIndexChanged.connect(lambda *_: self.clip and self.refresh())
        for layout in (mode_tab, video_tab, audio_tab, compression_tab):
            layout.addStretch(1)
        self.export_buttons = [button("Process Video", self.process, right)]
        self.progress = QProgressBar()
        right.addWidget(self.progress)
        self.cancel_button = button("Cancel", self.cancel, right, "plain")
        self.cancel_button.setEnabled(False)
        self.job_mode.currentIndexChanged.connect(lambda *_: self.arrange())
        self.arrange()

        for kind in (QPushButton, QSlider):  # keys always reach the shortcuts
            for widget in self.findChildren(kind):
                widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for keys, slot in (
                ("Space", self.toggle_play), ("A|M", self.add_range), ("Delete", self.delete_range),
                ("Ctrl+Z", lambda: self.step(False)), ("Ctrl+Y|Ctrl+Shift+Z", lambda: self.step(True)),
                ("Left", lambda: self.nudge(-1)), ("Right", lambda: self.nudge(1)),
                ("Shift+Left", lambda: self.nudge(-10)), ("Shift+Right", lambda: self.nudge(10)),
                (",", lambda: self.step_frame(True)), (".", lambda: self.step_frame(False)),
                ("Up", lambda: self.jump(False)), ("Down", lambda: self.jump(True)),
                ("+|=", lambda: self.timeline.zoom(0.5)), ("-", lambda: self.timeline.zoom(2)),
                ("0", lambda: self.timeline.fit()), ("S", self.save_frame), ("Ctrl+S", self.quick_save)):
            for key in keys.split("|"):
                shortcut = QShortcut(QKeySequence(key), self)
                shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                shortcut.activated.connect(slot)

    # --- called by the main window ---
    def activate(self) -> None:
        self.setFocus()

    def load_file(self, path) -> None:
        self.add_files([path])

    @property
    def is_exporting(self) -> bool:
        return self._process is not None

    def shutdown(self) -> None:
        self.cancel()
        self.ingest.shutdown()
        if self.controller is not None:
            self.controller.close()
            self.controller = None

    def hideEvent(self, event) -> None:  # noqa: N802
        if self.controller is not None and self.clip:
            self.controller.pause()
        super().hideEvent(event)

    # --- projects ---
    def fill_project_menu(self, menu: QMenu) -> None:
        menu.clear()
        slots = load_slots(self.project_file)

        def title(number, project):
            return f"Project {number + 1}: " + (
                f"{project.get('name', '?')}  ({project.get('saved', '')})" if project else "empty")

        for heading, slot_action, needs_project in (
                ("Save to", self.save_project, False), ("Open", self.load_project, True),
                ("Delete", self.delete_project, True)):
            sub = menu.addMenu(heading)
            for number, project in enumerate(slots):
                action = sub.addAction(title(number, project))
                action.setEnabled(bool(project) if needs_project else bool(self.clips))
                action.triggered.connect(lambda _=False, n=number, run=slot_action: run(n))

    def quick_save(self) -> None:
        """Ctrl+S: the open project, otherwise the first empty slot."""
        slot = self._slot
        if slot is None:
            empty = [n for n, p in enumerate(load_slots(self.project_file)) if not p]
            if not empty:
                QMessageBox.information(self, "All slots are full",
                                        "Use Project ▾ > Save to and pick one to replace.")
                return
            slot = empty[0]
        self.save_project(slot)

    def project_data(self) -> dict:
        self.store_preset()
        first = Path(self.clips[0].info.path).stem
        more = f" +{len(self.clips) - 1}" if len(self.clips) > 1 else ""
        return {
            "name": first[:40] + more, "saved": datetime.now().strftime("%d %b %H:%M"),
            "current": self.clips.index(self.clip) if self.clip in self.clips else 0,
            "job_mode": self.job_mode.currentData(), "preset_mode": self.preset.currentData(),
            "settings": [w.currentData() for w in self.widgets()], "value": self.value.value(),
            "split": self.split.isChecked(),
            "clips": [{"path": str(c.info.path), "mode": c.mode, "markers": c.markers,
                       "selected": c.selected, "preset": c.preset} for c in self.clips]}

    def save_project(self, slot: int) -> None:
        if not self.clips:
            return
        old = load_slots(self.project_file)[slot]
        if old and slot != self._slot and QMessageBox.question(
                self, "Replace project", f"Replace \"{old.get('name')}\"?") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            save_slot(self.project_file, slot, self.project_data())
        except OSError as exc:
            QMessageBox.warning(self, "Could not save project", str(exc))
            return
        self._slot = slot
        self.project_button.setText(f"Project {slot + 1} ✓ ▾")

    def delete_project(self, slot: int) -> None:
        if QMessageBox.question(self, "Delete project", f"Delete project {slot + 1}?") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            save_slot(self.project_file, slot, None)
        except OSError as exc:
            QMessageBox.warning(self, "Could not delete project", str(exc))
            return
        if slot == self._slot:
            self._slot = None
            self.project_button.setText("Project ▾")

    def load_project(self, slot: int) -> None:
        project = load_slots(self.project_file)[slot]
        if not project or self._process is not None:
            return
        if self.clips and QMessageBox.question(
                self, "Open project", "Replace the clips now in the editor?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.cancel_loading()
        self.clip = None
        self.clips.clear()
        self.list.clear()
        saved = {c["path"]: c for c in project["clips"]}
        missing = [p for p in saved if not Path(p).is_file()]
        self.add_files([p for p in saved if p not in missing],
                       lambda: self.apply_project(slot, project, saved, missing))

    def apply_project(self, slot, project, saved, missing) -> None:
        for clip in self.clips:
            data = saved.get(str(clip.info.path), {})
            markers = [t for t in data.get("markers", []) if 0 < t < clip.info.duration]
            flags = data.get("selected", [])[:len(markers) + 1]
            clip.markers[:] = markers
            clip.selected[:] = flags + [False] * (len(markers) + 1 - len(flags))
            clip.mode = data.get("mode", "cut")
            clip.preset = data.get("preset")
        for combo, value in ((self.job_mode, project.get("job_mode")),
                             (self.preset, project.get("preset_mode")),
                             *zip(self.widgets(), project.get("settings", []))):
            index = combo.findData(value)
            if index >= 0:
                combo.setCurrentIndex(index)
        self.value.setValue(project.get("value", self.value.value()))
        self.split.setChecked(bool(project.get("split")))
        if self.clips:
            self.clip = None
            self.list.setCurrentRow(-1)
            self.list.setCurrentRow(min(project.get("current", 0), len(self.clips) - 1))
        self._slot = slot
        self.project_button.setText(f"Project {slot + 1} ▾")
        if missing:
            self._slot = None  # do not silently overwrite the project with fewer clips
            self.project_button.setText("Project ▾")
            QMessageBox.warning(self, "Files not found", "\n".join(missing))

    # --- clips ---
    def add_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add videos", "", VIDEO_FILTER)
        self.add_files(paths)

    def add_files(self, paths, done=None) -> None:
        """Queue videos for background loading; `done` runs when all are in."""
        if done:
            self._after_load.append(done)
        known = [Path(c.info.path) for c in self.clips]
        fresh = []
        for path in map(Path, paths):
            if path in known:
                self.list.setCurrentRow(known.index(path))
            elif path not in fresh and path not in self.ingest.pending():
                fresh.append(path)
        self.ingest.add(fresh)

    def media_loaded(self, path, info, data) -> None:
        image = QPixmap()
        image.loadFromData(data)
        self.clips.append(Clip(info))
        item = QListWidgetItem(QIcon(image), path.name)
        item.setData(Qt.ItemDataRole.UserRole, self.clips[-1])
        self.list.addItem(item)
        if self.list.currentRow() < 0:
            self.list.setCurrentRow(len(self.clips) - 1)

    def media_progress(self, done: int, total: int) -> None:
        self.loading.setText(f"Loading videos… {done} of {total}")
        self.loading_row.setVisible(done < total)
        for widget in (*self.export_buttons, self.project_button):
            widget.setEnabled(done == total and self._process is None)

    def media_idle(self) -> None:
        errors, self._load_errors = self._load_errors, []
        callbacks, self._after_load = self._after_load, []
        for callback in callbacks:
            callback()
        if errors:
            QMessageBox.warning(self, "Some videos could not be added", "\n".join(errors))

    def cancel_loading(self) -> None:
        self.ingest.cancel()
        self._after_load.clear()
        self._load_errors.clear()
        self.media_progress(0, 0)

    def remove_clip(self) -> None:
        row = self.list.currentRow()
        if row >= 0 and self._process is None:
            if self.clips[row].markers and QMessageBox.question(
                    self, "Remove clip", "Discard the cuts made on this clip?") \
                    != QMessageBox.StandardButton.Yes:
                return
            self.clip = None
            del self.clips[row]
            self.list.takeItem(row)
            self.select(self.list.currentRow())

    def arrange(self) -> None:
        self.preset.setEnabled(self.job_mode.currentData() == "batch")

    def reordered(self) -> None:
        self.clips = [self.list.item(i).data(Qt.ItemDataRole.UserRole)
                      for i in range(self.list.count())]

    def widgets(self):
        return (self.video_codec, self.container, self.audio_codec, self.audio_kbps,
                self.compress, self.resolution)

    def store_preset(self) -> None:
        if self.clip:
            self.clip.preset = ([w.currentIndex() for w in self.widgets()], self.value.value())

    def select(self, row: int) -> None:
        clip = self.clips[row] if 0 <= row < len(self.clips) else None
        if clip is self.clip:
            return
        self.store_preset()
        if clip and clip.preset and self.preset.currentData() == "custom":
            for widget, index in zip(self.widgets(), clip.preset[0]):
                widget.setCurrentIndex(index)
            self.value.setValue(clip.preset[1])
        self.clip = clip
        if clip is None:
            self.timeline.set_media(0, [], [False], "cut")
            self.info_label.setText("No file chosen")
            self.details.setText("No video selected")
            if self.controller is not None:
                self.controller.stop()
            return
        self.timeline.set_media(clip.info.duration, clip.markers, clip.selected, clip.mode)
        self.mode.setCurrentIndex(self.mode.findData(clip.mode))
        self.refresh()
        QTimer.singleShot(0, self.open_preview)

    # --- editing tools ---
    def nudge(self, seconds: float) -> None:
        self.seek(self.timeline.position + seconds)

    def step_frame(self, backward: bool) -> None:
        if not self.clip:
            return
        if self.controller is not None and self.controller.is_loaded:
            self.preview.setChecked(False)
            self.controller.command("frame-back-step" if backward else "frame-step")
        else:
            self.nudge((-1 if backward else 1) / (self.clip.info.fps or 30))

    def jump(self, forward: bool) -> None:
        if not self.clip:
            return
        points = [0.0, *self.clip.markers, self.clip.info.duration]
        here = self.timeline.position
        found = ([t for t in points if t > here + 0.05] if forward
                 else [t for t in reversed(points) if t < here - 0.05])
        if found:
            self.seek(found[0])

    def select_sections(self, rule) -> None:
        if self.clip:
            self.snapshot()
            self.clip.selected[:] = [rule(on) for on in self.clip.selected]
            self.refresh()

    def clear_markers(self) -> None:
        if self.clip and (self.clip.markers or any(self.clip.selected)):
            self.snapshot()
            self.clip.restore(([], [False]))
            self.refresh()

    def save_frame(self) -> None:
        if not (self.clip and self.controller and self.controller.is_loaded):
            return
        source = Path(self.clip.info.path)
        name = f"{source.stem}_{int(self.timeline.position)}s.png"
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save frame", str(source.with_name(name)), "PNG image (*.png)")
        if chosen:
            try:
                self.controller.command("screenshot-to-file",
                                        str(Path(chosen).with_suffix(".png")), "video")
            except Exception as exc:
                QMessageBox.warning(self, "Could not save frame", str(exc))

    def show_help(self) -> None:
        QMessageBox.information(self, "Editor controls", "\n".join((
            "Left click: move playhead", "Left double-click: add marker",
            "Right double-click: select / unselect section", "Drag a marker: move it",
            "Wheel: zoom    Shift+wheel: scroll", "",
            "Space: play / pause", "A or M: add marker    Delete: remove marker",
            "Left / Right: 1 s    with Shift: 10 s", ", and . : one frame",
            "Up / Down: previous / next marker", "+ and - : zoom    0: fit",
            "Ctrl+Z / Ctrl+Y: undo / redo", "S: save frame    Ctrl+S: save project")))

    def sync_scrollbar(self) -> None:
        t = self.timeline
        limit = int(max(0.0, t.duration - t.span) * 1000)
        self.scrollbar.blockSignals(True)
        self.scrollbar.setRange(0, limit)
        self.scrollbar.setPageStep(int(t.span * 1000))
        self.scrollbar.setSingleStep(max(1, int(t.span * 50)))
        self.scrollbar.setValue(int(t.start * 1000))
        self.scrollbar.blockSignals(False)
        self.scrollbar.setVisible(limit > 0)

    # --- preview ---
    def open_preview(self) -> None:
        if not self.clip or self._engine_failed:
            return
        try:
            if self.controller is None:
                self.controller = LibMPVController(int(self.surface.winId()), self)
                self.controller.position_changed.connect(self.on_position)
                self.controller.file_loaded.connect(self.on_preview_loaded)
                self.controller.paused_changed.connect(self.on_paused)
                self.controller.mouse_action.connect(
                    lambda action: action == "click" and self.video_clicked())
                self.controller.set_volume(self.volume.value())
                self.controller.playback_error.connect(
                    lambda text: QMessageBox.warning(self, "Preview failed", text))
            self.controller.open(self.clip.info.path)
        except Exception as exc:
            self._engine_failed = True
            QMessageBox.warning(self, "Preview unavailable", f"{exc}\n\nExport still works.")

    def build_overlay(self) -> None:
        self.overlay = ControlsOverlay(self, self.surface, lambda: bool(
            self.controller and self.controller.is_loaded and not self.controller.is_paused))
        bar = QVBoxLayout(self.overlay)
        bar.setContentsMargins(12, 24, 12, 6)
        self.seek_bar = SeekSlider(Qt.Orientation.Horizontal)
        self.seek_bar.setRange(0, 10000)
        for signal in (self.seek_bar.sliderMoved, self.seek_bar.sliderReleased):
            signal.connect(lambda *_: self.clip and self.seek(
                self.clip.info.duration * self.seek_bar.value() / 10000))
        bar.addWidget(self.seek_bar)
        row = QHBoxLayout()
        bar.addLayout(row)

        def button(slot, image="", text=""):
            widget = QPushButton(text)
            if image:
                widget.setIcon(icon(image))
                widget.setIconSize(QSize(22, 22))
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            widget.clicked.connect(lambda *_: slot())
            row.addWidget(widget)
            return widget

        self.play_button = button(self.toggle_play, "play")
        button(lambda: self.seek(self.timeline.position - 10), text="−10s")
        button(lambda: self.seek(self.timeline.position + 10), text="+10s")
        self.mute_button = button(self.toggle_mute, "volume")
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(70)
        self.volume.setFixedWidth(90)
        self.volume.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume.valueChanged.connect(
            lambda value: self.controller and self.controller.set_volume(value))
        row.addWidget(self.volume)
        self.time_label = QLabel()
        row.addWidget(self.time_label)
        row.addStretch(1)
        self._muted = False

    def toggle_mute(self) -> None:
        if self.controller is not None:
            self._muted = not self._muted
            self.controller.set_muted(self._muted)
            self.mute_button.setIcon(icon("muted" if self._muted else "volume"))

    def on_paused(self, paused: bool) -> None:
        self.play_button.setIcon(icon("play" if paused else "pause"))
        self.overlay.poke()

    def video_clicked(self) -> None:
        # Qt and libmpv may both report one click; act once.
        if time.monotonic() - self._clicked_at > 0.15:
            self._clicked_at = time.monotonic()
            self.toggle_play()

    def on_preview_loaded(self) -> None:
        self.controller.pause()
        if self.clip:  # the very first frame is often blank (fade-in)
            self.seek(min(1.0, self.clip.info.duration / 2))

    def toggle_play(self) -> None:
        if self.controller is not None and self.clip:
            self.preview.setChecked(False)
            self.controller.toggle_pause()

    def seek(self, seconds: float) -> None:
        if self.clip:
            seconds = max(0.0, min(self.clip.info.duration, seconds))
            self.show_position(seconds)
            if self.controller is not None:
                self.controller.seek(seconds, exact=True)

    def on_position(self, position: float) -> None:
        if not self.clip:
            return
        self.show_position(position)
        done = sum(max(0.0, min(position, b) - a) for a, b in self.clip.segments())
        total = sum(b - a for a, b in self.clip.segments())
        if total and not self.result.isSliderDown():
            self.result.setValue(int(done / total * 1000))
        if self.preview.isChecked() and not self.controller._paused:
            segments = self.clip.segments()
            if not any(a - 0.05 <= position < b for a, b in segments):
                ahead = [a for a, _ in segments if a > position]
                if ahead:
                    self.controller.seek(ahead[0], exact=True)
                else:
                    self.controller.pause()

    def show_position(self, position: float) -> None:
        self.timeline.position = position
        self.timeline.follow()
        self.timeline.update()
        if not self.seek_bar.isSliderDown():
            self.seek_bar.setValue(int(position / self.clip.info.duration * 10000))
        self.time_label.setText(f"{clock(position)} / {clock(self.clip.info.duration)}")

    # --- cutting ---
    def snapshot(self) -> None:
        if self.clip:
            self.clip.undo.append(self.clip.state())
            self.clip.redo.clear()

    def add_range(self, at: float | None = None) -> None:
        """Place a marker (default: at the playhead), splitting that section in two."""
        if not self.clip:
            return
        at = self.timeline.position if at is None else at
        markers = self.clip.markers
        if any(abs(at - t) < GAP for t in (0.0, *markers, self.clip.info.duration)):
            return
        self.snapshot()
        index = bisect(markers, at)
        markers.insert(index, at)
        self.clip.selected.insert(index, self.clip.selected[index])
        self.refresh()

    def play_result(self) -> None:
        if self.clip and self.controller is not None:
            self.preview.setChecked(True)
            self.seek(self.clip.segments()[0][0] if self.clip.segments() else 0)
            self.controller.play()

    def seek_result(self, value: int) -> None:
        if not self.clip:
            return
        segments = self.clip.segments()
        left = sum(b - a for a, b in segments) * value / 1000
        for a, b in segments:
            if left <= b - a:
                self.seek(a + left)
                return
            left -= b - a

    def delete_range(self) -> None:
        """Remove the marker nearest the playhead, joining its two sections."""
        if not self.clip or not self.clip.markers:
            return
        markers, chosen = self.clip.markers, self.clip.selected
        index = min(range(len(markers)), key=lambda i: abs(markers[i] - self.timeline.position))
        self.snapshot()
        del markers[index]
        chosen[index:index + 2] = [chosen[index] or chosen[index + 1]]
        self.refresh()

    def step(self, redo: bool) -> None:
        if not self.clip:
            return
        source, target = (self.clip.redo, self.clip.undo) if redo else (self.clip.undo, self.clip.redo)
        if source:
            target.append(self.clip.state())
            self.clip.restore(source.pop())
            self.refresh()

    def change_mode(self) -> None:
        if self.clip:
            self.clip.mode = self.timeline.mode = self.mode.currentData()
            self.refresh()

    def refresh(self, final: str = "--") -> None:
        info = self.clip.info
        kept = sum(b - a for a, b in self.clip.segments())
        source = Path(info.path)
        size = source.stat().st_size / 1048576 if source.is_file() else 0.0
        ratio = size * kept / info.duration
        estimate = estimate_mb(ratio, self.video_codec.currentData(), self.compress.currentData(),
                               self.value.value(), self.resolution.currentData(), info.height)
        modified = (datetime.fromtimestamp(source.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                    if source.is_file() else "--")
        sections = (
            ("Estimates", (("Original size", f"{size:.1f} MB"), ("Len-ratio est.", f"{ratio:.1f} MB"),
                           ("After compression", f"≈ {estimate:.1f} MB"),
                           ("Final duration", clock(kept)), ("Final size", final))),
            ("Source", (("Name", source.name), ("Folder", str(source.parent)),
                        ("Duration", clock(info.duration)), ("Modified", modified))),
            *info.details)

        def safe(text):  # let long names and paths wrap
            text = escape(text)
            for mark in ("\\", "_", "."):
                text = text.replace(mark, mark + "&#8203;")
            return text

        self.details.setText("".join(
            f"<p><b>{title}</b></p><table cellpadding='2'>" + "".join(
                f"<tr><td style='color:#9aa4b8'>{k}&nbsp;&nbsp;</td><td>{safe(v)}</td></tr>"
                for k, v in rows) + "</table>" for title, rows in sections))
        self.info_label.setText(f"{Path(info.path).name}\n{info.width}×{info.height}")
        self.result_label.setText(clock(kept)[:8])
        self.timeline.update()

    # --- export ---
    def settings(self, clip) -> Settings:
        custom = self.job_mode.currentData() == "batch" and self.preset.currentData() == "custom"
        indexes, value = clip.preset if custom and clip.preset else (
            [w.currentIndex() for w in self.widgets()], self.value.value())
        video, _, audio, kbps, mode, height = (
            w.itemData(i) for w, i in zip(self.widgets(), indexes))
        crf = round(35 - max(1, min(100, value)) / 100 * 17) if mode == "quality" else min(value, 51)
        return Settings(video, audio, crf, height, kbps or clip.info.audio_kbps, value,
                        "crf" if mode == "quality" else mode)

    def process(self) -> None:
        if not self.clip:
            return
        self.store_preset()
        if self.job_mode.currentData() == "batch":
            self.export_batch()
        elif len(self.clips) > 1:
            self.export_merge()
        else:
            self.export_one()

    def ask_output(self, clip: Clip, suffix: str) -> Path | None:
        source, ext = Path(clip.info.path), self.container.currentData()
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Export video", str(source.with_name(f"{source.stem}_{suffix}.{ext}")),
            f"Video (*.{ext})")
        return Path(chosen).with_suffix(f".{ext}") if chosen else None

    def export_one(self) -> None:
        if not self.clip:
            return
        segments = self.clip.segments()
        if self.split.isChecked() and len(segments) > 1:
            self.export_sections(segments)
        elif target := self.ask_output(self.clip, "edited"):
            self.start([([self.clip], target)])

    def export_sections(self, segments) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Save sections into folder")
        if not folder:
            return
        stem, ext = Path(self.clip.info.path).stem, self.container.currentData()
        jobs, number = [], 0
        for segment in segments:
            number += 1
            while (target := Path(folder) / f"{stem}_part{number}.{ext}").exists():
                number += 1
            part = copy(self.clip)
            part.segments = lambda piece=segment: [piece]
            jobs.append(([part], target))
        self.start(jobs)

    def export_merge(self) -> None:
        if len(self.clips) < 2:
            QMessageBox.information(self, "Merge", "Add at least two videos.")
        elif target := self.ask_output(self.clips[0], "merged"):
            self.start([(list(self.clips), target)])

    def export_batch(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Export all into folder") if self.clips else ""
        if not folder:
            return
        jobs, taken = [], set()
        for clip in self.clips:
            stem, ext, number = f"{Path(clip.info.path).stem}_edited", self.container.currentData(), 1
            target = Path(folder) / f"{stem}.{ext}"
            while target.exists() or target in taken:
                number += 1
                target = Path(folder) / f"{stem}_{number}.{ext}"
            taken.add(target)
            jobs.append(([clip], target))
        self.start(jobs)

    def start(self, jobs) -> None:
        if self._process is not None:
            return
        for clips, _ in jobs:
            for c in clips:
                unselected = c.mode == "keep" and c.markers and not any(c.selected)
                if unselected or not c.segments():
                    QMessageBox.warning(
                        self, "Nothing to export",
                        f"{Path(c.info.path).name}: double-click the sections to keep or cut.")
                    return
        sources = {Path(c.info.path).resolve() for c in self.clips}
        if any(target.resolve() in sources for _, target in jobs):
            QMessageBox.warning(self, "Choose another name", "Source videos are never overwritten.")
            return
        self._jobs = [([(c.info, c.segments()) for c in clips], self.settings(clips[0]), target)
                      for clips, target in jobs]
        self._count, self._done = len(self._jobs), []
        self.set_busy(True)
        self.next_job()

    def next_job(self) -> None:
        if not self._jobs:
            self.finish()
            return
        clips, settings, self._target = self._jobs.pop(0)
        self._part = self._target.with_name(f"{self._target.stem}.part{self._target.suffix}")
        try:
            command, self._total = build_command(clips, settings, self._part)
        except Exception as exc:
            self.fail(str(exc))
            return
        process = self._process = QProcess(self)
        self._log = ""
        process.readyReadStandardOutput.connect(self.read_progress)
        process.readyReadStandardError.connect(self.read_errors)
        process.finished.connect(self.job_finished)
        process.errorOccurred.connect(self.job_error)
        self.progress.setValue(0)
        self.progress.setFormat(f"{len(self._done) + 1}/{self._count}  %p%")
        process.start(command[0], command[1:])

    def read_progress(self) -> None:
        text = bytes(self._process.readAllStandardOutput()).decode(errors="replace")
        for line in text.splitlines():
            key, _, value = line.partition("=")
            if key == "out_time_us" and value.isdigit():
                self.progress.setValue(min(99, int(int(value) / 1e4 / self._total)))

    def read_errors(self) -> None:
        text = bytes(self._process.readAllStandardError()).decode(errors="replace")
        self._log = (self._log + text)[-1500:]

    def job_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._process = None
            self.fail("FFmpeg could not be started.")

    def job_finished(self, code: int, status) -> None:
        self._process = None
        if code != 0 or status != QProcess.ExitStatus.NormalExit:
            self.fail(self._log or "FFmpeg failed.")
            return
        try:
            self._part.replace(self._target)
        except OSError as exc:
            self.fail(str(exc))
            return
        Path(f"{self._part}.txt").unlink(missing_ok=True)
        self._done.append(self._target)
        if self.clip:
            self.refresh(f"{self._target.stat().st_size / 1048576:.1f} MB")
        self.next_job()

    def fail(self, message: str) -> None:
        self._part.unlink(missing_ok=True)
        Path(f"{self._part}.txt").unlink(missing_ok=True)
        self._jobs = []
        self.set_busy(False)
        QMessageBox.warning(self, "Export failed", message)

    def finish(self) -> None:
        self.set_busy(False)
        self.progress.setValue(100)
        if self._count > 1:
            QMessageBox.information(self, "Export finished", f"{len(self._done)} files exported.")
        elif QMessageBox.question(self, "Export finished", "Open it in the Player?") \
                == QMessageBox.StandardButton.Yes:
            self.open_in_player.emit(str(self._done[0]))

    def cancel(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.blockSignals(True)
        process.kill()
        process.waitForFinished(5000)
        self._part.unlink(missing_ok=True)
        Path(f"{self._part}.txt").unlink(missing_ok=True)
        self._jobs = []
        self.set_busy(False)
        self.progress.setValue(0)

    def set_busy(self, busy: bool) -> None:
        for widget in self.export_buttons:
            widget.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)
