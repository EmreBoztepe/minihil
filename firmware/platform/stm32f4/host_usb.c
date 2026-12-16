/* Host link over USB CDC (MINIHIL_HOST_LINK=usb), on top of hil_usb_cdc. */
#include "host_transport.h"

#include "hil_usb_cdc.h"
#include "stm32f4xx.h"
#include "usb_device.h"

static bool s_fault;

/* No session while USB is not configured, so unplugging is seen at once. */
static uint32_t CurrentSession(void)
{
  return HilUsbCdc_IsConfigured() ? HilUsbCdc_GetConfigurationId() : HOST_TRANSPORT_NO_SESSION;
}

void HostTransport_Init(void)
{
  s_fault = false;
  HilUsbCdc_Init();
  UsbDevice_Init();
}

bool HostTransport_Process(void)
{
  const bool ok = (HilUsbCdc_Process() != HIL_USB_CDC_IO_ERROR) && !s_fault;
  s_fault = false;
  return ok;
}

uint32_t HostTransport_Session(void)
{
  return CurrentSession();
}

/* The session check and the transfer are atomic with respect to USB callbacks,
 * so bytes never cross from one connection into the next. */
size_t HostTransport_Read(uint32_t session, uint8_t *data, size_t capacity)
{
  const uint32_t irq_state = __get_PRIMASK();
  __disable_irq();
  size_t length = 0U;
  if ((session != HOST_TRANSPORT_NO_SESSION) && (session == CurrentSession()))
  {
    length = HilUsbCdc_Read(data, (uint32_t)capacity);
  }
  __set_PRIMASK(irq_state);
  return length;
}

size_t HostTransport_Write(uint32_t session, const uint8_t *data, size_t length)
{
  if (length > HIL_USB_CDC_PACKET_SIZE)
  {
    length = HIL_USB_CDC_PACKET_SIZE;
  }

  const uint32_t irq_state = __get_PRIMASK();
  __disable_irq();
  HilUsbCdc_Status status = HIL_USB_CDC_NOT_READY;
  if ((session != HOST_TRANSPORT_NO_SESSION) && (session == CurrentSession()) && HilUsbCdc_CanWrite())
  {
    status = HilUsbCdc_Write(data, (uint32_t)length);
  }
  __set_PRIMASK(irq_state);

  if (status == HIL_USB_CDC_OK)
  {
    return length;
  }
  if (status == HIL_USB_CDC_IO_ERROR)
  {
    s_fault = true;
  }
  return 0U;
}
