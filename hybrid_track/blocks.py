"""Yapi taslari: ornekleme, fovea, MOSSE, log-polar hizalama, Kalman."""
import math

import numpy as np

from .ops import CDIV, CMUL, ELEM, KALMAN, SAMPLE, fft2_cost  # noqa: F401


def sample(img, X, Y):
    """Kenarlarda kirpilan bilineer ornekleme."""
    h, w = img.shape
    X = np.clip(X, 0, w - 1.001)
    Y = np.clip(Y, 0, h - 1.001)
    x0 = np.floor(X).astype(np.intp)
    y0 = np.floor(Y).astype(np.intp)
    fx = X - x0
    fy = Y - y0
    top = img[y0, x0] * (1 - fx) + img[y0, x0 + 1] * fx
    bot = img[y0 + 1, x0] * (1 - fx) + img[y0 + 1, x0 + 1] * fx
    return top * (1 - fy) + bot * fy


def normalize(p):
    return (p - p.mean()) / (p.std() + 1e-5)


def parabolic(vm, v0, vp):
    """Uc noktadan tepe/dip icin alt-piksel kaymasi (-0.5..0.5)."""
    d = vm - 2 * v0 + vp
    if abs(d) < 1e-12:
        return 0.0
    return float(np.clip(0.5 * (vm - vp) / d, -0.5, 0.5))


class Fovea:
    """Hedefin cevresinden sabit boyutlu (size x size) pencere ornekler.

    Pencere, hedefin olcegine ve donusune gore normalize edilir; hedef
    buyuse de kuculse de islenen piksel sayisi sabit kalir.
    Indeks size/2 tam olarak pencere merkezine karsilik gelir.
    """

    def __init__(self, size=64, pad=2.0, antialias=False):
        self.W = size
        self.pad = pad
        self.antialias = antialias
        u = np.arange(size) - size / 2
        self.U, self.V = np.meshgrid(u, u)

    def step(self, base, scale):
        """Bir fovea pikselinin kare uzerindeki karsiligi (piksel)."""
        return self.pad * base * scale / self.W

    def extract(self, frame, cx, cy, scale, theta, base, ops):
        """Kare seyreltilerek orneklendiginde (adim > 1.5 piksel) her fovea pikseli
        k x k alt ornegin ortalamasidir (k = 2 veya 3): ortusmeyi (aliasing) onler."""
        s = self.step(base, scale)
        c, sn = math.cos(theta), math.sin(theta)
        k = 1
        if self.antialias and s > 1.5:
            k = 2 if s <= 2.5 else 3
        acc = 0.0
        for j in range(k):
            for i in range(k):
                ou = (i + 0.5) / k - 0.5
                ov = (j + 0.5) / k - 0.5
                U, V = self.U + ou, self.V + ov
                X = cx + s * (c * U - sn * V)
                Y = cy + s * (sn * U + c * V)
                acc = acc + sample(frame, X, Y)
        ops.add((k * k * SAMPLE + (k * k - 1) + 2 * ELEM) * self.W * self.W)
        return normalize(acc / (k * k))

    def to_frame(self, du, dv, scale, theta, base):
        """Fovea uzayindaki kaymayi kare uzayina cevirir."""
        s = self.step(base, scale)
        c, sn = math.cos(theta), math.sin(theta)
        return s * (c * du - sn * dv), s * (sn * du + c * dv)


