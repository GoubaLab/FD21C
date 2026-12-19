/* Production MAXUSB adapter + production USB core. USB tokens and registers
 * alone are modeled; ASan/UBSan exercise SPI transaction and FIFO boundaries. */
#include "legacy_maxusb.h"
#include "usb_core.h"
#include "usb_hw.h"
#include "mock_hardware.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned checks;
static void require(int condition,const char *expression,int line)
{
    ++checks;
    if (!condition) { fprintf(stderr,"legacy MAXUSB FAIL line %d: %s\n",line,expression); exit(1); }
}
#define CHECK(x) require((x),#x,__LINE__)
static enum fd_status spi(const uint8_t *input,size_t length,uint8_t *output)
{
    return legacy_maxusb_spi(input,output,length);
}
static enum fd_status write_reg(uint8_t reg,uint8_t value)
{
    const uint8_t input[2]={(uint8_t)((reg<<3)|2),value}; uint8_t output[2];
    return spi(input,sizeof(input),output);
}
static uint8_t read_reg(uint8_t reg)
{
    const uint8_t input[2]={(uint8_t)(reg<<3),0}; uint8_t output[2];
    CHECK(spi(input,sizeof(input),output)==FD_OK); return output[1];
}
static enum fd_status write_fifo(uint8_t reg,const uint8_t *data,size_t size)
{
    uint8_t input[256],output[256]; CHECK(size<sizeof(input));
    input[0]=(uint8_t)((reg<<3)|2); if (size) memcpy(input+1,data,size);
    return spi(input,size+1,output);
}
static void read_fifo(uint8_t reg,uint8_t *data,size_t size)
{
    uint8_t input[256]={0},output[256]; CHECK(size<sizeof(input)); input[0]=(uint8_t)(reg<<3);
    CHECK(spi(input,size+1,output)==FD_OK); if (size) memcpy(data,output+1,size);
}
static void acknowledge(void)
{
    const uint8_t input=1; uint8_t output; CHECK(spi(&input,1,&output)==FD_OK);
}
static usb_snapshot_t snapshot(void)
{
    usb_snapshot_t s; usb_core_snapshot(&s); return s;
}
static void start(void)
{
    mock_reset(); usb_core_init(); usb_core_poll(true,true,true); legacy_maxusb_init();
    CHECK(write_reg(17,0x18)==FD_OK); CHECK(read_reg(18)==0x13);
    CHECK(write_reg(15,0x48)==FD_OK); CHECK(mock_hw.attached);
}
static void setup(uint8_t bm,uint8_t request,uint16_t value,uint16_t length,bool claim)
{
    uint8_t s[8]={bm,request,0,0,0,0,0,0}; fd_put16(s+2,value); fd_put16(s+6,length);
    mock_setup(s); legacy_maxusb_poll();
    if (claim) {
        uint8_t got[8]; read_fifo(4,got,8); CHECK(!memcmp(got,s,8));
        CHECK(write_reg(11,0x20)==FD_OK);
    }
}
static void configure(void)
{
    setup(0,9,1,0,true); acknowledge(); CHECK(snapshot().configuration==0);
    CHECK(snapshot().tx_busy&1); mock_in_complete(0); legacy_maxusb_poll();
    CHECK(snapshot().configuration==1 && mock_hw.rx_armed[1]);
}
static void command_only_and_rejected_features(void)
{
    start();
    for (unsigned reg=0;reg<32;++reg) for (unsigned bits=0;bits<4;++bits) {
        uint8_t input=(uint8_t)((reg<<3)|bits),output=0xa5;
        CHECK(spi(&input,1,&output)==FD_OK); /* No out[] pointer may exceed ep1. */
    }
    CHECK(write_reg(15,0x58)==FD_UNSUPPORTED); CHECK(mock_hw.attached);
    CHECK(read_reg(15)==0x48);
    CHECK(write_reg(15,0x4c)==FD_UNSUPPORTED); /* remote wake */
    CHECK(write_reg(27,1)==FD_UNSUPPORTED); CHECK(read_reg(27)==0);
    CHECK(write_reg(10,0xe0)==FD_UNSUPPORTED); /* physical endpoint disable */
    uint8_t bad[2]={0x04,0},out[2]={0xa5,0xa5};
    CHECK(spi(bad,2,out)==FD_INVALID); CHECK(out[0]==0xa5 && out[1]==0xa5);
}
static void fifo_capacity_and_busy_atomicity(void)
{
    uint8_t a[65],b[64],c[64]; memset(a,0x11,sizeof(a)); memset(b,0x22,sizeof(b)); memset(c,0x33,sizeof(c));
    start(); configure();
    CHECK(write_fifo(2,a,65)==FD_INVALID);
    CHECK(write_fifo(2,a,64)==FD_OK); CHECK(write_reg(7,65)==FD_INVALID);
    CHECK(write_reg(7,64)==FD_OK); CHECK(mock_hw.tx_length[2]==64 && mock_hw.tx_data[2][0]==0x11);
    CHECK(write_fifo(2,b,64)==FD_OK); CHECK(write_reg(7,64)==FD_OK);
    CHECK(!(read_reg(11)&8));
    CHECK(write_fifo(2,c,64)==FD_OK);
    uint8_t command[2]={(7<<3)|2,64},reply[2]={0xa5,0xa5};
    CHECK(spi(command,2,reply)==FD_BUSY); CHECK(reply[0]==0xa5 && reply[1]==0xa5);
    mock_in_complete(2); legacy_maxusb_poll();
    CHECK(mock_hw.tx_data[2][0]==0x22); CHECK(spi(command,2,reply)==FD_OK);
    mock_in_complete(2); legacy_maxusb_poll(); CHECK(mock_hw.tx_data[2][0]==0x33);
    mock_in_complete(2); legacy_maxusb_poll(); CHECK(read_reg(11)&8);
    CHECK(write_fifo(3,a,1)==FD_OK); CHECK(write_reg(8,1)==FD_OK);
    CHECK(!(read_reg(11)&16));
    CHECK(write_fifo(3,b,1)==FD_OK); CHECK(write_reg(8,1)==FD_BUSY);
    mock_in_complete(3); legacy_maxusb_poll(); CHECK(write_reg(8,1)==FD_OK);
    CHECK(mock_hw.tx_data[3][0]==0x22);
    mock_in_complete(3); legacy_maxusb_poll();
    /* Both byte-count writes must remain uncommitted if a later burst byte is invalid. */
    uint8_t burst[4]={(7<<3)|2,0,0,0x80},output[4]={0xaa,0xaa,0xaa,0xaa};
    CHECK(spi(burst,4,output)==FD_INVALID); CHECK(snapshot().tx_busy==0);
    CHECK((read_reg(11)&0x18)==0x18); CHECK(output[0]==0xaa && output[3]==0xaa);
}
static void held_out_and_control_out(void)
{
    start(); configure(); const uint8_t data[]={0x12,0x34,0x56,0x78}; uint8_t received[4];
    mock_out(1,data,sizeof(data)); legacy_maxusb_poll(); CHECK(!mock_hw.rx_armed[1]);
    CHECK(read_reg(11)&4); CHECK(read_reg(6)==sizeof(data)); read_fifo(1,received,4);
    CHECK(!memcmp(data,received,4)); CHECK(!mock_hw.rx_armed[1]);
    CHECK(write_reg(11,4)==FD_OK); CHECK(mock_hw.rx_armed[1]);
    mock_out(1,NULL,0); legacy_maxusb_poll(); CHECK(read_reg(6)==0); CHECK(read_reg(11)&4);
    CHECK(write_reg(11,4)==FD_OK); CHECK(mock_hw.rx_armed[1]);
    setup(0x21,9,0,4,true); mock_out(0,data,4); legacy_maxusb_poll();
    CHECK(!mock_hw.rx_armed[0]); CHECK(read_reg(5)==4); read_fifo(0,received,4);
    CHECK(!memcmp(data,received,4)); acknowledge(); CHECK(snapshot().tx_busy&1);
    CHECK(mock_hw.tx_length[0]==0); mock_in_complete(0); legacy_maxusb_poll();
    unsigned count=mock_hw.tx_count[0]; acknowledge(); legacy_maxusb_poll();
    CHECK(mock_hw.tx_count[0]==count && !(snapshot().tx_busy&1));
}
static void setup_ownership_and_configuration_guard(void)
{
    start(); setup(0x80,6,0x100,18,true);
    const uint8_t payload[]={18}; CHECK(write_fifo(0,payload,1)==FD_OK);
    setup(0,5,7,0,false); CHECK(write_reg(5,1)==FD_INVALID); CHECK(!snapshot().tx_busy);
    acknowledge(); CHECK(!(snapshot().tx_busy&1) && mock_hw.address==0);
    uint8_t got[8]; read_fifo(4,got,8); acknowledge(); CHECK(mock_hw.address==0);
    mock_in_complete(0); legacy_maxusb_poll(); CHECK(mock_hw.address==7);
    setup(0,9,1,0,true); acknowledge();
    mock_in_complete(0); /* Deliberately let a newer SETUP prune IN_COMPLETE before poll. */
    uint8_t next[8]={0x80,6,0,1,0,0,18,0}; mock_setup(next); legacy_maxusb_poll();
    CHECK(snapshot().configuration==1 && mock_hw.rx_armed[1]);
    read_fifo(4,got,8); CHECK(!memcmp(next,got,8));
    start(); setup(0,9,1,0,true); acknowledge();
    mock_setup(next); legacy_maxusb_poll(); CHECK(snapshot().configuration==0);
    CHECK(!mock_hw.rx_armed[1]);
    start(); setup(0,9,1,0,true); acknowledge(); mock_in_complete(0);
    usb_core_bus_reset(); legacy_maxusb_poll(); CHECK(snapshot().configuration==0);
    CHECK(!mock_hw.rx_armed[1]);
}
static void multistage_control_and_stall(void)
{
    uint8_t block[64]; memset(block,0x6a,sizeof(block));
    start(); setup(0x80,6,0x200,130,true);
    CHECK(write_fifo(0,block,64)==FD_OK); CHECK(write_reg(5,64)==FD_OK); acknowledge();
    CHECK(!mock_hw.rx_armed[0]); mock_in_complete(0); legacy_maxusb_poll();
    CHECK(!mock_hw.rx_armed[0]); CHECK(write_fifo(0,block,64)==FD_OK); CHECK(write_reg(5,64)==FD_OK);
    mock_in_complete(0); legacy_maxusb_poll(); CHECK(!mock_hw.rx_armed[0]);
    CHECK(write_fifo(0,block,2)==FD_OK); CHECK(write_reg(5,2)==FD_OK);
    mock_in_complete(0); legacy_maxusb_poll(); CHECK(mock_hw.rx_armed[0]); mock_out(0,NULL,0);
    setup(0x80,6,0x100,18,true); CHECK(write_reg(9,0x23)==FD_OK);
    CHECK(mock_hw.halted[0] && mock_hw.halted[8]);
    setup(0x80,6,0x100,18,true); CHECK(!mock_hw.halted[0] && !mock_hw.halted[8]);
    CHECK(write_fifo(0,block,18)==FD_OK); CHECK(write_reg(5,18)==FD_OK);
    mock_in_complete(0); legacy_maxusb_poll(); mock_out(0,NULL,0);
    configure(); CHECK(write_reg(9,8)==FD_OK); CHECK(mock_hw.halted[10]);
    CHECK(write_reg(9,0)==FD_OK); CHECK(!mock_hw.halted[10]);
    /* wLength=0 always has an IN status stage, even with the IN direction bit. */
    setup(0xc0,0x55,0,0,true); acknowledge();
    CHECK(snapshot().tx_busy&1); CHECK(mock_hw.tx_length[0]==0);
    mock_in_complete(0); legacy_maxusb_poll();
    /* Legacy programs may arm a no-data status with EP0BC=0 rather than ACKSTAT. */
    setup(0x40,0x55,0,0,true); CHECK(write_reg(5,0)==FD_OK);
    CHECK(snapshot().tx_busy&1); mock_in_complete(0); legacy_maxusb_poll();
}
static void malformed_transaction_matrix(void)
{
    uint8_t input[256],output[256];
    for (unsigned command=0;command<256;++command) {
        start(); memset(input,0,sizeof(input)); input[0]=(uint8_t)command;
        CHECK(legacy_maxusb_spi(input,output,0)==FD_INVALID);
        for (size_t n=1;n<=sizeof(input);n+=17) {
            memset(output,0xa5,sizeof(output));
            enum fd_status result=legacy_maxusb_spi(input,output,n);
            CHECK(result>=FD_OK && result<=FD_CLOCK);
            if (result==FD_BUSY) CHECK(output[0]==0xa5);
        }
    }
    CHECK(legacy_maxusb_spi(NULL,output,1)==FD_INVALID);
    CHECK(legacy_maxusb_spi(input,NULL,1)==FD_INVALID);
    CHECK(legacy_maxusb_spi(input,output,257)==FD_INVALID);
}
int main(void)
{
    command_only_and_rejected_features(); fifo_capacity_and_busy_atomicity();
    held_out_and_control_out(); setup_ownership_and_configuration_guard();
    multistage_control_and_stall(); malformed_transaction_matrix();
    printf("legacy MAXUSB emulator: %u checks passed\n",checks); return 0;
}
