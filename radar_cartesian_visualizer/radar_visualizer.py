#!/usr/bin/env python3
"""
TI mmWave Radar Real-Time Cockpit Visualizer
============================================
High-performance visualizer for TI AWR294x radar streaming Cartesian point clouds.
Supports:
- Live TCP stream (CPSW Port 7, DPIF_PointCloudCartesian: x, y, z, velocity)
- Dynamic 30-60 FPS multi-target radar simulation
- PCAPNG packet capture replay (ethernetTestData.pcapng, ETHERNET+CARTESEANS.pcapng)
- CSV point cloud replay and live CSV recording
- Dual-view Web Cockpit (2D BEV + 3D WebGL Point Cloud + Elevation + Doppler)
- Optional native Tkinter desktop visualizer (--gui desktop)
"""

import os
import sys
import time
import math
import json
import base64
import hashlib
import struct
import socket
import select
import threading
import webbrowser
import argparse
import csv
from collections import deque
from datetime import datetime
import http.server
import socketserver

# Import core protocol engine
import radar_protocol
from radar_protocol import (
    DEFAULT_HOST, DEFAULT_PORT, MAX_SANE_OBJECTS, HEADER_SIZE, BYTES_PER_POINT,
    parse_frame_payload, validate_point,
    RadarSimulator, PcapngStreamExtractor, CsvReplayReader
)

from live_stream import RangeProcessor, read_profile, read_profile_text, read_records

# ANSI terminal colors
class Colors:
    RESET   = "\033[0m"
    BOLD    = "\033[1m"
    DIM     = "\033[2m"
    RED     = "\033[91m"
    GREEN   = "\033[92m"
    YELLOW  = "\033[93m"
    BLUE    = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN    = "\033[96m"
    WHITE   = "\033[97m"

def encode_ws_frame(payload_bytes, opcode=1):
    """Encodes an RFC 6455 unmasked WebSocket frame (server to client)."""
    length = len(payload_bytes)
    hdr = bytearray()
    hdr.append(0x80 | (opcode & 0x0F))
    if length < 126:
        hdr.append(length)
    elif length < 65536:
        hdr.append(126)
        hdr.extend(struct.pack('!H', length))
    else:
        hdr.append(127)
        hdr.extend(struct.pack('!Q', length))
    return bytes(hdr) + payload_bytes

def decode_ws_frame(data):
    """Decodes an incoming RFC 6455 masked WebSocket frame from a client."""
    if len(data) < 2:
        return None, 0
    b0 = data[0]
    b1 = data[1]
    opcode = b0 & 0x0F
    masked = (b1 & 0x80) != 0
    plen = b1 & 0x7F
    offset = 2
    if plen == 126:
        if len(data) < 4:
            return None, 0
        plen = struct.unpack('!H', data[2:4])[0]
        offset = 4
    elif plen == 127:
        if len(data) < 10:
            return None, 0
        plen = struct.unpack('!Q', data[2:10])[0]
        offset = 10

    if masked:
        if len(data) < offset + 4:
            return None, 0
        mask_key = data[offset:offset+4]
        offset += 4
        if len(data) < offset + plen:
            return None, 0
        raw_payload = data[offset:offset+plen]
        payload = bytearray(plen)
        for i in range(plen):
            payload[i] = raw_payload[i] ^ mask_key[i % 4]
        return (opcode, bytes(payload)), offset + plen
    else:
        if len(data) < offset + plen:
            return None, 0
        return (opcode, data[offset:offset+plen]), offset + plen


