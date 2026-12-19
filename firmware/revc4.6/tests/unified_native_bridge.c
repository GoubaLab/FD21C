/* UART/register/token model around the actual unified production runtime.
 * Opening/closing a Python serial handle never initializes or resets this MCU.
 * Different host/device baud rates drop bytes; queued TX retains its old baud.
 * This model cannot establish electrical timing or physical-board acceptance. */
#include "board.h"
#include "unified_runtime.h"
#include "usb_core.h"
#include "usb_hw.h"
#include "mock_hardware.h"
#include <assert.h>
#include <string.h>

mock_hw_t mock_hw;
static uint8_t rx[16384], tx[16384];
static size_t rx_head, rx_tail, tx_used;
static uint32_t uart_baud, tx_baud, uart_error_count, init_count, led_writes;
static bool tx_hold, tx_accept, baud_accept;

void mock_reset(void) { memset(&mock_hw,0,sizeof(mock_hw)); mock_hw.clock=true; mock_hw.configured=true; mock_hw.vbus=true; }
void mock_setup(const uint8_t data[8]) { usb_hw_ep0_setup(); usb_core_setup_received(data); }
void mock_in_complete(uint8_t ep) { usb_core_in_complete(ep); }
void mock_out(uint8_t ep,const uint8_t *data,uint16_t len) {
    assert(mock_hw.rx_armed[ep]); mock_hw.rx_armed[ep]=false; usb_core_out_received(ep,data,len);
}
void board_init(void) {}
uint32_t board_millis(void) { return mock_hw.now; }
bool board_clock_ok(void) { return mock_hw.clock; }
bool board_target_present(void) { return mock_hw.vbus; }
bool board_control_configured(void) { return mock_hw.configured; }
bool board_control_sleeping(void) { return mock_hw.sleeping; }
uint8_t board_led_mask(void) { return mock_hw.leds; }
void board_set_leds(uint8_t m) { mock_hw.leds=m; ++led_writes; }
bool board_uart_read(uint8_t *b) {
    if (rx_tail==rx_head) return false;
    *b=rx[rx_tail++];
    if (rx_tail==rx_head) rx_tail=rx_head=0;
    return true;
}
bool board_uart_write(const uint8_t *p,size_t n) {
    if (!tx_accept || n>sizeof(tx)-tx_used) return false;
    if (!tx_used) tx_baud=uart_baud;
    assert(tx_baud==uart_baud);
    memcpy(tx+tx_used,p,n); tx_used+=n; return true;
}
size_t board_uart_tx_free(void) { return tx_accept?sizeof(tx)-tx_used:0; }
bool board_uart_tx_idle(void) { return !tx_hold && !tx_used; }
bool board_uart_set_baud(uint32_t value) {
    if (!baud_accept || rx_head!=rx_tail || !board_uart_tx_idle()) return false;
    uart_baud=value; return true;
}
uint32_t board_uart_errors(void) { return uart_error_count; }
void board_enter_stop(void) {}
uint32_t board_irq_save(void) { return 0; }
void board_irq_restore(uint32_t previous) { (void)previous; }
void board_clock_restore(void) {}
void usb_hw_init(void) { mock_hw.attached=false; }
void usb_hw_attach(bool on) { mock_hw.attached=on; }
void usb_hw_clear_endpoints(void) {
    for (unsigned i=1;i<8;++i) { mock_hw.rx_armed[i]=false; mock_hw.tx_length[i]=0; mock_hw.halted[i]=false; mock_hw.halted[i+8]=false; }
}
void usb_hw_reset(uint8_t mps) {
    (void)mps; ++mock_hw.resets; usb_hw_clear_endpoints();
    mock_hw.address=0; mock_hw.rx_armed[0]=true;
}
void usb_hw_config_endpoint(uint8_t addr,uint8_t type,uint16_t mps) {
    (void)type; (void)mps; if (!(addr&128)) mock_hw.rx_armed[addr&15]=false;
}
void usb_hw_send(uint8_t ep,const uint8_t *data,uint16_t n) {
    assert(n<=64); if (n) memcpy(mock_hw.tx_data[ep],data,n);
    mock_hw.tx_length[ep]=n; ++mock_hw.tx_count[ep];
}
void usb_hw_rx_arm(uint8_t ep,bool enabled) { mock_hw.rx_armed[ep]=enabled; }
void usb_hw_rearm_in_nak(uint8_t ep) { assert(ep>0 && ep<8); }
void usb_hw_stall(uint8_t address,bool enabled) { mock_hw.halted[(address&15)+((address&128)?8:0)]=enabled; }
void usb_hw_set_address(uint8_t address) { mock_hw.address=address; }
void usb_hw_ep0_setup(void) { mock_hw.rx_armed[0]=false; mock_hw.halted[0]=mock_hw.halted[8]=false; }

