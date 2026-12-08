# MiniHIL Protocol v1

This document defines the frame format and the first request and response.
Additional M1 commands and their errors will be specified as they are implemented.

## Byte stream

The protocol runs over the target's USB CDC byte stream. A sender applies
COBS to the entire raw frame, then appends a single `0x00` byte. A frame can
span several USB transfers. A single transfer can also carry several frames.

| Raw offset | Size | Field |
|---|---:|---|
| 0 | 1 byte | Protocol version, currently `0x01` |
| 1 | 1 byte | Message type |
| 2 | 2 bytes | Sequence number |
| 4 | 2 bytes | Payload length in bytes |
| 6 | 0–256 bytes | Payload |
| 6 + payload length | 2 bytes | CRC of the header and payload |

All multibyte fields use little-endian byte order. The maximum raw length is
264 bytes. A complete frame on the wire is at most 267 bytes, including the
delimiter. CRC-16/CCITT-FALSE uses polynomial `0x1021`, initial value `0xFFFF`,
no reflection and final XOR `0x0000`. The check value for ASCII `123456789`
is `0x29B1`.

Receivers ignore empty delimiter runs and discard frames with malformed COBS,
an unsupported version, an invalid length or an incorrect CRC. When a frame
exceeds the size limit, the receiver discards bytes through the next delimiter
and resumes with the following byte. A new transport session starts with an
empty receive buffer.

## PING and PONG

| Type | Message | Direction | Payload |
|---|---|---|---|
| `0x01` | `PING` | PC to device | Empty |
| `0x02` | `PONG` | Device to PC | Empty |

The PC assigns the request sequence number. The device sends a `PONG` with
the same number for a valid empty `PING`. An unsupported message or a `PING`
with a payload does not produce a `PONG`.

Example bytes on the wire for sequence `0x1234`:

```text
PING  05 01 01 34 12 01 03 FA 2A 00
PONG  05 01 02 34 12 01 03 28 C4 00
```