# ==============================================================================
# Central Data Hub & Dispatcher
# ==============================================================================
class RadarDataHub:
    """Coordinates incoming radar data, broadcasts to WebSockets, and logs to CSV."""
    def __init__(self, mode='live', pcap_file=None, csv_file=None, log_csv=False):
        self.lock = threading.Lock()
        self.mode = mode
        self.pcap_file = pcap_file
        self.csv_file = csv_file
        self.log_csv = log_csv
        self.running = True

        self.current_frame = None
        self.live_telemetry = None
        self.frame_history = []
        self.ws_clients = set()
        self.desktop_listener = None

        self.is_paused = False
        self.playback_speed = 1.0
        self.pcap_worker = None
        self.csv_worker = None
        self.sim_worker = None
        self.adc_profile_worker = None
        self.live_receiver_worker = None
        self.adc_config_name = ''
        self.adc_config_source = ''

        # CSV Logging
        self.csv_handle = None
        self.csv_writer = None
        self.csv_filename = None
        if self.log_csv:
            self.start_csv_logging()

    def register_client(self, client):
        with self.lock:
            self.ws_clients.add(client)
            if self.mode == 'live' and self.live_telemetry:
                client._send_text(self.live_telemetry)
            elif self.current_frame:
                client.send_frame(self.current_frame)
            client.send_status(self.get_status_dict())

    def unregister_client(self, client):
        with self.lock:
            self.ws_clients.discard(client)

    def set_desktop_listener(self, callback):
        self.desktop_listener = callback

    def step_playback(self, delta=1):
        """Steps forward (+1) or backward (-1) by one frame during paused replay."""
        if self.mode == 'pcap' and self.pcap_worker:
            return self.pcap_worker.step_frame(delta)
        elif self.mode == 'csv' and self.csv_worker:
            return self.csv_worker.step_frame(delta)
        elif self.mode == 'sim' and self.sim_worker:
            return self.sim_worker.step_frame()
        return None

    def broadcast_frame(self, frame, force=False):
        if self.is_paused and not force:
            return

        with self.lock:
            self.live_telemetry = None
            self.current_frame = frame
            self.frame_history.append(frame)
            if len(self.frame_history) > 100:
                self.frame_history.pop(0)

            # Write to CSV if enabled
            if self.csv_writer and frame.get('points'):
                f_idx = frame.get('frame_idx', 0)
                ts = frame.get('timestamp', datetime.now().isoformat())
                for p in frame['points']:
                    def fmt(val):
                        return f"{val:.4f}" if val is not None else "nan"
                    self.csv_writer.writerow([
                        ts, f_idx, p['id'],
                        fmt(p.get('x')), fmt(p.get('y')), fmt(p.get('z')), fmt(p.get('vel')),
                        fmt(p.get('range')),
                        f"{p['azimuth']:.2f}" if p.get('azimuth') is not None else "nan",
                        f"{p['elevation']:.2f}" if p.get('elevation') is not None else "nan",
                        p.get('is_valid', True), ";".join(p.get('issues', []))
                    ])

            clients = list(self.ws_clients)

        # Broadcast outside the lock to prevent slow client network stalls
        self._send_to_clients(clients, json.dumps({'type': 'frame', 'data': frame}))

        # Notify Desktop GUI
        if self.desktop_listener:
            try:
                self.desktop_listener(frame)
            except Exception:
                pass

    def broadcast_live_telemetry(self, kind, data):
        message = json.dumps({'type': kind, 'data': data})
        with self.lock:
            self.live_telemetry = message
            clients = list(self.ws_clients)
        self._send_to_clients(clients, message)

    def _send_to_clients(self, clients, message):
        dead = []
        for client in clients:
            try:
                client._send_text(message)
            except Exception:
                dead.append(client)
        if dead:
            with self.lock:
                self.ws_clients.difference_update(dead)

    def start_csv_logging(self, filename=None):
        with self.lock:
            if self.csv_handle:
                return
            if not filename:
                filename = f"radar_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
            self.csv_filename = filename
            file_exists = os.path.exists(filename)
            self.csv_handle = open(filename, mode='a', newline='', buffering=1)
            self.csv_writer = csv.writer(self.csv_handle)
            if not file_exists:
                self.csv_writer.writerow([
                    "timestamp", "frame_idx", "obj_idx",
                    "x_m", "y_m", "z_m", "velocity_mps",
                    "range_m", "azimuth_deg", "elevation_deg",
                    "is_valid", "issues"
                ])
            print(f"[{Colors.GREEN}+{Colors.RESET}] CSV Logger started: {filename}")
            self.broadcast_status()

    def stop_csv_logging(self):
        with self.lock:
            if self.csv_handle:
                try:
                    self.csv_handle.close()
                except Exception:
                    pass
                print(f"[{Colors.YELLOW}*{Colors.RESET}] CSV Logger closed: {self.csv_filename}")
                self.csv_handle = None
                self.csv_writer = None
                self.broadcast_status()

    def toggle_csv_logging(self):
        if self.csv_handle:
            self.stop_csv_logging()
        else:
            self.start_csv_logging()

    def set_mode(self, new_mode):
        with self.lock:
            self.mode = new_mode
            print(f"[{Colors.CYAN}*{Colors.RESET}] Switched operational mode to: {new_mode.upper()}")
            self.broadcast_status()

    def get_status_dict(self):
        return {
            'mode': self.mode,
            'is_recording': self.csv_handle is not None,
            'csv_filename': self.csv_filename or '',
            'is_paused': self.is_paused,
            'client_count': len(self.ws_clients),
            'adc_config_name': self.adc_config_name,
            'adc_config_source': self.adc_config_source,
            'live_receiver': (self.live_receiver_worker.get_receiver_status()
                              if self.live_receiver_worker is not None else None),
        }

    def set_adc_profile_text(self, text, name):
        if not isinstance(text, str) or len(text.encode('utf-8')) > 128 * 1024:
            raise ValueError('configuration is empty or larger than 128 KiB')
        profile = read_profile_text(text, name or 'uploaded configuration')
        if self.adc_profile_worker is None:
            raise ValueError('ADC worker is not ready')
        self.adc_profile_worker.set_profile(profile, name or 'uploaded configuration')
        with self.lock:
            self.adc_config_name = name or 'uploaded configuration'
            self.adc_config_source = 'browser upload'
        self.broadcast_status()

    def broadcast_status(self):
        st = self.get_status_dict()
        dead = []
        for client in list(self.ws_clients):
            try:
                client.send_status(st)
            except Exception:
                dead.append(client)
        for dc in dead:
            self.ws_clients.discard(dc)


