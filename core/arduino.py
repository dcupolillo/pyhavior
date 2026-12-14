from __future__ import annotations
import csv
import queue
import threading
import time
from pathlib import Path
import serial
import serial.tools.list_ports

from pyhavior.core.boards import get_board_name
from pyhavior.core.clock import SessionClock
from pyhavior.core.serial_messages import Err, Ok, SerialMessages, parse_line

# How long the reader blocks on the port before checking whether to stop
_PORT_POLL_S = 0.05
# Lines kept for consumers; the oldest are dropped if nobody reads them
_INBOX_MAX = 1000
# A line without a terminator longer than this is garbage
_MAX_PARTIAL_LINE = 256


class _LineBuffer:
    """Reassembles lines from chunks of bytes that can split anywhere."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list:
        """Add bytes and return the complete lines (with terminator)."""
        self._buf += data
        lines = []
        while (i := self._buf.find(b'\n')) >= 0:
            lines.append(bytes(self._buf[:i + 1]))
            del self._buf[:i + 1]
        if len(self._buf) > _MAX_PARTIAL_LINE:
            self._buf.clear()
        return lines


class ArduinoBoard:
    """
    Serial connection to the Arduino, timestamped on a SessionClock.

    It exposes the subset of the `serial.Serial` API that protocols use
    (`write`, `is_open`, `close`, plus `in_waiting` and `readline`), so it
    can be passed to `protocol.run(board)` in place of a raw `Serial`.

    A background thread reads the port, so no incoming line is missed while
    a protocol is writing. `readline()` and `in_waiting` consume the lines it
    collected.

    Every outgoing and incoming message is logged with `clock.now()` and
    saved to a CSV by `save_log()`. Incoming lines are stamped when they
    arrive, which is a few ms after the event on the board (serial transfer
    at 9600 baud). Messages before `clock.start()` are not logged.

    With `port=None` the board runs in dry-run mode: nothing is opened or
    sent, but `write` is still timestamped and logged, so a protocol can
    run (and be tested) without hardware.

    Usage:
        board = ArduinoBoard(port, clock)
        board.open()               # prepare phase: may raise serial errors
        board.configure(messages)  # pins, polarity, hard-stops, sensors
        clock.wait_for_start()
        protocol.run(board, clock)
        board.close()              # stops all outputs on the board
        board.save_log(path)
    """

    def __init__(
            self,
            port: str | None,
            clock: SessionClock,
            baudrate: int = 9600,
            write_timeout: float = 10,
            timeout: float | None = 0.1,
            ready_timeout: float | None = 5.0
    ) -> None:

        self.port = port
        self.clock = clock
        self.baudrate = baudrate
        self.write_timeout = write_timeout
        self.timeout = timeout  # readline() timeout (s); None blocks forever
        
        # Opening the port resets most boards. open() blocks until the sketch
        # prints READY, or raises after this many seconds. None skips the wait.
        self.ready_timeout = ready_timeout
        self.read_error: Exception | None = None  # set if the reader dies
        self._ser: serial.Serial | None = None
        self._dry_open = False
        self._log: list = []  # (session_time, direction, payload)
        self._log_lock = threading.Lock()
        self._board_name: str | None = None
        self._inbox: queue.Queue = queue.Queue(_INBOX_MAX)
        self._reader: threading.Thread | None = None
        self._stop_reader = threading.Event()
        self._reset_cmd: bytes | None = None  # set once configure() starts

    @property
    def dry_run(self) -> bool:
        return self.port is None

    @property
    def board_name(self) -> str | None:
        """
        Get the detected Arduino board name.
        
        Returns the board name if detected from VID/PID, None for dry-run,
        or the generic description if not recognized.
        
        Returns
        -------
        str | None
            Board name, or None if in dry-run mode
        """
        if self.dry_run:
            return None
        
        if self._board_name is None:
            ports = {p.device: p for p in serial.tools.list_ports.comports()}
            if self.port in ports:
                self._board_name = get_board_name(ports[self.port])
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
        """Get the number of received lines waiting to be read."""
        return self._inbox.qsize()

    def open(self) -> None:
        """
        Open the connection to the Arduino board.
        
        If the board is already open, this is a no-op.
        In dry-run mode, it only sets the internal flag.
        If ready_timeout is set, it waits for the board to print READY.
        Then it starts the background reader.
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
            timeout=_PORT_POLL_S,
            write_timeout=self.write_timeout)
        
        if not self._ser.is_open:
            self._ser.open()
        if self.ready_timeout is not None:
            try:
                self._wait_ready(self.ready_timeout)
            except Exception:
                self.close()
                raise

        self._drain()
        self.read_error = None
        self._stop_reader.clear()
        self._reader = threading.Thread(
            target=self._read_loop, args=(self._ser,),
            name='ArduinoReader', daemon=True)
        self._reader.start()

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
        buf = _LineBuffer()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            chunk = self._ser.read(self._ser.in_waiting or 1)
            if any(line.strip() == b'READY' for line in buf.feed(chunk)):
                self._ser.reset_input_buffer()
                return
        raise serial.SerialException(
            f"Board on {self.port} did not send READY within {timeout} s. "
            f"Is the pyhavior sketch uploaded?")

    def _read_loop(self, ser: serial.Serial) -> None:
        """Reader thread: log, stamp and queue every complete line."""
        buf = _LineBuffer()
        try:
            while not self._stop_reader.is_set():
                chunk = ser.read(ser.in_waiting or 1)
                for line in buf.feed(chunk):
                    self._record('rx', line)
                    self._put(line)
        except Exception as e:
            if not self._stop_reader.is_set():
                self.read_error = e

    def _put(self, line: bytes) -> None:
        """Queue a line, dropping the oldest one if the queue is full."""
        while True:
            try:
                self._inbox.put_nowait(line)
                return
            except queue.Full:
                try:
                    self._inbox.get_nowait()
                except queue.Empty:
                    pass

    def _drain(self) -> None:
        """Drain the inbox queue, removing all pending lines."""
        while True:
            try:
                self._inbox.get_nowait()
            except queue.Empty:
                return

    def configure(
            self,
            messages: SerialMessages,
            timeout: float = 2.0
    ) -> None:
        """
        Set up the board for a session, and arrange for it to be reset on close.

        Sends `messages.setup()` (reset, pin polarity and hard-stops, sensor
        watches) one command at a time with the board in verbose mode, and
        checks that each one is accepted before sending the next.

        Parameters
        ----------
        messages: SerialMessages
            Provides the setup commands from the hardware configuration.
        timeout: float
            How long to wait for the reply to each command, in seconds.

        Raises
        ------
        serial.SerialException
            If the board rejects a command (the board type or pins in the
            configuration do not match the board) or does not reply.
        """
        commands = messages.commands
        self._reset_cmd = commands.reset()

        if self.dry_run:
            for line in messages.setup():
                self.write(line)
            return

        self._drain()
        self._send_checked(commands.verbose(True), timeout)
        for line in messages.setup():
            self._send_checked(line, timeout)
        self.write(commands.verbose(False))

    def _send_checked(
            self,
            data: bytes,
            timeout: float
    ) -> None:
        """
        Write a command and wait for its OK, in verbose mode.

        Parameters
        ----------
        data: bytes
            The command to send to the board.
        timeout: float
            How long to wait for the reply, in seconds.

        Raises
        ------
        serial.SerialException
            If the board rejects the command or does not reply within the timeout.
        """
        text = data.decode('ascii').strip()
        self.write(data)
        deadline = time.monotonic() + timeout
        while True:
            if self.read_error is not None:
                raise serial.SerialException(
                    f"Lost the connection to {self.port}: {self.read_error}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise serial.SerialException(
                    f"No reply to {text!r} within {timeout} s")
            try:
                reply = parse_line(self._inbox.get(timeout=min(remaining, 0.1)))
            except queue.Empty:
                continue
            if isinstance(reply, Ok):
                return
            if isinstance(reply, Err):
                raise serial.SerialException(
                    f"The board rejected {text!r}. Check that the board type "
                    f"and the pins in the hardware configuration match it.")
            # Sensor events and boot noise are not replies: keep waiting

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
        """
        Return the next received line (with its terminator), or b'' if none
        arrives within `timeout` seconds.
        """
        if not self.is_open:
            raise serial.SerialException("Board is not open")
        if self.dry_run:
            # Mimic a read timeout with nothing received
            self.clock.wait_for_stop(self.timeout or 0.1)
            return b''
        try:
            return self._inbox.get(timeout=self.timeout)
        except queue.Empty:
            return b''

    def close(self) -> None:
        """
        Close the connection to the board.

        If the board was configured, all its outputs are stopped first, so a
        stopped or aborted session never leaves a pump, shock or tone running.
        """
        if self._reset_cmd is not None and self.is_open:
            try:
                self.write(self._reset_cmd)
                if self._ser is not None:
                    self._ser.flush()
            except Exception:
                pass
        self._reset_cmd = None

        self._dry_open = False
        self._stop_reader.set()
        reader, self._reader = self._reader, None
        if reader is not None and reader is not threading.current_thread():
            reader.join(1.0)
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
            w.writerow(['session_time_s', 'direction', 'payload_hex', 'payload'])
            for t, direction, payload in rows:
                text = payload.decode('ascii', errors='replace').strip()
                w.writerow([f"{t:.6f}", direction, payload.hex(), text])
        return str(path)
