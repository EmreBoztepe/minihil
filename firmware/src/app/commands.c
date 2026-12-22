#include "commands.h"

#include <string.h>

#include "channels.h"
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
_Static_assert(1U + PROTOCOL_CHANNEL_ENTRIES_MAX * PROTOCOL_CHANNEL_ENTRY_SIZE <= PACKET_MAX_PAYLOAD,
               "GET_CONFIG response must fit one packet");

/* Channel types this firmware implements, reported by GET_INFO. */
static const uint8_t s_channel_types[] = {PROTOCOL_CHANNEL_GPIO_OUT, PROTOCOL_CHANNEL_GPIO_IN,
                                          PROTOCOL_CHANNEL_DAC_OUT, PROTOCOL_CHANNEL_ADC_IN,
                                          PROTOCOL_CHANNEL_PWM_OUT, PROTOCOL_CHANNEL_FREQ_IN};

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
  reply[PROTOCOL_GET_INFO_SIZE - 1U] = (uint8_t)sizeof(s_channel_types);
  memcpy(&reply[PROTOCOL_GET_INFO_SIZE], s_channel_types, sizeof(s_channel_types));
  reply[PROTOCOL_GET_INFO_SIZE + sizeof(s_channel_types)] = CHANNELS_MAX;
  *reply_length = PROTOCOL_GET_INFO_SIZE + sizeof(s_channel_types) + 1U;
  return 0U;
}

static void PutU16(uint8_t *out, uint16_t value)
{
  out[0] = (uint8_t)value;
  out[1] = (uint8_t)(value >> 8);
}

/* Error detail of channel commands: [index, reason] after the error code. */
static uint8_t ChannelError(uint8_t error, const ChannelsFault *fault, uint8_t *reply, size_t *reply_length)
{
  if (error == PROTOCOL_ERR_INVALID_ARG)
  {
    reply[0] = fault->index;
    reply[1] = fault->reason;
    *reply_length = 2U;
  }
  return error;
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

/* ---- Channel commands (PROTOCOL.md 8.6-8.13) ---------------------------- */

static uint8_t ConfigChannel(const uint8_t *payload, size_t length, uint8_t *reply, size_t *reply_length)
{
  const size_t count = length / PROTOCOL_CHANNEL_ENTRY_SIZE;
  if ((count == 0U) || (count > PROTOCOL_CHANNEL_ENTRIES_MAX) ||
      ((length % PROTOCOL_CHANNEL_ENTRY_SIZE) != 0U))
  {
    return PROTOCOL_ERR_BAD_LEN;
  }
  ChannelsFault fault;
  return ChannelError(Channels_Stage(payload, count, &fault), &fault, reply, reply_length);
}

static uint8_t ConfigCommit(const uint8_t *payload, size_t length, uint8_t *reply, size_t *reply_length)
{
  if (length != 1U)
  {
    return PROTOCOL_ERR_BAD_LEN;
  }
  ChannelsFault fault;
  const uint8_t error = Channels_Commit(payload[0], &fault);
  if (error != 0U)
  {
    return ChannelError(error, &fault, reply, reply_length);
  }
  /* A new configuration always starts passive (K13). */
  SafeState_Enter(PROTOCOL_SAFE_CONFIGURED);
  return 0U;
}

static uint8_t GetConfig(const uint8_t *payload, size_t length, uint8_t *reply, size_t *reply_length)
{
  if (length != 1U)
  {
    return PROTOCOL_ERR_BAD_LEN;
  }
  const uint8_t count = Channels_Count();
  const uint8_t first = payload[0];
  size_t entries = (first < count) ? (size_t)(count - first) : 0U;
  entries = (entries > PROTOCOL_CHANNEL_ENTRIES_MAX) ? PROTOCOL_CHANNEL_ENTRIES_MAX : entries;
  reply[0] = count;
  for (size_t i = 0U; i < entries; ++i)
  {
    Channels_GetEntry((uint8_t)(first + i), &reply[1U + i * PROTOCOL_CHANNEL_ENTRY_SIZE]);
  }
  *reply_length = 1U + entries * PROTOCOL_CHANNEL_ENTRY_SIZE;
  return 0U;
}

static uint8_t Set(const uint8_t *payload, size_t length, uint8_t *reply, size_t *reply_length)
{
  if (length != 3U)
  {
    return PROTOCOL_ERR_BAD_LEN;
  }
  ChannelsFault fault;
  const uint16_t value = (uint16_t)(payload[1] | (payload[2] << 8));
  return ChannelError(Channels_Set(payload[0], value, &fault), &fault, reply, reply_length);
}

static uint8_t SetPwm(const uint8_t *payload, size_t length, uint8_t *reply, size_t *reply_length)
{
  if (length != PROTOCOL_SET_PWM_SIZE)
  {
    return PROTOCOL_ERR_BAD_LEN;
  }
  ChannelsFault fault;
  const uint32_t frequency_mhz = (uint32_t)payload[1] | ((uint32_t)payload[2] << 8) |
                                 ((uint32_t)payload[3] << 16) | ((uint32_t)payload[4] << 24);
  const uint16_t duty = (uint16_t)(payload[5] | (payload[6] << 8));
  return ChannelError(Channels_SetPwm(payload[0], frequency_mhz, duty, &fault), &fault, reply, reply_length);
}

static uint8_t Read(const uint8_t *payload, size_t length, uint8_t *reply, size_t *reply_length)
{
  if (length != 1U)
  {
    return PROTOCOL_ERR_BAD_LEN;
  }
  ChannelsFault fault;
  return ChannelError(Channels_Read(payload[0], reply, reply_length, &fault), &fault, reply, reply_length);
}

/* Commands with an empty request and an empty response. */
static uint8_t NoPayload(size_t length, void (*action)(void))
{
  if (length != 0U)
  {
    return PROTOCOL_ERR_BAD_LEN;
  }
  action();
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
    case PROTOCOL_MSG_CONFIG_BEGIN:
      return NoPayload(length, Channels_Begin);
    case PROTOCOL_MSG_CONFIG_CHANNEL:
      return ConfigChannel(payload, length, reply, reply_length);
    case PROTOCOL_MSG_CONFIG_COMMIT:
      return ConfigCommit(payload, length, reply, reply_length);
    case PROTOCOL_MSG_GET_CONFIG:
      return GetConfig(payload, length, reply, reply_length);
    case PROTOCOL_MSG_SET:
      return Set(payload, length, reply, reply_length);
    case PROTOCOL_MSG_SET_PWM:
      return SetPwm(payload, length, reply, reply_length);
    case PROTOCOL_MSG_READ:
      return Read(payload, length, reply, reply_length);
    case PROTOCOL_MSG_ENABLE_OUTPUTS:
      return NoPayload(length, SafeState_Leave);
    default:
      return PROTOCOL_ERR_UNKNOWN_CMD;
  }
}
