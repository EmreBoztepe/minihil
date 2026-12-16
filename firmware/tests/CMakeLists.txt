# Native host tests. The real platform sources are compiled against small
# mocks of the vendor/CMSIS headers in mocks/.
set(PLATFORM_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../platform/stm32f4")
set(APP_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../src/app")
set(UTIL_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../src/util")

# Protocol endpoint (host_link) over the USB CDC transport.
add_executable(test_hil_usb_cdc
  test_hil_usb_cdc.c
  ${APP_DIR}/host_link.c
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
target_link_libraries(test_hil_usb_cdc PRIVATE protocol_under_test)

foreach(test_name cobs crc16 frame_packet)
  add_executable(test_${test_name} test_${test_name}.c)
  target_link_libraries(test_${test_name} PRIVATE protocol_under_test)
  target_compile_options(test_${test_name} PRIVATE ${PROJECT_WARNINGS} -UNDEBUG)
  add_test(NAME ${test_name} COMMAND test_${test_name})
endforeach()
