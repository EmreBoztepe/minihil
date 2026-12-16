/* Safe state (K9): every HIL output passive. Entered at start-up, on heartbeat
 * timeout, on RESET_TO_SAFE, when the host link drops and after a new channel
 * configuration. Left only by ENABLE_OUTPUTS (PROTOCOL.md section 9). */
#ifndef SAFE_STATE_H
#define SAFE_STATE_H

#include <stdint.h>

/* Starts in the safe state with reason PROTOCOL_SAFE_POWER_ON. */
void SafeState_Init(void);

/* Makes all outputs passive and records why (a Protocol_SafeState value other
 * than NONE). Entering again while already safe records the newer reason. */
void SafeState_Enter(uint8_t reason);

/* Drives the outputs with their configured initial values. Does nothing when
 * not in the safe state. */
void SafeState_Leave(void);

/* PROTOCOL_SAFE_NONE when outputs are live, otherwise the latest reason. */
uint8_t SafeState_Get(void);

#endif /* SAFE_STATE_H */
