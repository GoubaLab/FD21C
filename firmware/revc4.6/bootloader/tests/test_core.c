#include "core.h"
#include "platform.h"
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint8_t flash[128*1024];
static unsigned operations, cut_after, erases, programs, cases;
static bool fail_program, fail_read;
static jmp_buf power_cut;
static uint32_t rd32(const uint8_t *p) { return fd_get16(p)|((uint32_t)fd_get16(p+2)<<16); }
static void tick(void) { if (++operations==cut_after) longjmp(power_cut,1); }
static size_t index_for(uint32_t address,size_t length) {
    assert(address>=BOOT_APP_ADDRESS && address<=0x08020000u);
    assert(length<=0x08020000u-address);
    return address-0x08000000u;
}
bool boot_read(uint32_t address,uint8_t *data,size_t length) {
    size_t off=index_for(address,length);
    if (fail_read) return false;
    memcpy(data,flash+off,length); return true;
}
bool boot_erase(uint32_t address,size_t length) {
    size_t off=index_for(address,length);
    assert(!(address%4096) && !(length%4096));
    for(size_t i=0;i<length;i+=4096) {
        memset(flash+off+i,255,4096); ++erases; tick();
    }
    return true;
}
bool boot_program(uint32_t address,const uint8_t *data,size_t length) {
    size_t off=index_for(address,length);
    assert(!(address&1) && !(length&1));
    if (fail_program) return false;
    for(size_t i=0;i<length;i+=2) {
        assert((flash[off+i]&data[i])==data[i]);
        assert((flash[off+i+1]&data[i+1])==data[i+1]);
        flash[off+i]=data[i]; flash[off+i+1]=data[i+1];
        ++programs; tick();
    }
    return true;
}

static boot_context_t context;
static fd_frame_t q,r;
static void setup(void) {
    memset(flash,255,sizeof(flash)); memset(flash,0x96,0x4000);
    operations=erases=programs=0; cut_after=0; fail_program=fail_read=false;
    boot_core_init(&context); memset(&q,0,sizeof(q));
}
static void command(uint8_t cmd,uint16_t length) {
    q.kind=0; q.status=0; q.command=cmd; q.length=length; ++q.sequence;
    boot_dispatch(&context,&q,&r);
    assert(r.kind==1 && r.command==cmd && r.sequence==q.sequence);
}
static void hello(void) {
    memcpy(q.payload,"FDUP",4); fd_put32(q.payload+4,0x12345678);
    command(BOOT_HELLO,8); assert(r.status==FD_OK && r.length==32);
    assert(!memcmp(r.payload,"FDBL",4) && rd32(r.payload+8)==BOOT_BOARD_ID);
    assert(rd32(r.payload+28)==0x12345678);
}
static void nonce(void) { fd_put32(q.payload,0x12345678); }
static void begin(const uint8_t *image,size_t length) {
    nonce(); fd_put32(q.payload+4,BOOT_BOARD_ID); fd_put32(q.payload+8,(uint32_t)length);
    fd_put32(q.payload+12,boot_crc32(image,length)); command(BOOT_BEGIN,16);
    assert(r.status==FD_OK && r.length==4 && rd32(r.payload)==0);
}
static void write_image(const uint8_t *image,size_t length) {
    for (size_t off=0;off<length;off+=248) {
        size_t size=length-off>248?248:length-off;
        nonce(); fd_put32(q.payload+4,(uint32_t)off); memcpy(q.payload+8,image+off,size);
        command(BOOT_WRITE,(uint16_t)(size+8)); assert(r.status==FD_OK);
        assert(rd32(r.payload)==off+size);
    }
}
static void commit(void) { nonce(); command(BOOT_COMMIT,4); assert(r.status==FD_OK && r.length==8); }
static void install(const uint8_t *image,size_t length) { hello(); begin(image,length); write_image(image,length); commit(); }
static void boot_untouched(void) { for(size_t i=0;i<0x4000;i++) assert(flash[i]==0x96); }

static void basic(void) {
    assert(boot_crc32((const uint8_t*)"123456789",9)==0xcbf43926u);
    uint8_t image[505]; for(size_t i=0;i<sizeof(image);i++) image[i]=(uint8_t)(i*3);
    setup(); assert(!boot_app_valid()); hello(); assert(!erases&&!programs);
    begin(image,sizeof(image)); assert(!boot_app_valid());
    nonce(); command(BOOT_RUN,4); assert(r.status==FD_STATE && !context.run_requested);
    nonce(); command(BOOT_COMMIT,4); assert(r.status==FD_STATE);
    write_image(image,sizeof(image)); commit(); assert(boot_app_valid());
    assert(!memcmp(flash+0x4000,image,sizeof(image)) && flash[0x4000+sizeof(image)]==255);
    nonce(); command(BOOT_RUN,4); assert(r.status==FD_OK && context.run_requested);
    assert(rd32(flash+0x1f01c)==BOOT_META_COMMIT); boot_untouched(); ++cases;
    flash[0x4000+100]^=1; assert(!boot_app_valid());
    boot_core_init(&context); hello(); nonce(); command(BOOT_RUN,4); assert(r.status==FD_STATE);
    ++cases;
}

