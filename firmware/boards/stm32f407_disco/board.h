/* STM32F407G-DISC1 board support: clocks, on-board pins and LEDs. */
#ifndef BOARD_H
#define BOARD_H

#include <stdbool.h>

#include "stm32f4xx_hal.h"

#define BOARD_NAME "stm32f407_disco"

/* USB OTG FS (CN5). Referenced by platform/stm32f4/usb/usbd_conf.c. */
#define VBUS_FS_Pin GPIO_PIN_9
#define VBUS_FS_GPIO_Port GPIOA
#define OTG_FS_DM_Pin GPIO_PIN_11
#define OTG_FS_DP_Pin GPIO_PIN_12

typedef enum
{
  BOARD_LED_GREEN,  /* LD4, PD12 */
  BOARD_LED_ORANGE, /* LD3, PD13 */
  BOARD_LED_RED,    /* LD5, PD14 */
  BOARD_LED_BLUE    /* LD6, PD15 */
} Board_Led;

/* HAL, 168 MHz system clock (48 MHz USB) and safe levels for on-board parts. */
void Board_Init(void);
void Board_LedSet(Board_Led led, bool on);
void Board_LedToggle(Board_Led led);

/* Fatal error: interrupts off, red LED on, halt. Used by the ST USB glue too. */
void Error_Handler(void);

#endif /* BOARD_H */
