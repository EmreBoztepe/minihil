/* Protocol command handlers. host_link validates the packet header first;
 * this layer only checks each command's own payload. */
#ifndef COMMANDS_H
#define COMMANDS_H

#include <stddef.h>
#include <stdint.h>

/* Runs one request. Returns 0 and writes the response payload to reply
 * (capacity PACKET_MAX_PAYLOAD) and its size to *reply_length, or returns a
 * Protocol_ErrorCode. On error, reply holds the detail bytes that follow the
 * error code in the ERROR payload (usually none; channel commands: index and
 * reason, PROTOCOL.md 8.5). */
uint8_t Commands_Execute(uint8_t msg_type, const uint8_t *payload, size_t length, uint8_t *reply,
                         size_t *reply_length);

#endif /* COMMANDS_H */
