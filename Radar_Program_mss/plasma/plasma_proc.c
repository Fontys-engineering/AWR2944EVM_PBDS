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

#include <math.h>
#include <string.h>

#include <enet/plasma_enet_test.h>
#include <plasma/plasma_mss.h>
#include <plasma/plasma_proc.h>

/* detMatrix is log2|x| in Q8 (DPIF_DETMATRIX_DATA_QFORMAT): dB = v/256 * 20log10(2) */
#define PLASMA_LOG2Q8_TO_DB (6.0206f / 256.0f)
#define PLASMA_PI 3.14159265f
#define PLASMA_DEG2RAD (PLASMA_PI / 180.0f)

PlasmaProc_Cfg gPlasmaProcCfg;
PlasmaProc_Result gPlasmaProcRes;

/* array geometry, from PlasmaProc_configure() */
static float sRangeStepM;
static uint8_t sNumVirtAzim;
static float sCol[PLASMA_PROC_MAX_VANT]; /* column of heatmap antenna v, lambda/2 units */

/* steering weights for sWeightDeg */
static float sWRe[PLASMA_PROC_MAX_VANT], sWIm[PLASMA_PROC_MAX_VANT];
static float sWeightDeg;
static uint8_t sWeightValid;

/* profiles of the current window, dB */
static float sProfDb[PLASMA_PROC_MAX_BINS];
static float sSteerDb[PLASMA_PROC_MAX_BINS];
static float sSortTmp[PLASMA_PROC_MAX_BINS];

void PlasmaProc_configure(float rangeStepM, uint8_t numVirtAzim, uint8_t numRx,
                          const uint8_t *txAntOrder, const uint8_t *rxAntOrder,
                          const uint8_t *antGeomRowCol) {
  uint32_t t, r, v;

  sRangeStepM = rangeStepM;
  sNumVirtAzim = (numVirtAzim > PLASMA_PROC_MAX_VANT) ? PLASMA_PROC_MAX_VANT : numVirtAzim;

  /* heatmap order is chirp order: v = t*numRx + r (azimuth TXs first) */
  for (v = 0U; v < sNumVirtAzim; v++) {
    t = v / numRx;
    r = v % numRx;
    sCol[v] = (float)antGeomRowCol[2U * (txAntOrder[t] * 4U + rxAntOrder[r]) + 1U];
  }
  sWeightValid = 0U;
}

uint8_t PlasmaProc_heatmapWanted(void) {
  return gPlasmaProcCfg.steerEnable;
}

/* w_v = exp(-j*pi*col_v*sin(theta)) / N, unit gain toward theta (as FREAK) */
static void PlasmaProc_weights(float deg, float *wRe, float *wIm) {
  uint32_t v;
  float s = sinf(deg * PLASMA_DEG2RAD);
  float n = (sNumVirtAzim > 0U) ? (float)sNumVirtAzim : 1.0f;

  for (v = 0U; v < sNumVirtAzim; v++) {
    float ph = -PLASMA_PI * sCol[v] * s;
    wRe[v] = cosf(ph) / n;
    wIm[v] = sinf(ph) / n;
  }
}

/* steered power of range bin k in dB */
static float PlasmaProc_beamDb(const int16_t *heat, uint32_t k, const float *wRe,
                               const float *wIm) {
  const int16_t *h = &heat[2U * k * sNumVirtAzim];
  float yr = 0.0f, yi = 0.0f;
  uint32_t v;

  for (v = 0U; v < sNumVirtAzim; v++) {
    float hi = (float)h[2U * v];      /* cmplx16ImRe_t: imag first */
    float hr = (float)h[2U * v + 1U];
    yr += hr * wRe[v] - hi * wIm[v];
    yi += hr * wIm[v] + hi * wRe[v];
  }
  return 10.0f * log10f(yr * yr + yi * yi + 1e-6f);
}

/* metres (true range) -> absolute range bin, clamped */
static int32_t PlasmaProc_bin(float m, uint16_t numRangeBins) {
  int32_t k = (int32_t)((m + gPlasmaCfg.rangeOffsetM) / sRangeStepM + 0.5f);
  if (k < 0) k = 0;
  if (k >= (int32_t)numRangeBins) k = (int32_t)numRangeBins - 1;
  return k;
}

