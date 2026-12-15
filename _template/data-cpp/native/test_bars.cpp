// The C++ tests ctest runs (CMakeLists.txt add_test): exit 0 when every case holds.
#include <cstdio>
#include <limits>

#include "bars.hpp"

namespace {

int failures = 0;

void expect(bool got, bool want, const char* name) {
    if (got != want) {
        std::fprintf(stderr, "FAIL %s: got %d, want %d\n", name, got ? 1 : 0, want ? 1 : 0);
        ++failures;
    }
}

}  // namespace

int main() {
    using demo_cpp::valid_bar;
    const double nan = std::numeric_limits<double>::quiet_NaN();
    const double inf = std::numeric_limits<double>::infinity();
    expect(valid_bar(100, 102, 99, 101, 20), true, "a well-formed bar");
    expect(valid_bar(100, 100, 100, 100, 0), true, "a flat bar with no volume");
    expect(valid_bar(100, 98, 99, 101, 20), false, "high below low");
    expect(valid_bar(103, 102, 99, 101, 20), false, "open above high");
    expect(valid_bar(100, 102, 99, 98, 20), false, "close below low");
    expect(valid_bar(0, 102, 0, 101, 20), false, "a zero price");
    expect(valid_bar(100, 102, 99, 101, -1), false, "negative volume");
    expect(valid_bar(nan, 102, 99, 101, 20), false, "NaN");
    expect(valid_bar(100, inf, 99, 101, 20), false, "infinity");
    if (failures == 0) {
        std::printf("ok: every bar case holds\n");
    }
    return failures == 0 ? 0 : 1;
}
