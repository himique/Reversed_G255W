import os
import re
import sys
import json
import time
import ctypes
import urllib.request
import urllib.error

if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")

OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL = "richardyoung/qwen2.5-7b-instruct-abliterated:Q4_K_M"
DECOMPILED_DIR = r"C:\decompiled_boot"
FW_BIN = "boot.bin"

KB_FILE = "recursive_kb.jsonl"
TRACE_MD = "recursive_trace.md"
FINAL_C = "garmin_driver_final.c"

MAX_DEPTH = 4  # Глубина рекурсии по дереву вызовов

CALL_RE = re.compile(r"\b(FUN_[0-9a-fA-F]{8})\b")
DAT_RE = re.compile(r"\bDAT_([0-9a-fA-F]{8})\b")
MMIO_RE = re.compile(r"(101[0-9a-fA-F]{5}|0?101c[0-9a-fA-F]{3}|0?1f8[0-9a-fA-F]{4})")




def prevent_sleep(enable=True):
    try:
        flags = 0x80000001 if enable else 0x80000000
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:
        pass


def load_fw_bytes():
    if os.path.exists(FW_BIN):
        with open(FW_BIN, "rb") as f:
            data = f.read()
        print(f"[+] Подключён {FW_BIN} ({len(data)} байт) для расшифровки указателей.")
        return data
    return None


def annotate_dat(code, fw_bytes):
    if not fw_bytes:
        return code

    def repl(m):
        addr = int(m.group(1), 16)
        if 0 <= addr <= len(fw_bytes) - 4:
            val = int.from_bytes(fw_bytes[addr:addr+4], "little")
            if (0x10000000 <= val <= 0x10300000) or (0x01000000 <= val <= 0x02000000):
                return f"DAT_{m.group(1)}/*=0x{val:08x}*/"
        return m.group(0)

    return DAT_RE.sub(repl, code)


