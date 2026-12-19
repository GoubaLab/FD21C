/* Native-only real GoodFET transport + MAXUSB compatibility + USB core.
 * Hardware register/token and UART byte delivery are simulated, not protocols. */
#include "legacy_transport.h"
#include "legacy_maxusb.h"
#include "usb_core.h"
#include "usb_hw.h"
#include "mock_hardware.h"
#include <string.h>

static legacy_parser_t parser;
static legacy_transport_t transport;
static legacy_frame_t pending_request;
static bool pending;

void legacy_bridge_init(void)
{
    mock_reset();
    usb_core_init();
    usb_core_poll(true,true,true);
    legacy_maxusb_init();
    legacy_parser_init(&parser);
    legacy_transport_init(&transport);
    pending=false;
}
size_t legacy_bridge_banner(uint8_t *out) { return legacy_banner(out); }
size_t legacy_bridge_uart(const uint8_t *input,size_t length,uint8_t *output,size_t capacity)
{
    size_t used=0;
    legacy_maxusb_poll();
    if (pending) {
        size_t n=0;
        uint8_t response[LEGACY_MAX_OUTPUT];
        if (legacy_dispatch(&transport,&pending_request,response,&n)==FD_BUSY) return 0;
        pending=false;
        if (n>capacity) return (size_t)-1;
        memcpy(output,response,n); used=n;
    }
    for (size_t i=0;i<length;++i) {
        if (!legacy_parser_feed(&parser,input[i],mock_hw.now,&pending_request)) continue;
        uint8_t response[LEGACY_MAX_OUTPUT];
        size_t n=0;
        if (legacy_dispatch(&transport,&pending_request,response,&n)==FD_BUSY) {
            pending=true;
            /* Clients serialize request/reply; do not silently drop another frame. */
            if (i+1u!=length) return (size_t)-1;
            break;
        }
        if (used+n>capacity) return (size_t)-1;
        memcpy(output+used,response,n); used+=n;
        legacy_maxusb_poll();
    }
    return used;
}
void legacy_bridge_poll(void) { legacy_maxusb_poll(); }
void legacy_bridge_advance(unsigned ms) { mock_hw.now+=ms; legacy_maxusb_poll(); }
unsigned legacy_bridge_requested_baud(void) { return legacy_take_baud(&transport); }
unsigned legacy_bridge_pending(void) { return pending; }
unsigned legacy_bridge_parser_errors(void) { return parser.errors; }
void legacy_bridge_setup(const uint8_t *data) { mock_setup(data); legacy_maxusb_poll(); }
void legacy_bridge_bus_reset(void) { usb_core_bus_reset(); legacy_maxusb_poll(); }
void legacy_bridge_vbus(int present) {
    mock_hw.vbus=present!=0; usb_core_poll(mock_hw.vbus,true,true); legacy_maxusb_poll();
}
unsigned legacy_bridge_busy(void) {
    usb_snapshot_t s; usb_core_snapshot(&s); return s.tx_busy;
}
unsigned legacy_bridge_configuration(void) {
    usb_snapshot_t s; usb_core_snapshot(&s); return s.configuration;
}
unsigned legacy_bridge_address(void) { return mock_hw.address; }
unsigned legacy_bridge_attached(void) { return mock_hw.attached; }
unsigned legacy_bridge_armed(unsigned ep) { return ep<8 && mock_hw.rx_armed[ep]; }
unsigned legacy_bridge_halted(unsigned address) {
    return mock_hw.halted[(address&15u)+((address&128u)?8u:0u)];
}
unsigned legacy_bridge_tx_count(unsigned ep) { return ep<8?mock_hw.tx_count[ep]:0; }
unsigned legacy_bridge_tx_data(unsigned ep,uint8_t *out) {
    if (ep>7) return 0;
    memcpy(out,mock_hw.tx_data[ep],mock_hw.tx_length[ep]); return mock_hw.tx_length[ep];
}
int legacy_bridge_ack(unsigned ep) {
    if (ep>7 || !(legacy_bridge_busy()&(1u<<ep))) return 0;
    mock_in_complete((uint8_t)ep); legacy_maxusb_poll(); return 1;
}
int legacy_bridge_out(unsigned ep,const uint8_t *data,unsigned length) {
    if (ep>7 || length>64 || !mock_hw.rx_armed[ep]) return 0;
    mock_out((uint8_t)ep,data,(uint16_t)length); legacy_maxusb_poll(); return 1;
}
void legacy_bridge_nak(unsigned ep) { usb_core_in_nak((uint8_t)ep); legacy_maxusb_poll(); }
