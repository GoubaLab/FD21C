/* Focused sanitizer regression for untrusted framing and UART backpressure.
 * Link the production runtime/app/MAXUSB/core and the unified hardware model. */
#include "protocol.h"
#include "board.h"
#include "unified_runtime.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

void unified_bridge_init(void);
size_t unified_bridge_io(unsigned,const uint8_t *,size_t,uint8_t *,size_t);
void unified_bridge_service(void);
void unified_bridge_advance(unsigned);
void unified_bridge_accept_tx(int);
void unified_bridge_hold_tx(int);
void unified_bridge_queue(unsigned,const uint8_t *,size_t);
size_t unified_bridge_drain(unsigned,uint8_t *,size_t);
unsigned unified_bridge_tx_used(void);
unsigned unified_bridge_mode(void);
unsigned unified_bridge_baud(void);
unsigned unified_bridge_led_writes(void);
unsigned bridge_attached(void);

static unsigned checks;
#define CHECK(x) do { ++checks; assert(x); } while (0)
static uint8_t output[32768];
static size_t io(const uint8_t *p,size_t n) { return unified_bridge_io(115200,p,n,output,sizeof(output)); }
static size_t native(uint8_t cmd,const uint8_t *payload,uint16_t length) {
    fd_frame_t f={0}; f.command=cmd; f.sequence=7; f.length=length;
    if (length) memcpy(f.payload,payload,length);
    uint8_t wire[FD_MAX_FRAME]; size_t n=fd_encode(&f,wire); return io(wire,n);
}
static void boot(void) {
    unified_bridge_init(); CHECK(io(NULL,0)==26); CHECK(unified_bridge_baud()==115200);
}
static void old_monitor(void) {
    const uint8_t hello[]={0,0xb1,0,0};
    CHECK(io(hello,sizeof(hello))==4); CHECK(unified_bridge_mode()==FD_MODE_LEGACY);
}
static void large_legacy_payload_does_not_select_native(void) {
    boot(); old_monitor();
    fd_frame_t info={0}; info.command=FD_INFO; info.sequence=44;
    uint8_t nested[FD_MAX_FRAME], payload[128];
    size_t nested_length=fd_encode(&info,nested);
    memset(payload,0x80,sizeof(payload)); memcpy(payload+30,nested,nested_length);
    /* Deliberate 65535-byte rejected SPI frame. It spans >5 seconds but
     * continually arrives, so payload bytes may not be treated as handshakes. */
    const uint8_t header[]={0x40,0,0xff,0xff}; CHECK(io(header,4)==0);
    size_t remaining=65535, replies=0;
    while (remaining) {
        size_t n=remaining>sizeof(payload)?sizeof(payload):remaining;
        unified_bridge_advance(20); replies+=io(payload,n); remaining-=n;
        CHECK(unified_bridge_mode()==FD_MODE_LEGACY);
        CHECK(unified_bridge_baud()==115200); CHECK(!bridge_attached());
    }
    CHECK(replies==4); CHECK(output[1]==0x7e);
    CHECK(native(FD_INFO,NULL,0)==48); CHECK(unified_bridge_mode()==FD_MODE_NATIVE);
}
static void malformed_native_payload_does_not_execute_nested_info(void) {
    boot();
    fd_frame_t info={0}; info.command=FD_INFO;
    uint8_t nested[FD_MAX_FRAME]; size_t n=fd_encode(&info,nested);
    /* A complete non-identification request is consumed in AUTO as one unit. */
    CHECK(native(FD_PING,nested,(uint16_t)n)==0);
    CHECK(unified_bridge_mode()==FD_MODE_AUTO);
    CHECK(native(FD_INFO,NULL,0)==48); CHECK(unified_bridge_mode()==FD_MODE_NATIVE);
}
static void continuous_native_oversize_cannot_reframe_payload(void) {
    boot(); CHECK(native(FD_INFO,NULL,0)==48);
    const uint8_t open[]={1,2,3,4,0,0xc2,1,0};
    CHECK(native(0x31,open,8)==20); CHECK(native(0x32,open,4)==16);
    const uint8_t connection[]={64,1}; CHECK(native(FD_CONNECT,connection,2)==12);
    CHECK(bridge_attached());
    fd_frame_t info={0}; info.command=FD_INFO;
    uint8_t nested[FD_MAX_FRAME], payload[128];
    size_t n=fd_encode(&info,nested);
    memset(payload,0x80,sizeof(payload)); memcpy(payload+16,nested,n);
    payload[60]=0; payload[61]=0xb1; payload[62]=payload[63]=0;
    const uint8_t header[]={0x46,0x44,1,0,8,0,FD_PING,0,0xff,0xff};
    CHECK(io(header,sizeof(header))==0);
    size_t remaining=65537, replies=0;
    while (remaining) {
        size_t take=remaining>sizeof(payload)?sizeof(payload):remaining;
        unified_bridge_advance(20); replies+=io(payload,take); remaining-=take;
        CHECK(unified_bridge_mode()!=FD_MODE_LEGACY);
    }
    CHECK(replies==0); CHECK(!bridge_attached());
    CHECK(native(FD_INFO,NULL,0)==48);
}
static void identification_does_not_grant_mutation_rights(void) {
    boot(); CHECK(native(FD_INFO,NULL,0)==48);
    unsigned writes=unified_bridge_led_writes();
    const uint8_t leds=3, connection[]={64,1};
    CHECK(native(FD_LEDS,&leds,1)==12); CHECK(output[7]==FD_STATE);
    CHECK(unified_bridge_led_writes()==writes);
    CHECK(native(FD_CONNECT,connection,2)==12); CHECK(output[7]==FD_STATE);
    CHECK(!bridge_attached());
    const uint8_t broken[]={0x46,0x58}; CHECK(io(broken,2)==0);
    unified_runtime_init();
    CHECK(io(NULL,0)==26); CHECK(native(FD_INFO,NULL,0)==48);
}
static void blocked_reply_is_not_dispatched_twice(void) {
    boot(); CHECK(native(FD_INFO,NULL,0)==48);
    const uint8_t open[]={1,2,3,4,0,0xc2,1,0}; /* 115200 */
    CHECK(native(0x31,open,8)==20);
    CHECK(native(0x32,open,4)==16);
    unsigned writes=unified_bridge_led_writes();
    const uint8_t leds=3;
    unified_bridge_accept_tx(0);
    CHECK(native(FD_LEDS,&leds,1)==0);
    CHECK(unified_bridge_led_writes()==writes+1);
    for (unsigned i=0;i<20;++i) { unified_bridge_service(); CHECK(unified_bridge_led_writes()==writes+1); }
    unified_bridge_accept_tx(1);
    CHECK(io(NULL,0)==12); CHECK(unified_bridge_led_writes()==writes+1);
}
/* Unlike unified_bridge_io(), these tests call service once per work budget.
 * They catch a response deferred to another loop/WFI without measuring host
 * wall-clock time or pretending to measure a physical UART. */
