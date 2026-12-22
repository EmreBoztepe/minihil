#include "channels.h"

#include <stdbool.h>
#include <string.h>

#include "capture.h"
#include "hil_backend.h"
#include "protocol.h"
#include "pwm_timing.h"

_Static_assert(CHANNELS_MAX <= 32U, "staged channels are tracked in a 32-bit mask");
_Static_assert(CHANNELS_MAX <= 0xFFU, "channel numbers are u8 on the wire");
_Static_assert(PROTOCOL_FREQ_MAX_PERIODS <= CAPTURE_MAX_PERIODS, "capture history too short");

typedef struct
{
  uint8_t type;
  uint8_t pin;
  uint8_t params[PROTOCOL_CHANNEL_PARAMS_SIZE];
} ChannelConfig;

static ChannelConfig s_staged[CHANNELS_MAX];
static uint32_t s_staged_mask; /* Bit i set: staged channel i is defined. */
static ChannelConfig s_applied[CHANNELS_MAX];
static uint8_t s_count;
static uint16_t s_dac_value[CHANNELS_MAX]; /* Value the DAC is driving now. */
static uint32_t s_pwm_mhz[CHANNELS_MAX];   /* Frequency a live pwm_out has now. */
static PwmTiming s_pwm_timing[CHANNELS_MAX];
static CaptureState s_capture[CHANNELS_MAX];
static bool s_live;                        /* Outputs driven (not in the safe state). */

static uint16_t GetU16(const uint8_t *in)
{
  return (uint16_t)(in[0] | (in[1] << 8));
}

static void PutU16(uint8_t *out, uint16_t value)
{
  out[0] = (uint8_t)value;
  out[1] = (uint8_t)(value >> 8);
}

static uint32_t GetU32(const uint8_t *in)
{
  return (uint32_t)GetU16(in) | ((uint32_t)GetU16(&in[2]) << 16);
}

static void PutU32(uint8_t *out, uint32_t value)
{
  PutU16(out, (uint16_t)value);
  PutU16(&out[2], (uint16_t)(value >> 16));
}

static bool IsZero(const uint8_t *bytes, size_t from, size_t to)
{
  for (size_t i = from; i < to; ++i)
  {
    if (bytes[i] != 0U)
    {
      return false;
    }
  }
  return true;
}

static uint8_t Fail(ChannelsFault *fault, uint8_t index, uint8_t reason)
{
  fault->index = index;
  fault->reason = reason;
  return PROTOCOL_ERR_INVALID_ARG;
}

/* Pin capability each channel type needs, 0 for an unknown type. */
static uint8_t RequiredCapability(uint8_t type)
{
  switch (type)
  {
    case PROTOCOL_CHANNEL_GPIO_OUT:
    case PROTOCOL_CHANNEL_GPIO_IN:
      return HIL_CAP_GPIO;
    case PROTOCOL_CHANNEL_DAC_OUT:
      return HIL_CAP_DAC;
    case PROTOCOL_CHANNEL_ADC_IN:
      return HIL_CAP_ADC;
    case PROTOCOL_CHANNEL_PWM_OUT:
      return HIL_CAP_PWM;
    case PROTOCOL_CHANNEL_FREQ_IN:
      return HIL_CAP_FREQ;
    default:
      return 0U;
  }
}

static bool PwmValid(uint32_t frequency_mhz, uint16_t duty)
{
  return (frequency_mhz >= PROTOCOL_PWM_MIN_MHZ) && (frequency_mhz <= PROTOCOL_PWM_MAX_MHZ) &&
         (duty <= PROTOCOL_DUTY_MAX);
}