# ==============================================================================
# Data Source Workers
# ==============================================================================
class RadarTcpWorker(threading.Thread):
    """Drain TCP independently of FFT, browser sends and desktop callbacks.

    Only complete parsed records enter the bounded processing queue. Overload
    deliberately drops the newest complete record; TCP bytes are never skipped.
    Counters are lifetime totals, separate from producer/network loss counters.
    """
    def __init__(self, hub, host=DEFAULT_HOST, port=DEFAULT_PORT, adc_profile=None):
        super().__init__(daemon=True, name="RadarTcpWorker")
        self.hub = hub
        self.host = host
        self.port = port
        self.connected_peer = None
        self.range_processor = RangeProcessor(adc_profile)
        self.last_kind = None
        self.processing_queue_size = 256
        self._records = deque()
        self._condition = threading.Condition()
        self._generation = 0
        self._processing_stopped = False
        self._received_records = 0
        self._processed_records = 0
        self._processing_dropped_records = 0
        self._transition_discarded_records = 0
        self._processing_errors = 0
        self.hub.live_receiver_worker = self
        self.processing_thread = threading.Thread(
            target=self._process_records, daemon=True, name='RadarProcessingWorker')

    def set_profile(self, profile, name):
        processor = RangeProcessor(profile)
        with self._condition:
            self.range_processor = processor
            self.profile_name = name
            self._invalidate_pending()

    def get_receiver_status(self):
        """Snapshot receive/processing health without waiting for any consumer."""
        with self._condition:
            return {
                'received_records': self._received_records,
                'processed_records': self._processed_records,
                'queued_records': len(self._records),
                'queue_capacity_records': self.processing_queue_size,
                'processing_dropped_records': self._processing_dropped_records,
                'transition_discarded_records': self._transition_discarded_records,
                'processing_errors': self._processing_errors,
                'drop_policy': 'drop_newest_complete_record',
            }

    def _invalidate_pending(self):
        # Caller holds the condition. Never reset a processor from the receiver:
        # an FFT may still be using it. The consumer resets at generation change.
        self._generation += 1
        self._transition_discarded_records += len(self._records)
        self._records.clear()
        self._condition.notify_all()

    def _enqueue_record(self, kind, data):
        with self._condition:
            self._received_records += 1
            if len(self._records) >= self.processing_queue_size:
                self._processing_dropped_records += 1
                return
            self._records.append((self._generation, kind, data))
            self._condition.notify()

    def _process_records(self):
        generation = None
        while True:
            with self._condition:
                while not self._records and not self._processing_stopped:
                    self._condition.wait(0.1)
                if self._processing_stopped:
                    return
                item_generation, kind, data = self._records.popleft()
                processor = self.range_processor
            if not self._is_live() or item_generation != self._generation:
                with self._condition:
                    self._transition_discarded_records += 1
                continue
            if generation != item_generation:
                processor.reset()
                self.last_kind = None
                generation = item_generation
            try:
                if self.last_kind == 'adc' and kind != 'adc':
                    processor.reset()
                self.last_kind = kind
                if kind == 'frame':
                    self.hub.broadcast_frame(data)
                elif kind == 'plasma':
                    self.hub.broadcast_live_telemetry(kind, data)
                else:
                    for column in processor.push(data):
                        if not self._is_live() or item_generation != self._generation:
                            break
                        self.hub.broadcast_live_telemetry('adc', column)
                with self._condition:
                    self._processed_records += 1
            except Exception as error:
                with self._condition:
                    self._processing_errors += 1
                processor.reset()
                print(f"{Colors.RED}[!] Radar processing error: {error}{Colors.RESET}")

    def _is_live(self):
        return self.hub.running and self.hub.mode == 'live'

    def run(self):
        self.processing_thread.start()
        try:
            self._receive_loop()
        finally:
            with self._condition:
                self._invalidate_pending()
                self._processing_stopped = True
                self._condition.notify_all()
            # A third-party desktop callback may not return. Do not let it hold
            # socket shutdown hostage; the processing thread is a daemon.
            self.processing_thread.join(timeout=1.0)

    def _receive_loop(self):
        was_live = self._is_live()
        while self.hub.running:
            if self.hub.mode != 'live':
                if was_live:
                    with self._condition:
                        self._invalidate_pending()
                    was_live = False
                time.sleep(0.5)
                continue
            was_live = True

            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_sock:
                    server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    try:
                        server_sock.bind((self.host, self.port))
                    except OSError as e:
                        print(f"{Colors.RED}[!] TCP Bind failed on {self.host}:{self.port} ({e}). Retrying in 2s...{Colors.RESET}")
                        time.sleep(2)
                        continue

                    server_sock.listen(1)
                    server_sock.settimeout(1.0)
                    print(f"{Colors.YELLOW}[*] Radar TCP Server listening on {self.host}:{self.port}...{Colors.RESET}")

                    while self.hub.running and self.hub.mode == 'live':
                        try:
                            conn, addr = server_sock.accept()
                        except socket.timeout:
                            continue

                        with self._condition:
                            self._invalidate_pending()
                        self.connected_peer = addr
                        print(f"{Colors.BOLD}{Colors.GREEN}[+] SUCCESS: Radar connected from {addr[0]}:{addr[1]}{Colors.RESET}")

                        try:
                            for kind, data in read_records(conn, self._is_live):
                                self._enqueue_record(kind, data)

                        except (ConnectionError, EOFError, ValueError) as error:
                            print(f"{Colors.RED}[!] Radar stream ended: {error}{Colors.RESET}")
                        finally:
                            conn.close()
                            self.connected_peer = None

            except Exception as e:
                print(f"{Colors.RED}[!] TCP Server error: {e}{Colors.RESET}")
                time.sleep(1.0)


