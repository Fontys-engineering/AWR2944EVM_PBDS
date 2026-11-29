/*
 * Copyright (c) 2026,
 *      Fontys University of Applied Sciences
 *          Mete Han Keskin < m.keskin @ student . fontys . nl >
 *          Vlad Nepriakhin < v.nepriakhin @ student . fontys . nl >
 *      All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions
 * are met:
 * 1. Redistributions of source code must retain the above copyright
 *    notice, this list of conditions and the following disclaimer.
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED BY THE AUTHOR AND CONTRIBUTORS `AS IS'' AND
 * ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 * IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
 * ARE DISCLAIMED.  IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY DIRECT,
 * INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
 * (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
 * SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
 * CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
 * LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
 * OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
 * SUCH DAMAGE.
 */

/* Proof-of-concept plasma processing on the MSS (Doc/09, M1 + M2).
 *
 * Runs once per frame in the UART export task on data the DSS already makes:
 *  - zero-Doppler column of detMatrix = range profile (log2 |x|, Q8)
 *  - azimuthStaticHeatMap = calibrated complex value per azimuth virtual
 *    antenna per range bin, at zero Doppler (only when CFAR found >= 1 object)
 *
 * It finds the flange and the wall near the plasmaGeom hints, takes the bins
 * between them as the plasma ROI, and reports the plasma peak against the ROI
 * median. With plasmaSteer the same search runs on a fixed steered beam.
 *
 * Known PoC shortcuts (future work: DSS stage, Doc/09):
 *  - single subframe; the last configured subframe wins
 *  - antenna columns assumed in lambda/2 units (antGeometryCfg xSpacing 0.5)
 *  - the steering sign must be checked once with a reflector off boresight */

#ifndef _PLASMA_PROC_H
#define _PLASMA_PROC_H

#include <stdint.h>
#include <plasma_types.h>

#define PLASMA_PROC_MAX_BINS 256U        /* profile window searched and sent */
#define PLASMA_PROC_MAX_VANT 16U         /* azimuth virtual antennas */
#define PLASMA_PROC_ROI_MARGIN_BINS 2U   /* keep flange/wall main lobes out */
#define PLASMA_PROC_SCAN_MIN_DEG (-60.0f)
#define PLASMA_PROC_SCAN_MAX_DEG (60.0f)
#define PLASMA_PROC_SCAN_STEP_DEG (2.0f)

typedef struct {
  float flangeM;  /* expected flange range */
  float wallM;    /* expected far wall range */
  float searchM;  /* +- search half width around each hint */
  float plasmaM;  /* > 0: fixed plasma range, else max inside the ROI */
  float steerDeg; /* azimuth of the fixed beam */
  uint8_t geomSet;
  uint8_t steerEnable; /* needs the heatmap: set before sensorStart */
  uint8_t scanRequest; /* one-shot angle scan on the next frame */
  uint8_t rsvd;
} PlasmaProc_Cfg;

typedef struct {
  uint32_t frames;
  uint16_t firstBin; /* profile window */
  uint16_t numBins;
  Plasma_Peak peak[PLASMA_PEAK_COUNT];
  float roiMedianDb;
  uint32_t flags; /* PLASMA_FLAG_* */
  float scanBestDeg;
  float scanBestDb;
  uint8_t scanDone;
} PlasmaProc_Result;

extern PlasmaProc_Cfg gPlasmaProcCfg;
extern PlasmaProc_Result gPlasmaProcRes;

/* At sensor (re)config. antGeomRowCol = antGeometryCfg as {row,col} byte
 * pairs indexed [tx*4 + rx] (physical), as stored by the antGeometryCfg CLI. */
void PlasmaProc_configure(float rangeStepM, uint8_t numVirtAzim, uint8_t numRx,
                          const uint8_t *txAntOrder, const uint8_t *rxAntOrder,
                          const uint8_t *antGeomRowCol);

/* 1 if the DSS must prepare the azimuth heatmap (read at sensorStart). */
uint8_t PlasmaProc_heatmapWanted(void);

/* Per frame. heatImRe: {imag, real} int16 pairs [numRangeBins][numVirtAzim]
 * or NULL. numObjOut == 0 means the heatmap was not refreshed this frame. */
void PlasmaProc_run(const uint16_t *detMatrix, uint16_t numRangeBins,
                    uint16_t numDopplerBins, const int16_t *heatImRe,
                    uint32_t numObjOut);

/* Append the profile/peaks sections to the Ethernet record being built. */
void PlasmaProc_appendSections(void);

#endif
