/* Independent review regressions: state-machine boundaries that a happy-path
 * descriptor enumeration does not exercise. Link with mock_hardware.c. */
#include "usb_core.h"
#include "usb_hw.h"
#include "mock_hardware.h"
#include <stdio.h>
#include <string.h>

static unsigned review_checks;
#define REVIEW(x) do { ++review_checks; if (!(x)) { \
    fprintf(stderr, "REVIEW FAIL %s:%d: %s\n", __FILE__, __LINE__, #x); \
    return 1; } } while (0)

static void review_start(void)
{
    mock_reset();
    usb_core_init();
    usb_core_poll(true, true, true);
    (void)usb_core_connect(64, 1);
}

static int review_no_data_and_address(void)
{
    usb_event_t event;
    uint8_t no_data_read[8] = {0x80, 6, 0, 1, 0, 0, 0, 0};
    uint8_t address_a[8] = {0, 5, 31, 0, 0, 0, 0, 0};
    uint8_t no_data_vendor[8] = {0x40, 0x72, 0, 0, 0, 0, 0, 0};
    review_start();
    /* USB 2.0 9.3.1: wLength=0 ignores bmRequestType's direction bit.
     * Its sole IN packet is STATUS; no OUT status is to be armed afterward. */
    mock_setup(no_data_read);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    REVIEW(!mock_hw.rx_armed[0]);
    REVIEW(usb_core_write(0, 1, event.control_id, NULL, 0) == FD_OK);
    mock_in_complete(0);
    REVIEW(!mock_hw.rx_armed[0]);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_IN_COMPLETE);

    mock_setup(address_a);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    uint16_t old_id = event.control_id;
    REVIEW(usb_core_set_address(31, true) == FD_OK);
    REVIEW(usb_core_set_address(32, true) == FD_STATE);
    REVIEW(usb_core_set_address(31, false) == FD_STATE);
    REVIEW(usb_core_write(0, 1, old_id, NULL, 0) == FD_OK);
    REVIEW(mock_hw.address == 0);
    /* A new SETUP cancels an already-queued status packet and pending address. */
    mock_setup(no_data_vendor);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    REVIEW(event.control_id != old_id);
    REVIEW(usb_core_set_address(31, true) == FD_STATE);
    REVIEW(usb_core_write(0, 1, old_id, NULL, 0) == FD_STATE);
    REVIEW(usb_core_write(0, 1, event.control_id, NULL, 0) == FD_OK);
    mock_in_complete(0);
    REVIEW(mock_hw.address == 0);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_IN_COMPLETE);

    mock_setup(address_a);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    REVIEW(usb_core_write(0, 1, event.control_id, NULL, 0) == FD_OK);
    mock_in_complete(0);
    REVIEW(mock_hw.address == 31);
    REVIEW(usb_core_set_address(31, false) == FD_OK);
    REVIEW(usb_core_set_address(32, false) == FD_STATE);
    return 0;
}

