/* Millisecond time base for portable code. Implemented per board in
 * boards/<board>/board.c. */
#ifndef CLOCK_H
#define CLOCK_H

#include <stdint.h>

/* Milliseconds since start-up; wraps after about 49 days. Compare times by
 * subtraction ((now - then) >= period) so the wrap is harmless. */
uint32_t Clock_Millis(void);

#endif /* CLOCK_H */
