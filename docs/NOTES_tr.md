# hybrid track — kademeli tek hedef takipçisi (PC prototipi)

Mikrodenetleyici kısıtlarını taklit eden, sınıftan bağımsız tek hedef takipçisi.
Hedef ilk karede bir kez işaretlenir; sistem sabit 64×64 bir pencere üzerinde çalışır.

## Kademeler
| Kademe | Ne yapar | Ne zaman |
|---|---|---|
| 0 | Şablonun merkez bloğunu ±2 piksel içinde arar (SAD) | Fark küçükse; üst üste en fazla 10 kare |
| 1 | MOSSE ile konum, log-polar korelasyon ile ölçek + dönüş, Kalman | Kademe 0 emin değilse |
| 2 | Tahmin çevresinde ızgara taraması, MOSSE ile yeniden kilitlenme | Tepe kalitesi düşükse / hedef kayıpsa |

Jiroskop girişi açıkken Kalman tahmini kameranın kendi hareketiyle ileri beslenir.

## Çalıştırma
```bash
python -m unittest discover -s tests -v
```
```bash
python run_benchmark.py
```
```bash
python run_benchmark.py --sweep
```

## Gerçek veri (OTB2015, 12 zor dizi)
Veri: Hugging Face `xche32/OTB2015` aynasından seçilen 12 dizi, `data/otb/` altında.
Çalıştırma: `python run_real.py` → `results_real.csv`.

| Yapı | AUC | Başarı | P@20 | bin işlem/kare | Ucuz kademe % |
|---|---|---|---|---|---|
| mosse | 0.26 | 0.28 | 0.31 | 6523 | 0 |
| full | 0.28 | 0.30 | 0.31 | 6290 | 0 |
| full+vego | 0.22 | 0.24 | 0.25 | 9184 | 0 |
| **tiered** | **0.29** | **0.35** | **0.35** | 6445 | 18 |
| tiered+vego | 0.26 | 0.30 | 0.31 | 8040 | 16 |

Bulgular:
- **Temel takipçi bu diziler için zayıf.** Ham gri pikselli MOSSE özelliği her yapıda ana darboğaz; 12 diziden 7'sinde karelerin >%30'u kayıp durumda geçiyor.
- **Gerçek veride ortalama işlem tasarrufu yok.** Maliyeti kayıp anındaki geniş arama (kademe 2) belirliyor; ucuz kademe karelerin yalnızca %18'inde kullanılabildi (sentetikte %81).
- **Kademeli yapı yine de en iyisi**, Car4'te belirgin: başarı 1.00, her karede her şeyi yapan yapıda 0.43. Muhtemel sebep, her karede şablon güncellenmediği için daha az kayma; bu bir hipotez, doğrulanmadı.
- **Görüntüden kamera hareketi tahmini (vego) zarar veriyor.** Büyük hedefte hedefin kendi hareketini ölçüyor (Jumping, x korelasyonu +0.93); tekrarlayan dokuda ±50 piksellik yanlış tepeler buluyor (Bolt). Bu, gerçek bir jiroskopun işe yaramadığını göstermez; bu tahmincinin kullanılamaz olduğunu gösterir.
- **Sabit hızlı Kalman ani yön değişiminde zarar veriyor:** Jumping'de hareket modeli olmayan MOSSE 0.93, Kalman'lı yapı 0.59.

## Kayıp durumu (çapa modu, `*+anchor` yapıları)
> **Uyarı:** Bu bölümdeki olumlu sonuçlar ayar setine aittir ve doğrulama setinde
> tutmadı (bkz. "Doğrulama seti"). Çapa modu doğrulamada AUC'yi 0.43'ten 0.31'e düşürdü.

Teşhis (gerçek veri): mevcut tepe kalitesi (PSR) takipçinin kendi kayan modeline
benzerliği ölçtüğü için kaybı yakalayamıyordu; arka plana kilitlenen takipçide PSR
yüksek kalıyordu. Kayıp ilan edildiği ilk anda örtüşme çoğu dizide hâlâ 0.5–0.8 idi.

Güven sinyallerinin doğru (IoU≥0.5) ve yanlış (IoU<0.1) kareleri ayırma gücü (ROC alanı):

