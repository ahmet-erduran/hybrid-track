"""Donanim dongude (HIL) test: laptop kamerasi / video -> USB -> STM32 kart -> sonuc.

Kart takipciyi calistirir (32x32, float); PC ayni kareyi kendi C kopyasinda da
calistirip iki sonucu karsilastirir. Kart dogru hesapliyorsa fark 0 olmalidir.

Calistirma:
  python hil_host.py --loopback                  kart yok: karti PC'de taklit et (deneme)
  python hil_host.py --port COM5                 gercek kart (USB sanal seri port)
  python hil_host.py --port auto                 STM32 USB portunu kendisi bulur
  python hil_host.py --port COM5 --video data\\otb_test\\Jogging   kamera yerine video

Kullanim: goruntu akarken fareyle hedefin etrafina kutu cizin; biraktiginiz anda
kart o kareyle baslar.  q / ESC = cik,  r = takibi birak.

Gercek kart icin pyserial gerekir:  pip install pyserial
Kart kurulumu: c/port/README_F401.md
"""
import argparse
import ctypes as C
import os
import struct
import time

import cv2
import numpy as np

from demo_camera import COLORS, Source, put_lines

ROOT = os.path.dirname(os.path.abspath(__file__))
REPLY = struct.Struct("<3sHBbBfffI")   # 24 bayt, bkz. c/port/ht_hil.h
STATUS = {0: "tamam", 1: "toplam hatasi", 2: "kare cok buyuk", 3: "baslatilmadi"}


def build_msg(kind, seq, gray, box=None):
    h, w = gray.shape
    body = kind.encode() + struct.pack("<HHH", seq & 0xFFFF, w, h)
    if box is not None:
        body += struct.pack("<4f", *box)
    body += gray.tobytes()
    return b"HT" + body + bytes([sum(body) & 0xFF])


class Loopback:
    """Karti PC'de taklit eder: ayni ht_hil.c + ht_core.c (32x32, float) DLL olarak."""
    name = "PC taklidi (loopback)"
    hz = 10_000_000   # QueryPerformanceCounter frekansi (Windows'ta 10 MHz)

    def __init__(self):
        self.lib = C.CDLL(os.path.join(ROOT, "c", "build", "ht_hil_host.dll"))
        self.lib.ht_hil_feed.argtypes = [C.c_char_p, C.c_uint32]
        self.lib.ht_hil_host_read.argtypes = [C.c_char_p, C.c_uint32]
        self.lib.ht_hil_host_read.restype = C.c_uint32
        self.lib.ht_hil_init(0)
        self.ram = int(self.lib.ht_hil_ram_bytes())

    def exchange(self, msg):
        self.lib.ht_hil_feed(msg, len(msg))
        self.lib.ht_hil_poll()
        buf = C.create_string_buffer(64)
        n = self.lib.ht_hil_host_read(buf, 64)
        return buf.raw[:n]


