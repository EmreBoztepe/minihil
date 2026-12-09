#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "crc16.h"
#include "frame.h"
#include "packet.h"

/* Example frames from docs/PROTOCOL.md, computed independently in Python. */
static const uint8_t k_ping_request_frame[] = {0x05, 0x01, 0x01, 0x01, 0x01, 0x06,
                                               0x02, 0x68, 0x69, 0x11, 0x30, 0x00};
static const uint8_t k_ping_response_frame[] = {0x05, 0x01, 0x02, 0x01, 0x01, 0x06,
                                                0x02, 0x68, 0x69, 0x93, 0xE8, 0x00};
static const uint8_t k_error_frame[] = {0x05, 0x01, 0x03, 0x7F, 0x02, 0x05,
                                        0x01, 0x03, 0x0A, 0x11, 0x00};
static const uint8_t k_heartbeat_frame[] = {0x0B, 0x01, 0x01, 0x04, 0x02, 0x01,
                                            0x02, 0xE8, 0x03, 0x02, 0x3D, 0x00};

typedef struct
{
  FrameRx rx;
  uint8_t packet[PACKET_MAX_SIZE];
  size_t packet_len;
  uint32_t complete;
  uint32_t overflow;
  uint32_t decode_error;
} Receiver;

static void Receiver_Init(Receiver *r)
{
  memset(r, 0, sizeof(*r));
  FrameRx_Init(&r->rx);
}

/* Feeds bytes; returns the status of the last non-pending event. */
static FrameRx_Status Receiver_Feed(Receiver *r, const uint8_t *data, size_t len)
{
  FrameRx_Status last = FRAME_RX_PENDING;
  for (size_t i = 0U; i < len; ++i)
  {
    const FrameRx_Status status =
        FrameRx_PushByte(&r->rx, data[i], r->packet, sizeof(r->packet), &r->packet_len);
    switch (status)
    {
      case FRAME_RX_COMPLETE: ++r->complete; break;
      case FRAME_RX_OVERFLOW: ++r->overflow; break;
      case FRAME_RX_DECODE_ERROR: ++r->decode_error; break;
      case FRAME_RX_PENDING: break;
    }
    if (status != FRAME_RX_PENDING)
    {
      last = status;
    }
  }
  return last;
}

static void AssertPing(const Receiver *r, uint8_t kind)
{
  PacketHeader header;
  const uint8_t *payload = NULL;
  assert(Packet_Parse(r->packet, r->packet_len, &header, &payload) == PACKET_OK);
  assert(header.version == PROTOCOL_VERSION);
  assert(header.kind == kind);
  assert(header.msg_type == PROTOCOL_MSG_PING);
  assert(header.seq == 1U);
  assert(header.length == 2U);
  assert((payload[0] == 'h') && (payload[1] == 'i'));
}

static void TestEncodeMatchesDocumentedFrames(void)
{
  uint8_t frame[FRAME_MAX_WIRE_SIZE];
  size_t len = 0U;
  static const uint8_t hi[] = {'h', 'i'};
  static const uint8_t err_payload[] = {PROTOCOL_ERR_UNKNOWN_CMD};
  static const uint8_t hb_payload[] = {0xE8, 0x03}; /* 1000 ms */

  PacketHeader header = {PROTOCOL_VERSION, PROTOCOL_KIND_REQUEST, PROTOCOL_MSG_PING, 1U, 2U};
  assert(Packet_EncodeFrame(&header, hi, frame, sizeof(frame), &len));
  assert((len == sizeof(k_ping_request_frame)) && (memcmp(frame, k_ping_request_frame, len) == 0));

  header.kind = PROTOCOL_KIND_RESPONSE;
  assert(Packet_EncodeFrame(&header, hi, frame, sizeof(frame), &len));
  assert((len == sizeof(k_ping_response_frame)) &&
         (memcmp(frame, k_ping_response_frame, len) == 0));

  header = (PacketHeader){PROTOCOL_VERSION, PROTOCOL_KIND_ERROR, 0x7F, 2U, 1U};
  assert(Packet_EncodeFrame(&header, err_payload, frame, sizeof(frame), &len));
  assert((len == sizeof(k_error_frame)) && (memcmp(frame, k_error_frame, len) == 0));

  header = (PacketHeader){PROTOCOL_VERSION, PROTOCOL_KIND_REQUEST, PROTOCOL_MSG_HEARTBEAT,
                          0x0102U, 2U};
  assert(Packet_EncodeFrame(&header, hb_payload, frame, sizeof(frame), &len));
  assert((len == sizeof(k_heartbeat_frame)) && (memcmp(frame, k_heartbeat_frame, len) == 0));
}

