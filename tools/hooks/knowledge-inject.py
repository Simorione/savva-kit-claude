#!/usr/bin/env python3
"""knowledge-inject.py — впрыск известных фактов в контекст ДО того, как агент ответит.

Зачем: факт, который уже был сказан и проверен, не должен теряться и всплывать
повторным вопросом. Механизм не полагается на память агента: харнесс сам кладёт
актуальные факты в контекст, когда затронута сущность.

Работает на трёх точках (одна и та же логика, разные источники текста):
  UserPromptSubmit  — сообщение человека            → факты по упомянутым сущностям
  PreToolUse/Task   — ТЗ, которое агент даёт субагенту → чтобы субагент не принял пересказ на веру
  PreToolUse/Read|Edit|Grep — путь к файлу          → факты по сущности, которой касаются

Молчит, когда фактов нет. Дедуплицирует: один и тот же ключ не впрыскивается
повторно в пределах сессии (иначе десять чтений файла = десять одинаковых врезок,
и врезки перестают читать).

Известная граница: срабатывает на упоминание строки-триггера, а не на смысл — если
триггер слишком общее слово, возможны ложные срабатывания на совпадение подстроки.
Лечится сужением/уточнением триггеров при добавлении факта (`kb.py add ... --trigger`).
"""
import json
import os
import subprocess
import sys
import hashlib

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

KB = os.environ.get(
    "KB_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "knowledge", "kb.py"),
)
STATE_DIR = os.environ.get("KB_STATE_DIR", "/tmp/kb-inject")


def already_shown(session_id, keys):
    """True → этот набор ключей в этой сессии уже показывали."""
    if not session_id:
        return False
    os.makedirs(STATE_DIR, exist_ok=True)
    path = os.path.join(STATE_DIR, f"{session_id}.seen")
    seen = set()
    if os.path.exists(path):
        seen = set(open(path, encoding="utf-8").read().split())
    fresh = [k for k in keys if k not in seen]
    if not fresh:
        return True
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(fresh) + "\n")
    return False


def extract_text(data):
    """Из какого поля брать текст — зависит от события."""
    ev = data.get("hook_event_name", "")
    if ev == "UserPromptSubmit":
        return data.get("prompt", ""), "сообщение"
    ti = data.get("tool_input") or {}
    tool = data.get("tool_name", "")
    if tool in ("Task", "Agent"):
        return f"{ti.get('prompt','')} {ti.get('description','')}", "поручение субагенту"
    # файловые инструменты: путь + шаблон поиска
    return " ".join(str(ti.get(k, "")) for k in ("file_path", "path", "pattern", "query")), "файл"


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)  # не смогли разобрать вход — молчим, не мешаем работе

    text, origin = extract_text(data)
    if not text or not text.strip():
        sys.exit(0)

    kb = os.path.abspath(KB)
    if not os.path.exists(kb):
        sys.exit(0)

    try:
        res = subprocess.run(
            [sys.executable, kb, "match", text],
            capture_output=True, text=True, timeout=10,
        )
    except Exception:
        sys.exit(0)

    if res.returncode != 0 or not res.stdout.strip():
        sys.exit(0)  # совпадений нет — тишина

    out = res.stdout.strip()
    keys = [ln.strip("[]") for ln in out.splitlines() if ln.startswith("[") and ln.endswith("]")]
    sid = data.get("session_id") or hashlib.sha1(str(data.get("cwd", "")).encode()).hexdigest()[:8]
    if already_shown(sid, keys):
        sys.exit(0)

    log_hit("knowledge-inject", "inject", f"{origin}: {','.join(keys)}", sid)
    context = (
        f"📎 ИЗВЕСТНЫЕ ФАКТЫ по теме (сработало на: {origin}). "
        "Это проверенное знание из реестра — опирайся на него, не переспрашивай и не выводи заново. "
        "Если сегодня факт изменился — не переписывай молча: "
        "`kb.py add <ключ> \"...\" --supersede <id>`, история сохранится.\n\n"
        + out
    )

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": data.get("hook_event_name", "UserPromptSubmit"),
            "additionalContext": context,
        }
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
