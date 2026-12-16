#include "rx_ring.h"

void RxRing_Init(RxRing *ring, const volatile uint8_t *buffer, size_t size)
{
  ring->buffer = buffer;
  ring->size = size;
  ring->tail = 0U;
}

size_t RxRing_Read(RxRing *ring, size_t head, uint8_t *data, size_t capacity)
{
  if ((ring->size == 0U) || (data == NULL))
  {
    return 0U;
  }

  head %= ring->size;
  size_t count = 0U;
  while ((ring->tail != head) && (count < capacity))
  {
    data[count++] = ring->buffer[ring->tail];
    ring->tail = (ring->tail + 1U == ring->size) ? 0U : ring->tail + 1U;
  }
  return count;
}
