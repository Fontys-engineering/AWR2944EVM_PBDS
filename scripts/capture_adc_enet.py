#!/usr/bin/env python3
"""Receive and save complete ADC1 chirp records from Ethernet mode 2."""

import argparse
import socket
import struct
from pathlib import Path


HEADER = struct.Struct("<4sIHHBBHI")
MAX_PAYLOAD = 8960


def read_exact(conn, size):
    data = bytearray()
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        if not chunk:
            if data:
                raise EOFError("connection ended within a record")
            return None
        data.extend(chunk)
    return data


def read_record(conn):
    header = read_exact(conn, HEADER.size)
    if header is None:
        return None
    magic, frame, chirp, samples, rx_mask, fmt, chirps, size = HEADER.unpack(header)
    if (
        magic != b"ADC1"
        or fmt != 1
        or not 1 <= rx_mask <= 0x0F
        or samples == 0 or samples % 2
        or chirp >= chirps
        or not 0 < size <= MAX_PAYLOAD
        or size != 2 * samples * rx_mask.bit_count()
    ):
        raise ValueError("invalid ADC1 header; select enetTestMode 2 on the radar")
    payload = read_exact(conn, size)
    if payload is None:
        raise EOFError("connection ended before the ADC payload")
    return header + payload, frame, chirp, chirps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new file for framed ADC1 records")
    parser.add_argument("--bind", default="0.0.0.0", help="PC interface address")
    parser.add_argument("--port", type=int, default=7)
    parser.add_argument("--records", type=int, default=0, help="stop after N records (0 runs until Ctrl+C)")
    args = parser.parse_args()
    if args.records < 0:
        parser.error("--records must be nonnegative")

    received = discontinuities = 0
    next_record = None
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((args.bind, args.port))
        listener.listen(1)
        with args.output.open("xb") as output:
            print(f"Listening on {args.bind}:{args.port}", flush=True)
            try:
                while not args.records or received < args.records:
                    conn, _ = listener.accept()
                    with conn:
                        try:
                            while not args.records or received < args.records:
                                record = read_record(conn)
                                if record is None:
                                    break
                                data, frame, chirp, chirps = record
                                if next_record is not None and (frame, chirp) != next_record:
                                    discontinuities += 1
                                if chirp + 1 == chirps:
                                    next_record = ((frame + 1) & 0xFFFFFFFF, 0)
                                else:
                                    next_record = (frame, chirp + 1)
                                output.write(data)
                                received += 1
                        except (ValueError, EOFError, ConnectionError) as error:
                            print(error, flush=True)
            except KeyboardInterrupt:
                pass
    print(f"Saved {received} chirp records with {discontinuities} discontinuities")


if __name__ == "__main__":
    main()
