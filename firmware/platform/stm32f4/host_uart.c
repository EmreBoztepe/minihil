/* Host link over UART: the board's BOARD_HOST_UART_* settings, 8N1, no flow control.
 * RX runs on a circular DMA stream and TX on a one-shot DMA stream; both are
 * polled from the main loop, so no interrupts are involved. */
#include "host_transport.h"

#include <string.h>

#include "board.h"
#include "rx_ring.h"
#include "stm32f4xx_ll_bus.h"
#include "stm32f4xx_ll_dma.h"
#include "stm32f4xx_ll_gpio.h"
#include "stm32f4xx_ll_usart.h"

/* At 921600 baud 1 KiB holds about 11 ms of continuous input, so the main loop
 * must poll more often than that. The host waits for each reply and a request
 * is at most 266 bytes, so only a misbehaving host can overrun it. */
#define RX_BUFFER_SIZE 1024U
/* Holds a whole maximum-size reply frame (266 bytes) in one transfer. */
#define TX_BUFFER_SIZE 512U

/* UART has no connection state: one session for the life of the firmware. */
#define UART_SESSION 1U

/* Per-stream flags in DMA_LISR/HISR, cleared through DMA_LIFCR/HIFCR. */
#define DMA_FLAG_TE 0x08U
#define DMA_FLAGS_ALL 0x3DU /* FEIF, DMEIF, TEIF, HTIF, TCIF */

static volatile uint8_t s_rx_buffer[RX_BUFFER_SIZE];
static uint8_t s_tx_buffer[TX_BUFFER_SIZE];
static RxRing s_rx_ring;

static uint32_t DmaFlagShift(uint32_t stream)
{
  static const uint8_t shifts[4] = {0U, 6U, 16U, 22U};
  return shifts[stream & 3U];
}

static uint32_t DmaFlags(uint32_t stream)
{
  const uint32_t isr = (stream < 4U) ? BOARD_HOST_UART_DMA->LISR : BOARD_HOST_UART_DMA->HISR;
  return (isr >> DmaFlagShift(stream)) & DMA_FLAGS_ALL;
}

static void DmaClearFlags(uint32_t stream)
{
  const uint32_t mask = (uint32_t)DMA_FLAGS_ALL << DmaFlagShift(stream);
  if (stream < 4U)
  {
    BOARD_HOST_UART_DMA->LIFCR = mask;
  }
  else
  {
    BOARD_HOST_UART_DMA->HIFCR = mask;
  }
}

static void DmaInitStream(uint32_t stream, uint32_t direction, uint32_t mode, uint32_t priority,
                          uint32_t memory, uint32_t length)
{
  LL_DMA_InitTypeDef dma;
  LL_DMA_StructInit(&dma);
  dma.PeriphOrM2MSrcAddress = LL_USART_DMA_GetRegAddr(BOARD_HOST_UART);
  dma.MemoryOrM2MDstAddress = memory;
  dma.Direction = direction;
  dma.Mode = mode;
  dma.PeriphOrM2MSrcIncMode = LL_DMA_PERIPH_NOINCREMENT;
  dma.MemoryOrM2MDstIncMode = LL_DMA_MEMORY_INCREMENT;
  dma.PeriphOrM2MSrcDataSize = LL_DMA_PDATAALIGN_BYTE;
  dma.MemoryOrM2MDstDataSize = LL_DMA_MDATAALIGN_BYTE;
  dma.NbData = length;
  dma.Channel = BOARD_HOST_UART_DMA_CHANNEL;
  dma.Priority = priority;
  dma.FIFOMode = LL_DMA_FIFOMODE_DISABLE;

  LL_DMA_DisableStream(BOARD_HOST_UART_DMA, stream);
  while (LL_DMA_IsEnabledStream(BOARD_HOST_UART_DMA, stream) != 0U)
  {
  }
  DmaClearFlags(stream);
  if (LL_DMA_Init(BOARD_HOST_UART_DMA, stream, &dma) != SUCCESS)
  {
    Error_Handler();
  }
}

static void StartRx(void)
{
  DmaInitStream(BOARD_HOST_UART_RX_STREAM, LL_DMA_DIRECTION_PERIPH_TO_MEMORY, LL_DMA_MODE_CIRCULAR,
                LL_DMA_PRIORITY_HIGH, (uint32_t)(uintptr_t)s_rx_buffer, RX_BUFFER_SIZE);
  RxRing_Init(&s_rx_ring, s_rx_buffer, RX_BUFFER_SIZE);
  LL_DMA_EnableStream(BOARD_HOST_UART_DMA, BOARD_HOST_UART_RX_STREAM);
}

