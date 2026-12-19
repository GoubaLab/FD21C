#include "core.h"
#include "platform.h"
#include <string.h>

static uint32_t get32(const uint8_t *p)
{
    return (uint32_t)fd_get16(p) | ((uint32_t)fd_get16(p+2)<<16);
}

static uint32_t crc_update(uint32_t crc, const uint8_t *p, size_t length)
{
    while (length--) {
        crc ^= *p++;
        for (unsigned bit=0; bit<8; ++bit)
            crc=(crc>>1) ^ ((crc&1u)?0xedb88320u:0u);
    }
    return crc;
}

uint32_t boot_crc32(const uint8_t *p, size_t length)
{
    return crc_update(0xffffffffu,p,length)^0xffffffffu;
}

static bool flash_crc(uint32_t address, uint32_t length, uint32_t *result)
{
    uint8_t block[128];
    uint32_t crc=0xffffffffu;
    while (length) {
        size_t count=length>sizeof(block)?sizeof(block):length;
        if (!boot_read(address,block,count)) return false;
        crc=crc_update(crc,block,count);
        address+=(uint32_t)count; length-=(uint32_t)count;
    }
    *result=crc^0xffffffffu;
    return true;
}

static bool valid_length(uint32_t length)
{
    return length>=8u && length<=BOOT_APP_CAPACITY;
}

bool boot_app_valid(void)
{
    uint8_t metadata[32]; uint32_t crc;
    if (!boot_read(BOOT_META_ADDRESS,metadata,sizeof(metadata))) return false;
    if (get32(metadata)!=BOOT_META_MAGIC || get32(metadata+4)!=1u ||
        !valid_length(get32(metadata+8)) || get32(metadata+16)!=BOOT_BOARD_ID ||
        get32(metadata+20)!=BOOT_APP_ADDRESS ||
        get32(metadata+24)!=boot_crc32(metadata,24) ||
        get32(metadata+28)!=BOOT_META_COMMIT) return false;
    return flash_crc(BOOT_APP_ADDRESS,get32(metadata+8),&crc) && crc==get32(metadata+12);
}

void boot_core_init(boot_context_t *ctx) { memset(ctx,0,sizeof(*ctx)); }

static void failed(boot_context_t *ctx, fd_frame_t *response)
{
    ctx->writing=false; ctx->session=false; ctx->run_requested=false;
    response->status=FD_STATE;
}