def call_ollama_safe(system_text, user_text, num_predict=450):
    # Авто-поджатие, если запрос слишком длинный (гарантия от HTTP 400)
    max_chars = 6800
    for shrink in range(3):
        cur_user = user_text[:max_chars] + ("\n/* ... */" if len(user_text) > max_chars else "")
        payload = {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": system_text},
                {"role": "user", "content": cur_user}
            ],
            "stream": False,
            "keep_alive": "30m",
            "options": {
                "num_ctx": 4096,
                "num_predict": num_predict,
                "temperature": 0.1
            }
        }
        req = urllib.request.Request(
            OLLAMA_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data["message"]["content"]
        except urllib.error.HTTPError as e:
            err = e.read().decode("utf-8", errors="ignore")
            if e.code == 400 and "exceeds" in err.lower():
                max_chars = int(max_chars * 0.65)
                print(f"  [!] Контекст великоват, сжимаю до {max_chars} симв. и повторяю...")
                continue
            raise RuntimeError(f"HTTP {e.code}: {err}")
        except Exception as e:
            time.sleep(2)
            if shrink == 2:
                raise e
    return ""


def index_decompiled():
    all_c = [f for f in os.listdir(DECOMPILED_DIR) if f.endswith(".c")]
    by_func = {}
    for f in all_c:
        name = f.split("@")[0].replace(".c", "")
        by_func[name] = os.path.join(DECOMPILED_DIR, f)
    return by_func


def load_cache():
    db = {}
    if os.path.exists(KB_FILE):
        with open(KB_FILE, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                    db[rec["func"]] = rec
                except Exception:
                    pass
    return db


def save_record(rec):
    with open(KB_FILE, "a", encoding="utf-8") as jf:
        jf.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with open(TRACE_MD, "a", encoding="utf-8") as mf:
        mf.write(f"### `{rec['func']}` [{rec['cat']}] (глубина {rec['depth']})\n")
        mf.write(f"- **Роль:** {rec['role']}\n")
        mf.write(f"- **Регистры/Адреса:** `{rec['regs']}`\n")
        if rec["children"]:
            mf.write(f"- **Вызывает:** `{', '.join(rec['children'][:10])}`\n")
        mf.write(f"- **Вывод:** {rec['summary']}\n\n")


LEAF_SYSTEM = """Ты — эксперт по реверс-инжинирингу ARM926EJ-S (ST STA2062 Nomadik, Garmin Nuvi 255W).
Тебе дан декомпилированный C-код функции И уже готовые результаты анализа её дочерних функций.
Опиши функцию СТРОГО по фактам в 4 строках:
CAT: <CLOCK_PWR | GPIO | SPI_TOUCH | LCD | IRQ_TIMER | INIT | OTHER>
ROLE: <короткая роль на русском в 5-8 слов>
REGS: <точные адреса (0x101...), смещения (+0x04, +0x08...) и битовые маски из кода>
SUMMARY: <2-3 предложения: как именно функция работает с регистрами/условиями, учитывая что делают её дочерние вызовы>"""


def parse_leaf(reply):
    cat, role, regs, summary = "OTHER", "не определено", "none", reply.strip().replace("\n", " ")
    for ln in reply.splitlines():
        s = ln.strip()
        u = s.upper()
        if u.startswith("CAT:"): cat = s.split(":", 1)[1].strip()
        elif u.startswith("ROLE:"): role = s.split(":", 1)[1].strip()
        elif u.startswith("REGS:"): regs = s.split(":", 1)[1].strip()
        elif u.startswith("SUMMARY:"): summary = s.split(":", 1)[1].strip()
    return cat, role, regs[:250], summary[:450]


# =====================================================================
# РЕКУРСИВНЫЙ ОБХОД (POST-ORDER DFS: СНАЧАЛА ЛИСТЬЯ -> ПОТОМ РОДИТЕЛИ)
# =====================================================================
def recursive_analyze(func_name, depth, by_func, fw_bytes, db, on_stack, stats):
    if func_name in db:
        return db[func_name]
    if func_name not in by_func or func_name in on_stack or depth > MAX_DEPTH:
        return None

    on_stack.add(func_name)
    with open(by_func[func_name], "r", encoding="utf-8", errors="ignore") as f:
        raw_code = f.read()

    raw_code = annotate_dat(raw_code, fw_bytes)

    # Находим все дочерние вызовы в порядке появления (уникальные)
    children = []
    for c in CALL_RE.findall(raw_code):
        if c != func_name and c in by_func and c not in children:
            children.append(c)

    # 1. РЕКУРСИВНО ИДЁМ ВГЛУБЬ (анализируем детей до родителя)
    child_notes = []
    for c in children[:15]:  # ограничиваем ширину ветвления на один узел
        res = recursive_analyze(c, depth + 1, by_func, fw_bytes, db, on_stack, stats)
        if res:
            child_notes.append(f"- {c} [{res['cat']}] ({res['role']}): REGS=[{res['regs']}] | {res['summary']}")

    # 2. Анализируем текущую функцию, уже зная смысл всех её вызовов
    code_snip = raw_code[:4200] + ("\n/* ... */" if len(raw_code) > 4200 else "")
    children_ctx = "\n".join(child_notes) if child_notes else "Нет разобранных дочерних вызовов (листовая функция)."

    prompt = f"""Функция: {func_name} (глубина {depth})

УЖЕ РАЗОБРАННЫЕ ДОЧЕРНИЕ ФУНКЦИИ, КОТОРЫЕ ОНА ВЫЗЫВАЕТ:
{children_ctx}

ИСХОДНЫЙ КОД {func_name}:
```c
{code_snip}
```"""

    t0 = time.time()
    try:
        reply = call_ollama_safe(LEAF_SYSTEM, prompt, num_predict=350)
        cat, role, regs, summary = parse_leaf(reply)
    except Exception as e:
        cat, role, regs, summary = "ERROR", "ошибка запроса", "none", str(e)

    dt = time.time() - t0
    rec = {
        "func": func_name,
        "depth": depth,
        "cat": cat,
        "role": role,
        "regs": regs,
        "summary": summary,
        "children": children
    }
    db[func_name] = rec
    save_record(rec)
    stats["count"] += 1

    indent = "  " * depth
    print(f"[#{stats['count']} | {dt:.1f}s] {indent}[{cat}] {func_name} -> {role[:55]}")

    on_stack.remove(func_name)
    return rec


# =====================================================================
# ИЕРАРХИЧЕСКАЯ СБОРКА ПРОМЕЖУТОЧНЫХ ВЫВОДОВ В ГОТОВЫЙ C-КОД
# =====================================================================
def synthesize_step(title, goal, selected_funcs, db, by_func, fw_bytes):
    print(f"\n[*] Сборка модуля '{title}'...")
    notes = []
    for fn in selected_funcs:
        if fn in db:
            r = db[fn]
            notes.append(f"- {fn} [{r['cat']}]: {r['role']} | REGS: {r['regs']} | {r['summary']}")

    raws = []
    total = 0
    for fn in selected_funcs[:4]:
        if fn in by_func:
            with open(by_func[fn], "r", encoding="utf-8", errors="ignore") as f:
                c = annotate_dat(f.read(), fw_bytes)
            c = c[:1000] + ("\n/* ... */" if len(c) > 1000 else "")
            blk = f"// {fn}\n{c}"
            if total + len(blk) < 2800:
                raws.append(blk)
                total += len(blk)

    prompt = f"""На основе РЕКУРСИВНО ПРОВЕРЕННЫХ фактов из прошивки Garmin Nuvi 255W (STA2062) напиши чистый bare-metal модуль C99 (<stdint.h>) для: {title}.

ЗАДАЧА: {goal}
ПРАВИЛА:
1. Не выдумывай адреса (не пиши 0x10000000 и C++ reinterpret_cast!). Используй ТОЛЬКО реальные адреса из фактов и кода ниже.
2. Ответь одним блоком ```c ... ``` с комментариями на русском.

ПРОВЕРЕННЫЕ ФАКТЫ:
{chr(10).join(notes[:16])}

ОПОРНЫЙ КОД:
{chr(10).join(raws)}"""

    reply = call_ollama_safe("Пиши строгий bare-metal C99 с использованием <stdint.h>.", prompt, num_predict=900)
    blocks = re.findall(r"```(?:c|C)?\n(.*?)```", reply, re.DOTALL)
    return blocks[-1] if blocks else reply


def main():
    if not os.path.isdir(DECOMPILED_DIR):
        print(f"[-] Не найдена папка {DECOMPILED_DIR}")
        return

    fw_bytes = load_fw_bytes()
    by_func = index_decompiled()
    db = load_cache()
    print(f"[*] Проиндексировано функций: {len(by_func)} | В кэше: {len(db)}")

    # Добавляем к ENTRY_ROOTS все функции, где явно есть MMIO 0x101... или 0x0101c4...
    
    for fn, path in by_func.items():
        continue
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
            txt = f.read(12000)

    print(f"[*] Стартовых узлов для рекурсивного обхода (плюс вся их вложенность до глубины {MAX_DEPTH}): {len(txt)}")

    if not os.path.exists(TRACE_MD):
        with open(TRACE_MD, "w", encoding="utf-8") as mf:
            mf.write("# Рекурсивный разбор прошивки Garmin Nuvi 255W\n\n")

    stats = {"count": len(db)}
    on_stack = set()

    for root in txt:
        recursive_analyze(root, 0, by_func, fw_bytes, db, on_stack, stats)

    print(f"\n[+] Рекурсивный анализ завершён! Всего разобрано узлов: {len(db)}")
    print("[*] Перехожу к поэтапной сборке C-драйвера по промежуточным результатам...")

    all_recs = list(db.values())
   

   
    with open(FINAL_C, "w", encoding="utf-8") as cf:
        cf.write(f"/* Рекурсивно собранный Bare-Metal драйвер ({len(db)} узлов) */\n#include <stdint.h>\n\n")
        cf.write(f"/* === 1. КЛОКИ И ПИТАНИЕ === */\n{all_recs}\n\n")
        cf.write(f"/* === 2. GPIO === */\n{all_recs}\n\n")
        cf.write(f"/* === 3. ТАЧСКРИН === */\n{all_recs}\n\n")
        cf.write(f"/* === 4. LCD И ДВОЙНАЯ БУФЕРИЗАЦИЯ === */\n{all_recs}\n")

    print("\n" + "=" * 60)
    print(f"[+] ГОТОВО! Промежуточные результаты: {os.path.abspath(TRACE_MD)}")
    print(f"[+] Итоговый драйвер на Си:          {os.path.abspath(FINAL_C)}")


if __name__ == "__main__":
    prevent_sleep(True)
    try:
        main()
    finally:
        prevent_sleep(False)
