#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "crc16.h"
#include "frame.h"
#include "hil_usb_cdc.h"
#include "hil_usb_cdc_port.h"
#include "packet.h"
#include "usb_device.h"
#include "usb_protocol.h"
#include "usbd_cdc_if.h"

USBD_HandleTypeDef hUsbDeviceFS;
static uint32_t s_irq_mask;
static uint32_t s_rx_arm_count;
static uint32_t s_tx_count;
static uint8_t s_rx_arm_result;
static uint8_t s_tx_result;
static uint8_t *s_last_tx;
static uint16_t s_last_tx_length;

static const uint8_t s_ping_request[] = {0x05, 0x01, 0x01, 0x01, 0x01, 0x06,
                                        0x02, 0x68, 0x69, 0x11, 0x30, 0x00};
static const uint8_t s_ping_reply[] = {0x05, 0x01, 0x02, 0x01, 0x01, 0x06,
                                      0x02, 0x68, 0x69, 0x93, 0xE8, 0x00};

uint32_t __get_PRIMASK(void) { return s_irq_mask; }
void __disable_irq(void) { s_irq_mask = 1U; }
void __set_PRIMASK(uint32_t value) { s_irq_mask = value; }

uint8_t CDC_Transmit_FS(uint8_t *data, uint16_t length)
{
  assert(s_irq_mask == 1U);
  ++s_tx_count;
  s_last_tx = data;
  s_last_tx_length = length;
  return s_tx_result;
}

uint8_t USBD_CDC_ReceivePacket(USBD_HandleTypeDef *device)
{
  assert(s_irq_mask == 1U);
  assert(device == &hUsbDeviceFS);
  ++s_rx_arm_count;
  return s_rx_arm_result;
}

static void Configure(void)
{
  s_rx_arm_count = 0U;
  s_tx_count = 0U;
  s_rx_arm_result = USBD_OK;
  s_tx_result = USBD_OK;
  s_irq_mask = 0U;
  hUsbDeviceFS.dev_state = USBD_STATE_CONFIGURED;
  HilUsbCdc_Init();
  HilUsbCdc_OnConfigured();
}

static HilUsbCdc_Status PollProtocol(void)
{
  assert(HilUsbCdc_Process() == HIL_USB_CDC_OK);
  return UsbProtocol_Process();
}

static void TestPingAfterReconnect(void)
{
  Configure();
  HilUsbCdc_OnReceive(s_ping_request, 5U);
  assert(PollProtocol() == HIL_USB_CDC_OK);
  HilUsbCdc_OnDeInit();
  HilUsbCdc_OnConfigured();

  /* A new request is accepted even when the previous connection left a partial frame. */
  HilUsbCdc_OnReceive(s_ping_request, 7U);
  assert(PollProtocol() == HIL_USB_CDC_OK);
  assert(PollProtocol() == HIL_USB_CDC_OK);
  assert(s_tx_count == 0U);
  HilUsbCdc_OnReceive(&s_ping_request[7], sizeof(s_ping_request) - 7U);
  assert(PollProtocol() == HIL_USB_CDC_OK);
  assert(PollProtocol() == HIL_USB_CDC_OK);
  assert(s_tx_count == 1U);
  assert(s_last_tx_length == sizeof(s_ping_reply));
  assert(memcmp(s_last_tx, s_ping_reply, sizeof(s_ping_reply)) == 0);
  HilUsbCdc_OnTransmitComplete();

  HilUsbCdc_OnReceive(s_ping_request, sizeof(s_ping_request));
  assert(PollProtocol() == HIL_USB_CDC_OK);
  HilUsbCdc_OnDeInit();
  HilUsbCdc_OnConfigured();
  assert(PollProtocol() == HIL_USB_CDC_OK);
  assert(s_tx_count == 1U); /* The staged response belonged to the previous connection. */
  assert(s_irq_mask == 0U);
}

