from queue import Empty, SimpleQueue
from threading import Event

from PyQt5.QtCore import QObject, pyqtSignal
from serial import SerialException

from pyhavior.core.arduino import ArduinoBoard
from pyhavior.core.serial_messages import Err, Ready, SensorEvent, SerialMessages, parse_line


class PinTest(QObject):
    """Run bench commands and report analog threshold events on one board."""

    sensor_changed = pyqtSignal(int, bool, float)

    def __init__(self, messages: SerialMessages) -> None:
        super().__init__()
        self.messages = messages
        self._commands = SimpleQueue()
        self._stop = Event()

    def send(self, command: bytes) -> None:
        if not self._stop.is_set():
            self._commands.put(command)

    def request_stop(self) -> None:
        self._stop.set()

    def run(self, board: ArduinoBoard) -> None:
        board.clock.start()
        while not self._stop.is_set():
            if board.read_error is not None:
                raise SerialException(f"Lost the Arduino connection: {board.read_error}")

            try:
                command = self._commands.get_nowait()
            except Empty:
                pass
            else:
                if self._stop.is_set():
                    break
                board.write(command)

            reply = parse_line(board.readline())
            if isinstance(reply, SensorEvent):
                self.sensor_changed.emit(reply.pin, reply.active, board.clock.now())
            elif isinstance(reply, Err):
                raise SerialException("The Arduino rejected a pin test command.")
            elif isinstance(reply, Ready):
                raise SerialException("The Arduino restarted. Reopen Test Pins to reconnect.")
