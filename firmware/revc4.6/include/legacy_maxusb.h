#ifndef FD21C_LEGACY_MAXUSB_H
#define FD21C_LEGACY_MAXUSB_H
#include "protocol.h"

/* MAX3421E peripheral-mode SPI register adapter. No physical MAX chip exists.
 * All calls run in main context. Poll continuously, including while SPI is busy.
 * A BUSY transaction made no SPI-visible mutation and may be retried verbatim.
 * RX and TX may alias. No host mode, physical GPIO, or remote-wakeup emulation. */
void legacy_maxusb_init(void);
void legacy_maxusb_reset(void);
void legacy_maxusb_poll(void);
enum fd_status legacy_maxusb_spi(const uint8_t *tx, uint8_t *rx, size_t length);
#endif
