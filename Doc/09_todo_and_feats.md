# 09 - Todo & Features

Status of 2026-11-29, after the DIFFER campaign (2–4 Nov 2026). Analysis of the
campaign data lives in the FREAK repository (`../FREAK`, see its
`information/ROADMAP.md`). This page holds the firmware plan and the questions
the analysis has to answer for it.

## Where we are

**DIFFER result: the plasma is detectable.**
- **Geometry:** the flange and the opposite inner wall show up clearly, with some
  dimensional accuracy. With plasma on, a dim bump appears exactly at the chamber
  centre (about 1 m), in the valley between the two. Seen in the post-processed
  DCA1000 range FFTs (FREAK and the legacy scripts).
- **Mounting:** the board sat sideways and slightly high, and its array is close to
  the flange. The flange return is strong and probably distorts the antenna
  pattern. This is ignored for the first analysis.
- **Beamforming helps:** steering toward the plasma (to correct the misalignment)
  raises the plasma return clearly and lowers the flange, as the geometry
  predicts.
- **Data:** about 75 GB over 3 days.
  - Day 1: chamber and sample holder, no plasma.
  - Day 2: plasma at known machine settings, no Thomson.
  - Day 3: day-2 settings repeated with Thomson scattering as ground truth.
  - Configs 2–10, plus `shortrange_hires_1`, `shortrange_adcstep_1` and
    `shortrange_bpm_1`.

**Firmware:**
- **Plasma CLI (phase 1):** code done, board check pending.
- **MSS proof of concept:** written (see the roadplan below).
- **Record ring, DSS stage:** not started (future groups).
- **Ethernet:** Vlad's work is on the unmerged branch `origin/adc-ethernet-work`
  (`Doc/12_ethernet_drop_statistics.md` there). It adds:
  - single-write records with reconnect and an `enetStats` command
  - mode 1, which sends a real 48-byte `Plasma_Record` header
  - mode 2, raw ADC over TCP: only the first 2 RX channels, at most 8960 B per
    chirp, not yet verified on hardware
- **Stream decision:** `Plasma_Record` for the measurement, extended with
  sections as needed; mode 2 for all the data.

**Change of plan.** The planned on-board stage (strongest peak in a range gate →
quadFit → phase, [05](05_measurement_algorithms.md)/[06](06_target_architecture.md))
would lock onto the flange or wall: the plasma is a weak bump between two strong
returns. The new chain:
1. find the flange and wall (ROI)
2. steer a fixed beam at the plasma
3. measure the plasma bin against a plasma-off background

## Proof-of-concept roadplan (now)

The deliverable for this project: a minimal plasma measurement that works on
the board, built on data the DSS already makes. See
[13_plasma_poc.md](13_plasma_poc.md). Branch `plasma-mvp` (= `main` + Vlad's
`adc-ethernet-work`).

**M0: Baseline**
- [x] Vlad's branch merged (on `plasma-mvp`); stale cfg paths fixed
- [x] Makefile: project sources take precedence over same-named SDK files
  (`enet_tcpclient.c` was taken from the SDK, so the link failed)
- [ ] Agree the merge into `main` with Vlad
- [ ] On board: plasma commands in `help`, `enetTestMode 1` records reach the PC

**M1: Flange/wall/plasma peaks over Ethernet**
- [x] `plasma_proc.c`: peaks from the zero-Doppler range profile, ROI, plasma excess vs ROI median
- [x] `plasmaGeom` command, `plasmaStats` shows the results
- [x] `Plasma_Record` sections: `BOUNDARY`, `PEAKS`, `RANGE_PROFILE`
- [x] Host: section decoder (`live_stream.py`, unit-tested), `plasma_live.py` viewer
- [x] Builds clean; algorithm checked on a synthetic scene on the PC
- [ ] Bench check: ranges vs tape measure, corner reflector in/out

**M2: Manual beam steering**
- [x] `plasmaSteer <deg> | off | scan`, steered profile from the azimuth heatmap, `STEERED_PROFILE` section
- [x] TI calibration-order fix in `objectdetection.c`
- [ ] Bench: calibration (`measureRangeBiasAndRxChanPhase`), steering sign with a reflector at about +20°