class RadarSimulatorWorker(threading.Thread):
    """Generates continuous 20-30 FPS dynamic traffic simulations."""
    def __init__(self, hub, target_fps=25.0):
        super().__init__(daemon=True, name="RadarSimulatorWorker")
        self.hub = hub
        self.target_fps = target_fps
        self.sim = RadarSimulator(fps=target_fps)

    def step_frame(self):
        """Single-step physics simulation forward by one frame."""
        frame = self.sim.generate_frame()
        self.hub.broadcast_frame(frame, force=True)
        return frame

    def run(self):
        while self.hub.running:
            if self.hub.mode != 'sim':
                time.sleep(0.1)
                continue

            if self.hub.is_paused:
                time.sleep(0.05)
                continue

            t0 = time.time()
            frame = self.sim.generate_frame()
            self.hub.broadcast_frame(frame)

            dt = time.time() - t0
            sleep_sec = max(0.005, (1.0 / self.target_fps) - dt)
            time.sleep(sleep_sec)


class PcapReplayWorker(threading.Thread):
    """Replays frames extracted from a PCAPNG capture file."""
    def __init__(self, hub, pcap_path):
        super().__init__(daemon=True, name="PcapReplayWorker")
        self.hub = hub
        self.pcap_path = pcap_path
        self.frames = []
        self.idx = 0

    def load(self):
        if self.pcap_path and os.path.exists(self.pcap_path):
            print(f"[{Colors.CYAN}*{Colors.RESET}] Loading PCAPNG capture: {self.pcap_path} ...")
            ext = PcapngStreamExtractor(self.pcap_path)
            self.frames = ext.extract_frames()
            print(f"[{Colors.GREEN}+{Colors.RESET}] PCAPNG loaded: {len(self.frames)} frames ready for replay.")

    def step_frame(self, delta=1):
        """Steps forward (+1) or backward (-1) by delta frames during pause."""
        if not self.frames:
            return None
        self.idx = (self.idx + delta) % len(self.frames)
        frame = self.frames[self.idx]
        self.hub.broadcast_frame(frame, force=True)
        return frame

    def run(self):
        self.load()
        while self.hub.running:
            if self.hub.mode != 'pcap' or not self.frames:
                time.sleep(0.1)
                continue

            if self.hub.is_paused:
                time.sleep(0.05)
                continue

            frame = self.frames[self.idx]
            self.hub.broadcast_frame(frame)
            self.idx = (self.idx + 1) % len(self.frames)

            spd = max(0.25, self.hub.playback_speed)
            time.sleep(0.05 / spd)


