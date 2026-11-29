import unittest

from knightly import thresholds as th


def samples(ply, losses, mate=False):
    return [(ply, loss, mate) for loss in losses]


class ThresholdTest(unittest.TestCase):
    def test_mean_plus_k_std_per_ply(self):
        # Ply 4: losses 0..9 (mean 4.5, population std ~2.87): with k=1 the cut is about 7.37, above the floor
        t = th.compute(samples(4, [float(i) for i in range(10)]), k=1.0, floor=1.0)
        self.assertAlmostEqual(t.at(4), 4.5 + 2.8723, places=3)

    def test_floor_when_spread_is_tiny(self):
        # Opening plies: almost every move loses ~0, so mean + k·std is under the floor
        t = th.compute(samples(2, [0.0] * 20 + [0.1] * 5), k=1.0, floor=1.0)
        self.assertEqual(t.at(2), 1.0)

    def test_each_ply_has_its_own_group(self):
        t = th.compute(samples(2, [0.0] * 10) + samples(20, [float(i * 3) for i in range(10)]), k=0.0, floor=0.0)
        self.assertEqual(t.at(2), 0.0)
        self.assertAlmostEqual(t.at(20), 13.5)  # k=0: the mean

    def test_too_few_samples_take_the_floor(self):
        t = th.compute(samples(5, [30.0] * (th.MIN_SAMPLES - 1)), k=1.0, floor=1.0)
        self.assertEqual(t.at(5), 1.0)

    def test_tail_plies_share_one_group(self):
        losses_long = [float(i) for i in range(10)]
        t = th.compute(samples(80, losses_long) + samples(100, losses_long), k=0.0, floor=0.0, tail_from=60)
        self.assertEqual(t.at(80), t.at(100))
        self.assertEqual(t.at(60), t.at(80))
        self.assertAlmostEqual(t.at(90), 4.5)

    def test_mate_positions_are_one_group_whatever_the_ply(self):
        mates = samples(90, [40.0] * 10, mate=True)  # a mate at ply 90 is a mate group sample, not a tail one
        normal = samples(90, [0.5] * 20)
        t = th.compute(mates + normal, k=1.0, floor=1.0, tail_from=60)
        self.assertEqual(t.at(90, mate=True), 40.0)  # the mate group: spread 0, mean 40
        self.assertEqual(t.at(90), 1.0)  # the tail group of normal moves (mean 0.5, std 0) takes the floor

    def test_mate_group_falls_back_to_floor_with_few_samples(self):
        t = th.compute(samples(3, [50.0] * 3, mate=True), k=1.0, floor=1.0)
        self.assertEqual(t.at(3, mate=True), 1.0)

    def test_ceiling_caps_the_cut(self):
        # Mean 4.5 + std 2.87 = 7.37 is under the ceiling: the cut stays where the spread puts it
        low = th.compute(samples(30, [float(i) for i in range(10)]), k=1.0, floor=1.0, ceiling=20.0)
        self.assertAlmostEqual(low.at(30), 4.5 + 2.8723, places=3)
        # Mean 45 + std 28.7 is far above the ceiling: a 20-point blunder still counts
        high = th.compute(samples(30, [float(i) * 10 for i in range(10)]), k=1.0, floor=1.0, ceiling=20.0)
        self.assertEqual(high.at(30), 20.0)

    def test_ceiling_off_by_default(self):
        t = th.compute(samples(30, [float(i) * 10 for i in range(10)]), k=1.0, floor=1.0)
        self.assertGreater(t.at(30), 20.0)

    def test_median_length(self):
        self.assertEqual(th.median_length([58, 59, 60, 100]), 60)  # median 59.5, rounded up
        self.assertEqual(th.median_length([]), None)
        self.assertEqual(th.median_length([0, 0]), None)


if __name__ == "__main__":
    unittest.main()