static void TestMaxPingAndBackpressure(void)
{
  static const uint8_t empty_ping[] = {0x06, 0x01, 0x01, 0x01, 0x34, 0x12, 0x03, 0x21, 0xEB, 0x00};
  static const uint8_t empty_reply[] = {0x06, 0x01, 0x02, 0x01, 0x34, 0x12, 0x03, 0xF3, 0x05, 0x00};
  uint8_t payload[PACKET_MAX_PAYLOAD];
  for (size_t i = 0U; i < sizeof(payload); ++i)
  {
    payload[i] = (uint8_t)i;
  }

  PacketHeader header = {PROTOCOL_VERSION, PROTOCOL_KIND_REQUEST, PROTOCOL_MSG_PING, 0x4321U, sizeof(payload)};
  uint8_t requests[FRAME_MAX_WIRE_SIZE + sizeof(empty_ping)];
  size_t request_length = 0U;
  assert(Packet_EncodeFrame(&header, payload, requests, sizeof(requests), &request_length));
  memcpy(&requests[request_length], empty_ping, sizeof(empty_ping));
  request_length += sizeof(empty_ping);

  header.kind = PROTOCOL_KIND_RESPONSE;
  uint8_t reply[FRAME_MAX_WIRE_SIZE];
  size_t reply_length = 0U;
  assert(Packet_EncodeFrame(&header, payload, reply, sizeof(reply), &reply_length));

  Configure();
  for (size_t offset = 0U; offset < request_length; offset += HIL_USB_CDC_PACKET_SIZE)
  {
    size_t length = request_length - offset;
    if (length > HIL_USB_CDC_PACKET_SIZE)
    {
      length = HIL_USB_CDC_PACKET_SIZE;
    }
    HilUsbCdc_OnReceive(&requests[offset], (uint32_t)length);
    assert(PollProtocol() == HIL_USB_CDC_OK);
    if (offset + length < request_length)
    {
      assert(PollProtocol() == HIL_USB_CDC_OK);
      assert(s_tx_count == 0U);
    }
  }

  /* Submit the first chunk and hold its ownership until USB completes it. */
  assert(PollProtocol() == HIL_USB_CDC_OK);
  assert(s_tx_count == 1U);
  assert(s_last_tx_length == HIL_USB_CDC_PACKET_SIZE);
  assert(memcmp(s_last_tx, reply, s_last_tx_length) == 0);
  assert(PollProtocol() == HIL_USB_CDC_BUSY);
  assert(s_tx_count == 1U);
  HilUsbCdc_OnTransmitComplete();

  s_tx_result = USBD_BUSY;
  assert(PollProtocol() == HIL_USB_CDC_BUSY);
  s_tx_result = USBD_OK;
  for (size_t offset = HIL_USB_CDC_PACKET_SIZE; offset < reply_length; offset += HIL_USB_CDC_PACKET_SIZE)
  {
    size_t length = reply_length - offset;
    if (length > HIL_USB_CDC_PACKET_SIZE)
    {
      length = HIL_USB_CDC_PACKET_SIZE;
    }
    assert(PollProtocol() == HIL_USB_CDC_OK);
    assert(s_last_tx_length == length);
    assert(memcmp(s_last_tx, &reply[offset], length) == 0);
    HilUsbCdc_OnTransmitComplete();
  }

  assert(PollProtocol() == HIL_USB_CDC_OK);
  assert(PollProtocol() == HIL_USB_CDC_OK);
  assert(s_last_tx_length == sizeof(empty_reply));
  assert(memcmp(s_last_tx, empty_reply, sizeof(empty_reply)) == 0);
}

