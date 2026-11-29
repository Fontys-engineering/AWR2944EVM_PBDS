#include "adcbuf_enet.h"

#include <stdatomic.h>
#include "FreeRTOS.h"
#include <drivers/hw_include/awr294x/cslr_intr_mss.h>
#include <kernel/dpl/HwiP.h>
#include <kernel/dpl/SemaphoreP.h>

#define ADC_ENET_MAGIC           0x31434441U /* ADC1 */
#define ADC_ENET_REAL16_RX_MAJOR 1U
#define ADC_ENET_RX_CHANNELS    4U

typedef struct
{
    uint32_t magic;
    uint32_t frameNumber;
    uint16_t chirpIndex;
    uint16_t samplesPerRx;
    uint8_t rxMask;
    uint8_t format;
    uint16_t chirpsPerFrame;
    uint32_t payloadBytes;
} AdcEnet_Header;

typedef struct
{
    AdcEnet_Header header;
    uint32_t samples[ADC_ENET_MAX_BYTES / sizeof(uint32_t)];
} AdcEnet_Record;

_Static_assert(sizeof(AdcEnet_Header) == 20U, "ADC TCP header layout");
_Static_assert(offsetof(AdcEnet_Record, samples) == 20U, "ADC TCP payload offset");
_Static_assert(ATOMIC_INT_LOCK_FREE == 2, "ISR ring indices must be lock-free");

extern SemaphoreP_Object objDataSemaphoreHandle;
static AdcEnet_Record sRing[ADC_ENET_SLOTS]
    __attribute__((aligned(128), section(".bss.dss_l3")));
static _Atomic unsigned int sWriteIndex, sReadIndex;
static volatile AdcEnet_Stats sStats;

static HwiP_Object sFrameHwi;
static bool sFrameHwiReady;
static volatile bool sArmed;
static bool sInFrame;
static uint32_t sFrameNumber, sChirpIndex;
static const volatile uint32_t *sRxSource[ADC_ENET_RX_CHANNELS];
static uint8_t sNumRx;
static AdcEnet_Header sHeader;

static void AdcEnet_frameStart(void *arg)
{
    (void)arg;
    if (!sArmed)
        return;

    if (sInFrame && sChirpIndex < sHeader.chirpsPerFrame)
        sStats.missingIrqs += sHeader.chirpsPerFrame - sChirpIndex;

    ++sFrameNumber;
    sChirpIndex = 0U;
    sInFrame = true;
}

bool AdcEnet_arm(ADCBuf_Handle adcBuf, uint16_t samples, uint8_t rxMask,
                 uint16_t chirpsPerFrame)
{
    uint8_t numRx = 0U;
    uint8_t ethernetRxMask = 0U;

    /* Copy complete 32-bit words from the ADCBUF read aperture. */
    if (samples == 0U || (samples & 1U) != 0U || chirpsPerFrame == 0U ||
        rxMask == 0U || (rxMask & ~0x0FU) != 0U)
        return false;

    for (uint8_t rx = 0U; rx < ADC_ENET_RX_CHANNELS &&
                         numRx < ADC_ENET_MAX_RX_CHANNELS; ++rx)
    {
        int32_t status;
        uint32_t address;
        if ((rxMask & (1U << rx)) == 0U)
            continue;

        address = ADCBuf_getChanBufAddr(adcBuf, rx, &status);
        if (status != SystemP_SUCCESS || address == 0U ||
            (address % sizeof(uint32_t)) != 0U)
            return false;
        sRxSource[numRx++] = (const volatile uint32_t *)(uintptr_t)address;
        ethernetRxMask |= (uint8_t)(1U << rx);
    }

    const uint32_t payloadBytes = (uint32_t)samples * numRx * sizeof(int16_t);
    if (payloadBytes > ADC_ENET_MAX_BYTES)
        return false;

    if (!sFrameHwiReady)
    {
        HwiP_Params params;
        HwiP_Params_init(&params);
        params.intNum = CSL_MSS_INTR_DFE_FRAME_START_TO_MSS;
        params.priority = configMAX_API_CALL_INTERRUPT_PRIORITY;
        params.isPulse = 1U;
        params.callback = AdcEnet_frameStart;
        if (HwiP_construct(&sFrameHwi, &params) != SystemP_SUCCESS)
            return false;
        sFrameHwiReady = true;
    }

    sHeader = (AdcEnet_Header){
        .magic = ADC_ENET_MAGIC,
        .samplesPerRx = samples,
        .rxMask = ethernetRxMask,
        .format = ADC_ENET_REAL16_RX_MAJOR,
        .chirpsPerFrame = chirpsPerFrame,
        .payloadBytes = payloadBytes,
    };
    sNumRx = numRx;
    sInFrame = false;
    HwiP_clearInt(CSL_MSS_INTR_DFE_FRAME_START_TO_MSS);
    sArmed = true;
    HwiP_enableInt(CSL_MSS_INTR_DFE_FRAME_START_TO_MSS);
    return true;
}

