from __future__ import annotations
import numbers
from dataclasses import dataclass

from pyhavior.core.boards import BoardProfile, get_profile
from pyhavior.core.hardware import (
    HardwareConfig, HardwareConfigError, PinConfig)

# Limits of the Arduino sketch parser
MAX_LINE = 39               # characters, without the terminator (BUF_LEN - 1)
MAX_LONG = 2 ** 31 - 1      # arguments are parsed with atol()
MAX_ADC = 1023              # 10-bit analog reads

# Arduino tone(): 16-bit frequency, and below 31 Hz the timer overflows
TONE_MIN_HZ = 31
TONE_MAX_HZ = 65535


class CommandError(ValueError):
    """A command cannot be built, or would be rejected by the sketch."""


def _int(
        value: int,
        what: str,
        lo: int | None = None,
        hi: int | None = None
) -> int:
    """
    Validate that a value is an integer within the specified range.

    Parameters
    ----------
    value: int
        The value to validate.
    what: str
        A description of the value, used in error messages.
    lo: int | None, optional
        The minimum allowed value (inclusive), by default None.
    hi: int | None, optional
        The maximum allowed value (inclusive), by default None.

    Returns
    -------
    int
        The validated integer value.
    """
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise CommandError(f"{what} must be an integer, got {value!r}")
    value = int(value)
    if lo is not None and value < lo:
        raise CommandError(f"{what} must be at least {lo}, got {value}")
    if hi is not None and value > hi:
        raise CommandError(f"{what} must be at most {hi}, got {value}")
    return value


def _flag(
        value: int | bool,
        what: str
) -> int:
    """
    Validate that a value is a flag (0 or 1).

    Parameters
    ----------
    value: int | bool
        The value to validate.
    what: str
        A description of the value, used in error messages.

    Returns
    -------
    int
        The validated flag as an integer (0 or 1).
    """
    if isinstance(value, bool):
        return int(value)
    return _int(value, what, 0, 1)


