import unittest

from pyhavior.core.boards import get_profile
from pyhavior.core.hardware import (
    DevicePreset, HardwareConfig, HardwareConfigError, PinConfig)
from pyhavior.core.serial_messages import (
    CommandError, Err, Ok, Ready, SensorEvent, SensorStateDecoder,
    SerialCommands, SerialMessages, Unknown, parse_line)
from tests.helpers import default_config


class SerialCommandsTests(unittest.TestCase):

    def setUp(self):
        self.cmd = SerialCommands(get_profile('mega2560'))

    def test_command_lines(self):
        c = self.cmd
        self.assertEqual(c.write(5, 1), b'W 5 1\r')
        self.assertEqual(c.write(7, True, 1000), b'W 7 1 1000\r')
        self.assertEqual(c.write(7, 0), b'W 7 0\r')
        self.assertEqual(c.pwm(44, 128, 500), b'P 44 128 500\r')
        self.assertEqual(c.tone(3, 3000, 5000), b'T 3 3000 5000\r')
        self.assertEqual(c.noise(3, 600, 1000), b'N 3 600 1000\r')
        self.assertEqual(c.stop(3), b'Q 3\r')
        self.assertEqual(c.polarity(7, True), b'L 7 1\r')
        self.assertEqual(c.default_timeout(5, 2000), b'D 5 2000\r')
        self.assertEqual(c.watch(60, 500, True), b'A 60 500 1\r')
        self.assertEqual(c.verbose(True), b'V 1\r')
        self.assertEqual(c.reset(), b'R\r')

    def test_rejects_what_the_sketch_would_misread(self):
        c = self.cmd
        bad = [
            lambda: c.write(1, 1),                  # USB serial pin
            lambda: c.write(54, 1),                 # analog pin as output
            lambda: c.write(5, 2),                  # not a flag
            lambda: c.write(5, 0, 100),             # duration on an off command
            lambda: c.write(5, 1, 0),               # zero would mean "default"
            lambda: c.write(5, 1, 1.5),             # atol would truncate
            lambda: c.write('5', 1),                # atol would read 0 for text
            lambda: c.pwm(22, 100),                 # no PWM on 22
            lambda: c.pwm(3, 300),                  # sketch would clamp silently
            lambda: c.tone(3, 10),                  # below tone() minimum
            lambda: c.tone(3, 70000),               # tone() is 16 bit
            lambda: c.noise(3, 1000, 600),
            lambda: c.watch(7, 100),                # not analog
            lambda: c.watch(58, 0),                 # 0 disables the watch
            lambda: c.watch(58, 2000),
            lambda: c.write(5, 1, 2 ** 31),
            lambda: c.default_timeout(5, -1),
        ]
        for build in bad:
            with self.assertRaises(CommandError):
                build()

    def test_longest_commands_fit_the_sketch_buffer(self):
        self.assertEqual(
            self.cmd.write(53, 1, 2 ** 31 - 1), b'W 53 1 2147483647\r')
        self.assertEqual(
            len(self.cmd.noise(53, 31, 65535, 2 ** 31 - 1)),
            len('N 53 31 65535 2147483647') + 1)

    def test_profile_limits(self):
        uno = SerialCommands(get_profile('uno'))
        self.assertEqual(uno.write(13, 1), b'W 13 1\r')
        with self.assertRaises(CommandError):
            uno.write(53, 1)
        self.assertEqual(uno.watch(14, 100), b'A 14 100 1\r')
        with self.assertRaises(CommandError):
            uno.watch(58, 100)