class SerialLink:
    def __init__(self, port, hz):
        try:
            import serial
            from serial.tools import list_ports
        except ImportError:
            raise SystemExit("pyserial kurulu degil:  pip install pyserial")
        if port == "auto":
            stm = [p.device for p in list_ports.comports() if p.vid == 0x0483]
            if not stm:
                raise SystemExit("STM32 USB portu bulunamadi. Kart takili ve programli mi? "
                                 f"Gorulen portlar: {[p.device for p in list_ports.comports()]}")
            port = stm[0]
        self.ser = serial.Serial(port, 115200, timeout=3)   # USB CDC'de baud hizi onemsiz
        self.ser.reset_input_buffer()
        self.name = f"STM32 ({port})"
        self.hz = hz
        self.ram = None

    def exchange(self, msg):
        self.ser.write(msg)
        data = self.ser.read(REPLY.size)
        # eslesmeyi kaybettiysek 'HTR' basligina kadar kaydir
        while len(data) == REPLY.size and data[:3] != b"HTR":
            i = data.find(b"HTR", 1)
            data = data[i:] + self.ser.read(i) if i > 0 else self.ser.read(REPLY.size)
        return data


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--port", help="seri port (COM5) ya da 'auto'")
    g.add_argument("--loopback", action="store_true", help="kart yok; PC'de taklit et")
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--video")
    ap.add_argument("--size", default="160x120", help="karta giden kare boyutu (en fazla 160x120)")
    ap.add_argument("--mcu-hz", type=float, default=84e6, help="kart saat frekansi (F401: 84 MHz)")
    ap.add_argument("--box", help="baslangic kutusu x,y,w,h (ozgun kare koordinatinda)")
    ap.add_argument("--no-show", action="store_true")
    ap.add_argument("--max-frames", type=int, default=0)
    args = ap.parse_args()
    W, H = (int(v) for v in args.size.lower().split("x"))

    link = Loopback() if args.loopback else SerialLink(args.port, args.mcu_hz)
    from hybrid_track.ctrack import CTracker
    ref = CTracker("f32")
    src = Source(args.camera, args.video)
    win = f"HIL - {link.name}"

    sel = {"drag": False, "p0": None, "p1": None, "box": None}

    def on_mouse(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN:
            sel.update(drag=True, p0=(x, y), p1=(x, y))
        elif event == cv2.EVENT_MOUSEMOVE and sel["drag"]:
            sel["p1"] = (x, y)
        elif event == cv2.EVENT_LBUTTONUP and sel["drag"]:
            sel["drag"] = False
            (x0, y0), (x1, y1) = sel["p0"], (x, y)
            if abs(x1 - x0) >= 8 and abs(y1 - y0) >= 8:
                sel["box"] = (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))

    if args.box:
        sel["box"] = tuple(float(v) for v in args.box.split(","))
    if not args.no_show:
        cv2.namedWindow(win)
        cv2.setMouseCallback(win, on_mouse)

    seq, tracking, h0 = 0, False, 0.0
    stats = {"n": 0, "us": [], "rtt": [], "dev": [], "tier": {0: 0, 1: 0, 2: 0},
             "tier_mismatch": 0, "errors": 0}
    while True:
        frame = src.read()
        if frame is None:
            break
        fh, fw = frame.shape[:2]
        kx, ky = W / fw, H / fh
        small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (W, H), interpolation=cv2.INTER_AREA)
        small = np.ascontiguousarray(small)
        view = frame.copy()

        if sel["box"] is not None:
            x, y, w, h = sel["box"]
            sel["box"] = None
            box = (np.float32((x + w / 2) * kx), np.float32((y + h / 2) * ky),
                   np.float32(w * kx), np.float32(h * ky))
            seq += 1
            rep = link.exchange(build_msg("I", seq, small, box))
            st = REPLY.unpack(rep)[2] if len(rep) == REPLY.size else -1
            if st != 0:
                print(f"baslatma hatasi: {STATUS.get(st, 'cevap yok')}")
            else:
                ref.init(small, tuple(float(v) for v in box))
                tracking, h0 = True, float(box[3])
        elif tracking:
            seq += 1
            t0 = time.perf_counter()
            rep = link.exchange(build_msg("U", seq, small))
            rtt = (time.perf_counter() - t0) * 1000
            if len(rep) != REPLY.size:
                stats["errors"] += 1
                put_lines(view, ["KART CEVAP VERMEDI"])
            else:
                _, rseq, st, tier, lost, cx, cy, bw, cyc = REPLY.unpack(rep)
                if st != 0 or rseq != (seq & 0xFFFF):
                    stats["errors"] += 1
                    put_lines(view, [f"KART HATASI: {STATUS.get(st, st)}"])
                else:
                    rbox, rinfo = ref.update(small)
                    dev = max(abs(cx - rbox[0]), abs(cy - rbox[1]))
                    us = cyc / (link.hz) * 1e6
                    stats["n"] += 1
                    stats["us"].append(us)
                    stats["rtt"].append(rtt)
                    stats["dev"].append(dev)
                    stats["tier"][tier] += 1
                    stats["tier_mismatch"] += int(tier != rinfo["tier"])
                    # kart kutusu (renkli, kademeye gore) ve PC kopyasi (ince beyaz)
                    for (bx, by, ww, hh), col, th in (((cx, cy, bw, h0), COLORS[tier], 2),
                                                      ((rbox[0], rbox[1], rbox[2], rbox[3]),
                                                       (255, 255, 255), 1)):
                        p0 = (int((bx - ww / 2) / kx), int((by - hh / 2) / ky))
                        p1 = (int((bx + ww / 2) / kx), int((by + hh / 2) / ky))
                        cv2.rectangle(view, p0, p1, col, th)
                    put_lines(view, [f"{link.name}: kademe {tier}  {us:.0f} us/kare (kartta)",
                                     f"PC kopyasiyla fark: {dev:.3f} px   gidis-donus: {rtt:.1f} ms",
                                     f"karta giden kare: {W}x{H} gri, {W * H} bayt"])
        if not tracking:
            put_lines(view, ["Fareyle hedefin etrafina kutu cizin;",
                             "biraktiginiz anda kart baslar.   q: cik"])

        if args.no_show:
            if args.max_frames and stats["n"] >= args.max_frames:
                break
            continue
        if sel["drag"] and sel["p0"]:
            cv2.rectangle(view, sel["p0"], sel["p1"], (255, 120, 0), 2)
        cv2.imshow(win, view)
        key = cv2.waitKey(1) & 0xFF
        if key in (ord("q"), ord("Q"), 27):
            break
        if key in (ord("r"), ord("R")):
            tracking = False
        if args.max_frames and stats["n"] >= args.max_frames:
            break
        if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
            break
    cv2.destroyAllWindows()

    if not stats["n"]:
        print("Hic kare islenmedi." + (f" Hata sayisi: {stats['errors']}" if stats["errors"] else ""))
        return
    us = np.array(stats["us"])
    total = sum(stats["tier"].values())
    print(f"{link.name}: {stats['n']} kare, karta giden kare {W}x{H}")
    if link.ram:
        print(f"takipci + kare tamponu + tablolar: {link.ram} bayt RAM")
    print(f"kartta takip suresi: ortalama {us.mean():.0f} us, en kotu {us.max():.0f} us "
          f"(~{1e6 / us.mean():.0f} FPS yalniz takip)")
    print(f"gidis-donus (USB dahil): ortalama {np.mean(stats['rtt']):.1f} ms")
    print("kademe dagilimi: " + ", ".join(f"{k}: %{100 * v / total:.0f}" for k, v in stats["tier"].items()))
    print(f"PC kopyasiyla en buyuk fark: {max(stats['dev']):.4f} px, kademe uyusmazligi: "
          f"{stats['tier_mismatch']}, iletisim hatasi: {stats['errors']}")
    ok = max(stats["dev"]) < 0.01 and stats["tier_mismatch"] == 0 and stats["errors"] == 0
    print("SONUC: " + ("GECTI - kart PC ile ayni sonucu veriyor" if ok else "FARK VAR (README_F401.md)"))


if __name__ == "__main__":
    main()
