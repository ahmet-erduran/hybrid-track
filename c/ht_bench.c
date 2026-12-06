/*
 * ht_bench: ht_core'un kare basina suresini olcer (Python'dan bagimsiz, saf C).
 *
 * Girdi dosyasi (Python'un yazdigi): int32 n, w, h; float32 cx, cy, bw, bh;
 * ardindan n adet w*h bayt 8 bit gri kare.
 * Kullanim: ht_bench.exe dizi1.bin [dizi2.bin ...]
 *
 * Not: masaustu islemcide olculur; mikrodenetleyici suresini dogrudan vermez.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>

#include "ht_core.h"

static ht_tracker g_trk;   /* statik: dinamik bellek yok */

static int cmp_d(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

int main(int argc, char **argv)
{
    LARGE_INTEGER fq;
    double *all = NULL, tsum[3] = {0, 0, 0}, tmax[3] = {0, 0, 0};
    long tcnt[3] = {0, 0, 0}, total = 0, cap = 0;
    int a;
    QueryPerformanceFrequency(&fq);
    SetThreadAffinityMask(GetCurrentThread(), 1);
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST);

    printf("ht_tracker boyutu: %zu bayt, paylasilan tablolar: %zu bayt, ht_real: %zu bayt\n",
           ht_sizeof(), ht_static_bytes(), sizeof(ht_real));
    for (a = 1; a < argc; a++) {
        FILE *fp = fopen(argv[a], "rb");
        int hdr[3], i;
        float box[4];
        unsigned char *frames;
        size_t fsz;
        ht_frame f;
        ht_box b;
        if (!fp) { printf("acilamadi: %s\n", argv[a]); return 1; }
        if (fread(hdr, 4, 3, fp) != 3 || fread(box, 4, 4, fp) != 4) { fclose(fp); return 1; }
        fsz = (size_t)hdr[1] * hdr[2];
        frames = (unsigned char *)malloc(fsz * hdr[0]);   /* yalnizca test duzenegi */
        if (!frames || fread(frames, 1, fsz * hdr[0], fp) != fsz * hdr[0]) { fclose(fp); return 1; }
        fclose(fp);
        if (total + hdr[0] > cap) {
            cap = (total + hdr[0]) * 2;
            all = (double *)realloc(all, sizeof(double) * cap);
        }
        f.fmt = HT_FMT_U8; f.width = hdr[1]; f.height = hdr[2]; f.stride = hdr[1];
        f.data = frames;
        b.cx = box[0]; b.cy = box[1]; b.w = box[2]; b.h = box[3];
        ht_init(&g_trk, &f, b);
        for (i = 1; i < hdr[0]; i++) {
            LARGE_INTEGER t0, t1;
            ht_info info;
            double us;
            f.data = frames + fsz * i;
            QueryPerformanceCounter(&t0);
            ht_update(&g_trk, &f, &info);
            QueryPerformanceCounter(&t1);
            us = 1e6 * (double)(t1.QuadPart - t0.QuadPart) / (double)fq.QuadPart;
            all[total++] = us;
            tsum[info.tier] += us; tcnt[info.tier]++;
            if (us > tmax[info.tier]) tmax[info.tier] = us;
        }
        free(frames);
    }
    {
        double s = 0;
        long i;
        int k;
        for (i = 0; i < total; i++) s += all[i];
        qsort(all, total, sizeof(double), cmp_d);
        printf("kare: %ld  ortalama: %.1f us  medyan: %.1f us  p99: %.1f us  en kotu: %.1f us\n",
               total, s / total, all[total / 2], all[(long)(total * 0.99)], all[total - 1]);
        for (k = 0; k < 3; k++)
            if (tcnt[k])
                printf("  kademe %d: %5.1f%% kare, ortalama %.1f us, en kotu %.1f us\n",
                       k, 100.0 * tcnt[k] / total, tsum[k] / tcnt[k], tmax[k]);
    }
    free(all);
    return 0;
}
