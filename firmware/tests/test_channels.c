/* Channel commands (PROTOCOL.md 8.5-8.13) through Commands_Execute: the channel
 * manager, the safe state hooks and the error detail, on the mock backend. */
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "channels.h"
#include "clock.h"
#include "commands.h"
#include "device_info.h"
#include "heartbeat.h"
#include "link_stats.h"
#include "mock_hil_backend.h"
#include "protocol.h"
#include "safe_state.h"

/* Pin codes used below. */
#define PA0 0x00U
#define PA1 0x01U
#define PA2 0x02U
#define PA4 0x04U
#define PA5 0x05U
#define PA13 0x0DU
#define PB0 0x10U
#define PB11 0x1BU
#define PC1 0x21U
#define PD0 0x30U
#define PD1 0x31U
#define PE7 0x47U
#define PE9 0x49U
#define PE11 0x4BU
#define PF0 0x50U

static uint32_t s_now_ms;
static uint8_t s_reply[PACKET_MAX_PAYLOAD];
static size_t s_reply_length;

uint32_t Clock_Millis(void)
{
  return s_now_ms;
}

uint16_t DeviceInfo_BoardId(void)
{
  return 0x0001U;
}

void DeviceInfo_ReadUid(uint8_t uid[DEVICE_INFO_UID_SIZE])
{
  memset(uid, 0, DEVICE_INFO_UID_SIZE);
}

static uint8_t Run(uint8_t msg_type, const uint8_t *payload, size_t length)
{
  memset(s_reply, 0xEE, sizeof(s_reply));
  s_reply_length = 99U;
  return Commands_Execute(msg_type, payload, length, s_reply, &s_reply_length);
}

/* Asserts an INVALID_ARG error with detail [index, reason]. */
static void ExpectFault(uint8_t error, uint8_t index, uint8_t reason)
{
  assert(error == PROTOCOL_ERR_INVALID_ARG);
  assert(s_reply_length == 2U);
  assert(s_reply[0] == index);
  assert(s_reply[1] == reason);
}

static void Entry(uint8_t *out, uint8_t index, uint8_t type, uint8_t pin, uint8_t p0, uint8_t p1)
{
  memset(out, 0, PROTOCOL_CHANNEL_ENTRY_SIZE);
  out[0] = index;
  out[1] = type;
  out[2] = pin;
  out[4] = p0;
  out[5] = p1;
}

static uint8_t Stage1(uint8_t index, uint8_t type, uint8_t pin, uint8_t p0, uint8_t p1)
{
  uint8_t entry[PROTOCOL_CHANNEL_ENTRY_SIZE];
  Entry(entry, index, type, pin, p0, p1);
  return Run(PROTOCOL_MSG_CONFIG_CHANNEL, entry, sizeof(entry));
}

static uint8_t Commit(uint8_t count)
{
  return Run(PROTOCOL_MSG_CONFIG_COMMIT, &count, 1U);
}

static uint8_t Set(uint8_t index, uint16_t value)
{
  const uint8_t request[3] = {index, (uint8_t)value, (uint8_t)(value >> 8)};
  return Run(PROTOCOL_MSG_SET, request, sizeof(request));
}

static uint8_t Read(uint8_t index)
{
  return Run(PROTOCOL_MSG_READ, &index, 1U);
}

static uint8_t Enable(void)
{
  return Run(PROTOCOL_MSG_ENABLE_OUTPUTS, NULL, 0U);
}

static uint16_t ReplyU16(size_t offset)
{
  return (uint16_t)(s_reply[offset] | (s_reply[offset + 1U] << 8));
}

static uint32_t ReplyU32(size_t offset)
{
  return (uint32_t)ReplyU16(offset) | ((uint32_t)ReplyU16(offset + 2U) << 16);
}

static void PwmEntry(uint8_t *out, uint8_t index, uint8_t pin, uint32_t mhz, uint16_t duty, uint8_t drive)
{
  Entry(out, index, PROTOCOL_CHANNEL_PWM_OUT, pin, (uint8_t)mhz, (uint8_t)(mhz >> 8));
  out[6] = (uint8_t)(mhz >> 16);
  out[7] = (uint8_t)(mhz >> 24);
  out[8] = (uint8_t)duty;
  out[9] = (uint8_t)(duty >> 8);
  out[10] = drive;
}

static uint8_t StagePwm(uint8_t index, uint8_t pin, uint32_t mhz, uint16_t duty, uint8_t drive)
{
  uint8_t entry[PROTOCOL_CHANNEL_ENTRY_SIZE];
  PwmEntry(entry, index, pin, mhz, duty, drive);
  return Run(PROTOCOL_MSG_CONFIG_CHANNEL, entry, sizeof(entry));
}

