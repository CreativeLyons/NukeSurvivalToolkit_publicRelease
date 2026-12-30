#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <stdexcept>
#include <utility>
#include <vector>

namespace dg {

struct Sample {
    double level, residual, weight;
};

using Curve = std::vector<std::pair<double, double>>;

namespace detail {

// Compensated sum for fractional mask weights and clipped deviations.
struct Sum {
    double total = 0.0;
    double correction = 0.0;

    void add(double value) {
        const double next = total + value;
        if (std::abs(total) >= std::abs(value))
            correction += (total - next) + value;
        else
            correction += (value - next) + total;
        total = next;
    }

    double value() const { return total + correction; }
};

using WeightedValues = std::vector<std::pair<double, double>>;

inline double weighted_median(WeightedValues& values, double weight) {
    // Python sorts (value, weight) tuples lexicographically.
    std::stable_sort(values.begin(), values.end());
    double cumulative = 0.0;
    for (const auto& entry : values) {
        cumulative += entry.second;
        if (cumulative >= 0.5 * weight)
            return entry.first;
    }
    throw std::invalid_argument("No samples");
}

struct Point {
    double x, y, weight;
};

using SampleIterator = std::vector<Sample>::const_iterator;

inline bool amplitude(SampleIterator first, SampleIterator last,
                      WeightedValues& scratch, Point& point) {
    Sum total;
    scratch.clear();
    for (auto row = first; row != last; ++row) {
        total.add(row->weight);
        scratch.emplace_back(row->level, row->weight);
    }
    const double weight = total.value();
    const double x = weighted_median(scratch, weight);

    scratch.clear();
    for (auto row = first; row != last; ++row)
        scratch.emplace_back(row->residual, row->weight);
    const double centre = weighted_median(scratch, weight);

    scratch.clear();
    Sum nonzero_support;
    for (auto row = first; row != last; ++row) {
        const double deviation = std::abs(row->residual - centre);
        scratch.emplace_back(deviation, row->weight);
        if (deviation)
            nonzero_support.add(row->weight);
    }

    // Clip hot pixels and detail, with a fallback for quantized residuals.
    double limit = 5.2 * weighted_median(scratch, weight);
    if (limit <= 0.0) {
        const double support = nonzero_support.value();
        if (support < std::max(4.0, 0.1 * weight))
            return false;
        scratch.erase(std::remove_if(scratch.begin(), scratch.end(),
                                     [](const auto& p) { return p.first == 0.0; }),
                      scratch.end());
        limit = weighted_median(scratch, support);
    }

    Sum scale;
    for (auto row = first; row != last; ++row)
        scale.add(std::min(std::abs(row->residual - centre), limit) * row->weight);
    point = {x, scale.value() / weight, weight};
    return true;
}

inline double axis(double level) {
    return std::asinh(level / 0.01);
}

} // namespace detail

inline Curve fit(std::vector<Sample>& rows, int samples, bool rising) {
    if (samples < 1)
        throw std::invalid_argument("Use at least one brightness sample.");

    detail::Sum total;
    for (const auto& row : rows)
        total.add(row.weight);
    if (rows.size() < 32 || total.value() < 16.0)
        throw std::invalid_argument(
            "Too few valid measurements. Increase sampling or widen the mask.");

    std::stable_sort(rows.begin(), rows.end(), [](const Sample& a, const Sample& b) {
        return a.level < b.level;
    });

    const std::size_t trim = rows.size() / 1000;
    const double low = detail::axis(rows[trim].level);
    const double high = detail::axis(rows[rows.size() - 1 - trim].level);
    const int count = high > low
        ? static_cast<int>(std::min<std::size_t>(samples, std::max<std::size_t>(
                                                           1, rows.size() / 48)))
        : 1;
    const double scale = count > 1 ? count / (high - low) : 0.0;

    // Since rows are sorted by level, every bin and merged group occupies a
    // contiguous range. Track group boundaries without copying samples.
    std::vector<std::size_t> ends;
    ends.reserve(count);
    std::size_t start = 0;
    detail::Sum pending;
    int previous_bin = 0;
    for (std::size_t i = 0; i < rows.size(); ++i) {
        const double offset = (detail::axis(rows[i].level) - low) * scale;
        if (std::isnan(offset))
            throw std::invalid_argument("Invalid brightness range.");
        const int bin = static_cast<int>(std::clamp(offset, 0.0, double(count - 1)));
        if (bin != previous_bin && i - start >= 48 && pending.value() >= 24.0) {
            ends.push_back(i);
            start = i;
            pending = {};
        }
        pending.add(rows[i].weight);
        previous_bin = bin;
    }
    if (ends.empty() || (rows.size() - start >= 48 && pending.value() >= 24.0))
        ends.push_back(rows.size());
    else
        ends.back() = rows.size();

    std::vector<detail::Point> points;
    points.reserve(ends.size());
    detail::WeightedValues scratch;
    start = 0;
    for (const std::size_t end : ends) {
        detail::Point point;
        if (detail::amplitude(rows.cbegin() + start, rows.cbegin() + end, scratch, point))
            points.push_back(point);
        start = end;
    }
    if (points.empty())
        throw std::invalid_argument(
            "No varying grain. Check the original and degrained inputs.");

    Curve curve;
    curve.reserve(points.size());
    if (!rising) {
        for (const auto& point : points)
            curve.emplace_back(point.x, point.y);
        return curve;
    }

    // Pool adjacent inversions by sample weight, preserving measured x knots.
    struct Block {
        double y, weight;
        std::size_t size;
    };
    std::vector<Block> blocks;
    blocks.reserve(points.size());
    for (const auto& point : points) {
        blocks.push_back({point.y, point.weight, 1});
        while (blocks.size() > 1 && blocks[blocks.size() - 2].y > blocks.back().y) {
            const Block b = blocks.back();
            blocks.pop_back();
            Block& a = blocks.back();
            const double weight = a.weight + b.weight;
            a = {(a.y * a.weight + b.y * b.weight) / weight, weight, a.size + b.size};
        }
    }
    std::size_t i = 0;
    for (const auto& block : blocks) {
        for (std::size_t k = 0; k < block.size; ++k)
            curve.emplace_back(points[i++].x, block.y);
    }
    return curve;
}

} // namespace dg
