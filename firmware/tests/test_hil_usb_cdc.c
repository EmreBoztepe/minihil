#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "clock.h"
#include "crc16.h"
#include "device_info.h"
#include "heartbeat.h"
#include "link_stats.h"
#include "safe_state.h"
#include "frame.h"
#include "hil_usb_cdc.h"
#include "hil_usb_cdc_port.h"
#include "host_link.h"
#include "host_transport.h"
#include "packet.h"
#include "usb_device.h"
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
void UsbDevice_Init(void) {}

uint32_t Clock_Millis(void)
{
  return 0x01020304U;
}

uint16_t DeviceInfo_BoardId(void)
{
  return 0x0001U;
}

void DeviceInfo_ReadUid(uint8_t uid[DEVICE_INFO_UID_SIZE])
{
  for (uint8_t i = 0U; i < DEVICE_INFO_UID_SIZE; ++i)
  {
    uid[i] = (uint8_t)(0x10U + i);
  }
}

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

static void PollProtocol(void)
{
  assert(HostTransport_Process());
  HostLink_Process();
}

static void TestPingAfterReconnect(void)
{
  Configure();
  HilUsbCdc_OnReceive(s_ping_request, 5U);
  PollProtocol();
  HilUsbCdc_OnDeInit();
  HilUsbCdc_OnConfigured();

  /* A new request is accepted even when the previous connection left a partial frame. */
  HilUsbCdc_OnReceive(s_ping_request, 7U);
  PollProtocol();
  PollProtocol();
  assert(s_tx_count == 0U);
  HilUsbCdc_OnReceive(&s_ping_request[7], sizeof(s_ping_request) - 7U);
  PollProtocol();
  PollProtocol();
  assert(s_tx_count == 1U);
  assert(s_last_tx_length == sizeof(s_ping_reply));
  assert(memcmp(s_last_tx, s_ping_reply, sizeof(s_ping_reply)) == 0);
  HilUsbCdc_OnTransmitComplete();

  HilUsbCdc_OnReceive(s_ping_request, sizeof(s_ping_request));
  PollProtocol();
  HilUsbCdc_OnDeInit();
  HilUsbCdc_OnConfigured();
  PollProtocol();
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
    PollProtocol();
    if (offset + length < request_length)
    {
      PollProtocol();
      assert(s_tx_count == 0U);
    }
  }

  /* Submit the first chunk and hold its ownership until USB completes it. */
  PollProtocol();
  assert(s_tx_count == 1U);
  assert(s_last_tx_length == HIL_USB_CDC_PACKET_SIZE);
  assert(memcmp(s_last_tx, reply, s_last_tx_length) == 0);
  PollProtocol();
  assert(s_tx_count == 1U);
  HilUsbCdc_OnTransmitComplete();

  /* A busy USB class keeps the chunk queued for the next pass. */
  s_tx_result = USBD_BUSY;
  PollProtocol();
  assert(s_tx_count == 2U);
  s_tx_result = USBD_OK;
  for (size_t offset = HIL_USB_CDC_PACKET_SIZE; offset < reply_length; offset += HIL_USB_CDC_PACKET_SIZE)
  {
    size_t length = reply_length - offset;
    if (length > HIL_USB_CDC_PACKET_SIZE)
    {
      length = HIL_USB_CDC_PACKET_SIZE;
    }
    PollProtocol();
    assert(s_last_tx_length == length);
    assert(memcmp(s_last_tx, &reply[offset], length) == 0);
    HilUsbCdc_OnTransmitComplete();
  }

  PollProtocol();
  PollProtocol();
  assert(s_last_tx_length == sizeof(empty_reply));
  assert(memcmp(s_last_tx, empty_reply, sizeof(empty_reply)) == 0);
}

static void TestTransportSessionsAndFaults(void)
{
  uint8_t data[100];
  uint8_t received[HIL_USB_CDC_PACKET_SIZE];
  memset(data, 0x5A, sizeof(data));

  Configure();
  const uint32_t session = HostTransport_Session();
  assert(HostTransport_Write(session + 1U, data, 4U) == 0U);
  assert(s_tx_count == 0U);

  s_tx_result = USBD_FAIL;
  assert(HostTransport_Write(session, data, 4U) == 0U);
  assert(!HostTransport_Process());
  assert(HostTransport_Process()); /* A fault is reported once. */
  s_tx_result = USBD_OK;
  assert(HostTransport_Write(session, data, sizeof(data)) == HIL_USB_CDC_PACKET_SIZE);
  assert(HostTransport_Write(session, data, 4U) == 0U); /* Previous chunk still in flight. */
  HilUsbCdc_OnTransmitComplete();

  HilUsbCdc_OnReceive(data, 4U);
  assert(HostTransport_Read(session + 1U, received, sizeof(received)) == 0U);
  assert(HostTransport_Read(session, received, sizeof(received)) == 4U);

  HilUsbCdc_OnDeInit();
  HilUsbCdc_OnConfigured();
  assert(HostTransport_Session() != session);
  HilUsbCdc_OnReceive(data, 4U);
  assert(HostTransport_Read(session, received, sizeof(received)) == 0U);
  assert(HostTransport_Write(session, data, 4U) == 0U);
  assert(s_irq_mask == 0U);
}

