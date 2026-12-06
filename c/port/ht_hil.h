/*
 * ht_hil: "donanim dongude" test. PC kareyi USB/seri porttan gonderir, kart
 * takipciyi calistirir ve sonucu geri yollar. Kamera gerekmez.
 *
 * Protokol (kucuk uclu / little-endian):
 *   PC -> kart:  'H' 'T' tip(1) seq(2) w(2) h(2) [tip='I' ise kutu: 4 x float32 cx cy w h]
 *                pikseller (w*h bayt, 8 bit gri) toplam(1)
 *                tip: 'I' = bu kareyle baslat, 'U' = guncelle
 *                toplam: 'H' 'T' sonrasindaki tum baytlarin 256'ya gore toplami
 *   kart -> PC:  'H' 'T' 'R' seq(2) durum(1) kademe(1) kayip(1) cx cy w (3 x float32)
 *                cevrim(4, uint32)   => toplam 24 bayt
 *                (core yapisinda olcek sabit: kutu yuksekligi baslangictaki gibi kalir)
 *                durum: 0 tamam, 1 toplam hatasi, 2 kare cok buyuk, 3 baslatilmadi
 *
 * PC her kare icin cevabi bekler (dur-ve-bekle); bu yuzden tek tampon yeterli.
 *
 * Karta ozel gereken iki sey:
 *   - Gelen baytlari ht_hil_feed()'e verin (orn. USB CDC alma geri cagrisinda).
 *   - ht_port_send() fonksiyonunu yazin (orn. CDC_Transmit_FS).
 *   - Ana dongude ht_hil_poll() cagirin (takip kesmede degil burada calisir).
 */
#ifndef HT_HIL_H
#define HT_HIL_H

#include <stdint.h>

#ifndef HT_HIL_MAX_W
#define HT_HIL_MAX_W 160
#endif
#ifndef HT_HIL_MAX_H
#define HT_HIL_MAX_H 120
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* Kullanici saglar: n bayti PC'ye gonderir. 0 = basarili. */
int ht_port_send(const uint8_t *data, uint32_t n);

void ht_hil_init(uint32_t cpu_hz);
void ht_hil_feed(const uint8_t *data, uint32_t n);   /* kesme baglaminda cagrilabilir */
int ht_hil_poll(void);                                /* 1 = bir kare islendi */

#ifdef __cplusplus
}
#endif
#endif