static void TestDecodeDocumentedFrames(void)
{
  Receiver r;
  Receiver_Init(&r);
  assert(Receiver_Feed(&r, k_ping_request_frame, sizeof(k_ping_request_frame)) ==
         FRAME_RX_COMPLETE);
  AssertPing(&r, PROTOCOL_KIND_REQUEST);
  assert(Receiver_Feed(&r, k_ping_response_frame, sizeof(k_ping_response_frame)) ==
         FRAME_RX_COMPLETE);
  AssertPing(&r, PROTOCOL_KIND_RESPONSE);
  assert(r.complete == 2U);
}

static void TestEmptyFramesAreIgnored(void)
{
  static const uint8_t zeros[] = {0x00, 0x00, 0x00};
  Receiver r;
  Receiver_Init(&r);
  assert(Receiver_Feed(&r, zeros, sizeof(zeros)) == FRAME_RX_PENDING);
  assert(Receiver_Feed(&r, k_ping_request_frame, sizeof(k_ping_request_frame)) ==
         FRAME_RX_COMPLETE);
  assert((r.complete == 1U) && (r.overflow == 0U) && (r.decode_error == 0U));
}

static void TestMaxPayloadRoundTrip(void)
{
  uint8_t payload[PACKET_MAX_PAYLOAD];
  uint8_t frame[FRAME_MAX_WIRE_SIZE];
  size_t len = 0U;
  for (size_t i = 0U; i < sizeof(payload); ++i)
  {
    payload[i] = (uint8_t)i; /* includes zeros and a 254-byte non-zero run */
  }

  const PacketHeader header = {PROTOCOL_VERSION, PROTOCOL_KIND_REQUEST, PROTOCOL_MSG_PING,
                               0xFFFFU, PACKET_MAX_PAYLOAD};
  assert(Packet_EncodeFrame(&header, payload, frame, sizeof(frame), &len));
  assert(len <= FRAME_MAX_WIRE_SIZE);
  assert(!Packet_EncodeFrame(&header, payload, frame, len - 1U, &len));
  assert(Packet_EncodeFrame(&header, payload, frame, sizeof(frame), &len));

  Receiver r;
  Receiver_Init(&r);
  assert(Receiver_Feed(&r, frame, len) == FRAME_RX_COMPLETE);
  PacketHeader parsed;
  const uint8_t *parsed_payload = NULL;
  assert(Packet_Parse(r.packet, r.packet_len, &parsed, &parsed_payload) == PACKET_OK);
  assert((parsed.seq == 0xFFFFU) && (parsed.length == PACKET_MAX_PAYLOAD));
  assert(memcmp(parsed_payload, payload, sizeof(payload)) == 0);
}