static void TestRejectedPackets(void)
{
  static const struct
  {
    uint8_t version;
    uint8_t kind;
    uint8_t msg_type;
    uint8_t length;
    uint8_t error;
  } cases[] = {
    {2U, PROTOCOL_KIND_REQUEST, PROTOCOL_MSG_PING, 0U, PROTOCOL_ERR_BAD_VERSION},
    {PROTOCOL_VERSION, PROTOCOL_KIND_RESPONSE, PROTOCOL_MSG_PING, 0U, PROTOCOL_ERR_BAD_KIND},
    {PROTOCOL_VERSION, PROTOCOL_KIND_REQUEST, 0x7FU, 0U, PROTOCOL_ERR_UNKNOWN_CMD},
    {PROTOCOL_VERSION, PROTOCOL_KIND_REQUEST, PROTOCOL_MSG_PING, 1U, PROTOCOL_ERR_BAD_LEN},
  };

  Configure();
  uint8_t bad_crc[sizeof(s_ping_request)];
  memcpy(bad_crc, s_ping_request, sizeof(bad_crc));
  bad_crc[sizeof(bad_crc) - 2U] ^= 1U;
  HilUsbCdc_OnReceive(bad_crc, sizeof(bad_crc));
  assert(PollProtocol() == HIL_USB_CDC_OK);
  assert(PollProtocol() == HIL_USB_CDC_OK);
  assert(s_tx_count == 0U);

  for (size_t i = 0U; i < sizeof(cases) / sizeof(cases[0]); ++i)
  {
    uint8_t packet[] = {cases[i].version, cases[i].kind, cases[i].msg_type,
                        0x34U, 0x12U, cases[i].length, 0U, 0U};
    const uint16_t crc = Crc16_Ccitt(packet, PACKET_HEADER_SIZE);
    packet[PACKET_HEADER_SIZE] = (uint8_t)crc;
    packet[PACKET_HEADER_SIZE + 1U] = (uint8_t)(crc >> 8);
    uint8_t request[FRAME_MAX_WIRE_SIZE];
    size_t request_length = 0U;
    assert(Frame_Encode(packet, sizeof(packet), request, sizeof(request), &request_length));
    HilUsbCdc_OnReceive(request, (uint32_t)request_length);
    assert(PollProtocol() == HIL_USB_CDC_OK);
    assert(PollProtocol() == HIL_USB_CDC_OK);

    PacketHeader response = {PROTOCOL_VERSION, PROTOCOL_KIND_ERROR, cases[i].msg_type, 0x1234U, 1U};
    uint8_t reply[FRAME_MAX_WIRE_SIZE];
    size_t reply_length = 0U;
    assert(Packet_EncodeFrame(&response, &cases[i].error, reply, sizeof(reply), &reply_length));
    assert(s_tx_count == i + 1U);
    assert(s_last_tx_length == reply_length);
    assert(memcmp(s_last_tx, reply, reply_length) == 0);
    HilUsbCdc_OnTransmitComplete();
  }
}

