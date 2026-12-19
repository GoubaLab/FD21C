#ifndef FD21C_BOARD_H
#define FD21C_BOARD_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define BOARD_CPU_HZ 144000000u
#define BOARD_USB_HZ 48000000u
#ifndef BOARD_UART_BAUD
#define BOARD_UART_BAUD 921600u
#endif
#define BOARD_LED_PWR 0x01u
#define BOARD_LED_ACT 0x02u

void board_init(void);
uint32_t board_millis(void);
bool board_clock_ok(void);
bool board_target_present(void);
bool board_control_configured(void);
bool board_control_sleeping(void);
uint8_t board_led_mask(void);
void board_set_leds(uint8_t mask);
bool board_uart_read(uint8_t *byte);
/* Main-loop single producer only (not ISR/reentrant). Enqueues the entire
 * buffer or returns false without changing the TX queue. */
bool board_uart_write(const uint8_t *data, size_t length);
size_t board_uart_tx_free(void);
/* True only after both the software queue and hardware shifter are empty. */
bool board_uart_tx_idle(void);
/* Main only; change baud only with empty RX/TX and hardware shifter idle.
 * A STOP wake preserves the last successfully selected baud. */
bool board_uart_set_baud(uint32_t baud);
uint32_t board_uart_errors(void);
/* Caller must detach USB first; no effect unless CONTROL SLP# is low.
 * LEDs stay off after wake; millis excludes time spent in STOP. UART bytes
 * already in hardware may be lost (counted); queued software bytes remain. */
void board_enter_stop(void);
uint32_t board_irq_save(void);
void board_irq_restore(uint32_t previous_state);

/* SystemInit/STOP use the same bounded 8MHz HSE -> 144MHz setup. */
void board_clock_restore(void);

#endif
