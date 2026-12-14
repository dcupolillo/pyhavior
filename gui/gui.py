"""Main window for configuring and running Pyhavior sessions."""

import sys
from pathlib import Path

import cv2
from PyQt5 import QtGui, QtWidgets
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QGroupBox, QMainWindow, QVBoxLayout, QWidget
from serial.tools import list_ports

from pyhavior.core.boards import detect_arduino_port
from pyhavior.gui.frames import HardwareFrame, InfoDisplayFrame, RecordFrame, SaveFrame, SetupFrame

try:
    if hasattr(cv2, "utils") and hasattr(cv2.utils, "logging"):
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
except Exception:
    pass


class Main(QMainWindow):
    """Main window of the behavior-controlling interface."""

    def __init__(self) -> None:
        super().__init__()
        self.init_window()
        self.init_frames()
        self.resize(self.sizeHint().width(), self.sizeHint().height())

    def init_window(self) -> None:
        self.setWindowTitle('Pyhavior')
        icon_path = Path(__file__).resolve().parents[1] / 'pyhavior_icon.ico'
        QtWidgets.QApplication.setWindowIcon(QIcon(str(icon_path)))
        # Qt's file and folder pickers can inherit the application icon.
        QtWidgets.QApplication.setAttribute(Qt.AA_DontUseNativeDialogs)

        self.main_widget = QWidget()
        self.setCentralWidget(self.main_widget)
        self.layout = QVBoxLayout(self.main_widget)
        self.layout.setContentsMargins(20, 16, 20, 20)
        self.layout.setSpacing(12)

    def init_frames(self) -> None:
        self.info_display_frame = InfoDisplayFrame()
        self.save_frame = SaveFrame()

        try:
            ports = list_ports.comports()
        except OSError as exc:
            print(f"Could not list serial ports: {exc}")
            ports = []
        self.record_frame = RecordFrame(
            self.save_frame, self.info_display_frame,
            default_com_port=detect_arduino_port(ports))
        self.hardware_frame = HardwareFrame(self.record_frame)
        self.setup_frame = SetupFrame(self.record_frame, self.info_display_frame)

        recording = QGroupBox('Recording')
        recording_layout = QVBoxLayout(recording)
        recording_layout.setContentsMargins(14, 14, 14, 14)
        recording_layout.setSpacing(8)
        recording_layout.addWidget(self.save_frame)
        recording_layout.addWidget(self.record_frame)
        self.record_frame.record_button.setMinimumWidth(118)
        self.record_frame.stop_button.setMinimumWidth(88)

        for section in (self.hardware_frame, self.setup_frame, recording):
            self.layout.addWidget(section)
        self.layout.addStretch()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        """Shut down the session and hardware workers before closing."""
        self.record_frame.shutdown()
        self.hardware_frame.shutdown()
        event.accept()


def run_app():
    """Run the Pyhavior application."""
    if not QtWidgets.QApplication.instance():
        app = QtWidgets.QApplication(sys.argv)
    else:
        app = QtWidgets.QApplication.instance()

    app.setQuitOnLastWindowClosed(True)

    pyhavior_window = Main()
    pyhavior_window.show()

    if not QtWidgets.QApplication.instance():
        sys.exit(app.exec_())
    else:
        app.exec_()
