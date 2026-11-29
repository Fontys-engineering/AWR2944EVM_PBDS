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

#include <stdlib.h>
#include <string.h>
#include <ti/demo/awr294x/mmw/mss/mmw_mss.h>

#include <plasma/plasma_cli.h>
#include <plasma/plasma_mss.h>
#include <plasma/plasma_proc.h>

/* bump UP as commands are added */
#define PLASMA_CLI_NUM_CMDS 5U

#define PLASMA_CLI_MAX_SUBFRAMES 4
#define PLASMA_CLI_MAX_PHASE_BINS 7U

extern MmwDemo_MSS_MCB gMmwMssMCB;

/* write to cli current cfgs relevant to plasma*/
static int32_t PlasmaCli_stats(int32_t argc, char *argv[]) {
  CLI_write("plasmaCfg: sf=%d gate=[%.3f %.3f]m snrThr=%.1fdB nPh=%d "
            "objDet=%d mask=0x%x\n",
            gPlasmaCfg.subFrameIdx, gPlasmaCfg.gateMinM, gPlasmaCfg.gateMaxM,
            gPlasmaCfg.snrThrDb, gPlasmaCfg.nPhaseBins, gPlasmaCfg.objDetEnable,
            gPlasmaCfg.outputMask);
  CLI_write("plasmaCalib: rangeOffset=%.4fm phaseOffset=%.4frad\n",
            gPlasmaCfg.rangeOffsetM, gPlasmaCfg.phaseOffsetRad);

  /* MSS PoC results (plasma_proc.c), copied once so the print is consistent */
  {
    PlasmaProc_Cfg c = gPlasmaProcCfg;
    PlasmaProc_Result r = gPlasmaProcRes;
    const char *name[PLASMA_PEAK_COUNT] = {"flange", "plasma", "wall"};
    uint32_t i;

    CLI_write("plasmaGeom: set=%d flange=%.3fm wall=%.3fm search=%.3fm "
              "plasma=%.3fm\n",
              c.geomSet, c.flangeM, c.wallM, c.searchM, c.plasmaM);
    CLI_write("plasmaSteer: on=%d az=%.1fdeg\n", c.steerEnable, c.steerDeg);
    CLI_write("frames=%u flags=0x%x window=bin %u+%u roiMedian=%.1fdB\n",
              r.frames, r.flags, r.firstBin, r.numBins, r.roiMedianDb);
    for (i = 0U; i < PLASMA_PEAK_COUNT; i++) {
      CLI_write("  %s: valid=%d %.3fm bin=%u %.1fdB\n", name[i],
                r.peak[i].valid, r.peak[i].rangeM, r.peak[i].bin,
                r.peak[i].levelDb);
    }
    if (r.scanDone) {
      CLI_write("  scan: best az=%.1fdeg (%.1fdB)\n", r.scanBestDeg,
                r.scanBestDb);
    }
  }
  return 0;
}

/* plasmaGeom <flangeM> <wallM> <searchM> [plasmaM]
 * approximate flange/wall ranges; the firmware searches +-searchM around them.
 * plasmaM > 0 fixes the plasma bin (no max search), 0/omitted = ROI max. */
static int32_t PlasmaCli_geom(int32_t argc, char *argv[]) {
  PlasmaProc_Cfg c = gPlasmaProcCfg;

  if ((argc != 4) && (argc != 5)) {
    CLI_write("Error: Invalid usage of the CLI command\n");
    return -1;
  }
  c.flangeM = (float)atof(argv[1]);
  c.wallM = (float)atof(argv[2]);
  c.searchM = (float)atof(argv[3]);
  c.plasmaM = (argc == 5) ? (float)atof(argv[4]) : 0.0f;

  if ((c.flangeM < 0.0f) || (c.searchM <= 0.0f) ||
      (c.wallM - c.searchM <= c.flangeM + c.searchM)) {
    CLI_write("Error: need flange+search < wall-search, search > 0\n");
    return -1;
  }
  if ((c.plasmaM > 0.0f) && ((c.plasmaM <= c.flangeM) || (c.plasmaM >= c.wallM))) {
    CLI_write("Error: plasmaM must lie between flange and wall\n");
    return -1;
  }
  c.geomSet = 1U;
  gPlasmaProcCfg = c;
  return 0;
}

/* plasmaSteer <azDeg> | off | scan
 * <azDeg>: fixed beam; enabling it needs sensorStop/sensorStart once, as the
 *          DSS only prepares the azimuth heatmap when started with it.
 * scan:    one-shot sweep at the plasma bin, result in plasmaStats. */
static int32_t PlasmaCli_steer(int32_t argc, char *argv[]) {
  if (argc != 2) {
    CLI_write("Error: Invalid usage of the CLI command\n");
    return -1;
  }
  if (strcmp(argv[1], "off") == 0) {
    gPlasmaProcCfg.steerEnable = 0U;
    return 0;
  }
  if (strcmp(argv[1], "scan") == 0) {
    if (!gPlasmaProcCfg.steerEnable) {
      CLI_write("Error: set an angle first (enables the heatmap)\n");
      return -1;
    }
    gPlasmaProcRes.scanDone = 0U;
    gPlasmaProcCfg.scanRequest = 1U;
    return 0;
  }
  {
    float deg = (float)atof(argv[1]);
    if ((deg < -90.0f) || (deg > 90.0f)) {
      CLI_write("Error: azDeg must be -90..90\n");
      return -1;
    }
    if (!gPlasmaProcCfg.steerEnable &&
        (gMmwMssMCB.sensorState == MmwDemo_SensorState_STARTED)) {
      CLI_write("Note: heatmap starts after sensorStop + sensorStart\n");
    }
    gPlasmaProcCfg.steerDeg = deg;
    gPlasmaProcCfg.steerEnable = 1U;
  }
  return 0;
}

