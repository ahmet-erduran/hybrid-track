"""Gercek veri yukleyicisi ve gorsel ego tahmini icin testler."""
import os
import sys
import tempfile
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hybrid_track.ops import OpCounter  # noqa: E402
from hybrid_track.real import VisualEgo, load_otb  # noqa: E402
from hybrid_track.synth import texture  # noqa: E402


class LoadOtb(unittest.TestCase):
    def test_reads_frames_and_converts_boxes(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "img"))
            for i in range(1, 4):
                cv2.imwrite(os.path.join(d, "img", f"{i:04d}.jpg"), np.full((40, 60), 128, np.uint8))
            with open(os.path.join(d, "groundtruth_rect.txt"), "w") as f:
                f.write("11,21,10,20\n12\t22\t10\t20\n0,0,0,0\n")
            seq = load_otb(d)
            self.assertEqual(seq.frames.shape, (3, 40, 60))
            # 1 tabanli sol ust (11,21) + yari boyut -> 0 tabanli merkez (15,30)
            np.testing.assert_allclose(seq.gt[0], [15, 30, 10, 20])
            self.assertEqual(list(seq.visible), [True, True, False])


class VisualEgoTest(unittest.TestCase):
    def test_recovers_global_shift(self):
        big = texture(np.random.default_rng(3), 300, 400)
        a = big[30:270, 40:360]
        b = big[30 - 6:270 - 6, 40 + 9:360 + 9]  # b(x, y) = a(x + 9, y - 6)
        ops = OpCounter()
        ve = VisualEgo()
        ve.step(a, ops)
        dx, dy = ve.step(b, ops)
        # b'de icerik a'ya gore x'te -9, y'de +6 kaymis gorunur
        self.assertAlmostEqual(dx, -9, delta=2.0)
        self.assertAlmostEqual(dy, 6, delta=2.0)
        self.assertGreater(ops.end_frame(), 0)


if __name__ == "__main__":
    unittest.main()
