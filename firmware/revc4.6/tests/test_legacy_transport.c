/* Standalone transport/parser test. MAXUSB is an explicit stub here; actual
 * legacy MAXUSB/core/old-client integration is tested by the other suite. */
#include "legacy_transport.h"
#include "legacy_maxusb.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static unsigned checks, resets, spi_calls;
static enum fd_status spi_result=FD_OK;
#define CHECK(x) do { ++checks; assert(x); } while (0)
void legacy_maxusb_reset(void) { ++resets; }
enum fd_status legacy_maxusb_spi(const uint8_t *tx,uint8_t *rx,size_t size)
{
    ++spi_calls;
    if (spi_result!=FD_OK) return spi_result;
    for (size_t i=0;i<size;++i) rx[i]=(uint8_t)(tx[i]^0x5au);
    return FD_OK;
}

static bool feed(legacy_parser_t *p, uint8_t app, uint8_t verb,
                 const uint8_t *bytes, unsigned size, legacy_frame_t *q)
{
    uint8_t h[]={app,verb,(uint8_t)size,(uint8_t)(size>>8)};
    bool done=false;
    for (unsigned i=0;i<4u;++i) {
        done=legacy_parser_feed(p,h[i],100,q);
        if (i<3u || size) CHECK(!done);
    }
    for (unsigned i=0;i<size;++i) {
        done=legacy_parser_feed(p,bytes[i],100,q);
        if (i+1u<size) CHECK(!done);
    }
    return done;
}

static void framing(void)
{
    legacy_parser_t p;
    legacy_frame_t q;
    uint8_t data[LEGACY_MAX_PAYLOAD];
    for (unsigned i=0;i<sizeof(data);++i) data[i]=(uint8_t)i;
    legacy_parser_init(&p);
    for (unsigned size=0;size<=LEGACY_MAX_PAYLOAD;++size) {
        CHECK(feed(&p,0,0x81,data,size,&q));
        CHECK(q.app==0 && q.verb==0x81 && q.length==size);
        CHECK(!q.invalid && !q.reset);
        CHECK(!memcmp(q.data,data,size));
    }
    /* An entire oversized payload, including apparent commands and reset
     * bytes, is drained and can never turn into a second command. */
    const uint8_t oversized[]={0x40,0,0xff,0xff};
    for (unsigned i=0;i<4;++i) CHECK(!legacy_parser_feed(&p,oversized[i],200,&q));
    for (unsigned i=0;i<65535u;++i) {
        bool done=legacy_parser_feed(&p,(i%7u)?0x80:0x40,200,&q);
        CHECK(done==(i==65534u));
    }
    CHECK(q.invalid && !q.reset && q.length==0 && p.errors==1);
    CHECK(feed(&p,0,0x81,data,7,&q));
    CHECK(q.length==7 && !q.invalid);
    /* 0x80 is reset only at frame boundaries, never inside an echo body. */
    memset(data,0x80,5);
    CHECK(feed(&p,0,0x81,data,5,&q));
    CHECK(!q.reset && q.length==5);
    for (unsigned i=0;i<5;++i)
        CHECK(legacy_parser_feed(&p,0x80,201,&q)==(i==4));
    CHECK(q.reset && !q.invalid);
}

static void timeout_quarantine(void)
{
    legacy_parser_t p;
    legacy_frame_t q;
    legacy_parser_init(&p);
    CHECK(!legacy_parser_feed(&p,0,0,&q));
    CHECK(!legacy_parser_feed(&p,0x81,0,&q));
    CHECK(!legacy_parser_feed(&p,0,1001,&q));
    CHECK(p.desynchronized && p.errors==1);
    const uint8_t false_command[]={0x40,0x10,0,0,0,0x81,0,0};
    for (unsigned i=0;i<sizeof(false_command);++i)
        CHECK(!legacy_parser_feed(&p,false_command[i],1002,&q));
    for (unsigned i=0;i<5;++i)
        CHECK(legacy_parser_feed(&p,0x80,1003,&q)==(i==4));
    CHECK(q.reset && !p.desynchronized);
    CHECK(feed(&p,0,0xb1,NULL,0,&q));
    CHECK(!q.reset && q.verb==0xb1);
    /* Exercise millis wrap, not signed comparison. */
    legacy_parser_init(&p);
    CHECK(!legacy_parser_feed(&p,0,0xfffffff0u,&q));
    CHECK(!legacy_parser_feed(&p,0x81,10u,&q));
    CHECK(!p.desynchronized);
}

