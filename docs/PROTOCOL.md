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
| `0x03` | ERROR | kart → host | Hata yanıtı. `msg_type` ve `seq` istekle aynı, payload: hata kodu (u8) |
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

## 8. Komutlar

| `msg_type` | Komut | Milestone |
|---|---|---|
| `0x01` | PING | M1 |
| `0x02` | GET_INFO | M1 |
| `0x03` | RESET_TO_SAFE | M1 |
| `0x04` | HEARTBEAT | M1 |
| `0x10`–`0x2F` | Kanal komutları (`CONFIGURE`, `SET`, `READ`, `GET_CONFIG` …) | M2+ |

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
| 20 | `channel_types` | N × u8 | Kanal tipi kodları (M2'de tanımlanır) |

Toplam: 20 + N bayt.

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

## 9. Güvenli durum ve heartbeat (K9)

**Güvenli durum:** tüm çıkışlar pasif. DAC 0 V, PWM durmuş, GPIO çıkışları high-Z.
Güvenli durumdan çıkış ancak açık bir komutla olur (M2'de kanal komutlarıyla tanımlanacak).

| `safe_state` | Neden | Ne zaman |
|---|---|---|
| `0x00` | — | Güvenli durumda değil |
| `0x01` | POWER_ON | Açılış ve reset |
| `0x02` | HEARTBEAT_TIMEOUT | Watchdog süresi doldu |
| `0x03` | HOST_REQUEST | `RESET_TO_SAFE` komutu |
| `0x04` | LINK_DISCONNECT | Host bağlantısı düştü. Yalnız bağlantı durumunu bilen transport'larda (USB CDC: kablo çıktı, host suspend). UART'ta oluşmaz |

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

**GET_INFO yanıtı**: firmware 0.1.0, `board_id = 0x0001`, `max_payload = 255`, örnek
UID `10 11 … 1b`, kanal tipi yok:

```
paket  : 01 02 02 03 00 14 01 00 01 00 01 00 ff 10 11 12 13 14 15 16 17 18 19 1a 1b 00 52 57
çerçeve: 05 01 02 02 03 03 14 01 02 01 02 01 0e ff 10 11 12 13 14 15 16 17 18 19 1a 1b 03 52 57 00
```

**HEARTBEAT isteği**, `seq = 0x0102`, `timeout_ms = 1000`:

```
paket  : 01 01 04 02 01 02 e8 03 02 3d
çerçeve: 0b 01 01 04 02 01 02 e8 03 02 3d 00
```
