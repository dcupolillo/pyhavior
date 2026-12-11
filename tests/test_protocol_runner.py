import json
import tempfile
import unittest
from pathlib import Path

from pyhavior.core.clock import SessionClock
from pyhavior.core.hardware import HardwareConfig
from pyhavior.core.protocol_runner import ProtocolError, ProtocolRunner
from pyhavior.core.serial_messages import SerialMessages
from tests.helpers import default_config


class FakeBoard:
    def __init__(self):
        self.written = []

    def write(self, data):
        self.written.append(data)
        return len(data)


class ProtocolRunnerTests(unittest.TestCase):

    def load(self, events, config=None, duration=300):
        runner = ProtocolRunner()
        runner.messages = SerialMessages(config or default_config())
        data = {'protocol_name': 'test', 'duration': duration, 'sequence': events}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'protocol.json'
            path.write_text(json.dumps(data))
            runner.load_sequence(str(path))
        return runner

    def problems(self, events, **kw):
        with self.assertRaises(Exception) as ctx:
            self.load(events, **kw)
        return str(ctx.exception)

    def sent(self, runner):
        return [(e.time, e.message.decode()) for e in runner.sequence]

    # -- the supported event forms ---------------------------------------

    def test_timed_event_is_one_command_that_the_board_ends(self):
        runner = self.load([
            {'time': 60, 'device': 'tone', 'duration': 10},
            {'time': 69, 'device': 'shock', 'duration': 1.5}])
        self.assertEqual(
            self.sent(runner), [(60, 'T 3 3000 10000\r'), (69, 'W 7 1 1500\r')])
        self.assertEqual(runner.sequence[0].duration, 10)

    def test_open_ended_on_off_pair_still_works(self):
        runner = self.load([
            {'time': 10, 'device': 'green_led', 'action': 'ON'},
            {'time': 20, 'device': 'green_led', 'action': 'off'}])
        self.assertEqual(
            self.sent(runner), [(10, 'W 11 1\r'), (20, 'Q 11\r')])
        self.assertEqual(runner.warnings, [])

    def test_parameters_override_the_device(self):
        runner = self.load([
            {'time': 1, 'device': 'tone', 'duration': 2, 'freq': 5000},
            {'time': 5, 'device': 'white_noise', 'duration': 2,
             'range': [500, 900]}])
        self.assertEqual(
            [m for _, m in self.sent(runner)], ['T 3 5000 2000\r', 'N 3 500 900 2000\r'])

    def test_pin_addressed_events(self):
        runner = self.load([
            {'time': 1, 'pin': 5, 'duration': 0.5},
            {'time': 2, 'pin': 3, 'mode': 'tone', 'freq': 1000, 'duration': 1},
            {'time': 4, 'pin': 10, 'action': 'ON'},
            {'time': 6, 'pin': 10, 'action': 'OFF'}])
        self.assertEqual([m for _, m in self.sent(runner)], [
            'W 5 1 500\r', 'T 3 1000 1000\r', 'W 10 1\r', 'Q 10\r'])

    def test_events_are_ordered_by_time_keeping_file_order_for_ties(self):
        runner = self.load([
            {'time': 9, 'device': 'pump', 'duration': 1, 'description': 'late'},
            {'time': 5, 'device': 'tone', 'duration': 1, 'description': 'a'},
            {'time': 5, 'device': 'shock', 'duration': 1, 'description': 'b'}])
        self.assertEqual(
            [e.description for e in runner.sequence], ['a', 'b', 'late'])

    # -- mistakes are errors at load time ----------------------------------

    def test_every_problem_is_reported_together(self):
        text = self.problems([
            {'time': 1, 'device': 'nope', 'duration': 1},         # unknown device
            {'time': 2, 'device': 'tone', 'duration': 0},         # not positive
            {'time': 3, 'device': 'tone'},                        # no duration/action
            {'time': 4, 'device': 'tone', 'action': 'OFF', 'duration': 1},
            {'time': 5, 'device': 'tone', 'durtion': 1},          # typo
            {'time': 6, 'device': 'tone', 'pin': 3, 'duration': 1},
            {'time': 7, 'device': 'tone', 'mode': 'tone', 'duration': 1},
            {'time': 8, 'device': 'pump', 'duration': 1, 'freq': 100},
            {'time': 9, 'pin': 22, 'duration': 1},                # not configured
            {'time': 10, 'pin': 58, 'duration': 1},               # a sensor
            {'time': 11, 'device': 'tone', 'action': 'OFF', 'freq': 100},
            {'time': -1, 'device': 'tone', 'duration': 1},
            {'device': 'tone', 'duration': 1}])
        self.assertIn('13 problem(s)', text)
        for fragment in (
                "Unknown device 'nope'", "'duration' must be positive",
                "needs a 'duration'", "cannot have a 'duration'", 'durtion',
                "either 'device' or 'pin'", "'mode' is set by the device",
                'does not take freq', 'not in the hardware configuration',
                'is a sensor', 'takes no mode or parameters',
                'cannot be negative', "'time' must be a number"):
            self.assertIn(fragment, text)

    def test_off_without_a_previous_on_is_rejected(self):
        text = self.problems([{'time': 5, 'device': 'tone', 'action': 'OFF'}])
        self.assertIn('not turned on before', text)

    def test_off_after_a_timed_event_is_accepted(self):
        runner = self.load([
            {'time': 5, 'device': 'tone', 'duration': 2},
            {'time': 8, 'device': 'tone', 'action': 'OFF'}])
        self.assertEqual(len(runner.sequence), 2)

    def test_device_missing_from_the_active_config_says_so(self):
        config = HardwareConfig.load(
            HardwareConfig.bundled_dir() / 'fear_conditioning.json')
        text = self.problems(
            [{'time': 1, 'device': 'pump', 'duration': 1}], config=config)
        self.assertIn("Unknown device 'pump'", text)
        self.assertIn('Available: shock, tone', text)

    # -- warnings --------------------------------------------------------

    def test_warnings(self):
        runner = self.load([
            {'time': 1, 'device': 'pump', 'action': 'ON'},          # hard-stop 2000 ms
            {'time': 2, 'device': 'green_led', 'action': 'ON'},     # never turned off
            {'time': 98, 'device': 'tone', 'duration': 5},          # ends after the end
            {'time': 120, 'device': 'tone', 'duration': 1}], duration=100)
        text = '\n'.join(runner.warnings)
        self.assertIn('hard-stop of 2000 ms', text)
        self.assertIn('nothing turns it off', text)
        self.assertIn('ends at 103 s', text)
        self.assertIn('will never fire', text)

    # -- the shipped protocols ---------------------------------------------

    def test_shipped_protocols_load_without_warnings(self):
        for name in ('fear_conditioning', 'fear_recall', 'habituation',
                     'neural_tone_shock'):
            runner = ProtocolRunner()
            runner.messages = SerialMessages(default_config())
            runner.load_sequence(name)
            self.assertEqual(runner.warnings, [], name)

    def test_fear_conditioning_with_its_own_configuration(self):
        config = HardwareConfig.load(
            HardwareConfig.bundled_dir() / 'fear_conditioning.json')
        runner = ProtocolRunner()
        runner.messages = SerialMessages(config)
        runner.load_sequence('fear_conditioning')

        self.assertEqual(len(runner.sequence), 10)
        self.assertEqual(self.sent(runner)[:3], [
            (60.0, 'T 3 3000 10000\r'), (69.0, 'W 7 1 1000\r'),
            (108.0, 'T 3 3000 10000\r')])
        self.assertEqual(
            [m.decode() for m in runner.messages.setup()],
            ['R\r', 'L 3 0\r', 'D 3 0\r', 'L 7 1\r', 'D 7 2000\r'])

    # -- running -----------------------------------------------------------

    def test_run_sends_each_command_once_and_logs_it(self):
        runner = self.load([
            {'time': 0.0, 'device': 'pump', 'duration': 0.5},
            {'time': 0.1, 'device': 'shock', 'duration': 0.5}], duration=0.3)
        board, clock = FakeBoard(), SessionClock()
        clock.start()
        runner.run(board, clock)

        self.assertEqual(board.written, [b'W 5 1 500\r', b'W 7 1 500\r'])
        self.assertEqual(
            [(e['pin'], e['command']) for e in runner.event_log],
            [(5, 'W 5 1 500'), (7, 'W 7 1 500')])


if __name__ == '__main__':
    unittest.main()
