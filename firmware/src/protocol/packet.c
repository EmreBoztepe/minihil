#include "packet.h"

#include <string.h>

#include "crc16.h"
#include "frame.h"

Packet_Status Packet_Parse(const uint8_t *data, size_t len, PacketHeader *header,
                           const uint8_t **payload)
{
  if (len < PACKET_MIN_SIZE)
  {
    return PACKET_TOO_SHORT;
  }

  const size_t body_len = len - PACKET_CRC_SIZE;
  const uint16_t received_crc = (uint16_t)(data[body_len] | ((uint16_t)data[body_len + 1U] << 8));
  if (Crc16_Ccitt(data, body_len) != received_crc)
  {
    return PACKET_BAD_CRC;
  }

  header->version = data[0];
  header->kind = data[1];
  header->msg_type = data[2];
  header->seq = (uint16_t)(data[3] | ((uint16_t)data[4] << 8));
  header->length = data[5];

  if ((size_t)header->length != (body_len - PACKET_HEADER_SIZE))
  {
    return PACKET_BAD_LENGTH;
  }

  *payload = &data[PACKET_HEADER_SIZE];
  return PACKET_OK;
}

bool Packet_EncodeFrame(const PacketHeader *header, const uint8_t *payload, uint8_t *frame,
                        size_t capacity, size_t *frame_len)
{
  uint8_t packet[PACKET_MAX_SIZE];

  if ((payload == NULL) && (header->length > 0U))
  {
    return false;
  }

  packet[0] = header->version;
  packet[1] = header->kind;
  packet[2] = header->msg_type;
  packet[3] = (uint8_t)(header->seq & 0xFFU);
  packet[4] = (uint8_t)(header->seq >> 8);
  packet[5] = header->length;
  if (header->length > 0U)
  {
    memcpy(&packet[PACKET_HEADER_SIZE], payload, header->length);
  }

  const size_t body_len = PACKET_HEADER_SIZE + header->length;
  const uint16_t crc = Crc16_Ccitt(packet, body_len);
  packet[body_len] = (uint8_t)(crc & 0xFFU);
  packet[body_len + 1U] = (uint8_t)(crc >> 8);

  return Frame_Encode(packet, body_len + PACKET_CRC_SIZE, frame, capacity, frame_len);
}