class CsvReplayWorker(threading.Thread):
    """Replays frames loaded from a CSV log file."""
    def __init__(self, hub, csv_path):
        super().__init__(daemon=True, name="CsvReplayWorker")
        self.hub = hub
        self.csv_path = csv_path
        self.frames = []
        self.idx = 0

    def load(self):
        if self.csv_path and os.path.exists(self.csv_path):
            print(f"[{Colors.CYAN}*{Colors.RESET}] Loading CSV log: {self.csv_path} ...")
            reader = CsvReplayReader(self.csv_path)
            self.frames = reader.load_frames()
            print(f"[{Colors.GREEN}+{Colors.RESET}] CSV loaded: {len(self.frames)} frames ready for replay.")

    def step_frame(self, delta=1):
        """Steps forward (+1) or backward (-1) by delta frames during pause."""
        if not self.frames:
            return None
        self.idx = (self.idx + delta) % len(self.frames)
        frame = self.frames[self.idx]
        self.hub.broadcast_frame(frame, force=True)
        return frame

    def run(self):
        self.load()
        while self.hub.running:
            if self.hub.mode != 'csv' or not self.frames:
                time.sleep(0.1)
                continue

            if self.hub.is_paused:
                time.sleep(0.05)
                continue

            frame = self.frames[self.idx]
            self.hub.broadcast_frame(frame)
            self.idx = (self.idx + 1) % len(self.frames)

            spd = max(0.25, self.hub.playback_speed)
            time.sleep(0.05 / spd)


# ==============================================================================
# WebSocket Connection Handler
# ==============================================================================
class WebSocketClient:
    """Manages an active WebSocket client session over the TCP socket."""
    def __init__(self, sock, hub):
        self.sock = sock
        self.hub = hub
        self.lock = threading.Lock()
        self.alive = True

    def send_frame(self, frame_data):
        msg = json.dumps({'type': 'frame', 'data': frame_data})
        self._send_text(msg)

    def send_status(self, status_data):
        msg = json.dumps({'type': 'status', **status_data})
        self._send_text(msg)

    def _send_text(self, text):
        if not self.alive:
            return
        payload = text.encode('utf-8')
        frame_bytes = encode_ws_frame(payload, opcode=1)
        with self.lock:
            try:
                self.sock.sendall(frame_bytes)
            except Exception:
                self.alive = False

    def handle_read_loop(self):
        self.sock.settimeout(1.0)
        buf = bytearray()
        while self.alive and self.hub.running:
            try:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                buf.extend(chunk)

                while True:
                    decoded, consumed = decode_ws_frame(buf)
                    if decoded is None:
                        break
                    buf = buf[consumed:]
                    opcode, payload = decoded

                    if opcode == 8: # Close
                        self.alive = False
                        break
                    elif opcode == 9: # Ping -> Pong
                        pong = encode_ws_frame(payload, opcode=10)
                        with self.lock:
                            self.sock.sendall(pong)
                    elif opcode == 1: # Text message
                        try:
                            msg = json.loads(payload.decode('utf-8'))
                            self._process_command(msg)
                        except Exception as e:
                            print(f"[WS] Command parse error: {e}")

            except (socket.timeout, TimeoutError):
                continue
            except (ConnectionResetError, ConnectionAbortedError):
                break
            except Exception:
                break

        self.alive = False
        try:
            self.sock.close()
        except Exception:
            pass

    def _process_command(self, msg):
        mtype = msg.get('type')
        if mtype == 'set_mode':
            self.hub.set_mode(msg.get('mode', 'live'))
        elif mtype == 'toggle_recording':
            self.hub.toggle_csv_logging()
        elif mtype == 'playback':
            action = msg.get('action')
            if action == 'pause':
                self.hub.is_paused = True
                self.hub.broadcast_status()
            elif action == 'resume':
                self.hub.is_paused = False
                self.hub.broadcast_status()
            elif action == 'prev':
                self.hub.is_paused = True
                self.hub.step_playback(-1)
                self.hub.broadcast_status()
            elif action == 'next':
                self.hub.is_paused = True
                self.hub.step_playback(1)
                self.hub.broadcast_status()
            elif action == 'speed':
                self.hub.playback_speed = float(msg.get('value', 1.0))
        elif mtype == 'get_status':
            self.send_status(self.hub.get_status_dict())
        elif mtype == 'set_adc_config':
            try:
                self.hub.set_adc_profile_text(msg.get('text', ''), msg.get('name', 'uploaded configuration'))
                self.send_status(self.hub.get_status_dict())
            except (TypeError, ValueError) as error:
                self._send_text(json.dumps({'type': 'config_error', 'message': str(error)}))


