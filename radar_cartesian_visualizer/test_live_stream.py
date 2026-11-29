import math
from pathlib import Path
import socket
import struct
import threading
import time
import unittest

import live_stream


def adc_record(frame, chirp, samples=None):
    if samples is None:
        samples = [0] * 144
    payload = struct.pack("<576h", *(samples * 4))
    return struct.pack("<4sIHHBBHI", b"ADC1", frame, chirp, 144, 15, 1, 48,
                       len(payload)) + payload


class LiveStreamTests(unittest.TestCase):
    def test_split_and_coalesced_records_change_format_without_reconnect(self):
        cart = struct.pack("<IH4f", 1, 2, 1, 2, 3, 4)
        plasma = struct.pack("<4sHHIIIIQBBHIII", b"PLSM", 1, 48, 48, 9, 10,
                             3, 500, 0, 1, 0, 79000000, 12345, 1)
        tx, rx = socket.socketpair()
        with tx, rx:
            tx.sendall(cart[:2])

            def send_rest():
                time.sleep(0.03)
                tx.sendall(cart[2:] + plasma + adc_record(12, 47))
                tx.shutdown(socket.SHUT_WR)

            sender = threading.Thread(target=send_rest)
            sender.start()
            try:
                records = list(live_stream.read_records(rx, timeout=0.01))
            finally:
                sender.join()
        (kind_a, point), (kind_b, header), (kind_c, adc) = records
        self.assertEqual(kind_a, "frame")
        self.assertEqual(point["points"][0]["z"], 3)
        self.assertEqual((kind_b, header["sequence"], header["producer_drops"],
                          header["sections"]), ("plasma", 9, 3, 0))
        self.assertEqual((kind_c, adc.frame, adc.chirp, len(adc.payload)),
                         ("adc", 12, 47, 1152))

    def test_plasma_record_sections_are_decoded(self):
        # same layout as PlasmaProc_appendSections() (Radar_common/plasma_types.h)
        boundary = struct.pack("<HHI6fHH", 1, 0, 36, 1.02, 0, 0, 7.5, 0, 0, 27, 0)
        peaks = struct.pack("<HHI2f", 5, 0, 52, 50.0, 12.0)
        for range_m, level, peak_bin in ((0.55, 90.0, 14), (1.02, 57.5, 27), (1.50, 95.0, 40)):
            peaks += struct.pack("<2f2H", range_m, level, peak_bin, 1)
        levels = [5000, 9000, 5750]  # 3 bins, padded to 4 B
        profile = struct.pack("<HHIHHf3H", 2, 0, 24, 26, 3, 0.0375, *levels) + b"\0\0"
        body = boundary + peaks + profile
        header = struct.pack("<4sHHIIIIQBBHIII", b"PLSM", 1, 48, 48 + len(body), 1, 2,
                             0, 3, 0, 1, 3, 79000000, 0, 0b10100001)
        tx, rx = socket.socketpair()
        with tx, rx:
            tx.sendall(header + body)
            tx.shutdown(socket.SHUT_WR)
            (kind, rec), = list(live_stream.read_records(rx, timeout=0.01))
        self.assertEqual(kind, "plasma")
        self.assertEqual(rec["flag_names"], ["valid", "steered", "geom_set"])
        self.assertEqual(rec["boundary"]["bin"], 27)
        self.assertAlmostEqual(rec["boundary"]["excess_db"], 7.5, places=5)
        self.assertEqual(rec["peaks"]["wall"]["bin"], 40)
        self.assertAlmostEqual(rec["peaks"]["steer_deg"], 12.0)
        self.assertEqual(rec["range_profile"]["db"], [50.0, 90.0, 57.5])
        self.assertAlmostEqual(rec["range_profile"]["range_m"][1], 27 * 0.0375, places=5)

    def test_incomplete_adc_record_is_not_delivered(self):
        tx, rx = socket.socketpair()
        with tx, rx:
            tx.sendall(adc_record(4, 0)[:-1])
            tx.shutdown(socket.SHUT_WR)
            with self.assertRaises(EOFError):
                list(live_stream.read_records(rx))

    def test_rejects_inconsistent_adc_payload_size_without_waiting(self):
        tx, rx = socket.socketpair()
        with tx, rx:
            tx.sendall(struct.pack("<4sIHHBBHI", b"ADC1", 1, 0, 144, 15, 1, 48, 12))
            with self.assertRaises(ValueError):
                next(live_stream.read_records(rx))

    def test_range_peak_and_missing_frame_keep_radar_time(self):
        profile = live_stream.read_profile(
            Path(__file__).resolve().parent.parent.parent / "FREAK/DIFFER_campaign/cfg/plasma_capture.cfg")
        processor = live_stream.RangeProcessor(profile)
        tone = [round(8000 * math.sin(2 * math.pi * 29 * n / 144)) for n in range(144)]
        tx, rx = socket.socketpair()
        with tx, rx:
            tx.sendall(adc_record(1, 47, tone) + adc_record(3, 47, tone))
            tx.shutdown(socket.SHUT_WR)
            columns = [column for _, adc in live_stream.read_records(rx)
                       for column in processor.push(adc)]
        first, third = columns
        i = max(range(len(first["dbfs"])), key=first["dbfs"].__getitem__)
        self.assertAlmostEqual(i * first["range_step_m"], 1.19, delta=0.03)
        self.assertAlmostEqual(first["dbfs"][i], -12.25, delta=0.2)
        self.assertAlmostEqual(first["max_range_m"], 2.957, places=3)
        self.assertEqual(first["received_chirps"], 1)
        self.assertEqual(third["missing_chirps"], 142)  # 47 + 48 + 47
        self.assertAlmostEqual(third["time_s"], 0.066666)

    def test_incomplete_frame_is_flushed_before_next_frame(self):
        profile = live_stream.read_profile(
            Path(__file__).resolve().parent.parent.parent / "FREAK/DIFFER_campaign/cfg/plasma_capture.cfg")
        processor = live_stream.RangeProcessor(profile)
        tx, rx = socket.socketpair()
        with tx, rx:
            tx.sendall(adc_record(300, 0) + adc_record(301, 47))
            tx.shutdown(socket.SHUT_WR)
            columns = [column for _, adc in live_stream.read_records(rx)
                       for column in processor.push(adc)]
        self.assertEqual([c["frame"] for c in columns], [300, 301])
        self.assertEqual([c["received_chirps"] for c in columns], [1, 1])


if __name__ == "__main__":
    unittest.main()