static uint8_t StageFreq(uint8_t index, uint8_t pin, uint8_t pull, uint8_t periods, uint16_t timeout_ms)
{
  uint8_t entry[PROTOCOL_CHANNEL_ENTRY_SIZE];
  Entry(entry, index, PROTOCOL_CHANNEL_FREQ_IN, pin, pull, periods);
  entry[6] = (uint8_t)timeout_ms;
  entry[7] = (uint8_t)(timeout_ms >> 8);
  return Run(PROTOCOL_MSG_CONFIG_CHANNEL, entry, sizeof(entry));
}

static uint8_t SetPwm(uint8_t index, uint32_t mhz, uint16_t duty)
{
  const uint8_t request[7] = {index, (uint8_t)mhz, (uint8_t)(mhz >> 8), (uint8_t)(mhz >> 16), (uint8_t)(mhz >> 24),
                              (uint8_t)duty, (uint8_t)(duty >> 8)};
  return Run(PROTOCOL_MSG_SET_PWM, request, sizeof(request));
}

static void Reset(void)
{
  MockBackend_Reset();
  Channels_Init();
  SafeState_Init();
  Heartbeat_Init();
  LinkStats_Init();
  s_now_ms = 0U;
}

/* Channels used by most tests:
 *   0 gpio_out PD0, open-drain, initial 1    1 gpio_in PD1, pull-up
 *   2 dac_out PA4, initial 1000               3 adc_in PA1, 3 samples */
static void ConfigureStandard(void)
{
  uint8_t entries[4 * PROTOCOL_CHANNEL_ENTRY_SIZE];
  Entry(&entries[0], 0U, PROTOCOL_CHANNEL_GPIO_OUT, PD0, 1U, 1U);
  Entry(&entries[12], 1U, PROTOCOL_CHANNEL_GPIO_IN, PD1, HIL_PULL_UP, 0U);
  Entry(&entries[24], 2U, PROTOCOL_CHANNEL_DAC_OUT, PA4, 0xE8U, 0x03U);
  Entry(&entries[36], 3U, PROTOCOL_CHANNEL_ADC_IN, PA1, 3U, 0U);
  assert(Run(PROTOCOL_MSG_CONFIG_BEGIN, NULL, 0U) == 0U);
  assert(Run(PROTOCOL_MSG_CONFIG_CHANNEL, entries, sizeof(entries)) == 0U);
  assert(s_reply_length == 0U);
  assert(Commit(4U) == 0U);
  assert(s_reply_length == 0U);
}

static void TestGetInfoListsChannelTypes(void)
{
  Reset();
  assert(Run(PROTOCOL_MSG_GET_INFO, NULL, 0U) == 0U);
  assert(s_reply_length == PROTOCOL_GET_INFO_SIZE + 6U + 1U);
  static const uint8_t tail[] = {6U, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, CHANNELS_MAX};
  assert(memcmp(&s_reply[PROTOCOL_GET_INFO_SIZE - 1U], tail, sizeof(tail)) == 0);
}

