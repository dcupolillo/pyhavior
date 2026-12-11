from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class BoardProfile:
    """
    Pin capabilities of an Arduino board, chosen by the user by board type.

    Pins are addressed by the number the sketch uses. Analog inputs are
    included in `analog_pins` with their digital numbers (e.g. A0 = 54 on a
    Mega, 14 on an Uno), which is also how the sketch reports sensor events.

    A profile with `known=False` has no limits: every check passes.

    `label` and `usb_ids` (USB vendor/product ID pairs) let a connected board
    be recognised and named; see `suggest_profile`.
    """

    name: str
    first_pin: int = 0
    last_pin: int = 0
    analog_pins: tuple = ()
    pwm_pins: tuple = ()
    known: bool = True
    label: str = ''
    usb_ids: tuple = ()

    def is_output_pin(self, pin: int) -> bool:
        """Return True if the pin can be used as an output, False otherwise."""
        return not self.known or self.first_pin <= pin <= self.last_pin

    def is_analog_pin(self, pin: int) -> bool:
        """Return True if the pin can be used as an analog input, False otherwise."""
        return not self.known or pin in self.analog_pins

    def has_pwm(self, pin: int) -> bool:
        """Return True if the pin supports PWM, False otherwise."""
        return not self.known or pin in self.pwm_pins

    def analog_label(self, pin: int) -> str | None:
        """Return the label (e.g., 'A4') for the analog input with the given pin number, else None."""
        if pin in self.analog_pins:
            return f"A{self.analog_pins.index(pin)}"
        return None


def get_profile(name: str) -> BoardProfile:
    """Return a built-in profile, raising ValueError for unknown names."""
    try:
        return PROFILES[name]
    except KeyError:
        raise ValueError(
            f"Unknown board '{name}'. Available: {', '.join(PROFILES)}"
        ) from None


PROFILES = {
    'mega2560': BoardProfile(
        'mega2560',
        first_pin=2,
        last_pin=53,
        analog_pins=tuple(range(54, 70)),
        pwm_pins=tuple(range(2, 14)) + (44, 45, 46),
        label='Arduino Mega 2560',
        usb_ids=((0x2341, 0x0042), (0x2341, 0x0010))),
    'uno': BoardProfile(
        'uno',
        first_pin=2,
        last_pin=19,
        analog_pins=tuple(range(14, 20)),
        pwm_pins=(3, 5, 6, 9, 10, 11),
        label='Arduino Uno',
        usb_ids=((0x2341, 0x0043), (0x2341, 0x0001), (0x2A03, 0x0043))),
    'generic': BoardProfile('generic', known=False),
}


def suggest_profile(port) -> BoardProfile | None:
    """
    Return the profile whose USB IDs match a serial port, or None.

    Only boards that identify themselves unambiguously match. USB-serial
    chips on clones (CH340, CP210x, FTDI) say nothing about the model, so
    they give None and the user has to pick the board type.

    Parameters
    ----------
    port : serial.tools.list_ports.ListPortInfo
        Port info from comports()
    """
    if port.vid is None or port.pid is None:
        return None
    for profile in PROFILES.values():
        if (port.vid, port.pid) in profile.usb_ids:
            return profile
    return None


def get_board_name(port) -> str:
    """Name of the board on a port if recognised, else the port description."""
    profile = suggest_profile(port)
    return profile.label if profile else port.description


def detect_arduino_port(ports) -> str | None:
    """Return the port name when exactly one connected board is recognised."""
    matches = [port.device for port in ports if suggest_profile(port) is not None]
    return matches[0] if len(matches) == 1 else None