**M3: Handoff**
- [x] [13_plasma_poc.md](13_plasma_poc.md): how it works, demo, limits;
  [07](07_data_handoff.md) section types
- [ ] Final status in this file after the bench test

## Open questions from the results (answer in FREAK)

These decide what the firmware computes. Each answer should end in a FREAK
`information/analyses/` entry.

- [ ] **Which config is best: measure, don't infer.**
  - The project lead's view: config 10 resolves best because of its slope.
  - Theory says resolution is c/2B of the *sampled* bandwidth, not slope:
    config 2 gives 3.91 cm, config 10 gives 4.70 cm, hires gives 3.75 cm
    ([cfg_comparison](cfg_comparison/config_2_vs_10.md)).
  - Config 10 may still work best for other reasons:
    - no HPF loss near the flange
    - its 100 µs TDM loop keeps a fluctuating plasma coherent across TX for
      beamforming
    - a 5 kHz fluctuation bandwidth
  - Measure on day 3, where cfg2 and cfg10 were taken minutes apart on the same
    plasma:
    - −6 dB width of the wall peak (actual resolution)
    - plasma excess over background (detectability)
    - SNR after steering
- [ ] **Config family for the target.** The design target is ITER's tokamak, not
  the DIFFER chamber, where the far wall was about 50 cm away.
  - Hires (max range 1.5 m) is likely too short for that, so the candidates are
    configs 2 and 10, or an alternative derived from them.
  - Requirements to pin down:
    - range window and distance to the plasma in an ITER port
    - needed range precision
    - fluctuation bandwidth
- [ ] **Does the "noise" track the plasma?** The lead's plot shows reflected
  power vs plasma width following a noisy trend, and the noise moves the same
  way. Possible causes:
  - **Selection bias:** taking the *maximum* over angle and range picks up noise
    peaks, so the estimate rises with noise. Fix the beam and the bin for the
    measurement; don't search per segment.
  - **Doppler spreading:** a fluctuating plasma spreads its return over Doppler
    bins, which incoherent integration counts as noise. Compare the zero-Doppler
    and non-zero Doppler energy at the plasma bin.
  - **Plasma thermal emission:** an overdense plasma at Te ≈ 1.5 eV (about
    17 000 K) radiates in-band, raising the noise floor in *every* range bin by
    roughly its beam-filling fraction. Check the noise in plasma-free bins (in
    front of the flange, beyond the wall) with plasma on vs off. Next campaign:
    record with TX off during plasma.
- [ ] **What is the right x-axis for reflected power?** The radar reflects at the
  cutoff layer (ne = n_c), not at the Thomson FWHM.
  - With a Gaussian profile, the cutoff diameter is 2σ·√(2 ln(ne_pk/n_c)). On
    day 3 that gives about 7–9 mm for the 400 A runs, 5 mm for the 56 runs,
    3 mm for b290 and **1.3 mm for b275**.
  - For a cylinder seen broadside, the radar cross-section scales with radius,
    which predicts b275 about 8 dB down. This matches the notebook's "radar does
    not see the plasma".
  - Across the dense runs the predicted spread is under 1 dB: smaller than the
    noise. Plot against cutoff radius (FREAK roadmap item 1), not FWHM.
- [ ] **Cavity / multipath.** Time-of-flight gating removes chamber echoes only
  outside the plasma bin. Three things still land in it:
  - range sidelobes of the flange and wall (about 95–100 dB peaks)
  - multipath with the same delay as the plasma
  - changes in the cavity when the plasma is on (shadowing of the wall)

  Background subtraction (plasma-off, same processing, fixed beam) and the wall
  attenuation as a second plasma indicator address this.
- [ ] **Steering angle per run:** is it stable across runs? If yes, it is a
  calibration constant, not something to search for at runtime.

## Full firmware plan (future groups)

The proper version of the PoC above. In order. Each phase should build and run
on the board before the next starts.