class SerialCommands:
    """
    Builds the text commands of the pin-addressed Arduino sketch.

    Every method returns the full line as ASCII bytes, ending in
    `CMD_SUFFIX`, and raises `CommandError` for anything the sketch would
    reject or misread. The sketch parses numbers with `atol`, so a bad value
    would silently become 0, and it drops lines longer than 39 characters
    (running the tail as a new command), so these are checked here instead.

    Parameters
    ----------
    profile: BoardProfile, optional
        Pin capabilities used to validate pins. Defaults to the `generic`
        profile, which only rejects the USB serial pins (0 and 1).
    """

    CMD_SUFFIX: str = '\r'

    def __init__(
            self,
            profile: BoardProfile | None = None
    ) -> None:
        self.profile = profile or get_profile('generic')

    def _line(
            self,
            *tokens: str | int | float
    ) -> bytes:
        """
        Build a command line from tokens.
        
        Parameters
        ----------
        tokens: str | int | float
            The components of the command line.
        
        Returns
        -------
        bytes
            The command line as ASCII bytes, ending with `CMD_SUFFIX`.
        """
        text = ' '.join(str(t) for t in tokens)
        if len(text) > MAX_LINE:
            raise CommandError(
                f"Command {text!r} is longer than {MAX_LINE} characters")
        
        return (text + self.CMD_SUFFIX).encode('ascii')

    def _out_pin(
            self,
            pin: int
    ) -> int:
        """
        Validate that the pin is a usable output pin.
        
        Parameters
        ----------
        pin: int
            The pin number to validate.

        Returns
        -------
        int
            The validated pin number.
        """
        pin = _int(pin, 'pin', lo=2)
        if not self.profile.is_output_pin(pin):
            raise CommandError(
                f"Pin {pin} is not a usable output on {self.profile.name}")
        
        return pin

    @staticmethod
    def _duration(ms: int | None) -> list:
        """
        Validate and format a duration in milliseconds.

        Parameters
        ----------
        ms: int | None
            The duration in milliseconds.

        Returns
        -------
        list
            A list containing the validated duration, or an empty list if `ms` is None.
        """
        if ms is None:
            return []
        return [_int(ms, 'duration (ms)', 1, MAX_LONG)]

    def write(
            self,
            pin: int,
            value: bool,
            ms: int | None = None
    ) -> bytes:
        """
        Digital write: active level if `value`, inactive otherwise.

        Parameters
        ----------
        pin: int
            The output pin number.
        value: bool
            The desired digital state.
        ms: int | None, optional
            The duration to hold the state, in milliseconds.

        Returns
        -------
        bytes
            The command line as ASCII bytes.
        """
        pin = self._out_pin(pin)
        value = _flag(value, 'value')
        if ms is not None and not value:
            raise CommandError("A duration only applies when turning a pin on")
        
        return self._line('W', pin, value, *self._duration(ms))

    def pwm(
            self,
            pin: int,
            duty: int,
            ms: int | None = None
    ) -> bytes:
        """
        PWM output: duty cycle 0-255.

        Parameters
        ----------
        pin: int
            The output pin number.
        duty: int
            The PWM duty cycle (0-255).
        ms: int | None, optional
            The duration to hold the PWM signal, in milliseconds.

        Returns
        -------
        bytes
            The command line as ASCII bytes.
        """
        pin = self._out_pin(pin)
        if not self.profile.has_pwm(pin):
            raise CommandError(
                f"Pin {pin} does not support PWM on {self.profile.name}")
        duty = _int(duty, 'PWM duty', 0, 255)
        
        return self._line('P', pin, duty, *self._duration(ms))

    def tone(
            self,
            pin: int,
            freq: int,
            ms: int | None = None
    ) -> bytes:
        """
        Generate a tone on the specified pin.

        Parameters
        ----------
        pin: int
            The output pin number.
        freq: int
            The frequency of the tone in Hz.
        ms: int | None, optional
            The duration to hold the tone, in milliseconds.

        Returns
        -------
        bytes
            The command line as ASCII bytes.
        """
        pin = self._out_pin(pin)
        freq = _int(freq, 'frequency (Hz)', TONE_MIN_HZ, TONE_MAX_HZ)
        return self._line('T', pin, freq, *self._duration(ms))

    def noise(
            self,
            pin: int,
            lo: int,
            hi: int,
            ms: int | None = None
    ) -> bytes:
        """
        White noise: a random tone between `lo` and `hi` Hz.

        Parameters
        ----------
        pin: int
            The output pin number.
        lo: int
            The lower bound of the noise frequency in Hz.
        hi: int
            The upper bound of the noise frequency in Hz.
        ms: int | None, optional
            The duration to hold the noise, in milliseconds.

        Returns
        -------
        bytes
            The command line as ASCII bytes.
        """
        pin = self._out_pin(pin)
        lo = _int(lo, 'noise low (Hz)', TONE_MIN_HZ, TONE_MAX_HZ)
        hi = _int(hi, 'noise high (Hz)', TONE_MIN_HZ, TONE_MAX_HZ)
        if hi <= lo:
            raise CommandError(f"Noise range needs lo < hi, got {lo}-{hi}")
        return self._line('N', pin, lo, hi, *self._duration(ms))

    def stop(
            self,
            pin: int
    ) -> bytes:
        """
        Stop whatever the pin is doing and set it inactive.

        Parameters
        ----------
        pin: int
            The output pin number.

        Returns
        -------
        bytes
            The command line as ASCII bytes.
        """
        return self._line('Q', self._out_pin(pin))

    def polarity(
            self,
            pin: int,
            active_low: bool
    ) -> bytes:
        """
        Set the polarity of the specified pin.

        Parameters
        ----------
        pin: int
            The output pin number.
        active_low: bool
            Whether the pin is active low.

        Returns
        -------
        bytes
            The command line as ASCII bytes.
        """
        return self._line('L', self._out_pin(pin), _flag(active_low, 'active_low'))

    def default_timeout(
            self,
            pin: int,
            ms: int
    ) -> bytes:
        """
        Backup hard-stop for the pin (0 = none).

        Parameters
        ----------
        pin: int
            The output pin number.
        ms: int
            The timeout duration in milliseconds (0 = none).

        Returns
        -------
        bytes
            The command line as ASCII bytes.
        """
        return self._line(
            'D', self._out_pin(pin), _int(ms, 'timeout (ms)', 0, MAX_LONG))

    def watch(
            self,
            pin: int,
            threshold: int,
            active_below: bool = True
    ) -> bytes:
        """
        Watch an analog input pin and trigger when it crosses the threshold.

        Parameters
        ----------
        pin: int
            The analog input pin number.
        threshold: int
            The threshold value to watch for.
        active_below: bool, optional
            Whether to trigger when the value is below the threshold (default is True).

        Returns
        -------
        bytes
            The command line as ASCII bytes.
        """
        pin = _int(pin, 'pin', lo=0)
        if not self.profile.is_analog_pin(pin):
            raise CommandError(
                f"Pin {pin} is not an analog input on {self.profile.name}")
        threshold = _int(threshold, 'threshold', 1, MAX_ADC)
        return self._line('A', pin, threshold, _flag(active_below, 'active_below'))

    def verbose(self, on: bool) -> bytes:
        """
        Enable or disable verbose mode.

        Parameters
        ----------
        on: bool
            Whether to enable verbose mode.

        Returns
        -------
        bytes
            The command line as ASCII bytes.
        """
        return self._line('V', _flag(on, 'verbose'))

    def reset(self) -> bytes:
        """
        Stop all outputs and clear all sensor watches.

        Returns
        -------
        bytes
            The command line as ASCII bytes.
        """
        return self._line('R')


