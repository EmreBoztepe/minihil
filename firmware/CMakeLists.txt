cmake_minimum_required(VERSION 3.25)

# One source tree, two builds selected by preset:
#   - cross build (toolchain file set): firmware image for the board
#   - native build: host unit tests of portable/platform logic with mocks
# CMAKE_CROSSCOMPILING is only known after project(), so key off the toolchain.
if(CMAKE_TOOLCHAIN_FILE)
  project(minihil_firmware VERSION 0.1.0 LANGUAGES C ASM)
else()
  project(minihil_firmware_tests VERSION 0.1.0 LANGUAGES C)
endif()

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

set(PROJECT_WARNINGS -Wall -Wextra -Werror -Wshadow -Wdouble-promotion -Wundef)

if(NOT CMAKE_CROSSCOMPILING)
  enable_testing()
  add_subdirectory(tests)
  return()
endif()

# ---------------------------------------------------------------------------
# Firmware image
# ---------------------------------------------------------------------------
set(MINIHIL_BOARD "stm32f407_disco" CACHE STRING "Target board (directory under boards/)")
set(MINIHIL_HOST_LINK "uart" CACHE STRING "Host PC link: uart (every board) or usb (boards with USB device)")
set_property(CACHE MINIHIL_HOST_LINK PROPERTY STRINGS uart usb)
if(NOT MINIHIL_HOST_LINK MATCHES "^(uart|usb)$")
  message(FATAL_ERROR "MINIHIL_HOST_LINK must be 'uart' or 'usb', got '${MINIHIL_HOST_LINK}'")
endif()
message(STATUS "miniHIL host link: ${MINIHIL_HOST_LINK}")
set(BOARD_DIR "${CMAKE_CURRENT_SOURCE_DIR}/boards/${MINIHIL_BOARD}")
set(VENDOR_DIR "${CMAKE_CURRENT_SOURCE_DIR}/vendor")
set(HAL_DIR "${VENDOR_DIR}/stm32f4xx_hal_driver")
set(USBLIB_DIR "${VENDOR_DIR}/stm32_usb_device_library")

set(MCU_FLAGS -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard)

# Settings shared by every firmware translation unit.
add_library(fw_common INTERFACE)
target_compile_definitions(fw_common INTERFACE
  STM32F407xx USE_HAL_DRIVER USE_FULL_LL_DRIVER
  MINIHIL_FW_VERSION="${PROJECT_VERSION}"
  MINIHIL_FW_VERSION_MAJOR=${PROJECT_VERSION_MAJOR}
  MINIHIL_FW_VERSION_MINOR=${PROJECT_VERSION_MINOR}
  MINIHIL_FW_VERSION_PATCH=${PROJECT_VERSION_PATCH}
  MINIHIL_HOST_LINK_USB=$<STREQUAL:${MINIHIL_HOST_LINK},usb>
  $<$<CONFIG:Debug>:DEBUG>)
target_compile_options(fw_common INTERFACE
  ${MCU_FLAGS} -ffunction-sections -fdata-sections -fno-common
  $<$<CONFIG:Debug>:-Og -g3>
  $<$<CONFIG:Release>:-O2 -g>)
target_include_directories(fw_common INTERFACE
  "${CMAKE_CURRENT_SOURCE_DIR}/src/app"
  "${CMAKE_CURRENT_SOURCE_DIR}/src/channels"
  "${CMAKE_CURRENT_SOURCE_DIR}/src/protocol"
  "${CMAKE_CURRENT_SOURCE_DIR}/src/util"
  "${BOARD_DIR}"
  "${CMAKE_CURRENT_SOURCE_DIR}/platform/stm32f4"
  "${CMAKE_CURRENT_SOURCE_DIR}/platform/stm32f4/usb")
# Vendor headers are SYSTEM so our strict warnings apply only to our own code.
target_include_directories(fw_common SYSTEM INTERFACE
  "${VENDOR_DIR}/cmsis_core/Include"
  "${VENDOR_DIR}/cmsis_device_f4/Include"
  "${HAL_DIR}/Inc"
  "${USBLIB_DIR}/Core/Inc"
  "${USBLIB_DIR}/Class/CDC/Inc")

# Third-party code: compiled with our MCU settings, but not with -Werror.
add_library(vendor STATIC
  # HAL: only the modules needed for clocks and GPIO (USB device: see below).
  ${HAL_DIR}/Src/stm32f4xx_hal.c
  ${HAL_DIR}/Src/stm32f4xx_hal_cortex.c
  ${HAL_DIR}/Src/stm32f4xx_hal_rcc.c
  ${HAL_DIR}/Src/stm32f4xx_hal_rcc_ex.c
  ${HAL_DIR}/Src/stm32f4xx_hal_gpio.c
  ${HAL_DIR}/Src/stm32f4xx_hal_pwr.c
  ${HAL_DIR}/Src/stm32f4xx_hal_pwr_ex.c
  ${HAL_DIR}/Src/stm32f4xx_hal_flash.c
  ${HAL_DIR}/Src/stm32f4xx_hal_flash_ex.c
  ${HAL_DIR}/Src/stm32f4xx_hal_dma.c
  ${HAL_DIR}/Src/stm32f4xx_hal_exti.c
  # LL: peripherals configured at runtime by the HIL backend (M2+).
  ${HAL_DIR}/Src/stm32f4xx_ll_gpio.c
  ${HAL_DIR}/Src/stm32f4xx_ll_rcc.c
  ${HAL_DIR}/Src/stm32f4xx_ll_utils.c
  ${HAL_DIR}/Src/stm32f4xx_ll_exti.c
  ${HAL_DIR}/Src/stm32f4xx_ll_dma.c
  ${HAL_DIR}/Src/stm32f4xx_ll_adc.c
  ${HAL_DIR}/Src/stm32f4xx_ll_dac.c
  ${HAL_DIR}/Src/stm32f4xx_ll_tim.c
  ${HAL_DIR}/Src/stm32f4xx_ll_spi.c
  ${HAL_DIR}/Src/stm32f4xx_ll_usart.c)
