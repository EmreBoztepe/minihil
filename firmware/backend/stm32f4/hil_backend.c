/* hil_backend.h on STM32F4 with the LL drivers: GPIO, DAC (PA4, PA5), ADC1
 * single conversions, PWM and edge capture on the timers. Which pins exist and which the board keeps for itself
 * comes from the board layer (Board_HilPinState). */
#include "hil_backend.h"

#include "board.h"
#include "stm32f4xx_ll_adc.h"
#include "stm32f4xx_ll_bus.h"
#include "stm32f4xx_ll_dac.h"
#include "stm32f4xx_ll_dma.h"
#include "stm32f4xx_ll_gpio.h"
#include "stm32f4xx_ll_rcc.h"
#include "stm32f4xx_ll_tim.h"

#define NO_CHANNEL 0xFFFFFFFFUL

/* EOC normally comes after 492 ADC clocks = 3936 CPU cycles (21 MHz ADC clock,
 * 480-cycle sampling); the bound only guards against a stuck converter. */
#define ADC_TIMEOUT_LOOPS 100000UL

/* Port of each pin code (PROTOCOL.md 8.5): A = 0 ... H = 7. */
static GPIO_TypeDef *const s_ports[8] = {GPIOA, GPIOB, GPIOC, GPIOD, GPIOE, GPIOF, GPIOG, GPIOH};

/* ADC1 input of each pin: PA0-PA7 = IN0-IN7, PB0-PB1 = IN8-IN9, PC0-PC5 = IN10-IN15. */
static const uint32_t s_adc_channels[16] = {
  LL_ADC_CHANNEL_0,  LL_ADC_CHANNEL_1,  LL_ADC_CHANNEL_2,  LL_ADC_CHANNEL_3,
  LL_ADC_CHANNEL_4,  LL_ADC_CHANNEL_5,  LL_ADC_CHANNEL_6,  LL_ADC_CHANNEL_7,
  LL_ADC_CHANNEL_8,  LL_ADC_CHANNEL_9,  LL_ADC_CHANNEL_10, LL_ADC_CHANNEL_11,
  LL_ADC_CHANNEL_12, LL_ADC_CHANNEL_13, LL_ADC_CHANNEL_14, LL_ADC_CHANNEL_15};

/* ---- Timers (PROTOCOL.md section 10) ------------------------------------ */

#define PIN(port, number) ((uint8_t)(((port) << 4) | (number)))
#define PORT_A 0U
#define PORT_B 1U
#define PORT_C 2U
#define PORT_E 4U

/* Each PWM pin has one fixed timer output, and no two pins share an output
 * (alternate functions: DS8626 table 9). TIM2 and TIM5 are kept for capture. */
typedef struct
{
  uint8_t pin;
  uint8_t timer;   /* Timer number, the id of HilBackend_TimerId. */
  uint8_t channel; /* 1..4 */
  uint8_t af;
  TIM_TypeDef *tim;
} PwmOutput;

