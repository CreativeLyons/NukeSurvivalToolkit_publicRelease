"""Numerical checks for the response fitter. Run with ordinary Python 3."""

import math
import random
import statistics
import unittest
from itertools import pairwise
from unittest.mock import patch

from response import fit, positions, weighted_median


class ResponseTests(unittest.TestCase):
    def test_strata(self):
        for width, height, budget in [
            (18, 53, 128),
            (2048, 2, 100),
            (256, 160, 16000),
            (1, 1, 16000),
        ]:
            sample = [p for row in positions(width, height, budget, 42) for p in row]
            self.assertTrue(0 < len(sample) <= budget)
            self.assertEqual(len(set(sample)), len(sample))
            self.assertTrue(all(0 < x < width and 0 < y < height for x, y in sample))
            self.assertEqual(
                sample, [p for row in positions(width, height, budget, 42) for p in row]
            )

    def test_bias_and_detail(self):
        rng = random.Random(571)
        # 12 stops of brightness, varying grain, a small residual offset,
        # and 1% high-contrast detail leaking through a denoiser.
        rows = []
        reference = math.sqrt(2 / math.pi)
        for i in range(32000):
            x = 2 ** rng.uniform(-10, 2)
            sigma = 0.003 + 0.02 * x
            d = sigma * (rng.gauss(0, 1) + 0.35 + (20 if i % 100 == 0 else 0))
            rows.append((x, d, 1))

        # Compare estimators on exactly the same samples, bins, knot
        # positions and monotonic pooling, using the known noise strength.
        def uncorrected(bucket):
            x = weighted_median(((x, w) for x, d, w in bucket), len(bucket))
            return x, statistics.mean(abs(d) for x, d, w in bucket), len(bucket)

        def error(points):
            return statistics.mean(
                abs(y / (0.003 + 0.02 * x) / reference - 1) for x, y in points
            )

        points = fit(rows, 32)
        with patch("response.amplitude", uncorrected):
            naive = fit(rows, 32)
        self.assertEqual([x for x, y in points], [x for x, y in naive])
        print(
            f"Mean absolute relative error across {len(points)} knots, robust {error(points):.2%}, uncorrected {error(naive):.2%}"
        )
        self.assertLess(error(points), 0.065)
        self.assertGreater(error(naive), 0.25)
        self.assertTrue(all(a[1] <= b[1] for a, b in pairwise(points)))

    def test_highlight_rolloff(self):
        rng = random.Random(5)
        rows = [
            (x, rng.gauss(0, s), 1)
            for x, s in [(-0.01, 0.003), (0.1, 0.02), (1, 0.006)]
            for _ in range(2048)
        ]
        rows.append((1e9, 20, 0.1))
        actual = fit(rows, 20, False)
        self.assertEqual([x for x, y in actual], [-0.01, 0.1, 1])
        self.assertGreater(actual[1][1], actual[-1][1] * 2)
        rising = fit(rows, 20)
        self.assertEqual(rising[-1][1], rising[1][1])

    def test_quantized_grain(self):
        step = 1 / 1024
        binary = [(0.1, sign * step, 1) for sign in (-1, 1) for _ in range(250)]
        self.assertEqual(fit(binary, 20), [(0.1, step)])
        with self.assertRaises(ValueError):
            fit([(0.1, step, 1)] * 500 + [(0.1, 20, 1)], 20)

    def test_insufficient_data(self):
        for rows in ([], [(1, 0.1, 1)] * 48, [(1, 0.1, 0.001)] * 500):
            with self.assertRaises(ValueError):
                fit(rows, 20)


if __name__ == "__main__":
    unittest.main()
