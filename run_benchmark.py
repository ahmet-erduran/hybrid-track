"""Sentetik sahnelerde takipci yapilarini karsilastirir.

Calistirma:  python run_benchmark.py            (5 sahne x 3 tohum x 5 yapi)
             python run_benchmark.py --seeds 1  (hizli deneme)

Cikti: ekrana tablo + results.csv
  basari   : hedef gorunurken IoU >= 0.5 olan karelerin orani
  IoU      : ortalama ortusme
  kislem   : kare basina ortalama islem (bin), ops.py'deki maliyet modeline gore
  k0/k1/k2 : karelerin kademelere dagilimi (%)
"""
import argparse
import csv
import time

import numpy as np

from hybrid_track.synth import SCENARIOS, generate
from hybrid_track.trackers import CONFIGS, make


def iou(a, b):
    ax0, ay0, ax1, ay1 = a[0] - a[2] / 2, a[1] - a[3] / 2, a[0] + a[2] / 2, a[1] + a[3] / 2
    bx0, by0, bx1, by1 = b[0] - b[2] / 2, b[1] - b[3] / 2, b[0] + b[2] / 2, b[1] + b[3] / 2
    iw = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    ih = max(0.0, min(ay1, by1) - max(ay0, by0))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter + 1e-9)


def run_one(name, seq, params=None):
    trk = make(name, params)
    trk.init(seq.frames[0], tuple(seq.gt[0]))
    ious, ops, tiers = [], [], []
    t0 = time.perf_counter()
    for i in range(1, len(seq.frames)):
        box, info = trk.update(seq.frames[i], seq.ego[i])
        ops.append(info["ops"])
        tiers.append(info["tier"])
        if seq.visible[i]:
            ious.append(iou(box, seq.gt[i]))
    ms = (time.perf_counter() - t0) * 1000 / (len(seq.frames) - 1)
    ious = np.array(ious)
    tiers = np.array(tiers)
    return {
        "success": float((ious >= 0.5).mean()),
        "iou": float(ious.mean()),
        "kops": float(np.mean(ops) / 1000),
        "t0": float((tiers == 0).mean()),
        "t1": float((tiers == 1).mean()),
        "t2": float((tiers == 2).mean()),
        "ms": ms,
    }


def sweep(n_seeds):
    """Kademe 0 esigi gevsedikce islem azalir; dogruluk ne zaman bozuluyor?"""
    from hybrid_track.trackers import Params
    names = ["shake_scale_rot", "fast"]
    seqs = {s.name: [generate(s, k) for k in range(n_seeds)] for s in SCENARIOS if s.name in names}
    print(f"{'sad_tau':>8}" + "".join(f"{n + ' basari':>24}{'kislem':>8}" for n in names))
    for tau in (0.25, 0.35, 0.45, 0.6, 0.8, 1.0):
        line = f"{tau:>8.2f}"
        for n in names:
            rs = [run_one("tiered+gyro", s, Params(sad_tau=tau)) for s in seqs[n]]
            line += f"{np.mean([r['success'] for r in rs]):>24.2f}{np.mean([r['kops'] for r in rs]):>8.0f}"
        print(line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--out", default="results.csv")
    ap.add_argument("--sweep", action="store_true",
                    help="tiered+gyro icin kademe 0 esigi (sad_tau) taramasi")
    args = ap.parse_args()
    if args.sweep:
        sweep(args.seeds)
        return

    rows = []
    for sc in SCENARIOS:
        seqs = [generate(sc, seed) for seed in range(args.seeds)]
        print(f"\n== {sc.name} ==")
        print(f"{'yapi':<13}{'basari':>8}{'IoU':>7}{'kislem':>9}{'k0%':>6}{'k1%':>6}{'k2%':>6}{'ms/kare':>9}")
        for name in CONFIGS:
            rs = [run_one(name, s) for s in seqs]
            m = {k: float(np.mean([r[k] for r in rs])) for k in rs[0]}
            print(f"{name:<13}{m['success']:>8.2f}{m['iou']:>7.2f}{m['kops']:>9.0f}"
                  f"{100 * m['t0']:>6.0f}{100 * m['t1']:>6.0f}{100 * m['t2']:>6.0f}{m['ms']:>9.2f}")
            rows.append({"scenario": sc.name, "config": name, **{k: round(v, 4) for k, v in m.items()}})

    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"\n{args.out} yazildi.")


if __name__ == "__main__":
    main()
