#include "board.h"
#include "ch32v30x.h"

#define UART_RING_SIZE 2048u
#define UART_RING_MASK (UART_RING_SIZE - 1u)
#define RX_PAUSE_FREE 512u
#define RX_RESUME_FREE 768u
#define UART_FALLBACK_BAUD 115200u
#define IRQ_ENABLE_MASK 0x88u
#define SYSTICK_ENABLE_IRQ_HCLK_RELOAD 0x0fu

static uint8_t rx_ring[UART_RING_SIZE];
static uint8_t tx_ring[UART_RING_SIZE];
static volatile uint16_t rx_head, rx_tail, tx_head, tx_tail;
static volatile uint32_t milliseconds, uart_error_count;
static volatile uint8_t leds;
static bool rx_paused = true;
static bool uart_running;
static uint32_t uart_baud = BOARD_UART_BAUD;

uint32_t board_irq_save(void)
{
    uint32_t previous;
    /* WCH V4F global interrupt CSR; preserve both enable bits for nesting. */
    __asm volatile("csrrc %0, 0x800, %1\n\tfence.i"
                   : "=r"(previous) : "r"(IRQ_ENABLE_MASK) : "memory");
    return previous;
}

void board_irq_restore(uint32_t previous)
{
    /* Restore only the interrupt-enable bits, never unrelated CSR state. */
    __asm volatile("csrc 0x800, %0\n\tcsrs 0x800, %1"
                   : : "r"(IRQ_ENABLE_MASK),
                       "r"(previous & IRQ_ENABLE_MASK) : "memory");
}

static uint16_t ring_free(uint16_t head, uint16_t tail)
{
    return (uint16_t)((tail - head - 1u) & UART_RING_MASK);
}

bool board_target_present(void)
{
    return (GPIOC->INDR & GPIO_Pin_0) == 0u;
}

bool board_control_configured(void)
{
    return (GPIOC->INDR & GPIO_Pin_5) == 0u;
}

bool board_control_sleeping(void)
{
    return (GPIOC->INDR & GPIO_Pin_6) == 0u;
}

/* Caller excludes USART/SysTick writers. High TEN# stops CH341 -> MCU.
 * Keep 512 bytes for traffic already in flight; use hysteresis to avoid chatter. */
static void update_rx_flow(void)
{
    uint16_t free_bytes = ring_free(rx_head, rx_tail);
    if (!uart_running || board_control_sleeping() ||
        !board_control_configured() || free_bytes <= RX_PAUSE_FREE) {
        rx_paused = true;
    } else if (free_bytes >= RX_RESUME_FREE) {
        rx_paused = false;
    }
    if (rx_paused) GPIOB->BSHR = GPIO_Pin_14;
    else GPIOB->BCR = GPIO_Pin_14;
}

void board_set_leds(uint8_t mask)
{
    uint32_t irq = board_irq_save();
    leds = mask & (BOARD_LED_PWR | BOARD_LED_ACT);
    /* PA0/PA1 are active-high; set/reset in one register transaction. */
    GPIOA->BSHR = (uint32_t)leds | ((uint32_t)((~leds) & 3u) << 16);
    board_irq_restore(irq);
}

uint8_t board_led_mask(void) { return leds; }
uint32_t board_millis(void) { return milliseconds; }
uint32_t board_uart_errors(void) { return uart_error_count; }

static void gpio_mode(GPIO_TypeDef *port, uint16_t pins, GPIOMode_TypeDef mode)
{
    GPIO_InitTypeDef init = {0};
    init.GPIO_Pin = pins;
    init.GPIO_Speed = GPIO_Speed_10MHz;
    init.GPIO_Mode = mode;
    GPIO_Init(port, &init);
}

static void systick_start(void)
{
    SysTick->CTLR = 0u;
    SysTick->SR = 0u;
    SysTick->CMP = SystemCoreClock / 1000u - 1u;
    SysTick->CNT = 0u;
    NVIC_ClearPendingIRQ(SysTick_IRQn);
    NVIC_EnableIRQ(SysTick_IRQn);
    SysTick->CTLR = SYSTICK_ENABLE_IRQ_HCLK_RELOAD;
}

