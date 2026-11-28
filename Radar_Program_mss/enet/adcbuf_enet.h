#ifndef ADCBUF_ENET_H
#define ADCBUF_ENET_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <drivers/adcbuf.h>

#define ADC_ENET_MAX_BYTES          4096U
#define ADC_ENET_HEADER_BYTES       20U
#define ADC_ENET_RECORD_MAX_BYTES  (ADC_ENET_HEADER_BYTES + ADC_ENET_MAX_BYTES)
#define ADC_ENET_SLOTS              16U
#define ADC_ENET_BATCH_RECORDS       2U
#define ADC_ENET_MAX_RX_CHANNELS     2U

typedef struct
{
    uint32_t captured, queued, ringFull, missingIrqs, unexpectedIrqs;
    uint32_t accepted, writeFailed, writes, discarded;
} AdcEnet_Stats;

/* Call with RF stopped and the ADCBUF channels already configured. */
bool AdcEnet_arm(ADCBuf_Handle adcBuf, uint16_t samples, uint8_t rxMask,
                 uint16_t chirpsPerFrame);
void AdcEnet_disarm(void);
void AdcEnet_captureChirp(void);

/* Only the TCP task may acquire and release ring records. */
const void *AdcEnet_peek(size_t *bytes);
void AdcEnet_release(void);
void AdcEnet_discardPending(void);
void AdcEnet_recordWriteStart(uint32_t records);
void AdcEnet_recordWriteResult(bool accepted, uint32_t records);
void AdcEnet_getStats(AdcEnet_Stats *out);

#endif
