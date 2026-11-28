#!/usr/bin/env python3
"""
Unit and Integration Test Suite for TI mmWave Radar Cartesian Visualizer
========================================================================
Tests:
- Binary protocol packing/unpacking
- IEEE-754 validation and boundary sanity checks
- Stream resynchronization on corrupted data
- Spatial Euclidean clustering & bounding box calculation
- Simulator physics engine and Cartesian frame generation
- PCAPNG packet stream extraction
- CSV replay reader and logging
- WebSocket RFC 6455 encoding and masked decoding
- Live TCP streaming & Web server endpoints integration
- Headless Node.js UI contract verification
"""

import unittest
import struct
import math
import socket
import threading
import time
import json
import os
import subprocess
import sys

import radar_protocol
from radar_protocol import (
    validate_point, compute_spherical, parse_point, cluster_points,
    parse_frame_payload, create_binary_frame, resync_stream,
    RadarSimulator, PcapngStreamExtractor, CsvReplayReader,
    HEADER_SIZE, BYTES_PER_POINT
)
import radar_visualizer
from radar_visualizer import RadarDataHub, RadarTcpWorker, SinglePortVisualizerServer, encode_ws_frame, decode_ws_frame


class TestRadarProtocol(unittest.TestCase):
    def test_cartesian_stream_retains_delayed_payload_and_coalesced_records(self):
        first = create_binary_frame([(1.25, 2.5, -0.5, 0.25)], dummy_val=2)
        second = create_binary_frame([(3.0, 4.0, 0.0, -1.0)], dummy_val=2)
        sender, receiver = socket.socketpair()
        with sender, receiver:
            def send_fragments():
                sender.sendall(first[:8])
                time.sleep(0.65)
                sender.sendall(first[8:] + second)
                sender.shutdown(socket.SHUT_WR)

            thread = threading.Thread(target=send_fragments, daemon=True)
            thread.start()
            receiver.settimeout(3)
            one = radar_protocol.receive_cartesian_frame(receiver, 1)
            two = radar_protocol.receive_cartesian_frame(receiver, 2)
            self.assertAlmostEqual(one['points'][0]['x'], 1.25)
            self.assertAlmostEqual(two['points'][0]['vel'], -1.0)
            self.assertEqual(receiver.gettimeout(), 3)
            self.assertIsNone(radar_protocol.receive_cartesian_frame(receiver))
            thread.join(timeout=2)

    def test_cartesian_stream_discards_truncated_connection(self):
        sender, receiver = socket.socketpair()
        with sender, receiver:
            sender.sendall(create_binary_frame([(1, 2, 3, 4)], dummy_val=2)[:10])
            sender.shutdown(socket.SHUT_WR)
            with self.assertRaises(EOFError):
                radar_protocol.receive_cartesian_frame(receiver)

    def test_cartesian_stream_supports_full_tdm_capacity(self):
        sender, receiver = socket.socketpair()
        with sender, receiver:
            sender.sendall(create_binary_frame([(1, 2, 3, 4)] * 500, dummy_val=2))
            frame = radar_protocol.receive_cartesian_frame(receiver)
            self.assertEqual(len(frame['points']), 500)

    def test_cartesian_stream_rejects_diagnostic_mode(self):
        sender, receiver = socket.socketpair()
        with sender, receiver:
            sender.sendall(b'PLSM\x01\x00')
            with self.assertRaisesRegex(ValueError, 'enetTestMode 0'):
                radar_protocol.receive_cartesian_frame(receiver)

    def test_compute_spherical(self):
        # Target straight ahead at 10m
        r, az, el = compute_spherical(0.0, 10.0, 0.0)
        self.assertAlmostEqual(r, 10.0, places=4)
        self.assertAlmostEqual(az, 0.0, places=2)
        self.assertAlmostEqual(el, 0.0, places=2)

        # Target at x=10m, y=10m (45 deg azimuth)
        r, az, el = compute_spherical(10.0, 10.0, 0.0)
        self.assertAlmostEqual(r, math.sqrt(200), places=3)
        self.assertAlmostEqual(az, 45.0, places=2)

        # Target elevated: z=10m, y=10m
        r, az, el = compute_spherical(0.0, 10.0, 10.0)
        self.assertAlmostEqual(el, 45.0, places=2)

    def test_validate_point_valid(self):
        valid, issues = validate_point(1.5, 12.0, 0.5, -5.2, 12.1, 7.1, 2.4)
        self.assertTrue(valid)
        self.assertEqual(len(issues), 0)

    def test_validate_point_nan_inf(self):
        valid, issues = validate_point(float('nan'), 10.0, 0.0, 0.0, 10.0, 0.0, 0.0)
        self.assertFalse(valid)
        self.assertTrue(any("x=NaN" in s for s in issues))

        valid, issues = validate_point(0.0, float('inf'), 0.0, 0.0, 10.0, 0.0, 0.0)
        self.assertFalse(valid)
        self.assertTrue(any("y=Inf" in s for s in issues))

    def test_validate_point_boundaries(self):
        # Behind radar (y < 0)
        valid, issues = validate_point(1.0, -2.0, 0.0, 0.0, 2.2, 150.0, 0.0)
        self.assertFalse(valid)
        self.assertTrue(any("behind radar" in s for s in issues))

        # Range below min (< 0.05m)
        valid, issues = validate_point(0.01, 0.01, 0.0, 0.0, 0.014, 45.0, 0.0)
        self.assertFalse(valid)
        self.assertTrue(any("min" in s for s in issues))

        # Azimuth over FOV (> 90 deg)
        valid, issues = validate_point(15.0, 0.5, 0.0, 0.0, 15.0, 88.0, 0.0)
        valid2, issues2 = validate_point(15.0, -1.0, 0.0, 0.0, 15.0, 93.8, 0.0)
        self.assertFalse(valid2)
        self.assertTrue(any("FOV" in s for s in issues2))

    def test_clustering(self):
        pts = [
            {'id': 0, 'x': 2.0, 'y': 15.0, 'z': 0.5, 'vel': -10.0, 'is_valid': True, 'range': 15.1},
            {'id': 1, 'x': 2.2, 'y': 15.4, 'z': 0.6, 'vel': -10.1, 'is_valid': True, 'range': 15.5},
            {'id': 2, 'x': 2.1, 'y': 16.0, 'z': 0.7, 'vel': -9.9, 'is_valid': True, 'range': 16.1},
            {'id': 3, 'x': -10.0, 'y': 45.0, 'z': 0.0, 'vel': 0.0, 'is_valid': True, 'range': 46.0}
        ]
        clusters = cluster_points(pts, eps=1.5, min_samples=2)
        self.assertEqual(len(clusters), 1)
        c = clusters[0]
        self.assertEqual(c['point_count'], 3)
        self.assertAlmostEqual(c['centroid']['x'], 2.1, places=1)
        self.assertAlmostEqual(c['avg_velocity'], -10.0, places=1)

    def test_binary_frame_packing_unpacking(self):
        raw_tuples = [
            (1.23, 14.56, -0.78, 12.34),
            (-3.45, 25.67, 1.89, -6.78)
        ]
        bin_data = create_binary_frame(raw_tuples, dummy_val=0)
        self.assertEqual(len(bin_data), HEADER_SIZE + 2 * BYTES_PER_POINT)

        frame = parse_frame_payload(bin_data[HEADER_SIZE:], frame_idx=42, dummy_val=0)
        self.assertEqual(frame['frame_idx'], 42)
        self.assertEqual(len(frame['points']), 2)
        self.assertAlmostEqual(frame['points'][0]['x'], 1.23, places=2)
        self.assertAlmostEqual(frame['points'][0]['vel'], 12.34, places=2)
        self.assertAlmostEqual(frame['points'][1]['x'], -3.45, places=2)
        self.assertAlmostEqual(frame['points'][1]['vel'], -6.78, places=2)

    def test_resync_stream(self):
        # Create a socket pair to test byte-by-byte scanning
        srv = socket.socket()
        srv.bind(('127.0.0.1', 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        client = socket.socket()
        client.connect(('127.0.0.1', port))
        conn, _ = srv.accept()

        try:
            corrupted = b'\xff\xaa\xbb\xcc\xdd\xee\x11'
            valid_hdr = struct.pack('<IH', 5, 0)
            client.sendall(corrupted + valid_hdr)

            resynced_hdr, skipped = resync_stream(conn, b'')
            self.assertEqual(resynced_hdr, valid_hdr)
            self.assertEqual(skipped, len(corrupted))
        finally:
            client.close()
            conn.close()
            srv.close()

    def test_simulator_physics(self):
        sim = RadarSimulator(fps=30.0)
        f1 = sim.generate_frame()
        f2 = sim.generate_frame()

        self.assertGreater(len(f1['points']), 5)
        self.assertEqual(f2['frame_idx'], f1['frame_idx'] + 1)
        self.assertIn('analytics', f1)
        self.assertGreater(f1['analytics']['valid_ratio'], 80.0)


class TestPcapAndCsvReplay(unittest.TestCase):
    def test_pcapng_extraction(self):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        pcap_path = os.path.join(base_dir, 'ethernetTestData.pcapng')
        if not os.path.exists(pcap_path):
            pcap_path = os.path.join(base_dir, 'ETHERNET+CARTESEANS.pcapng')

        if os.path.exists(pcap_path):
            ext = PcapngStreamExtractor(pcap_path)
            frames = ext.extract_frames()
            self.assertGreater(len(frames), 5)
            self.assertTrue(any(len(f['points']) > 0 for f in frames))

    def test_csv_replay_reader(self):
        # Write dummy CSV
        tmp_csv = 'test_tmp_points.csv'
        try:
            with open(tmp_csv, 'w', encoding='utf-8') as f:
                f.write("timestamp,frame_idx,obj_idx,x_m,y_m,z_m,velocity_mps,range_m,azimuth_deg,elevation_deg,is_valid,issues\n")
                f.write("2026-10-17T12:00:00,1,0,2.5,18.0,0.5,-12.0,18.18,7.9,1.57,True,\n")
                f.write("2026-10-17T12:00:00,1,1,-1.0,12.0,0.2,4.0,12.04,-4.76,0.95,True,\n")
                f.write("2026-10-17T12:00:01,2,0,2.3,16.8,0.5,-12.0,16.96,7.79,1.69,True,\n")

            reader = CsvReplayReader(tmp_csv)
            frames = reader.load_frames()
            self.assertEqual(len(frames), 2)
            self.assertEqual(len(frames[0]['points']), 2)
            self.assertEqual(len(frames[1]['points']), 1)
            self.assertAlmostEqual(frames[0]['points'][0]['x'], 2.5, places=2)
        finally:
            if os.path.exists(tmp_csv):
                os.remove(tmp_csv)


class TestWebSocketFraming(unittest.TestCase):
    def test_unmasked_text_encoding(self):
        payload = b'{"status": "ok"}'
        frame = encode_ws_frame(payload, opcode=1)
        self.assertEqual(frame[0], 0x81)
        self.assertEqual(frame[1], len(payload))
        self.assertEqual(frame[2:], payload)

    def test_masked_frame_decoding(self):
        payload = b"Hello Radar"
        mask = b"\x12\x34\x56\x78"
        masked_payload = bytearray(len(payload))
        for i in range(len(payload)):
            masked_payload[i] = payload[i] ^ mask[i % 4]

        data = bytearray([0x81, 0x80 | len(payload)]) + mask + masked_payload
        decoded, consumed = decode_ws_frame(data)
        self.assertIsNotNone(decoded)
        opcode, text = decoded
        self.assertEqual(opcode, 1)
        self.assertEqual(text, payload)
        self.assertEqual(consumed, len(data))

    def test_large_frame_encoding(self):
        payload = b'X' * 500
        frame = encode_ws_frame(payload, opcode=1)
        self.assertEqual(frame[1], 126)
        length = struct.unpack('!H', frame[2:4])[0]
        self.assertEqual(length, 500)


class TestLiveIntegration(unittest.TestCase):
    def test_tcp_receiver_and_data_hub(self):
        hub = RadarDataHub(mode='live')
        worker = RadarTcpWorker(hub, host='127.0.0.1', port=0)
        
        # Test basic hub broadcast
        test_frame = {
            'frame_idx': 1,
            'points': [{'id': 0, 'x': 1.0, 'y': 10.0, 'z': 0.0, 'vel': -5.0, 'range': 10.0, 'azimuth': 0.0, 'elevation': 0.0, 'is_valid': True, 'issues': []}],
            'analytics': {'min_range': 10.0, 'max_range': 10.0, 'avg_range': 10.0, 'cluster_count': 0, 'valid_ratio': 100}
        }
        hub.broadcast_frame(test_frame)
        self.assertIsNotNone(hub.current_frame)
        self.assertEqual(hub.current_frame['frame_idx'], 1)

    def test_web_server_endpoints(self):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        ui_path = os.path.join(base_dir, "visualizer_ui.html")
        hub = RadarDataHub(mode='sim')
        server = SinglePortVisualizerServer(hub, web_port=0, ui_html_path=ui_path)
        server.start()
        port = server.web_port
        try:
            # Test HTTP GET /
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.connect(('127.0.0.1', port))
            s.sendall(b'GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n')
            resp = b''
            while True:
                chunk = s.recv(4096)
                if not chunk: break
                resp += chunk
            s.close()

            self.assertIn(b'200 OK', resp)
            self.assertTrue(b'Radar Cockpit' in resp or b'visualizer' in resp.lower() or b'canvasBevDual' in resp)

            # Test HTTP GET /api/status
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.connect(('127.0.0.1', port))
            s.sendall(b'GET /api/status HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n')
            resp2 = b''
            while True:
                chunk = s.recv(4096)
                if not chunk: break
                resp2 += chunk
            s.close()

            self.assertIn(b'200 OK', resp2)
            self.assertIn(b'"mode": "sim"', resp2)
        finally:
            server.stop()

    def test_directional_velocity_metrics(self):
        payload = create_binary_frame([
            (0.0, 20.0, 0.0, -15.5), # Approaching
            (1.0, 30.0, 0.0, 8.2),   # Receding
            (2.0, 10.0, 0.0, 0.0)    # Stationary
        ])
        frame = parse_frame_payload(payload[HEADER_SIZE:], frame_idx=1)
        a = frame['analytics']
        self.assertAlmostEqual(a['max_approach_speed'], 15.5, places=1)
        self.assertAlmostEqual(a['max_recede_speed'], 8.2, places=1)

    def test_replay_pause_and_stepping(self):
        hub = RadarDataHub(mode='sim')
        worker = radar_visualizer.RadarSimulatorWorker(hub)
        hub.sim_worker = worker

        f1 = hub.step_playback(1)
        self.assertIsNotNone(f1)
        self.assertEqual(f1['frame_idx'], 1)

        f2 = hub.step_playback(1)
        self.assertIsNotNone(f2)
        self.assertEqual(f2['frame_idx'], 2)

    def test_pcapng_retransmission_handling(self):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        pcap_path = os.path.join(base_dir, 'ETHERNET+CARTESEANS.pcapng')
        if os.path.exists(pcap_path):
            ext = PcapngStreamExtractor(pcap_path)
            frames = ext.extract_frames()
            self.assertGreater(len(frames), 10)

    def test_cluster_bbox_consistency(self):
        pts = [
            {'id': 0, 'x': 2.00, 'y': 15.0, 'z': 0.5, 'vel': 0.0, 'is_valid': True, 'range': 15.0},
            {'id': 1, 'x': 2.05, 'y': 15.2, 'z': 0.5, 'vel': 0.0, 'is_valid': True, 'range': 15.2}
        ]
        clusters = cluster_points(pts)
        self.assertEqual(len(clusters), 1)
        b = clusters[0]['bbox']
        self.assertGreaterEqual(b['dx'], 0.5)
        self.assertGreaterEqual(b['dy'], 0.5)
        self.assertGreaterEqual(b['dz'], 0.5)

    def test_cli_gui_desktop_dispatch(self):
        hub = RadarDataHub(mode='sim')
        app = radar_visualizer.RadarTkinterApp(hub)
        self.assertEqual(app.max_range, 80.0)


class TestUiViewsAndSimulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.this_dir = os.path.dirname(os.path.abspath(__file__))
        cls.ui_path = os.path.join(cls.this_dir, 'visualizer_ui.html')

    def test_ui_files_presence(self):
        self.assertTrue(os.path.exists(self.ui_path), f"visualizer_ui.html must exist at {self.ui_path}")

    def test_bev_and_dual_split_canvas_contract(self):
        with open(self.ui_path, 'r', encoding='utf-8') as f:
            content = f.read()

        # Canvas IDs for Dual and BEV
        self.assertIn('id="canvasBevDual"', content)
        self.assertIn('id="canvas3dDual"', content)
        self.assertIn('id="canvasBevFull"', content)
        self.assertIn('id="canvas3dFull"', content)

        # Pane container IDs
        self.assertIn('id="pane-dual"', content)
        self.assertIn('id="pane-bev"', content)

        # 2D Canvas context check in renderBEV
        bev_idx = content.find('function renderBEV(canvas)')
        self.assertNotEqual(bev_idx, -1, "renderBEV function must be defined in visualizer_ui.html")
        bev_body = content[bev_idx:bev_idx + 400]
        self.assertIn("canvas.getContext('2d')", bev_body, "renderBEV must initialize 2D context")
        self.assertIn("ctx.clearRect", bev_body, "renderBEV must clear canvas using ctx")

        # Elevation and Doppler
        elev_idx = content.find('function renderElevation(canvas)')
        self.assertNotEqual(elev_idx, -1, "renderElevation function must be defined")
        self.assertIn("if (!ctx) return;", content[elev_idx:elev_idx + 350])

        dopp_idx = content.find('function renderRangeDoppler(canvas)')
        self.assertNotEqual(dopp_idx, -1, "renderRangeDoppler function must be defined")
        self.assertIn("if (!ctx) return;", content[dopp_idx:dopp_idx + 350])

        gl_idx = content.find('function initWebGL(canvas)')
        self.assertNotEqual(gl_idx, -1, "initWebGL function must be defined in visualizer_ui.html")

        # Event listeners and controls
        self.assertIn("attachBevControls(document.getElementById('canvasBevDual'))", content)
        self.assertIn("attachBevControls(document.getElementById('canvasBevFull'))", content)

    def test_simulation_data_schema_for_views(self):
        sim = RadarSimulator(fps=25.0)
        frame = sim.generate_frame()

        self.assertIn('frame_idx', frame)
        self.assertIn('points', frame)
        self.assertIn('clusters', frame)
        self.assertIn('analytics', frame)

        for p in frame['points']:
            self.assertIn('id', p)
            self.assertIn('x', p)
            self.assertIn('y', p)
            self.assertIn('z', p)
            self.assertIn('vel', p)
            self.assertIn('range', p)
            self.assertIn('azimuth', p)
            self.assertIn('elevation', p)
            self.assertIn('is_valid', p)

    def test_node_headless_ui_execution(self):
        test_script = os.path.join(self.this_dir, 'test_ui_views.js')
        self.assertTrue(os.path.exists(test_script))

        res = subprocess.run(['node', test_script], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"Headless UI test failed:\n{res.stdout}\n{res.stderr}")
        self.assertIn("switchView('dual'): PASS", res.stdout)
        self.assertIn("switchView('bev'): PASS", res.stdout)
        self.assertIn("handleServerMessage(status: sim): PASS", res.stdout)


if __name__ == '__main__':
    unittest.main()
