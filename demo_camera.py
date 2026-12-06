"""Canli demo: laptop kamerasiyla (ya da bir video/dizi ile) takipciyi dene.

Calistirma:
  python demo_camera.py                     kamera 0, yalnizca bizim takipci
  python demo_camera.py --compare           yaninda bir OpenCV takipcisi (mevcut olan)
  python demo_camera.py --compare csrt      belirli OpenCV takipcisi: mosse | kcf | csrt | mil
  python demo_camera.py --camera 1          baska kamera
  python demo_camera.py --python            C yerine Python surumu

Not: Standart OpenCV paketinde yalnizca MIL bulunur. MOSSE / KCF / CSRT icin
opencv-contrib-python kurulu bir ortam gerekir.

Kullanim:
  1. Goruntu canli akar. Takip edilecek nesnenin etrafina fareyle kutu cizin;
     fareyi biraktiginiz anda takip baslar (tusa basmaya gerek yok).
     Karsilastirma modunda kutuyu iki panelden birine cizebilirsiniz; ikisi de ayni
     kutuyla baslar.
  2. Takip sirasinda yeni bir kutu cizerseniz hedef degisir.
  3. Tuslar (pencere secili olmali):  r = takibi birak,  p = duraklat,  q / ESC = cik

Bizim kutunun rengi kademeyi gosterir:
  yesil  = kademe 0 (ucuz yol: sablon kucuk bir kaymayla eslesti)
  sari   = kademe 1 (tam korelasyon + ogrenme)
  kirmizi= kademe 2 (emin degil / kayip: cevrede ariyor, ogrenme durdu)

--video bir OTB dizisi klasoruyse, cikista gercek kutuya gore basari orani da yazilir.

Not: Bu yapi ('core') nesnenin NE oldugunu bilmez; yalnizca isaretlediginiz goruntu
parcasini takip eder. Kutu boyutu sabittir (olcek tahmini yok).
"""
import argparse
import glob
import os
import time

import cv2
import numpy as np

COLORS = {0: (0, 200, 0), 1: (0, 200, 255), 2: (0, 0, 255)}
NAMES = {0: "kademe 0 (hizli)", 1: "kademe 1 (tam)", 2: "kademe 2 (ariyor)"}
CV_COLOR = (255, 0, 255)


def make_tracker(use_python):
    if not use_python:
        try:
            from hybrid_track.ctrack import CTracker
            return CTracker("f"), "C (float)"
        except OSError:
            print("C kutuphanesi bulunamadi (c\\build.bat calistirilmamis); Python surumu kullaniliyor.")
    from hybrid_track.trackers import make
    return make("core"), "Python"


def _cv_factories():
    f = {}
    leg = getattr(cv2, "legacy", None)
    if leg is not None and hasattr(leg, "TrackerMOSSE_create"):
        f["mosse"] = leg.TrackerMOSSE_create
    if hasattr(cv2, "TrackerKCF_create"):
        f["kcf"] = cv2.TrackerKCF_create
    if hasattr(cv2, "TrackerCSRT_create"):
        f["csrt"] = cv2.TrackerCSRT_create
    if hasattr(cv2, "TrackerMIL_create"):
        f["mil"] = cv2.TrackerMIL_create
    return f


def pick_cv_tracker(name):
    """(fabrika, ad) dondurur; istenen yoksa mevcut olani secer ve nedenini yazar."""
    f = _cv_factories()
    if not f:
        raise SystemExit("Bu OpenCV kurulumunda hicbir takipci yok.")
    if name != "auto" and name in f:
        return f[name], name.upper()
    if name != "auto":
        print(f"OpenCV '{name}' bu kurulumda yok (opencv-contrib-python gerekir). "
              f"Mevcut olanlar: {', '.join(f)}.")
    for k in ("kcf", "csrt", "mosse", "mil"):
        if k in f:
            return f[k], k.upper()


class Source:
    """Kamera, video dosyasi ya da OTB goruntu klasoru (img/*.jpg)."""

    def __init__(self, camera, video):
        self.imgs, self.gt = None, None
        if video and os.path.isdir(video):
            self.imgs = sorted(glob.glob(os.path.join(video, "img", "*.jpg")) or
                               glob.glob(os.path.join(video, "*.jpg")))
            gts = sorted(glob.glob(os.path.join(video, "groundtruth_rect*.txt")))
            if gts:
                from hybrid_track.real import _read_gt
                self.gt = _read_gt(gts[0])
            self.i = 0
        elif video:
            self.cap = cv2.VideoCapture(video)
        else:
            self.cap = cv2.VideoCapture(camera, cv2.CAP_DSHOW)
            if not self.cap.isOpened():
                self.cap = cv2.VideoCapture(camera)
        if self.imgs is None and not self.cap.isOpened():
            raise SystemExit("Kamera/video acilamadi. Baska bir uygulama kamerayi kullaniyor olabilir "
                             "ya da Windows kamera izni kapali olabilir.")
        self.index = -1

    def read(self):
        if self.imgs is not None:
            if self.i >= len(self.imgs):
                return None
            f = cv2.imread(self.imgs[self.i])
            self.i += 1
            self.index += 1
            return f
        ok, f = self.cap.read()
        self.index += 1
        return f if ok else None

    def truth(self):
        if self.gt is None or self.index >= len(self.gt):
            return None
        g = self.gt[self.index]
        return g if np.isfinite(g).all() and g[2] > 1 and g[3] > 1 else None


