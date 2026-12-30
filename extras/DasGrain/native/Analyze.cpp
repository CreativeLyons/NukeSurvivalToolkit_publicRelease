// Temporary Nuke analysis sink. Created and deleted inside the Analyze button.
// No renderer, Python extension, or persistent dependency in saved scripts.
#include "positions.hpp"
#include "response.hpp"
#include <iomanip>
#include <limits>
#include <locale>
#include <sstream>
#include <string>

#include "DDImage/Executable.h"
#include "DDImage/Knobs.h"
#include "DDImage/Row.h"
#include "DDImage/ddImageVersionNumbers.h"

namespace {
using namespace DD::Image;

#define DG_STRING_IMPL(v) #v
#define DG_STRING(v) DG_STRING_IMPL(v)
constexpr char name[] =
    "BDEGrainAnalyze3_" DG_STRING(kDDImageVersionMajorNum) "_" DG_STRING(kDDImageVersionMinorNum)
        kDDImageVersionReleaseStr;
constexpr Channel rgb[] = {Chan_Red, Chan_Green, Chan_Blue};
constexpr const char *channelNames[] = {"red", "green", "blue"};

class Analyze final : public Iop, public Executable {
    int bins = 20;
    int target = 32000;
    int frames = 0;
    int mask = 0;
    bool rising = true;
    std::string answer;
    std::string failure;
    std::vector<int> completed;
    std::array<std::vector<dg::Sample>, 3> readings;

    bool stopped() const { return aborted() || cancelled(); }

    void collect() {
        if (frames < 1 || frames > 512 || completed.size() >= std::size_t(frames) || target < 1 ||
            target > 128000 || mask < 0 || mask > 2 || bins < 1 || bins > 1024)
            throw std::invalid_argument("Invalid native analysis settings.");
        const double time = outputContext().frame();
        if (!std::isfinite(time) || time < std::numeric_limits<int>::min() ||
            time > std::numeric_limits<int>::max() || std::trunc(time) != time)
            throw std::invalid_argument("Select whole frames for analysis.");
        const int frame = static_cast<int>(time);
        const int budget = std::clamp(target / frames, 256, 65536);
        auto &clean = *input(0);
        auto &residual = *input(1);
        const int width = clean.format().width();
        const int height = clean.format().height();
        if (residual.format().width() != width || residual.format().height() != height)
            throw std::invalid_argument("Inconsistent analysis formats.");
        dg::Grid grid(width, height, budget, frame);
        const ChannelSet cleanChannels = mask ? Mask_RGBA : Mask_RGB;
        clean.request(0, 0, width, height, cleanChannels, 1);
        residual.request(0, 0, width, height, Mask_RGB, 1);
        if (completed.empty()) {
            for (auto &channel : readings)
                channel.reserve(std::size_t(budget) * frames);
        }
        bool valid = false;
        for (int j = 0; j < grid.rows(); ++j) {
            if (stopped())
                return;
            const int y = grid.y(j);
            Row level(0, width), grain(0, width);
            level.get(clean, y, 0, width, cleanChannels);
            grain.get(residual, y, 0, width, Mask_RGB);
            if (stopped())
                return;
            for (int i = 0; i < grid.columns(); ++i) {
                const int x = grid.x(i);
                double weight = mask ? level[Chan_Alpha][x] : 1.0;
                if (mask == 2)
                    weight = 1.0 - weight;
                if (!std::isfinite(weight) || weight <= 0)
                    continue;
                for (int c = 0; c < 3; ++c) {
                    const double a = level[rgb[c]][x];
                    const double b = grain[rgb[c]][x];
                    if (b != 0 && std::isfinite(a) && std::isfinite(b)) {
                        readings[c].push_back({a, b, std::min(weight, 1.0)});
                        valid = true;
                    }
                }
            }
            progressFraction(j + 1, grid.rows());
        }
        if (!valid && !mask)
            throw std::invalid_argument("No residual on frame " + std::to_string(frame) +
                                        ". Check the plate and degrain or exclude this frame.");
        completed.push_back(frame);
    }

    std::string curves() {
        std::ostringstream result;
        result.imbue(std::locale::classic());
        result << std::setprecision(std::numeric_limits<double>::max_digits10);
        for (int frame : completed)
            result << frame << ' ';
        for (int c = 0; c < 3; ++c) {
            if (stopped())
                return {};
            result << '|';
            try {
                for (const auto &[x, y] : dg::fit(readings[c], bins, rising))
                    result << x << ' ' << y << ' ';
            } catch (const std::invalid_argument &e) {
                throw std::invalid_argument(std::string(channelNames[c]) + ": " + e.what());
            }
        }
        return result.str();
    }

  public:
    explicit Analyze(Node *n) : Iop(n), Executable(this) {}
    const char *Class() const override { return ::name; }
    const char *node_help() const override { return "Temporary RGB reader for DasGrain."; }
    int maximum_inputs() const override { return 2; }
    int minimum_inputs() const override { return 2; }
    bool isExecuteThreadSafe() const override { return false; }
    bool isWrite() const override { return false; }
    Executable *executable() override { return this; }
    void knobs(Knob_Callback f) override {
        Int_knob(f, &bins, "bins");
        Int_knob(f, &target, "target");
        Int_knob(f, &frames, "frame_count");
        Int_knob(f, &mask, "mask_mode");
        Bool_knob(f, &rising, "rising");
        String_knob(f, &answer, "result");
        SetFlags(f, Knob::OUTPUT_ONLY | Knob::INVISIBLE | Knob::DO_NOT_WRITE);
    }
    void _validate(bool real) override {
        copy_info();
        input(1)->validate(real);
    }
    void _request(int x, int y, int r, int t, ChannelMask channels, int count) override {
        input(0)->request(x, y, r, t, channels, count);
    }
    void engine(int y, int x, int r, ChannelMask channels, Row &row) override {
        row.get(input0(), y, x, r, channels);
    }
    void beginExecuting() override {
        completed.clear();
        failure.clear();
        for (auto &channel : readings)
            channel.clear();
        knob("result")->set_text("");
    }
    void execute() override {
        if (stopped() || !failure.empty())
            return;
        try {
            collect();
        } catch (const std::exception &e) {
            failure = e.what();
        } catch (...) {
            failure = "Native sampling failed.";
        }
    }
    void endExecuting() override {
        if (stopped())
            return;
        std::string text;
        if (failure.empty() && completed.size() == std::size_t(frames)) {
            try {
                text = curves();
            } catch (const std::exception &e) {
                failure = e.what();
            } catch (...) {
                failure = "Native response fitting failed.";
            }
        }
        if (!failure.empty())
            text = "error " + failure;
        if (!stopped())
            knob("result")->set_text(text.c_str());
    }
};

Op *build(Node *node) { return new Analyze(node); }
const Op::Description registration(name, build);
} // namespace
