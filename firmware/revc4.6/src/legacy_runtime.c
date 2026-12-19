#include "legacy_runtime.h"
#include "legacy_transport.h"
#include "legacy_maxusb.h"
#include "board.h"

static legacy_parser_t parser;
static legacy_transport_t transport;
static legacy_frame_t request;
static uint8_t output[LEGACY_MAX_OUTPUT];
static size_t pending;
static bool request_pending;
static bool watchdog_detached;
static uint32_t requested_baud, baud_started, last_activity, last_banner, request_started;

void legacy_runtime_init(void)
{
    legacy_parser_init(&parser);
    legacy_transport_init(&transport);
    legacy_maxusb_reset();
    pending=0;
    request_pending=false;
    watchdog_detached=false;
    requested_baud=LEGACY_DEFAULT_BAUD;
    last_activity=board_millis();
    baud_started=last_activity;
    last_banner=last_activity-1000u;
}

void legacy_runtime_service(void)
{
    uint32_t now=board_millis();
    if (!watchdog_detached && (uint32_t)(now-last_activity)>=5000u) {
        /* UART backpressure must not bypass the lost-controller watchdog. */
        legacy_maxusb_reset();
        watchdog_detached=true;
    }
    legacy_maxusb_poll();
    /* Retain an entire response until atomically accepted by the UART ring.
     * A blocked TX must never cause a register side effect to be repeated. */
    if (pending) {
        if (board_uart_write(output,pending)) pending=0;
        return;
    }
    if (requested_baud) {
        if (board_uart_tx_idle() && board_uart_set_baud(requested_baud)) requested_baud=0;
        else {
            if ((uint32_t)(now-baud_started)>=2000u) {
                /* A pipelined or wrong-baud stream cannot be reinterpreted as
                 * commands. Discard bounded input and restart at default baud. */
                uint8_t discarded;
                for (unsigned n=0;n<2048u && board_uart_read(&discarded);++n) { }
                legacy_runtime_init();
                parser.desynchronized=true;
            }
            return;
        }
    }
    if (!request_pending) {
        uint8_t byte;
        for (unsigned budget=0;budget<128u && board_uart_read(&byte);++budget) {
            last_activity=now;
            watchdog_detached=false;
            if (legacy_parser_feed(&parser,byte,now,&request)) {
                request_pending=true;
                request_started=now;
                break;
            }
        }
    }
    if (request_pending) {
        enum fd_status result=legacy_dispatch(&transport,&request,output,&pending);
        if (result==FD_BUSY && (uint32_t)(now-request_started)<2000u) return;
        if (result!=FD_OK) {
            /* A host which stops consuming USB IN must not wedge UART forever.
             * Cancel queued transfers and return an explicit wire failure. */
            legacy_maxusb_reset();
            output[0]=request.app; output[1]=LEGACY_NOK;
            output[2]=output[3]=0;
            pending=transport.silent?0u:4u;
        }
        request_pending=false;
        requested_baud=legacy_take_baud(&transport);
        baud_started=now;
        last_activity=now;
        if (pending && board_uart_write(output,pending)) pending=0;
        return;
    }
    if ((transport.seen_request || parser.used || parser.discard_remaining || parser.desynchronized) &&
        (uint32_t)(now-last_activity)>=5000u && board_uart_tx_idle()) {
        /* Only restart after silence, never in the middle of a continuously
         * arriving oversized frame; its payload must remain data, not commands. */
        legacy_runtime_init();
        return;
    }
    if (!transport.seen_request && !parser.used && !parser.discard_remaining &&
        !parser.desynchronized && board_control_configured() && board_uart_tx_idle() &&
        (uint32_t)(now-last_banner)>=1000u) {
        pending=legacy_banner(output);
        last_banner=now;
        if (board_uart_write(output,pending)) pending=0;
    }
}
