/*
 * ht_mcu_bench: ht_core'u kartta (kamerasiz) olcen ve dogrulayan program.
 *
 * Test kareleri ve PC'de hesaplanmis beklenen sonuclar ht_testdata.h icinde
 * flash bellege gomuludur (make_testdata.py uretir). Program:
 *   - her kareyi DWT cevrim sayaciyla zamanlar (kademe bazinda ort./en kotu)
 *   - her karenin kutusunu PC sonucuyla karsilastirir (dogruluk kontrolu)
 *   - sonucu metin olarak ht_port_write() ile yazar (UART vb.)
 *
 * Karta ozel tek gereken: ht_port_write() fonksiyonunu yazmak (bkz. README_STM32.md).
 */
#ifndef HT_MCU_BENCH_H
#define HT_MCU_BENCH_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Kullanici saglar: metni seri porta (veya baska bir yere) yazar. */
void ht_port_write(const char *s);

/* cpu_hz: cekirdek saat frekansi (STM32 HAL'de SystemCoreClock).
   reps: test dizisi kac kez tekrar oynatilsin (zamanlama ornegi icin; 1+).
   Donus: 0 = tum kareler PC ile eslesti, 1 = sapma var. */
int ht_mcu_bench_run(uint32_t cpu_hz, int reps);

#ifdef __cplusplus
}
#endif
#endif
