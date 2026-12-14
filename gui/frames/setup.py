from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QFileDialog, QGridLayout, QGroupBox, QMessageBox, QPushButton, QVBoxLayout)

from pyhavior.core import ProtocolRunner
from pyhavior.gui.dialogs import EnterInfoDialog
from pyhavior.gui.dialogs.protocol_builder import ProtocolBuilderDialog
from .button_grid import arrange_buttons
from .info_display import InfoDisplayFrame
from .record import RecordFrame


class SetupFrame(QGroupBox):
    """
    Subject information, protocol selection, and session details.
    """

    def __init__(
            self,
            record_frame: RecordFrame,
            info_display: InfoDisplayFrame
    ) -> None:
        
        super().__init__('Setup')
        
        self.record_frame = record_frame

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        actions = QGridLayout()
        layout.addLayout(actions)
        layout.addWidget(info_display)

        self.info_button = QPushButton('Enter info')
        self.info_button.clicked.connect(self.set_info)

        self.protocol_button = QPushButton()
        self.protocol_button.clicked.connect(self.select_protocol)
        self.builder_button = QPushButton('Protocol Builder')
        self.builder_button.clicked.connect(self.open_protocol_builder)
        arrange_buttons(actions, (self.info_button, self.protocol_button, self.builder_button))

        record_frame.session_active.connect(self.set_session_active)
        record_frame.selection_changed.connect(self.update_protocol_button)
        self.update_protocol_button()

    def set_session_active(self, active: bool) -> None:
        """Enable or disable setup buttons based on session activity."""
        self.info_button.setEnabled(not active)
        self.protocol_button.setEnabled(not active)
        self.builder_button.setEnabled(not active)

    def set_info(self) -> None:
        """Open the dialog to enter subject information."""
        dialog = EnterInfoDialog()
        dialog.info_entered.connect(self.record_frame.handle_info)
        dialog.exec_()

    def update_protocol_button(self) -> None:
        """Update the protocol button text and tooltip based on the current selection."""
        name = self.record_frame.protocol_name or 'Not selected'
        visible = self.protocol_button.fontMetrics().elidedText(
            name, Qt.ElideMiddle, self.protocol_button.minimumWidth() - 24)
        self.protocol_button.setText('Protocol\n' + visible.replace('&', '&&'))
        path = self.record_frame.protocol_path
        self.protocol_button.setToolTip(str(path) if path else name)

    def select_protocol(self) -> None:
        """Open a file dialog to select a protocol JSON file."""
        current = self.record_frame.protocol_path
        if current and current.parent.is_dir():
            start = current.parent
        else:
            user_dir = ProtocolRunner.user_dir()
            start = user_dir if user_dir.is_dir() else ProtocolRunner.bundled_dir()

        path, _ = QFileDialog.getOpenFileName(
            self, 'Select Protocol', str(start), 'JSON files (*.json)')
        if path:
            self.record_frame.handle_protocol_selection(Path(path))

    def open_protocol_builder(self) -> None:
        """Open the protocol builder dialog."""
        try:
            dialog = ProtocolBuilderDialog(self, self.record_frame.protocol_path)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, 'Protocol Builder', str(error))
            return
        dialog.exec_()
