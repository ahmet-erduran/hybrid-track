# ht_core'u STM32 kartında ölçmek

Bu klasördeki program **kamera gerektirmez.** Test kareleri ve PC'de hesaplanmış beklenen
sonuçlar flash belleğe gömülüdür. Program kartta:

1. Her kareyi işlemcinin çevrim sayacıyla (DWT) zamanlar: kademe bazında ortalama ve en kötü süre.
2. Her karenin sonucunu PC sonucuyla karşılaştırır: kartta da aynı şeyi hesapladığının kanıtı.
3. Sonucu seri porttan yazar ve `SONUC: GECTI` ya da `SONUC: SAPMA VAR` ile bitirir.

## Hangi kart?

İhtiyaç: ~107 KB RAM (takipçi 91.984 B + tablolar 17.568 B) + yığın, test verisi için
~600 KB flash (azaltılabilir), donanımsal FPU'lu Cortex-M4/M7.

| Kart | Çekirdek | RAM / Flash | Uygunluk |
|---|---|---|---|
| **NUCLEO-H743ZI2** | Cortex-M7, 480 MHz | 1 MB / 2 MB | **En iyi seçim.** Rahat sığar, en hızlı; ST-LINK dahili |
| NUCLEO-F767ZI / NUCLEO-F746ZG | Cortex-M7, 216 MHz | 512 / 320 KB, 2 / 1 MB | Rahat sığar |
| STM32F4DISCOVERY (F407) | Cortex-M4F, 168 MHz | 192 KB / 1 MB | Sığar; üniversitelerde yaygın |
| NUCLEO-F446RE | Cortex-M4F, 180 MHz | 128 KB / 512 KB | Sınırda; test verisini küçültün (aşağıda) |
| STM32H747I-DISCO / STM32F746G-DISCO | Cortex-M7 | ≥ 320 KB | Kamera bağlantısı var: ileride canlı deneme için |

Elde hangisi varsa onunla başlanabilir. Program karttan bağımsızdır; yalnızca seri porta yazma
fonksiyonu karta göre değişir.

## Gereken dosyalar

| Dosya | Nereye |
|---|---|
| `c/ht_core.h`, `c/port/ht_mcu_bench.h`, `c/port/ht_testdata.h` | `Core/Inc` |
| `c/ht_core.c`, `c/port/ht_mcu_bench.c` | `Core/Src` |

`ht_testdata.h` hazır üretilmiştir (Jogging dizisi, 30 kare, 160×131, ~614 KB). Flash küçükse
yeniden üretin:

```bash
python c/port/make_testdata.py data/otb_test/Jogging --width 120 --frames 20
```

## Adım adım (STM32CubeIDE, örnek: NUCLEO-H743ZI2)

1. **Proje oluştur:** File → New → STM32 Project → *Board Selector* → kartı seç →
   "Initialize all peripherals with their default mode?" → **Yes**.
   Bu, ST-LINK sanal seri portuna bağlı UART'ı 115200 baud olarak ayarlar
   (Nucleo-144'te `huart3`, Nucleo-64'te `huart2`).
2. **Saat:** `.ioc` → *Clock Configuration* → HCLK'yi kartın en yüksek değerine ayarlayın
   (H743: 480 MHz; F767: 216 MHz). Varsayılan bazen çok düşüktür; program ölçülen saati
   ekrana yazar, kontrol edin.
3. **Önbellek (yalnız F7/H7):** `.ioc` → *System Core* → *CORTEX_M7* → *CPU ICache* ve
   *CPU DCache* → **Enabled**. Bu, süreyi belirgin etkiler.
4. **Dosyaları kopyalayın** (yukarıdaki tablo).
5. **Derleyici ayarları:** Project → Properties → C/C++ Build → Settings → MCU GCC Compiler:
   - *Optimization:* `-O2`
   - *Miscellaneous → Other flags:* `-ffp-contract=off`
     (GCC çarpma+toplamayı tek komutta birleştirir; bu, sonucu PC'den milyonda bir farklı
     yapar ve takip zamanla ayrışabilir. Kapatınca PC ile bit bit aynı sonuç beklenir.)
