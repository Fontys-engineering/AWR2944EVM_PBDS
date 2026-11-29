#!/usr/bin/env python3
"""
TI mmWave Radar TCP Receiver, Parser & Data Integrity Analyzer
=============================================================
Connects to TI AWR294x mmWave Radar streaming over Ethernet CPSW (TCP port 7).
Parses Cartesian point clouds (DPIF_PointCloudCartesian: x, y, z, velocity).
Performs real-time data integrity verification, coordinate math, and CSV logging.
"""

import socket
import struct
import math
import time
import os
import sys
import csv
from datetime import datetime

import radar_protocol
from radar_protocol import (
    DEFAULT_HOST, DEFAULT_PORT, MAX_SANE_OBJECTS, HEADER_SIZE, BYTES_PER_POINT,
    parse_frame_payload, validate_point, receive_cartesian_frame
)

HOST = '0.0.0.0'
PORT = 7
LOG_TO_CSV = True
CSV_FILENAME = 'radar_points_log.csv'
MAX_DISPLAY_POINTS = 10

if sys.platform.startswith('win'):
    os.system('')
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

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

def print_banner():
    print(f"{Colors.BOLD}{Colors.CYAN}" + "="*78)
    print("      TI mmWave AWR294x RADAR TCP RECEIVER & CARTESIAN ANALYZER")
    print("="*78 + f"{Colors.RESET}")
    print(f"[*] Binding:          {HOST}:{PORT}")
    print(f"[*] Wire Protocol:    4B uint32 num_obj + 2B dummy, then N * 16B (4x float32)")
    print(f"[*] Coordinate Frame: Cartesian (x=lateral, y=forward, z=elevation, v=Doppler)")
    print(f"[*] CSV Logging:      {'ENABLED (' + CSV_FILENAME + ')' if LOG_TO_CSV else 'DISABLED'}")
    print("-" * 78)

def main():
    print_banner()

    csv_file = None
    csv_writer = None
    if LOG_TO_CSV:
        file_exists = os.path.exists(CSV_FILENAME)
        csv_file = open(CSV_FILENAME, mode='a', newline='')
        csv_writer = csv.writer(csv_file)
        if not file_exists:
            csv_writer.writerow([
                "timestamp", "frame_idx", "obj_idx",
                "x_m", "y_m", "z_m", "velocity_mps",
                "range_m", "azimuth_deg", "elevation_deg",
                "is_valid", "issues"
            ])

    frame_count = 0
    total_points = 0
    total_valid = 0

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_sock:
            server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server_sock.bind((HOST, PORT))
            server_sock.listen(1)
            print(f"{Colors.GREEN}[+] Listening for incoming TCP connection on {HOST}:{PORT}...{Colors.RESET}")

            while True:
                conn, addr = server_sock.accept()
                print(f"\n{Colors.BOLD}{Colors.GREEN}[+] Radar Connected from: {addr[0]}:{addr[1]}{Colors.RESET}")

                try:
                    while True:
                        frame = receive_cartesian_frame(conn, frame_idx=frame_count + 1)
                        if frame is None:
                            break
                        frame_count += 1
                        pts = frame['points']
                        a = frame['analytics']

                        total_points += len(pts)
                        total_valid += a['valid_objects']

                        print(f"[{frame['timestamp'][11:23]}] Frame #{frame_count:05d} | "
                              f"Objects: {Colors.BOLD}{len(pts):2d}{Colors.RESET} | "
                              f"Range: {a['min_range']:4.1f}m..{a['max_range']:4.1f}m | "
                              f"MaxApp: {a['max_approach_speed']:4.1f}m/s | "
                              f"Clusters: {a['cluster_count']}")

                        if csv_writer and pts:
                            for p in pts:
                                csv_writer.writerow([
                                    frame['timestamp'], frame_count, p['id'],
                                    p['x'], p['y'], p['z'], p['vel'],
                                    p['range'], p['azimuth'], p['elevation'],
                                    p['is_valid'], ";".join(p['issues'])
                                ])
                            csv_file.flush()

                except (ConnectionError, EOFError, ValueError) as error:
                    print(f"{Colors.RED}[!] Radar stream ended: {error}{Colors.RESET}")
                finally:
                    conn.close()

    except KeyboardInterrupt:
        print(f"\n{Colors.YELLOW}[*] Shutting down receiver...{Colors.RESET}")
    finally:
        if csv_file:
            csv_file.close()
        print(f"[*] Summary: {frame_count} frames received, {total_points} Cartesian points processed.")

if __name__ == '__main__':
    main()