static size_t queue_native(unsigned baud,uint8_t cmd,const uint8_t *payload,uint16_t length) {
    fd_frame_t f={0}; f.command=cmd; f.sequence=29; f.length=length;
    if (length) memcpy(f.payload,payload,length);
    uint8_t wire[FD_MAX_FRAME]; size_t n=fd_encode(&f,wire);
    unified_bridge_queue(baud,wire,n);
    return n;
}
static void reply_is_enqueued_in_final_read_service(void) {
    boot();
    uint32_t started=board_millis();
    CHECK(queue_native(115200,FD_INFO,NULL,0)==12);
    unified_bridge_service();
    CHECK(unified_bridge_tx_used()==48);
    CHECK(unified_bridge_drain(115200,output,sizeof(output))==48);
    CHECK(output[7]==FD_OK);
    const uint16_t lengths[]={0,1,116,117,256};
    uint8_t payload[FD_MAX_PAYLOAD];
    for (unsigned i=0;i<sizeof(payload);++i) payload[i]=(uint8_t)(i*19u);
    for (unsigned i=0;i<sizeof(lengths)/sizeof(lengths[0]);++i) {
        size_t n=queue_native(115200,FD_PING,payload,lengths[i]);
        unsigned calls=(unsigned)((n+127u)/128u);
        for (unsigned j=0;j<calls;++j) {
            CHECK(unified_bridge_tx_used()==0);
            unified_bridge_service();
        }
        CHECK(unified_bridge_tx_used()==n);
        CHECK(unified_bridge_drain(115200,output,sizeof(output))==n);
        CHECK(memcmp(output+10,payload,lengths[i])==0);
        CHECK(fd_crc16(output+2,lengths[i]+8u)==fd_get16(output+10+lengths[i]));
        CHECK(board_millis()==started);
    }
}
static void legacy_reply_is_enqueued_in_same_service(void) {
    boot();
    const uint8_t hello[]={0,0xb1,0,0};
    unified_bridge_queue(115200,hello,sizeof(hello));
    unified_bridge_service();
    CHECK(unified_bridge_tx_used()==4);
    CHECK(unified_bridge_drain(115200,output,sizeof(output))==4);
    CHECK(memcmp(output,hello,4)==0);
    const uint8_t echo[]={0,0x81,4,0,0x46,0x44,0x80,0x80};
    unified_bridge_queue(115200,echo,sizeof(echo));
    unified_bridge_service();
    CHECK(unified_bridge_tx_used()==sizeof(echo));
    CHECK(unified_bridge_drain(115200,output,sizeof(output))==sizeof(echo));
    CHECK(memcmp(output,echo,sizeof(echo))==0);
}
static void immediate_enqueue_keeps_baud_barriers(void) {
    const uint32_t bauds[]={921600u,1500000u,2000000u};
    for (unsigned i=0;i<sizeof(bauds)/sizeof(bauds[0]);++i) {
        boot(); CHECK(native(FD_INFO,NULL,0)==48);
        uint8_t open[8]; fd_put32(open,0x12345678u); fd_put32(open+4,bauds[i]);
        queue_native(115200,FD_LINK_OPEN,open,sizeof(open));
        unified_bridge_service();
        CHECK(unified_bridge_tx_used()==20);
        CHECK(unified_bridge_baud()==115200);
        for (unsigned j=0;j<3;++j) {
            unified_bridge_service();
            CHECK(unified_bridge_tx_used()==20);
            CHECK(unified_bridge_baud()==115200);
        }
        CHECK(unified_bridge_drain(115200,output,sizeof(output))==20);
        CHECK(output[7]==FD_OK && memcmp(output+10,open,8)==0);
        unified_bridge_service(); CHECK(unified_bridge_baud()==bauds[i]);
        queue_native(bauds[i],FD_LINK_CONFIRM,open,4);
        unified_bridge_service();
        CHECK(unified_bridge_tx_used()==16);
        CHECK(unified_bridge_mode()==FD_MODE_NATIVE);
        CHECK(unified_bridge_drain(bauds[i],output,sizeof(output))==16);
        CHECK(output[7]==FD_OK);
        const uint8_t connect[]={64,1};
        queue_native(bauds[i],FD_CONNECT,connect,2);
        unified_bridge_service();
        CHECK(bridge_attached()); CHECK(unified_bridge_tx_used()==12);
        CHECK(unified_bridge_drain(bauds[i],output,sizeof(output))==12);
        queue_native(bauds[i],FD_LINK_RELEASE,open,4);
        unified_bridge_service();
        CHECK(!bridge_attached()); CHECK(unified_bridge_tx_used()==16);
        CHECK(unified_bridge_baud()==bauds[i]);
        unified_bridge_service(); CHECK(unified_bridge_baud()==bauds[i]);
        CHECK(unified_bridge_drain(bauds[i],output,sizeof(output))==16);
        CHECK(output[7]==FD_OK);
        unified_bridge_service(); CHECK(unified_bridge_baud()==115200);
        CHECK(unified_bridge_mode()==FD_MODE_AUTO);
    }
}
static void immediate_enqueue_backpressure_preserves_exactly_once(void) {
    boot(); CHECK(native(FD_INFO,NULL,0)==48);
    const uint8_t open[]={1,2,3,4,0,0xc2,1,0};
    CHECK(native(FD_LINK_OPEN,open,8)==20); CHECK(native(FD_LINK_CONFIRM,open,4)==16);
    unsigned writes=unified_bridge_led_writes(); const uint8_t leds=3;
    unified_bridge_accept_tx(0);
    queue_native(115200,FD_LEDS,&leds,1);
    unified_bridge_service();
    CHECK(unified_bridge_tx_used()==0); CHECK(unified_bridge_led_writes()==writes+1);
    unified_bridge_service();
    CHECK(unified_bridge_tx_used()==0); CHECK(unified_bridge_led_writes()==writes+1);
    unified_bridge_accept_tx(1);
    unified_bridge_service();
    CHECK(unified_bridge_tx_used()==12); CHECK(unified_bridge_led_writes()==writes+1);
    CHECK(unified_bridge_drain(115200,output,sizeof(output))==12);
    CHECK(output[7]==FD_OK);
    unified_bridge_service();
    CHECK(unified_bridge_tx_used()==0); CHECK(unified_bridge_led_writes()==writes+1);
}
/* A rate-change deadline covers both software backpressure and the UART
 * drain barrier. Expired OPEN/RELEASE ACKs must not resurrect a stale session. */
