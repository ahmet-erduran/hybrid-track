/*
 * ht_core.c - bkz. ht_core.h
 *
 * Python ile birebir eslesme icin islem sirasi bilerek korunmustur
 * (orn. ornekleme formulu, argmax'in ilk gorulen elemani secmesi, PSR maskesi).
 *
 * Optimizasyonlar (sonucu degistirmez, tests/test_c_parity.py ile dogrulanir):
 *   1. Gercel girdili 2B FFT: goruntu gercel oldugu icin spektrumun yalnizca
 *      64x33'luk yarisi tutulur ve hesaplanir (iki gercel satir tek karmasik FFT'de).
 *   2. Filtre H = A / (B + lam) yalnizca guncellemede hesaplanir (yanit basina degil).
 *   3. Aci 0 iken ornekleme ayrilabilir: koordinatlar satir/sutun basina bir kez.
 */
/* ARM GCC (orn. STM32CubeIDE): IDE'nin varsayilan -O0 hata ayiklama derlemesinde bile
   takipci optimize edilir, ve carpma+toplama birlestirmesi (FMA) kapatilir ki sonuc PC ile
   bit bit ayni olsun. Diger derleyicilerde etkisizdir. */
#if defined(__GNUC__) && !defined(__clang__) && defined(__arm__)
#pragma GCC optimize("O2")
#pragma GCC optimize("fp-contract=off")
#endif

#include "ht_core.h"

#include <math.h>
#include <string.h>

#ifdef HT_DOUBLE
#define R_FLOOR floor
#define R_SQRT sqrt
#define R_COS cos
#define R_SIN sin
#define R_FABS fabs
#else
#define R_FLOOR floorf
#define R_SQRT sqrtf
#define R_COS cosf
#define R_SIN sinf
#define R_FABS fabsf
#endif

#define N HT_N
#define NN HT_NN
#define NH HT_NH
#define NS HT_NS
#define HALF (HT_N / 2)

/* ---- paylasilan sabit tablolar (ilk ht_init'te doldurulur) -------------- */
static int g_ready = 0;
static ht_real g_win[N];                 /* np.hanning(64) (ayrilabilir pencere) */
static ht_real g_cos[N / 2], g_sin[N / 2];
static uint8_t g_rev[N];
static ht_real g_Gr[NS], g_Gi[NS];       /* istenen yanitin (Gauss) yari spektrumu */
static int8_t g_spiral[48][2];

/* Python'daki np.random.default_rng(0) ile uretilen 7 (olcek, aci) oynatmasi */
static const double k_perturb[7][2] = {
    {1.0136961687321455, -0.04604265724722594},
    {0.9540973523936195, -0.09669447289429418},
    {1.0313270239200272, 0.08255111545554436},
    {1.010663577576718, 0.045899312196799685},
    {1.0043624991465423, 0.08701448475755366},
    {1.0315853554121532, -0.09945229996597038},
    {1.035740427658757, -0.09328288493890713},
};

size_t ht_sizeof(void) { return sizeof(ht_tracker); }

size_t ht_static_bytes(void)
{
    return sizeof(g_win) + sizeof(g_cos) + sizeof(g_sin) + sizeof(g_rev) +
           sizeof(g_Gr) + sizeof(g_Gi) + sizeof(g_spiral);
}

/* ---- FFT: 64 noktali radix-2 -------------------------------------------- */
static void fft1d(ht_real *re, ht_real *im, int stride, int inverse)
{
    int i, j, len;
    for (i = 0; i < N; i++) {
        j = g_rev[i];
        if (j > i) {
            ht_real tr = re[i * stride], ti = im[i * stride];
            re[i * stride] = re[j * stride]; im[i * stride] = im[j * stride];
            re[j * stride] = tr; im[j * stride] = ti;
        }
    }
    for (len = 2; len <= N; len <<= 1) {
        int half = len >> 1, step = N / len;
        for (i = 0; i < N; i += len) {
            for (j = 0; j < half; j++) {
                ht_real wr = g_cos[j * step];
                ht_real wi = inverse ? g_sin[j * step] : -g_sin[j * step];
                int a = (i + j) * stride, b = (i + j + half) * stride;
                ht_real vr = re[b] * wr - im[b] * wi;
                ht_real vi = re[b] * wi + im[b] * wr;
                re[b] = re[a] - vr; im[b] = im[a] - vi;
                re[a] = re[a] + vr; im[a] = im[a] + vi;
            }
        }
    }
}

