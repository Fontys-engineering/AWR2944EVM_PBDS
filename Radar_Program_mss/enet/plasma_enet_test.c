#include <string.h>
#include <plasma_types.h>
#include <kernel/dpl/ClockP.h>
#include "plasma_enet_test.h"
#include "enet_stream_mode.h"

/* One record = 48 B header + sections appended with PlasmaEnet_addSection().
 * Only touched by the producer while gEnetStreamObjData.ready == 0, and by the
 * TCP task while ready == 1, so no extra locking is needed. */
static uint64_t sRecStore[PLASMA_ENET_RECORD_MAX_BYTES / sizeof(uint64_t)]; /* 8 B aligned */
#define sRec ((Plasma_Record *)sRecStore)
static uint32_t sSequence;

void PlasmaEnet_prepareTestRecord(uint32_t frame, uint8_t subframe, uint8_t count)
{
    memset(sRec, 0, sizeof(Plasma_Record)); /* Clear the header before filling it. */
    sRec->magic = PLASMA_RECORD_MAGIC;
    sRec->version = PLASMA_RECORD_VERSION;
    sRec->headerBytes = sizeof(Plasma_Record); /* 48 bytes */
    sRec->totalBytes = sizeof(Plasma_Record); /* grows with each section */
    sRec->seq = sSequence++; /* Increment on each preparation. */
    sRec->frameNumber = frame; /* producer */
    sRec->timestampUs = ClockP_getTimeUsec();
    sRec->subFrameIdx = subframe; /* producer */
    sRec->numSubFrames = count; /* producer */
    sRec->numSections = 0U;

    sRec->fCenterKHz = 79000000U; /* Dummy chirp center frequency (79 GHz). */
    sRec->dspCycles = 0U; /* no DSS plasma stage yet */
    sRec->flags = 0U; /* set by PlasmaProc_appendSections() */
}

Plasma_Record *PlasmaEnet_record(void) { return sRec; }

void *PlasmaEnet_addSection(uint16_t type, uint32_t bytes)
{
    uint32_t padded = (bytes + 3U) & ~3U; /* sections are 4 B aligned */
    Plasma_SectionHdr *hdr;

    if ((sRec->totalBytes + padded) > PLASMA_ENET_RECORD_MAX_BYTES)
    {
        sRec->flags |= PLASMA_FLAG_TRUNCATED;
        return NULL;
    }
    hdr = (Plasma_SectionHdr *)((uint8_t *)sRecStore + sRec->totalBytes);
    memset(hdr, 0, padded);
    hdr->type = type;
    hdr->bytes = padded;
    sRec->totalBytes += padded;
    sRec->numSections++;
    return hdr;
}

size_t PlasmaEnet_testRecordBytes(void) { return sRec->totalBytes; }

err_t PlasmaEnet_sendTestRecord(struct netconn *conn, size_t *written)
{
    EnetStreamStats stats;
    AppTcp_getStats(&stats);

    /* Network write failures are tracked separately by enetStats. */
    sRec->dropCount = stats.droppedBusy + stats.droppedSize;
    return netconn_write_partly(conn, sRecStore, sRec->totalBytes,
                               NETCONN_COPY | NETCONN_DONTBLOCK, written);
}