| Sinyal | ROC alanı |
|---|---|
| Şimdiki PSR | 0.76 |
| İlk kare şablonuyla benzerlik | 0.84 |
| **Çapa PSR** (ilk karede eğitilip güncellenmeyen filtre) | **0.93** |

Yeni davranış:
- Güven çapa filtresiyle ölçülür; çapa, güncelleme için zaten hesaplanan spektrumu paylaşır.
- Takip filtresi ve şablon yalnızca çapa güveni yüksekken güncellenir.
- Ardışık 5 şüpheli karede kayıp ilan edilir.
- Kayıpta arama Kalman tahmini çevresinde, her karede 1 + 2 pencereyle spiral şeklinde ilerler.
- Yeniden kilitlenince takip filtresi çapadan yeniden başlar.

Sonuçlar (12 OTB dizisi, `results_real_anchor.csv`):

| Yapı | AUC | Başarı | P@20 | bin işlem/kare |
|---|---|---|---|---|
| tiered | 0.29 | 0.35 | 0.35 | 6445 |
| **tiered+anchor** | 0.28 | 0.31 | **0.37** | **1660** |

Sentetik uzun kayıpta (60 kare): tiered 0.85 başarı / 6159 bin işlem; tiered+anchor 0.80 / 1917;
tiered+gyro+anchor 0.80 / 1046. Kare başına en kötü durum ~3.3 milyon işlemde sabit
(eski yapıda kayıpta ~16 milyon).

Sınırlar:
- `a_lo`, `a_hi`, `n_lost` aynı 12 dizide seçildi; bu dizilerdeki sonuçlar iyimser.
- Eşik ödünleşimi çözülmedi: daha katı eşikler (3 kare / 5 / 8) BlurBody'de başarıyı
  0.65'e çıkarıyor ama ışık değişen Car4'ü 0.33'e düşürüyordu; seçilen toleranslı eşiklerle
  Car4 0.99, BlurBody 0.30. Yavaş güncellenen çapa Car4'ü kurtarıp BlurBody'yi bozuyor.
- Dizi bazında karışık: Skiing (AUC 0.11 → 0.33) ve BlurBody iyileşti; Jumping (hareket
  bulanıklığı) çöktü: başarı 0.60 → 0.08, DragonBaby 0.07 → 0.05.

## Özellik ve pencere denemeleri (olumsuz sonuç)
Hepsi eşiksiz "hiç kayıp deme" modunda, 12 OTB dizisinde, ortalama AUC:

| Deneme | AUC aralığı | Sonuç |
|---|---|---|
| Gradyan özellikleri (`features="grad"`, 8 yönelim + parlaklık, hücre 2 / 4) | 0.24–0.26 (gri 0.24–0.27) | Belirgin kazanç yok |
| Örtüşme önleme (`antialias=True`) | ±0.03 | Gürültü seviyesinde |
| Pencere ölçüsü `max` / `geo` × dolgu 1.5 / 2.0 / 2.5 | 0.17–0.29 | En iyisi grad + geo + 2.0 (0.29), ama güvenilmez |

Bulgular:
- **Başarısızlığın çoğu konum kaybı:** hedef görünürken karelerin %62–77'sinde merkez yanlış.
  Ölçek tahmini ve Kalman'ı kapatmak sonucu yalnızca ±0.02 oynatıyor.
- **Değerlendirme gürültülü:** küçük parametre değişiklikleri tek tek dizileri kaotik biçimde
  oynatıyor (Car4 dolgu oranına göre 0.18–0.73). 12 dizide 12 yapılandırmanın en iyisini seçmek
  gürültüyü seçmek olur; bu yüzden varsayılanlar değiştirilmedi, yeni seçenekler kapalı.
- **Bolt her yapılandırmada kopuyor** (en iyi 0.16); pencere geometrisi hipotezi doğrulanmadı.

## Doğrulama seti (28 dizi, ayar için hiç kullanılmadı)
Veri: aynı OTB2015 aynasından, `data/otb_val/` altında 28 dizi (~13.500 kare).
Dış referans: OpenCV 5.0 (`opencv-contrib-python`) MOSSE / KCF / CSRT, ayrı bir sanal
ortamda `run_reference.py` ile, aynı metriklerle. Referanslar renkli kare kullanır, bizimkiler gri.

