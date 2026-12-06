"""Yapi taslarinin bilinen girdilerle dogrulanmasi.

Calistirma:  python -m unittest discover -s tests -v
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hybrid_track.blocks import FeatMosse, Fovea, Kalman2D, LogPolar, Mosse  # noqa: E402
from hybrid_track.ops import OpCounter  # noqa: E402
from hybrid_track.synth import SCENARIOS, generate, texture  # noqa: E402
from hybrid_track.trackers import make  # noqa: E402


def iou(a, b):
    ax0, ay0, ax1, ay1 = a[0] - a[2] / 2, a[1] - a[3] / 2, a[0] + a[2] / 2, a[1] + a[3] / 2
    bx0, by0, bx1, by1 = b[0] - b[2] / 2, b[1] - b[3] / 2, b[0] + b[2] / 2, b[1] + b[3] / 2
    iw = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    ih = max(0.0, min(ay1, by1) - max(ay0, by0))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter + 1e-9)


class Blocks(unittest.TestCase):
    def setUp(self):
        self.img = texture(np.random.default_rng(1), 200, 200)
        self.ops = OpCounter()
        self.fov = Fovea(64, 2.0)

    def test_mosse_recovers_shift(self):
        m = Mosse(64)
        m.init([self.fov.extract(self.img, 100, 100, 1, 0, 32, self.ops)], self.ops)
        # pencere (-3, +2) kayarsa icerik (+3, -2) kaymis gorunur
        p = self.fov.extract(self.img, 97, 102, 1, 0, 32, self.ops)
        du, dv, psr = m.respond(p, self.ops)
        self.assertAlmostEqual(du, 3.0, delta=0.3)
        self.assertAlmostEqual(dv, -2.0, delta=0.3)
        self.assertGreater(psr, 7.0)

    def test_feat_mosse_recovers_shift(self):
        for cell in (2, 4):
            m = FeatMosse(64, cell=cell)
            m.init([self.fov.extract(self.img, 100, 100, 1, 0, 32, self.ops)], self.ops)
            p = self.fov.extract(self.img, 94, 104, 1, 0, 32, self.ops)
            du, dv, psr = m.respond(p, self.ops)
            # pencere (-6, +4) kayarsa icerik (+6, -4) kaymis gorunur
            self.assertAlmostEqual(du, 6.0, delta=1.0, msg=f"cell={cell}")
            self.assertAlmostEqual(dv, -4.0, delta=1.0, msg=f"cell={cell}")
            self.assertGreater(psr, 5.0)

    def test_logpolar_recovers_scale(self):
        lp = LogPolar(64)
        ref = lp.spectrum(self.fov.extract(self.img, 100, 100, 1, 0, 32, self.ops), self.ops)
        for true_k in (1.04, 0.96, 1.08):
            # pencere 1/k kuculurse icerik k kat buyumus gorunur
            cur = lp.spectrum(self.fov.extract(self.img, 100, 100, 1 / true_k, 0, 32, self.ops), self.ops)
            k, phi, q = lp.register(cur, ref, self.ops)
            self.assertAlmostEqual(k, true_k, delta=0.025, msg=f"k={true_k} q={q:.2f}")
            self.assertAlmostEqual(phi, 0.0, delta=0.03)
            self.assertGreater(q, 0.3)

    def test_logpolar_recovers_rotation(self):
        lp = LogPolar(64)
        ref = lp.spectrum(self.fov.extract(self.img, 100, 100, 1, 0, 32, self.ops), self.ops)
        for true_phi in (0.08, -0.12, 0.2):
            # pencere -phi donerse icerik +phi donmus gorunur
            cur = lp.spectrum(self.fov.extract(self.img, 100, 100, 1, -true_phi, 32, self.ops), self.ops)
            k, phi, q = lp.register(cur, ref, self.ops)
            self.assertAlmostEqual(phi, true_phi, delta=0.03, msg=f"phi={true_phi} q={q:.1f}")
            self.assertAlmostEqual(k, 1.0, delta=0.025)

    def test_kalman_follows_constant_velocity(self):
        kf = Kalman2D(0, 0)
        for t in range(1, 40):
            kf.predict((0, 0), self.ops)
            kf.update(2.0 * t, -1.0 * t, self.ops)
        self.assertAlmostEqual(kf.x[2], 2.0, delta=0.1)
        self.assertAlmostEqual(kf.x[3], -1.0, delta=0.1)

    def test_ops_counter_counts(self):
        self.fov.extract(self.img, 100, 100, 1, 0, 32, self.ops)
        self.assertGreater(self.ops.end_frame(), 0)
        self.assertEqual(self.ops.end_frame(), 0)


class EndToEnd(unittest.TestCase):
    def test_tiered_tracks_easy_scene_and_uses_cheap_tier(self):
        seq = generate(SCENARIOS[0], seed=0)
        trk = make("tiered")
        trk.init(seq.frames[0], tuple(seq.gt[0]))
        ious, tiers = [], []
        for i in range(1, 80):
            box, info = trk.update(seq.frames[i], seq.ego[i])
            ious.append(iou(box, seq.gt[i]))
            tiers.append(info["tier"])
        self.assertGreater(np.mean(ious), 0.7)
        self.assertGreater(tiers.count(0), 20)

    def test_anchor_mode_recovers_after_occlusion_with_bounded_cost(self):
        seq = generate(SCENARIOS[4], seed=0)  # occlusion: kare 120-139 hedef gorunmez
        trk = make("tiered+anchor")
        trk.init(seq.frames[0], tuple(seq.gt[0]))
        after, peak = [], 0
        for i in range(1, len(seq.frames)):
            box, info = trk.update(seq.frames[i], seq.ego[i])
            peak = max(peak, info["ops"])
            if i >= 160:
                after.append(iou(box, seq.gt[i]))
        self.assertGreater(np.mean(after), 0.7)   # kayiptan sonra geri donmus
        # en pahali kare yeniden kilitlenme karesi: 3 pencerelik arama + tam kilitlenme
        # (~3.3 milyon); kaybin suresinden bagimsiz. Eski yapi kayipta ~16 milyona cikiyordu.
        self.assertLess(peak, 3_500_000)




class Core(unittest.TestCase):
    def test_core_cost_is_bounded_and_tracks(self):
        seq = generate(SCENARIOS[4], seed=1)  # occlusion
        trk = make("core")
        trk.init(seq.frames[0], tuple(seq.gt[0]))
        peak, ious = 0, []
        for i in range(1, len(seq.frames)):
            box, info = trk.update(seq.frames[i], seq.ego[i])
            peak = max(peak, info["ops"])
            if seq.visible[i]:
                ious.append(iou(box, seq.gt[i]))
        self.assertGreater(np.mean(ious), 0.7)
        # en kotu kare: merkez + 4 pencere arama + yeniden kilitlenme
        self.assertLess(peak, 4_500_000)


if __name__ == "__main__":
    unittest.main()
