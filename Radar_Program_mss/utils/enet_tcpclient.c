/*
 * Copyright (c) 2001-2003 Swedish Institute of Computer Science.
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without modification,
 * are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 * 2. Redistributions in binary form must reproduce the above copyright notice,
 *    this list of conditions and the following disclaimer in the documentation
 *    and/or other materials provided with the distribution.
 * 3. The name of the author may not be used to endorse or promote products
 *    derived from this software without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE AUTHOR ``AS IS'' AND ANY EXPRESS OR IMPLIED
 * WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF
 * MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT
 * SHALL THE AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
 * EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT
 * OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 * INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 * CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING
 * IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY
 * OF SUCH DAMAGE.
 *
 * This file is part of the lwIP TCP/IP stack.
 *
 * Author: Adam Dunkels <adam@sics.se>
 *
 */

/* ========================================================================== */
/*                             Include Files                                  */
/* ========================================================================== */
#include "FreeRTOS.h"
#include "task.h"
#include <string.h>
#include <stdio.h>
#include <kernel/dpl/SemaphoreP.h>
#include <kernel/dpl/TaskP.h>
#include <kernel/dpl/ClockP.h>
#include "lwip/opt.h"
#include "lwip/sys.h"
#include "lwip/api.h"
#include "enet_apputils.h"
#include "enet/adcbuf_enet.h"
#include "enet/enet_stream_mode.h"
#include "enet/plasma_enet_test.h"

#ifdef SOC_AWR294X
#include <ti/demo/awr294x/mmw/mss/mmw_mss.h>
#endif

#ifdef SOC_AWR2X44P
#include <mmw_mss.h>
#endif

/* ========================================================================== */
/*                           Macros & Typedefs                                */
/* ========================================================================== */

#define HOST_SERVER_PORT  (7)

/* ========================================================================== */
/*                         Structure Declarations                             */
/* ========================================================================== */

/* ========================================================================== */
/*                          Function Declarations                             */
/* ========================================================================== */

/* ========================================================================== */
/*                            Global Variables                                */
/* ========================================================================== */

SemaphoreP_Object objDataSemaphoreHandle;
extern MmwDemo_MSS_MCB gMmwMssMCB;
extern MmwDemo_enetStreamObjData gEnetStreamObjData;

/* Match the previous ENET_PLASMA_TEST_MODE=0 startup behavior. */
static volatile uint8_t sEnetStreamMode = ENET_STREAM_MODE_CARTESIAN;
static volatile uint8_t sEnetStreamPath = ENET_STREAM_PATH_BOTH;

void AppTcp_setStreamMode(uint8_t mode)
{
    if (mode <= ENET_STREAM_MODE_ADCBUF)
    {
        sEnetStreamMode = mode;
    }
}

uint8_t AppTcp_getStreamMode(void)
{
    return sEnetStreamMode;
}

void AppTcp_setStreamPath(uint8_t path)
{
    if (path <= ENET_STREAM_PATH_BOTH)
    {
        sEnetStreamPath = path;
    }
}

uint8_t AppTcp_getStreamPath(void)
{
    return sEnetStreamPath;
}

bool AppTcp_isEthernetEnabled(void)
{
    return sEnetStreamPath != ENET_STREAM_PATH_LVDS;
}

bool AppTcp_isLvdsEnabled(void)
{
    return sEnetStreamPath != ENET_STREAM_PATH_ETHERNET;
}

/* ========================================================================== */
/*                          Function Definitions                              */
/* ========================================================================== */

/* One producer and one consumer on the MSS R5F. Each counter has one writer.
 * Snapshot disables task switching while the CLI copies all counters. */
volatile EnetStreamStats gEnetStats = {0};
void AppTcp_getStats(EnetStreamStats *out)
{
    taskENTER_CRITICAL();
    *out = gEnetStats;
    taskEXIT_CRITICAL();
}

/* Preserve the Cartesian wire format without a large task-stack allocation. */
static uint8_t sTxFrame[6U + sizeof(gEnetStreamObjData.objData)];
#ifdef ENET_STREAM
static uint8_t sAdcBatch[ADC_ENET_BATCH_RECORDS * ADC_ENET_RECORD_MAX_BYTES]
    __attribute__((aligned(128), section(".bss.dss_l3")));
#endif