/* Gercel 64x64 girdi -> 64x33 yari spektrum. win != 0 ise Hann penceresi uygulanir.
   Iki gercel satir (a, b) tek karmasik FFT'de: z = a + i b, sonra
   A[k] = (Z[k] + conj Z[-k]) / 2,  B[k] = (Z[k] - conj Z[-k]) / 2i  */
static void rfft2(const ht_real *in, int win, ht_real *re, ht_real *im)
{
    ht_real zr[N], zi[N];
    int p, n, k;
    for (p = 0; p < N; p += 2) {
        for (n = 0; n < N; n++) {
            if (win) {
                zr[n] = in[p * N + n] * (g_win[p] * g_win[n]);
                zi[n] = in[(p + 1) * N + n] * (g_win[p + 1] * g_win[n]);
            } else {
                zr[n] = in[p * N + n];
                zi[n] = in[(p + 1) * N + n];
            }
        }
        fft1d(zr, zi, 1, 0);
        for (k = 0; k < NH; k++) {
            const int m = (N - k) & (N - 1);
            const ht_real dr = zr[k] - zr[m], di = zi[k] + zi[m];
            re[p * NH + k] = (zr[k] + zr[m]) * (ht_real)0.5;
            im[p * NH + k] = (zi[k] - zi[m]) * (ht_real)0.5;
            re[(p + 1) * NH + k] = di * (ht_real)0.5;
            im[(p + 1) * NH + k] = -dr * (ht_real)0.5;
        }
    }
    for (k = 0; k < NH; k++) fft1d(re + k, im + k, NH, 0);
}

/* 64x33 yari spektrum -> gercel 64x64 (ters FFT'nin gercel kismi). re/im bozulur. */
static void irfft2(ht_real *re, ht_real *im, ht_real *out)
{
    ht_real zr[N], zi[N];
    const ht_real s = (ht_real)(1.0 / NN);
    int p, n, k;
    for (k = 0; k < NH; k++) fft1d(re + k, im + k, NH, 1);
    for (p = 0; p < N; p += 2) {
        const ht_real *ar = re + p * NH, *ai = im + p * NH;
        const ht_real *br = re + (p + 1) * NH, *bi = im + (p + 1) * NH;
        for (k = 0; k < N; k++) {
            ht_real xr, xi, yr, yi;
            if (k < NH) { xr = ar[k]; xi = ai[k]; yr = br[k]; yi = bi[k]; }
            else { xr = ar[N - k]; xi = -ai[N - k]; yr = br[N - k]; yi = -bi[N - k]; }
            if (k == 0 || k == HALF) { xi = 0; yi = 0; }
            zr[k] = xr - yi;      /* Z = X + i Y */
            zi[k] = xi + yr;
        }
        fft1d(zr, zi, 1, 1);
        for (n = 0; n < N; n++) {
            out[p * N + n] = zr[n] * s;
            out[(p + 1) * N + n] = zi[n] * s;
        }
    }
}

static void tables_init(void)
{
    static ht_real gauss[NN];
    int i, x, y, r, n = 0;
    const double pi = 3.14159265358979323846;
    if (g_ready) return;
    /* np.hanning ile ayni formul: n = 1-M, 3-M, ..., M-1 ; 0.5 + 0.5 cos(pi n / (M-1)) */
    for (i = 0; i < N; i++) g_win[i] = (ht_real)(0.5 + 0.5 * cos(pi * (1 - N + 2 * i) / (N - 1)));
    for (i = 0; i < N / 2; i++) {
        g_cos[i] = (ht_real)cos(2.0 * pi * i / N);
        g_sin[i] = (ht_real)sin(2.0 * pi * i / N);
    }
    for (i = 0; i < N; i++) {
        int v = i, rv = 0, b;
        for (b = 0; b < HT_LOG2N; b++) { rv = (rv << 1) | (v & 1); v >>= 1; }
        g_rev[i] = (uint8_t)rv;
    }
    /* Gauss etiketi: merkez (32, 32), sigma = 2 */
    for (y = 0; y < N; y++)
        for (x = 0; x < N; x++) {
            double d2 = (double)((x - HALF) * (x - HALF) + (y - HALF) * (y - HALF));
            gauss[y * N + x] = (ht_real)exp(-d2 / (2.0 * 2.0 * 2.0));
        }
    rfft2(gauss, 0, g_Gr, g_Gi);
    /* spiral: halka 1 (8), halka 2 (16), halka 3 (24); Python _spiral() ile ayni sira */
    for (r = 1; r <= 3; r++)
        for (y = -r; y <= r; y++)
            for (x = -r; x <= r; x++) {
                int ax = x < 0 ? -x : x, ay = y < 0 ? -y : y;
                if ((ax > ay ? ax : ay) == r) { g_spiral[n][0] = (int8_t)x; g_spiral[n][1] = (int8_t)y; n++; }
            }
    g_ready = 1;
}

