/* Wire constants of the minihil host <-> firmware protocol.
 * docs/PROTOCOL.md is the specification; keep both in sync. */
#ifndef PROTOCOL_H
#define PROTOCOL_H

#include <stdint.h>

#include "cobs.h"

#define PROTOCOL_VERSION 1U

/* Packet = header | payload | CRC-16 (little-endian). */
#define PACKET_HEADER_SIZE 6U
#define PACKET_CRC_SIZE 2U
#define PACKET_MAX_PAYLOAD 255U
#define PACKET_MIN_SIZE (PACKET_HEADER_SIZE + PACKET_CRC_SIZE)
#define PACKET_MAX_SIZE (PACKET_MIN_SIZE + PACKET_MAX_PAYLOAD)

/* GET_INFO (PROTOCOL.md 8.2): fixed part before the channel type list. The
 * list (channel_type_count bytes) and max_channels (u8) follow it. */
#define PROTOCOL_GET_INFO_SIZE 20U

/* HEARTBEAT (PROTOCOL.md 8.4). timeout_ms 0 disarms the watchdog. */
#define PROTOCOL_HEARTBEAT_REQUEST_SIZE 2U
#define PROTOCOL_HEARTBEAT_RESPONSE_SIZE 9U
#define PROTOCOL_HEARTBEAT_MIN_TIMEOUT_MS 100U
#define PROTOCOL_HEARTBEAT_MAX_TIMEOUT_MS 10000U

/* Frame = COBS(packet) | 0x00. */
#define FRAME_DELIMITER 0x00U
#define FRAME_MAX_ENCODED_SIZE COBS_MAX_ENCODED_SIZE(PACKET_MAX_SIZE)
#define FRAME_MAX_WIRE_SIZE (FRAME_MAX_ENCODED_SIZE + 1U)

typedef enum
{
  PROTOCOL_KIND_REQUEST = 0x01,
  PROTOCOL_KIND_RESPONSE = 0x02,
  PROTOCOL_KIND_ERROR = 0x03,
  PROTOCOL_KIND_EVENT = 0x04 /* reserved, not used in v1 */
} Protocol_Kind;

typedef enum
{
  PROTOCOL_MSG_PING = 0x01,
  PROTOCOL_MSG_GET_INFO = 0x02,
  PROTOCOL_MSG_RESET_TO_SAFE = 0x03,
  PROTOCOL_MSG_HEARTBEAT = 0x04,
  PROTOCOL_MSG_CONFIG_BEGIN = 0x10,
  PROTOCOL_MSG_CONFIG_CHANNEL = 0x11,
  PROTOCOL_MSG_CONFIG_COMMIT = 0x12,
  PROTOCOL_MSG_GET_CONFIG = 0x13,
  PROTOCOL_MSG_SET = 0x14,
  PROTOCOL_MSG_READ = 0x15,
  PROTOCOL_MSG_ENABLE_OUTPUTS = 0x16,
  PROTOCOL_MSG_SET_PWM = 0x17
} Protocol_MsgType;

typedef enum
{
  PROTOCOL_ERR_BAD_VERSION = 0x01,
  PROTOCOL_ERR_BAD_KIND = 0x02,
  PROTOCOL_ERR_UNKNOWN_CMD = 0x03,
  PROTOCOL_ERR_BAD_LEN = 0x04,
  PROTOCOL_ERR_INVALID_ARG = 0x05,
  PROTOCOL_ERR_BUSY = 0x06,
  PROTOCOL_ERR_INTERNAL = 0x07,
  PROTOCOL_ERR_SAFE_STATE = 0x08
} Protocol_ErrorCode;

/* safe_state values: why the outputs are passive (PROTOCOL.md section 9). */
typedef enum
{
  PROTOCOL_SAFE_NONE = 0x00,
  PROTOCOL_SAFE_POWER_ON = 0x01,
  PROTOCOL_SAFE_HEARTBEAT_TIMEOUT = 0x02,
  PROTOCOL_SAFE_HOST_REQUEST = 0x03,
  PROTOCOL_SAFE_LINK_DISCONNECT = 0x04,
  PROTOCOL_SAFE_CONFIGURED = 0x05
} Protocol_SafeState;

/* ---- Channel model (PROTOCOL.md 8.5) ----------------------------------- */

/* Pin code: port * 16 + pin number, port A = 0 ... H = 7. */
#define PROTOCOL_PIN(port, number) ((uint8_t)(((port) << 4) | (number)))
#define PROTOCOL_PIN_PORT(pin) ((uint8_t)((pin) >> 4))
#define PROTOCOL_PIN_NUMBER(pin) ((uint8_t)((pin) & 0x0FU))

/* Channel entry: index, type, pin, reserved (0), params[8]. */
#define PROTOCOL_CHANNEL_ENTRY_SIZE 12U
#define PROTOCOL_CHANNEL_PARAMS_SIZE 8U
/* Most entries in one CONFIG_CHANNEL request or GET_CONFIG response. */
#define PROTOCOL_CHANNEL_ENTRIES_MAX 20U
/* DAC and ADC values are raw 12-bit counts. */
#define PROTOCOL_ANALOG_MAX 4095U
/* pwm_out: frequency in mHz (1 Hz - 100 kHz), duty in 0.01 % steps. */
#define PROTOCOL_PWM_MIN_MHZ 1000UL
#define PROTOCOL_PWM_MAX_MHZ 100000000UL
#define PROTOCOL_DUTY_MAX 10000U
#define PROTOCOL_SET_PWM_SIZE 7U
/* freq_in: periods averaged at most, and how long without a rising edge means no signal. */
#define PROTOCOL_FREQ_MAX_PERIODS 64U
#define PROTOCOL_FREQ_MIN_TIMEOUT_MS 10U
#define PROTOCOL_FREQ_MAX_TIMEOUT_MS 10000U

typedef enum
{
  PROTOCOL_CHANNEL_GPIO_OUT = 0x01,
  PROTOCOL_CHANNEL_GPIO_IN = 0x02,
  PROTOCOL_CHANNEL_DAC_OUT = 0x03,
  PROTOCOL_CHANNEL_ADC_IN = 0x04,
  PROTOCOL_CHANNEL_PWM_OUT = 0x05,
  PROTOCOL_CHANNEL_FREQ_IN = 0x06
} Protocol_ChannelType;

/* INVALID_ARG detail from channel commands: [0x05, index, reason]. */
typedef enum
{
  PROTOCOL_CH_BAD_INDEX = 0x01,
  PROTOCOL_CH_BAD_TYPE = 0x02,
  PROTOCOL_CH_BAD_PIN = 0x03,
  PROTOCOL_CH_PIN_RESERVED = 0x04,
  PROTOCOL_CH_PIN_NOT_CAPABLE = 0x05,
  PROTOCOL_CH_PIN_IN_USE = 0x06,
  PROTOCOL_CH_BAD_PARAM = 0x07,
  PROTOCOL_CH_MISSING_CHANNEL = 0x08,
  PROTOCOL_CH_WRONG_TYPE = 0x09,
  PROTOCOL_CH_BAD_VALUE = 0x0A,
  PROTOCOL_CH_TIMER_CONFLICT = 0x0B
} Protocol_ChannelReason;

#endif /* PROTOCOL_H */
