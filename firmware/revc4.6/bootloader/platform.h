#ifndef FD_CONTROL_BOOT_PLATFORM_H
#define FD_CONTROL_BOOT_PLATFORM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Only physical 0x0800xxxx addresses are accepted. The application and its
 * metadata are separate writable regions; no operation can touch the loader. */
bool boot_platform_init(void);
bool boot_read_byte(uint8_t *byte);
/* Synchronous stop-and-wait reply, including the final hardware TC bit. */
bool boot_write(const uint8_t *data, size_t length);
/* 4KiB-aligned standard erase, aligned 2-byte standard programming. */
bool boot_erase(uint32_t address, size_t length);
bool boot_program(uint32_t address, const uint8_t *data, size_t length);
bool boot_read(uint32_t address, uint8_t *out, size_t length);
uint32_t boot_millis(void);
void boot_jump_app(void) __attribute__((noreturn));
void boot_reset(void) __attribute__((noreturn));

#endif
