import struct

with open("038201000610.rgn", "rb") as f:
    data = f.read()

print(f"Размер всего файла: {len(data)} байт (~{round(len(data)/1024/1024, 2)} МБ)")

# Ищем маркер: буква 'R' + ID секции 14 (0x000E)
marker = b"R\x0e\x00"
pos = data.find(marker)

if pos != -1:
    print(f"[+] БИНГО! Region 14 найден по смещению: {hex(pos)}")

    # Читаем параметры секции:
    load_addr = struct.unpack("<I", data[pos + 3 : pos + 7])[0]
    data_size = struct.unpack("<I", data[pos + 7 : pos + 11])[0]

    print(f"Адрес загрузки: {hex(load_addr)}")
    print(
        f"Размер прошивки: {data_size} байт ({round(data_size/1024/1024, 2)} МБ)"
    )

    # Забираем чистый бинарник системы:
    payload = data[pos + 11 : pos + 11 + data_size]

    with open("region_14.bin", "wb") as out:
        out.write(payload)

    print("-> Файл region_14.bin УСПЕШНО сохранен на диск!")
else:
    print("[-] Маркер не найден, покажи смещение вручную.")