static void AppTcp_simpleclient(void *pArg)
{
    struct netconn *pConn = NULL;
    bool rawConnection = false;
    (void)pArg;
    SemaphoreP_pend(&gMmwMssMCB.enetCfg.EnetCfgDoneSemHandle,
                    SystemP_WAIT_FOREVER);
    for (;;)
    {
        if (!AppTcp_isEthernetEnabled())
        {
            if (pConn != NULL)
            {
                netconn_delete(pConn);
                pConn = NULL;
            }
            ClockP_usleep(100000U);
            continue;
        }

        const uint8_t mode = AppTcp_getStreamMode();
        const bool rawAdc = mode == ENET_STREAM_MODE_ADCBUF;

        /* The PC can choose a decoder per connection when entering/leaving ADC mode. */
        if (pConn != NULL && rawConnection != rawAdc)
        {
            netconn_delete(pConn);
            pConn = NULL;
        }

        if (pConn == NULL)
        {
            pConn = netconn_new(NETCONN_TCP);
            if ((pConn == NULL) ||
                (netconn_connect(pConn, &gMmwMssMCB.enetCfg.remoteIp,
                                 HOST_SERVER_PORT) != ERR_OK))
            {
                gEnetStats.connectFailed++;
                if (pConn != NULL) netconn_delete(pConn);
                pConn = NULL;
                ClockP_usleep(500000U);
            }
            rawConnection = rawAdc;
            continue;
        }

        err_t err;
        size_t written = 0U;
        size_t expected;
        if (rawAdc)
        {
            if (gEnetStreamObjData.ready != 0U)
            {
                gEnetStreamObjData.ready = 0U;
                ++gEnetStats.sendFailed;
            }
            size_t batchBytes = 0U;
            uint32_t batchRecords = 0U;
            while (batchRecords < ADC_ENET_BATCH_RECORDS)
            {
                size_t recordBytes;
                const void *record = AdcEnet_peek(&recordBytes);
                if (record == NULL)
                    break;
                if (batchBytes + recordBytes > sizeof(sAdcBatch))
                    break;
                memcpy(sAdcBatch + batchBytes, record, recordBytes);
                batchBytes += recordBytes;
                ++batchRecords;
                AdcEnet_release();
            }
            if (batchRecords == 0U)
            {
                SemaphoreP_pend(&objDataSemaphoreHandle, SystemP_WAIT_FOREVER);
                continue;
            }
            expected = batchBytes;
            /* Wait for send space in this task while ADC capture runs separately. */
            AdcEnet_recordWriteStart(batchRecords);
            err = netconn_write(pConn, sAdcBatch, expected, NETCONN_COPY);
            written = (err == ERR_OK) ? expected : 0U;
            AdcEnet_recordWriteResult(err == ERR_OK, batchRecords);
        }
        else
        {
            AdcEnet_discardPending();
            if (gEnetStreamObjData.ready == 0U)
            {
                SemaphoreP_pend(&objDataSemaphoreHandle, SystemP_WAIT_FOREVER);
                continue;
            }
            if (mode == ENET_STREAM_MODE_TEST)
            {
                expected = PlasmaEnet_testRecordBytes();
                err = PlasmaEnet_sendTestRecord(pConn, &written);
            }
            else
            {
                const uint32_t numObj = gEnetStreamObjData.numObj;
                if (numObj == 0U)
                {
                    gEnetStats.skippedEmpty++;
                    gEnetStreamObjData.ready = 0U;
                    continue;
                }
                if (numObj > sizeof(gEnetStreamObjData.objData) /
                             sizeof(DPIF_PointCloudCartesian))
                {
                    gEnetStats.sendFailed++;
                    gEnetStreamObjData.ready = 0U;
                    continue;
                }
                expected = 6U + sizeof(DPIF_PointCloudCartesian) * numObj;
                memcpy(sTxFrame, &numObj, 4U);
                memcpy(sTxFrame + 4U, &gEnetStreamObjData.dummy, 2U);
                memcpy(sTxFrame + 6U, gEnetStreamObjData.objData, expected - 6U);
                err = netconn_write_partly(pConn, sTxFrame, expected,
                                           NETCONN_COPY | NETCONN_DONTBLOCK, &written);
            }
            gEnetStreamObjData.ready = 0U;
        }
        /* The nonblocking modes can drop on backpressure before sending bytes.
         * A partial record requires a fresh TCP stream. A failed ADC write
         * also requires a fresh stream because its byte count is unknown. */
        if ((err == ERR_OK) && (written == expected))
        {
            if (!rawAdc)
                ++gEnetStats.sent;
        }
        else
        {
            const bool backpressure = err == ERR_MEM || err == ERR_WOULDBLOCK ||
                                      (err == ERR_OK && written < expected);
            if (!rawAdc)
            {
                ++gEnetStats.sendFailed;
                if (backpressure) ++gEnetStats.backpressureDrops;
                if (written != 0U) ++gEnetStats.partialWrites;
            }
            if (rawAdc || written != 0U || !backpressure)
            {
                netconn_delete(pConn);
                pConn = NULL;
            }
        }
    }
}

void AppTcp_startClient(void)
{
    int32_t status = SystemP_SUCCESS;

    status = SemaphoreP_constructBinary(&objDataSemaphoreHandle, 0);
    DebugP_assert(SystemP_SUCCESS == status);

    sys_thread_new("tcpinit_thread", AppTcp_simpleclient, NULL, DEFAULT_THREAD_STACKSIZE, DEFAULT_THREAD_PRIO);
}
