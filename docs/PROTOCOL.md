# minihil protokolü v1

> Durum: v1 kesinleşti — M1, 16 Aralık 2026
> Host (PC) ile miniHIL firmware'i arasındaki komut/yanıt kanalının tanımı.
> Firmware sabitleri: [firmware/src/protocol/protocol.h](../firmware/src/protocol/protocol.h).
> İkisi birlikte güncellenir.

## 1. Kapsam

Bu protokol yalnız **PC ↔ miniHIL kartı** arasındadır. Kart ↔ ECU arasında
elektriksel sinyaller ve ECU'nun kendi protokolleri (UART, CAN) kullanılır, bu
doküman onları kapsamaz.

```
PC (minihil, hilctl, GUI)  ◄── UART (varsayılan) / USB CDC ──►  miniHIL firmware
```

## 2. Katmanlar

| Katman | Görev |
|---|---|
| Transport | Bayt akışı. **UART** (varsayılan, her kart): 8N1, akış kontrolü yok, 921600 baud (kartın `BOARD_HOST_UART_BAUD` değeri, F407'de USART2 PA2/PA3). **USB CDC** (seçenek, `MINIHIL_HOST_LINK=usb`): sanal COM port, akış kontrolü USB NAK ile, baud ayarı anlamsız. Protokolün üst katmanları transport'tan bağımsızdır |
| Çerçeve (frame) | COBS kodlama + `0x00` ayırıcı. Akışı paketlere böler, hatadan sonra yeniden senkronize olur |
| Paket (packet) | Başlık + payload + CRC-16 |
| Mesaj | `msg_type` ile seçilen komutlar ve payload yapıları |

## 3. Çerçeve

```
kablodaki çerçeve = COBS(paket) | 0x00
```

- COBS, paketin içindeki tüm `0x00` baytlarını kaldırır. `0x00` yalnız çerçeve sonunu belirtir.
- Kodlayıcı kanonik COBS üretir (en kısa kodlama). Çözücü, tam bloktan (`0xFF`) sonra gelen
  fazladan `0x01` bloğunu da kabul eder.
- Boş çerçeveler (art arda `0x00`) sessizce yok sayılır.

| Sınır | Değer |
|---|---|
| En büyük paket | 263 bayt (6 başlık + 255 payload + 2 CRC) |
| En büyük kodlanmış çerçeve | 265 bayt + `0x00` = 266 bayt |

**Alıcı kuralları (iki taraf için de geçerli):**

1. Bayt `0x00` değilse tampona eklenir. Tampon dolarsa (265 bayt) çerçeve "taşmış" olarak işaretlenir ve sonraki `0x00`'a kadar gelen her şey atılır.
2. `0x00` gelince tampon COBS ile çözülür ve paket katmanına verilir. Taşma veya COBS hatası varsa çerçeve atılır, hata sayacı artar.
3. Host, port açıldıktan sonra ve her yeniden denemeden önce tek bir `0x00` gönderir. Böylece alıcıda yarım kalmış baytlar hemen temizlenir.

## 4. Paket

```
| version | kind | msg_type | seq (2) | length | payload (length) | crc (2) |
  0         1      2          3..4      5        6..                 son 2 bayt
```

Tüm çok baytlı alanlar **little-endian**, yapılarda dolgu (padding) yoktur. Alanlar
bayt bayt okunur ve yazılır, C struct'ı doğrudan kopyalanmaz.

| Alan | Tip | Açıklama |
|---|---|---|
| `version` | u8 | Protokol sürümü. Bu doküman: `1` |
| `kind` | u8 | Paket türü (aşağıda) |
| `msg_type` | u8 | Komut kodu (bölüm 8) |
| `seq` | u16 | Sıra numarası. Host her yeni istekte 1 artırır (`0xFFFF` → `0`). Yanıt, isteğin `seq` değerini aynen taşır |
| `length` | u8 | Payload bayt sayısı (0–255) |
| `crc` | u16 | CRC-16/CCITT-FALSE, başlık + payload üzerinden |

**CRC-16/CCITT-FALSE:** poly `0x1021`, init `0xFFFF`, yansıtma yok, son XOR yok.
Kontrol değeri: `"123456789"` → `0x29B1`.

**Paket türleri (`kind`):**

| Değer | Ad | Yön | Açıklama |
|---|---|---|---|
| `0x01` | REQUEST | host → kart | Komut |
| `0x02` | RESPONSE | kart → host | Başarılı yanıt. `msg_type` ve `seq` istekle aynı |
| `0x03` | ERROR | kart → host | Hata yanıtı. `msg_type` ve `seq` istekle aynı, payload: hata kodu (u8), ardından komuta özel ek bilgi olabilir (bölüm 7) |
| `0x04` | EVENT | kart → host | Rezerve (ileride ADC akışı vb.). v1'de kullanılmaz |

Host tanımadığı bir `kind` değerini taşıyan paketi yok sayar (bölüm 11).

## 5. İstek/yanıt akışı

- Firmware her geçerli isteğe **tam olarak bir** RESPONSE veya ERROR döner.
- Firmware istekleri geliş sırasıyla işler ve yanıtları aynı sırayla gönderir. Host aynı
  anda birden fazla istek gönderebilir, yanıtları `seq` ile eşler. M1'deki host kütüphanesi
  basitlik için aynı anda tek istek bekletir.
- Firmware bir yanıtı göndermeyi bitirene kadar yeni bayt işlemez.
  - **UART:** Akış kontrolü yoktur. Gelen baytlar firmware'de 1 KiB'lık bir halka tamponda
    bekler. Host'un yanıtını henüz almadığı isteklerin toplam çerçeve boyu 1 KiB'ı
    geçmemelidir, yoksa baytlar kaybolabilir (yeniden deneme ile kurtarılır).
  - **USB CDC:** Akış kontrolünü USB sağlar, host tarafı bekler. Çerçeve kaybolmaz.
- **Host varsayılanları:** yanıt zaman aşımı 100 ms, en çok 3 yeniden deneme. Yeniden
  denemede aynı `seq` kullanılır, öncesinde bir `0x00` gönderilir. Beklenen `seq` ve
  `msg_type` ile gelen ilk geçerli yanıt, önceki bir denemeye ait olsa da kabul edilir.
  Beklenmeyen `seq` veya `msg_type` ile gelen yanıtlar atılır.
- **Komutlar idempotent tasarlanır (kural).** Yanıt kaybolursa host isteği yeniden gönderir
  ve firmware komutu ikinci kez çalıştırır. Firmware tekrarı tanımaz, yanıt önbelleği yoktur.
  Bu yüzden her komut iki kez çalıştığında da aynı sonucu verecek şekilde tasarlanır:
  - Durum bildiren komutlar zaten idempotenttir: `SET dac1 = 2.5 V` iki kez çalışsa da
    çıkış 2.5 V'tur.
  - Olay tetikleyen komutlar (ör. ECU'ya UART baytları gönder, N darbe üret, rampa başlat)
    host'un verdiği bir işlem numarası (`op_id`) taşır. Firmware son `op_id`'yi saklar.
    Aynı `op_id` tekrar gelirse işlemi yinelemez, yalnız yanıtı döner. Alanın düzeni
    komutu tanımlayan milestone'da belirlenir (ilk örnek: M7 `uart` kanalı).
  - v1'deki komutların hepsi (PING, GET_INFO, RESET_TO_SAFE, HEARTBEAT) idempotenttir.
- **Payload en fazla 255 bayttır** ve v1'de değişmez. Bundan büyük veriler komut seviyesinde
  parçalara bölünür: profilin tamamı gibi büyük bir yapılandırma parça parça yüklenip tek bir
  onay komutuyla (`COMMIT`) atomik uygulanır, kayıtlar (ADC dalga formu, krank senkron yakalama,
  UART kanalı tamponları) ofset ile parça parça okunur.

## 6. Hata işleme

| Durum | Firmware davranışı |
|---|---|
| Çerçeve taşması, COBS hatası | Çerçeve atılır, `rx_frame_errors` artar, yanıt yok |
| Paket < 8 bayt | Çerçeve atılır, `rx_frame_errors` artar, yanıt yok |
| CRC hatası | Paket atılır, `rx_crc_errors` artar, yanıt yok (başlığa, dolayısıyla `seq`'e güvenilemez) |
| CRC doğru, `length` ≠ gerçek payload boyu | ERROR `BAD_LEN` |
| `version` ≠ 1 | ERROR `BAD_VERSION` (yanıt firmware'in kendi sürümüyle gider, host buradan sürümü görür) |
| `kind` ≠ REQUEST | ERROR `BAD_KIND` |
| Bilinmeyen `msg_type` | ERROR `UNKNOWN_CMD` |
| Komuta göre payload boyu yanlış | ERROR `BAD_LEN` |
| Payload değeri geçersiz | ERROR `INVALID_ARG` |

Yanıt verilmeyen durumlarda host zaman aşımına düşer ve yeniden dener. Sayaçlar
`HEARTBEAT` yanıtında okunur. Bu sayaçlar 0xFFFF'te doyar, başa dönmez.

## 7. Hata kodları

| Kod | Ad | Anlam |
|---|---|---|
| `0x01` | BAD_VERSION | Protokol sürümü desteklenmiyor |
| `0x02` | BAD_KIND | Firmware'e REQUEST dışında paket geldi |
| `0x03` | UNKNOWN_CMD | `msg_type` tanımsız |
| `0x04` | BAD_LEN | `length` alanı tutarsız veya komut için payload boyu yanlış |
| `0x05` | INVALID_ARG | Payload alanlarından biri geçersiz |
| `0x06` | BUSY | Firmware isteği şu an işleyemiyor, host daha sonra tekrar dener |
| `0x07` | INTERNAL | Beklenmeyen firmware hatası |
| `0x08` | SAFE_STATE | Kart güvenli durumda, çıkışa yazılamaz. Önce `ENABLE_OUTPUTS` (M2) |

Hata payload'ının ilk baytı her zaman hata kodudur. Bazı komutlar ardından ek bilgi taşır
(kanal komutları: bölüm 8.5). Host bilmediği ek baytları yok sayar.

## 8. Komutlar

| `msg_type` | Komut | Milestone |
|---|---|---|
| `0x01` | PING | M1 |
| `0x02` | GET_INFO | M1 |
| `0x03` | RESET_TO_SAFE | M1 |
| `0x04` | HEARTBEAT | M1 |
| `0x10` | CONFIG_BEGIN | M2 |
| `0x11` | CONFIG_CHANNEL | M2 |
| `0x12` | CONFIG_COMMIT | M2 |
| `0x13` | GET_CONFIG | M2 |
| `0x14` | SET | M2 |
| `0x15` | READ | M2 |
| `0x16` | ENABLE_OUTPUTS | M2 |
| `0x17` | SET_PWM | M3 |
| `0x18`–`0x2F` | Rezerve: sonraki kanal komutları | M7+ |

### 8.1 PING (`0x01`)

Bağlantı testi ve gecikme ölçümü.

- İstek: 0–255 bayt, içerik serbest.
- Yanıt: isteğin payload'ı aynen.

### 8.2 GET_INFO (`0x02`)

Cihaz kimliği. Host bağlanınca ilk bunu sorar ve protokol sürümünü doğrular.

- İstek: boş.
- Yanıt:

| Ofset | Alan | Tip | Açıklama |
|---|---|---|---|
| 0 | `protocol_version` | u8 | `1` |
| 1 | `fw_major` | u8 | Firmware sürümü (semver) |
| 2 | `fw_minor` | u8 | |
| 3 | `fw_patch` | u8 | |
| 4 | `board_id` | u16 | Kart kimliği (bölüm 10) |
| 6 | `max_payload` | u8 | Firmware'in kabul ettiği en büyük payload (v1: 255) |
| 7 | `uid` | 12 bayt | MCU'nun benzersiz kimliği (STM32 UID), MCU belleğindeki bayt sırasıyla (F4: `UID_BASE` = `0x1FFF7A10`'dan itibaren). İzlenebilirlik için |
| 19 | `channel_type_count` | u8 | N: desteklenen kanal tipi sayısı (M1: 0) |
| 20 | `channel_types` | N × u8 | Kanal tipi kodları (bölüm 8.5) |
| 20 + N | `max_channels` | u8 | Firmware'in tuttuğu en çok kanal sayısı. M2'de eklendi (bölüm 11), M1 firmware'inde yoktur |

Toplam: 21 + N bayt (M1 firmware'i: 20 + N).

- İstekte payload varsa: ERROR `BAD_LEN`.
- Host, `protocol_version` kendi sürümünden farklıysa bağlantıyı reddeder (bölüm 11).

### 8.3 RESET_TO_SAFE (`0x03`)

Tüm çıkışları hemen güvenli duruma alır (bölüm 9).

- İstek: boş.
- Yanıt: boş. Yanıt geldiğinde çıkışlar zaten pasiftir.
- Heartbeat watchdog'unun durumunu değiştirmez.

### 8.4 HEARTBEAT (`0x04`)

Host'un canlı olduğunu bildirir ve watchdog'u kurar. Aynı zamanda durum okuma komutudur.

- İstek:

| Ofset | Alan | Tip | Açıklama |
|---|---|---|---|
| 0 | `timeout_ms` | u16 | `0`: watchdog kapalı. `100`–`10000`: bu süre içinde yeni HEARTBEAT gelmezse güvenli duruma geç. Diğer değerler: `INVALID_ARG` |

- Yanıt:

| Ofset | Alan | Tip | Açıklama |
|---|---|---|---|
| 0 | `uptime_ms` | u32 | Açılıştan beri geçen süre |
| 4 | `safe_state` | u8 | `0x00`: güvenli durumda değil. Diğer değerler: güvenli durumda, nedeni (bölüm 9) |
| 5 | `rx_crc_errors` | u16 | CRC hatalı paket sayısı (doyumlu) |
| 7 | `rx_frame_errors` | u16 | Taşma/COBS/kısa paket sayısı (doyumlu) |

Toplam: 9 bayt.

### 8.5 Kanal modeli (M2)

Kart, host'un çalışma anında gönderdiği bir kanal listesiyle çalışır (K1). Her kanalın bir
numarası (`0` … `max_channels − 1`), tipi, pini ve tipe özel parametreleri vardır. `SET` ve
`READ` kanalı numarasıyla seçer, pin yalnız yapılandırmada geçer.

- **Pin kodu:** `u8 = port × 16 + pin numarası`. Port A = 0, B = 1, … H = 7.
  Örnek: PA4 = `0x04`, PC1 = `0x21`, PB10 = `0x1A`. Hangi ECU sinyalinin hangi pine gittiği
  `hardware/` ve `profiles/` dosyalarında, host'ta tutulur (K7).
- **Değerler ham sayımdır.** DAC ve ADC 12 bit (`0`–`4095`). Voltaj ↔ sayım dönüşümü ve
  kalibrasyon host'ta, `hardware/` dosyasındaki referans voltajıyla yapılır.
- **Yapılandırma iki aşamalıdır:** `CONFIG_BEGIN` → bir veya daha çok `CONFIG_CHANNEL` →
  `CONFIG_COMMIT`. Commit atomiktir: geçerse eski yapılandırma tümüyle yenisiyle değişir,
  geçmezse hiçbir şey değişmez. 255 baytı aşan listeler böylece parça parça yüklenir.
- **Yeni yapılandırma her zaman pasif başlar.** Başarılı commit kartı güvenli duruma alır
  (`CONFIGURED`). Çıkışlar `ENABLE_OUTPUTS` ile açılır (bölüm 9).
- **Firmware'in reddettiği pinler** yalnız kartın kendi kullandığı pinlerdir: host bağlantısı,
  SWD, kristal, durum LED'leri, kart üstü çiplerin kontrol pinleri (bölüm 10). Kart üstü
  bileşenlerle paylaşılan ama kullanılabilen pinler (ör. Discovery'de PA4 codec, PA5
  ivmeölçer) için uyarılar `hardware/` dosyasında, host'ta verilir (K10).

**Kanal tipleri:**

| Kod | Tip | Pin yeteneği | Parametreler (`params`, 8 bayt) | Güvenli durumda |
|---|---|---|---|---|
| `0x01` | `gpio_out` | GPIO | `[0]` drive: `0` push-pull, `1` open-drain. `[1]` initial: `0`/`1` | Giriş, pull yok (high-Z) |
| `0x02` | `gpio_in` | GPIO | `[0]` pull: `0` yok, `1` pull-up, `2` pull-down | Değişmez |
| `0x03` | `dac_out` | DAC | `[0..1]` initial: u16, `0`–`4095` | `0` (0 V) |
| `0x04` | `adc_in` | ADC | `[0]` samples: `1`–`255`, `READ` başına ortalanan örnek sayısı | Değişmez |
| `0x05` | `pwm_out` | PWM | `[0..3]` frequency: u32, mHz, `1000`–`100000000` (1 Hz–100 kHz). `[4..5]` duty: u16, `0`–`10000` (%0.01 adım). `[6]` drive: `0` push-pull, `1` open-drain | PWM durur, giriş, pull yok (high-Z) |
| `0x06` | `freq_in` | Frekans | `[0]` pull: `gpio_in` gibi. `[1]` periods: `1`–`64`, ortalanan en çok periyot. `[2..3]` timeout_ms: u16, `10`–`10000` | Ölçüm sürer |

Duty, pinin **yüksek** olduğu sürenin oranıdır: `0` sürekli düşük, `10000` sürekli yüksek. Frekans
mHz'dir, çünkü krank ve tekerlek hızı gibi sinyallerde tam sayı Hz kaba kalır.

`params` içinde kullanılmayan baytlar `0` olmalıdır, değilse `BAD_PARAM`. İleride yeni
parametreler bu baytlara eklenir.

**Kanal girdisi** (12 bayt, `CONFIG_CHANNEL` ve `GET_CONFIG`'te aynı düzen):

| Ofset | Alan | Tip | Açıklama |
|---|---|---|---|
| 0 | `index` | u8 | Kanal numarası |
| 1 | `type` | u8 | Kanal tipi kodu |
| 2 | `pin` | u8 | Pin kodu |
| 3 | `reserved` | u8 | `0` |
| 4 | `params` | 8 bayt | Tipe özel parametreler |

**Kanal hata ayrıntısı:** Kanal komutları geçersiz bir değeri `INVALID_ARG` ile reddeder ve
hata payload'ına iki bayt ekler: `[0x05, index, reason]`.

| `reason` | Ad | Anlam |
|---|---|---|
| `0x01` | BAD_INDEX | Kanal numarası sınır dışı veya yapılandırılmamış |
| `0x02` | BAD_TYPE | Tanımsız kanal tipi |
| `0x03` | BAD_PIN | Kartta böyle bir pin yok |
| `0x04` | PIN_RESERVED | Pin kartın kendi işi için ayrılmış |
| `0x05` | PIN_NOT_CAPABLE | Pin bu tipi desteklemiyor (ör. PB0'da DAC) |
| `0x06` | PIN_IN_USE | Aynı pin iki kanalda |
| `0x07` | BAD_PARAM | Parametre aralık dışı veya ayrılmış bayt `0` değil |
| `0x08` | MISSING_CHANNEL | Commit edilen aralıkta tanımsız kanal |
| `0x09` | WRONG_TYPE | Komut bu tipteki kanala uygulanamaz (ör. `gpio_in`'e `SET`) |
| `0x0A` | BAD_VALUE | `SET` veya `SET_PWM` değeri aralık dışı |
| `0x0B` | TIMER_CONFLICT | Pinin timer'ı başka bir kanalda uyumsuz kullanılıyor (bölüm 8.14) |

### 8.6 CONFIG_BEGIN (`0x10`)

- İstek: boş. Yanıt: boş.
- Hazırlık alanını temizler. Uygulanmış yapılandırma ve çıkışlar değişmez.

### 8.7 CONFIG_CHANNEL (`0x11`)

- İstek: 1–20 kanal girdisi art arda (12 × k bayt). Boy 12'nin katı değilse veya boşsa `BAD_LEN`.
- Yanıt: boş.
- Her girdi tek başına doğrulanır: numara, tip, pin, pin yeteneği, parametreler. Bir girdi
  geçersizse `INVALID_ARG` + `[index, reason]` döner ve o paketteki hiçbir girdi yazılmaz.
- Geçerli girdiler hazırlık alanında aynı numaralı kanalın üzerine yazılır. Aynı istek
  tekrar gelirse sonuç değişmez (idempotent).

### 8.8 CONFIG_COMMIT (`0x12`)

- İstek: `count` (u8): kanal sayısı, `0`–`max_channels`. Yanıt: boş.
- Hazırlık alanındaki `0` … `count − 1` kanallarının hepsi tanımlı olmalı (`MISSING_CHANNEL`)
  ve hiçbir pin iki kanalda kullanılmamalıdır (`PIN_IN_USE`).
- Geçerse: eski kanalların pinleri serbest bırakılır (analog mod, high-Z), yeni kanallar
  kurulur ve kart güvenli duruma geçer (`CONFIGURED`). Geçmezse hiçbir şey değişmez.
- Hazırlık alanı commit'ten sonra korunur, aynı commit tekrar gelirse sonuç aynıdır.
  `count = 0` bütün kanalları kaldırır. `count > max_channels` ise `BAD_INDEX` döner
  (`index = count`).
- Kontrol sırası kanal numarasına göredir: her kanal için önce tanımlı mı, sonra pini daha
  küçük numaralı bir kanalda kullanılıyor mu, sonra timer'ı küçük numaralı bir kanalla çakışıyor mu
  (`TIMER_CONFLICT`, bölüm 8.14) bakılır. İlk hata döner.

### 8.9 GET_CONFIG (`0x13`)

- İstek: `first` (u8): okunacak ilk kanal numarası.
- Yanıt: `count` (u8): uygulanmış kanal sayısı. Ardından `first`'ten başlayarak en çok 20
  kanal girdisi (12 bayt). `first ≥ count` ise yalnız `count` döner.
- 20'den çok kanal varsa host `first = 20`, `40` … ile devam eder.

### 8.10 SET (`0x14`)

- İstek: `index` (u8), `value` (u16). `gpio_out`: `0`/`1`. `dac_out`: `0`–`4095`. `pwm_out`: duty,
  `0`–`10000`, frekans değişmez.
- Yanıt: boş.
- Hatalar: yapılandırılmamış kanal → `BAD_INDEX`, giriş kanalı → `WRONG_TYPE`, aralık dışı
  değer → `BAD_VALUE` (hepsi `INVALID_ARG` ile). Kart güvenli durumdayken → `SAFE_STATE`.

### 8.11 READ (`0x15`)

- İstek: `index` (u8). Her tipte çalışır, güvenli durumda da.
- Yanıt, kanal tipine göre:

| Tip | Yanıt |
|---|---|
| `gpio_out`, `gpio_in` | `level` (u8): pinin o anki gerçek seviyesi, `0`/`1` |
| `dac_out` | `value` (u16): sürülen değer (güvenli durumda `0`) |
| `adc_in` | `mean_x16` (u16): ortalama × 16 (1/16 LSB çözünürlük), `min` (u16), `max` (u16) |
| `pwm_out` | `clock_hz` (u32), `period_ticks` (u32), `high_ticks` (u32): timer'a gerçekten yazılan değerler. PWM duruyorsa son ikisi `0` |
| `freq_in` | `clock_hz` (u32), `periods` (u8), `ticks` (u32), `high_ticks` (u32), `pulses` (u32), `level` (u8) |

- `adc_in`: `samples` kadar örnek istek anında alınır ve ortalanır. Örnek başına yaklaşık
  25 µs (F407, 480 çevrim örnekleme), 255 örnek ≈ 6 ms.
- `pwm_out`, `freq_in`: ham timer sayımı gönderilir (K13), host hesaplar. `pwm_out`: `frekans =
  clock_hz / period_ticks`. `freq_in`: `frekans = clock_hz × periods / ticks`. `duty = high_ticks /
  ticks` (`pwm_out`'ta `period_ticks`).
- `freq_in` sürekli ölçer, `READ` beklemez: son tamamlanan en çok `periods` periyodu döner. Toplamı
  u32'ye sığmayan periyotlar alınmaz.
- Son yükselen kenardan beri `timeout_ms` geçtiyse sinyal yoktur: `periods`, `ticks` ve `high_ticks`
  `0` olur. `level` o anki pin seviyesidir, sabit 0 ile sabit 1'i ayırır. Sinyal dönünce aradaki
  boşluk periyot sayılmaz.
- `pulses`, commit'ten beri sayılan yükselen kenarlardır ve u32'de başa döner. Host iki okumanın
  farkını alır.
- Frekans değiştikten sonra ortalamada eski periyotlar kalabilir. Host, yeni değeri okumadan önce
  `periods + 1` periyot bekler.

### 8.12 ENABLE_OUTPUTS (`0x16`)

- İstek: boş. Yanıt: boş.
- Güvenli durumdan çıkar (`safe_state = 0`). Çıkışlar yapılandırmadaki başlangıç
  değerleriyle sürülür.
- Kart zaten güvenli durumda değilse hiçbir şey yapmaz (idempotent). Watchdog'u değiştirmez.

### 8.13 SET_PWM (`0x17`)

`pwm_out` kanalının frekansını ve duty'sini birlikte değiştirir (M3).

- İstek (7 bayt): `index` (u8), `frequency` (u32, mHz), `duty` (u16, %0.01). Yanıt: boş.
- Yeni değerler bir sonraki PWM periyodunda birlikte geçerli olur, yarım darbe oluşmaz. 1 Hz'te bu
  en çok 1 s sürer.
- Hatalar: yapılandırılmamış kanal → `BAD_INDEX`, `pwm_out` olmayan kanal → `WRONG_TYPE`, aralık dışı
  değer → `BAD_VALUE`, timer'ı başka bir kanalla paylaşılırken farklı frekans → `TIMER_CONFLICT`
  (hepsi `INVALID_ARG` ile). Kart güvenli durumdayken → `SAFE_STATE`.

### 8.14 Timer kuralları (M3)

- **Aynı timer'daki `pwm_out` kanalları aynı frekansta olmalıdır**, duty'leri ve drive'ları
  bağımsızdır. Çalışırken frekansı değişecek bir sinyal kendi timer'ında tek kanal olmalıdır.
- **Her `freq_in` kendi timer'ını kullanır.** Bu bir donanım sınırı değil, M3 sadeleştirmesidir: bir
  giriş timer'ın iki yakalama kanalını kullanır (yükselen ve düşen kenar).
- Uyumsuz paylaşım `TIMER_CONFLICT` ile reddedilir, `CONFIG_COMMIT`'te ve `SET_PWM`'de. Hangi pinin
  hangi timer'da olduğu bölüm 10'dadır.
- Üretilen frekans timer sayımına yuvarlanır. En kötü hata F407'de %0.06'dır (84 MHz timer, 100 kHz'e
  yakın). Gerçek değer `READ` ile okunur.

## 9. Güvenli durum ve heartbeat (K9)

**Güvenli durum:** tüm çıkışlar pasif. DAC 0 V, PWM durmuş, GPIO çıkışları high-Z (kanal
tiplerine göre ayrıntı: bölüm 8.5). Güvenli durumdan yalnız `ENABLE_OUTPUTS` ile çıkılır.
Çıkışlar o zaman yapılandırmadaki başlangıç değerleriyle açılır. Güvenli durumdayken çıkışa
`SET` gelirse `SAFE_STATE` hatası döner. Böylece bağlantı koptuktan sonra geç gelen bir
istek çıkışları kendiliğinden açamaz.

| `safe_state` | Neden | Ne zaman |
|---|---|---|
| `0x00` | — | Güvenli durumda değil |
| `0x01` | POWER_ON | Açılış ve reset |
| `0x02` | HEARTBEAT_TIMEOUT | Watchdog süresi doldu |
| `0x03` | HOST_REQUEST | `RESET_TO_SAFE` komutu |
| `0x04` | LINK_DISCONNECT | Host bağlantısı düştü. Yalnız bağlantı durumunu bilen transport'larda (USB CDC: kablo çıktı, host suspend). UART'ta oluşmaz |
| `0x05` | CONFIGURED | Yeni yapılandırma uygulandı (`CONFIG_COMMIT`) |

**Watchdog kuralları:**

- Açılışta kapalıdır. `timeout_ms > 0` olan ilk HEARTBEAT ile kurulur.
- Yalnız HEARTBEAT watchdog'u besler. Diğer komutlar beslemez, böylece host'un heartbeat
  döngüsü ayrıca doğrulanmış olur.
- Süre dolunca güvenli duruma geçilir (`HEARTBEAT_TIMEOUT`) ve watchdog kapanır. Host
  devam etmek için yeniden HEARTBEAT göndermelidir.
- Transport bağlantının düştüğünü bildirirse (USB CDC) güvenli duruma geçilir (`LINK_DISCONNECT`) ve watchdog kapanır.
  USB'de bu, USB yapılandırması düştüğü anda olur; sonraki bağlantı kendisi bir kopma sayılmaz.
- Zaten güvenli durumdayken yeni bir neden oluşursa (ör. açılıştan sonra heartbeat zaman
  aşımı), çıkışlar yine pasife alınır ve `safe_state` en son nedeni gösterir.
- Firmware süreyi `(şimdi − son HEARTBEAT) ≥ timeout_ms` ile ölçer; ms sayacının 49 günde
  bir başa dönmesi sonucu etkilemez.
- Host önerisi: `timeout_ms = 1000`, gönderim aralığı ≤ `timeout_ms / 4` (250 ms).

> Host süreci öldürülürse USB bağlantısı açık kalır. UART'ta ise kablo çekilse bile
> firmware bunu bilemez. Bu durumları yalnız heartbeat zaman aşımı yakalar. M1 kabulünde
> donanımda doğrulandı (16.12.2026, USB CDC).

## 10. Sabitler

| `board_id` | Kart |
|---|---|
| `0x0001` | STM32F407 Discovery (`stm32f407_disco`) |

**STM32F407 Discovery'de firmware'in reddettiği pinler (`PIN_RESERVED`):**

| Pin | Neden |
|---|---|
| PA2, PA3 | UART host bağlantısı (USART2). USB build'de serbest |
| PA9, PA11, PA12 | USB host bağlantısı (VBUS, DM, DP). Yalnız USB build'de |
| PA13, PA14 | SWD (ST-LINK) |
| PH0, PH1 | 8 MHz kristal |
| PC0 | USB OTG güç anahtarı, kapalı tutulur |
| PD4 | Audio codec reset, resette tutulur |
| PE3 | İvmeölçer chip select, seçilmemiş tutulur |
| PD12–PD15 | Durum LED'leri |

Kartta olmayan pinler (`BAD_PIN`): F, G, I portları ve PH2–PH15 (LQFP100 kılıf).
ADC yetenekli pinler: PA0–PA7, PB0, PB1, PC0–PC5. DAC: PA4, PA5.

**Timer pinleri** (kaynak: ST CubeMX veritabanı, STM32F407V). Her pinin timer'ı sabittir:

| Kullanım | Timer | Clock | Pinler (kanal 1–4) |
|---|---|---|---|
| `pwm_out` | TIM1 | 168 MHz | PE9, PE11, PE13, PE14 |
| `pwm_out` | TIM3 | 84 MHz | PB4, PB5, PB0, PB1 |
| `pwm_out` | TIM4 | 84 MHz | PB6 ⚠, PB7, PB8, PB9 ⚠ |
| `pwm_out` | TIM8 | 168 MHz | PC6, PC7 ⚠, PC8, PC9 |
| `pwm_out` | TIM9 | 168 MHz | PE5, PE6 |
| `pwm_out` | TIM12 | 84 MHz | PB14, PB15 |
| `freq_in` | TIM2, 32 bit | 84 MHz | PB11 veya PB10 ⚠ |
| `freq_in` | TIM5, 32 bit | 84 MHz | PA1 veya PA0 ⚠ |

⚠: kart üstü bir bileşenle paylaşılır ([hardware/stm32f407_disco.yaml](../hardware/stm32f407_disco.yaml)).

- Toplam 20 PWM pini, 6 bağımsız frekans ve aynı anda 2 frekans girişi. UART ve USB build'de aynıdır.
- `freq_in` için TIM2'nin CH1/CH2 pinleri (PA5, PA15, PB3) sunulmaz: DMA akışları (DMA1 Stream 5
  ve 6) UART host bağlantısınındır.

## 11. Sürümleme

- Başlıktaki `version` alanı **uyumsuz** her değişiklikte artar: alan anlamı, payload
  düzeni veya davranış değiştiğinde.
- Yeni komut eklemek sürüm artırmaz. Eski firmware yeni komuta `UNKNOWN_CMD` döner.
- **Yanıtlar yalnız sondan büyür.** Bir yanıtın payload'ına yeni alan yalnız mevcut alanların
  sonuna eklenebilir. Bu sürüm artırmaz. Host, bildiği boydan kısa yanıtı hatalı sayar,
  uzun yanıtın fazla baytlarını yok sayar. GET_INFO'da yeni alanlar `channel_types`
  listesinden sonra gelir.
- **İstekler katıdır.** Firmware, komutun beklediğinden farklı boyda bir isteğe `BAD_LEN`
  döner. Yeni host eski firmware'e genişletilmiş istek gönderirse bunu açıkça görür.
- **Yeni paket türleri** (ör. EVENT) sürüm artırmadan eklenebilir. Host tanımadığı `kind`
  değerini yok sayar.
- Host bağlanınca GET_INFO ile `protocol_version`'ı kontrol eder ve uyuşmazsa bağlantıyı
  anlaşılır bir mesajla reddeder.
- v1, 16.12.2026'da kesinleşti. Bundan sonra uyumsuz her değişiklik `version`'ı artırır,
  uyumlu genişletmeler yukarıdaki kurallarla yapılır.

## 12. Örnekler

Bayt dizileri onaltılık gösterilmiştir. Aynı diziler
[test_frame_packet.c](../firmware/tests/test_frame_packet.c) içinde test vektörüdür.

**PING isteği**, `seq = 1`, payload `"hi"`:

```
paket  : 01 01 01 01 00 02 68 69 11 30
         │  │  │  └─┬─┘ │  └─┬─┘ └─┬─┘
         │  │  │   seq  │  "hi"   CRC 0x3011
         │  │  PING     length=2
         │  REQUEST
         version=1
çerçeve: 05 01 01 01 01 06 02 68 69 11 30 00
```

**PING yanıtı:**

```
paket  : 01 02 01 01 00 02 68 69 93 e8
çerçeve: 05 01 02 01 01 06 02 68 69 93 e8 00
```

**Hata yanıtı**, bilinmeyen komut `0x7F`, `seq = 2`:

```
paket  : 01 03 7f 02 00 01 03 0a 11
çerçeve: 05 01 03 7f 02 05 01 03 0a 11 00
```

**GET_INFO isteği**, `seq = 3`:

```
paket  : 01 01 02 03 00 00 d9 55
çerçeve: 05 01 01 02 03 01 03 d9 55 00
```

**GET_INFO yanıtı** (M1 firmware'i): firmware 0.1.0, `board_id = 0x0001`,
`max_payload = 255`, örnek UID `10 11 … 1b`, kanal tipi yok, `max_channels` alanı yok. M2
firmware'i bunun yerine `… 1b 04 01 02 03 04 20` gönderir: 4 kanal tipi ve
`max_channels = 32`:

```
paket  : 01 02 02 03 00 14 01 00 01 00 01 00 ff 10 11 12 13 14 15 16 17 18 19 1a 1b 00 52 57
çerçeve: 05 01 02 02 03 03 14 01 02 01 02 01 0e ff 10 11 12 13 14 15 16 17 18 19 1a 1b 03 52 57 00
```

**HEARTBEAT isteği**, `seq = 0x0102`, `timeout_ms = 1000`:

```
paket  : 01 01 04 02 01 02 e8 03 02 3d
çerçeve: 0b 01 01 04 02 01 02 e8 03 02 3d 00
```