static void TestCorruptedFrameThenResync(void)
{
  uint8_t frame[sizeof(k_ping_request_frame)];
  Receiver r;
  PacketHeader header;
  const uint8_t *payload = NULL;

  /* Flip each bit of every non-delimiter byte. A flip may also create a 0x00
   * and split the frame in two, so every event is checked: no fragment may be
   * accepted as a valid packet, and the next good frame is always accepted. */
  for (size_t i = 0U; i < sizeof(frame) - 1U; ++i)
  {
    for (uint8_t bit = 0U; bit < 8U; ++bit)
    {
      memcpy(frame, k_ping_request_frame, sizeof(frame));
      frame[i] ^= (uint8_t)(1U << bit);
      Receiver_Init(&r);
      for (size_t b = 0U; b < sizeof(frame); ++b)
      {
        if (Receiver_Feed(&r, &frame[b], 1U) == FRAME_RX_COMPLETE)
        {
          assert(Packet_Parse(r.packet, r.packet_len, &header, &payload) != PACKET_OK);
        }
      }
      assert(Receiver_Feed(&r, k_ping_request_frame, sizeof(k_ping_request_frame)) ==
             FRAME_RX_COMPLETE);
      AssertPing(&r, PROTOCOL_KIND_REQUEST);
    }
  }
}

static void TestTruncatedFrameThenResync(void)
{
  static const uint8_t delimiter[] = {0x00};
  Receiver r;
  PacketHeader header;
  const uint8_t *payload = NULL;

  /* Truncated frame terminated by the delimiter the host sends before each
   * retry: rejected, then the retry is accepted. */
  for (size_t cut = 1U; cut < sizeof(k_ping_request_frame) - 1U; ++cut)
  {
    Receiver_Init(&r);
    const FrameRx_Status status = Receiver_Feed(&r, k_ping_request_frame, cut);
    assert(status == FRAME_RX_PENDING);
    const FrameRx_Status flushed = Receiver_Feed(&r, delimiter, sizeof(delimiter));
    if (flushed == FRAME_RX_COMPLETE)
    {
      assert(Packet_Parse(r.packet, r.packet_len, &header, &payload) != PACKET_OK);
    }
    else
    {
      assert(flushed == FRAME_RX_DECODE_ERROR);
    }
    assert(Receiver_Feed(&r, k_ping_request_frame, sizeof(k_ping_request_frame)) ==
           FRAME_RX_COMPLETE);
    AssertPing(&r, PROTOCOL_KIND_REQUEST);
  }

  /* Without a delimiter the truncated bytes merge into the next frame, which is
   * rejected; the frame after that is accepted. */
  Receiver_Init(&r);
  Receiver_Feed(&r, k_ping_request_frame, 5U);
  const FrameRx_Status merged =
      Receiver_Feed(&r, k_ping_request_frame, sizeof(k_ping_request_frame));
  assert((merged == FRAME_RX_DECODE_ERROR) ||
         (Packet_Parse(r.packet, r.packet_len, &header, &payload) != PACKET_OK));
  assert(Receiver_Feed(&r, k_ping_request_frame, sizeof(k_ping_request_frame)) ==
         FRAME_RX_COMPLETE);
  AssertPing(&r, PROTOCOL_KIND_REQUEST);
}

static void TestOversizedFrameThenResync(void)
{
  uint8_t junk[FRAME_MAX_ENCODED_SIZE + 100U];
  memset(junk, 0x55, sizeof(junk));

  Receiver r;
  Receiver_Init(&r);
  assert(Receiver_Feed(&r, junk, sizeof(junk)) == FRAME_RX_PENDING);
  assert(Receiver_Feed(&r, k_ping_request_frame, sizeof(k_ping_request_frame)) ==
         FRAME_RX_OVERFLOW);
  assert(Receiver_Feed(&r, k_ping_request_frame, sizeof(k_ping_request_frame)) ==
         FRAME_RX_COMPLETE);
  AssertPing(&r, PROTOCOL_KIND_REQUEST);
  assert((r.overflow == 1U) && (r.complete == 1U));

  /* Exactly FRAME_MAX_ENCODED_SIZE bytes is not an overflow (decode decides). */
  Receiver_Init(&r);
  assert(Receiver_Feed(&r, junk, FRAME_MAX_ENCODED_SIZE) == FRAME_RX_PENDING);
  static const uint8_t delimiter[] = {0x00};
  assert(Receiver_Feed(&r, delimiter, 1U) == FRAME_RX_DECODE_ERROR);
}

