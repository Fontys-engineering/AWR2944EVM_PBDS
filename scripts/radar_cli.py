"""Send commands or a configuration file to the AWR2944 CLI UART."""

import argparse
import math
import os
from pathlib import Path
import re
import sys
import time


PROMPT = "mmwDemo:/>"
CONTROL_BYTES = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def send_command(port, command, char_delay, timeout):
    line = command.encode("ascii") + b"\n"
    if char_delay:
        for byte in line[:-1]:
            port.write(bytes((byte,)))
            time.sleep(char_delay)
        port.write(b"\n")
    else:
        port.write(line)

    pending = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pending += port.read(port.in_waiting or 1)
        while b"\n" in pending:
            raw, _, pending = pending.partition(b"\n")
            deadline = time.monotonic() + timeout
            reply = raw.decode("ascii", errors="backslashreplace").strip().removeprefix(PROMPT).strip()
            if not reply or reply == command:
                continue
            printable = CONTROL_BYTES.sub(lambda match: f"\\x{ord(match[0]):02x}", reply)
            print(f"  {printable}", flush=True)
            if reply == "Done":
                return True
            if re.fullmatch(r"Error\s+-?\d+", reply) or "not recognized as a CLI command" in reply:
                return False
    raise TimeoutError(f"Timeout after {timeout:g}s waiting for a reply to {command!r}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    default_port = "COM6" if os.name == "nt" else "/dev/ttyACM0"
    parser.add_argument("-p", "--port", default=os.environ.get("RADAR_PORT") or default_port,
                        help=f"CLI serial port (default RADAR_PORT or {default_port})")
    parser.add_argument("-b", "--baud", type=int, default=115200, help="baud rate (default 115200)")
    parser.add_argument("-t", "--timeout", type=float, default=30,
                        help="reply line timeout in seconds (default %(default)s)")
    parser.add_argument("-d", "--delay", type=float, default=0.1,
                        help="pause after each reply in seconds (default 0.1)")
    parser.add_argument("-c", "--char-delay", type=float, default=0.001,
                        help="pause after each character in seconds (default 0.001, 0 sends the whole line)")
    parser.add_argument("-k", "--keep-going", action="store_true", help="continue after a radar error reply")
    parser.add_argument("-f", "--file", type=Path, help="radar configuration file")
    parser.add_argument("--no-start", action="store_true", help="skip sensorStart commands in the file")
    parser.add_argument("command", nargs="*", help="a single radar command and its arguments")
    args = parser.parse_args(argv)
    if bool(args.file) == bool(args.command):
        parser.error("provide either --file or a radar command")
    if args.no_start and args.file is None:
        parser.error("--no-start requires --file")
    if (args.baud <= 0 or args.timeout <= 0 or args.delay < 0 or args.char_delay < 0
            or not all(math.isfinite(value) for value in (args.timeout, args.delay, args.char_delay))):
        parser.error("baud and timeout must be positive, and delays must be finite and nonnegative")

    if args.file is not None:
        try:
            lines = args.file.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeError) as error:
            parser.exit(1, f"Could not read {args.file}: {error}\n")
        commands = []
        for line in lines:
            words = line.partition("%")[0].split()
            if words and not (args.no_start and words[0] == "sensorStart"):
                commands.append(" ".join(words))
    else:
        commands = [" ".join(args.command)]

    if not commands or any(not command.strip() for command in commands):
        parser.error("no commands to send")
    if any(not command.isascii() or not command.isprintable() for command in commands):
        parser.error("radar commands must contain printable ASCII only")

    try:
        import serial
    except ImportError:
        parser.exit(1, "Install pySerial with: python -m pip install pyserial\n")

    failed = False
    try:
        with serial.Serial(port=args.port, baudrate=args.baud, timeout=min(0.1, args.timeout),
                           write_timeout=args.timeout) as port:
            port.reset_input_buffer()
            for command in commands:
                print(f"> {command}", flush=True)
                if not send_command(port, command, args.char_delay, args.timeout):
                    failed = True
                    if not args.keep_going:
                        print(f"Stopped at {command!r}", file=sys.stderr)
                        break
                time.sleep(args.delay)
    except TimeoutError as error:
        print(error, file=sys.stderr)
        return 1
    except serial.SerialException as error:
        print(f"Serial error on {args.port}: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
