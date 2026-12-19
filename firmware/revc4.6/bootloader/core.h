#ifndef FD_CONTROL_BOOT_CORE_H
#define FD_CONTROL_BOOT_CORE_H
#include "protocol.h"
#define BOOT_APP_ADDRESS 0x08004000u
#define BOOT_APP_CAPACITY 0x0001b000u
#define BOOT_META_ADDRESS 0x0801f000u
#define BOOT_PAGE_SIZE 4096u
#define BOOT_BOARD_ID 0xc4063050u
#define BOOT_META_MAGIC 0x50414446u
#define BOOT_META_COMMIT 0x54494d43u
#define BOOT_HELLO 0x70u
#define BOOT_BEGIN 0x71u
#define BOOT_WRITE 0x72u
#define BOOT_COMMIT 0x73u
#define BOOT_RUN 0x74u
typedef struct {
    uint32_t nonce, length, expected_crc, received;
    bool session, writing, started, run_requested;
} boot_context_t;
void boot_core_init(boot_context_t *ctx);
void boot_dispatch(boot_context_t *ctx, const fd_frame_t *request, fd_frame_t *response);
bool boot_app_valid(void);
uint32_t boot_crc32(const uint8_t *data, size_t length);
#endif