static void uart_start(void)
{
    USART_InitTypeDef config = {0};
    RCC_APB1PeriphClockCmd(RCC_APB1Periph_USART3, ENABLE);
    USART_Cmd(USART3, DISABLE);
    USART3->CTLR1 = 0u;
    USART3->CTLR2 = 0u;
    USART3->CTLR3 = 0u;
    config.USART_BaudRate = board_clock_ok() ? uart_baud : UART_FALLBACK_BAUD;
    config.USART_WordLength = USART_WordLength_8b;
    config.USART_StopBits = USART_StopBits_1;
    config.USART_Parity = USART_Parity_No;
    config.USART_Mode = USART_Mode_Rx | USART_Mode_Tx;
    /* RDY# gates our transmitter. TEN# is a GPIO, not peripheral RTS. */
    config.USART_HardwareFlowControl = USART_HardwareFlowControl_CTS;
    USART_Init(USART3, &config);
    (void)USART3->STATR;
    (void)USART3->DATAR;
    USART_ITConfig(USART3, USART_IT_RXNE, ENABLE);
    USART_ITConfig(USART3, USART_IT_ERR, ENABLE);
    if (tx_tail != tx_head) USART_ITConfig(USART3, USART_IT_TXE, ENABLE);
    USART_Cmd(USART3, ENABLE);
    NVIC_ClearPendingIRQ(USART3_IRQn);
    NVIC_EnableIRQ(USART3_IRQn);
    uart_running = true;
    update_rx_flow();
}

bool board_uart_set_baud(uint32_t baud)
{
    if (!board_clock_ok() && baud!=UART_FALLBACK_BAUD) return false;
    if (baud!=9600u && baud!=19200u && baud!=38400u && baud!=57600u &&
        baud!=115200u && baud!=921600u && baud!=1500000u && baud!=2000000u) return false;
    uint32_t irq=board_irq_save();
    if (uart_running && baud==uart_baud) {
        board_irq_restore(irq);
        return true;
    }
    if (!uart_running || tx_head!=tx_tail || rx_head!=rx_tail ||
        (USART3->STATR & USART_STATR_TC)==0u ||
        (USART3->STATR & USART_STATR_RXNE)!=0u) {
        board_irq_restore(irq);
        return false;
    }
    uart_baud=baud;
    uart_start();
    board_irq_restore(irq);
    return true;
}

void board_init(void)
{
    uint32_t irq = board_irq_save();
    RCC_APB2PeriphClockCmd(RCC_APB2Periph_AFIO | RCC_APB2Periph_GPIOA |
                          RCC_APB2Periph_GPIOB | RCC_APB2Periph_GPIOC |
                          RCC_APB2Periph_GPIOD, ENABLE);
    RCC_APB1PeriphClockCmd(RCC_APB1Periph_PWR, ENABLE);
    /* Set safe output latches before enabling the output drivers. */
    GPIOA->BCR = GPIO_Pin_0 | GPIO_Pin_1;
    GPIOB->BSHR = GPIO_Pin_14;
    gpio_mode(GPIOA, GPIO_Pin_0 | GPIO_Pin_1, GPIO_Mode_Out_PP);
    gpio_mode(GPIOB, GPIO_Pin_14, GPIO_Mode_Out_PP);
    gpio_mode(GPIOC, GPIO_Pin_0 | GPIO_Pin_5 | GPIO_Pin_6, GPIO_Mode_IN_FLOATING);
    gpio_mode(GPIOB, GPIO_Pin_10, GPIO_Mode_AF_PP);
    gpio_mode(GPIOB, GPIO_Pin_11 | GPIO_Pin_13, GPIO_Mode_IN_FLOATING);
    gpio_mode(GPIOB, GPIO_Pin_2, GPIO_Mode_IN_FLOATING);

    /* Unrouted pins are analog to avoid floating digital-input consumption.
     * Do not touch PA13/PA14/PA15/PB3/PB4 (debug), PD0/PD1 (crystal),
     * PA11/PA12 (USB), or any hardware-driven signal. No AFIO remap writes. */
    gpio_mode(GPIOA, GPIO_Pin_2 | GPIO_Pin_3 | GPIO_Pin_4 | GPIO_Pin_5 |
                    GPIO_Pin_6 | GPIO_Pin_7 | GPIO_Pin_8 | GPIO_Pin_9 |
                    GPIO_Pin_10, GPIO_Mode_AIN);
    gpio_mode(GPIOB, GPIO_Pin_0 | GPIO_Pin_1 | GPIO_Pin_5 | GPIO_Pin_6 |
                    GPIO_Pin_7 | GPIO_Pin_8 | GPIO_Pin_9 | GPIO_Pin_12 |
                    GPIO_Pin_15, GPIO_Mode_AIN);
    gpio_mode(GPIOC, GPIO_Pin_1 | GPIO_Pin_2 | GPIO_Pin_3 | GPIO_Pin_4 |
                    GPIO_Pin_7 | GPIO_Pin_8 | GPIO_Pin_9 | GPIO_Pin_10 |
                    GPIO_Pin_11 | GPIO_Pin_12 | GPIO_Pin_13 | GPIO_Pin_14 |
                    GPIO_Pin_15, GPIO_Mode_AIN);
    gpio_mode(GPIOD, GPIO_Pin_2, GPIO_Mode_AIN);

    NVIC_PriorityGroupConfig(NVIC_PriorityGroup_2);
    NVIC_SetPriority(USART3_IRQn, 0x40u);
    NVIC_SetPriority(SysTick_IRQn, 0xf0u);
    NVIC_SetPriority(EXTI9_5_IRQn, 0x20u);
    GPIO_EXTILineConfig(GPIO_PortSourceGPIOC, GPIO_PinSource6);
    EXTI->INTENR &= ~EXTI_Line6;
    EXTI->EVENR &= ~EXTI_Line6;
    EXTI->RTENR |= EXTI_Line6;
    EXTI->FTENR &= ~EXTI_Line6;
    EXTI->INTFR = EXTI_Line6;
    uart_start();
    systick_start();
    board_irq_restore(irq);
}

