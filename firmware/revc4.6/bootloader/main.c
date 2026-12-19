#include "core.h"
#include "platform.h"
#include "board.h"

int main(void)
{
    static fd_parser_t parser;
    static fd_frame_t request, response;
    static uint8_t encoded[FD_MAX_FRAME];
    static boot_context_t context;
    if (!boot_platform_init()) for (;;) { /* No flash operations without clocks. */ }
    boot_core_init(&context);
    fd_parser_init(&parser);
    const uint32_t start=boot_millis();
    const bool installed=boot_app_valid();
    for (;;) {
        if (board_control_sleeping()) {
            board_enter_stop();
            fd_parser_init(&parser);
        }
        uint8_t byte;
        while (boot_read_byte(&byte)) {
            if (!fd_parser_feed(&parser,byte,boot_millis(),&request)) continue;
            if (request.kind) continue;
            boot_dispatch(&context,&request,&response);
            size_t length=fd_encode(&response,encoded);
            bool sent=boot_write(encoded,length);
            // A partial UART response must not leak into a later session.
            if (!sent) boot_reset();
            if (context.run_requested) {
                // Regardless of an ACK loss, only a fully committed image may run.
                if (sent && boot_app_valid()) boot_jump_app();
                context.run_requested=false;
            }
        }
        if (!context.session && !context.started && installed &&
            (uint32_t)(boot_millis()-start)>=1500u && boot_app_valid()) boot_jump_app();
    }
}
