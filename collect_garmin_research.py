#!/usr/bin/env python3
# Garmin nüvi 255W reverse-engineering evidence collector.
# This does NOT patch or rebuild firmware. It packages evidence for review.

import argparse
import csv
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from datetime import datetime, timezone

CALL_RE = re.compile(r"\b(FUN_[0-9a-fA-F]{8})\b")
DAT_RE = re.compile(r"\b(?:DAT|PTR|LAB)_[0-9a-fA-F]{8}\b")
# Capture common absolute MMIO/RAM addresses, including 0x0101C4xx and 0x101Exxxx.
ADDR_RE = re.compile(r"(?i)(?:0x)?(0101c[0-9a-f]{3}|101[0-9a-f]{5}|01f[0-9a-f]{5}|400[0-9a-f]{5})\b")
FUNC_ADDR_RE = re.compile(r"(?i)(?:FUN_)?([0-9a-f]{8})")

ROOTS = [
    "FUN_0019edf8", "FUN_0019fe1c", "FUN_0019fccc", "FUN_001a09b4",
    "FUN_0019c06c", "FUN_0029aaa8", "FUN_0029a714", "FUN_0029a9b0",
    "FUN_002d2d84", "FUN_0027ece0", "FUN_0019d1dc", "FUN_0019d234",
    "FUN_0019d36c", "FUN_0019ce74", "FUN_0019cec4", "FUN_00139e80",
    "FUN_00277f1c", "FUN_00278470",
]

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def main():
    ap = argparse.ArgumentParser(
        description="Package Ghidra decompilation and firmware metadata for review."
    )
    ap.add_argument("--decompiled", required=True, help="Folder containing exported Ghidra .c files")
    ap.add_argument("--out", default="garmin_255w_research_bundle.zip", help="Output ZIP")
    ap.add_argument("--fw", default="fw_all.bin", help="Firmware binary path (optional)")
    ap.add_argument("--include-fw", action="store_true",
                    help="Include fw_all.bin in ZIP; can make archive very large")
    ap.add_argument("--extra", action="append", default=[],
                    help="Extra file to include (repeatable: function list, xrefs, call graph, ASM exports)")
    ap.add_argument("--max-function-kb", type=int, default=256,
                    help="Skip a single .c file larger than this size (0 disables limit)")
    args = ap.parse_args()

    src = Path(args.decompiled).expanduser().resolve()
    out = Path(args.out).expanduser().resolve()
    if not src.is_dir():
        raise SystemExit(f"ERROR: decompiled directory not found: {src}")

    files = sorted(src.rglob("*.c"))
    if not files:
        raise SystemExit(f"ERROR: no .c files found under: {src}")

    records = []
    mmio_rows = []
    call_rows = []
    skipped = []

    for p in files:
        rel = str(p.relative_to(src))
        try:
            raw = p.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            skipped.append({"file": rel, "reason": str(e)})
            continue

        if args.max_function_kb and len(raw.encode("utf-8")) > args.max_function_kb * 1024:
            skipped.append({"file": rel, "reason": "larger than max-function-kb"})
            continue

        # Ghidra exports are commonly named FUN_xxxxxxxx.c or FUN_xxxxxxxx@addr.c.
        stem = p.name.split("@", 1)[0]
        func = stem[:-2] if stem.lower().endswith(".c") else stem
        calls = sorted(set(CALL_RE.findall(raw)))
        addrs = sorted(set("0x" + m.group(1).upper() for m in ADDR_RE.finditer(raw)))
        dats = sorted(set(DAT_RE.findall(raw)))

        records.append({
            "function": func,
            "file": rel,
            "bytes_utf8": len(raw.encode("utf-8")),
            "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            "calls": calls,
            "mmio_or_ram_literals": addrs,
            "data_symbols": dats,
            "is_seed": func.lower() in {x.lower() for x in ROOTS},
        })
        for a in addrs:
            mmio_rows.append([func, rel, a])
        for c in calls:
            call_rows.append([func, c, rel])

    by_name = {r["function"].lower(): r for r in records}
    seed_names = [x for x in ROOTS if x.lower() in by_name]
    missing_seeds = [x for x in ROOTS if x.lower() not in by_name]

    # Include a focused source subset: known seeds plus their direct callers/callees.
    focus = set(x.lower() for x in seed_names)
    for r in records:
        if r["function"].lower() in focus:
            focus.update(c.lower() for c in r["calls"])
    for r in records:
        if any(seed.lower() in {c.lower() for c in r["calls"]} for seed in seed_names):
            focus.add(r["function"].lower())

    manifest = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "project": "Garmin nüvi 255W HWID 0827 firmware 7.80 (user-provided identification)",
        "decompiled_root": str(src),
        "function_files_found": len(files),
        "function_files_indexed": len(records),
        "seed_functions_found": seed_names,
        "seed_functions_missing": missing_seeds,
        "notes": [
            "This is an evidence bundle, not a firmware image and not a validated driver.",
            "MMIO/RAM literals are lexical matches only; each needs confirmation in ASM and runtime context.",
            "Call lists are references found in decompiled text, not a proven complete call graph.",
            "No addresses are rebased and no DAT_ symbol is treated as a file offset."
        ],
    }

    fw_path = None
    if args.include_fw:
        fw_path = Path(args.fw).expanduser().resolve()
        if not fw_path.is_file():
            raise SystemExit(f"ERROR: --include-fw specified but firmware not found: {fw_path}")
        manifest["firmware"] = {
            "filename": fw_path.name,
            "size": fw_path.stat().st_size,
            "sha256": sha256(fw_path),
        }

    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        z.writestr("functions_index.json", json.dumps(records, ensure_ascii=False, indent=2))
        z.writestr("seed_functions.txt", "\n".join(seed_names) + "\n")
        z.writestr("missing_seed_functions.txt", "\n".join(missing_seeds) + "\n")
        import io
        mmio_buf = io.StringIO()
        mmio_writer = csv.writer(mmio_buf)
        mmio_writer.writerow(["function", "source_file", "literal_address"])
        mmio_writer.writerows(mmio_rows)
        z.writestr("mmio_literals.csv", mmio_buf.getvalue())
        calls_buf = io.StringIO()
        calls_writer = csv.writer(calls_buf)
        calls_writer.writerow(["caller", "referenced_function", "source_file"])
        calls_writer.writerows(call_rows)
        z.writestr("call_references.csv", calls_buf.getvalue())
        z.writestr("README_RU.txt", """Пакет для анализа Garmin nüvi 255W.
Содержит экспортированные .c-функции, индекс вызовов и буквальных MMIO/RAM-адресов.
Совпадение адреса в декомпиляции НЕ доказывает назначение регистра.
Для подтверждения нужны ASM, XREF и контекст инициализации.
Это не собранная и не прошиваемая прошивка.
""")
        # Full decompilation set, preserving relative paths.
        for p in files:
            try:
                rel = p.relative_to(src)
                if any(r["file"] == str(rel) for r in records):
                    z.write(p, "decompiled/" + str(rel).replace("\\", "/"))
            except OSError:
                pass

        # Extra Ghidra exports / previous analysis artifacts.
        for item in args.extra:
            ep = Path(item).expanduser().resolve()
            if ep.is_file():
                z.write(ep, "extra/" + ep.name)
            elif ep.is_dir():
                for q in ep.rglob("*"):
                    if q.is_file():
                        z.write(q, "extra/" + ep.name + "/" + str(q.relative_to(ep)).replace("\\", "/"))
            else:
                print(f"[!] Extra path not found: {ep}")

        # Add prior generated analysis outputs if they are in the current directory.
        for name in ("recursive_kb.jsonl", "recursive_trace.md", "garmin_driver_final.c",
                     "functions.csv", "function_calls.csv", "references.csv", "memory_map.csv"):
            q = Path(name)
            if q.is_file():
                z.write(q, "prior_analysis/" + q.name)

        if fw_path is not None:
            z.write(fw_path, "firmware/" + fw_path.name)

    print(f"[+] ZIP created: {out}")
    print(f"[+] Decompiled functions: {len(records)} / files found: {len(files)}")
    print(f"[+] Known seed functions found: {len(seed_names)} / {len(ROOTS)}")
    print(f"[+] Missing seed list: missing_seed_functions.txt")
    print("[i] Add Ghidra exports with --extra; use --include-fw only if you explicitly want the raw firmware in the archive.")

if __name__ == "__main__":
    main()
