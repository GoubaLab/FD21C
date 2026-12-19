#ifndef FD21C_USB_HW_H
#define FD21C_USB_HW_H
#include <stdbool.h>
#include <stdint.h>

/* Main calls hold board_irq_save(); callbacks run in the USB interrupt.
 * Every buffer is copied: caller memory need not survive the call. */
void usb_hw_init(void);
void usb_hw_attach(bool enabled);
void usb_hw_reset(uint8_t ep0_mps);
/* Clear only endpoints 1..7; preserve EP0, address and current control transfer. */
void usb_hw_clear_endpoints(void);
void usb_hw_config_endpoint(uint8_t address, uint8_t type, uint16_t mps);
void usb_hw_send(uint8_t ep, const uint8_t *data, uint16_t length);
void usb_hw_rx_arm(uint8_t ep, bool enabled);
/* Clear only the notification latch; the next real IN NAK can notify again. */
void usb_hw_rearm_in_nak(uint8_t ep);
/* Clear halt resets DATA0. EP0 SETUP instead resets both directions to DATA1. */
void usb_hw_stall(uint8_t address, bool enabled);
void usb_hw_set_address(uint8_t address);
/* Called on every SETUP before delivering it to the core; cancel TX, set both
 * DATA1 and both NAK. SETUP itself must remain receivable while EP0 NAKs. */
void usb_hw_ep0_setup(void);

/* Hardware ISR -> portable core. Ignore duplicate OUT (TOG_OK must be set).
 * OUT: NAK first, copy DMA into callback, toggle RX after accepted packet.
 * IN: NAK first and toggle TX after ACK, then callback.
 * BUS RESET takes priority over a concurrent transfer interrupt. */
void usb_core_bus_reset(void);
void usb_core_setup_received(const uint8_t setup[8]);
void usb_core_out_received(uint8_t ep, const uint8_t *data, uint16_t length);
void usb_core_in_complete(uint8_t ep);
void usb_core_in_nak(uint8_t ep);
void usb_core_suspend(bool suspended);
#endif
