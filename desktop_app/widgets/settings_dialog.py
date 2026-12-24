"""Non-modal settings window; changes apply live to the playing video."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox,
                               QFileDialog, QFontComboBox, QFormLayout, QGridLayout,
                               QHBoxLayout, QLabel, QPushButton, QSlider, QSpinBox,
                               QTabWidget, QVBoxLayout, QWidget)

from desktop_app.services.audio import BANDS, PRESETS
from desktop_app.services.video import CROPS, IMAGE


def _button(text, slot):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(lambda _=False: slot())
    return button


def _row(*widgets):
    row = QHBoxLayout()
    for widget in widgets:
        row.addWidget(widget)
    return row


def _combo(options, current, slot):
    """options: (value, label) pairs."""
    combo = QComboBox()
    for value, label in options:
        combo.addItem(label, value)
    combo.setCurrentIndex(max(0, combo.findData(current)))
    combo.currentIndexChanged.connect(lambda _: slot(combo.currentData()))
    return combo


def _check(text, value, slot):
    box = QCheckBox(text)
    box.setChecked(value)
    box.toggled.connect(slot)
    return box


def _spin(value, low, high, step, slot):
    box = QDoubleSpinBox() if isinstance(step, float) else QSpinBox()
    box.setRange(low, high)
    box.setSingleStep(step)
    box.setValue(value)
    box.valueChanged.connect(slot)
    return box


def _delay_row(service, after=lambda: None):
    label = QLabel()

    def change(step):
        service.set_delay(0) if step is None else service.shift(step)
        label.setText(f"{service.delay:+.1f} s")
        after()

    label.setText(f"{service.delay:+.1f} s")
    buttons = [_button(f"{step:+g}", lambda s=step: change(s))
               for step in (-1, -0.5, -0.1, 0.1, 0.5, 1)]
    return _row(label, *buttons, _button("Reset", lambda: change(None)))


class SettingsDialog(QDialog):
    TABS = ("Subtitles", "Audio", "Video", "Info")

    def __init__(self, page) -> None:
        super().__init__(page.window())
        self.page = page
        self.setWindowTitle("Playback settings")
        self.resize(560, 520)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.rebuild()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_info)
        self._timer.start(1000)

    def rebuild(self, tab: int | None = None) -> None:
        tab = self.tabs.currentIndex() if tab is None else tab
        while self.tabs.count():
            widget = self.tabs.widget(0)
            self.tabs.removeTab(0)
            widget.deleteLater()
        for name, build in zip(self.TABS, (self._subtitles, self._audio, self._video, self._info)):
            widget = QWidget()
            build(QFormLayout(widget))
            self.tabs.addTab(widget, name)
        self.tabs.setCurrentIndex(max(0, tab))

    def _color(self, key):
        subs = self.page.subtitles
        button = QPushButton(subs.state[key])

        def pick():
            color = QColorDialog.getColor(QColor(subs.state[key]), self, "Choose color",
                                          QColorDialog.ColorDialogOption.ShowAlphaChannel)
            if color.isValid():
                value = color.name(QColor.NameFormat.HexArgb).upper()  # mpv: #AARRGGBB
                subs.set(key, value)
                button.setText(value)

        button.setAutoDefault(False)
        button.clicked.connect(lambda _=False: pick())
        return button

    def _subtitles(self, form):
        page, subs = self.page, self.page.subtitles
        form.addRow(_row(_button("Load subtitle files…", page.open_external_subtitle),
                         _button("Subtitles off", lambda: page.select_track("sid", "no")),
                         _button("Remove external", lambda: page.remove_external("sub"))))
        form.addRow("Delay", _delay_row(subs, page.remember_delay))
        font = QFontComboBox()
        font.setCurrentFont(QFont(subs.state["sub-font"]))
        font.currentFontChanged.connect(lambda f: subs.set("sub-font", f.family()))
        form.addRow("Font", font)
        for label, key, low, high, step in (
                ("Font size", "sub-font-size", 10, 120, 1),
                ("Scale", "sub-scale", 0.1, 5.0, 0.1),
                ("Outline thickness", "sub-border-size", 0.0, 10.0, 0.5),
                ("Shadow offset", "sub-shadow-offset", 0.0, 10.0, 0.5),
                ("Position (100 = bottom)", "sub-pos", 0, 150, 1),
                ("Horizontal margin", "sub-margin-x", 0, 300, 1),
                ("Vertical margin", "sub-margin-y", 0, 600, 1)):
            form.addRow(label, _spin(subs.state[key], low, high, step,
                                     lambda v, k=key: subs.set(k, v)))
        for label, key in (("Text color", "sub-color"), ("Outline color", "sub-border-color"),
                           ("Shadow color", "sub-shadow-color"),
                           ("Background (alpha = opacity)", "sub-back-color")):
            form.addRow(label, self._color(key))
        form.addRow("Anchor", _combo((("bottom", "Bottom"), ("top", "Top")),
                    subs.state["sub-align-y"], lambda v: subs.set("sub-align-y", v)))
        form.addRow("ASS/SSA styling", _combo(
            (("scale", "Keep file styling"), ("force", "Use my settings")),
            subs.state["sub-ass-override"], lambda v: subs.set("sub-ass-override", v)))
        form.addRow(_button("Reset appearance", lambda: (subs.reset(), self.rebuild())))

    def _audio(self, form):
        page, audio = self.page, self.page.audio
        state = audio.state
        form.addRow(_row(_button("Load audio file…", page.open_external_audio),
                         _button("Remove external", lambda: page.remove_external("audio"))))
        form.addRow("Delay", _delay_row(audio))
        form.addRow("Output device", _combo(audio.devices(), state["audio-device"],
                                            lambda v: audio.set("audio-device", v)))
        form.addRow("Channels", _combo(
            (("auto-safe", "Automatic"), ("stereo", "Stereo"), ("mono", "Mono")),
            state["audio-channels"], lambda v: audio.set("audio-channels", v)))
        form.addRow("ReplayGain", _combo((("no", "Off"), ("track", "Track"), ("album", "Album")),
                    state["replaygain"], lambda v: audio.set("replaygain", v)))
        form.addRow(_row(
            _check("Normalize", state["normalize"], lambda v: audio.set("normalize", v)),
            _check("Keep pitch at other speeds", state["audio-pitch-correction"],
                   lambda v: audio.set("audio-pitch-correction", v))))
        enabled = _check("Enable equalizer", state["enabled"], lambda v: audio.set("enabled", v))
        presets = _combo([(n, n) for n in (*PRESETS, "Custom")], state["preset"],
                         lambda v: (audio.set_preset(v), show()))
        form.addRow(_row(enabled, presets,
                         _button("Reset EQ", lambda: (audio.reset_equalizer(), show()))))
        grid, sliders = QGridLayout(), []

        def show():
            for slider, gain in zip(sliders, audio.state["gains"]):
                slider.blockSignals(True)
                slider.setValue(int(gain))
                slider.blockSignals(False)
            presets.blockSignals(True)
            presets.setCurrentIndex(presets.findData(audio.state["preset"]))
            presets.blockSignals(False)

        for index, band in enumerate(BANDS):
            slider = QSlider(Qt.Orientation.Vertical)
            slider.setRange(-12, 12)
            slider.setMinimumHeight(110)
            slider.valueChanged.connect(
                lambda v, i=index: (audio.set_gain(i, v), show()))
            slider.valueChanged.connect(lambda v, s=slider: s.setToolTip(f"{v:+d} dB"))
            sliders.append(slider)
            grid.addWidget(slider, 0, index, Qt.AlignmentFlag.AlignHCenter)
            grid.addWidget(QLabel(f"{band // 1000}k" if band >= 1000 else str(band)),
                           1, index, Qt.AlignmentFlag.AlignHCenter)
        show()
        form.addRow(grid)

    def _video(self, form):
        page, video = self.page, self.page.video
        aspect = QComboBox()
        aspect.setEditable(True)
        aspect.addItems(["Original", "16:9", "4:3", "21:9"])
        current = video.geometry["aspect"]
        aspect.setCurrentText("Original" if current == "no" else current)
        apply = lambda: page.run("Aspect ratio", video.set_aspect, aspect.currentText())
        aspect.activated.connect(lambda _: apply())
        aspect.lineEdit().editingFinished.connect(apply)
        form.addRow("Aspect (or type W:H)", aspect)
        form.addRow("Zoom", _row(_button("−", lambda: video.zoom(-0.1)),
                                 _button("+", lambda: video.zoom(0.1)),
                                 _button("Reset", lambda: video.set("zoom", 0.0))))
        form.addRow("Rotate", _combo([(a, f"{a}°") for a in (0, 90, 180, 270)],
                    video.geometry["rotate"], lambda v: video.set("rotate", v)))
        form.addRow("Crop", _combo([(n, n) for n in CROPS], video.geometry["crop"],
                    lambda v: video.set("crop", v)))
        form.addRow("Flip", _row(*[
            _check(text, video.geometry[key], lambda v, k=key: video.set(k, v))
            for text, key in (("Horizontal", "hflip"), ("Vertical", "vflip"))]))
        for key in IMAGE:
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(-100, 100)
            slider.setValue(video.state[key])
            slider.valueChanged.connect(lambda v, k=key: video.set(k, v))
            form.addRow(key.title(), slider)
        form.addRow("Sharpness", _spin(float(video.state["sharpen"]), -1.0, 2.0, 0.1,
                                       lambda v: video.set("sharpen", v)))
        form.addRow(_check("Deinterlace", video.state["deinterlace"],
                           lambda v: video.set("deinterlace", v)))
        form.addRow("Frame", _row(_button("◀ Back", lambda: page.step_frame(True)),
                                  _button("Forward ▶", lambda: page.step_frame(False))))
        form.addRow("A-B loop", _row(_button("Set A", lambda: page.mark_loop(0)),
                                     _button("Set B", lambda: page.mark_loop(1)),
                                     _button("Clear", page.clear_loop)))
        folder = QPushButton(video.state["screenshot_dir"] or "Pictures (default)")

        def choose():
            path = QFileDialog.getExistingDirectory(self, "Screenshot folder")
            if path:
                video.state["screenshot_dir"] = path
                folder.setText(path)

        folder.setAutoDefault(False)
        folder.clicked.connect(lambda _=False: choose())
        form.addRow("Save to", folder)
        form.addRow("Screenshot", _row(
            _combo([(f, f.upper()) for f in ("png", "jpg", "webp")],
                   video.state["screenshot_format"],
                   lambda v: video.state.update(screenshot_format=v)),
            _button("Capture", page.take_screenshot)))
        form.addRow(_button("Reset video settings", lambda: (video.reset(), self.rebuild())))

    def _info(self, form):
        self._info_label = QLabel()
        self._info_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow(self._info_label)
        self._update_info()

    def _update_info(self):
        if not self.isVisible() and self._info_label.text():
            return  # no polling while the window is closed
        if self.page.controller is None or self.page.current_file is None:
            self._info_label.setText("No media loaded.")
            return
        lines = [f"{k}: {v}" for k, v in self.page.video.diagnostics()]
        unsupported = sorted(self.page.subtitles.unsupported | self.page.audio.unsupported
                             | self.page.video.unsupported)
        if unsupported:
            lines.append("Not supported by this libmpv: " + ", ".join(unsupported))
        self._info_label.setText("\n".join(lines))
