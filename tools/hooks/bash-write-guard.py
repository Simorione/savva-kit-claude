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
# Раньше требовался ведущий «/» — относительные формы (echo >> wiki/index.md,
# sed -i ... raw/source/x) проходили насквозь, хотя ровно они приведены в
# докстринге как мотивирующие примеры. (?<![\w.-]) режет ведущий слэш ИЛИ начало
# слова; (?![\w.-]) отсекает соседей: wiki-drafts, raw/sources, my-wiki.
PROTECTED = [
    (re.compile(r'(?<![\w.-])raw/source(?![\w.-])'), 'raw/source — неизменяемое зеркало', False),
    (re.compile(r'(?<![\w.-])wiki(?![\w.-])'),       'wiki/ — пишет только wiki-maintainer', True),
]

# Операции, которые МЕНЯЮТ файл. Чтение (cat/grep/less/head) сюда не входит.
#
# Операция и путь сопоставляются В ОДНОМ сегменте команды (между |;&/переводами
# строк), а не «где-то в команде»: иначе блокируется чтение ИЗ wiki (cp wiki/x
# /tmp), «cat wiki/x | tee /tmp/y» и find+echo со словом «install» в данных —
# ложные срабатывания.
SEGMENT_SPLIT = re.compile(r'[|;&\n]+')

# Достаточно пути в том же сегменте: операция уничтожает/меняет ЛЮБОЙ свой аргумент
# (mv и rm разрушают и источник, поэтому mv здесь, а не в OPS_DEST).
# perl -i / patch / git apply / find -delete / ed добавлены потому, что равноценны
# sed -i: он ловился, а эти перезаписи — нет.
OPS_ANY = [
    (re.compile(r'\bsed\b[^\n]*\s-\w*i'), 'sed -i'),
    (re.compile(r'\bperl\b[^\n]*\s-\w*i'), 'perl -i'),
    (re.compile(r'\b(rm|mv|truncate|dd|shred)\b'), 'удаляющая/переносящая операция'),
    (re.compile(r'\btee\b'), 'tee'),
    (re.compile(r'\b(chmod|chown)\b'), 'смена прав/владельца'),
    (re.compile(r'\bgit\b[^\n]*\b(checkout|restore|clean|reset|apply)\b'), 'git-операция, меняющая файлы'),
    (re.compile(r'\bpatch\b'), 'patch'),
    (re.compile(r'\bfind\b[^\n]*-delete\b'), 'find -delete'),
    (re.compile(r'\b(ed|ex)\b[^\n]*-\w*s'), 'ed/ex-скрипт'),
]

# Опасны только когда защищённый путь — НАЗНАЧЕНИЕ (последний аргумент):
# «cp ИЗ wiki в /tmp» — легитимное чтение.
OPS_DEST = re.compile(r'\b(cp|install|ln)\b')

PYTHON_WRITE = re.compile(r'\bpython3?\b[\s\S]*?open\([^)]*[\'"]w')

# Известный предел регэксп-сторожа: путь, спрятанный в переменной (d=.../wiki;
# >$d/x), сцепленный через xargs, или разбитый кавычками (wi''ki) — НЕ ловится,
# распознавание идёт по сырой строке до раскрытия шелла. Это НАМЕРЕННЫЙ обход, а
# сторож ловит СЛУЧАЙНЫЙ (агент пишет относительный путь по естественной привычке).
# Второй слой для raw/source — deny-permission харнеса в settings.json; он не
# обходится подстановкой пути.

# ── Read-only агенты контура ─────────────────────────────────────────────────
# У sanitar/revizor/sledovatel/auditor-sec нет Write/Edit «не случайно», но Bash
# им выдан (навигация по коду, git diff) — и через shell запрет обходился.
# Для них блокируем ЛЮБУЮ пишущую операцию вне /tmp. Обхода нет по замыслу:
# субагент не принимает пересказанную авторизацию; файлы по итогам контура
# сохраняет оркестратор.
READONLY_AGENTS = {"sanitar", "revizor", "sledovatel", "auditor-sec"}

# Токен-цель разрешена, только если это /tmp/* или /dev/null-семейство.
# ВАЖНО: наивная проверка `if '/tmp' in seg: continue` дырява — любой сегмент,
# лишь УПОМЯНУВШИЙ /tmp, пропускал бы все проверки, и `cp /tmp/x <куда угодно>`
# (в т.ч. поверх самих хуков) прошёл бы. Смотрим ЦЕЛЬ операции, а не факт наличия
# /tmp где-либо в сегменте.
_TMP_OK = re.compile(r'^/tmp(/|$)|^/dev/(null|stdout|stderr)$')
_RO_MUTATORS = re.compile(
    r'\b(sed|perl)\b[^\n]*\s-\w*i'                 # sed -i / perl -i
    r'|\b(rm|mv|truncate|dd|shred|tee|chmod|chown|patch)\b'
    r'|\bgit\b[^\n]*\b(checkout|restore|clean|reset|apply)\b'
    r'|\bfind\b[^\n]*-delete\b'
    r'|\b(ed|ex)\b[^\n]*-\w*s')


def _tok_outside_tmp(tok):
    t = tok.strip('\'"')
    if not t or t.startswith('-'):
        return False
    if '..' in t:            # /tmp/../root/... выходит из /tmp — не разрешаем
        return True
    return not _TMP_OK.match(t)


