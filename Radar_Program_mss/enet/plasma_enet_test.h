#ifndef PLASMA_ENET_TEST_H
#define PLASMA_ENET_TEST_H
#include "lwip/api.h"
#include <stdint.h>
void PlasmaEnet_prepareTestRecord(uint32_t frame, uint8_t subframe, uint8_t count);
size_t PlasmaEnet_testRecordBytes(void);
err_t PlasmaEnet_sendTestRecord(struct netconn *conn, size_t *written);
#endif
