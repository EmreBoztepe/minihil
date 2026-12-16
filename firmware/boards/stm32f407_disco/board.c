#include "board.h"

#include <string.h>

#include "clock.h"
#include "device_info.h"

static const uint16_t s_led_pins[] = {
  [BOARD_LED_GREEN] = GPIO_PIN_12,
  [BOARD_LED_ORANGE] = GPIO_PIN_13,
  [BOARD_LED_RED] = GPIO_PIN_14,
  [BOARD_LED_BLUE] = GPIO_PIN_15,
};

/* HSE 8 MHz -> PLL (M=8, N=336, P=2, Q=7): SYSCLK 168 MHz, USB 48 MHz,
 * APB1 42 MHz (timers 84 MHz), APB2 84 MHz (timers 168 MHz). */
static void ClockInit(void)
{
  RCC_OscInitTypeDef osc = {0};
  RCC_ClkInitTypeDef clk = {0};

  __HAL_RCC_PWR_CLK_ENABLE();
  __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE1);

  osc.OscillatorType = RCC_OSCILLATORTYPE_HSE;
  osc.HSEState = RCC_HSE_ON;
  osc.PLL.PLLState = RCC_PLL_ON;
  osc.PLL.PLLSource = RCC_PLLSOURCE_HSE;
  osc.PLL.PLLM = 8U;
  osc.PLL.PLLN = 336U;
  osc.PLL.PLLP = RCC_PLLP_DIV2;
  osc.PLL.PLLQ = 7U;
  if (HAL_RCC_OscConfig(&osc) != HAL_OK)
  {
    Error_Handler();
  }

  clk.ClockType = RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_SYSCLK | RCC_CLOCKTYPE_PCLK1 | RCC_CLOCKTYPE_PCLK2;
  clk.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
  clk.AHBCLKDivider = RCC_SYSCLK_DIV1;
  clk.APB1CLKDivider = RCC_HCLK_DIV4;
  clk.APB2CLKDivider = RCC_HCLK_DIV2;
  if (HAL_RCC_ClockConfig(&clk, FLASH_LATENCY_5) != HAL_OK)
  {
    Error_Handler();
  }
}

static void GpioInit(void)
{
  GPIO_InitTypeDef pin = {0};

  __HAL_RCC_GPIOA_CLK_ENABLE();
  __HAL_RCC_GPIOB_CLK_ENABLE();
  __HAL_RCC_GPIOC_CLK_ENABLE();
  __HAL_RCC_GPIOD_CLK_ENABLE();
  __HAL_RCC_GPIOE_CLK_ENABLE();
  __HAL_RCC_GPIOH_CLK_ENABLE();

  /* Set output levels before switching the pins to output mode. */
  /* PE3: LIS3DSH chip select, high = deselected, so PA5-PA7 stay free for HIL use. */
  HAL_GPIO_WritePin(GPIOE, GPIO_PIN_3, GPIO_PIN_SET);
  /* PC0: OTG_FS power switch, high = off (the board acts as a USB device). */
  HAL_GPIO_WritePin(GPIOC, GPIO_PIN_0, GPIO_PIN_SET);
  /* PD4: CS43L22 audio codec reset, low = codec held in reset. LEDs off. */
  HAL_GPIO_WritePin(GPIOD, GPIO_PIN_4 | GPIO_PIN_12 | GPIO_PIN_13 | GPIO_PIN_14 | GPIO_PIN_15, GPIO_PIN_RESET);

  pin.Mode = GPIO_MODE_OUTPUT_PP;
  pin.Pull = GPIO_NOPULL;
  pin.Speed = GPIO_SPEED_FREQ_LOW;

  pin.Pin = GPIO_PIN_3;
  HAL_GPIO_Init(GPIOE, &pin);
  pin.Pin = GPIO_PIN_0;
  HAL_GPIO_Init(GPIOC, &pin);
  pin.Pin = GPIO_PIN_4 | GPIO_PIN_12 | GPIO_PIN_13 | GPIO_PIN_14 | GPIO_PIN_15;
  HAL_GPIO_Init(GPIOD, &pin);
}

void Board_Init(void)
{
  HAL_Init();
  ClockInit();
  GpioInit();
}

