"""Compile and exercise the real portable ADC sender progress helper."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]


class AdcSenderProgressTests(unittest.TestCase):
    def test_partial_writes_backpressure_timeout_and_reconnect(self):
        source = ROOT / "scripts/tests/adc_sender_progress_test.c"
        includes = ROOT / "Radar_Program_mss/utils"
        compiler = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
        flags = ["-std=c99", "-Wall", "-Wextra", "-Werror"]
        if compiler:
            with tempfile.TemporaryDirectory() as directory:
                executable = str(pathlib.Path(directory) / "adc_sender_test.exe")
                subprocess.run([compiler, *flags, "-I", str(includes), str(source),
                                "-o", executable], check=True)
                subprocess.run([executable], check=True)
        elif shutil.which("wsl"):
            def linux_path(path):
                return subprocess.check_output(
                    ["wsl", "--exec", "wslpath", "-a", str(path)], text=True).strip()
            executable = "/tmp/adc_sender_test_" + uuid.uuid4().hex
            try:
                subprocess.run(["wsl", "--exec", "cc", *flags, "-I",
                                linux_path(includes), linux_path(source), "-o", executable],
                               check=True)
                subprocess.run(["wsl", "--exec", executable], check=True)
            finally:
                subprocess.run(["wsl", "--exec", "rm", "-f", executable], check=True)
        else:
            self.fail("A host C compiler or WSL with cc is required")


if __name__ == "__main__":
    unittest.main()
