#include "protocol.h"
#include <string.h>

uint16_t fd_crc16(const uint8_t *data, size_t size)
{
    uint16_t crc=0xffff;
    while (size--) {
        crc ^= (uint16_t)*data++ << 8;
        for (unsigned b=0; b<8; ++b)
            crc=(uint16_t)((crc<<1) ^ ((crc&0x8000u) ? 0x1021u : 0u));
    }
    return crc;
}
void fd_parser_init(fd_parser_t *p) { memset(p,0,sizeof(*p)); }
static void discard(fd_parser_t *p, size_t n)
{
    p->used=(uint16_t)(p->used-n);
    memmove(p->bytes,p->bytes+n,p->used);
}
bool fd_parser_feed(fd_parser_t *p, uint8_t byte, uint32_t now, fd_frame_t *f)
{
    if (p->used && (uint32_t)(now-p->last_byte_ms)>100u) {
        p->used=0;
        ++p->errors;
    }
    p->last_byte_ms=now;
    if (p->used==FD_MAX_FRAME) { discard(p,1); ++p->errors; }
    p->bytes[p->used++]=byte;
    for (;;) {
        while (p->used && p->bytes[0]!=0x46) discard(p,1);
        if (p->used<2) return false;
        if (p->bytes[1]!=0x44) { discard(p,1); continue; }
        if (p->used<10) return false;
        uint16_t length=fd_get16(p->bytes+8);
        if (p->bytes[2]!=FD_PROTOCOL_VERSION || p->bytes[3]>1 || length>FD_MAX_PAYLOAD) {
            discard(p,1); ++p->errors; continue;
        }
        size_t total=length+12u;
        if (p->used<total) return false;
        if (fd_crc16(p->bytes+2,length+8u)!=fd_get16(p->bytes+10u+length)) {
            discard(p,1); ++p->errors; continue;
        }
        f->kind=p->bytes[3]; f->sequence=fd_get16(p->bytes+4);
        f->command=p->bytes[6]; f->status=p->bytes[7]; f->length=length;
        memcpy(f->payload,p->bytes+10,length);
        discard(p,total);
        return true;
    }
}
size_t fd_encode(const fd_frame_t *f, uint8_t out[FD_MAX_FRAME])
{
    if (f->length>FD_MAX_PAYLOAD) return 0;
    out[0]=0x46; out[1]=0x44; out[2]=FD_PROTOCOL_VERSION; out[3]=f->kind;
    fd_put16(out+4,f->sequence); out[6]=f->command; out[7]=f->status;
    fd_put16(out+8,f->length); memcpy(out+10,f->payload,f->length);
    fd_put16(out+10+f->length,fd_crc16(out+2,f->length+8u));
    return f->length+12u;
}
