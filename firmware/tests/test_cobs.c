#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "cobs.h"

typedef struct
{
  const uint8_t *decoded;
  size_t decoded_len;
  const uint8_t *encoded;
  size_t encoded_len;
} Vector;

static uint8_t s_seq_01_fe[254];       /* 01..FE */
static uint8_t s_seq_00_fe[255];       /* 00 01..FE */
static uint8_t s_seq_01_ff[255];       /* 01..FF */
static uint8_t s_seq_02_ff_00[255];    /* 02..FF 00 */
static uint8_t s_seq_03_ff_00_01[255]; /* 03..FF 00 01 */
static uint8_t s_enc_01_fe[255];
static uint8_t s_enc_00_fe[256];
static uint8_t s_enc_01_ff[257];
static uint8_t s_enc_02_ff_00[257];
static uint8_t s_enc_03_ff_00_01[256];

static void BuildLongVectors(void)
{
  for (size_t i = 0U; i < 254U; ++i)
  {
    s_seq_01_fe[i] = (uint8_t)(i + 1U);
  }
  s_enc_01_fe[0] = 0xFF;
  memcpy(&s_enc_01_fe[1], s_seq_01_fe, 254U);

  s_seq_00_fe[0] = 0x00;
  memcpy(&s_seq_00_fe[1], s_seq_01_fe, 254U);
  s_enc_00_fe[0] = 0x01;
  s_enc_00_fe[1] = 0xFF;
  memcpy(&s_enc_00_fe[2], s_seq_01_fe, 254U);

  for (size_t i = 0U; i < 255U; ++i)
  {
    s_seq_01_ff[i] = (uint8_t)(i + 1U);
  }
  s_enc_01_ff[0] = 0xFF;
  memcpy(&s_enc_01_ff[1], s_seq_01_ff, 254U);
  s_enc_01_ff[255] = 0x02;
  s_enc_01_ff[256] = 0xFF;

  for (size_t i = 0U; i < 254U; ++i)
  {
    s_seq_02_ff_00[i] = (uint8_t)(i + 2U);
  }
  s_seq_02_ff_00[254] = 0x00;
  s_enc_02_ff_00[0] = 0xFF;
  memcpy(&s_enc_02_ff_00[1], s_seq_02_ff_00, 254U);
  s_enc_02_ff_00[255] = 0x01;
  s_enc_02_ff_00[256] = 0x01;

  for (size_t i = 0U; i < 253U; ++i)
  {
    s_seq_03_ff_00_01[i] = (uint8_t)(i + 3U);
  }
  s_seq_03_ff_00_01[253] = 0x00;
  s_seq_03_ff_00_01[254] = 0x01;
  s_enc_03_ff_00_01[0] = 0xFE;
  memcpy(&s_enc_03_ff_00_01[1], s_seq_03_ff_00_01, 253U);
  s_enc_03_ff_00_01[254] = 0x02;
  s_enc_03_ff_00_01[255] = 0x01;
}

/* Known vectors (Wikipedia "Consistent Overhead Byte Stuffing" examples). */
static void TestKnownVectors(void)
{
  static const uint8_t d1[] = {0x00};
  static const uint8_t e1[] = {0x01, 0x01};
  static const uint8_t d2[] = {0x00, 0x00};
  static const uint8_t e2[] = {0x01, 0x01, 0x01};
  static const uint8_t d3[] = {0x00, 0x11, 0x00};
  static const uint8_t e3[] = {0x01, 0x02, 0x11, 0x01};
  static const uint8_t d4[] = {0x11, 0x22, 0x00, 0x33};
  static const uint8_t e4[] = {0x03, 0x11, 0x22, 0x02, 0x33};
  static const uint8_t d5[] = {0x11, 0x22, 0x33, 0x44};
  static const uint8_t e5[] = {0x05, 0x11, 0x22, 0x33, 0x44};
  static const uint8_t d6[] = {0x11, 0x00, 0x00, 0x00};
  static const uint8_t e6[] = {0x02, 0x11, 0x01, 0x01, 0x01};
  static const uint8_t e_empty[] = {0x01};

  BuildLongVectors();
  const Vector vectors[] = {
      {NULL, 0U, e_empty, sizeof(e_empty)},
      {d1, sizeof(d1), e1, sizeof(e1)},
      {d2, sizeof(d2), e2, sizeof(e2)},
      {d3, sizeof(d3), e3, sizeof(e3)},
      {d4, sizeof(d4), e4, sizeof(e4)},
      {d5, sizeof(d5), e5, sizeof(e5)},
      {d6, sizeof(d6), e6, sizeof(e6)},
      {s_seq_01_fe, sizeof(s_seq_01_fe), s_enc_01_fe, sizeof(s_enc_01_fe)},
      {s_seq_00_fe, sizeof(s_seq_00_fe), s_enc_00_fe, sizeof(s_enc_00_fe)},
      {s_seq_01_ff, sizeof(s_seq_01_ff), s_enc_01_ff, sizeof(s_enc_01_ff)},
      {s_seq_02_ff_00, sizeof(s_seq_02_ff_00), s_enc_02_ff_00, sizeof(s_enc_02_ff_00)},
      {s_seq_03_ff_00_01, sizeof(s_seq_03_ff_00_01), s_enc_03_ff_00_01,
       sizeof(s_enc_03_ff_00_01)},
  };

  for (size_t v = 0U; v < sizeof(vectors) / sizeof(vectors[0]); ++v)
  {
    uint8_t encoded[300];
    uint8_t decoded[300];
    size_t len = 0U;

    assert(Cobs_Encode(vectors[v].decoded, vectors[v].decoded_len, encoded, sizeof(encoded), &len));
    assert(len == vectors[v].encoded_len);
    assert(memcmp(encoded, vectors[v].encoded, len) == 0);
    assert(len <= COBS_MAX_ENCODED_SIZE(vectors[v].decoded_len));

    assert(Cobs_Decode(vectors[v].encoded, vectors[v].encoded_len, decoded, sizeof(decoded), &len));
    assert(len == vectors[v].decoded_len);
    assert((len == 0U) || (memcmp(decoded, vectors[v].decoded, len) == 0));

    /* Exact capacity succeeds, one byte less fails. */
    assert(Cobs_Encode(vectors[v].decoded, vectors[v].decoded_len, encoded,
                       vectors[v].encoded_len, &len));
    assert(!Cobs_Encode(vectors[v].decoded, vectors[v].decoded_len, encoded,
                        vectors[v].encoded_len - 1U, &len));
    if (vectors[v].decoded_len > 0U)
    {
      assert(!Cobs_Decode(vectors[v].encoded, vectors[v].encoded_len, decoded,
                          vectors[v].decoded_len - 1U, &len));
    }
  }
}