void unified_bridge_service(void) {
    usb_core_poll(mock_hw.vbus,mock_hw.configured,mock_hw.clock);
    unified_runtime_service();
}
void unified_bridge_init(void) {
    ++init_count; mock_reset(); rx_head=rx_tail=tx_used=0;
    uart_baud=115200; tx_hold=false; tx_accept=baud_accept=true; uart_error_count=0; led_writes=0;
    usb_core_init(); unified_runtime_init(); unified_bridge_service();
}
unsigned unified_bridge_init_count(void) { return init_count; }
unsigned unified_bridge_mode(void) { return (unsigned)unified_runtime_mode(); }
unsigned unified_bridge_baud(void) { return uart_baud; }
unsigned unified_bridge_led_writes(void) { return led_writes; }
void unified_bridge_clock(int value) { mock_hw.clock=value!=0; unified_bridge_service(); }
unsigned unified_bridge_errors(void) { return uart_error_count; }
unsigned unified_bridge_tx_used(void) { return (unsigned)tx_used; }
unsigned unified_bridge_rx_used(void) { return (unsigned)(rx_head-rx_tail); }
void unified_bridge_hold_tx(int value) { tx_hold=value!=0; }
void unified_bridge_accept_tx(int value) { tx_accept=value!=0; }
void unified_bridge_accept_baud(int value) { baud_accept=value!=0; }
void unified_bridge_advance(unsigned ms) { mock_hw.now+=ms; unified_bridge_service(); }
void unified_bridge_configured(int value) { mock_hw.configured=value!=0; unified_bridge_service(); }
void unified_bridge_queue(unsigned host_baud,const uint8_t *p,size_t n) {
    if (!n) return;
    if (host_baud!=uart_baud) { uart_error_count+=(uint32_t)n; return; }
    assert(rx_head+n<=sizeof(rx)); memcpy(rx+rx_head,p,n); rx_head+=n;
}
size_t unified_bridge_drain(unsigned host_baud,uint8_t *out,size_t capacity) {
    if (tx_hold) return 0;
    size_t n=tx_used;
    if (tx_baud==host_baud) {
        assert(n<=capacity); memcpy(out,tx,n);
    } else { uart_error_count+=(uint32_t)n; n=0; }
    tx_used=0; return n;
}
size_t unified_bridge_io(unsigned host_baud,const uint8_t *p,size_t n,uint8_t *out,size_t capacity) {
    unified_bridge_queue(host_baud,p,n);
    size_t used=0;
    for (unsigned iteration=0;iteration<128;++iteration) {
        unified_bridge_service();
        used+=unified_bridge_drain(host_baud,out+used,capacity-used);
    }
    return used;
}
void bridge_setup(const uint8_t *data) { mock_setup(data); unified_bridge_service(); }
void bridge_bus_reset(void) { usb_core_bus_reset(); unified_bridge_service(); }
void bridge_nak(unsigned ep) { usb_core_in_nak((uint8_t)ep); unified_bridge_service(); }
void bridge_suspend(int value) { usb_core_suspend(value!=0); unified_bridge_service(); }
void bridge_vbus(int present) { mock_hw.vbus=present!=0; unified_bridge_service(); }
unsigned bridge_busy(void) { usb_snapshot_t s; usb_core_snapshot(&s); return s.tx_busy; }
unsigned bridge_configuration(void) { usb_snapshot_t s; usb_core_snapshot(&s); return s.configuration; }
unsigned bridge_address(void) { return mock_hw.address; }
unsigned bridge_attached(void) { return mock_hw.attached; }
unsigned bridge_armed(unsigned ep) { return ep<8 && mock_hw.rx_armed[ep]; }
unsigned bridge_halted(unsigned address) { return mock_hw.halted[(address&15u)+((address&128u)?8u:0u)]; }
unsigned bridge_tx_count(unsigned ep) { return ep<8?mock_hw.tx_count[ep]:0; }
unsigned bridge_tx_data(unsigned ep,uint8_t *out) {
    if (ep>7) return 0;
    memcpy(out,mock_hw.tx_data[ep],mock_hw.tx_length[ep]); return mock_hw.tx_length[ep];
}
int bridge_ack(unsigned ep) {
    if (ep>7 || !(bridge_busy()&(1u<<ep))) return 0;
    mock_in_complete((uint8_t)ep); unified_bridge_service(); return 1;
}
int bridge_out(unsigned ep,const uint8_t *data,unsigned length) {
    if (ep>7 || length>64 || !mock_hw.rx_armed[ep]) return 0;
    mock_out((uint8_t)ep,data,(uint16_t)length); unified_bridge_service(); return 1;
}