/* ---- ornekleme ---------------------------------------------------------- */
static ht_real pix(const ht_frame *f, int x, int y)
{
    if (f->fmt == HT_FMT_U8) return (ht_real)((const uint8_t *)f->data)[y * f->stride + x];
    return (ht_real)((const float *)f->data)[y * f->stride + x];
}

static ht_real step_of(const ht_tracker *t, ht_real scale)
{
    return t->pad * t->base * scale / N;
}

static void normalize(const ht_tracker *t, ht_real *out)
{
    ht_real sum = 0, mean, var = 0, sd;
    int i;
    for (i = 0; i < NN; i++) sum += out[i];
    mean = sum / NN;
    for (i = 0; i < NN; i++) { ht_real d = out[i] - mean; var += d * d; }
    sd = R_SQRT(var / NN);
    for (i = 0; i < NN; i++) out[i] = (out[i] - mean) / (sd + t->eps);
}

/* Aci 0: X yalnizca sutuna, Y yalnizca satira bagli. Genel formulun aci 0'daki
   degeriyle bit bit aynidir (cos 0 = 1, sin 0 = 0). */
static void extract_axis(const ht_tracker *t, const ht_frame *f, ht_real cx, ht_real cy,
                         ht_real s, ht_real *out)
{
    const ht_real xmax = (ht_real)f->width - (ht_real)1.001;
    const ht_real ymax = (ht_real)f->height - (ht_real)1.001;
    int x0[N], y0[N], i, j;
    ht_real fx[N], fy[N];
    for (i = 0; i < N; i++) {
        ht_real X = cx + s * (ht_real)(i - HALF);
        ht_real Y = cy + s * (ht_real)(i - HALF);
        if (X < 0) X = 0; else if (X > xmax) X = xmax;
        if (Y < 0) Y = 0; else if (Y > ymax) Y = ymax;
        x0[i] = (int)R_FLOOR(X); fx[i] = X - x0[i];
        y0[i] = (int)R_FLOOR(Y); fy[i] = Y - y0[i];
    }
    if (f->fmt == HT_FMT_U8) {
        const uint8_t *img = (const uint8_t *)f->data;
        for (j = 0; j < N; j++) {
            const uint8_t *r0 = img + y0[j] * f->stride, *r1 = r0 + f->stride;
            const ht_real wy = fy[j], vy = 1 - fy[j];
            for (i = 0; i < N; i++) {
                const int x = x0[i];
                const ht_real wx = fx[i], vx = 1 - fx[i];
                const ht_real top = (ht_real)r0[x] * vx + (ht_real)r0[x + 1] * wx;
                const ht_real bot = (ht_real)r1[x] * vx + (ht_real)r1[x + 1] * wx;
                out[j * N + i] = top * vy + bot * wy;
            }
        }
    } else {
        const float *img = (const float *)f->data;
        for (j = 0; j < N; j++) {
            const float *r0 = img + y0[j] * f->stride, *r1 = r0 + f->stride;
            const ht_real wy = fy[j], vy = 1 - fy[j];
            for (i = 0; i < N; i++) {
                const int x = x0[i];
                const ht_real wx = fx[i], vx = 1 - fx[i];
                const ht_real top = (ht_real)r0[x] * vx + (ht_real)r0[x + 1] * wx;
                const ht_real bot = (ht_real)r1[x] * vx + (ht_real)r1[x + 1] * wx;
                out[j * N + i] = top * vy + bot * wy;
            }
        }
    }
    normalize(t, out);
}

