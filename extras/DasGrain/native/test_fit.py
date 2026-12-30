"""Fit parity against the standalone Python reference (requires a C++17 compiler)."""

import math
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

NATIVE = Path(__file__).resolve().parent
# Paired numerical test with the optional sampled Python contribution.
sys.path.insert(0, str(NATIVE.parent / "sampling"))
from response import fit, positions

DRIVER = r"""
#include "response.hpp"
#include "positions.hpp"
#include <iomanip>
#include <iostream>

int main(int argc, char**) {
    if (argc == 2) {
        int w,h,n,f;
        while (std::cin >> w >> h >> n >> f) {
            dg::Grid grid(w,h,n,f);
            for (int i=0; i<grid.rows(); ++i) {
                const int y=grid.y(i);
                for (int j=0; j<grid.columns(); ++j)
                    std::cout << grid.x(j) << ' ' << y << ' ';
            }
            std::cout << '\n';
        }
        return 0;
    }
    std::size_t count;
    int samples, rising;
    std::cin >> count >> samples >> rising;
    std::vector<dg::Sample> rows(count);
    for (auto& row : rows)
        std::cin >> row.level >> row.residual >> row.weight;
    if (!std::cin)
        return 2;
    try {
        const auto points = dg::fit(rows, samples, rising != 0);
        std::cout << std::setprecision(17);
        for (const auto& point : points)
            std::cout << point.first << ' ' << point.second << '\n';
    } catch (const std::invalid_argument& error) {
        std::cout << "error: " << error.what() << '\n';
    }
}
"""


class NativeFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        driver = Path(work.name) / "fit.cpp"
        driver.write_text(DRIVER)
        cls.executable = Path(work.name) / "fit"
        subprocess.run(
            [
                os.environ.get("CXX", "c++"),
                "-std=c++17",
                "-O2",
                "-Wall",
                "-Wextra",
                "-pedantic",
                "-I",
                str(NATIVE),
                str(driver),
                "-o",
                str(cls.executable),
            ],
            check=True,
        )

    def native_fit(self, rows, samples, rising=True):
        data = [f"{len(rows)} {samples} {int(rising)}"]
        data.extend(f"{x:.17g} {d:.17g} {w:.17g}" for x, d, w in rows)
        result = subprocess.run(
            [str(self.executable)],
            input="\n".join(data),
            text=True,
            capture_output=True,
            check=True,
        ).stdout
        if result.startswith("error: "):
            raise ValueError(result.removeprefix("error: ").strip())
        return [tuple(map(float, line.split())) for line in result.splitlines()]

    def assert_parity(self, rows, samples):
        for rising in (False, True):
            expected = fit(list(rows), samples, rising)
            actual = self.native_fit(rows, samples, rising)
            self.assertEqual(len(expected), len(actual))
            for (x, y), (nx, ny) in zip(expected, actual):
                self.assertEqual(x, nx)
                self.assertTrue(
                    math.isclose(y, ny, rel_tol=1e-12, abs_tol=1e-15), (x, y, nx, ny)
                )

    def test_positions(self):
        cases = [
            (w, h, n, f)
            for w, h, n in [
                (256, 160, 1200),
                (1920, 1080, 3200),
                (2048, 858, 12800),
                (5, 5, 1700),
                (3840, 2160, 65536),
                (8192, 1, 100),
                (1, 892, 640),
            ]
            for f in (0, -2, -1001, 1001, 5000037)
        ]
        result = subprocess.run(
            [str(self.executable), "grid"],
            input="".join(f"{w} {h} {n} {f}\n" for w, h, n, f in cases),
            check=True,
            stdout=subprocess.PIPE,
            text=True,
        )
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), len(cases))
        for args, line in zip(cases, lines):
            expected = [int(p) for row in positions(*args) for xy in row for p in xy]
            self.assertListEqual(list(map(int, line.split())), expected, str(args))

    def test_normal(self):
        rng = random.Random(571)
        rows = []
        for i in range(32000):
            x = 2 ** rng.uniform(-10, 2)
            sigma = 0.003 + 0.02 * x
            d = sigma * (rng.gauss(0, 1) + 0.35 + (20 if i % 100 == 0 else 0))
            rows.append((x, d, 1))
        self.assert_parity(rows, 32)
        self.assert_parity(rows, 1)

    def test_signed_hdr_dips_and_highlights(self):
        rng = random.Random(5)
        rows = [
            (x, rng.gauss(0, sigma), 1)
            for x, sigma in [(-0.02, 0.003), (0.0, 0.011), (0.1, 0.02), (1, 0.006)]
            for _ in range(2048)
        ]
        rows.extend([(-1e9, -20.0, 0.1), (1e9, 20.0, 0.1)])
        rng.shuffle(rows)
        self.assert_parity(rows, 20)
        points = self.native_fit(rows, 20, False)
        self.assertEqual([x for x, _ in points], [-0.02, 0.0, 0.1, 1])
        self.assertGreater(points[-2][1], points[-1][1] * 2)

    def test_weighted_sparse_bins(self):
        rng = random.Random(36)
        rows = [
            (x, rng.gauss(0.003, sigma), rng.choice([0.125, 0.25, 0.5, 1.0]))
            for x, sigma, size in [
                (-0.5, 0.012, 200),
                (-0.04, 0.025, 36),
                (0.0, 0.027, 30),
                (0.008, 0.013, 100),
                (0.3, 0.04, 200),
                (2.0, 0.01, 31),
            ]
            for _ in range(size)
        ]
        rng.shuffle(rows)
        self.assert_parity(rows, 20)
        self.assert_parity(rows, 1024)

    def test_nearly_tied_soft_mask(self):
        # A sequential weight sum loses the four tiny differences at 16384.
        rows = []
        for x, weight in [(0.125, 2**-17), (0.75, 2**-17 + 2**-40)]:
            rows.extend((x, (-1) ** i * 0.125, 1.0) for i in range(8192))
            rows.extend((x, (-1) ** i * 0.125, weight) for i in range(4))
        rows.extend((100.0, (-1) ** i * 0.25, 1.0) for i in range(100))
        self.assertEqual(fit(list(rows), 2), [(0.75, 0.125), (100.0, 0.25)])
        self.assert_parity(rows, 2)

    def test_fractional_weights(self):
        rng = random.Random(32)
        rows = [
            (rng.uniform(-0.1, 1), rng.gauss(0.02, 0.01), rng.uniform(0.01, 1))
            for _ in range(4096)
        ]
        self.assert_parity(rows, 24)

    def test_quantized(self):
        step = 1 / 1024
        binary = [(0.1, sign * step, 1) for sign in (-1, 1) for _ in range(250)]
        self.assert_parity(binary, 20)
        self.assertEqual(self.native_fit(binary, 20), [(0.1, step)])
        # A supported minority code with median deviation zero takes the fallback.
        minority = [(0.1, -step, 1)] * 400 + [(0.1, step, 1)] * 100
        self.assert_parity(minority, 20)

    def test_errors(self):
        for rows, samples in [
            ([], 20),
            ([(1, 0.1, 1)] * 31, 20),
            ([(1, 0.1, 1)] * 48, 20),
            ([(1, 0.1, 0.001)] * 500, 20),
            ([(0.1, 0.01, 1)] * 500 + [(0.1, 20, 1)], 20),
        ]:
            with self.assertRaises(ValueError) as reference:
                fit(list(rows), samples)
            with self.assertRaises(ValueError) as native:
                self.native_fit(rows, samples)
            self.assertEqual(str(reference.exception), str(native.exception))

        valid = [(1.0, float(i % 2), 1.0) for i in range(48)]
        for invalid_count in (0, -1):
            with self.assertRaises(ValueError):
                self.native_fit(valid, invalid_count)


if __name__ == "__main__":
    unittest.main()
