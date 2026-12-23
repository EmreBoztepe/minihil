# Loopback kablolaması ve M2 kabul ölçümleri (STM32F407 Discovery)

> Durum: v1 — 17 Aralık 2026. Kaynaklar: UM1472 Rev 9 (Tablo 6, Tablo 7, bölüm 7.3.3), MB997
> E-01 şeması. Pin ayrıntıları: [hardware/stm32f407_disco.yaml](../hardware/stm32f407_disco.yaml).

Bu doküman M2 kanallarının (DAC, ADC, GPIO) kartın kendi pinleriyle, harici donanım olmadan
doğrulanması içindir. Çıkışlar kablolarla girişlere bağlanır, ölçümü kartın kendisi yapar.

## 1. Gerekenler

- STM32F407 Discovery. CN3'teki iki jumper takılı (ST-LINK karttaki MCU'ya bağlı), JP1 (Idd) takılı.
- 2 adet dişi-dişi jumper kablo ve 1 adet 2.54 mm jumper başlığı (veya 3 kablo).
- Host bağlantısı (ikisinden biri):
  - **UART build** (`f407-debug`, varsayılan): 3.3 V USB-UART çevirici. Kartın ST-LINK VCP'si
    STM32F407'nin hiçbir USART'ına bağlı değildir (UM1472 7.3.3). COM3'te yanıt alınamamasının
    nedeni budur. Bağlantı aşağıdaki tabloda.
  - **USB build** (`f407-usb-debug`): CN5 (micro-USB) üzerinden USB CDC.
- İsteğe bağlı: mutlak voltaj kontrolü için multimetre.

**UART çevirici bağlantısı:**

| Çevirici | Kart | Header |
|---|---|---|
| TX | PA3 (USART2 RX) | P1-13 |
| RX | PA2 (USART2 TX) | P1-14 |
| GND | GND | P1-1 |

Çeviricinin 3.3 V/5 V besleme pini bağlanmaz, kart USB'den (CN1) beslenir. 5 V TTL çevirici
kullanılmaz. Kartın besleme gerilimi yaklaşık 3.0 V'tur (bölüm 4), PA2/PA3'ün 3.3 V girişe
dayanıklılığı (FT) DS8626 pin tablosundan doğrulanmalıdır.

## 2. Kablolama

Bütün bağlantılar P1 header'ındadır. P1'de tek numaralı pinler bir sırada, çift numaralılar
karşı sıradadır. Bu yüzden P1-25 ile P1-26 yan yanadır ve tek bir jumper başlığıyla
kısaltılabilir.

| # | Çıkış | Header | Giriş | Header | Bağlantı |
|---|---|---|---|---|---|
| W1 | PA4, DAC kanal 1 | P1-16 | PA1, ADC1_IN1 | P1-11 | kablo |
| W2 | PA5, DAC kanal 2 | P1-15 | PC1, ADC1_IN11 | P1-7 | kablo |
| W3 | PE7, GPIO | P1-25 | PE8, GPIO | P1-26 | jumper başlığı |

```
P1 (ilgili kısım)       tek sıra   çift sıra
                          7 PC1 ●   ● 8  PC0
                          9 PC3 ●   ● 10 PC2
                         11 PA1 ●   ● 12 PA0
                         13 PA3 ●   ● 14 PA2     ← UART çevirici (UART build)
                         15 PA5 ●   ● 16 PA4
                         ...
                         25 PE7 ●━━━● 26 PE8     ← W3 jumper başlığı
W1: P1-16 (PA4) ──── P1-11 (PA1)
W2: P1-15 (PA5) ──── P1-7  (PC1)
```

**Neden bu pinler:**

- PA4 ve PA5 karttaki tek DAC pinleridir. İkisinde de kart üstü bağlantı var, uyarılı kullanılır.
  PA4 audio codec'in LRCK ve AIN1x girişine gider, codec PD4 ile resette tutulur. PA5,
  ivmeölçerin SCL girişidir, PE3 yüksek tutulduğu için sensör SPI'a girmez.
- PA1 ve PC1 ADC girişleridir ve kart üstünde hiçbir şeye bağlı değildir. Bu yüzden ölçüme yük
  eklemezler. İki build'de de serbesttir. PA2/PA3 UART build'inde host bağlantısına ayrılmış
  olduğu için ADC girişi olarak kullanılmadı.
- PE7 ve PE8 serbest GPIO'lardır ve header'da yan yanadır. Bağlantı simetrik olduğu için aynı
  jumper ile iki yön de test edilir: önce PE7 çıkış/PE8 giriş, sonra tersi.
- Kalan serbest ADC pinleri (PC2, PC4, PC5, PB0, PB1) ve timer pinleri M3 için boş bırakıldı.

