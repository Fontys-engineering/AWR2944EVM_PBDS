# Ethernet drop statistics — 17 November 2026

This update supersedes the sender behaviour described in Doc/11. The SDK and linker files are unchanged.

## Drop policy

The producer never waits for the network. If the single result buffer is busy or the object count exceeds its capacity, the new Ethernet result is counted and skipped. UART output continues.

The sender assembles a complete Cartesian header and payload in static storage and calls `netconn_write_partly(..., NETCONN_COPY | NETCONN_DONTBLOCK, &written)` once. There is no application-level `ERR_MEM` retry/sleep loop. If no bytes are accepted due to backpressure, the result is dropped and the connection can be reused. If only part of a record is accepted, or another network error occurs, the connection is deleted and recreated before sending another record. The PC must discard incomplete records when a connection ends. Connection establishment/deletion still run through lwIP/FreeRTOS and are not hard real-time operations.

## CLI and debugger

Run `enetStats` to display a snapshot of `gEnetStats`:

- `produced`, `queued`: results offered to Ethernet and copied into its buffer.
- `droppedProducer`: `droppedBusy + droppedSize`.
- `sendFailed`: queued results that could not be written completely.
- `totalDropped`: producer drops plus send failures; excludes empty scenes intentionally suppressed by Cartesian mode.
- `acceptedByLwip`: complete records accepted by lwIP, not confirmed PC reception.
- `backpressureDrops`, `partialWrites`: subsets of send failures, not additional losses to add to the total.
- `connectFailed`: unsuccessful connection attempts, not dropped-record counts.
- `skippedEmpty`: zero-object Cartesian results intentionally not transmitted.

Counters start at zero on boot, are unsigned 32-bit values, wrap modulo 2^32, and have no runtime reset command. A pending result is not counted as dropped unless it is actually rejected or its send fails. Each statistic has one writer on the MSS core; CLI copies it in a short task critical section.

## Changed mode 1 wire format

`enetTestMode 1` sends a 48-byte `Plasma_Record` header in one TCP write. The receiver can use `totalBytes` to find the next record. Test mode has zero sections.

The header uses `headerBytes=48`, `totalBytes=48` and `numSections=0`. The dummy fields are `fCenterKHz=79000000` (79 GHz), `dspCycles=12345` and `flags=PLASMA_FLAG_VALID`. Frame number, sequence, timestamp, subframe metadata and producer drop count come from firmware at runtime.

`dropCount` is the little-endian uint32 at byte offset 20, retaining its defined meaning of cumulative producer drops (`droppedBusy + droppedSize`). It is sampled before sending. Send failures appear through `enetStats`, not this field. Sequence increments for every queued handoff, including mode-0 handoffs; switching modes can therefore create gaps in mode-1-only captures. Sequence and counters restart on firmware boot.

Mode 0 retains its legacy six-byte numObj/dummy header followed by 16 bytes per point. The dummy remains `0x0002`; it is not a full-width drop counter.

## Mode 2 raw ADCBUF over TCP

Mode 2 copies each chirp from ADCBUF at the MSS capture-complete interrupt. It uses the same RX channel addresses as the LVDS driver and copies only sample words. Each record is published to a sixteen-slot static ring in the MSS-owned L3 section. If the ring is full, the ISR counts the drop and returns. The TCP task copies up to two complete ADC1 records into a static batch buffer and sends that batch with one blocking netconn_write() call. The ADC1 record boundaries remain unchanged, so the receiver can continue reading records sequentially.

1. Start the PC listener with `python scripts/capture_adc_enet.py capture.adc1 --bind 192.168.1.10`. Press Ctrl+C to finish, or pass `--records N` for a fixed count.
2. Use a single-subframe real ADC profile with `adcbufCfg -1 1 1 1 1` (non-interleaved RX, one chirp per event). The sample count must be even and the total ADC payload must fit within 8,960 bytes per chirp. For the first check, use the RF settings of `plasma_capture.cfg` with `lvdsStreamCfg -1 0 0 0`.
3. Send `enetStreamCfg 1 192 168 1 10` and `enetTestMode 2` before `sensorStart`. Stop the sensor before entering or leaving mode 2. The sender starts a fresh TCP connection when switching between raw and legacy formats.
4. Run `enetStats` to check raw IRQs, ring drops, write attempts, successful lwIP writes and failed writes. `adcWrites`, `adcAcceptedByLwip`, and `adcWriteFailed` count records in the batch, not TCP API calls. The PC script saves only complete records and counts frame/chirp discontinuities. `adcMissingIrqs` is updated at the next frame start when the previous frame had fewer capture interrupts than configured.

The `ADC1` record has a **20-byte little-endian header**. It is followed by `payloadBytes` of signed 16-bit samples, grouped by ascending enabled RX channel with samples in acquisition order. There is no per-channel ADCBUF alignment padding in the payload. The saved `.adc1` file retains these headers for gap detection.

| Offset | Field | Type |
| -----: | --- | --- |
| 0 | Magic `ADC1` | 4 bytes |
| 4 | Frame number from the MSS frame-start interrupt, starting at 1 | u32 |
| 8 | Zero-based chirp index counted from capture interrupts within the frame | u16 |
| 10 | Samples per RX channel | u16 |
| 12 | RX mask | u8 |
| 13 | Sample format, `1` for RX-major real int16 | u8 |
| 14 | Configured chirps per frame | u16 |
| 16 | Payload bytes | u32 |

The Ethernet path selects the first two enabled RX channels while the radar and LVDS configuration can keep more channels active. The record size is `20 + samplesPerRx x ethernetRxChannels x 2` bytes. For 272 samples on two RX channels, each Ethernet record is 20 + 1,088 = **1,108 bytes**, and two records occupy 2,216 bytes in the Ethernet batch. The Ethernet slot capacity is 4,096 payload bytes for this proof of concept. Validate the ADC word order against a known signal or a low-rate LVDS reference on hardware. The interrupt copy competes for MSS and ADCBUF bus time. Maximum sustainable rate and simultaneous LVDS/Ethernet operation require measurement.

## Verification and board checks

The changed C files were compiled with the existing CCS Debug TI ARM compiler. Board timing, congestion, disconnect recovery and PC decoding require hardware verification. Start the listener before configuring Ethernet; query counters before and after a fixed-duration run. Slow the receiver to observe backpressure, restart it to check reconnects, and verify that UART/radar processing continue. Decode mode 1 using the new header, not the previous byte-pattern expectation.