def to_tracker_frame(gray, is_c):
    # C surumu 8 bit kareyi dogrudan alir; Python surumu 0..1 float bekler
    return gray if is_c else gray.astype(np.float32) / 255.0


def iou(a, b):
    ax0, ay0, ax1, ay1 = a[0] - a[2] / 2, a[1] - a[3] / 2, a[0] + a[2] / 2, a[1] + a[3] / 2
    bx0, by0, bx1, by1 = b[0] - b[2] / 2, b[1] - b[3] / 2, b[0] + b[2] / 2, b[1] + b[3] / 2
    iw = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    ih = max(0.0, min(ay1, by1) - max(ay0, by0))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter + 1e-9)


def put_lines(img, lines, y0=22):
    for k, t in enumerate(lines):
        cv2.putText(img, t, (10, y0 + 22 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3)
        cv2.putText(img, t, (10, y0 + 22 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)


class Ema:
    def __init__(self):
        self.v = None

    def add(self, x):
        self.v = x if self.v is None else 0.9 * self.v + 0.1 * x


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--video", help="video dosyasi ya da OTB dizi klasoru (kamera yerine)")
    ap.add_argument("--python", action="store_true", help="C yerine Python surumunu kullan")
    ap.add_argument("--compare", nargs="?", const="auto", default=None,
                    choices=["auto", "mosse", "kcf", "csrt", "mil"],
                    help="yaninda bir OpenCV takipcisi calistir")
    ap.add_argument("--box", help="baslangic kutusu x,y,w,h (verilmezse fareyle secilir)")
    ap.add_argument("--no-show", action="store_true", help="pencere acma (otomatik test icin)")
    ap.add_argument("--max-frames", type=int, default=0)
    args = ap.parse_args()

    src = Source(args.camera, args.video)
    trk, kind = make_tracker(args.python)
    is_c = kind.startswith("C")
    cv_make, cv_name = pick_cv_tracker(args.compare) if args.compare else (None, None)
    cv_trk = None
    win = "hybrid track - core" + (f"  vs  OpenCV {cv_name}" if cv_name else "")

    sel = {"drag": False, "p0": None, "p1": None, "box": None, "w": 0}

    def on_mouse(event, x, y, flags, param):
        if sel["w"]:                       # karsilastirmada iki panel: x'i panele indir
            x = x % sel["w"]
        if event == cv2.EVENT_LBUTTONDOWN:
            sel.update(drag=True, p0=(x, y), p1=(x, y))
        elif event == cv2.EVENT_MOUSEMOVE and sel["drag"]:
            sel["p1"] = (x, y)
        elif event == cv2.EVENT_LBUTTONUP and sel["drag"]:
            sel["drag"] = False
            (x0, y0), (x1, y1) = sel["p0"], (x, y)
            w, h = abs(x1 - x0), abs(y1 - y0)
            if w >= 8 and h >= 8:
                sel["box"] = (min(x0, x1), min(y0, y1), w, h)

    if args.box:
        sel["box"] = tuple(float(v) for v in args.box.split(","))
    if not args.no_show:
        cv2.namedWindow(win)
        cv2.setMouseCallback(win, on_mouse)

    n, paused, tracking = 0, False, False
    t_ours, t_cv, fps_e = Ema(), Ema(), Ema()
    t_prev = time.perf_counter()
    tiers = {0: 0, 1: 0, 2: 0}
    cv_fail = 0
    ious = {"ours": [], "cv": []}
    frame = left = right = None
    while True:
        if not paused or frame is None:
            frame = src.read()
            if frame is None:
                break
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            now = time.perf_counter()
            fps_e.add(1.0 / max(1e-6, now - t_prev))
            t_prev = now
            left = frame.copy()
            right = frame.copy() if cv_make else None

            if sel["box"] is not None:          # yeni hedef: bu karede ikisini de baslat
                x, y, w, h = sel["box"]
                sel["box"] = None
                trk.init(to_tracker_frame(gray, is_c), (x + w / 2, y + h / 2, w, h))
                if cv_make:
                    cv_trk = cv_make()
                    cv_trk.init(frame, (int(round(x)), int(round(y)), int(round(w)), int(round(h))))
                tracking, n, cv_fail = True, 0, 0
                t_ours, t_cv = Ema(), Ema()
                tiers = {0: 0, 1: 0, 2: 0}
                ious = {"ours": [], "cv": []}
            elif tracking:
                t0 = time.perf_counter()
                box, info = trk.update(to_tracker_frame(gray, is_c))
                t_ours.add((time.perf_counter() - t0) * 1000)
                tier = info["tier"]
                tiers[tier] += 1
                n += 1
                cx, cy, w, h = box
                cv2.rectangle(left, (int(cx - w / 2), int(cy - h / 2)),
                              (int(cx + w / 2), int(cy + h / 2)), COLORS[tier], 2)
                r = max(w, h)   # fovea: takipcinin gercekte baktigi pencere (hedefin ~2 kati)
                cv2.rectangle(left, (int(cx - r), int(cy - r)), (int(cx + r), int(cy + r)),
                              (160, 160, 160), 1)
                put_lines(left, [f"BIZIM ({kind}): {NAMES[tier]}",
                                 f"takipci: {t_ours.v:.2f} ms/kare   goruntu: {fps_e.v:.0f} FPS"])
                gt = src.truth()
                if gt is not None:
                    ious["ours"].append(iou(box, gt))

                if cv_trk is not None:
                    t0 = time.perf_counter()
                    ok, b = cv_trk.update(frame)
                    t_cv.add((time.perf_counter() - t0) * 1000)
                    if ok:
                        x, y, w, h = b
                        cv2.rectangle(right, (int(x), int(y)), (int(x + w), int(y + h)), CV_COLOR, 2)
                        cvbox = (x + w / 2, y + h / 2, w, h)
                    else:
                        cv_fail += 1
                        cvbox = None
                    put_lines(right, [f"OpenCV {cv_name}: " + ("takipte" if ok else "KAYIP (kendisi soyluyor)"),
                                      f"takipci: {t_cv.v:.2f} ms/kare"])
                    if gt is not None:
                        ious["cv"].append(iou(cvbox, gt) if cvbox else 0.0)
            if not tracking:
                put_lines(left, ["Fareyle hedefin etrafina kutu cizin;",
                                 "biraktiginiz anda takip baslar.   q: cik"])

        if args.no_show:
            if args.max_frames and n >= args.max_frames:
                break
            continue
        lv = left.copy()
        rv = right.copy() if right is not None else None
        if sel["drag"] and sel["p0"]:
            for v in (lv, rv):
                if v is not None:
                    cv2.rectangle(v, sel["p0"], sel["p1"], (255, 120, 0), 2)
        if tracking:
            put_lines(lv, ["yeni kutu ciz: hedef degistir   r: birak   p: duraklat   q: cik"],
                      y0=lv.shape[0] - 12)
        if paused:
            put_lines(lv, ["", "", "", "DURAKLATILDI (p: devam)"])
        if rv is not None:
            sel["w"] = lv.shape[1]
            view = np.hstack([lv, rv])
        else:
            view = lv
        cv2.imshow(win, view)
        key = cv2.waitKey(1) & 0xFF
        if key in (ord("q"), ord("Q"), 27):
            break
        if key in (ord("p"), ord("P")):
            paused = not paused
        if key in (ord("r"), ord("R")):
            tracking = False
        if args.max_frames and n >= args.max_frames:
            break
        if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:   # pencere X ile kapatildi
            break

    cv2.destroyAllWindows()
    if t_ours.v is None:
        print("Takip baslatilmadi.")
        return
    total = max(1, sum(tiers.values()))
    print(f"{n} kare, bizim takipci ortalama {t_ours.v:.2f} ms/kare ({kind}); kademe dagilimi: "
          + ", ".join(f"{k}: %{100 * v / total:.0f}" for k, v in tiers.items()))
    if cv_name and t_cv.v is not None:
        print(f"OpenCV {cv_name}: ortalama {t_cv.v:.2f} ms/kare; kendini kayip ilan ettigi kare: "
              f"%{100 * cv_fail / max(1, n):.0f}")
    if ious["ours"]:
        for k, name in (("ours", f"bizim ({kind})"), ("cv", f"OpenCV {cv_name}")):
            if ious[k]:
                a = np.array(ious[k])
                print(f"gercek kutuya gore {name}: basari (IoU>=0.5) %{100 * (a >= 0.5).mean():.0f}, "
                      f"ortalama IoU {a.mean():.2f}")


if __name__ == "__main__":
    main()
