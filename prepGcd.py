import struct

ORIGINAL_GCD = "nuvi2x5W_GCDFile__780.gcd"
MODIFIED_FW = "fw_all.bin"  # твой измененный бинарник
OUTPUT_GCD = "gupdate.gcd"  # файл, который пойдет в навигатор

# 1. Читаем исходники
with open(ORIGINAL_GCD, "rb") as f:
    orig_data = f.read()

with open(MODIFIED_FW, "rb") as f:
    new_fw = f.read()

print(f"[+] Размер оригинального GCD: {len(orig_data)} байт")
print(f"[+] Размер нового fw_all.bin: {len(new_fw)} байт")

out = bytearray()
running_checksum = 0


def write_bytes(b_data):
    """Записывает байты в выходной буфер и обновляет контрольную сумму"""
    global running_checksum
    out.extend(b_data)
    for b in b_data:
        running_checksum = (running_checksum + b) & 0xFF


# 2. Переносим заголовок файла (GARMIN + версия = 8 байт)
write_bytes(orig_data[:8])

offset = 8
fw_offset = 0
repacked_chunks = 0
checkpoints_fixed = 0

# 3. Идем по записям оригинального файла
while offset < len(orig_data):
    if offset + 4 > len(orig_data):
        break

    rec_id, rec_len = struct.unpack("<HH", orig_data[offset : offset + 4])
    orig_payload = orig_data[offset + 4 : offset + 4 + rec_len]

    # СЛУЧАЙ А: Это блок прошивки fw_all (0x02BD)
    if rec_id == 0x02BD:
        # Берем порцию данных того же размера из нашего нового бинарника
        new_chunk = new_fw[fw_offset : fw_offset + rec_len]
        fw_offset += len(new_chunk)

        # Записываем заголовок записи (4 байта) и новые данные
        rec_header = struct.pack("<HH", rec_id, len(new_chunk))
        write_bytes(rec_header)
        write_bytes(new_chunk)
        repacked_chunks += 1

    # СЛУЧАЙ Б: Это контрольная точка (CheckPoint / 0x0001)
    elif rec_id == 0x0001 and rec_len == 1:
        # Сначала записываем 4 байта заголовка чекпоинта
        rec_header = struct.pack("<HH", rec_id, rec_len)
        write_bytes(rec_header)

        # Вычисляем балансирующий байт, чтобы running_checksum стала 0x00
        balance_byte = (-running_checksum) & 0xFF

        # Записываем этот байт
        write_bytes(bytes([balance_byte]))
        checkpoints_fixed += 1
        print(
            f"[+] Чекпоинт #{checkpoints_fixed} исправлен (новый байт: {hex(balance_byte)})"
        )

    # СЛУЧАЙ В: Конец файла (0xFFFF)
    elif rec_id == 0xFFFF:
        rec_header = struct.pack("<HH", rec_id, rec_len)
        write_bytes(rec_header)
        write_bytes(orig_payload)
        break

    # СЛУЧАЙ Г: Все остальные записи (копирайты, загрузчик boot.bin и т.д.)
    else:
        rec_header = struct.pack("<HH", rec_id, rec_len)
        write_bytes(rec_header)
        write_bytes(orig_payload)

    offset += 4 + rec_len

# 4. Сохраняем готовый файл
with open(OUTPUT_GCD, "wb") as f:
    f.write(out)

print("=" * 50)
print(f"[+] Успешно упаковано {repacked_chunks} блоков прошивки.")
print(f"[+] Всего чекпоинтов обновлено: {checkpoints_fixed}")
print(f"[+] Итоговый файл '{OUTPUT_GCD}' готов к установке на прибор!")