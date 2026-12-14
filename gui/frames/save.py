from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFileDialog
from PyQt5.QtCore import pyqtSignal


class SaveFrame(QFrame):
    """
    Frame for selecting save destination folder.
    """

    dest_folder = pyqtSignal(str)

    def __init__(self) -> None:

        super().__init__()

        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(8)

        self.init_entries()

    def init_entries(self) -> None:
        """Initialize the input entries for the save frame."""
        save_label = QLabel('Output folder')
        self.folder = QLineEdit()
        save_label.setBuddy(self.folder)
        self.layout.addWidget(save_label)
        self.layout.addWidget(self.folder, 1)

        self.choose_button = QPushButton('Browse…')
        self.choose_button.clicked.connect(self.choose_folder)
        self.layout.addWidget(self.choose_button)

    def choose_folder(self) -> None:
        """Open a folder selection dialog and update the folder entry."""

        folder_path = QFileDialog.getExistingDirectory(
            self, "Select Folder")

        if folder_path:
            self.folder.setText(folder_path)
            self.dest_folder.emit(folder_path)
            print(f"Saving in: {folder_path}")
