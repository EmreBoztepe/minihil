/* Consistent Overhead Byte Stuffing (COBS).
 *
 * Encoding removes every 0x00 byte from a buffer so that 0x00 can be used as
 * an unambiguous frame delimiter on a byte stream. The delimiter itself is not
 * part of the encoded output; the frame layer appends it. */
#ifndef COBS_H
#define COBS_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Upper bound of the encoded size for n input bytes (delimiter excluded). */
#define COBS_MAX_ENCODED_SIZE(n) ((n) + ((n) / 254U) + 1U)

/* Encodes len bytes of src into dst. Returns false if dst_capacity is too
 * small. src and dst must not overlap. */
bool Cobs_Encode(const uint8_t *src, size_t len, uint8_t *dst, size_t dst_capacity,
                 size_t *encoded_len);

/* Decodes len bytes of src (delimiter excluded) into dst. Returns false on a
 * malformed input (embedded 0x00, truncated block) or if dst_capacity is too
 * small. src and dst must not overlap. */
bool Cobs_Decode(const uint8_t *src, size_t len, uint8_t *dst, size_t dst_capacity,
                 size_t *decoded_len);

#endif /* COBS_H */