static const PwmOutput s_pwm_outputs[] = {
  {PIN(PORT_E, 9U), 1U, 1U, LL_GPIO_AF_1, TIM1},   {PIN(PORT_E, 11U), 1U, 2U, LL_GPIO_AF_1, TIM1},
  {PIN(PORT_E, 13U), 1U, 3U, LL_GPIO_AF_1, TIM1},  {PIN(PORT_E, 14U), 1U, 4U, LL_GPIO_AF_1, TIM1},
  {PIN(PORT_B, 4U), 3U, 1U, LL_GPIO_AF_2, TIM3},   {PIN(PORT_B, 5U), 3U, 2U, LL_GPIO_AF_2, TIM3},
  {PIN(PORT_B, 0U), 3U, 3U, LL_GPIO_AF_2, TIM3},   {PIN(PORT_B, 1U), 3U, 4U, LL_GPIO_AF_2, TIM3},
  {PIN(PORT_B, 6U), 4U, 1U, LL_GPIO_AF_2, TIM4},   {PIN(PORT_B, 7U), 4U, 2U, LL_GPIO_AF_2, TIM4},
  {PIN(PORT_B, 8U), 4U, 3U, LL_GPIO_AF_2, TIM4},   {PIN(PORT_B, 9U), 4U, 4U, LL_GPIO_AF_2, TIM4},
  {PIN(PORT_C, 6U), 8U, 1U, LL_GPIO_AF_3, TIM8},   {PIN(PORT_C, 7U), 8U, 2U, LL_GPIO_AF_3, TIM8},
  {PIN(PORT_C, 8U), 8U, 3U, LL_GPIO_AF_3, TIM8},   {PIN(PORT_C, 9U), 8U, 4U, LL_GPIO_AF_3, TIM8},
  {PIN(PORT_E, 5U), 9U, 1U, LL_GPIO_AF_3, TIM9},   {PIN(PORT_E, 6U), 9U, 2U, LL_GPIO_AF_3, TIM9},
  {PIN(PORT_B, 14U), 12U, 1U, LL_GPIO_AF_9, TIM12}, {PIN(PORT_B, 15U), 12U, 2U, LL_GPIO_AF_9, TIM12},
};

/* Capture unit: a free-running 32-bit timer with two capture channels on the
 * same input, one per edge, each written to its ring by a circular DMA stream
 * (RM0090 table 42). The streams stay clear of the UART host link (DMA1 streams
 * 5 and 6), which rules out channels 1 and 2 of TIM2. */
typedef struct
{
  uint8_t timer;
  uint8_t af;
  uint8_t rise_pin;           /* Pin on the timer input of the rising edge channel. */
  uint8_t fall_pin;           /* Pin on the input of the falling edge channel. */
  TIM_TypeDef *tim;
  uint32_t rise_channel;
  uint32_t fall_channel;
  uint32_t dma_channel;
  uint32_t stream[2];         /* Rising, falling. */
  IRQn_Type irq[2];
} CaptureUnit;

#define RISE 0U
#define FALL 1U
#define CAPTURE_UNITS 2U
#define NO_PIN 0xFFU

static const CaptureUnit s_units[CAPTURE_UNITS] = {
  {.timer = 2U, .af = LL_GPIO_AF_1, .rise_pin = PIN(PORT_B, 10U), .fall_pin = PIN(PORT_B, 11U), .tim = TIM2,
   .rise_channel = LL_TIM_CHANNEL_CH3, .fall_channel = LL_TIM_CHANNEL_CH4, .dma_channel = LL_DMA_CHANNEL_3,
   .stream = {LL_DMA_STREAM_1, LL_DMA_STREAM_7}, .irq = {DMA1_Stream1_IRQn, DMA1_Stream7_IRQn}},
  {.timer = 5U, .af = LL_GPIO_AF_2, .rise_pin = PIN(PORT_A, 0U), .fall_pin = PIN(PORT_A, 1U), .tim = TIM5,
   .rise_channel = LL_TIM_CHANNEL_CH1, .fall_channel = LL_TIM_CHANNEL_CH2, .dma_channel = LL_DMA_CHANNEL_6,
   .stream = {LL_DMA_STREAM_2, LL_DMA_STREAM_4}, .irq = {DMA1_Stream2_IRQn, DMA1_Stream4_IRQn}},
};

/* Lowest priority: an interrupt only counts a full turn of a ring, which takes
 * at least 2.5 ms at 100 kHz. */
#define CAPTURE_IRQ_PRIORITY 15U

static volatile uint32_t s_edges[CAPTURE_UNITS][2][CAPTURE_RING_SIZE];
static volatile uint32_t s_turns[CAPTURE_UNITS][2]; /* Completed turns of each ring. */
static uint8_t s_capture_pin[CAPTURE_UNITS] = {NO_PIN, NO_PIN};
static uint32_t s_apb1_timer_hz;
static uint32_t s_apb2_timer_hz;