static void TestGetInfo(void)
{
  /* GET_INFO request, seq = 3: the example frame in docs/PROTOCOL.md. */
  static const uint8_t request[] = {0x05, 0x01, 0x01, 0x02, 0x03, 0x01, 0x03, 0xD9, 0x55, 0x00};
  static const uint8_t info[] = {
    0x01, 0x03, 0x04, 0x05, 0x01, 0x00, 0xFF, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15,
    0x16, 0x17, 0x18, 0x19, 0x1A, 0x1B, 0x06, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x20};
  const PacketHeader header = {PROTOCOL_VERSION, PROTOCOL_KIND_RESPONSE, PROTOCOL_MSG_GET_INFO, 3U,
                               sizeof(info)};
  uint8_t reply[FRAME_MAX_WIRE_SIZE];
  size_t reply_length = 0U;
  assert(Packet_EncodeFrame(&header, info, reply, sizeof(reply), &reply_length));

  Configure();
  HilUsbCdc_OnReceive(request, sizeof(request));
  PollProtocol();
  PollProtocol();
  assert(s_tx_count == 1U);
  assert(s_last_tx_length == reply_length);
  assert(memcmp(s_last_tx, reply, reply_length) == 0);
  HilUsbCdc_OnTransmitComplete();
}

static void TestHeartbeatAndLinkLoss(void)
{
  /* HEARTBEAT request, seq = 0x0102, timeout_ms = 1000: the example frame in docs/PROTOCOL.md. */
  static const uint8_t request[] = {0x0B, 0x01, 0x01, 0x04, 0x02, 0x01, 0x02, 0xE8, 0x03, 0x02, 0x3D, 0x00};
  static const uint8_t garbage[] = {0x02, 0x01, 0x00, 0x05, 0x01, 0x00}; /* short packet, bad COBS */

  Configure();
  /* Configure() replaced the previous test's connection, which counts as a link
   * loss. Let host_link see it, then start from a clean safe state. */
  PollProtocol();
  SafeState_Init();
  Heartbeat_Init();
  LinkStats_Init();
  HilUsbCdc_OnReceive(garbage, sizeof(garbage));
  PollProtocol();
  PollProtocol();
  assert(LinkStats_FrameErrors() == 2U);

  HilUsbCdc_OnReceive(request, sizeof(request));
  PollProtocol();
  PollProtocol();
  assert(Heartbeat_IsArmed());
  const uint8_t status[PROTOCOL_HEARTBEAT_RESPONSE_SIZE] = {0x04, 0x03, 0x02, 0x01, PROTOCOL_SAFE_POWER_ON,
                                                            0x00, 0x00, 0x02, 0x00};
  const PacketHeader header = {PROTOCOL_VERSION, PROTOCOL_KIND_RESPONSE, PROTOCOL_MSG_HEARTBEAT, 0x0102U,
                               PROTOCOL_HEARTBEAT_RESPONSE_SIZE};
  uint8_t reply[FRAME_MAX_WIRE_SIZE];
  size_t reply_length = 0U;
  assert(Packet_EncodeFrame(&header, status, reply, sizeof(reply), &reply_length));
  assert(s_last_tx_length == reply_length);
  assert(memcmp(s_last_tx, reply, reply_length) == 0);
  HilUsbCdc_OnTransmitComplete();

  /* Unplugging USB makes the outputs safe at once and switches the watchdog off. */
  HilUsbCdc_OnDeInit();
  PollProtocol();
  assert(SafeState_Get() == PROTOCOL_SAFE_LINK_DISCONNECT);
  assert(!Heartbeat_IsArmed());

  /* Connecting again is not a link loss. */
  SafeState_Enter(PROTOCOL_SAFE_HOST_REQUEST);
  HilUsbCdc_OnConfigured();
  PollProtocol();
  assert(SafeState_Get() == PROTOCOL_SAFE_HOST_REQUEST);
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
  PollProtocol();
  PollProtocol();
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
    PollProtocol();
    PollProtocol();

    PacketHeader response = {PROTOCOL_VERSION, PROTOCOL_KIND_ERROR, cases[i].msg_type, 0x1234U, 1U};
    uint8_t reply[FRAME_MAX_WIRE_SIZE];
    size_t reply_length = 0U;
    assert(Packet_EncodeFrame(&response, &cases[i].error, reply, sizeof(reply), &reply_length));
    assert(s_tx_count == i + 1U);
    assert(s_last_tx_length == reply_length);
    assert(memcmp(s_last_tx, reply, reply_length) == 0);
    HilUsbCdc_OnTransmitComplete();
  }

  /* A channel error carries [index, reason] after the code: SET on channel 5,
   * none configured. */
  const uint8_t set[] = {5U, 0x01U, 0x00U};
  const PacketHeader request_header = {PROTOCOL_VERSION, PROTOCOL_KIND_REQUEST, PROTOCOL_MSG_SET, 0x0007U,
                                       sizeof(set)};
  uint8_t request[FRAME_MAX_WIRE_SIZE];
  size_t request_length = 0U;
  assert(Packet_EncodeFrame(&request_header, set, request, sizeof(request), &request_length));
  HilUsbCdc_OnReceive(request, (uint32_t)request_length);
  PollProtocol();
  PollProtocol();
  const uint8_t detail[] = {PROTOCOL_ERR_INVALID_ARG, 5U, PROTOCOL_CH_BAD_INDEX};
  const PacketHeader response = {PROTOCOL_VERSION, PROTOCOL_KIND_ERROR, PROTOCOL_MSG_SET, 0x0007U,
                                 sizeof(detail)};
  uint8_t reply[FRAME_MAX_WIRE_SIZE];
  size_t reply_length = 0U;
  assert(Packet_EncodeFrame(&response, detail, reply, sizeof(reply), &reply_length));
  assert(s_last_tx_length == reply_length);
  assert(memcmp(s_last_tx, reply, reply_length) == 0);
  HilUsbCdc_OnTransmitComplete();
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
  TestGetInfo();
  TestHeartbeatAndLinkLoss();
  TestTransportSessionsAndFaults();

  puts("PASS: USB transport and sessions, PING, GET_INFO and HEARTBEAT framing, link loss and errors, reply backpressure, reconnect and IRQ restoration");
  return 0;
}
