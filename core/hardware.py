import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pyhavior.core.boards import BoardProfile, get_profile

CONFIG_VERSION = 1
MODES = ('digital', 'pwm', 'tone', 'noise')
_NAME_RE = re.compile(r'[a-z0-9_]+')


class HardwareConfigError(ValueError):
    """The hardware configuration is malformed or invalid."""


@dataclass
class WatchConfig:
    """Analog sensor threshold. `active_below`: active when reading < threshold."""

    threshold: int
    active_below: bool = True


@dataclass
class PinConfig:
    """
    Per-pin settings the sketch has to be told about (`L`, `D` and `A`).

    The mode (digital, PWM, tone, noise) is not a pin property: it is chosen
    by each protocol event.
    """

    label: str = ''
    active_low: bool = False
    default_timeout_ms: int = 0  # backup hard-stop, 0 = none
    watch: WatchConfig | None = None


@dataclass
class DevicePreset:
    """A named shortcut for protocols: a pin, a mode and its parameters."""

    pin: int
    mode: str = 'digital'
    freq: int | None = None            # tone (Hz)
    noise_range: tuple | None = None   # noise (lo, hi) in Hz
    value: int | None = None           # pwm duty 0-255


_PIN_KEYS = {'label', 'active_low', 'default_timeout_ms', 'watch'}
_WATCH_KEYS = {'threshold', 'active_below'}
_DEVICE_KEYS = {'pin', 'mode', 'freq', 'range', 'value'}


def _check_keys(
        data: dict,
        allowed: set,
        what: str
) -> None:
    """
    Check that a dictionary only contains allowed keys.

    Parameters
    ----------
    data: dict
        The dictionary to check.
    allowed: set
        The set of allowed keys.
    what: str
        A description of the dictionary, used in error messages.
    """
    if not isinstance(data, dict):
        raise HardwareConfigError(f"{what} must be an object")
    unknown = set(data) - allowed
    if unknown:
        raise HardwareConfigError(
            f"Unknown field(s) in {what}: {', '.join(sorted(unknown))}")


