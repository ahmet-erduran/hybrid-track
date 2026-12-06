# STM32F401 (Black Pill) ile donanım döngüde test

Laptop kamerası ya da hazır bir video "kamera" gibi kullanılır:

```
kamera / video ──> PC (hil_host.py) ──USB──> STM32F401: takipçi ──USB──> PC: kutu + süre
                                   └─ aynı kare PC'deki C kopyasında da çalışır, sonuçlar karşılaştırılır
```

- Kart her kareyi 160×120 gri olarak alır, 32×32 pencereli takipçiyi çalıştırır, kutuyu ve
  kaç işlemci çevrimi harcadığını geri yollar.
- Breadboard ya da ek kablo gerekmez: Black Pill'in USB-C girişi güç, programlama (DFU) ve
  veri için yeterli.
- Kartta gereken RAM: ~47 KB (takipçi + kare tamponu + tablolar); F401'de 64 KB var.

Not: Blue Pill (STM32F103, 20 KB RAM, FPU yok) bu iş için yetersiz.

## Gerekenler

- **STM32CubeIDE** (ücretsiz, st.com) — derleme
- **STM32CubeProgrammer** (ücretsiz, st.com) — USB ile karta yükleme (DFU)
- Veri taşıyabilen bir USB-C kablosu (yalnızca şarj kabloları çalışmaz)
- PC'de: `pip install pyserial`

## 1. Proje oluştur

**STM32CubeIDE 2.x** (örn. 2.3.0) içinde pin/saat/USB ayar aracı yoktur; proje ayrı kurulan
**STM32CubeMX** (klasik 6.x sürümü, ücretsiz) ile oluşturulur:

1. CubeMX: *File → New Project → MCU/MPU Selector* → `STM32F401CCUx` → Start Project.
2. Aşağıdaki tablodaki ayarları yap.
3. *Project Manager*: proje adı ve klasörü, **Toolchain / IDE: STM32CubeIDE** → **Generate Code**.
4. CubeIDE: *File → STM32 Project Create/Import → Import STM32 Project →
   STM32CubeMX/STM32CubeIDE Project* → CubeMX'in oluşturduğu klasörü seç.

(CubeIDE 1.x kullanıyorsan aynı ayarlar *File → New → STM32 Project* ile IDE içindeki `.ioc`
dosyasında yapılır.)

Ayarlar:

| Nerede | Ayar |
|---|---|
| System Core → RCC | High Speed Clock (HSE): **Crystal/Ceramic Resonator** (kartta 25 MHz kristal var) |
| System Core → SYS | Debug: **Serial Wire** |
| Connectivity → USB_OTG_FS | Mode: **Device_Only** |
| Middleware → USB_DEVICE | Class For FS IP: **Communication Device Class (Virtual Port Com)** |
| Clock Configuration | Input frequency **25** MHz, PLL Source **HSE**, HCLK **84** MHz. "48MHz Clocks" kutusu **48** olmalı (örnek: PLLM 25, PLLN 336, PLLP /4, PLLQ 7) |
| Project Manager → Project | Minimum Stack Size: **0x800** |

Kaydet → kod üretilsin (Yes).

## 2. Dosyaları kopyala

| Dosya | Nereye |
|---|---|
| `c/ht_core.h`, `c/port/ht_hil.h` | `Core/Inc` |
| `c/ht_core.c`, `c/port/ht_hil.c` | `Core/Src` |

## 3. Pencere boyutu ve derleyici ayarları

IDE ayarı gerekmez:
- `Core/Inc/ht_config.h` dosyasına `#define HT_N 32` yazın; `ht_core.h` bu dosyayı varsa
  kendisi okur. (Yoksa 64×64 derlenir, ~107 KB ister, "RAM overflowed" hatası verir.)
- `ht_core.c`, ARM GCC'de kendi içinde `-O2` ve `-ffp-contract=off` açar; IDE'nin varsayılan
  optimizasyonsuz derlemesinde bile takipçi hızlı ve PC ile bit bit aynı çalışır.

