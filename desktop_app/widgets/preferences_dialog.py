"""Application preferences window."""
from __future__ import annotations

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QKeySequenceEdit, QLineEdit, QMessageBox,
                               QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from desktop_app.preferences import SHORTCUTS


class PreferencesDialog(QDialog):
    def __init__(self, page) -> None:
        super().__init__(page.window())
        self.page, prefs = page, page.preferences
        self.setWindowTitle("Preferences")
        self.resize(480, 560)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        general = QWidget()
        form = QFormLayout(general)
        self.volume = QSpinBox()
        self.volume.setRange(0, 100)
        self.volume.setValue(prefs.get("volume"))
        form.addRow("Default volume", self.volume)

        def combo(label, options, current):
            box = QComboBox()
            for value, text in options:
                box.addItem(text, value)
            box.setCurrentIndex(max(0, box.findData(current)))
            form.addRow(label, box)
            return box

        speeds = [page.speed_combo.itemText(i).rstrip("×") for i in range(page.speed_combo.count())]
        self.speed = combo("Default speed", [(s, f"{s}×") for s in speeds], prefs.get("speed"))
        self.resume = combo("Previously watched files", (("ask", "Ask to resume"),
                            ("always", "Always resume"), ("never", "Start from beginning")),
                            prefs.get("resume"))
        self.theme = combo("Theme", (("dark", "Dark"), ("light", "Light")), prefs.get("theme"))
        self.subtitle_language = QLineEdit(prefs.get("subtitle_language"))
        self.audio_language = QLineEdit(prefs.get("audio_language"))
        for label, edit in (("Subtitle language", self.subtitle_language),
                            ("Audio language", self.audio_language)):
            edit.setPlaceholderText("e.g. eng,en (blank = file default)")
            form.addRow(label, edit)
        self.subtitles_on = QCheckBox("Show subtitles by default")
        self.subtitles_on.setChecked(prefs.get("subtitles_on"))
        form.addRow(self.subtitles_on)
        self.folder = page.video.state["screenshot_dir"]
        folder = QPushButton(self.folder or "Pictures (default)")

        def choose():
            path = QFileDialog.getExistingDirectory(self, "Screenshot folder")
            if path:
                self.folder = path
                folder.setText(path)

        folder.clicked.connect(lambda _=False: choose())
        form.addRow("Screenshot folder", folder)
        appearance = QPushButton("Subtitle and audio settings…")
        appearance.clicked.connect(lambda _=False: (self.reject(), page.show_settings()))
        form.addRow(appearance)
        tabs.addTab(general, "General")

        keys = QWidget()
        key_form = QFormLayout(keys)
        self.keys = {}
        for action, (label, _) in SHORTCUTS.items():
            edit = self.keys[action] = QKeySequenceEdit(QKeySequence(prefs.shortcut(action)))
            edit.setMaximumSequenceLength(1)
            key_form.addRow(label, edit)
        reset = QPushButton("Restore default keys")
        reset.clicked.connect(lambda _=False: [
            self.keys[a].setKeySequence(QKeySequence(k)) for a, (_, k) in SHORTCUTS.items()])
        key_form.addRow(reset)
        from PySide6.QtWidgets import QScrollArea
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(keys)
        tabs.addTab(scroll, "Shortcuts")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self) -> None:
        prefs = self.page.preferences
        try:
            prefs.set_shortcuts({a: e.keySequence().toString() for a, e in self.keys.items()})
        except ValueError as exc:
            QMessageBox.warning(self, "Shortcuts", str(exc))
            return
        for key, value in (("volume", self.volume.value()), ("speed", self.speed.currentData()),
                           ("resume", self.resume.currentData()),
                           ("theme", self.theme.currentData()),
                           ("subtitle_language", self.subtitle_language.text().strip()),
                           ("audio_language", self.audio_language.text().strip()),
                           ("subtitles_on", self.subtitles_on.isChecked())):
            prefs.set(key, value)
        self.page.video.state["screenshot_dir"] = self.folder
        self.page.apply_preferences()
        super().accept()
