"""Islem sayaci: kare basina yaklasik aritmetik islem sayisini tutar.

Bu bir MODELDIR, olcum degildir. Amac, ayni maliyet modeli altinda farkli
takipci yapilarini birbirine gore karsilastirmaktir. Gercek mikrodenetleyici
suresi/enerjisi ancak kartta olculerek bulunur.
"""
import math

SAMPLE = 8   # piksel basina bilineer ornekleme (4 okuma + agirlikli toplam)
ELEM = 2     # piksel basina basit islem (toplama/cikarma/mutlak deger)
CMUL = 6     # eleman basina karmasik carpma
CDIV = 12    # eleman basina karmasik bolme
KALMAN = 200  # 4 durumlu Kalman adimi (tahmin + duzeltme), kabaca


def fft2_cost(h, w):
    """h x w karmasik 2B FFT icin ~5*M*log2(M) islem (M = h*w)."""
    m = h * w
    return 5 * m * math.log2(m)


class OpCounter:
    def __init__(self):
        self.frame = 0
        self.total = 0

    def add(self, n):
        self.frame += int(n)

    def end_frame(self):
        v = self.frame
        self.total += v
        self.frame = 0
        return v
