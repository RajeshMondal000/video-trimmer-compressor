"""Home screen with the two primary application destinations."""
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class HomePage(QWidget):
    open_player_requested = Signal()
    open_editor_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(54, 42, 54, 36)
        root.setSpacing(22)

        top = QHBoxLayout()
        brand = QVBoxLayout()
        eyebrow = QLabel("YOUR LOCAL MEDIA WORKSPACE")
        eyebrow.setObjectName("eyebrow")
        title = QLabel("VIDEO TRIMMER\n& COMPRESSOR")
        title.setObjectName("brandTitle")
        title.setTextFormat(Qt.TextFormat.PlainText)
        tagline = QLabel("One workspace for watching, editing and managing your videos.")
        tagline.setObjectName("muted")
        brand.addWidget(eyebrow)
        brand.addWidget(title)
        brand.addWidget(tagline)
        top.addLayout(brand, 1)
        version = QLabel("DESKTOP PREVIEW  ·  0.1.0")
        version.setObjectName("muted")
        version.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        top.addWidget(version)
        root.addLayout(top)
        root.addSpacing(10)

        section_title = QLabel("Choose where you want to start")
        section_title.setObjectName("sectionTitle")
        root.addWidget(section_title)

        cards = QHBoxLayout()
        cards.setSpacing(18)
        self.player_card = self._make_card(
            eyebrow="WATCH & MANAGE",
            title="Video Player",
            description=(
                "Play your local videos and audio, control playback, "
                "manage subtitles and explore your media."
            ),
            action="Open Video Player",
            accent="player",
        )
        self.editor_card = self._make_card(
            eyebrow="CREATE & PROCESS",
            title="Video Editor",
            description=(
                "Trim, merge and compress videos using the existing "
                "Video Trimmer & Compressor editing tools."
            ),
            action="Open Video Editor",
            accent="editor",
        )
        self.player_card.clicked.connect(self.open_player_requested.emit)
        self.editor_card.clicked.connect(self.open_editor_requested.emit)
        cards.addWidget(self.player_card, 1)
        cards.addWidget(self.editor_card, 1)
        root.addLayout(cards)

        root.addStretch(1)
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

    @staticmethod
    def _make_card(
        *, eyebrow: str, title: str, description: str, action: str, accent: str
    ) -> QPushButton:
        button = QPushButton()
        button.setObjectName("homeCard")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(290)
        button.setStyleSheet(
            "QPushButton#homeCard { text-align: left; background: #171f2b; "
            "border: 1px solid #2d3b4e; border-radius: 16px; padding: 0px; }"
            "QPushButton#homeCard:hover { background: #1d2a3a; border: 1px solid #5486bd; }"
            "QPushButton#homeCard:pressed { background: #142031; }"
        )
        layout = QVBoxLayout(button)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)

        symbol = QLabel("▶" if accent == "player" else "✂")
        symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        symbol.setFixedSize(56, 56)
        symbol.setStyleSheet(
            "background: #1d3b5e; color: #9bcaff; border: 1px solid #315b87; "
            "border-radius: 14px; font-size: 23pt; font-weight: 700;"
            if accent == "player"
            else "background: #35304f; color: #c8b8ff; border: 1px solid #514777; "
            "border-radius: 14px; font-size: 23pt; font-weight: 700;"
        )
        eyebrow_label = QLabel(eyebrow)
        eyebrow_label.setObjectName("eyebrow")
        title_label = QLabel(title)
        title_label.setStyleSheet("font-size: 21pt; font-weight: 700; color: #f0f4fa;")
        title_label.setWordWrap(True)
        description_label = QLabel(description)
        description_label.setObjectName("muted")
        description_label.setWordWrap(True)
        description_label.setMinimumHeight(52)
        action_label = QLabel(f"{action}   →")
        action_label.setStyleSheet("color: #8fc0ff; font-weight: 650; font-size: 10pt;")
        layout.addWidget(symbol)
        layout.addSpacing(5)
        layout.addWidget(eyebrow_label)
        layout.addWidget(title_label)
        layout.addWidget(description_label)
        layout.addStretch(1)
        layout.addWidget(action_label)
        return button
