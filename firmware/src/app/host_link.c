#include "host_link.h"

#include <string.h>

#include "commands.h"
#include "frame.h"
#include "heartbeat.h"
#include "host_transport.h"
#include "link_stats.h"
#include "packet.h"
#include "protocol.h"
#include "safe_state.h"

/* Received bytes are framed in chunks of this size per main-loop pass. */
#define HOST_LINK_RX_CHUNK 64U

static uint32_t s_session;
static uint32_t s_request_count;
static FrameRx s_frame_rx;
static uint8_t s_packet[PACKET_MAX_SIZE];
static uint8_t s_rx[HOST_LINK_RX_CHUNK];
static size_t s_rx_length;
static size_t s_rx_offset;
static uint8_t s_reply_payload[PACKET_MAX_PAYLOAD];
static uint8_t s_reply[FRAME_MAX_WIRE_SIZE];
static size_t s_reply_length;
static size_t s_reply_offset;

static size_t Dispatch(const uint8_t *packet, size_t length, uint8_t *reply)
{
  PacketHeader header;
  const uint8_t *payload = NULL;
  const Packet_Status status = Packet_Parse(packet, length, &header, &payload);
  if (status == PACKET_TOO_SHORT)
  {
    LinkStats_CountFrameError();
    return 0U;
  }
  if (status == PACKET_BAD_CRC)
  {
    LinkStats_CountCrcError();
    return 0U;
  }

  uint8_t error = 0U;
  size_t reply_payload_length = 0U;
  if (status == PACKET_BAD_LENGTH)
  {
    error = PROTOCOL_ERR_BAD_LEN;
  }
  else if (header.version != PROTOCOL_VERSION)
  {
    error = PROTOCOL_ERR_BAD_VERSION;
  }
  else if (header.kind != PROTOCOL_KIND_REQUEST)
  {
    error = PROTOCOL_ERR_BAD_KIND;
  }
  else
  {
    error = Commands_Execute(header.msg_type, payload, header.length, s_reply_payload, &reply_payload_length);
  }

  header.version = PROTOCOL_VERSION;
  header.kind = PROTOCOL_KIND_RESPONSE;
  if (error != 0U)
  {
    /* ERROR payload: the code, then the command's detail bytes if any. */
    header.kind = PROTOCOL_KIND_ERROR;
    if (reply_payload_length >= PACKET_MAX_PAYLOAD)
    {
      reply_payload_length = 0U;
    }
    memmove(&s_reply_payload[1], s_reply_payload, reply_payload_length);
    s_reply_payload[0] = error;
    ++reply_payload_length;
  }
  header.length = (uint8_t)reply_payload_length;
  payload = s_reply_payload;

  size_t reply_length = 0U;
  if (!Packet_EncodeFrame(&header, payload, reply, FRAME_MAX_WIRE_SIZE, &reply_length))
  {
    return 0U;
  }
  return reply_length;
}

static void ResetSession(uint32_t session)
{
  s_session = session;
  FrameRx_Init(&s_frame_rx);
  s_rx_length = 0U;
  s_rx_offset = 0U;
  s_reply_length = 0U;
  s_reply_offset = 0U;
}

void HostLink_Init(void)
{
  s_request_count = 0U;
  ResetSession(HostTransport_Session());
}

void HostLink_Process(void)
{
  /* A new session discards partial frames and replies meant for the old one.
   * Losing a live session (USB unplugged, host suspend) also makes the outputs
   * safe and switches the watchdog off; UART never changes session. */
  const uint32_t session = HostTransport_Session();
  if (session != s_session)
  {
    if (s_session != HOST_TRANSPORT_NO_SESSION)
    {
      Heartbeat_Disarm();
      SafeState_Enter(PROTOCOL_SAFE_LINK_DISCONNECT);
    }
    ResetSession(session);
  }

  /* Finish queuing the pending reply before taking more input (backpressure). */
  if (s_reply_offset < s_reply_length)
  {
    s_reply_offset += HostTransport_Write(session, &s_reply[s_reply_offset], s_reply_length - s_reply_offset);
    return;
  }

  if (s_rx_offset == s_rx_length)
  {
    s_rx_length = HostTransport_Read(session, s_rx, sizeof(s_rx));
    s_rx_offset = 0U;
  }

  while (s_rx_offset < s_rx_length)
  {
    size_t packet_length = 0U;
    const uint8_t byte = s_rx[s_rx_offset++];
    const FrameRx_Status frame = FrameRx_PushByte(&s_frame_rx, byte, s_packet, sizeof(s_packet), &packet_length);
    if ((frame == FRAME_RX_OVERFLOW) || (frame == FRAME_RX_DECODE_ERROR))
    {
      LinkStats_CountFrameError();
    }
    else if (frame == FRAME_RX_COMPLETE)
    {
      s_reply_length = Dispatch(s_packet, packet_length, s_reply);
      s_reply_offset = 0U;
      if (s_reply_length != 0U)
      {
        ++s_request_count;
        break;
      }
    }
  }
}

uint32_t HostLink_RequestCount(void)
{
  return s_request_count;
}
