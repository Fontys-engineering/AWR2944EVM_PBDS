"""Check live profile selection without opening network listeners or the browser."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import radar_visualizer
from live_stream import read_profile, read_profile_text


REFERENCE_CFG = Path(__file__).resolve().parent.parent.parent / 'FREAK/DIFFER_campaign/cfg/plasma_capture.cfg'


class LiveStartupTests(unittest.TestCase):
    def launch(self, *arguments):
        output = StringIO()
        with ExitStack() as stack:
            stack.enter_context(redirect_stdout(output))
            stack.enter_context(patch('sys.argv', ['radar_visualizer.py', '--no-browser', *arguments]))
            worker = stack.enter_context(patch.object(radar_visualizer, 'RadarTcpWorker'))
            for name in ('RadarSimulatorWorker', 'PcapReplayWorker', 'CsvReplayWorker',
                         'SinglePortVisualizerServer'):
                stack.enter_context(patch.object(radar_visualizer, name))
            stack.enter_context(patch.object(radar_visualizer.time, 'sleep', side_effect=KeyboardInterrupt))
            radar_visualizer.main()
        return worker.call_args.kwargs['adc_profile'], output.getvalue()

    def test_default_live_profile_works_outside_repository(self):
        previous = os.getcwd()
        with tempfile.TemporaryDirectory() as directory:
            try:
                os.chdir(directory)
                profile, output = self.launch('--mode', 'live')
            finally:
                os.chdir(previous)
        self.assertEqual(profile, read_profile(REFERENCE_CFG))
        self.assertIn(str(REFERENCE_CFG), output)
        self.assertIn('project reference profile', output)

    def test_explicit_profile_overrides_reference_rf_slope(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = Path(directory) / 'different-rf.cfg'
            cfg.write_text(REFERENCE_CFG.read_text().replace(
                'profileCfg 0 77 117 2.5 40 0 0 100 ',
                'profileCfg 0 77 117 2.5 40 0 0 50 '))
            profile, output = self.launch('--mode', 'live', '--adc-cfg', str(cfg))
            self.assertEqual(profile.slope_hz_per_s, 50e12)
            self.assertIn(str(cfg), output)
            self.assertNotIn('project reference profile', output)

    def test_missing_explicit_profile_fails_with_actionable_path(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = Path(directory) / 'missing.cfg'
            error = StringIO()
            with redirect_stderr(error), self.assertRaises(SystemExit) as caught:
                self.launch('--mode', 'live', '--adc-cfg', str(cfg))
            self.assertEqual(caught.exception.code, 2)
            self.assertIn(str(cfg), error.getvalue())

    def test_uploaded_profile_text_uses_the_same_parser(self):
        text = REFERENCE_CFG.read_text()
        self.assertEqual(read_profile_text(text, "uploaded.cfg"), read_profile(REFERENCE_CFG))


if __name__ == '__main__':
    unittest.main()
