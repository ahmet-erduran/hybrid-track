/*
 * ht_core: mikrodenetleyici icin tek hedef takipcisi ("core" yapisi).
 *
 * Python karsiligi: hybrid_track/trackers.py, make("core").
 *   - hedefe gore olceklenen sabit 64x64 pencerede (fovea) gri MOSSE
 *   - kademe 0: sablon blogu +-2 piksel SAD aramasi (ucuz yol)
 *   - kayipta kare basina en fazla HT_BUDGET pencerelik spiral arama
 *   - Kalman, olcek tahmini, dinamik bellek YOK; tum bellek ht_tracker icinde
 *
 * Derleme secenekleri:
 *   HT_DOUBLE  : hesaplar double ile (Python ile kare kare esleme testi icin)
 *   HT_N=32    : 32x32 pencere (~28 KB RAM; STM32F401 gibi 64 KB'lik kartlar icin).
 *                Varsayilan 64 (~107 KB). Python karsiligi Params(size=32).
 *                tanimli degilse float (mikrodenetleyici icin)
 *
 * Kullanim:
 *   static ht_tracker trk;              // ~92 KB (float), dinamik bellek yok
 *   ht_frame f = { pixels, HT_FMT_U8, width, height, stride };
 *   ht_init(&trk, &f, box);             // hedef bir kez isaretlenir
 *   for (;;) { ht_box b = ht_update(&trk, &f, &info); }
 */
#ifndef HT_CORE_H
#define HT_CORE_H

#include <stddef.h>
#include <stdint.h>

#ifdef HT_DOUBLE
typedef double ht_real;
#else
typedef float ht_real;
#endif

/* Projeye ozel ayar: derleme yolunda ht_config.h varsa (orn. #define HT_N 32) okunur;
   boylece IDE'de tanim girmeye gerek kalmaz. */
#if defined(__has_include)
#if __has_include("ht_config.h")
#include "ht_config.h"
#endif
#endif

#ifndef HT_N
#define HT_N 64                 /* fovea kenari: derlemede -DHT_N=32 ile degistirilebilir */
#endif
#if HT_N == 64
#define HT_LOG2N 6
#elif HT_N == 32
#define HT_LOG2N 5
#else
#error "HT_N 32 ya da 64 olmali (radix-2 FFT)"
#endif
#define HT_NN (HT_N * HT_N)
#define HT_NH (HT_N / 2 + 1)    /* gercel FFT: yari spektrum sutun sayisi (33) */
#define HT_NS (HT_N * HT_NH)    /* yari spektrum eleman sayisi (2112) */
#define HT_BUDGET 4             /* kayipta kare basina en fazla ek pencere */

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    HT_FMT_U8 = 0,   /* 8 bit gri, 0..255 (kamera) */
    HT_FMT_F32 = 1   /* float gri, 0..1 (Python ile esleme testi) */
} ht_fmt;

typedef struct {
    const void *data;
    ht_fmt fmt;
    int width, height;
    int stride;      /* satir basina ORNEK sayisi (bayt degil) */
} ht_frame;

typedef struct {
    ht_real cx, cy, w, h;   /* merkez ve boyut, piksel */
} ht_box;

typedef struct {
    int tier;        /* 0: ucuz yol, 1: tam korelasyon, 2: arama/kayip */
    int lost;        /* 1: hedef kayip sayiliyor */
    ht_real psr;     /* tepe kalitesi (kademe 0'da -1) */
} ht_info;

typedef struct {
    /* parametreler (ht_init varsayilanlari Python Params ile ayni) */
    ht_real pad, sad_tau, psr_tau, psr_reacq, lr, lam, tmpl_lr;
    int max_skip;

    /* durum */
    ht_real cx, cy, w0, h0, base, scale, theta, eps;
    int skips, lost, spiral_i, n_locks;

    /* filtre, yari spektrumda (goruntu gercel oldugu icin diger yari eslenik):
       H = A / (B + lam), yalnizca filtre guncellenince yeniden hesaplanir */
    ht_real Ar[HT_NS], Ai[HT_NS], B[HT_NS];
    ht_real Hr[HT_NS], Hi[HT_NS];
    ht_real T[HT_NN];                    /* kademe 0 sablonu */

    /* calisma alanlari */
    ht_real P[HT_NN];                    /* yama; yanit hesabindan sonra yanit haritasi */
    ht_real Fr[HT_NS], Fi[HT_NS];        /* yama spektrumu */
} ht_tracker;

size_t ht_sizeof(void);
size_t ht_static_bytes(void);   /* tum takipcilerin paylastigi sabit tablolar */

void ht_init(ht_tracker *t, const ht_frame *f, ht_box box);
ht_box ht_update(ht_tracker *t, const ht_frame *f, ht_info *info);

/* ctypes icin isaretci tabanli surumler */
void ht_init_p(ht_tracker *t, const ht_frame *f, const ht_box *box);
void ht_update_p(ht_tracker *t, const ht_frame *f, ht_box *out, ht_info *info);

#ifdef __cplusplus
}
#endif
#endif
