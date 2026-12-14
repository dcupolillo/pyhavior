""" Created on Mon Nov 27 15:39:53 2023
    @author: dcupolillo """

from pathlib import Path

from PyQt5 import QtCore
from PyQt5.QtWidgets import QGridLayout, QGroupBox, QMessageBox, QPushButton

from pyhavior.gui.dialogs import (
    EnterCOMDialog, HardwareConfigDialog, PinTestDialog,
    SelectCameraDialog)
from pyhavior.gui.buttons import TestVideoButton
from pyhavior.core.hardware import HardwareConfig, HardwareConfigError
from pyhavior.core.serial_messages import SerialMessages
from pyhavior.core.threads import CameraScanThread
from .button_grid import arrange_buttons
from .record import RecordFrame


_COM_BUTTON_TITLE = 'Select board COM port'
_HARDWARE_BUTTON_TITLE = 'Hardware configuration'


class HardwareFrame(QGroupBox):
    """Device selection, pin configuration, and bench tools."""

    def __init__(self, record_frame: RecordFrame | None = None) -> None:
        super().__init__('Hardware')

        self.layout = QGridLayout(self)
        self.layout.setContentsMargins(14, 14, 14, 14)

        self.init_attributes()
        self.init_entries()
        self.update_hardware_button()

        self.record_frame = record_frame

        # Scan once at startup so 'Select Camera' opens instantly
        self.start_camera_scan()

    @property
    def record_frame(self) -> RecordFrame | None:
        return self._record_frame

    @record_frame.setter
    def record_frame(self, frame: RecordFrame | None) -> None:
        """Connect the session updates and device ownership check."""

        self._record_frame = frame
        if frame is not None:
            frame.session_active.connect(self.set_session_active)
            frame.selection_changed.connect(self.update_selection_buttons)
            frame.hardware_busy = self.busy_reason
            self.update_selection_buttons()

    def _session_buttons(self) -> list:
        """Buttons that must not be used while a session owns the devices."""

        return [
            self.com_button,
            self.hardware_button,
            self.camera_button,
            self.check_video_button,
            self.test_pins_button,
        ]

    def set_session_active(self, active: bool) -> None:
        for button in self._session_buttons():
            button.setEnabled(not active)

    @staticmethod
    def _is_running(thread) -> bool:
        return bool(thread) and thread.isRunning()

    def preview_active(self) -> bool:
        return self._is_running(self.check_video_button.video_thread)

    def busy_reason(self):
        """Why a recording cannot start right now, or None if it can."""

        if self.record_frame.camera_device is not None:
            if self.camera_scan_running():
                return "Scanning for cameras. Try again in a few seconds."
            if self.preview_active():
                return "The camera preview is open. Close it before recording."

        if self._pin_test_dialog is not None:
            return "Test devices is open. Close it before recording."

        return None

    def init_attributes(self) -> None:
        self.cameras = None  # (index, label) pairs; None until first scan ends
        self._scan_thread = None
        self._pin_test_dialog = None

    def camera_scan_running(self) -> bool:
        return self._is_running(self._scan_thread)

    def start_camera_scan(self) -> None:
        """Look for cameras in the background; no-op if already scanning."""
        if self.camera_scan_running():
            return
        self.cameras = None
        self._scan_thread = CameraScanThread(self)
        self._scan_thread.scan_finished.connect(self._set_cameras)
        self._scan_thread.start()

    def _set_cameras(self, cameras: list) -> None:
        self.cameras = cameras
        self.update_selection_buttons()

    def shutdown(self) -> None:
        """Stop the pin test and wait for the camera scan to finish."""
        if self._pin_test_dialog is not None:
            self._pin_test_dialog.reject()
            self._pin_test_dialog.thread.wait()
        if self.camera_scan_running():
            self._scan_thread.wait()

    def init_entries(self) -> None:
        self.com_button = QPushButton(_COM_BUTTON_TITLE)
        self.com_button.clicked.connect(self.set_com)

        self.camera_button = QPushButton('Select Camera')
        self.camera_button.clicked.connect(self.select_camera)

        self.hardware_button = QPushButton(_HARDWARE_BUTTON_TITLE)
        self.hardware_button.clicked.connect(self.set_hardware)

        self.check_video_button = TestVideoButton(
            get_camera_device=lambda: self.record_frame.camera_device)

        self.test_pins_button = QPushButton('Test devices')
        self.test_pins_button.clicked.connect(self.test_pins)

        arrange_buttons(
            self.layout,
            (self.com_button, self.camera_button, self.hardware_button),
            (None, self.check_video_button, self.test_pins_button),
        )

    @staticmethod
    def _show_selection(
            button: QPushButton,
            title: str,
            value: str | None,
            details: str | None = None
    ) -> None:
        """
        Update the text and tooltip of a selection button.

        Parameters
        ----------
        button : QPushButton
            The QPushButton to update.
        title : str
            The title to display above the value.
        value : str | None
            The value to display below the title, if available.
        details : str | None, optional
            Optional detailed information for the tooltip, by default None
        """
        label = title
        if value is not None:
            visible = button.fontMetrics().elidedText(
                value, QtCore.Qt.ElideMiddle, button.minimumWidth() - 24)
            label += '\n' + visible.replace('&', '&&')
        button.setText(label)
        button.setToolTip(details or value or title)

    def update_selection_buttons(self) -> None:
        """Update the selection buttons for COM port and camera."""
        if self.record_frame is None:
            return

        frame = self.record_frame
        port_label = None
        if frame.arduino_selected:
            port_label = frame.com_port or EnterCOMDialog.NO_ARDUINO_LABEL
        self._show_selection(self.com_button, _COM_BUTTON_TITLE, port_label)

        camera = frame.camera_device
        camera_name = 'No camera' if camera is None else f'Camera {camera}'
        camera_details = dict(self.cameras or []).get(camera, camera_name)
        self._show_selection(self.camera_button, 'Camera', camera_name, camera_details)

    def update_hardware_button(self) -> None:
        """Update the hardware button to reflect the current pin configuration."""
        path = HardwareConfig.default_path()
        if path.exists():
            try:
                config = HardwareConfig.load(path)
            except (HardwareConfigError, OSError):
                self._show_selection(
                    self.hardware_button, _HARDWARE_BUTTON_TITLE, 'Unreadable', str(path))
                return
            if config.source_path:
                path = Path(config.source_path)
        else:
            path = HardwareConfig.default_config_path()
        self._show_selection(self.hardware_button, _HARDWARE_BUTTON_TITLE, path.name, str(path))

    def set_com(self) -> None:
        """Open the dialog to select the COM port for the Arduino."""
        com_dialog = EnterCOMDialog(allow_none=True)
        if self.record_frame.arduino_selected:
            current = com_dialog.com.findData(self.record_frame.com_port)
            com_dialog.com.setCurrentIndex(current)
        com_dialog.com_port.connect(
            self.record_frame.handle_com_port)
        com_dialog.arduino_disabled.connect(
            self.record_frame.handle_no_arduino)
        com_dialog.exec_()

    def set_hardware(self) -> None:
        """Edit the pin configuration; sessions pick it up from the next run."""
        dialog = HardwareConfigDialog(parent=self)
        try:
            if dialog.exec_():
                self.update_hardware_button()
        finally:
            dialog.deleteLater()

    def test_pins(self) -> None:
        """Test the pins on the connected Arduino."""
        if self._pin_test_dialog is not None or not self.test_pins_button.isEnabled():
            return
        port = self.record_frame.com_port
        if port is None:
            QMessageBox.information(
                self, 'Test devices', f'Select an Arduino using "{_COM_BUTTON_TITLE}" first.')
            return
        try:
            dialog = PinTestDialog(port, SerialMessages(), parent=self)
        except (HardwareConfigError, OSError) as exc:
            QMessageBox.warning(self, 'Test devices', str(exc))
            return

        self._pin_test_dialog = dialog
        try:
            dialog.thread.start()
            dialog.exec_()
        finally:
            if dialog.thread.isRunning():
                dialog.thread.stop()
                dialog.thread.wait()
            self._pin_test_dialog = None
            dialog.deleteLater()

    def select_camera(self) -> None:
        """Open the dialog to select the camera device."""
        if self.preview_active():
            QMessageBox.information(
                self,
                'Camera in use',
                'Close the video preview before changing the camera.')
            return

        camera_dialog = SelectCameraDialog(self.cameras, self.record_frame.camera_device)
        camera_dialog.camera_selected.connect(
            self.record_frame.handle_camera_selection)
        camera_dialog.camera_disabled.connect(
            self.record_frame.handle_no_camera)
        camera_dialog.rescan_requested.connect(
            lambda: self._rescan_into(camera_dialog))
        if self.camera_scan_running():
            self._scan_thread.scan_finished.connect(camera_dialog.set_cameras)
        camera_dialog.exec_()

    def _rescan_into(self, dialog: SelectCameraDialog) -> None:
        """Rescan for cameras and update the given dialog with the results."""
        self.start_camera_scan()
        self._scan_thread.scan_finished.connect(dialog.set_cameras)