int main(void)
{
  uint8_t packet[64];
  uint8_t received[64];
  for (uint32_t i = 0U; i < sizeof(packet); ++i)
  {
    packet[i] = (uint8_t)i;
  }

  HilUsbCdc_Init();
  assert(!HilUsbCdc_IsConfigured());
  assert(!HilUsbCdc_CanWrite());
  assert(HilUsbCdc_Process() == HIL_USB_CDC_NOT_READY);
  assert(HilUsbCdc_Write(packet, 1U) == HIL_USB_CDC_NOT_READY);
  assert(HilUsbCdc_Read(received, sizeof(received)) == 0U);

  Configure();
  HilUsbCdc_OnReceive(packet, sizeof(packet));
  assert(HilUsbCdc_Read(received, 17U) == 17U);
  assert(HilUsbCdc_Process() == HIL_USB_CDC_OK);
  assert(s_rx_arm_count == 0U);
  assert(HilUsbCdc_Read(&received[17], 47U) == 47U);
  assert(memcmp(packet, received, sizeof(packet)) == 0);
  assert(HilUsbCdc_Read(received, sizeof(received)) == 0U);
  assert(HilUsbCdc_Process() == HIL_USB_CDC_OK);
  assert(s_rx_arm_count == 1U);
  assert(HilUsbCdc_Process() == HIL_USB_CDC_OK);
  assert(s_rx_arm_count == 1U);

  HilUsbCdc_OnReceive(packet, 0U);
  assert(HilUsbCdc_Process() == HIL_USB_CDC_OK);
  assert(s_rx_arm_count == 2U);

  HilUsbCdc_OnReceive(packet, 3U);
  s_rx_arm_result = USBD_FAIL;
  assert(HilUsbCdc_Read(received, sizeof(received)) == 3U);
  assert(HilUsbCdc_Process() == HIL_USB_CDC_IO_ERROR);
  s_rx_arm_result = USBD_OK;
  assert(HilUsbCdc_Process() == HIL_USB_CDC_OK);
  assert(s_rx_arm_count == 4U);

  Configure();
  assert(HilUsbCdc_Write(packet, sizeof(packet)) == HIL_USB_CDC_OK);
  assert(s_last_tx != packet);
  assert(s_last_tx_length == sizeof(packet));
  assert(!HilUsbCdc_CanWrite());
  packet[0] = 0xEEU;
  assert(s_last_tx[0] == 0U);
  assert(HilUsbCdc_Write(packet, 1U) == HIL_USB_CDC_BUSY);
  assert(s_tx_count == 1U);
  assert(s_last_tx[0] == 0U);
  HilUsbCdc_OnTransmitComplete();
  assert(HilUsbCdc_CanWrite());
  assert(HilUsbCdc_Write(packet, 1U) == HIL_USB_CDC_OK);
  assert(s_last_tx[0] == 0xEEU);
  HilUsbCdc_OnTransmitComplete();

  s_tx_result = USBD_BUSY;
  assert(HilUsbCdc_Write(packet, 1U) == HIL_USB_CDC_BUSY);
  assert(HilUsbCdc_CanWrite());
  s_tx_result = USBD_FAIL;
  assert(HilUsbCdc_Write(packet, 1U) == HIL_USB_CDC_IO_ERROR);
  assert(HilUsbCdc_CanWrite());
  assert(HilUsbCdc_Write(NULL, 1U) == HIL_USB_CDC_INVALID_ARGUMENT);
  assert(HilUsbCdc_Write(packet, 0U) == HIL_USB_CDC_INVALID_ARGUMENT);
  assert(HilUsbCdc_Write(packet, 65U) == HIL_USB_CDC_INVALID_ARGUMENT);

  Configure();
  HilUsbCdc_OnReceive(packet, 4U);
  assert(HilUsbCdc_Write(packet, 4U) == HIL_USB_CDC_OK);
  HilUsbCdc_OnDeInit();
  assert(!HilUsbCdc_IsConfigured());
  assert(HilUsbCdc_Read(received, sizeof(received)) == 0U);
  assert(HilUsbCdc_Process() == HIL_USB_CDC_NOT_READY);
  HilUsbCdc_OnConfigured();
  assert(HilUsbCdc_CanWrite());
  assert(HilUsbCdc_Read(received, sizeof(received)) == 0U);
  assert(HilUsbCdc_Process() == HIL_USB_CDC_OK);
  assert(s_rx_arm_count == 0U);

  hUsbDeviceFS.dev_state = USBD_STATE_DEFAULT;
  assert(!HilUsbCdc_IsConfigured());
  assert(HilUsbCdc_Write(packet, 1U) == HIL_USB_CDC_NOT_READY);
  hUsbDeviceFS.dev_state = USBD_STATE_CONFIGURED;
  s_irq_mask = 1U;
  assert(HilUsbCdc_IsConfigured());
  assert(HilUsbCdc_CanWrite());
  assert(HilUsbCdc_Read(received, sizeof(received)) == 0U);
  assert(HilUsbCdc_Process() == HIL_USB_CDC_OK);
  assert(HilUsbCdc_Write(packet, 1U) == HIL_USB_CDC_OK);
  assert(s_irq_mask == 1U);

  TestPingAfterReconnect();
  TestMaxPingAndBackpressure();
  TestRejectedPackets();

  puts("PASS: USB transport, PING framing and errors, reply backpressure, reconnect and IRQ restoration");
  return 0;
}
