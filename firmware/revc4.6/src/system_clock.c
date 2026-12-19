#include "board.h"
#include "ch32v30x.h"

/* FD21C RevC4.6 has CH32V305RB, an 8MHz crystal and D8C PLL encoding.
 * Clock writes follow WCH's D8C SystemInit/144MHz example. All readiness
 * waits are bounded so a missing crystal cannot hang before main(). */
#if !defined(CH32V30x_D8C) || HSE_VALUE != 8000000
#error "FD21C RevC4.6 requires CH32V30x_D8C and HSE_VALUE=8000000"
#endif
#define CLOCK_WAIT_LIMIT 1000000u
uint32_t SystemCoreClock = HSI_VALUE;
/* The vendor clock helper uses the external SystemCoreClock only. */
static volatile bool clock_ready;

static bool wait_bits(volatile uint32_t *reg, uint32_t mask, uint32_t value)
{
    for (uint32_t i = 0; i < CLOCK_WAIT_LIMIT; ++i) {
        if ((*reg & mask) == value) return true;
    }
    return false;
}

static bool select_hsi(void)
{
    RCC->CTLR |= RCC_HSION;
    if (!wait_bits(&RCC->CTLR, RCC_HSIRDY, RCC_HSIRDY)) return false;
    RCC->CFGR0 &= ~RCC_SW;
    if (!wait_bits(&RCC->CFGR0, RCC_SWS, 0u)) return false;
    RCC->CFGR0 &= ~(RCC_HPRE | RCC_PPRE1 | RCC_PPRE2);
    RCC->CTLR &= ~(RCC_PLLON | RCC_HSEON | RCC_CSSON);
    SystemCoreClock = HSI_VALUE;
    return wait_bits(&RCC->CTLR, RCC_PLLRDY, 0u);
}

void board_clock_restore(void)
{
    clock_ready = false;
    if (!select_hsi()) return; /* HSI is already required to execute reset. */
    RCC->CTLR &= ~(RCC_PLL2ON | RCC_PLL3ON | RCC_HSEBYP);
    RCC->CFGR2 = 0u; /* HSE -> PREDIV1 /1; USB48 from main PLL. */
    RCC->CTLR |= RCC_HSEON;
    if (!wait_bits(&RCC->CTLR, RCC_HSERDY, RCC_HSERDY)) goto fallback;

    RCC->CFGR0 = (RCC->CFGR0 & ~(RCC_PLLSRC | RCC_PLLXTPRE |
                        RCC_PLLMULL | RCC_HPRE | RCC_PPRE1 | RCC_PPRE2)) |
                 RCC_PLLSRC_HSE | RCC_PLLXTPRE_HSE |
                 RCC_PLLMULL18_EXTEN | RCC_PPRE1_DIV2;
    RCC->CTLR |= RCC_PLLON;
    if (!wait_bits(&RCC->CTLR, RCC_PLLRDY, RCC_PLLRDY)) goto fallback;
    RCC->CFGR0 = (RCC->CFGR0 & ~RCC_SW) | RCC_SW_PLL;
    if (!wait_bits(&RCC->CFGR0, RCC_SWS, RCC_SWS_PLL)) goto fallback;
    SystemCoreClock = BOARD_CPU_HZ;
    RCC_USBFSCLKConfig(RCC_USBFSCLKSource_PLLCLK_Div3);
    RCC_USBCLK48MConfig(RCC_USBCLK48MCLKSource_PLLCLK);
    clock_ready = true;
    return;
fallback:
    (void)select_hsi();
}

void SystemInit(void)
{
    /* No interrupt source or application peripheral has been enabled yet. */
    RCC->CTLR |= RCC_HSION;
    RCC->CFGR0 &= 0xF0FF0000u;
    RCC->CTLR &= 0xFEF6FFFFu;
    RCC->CTLR &= 0xFFFBFFFFu;
    RCC->CFGR0 &= 0xFF00FFFFu;
    RCC->CTLR &= 0xEBFFFFFFu;
    RCC->INTR = 0x00FF0000u;
    RCC->CFGR2 = 0u;
    board_clock_restore();
}

bool board_clock_ok(void)
{
    return clock_ready && (RCC->CTLR & (RCC_HSERDY | RCC_PLLRDY)) ==
                         (RCC_HSERDY | RCC_PLLRDY) &&
           (RCC->CFGR0 & RCC_SWS) == RCC_SWS_PLL;
}

void SystemCoreClockUpdate(void)
{
    /* This board supports only the two deliberately configured states. */
    SystemCoreClock = board_clock_ok() ? BOARD_CPU_HZ : HSI_VALUE;
}
