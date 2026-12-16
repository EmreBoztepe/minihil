#include "heartbeat.h"

#include "clock.h"
#include "protocol.h"
#include "safe_state.h"

static uint16_t s_timeout_ms; /* 0: off */
static uint32_t s_last_feed_ms;

void Heartbeat_Init(void)
{
  Heartbeat_Disarm();
}

void Heartbeat_Feed(uint16_t timeout_ms)
{
  s_timeout_ms = timeout_ms;
  s_last_feed_ms = Clock_Millis();
}

void Heartbeat_Disarm(void)
{
  s_timeout_ms = 0U;
}

bool Heartbeat_IsArmed(void)
{
  return s_timeout_ms != 0U;
}

void Heartbeat_Process(void)
{
  if ((s_timeout_ms != 0U) && ((uint32_t)(Clock_Millis() - s_last_feed_ms) >= s_timeout_ms))
  {
    Heartbeat_Disarm();
    SafeState_Enter(PROTOCOL_SAFE_HEARTBEAT_TIMEOUT);
  }
}
