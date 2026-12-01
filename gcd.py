import os
import struct

FILENAME = "nuvi2x5W_GCDFile__760.gcd"  # укажите имя вашего GCD файла

with open(FILENAME, "rb") as f:
    data = f.read()

# 1. Проверяем сигнатуру заголовка
magic = data[:6]
if magic != b"GARMIN":
    print("[-] Ошибка: Это не валидный GCD файл (нет сигнатуры GARMIN)!")
    exit(1)

version = struct.unpack("<H", data[6:8])[0]
print(f"[+] Найден Garmin GCD контейнер (версия {version / 100:.2f})")
print(f"[+] Общий размер: {len(data)} байт\n" + "=" * 55)

# Словари для склейки кусков прошивки
collected_streams = {}
offset = 8
record_count = 0
running_checksum = sum(data[:8]) & 0xFF

while offset < len(data):
    if offset + 4 > len(data):
        break

    rec_id, rec_len = struct.unpack("<HH", data[offset : offset + 4])
    payload = data[offset + 4 : offset + 4 + rec_len]

    # Подсчет контрольной суммы (сложение по модулю 256)
    for b in data[offset : offset + 4 + rec_len]:
        running_checksum = (running_checksum + b) & 0xFF

    # Обработка типов записей:
    if rec_id == 0x0001:  # CheckPoint
        if rec_len == 1:
            status = "OK (0x00)" if running_checksum == 0 else "MISMATCH"
            print(
                f"[CHECKPOINT] Смещение {hex(offset)} | Чексумма: {status} (байт: {hex(payload[0])})"
            )

    elif rec_id == 0x0005:  # Copyright
        text = payload.decode("ascii", errors="ignore").strip()
        print(f"[COPYRIGHT] {text}")

    elif rec_id == 0x0008:  # boot.bin (Region 12)
        collected_streams.setdefault("boot.bin", bytearray()).extend(payload)

    elif rec_id == 0x02BD:  # fw_all.bin (Region 14 - ядро системы!)
        collected_streams.setdefault("fw_all.bin", bytearray()).extend(payload)

    elif (rec_id & 0xFF00) == 0x0500:  # Блоки вида 0x05xx
        region_num = rec_id & 0x00FF
        name = f"region_{region_num}.bin"
        collected_streams.setdefault(name, bytearray()).extend(payload)

    elif rec_id == 0xFFFF:  # Конец файла
        print(f"[END] Достигнут маркер конца файла на смещении {hex(offset)}")
        break

    offset += 4 + rec_len
    record_count += 1

print("=" * 55)
print(f"[+] Обработано записей: {record_count}")

# Сохраняем склеенные бинарники на диск
for name, stream_bytes in collected_streams.items():
    size_mb = len(stream_bytes) / 1024 / 1024
    with open(name, "wb") as out:
        out.write(stream_bytes)
    print(f"[+] УСПЕШНО СОБРАН: {name} (Размер: {size_mb:.2f} МБ)")

if "fw_all.bin" in collected_streams:
    print(
        "\n>>> fw_all.bin (Region 14) готов к загрузке в Ghidra! (ARM:LE:32:v5te, Base: 0x00000000)"
    )