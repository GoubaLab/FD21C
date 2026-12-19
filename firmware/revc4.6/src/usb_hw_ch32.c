/* FD21C RevC4.6 USBFS register adapter, CH32V305RB (D8C).
 * Register semantics follow WCH CH32FV2x_V3xRM chapter 23 and the pinned
 * USBFS CH372Device sample. Device mode only; no TARGET VBUS sourcing.
 * Uses software-mirrored DATA0/DATA1 toggles with single atomic MMIO writes
 * so split read-modify-write sequences cannot desynchronize Bulk IN/OUT. */
#include "usb_hw.h"
#include "ch32v30x.h"
#include <stddef.h>
#include <string.h>

#define EP_COUNT 8u
#define PACKET_BYTES 64u
#define MODE_TX 0x04u
#define MODE_RX 0x08u

/* One shared EP0 buffer; every nonzero endpoint can have independent OUT
 * [0,64) and IN [64,128). TX-only endpoints use [0,64), per WCH table 23-4. */
static uint8_t ep0_dma[PACKET_BYTES] __attribute__((aligned(4)));
static uint8_t ep_dma[EP_COUNT - 1u][2u * PACKET_BYTES]
    __attribute__((aligned(4)));
static uint8_t ep_modes[EP_COUNT];
static uint8_t ep_tx_tog[EP_COUNT];
static uint8_t ep_rx_tog[EP_COUNT];
static bool in_nak_notified[EP_COUNT];
static uint16_t ep_mps[EP_COUNT][2];
static uint8_t ep0_packet_size = PACKET_BYTES;

/* Endpoint register groups have a four-byte stride in the actual chip.
 * Assert SDK layout so a future header change cannot silently misaddress. */
_Static_assert(offsetof(USBFSD_TypeDef, UEP0_DMA) == 0x10u, "USBFS DMA layout");
_Static_assert(offsetof(USBFSD_TypeDef, UEP7_DMA) == 0x2cu, "USBFS DMA stride");
_Static_assert(offsetof(USBFSD_TypeDef, UEP0_TX_LEN) == 0x30u, "USBFS TX layout");
_Static_assert(offsetof(USBFSD_TypeDef, UEP7_RX_CTRL) == 0x4fu, "USBFS RX stride");

static volatile uint32_t *dma_reg(uint8_t ep)
{
    return (volatile uint32_t *)((uintptr_t)USBFSD + 0x10u + 4u * ep);
}
static volatile uint16_t *tx_len_reg(uint8_t ep)
{
    return (volatile uint16_t *)((uintptr_t)USBFSD + 0x30u + 4u * ep);
}
static volatile uint8_t *tx_ctrl(uint8_t ep)
{
    return (volatile uint8_t *)((uintptr_t)USBFSD + 0x32u + 4u * ep);
}
static volatile uint8_t *rx_ctrl(uint8_t ep)
{
    return (volatile uint8_t *)((uintptr_t)USBFSD + 0x33u + 4u * ep);
}
static uint8_t *rx_buffer(uint8_t ep)
{
    return ep == 0u ? ep0_dma : ep_dma[ep - 1u];
}
static uint8_t *tx_buffer(uint8_t ep)
{
    if (ep == 0u) return ep0_dma;
    return ep_dma[ep - 1u] + ((ep_modes[ep] & MODE_RX) ? PACKET_BYTES : 0u);
}
static void dma_barrier(void)
{
#ifdef __riscv
    __asm volatile("fence iorw, iorw" : : : "memory");
#else
    __asm volatile("" : : : "memory");
#endif
}
static void set_mode(uint8_t ep)
{
    volatile uint8_t *reg;
    unsigned shift;
    switch (ep) {
    case 1: reg = &USBFSD->UEP4_1_MOD; shift = 4u; break;
    case 4: reg = &USBFSD->UEP4_1_MOD; shift = 0u; break;
    case 2: reg = &USBFSD->UEP2_3_MOD; shift = 0u; break;
    case 3: reg = &USBFSD->UEP2_3_MOD; shift = 4u; break;
    case 5: reg = &USBFSD->UEP5_6_MOD; shift = 0u; break;
    case 6: reg = &USBFSD->UEP5_6_MOD; shift = 4u; break;
    case 7: reg = &USBFSD->UEP7_MOD; shift = 0u; break;
    default: return;
    }
    /* Preserve the other endpoint's nibble, explicitly disable BUF_MOD. */
    *reg = (uint8_t)((*reg & ~(0x0fu << shift)) |
                     ((uint32_t)ep_modes[ep] << shift));
}

