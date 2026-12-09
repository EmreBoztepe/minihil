#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "crc16.h"

int main(void)
{
  static const uint8_t check[] = "123456789";
  static const uint8_t zeros[4] = {0};

  /* Catalogued check value of CRC-16/CCITT-FALSE (a.k.a. CRC-16/IBM-3740). */
  assert(Crc16_Ccitt(check, 9U) == 0x29B1U);
  assert(Crc16_Ccitt(check, 0U) == CRC16_CCITT_INIT);
  assert(Crc16_Ccitt(zeros, sizeof(zeros)) == 0x84C0U);

  /* Incremental computation matches the one-shot result. */
  uint16_t crc = CRC16_CCITT_INIT;
  crc = Crc16_CcittUpdate(crc, check, 4U);
  crc = Crc16_CcittUpdate(crc, &check[4], 5U);
  assert(crc == 0x29B1U);

  /* Every single-bit error in the check string is detected. */
  uint8_t corrupted[9];
  for (size_t bit = 0U; bit < 9U * 8U; ++bit)
  {
    memcpy(corrupted, check, 9U);
    corrupted[bit / 8U] ^= (uint8_t)(1U << (bit % 8U));
    assert(Crc16_Ccitt(corrupted, 9U) != 0x29B1U);
  }

  puts("test_crc16: PASS");
  return 0;
}
