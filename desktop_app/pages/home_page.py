"""Home screen with the two primary application destinations.

The destination cards use QFrame rather than putting a layout inside a
QPushButton. This keeps their content layout reliable across Qt styles and
Windows DPI settings while preserving mouse and keyboard activation.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class DestinationCard(QFrame):
    """Large clickable and keyboard-accessible Home destination card."""

    clicked = Signal()

    def __init__(
        self,
        *,
        eyebrow: str,
        title: str,
        description: str,
        action: str,
        symbol: str,
        accent: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("homeDestinationCard")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMinimumHeight(300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(title)
        self.setAccessibleDescription(description)
        self.setToolTip(action)
        # Child labels are visual-only; let mouse clicks reach the card itself.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)

        self.setStyleSheet(
            "QFrame#homeDestinationCard {"
            " background-color: #171f2b;"
            " border: 1px solid #34445a;"
            " border-radius: 18px;"
            "}"
            "QFrame#homeDestinationCard:hover {"
            " background-color: #1c2939;"
            " border: 1px solid #6098d5;"
            "}"
            "QFrame#homeDestinationCard:focus {"
            " border: 2px solid #79b6ff;"
            "}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(13)

        top_row = QHBoxLayout()
        top_row.setSpacing(14)

        icon = QLabel(symbol)
        icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        icon.setObjectName("homeCardIcon")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setFixedSize(62, 62)
        icon.setStyleSheet(
            f"background-color: {accent};"
            " color: #ffffff;"
            " border: 1px solid rgba(255,255,255,0.16);"
            " border-radius: 16px;"
            " font-size: 25pt;"
            " font-weight: 700;"
        )
        top_row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        top_row.addStretch(1)

        badge = QLabel("OPEN")
        badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        badge.setStyleSheet(
            "color: #9eb5d0; background: #202b3a;"
            " border: 1px solid #35465c; border-radius: 9px;"
            " padding: 5px 9px; font-size: 8pt; font-weight: 700;"
            " letter-spacing: 1px;"
        )
        top_row.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top_row)

        eyebrow_label = QLabel(eyebrow)
        eyebrow_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        eyebrow_label.setStyleSheet(
            "color: #83b9f5; font-size: 8.5pt; font-weight: 700;"
            " letter-spacing: 1.4px; background: transparent; border: none;"
        )
        layout.addWidget(eyebrow_label)

        title_label = QLabel(title)
        title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        title_label.setStyleSheet(
            "color: #f4f7fc; font-size: 22pt; font-weight: 750;"
            " background: transparent; border: none;"
        )
        title_label.setWordWrap(True)
        layout.addWidget(title_label)

        description_label = QLabel(description)
        description_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        description_label.setStyleSheet(
            "color: #a8b5c6; font-size: 10pt; line-height: 1.4;"
            " background: transparent; border: none;"
        )
        description_label.setWordWrap(True)
        description_label.setMinimumHeight(54)
        layout.addWidget(description_label)

        layout.addStretch(1)

        action_row = QHBoxLayout()
        action_label = QLabel(action)
        action_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        action_label.setStyleSheet(
            "color: #a5ceff; font-size: 10pt; font-weight: 700;"
            " background: transparent; border: none;"
        )
        arrow = QLabel("→")
        arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        arrow.setStyleSheet(
            "color: #a5ceff; font-size: 17pt; font-weight: 700;"
            " background: transparent; border: none;"
        )
        action_row.addWidget(action_label)
        action_row.addStretch(1)
        action_row.addWidget(arrow)
        layout.addLayout(action_row)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class HomePage(QWidget):
    open_player_requested = Signal()
    open_editor_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(54, 38, 54, 34)
        root.setSpacing(20)

        header = QHBoxLayout()
        brand = QVBoxLayout()
        brand.setSpacing(9)

        eyebrow = QLabel("YOUR LOCAL MEDIA WORKSPACE")
        eyebrow.setObjectName("eyebrow")

        title = QLabel("VIDEO TRIMMER\n& COMPRESSOR")
        title.setObjectName("brandTitle")
        title.setTextFormat(Qt.TextFormat.PlainText)

        tagline = QLabel("One workspace for watching, editing and managing your videos.")
        tagline.setObjectName("muted")
        tagline.setWordWrap(True)

        brand.addWidget(eyebrow)
        brand.addWidget(title)
        brand.addWidget(tagline)
        header.addLayout(brand, 1)

        version = QLabel("DESKTOP PREVIEW  ·  0.1.0")
        version.setObjectName("muted")
        version.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        header.addWidget(version)
        root.addLayout(header)

        section_title = QLabel("Choose where you want to start")
        section_title.setObjectName("sectionTitle")
        root.addWidget(section_title)

        cards = QHBoxLayout()
        cards.setSpacing(20)

        self.player_card = DestinationCard(
            eyebrow="WATCH & MANAGE",
            title="Video Player",
            description=(
                "Play your local videos and audio, control playback, manage "
                "subtitles and explore your media library."
            ),
            action="Open Video Player",
            symbol="▶",
            accent="#24558a",
        )
        self.editor_card = DestinationCard(
            eyebrow="CREATE & PROCESS",
            title="Video Editor",
            description=(
                "Trim, merge and compress videos using the existing "
                "Video Trimmer & Compressor editing tools."
            ),
            action="Open Video Editor",
            symbol="✂",
            accent="#51427b",
        )
        self.player_card.clicked.connect(self.open_player_requested.emit)
        self.editor_card.clicked.connect(self.open_editor_requested.emit)

        cards.addWidget(self.player_card, 1)
        cards.addWidget(self.editor_card, 1)
        root.addLayout(cards, 1)

        footer = QFrame()
        footer.setObjectName("surfaceCard")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(18, 12, 18, 12)

        footer_text = QLabel("LOCAL-FIRST MEDIA TOOLS")
        footer_text.setObjectName("muted")
        footer_note = QLabel("Your media stays on this computer.")
        footer_note.setObjectName("muted")

        footer_layout.addWidget(footer_text)
        footer_layout.addStretch(1)
        footer_layout.addWidget(footer_note)
        root.addWidget(footer)
