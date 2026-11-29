# Calculations

How every number in [config_2_vs_10.md](config_2_vs_10.md) is derived. The code
is [`../FREAK/DIFFER_campaign/cfg/cfg_metrics.py`](../../../FREAK/DIFFER_campaign/cfg/cfg_metrics.py); its comments
use the same section numbers (1 to 7). The worked values are config 2 / config 10.

## Inputs (from the cfg)

```
profileCfg <id> <f0 GHz> <idle us> <adcStart us> <rampEnd us> <txPwr> <txPhase>
           <slope MHz/us> <txStart us> <N samples> <Fs ksps> <hpf1> <hpf2> <rxGain>
frameCfg   <chirpStart> <chirpEnd> <loops> <frames> <N samples> <period ms> ...   (AWR294x form)
channelCfg <rxMask> ...
```

| Symbol | Meaning | Config 2 | Config 10 |
|---|---|---|---|
| S | slope | 30.9 MHz/µs | 199.5 MHz/µs |
| N | ADC samples | 600 | 600 |
| Fs | ADC rate | 4.833 Msps | 37.5 Msps |
| T_idle, T_ramp | idle, ramp end | 5, 128.2 µs | 5, 20 µs |
| N_tx, N_loops, N_rx | chirps per loop, loops, Rx | 4, 16, 4 | 4, 16, 4 |
| c | speed of light | 299 792 458 m/s | |

## C1 Sampled bandwidth and range resolution

```
T_adc = N / Fs                 124.2 µs / 16.0 µs
B     = S · T_adc              3.84 GHz / 3.19 GHz
ΔR    = c / (2B)               3.91 cm  / 4.70 cm
```

Only the part of the ramp that is sampled counts. Config 10 sweeps 3.99 GHz but
samples 80 % of it. Slope by itself does not appear in ΔR.

## C2 Window widths

The peak width in range = (window main-lobe width in bins) × ΔR. The bin widths
are from Harris, *On the use of windows for harmonic analysis with the DFT*,
Proc. IEEE 66(1), 1978, table 1:

| Window | −6 dB (bins) | Null-to-null (bins) | Config 2 −6 dB | Config 10 −6 dB |
|---|---|---|---|---|
| rect | 1.21 | 2 | 4.7 cm | 5.7 cm |
| hann (viewer default) | 2.00 | 4 | 7.8 cm | 9.4 cm |
| blackman-harris | 2.72 | 8 | 10.6 cm | 12.8 cm |

Two equal targets separate at roughly the −6 dB width. Zero-padding the FFT
(`--nfft`) only interpolates between bins; it does not change these widths.

## C3 IF, max range and HPF

```
f_IF(R) = 2 S R / c            206 kHz/m / 1331 kHz/m
R_max   = (Fs/2) · c / (2S)    11.7 m / 14.1 m        (real ADC: Nyquist = Fs/2)
H(f)    = f/√(f²+f1²) · f/√(f²+f2²)    two first-order high-passes
```

`hpfCornerFreq 0 0` gives f1 = 175 kHz and f2 = 350 kHz (`CHIRP_HPF1/2_CORNER_FREQ_*` in
`Dependencies/mmwave_mcuplus_sdk_04_07_02_01/ti/control/mmwave/link_test/common/link_testcase_setting.h`).
The first-order shape is an approximation of the real filter.

| R | 0.5 m | 1 m | 1.5 m |
|---|---|---|---|
| Config 2 | −16.9 dB | −8.3 dB | −4.8 dB |
| Config 10 | −1.4 dB | −0.4 dB | −0.2 dB |

The HPF attenuates noise at the same frequency too, so these are gain losses,
not equal SNR losses.

## C4 Velocity and time

The wavelength is taken at the centre of the ADC window:
`f_c = f0 + S·(adcStart + T_adc/2)`, giving 79.0 / 79.2 GHz and λ ≈ 3.79 mm.

```
Tc       = T_idle + T_ramp            133.2 µs / 25 µs
T_loop   = N_tx · Tc                  533 µs / 100 µs     (same virtual channel repeats once per loop)
v_max    = λ / (4 T_loop)             ±1.78 / ±9.46 m/s
v_res    = λ / (2 N_loops T_loop)     0.22 / 1.18 m/s
f_fluct  = 1 / (2 T_loop)             938 Hz / 5 kHz      (Nyquist of the loop rate)
ΔR_dopp  = v · c / (λ S)  at 1 m/s    2.6 / 0.4 mm        (range shift from Doppler, negligible)
```

## C5 Data rates and LVDS budget

The rule comes from the firmware notes (`Radar_Program_mss/utils/RadarSetup.c:4303`).
The demo uses 2 lanes (`Radar_Program_mss/mss/mmw_lvds_stream.c:261`).
Our ADC data is real, so each sample is 2 B (see [10_data_capture.md](../10_data_capture.md) §1):

```
bytes/chirp = N · N_rx · 2                 4800 B / 4800 B
capacity    = Tc · 2 lanes · 600 Mbps / 8  19 980 B / 3750 B   -> config 10 FAILS
Ethernet    = bytes/chirp · N_tx · N_loops · 8 / T_frame   73.7 Mbit/s (both, limit ~325)
```

## C6 Angle

The array is the same in both configs: 12 azimuth virtual channels at λ/2
(`antGeometryCfg`). The resolution is ≈ 2/N_az rad ≈ 0.167 rad ≈ 9.5°, which is
about 17 cm cross-range at 1 m. It does not depend on the chirp.

## C7 SNR and precision

This assumes thermal noise dominates, with the same Tx power, Rx gain and chirp
count (true for both cfgs). The coherent gain of one chirp scales with its
sampling time:

```
ΔSNR = 10·log10(T_adc,2 / T_adc,10) = 10·log10(124.2 / 16.0) = +8.9 dB   (×2.79 in amplitude)
```

Precision means how well a single peak is located, as opposed to how well two
peaks are separated:

```
σ_R ∝ ΔR / √SNR       ratio = (4.70/3.91) · 2.79 = 3.35×   in favour of config 2
σ_φ ≈ 1 / √(2 SNR)    ratio = 2.79×                        (displacement σ_d = λ/(4π)·σ_φ, independent of B)
```

These are scaling laws (Cramér-Rao behaviour at high SNR), not absolute values.
They do not hold when clutter (flange or wall sidelobes) limits the measurement
instead of noise.