/* Fovea.extract + normalize: out = (p - ort) / (std + eps) */
static void extract(const ht_tracker *t, const ht_frame *f, ht_real cx, ht_real cy,
                    ht_real scale, ht_real theta, ht_real *out)
{
    const ht_real s = step_of(t, scale);
    const ht_real c = R_COS(theta), sn = R_SIN(theta);
    const ht_real xmax = (ht_real)f->width - (ht_real)1.001;
    const ht_real ymax = (ht_real)f->height - (ht_real)1.001;
    int i, j;
    if (theta == 0) { extract_axis(t, f, cx, cy, s, out); return; }
    for (j = 0; j < N; j++) {
        const ht_real V = (ht_real)(j - HALF);
        for (i = 0; i < N; i++) {
            const ht_real U = (ht_real)(i - HALF);
            ht_real X = cx + s * (c * U - sn * V);
            ht_real Y = cy + s * (sn * U + c * V);
            int x0, y0;
            ht_real fx, fy, top, bot;
            if (X < 0) X = 0; else if (X > xmax) X = xmax;
            if (Y < 0) Y = 0; else if (Y > ymax) Y = ymax;
            x0 = (int)R_FLOOR(X); y0 = (int)R_FLOOR(Y);
            fx = X - x0; fy = Y - y0;
            top = pix(f, x0, y0) * (1 - fx) + pix(f, x0 + 1, y0) * fx;
            bot = pix(f, x0, y0 + 1) * (1 - fx) + pix(f, x0 + 1, y0 + 1) * fx;
            out[j * N + i] = top * (1 - fy) + bot * fy;
        }
    }
    normalize(t, out);
}

static void to_frame(const ht_tracker *t, ht_real du, ht_real dv, ht_real *dx, ht_real *dy)
{
    const ht_real s = step_of(t, t->scale);
    const ht_real c = R_COS(t->theta), sn = R_SIN(t->theta);
    *dx = s * (c * du - sn * dv);
    *dy = s * (sn * du + c * dv);
}

static ht_real parabolic(ht_real vm, ht_real v0, ht_real vp)
{
    ht_real d = vm - 2 * v0 + vp, r;
    if (R_FABS(d) < (ht_real)1e-12) return 0;
    r = (ht_real)0.5 * (vm - vp) / d;
    if (r < (ht_real)-0.5) r = (ht_real)-0.5;
    if (r > (ht_real)0.5) r = (ht_real)0.5;
    return r;
}

/* ---- MOSSE -------------------------------------------------------------- */
static void spectrum(ht_tracker *t, const ht_real *patch)
{
    rfft2(patch, 1, t->Fr, t->Fi);
}

static void refresh_H(ht_tracker *t)
{
    int k;
    for (k = 0; k < NS; k++) {
        const ht_real d = t->B[k] + t->lam;
        t->Hr[k] = t->Ar[k] / d;
        t->Hi[k] = t->Ai[k] / d;
    }
}

/* yanit: R = gercel(ifft2(H * F)); sonuc t->P'ye yazilir (yama artik gerekmez) */
static void respond_F(ht_tracker *t, ht_real *du, ht_real *dv, ht_real *psr)
{
    int k, px = 0, py = 0, x, y, cnt = 0;
    ht_real peak, sum = 0, var = 0, mean, sd;
    ht_real *R = t->P;
    for (k = 0; k < NS; k++) {
        const ht_real hr = t->Hr[k], hi = t->Hi[k];
        const ht_real fr = t->Fr[k], fi = t->Fi[k];
        t->Fr[k] = hr * fr - hi * fi;
        t->Fi[k] = hr * fi + hi * fr;
    }
    irfft2(t->Fr, t->Fi, R);
    peak = R[0];
    for (k = 1; k < NN; k++)
        if (R[k] > peak) { peak = R[k]; py = k / N; px = k % N; }
    /* yan lob: tepe cevresindeki 11x11 disindaki her sey */
    for (y = 0; y < N; y++)
        for (x = 0; x < N; x++) {
            if (y >= py - 5 && y <= py + 5 && x >= px - 5 && x <= px + 5) continue;
            sum += R[y * N + x]; cnt++;
        }
    mean = sum / cnt;
    for (y = 0; y < N; y++)
        for (x = 0; x < N; x++) {
            ht_real d;
            if (y >= py - 5 && y <= py + 5 && x >= px - 5 && x <= px + 5) continue;
            d = R[y * N + x] - mean; var += d * d;
        }
    sd = R_SQRT(var / cnt);
    *psr = (peak - mean) / (sd + (ht_real)1e-6);
    *du = (ht_real)(px - HALF);
    *dv = (ht_real)(py - HALF);
    if (px > 0 && px < N - 1) *du += parabolic(R[py * N + px - 1], peak, R[py * N + px + 1]);
    if (py > 0 && py < N - 1) *dv += parabolic(R[(py - 1) * N + px], peak, R[(py + 1) * N + px]);
}

