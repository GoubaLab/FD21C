#ifndef FD21C_PROTOCOL_H
#define FD21C_PROTOCOL_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#define FD_PROTOCOL_VERSION 1u
#define FD_MAX_PAYLOAD 256u
#define FD_MAX_FRAME (FD_MAX_PAYLOAD + 12u)
enum fd_status { FD_OK, FD_INVALID, FD_BUSY, FD_UNSUPPORTED, FD_STATE, FD_OVERFLOW, FD_CLOCK };
enum fd_command {
    FD_INFO=0x01, FD_PING=0x02, FD_STATE_CMD=0x03,
    FD_CONNECT=0x10, FD_DISCONNECT=0x11, FD_SET_ADDRESS=0x12,
    FD_CONFIGURE=0x13, FD_EP_WRITE=0x14, FD_STALL=0x15,
    FD_CLEAR_HALT=0x16, FD_RESET_STATE=0x17, FD_UID=0x18, FD_GET_EVENT=0x20, FD_LEDS=0x30,
    FD_LINK_OPEN=0x31, FD_LINK_CONFIRM=0x32, FD_LINK_RELEASE=0x33
};
typedef struct {
    uint8_t kind, command, status;
    uint16_t sequence, length;
    uint8_t payload[FD_MAX_PAYLOAD];
} fd_frame_t;
typedef struct {
    uint8_t bytes[FD_MAX_FRAME];
    uint16_t used;
    uint32_t last_byte_ms, errors;
} fd_parser_t;
uint16_t fd_crc16(const uint8_t *data, size_t size);
void fd_parser_init(fd_parser_t *parser);
/* Returns one verified frame; partial input never causes command execution. */
bool fd_parser_feed(fd_parser_t *parser, uint8_t byte, uint32_t now, fd_frame_t *frame);
size_t fd_encode(const fd_frame_t *frame, uint8_t output[FD_MAX_FRAME]);
static inline uint16_t fd_get16(const uint8_t *p) { return (uint16_t)(p[0] | ((uint16_t)p[1]<<8)); }
static inline void fd_put16(uint8_t *p, uint16_t v) { p[0]=(uint8_t)v; p[1]=(uint8_t)(v>>8); }
static inline void fd_put32(uint8_t *p, uint32_t v) { fd_put16(p,(uint16_t)v); fd_put16(p+2,(uint16_t)(v>>16)); }
#endif
