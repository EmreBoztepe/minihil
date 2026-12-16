#include "board.h"
#include "host_link.h"
#include "host_transport.h"

#define HEARTBEAT_PERIOD_MS 500U

int main(void)
{
  uint32_t last_blink = 0U;
  uint32_t last_request_count = 0U;

  Board_Init();
  HostTransport_Init();
  HostLink_Init();

  for (;;)
  {
    if (!HostTransport_Process())
    {
      Board_LedSet(BOARD_LED_RED, true);
    }
    HostLink_Process();

    /* Green LED: firmware alive. Blue LED: toggles on each answered request. */
    if ((HAL_GetTick() - last_blink) >= HEARTBEAT_PERIOD_MS)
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
