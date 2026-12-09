#include "usb_protocol.h"

#include "frame.h"
#include "packet.h"
#include "stm32f4xx.h"

static uint32_t s_configuration_id;
static FrameRx s_frame_rx;
static uint8_t s_packet[PACKET_MAX_SIZE];
static uint8_t s_rx[HIL_USB_CDC_PACKET_SIZE];
static uint32_t s_rx_length;
static uint32_t s_rx_offset;
static uint8_t s_reply[FRAME_MAX_WIRE_SIZE];
static size_t s_reply_length;
static size_t s_reply_offset;

static size_t Dispatch(const uint8_t *packet, size_t length, uint8_t *reply)
{
  PacketHeader header;
  const uint8_t *payload = NULL;
  const Packet_Status status = Packet_Parse(packet, length, &header, &payload);
  if ((status == PACKET_TOO_SHORT) || (status == PACKET_BAD_CRC))
  {
    return 0U;
  }

  uint8_t error = 0U;
  if (status == PACKET_BAD_LENGTH)
  {
    error = PROTOCOL_ERR_BAD_LEN;
  }
  else if (header.version != PROTOCOL_VERSION)
  {
    error = PROTOCOL_ERR_BAD_VERSION;
  }
  else if (header.kind != PROTOCOL_KIND_REQUEST)
  {
    error = PROTOCOL_ERR_BAD_KIND;
  }
  else if (header.msg_type != PROTOCOL_MSG_PING)
  {
    error = PROTOCOL_ERR_UNKNOWN_CMD;
  }

  header.version = PROTOCOL_VERSION;
  header.kind = PROTOCOL_KIND_RESPONSE;
  if (error != 0U)
  {
    header.kind = PROTOCOL_KIND_ERROR;
    header.length = 1U;
    payload = &error;
  }

  size_t reply_length = 0U;
  if (!Packet_EncodeFrame(&header, payload, reply, FRAME_MAX_WIRE_SIZE, &reply_length))
  {
    return 0U;
  }
  return reply_length;
}

HilUsbCdc_Status UsbProtocol_Process(void)
{
  /* Check the connection and transfer bytes atomically with respect to USB callbacks.
   * Decode and encode outside the critical section. */
  const uint32_t irq_state = __get_PRIMASK();
  __disable_irq();
  const uint32_t configuration_id = HilUsbCdc_GetConfigurationId();
  if (configuration_id != s_configuration_id)
  {
    s_configuration_id = configuration_id;
    FrameRx_Init(&s_frame_rx);
    s_rx_length = 0U;
    s_rx_offset = 0U;
    s_reply_length = 0U;
    s_reply_offset = 0U;
  }

  if (!HilUsbCdc_CanWrite())
  {
    __set_PRIMASK(irq_state);
    return HIL_USB_CDC_BUSY;
  }

  if (s_reply_offset < s_reply_length)
  {
    size_t length = s_reply_length - s_reply_offset;
    if (length > HIL_USB_CDC_PACKET_SIZE)
    {
      length = HIL_USB_CDC_PACKET_SIZE;
    }
    const HilUsbCdc_Status status = HilUsbCdc_Write(&s_reply[s_reply_offset], (uint32_t)length);
    __set_PRIMASK(irq_state);
    if (status == HIL_USB_CDC_OK)
    {
      s_reply_offset += length;
    }
    return status;
  }

  if (s_rx_offset == s_rx_length)
  {
    s_rx_length = HilUsbCdc_Read(s_rx, sizeof(s_rx));
    s_rx_offset = 0U;
  }
  __set_PRIMASK(irq_state);

  while (s_rx_offset < s_rx_length)
  {
    size_t packet_length = 0U;
    const uint8_t byte = s_rx[s_rx_offset++];
    if (FrameRx_PushByte(&s_frame_rx, byte, s_packet, sizeof(s_packet), &packet_length) == FRAME_RX_COMPLETE)
    {
      s_reply_length = Dispatch(s_packet, packet_length, s_reply);
      s_reply_offset = 0U;
      if (s_reply_length != 0U)
      {
        break;
      }
    }
  }
  return HIL_USB_CDC_OK;
}