/* A trailing 0x01 after a full block is a non-canonical but valid encoding. */
static void TestNonCanonicalTrailingBlock(void)
{
  uint8_t encoded[256];
  uint8_t decoded[300];
  size_t len = 0U;

  BuildLongVectors();
  memcpy(encoded, s_enc_01_fe, sizeof(s_enc_01_fe));
  encoded[255] = 0x01;
  assert(Cobs_Decode(encoded, sizeof(encoded), decoded, sizeof(decoded), &len));
  assert(len == sizeof(s_seq_01_fe));
  assert(memcmp(decoded, s_seq_01_fe, len) == 0);
}

static void TestMalformedInput(void)
{
  static const uint8_t embedded_zero[] = {0x03, 0x11, 0x00};
  static const uint8_t zero_code[] = {0x00};
  static const uint8_t truncated[] = {0x05, 0x11, 0x22};
  static const uint8_t truncated_after_block[] = {0x02, 0x11, 0x04, 0x22};
  uint8_t decoded[16];
  size_t len = 0U;

  assert(!Cobs_Decode(embedded_zero, sizeof(embedded_zero), decoded, sizeof(decoded), &len));
  assert(!Cobs_Decode(zero_code, sizeof(zero_code), decoded, sizeof(decoded), &len));
  assert(!Cobs_Decode(truncated, sizeof(truncated), decoded, sizeof(decoded), &len));
  assert(!Cobs_Decode(truncated_after_block, sizeof(truncated_after_block), decoded,
                      sizeof(decoded), &len));
  assert(!Cobs_Decode(truncated, 0U, decoded, sizeof(decoded), &len));
}

static uint32_t s_rng = 0x12345678U;

static uint32_t NextRandom(void)
{
  s_rng ^= s_rng << 13;
  s_rng ^= s_rng >> 17;
  s_rng ^= s_rng << 5;
  return s_rng;
}

static void TestRandomRoundTrip(void)
{
  static uint8_t data[1024];
  static uint8_t encoded[COBS_MAX_ENCODED_SIZE(1024U)];
  static uint8_t decoded[1024];

  for (uint32_t iteration = 0U; iteration < 5000U; ++iteration)
  {
    const size_t len = NextRandom() % (sizeof(data) + 1U);
    const uint32_t zero_ratio = NextRandom() % 4U; /* 0: no zeros ... 3: many zeros */
    for (size_t i = 0U; i < len; ++i)
    {
      const uint32_t r = NextRandom();
      data[i] = ((r % 4U) < zero_ratio) ? 0U : (uint8_t)((r >> 8) | 1U);
    }

    size_t encoded_len = 0U;
    size_t decoded_len = 0U;
    assert(Cobs_Encode(data, len, encoded, sizeof(encoded), &encoded_len));
    assert(encoded_len <= COBS_MAX_ENCODED_SIZE(len));
    assert(memchr(encoded, 0, encoded_len) == NULL);
    assert(Cobs_Decode(encoded, encoded_len, decoded, sizeof(decoded), &decoded_len));
    assert(decoded_len == len);
    assert((len == 0U) || (memcmp(decoded, data, len) == 0));
  }
}

int main(void)
{
  TestKnownVectors();
  TestNonCanonicalTrailingBlock();
  TestMalformedInput();
  TestRandomRoundTrip();
  puts("test_cobs: PASS");
  return 0;
}
