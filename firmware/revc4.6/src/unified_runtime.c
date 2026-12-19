/* One image, two exclusive command owners. Protocol selection is performed
 * only at a complete frame boundary, never by searching packet payloads. */
#include "unified_runtime.h"
#include "app.h"
#include "board.h"
#include "legacy_transport.h"
#include "legacy_maxusb.h"
#include <string.h>

#define SESSION_IDLE_MS 5000u
#define TRANSITION_MS 2000u
#define CONFIRM_MS 1000u
enum packet_type { PACKET_NONE, PACKET_NATIVE, PACKET_LEGACY, PACKET_QUARANTINE };
enum transition_type { TRANSITION_NONE, TRANSITION_AUTO, TRANSITION_OPEN, TRANSITION_LEGACY };
static enum fd_runtime_mode mode;
static enum packet_type packet;
static enum transition_type transition;
static legacy_parser_t legacy_parser;
static legacy_transport_t legacy_transport;
static legacy_frame_t legacy_request;
static fd_frame_t request, response;
static uint8_t native_bytes[FD_MAX_FRAME], output[LEGACY_MAX_OUTPUT];
static uint16_t native_used;
static uint32_t native_discard;
static uint32_t parser_errors, nonce, requested_baud, transition_started;
static uint32_t last_rx, last_valid, last_banner, confirm_started, request_started;
static size_t pending;
static bool legacy_pending, watchdog_detached;

static uint32_t get32(const uint8_t *p)
{
    return (uint32_t)fd_get16(p) | ((uint32_t)fd_get16(p+2)<<16);
}

static void reset_parsers(void)
{
    legacy_parser_init(&legacy_parser);
    legacy_transport_init(&legacy_transport);
    native_used=0;
    native_discard=0;
    legacy_pending=false;
    packet=PACKET_NONE;
}

static void return_to_auto(void)
{
    bool quarantine=packet!=PACKET_NONE && (uint32_t)(board_millis()-last_rx)<SESSION_IDLE_MS;
    legacy_maxusb_reset(); /* Also disconnects USB and clears its event queue. */
    reset_parsers();
    if (quarantine) packet=PACKET_QUARANTINE;
    mode=FD_MODE_AUTO;
    nonce=0;
    pending=0;
    watchdog_detached=false;
    transition=TRANSITION_AUTO;
    requested_baud=LEGACY_DEFAULT_BAUD;
    transition_started=last_rx=last_valid=board_millis();
    last_banner=last_rx-1000u;
}

void unified_runtime_init(void)
{
    parser_errors=0;
    packet=PACKET_NONE; /* A real boot/STOP recovery discards the previous stream. */
    return_to_auto();
}

enum fd_runtime_mode unified_runtime_mode(void) { return mode; }

static void begin_transition(enum transition_type next, uint32_t baud)
{
    transition=next;
    requested_baud=baud;
    transition_started=board_millis();
}

static void native_dispatch(uint32_t now)
{
    /* Only INFO can acquire the native protocol from AUTO or GoodFET. */
    if (request.kind || request.status) return;
    if (mode==FD_MODE_AUTO || mode==FD_MODE_LEGACY) {
        if (request.command!=FD_INFO || request.length) return;
        legacy_maxusb_reset();
        legacy_parser_init(&legacy_parser);
        legacy_transport_init(&legacy_transport);
        nonce=0;
        mode=FD_MODE_NATIVE;
    }
    response.kind=1; response.sequence=request.sequence;
    response.command=request.command; response.length=0; response.status=FD_INVALID;
    if (request.command==FD_LINK_OPEN) {
        if (mode==FD_MODE_CONFIRM) response.status=FD_STATE;
        else if (request.length==8 && get32(request.payload)) {
            uint32_t baud=get32(request.payload+4);
            if (baud!=115200u && baud!=921600u && baud!=1500000u && baud!=2000000u)
                response.status=FD_INVALID;
            else if (!board_clock_ok() && baud!=115200u) response.status=FD_CLOCK;
            else {
                legacy_maxusb_reset();
                nonce=get32(request.payload);
                memcpy(response.payload,request.payload,8);
                response.length=8; response.status=FD_OK;
                mode=FD_MODE_CONFIRM;
                begin_transition(TRANSITION_OPEN,baud);
            }
        }
    } else if (request.command==FD_LINK_CONFIRM) {
        if (request.length==4 && nonce && get32(request.payload)==nonce && mode==FD_MODE_CONFIRM) {
            memcpy(response.payload,request.payload,4);
            response.length=4; response.status=FD_OK;
            mode=FD_MODE_NATIVE;
        } else response.status=FD_STATE;
    } else if (request.command==FD_LINK_RELEASE) {
        if (request.length==4 && nonce && get32(request.payload)==nonce) {
            legacy_maxusb_reset();
            memcpy(response.payload,request.payload,4);
            response.length=4; response.status=FD_OK;
            begin_transition(TRANSITION_AUTO,115200u);
        } else response.status=FD_STATE;
    } else if ((mode==FD_MODE_CONFIRM || !nonce) && request.command!=FD_INFO &&
               request.command!=FD_PING && request.command!=FD_STATE_CMD) {
        response.status=FD_STATE;
    } else fd_dispatch(&request,&response,parser_errors+legacy_parser.errors);
    last_valid=now;
    watchdog_detached=false;
    pending=fd_encode(&response,output);
}

