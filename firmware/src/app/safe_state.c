#include "safe_state.h"

#include "protocol.h"

static uint8_t s_reason;

void SafeState_Init(void)
{
  SafeState_Enter(PROTOCOL_SAFE_POWER_ON);
}

void SafeState_Enter(uint8_t reason)
{
  /* M1 has no output channels yet. From M2 on, the channel manager drives
   * every output passive here: DAC 0 V, PWM stopped, GPIO high-Z. */
  s_reason = reason;
}

uint8_t SafeState_Get(void)
{
  return s_reason;
}
