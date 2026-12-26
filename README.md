# minihil

Masaüstünden yapılandırılan, STM32 tabanlı mini Hardware-in-the-Loop (HIL) test
platformu. İlk hedef kart STM32F407 Discovery'dir, mimari başka kartlara
taşınabilecek şekilde tasarlanmıştır.

- Karta **tek bir genel firmware** yüklenir. Kanal yapılandırması (ECU profili)
  host bağlantısı üzerinden çalışma anında gönderilir. Varsayılan bağlantı **UART**'tır
  (her kartta bulunur). USB device'ı olan kartlarda USB CDC seçeneği de vardır.
- Test case'leri host'ta (Python) koşar ve PASS/FAIL raporu üretir.

Mimari, kararlar ve milestone'lar için: [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)

## Durum

**M6: Masaüstü GUI, Faz 1 (MVP) tamamlandı.** Profil hazırlama, karta gönderme, elle sürme, test koşturma ve rapor masaüstü uygulamasından yapılır. Testler YAML ile yazılır, `minihil run` ile kartta koşar ve HTML + JUnit raporu üretir. ECU profilleri de YAML ile yazılır, `minihil check` ile kartsız doğrulanır, `minihil apply` ile karta gönderilip geri okunur. Firmware UART (veya isteğe bağlı USB CDC) üzerinden protokol v1 komutlarını ve çalışma anında yapılandırılan `gpio_out`, `gpio_in`, `dac_out`, `adc_in`, `pwm_out`, `freq_in` kanallarını destekliyor. Heartbeat watchdog'u ve güvenli durum var. PC tarafında `hilctl ping | info | heartbeat | safe | configure | set | pwm | read | enable` var. M1 kabulü kartta UART ve USB CDC ile, M2 loopback kabulü ([docs/LOOPBACK.md](docs/LOOPBACK.md)) USB CDC ile geçti. M3 PWM → frekans loopback kabulü de USB CDC ile, M4, M5 ve M6 kabulleri UART ile geçti.

## Dizin yapısı

```
firmware/
  boards/stm32f407_disco/   clock, board init, startup, linker script
  platform/stm32f4/         host transport'ları: UART + DMA (host_uart), USB CDC (host_usb, hil_usb_cdc, ST USB glue)
  src/app/                  uygulama (main), protokol uç noktası (host_link), host_transport.h arayüzü
  src/protocol/             COBS, CRC-16, çerçeve ve paket kodu
  src/util/                 taşınabilir yardımcılar (rx_ring)
  vendor/                   CMSIS, STM32F4 HAL/LL v1.8.5, ST USB Device lib
  tests/                    host unit testleri (mock'larla)
host/minihil/               Python paketi: hilctl (ham kanallar), minihil (ECU profilleri, testler), runner, report, config/ (şema, validator, ölçekleme)
host/minihil_gui/           masaüstü uygulaması (PySide6): seri port worker'ı ve ekranlar
host/tools/                 PC tarafı doğrulama araçları
hardware/                   HIL donanım tanımları (YAML): pinler, yetenekler, kart üstü bağlantılar
profiles/                   ECU profilleri (YAML): ECU sinyali → HIL pini, ön devre, birim dönüşümü
testcases/                  test case'leri (YAML): adımlar ve beklenen değerler
docs/                       plan ve tasarım dokümanları
```

## Gereksinimler

| Araç | Not |
|---|---|
| CMake ≥ 3.25, Ninja | |
| arm-none-eabi-gcc | PATH'te, `ARM_TOOLCHAIN_DIR` ile verilmiş ya da STM32Cube VS Code bundle'ında (otomatik bulunur) |
| STM32_Programmer_CLI | Flash için. STM32Cube bundle'ında veya CubeProgrammer kurulumunda otomatik aranır |
| Host gcc (C11) | Unit testler için, ör. `winget install BrechtSanders.WinLibs.POSIX.UCRT` |
| Python 3.11+ | `pip install -r host/tools/requirements.txt` |

## Firmware

```powershell
cd firmware
cmake --preset f407-debug                         # veya f407-release
cmake --build --preset f407-debug                 # build/f407-debug/minihil.{elf,hex,bin,map}
cmake --build --preset f407-debug --target flash  # ST-LINK (CN1) ile yükle
```

