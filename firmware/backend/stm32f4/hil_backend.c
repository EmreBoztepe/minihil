/* hil_backend.h on STM32F4 with the LL drivers: GPIO, DAC (PA4, PA5) and ADC1
 * single conversions. Which pins exist and which the board keeps for itself
 * comes from the board layer (Board_HilPinState). */
#include "hil_backend.h"

#include "board.h"
#include "stm32f4xx_ll_adc.h"
#include "stm32f4xx_ll_bus.h"
#include "stm32f4xx_ll_dac.h"
#include "stm32f4xx_ll_gpio.h"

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
  }
  return state;
}

void HilBackend_Release(uint8_t pin)
{
  const uint32_t dac = DacChannel(pin);
  if ((dac != NO_CHANNEL) && (LL_DAC_IsEnabled(DAC1, dac) != 0U))
  {
    LL_DAC_Disable(DAC1, dac);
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
