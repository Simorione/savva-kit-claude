#!/usr/bin/env python3
"""bash-write-guard.py — закрыть запись в защищённые пути через Bash.

Дыра найдена бэктестом покрытия. `wiki-write-guard` и `raw-source-guard` висят
на инструментах Write/Edit, и deny-permission на raw/source покрывает только их же.
Через Bash обе защиты обходятся тривиально:

    echo x >> .../wiki/index.md          — проходило молча
    sed -i s/a/b/ .../raw/source/x.java  — проходило молча

Для raw/source это пробой в ЕДИНСТВЕННОМ заявленном инварианте слоя
(«неизменяемое зеркало, обхода нет по замыслу»). Для wiki — обход главного
правила метода («пишет только wiki-maintainer»).

Принцип тот же, что у остальных сторожей: при совпадении блокируем (fail-closed).
Ложная блокировка дешевле пробоя; штатный обход — переменная в той же команде.
"""
import json
import os
import re
import sys

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

BYPASS_VAR = "OWNER_APPROVED_WRITE"
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "bash-write-guard.log")

# Защищаемые пути: сегмент в пути, человекочитаемое имя, есть ли штатный обход.
PROTECTED = [
    (re.compile(r'/raw/source(/|\b)'), 'raw/source — неизменяемое зеркало', False),
    (re.compile(r'/wiki(/|\b)'),       'wiki/ — пишет только wiki-maintainer', True),
]

# Операции, которые МЕНЯЮТ файл. Чтение (cat/grep/less/head) сюда не входит.
WRITE_OPS = [
    (re.compile(r'>>?\s*\S*%s'), 'перенаправление вывода'),
    (re.compile(r'\bsed\b[^|;&]*-i'), 'sed -i'),
    (re.compile(r'\btee\b'), 'tee'),
    (re.compile(r'\b(cp|mv|rm|install|truncate|dd|ln)\b'), 'файловая операция'),
    (re.compile(r'\b(chmod|chown)\b'), 'смена прав/владельца'),
    (re.compile(r'\bgit\b[\s\S]*?\b(checkout|restore|clean|reset)\b'), 'git-операция, меняющая файлы'),
    (re.compile(r'\bpython3?\b[\s\S]*?open\([^)]*[\'"]w'), 'запись из python -c'),
]


def find_hit(command):
    """Возвращает (описание_пути, есть_обход, что_за_операция) или None."""
    for path_re, label, bypassable in PROTECTED:
        if not path_re.search(command):
            continue
        # Путь упомянут. Есть ли операция записи?
        for op_re, op_name in WRITE_OPS:
            pat = op_re.pattern
            # %s = защищённый путь: redirect должен вести В него, а не куда угодно.
            # До 2026-07-30 подставлялась пустота — блокировался любой redirect в
            # команде, где wiki лишь читается (grep wiki/ > /tmp/x). Первое боевое
            # срабатывание оказалось этим ложным; поймано логом hits.jsonl.
            rx = re.compile(pat % path_re.pattern if '%s' in pat else pat)
            if rx.search(command):
                return label, bypassable, op_name
    return None


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if data.get("tool_name") != "Bash":
        sys.exit(0)

    command = (data.get("tool_input") or {}).get("command", "") or ""
    if not command.strip():
        sys.exit(0)

    hit = find_hit(command)
    if not hit:
        sys.exit(0)

    label, bypassable, op_name = hit

    if bypassable and re.search(rf'\b{BYPASS_VAR}=1\b', command):
        try:
            from datetime import datetime
            masked = re.sub(
                r'(github_pat_|ghp_|glpat-|sk-)[A-Za-z0-9_\-]{8,}',
                r'\1<ВЫРЕЗАНО>', command)
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now().isoformat(timespec='seconds')} | BYPASS | "
                        f"{label} | {masked[:300]}\n")
        except OSError:
            pass
        log_hit("bash-write-guard", "bypass", label, data.get("session_id", ""))
        sys.exit(0)

    log_hit("bash-write-guard", "block", f"{label} | {op_name}", data.get("session_id", ""))
    reason = (
        f"BLOCK (bash-write-guard): попытка изменить защищённый путь через Bash — {label}.\n"
        f"Операция: {op_name}\n\n"
        "Эти пути защищены хуками на Write/Edit, но Bash обходил защиту напрямую "
        "(echo >>, sed -i, cp, rm). Дыра закрыта по итогам бэктеста покрытия.\n"
    )
    if bypassable:
        reason += (
            f"\nЕсли правку делает wiki-maintainer или владелец явно разрешил ИМЕННО ЭТУ операцию — "
            f"повтори команду, добавив в НЕЁ ЖЕ {BYPASS_VAR}=1. "
            f"Обход пишется в bash-write-guard.log."
        )
    else:
        reason += (
            "\nОбхода нет по замыслу: raw/source — эталонное зеркало, правок там не бывает. "
            "Нужную правку делай на рабочей копии в workspace/dev/."
        )

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
