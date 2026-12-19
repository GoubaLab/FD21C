#include "core.h"
#include "platform.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Host-only wire adapter. Parser, commands, metadata and CRC are production C. */
static uint8_t flash[131072], original_boot[16384], expected[BOOT_APP_CAPACITY];
static size_t expected_length;
static size_t offset(uint32_t address, size_t length)
{
    assert(address >= BOOT_APP_ADDRESS && address <= 0x08020000u);
    assert(length <= 0x08020000u-address);
    return address-0x08000000u;
}
bool boot_read(uint32_t address, uint8_t *out, size_t length)
{
    memcpy(out,flash+offset(address,length),length); return true;
}
bool boot_erase(uint32_t address, size_t length)
{
    assert(!(address%BOOT_PAGE_SIZE) && !(length%BOOT_PAGE_SIZE));
    memset(flash+offset(address,length),0xff,length); return true;
}
bool boot_program(uint32_t address, const uint8_t *data, size_t length)
{
    assert(!(address&1) && !(length&1));
    size_t start=offset(address,length);
    for(size_t i=0;i<length;i++) {
        assert((flash[start+i]&data[i])==data[i]);
        flash[start+i]=data[i];
    }
    return true;
}
static size_t load(const char *path, uint8_t *out, size_t capacity)
{
    FILE *file=fopen(path,"rb"); assert(file);
    size_t length=fread(out,1,capacity,file);
    assert(!ferror(file) && fgetc(file)==EOF);
    assert(fclose(file)==0); return length;
}
int main(int argc, char **argv)
{
    memset(flash,0xff,sizeof(flash));
    if(argc==3 && !strcmp(argv[1],"--inspect-install")) {
        load(argv[2],flash,sizeof(flash));
        puts(boot_app_valid()?"valid":"invalid"); return 0;
    }
    assert(argc==2 || argc==3);
    expected_length=load(argv[1],expected,sizeof(expected));
    assert(expected_length>=8);
    if(argc==3) load(argv[2],flash,sizeof(flash));
    memcpy(original_boot,flash,sizeof(original_boot));
    boot_context_t ctx; fd_parser_t parser; fd_frame_t q,r;
    boot_core_init(&ctx); fd_parser_init(&parser);
    uint32_t clock=0; unsigned frames=0; bool run=false;
    int ch;
    while((ch=getchar())!=EOF) {
        if(!fd_parser_feed(&parser,(uint8_t)ch,++clock,&q)) continue;
        boot_dispatch(&ctx,&q,&r); ++frames;
        if(ctx.run_requested) { assert(boot_app_valid()); run=true; }
        uint8_t output[FD_MAX_FRAME]; size_t length=fd_encode(&r,output);
        assert(fwrite(output,1,length,stdout)==length && fflush(stdout)==0);
    }
    assert(!ferror(stdin) && run && boot_app_valid());
    assert(!memcmp(original_boot,flash,sizeof(original_boot)));
    assert(!memcmp(expected,flash+16384,expected_length));
    fprintf(stderr,"CONTROL JS/C bridge: %u frames, %zu bytes verified; boot preserved\n",frames,expected_length);
    return 0;
}
