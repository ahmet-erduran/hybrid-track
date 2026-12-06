"""Kart olcumu icin ht_testdata.h uretir: gomulu test kareleri + beklenen sonuclar.

Bir OTB dizisini kucultur, karelerin ucuz kademe / tam korelasyon / arama
yollarinin ucunu de kullandigi bir bolumu secer ve PC'deki float C surumunu
(c/build/ht_core_f.dll) calistirarak her karenin beklenen kutusunu yazar.

Kullanim:
  python c/port/make_testdata.py data/otb_test/Jogging --width 160 --frames 30
Flash butcesi: kare basina width*height bayt (160x120 -> 19.2 KB; 30 kare ~ 576 KB).
"""
import argparse
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from hybrid_track.ctrack import CTracker  # noqa: E402
from hybrid_track.real import load_otb  # noqa: E402


def cf(v):
    """C float sabiti: her zaman ondalik nokta icerir (0 -> 0.0f)."""
    t = f"{float(v):.9g}"
    if "." not in t and "e" not in t and "n" not in t:
        t += ".0"
    return t + "f"


def run(frames, box):
    trk = CTracker("f")
    trk.init(frames[0].astype(np.float32) / 255.0, box)
    out = []
    for fr in frames[1:]:
        b, info = trk.update(fr.astype(np.float32) / 255.0)
        out.append((b[0], b[1], b[2], b[3], info["tier"]))
    return np.array(out, dtype=np.float64)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("seq")
    ap.add_argument("--width", type=int, default=160)
    ap.add_argument("--frames", type=int, default=30)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "ht_testdata.h"))
    args = ap.parse_args()

    seq = load_otb(args.seq)
    n_all, h0, w0 = seq.frames.shape
    W, H = args.width, int(round(h0 * args.width / w0))
    small = [cv2.resize(cv2.imread(p, cv2.IMREAD_GRAYSCALE), (W, H), interpolation=cv2.INTER_AREA)
             for p in seq.frames.paths]
    kx, ky = W / w0, H / h0
    gt = seq.gt * np.array([kx, ky, kx, ky])

    # her uc kademeyi de iceren bolumu sec (kademe 2 = kayip aramasi)
    best = None
    for s in range(0, max(1, n_all - args.frames), max(1, args.frames // 3)):
        if not seq.visible[s]:
            continue
        res = run(small[s:s + args.frames], tuple(gt[s]))
        c = [(res[:, 4] == t).sum() for t in range(3)]
        score = (min(c), sum(c))
        if best is None or score > best[0]:
            best = (score, s, res, c)
    _, s, res, c = best
    frames = small[s:s + args.frames]
    box = gt[s]
    name = os.path.basename(os.path.normpath(args.seq))
    print(f"{name}: kare {s}..{s + args.frames - 1}, {W}x{H}, kademe dagilimi 0/1/2 = {[int(x) for x in c]}")

    with open(args.out, "w", encoding="ascii") as f:
        f.write("/* make_testdata.py tarafindan uretildi; elle duzenlemeyin. */\n")
        f.write("#ifndef HT_TESTDATA_H\n#define HT_TESTDATA_H\n#include <stdint.h>\n\n")
        f.write(f'#define HT_TD_NAME "{name} [{s}..{s + args.frames - 1}]"\n')
        f.write(f"#define HT_TD_N {len(frames)}\n#define HT_TD_W {W}\n#define HT_TD_H {H}\n\n")
        f.write("static const float HT_TD_BOX[4] = {%s};\n\n" % ", ".join(cf(v) for v in box))
        f.write("/* beklenen sonuc (PC, float): cx, cy, w, h, kademe; kare 1'den itibaren */\n")
        f.write(f"static const float HT_TD_EXPECT[{len(res)}][5] = {{\n")
        for r in res:
            f.write("    {%s},\n" % ", ".join(cf(v) for v in r))
        f.write("};\n\n")
        f.write(f"static const uint8_t HT_TD_FRAMES[{len(frames)}][{W * H}] = {{\n")
        for fr in frames:
            flat = fr.reshape(-1)
            f.write("  {")
            for i in range(0, len(flat), 32):
                f.write(",".join(str(int(v)) for v in flat[i:i + 32]))
                f.write(",\n   " if i + 32 < len(flat) else "")
            f.write("},\n")
        f.write("};\n\n#endif\n")
    kb = len(frames) * W * H / 1024
    print(f"{args.out} yazildi: kareler {kb:.0f} KB flash")


if __name__ == "__main__":
    main()
