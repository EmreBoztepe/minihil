/* Consumer side of a single-producer receive ring, such as a circular DMA buffer.
 * The producer only reports its write position; it never sees the read position,
 * so data older than one full buffer is overwritten without notice. */
#ifndef RX_RING_H
#define RX_RING_H

#include <stddef.h>
#include <stdint.h>

typedef struct
{
  const volatile uint8_t *buffer;
  size_t size;
  size_t tail; /* Next index to read. */
} RxRing;

void RxRing_Init(RxRing *ring, const volatile uint8_t *buffer, size_t size);

/* Copies up to capacity bytes written before head (the producer's next write
 * index, taken modulo size) and returns the count. */
size_t RxRing_Read(RxRing *ring, size_t head, uint8_t *data, size_t capacity);

#endif /* RX_RING_H */