void HostTransport_Init(void)
{
  /* GPIO port clocks are already enabled by Board_Init. */
  BOARD_HOST_UART_CLK_ENABLE();
  BOARD_HOST_UART_DMA_CLK_ENABLE();

  LL_GPIO_InitTypeDef pins;
  LL_GPIO_StructInit(&pins);
  pins.Pin = BOARD_HOST_UART_PINS;
  pins.Mode = LL_GPIO_MODE_ALTERNATE;
  pins.Speed = LL_GPIO_SPEED_FREQ_HIGH;
  pins.OutputType = LL_GPIO_OUTPUT_PUSHPULL;
  pins.Pull = LL_GPIO_PULL_UP; /* RX idles high while no adapter is connected. */
  pins.Alternate = BOARD_HOST_UART_AF;
  if (LL_GPIO_Init(BOARD_HOST_UART_GPIO, &pins) != SUCCESS)
  {
    Error_Handler();
  }

  LL_USART_Disable(BOARD_HOST_UART);
  LL_USART_InitTypeDef uart;
  LL_USART_StructInit(&uart); /* 8N1, TX and RX, no flow control, 16x oversampling. */
  uart.BaudRate = BOARD_HOST_UART_BAUD;
  if (LL_USART_Init(BOARD_HOST_UART, &uart) != SUCCESS)
  {
    Error_Handler();
  }
  LL_USART_ConfigAsyncMode(BOARD_HOST_UART);
  LL_USART_EnableDMAReq_RX(BOARD_HOST_UART);
  LL_USART_EnableDMAReq_TX(BOARD_HOST_UART);

  DmaInitStream(BOARD_HOST_UART_TX_STREAM, LL_DMA_DIRECTION_MEMORY_TO_PERIPH, LL_DMA_MODE_NORMAL,
                LL_DMA_PRIORITY_MEDIUM, (uint32_t)(uintptr_t)s_tx_buffer, 0U);
  StartRx();
  LL_USART_Enable(BOARD_HOST_UART);
}

bool HostTransport_Process(void)
{
  bool ok = true;

  /* A transfer error disables the stream. Restart reception; the host's retry
   * (preceded by a frame delimiter) resynchronizes the protocol. */
  if (((DmaFlags(BOARD_HOST_UART_RX_STREAM) & DMA_FLAG_TE) != 0U) ||
      (LL_DMA_IsEnabledStream(BOARD_HOST_UART_DMA, BOARD_HOST_UART_RX_STREAM) == 0U))
  {
    StartRx();
    ok = false;
  }
  if ((DmaFlags(BOARD_HOST_UART_TX_STREAM) & DMA_FLAG_TE) != 0U)
  {
    DmaClearFlags(BOARD_HOST_UART_TX_STREAM);
    ok = false;
  }
  return ok;
}

uint32_t HostTransport_Session(void)
{
  return UART_SESSION;
}

size_t HostTransport_Read(uint32_t session, uint8_t *data, size_t capacity)
{
  if (session != UART_SESSION)
  {
    return 0U;
  }
  /* NDTR counts down from the buffer size and reloads in circular mode. */
  const size_t head = RX_BUFFER_SIZE - LL_DMA_GetDataLength(BOARD_HOST_UART_DMA, BOARD_HOST_UART_RX_STREAM);
  return RxRing_Read(&s_rx_ring, head, data, capacity);
}

size_t HostTransport_Write(uint32_t session, const uint8_t *data, size_t length)
{
  if ((session != UART_SESSION) || (data == NULL) || (length == 0U) ||
      (LL_DMA_IsEnabledStream(BOARD_HOST_UART_DMA, BOARD_HOST_UART_TX_STREAM) != 0U))
  {
    return 0U;
  }

  if (length > TX_BUFFER_SIZE)
  {
    length = TX_BUFFER_SIZE;
  }
  memcpy(s_tx_buffer, data, length);
  __DMB(); /* Buffer writes complete before the DMA reads them. */
  DmaClearFlags(BOARD_HOST_UART_TX_STREAM);
  LL_DMA_SetDataLength(BOARD_HOST_UART_DMA, BOARD_HOST_UART_TX_STREAM, (uint32_t)length);
  LL_DMA_EnableStream(BOARD_HOST_UART_DMA, BOARD_HOST_UART_TX_STREAM);
  return length;
}
