/*
 * ht_mcu_bench.c - bkz. ht_mcu_bench.h
 *
 * Bilerek printf kullanilmaz (gomulu sistemde float printf ayrica baglama ister);
 * tum sayilar tamsayi olarak bicimlendirilir.
 *
 * HT_HOST tanimliysa PC'de calisir (zamanlama QueryPerformanceCounter / clock ile);
 * aksi halde Cortex-M DWT cevrim sayaci kullanilir (M3/M4/M7/M33/M55).
 */
#include "ht_mcu_bench.h"

#include "ht_core.h"
#include "ht_testdata.h"

/* ---- zamanlama ---------------------------------------------------------- */
#ifdef HT_HOST
#include <windows.h>
static uint64_t g_host_hz;
static void cyc_init(void)
{
    LARGE_INTEGER f;
    QueryPerformanceFrequency(&f);
    g_host_hz = (uint64_t)f.QuadPart;
}
static uint64_t cyc_now(void)
{
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    return (uint64_t)c.QuadPart;
}
#else
/* Cortex-M mimari yazmaclari (tum STM32 M3/M4/M7'de ayni adresler) */
#define DEMCR (*(volatile uint32_t *)0xE000EDFCu)
#define DWT_CTRL (*(volatile uint32_t *)0xE0001000u)
#define DWT_CYCCNT (*(volatile uint32_t *)0xE0001004u)
#define DWT_LAR (*(volatile uint32_t *)0xE0001FB0u)
static void cyc_init(void)
{
    DEMCR |= (1u << 24);          /* TRCENA */
    DWT_LAR = 0xC5ACCE55u;        /* Cortex-M7'de DWT kilidini acar; digerlerinde etkisiz */
    DWT_CYCCNT = 0;
    DWT_CTRL |= 1u;               /* CYCCNTENA */
}
static uint64_t cyc_now(void) { return DWT_CYCCNT; }   /* 32 bit; kare basina tasma yok */
#endif

/* ---- tamsayi bicimlendirme ---------------------------------------------- */
static void put(const char *s) { ht_port_write(s); }

static void put_u(uint64_t v)
{
    char b[24];
    int i = 23;
    b[i] = 0;
    do { b[--i] = (char)('0' + v % 10); v /= 10; } while (v && i > 0);
    put(b + i);
}

/* v / 10^dec ondalikli yazar: put_fix(12345, 1) -> "1234.5" */
static void put_fix(uint64_t v, int dec)
{
    uint64_t p = 1;
    int i;
    char b[8];
    for (i = 0; i < dec; i++) p *= 10;
    put_u(v / p);
    if (dec > 0) {
        uint64_t r = v % p;
        put(".");
        for (i = dec - 1; i >= 0; i--) { b[i] = (char)('0' + r % 10); r /= 10; }
        b[dec] = 0;
        put(b);
    }
}

static ht_tracker g_trk;   /* statik: dinamik bellek yok */

int ht_mcu_bench_run(uint32_t cpu_hz, int reps)
{
    uint64_t sum[3] = {0, 0, 0}, mx[3] = {0, 0, 0}, cnt[3] = {0, 0, 0}, init_cyc = 0, all = 0, n = 0;
    uint64_t hz;
    double maxdev = 0;
    int mism_tier = 0, r, i, k;
    ht_frame f;
    ht_box b0;

    cyc_init();
#ifdef HT_HOST
    hz = g_host_hz;
    (void)cpu_hz;
#else
    hz = cpu_hz;
#endif
    if (reps < 1) reps = 1;
    f.fmt = HT_FMT_U8; f.width = HT_TD_W; f.height = HT_TD_H; f.stride = HT_TD_W;
    b0.cx = HT_TD_BOX[0]; b0.cy = HT_TD_BOX[1]; b0.w = HT_TD_BOX[2]; b0.h = HT_TD_BOX[3];

    put("\r\n== ht_core kart olcumu ==\r\n");
    put("dizi: "); put(HT_TD_NAME); put(", "); put_u(HT_TD_N); put(" kare, ");
    put_u(HT_TD_W); put("x"); put_u(HT_TD_H); put(", tekrar: "); put_u((uint64_t)reps); put("\r\n");
    put("bellek: takipci "); put_u(ht_sizeof()); put(" B + tablolar "); put_u(ht_static_bytes());
    put(" B (ht_real "); put_u(sizeof(ht_real)); put(" B)\r\n");
    put("saat: "); put_u(hz); put(" Hz\r\n");

    for (r = 0; r < reps; r++) {
        uint64_t t0;
        f.data = HT_TD_FRAMES[0];
        t0 = cyc_now();
        ht_init(&g_trk, &f, b0);
        init_cyc = cyc_now() - t0;
        for (i = 1; i < HT_TD_N; i++) {
            ht_info info;
            ht_box b;
            uint64_t dt;
            f.data = HT_TD_FRAMES[i];
            t0 = cyc_now();
            b = ht_update(&g_trk, &f, &info);
            dt = (cyc_now() - t0) & 0xFFFFFFFFu;
            if (info.tier >= 0 && info.tier < 3) {
                sum[info.tier] += dt; cnt[info.tier]++;
                if (dt > mx[info.tier]) mx[info.tier] = dt;
            }
            all += dt; n++;
            if (r == 0) {   /* dogruluk: PC'deki float surumun sonucuyla karsilastir */
                const float *e = HT_TD_EXPECT[i - 1];
                double d[2];
                d[0] = (double)b.cx - e[0]; d[1] = (double)b.cy - e[1];
                for (k = 0; k < 2; k++) {
                    if (d[k] < 0) d[k] = -d[k];
                    if (d[k] > maxdev) maxdev = d[k];
                }
                if (info.tier != (int)e[4]) mism_tier++;
            }
        }
    }

    /* sureler: mikrosaniye, 1 ondalik = cevrim * 10 / (hz / 1e6) */
    put("ilk kurulum (ht_init): "); put_fix(init_cyc * 10000000ull / hz, 1); put(" us\r\n");
    put("ortalama: "); put_fix(all * 10000000ull / hz / (n ? n : 1), 1); put(" us/kare");
    if (all) { put("  (~"); put_u((uint64_t)n * hz / all); put(" FPS)"); }
    put("\r\n");
    for (k = 0; k < 3; k++) {
        if (!cnt[k]) continue;
        put("  kademe "); put_u((uint64_t)k); put(": "); put_u(cnt[k]); put(" kare, ort ");
        put_fix(sum[k] * 10000000ull / hz / cnt[k], 1); put(" us, en kotu ");
        put_fix(mx[k] * 10000000ull / hz, 1); put(" us, ort ");
        put_u(sum[k] / cnt[k]); put(" cevrim\r\n");
    }
    put("dogruluk: PC ile en buyuk konum farki ");
    put_fix((uint64_t)(maxdev * 1000.0 + 0.5), 3); put(" piksel, kademe uyusmazligi ");
    put_u((uint64_t)mism_tier); put("\r\n");
    if (maxdev < 0.01 && mism_tier == 0) { put("SONUC: GECTI\r\n"); return 0; }
    put("SONUC: SAPMA VAR (derleyici farki olabilir; README_STM32.md'ye bakin)\r\n");
    return 1;
}