static void rejected(void) {
    uint8_t image[256]={0}; setup();
    nonce(); command(BOOT_BEGIN,16); assert(r.status==FD_STATE && !erases);
    hello();
    for(size_t i=0;i<4;i++) {
        nonce(); fd_put32(q.payload+4,BOOT_BOARD_ID); fd_put32(q.payload+8,16);
        if(i==0) fd_put32(q.payload+4,0); if(i==1) fd_put32(q.payload+8,7);
        if(i==2) fd_put32(q.payload+8,BOOT_APP_CAPACITY+1); if(i==3) q.payload[0]^=1;
        command(BOOT_BEGIN,16); assert(r.status!=FD_OK && !erases); ++cases;
    }
    begin(image,sizeof(image)); unsigned count=erases;
    nonce(); fd_put32(q.payload+4,BOOT_BOARD_ID); fd_put32(q.payload+8,256);
    command(BOOT_BEGIN,16); assert(r.status==FD_STATE && erases==count);
    nonce(); fd_put32(q.payload+4,2); memset(q.payload+8,0,10);
    command(BOOT_WRITE,18); assert(r.status!=FD_OK && !programs);
    nonce(); fd_put32(q.payload+4,0); command(BOOT_WRITE,9); assert(r.status!=FD_OK && !programs);
    write_image(image,sizeof(image));
    nonce(); fd_put32(q.payload+4,0); command(BOOT_WRITE,10); assert(r.status!=FD_OK);
    flash[0x4000]^=1; nonce(); command(BOOT_COMMIT,4); assert(r.status!=FD_OK && !boot_app_valid());
    ++cases;
    setup(); hello(); begin(image,sizeof(image)); fail_program=true;
    nonce(); fd_put32(q.payload+4,0); command(BOOT_WRITE,10);
    assert(r.status!=FD_OK && !context.session && !boot_app_valid()); ++cases;
    setup(); install(image,sizeof(image)); fail_read=true; assert(!boot_app_valid()); ++cases;
}

static void powerfail(void) {
    uint8_t old[24], fresh[505], baseline[sizeof(flash)];
    memset(old,0xa2,sizeof(old)); for(size_t i=0;i<sizeof(fresh);i++) fresh[i]=(uint8_t)i;
    setup(); install(old,sizeof(old)); memcpy(baseline,flash,sizeof(flash));
    operations=0; install(fresh,sizeof(fresh)); unsigned limit=operations;
    for(unsigned checkpoint=1;checkpoint<=limit;checkpoint++) {
        memcpy(flash,baseline,sizeof(flash)); boot_core_init(&context);
        operations=0; cut_after=checkpoint;
        if(setjmp(power_cut)==0) install(fresh,sizeof(fresh));
        cut_after=0; boot_core_init(&context);
        boot_untouched();
        if(boot_app_valid()) {
            uint32_t size=rd32(flash+0x1f008);
            assert((size==sizeof(old)&&!memcmp(flash+0x4000,old,sizeof(old))) ||
                   (size==sizeof(fresh)&&!memcmp(flash+0x4000,fresh,sizeof(fresh))));
        }
        // Every simulated cut can recover through CONTROL, without modifying boot.
        install(fresh,sizeof(fresh)); assert(boot_app_valid()); boot_untouched();
        ++cases;
    }
    printf("Power interruption checkpoints: %u\n",limit);
}

static void boundaries(void) {
    uint8_t *image=malloc(BOOT_APP_CAPACITY); assert(image);
    for(uint32_t i=0;i<BOOT_APP_CAPACITY;i++) image[i]=(uint8_t)(i*7);
    const size_t sizes[]={8,9,247,248,249,4095,4096,4097,BOOT_APP_CAPACITY-1,BOOT_APP_CAPACITY};
    for(size_t i=0;i<sizeof(sizes)/sizeof(sizes[0]);i++) {
        setup(); install(image,sizes[i]); assert(boot_app_valid());
        assert(!memcmp(flash+0x4000,image,sizes[i])); boot_untouched(); ++cases;
    }
    free(image);
}

static void parser_integrity(void) {
    setup(); fd_parser_t p; fd_parser_init(&p); fd_frame_t out;
    memcpy(q.payload,"FDUP",4); fd_put32(q.payload+4,0x12345678);
    q.kind=q.status=0; q.command=BOOT_HELLO; q.length=8;
    uint8_t data[FD_MAX_FRAME]; size_t length=fd_encode(&q,data);
    data[length-1]^=0x80;
    for(size_t i=0;i<length;i++) assert(!fd_parser_feed(&p,data[i],(uint32_t)i,&out));
    assert(!context.session && !erases); ++cases;
}

int main(void) {
    basic(); rejected(); powerfail(); boundaries(); parser_integrity();
    printf("CONTROL boot core: %u cases passed\n",cases); return 0;
}
