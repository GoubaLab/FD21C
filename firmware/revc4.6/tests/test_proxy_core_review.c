/* Proxy-facing boundary checks against the production USB core.
 * No proxy/libusb mocks here: verify packet and endpoint invariants that the
 * Python adapter relies on, especially zero-length reports and halt isolation. */
#include "usb_core.h"
#include "usb_hw.h"
#include "mock_hardware.h"
#include <stdio.h>
#include <string.h>

static unsigned proxy_core_checks;
#define PROXY_CHECK(x) do { ++proxy_core_checks; if (!(x)) { \
    fprintf(stderr, "PROXY CORE FAIL %s:%d: %s\n", __FILE__, __LINE__, #x); \
    return 1; } } while (0)

static void proxy_core_start(void)
{
    mock_reset();
    usb_core_init();
    usb_core_poll(true, true, true);
    (void)usb_core_connect(64, 1);
}

static int proxy_endpoint_capacity(void)
{
    /* 7 IN and 7 OUT addresses are supported, not arbitrary endpoint numbers. */
    uint8_t configuration[2 + 14 * 4] = {1, 14};
    for (unsigned ep = 1; ep <= 7; ++ep) {
        unsigned base = 2 + (ep - 1) * 8;
        configuration[base] = (uint8_t)ep;
        configuration[base + 1] = 3;
        configuration[base + 2] = 8;
        configuration[base + 4] = (uint8_t)(ep | 0x80);
        configuration[base + 5] = 3;
        configuration[base + 6] = 8;
    }
    proxy_core_start();
    PROXY_CHECK(usb_core_configure(configuration, sizeof(configuration)) == FD_OK);
    for (unsigned ep = 1; ep <= 7; ++ep) {
        PROXY_CHECK(mock_hw.rx_armed[ep]);
        const uint8_t report[] = {0, 0, 0, 0, 0, 0, 0, 0};
        PROXY_CHECK(usb_core_write((uint8_t)ep, 0, 0, report, sizeof(report)) == FD_OK);
    }
    usb_snapshot_t snapshot;
    usb_core_snapshot(&snapshot);
    PROXY_CHECK(snapshot.tx_busy == 0xfe);
    const uint8_t ep8[] = {2, 1, 0x88, 3, 8, 0};
    const uint8_t iso[] = {2, 1, 0x81, 1, 8, 0};
    const uint8_t huge[] = {2, 1, 0x81, 2, 0, 2};
    PROXY_CHECK(usb_core_configure(ep8, sizeof(ep8)) == FD_INVALID);
    PROXY_CHECK(usb_core_configure(iso, sizeof(iso)) == FD_UNSUPPORTED);
    PROXY_CHECK(usb_core_configure(huge, sizeof(huge)) == FD_INVALID);
    usb_core_snapshot(&snapshot);
    PROXY_CHECK(snapshot.configuration == 1 && snapshot.tx_busy == 0xfe);
    return 0;
}

static int proxy_zero_length_and_halt(void)
{
    const uint8_t cfg[] = {1, 2, 1, 3, 8, 0, 0x81, 3, 8, 0};
    usb_event_t event;
    usb_snapshot_t snapshot;
    proxy_core_start();
    PROXY_CHECK(usb_core_configure(cfg, sizeof(cfg)) == FD_OK);
    /* A successful zero-byte libusb read must become an actual USB ZLP,
     * not disappear as a false-y Python value. */
    PROXY_CHECK(usb_core_write(1, 0, 0, NULL, 0) == FD_OK);
    PROXY_CHECK(mock_hw.tx_length[1] == 0 && mock_hw.tx_count[1] == 1);
    mock_in_complete(1);
    PROXY_CHECK(usb_core_get_event(&event) && event.type == USB_EV_IN_COMPLETE && event.ep == 1);
    mock_out(1, NULL, 0);
    PROXY_CHECK(!mock_hw.rx_armed[1]);
    PROXY_CHECK(usb_core_get_event(&event) && event.type == USB_EV_OUT &&
                event.ep == 1 && event.length == 0);
    PROXY_CHECK(mock_hw.rx_armed[1]);

    const uint8_t report[] = {0x11, 0x22};
    PROXY_CHECK(usb_core_write(1, 0, 0, report, sizeof(report)) == FD_OK);
    mock_in_complete(1);
    usb_core_in_nak(1);
    mock_out(1, report, sizeof(report));
    /* A real-device PIPE cancels stale IN completions/demand, but must not
     * erase already accepted OUT data on the same endpoint number. */
    PROXY_CHECK(usb_core_stall(0x81, 0) == FD_OK);
    usb_core_snapshot(&snapshot);
    PROXY_CHECK(snapshot.tx_busy == 0 && snapshot.out_ready == 2);
    PROXY_CHECK(usb_core_get_event(&event) && event.type == USB_EV_OUT && event.ep == 1);
    PROXY_CHECK(event.length == sizeof(report) && !memcmp(event.data, report, sizeof(report)));
    PROXY_CHECK(!usb_core_get_event(&event));
    usb_core_in_nak(1);
    PROXY_CHECK(!usb_core_get_event(&event));
    PROXY_CHECK(usb_core_write(1, 0, 0, report, sizeof(report)) == FD_STATE);
    PROXY_CHECK(usb_core_clear_halt(0x81) == FD_OK);
    usb_core_in_nak(1);
    PROXY_CHECK(usb_core_get_event(&event) && event.type == USB_EV_IN_NAK && event.ep == 1);
    PROXY_CHECK(usb_core_write(1, 0, 0, report, sizeof(report)) == FD_OK);
    mock_in_complete(1);
    PROXY_CHECK(usb_core_get_event(&event) && event.type == USB_EV_IN_COMPLETE && event.ep == 1);
    return 0;
}

static int proxy_reset_discards_packets(void)
{
    const uint8_t cfg[] = {1, 2, 1, 2, 64, 0, 0x81, 2, 64, 0};
    const uint8_t report[] = {1, 2, 3};
    usb_event_t event;
    usb_snapshot_t snapshot;
    proxy_core_start();
    PROXY_CHECK(usb_core_configure(cfg, sizeof(cfg)) == FD_OK);
    mock_out(1, report, sizeof(report));
    PROXY_CHECK(usb_core_write(1, 0, 0, report, sizeof(report)) == FD_OK);
    mock_in_complete(1);
    usb_core_in_nak(1);
    usb_core_bus_reset();
    PROXY_CHECK(usb_core_get_event(&event) && event.type == USB_EV_RESET);
    PROXY_CHECK(!usb_core_get_event(&event));
    usb_core_snapshot(&snapshot);
    PROXY_CHECK(snapshot.configuration == 0 && snapshot.tx_busy == 0 && snapshot.out_ready == 0);
    PROXY_CHECK(!mock_hw.rx_armed[1]);
    usb_core_in_nak(1);
    PROXY_CHECK(!usb_core_get_event(&event));
    PROXY_CHECK(usb_core_write(1, 0, 0, report, sizeof(report)) == FD_STATE);
    return 0;
}

int test_proxy_core_review(void)
{
    if (proxy_endpoint_capacity() || proxy_zero_length_and_halt() ||
        proxy_reset_discards_packets()) return 1;
    printf("USBProxy core review: %u checks passed\n", proxy_core_checks);
    return 0;
}
