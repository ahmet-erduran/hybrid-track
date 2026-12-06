"""C kutuphanesinin Python 'core' ile ayni sonucu verdigini dogrular.

DLL'ler yoksa (c\\build.bat calistirilmadiysa) testler atlanir.
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hybrid_track.synth import SCENARIOS, generate  # noqa: E402
from hybrid_track.trackers import make  # noqa: E402

try:
    from hybrid_track.ctrack import CTracker, memory_bytes  # noqa: E402
    memory_bytes("d")
    HAVE_C = True
except OSError:
    HAVE_C = False


def run(trk, seq, n):
    trk.init(seq.frames[0], tuple(seq.gt[0]))
    out = []
    for i in range(1, n):
        box, info = trk.update(seq.frames[i], seq.ego[i])
        out.append((box[0], box[1], box[2], box[3], info["tier"]))
    return np.array(out)


@unittest.skipUnless(HAVE_C, "C DLL derlenmemis (c\\build.bat)")
class Parity(unittest.TestCase):
    def test_double_matches_python_frame_by_frame(self):
        for sc_i in (0, 3, 4):  # kolay, titresim+olcek+donus, kayip
            seq = generate(SCENARIOS[sc_i], seed=2)
            seq.frames = seq.frames.astype(np.float32)
            py = run(make("core"), seq, 200)
            c = run(CTracker("d"), seq, 200)
            np.testing.assert_array_equal(py[:, 4], c[:, 4], err_msg=SCENARIOS[sc_i].name)
            self.assertLess(np.abs(py[:, :4] - c[:, :4]).max(), 1e-6, SCENARIOS[sc_i].name)

    def test_double_32_matches_python(self):
        from hybrid_track.trackers import CORE_PARAMS, CONFIGS, Params, Tracker
        for sc_i in (0, 4):
            seq = generate(SCENARIOS[sc_i], seed=3)
            seq.frames = seq.frames.astype(np.float32)
            py = run(Tracker(Params(**CORE_PARAMS, size=32), **CONFIGS["core"]), seq, 200)
            c = run(CTracker("d32"), seq, 200)
            np.testing.assert_array_equal(py[:, 4], c[:, 4], err_msg=SCENARIOS[sc_i].name)
            self.assertLess(np.abs(py[:, :4] - c[:, :4]).max(), 1e-6, SCENARIOS[sc_i].name)

    def test_float_build_stays_close(self):
        seq = generate(SCENARIOS[0], seed=2)
        seq.frames = seq.frames.astype(np.float32)
        py = run(make("core"), seq, 200)
        c = run(CTracker("f"), seq, 200)
        self.assertLess(np.abs(py[:, :2] - c[:, :2]).max(), 0.5)


if __name__ == "__main__":
    unittest.main()