class Mosse:
    """MOSSE korelasyon filtresi (Bolme vd., 2010), tek kanal, gri."""

    def __init__(self, size=64, sigma=2.0, lr=0.1, lam=0.1):
        self.W = size
        self.lr = lr
        self.lam = lam
        self.win = np.outer(np.hanning(size), np.hanning(size))
        y, x = np.mgrid[0:size, 0:size]
        c = size // 2
        self.G = np.fft.fft2(np.exp(-((x - c) ** 2 + (y - c) ** 2) / (2 * sigma ** 2)))
        self.A = None
        self.B = None

    def spectrum(self, patch, ops):
        ops.add(ELEM * self.W * self.W + fft2_cost(self.W, self.W))
        return np.fft.fft2(patch * self.win)

    def init(self, patches, ops):
        self.A = np.zeros((self.W, self.W), dtype=complex)
        self.B = np.zeros((self.W, self.W), dtype=complex)
        for p in patches:
            F = self.spectrum(p, ops)
            self.A += self.G * np.conj(F)
            self.B += F * np.conj(F)
        self.A /= len(patches)
        self.B /= len(patches)

    def respond(self, patch, ops):
        """(du, dv, psr): hedefin pencere merkezine gore kaymasi ve tepe kalitesi."""
        return self.respond_F(self.spectrum(patch, ops), ops)

    def respond_F(self, F, ops):
        """respond(), spektrumu onceden hesaplanmis yama icin."""
        W = self.W
        R = np.real(np.fft.ifft2(self.A / (self.B + self.lam) * F))
        ops.add((CDIV + CMUL) * W * W + fft2_cost(W, W) + 3 * ELEM * W * W)
        py, px = np.unravel_index(np.argmax(R), R.shape)
        peak = R[py, px]
        mask = np.ones_like(R, dtype=bool)
        mask[max(0, py - 5):py + 6, max(0, px - 5):px + 6] = False
        side = R[mask]
        psr = float((peak - side.mean()) / (side.std() + 1e-6))
        du = px - W // 2
        dv = py - W // 2
        if 0 < px < W - 1:
            du += parabolic(R[py, px - 1], peak, R[py, px + 1])
        if 0 < py < W - 1:
            dv += parabolic(R[py - 1, px], peak, R[py + 1, px])
        return float(du), float(dv), psr

    def update(self, patch, ops):
        self.update_F(self.spectrum(patch, ops), ops)

    def update_F(self, F, ops):
        ops.add(2 * CMUL * self.W * self.W)
        self.A = (1 - self.lr) * self.A + self.lr * self.G * np.conj(F)
        self.B = (1 - self.lr) * self.B + self.lr * F * np.conj(F)


def grad_features(p, cell, nbins, ops):
    """Ucuz HOG benzeri ozellik: (nbins yonelim + 1 parlaklik) kanal, hucre ortalamali.

    Mikrodenetleyici dostu varsayimlar (maliyet modelinde):
      - buyukluk |gx|+|gy| (karekok yok), yonelim kucuk bir arama tablosuyla
      - iki komsu kutuya dogrusal paylastirma, hucre basina L2 normalizasyon
    Cikti: (nbins+1, H/cell, W/cell)
    """
    H, W = p.shape
    gx = np.zeros_like(p)
    gy = np.zeros_like(p)
    gx[:, 1:-1] = p[:, 2:] - p[:, :-2]
    gy[1:-1, :] = p[2:, :] - p[:-2, :]
    mag = np.abs(gx) + np.abs(gy)
    ang = np.arctan2(gy, gx) % (2 * np.pi)          # isaretli yonelim
    pos = ang / (2 * np.pi) * nbins
    b0 = np.floor(pos).astype(np.intp) % nbins
    w1 = pos - np.floor(pos)
    b1 = (b0 + 1) % nbins
    h, w = H // cell, W // cell
    out = np.zeros((nbins + 1, h, w))
    yy = np.repeat(np.arange(h), cell)[:, None] * np.ones((1, W), dtype=np.intp)
    xx = np.ones((H, 1), dtype=np.intp) * np.repeat(np.arange(w), cell)[None, :]
    np.add.at(out, (b0, yy, xx), mag * (1 - w1))
    np.add.at(out, (b1, yy, xx), mag * w1)
    out[:nbins] /= np.sqrt((out[:nbins] ** 2).sum(0, keepdims=True)) + 1e-3
    out[nbins] = p.reshape(h, cell, w, cell).mean(axis=(1, 3)) * 0.5
    # piksel basina: gradyan 2, buyukluk 2, yonelim tablosu ~6, paylastirma 4,
    # birikim 4, parlaklik 1  ~ 19; hucre basina normalizasyon ~ 3*nbins + 8
    ops.add(19 * H * W + (3 * nbins + 8) * h * w)
    return out


