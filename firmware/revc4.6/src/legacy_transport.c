/* GoodFET wire framing / monitor compatibility, independently implemented
 * from the public GoodFET protocol. No legacy request can peek, poke or call
 * arbitrary CH32 addresses. MAXUSB device semantics live in legacy_maxusb.c. */
#include "legacy_transport.h"
#include "legacy_maxusb.h"
#include <string.h>

static uint16_t get16(const uint8_t *p)
{
    return (uint16_t)(p[0] | ((uint16_t)p[1]<<8));
}

static size_t frame(uint8_t *out, uint8_t app, uint8_t verb,
                    const uint8_t *data, size_t length)
{
    out[0]=app; out[1]=verb;
    out[2]=(uint8_t)length; out[3]=(uint8_t)(length>>8);
    if (length) memmove(out+4,data,length);
    return length+4u;
}

void legacy_parser_init(legacy_parser_t *p)
{
    memset(p,0,sizeof(*p));
}

static bool reset_byte(legacy_parser_t *p, uint8_t byte, legacy_frame_t *r)
{
    if (byte!=0x80u) { p->reset_count=0; return false; }
    if (++p->reset_count<5u) return false;
    p->reset_count=0;
    p->used=0;
    p->discard_remaining=0;
    p->desynchronized=false;
    r->app=0x80u; r->verb=0; r->length=0;
    r->invalid=false; r->reset=true;
    return true;
}

bool legacy_parser_feed(legacy_parser_t *p, uint8_t byte, uint32_t now,
                        legacy_frame_t *r)
{
    if ((p->used || p->discard_remaining) &&
            (uint32_t)(now-p->last_byte_ms)>1000u) {
        /* GoodFET has no magic or checksum. Treating remaining payload as new
         * headers could execute a command the sender never issued. */
        p->used=0; p->discard_remaining=0; p->reset_count=0;
        p->desynchronized=true;
        ++p->errors;
    }
    p->last_byte_ms=now;
    if (p->desynchronized) return reset_byte(p,byte,r);
    if (p->discard_remaining) {
        if (--p->discard_remaining) return false;
        p->used=0;
        r->app=0; r->verb=LEGACY_NOK; r->length=0;
        r->invalid=true; r->reset=false;
        return true;
    }
    if (!p->used && byte==0x80u) return reset_byte(p,byte,r);
    p->reset_count=0;
    p->bytes[p->used++]=byte;
    if (p->used<4u) return false;
    uint16_t length=get16(p->bytes+2);
    if (p->used==4u && length>LEGACY_MAX_PAYLOAD) {
        p->discard_remaining=length;
        ++p->errors;
        return false;
    }
    if (p->used<length+4u) return false;
    r->app=p->bytes[0]; r->verb=p->bytes[1]; r->length=length;
    r->invalid=false; r->reset=false;
    if (length) memcpy(r->data,p->bytes+4,length);
    p->used=0;
    return true;
}

void legacy_transport_init(legacy_transport_t *t)
{
    memset(t,0,sizeof(*t));
}

size_t legacy_banner(uint8_t out[LEGACY_MAX_OUTPUT])
{
    static const uint8_t text[]="http://goodfet.sf.net/";
    return frame(out,0,LEGACY_OK,text,sizeof(text)-1u);
}

uint32_t legacy_take_baud(legacy_transport_t *t)
{
    uint32_t baud=t->requested_baud;
    t->requested_baud=0;
    return baud;
}

static size_t app_list(uint8_t *out, bool verbose)
{
    static const char *const names[]={
        "FD21C RevC4.6 GoodFET compatibility",
        "Monitor",
        "MAXUSB",
    };
    static const char *const descriptions[]={
        "\tVirtual monitor identity/echo; no MSP430 memory access.",
        "\tMAX3421E USB full-speed device register/FIFO compatibility.",
    };
    size_t used=0;
    for (unsigned i=0;i<3u;++i) {
        used+=frame(out+used,0,0x82u,(const uint8_t *)names[i],strlen(names[i]));
        if (verbose && i)
            used+=frame(out+used,0,0x82u,(const uint8_t *)descriptions[i-1u],
                        strlen(descriptions[i-1u]));
    }
    return used+frame(out+used,0,0x82u,NULL,0);
}

