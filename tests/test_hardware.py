import json
import tempfile
import types
import unittest
from pathlib import Path

from pyhavior.core.boards import get_board_name, get_profile, suggest_profile
from pyhavior.core.hardware import (
    DevicePreset, HardwareConfig, HardwareConfigError, PinConfig, WatchConfig)
from tests.helpers import default_config


class BoardProfileTests(unittest.TestCase):

    def test_analog_label(self):
        uno = get_profile('uno')
        self.assertEqual(uno.analog_label(15), 'A1')
        self.assertIsNone(uno.analog_label(3))

    def test_usb_ids_name_and_suggest_boards(self):
        def port(vid, pid, description='USB Serial Device'):
            return types.SimpleNamespace(vid=vid, pid=pid, description=description)

        self.assertEqual(suggest_profile(port(0x2341, 0x0042)).name, 'mega2560')
        self.assertEqual(suggest_profile(port(0x2A03, 0x0043)).name, 'uno')
        self.assertEqual(get_board_name(port(0x2341, 0x0010)), 'Arduino Mega 2560')
        # A CH340 adapter says nothing about the model: no suggestion
        self.assertIsNone(suggest_profile(port(0x1A86, 0x7523)))
        self.assertEqual(get_board_name(port(0x1A86, 0x7523, 'CH340')), 'CH340')
        self.assertIsNone(suggest_profile(port(None, None)))

    def test_unknown_board_name(self):
        with self.assertRaises(ValueError):
            get_profile('nope')


class HardwareConfigTests(unittest.TestCase):

    def test_default_is_valid(self):
        self.assertEqual(default_config().validate(), [])

    def test_round_trip(self):
        cfg = default_config()
        with tempfile.TemporaryDirectory() as tmp:
            path = cfg.save(Path(tmp) / 'sub' / 'hardware.json')
            self.assertEqual(HardwareConfig.load(path), cfg)

    def test_missing_file_gives_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = HardwareConfig.load(Path(tmp) / 'absent.json')
        self.assertEqual(cfg, default_config())

    def test_malformed_files_raise(self):
        bad = [
            "{not json",
            json.dumps({'pins': {'x': {}}}),
            json.dumps({'pins': {'3': {'lable': 'typo'}}}),
            json.dumps({'pins': {'3': {'default_timeout_ms': '5'}}}),
            json.dumps({'devices': {'tone': {'mode': 'tone'}}}),
            json.dumps({'version': 99}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'hardware.json'
            for text in bad:
                path.write_text(text)
                with self.assertRaises(HardwareConfigError, msg=text):
                    HardwareConfig.load(path)

    def test_bundled_configurations_are_valid(self):
        paths = sorted(HardwareConfig.bundled_dir().glob('*.json'))
        self.assertTrue(paths)
        for path in paths:
            self.assertEqual(HardwareConfig.load(path).validate(), [], path.name)

    def test_unknown_device(self):
        with self.assertRaises(HardwareConfigError):
            default_config().device('missing')

    def test_board_limits(self):
        self.assertEqual(
            len(HardwareConfig(board='uno', pins={53: PinConfig()}).validate()), 1)
        self.assertEqual(
            HardwareConfig(board='generic', pins={53: PinConfig()}).validate(), [])
        self.assertEqual(len(HardwareConfig(board='bogus').validate()), 1)

    def test_validates_against_another_board_profile(self):
        # The default (Mega) rig does not fit an Uno
        self.assertTrue(default_config().validate(get_profile('uno')))

    def test_watch_rules(self):
        def errors(pin, **kw):
            return HardwareConfig(
                board='mega2560', pins={pin: PinConfig(**kw)}).validate()

        self.assertEqual(errors(58, watch=WatchConfig(100)), [])
        self.assertTrue(errors(7, watch=WatchConfig(100)))          # not analog
        self.assertTrue(errors(58, watch=WatchConfig(0)))           # 0 disables the watch
        self.assertTrue(errors(58, watch=WatchConfig(100), active_low=True))

    def test_device_rules(self):
        def errors(name='d', **kw):
            return HardwareConfig(
                board='mega2560',
                pins={58: PinConfig(watch=WatchConfig(100))},
                devices={name: DevicePreset(**kw)}).validate()

        self.assertEqual(errors(pin=3, mode='tone', freq=3000), [])
        self.assertEqual(errors(pin=44, mode='pwm', value=128), [])
        self.assertTrue(errors(pin=58))                             # watched pin
        self.assertTrue(errors(pin=99))                             # outside the board
        self.assertTrue(errors(pin=3, mode='laser'))
        self.assertTrue(errors(pin=3, mode='tone'))                 # no freq
        self.assertTrue(errors(pin=3, mode='noise', noise_range=(900, 600)))
        self.assertTrue(errors(pin=22, mode='pwm'))                 # no PWM on 22
        self.assertTrue(errors(pin=3, mode='pwm', value=300))
        self.assertTrue(errors(name='Bad Name', pin=3))


if __name__ == '__main__':
    unittest.main()
