# 13 - Plasma proof of concept (MSS)

A minimal, working-first version of the plasma measurement. It shows live over
Ethernet what the DIFFER data showed offline (FREAK):
- The flange and the far wall are strong, easy peaks.
- The plasma is a dim peak in the valley between them.
- Steering the beam toward the plasma raises it and lowers the flange.

It deliberately skips the full architecture in [06](06_target_architecture.md),
[07](07_data_handoff.md) and [09](09_todo_and_feats.md) (DSS stage, ring buffer,
config to the DSS). Those are left for future groups; see [Limits](#limits-and-next-steps).

## How it works

Everything runs on the **MSS**, in the UART export task, once per frame, on
data the DSS already produces. There are no DSP changes, apart from one
calibration bug fix (below).

```mermaid
flowchart LR
    DSS[DSS: range FFT, Doppler, CFAR, AoA] -->|detMatrix, azimuth heatmap| MSS[MSS: PlasmaProc_run]
    MSS --> P[peaks: flange, plasma, wall]
    P --> REC[Plasma_Record + sections]
    REC -->|enetTestMode 1, TCP :7| PC[plasma_live.py]
    P --> CLI[plasmaStats]
```

| Step | Source | Code |
|---|---|---|
| Range profile | zero-Doppler column of `detMatrix` (log2 \|x\| Q8, converted to dB) | `plasma_proc.c` |
| Flange / wall | strongest bin within ±`searchM` of the `plasmaGeom` hints | `PlasmaProc_peak` |
| Plasma ROI | bins between flange + 2 and wall − 2 (keeps their main lobes out) | `PlasmaProc_run` |
| Plasma | max in the ROI, or a **fixed** bin if `plasmaM` is given; level vs the ROI median = "excess" | `PlasmaProc_run` |
| Fixed beam | `azimuthStaticHeatMap` (12 calibrated azimuth antennas per range bin), steered sum `Σ h_v·exp(−jπ·col_v·sinθ)/12` | `PlasmaProc_beamDb` |
| Angle scan | one-shot sweep −60…60° in 2° steps at the plasma bin; best angle shown in `plasmaStats` | `PlasmaProc_scan` |
| Record | `BOUNDARY` (plasma range and excess), `PEAKS`, `RANGE_PROFILE`, `STEERED_PROFILE` ([07](07_data_handoff.md)) | `PlasmaProc_appendSections` |

Use a **fixed** plasma bin and a **fixed** steering angle for measurements.
Taking the maximum over noisy bins or angles biases the level upward, and the
bias moves with the noise (see the open questions in [09](09_todo_and_feats.md)).

## Commands

| Command | Meaning |
|---|---|
| `plasmaGeom <flangeM> <wallM> <searchM> [<plasmaM>]` | Approximate flange and wall ranges, search half-width, optional fixed plasma range. Works while running. |
| `plasmaSteer <azDeg>` | Fixed beam at azDeg. **Set it before `sensorStart`**: the DSS only prepares the azimuth heatmap when started with it. |
| `plasmaSteer scan` | One-shot angle scan at the plasma bin; read the result with `plasmaStats`, then set it with `plasmaSteer <deg>`. |
| `plasmaSteer off` | Back to the plain range profile. |
| `plasmaStats` | Config, last flange/plasma/wall (m, dB), flags, scan result. |
| `plasmaCalib <rangeOffsetM>` | Subtracted from every reported range (cable/waveguide). |
| `plasmaCfg … <snrThrDb> …` | `snrThrDb` = excess needed for the `VALID` flag. |

## Demo procedure

1. On the PC, start the viewer:
   `python radar_cartesian_visualizer/plasma_live.py` (listens on :7; `--text`
   to print only).
2. On the CLI UART, send `sensorStop`, then the radar cfg (config 2 or 10). Edit
   the cfg so that:
   - `guiMonitor` keeps `detectedObjects` on;
   - CFAR stays enabled (the heatmap is only made when CFAR finds something;
     the flange and wall always give detections).
3. Before `sensorStart`, send:
   ```
   enetStreamCfg 1 192 168 1 10
   enetTestMode 1
   plasmaGeom 0.55 1.50 0.10
   plasmaSteer 0          (only if steering is wanted)
   sensorStart
   ```
4. Watch the profile and the markers. Check `plasmaStats` and `enetStats` (no
   drops).
5. Steering: `plasmaSteer scan`, then `plasmaStats` shows the best angle; set
   it with `plasmaSteer <deg>`. The plasma level should rise and the flange
   level drop.

## Bench check (no plasma)

- Use a metal plate as the "flange", a wall behind it, and a corner reflector
  between them as the "plasma".
- **Ranges:** `plasmaStats` matches a tape measure (adjust with `plasmaCalib`).
- **Presence:** the plasma level and its excess rise with the reflector in place
  and drop without it.
- **Steering sign:** put the reflector at about +20°. `plasmaSteer scan` must
  give about +20°. If it gives −20°, the sign in `PlasmaProc_weights` is flipped
  for this board.
- **Calibration first:**
  1. Run `measureRangeBiasAndRxChanPhase 1 <dist> <win>` with the reflector at
     boresight.
  2. Copy the printed values into `compRangeBiasAndRxChanPhase` in the cfg.
  
  This needs the DSS fix in `objectdetection.c` (`DPC_ObjDet_AoAconfig`):
  TI passed the unordered calibration there, so before the fix it hit the wrong
  antennas until the first runtime reconfig.

## Limits and next steps

| PoC shortcut | Proper version (future groups) |
|---|---|
| Processing on the MSS, in the UART task | DSS `PlasmaDsp_process` after the Doppler step (`objectdetection.c`), template `DPC_ObjDet_rangeBiasRxChPhaseMeasure` |
| Beam from the AoA heatmap: zero Doppler only, needs CFAR detections (`HEAT_STALE` otherwise) | steered sum on the radar cube in the DSS, with TDM Doppler compensation |
| Azimuth only, 12 antennas, columns assumed λ/2 | elevation row (TX1), spatial taper against flange/wall leakage |
| Single subframe, last configured wins | per-subframe state |
| One record buffer (Vlad's single handoff) | SPSC ring ([07](07_data_handoff.md)) |
| Range from the log-magnitude peak | phase of the plasma bin, plasma-off background subtraction, vernier/sub-band ranging |

The record size is about 1.2 KB with steering, against a 2048 B limit
(`PLASMA_ENET_RECORD_MAX_BYTES`). Keep it below the lwIP send space: a partial
write drops the connection (`enetStats` `partialWrites`).
