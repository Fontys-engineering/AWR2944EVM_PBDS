#ifndef ENET_STREAM_MODE_H
#define ENET_STREAM_MODE_H

#include <stdbool.h>
#include <stdint.h>

#define ENET_STREAM_MODE_CARTESIAN (0U)
#define ENET_STREAM_MODE_TEST      (1U)
#define ENET_STREAM_MODE_ADCBUF    (2U)

#define ENET_STREAM_PATH_LVDS      (0U)
#define ENET_STREAM_PATH_ETHERNET  (1U)
#define ENET_STREAM_PATH_BOTH      (2U)

typedef struct {
    uint32_t produced, queued, droppedBusy, droppedSize;
    uint32_t sent, sendFailed, backpressureDrops, partialWrites;
    uint32_t connectFailed, skippedEmpty;
} EnetStreamStats;
extern volatile EnetStreamStats gEnetStats;
void AppTcp_getStats(EnetStreamStats *out);

/* The hook for the enet stream testing, the TCP sender reads it once per radar result. */
void AppTcp_setStreamMode(uint8_t mode);
uint8_t AppTcp_getStreamMode(void);

/* Transport selection. The default keeps the existing combined behavior. */
void AppTcp_setStreamPath(uint8_t path);
uint8_t AppTcp_getStreamPath(void);
bool AppTcp_isEthernetEnabled(void);
bool AppTcp_isLvdsEnabled(void);

#endif
