import struct, os

with open("fw_all.bin", "rb") as f:
    fw = f.read()

print("=== 1. Реальные адреса записи GPIO из FUN_0019d234 и FUN_0019d36c ===")
for name, addrs in [
    ("FUN_0019d234 (param_2==0)", [0x19d298, 0x19d29c, 0x19d2a0, 0x19d2a4]),
    ("FUN_0019d234 (param_2!=0)", [0x19d2a8, 0x19d2ac, 0x19d2b0, 0x19d2b4]),
    ("FUN_0019d36c (set high)",   [0x19d3ac, 0x19d3b0, 0x19d3b4, 0x19d3b8]),
    ("FUN_0019ce74 (set low)",    [0x19ceb4, 0x19ceb8, 0x19cebc, 0x19cec0]),
]:
    vals = [hex(struct.unpack("<I", fw[a:a+4])[0]) for a in addrs]
    print(f"  {name}: {vals}")

print("\n=== 2. Поиск функций калибровки, I2C (0x101F0000) и SSP (0x101FC000) ===")
targets = ["002e0174", "003c2978", "007cf96e", "007d0092", "007d09e6", "007d0a96", "101f0000", "101fc000"]
for fn in os.listdir(r"C:\decompiled_fw"):
    if not fn.endswith(".c"): continue
    p = os.path.join(r"C:\decompiled_fw", fn)
    with open(p, "r", encoding="utf-8", errors="ignore") as cf:
        txt = cf.read()
    matched = [t for t in targets if t in txt.lower()]
    if matched:
        print(f"  [+] {fn} -> {matched}")
