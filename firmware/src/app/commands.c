#include "commands.h"

#include <string.h>

#include "clock.h"
#include "device_info.h"
#include "heartbeat.h"
#include "link_stats.h"
#include "protocol.h"
#include "safe_state.h"

#if !defined(MINIHIL_FW_VERSION_MAJOR) || !defined(MINIHIL_FW_VERSION_MINOR) || \
    !defined(MINIHIL_FW_VERSION_PATCH)
#error "MINIHIL_FW_VERSION_MAJOR/MINOR/PATCH must be defined by the build"
#endif

_Static_assert(7U + DEVICE_INFO_UID_SIZE + 1U == PROTOCOL_GET_INFO_SIZE,
               "GET_INFO layout changed: update docs/PROTOCOL.md");

static uint8_t Ping(const uint8_t *payload, size_t length, uint8_t *reply, size_t *reply_length)
{
  if (length > 0U)
  {
    memcpy(reply, payload, length);
  }
  *reply_length = length;
  return 0U;
}

/* Layout: docs/PROTOCOL.md section 8.2. */
static uint8_t GetInfo(size_t length, uint8_t *reply, size_t *reply_length)
{
  if (length != 0U)
  {
    return PROTOCOL_ERR_BAD_LEN;
  }

  const uint16_t board_id = DeviceInfo_BoardId();
  reply[0] = PROTOCOL_VERSION;
  reply[1] = MINIHIL_FW_VERSION_MAJOR;
  reply[2] = MINIHIL_FW_VERSION_MINOR;
  reply[3] = MINIHIL_FW_VERSION_PATCH;
  reply[4] = (uint8_t)board_id;
  reply[5] = (uint8_t)(board_id >> 8);
  reply[6] = PACKET_MAX_PAYLOAD;
  DeviceInfo_ReadUid(&reply[7]);
  reply[7U + DEVICE_INFO_UID_SIZE] = 0U; /* channel_type_count: none until M2. */
  *reply_length = PROTOCOL_GET_INFO_SIZE;
  return 0U;
}

static void PutU16(uint8_t *out, uint16_t value)
{
  out[0] = (uint8_t)value;
  out[1] = (uint8_t)(value >> 8);
}

static uint8_t ResetToSafe(size_t length)
{
  if (length != 0U)
  {
    return PROTOCOL_ERR_BAD_LEN;
  }
  /* The watchdog keeps its state (PROTOCOL.md 8.3). */
  SafeState_Enter(PROTOCOL_SAFE_HOST_REQUEST);
  return 0U;
}

/* Layout: docs/PROTOCOL.md section 8.4. */
static uint8_t HeartbeatCommand(const uint8_t *payload, size_t length, uint8_t *reply, size_t *reply_length)
{
  if (length != PROTOCOL_HEARTBEAT_REQUEST_SIZE)
  {
    return PROTOCOL_ERR_BAD_LEN;
  }
  const uint16_t timeout_ms = (uint16_t)(payload[0] | (payload[1] << 8));
  if ((timeout_ms != 0U) &&
      ((timeout_ms < PROTOCOL_HEARTBEAT_MIN_TIMEOUT_MS) || (timeout_ms > PROTOCOL_HEARTBEAT_MAX_TIMEOUT_MS)))
  {
    return PROTOCOL_ERR_INVALID_ARG;
  }

  Heartbeat_Feed(timeout_ms);
  const uint32_t uptime_ms = Clock_Millis();
  PutU16(&reply[0], (uint16_t)uptime_ms);
  PutU16(&reply[2], (uint16_t)(uptime_ms >> 16));
  reply[4] = SafeState_Get();
  PutU16(&reply[5], LinkStats_CrcErrors());
  PutU16(&reply[7], LinkStats_FrameErrors());
  *reply_length = PROTOCOL_HEARTBEAT_RESPONSE_SIZE;
  return 0U;
}

uint8_t Commands_Execute(uint8_t msg_type, const uint8_t *payload, size_t length, uint8_t *reply,
                         size_t *reply_length)
{
  *reply_length = 0U;
  switch (msg_type)
  {
    case PROTOCOL_MSG_PING:
      return Ping(payload, length, reply, reply_length);
    case PROTOCOL_MSG_GET_INFO:
      return GetInfo(length, reply, reply_length);
    case PROTOCOL_MSG_RESET_TO_SAFE:
      return ResetToSafe(length);
    case PROTOCOL_MSG_HEARTBEAT:
      return HeartbeatCommand(payload, length, reply, reply_length);
    default:
      return PROTOCOL_ERR_UNKNOWN_CMD;
  }
}