void AdcEnet_disarm(void)
{
    sArmed = false;
    if (sFrameHwiReady)
        HwiP_disableInt(CSL_MSS_INTR_DFE_FRAME_START_TO_MSS);
}

void AdcEnet_captureChirp(void)
{
    if (!sArmed)
        return;

    if (!sInFrame || sChirpIndex >= sHeader.chirpsPerFrame)
    {
        ++sStats.unexpectedIrqs;
        return;
    }

    const uint16_t chirp = (uint16_t)sChirpIndex++;
    const unsigned int write = atomic_load_explicit(&sWriteIndex, memory_order_relaxed);
    const unsigned int read = atomic_load_explicit(&sReadIndex, memory_order_acquire);
    ++sStats.captured;
    if (write - read >= ADC_ENET_SLOTS)
    {
        ++sStats.ringFull;
        return;
    }

    AdcEnet_Record *record = &sRing[write % ADC_ENET_SLOTS];
    record->header = sHeader;
    record->header.frameNumber = sFrameNumber;
    record->header.chirpIndex = chirp;
    uint32_t *destination = record->samples;
    for (uint8_t rx = 0U; rx < sNumRx; ++rx)
    {
        const volatile uint32_t *source = sRxSource[rx];
        for (uint16_t word = 0U; word < sHeader.samplesPerRx / 2U; ++word)
            *destination++ = source[word];
    }

    ++sStats.queued;
    atomic_store_explicit(&sWriteIndex, write + 1U, memory_order_release);
    SemaphoreP_post(&objDataSemaphoreHandle);
}

const void *AdcEnet_peek(size_t *bytes)
{
    const unsigned int read = atomic_load_explicit(&sReadIndex, memory_order_relaxed);
    if (read == atomic_load_explicit(&sWriteIndex, memory_order_acquire))
        return NULL;

    const AdcEnet_Record *record = &sRing[read % ADC_ENET_SLOTS];
    *bytes = sizeof(record->header) + record->header.payloadBytes;
    return record;
}

void AdcEnet_release(void)
{
    const unsigned int read = atomic_load_explicit(&sReadIndex, memory_order_relaxed);
    atomic_store_explicit(&sReadIndex, read + 1U, memory_order_release);
}

void AdcEnet_discardPending(void)
{
    const unsigned int write = atomic_load_explicit(&sWriteIndex, memory_order_acquire);
    const unsigned int read = atomic_load_explicit(&sReadIndex, memory_order_relaxed);
    sStats.discarded += write - read;
    atomic_store_explicit(&sReadIndex, write, memory_order_release);
}

void AdcEnet_recordWriteStart(uint32_t records)
{
    sStats.writes += records;
}

void AdcEnet_recordWriteResult(bool accepted, uint32_t records)
{
    if (accepted)
        sStats.accepted += records;
    else
        sStats.writeFailed += records;
}

void AdcEnet_getStats(AdcEnet_Stats *out)
{
    uintptr_t key = HwiP_disable();
    *out = sStats;
    HwiP_restore(key);
}
