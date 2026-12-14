import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

try:
    from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox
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
        self.assertEqual(dialog.pin_table.rowCount(), 52)  # Mega outputs: 2-53
        self.assertEqual(dialog.sensor_table.rowCount(), 16)
        self.assertEqual(dialog.tabs.tabText(
            dialog.tabs.indexOf(dialog.sensor_table.parentWidget())), 'Sensors')
        self.assertEqual(dialog._sensor_rows[54].pin_label.text().strip(), 'A0 (54)')

    def test_changing_board_rebuilds_pins_and_reports_dropped_ones(self):
        dialog = self.make()
        dialog.board_combo.setCurrentIndex(dialog.board_combo.findData('uno'))

        self.assertEqual(len(dialog._pin_rows), 18)         # Uno: 2-19
        self.assertEqual(sorted(dialog.config().pins), [3, 5, 7, 8, 10, 11])
        self.assertIn('58, 59, 60', dialog.note_label.text())
        self.assertEqual(dialog.config().board, 'uno')
        self.assertEqual(dialog.problems(), [])

        self.assertEqual(sorted(dialog._sensor_rows), list(range(14, 20)))
        self.assertEqual(dialog.sensor_table.rowCount(), 6)

    def test_edits_are_validated_and_gate_saving(self):
        dialog = self.make()

        # A PWM device on a pin without PWM
        row = self.device_row(dialog, 'pump')
        dialog._pin_rows[22].use.setChecked(True)
        row.mode.setCurrentIndex(row.mode.findData('pwm'))
        row.pin.setCurrentIndex(row.pin.findData(22))
        self.assertTrue(any('PWM' in p for p in dialog.problems()))
        self.assertFalse(dialog.save_button.isEnabled())
        self.assertIn('PWM', dialog.problems_label.text())

        dialog._pin_rows[44].use.setChecked(True)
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

    def test_sensor_settings_are_read_back(self):
        dialog = self.make()
        nose = dialog._sensor_rows[60]
        nose.threshold.setValue(450)
        nose.direction.setCurrentIndex(nose.direction.findData(False))
        nose.label.setText('nose poke')
        sensor = dialog.config().pins[60]
        watch = sensor.watch
        self.assertEqual(sensor.label, 'nose poke')
        self.assertEqual((watch.threshold, watch.active_below), (450, False))

        nose.use.click()
        self.assertNotIn(60, dialog.config().pins)
        self.assertFalse(nose.threshold.isEnabled())
        nose.use.click()
        self.assertEqual(dialog.config().pins[60], sensor)

    def test_uno_pin_can_switch_between_output_and_watch(self):
        dialog = self.make(HardwareConfig(board='uno'))
        output = dialog._pin_rows[14]
        sensor = dialog._sensor_rows[14]
        output.use.click()
        self.assertFalse(sensor.use.isEnabled())
        self.assertIsNone(dialog.config().pins[14].watch)

        output.use.click()
        self.assertTrue(sensor.use.isEnabled())
        sensor.use.click()
        self.assertFalse(output.use.isEnabled())
        self.assertIsNotNone(dialog.config().pins[14].watch)
        self.assertFalse(dialog.add_device_button.isEnabled())
        self.assertEqual(dialog.problems(), [])

        sensor.use.click()
        self.assertTrue(output.use.isEnabled())

    def test_device_visibility_follows_pin_use(self):
        config = default_config()
        del config.pins[3]
        dialog = self.make(config)
        tone = self.device_row(dialog, 'tone')
        speaker_rows = [
            dialog._device_rows.index(self.device_row(dialog, name))
            for name in ('tone', 'white_noise')]
        pump_row = dialog._device_rows.index(self.device_row(dialog, 'pump'))
        speaker = dialog._pin_rows[3]

        for index in speaker_rows:
            self.assertTrue(dialog.device_table.isRowHidden(index))
        self.assertFalse(dialog.device_table.isRowHidden(pump_row))

        speaker.use.setChecked(True)
        for index in speaker_rows:
            self.assertFalse(dialog.device_table.isRowHidden(index))
        tone.freq.setValue(4200)

        speaker.use.setChecked(False)
        for index in speaker_rows:
            self.assertTrue(dialog.device_table.isRowHidden(index))
        self.assertNotIn('tone', dialog.config().devices)
        self.assertNotIn('white_noise', dialog.config().devices)

        speaker.use.setChecked(True)
        for index in speaker_rows:
            self.assertFalse(dialog.device_table.isRowHidden(index))
        self.assertEqual(tone.freq.value(), 4200)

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

    def test_add_device_starts_on_a_checked_output_pin(self):
        dialog = self.make(HardwareConfig(board='mega2560'))
        self.assertFalse(dialog.add_device_button.isEnabled())

        dialog._pin_rows[7].use.setChecked(True)
        self.assertTrue(dialog.add_device_button.isEnabled())
        dialog.add_device_button.click()

        self.assertEqual(dialog._device_rows[0].pin.currentData(), 7)
        self.assertFalse(dialog.device_table.isRowHidden(0))

    def test_device_missing_from_board_is_omitted(self):
        config = default_config()
        config.devices['pump'].pin = 99                      # not a Mega pin
        dialog = self.make(config)
        pump_row = dialog._device_rows.index(self.device_row(dialog, 'pump'))
        self.assertTrue(dialog.device_table.isRowHidden(pump_row))
        self.assertNotIn('pump', dialog.config().devices)
        self.assertEqual(dialog.problems(), [])

    def test_open_export_and_apply_use_distinct_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            session_path = Path(tmp) / 'hardware.json'
            source_path = Path(tmp) / 'preset.json'
            export_path = Path(tmp) / 'copy.json'
            preset = default_config()
            preset.devices['tone'].freq = 4200
            preset.save(source_path)

            with patch.object(HardwareConfig, 'default_path',
                              return_value=session_path):
                dialog = HardwareConfigDialog()
                self.addCleanup(dialog.deleteLater)
                self.assertEqual(dialog.source_label.text(),
                                 str(HardwareConfig.default_config_path()))
                self.assertEqual(dialog.path_label.text(), str(session_path))

                with patch.object(QFileDialog, 'getOpenFileName',
                                  return_value=(str(source_path), '')):
                    dialog.load_button.click()
                self.assertEqual(dialog.source_label.text(), str(source_path))
                self.assertEqual(dialog.path_label.text(), str(session_path))
                self.assertFalse(session_path.exists())

                self.device_row(dialog, 'tone').freq.setValue(4500)
                dialog._pin_rows[7].use.setChecked(False)
                dialog._sensor_rows[60].threshold.setValue(450)
                with patch.object(QFileDialog, 'getSaveFileName',
                                  return_value=(str(export_path), '')):
                    dialog.save_as_button.click()
                exported = HardwareConfig.load(export_path)
                self.assertEqual(exported, dialog.config())
                self.assertIsNone(exported.source_path)
                self.assertNotIn(7, exported.pins)
                self.assertNotIn('shock', exported.devices)
                self.assertEqual(exported.pins[60].watch.threshold, 450)
                self.assertFalse(session_path.exists())

                dialog.save_button.click()
                applied = HardwareConfig.load(session_path)
                self.assertEqual(applied, exported)
                self.assertEqual(applied.source_path, str(source_path))
                self.assertEqual(HardwareConfig.load(source_path), preset)
                reopened = HardwareConfigDialog()
                self.addCleanup(reopened.deleteLater)
                self.assertEqual(reopened.source_label.text(),
                                 str(source_path))
                self.assertEqual(reopened.config(), dialog.config())

    def test_export_cannot_overwrite_session_settings(self):
        dialog = self.make()
        with tempfile.TemporaryDirectory() as tmp:
            dialog._path = Path(tmp) / 'hardware.json'
            config = default_config()
            config.save(dialog._path)
            self.device_row(dialog, 'tone').freq.setValue(4200)
            with patch.object(QFileDialog, 'getSaveFileName',
                              return_value=(str(dialog._path), '')), \
                    patch.object(QMessageBox, 'warning') as warning:
                dialog.save_as_button.click()
            warning.assert_called_once()
            self.assertEqual(HardwareConfig.load(dialog._path), config)


if __name__ == '__main__':
    unittest.main()
