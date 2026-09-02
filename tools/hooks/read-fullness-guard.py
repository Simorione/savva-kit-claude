#!/usr/bin/env python3
"""read-fullness-guard.py — не дать прочитать МАЛЕНЬКИЙ файл кусками.

Зачем: агент, работающий в режиме разрешений `auto`, получает в системный промпт
инструкцию «читай файлы через cat/head/sed -n, ищи через grep, к Read/Edit/Write
откатывайся только если Bash не справляется». Эта инструкция сильнее любого
правила в конституции проекта, потому что даёт не мотив, а готовую технику:
`Read` по умолчанию поднимает файл ЦЕЛИКОМ, `head` по определению отдаёт кусок.
Итог — вывод строится по первому попавшемуся совпадению, а актуальная версия
того же факта лежит ниже по файлу и в ответ не попадает.

Что делает: на PreToolUse/Bash ловит частичное чтение файла (`head`, `tail`,
`sed -n 'N,Mp'`) и БЛОКИРУЕТ его, если файл маленький — читать такой кусками
незачем. Большие файлы (транскрипты сессий на мегабайты, логи, дампы) пропускает:
там частичное чтение оправдано и на нём стоит работа роли следователя.

Границы (намеренные, чтобы не мешать работе):
  · grep НЕ трогаем — это законный инструмент поиска места; правило «после
    находки дочитай файл» относится к дисциплине, а не к механике;
  · файлы вне проекта — пропуск;
  · потоковые и бинарные расширения (.log, .jsonl, .csv, картинки) — пропуск;
  · `... | head -20` (усечение вывода команды, а не чтение файла) — пропуск:
    в сегменте после пайпа нет файла-аргумента.

Известный предел: `cat file | head -20` не ловится — файл и усечение стоят в
разных сегментах. Сторож ловит ПРИВЫЧНОЕ частичное чтение, не намеренный обход.

Штатный обход: PARTIAL_READ_OK=1 в той же команде — когда кусок нужен осознанно
(взглянуть на конкретное место в уже прочитанном файле).

Настройки — константы ниже: MAX_LINES (порог «маленького» файла) и STREAM_EXT.
"""
import json
import os
import re
import sys

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

try:
    from hookutil import strip_heredocs
except Exception:
    def strip_heredocs(command):
        return command

BYPASS_VAR = "PARTIAL_READ_OK"
# Корень проекта — на два уровня выше tools/hooks/. Так сторож работает в любой
# установке, а не только там, где его писали.
HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, "..", ".."))
SCOPE = PROJECT + os.sep

# Ниже этого числа строк файл считается «маленьким»: читать его кусками нечего.
# 1500 строк ≈ 60-80 КБ текста — заведомо помещается в контекст целиком.
MAX_LINES = 1500
# Не считаем строки в заведомо больших файлах — дорого и бессмысленно.
MAX_BYTES = 400_000

# Потоковые и бинарные: их кусками читают по делу (логи, транскрипты, дампы).
STREAM_EXT = {
    ".log", ".jsonl", ".ndjson", ".csv", ".tsv", ".dump", ".sql", ".gz", ".zip",
    ".tar", ".bz2", ".xz", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf",
    ".ico", ".woff", ".woff2", ".ttf", ".mp4", ".zst", ".db", ".sqlite",
}

SEGMENT_SPLIT = re.compile(r"[|;&\n]+")
# sed-скрипт частичного чтения ИМЕННО по номерам строк: '5p', '10,40p', '1,50 p'.
# Скрипты по паттернам ('/начало/,/конец/p') — это поиск секции, не «первые N строк».
SED_RANGE = re.compile(r"^['\"]?\s*\d+\s*(,\s*\d+\s*)?p\s*['\"]?$")
# Опции head/tail, забирающие следующий токен как значение.
OPT_WITH_VALUE = {"-n", "-c", "--lines", "--bytes"}


def file_args(tokens):
    """Аргументы-пути: не флаги и не значения флагов."""
    out, skip = [], False
    for t in tokens:
        if skip:
            skip = False
            continue
        if t in OPT_WITH_VALUE:
            skip = True
            continue
        if t.startswith("-"):
            continue
        out.append(t.strip("'\""))
    return out


def small_file(path):
    """(строк) если это маленький текстовый файл внутри проекта, иначе None."""
    try:
        real = os.path.abspath(os.path.expanduser(path))
    except Exception:
        return None
    if not real.startswith(SCOPE) or not os.path.isfile(real):
        return None
    if os.path.splitext(real)[1].lower() in STREAM_EXT:
        return None
    try:
        if os.path.getsize(real) > MAX_BYTES:
            return None
        with open(real, "rb") as f:
            chunk = f.read(MAX_BYTES)
        if b"\x00" in chunk:            # бинарь без «потокового» расширения
            return None
        lines = chunk.count(b"\n") + 1
    except OSError:
        return None
    return lines if lines < MAX_LINES else None


def find_hit(command):
    """(файл, строк, чем читали) или None."""
    for seg in SEGMENT_SPLIT.split(command):
        tokens = seg.split()
        i = 0
        while i < len(tokens) and re.match(r"^[A-Za-z_]\w*=", tokens[i]):
            i += 1
        if i >= len(tokens):
            continue
        cmd0 = tokens[i].strip("'\"").split("/")[-1]
        rest = tokens[i + 1:]

        if cmd0 in ("head", "tail"):
            if "-f" in rest or "--follow" in rest:   # слежение за файлом — по делу
                continue
            how = cmd0
        elif cmd0 == "sed":
            if "-n" not in rest and not any(t.startswith("-n") for t in rest):
                continue
            if not any(SED_RANGE.match(t) for t in rest):
                continue
            how = "sed -n по номерам строк"
        else:
            continue

        for cand in file_args(rest):
            if cmd0 == "sed" and SED_RANGE.match(cand):
                continue
            n = small_file(cand)
            if n is not None:
                return cand, n, how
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

    command = strip_heredocs(command)

    if re.search(rf"\b{BYPASS_VAR}=1\b", command):
        log_hit("read-fullness-guard", "bypass", "", data.get("session_id", ""))
        sys.exit(0)

    hit = find_hit(command)
    if not hit:
        sys.exit(0)

    path, lines, how = hit
    log_hit("read-fullness-guard", "block", f"{os.path.basename(path)}:{lines}",
            data.get("session_id", ""))

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                f"BLOCK (read-fullness-guard): частичное чтение маленького файла "
                f"({how}).\n"
                f"Файл: {path} — примерно {lines} строк, порог {MAX_LINES}.\n\n"
                f"Читай целиком: cat -n {path}\n\n"
                "Почему: вывод, построенный на первом совпадении, регулярно оказывается "
                "устаревшим — актуальная версия того же факта лежит ниже по файлу. "
                "grep — инструмент поиска места, а не основание вывода. "
                f"Файлы длиннее {MAX_LINES} строк сторож пропускает — там кусок оправдан.\n\n"
                f"Если кусок нужен осознанно — повтори команду, добавив в неё {BYPASS_VAR}=1."
            ),
        }
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