void boot_dispatch(boot_context_t *ctx, const fd_frame_t *q, fd_frame_t *r)
{
    r->kind=1; r->command=q->command; r->sequence=q->sequence;
    r->length=0; r->status=FD_INVALID;
    if (q->kind || q->status || q->length>FD_MAX_PAYLOAD) return;
    if (q->command==BOOT_HELLO) {
        if (q->length!=8u || memcmp(q->payload,"FDUP",4) || !get32(q->payload+4)) return;
        boot_core_init(ctx);
        ctx->nonce=get32(q->payload+4); ctx->session=true;
        memcpy(r->payload,"FDBL",4);
        fd_put32(r->payload+4,1);
        fd_put32(r->payload+8,BOOT_BOARD_ID);
        fd_put32(r->payload+12,BOOT_APP_ADDRESS);
        fd_put32(r->payload+16,BOOT_APP_CAPACITY);
        fd_put32(r->payload+20,248);
        fd_put32(r->payload+24,boot_app_valid()?1u:0u);
        fd_put32(r->payload+28,ctx->nonce);
        r->length=32; r->status=FD_OK;
        return;
    }
    if (!ctx->session || q->length<4 || get32(q->payload)!=ctx->nonce) {
        r->status=FD_STATE; return;
    }
    switch (q->command) {
    case BOOT_BEGIN: {
        if (q->length!=16u || get32(q->payload+4)!=BOOT_BOARD_ID ||
            !valid_length(get32(q->payload+8))) return;
        if (ctx->started) { r->status=FD_STATE; return; }
        ctx->started=true;
        ctx->length=get32(q->payload+8); ctx->expected_crc=get32(q->payload+12);
        ctx->received=0; ctx->run_requested=false;
        // Invalidate BEFORE touching the application. Even a torn metadata erase
        // cannot damage the old image; no application erase follows a failed check.
        if (!boot_erase(BOOT_META_ADDRESS,BOOT_PAGE_SIZE)) { failed(ctx,r); return; }
        uint8_t block[128];
        for (uint32_t off=0; off<BOOT_PAGE_SIZE; off+=sizeof(block)) {
            if (!boot_read(BOOT_META_ADDRESS+off,block,sizeof(block))) { failed(ctx,r); return; }
            for (size_t i=0; i<sizeof(block); ++i)
                if (block[i]!=0xffu) { failed(ctx,r); return; }
        }
        if (!boot_erase(BOOT_APP_ADDRESS,BOOT_APP_CAPACITY)) { failed(ctx,r); return; }
        ctx->writing=true;
        fd_put32(r->payload,0); r->length=4; r->status=FD_OK;
        break;
    }
    case BOOT_WRITE: {
        if (!ctx->writing) { r->status=FD_STATE; return; }
        if (q->length<9u) return;
        uint32_t offset=get32(q->payload+4);
        size_t count=q->length-8u;
        if (offset!=ctx->received || offset>ctx->length || count>ctx->length-offset ||
            (offset&1u) || ((count&1u) && offset+count!=ctx->length)) return;
        uint8_t data[248], check[248];
        memcpy(data,q->payload+8,count);
        size_t aligned=(count+1u)&~(size_t)1u;
        if (aligned>count) data[count]=0xff;
        if (!boot_program(BOOT_APP_ADDRESS+offset,data,aligned) ||
            !boot_read(BOOT_APP_ADDRESS+offset,check,aligned) || memcmp(check,data,aligned)) {
            failed(ctx,r); return;
        }
        ctx->received+=(uint32_t)count;
        fd_put32(r->payload,ctx->received); r->length=4; r->status=FD_OK;
        break;
    }
    case BOOT_COMMIT: {
        if (q->length!=4u) return;
        if (!ctx->writing || ctx->received!=ctx->length) { r->status=FD_STATE; return; }
        uint32_t crc;
        if (!flash_crc(BOOT_APP_ADDRESS,ctx->length,&crc) || crc!=ctx->expected_crc) {
            failed(ctx,r); return;
        }
        uint8_t metadata[32], check[32];
        fd_put32(metadata,BOOT_META_MAGIC); fd_put32(metadata+4,1);
        fd_put32(metadata+8,ctx->length); fd_put32(metadata+12,ctx->expected_crc);
        fd_put32(metadata+16,BOOT_BOARD_ID); fd_put32(metadata+20,BOOT_APP_ADDRESS);
        fd_put32(metadata+24,boot_crc32(metadata,24)); fd_put32(metadata+28,BOOT_META_COMMIT);
        // The commit marker is programmed only after the header is read back.
        if (!boot_program(BOOT_META_ADDRESS,metadata,28) ||
            !boot_read(BOOT_META_ADDRESS,check,28) || memcmp(check,metadata,28) ||
            !boot_program(BOOT_META_ADDRESS+28,metadata+28,4) || !boot_app_valid()) {
            failed(ctx,r); return;
        }
        ctx->writing=false;
        fd_put32(r->payload,ctx->length); fd_put32(r->payload+4,crc);
        r->length=8; r->status=FD_OK;
        break;
    }
    case BOOT_RUN:
        if (q->length!=4u) return;
        if (ctx->writing || !boot_app_valid()) { r->status=FD_STATE; return; }
        ctx->run_requested=true; r->status=FD_OK;
        break;
    default: r->status=FD_UNSUPPORTED; break;
    }
}
