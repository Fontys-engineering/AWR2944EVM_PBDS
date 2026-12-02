"""TCP record demultiplexing and range processing for the live dashboard."""

from dataclasses import dataclass
from math import isfinite
from pathlib import Path
import socket
import struct

from radar_protocol import BYTES_PER_POINT, MAX_SANE_OBJECTS, parse_frame_payload


ADC_HEADER = struct.Struct("<4sIHHBBHI")
PLASMA_HEADER = struct.Struct("<4sHHIIIIQBBHIII")
CARTESIAN_HEADER = struct.Struct("<IH")
ADC_MAX_PAYLOAD = 8960
LIGHT_SPEED_MPS = 299_792_458


@dataclass(frozen=True)
class AdcRecord:
    frame: int
    chirp: int
    samples: int
    rx_mask: int
    chirps: int
    payload: bytes


def read_records(conn, keep_running=lambda: True, timeout=0.5):
    """Yield complete records; keep partial reads across socket timeouts."""
    previous_timeout = conn.gettimeout()
    conn.settimeout(timeout)

    def read(size, at_boundary=False):
        data = bytearray()
        while len(data) < size:
            if not keep_running():
                return None
            try:
                chunk = conn.recv(size - len(data))
            except socket.timeout:
                continue
            if not chunk:
                if at_boundary and not data:
                    return None
                raise EOFError("Radar disconnected within a stream record")
            data.extend(chunk)
        return bytes(data)

    def read_header(prefix, layout):
        tail = read(layout.size - len(prefix))
        return None if tail is None else layout.unpack(prefix + tail)

    frame_idx = 0
    try:
        while (prefix := read(4, at_boundary=True)) is not None:
            if prefix == b"ADC1":
                header = read_header(prefix, ADC_HEADER)
                if header is None:
                    return
                _, frame, chirp, samples, mask, fmt, chirps, size = header
                if (fmt != 1 or not 1 <= mask <= 15 or samples == 0 or samples % 2
                        or chirp >= chirps or not 0 < size <= ADC_MAX_PAYLOAD
                        or size != 2 * samples * mask.bit_count()):
                    raise ValueError(f"Invalid ADC1 header: {header[1:]}")
                payload = read(size)
                if payload is None:
                    return
                yield "adc", AdcRecord(frame, chirp, samples, mask, chirps, payload)
            elif prefix == b"PLSM":
                header = read_header(prefix, PLASMA_HEADER)
                if header is None:
                    return
                (_, version, header_size, total_size, seq, frame, drops, timestamp_us,
                 subframe, subframes, sections, center_khz, cycles, flags) = header
                if (version, header_size, total_size, sections) != (1, 48, 48, 0):
                    raise ValueError("Expected a 48-byte, section-free PLSM v1 test record")
                yield "plasma", {
                    "version": version, "bytes": total_size, "sequence": seq,
                    "frame": frame, "producer_drops": drops, "timestamp_us": str(timestamp_us),
                    "subframe_index": subframe, "subframes": subframes, "sections": sections,
                    "center_khz": center_khz, "dsp_cycles": cycles, "flags": flags,
                }
            else:
                header = read_header(prefix, CARTESIAN_HEADER)
                if header is None:
                    return
                count, dummy = header
                if count > MAX_SANE_OBJECTS or dummy not in (0, 2):
                    raise ValueError("Unrecognized radar stream header")
                payload = read(count * BYTES_PER_POINT)
                if payload is None:
                    return
                frame_idx += 1
                yield "frame", parse_frame_payload(payload, frame_idx=frame_idx, dummy_val=dummy)
    finally:
        conn.settimeout(previous_timeout)


@dataclass(frozen=True)
class RangeProfile:
    sample_rate_hz: float
    slope_hz_per_s: float
    frame_period_s: float
    samples: int
    rx_mask: int
    chirps: int


def _parse_profile_lines(lines, label):
    """Parse the fixed-slope, single-profile frame format used by ADC1."""
    commands = {}
    for line in lines:
        words = line.split("%", 1)[0].split("#", 1)[0].split()
        if words:
            commands.setdefault(words[0], []).append(words[1:])
    try:
        mode, = commands["dfeDataOutputMode"]
        profile, = commands["profileCfg"]
        frame, = commands["frameCfg"]
        channel, = commands["channelCfg"]
        if mode != ["1"]:
            raise ValueError("expected dfeDataOutputMode 1")
        first, last, loops = map(int, frame[:3])
        covered = set()
        for chirp in commands["chirpCfg"]:
            start, end, profile_id = map(int, chirp[:3])
            overlap = range(max(start, first), min(end, last) + 1)
            if overlap and (profile_id != int(profile[0]) or float(chirp[4]) != 0):
                raise ValueError("all active chirps must use the same profile and slope")
            covered.update(overlap)
        if not 0 <= first <= last <= 511 or len(covered) != last - first + 1:
            raise ValueError("chirpCfg does not cover the frame")
        result = RangeProfile(
            float(profile[10]) * 1e3, abs(float(profile[7])) * 1e12,
            float(frame[5]) / 1e3, int(profile[9]), int(channel[0], 0),
            (last - first + 1) * loops,
        )
        values = (result.sample_rate_hz, result.slope_hz_per_s, result.frame_period_s)
        if (not all(isfinite(v) and v > 0 for v in values)
                or not 1 <= result.rx_mask <= 15 or not 1 <= result.chirps <= 65535
                or result.samples <= 0 or result.samples % 2
                or 2 * result.samples * result.rx_mask.bit_count() > ADC_MAX_PAYLOAD):
            raise ValueError("invalid ADC frame geometry")
        return result
    except (KeyError, IndexError, ValueError) as error:
        raise ValueError(f"Invalid ADC profile {label}: {error}") from error