static void update_nak_irq(void)
{
    bool needed = false;
    if (USBFSD->INT_EN & USBFS_UIE_TRANSFER) {
        for (uint8_t ep = 1u; ep < EP_COUNT; ++ep) {
            if ((ep_modes[ep] & MODE_TX) && !in_nak_notified[ep] &&
                (*tx_ctrl(ep) & USBFS_UEP_T_RES_MASK) == USBFS_UEP_T_RES_NAK) {
                needed = true;
                break;
            }
        }
    }
    if (needed) USBFSD->INT_EN |= USBFS_UIE_DEV_NAK;
    else USBFSD->INT_EN &= (uint8_t)~USBFS_UIE_DEV_NAK;
}

void usb_hw_rearm_in_nak(uint8_t ep)
{
    if (!ep || ep >= EP_COUNT) return;
    in_nak_notified[ep] = false;
    update_nak_irq();
}

void usb_hw_clear_endpoints(void)
{
    USBFSD->UEP4_1_MOD = 0u;
    USBFSD->UEP2_3_MOD = 0u;
    USBFSD->UEP5_6_MOD = 0u;
    USBFSD->UEP7_MOD = 0u;
    if ((USBFSD->INT_FG & USBFS_UIF_TRANSFER) &&
        (USBFSD->INT_ST & USBFS_UIS_ENDP_MASK) != 0u)
        USBFSD->INT_FG = USBFS_UIF_TRANSFER;
    for (uint8_t ep = 1u; ep < EP_COUNT; ++ep) {
        ep_tx_tog[ep] = 0u;
        ep_rx_tog[ep] = 0u;
        *tx_ctrl(ep) = USBFS_UEP_T_RES_NAK;
        *rx_ctrl(ep) = USBFS_UEP_R_RES_NAK;
        *tx_len_reg(ep) = 0u;
        *dma_reg(ep) = (uint32_t)(uintptr_t)ep_dma[ep - 1u];
        ep_modes[ep] = 0u;
        in_nak_notified[ep] = false;
        ep_mps[ep][0] = ep_mps[ep][1] = 0u;
    }
    update_nak_irq();
}

void usb_hw_reset(uint8_t ep0_mps)
{
    RCC_AHBPeriphClockCmd(RCC_AHBPeriph_USBFS, ENABLE);
    if (ep0_mps != 8u && ep0_mps != 16u && ep0_mps != 32u && ep0_mps != 64u)
        ep0_mps = PACKET_BYTES;
    ep0_packet_size = ep0_mps;
    ep_tx_tog[0] = 0u;
    ep_rx_tog[0] = 0u;
    USBFSD->DEV_ADDR = 0u;
    usb_hw_clear_endpoints();
    *dma_reg(0) = (uint32_t)(uintptr_t)ep0_dma;
    *tx_len_reg(0) = 0u;
    *tx_ctrl(0) = USBFS_UEP_T_RES_NAK;
    *rx_ctrl(0) = USBFS_UEP_R_RES_ACK;
    ep_modes[0] = MODE_TX | MODE_RX;
    ep_mps[0][0] = ep_mps[0][1] = ep0_mps;
    USBFSD->INT_FG = 0xffu;
    NVIC_ClearPendingIRQ(USBFS_IRQn);
}

