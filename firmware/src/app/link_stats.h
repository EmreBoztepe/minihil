/* Receive error counters of the host link, reported by HEARTBEAT. They count
 * since start-up and saturate at 0xFFFF (PROTOCOL.md section 6). */
#ifndef LINK_STATS_H
#define LINK_STATS_H

#include <stdint.h>

void LinkStats_Init(void);

/* A packet with a bad CRC. */
void LinkStats_CountCrcError(void);
/* A frame dropped for overflow, bad COBS or a packet shorter than a header. */
void LinkStats_CountFrameError(void);

uint16_t LinkStats_CrcErrors(void);
uint16_t LinkStats_FrameErrors(void);

#endif /* LINK_STATS_H */
