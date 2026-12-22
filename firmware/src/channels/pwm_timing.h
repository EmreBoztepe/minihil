/* PWM timer settings from a frequency and duty (PROTOCOL.md 8.5): 16-bit
 * prescaler and period of an up-counting timer. Portable, no hardware access. */
#ifndef PWM_TIMING_H
#define PWM_TIMING_H

#include <stdint.h>

/* The output is high for compare of every period counts; one count lasts
 * prescaler timer clocks. compare 0 is constantly low, compare == period
 * constantly high. */
typedef struct
{
  uint32_t prescaler; /* 1..65536; register value + 1 */
  uint16_t period;    /* 2..65535; register value + 1, so compare can reach it */
  uint16_t compare;   /* 0..period */
} PwmTiming;

/* Nearest reachable timing. The smallest usable prescaler is chosen, which
 * keeps the duty resolution as fine as possible. frequency_mhz and duty must be
 * within the protocol limits, clock_hz at least 2 * the frequency. */
PwmTiming PwmTiming_Calculate(uint32_t clock_hz, uint32_t frequency_mhz, uint16_t duty);

#endif /* PWM_TIMING_H */