static const PwmOutput *FindPwm(uint8_t pin)
{
  for (size_t i = 0U; i < sizeof(s_pwm_outputs) / sizeof(s_pwm_outputs[0]); ++i)
  {
    if (s_pwm_outputs[i].pin == pin)
    {
      return &s_pwm_outputs[i];
    }
  }
  return NULL;
}

/* Index of the capture unit behind a pin, CAPTURE_UNITS if there is none. */
static uint32_t FindUnit(uint8_t pin)
{
  uint32_t i = 0U;
  while ((i < CAPTURE_UNITS) && (s_units[i].rise_pin != pin) && (s_units[i].fall_pin != pin))
  {
    ++i;
  }
  return i;
}

static GPIO_TypeDef *Port(uint8_t pin)
{
  return s_ports[(pin >> 4) & 0x07U];
}

static uint32_t Mask(uint8_t pin)
{
  return 1UL << (pin & 0x0FU);
}

static uint32_t AdcChannel(uint8_t pin)
{
  const uint8_t port = pin >> 4;
  const uint8_t number = pin & 0x0FU;
  if ((port == 0U) && (number <= 7U))
  {
    return s_adc_channels[number];
  }
  if ((port == 1U) && (number <= 1U))
  {
    return s_adc_channels[8U + number];
  }
  if ((port == 2U) && (number <= 5U))
  {
    return s_adc_channels[10U + number];
  }
  return NO_CHANNEL;
}

static uint32_t DacChannel(uint8_t pin)
{
  switch (pin)
  {
    case 0x04U: /* PA4 */
      return LL_DAC_CHANNEL_1;
    case 0x05U: /* PA5 */
      return LL_DAC_CHANNEL_2;
    default:
      return NO_CHANNEL;
  }
}

/* Per-stream flags in DMA_LISR/HISR, cleared through DMA_LIFCR/HIFCR. */
#define DMA_FLAG_TC 0x20U
#define DMA_FLAGS_ALL 0x3DU /* FEIF, DMEIF, TEIF, HTIF, TCIF */

static uint32_t DmaFlagShift(uint32_t stream)
{
  static const uint8_t shifts[4] = {0U, 6U, 16U, 22U};
  return shifts[stream & 3U];
}

static uint32_t DmaFlags(uint32_t stream)
{
  const uint32_t isr = (stream < 4U) ? DMA1->LISR : DMA1->HISR;
  return (isr >> DmaFlagShift(stream)) & DMA_FLAGS_ALL;
}

static void DmaClearFlags(uint32_t stream, uint32_t flags)
{
  if (stream < 4U)
  {
    DMA1->LIFCR = flags << DmaFlagShift(stream);
  }
  else
  {
    DMA1->HIFCR = flags << DmaFlagShift(stream);
  }
}

/* Alternate function output or input. The function is selected first, so the
 * pin never passes through another one. */
static void SetAlternate(uint8_t pin, uint32_t af)
{
  if ((pin & 0x0FU) < 8U)
  {
    LL_GPIO_SetAFPin_0_7(Port(pin), Mask(pin), af);
  }
  else
  {
    LL_GPIO_SetAFPin_8_15(Port(pin), Mask(pin), af);
  }
  LL_GPIO_SetPinMode(Port(pin), Mask(pin), LL_GPIO_MODE_ALTERNATE);
}

static void SetAnalog(uint8_t pin)
{
  LL_GPIO_SetPinMode(Port(pin), Mask(pin), LL_GPIO_MODE_ANALOG);
  LL_GPIO_SetPinPull(Port(pin), Mask(pin), LL_GPIO_PULL_NO);
}

