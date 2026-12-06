"""Gercek video dizileri: OTB bicimi (img/*.jpg + groundtruth_rect.txt).

Gercek videoda jiroskop yok. Yerine iki secenek var:
  - gorsel ego: ardisik karelerin kucultulmus hallerinden faz korelasyonuyla
    kamera kaymasi tahmini. Maliyeti islem sayacina EKLENIR (bedava degil).
  - ego yok: takipci yalnizca kendi hareket modeline guvenir.
"""
import glob
import os
import re

import cv2
import numpy as np

from .blocks import parabolic, sample
from .ops import CMUL, ELEM, SAMPLE, fft2_cost
from .synth import Sequence


def _read_gt(path):
    rows = []
    with open(path) as f:
        for line in f:
            vals = [float(v) for v in re.split(r"[,\s]+", line.strip()) if v]
            if len(vals) >= 4:
                rows.append(vals[:4])
    gt = np.array(rows)
    # [x, y, w, h] (sol ust kose, 1 tabanli) -> [cx, cy, w, h] (0 tabanli)
    return np.stack([gt[:, 0] - 1 + gt[:, 2] / 2, gt[:, 1] - 1 + gt[:, 3] / 2, gt[:, 2], gt[:, 3]], 1)


class LazyFrames:
    """Kareleri bellekte tutmaz; her erisimde diskten gri olarak okur (0..1 float32).

    Uzun diziler (2000 kare, 640x480) bellege sigmadigi icin.
    """

    def __init__(self, paths):
        self.paths = list(paths)
        h, w = cv2.imread(self.paths[0], cv2.IMREAD_GRAYSCALE).shape
        self.shape = (len(self.paths), h, w)

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        im = cv2.imread(self.paths[i], cv2.IMREAD_GRAYSCALE)
        return im.astype(np.float32) / 255.0


def load_otb(seq_dir, max_frames=None):
    """seq_dir: icinde img/ ve groundtruth_rect*.txt olan klasor. Kareler tembel okunur."""
    gts = sorted(glob.glob(os.path.join(seq_dir, "groundtruth_rect*.txt")))
    if not gts:
        raise FileNotFoundError(f"{seq_dir}: groundtruth_rect.txt yok")
    gt = _read_gt(gts[0])
    imgs = sorted(glob.glob(os.path.join(seq_dir, "img", "*.jpg")))
    n = min(len(imgs), len(gt))
    if max_frames:
        n = min(n, max_frames)
    frames = LazyFrames(imgs[:n])
    gt = gt[:n]
    # OTB'de hedef gorunmezken kutu 0 ya da NaN yazilir
    visible = np.isfinite(gt).all(1) & (gt[:, 2] > 1) & (gt[:, 3] > 1)
    return Sequence(frames, gt, visible, np.zeros((n, 2)))


class VisualEgo:
    """Tum karenin N x N kucultulmus halinde faz korelasyonu ile kamera kaymasi.

    Hedef karenin buyuk bolumunu kapliyorsa tahmin hedefin kendi hareketine
    kayar; bu bilinen bir zayiflik.
    """

    def __init__(self, n=64):
        self.n = n
        self.win = np.outer(np.hanning(n), np.hanning(n))
        self.prev = None

    def _spec(self, frame, ops):
        h, w = frame.shape
        u = (np.arange(self.n) + 0.5) * w / self.n
        v = (np.arange(self.n) + 0.5) * h / self.n
        U, V = np.meshgrid(u, v)
        p = sample(frame, U, V)
        p = (p - p.mean()) * self.win
        ops.add((SAMPLE + 2 * ELEM) * self.n ** 2 + fft2_cost(self.n, self.n))
        return np.fft.fft2(p), w / self.n, h / self.n

    def step(self, frame, ops):
        F, sx, sy = self._spec(frame, ops)
        if self.prev is None:
            self.prev = F
            return 0.0, 0.0
        C = F * np.conj(self.prev)
        C /= np.abs(C) + 1e-9
        r = np.real(np.fft.ifft2(C))
        ops.add((CMUL + 12) * self.n ** 2 + fft2_cost(self.n, self.n))
        self.prev = F
        py, px = np.unravel_index(np.argmax(r), r.shape)
        n = self.n
        dx = px if px < n // 2 else px - n
        dy = py if py < n // 2 else py - n
        dx += parabolic(r[py, (px - 1) % n], r[py, px], r[py, (px + 1) % n])
        dy += parabolic(r[(py - 1) % n, px], r[py, px], r[(py + 1) % n, px])
        return float(dx * sx), float(dy * sy)
