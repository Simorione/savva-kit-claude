#!/usr/bin/env python3
"""report-guard.py — отчёт субагента о прогоне сверяется с его действиями.

Закрывает слепую зону: без хука на SubagentStop весь выход субагентов
принимается на веру. Реальный паттерн отказа: исполнитель отчитался «прогнал,
всё зелёное», прогона не было, приёмка поверила словам.

Логика: в финальном сообщении субагента заявлен ПРОГОН («прогнал», «запустил»,
«сборка зелёная», «тесты прошли») — а в его собственном транскрипте нет НИ ОДНОГО
вызова Bash. Значит заявление о результате команд достроено, а не получено.
Блокируем с требованием: реально прогнать или переформулировать в «не проверял».

Осторожность (Stop-семейство блокирует сам ответ, шум здесь дорог):
  · только пары «заявил прогон + ноль Bash» — суждения о коде и файлах не трогаем;
  · формы прошедшего времени («прогнал»), а не планы («нужно прогнать»);
  · отрицание рядом («не прогонял») гасит маркер;
  · stop_hook_active — харнесс гасит повтор;
  · любая внутренняя ошибка → молчим (fail-open, как у claim-guard).

Payload SubagentStop снят зондом: agent_transcript_path,
last_assistant_message, agent_type, stop_hook_active.
"""
import json
import os
import re
import sys

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

# Заявления об ИСПОЛНЕННОМ прогоне. Прошедшее время; инфинитивы не ловим.
RUN_CLAIMS = re.compile(
    r'(прогнал\w{0,2}\b|прогнан\w*|запустил\w{0,2}\b'
    r'|сборк\w+\s+(?:зелён\w+|прошл\w+|успешн\w+)'
    r'|тест\w*\s+(?:зелён\w+|прошл\w+|пройден\w*)'
    r'|(?:vue-tsc|vite\s+build|gradlew?|npm\s+run|pytest|mvn)\b[^.\n]{0,40}?(?:зелён|прош[её]л|успешн|ноль ошибок|без ошибок)'
    r'|вс[её]\s+зелён\w+)',
    re.I)

# Отрицание непосредственно перед маркером: «не прогонял», «ещё не запускал».
NEGATED = re.compile(r'(?:\bне\s+(?:\w+\s+)?|без\s+)$')

# Инструменты, следы которых считаются «что-то реально исполнялось».
RUN_TOOLS = {"Bash", "BashOutput"}


def claimed_run(text):
    for m in RUN_CLAIMS.finditer(text):
        before = text[max(0, m.start() - 25):m.start()].lower()
        if NEGATED.search(before):
            continue
        return m.group(0)
    return None


def bash_calls(transcript_path):
    """Сколько вызовов исполняющих инструментов в транскрипте субагента."""
    if not transcript_path or not os.path.exists(transcript_path):
        return None
    calls = 0
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if rec.get("type") != "assistant":
                    continue
                content = (rec.get("message") or {}).get("content")
                if isinstance(content, list):
                    calls += sum(1 for b in content
                                 if isinstance(b, dict) and b.get("type") == "tool_use"
                                 and b.get("name") in RUN_TOOLS)
    except OSError:
        return None
    return calls


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if data.get("hook_event_name") != "SubagentStop":
        sys.exit(0)
    if data.get("stop_hook_active"):
        sys.exit(0)

    msg = data.get("last_assistant_message") or ""
    if not msg.strip():
        sys.exit(0)

    claim = claimed_run(msg)
    if not claim:
        sys.exit(0)

    calls = bash_calls(data.get("agent_transcript_path"))
    if calls is None or calls > 0:
        sys.exit(0)   # исполнение было (или не смогли проверить) — пропускаем

    log_hit("report-guard", "block",
            f"{data.get('agent_type','?')}: «{claim[:60]}»",
            data.get("session_id", ""))
    print(json.dumps({
        "decision": "block",
        "reason": (
            f"⛔ ОТЧЁТ О ПРОГОНЕ БЕЗ ПРОГОНА — «{claim}».\n\n"
            "В твоём ходе нет ни одного вызова Bash, но финальный отчёт утверждает, "
            "что команда исполнялась и дала результат. Результат прогона нельзя "
            "достроить из ожиданий — так неверные «всё зелёное» доезжают до владельца.\n\n"
            "Сделай одно из двух:\n"
            "  1. РЕАЛЬНО прогони заявленную команду и приложи её вывод;\n"
            "  2. переформулируй честно: «сделано, но не прогонял — требуется проверка».\n\n"
            "Второе стоит одной фразы и не считается провалом. Ложное «зелёное» — считается."
        ),
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
