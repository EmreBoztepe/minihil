#include "link_stats.h"

static uint16_t s_crc_errors;
static uint16_t s_frame_errors;

static void Increment(uint16_t *counter)
{
  if (*counter != UINT16_MAX)
  {
    ++*counter;
  }
}

void LinkStats_Init(void)
{
  s_crc_errors = 0U;
  s_frame_errors = 0U;
}

void LinkStats_CountCrcError(void)
{
  Increment(&s_crc_errors);
}

void LinkStats_CountFrameError(void)
{
  Increment(&s_frame_errors);
}

uint16_t LinkStats_CrcErrors(void)
{
  return s_crc_errors;
}

uint16_t LinkStats_FrameErrors(void)
{
  return s_frame_errors;
}
