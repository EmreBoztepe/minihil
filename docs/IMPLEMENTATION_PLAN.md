# minihil — Uygulama Planı ve Milestone'lar

> Durum: v1.15 — 26 Aralık 2026 (M6 tamamlandı, Faz 1 bitti)
> Projenin mimari kararları ve yol haritası için tek geçerli kaynak bu dokümandır.

---

## 1. Hedef

STM32F407 Discovery tabanlı, ileride başka kartlara taşınabilen bir mini HIL:

- Kullanıcı masaüstü arayüzde HIL kanallarını yapılandırır (PWM/frekans üretimi,
  ADC ölçümü, DAC çıkışı, dijital I/O, ileride UART/CAN, krank simülasyonu).
- Yapılandırma (ECU profili) karta host bağlantısı (varsayılan UART) üzerinden **çalışma anında** gönderilir.
- İkinci arayüzde test case'leri oluşturulur, kriterlerle koşulur ve PASS/FAIL
  raporlanır.

## 2. Kararlar

| # | Karar | Gerekçe |
|---|---|---|
| **K1** | **Tek genel firmware**, karta bir kez yüklenir. Kanal yapılandırması (ECU profili) host bağlantısı (K11) üzerinden çalışma anında gönderilir. Profil başına kod üretip derleme/flashlama yapılmaz. | ECU değiştirmek için derleme/flash/toolchain gerekmez. Test sırasında parametreler zaten çalışma anında değişecek, profil de aynı kanaldan gider. |
| **K2** | **Test yürütme host'ta** (Python). Firmware uyaran üretir, ölçer ve zaman damgası verir. Zaman açısından kritik işler firmware'de "kanal tipi" veya "motor" (engine) olarak koşar. | Test mantığı değişince firmware değişmez. Raporlama ve CI host'ta kolay. Kapalı döngü (krank vb.) firmware motorlarıyla eklenir (M9). |
| **K3** | **Bare-metal, RTOS yok.** Çevre birimleri **STM32 LL** ile kurulur. ST USB Device kütüphanesi (HAL PCD üzerinde) yalnız isteğe bağlı USB host bağlantısı için korunur (K11). | LL ile pinmux ve timer'lar çalışma anında serbestçe kurulur. USB katmanı çalışıyor ve unit testli; TinyUSB'ye geçmenin şimdilik faydası yok. |
| **K4** | **Zephyr kullanılmaz.** Taşınabilirlik `hil_backend` arayüzü ile sağlanır. | Devicetree derleme anında çözülür, K1 ile çelişir. Asıl donanım arayüzü MCU pinleri değil, HIL kanallarıdır. |
| **K5** | **Build: CMake + Ninja + arm-none-eabi-gcc** (STM32Cube bundle, 13.3.1). Flash: `STM32_Programmer_CLI`. Debug: VS Code (Cortex-Debug + ST-LINK GDB server). CubeMX/CubeIDE artık kullanılmaz, `.ioc` sadece referans olarak tutulur. | Komut satırından tekrarlanabilir build, CI'a uygun, IDE bağımsız. |
| **K6** | **Protokol: ikili (binary), COBS çerçeveleme + CRC-16**, sabit başlık (sürüm, mesaj tipi, sıra no). Payload'lar little-endian sabit yapılar. Okunabilirlik için host'ta `hilctl` CLI. | MCU'da JSON parser gerekmez, boyutlar deterministik, ileride ADC akışı (streaming) için uygun. Hatalı paket sonrası yeniden senkronizasyon COBS ile doğal. |
| **K7** | **Üç katmanlı yapılandırma (YAML):** `hardware/` (HIL kanalı → MCU kaynağı), `profiles/` (ECU sinyali → HIL kanalı + ölçekleme), `testcases/` (adımlar ve kriterler). Testler yalnızca ECU sinyal isimlerini kullanır. | Kart değişince sadece `hardware/` ve backend değişir. Testler ve profiller korunur. |
| **K8** | **Host: Python 3.13**, `minihil` paketi (kütüphane + CLI), **PySide6** masaüstü GUI, pydantic şema doğrulama, HTML + JUnit rapor. | Arayüz, runner ve cihaz kütüphanesi tek dilde. `pyserial`, `python-can`, `pyqtgraph` hazır. |
| **K9** | **Güvenli durum:** Açılışta, bağlantı kopunca, heartbeat zaman aşımında ve `RESET_TO_SAFE` komutunda tüm çıkışlar pasife (DAC 0V, PWM durur, GPIO high-Z) alınır. | ECU'ya kontrolsüz sinyal gitmemeli. |
| **K10** | **Doğrulama/akıl kontrolü host'ta**, firmware sadece temel kontrolleri yapar ve geçersiz komutu reddeder. | Çakışma tespiti, öneriler ve anlaşılır hata mesajları Python'da çok daha kolay. |
| **K11** | **Host bağlantısı varsayılan olarak UART** (8N1, akış kontrolü yok, F407'de USART2 PA2/PA3 + DMA, 921600 baud). Protokol katmanı `host_transport.h` arayüzü üzerinden transport'tan bağımsızdır. USB CDC, USB device'ı olan kartlar için derleme seçeneği olarak kalır (`MINIHIL_HOST_LINK=usb`, `f407-usb-debug`). (16.12.2026, K1/K3'ü günceller) | Her kartta USB device portu yok, ama UART neredeyse her kartta erişilebilir (Nucleo'larda ST-LINK VCP olarak). COBS bayt akışı için tasarlandığından protokol değişmez. Bağlantı kopması USB'deki gibi algılanamaz, heartbeat (K9) ile yakalanır. |
| **K12** | **Host bağlantısı soyutlaması paket seviyesindedir** (hedef mimari, kod CAN'li ilk kartla yazılır). Komutlar ve paket formatı (başlık + payload + CRC) her transport'ta aynıdır. Altında bir `packet_link` arayüzü (paket gönder/al) bulunur. Akış transport'ları (UART, USB CDC, ileride TCP) paketleri COBS ile çerçeveler (`StreamLink`). Mesaj tabanlı transport'lar kendi sınırlarını kullanır: CAN için **ISO-TP** (ISO 15765-2), ileride UDP. Paket CRC'si her transport'ta korunur. Host tarafı aynı yapıdadır: `Device(link)` → `SerialLink` / `CanIsoTpLink` (`python-can` + `can-isotp`). Bayt akışı transport'u DMA ile ya da kesmeyle beslenebilir, arayüz DMA varsaymaz. (16.12.2026) | Bazı kartlarda UART pini de olmayabilir, haberleşme CAN ile gerekebilir. CAN bayt akışı değil, 8/64 baytlık mesajlardır. Bu yüzden soyutlama bayt akışında değil paket seviyesinde olmalıdır. Aynı desen UDS (CAN'de ISO-TP, Ethernet'te DoIP) ve ASAM XCP'de (on CAN / SxI / Ethernet / USB) kullanılır. Bugünkü `host_transport.h` bayt akışı arayüzü `StreamLink`'in altında aynen kalır. Komut işleme (`Dispatch`) zaten paket seviyesinde olduğu için refactor küçüktür ve test edilebilir CAN donanımı olmadan yapılmaz. |
| **K13** | **Kanal modeli (M2):** Kanal yapılandırması MCU pinini taşır (`u8 = port × 16 + pin`), ECU sinyali → pin eşlemesi host'ta `hardware/` ve `profiles/` dosyalarındadır. DAC/ADC değerleri kabloda **ham sayım**dır, voltaj dönüşümü ve kalibrasyon host'ta yapılır. Yapılandırma `CONFIG_BEGIN` → `CONFIG_CHANNEL` → `CONFIG_COMMIT` ile atomik uygulanır ve kartı güvenli duruma alır. Çıkışlar yalnız açık `ENABLE_OUTPUTS` komutuyla açılır, güvenli durumda çıkışa `SET` reddedilir. ADC istek anında N örnek alıp ortalar. Firmware yalnız kendi kullandığı pinleri reddeder, kart üstü bileşen uyarıları host'tadır. (16.12.2026, ayrıntılar PROTOCOL.md bölüm 8.5–8.12) | Pin eşlemesi değişince firmware değişmez (K1). Ham sayım, kalibrasyonu ve harici DAC'ları (M8) host'ta tek yerde tutar. Açık etkinleştirme, bağlantı koptuktan sonra geç gelen bir isteğin ECU'ya kontrolsüz sinyal göndermesini engeller (K9). İstek anında ADC basit ve ölçüm anı belli. Sürekli örnekleme gerekirse akış (EVENT) ile eklenir. |
| **K14** | **Timer kanalları (M3):** Her PWM pininin timer'ı sabittir, 20 pin ve 6 bağımsız frekans vardır. Aynı timer'daki PWM'ler aynı frekansta olmak zorundadır, firmware uymayanı `TIMER_CONFLICT` ile reddeder. Frekans çalışırken `SET_PWM` ile değişir. `freq_in`, 32 bit TIM2 ve TIM5'te serbest koşan sayaç + DMA ile iki kenarı da kaydeder, aynı anda 2 giriş vardır (PB11/PB10 ve PA1/PA0). Kabloda ham timer sayımı gider. (22.12.2026, ayrıntılar PROTOCOL.md bölüm 8.13, 8.14 ve 10) | Sabit eşleme çakışma kuralını basit tutar. 32 bit sayaç geniş aralığı tek ayarla ölçer, DMA yüksek frekansta kenar kaçırmaz. TIM2'nin CH1/CH2'si UART host bağlantısıyla aynı DMA akışlarını kullandığı için CH3/CH4 seçildi. Daha çok giriş gerekirse 16 bit timer'lar beklenen frekans aralığı parametresiyle eklenir. |
| **K15** | **Profil formatı (M4):** Profildeki her sinyal, kanal tipi ve MCU pini (`pin: PA4`) ile yazılır. Sinyal adları takma addır: repo herkese açık, ECU dokümanındaki pin isimleri yazılmaz. HIL pini ile ECU pini arasındaki devre `front_ends` altında tanımlanır: `gain` (ECU voltajı = HIL voltajı × gain) veya `switch` (pin yüksek = kontak kapalı). Birim dönüşümü `points` tablosudur (iki nokta lineer, çok nokta NTC). Çıkışların başlangıç değeri zorunludur, analog ve frekans çıkışları `limits_v` / `limits_hz` dışına sürülmez. Bilinmeyen veya tekrar eden anahtar hatadır. Validator bütün hataları birlikte listeler. (23.12.2026) | Discovery'de pin adı zaten kanal adıdır, ara ad katmanı bugün bir şey kazandırmaz. Karşılığında kart değişince profildeki pinler de değişir (K7'den sapma). M8'de I/O kartının `hardware/` dosyası `AO1` gibi kanal adları ve `front_ends` devrelerini taşıyacak, profiller o zaman bir kez güncellenir. |
| **K16** | **Test formatı ve koşu kuralları (M5):** Bir dosya bir test, bir klasör bir test setidir. Adımlar `set`, `wait`, `expect`, `measure`. `expect` ya değer + `tolerance` / `tolerance_pct`, ya `min` / `max`, ya da `low` / `high` / `no_signal` alır. `timeout` verilirse koşul sağlanana kadar ölçüm tekrarlanır. PWM ve frekans sinyallerinin duty'si `SINYAL.duty` ile yazılır. Her test profili yeniden yükler ve başlangıç değerlerinden başlar. FAIL testi durdurmaz. ERROR (kart cevap vermedi, komutu reddetti veya kendiliğinden güvenli duruma geçti) kalan adımları atlar. `teardown` ikisinden sonra da denenir, test her durumda `RESET_TO_SAFE` ile biter. Bütün dosyalar port açılmadan doğrulanır. (23.12.2026) | Testler birbirinden bağımsız kalır. Yanlış ölçüm ile yapılamayan ölçüm karışmaz. Yazım hatası karta ulaşmaz. |
| **K17** | **GUI tasarımı (M6):** Tek pencere, solda dört ekranlık menü: Bağlantı, Profil, Canlı kanallar, Testler. Üst çubuk her ekranda portu, kartı, profili, çıkışların durumunu ve "Güvenli duruma al" düğmesini gösterir. Seri portun tek sahibi ayrı bir thread'deki worker'dır (`minihil_gui/worker.py`), 250 ms'de bir heartbeat gönderir. Cevapsız kalan veya cevabı bozuk olan her istek bağlantıyı kapatır ve heartbeat durur. Kartın hata koduyla reddettiği istekte bağlantı sürer, neden ekranda yazılır. Bağlantı kesilirken ve pencere kapanırken `RESET_TO_SAFE` gönderilir. Port listesinde yalnız `GET_INFO`'ya cevap veren miniHIL kartları görünür: açılışta, yeni bir USB seri port takılınca ve "Kartı ara" ile bütün USB seri portlarına (USB-TTL çevirici ve USB CDC) sorulur, USB olmayan portlara sorulmaz. Testler ekranının düzeni ecu.test'i örnek alır (25.12.2026): gri başlıklı paneller, solda Testler ve Sinyaller (profildeki sinyallerin aranabilir listesi) sekmeleri, altında son koşu, sağda turuncu başlıklı Editör (araç çubuğu, Test adımları ve Özellikler sekmeleri). Output, Input ve Wait ekleme düğmeleri tablonun solunda ayrı bir gri şerittedir, seçili adımın ayarları tablonun altında kendi başlığındadır. Araç çubuklarında yazı yoktur, düğmenin işi üstüne gelince yazar. Tabloda bölüm başlıkları da numaralanır. Simgeler miniHIL'in kendisinindir, ecu.test'ten alınmaz. Görünümü benzer, ecu.test'in bütün özellikleri hedeflenmez. Test adımları YAML yazmadan düzenlenir: sinyali listeden adımların arasına sürükleme (çıkış Output, giriş Input adımı olur), sürükleyerek sıralama, adıma yorum yazma (dosyada adımın `name` alanı). Hazırlık, Test ve Bitiş ağacın açılıp kapanan dallarıdır ve kendi sonuçlarını gösterir. Sütunlar #, İşlem / Ad, Parametre (sürülen değer, süre), Beklenti, Ölçülen, Sonuç ve Yorum'dur. Hücreler düz metin görünür, seçili satırda düzenlenebilir alanlar belirir. Koşu sırasında o anki adımın satırı renklenir ve görünür kalır (dalı kapalıysa başlığı renklenir). Hız ayarı yoktur, koşuyu gözle izlemek için teste Wait adımı konur. PASS ve FAIL yalnız beklentisi olan adımda yazar: Output, Wait ve yalnız ölçen Input ecu.test'teki gibi gri NONE gösterir, komut başarısız olursa ERROR yazar. Beklenti tek hücreye yazılır: `1.0 ± 0.03`, `1000 ± 1 %`, `> 2.5`, `0.5 … 1.2`, `sinyal yok`. Boş beklenti yalnız ölçer. Sınırlar dahildir, bu yüzden `>` yazılınca `≥` gösterilir. Yüzde ölçen sinyalde tolerans `puan` veya `% bağıl` diye yazılır, yalın `%` belirsiz olduğu için reddedilir. Anlaşılmayan beklenti dosyaya yazılmaz (`minihil_gui/expectation.py`). İşlemler Output, Input ve Wait'tir. Ağaçta her satır ayrı bir adımdır ve sırayla numaralanır. Dosyada birden çok kanallı bir adım, satırlarından biri taşınınca veya ayrı ayarlanınca bölünür. İç içe adım blokları, döngü ve test parametreleri test formatını (K16) değiştirir, M6'nın kapsamında değildir. Arayüzde YAML metni yoktur, ağacın okuyamadığı bozuk dosya bir metin düzenleyicide düzeltilir. Tek kaynak dosyanın metnidir: arayüz yalnız değişen adımın metnini değiştirir, yorumlar ve diğer satırlar olduğu gibi kalır (`minihil/config/casetext.py`). Profil ekranı aynı düzeni kullanır (25.12.2026): solda profil listesi ve Mesajlar paneli, sağda Editör (Sinyaller, Ön devreler, Özellikler sekmeleri). Sinyaller tek tabloda, Çıkışlar ve Girişler başlıkları altında, satırında düzenlenir. Pin listesi yalnız o tipi yapabilen pinleri gösterir, dolu pinler gri durur ve kimin kullandığını yazar. Hata ve uyarılar Türkçedir (`minihil_gui/issue_text.py`, CLI İngilizce kalır), mesaja tıklayınca satırına gidilir. Yalnız hatasız ve kaydedilmiş profil karta gönderilir, gönderince çıkışlar kapalı kalır. Arayüz dili Türkçedir. (24.12.2026, ekranların içeriği M6 bölümünde) | Pencere takılsa da heartbeat aksamaz. `Device` aynı anda tek istek taşır, tek sahip kilit gerektirmez. Heartbeat durunca kart çıkışlarını kendisi kapatır (K9), böylece belirsiz bir hatanın sonucu her zaman güvenli durumdur. Çeviricinin USB kimliği kartı tanıtmaz, kartı yalnız kendi cevabı tanıtır. `GET_INFO` kartın durumunu değiştirmez. |

## 3. Mimari

```
┌──────────────────────── Host (PC, Python) ────────────────────────┐
│  minihil_gui (PySide6)                                            │
│    ├─ Profil editörü     ├─ Canlı kanal paneli    ├─ Test editörü │
│  minihil (kütüphane + CLI: hilctl, minihil run)                   │
│    ├─ config: hardware / profile / testcase şemaları + validator  │
│    ├─ runner: adım yürütme, kriter değerlendirme, rapor           │
│    └─ device: protokol (COBS+CRC), transport (pyserial)           │
└───────────────────────────────┬───────────────────────────────────┘
                                │ UART (varsayılan) / USB CDC (seçenek)
┌───────────────────────── Firmware (STM32) ────────────────────────┐
│  core      : ana döngü, zaman (µs sayaç), heartbeat, güvenli durum│
│  protocol  : COBS, CRC, komut dağıtıcı            (taşınabilir)   │
│  channels  : kanal yöneticisi + kanal tipleri     (taşınabilir)   │
│  ──────────── hil_backend.h (donanım soyutlama arayüzü) ───────── │
│  backend/stm32f4 : LL ile GPIO, ADC, DAC, TIM, (SPI, UART, CAN)   │
│  platform  : host_transport (UART+DMA / USB CDC), clock, startup  │
└───────────────────────────────────────────────────────────────────┘
```

### Host bağlantısı katmanları (K11, K12)

```
  Komutlar (PING, GET_INFO, CONFIGURE, ...)          ← transport'tan bağımsız
  Paket: başlık + payload + CRC-16                   ← transport'tan bağımsız
  ───────────── packet_link (paket gönder/al) ─────────────  ← K12, CAN'li kartla
  StreamLink (COBS)                     IsoTpLink (ISO 15765-2)      (ileride) UdpLink
    │                                     │
  host_transport.h (bayt akışı)         CAN sürücüsü (bxCAN, FDCAN, ...)
    ├─ UART: DMA veya RX/TX kesmesi
    └─ USB CDC
```

Bugün kodda `packet_link` katmanı yoktur: `host_link`, COBS çerçevelemeyi doğrudan
`host_transport.h` üzerinde yapar. Bu, `StreamLink`'in bugünkü halidir.

### Yapılandırma katmanları

```
testcases/ecu_x/fan_control.yaml   "COOLANT_TEMP = 90 °C" → "FAN_OUT aktif mi?"
        │
profiles/ecu_x.yaml                COOLANT_TEMP → AO1, NTC tablosu (°C → V)
        │                          FAN_OUT      → DI3
hardware/stm32f407_disco.yaml      AO1 → DAC1_OUT1 (PA4), 0–3.0 V
        │                          DI3 → PB1, giriş
firmware (backend/stm32f4)         PA4 analog mod, DAC kanal 1 enable  ← yalnız burada
```

### Kanal tipleri (planlanan)

| Tip | Yön | Parametreler | Milestone |
|---|---|---|---|
| `gpio_out` | çıkış | seviye | M2 |
| `gpio_in` | giriş | pull, okuma | M2 |
| `dac_out` | çıkış | voltaj | M2 |
| `adc_in` | giriş | örnek sayısı, ortalama | M2 |
| `pwm_out` | çıkış | frekans, duty | M3 |
| `freq_in` | giriş | frekans, duty, darbe sayısı | M3 |
| `uart` | iki yönlü | baud, format, zaman damgalı TX/RX | M7 |
| `can` | iki yönlü | bitrate, filtre | M7 |
| `spi_dac_out` | çıkış | harici çok kanallı DAC | M8 |
| `crank_gen` | çıkış (motor) | diş deseni, rpm | M9 |

## 4. Hedef repo yapısı

```
mini_hil/
├── firmware/
│   ├── CMakeLists.txt
│   ├── cmake/arm-none-eabi.cmake
│   ├── boards/stm32f407_disco/    startup, linker script, clock, board init
│   ├── vendor/                    CMSIS, STM32F4 HAL/LL, ST USB Device lib
│   ├── src/
│   │   ├── core/                  main loop, zaman, güvenli durum
│   │   ├── protocol/              cobs, crc, dispatcher
│   │   ├── channels/              kanal yöneticisi ve tipleri
│   │   └── include/hil_backend.h
│   ├── backend/stm32f4/           LL implementasyonu
│   ├── platform/stm32f4/          host_transport: UART (DMA), isteğe bağlı USB CDC + ST USB glue
│   └── tests/                     taşınabilir kodun host unit testleri
├── host/
│   ├── pyproject.toml
│   ├── minihil/                   kütüphane + CLI
│   ├── minihil_gui/               PySide6 uygulaması
│   └── tests/                     pytest
├── hardware/                      HIL donanım tanımları (YAML)
├── profiles/                      ECU profilleri (YAML)
├── testcases/                     test case'leri (YAML)
└── docs/
    ├── IMPLEMENTATION_PLAN.md     (bu doküman)
    ├── PROTOCOL.md                (M1)
```

## 5. Milestone'lar

Her milestone için doğrulama seviyeleri ayrı raporlanır:
**[U]** unit/host test, **[B]** hedef derleme, **[H]** gerçek donanım testi.
Bir milestone yalnızca tüm kabul kriterleri sağlandığında tamamlanmış sayılır.

### Faz 1 — Uçtan uca ilk dilim (MVP)

#### M0 — Repo ve build temeli
Amaç: USB CDC echo firmware'ini yeni repoda, CMake ile derleyip flashlamak.

- [x] Yeni repo (`minihil`), `.gitignore`, `.gitattributes` (LF)
- [x] Dizin yapısı: `boards/`, `platform/`, `src/`, `vendor/`, `tests/`
- [x] Vendor: CMSIS, STM32F4 HAL/LL **v1.8.5** (ST GitHub, tam LL dahil: `tim`, `adc`, `dac`, `spi`, `usart`…), ST USB Device lib
- [x] `CMakeLists.txt` + toolchain dosyası + `CMakePresets.json` (`f407-debug`, `f407-release`, `host-tests`). Kendi kodumuzda `-Wall -Wextra -Werror`, `.elf/.hex/.bin` + map
- [x] `flash` hedefi (`STM32_Programmer_CLI`), VS Code task'ları ve ST-LINK debug yapılandırması
- [x] `hil_usb_cdc` ve host testleri taşındı, CTest ile koşuyor
- [x] Board katmanı (`board.c/h`): clock, LED'ler, fault handler'lar. PE3 (LIS3DSH CS) yüksek tutularak PA5–PA7 serbest bırakıldı
- [x] README

Kabul:
- [x] [B] Temiz build, Debug ve Release, uyarısız (29.11.2026: Flash 17.3 KB / RAM 9.1 KB, Debug)
- [x] [U] `hil_usb_cdc` host testleri geçer
- [ ] ~~[H] Flash sonrası `usb_cdc_echo_test.py` tüm boyutlarda PASS, CN5 çıkar-tak sonrası tekrar PASS~~ K11 ile düştü: echo firmware'i artık yok, host bağlantısının donanım kabulü M1'deki UART `PING` testleriyle yapılır.
- [x] [H] VS Code ST-LINK debug oturumu `main`'de durur (03.12.2026: Cortex-Debug + ST-LINK GDB server 7.11. ST-LINK firmware V2J31 → V2J45M31 güncellemesi gerekti. Flash + verify de donanımda geçti)

#### M1 — Protokol v1
Amaç: Host ile firmware arasında güvenilir, sürümlü komut/yanıt kanalı.

- [x] [Protokol v1](PROTOCOL.md): COBS + CRC-16/CCITT çerçeveleme, başlık (sürüm, paket türü, komut tipi, seq, uzunluk) ve hata kodları. Gözden geçirildi ve kesinleşti (16.12.2026). Eklenen kurallar: yanıtlar yalnız sondan büyür (host fazlasını yok sayar), host bilinmeyen `kind`'ı yok sayar, istekler katıdır. Yeniden denemede komut ikinci kez çalışır: komutlar idempotent tasarlanır, olay tetikleyenler `op_id` taşır. Payload 255 baytta kalır, büyük veri komut seviyesinde parçalanır
- [x] Host bağlantısı soyutlaması (K11): `host_transport.h`, transport'tan bağımsız `host_link` (komut yönlendirme), UART transport'u (USART2 + DMA, kesmesiz) ve USB CDC adaptörü. Varsayılan build UART (16.12.2026)
- [x] Firmware: `cobs`, `crc16`, `frame`, `packet`, komut yönlendirmesi, `PING`, `GET_INFO` (fw sürümü, board id, protokol sürümü, MCU UID, kanal tipleri; kart kimliği `device_info.h` ile boards katmanından), `RESET_TO_SAFE` ve `HEARTBEAT` (çalışma süresi, güvenli durum, doyumlu CRC/çerçeve hata sayaçları). Komut işleme `commands.c`'de (16.12.2026)
- [x] Host: `minihil.device` (transport, framing, seq eşleme, timeout, yeniden deneme, protokol sürümü kontrolü, `heartbeat()`, `reset_to_safe()`), `hilctl ping | info | heartbeat | safe` (16.12.2026). Runner heartbeat'i kendi döngüsünden gönderir (M5). Arka planda gönderen yardımcı GUI ile (M6) eklenecek
- [x] Güvenli durum ve heartbeat watchdog'u (K9): açılışta `POWER_ON`, zaman aşımında `HEARTBEAT_TIMEOUT`, `RESET_TO_SAFE` ile `HOST_REQUEST`, USB kopunca `LINK_DISCONNECT`. Turuncu LED güvenli durumu gösterir. M1'de çıkış kanalı olmadığı için yalnız durum tutulur; çıkışları pasife alma M2'de kanal yöneticisiyle bağlanır (16.12.2026)

Kabul:
- [x] [U] COBS/CRC için bilinen vektörler. Bozuk/eksik/aşırı uzun çerçeve sonrası resync (03.12.2026: `test_cobs`, `test_crc16`, `test_frame_packet`)
- [x] [U] `PING` yanıtı bilinen vektörle eşleşir. 255 bayt payload, USB TX meşgul durumu, hatalı paket ve yeniden bağlanma `test_hil_usb_cdc` ile doğrulandı.
- [x] [U] UART RX halka tamponu (`rx_ring`): kısmi okuma, sarmalama (wrap), DMA sayacı sınır durumu `test_rx_ring` ile. USB adaptöründe oturum değişimi ve hata bildirimi `test_hil_usb_cdc` ile (16.12.2026)
- [x] [U] `GET_INFO` yanıt düzeni, istekte payload → `BAD_LEN`, `host_link` üzerinden uçtan uca çerçeve (`test_commands`, `test_hil_usb_cdc`). Host: PROTOCOL.md örnek dizileri, bozuk yanıt ve farklı protokol sürümü reddi (`test_get_info`) (16.12.2026)
- [x] [U] Watchdog: açılışta kapalı, yalnız HEARTBEAT besler, tam süre dolunca tetiklenir (ms sayacı başa dönerken de), `timeout_ms = 0` kapatır, sınırlar 100/10000 ms. `RESET_TO_SAFE` watchdog'a dokunmaz. Sayaçlar doyumlu. USB kopunca `LINK_DISCONNECT` (`test_commands`, `test_hil_usb_cdc`). Host: `test_heartbeat` (16.12.2026)
- [x] [B] `f407-debug`, `f407-release` (UART) ve `f407-usb-debug` uyarısız derlenir (16.12.2026: UART Debug Flash 8.5 KB / RAM 4.2 KB)
- [x] [U] `hilctl ping --count N --size S`: değişen payload, yeniden deneme de kayıp sayılır (çıkış kodu 1), nearest-rank p99. `Device` port timeout'unu yalnız açılışta bir kez ayarlar (`test_ping`) (16.12.2026)
- [x] [H] UART üzerinden `hilctl ping` PASS (3.3 V USB-UART çevirici, PA2/PA3, 921600 baud). 19.12.2026: `f407-debug`, PL2303HXA çevirici (COM7), `hilctl ping | info | heartbeat` PASS. ST-LINK VCP (COM3) kullanılamaz: Discovery'de STM32F407'nin hiçbir USART'ına bağlı değil (UM1472 7.3.3). Bağlantı [LOOPBACK.md](LOOPBACK.md) bölüm 1
- [x] [H] 10.000 `PING`: kayıp 0, gecikme istatistiği raporlanır. 16.12.2026, **USB CDC** (`f407-usb-debug`, COM6): 32 B → ort. 0.285 / p99 0.384 / maks 0.800 ms; 255 B → ort. 1.441 / p99 1.626 / maks 3.085 ms. 19.12.2026, **UART** (`f407-debug`, 921600 baud, COM7): 32 B → ort. 1.197 / p99 1.290 / maks 3.205 ms; 255 B → ort. 6.622 / p99 6.734 / maks 7.996 ms (hat süresine bağlı: 266 B'lik çerçeve tek yönde ≈ 2.9 ms). Dört seride de 10.000 OK, 0 hata, 0 yeniden deneme, CRC/çerçeve hata sayacı 0

Not (UART çevirici): PL2303HXA çipli çeviriciler Windows 11'de Prolific'in güncel sürücüsüyle (3.9.6.0) çalışmaz. Aygıt Yöneticisi "PHASED OUT SINCE 2012" der, COM portu oluşmaz. Eski sürücü [pl2303-legacy](https://github.com/johnstevenson/pl2303-legacy) ile kurulunca çalıştı (19.12.2026). Windows Update sürücüyü yükseltirse araç yeniden çalıştırılır. Yeni çevirici alınacaksa CP2102, CH340 veya FT232 tercih edilmeli.
- [x] [H] Host süreci öldürülünce firmware heartbeat süresi içinde güvenli duruma geçer. 16.12.2026, USB CDC: `hilctl heartbeat --timeout-ms 500` süreci zorla sonlandırıldı, 770 ms sonra durum `POWER_ON` → `HEARTBEAT_TIMEOUT`. `hilctl ping | info | heartbeat` de USB üzerinden kartta PASS

Not: İlk 10.000 PING denemesinde gecikme ~36 ms çıktı. Sebep host tarafıydı: Windows'ta pyserial'de port timeout'unu değiştirmek portu yeniden yapılandırıyor (USB CDC'de ~18 ms), `Device` bunu her istekte iki kez yapıyordu. Düzeltildi: timeout açılışta bir kez 10 ms'ye ayarlanır, yanıt süresi `Device` içinde izlenir.

#### M2 — Kanal modeli + temel kanallar (GPIO, DAC, ADC)
Amaç: Çalışma anında kanal yapılandırma ve ilk loopback ölçümü.

- [x] [Protokol eki](PROTOCOL.md) (bölüm 8.5–8.12): kanal komutları, kanal girdisi, hata ayrıntısı, `SAFE_STATE` hatası, `CONFIGURED` güvenli durum nedeni, GET_INFO `max_channels`. Kararlar K13'te (16.12.2026)
- [x] `hil_backend.h` arayüzü (pin, gpio, adc, dac): `src/channels/hil_backend.h`. STM32F4 LL backend'i `backend/stm32f4/hil_backend.c` (GPIO, DAC PA4/PA5 tamponlu, ADC1 480 çevrim örnekleme), kartın pin tablosu `Board_HilPinState` ile boards katmanında. Unit testler için kaydeden mock (16.12.2026, [U] [B]; [H] 22.12.2026 loopback kabulü)
- [x] Kanal yöneticisi: `CONFIG_BEGIN` / `CONFIG_CHANNEL` / `CONFIG_COMMIT` (atomik uygula veya reddet), `GET_CONFIG`, `SET`, `READ`, `ENABLE_OUTPUTS`. Güvenli duruma geçişte çıkışlar pasife alınır (K9). `src/channels/channels.c`, en çok 32 kanal; güvenli durum politikası `safe_state.c`'de (16.12.2026, [U])
- [x] Kanal tipleri: `gpio_out`, `gpio_in`, `dac_out`, `adc_in` (çoklu örnek + ortalama, min/max) (16.12.2026, [U] [B], donanım doğrulaması loopback kabulünde)
- [x] [`hardware/stm32f407_disco.yaml`](../hardware/stm32f407_disco.yaml) v0: 82 pinin tamamı; yetenek (gpio/adc/dac), ADC/DAC kanalı, P1/P2 header pini, firmware rezervasyonu (build'e göre, `board.c` ile aynı) ve kart üstü bağlantılar `info`/`warn`/`avoid` seviyesiyle. Besleme (VDD ≈ 3.0 V), analog ve host bağlantısı bilgileri. Kaynak: UM1472 Rev 9 ve MB997 E-01 şeması. G-01 revizyonu (WM8904 codec, IIS2DLPC ivmeölçer) doğrulanmadı (17.12.2026). Pydantic şeması M4'te
- [x] `hilctl configure | set | read | enable` (ham kanal düzeyi). Kanal tanımı komut satırında: `gpio_out:PD0:1:od`, `gpio_in:PD1:up`, `dac_out:PA4:2048`, `adc_in:PA1:32`. Host: `Device.configure/get_config/set/read/enable_outputs`, kanal hata ayrıntısı `DeviceError.index/reason` (16.12.2026, [U])
- [x] [Loopback kablolaması ve kabul yöntemi](LOOPBACK.md): PA4 → PA1, PA5 → PC1 (kablo), PE7 ↔ PE8 (P1-25/26 jumper başlığı). Hepsi P1'de, iki build'de de serbest. DAC→ADC karşılaştırması sayım üzerinden (oransal, VREF hatasından bağımsız). Güvenli durumda pasiflik karşı girişin pull direnciyle ölçülür (17.12.2026)

Kabul:
- [x] [U] Kanal yöneticisi mantığı (geçersiz pin/tip reddi, atomik uygulama, güvenli durumda SET reddi, güvenli duruma geçişte çıkışların pasife alınması) mock backend ile: `firmware/tests/test_channels.c`, `host/tests/test_channels.py` (16.12.2026)

> Kablosuz duman testi [H] (16.12.2026, USB CDC): 26/26 kontrol geçti. Pin ret nedenleri; commit
> sonrası pasif kurulum, ST-LINK ile çalışırken okunan GPIOE/GPIOA/DAC yazmaçlarıyla doğrulandı;
> pull-up/pull-down okuması; güvenli durumda `SET` reddi; PE7'de 1000 toggle IDR üzerinden 0 hata
> (kendi pininden geri okuma, loopback değil); `RESET_TO_SAFE` ve heartbeat zaman aşımında çıkışların
> high-Z ve DAC'ın 0'a dönmesi; `ENABLE_OUTPUTS` ile başlangıç değerleri; boş yapılandırmada pinlerin
> analog moda bırakılması. ADC 255 örnek `READ` 6.6 ms (USB gidiş-dönüş dahil).

Loopback ölçümleri 22.12.2026'da USB CDC (`f407-usb-debug`, COM6) ile, [LOOPBACK.md](LOOPBACK.md)
bölüm 2'deki kablolamayla yapıldı. Yeniden deneme 0, CRC/çerçeve hatası 0. `hilctl configure | enable | set |
read | safe` da aynı kablolamayla kartta denendi.

- [x] [H] DAC→ADC taraması, 0.1 V adımlarla: DAC tamponunun doğrusal aralığında (0.2–2.8 V) hata ≤ ±30 mV. Ölçülen en büyük hata PA4→PA1 8.8 mV, PA5→PC1 3.2 mV (64 örnek ortalaması, sayım farkı × 3000/4095). İlk hedef 0–3.0 V'un tamamıydı, uçlarda sağlanmıyor: tampon doyuyor. 0.0 V'ta +56.6 / +54.6 mV (ADC 77 / 75 sayım), 3.0 V'ta −55.2 / −44.7 mV (ADC 4020 / 4034 sayım). 0.1 V ve 2.9 V adımları da ±30 mV içinde. Sonuç: DAC tam 0 V veremez, güvenli durumda da yaklaşık 55 mV kalır. Bu davranış kabul edildi, firmware değişmedi (22.12.2026)
- [x] [H] GPIO loopback: 1000 toggle, hata 0. PE7→PE8, PE8→PE7 (push-pull) ve PE7→PE8 (open-drain + pull-up), üçünde de 0 hata
- [x] [H] `RESET_TO_SAFE` sonrası tüm çıkışların pasif olduğu ölçülerek gösterilir. PE7 high-Z: PE8 pull-up ile 0 → 1, pull-down ile 1 → 0. PA4 DAC: ADC 3007 → 77 sayım (tampon alt sınırı), DAC `READ` 0. Heartbeat zaman aşımında (500 ms) aynı sonuçlar, durum `HEARTBEAT_TIMEOUT`

#### M3 — Timer kanalları (PWM üretimi, frekans ölçümü)
- [x] Backend: timer + kanal + AF eşlemesi (ST CubeMX veritabanından doğrulandı), çalışma anında prescaler/ARR hesabı (`src/channels/pwm_timing.c`) (22.12.2026, [U] [B])
- [x] `pwm_out` (frekans, duty), `freq_in` (input capture: frekans, duty, darbe sayısı, timeout; `src/channels/capture.c`), `SET_PWM` komutu. Host: `Device.set_pwm`, `PwmReading`/`FreqReading`, `hilctl pwm`. Kararlar K14'te (22.12.2026, [U] [B], [H] aşağıda)
- [x] Timer paylaşım kuralları `hardware/` dosyasında (aynı timer = aynı frekans): `pwm`, `freq` ve `timers` alanları (22.12.2026)

Kabul:
- [x] [U] Prescaler/ARR hesaplayıcı: hedef frekans → gerçekleşen frekans hatası tablosu (`test_pwm_timing`). 1 Hz–100 kHz taramasında en kötü hata 84 MHz timer'da %0.059, 168 MHz'te %0.029 (22.12.2026)
- [x] [U] Kenar değerlendirmesi: sayaç, halka ve darbe sayısı başa dönmesi, sinyal kaybı ve dönüşü, frekans değişimi, uç duty'ler (`test_capture`). Timer çakışmaları, `SET_PWM`, güvenli durum (`test_channels`), host `test_timer_channels` (22.12.2026)
- [x] [H] PWM→capture loopback, 10 Hz–100 kHz: frekans hatası < %0.1, duty hatası < %1 (10–90 %). 22.12.2026, USB CDC (`f407-usb-debug`), PE9 (TIM1) → PB11 (TIM2): 15 frekans × 5 duty, 75 noktanın 75'i geçti. En büyük frekans hatası %0.0006, duty hatası 0.029 yüzde puanı (98765 Hz). 100 kHz'te 10 s boyunca 37.020 okumanın hepsi tam 100 kHz / %50, PC saatine göre 100.006 kHz. Duty 0 ve 100'de "sinyal yok" ve doğru seviye. `RESET_TO_SAFE` ve heartbeat zaman aşımında PWM durdu (0 yeni darbe), PE9 high-Z
- [x] [H] Aynı timer'da çakışan frekans isteği firmware tarafından reddedilir (22.12.2026, USB CDC: PE9 1 kHz + PE11 2 kHz, `CONFIG_COMMIT` ve `SET_PWM`'de `TIMER_CONFLICT`)

> Duman testi [H] (22.12.2026, USB CDC, M2 kablolaması): PA4 `gpio_out` ile üretilen 2000 darbe PA1
> `freq_in`'de tam 2000 sayıldı (yaklaşık 3 kHz). Sinyal kesilince ve hat yüksekte sabitlenince
> "sinyal yok" ve doğru seviye okundu. PWM çıkışı yalnız TIM1'de (PE9)
> ölçüldü. TIM3, TIM4, TIM8, TIM9 ve TIM12 pinleri kartta denenmedi. UART build'de timer
> kanalları ilk kez M4'te denendi (PE9 → PB11). Loopback'te üretim ve ölçüm aynı kristali kullanır, bu yüzden
> kristalin mutlak hatası bu ölçümde görünmez.

#### M4 — Host yapılandırma katmanı
- [x] pydantic şemaları: `hardware`, `profile` (`host/minihil/config/`). Format kararları K15'te (23.12.2026, [U])
- [x] Validator: pin/yetenek uyumu, timer paylaşımı, aralık sınırları, rezerve pin kullanımı. Anlaşılır hata mesajları. Kart üstü bileşenle paylaşılan pin uyarı, `avoid` pinler hatadır (`force: true` ile aşılır). Yalnız bir build'de rezerve olan pin uyarıdır, çünkü host firmware'in hangi build olduğunu bilmez. Kartsız kontrol: `minihil check <profile>` (23.12.2026, [U])
- [x] Ölçekleme: mühendislik birimi ↔ voltaj/frekans (lineer, tablo/NTC). Tablo dışına sürme reddedilir, ölçüm ise uç doğru parçasıyla uzatılır (23.12.2026, [U] [H])
- [x] `minihil apply <profile> <port>`: doğrula → kartı kontrol et (board id, kanal tipleri, kanal sayısı) → `CONFIGURE` gönder → `GET_CONFIG` ile geri oku ve karşılaştır. Çıkışları açmaz (23.12.2026, [U] [H])
- [x] `profiles/loopback.yaml` örnek profili (W1–W4 kablolaması) ve ilk ECU profili `profiles/vehicle_ecu.yaml`: 31 ECU pininin 21'i kanala bağlı. `TBC` işaretli değerler (sensör aralıkları, anahtar yönleri, frekans sensörü tipi, besleme) varsayımdır, ECU bilgisi gelince güncellenir (23.12.2026)

Kabul:
- [x] [U] Geçerli ve kasıtlı hatalı profil örnekleri (her kural için en az bir negatif test): `test_config`, `test_apply` (23.12.2026)
- [x] [H] Loopback profili uygulanır, geri okunan konfigürasyon birebir eşleşir. 23.12.2026, UART (`f407-debug`, COM7): `loopback.yaml` 8 kanal, `vehicle_ecu.yaml` 21 kanal birebir eşleşti

> Ölçekleme denemesi [H] (23.12.2026, UART, `loopback.yaml`, W1–W4): DAC1 0.2–2.8 V'ta 7 noktada hata en
> çok 10.3 mV. DAC2 %0–100'de 5 noktada en çok 0.18 yüzde puanı. PWM 100 Hz, 1 kHz ve 50 kHz'te frekans
> ve %25 duty doğru okundu, 0 Hz'te sinyal kesildi. GPIO 20 geçişte 0 hata. Yeniden deneme ve CRC/çerçeve
> hatası 0. `vehicle_ecu.yaml` yalnız uygulandı, çıkışları açılmadı ve ECU bağlanmadı.

#### M5 — Test runner ve raporlama
- [x] Testcase YAML formatı (K16): `profile`, `setup`, `steps` (`set`, `wait`, `measure`, `expect` + tolerans, `timeout`), `teardown`. Sinyal adı, yön, birim ve sınırlar profile göre koşudan önce denetlenir (23.12.2026, [U])
- [x] Runner (`minihil.runner`): adım yürütme, kriter değerlendirme, her adımda ölçülen değerlerin kaydı, FAIL/ERROR ayrımı. Koşu boyunca 250 ms'de bir heartbeat gönderir, kart kendiliğinden güvenli duruma geçerse bunu fark eder (23.12.2026, [U] [H])
- [x] Raporlar (`minihil.report`): HTML + JUnit XML. İzlenebilirlik: fw sürümü, protokol sürümü, kart UID'si, hardware/profil/test dosya hash'leri (SHA-256), tarih (23.12.2026, [U] [H])
- [x] `minihil run testcases/loopback COM7`: rapor `reports/<tarih>_<ad>/` klasörüne yazılır (git dışında). Çıkış kodu: 0 hepsi geçti, 1 FAIL var, 2 ERROR veya kullanılamayan dosya (23.12.2026)
- [x] `testcases/loopback/`: `dac_adc`, `pwm_freq`, `gpio`, `smoke` + kasıtlı başarısız `intentional_fail` (23.12.2026)

Kabul:
- [x] [U] Runner, sahte (simüle) cihazla: PASS, FAIL, timeout, cihaz hatası (reddedilen komut, susan kart, kendiliğinden güvenli duruma geçen kart, yanlış kart) senaryoları: `test_runner`, `test_testcase` (23.12.2026)
- [x] [H] Loopback test seti CLI'dan koşar. Beklenen PASS'lar ve kasıtlı FAIL doğru raporlanır. 23.12.2026, UART (`f407-debug`, COM7), W1–W4 takılı: 9 koşunun hepsinde 4 PASS ve kasıtlı 1 FAIL, CRC/çerçeve hatası 0. Cevap vermeyen portta (COM3) ERROR ve çıkış kodu 2

> Kartta denenmeyenler: koşu sırasında kablo çekme, Ctrl+C ve USB CDC build'i. İlk ikisi yalnız sahte cihazla test edildi.

#### M6 — Masaüstü GUI v1 (PySide6)
Ekran tasarımı (K17). Görsel taslak: [miniHIL masaüstü arayüzü taslağı](https://claude.ai/artifact/GMJ6X7bhGFx4MuUj5YMurR) (yalnız sahibinin hesabından açılır).

| Ekran | İçerik |
|---|---|
| Bağlantı | Bulunan kartların listesi ve hız, bağlan/kes, "Kartı ara". Kart bilgisi. Heartbeat, çalışma süresi, güvenli durum nedeni, yeniden deneme ve CRC/çerçeve hatası sayaçları |
| Profil | Solda profil listesi (durumuyla) ve hata/uyarı mesajları. Sağda Editör: Karta gönder, Yeni, Klasör aç, Kaydet, taşıma ve silme, geri al. Sekmeler: Sinyaller (tip, ad, pin, ön devre, birim, başlangıç, sınırlar, durum; altta seçili sinyalin pin bilgisi, dönüşüm noktaları ve tipine özel ayarları), Ön devreler, Özellikler |
| Canlı kanallar | Profil yükle. Solda çıkışları sürme ve giriş ölçümleri, sağda seçilen girişlerin son 30 saniyelik grafiği. Çıkışları aç, Duraklat |
| Testler | Solda sekmeli panel (test listesi ve sonuçlar, sinyal listesi), altında son koşunun özeti ve rapor. Sağda Editör: Koş, Durdur, Kaydet, adım düğmeleri, düzenlenebilir adım ağacı, testin özellikleri |

Yapım sırası:
- [x] Bağlantı ekranı, üst çubuk, menü ve worker thread: `host/minihil_gui/` (24.12.2026, [U] simüle kartla; [H] 26.12.2026)
- [x] Canlı kanallar: hazır profili yükleyip uygulama, çıkışları açma, elle set/read, `pyqtgraph` ile grafik (24.12.2026, [U] simüle kartla; [H] 26.12.2026). Girişler 100 ms'de bir okunur. Kanal başına en çok bir değer yoldadır, sürüklenen kaydırıcıdan yalnız en yenisi gider. Reddedilen değer son kabul edilene döner. Kart yeniden başlarsa bu fark edilir ve profil yeniden istenir
- [x] Demo modu: `minihil-gui --demo` arayüzü kartsız, loopback kabloları takılı simüle kartla açar. Gerçek portlara dokunmaz, demo olduğu üst çubukta yazar. Donanım doğrulaması yerine geçmez (24.12.2026, [U])
- [x] Testler: testcase listesi, koşturma, adım adım ilerleme, adımları ağaçta düzenleme (`steps_editor.py`), sinyal listesinden sürükleme (`signal_list.py`, 25.12.2026), boyutlandırılabilen paneller ve sütunlar (boyutlar saklanır), yeni test, silme (Geri Dönüşüm Kutusu'na), rapor açma (24.12.2026, [U] simüle kartla; [H] 26.12.2026). Runner'a ilerleme bildirimi ve durdurma eklendi. "Durdur", "Güvenli duruma al", "Bağlantıyı kes" ve pencereyi kapatma koşuyu en geç adım içindeki ilk kontrolde (≈ 50 ms + sürmekte olan istek) bitirir: `teardown` atlanır, `RESET_TO_SAFE` gönderilir, test ERROR sayılır ve raporda durdurulduğu yazar. Diskteki dosyalar koşar, kaydedilmemiş değişiklik varsa koşu başlamaz. Demo modunda üretilen rapor simüle kartla yapıldığını yazar
- [x] Profil editörü (`profile_page.py`, `signals_editor.py`, `front_ends_editor.py`): sinyal ve ön devre ekleme, düzenleme, sıralama, silme; her tip için yalnız `hardware/` dosyasındaki geçerli pinler, düzenlerken canlı hata ve uyarılar, yeni profil, karta gönderme (25.12.2026, [U] simüle kartla; [H] 26.12.2026). Yorumlar korunur: yalnız değişen kısmın metni değişir (`minihil/config/profiletext.py`). Yeni sinyal başka işe en az yarayan boş pini alır. Temel birim (V, Hz) dışında bir birim yazılınca ilk iki dönüşüm noktası kendiliğinden eklenir. Sinyal adı değişince onu kullanan testler kendiliğinden değişmez. `unmapped` listesi yalnız gösterilir

Kabul:
- [x] [H] Profil oluşturma → uygulama → test koşturma → rapor akışının tamamı CLI kullanmadan ve YAML yazmadan GUI'den yapılır
  - 26.12.2026, UART (COM7), loopback kabloları: akışın tamamı gerçek pencerede, gerçek kartla, tıklama ve tuşları
    üreten bir betikle geçti. Boş profilden 8 sinyal, karta gönderme, dört kabloda elle sürme ve ölçme, boş testten
    PASS ve rapor. Loopback seti beklendiği gibi: 4 PASS, kasıtlı FAIL. "Durdur" 57 ms'de, "Güvenli duruma al" 52 ms'de
    koşuyu bitirdi. Çıkışlar açıkken süreç öldürülünce kart `HEARTBEAT_TIMEOUT` ile güvenli duruma geçti. CRC/çerçeve
    hatası 0. Kullanıcı akışı elle de yaptığını bildirdi. Bağlıyken UART çeviricinin USB'si
    çekilince arayüz kopmayı bildirdi ve heartbeat'i kesildi gösterdi

**Faz 1 sonu = MVP:** F407 tek başına, 0–3.3 V seviyesinde, uçtan uca çalışan HIL.

### Faz 2 — ECU'ya hazırlık

#### M7 — Haberleşme kanalları (UART, CAN)
- [ ] `uart` kanalı: zaman damgalı TX/RX tamponları, firmware tarafında istek-yanıt süresi ölçümü. TX komutu `op_id` taşır, yeniden denemede ECU'ya ikinci kez gönderilmez (PROTOCOL.md bölüm 5)
- [ ] ECU ile UART istek-yanıt (handshake) testi: timeout, bozuk/eşleşmeyen yanıt ayrımı, yanıt süresi istatistiği
- [ ] `can` kanalı (bxCAN + transceiver, ör. SN65HVD230): gönder, filtreli al, zaman damgası. ECU'ya giden bu kanal, CAN host bağlantısıyla (K12) aynı çevre birimini ve bus'ı paylaşmaz
- [ ] Host: `python-can` uyumlu arayüz değerlendirmesi

> Not: ECU ile UART handshake erken gerekiyorsa M7'nin UART kısmı M2'den sonraya çekilebilir.

#### M8 — I/O koşullandırma kartı (donanım)
- [ ] Gereksinim listesi: kanal sayıları, seviye (0–5 V analog, 12 V dijital), ECU çıkış yükleri, koruma
- [ ] Aktüatör akımı ölçümü: ECU çıkışı gerçek veya eşdeğer bir yükü sürerken akım (şönt + yükselteç → ADC). PWM doğru olsa bile kopuk/kısa yükü ve yanlış akımı yalnız bu gösterir. Akım aralığı, bant genişliği ve PWM'e senkron örnekleme gereksinimleri burada belirlenir
- [ ] Harici çok kanallı SPI DAC + opamp (ör. AD5676 / DAC8568), 12 V dijital giriş sürücüleri, ECU çıkışları için yük + bölücü + ölçüm
- [ ] Firmware: `spi_dac_out` kanal tipi. `hardware/minihil_io_rev1.yaml`
- [ ] Kalibrasyon: kanal başına kazanç/offset, host'ta saklanır

#### M9 — Kapalı döngü ve motorlar
- [ ] `crank_gen`: timer + DMA ile diş deseni (ör. 60-2), rpm rampası, kam sinyali
- [ ] Krank açısına senkron yakalama (ECU enjektör/ateşleme çıkışları)
- [ ] Host tarafında yavaş kapalı döngü (10–100 Hz) basit plant modelleri (ör. sıcaklık)

### Faz 3 — Taşınabilirlik

#### M10 — İkinci kart desteği
- [ ] Aday: Nucleo-G474RE veya Nucleo-H743ZI
- [ ] Yeni `backend/` + `boards/` + `hardware/` dosyası. `channels/`, `protocol/`, host ve testler **değişmeden** kalmalı
- [ ] Loopback test seti ikinci kartta PASS
- [ ] Kartın host bağlantısı (K11/K12): UART varsa o kartın `host_uart` implementasyonu. DMA yoksa RX kesmeyle halka tampona yazar (`rx_ring` aynen kullanılır), TX kesmeyle veya bayt bayt gönderilir. Baud kartın `board.h` dosyasında, MCU'nun kaldırabileceği değere göre seçilir

**CAN host bağlantısı (K12).** CAN ile haberleşmesi gereken ilk kart gelince yapılır. O kart M10'dan önce gelirse bu bölüm öne çekilir.
- [ ] Firmware: `packet_link` arayüzü. Bugünkü COBS + `host_transport` yolu `StreamLink` olur, `host_link` yalnız paketlerle çalışır
- [ ] Firmware: ISO-TP (ISO 15765-2) ile `IsoTpLink`. Tekli/ilk/ardışık çerçeve ve akış kontrolü. İstek/yanıt CAN ID'leri ve bitrate kartın `board.h` dosyasında
- [ ] Host: `Device(link)` ayrımı. `SerialLink` (pyserial + COBS) ve `CanIsoTpLink` (`python-can` + `can-isotp`). `hilctl --link serial|can` ve CAN arayüz/kanal/ID seçenekleri
- [ ] `PROTOCOL.md`: transport bölümüne CAN/ISO-TP eşlemesi (ID'ler, padding, akış kontrolü parametreleri)

Kabul:
- [U] ISO-TP segmentasyon ve birleştirme: 0, 7, 8, 62, 263 bayt paketler. Kayıp veya sıra dışı ardışık çerçeve sonrası toparlanma
- [U] Aynı komut testleri `StreamLink` ve `IsoTpLink` üzerinde değişmeden geçer
- [H] CAN üzerinden 10.000 `PING`: kayıp 0, gecikme istatistiği raporlanır

Kabul: Taşınabilir katmanlarda değişiklik gerekmediği diff ile gösterilir. İstisna: `packet_link` refactor'ı (K12) tek seferlik ve ayrı commit'tir. Komutlar ve paket kodu bu refactor'da da değişmez.

## 6. Riskler ve açık konular

| Konu | Not |
|---|---|
| Discovery üzerindeki kart içi bileşenler | PA4 (audio codec I2S WS), PA5–7 (ivmeölçer SPI), PB6/PB9 (codec I2C), PD12–15 (LED'ler) vb. `hardware/stm32f407_disco.yaml`'da işaretlendi (17.12.2026). Açık konu: PE0/PE1 ivmeölçerin push-pull kesme çıkışları, firmware bunları reddetmiyor, yalnız host `avoid` ile uyarıyor. PA2/PA3 (USART2) host bağlantısına ayrılmıştır. |
| ADC doğruluğu | Discovery'de VREF+ = VDDA = VDD ≈ 3.0 V: LD3985M33R (3.3 V) + BAT60J Schottky diyot, yüke göre biraz değişir (MB997 şeması). Loopback kabulü oransal yapılır (DAC ve ADC aynı VREF+). Mutlak doğruluk için VREFINT ile kalibrasyon gerekebilir (M2'de değerlendirilir). |
| Host bağlantısı hızı | UART 921600 baud ≈ 90 KB/s; en büyük çerçeve (266 B) ≈ 2.9 ms. Komut/yanıt için yeterli, ileride ADC akışı (streaming) için sınır olabilir: o zaman daha yüksek baud (F4'te APB2 üzerindeki USART ile birkaç Mbaud) veya USB build değerlendirilir. µs hassasiyetli işler her durumda firmware'de koşar (K2). F407'de APB1 42 MHz ile 921600 baud'un hatası ≈ %0.9 (tolerans içinde). |
| Discovery'de host UART bağlantısı | ST-LINK/V2-A VCP'si STM32F407'nin hiçbir USART'ına bağlı değil (UM1472 7.3.3, 17.12.2026 doğrulandı). COM3'te yanıt alınamamasının nedeni bu. Seçenekler: VCP'yi (U2 pin 12/13) PA2/PA3'e uçan kabloyla bağlamak ya da, varsayılan çözüm olarak, harici 3.3 V USB-UART çevirici (çevirici TX → PA3, RX → PA2, GND). 5 V TTL çevirici kullanılmamalı. Çözüldü (19.12.2026): harici çevirici ile 921600 baud'da hatasız çalışıyor (M1). |
| Sinyal seviyeleri | 0–3.3 V ECU için yetersiz. M8'e kadar yalnız loopback ve 3.3 V uyumlu hedeflerle test. |
| Protokol evrimi | Başlıkta sürüm alanı var. Host, uyumsuz firmware sürümünü bağlantıda reddeder. |
| CAN host bağlantısı (K12) | Host trafiği asla test edilen ECU'nun CAN bus'ına konmaz: bus yükünü ve ECU davranışını değiştirir, ID'ler çakışabilir. Ayrı CAN çevre birimi (F407'de CAN1/CAN2) ve ayrı bus gerekir. Kartta transceiver, PC'de USB-CAN adaptörü (PCAN, Kvaser, CANable vb.) gerekir. 1 Mbit/s klasik CAN + ISO-TP ile pratikte ≈ 40–60 KB/s, komut/yanıt için yeterli. Bağlantı kopması heartbeat (K9) ile yakalanır. |

## 7. Sıradaki adım

M1 tamamlandı: protokol v1 kesinleşti (16.12.2026), donanım kabulü USB CDC (16.12.2026) ve
UART (19.12.2026, 3.3 V USB-UART çevirici, PA2/PA3, 921600 baud) üzerinden geçti.

M2 tamamlandı: kanal modeli ve GPIO/DAC/ADC kanalları unit testlerden geçiyor, jumper'lı loopback
kabulü kartta USB CDC üzerinden geçti (22.12.2026).

M3 tamamlandı: PWM üretimi ve frekans ölçümü unit testlerden geçiyor, PWM→capture kabulü kartta USB
CDC üzerinden geçti (22.12.2026).

M4 tamamlandı: YAML şemaları, validator, ölçekleme ve `minihil apply` unit testlerden geçiyor. Loopback
profili kartta UART üzerinden uygulandı ve birebir geri okundu (23.12.2026).

M5 tamamlandı: test formatı, runner ve HTML/JUnit raporları unit testlerden geçiyor. Loopback test seti
kartta UART üzerinden koştu, 4 test geçti ve kasıtlı hatalı test FAIL olarak raporlandı (23.12.2026).

M6 tamamlandı: PySide6 masaüstü GUI v1. Bağlantı, Profil, Canlı kanallar ve Testler ekranları unit
testlerden geçiyor, profilden rapora kadar bütün akış gerçek kartta arayüzden yapıldı (26.12.2026).
Faz 1 (MVP) bitti. Sırada Faz 2 var: M7 (UART ve CAN kanalları) veya M8 (I/O koşullandırma kartı).

PL2303HXA UART çevirici 22.12.2026'da USB'de tanınmıyordu, 23.12.2026'da yeniden COM7 olarak görünüyor.
M4 ve M5 kabulleri onunla hatasız yapıldı. Arıza tekrarlarsa USB build (`f407-usb-debug`, CN5) kullanılır.
