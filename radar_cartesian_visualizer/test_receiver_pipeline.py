"""Exercise the real TCP parser while downstream work is deliberately stalled."""
import json
import socket
import threading
import time
import unittest

from live_stream import RangeProcessor
from radar_visualizer import RadarDataHub, RadarTcpWorker
from test_live_stream import adc_record


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


class ReceiverPipelineTests(unittest.TestCase):
    def start_worker(self, queue_size=4):
        hub = RadarDataHub()
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1', 0))
            port = reserve.getsockname()[1]
        worker = RadarTcpWorker(hub, '127.0.0.1', port)
        worker.processing_queue_size = queue_size
        worker.start()
        self.addCleanup(self.stop_worker, hub, worker)
        return hub, worker, port

    def stop_worker(self, hub, worker):
        hub.running = False
        worker.join(3)
        self.assertFalse(worker.is_alive())
        if hasattr(worker, 'processing_thread'):
            self.assertFalse(worker.processing_thread.is_alive())

    def connect(self, port):
        clients = []
        def attempt():
            try:
                clients.append(socket.create_connection(('127.0.0.1', port), 0.1))
                return True
            except OSError:
                return False
        self.assertTrue(wait_for(attempt))
        self.addCleanup(clients[0].close)
        return clients[0]

    def stats(self, hub):
        return hub.get_status_dict()['live_receiver']

    def test_slow_browser_does_not_block_socket_and_overload_is_counted(self):
        hub, worker, port = self.start_worker(queue_size=2)
        blocked, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        class Browser:
            def _send_text(self, message):
                blocked.set()
                release.wait(5)
        hub.ws_clients.add(Browser())
        client = self.connect(port)
        client.sendall(adc_record(1, 47))
        self.assertTrue(blocked.wait(2))
        client.sendall(b''.join(adc_record(frame, 47) for frame in range(2, 22)))
        client.shutdown(socket.SHUT_WR)
        self.assertTrue(wait_for(lambda: worker.connected_peer is None),
                        'TCP receiver remained blocked by browser callback')
        self.assertTrue(wait_for(lambda: self.stats(hub)['received_records'] == 21))
        status = self.stats(hub)
        self.assertEqual(status['queued_records'], 2)
        self.assertEqual(status['processing_dropped_records'], 18)
        self.assertEqual(status['drop_policy'], 'drop_newest_complete_record')
        self.assertTrue(worker.is_alive())

    def test_slow_fft_does_not_block_receiver(self):
        hub, worker, port = self.start_worker(queue_size=2)
        blocked, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        class SlowProcessor(RangeProcessor):
            def push(self, record):
                blocked.set()
                release.wait(5)
                return super().push(record)
        worker.range_processor = SlowProcessor(None)
        client = self.connect(port)
        client.sendall(adc_record(1, 47))
        self.assertTrue(blocked.wait(2))
        client.sendall(b''.join(adc_record(frame, 47) for frame in range(2, 12)))
        self.assertTrue(wait_for(lambda: self.stats(hub)['received_records'] == 11))
        self.assertEqual(self.stats(hub)['processing_dropped_records'], 8)

    def test_fragmented_records_survive_timeout_and_keep_order(self):
        hub, worker, port = self.start_worker()
        received = []
        class Browser:
            def _send_text(self, message):
                received.append(json.loads(message)['data']['frame'])
        hub.ws_clients.add(Browser())
        client = self.connect(port)
        first = adc_record(5, 47)
        client.sendall(first[:25])
        time.sleep(0.6)  # Deliberately span read_records' socket timeout.
        self.assertEqual(self.stats(hub)['received_records'], 0)
        client.sendall(first[25:] + adc_record(6, 47) + adc_record(7, 47))
        self.assertTrue(wait_for(lambda: len(received) == 3))
        self.assertEqual(received, [5, 6, 7])
        self.assertEqual(self.stats(hub)['processing_dropped_records'], 0)

    def test_reconnect_discards_old_queue_and_inflight_output_and_resets_range(self):
        hub, worker, port = self.start_worker()
        blocked, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        class SlowProcessor(RangeProcessor):
            def push(self, record):
                if record.frame == 90:
                    blocked.set()
                    release.wait(5)
                return super().push(record)
        worker.range_processor = SlowProcessor(None)
        client = self.connect(port)
        client.sendall(adc_record(90, 0))
        self.assertTrue(blocked.wait(2))
        client.sendall(adc_record(90, 1))
        self.assertTrue(wait_for(lambda: self.stats(hub)['received_records'] == 2))
        client.close()
        self.assertTrue(wait_for(lambda: worker.connected_peer is None))
        replacement = self.connect(port)
        replacement.sendall(adc_record(91, 47))
        self.assertTrue(wait_for(lambda: self.stats(hub)['received_records'] == 3))
        release.set()
        self.assertTrue(wait_for(lambda: hub.live_telemetry is not None))
        column = json.loads(hub.live_telemetry)['data']
        self.assertEqual(column['frame'], 91)
        self.assertEqual(column['received_chirps'], 1)
        self.assertEqual(column['missing_chirps'], 47)
        self.assertEqual(self.stats(hub)['transition_discarded_records'], 1)

    def test_truncated_connection_does_not_contribute_bytes_to_reconnect(self):
        hub, worker, port = self.start_worker()
        client = self.connect(port)
        client.sendall(adc_record(20, 0)[:25])
        client.close()
        self.assertTrue(wait_for(lambda: worker.connected_peer is None))
        replacement = self.connect(port)
        replacement.sendall(adc_record(21, 47))
        self.assertTrue(wait_for(lambda: hub.live_telemetry is not None))
        self.assertEqual(json.loads(hub.live_telemetry)['data']['frame'], 21)
        self.assertEqual(self.stats(hub)['received_records'], 1)

    def test_stop_with_partial_record_closes_receiver_and_processing_threads(self):
        hub, worker, port = self.start_worker()
        client = self.connect(port)
        client.sendall(adc_record(20, 0)[:25])
        self.assertTrue(wait_for(lambda: worker.connected_peer is not None))
        hub.running = False
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertFalse(worker.processing_thread.is_alive())
        self.assertIsNone(worker.connected_peer)
        self.assertEqual(self.stats(hub)['received_records'], 0)

    def test_leaving_live_mode_discards_stale_fft_and_queued_records(self):
        hub, worker, port = self.start_worker()
        blocked, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        class SlowProcessor(RangeProcessor):
            def push(self, record):
                blocked.set()
                release.wait(5)
                return super().push(record)
        worker.range_processor = SlowProcessor(None)
        client = self.connect(port)
        client.sendall(adc_record(20, 47))
        self.assertTrue(blocked.wait(2))
        client.sendall(adc_record(21, 47))
        self.assertTrue(wait_for(lambda: self.stats(hub)['received_records'] == 2))
        hub.mode = 'sim'
        self.assertTrue(wait_for(lambda: self.stats(hub)['queued_records'] == 0))
        release.set()
        self.assertTrue(wait_for(lambda: self.stats(hub)['processed_records'] == 1))
        self.assertIsNone(hub.live_telemetry)
        self.assertIsNone(worker.connected_peer)


if __name__ == '__main__':
    unittest.main()