def read_profile(path):
    return _parse_profile_lines(Path(path).read_text(encoding="utf-8-sig").splitlines(), path)


def read_profile_text(text, label="uploaded configuration"):
    return _parse_profile_lines(text.splitlines(), label)


class RangeProcessor:
    """Send one range column per received frame, preserving gaps in frame time."""

    def __init__(self, profile):
        self.profile = profile
        self.np = None
        self.unavailable = None
        if profile is None:
            self.unavailable = "Start the visualizer with --adc-cfg <radar.cfg> to plot meters."
        else:
            try:
                import numpy
            except ImportError:
                self.unavailable = "Install NumPy to enable range processing."
            else:
                self.np = numpy
                self.window = numpy.hanning(profile.samples) if profile.samples > 2 else numpy.ones(2)
                self.norm = 2 / (self.window.sum() * 32768)
                self.max_range = LIGHT_SPEED_MPS * profile.sample_rate_hz / (4 * profile.slope_hz_per_s)
        self.series = 0
        self.reset()

    def reset(self):
        self.series += 1
        self.frame = None
        self.frame_offset = 0
        self.last_chirp = -1
        self.missing = 0
        self.received = 0
        self.pending = []
        self.peak = None
        self.geometry = None
        self.error = self.unavailable

    def _accumulate(self):
        if not self.pending:
            return
        np = self.np
        _, samples, mask = self.geometry
        signals = np.frombuffer(b"".join(self.pending), dtype="<i2").reshape(
            -1, mask.bit_count(), samples)
        windowed = (signals - signals.mean(axis=-1, keepdims=True)) * self.window
        fft = np.fft.rfft(windowed, axis=-1)
        fft[..., (0, -1)] *= 0.5  # DC and Nyquist have no conjugate partner.
        power = ((np.abs(fft) * self.norm) ** 2).mean(axis=1).max(axis=0)
        self.peak = power if self.peak is None else np.maximum(self.peak, power)
        self.pending.clear()

    def _column(self):
        self._accumulate()
        column = {"series": self.series, "frame": self.frame,
                  "received_chirps": self.received, "chirps": self.geometry[0],
                  "missing_chirps": self.missing}
        if self.error:
            column["error"] = self.error
        else:
            dbfs = 10 * self.np.log10(self.np.maximum(self.peak, 1e-12))
            column.update(time_s=self.frame_offset * self.profile.frame_period_s,
                          period_s=self.profile.frame_period_s, max_range_m=self.max_range,
                          range_step_m=self.max_range * 2 / self.profile.samples,
                          dbfs=dbfs.round(2).tolist())
        self.peak = None
        self.received = 0
        return column

    def push(self, record):
        columns = []
        geometry = (record.chirps, record.samples, record.rx_mask)
        if self.geometry is not None and geometry != self.geometry:
            self.reset()
        if self.frame is not None:
            difference = (record.frame - self.frame) & 0xFFFFFFFF
            if difference >= 0x80000000:
                self.reset()
            elif difference:
                self.missing += record.chirps - self.last_chirp - 1
                if self.received:
                    columns.append(self._column())
                self.missing += (difference - 1) * record.chirps
                self.frame_offset += difference
                self.last_chirp = -1
        if self.geometry is None:
            self.geometry = geometry
            p = self.profile
            # Firmware may stream fewer RX channels than radar processing uses.
            # FFT reshaping already uses the mask carried in the ADC1 record.
            if p is not None and (record.chirps != p.chirps or record.samples != p.samples
                    or not record.rx_mask or record.rx_mask & ~p.rx_mask):
                self.error = ("ADC1/profile mismatch: stream "
                    f"samples={record.samples}, chirps={record.chirps}, RX=0x{record.rx_mask:X}; "
                    f"profile samples={p.samples}, chirps={p.chirps}, RX=0x{p.rx_mask:X} "
                    "(stream RX must be a nonempty subset).")
        self.frame = record.frame
        if record.chirp <= self.last_chirp:
            return columns
        self.missing += record.chirp - self.last_chirp - 1
        self.last_chirp = record.chirp
        self.received += 1
        if self.error is None:
            self.pending.append(record.payload)
            if len(self.pending) >= 32:
                self._accumulate()
        if record.chirp == record.chirps - 1:
            columns.append(self._column())
        return columns
