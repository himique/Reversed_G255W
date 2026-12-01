import os
fw_dir = r"C:\decompiled_fw"
targets = [0x7b878, 0x7c158, 0x104f10, 0x23babc]
funcs = []
for fn in os.listdir(fw_dir):
    if fn.endswith(".c") and "@" in fn:
        try:
            a = int(fn.split("@")[1].replace(".c", ""), 16)
            funcs.append((a, fn))
        except ValueError: pass
funcs.sort()
for t in targets:
    cand = [fn for a, fn in funcs if a <= t][-1]
    print(f"\n=== Функция для {hex(t)}: {cand} ===")
    with open(os.path.join(fw_dir, cand), "r", encoding="utf-8", errors="ignore") as f:
        print("".join(f.readlines()[:55]))