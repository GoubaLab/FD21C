#include "board.h"
#include "usb_hw.h"
#include "mock_hardware.h"
#include <assert.h>
#include <string.h>
mock_hw_t mock_hw;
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
void board_set_leds(uint8_t m) { mock_hw.leds=m; }
bool board_uart_read(uint8_t *b) { (void)b; return false; }
bool board_uart_write(const uint8_t *p,size_t n) { (void)p; (void)n; return true; }
size_t board_uart_tx_free(void) { return 2048; }
bool board_uart_tx_idle(void) { return true; }
uint32_t board_uart_errors(void) { return 0; }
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
