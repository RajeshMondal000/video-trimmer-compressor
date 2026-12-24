"""Main desktop window and application navigation."""
from __future__ import annotations

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QStackedWidget

from desktop_app.pages.editor_page import EditorPage
from desktop_app.pages.home_page import HomePage
from desktop_app.pages.player_page import PlayerPage
from desktop_app.styles import stylesheet


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Video Trimmer & Compressor")
        self.resize(1280, 820)
        self.setMinimumSize(960, 640)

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
        tools = self.menuBar().addMenu("&Library")
        for text, key, slot in (("Open library", "Ctrl+L", self.player_page.show_library),
                                ("Preferences…", "Ctrl+,", self.player_page.show_preferences)):
            action = QAction(text, self)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(lambda _=False, run=slot: (self.show_player(), run()))
            tools.addAction(action)
            self.addAction(action)
        self.player_page.preferences_changed.connect(self.apply_theme)
        self.apply_theme()
        geometry = self.player_page.preferences.blob("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        self.statusBar().showMessage("Ready")
        self.show_home()

    def _create_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        home_action = QAction("Home", self)
        home_action.setShortcut(QKeySequence("Ctrl+H"))
        home_action.triggered.connect(self.show_home)
        file_menu.addAction(home_action)

        open_action = QAction("Open media…", self)
        open_action.setShortcut(QKeySequence("Ctrl+O"))
        open_action.triggered.connect(self.open_media)
        file_menu.addAction(open_action)
        folder_action = QAction("Open folder…", self)
        folder_action.triggered.connect(self.open_folder)
        file_menu.addAction(folder_action)
        file_menu.addSeparator()

        exit_action = QAction("Exit", self)
        exit_action.setShortcut(QKeySequence("Alt+F4"))
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        navigate_menu = self.menuBar().addMenu("&Navigate")
        player_action = QAction("Video Player", self)
        player_action.setShortcut(QKeySequence("Ctrl+1"))
        player_action.triggered.connect(self.show_player)
        navigate_menu.addAction(player_action)

        editor_action = QAction("Video Editor", self)
        editor_action.setShortcut(QKeySequence("Ctrl+2"))
        editor_action.triggered.connect(self.show_editor)
        navigate_menu.addAction(editor_action)

        view_menu = self.menuBar().addMenu("&View")
        fullscreen_action = QAction("Toggle Fullscreen", self)
        fullscreen_action.setShortcut(QKeySequence("F11"))
        fullscreen_action.triggered.connect(self.toggle_fullscreen)
        view_menu.addAction(fullscreen_action)

        self.addActions([home_action, open_action, exit_action, player_action,
                         editor_action, fullscreen_action])

        help_menu = self.menuBar().addMenu("&Help")
        about_action = QAction("About", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)

    def apply_theme(self) -> None:
        QApplication.instance().setStyleSheet(
            stylesheet(self.player_page.preferences.get("theme")))

    def show_home(self) -> None:
        self._leave_player()
        self.stack.setCurrentWidget(self.home_page)
        self.statusBar().showMessage("Home", 2500)

    def show_player(self) -> None:
        self.stack.setCurrentWidget(self.player_page)
        self.player_page.activate()
        self.statusBar().showMessage("Video Player", 2500)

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

    def open_media(self) -> None:
        self.show_player()
        self.player_page.open_media_dialog()

    def open_folder(self) -> None:
        self.show_player()
        self.player_page.open_folder_dialog()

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
        self.statusBar().setVisible(not enabled)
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
