/* Test declarations only. The runner extracts the register struct verbatim
 * from the pinned WCH SDK and includes these stubs after it. */
#ifndef FD21C_MOCK_DEVICE_H
#define FD21C_MOCK_DEVICE_H
#include "ch32v30x_usb.h"
extern USBFSD_TypeDef mock_usb;
#define USBFSD (&mock_usb)
#define RCC_AHBPeriph_USBFS 0x1000u
#define RCC_APB2Periph_GPIOA 4u
#define RCC_USBFSCLKSource_PLLCLK_Div3 2u
#define RCC_USBCLK48MCLKSource_PLLCLK 0u
#define GPIO_Pin_11 0x0800u
#define GPIO_Pin_12 0x1000u
#define GPIO_Mode_IN_FLOATING 4u
#define GPIO_Speed_10MHz 1u
#define GPIOA ((void *)0x40010800u)
#define USBFS_IRQn 83u
#define ENABLE 1u
typedef struct { uint16_t GPIO_Pin; unsigned GPIO_Mode, GPIO_Speed; } GPIO_InitTypeDef;
void RCC_AHBPeriphClockCmd(unsigned, unsigned);
void RCC_APB2PeriphClockCmd(unsigned, unsigned);
void RCC_USBFSCLKConfig(unsigned);
void RCC_USBCLK48MConfig(unsigned);
void GPIO_Init(void *, GPIO_InitTypeDef *);
void NVIC_DisableIRQ(unsigned);
void NVIC_EnableIRQ(unsigned);
void NVIC_ClearPendingIRQ(unsigned);
void NVIC_SetPriority(unsigned, unsigned);
#endif
