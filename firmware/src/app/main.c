#include "board.h"
#include "hil_usb_cdc.h"
#include "usb_device.h"
#include "usb_protocol.h"

#define HEARTBEAT_PERIOD_MS 500U

int main(void)
{
  uint32_t last_blink = 0U;

  Board_Init();
  HilUsbCdc_Init();
  UsbDevice_Init();

  for (;;)
  {
    const HilUsbCdc_Status usb_status = HilUsbCdc_Process();
    const HilUsbCdc_Status protocol_status = UsbProtocol_Process();
    if ((usb_status == HIL_USB_CDC_IO_ERROR) || (protocol_status == HIL_USB_CDC_IO_ERROR))
    {
      Board_LedSet(BOARD_LED_RED, true);
    }

    /* Green LED: firmware alive. Blue LED: USB configured by the host. */
    if ((HAL_GetTick() - last_blink) >= HEARTBEAT_PERIOD_MS)
    {
      last_blink = HAL_GetTick();
      Board_LedToggle(BOARD_LED_GREEN);
    }
    Board_LedSet(BOARD_LED_BLUE, HilUsbCdc_IsConfigured());
  }
}
