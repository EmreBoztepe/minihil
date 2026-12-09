/* CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no final XOR.
 * Check value: Crc16_Ccitt("123456789", 9) == 0x29B1. */
#ifndef CRC16_H
#define CRC16_H

#include <stddef.h>
#include <stdint.h>

#define CRC16_CCITT_INIT 0xFFFFU

/* Continues a CRC over len bytes; start with CRC16_CCITT_INIT. */
uint16_t Crc16_CcittUpdate(uint16_t crc, const uint8_t *data, size_t len);

static inline uint16_t Crc16_Ccitt(const uint8_t *data, size_t len)
{
  return Crc16_CcittUpdate(CRC16_CCITT_INIT, data, len);
}

#endif /* CRC16_H */
