# Native host tests. The real platform sources are compiled against small
# mocks of the vendor/CMSIS headers in mocks/.
set(PLATFORM_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../platform/stm32f4")

add_executable(test_hil_usb_cdc
  test_hil_usb_cdc.c
  ${PLATFORM_DIR}/hil_usb_cdc.c)
target_include_directories(test_hil_usb_cdc PRIVATE
  "${CMAKE_CURRENT_SOURCE_DIR}/mocks"
  "${PLATFORM_DIR}")
target_compile_options(test_hil_usb_cdc PRIVATE ${PROJECT_WARNINGS})
# Tests use assert(); keep it enabled in every configuration.
target_compile_options(test_hil_usb_cdc PRIVATE -UNDEBUG)
add_test(NAME hil_usb_cdc COMMAND test_hil_usb_cdc)

set(PROTOCOL_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../src/protocol")
add_executable(test_hil_protocol
  test_hil_protocol.c
  ${PROTOCOL_DIR}/hil_protocol.c)
target_include_directories(test_hil_protocol PRIVATE "${PROTOCOL_DIR}")
target_compile_options(test_hil_protocol PRIVATE ${PROJECT_WARNINGS} -UNDEBUG)
add_test(NAME hil_protocol COMMAND test_hil_protocol)