static void TestEntryValidation(void)
{
  Reset();
  ExpectFault(Stage1(CHANNELS_MAX, PROTOCOL_CHANNEL_GPIO_IN, PD0, 0U, 0U), CHANNELS_MAX, PROTOCOL_CH_BAD_INDEX);
  ExpectFault(Stage1(1U, 0x00U, PD0, 0U, 0U), 1U, PROTOCOL_CH_BAD_TYPE);
  ExpectFault(Stage1(1U, 0x07U, PD0, 0U, 0U), 1U, PROTOCOL_CH_BAD_TYPE);
  ExpectFault(Stage1(2U, PROTOCOL_CHANNEL_GPIO_IN, PF0, 0U, 0U), 2U, PROTOCOL_CH_BAD_PIN);
  ExpectFault(Stage1(2U, PROTOCOL_CHANNEL_GPIO_IN, 0xFFU, 0U, 0U), 2U, PROTOCOL_CH_BAD_PIN);
  ExpectFault(Stage1(3U, PROTOCOL_CHANNEL_GPIO_OUT, PA13, 0U, 0U), 3U, PROTOCOL_CH_PIN_RESERVED);
  ExpectFault(Stage1(4U, PROTOCOL_CHANNEL_DAC_OUT, PB0, 0U, 0U), 4U, PROTOCOL_CH_PIN_NOT_CAPABLE);
  ExpectFault(Stage1(4U, PROTOCOL_CHANNEL_ADC_IN, PE7, 1U, 0U), 4U, PROTOCOL_CH_PIN_NOT_CAPABLE);

  /* Params: ranges and unused bytes. */
  ExpectFault(Stage1(5U, PROTOCOL_CHANNEL_GPIO_OUT, PD0, 2U, 0U), 5U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(Stage1(5U, PROTOCOL_CHANNEL_GPIO_OUT, PD0, 0U, 2U), 5U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(Stage1(5U, PROTOCOL_CHANNEL_GPIO_IN, PD0, 3U, 0U), 5U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(Stage1(5U, PROTOCOL_CHANNEL_GPIO_IN, PD0, 0U, 1U), 5U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(Stage1(5U, PROTOCOL_CHANNEL_DAC_OUT, PA4, 0x00U, 0x10U), 5U, PROTOCOL_CH_BAD_PARAM); /* 4096 */
  ExpectFault(Stage1(5U, PROTOCOL_CHANNEL_ADC_IN, PA1, 0U, 0U), 5U, PROTOCOL_CH_BAD_PARAM);
  uint8_t entry[PROTOCOL_CHANNEL_ENTRY_SIZE];
  Entry(entry, 6U, PROTOCOL_CHANNEL_DAC_OUT, PA4, 0xFFU, 0x0FU); /* 4095: valid */
  assert(Run(PROTOCOL_MSG_CONFIG_CHANNEL, entry, sizeof(entry)) == 0U);
  entry[11] = 1U;
  ExpectFault(Run(PROTOCOL_MSG_CONFIG_CHANNEL, entry, sizeof(entry)), 6U, PROTOCOL_CH_BAD_PARAM);
  Entry(entry, 6U, PROTOCOL_CHANNEL_GPIO_IN, PD0, 0U, 0U);
  entry[3] = 1U; /* reserved byte */
  ExpectFault(Run(PROTOCOL_MSG_CONFIG_CHANNEL, entry, sizeof(entry)), 6U, PROTOCOL_CH_BAD_PARAM);

  /* Request length: 1-20 whole entries. */
  uint8_t many[21 * PROTOCOL_CHANNEL_ENTRY_SIZE];
  for (uint8_t i = 0U; i < 21U; ++i)
  {
    Entry(&many[i * PROTOCOL_CHANNEL_ENTRY_SIZE], i, PROTOCOL_CHANNEL_GPIO_IN, (uint8_t)(0x30U + (i % 12U)), 0U, 0U);
  }
  assert(Run(PROTOCOL_MSG_CONFIG_CHANNEL, many, 0U) == PROTOCOL_ERR_BAD_LEN);
  assert(Run(PROTOCOL_MSG_CONFIG_CHANNEL, many, 13U) == PROTOCOL_ERR_BAD_LEN);
  assert(Run(PROTOCOL_MSG_CONFIG_CHANNEL, many, sizeof(many)) == PROTOCOL_ERR_BAD_LEN);
  assert(s_reply_length == 0U);
  assert(Run(PROTOCOL_MSG_CONFIG_CHANNEL, many, 20U * PROTOCOL_CHANNEL_ENTRY_SIZE) == 0U);

  /* Nothing touched the pins. */
  assert(MockBackend_Writes() == 0U);
}

static void TestStagingIsAllOrNothing(void)
{
  Reset();
  uint8_t entries[2 * PROTOCOL_CHANNEL_ENTRY_SIZE];
  Entry(&entries[0], 0U, PROTOCOL_CHANNEL_GPIO_IN, PD0, 0U, 0U);
  Entry(&entries[12], 1U, PROTOCOL_CHANNEL_GPIO_IN, PA13, 0U, 0U);
  ExpectFault(Run(PROTOCOL_MSG_CONFIG_CHANNEL, entries, sizeof(entries)), 1U, PROTOCOL_CH_PIN_RESERVED);
  ExpectFault(Commit(1U), 0U, PROTOCOL_CH_MISSING_CHANNEL);

  /* A later entry for the same index replaces the earlier one. */
  assert(Stage1(0U, PROTOCOL_CHANNEL_GPIO_IN, PD0, 0U, 0U) == 0U);
  assert(Stage1(0U, PROTOCOL_CHANNEL_GPIO_IN, PD1, HIL_PULL_DOWN, 0U) == 0U);
  assert(Commit(1U) == 0U);
  assert(MockBackend_Pin(PD0)->mode == MOCK_MODE_UNTOUCHED);
  assert(MockBackend_Pin(PD1)->mode == MOCK_MODE_INPUT);
  assert(MockBackend_Pin(PD1)->pull == HIL_PULL_DOWN);

  /* CONFIG_BEGIN empties the staging area but keeps the applied channels. */
  assert(Run(PROTOCOL_MSG_CONFIG_BEGIN, NULL, 0U) == 0U);
  ExpectFault(Commit(1U), 0U, PROTOCOL_CH_MISSING_CHANNEL);
  assert(Channels_Count() == 1U);
  const uint8_t extra = 0U;
  assert(Run(PROTOCOL_MSG_CONFIG_BEGIN, &extra, 1U) == PROTOCOL_ERR_BAD_LEN);
}

static void TestCommit(void)
{
  Reset();
  assert(Run(PROTOCOL_MSG_ENABLE_OUTPUTS, NULL, 0U) == 0U);
  assert(SafeState_Get() == PROTOCOL_SAFE_NONE);

  ConfigureStandard();
  assert(SafeState_Get() == PROTOCOL_SAFE_CONFIGURED); /* Always starts passive. */
  assert(Channels_Count() == 4U);
  assert(MockBackend_Pin(PD0)->mode == MOCK_MODE_INPUT); /* gpio_out passive: high-Z */
  assert(MockBackend_Pin(PD0)->pull == HIL_PULL_NONE);
  assert(MockBackend_Pin(PD1)->mode == MOCK_MODE_INPUT);
  assert(MockBackend_Pin(PD1)->pull == HIL_PULL_UP);
  assert(MockBackend_Pin(PA4)->mode == MOCK_MODE_DAC);
  assert(MockBackend_Pin(PA4)->dac == 0U);
  assert(MockBackend_Pin(PA1)->mode == MOCK_MODE_ADC);

  /* Commit checks: missing channel, pin used twice, count too large. */
  ExpectFault(Commit(5U), 4U, PROTOCOL_CH_MISSING_CHANNEL);
  assert(Stage1(4U, PROTOCOL_CHANNEL_GPIO_IN, PD0, 0U, 0U) == 0U);
  ExpectFault(Commit(5U), 4U, PROTOCOL_CH_PIN_IN_USE);
  ExpectFault(Commit(CHANNELS_MAX + 1U), CHANNELS_MAX + 1U, PROTOCOL_CH_BAD_INDEX);
  assert(Run(PROTOCOL_MSG_CONFIG_COMMIT, NULL, 0U) == PROTOCOL_ERR_BAD_LEN);
  /* A failed commit changes nothing. */
  assert(Channels_Count() == 4U);
  assert(MockBackend_Pin(PD1)->pull == HIL_PULL_UP);

  /* Committing again: old pins released, new ones set up. Staging survives. */
  assert(Stage1(1U, PROTOCOL_CHANNEL_GPIO_IN, PC1, 0U, 0U) == 0U);
  assert(Stage1(2U, PROTOCOL_CHANNEL_DAC_OUT, PA5, 0U, 0U) == 0U);
  assert(Enable() == 0U);
  assert(Commit(3U) == 0U);
  assert(SafeState_Get() == PROTOCOL_SAFE_CONFIGURED);
  assert(MockBackend_Pin(PD1)->mode == MOCK_MODE_RELEASED);
  assert(MockBackend_Pin(PA4)->mode == MOCK_MODE_RELEASED);
  assert(MockBackend_Pin(PA1)->mode == MOCK_MODE_RELEASED);
  assert(MockBackend_Pin(PD0)->mode == MOCK_MODE_INPUT); /* Kept as channel 0, passive. */
  assert(MockBackend_Pin(PC1)->mode == MOCK_MODE_INPUT);
  assert(MockBackend_Pin(PA5)->mode == MOCK_MODE_DAC);

  /* count = 0 removes every channel. */
  assert(Commit(0U) == 0U);
  assert(Channels_Count() == 0U);
  assert(MockBackend_Pin(PD0)->mode == MOCK_MODE_RELEASED);
  assert(MockBackend_Pin(PC1)->mode == MOCK_MODE_RELEASED);
  assert(MockBackend_Pin(PA5)->mode == MOCK_MODE_RELEASED);
}

static void TestGetConfig(void)
{
  Reset();
  uint8_t first = 0U;
  assert(Run(PROTOCOL_MSG_GET_CONFIG, &first, 1U) == 0U);
  assert((s_reply_length == 1U) && (s_reply[0] == 0U));

  ConfigureStandard();
  assert(Run(PROTOCOL_MSG_GET_CONFIG, &first, 1U) == 0U);
  assert(s_reply_length == 1U + 4U * PROTOCOL_CHANNEL_ENTRY_SIZE);
  assert(s_reply[0] == 4U);
  static const uint8_t dac[PROTOCOL_CHANNEL_ENTRY_SIZE] = {2U, PROTOCOL_CHANNEL_DAC_OUT, PA4, 0U, 0xE8U, 0x03U,
                                                           0U, 0U, 0U, 0U, 0U, 0U};
  assert(memcmp(&s_reply[1U + 2U * PROTOCOL_CHANNEL_ENTRY_SIZE], dac, sizeof(dac)) == 0);

  /* 25 channels: two pages of 20 and 5. */
  Reset();
  for (uint8_t i = 0U; i < 25U; ++i)
  {
    const uint8_t pin = (i < 16U) ? (uint8_t)(0x40U + i) : (uint8_t)(0x10U + (i - 16U)); /* PE0-15, PB0-8 */
    assert(Stage1(i, PROTOCOL_CHANNEL_GPIO_IN, pin, 0U, 0U) == 0U);
  }
  assert(Commit(25U) == 0U);
  assert(Run(PROTOCOL_MSG_GET_CONFIG, &first, 1U) == 0U);
  assert(s_reply_length == 1U + 20U * PROTOCOL_CHANNEL_ENTRY_SIZE);
  assert((s_reply[0] == 25U) && (s_reply[1] == 0U) && (s_reply[1U + 19U * PROTOCOL_CHANNEL_ENTRY_SIZE] == 19U));
  first = 20U;
  assert(Run(PROTOCOL_MSG_GET_CONFIG, &first, 1U) == 0U);
  assert(s_reply_length == 1U + 5U * PROTOCOL_CHANNEL_ENTRY_SIZE);
  assert((s_reply[0] == 25U) && (s_reply[1] == 20U) && (s_reply[1U + 4U * PROTOCOL_CHANNEL_ENTRY_SIZE] == 24U));
  first = 25U;
  assert(Run(PROTOCOL_MSG_GET_CONFIG, &first, 1U) == 0U);
  assert((s_reply_length == 1U) && (s_reply[0] == 25U));
  assert(Run(PROTOCOL_MSG_GET_CONFIG, NULL, 0U) == PROTOCOL_ERR_BAD_LEN);
}

static void TestSetAndEnable(void)
{
  Reset();
  ConfigureStandard();

  /* Argument errors come before the safe state check. */
  ExpectFault(Set(4U, 0U), 4U, PROTOCOL_CH_BAD_INDEX);
  ExpectFault(Set(1U, 0U), 1U, PROTOCOL_CH_WRONG_TYPE);
  ExpectFault(Set(3U, 0U), 3U, PROTOCOL_CH_WRONG_TYPE);
  ExpectFault(Set(0U, 2U), 0U, PROTOCOL_CH_BAD_VALUE);
  ExpectFault(Set(2U, 4096U), 2U, PROTOCOL_CH_BAD_VALUE);
  assert(Set(0U, 0U) == PROTOCOL_ERR_SAFE_STATE);
  assert(s_reply_length == 0U);
  assert(Set(2U, 2048U) == PROTOCOL_ERR_SAFE_STATE);
  assert(MockBackend_Pin(PA4)->dac == 0U);
  assert(Run(PROTOCOL_MSG_SET, NULL, 2U) == PROTOCOL_ERR_BAD_LEN);

  /* ENABLE_OUTPUTS drives the initial values. */
  assert(Enable() == 0U);
  assert(SafeState_Get() == PROTOCOL_SAFE_NONE);
  assert(MockBackend_Pin(PD0)->mode == MOCK_MODE_OUTPUT);
  assert(MockBackend_Pin(PD0)->open_drain);
  assert(MockBackend_Pin(PD0)->level);
  assert(MockBackend_Pin(PA4)->dac == 1000U);
  assert(MockBackend_Pin(PD1)->pull == HIL_PULL_UP); /* Inputs untouched. */

  assert(Set(0U, 0U) == 0U);
  assert(!MockBackend_Pin(PD0)->level);
  assert(Set(2U, 4095U) == 0U);
  assert(MockBackend_Pin(PA4)->dac == 4095U);

  /* Enabling again while live changes nothing. */
  assert(Enable() == 0U);
  assert(!MockBackend_Pin(PD0)->level);
  assert(MockBackend_Pin(PA4)->dac == 4095U);
  const uint8_t extra = 0U;
  assert(Run(PROTOCOL_MSG_ENABLE_OUTPUTS, &extra, 1U) == PROTOCOL_ERR_BAD_LEN);
}

static void TestSafeStateMakesOutputsPassive(void)
{
  Reset();
  ConfigureStandard();
  assert(Enable() == 0U);
  assert(Set(2U, 3000U) == 0U);
  assert(Set(0U, 0U) == 0U);

  /* Heartbeat timeout: GPIO outputs high-Z, DAC 0. */
  const uint8_t heartbeat[2] = {0xF4U, 0x01U}; /* 500 ms */
  assert(Run(PROTOCOL_MSG_HEARTBEAT, heartbeat, sizeof(heartbeat)) == 0U);
  s_now_ms = 500U;
  Heartbeat_Process();
  assert(SafeState_Get() == PROTOCOL_SAFE_HEARTBEAT_TIMEOUT);
  assert(MockBackend_Pin(PD0)->mode == MOCK_MODE_INPUT);
  assert(MockBackend_Pin(PD0)->pull == HIL_PULL_NONE);
  assert(MockBackend_Pin(PA4)->dac == 0U);
  assert(MockBackend_Pin(PD1)->pull == HIL_PULL_UP);
  assert(Read(2U) == 0U);
  assert(ReplyU16(0U) == 0U);

  /* Leaving it restores the initial values, not the last SET. */
  assert(Enable() == 0U);
  assert(MockBackend_Pin(PD0)->mode == MOCK_MODE_OUTPUT);
  assert(MockBackend_Pin(PD0)->level);
  assert(MockBackend_Pin(PA4)->dac == 1000U);

  /* RESET_TO_SAFE does the same. */
  assert(Run(PROTOCOL_MSG_RESET_TO_SAFE, NULL, 0U) == 0U);
  assert(MockBackend_Pin(PD0)->mode == MOCK_MODE_INPUT);
  assert(MockBackend_Pin(PA4)->dac == 0U);
  assert(Set(2U, 1U) == PROTOCOL_ERR_SAFE_STATE);
}

static void TestRead(void)
{
  Reset();
  ConfigureStandard();
  static const uint16_t samples[] = {100U, 103U, 101U};
  MockPin *adc = MockBackend_Pin(PA1);
  adc->adc_values = samples;
  adc->adc_count = 3U;

  /* Works in the safe state too. GPIO: the actual pin level. */
  MockBackend_Pin(PD0)->external_level = true;
  MockBackend_Pin(PD1)->external_level = false;
  assert(Read(0U) == 0U);
  assert((s_reply_length == 1U) && (s_reply[0] == 1U));
  assert(Read(1U) == 0U);
  assert((s_reply_length == 1U) && (s_reply[0] == 0U));

  /* ADC: mean in 1/16 LSB, rounded, then min and max. 304 * 16 / 3 = 1621.33 */
  assert(Read(3U) == 0U);
  assert(s_reply_length == 6U);
  assert(ReplyU16(0U) == 1621U);
  assert(ReplyU16(2U) == 100U);
  assert(ReplyU16(4U) == 103U);
  static const uint16_t full_scale[] = {4095U};
  adc->adc_values = full_scale;
  adc->adc_count = 1U;
  adc->adc_next = 0U;
  assert(Read(3U) == 0U);
  assert(ReplyU16(0U) == 4095U * 16U);

  /* DAC: the value being driven. */
  assert(Enable() == 0U);
  assert(Read(2U) == 0U);
  assert((s_reply_length == 2U) && (ReplyU16(0U) == 1000U));
  assert(Read(0U) == 0U);
  assert(s_reply[0] == 1U); /* open-drain released high: the external level */
  assert(Set(0U, 0U) == 0U);
  assert(Read(0U) == 0U);
  assert(s_reply[0] == 0U);

  ExpectFault(Read(4U), 4U, PROTOCOL_CH_BAD_INDEX);
  assert(Run(PROTOCOL_MSG_READ, NULL, 0U) == PROTOCOL_ERR_BAD_LEN);
  adc->adc_fail = true;
  assert(Read(3U) == PROTOCOL_ERR_INTERNAL);
  assert(s_reply_length == 0U);
}

static void TestTimerEntryValidation(void)
{
  Reset();
  assert(StagePwm(0U, PE9, 1000U, 0U, 0U) == 0U);
  assert(StagePwm(0U, PE9, 100000000U, 10000U, 1U) == 0U);
  ExpectFault(StagePwm(1U, PE9, 999U, 0U, 0U), 1U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(StagePwm(1U, PE9, 100000001U, 0U, 0U), 1U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(StagePwm(1U, PE9, 1000U, 10001U, 0U), 1U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(StagePwm(1U, PE9, 1000U, 0U, 2U), 1U, PROTOCOL_CH_BAD_PARAM);
  uint8_t entry[PROTOCOL_CHANNEL_ENTRY_SIZE];
  PwmEntry(entry, 1U, PE9, 1000U, 0U, 0U);
  entry[11] = 1U;
  ExpectFault(Run(PROTOCOL_MSG_CONFIG_CHANNEL, entry, sizeof(entry)), 1U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(StagePwm(1U, PD0, 1000U, 0U, 0U), 1U, PROTOCOL_CH_PIN_NOT_CAPABLE);

  assert(StageFreq(0U, PB11, HIL_PULL_DOWN, 64U, 10000U) == 0U);
  assert(StageFreq(0U, PB11, HIL_PULL_NONE, 1U, 10U) == 0U);
  ExpectFault(StageFreq(2U, PB11, 3U, 1U, 10U), 2U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(StageFreq(2U, PB11, 0U, 0U, 10U), 2U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(StageFreq(2U, PB11, 0U, 65U, 10U), 2U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(StageFreq(2U, PB11, 0U, 1U, 9U), 2U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(StageFreq(2U, PB11, 0U, 1U, 10001U), 2U, PROTOCOL_CH_BAD_PARAM);
  ExpectFault(StageFreq(2U, PE9, 0U, 1U, 10U), 2U, PROTOCOL_CH_PIN_NOT_CAPABLE);
  assert(MockBackend_Writes() == 0U);
}

static void TestTimerConflicts(void)
{
  /* One timer, one frequency; duty and drive are free. */
  Reset();
  assert(StagePwm(0U, PE9, 1000000U, 2500U, 0U) == 0U);
  assert(StagePwm(1U, PE11, 1000001U, 2500U, 0U) == 0U);
  ExpectFault(Commit(2U), 1U, PROTOCOL_CH_TIMER_CONFLICT);
  assert(MockBackend_Writes() == 0U);
  assert(StagePwm(1U, PE11, 1000000U, 7500U, 1U) == 0U);
  assert(Commit(2U) == 0U);

  /* Another timer runs at its own frequency. */
  assert(StagePwm(2U, PB0, 50000U, 5000U, 0U) == 0U);
  assert(Commit(3U) == 0U);

  /* A frequency input has its timer alone, against either type. */
  assert(StageFreq(3U, PA1, 0U, 1U, 100U) == 0U);
  assert(StageFreq(4U, PA0, 0U, 1U, 100U) == 0U);
  ExpectFault(Commit(5U), 4U, PROTOCOL_CH_TIMER_CONFLICT);
  assert(StagePwm(4U, PA2, 1000000U, 5000U, 0U) == 0U);
  ExpectFault(Commit(5U), 4U, PROTOCOL_CH_TIMER_CONFLICT);
  assert(StageFreq(4U, PB11, 0U, 1U, 100U) == 0U);
  assert(Commit(5U) == 0U);

  /* The pin check comes first, and other types never conflict on a timer. */
  assert(StagePwm(4U, PE9, 5000U, 0U, 0U) == 0U);
  ExpectFault(Commit(5U), 4U, PROTOCOL_CH_PIN_IN_USE);
  assert(Stage1(4U, PROTOCOL_CHANNEL_ADC_IN, PA0, 1U, 0U) == 0U);
  assert(Commit(5U) == 0U);

  /* At run time: a shared timer keeps its frequency, its duties stay free. */
  assert(Enable() == 0U);
  ExpectFault(SetPwm(1U, 2000000U, 5000U), 1U, PROTOCOL_CH_TIMER_CONFLICT);
  assert(MockBackend_Pin(PE11)->pwm.compare * 4U == MockBackend_Pin(PE11)->pwm.period * 3U);
  assert(SetPwm(1U, 1000000U, 5000U) == 0U);
  assert(MockBackend_Pin(PE11)->pwm.compare * 2U == MockBackend_Pin(PE11)->pwm.period);
  assert(SetPwm(2U, 2000000U, 5000U) == 0U); /* Alone on timer 3. */
  assert(SetPwm(2U, 3000000U, 5000U) == 0U);
}

static void ExpectPwmRead(uint8_t index, uint32_t clock_hz, uint32_t period, uint32_t high)
{
  assert(Read(index) == 0U);
  assert(s_reply_length == 12U);
  assert((ReplyU32(0U) == clock_hz) && (ReplyU32(4U) == period) && (ReplyU32(8U) == high));
}

static void TestPwm(void)
{
  Reset();
  assert(StagePwm(0U, PE9, 1000000U, 2500U, 1U) == 0U); /* 1 kHz, 25 % */
  assert(Stage1(1U, PROTOCOL_CHANNEL_DAC_OUT, PA4, 0U, 0U) == 0U);
  assert(Commit(2U) == 0U);
  const MockPin *pin = MockBackend_Pin(PE9);
  assert((pin->mode == MOCK_MODE_INPUT) && (pin->pull == HIL_PULL_NONE)); /* Passive. */
  ExpectPwmRead(0U, 168000000U, 0U, 0U);

  /* Argument errors come before the safe state check. */
  ExpectFault(SetPwm(2U, 1000000U, 0U), 2U, PROTOCOL_CH_BAD_INDEX);
  ExpectFault(SetPwm(1U, 1000000U, 0U), 1U, PROTOCOL_CH_WRONG_TYPE);
  ExpectFault(SetPwm(0U, 999U, 0U), 0U, PROTOCOL_CH_BAD_VALUE);
  ExpectFault(SetPwm(0U, 100000001U, 0U), 0U, PROTOCOL_CH_BAD_VALUE);
  ExpectFault(SetPwm(0U, 1000000U, 10001U), 0U, PROTOCOL_CH_BAD_VALUE);
  ExpectFault(Set(0U, 10001U), 0U, PROTOCOL_CH_BAD_VALUE);
  assert(SetPwm(0U, 1000000U, 0U) == PROTOCOL_ERR_SAFE_STATE);
  assert(Set(0U, 0U) == PROTOCOL_ERR_SAFE_STATE);
  const uint8_t request[8] = {0U};
  assert(Run(PROTOCOL_MSG_SET_PWM, request, 6U) == PROTOCOL_ERR_BAD_LEN);
  assert(Run(PROTOCOL_MSG_SET_PWM, request, 8U) == PROTOCOL_ERR_BAD_LEN);
  assert(pin->mode == MOCK_MODE_INPUT);

  assert(Enable() == 0U);
  assert((pin->mode == MOCK_MODE_PWM) && pin->open_drain);
  ExpectPwmRead(0U, 168000000U, 168000U, 42000U);

  assert(SetPwm(0U, 100000000U, 5000U) == 0U); /* 100 kHz, 50 % */
  ExpectPwmRead(0U, 168000000U, 1680U, 840U);
  assert(Set(0U, 10000U) == 0U); /* SET changes the duty only. */
  ExpectPwmRead(0U, 168000000U, 1680U, 1680U);
  assert(Set(0U, 0U) == 0U);
  ExpectPwmRead(0U, 168000000U, 1680U, 0U);

  /* Safe state: stopped and high-Z. Afterwards the configured values return. */
  assert(Run(PROTOCOL_MSG_RESET_TO_SAFE, NULL, 0U) == 0U);
  assert((pin->mode == MOCK_MODE_INPUT) && (pin->pull == HIL_PULL_NONE));
  ExpectPwmRead(0U, 168000000U, 0U, 0U);
  assert(Enable() == 0U);
  ExpectPwmRead(0U, 168000000U, 168000U, 42000U);

  assert(Commit(0U) == 0U);
  assert(pin->mode == MOCK_MODE_RELEASED);
}

static void ExpectFreqRead(uint8_t periods, uint32_t ticks, uint32_t high, uint32_t pulses, uint8_t level)
{
  assert(Read(0U) == 0U);
  assert(s_reply_length == 18U);
  assert(ReplyU32(0U) == 84000000U);
  assert(s_reply[4] == periods);
  assert(ReplyU32(5U) == ticks);
  assert(ReplyU32(9U) == high);
  assert(ReplyU32(13U) == pulses);
  assert(s_reply[17] == level);
}

static void TestFrequencyInput(void)
{
  static uint32_t rise[CAPTURE_RING_SIZE];
  static uint32_t fall[CAPTURE_RING_SIZE];
  Reset();
  assert(StageFreq(0U, PB11, HIL_PULL_UP, 2U, 100U) == 0U); /* 2 periods, 100 ms = 8.4 M ticks */
  assert(Commit(1U) == 0U);
  MockPin *pin = MockBackend_Pin(PB11);
  assert((pin->mode == MOCK_MODE_CAPTURE) && (pin->pull == HIL_PULL_UP));
  pin->capture.rise = rise;
  pin->capture.fall = fall;
  ExpectFreqRead(0U, 0U, 0U, 0U, 0U);

  for (uint32_t i = 0U; i < 4U; ++i)
  {
    rise[i] = 1000U + i * 84000U;
    fall[i] = 1000U + i * 84000U + 21000U;
  }
  pin->capture.rise_count = 4U;
  pin->capture.fall_count = 4U;
  pin->capture.now = 300000U;
  ExpectFreqRead(2U, 168000U, 42000U, 4U, 0U);

  /* The input keeps measuring in the safe state and ignores SET. */
  assert(SafeState_Get() == PROTOCOL_SAFE_CONFIGURED);
  ExpectFault(Set(0U, 0U), 0U, PROTOCOL_CH_WRONG_TYPE);
  ExpectFault(SetPwm(0U, 1000000U, 0U), 0U, PROTOCOL_CH_WRONG_TYPE);

  /* Constantly high: no signal, the level tells which way it is stuck. The main
   * loop notices the loss, so the counter may wrap before the next READ. */
  pin->external_level = true;
  pin->capture.now = rise[3] + 8400000U;
  Channels_Process();
  pin->capture.now = rise[3] + 1000U;
  ExpectFreqRead(0U, 0U, 0U, 4U, 1U);

  assert(Commit(1U) == 0U); /* A commit restarts the count. */
  ExpectFreqRead(0U, 0U, 0U, 0U, 1U);
  assert(Commit(0U) == 0U);
  assert(pin->mode == MOCK_MODE_RELEASED);
}

int main(void)
{
  TestGetInfoListsChannelTypes();
  TestEntryValidation();
  TestStagingIsAllOrNothing();
  TestCommit();
  TestGetConfig();
  TestSetAndEnable();
  TestSafeStateMakesOutputsPassive();
  TestRead();
  TestTimerEntryValidation();
  TestTimerConflicts();
  TestPwm();
  TestFrequencyInput();
  puts("PASS: channel types, entry validation, staging, commit, GET_CONFIG paging, SET/ENABLE, safe state, READ, "
       "timer conflicts, pwm_out, freq_in");
  return 0;
}