| Yapı | Ayar seti AUC (12) | **Doğrulama AUC (28)** | Başarı | P@20 | bin işlem/kare |
|---|---|---|---|---|---|
| **mosse** (gri, normalize pencere, ölçek/Kalman yok) | 0.26 | **0.46** | 0.53 | 0.63 | 2613 |
| full (+ log-polar ölçek/dönüş + Kalman) | 0.28 | 0.42 | 0.49 | 0.53 | 5053 |
| tiered | 0.29 | 0.43 | 0.50 | 0.55 | 4509 |
| full+anchor | 0.25 | 0.31 | 0.37 | 0.42 | 1891 |
| tiered+anchor | 0.28 | 0.31 | 0.36 | 0.37 | 1580 |
| tiered+anchor+grad | – | 0.36 | 0.43 | 0.47 | 838 |
| OpenCV MOSSE | 0.15 | 0.27 | 0.27 | 0.33 | (0.2 ms, C++) |
| OpenCV KCF | 0.18 | 0.27 | 0.27 | 0.31 | (2.7 ms, C++) |
| OpenCV CSRT | 0.40 | 0.51 | 0.59 | 0.74 | (23.9 ms, C++) |

Sonuçlar (`results_val.csv`, `results_reference_val.csv`):
- **Ayar setindeki sıralama doğrulamada tersine döndü.** 12 zor dizi temsil edici değildi;
  orada yapılan tasarım seçimleri (çapa modu, eşikler) ezber çıktı.
- **En iyi doğruluk/maliyet en basit yapıda:** normalize pencerede gri MOSSE, OpenCV'nin
  aynı sınıftaki MOSSE ve KCF'sini belirgin geçiyor (0.46'ya karşı 0.27). Bu farkın büyük
  kısmı muhtemelen sabit boyutlu, hedefe göre ölçeklenen pencereden geliyor; bu bir
  hipotez, ayrıca test edilmedi.
- **Log-polar ölçek + Kalman net zarar:** işlem 2 kat, AUC 0.46 → 0.42. Ölçek değişen
  dizilerde yardım ediyor (Car2 0.44 → 0.89), diğerlerinde bozuyor (Basketball 0.39 → 0.10, Coke 0.58 → 0.10).
- **Çapa modu bulanıklıkta çöküyor:** BlurCar2 0.85 → 0.12, BlurFace 0.84 → 0.14
  (ayar setindeki Jumping ile aynı mekanizma: donuk çapa bulanık hedefi tanımıyor).
- **Gradyan özellikleri çapa modunda yardım ediyor** (0.31 → 0.36) ve en ucuz yapı (838 bin işlem),
  ama basit gri MOSSE'nin gerisinde.
- **CSRT'den geride** (doğrulamada 0.05, test setinde 0.12), ama CSRT bir mikrodenetleyici için çok ağır.

Metodoloji notu: doğrulama seti artık görüldü. Buradan yola çıkarak yapılacak yeni seçimler
(ör. "basit MOSSE + kademe 0") üçüncü, görülmemiş bir sette doğrulanmalı.

## Yeniden kurulum (geliştirme seti: 40 dizi = 12 + 28)
Her karar 40 dizide, taban yapıya göre **dizi bazında eşleştirilmiş AUC farkı ± standart hata**
ile verildi. Kural: fark ~2 standart hatayı geçmiyorsa gürültü sayılır.

