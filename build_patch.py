import os
import subprocess
import struct

# Настройки файлов
ORIGINAL_GCD = "nuvi2x5W_GCDFile__780.gcd"  # Твой оригинальный GCD
FW_BIN = "fw_all.bin"  # Распакованный бинарник Region 14
PATCH_S = "patch.s"
OUTPUT_GCD = "gupdate.gcd"

print("[*] 1. Компиляция ассемблерного патча...")
subprocess.run(
    ["arm-none-eabi-gcc", "-mcpu=arm926ej-s", "-c", PATCH_S, "-o", "patch.o"],
    check=True,
)
subprocess.run(
    [
        "arm-none-eabi-ld",
        "-Ttext",
        "0x00800000",
        "patch.o",
        "-o",
        "patch.elf",
    ],  # Временный базовый адрес
    check=True,
)
subprocess.run(
    ["arm-none-eabi-objcopy", "-O", "binary", "patch.elf", "patch_raw.bin"],
    check=True,
)

with open(FW_BIN, "rb") as f:
    fw_data = bytearray(f.read())

with open("patch_raw.bin", "rb") as f:
    patch_data = f.read()

print(f"[*] Размер fw_all.bin: {len(fw_data)} байт")
print(f"[*] Размер скомпилированного патча: {len(patch_data)} байт")

# Находим свободное место в конце файла (забитое нулями 0xFF или 0x00)
# Ищем блок нулей достаточного размера
patch_offset = len(fw_data) - len(patch_data) - 0x1000
# Выравниваем по 4 байтам
patch_offset = patch_offset & ~3

print(f"[*] Встраиваем патч внутрь fw_all.bin по смещению: {hex(patch_offset)}")

# Вшиваем наш патч в тело прошивки
fw_data[patch_offset : patch_offset + len(patch_data)] = patch_data

# ЗАПЛАТКА НА СТАРТЕ: Находим самое начало файла (Reset Handler)
# и перенаправляем его прыгать на наш патч (инструкция B <offset>)
# В ARM смещение вычисляется как: ((target - (PC + 8)) >> 2) & 0x00FFFFFF
target_pc = patch_offset
current_pc = 0x00000000  # Начало прошивки
branch_offset = ((target_pc - (current_pc + 8)) >> 2) & 0x00FFFFFF
branch_instruction = 0xEA000000 | branch_offset  # Опкод безусловного прыжка B

# Записываем прыжок в самый первый вектор сброса (смещение 0x00)
struct.pack_into("<I", fw_data, 0, branch_instruction)

# Сохраняем пропатченный fw_all.bin
with open("fw_all_patched.bin", "wb") as f:
    f.write(fw_data)
print("[+] fw_all.bin успешно пропатчен!")

print("[*] 2. Переупаковка в финальный gupdate.gcd...")

# Читаем оригинальный GCD и заменяем чанки 0x02BD на пропатченные
with open(ORIGINAL_GCD, "rb") as f:
    orig_gcd = f.read()

out_gcd = bytearray()
running_checksum = 0


def write_gcd_bytes(b_data):
    global running_checksum
    out_gcd.extend(b_data)
    for b in b_data:
        running_checksum = (running_checksum + b) & 0xFF


write_gcd_bytes(orig_gcd[:8])

offset = 8
fw_offset = 0

while offset < len(orig_gcd):
    if offset + 4 > len(orig_gcd):
        break
    rec_id, rec_len = struct.unpack("<HH", orig_gcd[offset : offset + 4])
    orig_payload = orig_gcd[offset + 4 : offset + 4 + rec_len]

    if rec_id == 0x02BD:  # Чанк прошивки Region 14
        new_chunk = fw_data[fw_offset : fw_offset + rec_len]
        fw_offset += len(new_chunk)
        write_gcd_bytes(struct.pack("<HH", rec_id, len(new_chunk)))
        write_gcd_bytes(new_chunk)
    elif rec_id == 0x0001 and rec_len == 1:  # Чекпоинт чексуммы
        write_gcd_bytes(struct.pack("<HH", rec_id, rec_len))
        balance_byte = (-running_checksum) & 0xFF
        write_gcd_bytes(bytes([balance_byte]))
    elif rec_id == 0xFFFF:
        write_gcd_bytes(struct.pack("<HH", rec_id, rec_len))
        write_gcd_bytes(orig_payload)
        break
    else:
        write_gcd_bytes(struct.pack("<HH", rec_id, rec_len))
        write_gcd_bytes(orig_payload)

    offset += 4 + rec_len

with open(OUTPUT_GCD, "wb") as f:
    f.write(out_gcd)

print(f"[+] Готово! Создан файл '{OUTPUT_GCD}'.")
print("[+] Закидывай его на навигатор и проверяй экран!")