void usb_hw_init(void)
{
    RCC_AHBPeriphClockCmd(RCC_AHBPeriph_USBFS, ENABLE);
    RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOA, ENABLE);
    RCC_USBFSCLKConfig(RCC_USBFSCLKSource_PLLCLK_Div3);
    RCC_USBCLK48MConfig(RCC_USBCLK48MCLKSource_PLLCLK);
    GPIO_InitTypeDef pins = {0};
    pins.GPIO_Pin = GPIO_Pin_11 | GPIO_Pin_12;
    pins.GPIO_Mode = GPIO_Mode_IN_FLOATING;
    pins.GPIO_Speed = GPIO_Speed_10MHz;
    GPIO_Init(GPIOA, &pins);
    NVIC_DisableIRQ(USBFS_IRQn);
    USBFSD->INT_EN = 0u;
    USBFSD->BASE_CTRL = USBFS_UC_RESET_SIE | USBFS_UC_CLR_ALL;
    for (volatile unsigned delay = 0; delay < 1440u; ++delay)
        __asm volatile("nop");
    USBFSD->BASE_CTRL = USBFS_UC_INT_BUSY | USBFS_UC_DMA_EN;
    USBFSD->UDEV_CTRL = USBFS_UD_PD_DIS;
    usb_hw_reset(PACKET_BYTES);
    USBFSD->INT_FG = 0xffu;
    NVIC_ClearPendingIRQ(USBFS_IRQn);
    NVIC_SetPriority(USBFS_IRQn, 0u);
}

void usb_hw_attach(bool enabled)
{
    RCC_AHBPeriphClockCmd(RCC_AHBPeriph_USBFS, ENABLE);
    NVIC_DisableIRQ(USBFS_IRQn);
    USBFSD->INT_EN = 0u;
    USBFSD->BASE_CTRL &= (uint8_t)~USBFS_UC_DEV_PU_EN;
    USBFSD->UDEV_CTRL = USBFS_UD_PD_DIS;
    USBFSD->INT_FG = 0xffu;
    NVIC_ClearPendingIRQ(USBFS_IRQn);
    if (!enabled) {
        return;
    }
    USBFSD->INT_EN = USBFS_UIE_BUS_RST | USBFS_UIE_TRANSFER | USBFS_UIE_SUSPEND;
    USBFSD->BASE_CTRL = USBFS_UC_INT_BUSY | USBFS_UC_DMA_EN | USBFS_UC_DEV_PU_EN;
    USBFSD->UDEV_CTRL = USBFS_UD_PD_DIS | USBFS_UD_PORT_EN;
    update_nak_irq();
    NVIC_EnableIRQ(USBFS_IRQn);
}

void usb_hw_config_endpoint(uint8_t address, uint8_t type, uint16_t mps)
{
    uint8_t ep = address & 0x0fu;
    bool in = (address & 0x80u) != 0u;
    if ((address & 0x70u) != 0u || ep == 0u || ep >= EP_COUNT ||
        (type != 2u && type != 3u) || mps == 0u || mps > PACKET_BYTES) return;
    uint8_t previous_mode = ep_modes[ep];
    uint8_t saved_tx_res = (uint8_t)(*tx_ctrl(ep) & USBFS_UEP_T_RES_MASK);
    *tx_ctrl(ep) = (uint8_t)(ep_tx_tog[ep] | USBFS_UEP_T_RES_NAK);
    if (!in && (previous_mode & MODE_TX) && !(previous_mode & MODE_RX)) {
        uint16_t pending = *tx_len_reg(ep);
        if (pending > PACKET_BYTES) pending = PACKET_BYTES;
        memcpy(ep_dma[ep - 1u] + PACKET_BYTES, ep_dma[ep - 1u], pending);
    }
    in_nak_notified[ep] = false;
    ep_mps[ep][in ? 1 : 0] = mps;
    ep_modes[ep] |= in ? MODE_TX : MODE_RX;
    dma_barrier();
    set_mode(ep);
    if (in) {
        ep_tx_tog[ep] = 0u;
        *tx_len_reg(ep) = 0u;
        *tx_ctrl(ep) = USBFS_UEP_T_RES_NAK; /* DATA0, no queued packet */
    } else {
        ep_rx_tog[ep] = 0u;
        *rx_ctrl(ep) = USBFS_UEP_R_RES_NAK; /* DATA0, core arms reception */
        *tx_ctrl(ep) = (uint8_t)(ep_tx_tog[ep] | saved_tx_res);
    }
    update_nak_irq();
}

