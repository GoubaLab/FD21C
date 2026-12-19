#include "app.h"
#include "board.h"
#include "usb_core.h"
#include <string.h>

void fd_dispatch(const fd_frame_t *q, fd_frame_t *r, uint32_t parser_errors)
{
    r->kind=1; r->sequence=q->sequence; r->command=q->command;
    r->status=FD_INVALID; r->length=0;
    const uint8_t *p=q->payload;
    if (q->kind || q->status || q->length>FD_MAX_PAYLOAD) return;
    switch(q->command) {
    case FD_INFO:
        if (q->length) break;
        memcpy(r->payload,"FD21",4);
        r->payload[4]=FD_PROTOCOL_VERSION;
        r->payload[5]=0;
#ifdef FD_IAP_APPLICATION
        r->payload[6]=8; r->payload[7]=0;   /* 0.8.0: adds FD_UID identity command */
#else
        r->payload[6]=6; r->payload[7]=0;
#endif
        fd_put32(r->payload+8,board_clock_ok()?BOARD_CPU_HZ:8000000u);
        fd_put32(r->payload+12,board_clock_ok()?BOARD_USB_HZ:0);
        fd_put16(r->payload+16,128); fd_put16(r->payload+18,32);
        r->payload[20]=USB_MAX_EP; r->payload[21]=USB_MAX_PACKET;
        fd_put16(r->payload+22,FD_MAX_PAYLOAD);
#ifdef FD_UNIFIED_RUNTIME
        fd_put32(r->payload+24,0x1ffu);
#else
        fd_put32(r->payload+24,0x7fu);
#endif
        memcpy(r->payload+28,"RevC4.6",8);
        r->length=36; r->status=FD_OK; break;
    case FD_PING:
        memcpy(r->payload,p,q->length); r->length=q->length; r->status=FD_OK; break;
    case FD_STATE_CMD: {
        if (q->length) break;
        usb_snapshot_t s;
        usb_core_snapshot(&s);
        s.flags|=board_control_configured()?4u:0u;
        s.flags|=board_control_sleeping()?8u:0u;
        fd_put32(r->payload,s.flags);
        fd_put32(r->payload+4,board_millis());
        fd_put32(r->payload+8,parser_errors+board_uart_errors());
        fd_put32(r->payload+12,s.overflows);
        fd_put16(r->payload+16,s.tx_busy); fd_put16(r->payload+18,s.out_ready);
        r->payload[20]=s.configuration; r->payload[21]=s.address;
        r->payload[22]=s.event_count; r->payload[23]=0;
        r->length=24; r->status=FD_OK; break;
    }
    case FD_CONNECT:
        if (q->length==2) r->status=usb_core_connect(p[0],p[1]);
        break;
    case FD_UID: {
        /* ESIG UNIID1..3 live in the factory system area (RM ch.31); they are
         * read-only from application code, so a serial derived from them
         * cannot be rewritten by reflashing or by the host-side script. */
        if (q->length) break;
#if defined(FD21C_TEST_UID) && !defined(__riscv)
        /* Desktop tests only. There is no MCU ESIG on the host. */
        const uint32_t uniid[] = {0x01020304u,0x11223344u,0x99887766u};
#else
        const volatile uint32_t *uniid = (const volatile uint32_t *)0x1FFFF7E8u;
#endif
        for (uint8_t i = 0; i < 3u; ++i) fd_put32(r->payload + 4u * i, uniid[i]);
        r->length=12; r->status=FD_OK; break;
    }
    case FD_DISCONNECT:
        if (!q->length) { usb_core_disconnect(); r->status=FD_OK; }
        break;
    case FD_SET_ADDRESS:
        if (q->length==2 && p[1]<=1) r->status=usb_core_set_address(p[0],p[1]!=0);
        break;
    case FD_CONFIGURE:
        r->status=usb_core_configure(p,q->length); break;
    case FD_EP_WRITE:
        if (q->length>=4 && q->length<=68)
            r->status=usb_core_write(p[0],p[1],fd_get16(p+2),p+4,(uint16_t)(q->length-4));
        break;
    case FD_STALL:
        if (q->length==3) r->status=usb_core_stall(p[0],fd_get16(p+1));
        break;
    case FD_CLEAR_HALT:
        if (q->length==1) r->status=usb_core_clear_halt(p[0]);
        break;
    case FD_RESET_STATE:
        if (!q->length) { usb_core_reset_state(); r->status=FD_OK; }
        break;
    case FD_GET_EVENT: {
        if (q->length) break;
        usb_event_t event;
        usb_core_get_event(&event);
        r->payload[0]=event.type; r->payload[1]=event.ep;
        fd_put16(r->payload+2,event.control_id);
        memcpy(r->payload+4,event.data,event.length);
        r->length=(uint16_t)(4+event.length); r->status=FD_OK; break;
    }
    case FD_LEDS:
        if (q->length==1 && p[0]<=3) {
            board_set_leds(board_control_sleeping()?0:p[0]); r->status=FD_OK;
        }
        break;
    default: r->status=FD_UNSUPPORTED; break;
    }
}
