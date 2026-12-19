/* Exercise the actual USB core AND HAL together, with only registers/board
 * mocked. In particular, a NAK that loads EP0 is not an IN completion. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "usb_hw_test_impl.c"
#include "usb_core_test_impl.c"
USBFSD_TypeDef mock_usb;
void RCC_AHBPeriphClockCmd(unsigned bit,unsigned en) { assert(bit==RCC_AHBPeriph_USBFS && en==1); }
void RCC_APB2PeriphClockCmd(unsigned bit,unsigned en) { assert(bit==RCC_APB2Periph_GPIOA && en==1); }
void RCC_USBFSCLKConfig(unsigned value) { assert(value==2); }
void RCC_USBCLK48MConfig(unsigned value) { assert(value==0); }
void GPIO_Init(void *port,GPIO_InitTypeDef *pins) { assert(port==GPIOA && pins->GPIO_Pin==(GPIO_Pin_11|GPIO_Pin_12)); }
void NVIC_DisableIRQ(unsigned irq) { assert(irq==USBFS_IRQn); }
void NVIC_EnableIRQ(unsigned irq) { assert(irq==USBFS_IRQn); }
void NVIC_ClearPendingIRQ(unsigned irq) { assert(irq==USBFS_IRQn); }
void NVIC_SetPriority(unsigned irq,unsigned pri) { assert(irq==USBFS_IRQn && pri==0); }
uint32_t board_irq_save(void) { return 0; }
void board_irq_restore(uint32_t previous) { (void)previous; }
bool board_clock_ok(void) { return true; }

static void token(unsigned ep,unsigned token_kind,unsigned flags,unsigned length)
{
    USBFSD->INT_FG=USBFS_UIF_TRANSFER;
    USBFSD->INT_ST=(uint8_t)(ep|token_kind|flags);
    USBFSD->RX_LEN=(uint16_t)length;
    USBFS_IRQHandler();
}
static usb_event_t take(unsigned expected)
{
    usb_event_t event;
    bool got=usb_core_get_event(&event);
    assert(got==(expected!=USB_EV_NONE));
    assert(event.type==expected);
    return event;
}
static uint16_t setup_packet(const uint8_t setup[8])
{
    memcpy(ep0_dma,setup,8);
    token(0,USBFS_UIS_TOKEN_SETUP,0,8);
    usb_event_t event=take(USB_EV_SETUP);
    assert(memcmp(event.data,setup,8)==0);
    return event.control_id;
}
static void complete_control_in(void)
{
    assert((*tx_ctrl(0)&3)==USBFS_UEP_T_RES_ACK);
    token(0,USBFS_UIS_TOKEN_IN,0,0);
    take(USB_EV_IN_COMPLETE);
}
int main(void)
{
    usb_core_init();
    usb_core_poll(true,true,true);
    assert(usb_core_connect(64,1)==FD_OK);
    USBFSD->INT_FG=USBFS_UIF_BUS_RST;USBFS_IRQHandler();take(USB_EV_RESET);
    const uint8_t get_descriptor[]={0x80,6,0,1,0,0,18,0};
    const uint8_t descriptor[]={18,1,0,2,0,0,0,64,0x34,0x12,0x78,0x56,0,1,0,0,0,1};
    uint16_t id=setup_packet(get_descriptor);
    assert(usb_core_write(0,1,id,descriptor,sizeof(descriptor))==FD_OK);
    assert(memcmp(ep0_dma,descriptor,18)==0);
    usb_snapshot_t snapshot;usb_core_snapshot(&snapshot);assert(snapshot.tx_busy==1);
    token(0,USBFS_UIS_TOKEN_IN,0,0);take(USB_EV_IN_COMPLETE);
    assert((*rx_ctrl(0)&3)==USBFS_UEP_R_RES_ACK);
    token(0,USBFS_UIS_TOKEN_OUT,USBFS_UIS_TOG_OK,0);take(USB_EV_NONE);
    assert((*rx_ctrl(0)&3)==USBFS_UEP_R_RES_NAK);

    const uint8_t set_address[]={0,5,7,0,0,0,0,0};
    id=setup_packet(set_address);
    assert(usb_core_write(0,1,id,NULL,0)==FD_OK);
    assert(USBFSD->DEV_ADDR==0);
    token(0,USBFS_UIS_TOKEN_IN,0,0);take(USB_EV_IN_COMPLETE);
    usb_core_snapshot(&snapshot);assert(snapshot.address==7 && USBFSD->DEV_ADDR==7);

    id=setup_packet(get_descriptor);
    assert(usb_core_write(0,1,id,descriptor,sizeof(descriptor))==FD_OK);
    const uint8_t vendor_no_data[]={0x40,0x31,0,0,0,0,0,0};
    uint16_t next_id=setup_packet(vendor_no_data);
    assert(next_id!=id);
    assert(usb_core_write(0,1,id,descriptor,sizeof(descriptor))==FD_STATE);
    assert((*tx_ctrl(0)&3)==USBFS_UEP_T_RES_NAK);
    assert(usb_core_write(0,1,next_id,NULL,0)==FD_OK);
    const uint8_t config[]={1,2,1,2,64,0,0x82,2,64,0};
    assert(usb_core_configure(config,sizeof(config))==FD_OK);
    assert(USBFSD->DEV_ADDR==7);
    complete_control_in();

    token(2,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);
    assert(take(USB_EV_IN_NAK).ep==2);
    token(2,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);take(USB_EV_NONE);
    uint8_t previous_control=*tx_ctrl(2);
    assert(usb_core_rearm_in_nak(2)==FD_OK);
    assert(*tx_ctrl(2)==previous_control); /* Never reset the DATA toggle. */
    take(USB_EV_NONE); /* Rearming alone must not synthesize a host request. */
    token(2,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);
    assert(take(USB_EV_IN_NAK).ep==2);
    token(2,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);take(USB_EV_NONE);
    assert(usb_core_rearm_in_nak(0)==FD_INVALID);
    assert(usb_core_rearm_in_nak(8)==FD_INVALID);
    assert(usb_core_rearm_in_nak(1)==FD_STATE); /* OUT-only endpoint. */
    const uint8_t bulk[]={1,2,3,4};
    assert(usb_core_write(2,0,0,bulk,4)==FD_OK);
    assert(usb_core_rearm_in_nak(2)==FD_BUSY);
    assert(usb_core_clear_halt(0x82)==FD_OK);
    assert(*tx_len_reg(2)==4 && (*tx_ctrl(2)&3)==USBFS_UEP_T_RES_ACK);
    token(2,USBFS_UIS_TOKEN_IN,0,0);assert(take(USB_EV_IN_COMPLETE).ep==2);

    assert((*rx_ctrl(1)&3)==USBFS_UEP_R_RES_ACK);
    memcpy(rx_buffer(1),bulk,4);
    token(1,USBFS_UIS_TOKEN_OUT,USBFS_UIS_TOG_OK,4);
    assert((*rx_ctrl(1)&3)==USBFS_UEP_R_RES_NAK);
    memset(rx_buffer(1),0xaa,4); /* event payload must already be copied */
    usb_event_t out=take(USB_EV_OUT);
    assert(out.ep==1 && out.length==4 && memcmp(out.data,bulk,4)==0);
    assert((*rx_ctrl(1)&3)==USBFS_UEP_R_RES_ACK);

    assert(usb_core_write(2,0,0,bulk,4)==FD_OK);
    USBFSD->INT_FG=USBFS_UIF_BUS_RST|USBFS_UIF_TRANSFER;
    USBFSD->INT_ST=USBFS_UIS_TOKEN_IN|2u;USBFS_IRQHandler();
    take(USB_EV_RESET);take(USB_EV_NONE);
    usb_core_snapshot(&snapshot);
    assert(snapshot.configuration==0 && snapshot.address==0 && snapshot.tx_busy==0);
    assert(USBFSD->UEP2_3_MOD==0);
    puts("USB core + HAL integration: EP0 staging/status/address/SETUP, endpoint configure, real IN NAK, halt and OUT backpressure passed");
}