static int review_configuration_and_clear_halt(void)
{
    const uint8_t cfg1[] = {1, 2, 0x81, 2, 64, 0, 1, 2, 64, 0};
    const uint8_t cfg2[] = {2, 2, 0x82, 3, 8, 0, 2, 3, 8, 0};
    const uint8_t off[] = {0, 0};
    const uint8_t data[] = {1, 2, 3};
    uint8_t setup_out[8] = {0x40, 0x73, 0, 0, 0, 0, 3, 0};
    usb_event_t event;
    usb_snapshot_t snap;
    review_start();
    REVIEW(usb_core_configure(cfg1, sizeof(cfg1)) == FD_OK);
    REVIEW(mock_hw.rx_armed[1]); /* The HAL config call leaves OUT NAK initially. */
    const uint8_t invalid_bulk_mps[] = {3, 1, 0x83, 2, 7, 0};
    REVIEW(usb_core_configure(invalid_bulk_mps, sizeof(invalid_bulk_mps)) == FD_INVALID);
    usb_core_snapshot(&snap);
    REVIEW(snap.configuration == 1);
    REVIEW(usb_core_write(1, 0, 0, data, sizeof(data)) == FD_OK);
    REVIEW(usb_core_clear_halt(0x81) == FD_OK);
    usb_core_snapshot(&snap);
    REVIEW((snap.tx_busy & (1u << 1)) != 0u);
    /* CLEAR_HALT on a non-halted IN pipe must not silently lose its packet. */
    mock_in_complete(1);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_IN_COMPLETE && event.ep == 1);

    mock_out(1, data, sizeof(data));
    REVIEW(!mock_hw.rx_armed[1]);
    REVIEW(usb_core_clear_halt(1) == FD_OK);
    REVIEW(!mock_hw.rx_armed[1]); /* Do not overwrite an undelivered OUT packet. */
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_OUT && event.length == sizeof(data));
    REVIEW(mock_hw.rx_armed[1]);

    mock_setup(setup_out);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    uint16_t current_id = event.control_id;
    mock_out(0, data, sizeof(data));
    mock_out(1, data, sizeof(data));
    REVIEW(usb_core_write(1, 0, 0, data, sizeof(data)) == FD_OK);
    mock_in_complete(1);
    /* Switching nonzero endpoints must preserve EP0 but discard old EP1 work. */
    REVIEW(usb_core_configure(cfg2, sizeof(cfg2)) == FD_OK);
    REVIEW(!mock_hw.rx_armed[1] && mock_hw.rx_armed[2]);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_OUT && event.ep == 0);
    REVIEW(event.control_id == current_id && !memcmp(event.data, data, sizeof(data)));
    REVIEW(!usb_core_get_event(&event));
    REVIEW(usb_core_write(0, 1, current_id, NULL, 0) == FD_OK);
    mock_in_complete(0);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_IN_COMPLETE && event.ep == 0);
    REVIEW(usb_core_write(1, 0, 0, data, sizeof(data)) == FD_STATE);
    REVIEW(usb_core_configure(off, sizeof(off)) == FD_OK);
    REVIEW(!mock_hw.rx_armed[2]);
    REVIEW(usb_core_write(2, 0, 0, data, sizeof(data)) == FD_STATE);
    const uint8_t valid_interrupt_mps[] = {3, 1, 0x83, 3, 7, 0};
    REVIEW(usb_core_configure(valid_interrupt_mps, sizeof(valid_interrupt_mps)) == FD_OK);
    return 0;
}

static int review_setup_cancellation_and_reset(void)
{
    const uint8_t data[] = {0x12, 0x34};
    uint8_t setup_out[8] = {0x40, 0x74, 0, 0, 0, 0, 2, 0};
    uint8_t setup_read[8] = {0xc0, 0x75, 0, 0, 0, 0, 2, 0};
    usb_event_t event;
    usb_snapshot_t snap;
    review_start();
    /* Move the FIFO head away from zero to exercise wrapped pruning. */
    for (unsigned i = 0; i < 19; ++i) {
        usb_core_suspend(true);
        REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SUSPEND);
        usb_core_suspend(false);
        REVIEW(usb_core_get_event(&event) && event.type == USB_EV_RESUME);
    }
    mock_setup(setup_out);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    uint16_t cancelled_id = event.control_id;
    mock_out(0, data, sizeof(data));
    mock_setup(setup_read);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    REVIEW(event.control_id != cancelled_id);
    REVIEW(!usb_core_get_event(&event)); /* old OUT is gone, not rearmed */
    REVIEW(!mock_hw.rx_armed[0]);
    REVIEW(usb_core_stall(0, cancelled_id) == FD_STATE);
    usb_core_bus_reset();
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_RESET);
    usb_core_snapshot(&snap);
    REVIEW(snap.address == 0 && snap.configuration == 0 && snap.tx_busy == 0 && snap.out_ready == 0);
    REVIEW(!usb_core_get_event(&event));
    return 0;
}


