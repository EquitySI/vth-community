// The native half of kimnt93-demo-cpp: the check of one vendor bar.
//
// The Python package (src/vth/community_kimnt93/demo_cpp/__init__.py) holds the source and calls
// valid_bar through the _native module (native/module.cpp). The code here is pure: no clock, no
// file, no network, no thread.
#pragma once

namespace demo_cpp {

// Whether one bar is well formed: every value finite, prices above zero, low <= open, close <=
// high, volume zero or more.
bool valid_bar(double open, double high, double low, double close, double volume) noexcept;

}  // namespace demo_cpp
