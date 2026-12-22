/* Pin-level hardware access for the channel manager. Implemented per MCU family
 * in backend/<family>/ (STM32 LL) and by a mock in the unit tests. Pins use the
 * protocol pin code (PROTOCOL.md 8.5): port * 16 + pin number.
 *
 * The channel manager validates every pin with HilBackend_PinInfo before it
 * calls any other function with it, so the rest of the interface may assume a
 * free pin with the needed capability. */
#ifndef HIL_BACKEND_H
#define HIL_BACKEND_H

#include <stdbool.h>
#include <stdint.h>

#include "capture.h"
#include "pwm_timing.h"

typedef enum
{
  HIL_PIN_ABSENT,   /* No such pin on this board. */
  HIL_PIN_RESERVED, /* Used by the board itself: host link, SWD, LEDs, ... */
  HIL_PIN_FREE
} HilPinState;

/* Capability bits reported by HilBackend_PinInfo. */
#define HIL_CAP_GPIO 0x01U
#define HIL_CAP_ADC 0x02U
#define HIL_CAP_DAC 0x04U
#define HIL_CAP_PWM 0x08U
#define HIL_CAP_FREQ 0x10U

typedef enum
{
  HIL_PULL_NONE = 0,
  HIL_PULL_UP = 1,
  HIL_PULL_DOWN = 2
} HilPull;

/* Clocks and converters used by the backend. Called once at start-up. */
void HilBackend_Init(void);

/* State of a pin and, for a free pin, its HIL_CAP_* bits. */
HilPinState HilBackend_PinInfo(uint8_t pin, uint8_t *caps);

/* Gives a pin up: analog mode, no pull (high-Z, lowest leakage). Also stops a
 * DAC, PWM or capture channel on the pin. */
void HilBackend_Release(uint8_t pin);

/* GPIO input with the given pull. Also the passive state of a GPIO output. */
void HilBackend_GpioInput(uint8_t pin, HilPull pull);

/* GPIO output. The level is set before the pin starts driving. */
void HilBackend_GpioOutput(uint8_t pin, bool open_drain, bool level);
void HilBackend_GpioWrite(uint8_t pin, bool level);

/* Actual pin level (input data register), whatever the pin mode. */
bool HilBackend_GpioRead(uint8_t pin);

/* DAC on a HIL_CAP_DAC pin: starts the channel at 0, then writes 12-bit values. */
void HilBackend_DacStart(uint8_t pin);
void HilBackend_DacWrite(uint8_t pin, uint16_t value);

/* ADC on a HIL_CAP_ADC pin: analog mode, then single 12-bit conversions.
 * HilBackend_AdcSample returns false if the converter does not finish. */
void HilBackend_AdcStart(uint8_t pin);
bool HilBackend_AdcSample(uint8_t pin, uint16_t *value);

/* Timer behind a pin for one use, HIL_CAP_PWM or HIL_CAP_FREQ. Pins that return
 * the same id share the timer: the channel manager lets PWM pins share one only
 * at the same frequency and gives a capture its timer alone. */
uint8_t HilBackend_TimerId(uint8_t pin, uint8_t cap);
uint32_t HilBackend_TimerClock(uint8_t pin, uint8_t cap); /* Hz, before the prescaler */

/* PWM on a HIL_CAP_PWM pin. Start drives the pin; Write changes a running
 * output at the next period boundary, without a runt pulse; Stop leaves the pin
 * high-Z and also accepts a pin that is not running. */
void HilBackend_PwmStart(uint8_t pin, bool open_drain, const PwmTiming *timing);
void HilBackend_PwmWrite(uint8_t pin, const PwmTiming *timing);
void HilBackend_PwmStop(uint8_t pin);

/* Edge capture on a HIL_CAP_FREQ pin: runs from Start, with both edge counts at
 * 0, until the pin is released. */
void HilBackend_CaptureStart(uint8_t pin, HilPull pull);
CaptureView HilBackend_CaptureView(uint8_t pin);

#endif /* HIL_BACKEND_H */
