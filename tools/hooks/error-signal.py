#!/usr/bin/env python3
"""error-signal.py — ловит сигналы об ошибке в работе и копит их для пакетного разбора.

Философия: не тормозить процесс на каждой мелочи.
Сигнал фиксируется СРАЗУ — иначе потом не найти место в транскрипте;
разбирается ПАКЕТОМ — вместе с контуром проверки, четвёртым read-only агентом
рядом с sanitar/auditor-sec/revizor. Единичная ошибка не показывает класс,
выборка показывает.

Хук ничего не разбирает и никого не останавливает. Он только пишет строку
в signals.jsonl с якорем, по которому следователь потом найдёт точное место.

Точки:
  UserPromptSubmit   — владелец указывает на ошибку («ты ошибся», «на самом деле»)
  Stop               — агент признаёт ошибку сам («моя ошибка», «не проверил»)
  PostToolUseFailure — упавший вызов инструмента (payload проверен зондом). Объективный сигнал, не зависящий ни от
                       чьей честности. Идёт в ОТДЕЛЬНЫЙ буфер tool-failures.jsonl,
                       чтобы не разбавлять signals.jsonl: одиночное падение — шум,
                       но серия падений одного вида на пакетном разборе — паттерн
                       (например, раз за разом читается выдуманный путь = assumed).
"""
import json
import os
import re
import sys
from datetime import datetime

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

def _journal(data, env_var, filename):
    """Путь журнала: env-переменная, иначе workspace/incidents/ от корня проекта (cwd)."""
    explicit = os.environ.get(env_var)
    if explicit:
        return explicit
    base = data.get("cwd") or "."
    return os.path.join(base, "workspace", "incidents", filename)


# ── Фильтр происхождения ────────────────────────────────────────────────────
# UserPromptSubmit срабатывает не только на речь владельца: тем же каналом
# приходят отчёты субагентов, системные напоминания, вывод локальных команд.
# Без фильтра хук метит их как «владелец указал на ошибку».
#
# Цена отсутствия, замеренная на практике: из 14 накопленных сигналов настоящими
# оказались три. Шесть ложных — отчёты субагентов, причём три из них породил
# обязательный раздел «Чего не смог проверить» из отчёта самого следователя: чем
# добросовестнее разбор, тем сильнее он забивал вход следующему.
NOT_OWNER_PREFIXES = (
    "<task-notification>",
    "<system-reminder>",
    "<local-command-caveat>",
    "<command-name>",
    "<command-message>",
    "[SYSTEM NOTIFICATION",
)

# ── Указание на ошибку ОТ владельца ─────────────────────────────────────────────
# Узко: только формулировки, где он говорит о НЕВЕРНОСТИ сделанного/сказанного.
# Не ловим слово «ошибка» само по себе — в разговоре про баги оно встречается
# постоянно и означает совсем другое.
OWNER_PATTERNS = [
    (r'\bты (?:ошиб|неправ|не прав)', 'прямое указание на ошибку'),
    (r'\bэто (?:не ?верно|неправильно|не так)\b', 'указание на неверность'),
    (r'\bна самом деле (?:не|это|там|у нас)\b', 'фактическая поправка'),
    (r'\bя (?:же|уже) (?:говорил|сказал|отвечал)\b', 'повтор уже сказанного'),
    (r'\b(?:опять|снова) (?:про|ты|же)\b', 'повтор темы'),
    (r'\bсколько (?:раз|можно)\b', 'раздражение из-за повтора'),
    (r'\bнеправильно (?:понял|посчитал|сделал)\b', 'неверное понимание/расчёт'),
    (r'\bпочему (?:ты )?(?:решил|выдумал|не проверил)\b', 'вопрос об основании'),
]

