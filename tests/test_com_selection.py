import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtWidgets import QApplication
from pyhavior.core import AVAILABLE_PROTOCOLS
from pyhavior.gui.dialogs import EnterCOMDialog
from pyhavior.gui.frames import HardwareFrame
from pyhavior.gui.gui import Main


def port(device, vid, pid):
    return SimpleNamespace(device=device, vid=vid, pid=pid, description='USB Serial')


class COMSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self, ports):
        with patch('serial.tools.list_ports.comports', return_value=ports), \
                patch.object(HardwareFrame, 'start_camera_scan'):
            window = Main()
        self.addCleanup(window.close)
        return window

    def test_startup_selects_the_only_recognised_board(self):
        window = self.make_window([
            port('COM3', 0x1A86, 0x7523), port('COM9', 0x2341, 0x0042)])
        self.assertEqual(window.record_frame.com_port, 'COM9')
        self.assertTrue(window.record_frame.arduino_selected)
        self.assertEqual(window.hardware_frame.com_button.text(), 'Select board COM port\nCOM9')

    def test_startup_leaves_ambiguous_or_unrecognised_ports_unselected(self):
        for ports in ([], [port('COM3', 0x1A86, 0x7523)],
                      [port('COM7', 0x2341, 0x0042), port('COM9', 0x2341, 0x0043)]):
            with self.subTest(ports=ports):
                window = self.make_window(ports)
                self.assertIsNone(window.record_frame.com_port)
                self.assertFalse(window.record_frame.arduino_selected)
                self.assertEqual(window.hardware_frame.com_button.text(), 'Select board COM port')
                self.assertEqual(window.hardware_frame.com_button.toolTip(), 'Select board COM port')

    def test_cancel_keeps_recording_disabled_and_explicit_dry_run_enables_it(self):
        window = self.make_window([])
        record = window.record_frame
        record.handle_dest_folder('.')
        record.handle_info({'Mouse ID': 'test'})
        record.handle_protocol_selection(AVAILABLE_PROTOCOLS[0])
        self.assertFalse(record.record_button.isEnabled())

        def cancel(dialog):
            self.assertEqual(dialog.com.currentIndex(), -1)
            self.assertFalse(dialog.ok_button.isEnabled())
            dialog.cancel_button.click()

        with patch('serial.tools.list_ports.comports', return_value=[]), \
                patch.object(EnterCOMDialog, 'exec_', cancel):
            window.hardware_frame.set_com()
        self.assertFalse(record.arduino_selected)
        self.assertFalse(record.record_button.isEnabled())

        def choose_dry_run(dialog):
            dialog.com.setCurrentIndex(dialog.com.findData(None))
            self.assertTrue(dialog.ok_button.isEnabled())
            dialog.ok_button.click()

        with patch('serial.tools.list_ports.comports', return_value=[]), \
                patch.object(EnterCOMDialog, 'exec_', choose_dry_run):
            window.hardware_frame.set_com()
        self.assertTrue(record.arduino_selected)
        self.assertIsNone(record.com_port)
        self.assertTrue(record.record_button.isEnabled())