## 3. Kanal yapılandırması

Aşağıdaki örneklerde host bağlantısı `COM5` alınmıştır. UART build'de baud varsayılan olarak
921600'dür.

```powershell
hilctl info COM5
hilctl configure COM5 dac_out:PA4 dac_out:PA5 adc_in:PA1:64 adc_in:PC1:64 gpio_out:PE7 gpio_in:PE8
```

| Kanal | Tip | Pin |
|---|---|---|
| 0 | `dac_out` | PA4 |
| 1 | `dac_out` | PA5 |
| 2 | `adc_in`, 64 örnek | PA1 |
| 3 | `adc_in`, 64 örnek | PC1 |
| 4 | `gpio_out` | PE7 |
| 5 | `gpio_in` | PE8 |

Commit kartı güvenli duruma alır (`CONFIGURED`). Hızlı kontrol:

```powershell
hilctl enable COM5
hilctl set COM5 0 2048        # PA4 ≈ VDDA / 2
hilctl read COM5 2            # PA1: ortalama ≈ 2048 sayım beklenir
hilctl set COM5 4 1
hilctl read COM5 5            # PE8: 1
hilctl safe COM5
```

## 4. Analog notlar

- **Referans:** Kartın "3V" hattı LD3985M33R (3.3 V) regülatöründen ve ardından bir BAT60J
  Schottky diyottan gelir. Bu yüzden VDD = VDDA = VREF+ ≈ 3.0 V'tur ve yük arttıkça biraz düşer.
  `hardware/` dosyasında nominal değer 3.0 V'tur. Mutlak doğruluk gerekiyorsa VDD multimetreyle
  (P1-3) veya VREFINT ile ölçülür.
- **Oransal ölçüm:** DAC ve ADC aynı VREF+'ı kullanır. DAC sayımı ile ADC sayımının
  karşılaştırılması VREF+ hatasından bağımsızdır, loopback kabulü bu yüzden sayım üzerinden
  yapılır. Voltaja çevirmek için `V = sayım × VREF / 4095` kullanılır.
- **DAC tamponu:** Çıkış tamponu açıktır. Çıkış yalnız yaklaşık 0.2 V … VDDA − 0.2 V
  aralığında doğrusaldır. Kod 0 da tamamen 0 V vermez, tamponun alt sınırında kalır. Bu sınır
  ölçülüp kayda geçirilir.

## 5. M2 kabul ölçümleri [H]

Sonuçlar tarih ve build bilgisiyle (`f407-debug` UART veya `f407-usb-debug`)
[IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) M2 kabul maddelerine yazılır. Ölçümler
`minihil.device` ile kısa bir Python betiğinden yapılır. Aşağıdaki parçalar başlangıç içindir.

```python
import serial
from minihil.device import Device
from minihil.protocol import Channel, parse_pin

port = serial.Serial("COM5", 921600, write_timeout=1.0)
dev = Device(port)
```

### 5.1 DAC → ADC taraması

Hem W1 (PA4 → PA1) hem W2 (PA5 → PC1) için yapılır.

1. 0 V'tan 3.0 V'a 0.1 V adımlarla DAC kodu `round(V / 3.0 × 4095)` yazılır, ardından 64
   örneklik ADC ortalaması okunur. DAC birkaç µs'de oturur, bir istek gidiş-dönüşü bundan
   uzun olduğu için ayrıca bekleme gerekmez.
2. Her adımda fark `ADC ortalaması − DAC kodu` sayım ve mV (`× 3000 / 4095`) olarak kaydedilir.
   Ölçüm başına min/max farkı da kaydedilir, bu gürültüyü gösterir.
3. **Kriter (ilk hedef):** tamponun doğrusal aralığında (≈ 0.2 … 2.8 V) |fark| ≤ 30 mV, yani
   ≈ 41 sayım. Aralık dışındaki adımlar ayrıca raporlanır: alt ve üst doyma değerleri. Kriter
   ölçümden sonra planda güncellenir.

```python
dac, adc = Channel.dac_out(0, parse_pin("PA4")), Channel.adc_in(1, parse_pin("PA1"), 64)
dev.configure([dac, adc]); dev.enable_outputs()
for step in range(31):
    code = round(step * 0.1 / 3.0 * 4095)
    dev.set(0, code)
    r = dev.read(adc)
    print(f"{step / 10:.1f} V  dac {code:4}  adc {r.mean:7.2f}  diff {r.mean - code:+6.1f}  min/max {r.min}/{r.max}")
dev.reset_to_safe()
```

### 5.2 GPIO loopback