class FeatMosse:
    """Cok kanalli MOSSE (dogrusal DCF): H_c = A_c / (sum_k B_k + lam).

    Ayni arayuz: spectrum / respond / respond_F / update / update_F / init.
    Kaymalar fovea pikseli cinsinden dondurulur.
    """

    def __init__(self, size=64, cell=4, nbins=8, lr=0.1, lam=0.01, sigma_px=3.2):
        self.W = size
        self.cell = cell
        self.nbins = nbins
        self.n = size // cell
        self.lr = lr
        self.lam = lam
        n = self.n
        self.win = np.outer(np.hanning(n), np.hanning(n))
        s = sigma_px / cell
        y, x = np.mgrid[0:n, 0:n]
        c = n // 2
        self.G = np.fft.fft2(np.exp(-((x - c) ** 2 + (y - c) ** 2) / (2 * s ** 2)))
        self.excl = max(1, int(round(5 / cell)))
        self.A = None
        self.B = None
        self.Hf = None

    def spectrum(self, patch, ops):
        f = grad_features(patch, self.cell, self.nbins, ops)
        C, n = f.shape[0], self.n
        ops.add(C * (ELEM * n * n + fft2_cost(n, n)))
        return np.fft.fft2(f * self.win[None], axes=(1, 2))

    def _refresh(self, ops):
        C, n = self.A.shape[0], self.n
        ops.add(C * CDIV * n * n)
        self.Hf = self.A / (self.B[None] + self.lam)

    def init(self, patches, ops):
        Fs = [self.spectrum(p, ops) for p in patches]
        self.A = np.mean([self.G[None] * np.conj(F) for F in Fs], axis=0)
        self.B = np.mean([np.real(F * np.conj(F)).sum(0) for F in Fs], axis=0)
        self._refresh(ops)

    def respond(self, patch, ops):
        return self.respond_F(self.spectrum(patch, ops), ops)

    def respond_F(self, F, ops):
        C, n = F.shape[0], self.n
        R = np.real(np.fft.ifft2((self.Hf * F).sum(0)))
        ops.add(C * (CMUL + 2) * n * n + fft2_cost(n, n) + 3 * ELEM * n * n)
        py, px = np.unravel_index(np.argmax(R), R.shape)
        peak = R[py, px]
        e = self.excl
        mask = np.ones_like(R, dtype=bool)
        mask[max(0, py - e):py + e + 1, max(0, px - e):px + e + 1] = False
        side = R[mask]
        psr = float((peak - side.mean()) / (side.std() + 1e-6))
        du = px - n // 2
        dv = py - n // 2
        if 0 < px < n - 1:
            du += parabolic(R[py, px - 1], peak, R[py, px + 1])
        if 0 < py < n - 1:
            dv += parabolic(R[py - 1, px], peak, R[py + 1, px])
        return float(du * self.cell), float(dv * self.cell), psr

    def update(self, patch, ops):
        self.update_F(self.spectrum(patch, ops), ops)

    def update_F(self, F, ops):
        C, n = F.shape[0], self.n
        ops.add(3 * C * CMUL * n * n)
        self.A = (1 - self.lr) * self.A + self.lr * self.G[None] * np.conj(F)
        self.B = (1 - self.lr) * self.B + self.lr * np.real(F * np.conj(F)).sum(0)
        self._refresh(ops)