bool board_uart_read(uint8_t *byte)
{
    if (byte == NULL) return false;
    uint32_t irq = board_irq_save();
    if (rx_tail == rx_head) {
        board_irq_restore(irq);
        return false;
    }
    *byte = rx_ring[rx_tail];
    rx_tail = (uint16_t)((rx_tail + 1u) & UART_RING_MASK);
    update_rx_flow();
    board_irq_restore(irq);
    return true;
}

size_t board_uart_tx_free(void)
{
    uint32_t irq = board_irq_save();
    size_t result = ring_free(tx_head, tx_tail);
    board_irq_restore(irq);
    return result;
}

bool board_uart_write(const uint8_t *data, size_t length)
{
    if (length == 0u) return true;
    if (data == NULL || length >= UART_RING_SIZE) return false;
    /* Main-loop single producer; ISR is the sole consumer. Publish only after
     * copying, keeping RX interrupts live even while enqueuing large frames. */
    uint32_t irq = board_irq_save();
    uint16_t head = tx_head;
    bool room = length <= ring_free(head, tx_tail);
    board_irq_restore(irq);
    if (!room) return false;
    for (size_t i = 0; i < length; ++i) {
        tx_ring[head] = data[i];
        head = (uint16_t)((head + 1u) & UART_RING_MASK);
    }
    irq = board_irq_save();
    tx_head = head;
    if (uart_running) USART_ITConfig(USART3, USART_IT_TXE, ENABLE);
    board_irq_restore(irq);
    return true;
}

bool board_uart_tx_idle(void)
{
    uint32_t irq = board_irq_save();
    bool idle = tx_head == tx_tail &&
                (!uart_running || (USART3->STATR & USART_STATR_TC) != 0u);
    board_irq_restore(irq);
    return idle;
}

void USART3_IRQHandler(void)
{
    uint32_t status = USART3->STATR;
    if (status & (USART_STATR_RXNE | USART_STATR_ORE | USART_STATR_NE |
                  USART_STATR_FE | USART_STATR_PE)) {
        /* Required STATR then DATAR sequence clears reception/error flags. */
        uint8_t data = (uint8_t)USART3->DATAR;
        if (status & (USART_STATR_ORE | USART_STATR_NE |
                      USART_STATR_FE | USART_STATR_PE)) {
            ++uart_error_count;
        }
        /* ORE flags an earlier lost byte; DATAR still holds a valid byte unless NE/FE/PE is set. */
        if ((status & USART_STATR_RXNE) &&
            (status & (USART_STATR_NE | USART_STATR_FE | USART_STATR_PE)) == 0u) {
            uint16_t next = (uint16_t)((rx_head + 1u) & UART_RING_MASK);
            if (next == rx_tail) ++uart_error_count;
            else {
                rx_ring[rx_head] = data;
                rx_head = next;
            }
        }
        update_rx_flow();
    }
    if ((status & USART_STATR_TXE) && (USART3->CTLR1 & USART_CTLR1_TXEIE)) {
        if (tx_tail != tx_head) {
            USART3->DATAR = tx_ring[tx_tail];
            tx_tail = (uint16_t)((tx_tail + 1u) & UART_RING_MASK);
        } else {
            USART3->CTLR1 &= ~USART_CTLR1_TXEIE;
        }
    }
}

