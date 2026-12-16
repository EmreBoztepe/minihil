#include "safe_state.h"

#include "channels.h"
#include "protocol.h"

static uint8_t s_reason;

void SafeState_Init(void)
{
  SafeState_Enter(PROTOCOL_SAFE_POWER_ON);
}

void SafeState_Enter(uint8_t reason)
{
  Channels_Passivate();
  s_reason = reason;
}

void SafeState_Leave(void)
{
  if (s_reason == PROTOCOL_SAFE_NONE)
  {
    return;
  }
  Channels_Activate();
  s_reason = PROTOCOL_SAFE_NONE;
}

uint8_t SafeState_Get(void)
{
  return s_reason;
}