static void monitor(void)
{
    legacy_transport_t t;
    legacy_frame_t q={0};
    uint8_t out[LEGACY_MAX_OUTPUT];
    size_t size;
    legacy_transport_init(&t);
    CHECK(!t.connected && !t.seen_request && !t.silent);
    CHECK(legacy_banner(out)==26u);
    CHECK(!memcmp(out,"\x00\x7f\x16\x00http://goodfet.sf.net/",26));
    q.verb=0xb1;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(t.connected && t.seen_request && size==4 && out[1]==0xb1);
    q.verb=0x81; q.length=LEGACY_MAX_PAYLOAD;
    for (unsigned i=0;i<q.length;++i) q.data[i]=(uint8_t)(i^0xa5);
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(size==LEGACY_MAX_PAYLOAD+4 && !memcmp(out+4,q.data,q.length));
    q.verb=0x02; q.length=2; q.data[0]=0xf0; q.data[1]=0x0f;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(size==5 && out[1]==2 && out[4]==0xfd);
    q.data[0]=0xf1;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(size==5 && out[4]==0x21);
    q.data[0]=0x56; q.data[1]=0;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(size==5 && out[4]==0);
    q.data[0]=0x57;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(size==5 && out[4]==0);
    q.data[0]=0; q.data[1]=0x20;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(size==4 && out[1]==LEGACY_NOK);
    for (unsigned verb=0;verb<256;++verb) {
        if (verb==2 || verb==0x80 || verb==0x81 || verb==0x82 ||
                verb==0xb0 || verb==0xb1 || verb==0xc2) continue;
        q.verb=(uint8_t)verb;
        CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
        CHECK(size==4 && out[1]==LEGACY_NOK);
    }
    const uint32_t bauds[]={115200,9600,19200,38400,57600,115200};
    q.verb=0x80; q.length=1;
    for (unsigned i=0;i<6;++i) {
        q.data[0]=(uint8_t)i;
        CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK && !size);
        CHECK(legacy_take_baud(&t)==bauds[i]);
        CHECK(legacy_take_baud(&t)==0);
    }
    q.data[0]=6;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(size==4 && out[1]==LEGACY_NOK && !legacy_take_baud(&t));
    q.verb=0xb0; q.data[0]=1;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK && size==0 && t.silent);
    q.verb=0x81;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK && size==0);
    q.verb=0xb0; q.data[0]=0;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK && size==5 && !t.silent);
    q.verb=0x82; q.data[0]=1;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK && size<=sizeof(out));
    unsigned frames=0;
    for (size_t i=0;i<size;) {
        CHECK(out[i]==0 && out[i+1]==0x82);
        size_t len=(size_t)out[i+2]+((size_t)out[i+3]<<8);
        i+=4+len; ++frames; CHECK(i<=size);
        if (!len) CHECK(i==size);
    }
    CHECK(frames==6);
    q.verb=0xc2; q.length=0;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(size==6 && out[4]==4 && out[5]==2);
}

static void retry_and_reset(void)
{
    legacy_transport_t t;
    legacy_frame_t q={.app=0x40,.verb=0,.length=2,.data={0x90,0}};
    legacy_frame_t original=q;
    uint8_t out[LEGACY_MAX_OUTPUT];
    size_t size=99;
    legacy_transport_init(&t);
    spi_result=FD_BUSY;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_BUSY && size==0);
    CHECK(!memcmp(&q,&original,sizeof(q)));
    spi_result=FD_OK;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK && size==6);
    CHECK(!memcmp(&q,&original,sizeof(q)) && out[4]==(0x90^0x5a));
    spi_result=FD_UNSUPPORTED;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(size==4 && out[0]==0x40 && out[1]==LEGACY_NOK);
    q.verb=0x10; q.length=0;
    unsigned before=resets;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(resets==before+1 && size==4 && out[1]==0x10);
    q.reset=true;
    CHECK(legacy_dispatch(&t,&q,out,&size)==FD_OK);
    CHECK(resets==before+2 && size==0 && !t.connected && !t.seen_request);
    CHECK(legacy_take_baud(&t)==LEGACY_DEFAULT_BAUD);
}

int main(void)
{
    framing(); timeout_quarantine(); monitor(); retry_and_reset();
    printf("GoodFET transport/parser: %u checks passed (MAXUSB stub isolated)\n",checks);
    return 0;
}