/* read args and config plasma settings @ runtime */
/* parse into a local copy, only commit to gPlasmaCfg if all checks pass */
static int32_t PlasmaCli_cfg(int32_t argc, char *argv[]) {

  Plasma_Cfg cfg = gPlasmaCfg;

  int32_t subFrameIdx, nPhaseBins, objDetEnable;

  if (argc != 8) {
    CLI_write("Error: Invalid usage of the CLI command\n");
    return -1;
  }

  subFrameIdx = atoi(argv[1]);
  cfg.gateMinM = (float)atof(argv[2]);
  cfg.gateMaxM = (float)atof(argv[3]);
  cfg.snrThrDb = (float)atof(argv[4]);
  nPhaseBins = atoi(argv[5]);
  objDetEnable = atoi(argv[6]);
  cfg.outputMask = (uint32_t)strtoul(argv[7], NULL, 0);

  if ((subFrameIdx < -1) || (subFrameIdx >= PLASMA_CLI_MAX_SUBFRAMES)) {
    CLI_write("Error: subFrameIdx must be -1..%d\n",
              PLASMA_CLI_MAX_SUBFRAMES - 1);
    return -1;
  }
  if ((cfg.gateMinM < 0.0f) || (cfg.gateMinM >= cfg.gateMaxM)) {
    CLI_write("Error: need 0 <= gateMinM < gateMaxM\n");
    return -1;
  }
  if ((nPhaseBins < 1) || (nPhaseBins > (int32_t)PLASMA_CLI_MAX_PHASE_BINS) ||
      ((nPhaseBins & 1) == 0)) {
    CLI_write("Error: nPhaseBins must be odd, 1..%d\n",
              PLASMA_CLI_MAX_PHASE_BINS);
    return -1;
  }
  if ((objDetEnable != 0) && (objDetEnable != 1)) {
    CLI_write("Error: objDetEnable must be 0 or 1\n");
    return -1;
  }

  cfg.subFrameIdx = (int8_t)subFrameIdx;
  cfg.nPhaseBins = (uint8_t)nPhaseBins;
  cfg.objDetEnable = (uint8_t)objDetEnable;

  /* static fields change memory/chain layout, only allowed when stopped */
  if ((gMmwMssMCB.sensorState == MmwDemo_SensorState_STARTED) &&
      ((cfg.nPhaseBins != gPlasmaCfg.nPhaseBins) ||
       (cfg.objDetEnable != gPlasmaCfg.objDetEnable))) {
    CLI_write("Error: nPhaseBins/objDetEnable need sensorStop first\n");
    return -1;
  }

  gPlasmaCfg = cfg;
  return 0;
}

/* load plasma relevant calibration settings*/
/*rangeOffsetM compensates for signal travel time over waveguide/cables,
 * (measured_dist-true_dist) */
/* phaseOffsetRad is optional, keeps its previous value when omitted */
static int32_t PlasmaCli_calib(int32_t argc, char *argv[]) {
  if ((argc != 2) && (argc != 3)) {
    CLI_write("Error: Invalid usage of the CLI command\n");
    return -1;
  }

  gPlasmaCfg.rangeOffsetM = (float)atof(argv[1]);
  if (argc == 3) {
    gPlasmaCfg.phaseOffsetRad = (float)atof(argv[2]);
  }
  return 0;
}

int32_t PlasmaCli_register(CLI_Cfg *cfg, uint32_t *cnt) {
  /* CLI_open writes "help" after the last entry, unchecked:
   keep one slot free */
  if ((*cnt + PLASMA_CLI_NUM_CMDS) >= CLI_MAX_CMD) {
    return -1;
  }
  cfg->tableEntry[*cnt].cmd = "plasmaStats";
  cfg->tableEntry[*cnt].helpString = "No arguments";
  cfg->tableEntry[*cnt].cmdHandlerFxn = PlasmaCli_stats;
  (*cnt)++;

  cfg->tableEntry[*cnt].cmd = "plasmaCfg";
  cfg->tableEntry[*cnt].helpString =
      "<subFrameIdx> <gateMinM> <gateMaxM> <snrThrDb> <nPhaseBins> "
      "<objDetEnable> <outputMask>";
  cfg->tableEntry[*cnt].cmdHandlerFxn = PlasmaCli_cfg;
  (*cnt)++;

  cfg->tableEntry[*cnt].cmd = "plasmaCalib";
  cfg->tableEntry[*cnt].helpString = "<rangeOffsetM> [<phaseOffsetRad>]";
  cfg->tableEntry[*cnt].cmdHandlerFxn = PlasmaCli_calib;
  (*cnt)++;

  cfg->tableEntry[*cnt].cmd = "plasmaGeom";
  cfg->tableEntry[*cnt].helpString = "<flangeM> <wallM> <searchM> [<plasmaM>]";
  cfg->tableEntry[*cnt].cmdHandlerFxn = PlasmaCli_geom;
  (*cnt)++;

  cfg->tableEntry[*cnt].cmd = "plasmaSteer";
  cfg->tableEntry[*cnt].helpString = "<azDeg> | off | scan";
  cfg->tableEntry[*cnt].cmdHandlerFxn = PlasmaCli_steer;
  (*cnt)++;

  return 0;
}
