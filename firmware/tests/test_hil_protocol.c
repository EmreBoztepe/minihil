#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "hil_protocol.h"

/* Reference frames calculated independently with Python struct and binascii. */
static const uint8_t s_ping[] = {5, 1, 1, 0x34, 0x12, 1, 3, 0xFA, 0x2A, 0};
static const uint8_t s_pong[] = {5, 1, 2, 0x34, 0x12, 1, 3, 0x28, 0xC4, 0};
static const uint8_t s_payload[] = {3, 1, 0x70, 3, 1, 4, 1, 2, 0x11, 4, 0xFF, 0xC4, 0xF1, 0};
static const uint8_t s_bad_version[] = {5, 2, 1, 0x34, 0x12, 1, 3, 0x1A, 0xE4, 0};
static const uint8_t s_bad_length[] = {6, 1, 1, 0x34, 0x12, 1, 3, 0xCB, 0x19, 0};

static HilProtocolReceiveResult Receive(HilProtocolReceiver *receiver,
                                        const uint8_t *bytes, size_t length,
                                        HilProtocolMessage *message)
{
  assert(length > 0U);
  for (size_t i = 0U; i + 1U < length; ++i)
  {
    assert(HilProtocol_ReceiveByte(receiver, bytes[i], message) == HIL_PROTOCOL_RX_PENDING);
  }
  return HilProtocol_ReceiveByte(receiver, bytes[length - 1U], message);
}

static void TestPing(void)
{
  HilProtocolReceiver receiver = {0};
  HilProtocolMessage request = {0};
  HilProtocolMessage response = {0};
  HilProtocolFrame encoded;

  /* The transport may split the same frame at any byte. */
  assert(Receive(&receiver, s_ping, 4U, &request) == HIL_PROTOCOL_RX_PENDING);
  assert(Receive(&receiver, &s_ping[4], sizeof(s_ping) - 4U, &request) == HIL_PROTOCOL_RX_MESSAGE);
  assert(request.type == HIL_PROTOCOL_PING);
  assert(request.sequence == 0x1234U);
  assert(request.payload_length == 0U);

  assert(HilProtocol_ReplyToPing(&request, &response));
  assert(HilProtocol_Encode(&response, &encoded));
  assert(encoded.length == sizeof(s_pong));
  assert(memcmp(encoded.bytes, s_pong, sizeof(s_pong)) == 0);
  assert(!HilProtocol_ReplyToPing(&response, &request));
  request.payload_length = 1U;
  assert(!HilProtocol_ReplyToPing(&request, &response));
}

static void TestPayloads(void)
{
  HilProtocolReceiver receiver = {0};
  HilProtocolMessage message = {0};
  HilProtocolFrame encoded;
  const uint8_t payload[] = {0, 0x11, 0, 0xFF};

  assert(Receive(&receiver, s_payload, sizeof(s_payload), &message) == HIL_PROTOCOL_RX_MESSAGE);
  assert(message.sequence == 0x0100U);
  assert(message.type == 0x70U);
  assert(message.payload_length == sizeof(payload));
  assert(memcmp(message.payload, payload, sizeof(payload)) == 0);
  assert(HilProtocol_Encode(&message, &encoded));
  assert(encoded.length == sizeof(s_payload));
  assert(memcmp(encoded.bytes, s_payload, sizeof(s_payload)) == 0);

  message.payload_length = HIL_PROTOCOL_MAX_PAYLOAD;
  memset(message.payload, 0xA5, sizeof(message.payload));
  assert(HilProtocol_Encode(&message, &encoded));
  assert(encoded.length == HIL_PROTOCOL_MAX_FRAME);
  assert(memchr(encoded.bytes, 0xFF, encoded.length) != NULL);
  assert(Receive(&receiver, encoded.bytes, encoded.length, &message) == HIL_PROTOCOL_RX_MESSAGE);
  assert(message.payload_length == HIL_PROTOCOL_MAX_PAYLOAD);
  for (size_t i = 0U; i < sizeof(message.payload); ++i)
  {
    assert(message.payload[i] == 0xA5U);
  }

  message.payload_length = HIL_PROTOCOL_MAX_PAYLOAD + 1U;
  assert(!HilProtocol_Encode(&message, &encoded));
  assert(encoded.length == 0U);
}

static void TestResynchronization(void)
{
  HilProtocolReceiver receiver = {0};
  HilProtocolMessage message = {.sequence = 7U};
  const uint8_t truncated[] = {5, 1, 1, 0};
  uint8_t bad_crc[sizeof(s_ping)];
  uint8_t overlong[HIL_PROTOCOL_MAX_FRAME + 1U];
  uint8_t oversized_raw[HIL_PROTOCOL_MAX_FRAME];

  memcpy(bad_crc, s_ping, sizeof(bad_crc));
  bad_crc[7] ^= 1U;
  memset(overlong, 1, sizeof(overlong));
  overlong[sizeof(overlong) - 1U] = 0U;
  memset(oversized_raw, 1, sizeof(oversized_raw));
  oversized_raw[sizeof(oversized_raw) - 1U] = 0U;

  assert(Receive(&receiver, truncated, sizeof(truncated), &message) == HIL_PROTOCOL_RX_REJECTED);
  assert(Receive(&receiver, bad_crc, sizeof(bad_crc), &message) == HIL_PROTOCOL_RX_REJECTED);
  assert(Receive(&receiver, s_bad_version, sizeof(s_bad_version), &message) == HIL_PROTOCOL_RX_REJECTED);
  assert(Receive(&receiver, s_bad_length, sizeof(s_bad_length), &message) == HIL_PROTOCOL_RX_REJECTED);
  assert(Receive(&receiver, oversized_raw, sizeof(oversized_raw), &message) == HIL_PROTOCOL_RX_REJECTED);
  assert(Receive(&receiver, overlong, sizeof(overlong), &message) == HIL_PROTOCOL_RX_REJECTED);
  assert(message.sequence == 7U);
  assert(HilProtocol_ReceiveByte(&receiver, 0U, &message) == HIL_PROTOCOL_RX_PENDING);
  assert(Receive(&receiver, s_ping, sizeof(s_ping), &message) == HIL_PROTOCOL_RX_MESSAGE);
  assert(message.sequence == 0x1234U);
  assert(Receive(&receiver, s_pong, sizeof(s_pong), &message) == HIL_PROTOCOL_RX_MESSAGE);
  assert(message.type == HIL_PROTOCOL_PONG);
}

int main(void)
{
  TestPing();
  TestPayloads();
  TestResynchronization();
  puts("PASS: reference frames, PING/PONG, payload limits and receive resynchronization");
  return 0;
}
