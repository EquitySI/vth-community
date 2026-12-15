#include "bars.hpp"

#include <cmath>
#include <initializer_list>

namespace demo_cpp {

bool valid_bar(double open, double high, double low, double close, double volume) noexcept {
    for (double value : {open, high, low, close, volume}) {
        if (!std::isfinite(value)) {
            return false;
        }
    }
    if (low <= 0.0 || volume < 0.0) {
        return false;
    }
    return low <= open && low <= close && open <= high && close <= high;
}

}  // namespace demo_cpp
