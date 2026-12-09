/* Packet layer: header + payload + CRC-16, carried inside one frame.
 *
 * Header (6 bytes, little-endian):
 *   [0] version  [1] kind  [2] msg_type  [3..4] seq  [5] length (payload bytes)
 * The CRC covers header and payload and follows them, little-endian. */
#ifndef PACKET_H
#define PACKET_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "protocol.h"

typedef struct
{
  uint8_t version;
  uint8_t kind;
  uint8_t msg_type;
  uint16_t seq;
  uint8_t length;
} PacketHeader;

typedef enum
{
  PACKET_OK,
  PACKET_TOO_SHORT,  /* fewer than PACKET_MIN_SIZE bytes; header not trusted */
  PACKET_BAD_CRC,    /* header not trusted */
  PACKET_BAD_LENGTH  /* CRC valid, header filled, but length field mismatch */
} Packet_Status;

/* Validates a decoded frame. On PACKET_OK, *payload points into data. */
Packet_Status Packet_Parse(const uint8_t *data, size_t len, PacketHeader *header,
                           const uint8_t **payload);

/* Builds a packet from header (header->length payload bytes) and encodes it as
 * a complete wire frame, delimiter included. payload may be NULL if length is
 * zero. */
bool Packet_EncodeFrame(const PacketHeader *header, const uint8_t *payload, uint8_t *frame,
                        size_t capacity, size_t *frame_len);

#endif /* PACKET_H */