void HilBackend_Init(void)
{
  LL_APB1_GRP1_EnableClock(LL_APB1_GRP1_PERIPH_DAC1);
  LL_APB2_GRP1_EnableClock(LL_APB2_GRP1_PERIPH_ADC1);

  /* ADC1: 84 MHz APB2 / 4 = 21 MHz (max 36 MHz), 12 bits, one channel per
   * software start. Enabled here so its 3 us start-up time is long over when
   * the first READ arrives. */
  LL_ADC_SetCommonClock(__LL_ADC_COMMON_INSTANCE(ADC1), LL_ADC_CLOCK_SYNC_PCLK_DIV4);
  LL_ADC_SetResolution(ADC1, LL_ADC_RESOLUTION_12B);
  LL_ADC_SetDataAlignment(ADC1, LL_ADC_DATA_ALIGN_RIGHT);
  LL_ADC_SetSequencersScanMode(ADC1, LL_ADC_SEQ_SCAN_DISABLE);
  LL_ADC_REG_SetTriggerSource(ADC1, LL_ADC_REG_TRIG_SOFTWARE);
  LL_ADC_REG_SetContinuousMode(ADC1, LL_ADC_REG_CONV_SINGLE);
  LL_ADC_REG_SetSequencerLength(ADC1, LL_ADC_REG_SEQ_SCAN_DISABLE);
  LL_ADC_REG_SetFlagEndOfConversion(ADC1, LL_ADC_REG_FLAG_EOC_UNITARY_CONV);
  LL_ADC_Enable(ADC1);

  LL_APB1_GRP1_EnableClock(LL_APB1_GRP1_PERIPH_TIM2 | LL_APB1_GRP1_PERIPH_TIM3 | LL_APB1_GRP1_PERIPH_TIM4 |
                           LL_APB1_GRP1_PERIPH_TIM5 | LL_APB1_GRP1_PERIPH_TIM12);
  LL_APB2_GRP1_EnableClock(LL_APB2_GRP1_PERIPH_TIM1 | LL_APB2_GRP1_PERIPH_TIM8 | LL_APB2_GRP1_PERIPH_TIM9);
  LL_AHB1_GRP1_EnableClock(LL_AHB1_GRP1_PERIPH_DMA1);

  /* Timers run at twice the APB clock unless the APB prescaler is 1. */
  LL_RCC_ClocksTypeDef clocks;
  LL_RCC_GetSystemClocksFreq(&clocks);
  s_apb1_timer_hz = clocks.PCLK1_Frequency * ((LL_RCC_GetAPB1Prescaler() == LL_RCC_APB1_DIV_1) ? 1U : 2U);
  s_apb2_timer_hz = clocks.PCLK2_Frequency * ((LL_RCC_GetAPB2Prescaler() == LL_RCC_APB2_DIV_1) ? 1U : 2U);
}

HilPinState HilBackend_PinInfo(uint8_t pin, uint8_t *caps)
{
  *caps = 0U;
  const HilPinState state = Board_HilPinState(pin);
  if (state == HIL_PIN_FREE)
  {
    *caps = HIL_CAP_GPIO;
    if (AdcChannel(pin) != NO_CHANNEL)
    {
      *caps |= HIL_CAP_ADC;
    }
    if (DacChannel(pin) != NO_CHANNEL)
    {
      *caps |= HIL_CAP_DAC;
    }
    if (FindPwm(pin) != NULL)
    {
      *caps |= HIL_CAP_PWM;
    }
    if (FindUnit(pin) < CAPTURE_UNITS)
    {
      *caps |= HIL_CAP_FREQ;
    }
  }
  return state;
}

/* Stops the timer and both DMA streams of a capture unit. */
static void StopCapture(uint32_t unit)
{
  const CaptureUnit *u = &s_units[unit];
  LL_TIM_DisableCounter(u->tim);
  LL_TIM_CC_DisableChannel(u->tim, u->rise_channel | u->fall_channel);
  WRITE_REG(u->tim->DIER, 0U);
  for (uint32_t edge = RISE; edge <= FALL; ++edge)
  {
    NVIC_DisableIRQ(u->irq[edge]);
    LL_DMA_DisableStream(DMA1, u->stream[edge]);
    while (LL_DMA_IsEnabledStream(DMA1, u->stream[edge]) != 0U)
    {
    }
    DmaClearFlags(u->stream[edge], DMA_FLAGS_ALL);
    NVIC_ClearPendingIRQ(u->irq[edge]);
  }
  s_capture_pin[unit] = NO_PIN;
}

