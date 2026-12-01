import struct, os

# Находим boot.bin или читаем из текущей папки / decompiled_boot
# Поищем файл boot.bin на диске
boot_path = "boot.bin"
if not os.path.exists(boot_path):
    # Попробуем вытащить из .gcd заново или найти
    gcd_files = [f for f in os.listdir('.') if f.endswith('.gcd') and f != 'gupdate.gcd']
    if gcd_files:
        with open(gcd_files[0], "rb") as f:
            gcd = f.read()
        offset = 8
        while offset + 4 <= len(gcd):
            rec_id, rec_len = struct.unpack("<HH", gcd[offset:offset+4])
            if rec_id == 0x0008:
                boot_bin = gcd[offset+4 : offset+4+rec_len]
                with open("boot.bin", "wb") as bf:
                    bf.write(boot_bin)
                print("[+] boot.bin успешно извлечен из GCD радом со скриптом.")
                break
            offset += 4 + rec_len

if os.path.exists("boot.bin"):
    with open("boot.bin", "rb") as f:
        boot = f.read()
    
    # В Ghidra адрес функции FUN_0000b0fc примерно равен ее смещению в файле boot.bin.
    # Давайте поищем байты литералов DAT_0000b438 прямо в бинарнике boot.bin
    # Адрес 0x0000b438 в бинарнике:
    print("[*] Читаем таблицу b438 из boot.bin...")
    # Смещение 0xb438 в файле boot.bin (если базовый адрес 0)
    addr = 0xb438
    if addr + 16 <= len(boot):
        vals = struct.unpack("<IIII", boot[addr:addr+16])
        print(f"  Значения по адресу 0xb438: {[hex(v) for v in vals]} (десятичные: {vals})")
else:
    print("[-] Не удалось найти boot.bin для чтения литералов.")
