#ifndef FD21C_LEGACY_TRANSPORT_H
#define FD21C_LEGACY_TRANSPORT_H

#include "protocol.h"

/* The original MSP430 GoodFET command buffer is 0x204 bytes. Keep its wire
 * bound, independently from the smaller modern CRC-framed FD21C protocol. */
#define LEGACY_MAX_PAYLOAD 516u
#define LEGACY_MAX_OUTPUT 768u
#define LEGACY_DEFAULT_BAUD 115200u
#define LEGACY_OK 0x7fu
#define LEGACY_NOK 0x7eu

typedef struct {
    uint8_t app, verb;
    uint16_t length;
    bool invalid, reset;
    uint8_t data[LEGACY_MAX_PAYLOAD];
} legacy_frame_t;

typedef struct {
    uint8_t bytes[LEGACY_MAX_PAYLOAD+4u];
    uint16_t used, discard_remaining;
    uint8_t reset_count;
    uint32_t last_byte_ms, errors;
    bool desynchronized;
} legacy_parser_t;

typedef struct {
    bool connected, silent, seen_request;
    uint32_t requested_baud;
} legacy_transport_t;

void legacy_parser_init(legacy_parser_t *parser);
/* One complete frame, overflow rejection, or five-byte 0x80 software-reset
 * event. A partial-frame idle gap >1s enters quarantine, not speculative
 * header scanning; five 0x80 bytes or explicit init start a fresh session. */
bool legacy_parser_feed(legacy_parser_t *parser, uint8_t byte, uint32_t now,
                        legacy_frame_t *request);
void legacy_transport_init(legacy_transport_t *transport);
size_t legacy_banner(uint8_t output[LEGACY_MAX_OUTPUT]);
/* FD_BUSY retains the unchanged input request for a later retry; no wire
 * reply is available yet. Other outcomes return FD_OK with a normal reply
 * or explicit GoodFET NOK. Some valid commands intentionally have no reply.
 * A reset event is handled here exactly once, resets MAXUSB/session state,
 * requests default baud, and relies on main's waiting-banner path. */
enum fd_status legacy_dispatch(legacy_transport_t *transport,
                               const legacy_frame_t *request,
                               uint8_t output[LEGACY_MAX_OUTPUT],
                               size_t *output_length);
/* Consume only when UART software TX queue and hardware shifter are idle. */
uint32_t legacy_take_baud(legacy_transport_t *transport);

#endif
