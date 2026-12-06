"""Sentetik sahne ureticisi: kesin dogru cevabi (ground truth) bilinen diziler.

Dokulu arka plan uzerinde dokulu, dairesel bir hedef. Hedef hareket eder,
buyur/kuculur, doner; kamera titrer; hedef bir sure kaybolabilir.
Kamera hareketi, gurultulu bir "jiroskop" okumasi olarak da verilir.
"""
from dataclasses import dataclass

import numpy as np

from .blocks import sample

H, W = 240, 320
MARGIN = 64


@dataclass
class Scenario:
    name: str
    n_frames: int = 300
    size: float = 32.0          # hedef capi (olcek 1'de, piksel)
    speed: float = 1.5          # hedefin tepe hizi (piksel/kare)
    scale_amp: float = 0.0      # log-olcek genligi (0.45 -> ~0.64x..1.57x)
    rot_amp: float = 0.0        # donus genligi (radyan)
    shake: float = 0.0          # kamera titresimi, kare basina std (piksel)
    occl: tuple = None          # (baslangic, uzunluk): hedef gorunmez
    noise: float = 0.02         # sensor gurultusu std
    gyro_noise: float = 0.3     # jiroskop okuma hatasi std (piksel)


SCENARIOS = [
    Scenario("easy", speed=1.0),
    Scenario("scale_rot", speed=1.0, scale_amp=0.45, rot_amp=0.6),
    Scenario("shake", shake=3.0),
    Scenario("shake_scale_rot", shake=3.0, scale_amp=0.45, rot_amp=0.6),
    Scenario("occlusion", shake=1.0, occl=(120, 20)),
    # zorlayici sahneler: dogrulugun doyuma ulasmamasi icin
    Scenario("fast", speed=4.0, shake=3.0, scale_amp=0.45, rot_amp=0.6),
    Scenario("long_occlusion", speed=2.5, shake=3.0, occl=(100, 60)),
]


@dataclass
class Sequence:
    frames: np.ndarray    # (n, H, W) float32, 0..1
    gt: np.ndarray        # (n, 4): cx, cy, w, h
    visible: np.ndarray   # (n,) bool
    ego: np.ndarray       # (n, 2): kamera kaynakli goruntu kaymasi (olculen)


def _smooth_noise(rng, h, w, cell):
    g = rng.random((h // cell + 3, w // cell + 3))
    Y, X = np.mgrid[0:h, 0:w]
    return sample(g, X / cell, Y / cell)


def texture(rng, h, w, cells=(3, 6, 12, 24)):
    t = sum(_smooth_noise(rng, h, w, c) for c in cells)
    return (t - t.min()) / (t.max() - t.min())


def generate(sc: Scenario, seed=0) -> Sequence:
    rng = np.random.default_rng(seed)
    n = sc.n_frames
    big = 0.3 + 0.4 * texture(rng, H + 2 * MARGIN, W + 2 * MARGIN)
    ts = 48
    tex = 0.1 + 0.8 * texture(rng, ts, ts, cells=(3, 6, 12))

    t = np.arange(n)
    ax, ay = 85.0, 50.0
    wx = W / 2 + ax * np.sin(sc.speed / ax * t + rng.uniform(0, 6.28))
    wy = H / 2 + ay * np.sin(sc.speed / ay * 0.8 * t + rng.uniform(0, 6.28))
    scale = np.exp(sc.scale_amp * np.sin(2 * np.pi * t / 220.0))
    theta = sc.rot_amp * np.sin(2 * np.pi * t / 170.0)

    cam = np.zeros((n, 2))
    if sc.shake > 0:
        pan = 30.0 * np.stack([np.sin(2 * np.pi * t / 210.0), np.sin(2 * np.pi * t / 260.0 + 1.0)], 1)
        cam = pan + np.clip(rng.normal(0, sc.shake, (n, 2)), -3 * sc.shake, 3 * sc.shake)
    ego = np.zeros((n, 2))
    ego[1:] = -(cam[1:] - cam[:-1]) + rng.normal(0, sc.gyro_noise, (n - 1, 2))

    visible = np.ones(n, dtype=bool)
    if sc.occl:
        visible[sc.occl[0]:sc.occl[0] + sc.occl[1]] = False

    Y, X = np.mgrid[0:H, 0:W].astype(float)
    frames = np.empty((n, H, W), dtype=np.float32)
    gt = np.empty((n, 4))
    R = sc.size / 2
    for i in range(n):
        f = sample(big, X + MARGIN + cam[i, 0], Y + MARGIN + cam[i, 1])
        tx, ty = wx[i] - cam[i, 0], wy[i] - cam[i, 1]
        s, th = scale[i], theta[i]
        if visible[i]:
            half = int(R * s) + 4
            x0, x1 = max(0, int(tx) - half), min(W, int(tx) + half + 1)
            y0, y1 = max(0, int(ty) - half), min(H, int(ty) + half + 1)
            dx = X[y0:y1, x0:x1] - tx
            dy = Y[y0:y1, x0:x1] - ty
            c, sn = np.cos(th), np.sin(th)
            u = (c * dx + sn * dy) / s
            v = (-sn * dx + c * dy) / s
            alpha = np.clip((R - np.hypot(u, v)) * s / 1.5 + 0.5, 0, 1)
            tv = sample(tex, (u / sc.size + 0.5) * (ts - 1), (v / sc.size + 0.5) * (ts - 1))
            f[y0:y1, x0:x1] = f[y0:y1, x0:x1] * (1 - alpha) + tv * alpha
        f = f + rng.normal(0, sc.noise, f.shape)
        frames[i] = np.clip(f, 0, 1)
        gt[i] = (tx, ty, sc.size * s, sc.size * s)
    return Sequence(frames, gt, visible, ego)
