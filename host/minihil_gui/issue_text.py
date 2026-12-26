"""Turkish texts for what the checks of a profile report. The command line keeps the English ones."""

import re

from minihil.config import Issue

# What the board connects to a pin: beginning of the description in the hardware file, and its short name.
_PARTS = (("Audio codec", "ses çipine de"), ("Accelerometer", "ivmeölçere de"), ("Microphone", "mikrofona da"),
          ("B1 USER", "mavi kullanıcı düğmesine de"), ("USB power switch", "USB güç anahtarına da"),
          ("BOOT1", "BOOT1 seçimine de"), ("CN5", "USB konnektörüne de"), ("SWO", "ST-LINK'in SWO hattına da"))
_LOW_DRIVE = "Low-drive pin"
_TEXTS = tuple((re.compile(pattern), text) for pattern, text in (
    (r"(\S+) has no pin (\S+)", r"\1 kartında \2 pini yok"),
    (r"(\S+) is reserved by the firmware: .*", r"\1 firmware'in kendi kullandığı bir pin"),
    (r"(\S+) cannot be (\S+?)(?:; pins that can: (.*))?", None),
    (r"(\S+) is the host link in the (\S+) firmware build, .*",
     r"\1, \2 firmware'inde bilgisayar bağlantısıdır: o firmware bu profili reddeder"),
    (r"(\S+) is already used by (\S+)", r"\1 zaten \2 tarafından kullanılıyor"),
    (r"(\S+) needs (\S+), which (\S+) already uses", r"\1 için gereken \2 sayacını \3 kullanıyor"),
    (r"shares (\S+) with (\S+): .*", r"\2 ile aynı sayaçta (\1): ikisinin frekansı hep aynı olur"),
    (r"(\S+) Hz, but (\S+) runs the same timer (\S+) at (\S+) Hz",
     r"\1 Hz olamaz: aynı sayacı (\3) \2 \4 Hz'de çalıştırıyor"),
    (r"not used by any signal", "hiçbir sinyal kullanmıyor"),
    (r"front_ends has no '(.*)'", r"\1 adında bir ön devre yok"),
    (r"(\S+) needs a gain front end, (\S+) is not one", r"\2 bir anahtar, bu sinyal kazançlı bir ön devre ister"),
    (r"(\S+) needs a switch front end, (\S+) is not one", r"\2 bir kazanç devresi, bu sinyal anahtar ister"),
    (r"open or closed expected .*", "anahtarın arkasında başlangıç açık veya kapalı olmalı"),
    (r"low or high expected .*", "ön devresiz çıkışta başlangıç low veya high olmalı"),
    (r"the ADC saturates at (\S+) V", r"ADC en çok \1 V ölçebilir, noktalar bunun üstüne çıkıyor"),
    (r"the DAC reaches only 0\.\.(\S+) V at the ECU", r"DAC, ECU'da en çok 0 … \1 V verebilir"),
    (r"the DAC output is accurate only within (\S+)\.\.(\S+) V at the ECU",
     r"DAC çıkışı yalnız \1 … \2 V arasında doğrudur"),
    (r"the board generates (\S+)\.\.(\S+) Hz", r"kart yalnız \1 … \2 Hz üretebilir"),
    (r"(\S+) (\S+) = (\S+) (V|Hz) is outside the limits \((\S+)\.\.(\S+) \S+\)",
     r"\1 \2 = \3 \4, sınırların (\5 … \6 \4) dışında"),
    (r"(\S+) (V|Hz) is outside the limits \((\S+?)\.\.(\S+) (?:V|Hz)(?:, or 0 for no signal)?\)",
     r"\1 \2, sınırların (\3 … \4 \2) dışında"),
    (r"(\S+) is outside the points \((\S+)\.\.(\S+)\)", r"\1, dönüşüm noktalarının (\2 … \3) dışında"),
    (r"expected at least two points.*", "en az iki dönüşüm noktası gerekir"),
    (r"the first column must increase.*", "ilk sütundaki değerler yukarıdan aşağı artmalı"),
    (r"the second column must always.*", "ikinci sütun ya hep artmalı ya hep azalmalı"),
    (r"expected \[low, high\].*", "alt sınır üst sınırdan küçük olmalı"),
    (r"expected either gain or switch.*", "ya kazanç ya anahtar verilmeli"),
    (r"unit '(.*)' needs points to convert it to (\S+)", r"\1 birimi için dönüşüm noktaları eksik"),
    (r"points convert to (\S+): .*", r"dönüşüm noktaları var ama birim hâlâ \1"),
    (r"both in signals and unmapped: (.*)", r"hem sinyallerde hem bağlanmayan pinlerde: \1"),
    (r"Dictionary should have at least 1 item.*", "hiç sinyal yok, soldaki şeritten ekle"),
    (r"type is missing", "tip eksik"),
    (r"unknown type '(.*)', .*", r"\1 diye bir tip yok"),
    (r"cannot read: .*", "dosya okunamıyor"),
))
# Messages about one field of the file. They need its name, because the table cannot make most of these mistakes.
_FIELD_TEXTS = tuple((re.compile(pattern, re.DOTALL), text) for pattern, text in (
    (r"unknown key", "bilinmeyen alan"),
    (r"missing", "eksik"),
    (r"String should match pattern .*, got (.*)", r"\1 geçerli değil"),
    (r"Input should be greater than or equal to (\S+), got (.*)", r"\2 olamaz, en az \1 olmalı"),
    (r"Input should be less than or equal to (\S+), got (.*)", r"\2 olamaz, en çok \1 olmalı"),
    (r"Input should be greater than (\S+), got (.*)", r"\2 olamaz, \1'dan büyük olmalı"),
    (r"Input should be a valid (?:number|integer)\b.*, got (.*)", r"\1 bir sayı değil"),
    (r"Input should be a valid string, got (.*)", r"\1 bir metin değil, tırnak içinde yaz"),
    (r"Input should be ('.*'), got (.*)", r"\2 geçerli değil, şunlardan biri olmalı: \1"),
))
_KINDS = {"gpio_out": "dijital çıkış", "gpio_in": "dijital giriş", "dac_out": "analog çıkış",
          "adc_in": "analog giriş", "pwm_out": "PWM çıkışı", "freq_in": "frekans girişi"}


