import csv
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from pyhavior.core.arduino import ArduinoBoard
from pyhavior.core.clock import SessionClock
from pyhavior.core.serial_messages import SerialMessages
from tests.helpers import default_config


class FakeSerialException(Exception):
    pass


class FakeSerial:
    """A serial port wired to a minimal model of the sketch's replies."""

    def __init__(self, max_chunk=None, reject=(), silent=(), extra=None):
        self.is_open = True
        self.written = []
        self.max_chunk = max_chunk          # deliver bytes in small pieces
        self.reject = set(reject)           # commands answered with ERR
        self.silent = set(silent)           # commands never answered
        self.extra = extra or {}            # command -> bytes sent before its reply
        self.verbose = False
        self._rx = bytearray()
        self._lock = threading.Lock()

    @property
    def in_waiting(self):
        with self._lock:
            return len(self._rx)

    def feed(self, data):
        with self._lock:
            self._rx += data

    def read(self, size=1):
        with self._lock:
            n = min(size, self.max_chunk or size)
            chunk = bytes(self._rx[:n])
            del self._rx[:n]
        if not chunk:
            time.sleep(0.005)
        return chunk

    def write(self, data):
        self.written.append(data)
        self.feed(self.extra.get(data, b''))
        if data in self.silent:
            return len(data)
        if data in self.reject:
            self.feed(b'ERR\r\n')
        elif data == b'V 1\r':
            self.verbose = True
            self.feed(b'OK\r\n')
        elif data == b'V 0\r':
            self.verbose = False
        elif self.verbose:
            self.feed(b'OK\r\n')
        return len(data)

    def reset_input_buffer(self):
        with self._lock:
            self._rx.clear()

    def flush(self):
        pass

    def close(self):
        self.is_open = False


def fake_serial_module(port):
    return types.SimpleNamespace(
        Serial=lambda *a, **k: port,
        SerialException=FakeSerialException,
        tools=types.SimpleNamespace(
            list_ports=types.SimpleNamespace(comports=lambda: [])))


class ArduinoBoardTests(unittest.TestCase):

    def setUp(self):
        self.messages = SerialMessages(default_config())
        self.clock = SessionClock()

    def make_board(self, port, **kw):
        patcher = mock.patch(
            'pyhavior.core.arduino.serial', fake_serial_module(port))
        patcher.start()
        self.addCleanup(patcher.stop)
        board = ArduinoBoard('COM9', self.clock, **kw)
        self.addCleanup(board.close)
        return board

    def test_configure_sends_setup_in_order_and_close_resets(self):
        port = FakeSerial()
        port.feed(b'READY\r\n')
        board = self.make_board(port)
        board.open()
        board.configure(self.messages)

        sent = port.written
        self.assertEqual(sent[0], b'V 1\r')
        self.assertEqual(sent[1:-1], self.messages.setup())
        self.assertEqual(sent[-1], b'V 0\r')

        board.close()
        self.assertEqual(port.written[-1], b'R\r')

    def test_rejected_command_is_reported_and_board_is_reset(self):
        port = FakeSerial(reject={b'L 7 1\r'})
        port.feed(b'READY\r\n')
        board = self.make_board(port)
        board.open()
        with self.assertRaises(FakeSerialException) as ctx:
            board.configure(self.messages)
        self.assertIn('L 7 1', str(ctx.exception))
        board.close()
        self.assertEqual(port.written[-1], b'R\r')

    def test_missing_reply_times_out(self):
        port = FakeSerial(silent={b'D 5 2000\r'})
        port.feed(b'READY\r\n')
        board = self.make_board(port)
        board.open()
        with self.assertRaises(FakeSerialException) as ctx:
            board.configure(self.messages, timeout=0.3)
        self.assertIn('D 5 2000', str(ctx.exception))

    def test_sensor_events_during_setup_are_not_mistaken_for_replies(self):
        port = FakeSerial(extra={b'L 5 0\r': b'E 58 1\r\n'})
        port.feed(b'READY\r\n')
        board = self.make_board(port)
        board.open()
        board.configure(self.messages)

    def test_no_ready_raises_and_closes_the_port(self):
        port = FakeSerial()
        board = self.make_board(port, ready_timeout=0.2)
        with self.assertRaises(FakeSerialException) as ctx:
            board.open()
        self.assertIn('READY', str(ctx.exception))
        self.assertFalse(port.is_open)

    def test_ready_split_across_reads(self):
        port = FakeSerial(max_chunk=2)
        port.feed(b'READY\r\n')
        board = self.make_board(port)
        board.open()
        self.assertTrue(board.is_open)

    def test_lines_split_across_reads_are_logged_and_readable(self):
        port = FakeSerial(max_chunk=1)
        port.feed(b'READY\r\n')
        board = self.make_board(port)
        board.open()
        self.clock.start()

        port.feed(b'E 58 1\r\nE 58 0\r\n')
        self.assertEqual(board.readline(), b'E 58 1\r\n')
        self.assertEqual(board.readline(), b'E 58 0\r\n')
        self.assertEqual(board.readline(), b'')           # nothing else arrived

        with tempfile.TemporaryDirectory() as tmp:
            path = board.save_log(Path(tmp) / 'log.csv')
            with open(path, newline='') as f:
                rows = list(csv.reader(f))
        self.assertEqual(rows[0], [
            'session_time_s', 'direction', 'payload_hex', 'payload'])
        self.assertEqual([r[1] for r in rows[1:]], ['rx', 'rx'])
        self.assertEqual([r[3] for r in rows[1:]], ['E 58 1', 'E 58 0'])

    def test_dry_run_configures_and_resets(self):
        board = ArduinoBoard(None, self.clock)
        board.open()
        board.configure(self.messages)        # nothing is sent or logged yet
        self.assertEqual(board.n_events, 0)

        self.clock.start()
        board.close()                          # the reset is logged
        self.assertEqual(board.n_events, 1)


if __name__ == '__main__':
    unittest.main()
