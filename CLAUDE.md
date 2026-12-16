# CLAUDE.md

STM32 tabanlı mini HIL (Hardware-in-the-Loop) test platformu. İlk hedef kart
STM32F407 Discovery, ileride başka kartlar da desteklenecek.

## Önce oku

- **[docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) tek geçerli kaynaktır:** kararlar (K1–K10), mimari ve milestone'lar (M0–M10).
  Bir milestone tamamlandığında oradaki checkbox'ları ve kabul kriterlerini güncelle.
- Mevcut durum ve sıradaki iş: planın M0/M1 bölümleri ve "Sıradaki adım".

## Temel kararlar (özet)

- Tek genel firmware. ECU profili (kanal yapılandırması) host bağlantısı üzerinden **çalışma anında** gönderilir. Profil başına kod üretip derleme yok.
- Host bağlantısı varsayılan olarak **UART** (K11): her kartta erişilebilir. Protokol `host_transport.h` üzerinden transport'tan bağımsız. USB CDC, USB device'ı olan kartlarda derleme seçeneği (`MINIHIL_HOST_LINK=usb`). Hedef mimari (K12): soyutlama paket seviyesinde, akış transport'ları COBS, CAN ISO-TP kullanır. Kodu CAN'li ilk kartla yazılır.
- Test yürütme host'ta (Python). Firmware uyaran üretir ve ölçer. Zaman kritik işler (ör. krank simülasyonu) firmware'de kanal tipi veya motor olarak koşar.
- Bare-metal, RTOS yok. Çevre birimleri çalışma anında **STM32 LL** ile kurulur. ST USB Device lib yalnız USB host bağlantısı seçeneği için korunur. Zephyr ve CubeMX kullanılmaz.
- Protokol: COBS + CRC-16, ikili ve sürümlü (M1'de `docs/PROTOCOL.md`).
- Yapılandırma katmanları: `hardware/` → `profiles/` → `testcases/` (YAML). Testler STM32 pin isimlerini değil, yalnız ECU sinyal isimlerini kullanır.
- Host: Python, `minihil` paketi + PySide6 masaüstü GUI.

## Build ve test

```powershell
cd firmware
cmake --preset f407-debug ; cmake --build --preset f407-debug     # firmware
cmake --build --preset f407-debug --target flash                   # ST-LINK ile yükle
cmake --preset f407-usb-debug ; cmake --build --preset f407-usb-debug  # USB CDC host bağlantılı build
cmake --preset host-tests ; cmake --build --preset host-tests ; ctest --preset host-tests
```

- Cross derleyici: STM32Cube bundle'ındaki arm-none-eabi-gcc otomatik bulunur ([firmware/cmake/arm-none-eabi.cmake](firmware/cmake/arm-none-eabi.cmake)).
- Host gcc: WinLibs (winget). Eski açılmış shell'lerde PATH'te görünmeyebilir.
- Donanım doğrulaması: `hilctl ping COMx` (3.3 V USB-UART çevirici PA2/PA3'e bağlı, 921600 baud).

## Kod kuralları

- Kendi kodumuz `-Wall -Wextra -Werror` ile uyarısız derlenmeli. `vendor/` dosyalarına dokunma, vendor header'ları SYSTEM include olarak kalır.
- Taşınabilir kod (`src/`, ileride `protocol/`, `channels/`) HAL/LL çağırmaz. Donanım erişimi `boards/`, `platform/` ve ileride `backend/` katmanlarında kalır.
- Kaynak dosyalar LF satır sonlu ve UTF-8.
- Doğrulama seviyelerini ayrı raporla: [U] unit, [B] build, [H] donanım. Donanımda test edilmemiş bir şeyi "çalışıyor" diye raporlama.

## Çalışma şekli

- Kullanıcıyla Türkçe konuş. Kod, yorumlar ve commit mesajları İngilizce.
- Milestone milestone ilerle. Büyük kararlarda önce tartış, sonra planı güncelle.
- Commit kullanıcı isteyince atılır. **GitHub'a push için açık onay al.** Remote: `origin` → github.com/EmreBoztepe/minihil