class SerialMessagesTests(unittest.TestCase):

    def setUp(self):
        self.msg = SerialMessages(default_config())

    def test_on_off_by_device(self):
        m = self.msg
        self.assertEqual(m.on('pump'), b'W 5 1\r')
        self.assertEqual(m.on('shock', 1000), b'W 7 1 1000\r')
        self.assertEqual(m.on('tone', 5000), b'T 3 3000 5000\r')
        self.assertEqual(m.on('tone', freq=4500), b'T 3 4500\r')
        self.assertEqual(m.on('white_noise'), b'N 3 600 1000\r')
        self.assertEqual(m.on('white_noise', noise_range=(500, 900)), b'N 3 500 900\r')
        self.assertEqual(m.off('tone'), b'Q 3\r')
        self.assertEqual(m.off('white_noise'), b'Q 3\r')

    def test_unknown_device_and_bad_overrides(self):
        with self.assertRaises(HardwareConfigError):
            self.msg.on('missing')
        with self.assertRaises(CommandError):
            self.msg.on('pump', freq=3000)

    def test_pin_addressed_messages(self):
        m = self.msg
        self.assertEqual(m.on_pin(5, duration_ms=500), b'W 5 1 500\r')
        self.assertEqual(m.on_pin(3, 'tone', 2000, freq=1500), b'T 3 1500 2000\r')
        self.assertEqual(
            m.on_pin(3, 'noise', noise_range=(500, 900)), b'N 3 500 900\r')
        self.assertEqual(m.off_pin(7), b'Q 7\r')

    def test_pin_messages_are_checked_against_the_config(self):
        m = self.msg
        bad = [
            lambda: m.on_pin(22),                       # not in the config
            lambda: m.on_pin(58),                       # a watched sensor pin
            lambda: m.on_pin(5, 'laser'),
            lambda: m.on_pin(5, freq=3000),             # digital takes no freq
            lambda: m.on_pin(3, 'tone'),                # tone needs a freq
            lambda: m.on_pin(3, 'noise', noise_range=(900, 600)),
            lambda: m.off_pin(22),
        ]
        for build in bad:
            with self.assertRaises(CommandError):
                build()

    def test_pwm_device_needs_a_value(self):
        cfg = HardwareConfig(
            board='mega2560', devices={'dimmer': DevicePreset(44, 'pwm')})
        msg = SerialMessages(cfg)
        with self.assertRaises(CommandError):
            msg.on('dimmer')
        self.assertEqual(msg.on('dimmer', value=10), b'P 44 10\r')

    def test_invalid_config_is_rejected(self):
        cfg = HardwareConfig(board='uno', pins={53: PinConfig()})
        with self.assertRaises(HardwareConfigError):
            SerialMessages(cfg)

    def test_setup_sequence(self):
        lines = [m.decode() for m in self.msg.setup()]
        self.assertEqual(lines[0], 'R\r')
        # Every output pin gets polarity then hard-stop, shocker is active-low
        self.assertIn('L 7 1\r', lines)
        self.assertIn('D 7 2000\r', lines)
        self.assertIn('L 5 0\r', lines)
        self.assertIn('D 11 0\r', lines)
        self.assertLess(lines.index('L 7 1\r'), lines.index('D 7 2000\r'))
        # Sensors are armed, and are not configured as outputs
        self.assertEqual(
            [l for l in lines if l.startswith('A ')],
            ['A 58 100 1\r', 'A 59 100 1\r', 'A 60 500 1\r'])
        self.assertNotIn('L 58 0\r', lines)
        # 6 output pins (3, 5, 7, 8, 10, 11) -> 6 x 2 lines, + reset + 3 watches
        self.assertEqual(len(lines), 1 + 6 * 2 + 3)

    def test_setup_includes_device_pins_not_listed_in_pins(self):
        cfg = HardwareConfig(
            board='mega2560', devices={'led': DevicePreset(22)})
        lines = [m.decode() for m in SerialMessages(cfg).setup()]
        self.assertEqual(lines, ['R\r', 'L 22 0\r', 'D 22 0\r'])


class ParseLineTests(unittest.TestCase):

    def test_replies(self):
        self.assertEqual(parse_line(b'READY\r\n'), Ready())
        self.assertEqual(parse_line('OK'), Ok())
        self.assertEqual(parse_line(b'ERR\r\n'), Err())
        self.assertEqual(parse_line(b'E 58 1\r\n'), SensorEvent(58, True))
        self.assertEqual(parse_line('E 60 0'), SensorEvent(60, False))

    def test_garbage_never_raises(self):
        for raw in (b'', b'\xff\xfe', b'E 58', b'E x 1', b'E 58 2', b'I 2', b'5'):
            self.assertIsInstance(parse_line(raw), Unknown)

    def test_decoder_uses_labels(self):
        dec = SensorStateDecoder(default_config())
        self.assertEqual(dec.interpret('E 60 1'), 'nose Active')
        self.assertEqual(dec.interpret(b'E 58 0'), 'left Inactive')
        self.assertEqual(dec.interpret('E 61 1'), 'Pin 61 Active')
        self.assertEqual(dec.interpret('5'), 'Unknown')


if __name__ == '__main__':
    unittest.main()
