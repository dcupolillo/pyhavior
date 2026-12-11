import sys
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path

from pyhavior.core.clock import SessionClock
from pyhavior.core.serial_messages import MAX_LONG, SerialMessages


class ProtocolError(ValueError):
    """The protocol file has problems that would break or alter a session."""


@dataclass(frozen=True)
class SequenceEvent:
    """One command of a protocol, sent at `time` seconds into the session."""

    time: float
    message: bytes
    description: str
    pin: int
    action: str                 # 'ON' (timed or open-ended) or 'OFF'
    duration: float | None = None   # seconds; the board ends a timed event


def _number(value, what: str) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value)):
        raise ProtocolError(f"{what} must be a number, got {value!r}")
    return float(value)


class ProtocolRunner:
    """
    Generic protocol runner that executes sequences loaded from external files.
    
    This is a standalone executor that loads and runs protocol sequences
    defined in JSON files, without needing to inherit complex behavioral test logic.

    Each event of a sequence addresses a `device` (a name from the hardware
    configuration) or a `pin`, and is either timed or open-ended:

        {"time": 60, "device": "tone", "duration": 10}      timed: the board
                                                            ends it itself
        {"time": 10, "device": "green_led", "action": "ON"}  stays on until
        {"time": 282, "device": "green_led", "action": "OFF"}  an OFF event

    Optional fields: `freq`, `range` ([lo, hi]) and `value` override the
    device's parameters; events on a `pin` also take a `mode` ('digital' by
    default, 'pwm', 'tone' or 'noise'). `time` and `duration` are in seconds.
    """

    def __init__(
            self,
            sequence_file: str = None
    ) -> None:
        """
        Initialize protocol runner with optional sequence file.
        
        Parameters
        ----------
        sequence_file: str, optional
            Path to JSON sequence file, or None to load later
        """

        self.sequence_file = sequence_file
        self.protocol_data = {}
        self.sequence = []
        self.warnings = []  # non-fatal problems found when loading
        self.duration = 300                     # Placeholder duration until loaded from sequence file
        self.protocol_name = "Unknown Protocol" # Placeholder until loaded from sequence file
        
        # Serial communication
        self.messages = SerialMessages()
        self.ser = None
        self.running = False
        self.stop_requested = False
        self.event_log = []  # one dict per fired event (scheduled/actual time)
        
        if sequence_file:
            self.load_sequence(sequence_file)

    def load_sequence(
            self,
            file_path: str
    ) -> None:
        """
        Load protocol sequence from JSON file.

        Parameters
        ----------
        file_path: str
            Path to JSON sequence file
            
        Raises
        ------
        FileNotFoundError: If sequence file doesn't exist
        json.JSONDecodeError: If file is not valid JSON
        KeyError: If required fields are missing
        """
        sequence_path = Path(file_path)
        
        if not sequence_path.exists():
            # Try relative to protocols directory
            if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
                # Running in PyInstaller bundle
                protocols_dir = Path(sys._MEIPASS) / "protocols"
            else:
                # Running in normal Python environment
                protocols_dir = Path(__file__).parent.parent / "protocols"
                
            sequence_path = protocols_dir / f"{file_path}.json"
            
            if not sequence_path.exists():
                raise FileNotFoundError(f"Sequence file not found: {file_path}")
        
        try:
            with open(sequence_path, 'r') as f:
                self.protocol_data = json.load(f)
            
            # Extract protocol information
            self.protocol_name = self.protocol_data.get('protocol_name', 'Unknown')

            if 'duration' not in self.protocol_data:
                raise KeyError(
                    f"No 'duration' field found in protocol data "
                    f"({sequence_path.name})")

            try:
                self.duration = float(self.protocol_data['duration'])
            except (TypeError, ValueError):
                raise ValueError(
                    f"'duration' must be a number, got "
                    f"{self.protocol_data['duration']!r}")

            if self.duration <= 0:
                raise ValueError(
                    f"'duration' must be positive, got {self.duration}")
            
            # Build sequence from JSON data
            self._build_sequence_from_data()

            for warning in self.warnings:
                print(f"Warning: {warning}")
            
            print(f"Loaded protocol: {self.protocol_name}")
            print(f"Duration: {self.duration}s")
            print(f"Sequence events: {len(self.sequence)}")
            
        except json.JSONDecodeError as e:
            raise json.JSONDecodeError(f"Invalid JSON in sequence file: {e}")
        
        except Exception as e:
            raise Exception(f"Error loading sequence file: {e}")

    _EVENT_KEYS = {
        'time', 'device', 'pin', 'action', 'duration', 'mode', 'freq',
        'range', 'value', 'description'}

    def _build_sequence_from_data(self) -> None:
        """
        Build the execution sequence from loaded JSON data.

        Every event is checked against the hardware configuration, so a
        mistake fails here instead of as a rejected command mid-session.
        Events are ordered by time (events at the same time keep their order).

        Raises
        ------
        ProtocolError
            Listing every problem found.
        """
        self.sequence = []
        self.warnings = []

        if 'sequence' not in self.protocol_data:
            raise KeyError("No 'sequence' field found in protocol data")
        raw_events = self.protocol_data['sequence']
        if not isinstance(raw_events, list):
            raise ProtocolError("'sequence' must be a list of events")

        events, errors = [], []
        for index, raw in enumerate(raw_events, start=1):
            try:
                events.append(self._parse_event(raw))
            except ValueError as e:
                errors.append(f"event {index}: {e}")

        events.sort(key=lambda e: e.time)
        check_errors, warnings = self._check_sequence(events)
        errors += check_errors

        if errors:
            raise ProtocolError(
                f"{len(errors)} problem(s) in the sequence:\n- "
                + "\n- ".join(errors))

        self.sequence = events
        self.warnings = warnings

    def _parse_event(self, raw: dict) -> SequenceEvent:
        """Turn one JSON event into a SequenceEvent. Raises ValueError."""

        if not isinstance(raw, dict):
            raise ProtocolError("must be an object")
        unknown = set(raw) - self._EVENT_KEYS
        if unknown:
            raise ProtocolError(f"unknown field(s): {', '.join(sorted(unknown))}")

        event_time = _number(raw.get('time'), "'time'")
        if event_time < 0:
            raise ProtocolError(f"'time' cannot be negative, got {event_time:g}")

        if ('device' in raw) == ('pin' in raw):
            raise ProtocolError("give either 'device' or 'pin'")

        action = raw.get('action')
        if action is not None:
            if not isinstance(action, str) or action.upper() not in ('ON', 'OFF'):
                raise ProtocolError(f"'action' must be ON or OFF, got {action!r}")
            action = action.upper()

        seconds = None
        duration_ms = None
        if raw.get('duration') is not None:
            seconds = _number(raw['duration'], "'duration'")
            if seconds <= 0:
                raise ProtocolError(f"'duration' must be positive, got {seconds:g}")
            if action == 'OFF':
                raise ProtocolError("an OFF event cannot have a 'duration'")
            duration_ms = max(1, round(seconds * 1000))
            if duration_ms > MAX_LONG:
                raise ProtocolError(f"'duration' is too long, got {seconds:g}")
            action = 'ON'
        elif action is None:
            raise ProtocolError(
                "needs a 'duration' (timed) or an 'action' (ON or OFF)")

        mode = raw.get('mode')
        noise_range = raw.get('range')
        if noise_range is not None:
            if not isinstance(noise_range, (list, tuple)) or len(noise_range) != 2:
                raise ProtocolError(f"'range' must be [lo, hi], got {noise_range!r}")
            noise_range = tuple(noise_range)
        extras = {
            'freq': raw.get('freq'), 'noise_range': noise_range,
            'value': raw.get('value')}

        if action == 'OFF' and (
                mode is not None
                or any(v is not None for v in extras.values())):
            raise ProtocolError("an OFF event takes no mode or parameters")
        if 'device' in raw and mode is not None:
            raise ProtocolError(
                "'mode' is set by the device: use 'pin' to choose a mode")

        if 'device' in raw:
            device = raw['device']
            if not isinstance(device, str):
                raise ProtocolError(f"'device' must be a name, got {device!r}")
            label = device.lower()
            pin = self.messages.config.device(label).pin
            if action == 'OFF':
                message = self.messages.off(label)
            else:
                message = self.messages.on(label, duration_ms, **extras)
        else:
            pin = raw['pin']
            if isinstance(pin, bool) or not isinstance(pin, int):
                raise ProtocolError(f"'pin' must be a pin number, got {pin!r}")
            label = f"pin {pin}"
            if action == 'OFF':
                message = self.messages.off_pin(pin)
            else:
                message = self.messages.on_pin(
                    pin, mode or 'digital', duration_ms, **extras)

        default_text = (
            f"{label} ON for {seconds:g} s" if seconds else f"{label} {action}")
        return SequenceEvent(
            time=event_time,
            message=message,
            description=raw.get('description', default_text),
            pin=pin,
            action=action,
            duration=seconds)

    def _check_sequence(self, events: list) -> tuple:
        """
        Check the time-ordered events as a whole.

        Returns
        -------
        (errors, warnings): two lists of str
        """
        errors, warnings = [], []
        seen_on = set()      # pins turned on so far
        left_on = {}         # pin -> open-ended ON event not yet turned off
        pins = self.messages.config.pins

        for event in events:
            if event.time >= self.duration:
                warnings.append(
                    f"'{event.description}' is scheduled at {event.time:g} s, "
                    f"at or after the protocol duration ({self.duration:g} s), "
                    f"and will never fire")

            if event.action == 'OFF':
                if event.pin not in seen_on:
                    errors.append(
                        f"'{event.description}' at {event.time:g} s turns off "
                        f"pin {event.pin}, which is not turned on before")
                left_on.pop(event.pin, None)
                continue

            seen_on.add(event.pin)
            if event.duration is None:
                left_on[event.pin] = event
                hard_stop = getattr(pins.get(event.pin), 'default_timeout_ms', 0)
                if hard_stop:
                    warnings.append(
                        f"'{event.description}' has no duration, but pin "
                        f"{event.pin} has a hard-stop of {hard_stop} ms: the "
                        f"board will switch it off after that time")
            else:
                left_on.pop(event.pin, None)
                end = event.time + event.duration
                if end > self.duration:
                    warnings.append(
                        f"'{event.description}' ends at {end:g} s, after the "
                        f"protocol duration ({self.duration:g} s)")

        for event in left_on.values():
            warnings.append(
                f"'{event.description}' turns pin {event.pin} on at "
                f"{event.time:g} s and nothing turns it off")

        return errors, warnings

    def run(
            self,
            ser,
            clock: SessionClock = None
    ) -> None:
        """
        Execute the loaded protocol sequence.

        Event times are relative to the clock's t0. The run ends when the
        duration elapses, `request_stop()` is called or the clock is stopped.
        The caller owns `ser` and is responsible for closing it.

        Args:
            ser: ArduinoBoard (or any object with `write`)
            clock: shared SessionClock. If the clock has not started yet,
                this waits for it. If None, a private clock is started now.
        """
        # An empty sequence is valid (e.g. habituation): it still runs
        # until the duration elapses, with nothing to send.
        if not self.protocol_data:
            print("No protocol loaded. Cannot run protocol.")
            return
            
        self.ser = ser

        if clock is None:
            clock = SessionClock()
            clock.start()

        while not clock.started:
            if clock.stopped or self.stop_requested:
                return
            clock.wait_for_start(0.05)

        self.running = True
        self.event_log = []
        
        # Track which sequence events have been fired
        fired = [False] * len(self.sequence)
        
        print(f"Starting protocol: {self.protocol_name}")
        print(f"Total duration: {self.duration}s")

        while (clock.now() < self.duration and
               not self.stop_requested and
               not clock.stopped):

            now = clock.now()

            for i, event in enumerate(self.sequence):
                if not fired[i] and now >= event.time:
                    # Fire the action once
                    try:
                        if self.ser and event.message:
                            fired_at = clock.now()
                            self.ser.write(event.message)
                            self.event_log.append({
                                'scheduled': event.time,
                                'actual': fired_at,
                                'description': event.description,
                                'pin': event.pin,
                                'command': event.message.decode().strip()})
                            print(
                                f"{event.description} - "
                                f"[{time.strftime('%H:%M:%S', time.localtime())}]")
                                        
                    except Exception as e:
                        # Keep running even if serial write fails
                        print(f"ProtocolRunner serial error: {e}")
                    finally:
                        fired[i] = True

            # Interruptible sleep: wakes up immediately if the clock stops
            clock.wait_for_stop(0.005)

        print(f"Protocol completed: {self.protocol_name}")
        self.running = False
        
    def stop(self) -> None:
        """Stop the protocol execution (the caller closes the board)."""
        self.running = False
        self.request_stop()

    def request_stop(self) -> None:
        """Request protocol to stop at next opportunity"""
        self.stop_requested = True

    def get_protocol_info(self) -> dict:
        """
        Get information about the loaded protocol.
        
        Returns:
            Dictionary containing protocol metadata
        """
        return {
            'name': self.protocol_name,
            'duration': self.duration,
            'sequence_length': len(self.sequence),
            'description': self.protocol_data.get('description', ''),
            'parameters': self.protocol_data.get('parameters', {}),
            'file_path': self.sequence_file
        }

    @staticmethod
    def list_available_protocols(
        sequences_dir: str = None
    ) -> list:
        """
        List all available protocol sequence files.
        
        Args:
            sequences_dir: Directory to search for sequence files
            
        Returns:
            List of protocol names (without .json extension)
        """
        if sequences_dir is None:
            sequences_dir = Path(__file__).parent.parent.parent / "protocols"
        else:
            sequences_dir = Path(sequences_dir)
        
        if not sequences_dir.exists():
            return []
        
        protocols = []
        for json_file in sequences_dir.glob("*.json"):
            protocols.append(json_file.stem)  # Filename without extension
            
        return sorted(protocols)


# Auto-discover available protocols from JSON files
def _get_available_protocols():
    """Dynamically discover available protocol sequence files"""
    try:
        
        # Handle PyInstaller bundled app
        if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
            # Running in PyInstaller bundle
            protocols_dir = Path(sys._MEIPASS) / "protocols"
        else:
            # Running in normal Python environment
            protocols_dir = Path(__file__).parent.parent / "protocols"
        
        if not protocols_dir.exists():
            print(f"Protocols directory not found: {protocols_dir}")  # Debug
            return []
        
        # Find all .json files and return their names without extension
        protocols = []
        for json_file in protocols_dir.glob("*.json"):
            protocols.append(json_file.stem)  # filename without .json extension

        return sorted(protocols)
        
    except Exception as e:
        print(f"Error discovering protocols: {e}")  # Debug
        # Fallback to hardcoded list if discovery fails
        return [
            "fear_conditioning",
            "fear_recall", 
            "habituation"
        ]

AVAILABLE_PROTOCOLS = _get_available_protocols()