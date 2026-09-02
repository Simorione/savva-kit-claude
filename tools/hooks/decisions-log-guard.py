#!/usr/bin/env python3
"""decisions-log-guard.py — правило «решения пишем в журнал» с механикой под ним.

Зачем: метод требует записывать архитектурные решения в `raw/decisions_log.md` —
дата, что решили, почему. Правило, за которым нет механики, держится на памяти
агента, а память в конце длинной сессии занята другим: типичная картина — журнал
заведён при установке и с тех пор пуст, хотя правила и промпты правились
десятки раз. Механику ставим ровно там, где решение уже принято и вот-вот
забудется: на событии Stop, перед тем как ответ уйдёт владельцу.

СРАБАТЫВАЕТ ТОЛЬКО ПРИ ДВУХ УСЛОВИЯХ СРАЗУ:
  1. в сессии правились «решенческие» артефакты — конституция, настройки, промпты
     субагентов, скиллы, сторожа, файлы метода (правка такого файла и ЕСТЬ решение
     о том, как система работает);
  2. журнал решений в этой сессии не пополнялся.
Правка кода, вёрстки, черновиков — не повод: решение фиксируют, когда меняются
ПРАВИЛА, а не когда пишут очередную функцию.

Защиты от превращения в помеху (Stop-хук блокирует саму возможность ответить):
  · `stop_hook_active` — харнесс сам гасит повтор;
  · одно предупреждение на сессию, дальше молчит;
  · журнал считается пополненным и по свежему mtime (< 2 ч) — на случай, если
    запись сделана раньше, чем начинается видимый хвост транскрипта;
  · при любой внутренней ошибке — молчит и пропускает (fail-open: цена ложной
    блокировки ответа выше цены пропущенной записи).

Журнал ищется подъёмом вверх от каталога сторожа, поэтому раскладка проекта
значения не имеет — важно лишь, что где-то выше есть `raw/decisions_log.md`.
"""
import json
import os
import re
import sys
import time

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

STATE_DIR = os.environ.get("DECISIONS_GUARD_STATE", "/tmp/decisions-log-guard")
JOURNAL_REL = os.path.join("raw", "decisions_log.md")
# Ответ лежит в хвосте транскрипта, а файл растёт до сотен мегабайт: читаем хвост,
# как это делает claim-guard, иначе Stop-хук становится кандидатом в OOM.
TAIL_BYTES = 4 * 1024 * 1024
# Журнал, тронутый недавно, считаем пополненным, даже если правка не видна в хвосте.
FRESH_SECONDS = 2 * 60 * 60

# Файлы, правка которых И ЕСТЬ решение о том, как работает система.
GOVERNANCE = [
    (re.compile(r"(^|/)CLAUDE\.md$"), "конституция"),
    (re.compile(r"/\.claude/settings[^/]*\.json$"), "настройки харнесса"),
    (re.compile(r"/\.claude/agents/[^/]+\.md$"), "промпт субагента"),
    (re.compile(r"/\.claude/skills/"), "скилл"),
    (re.compile(r"/tools/hooks/[^/]+\.(py|sh)$"), "сторож-хук"),
    (re.compile(r"/method/[^/]+\.md$"), "файл метода"),
]
# Бэкапы правкой не считаются: `cp x x.backup` — это страховка, а не решение.
BACKUP = re.compile(r"\.(backup|bak)([.-]|$)")

SEGMENT_SPLIT = re.compile(r"[|;&\n]+")
REDIRECT = re.compile(r">>?\s*(?![&|(])(\S+)")


def bash_write_targets(command):
    """Пути, в которые команда ПИШЕТ — не всё, что в ней упомянуто.

    Разбор узкий намеренно: `cp CLAUDE.md CLAUDE.md.backup-…` упоминает
    конституцию, но правкой её не является — источник копирования решением не
    делает (поймано тестом при вводе сторожа).
    """
    out = set()
    for seg in SEGMENT_SPLIT.split(command):
        for m in REDIRECT.finditer(seg):
            out.add(m.group(1).strip("'\""))
        toks = seg.split()
        i = 0
        while i < len(toks) and re.match(r"^[A-Za-z_]\w*=", toks[i]):
            i += 1
        if i >= len(toks):
            continue
        cmd0 = toks[i].strip("'\"").split("/")[-1]
        rest = toks[i + 1:]
        args = [t.strip("'\"") for t in rest if not t.startswith("-")]
        if cmd0 in ("sed", "perl") and any(t.startswith("-") and "i" in t for t in rest):
            out.update(args[1:])              # первый аргумент — выражение, не файл
        elif cmd0 in ("cp", "mv", "install") and len(args) >= 2:
            out.add(args[-1])                 # цель, а не источник
        elif cmd0 == "tee":
            out.update(args)
    return out


