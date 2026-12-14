import serial.tools.list_ports
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QDialog, QGridLayout, QLabel, QPushButton, QComboBox
)
from PyQt5.QtCore import pyqtSignal
from pyhavior.core.boards import get_board_name


class EnterCOMDialog(QDialog):
    """Dialog window to set the COM port for serial communication.
    
    Appears when clicking 'COM ports' button in Main window.
    """

    com_port = pyqtSignal(str)
    arduino_disabled = pyqtSignal()  # "No Arduino (dry run)" was chosen

    NO_ARDUINO_LABEL = 'No Arduino (dry run)'

    def __init__(self, allow_none: bool = False) -> None:
        """
        Parameters
        ----------
        allow_none: bool
            Offer a "No Arduino" choice. Only meaningful for recording
            sessions: the bench tests need a real port.
        """
        super().__init__()

        self.setWindowTitle('Select board COM port')
        self.setWindowIcon(QIcon('..\\pyhavior_icon.png'))
        self.layout = QGridLayout(self)

        self.layout.addWidget(QLabel('COM port :'), 0, 0)

        self.com = QComboBox()

        try:
            ports = serial.tools.list_ports.comports()
        except OSError as exc:
            ports = []
            self.layout.addWidget(QLabel(f'Could not list serial ports: {exc}'), 2, 0, 1, 3)
        for port in ports:
            board_name = get_board_name(port)
            self.com.addItem(f"{port.device} - {board_name}", port.device)

        if allow_none:
            self.com.addItem(self.NO_ARDUINO_LABEL, None)

        self.com.setPlaceholderText('COM port')
        self.com.setCurrentIndex(-1)

        self.layout.addWidget(self.com, 0, 1, 1, 2)

        self.ok_button = QPushButton('Ok')
        self.ok_button.clicked.connect(self.getcom_port)
        self.ok_button.setEnabled(False)
        self.com.currentIndexChanged.connect(
            lambda index: self.ok_button.setEnabled(index >= 0))
        self.layout.addWidget(self.ok_button, 1, 1)

        self.cancel_button = QPushButton('Cancel')
        self.cancel_button.clicked.connect(self.reject)
        self.layout.addWidget(self.cancel_button, 1, 2, 1, 1)

    def getcom_port(self) -> None:
        """Get selected COM port and emit signal."""
        if self.com.currentIndex() < 0:
            return
        selected_port = self.com.currentData()
        if selected_port is None:
            self.arduino_disabled.emit()
        else:
            self.com_port.emit(selected_port)
        self.accept()
