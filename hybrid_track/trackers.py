"""Kademeli takipci ve karsilastirma tabanlari.

Tek sinif, bayraklarla farkli yapilara donusur; boylece hepsi ayni maliyet
modeli ve ayni yapi taslariyla olculur:

  mosse        : her karede duz MOSSE (olcek/donus yok, hareket modeli yok)
  full         : her karede MOSSE + log-polar + Kalman
  full+gyro    : ustteki + jiroskop ileri beslemesi
  tiered       : kademeli (ucuz kontrol -> tam korelasyon -> genis arama)
  tiered+gyro  : kademeli + jiroskop ileri beslemesi
  *+anchor     : guven ilk karede egitilip hic guncellenmeyen 'capa' filtresiyle
                 olculur; takip filtresi yalnizca capa guveni yuksekken guncellenir;
                 kayipta arama her karede sabit butceyle spiral seklinde ilerler
"""
import copy
from dataclasses import dataclass

import numpy as np

from .blocks import FeatMosse, Fovea, Kalman2D, LogPolar, Mosse, parabolic
from .ops import ELEM, OpCounter


@dataclass
class Params:
    size: int = 64          # fovea kenari (piksel)
    pad: float = 2.0        # pencere / hedef orani
    sad_radius: int = 2     # kademe 0 arama yaricapi (fovea pikseli)
    sad_tau: float = 0.45   # kademe 0 kabul esigi (normalize ortalama mutlak fark)
    max_skip: int = 10      # ust uste en fazla kac kare kademe 0'da kalinir
    psr_tau: float = 7.0    # kademe 1 kabul esigi (tepe/yan lob orani)
    psr_reacq: float = 9.0  # kademe 2 yeniden kilitlenme esigi
    tmpl_lr: float = 0.05   # sablon guncelleme hizi
    gain: float = 0.6       # olcek/donus duzeltme kazanci
    lp_quality: float = 0.3  # log-polar korelasyon katsayisi alt siniri
    align_k: float = 0.02   # sablon guncellemesi icin en fazla olcek hatasi
    align_phi: float = 0.03  # sablon guncellemesi icin en fazla aci hatasi (rad)
    # capa modu (anchor=True)
    a_upd: float = 7.0      # capa PSR bunun ustundeyse takip filtresi guncellenir
    # Not: a_lo/a_hi/n_lost ayni 12 OTB dizisinde secildi -> o dizilerdeki
    # sonuclar iyimser; baska veride dogrulanmasi gerekir.
    a_lo: float = 4.0       # capa PSR bunun altindaysa 'supheli' kare sayilir
    a_hi: float = 7.0       # aramada yeniden kilitlenme esigi (capa PSR)
    n_lost: int = 5         # ust uste kac supheli karede kayip ilan edilir
    search_budget: int = 2  # kayipta kare basina en fazla kac ek pencere
    scale_every: int = 1    # log-polar olcek/donus tahmini her kacinci kilitlenmede bir
    search: str = "grid"    # capasiz kayip aramasi: "grid" (eski, 8-24 pencere) |
    #                         "budget" (kare basina en fazla search_budget pencere, spiral)
    base_mode: str = "max"  # pencere olcusu: "max" = max(w, h) | "geo" = sqrt(w * h)
    antialias: bool = False  # seyreltilmis orneklemede k x k ortalama (ortusme onleme)
    features: str = "gray"  # korelasyon ozelligi: "gray" (ham piksel) | "grad" (gradyan)
    cell: int = 4           # "grad": hucre boyu (fovea pikseli)
    nbins: int = 8          # "grad": yonelim kutusu sayisi
    anchor_lr: float = 0.0  # capa guncelleme hizi (0 = hic guncellenmez);
    #                         yalnizca capa PSR >= a_hi olan karelerde uygulanir


CONFIGS = {
    "mosse": dict(gate=False, logpolar=False, motion=False, use_ego=False),
    "full": dict(gate=False, logpolar=True, motion=True, use_ego=False),
    "full+gyro": dict(gate=False, logpolar=True, motion=True, use_ego=True),
    "tiered": dict(gate=True, logpolar=True, motion=True, use_ego=False),
    "tiered+gyro": dict(gate=True, logpolar=True, motion=True, use_ego=True),
    "full+anchor": dict(gate=False, logpolar=True, motion=True, use_ego=False, anchor=True),
    "tiered+anchor": dict(gate=True, logpolar=True, motion=True, use_ego=False, anchor=True),
    "tiered+gyro+anchor": dict(gate=True, logpolar=True, motion=True, use_ego=True, anchor=True),
}


