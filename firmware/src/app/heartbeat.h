/* Host heartbeat watchdog (PROTOCOL.md section 9). Off at start-up; armed and
 * fed only by HEARTBEAT. On expiry it enters the safe state and switches off. */
#ifndef HEARTBEAT_H
#define HEARTBEAT_H

#include <stdbool.h>
#include <stdint.h>

void Heartbeat_Init(void);

/* A HEARTBEAT arrived: timeout_ms 0 switches the watchdog off, any other
 * (already validated) value restarts it with that timeout. */
void Heartbeat_Feed(uint16_t timeout_ms);

void Heartbeat_Disarm(void);
bool Heartbeat_IsArmed(void);

/* Main-loop step: enters the safe state when the timeout has run out. */
void Heartbeat_Process(void);

#endif /* HEARTBEAT_H */
