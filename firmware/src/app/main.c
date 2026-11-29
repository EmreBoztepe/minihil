/* M0 application: raw USB CDC echo, used to validate the build and transport.
 * M1 replaces this loop with the protocol dispatcher. */
#include "board.h"
#include "hil_usb_cdc.h"
#include "usb_device.h"

#define HEARTBEAT_PERIOD_MS 500U

int main(void)
{
  uint8_t buffer[HIL_USB_CDC_PACKET_SIZE];
  uint32_t last_blink = 0U;

  Board_Init();
  HilUsbCdc_Init();
  UsbDevice_Init();

  for (;;)
  {
    if (HilUsbCdc_Process() == HIL_USB_CDC_IO_ERROR)
    {
      Board_LedSet(BOARD_LED_RED, true);
    }

    /* Read only when the TX buffer is free, so no received byte is dropped.
     * The read/write pair runs with IRQs masked so a USB disconnect cannot
     * land between them; the platform calls never wait inside the lock. */
    uint32_t irq_state = __get_PRIMASK();
    __disable_irq();
    if (HilUsbCdc_CanWrite())
    {
      uint32_t length = HilUsbCdc_Read(buffer, sizeof(buffer));
      if ((length > 0U) && (HilUsbCdc_Write(buffer, length) != HIL_USB_CDC_OK))
      {
        Board_LedSet(BOARD_LED_RED, true);
      }
    }
    __set_PRIMASK(irq_state);

    /* Green LED: firmware alive. Blue LED: USB configured by the host. */
    if ((HAL_GetTick() - last_blink) >= HEARTBEAT_PERIOD_MS)
    {
      last_blink = HAL_GetTick();
      Board_LedToggle(BOARD_LED_GREEN);
    }
    Board_LedSet(BOARD_LED_BLUE, HilUsbCdc_IsConfigured());
  }
}
