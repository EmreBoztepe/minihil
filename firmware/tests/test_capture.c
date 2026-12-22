/* Frequency, duty and pulse evaluation on synthetic edge timestamps. */
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "capture.h"

#define TIMEOUT 1000000U

static uint32_t s_rise[CAPTURE_RING_SIZE];
static uint32_t s_fall[CAPTURE_RING_SIZE];
static CaptureView s_view;
static CaptureState s_state;

static void Reset(uint32_t start_time)
{
  memset(s_rise, 0xA5, sizeof(s_rise));
  memset(s_fall, 0x5A, sizeof(s_fall));
  s_view = (CaptureView){.rise = s_rise, .fall = s_fall, .now = start_time};
  Capture_Init(&s_state);
}

static void Rise(void)
{
  s_rise[s_view.rise_count++ % CAPTURE_RING_SIZE] = s_view.now;
}

static void Fall(void)
{
  s_fall[s_view.fall_count++ % CAPTURE_RING_SIZE] = s_view.now;
}

/* Whole pulses, each starting with its rising edge. */
static void Pulses(uint32_t count, uint32_t period, uint32_t high)
{
  for (uint32_t i = 0U; i < count; ++i)
  {
    Rise();
    s_view.now += high;
    Fall();
    s_view.now += period - high;
    Capture_Update(&s_state, &s_view, TIMEOUT);
  }
}

static void Expect(uint8_t max_periods, uint8_t periods, uint32_t ticks, uint32_t high_ticks)
{
  Capture_Update(&s_state, &s_view, TIMEOUT);
  const CaptureResult r = Capture_Measure(&s_state, &s_view, max_periods);
  assert((r.periods == periods) && (r.ticks == ticks) && (r.high_ticks == high_ticks));
}

static void TestFirstPeriods(void)
{
  Reset(0U);
  Expect(16U, 0U, 0U, 0U); /* No edges at all. */
  Pulses(1U, 1000U, 250U);
  Expect(16U, 0U, 0U, 0U); /* One rising edge is not a period. */
  Pulses(1U, 1000U, 250U);
  Expect(16U, 1U, 1000U, 250U);
  Pulses(5U, 1000U, 250U);
  Expect(16U, 6U, 6000U, 1500U);
  Expect(4U, 4U, 4000U, 1000U);
  Expect(1U, 1U, 1000U, 250U);
}

/* The signal is high when the capture starts: a falling edge comes first. */
static void TestStartsHigh(void)
{
  Reset(500U);
  Fall();
  s_view.now += 100U;
  Pulses(3U, 1000U, 900U);
  Expect(16U, 2U, 2000U, 1800U);
}

/* Reading between a rising and its falling edge, and right on an edge. */
static void TestReadInsidePulse(void)
{
  Reset(0U);
  Pulses(3U, 1000U, 400U);
  Rise();
  Expect(16U, 3U, 3000U, 1200U);
  s_view.now += 10U;
  Expect(16U, 3U, 3000U, 1200U);
  s_view.now += 390U;
  Fall();
  Expect(16U, 3U, 3000U, 1200U);
}

/* A falling edge recorded after the rising count was read is newer than the last rise. */
static void TestSnapshotSkew(void)
{
  Reset(0U);
  Pulses(4U, 100U, 50U);
  Rise();
  s_view.now += 50U;
  Fall();
  --s_view.rise_count; /* The snapshot missed the fifth rising edge. */
  Expect(16U, 3U, 300U, 150U);
}

static void TestExtremeDuty(void)
{
  Reset(0U);
  Pulses(10U, 840U, 1U);
  Expect(9U, 9U, 7560U, 9U);
  Pulses(10U, 840U, 839U);
  Expect(9U, 9U, 7560U, 9U * 839U);
}

/* Counter, ring and edge numbers all wrap. */
static void TestWraps(void)
{
  Reset(0xFFFFF000U);
  Pulses(1000U, 840U, 210U);
  assert(s_view.now < 0xFFFFF000U);
  Expect(CAPTURE_MAX_PERIODS, 64U, 64U * 840U, 64U * 210U);

  Reset(0U);
  s_view.rise_count = 0xFFFFFFF0U; /* After 4 billion pulses. */
  s_view.fall_count = 0xFFFFFFF0U;
  s_state.base = 0xFFFFFFF0U;
  Pulses(40U, 1000U, 500U);
  assert(s_view.rise_count == 24U);
  Expect(30U, 30U, 30000U, 15000U);
}

static void TestSignalLoss(void)
{
  Reset(0U);
  Pulses(10U, 1000U, 500U);
  s_view.now += TIMEOUT - 1000U - 1U; /* Last rising edge is 1 tick short of the timeout. */
  Expect(4U, 4U, 4000U, 2000U);
  s_view.now += 1U;
  Expect(4U, 0U, 0U, 0U);

  /* The counter wraps once around: the old edge must not look recent again. */
  for (uint32_t i = 0U; i < 5000U; ++i)
  {
    s_view.now += TIMEOUT - 1U;
    Expect(4U, 0U, 0U, 0U);
  }

  /* The signal returns: the gap is not measured as a period. */
  Rise();
  s_view.now += 50U;
  Fall();
  Expect(4U, 0U, 0U, 0U);
  s_view.now += 150U;
  Rise();
  Expect(4U, 1U, 200U, 50U);
  assert(s_view.rise_count == 12U); /* The pulse count goes on. */
}

/* A frequency step: old periods leave after max_periods + 1 new ones. */
static void TestFrequencyStep(void)
{
  Reset(0U);
  Pulses(20U, 1000U, 500U);
  Pulses(5U, 100U, 10U);
  Expect(4U, 4U, 400U, 40U);
  Expect(5U, 5U, 1400U, 540U);
}

/* A missing falling edge ends the evaluation instead of giving a wrong duty. */
static void TestMissingFall(void)
{
  Reset(0U);
  Pulses(3U, 1000U, 500U);
  Rise();
  s_view.now += 1000U;
  Pulses(3U, 1000U, 500U);
  Expect(16U, 2U, 2000U, 1000U);
}

static void TestSumOverflow(void)
{
  Reset(0U);
  for (uint32_t i = 0U; i < 8U; ++i)
  {
    Rise();
    s_view.now += 400000000U;
    Fall();
    s_view.now += 400000000U;
  }
  Rise();
  const CaptureResult r = Capture_Measure(&s_state, &s_view, 8U);
  assert((r.periods == 5U) && (r.ticks == 4000000000U) && (r.high_ticks == 2000000000U));
}

int main(void)
{
  TestFirstPeriods();
  TestStartsHigh();
  TestReadInsidePulse();
  TestSnapshotSkew();
  TestExtremeDuty();
  TestWraps();
  TestSignalLoss();
  TestFrequencyStep();
  TestMissingFall();
  TestSumOverflow();
  puts("PASS: periods, start level, read timing, duty extremes, wraps, signal loss, frequency step, overflow");
  return 0;
}
