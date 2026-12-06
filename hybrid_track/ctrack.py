"""C kutuphanesi (c/ht_core.c) icin ctypes baglayicisi.

Python Tracker ile ayni arayuz: init(frame, box) ve update(frame, ego) -> (box, info).
  precision="d": double DLL (Python ile kare kare esleme)
  precision="f": float DLL (mikrodenetleyiciye en yakin); kare 8 bit olarak verilir
  "d32" / "f32": ayni, 32x32 pencere (Python: Params(size=32))
"""
import ctypes as C
import os

import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DLL = {"d": os.path.join(_ROOT, "c", "build", "ht_core_d.dll"),
        "f": os.path.join(_ROOT, "c", "build", "ht_core_f.dll"),
        "d32": os.path.join(_ROOT, "c", "build", "ht_core_d32.dll"),
        "f32": os.path.join(_ROOT, "c", "build", "ht_core_f32.dll")}
_cache = {}


def _lib(precision):
    if precision not in _cache:
        lib = C.CDLL(_DLL[precision])
        real = C.c_double if precision.startswith("d") else C.c_float

        class Frame(C.Structure):
            _fields_ = [("data", C.c_void_p), ("fmt", C.c_int), ("width", C.c_int),
                        ("height", C.c_int), ("stride", C.c_int)]

        class Box(C.Structure):
            _fields_ = [("cx", real), ("cy", real), ("w", real), ("h", real)]

        class Info(C.Structure):
            _fields_ = [("tier", C.c_int), ("lost", C.c_int), ("psr", real)]

        lib.ht_sizeof.restype = C.c_size_t
        lib.ht_static_bytes.restype = C.c_size_t
        lib.ht_init_p.argtypes = [C.c_void_p, C.POINTER(Frame), C.POINTER(Box)]
        lib.ht_update_p.argtypes = [C.c_void_p, C.POINTER(Frame), C.POINTER(Box), C.POINTER(Info)]
        _cache[precision] = (lib, Frame, Box, Info)
    return _cache[precision]


def memory_bytes(precision="f"):
    lib = _lib(precision)[0]
    return int(lib.ht_sizeof()), int(lib.ht_static_bytes())


class CTracker:
    def __init__(self, precision="d"):
        self.precision = precision
        self.lib, self.Frame, self.Box, self.Info = _lib(precision)
        self.state = C.create_string_buffer(int(self.lib.ht_sizeof()))
        self._keep = None

    def _frame(self, frame):
        if self.precision.startswith("d"):  # Python'un gordugu float32 kareyi aynen ver
            arr = np.ascontiguousarray(frame, dtype=np.float32)
            fmt = 1
        elif np.asarray(frame).dtype == np.uint8:   # kamera karesi: oldugu gibi
            arr = np.ascontiguousarray(frame)
            fmt = 0
        else:                      # float 0..1 -> 8 bit; float32(k/255)*255 tam k'ya doner
            arr = np.ascontiguousarray(np.rint(np.asarray(frame) * 255.0), dtype=np.uint8)
            fmt = 0
        self._keep = arr
        h, w = arr.shape
        return self.Frame(arr.ctypes.data, fmt, w, h, w)

    def init(self, frame, box):
        f = self._frame(frame)
        b = self.Box(*[float(v) for v in box])
        self.lib.ht_init_p(self.state, C.byref(f), C.byref(b))

    def update(self, frame, ego=None):
        f = self._frame(frame)
        out, info = self.Box(), self.Info()
        self.lib.ht_update_p(self.state, C.byref(f), C.byref(out), C.byref(info))
        box = (out.cx, out.cy, out.w, out.h)
        return box, {"tier": info.tier, "ops": 0, "lost": bool(info.lost),
                     "psr": None if info.tier == 0 else info.psr}
