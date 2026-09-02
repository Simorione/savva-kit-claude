#!/usr/bin/env python3
"""agent-prompt-backup.py — снимать бэкап промпта роли ПЕРЕД правкой.

Зачем: метод требует бэкап перед обновлением промпта роли — промпт правится
на живой системе, и откатывать бывает нужно быстро. Правило без механики
держится на памяти, а память в конце сессии занята другим.

Отдельно стоит сказать, КАК такая механика ломается незаметно — набор пришёл
к этому сторожу после разбора собственного мёртвого хука, который выглядел
рабочим полгода:

  1. Он читал переменную окружения с путём файла, которой у хуков нет: payload
     приходит JSON'ом на stdin. Условие никогда не выполнялось.
  2. Он висел на PostToolUse — то есть копировал файл УЖЕ ПОСЛЕ правки. Даже
     заработай переменная, «бэкап» оказался бы копией новой версии.

Не видно этого было потому, что часть `.backup` проставлялась вручную —
отсутствие свежих никого не удивляло. Отсюда правило: у сторожа-страховки
должен быть тест, который проверяет не «запускается», а «срабатывает».

Что делает: на PreToolUse/Edit|Write, если правят файл в `.claude/agents/` или
`.claude/skills/`, копирует ТЕКУЩЕЕ (ещё не изменённое) содержимое в
`<файл>.backup-YYYYMMDD-HHMMSS`. Никогда не блокирует: не смог снять бэкап —
молчит и пропускает правку (fail-open, это страховка, а не гейт).

Один бэкап на файл за сессию: пять правок подряд — одна копия исходного
состояния, а не пять копий промежуточных.
"""
import json
import os
import shutil
import sys
from datetime import datetime

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

STATE_DIR = os.environ.get("PROMPT_BACKUP_STATE", "/tmp/agent-prompt-backup")
WATCHED = (os.sep + ".claude" + os.sep + "agents" + os.sep,
           os.sep + ".claude" + os.sep + "skills" + os.sep)


def already_backed_up(session, path):
    """True → в этой сессии этот файл уже бэкапили."""
    if not session:
        return False
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        marker = os.path.join(STATE_DIR, f"{session}.seen")
        seen = set()
        if os.path.exists(marker):
            seen = set(open(marker, encoding="utf-8").read().splitlines())
        if path in seen:
            return True
        with open(marker, "a", encoding="utf-8") as f:
            f.write(path + "\n")
        return False
    except OSError:
        return True                     # не смогли отследить — лучше не плодить копии


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if data.get("tool_name") not in ("Edit", "Write", "NotebookEdit"):
        sys.exit(0)

    ti = data.get("tool_input") or {}
    path = ti.get("file_path") or ti.get("notebook_path") or ""
    if not path:
        sys.exit(0)

    real = os.path.abspath(path)
    if not any(w in real for w in WATCHED):
        sys.exit(0)
    if ".backup" in os.path.basename(real):
        sys.exit(0)                     # правят сам бэкап — копировать нечего
    if not os.path.isfile(real):
        sys.exit(0)                     # создают новый промпт — бэкапить нечего

    if already_backed_up(data.get("session_id", ""), real):
        sys.exit(0)

    # Штамп с точностью до секунды: два бэкапа одного файла в одну секунду (разные
    # сессии, быстрый прогон) дали бы одно имя, и второй затёр бы первый — то есть
    # страховка уничтожила бы собственную предыдущую копию. Поймано тестом.
    base = f"{real}.backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    dst, n = base, 2
    while os.path.exists(dst):
        dst = f"{base}-{n}"
        n += 1
    try:
        shutil.copy2(real, dst)
        log_hit("agent-prompt-backup", "backup", os.path.basename(dst),
                data.get("session_id", ""))
        # Сообщение идёт в stderr как обратная связь агенту, exit 0 — не блокируем.
        print(f"📋 agent-prompt-backup: снят бэкап промпта перед правкой → "
              f"{os.path.basename(dst)}", file=sys.stderr)
    except OSError:
        pass                            # fail-open: страховка не должна мешать работе

    sys.exit(0)


if __name__ == "__main__":
    main()
