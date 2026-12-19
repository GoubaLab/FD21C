#include "board.h"
#include "usb_core.h"
#include "legacy_runtime.h"
#include "ch32v30x.h"

int main(void)
{
    board_init();
    board_set_leds(board_control_sleeping()?0:BOARD_LED_PWR);
    usb_core_init();
    legacy_runtime_init();
    for (;;) {
        bool asleep=board_control_sleeping();
        usb_core_poll(board_target_present(),board_control_configured() && !asleep,board_clock_ok());
        if (asleep) {
            board_enter_stop();
            uint8_t discarded;
            while (board_uart_read(&discarded)) { }
            legacy_runtime_init();
        } else {
            legacy_runtime_service();
        }
        __WFI();
    }
}
