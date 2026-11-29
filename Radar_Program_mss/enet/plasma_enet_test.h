#ifndef PLASMA_ENET_TEST_H
#define PLASMA_ENET_TEST_H
#include "lwip/api.h"
#include <stdint.h>
#include <plasma_types.h>

/* Largest record (header + sections). Keep well below the lwIP send buffer:
 * the write is non-blocking and a partial write drops the connection. */
#define PLASMA_ENET_RECORD_MAX_BYTES 2048U

void PlasmaEnet_prepareTestRecord(uint32_t frame, uint8_t subframe, uint8_t count);
/* Header of the record being built, e.g. to set flags. */
Plasma_Record *PlasmaEnet_record(void);
/* Append a zeroed section of `bytes` (incl. its header, padded to 4 B).
 * Returns NULL and sets PLASMA_FLAG_TRUNCATED if it does not fit. */
void *PlasmaEnet_addSection(uint16_t type, uint32_t bytes);
size_t PlasmaEnet_testRecordBytes(void);
err_t PlasmaEnet_sendTestRecord(struct netconn *conn, size_t *written);
#endif
