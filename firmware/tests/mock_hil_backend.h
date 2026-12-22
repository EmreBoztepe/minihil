/* Recording fake of hil_backend.h for unit tests. Pin layout, loosely the
 * Discovery board: ports A-E exist (F and up are absent), PA13, PA14, PC0 and
 * PD12-PD15 are reserved, ADC on PA0-PA7, PB0, PB1, PC0-PC5, DAC on PA4, PA5.
 * PWM: PE9, PE11 (timer 1, 168 MHz), PB0, PB1 (timer 3, 84 MHz), PA2 (timer 5).
 * Capture: PB11 (timer 2), PA0, PA1 (timer 5), all 84 MHz. */
#ifndef MOCK_HIL_BACKEND_H
#define MOCK_HIL_BACKEND_H

#include <stdbool.h>
#include <stdint.h>

#include "hil_backend.h"

#define MOCK_PIN_COUNT 0x80U

typedef enum
{
  MOCK_MODE_UNTOUCHED, /* Never configured since MockBackend_Reset. */
  MOCK_MODE_RELEASED,  /* Analog, high-Z. */
  MOCK_MODE_INPUT,
  MOCK_MODE_OUTPUT,
  MOCK_MODE_DAC,
  MOCK_MODE_ADC,
  MOCK_MODE_PWM,
  MOCK_MODE_CAPTURE
} MockMode;

typedef struct
{
  MockMode mode;
  HilPull pull;
  bool open_drain;
  bool level;          /* Output data register. */
  bool external_level; /* Level an external circuit applies, seen when not driving. */
  uint16_t dac;
  const uint16_t *adc_values; /* Cycled through by HilBackend_AdcSample. */
  uint8_t adc_count;
  uint8_t adc_next;
  bool adc_fail;
  PwmTiming pwm;
  CaptureView capture; /* Returned by HilBackend_CaptureView. */
} MockPin;

void MockBackend_Reset(void);
MockPin *MockBackend_Pin(uint8_t pin);

/* Number of HilBackend_* calls that changed a pin, since the last reset. */
uint32_t MockBackend_Writes(void);

#endif /* MOCK_HIL_BACKEND_H */
