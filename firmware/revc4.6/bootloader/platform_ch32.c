#include "platform.h"
#include "core.h"
#include "board.h"
#include "ch32v30x.h"
#include "ch32v30x_flash.h"

/* The pinned WCH standard Flash API uses 4KiB erase and 2-byte programming.
 * It returns bounded-wait status; this loader never uses its unbounded fast
 * page functions, option-byte functions, or whole-chip erase functions. */
#define FLASH_LIMIT 0x08020000u
#define TX_TIMEOUT_MS 500u
#define IRQ_ENABLE_MASK 0x88u

static bool in_range(uint32_t address, size_t length, uint32_t start, uint32_t end)
{
    return address >= start && address <= end && length <= (size_t)(end-address);
}

static bool mutable_range(uint32_t address, size_t length)
{
    return in_range(address,length,BOOT_APP_ADDRESS,BOOT_META_ADDRESS) ||
           in_range(address,length,BOOT_META_ADDRESS,FLASH_LIMIT);
}

bool boot_platform_init(void)
{
    board_init();
    board_set_leds(board_control_sleeping()?0u:BOARD_LED_PWR);
    /* USB peripherals were never enabled; no TARGET pull-up is asserted. */
    return board_clock_ok();
}

uint32_t boot_millis(void) { return board_millis(); }
bool boot_read_byte(uint8_t *byte) { return board_uart_read(byte); }

bool boot_write(const uint8_t *data, size_t length)
{
    if (!data || !length || length>FD_MAX_FRAME ||
        !board_control_configured() || board_control_sleeping()) return false;
    uint32_t started=board_millis();
    while (!board_uart_write(data,length)) {
        if ((uint32_t)(board_millis()-started)>=TX_TIMEOUT_MS ||
            !board_control_configured() || board_control_sleeping()) return false;
    }
    while (!board_uart_tx_idle()) {
        if ((uint32_t)(board_millis()-started)>=TX_TIMEOUT_MS ||
            !board_control_configured() || board_control_sleeping()) return false;
    }
    return true;
}

bool boot_read(uint32_t address, uint8_t *out, size_t length)
{
    if (!out || !mutable_range(address,length)) return false;
    const volatile uint8_t *source=(const volatile uint8_t *)(uintptr_t)address;
    for (size_t i=0; i<length; ++i) out[i]=source[i];
    return true;
}

bool boot_erase(uint32_t address, size_t length)
{
    if (!length || (address & (BOOT_PAGE_SIZE-1u)) ||
        (length & (BOOT_PAGE_SIZE-1u)) || !mutable_range(address,length) ||
        !board_clock_ok()) return false;
    bool ok=true;
    /* Host is stop-and-wait and has already delivered its complete frame.
     * Pause CH341 -> MCU during FPEC operations; no subsequent request is
     * permitted until our reply is fully received. Interrupts remain masked
     * only for the bounded flash call / read-back block. */
    uint32_t irq=board_irq_save();
    GPIOB->BSHR=GPIO_Pin_14;
    FLASH_Unlock();
    for (size_t offset=0; offset<length; offset+=BOOT_PAGE_SIZE) {
        FLASH_ClearFlag(FLASH_FLAG_EOP | FLASH_FLAG_WRPRTERR);
        if (FLASH_ErasePage(address+(uint32_t)offset)!=FLASH_COMPLETE) {
            ok=false; break;
        }
        const volatile uint32_t *p=(const volatile uint32_t *)(uintptr_t)(address+offset);
        for (size_t i=0; i<BOOT_PAGE_SIZE/4u; ++i) {
            if (p[i]!=UINT32_MAX) { ok=false; break; }
        }
        if (!ok) break;
    }
    FLASH_Lock();
    __asm volatile("fence.i" ::: "memory");
    board_irq_restore(irq);
    /* The next 1ms SysTick restores TEN# through board.c's flow handler. */
    return ok;
}

bool boot_program(uint32_t address, const uint8_t *data, size_t length)
{
    if (!data || !length || (address&1u) || (length&1u) ||
        !mutable_range(address,length) || !board_clock_ok()) return false;
    bool ok=true;
    uint32_t irq=board_irq_save();
    GPIOB->BSHR=GPIO_Pin_14;
    FLASH_Unlock();
    for (size_t offset=0; offset<length; offset+=2u) {
        uint16_t value=(uint16_t)data[offset] | (uint16_t)((uint16_t)data[offset+1u]<<8);
        volatile uint16_t *p=(volatile uint16_t *)(uintptr_t)(address+offset);
        if ((*p & value)!=value) { ok=false; break; }
        FLASH_ClearFlag(FLASH_FLAG_EOP | FLASH_FLAG_WRPRTERR);
        if (FLASH_ProgramHalfWord(address+(uint32_t)offset,value)!=FLASH_COMPLETE || *p!=value) {
            ok=false; break;
        }
    }
    FLASH_Lock();
    __asm volatile("fence.i" ::: "memory");
    board_irq_restore(irq);
    return ok;
}

void boot_reset(void)
{
    (void)board_irq_save();
    GPIOB->BSHR=GPIO_Pin_14;
    NVIC_SystemReset();
    for (;;) { }
}

/* WCH's official CHV30x_IAP uses a Software interrupt before its jump to the
 * relocated application's _start. This ensures machine context even when
 * main runs in user mode. App startup installs its own gp, sp and mtvec and
 * executes mret to its main. There is no C return through the old stack.
 * QingKeV4 manual section 8.3 (page 35) defines CSR 0x800 (gintenr) as
 * aliases of mstatus.MIE/MPIE, not a separate interrupt latch. The pinned
 * startup's csrw mstatus,0x6088 therefore re-enables both after this mask.
 * Manual: wch.cn/uploads/file/20220411/1649641123177990.pdf
 * Reference: openwch/ch32v307, EVT/EXAM/IAP/USB_UART/CHV30x_IAP/User/
 * ch32v30x_it.c blob 12a37662bb3fa94f016b2b9bcb9591b5a316e3d9. */
void SW_Handler(void) __attribute__((interrupt("WCH-Interrupt-fast")));
void SW_Handler(void)
{
    __asm volatile("csrc 0x800, %0\n\tfence.i\n\tli a6, 0x08004000\n\tjr a6"
                   : : "r"(IRQ_ENABLE_MASK) : "a6", "memory");
    __builtin_unreachable();
}

void boot_jump_app(void)
{
    uint32_t irq=board_irq_save();
    (void)irq;
    GPIOB->BSHR=GPIO_Pin_14;
    SysTick->CTLR=0u;
    SysTick->SR=0u;
    USART3->CTLR1=0u;
    USART3->CTLR2=0u;
    USART3->CTLR3=0u;
    RCC_APB1PeriphClockCmd(RCC_APB1Periph_USART3,DISABLE);
    EXTI->INTENR=0u;
    EXTI->EVENR=0u;
    EXTI->INTFR=UINT32_MAX;
    for (unsigned i=0; i<8u; ++i) {
        NVIC->IRER[i]=UINT32_MAX;
        NVIC->IPRR[i]=UINT32_MAX;
    }
    NVIC->ITHRESDR=0u;
    NVIC_EnableIRQ(Software_IRQn);
    NVIC_SetPendingIRQ(Software_IRQn);
    /* New app's board_init restores all GPIO/UART state after SystemInit. */
    board_irq_restore(IRQ_ENABLE_MASK);
    for (;;) { }
}