| Bileşen (basit MOSSE'ye göre) | AUC farkı | Karar |
|---|---|---|
| Kayıpta arama (saf MOSSE'ye göre) | +0.063 ± 0.024 | Gerekli, ama ızgara arama pahalı |
| Kalman | −0.027 ± 0.016 | Çıkarıldı |
| Ölçek tahmini (her kare) | −0.018 ± 0.021 | Çıkarıldı (gürültü, işlem ekliyor) |
| Ucuz kademe 0 | −0.006 ± 0.013 | Tutuldu (zararsız, işlemi azaltıyor) |
| Bütçeli arama 4 pencere (ızgara yerine) | −0.011 ± 0.010 | Tutuldu |
| Ucuz kademe + bütçe 4 | −0.004 ± 0.013 | **Final** |
| Final + ölçek her 1 / 5 / 10 kilitlenmede | −0.012 / −0.014 / +0.010 (± ~0.02) | Çıkarıldı (gürültü) |

Final yapı `core` (`make("core")`): normalize 64×64 pencerede gri MOSSE + ucuz kademe 0 +
kayıpta kare başına en fazla 4 pencerelik spiral arama. Geliştirme setinde ızgara aramalı
MOSSE ile aynı doğruluk (0.399 / 0.403 AUC), ortalama işlem 3786 → 1337 bin (2.8×),
en kötü kare 16.5 → 3.6 milyon (4.5×).

Önceki bölümdeki "log-polar + Kalman net zarar" ifadesi fazla güçlüydü: eşleştirilmiş
karşılaştırmada 28 dizide tiered − mosse = −0.031 ± 0.034, yani gürültü sınırında.

### Test seti için önceden kayıt (sonuçlar görülmeden yazıldı)
- Set: `data/otb_test/`, OTB2015'in kalan 49 dizisi; ayar ve geliştirmede hiç kullanılmadı.
  Kare/kutu sayısı eşleşmeyen Football1 ve Human4 sonuç görülmeden çıkarıldı.
- Tek seferlik çalıştırma; sonuca göre hiçbir parametre değiştirilmeyecek.
- Ölçülecekler: `core`, `mosse` (ızgara aramalı), `mosse-pure`, `tiered`, `tiered+anchor`,
  OpenCV MOSSE / KCF / CSRT.
- Hipotezler:
  1. `core`, `mosse` ile aynı doğrulukta (fark −0.03'ten iyi) ve ortalama işlemi en az 2 kat az.
  2. `core`, OpenCV MOSSE ve KCF'den yüksek AUC'ye sahip.
  3. `core`, `tiered+anchor`'dan yüksek AUC'ye sahip (çapa modu ezberdi).

### Test seti sonuçları (49 dizi, ~39.000 kare, tek seferlik)
`results_test.csv`, `results_reference_test.csv`

| Yapı | AUC | Başarı | P@20 | ort. bin işlem/kare | en kötü kare (bin) |
|---|---|---|---|---|---|
| **core** | **0.422** | 0.460 | 0.583 | **973** | **3639** |
| mosse (ızgara arama) | 0.417 | 0.455 | 0.571 | 1933 | 16531 |
| mosse-pure (arama yok) | 0.428 | 0.461 | 0.583 | 999 | 999 |
| tiered | 0.415 | 0.461 | 0.542 | 3706 | 17121 |
| tiered+anchor | 0.373 | 0.416 | 0.482 | 1503 | 3277 |
| OpenCV MOSSE | 0.29 | 0.30 | 0.39 | (0.6 ms, C++) | |
| OpenCV KCF | 0.31 | 0.31 | 0.40 | (6.5 ms, C++) | |
| OpenCV CSRT | 0.54 | 0.64 | 0.80 | (35.5 ms, C++) | |

OpenCV süreleri makinede eşzamanlı başka bir eğitim çalışırken ölçüldü; şişkin olabilir.

Hipotezler (eşleştirilmiş AUC farkı ± standart hata):
1. **Kısmen tuttu.** Doğruluk: `core − mosse` = +0.005 ± 0.010 ✅. İşlem: 1933 → 973 bin
   = 1.99 kat, önceden konan 2 kat eşiğinin hemen altında ⚠️. En kötü kare 4.5 kat ucuz.
2. **Tuttu.** `core − OpenCV MOSSE` = +0.131 ± 0.037, `core − OpenCV KCF` = +0.113 ± 0.034
   (her ikisi > 3 standart hata; 49 dizinin ~33'ünde core daha iyi).
3. **Tutmadı (anlamlı değil).** `core − tiered+anchor` = +0.049 ± 0.035: yön doğru, 1.4 standart hata.

Beklenmedik: geliştirme setinde en büyük kaldıraç olan kayıp araması (+0.063 ± 0.024) testte
tekrarlanmadı: `core − mosse-pure` = −0.006 ± 0.016. Aramanın faydası set bağımlı görünüyor.
CSRT farkı testte daha büyük: `core − CSRT` = −0.119 ± 0.028.

## C sürümü (`c/`)
`core` yapısının mikrodenetleyiciye uygun C karşılığı: dinamik bellek yok, dış bağımlılık yok
(64 noktalı radix-2 FFT dahil), 8 bit gri kare alır. Tek kaynaktan iki derleme:
`HT_DOUBLE` (Python ile birebir karşılaştırma için) ve `float` (mikrodenetleyici için).

```c
static ht_tracker trk;                                   /* ~92 KB, statik */
ht_frame f = { pixels, HT_FMT_U8, width, height, stride };
ht_init(&trk, &f, box);                                  /* hedef bir kez işaretlenir */
ht_box b = ht_update(&trk, &f, &info);                   /* her karede */
```

Derleme (MSVC): `c\build.bat` → `c\build\ht_core_d.dll`, `ht_core_f.dll`, `ht_bench.exe`.
Python'dan kullanım: `hybrid_track/ctrack.py` (`CTracker("d")` / `CTracker("f")`), `run_real.py`'de
`c-core-d` / `c-core-f` yapıları.

Doğrulama:
- **Kare kare eşleşme** (`tests/test_c_parity.py`): double C sürümü, 3 sentetik sahnede 200'er
  karede Python ile 10⁻⁶ piksel içinde aynı kutuyu ve her karede aynı kademeyi veriyor.
- **Test seti** (49 dizi, `results_test_c.csv`): double ve float C sürümlerinin ikisi de Python ile
  aynı AUC'yi veriyor (0.422; eşleştirilmiş fark 0.000 ± 0.000, 0.02'den fazla farklı dizi yok).
  float'a ve 8 bit girdiye geçmek doğruluğu etkilemiyor.

Optimizasyonlar (sonucu değiştirmez; eşleşme testi ve test seti AUC'si ile doğrulandı):
1. **Gerçel girdili FFT:** görüntü gerçel olduğu için spektrumun yalnızca 64×33'lük yarısı
   tutulur ve hesaplanır.
2. **Önbelleklenmiş filtre:** `A/(B+λ)` yalnızca filtre güncellenince hesaplanır.
3. **Ayrılabilir örnekleme:** açı 0 iken koordinatlar satır/sütun başına bir kez hesaplanır.

Optimizasyondan sonra test setinde double sürüm Python ile birebir aynı (AUC 0.422);
float sürüm 0.423 (49 dizinin birinde yuvarlama farkı takibi farklı bir yola soktu).

Süre ve bellek (`ht_bench.exe`, float, 8 test dizisi, 7494 kare, Intel i7-14700HX tek çekirdek,
eski ve yeni sürüm arka arkaya ikişer tur, ortalama):

| | Önce | Sonra | Kazanç |
|---|---|---|---|
| Ortalama süre | ~407 µs | ~211 µs | 1.9× |
| Kademe 0 / 1 / 2 | 91 / 494 / 1337 µs | 52 / 247 / 697 µs | 1.75× / 2.0× / 1.9× |
| Takipçi durumu | 114.768 B | 91.984 B | −20% |
| Paylaşılan tablolar | 33.440 B | 17.568 B | −47% |
| **Toplam RAM** | **~148 KB** | **~107 KB** | −26% |

Ölçüm sırasında makinede başka bir eğitim işi çalışıyordu; en kötü değerler turdan tura
2.9–26.7 ms arasında oynadı (sistem gürültüsü). Kartta işletim sistemi olmadığı için süreler
deterministik olacaktır.

### Kartta ölçüm (`c/port/`)
Kamerasız ölçüm ve doğrulama programı: test kareleri ve PC'de hesaplanmış beklenen sonuçlar
flash'a gömülü (`ht_testdata.h`, `make_testdata.py` üretir). Kartta her kareyi DWT çevrim
sayacıyla zamanlar, sonucu PC ile karşılaştırır ve seri porttan yazar. Adım adım kurulum ve
kart önerisi: [`c/port/README_STM32.md`](../c/port/README_STM32.md).

PC'de aynı program (`c\build\ht_mcu_bench_host.exe`) çalıştırıldı: PC sonucuyla konum farkı
0.000 piksel, kademe uyuşmazlığı 0, `SONUC: GECTI`.

### Donanım döngüde test (`hil_host.py`, STM32F401)
Laptop kamerası ya da video, USB üzerinden 160×120 gri kare olarak karta gönderilir; kart
32×32 pencereli takipçiyi (`HT_N=32`) çalıştırır, kutuyu ve çevrim sayısını geri yollar; PC
aynı kareyi kendi C kopyasında çalıştırıp karşılaştırır. Kartta ~47 KB RAM. Kurulum:
[`c/port/README_F401.md`](../c/port/README_F401.md). Kart olmadan: `python hil_host.py --loopback`
(kart kodu PC'de taklit edilir; test dizilerinde fark 0.0000 px). 32×32 pencere geliştirme
setinde 64×64'e göre AUC −0.076 ± 0.034 kaybettiriyor; bu bir donanım ölçüm sürümü, ürün ayarı değil.

Mikrodenetleyici için bilinenler ve bilinmeyenler:
- **Bellek:** ~107 KB RAM + yığın; kamera karesi hariç. STM32H7 / F7 / F407 için rahat,
  F446RE (128 KB) için sınırda.
- **Süre kartta ölçülmedi.** Kaba tahmin (Cortex-M7 @ 480 MHz bu masaüstü çekirdekten ~25–50 kat
  yavaş varsayımıyla): ortalama ~5–11 ms/kare. Gerçek değer kartta ölçülecek.
- **Kalan iyileştirme fırsatları:** CMSIS-DSP `arm_rfft_fast_f32`, sabit nokta, H7'de DTCM yerleşimi.

## Dosyalar
- `hybrid_track/blocks.py` — fovea, MOSSE, log-polar hizalama, Kalman
- `hybrid_track/trackers.py` — kademeli takipçi ve karşılaştırma yapıları
- `hybrid_track/synth.py` — doğru cevabı bilinen sentetik sahneler
- `hybrid_track/ops.py` — işlem sayacı (maliyet modeli)
- `run_benchmark.py` — sentetik karşılaştırma, `results.csv` yazar
- `hybrid_track/real.py` — OTB yükleyicisi ve görüntüden kamera hareketi tahmini
- `run_real.py` — gerçek dizilerde karşılaştırma (`--data`, `--configs`), CSV yazar
- `run_reference.py` — OpenCV MOSSE/KCF/CSRT referansı; `opencv-contrib-python` kurulu ayrı bir ortamda çalıştırılır
- `c/ht_core.h`, `c/ht_core.c` — C kütüphanesi; `c/ht_bench.c` — süre ölçümü; `c/build.bat` — derleme
- `c/port/` — kartta ölçüm programı (`ht_mcu_bench.c`), gömülü test verisi üreteci (`make_testdata.py`), STM32 rehberi
- `c/dump_seq.py` — dizileri ölçüm programı için ham 8 bit dosyalara döker
- `hybrid_track/ctrack.py` — C kütüphanesi için Python bağlayıcısı

## Bilinen sınırlar
- **İşlem sayısı bir model, ölçüm değil.** Yapıları birbirine göre karşılaştırmak içindir; gerçek süre ve enerji ancak kartta ölçülür. `ms/kare` sütunu Python süresidir, mikrodenetleyici için anlamsızdır.
- **Sentetik sahneler kademe 0'ı zorlamıyor.** Eşik 1.0'a kadar gevşetilince de başarı 1.00 kalıyor. Bunun muhtemel sebebi, her 10 karede bir zorunlu olarak kademe 1'e geçilip düzeltme yapılması. Gerçek videoda (görünüm değişimi, bulanıklık, benzer nesneler) test edilmeden işlem tasarrufu iddia edilemez.
- **Kademe 2'de öğrenen doğrulayıcı yok.** Yalnızca MOSSE tepe kalitesine bakıyor; uzun kayıplarda zayıf.
- **Log-polar hizalamada faz korelasyonu yerine düz korelasyon** kullanılıyor; faz korelasyonu bu pencerede alt-piksel hatasını ~3 kat büyüttü.