void SysTick_Handler(void)
{
    SysTick->SR = 0u;
    ++milliseconds;
    uint32_t irq = board_irq_save();
    update_rx_flow();
    board_irq_restore(irq);
}

void EXTI9_5_IRQHandler(void)
{
    /* Only line 6 is enabled by this board layer. Clock restoration is in
     * board_enter_stop(), before normal application interrupts are restored. */
    if (EXTI->INTFR & EXTI_Line6) EXTI->INTFR = EXTI_Line6;
}

void board_enter_stop(void)
{
    uint32_t irq = board_irq_save();
    if (!board_control_sleeping()) {
        board_irq_restore(irq);
        return;
    }
    GPIOB->BSHR = GPIO_Pin_14;
    rx_paused = true;
    uint8_t saved_leds = leds;
    board_set_leds(0u);
    SysTick->CTLR = 0u;
    NVIC_DisableIRQ(SysTick_IRQn);
    NVIC_ClearPendingIRQ(SysTick_IRQn);
    /* A word already loaded into the UART may be lost if CTS stopped it.
     * Never wait forever for a sleeping bridge. Host retries after resume. */
    uint32_t uart_status = USART3->STATR;
    if ((uart_status & USART_STATR_TC) == 0u ||
        (uart_status & (USART_STATR_RXNE | USART_STATR_ORE | USART_STATR_NE |
                        USART_STATR_FE | USART_STATR_PE)) != 0u)
        ++uart_error_count;
    USART_Cmd(USART3, DISABLE);
    uart_running = false;
    NVIC_DisableIRQ(USART3_IRQn);
    NVIC_ClearPendingIRQ(USART3_IRQn);
    RCC_APB1PeriphClockCmd(RCC_APB1Periph_USART3, DISABLE);
    RCC_AHBPeriphClockCmd(RCC_AHBPeriph_USBFS, DISABLE);

    /* EXTI event wakes even while the original interrupt-enable state is
     * masked. Clear the event latch BEFORE the final PC6 level check, then
     * issue only ONE WFE: an edge in the check/sleep window remains pending. */
    EXTI->INTFR = EXTI_Line6;
    NVIC_ClearPendingIRQ(EXTI9_5_IRQn);
    EXTI->INTENR |= EXTI_Line6;
    EXTI->EVENR |= EXTI_Line6;
    NVIC_EnableIRQ(EXTI9_5_IRQn);
    NVIC->SCTLR |= (1u << 3);  /* Enable WFITOWFE so _WFE() uses event wakeup. */
    _SEV();
    _WFE();
    if (board_control_sleeping()) {
        PWR->CTLR = (PWR->CTLR & ~PWR_CTLR_PDDS) | PWR_CTLR_LPDS;
        NVIC->SCTLR |= (1u << 2);
        _WFE();
        NVIC->SCTLR &= ~(1u << 2);
    }
    NVIC->SCTLR &= ~(1u << 3); /* Return the core to ordinary WFI semantics. */
    EXTI->INTENR &= ~EXTI_Line6;
    EXTI->EVENR &= ~EXTI_Line6;
    EXTI->INTFR = EXTI_Line6;
    NVIC_DisableIRQ(EXTI9_5_IRQn);
    NVIC_ClearPendingIRQ(EXTI9_5_IRQn);
    /* STOP shuts HSE/HSI/PLL and wakes on HSI. Do not service UART/USB IRQs
     * until the clock tree, baud and SysTick are restored. millis pauses. */
    board_clock_restore();
    uart_start();
    systick_start();
    board_set_leds(saved_leds);
    board_irq_restore(irq);
}
