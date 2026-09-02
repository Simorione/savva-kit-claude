#!/usr/bin/env python3
"""install-hooks.py — регистрирует хуки кита в .claude/settings.json проекта.

Зачем: до этого установщик печатал «впиши сам» — то есть главная механика
набора отгружалась инструкцией, а инструкции забываются. Теперь регистрация
сама является механикой: идемпотентный merge, ничего не затирает.

Использование:  install-hooks.py /path/to/project

Поведение:
  · settings.json нет — создаётся с одними хуками;
  · settings.json есть — недостающие хуки ДОБАВЛЯЮТСЯ; существующие записи
    (чужие хуки, permissions, любые другие ключи) не трогаются;
  · повторный запуск ничего не меняет (сверка по пути команды);
  · перед изменением делается бэкап settings.json.bak-<время>.
"""
import json
import os
import sys
from datetime import datetime

# Событие → матчер (None = без матчера) → скрипты из tools/hooks/.
HOOKS_LAYOUT = [
    ("PreToolUse", "Bash", ["publish-guard.py", "bash-write-guard.py",
                            "read-fullness-guard.py", "write-freshness-guard.py"]),
    ("PreToolUse", "Edit|Write", ["wiki-write-guard.py", "raw-source-guard.py",
                                  "impossibility-guard.py", "agent-prompt-backup.py"]),
    ("PreToolUse", "Task|Read|Grep", ["knowledge-inject.py"]),
    ("PostToolUse", "Edit|Write", ["evals-reminder.sh", "dotoshnost-reminder.sh"]),
    ("PostToolUseFailure", None, ["error-signal.py"]),
    ("UserPromptSubmit", None, ["knowledge-inject.py", "error-signal.py", "digest-reminder.py"]),
    ("Stop", None, ["error-signal.py", "claim-guard.py", "handoff-artifact-guard.py",
                    "decisions-log-guard.py"]),
    ("SubagentStop", None, ["report-guard.py", "handoff-artifact-guard.py"]),
]


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: install-hooks.py /path/to/project")
    target = os.path.abspath(sys.argv[1])
    hooks_dir = os.path.join(target, "tools", "hooks")
    if not os.path.isdir(hooks_dir):
        sys.exit(f"install-hooks: нет {hooks_dir} — сначала разверни tools/")

    settings_path = os.path.join(target, ".claude", "settings.json")
    settings = {}
    if os.path.exists(settings_path):
        try:
            settings = json.load(open(settings_path, encoding="utf-8"))
        except Exception as e:
            sys.exit(f"install-hooks: {settings_path} не разбирается ({e}) — "
                     "поправь файл руками, автоматически не трогаю")

    hooks_cfg = settings.setdefault("hooks", {})
    added = []

    for event, matcher, scripts in HOOKS_LAYOUT:
        groups = hooks_cfg.setdefault(event, [])
        # Найти/создать группу с нужным матчером.
        group = None
        for g in groups:
            if g.get("matcher") == matcher or (matcher is None and "matcher" not in g):
                group = g
                break
        if group is None:
            group = {"hooks": []}
            if matcher is not None:
                group["matcher"] = matcher
            groups.append(group)
        existing = {h.get("command", "") for h in group.setdefault("hooks", [])}
        for script in scripts:
            cmd = os.path.join(hooks_dir, script)
            if not os.path.exists(cmd):
                print(f"   ⚠️ пропущен {script}: файла нет в tools/hooks/")
                continue
            if cmd in existing:
                continue
            group["hooks"].append({"type": "command", "command": cmd})
            added.append(f"{event}({matcher or '*'}): {script}")

    if not added:
        print("==> Хуки уже зарегистрированы — settings.json не изменён")
        return

    os.makedirs(os.path.dirname(settings_path), exist_ok=True)
    if os.path.exists(settings_path):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        os.replace(settings_path, f"{settings_path}.bak-{stamp}")
        print(f"   (бэкап: {settings_path}.bak-{stamp})")
    with open(settings_path, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"==> Зарегистрировано хуков: {len(added)} → {settings_path}")
    for a in added:
        print(f"   + {a}")


if __name__ == "__main__":
    main()