/* Type-specific params (PROTOCOL.md 8.5). Unused bytes must be 0. */
static bool ParamsValid(uint8_t type, const uint8_t *params)
{
  switch (type)
  {
    case PROTOCOL_CHANNEL_GPIO_OUT:
      return (params[0] <= 1U) && (params[1] <= 1U) && IsZero(params, 2U, PROTOCOL_CHANNEL_PARAMS_SIZE);
    case PROTOCOL_CHANNEL_GPIO_IN:
      return (params[0] <= (uint8_t)HIL_PULL_DOWN) && IsZero(params, 1U, PROTOCOL_CHANNEL_PARAMS_SIZE);
    case PROTOCOL_CHANNEL_DAC_OUT:
      return (GetU16(params) <= PROTOCOL_ANALOG_MAX) && IsZero(params, 2U, PROTOCOL_CHANNEL_PARAMS_SIZE);
    case PROTOCOL_CHANNEL_ADC_IN:
      return (params[0] != 0U) && IsZero(params, 1U, PROTOCOL_CHANNEL_PARAMS_SIZE);
    case PROTOCOL_CHANNEL_PWM_OUT:
      return PwmValid(GetU32(params), GetU16(&params[4])) && (params[6] <= 1U) && (params[7] == 0U);
    case PROTOCOL_CHANNEL_FREQ_IN:
      return (params[0] <= (uint8_t)HIL_PULL_DOWN) && (params[1] != 0U) && (params[1] <= PROTOCOL_FREQ_MAX_PERIODS) &&
             (GetU16(&params[2]) >= PROTOCOL_FREQ_MIN_TIMEOUT_MS) &&
             (GetU16(&params[2]) <= PROTOCOL_FREQ_MAX_TIMEOUT_MS) && IsZero(params, 4U, PROTOCOL_CHANNEL_PARAMS_SIZE);
    default:
      return false;
  }
}

/* Checks one entry on its own; returns 0 or a Protocol_ChannelReason. */
static uint8_t CheckEntry(const uint8_t *entry)
{
  const uint8_t index = entry[0];
  const uint8_t type = entry[1];
  const uint8_t pin = entry[2];
  if (index >= CHANNELS_MAX)
  {
    return PROTOCOL_CH_BAD_INDEX;
  }
  const uint8_t required = RequiredCapability(type);
  if (required == 0U)
  {
    return PROTOCOL_CH_BAD_TYPE;
  }
  uint8_t caps = 0U;
  const HilPinState state = HilBackend_PinInfo(pin, &caps);
  if (state == HIL_PIN_ABSENT)
  {
    return PROTOCOL_CH_BAD_PIN;
  }
  if (state == HIL_PIN_RESERVED)
  {
    return PROTOCOL_CH_PIN_RESERVED;
  }
  if ((caps & required) == 0U)
  {
    return PROTOCOL_CH_PIN_NOT_CAPABLE;
  }
  if ((entry[3] != 0U) || !ParamsValid(type, &entry[4]))
  {
    return PROTOCOL_CH_BAD_PARAM;
  }
  return 0U;
}

static bool IsOutput(uint8_t type)
{
  return (type == PROTOCOL_CHANNEL_GPIO_OUT) || (type == PROTOCOL_CHANNEL_DAC_OUT) ||
         (type == PROTOCOL_CHANNEL_PWM_OUT);
}

/* True if both channels need the same timer and cannot share it: PWM outputs
 * can, at one frequency; a frequency input needs the timer for itself. */
static bool TimerConflict(const ChannelConfig *a, const ChannelConfig *b)
{
  const uint8_t cap_a = RequiredCapability(a->type);
  const uint8_t cap_b = RequiredCapability(b->type);
  const uint8_t timer_caps = HIL_CAP_PWM | HIL_CAP_FREQ;
  if (((cap_a & timer_caps) == 0U) || ((cap_b & timer_caps) == 0U) ||
      (HilBackend_TimerId(a->pin, cap_a) != HilBackend_TimerId(b->pin, cap_b)))
  {
    return false;
  }
  return (cap_a != HIL_CAP_PWM) || (cap_b != HIL_CAP_PWM) || (GetU32(a->params) != GetU32(b->params));
}

/* Records the frequency and returns the timer settings for it. */
static const PwmTiming *PlanPwm(uint8_t index, uint32_t frequency_mhz, uint16_t duty)
{
  const uint32_t clock_hz = HilBackend_TimerClock(s_applied[index].pin, HIL_CAP_PWM);
  s_pwm_mhz[index] = frequency_mhz;
  s_pwm_timing[index] = PwmTiming_Calculate(clock_hz, frequency_mhz, duty);
  return &s_pwm_timing[index];
}

