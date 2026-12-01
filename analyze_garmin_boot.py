#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Полный анализ декомпилированного boot/firmware Garmin nuvi 255W.

Что делает:
  1. Рекурсивно индексирует все .c файлы с декомпилированными функциями.
  2. Строит call graph по ссылкам FUN_xxxxxxxx.
  3. Обходит все функции, а не только несколько вручную заданных roots.
  4. Анализирует функции через локальный Ollama (Qwen).
  5. Сохраняет JSONL-кэш после каждой функции и Markdown-отчёт.
  6. Продолжает работу после прерывания, пропуская уже разобранные функции.

Важно:
  - Это инструмент анализа исходников, он НЕ модифицирует boot.bin и НЕ создаёт прошивку.
  - DAT_xxxxxxxx — адрес символа/переменной, не обязательно файловое смещение.
    Поэтому скрипт намеренно не читает boot.bin по DAT-адресам.
  - Вывод модели — гипотеза/аннотация, а не доказательство аппаратного назначения.
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path
from collections import defaultdict

CALL_RE = re.compile(r"\bFUN_[0-9a-fA-F]{8}\b")
MMIO_RE = re.compile(
    r"(?i)\b(?:0x)?(?:101[0-9a-f]{5}|0101c[0-9a-f]{3}|01f8[0-9a-f]{4})\b"
)
DAT_RE = re.compile(r"\bDAT_[0-9a-fA-F]{8}\b")

SYSTEM_PROMPT = """Ты анализируешь декомпилированную функцию прошивки Garmin nuvi 255W.
Платформа: ARM926EJ-S, ST STA2062/Nomadik. Работай строго по представленному коду.
Не выдумывай адреса, назначения регистров, полярность сигналов или протоколы.
Если назначение неизвестно, прямо напиши «не установлено».
Отличай прямое наблюдение в коде от предположения.
Ответь строго в формате:
CAT: CLOCK_PWR | GPIO | SPI_TOUCH | LCD | IRQ_TIMER | INIT | MEMORY | OTHER
ROLE: краткая роль функции по-русски
REGS: конкретные адреса/смещения/маски, если видны; иначе none
FACTS: наблюдаемое поведение, условия, чтения/записи и вызовы
HYPOTHESES: осторожные предположения либо none
CONFIDENCE: HIGH | MEDIUM | LOW
"""

def parse_args():
    p = argparse.ArgumentParser(
        description="Полный рекурсивный анализ декомпилированного boot через Ollama"
    )
    p.add_argument("--decompiled", default="./decompiled_boot",
                   help="Каталог с .c файлами (по умолчанию ./decompiled_boot)")
    p.add_argument("--ollama-url", default="http://localhost:11434/api/chat",
                   help="Ollama chat API URL")
    p.add_argument("--model",
                   default="richardyoung/qwen2.5-7b-instruct-abliterated:Q4_K_M",
                   help="Имя локальной Ollama-модели")
    p.add_argument("--out", default="./boot_analysis",
                   help="Каталог результатов")
    p.add_argument("--max-depth", type=int, default=80,
                   help="Максимальная глубина DFS; все функции всё равно будут обработаны внешним циклом")
    p.add_argument("--max-children", type=int, default=0,
                   help="Лимит дочерних функций на узел; 0 = без лимита")
    p.add_argument("--limit", type=int, default=0,
                   help="Для теста ограничить число функций; 0 = все")
    p.add_argument("--refresh", action="store_true",
                   help="Повторно анализировать функции, даже если они есть в кэше")
    p.add_argument("--timeout", type=int, default=240,
                   help="Таймаут одного запроса к Ollama, секунд")
    p.add_argument("--num-ctx", type=int, default=4096)
    p.add_argument("--num-predict", type=int, default=500)
    p.add_argument("--max-chars", type=int, default=9000,
                   help="Максимум символов кода на один запрос")
    p.add_argument("--retries", type=int, default=3)
    p.add_argument("--roots-file", default=None,
                   help="Необязательный файл: имена root-функций по одной на строку")
    return p.parse_args()

def function_name_from_file(path: Path) -> str:
    # Ожидаемые имена файлов: FUN_XXXXXXXX.c или FUN_XXXXXXXX@XXXXXXXX.c
    stem = path.name.split("@", 1)[0]
    return stem[:-2] if stem.endswith(".c") else stem

