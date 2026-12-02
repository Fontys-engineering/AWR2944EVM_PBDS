#ifndef ENET_ADC_WRITE_H
#define ENET_ADC_WRITE_H

#include <stddef.h>
#include <stdint.h>

/* Portable progress tracking; one call performs at most one nonblocking write.
 * The owner retains the batch and yields between pending results. */
typedef enum {
    ADC_WRITE_IO_OK, ADC_WRITE_IO_RETRY, ADC_WRITE_IO_FATAL
} AdcWriteIoResult;

typedef enum {
    ADC_WRITE_PENDING, ADC_WRITE_COMPLETE, ADC_WRITE_FAILED
} AdcWriteResult;

typedef struct {
    size_t bytes;
    size_t offset;
    uint64_t lastProgressUs;
} AdcWriteProgress;

typedef AdcWriteIoResult (*AdcWriteFn)(void *, const void *, size_t, size_t *);

static inline void AdcWrite_begin(AdcWriteProgress *state, size_t bytes,
                                   uint64_t nowUs)
{
    state->bytes = bytes;
    state->offset = 0U;
    state->lastProgressUs = nowUs;
}

static inline AdcWriteResult AdcWrite_step(AdcWriteProgress *state,
    const void *batch, uint64_t nowUs, uint64_t timeoutUs,
    AdcWriteFn writeFn, void *context)
{
    size_t written = 0U;
    AdcWriteIoResult result;
    if (nowUs - state->lastProgressUs >= timeoutUs)
        return ADC_WRITE_FAILED;
    result = writeFn(context, (const uint8_t *)batch + state->offset,
                     state->bytes - state->offset, &written);
    if (written > state->bytes - state->offset)
        return ADC_WRITE_FAILED;
    state->offset += written;
    if (written != 0U)
        state->lastProgressUs = nowUs;
    if (result == ADC_WRITE_IO_FATAL)
        return ADC_WRITE_FAILED;
    return state->offset == state->bytes ? ADC_WRITE_COMPLETE : ADC_WRITE_PENDING;
}

#endif
