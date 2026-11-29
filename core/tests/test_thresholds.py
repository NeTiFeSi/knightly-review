import unittest

from knightly import thresholds as th


def samples(group, losses):
    return [(group, loss) for loss in losses]


class ThresholdTest(unittest.TestCase):
    def test_median_plus_k_raw_mad_per_phase(self):
        # losses 1..9 in the middlegame: median 5, MAD (raw) = median of |x-5| = 2 -> with k=1, the cut is 7
        t = th.compute(samples("middlegame", [float(i) for i in range(1, 10)] * 2), k=1.0, floor=3.0)
        self.assertEqual(t.at("middlegame"), 7.0)

    def test_k_scales_the_mad(self):
        t = th.compute(samples("middlegame", [float(i) for i in range(1, 10)] * 2), k=0.5, floor=3.0)
        self.assertEqual(t.at("middlegame"), 6.0)

    def test_floor_when_the_cut_is_under_it(self):
        t = th.compute(samples("opening", [3.0] * 12 + [3.1] * 3), k=1.0, floor=3.0)
        self.assertEqual(t.at("opening"), 3.0)

    def test_too_few_samples_take_the_floor(self):
        t = th.compute(samples("endgame", [40.0] * (th.MIN_SAMPLES - 1)), k=1.0, floor=3.0)
        self.assertEqual(t.at("endgame"), 3.0)

    def test_each_phase_has_its_own_cut(self):
        t = th.compute(
            samples("opening", [10.0] * 20) + samples("endgame", [40.0, 50.0] * 10),
            k=1.0,
            floor=3.0,
        )
        self.assertEqual(t.at("opening"), 10.0)  # MAD 0: the cut is the median
        self.assertEqual(t.at("endgame"), 45.0 + 5.0)  # median 45, MAD 5

    def test_no_ceiling_a_big_loss_is_a_candidate_by_its_cut_only(self):
        t = th.compute(samples("middlegame", [float(i) for i in range(1, 10)] * 2), k=1.0, floor=3.0)
        self.assertEqual(t.at("middlegame"), 7.0)  # a 100-point loss is above it, with nothing else to say

    def test_mate_group_is_its_own(self):
        t = th.compute(samples(th.MATE, [50.0] * th.MIN_SAMPLES) + samples("opening", [3.0] * 12), k=1.0, floor=3.0)
        self.assertEqual(t.at(th.MATE), 50.0)
        self.assertEqual(t.at("opening"), 3.0)

    def test_unknown_group_takes_the_floor(self):
        t = th.compute(samples("opening", [10.0] * 12), k=1.0, floor=3.0)
        self.assertEqual(t.at("middlegame"), 3.0)

    def test_saved_and_read_back(self):
        t = th.compute(samples("middlegame", [float(i) for i in range(1, 10)] * 2), k=1.0, floor=3.0)
        self.assertEqual(th.Thresholds.from_json(t.to_json()), t)


if __name__ == "__main__":
    unittest.main()
