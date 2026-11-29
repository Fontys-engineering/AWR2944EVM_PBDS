# TI mmWave AWR294x Radar Cockpit Visualizer

Real-time visualizer for TI AWR294x Cartesian, plasma test, and raw ADC1 streams over Ethernet CPSW (TCP port 7).

Includes a dual-canvas web cockpit (2D Bird's Eye View + 3D WebGL Point Cloud + Elevation + Range-Doppler Matrix), multi-mode data hub (Live TCP, Simulation, PCAPNG Replay, CSV Logging/Replay), and optional native desktop Tkinter interface.

---

## 🎯 Cartesian Coordinate Frame & Telemetry Format

The radar sensor sits at origin `(0, 0, 0)`:

| Coordinate | Direction | Unit | Description |
| :--- | :--- | :--- | :--- |
| **X** | Lateral | meters | **Negative = Left**, **Positive = Right** relative to radar boresight |
| **Y** | Longitudinal | meters | **Forward distance** from radar into scene (`Y >= 0`) |
| **Z** | Vertical | meters | **Negative = Below**, **Positive = Above** radar antenna plane |
| **Velocity (V)**| Radial | m/s | **Negative = Approaching** radar, **Positive = Receding** away |

### Derived Spherical Coordinates
- **Slant Range:** $R = \sqrt{X^2 + Y^2 + Z^2}$
- **Azimuth ($\theta$):** $\arctan2(X, Y)$ in degrees ($-90^\circ$ left to $+90^\circ$ right)
- **Elevation ($\phi$):** $\arcsin(Z / R)$ in degrees ($-90^\circ$ down to $+90^\circ$ up)

### Binary Wire Protocol (Ethernet CPSW TCP Port 7)
1. **Header (6 bytes):**
   - `4 Bytes` (uint32 LE): `num_obj` (number of detected 3D Cartesian targets)
   - `2 Bytes` (uint16 LE): `dummy_val` (subframe index: `0x0000` or `0x0002`)
2. **Payload ($N \times 16$ bytes):**
   - Each detection is 16 bytes consisting of 4 little-endian IEEE-754 32-bit floats:
   $$\begin{bmatrix} X & Y & Z & V \end{bmatrix}$$

---

## 🖥️ Cockpit Visualizer Views

| Viewport | Mode | Features |
| :--- | :--- | :--- |
| **◫ Dual Split** | 2D + 3D | Synchronized side-by-side Bird's Eye View planar scope and 3D WebGL Frustum |
| **◎ Bird's Eye View (BEV)** | 2D Canvas | Top-down Planar Scope with concentric range rings, azimuth sector rays, Doppler velocity vector arrows, spatial cluster bounding boxes, phosphor sweep beam, and hover target inspection |
| **❖ 3D Point Cloud** | WebGL | Full 3D interactive frustum with mouse orbit/zoom/pan, ground plane grid, 3D velocity vectors, spatial bounding boxes, and depth shading |
| **⬒ Elevation Profile** | 2D Canvas | Height (Z) vs Forward Range (Y) side profile with ground plane zero-line ($Z=0$), elevation thresholds, and obstacle height clearance |
| **☲ Range-Doppler Matrix**| 2D Canvas | Forward Range (Y) vs Radial Velocity (V) matrix separating stationary clutter ($V=0$) from approaching ($V < 0$, cyan) and receding ($V > 0$, amber) dynamic targets |

### Side Analytics & Cartesian Table
- **Real-Time Stat Cards:** Min Range, Max Range, Average Range, Max Approach Speed, Max Recede Speed, Valid Ratio (%), Bandwidth (KB/s).
- **Segmented Object Clusters:** Spatial Euclidean clustering with 3D bounding box dimensions ($dx, dy, dz$), centroid $(X, Y, Z)$, and average velocity.
- **Cartesian Detections Table:** Real-time table displaying ID, X (m), Y (m), Z (m), Slant Range (m), Azimuth (°), Doppler Velocity (m/s), and PASS/WARN status. Click any row to focus and highlight target across all viewports.

---

## 🚀 Quick Start Guide

### 1. Standalone Browser Open (Zero Python dependencies)
Open [`visualizer_ui.html`](visualizer_ui.html) directly in any web browser (Chrome, Edge, Firefox, Brave):
- Click **`⚡ DEMO`** in the top HUD to immediately generate a dynamic multi-target Cartesian simulation in the browser.
- Click **`⚙ SERVER`** to set the WebSocket target IP/port (defaults to `127.0.0.1:8080` if opened as a local `file:///` file).

### 2. High-Performance Simulation Mode
Launches the single-port server and automatically opens the browser at `http://localhost:8080`:
```bash
python radar_visualizer.py --mode sim
```
*Or double-click `start_sim.bat`.*

### 3. Live Hardware Stream (Physical TI AWR294x Radar)

Select `enetTestMode 0` on the MSS CLI for Cartesian plots. Start `start_live.bat`
before starting the radar. Open `http://localhost:8080` for the dashboard.

The current firmware sends one record per write. Each record contains a 4-byte
little-endian object count, a 2-byte dummy value (`2`), and 16 bytes per point
(`x`, `y`, `z`, `velocity`, little-endian float32). A five-object record is 86 bytes.
The TDM object limit is 500. The receiver also accepts the older dummy value `0`.

The live receiver reads all three formats on one listener. Records can span TCP
packets or share one packet; an incomplete record is discarded on disconnect.
Invalid headers close the connection so firmware can reconnect on a clean stream.
Only the Cartesian view supports simulation, PCAP replay, CSV replay, and CSV logging.
Listens on TCP port 7 for radar hardware connections:
```bash
python radar_visualizer.py --mode live --host 0.0.0.0 --port 7
```
*Or double-click `start_live.bat`.*

### Mode 1: Plasma diagnostics

Select `enetTestMode 1`. The dashboard switches to **PLASMA TEST** and displays
the sequence, frame, producer-drop count, and test header metadata. The current
firmware sends zero sections, so the displayed frequency, cycles, and flags are
dummy values, not measurements.

### Mode 2: Range–time heatmap from raw ADC1

Live mode, including `start_live.bat`, automatically loads the project reference
`../FREAK/DIFFER_campaign/cfg/plasma_capture.cfg` for ADC range and frame timing, regardless of the
working directory. The console prints the selected file. If the radar uses a
different configuration, supply its exact file with `--adc-cfg` (also accepted by
`start_live.bat`). ADC1 carries sample geometry, but not RF slope or sample rate,
so the visualizer cannot discover a changed RF profile from the stream. This
host-side default does not configure or restart the radar.
The Windows launcher uses `.venv\Scripts\python.exe` in the visualizer folder
when available, so its installed NumPy dependency is used consistently.

Install the range-processing dependency and launch with the **exact radar cfg**:

```powershell
python -m pip install -r radar_cartesian_visualizer/requirements-adc.txt
python radar_cartesian_visualizer/radar_visualizer.py --mode live --host 192.168.1.10 --port 7 --adc-cfg ../FREAK/DIFFER_campaign/cfg/plasma_capture.cfg
```

The example cfg is a reference for RF geometry only. To stream raw ADC over TCP,
configure the radar with `enetTestMode 2`, `enetStreamCfg 1 192 168 1 10`,
single-subframe real ADC, `adcbufCfg -1 1 1 1 1`, and initially
`lvdsStreamCfg -1 0 0 0`. The sensor must be stopped before entering or leaving
mode 2. Do not also run `scripts/capture_adc_enet.py` or another listener on port 7.

The **ADC RANGE–TIME** view fills a 15-second window left to right and clears
at each new window. Pause freezes the picture only: TCP reception and missing-
chirp tracking continue. Resume jumps to the current sweep. Y is 0–4 m, but
the provided example cfg has only **2.96 m unambiguous range**; the region above
that is gray, not a measured 4 m. To measure 4 m, use a physically suitable cfg
and pass that same cfg to `--adc-cfg`. Blue, green, yellow, orange, red represent
increasing strength on a fixed −95 to −20 dBFS scale. Gray also marks missed
frames and unwritten time intervals. The range FFT uses a Hann window, subtracts
each chirp's DC mean, averages RX power, then takes the peak across chirps in a
frame. This is a relative reflected-signal display, not calibrated reflectivity.
The cfg supplies range and frame timing; if absent or inconsistent with ADC1,
the dashboard displays an error rather than labeling bins as meters.

`enetStats` on the radar is still required for board-side loss. The displayed
missing-chirp count is inferred from received frame/chirp indices, not from
board counters. `acceptedByLwip` is not confirmation of PC reception.

### 4. Real PCAP Capture Replay
Replays recorded packet captures (`ethernetTestData.pcapng` or `ETHERNET+CARTESEANS.pcapng`):
```bash
python radar_visualizer.py --mode pcap --pcap ethernetTestData.pcapng
```
*Or double-click `start_pcap.bat`.*

### 5. Hardware Network Simulation over TCP
Test live hardware streaming using simulated radar packets over local TCP sockets:
1. **Terminal 1:** Start the live receiver:
   ```bash
   python radar_visualizer.py --mode live --port 7
   ```
2. **Terminal 2:** Stream real PCAPNG packets to TCP port 7:
   ```bash
   python simulate_radar_stream.py --pcap ethernetTestData.pcapng --port 7 --fps 20 --loop
   ```

### 6. Terminal ASCII Mode
Stream live Cartesian tables directly to the command line without starting a browser:
```bash
python radar_tcp_server.py
```

---

## ⌨️ Keyboard Shortcuts & Interactions

| Key / Gesture | Action |
| :--- | :--- |
| **`Space`** | Pause / Resume live telemetry stream or playback |
| **`1`** | Switch to **Dual Split View** (BEV + 3D) |
| **`2`** | Switch to **Bird's Eye View** (BEV) |
| **`3`** | Switch to **3D Point Cloud** (WebGL) |
| **`4`** | Switch to **Elevation Profile** (Side) |
| **`5`** | Switch to **Range-Doppler Matrix** |
| **`R`** | Reset 3D camera to default cockpit viewpoint |
| **`C`** | Clear point history trails |
| **`S`** | Save high-resolution PNG snapshot of active viewport |
| **Left Click + Drag** | Orbit rotate in 3D Point Cloud view |
| **Right Click + Drag** | Pan in 3D Point Cloud view |
| **Mouse Wheel** | Zoom in / out across 3D and BEV views |
| **Click Target / Row**| Highlight target reticle across BEV and 3D views |

---

## 🧪 Verification & Test Suite

Run the full automated test suite (24 unit & integration tests covering protocol parsing, IEEE-754 validation, stream resync, Euclidean clustering, WebSocket framing, HTTP endpoints, and headless UI execution):

```bash
python test_radar_visualizer.py
```
*Or double-click `run_tests.bat`.*

To run the headless Node.js UI contract test individually:
```bash
node test_ui_views.js
```

---

## 📂 Package Contents

| File | Description |
| :--- | :--- |
| **`visualizer_ui.html`** | Standalone Cockpit Visualizer HTML5/CSS3/WebGL/JS application |
| **`radar_visualizer.py`** | Single-port HTTP dashboard & WebSocket telemetry server (Live/Sim/PCAP/CSV) |
| **`radar_protocol.py`** | Binary frame parser, coordinate conversion, validation, and clustering engine |
| **`radar_tcp_server.py`** | Real-time TCP port 7 receiver with ASCII console output and CSV recording |
| **`simulate_radar_stream.py`** | Network stream replay tool transmitting PCAPNG captures over TCP sockets |
| **`test_radar_visualizer.py`** | Full unit and integration test suite (24 automated tests) |
| **`test_ui_views.js`** | Headless DOM & WebGL execution test |
| **`ethernetTestData.pcapng`** | Real TI AWR294x radar Ethernet capture (1,211 frames, 7,455 Cartesian points) |
| **`ETHERNET+CARTESEANS.pcapng`**| Real TI radar capture with Cartesian points (882 frames) |
| **`start_sim.bat`** | Windows one-click simulation launcher |
| **`start_live.bat`** | Windows one-click live TCP port 7 receiver launcher |
| **`start_pcap.bat`** | Windows one-click PCAPNG capture replay launcher |
| **`run_tests.bat`** | Windows one-click test suite runner |