class SerialMessages:
    """
    Device-level messages, resolved through the hardware configuration.

    A protocol refers to a device by name (`"tone"`, `"shock"`, ...); the
    configuration says on which pin it is and in which mode it runs.

    Parameters
    ----------
    config: HardwareConfig, optional
        Defaults to the per-user configuration file (or the built-in default).
        Its `board` field selects the pin limits the messages are checked
        against.

    Raises
    ------
    HardwareConfigError
        If the configuration is not valid for its board.
    """

    def __init__(
            self,
            config: HardwareConfig | None = None
    ) -> None:

        self.config = HardwareConfig.load() if config is None else config

        errors = self.config.validate()
        if errors:
            raise HardwareConfigError(
                "Invalid hardware configuration:\n- " + "\n- ".join(errors))

        self.profile = get_profile(self.config.board)
        self.commands = SerialCommands(self.profile)

    # Overrides a protocol event may give, per mode
    _OVERRIDES = {
        'digital': (),
        'pwm': ('value',),
        'tone': ('freq',),
        'noise': ('noise_range',)}

    def on(
            self,
            device: str,
            duration_ms: int | None = None,
            *,
            freq: int | None = None,
            noise_range: tuple[int, int] | None = None,
            value: int | None = None
    ) -> bytes:
        """
        Message that turns a device on.

        Parameters
        ----------
        device: str
            Device name from the hardware configuration.
        duration_ms: int, optional
            The board switches the device off by itself after this time.
            Without it the device stays on until `off()` (or the pin's
            default hard-stop, if one is configured).
        freq, noise_range, value
            Override the device's configured parameters for this event.
        """
        preset = self.config.device(device)
        explicit = {'freq': freq, 'noise_range': noise_range, 'value': value}
        unexpected = {k for k, v in explicit.items() if v is not None
                      } - set(self._OVERRIDES[preset.mode])
        if unexpected:
            raise CommandError(
                f"Device '{device}' ({preset.mode}) does not take "
                f"{', '.join(sorted(unexpected))}")

        params = {
            key: (explicit[key] if explicit[key] is not None
                  else getattr(preset, key))
            for key in self._OVERRIDES[preset.mode]}
        return self.on_pin(preset.pin, preset.mode, duration_ms, **params)

    def on_pin(
            self,
            pin: int,
            mode: str = 'digital',
            duration_ms: int | None = None,
            *,
            freq: int | None = None,
            noise_range: tuple[int, int] | None = None,
            value: int | None = None
    ) -> bytes:
        """
        Message that turns a pin on, without going through a named device.

        The pin has to be part of the hardware configuration (listed under
        `pins`, or used by a device), so that it is configured and driven
        inactive when the board is set up.

        Parameters
        ----------
        pin: int
            Arduino pin number.
        mode: str
            'digital', 'pwm' (needs `value`), 'tone' (needs `freq`) or
            'noise' (needs `noise_range`).
        duration_ms: int, optional
            The board switches the pin off by itself after this time.
            Without it the pin stays on until `off_pin()` (or the pin's
            default hard-stop, if one is configured).
        """
        if mode not in self._OVERRIDES:
            raise CommandError(
                f"Unknown mode {mode!r}. Use one of: "
                f"{', '.join(self._OVERRIDES)}")

        if pin in self._watched_pins():
            raise CommandError(f"Pin {pin} is a sensor, not an output")
        if pin not in self.output_pins():
            raise CommandError(
                f"Pin {pin} is not in the hardware configuration")

        params = {'freq': freq, 'noise_range': noise_range, 'value': value}
        unexpected = {k for k, v in params.items() if v is not None
                      } - set(self._OVERRIDES[mode])
        if unexpected:
            raise CommandError(
                f"Pin {pin} ({mode}) does not take "
                f"{', '.join(sorted(unexpected))}")

        cmd = self.commands
        if mode == 'digital':
            return cmd.write(pin, 1, duration_ms)

        key = self._OVERRIDES[mode][0]
        if params[key] is None:
            raise CommandError(f"Pin {pin} ({mode}) needs a '{key}'")
        if mode == 'pwm':
            return cmd.pwm(pin, value, duration_ms)
        if mode == 'tone':
            return cmd.tone(pin, freq, duration_ms)
        lo, hi = noise_range
        return cmd.noise(pin, lo, hi, duration_ms)

    def off(self, device: str) -> bytes:
        """Message that stops a device (also cancels its timer)."""
        return self.off_pin(self.config.device(device).pin)

    def off_pin(self, pin: int) -> bytes:
        """Message that stops a pin (also cancels its timer)."""
        if pin not in self.output_pins():
            raise CommandError(
                f"Pin {pin} is not in the hardware configuration")
        return self.commands.stop(pin)

    def _watched_pins(self) -> set:
        return {p for p, c in self.config.pins.items() if c.watch}

    def output_pins(self) -> set:
        """Pins the board drives: those listed in the config, and device pins."""
        return (set(self.config.pins)
                | {d.pin for d in self.config.devices.values()}
                ) - self._watched_pins()

    def setup(self) -> list:
        """
        Messages that configure the board after it reports READY.

        Resets the board, then sends the polarity and default hard-stop of
        every output pin (latching it inactive, so it is driven from the
        start instead of floating) and arms the sensor watches. Each message
        gets exactly one reply, so with verbose mode on the replies can be
        matched in order.
        """
        cmd = self.commands
        watched = self._watched_pins()
        outputs = self.output_pins()

        messages = [cmd.reset()]
        for pin in sorted(outputs):
            pin_cfg = self.config.pins.get(pin, PinConfig())
            messages.append(cmd.polarity(pin, pin_cfg.active_low))
            messages.append(cmd.default_timeout(pin, pin_cfg.default_timeout_ms))
        for pin in sorted(watched):
            w = self.config.pins[pin].watch
            messages.append(cmd.watch(pin, w.threshold, w.active_below))
        return messages

    def __repr__(self) -> str:
        return (f"{self.__class__.__name__}"
                f"(board={self.config.board!r}, "
                f"devices={sorted(self.config.devices)})")