6. **`main.c`'ye ekleyin:**

   ```c
   /* USER CODE BEGIN Includes */
   #include <string.h>
   #include "ht_mcu_bench.h"
   /* USER CODE END Includes */

   /* USER CODE BEGIN 0 */
   void ht_port_write(const char *s)
   {
       HAL_UART_Transmit(&huart3, (uint8_t *)s, (uint16_t)strlen(s), HAL_MAX_DELAY);
   }
   /* USER CODE END 0 */

   /* USER CODE BEGIN 2 */
   ht_mcu_bench_run(SystemCoreClock, 20);   /* 20 tekrar */
   /* USER CODE END 2 */
   ```

   Kartınızın UART tanıtıcısı farklıysa (`huart2` vb.) değiştirin.
7. **Çalıştırın** (Run) ve seri terminali açın: 115200 baud, 8N1.
   CubeIDE'de: *Console* → *Open Console* → *Command Shell Console* → *Serial Port*;
   ya da PuTTY / Tera Term.

## Beklenen çıktı

PC'de (`c\build\ht_mcu_bench_host.exe`) aynı program şunu verir; kartta süreler farklı,
doğruluk satırı aynı olmalıdır:

```
== ht_core kart olcumu ==
dizi: Jogging [70..99], 30 kare, 160x131, tekrar: 20
bellek: takipci 91984 B + tablolar 17568 B (ht_real 4 B)
saat: 480000000 Hz
ilk kurulum (ht_init): ... us
ortalama: ... us/kare  (~... FPS)
  kademe 0: 240 kare, ort ... us, en kotu ... us, ort ... cevrim
  kademe 1: 80 kare, ort ... us, en kotu ... us, ort ... cevrim
  kademe 2: 260 kare, ort ... us, en kotu ... us, ort ... cevrim
dogruluk: PC ile en buyuk konum farki 0.000 piksel, kademe uyusmazligi 0
SONUC: GECTI
```

Bu çıktının tamamını kaydedin; sonuçları değerlendirmek için gereken her şey içinde.
Kartlar arası karşılaştırmada en taşınabilir ölçü **kademe başına ortalama çevrim** sayısıdır.

Not: Bu test dizisinde kayıp araması (kademe 2) bilerek sık; gerçek kullanımdaki ortalama
süre daha düşüktür (test setinde karelerin ~%13'ü kademe 2).

## Sorun giderme

| Belirti | Neden / çözüm |
|---|---|
| Bağlayıcı: `region RAM overflowed` | H7'de varsayılan bağlayıcı betiği değişkenleri 128 KB'lik DTCM'e koyar. `STM32H743ZITX_FLASH.ld` içinde `.bss` bölümünün `>DTCMRAM` hedefini `>RAM_D1` yapın. F446'da test verisini küçültün. |
| Bağlayıcı: `region FLASH overflowed` | `make_testdata.py` ile daha az kare / daha küçük genişlik üretin. |
| `SONUC: SAPMA VAR`, fark < 0.5 piksel | Derleyici kayan nokta farkı (adım 5'teki `-ffp-contract=off` eksik olabilir). Süre ölçümleri yine geçerlidir. |
| `SONUC: SAPMA VAR`, fark büyük | Dosyalar uyumsuz olabilir: `ht_core.c` ve `ht_testdata.h` aynı sürümden olmalı. |
| Seri portta hiçbir şey yok | UART tanıtıcısı (`huart3`/`huart2`) ya da baud hızı yanlış; ST-LINK sanal COM portunu seçin. |
| Süreler beklenenden çok yüksek | HCLK düşük kalmış ya da önbellek kapalı (adım 2 ve 3). |