### 0. Merge and verify Ethernet (Vlad)

- [ ] Review and merge `origin/adc-ethernet-work` into `main`. Keep the pcap
  files out of git, or use LFS.
- [ ] On the board:
  - `enetStats` before and after a fixed run
  - receiver restart gives a reconnect
  - mode 1 decodes as the `Plasma_Record` header
- [ ] Mode 2: verify the ADC word order against a corner reflector and a
  DCA1000/LVDS reference capture
- [ ] Measure the sustainable TCP throughput (Mbit/s, zero drops) with mode 2.
  This number sets the budget for the stream decision below.

### 1. Plasma CLI (MSS only)

- [x] Plasma source files created, Makefile picks up `plasma/*.c` + `Radar_common`
- [x] MSS/DSS CCS include path `${PROJECT_LOC}/../Radar_common`
- [x] `plasma_types.h`: `Plasma_Cfg`, `outputMask` bits, `Plasma_Record` header (48 B)
- [x] `plasma_mss.c`: `gPlasmaCfg` + `PlasmaMss_init()` defaults
- [x] `plasma_cli.c`: `plasmaCfg`, `plasmaCalib`, `plasmaStats` + `PlasmaCli_register()` (1 slot kept free for `help`)
- [x] Hooks: `PlasmaCli_register` in `mmw_cli.c`, `PlasmaMss_init()` in `mss_main.c`
- [ ] On board: `help` lists the plasma commands, `plasmaCfg`/`plasmaStats`
  round-trip, full TI cfg + `sensorStart` still works

### 2. Stream formats (decided 2026-11-29)

There are two streams over the ~100 Mbit/s PHY:

| Stream | Purpose | Notes |
|---|---|---|
| `Plasma_Record` | the measurement | Grows by adding sections when a quantity is needed (ROI, flange/wall, steered plasma bin, ...). |
| Raw ADC (mode 2) | "get all the data anyway", replaces the DCA1000 | Rate must fit the budget. Full cfg2/10 raw is 73.7 Mbit/s, so reduce the frame rate, loops or samples. |

- [ ] Mode 2 sends only the first 2 enabled RX channels. Extend it to all 4 RX
  (at a lower rate), because the steering work needs the full virtual array.
- [ ] Set the raw-mode rate from the measured throughput (phase 0).
- [ ] Define the `Plasma_Record` sections as phases 4–6 add outputs (Doc/07).
  Keep each section versioned so the host can skip unknown ones.
- [ ] FREAK readers for both formats (the `.adc1` raw file and `Plasma_Record`).
- [ ] Ring slot size (4096 B in [07](07_data_handoff.md)): check against the
  largest record once the sections are known.

### 3. Record ring + config to DSS (infrastructure, needed by every option)

- [ ] `plasma_stream.c`: SPSC ring, `acquireWrite/commit/acquireRead/release/getStats`, reuse Vlad's ring where possible
- [ ] `PlasmaStream_init()` from `PlasmaMss_init()`, `plasmaStats` prints the ring stats
- [ ] Check the DPM ioctl arg size limit (`dpm.h`)
- [ ] `PLASMA_IOCTL_CFG` + `case` in the `objectdetection.c` ioctl switch
- [ ] `PlasmaMss_sendCfgToDss()` at the end of `MmwDemo_dataPathConfig` (RS:1355), verify on the DSS
- [ ] Skip CFAR/AoA when `objDetEnable == 0`
- [ ] Check DSP cycles against the frame period

### 4. ROI: flange and wall tracker

Semi-automatic: the user gives approximate positions, the firmware finds and
tracks the peaks.

- [ ] New CLI command (separate from `plasmaCfg`, which already has 7 args), e.g.
  `plasmaGeom <flangeM> <wallM> <searchM>`: expected positions + search half-width
- [ ] State machine: `SEARCH` (peak within ±searchM of each hint) → `LOCKED`
  (track both, report drift) → `LOST` (back to SEARCH after N bad frames)
- [ ] Plasma ROI = bins between flange + margin and wall − margin; the margin is
  set by the window main lobe (Hann null-null ≈ 15–19 cm)