static int review_configuration_ticket(void)
{
    uint8_t config_setup[8] = {0, 9, 1, 0, 0, 0, 0, 0};
    const uint8_t ordinary_setup[8] = {0xc0, 0x76, 0, 0, 0, 0, 2, 0};
    uint8_t guarded[] = {1, 1, 0, 0, 0x81, 2, 64, 0};
    usb_event_t event;
    usb_snapshot_t snap;
    review_start();
    mock_setup(config_setup);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    uint16_t ticket = event.control_id;
    fd_put16(guarded + 2, ticket);
    REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_STATE);
    REVIEW(usb_core_write(0, 1, ticket, NULL, 0) == FD_OK);
    REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_STATE);
    mock_in_complete(0);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_IN_COMPLETE);
    /* USB host can start its next control request before UART CONFIGURE arrives. */
    mock_setup(ordinary_setup);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    REVIEW(event.control_id != ticket);
    REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_OK);
    usb_core_snapshot(&snap);
    REVIEW(snap.configuration == 1);
    guarded[0] = 2;
    REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_STATE);
    guarded[0] = 1;
    fd_put16(guarded + 2, (uint16_t)(ticket + 1));
    REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_STATE);
    fd_put16(guarded + 2, ticket);
    /* Reset must revoke the completed ticket even before its event is polled. */
    usb_core_bus_reset();
    REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_STATE);
    usb_core_snapshot(&snap);
    REVIEW(snap.configuration == 0 && snap.tx_busy == 0);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_RESET);

    /* Only the exact standard-device, zero-index/length, 8-bit value form
     * mints a ticket. Backend acceptance of a vendor request is insufficient. */
    for (unsigned variant = 0; variant < 5; ++variant) {
        uint8_t invalid[8] = {0, 9, 1, 0, 0, 0, 0, 0};
        if (variant == 0) invalid[0] = 0x40;
        if (variant == 1) invalid[1] = 8;
        if (variant == 2) invalid[3] = 1;
        if (variant == 3) invalid[4] = 1;
        if (variant == 4) invalid[6] = 1;
        mock_setup(invalid);
        REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
        uint16_t invalid_id = event.control_id;
        if (invalid[6]) {
            const uint8_t byte = 1;
            mock_out(0, &byte, 1);
            REVIEW(usb_core_get_event(&event) && event.type == USB_EV_OUT);
        }
        REVIEW(usb_core_write(0, 1, invalid_id, NULL, 0) == FD_OK);
        mock_in_complete(0);
        REVIEW(usb_core_get_event(&event) && event.type == USB_EV_IN_COMPLETE);
        fd_put16(guarded + 2, invalid_id);
        REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_STATE);
    }

    mock_setup(config_setup);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    ticket = event.control_id;
    REVIEW(usb_core_write(0, 1, ticket, NULL, 0) == FD_OK);
    mock_in_complete(0);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_IN_COMPLETE);
    fd_put16(guarded + 2, ticket);
    REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_OK);
    /* A later completed SET_CONFIGURATION replaces, rather than adds, tickets. */
    config_setup[2] = 2;
    mock_setup(config_setup);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_SETUP);
    uint16_t replacement = event.control_id;
    REVIEW(usb_core_write(0, 1, replacement, NULL, 0) == FD_OK);
    mock_in_complete(0);
    REVIEW(usb_core_get_event(&event) && event.type == USB_EV_IN_COMPLETE);
    REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_STATE);
    guarded[0] = 2;
    fd_put16(guarded + 2, replacement);
    REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_OK);
    usb_core_reset_state();
    REVIEW(usb_core_configure(guarded, sizeof(guarded)) == FD_STATE);
    return 0;
}

int test_core_review(void)
{
    review_checks = 0;
    if (review_no_data_and_address() || review_configuration_and_clear_halt() ||
        review_setup_cancellation_and_reset() || review_configuration_ticket()) return 1;
    printf("independent USB core review: %u checks passed\n", review_checks);
    return 0;
}
