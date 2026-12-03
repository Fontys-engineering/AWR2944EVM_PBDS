# 09 - Todo & Features

Status 2026-12-03. Background: [13](13_plasma_poc.md) (PoC),
[06](06_target_architecture.md) (target), FREAK `information/ROADMAP.md` (analysis).

## PoC (branch `plasma-mvp`)

- [ ] Agree the merge into `main` with Vlad
- [ ] CCS build of MSS + DSS
- [ ] Move `PlasmaProc_run` to the start of `MmwDemo_transmitProcessedOutput` (D4 race)
- [ ] Board: plasma commands in `help`, `enetTestMode 1` records reach `plasma_live.py`
- [ ] Bench: ranges vs tape measure, corner reflector in/out
- [ ] Bench: `measureRangeBiasAndRxChanPhase` calibration, steering sign (reflector at +20°)
- [ ] Time the UART task with TLVs on (D5)
- [ ] Final status in [13](13_plasma_poc.md)

## Analysis (FREAK)

- [ ] Config 2 vs 10 on day 3: wall-peak −6 dB width, plasma excess, SNR after steering
- [ ] Config family for ITER: range window, precision, fluctuation bandwidth
- [ ] Noise tracking plasma: selection bias, Doppler spreading, thermal emission (plasma-free bins on/off)
- [ ] Plot reflected power vs cutoff radius, not Thomson FWHM
- [ ] Cavity/multipath: plasma-off background subtraction, wall attenuation as second indicator
- [ ] Steering angle stable across runs?

## Ethernet

- [ ] Mode 2: verify ADC word order vs DCA1000 capture
- [ ] Mode 2: all 4 RX, rate from measured throughput
- [ ] Measure sustainable TCP throughput (zero drops)
- [ ] FREAK readers for `.adc1` and `Plasma_Record`

## Target architecture (future groups, [06](06_target_architecture.md#interim-architecture-proof-of-concept))

- [ ] Split `plasma_proc.c`: compute → DSS `PlasmaDsp_process`, packaging stays on MSS
- [ ] `Plasma_FrameResult` in HSRAM `ptrBuffer[2]`
- [ ] `PLASMA_IOCTL_CFG` to the DSS; skip CFAR/AoA when `objDetEnable == 0`
- [ ] Steered sum on the radar cube (TDM Doppler comp, elevation row, taper)
- [ ] Flange/wall state machine: SEARCH → LOCKED → LOST
- [ ] Plasma-off background capture; excess, phase, velocity at the fixed bin
- [ ] SPSC record ring
- [ ] Clean up `Plasma_Cfg`: drop gate fields (use `plasmaGeom`), implement or drop `outputMask`, `nPhaseBins`
- [ ] Check DSP cycles vs frame period; 30–100 Hz without drops

## Next campaign

- [ ] Board aligned to viewport, away from flange; record geometry
- [ ] Corner-reflector calibration on site
- [ ] Plasma-off reference + TX-off recording per run
- [ ] Clock sync with Thomson; `start_unix` in every recording
- [ ] Polarisation vs B (O/X-mode)
- [ ] FREAK naming: `<cfg stem>_Raw_0.bin` + run manifest

## Later

- [ ] Vernier ranging (subframes with different start freq / slope); prove offline on adcstep data first
- [ ] Sub-band sweep / adcstep cutoff on board
- [ ] Density profile inversion on the host
- [ ] Adaptive (Capon/LCMV) beamforming with nulls on flange/wall
- [ ] Dynamic cfg changes while running