void usb_hw_send(uint8_t ep, const uint8_t *data, uint16_t length)
{
    if (ep >= EP_COUNT || !(ep_modes[ep] & MODE_TX) ||
        length > ep_mps[ep][1] || (length != 0u && data == NULL)) return;
    volatile uint8_t *ctrl = tx_ctrl(ep);
    *ctrl = (uint8_t)(ep_tx_tog[ep] | USBFS_UEP_T_RES_NAK);
    if (length != 0u) memcpy(tx_buffer(ep), data, length);
    *tx_len_reg(ep) = length;
    dma_barrier();
    *ctrl = (uint8_t)(ep_tx_tog[ep] | USBFS_UEP_T_RES_ACK);
    if (ep != 0u) {
        in_nak_notified[ep] = false;
        update_nak_irq();
    }
}

void usb_hw_rx_arm(uint8_t ep, bool enabled)
{
    if (ep >= EP_COUNT || !(ep_modes[ep] & MODE_RX)) return;
    volatile uint8_t *ctrl = rx_ctrl(ep);
    dma_barrier();
    *ctrl = (uint8_t)(ep_rx_tog[ep] |
                      (enabled ? USBFS_UEP_R_RES_ACK : USBFS_UEP_R_RES_NAK));
}

void usb_hw_stall(uint8_t address, bool enabled)
{
    uint8_t ep = address & 0x0fu;
    bool in = (address & 0x80u) != 0u;
    if ((address & 0x70u) || ep >= EP_COUNT ||
        !(ep_modes[ep] & (in ? MODE_TX : MODE_RX))) return;
    volatile uint8_t *ctrl = in ? tx_ctrl(ep) : rx_ctrl(ep);
    if (enabled) {
        uint8_t tog = in ? ep_tx_tog[ep] : ep_rx_tog[ep];
        *ctrl = (uint8_t)(tog | USBFS_UEP_T_RES_STALL);
    } else {
        /* CLEAR_FEATURE(HALT) resets DATA0 in both software mirror and hardware. */
        bool pending = in && ((*ctrl & USBFS_UEP_T_RES_MASK) == USBFS_UEP_T_RES_ACK);
        if (in) ep_tx_tog[ep] = 0u;
        else ep_rx_tog[ep] = 0u;
        *ctrl = pending ? USBFS_UEP_T_RES_ACK : USBFS_UEP_T_RES_NAK;
        if (in && !pending) *tx_len_reg(ep) = 0u;
    }
    if (in) in_nak_notified[ep] = false;
    update_nak_irq();
}

void usb_hw_set_address(uint8_t address)
{
    USBFSD->DEV_ADDR = address & 0x7fu;
}

void usb_hw_ep0_setup(void)
{
    ep_tx_tog[0] = USBFS_UEP_T_TOG;
    ep_rx_tog[0] = USBFS_UEP_R_TOG;
    *tx_len_reg(0) = 0u;
    *tx_ctrl(0) = USBFS_UEP_T_TOG | USBFS_UEP_T_RES_NAK;
    *rx_ctrl(0) = USBFS_UEP_R_TOG | USBFS_UEP_R_RES_NAK;
    update_nak_irq();
}

