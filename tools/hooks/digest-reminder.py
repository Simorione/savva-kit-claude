#!/usr/bin/env python3
"""digest-reminder.py — недельный дайджест системы надёжности (UserPromptSubmit).

Замыкает контур «сбор → чтение → решение». Лог срабатываний, журналы сигналов
и сроки пересмотра фактов собираются механикой — но их чтение держалось на
памяти («посмотрим через неделю»). Это уровень 1, самое слабое звено: записано,
но не прочитано = система выглядит работающей при нулевом эффекте.

Поведение (согласовано с владельцем 2026-07-30):
  · раз в 7 дней, на первом сообщении любой сессии — даже не относящейся к теме:
    «удобного момента» для уборки не существует, момент назначает механика;
  · показывается ОДИН раз, потом молчит неделю (отметка .digest-stamp);
  · если сказать нечего (ни сигналов, ни срабатываний, ни просрочек) — молчит
    совсем, отметка сдвигается: никакого «всё хорошо» ради галочки.

Молчащие сторожа сами по себе дайджест не триггерят (иначе он вечный — у части
сторожей ноль боевых попаданий это норма ранней жизни), но включаются в тело,
когда дайджест уже показывается: «пробник или снять?».
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
STAMP = os.path.join(HERE, ".digest-stamp")
HITS = os.environ.get("HOOKLOG_PATH", os.path.join(HERE, "hits.jsonl"))
KB = os.path.join(HERE, "..", "knowledge", "kb.py")
def incidents_dir(data):
    """env-переменная, иначе workspace/incidents/ от корня проекта (cwd)."""
    explicit = os.environ.get("DIGEST_INCIDENTS_DIR")
    if explicit:
        return explicit
    return os.path.join(data.get("cwd") or ".", "workspace", "incidents")

PERIOD_DAYS = 7

try:
    from hooklog import log_hit, KNOWN_HOOKS
except Exception:
    KNOWN_HOOKS = []
    def log_hit(*a, **k): pass


def jsonl(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    if data.get("hook_event_name") != "UserPromptSubmit":
        sys.exit(0)

    now = datetime.now()
    if os.path.exists(STAMP):
        try:
            last = datetime.fromisoformat(open(STAMP).read().strip())
            if now - last < timedelta(days=PERIOD_DAYS):
                sys.exit(0)
        except ValueError:
            pass  # битая отметка — считаем, что срок вышел

    cutoff = (now - timedelta(days=PERIOD_DAYS)).isoformat()

    # 1. Сигналы к разбору
    inc = incidents_dir(data)
    new_signals = [r for r in jsonl(os.path.join(inc, "signals.jsonl"))
                   if r.get("status") == "new"]
    week_failures = [r for r in jsonl(os.path.join(inc, "tool-failures.jsonl"))
                     if r.get("at", "") >= cutoff]

    # 2. Срабатывания за период (block/bypass — предмет решений; inject — фон)
    hits = [r for r in jsonl(HITS) if r.get("at", "") >= cutoff]
    actionable = [r for r in hits if r.get("action") in ("block", "bypass")]
    ever_hit = {r.get("hook") for r in jsonl(HITS)}

    # 3. Просроченные факты
    overdue = 0
    kb = os.path.abspath(KB)
    if os.path.exists(kb):
        try:
            res = subprocess.run([sys.executable, kb, "review"],
                                 capture_output=True, text=True, timeout=10)
            overdue = res.stdout.count("review_after=")
        except Exception:
            pass

    if not (new_signals or week_failures or actionable or overdue):
        # Чистая неделя — молчим, отметка сдвигается.
        try:
            open(STAMP, "w").write(now.isoformat(timespec="seconds"))
        except OSError:
            pass
        sys.exit(0)

    lines = []
    if new_signals or week_failures:
        lines.append(f"• Сигналы к разбору: {len(new_signals)} неразобранных в signals.jsonl"
                     + (f", {len(week_failures)} упавших вызовов за неделю" if week_failures else "")
                     + " → предложить пакетный разбор или отложить осознанно.")
    if actionable:
        per_hook = {}
        for r in actionable:
            k = f"{r['hook']}:{r['action']}"
            per_hook[k] = per_hook.get(k, 0) + 1
        summary = ", ".join(f"{k}×{v}" for k, v in sorted(per_hook.items()))
        lines.append(f"• Срабатывания за 7 дней: {summary} → по каждому блоку: настоящий или ложный?")
    silent = [h for h in KNOWN_HOOKS if h not in ever_hit]
    if silent:
        lines.append(f"• Молчат за всю историю: {', '.join(silent)} → пробник или снять?")
    if overdue:
        lines.append(f"• Просроченных фактов в реестре: {overdue} (kb.py review) → перепроверить и продлить/заменить.")

    try:
        open(STAMP, "w").write(now.isoformat(timespec="seconds"))
    except OSError:
        pass
    log_hit("digest-reminder", "remind",
            f"signals={len(new_signals)} hits={len(actionable)} overdue={overdue}",
            data.get("session_id", ""))

    context = (
        "📊 НЕДЕЛЬНЫЙ ДАЙДЖЕСТ СИСТЕМЫ НАДЁЖНОСТИ (показывается раз в 7 дней, "
        "затем молчит). Покажи владельцу ПЕРВОЙ СТРОКОЙ ответа — одной-двумя фразами, "
        "с предложением решения по каждому пункту; затем занимайся его текущим вопросом.\n\n"
        + "\n".join(lines)
    )
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": context,
        }
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
