#ifndef HIL_PROTOCOL_H
#define HIL_PROTOCOL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define HIL_PROTOCOL_VERSION 1U
#define HIL_PROTOCOL_MAX_PAYLOAD 256U
#define HIL_PROTOCOL_HEADER_SIZE 6U
#define HIL_PROTOCOL_CRC_SIZE 2U
#define HIL_PROTOCOL_MAX_RAW (HIL_PROTOCOL_HEADER_SIZE + HIL_PROTOCOL_MAX_PAYLOAD + HIL_PROTOCOL_CRC_SIZE)
#define HIL_PROTOCOL_MAX_ENCODED (HIL_PROTOCOL_MAX_RAW + HIL_PROTOCOL_MAX_RAW / 254U + 1U)
#define HIL_PROTOCOL_MAX_FRAME (HIL_PROTOCOL_MAX_ENCODED + 1U)

typedef enum
{
  HIL_PROTOCOL_PING = 1,
  HIL_PROTOCOL_PONG = 2
} HilProtocolType;

typedef struct
{
  uint8_t type;
  uint16_t sequence;
  uint16_t payload_length;
  uint8_t payload[HIL_PROTOCOL_MAX_PAYLOAD];
} HilProtocolMessage;

typedef struct
{
  size_t length;
  uint8_t bytes[HIL_PROTOCOL_MAX_FRAME];
} HilProtocolFrame;

/* Zero-initialize before use and when starting a new transport session. */
typedef struct
{
  size_t length;
  bool discard_until_delimiter;
  uint8_t encoded[HIL_PROTOCOL_MAX_ENCODED];
} HilProtocolReceiver;

typedef enum
{
  HIL_PROTOCOL_RX_PENDING,
  HIL_PROTOCOL_RX_MESSAGE,
  HIL_PROTOCOL_RX_REJECTED
} HilProtocolReceiveResult;

/* Encodes a complete COBS frame including its trailing zero. */
bool HilProtocol_Encode(const HilProtocolMessage *message, HilProtocolFrame *frame);

/* Updates message only when a complete, valid v1 message is received. */
HilProtocolReceiveResult HilProtocol_ReceiveByte(HilProtocolReceiver *receiver,
                                                 uint8_t byte,
                                                 HilProtocolMessage *message);

/* Returns a same-sequence PONG for an empty PING request. */
bool HilProtocol_ReplyToPing(const HilProtocolMessage *request, HilProtocolMessage *response);

#endif