Doğrulanmış boyutlar (CubeIDE 2.3.0'daki ARM GCC 14.3, `-Wall -Wdouble-promotion` uyarısız):
flash ~48.6 KB / 256 KB, RAM ~59.9 KB / 64 KB (yığın ve USB tamponları dahil).

## 4. Kod ekle

**`Core/Src/usbd_cdc_if.c`** (USB_DEVICE/App altında):

```c
/* USER CODE BEGIN INCLUDE */
#include "ht_hil.h"
/* USER CODE END INCLUDE */
```

`CDC_Receive_FS` fonksiyonunda, `USBD_CDC_SetRxBuffer` satırından **önce**:

```c
  /* USER CODE BEGIN 6 */
  ht_hil_feed(Buf, *Len);
  USBD_CDC_SetRxBuffer(&hUsbDeviceFS, &Buf[0]);
  USBD_CDC_ReceivePacket(&hUsbDeviceFS);
  return (USBD_OK);
  /* USER CODE END 6 */
```

**`Core/Src/main.c`**:

```c
/* USER CODE BEGIN Includes */
#include "ht_hil.h"
#include "usbd_cdc_if.h"
/* USER CODE END Includes */

/* USER CODE BEGIN 0 */
int ht_port_send(const uint8_t *data, uint32_t n)
{
    uint32_t t0 = HAL_GetTick();
    while (CDC_Transmit_FS((uint8_t *)data, (uint16_t)n) == USBD_BUSY)
        if (HAL_GetTick() - t0 > 100) return 1;
    return 0;
}
/* USER CODE END 0 */

  /* USER CODE BEGIN 2 */
  ht_hil_init(SystemCoreClock);
  /* USER CODE END 2 */

  while (1)
  {
    /* USER CODE BEGIN 3 */
    ht_hil_poll();
    /* USER CODE END 3 */
  }
```

Project → Build Project. Hata olmamalı.

## 5. Karta yükle (USB DFU, programlayıcı gerekmez)

1. Kartı USB'den çıkar.
2. **BOOT0** düğmesini basılı tut, USB'yi tak (ya da tak, BOOT0 basılıyken **NRST**'ye bas-bırak), sonra BOOT0'ı bırak.
   Aygıt Yöneticisi'nde "STM32 BOOTLOADER" görünmeli.
3. STM32CubeProgrammer → sağ üstte **USB** → Refresh → **Connect**.
4. *Erasing & Programming* → `Debug/<proje>.elf` dosyasını seç → **Start Programming**.
5. Disconnect → kartta **NRST**'ye bas. Kart artık programı çalıştırır.

Bazı bilgisayarlarda DFU'ya girmek birkaç deneme ister. Olmazsa başka bir USB portu ya da kablo
dene. ST-LINK V2 programlayıcın varsa SWD pinlerinden (3.3V, SWDIO, SWCLK, GND) CubeIDE'nin
Run düğmesiyle doğrudan yükleyebilirsin.

## 6. Çalıştır

Aygıt Yöneticisi → Bağlantı Noktaları altında yeni bir COM portu görünmeli.

```bash
python hil_host.py --port auto
```

Kamera açılır. Hedefin etrafına fareyle kutu çiz; bıraktığında kart o kareyle başlar.
Video ile:

```bash
python hil_host.py --port auto --video data\otb_test\Jogging
```

Çıkışta şuna benzer bir özet yazar; tamamını kaydet:

```
STM32 (COM5): 306 kare, karta giden kare 160x120
kartta takip suresi: ortalama ... us, en kotu ... us
gidis-donus (USB dahil): ortalama ... ms
kademe dagilimi: 0: %.., 1: %.., 2: %..
PC kopyasiyla en buyuk fark: 0.0000 px, kademe uyusmazligi: 0, iletisim hatasi: 0
SONUC: GECTI - kart PC ile ayni sonucu veriyor
```

Kart olmadan aynı programı denemek için: `python hil_host.py --loopback`
(kart kodu PC'de taklit edilir).

## Sorun giderme

| Belirti | Neden / çözüm |
|---|---|
| COM portu görünmüyor | USB saati 48 MHz değil, CDC seçilmemiş ya da kablo yalnızca şarj kablosu |
| `STM32 USB portu bulunamadi` | `--port COM5` gibi elle ver |
| `KART CEVAP VERMEDI` | `ht_hil_poll()` ana döngüde değil ya da `ht_hil_feed()` CDC alma fonksiyonuna eklenmemiş |
| `KART HATASI: baslatilmadi` | Kart sıfırlandı; `r` ile bırakıp yeniden kutu çiz |
| Bağlayıcı: `RAM overflowed` | `HT_N=32` tanımı eksik |
| `FARK VAR`, fark çok küçük | `-ffp-contract=off` eksik; süre ölçümleri yine geçerli |
| Süreler beklenenden çok yüksek | HCLK 84 MHz değil ya da optimizasyon `-O0` |

Not: Gidiş-dönüş süresinin çoğu USB üzerinden 19 KB kare göndermek. Kartın takip süresi ayrıca,
işlemcinin kendi çevrim sayacıyla ölçülür. Gerçek üründe kare doğrudan kameradan geleceği için
asıl önemli olan bu süredir.