/* Snapshot of a frequency input, after noting a lost signal. */
static CaptureView ObserveCapture(uint8_t index)
{
  const ChannelConfig *channel = &s_applied[index];
  const uint32_t ticks_per_ms = HilBackend_TimerClock(channel->pin, HIL_CAP_FREQ) / 1000U;
  const CaptureView view = HilBackend_CaptureView(channel->pin);
  Capture_Update(&s_capture[index], &view, GetU16(&channel->params[2]) * ticks_per_ms);
  return view;
}

/* Sets up an applied channel in its passive state. */
static void SetUp(uint8_t index)
{
  const ChannelConfig *channel = &s_applied[index];
  switch (channel->type)
  {
    case PROTOCOL_CHANNEL_GPIO_OUT:
      HilBackend_GpioInput(channel->pin, HIL_PULL_NONE);
      break;
    case PROTOCOL_CHANNEL_GPIO_IN:
      HilBackend_GpioInput(channel->pin, (HilPull)channel->params[0]);
      break;
    case PROTOCOL_CHANNEL_DAC_OUT:
      HilBackend_DacStart(channel->pin);
      break;
    case PROTOCOL_CHANNEL_ADC_IN:
      HilBackend_AdcStart(channel->pin);
      break;
    case PROTOCOL_CHANNEL_PWM_OUT:
      HilBackend_PwmStop(channel->pin);
      break;
    case PROTOCOL_CHANNEL_FREQ_IN:
      Capture_Init(&s_capture[index]);
      HilBackend_CaptureStart(channel->pin, (HilPull)channel->params[0]);
      break;
    default:
      break;
  }
  s_dac_value[index] = 0U;
}

void Channels_Init(void)
{
  s_staged_mask = 0U;
  s_count = 0U;
  s_live = false;
}

void Channels_Begin(void)
{
  s_staged_mask = 0U;
}

uint8_t Channels_Stage(const uint8_t *entries, size_t count, ChannelsFault *fault)
{
  for (size_t i = 0U; i < count; ++i)
  {
    const uint8_t *entry = &entries[i * PROTOCOL_CHANNEL_ENTRY_SIZE];
    const uint8_t reason = CheckEntry(entry);
    if (reason != 0U)
    {
      return Fail(fault, entry[0], reason);
    }
  }
  for (size_t i = 0U; i < count; ++i)
  {
    const uint8_t *entry = &entries[i * PROTOCOL_CHANNEL_ENTRY_SIZE];
    ChannelConfig *channel = &s_staged[entry[0]];
    channel->type = entry[1];
    channel->pin = entry[2];
    memcpy(channel->params, &entry[4], PROTOCOL_CHANNEL_PARAMS_SIZE);
    s_staged_mask |= 1UL << entry[0];
  }
  return 0U;
}

uint8_t Channels_Commit(uint8_t count, ChannelsFault *fault)
{
  if (count > CHANNELS_MAX)
  {
    return Fail(fault, count, PROTOCOL_CH_BAD_INDEX);
  }
  for (uint8_t i = 0U; i < count; ++i)
  {
    if ((s_staged_mask & (1UL << i)) == 0U)
    {
      return Fail(fault, i, PROTOCOL_CH_MISSING_CHANNEL);
    }
    for (uint8_t j = 0U; j < i; ++j)
    {
      if (s_staged[j].pin == s_staged[i].pin)
      {
        return Fail(fault, i, PROTOCOL_CH_PIN_IN_USE);
      }
    }
    for (uint8_t j = 0U; j < i; ++j)
    {
      if (TimerConflict(&s_staged[j], &s_staged[i]))
      {
        return Fail(fault, i, PROTOCOL_CH_TIMER_CONFLICT);
      }
    }
  }

  for (uint8_t i = 0U; i < s_count; ++i)
  {
    HilBackend_Release(s_applied[i].pin);
  }
  s_live = false;
  s_count = count;
  memcpy(s_applied, s_staged, count * sizeof(s_applied[0]));
  for (uint8_t i = 0U; i < count; ++i)
  {
    SetUp(i);
  }
  return 0U;
}

uint8_t Channels_Count(void)
{
  return s_count;
}

