# AWR2944 development MEP7_EE02 SEPT26

This repository contains the source code of the AWR2944 EVM board for the MEP7_EE02 Plasma boundary detector system design and integration project.

Previous work was done by Petri Miettinen. Original README.md moved to [Docs](Doc/README.md).

Current work is for september 2026 S7 project. This branch based on Petri's work and is being developed towards measurement of magnetized plasma beams.

Main project contact :

* Chris Lee - c.lee@fontys.nl

Current maintainers/developers for this branch:

* Vlad Nepriakhin - v.nepriakhin@student.fontys.nl
* Mete Han Keskin - m.keskin@student.fontys.nl

Prev maintainers/developers:

* Petri Miettinen - p.miettinen@student.fontys.nl

## Getting started (WIP)

Relevant documentation can be found in Doc directory. This repository will be developed with Windows and Linux systems, therefore some path's may differ. Please open an issue for those.

## Building


Requirements: CCS 20.3 with its default compilers (TI Arm Clang 4.0.3, C6000 8.5.0) and the SysConfig it ships with. All SDKs are in `Dependencies/`; nothing else needs to be installed.

**Command line (Windows and Linux):**

```sh
make            # -> out/Radar_Program.appimage
make mss        # or: make dss / make syscfg / make clean
make V=1        # show full compiler command lines
```

On Windows use the gmake that comes with CCS (`C:/ti/ccs2030/ccs/utils/bin/gmake`). `host.mk` detects the OS and expects CCS in `~/ti/ccs2030` or `C:/ti/ccs2030`. If yours is somewhere else, create a `local.mk` (git-ignored) with e.g. `CCS_PATH = /opt/ti/ccs2030/ccs`.

**CCS:** import `Radar_Program_dss` and `Radar_Program_mss` and build `Radar_Program_mss` (it builds the DSS first). The image ends up in `Radar_Program_mss/Debug/Radar_Program_Debug.appimage`.

The project files and the Makefile use the same flags; if you change one (defines, include paths, libraries), change the other too. `Dependencies/sysconfig_1.28.0` is a Windows-only copy and is no longer used by either build.
The SYSCONFIG packaged with CCS is used for both OSes.

The active MSS configuration is `Radar_Program_mss/mss/mss.syscfg`, which includes the Ethernet, GPIO, IPC, EDMA and MPU settings from `mss_enet.syscfg`. Make and both CCS configurations use `mss.syscfg`; `mss_enet.syscfg` is retained as a reference. The CCS SysConfig tool uses `scripts/ccs_sysconfig.cjs`: file-list queries stay per-core, while actual generation includes MSS and DSS together for IPC. The active SysConfig files stay enabled so CCS compiles and links their generated C sources. Edit `mss.syscfg` for further configuration changes.

**NOTE:** instead of manually loading compiled code with "project-less debug, load program..", now you can reset, then run auto-launch in debug which will load the last compiled code, cpu reset mss and dss and then press continue.

### Ethernet ADC streaming test

The MSS Debug prebuild and command-line build rebuild the SDK lwIP adapter. It preserves completed software TCP/UDP checksums, including a valid zero TCP checksum, instead of requesting hardware offload. The rebuilt debug library is included with this change.

ADC batches use nonblocking `netconn_write_partly` and retain their byte offset until complete. Retries yield for 1 ms; two seconds without accepted bytes closes the connection and restarts on a whole-record boundary. Accepted bytes mean lwIP accepted the data, not that the PC application processed it.

The visualizer drains the socket independently of FFT/browser work. Its 256-record processing queue drops newest whole records when full. This keeps reception moving but does not guarantee lossless ADC recording. `/api/status` exposes `live_receiver` receive, processing, deliberate-drop and error counters.

To test: build/load both Debug cores (or `out/Radar_Program.appimage`), restart the updated visualizer, then run ADC capture. Record the test duration, `enetStats`, `/api/status` and a new Wireshark capture if it stalls. TCP ACKs remain cumulative; one ACK for every write is not required.

Local regressions: `python -m unittest discover -s scripts/tests -v` (host C compiler or WSL cc required), and `radar_cartesian_visualizer/.venv/Scripts/python -m unittest discover -s radar_cartesian_visualizer -v`.

---

# Architecture Docs

These docs explain how the TI derived radar firmware in `Radar_Software` works on commit `e920574aaa4f350b3e5566a57cdbadaebd04d2a5` of `RPS_Fix_Compilation` branch and what they're being developed into.

Beware that some error's in the structure may exist. Open an issue if spotted or contact devs.

Relevant technical documentation can be found in the [00_index.md](Doc/00_index.md) file. Pick a nice markdown reader, I recommend using MarkText, its pretty neat.


