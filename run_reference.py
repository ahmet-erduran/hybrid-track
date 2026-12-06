"""Dis referans: OpenCV'nin hazir takipcileri, run_real.py ile ayni metriklerle.

opencv-contrib-python gerektirir (KCF, CSRT, MOSSE). Sistem OpenCV'sini bozmamak
icin ayri bir sanal ortamda calistirilir:
    <venv>\\Scripts\\python run_reference.py --data data\\otb_val

Notlar:
  - Referanslar renkli kareyle calisir (OTB'deki olagan kullanim); bizim takipci gri.
  - Islem sayisi olculemez (C++); yalnizca ms/kare verilir, Python'daki bizim
    takipciyle karsilastirilamaz.
  - Takipci 'basarisiz' derse son kutu raporlanir (olagan OTB protokolu).
"""
import argparse
import csv
import glob
import os
import time

import cv2
import numpy as np

from hybrid_track.real import _read_gt
from run_benchmark import iou

TRACKERS = {
    "cv_mosse": lambda: cv2.legacy.TrackerMOSSE_create(),
    "cv_kcf": lambda: cv2.TrackerKCF_create(),
    "cv_csrt": lambda: cv2.TrackerCSRT_create(),
}


def run_seq(make, seq_dir):
    gt = _read_gt(sorted(glob.glob(os.path.join(seq_dir, "groundtruth_rect*.txt")))[0])
    imgs = sorted(glob.glob(os.path.join(seq_dir, "img", "*.jpg")))
    n = min(len(imgs), len(gt))
    visible = np.isfinite(gt).all(1) & (gt[:, 2] > 1) & (gt[:, 3] > 1)
    trk = make()
    f0 = cv2.imread(imgs[0])
    cx, cy, w, h = gt[0]
    trk.init(f0, (int(round(cx - w / 2)), int(round(cy - h / 2)), int(round(w)), int(round(h))))
    last = tuple(gt[0])
    ious, errs, t = [], [], 0.0
    for i in range(1, n):
        f = cv2.imread(imgs[i])
        t0 = time.perf_counter()
        ok, b = trk.update(f)
        t += time.perf_counter() - t0
        if ok:
            last = (b[0] + b[2] / 2, b[1] + b[3] / 2, b[2], b[3])
        if visible[i]:
            ious.append(iou(last, gt[i]))
            errs.append(np.hypot(last[0] - gt[i][0], last[1] - gt[i][1]))
    ious, errs = np.array(ious), np.array(errs)
    return {
        "auc": float(np.mean([(ious > th).mean() for th in np.linspace(0, 1, 21)])),
        "success": float((ious >= 0.5).mean()),
        "p20": float((errs <= 20).mean()),
        "ms": 1000 * t / max(1, n - 1),
        "frames": n,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join("data", "otb"))
    ap.add_argument("--out", default="results_reference.csv")
    args = ap.parse_args()
    dirs = sorted(d for d in glob.glob(os.path.join(args.data, "*")) if os.path.isdir(d))
    rows = []
    for d in dirs:
        name = os.path.basename(d)
        line = f"{name:<14}"
        for tname, make in TRACKERS.items():
            r = run_seq(make, d)
            rows.append({"sequence": name, "config": tname, **{k: round(v, 4) for k, v in r.items()}})
            line += f"  {tname} AUC {r['auc']:.2f}"
        print(line, flush=True)
    print("\n== ORTALAMA (diziler esit agirlikli) ==")
    print(f"{'yapi':<10}{'AUC':>6}{'basari':>8}{'P@20':>7}{'ms/kare':>9}")
    for tname in TRACKERS:
        rs = [r for r in rows if r["config"] == tname]
        m = {k: np.mean([r[k] for r in rs]) for k in ("auc", "success", "p20", "ms")}
        print(f"{tname:<10}{m['auc']:>6.2f}{m['success']:>8.2f}{m['p20']:>7.2f}{m['ms']:>9.1f}")
    with open(args.out, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        wr.writeheader()
        wr.writerows(rows)
    print(f"\n{args.out} yazildi.")


if __name__ == "__main__":
    main()
