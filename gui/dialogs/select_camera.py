from __future__ import annotations

from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QDialog, QGridLayout, QLabel, QPushButton, QComboBox
)
from PyQt5.QtCore import pyqtSignal


class SelectCameraDialog(QDialog):
    """Dialog window to select camera device for video recording.
    
    Appears when clicking 'Select Camera' button in Main window.
    The camera list comes from a scan done in the background (see
    HardwareFrame), so the dialog opens instantly. Pass `cameras=None`
    while a scan is still running and call `set_cameras` when it ends.
    """

    camera_selected = pyqtSignal(int)
    camera_disabled = pyqtSignal()  # "No camera" was chosen
    rescan_requested = pyqtSignal()

    NO_CAMERA_LABEL = 'No camera (no video)'
    SCANNING_LABEL = 'Scanning for cameras...'

    def __init__(
            self,
            cameras: list = None,
            selected_camera: int = 0
    ) -> None:
        """
        Initialize the camera selection dialog.

        Parameters
        ----------
        cameras : list, optional
            List of available cameras, each as a `(index, label)` pair.
            If None, the dialog shows a scanning placeholder.
        selected_camera : int, optional
            Index of the currently selected camera.
        """
        
        super().__init__()
        
        self._selected_camera = selected_camera

        self.setWindowTitle('Camera Selection')
        self.setWindowIcon(QIcon('..\\pyhavior_icon.png'))
        self.layout = QGridLayout(self)

        self.layout.addWidget(QLabel('Camera Device:'), 0, 0)

        self.camera_combo = QComboBox()
        self.layout.addWidget(self.camera_combo, 0, 1, 1, 2)

        self.rescan_button = QPushButton('Rescan')
        self.rescan_button.clicked.connect(self.request_rescan)
        self.layout.addWidget(self.rescan_button, 1, 0)

        self.ok_button = QPushButton('Ok')
        self.ok_button.clicked.connect(self.get_camera_device)
        self.layout.addWidget(self.ok_button, 1, 1)

        self.cancel_button = QPushButton('Cancel')
        self.cancel_button.clicked.connect(self.reject)
        self.layout.addWidget(self.cancel_button, 1, 2)

        if cameras is None:
            self.show_scanning()
        else:
            self.set_cameras(cameras)

    def show_scanning(self) -> None:
        """
        Placeholder state while a background scan is running.

        Parameters
        ----------
        None
        """
        self.camera_combo.clear()
        self.camera_combo.addItem(self.SCANNING_LABEL, None)
        self.camera_combo.setEnabled(False)
        self.ok_button.setEnabled(False)
        self.rescan_button.setEnabled(False)

    def request_rescan(self) -> None:
        """
        Request a rescan for available cameras.

        Parameters
        ----------
        None
        """
        self.show_scanning()
        self.rescan_requested.emit()

    def set_cameras(self, cameras: list) -> None:
        """
        Fill the combo with `(index, label)` pairs from a finished scan.

        Parameters
        ----------
        cameras : list
            List of available cameras, each as a `(index, label)` pair.
        """
        self.camera_combo.clear()

        if not cameras:
            print("No cameras found")
        else:
            for cam_index, cam_info in cameras:
                self.camera_combo.addItem(cam_info, cam_index)

        # Always available: the session can run without video
        self.camera_combo.addItem(self.NO_CAMERA_LABEL, None)
        current = self.camera_combo.findData(self._selected_camera)
        self.camera_combo.setCurrentIndex(max(0, current))

        self.camera_combo.setEnabled(True)
        self.ok_button.setEnabled(True)
        self.rescan_button.setEnabled(True)

    def get_selected_camera_index(self) -> int | None:
        """
        Camera index of the selected entry, or None for "No camera".

        Returns
        -------
        int or None
            The index of the selected camera, or None if "No camera" is selected.
        """
        return self.camera_combo.currentData()

    def get_camera_device(self) -> None:
        """Get selected camera device and emit signal."""
        camera_index = self.get_selected_camera_index()
        if camera_index is None:
            self.camera_disabled.emit()
        else:
            self.camera_selected.emit(camera_index)
        self.accept()
