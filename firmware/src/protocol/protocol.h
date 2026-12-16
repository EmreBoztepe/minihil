/* Wire constants of the minihil host <-> firmware protocol.
 * docs/PROTOCOL.md is the specification; keep both in sync. */
#ifndef PROTOCOL_H
#define PROTOCOL_H

#include "cobs.h"

#define PROTOCOL_VERSION 1U

/* Packet = header | payload | CRC-16 (little-endian). */
#define PACKET_HEADER_SIZE 6U
#define PACKET_CRC_SIZE 2U
#define PACKET_MAX_PAYLOAD 255U
#define PACKET_MIN_SIZE (PACKET_HEADER_SIZE + PACKET_CRC_SIZE)
#define PACKET_MAX_SIZE (PACKET_MIN_SIZE + PACKET_MAX_PAYLOAD)

/* GET_INFO response size with an empty channel type list (PROTOCOL.md 8.2). */
#define PROTOCOL_GET_INFO_SIZE 20U

/* Frame = COBS(packet) | 0x00. */
#define FRAME_DELIMITER 0x00U
#define FRAME_MAX_ENCODED_SIZE COBS_MAX_ENCODED_SIZE(PACKET_MAX_SIZE)
#define FRAME_MAX_WIRE_SIZE (FRAME_MAX_ENCODED_SIZE + 1U)

typedef enum
{
  PROTOCOL_KIND_REQUEST = 0x01,
  PROTOCOL_KIND_RESPONSE = 0x02,
  PROTOCOL_KIND_ERROR = 0x03,
  PROTOCOL_KIND_EVENT = 0x04 /* reserved, not used in v1 */
} Protocol_Kind;

typedef enum
{
  PROTOCOL_MSG_PING = 0x01,
  PROTOCOL_MSG_GET_INFO = 0x02,
  PROTOCOL_MSG_RESET_TO_SAFE = 0x03,
  PROTOCOL_MSG_HEARTBEAT = 0x04
} Protocol_MsgType;

typedef enum
{
  PROTOCOL_ERR_BAD_VERSION = 0x01,
  PROTOCOL_ERR_BAD_KIND = 0x02,
  PROTOCOL_ERR_UNKNOWN_CMD = 0x03,
  PROTOCOL_ERR_BAD_LEN = 0x04,
  PROTOCOL_ERR_INVALID_ARG = 0x05,
  PROTOCOL_ERR_BUSY = 0x06,
  PROTOCOL_ERR_INTERNAL = 0x07
} Protocol_ErrorCode;

#endif /* PROTOCOL_H */
