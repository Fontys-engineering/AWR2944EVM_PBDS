#!/usr/bin/env python3
"""Live view of the plasma PoC records (enetTestMode 1, Doc/09 M1/M2).

The board is the TCP client: start this first, then on the radar CLI
  enetStreamCfg 1 <this PC's IPv4 octets>
  enetTestMode 1
  plasmaGeom <flangeM> <wallM> <searchM> [<plasmaM>]
  sensorStart
Shows the range profile (and the steered profile with plasmaSteer) with the
flange / plasma / wall markers, and prints one line per second.

  python plasma_live.py [--bind 0.0.0.0] [--port 7] [--text]
"""

import argparse
import socket
import time

from live_stream import read_records


def line(rec):
    p = rec.get("peaks")
    head = f"frame {rec['frame']:6d} seq {rec['sequence']:6d} drops {rec['producer_drops']} " \
           f"[{','.join(rec['flag_names'])}]"
    if not p:
        return head + "  (no plasmaGeom)"
    parts = [f"{n} {p[n]['range_m']:.3f}m {p[n]['db']:.1f}dB" if p[n]["valid"] else f"{n} -"
             for n in ("flange", "plasma", "wall")]
    excess = p["plasma"]["db"] - p["roi_median_db"] if p["plasma"]["valid"] else float("nan")
    return f"{head}  {' | '.join(parts)}  excess {excess:.1f}dB steer {p['steer_deg']:.1f}deg"


class Plot:
    def __init__(self):
        import matplotlib.pyplot as plt
        self.plt = plt
        plt.ion()
        self.fig, self.ax = plt.subplots(figsize=(9, 5))
        self.raw, = self.ax.plot([], [], label="range profile (detMatrix, 0 Doppler)")
        self.steer, = self.ax.plot([], [], label="steered beam")
        self.marks = {n: self.ax.axvline(0, ls="--", color=c, label=n, visible=False)
                      for n, c in (("flange", "tab:gray"), ("plasma", "tab:red"), ("wall", "black"))}
        self.ax.set_xlabel("range [m]")
        self.ax.set_ylabel("level [dB]")
        self.ax.legend(loc="upper right")

    def update(self, rec):
        for art, key in ((self.raw, "range_profile"), (self.steer, "steered_profile")):
            prof = rec.get(key)
            art.set_data(prof["range_m"], prof["db"]) if prof else art.set_data([], [])
        peaks = rec.get("peaks") or {}
        for name, mark in self.marks.items():
            pk = peaks.get(name)
            mark.set_visible(bool(pk and pk["valid"]))
            if pk and pk["valid"]:
                mark.set_xdata([pk["range_m"]] * 2)
        self.ax.set_title(line(rec), fontsize=8)
        self.ax.relim()
        self.ax.autoscale_view()
        self.plt.pause(0.001)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=7)
    ap.add_argument("--text", action="store_true", help="no plot, print only")
    args = ap.parse_args()

    plot = None
    if not args.text:
        try:
            plot = Plot()
        except ImportError:
            print("matplotlib not installed, printing only")

    with socket.create_server((args.bind, args.port)) as srv:
        while True:
            print(f"waiting for the radar on {args.bind}:{args.port} ...")
            conn, addr = srv.accept()
            print(f"connected: {addr[0]}")
            last_print = 0.0
            with conn:
                try:
                    for kind, rec in read_records(conn):
                        if kind != "plasma":
                            continue
                        if plot:
                            plot.update(rec)
                        if time.monotonic() - last_print >= 1.0:
                            print(line(rec))
                            last_print = time.monotonic()
                except (ConnectionError, EOFError, ValueError) as err:
                    print(f"stream ended: {err}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
