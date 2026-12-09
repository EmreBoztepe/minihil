#ifndef USB_PROTOCOL_H
#define USB_PROTOCOL_H

#include "hil_usb_cdc.h"

/* Main-loop step for protocol RX and TX. Call alongside HilUsbCdc_Process. */
HilUsbCdc_Status UsbProtocol_Process(void);

#endif /* USB_PROTOCOL_H */