/* peak at window index i (fixed) or max in [lo, hi] (window indices) */
static void PlasmaProc_peak(const float *p, int32_t n, int32_t lo, int32_t hi,
                            int32_t fixedIdx, Plasma_Peak *out) {
  int32_t i, best;
  float delta = 0.0f;

  memset(out, 0, sizeof(*out));
  if (lo < 0) lo = 0;
  if (hi > n - 1) hi = n - 1;
  if (lo > hi) return;

  if (fixedIdx >= 0) {
    best = (fixedIdx < lo) ? lo : ((fixedIdx > hi) ? hi : fixedIdx);
  } else {
    best = lo;
    for (i = lo + 1; i <= hi; i++) {
      if (p[i] > p[best]) best = i;
    }
  }

  /* parabolic interpolation on dB, only for a real local max */
  if ((best > 0) && (best < n - 1) && (p[best] >= p[best - 1]) && (p[best] >= p[best + 1])) {
    float den = p[best - 1] - 2.0f * p[best] + p[best + 1];
    if (den < -1e-6f) delta = 0.5f * (p[best - 1] - p[best + 1]) / den;
  }

  out->bin = (uint16_t)(gPlasmaProcRes.firstBin + best);
  out->rangeM = ((float)out->bin + delta) * sRangeStepM - gPlasmaCfg.rangeOffsetM;
  out->levelDb = p[best];
  out->valid = 1U;
}

static float PlasmaProc_median(const float *p, int32_t lo, int32_t hi) {
  int32_t n = hi - lo + 1, i, j;

  for (i = 0; i < n; i++) { /* insertion sort, n <= 256 */
    float x = p[lo + i];
    for (j = i; (j > 0) && (sSortTmp[j - 1] > x); j--) sSortTmp[j] = sSortTmp[j - 1];
    sSortTmp[j] = x;
  }
  return sSortTmp[n / 2];
}

/* one-shot: power at bin k for every angle, keep the best */
static void PlasmaProc_scan(const int16_t *heat, uint32_t k) {
  float wRe[PLASMA_PROC_MAX_VANT], wIm[PLASMA_PROC_MAX_VANT];
  float deg, db;

  gPlasmaProcRes.scanBestDb = -1000.0f;
  for (deg = PLASMA_PROC_SCAN_MIN_DEG; deg <= PLASMA_PROC_SCAN_MAX_DEG + 0.01f;
       deg += PLASMA_PROC_SCAN_STEP_DEG) {
    PlasmaProc_weights(deg, wRe, wIm);
    db = PlasmaProc_beamDb(heat, k, wRe, wIm);
    if (db > gPlasmaProcRes.scanBestDb) {
      gPlasmaProcRes.scanBestDb = db;
      gPlasmaProcRes.scanBestDeg = deg;
    }
  }
  gPlasmaProcRes.scanDone = 1U;
}

void PlasmaProc_run(const uint16_t *detMatrix, uint16_t numRangeBins,
                    uint16_t numDopplerBins, const int16_t *heatImRe,
                    uint32_t numObjOut) {
  PlasmaProc_Cfg *c = &gPlasmaProcCfg;
  PlasmaProc_Result *res = &gPlasmaProcRes;
  const float *prof = sProfDb;
  uint8_t heatOk = (heatImRe != NULL) && (numObjOut > 0U) && (sNumVirtAzim > 0U);
  int32_t kLo, kHi, n, i, roiLo, roiHi, fixedIdx;

  res->frames++;
  res->flags = 0U;
  res->numBins = 0U;
  memset(res->peak, 0, sizeof(res->peak));
  if ((detMatrix == NULL) || (sRangeStepM <= 0.0f) || (numRangeBins == 0U)) return;

  /* profile window: around the hints, or the start of the profile */
  if (c->geomSet) {
    kLo = PlasmaProc_bin(c->flangeM - c->searchM, numRangeBins);
    kHi = PlasmaProc_bin(c->wallM + c->searchM, numRangeBins);
  } else {
    kLo = 0;
    kHi = (int32_t)numRangeBins - 1;
  }
  if (kHi - kLo + 1 > (int32_t)PLASMA_PROC_MAX_BINS) kHi = kLo + (int32_t)PLASMA_PROC_MAX_BINS - 1;
  n = kHi - kLo + 1;
  res->firstBin = (uint16_t)kLo;
  res->numBins = (uint16_t)n;

  for (i = 0; i < n; i++) {
    sProfDb[i] = (float)detMatrix[(uint32_t)(kLo + i) * numDopplerBins] * PLASMA_LOG2Q8_TO_DB;
  }

  /* fixed beam, from the azimuth heatmap */
  if (c->steerEnable) {
    if (heatOk) {
      if (!sWeightValid || (sWeightDeg != c->steerDeg)) {
        PlasmaProc_weights(c->steerDeg, sWRe, sWIm);
        sWeightDeg = c->steerDeg;
        sWeightValid = 1U;
      }
      for (i = 0; i < n; i++) sSteerDb[i] = PlasmaProc_beamDb(heatImRe, (uint32_t)(kLo + i), sWRe, sWIm);
      prof = sSteerDb;
      res->flags |= PLASMA_FLAG_STEERED;
    } else {
      res->flags |= PLASMA_FLAG_HEAT_STALE;
    }
  }

  if (!c->geomSet) return; /* profile only */
  res->flags |= PLASMA_FLAG_GEOM_SET;

  PlasmaProc_peak(prof, n, PlasmaProc_bin(c->flangeM - c->searchM, numRangeBins) - kLo,
                  PlasmaProc_bin(c->flangeM + c->searchM, numRangeBins) - kLo, -1,
                  &res->peak[PLASMA_PEAK_FLANGE]);
  PlasmaProc_peak(prof, n, PlasmaProc_bin(c->wallM - c->searchM, numRangeBins) - kLo,
                  PlasmaProc_bin(c->wallM + c->searchM, numRangeBins) - kLo, -1,
                  &res->peak[PLASMA_PEAK_WALL]);
  if (!res->peak[PLASMA_PEAK_FLANGE].valid || !res->peak[PLASMA_PEAK_WALL].valid) return;

  /* plasma ROI = between the two, outside their main lobes */
  roiLo = (int32_t)res->peak[PLASMA_PEAK_FLANGE].bin - kLo + (int32_t)PLASMA_PROC_ROI_MARGIN_BINS;
  roiHi = (int32_t)res->peak[PLASMA_PEAK_WALL].bin - kLo - (int32_t)PLASMA_PROC_ROI_MARGIN_BINS;
  if (roiLo > roiHi) return;

  res->roiMedianDb = PlasmaProc_median(prof, roiLo, roiHi);
  /* a fixed plasma bin avoids the upward bias of taking the max of noise */
  fixedIdx = (c->plasmaM > 0.0f) ? (PlasmaProc_bin(c->plasmaM, numRangeBins) - kLo) : -1;
  PlasmaProc_peak(prof, n, roiLo, roiHi, fixedIdx, &res->peak[PLASMA_PEAK_PLASMA]);

  if (res->peak[PLASMA_PEAK_PLASMA].levelDb - res->roiMedianDb > gPlasmaCfg.snrThrDb) {
    res->flags |= PLASMA_FLAG_VALID;
  }

  if (c->scanRequest && heatOk) {
    PlasmaProc_scan(heatImRe, res->peak[PLASMA_PEAK_PLASMA].bin);
    c->scanRequest = 0U;
  }
}

