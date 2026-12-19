#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "usb_hw_test_impl.c"
USBFSD_TypeDef mock_usb;
static unsigned ahb_enables, irq_enabled, pending_clears, clock_div, clock_mux;
static unsigned resets, setups, outs, ins, suspends, naks;
static bool last_suspend;
static unsigned last_ep, last_length;
static uint8_t last_data[64];
void RCC_AHBPeriphClockCmd(unsigned bit,unsigned en) { assert(bit==RCC_AHBPeriph_USBFS && en==1);++ahb_enables; }
void RCC_APB2PeriphClockCmd(unsigned bit,unsigned en) { assert(bit==RCC_APB2Periph_GPIOA && en==1); }
void RCC_USBFSCLKConfig(unsigned v) { clock_div=v; }
void RCC_USBCLK48MConfig(unsigned v) { clock_mux=v; }
void GPIO_Init(void *port,GPIO_InitTypeDef *pins) { assert(port==GPIOA); assert(pins->GPIO_Pin==(GPIO_Pin_11|GPIO_Pin_12));assert(pins->GPIO_Mode==GPIO_Mode_IN_FLOATING); }
void NVIC_DisableIRQ(unsigned irq) { assert(irq==USBFS_IRQn);irq_enabled=0; }
void NVIC_EnableIRQ(unsigned irq) { assert(irq==USBFS_IRQn);irq_enabled=1; }
void NVIC_ClearPendingIRQ(unsigned irq) { assert(irq==USBFS_IRQn);++pending_clears; }
void NVIC_SetPriority(unsigned irq,unsigned pri) { assert(irq==USBFS_IRQn && pri==0); }
void usb_core_bus_reset(void) { ++resets;assert(USBFSD->DEV_ADDR==0);assert(USBFSD->UEP4_1_MOD==0); }
void usb_core_setup_received(const uint8_t setup[8]) { ++setups;assert(setup!=ep0_dma);assert(*tx_ctrl(0)==(USBFS_UEP_T_TOG|USBFS_UEP_T_RES_NAK));assert(*rx_ctrl(0)==(USBFS_UEP_R_TOG|USBFS_UEP_R_RES_NAK));assert(*tx_len_reg(0)==0);memcpy(last_data,setup,8); }
void usb_core_out_received(uint8_t ep,const uint8_t *data,uint16_t length) { ++outs;assert(data!=rx_buffer(ep));assert((*rx_ctrl(ep)&USBFS_UEP_R_RES_MASK)==USBFS_UEP_R_RES_NAK);last_ep=ep;last_length=length;memcpy(last_data,data,length); }
void usb_core_in_complete(uint8_t ep) { ++ins;last_ep=ep;assert((*tx_ctrl(ep)&USBFS_UEP_T_RES_MASK)==USBFS_UEP_T_RES_NAK); }
void usb_core_in_nak(uint8_t ep) { ++naks;last_ep=ep;assert(ep>0 && ep<8);assert((*tx_ctrl(ep)&3)==USBFS_UEP_T_RES_NAK); }
void usb_core_suspend(bool value) { ++suspends;last_suspend=value; }
static void transfer(unsigned ep,unsigned token,unsigned status,unsigned length)
{
    USBFSD->INT_FG=USBFS_UIF_TRANSFER;
    USBFSD->INT_ST=(uint8_t)(ep|token|status);
    USBFSD->RX_LEN=(uint16_t)length;
    USBFS_IRQHandler();
}
int main(void)
{
    usb_hw_init();
    assert(clock_div==2 && clock_mux==0 && ahb_enables>=1);
    assert(irq_enabled==0 && USBFSD->INT_EN==0);
    assert((USBFSD->BASE_CTRL&USBFS_UC_DEV_PU_EN)==0);
    usb_hw_attach(true);
    assert(irq_enabled==1 && USBFSD->UDEV_CTRL==(USBFS_UD_PD_DIS|USBFS_UD_PORT_EN));
    assert(USBFSD->BASE_CTRL&USBFS_UC_DEV_PU_EN);
    const uint8_t payload[]={0x11,0x22,0x33,0x44};
    for(unsigned ep=1;ep<8;++ep) {
        usb_hw_config_endpoint((uint8_t)(0x80|ep),2,64);
        usb_hw_send((uint8_t)ep,payload,sizeof(payload));
        assert(memcmp(ep_dma[ep-1],payload,4)==0);
        assert((*tx_ctrl((uint8_t)ep)&3)==USBFS_UEP_T_RES_ACK);
        usb_hw_config_endpoint((uint8_t)ep,3,32);
        assert(ep_modes[ep]==(MODE_RX|MODE_TX));
        assert(memcmp(ep_dma[ep-1]+64,payload,4)==0);
        assert((*tx_ctrl((uint8_t)ep)&3)==USBFS_UEP_T_RES_ACK);
        assert(*rx_ctrl((uint8_t)ep)==USBFS_UEP_R_RES_NAK);
    }
    assert(USBFSD->UEP4_1_MOD==0xcc && USBFSD->UEP2_3_MOD==0xcc);
    assert(USBFSD->UEP5_6_MOD==0xcc && USBFSD->UEP7_MOD==0x0c);
    transfer(7,USBFS_UIS_TOKEN_IN,0,0);
    assert(ins==1 && last_ep==7 && *tx_ctrl(7)==(USBFS_UEP_T_TOG|USBFS_UEP_T_RES_NAK));
    transfer(7,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);
    assert(ins==1 && naks==1 && last_ep==7);
    assert((USBFSD->INT_EN&USBFS_UIE_DEV_NAK)==0);
    transfer(7,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);
    assert(naks==1); /* latch suppresses repeated UART events */
    usb_hw_rx_arm(7,true);
    memcpy(ep_dma[6],payload,4);
    transfer(7,USBFS_UIS_TOKEN_OUT,0,4); /* duplicate: no DATA toggle match */
    assert(outs==0 && *rx_ctrl(7)==USBFS_UEP_R_RES_ACK);
    transfer(7,USBFS_UIS_TOKEN_OUT,USBFS_UIS_TOG_OK,4);
    assert(outs==1 && last_ep==7 && last_length==4 && memcmp(last_data,payload,4)==0);
    assert(*rx_ctrl(7)==(USBFS_UEP_R_TOG|USBFS_UEP_R_RES_NAK));
    usb_hw_rx_arm(7,true);
    transfer(7,USBFS_UIS_TOKEN_OUT,USBFS_UIS_TOG_OK,33); /* MPS=32 */
    assert(outs==1 && (*rx_ctrl(7)&3)==USBFS_UEP_R_RES_STALL);
    usb_hw_stall(7,false);
    assert(*rx_ctrl(7)==USBFS_UEP_R_RES_NAK);
    usb_hw_send(7,payload,4);
    *tx_ctrl(7) |= USBFS_UEP_T_TOG;
    usb_hw_stall(0x87,false);
    assert(*tx_ctrl(7)==USBFS_UEP_T_RES_ACK && *tx_len_reg(7)==4);
    assert(memcmp(tx_buffer(7),payload,4)==0);
    usb_hw_stall(0x87,true);usb_hw_stall(0x87,false);
    assert(*tx_ctrl(7)==USBFS_UEP_T_RES_NAK && *tx_len_reg(7)==0);

    const uint8_t setup[]={0x80,6,0,1,0,0,18,0};
    memcpy(ep0_dma,setup,8); /* SIE received SETUP before main's old send. */
    transfer(0,USBFS_UIS_TOKEN_SETUP,0,8); /* SETUP while RX is NAK */
    assert(setups==1 && memcmp(last_data,setup,8)==0);
    usb_hw_send(0,payload,4);
    assert((*tx_ctrl(0)&3)==USBFS_UEP_T_RES_ACK && *tx_len_reg(0)==4);
    assert(memcmp(ep0_dma,payload,4)==0);
    transfer(0,USBFS_UIS_TOKEN_IN,0,0);
    assert(ins==2 && *tx_ctrl(0)==USBFS_UEP_T_RES_NAK); /* DATA1 -> DATA0 */
    usb_hw_set_address(42);
    usb_hw_send(0,payload,4);
    uint8_t ep0_tx=*tx_ctrl(0),ep0_rx=*rx_ctrl(0);
    USBFSD->INT_ST=USBFS_UIS_TOKEN_SETUP;USBFSD->INT_FG=USBFS_UIF_TRANSFER;
    usb_hw_clear_endpoints();
    assert(USBFSD->DEV_ADDR==42 && *tx_ctrl(0)==ep0_tx && *rx_ctrl(0)==ep0_rx);
    assert(USBFSD->INT_FG==USBFS_UIF_TRANSFER); /* EP0 event preserved */

    USBFSD->INT_FG=USBFS_UIF_BUS_RST|USBFS_UIF_TRANSFER;
    USBFSD->INT_ST=USBFS_UIS_TOKEN_SETUP;
    USBFSD->RX_LEN=8;
    USBFS_IRQHandler();
    assert(resets==1 && setups==1 && USBFSD->DEV_ADDR==0);
    USBFSD->INT_FG=USBFS_UIF_SUSPEND;USBFSD->MIS_ST=USBFS_UMS_SUSPEND;USBFS_IRQHandler();
    assert(suspends==1 && last_suspend);
    USBFSD->INT_FG=USBFS_UIF_SUSPEND;USBFSD->MIS_ST=0;USBFS_IRQHandler();
    assert(suspends==2 && !last_suspend);
    usb_hw_send(0,payload,4);
    usb_hw_stall(0x80,true);
    assert((*tx_ctrl(0)&3)==USBFS_UEP_T_RES_STALL);
    usb_hw_ep0_setup();
    usb_hw_send(0,payload,4);
    usb_hw_attach(false);
    assert(irq_enabled==0 && USBFSD->INT_EN==0 && (USBFSD->BASE_CTRL&USBFS_UC_DEV_PU_EN)==0);
    assert(USBFSD->UDEV_CTRL==USBFS_UD_PD_DIS && pending_clears>0);
    unsigned old=ahb_enables;
    usb_hw_reset(8);usb_hw_attach(true);
    assert(ahb_enables>=old+2 && ep0_packet_size==8);
    usb_hw_send(0,payload,9);assert(*tx_len_reg(0)==0); /* oversized rejected */
    /* Real IN-token demand notifications: only once per idle endpoint,
     * rearmed after data is sent/ACKed. No EP0 or OUT demand notification. */
    usb_hw_config_endpoint(0x81,2,64);
    assert(USBFSD->INT_EN&USBFS_UIE_DEV_NAK);
    unsigned before=naks;
    transfer(0,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);
    transfer(1,USBFS_UIS_TOKEN_OUT,USBFS_UIS_IS_NAK,0);
    assert(naks==before);
    transfer(1,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);
    assert(naks==before+1 && (USBFSD->INT_EN&USBFS_UIE_DEV_NAK)==0);
    usb_hw_send(1,payload,4);
    transfer(1,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0); /* stale NAK, now ACK ready */
    assert(naks==before+1);
    transfer(1,USBFS_UIS_TOKEN_IN,0,0);
    assert(USBFSD->INT_EN&USBFS_UIE_DEV_NAK);
    transfer(1,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);
    assert(naks==before+2 && (USBFSD->INT_EN&USBFS_UIE_DEV_NAK)==0);
    usb_hw_config_endpoint(0x82,2,64);
    transfer(1,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);
    assert(naks==before+2 && (USBFSD->INT_EN&USBFS_UIE_DEV_NAK));
    transfer(2,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);
    assert(naks==before+3 && (USBFSD->INT_EN&USBFS_UIE_DEV_NAK)==0);
    usb_hw_config_endpoint(0x81,2,64);
    assert(USBFSD->INT_EN&USBFS_UIE_DEV_NAK);
    transfer(1,USBFS_UIS_TOKEN_IN,USBFS_UIS_IS_NAK,0);
    assert(naks==before+4);
    puts("USBFS register mock: modes, DMA copies/offsets, SETUP, toggles, duplicates, NAK, halt, reset priority, suspend, attach and real NAK latch passed");
}
