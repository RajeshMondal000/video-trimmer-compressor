"""Temporary Editor destination until the existing Flask editor is embedded."""
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget


class EditorPlaceholderPage(QWidget):
    home_requested = Signal()
    player_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(48, 40, 48, 40)
        layout.setSpacing(16)
        layout.addStretch(1)

        eyebrow = QLabel("EDITOR WORKSPACE")
        eyebrow.setObjectName("eyebrow")
        eyebrow.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        title = QLabel("Video Editor")
        title.setObjectName("pageTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        message = QLabel(
            "The desktop Editor destination is reserved in the new navigation.\n\n"
            "Your existing Flask-based editor has not been changed. We will embed it "
            "into this desktop application in the Editor integration stage, after "
            "the Player is complete.\n\n"
            "For now, you can continue using the existing editor by running "
            "python app.py from the project folder."
        )
        message.setObjectName("muted")
        message.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        message.setWordWrap(True)
        layout.addWidget(eyebrow)
        layout.addWidget(title)
        layout.addWidget(message)

        actions = QVBoxLayout()
        actions.setSpacing(10)
        back_player = QPushButton("Return to Video Player")
        back_player.setObjectName("primaryButton")
        back_player.clicked.connect(self.player_requested.emit)
        home = QPushButton("Back to Home")
        home.setObjectName("secondaryButton")
        home.clicked.connect(self.home_requested.emit)
        actions.addWidget(back_player)
        actions.addWidget(home)
        layout.addLayout(actions)
        layout.addStretch(1)