/* t->P'deki yamanin yanitini hesaplar; t->P yanit haritasiyla ezilir */
static void respond(ht_tracker *t, ht_real *du, ht_real *dv, ht_real *psr)
{
    spectrum(t, t->P);
    respond_F(t, du, dv, psr);
}

/* A = (1-lr) A + (lr G) conj(F);  B = (1-lr) B + (lr F) conj(F) */
static void update_F(ht_tracker *t)
{
    const ht_real a = 1 - t->lr, lr = t->lr;
    int k;
    for (k = 0; k < NS; k++) {
        const ht_real gr = lr * g_Gr[k], gi = lr * g_Gi[k];
        const ht_real fr = t->Fr[k], fi = -t->Fi[k];
        const ht_real lfr = lr * t->Fr[k], lfi = lr * t->Fi[k];
        t->Ar[k] = a * t->Ar[k] + (gr * fr - gi * fi);
        t->Ai[k] = a * t->Ai[k] + (gr * fi + gi * fr);
        t->B[k] = a * t->B[k] + (lfr * fr - lfi * fi);
    }
    refresh_H(t);
}

/* ---- kademe 0 ----------------------------------------------------------- */
static int sad_search(const ht_tracker *t, ht_real *du, ht_real *dv)
{
    enum { R = 2, C = HALF, H = HT_N / 4, M = 2 * R + 1 };
    ht_real sads[M][M], best;
    int ix, iy, bx = 0, by = 0, x, y;
    for (iy = 0; iy < M; iy++)
        for (ix = 0; ix < M; ix++) {
            const int dy = iy - R, dx = ix - R;
            ht_real s = 0;
            for (y = C - H; y < C + H; y++) {
                const ht_real *pr = t->P + (y + dy) * N + dx, *tr = t->T + y * N;
                for (x = C - H; x < C + H; x++) s += R_FABS(pr[x] - tr[x]);
            }
            sads[iy][ix] = s / (2 * H * 2 * H);
        }
    best = sads[0][0];
    for (iy = 0; iy < M; iy++)
        for (ix = 0; ix < M; ix++)
            if (sads[iy][ix] < best) { best = sads[iy][ix]; by = iy; bx = ix; }
    if (best > t->sad_tau || by == 0 || by == M - 1 || bx == 0 || bx == M - 1) return 0;
    *du = (ht_real)(bx - R) + parabolic(sads[by][bx - 1], best, sads[by][bx + 1]);
    *dv = (ht_real)(by - R) + parabolic(sads[by - 1][bx], best, sads[by + 1][bx]);
    return 1;
}

/* ---- kilitlenme --------------------------------------------------------- */
static void lock(ht_tracker *t, const ht_frame *f, ht_real wx, ht_real wy, ht_real du, ht_real dv)
{
    ht_real dx, dy;
    int k;
    to_frame(t, du, dv, &dx, &dy);
    t->cx = wx + dx;
    t->cy = wy + dy;
    extract(t, f, t->cx, t->cy, t->scale, t->theta, t->P);
    t->n_locks++;
    spectrum(t, t->P);
    update_F(t);
    for (k = 0; k < NN; k++) t->T[k] = (1 - t->tmpl_lr) * t->T[k] + t->tmpl_lr * t->P[k];
    t->skips = 0;
    t->lost = 0;
}

