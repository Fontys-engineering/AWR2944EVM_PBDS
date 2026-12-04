import contextlib
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import radar_cli


class FakePort:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.received = bytearray()
        self.writes = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def reset_input_buffer(self):
        self.received.clear()

    def write(self, data):
        self.writes.append(data)
        if data.endswith(b"\n"):
            self.received.extend(next(self.replies))
        return len(data)

    @property
    def in_waiting(self):
        return min(3, len(self.received))  # Replies and prompts can arrive in pieces.

    def read(self, size):
        result = bytes(self.received[:size])
        del self.received[:size]
        return result


class RadarCliTests(unittest.TestCase):
    def run_config(self, port, *options):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "capture test.cfg"
            config.write_text("% capture\nsensorStop\nflushCfg % reset\nsensorStart\n",
                              encoding="utf-8-sig")
            output = io.StringIO()
            driver = SimpleNamespace(Serial=lambda **_: port, SerialException=OSError)
            with patch.dict(sys.modules, {"serial": driver}), contextlib.redirect_stdout(output), \
                    contextlib.redirect_stderr(output):
                result = radar_cli.main(["-p", "COM6", "-f", str(config), "-d", "0", *options])
            return result, output.getvalue()

    def test_paced_file_load_holds_sensor_start(self):
        port = FakePort([b"mmwDemo:/>sensorStop\r\nstatus \xff\x00\r\nDone\r\n", b"Done\r\n"])
        code, output = self.run_config(port, "--no-start")
        self.assertEqual(code, 0, output)
        self.assertIn(r"status \xff\x00", output)
        self.assertEqual(b"".join(port.writes), b"sensorStop\nflushCfg\n")
        self.assertTrue(all(len(item) == 1 for item in port.writes))

    def test_stops_on_board_error_unless_keep_going_is_set(self):
        for keep_going in (False, True):
            with self.subTest(keep_going=keep_going):
                port = FakePort([b"Error -1\r\n", b"Done\r\n", b"Done\r\n"])
                code, output = self.run_config(port, "-c", "0", *(["-k"] if keep_going else []))
                self.assertEqual(code, 1, output)
                expected = [b"sensorStop\n", b"flushCfg\n", b"sensorStart\n"] if keep_going else [b"sensorStop\n"]
                self.assertEqual(port.writes, expected)

    def test_timeout_does_not_send_the_next_command(self):
        port = FakePort([b"Do"])
        code, output = self.run_config(port, "-c", "0", "-t", "0.01", "-k")
        self.assertEqual(code, 1, output)
        self.assertIn("timeout", output.lower())
        self.assertEqual(port.writes, [b"sensorStop\n"])