void HilBackend_Release(uint8_t pin)
{
  const uint32_t dac = DacChannel(pin);
  if ((dac != NO_CHANNEL) && (LL_DAC_IsEnabled(DAC1, dac) != 0U))
  {
    LL_DAC_Disable(DAC1, dac);
  }
  if (FindPwm(pin) != NULL)
  {
    HilBackend_PwmStop(pin);
  }
  const uint32_t unit = FindUnit(pin);
  if ((unit < CAPTURE_UNITS) && (s_capture_pin[unit] == pin))
  {
    StopCapture(unit);
  }
  SetAnalog(pin);
}

void HilBackend_GpioInput(uint8_t pin, HilPull pull)
{
  static const uint32_t pulls[] = {
    [HIL_PULL_NONE] = LL_GPIO_PULL_NO, [HIL_PULL_UP] = LL_GPIO_PULL_UP, [HIL_PULL_DOWN] = LL_GPIO_PULL_DOWN};
  LL_GPIO_SetPinMode(Port(pin), Mask(pin), LL_GPIO_MODE_INPUT);
  LL_GPIO_SetPinPull(Port(pin), Mask(pin), pulls[pull]);
}

void HilBackend_GpioOutput(uint8_t pin, bool open_drain, bool level)
{
  GPIO_TypeDef *port = Port(pin);
  const uint32_t mask = Mask(pin);
  HilBackend_GpioWrite(pin, level);
  LL_GPIO_SetPinOutputType(port, mask, open_drain ? LL_GPIO_OUTPUT_OPENDRAIN : LL_GPIO_OUTPUT_PUSHPULL);
  LL_GPIO_SetPinSpeed(port, mask, LL_GPIO_SPEED_FREQ_LOW);
  LL_GPIO_SetPinPull(port, mask, LL_GPIO_PULL_NO);
  LL_GPIO_SetPinMode(port, mask, LL_GPIO_MODE_OUTPUT);
}

void HilBackend_GpioWrite(uint8_t pin, bool level)
{
  if (level)
  {
    LL_GPIO_SetOutputPin(Port(pin), Mask(pin));
  }
  else
  {
    LL_GPIO_ResetOutputPin(Port(pin), Mask(pin));
  }
}

bool HilBackend_GpioRead(uint8_t pin)
{
  return LL_GPIO_IsInputPinSet(Port(pin), Mask(pin)) != 0U;
}

void HilBackend_DacStart(uint8_t pin)
{
  const uint32_t channel = DacChannel(pin);
  SetAnalog(pin);
  /* Output buffer on: drives loads, but the output range narrows to about
   * 0.2 V ... VDDA - 0.2 V (DS8626, DAC characteristics). */
  LL_DAC_SetOutputBuffer(DAC1, channel, LL_DAC_OUTPUT_BUFFER_ENABLE);
  LL_DAC_DisableTrigger(DAC1, channel); /* DHR moves to the output on the next APB1 clock. */
  LL_DAC_ConvertData12RightAligned(DAC1, channel, 0U);
  LL_DAC_Enable(DAC1, channel);
}

void HilBackend_DacWrite(uint8_t pin, uint16_t value)
{
  LL_DAC_ConvertData12RightAligned(DAC1, DacChannel(pin), value);
}

void HilBackend_AdcStart(uint8_t pin)
{
  SetAnalog(pin);
}