/* ---- butceli arama ------------------------------------------------------ */
static void budget_search(ht_tracker *t, const ht_frame *f, ht_real px, ht_real py,
                          ht_real bpsr, ht_real bx, ht_real by, ht_real bdu, ht_real bdv)
{
    const ht_real sp = (ht_real)N / 3;
    int b;
    if (t->lost == 0) t->spiral_i = 0;
    for (b = 0; b < HT_BUDGET; b++) {
        const int8_t *o = g_spiral[t->spiral_i % 48];
        ht_real fx, fy, wx, wy, du, dv, psr;
        t->spiral_i++;
        to_frame(t, o[0] * sp, o[1] * sp, &fx, &fy);
        wx = px + fx; wy = py + fy;
        extract(t, f, wx, wy, t->scale, t->theta, t->P);
        respond(t, &du, &dv, &psr);
        if (psr > bpsr) { bpsr = psr; bx = wx; by = wy; bdu = du; bdv = dv; }
    }
    if (bpsr >= t->psr_reacq) {
        lock(t, f, bx, by, bdu, bdv);
        return;
    }
    t->lost++;
    t->cx = px;
    t->cy = py;
}

/* ---- genel arayuz ------------------------------------------------------- */
void ht_init(ht_tracker *t, const ht_frame *f, ht_box box)
{
    int k, p;
    tables_init();
    memset(t, 0, sizeof(*t));
    t->pad = 2; t->sad_tau = (ht_real)0.45; t->psr_tau = 7; t->psr_reacq = 9;
    t->lr = (ht_real)0.1; t->lam = (ht_real)0.1; t->tmpl_lr = (ht_real)0.05; t->max_skip = 10;
    /* 8 bit girdide degerler 0..255; Python 0..1 olcegindeki eps = 1e-5 ile ayni sonuc */
    t->eps = (ht_real)(f->fmt == HT_FMT_U8 ? 255e-5 : 1e-5);

    t->cx = box.cx; t->cy = box.cy; t->w0 = box.w; t->h0 = box.h;
    t->base = box.w > box.h ? box.w : box.h;
    t->scale = 1; t->theta = 0;

    /* MOSSE ilk egitimi: asil yama + 7 kucuk olcek/donus oynatmasi, ortalama */
    for (p = 0; p < 8; p++) {
        if (p == 0) extract(t, f, t->cx, t->cy, 1, 0, t->P);
        else extract(t, f, t->cx, t->cy, (ht_real)k_perturb[p - 1][0], (ht_real)k_perturb[p - 1][1], t->P);
        if (p == 0) memcpy(t->T, t->P, sizeof(t->T));
        spectrum(t, t->P);
        for (k = 0; k < NS; k++) {
            const ht_real fr = t->Fr[k], fi = -t->Fi[k];
            t->Ar[k] += g_Gr[k] * fr - g_Gi[k] * fi;
            t->Ai[k] += g_Gr[k] * fi + g_Gi[k] * fr;
            t->B[k] += t->Fr[k] * fr - t->Fi[k] * fi;
        }
    }
    for (k = 0; k < NS; k++) { t->Ar[k] /= 8; t->Ai[k] /= 8; t->B[k] /= 8; }
    refresh_H(t);
}

ht_box ht_update(ht_tracker *t, const ht_frame *f, ht_info *info)
{
    const ht_real px = t->cx, py = t->cy;
    int tier = -1;
    ht_real psr = -1, du, dv;
    ht_box out;

    extract(t, f, px, py, t->scale, t->theta, t->P);
    if (t->lost == 0 && t->skips < t->max_skip && sad_search(t, &du, &dv)) {
        ht_real dx, dy;
        to_frame(t, du, dv, &dx, &dy);
        t->cx = px + dx;
        t->cy = py + dy;
        t->skips++;
        tier = 0;
    }
    if (tier < 0) {
        respond(t, &du, &dv, &psr);
        if (t->lost == 0 && psr >= t->psr_tau) {
            lock(t, f, px, py, du, dv);
            tier = 1;
        } else {
            budget_search(t, f, px, py, psr, px, py, du, dv);
            tier = 2;
        }
    }
    if (info) { info->tier = tier; info->lost = t->lost > 0; info->psr = psr; }
    out.cx = t->cx; out.cy = t->cy; out.w = t->w0 * t->scale; out.h = t->h0 * t->scale;
    return out;
}

void ht_init_p(ht_tracker *t, const ht_frame *f, const ht_box *box) { ht_init(t, f, *box); }

void ht_update_p(ht_tracker *t, const ht_frame *f, ht_box *out, ht_info *info)
{
    *out = ht_update(t, f, info);
}
