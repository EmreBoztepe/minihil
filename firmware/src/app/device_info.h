/* Identity of the running board, reported by GET_INFO.
 * Implemented per board in boards/<board>/board.c. */
#ifndef DEVICE_INFO_H
#define DEVICE_INFO_H

#include <stdint.h>

#define DEVICE_INFO_UID_SIZE 12U

/* Board code from docs/PROTOCOL.md section 10. */
uint16_t DeviceInfo_BoardId(void);

/* MCU unique ID, in the order the bytes are stored in the MCU. */
void DeviceInfo_ReadUid(uint8_t uid[DEVICE_INFO_UID_SIZE]);

#endif /* DEVICE_INFO_H */
