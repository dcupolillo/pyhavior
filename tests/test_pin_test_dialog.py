import os
from queue import Empty, Queue
from time import monotonic
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

try:
    from PyQt5.QtCore import QEvent, Qt
    from PyQt5.QtGui import QKeyEvent
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication, QSpinBox
    from pyhavior.core.serial_messages import SerialMessages
    from pyhavior.gui.dialogs.pin_test import HOLD_COLUMN, PinTestDialog
    from tests.helpers import default_config
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


class FakeBoard:
    def __init__(self, port, clock, **kwargs):
        self.port = port
        self.clock = clock
        self.read_error = None
        self.replies = Queue()
        self.commands = Queue()
        self.closed = False

    def open(self):
        pass

    def configure(self, messages):
        pass

    def write(self, command):
        self.commands.put(command)

    def readline(self):
        try:
            return self.replies.get(timeout=0.005)
        except Empty:
            return b''

    def close(self):
        self.closed = True


@unittest.skipUnless(HAVE_QT, 'PyQt5 is not installed')
class PinTestDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, condition):
        deadline = monotonic() + 2
        while not condition():
            if monotonic() >= deadline:
                self.fail('Timed out waiting for the pin test worker')
            QTest.qWait(5)

    def make_dialog(self):
        config = default_config()
        config.pins[3].default_timeout_ms = 250
        messages = SerialMessages(config)
        with patch('pyhavior.gui.dialogs.pin_test.ArduinoBoard', FakeBoard):
            dialog = PinTestDialog('COM9', messages)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        self.addCleanup(dialog.thread.wait)
        self.addCleanup(dialog.thread.stop)
        dialog.show()
        self.assertFalse(dialog.outputs.isEnabled())
        dialog.thread.start()
        self.wait_for(dialog.outputs.isEnabled)
        return dialog, dialog.thread.board, messages

    def click_output(self, dialog, row, modifier=Qt.NoModifier):
        table = dialog.outputs
        item = table.item(row, 0)
        table.scrollToItem(item)
        QTest.mouseClick(table.viewport(), Qt.LeftButton, modifier,
                         table.visualItemRect(item).center())

    def edit_hold(self, dialog, row):
        table = dialog.outputs
        item = table.item(row, HOLD_COLUMN)
        table.scrollToItem(item)
        position = table.visualItemRect(item).center()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=position)
        QTest.mouseDClick(table.viewport(), Qt.LeftButton, pos=position)
        editor = table.findChild(QSpinBox)
        self.assertIsNotNone(editor)
        return editor

    def test_release_stops_original_pin_and_auto_repeat_is_ignored(self):
        dialog, board, messages = self.make_dialog()
        self.assertEqual(dialog.outputs.currentRow(), 0)
        QTest.keyPress(dialog.outputs, Qt.Key_Space)
        for kind in (QEvent.KeyRelease, QEvent.KeyPress):
            QApplication.sendEvent(dialog.outputs, QKeyEvent(
                kind, Qt.Key_Space, Qt.NoModifier, ' ', True))
        QTest.keyClick(dialog.outputs, Qt.Key_Down)
        QTest.keyClick(dialog.outputs, Qt.Key_Down)
        self.assertEqual(dialog.outputs.item(dialog.outputs.currentRow(), 0).text(), '5')
        QTest.keyRelease(dialog.outputs, Qt.Key_Space)

        self.wait_for(lambda: board.commands.qsize() >= 2)
        self.assertEqual(board.commands.get_nowait(), messages.on('tone', 250))
        self.assertEqual(board.commands.get_nowait(), messages.off_pin(3))
        self.assertTrue(board.commands.empty())

    def test_ctrl_click_starts_both_leds_and_release_stops_original_selection(self):
        dialog, board, messages = self.make_dialog()
        self.click_output(dialog, 5)
        self.click_output(dialog, 6, Qt.ControlModifier)
        QTest.keyPress(dialog.outputs, Qt.Key_Space)
        self.click_output(dialog, 6, Qt.ControlModifier)
        QTest.keyRelease(dialog.outputs, Qt.Key_Space)

        self.wait_for(lambda: board.commands.qsize() >= 2)
        self.assertEqual(board.commands.get_nowait(),
                         messages.on('red_led', 1000) + messages.on('green_led', 1000))
        self.assertEqual(board.commands.get_nowait(),
                         messages.off_pin(10) + messages.off_pin(11))
        self.assertTrue(board.commands.empty())

    def test_editing_max_hold_applies_to_the_next_group_test(self):
        dialog, board, messages = self.make_dialog()
        editor = self.edit_hold(dialog, 5)
        self.assertEqual(editor.value(), 1000)
        QTest.keyClick(editor, Qt.Key_Space)
        QTest.keyClick(editor, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClicks(editor, '1800')
        QTest.keyClick(editor, Qt.Key_Return)

        self.click_output(dialog, 6, Qt.ControlModifier)
        QTest.keyClick(dialog.outputs, Qt.Key_Space)
        self.wait_for(lambda: board.commands.qsize() >= 2)
        self.assertEqual(board.commands.get_nowait(),
                         messages.on('red_led', 1800) + messages.on('green_led', 1000))
        self.assertEqual(board.commands.get_nowait(),
                         messages.off_pin(10) + messages.off_pin(11))
        self.assertTrue(board.commands.empty())

    def test_max_hold_editor_respects_the_configured_pin_limit(self):
        dialog, _, _ = self.make_dialog()
        editor = self.edit_hold(dialog, 0)
        self.assertEqual(editor.minimum(), 1)
        self.assertEqual(editor.maximum(), 250)
        self.assertEqual(editor.value(), 250)
        QTest.keyClick(editor, Qt.Key_Escape)

    def test_multiple_presets_for_one_pin_cannot_be_started_together(self):
        dialog, board, messages = self.make_dialog()
        self.click_output(dialog, 1, Qt.ControlModifier)
        QTest.keyClick(dialog.outputs, Qt.Key_Space)
        self.assertIn('one preset per pin', dialog.status.text())

        self.click_output(dialog, 1, Qt.ControlModifier)
        QTest.keyClick(dialog.outputs, Qt.Key_Space)
        self.wait_for(lambda: board.commands.qsize() >= 2)
        self.assertEqual(board.commands.get_nowait(), messages.on('tone', 250))
        self.assertEqual(board.commands.get_nowait(), messages.off_pin(3))
        self.assertTrue(board.commands.empty())
        self.assertEqual(dialog.status.text(), 'Connected to COM9')

    def test_deselected_current_row_is_not_started(self):
        dialog, board, messages = self.make_dialog()
        self.click_output(dialog, 0, Qt.ControlModifier)
        self.assertEqual(dialog.outputs.currentRow(), 0)
        QTest.keyClick(dialog.outputs, Qt.Key_Space)

        self.click_output(dialog, 5)
        QTest.keyClick(dialog.outputs, Qt.Key_Space)
        self.wait_for(lambda: board.commands.qsize() >= 2)
        self.assertEqual(board.commands.get_nowait(), messages.on('red_led', 1000))
        self.assertEqual(board.commands.get_nowait(), messages.off_pin(10))
        self.assertTrue(board.commands.empty())

    def test_focus_loss_stops_both_outputs_and_close_releases_the_board(self):
        dialog, board, messages = self.make_dialog()
        self.click_output(dialog, 5)
        self.click_output(dialog, 6, Qt.ControlModifier)
        QTest.keyPress(dialog.outputs, Qt.Key_Space)
        self.wait_for(lambda: not board.commands.empty())
        self.assertEqual(board.commands.get_nowait(),
                         messages.on('red_led', 1000) + messages.on('green_led', 1000))
        QApplication.sendEvent(dialog.outputs, QEvent(QEvent.FocusOut))
        self.wait_for(lambda: not board.commands.empty())
        self.assertEqual(board.commands.get_nowait(),
                         messages.off_pin(10) + messages.off_pin(11))
        dialog.close()
        self.wait_for(lambda: not dialog.isVisible())
        self.assertTrue(board.closed)

    def test_reports_analog_transitions_and_disables_output_on_disconnect(self):
        dialog, board, _ = self.make_dialog()
        state = dialog.sensors.item(0, 3)
        self.assertEqual(state.text(), 'Waiting for event')
        board.replies.put(b'E 58 1')
        self.wait_for(lambda: state.text() == 'Active')
        self.assertTrue(dialog.sensors.item(0, 4).text().endswith(' s'))
        board.replies.put(b'E 58 0')
        self.wait_for(lambda: state.text() == 'Inactive')

        board.read_error = OSError('Disconnected')
        self.wait_for(lambda: not dialog.outputs.isEnabled())
        self.wait_for(lambda: board.closed)
        self.assertIn('Disconnected', dialog.status.text())