def _int(
        value: int,
        what: str
) -> int:
    """
    Validate that a value is an integer.

    Parameters
    ----------
    value: int
        The value to validate.
    what: str
        A description of the value, used in error messages.

    Returns
    -------
    int
        The validated integer value.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise HardwareConfigError(f"{what} must be an integer, got {value!r}")
    return value


def _bool(
        value: bool,
        what: str
) -> bool:
    """
    Validate that a value is a boolean.

    Parameters
    ----------
    value: bool
        The value to validate.
    what: str
        A description of the value, used in error messages.

    Returns
    -------
    bool
        The validated boolean value.
    """
    if not isinstance(value, bool):
        raise HardwareConfigError(f"{what} must be true or false, got {value!r}")
    return value


def _pin_number(
        key: int,
        what: str
) -> int:
    """
    Validate that a value is a pin number.

    Parameters
    ----------
    key: int
        The pin number to validate.
    what: str
        A description of the value, used in error messages.

    Returns
    -------
    int
        The validated pin number.
    """
    try:
        return int(key)
    except (TypeError, ValueError):
        raise HardwareConfigError(
            f"{what} must be a pin number, got {key!r}") from None


@dataclass
class HardwareConfig:
    """
    Pin configuration of the rig, addressed by Arduino pin number.

    `pins` holds what the board must be told about each pin, `devices` the
    named presets that protocols can refer to (`"device": "tone"`).
    Limits such as valid pin numbers come from the `BoardProfile`.
    """

    board: str = 'generic'
    pins: dict = field(default_factory=dict)      # {pin: PinConfig}
    devices: dict = field(default_factory=dict)   # {name: DevicePreset}
    source_path: str | None = field(default=None, compare=False)  # imported preset

    @staticmethod
    def default_path() -> Path:
        base = Path(os.environ.get('APPDATA') or Path.home())
        return base / 'pyhavior' / 'hardware.json'

    @staticmethod
    def bundled_dir() -> Path:
        """Folder with the ready-made configurations shipped with pyhavior."""
        if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
            return Path(sys._MEIPASS) / 'configurations'
        return Path(__file__).parent.parent / 'configurations'

    @classmethod
    def default_config_path(cls) -> Path:
        """The configuration used when the user has not saved one."""
        return cls.bundled_dir() / 'default.json'

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    def to_dict(self) -> dict:
        """
        Convert the hardware configuration to a dictionary suitable for JSON serialization.

        Returns
        -------
        dict
            The dictionary representation of the hardware configuration.
        """
        
        pins = {}
        for pin, cfg in sorted(self.pins.items()):
            d = {}
            if cfg.label:
                d['label'] = cfg.label
            if cfg.active_low:
                d['active_low'] = True
            if cfg.default_timeout_ms:
                d['default_timeout_ms'] = cfg.default_timeout_ms
            if cfg.watch:
                d['watch'] = {
                    'threshold': cfg.watch.threshold,
                    'active_below': cfg.watch.active_below}
            pins[str(pin)] = d

        devices = {}
        for name, dev in self.devices.items():
            d = {'pin': dev.pin, 'mode': dev.mode}
            if dev.freq is not None:
                d['freq'] = dev.freq
            if dev.noise_range is not None:
                d['range'] = list(dev.noise_range)
            if dev.value is not None:
                d['value'] = dev.value
            devices[name] = d

        data = {
            'version': CONFIG_VERSION,
            'board': self.board,
            'pins': pins,
            'devices': devices}
        if self.source_path is not None:
            data['source_path'] = self.source_path
        return data

    @classmethod
    def from_dict(cls, data: dict) -> 'HardwareConfig':
        """
        Build a config from parsed JSON. Raises HardwareConfigError.

        Parameters
        ----------
        data: dict
            The parsed JSON data representing the hardware configuration.

        Returns
        -------
        HardwareConfig
            The constructed hardware configuration object.
        """
        _check_keys(
            data, {'version', 'board', 'pins', 'devices', 'source_path'},
            'hardware config')
        version = data.get('version', CONFIG_VERSION)
        if version != CONFIG_VERSION:
            raise HardwareConfigError(
                f"Unsupported hardware config version {version!r}")

        board = data.get('board', 'generic')
        if not isinstance(board, str):
            raise HardwareConfigError(f"'board' must be a string, got {board!r}")

        source_path = data.get('source_path')
        if source_path is not None and not isinstance(source_path, str):
            raise HardwareConfigError("'source_path' must be a string")

        pin_data = data.get('pins') or {}
        device_data = data.get('devices') or {}
        if not isinstance(pin_data, dict) or not isinstance(device_data, dict):
            raise HardwareConfigError("'pins' and 'devices' must be objects")

        pins = {}
        for key, raw in pin_data.items():
            pin = _pin_number(key, 'Key in "pins"')
            what = f"pin {pin}"
            _check_keys(raw, _PIN_KEYS, what)
            watch = None
            if raw.get('watch') is not None:
                _check_keys(raw['watch'], _WATCH_KEYS, f"{what} watch")
                if 'threshold' not in raw['watch']:
                    raise HardwareConfigError(f"{what} watch needs a 'threshold'")
                watch = WatchConfig(
                    _int(raw['watch']['threshold'], f"{what} threshold"),
                    _bool(raw['watch'].get('active_below', True),
                          f"{what} active_below"))
            pins[pin] = PinConfig(
                label=str(raw.get('label', '')),
                active_low=_bool(raw.get('active_low', False),
                                 f"{what} active_low"),
                default_timeout_ms=_int(raw.get('default_timeout_ms', 0),
                                        f"{what} default_timeout_ms"),
                watch=watch)

        devices = {}
        for name, raw in device_data.items():
            what = f"device '{name}'"
            _check_keys(raw, _DEVICE_KEYS, what)
            if 'pin' not in raw:
                raise HardwareConfigError(f"{what} needs a 'pin'")
            noise_range = raw.get('range')
            if noise_range is not None:
                if not isinstance(noise_range, (list, tuple)) or len(noise_range) != 2:
                    raise HardwareConfigError(
                        f"{what} range must be [lo, hi], got {noise_range!r}")
                noise_range = tuple(
                    _int(v, f"{what} range") for v in noise_range)
            devices[name] = DevicePreset(
                pin=_int(raw['pin'], f"{what} pin"),
                mode=raw.get('mode', 'digital'),
                freq=(None if raw.get('freq') is None
                      else _int(raw['freq'], f"{what} freq")),
                noise_range=noise_range,
                value=(None if raw.get('value') is None
                       else _int(raw['value'], f"{what} value")))

        return cls(board=board, pins=pins, devices=devices, source_path=source_path)

    @classmethod
    def load(cls, path=None) -> 'HardwareConfig':
        """
        Load the config from `path` (default: the per-user file).

        A missing file yields the default configuration file shipped in the
        `configurations` folder. A malformed one raises HardwareConfigError.
        """
        path = Path(path) if path else cls.default_path()
        if not path.exists():
            path = cls.default_config_path()
        try:
            with open(path, 'r') as f:
                data = json.load(f)
        except (json.JSONDecodeError, UnicodeError) as e:
            raise HardwareConfigError(f"Invalid JSON in {path}: {e}") from None
        return cls.from_dict(data)

    def save(self, path=None) -> Path:
        """
        Save the hardware configuration to a JSON file.

        Parameters
        ----------
        path: str or Path, optional
            The path to save the configuration. Defaults to the per-user file.

        Returns
        -------
        Path
            The path to which the configuration was saved.
        """
        path = Path(path) if path else self.default_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
        return path

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def device(self, name: str) -> DevicePreset:
        try:
            return self.devices[name]
        except KeyError:
            raise HardwareConfigError(
                f"Unknown device '{name}'. "
                f"Available: {', '.join(sorted(self.devices)) or 'none'}"
            ) from None

    def validate(self, profile: BoardProfile | None = None) -> list:
        """
        Check the config against a board profile.

        Parameters
        ----------
        profile: BoardProfile, optional
            Defaults to the built-in profile named by `self.board`. Pass
            another one to check how the config would fit a different board
            type, e.g. while the user is choosing one.

        Returns
        -------
        list of str
            One message per problem; empty if the config is valid.
        """
        if profile is None:
            try:
                profile = get_profile(self.board)
            except ValueError as e:
                return [str(e)]

        errors = []
        watched = {p for p, c in self.pins.items() if c.watch}

        for pin, cfg in sorted(self.pins.items()):
            what = f"pin {pin}"
            if cfg.watch:
                if not profile.is_analog_pin(pin):
                    errors.append(f"{what}: not an analog input on {profile.name}")
                if cfg.watch.threshold <= 0:
                    errors.append(f"{what}: watch threshold must be positive")
                if cfg.active_low or cfg.default_timeout_ms:
                    errors.append(
                        f"{what}: a watched pin cannot have output settings")
            else:
                if not profile.is_output_pin(pin):
                    errors.append(f"{what}: not a usable pin on {profile.name}")
                if cfg.default_timeout_ms < 0:
                    errors.append(f"{what}: default_timeout_ms cannot be negative")

        for name, dev in sorted(self.devices.items()):
            what = f"device '{name}'"
            if not _NAME_RE.fullmatch(name):
                errors.append(
                    f"{what}: names must be lowercase letters, digits or '_'")
            if dev.pin in watched:
                errors.append(f"{what}: pin {dev.pin} is a watched sensor pin")
            elif not profile.is_output_pin(dev.pin):
                errors.append(
                    f"{what}: pin {dev.pin} is not a usable pin on {profile.name}")

            if dev.mode not in MODES:
                errors.append(
                    f"{what}: mode must be one of {', '.join(MODES)}")
            elif dev.mode == 'pwm':
                if not profile.has_pwm(dev.pin):
                    errors.append(f"{what}: pin {dev.pin} does not support PWM")
                if dev.value is not None and not 0 <= dev.value <= 255:
                    errors.append(f"{what}: PWM value must be 0-255")
            elif dev.mode == 'tone':
                if dev.freq is None or dev.freq <= 0:
                    errors.append(f"{what}: tone needs a positive 'freq'")
            elif dev.mode == 'noise':
                r = dev.noise_range
                if r is None or not 0 < r[0] < r[1]:
                    errors.append(f"{what}: noise needs a 'range' with 0 < lo < hi")

        return errors
