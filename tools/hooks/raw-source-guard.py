#!/usr/bin/env python3
"""
raw-source-guard — PreToolUse-хук на Write|Edit.

Защищает каталог `raw/source/` — необязательная, но частая конвенция: держать
там неизменяемые ЗЕРКАЛА внешних эталонных репозиториев (референсный код
подрядчика, upstream и т.п.), чтобы не путать их с рабочими копиями в
`workspace/`. Если ты эту конвенцию не используешь — хук просто никогда не
сработает (совпадений по пути не будет).

Дублирует deny-permission на `raw/source/**`, если такой уже стоит в
settings.json. Причина дублирования: у Claude Code исторически была версия, в
которой deny-правила в settings.json игнорировались (см. issue-трекер проекта
anthropics/claude-code). Даже если баг давно пофикшен в твоей версии, цена
ошибки — порча immutable-зеркала эталонных репозиториев — второй независимый
слой защиты дешёвый и оправдан (defense in depth), а не дублирование ради
дублирования.

Правило источника (`method/00-karpathy-insomnia.md`): «raw/ — immutable
источники, никто не редактирует, только добавляем» — для подкаталога
`raw/source/` (полное зеркало, не просто «не редактировать существующее»)
оговорок про легитимный обход НЕТ, поэтому в отличие от publish-guard и
wiki-write-guard здесь СОЗНАТЕЛЬНО НЕТ env-переменной обхода. Если
когда-нибудь понадобится обновить зеркало легитимно — это делается вне Claude
Code (руками/скриптом вне сессии) или временным снятием этой строки из
settings.json, что само по себе требует осознанной правки конфига, а не
однострочного флага.

Путь ищется ПО ПАТТЕРНУ (сегменты `raw` затем `source` подряд), а не по
абсолютному префиксу — так хук работает независимо от того, куда развёрнут
проект и на какой машине.

Ставится как PreToolUse-хук на Write|Edit в settings.json (см. tools/README.md).
"""
import json
import os
import sys

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass


def is_protected_raw_source_path(path):
    if not path:
        return False
    norm = os.path.normpath(path)
    parts = norm.split(os.sep)
    for i in range(len(parts) - 1):
        if parts[i] == "raw" and parts[i + 1] == "source":
            return True
    return False


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if data.get("tool_name") not in ("Write", "Edit"):
        sys.exit(0)

    path = (data.get("tool_input") or {}).get("file_path", "") or ""
    if not is_protected_raw_source_path(path):
        sys.exit(0)

    log_hit("raw-source-guard", "block", os.path.basename(path),
            data.get("session_id", ""))
    reason = (
        "BLOCK (raw-source-guard): raw/source/ — неизменяемое зеркало эталонных "
        "репозиториев (method/00-karpathy-insomnia.md). Правок здесь не бывает никогда, "
        "обхода нет.\n"
        f"Файл: {path}\n\n"
        "Нужная правка делается на рабочей копии в workspace/ (там remote/связь с оригиналом "
        "снята, безопасно для экспериментов)."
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
