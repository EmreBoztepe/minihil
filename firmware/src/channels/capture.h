/* Frequency, duty and pulse count from edge timestamps. The backend records
 * the counter value of every rising and falling edge in two rings; this module
 * evaluates them. Portable, no hardware access. */
#ifndef CAPTURE_H
#define CAPTURE_H

#include <stdbool.h>
#include <stdint.h>

/* Timestamps kept per edge direction. Must divide 2^32. The rings keep filling
 * while a measurement reads its last CAPTURE_MAX_PERIODS + 1 entries; the rest
 * is the margin (1.9 ms at 100 kHz). */
#define CAPTURE_RING_SIZE 256U
#define CAPTURE_MAX_PERIODS 64U

/* Snapshot of a running capture. Edge n is at [n % CAPTURE_RING_SIZE]. The
 * backend must take it in the order rise_count, fall_count, now. */
typedef struct
{
  const volatile uint32_t *rise;
  const volatile uint32_t *fall;
  uint32_t rise_count; /* Rising edges since the start, wrapping. */
  uint32_t fall_count;
  uint32_t now;        /* Free-running 32-bit counter that stamps the edges. */
} CaptureView;

/* Rising edges before base are not used: they lie before a signal loss. */
typedef struct
{
  uint32_t base;
} CaptureState;

typedef struct
{
  uint8_t periods; /* Whole periods evaluated, 0: no signal. */
  uint32_t ticks;  /* Their total length. */
  uint32_t high_ticks;
} CaptureResult;

void Capture_Init(CaptureState *state);

/* Notes a signal loss: no rising edge for timeout_ticks. Must be called more
 * often than the counter wraps minus timeout_ticks, or an old edge would look
 * recent again. */
void Capture_Update(CaptureState *state, const CaptureView *view, uint32_t timeout_ticks);

/* Evaluates the last whole periods, at most max_periods (1..CAPTURE_MAX_PERIODS). */
CaptureResult Capture_Measure(const CaptureState *state, const CaptureView *view, uint8_t max_periods);

#endif /* CAPTURE_H */