bool HilBackend_AdcSample(uint8_t pin, uint16_t *value)
{
  const uint32_t channel = AdcChannel(pin);
  LL_ADC_REG_SetSequencerRanks(ADC1, LL_ADC_REG_RANK_1, channel);
  LL_ADC_SetChannelSamplingTime(ADC1, channel, LL_ADC_SAMPLINGTIME_480CYCLES);
  LL_ADC_REG_StartConversionSWStart(ADC1);
  for (uint32_t i = 0U; i < ADC_TIMEOUT_LOOPS; ++i)
  {
    if (LL_ADC_IsActiveFlag_EOCS(ADC1) != 0U)
    {
      *value = LL_ADC_REG_ReadConversionData12(ADC1); /* Reading DR clears EOC. */
      return true;
    }
  }
  return false;
}

uint8_t HilBackend_TimerId(uint8_t pin, uint8_t cap)
{
  return (cap == HIL_CAP_PWM) ? FindPwm(pin)->timer : s_units[FindUnit(pin)].timer;
}

uint32_t HilBackend_TimerClock(uint8_t pin, uint8_t cap)
{
  switch (HilBackend_TimerId(pin, cap))
  {
    case 1U:
    case 8U:
    case 9U:
      return s_apb2_timer_hz;
    default:
      return s_apb1_timer_hz;
  }
}

/* ---- PWM ---------------------------------------------------------------- */

static uint32_t PwmChannel(const PwmOutput *out)
{
  static const uint32_t channels[4] = {LL_TIM_CHANNEL_CH1, LL_TIM_CHANNEL_CH2, LL_TIM_CHANNEL_CH3,
                                       LL_TIM_CHANNEL_CH4};
  return channels[out->channel - 1U];
}

static void PwmSetCompare(const PwmOutput *out, uint16_t compare)
{
  (&out->tim->CCR1)[out->channel - 1U] = compare; /* CCR1..CCR4 are consecutive. */
}

void HilBackend_PwmStart(uint8_t pin, bool open_drain, const PwmTiming *timing)
{
  const PwmOutput *out = FindPwm(pin);
  TIM_TypeDef *tim = out->tim;
  const uint32_t channel = PwmChannel(out);

  if (LL_TIM_IsEnabledCounter(tim) == 0U)
  {
    LL_TIM_SetPrescaler(tim, timing->prescaler - 1U);
    LL_TIM_SetAutoReload(tim, timing->period - 1U);
    LL_TIM_EnableARRPreload(tim);
    LL_TIM_GenerateEvent_UPDATE(tim); /* Loads both and restarts the count. */
    if (IS_TIM_BREAK_INSTANCE(tim))
    {
      LL_TIM_EnableAllOutputs(tim);
    }
    LL_TIM_EnableCounter(tim);
  }
  /* Otherwise another channel already runs this timer at the same frequency. */

  LL_TIM_OC_DisablePreload(tim, channel); /* The first compare value acts at once. */
  PwmSetCompare(out, timing->compare);
  LL_TIM_OC_SetMode(tim, channel, LL_TIM_OCMODE_PWM1);
  LL_TIM_OC_SetPolarity(tim, channel, LL_TIM_OCPOLARITY_HIGH);
  LL_TIM_OC_EnablePreload(tim, channel);
  LL_TIM_CC_EnableChannel(tim, channel);

  LL_GPIO_SetPinOutputType(Port(pin), Mask(pin), open_drain ? LL_GPIO_OUTPUT_OPENDRAIN : LL_GPIO_OUTPUT_PUSHPULL);
  LL_GPIO_SetPinSpeed(Port(pin), Mask(pin), LL_GPIO_SPEED_FREQ_MEDIUM);
  LL_GPIO_SetPinPull(Port(pin), Mask(pin), LL_GPIO_PULL_NO);
  SetAlternate(pin, out->af);
}

