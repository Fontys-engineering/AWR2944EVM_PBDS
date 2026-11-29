#!/usr/bin/env python3
"""
Radar Protocol & Processing Engine
===================================
Core protocol parser, spherical/Cartesian math, integrity validation,
clustering, simulator, PCAPNG parser, and replay utilities for TI AWR294x radar.
Transmits Cartesian point clouds (DPIF_PointCloudCartesian: x, y, z, velocity).
"""

import os
import math
import struct
import socket
import time
import random
from datetime import datetime

# Protocol and Physical Radar Limits
DEFAULT_HOST = '0.0.0.0'
DEFAULT_PORT = 7
MAX_SANE_OBJECTS = 500  # TDM DPC_OBJDET_MAX_NUM_OBJECTS
HEADER_SIZE = 6          # 4B uint32 num_obj + 2B uint16 dummy
BYTES_PER_POINT = 16     # 4x 32-bit IEEE-754 floats: x, y, z, vel

VAL_MIN_RANGE = 0.05     # meters
VAL_MAX_RANGE = 250.0    # meters
VAL_MAX_SPEED = 100.0    # m/s (~360 km/h)
VAL_MAX_AZIMUTH = 90.0   # degrees

def validate_point(x, y, z, vel, rng, az_deg, el_deg):
    """
    Verify numerical integrity and physical sanity of an incoming radar point.
    Returns: (is_valid: bool, issues: list[str])
    """
    issues = []

    # 1. IEEE-754 numerical check
    for name, val in [("x", x), ("y", y), ("z", z), ("v", vel)]:
        if math.isnan(val):
            issues.append(f"{name}=NaN")
        elif math.isinf(val):
            issues.append(f"{name}=Inf")

    if issues:
        return False, issues

    # 2. Physical coordinate bounds
    if y < 0:
        issues.append(f"y={y:.2f}m behind radar")
    if rng < VAL_MIN_RANGE:
        issues.append(f"range={rng:.2f}m < min ({VAL_MIN_RANGE}m)")
    if rng > VAL_MAX_RANGE:
        issues.append(f"range={rng:.2f}m > max ({VAL_MAX_RANGE}m)")
    if abs(vel) > VAL_MAX_SPEED:
        issues.append(f"|vel|={abs(vel):.1f}m/s > limit")
    if abs(az_deg) > VAL_MAX_AZIMUTH:
        issues.append(f"|az|={abs(az_deg):.1f}° > FOV")

    return (len(issues) == 0), issues

def compute_spherical(x, y, z):
    """
    Calculate spherical coordinates from Cartesian (x, y, z):
    - range: Euclidean distance from radar origin (m)
    - azimuth: Angle in horizontal XY plane (-90° left to +90° right)
    - elevation: Angle relative to horizontal XY plane (-90° down to +90° up)
    """
    rng = math.sqrt(x*x + y*y + z*z)
    az_deg = math.degrees(math.atan2(x, y)) if (y != 0 or x != 0) else 0.0
    if rng > 0 and abs(z / rng) <= 1.0:
        el_deg = math.degrees(math.asin(z / rng))
    else:
        el_deg = 0.0
    return rng, az_deg, el_deg

def parse_point(obj_bytes, point_id=0):
    """Parse a single 16-byte Cartesian radar point."""
    x, y, z, vel = struct.unpack('<4f', obj_bytes[:16])
    rng, az_deg, el_deg = compute_spherical(x, y, z)
    is_valid, issues = validate_point(x, y, z, vel, rng, az_deg, el_deg)
    
    point = {
        'id': point_id,
        'x': round(float(x), 4) if math.isfinite(x) else None,
        'y': round(float(y), 4) if math.isfinite(y) else None,
        'z': round(float(z), 4) if math.isfinite(z) else None,
        'vel': round(float(vel), 4) if math.isfinite(vel) else None,
        'range': round(float(rng), 4) if math.isfinite(rng) else None,
        'azimuth': round(float(az_deg), 2) if math.isfinite(az_deg) else None,
        'elevation': round(float(el_deg), 2) if math.isfinite(el_deg) else None,
        'is_valid': is_valid,
        'issues': issues,
        'raw_hex': obj_bytes[:16].hex(' ')
    }
    return point

