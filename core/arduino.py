import csv
import threading
import time
from pathlib import Path
from typing import Optional

import serial
import serial.tools.list_ports

from pyhavior.core.clock import SessionClock


# Common USB VID/PID pairs for official Arduino boards and clones
ARDUINO_BOARDS = {
    (0x2341, 0x0043): "Arduino Uno (Rev3)",
    (0x2341, 0x0001): "Arduino Uno",
    (0x2A03, 0x0043): "Arduino Uno (Clone/Genuino)",
    (0x2341, 0x0042): "Arduino Mega 2560 (Rev3)",
    (0x2341, 0x0010): "Arduino Mega 2560",
    (0x2341, 0x8036): "Arduino Leonardo",
    (0x2341, 0x8037): "Arduino Micro",
    (0x2341, 0x0058): "Arduino Nano Every",
    (0x2341, 0x0070): "Arduino Uno R4 Minima",
    (0x2341, 0x1002): "Arduino Uno R4 WiFi",
    (0x0403, 0x6001): "Arduino Nano / Duemilanove (FTDI Chip)",
    (0x1A86, 0x7523): "Arduino Clone (CH340 USB-to-Serial Chip)",
    (0x10C4, 0xEA60): "ESP32 / Arduino Clone (CP210x Chip)",
}


class ArduinoBoard:
    """
    Serial connection to the Arduino, timestamped on a SessionClock.

    It exposes the subset of the `serial.Serial` API that protocols use
    (`write`, `is_open`, `close`, plus `in_waiting` and `readline`), so it
    can be passed to `protocol.run(board)` in place of a raw `Serial`.

    Every outgoing and incoming message is logged with `clock.now()` and
    saved to a CSV by `save_log()`. Messages sent before `clock.start()`
    are not logged.

    With `port=None` the board runs in dry-run mode: nothing is opened or
    sent, but `write` is still timestamped and logged, so a protocol can
    run (and be tested) without hardware.

    Usage:
        board = ArduinoBoard(port, clock)
        board.open()               # prepare phase: may raise serial errors
        clock.wait_for_start()
        protocol.run(board, clock)
        board.close()
        board.save_log(path)
    """

    @staticmethod
    def get_board_name(port) -> str:
        """
        Detect Arduino board name from VID/PID.
        
        Parameters
        ----------
        port : serial.tools.list_ports.ListPortInfo
            Port info from comports()
            
        Returns
        -------
        str
            Board name if identified, otherwise generic description
        """
        if port.vid is not None and port.pid is not None:
            board_name = ARDUINO_BOARDS.get((port.vid, port.pid))
            if board_name:
                return board_name
        return port.description

    def __init__(
            self,
            port: Optional[str],
            clock: SessionClock,
            baudrate: int = 9600,
            write_timeout: float = 10,
            timeout: Optional[float] = 0.1,
            ready_timeout: Optional[float] = None
    ) -> None:

        self.port = port
        self.clock = clock
        self.baudrate = baudrate
        self.write_timeout = write_timeout
        self.timeout = timeout  # read timeout (s); None blocks forever
        
        # Opening the port resets the board. If set, open() blocks until the
        # sketch prints READY (or raises after this many seconds).
        self.ready_timeout = ready_timeout
        self._ser: Optional[serial.Serial] = None
        self._dry_open = False
        self._log: list = []  # (session_time, direction, payload)
        self._log_lock = threading.Lock()
        self._board_name: Optional[str] = None

    @property
    def dry_run(self) -> bool:
        return self.port is None

    @property
    def board_name(self) -> Optional[str]:
        """
        Get the detected Arduino board name.
        
        Returns the board name if detected from VID/PID, None for dry-run,
        or the generic description if not recognized.
        
        Returns
        -------
        Optional[str]
            Board name, or None if in dry-run mode
        """
        if self.dry_run:
            return None
        
        if self._board_name is None:
            ports = {p.device: p for p in serial.tools.list_ports.comports()}
            if self.port in ports:
                self._board_name = self.get_board_name(ports[self.port])
            else:
                self._board_name = "Unknown"
        
        return self._board_name if self._board_name != "Unknown" else None

    @property
    def is_open(self) -> bool:
        """Check if the board is currently open."""
        if self.dry_run:
            return self._dry_open
        return self._ser is not None and self._ser.is_open

    @property
    def in_waiting(self) -> int:
        """Get the number of bytes waiting to be read from the board."""
        if self.dry_run or not self.is_open:
            return 0
        return self._ser.in_waiting

    def open(self) -> None:
        """
        Open the connection to the Arduino board.
        
        If the board is already open, this is a no-op.
        In dry-run mode, it only sets the internal flag.
        If ready_timeout is set, it waits for the board to print READY.
        Raises serial.SerialException on failure.
        """
        
        if self.is_open:
            return
        
        if self.dry_run:
            self._dry_open = True
            return
        
        self._ser = serial.Serial(
            self.port,
            baudrate=self.baudrate,
            timeout=self.timeout,
            write_timeout=self.write_timeout)
        
        if not self._ser.is_open:
            self._ser.open()
        if self.ready_timeout is not None:
            try:
                self._wait_ready(self.ready_timeout)
            except Exception:
                self.close()
                raise

    def _wait_ready(self, timeout: float) -> None:
        """
        Wait for the board to print READY within the given timeout.

        Parameters
        ----------
        timeout: float
            The maximum time to wait for the READY message, in seconds.

        Raises
        ------
        serial.SerialException
            If the board does not send READY within the timeout.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._ser.readline().strip() == b'READY':
                self._ser.reset_input_buffer()
                return
        raise serial.SerialException(
            f"Board on {self.port} did not send READY within {timeout} s")

    def write(self, data: bytes) -> int:
        """
        Write bytes to the board. Returns the number of bytes written.

        Parameters
        ----------
        data: bytes
            The data to write to the board.

        Returns
        -------
        int
            The number of bytes written.
        """
        if not self.is_open:
            raise serial.SerialException("Board is not open")
        n = len(data) if self.dry_run else self._ser.write(data)
        self._record('tx', data)        
        return n

    def readline(self) -> bytes:
        """Read a line from the board. Returns the line as bytes."""
        if not self.is_open:
            raise serial.SerialException("Board is not open")
        if self.dry_run:
            # Mimic a read timeout with nothing received
            self.clock.wait_for_stop(self.timeout or 0.1)
            return b''
        line = self._ser.readline()
        if line:
            self._record('rx', line)
        return line

    def close(self) -> None:
        """Close the connection to the board."""
        self._dry_open = False
        if self._ser is not None:
            try:
                if self._ser.is_open:
                    self._ser.close()
            finally:
                self._ser = None

    def _record(self, direction: str, payload: bytes) -> None:
        """
        Record a transmitted or received event in the log.

        Parameters
        -------
        direction: str
            'tx' for transmitted, 'rx' for received.
        payload: bytes
            The data that was transmitted or received.
        """
        
        if not self.clock.started:
            return
        with self._log_lock:
            self._log.append((self.clock.now(), direction, bytes(payload)))

    @property
    def n_events(self) -> int:
        """Return the number of events recorded in the log."""
        with self._log_lock:
            return len(self._log)

    def save_log(self, path: str) -> str:
        """Write the event log to CSV and return its path."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._log_lock:
            rows = list(self._log)
        with open(path, 'w', newline='') as f:
            w = csv.writer(f)
            w.writerow(['session_time_s', 'direction', 'payload_hex'])
            for t, direction, payload in rows:
                w.writerow([f"{t:.6f}", direction, payload.hex()])
        return str(path)