Host bağlantısı `MINIHIL_HOST_LINK` ile seçilir: `uart` (varsayılan, `f407-debug`/`f407-release`)
veya `usb` (`f407-usb-debug` preset'i, CN5 üzerinden USB CDC).

Host unit testleri:

```powershell
cd firmware
cmake --preset host-tests
cmake --build --preset host-tests
ctest --preset host-tests
```

VS Code'da aynı adımlar `Tasks: Run Task` altında hazır. Debug için
"Debug firmware (ST-LINK, f407-debug)" yapılandırmasını kullan (Cortex-Debug eklentisi gerekir,
araçlar STM32Cube bundle'larından alınır).

ST-LINK GDB server 7.x eski ST-LINK firmware'ini kabul etmez ("ST-LINK firmware upgrade
required"). Bu durumda ST-LINK firmware'ini `stlink-upgrader` ile güncelle (V2J45M31 ile doğrulandı).

## Host protokolü

PC paketini kurmak ve kartsız host testlerini çalıştırmak için:

```powershell
python -m pip install ./host
python -m unittest discover -s host/tests -v
```

Masaüstü uygulaması için PySide6 ve pyqtgraph da gerekir. GUI testleri bunlar kurulu değilse atlanır:

```powershell
python -m pip install "./host[gui]"
minihil-gui          # gerçek kartla
minihil-gui --demo   # kartsız: loopback kabloları takılı simüle kart, gerçek portlara dokunmaz
```

Uygulama yalnız cevap veren miniHIL kartlarını listeler. Bunun için açılışta ve yeni bir USB seri port
takılınca bütün USB seri portlarına kısa bir `GET_INFO` gönderir. **Profil** ekranında ECU profili YAML
yazmadan hazırlanır: sinyal eklenir, pini yalnız uygun pinlerden seçilir, hata ve uyarılar yazarken görünür
ve hatasız profil karta gönderilir. **Canlı kanallar** ekranında bir ECU
profili yüklenir, çıkışlar açılıp elle sürülür ve girişler grafikle izlenir. **Testler** ekranında bir
klasördeki testler YAML yazmadan düzenlenir (sinyali listeden adımların arasına sürükleme, sıralama,
beklentiyi `1.0 ± 0.03` veya `> 2.5` gibi yazma),
seçilenler koşulur, adımlar canlı izlenir ve rapor (`reports/`) açılır.

| Komut | Ne yapar |
|---|---|
| `hilctl ping COM5` | Protokol bağlantısını doğrular |
| `hilctl info COM5` | Kart, firmware ve protokol sürümünü, MCU UID'sini gösterir |
| `hilctl heartbeat COM5` | Ctrl+C'ye kadar 250 ms'de bir HEARTBEAT gönderir, çalışma süresini, güvenli durumu ve hat hatalarını yazar. Durunca kart `--timeout-ms` (varsayılan 1000) sonra güvenli duruma geçer. `--timeout-ms 0` watchdog'u kapatıp yalnız durum okur |
| `hilctl safe COM5` | Tüm çıkışları hemen güvenli duruma alır (`RESET_TO_SAFE`) |
| `minihil check profiles/loopback.yaml` | Profili kartsız doğrular, bütün hata ve uyarıları listeler |
| `minihil apply profiles/loopback.yaml COM5` | Profili doğrular, karta gönderir, geri okuyup karşılaştırır. Çıkışlar `hilctl enable`'a kadar pasif kalır |
| `minihil run testcases/loopback COM5` | Bir test dosyasını veya klasördeki bütün testleri koşar, raporu `reports/` altına yazar. Çıkış kodu: 0 hepsi geçti, 1 FAIL var, 2 kart hatası veya geçersiz dosya |

Örnek test adımları (tam örnek: [testcases/loopback/smoke.yaml](testcases/loopback/smoke.yaml)):

```yaml
steps:
  - set: {DAC1_OUT: 1.5}
  - wait: 10 ms
  - expect: {DAC1_SENSE: {value: 1.5, tolerance: 0.03}}
```

`testcases/loopback/intentional_fail.yaml` bilerek başarısız olur, bu yüzden loopback klasörünün
beklenen sonucu 4 PASS ve 1 FAIL'dir.

Varsayılan baud 921600'dür (`--baud` ile değiştirilir, firmware'deki `BOARD_HOST_UART_BAUD`
ile aynı olmalı). USB CDC build'inde baud değeri önemsizdir.

## Donanımda doğrulama (UART)

STM32F407 Discovery'de host bağlantısı USART2'dir. **3.3 V** seviyeli bir USB-UART
çevirici kullan (5 V TTL çevirici kullanma):

| Çevirici | Discovery |
|---|---|
| TX | PA3 (USART2 RX) |
| RX | PA2 (USART2 TX) |
| GND | GND |

1. Firmware'i CN1 (ST-LINK) üzerinden yükle (`f407-debug`).
2. Çeviriciyi bağla, COM portunu bul ve `PING` gönder:

```powershell
python -m serial.tools.list_ports
hilctl ping COM5
```

`PING OK (2 bytes)` görülmeli.

| LED | Anlamı |
|---|---|
| Yeşil (LD4) | Firmware çalışıyor (yanıp söner) |
| Mavi (LD6) | Yanıtlanan her istekte durum değiştirir |
| Turuncu (LD3) | Çıkışlar güvenli durumda. Açılışta yanar; M2'deki kanal komutlarıyla söner |
| Kırmızı (LD5) | Host bağlantısında DMA/USB hatası veya firmware fatal hataya düştü |

Heartbeat zaman aşımını denemek için `hilctl heartbeat COM5` çalıştır, süreci Ctrl+C ile
durdur ya da öldür, sonra `hilctl heartbeat COM5 --timeout-ms 0 --count 1` ile durumu oku:
`safe_state HEARTBEAT_TIMEOUT` görülmeli.

USB CDC build'i (`f407-usb-debug`) ile PC **CN5**'e (USB OTG FS, micro-USB) bağlanır.