# ── Признание ошибки САМИМ агентом ──────────────────────────────────────────
SELF_PATTERNS = [
    (r'\b(?:моя|это была моя) ошибка\b', 'прямое признание'),
    (r'\bя (?:ошиб|был неправ|поторопился)', 'признание ошибки'),
    (r'\bне проверил\b', 'признание непроверенного'),
    (r'\bподал .{0,20}как факт\b', 'выдал гипотезу за факт'),
    (r'\bоказал(?:ось|ась|ся) невер', 'вывод оказался неверным'),
    (r'\bисправляю недопонимание\b', 'исправление собственной формулировки'),
    (r'\bвиноват в формулировке\b', 'признание неточности'),
]

# Гасим шум: если рядом стоят эти слова, речь скорее о коде/данных, а не о работе.
CODE_CONTEXT = re.compile(
    r'\b(?:exception|stack ?trace|компилятор|тест(?:ы|ов)? пада|'
    r'ошибка \d{3}|syntax|traceback|exit code)\b', re.I
)



# ── Фильтр исходящего содержимого ───────────────────────────────────────────
# Любая запись в журнал проходит через маскирование. Цитата сообщения может
# содержать что угодно, включая секреты: владелец мог прислать токен, пароль,
# строку подключения. Журнал — файл на диске, значит секретам там не место.
SECRET_RE = [
    (re.compile(r'(github_pat_|ghp_|gho_|ghs_|ghu_|ghr_|glpat-|gldt-|sk-ant-|sk-|xox[baprs]-)[A-Za-z0-9_\-]{8,}'),
     r'\1<ВЫРЕЗАНО>'),
    (re.compile(r'((?:Authorization|Bearer|token|password|passwd|secret|api[_-]?key|PRIVATE-TOKEN)\s*[:=]?\s*)\S{8,}', re.I),
     r'\1<ВЫРЕЗАНО>'),
    (re.compile(r'\b[A-Za-z0-9._%+-]+:[^\s@/]{6,}@[A-Za-z0-9.-]+', ), '<ВЫРЕЗАНО>@host'),
]


def mask_secrets(text):
    for pat, repl in SECRET_RE:
        text = pat.sub(repl, text)
    return text


def quoted_spans(text):
    """Диапазоны цитат: «…», „…“, "…", `…`.

    Совпадение внутри кавычек — это ПЕРЕСКАЗ чужих слов, а не собственное
    утверждение. Без этого в журнал попадают записи, где агент цитирует сам
    механизм («как только ты пишешь „ты ошибся“…») или отчёт цитирует чужую фразу.
    """
    spans = []
    for pat in (r'«[^»]{0,400}»', r'„[^“]{0,400}“', r'"[^"]{0,400}"', r'`[^`]{0,400}`'):
        for m in re.finditer(pat, text, re.S):
            spans.append((m.start(), m.end()))
    return spans