def find_journal():
    """Путь к raw/decisions_log.md — ищем вверх от каталога сторожа."""
    here = os.path.dirname(os.path.abspath(__file__))
    while True:
        candidate = os.path.join(here, JOURNAL_REL)
        if os.path.isfile(candidate):
            return candidate
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


def paths_touched(transcript_path):
    """Пути, в которые сессия писала: file_path у Write/Edit + цели команд Bash.

    None → определить не удалось (не блокируем).
    """
    if not transcript_path or not os.path.exists(transcript_path):
        return None
    try:
        size = os.path.getsize(transcript_path)
        with open(transcript_path, "rb") as f:
            if size > TAIL_BYTES:
                f.seek(size - TAIL_BYTES)
                f.readline()                      # выравнивание на границу строки
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return None

    touched = set()
    for line in tail.splitlines():
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if rec.get("type") != "assistant":
            continue
        content = (rec.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            inp = block.get("input") or {}
            name = block.get("name", "")
            if name in ("Write", "Edit", "NotebookEdit"):
                p = inp.get("file_path") or inp.get("notebook_path")
                if p:
                    touched.add(str(p))
            elif name == "Bash":
                touched.update(bash_write_targets(str(inp.get("command", ""))))
    return touched


def governance_hits(paths):
    """Какие «решенческие» файлы правились — [(путь, что это)]."""
    out = []
    for p in sorted(paths):
        if BACKUP.search(p) or JOURNAL_REL in p.replace("\\", "/"):
            continue
        for rx, label in GOVERNANCE:
            if rx.search(p):
                out.append((p, label))
                break
    return out


def already_warned(session):
    """True → в этой сессии уже предупреждали."""
    if not session:
        return False
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        path = os.path.join(STATE_DIR, f"{session}.seen")
        if os.path.exists(path):
            return True
        open(path, "w", encoding="utf-8").close()
        return False
    except OSError:
        return True                               # не смогли отследить — молчим


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if data.get("stop_hook_active"):
        sys.exit(0)

    journal = find_journal()
    if not journal:
        sys.exit(0)                               # журнала нет — правило не про этот проект

    paths = paths_touched(data.get("transcript_path"))
    if not paths:
        sys.exit(0)                               # не определили или сессия ничего не писала

    if any(JOURNAL_REL in p.replace("\\", "/") for p in paths):
        sys.exit(0)                               # журнал в этой сессии уже пополняли

    try:
        if time.time() - os.path.getmtime(journal) < FRESH_SECONDS:
            sys.exit(0)                           # тронут недавно — считаем записанным
    except OSError:
        pass

    hits = governance_hits(paths)
    if not hits:
        sys.exit(0)                               # правились обычные файлы, не правила

    if already_warned(data.get("session_id", "")):
        sys.exit(0)

    log_hit("decisions-log-guard", "block",
            ",".join(os.path.basename(p) for p, _ in hits[:5]),
            data.get("session_id", ""))

    listing = "\n".join(f"  · {p}  — {label}" for p, label in hits[:8])
    if len(hits) > 8:
        listing += f"\n  … и ещё {len(hits) - 8}"

    print(json.dumps({
        "decision": "block",
        "reason": (
            "📓 РЕШЕНИЕ БЕЗ ЗАПИСИ В ЖУРНАЛ. В этой сессии менялись правила и механика "
            "работы системы, а журнал решений не пополнялся.\n\n"
            f"{listing}\n\n"
            f"Журнал: {journal}\n"
            "Формат (новые записи — сверху, существующие не редактируем):\n"
            "  ## [ГГГГ-ММ-ДД] — заголовок решения\n"
            "  **Решение:** что именно сделали\n"
            "  **Почему:** какая проблема это закрывает\n"
            "  **Альтернативы (отклонены):** что рассматривали и почему нет\n"
            "  **Последствия:** что теперь иначе, какие остались хвосты\n\n"
            "Через полгода никто не вспомнит, ПОЧЕМУ правило выглядит именно так — "
            "и его снимут как случайное. Запись занимает минуту.\n\n"
            "Если правка была технической и решения за ней нет — скажи это прямо в ответе "
            "и продолжай: повторно за эту сессию не побеспокою."
        ),
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
