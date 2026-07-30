#!/usr/bin/env python3
"""
wiki-write-guard — PreToolUse-хук на Write|Edit.

Главный инвариант метода (`method/00-karpathy-insomnia.md`, `CLAUDE.md`): в `wiki/`
пишет ТОЛЬКО роль wiki-maintainer. Блокирует Write/Edit в любой каталог `wiki/`
(корневой и проектные, если пространство фрактально повторяет 4-слойку внутри
подпроектов), если вызов пришёл НЕ от субагента wiki-maintainer.

Как отличаем вызывающего: Claude Code передаёт в hook input поле `agent_type`,
когда вызов идёт ИЗНУТРИ субагента (имя = `name` из frontmatter агента). Поле
ПОЛНОСТЬЮ ОТСУТСТВУЕТ, когда пишет основная сессия (оркестратор напрямую) — это
тоже трактуется как "не wiki-maintainer" и блокируется, что и является главной
целью хука (оркестратор регулярно писал бы в wiki/ мимо агента, если бы не хук).

Известное ограничение: если Claude Code этой версии почему-то НЕ передаёт
agent_type для какого-то пути вызова субагента — легитимный wiki-maintainer
будет ошибочно заблокирован. Это надо проверить одним живым смок-тестом после
активации (см. RELEASING.md), а не считать гарантией только по документации.

Ставится как PreToolUse-хук на Write|Edit в settings.json (см. tools/README.md).
"""
import json
import os
import sys

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

WIKI_MAINTAINER = "wiki-maintainer"
# Исключений по умолчанию нет: если хочешь дать шаблону вики (напр.
# templates/project-skeleton/wiki/) особый статус — впиши сегмент сюда осознанно.
EXEMPT_SEGMENTS = set()


def is_protected_wiki_path(path):
    if not path:
        return False
    norm = os.path.normpath(path)
    parts = norm.split(os.sep)
    if "wiki" not in parts:
        return False
    if EXEMPT_SEGMENTS & set(parts):
        return False
    return True


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if data.get("tool_name") not in ("Write", "Edit"):
        sys.exit(0)

    path = (data.get("tool_input") or {}).get("file_path", "") or ""
    if not is_protected_wiki_path(path):
        sys.exit(0)

    agent_type = data.get("agent_type")  # отсутствует у основной сессии

    if agent_type == WIKI_MAINTAINER:
        sys.exit(0)

    who = agent_type if agent_type else "основная сессия (не субагент)"
    log_hit("wiki-write-guard", "block", f"{who} -> {os.path.basename(path)}",
            data.get("session_id", ""))
    reason = (
        f"BLOCK (wiki-write-guard): запись в wiki/ разрешена ТОЛЬКО роли "
        f"«{WIKI_MAINTAINER}» (главный инвариант метода — CLAUDE.md/00-karpathy-insomnia.md).\n"
        f"Кто пытается писать: {who}\n"
        f"Файл: {path}\n\n"
        "Подготовь/поправь черновик в workspace/ (или workspace/wiki-drafts/), а перенос "
        f"в wiki/ поручи субагенту {WIKI_MAINTAINER} через Task — никаких прямых правок "
        "мимо него, даже мелких."
    )
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))
    sys.exit(0)


if __name__ == "__main__":
    main()
