# Cross toolchain for Arm Cortex-M (arm-none-eabi-gcc).
#
# Lookup order for the compiler directory:
#   1. -DARM_TOOLCHAIN_DIR=<dir containing arm-none-eabi-gcc>
#   2. ARM_TOOLCHAIN_DIR environment variable
#   3. PATH
#   4. Newest STM32Cube bundle (%LOCALAPPDATA%/stm32cube/bundles/gnu-tools-for-stm32/*/bin)

set(CMAKE_SYSTEM_NAME Generic)
set(CMAKE_SYSTEM_PROCESSOR arm)
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)

if(NOT ARM_TOOLCHAIN_DIR AND DEFINED ENV{ARM_TOOLCHAIN_DIR})
  set(ARM_TOOLCHAIN_DIR "$ENV{ARM_TOOLCHAIN_DIR}")
endif()

set(_arm_hints "")
if(ARM_TOOLCHAIN_DIR)
  list(APPEND _arm_hints "${ARM_TOOLCHAIN_DIR}")
endif()
if(DEFINED ENV{LOCALAPPDATA})
  file(TO_CMAKE_PATH "$ENV{LOCALAPPDATA}" _localappdata)
  file(GLOB _cube_bins "${_localappdata}/stm32cube/bundles/gnu-tools-for-stm32/*/bin")
  list(SORT _cube_bins COMPARE NATURAL ORDER DESCENDING)
  list(APPEND _arm_hints ${_cube_bins})
endif()

find_program(ARM_GCC arm-none-eabi-gcc HINTS ${_arm_hints} REQUIRED)
get_filename_component(_arm_bin "${ARM_GCC}" DIRECTORY)
set(ARM_TOOLCHAIN_DIR "${_arm_bin}" CACHE PATH "Directory containing arm-none-eabi-gcc" FORCE)

if(CMAKE_HOST_WIN32)
  set(_exe ".exe")
else()
  set(_exe "")
endif()

set(CMAKE_C_COMPILER "${_arm_bin}/arm-none-eabi-gcc${_exe}")
set(CMAKE_ASM_COMPILER "${_arm_bin}/arm-none-eabi-gcc${_exe}")
set(CMAKE_OBJCOPY "${_arm_bin}/arm-none-eabi-objcopy${_exe}" CACHE FILEPATH "" FORCE)
set(CMAKE_SIZE "${_arm_bin}/arm-none-eabi-size${_exe}" CACHE FILEPATH "" FORCE)

set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