void Channels_GetEntry(uint8_t index, uint8_t entry[])
{
  const ChannelConfig *channel = &s_applied[index];
  entry[0] = index;
  entry[1] = channel->type;
  entry[2] = channel->pin;
  entry[3] = 0U;
  memcpy(&entry[4], channel->params, PROTOCOL_CHANNEL_PARAMS_SIZE);
}

uint8_t Channels_Set(uint8_t index, uint16_t value, ChannelsFault *fault)
{
  if (index >= s_count)
  {
    return Fail(fault, index, PROTOCOL_CH_BAD_INDEX);
  }
  const ChannelConfig *channel = &s_applied[index];
  if (!IsOutput(channel->type))
  {
    return Fail(fault, index, PROTOCOL_CH_WRONG_TYPE);
  }
  const uint16_t max = (channel->type == PROTOCOL_CHANNEL_GPIO_OUT)  ? 1U
                       : (channel->type == PROTOCOL_CHANNEL_PWM_OUT) ? PROTOCOL_DUTY_MAX
                                                                     : PROTOCOL_ANALOG_MAX;
  if (value > max)
  {
    return Fail(fault, index, PROTOCOL_CH_BAD_VALUE);
  }
  if (!s_live)
  {
    return PROTOCOL_ERR_SAFE_STATE;
  }

  if (channel->type == PROTOCOL_CHANNEL_GPIO_OUT)
  {
    HilBackend_GpioWrite(channel->pin, value != 0U);
  }
  else if (channel->type == PROTOCOL_CHANNEL_PWM_OUT)
  {
    HilBackend_PwmWrite(channel->pin, PlanPwm(index, s_pwm_mhz[index], value));
  }
  else
  {
    HilBackend_DacWrite(channel->pin, value);
    s_dac_value[index] = value;
  }
  return 0U;
}

uint8_t Channels_SetPwm(uint8_t index, uint32_t frequency_mhz, uint16_t duty, ChannelsFault *fault)
{
  if (index >= s_count)
  {
    return Fail(fault, index, PROTOCOL_CH_BAD_INDEX);
  }
  ChannelConfig wanted = s_applied[index];
  if (wanted.type != PROTOCOL_CHANNEL_PWM_OUT)
  {
    return Fail(fault, index, PROTOCOL_CH_WRONG_TYPE);
  }
  if (!PwmValid(frequency_mhz, duty))
  {
    return Fail(fault, index, PROTOCOL_CH_BAD_VALUE);
  }
  /* Channels sharing a timer keep their configured frequency for good, so
   * comparing with the configured one is enough. */
  PutU32(wanted.params, frequency_mhz);
  for (uint8_t i = 0U; i < s_count; ++i)
  {
    if ((i != index) && TimerConflict(&s_applied[i], &wanted))
    {
      return Fail(fault, index, PROTOCOL_CH_TIMER_CONFLICT);
    }
  }
  if (!s_live)
  {
    return PROTOCOL_ERR_SAFE_STATE;
  }
  HilBackend_PwmWrite(wanted.pin, PlanPwm(index, frequency_mhz, duty));
  return 0U;
}

static uint8_t ReadAdc(const ChannelConfig *channel, uint8_t *reply, size_t *reply_length)
{
  const uint8_t samples = channel->params[0];
  uint32_t sum = 0U;
  uint16_t min = 0xFFFFU;
  uint16_t max = 0U;
  for (uint8_t i = 0U; i < samples; ++i)
  {
    uint16_t value = 0U;
    if (!HilBackend_AdcSample(channel->pin, &value))
    {
      return PROTOCOL_ERR_INTERNAL;
    }
    sum += value;
    min = (value < min) ? value : min;
    max = (value > max) ? value : max;
  }
  /* Mean in 1/16 LSB, rounded: at most 4095 * 16, fits u16. */
  PutU16(&reply[0], (uint16_t)((sum * 16U + samples / 2U) / samples));
  PutU16(&reply[2], min);
  PutU16(&reply[4], max);
  *reply_length = 6U;
  return 0U;
}

static void ReadPwm(uint8_t index, uint8_t *reply, size_t *reply_length)
{
  const PwmTiming *timing = &s_pwm_timing[index];
  const uint32_t prescaler = s_live ? timing->prescaler : 0U; /* Not running: 0 ticks. */
  PutU32(&reply[0], HilBackend_TimerClock(s_applied[index].pin, HIL_CAP_PWM));
  PutU32(&reply[4], prescaler * timing->period);
  PutU32(&reply[8], prescaler * timing->compare);
  *reply_length = 12U;
}

