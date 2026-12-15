# The C++ half of the entry. scikit-build-core builds it into the wheel as
# vth.community_kimnt93.demo_cpp._native (pyproject.toml [tool.scikit-build]).
#
# Rules the checker applies (HC-BUILDNET, NAT-BUILD): nothing here downloads (no FetchContent,
# ExternalProject_Add, file(DOWNLOAD) or curl: vendor a library's source in the entry); a plain
# `cmake` configure, build and `ctest` (with at least one add_test) pass. The Python module is
# only built under scikit-build-core (SKBUILD); the checker's plain build compiles and tests the
# C++ alone.
cmake_minimum_required(VERSION 3.18)
project(kimnt93_demo_cpp LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_library(bars STATIC native/bars.cpp)
target_include_directories(bars PUBLIC native)
set_target_properties(bars PROPERTIES POSITION_INDEPENDENT_CODE ON)
if(MSVC)
  target_compile_options(bars PRIVATE /W4 /WX)
else()
  target_compile_options(bars PRIVATE -Wall -Wextra -Wpedantic -Werror)
endif()

if(SKBUILD)
  # The stable ABI of Python 3.11 (abi3): one wheel per platform runs on every Python from 3.11.
  find_package(Python 3.11 REQUIRED COMPONENTS Interpreter Development.SABIModule)
  Python_add_library(_native MODULE USE_SABI 3.11 WITH_SOABI native/module.cpp)
  target_link_libraries(_native PRIVATE bars)
  install(TARGETS _native DESTINATION vth/community_kimnt93/demo_cpp)
else()
  include(CTest)
  if(BUILD_TESTING)
    add_executable(test_bars native/test_bars.cpp)
    target_link_libraries(test_bars PRIVATE bars)
    add_test(NAME bars COMMAND test_bars)
  endif()
endif()