# ==============================================================================
# Unified HTTP & WebSocket Server
# ==============================================================================
class ReusableThreadingTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class UnifiedServerHandler(http.server.SimpleHTTPRequestHandler):
    """Serves the Cockpit Visualizer HTML UI and upgrades /ws to WebSockets."""
    hub = None
    ui_html_path = None

    def log_message(self, format, *args):
        # Suppress routine HTTP 200 access logs
        if "200" in format or "101" in format:
            return
        super().log_message(format, *args)

    def do_GET(self):
        # 1. WebSocket Upgrade on /ws
        if self.path == '/ws' or self.headers.get('Upgrade', '').lower() == 'websocket':
            key = self.headers.get('Sec-WebSocket-Key')
            if not key:
                self.send_error(400, "Missing Sec-WebSocket-Key")
                return

            guid = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
            accept = base64.b64encode(hashlib.sha1((key.strip() + guid).encode('utf-8')).digest()).decode('ascii')

            self.send_response(101, 'Switching Protocols')
            self.send_header('Upgrade', 'websocket')
            self.send_header('Connection', 'Upgrade')
            self.send_header('Sec-WebSocket-Accept', accept)
            self.end_headers()

            raw_sock = self.request
            ws_client = WebSocketClient(raw_sock, self.hub)
            self.hub.register_client(ws_client)
            try:
                ws_client.handle_read_loop()
            finally:
                self.hub.unregister_client(ws_client)
            return

        # 2. REST API Status Endpoint
        if self.path == '/api/status':
            st = self.hub.get_status_dict()
            body = json.dumps(st).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        # 3. Cockpit Visualizer HTML5 UI and sweep model
        ui_path = self.ui_html_path
        if ui_path and self.path in ('/', '/index.html', '/visualizer_ui.html', '/range_sweep.js'):
            content_type = 'text/html'
            if self.path == '/range_sweep.js':
                ui_path = os.path.join(os.path.dirname(ui_path), 'range_sweep.js')
                content_type = 'text/javascript'
            if os.path.isfile(ui_path):
                with open(ui_path, 'rb') as f:
                    content = f.read()
                self.send_response(200)
                self.send_header('Content-Type', f'{content_type}; charset=utf-8')
                self.send_header('Content-Length', str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return

        super().do_GET()


class SinglePortVisualizerServer:
    """Hosts both HTTP dashboard and live WebSocket telemetry on one port."""
    def __init__(self, hub, web_port=8080, ui_html_path='visualizer_ui.html'):
        self.hub = hub
        self.web_port = web_port
        self.ui_html_path = ui_html_path
        self.server = None
        self.thread = None

    def start(self):
        UnifiedServerHandler.hub = self.hub
        UnifiedServerHandler.ui_html_path = self.ui_html_path

        # Find available port
        if self.web_port == 0:
            self.server = ReusableThreadingTCPServer(('127.0.0.1', 0), UnifiedServerHandler)
            self.web_port = self.server.server_address[1]
        else:
            for p in range(self.web_port, self.web_port + 20):
                try:
                    self.server = ReusableThreadingTCPServer(('0.0.0.0', p), UnifiedServerHandler)
                    self.web_port = p
                    break
                except OSError:
                    continue

        if not self.server:
            raise RuntimeError(f"Could not bind web visualizer server on ports {self.web_port}-{self.web_port+20}")

        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True, name="WebServerThread")
        self.thread.start()
        print(f"[{Colors.GREEN}+{Colors.RESET}] Visualizer Web Cockpit: {Colors.BOLD}{Colors.CYAN}http://localhost:{self.web_port}{Colors.RESET}")

    def stop(self):
        """Cleanly terminates the web and websocket server and closes sockets."""
        if self.server:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
            self.server = None


