#include "pwm_timing.h"

#include "protocol.h"

#define PERIOD_MAX 65535U

PwmTiming PwmTiming_Calculate(uint32_t clock_hz, uint32_t frequency_mhz, uint16_t duty)
{
  const uint64_t clock_mhz = (uint64_t)clock_hz * 1000U;
  const uint64_t longest = (uint64_t)frequency_mhz * PERIOD_MAX;
  const uint64_t prescaler = (clock_mhz + longest - 1U) / longest;
  const uint64_t count_mhz = prescaler * frequency_mhz;
  const uint32_t period = (uint32_t)((clock_mhz + count_mhz / 2U) / count_mhz);

  PwmTiming timing;
  timing.prescaler = (uint32_t)prescaler;
  timing.period = (uint16_t)period;
  timing.compare = (uint16_t)((period * duty + PROTOCOL_DUTY_MAX / 2U) / PROTOCOL_DUTY_MAX);
  return timing;
}