void HilBackend_PwmWrite(uint8_t pin, const PwmTiming *timing)
{
  const PwmOutput *out = FindPwm(pin);
  /* All three registers are preloaded. Holding update events off while they are
   * written makes them take effect at the same period boundary. */
  LL_TIM_DisableUpdateEvent(out->tim);
  LL_TIM_SetPrescaler(out->tim, timing->prescaler - 1U);
  LL_TIM_SetAutoReload(out->tim, timing->period - 1U);
  PwmSetCompare(out, timing->compare);
  LL_TIM_EnableUpdateEvent(out->tim);
}

void HilBackend_PwmStop(uint8_t pin)
{
  const PwmOutput *out = FindPwm(pin);
  HilBackend_GpioInput(pin, HIL_PULL_NONE);
  LL_TIM_CC_DisableChannel(out->tim, PwmChannel(out));
  if ((out->tim->CCER & (TIM_CCER_CC1E | TIM_CCER_CC2E | TIM_CCER_CC3E | TIM_CCER_CC4E)) == 0U)
  {
    LL_TIM_DisableCounter(out->tim);
  }
}

/* ---- Edge capture ------------------------------------------------------- */

static uint32_t CaptureRegister(const CaptureUnit *u, uint32_t edge)
{
  const uint32_t channel = (edge == RISE) ? u->rise_channel : u->fall_channel;
  switch (channel)
  {
    case LL_TIM_CHANNEL_CH1:
      return (uint32_t)&u->tim->CCR1;
    case LL_TIM_CHANNEL_CH2:
      return (uint32_t)&u->tim->CCR2;
    case LL_TIM_CHANNEL_CH3:
      return (uint32_t)&u->tim->CCR3;
    default:
      return (uint32_t)&u->tim->CCR4;
  }
}

void HilBackend_CaptureStart(uint8_t pin, HilPull pull)
{
  const uint32_t unit = FindUnit(pin);
  const CaptureUnit *u = &s_units[unit];
  StopCapture(unit);

  HilBackend_GpioInput(pin, pull);
  SetAlternate(pin, u->af);

  for (uint32_t edge = RISE; edge <= FALL; ++edge)
  {
    LL_DMA_InitTypeDef dma;
    LL_DMA_StructInit(&dma);
    dma.PeriphOrM2MSrcAddress = CaptureRegister(u, edge);
    dma.MemoryOrM2MDstAddress = (uint32_t)(uintptr_t)s_edges[unit][edge];
    dma.Direction = LL_DMA_DIRECTION_PERIPH_TO_MEMORY;
    dma.Mode = LL_DMA_MODE_CIRCULAR;
    dma.PeriphOrM2MSrcIncMode = LL_DMA_PERIPH_NOINCREMENT;
    dma.MemoryOrM2MDstIncMode = LL_DMA_MEMORY_INCREMENT;
    dma.PeriphOrM2MSrcDataSize = LL_DMA_PDATAALIGN_WORD;
    dma.MemoryOrM2MDstDataSize = LL_DMA_MDATAALIGN_WORD;
    dma.NbData = CAPTURE_RING_SIZE;
    dma.Channel = u->dma_channel;
    dma.Priority = LL_DMA_PRIORITY_VERYHIGH;
    dma.FIFOMode = LL_DMA_FIFOMODE_DISABLE;
    if (LL_DMA_Init(DMA1, u->stream[edge], &dma) != SUCCESS)
    {
      Error_Handler();
    }
    s_turns[unit][edge] = 0U;
    LL_DMA_EnableIT_TC(DMA1, u->stream[edge]);
    NVIC_SetPriority(u->irq[edge], CAPTURE_IRQ_PRIORITY);
    NVIC_EnableIRQ(u->irq[edge]);
    LL_DMA_EnableStream(DMA1, u->stream[edge]);
  }

  /* Both channels listen to the input the pin belongs to: directly for its own
   * channel, crosswise (indirect) for the other. No filter, every edge. */
  const bool on_rise_input = (pin == u->rise_pin);
  LL_TIM_SetPrescaler(u->tim, 0U);
  LL_TIM_SetAutoReload(u->tim, 0xFFFFFFFFUL);
  LL_TIM_GenerateEvent_UPDATE(u->tim);
  LL_TIM_IC_Config(u->tim, u->rise_channel,
                   (on_rise_input ? LL_TIM_ACTIVEINPUT_DIRECTTI : LL_TIM_ACTIVEINPUT_INDIRECTTI) |
                     LL_TIM_ICPSC_DIV1 | LL_TIM_IC_FILTER_FDIV1 | LL_TIM_IC_POLARITY_RISING);
  LL_TIM_IC_Config(u->tim, u->fall_channel,
                   (on_rise_input ? LL_TIM_ACTIVEINPUT_INDIRECTTI : LL_TIM_ACTIVEINPUT_DIRECTTI) |
                     LL_TIM_ICPSC_DIV1 | LL_TIM_IC_FILTER_FDIV1 | LL_TIM_IC_POLARITY_FALLING);
  WRITE_REG(u->tim->SR, 0U);
  if (u->tim == TIM2)
  {
    LL_TIM_EnableDMAReq_CC3(u->tim);
    LL_TIM_EnableDMAReq_CC4(u->tim);
  }
  else
  {
    LL_TIM_EnableDMAReq_CC1(u->tim);
    LL_TIM_EnableDMAReq_CC2(u->tim);
  }
  LL_TIM_CC_EnableChannel(u->tim, u->rise_channel | u->fall_channel);
  LL_TIM_EnableCounter(u->tim);
  s_capture_pin[unit] = pin;
}

