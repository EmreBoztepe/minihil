# minihil

Masaüstünden yapılandırılan, STM32 tabanlı mini Hardware-in-the-Loop (HIL) test
platformu. İlk hedef kart STM32F407 Discovery'dir, mimari başka kartlara
taşınabilecek şekilde tasarlanmıştır.

- Karta **tek bir genel firmware** yüklenir. Kanal yapılandırması (ECU profili)
  USB üzerinden çalışma anında gönderilir.
- Test case'leri host'ta (Python) koşar ve PASS/FAIL raporu üretir.

Mimari, kararlar ve milestone'lar için: [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)

## Durum

**M1: Protokol v1.** Firmware USB CDC üzerinden `PING` yanıtı üretiyor. PC tarafında `hilctl ping` var.

## Dizin yapısı

```
firmware/
  boards/stm32f407_disco/   clock, board init, startup, linker script
  platform/stm32f4/         USB CDC katmanı (hil_usb_cdc) ve ST USB glue
  src/app/                  uygulama (main)
  vendor/                   CMSIS, STM32F4 HAL/LL v1.8.5, ST USB Device lib
  tests/                    host unit testleri (mock'larla)
host/tools/                 PC tarafı doğrulama araçları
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

`hilctl ping COM5`, `PING` komutunu destekleyen firmware yüklendiğinde USB CDC
üzerinden protokol yanıtını doğrular.

## Donanımda doğrulama (USB CDC echo)

Bu M0 testi için `7a68dec` commit'inden derlenmiş ham echo firmware'ini kullan.

1. Firmware'i CN1 (ST-LINK) üzerinden yükle.
2. PC'yi **CN5** (USB OTG FS, micro-USB) konnektörüne bağla. Yeşil LED yanıp söner, mavi LED USB yapılandırılınca yanar.
3. Yeni COM portunu bul ve testi çalıştır:

```powershell
python -m serial.tools.list_ports
python host/tools/usb_cdc_echo_test.py COM5
```

Tüm boyutlar için `PASS` görülmeli. CN5'i çıkarıp takınca test tekrar geçmeli.
Kırmızı LED, USB katmanında bir hata olduğunu veya firmware'in fatal hataya düştüğünü gösterir.
