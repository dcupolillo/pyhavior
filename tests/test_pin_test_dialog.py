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
    from PyQt5.QtWidgets import QApplication
    from pyhavior.core.serial_messages import SerialMessages
    from pyhavior.gui.dialogs.pin_test import PinTestDialog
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

    def test_focus_loss_stops_the_output_and_close_releases_the_board(self):
        dialog, board, messages = self.make_dialog()
        QTest.keyPress(dialog.outputs, Qt.Key_Space)
        self.wait_for(lambda: not board.commands.empty())
        self.assertEqual(board.commands.get_nowait(), messages.on('tone', 250))
        QApplication.sendEvent(dialog.outputs, QEvent(QEvent.FocusOut))
        self.wait_for(lambda: not board.commands.empty())
        self.assertEqual(board.commands.get_nowait(), messages.off_pin(3))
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
