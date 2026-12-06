"""Gercek OTB dizilerinde takipci yapilarini karsilastirir.

Calistirma:
  python run_real.py --data data\\otb,data\\otb_val --configs mosse,mosse+gate --baseline mosse

Metrikler (OTB standardi):
  AUC     : basari egrisinin alti (IoU esigi 0..1), hedef gorunurken
  basari  : IoU >= 0.5 olan karelerin orani
  P@20    : merkez hatasi <= 20 piksel olan karelerin orani
  kislem  : kare basina ortalama islem (bin), ops.py maliyet modeline gore
  k0/k2   : ucuz kademe / arama-kayip kademesi karelerinin orani (%)

--baseline verilirse her yapi icin taban yapiya gore DIZI BAZINDA eslestirilmis AUC farki
ve standart hatasi yazilir. |fark| < ~2 SH ise fark gurultu sayilmalidir.

Gercek videoda jiroskop yok. "+vego" yapilari kamera hareketini goruntuden
tahmin eder (hybrid_track/real.py: VisualEgo); bu tahminin islemi de sayilir.
"""
import argparse
import csv
import glob
import os
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from hybrid_track.real import VisualEgo, load_otb
from hybrid_track.trackers import Params, Tracker
from run_benchmark import iou

_G = dict(gate=False, logpolar=False, motion=False, use_ego=False)
REAL_CONFIGS = {
    # --- basit cekirdek ve tek tek eklentiler (yeniden kurulum) ---
    "core": dict(_G, gate=True),                            # FINAL yapi
    "c-core-d": dict(_G),   # C kutuphanesi, double (c/ht_core.c)
    "c-core-f": dict(_G),   # C kutuphanesi, float, 8 bit kare
    "mosse": dict(_G),
    "mosse-pure": dict(_G),                                  # hic kayip demez
    "mosse+kalman": dict(_G, motion=True),
    "mosse+scale": dict(_G, logpolar=True),
    "mosse+gate": dict(_G, gate=True),
    "mosse+b2": dict(_G),
    "mosse+b4": dict(_G),
    "mosse+b8": dict(_G),
    "mosse+gate+b4": dict(_G, gate=True),
    "core+scale1": dict(_G, gate=True, logpolar=True),
    "core+scale5": dict(_G, gate=True, logpolar=True),
    "core+scale10": dict(_G, gate=True, logpolar=True),
    # --- onceki yapilar ---
    "full": dict(gate=False, logpolar=True, motion=True, use_ego=False),
    "full+vego": dict(gate=False, logpolar=True, motion=True, use_ego=True),
    "tiered": dict(gate=True, logpolar=True, motion=True, use_ego=False),
    "tiered+vego": dict(gate=True, logpolar=True, motion=True, use_ego=True),
    "full+anchor": dict(gate=False, logpolar=True, motion=True, use_ego=False, anchor=True),
    "tiered+anchor": dict(gate=True, logpolar=True, motion=True, use_ego=False, anchor=True),
    "tiered+anchor+grad": dict(gate=True, logpolar=True, motion=True, use_ego=False, anchor=True),
}
# bazi yapilar varsayilan olmayan parametrelerle calisir
CONFIG_PARAMS = {
    "core": dict(search="budget", search_budget=4),
    "mosse-pure": dict(psr_tau=0.0),
    "mosse+b2": dict(search="budget", search_budget=2),
    "mosse+b4": dict(search="budget", search_budget=4),
    "mosse+b8": dict(search="budget", search_budget=8),
    "mosse+gate+b4": dict(search="budget", search_budget=4),
    "core+scale1": dict(search="budget", search_budget=4, scale_every=1),
    "core+scale5": dict(search="budget", search_budget=4, scale_every=5),
    "core+scale10": dict(search="budget", search_budget=4, scale_every=10),
    "tiered+anchor+grad": dict(features="grad", base_mode="geo"),
}


