/* Byte-stream link to the host PC. One implementation is linked per build
 * (UART by default, USB CDC where the board has it); see platform/<mcu>/host_*.c.
 * All calls are non-blocking and made from the main loop only. */
#ifndef HOST_TRANSPORT_H
#define HOST_TRANSPORT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

void HostTransport_Init(void);

/* Housekeeping for each main-loop pass. Returns false if a link fault occurred
 * since the previous call. */
bool HostTransport_Process(void);

/* Identifies the current link session. It changes when the link is re-established
 * (USB reconnect); bytes and replies of an older session must be dropped. */
uint32_t HostTransport_Session(void);

/* Copies up to capacity received bytes. Returns 0 when nothing is pending or
 * session is no longer current. */
size_t HostTransport_Read(uint32_t session, uint8_t *data, size_t capacity);

/* Queues up to length bytes for transmission and returns how many were accepted:
 * 0 while the transmitter is busy or session is no longer current. */
size_t HostTransport_Write(uint32_t session, const uint8_t *data, size_t length);

#endif /* HOST_TRANSPORT_H */