def issue_text(issue: Issue) -> str:
    """The message without its place. One that is not known here stays English."""
    message = issue.message
    if match := re.fullmatch(r"(?:avoid )?(\w+)(?: is shared on the board)?: (.*)", message, re.DOTALL):
        if match[1][0] == "P":
            text = f"{match[1]} {onboard_text(match[2])}"
            return f"{text}. Bu pin kullanılmamalı" if message.startswith("avoid") else text
    for pattern, text in _TEXTS:
        if match := pattern.fullmatch(message):
            if text is None:
                return f"{match[1]}, {_KINDS.get(match[2], match[2])} olamaz"
            return match.expand(text)
    where = issue.where.split(".")[2 if place(issue)[1] else 0:]
    field = ".".join(where).replace("[key]", "ad")
    text = next((match.expand(text) for pattern, text in _FIELD_TEXTS if (match := pattern.fullmatch(message))), message)
    return f"{field}: {text}" if field and field != "file" else text


def onboard_text(description: str) -> str:
    """What else is on a pin, for a sentence that begins with the pin."""
    if _LOW_DRIVE in description:
        return "zayıf bir pin: yavaş, akım veremez"
    part = next((text for start, text in _PARTS if description.startswith(start)), "başka bir parçaya da")
    return f"kartta {part} bağlı"


def place(issue: Issue) -> tuple[str, str]:
    """Section and name of the signal or front end that an issue is about, empty for the whole profile."""
    section, _, rest = issue.where.partition(".")
    return (section, rest.partition(".")[0]) if section in ("signals", "front_ends") and rest else ("", "")
