"""Main desktop window and application navigation."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QHBoxLayout, QMainWindow,
                               QMessageBox, QPushButton, QStackedWidget, QWidget)

from desktop_app.pages.editor_page import EditorPage
from desktop_app.pages.home_page import HomePage
from desktop_app.pages.player_page import PlayerPage
from desktop_app.styles import stylesheet


class _NoWheelChange(QObject):
    """Scrolling must not silently change a dropdown or number box."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel and isinstance(obj, (QComboBox, QAbstractSpinBox)):
            event.ignore()  # the parent can still scroll
            return True
        return False


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Video Trimmer & Compressor")
        self.resize(1280, 820)
        self.setMinimumSize(960, 640)

        self._no_wheel = _NoWheelChange(self)
        QApplication.instance().installEventFilter(self._no_wheel)
        self.stack = QStackedWidget(self)
        self.setCentralWidget(self.stack)

        self.home_page = HomePage(self)
        self.player_page = PlayerPage(self)
        self.editor_page = EditorPage(self)
        self.stack.addWidget(self.home_page)
        self.stack.addWidget(self.player_page)
        self.stack.addWidget(self.editor_page)

        self.home_page.open_player_requested.connect(self.show_player)
        self.home_page.open_editor_requested.connect(self.show_editor)
        self.player_page.home_requested.connect(self.show_home)
        self.player_page.editor_requested.connect(self.edit_current)
        self.editor_page.open_in_player.connect(self.open_paths_from_editor)
        self.player_page.fullscreen_requested.connect(self.toggle_fullscreen)
        self.player_page.exit_fullscreen_requested.connect(lambda: self.set_fullscreen(False))
        self.editor_page.home_requested.connect(self.show_home)
        self.editor_page.player_requested.connect(self.show_player)

        self._was_maximized = False
        self._create_menus()
        self._create_nav_buttons()
        self.player_page.preferences_changed.connect(self.apply_theme)
        self.apply_theme()
        geometry = self.player_page.preferences.blob("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        self.show_home()

    def _create_menus(self) -> None:
        """VLC-style menu bar. Key hints after a tab are handled by the player page."""
        page = self.player_page

        def add(menu, text, slot, key="", player=True):
            action = QAction(text, self)
            if key:
                action.setShortcut(QKeySequence(key))
                self.addAction(action)  # keeps working when the menu bar is hidden

            def run(_=False):
                if player:
                    self.show_player()
                slot()

            action.triggered.connect(run)
            menu.addAction(action)
            return action

        def check(menu, text, slot, state):
            action = add(menu, text, slot)
            action.setCheckable(True)
            menu.aboutToShow.connect(lambda: action.setChecked(state()))

        bar = self.menuBar()
        menu = bar.addMenu("&Media")
        add(menu, "Open files…", page.open_media_dialog, "Ctrl+O")
        add(menu, "Open folder…", page.open_folder_dialog, "Ctrl+F")
        add(menu, "Add to playlist…", page.add_files_dialog)
        add(menu, "Load playlist…", page.load_playlist_dialog)
        add(menu, "Save playlist…", page.save_playlist_dialog)
        menu.addSeparator()
        add(menu, "Exit", self.close, "Ctrl+Q", player=False)

        menu = bar.addMenu("&Playback")
        add(menu, "Play / Pause\tSpace", page.toggle_play)
        add(menu, "Stop", page.stop)
        add(menu, "Previous\tP", page.play_previous)
        add(menu, "Next\tN", page.play_next)
        add(menu, "Jump back\tLeft", page.back_button.click)
        add(menu, "Jump forward\tRight", page.forward_button.click)
        speed = menu.addMenu("Speed")
        speed.aboutToShow.connect(lambda: page.fill_speed_menu(speed))
        menu.addSeparator()
        add(menu, "Set loop A\t[", lambda: page.mark_loop(0))
        add(menu, "Set loop B\t]", lambda: page.mark_loop(1))
        add(menu, "Clear loop", page.clear_loop)
        menu.addSeparator()
        check(menu, "Shuffle", page._toggle_shuffle, lambda: page.playlist.shuffle)
        repeat = add(menu, "Repeat", page._cycle_repeat)
        menu.aboutToShow.connect(lambda: repeat.setText(f"Repeat: {page.playlist.repeat}"))
        check(menu, "Stop after current", page._toggle_stop_after,
              lambda: page.playlist.stop_after_current)

        menu = bar.addMenu("&Audio")
        menu.addMenu(page.audio_menu)
        add(menu, "Load audio file…", page.open_external_audio)
        add(menu, "Remove audio file", lambda: page.remove_external("audio"))
        menu.addSeparator()
        add(menu, "Mute\tM", page.toggle_mute)
        add(menu, "Audio settings…", page.show_settings)

        menu = bar.addMenu("V&ideo")
        add(menu, "Fullscreen\tF", self.toggle_fullscreen, "F11")
        add(menu, "Take screenshot\tC", page.take_screenshot)
        add(menu, "Next frame\t.", page.step_frame)
        add(menu, "Previous frame\t,", lambda: page.step_frame(True))
        menu.addSeparator()
        aspect = menu.addMenu("Aspect ratio")
        for value in ("Original", "16:9", "4:3", "21:9", "1:1"):
            add(aspect, value, lambda v=value: page.video_action("set_aspect", v))
        crop = menu.addMenu("Crop")
        for value in ("None", "16:9", "4:3", "21:9", "1:1"):
            add(crop, value, lambda v=value: page.video_action("set", "crop", v))
        add(menu, "Rotate 90°", lambda: page.video_action("rotate"))
        add(menu, "Zoom in", lambda: page.video_action("zoom", 0.1))
        add(menu, "Zoom out", lambda: page.video_action("zoom", -0.1))
        add(menu, "Reset picture", lambda: page.video_action("reset"))

        menu = bar.addMenu("&Subtitle")
        menu.addMenu(page.subtitle_menu)
        add(menu, "Load subtitle file…", page.open_external_subtitle)
        add(menu, "Remove subtitle file", lambda: page.remove_external("sub"))
        add(menu, "Earlier\tZ", lambda: page.shift_subtitles(-0.1))
        add(menu, "Later\tX", lambda: page.shift_subtitles(0.1))
        add(menu, "Subtitle settings…", page.show_settings)

        menu = bar.addMenu("&Tools")
        add(menu, "Video editor", self.show_editor, "Ctrl+2", player=False)
        add(menu, "Edit current video", self.edit_current, "Ctrl+E", player=False)
        add(menu, "Add bookmark…\tB", page.add_bookmark)
        add(menu, "Favorite\tD", page.toggle_favorite)
        add(menu, "Library…", page.show_library, "Ctrl+L")
        add(menu, "Preferences…", page.show_preferences, "Ctrl+,")

        menu = bar.addMenu("Vie&w")
        add(menu, "Home", self.show_home, "Ctrl+H", player=False)
        add(menu, "Video player", self.show_player, "Ctrl+1", player=False)
        check(menu, "Playlist", page.playlist_button.toggle, page.playlist_button.isChecked)

        menu = bar.addMenu("&Help")
        add(menu, "About", self.show_about, player=False)

    def _create_nav_buttons(self) -> None:
        """Home at the left of the menu bar, Edit / Player at the right."""
        def make(corner, colour, slot):
            holder = QWidget(self.menuBar())
            row = QHBoxLayout(holder)
            row.setContentsMargins(4, 2, 4, 2)
            button = QPushButton()
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(
                f"QPushButton {{ background: {colour}; color: white; border: none;"
                " border-radius: 13px; padding: 4px 16px; min-height: 18px; font-weight: 600; }"
                "QPushButton:hover { background: #4a86e8; }")
            button.clicked.connect(lambda _=False: slot())
            row.addWidget(button)
            self.menuBar().setCornerWidget(holder, corner)
            return button

        self.menuBar().setMinimumHeight(40)
        self.home_button = make(Qt.Corner.TopLeftCorner, "#303a4a", self.show_home)
        self.home_button.setText("⌂  Home")
        self.switch_button = make(Qt.Corner.TopRightCorner, "#2563c7", self._switch_page)
        self.stack.currentChanged.connect(lambda _: self._update_nav())
        self._update_nav()

    def _update_nav(self) -> None:
        page = self.stack.currentWidget()
        for action in self.menuBar().actions():  # menus belong to the player only
            action.setVisible(page is self.player_page)
        self.menuBar().setVisible(page not in (self.home_page, self.editor_page)
                                  and not self.isFullScreen())  # the editor has its own bar
        self.switch_button.setText("▶  Player" if page is self.editor_page else "✂  Edit video")

    def _switch_page(self) -> None:
        if self.stack.currentWidget() is self.editor_page:
            self.show_player()
        else:
            self.edit_current()

    def apply_theme(self) -> None:
        QApplication.instance().setStyleSheet(
            stylesheet(self.player_page.preferences.get("theme")))

    def show_home(self) -> None:
        self._leave_player()
        self.stack.setCurrentWidget(self.home_page)

    def show_player(self) -> None:
        self.stack.setCurrentWidget(self.player_page)
        self.player_page.activate()

    def show_editor(self) -> None:
        self._leave_player()
        self.stack.setCurrentWidget(self.editor_page)
        self.editor_page.activate()

    def edit_current(self) -> None:
        current = self.player_page.current_file
        self.show_editor()  # pauses the player; its position and playlist are kept
        if current:
            self.editor_page.load_file(current)

    def open_paths_from_editor(self, path: str) -> None:
        self.open_paths([path])

    def _leave_player(self) -> None:
        self.set_fullscreen(False)
        self.player_page.deactivate()

    def open_paths(self, paths: list[str]) -> None:
        """Files passed on the command line, e.g. Explorer's "Open with"."""
        if paths:
            self.show_player()
            self.player_page.open_paths(paths)

    def toggle_fullscreen(self) -> None:
        if self.stack.currentWidget() is self.player_page:
            self.set_fullscreen(not self.isFullScreen())

    def set_fullscreen(self, enabled: bool) -> None:
        if enabled == self.isFullScreen():
            return
        if enabled:
            self._was_maximized = self.isMaximized()
        self.menuBar().setVisible(not enabled)
        self.player_page.set_fullscreen(enabled)
        if enabled:
            self.showFullScreen()  # on the monitor that currently holds the window
        elif self._was_maximized:
            self.showMaximized()
        else:
            self.showNormal()

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "About Video Trimmer & Compressor",
            "Video Trimmer & Compressor \n"
            "Video player with playlist\n\n"
            "Local-first media playback powered by libmpv.\n"
            "Includes the FFmpeg-based video editor.",
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.editor_page.is_exporting and QMessageBox.question(
                self, "Export running", "Closing will cancel the export. Close anyway?") \
                != QMessageBox.StandardButton.Yes:
            event.ignore()
            return
        self.set_fullscreen(False)
        self.player_page.preferences.set("geometry", self.saveGeometry())
        self.player_page.shutdown()
        self.editor_page.shutdown()
        event.accept()