# ==============================================================================
# Optional Native Tkinter Desktop Visualizer
# ==============================================================================
class RadarTkinterApp:
    """Native desktop 2D radar window for environments without browser access."""
    def __init__(self, hub):
        self.hub = hub
        self.root = None
        self.canvas = None
        self.status_var = None
        self.max_range = 80.0

    def start(self):
        try:
            import tkinter as tk
        except ImportError:
            print("[!] Tkinter not available.")
            return

        self.root = tk.Tk()
        self.root.title("TI mmWave Radar Desktop Cockpit")
        self.root.geometry("800x650")
        self.root.configure(bg="#06090f")

        top_frame = tk.Frame(self.root, bg="#0d1422", padx=8, pady=6)
        top_frame.pack(fill=tk.X)

        tk.Label(top_frame, text="TI AWR294x RADAR SCOPE", fg="#00f0ff", bg="#0d1422", font=("Consolas", 11, "bold")).pack(side=tk.LEFT)

        self.status_var = tk.StringVar(value="Waiting for frames...")
        tk.Label(top_frame, textvariable=self.status_var, fg="#00ff88", bg="#0d1422", font=("Consolas", 9)).pack(side=tk.RIGHT)

        self.canvas = tk.Canvas(self.root, bg="#06090f", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.hub.set_desktop_listener(self.on_frame)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.mainloop()

    def on_frame(self, frame):
        if not self.root:
            return
        self.root.after(0, self._draw_frame, frame)

    def _draw_frame(self, frame):
        if not self.canvas:
            return
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        if w < 10 or h < 10:
            return

        self.canvas.delete("all")
        ox = w / 2
        oy = h - 30
        scale = (h - 50) / self.max_range

        for r in [10, 20, 40, 60, 80]:
            if r <= self.max_range:
                pr = r * scale
                self.canvas.create_arc(ox - pr, oy - pr, ox + pr, oy + pr, start=0, extent=180, outline="#162b44", style=tk.ARC)
                self.canvas.create_text(ox, oy - pr - 4, text=f"{r}m", fill="#00f0ff", font=("Consolas", 8))

        for ang in [-60, -30, 0, 30, 60]:
            rad = math.radians(90 - ang)
            ex = ox + math.cos(rad) * (self.max_range * scale)
            ey = oy - math.sin(rad) * (self.max_range * scale)
            self.canvas.create_line(ox, oy, ex, ey, fill="#162b44")

        self.canvas.create_polygon(ox, oy - 8, ox - 6, oy + 4, ox + 6, oy + 4, fill="#00f0ff")

        for p in frame.get('points', []):
            if p.get('x') is None or p.get('y') is None:
                continue
            px = ox + p['x'] * scale
            py = oy - p['y'] * scale
            vel = p.get('vel', 0.0) or 0.0
            col = "#00f0ff" if vel < -0.1 else ("#ffb700" if vel > 0.1 else "#00ff88")
            self.canvas.create_oval(px - 3, py - 3, px + 3, py + 3, fill=col, outline="")

        pts_count = len(frame.get('points', []))
        self.status_var.set(f"Frame #{frame.get('frame_idx', 0)} | {pts_count} Objects | Mode: {self.hub.mode.upper()}")

    def on_close(self):
        if self.root:
            self.root.destroy()
            self.root = None


# ==============================================================================
# Main Launcher & CLI
# ==============================================================================
def main():
    parser = argparse.ArgumentParser(
        description="TI mmWave AWR294x Real-Time Cockpit Visualizer",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--mode", choices=['live', 'sim', 'pcap', 'csv'], default='live',
                        help="Data source mode: 'live' (radar TCP), 'sim' (synthetic traffic), 'pcap' (pcapng capture), 'csv' (log playback)")
    parser.add_argument("--host", default=DEFAULT_HOST,
                        help=f"Radar TCP Server bind address (default: {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help=f"Radar TCP Server port (default: {DEFAULT_PORT})")
    parser.add_argument("--web-port", type=int, default=8080,
                         help="Web visualizer UI HTTP/WebSocket port (default: 8080)")
    parser.add_argument("--adc-cfg", help="exact radar cfg for ADC1 range and frame timing; live mode defaults to scripts/cfg/plasma_capture.cfg")
    parser.add_argument("--pcap", default="ETHERNET+CARTESEANS.pcapng",
                        help="PCAPNG file for 'pcap' replay mode")
    parser.add_argument("--csv", default="radar_points_log.csv",
                        help="CSV file for 'csv' replay mode")
    parser.add_argument("--log-csv", action="store_true",
                        help="Automatically log live points to CSV")
    parser.add_argument("--gui", choices=['web', 'desktop', 'both'], default='web',
                        help="Interface type: 'web' (browser dashboard), 'desktop' (Tkinter), or 'both'")
    parser.add_argument("--no-browser", action="store_true",
                        help="Do not automatically launch web browser on startup")

    args = parser.parse_args()
    base_dir = os.path.dirname(os.path.abspath(__file__))
    adc_cfg = args.adc_cfg
    if args.mode == 'live' and adc_cfg is None:
        adc_cfg = os.path.join(base_dir, '..', 'scripts', 'cfg', 'plasma_capture.cfg')
    if adc_cfg is not None:
        adc_cfg = os.path.abspath(adc_cfg)
    try:
        adc_profile = read_profile(adc_cfg) if adc_cfg else None
    except (OSError, ValueError) as error:
        parser.error(f"Cannot load ADC configuration {adc_cfg}: {error}")

    print(f"{Colors.BOLD}{Colors.CYAN}" + "="*78)
    print("      TI mmWave AWR294x RADAR COCKPIT VISUALIZER & TELEMETRY ENGINE")
    print("="*78 + f"{Colors.RESET}")
    print(f"[*] Radar Host/Port: {args.host}:{args.port}")
    print(f"[*] Initial Mode:    {args.mode.upper()}")
    print(f"[*] CSV Logging:     {args.log_csv}")
    if adc_cfg:
        print(f"[*] ADC range cfg:   {adc_cfg}")
        if args.adc_cfg is None:
            print("[*] Using the project reference profile. If the radar uses a different cfg, pass --adc-cfg with that exact file.")
        if RangeProcessor(adc_profile).unavailable:
            print("[!] Install NumPy to enable the raw ADC range plot: python -m pip install -r "
                  + os.path.join(base_dir, 'requirements-adc.txt'))

    ui_html_path = os.path.join(base_dir, "visualizer_ui.html")

    pcap_path = args.pcap if os.path.isabs(args.pcap) else os.path.join(base_dir, args.pcap)
    csv_path = args.csv if os.path.isabs(args.csv) else os.path.join(base_dir, args.csv)

    hub = RadarDataHub(
        mode=args.mode,
        pcap_file=pcap_path,
        csv_file=csv_path,
        log_csv=args.log_csv
    )

    tcp_worker = RadarTcpWorker(hub, host=args.host, port=args.port, adc_profile=adc_profile)
    hub.adc_profile_worker = tcp_worker
    hub.adc_config_name = os.path.basename(adc_cfg) if adc_cfg else ''
    hub.adc_config_source = 'startup argument' if args.adc_cfg else ('project reference' if adc_cfg else '')
    tcp_worker.start()

    sim_worker = RadarSimulatorWorker(hub)
    hub.sim_worker = sim_worker
    sim_worker.start()

    pcap_worker = PcapReplayWorker(hub, hub.pcap_file)
    hub.pcap_worker = pcap_worker
    pcap_worker.start()

    csv_worker = CsvReplayWorker(hub, hub.csv_file)
    hub.csv_worker = csv_worker
    csv_worker.start()

    web_server = SinglePortVisualizerServer(hub, web_port=args.web_port, ui_html_path=ui_html_path)
    web_server.start()

    url = f"http://localhost:{web_server.web_port}"
    if not args.no_browser and args.gui in ('web', 'both'):
        print(f"[*] Opening browser to {url} ...")
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    if args.gui in ('desktop', 'both'):
        desktop_app = RadarTkinterApp(hub)
        try:
            desktop_app.start()
        finally:
            hub.running = False
            web_server.stop()
            hub.stop_csv_logging()
    else:
        try:
            print(f"\n{Colors.GREEN}[+] Engine running. Press Ctrl+C to terminate.{Colors.RESET}")
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            print(f"\n{Colors.YELLOW}[*] Shutting down Radar Visualizer...{Colors.RESET}")
        finally:
            hub.running = False
            web_server.stop()
            hub.stop_csv_logging()
            print("[*] Engine stopped cleanly.")

if __name__ == '__main__':
    main()