def cluster_points(points, eps=1.8, min_samples=2):
    """
    Fast spatial Euclidean clustering of 3D Cartesian radar points.
    Groups nearby reflections (e.g. from the same vehicle or obstacle)
    and computes bounding box extent, centroid, and average velocity.
    """
    valid_pts = [p for p in points if p.get('is_valid') and p.get('x') is not None]
    n = len(valid_pts)
    if n == 0:
        return []

    visited = [False] * n
    clusters = []

    for i in range(n):
        if visited[i]:
            continue
        visited[i] = True

        cluster_indices = [i]
        queue = [i]
        while queue:
            curr = queue.pop(0)
            cx, cy, cz = valid_pts[curr]['x'], valid_pts[curr]['y'], valid_pts[curr]['z']
            for j in range(n):
                if not visited[j]:
                    ox, oy, oz = valid_pts[j]['x'], valid_pts[j]['y'], valid_pts[j]['z']
                    dist = math.sqrt((cx - ox)**2 + (cy - oy)**2 + (cz - oz)**2)
                    if dist <= eps:
                        visited[j] = True
                        cluster_indices.append(j)
                        queue.append(j)

        if len(cluster_indices) >= min_samples:
            c_pts = [valid_pts[k] for k in cluster_indices]
            xs = [p['x'] for p in c_pts]
            ys = [p['y'] for p in c_pts]
            zs = [p['z'] for p in c_pts]
            vs = [p['vel'] for p in c_pts]

            centroid_x = sum(xs) / len(xs)
            centroid_y = sum(ys) / len(ys)
            centroid_z = sum(zs) / len(zs)
            avg_vel = sum(vs) / len(vs)

            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
            min_z, max_z = min(zs), max(zs)

            # Symmetrically pad bounding box to minimum dimensions for clear visualization
            MIN_DIM = 0.5
            span_x = max_x - min_x
            if span_x < MIN_DIM:
                pad = (MIN_DIM - span_x) / 2.0
                min_x -= pad
                max_x += pad

            span_y = max_y - min_y
            if span_y < MIN_DIM:
                pad = (MIN_DIM - span_y) / 2.0
                min_y -= pad
                max_y += pad

            span_z = max_z - min_z
            if span_z < MIN_DIM:
                pad = (MIN_DIM - span_z) / 2.0
                min_z -= pad
                max_z += pad

            dx = max_x - min_x
            dy = max_y - min_y
            dz = max_z - min_z

            # Classification heuristic
            if dy >= 2.0 or len(c_pts) >= 6:
                obj_class = "Vehicle"
            elif dx <= 0.9 and dy <= 0.9 and abs(avg_vel) < 2.5:
                obj_class = "Pedestrian"
            elif abs(avg_vel) < 0.2:
                obj_class = "Stationary Obstacle"
            else:
                obj_class = "Dynamic Target"

            clusters.append({
                'cluster_id': len(clusters) + 1,
                'class': obj_class,
                'point_count': len(c_pts),
                'centroid': {
                    'x': round(centroid_x, 3),
                    'y': round(centroid_y, 3),
                    'z': round(centroid_z, 3)
                },
                'bbox': {
                    'min_x': round(min_x, 3),
                    'max_x': round(max_x, 3),
                    'min_y': round(min_y, 3),
                    'max_y': round(max_y, 3),
                    'min_z': round(min_z, 3),
                    'max_z': round(max_z, 3),
                    'dx': round(dx, 3),
                    'dy': round(dy, 3),
                    'dz': round(dz, 3)
                },
                'avg_velocity': round(avg_vel, 2),
                'range': round(math.sqrt(centroid_x**2 + centroid_y**2 + centroid_z**2), 2),
                'point_ids': [p.get('id', k) for k, p in enumerate(c_pts)]
            })

    return clusters

