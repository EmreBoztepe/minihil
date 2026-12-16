/* Safe state (K9): every HIL output passive. Entered at start-up, on heartbeat
 * timeout, on RESET_TO_SAFE and when the host link drops. Left only by an
 * explicit channel command (M2). */
#ifndef SAFE_STATE_H
#define SAFE_STATE_H

#include <stdint.h>

/* Starts in the safe state with reason PROTOCOL_SAFE_POWER_ON. */
void SafeState_Init(void);

/* Makes all outputs passive and records why (a Protocol_SafeState value other
 * than NONE). Entering again while already safe records the newer reason. */
void SafeState_Enter(uint8_t reason);

/* PROTOCOL_SAFE_NONE when outputs are live, otherwise the latest reason. */
uint8_t SafeState_Get(void);

#endif /* SAFE_STATE_H */