def readonly_hit(command):
    """Что за пишущая операция ВНЕ /tmp, или None. Для read-only агентов.

    least-privilege: ревьюер вообще ничего не должен писать, кроме временных в
    /tmp, поэтому здесь блок шире, чем в find_hit (там защищены конкретные пути).
    Обфускацию пути (переменная, кавычки) не ловим — та же граница, что у find_hit.
    """
    for seg in SEGMENT_SPLIT.split(command):
        # redirect: цель — токен сразу после > / >> (числовые fd и & исключены)
        for rm in re.finditer(r'(?<![\w&])>>?\s*(?![&|(])(\S+)', seg):
            if _tok_outside_tmp(rm.group(1)):
                return 'перенаправление вывода вне /tmp'
        toks = seg.split()
        i = 0
        while i < len(toks) and re.match(r'^[A-Za-z_]\w*=', toks[i]):
            i += 1
        if i >= len(toks):
            continue
        cmd0 = toks[i].strip('\'"').split('/')[-1]
        args = [t for t in toks[i + 1:] if not t.startswith('-')]
        if cmd0 in ('cp', 'install', 'ln'):
            if args and _tok_outside_tmp(args[-1]):     # цель — последний аргумент
                return 'копирование/линк назначением вне /tmp (%s)' % cmd0
        elif _RO_MUTATORS.search(seg):
            # любой аргумент-путь вне /tmp (у sed/perl первый — выражение, но и оно,
            # если содержит путь вне /tmp, означает запись туда же — блок верен)
            for a in args:
                if _tok_outside_tmp(a) and ('/' in a or re.search(r'\.\w{1,6}$', a)):
                    return 'запись/удаление по пути вне /tmp'
            # мутатор вообще без путей-аргументов (напр. `rm *`) — тоже блок
            if not any('/' in a or re.search(r'\.\w{1,6}$', a) for a in args):
                return 'мутирующая операция без явного /tmp-пути'
    if PYTHON_WRITE.search(command) and not _TMP_OK_ANY(command):
        return 'запись из python'
    return None


def _TMP_OK_ANY(command):
    """True, если python-запись идёт в /tmp (грубо: единственный путь-литерал в /tmp)."""
    paths = re.findall(r'open\(\s*[\'"]([^\'"]+)[\'"]', command)
    return bool(paths) and all(p.startswith('/tmp/') for p in paths)


# Канон strip_heredocs — в hookutil.py (общий для всех сторожей). Фолбэк-тождество:
# без вырезания heredoc'ов сторож судит и данные — возможен ложный блок, но не дыра.
try:
    from hookutil import strip_heredocs
except Exception:
    def strip_heredocs(command):
        return command


def find_hit(command):
    """Возвращает (описание_пути, есть_обход, что_за_операция) или None."""
    for path_re, label, bypassable in PROTECTED:
        if not path_re.search(command):
            continue
        # Redirect должен вести В защищённый путь, а не куда угодно: иначе блокируется
        # любой redirect в команде, где wiki лишь читается (grep wiki/ > /tmp/x) —
        # это ложное срабатывание.
        redirect_re = re.compile(r'>>?\s*\S*' + path_re.pattern)
        segments = SEGMENT_SPLIT.split(command)
        for seg in segments:
            if redirect_re.search(seg):
                return label, bypassable, 'перенаправление вывода'
            if not path_re.search(seg):
                continue
            for op_re, op_name in OPS_ANY:
                if op_re.search(seg):
                    return label, bypassable, op_name
            m = OPS_DEST.search(seg)
            if m:
                tokens = seg.split()
                dest = tokens[-1].strip('\'"') if tokens else ''
                if path_re.search(dest):
                    return label, bypassable, 'файловая операция поверх (%s)' % m.group(1)
        # cd в защищённый каталог + запись по ОТНОСИТЕЛЬНОМУ пути в следующих
        # сегментах: путь спрятан в cwd, в сегменте с операцией его нет
        # (напр. cd .../wiki && echo x >> index.md проходил бы).
        cd_re = re.compile(r'\bcd\b[^\n]*' + path_re.pattern)
        for k, seg in enumerate(segments):
            if not cd_re.search(seg):
                continue
            for later in segments[k + 1:]:
                if re.search(r'>>?\s*(?!\s*/)\S', later):
                    return label, bypassable, 'перенаправление после cd в защищённый каталог'
                for op_re, op_name in OPS_ANY:
                    if op_re.search(later):
                        return label, bypassable, op_name + ' (после cd в защищённый каталог)'
            break
        # python-запись — по всей команде: путь и open('w') могут оказаться в
        # разных строках одного python -c.
        if PYTHON_WRITE.search(command):
            return label, bypassable, 'запись из python'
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

    # Судим по КОМАНДЕ, а не по тексту, который она записывает (см. strip_heredocs).
    command = strip_heredocs(command)

    agent = (data.get("agent_type") or "").strip()
    if agent in READONLY_AGENTS:
        ro = readonly_hit(command)
        if ro:
            log_hit("bash-write-guard", "block-readonly",
                    f"{agent} | {ro}", data.get("session_id", ""))
            print(json.dumps({
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": (
                        f"BLOCK (bash-write-guard): агент «{agent}» — read-only ревьюер, "
                        f"а команда пишет вне /tmp ({ro}).\n\n"
                        "Отсутствие Write/Edit у ревьюеров — не случайность: выводы "
                        "отдаются ТЕКСТОМ в отчёте, файлы по итогам контура сохраняет "
                        "оркестратор (audit trail). Временные файлы можно писать в /tmp. "
                        "Обхода у этого блока нет по замыслу."
                    ),
                }
            }, ensure_ascii=False))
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