def parse_frame_payload(payload_bytes, frame_idx=0, timestamp=None, dummy_val=0):
    """
    Parses full frame payload bytes and computes complete frame analytics.
    """
    num_obj = len(payload_bytes) // BYTES_PER_POINT
    ts_str = timestamp or datetime.now().isoformat()
    points = []
    valid_count = 0
    ranges = []
    velocities = []

    for i in range(num_obj):
        p_bytes = payload_bytes[i*BYTES_PER_POINT : (i+1)*BYTES_PER_POINT]
        pt = parse_point(p_bytes, point_id=i)
        points.append(pt)
        if pt['is_valid'] and pt['range'] is not None and pt['vel'] is not None:
            valid_count += 1
            ranges.append(pt['range'])
            velocities.append(pt['vel'])

    clusters = cluster_points(points)

    approach_vels = [v for v in velocities if v < -0.1]
    recede_vels   = [v for v in velocities if v > 0.1]

    analytics = {
        'total_objects': num_obj,
        'valid_objects': valid_count,
        'valid_ratio': round(valid_count / num_obj * 100.0, 1) if num_obj > 0 else 100.0,
        'min_range': round(min(ranges), 2) if ranges else 0.0,
        'max_range': round(max(ranges), 2) if ranges else 0.0,
        'avg_range': round(sum(ranges) / len(ranges), 2) if ranges else 0.0,
        'min_vel': round(min(velocities), 2) if velocities else 0.0,
        'max_vel': round(max(velocities), 2) if velocities else 0.0,
        'max_approach_speed': round(abs(min(approach_vels)), 2) if approach_vels else 0.0,
        'max_recede_speed': round(max(recede_vels), 2) if recede_vels else 0.0,
        'cluster_count': len(clusters),
        'timestamp': ts_str
    }

    return {
        'frame_idx': frame_idx,
        'timestamp': ts_str,
        'dummy_val': dummy_val,
        'points': points,
        'clusters': clusters,
        'analytics': analytics
    }

def create_binary_frame(point_tuples, dummy_val=0):
    """
    Encodes point tuples [(x, y, z, vel), ...] into protocol binary format:
    Header: 4B uint32 num_obj + 2B uint16 dummy
    Payload: num_obj * 16B (4x float32 LE)
    """
    num_obj = len(point_tuples)
    header = struct.pack('<IH', num_obj, dummy_val)
    payload = bytearray()
    for x, y, z, vel in point_tuples:
        payload.extend(struct.pack('<4f', float(x), float(y), float(z), float(vel)))
    return header + bytes(payload)

def receive_cartesian_frame(sock, frame_idx=0, keep_running=None):
    """Read one mode-0 record, retaining partial data across socket timeouts."""
    previous_timeout = sock.gettimeout()
    sock.settimeout(0.5)

    def read_bytes(size):
        data = bytearray()
        while len(data) < size:
            if keep_running is not None and not keep_running():
                return None
            try:
                chunk = sock.recv(size - len(data))
            except socket.timeout:
                continue
            if not chunk:
                if data:
                    raise EOFError("Radar disconnected within a Cartesian record")
                return None
            data.extend(chunk)
        return bytes(data)

    try:
        header = read_bytes(HEADER_SIZE)
        if header is None:
            return None
        num_obj, dummy = struct.unpack("<IH", header)
        if num_obj > MAX_SANE_OBJECTS or dummy not in (0, 2):
            raise ValueError(
                "Invalid Cartesian header. Select enetTestMode 0 and reconnect."
            )
        payload = read_bytes(num_obj * BYTES_PER_POINT)
        if payload is None:
            if keep_running is not None and not keep_running():
                return None
            raise EOFError("Radar disconnected before the Cartesian payload")
        return parse_frame_payload(payload, frame_idx=frame_idx, dummy_val=dummy)
    finally:
        sock.settimeout(previous_timeout)


def recv_exact(sock, n_bytes):
    """Reliably receive exactly n_bytes from TCP socket."""
    sock.settimeout(None)
    buffer = bytearray()
    while len(buffer) < n_bytes:
        chunk = sock.recv(n_bytes - len(buffer))
        if not chunk:
            return None
        buffer.extend(chunk)
    return bytes(buffer)

def recv_with_timeout(sock, n_bytes, timeout=0.3):
    """Receive exactly n_bytes from TCP socket with timeout."""
    sock.settimeout(timeout)
    buffer = bytearray()
    while len(buffer) < n_bytes:
        chunk = sock.recv(n_bytes - len(buffer))
        if not chunk:
            raise ConnectionResetError("Socket closed prematurely")
        buffer.extend(chunk)
    return bytes(buffer)