static bool identity_byte(uint16_t address, uint8_t *value)
{
    /* These four fixed addresses are read by unmodified GoodFET.py serInit.
     * FD21 is an explicit virtual board identifier, not an MSP430 chip ID.
     * Clock bytes are a compatibility placeholder, not the actual 144MHz. */
    switch (address) {
    case 0x0ff0u: *value=0xfdu; return true;
    case 0x0ff1u: *value=0x21u; return true;
    case 0x0056u: case 0x0057u: *value=0; return true;
    default: return false;
    }
}

enum fd_status legacy_dispatch(legacy_transport_t *t, const legacy_frame_t *q,
                               uint8_t out[LEGACY_MAX_OUTPUT], size_t *length)
{
    static const uint32_t bauds[]={115200u,9600u,19200u,38400u,57600u,115200u};
    uint8_t value=0;
    bool supported=false;
    *length=0;
    if (q->reset) {
        /* Main will drain TX, apply default baud and emit a fresh banner.
         * Do not reset again in main: a newly received SETUP must survive. */
        legacy_maxusb_reset();
        legacy_transport_init(t);
        t->requested_baud=LEGACY_DEFAULT_BAUD;
        return FD_OK;
    }
    t->seen_request=true;
    if (q->invalid || q->length>LEGACY_MAX_PAYLOAD) {
        *length=frame(out,0,LEGACY_NOK,NULL,0);
        return FD_OK;
    }
    if (q->app==0x40u) {
        if (q->verb==0x10u && !q->length) {
            legacy_maxusb_reset();
            *length=frame(out,q->app,q->verb,NULL,0);
            supported=true;
        } else if (q->verb==0u || q->verb==1u) {
            enum fd_status result=q->length ?
                legacy_maxusb_spi(q->data,out+4,q->length) : FD_OK;
            if (result==FD_BUSY) return FD_BUSY;
            if (result==FD_OK) {
                *length=frame(out,q->app,q->verb,out+4,q->length);
                supported=true;
            }
        }
    } else if (q->app==0u) {
        switch (q->verb) {
        case 0x02u:
            if (q->length==2u && identity_byte(get16(q->data),&value)) {
                *length=frame(out,0,q->verb,&value,1);
                supported=true;
            }
            break;
        case 0x80u:
            if (q->length==1u && q->data[0]<sizeof(bauds)/sizeof(bauds[0])) {
                t->requested_baud=bauds[q->data[0]];
                supported=true;  /* Original command intentionally has no reply. */
            }
            break;
        case 0x81u:
            *length=frame(out,0,q->verb,q->data,q->length);
            supported=true;
            break;
        case 0x82u:
            if (q->length<=1u) {
                *length=app_list(out,q->length && q->data[0]);
                supported=true;
            }
            break;
        case 0xb0u:
            if (q->length==1u && q->data[0]<=1u) {
                t->silent=q->data[0]!=0;
                *length=frame(out,0,q->verb,q->data,1);
                supported=true;
            }
            break;
        case 0xb1u:
            if (!q->length) {
                t->connected=true;
                *length=frame(out,0,q->verb,NULL,0);
                supported=true;
            }
            break;
        case 0xc2u:
            if (!q->length) {
                const uint8_t size[]={LEGACY_MAX_PAYLOAD&0xffu,LEGACY_MAX_PAYLOAD>>8};
                *length=frame(out,0,q->verb,size,sizeof(size));
                supported=true;
            }
            break;
        default:
            break;
        }
    }
    if (!supported) *length=frame(out,q->app,LEGACY_NOK,NULL,0);
    /* Original GoodFET SILENT suppresses replies after setting the flag and
     * resumes with the reply to SILENT=0. It never suppresses side effects. */
    if (t->silent) *length=0;
    return FD_OK;
}
