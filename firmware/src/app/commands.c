#include "commands.h"

#include <string.h>

#include "device_info.h"
#include "protocol.h"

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
    default:
      return PROTOCOL_ERR_UNKNOWN_CMD;
  }
}