def resync_stream(sock, initial_bytes=b""):
    """
    Scan stream byte-by-byte for next valid 6-byte header:
    - 0 <= num_obj <= MAX_SANE_OBJECTS
    - dummy in (0, 2)
    Returns: (valid_header_bytes, skipped_count)
    """
    buf = bytearray(initial_bytes)
    skipped = 0
    sock.settimeout(2.0)
    while True:
        while len(buf) < HEADER_SIZE:
            try:
                chunk = sock.recv(1)
                if not chunk:
                    return None, skipped
                buf.extend(chunk)
            except (socket.timeout, TimeoutError):
                return None, skipped

        num_obj, dummy_val = struct.unpack('<IH', buf[:HEADER_SIZE])
        if 0 <= num_obj <= MAX_SANE_OBJECTS and dummy_val in (0, 2):
            return bytes(buf[:HEADER_SIZE]), skipped

        del buf[0]
        skipped += 1

class RadarSimulator:
    """
    Dynamic 3D Multi-Target Radar Simulation Engine.
    Generates realistic Cartesian point clouds:
    - Approaching vehicles in lateral lane
    - Receding traffic in opposite lane
    - Crossing pedestrians on margins
    - Stationary streetlights/signs
    - Low-power background clutter
    """
    def __init__(self, fps=30.0):
        self.fps = fps
        self.frame_idx = 0
        self.t = 0.0

    def generate_frame(self):
        self.frame_idx += 1
        dt = 1.0 / self.fps
        self.t += dt

        point_tuples = []

        # 1. Approaching vehicle (x ~ -1.5m, y: 70m -> 10m, v ~ -13.8 m/s = 50 km/h)
        veh1_y = 70.0 - (self.t * 13.88) % 60.0
        veh1_vel = -13.88
        for dx, dy, dz in [(-0.6, -1.5, 0.4), (0.6, -1.5, 0.4), (-0.6, 1.5, 0.6), (0.6, 1.5, 0.6), (0.0, 0.0, 0.8), (0.0, 1.8, 0.3)]:
            point_tuples.append((-1.8 + dx + random.gauss(0, 0.04), veh1_y + dy + random.gauss(0, 0.05), dz + random.gauss(0, 0.03), veh1_vel + random.gauss(0, 0.15)))

        # 2. Receding vehicle (x ~ +2.2m, y: 15m -> 75m, v ~ +11.1 m/s = 40 km/h)
        veh2_y = 15.0 + (self.t * 11.11) % 60.0
        veh2_vel = 11.11
        for dx, dy, dz in [(-0.5, -1.2, 0.4), (0.5, -1.2, 0.4), (-0.5, 1.2, 0.5), (0.5, 1.2, 0.5), (0.0, -1.5, 0.3)]:
            point_tuples.append((2.2 + dx + random.gauss(0, 0.04), veh2_y + dy + random.gauss(0, 0.05), dz + random.gauss(0, 0.03), veh2_vel + random.gauss(0, 0.15)))

        # 3. Pedestrian walking across (x: -5m -> -1m, y ~ 20m, v ~ -1.4 m/s)
        ped_x = -5.0 + (self.t * 1.4) % 6.0
        point_tuples.append((ped_x + random.gauss(0, 0.05), 20.0 + random.gauss(0, 0.05), 1.0 + random.gauss(0, 0.08), -1.4 + random.gauss(0, 0.1)))
        point_tuples.append((ped_x + random.gauss(0, 0.05), 20.0 + random.gauss(0, 0.05), 1.6 + random.gauss(0, 0.05), -1.4 + random.gauss(0, 0.1)))

        # 4. Stationary obstacle / post at x=4.5m, y=32.0m, z=1.2m, v=0
        point_tuples.append((4.5 + random.gauss(0, 0.02), 32.0 + random.gauss(0, 0.02), 1.2 + random.gauss(0, 0.03), 0.0))
        point_tuples.append((4.5 + random.gauss(0, 0.02), 32.0 + random.gauss(0, 0.02), 0.6 + random.gauss(0, 0.03), 0.0))

        # 5. Background clutter returns (2-4 weak noise reflections)
        for _ in range(random.randint(2, 4)):
            nx = random.uniform(-10.0, 10.0)
            ny = random.uniform(5.0, 45.0)
            nz = random.uniform(-0.2, 2.0)
            nv = random.gauss(0, 0.3)
            point_tuples.append((nx, ny, nz, nv))

        bin_data = create_binary_frame(point_tuples, dummy_val=0)
        return parse_frame_payload(bin_data[HEADER_SIZE:], frame_idx=self.frame_idx, dummy_val=0)