def run_seq(name, seq, params=None):
    cfg = REAL_CONFIGS[name]
    if params is None and name in CONFIG_PARAMS:
        params = Params(**CONFIG_PARAMS[name])
    if name.startswith("c-core"):
        from hybrid_track.ctrack import CTracker
        trk = CTracker(name[-1])
    else:
        trk = Tracker(params, **cfg)
    ego_est = VisualEgo() if cfg["use_ego"] else None
    if ego_est:
        ego_est.step(seq.frames[0], trk.ops)
    trk.init(seq.frames[0], tuple(seq.gt[0]))
    ious, errs, ops, tiers = [], [], [], []
    for i in range(1, len(seq.frames)):
        ego = ego_est.step(seq.frames[i], trk.ops) if ego_est else None
        box, info = trk.update(seq.frames[i], ego)
        ops.append(info["ops"])
        tiers.append(info["tier"])
        if seq.visible[i]:
            g = seq.gt[i]
            ious.append(iou(box, g))
            errs.append(np.hypot(box[0] - g[0], box[1] - g[1]))
    ious, errs, tiers = np.array(ious), np.array(errs), np.array(tiers)
    th = np.linspace(0, 1, 21)
    return {
        "auc": float(np.mean([(ious > t).mean() for t in th])),
        "success": float((ious >= 0.5).mean()),
        "p20": float((errs <= 20).mean()),
        "kops": float(np.mean(ops) / 1000),
        "kops_max": float(np.max(ops) / 1000),
        "t0": float((tiers == 0).mean()),
        "t1": float((tiers == 1).mean()),
        "t2": float((tiers == 2).mean()),
        "frames": len(seq.frames),
    }


def _task(arg):
    d, cfg, overrides = arg
    params = None
    if overrides:
        params = Params(**{**CONFIG_PARAMS.get(cfg, {}), **overrides})
    r = run_seq(cfg, load_otb(d), params)
    return {"sequence": os.path.basename(d), "config": cfg, **{k: round(v, 4) for k, v in r.items()}}


def evaluate(data_dirs, configs, jobs=8, overrides=None):
    dirs = []
    for root in data_dirs:
        dirs += sorted(d for d in glob.glob(os.path.join(root, "*")) if os.path.isdir(d))
    if not dirs:
        raise SystemExit(f"{data_dirs} altinda dizi yok")
    tasks = [(d, c, overrides) for d in dirs for c in configs]
    if jobs > 1:
        with ProcessPoolExecutor(max_workers=jobs) as ex:
            rows = list(ex.map(_task, tasks, chunksize=1))
    else:
        rows = [_task(t) for t in tasks]
    return rows


def summarize(rows, configs, baseline=None):
    seqs = sorted({r["sequence"] for r in rows})
    by = {(r["sequence"], r["config"]): r for r in rows}
    print(f"\n== ORTALAMA ({len(seqs)} dizi, esit agirlikli) ==")
    head = f"{'yapi':<20}{'AUC':>6}{'basari':>8}{'P@20':>7}{'kislem':>9}{'en kotu':>9}{'k0%':>6}{'k2%':>6}"
    if baseline:
        head += f"   AUC farki ({baseline}'e gore)"
    print(head)
    out = {}
    for cfg in configs:
        rs = [by[(s, cfg)] for s in seqs]
        m = {k: float(np.mean([r[k] for r in rs])) for k in ("auc", "success", "p20", "kops", "t0", "t2")}
        m["kops_max"] = float(np.max([r["kops_max"] for r in rs]))
        line = (f"{cfg:<20}{m['auc']:>6.3f}{m['success']:>8.3f}{m['p20']:>7.3f}{m['kops']:>9.0f}"
                f"{m['kops_max']:>9.0f}{100 * m['t0']:>6.0f}{100 * m['t2']:>6.0f}")
        if baseline and cfg != baseline:
            d = np.array([by[(s, cfg)]["auc"] - by[(s, baseline)]["auc"] for s in seqs])
            se = d.std(ddof=1) / np.sqrt(len(d))
            m["diff"], m["se"] = float(d.mean()), float(se)
            line += f"   {d.mean():+.3f} +- {se:.3f}  (iyi/kotu dizi: {(d > 0.02).sum()}/{(d < -0.02).sum()})"
        print(line)
        out[cfg] = m
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join("data", "otb"),
                    help="virgulle ayrilmis veri klasorleri")
    ap.add_argument("--out", default="results_real.csv")
    ap.add_argument("--configs", default="mosse", help="virgulle ayrilmis yapi listesi")
    ap.add_argument("--baseline", default=None)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 4))
    args = ap.parse_args()
    configs = [c.strip() for c in args.configs.split(",") if c.strip()]
    if args.baseline and args.baseline not in configs:
        configs.insert(0, args.baseline)
    rows = evaluate([d.strip() for d in args.data.split(",")], configs, args.jobs)
    summarize(rows, configs, args.baseline)
    with open(args.out, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        wr.writeheader()
        wr.writerows(rows)
    print(f"\n{args.out} yazildi.")


if __name__ == "__main__":
    main()
