/* PwmTiming_Calculate over the whole protocol range, for both F407 timer clocks. */
#include <assert.h>
#include <math.h>
#include <stdio.h>

#include "protocol.h"
#include "pwm_timing.h"

static double Frequency(uint32_t clock_hz, const PwmTiming *t)
{
  return (double)clock_hz / ((double)t->prescaler * t->period);
}

static void Expect(uint32_t clock_hz, uint32_t mhz, uint16_t duty, uint32_t prescaler, uint32_t period, uint32_t compare)
{
  const PwmTiming t = PwmTiming_Calculate(clock_hz, mhz, duty);
  assert((t.prescaler == prescaler) && (t.period == period) && (t.compare == compare));
}

static void TestKnownValues(void)
{
  Expect(84000000U, 100000000U, 5000U, 1U, 840U, 420U);  /* 100 kHz */
  Expect(168000000U, 100000000U, 2500U, 1U, 1680U, 420U);
  Expect(84000000U, 1000000U, 1000U, 2U, 42000U, 4200U); /* 1 kHz: 84000 counts need prescaler 2 */
  Expect(84000000U, 1000U, 5000U, 1282U, 65523U, 32762U); /* 1 Hz */
}

static void TestDutyEnds(void)
{
  static const uint32_t frequencies[] = {1000U, 33333U, 1000000U, 99999999U, 100000000U};
  for (size_t i = 0U; i < sizeof(frequencies) / sizeof(frequencies[0]); ++i)
  {
    PwmTiming t = PwmTiming_Calculate(168000000U, frequencies[i], 0U);
    assert(t.compare == 0U); /* Constantly low. */
    t = PwmTiming_Calculate(168000000U, frequencies[i], 10000U);
    assert(t.compare == t.period); /* Constantly high. */
  }
}

/* The planned table: requested against reached frequency. */
static void TestWholeRange(uint32_t clock_hz, double limit)
{
  double worst = 0.0;
  for (double f = PROTOCOL_PWM_MIN_MHZ; f <= (double)PROTOCOL_PWM_MAX_MHZ; f = f * 1.0003 + 1.0)
  {
    const uint32_t mhz = (uint32_t)f;
    const PwmTiming t = PwmTiming_Calculate(clock_hz, mhz, 3000U);
    assert((t.prescaler >= 1U) && (t.prescaler <= 65536U));
    assert((t.period >= 2U) && (t.period <= 65535U));
    assert(fabs((double)t.compare / t.period - 0.3) <= 0.5 / t.period + 1e-12);
    const double error = fabs(Frequency(clock_hz, &t) * 1000.0 / mhz - 1.0);
    worst = (error > worst) ? error : worst;
  }
  assert(worst <= limit);
  printf("%3u MHz timer clock, 1 Hz - 100 kHz: worst error %.4f %%\n", (unsigned)(clock_hz / 1000000U), worst * 100.0);

  static const uint32_t table[] = {1000U, 10000U, 33333U, 100000U, 1000000U, 10000000U, 50000000U, 98765432U, 100000000U};
  for (size_t i = 0U; i < sizeof(table) / sizeof(table[0]); ++i)
  {
    const PwmTiming t = PwmTiming_Calculate(clock_hz, table[i], 5000U);
    const double reached = Frequency(clock_hz, &t);
    printf("  %12.3f Hz -> %14.5f Hz  %+.5f %%\n", table[i] / 1000.0, reached, (reached * 1000.0 / table[i] - 1.0) * 100.0);
  }
}

int main(void)
{
  TestKnownValues();
  TestDutyEnds();
  TestWholeRange(84000000U, 0.0006); /* Acceptance limit is 0.1 %. */
  TestWholeRange(168000000U, 0.0003);
  puts("PASS: known timings, duty 0 and 100 %, whole frequency range");
  return 0;
}
