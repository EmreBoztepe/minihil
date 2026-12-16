/* STM32F407G-DISC1 board support: clocks, on-board pins and LEDs. */
#ifndef BOARD_H
#define BOARD_H

#include <stdbool.h>
#include <stdint.h>

#include "hil_backend.h"
#include "stm32f4xx_hal.h"

#define BOARD_NAME "stm32f407_disco"
/* board_id reported by GET_INFO (docs/PROTOCOL.md section 10). */
#define BOARD_ID 0x0001U

/* Host link over UART (default, MINIHIL_HOST_LINK=uart), used by
 * platform/stm32f4/host_uart.c. USART2: PA2 = TX, PA3 = RX (AF7), 8N1.
 * Connect a 3.3 V USB-UART adapter (or an ST-LINK VCP) crosswise: adapter RX to PA2,
 * adapter TX to PA3, GND to GND. These are the ST-LINK VCP pins on Nucleo boards.
 * DMA1 channel 4: stream 5 = USART2_RX, stream 6 = USART2_TX (RM0090 table 42).
 * Expanded only where the LL headers are included. */
#define BOARD_HOST_UART USART2
#define BOARD_HOST_UART_BAUD 921600U
#define BOARD_HOST_UART_CLK_ENABLE() LL_APB1_GRP1_EnableClock(LL_APB1_GRP1_PERIPH_USART2)
#define BOARD_HOST_UART_GPIO GPIOA
#define BOARD_HOST_UART_PINS (LL_GPIO_PIN_2 | LL_GPIO_PIN_3)
#define BOARD_HOST_UART_AF LL_GPIO_AF_7
#define BOARD_HOST_UART_DMA DMA1
#define BOARD_HOST_UART_DMA_CLK_ENABLE() LL_AHB1_GRP1_EnableClock(LL_AHB1_GRP1_PERIPH_DMA1)
#define BOARD_HOST_UART_DMA_CHANNEL LL_DMA_CHANNEL_4
#define BOARD_HOST_UART_RX_STREAM LL_DMA_STREAM_5
#define BOARD_HOST_UART_TX_STREAM LL_DMA_STREAM_6

/* USB OTG FS (CN5), host link alternative (MINIHIL_HOST_LINK=usb).
 * Referenced by platform/stm32f4/usb/usbd_conf.c. */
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

/* Which pins exist on the board and which it keeps for itself: host link,
 * SWD, crystal, LEDs and control pins of on-board chips (PROTOCOL.md 10).
 * pin is a protocol pin code. */
HilPinState Board_HilPinState(uint8_t pin);

/* Fatal error: interrupts off, red LED on, halt. Used by the ST USB glue too. */
void Error_Handler(void);

#endif /* BOARD_H */