1. PE7 `gpio_out` (push-pull), PE8 `gpio_in` (pull yok). 1000 kez: `SET` 0/1 sırayla, ardından
   PE8 `READ`. **Kriter:** 1000 okumada hata 0.
2. Yön değiştirilir: PE8 `gpio_out`, PE7 `gpio_in`. Aynı test tekrarlanır.
3. İsteğe bağlı: open-drain çıkış (`gpio_out:PE7:od`) ve girişte pull-up ile 1000 toggle.

```python
out, inp = Channel.gpio_out(0, parse_pin("PE7")), Channel.gpio_in(1, parse_pin("PE8"))
dev.configure([out, inp]); dev.enable_outputs()
errors = 0
for i in range(1000):
    dev.set(0, i & 1)
    errors += dev.read(inp) != (i & 1)
print("errors:", errors)
dev.reset_to_safe()
```

### 5.3 Güvenli durumda çıkışların pasif olduğu

Çıkış pini high-Z'ye geçince karşıdaki girişin pull direnci kazanır. Pasif durum bu şekilde
kartın kendi pinleriyle ölçülür.

1. **GPIO, pull-up ile:** PE7 `gpio_out` başlangıç `0`, PE8 `gpio_in` pull-up. `ENABLE_OUTPUTS`
   → PE8 = `0` (çıkış sürüyor). `RESET_TO_SAFE` → PE8 = `1` (çıkış high-Z, pull-up kazandı).
2. **GPIO, pull-down ile:** PE7 başlangıç `1`, PE8 pull-down. Etkinleştirince PE8 = `1`,
   `RESET_TO_SAFE` sonrası PE8 = `0`.
3. **DAC:** PA4 `dac_out` başlangıç `3000`, PA1 `adc_in`. Etkinleştirince ADC ≈ 3000.
   `RESET_TO_SAFE` sonrası DAC `READ` = `0` ve ADC, 5.1'de ölçülen tampon alt sınırına iner.
4. Aynı üç adım heartbeat zaman aşımıyla tekrarlanır (`HEARTBEAT` 500 ms, sonra beslemeyi kes).
   Durum `HEARTBEAT_TIMEOUT` olur ve aynı okumalar beklenir.

**Kriter:** Her adımda beklenen değer. 1 ve 2'deki okumalar `READ` ile, kart güvenli
durumdayken alınır (READ güvenli durumda da çalışır, PROTOCOL.md 8.11).

## 6. Dikkat

- UART build'de CN5'e kablo takılıysa PA9'da 5 V vardır. Loopback PA9'u kullanmaz, ama PA9 bir
  profile eklenirse bu durum geçerlidir.
- PE0/PE1 ivmeölçerin itme-çekme (push-pull) kesme çıkışlarıdır. Çıkış olarak kullanılmaz.
- MB997 G-01 revizyonunda codec ve ivmeölçer değişmiştir (WM8904, IIS2DLPC). Bu dokümandaki
  PA4/PA5 notları B-01 … E-01 içindir. Kartın revizyonu alt yüzdeki etikette yazar.

## 7. M3: PWM → frekans ölçümü

M2 kablolarına bir kablo eklenir, diğerleri takılı kalabilir:

| # | Çıkış | Header | Giriş | Header | Bağlantı |
|---|---|---|---|---|---|
| W4 | PE9, TIM1 kanal 1 (`pwm_out`) | P1-27 | PB11, TIM2 (`freq_in`) | P1-35 | kablo |

İkisi de P1'in tek numaralı sırasındadır, aralarında üç pin vardır (PE11, PE13, PE15). İki pin de
kart üstünde hiçbir şeye bağlı değildir ve iki build'de de serbesttir.

```powershell
hilctl configure COM6 pwm_out:PE9:1000:25 freq_in:PB11
hilctl enable COM6
hilctl read COM6 1            # 1000 Hz, duty %25 beklenir
hilctl pwm COM6 0 50000 10    # 50 kHz, %10
hilctl safe COM6
```

**Kabul:** 10 Hz–100 kHz ve %10–%90 duty taramasında frekans hatası < %0.1, duty hatası < 1 yüzde
puanı. Her adımda yeni değerden sonra `periods + 1` periyot beklenir. Hata, istenen değere göre
hesaplanır. PE9 ve PB11 aynı kristalden beslenir, bu yüzden kristalin mutlak hatası ölçülmez.

## 8. Otomatik loopback testi (M5)

W1–W4 takılıyken bütün kablolar tek komutla test edilir:

```powershell
minihil run testcases/loopback COM5
```

Beklenen sonuç 4 PASS ve 1 FAIL'dir. FAIL, bilerek yanlış değer bekleyen `intentional_fail` testidir.
