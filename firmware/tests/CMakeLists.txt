# Native host tests. The real platform sources are compiled against small
# mocks of the vendor/CMSIS headers in mocks/.
set(PLATFORM_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../platform/stm32f4")
set(APP_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../src/app")
set(UTIL_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../src/util")
set(CHANNELS_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../src/channels")

# Channel manager on the recording mock backend. safe_state drives the
# channels, so every test that links it links this too.
add_library(channels_under_test STATIC
  ${CHANNELS_DIR}/capture.c
  ${CHANNELS_DIR}/channels.c
  ${CHANNELS_DIR}/pwm_timing.c
  mock_hil_backend.c)
target_include_directories(channels_under_test PUBLIC "${CHANNELS_DIR}" "${CMAKE_CURRENT_SOURCE_DIR}")
target_compile_options(channels_under_test PRIVATE ${PROJECT_WARNINGS} -UNDEBUG)

# Protocol endpoint (host_link) over the USB CDC transport.
add_executable(test_hil_usb_cdc
  test_hil_usb_cdc.c
  ${APP_DIR}/host_link.c
  ${APP_DIR}/commands.c
  ${APP_DIR}/heartbeat.c
  ${APP_DIR}/link_stats.c
  ${APP_DIR}/safe_state.c
  ${PLATFORM_DIR}/host_usb.c
  ${PLATFORM_DIR}/hil_usb_cdc.c)
target_include_directories(test_hil_usb_cdc PRIVATE
  "${CMAKE_CURRENT_SOURCE_DIR}/mocks"
  "${APP_DIR}"
  "${PLATFORM_DIR}")
target_compile_options(test_hil_usb_cdc PRIVATE ${PROJECT_WARNINGS})
# Tests use assert(); keep it enabled in every configuration.
target_compile_options(test_hil_usb_cdc PRIVATE -UNDEBUG)
add_test(NAME hil_usb_cdc COMMAND test_hil_usb_cdc)

# Command handlers, heartbeat watchdog and safe state, with a fake clock and
# device identity.
add_executable(test_commands test_commands.c
  ${APP_DIR}/commands.c
  ${APP_DIR}/heartbeat.c
  ${APP_DIR}/link_stats.c
  ${APP_DIR}/safe_state.c)
target_include_directories(test_commands PRIVATE "${APP_DIR}")
target_compile_options(test_commands PRIVATE ${PROJECT_WARNINGS} -UNDEBUG)
add_test(NAME commands COMMAND test_commands)

# Receive ring behind the UART transport's circular DMA.
add_executable(test_rx_ring test_rx_ring.c ${UTIL_DIR}/rx_ring.c)
target_include_directories(test_rx_ring PRIVATE "${UTIL_DIR}")
target_compile_options(test_rx_ring PRIVATE ${PROJECT_WARNINGS} -UNDEBUG)
add_test(NAME rx_ring COMMAND test_rx_ring)

# Portable protocol code (src/protocol): no mocks needed.
set(PROTOCOL_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../src/protocol")
add_library(protocol_under_test STATIC
  ${PROTOCOL_DIR}/cobs.c
  ${PROTOCOL_DIR}/crc16.c
  ${PROTOCOL_DIR}/frame.c
  ${PROTOCOL_DIR}/packet.c)
target_include_directories(protocol_under_test PUBLIC "${PROTOCOL_DIR}")
target_compile_options(protocol_under_test PRIVATE ${PROJECT_WARNINGS})
target_include_directories(channels_under_test PRIVATE "${PROTOCOL_DIR}")

# Channel commands end to end: commands, channel manager, safe state hooks.
add_executable(test_channels test_channels.c
  ${APP_DIR}/commands.c
  ${APP_DIR}/heartbeat.c
  ${APP_DIR}/link_stats.c
  ${APP_DIR}/safe_state.c)
target_include_directories(test_channels PRIVATE "${APP_DIR}")
target_compile_options(test_channels PRIVATE ${PROJECT_WARNINGS} -UNDEBUG)
add_test(NAME channels COMMAND test_channels)

foreach(target test_hil_usb_cdc test_commands test_channels)
  target_link_libraries(${target} PRIVATE protocol_under_test channels_under_test)
  # Distinct digits so tests catch swapped version fields.
  target_compile_definitions(${target} PRIVATE
    MINIHIL_FW_VERSION_MAJOR=3 MINIHIL_FW_VERSION_MINOR=4 MINIHIL_FW_VERSION_PATCH=5)
endforeach()

# Timer channel arithmetic: PWM settings and edge evaluation.
foreach(test_name pwm_timing capture)
  add_executable(test_${test_name} test_${test_name}.c ${CHANNELS_DIR}/${test_name}.c)
  target_include_directories(test_${test_name} PRIVATE "${CHANNELS_DIR}" "${PROTOCOL_DIR}")
  target_compile_options(test_${test_name} PRIVATE ${PROJECT_WARNINGS} -UNDEBUG)
  target_link_libraries(test_${test_name} PRIVATE m)
  add_test(NAME ${test_name} COMMAND test_${test_name})
endforeach()

foreach(test_name cobs crc16 frame_packet)
  add_executable(test_${test_name} test_${test_name}.c)
  target_link_libraries(test_${test_name} PRIVATE protocol_under_test)
  target_compile_options(test_${test_name} PRIVATE ${PROJECT_WARNINGS} -UNDEBUG)
  add_test(NAME ${test_name} COMMAND test_${test_name})
endforeach()
