# differ_config_2 vs differ_config_10

Which of the two DIFFER TDM configs is better at what. All numbers are
**theoretical**: they are derived from the cfg files, not measured. Each number
links to its calculation in [calculations.md](calculations.md). To regenerate them:

```
python3 ../FREAK/DIFFER_campaign/cfg/cfg_metrics.py ../FREAK/DIFFER_campaign/cfg/differ_test_cfgs/differ_config_2.cfg \
                                   ../FREAK/DIFFER_campaign/cfg/differ_test_cfgs/differ_config_10.cfg
```

## The difference

Only the chirp differs (`profileCfg`). Frame (TDM with 4 Tx, 16 loops, 33.3 ms),
600 samples, 4 Rx, geometry, gate and LVDS settings are the same.

| | [config 2](../../../FREAK/DIFFER_campaign/cfg/differ_test_cfgs/differ_config_2.cfg) | [config 10](../../../FREAK/DIFFER_campaign/cfg/differ_test_cfgs/differ_config_10.cfg) |
|---|---|---|
| Slope | 30.9 MHz/µs | **199.5 MHz/µs** (6.5×) |
| Ramp | 128.2 µs | 20 µs |
| ADC rate | 4.833 Msps | 37.5 Msps |

In short, config 2 is slow and long and config 10 is fast and short. **The higher
slope does not give better range resolution.** Range resolution depends only on the
sampled bandwidth ([C1](calculations.md#c1-sampled-bandwidth-and-range-resolution)).

## Results

| | Config 2 | Config 10 | Better | Calc |
|---|---|---|---|---|
| Sampled bandwidth | 3.84 GHz (97 % of ramp) | 3.19 GHz (80 %) | 2 | [C1](calculations.md#c1-sampled-bandwidth-and-range-resolution) |
| Range cell c/2B | **3.91 cm** | 4.70 cm | 2 | [C1](calculations.md#c1-sampled-bandwidth-and-range-resolution) |
| Two-target separation, Hann (−6 dB) | **7.8 cm** | 9.4 cm | 2 | [C2](calculations.md#c2-window-widths) |
| Range precision on one target | **3.4× better** | 1× | 2 | [C7](calculations.md#c7-snr-and-precision) |
| Phase / displacement precision | **2.8× better** | 1× | 2 | [C7](calculations.md#c7-snr-and-precision) |
| SNR per chirp | **+8.9 dB** | 0 dB | 2 | [C7](calculations.md#c7-snr-and-precision) |
| Velocity resolution | **0.22 m/s** | 1.18 m/s | 2 | [C4](calculations.md#c4-velocity-and-time) |
| Max unambiguous velocity | ±1.8 m/s | **±9.5 m/s** | 10 | [C4](calculations.md#c4-velocity-and-time) |
| Fluctuation bandwidth | 938 Hz | **5 kHz** | 10 | [C4](calculations.md#c4-velocity-and-time) |
| TDM loop (motion between Tx) | 533 µs | **100 µs** | 10 | [C4](calculations.md#c4-velocity-and-time) |
| IF per metre | 206 kHz/m | **1331 kHz/m** | 10 | [C3](calculations.md#c3-if-max-range-and-hpf) |
| HPF loss at 0.5 / 1 / 1.5 m | −16.9 / −8.3 / −4.8 dB | **−1.4 / −0.4 / −0.2 dB** | 10 | [C3](calculations.md#c3-if-max-range-and-hpf) |
| Max range (real ADC) | 11.7 m | 14.1 m | both well above chamber | [C3](calculations.md#c3-if-max-range-and-hpf) |
| LVDS budget per chirp | 19 980 B ≥ 4800 B ✅ | **3750 B < 4800 B ❌** | 2 | [C5](calculations.md#c5-data-rates-and-lvds-budget) |
| Ethernet rate | 73.7 Mbit/s | 73.7 Mbit/s | same | [C5](calculations.md#c5-data-rates-and-lvds-budget) |
| Angle resolution | ~9.5° | ~9.5° | same (array) | [C6](calculations.md#c6-angle) |

## What this means

**Config 2 is better for the faint plasma.** It has finer range resolution, finer
velocity resolution, about 9 dB more SNR, and its LVDS budget is valid. It is the
better config for position, slow drift, and the wall-probe phase.

**Config 10 is better for fast things.** It has a 5× wider velocity and fluctuation
window, and the 4 TDM chirps are close enough together that a moving plasma barely
distorts the angle. Its higher IF also keeps the chamber off the HPF slope and away
from the DC/leakage region.

The HPF loss in config 2 is not all bad. The flange (closest) is attenuated the
most, which frees ADC headroom. Front-end noise passes through the same filter,
so SNR suffers less than the dB figures suggest ([C3](calculations.md#c3-if-max-range-and-hpf)).

## Open issues

1. **Config 10 breaks the LVDS budget** ([C5](calculations.md#c5-data-rates-and-lvds-budget)).
   Its captures may contain dropped or overlapped chirps. Before using them, check
   the file size against `frames × 307 200 B`, the DCA1000 log for packet loss, and
   whether consecutive chirps look consistent. A valid variant needs 3750 B or less
   per chirp (≤ 468 samples) or a Tc of at least 32 µs (idle ≥ 12 µs).
2. **Ramp linearity at 199.5 MHz/µs is not verified.** With only 3 µs of ADC start
   time, a nonlinear ramp widens peaks beyond the theoretical values. To check it,
   measure the −6 dB width of the wall or corner-reflector peak against
   [C2](calculations.md#c2-window-widths).
3. **Both cfg headers are stale.** They are copied from `plasma_capture.cfg` and
   state 144 samples, 100 MHz/µs and 3.945 Msps. The parsers read `profileCfg`,
   so the analysis is correct, but the comments are wrong.
