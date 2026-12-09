#include "cobs.h"

bool Cobs_Encode(const uint8_t *src, size_t len, uint8_t *dst, size_t dst_capacity,
                 size_t *encoded_len)
{
  if ((dst_capacity == 0U) || (encoded_len == NULL) || ((src == NULL) && (len > 0U)))
  {
    return false;
  }

  size_t code_index = 0U; /* position of the current block's code byte */
  size_t out = 1U;
  uint8_t code = 1U;

  for (size_t i = 0U; i < len; ++i)
  {
    const uint8_t byte = src[i];
    if (byte != 0U)
    {
      if (out >= dst_capacity)
      {
        return false;
      }
      dst[out++] = byte;
      ++code;
    }

    if ((byte == 0U) || (code == 0xFFU))
    {
      dst[code_index] = code;
      code = 1U;
      /* A full block (0xFF) at the very end of the input needs no new block. */
      if ((byte == 0U) || ((i + 1U) < len))
      {
        if (out >= dst_capacity)
        {
          return false;
        }
        code_index = out++;
      }
      else
      {
        *encoded_len = out;
        return true;
      }
    }
  }

  dst[code_index] = code;
  *encoded_len = out;
  return true;
}

bool Cobs_Decode(const uint8_t *src, size_t len, uint8_t *dst, size_t dst_capacity,
                 size_t *decoded_len)
{
  if ((decoded_len == NULL) || (src == NULL) || (len == 0U))
  {
    return false;
  }

  size_t in = 0U;
  size_t out = 0U;

  while (in < len)
  {
    const uint8_t code = src[in++];
    if (code == 0U)
    {
      return false;
    }

    for (uint8_t i = 1U; i < code; ++i)
    {
      if ((in >= len) || (src[in] == 0U) || (out >= dst_capacity))
      {
        return false;
      }
      dst[out++] = src[in++];
    }

    /* Every block except a full one (0xFF) and the last one ends in a zero. */
    if ((code != 0xFFU) && (in < len))
    {
      if (out >= dst_capacity)
      {
        return false;
      }
      dst[out++] = 0U;
    }
  }

  *decoded_len = out;
  return true;
}