class PcapngStreamExtractor:
    """
    Extracts TCP radar streams from PCAPNG packet captures.
    Reassembles TCP segments and reconstructs binary radar frames.
    """
    def __init__(self, pcap_path):
        self.pcap_path = pcap_path

    def extract_tcp_stream(self, target_port=7):
        if not os.path.exists(self.pcap_path):
            return b""
        with open(self.pcap_path, 'rb') as f:
            data = f.read()

        stream = bytearray()
        offset = 0
        total_len = len(data)

        while offset < total_len - 8:
            b_type, b_len = struct.unpack('<II', data[offset:offset+8])
            if b_len < 12 or offset + b_len > total_len:
                break

            if b_type in (0x00000006, 0x00000003): # Enhanced Packet Block or Simple Packet Block
                pkt_data = None
                if b_type == 0x00000006 and b_len >= 32:
                    cap_len = struct.unpack('<I', data[offset+20:offset+24])[0]
                    pkt_data = data[offset+28 : offset+28+cap_len]
                elif b_type == 0x00000003 and b_len >= 16:
                    cap_len = struct.unpack('<I', data[offset+12:offset+16])[0]
                    pkt_data = data[offset+16 : offset+16+cap_len]

                if pkt_data and len(pkt_data) >= 54:
                    # Parse Ethernet (14B) -> IP (20B) -> TCP (20B)
                    eth_type = struct.unpack('!H', pkt_data[12:14])[0]
                    if eth_type == 0x0800: # IPv4
                        ip_hdr = pkt_data[14:]
                        ihl = (ip_hdr[0] & 0x0F) * 4
                        proto = ip_hdr[9]
                        tot_len = struct.unpack('!H', ip_hdr[2:4])[0] if len(ip_hdr) >= 4 else len(ip_hdr)
                        if proto == 6: # TCP
                            tcp_hdr = ip_hdr[ihl:]
                            if len(tcp_hdr) >= 20:
                                sport, dport = struct.unpack('!HH', tcp_hdr[0:4])
                                if target_port in (sport, dport):
                                    doff = ((tcp_hdr[12] >> 4) & 0x0F) * 4
                                    tcp_payload_len = max(0, min(len(tcp_hdr) - doff, tot_len - ihl - doff))
                                    payload = tcp_hdr[doff:doff+tcp_payload_len]
                                    if payload:
                                        stream.extend(payload)
            offset += b_len
        return bytes(stream)

    def extract_frames(self, target_port=7):
        stream = self.extract_tcp_stream(target_port=target_port)
        if not stream:
            return []

        # Find best candidate dummy_val
        best_cand = 0
        best_bytes = -1
        for cand in (0, 2):
            idx = 0
            total_bytes = 0
            while idx + HEADER_SIZE <= len(stream):
                num_obj, dummy = struct.unpack('<IH', stream[idx:idx+HEADER_SIZE])
                if dummy == cand and 0 <= num_obj <= MAX_SANE_OBJECTS:
                    payload_len = num_obj * BYTES_PER_POINT
                    if idx + HEADER_SIZE + payload_len <= len(stream):
                        total_bytes += HEADER_SIZE + payload_len
                        idx += HEADER_SIZE + payload_len
                        continue
                idx += 1
            if total_bytes > best_bytes:
                best_bytes = total_bytes
                best_cand = cand

        frames = []
        idx = 0
        while idx + HEADER_SIZE <= len(stream):
            num_obj, dummy = struct.unpack('<IH', stream[idx:idx+HEADER_SIZE])
            if dummy == best_cand and 0 <= num_obj <= MAX_SANE_OBJECTS:
                payload_len = num_obj * BYTES_PER_POINT
                if idx + HEADER_SIZE + payload_len <= len(stream):
                    payload = stream[idx+HEADER_SIZE : idx+HEADER_SIZE+payload_len]
                    frame = parse_frame_payload(payload, frame_idx=len(frames)+1, dummy_val=dummy)
                    frames.append(frame)
                    idx += HEADER_SIZE + payload_len
                    continue
            idx += 1
        return frames