void USBFS_IRQHandler(void) __attribute__((interrupt("WCH-Interrupt-fast")));
void USBFS_IRQHandler(void)
{
    uint8_t flags = USBFSD->INT_FG;
    if (flags & USBFS_UIF_BUS_RST) {
        usb_hw_reset(ep0_packet_size);
        USBFSD->INT_FG = flags;
        usb_core_bus_reset();
        return;
    }
    if (flags & USBFS_UIF_TRANSFER) {
        uint8_t status = USBFSD->INT_ST;
        uint8_t ep = status & USBFS_UIS_ENDP_MASK;
        uint8_t token = status & USBFS_UIS_TOKEN_MASK;
        /* SETUP is only valid on EP0; do not coerce stray unconfigured IN/OUT
         * traffic onto EP0 or it would corrupt EP0's DATA toggle. */
        if (token == USBFS_UIS_TOKEN_SETUP) ep = 0u;
        if (ep < EP_COUNT) {
            if (token == USBFS_UIS_TOKEN_SETUP) {
                uint8_t setup[8];
                uint16_t length = USBFSD->RX_LEN;
                dma_barrier();
                memcpy(setup, ep0_dma, sizeof(setup));
                usb_hw_ep0_setup();
                (void)length;
                usb_core_setup_received(setup);
            } else if (token == USBFS_UIS_TOKEN_OUT &&
                       !(status & USBFS_UIS_IS_NAK) &&
                       (status & USBFS_UIS_TOG_OK) && (ep_modes[ep] & MODE_RX)) {
                volatile uint8_t *ctrl = rx_ctrl(ep);
                uint16_t length = USBFSD->RX_LEN;
                if (length <= ep_mps[ep][0] && length <= PACKET_BYTES) {
                    uint8_t packet[PACKET_BYTES];
                    dma_barrier();
                    if (length != 0u) memcpy(packet, rx_buffer(ep), length);
                    /* Single atomic toggle+NAK write from software mirror. */
                    ep_rx_tog[ep] ^= USBFS_UEP_R_TOG;
                    *ctrl = (uint8_t)(ep_rx_tog[ep] | USBFS_UEP_R_RES_NAK);
                    dma_barrier();
                    usb_core_out_received(ep, packet, length);
                } else {
                    *ctrl = (uint8_t)(ep_rx_tog[ep] | USBFS_UEP_R_RES_NAK);
                    usb_hw_stall(ep, true);
                }
            } else if (token == USBFS_UIS_TOKEN_IN &&
                       (status & USBFS_UIS_IS_NAK) && ep != 0u &&
                       (ep_modes[ep] & MODE_TX)) {
                if (!in_nak_notified[ep] &&
                    (*tx_ctrl(ep) & USBFS_UEP_T_RES_MASK) == USBFS_UEP_T_RES_NAK) {
                    in_nak_notified[ep] = true;
                    update_nak_irq();
                    usb_core_in_nak(ep);
                }
            } else if (token == USBFS_UIS_TOKEN_IN &&
                       !(status & USBFS_UIS_IS_NAK) && (ep_modes[ep] & MODE_TX)) {
                volatile uint8_t *ctrl = tx_ctrl(ep);
                if ((*ctrl & USBFS_UEP_T_RES_MASK) == USBFS_UEP_T_RES_ACK) {
                    /* Flip software toggle and commit NAK+TOG in one write. */
                    ep_tx_tog[ep] ^= USBFS_UEP_T_TOG;
                    *ctrl = (uint8_t)(ep_tx_tog[ep] | USBFS_UEP_T_RES_NAK);
                    dma_barrier();
                    in_nak_notified[ep] = false;
                    usb_core_in_complete(ep);
                    update_nak_irq();
                }
            }
        }
        USBFSD->INT_FG = USBFS_UIF_TRANSFER;
    }
    if (flags & USBFS_UIF_SUSPEND) {
        USBFSD->INT_FG = USBFS_UIF_SUSPEND;
        usb_core_suspend((USBFSD->MIS_ST & USBFS_UMS_SUSPEND) != 0u);
    }
    uint8_t other = flags & (uint8_t)~(USBFS_UIF_TRANSFER | USBFS_UIF_SUSPEND);
    if (other != 0u) USBFSD->INT_FG = other;
}