void Board_LedSet(Board_Led led, bool on)
{
  HAL_GPIO_WritePin(GPIOD, s_led_pins[led], on ? GPIO_PIN_SET : GPIO_PIN_RESET);
}

void Board_LedToggle(Board_Led led)
{
  HAL_GPIO_TogglePin(GPIOD, s_led_pins[led]);
}

void Error_Handler(void)
{
  __disable_irq();
  HAL_GPIO_WritePin(GPIOD, s_led_pins[BOARD_LED_RED], GPIO_PIN_SET);
  for (;;)
  {
  }
}

/* ---- HIL pins (PROTOCOL.md section 10) --------------------------------- */

#if !defined(MINIHIL_HOST_LINK_USB)
#error "MINIHIL_HOST_LINK_USB must be defined by the build"
#endif

#define PINS(...) ((uint16_t)(__VA_ARGS__))
#define P(n) (1U << (n))

/* LQFP100: ports A-E complete, port H only PH0/PH1. F, G and I not bonded. */
static const uint16_t s_present[8] = {0xFFFFU, 0xFFFFU, 0xFFFFU, 0xFFFFU, 0xFFFFU, 0U, 0U, PINS(P(0) | P(1))};

static const uint16_t s_reserved[8] = {
#if MINIHIL_HOST_LINK_USB
  /* PA9 VBUS, PA11 DM, PA12 DP; PA13 SWDIO, PA14 SWCLK. */
  [0] = PINS(P(9) | P(11) | P(12) | P(13) | P(14)),
#else
  /* PA2 USART2 TX, PA3 USART2 RX; PA13 SWDIO, PA14 SWCLK. */
  [0] = PINS(P(2) | P(3) | P(13) | P(14)),
#endif
  [2] = PINS(P(0)),                                  /* PC0: OTG_FS power switch, kept off */
  [3] = PINS(P(4) | P(12) | P(13) | P(14) | P(15)), /* PD4 codec reset, PD12-PD15 LEDs */
  [4] = PINS(P(3)),                                  /* PE3: accelerometer chip select */
  [7] = PINS(P(0) | P(1)),                           /* PH0, PH1: 8 MHz crystal */
};

HilPinState Board_HilPinState(uint8_t pin)
{
  const uint8_t port = pin >> 4;
  const uint16_t mask = (uint16_t)(1U << (pin & 0x0FU));
  if ((port >= 8U) || ((s_present[port] & mask) == 0U))
  {
    return HIL_PIN_ABSENT;
  }
  if ((s_reserved[port] & mask) != 0U)
  {
    return HIL_PIN_RESERVED;
  }
  return HIL_PIN_FREE;
}

/* ---- Time base and device identity ------------------------------------ */

uint32_t Clock_Millis(void)
{
  return HAL_GetTick(); /* SysTick, 1 kHz */
}

uint16_t DeviceInfo_BoardId(void)
{
  return BOARD_ID;
}

void DeviceInfo_ReadUid(uint8_t uid[DEVICE_INFO_UID_SIZE])
{
  /* 96-bit unique ID in system memory (RM0090 section 39.1). */
  memcpy(uid, (const void *)UID_BASE, DEVICE_INFO_UID_SIZE);
}

/* ---- Runtime hooks ---------------------------------------------------- */

/* Linked with -nostartfiles (startup_*.s is the entry point), so crti.o is not
 * linked and newlib's __libc_init_array still needs this hook. */
void _init(void);
void _init(void)
{
}

/* ---- HAL hooks -------------------------------------------------------- */

void HAL_MspInit(void)
{
  __HAL_RCC_SYSCFG_CLK_ENABLE();
  __HAL_RCC_PWR_CLK_ENABLE();
  HAL_NVIC_SetPriorityGrouping(NVIC_PRIORITYGROUP_0);
}

/* ---- Interrupt handlers ----------------------------------------------- */

void NMI_Handler(void)
{
  Error_Handler();
}

void HardFault_Handler(void)
{
  Error_Handler();
}

void MemManage_Handler(void)
{
  Error_Handler();
}

void BusFault_Handler(void)
{
  Error_Handler();
}

void UsageFault_Handler(void)
{
  Error_Handler();
}

void SVC_Handler(void)
{
}

void DebugMon_Handler(void)
{
}

void PendSV_Handler(void)
{
}

void SysTick_Handler(void)
{
  HAL_IncTick();
}