static void blocked_open_ack_obeys_transition_deadline(void) {
    const uint32_t bauds[]={115200u,921600u,1500000u,2000000u};
    for (unsigned i=0;i<sizeof(bauds)/sizeof(bauds[0]);++i) {
        boot(); CHECK(native(FD_INFO,NULL,0)==48);
        uint8_t open[8]; fd_put32(open,0x12345678u); fd_put32(open+4,bauds[i]);
        unified_bridge_accept_tx(0);
        queue_native(115200,FD_LINK_OPEN,open,8); unified_bridge_service();
        CHECK(unified_bridge_mode()==FD_MODE_CONFIRM);
        CHECK(unified_bridge_tx_used()==0);
        unified_bridge_advance(1999);
        CHECK(unified_bridge_mode()==FD_MODE_CONFIRM);
        unified_bridge_accept_tx(1);
        unified_bridge_advance(1);
        CHECK(unified_bridge_mode()==FD_MODE_AUTO);
        CHECK(unified_bridge_baud()==115200);
        CHECK(unified_bridge_tx_used()==0); /* No expired OPEN acknowledgement. */
        CHECK(io(NULL,0)==26);
        CHECK(native(FD_INFO,NULL,0)==48);
        CHECK(native(FD_LINK_CONFIRM,open,4)==12); CHECK(output[7]==FD_STATE);
        const uint8_t connect[]={64,1};
        CHECK(native(FD_CONNECT,connect,2)==12); CHECK(output[7]==FD_STATE);
        CHECK(!bridge_attached());
    }
}
static void blocked_release_ack_obeys_transition_deadline(void) {
    boot(); CHECK(native(FD_INFO,NULL,0)==48);
    const uint8_t open[]={1,2,3,4,0,0xc2,1,0};
    CHECK(native(FD_LINK_OPEN,open,8)==20); CHECK(native(FD_LINK_CONFIRM,open,4)==16);
    const uint8_t connect[]={64,1}; CHECK(native(FD_CONNECT,connect,2)==12);
    CHECK(bridge_attached());
    unified_bridge_accept_tx(0);
    queue_native(115200,FD_LINK_RELEASE,open,4); unified_bridge_service();
    CHECK(!bridge_attached()); CHECK(unified_bridge_tx_used()==0);
    unified_bridge_advance(1999); CHECK(unified_bridge_mode()==FD_MODE_NATIVE);
    unified_bridge_accept_tx(1); unified_bridge_advance(1);
    CHECK(unified_bridge_mode()==FD_MODE_AUTO); CHECK(unified_bridge_tx_used()==0);
    CHECK(io(NULL,0)==26); old_monitor();
}
static void expired_drained_open_ack_cannot_switch_baud(void) {
    boot(); CHECK(native(FD_INFO,NULL,0)==48);
    uint8_t open[8]; fd_put32(open,0x12345678u); fd_put32(open+4,2000000u);
    queue_native(115200,FD_LINK_OPEN,open,8); unified_bridge_service();
    CHECK(unified_bridge_tx_used()==20); CHECK(unified_bridge_mode()==FD_MODE_CONFIRM);
    unified_bridge_advance(1999);
    CHECK(unified_bridge_drain(115200,output,sizeof(output))==20);
    /* TX just became idle, but the OPEN deadline has elapsed on this wake. */
    unified_bridge_advance(1);
    CHECK(unified_bridge_mode()==FD_MODE_AUTO); CHECK(unified_bridge_baud()==115200);
    CHECK(io(NULL,0)==26);
}
static void permanent_tx_backpressure_detaches_without_repeating_mutation(void) {
    boot(); CHECK(native(FD_INFO,NULL,0)==48);
    const uint8_t open[]={1,2,3,4,0,0xc2,1,0};
    CHECK(native(FD_LINK_OPEN,open,8)==20); CHECK(native(FD_LINK_CONFIRM,open,4)==16);
    const uint8_t connect[]={64,1}; CHECK(native(FD_CONNECT,connect,2)==12);
    CHECK(bridge_attached());
    unsigned writes=unified_bridge_led_writes(); const uint8_t leds=3;
    unified_bridge_accept_tx(0); unified_bridge_hold_tx(1);
    CHECK(native(FD_LEDS,&leds,1)==0);
    CHECK(unified_bridge_led_writes()==writes+1);
    unified_bridge_advance(4999); CHECK(bridge_attached());
    unified_bridge_advance(1); CHECK(!bridge_attached());
    CHECK(unified_bridge_mode()==FD_MODE_AUTO);
    for (unsigned i=0;i<4;++i) {
        unified_bridge_advance(2000); CHECK(!bridge_attached());
        CHECK(unified_bridge_led_writes()==writes+1);
    }
    unified_bridge_accept_tx(1); unified_bridge_hold_tx(0);
    CHECK(io(NULL,0)==26); old_monitor();
    CHECK(unified_bridge_led_writes()==writes+1);
}
int main(void) {
    large_legacy_payload_does_not_select_native();
    malformed_native_payload_does_not_execute_nested_info();
    continuous_native_oversize_cannot_reframe_payload();
    identification_does_not_grant_mutation_rights();
    blocked_reply_is_not_dispatched_twice();
    reply_is_enqueued_in_final_read_service();
    legacy_reply_is_enqueued_in_same_service();
    immediate_enqueue_keeps_baud_barriers();
    immediate_enqueue_backpressure_preserves_exactly_once();
    blocked_open_ack_obeys_transition_deadline();
    blocked_release_ack_obeys_transition_deadline();
    expired_drained_open_ack_cannot_switch_baud();
    permanent_tx_backpressure_detaches_without_repeating_mutation();
    printf("Unified production runtime: %u checks passed (UART/USB hardware modeled)\n",checks);
    return 0;
}