def index_functions(root: Path):
    by_func = {}
    duplicates = defaultdict(list)
    for path in root.rglob("*.c"):
        name = function_name_from_file(path)
        if not re.fullmatch(r"FUN_[0-9a-fA-F]{8}", name):
            continue
        if name in by_func:
            duplicates[name].append(str(path))
        else:
            by_func[name] = path
    return dict(sorted(by_func.items())), duplicates

def extract_children(code: str, self_name: str, known_funcs: set):
    found = []
    seen = set()
    for name in CALL_RE.findall(code):
        if name != self_name and name in known_funcs and name not in seen:
            seen.add(name)
            found.append(name)
    return found

def extract_literals(code: str):
    mmio = sorted(set(x.lower() for x in MMIO_RE.findall(code)))
    dat = sorted(set(DAT_RE.findall(code)))
    return mmio, dat

def load_cache(path: Path):
    db = {}
    if not path.exists():
        return db
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line_no, line in enumerate(f, 1):
            try:
                rec = json.loads(line)
                if isinstance(rec, dict) and rec.get("func"):
                    db[rec["func"]] = rec
            except Exception:
                print(f"[!] Пропускаю повреждённую строку кэша {line_no}")
    return db

def append_jsonl(path: Path, rec):
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()

def append_trace(path: Path, rec):
    with path.open("a", encoding="utf-8") as f:
        f.write(f"### `{rec['func']}` [{rec.get('cat', 'OTHER')}] "
                f"(depth={rec.get('depth', 0)})\n")
        f.write(f"- **ROLE:** {rec.get('role', 'не определено')}\n")
        f.write(f"- **REGS:** `{rec.get('regs', 'none')}`\n")
        f.write(f"- **CONFIDENCE:** {rec.get('confidence', 'LOW')}\n")
        f.write(f"- **CALLS:** {', '.join(rec.get('children', [])[:30]) or 'none'}\n")
        f.write(f"- **FACTS:** {rec.get('facts', '')}\n")
        f.write(f"- **HYPOTHESES:** {rec.get('hypotheses', 'none')}\n\n")
        f.flush()

def parse_model_reply(reply: str):
    result = {
        "cat": "OTHER",
        "role": "не определено",
        "regs": "none",
        "facts": reply.strip().replace("\n", " ")[:1800],
        "hypotheses": "none",
        "confidence": "LOW",
        "raw_reply": reply[:5000],
    }
    allowed = {"CLOCK_PWR", "GPIO", "SPI_TOUCH", "LCD", "IRQ_TIMER",
               "INIT", "MEMORY", "OTHER"}
    for line in reply.splitlines():
        s = line.strip()
        if ":" not in s:
            continue
        key, value = s.split(":", 1)
        key = key.strip().upper()
        value = value.strip()
        if key == "CAT":
            candidate = value.split()[0].upper() if value else "OTHER"
            result["cat"] = candidate if candidate in allowed else "OTHER"
        elif key == "ROLE":
            result["role"] = value[:300]
        elif key == "REGS":
            result["regs"] = value[:600]
        elif key == "FACTS":
            result["facts"] = value[:1800]
        elif key == "HYPOTHESES":
            result["hypotheses"] = value[:1000]
        elif key == "CONFIDENCE":
            candidate = value.upper()
            result["confidence"] = candidate if candidate in {
                "HIGH", "MEDIUM", "LOW"
            } else "LOW"
    return result

