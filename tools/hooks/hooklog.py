#!/usr/bin/env python3
"""hooklog.py — единый учёт срабатываний всех хуков системы надёжности.

Зачем: без лога блокировки нигде не фиксируются — частоту ложных срабатываний
нечем измерить, «мёртвые» механизмы находятся только ручным бэктестом, а на
вопрос «проверена ли контрмера временем» честного ответа нет. Лог даёт каждой
контрмере use_count: «7 попаданий, 0 ложных» вместо «прошло N дней тишины».

Использование из хука (Python):
    from hooklog import log_hit
    log_hit("publish-guard", "block", "git push")

Использование из shell-хука:
    hooklog.py hit <hook> <action> [detail]

Просмотр:
    hooklog.py stats [--days N]   сводка по хукам: попадания, последнее, тишина
                                  + список хуков без единого попадания (мёртвые?)

Действия (action): block / bypass / inject / signal / remind.
В detail НЕ передавать команды целиком и секреты — только короткую метку.
Ошибки записи глушатся: учёт никогда не должен ломать сам хук.
"""
import json
import os
import sys
from datetime import datetime, timedelta

STORE = os.environ.get(
    "HOOKLOG_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "hits.jsonl"),
)

# Полный список механизмов, которые ОБЯЗАНЫ здесь отмечаться.
# stats сверяет лог с этим списком: хук без попаданий виден явно.
KNOWN_HOOKS = [
    "publish-guard", "bash-write-guard", "wiki-write-guard", "raw-source-guard",
    "impossibility-guard", "claim-guard", "knowledge-inject", "error-signal",
    "evals-reminder", "dotoshnost-reminder", "report-guard", "digest-reminder",
    "handoff-artifact-guard",
]


def log_hit(hook, action, detail="", session=""):
    rec = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "hook": hook,
        "action": action,
        "detail": str(detail)[:200],
    }
    if session:
        rec["session"] = session
    try:
        with open(STORE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def load():
    if not os.path.exists(STORE):
        return []
    out = []
    with open(STORE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def cmd_stats(argv):
    days = None
    if "--days" in argv:
        days = int(argv[argv.index("--days") + 1])
    recs = load()
    if days is not None:
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()
        recs = [r for r in recs if r.get("at", "") >= cutoff]

    by_hook = {}
    for r in recs:
        by_hook.setdefault(r["hook"], []).append(r)

    period = f"за {days} дн." if days else "за всю историю"
    print(f"СРАБАТЫВАНИЯ ХУКОВ ({period})\n")
    for hook in sorted(by_hook, key=lambda h: -len(by_hook[h])):
        rs = by_hook[hook]
        actions = {}
        for r in rs:
            actions[r["action"]] = actions.get(r["action"], 0) + 1
        acts = ", ".join(f"{a}×{n}" for a, n in sorted(actions.items()))
        last = max(r["at"] for r in rs)
        print(f"  {hook:<22} {len(rs):>4}  ({acts})  последнее: {last[:16]}")

    silent = [h for h in KNOWN_HOOKS if h not in by_hook]
    if silent:
        print(f"\n  ⚠️ БЕЗ ЕДИНОГО ПОПАДАНИЯ: {', '.join(silent)}")
        print("     Ноль попаданий = либо дыры такой нет, либо механизм мёртв.")
        print("     Долгая тишина — повод для пробника, а не для доверия.")
    if not recs:
        print("  (лог пуст)")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "hit":
        if len(sys.argv) < 4:
            sys.exit("hooklog.py hit <hook> <action> [detail] [session]")
        log_hit(sys.argv[2], sys.argv[3],
                sys.argv[4] if len(sys.argv) > 4 else "",
                sys.argv[5] if len(sys.argv) > 5 else "")
    elif cmd == "stats":
        cmd_stats(sys.argv[2:])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
