/*
 * ht_hil.c - bkz. ht_hil.h
 *
 * HT_HOST tanimliysa PC'de DLL olarak derlenir (hil_host.py --loopback):
 * ht_port_send ciktiyi bir tampona yazar, PC bunu ht_hil_host_read ile okur.
 */
#include "ht_hil.h"

#include <string.h>

#include "ht_core.h"

/* ---- zamanlama ---------------------------------------------------------- */
#ifdef HT_HOST
#include <windows.h>
static void cyc_init(void) {}
static uint32_t cyc_now(void)
{
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    return (uint32_t)c.QuadPart;
}
#else
#define DEMCR (*(volatile uint32_t *)0xE000EDFCu)
#define DWT_CTRL (*(volatile uint32_t *)0xE0001000u)
#define DWT_CYCCNT (*(volatile uint32_t *)0xE0001004u)
#define DWT_LAR (*(volatile uint32_t *)0xE0001FB0u)
static void cyc_init(void)
{
    DEMCR |= (1u << 24);
    DWT_LAR = 0xC5ACCE55u;
    DWT_CYCCNT = 0;
    DWT_CTRL |= 1u;
}
static uint32_t cyc_now(void) { return DWT_CYCCNT; }
#endif

/* ---- durum -------------------------------------------------------------- */
enum { S_H, S_T, S_HDR, S_BOX, S_PIX, S_SUM };

static ht_tracker g_trk;
static uint8_t g_frame[HT_HIL_MAX_W * HT_HIL_MAX_H];
static uint8_t g_hdr[7];          /* tip seq(2) w(2) h(2) */
static uint8_t g_box[16];
static volatile int g_state = S_H;
static volatile uint32_t g_idx, g_need;
static volatile uint8_t g_sum, g_rx_sum;
static volatile int g_ready = 0;  /* 1 = tam kare var, poll isleyecek */
static int g_inited = 0;

void ht_hil_init(uint32_t cpu_hz)
{
    (void)cpu_hz;
    cyc_init();
    g_state = S_H;
    g_ready = 0;
    g_inited = 0;
}

static uint16_t u16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }

void ht_hil_feed(const uint8_t *d, uint32_t n)
{
    uint32_t i;
    for (i = 0; i < n; i++) {
        const uint8_t b = d[i];
        if (g_ready) return;                       /* onceki kare islenmeden yeni bayt: yok say */
        switch (g_state) {
        case S_H: if (b == 'H') g_state = S_T; break;
        case S_T: g_state = (b == 'T') ? S_HDR : (b == 'H' ? S_T : S_H); g_idx = 0; g_sum = 0; break;
        case S_HDR:
            g_hdr[g_idx++] = b; g_sum += b;
            if (g_idx == 7) {
                const uint32_t w = u16(g_hdr + 3), h = u16(g_hdr + 5);
                g_need = w * h;
                g_idx = 0;
                if (g_hdr[0] != 'I' && g_hdr[0] != 'U') { g_state = S_H; break; }
                g_state = (g_hdr[0] == 'I') ? S_BOX : S_PIX;
            }
            break;
        case S_BOX:
            g_box[g_idx++] = b; g_sum += b;
            if (g_idx == 16) { g_idx = 0; g_state = S_PIX; }
            break;
        case S_PIX:
            if (g_idx < sizeof(g_frame)) g_frame[g_idx] = b;
            g_idx++; g_sum += b;
            if (g_idx >= g_need) g_state = S_SUM;
            break;
        case S_SUM:
            g_rx_sum = b;
            g_state = S_H;
            g_ready = 1;
            break;
        }
    }
}

static void put_f32(uint8_t *p, float v) { memcpy(p, &v, 4); }

int ht_hil_poll(void)
{
    /* static: USB CDC gonderimi arka planda bu tampondan okur; yigin tamponu
       fonksiyon donunce bozulurdu */
    static uint8_t out[24];
    uint8_t status = 0;
    int tier = -1, lost = 0;
    uint32_t cyc = 0;
    ht_box b = {0, 0, 0, 0};
    const uint16_t w = u16(g_hdr + 3), h = u16(g_hdr + 5);
    if (!g_ready) return 0;

    if (g_rx_sum != g_sum) status = 1;
    else if ((uint32_t)w * h > sizeof(g_frame) || w < 8 || h < 8) status = 2;
    else if (g_hdr[0] == 'U' && !g_inited) status = 3;
    else {
        ht_frame f;
        uint32_t t0;
        f.data = g_frame; f.fmt = HT_FMT_U8; f.width = w; f.height = h; f.stride = w;
        if (g_hdr[0] == 'I') {
            float bx[4];
            ht_box ib;
            memcpy(bx, g_box, 16);
            ib.cx = bx[0]; ib.cy = bx[1]; ib.w = bx[2]; ib.h = bx[3];
            t0 = cyc_now();
            ht_init(&g_trk, &f, ib);
            cyc = cyc_now() - t0;
            g_inited = 1;
            b = ib; tier = 1;
        } else {
            ht_info info;
            t0 = cyc_now();
            b = ht_update(&g_trk, &f, &info);
            cyc = cyc_now() - t0;
            tier = info.tier; lost = info.lost;
        }
    }
    out[0] = 'H'; out[1] = 'T'; out[2] = 'R';
    out[3] = g_hdr[1]; out[4] = g_hdr[2];              /* seq */
    out[5] = status; out[6] = (uint8_t)(int8_t)tier; out[7] = (uint8_t)lost;
    put_f32(out + 8, (float)b.cx); put_f32(out + 12, (float)b.cy);
    put_f32(out + 16, (float)b.w);
    /* h yerine 4 bayt cevrim sayisi: kutu yuksekligi PC'de bilinir (sabit oran) */
    memcpy(out + 20, &cyc, 4);
    g_ready = 0;
    ht_port_send(out, sizeof(out));
    return 1;
}

/* ---- PC (loopback) ------------------------------------------------------ */
#ifdef HT_HOST
static uint8_t g_txbuf[256];
static uint32_t g_txlen = 0;

int ht_port_send(const uint8_t *data, uint32_t n)
{
    if (g_txlen + n > sizeof(g_txbuf)) return 1;
    memcpy(g_txbuf + g_txlen, data, n);
    g_txlen += n;
    return 0;
}

uint32_t ht_hil_host_read(uint8_t *dst, uint32_t cap)
{
    uint32_t n = g_txlen < cap ? g_txlen : cap;
    memcpy(dst, g_txbuf, n);
    memmove(g_txbuf, g_txbuf + n, g_txlen - n);
    g_txlen -= n;
    return n;
}

uint32_t ht_hil_ram_bytes(void) { return (uint32_t)(sizeof(g_trk) + sizeof(g_frame) + ht_static_bytes()); }
#endif
