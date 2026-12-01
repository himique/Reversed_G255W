import struct

with open("038201000610.rgn", "rb") as f:
    magic = f.read(4)
    assert magic == b"KpGr", "Не RGN файл!"

    ver1 = struct.unpack("<H", f.read(2))[0]
    flags = struct.unpack("<I", f.read(4))[0]

    marker_d = f.read(1)
    ver2 = struct.unpack("<H", f.read(2))[0]

    desc_len = struct.unpack("<I", f.read(4))[0]
    description = f.read(desc_len)
    print(f"Описание: {description}")

    # Читаем блоки до конца файла:
    while True:
        # 1. Читаем 4 байта длины следующего блока:
        len_bytes = f.read(4)
        if len(len_bytes) < 4:
            print("Файл успешно прочитан до конца!")
            break
        record_len = struct.unpack("<I", len_bytes)[0]

        # 2. Читаем тип блока:
        record_type = f.read(1)

        if record_type == b"R":
            region_id = struct.unpack("<H", f.read(2))[0]
            load_addr = struct.unpack("<I", f.read(4))[0]
            data_size = struct.unpack("<I", f.read(4))[0]

            payload = f.read(data_size)
            checksum = f.read(1)

            filename = f"region_{region_id}.bin"
            with open(filename, "wb") as out:
                out.write(payload)

            print(
                f"-> УСПЕХ! Извлечен Region {region_id}: "
                f"Размер {data_size} байт ({round(data_size / 1024 / 1024, 2)} МБ)"
            )
        else:
            print(f"Пропущен вспомогательный блок типа: {record_type}")
            f.seek(record_len - 1, 1)  # Пропускаем блок