def detect(text, patterns):
    if not text or CODE_CONTEXT.search(text):
        return None
    low = text.lower()
    spans = quoted_spans(text)
    for pat, label in patterns:
        # Перебираем ВСЕ совпадения, а не первое: в одном сообщении может быть
        # и цитата, и собственное указание — терять второе из-за первой нельзя.
        for m in re.finditer(pat, low):
            if any(s <= m.start() and m.end() <= e for s, e in spans):
                continue
            start = max(0, m.start() - 60)
            quote = re.sub(r'\s+', ' ', text[start:m.end() + 90]).strip()
            return label, quote
    return None


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    event = data.get("hook_event_name", "")

    if event == "PostToolUseFailure":
        # Прерывание пользователем — не падение инструмента.
        if data.get("is_interrupt"):
            sys.exit(0)
        ti = data.get("tool_input") or {}
        target = ti.get("file_path") or ti.get("command") or ti.get("path") or ""
        rec = {
            "at": datetime.now().isoformat(timespec="seconds"),
            "tool": data.get("tool_name", ""),
            "target": mask_secrets(str(target))[:200],
            "error": mask_secrets(str(data.get("error", "")))[:300],
            "session": data.get("session_id", ""),
        }
        failures = _journal(data, "TOOL_FAILURES_PATH", "tool-failures.jsonl")
        try:
            os.makedirs(os.path.dirname(failures), exist_ok=True)
            with open(failures, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass
        log_hit("error-signal", "signal", f"tool-failure: {rec['tool']}",
                data.get("session_id", ""))
        sys.exit(0)

    if event == "UserPromptSubmit":
        prompt = data.get("prompt", "")
        # Речь владельца — или пришедшее тем же каналом чужое? Проверяем ДО detect().
        if prompt.lstrip().startswith(NOT_OWNER_PREFIXES):
            hit = detect(prompt, OWNER_PATTERNS)
            if hit:
                # Не выбрасываем молча: пишем в отдельный файл, чтобы было видно,
                # что именно фильтр отсеял и не глушит ли он настоящее.
                rec = {
                    "at": datetime.now().isoformat(timespec="seconds"),
                    "reason": "не речь владельца: " + prompt.lstrip()[:40].split(">")[0] + ">",
                    "label": hit[0],
                    "quote": mask_secrets(hit[1])[:400],
                    "session": data.get("session_id", ""),
                }
                filtered = _journal(data, "ERROR_SIGNALS_FILTERED_PATH",
                                    "signals-filtered.jsonl")
                try:
                    os.makedirs(os.path.dirname(filtered), exist_ok=True)
                    with open(filtered, "a", encoding="utf-8") as f:
                        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                except OSError:
                    pass
                log_hit("error-signal", "filtered", hit[0], data.get("session_id", ""))
            sys.exit(0)
        hit = detect(prompt, OWNER_PATTERNS)
        source = "владелец указал"
    elif event in ("Stop", "SubagentStop"):
        hit = None
        source = "агент признал"

        # Готовый ответ лежит прямо в payload — это надёжнее разбора транскрипта.
        # Парсинг оставлен запасным путём на случай, если поля не окажется.
        direct = data.get("last_assistant_message") or ""
        have_direct = bool(direct.strip())
        if have_direct:
            hit = detect(direct, SELF_PATTERNS)

        # В транскрипт идём ТОЛЬКО если готового поля не было вовсе.
        # Иначе отсутствие признания в свежем ответе подменялось находкой
        # в предыдущем — ложное срабатывание, пойманное тестом.
        tp = data.get("transcript_path")
        if not have_direct and tp and os.path.exists(tp):
            try:
                last_text = ""
                with open(tp, encoding="utf-8", errors="replace") as f:
                    for line in f:
                        try:
                            rec = json.loads(line)
                        except Exception:
                            continue
                        if rec.get("type") != "assistant":
                            continue
                        content = (rec.get("message") or {}).get("content")
                        if isinstance(content, list):
                            text = " ".join(
                                b.get("text", "") for b in content
                                if isinstance(b, dict) and b.get("type") == "text"
                            )
                            # Пустая запись (только tool_use) НЕ затирает найденное:
                            # именно на этом сигнал и терялся.
                            if text.strip():
                                last_text = text
                hit = detect(last_text, SELF_PATTERNS)
            except OSError:
                pass
    else:
        sys.exit(0)

    if not hit:
        sys.exit(0)

    label, quote = hit
    rec = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "source": source,
        "label": label,
        "quote": mask_secrets(quote)[:400],
        "session": data.get("session_id", ""),
        "transcript": data.get("transcript_path", ""),
        "cwd": data.get("cwd", ""),
        "status": "new",
    }
    signals = _journal(data, "ERROR_SIGNALS_PATH", "signals.jsonl")
    try:
        os.makedirs(os.path.dirname(signals), exist_ok=True)
        with open(signals, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass

    log_hit("error-signal", "signal", f"{source}: {label}", data.get("session_id", ""))

    # Тихо: процесс не тормозим, ничего не блокируем, в контекст не лезем.
    sys.exit(0)


if __name__ == "__main__":
    main()
