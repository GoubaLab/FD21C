#ifndef FD21C_USB_CORE_H
#define FD21C_USB_CORE_H
#include "protocol.h"
#define USB_EVENT_CAPACITY 24u
#define USB_MAX_EP 7u
#define USB_MAX_PACKET 64u
enum usb_event_type { USB_EV_NONE, USB_EV_RESET, USB_EV_SETUP, USB_EV_OUT,
    USB_EV_IN_COMPLETE, USB_EV_SUSPEND, USB_EV_RESUME, USB_EV_VBUS, USB_EV_ERROR, USB_EV_IN_NAK };
typedef struct { uint8_t type, ep; uint16_t control_id, length; uint8_t data[64]; } usb_event_t;
typedef struct {
    uint32_t flags, overflows;
    uint16_t tx_busy, out_ready;
    uint8_t configuration, address, event_count;
} usb_snapshot_t;
void usb_core_init(void);
void usb_core_poll(bool vbus, bool control_awake, bool clock_ok);
enum fd_status usb_core_connect(uint8_t ep0_mps, uint8_t speed);
void usb_core_disconnect(void);
void usb_core_reset_state(void);
enum fd_status usb_core_set_address(uint8_t address, bool defer);
enum fd_status usb_core_configure(const uint8_t *payload, size_t length);
enum fd_status usb_core_write(uint8_t ep, uint8_t flags, uint16_t id, const uint8_t *data, uint16_t length);
enum fd_status usb_core_stall(uint8_t address, uint16_t id);
enum fd_status usb_core_clear_halt(uint8_t address);
bool usb_core_get_event(usb_event_t *event);
/* Legacy register FIFOs retain OUT ownership until software clears OUTDAV.
 * The ordinary native event API keeps its existing consume-and-rearm behavior. */
bool usb_core_get_event_held(usb_event_t *event);
enum fd_status usb_core_release_out(uint8_t ep, uint16_t control_id);
enum fd_status usb_core_rearm_in_nak(uint8_t ep);
void usb_core_snapshot(usb_snapshot_t *snapshot);
#endif