def ollama_chat(args, user_text: str):
    max_chars = args.max_chars
    last_error = None

    for attempt in range(args.retries):
        clipped = user_text[:max_chars]
        if len(user_text) > max_chars:
            clipped += "\n/* ... код сокращён по лимиту контекста ... */"

        payload = {
            "model": args.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": clipped},
            ],
            "stream": False,
            "keep_alive": "30m",
            "options": {
                "num_ctx": args.num_ctx,
                "num_predict": args.num_predict,
                "temperature": 0.1,
            },
        }

        request = urllib.request.Request(
            args.ollama_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )

        try:
            with urllib.request.urlopen(request, timeout=args.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
            return data["message"]["content"]
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            last_error = RuntimeError(f"Ollama HTTP {e.code}: {body[:1500]}")
            if e.code == 400 and max_chars > 1500:
                max_chars = int(max_chars * 0.7)
                print(f"    [!] Уменьшаю контекст кода до {max_chars} символов")
                continue
            if e.code == 404:
                raise RuntimeError(
                    f"Модель/API не найдены. Проверь `ollama list` и URL. {body[:800]}"
                )
        except Exception as e:
            last_error = e

        if attempt + 1 < args.retries:
            time.sleep(2 + attempt)

    raise RuntimeError(str(last_error) if last_error else "Ollama request failed")

def load_source(path: Path):
    return path.read_text(encoding="utf-8", errors="replace")

def write_call_graph(path: Path, by_func, children_map, mmio_map):
    graph = {
        "function_count": len(by_func),
        "functions": {
            fn: {
                "file": str(src),
                "calls": children_map.get(fn, []),
                "mmio_literals": mmio_map.get(fn, []),
            }
            for fn, src in by_func.items()
        },
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

def write_report(path: Path, db, by_func, duplicates):
    cats = defaultdict(list)
    for fn, rec in db.items():
        cats[rec.get("cat", "OTHER")].append(fn)

    lines = [
        "# Анализ boot/firmware Garmin nuvi 255W",
        "",
        f"- Функций в каталоге: **{len(by_func)}**",
        f"- Функций с результатом анализа: **{len(db)}**",
        f"- Не разобрано: **{len(set(by_func) - set(db))}**",
        f"- Дублирующихся имён файлов: **{len(duplicates)}**",
        "",
        "## Сводка по категориям",
        "",
    ]
    for cat in sorted(cats):
        lines.append(f"- **{cat}:** {len(cats[cat])}")

    lines += ["", "## Функции по категориям", ""]
    for cat in sorted(cats):
        lines += [f"### {cat}", ""]
        for fn in sorted(cats[cat]):
            rec = db[fn]
            lines.append(
                f"- `{fn}` — {rec.get('role', 'не определено')} "
                f"(confidence: {rec.get('confidence', 'LOW')})"
            )
        lines.append("")

    lines += ["## Дубли имён", ""]
    if duplicates:
        for fn, paths in duplicates.items():
            lines.append(f"- `{fn}`: {', '.join(paths)}")
    else:
        lines.append("Нет.")
    path.write_text("\n".join(lines), encoding="utf-8")

def main():
    args = parse_args()
    source_dir = Path(args.decompiled).expanduser().resolve()
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if not source_dir.is_dir():
        raise SystemExit(
            f"[ERROR] Не найден каталог декомпиляции: {source_dir}\n"
            "Укажи путь через --decompiled"
        )

    by_func, duplicates = index_functions(source_dir)
    if not by_func:
        raise SystemExit(f"[ERROR] В {source_dir} не найдено FUN_XXXXXXXX.c")

    names = list(by_func)
    if args.limit > 0:
        names = names[:args.limit]
        allowed_names = set(names)
    else:
        allowed_names = set(by_func)

    print(f"[+] Найдено функций: {len(by_func)}")
    print(f"[+] Будет обработано в этом запуске: {len(names)}")
    print(f"[+] Ollama: {args.ollama_url}")
    print(f"[+] Модель: {args.model}")
    print(f"[+] Результаты: {out_dir}")

    cache_path = out_dir / "recursive_kb.jsonl"
    trace_path = out_dir / "recursive_trace.md"
    graph_path = out_dir / "call_graph.json"
    report_path = out_dir / "analysis_report.md"
    error_path = out_dir / "errors.jsonl"

    db = load_cache(cache_path)
    if args.refresh:
        db = {}
        cache_path.write_text("", encoding="utf-8")
        trace_path.write_text("", encoding="utf-8")

    print(f"[+] Уже есть в кэше: {len(db)}")

    known_funcs = set(by_func)
    children_map = {}
    mmio_map = {}
    source_cache = {}

    print("[*] Индексация ссылок и MMIO...")
    for i, fn in enumerate(names, 1):
        code = load_source(by_func[fn])
        source_cache[fn] = code
        children_map[fn] = extract_children(code, fn, known_funcs)
        mmio_map[fn] = extract_literals(code)[0]
        if i % 500 == 0:
            print(f"    проиндексировано {i}/{len(names)}")

    # При limit call graph содержит только выбранные функции и их связи внутри выборки.
    write_call_graph(graph_path, by_func, children_map, mmio_map)

    if args.roots_file:
        roots_path = Path(args.roots_file)
        roots = [
            line.strip() for line in roots_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        roots = [r for r in roots if r in allowed_names]
        if not roots:
            raise SystemExit("[ERROR] В roots-file нет известных функций")
    else:
        # Все функции — roots. DFS дополнительно задаёт post-order анализ детей перед родителем.
        roots = names

    state = {}  # 0=не посещена, 1=в стеке, 2=завершена
    analyzed_this_run = 0
    errors = []

    def analyze(fn, depth):
        nonlocal analyzed_this_run

        if fn not in allowed_names:
            return
        if depth > args.max_depth:
            return
        if state.get(fn) == 2:
            return
        if state.get(fn) == 1:
            return  # цикл в графе вызовов

        state[fn] = 1
        code = source_cache.get(fn)
        if code is None:
            code = load_source(by_func[fn])
            source_cache[fn] = code

        children = children_map.get(fn, [])
        child_list = children
        if args.max_children > 0:
            child_list = children[:args.max_children]

        for child in child_list:
            analyze(child, depth + 1)

        if fn in db and not args.refresh:
            state[fn] = 2
            return

        # Передаём дочерние результаты, если уже готовы.
        child_notes = []
        for child in children[:30]:
            rec = db.get(child)
            if rec:
                child_notes.append(
                    f"- {child} [{rec.get('cat')}], {rec.get('role')}; "
                    f"REGS={rec.get('regs')}; FACTS={rec.get('facts', '')[:350]}"
                )

        mmio, dat = extract_literals(code)
        code_snip = code[:args.max_chars]
        if len(code) > args.max_chars:
            code_snip += "\n/* ... функция сокращена ... */"

        prompt = (
            f"Функция: {fn}\n"
            f"Глубина DFS: {depth}\n"
            f"Файл: {by_func[fn]}\n"
            f"MMIO-подобные литералы, найденные regex: {mmio or 'нет'}\n"
            f"DAT-символы (их адреса не интерпретировать как file offset): "
            f"{dat[:80] or 'нет'}\n\n"
            "УЖЕ ПРОАНАЛИЗИРОВАННЫЕ ДОЧЕРНИЕ ФУНКЦИИ:\n"
            + ("\n".join(child_notes) if child_notes else "Нет доступных заметок.")
            + "\n\nИСХОДНЫЙ ДЕКОМПИЛИРОВАННЫЙ КОД:\n"
            + "```c\n" + code_snip + "\n```\n"
            "Укажи только то, что подтверждается кодом. Не выводи назначение "
            "периферии только из одного адреса."
        )

        t0 = time.time()
        try:
            reply = ollama_chat(args, prompt)
            parsed = parse_model_reply(reply)
            rec = {
                "func": fn,
                "file": str(by_func[fn]),
                "depth": depth,
                "children": children,
                "mmio_literals": mmio,
                "dat_symbols": dat,
                "analyzed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                **parsed,
            }
            db[fn] = rec
            append_jsonl(cache_path, rec)
            append_trace(trace_path, rec)
            analyzed_this_run += 1
            elapsed = time.time() - t0
            print(
                f"[{len(db)}/{len(by_func)} | +{analyzed_this_run} | "
                f"{elapsed:.1f}s] [{rec['cat']}] {fn} -> {rec['role'][:65]}"
            )
        except Exception as e:
            err = {
                "func": fn,
                "file": str(by_func[fn]),
                "error": str(e),
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            errors.append(err)
            append_jsonl(error_path, err)
            print(f"[ERROR] {fn}: {e}")

        state[fn] = 2

    # Полный проход: каждая функция из names будет root хотя бы один раз.
    for index, root in enumerate(roots, 1):
        if root in db and not args.refresh:
            # Не пропускаем корень без DFS: у его детей могли остаться пропуски.
            pass
        analyze(root, 0)
        if index % 100 == 0:
            print(
                f"[*] Roots: {index}/{len(roots)} | "
                f"cache: {len(db)} | errors: {len(errors)}"
            )

    write_report(report_path, db, by_func, duplicates)

    missing = sorted(set(names) - set(db))
    (out_dir / "missing_functions.txt").write_text(
        "\n".join(missing), encoding="utf-8"
    )

    print("\n" + "=" * 64)
    print("[+] Обход завершён")
    print(f"[+] Функций в каталоге:       {len(by_func)}")
    print(f"[+] Результатов в кэше:       {len(db)}")
    print(f"[+] Новых анализов в запуске: {analyzed_this_run}")
    print(f"[+] Ошибок Ollama:            {len(errors)}")
    print(f"[+] Не разобрано:             {len(missing)}")
    print(f"[+] Call graph:               {graph_path}")
    print(f"[+] JSONL база:               {cache_path}")
    print(f"[+] Trace:                    {trace_path}")
    print(f"[+] Отчёт:                    {report_path}")
    print(f"[+] Список пропусков:         {out_dir / 'missing_functions.txt'}")
    print("=" * 64)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[!] Остановлено пользователем. Уже сохранённые результаты останутся в кэше.")
        sys.exit(130)
