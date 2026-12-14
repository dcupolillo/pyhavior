import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtTest import QSignalSpy
from PyQt5.QtWidgets import QApplication, QFileDialog

from pyhavior.core import ProtocolRunner
from pyhavior.gui.frames import HardwareFrame
from pyhavior.gui.gui import Main


class ProtocolSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_select_and_run_file_created_after_startup(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            user_dir = folder / 'library'
            user_dir.mkdir()
            with patch('serial.tools.list_ports.comports', return_value=[]), \
                    patch.object(HardwareFrame, 'start_camera_scan'):
                window = Main()
            self.addCleanup(window.close)

            # Use a bundled filename to verify that the chosen path wins.
            path = folder / 'fear_conditioning.json'
            path.write_text(
                '{"protocol_name": "Picker test", "duration": 0.01, "sequence": []}',
                encoding='utf-8')

            setup = window.setup_frame
            with patch.object(ProtocolRunner, 'user_dir', return_value=user_dir), \
                    patch.object(QFileDialog, 'getOpenFileName',
                                 side_effect=[(str(path), 'JSON files (*.json)'), ('', '')]) as picker:
                setup.select_protocol()
                setup.select_protocol()
            self.assertEqual(picker.call_args_list, [
                call(setup, 'Select Protocol', str(user_dir), 'JSON files (*.json)'),
                call(setup, 'Select Protocol', str(folder), 'JSON files (*.json)'),
            ])
            self.assertEqual(setup.protocol_button.toolTip(), str(path))
            self.assertEqual(window.record_frame.protocol_path, path)

            record = window.record_frame
            record.handle_dest_folder(str(folder))
            record.handle_info({
                'Mouse ID': 'test', 'Treatment': 'test', 'Genotype': 'test',
                'Date of birth': '2026-01-01',
            })
            record.handle_no_arduino()
            record.handle_no_camera()
            active = QSignalSpy(record.session_active)
            record.record_button.click()
            self.assertEqual(record.protocol.protocol_name, 'Picker test')
            self.assertEqual(list(active), [[True]])
            self.assertTrue(active.wait(5000))
            self.assertEqual(list(active), [[True], [False]])
            self.assertTrue((folder / 'test' / 'test.json').is_file())
