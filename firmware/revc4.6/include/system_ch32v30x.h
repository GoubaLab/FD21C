#ifndef FD21C_SYSTEM_CH32V30X_H
#define FD21C_SYSTEM_CH32V30X_H
#include <stdint.h>
extern uint32_t SystemCoreClock;
void SystemInit(void);
void SystemCoreClockUpdate(void);
#endif
