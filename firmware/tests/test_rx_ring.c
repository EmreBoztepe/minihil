#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "rx_ring.h"

#define RING_SIZE 8U

static volatile uint8_t s_buffer[RING_SIZE];
static size_t s_head; /* Producer's next write index, as a circular DMA reports it. */

static void Produce(const uint8_t *data, size_t length)
{
  for (size_t i = 0U; i < length; ++i)
  {
    s_buffer[s_head] = data[i];
    s_head = (s_head + 1U) % RING_SIZE;
  }
}

int main(void)
{
  static const uint8_t input[] = {1U, 2U, 3U, 4U, 5U, 6U, 7U, 8U, 9U, 10U, 11U, 12U};
  uint8_t out[16];
  RxRing ring;
  RxRing_Init(&ring, s_buffer, RING_SIZE);

  /* Empty ring and invalid arguments. */
  assert(RxRing_Read(&ring, s_head, out, sizeof(out)) == 0U);
  assert(RxRing_Read(&ring, 3U, NULL, sizeof(out)) == 0U);
  assert(RxRing_Read(&ring, 3U, out, 0U) == 0U);
  assert(ring.tail == 0U);

  /* Partial reads honour capacity. */
  Produce(input, 5U);
  assert(RxRing_Read(&ring, s_head, out, 2U) == 2U);
  assert(memcmp(out, input, 2U) == 0);
  assert(RxRing_Read(&ring, s_head, out, sizeof(out)) == 3U);
  assert(memcmp(out, &input[2], 3U) == 0);

  /* Data that wraps past the end of the buffer comes out in order. */
  Produce(&input[5], 6U);
  assert(s_head == 3U);
  assert(RxRing_Read(&ring, s_head, out, sizeof(out)) == 6U);
  assert(memcmp(out, &input[5], 6U) == 0);
  assert(ring.tail == 3U);

  /* A head equal to the size (DMA counter read as 0 before reload) means index 0. */
  Produce(input, 5U);
  assert(s_head == 0U);
  assert(RxRing_Read(&ring, RING_SIZE, out, sizeof(out)) == 5U);
  assert(memcmp(out, input, 5U) == 0);
  assert(ring.tail == 0U);

  /* Re-init drops whatever was pending. */
  Produce(input, 3U);
  RxRing_Init(&ring, s_buffer, RING_SIZE);
  assert(RxRing_Read(&ring, 0U, out, sizeof(out)) == 0U);
  RxRing ring_without_buffer;
  RxRing_Init(&ring_without_buffer, s_buffer, 0U);
  assert(RxRing_Read(&ring_without_buffer, 1U, out, sizeof(out)) == 0U);

  puts("PASS: rx_ring partial reads, wrap-around, head == size, re-init");
  return 0;
}
