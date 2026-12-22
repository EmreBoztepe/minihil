/* Channel manager (K13, K14, PROTOCOL.md 8.5-8.13): the channel list the host sends
 * at runtime, staged and committed atomically, and the channel I/O on top of
 * hil_backend.h. Portable: no HAL/LL calls.
 *
 * Output policy belongs to safe_state: it calls Channels_Passivate and
 * Channels_Activate. The manager only remembers which of the two it is in. */
#ifndef CHANNELS_H
#define CHANNELS_H

#include <stddef.h>
#include <stdint.h>

#define CHANNELS_MAX 32U

/* Where and why a channel command failed: the INVALID_ARG detail bytes. */
typedef struct
{
  uint8_t index;
  uint8_t reason; /* Protocol_ChannelReason */
} ChannelsFault;

/* No channels, nothing staged, outputs passive. Pins are not touched. */
void Channels_Init(void);

/* CONFIG_BEGIN: empties the staging area. */
void Channels_Begin(void);

/* CONFIG_CHANNEL: count entries of PROTOCOL_CHANNEL_ENTRY_SIZE bytes. Either
 * all are valid and staged, or none is and *fault names the first bad one.
 * Returns 0 or PROTOCOL_ERR_INVALID_ARG. */
uint8_t Channels_Stage(const uint8_t *entries, size_t count, ChannelsFault *fault);

/* CONFIG_COMMIT: replaces the applied channels with staged channels
 * 0..count-1, set up passive. Returns 0 or PROTOCOL_ERR_INVALID_ARG; on error
 * nothing changes. The caller then enters the safe state. */
uint8_t Channels_Commit(uint8_t count, ChannelsFault *fault);

uint8_t Channels_Count(void);

/* Writes applied channel index as a channel entry. index < Channels_Count(). */
void Channels_GetEntry(uint8_t index, uint8_t entry[]);

/* SET: drives an output channel. PROTOCOL_ERR_SAFE_STATE while passive. */
uint8_t Channels_Set(uint8_t index, uint16_t value, ChannelsFault *fault);

/* SET_PWM: new frequency and duty of a pwm_out channel, applied together. */
uint8_t Channels_SetPwm(uint8_t index, uint32_t frequency_mhz, uint16_t duty, ChannelsFault *fault);

/* READ: writes the type-specific response to reply (at most 18 bytes). */
uint8_t Channels_Read(uint8_t index, uint8_t *reply, size_t *reply_length, ChannelsFault *fault);

/* Watches the frequency inputs for a lost signal. Call from the main loop. */
void Channels_Process(void);

/* Safe state: GPIO and PWM outputs high-Z, DAC 0. Inputs are left as they are. */
void Channels_Passivate(void);

/* Leaves the safe state: outputs driven with their configured initial values. */
void Channels_Activate(void);

#endif /* CHANNELS_H */
