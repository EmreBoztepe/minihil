#ifndef HOST_LINK_H
#define HOST_LINK_H

#include <stdint.h>

/* Protocol endpoint on top of host_transport.h: frames requests and sends replies. */
void HostLink_Init(void);

/* Main-loop step for protocol RX and TX. Call after HostTransport_Process. */
void HostLink_Process(void);

/* Number of well-formed requests answered so far (wraps). For status LEDs. */
uint32_t HostLink_RequestCount(void);

#endif /* HOST_LINK_H */