/* Edges stored since the start: whole turns of the ring plus the position in
 * the current one. Called with interrupts off. */
static uint32_t EdgeCount(uint32_t unit, uint32_t edge)
{
  const uint32_t stream = s_units[unit].stream[edge];
  uint32_t left = LL_DMA_GetDataLength(DMA1, stream);
  uint32_t turns = s_turns[unit][edge];
  if ((DmaFlags(stream) & DMA_FLAG_TC) != 0U)
  {
    /* A turn ended but its interrupt has not run: read the position again, it
     * may have been from before the end. */
    left = LL_DMA_GetDataLength(DMA1, stream);
    ++turns;
  }
  return turns * CAPTURE_RING_SIZE + (CAPTURE_RING_SIZE - left);
}

CaptureView HilBackend_CaptureView(uint8_t pin)
{
  const uint32_t unit = FindUnit(pin);
  CaptureView view = {.rise = s_edges[unit][RISE], .fall = s_edges[unit][FALL]};
  const uint32_t primask = __get_PRIMASK();
  __disable_irq();
  view.rise_count = EdgeCount(unit, RISE);
  view.fall_count = EdgeCount(unit, FALL);
  view.now = LL_TIM_GetCounter(s_units[unit].tim);
  __set_PRIMASK(primask);
  return view;
}

static void OnTurn(uint32_t unit, uint32_t edge)
{
  const uint32_t stream = s_units[unit].stream[edge];
  if ((DmaFlags(stream) & DMA_FLAG_TC) != 0U)
  {
    DmaClearFlags(stream, DMA_FLAG_TC);
    ++s_turns[unit][edge];
  }
}

/* Entries of the vector table (startup file), one per DMA stream in s_units. */
void DMA1_Stream1_IRQHandler(void);
void DMA1_Stream7_IRQHandler(void);
void DMA1_Stream2_IRQHandler(void);
void DMA1_Stream4_IRQHandler(void);

void DMA1_Stream1_IRQHandler(void)
{
  OnTurn(0U, RISE);
}

void DMA1_Stream7_IRQHandler(void)
{
  OnTurn(0U, FALL);
}

void DMA1_Stream2_IRQHandler(void)
{
  OnTurn(1U, RISE);
}

void DMA1_Stream4_IRQHandler(void)
{
  OnTurn(1U, FALL);
}
