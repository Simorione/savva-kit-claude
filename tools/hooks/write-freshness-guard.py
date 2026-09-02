#!/usr/bin/env python3
"""write-freshness-guard.py — вернуть перезапись существующих файлов на путь Write/Edit.

Зачем: у инструментов Write/Edit есть сверка свежести — харнесс отказывает со
словами «файл изменён с момента чтения, перечитай», и это ловит правку, внесённую
другой сессией или другим агентом. У `cat > file`, `tee`, `cp` поверх такой
сверки НЕТ вообще: команда молча кладёт содержимое поверх чужих изменений, а
агент остаётся с устаревшей картиной файла в контексте.

Прецедент, ради которого сторож написан: предупреждение «ветка ушла вперёд»,
вписанное в файл-хендофф соседней сессией, было стёрто перезаписью через Bash —
ПОСЛЕ того, как харнесс отказал в перезаписи через Write и прямо потребовал
перечитать файл. Между отказом и обходом меньше минуты; через сутки работа пошла
от устаревшей базы. Отдельно эту дыру закрывает bash-write-guard (только для
файлов-опор) — здесь защита распространена на любой существующий текстовый файл
проекта.

Что блокирует: ПОЛНУЮ перезапись СУЩЕСТВУЮЩЕГО текстового файла — `> файл`,
`tee` без -a, `cp`/`install`/`mv` поверх, `truncate`, `dd of=`, python-запись в
режиме 'w'. Побочный эффект прицельный: Write требует свежего Read, а Read
поднимает файл целиком — то есть чинит и «не дочитал», и «прочитал устаревшее».

Что НЕ трогает:
  · дописывание `>>` — оно ничего не уничтожает;
  · `sed -i` — точечная правка, а не подмена файла целиком;
  · создание НОВОГО файла (пути ещё нет) — сверять нечего;
  · всё вне проекта, включая /tmp и скратчпад;
  · сборочные каталоги (node_modules, dist, build, .git, venv, __pycache__);
  · нетекстовые файлы (архивы, картинки, дампы, .log, .jsonl).

Штатный обход: REGEN_OK=1 в той же команде — для артефактов, которые по замыслу
генерируются целиком (отчёт линтера, сгенерированный перечень, экспорт данных).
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

BYPASS_VAR = "REGEN_OK"
# Корень проекта — на два уровня выше tools/hooks/, как у остальных сторожей.
HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, "..", ".."))
SCOPE = PROJECT + os.sep

# Смысловые файлы: их читают люди и агенты, у них есть «текущая версия».
TEXT_EXT = {
    ".md", ".txt", ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".vue",
    ".java", ".kt", ".json", ".yml", ".yaml", ".sh", ".bash", ".html", ".htm",
    ".css", ".scss", ".sql", ".xml", ".toml", ".ini", ".conf", ".cfg", ".php",
    ".rb", ".go", ".rs", ".env", ".service", ".properties", ".gradle",
}
# Каталоги, где файлы порождаются сборкой — сверять их версии бессмысленно.
BUILD_DIRS = ("/node_modules/", "/dist/", "/build/", "/.git/", "/__pycache__/",
              "/venv/", "/.venv/", "/target/", "/coverage/", "/.next/", "/out/")

SEGMENT_SPLIT = re.compile(r"[|;&\n]+")
# Одиночный `>`: не `>>`, не `2>`, не `>&`.
REDIRECT = re.compile(r"(?<![\w&>])>(?!>)\s*(?![&|(])(\S+)")
DD_OF = re.compile(r"\bdd\b[^\n]*\bof=(\S+)")
PY_WRITE = re.compile(r"open\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"][wx]")
PY_WRITE_TEXT = re.compile(r"Path\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\.write_(text|bytes)")


def overwrite_target(path):
    """True, если это существующий смысловой файл внутри проекта."""
    if not path or path.startswith("-"):
        return False
    real = os.path.abspath(os.path.expanduser(path.strip("'\"")))
    if not real.startswith(SCOPE) or not os.path.isfile(real):
        return False
    if any(d in real for d in BUILD_DIRS):
        return False
    return os.path.splitext(real)[1].lower() in TEXT_EXT


def non_flag_args(tokens):
    out, skip = [], False
    for t in tokens:
        if skip:
            skip = False
            continue
        if t in ("-n", "-c", "--size", "-s"):
            skip = True
            continue
        if t.startswith("-"):
            continue
        out.append(t.strip("'\""))
    return out


def find_hit(command):
    """(файл, чем перезаписывают) или None."""
    for seg in SEGMENT_SPLIT.split(command):
        for m in REDIRECT.finditer(seg):
            if overwrite_target(m.group(1)):
                return m.group(1), "перенаправление `>` поверх существующего файла"

        m = DD_OF.search(seg)
        if m and overwrite_target(m.group(1)):
            return m.group(1), "dd of="

        tokens = seg.split()
        i = 0
        while i < len(tokens) and re.match(r"^[A-Za-z_]\w*=", tokens[i]):
            i += 1
        if i >= len(tokens):
            continue
        cmd0 = tokens[i].strip("'\"").split("/")[-1]
        rest = tokens[i + 1:]
        args = non_flag_args(rest)

        if cmd0 == "tee":
            if "-a" in rest or "--append" in rest:
                continue
            for a in args:
                if overwrite_target(a):
                    return a, "tee без -a"
        elif cmd0 in ("cp", "mv", "install") and len(args) >= 2:
            if overwrite_target(args[-1]):
                return args[-1], f"{cmd0} поверх существующего файла"
        elif cmd0 == "truncate":
            for a in args:
                if overwrite_target(a):
                    return a, "truncate"

    for rx in (PY_WRITE, PY_WRITE_TEXT):
        for m in rx.finditer(command):
            if overwrite_target(m.group(1)):
                return m.group(1), "запись из python в режиме 'w'"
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

    # Судим по команде, а не по тексту, который она записывает.
    command = strip_heredocs(command)

    if re.search(rf"\b{BYPASS_VAR}=1\b", command):
        log_hit("write-freshness-guard", "bypass", "", data.get("session_id", ""))
        sys.exit(0)

    hit = find_hit(command)
    if not hit:
        sys.exit(0)

    path, how = hit
    log_hit("write-freshness-guard", "block", f"{os.path.basename(path)} | {how}",
            data.get("session_id", ""))

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                f"BLOCK (write-freshness-guard): полная перезапись существующего файла "
                f"через Bash — {how}.\n"
                f"Файл: {path}\n\n"
                "Используй Write (или Edit для точечной правки): там работает сверка "
                "«файл изменён с момента чтения», которая ловит правку, внесённую другой "
                "сессией или другим агентом. У `>`, `tee` и `cp` такой сверки нет — они "
                "молча кладут содержимое поверх чужих изменений.\n\n"
                "Дописывание `>>` и точечный `sed -i` не блокируются — они не подменяют файл "
                "целиком. Создание НОВОГО файла тоже свободно.\n\n"
                f"Если файл по замыслу генерируется целиком (отчёт линтера, сводный перечень, "
                f"экспорт) — повтори команду, добавив в неё {BYPASS_VAR}=1."
            ),
        }
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