class CsvReplayReader:
    """Reads previously recorded radar CSV logs and reconstructs frames."""
    def __init__(self, csv_path):
        self.csv_path = csv_path

    def load_frames(self):
        import csv
        if not os.path.exists(self.csv_path):
            return []

        frames = []
        curr_frame_idx = None
        curr_points = []
        curr_ts = None

        with open(self.csv_path, 'r', newline='', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    f_idx = int(row['frame_idx'])
                    if curr_frame_idx is not None and f_idx != curr_frame_idx:
                        # Finalize previous frame
                        frame = {
                            'frame_idx': curr_frame_idx,
                            'timestamp': curr_ts or datetime.now().isoformat(),
                            'dummy_val': 0,
                            'points': curr_points,
                            'clusters': cluster_points(curr_points),
                            'analytics': {
                                'total_objects': len(curr_points),
                                'valid_objects': sum(1 for p in curr_points if p['is_valid']),
                                'valid_ratio': round(sum(1 for p in curr_points if p['is_valid'])/len(curr_points)*100, 1) if curr_points else 100,
                                'min_range': min((p['range'] for p in curr_points if p['range']), default=0.0),
                                'max_range': max((p['range'] for p in curr_points if p['range']), default=0.0),
                                'avg_range': round(sum(p['range'] for p in curr_points if p['range'])/len(curr_points), 2) if curr_points else 0.0,
                                'min_vel': min((p['vel'] for p in curr_points if p['vel'] is not None), default=0.0),
                                'max_vel': max((p['vel'] for p in curr_points if p['vel'] is not None), default=0.0),
                                'max_approach_speed': abs(min((p['vel'] for p in curr_points if p['vel'] and p['vel'] < -0.1), default=0.0)),
                                'max_recede_speed': max((p['vel'] for p in curr_points if p['vel'] and p['vel'] > 0.1), default=0.0),
                                'cluster_count': 0
                            }
                        }
                        frame['analytics']['cluster_count'] = len(frame['clusters'])
                        frames.append(frame)
                        curr_points = []

                    curr_frame_idx = f_idx
                    curr_ts = row.get('timestamp')
                    x = float(row['x_m'])
                    y = float(row['y_m'])
                    z = float(row['z_m'])
                    vel = float(row['velocity_mps'])
                    rng = float(row.get('range_m', math.sqrt(x*x + y*y + z*z)))
                    az = float(row.get('azimuth_deg', math.degrees(math.atan2(x, y)) if y!=0 or x!=0 else 0.0))
                    el = float(row.get('elevation_deg', 0.0))
                    is_valid = row.get('is_valid', 'True').strip().lower() == 'true'
                    issues = row.get('issues', '').split(';') if row.get('issues') else []

                    curr_points.append({
                        'id': int(row.get('obj_idx', len(curr_points))),
                        'x': round(x, 4), 'y': round(y, 4), 'z': round(z, 4),
                        'vel': round(vel, 4), 'range': round(rng, 4),
                        'azimuth': round(az, 2), 'elevation': round(el, 2),
                        'is_valid': is_valid, 'issues': issues, 'raw_hex': ''
                    })
                except Exception:
                    continue

        if curr_frame_idx is not None and curr_points:
            frame = {
                'frame_idx': curr_frame_idx,
                'timestamp': curr_ts or datetime.now().isoformat(),
                'dummy_val': 0,
                'points': curr_points,
                'clusters': cluster_points(curr_points),
                'analytics': {
                    'total_objects': len(curr_points),
                    'valid_objects': sum(1 for p in curr_points if p['is_valid']),
                    'valid_ratio': round(sum(1 for p in curr_points if p['is_valid'])/len(curr_points)*100, 1) if curr_points else 100,
                    'min_range': min((p['range'] for p in curr_points if p['range']), default=0.0),
                    'max_range': max((p['range'] for p in curr_points if p['range']), default=0.0),
                    'avg_range': round(sum(p['range'] for p in curr_points if p['range'])/len(curr_points), 2) if curr_points else 0.0,
                    'min_vel': min((p['vel'] for p in curr_points if p['vel'] is not None), default=0.0),
                    'max_vel': max((p['vel'] for p in curr_points if p['vel'] is not None), default=0.0),
                    'max_approach_speed': abs(min((p['vel'] for p in curr_points if p['vel'] and p['vel'] < -0.1), default=0.0)),
                    'max_recede_speed': max((p['vel'] for p in curr_points if p['vel'] and p['vel'] > 0.1), default=0.0),
                    'cluster_count': 0
                }
            }
            frame['analytics']['cluster_count'] = len(frame['clusters'])
            frames.append(frame)

        return frames
