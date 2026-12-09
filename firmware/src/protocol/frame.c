#include "frame.h"

#include "cobs.h"

void FrameRx_Init(FrameRx *rx)
{
  rx->length = 0U;
  rx->overflow = false;
}

FrameRx_Status FrameRx_PushByte(FrameRx *rx, uint8_t byte, uint8_t *out, size_t out_capacity,
                                size_t *out_len)
{
  if (byte != FRAME_DELIMITER)
  {
    if (rx->length < sizeof(rx->buffer))
    {
      rx->buffer[rx->length++] = byte;
    }
    else
    {
      rx->overflow = true;
    }
    return FRAME_RX_PENDING;
  }

  const bool overflow = rx->overflow;
  const size_t length = rx->length;
  FrameRx_Init(rx);

  if (overflow)
  {
    return FRAME_RX_OVERFLOW;
  }
  if (length == 0U)
  {
    return FRAME_RX_PENDING;
  }
  if (!Cobs_Decode(rx->buffer, length, out, out_capacity, out_len))
  {
    return FRAME_RX_DECODE_ERROR;
  }
  return FRAME_RX_COMPLETE;
}

bool Frame_Encode(const uint8_t *data, size_t len, uint8_t *out, size_t out_capacity,
                  size_t *out_len)
{
  size_t encoded = 0U;
  if ((out_capacity == 0U) || !Cobs_Encode(data, len, out, out_capacity - 1U, &encoded))
  {
    return false;
  }
  out[encoded] = FRAME_DELIMITER;
  *out_len = encoded + 1U;
  return true;
}
