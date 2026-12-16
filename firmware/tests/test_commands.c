#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "channels.h"
#include "clock.h"
#include "commands.h"
#include "device_info.h"
#include "heartbeat.h"
#include "link_stats.h"
#include "protocol.h"
#include "safe_state.h"

static uint32_t s_now_ms;

uint32_t Clock_Millis(void)
{
  return s_now_ms;
}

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
  static const uint8_t expected[] = {
    0x01,                                                             /* protocol_version */
    0x03, 0x04, 0x05,                                                 /* fw 3.4.5 */
    0xB2, 0xA1,                                                       /* board_id, LE */
    0xFF,                                                             /* max_payload */
    0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x1B, /* uid */
    0x04, 0x01, 0x02, 0x03, 0x04,                                     /* channel types */
    0x20                                                              /* max_channels */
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

static uint8_t Heartbeat(uint16_t timeout_ms, uint8_t *reply, size_t *reply_length)
{
  const uint8_t request[2] = {(uint8_t)timeout_ms, (uint8_t)(timeout_ms >> 8)};
  return Commands_Execute(PROTOCOL_MSG_HEARTBEAT, request, sizeof(request), reply, reply_length);
}

static void Reset(uint32_t now_ms)
{
  s_now_ms = now_ms;
  Channels_Init();
  SafeState_Init();
  Heartbeat_Init();
  LinkStats_Init();
}

static void TestHeartbeatResponseAndValidation(void)
{
  uint8_t reply[PACKET_MAX_PAYLOAD];
  size_t reply_length = 0U;
  Reset(0x12345678U);
  LinkStats_CountCrcError();
  for (int i = 0; i < 3; ++i)
  {
    LinkStats_CountFrameError();
  }

  assert(Heartbeat(0U, reply, &reply_length) == 0U);
  static const uint8_t expected[PROTOCOL_HEARTBEAT_RESPONSE_SIZE] = {
    0x78, 0x56, 0x34, 0x12, /* uptime_ms */
    PROTOCOL_SAFE_POWER_ON, /* safe_state */
    0x01, 0x00,             /* rx_crc_errors */
    0x03, 0x00};            /* rx_frame_errors */
  assert(reply_length == sizeof(expected));
  assert(memcmp(reply, expected, sizeof(expected)) == 0);
  assert(!Heartbeat_IsArmed());

  /* Range limits: 0 or 100..10000 ms. */
  assert(Heartbeat(99U, reply, &reply_length) == PROTOCOL_ERR_INVALID_ARG);
  assert(Heartbeat(10001U, reply, &reply_length) == PROTOCOL_ERR_INVALID_ARG);
  assert(!Heartbeat_IsArmed());
  assert(Heartbeat(100U, reply, &reply_length) == 0U);
  assert(Heartbeat(10000U, reply, &reply_length) == 0U);
  assert(Heartbeat_IsArmed());

  const uint8_t short_request = 0xE8U;
  assert(Commands_Execute(PROTOCOL_MSG_HEARTBEAT, &short_request, 1U, reply, &reply_length) ==
         PROTOCOL_ERR_BAD_LEN);
  assert(reply_length == 0U);
}

static void TestWatchdog(void)
{
  uint8_t reply[PACKET_MAX_PAYLOAD];
  size_t reply_length = 0U;

  /* Off at start-up: time alone changes nothing. */
  Reset(0U);
  s_now_ms = 60000U;
  Heartbeat_Process();
  assert(SafeState_Get() == PROTOCOL_SAFE_POWER_ON);

  /* Armed by HEARTBEAT, fed by the next one, expires after the full timeout.
   * The clock wraps in between. */
  Reset(0xFFFFFE00U);
  assert(Heartbeat(1000U, reply, &reply_length) == 0U);
  s_now_ms += 900U;
  Heartbeat_Process();
  assert(Heartbeat(1000U, reply, &reply_length) == 0U);
  s_now_ms += 999U;
  Heartbeat_Process();
  assert(Heartbeat_IsArmed());
  assert(SafeState_Get() == PROTOCOL_SAFE_POWER_ON);
  s_now_ms += 1U;
  Heartbeat_Process();
  assert(!Heartbeat_IsArmed());
  assert(SafeState_Get() == PROTOCOL_SAFE_HEARTBEAT_TIMEOUT);

  /* Other commands do not feed it. */
  Reset(0U);
  assert(Heartbeat(500U, reply, &reply_length) == 0U);
  s_now_ms = 400U;
  assert(Commands_Execute(PROTOCOL_MSG_PING, NULL, 0U, reply, &reply_length) == 0U);
  assert(Commands_Execute(PROTOCOL_MSG_GET_INFO, NULL, 0U, reply, &reply_length) == 0U);
  s_now_ms = 500U;
  Heartbeat_Process();
  assert(SafeState_Get() == PROTOCOL_SAFE_HEARTBEAT_TIMEOUT);

  /* timeout_ms 0 switches it off again. */
  Reset(0U);
  assert(Heartbeat(100U, reply, &reply_length) == 0U);
  assert(Heartbeat(0U, reply, &reply_length) == 0U);
  s_now_ms = 5000U;
  Heartbeat_Process();
  assert(SafeState_Get() == PROTOCOL_SAFE_POWER_ON);
}

static void TestResetToSafeAndCounters(void)
{
  uint8_t reply[PACKET_MAX_PAYLOAD];
  size_t reply_length = 9U;
  Reset(0U);
  assert(Heartbeat(1000U, reply, &reply_length) == 0U);

  assert(Commands_Execute(PROTOCOL_MSG_RESET_TO_SAFE, NULL, 0U, reply, &reply_length) == 0U);
  assert(reply_length == 0U);
  assert(SafeState_Get() == PROTOCOL_SAFE_HOST_REQUEST);
  assert(Heartbeat_IsArmed()); /* RESET_TO_SAFE leaves the watchdog alone. */
  const uint8_t extra = 0U;
  assert(Commands_Execute(PROTOCOL_MSG_RESET_TO_SAFE, &extra, 1U, reply, &reply_length) ==
         PROTOCOL_ERR_BAD_LEN);

  /* Counters saturate instead of wrapping. */
  for (uint32_t i = 0U; i < 0x10005U; ++i)
  {
    LinkStats_CountCrcError();
  }
  assert(LinkStats_CrcErrors() == 0xFFFFU);
  assert(LinkStats_FrameErrors() == 0U);
}

int main(void)
{
  TestGetInfo();
  TestPingAndUnknown();
  TestHeartbeatResponseAndValidation();
  TestWatchdog();
  TestResetToSafeAndCounters();
  puts("PASS: GET_INFO, PING, unknown command, HEARTBEAT layout and limits, watchdog, RESET_TO_SAFE, counters");
  return 0;
}