- [ ] Report flange/wall range, amplitude and phase per frame. The flange is the
  drift reference (no plasma on its path); the wall amplitude and phase are a
  second plasma indicator (shadowing, line density).
- [ ] `plasmaStats` shows the state and positions

### 5. Beam steering

The steering direction is set by the mounting geometry, so treat it as a
calibration value: learn it once, then keep it fixed (see the selection-bias
question above).

- [ ] Array phase/gain calibration: use the TI `compRangeBiasAndRxChanPhase`
  command (exists in `mmw_cli.c`), values from a corner reflector at a known
  angle (writer: `FREAK/legacy/parse_capture_mimo.py --calib-out`)
- [ ] TDM Doppler compensation before combining TX (port `--dopcomp`)
- [ ] Steered sum on the DSS: per ROI bin, y[r] = Σ w_k·x_k[r] over the virtual
  channels (DSPLIB complex dot product); azimuth + elevation (TX1 row)
- [ ] Spatial taper (Taylor about −30 dB) against flange/wall sidelobe leakage
- [ ] CLI `plasmaSteer <azDeg> <elDeg> <taper>` (manual)
- [ ] One-shot auto-steer: angle FFT over the plasma ROI bins, on
  background-subtracted data, peak → stored steering; not run continuously
- [ ] Check how much the stock AoA DPU can be reused (it works on detected points
  after CFAR, not on a gate)

### 6. Plasma stage + producer

- [ ] Background: capture a plasma-off reference (CLI command), keep it per ROI bin (complex)
- [ ] Plasma bin power excess over background (dB, z-score), phase, coarse/fine velocity at the fixed bin
- [ ] `Plasma_FrameResult` in HSRAM (`ptrBuffer[2]`, `dss_main.c:607`)
- [ ] `PlasmaMss_onFrameResult` in `MmwDemo_handleObjectDetResult` (RS:2380): header, timestamp, cross-frame unwrap, commit
- [ ] Remove the stock ENET producer block (RS:853-873)

### 7. End to end

- [ ] Host receiver for `Plasma_Record`, 30–100 Hz without drops
- [ ] Range calibration (`plasmaCalib`) against a known reflector
- [ ] Reference cfg with `plasma*` lines, update [08](08_init_and_config.md)

## Next campaign preparation

- [ ] Mount the board aligned to the viewport, away from the flange; record the geometry (distances, angles)
- [ ] Corner-reflector array calibration on site, at a known angle
- [ ] Plasma-off reference in every run, same config
- [ ] TX-off recording with plasma on (thermal emission test)
- [ ] Clock sync with DIFFER's Thomson clock; `start_unix` in every recording
- [ ] Polarisation relative to B (O- vs X-mode)
- [ ] Captures named `<cfg stem>_Raw_0.bin` + run manifest (FREAK convention)

## Study

- [ ] Range resolution vs precision vs max range vs velocity, from the chirp
  parameters: [cfg_comparison/calculations.md](cfg_comparison/calculations.md).
  - Resolution (c/2B) separates two targets.
  - Precision locates one isolated peak, roughly resolution/√SNR.
  - The plasma is narrower than one bin; that limits separating it from the
    flange/wall skirts, not detecting it.

## Features / later

- [ ] **Vernier ranging:** several measurements with different chirp parameters
  (subframes with different start frequency, bandwidth or slope), combined so the
  coarse range from one resolves the ambiguity of the finer one. This gives a
  plasma boundary well below one range bin.
  - Builds on the adcstep/sub-band work and on phase-based fine ranging
    (Δd = λΔφ/4π).
  - First prove it offline in FREAK on the adcstep captures, then pick the
    subframe set.
- [ ] D2 sub-band sweep (4 subframes) / adcstep cutoff analysis on board
- [ ] Density profile inversion on the host
- [ ] Dynamic cfg changes while running
- [ ] Custom Visualizer page with plasma controls
- [ ] Adaptive (Capon/LCMV) beamforming with nulls on the flange/wall, if the fixed taper is not enough
