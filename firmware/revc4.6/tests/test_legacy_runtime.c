/* Standalone main-loop test. UART/MAXUSB are explicit bounded stubs; the
 * production legacy runtime, parser and dispatch code are linked unchanged. */
#include "legacy_runtime.h"
#include "legacy_transport.h"
#include "legacy_maxusb.h"
#include "board.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static unsigned checks, reset_calls, spi_calls, spi_effects, poll_calls, baud_calls;
static uint32_t now, baud;
static bool accept_tx, tx_idle, configured, accept_baud;
static enum fd_status spi_result;
static uint8_t rx[70000], tx[100000];
static size_t rx_used, rx_pos, tx_used;
#define CHECK(x) do { ++checks; assert(x); } while (0)
uint32_t board_millis(void) { return now; }
bool board_control_configured(void) { return configured; }
bool board_uart_tx_idle(void) { return tx_idle; }
bool board_uart_read(uint8_t *byte)
{
    if (rx_pos==rx_used) return false;
    *byte=rx[rx_pos++];
    return true;
}
bool board_uart_write(const uint8_t *bytes,size_t length)
{
    if (!accept_tx) return false;
    CHECK(tx_used+length<=sizeof(tx));
    memcpy(tx+tx_used,bytes,length); tx_used+=length;
    return true;
}
bool board_uart_set_baud(uint32_t value)
{
    ++baud_calls;
    if (!accept_baud) return false;
    baud=value; return true;
}
void legacy_maxusb_reset(void) { ++reset_calls; }
void legacy_maxusb_poll(void) { ++poll_calls; }
enum fd_status legacy_maxusb_spi(const uint8_t *input,uint8_t *output,size_t length)
{
    ++spi_calls;
    if (spi_result!=FD_OK) return spi_result;
    ++spi_effects;
    memcpy(output,input,length);
    return FD_OK;
}

static void queue_bytes(const uint8_t *bytes,size_t length)
{
    if (rx_pos==rx_used) rx_pos=rx_used=0;
    CHECK(rx_used+length<=sizeof(rx));
    memcpy(rx+rx_used,bytes,length); rx_used+=length;
}
static void command(uint8_t app,uint8_t verb,const uint8_t *bytes,unsigned length)
{
    uint8_t header[]={app,verb,(uint8_t)length,(uint8_t)(length>>8)};
    queue_bytes(header,4);
    if (length) queue_bytes(bytes,length);
}
static void fresh(void)
{
    reset_calls=spi_calls=spi_effects=poll_calls=baud_calls=0;
    now=0; baud=LEGACY_DEFAULT_BAUD;
    accept_tx=tx_idle=configured=accept_baud=true;
    spi_result=FD_OK;
    rx_used=rx_pos=tx_used=0;
    legacy_runtime_init();
    CHECK(reset_calls==1);
    legacy_runtime_service();
    CHECK(baud==LEGACY_DEFAULT_BAUD && tx_used==26);
    CHECK(tx[0]==0 && tx[1]==LEGACY_OK && tx[2]==22 && tx[3]==0);
    tx_used=0;
}
static void connect_monitor(void)
{
    command(0,0xb1,NULL,0);
    legacy_runtime_service();
    CHECK(tx_used==4 && tx[0]==0 && tx[1]==0xb1 && tx[2]==0);
    tx_used=0;
}

static void atomic_response_and_banner(void)
{
    fresh(); connect_monitor();
    const uint8_t spi[]={0x90,0};
    const uint8_t echo[]={1,2,3};
    accept_tx=false;
    command(0x40,0,spi,sizeof(spi));
    command(0,0x81,echo,sizeof(echo));
    legacy_runtime_service();
    CHECK(spi_calls==1 && spi_effects==1 && tx_used==0);
    size_t held=rx_pos;
    for (unsigned i=0;i<10;++i) {
        now+=200;
        legacy_runtime_service();
        CHECK(spi_calls==1 && spi_effects==1 && rx_pos==held && tx_used==0);
    }
    accept_tx=true;
    legacy_runtime_service();
    CHECK(tx_used==6 && tx[0]==0x40 && tx[1]==0);
    CHECK(!memcmp(tx+4,spi,sizeof(spi)) && spi_effects==1);
    legacy_runtime_service();
    CHECK(tx_used==13 && tx[6]==0 && tx[7]==0x81);
    CHECK(!memcmp(tx+10,echo,sizeof(echo)));
    CHECK(rx_pos==rx_used && spi_effects==1);
    now+=1000; legacy_runtime_service();
    CHECK(tx_used==13); /* No unsolicited greeting after first request. */
}

