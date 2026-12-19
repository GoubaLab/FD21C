/* Native-only ctypes bridge: production protocol/app/usb_core + mock hardware.
 * This file is never linked into the MCU image. */
#include "app.h"
#include "usb_core.h"
#include "usb_hw.h"
#include "mock_hardware.h"
#include <string.h>

static fd_parser_t parser;

void bridge_init(void)
{
    mock_reset();
    fd_parser_init(&parser);
    usb_core_init();
    usb_core_poll(true,true,true);
}

size_t bridge_uart(const uint8_t *input,size_t length,uint8_t *output,size_t capacity)
{
    size_t used=0;
    fd_frame_t request,response;
    for (size_t i=0;i<length;++i) {
        if (!fd_parser_feed(&parser,input[i],mock_hw.now,&request)) continue;
        fd_dispatch(&request,&response,parser.errors);
        uint8_t encoded[FD_MAX_FRAME];
        size_t size=fd_encode(&response,encoded);
        if (used+size>capacity) return (size_t)-1;
        memcpy(output+used,encoded,size);
        used+=size;
    }
    return used;
}

void bridge_setup(const uint8_t *data) { mock_setup(data); }
void bridge_bus_reset(void) { usb_core_bus_reset(); }
void bridge_nak(unsigned ep) { usb_core_in_nak((uint8_t)ep); }
void bridge_suspend(int suspended) { usb_core_suspend(suspended!=0); }
void bridge_vbus(int present) {
    mock_hw.vbus=present!=0;
    usb_core_poll(mock_hw.vbus,true,true);
}
unsigned bridge_busy(void) {
    usb_snapshot_t snapshot;
    usb_core_snapshot(&snapshot);
    return snapshot.tx_busy;
}
unsigned bridge_address(void) { return mock_hw.address; }
unsigned bridge_attached(void) { return mock_hw.attached; }
unsigned bridge_armed(unsigned ep) { return ep<8 && mock_hw.rx_armed[ep]; }
unsigned bridge_halted(unsigned address) {
    return mock_hw.halted[(address&15u)+((address&128u)?8u:0u)];
}
unsigned bridge_tx_count(unsigned ep) { return ep<8?mock_hw.tx_count[ep]:0; }
unsigned bridge_tx_data(unsigned ep,uint8_t *output) {
    if (ep>7) return 0;
    memcpy(output,mock_hw.tx_data[ep],mock_hw.tx_length[ep]);
    return mock_hw.tx_length[ep];
}
int bridge_ack(unsigned ep) {
    if (ep>7 || !(bridge_busy()&(1u<<ep))) return 0;
    mock_in_complete((uint8_t)ep);
    return 1;
}
int bridge_out(unsigned ep,const uint8_t *data,unsigned length) {
    if (ep>7 || length>64 || !mock_hw.rx_armed[ep]) return 0;
    mock_out((uint8_t)ep,data,(uint16_t)length);
    return 1;
}
