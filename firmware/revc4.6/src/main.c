#include "app.h"
#include "board.h"
#include "usb_core.h"
#include "ch32v30x.h"
#ifdef FD_UNIFIED_RUNTIME
#include "unified_runtime.h"

int main(void)
{
    board_init();
    board_set_leds(board_control_sleeping()?0:BOARD_LED_PWR);
    usb_core_init();
    unified_runtime_init();
    for (;;) {
        bool asleep=board_control_sleeping();
        usb_core_poll(board_target_present(),board_control_configured() && !asleep,board_clock_ok());
        if (asleep) {
            board_enter_stop();
            uint8_t discarded;
            while (board_uart_read(&discarded)) { }
            unified_runtime_init();
        } else unified_runtime_service();
        __WFI();
    }
}
#else

int main(void)
{
    static fd_parser_t parser;
    static fd_frame_t request, response;
    static uint8_t response_bytes[FD_MAX_FRAME];
    size_t pending=0;
    board_init();
    board_set_leds(board_control_sleeping()?0:BOARD_LED_PWR);
    fd_parser_init(&parser);
    usb_core_init();
    uint32_t last_command=board_millis();
    for (;;) {
        bool asleep=board_control_sleeping();
        usb_core_poll(board_target_present(),board_control_configured() && !asleep,board_clock_ok());
        if (asleep) {
            /* USB has detached before STOP and can no longer hold up a target host. */
            board_enter_stop();
            uint8_t discarded;
            while (board_uart_read(&discarded)) { }
            if (parser.used) ++parser.errors;
            parser.used=0;
            pending=0;
            last_command=board_millis();
            continue;
        }
        if ((uint32_t)(board_millis()-last_command)>=5000u) usb_core_disconnect();
        if (pending) {
            if (board_uart_write(response_bytes,pending)) pending=0;
        } else {
            uint8_t byte;
            /* A complete response is retained until fully enqueued; GET_EVENT is
             * therefore never consumed twice under UART TX backpressure. */
            while (board_uart_read(&byte)) {
                if (fd_parser_feed(&parser,byte,board_millis(),&request)) {
                    if (request.kind!=0) continue;
                    last_command=board_millis();
                    fd_dispatch(&request,&response,parser.errors);
                    pending=fd_encode(&response,response_bytes);
                    break;
                }
            }
        }
        /* SysTick and UART/USB wake this loop; no high-frequency busy wait. */
        __WFI();
    }
}
#endif
