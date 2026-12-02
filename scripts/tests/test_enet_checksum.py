"""Run the actual SDK checksum metadata function against valid wire packets."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SDK_SOURCE = ROOT / "Dependencies/mcu_plus_sdk_awr294x_10_02_00_04/source/networking/enet/core/lwipif/src/lwip2lwipif.c"


def production_function():
    source = SDK_SOURCE.read_text()
    start = source.index("uint32_t LWIPIF_LWIP_getChkSumInfo(struct pbuf *p)")
    opening = source.index("{", start)
    depth = 1
    end = opening + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


class EnetChecksumTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        folder = pathlib.Path(cls.directory.name)
        (folder / "production_checksum_function.inc").write_text(production_function())
        cls.prefix = []
        cls.compiler = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        if not cls.compiler:
            if not shutil.which("wsl"):
                raise RuntimeError("A host C compiler or WSL with cc is required")
            cls.prefix = ["wsl", "--exec"]
            cls.compiler = "cc"
        def path(value):
            if not cls.prefix:
                return str(value)
            return subprocess.check_output(
                [*cls.prefix, "wslpath", "-a", str(value)], text=True).strip()
        cls.executables = {}
        for software in (0, 1):
            executable = path(folder / ("checksum_" + str(software)))
            subprocess.run([*cls.prefix, cls.compiler, "-std=c99", "-Wall", "-Wextra",
                            "-Wno-address-of-packed-member", "-Werror",
                            "-DCHECKSUM_GEN_TCP=" + str(software),
                            "-DCHECKSUM_GEN_UDP=" + str(software),
                            "-DLWIP_CHECKSUM_CTRL_PER_NETIF=0", "-I", path(folder),
                            path(ROOT / "scripts/tests/enet_checksum_fixture.c"),
                            "-o", executable], check=True)
            cls.executables[software] = executable

    def run_packet(self, software, protocol, checksum):
        result = subprocess.run([*self.prefix, self.executables[software], protocol, checksum],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_valid_zero_tcp_software_checksum_is_preserved(self):
        self.run_packet(1, "tcp", "zero")

    def test_valid_zero_udp_software_checksum_is_preserved(self):
        self.run_packet(1, "udp", "zero")

    def test_nonzero_software_checksums_are_preserved(self):
        for protocol in ("tcp", "udp"):
            with self.subTest(protocol=protocol):
                self.run_packet(1, protocol, "nonzero")

    def test_hardware_generation_still_produces_metadata(self):
        for protocol in ("tcp", "udp"):
            with self.subTest(protocol=protocol):
                self.run_packet(0, protocol, "zero")

    def test_existing_nonzero_checksums_are_preserved_without_software_generation(self):
        for protocol in ("tcp", "udp"):
            with self.subTest(protocol=protocol):
                self.run_packet(0, protocol, "nonzero")


if __name__ == "__main__":
    unittest.main()