static void baud_waits_for_shifter(void)
{
    fresh(); connect_monitor();
    const uint8_t rate=1;
    tx_idle=false;
    command(0,0x80,&rate,1);
    legacy_runtime_service();
    CHECK(tx_used==0 && baud==LEGACY_DEFAULT_BAUD);
    unsigned calls=baud_calls;
    for (unsigned i=0;i<5;++i) {
        now+=10; legacy_runtime_service();
        CHECK(baud_calls==calls && baud==LEGACY_DEFAULT_BAUD && tx_used==0);
    }
    tx_idle=true;
    legacy_runtime_service();
    CHECK(baud==9600 && tx_used==0);
    const uint8_t echo=9;
    command(0,0x81,&echo,1);
    legacy_runtime_service();
    CHECK(tx_used==5 && tx[1]==0x81 && tx[4]==9);
}

static void busy_retry_timeout(void)
{
    fresh(); connect_monitor();
    const uint8_t spi[]={0x90,0};
    spi_result=FD_BUSY;
    command(0x40,0,spi,sizeof(spi));
    legacy_runtime_service();
    CHECK(spi_calls==1 && spi_effects==0 && tx_used==0);
    now=1999; legacy_runtime_service();
    CHECK(spi_calls==2 && spi_effects==0 && tx_used==0);
    now=2000; legacy_runtime_service();
    CHECK(spi_calls==3 && spi_effects==0);
    CHECK(reset_calls==2 && tx_used==4 && tx[0]==0x40 && tx[1]==LEGACY_NOK);
    spi_result=FD_OK; tx_used=0;
    command(0,0x81,spi,2);
    legacy_runtime_service();
    CHECK(tx_used==6 && tx[1]==0x81 && spi_effects==0);
}

static void overflow_stream_is_data(void)
{
    fresh(); connect_monitor();
    uint8_t header[]={0x40,0,0xff,0xff};
    queue_bytes(header,sizeof(header));
    /* A full 65535-byte rejected payload lasts >5s at this simulated rate.
     * It deliberately includes register-write and five-byte reset patterns. */
    for (unsigned i=0;i<65535u;++i) rx[rx_used++]=(i%6u)?0x80u:0x40u;
    while (rx_pos<rx_used) {
        now+=20;
        legacy_runtime_service();
        CHECK(reset_calls==1 && spi_calls==0 && spi_effects==0);
    }
    CHECK(now>5000 && tx_used==4 && tx[0]==0 && tx[1]==LEGACY_NOK);
    tx_used=0;
    const uint8_t value=7;
    command(0,0x81,&value,1);
    legacy_runtime_service();
    CHECK(tx_used==5 && tx[4]==7 && spi_calls==0);
}

static void blocked_tx_still_detaches(void)
{
    fresh(); connect_monitor();
    const uint8_t spi[]={0x90,0};
    accept_tx=false; tx_idle=false;
    command(0x40,0,spi,2);
    legacy_runtime_service();
    CHECK(spi_effects==1 && reset_calls==1 && tx_used==0);
    now=5000; legacy_runtime_service();
    CHECK(reset_calls==2 && tx_used==0 && spi_effects==1);
    for (unsigned i=0;i<5;++i) { now+=1000; legacy_runtime_service(); }
    CHECK(reset_calls==2 && spi_effects==1);
}

static void failed_baud_quarantines_pipeline(void)
{
    fresh(); connect_monitor();
    const uint8_t rate=1, spi[]={0x90,0};
    command(0,0x80,&rate,1);
    legacy_runtime_service();
    accept_baud=false;
    /* The RX stub can model bytes arriving during the bounded real-ring drain:
     * a command-looking tail still exists after 2048 bytes were discarded. */
    uint8_t discarded[2048]={0};
    queue_bytes(discarded,sizeof(discarded));
    command(0x40,0,spi,2);
    now=2000; legacy_runtime_service();
    CHECK(reset_calls>=2 && spi_effects==0 && tx_used==0);
    accept_baud=true;
    legacy_runtime_service();
    CHECK(baud==LEGACY_DEFAULT_BAUD && rx_pos==rx_used);
    CHECK(spi_effects==0 && tx_used==0);
    const uint8_t reset[]={0x80,0x80,0x80,0x80,0x80};
    queue_bytes(reset,sizeof(reset));
    command(0x40,0,spi,2);
    legacy_runtime_service();
    CHECK(spi_effects==0);
    legacy_runtime_service();
    CHECK(spi_effects==1 && tx_used==6 && tx[0]==0x40);
}

int main(void)
{
    atomic_response_and_banner(); baud_waits_for_shifter(); busy_retry_timeout();
    overflow_stream_is_data(); blocked_tx_still_detaches(); failed_baud_quarantines_pipeline();
    printf("GoodFET runtime: %u checks passed (UART/MAXUSB stubs isolated)\n",checks);
    return 0;
}
