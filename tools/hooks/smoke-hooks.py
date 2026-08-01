#!/usr/bin/env python3
"""smoke-hooks.py — прогон всех зарегистрированных хуков «как их зовёт харнес».

Зачем: сторож можно установить и зарегистрировать, но он будет мёртв — например
файл создан без бита исполнения, и харнес получает Permission denied на каждом
событии. Ручной запуск `python3 <хук>` этого НЕ ловит (интерпретатор игнорирует
бит +x), а харнес вызывает `sh -c '<хук>'`. Этот смоук воспроизводит именно вызов
харнеса и падает, если хоть один зарегистрированный хук не запускается.

Что проверяет для каждого хука из settings.json:
  · файл существует и исполняем;
  · запуск через sh -c с пустым payload ({}) завершается кодом 0 или 2 —
    126/127 = не исполняем/не найден, прочее с Traceback = хук падает;
  · заодно перечисляет сирот в tools/hooks/ (лежит, но нигде не зарегистрирован).

Запуск из корня проекта: python3 tools/hooks/smoke-hooks.py  (exit 1 при провале).
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, "..", ".."))
SETTINGS = [os.path.join(PROJECT, ".claude", "settings.json")]
# Не хуки харнеса: библиотеки, git-хук (другой контракт запуска), сам смоук.
NOT_HARNESS = {"hooklog.py", "hookutil.py", "pre-commit-guard.sh", "smoke-hooks.py"}


def collect_commands():
    cmds = {}
    for path in SETTINGS:
        try:
            with open(path, encoding="utf-8") as f:
                cfg = json.load(f)
        except OSError:
            continue
        except ValueError as e:
            print(f"FAIL   {path}: битый JSON ({e}) — ВСЕ хуки этого файла мертвы")
            cmds.setdefault("__broken__", []).append(path)
            continue
        for event, groups in (cfg.get("hooks") or {}).items():
            for group in groups:
                for h in group.get("hooks", []):
                    if h.get("type") == "command":
                        cmds.setdefault(h["command"], []).append(event)
    return cmds


def main():
    cmds = collect_commands()
    broken = "__broken__" in cmds
    cmds.pop("__broken__", None)
    fails = []

    for cmd, events in sorted(cmds.items()):
        tag = f"{os.path.basename(cmd)} [{','.join(sorted(set(events)))}]"
        if not os.path.isfile(cmd):
            print(f"FAIL   {tag}: файла нет")
            fails.append(tag)
            continue
        if not os.access(cmd, os.X_OK):
            print(f"FAIL   {tag}: не исполняем (chmod +x)")
            fails.append(tag)
            continue
        try:
            p = subprocess.run(["sh", "-c", cmd], input="{}", text=True,
                               capture_output=True, timeout=30)
        except subprocess.TimeoutExpired:
            print(f"FAIL   {tag}: висит >30с на пустом payload")
            fails.append(tag)
            continue
        if p.returncode in (126, 127):
            print(f"FAIL   {tag}: exit={p.returncode} (не запускается как у харнеса)")
            fails.append(tag)
        elif "Traceback" in p.stderr:
            print(f"FAIL   {tag}: exit={p.returncode}, Traceback на пустом payload")
            fails.append(tag)
        elif p.returncode not in (0, 2):
            print(f"WARN   {tag}: exit={p.returncode} (не 0/2 — проверь контракт)")
        else:
            print(f"OK     {tag}: exit={p.returncode}")

    registered = {os.path.basename(c) for c in cmds}
    if os.path.isdir(HERE):
        orphans = [f for f in sorted(os.listdir(HERE))
                   if (f.endswith(".py") or f.endswith(".sh"))
                   and f not in NOT_HARNESS and f not in registered]
        for f in orphans:
            print(f"WARN   {f}: лежит в tools/hooks/, но не зарегистрирован в settings.json")

    print()
    if fails or broken:
        print(f"ИТОГ: {len(fails)} провалов — сторожа НЕ в строю.")
        sys.exit(1)
    print("ИТОГ: все зарегистрированные хуки запускаются.")
    sys.exit(0)


if __name__ == "__main__":
    main()