/* Unlike a stream magic scanner, a damaged native packet cannot expose an
 * embedded GoodFET or native command. Drain the declared payload including
 * an oversize one; incomplete frames enter quarantine until idle recovery. */
static void native_byte(uint8_t byte, uint32_t now)
{
    if (native_discard) {
        if (--native_discard==0) { native_used=0; packet=PACKET_NONE; }
        return;
    }
    native_bytes[native_used++]=byte;
    if (native_used==2 && native_bytes[1]!=0x44) {
        ++parser_errors; packet=PACKET_QUARANTINE; return;
    }
    if (native_used<10) return;
    uint16_t length=fd_get16(native_bytes+8);
    if (native_used==10 && length>FD_MAX_PAYLOAD) {
        ++parser_errors; native_discard=(uint32_t)length+2u; return;
    }
    if (native_used<(uint16_t)(length+12u)) return;
    packet=PACKET_NONE; native_used=0;
    if (native_bytes[2]!=FD_PROTOCOL_VERSION || native_bytes[3]!=0 ||
        fd_crc16(native_bytes+2,length+8u)!=fd_get16(native_bytes+10u+length)) {
        ++parser_errors; return;
    }
    request.kind=native_bytes[3]; request.sequence=fd_get16(native_bytes+4);
    request.command=native_bytes[6]; request.status=native_bytes[7]; request.length=length;
    memcpy(request.payload,native_bytes+10,length);
    native_dispatch(now);
}

static bool legacy_handshake(void)
{
    if (legacy_request.reset) return true;
    if (legacy_request.invalid || legacy_request.app!=0) return false;
    return (legacy_request.verb==0xb1 && legacy_request.length==0) ||
           legacy_request.verb==0x81 ||
           (legacy_request.verb==0x02 && legacy_request.length==2);
}

static void legacy_service_request(uint32_t now)
{
    enum fd_status result=legacy_dispatch(&legacy_transport,&legacy_request,output,&pending);
    if (result==FD_BUSY && (uint32_t)(now-request_started)<TRANSITION_MS) return;
    if (result!=FD_OK) {
        legacy_maxusb_reset();
        output[0]=legacy_request.app; output[1]=LEGACY_NOK; output[2]=output[3]=0;
        pending=legacy_transport.silent?0u:4u;
    }
    legacy_pending=false;
    last_valid=now;
    watchdog_detached=false;
    uint32_t baud=legacy_take_baud(&legacy_transport);
    if (legacy_request.reset) {
        /* Five reset bytes are recognized by the legacy parser only outside
         * payloads, or in its explicit partial-frame quarantine. */
        mode=FD_MODE_AUTO;
        begin_transition(TRANSITION_AUTO,115200u);
    } else if (baud) begin_transition(TRANSITION_LEGACY,baud);
}

/* Enqueue a completed response before main can execute WFI. Waiting until
 * the next service call otherwise adds up to one SysTick period when no new
 * UART/USB interrupt arrives. Retain the immutable response on backpressure. */
