# SPDX-License-Identifier: MIT
# Builds the native ReMatching library into python/rematching_houdini/lib.
#
#   cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
#   cmake --build build --config Release
#
# Prebuilt: Windows x64 (rematching_native.dll) and Linux x64
# (librematching_native.so). Build this on macOS for librematching_native.dylib.

cmake_minimum_required(VERSION 3.20)
project(ReMatchingHoudini VERSION 0.1.0 LANGUAGES CXX)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

add_library(rematching_native SHARED native/src/remesh.cpp native/src/c_api.cpp)
target_include_directories(rematching_native PRIVATE native/include native/src)
target_compile_definitions(rematching_native PRIVATE RM_BUILD_LIBRARY)
set_target_properties(rematching_native PROPERTIES
    CXX_STANDARD 17 CXX_STANDARD_REQUIRED ON CXX_EXTENSIONS OFF
    CXX_VISIBILITY_PRESET hidden VISIBILITY_INLINES_HIDDEN ON
    POSITION_INDEPENDENT_CODE ON)
if(WIN32)
    set_target_properties(rematching_native PROPERTIES PREFIX "")
endif()
if(MSVC)
    set_property(TARGET rematching_native PROPERTY
        MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
    # bit-identical to the Python engine: no FMA contraction, no reassociation
    target_compile_options(rematching_native PRIVATE /W4 /fp:precise /EHsc /utf-8)
else()
    target_compile_options(rematching_native PRIVATE -Wall -Wextra -ffp-contract=off -fno-fast-math)
    if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
        target_link_options(rematching_native PRIVATE -static-libstdc++ -static-libgcc)
    endif()
endif()

set(_out "${CMAKE_CURRENT_SOURCE_DIR}/python/rematching_houdini/lib")
add_custom_command(TARGET rematching_native POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E make_directory "${_out}"
    COMMAND ${CMAKE_COMMAND} -E copy "$<TARGET_FILE:rematching_native>" "${_out}/")
