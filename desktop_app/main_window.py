"""Main desktop window and application navigation."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMainWindow, QMessageBox, QStackedWidget

from desktop_app.pages.editor_placeholder_page import EditorPlaceholderPage
from desktop_app.pages.home_page import HomePage
from desktop_app.pages.player_page import PlayerPage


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
        self.editor_page = EditorPlaceholderPage(self)
        self.stack.addWidget(self.home_page)
        self.stack.addWidget(self.player_page)
        self.stack.addWidget(self.editor_page)

        self.home_page.open_player_requested.connect(self.show_player)
        self.home_page.open_editor_requested.connect(self.show_editor)
        self.player_page.home_requested.connect(self.show_home)
        self.player_page.editor_requested.connect(self.show_editor)
        self.player_page.fullscreen_requested.connect(self.toggle_fullscreen)
        self.editor_page.home_requested.connect(self.show_home)
        self.editor_page.player_requested.connect(self.show_player)

        self._create_menus()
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

        help_menu = self.menuBar().addMenu("&Help")
        about_action = QAction("About", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)

    def show_home(self) -> None:
        self.player_page.deactivate()
        self.stack.setCurrentWidget(self.home_page)
        self.statusBar().showMessage("Home", 2500)

    def show_player(self) -> None:
        self.stack.setCurrentWidget(self.player_page)
        self.player_page.activate()
        self.statusBar().showMessage("Video Player", 2500)

    def show_editor(self) -> None:
        self.player_page.deactivate()
        self.stack.setCurrentWidget(self.editor_page)
        self.statusBar().showMessage("Video Editor integration is scheduled for the next phase", 5000)

    def open_media(self) -> None:
        self.show_player()
        # Defer the dialog until the Player page is current and its video surface
        # has had an opportunity to initialize libmpv.
        from PySide6.QtCore import QTimer
        QTimer.singleShot(250, self.player_page.open_media_dialog)

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "About Video Trimmer & Compressor",
            "Video Trimmer & Compressor Desktop Preview\n"
            "Stage 1A — Desktop shell and navigation\n\n"
            "Local-first media playback powered by libmpv.\n"
            "The existing video editor will be integrated in a later stage.",
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        self.player_page.shutdown()
        event.accept()