static void PlasmaProc_addProfile(uint16_t type, const float *db) {
  uint32_t i, n = gPlasmaProcRes.numBins;
  Plasma_SectRangeProfile *s = (Plasma_SectRangeProfile *)PlasmaEnet_addSection(
      type, sizeof(Plasma_SectRangeProfile) + n * sizeof(uint16_t));
  uint16_t *pow;

  if (s == NULL) return;
  s->firstBin = gPlasmaProcRes.firstBin;
  s->numBins = (uint16_t)n;
  s->binSizeM = sRangeStepM;
  pow = (uint16_t *)(s + 1);
  for (i = 0U; i < n; i++) {
    float x = db[i] * 100.0f;
    pow[i] = (x <= 0.0f) ? 0U : ((x >= 65535.0f) ? 65535U : (uint16_t)x);
  }
}

void PlasmaProc_appendSections(void) {
  PlasmaProc_Result *res = &gPlasmaProcRes;
  const Plasma_Peak *pl = &res->peak[PLASMA_PEAK_PLASMA];
  Plasma_SectBoundary *b;
  Plasma_SectPeaks *pk;

  PlasmaEnet_record()->flags |= res->flags;
  if (res->numBins == 0U) return;

  /* BOUNDARY is "always present" in Doc/07: plasma peak, no velocity/phase yet */
  b = (Plasma_SectBoundary *)PlasmaEnet_addSection(PLASMA_SECT_BOUNDARY, sizeof(*b));
  if (b != NULL) {
    b->rangeM = pl->rangeM;
    b->snrDb = pl->valid ? (pl->levelDb - res->roiMedianDb) : 0.0f;
    b->peakBin = pl->bin;
  }

  pk = (Plasma_SectPeaks *)PlasmaEnet_addSection(PLASMA_SECT_PEAKS, sizeof(*pk));
  if (pk != NULL) {
    pk->roiMedianDb = res->roiMedianDb;
    pk->steerDeg = (res->flags & PLASMA_FLAG_STEERED) ? gPlasmaProcCfg.steerDeg : 0.0f;
    memcpy(pk->peak, res->peak, sizeof(pk->peak));
  }

  PlasmaProc_addProfile(PLASMA_SECT_RANGE_PROFILE, sProfDb);
  if (res->flags & PLASMA_FLAG_STEERED) {
    PlasmaProc_addProfile(PLASMA_SECT_STEERED_PROFILE, sSteerDb);
  }
}