# ----------------------------------------------------------------------
# Replies from the board
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class Ready:
    """The sketch finished booting."""


@dataclass(frozen=True)
class Ok:
    """A command was accepted (only sent in verbose mode)."""


@dataclass(frozen=True)
class Err:
    """A command was rejected."""


@dataclass(frozen=True)
class SensorEvent:
    """A watched analog pin became active or inactive."""

    pin: int
    active: bool


@dataclass(frozen=True)
class Unknown:
    """Anything else (boot noise, a newer sketch)."""

    text: str


Reply = Ready | Ok | Err | SensorEvent | Unknown


def parse_line(line: bytes | str) -> Reply:
    """Parse one line sent by the board. Never raises."""
    if isinstance(line, (bytes, bytearray)):
        line = bytes(line).decode('ascii', errors='replace')
    text = line.strip()

    if text == 'READY':
        return Ready()
    if text == 'OK':
        return Ok()
    if text == 'ERR':
        return Err()

    tokens = text.split()
    if len(tokens) == 3 and tokens[0] == 'E' and tokens[2] in ('0', '1'):
        try:
            return SensorEvent(int(tokens[1]), tokens[2] == '1')
        except ValueError:
            pass
    return Unknown(text)


class SensorStateDecoder:
    """
    Turns lines from the board into readable text, using the pin labels of
    the hardware configuration.
    """

    def __init__(self, config: HardwareConfig | None = None) -> None:
        self.config = HardwareConfig.load() if config is None else config

    def interpret(self, data: bytes | str) -> str:
        reply = parse_line(data)
        if isinstance(reply, SensorEvent):
            pin_cfg = self.config.pins.get(reply.pin)
            name = (pin_cfg.label if pin_cfg and pin_cfg.label
                    else f"Pin {reply.pin}")
            return f"{name} {'Active' if reply.active else 'Inactive'}"
        if isinstance(reply, Ready):
            return "Ready"
        if isinstance(reply, Ok):
            return "OK"
        if isinstance(reply, Err):
            return "Error"
        return "Unknown"


class KeyCommands:
    """
    Class to define direct keyboard commands
    for controlling various functions.
    """

    def __init__(
            self
    ) -> None:

        # Tone control
        self.tone_on = 't'
        self.tone_off = 'y'

        # Buzzer control
        self.buzzer_on = 'b'
        self.buzzer_off = 'n'

        # Pump control
        self.pump_on = 'p'
        self.pump_off = 'o'

        # Shock control
        self.shock_on = 's'
        self.shock_off = 'd'

        # White noise control
        self.whitenoise_on = 'w'
        self.whitenoise_off = 'e'

    def __repr__(
            self
    ) -> str:

        attrs = [
            f"{attr} = '{value}'"
            for attr, value in self.__dict__.items()]

        return f"{self.__class__.__name__}({', '.join(attrs)})"
