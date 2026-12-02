#include <assert.h>
#include <string.h>
#include "enet_adc_write.h"

typedef struct {
    size_t limit;
    AdcWriteIoResult result;
    unsigned calls;
    unsigned char output[64];
    size_t bytes;
} FakeSocket;

static AdcWriteIoResult fake_write(void *context, const void *data,
                                   size_t bytes, size_t *written)
{
    FakeSocket *socket = context;
    *written = bytes < socket->limit ? bytes : socket->limit;
    memcpy(socket->output + socket->bytes, data, *written);
    socket->bytes += *written;
    ++socket->calls;
    return socket->result;
}

int main(void)
{
    const unsigned char batch[] = "first-record/second-record";
    AdcWriteProgress pending;
    FakeSocket socket = {3, ADC_WRITE_IO_OK, 0, {0}, 0};
    unsigned i;

    /* A short successful write must resume at its accepted byte offset. */
    AdcWrite_begin(&pending, sizeof(batch), 0);
    for (i = 0; i < 8; ++i)
        assert(AdcWrite_step(&pending, batch, i, 2000, fake_write, &socket)
               == ADC_WRITE_PENDING);
    assert(AdcWrite_step(&pending, batch, 8, 2000, fake_write, &socket)
           == ADC_WRITE_COMPLETE);
    assert(socket.bytes == sizeof(batch));
    assert(memcmp(socket.output, batch, sizeof(batch)) == 0);

    /* Backpressure preserves offset; accepting bytes restarts the deadline. */
    memset(&socket, 0, sizeof(socket));
    socket.result = ADC_WRITE_IO_RETRY;
    AdcWrite_begin(&pending, sizeof(batch), 100);
    assert(AdcWrite_step(&pending, batch, 2099, 2000, fake_write, &socket)
           == ADC_WRITE_PENDING);
    socket.limit = 4;
    assert(AdcWrite_step(&pending, batch, 2099, 2000, fake_write, &socket)
           == ADC_WRITE_PENDING);
    socket.limit = 0;
    assert(AdcWrite_step(&pending, batch, 4098, 2000, fake_write, &socket)
           == ADC_WRITE_PENDING);
    assert(pending.offset == 4);
    assert(AdcWrite_step(&pending, batch, 4099, 2000, fake_write, &socket)
           == ADC_WRITE_FAILED);
    assert(socket.calls == 3); /* Expiry must not enqueue more data. */

    /* Fatal errors terminate even if some bytes were accepted. */
    socket.limit = 2;
    socket.result = ADC_WRITE_IO_FATAL;
    AdcWrite_begin(&pending, sizeof(batch), 0);
    assert(AdcWrite_step(&pending, batch, 1, 2000, fake_write, &socket)
           == ADC_WRITE_FAILED);

    /* A replacement connection starts at the next whole batch's boundary. */
    memset(&socket, 0, sizeof(socket));
    socket.limit = sizeof(batch);
    AdcWrite_begin(&pending, 4, 5000);
    assert(AdcWrite_step(&pending, "new", 5001, 2000, fake_write, &socket)
           == ADC_WRITE_COMPLETE);
    assert(socket.bytes == 4 && memcmp(socket.output, "new", 4) == 0);

    /* A zero-byte OK is still no progress; a long but progressing send lives. */
    memset(&socket, 0, sizeof(socket));
    AdcWrite_begin(&pending, 4, 0);
    assert(AdcWrite_step(&pending, "new", 1999, 2000, fake_write, &socket)
           == ADC_WRITE_PENDING);
    assert(AdcWrite_step(&pending, "new", 2000, 2000, fake_write, &socket)
           == ADC_WRITE_FAILED);
    socket.limit = 1;
    AdcWrite_begin(&pending, 4, 0);
    for (i = 1; i < 4; ++i)
        assert(AdcWrite_step(&pending, "new", i * 1999, 2000, fake_write, &socket)
               == ADC_WRITE_PENDING);
    assert(AdcWrite_step(&pending, "new", 7996, 2000, fake_write, &socket)
           == ADC_WRITE_COMPLETE);
    assert(socket.bytes == 4 && memcmp(socket.output, "new", 4) == 0);
    return 0;
}
