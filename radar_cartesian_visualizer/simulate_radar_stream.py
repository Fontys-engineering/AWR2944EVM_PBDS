#!/usr/bin/env python3
"""
TI mmWave Radar Network Replay & Stream Simulator
=================================================
Simulates physical TI AWR294x radar hardware transmitting radar telemetry
from PCAPNG capture files or real-time physics over TCP (default port 7).
"""

import sys
import os
import time
import socket
import argparse
import struct
from radar_protocol import PcapngStreamExtractor, RadarSimulator, create_binary_frame, BYTES_PER_POINT, HEADER_SIZE

class Colors:
    RESET   = "\033[0m"
    BOLD    = "\033[1m"
    DIM     = "\033[2m"
    RED     = "\033[91m"
    GREEN   = "\033[92m"
    YELLOW  = "\033[93m"
    CYAN    = "\033[96m"
    MAGENTA = "\033[95m"

def simulate_radar_stream(pcap_path, host='127.0.0.1', port=7, fps=20.0, loop=False):
    if not os.path.exists(pcap_path):
        print(f"{Colors.RED}[!] Error: File '{pcap_path}' not found.{Colors.RESET}")
        return False

    print(f"[{Colors.CYAN}*{Colors.RESET}] Loading capture: {Colors.BOLD}{pcap_path}{Colors.RESET}...")
    extractor = PcapngStreamExtractor(pcap_path)
    frames = extractor.extract_frames(target_port=port)
    if not frames:
        frames = extractor.extract_frames(target_port=7)

    if not frames:
        print(f"{Colors.RED}[!] No radar frames extracted from '{pcap_path}'.{Colors.RESET}")
        return False

    total_points = sum(len(f['points']) for f in frames)
    print(f"[{Colors.GREEN}+{Colors.RESET}] Loaded {Colors.BOLD}{len(frames)}{Colors.RESET} frames ({total_points} Cartesian radar points).")

    binary_frames = []
    for f in frames:
        num_obj = len(f['points'])
        dummy = f.get('dummy_val', 0)
        hdr = struct.pack('<IH', num_obj, dummy)
        pts_bytes = bytearray()
        for p in f['points']:
            x = p['x'] if p['x'] is not None else 0.0
            y = p['y'] if p['y'] is not None else 0.0
            z = p['z'] if p['z'] is not None else 0.0
            v = p['vel'] if p['vel'] is not None else 0.0
            pts_bytes.extend(struct.pack('<4f', x, y, z, v))
        binary_frames.append(hdr + bytes(pts_bytes))

    print(f"[{Colors.YELLOW}*{Colors.RESET}] Connecting to receiver server at {host}:{port} ...")
    delay = 1.0 / max(1.0, fps)

    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.connect((host, port))
                print(f"{Colors.BOLD}{Colors.GREEN}[+] CONNECTED to receiver! Streaming telemetry at {fps} FPS...{Colors.RESET}")

                for idx, b_frame in enumerate(binary_frames):
                    t0 = time.time()
                    sock.sendall(b_frame)
                    num_pts = (len(b_frame) - HEADER_SIZE) // BYTES_PER_POINT
                    if idx % 20 == 0 or idx == len(binary_frames) - 1:
                        print(f"  -> Transmitted Frame #{idx+1:04d}/{len(binary_frames)} ({num_pts} Cartesian points, {len(b_frame)}B)")
                    dt = time.time() - t0
                    time.sleep(max(0.001, delay - dt))

                print(f"{Colors.GREEN}[+] Replay complete ({len(binary_frames)} frames transmitted).{Colors.RESET}")

        except ConnectionRefusedError:
            print(f"{Colors.RED}[!] Connection refused at {host}:{port}. Is the receiver server running? Retrying in 2s...{Colors.RESET}")
            time.sleep(2.0)
            continue
        except (ConnectionResetError, BrokenPipeError):
            print(f"{Colors.RED}[!] Receiver disconnected during replay.{Colors.RESET}")

        if not loop:
            break
        print(f"[{Colors.CYAN}*{Colors.RESET}] Looping stream replay in 1 second...")
        time.sleep(1.0)

    return True

def main():
    parser = argparse.ArgumentParser(description="TI mmWave Radar Network Replay & Stream Simulator")
    parser.add_argument("--pcap", default="ethernetTestData.pcapng", help="PCAPNG capture file to stream")
    parser.add_argument("--host", default="127.0.0.1", help="Receiver IP address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=7, help="Radar TCP port (default: 7)")
    parser.add_argument("--fps", type=float, default=20.0, help="Frames per second transmission rate")
    parser.add_argument("--loop", action="store_true", help="Loop playback indefinitely")

    args = parser.parse_args()

    # Resolve pcap path relative to script directory
    base_dir = os.path.dirname(os.path.abspath(__file__))
    pcap_path = args.pcap if os.path.isabs(args.pcap) else os.path.join(base_dir, args.pcap)

    simulate_radar_stream(pcap_path, host=args.host, port=args.port, fps=args.fps, loop=args.loop)

if __name__ == '__main__':
    main()
