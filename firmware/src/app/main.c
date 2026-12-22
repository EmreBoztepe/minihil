#include "board.h"
#include "channels.h"
#include "heartbeat.h"
#include "hil_backend.h"
#include "host_link.h"
#include "host_transport.h"
#include "link_stats.h"
#include "protocol.h"
#include "safe_state.h"

#define LED_BLINK_PERIOD_MS 500U

int main(void)
{
  uint32_t last_blink = 0U;
  uint32_t last_request_count = 0U;

  Board_Init();
  HilBackend_Init();
  Channels_Init();
  SafeState_Init(); /* Outputs start passive (K9). */
  Heartbeat_Init();
  LinkStats_Init();
  HostTransport_Init();
  HostLink_Init();

  for (;;)
  {
    if (!HostTransport_Process())
    {
      Board_LedSet(BOARD_LED_RED, true);
    }
    HostLink_Process();
    Heartbeat_Process();
    Channels_Process();
    Board_LedSet(BOARD_LED_ORANGE, SafeState_Get() != PROTOCOL_SAFE_NONE);

    /* Green: firmware alive. Blue: toggles on each answered request.
     * Orange: outputs in the safe state. Red: host link fault. */
    if ((HAL_GetTick() - last_blink) >= LED_BLINK_PERIOD_MS)
    {
      last_blink = HAL_GetTick();
      Board_LedToggle(BOARD_LED_GREEN);
    }
    const uint32_t request_count = HostLink_RequestCount();
    if (request_count != last_request_count)
    {
      last_request_count = request_count;
      Board_LedToggle(BOARD_LED_BLUE);
    }
  }
}
