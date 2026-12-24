"""Shared dark theme for the desktop application."""

APP_STYLESHEET = r"""
QMainWindow, QWidget {
    background: #10141b;
    color: #e9edf4;
    font-family: "Segoe UI";
    font-size: 10pt;
}
QMenuBar {
    background: #141a23;
    color: #dce4ef;
    border-bottom: 1px solid #263244;
    padding: 3px 8px;
}
QMenuBar::item { padding: 6px 10px; background: transparent; }
QMenuBar::item:selected { background: #27364a; border-radius: 5px; }
QMenu {
    background: #1a2330;
    color: #e9edf4;
    border: 1px solid #344256;
    padding: 5px;
}
QMenu::item { padding: 7px 26px 7px 12px; border-radius: 4px; }
QMenu::item:selected { background: #2b5e98; }
QPushButton, QToolButton, QComboBox {
    background: #202a38;
    color: #e9edf4;
    border: 1px solid #35445a;
    border-radius: 8px;
    padding: 9px 13px;
    min-height: 20px;
}
QPushButton:hover, QToolButton:hover, QComboBox:hover { background: #2a394d; }
QPushButton:pressed, QToolButton:pressed { background: #172231; }
QPushButton:disabled, QToolButton:disabled { color: #697587; background: #1a202a; }
QPushButton#primaryButton {
    background: #2563c7;
    border-color: #397fe0;
    color: #ffffff;
    font-weight: 650;
}
QPushButton#primaryButton:hover { background: #3479dc; }
QPushButton#secondaryButton { background: #1a222e; }
QLabel#brandTitle { color: #f5f7fb; font-size: 25pt; font-weight: 750; letter-spacing: 1px; }
QLabel#pageTitle { color: #f2f5fa; font-size: 19pt; font-weight: 700; }
QLabel#sectionTitle { color: #e8edf5; font-size: 12pt; font-weight: 650; }
QLabel#muted { color: #91a0b3; }
QLabel#eyebrow { color: #78aef3; font-size: 9pt; font-weight: 700; letter-spacing: 1.5px; }
QLabel#fileLabel { color: #e6edf6; font-weight: 650; }
QLabel#timeLabel { color: #c7d1df; font-family: Consolas; font-size: 9pt; min-width: 76px; }
QFrame#surfaceCard {
    background: #171f2b;
    border: 1px solid #2b394b;
    border-radius: 16px;
}
QFrame#videoSurface {
    background: #05070a;
    border: 1px solid #2c394a;
    border-radius: 10px;
}
QFrame#heroAccent {
    background: #1b2d45;
    border: 1px solid #31557f;
    border-radius: 16px;
}
QSlider::groove:horizontal { height: 5px; background: #303d4f; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #4c97f0; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #f4f8ff;
    border: 1px solid #79b0f1;
    width: 13px;
    margin: -5px 0;
    border-radius: 6px;
}
QComboBox QAbstractItemView {
    background: #1b2431;
    color: #e9edf4;
    selection-background-color: #2b5e98;
    border: 1px solid #35445a;
}
QPushButton#transport { padding: 8px 9px; }
QPushButton:checked { background: #2b5e98; border-color: #4c97f0; }
QListWidget { background: #141a23; border: 1px solid #2b394b; border-radius: 10px; padding: 4px; }
QListWidget::item { padding: 6px; border-radius: 6px; }
QListWidget::item:selected { background: #26364c; }
QFrame#videoSurface[fullscreen="true"] { border: none; border-radius: 0; background: #000000; }
QStatusBar { background: #141a23; color: #93a0b1; border-top: 1px solid #263244; }
"""
