#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <random>
#include <stdexcept>

namespace dg {

// Match random.Random(frame ^ 0xD45) in response.py. The standard library
// implements MT19937 but its integer seed constructor differs from Python's
// one-word init-by-array. Supply the initial state as a SeedSequence.
struct FrameSeed {
    using result_type = std::uint32_t;
    result_type key;

    template <class Iterator> void generate(Iterator first, Iterator last) const {
        constexpr std::size_t n = std::mt19937::state_size;
        if (last - first != n)
            throw std::logic_error("Unsupported MT19937 state");
        std::array<result_type, n> state{};
        auto mix = [](result_type x) { return x ^ (x >> 30); };
        state[0] = 19650218u;
        for (result_type i = 1; i < n; ++i)
            state[i] = 1812433253u * mix(state[i - 1]) + i;
        result_type i = 1;
        for (std::size_t k = 0; k < 2 * n - 1; ++k) {
            if (k < n)
                state[i] = (state[i] ^ (1664525u * mix(state[i - 1]))) + key;
            else
                state[i] = (state[i] ^ (1566083941u * mix(state[i - 1]))) - i;
            if (++i == n) {
                state[0] = state[n - 1];
                i = 1;
            }
        }
        state[0] = 1u << 31;
        std::copy(state.begin(), state.end(), first);
    }
};

class Grid {
    std::mt19937 rng;
    int nx, ny, width, height;

    int pick(int i, int length, int cells) {
        auto edge = [&](std::int64_t j) { return int(j * length / cells); };
        int start = edge(i);
        unsigned size = edge(i + 1) - start;
        // Python randrange draws from getrandbits(size.bit_length()).
        unsigned shift = 32;
        for (unsigned n = size; n; n >>= 1)
            --shift;
        unsigned delta;
        do {
            delta = rng() >> shift;
        } while (delta >= size);
        return start + int(delta);
    }

  public:
    Grid(int w, int h, int budget, int frame) : width(w), height(h) {
        if (w <= 0 || h <= 0 || budget < 1 || budget > 65536)
            throw std::invalid_argument("Invalid sampling dimensions");
        FrameSeed seed{std::uint32_t(std::abs(std::int64_t(frame) ^ 0xD45))};
        rng.seed(seed);
        double root = std::sqrt(double(budget) * w / h);
        nx = std::clamp(int(std::nearbyint(root)), 1, std::min(w, budget));
        ny = std::min(h, budget / nx);
    }
    int rows() const { return ny; }
    int columns() const { return nx; }
    int y(int row) { return pick(row, height, ny); }
    int x(int column) { return pick(column, width, nx); }
};

} // namespace dg