static void ReadFrequency(uint8_t index, uint8_t *reply, size_t *reply_length)
{
  const ChannelConfig *channel = &s_applied[index];
  const CaptureView view = ObserveCapture(index);
  const CaptureResult result = Capture_Measure(&s_capture[index], &view, channel->params[1]);
  PutU32(&reply[0], HilBackend_TimerClock(channel->pin, HIL_CAP_FREQ));
  reply[4] = result.periods;
  PutU32(&reply[5], result.ticks);
  PutU32(&reply[9], result.high_ticks);
  PutU32(&reply[13], view.rise_count);
  reply[17] = HilBackend_GpioRead(channel->pin) ? 1U : 0U;
  *reply_length = 18U;
}

uint8_t Channels_Read(uint8_t index, uint8_t *reply, size_t *reply_length, ChannelsFault *fault)
{
  if (index >= s_count)
  {
    return Fail(fault, index, PROTOCOL_CH_BAD_INDEX);
  }
  const ChannelConfig *channel = &s_applied[index];
  switch (channel->type)
  {
    case PROTOCOL_CHANNEL_GPIO_OUT:
    case PROTOCOL_CHANNEL_GPIO_IN:
      reply[0] = HilBackend_GpioRead(channel->pin) ? 1U : 0U;
      *reply_length = 1U;
      return 0U;
    case PROTOCOL_CHANNEL_DAC_OUT:
      PutU16(reply, s_dac_value[index]);
      *reply_length = 2U;
      return 0U;
    case PROTOCOL_CHANNEL_ADC_IN:
      return ReadAdc(channel, reply, reply_length);
    case PROTOCOL_CHANNEL_PWM_OUT:
      ReadPwm(index, reply, reply_length);
      return 0U;
    case PROTOCOL_CHANNEL_FREQ_IN:
      ReadFrequency(index, reply, reply_length);
      return 0U;
    default:
      return PROTOCOL_ERR_INTERNAL;
  }
}

void Channels_Process(void)
{
  for (uint8_t i = 0U; i < s_count; ++i)
  {
    if (s_applied[i].type == PROTOCOL_CHANNEL_FREQ_IN)
    {
      (void)ObserveCapture(i);
    }
  }
}

void Channels_Passivate(void)
{
  s_live = false;
  for (uint8_t i = 0U; i < s_count; ++i)
  {
    const ChannelConfig *channel = &s_applied[i];
    if (channel->type == PROTOCOL_CHANNEL_GPIO_OUT)
    {
      HilBackend_GpioInput(channel->pin, HIL_PULL_NONE);
    }
    else if (channel->type == PROTOCOL_CHANNEL_DAC_OUT)
    {
      HilBackend_DacWrite(channel->pin, 0U);
      s_dac_value[i] = 0U;
    }
    else if (channel->type == PROTOCOL_CHANNEL_PWM_OUT)
    {
      HilBackend_PwmStop(channel->pin);
    }
  }
}

void Channels_Activate(void)
{
  if (s_live)
  {
    return;
  }
  s_live = true;
  for (uint8_t i = 0U; i < s_count; ++i)
  {
    const ChannelConfig *channel = &s_applied[i];
    if (channel->type == PROTOCOL_CHANNEL_GPIO_OUT)
    {
      HilBackend_GpioOutput(channel->pin, channel->params[0] != 0U, channel->params[1] != 0U);
    }
    else if (channel->type == PROTOCOL_CHANNEL_DAC_OUT)
    {
      const uint16_t initial = GetU16(channel->params);
      HilBackend_DacWrite(channel->pin, initial);
      s_dac_value[i] = initial;
    }
    else if (channel->type == PROTOCOL_CHANNEL_PWM_OUT)
    {
      const PwmTiming *timing = PlanPwm(i, GetU32(channel->params), GetU16(&channel->params[4]));
      HilBackend_PwmStart(channel->pin, channel->params[6] != 0U, timing);
    }
  }
}
