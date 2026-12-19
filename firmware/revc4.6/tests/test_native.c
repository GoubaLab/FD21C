#include "app.h"
#include "usb_core.h"
#include "usb_hw.h"
#include "mock_hardware.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static unsigned checks;
#define CHECK(x) do { ++checks; if (!(x)) { fprintf(stderr,"FAIL %s:%d: %s\n",__FILE__,__LINE__,#x); return 1; } } while(0)
static void start(void) {
    mock_reset(); usb_core_init(); usb_core_poll(true,true,true);
    assert(usb_core_connect(64,1)==FD_OK);
}
static uint16_t setup_id(const uint8_t setup[8]) {
    mock_setup(setup); usb_event_t e;
    assert(usb_core_get_event(&e) && e.type==USB_EV_SETUP);
    return e.control_id;
}
static void drain(void) { usb_event_t e; while(usb_core_get_event(&e)) {} }
static int test_protocol(void) {
    CHECK(fd_crc16((const uint8_t *)"123456789",9)==0x29b1);
    fd_parser_t parser; fd_parser_init(&parser);
    fd_frame_t in={.kind=0,.command=FD_PING,.sequence=0x1234,.length=256},out;
    for (unsigned i=0;i<256;++i) in.payload[i]=(uint8_t)i;
    uint8_t encoded[FD_MAX_FRAME]; size_t n=fd_encode(&in,encoded);
    CHECK(n==268);
    for(size_t i=0;i<n;++i) CHECK(fd_parser_feed(&parser,encoded[i],(uint32_t)i/5,&out)==(i==n-1));
    CHECK(out.sequence==0x1234 && out.length==256 && memcmp(out.payload,in.payload,256)==0);
    encoded[n-1]^=0x01;
    for(size_t i=0;i<n;++i) CHECK(!fd_parser_feed(&parser,encoded[i],100,&out));
    CHECK(parser.errors>0);
    encoded[n-1]^=0x01;
    bool got=false; for(size_t i=0;i<n;++i) got|=fd_parser_feed(&parser,encoded[i],101,&out);
    CHECK(got);
    for(size_t i=0;i<6;++i) CHECK(!fd_parser_feed(&parser,encoded[i],200,&out));
    CHECK(!fd_parser_feed(&parser,0,301,&out));
    got=false; for(size_t i=0;i<n;++i) got|=fd_parser_feed(&parser,encoded[i],302,&out);
    CHECK(got);
    /* Bad declared lengths must not hold a valid following frame hostage. */
    const uint8_t bad[]={0x46,0x44,1,0,0,0,1,0,0xff,0xff};
    for(size_t i=0;i<sizeof(bad);++i) CHECK(!fd_parser_feed(&parser,bad[i],400,&out));
    got=false; for(size_t i=0;i<n;++i) got|=fd_parser_feed(&parser,encoded[i],401,&out);
    CHECK(got);
    /* Random noise under sanitizers: parser never reads outside its frame buffer. */
    uint32_t rng=31;
    for(unsigned i=0;i<100000;++i) { rng=rng*1664525u+1013904223u; (void)fd_parser_feed(&parser,(uint8_t)(rng>>24),i+1000,&out); }
    return 0;
}
static int test_control(void) {
    start(); usb_event_t e; usb_snapshot_t s;
    uint8_t get_desc[]={0x80,6,0,1,0,0,128,0};
    uint16_t id=setup_id(get_desc); uint8_t data[64]; memset(data,0x5a,sizeof(data));
    CHECK(usb_core_write(0,0,id,data,64)==FD_OK);
    CHECK(usb_core_write(0,1,id,data,2)==FD_BUSY);
    mock_in_complete(0);
    CHECK(usb_core_get_event(&e) && e.type==USB_EV_IN_COMPLETE && e.control_id==id);
    CHECK(!mock_hw.rx_armed[0]);
    CHECK(usb_core_write(0,1,id,0,0)==FD_OK); /* short reply=64, ZLP terminates 128-byte request */
    mock_in_complete(0); CHECK(mock_hw.rx_armed[0]); drain();
    mock_out(0,0,0); CHECK(!usb_core_get_event(&e));
    uint8_t set_address[]={0,5,42,0,0,0,0,0};
    id=setup_id(set_address);
    CHECK(mock_hw.address==0);
    CHECK(usb_core_write(0,1,id,0,0)==FD_OK && mock_hw.address==0);
    mock_in_complete(0); CHECK(mock_hw.address==42); drain();
    CHECK(usb_core_set_address(42,false)==FD_OK);
    usb_core_snapshot(&s); CHECK(s.address==42);
    uint8_t control_out[]={0x40,0x71,0,0,0,0,70,0};
    id=setup_id(control_out); CHECK(mock_hw.rx_armed[0]);
    mock_out(0,data,64); CHECK(!mock_hw.rx_armed[0]);
    CHECK(usb_core_get_event(&e) && e.type==USB_EV_OUT && e.length==64 && e.control_id==id);
    CHECK(mock_hw.rx_armed[0]);
    mock_out(0,data,6);
    CHECK(usb_core_write(0,1,id,0,0)==FD_STATE); /* don't ACK before delivering OUT bytes */
    CHECK(usb_core_get_event(&e) && e.length==6);
    CHECK(!mock_hw.rx_armed[0]);
    CHECK(usb_core_write(0,1,id,0,0)==FD_OK); mock_in_complete(0); drain();
    uint16_t old=setup_id(get_desc);
    CHECK(usb_core_write(0,0,old,data,64)==FD_OK);
    id=setup_id(set_address);
    CHECK(id!=old && usb_core_write(0,1,old,0,0)==FD_STATE);
    CHECK(usb_core_stall(0,old)==FD_STATE);
    CHECK(usb_core_stall(0,id)==FD_OK && mock_hw.halted[0] && mock_hw.halted[8]);
    id=setup_id(get_desc); CHECK(!mock_hw.halted[0] && !mock_hw.halted[8]);
    CHECK(usb_core_write(0,1,id,data,8)==FD_OK);
    usb_core_bus_reset(); CHECK(mock_hw.address==0);
    CHECK(usb_core_get_event(&e) && e.type==USB_EV_RESET);
    CHECK(!usb_core_get_event(&e));
    CHECK(usb_core_write(0,1,id,0,0)==FD_STATE);
    return 0;
}
static int test_endpoints(void) {
    start(); usb_event_t e; usb_snapshot_t s;
    uint8_t config[]={1,4,0x81,2,64,0,1,2,64,0,0x82,3,8,0,2,3,8,0};
    CHECK(usb_core_configure(config,sizeof(config))==FD_OK);
    uint8_t data[64]; memset(data,0x33,64);
    CHECK(usb_core_write(1,0,0,data,64)==FD_OK);
    CHECK(usb_core_write(1,0,0,data,1)==FD_BUSY);
    CHECK(usb_core_write(2,0,0,data,9)==FD_INVALID);
    CHECK(usb_core_write(2,0,0,data,8)==FD_OK);
    mock_out(1,data,64); CHECK(!mock_hw.rx_armed[1]);
    usb_core_snapshot(&s); CHECK(s.out_ready==2 && s.tx_busy==6 && s.configuration==1);
    CHECK(usb_core_get_event(&e) && e.type==USB_EV_OUT && e.length==64 && e.control_id==0);
    CHECK(mock_hw.rx_armed[1]);
    CHECK(usb_core_stall(0x81,0)==FD_OK);
    CHECK(usb_core_write(1,0,0,data,1)==FD_STATE);
    CHECK(usb_core_clear_halt(0x81)==FD_OK && !mock_hw.halted[9]);
    CHECK(usb_core_write(1,0,0,0,0)==FD_OK); mock_in_complete(1);
    CHECK(usb_core_get_event(&e) && e.type==USB_EV_IN_COMPLETE && e.ep==1);
    const uint8_t invalid[]={2,2,0x81,2,64,0,0x81,2,64,0};
    CHECK(usb_core_configure(invalid,sizeof(invalid))==FD_INVALID);
    usb_core_snapshot(&s); CHECK(s.configuration==1 && (s.tx_busy&4));
    const uint8_t iso[]={2,1,0x83,1,64,0};
    CHECK(usb_core_configure(iso,sizeof(iso))==FD_UNSUPPORTED);
    usb_core_suspend(true); CHECK(usb_core_write(1,0,0,data,1)==FD_BUSY);
    usb_core_suspend(false); drain();
    for(unsigned i=0;i<USB_EVENT_CAPACITY+1;++i) {
        CHECK(usb_core_write(1,0,0,data,1)==FD_OK); mock_in_complete(1);
    }
    usb_core_snapshot(&s); CHECK((s.flags&128) && !(s.flags&2) && s.overflows==1);
    CHECK(usb_core_get_event(&e) && e.type==USB_EV_ERROR && e.data[0]==1);
    CHECK(usb_core_connect(64,1)==FD_OK && mock_hw.attached);
    usb_core_poll(false,true,true); CHECK(!mock_hw.attached);
    CHECK(usb_core_get_event(&e) && e.type==USB_EV_VBUS && e.data[0]==0);
    usb_core_poll(true,true,true); CHECK(mock_hw.attached);
    usb_core_poll(true,false,true); CHECK(!mock_hw.attached);
    usb_core_poll(true,true,true); CHECK(mock_hw.attached);
    usb_core_disconnect(); usb_core_poll(true,true,true); CHECK(!mock_hw.attached);
    usb_core_poll(true,true,false); CHECK(usb_core_connect(64,1)==FD_CLOCK);
    return 0;
}
static int test_dispatch(void) {
    start(); fd_frame_t q={.command=FD_INFO},r;
    fd_dispatch(&q,&r,0); CHECK(r.status==FD_OK && r.length==36 && !memcmp(r.payload,"FD21",4));
    CHECK(fd_get16(r.payload+16)==128 && fd_get16(r.payload+18)==32);
    q.command=FD_STATE_CMD; fd_dispatch(&q,&r,7); CHECK(r.length==24 && r.payload[8]==7);
    q.command=FD_EP_WRITE; q.length=3; fd_dispatch(&q,&r,0); CHECK(r.status==FD_INVALID);
    q.command=0xff; q.length=0; fd_dispatch(&q,&r,0); CHECK(r.status==FD_UNSUPPORTED);
    q.command=FD_LEDS; q.length=1; q.payload[0]=3; fd_dispatch(&q,&r,0); CHECK(mock_hw.leds==3);
    mock_hw.sleeping=true; fd_dispatch(&q,&r,0); CHECK(mock_hw.leds==0);
    q.command=FD_UID; q.length=0; fd_dispatch(&q,&r,0);
    CHECK(r.status==FD_OK && r.length==12 && r.payload[0]==4 && r.payload[11]==0x99);
    /* Every malformed command length fails without buffer over-read under ASan. */
    for(unsigned cmd=0;cmd<256;++cmd) for(unsigned len=0;len<=256;++len) {
        q.command=(uint8_t)cmd; q.length=(uint16_t)len; memset(q.payload,0xff,sizeof(q.payload));
        fd_dispatch(&q,&r,0); CHECK(r.length<=256);
    }
    return 0;
}
int test_core_review(void);
int test_proxy_core_review(void);
int test_legacy_core_review(void);
int main(void) {
    if(test_protocol() || test_control() || test_endpoints() || test_dispatch() || test_core_review() || test_proxy_core_review() || test_legacy_core_review()) return 1;
    printf("native firmware tests: %u checks passed\n",checks); return 0;
}