if(MINIHIL_HOST_LINK STREQUAL "usb")
  target_sources(vendor PRIVATE
    ${HAL_DIR}/Src/stm32f4xx_hal_pcd.c
    ${HAL_DIR}/Src/stm32f4xx_hal_pcd_ex.c
    ${HAL_DIR}/Src/stm32f4xx_ll_usb.c
    # ST USB device stack, CDC class.
    ${USBLIB_DIR}/Core/Src/usbd_core.c
    ${USBLIB_DIR}/Core/Src/usbd_ctlreq.c
    ${USBLIB_DIR}/Core/Src/usbd_ioreq.c
    ${USBLIB_DIR}/Class/CDC/Src/usbd_cdc.c)
endif()
target_link_libraries(vendor PUBLIC fw_common)
target_compile_options(vendor PRIVATE $<$<COMPILE_LANGUAGE:C>:-w>)

# Startup code and the vector table are linked directly into the image: from a
# static archive the linker would drop them, since nothing references them.
add_library(startup OBJECT
  ${BOARD_DIR}/startup_stm32f407vgtx.s
  ${BOARD_DIR}/system_stm32f4xx.c)
target_link_libraries(startup PRIVATE fw_common)
target_compile_options(startup PRIVATE $<$<COMPILE_LANGUAGE:C>:-w>)

add_executable(minihil
  $<TARGET_OBJECTS:startup>
  src/app/main.c
  src/app/commands.c
  src/app/heartbeat.c
  src/app/host_link.c
  src/app/link_stats.c
  src/app/safe_state.c
  src/channels/capture.c
  src/channels/channels.c
  src/channels/pwm_timing.c
  src/protocol/cobs.c
  src/protocol/crc16.c
  src/protocol/frame.c
  src/protocol/packet.c
  ${BOARD_DIR}/board.c
  backend/stm32f4/hil_backend.c)
if(MINIHIL_HOST_LINK STREQUAL "uart")
  target_sources(minihil PRIVATE
    src/util/rx_ring.c
    platform/stm32f4/host_uart.c)
else()
  target_sources(minihil PRIVATE
    platform/stm32f4/host_usb.c
    platform/stm32f4/hil_usb_cdc.c
    platform/stm32f4/usb/usb_device.c
    platform/stm32f4/usb/usbd_cdc_if.c
    platform/stm32f4/usb/usbd_conf.c
    platform/stm32f4/usb/usbd_desc.c)
endif()
target_link_libraries(minihil PRIVATE vendor fw_common)
target_compile_options(minihil PRIVATE ${PROJECT_WARNINGS})
target_link_options(minihil PRIVATE
  ${MCU_FLAGS}
  -T${BOARD_DIR}/STM32F407VGTX_FLASH.ld
  -nostartfiles --specs=nano.specs --specs=nosys.specs
  -Wl,--gc-sections -Wl,--print-memory-usage
  -Wl,-Map=$<TARGET_FILE_DIR:minihil>/minihil.map,--cref)
set_target_properties(minihil PROPERTIES SUFFIX ".elf" LINK_DEPENDS "${BOARD_DIR}/STM32F407VGTX_FLASH.ld")

add_custom_command(TARGET minihil POST_BUILD
  COMMAND ${CMAKE_OBJCOPY} -O ihex $<TARGET_FILE:minihil> $<TARGET_FILE_DIR:minihil>/minihil.hex
  COMMAND ${CMAKE_OBJCOPY} -O binary $<TARGET_FILE:minihil> $<TARGET_FILE_DIR:minihil>/minihil.bin
  COMMAND ${CMAKE_SIZE} $<TARGET_FILE:minihil>
  VERBATIM)

# ---------------------------------------------------------------------------
# Flashing over ST-LINK (CN1): cmake --build --preset <preset> --target flash
# ---------------------------------------------------------------------------
set(_programmer_hints "")
if(DEFINED ENV{LOCALAPPDATA})
  file(TO_CMAKE_PATH "$ENV{LOCALAPPDATA}" _localappdata)
  file(GLOB _programmer_bins "${_localappdata}/stm32cube/bundles/programmer/*/bin")
  list(SORT _programmer_bins COMPARE NATURAL ORDER DESCENDING)
  list(APPEND _programmer_hints ${_programmer_bins})
endif()
list(APPEND _programmer_hints "C:/Program Files/STMicroelectronics/STM32Cube/STM32CubeProgrammer/bin")
find_program(STM32_PROGRAMMER_CLI STM32_Programmer_CLI HINTS ${_programmer_hints})

if(STM32_PROGRAMMER_CLI)
  add_custom_target(flash
    COMMAND "${STM32_PROGRAMMER_CLI}" -c port=SWD mode=UR -w $<TARGET_FILE:minihil> -v -rst
    DEPENDS minihil
    USES_TERMINAL
    COMMENT "Flashing minihil.elf over ST-LINK")
else()
  message(STATUS "STM32_Programmer_CLI not found: 'flash' target disabled")
endif()