static void TestDecodedFrameLargerThanPacket(void)
{
  /* PACKET_MAX_SIZE + 1 bytes with one zero encode to exactly
   * FRAME_MAX_ENCODED_SIZE bytes: the frame fits the receive buffer but would
   * decode to more than a packet. It must be rejected, not truncated. */
  uint8_t data[PACKET_MAX_SIZE + 1U];
  uint8_t frame[FRAME_MAX_WIRE_SIZE + 10U];
  size_t len = 0U;
  memset(data, 0x55, sizeof(data));
  data[100] = 0x00;
  assert(Frame_Encode(data, sizeof(data), frame, sizeof(frame), &len));
  assert(len == FRAME_MAX_WIRE_SIZE);

  Receiver r;
  Receiver_Init(&r);
  assert(Receiver_Feed(&r, frame, len) == FRAME_RX_DECODE_ERROR);
  assert(Receiver_Feed(&r, k_ping_request_frame, sizeof(k_ping_request_frame)) ==
         FRAME_RX_COMPLETE);
  AssertPing(&r, PROTOCOL_KIND_REQUEST);
}

static void TestPacketParseErrors(void)
{
  uint8_t packet[PACKET_MAX_SIZE];
  PacketHeader header;
  const uint8_t *payload = NULL;
  /* PING request packet from the documented example (decoded). */
  static const uint8_t ping[] = {0x01, 0x01, 0x01, 0x01, 0x00, 0x02, 0x68, 0x69, 0x11, 0x30};

  assert(Packet_Parse(ping, sizeof(ping), &header, &payload) == PACKET_OK);
  for (size_t len = 0U; len < PACKET_MIN_SIZE; ++len)
  {
    assert(Packet_Parse(ping, len, &header, &payload) == PACKET_TOO_SHORT);
  }

  memcpy(packet, ping, sizeof(ping));
  packet[sizeof(ping) - 1U] ^= 0x01U;
  assert(Packet_Parse(packet, sizeof(ping), &header, &payload) == PACKET_BAD_CRC);

  /* Valid CRC but length field says 3 while 2 payload bytes are present. */
  static const uint8_t bad_len_body[] = {0x01, 0x01, 0x01, 0x05, 0x00, 0x03, 0x68, 0x69};
  memcpy(packet, bad_len_body, sizeof(bad_len_body));
  const uint16_t crc = Crc16_Ccitt(bad_len_body, sizeof(bad_len_body));
  packet[sizeof(bad_len_body)] = (uint8_t)(crc & 0xFFU);
  packet[sizeof(bad_len_body) + 1U] = (uint8_t)(crc >> 8);
  assert(Packet_Parse(packet, sizeof(bad_len_body) + 2U, &header, &payload) == PACKET_BAD_LENGTH);
  assert((header.seq == 5U) && (header.msg_type == PROTOCOL_MSG_PING));

  /* NULL payload with non-zero length is refused by the encoder. */
  uint8_t frame[FRAME_MAX_WIRE_SIZE];
  size_t frame_len = 0U;
  const PacketHeader bad = {PROTOCOL_VERSION, PROTOCOL_KIND_REQUEST, PROTOCOL_MSG_PING, 0U, 1U};
  assert(!Packet_EncodeFrame(&bad, NULL, frame, sizeof(frame), &frame_len));
}

int main(void)
{
  TestEncodeMatchesDocumentedFrames();
  TestDecodeDocumentedFrames();
  TestEmptyFramesAreIgnored();
  TestMaxPayloadRoundTrip();
  TestCorruptedFrameThenResync();
  TestTruncatedFrameThenResync();
  TestOversizedFrameThenResync();
  TestDecodedFrameLargerThanPacket();
  TestPacketParseErrors();
  puts("test_frame_packet: PASS");
  return 0;
}
