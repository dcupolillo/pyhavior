import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

try:
    from PyQt5.QtWidgets import QApplication
    from pyhavior.core.hardware import HardwareConfig
    from pyhavior.gui.dialogs.hardware_config import HardwareConfigDialog
    from tests.helpers import default_config
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, 'PyQt5 is not installed')
class HardwareConfigDialogTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, config=None):
        dialog = HardwareConfigDialog(config or default_config())
        self.addCleanup(dialog.deleteLater)
        return dialog

    def device_row(self, dialog, name):
        return next(r for r in dialog._device_rows if r.name.text() == name)

    def test_shows_the_config_it_was_given(self):
        config = default_config()
        dialog = self.make(config)
        self.assertEqual(dialog.config(), config)
        self.assertEqual(dialog.problems(), [])
        self.assertTrue(dialog.save_button.isEnabled())
        self.assertEqual(len(dialog._pin_rows), 68)         # Mega: 2-53, 54-69
        self.assertEqual(dialog.pin_table.rowCount(), 68)

    def test_changing_board_rebuilds_pins_and_reports_dropped_ones(self):
        dialog = self.make()
        dialog.board_combo.setCurrentIndex(dialog.board_combo.findData('uno'))

        self.assertEqual(len(dialog._pin_rows), 18)         # Uno: 2-19
        self.assertEqual(sorted(dialog.config().pins), [3, 5, 7, 8, 10, 11])
        self.assertIn('58, 59, 60', dialog.note_label.text())
        self.assertEqual(dialog.config().board, 'uno')
        self.assertEqual(dialog.problems(), [])

        # Uno analog pins can be sensors; digital-only ones cannot
        self.assertEqual(dialog._pin_rows[14].kind.count(), 2)
        self.assertEqual(dialog._pin_rows[7].kind.count(), 1)

    def test_edits_are_validated_and_gate_saving(self):
        dialog = self.make()

        # A PWM device on a pin without PWM
        row = self.device_row(dialog, 'pump')
        row.mode.setCurrentIndex(row.mode.findData('pwm'))
        row.pin.setCurrentIndex(row.pin.findData(22))
        self.assertTrue(any('PWM' in p for p in dialog.problems()))
        self.assertFalse(dialog.save_button.isEnabled())
        self.assertIn('PWM', dialog.problems_label.text())

        row.pin.setCurrentIndex(row.pin.findData(44))
        self.assertEqual(dialog.problems(), [])
        self.assertTrue(dialog.save_button.isEnabled())
        self.assertEqual(dialog.config().devices['pump'].mode, 'pwm')

    def test_pin_settings_are_read_back(self):
        dialog = self.make()
        pin22 = dialog._pin_rows[22]
        pin22.use.setChecked(True)
        pin22.label.setText('lever')
        pin22.active_low.setChecked(True)
        pin22.timeout.setValue(1500)

        cfg = dialog.config().pins[22]
        self.assertEqual(
            (cfg.label, cfg.active_low, cfg.default_timeout_ms),
            ('lever', True, 1500))

        pin22.use.setChecked(False)
        self.assertNotIn(22, dialog.config().pins)

        # A sensor on an analog pin keeps its threshold
        nose = dialog._pin_rows[60]
        nose.threshold.setValue(450)
        nose.below.setChecked(False)
        watch = dialog.config().pins[60].watch
        self.assertEqual((watch.threshold, watch.active_below), (450, False))

    def test_device_names_are_checked(self):
        dialog = self.make()
        dialog._add_device()
        self.assertTrue(any('no name' in p for p in dialog.problems()))

        dialog._device_rows[-1].name.setText('tone')
        self.assertTrue(any('twice' in p for p in dialog.problems()))

        dialog._device_rows[-1].name.setText('Spare One')
        self.assertTrue(any('lowercase' in p for p in dialog.problems()))

        dialog._device_rows[-1].name.setText('spare')
        self.assertEqual(dialog.problems(), [])

        dialog._remove_device(dialog._device_rows[-1])
        self.assertNotIn('spare', dialog.config().devices)

    def test_invalid_config_stays_visible_instead_of_being_lost(self):
        config = default_config()
        config.devices['pump'].pin = 99                      # not a Mega pin
        dialog = self.make(config)
        self.assertEqual(dialog.config().devices['pump'].pin, 99)
        self.assertTrue(dialog.problems())

    def test_save_writes_the_session_file(self):
        dialog = self.make()
        with tempfile.TemporaryDirectory() as tmp:
            dialog._path = Path(tmp) / 'hardware.json'
            self.device_row(dialog, 'tone').freq.setValue(4200)
            dialog.save_button.click()

            saved = HardwareConfig.load(dialog._path)
        self.assertEqual(saved.devices['tone'].freq, 4200)
        self.assertEqual(saved, dialog.config())


if __name__ == '__main__':
    unittest.main()
