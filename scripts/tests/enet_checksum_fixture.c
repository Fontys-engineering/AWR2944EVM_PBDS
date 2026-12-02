/* Host stand-ins for lwIP wire structs and ENET metadata accessors. The tested
 * function is included verbatim from the SDK by the Python test runner. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <arpa/inet.h>

#define Lwip2Enet_assert assert
#define EnetUtils_printf printf
#define lwip_ntohs ntohs
#define IP_PROTO_TCP 6
#define IP_PROTO_UDP 17
#define IP_PROTO_UDPLITE 136
#define IPH_HL(p) ((p)->versionLength & 15U)
#define IPH_LEN(p) ((p)->length)
#define IPH_PROTO(p) ((p)->protocol)
#define ENETDMA_TXCSUMINFO_SET_CHKSUM_BYTECNT(info,val) ((info) |= (val) & 0x3fffU)
#define ENETDMA_TXCSUMINFO_SET_CHKSUM_STARTBYTE(info,val) ((info) |= (uint32_t)(val) << 16)
#define ENETDMA_TXCSUMINFO_SET_CHKSUM_RESBYTE(info,val) ((info) |= (uint32_t)(val) << 24)

struct eth_hdr { uint8_t addresses[12]; uint16_t type; } __attribute__((packed));
struct ip_hdr {
    uint8_t versionLength, tos;
    uint16_t length, id, fragment;
    uint8_t ttl, protocol;
    uint16_t checksum;
    uint8_t src[4], dst[4];
} __attribute__((packed));
struct tcp_hdr { uint8_t prefix[16]; uint16_t chksum, urgent; } __attribute__((packed));
struct udp_hdr { uint16_t src, dst, len, chksum; } __attribute__((packed));
struct pbuf { void *payload; uint16_t len; };
typedef struct { uint8_t bytes[4]; } ip_addr_t;

static uint32_t sum_bytes(uint32_t sum, const uint8_t *bytes, size_t count)
{
    size_t i;
    for (i = 0; i + 1 < count; i += 2)
        sum += ((uint32_t)bytes[i] << 8) | bytes[i + 1];
    if (i < count) sum += (uint32_t)bytes[i] << 8;
    return sum;
}
static uint16_t complement(uint32_t sum)
{
    while (sum >> 16) sum = (sum & 0xffffU) + (sum >> 16);
    return (uint16_t)~sum;
}
static uint32_t pseudo_sum(uint8_t protocol, uint16_t len,
                            const ip_addr_t *src, const ip_addr_t *dst)
{
    return sum_bytes(sum_bytes(protocol + len, src->bytes, 4), dst->bytes, 4);
}
static uint16_t ip_chksum_pseudo(struct pbuf *p, uint8_t protocol, uint16_t len,
                                  const ip_addr_t *src, const ip_addr_t *dst)
{
    uint32_t sum = pseudo_sum(protocol, len, src, dst);
    if (p) sum = sum_bytes(sum, p->payload, p->len);
    return htons(complement(sum));
}
static uint8_t *LWIPIF_LWIP_getIpPktStart(uint8_t *eth) { return eth + 14; }
static void LWIPIF_LWIP_getSrcIp(uint8_t *ip, ip_addr_t *src)
{ memcpy(src->bytes, ((struct ip_hdr *)ip)->src, 4); }
static void LWIPIF_LWIP_getDstIp(uint8_t *ip, ip_addr_t *dst)
{ memcpy(dst->bytes, ((struct ip_hdr *)ip)->dst, 4); }
static uint32_t LWIPIF_LWIP_getUdpLiteChksum(struct pbuf *p, uint32_t hdr,
    uint32_t len, struct udp_hdr *udp, const ip_addr_t *src, const ip_addr_t *dst)
{
    (void)p; (void)hdr; (void)len; (void)udp; (void)src; (void)dst;
    abort(); /* UDP-Lite is outside these TCP/UDP regression cases. */
}

#include "production_checksum_function.inc"

int main(int argc, char **argv)
{
    uint8_t packet[14 + 20 + 20 + 748] = {0};
    uint8_t before[sizeof(packet)];
    struct ip_hdr *ip = (struct ip_hdr *)(packet + 14);
    uint8_t *transport = packet + 34;
    uint8_t protocol = argc > 1 && strcmp(argv[1], "udp") == 0 ? IP_PROTO_UDP : IP_PROTO_TCP;
    int zero = argc < 3 || strcmp(argv[2], "nonzero") != 0;
    uint16_t transportLen = (protocol == IP_PROTO_TCP ? 20 : 8) + 748;
    uint16_t *checksum = protocol == IP_PROTO_TCP ?
        &((struct tcp_hdr *)transport)->chksum : &((struct udp_hdr *)transport)->chksum;
    struct pbuf p = {packet, 34 + transportLen};
    ip_addr_t src = {{192, 168, 1, 200}}, dst = {{192, 168, 1, 10}};
    uint16_t balance;
    uint32_t metadata;
    int software = protocol == IP_PROTO_TCP ? CHECKSUM_GEN_TCP : CHECKSUM_GEN_UDP;

    ((struct eth_hdr *)packet)->type = htons(0x0800);
    ip->versionLength = 0x45;
    ip->length = htons(20 + transportLen);
    ip->ttl = 64;
    ip->protocol = protocol;
    memcpy(ip->src, src.bytes, 4);
    memcpy(ip->dst, dst.bytes, 4);
    ip->checksum = htons(complement(sum_bytes(0, (uint8_t *)ip, 20)));
    assert(complement(sum_bytes(0, (uint8_t *)ip, 20)) == 0);
    transport[0] = 0xc3; transport[1] = 0x50;
    transport[3] = 7;
    if (protocol == IP_PROTO_TCP) { transport[12] = 0x50; transport[13] = 0x18; }
    else ((struct udp_hdr *)transport)->len = htons(transportLen);
    memset(transport + (protocol == IP_PROTO_TCP ? 20 : 8), 0x5a, 748);
    transport[transportLen - 2] = transport[transportLen - 1] = 0;
    if (zero) {
        balance = complement(sum_bytes(pseudo_sum(protocol, transportLen, &src, &dst),
                                       transport, transportLen));
        transport[transportLen - 2] = balance >> 8;
        transport[transportLen - 1] = balance & 0xff;
        assert(*checksum == 0);
    } else {
        *checksum = htons(complement(sum_bytes(pseudo_sum(protocol, transportLen, &src, &dst),
                                              transport, transportLen)));
        assert(*checksum != 0);
    }
    assert(complement(sum_bytes(pseudo_sum(protocol, transportLen, &src, &dst),
                                transport, transportLen)) == 0);
    memcpy(before, packet, sizeof(packet));
    metadata = LWIPIF_LWIP_getChkSumInfo(&p);
    if (software || !zero) {
        if (metadata != 0 || memcmp(before, packet, sizeof(packet)) != 0) {
            fprintf(stderr, "%s software=%d zero=%d metadata=0x%08x checksum changed=%d\n",
                protocol == IP_PROTO_TCP ? "TCP" : "UDP", software, zero, metadata,
                memcmp(before, packet, sizeof(packet)) != 0);
            return 1;
        }
    } else {
        assert(metadata == (protocol == IP_PROTO_TCP ? 0x33230300U : 0x292302f4U));
        assert(*checksum != 0);
        assert(memcmp(before, packet, sizeof(packet)) != 0);
    }
    return 0;
}
