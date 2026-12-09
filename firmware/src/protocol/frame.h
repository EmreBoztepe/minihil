/* Frame layer: splits a byte stream into COBS frames delimited by 0x00.
 *
 * The receiver resynchronises on the next delimiter after any error, so a
 * corrupted, truncated or oversized frame costs at most that frame. */
#ifndef FRAME_H
#define FRAME_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "protocol.h"

typedef enum
{
  FRAME_RX_PENDING,      /* no complete frame yet (empty frames are ignored) */
  FRAME_RX_COMPLETE,     /* a frame was decoded into the caller's buffer */
  FRAME_RX_OVERFLOW,     /* frame longer than FRAME_MAX_ENCODED_SIZE, dropped */
  FRAME_RX_DECODE_ERROR  /* malformed COBS or decoded data too large, dropped */
} FrameRx_Status;

typedef struct
{
  uint8_t buffer[FRAME_MAX_ENCODED_SIZE];
  size_t length;
  bool overflow;
} FrameRx;

void FrameRx_Init(FrameRx *rx);

/* Feeds one received byte. On FRAME_RX_COMPLETE the decoded frame is in out
 * and its length in *out_len; out must not be rx->buffer. */
FrameRx_Status FrameRx_PushByte(FrameRx *rx, uint8_t byte, uint8_t *out, size_t out_capacity,
                                size_t *out_len);

/* COBS-encodes data and appends the delimiter. */
bool Frame_Encode(const uint8_t *data, size_t len, uint8_t *out, size_t out_capacity,
                  size_t *out_len);

#endif /* FRAME_H */
