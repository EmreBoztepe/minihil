#include "capture.h"

_Static_assert((CAPTURE_RING_SIZE & (CAPTURE_RING_SIZE - 1U)) == 0U, "edge numbers wrap at 2^32");
_Static_assert(CAPTURE_MAX_PERIODS < CAPTURE_RING_SIZE / 2U, "leave room for edges arriving while measuring");

/* Age of edge n in ticks. Correct across counter wraps for edges younger than 2^32. */
static uint32_t Age(const CaptureView *view, const volatile uint32_t *ring, uint32_t n)
{
  return view->now - ring[n % CAPTURE_RING_SIZE];
}

void Capture_Init(CaptureState *state)
{
  state->base = 0U;
}

void Capture_Update(CaptureState *state, const CaptureView *view, uint32_t timeout_ticks)
{
  if ((view->rise_count != state->base) && (Age(view, view->rise, view->rise_count - 1U) >= timeout_ticks))
  {
    state->base = view->rise_count;
  }
}

CaptureResult Capture_Measure(const CaptureState *state, const CaptureView *view, uint8_t max_periods)
{
  CaptureResult result = {0U, 0U, 0U};
  const uint32_t rises = view->rise_count - state->base;
  if (rises < 2U)
  {
    return result;
  }
  const uint32_t available = rises - 1U;
  const uint32_t wanted = (available < max_periods) ? available : max_periods;

  /* Edges alternate, so every period between two counted rises has its falling
   * edge in the ring. The bound only ends the search if one is missing. */
  uint32_t falls_left = CAPTURE_RING_SIZE;
  uint32_t fall = view->fall_count - 1U;
  uint32_t end = Age(view, view->rise, view->rise_count - 1U);
  for (uint32_t i = 0U; i < wanted; ++i)
  {
    const uint32_t start = Age(view, view->rise, view->rise_count - 2U - i);
    /* The falling edge of this period: the newest one older than its end. */
    while ((falls_left > 0U) && (Age(view, view->fall, fall) <= end))
    {
      --fall;
      --falls_left;
    }
    if (falls_left == 0U)
    {
      break;
    }
    const uint32_t fall_age = Age(view, view->fall, fall);
    /* No falling edge inside the period, or the sum does not fit: stop here. */
    if ((start <= end) || (fall_age >= start) || (start - end > UINT32_MAX - result.ticks))
    {
      break;
    }
    result.ticks += start - end;
    result.high_ticks += start - fall_age;
    ++result.periods;
    end = start;
  }
  return result;
}
