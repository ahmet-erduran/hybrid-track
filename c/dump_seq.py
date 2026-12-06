"""OTB dizilerini ht_bench.exe'nin okuyacagi ham 8 bit dosyalara doker.

Kullanim: python c/dump_seq.py <cikti_klasoru> <dizi_klasoru> [<dizi_klasoru> ...]
Bicim: int32 n, w, h; float32 cx, cy, bw, bh; n adet w*h bayt kare.
"""
import os
import struct
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from hybrid_track.real import load_otb  # noqa: E402


def main():
    out_dir = sys.argv[1]
    os.makedirs(out_dir, exist_ok=True)
    for d in sys.argv[2:]:
        seq = load_otb(d)
        n, h, w = seq.frames.shape
        path = os.path.join(out_dir, os.path.basename(d) + ".bin")
        with open(path, "wb") as f:
            f.write(struct.pack("<3i4f", n, w, h, *[float(v) for v in seq.gt[0]]))
            for p in seq.frames.paths:
                f.write(np.ascontiguousarray(cv2.imread(p, cv2.IMREAD_GRAYSCALE)).tobytes())
        print(f"{path}: {n} kare, {w}x{h}")


if __name__ == "__main__":
    main()
