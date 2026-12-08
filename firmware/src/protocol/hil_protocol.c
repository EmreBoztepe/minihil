#include "hil_protocol.h"

#include <string.h>

static uint16_t ReadLe16(const uint8_t *bytes)
{
  return (uint16_t)(bytes[0] | ((uint16_t)bytes[1] << 8U));
}

static void WriteLe16(uint8_t *bytes, uint16_t value)
{
  bytes[0] = (uint8_t)value;
  bytes[1] = (uint8_t)(value >> 8U);
}

/* CRC-16/CCITT-FALSE (also named CRC-16/IBM-3740). */
static uint16_t Crc16(const uint8_t *bytes, size_t length)
{
  uint16_t crc = 0xFFFFU;
  for (size_t i = 0U; i < length; ++i)
  {
    crc ^= (uint16_t)bytes[i] << 8U;
    for (unsigned bit = 0U; bit < 8U; ++bit)
    {
      const bool high_bit = (crc & 0x8000U) != 0U;
      crc = (uint16_t)(crc << 1U);
      if (high_bit)
      {
        crc ^= 0x1021U;
      }
    }
  }
  return crc;
}

static size_t CobsEncode(const uint8_t *raw, size_t length, uint8_t *encoded)
{
  size_t code_index = 0U;
  size_t write_index = 1U;
  uint8_t code = 1U;

  for (size_t i = 0U; i < length; ++i)
  {
    if (raw[i] != 0U)
    {
      encoded[write_index++] = raw[i];
      ++code;
    }

    if ((raw[i] == 0U) || (code == 0xFFU))
    {
      encoded[code_index] = code;
      code_index = write_index++;
      code = 1U;
    }
  }

  encoded[code_index] = code;
  return write_index;
}

/* Returns zero for malformed data or output beyond the raw frame limit. */
static size_t CobsDecode(const uint8_t *encoded, size_t length, uint8_t *raw)
{
  size_t read_index = 0U;
  size_t write_index = 0U;

  while (read_index < length)
  {
    const uint8_t code = encoded[read_index++];
    const size_t run_length = (size_t)code - 1U;
    if ((code == 0U) || (run_length > length - read_index) ||
        (run_length > HIL_PROTOCOL_MAX_RAW - write_index))
    {
      return 0U;
    }

    memcpy(&raw[write_index], &encoded[read_index], run_length);
    read_index += run_length;
    write_index += run_length;

    if ((code != 0xFFU) && (read_index < length))
    {
      if (write_index == HIL_PROTOCOL_MAX_RAW)
      {
        return 0U;
      }
      raw[write_index++] = 0U;
    }
  }

  return write_index;
}

bool HilProtocol_Encode(const HilProtocolMessage *message, HilProtocolFrame *frame)
{
  frame->length = 0U;
  if (message->payload_length > HIL_PROTOCOL_MAX_PAYLOAD)
  {
    return false;
  }

  uint8_t raw[HIL_PROTOCOL_MAX_RAW];
  raw[0] = HIL_PROTOCOL_VERSION;
  raw[1] = message->type;
  WriteLe16(&raw[2], message->sequence);
  WriteLe16(&raw[4], message->payload_length);
  memcpy(&raw[HIL_PROTOCOL_HEADER_SIZE], message->payload, message->payload_length);

  const size_t body_length = HIL_PROTOCOL_HEADER_SIZE + message->payload_length;
  WriteLe16(&raw[body_length], Crc16(raw, body_length));

  const size_t encoded_length = CobsEncode(raw, body_length + HIL_PROTOCOL_CRC_SIZE, frame->bytes);
  frame->bytes[encoded_length] = 0U;
  frame->length = encoded_length + 1U;
  return true;
}

static bool DecodeMessage(const uint8_t *encoded, size_t length, HilProtocolMessage *message)
{
  uint8_t raw[HIL_PROTOCOL_MAX_RAW];
  const size_t raw_length = CobsDecode(encoded, length, raw);
  if ((raw_length < HIL_PROTOCOL_HEADER_SIZE + HIL_PROTOCOL_CRC_SIZE) ||
      (raw[0] != HIL_PROTOCOL_VERSION))
  {
    return false;
  }

  const uint16_t payload_length = ReadLe16(&raw[4]);
  const size_t body_length = raw_length - HIL_PROTOCOL_CRC_SIZE;
  if ((payload_length != body_length - HIL_PROTOCOL_HEADER_SIZE) ||
      (ReadLe16(&raw[body_length]) != Crc16(raw, body_length)))
  {
    return false;
  }

  message->type = raw[1];
  message->sequence = ReadLe16(&raw[2]);
  message->payload_length = payload_length;
  memcpy(message->payload, &raw[HIL_PROTOCOL_HEADER_SIZE], payload_length);
  return true;
}

HilProtocolReceiveResult HilProtocol_ReceiveByte(HilProtocolReceiver *receiver,
                                                 uint8_t byte,
                                                 HilProtocolMessage *message)
{
  if (byte == 0U)
  {
    const size_t length = receiver->length;
    receiver->length = 0U;

    if (receiver->discard_until_delimiter)
    {
      receiver->discard_until_delimiter = false;
      return HIL_PROTOCOL_RX_REJECTED;
    }
    if (length == 0U)
    {
      return HIL_PROTOCOL_RX_PENDING;
    }
    if (DecodeMessage(receiver->encoded, length, message))
    {
      return HIL_PROTOCOL_RX_MESSAGE;
    }
    return HIL_PROTOCOL_RX_REJECTED;
  }

  if (receiver->length == sizeof(receiver->encoded))
  {
    receiver->discard_until_delimiter = true;
  }
  if (!receiver->discard_until_delimiter)
  {
    receiver->encoded[receiver->length++] = byte;
  }
  return HIL_PROTOCOL_RX_PENDING;
}

bool HilProtocol_ReplyToPing(const HilProtocolMessage *request, HilProtocolMessage *response)
{
  if ((request->type != HIL_PROTOCOL_PING) || (request->payload_length != 0U))
  {
    return false;
  }

  response->type = HIL_PROTOCOL_PONG;
  response->sequence = request->sequence;
  response->payload_length = 0U;
  return true;
}
