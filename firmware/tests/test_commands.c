#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "commands.h"
#include "device_info.h"
#include "protocol.h"

/* Fake board identity; the build defines firmware version 3.4.5. */
uint16_t DeviceInfo_BoardId(void)
{
  return 0xA1B2U;
}

void DeviceInfo_ReadUid(uint8_t uid[DEVICE_INFO_UID_SIZE])
{
  for (uint8_t i = 0U; i < DEVICE_INFO_UID_SIZE; ++i)
  {
    uid[i] = (uint8_t)(0x10U + i);
  }
}

static void TestGetInfo(void)
{
  static const uint8_t expected[PROTOCOL_GET_INFO_SIZE] = {
    0x01,                                                             /* protocol_version */
    0x03, 0x04, 0x05,                                                 /* fw 3.4.5 */
    0xB2, 0xA1,                                                       /* board_id, LE */
    0xFF,                                                             /* max_payload */
    0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x1B, /* uid */
    0x00                                                              /* channel types */
  };
  uint8_t reply[PACKET_MAX_PAYLOAD];
  size_t reply_length = 99U;

  memset(reply, 0xEE, sizeof(reply));
  assert(Commands_Execute(PROTOCOL_MSG_GET_INFO, NULL, 0U, reply, &reply_length) == 0U);
  assert(reply_length == sizeof(expected));
  assert(memcmp(reply, expected, sizeof(expected)) == 0);
  assert(reply[sizeof(expected)] == 0xEEU); /* Nothing written past the response. */

  const uint8_t extra = 0U;
  assert(Commands_Execute(PROTOCOL_MSG_GET_INFO, &extra, 1U, reply, &reply_length) == PROTOCOL_ERR_BAD_LEN);
  assert(reply_length == 0U);
}

static void TestPingAndUnknown(void)
{
  uint8_t payload[PACKET_MAX_PAYLOAD];
  uint8_t reply[PACKET_MAX_PAYLOAD];
  size_t reply_length = 0U;
  for (size_t i = 0U; i < sizeof(payload); ++i)
  {
    payload[i] = (uint8_t)~i;
  }

  assert(Commands_Execute(PROTOCOL_MSG_PING, payload, sizeof(payload), reply, &reply_length) == 0U);
  assert(reply_length == sizeof(payload));
  assert(memcmp(reply, payload, sizeof(payload)) == 0);
  assert(Commands_Execute(PROTOCOL_MSG_PING, NULL, 0U, reply, &reply_length) == 0U);
  assert(reply_length == 0U);

  reply_length = 7U;
  assert(Commands_Execute(0x7FU, NULL, 0U, reply, &reply_length) == PROTOCOL_ERR_UNKNOWN_CMD);
  assert(reply_length == 0U);
}

int main(void)
{
  TestGetInfo();
  TestPingAndUnknown();
  puts("PASS: GET_INFO layout and length check, PING echo, unknown command");
  return 0;
}
