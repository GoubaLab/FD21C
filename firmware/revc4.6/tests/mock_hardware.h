#ifndef FD21C_MOCK_HARDWARE_H
#define FD21C_MOCK_HARDWARE_H
#include <stdbool.h>
#include <stdint.h>
typedef struct {
    bool attached, rx_armed[8], halted[16], clock, configured, sleeping, vbus;
    uint8_t address, leds, tx_data[8][64];
    uint16_t tx_length[8];
    uint32_t tx_count[8], now, resets;
} mock_hw_t;
extern mock_hw_t mock_hw;
void mock_reset(void);
void mock_setup(const uint8_t data[8]);
void mock_in_complete(uint8_t ep);
void mock_out(uint8_t ep, const uint8_t *data, uint16_t length);
#endif
