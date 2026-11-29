#include <string.h>
#include <plasma_types.h>
#include <kernel/dpl/ClockP.h>
#include "plasma_enet_test.h"
#include "enet_stream_mode.h"

static Plasma_Record sTestRecord;
static uint32_t sSequence;

void PlasmaEnet_prepareTestRecord(uint32_t frame, uint8_t subframe, uint8_t count)
{
    memset(&sTestRecord, 0, sizeof(sTestRecord)); /* Clear the record before filling it. */
    sTestRecord.magic = PLASMA_RECORD_MAGIC;
    sTestRecord.version = PLASMA_RECORD_VERSION;
    sTestRecord.headerBytes = sizeof(sTestRecord); /* 48 bytes */
    sTestRecord.totalBytes = sizeof(sTestRecord); /* 48 bytes */
    sTestRecord.seq = sSequence++; /* Increment on each preparation. */
    sTestRecord.frameNumber = frame; /* producer */
    sTestRecord.timestampUs = ClockP_getTimeUsec();
    sTestRecord.subFrameIdx = subframe; /* producer */
    sTestRecord.numSubFrames = count; /* producer */
    sTestRecord.numSections = 0U; /* Header-only record. */

    sTestRecord.fCenterKHz = 79000000U; /* Dummy chirp center frequency (79 GHz). */
    sTestRecord.dspCycles = 12345U; /* Dummy DSP cycle count. */
    sTestRecord.flags = PLASMA_FLAG_VALID; /* Dummy status flag for decoder testing. */
}

size_t PlasmaEnet_testRecordBytes(void) { return sizeof(sTestRecord); }

err_t PlasmaEnet_sendTestRecord(struct netconn *conn, size_t *written)
{
    EnetStreamStats stats;
    AppTcp_getStats(&stats);

    /* Network write failures are tracked separately by enetStats. */
    sTestRecord.dropCount = stats.droppedBusy + stats.droppedSize;
    return netconn_write_partly(conn, &sTestRecord, sizeof(sTestRecord),
                               NETCONN_COPY | NETCONN_DONTBLOCK, written);
}
