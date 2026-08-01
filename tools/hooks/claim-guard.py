#!/usr/bin/env python3
"""claim-guard.py — не отпускать суждение об артефакте, если артефакт не открывали.

Закрывает частый класс отказа: «суждение об артефакте выдано раньше,
чем открыт источник».

Портрет провала: ход, в котором агент утверждает о свойствах
инструмента, содержит НОЛЬ вызовов инструментов. Паспорт инструмента при этом
лежит в реестре знаний и не открыт. Точки перехвата между «прочитал вопрос» и
«ответил» не существует — но событие Stop умеет вернуть управление ПОСЛЕ того,
как ответ сформирован, и ДО того, как он уйдёт владельцу. Проверено пробником:
блокировка работает, payload содержит `last_assistant_message` и `stop_hook_active`.

СРАБАТЫВАЕТ ТОЛЬКО ПРИ ДВУХ УСЛОВИЯХ СРАЗУ:
  1. в ответе упомянута сущность, на которую в реестре есть паспорт;
  2. в этом ходе не было НИ ОДНОГО вызова инструментов.
Одно упоминание без второго условия — это разговор о теме, а не суждение
о свойствах: такой ход проходит молча.

Защиты от превращения в помеху (Stop-хук опаснее прочих — он блокирует саму
возможность ответить):
  · `stop_hook_active` — харнесс сам гасит повтор;
  · дедупликация: одна сущность беспокоит один раз за сессию;
  · срабатывает только на сущности из реестра, а их единицы, не сотни;
  · при любой внутренней ошибке — молчит и пропускает (fail-open здесь верен:
    цена ложной блокировки ответа выше цены пропущенного суждения).
"""
import json
import os
import subprocess
import sys

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

KB = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                  "..", "knowledge", "kb.py")
STATE_DIR = os.environ.get("CLAIM_GUARD_STATE", "/tmp/claim-guard")


def already_warned(session, keys):
    """True → про эти сущности в этой сессии уже предупреждали."""
    if not session:
        return False
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        path = os.path.join(STATE_DIR, f"{session}.seen")
        seen = set()
        if os.path.exists(path):
            seen = set(open(path, encoding="utf-8").read().split())
        fresh = [k for k in keys if k not in seen]
        if not fresh:
            return True
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(fresh) + "\n")
        return False
    except OSError:
        return True          # не смогли отследить — лучше промолчать


# Ответ на вопрос хука всегда лежит в ХВОСТЕ транскрипта (текущий ход), а файл
# растёт до сотен МБ. Чтение его целиком в память на каждом Stop даёт пик RSS
# в сотни МБ — реальный кандидат в OOM. Поэтому читаем только хвост файла.
TAIL_BYTES = 4 * 1024 * 1024


def tool_calls_in_turn(transcript_path):
    """Сколько вызовов инструментов было после последнего сообщения человека."""
    if not transcript_path or not os.path.exists(transcript_path):
        return None                      # не смогли определить → не блокируем
    try:
        size = os.path.getsize(transcript_path)
        with open(transcript_path, "rb") as f:
            if size > TAIL_BYTES:
                f.seek(size - TAIL_BYTES)
                f.readline()             # выравнивание на границу строки
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return None

    # Идём с конца до последнего сообщения ЧЕЛОВЕКА (не tool_result).
    calls = 0
    found_human = False
    for line in reversed(tail.splitlines()):
        try:
            rec = json.loads(line)
        except Exception:
            continue
        t = rec.get("type")
        if t == "user":
            if (rec.get("origin") or {}).get("kind") == "human":
                found_human = True
                break
            # tool_result — часть текущего хода, продолжаем
            continue
        if t == "assistant":
            content = (rec.get("message") or {}).get("content")
            if isinstance(content, list):
                calls += sum(1 for b in content
                             if isinstance(b, dict) and b.get("type") == "tool_use")
    if not found_human and size > TAIL_BYTES:
        return None                      # ход длиннее хвоста — не рискуем судить
    return calls


def match_registry(text):
    """Какие паспорта реестра сработали на этом тексте."""
    kb = os.path.abspath(KB)
    if not os.path.exists(kb):
        return "", []
    try:
        res = subprocess.run([sys.executable, kb, "match", text],
                             capture_output=True, text=True, timeout=10)
    except Exception:
        return "", []
    if res.returncode != 0 or not res.stdout.strip():
        return "", []
    out = res.stdout.strip()
    keys = [ln.strip("[]") for ln in out.splitlines()
            if ln.startswith("[") and ln.endswith("]")]
    return out, keys


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if data.get("stop_hook_active"):
        sys.exit(0)                       # уже блокировали в этом ходе

    answer = data.get("last_assistant_message") or ""
    if not answer.strip():
        sys.exit(0)

    calls = tool_calls_in_turn(data.get("transcript_path"))
    if calls is None or calls > 0:
        sys.exit(0)                       # инструменты вызывались — опора была

    passports, keys = match_registry(answer)
    if not keys:
        sys.exit(0)                       # про эти сущности реестр ничего не знает

    if already_warned(data.get("session_id", ""), keys):
        sys.exit(0)

    log_hit("claim-guard", "block", ",".join(keys), data.get("session_id", ""))
    print(json.dumps({
        "decision": "block",
        "reason": (
            "⛔ СУЖДЕНИЕ БЕЗ ОПОРЫ. В этом ходе ты не вызвал ни одного инструмента, "
            "но написал об артефактах, на которые в реестре есть проверенные факты.\n\n"
            f"{passports}\n\n"
            "Сверь написанное с этими фактами. Если ответ им противоречит — исправь. "
            "Если факты устарели — не переписывай молча: "
            "`kb.py add <ключ> \"...\" --supersede <id>`, история сохранится. "
            "Если утверждение выходит за пределы паспорта — открой источник и проверь, "
            "прежде чем отвечать.\n\n"
            "Про эту сущность повторно не побеспокою — предупреждение одно на сессию."
        ),
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