class LogPolar:
    """Pencereyi log-polar izgaraya tasir; olcek ve donus kaymaya donusur."""

    def __init__(self, size=64, nr=64, na=64, r_min=4.0, r_max=24.0):
        self.nr = nr
        self.na = na
        self.ratio = r_max / r_min
        r = r_min * self.ratio ** (np.arange(nr) / nr)
        a = np.arange(na) * 2 * np.pi / na
        R, A = np.meshgrid(r, a, indexing="ij")
        c = size // 2
        self.X = c + R * np.cos(A)
        self.Y = c + R * np.sin(A)
        self.win = np.hanning(nr)[:, None] * np.ones((1, na))

    def spectrum(self, patch, ops):
        n = self.nr * self.na
        ops.add((SAMPLE + 3 * ELEM) * n + fft2_cost(self.nr, self.na))
        return np.fft.fft2(normalize(sample(patch, self.X, self.Y)) * self.win)

    def register(self, F_cur, F_ref, ops, max_dr=4, max_da=6):
        """(k, phi, kalite): cur, ref'e gore k kat buyuk ve phi radyan donmus."""
        # Duz capraz korelasyon kullanilir. Faz korelasyonu (spektrumu beyazlatma)
        # denendi: ortak pencere yapisi sifir kaymada sahte tepe uretiyor ve
        # alt-piksel hatasi ~3 kat buyuyor.
        n = self.nr * self.na
        ops.add((CMUL + 2 * ELEM) * n + fft2_cost(self.nr, self.na))
        r = np.real(np.fft.ifft2(F_cur * np.conj(F_ref)))
        # sadece kucuk kaymalara bak (kareler arasi degisim kucuktur)
        rr = np.arange(-max_dr, max_dr + 1)
        aa = np.arange(-max_da, max_da + 1)
        sub = r[np.ix_(rr % self.nr, aa % self.na)]
        iy, ix = np.unravel_index(np.argmax(sub), sub.shape)
        peak = sub[iy, ix]
        dr = float(rr[iy])
        da = float(aa[ix])
        if 0 < iy < sub.shape[0] - 1:
            dr += parabolic(sub[iy - 1, ix], peak, sub[iy + 1, ix])
        if 0 < ix < sub.shape[1] - 1:
            da += parabolic(sub[iy, ix - 1], peak, sub[iy, ix + 1])
        k = self.ratio ** (dr / self.nr)
        phi = da * 2 * np.pi / self.na
        # normalize korelasyon katsayisi (-1..1), Parseval ile
        energy = math.sqrt(float(np.sum(np.abs(F_cur) ** 2) * np.sum(np.abs(F_ref) ** 2)))
        quality = float(peak * n / (energy + 1e-9))
        return k, phi, quality


class Kalman2D:
    """Sabit hizli model: durum [x, y, vx, vy], olcum [x, y]."""

    def __init__(self, x, y, q=0.5, r=0.25):
        self.x = np.array([x, y, 0.0, 0.0])
        self.P = np.diag([1.0, 1.0, 9.0, 9.0])
        self.F = np.array([[1, 0, 1, 0], [0, 1, 0, 1], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=float)
        self.H = np.array([[1, 0, 0, 0], [0, 1, 0, 0]], dtype=float)
        self.Q = q * np.diag([0.25, 0.25, 1.0, 1.0])
        self.R = r * np.eye(2)

    def predict(self, ego, ops):
        """ego: kameranin kendi hareketinden gelen goruntu kaymasi (bilinen girdi)."""
        ops.add(KALMAN // 2)
        self.x = self.F @ self.x
        self.x[0] += ego[0]
        self.x[1] += ego[1]
        self.P = self.F @ self.P @ self.F.T + self.Q

    def update(self, zx, zy, ops):
        ops.add(KALMAN // 2)
        y = np.array([zx, zy]) - self.H @ self.x
        S = self.H @ self.P @ self.H.T + self.R
        K = self.P @ self.H.T @ np.linalg.inv(S)
        self.x = self.x + K @ y
        self.P = (np.eye(4) - K @ self.H) @ self.P

    def reset(self, x, y):
        self.x = np.array([x, y, 0.0, 0.0])
        self.P = np.diag([1.0, 1.0, 9.0, 9.0])
