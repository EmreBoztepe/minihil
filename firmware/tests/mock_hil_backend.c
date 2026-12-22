#include "mock_hil_backend.h"

#include <assert.h>
#include <string.h>

static MockPin s_pins[MOCK_PIN_COUNT];
static uint32_t s_writes;

void MockBackend_Reset(void)
{
  memset(s_pins, 0, sizeof(s_pins));
  s_writes = 0U;
}

MockPin *MockBackend_Pin(uint8_t pin)
{
  assert(pin < MOCK_PIN_COUNT);
  return &s_pins[pin];
}

uint32_t MockBackend_Writes(void)
{
  return s_writes;
}

void HilBackend_Init(void)
{
}

HilPinState HilBackend_PinInfo(uint8_t pin, uint8_t *caps)
{
  const uint8_t port = pin >> 4;
  const uint8_t number = pin & 0x0FU;
  *caps = 0U;
  if (port > 4U)
  {
    return HIL_PIN_ABSENT;
  }
  if ((pin == 0x0DU) || (pin == 0x0EU) || (pin == 0x20U) || ((port == 3U) && (number >= 12U)))
  {
    return HIL_PIN_RESERVED;
  }
  *caps = HIL_CAP_GPIO;
  if (((port == 0U) && (number <= 7U)) || ((port == 1U) && (number <= 1U)) || ((port == 2U) && (number <= 5U)))
  {
    *caps |= HIL_CAP_ADC;
  }
  if ((pin == 0x04U) || (pin == 0x05U))
  {
    *caps |= HIL_CAP_DAC;
  }
  if ((pin == 0x49U) || (pin == 0x4BU) || (pin == 0x10U) || (pin == 0x11U) || (pin == 0x02U))
  {
    *caps |= HIL_CAP_PWM;
  }
  if ((pin == 0x1BU) || (pin == 0x00U) || (pin == 0x01U))
  {
    *caps |= HIL_CAP_FREQ;
  }
  return HIL_PIN_FREE;
}

/* Every other call must only reach pins the channel manager validated. */
static MockPin *Checked(uint8_t pin, uint8_t needed)
{
  uint8_t caps = 0U;
  assert(HilBackend_PinInfo(pin, &caps) == HIL_PIN_FREE);
  assert((caps & needed) == needed);
  ++s_writes;
  return &s_pins[pin];
}

void HilBackend_Release(uint8_t pin)
{
  MockPin *p = Checked(pin, 0U);
  p->mode = MOCK_MODE_RELEASED;
  p->pull = HIL_PULL_NONE;
  p->dac = 0U;
}

void HilBackend_GpioInput(uint8_t pin, HilPull pull)
{
  MockPin *p = Checked(pin, HIL_CAP_GPIO);
  p->mode = MOCK_MODE_INPUT;
  p->pull = pull;
}

void HilBackend_GpioOutput(uint8_t pin, bool open_drain, bool level)
{
  MockPin *p = Checked(pin, HIL_CAP_GPIO);
  p->mode = MOCK_MODE_OUTPUT;
  p->pull = HIL_PULL_NONE;
  p->open_drain = open_drain;
  p->level = level;
}

void HilBackend_GpioWrite(uint8_t pin, bool level)
{
  MockPin *p = Checked(pin, HIL_CAP_GPIO);
  assert(p->mode == MOCK_MODE_OUTPUT);
  p->level = level;
}

bool HilBackend_GpioRead(uint8_t pin)
{
  const MockPin *p = &s_pins[pin];
  if ((p->mode == MOCK_MODE_OUTPUT) && (!p->open_drain || !p->level))
  {
    return p->level;
  }
  return p->external_level;
}

void HilBackend_DacStart(uint8_t pin)
{
  MockPin *p = Checked(pin, HIL_CAP_DAC);
  p->mode = MOCK_MODE_DAC;
  p->dac = 0U;
}

void HilBackend_DacWrite(uint8_t pin, uint16_t value)
{
  MockPin *p = Checked(pin, HIL_CAP_DAC);
  assert(p->mode == MOCK_MODE_DAC);
  assert(value <= 4095U);
  p->dac = value;
}

void HilBackend_AdcStart(uint8_t pin)
{
  MockPin *p = Checked(pin, HIL_CAP_ADC);
  p->mode = MOCK_MODE_ADC;
}

bool HilBackend_AdcSample(uint8_t pin, uint16_t *value)
{
  MockPin *p = &s_pins[pin];
  assert(p->mode == MOCK_MODE_ADC);
  if (p->adc_fail || (p->adc_count == 0U))
  {
    return false;
  }
  *value = p->adc_values[p->adc_next];
  p->adc_next = (uint8_t)((p->adc_next + 1U) % p->adc_count);
  return true;
}

uint8_t HilBackend_TimerId(uint8_t pin, uint8_t cap)
{
  uint8_t caps = 0U;
  assert(HilBackend_PinInfo(pin, &caps) == HIL_PIN_FREE);
  assert(((cap == HIL_CAP_PWM) || (cap == HIL_CAP_FREQ)) && ((caps & cap) != 0U));
  switch (pin >> 4)
  {
    case 4U:
      return 1U;
    case 1U:
      return (pin == 0x1BU) ? 2U : 3U;
    default:
      return 5U;
  }
}

uint32_t HilBackend_TimerClock(uint8_t pin, uint8_t cap)
{
  return (HilBackend_TimerId(pin, cap) == 1U) ? 168000000U : 84000000U;
}

void HilBackend_PwmStart(uint8_t pin, bool open_drain, const PwmTiming *timing)
{
  MockPin *p = Checked(pin, HIL_CAP_PWM);
  p->mode = MOCK_MODE_PWM;
  p->open_drain = open_drain;
  p->pwm = *timing;
}

void HilBackend_PwmWrite(uint8_t pin, const PwmTiming *timing)
{
  MockPin *p = Checked(pin, HIL_CAP_PWM);
  assert(p->mode == MOCK_MODE_PWM);
  p->pwm = *timing;
}

void HilBackend_PwmStop(uint8_t pin)
{
  MockPin *p = Checked(pin, HIL_CAP_PWM);
  p->mode = MOCK_MODE_INPUT;
  p->pull = HIL_PULL_NONE;
}

void HilBackend_CaptureStart(uint8_t pin, HilPull pull)
{
  MockPin *p = Checked(pin, HIL_CAP_FREQ);
  p->mode = MOCK_MODE_CAPTURE;
  p->pull = pull;
  p->capture.rise_count = 0U;
  p->capture.fall_count = 0U;
}

CaptureView HilBackend_CaptureView(uint8_t pin)
{
  const MockPin *p = &s_pins[pin];
  assert(p->mode == MOCK_MODE_CAPTURE);
  return p->capture;
}
