import struct

with open("038201000610.rgn", "rb") as f:
    magic = f.read(4)
    assert magic == b"KpGr", "Не RGN файл!"

    ver1 = struct.unpack("<H", f.read(2))[0]
    flags = struct.unpack("<I", f.read(4))[0]

    marker_d = f.read(1)
    assert marker_d == b"D", "Ожидался маркер 'D'"

    ver2 = struct.unpack("<H", f.read(2))[0]

    # Читаем длину строки описания (в нашем файле там 27 байт):
    desc_len = struct.unpack("<I", f.read(4))[0]

    # Пропускаем текст описания ровно той длины, которая указана:
    description = f.read(desc_len)
    print(f"Описание прошивки: {description}")

    # Читаем 4 байта размера блока:
    total_hdr_size = struct.unpack("<I", f.read(4))[0]

    # ВСЁ! Мы автоматически и без всяких f.seek(0x31) стоим перед первой секцией 'R'!