def _spiral(rings=3):
    """Halka halka dis offsetler: once 1. halkanin 8 noktasi, sonra 2. halkanin 16'si..."""
    out = []
    for r in range(1, rings + 1):
        for oy in range(-r, r + 1):
            for ox in range(-r, r + 1):
                if max(abs(ox), abs(oy)) == r:
                    out.append((ox, oy))
    return out


class Tracker:
    def __init__(self, params=None, gate=True, logpolar=True, motion=True, use_ego=False,
                 anchor=False):
        self.p = params or Params()
        self.gate = gate
        self.logpolar = logpolar
        self.motion = motion
        self.use_ego = use_ego
        self.anchor_mode = anchor
        self.spiral = _spiral()
        self.ops = OpCounter()
        self.fovea = Fovea(self.p.size, self.p.pad, self.p.antialias)
        if self.p.features == "grad":
            self.mosse = FeatMosse(self.p.size, cell=self.p.cell, nbins=self.p.nbins)
        else:
            self.mosse = Mosse(self.p.size)
        self.lp = LogPolar(self.p.size)

    # ---- kurulum -------------------------------------------------------
    def init(self, frame, box):
        """box = (cx, cy, w, h): hedef kullanici tarafindan bir kez isaretlenir."""
        cx, cy, w, h = box
        self.base = max(w, h) if self.p.base_mode == "max" else float(np.sqrt(w * h))
        self.w0, self.h0 = w, h
        self.scale, self.theta = 1.0, 0.0
        self.cx, self.cy = cx, cy
        self.kf = Kalman2D(cx, cy)
        rng = np.random.default_rng(0)
        P = self._extract(frame, cx, cy)
        patches = [P]
        for _ in range(7):  # MOSSE'nin ilk egitimi: kucuk olcek/donus oynatmalari
            patches.append(self.fovea.extract(
                frame, cx, cy, rng.uniform(0.95, 1.05), rng.uniform(-0.1, 0.1),
                self.base, self.ops))
        self.mosse.init(patches, self.ops)
        self.T = P.copy()
        self.FL = self.lp.spectrum(P, self.ops) if self.logpolar else None
        self.skips = 0
        self.lost = 0
        self.spiral_i = 0
        self.n_locks = 0
        if self.anchor_mode:
            self.anchor = copy.deepcopy(self.mosse)
            self.last_good = (cx, cy)
            self.conf_low = 0
            self.spiral_i = 0
        self.ops.end_frame()

    def _extract(self, frame, cx, cy):
        return self.fovea.extract(frame, cx, cy, self.scale, self.theta, self.base, self.ops)

    # ---- hareket modeli ------------------------------------------------
    def _predict(self, ego):
        if self.motion:
            self.kf.predict(ego, self.ops)
            return float(self.kf.x[0]), float(self.kf.x[1])
        return self.cx + ego[0], self.cy + ego[1]

    def _measure(self, x, y, relock=False):
        if self.motion:
            if relock:
                self.kf.reset(x, y)
            else:
                self.kf.update(x, y, self.ops)
        self.cx, self.cy = x, y

    # ---- kademe 0: ucuz yerel kontrol ----------------------------------
    def _sad_search(self, P):
        """Sablonun merkez blogunu +-r piksel icinde arar. Basarisizsa None."""
        r = self.p.sad_radius
        c = self.p.size // 2
        h = self.p.size // 4
        Tb = self.T[c - h:c + h, c - h:c + h]
        n = 2 * r + 1
        sads = np.empty((n, n))
        for iy in range(n):
            for ix in range(n):
                dy, dx = iy - r, ix - r
                blk = P[c - h + dy:c + h + dy, c - h + dx:c + h + dx]
                sads[iy, ix] = np.abs(blk - Tb).mean()
        self.ops.add(n * n * (2 * h) ** 2 * ELEM)
        iy, ix = np.unravel_index(np.argmin(sads), sads.shape)
        best = sads[iy, ix]
        # esik asildiysa ya da en iyi nokta arama sinirindaysa: emin degiliz
        if best > self.p.sad_tau or iy in (0, n - 1) or ix in (0, n - 1):
            return None
        du = (ix - r) + parabolic(sads[iy, ix - 1], best, sads[iy, ix + 1])
        dv = (iy - r) + parabolic(sads[iy - 1, ix], best, sads[iy + 1, ix])
        return float(du), float(dv), float(best)

    # ---- kademe 1: tam korelasyon + olcek/donus ------------------------
    def _lock(self, frame, wx, wy, du, dv, relock=False):
        dx, dy = self.fovea.to_frame(du, dv, self.scale, self.theta, self.base)
        mx, my = wx + dx, wy + dy
        self._measure(mx, my, relock)
        P2 = self._extract(frame, mx, my)
        aligned = True
        self.n_locks += 1
        do_scale = self.logpolar and (relock or self.n_locks % self.p.scale_every == 0)
        if do_scale:
            FLc = self.lp.spectrum(P2, self.ops)
            k, phi, q = self.lp.register(FLc, self.FL, self.ops)
            if q >= self.p.lp_quality:
                self.scale = float(np.clip(self.scale * k ** self.p.gain, 0.2, 5.0))
                self.theta += self.p.gain * phi
                aligned = abs(k - 1) < self.p.align_k and abs(phi) < self.p.align_phi
            else:
                aligned = False
        F2 = self.mosse.spectrum(P2, self.ops)
        trust = True
        if self.anchor_mode:
            # guven: hedefin ILK gorunusune benzerlik (kayan modele degil)
            _, _, apsr = self.anchor.respond_F(F2, self.ops)
            trust = apsr >= self.p.a_upd
            if self.p.anchor_lr > 0 and apsr >= self.p.a_hi:
                self.anchor.lr = self.p.anchor_lr
                self.anchor.update_F(F2, self.ops)
            if trust:
                self.last_good = (mx, my)
                self.conf_low = 0
            elif apsr < self.p.a_lo:
                self.conf_low += 1
        if trust:
            self.mosse.update_F(F2, self.ops)
        if do_scale and aligned and trust:
            self.FL = (1 - self.p.tmpl_lr) * self.FL + self.p.tmpl_lr * FLc
        if aligned and trust:
            self.T = (1 - self.p.tmpl_lr) * self.T + self.p.tmpl_lr * P2
        self.skips = 0
        self.lost = 0

    # ---- capa modu: kayip ilani ve butceli arama -----------------------
    def _declare_lost(self):
        self.lost = 1
        self.spiral_i = 0

    def _budgeted_search(self, frame, px, py):
        """Tahmin edilen konum + spiralde siradaki 'search_budget' pencere, capa filtresiyle.

        Arama merkezi Kalman tahminidir: hedef saklandiginda da hareketini
        surdurdugu varsayilir; hiz her kayip karede sonumlenir.
        """
        gx, gy = px, py
        if self.motion:
            self.kf.x[2:] *= 0.95
        sp = self.p.size / 3
        cand = [(0, 0)]
        for _ in range(self.p.search_budget):
            cand.append(self.spiral[self.spiral_i % len(self.spiral)])
            self.spiral_i += 1
        best = None
        for ox, oy in cand:
            fx, fy = self.fovea.to_frame(ox * sp, oy * sp, self.scale, self.theta, self.base)
            wx, wy = gx + fx, gy + fy
            du, dv, apsr = self.anchor.respond(self._extract(frame, wx, wy), self.ops)
            if best is None or apsr > best[0]:
                best = (apsr, wx, wy, du, dv)
        if best[0] >= self.p.a_hi:
            # yeniden kilitlen: takip filtresini capadan yeniden baslat
            self.mosse = copy.deepcopy(self.anchor)
            self.conf_low = 0
            self._lock(frame, best[1], best[2], best[3], best[4], relock=True)
            return True
        self.lost += 1
        self.cx, self.cy = gx, gy
        return False

    # ---- kademe 2: genis arama -----------------------------------------
    def _budget_plain(self, frame, px, py, best):
        """Capasiz butceli arama: tahmin + spiralde siradaki 'search_budget' pencere.

        Takip filtresi kayipta guncellenmez (donuk), ayni filtreyle aranir.
        Kare basina maliyet en fazla 1 + search_budget korelasyon.
        """
        if self.lost == 0:
            self.spiral_i = 0
        sp = self.p.size / 3
        for _ in range(self.p.search_budget):
            ox, oy = self.spiral[self.spiral_i % len(self.spiral)]
            self.spiral_i += 1
            fx, fy = self.fovea.to_frame(ox * sp, oy * sp, self.scale, self.theta, self.base)
            wx, wy = px + fx, py + fy
            du, dv, psr = self.mosse.respond(self._extract(frame, wx, wy), self.ops)
            if psr > best[0]:
                best = (psr, wx, wy, du, dv)
        if best[0] >= self.p.psr_reacq:
            self._lock(frame, best[1], best[2], best[3], best[4], relock=True)
            return True
        self.lost += 1
        self.cx, self.cy = px, py
        if self.motion:
            self.kf.x[2:] *= 0.9
        return False

    def _reacquire(self, frame, px, py, best):
        """Tahmin cevresinde izgara taramasi. Ogrenen dogrulayici YOK (yer tutucu)."""
        g = 1 if self.lost < 5 else 2
        sp = self.p.size / 3
        for oy in range(-g, g + 1):
            for ox in range(-g, g + 1):
                if ox == 0 and oy == 0:
                    continue
                fx, fy = self.fovea.to_frame(ox * sp, oy * sp, self.scale, self.theta, self.base)
                wx, wy = px + fx, py + fy
                du, dv, psr = self.mosse.respond(self._extract(frame, wx, wy), self.ops)
                if psr > best[0]:
                    best = (psr, wx, wy, du, dv)
        if best[0] >= self.p.psr_reacq:
            self._lock(frame, best[1], best[2], best[3], best[4], relock=True)
            return True
        self.lost += 1
        self.cx, self.cy = px, py
        if self.motion:
            self.kf.x[2:] *= 0.9
        return False

    # ---- ana dongu -----------------------------------------------------
    def update(self, frame, ego=None):
        ego = ego if (self.use_ego and ego is not None) else (0.0, 0.0)
        px, py = self._predict(ego)
        P = self._extract(frame, px, py)
        tier = -1
        psr = None
        if self.gate and self.lost == 0 and self.skips < self.p.max_skip:
            hit = self._sad_search(P)
            if hit is not None:
                dx, dy = self.fovea.to_frame(hit[0], hit[1], self.scale, self.theta, self.base)
                self._measure(px + dx, py + dy)
                self.skips += 1
                tier = 0
        if tier < 0 and self.anchor_mode:
            if self.lost == 0:
                du, dv, psr = self.mosse.respond(P, self.ops)
                if psr >= self.p.psr_tau:
                    self._lock(frame, px, py, du, dv)
                else:  # emin degiliz: tahminle ilerle, guncelleme yok
                    self.cx, self.cy = px, py
                    self.conf_low += 1
                tier = 1
                if self.conf_low >= self.p.n_lost:
                    self._declare_lost()
            else:
                self._budgeted_search(frame, px, py)
                tier = 2
        if tier < 0:
            du, dv, psr = self.mosse.respond(P, self.ops)
            if self.lost == 0 and psr >= self.p.psr_tau:
                self._lock(frame, px, py, du, dv)
                tier = 1
            else:
                if self.p.search == "budget":
                    self._budget_plain(frame, px, py, (psr, px, py, du, dv))
                else:
                    self._reacquire(frame, px, py, (psr, px, py, du, dv))
                tier = 2
        box = (self.cx, self.cy, self.w0 * self.scale, self.h0 * self.scale)
        return box, {"tier": tier, "ops": self.ops.end_frame(), "lost": self.lost > 0, "psr": psr}


# Final yapi (gelistirme setinde 40 dizide secildi; bkz. README 'Yeniden kurulum'):
# normalize pencerede gri MOSSE + ucuz kademe 0 + kare basina 4 pencerelik butceli arama.
# Kalman, olcek tahmini ve capa YOK.
CORE_PARAMS = dict(search="budget", search_budget=4)
CONFIGS["core"] = dict(gate=True, logpolar=False, motion=False, use_ego=False)


def make(name, params=None):
    if name == "core" and params is None:
        params = Params(**CORE_PARAMS)
    return Tracker(params, **CONFIGS[name])