static void flush_pending(void)
{
    if (pending && board_uart_write(output,pending)) pending=0;
}

void unified_runtime_service(void)
{
    uint32_t now=board_millis();
    /* This deadline remains active when UART TX or legacy USB FIFO is blocked.
     * Native junk bytes do not keep a dead controller's USB device attached. */
    if (!watchdog_detached && mode!=FD_MODE_AUTO && (uint32_t)(now-last_valid)>=SESSION_IDLE_MS) {
        legacy_maxusb_reset();
        watchdog_detached=true;
    }
    /* A continuously arriving oversized frame can exceed five seconds at
     * 115200. Its remaining payload must never become fresh command headers. */
    if (mode!=FD_MODE_AUTO && (uint32_t)(now-last_rx)>=SESSION_IDLE_MS)
        return_to_auto();
    else if (packet!=PACKET_NONE && (uint32_t)(now-last_rx)>=SESSION_IDLE_MS)
        return_to_auto();
    else if (mode==FD_MODE_CONFIRM && transition==TRANSITION_NONE &&
             (uint32_t)(now-confirm_started)>=CONFIRM_MS)
        return_to_auto();
    /* The rate-change deadline includes an ACK that cannot enter the UART
     * queue. Check before pending/TX-idle branches so an expired ACK cannot
     * switch baud or revive the abandoned handshake when backpressure clears. */
    else if (transition!=TRANSITION_NONE &&
             (uint32_t)(now-transition_started)>=TRANSITION_MS)
        return_to_auto();

    if (mode==FD_MODE_LEGACY) legacy_maxusb_poll();
    if (pending) {
        flush_pending();
        /* Never repeat side effects while waiting to enqueue a response. */
        return;
    }
    if (transition!=TRANSITION_NONE) {
        uint8_t discarded;
        /* No pipelining across a baud barrier. TX must drain before changing
         * rate; discard queued input rather than decoding it at a new rate. */
        for (unsigned n=0;n<2048u && board_uart_read(&discarded);++n) { }
        if (board_uart_tx_idle() && board_uart_set_baud(requested_baud)) {
            enum transition_type done=transition;
            transition=TRANSITION_NONE;
            if (done==TRANSITION_AUTO) {
                bool quarantine=packet==PACKET_QUARANTINE;
                reset_parsers(); mode=FD_MODE_AUTO; nonce=0;
                if (quarantine) packet=PACKET_QUARANTINE;
                last_rx=last_valid=now; last_banner=now-1000u;
            } else if (done==TRANSITION_OPEN) confirm_started=now;
        }
        return;
    }
    if (legacy_pending) { legacy_service_request(now); flush_pending(); return; }

    uint8_t byte;
    for (unsigned budget=0;budget<128u && board_uart_read(&byte);++budget) {
        if (packet==PACKET_NATIVE && (uint32_t)(now-last_rx)>1000u) {
            ++parser_errors; packet=PACKET_QUARANTINE;
        }
        last_rx=now;
        if (packet==PACKET_QUARANTINE) continue;
        if (packet==PACKET_NONE) {
            if (byte==0x46) packet=PACKET_NATIVE;
            else if ((mode==FD_MODE_AUTO && (byte==0 || byte==0x80)) || mode==FD_MODE_LEGACY)
                packet=PACKET_LEGACY;
            else continue; /* No command, identity or mode is inferred from noise. */
        }
        if (packet==PACKET_NATIVE) native_byte(byte,now);
        else if (legacy_parser_feed(&legacy_parser,byte,now,&legacy_request)) {
            packet=PACKET_NONE;
            if (mode==FD_MODE_AUTO && !legacy_handshake()) continue;
            if (!legacy_request.reset) mode=FD_MODE_LEGACY;
            legacy_pending=true; request_started=now;
            legacy_service_request(now);
        }
        if (pending || legacy_pending || transition!=TRANSITION_NONE) {
            flush_pending();
            return;
        }
    }
    if (mode==FD_MODE_AUTO && packet==PACKET_NONE && !legacy_transport.seen_request &&
        board_control_configured() && board_uart_tx_idle() && (uint32_t)(now-last_banner)>=1000u) {
        pending=legacy_banner(output);
        last_banner=now;
        flush_pending();
    }
}
