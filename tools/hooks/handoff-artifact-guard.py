#!/usr/bin/env python3
"""handoff-artifact-guard.py — не отдавать владельцу исполняемый артефакт без проверки.

Закрывает механику, которую прочие сторожа не видят: **исходящий исполняемый артефакт
никем не проверяется**. Все прочие сторожа смотрят на то, что агент делает сам (PreToolUse
на Bash, запись в вики, обращения к API). Действие, ДЕЛЕГИРОВАННОЕ человеку — ссылка, которую
он нажмёт, — не попадает ни под один из них: оно пришло из результата инструмента и ушло в
текст сообщения, минуя shell целиком.

Портрет провала: план был «создам merge request через API» — там целевая ветка задаётся
машинным полем; путь через API отпал; способ молча подменился на «вот ссылка, нажми»; гарантия
«цель = dev» переехала из машинного поля в прозу сообщения; исполняется URL, а не проза —
хостинг подставил ветку по умолчанию (`main` = прод); человек нажал, возник merge request,
заряженный в прод. Правило «целевая ветка — dev» при этом было произнесено вслух в том же
сообщении — значит уровень «написать правило» исчерпан, нужна механика.

ЧТО ПРОВЕРЯЕТ. В тексте уходящего сообщения ищет ссылки на создание merge/pull request.
Блокирует, если ссылка:
  · не задаёт целевую ветку вовсе → хостинг подставит свою (обычно main), то есть
    НЕЗАДАННЫЙ ПАРАМЕТР ОЗНАЧАЕТ ПРОД;
  · либо задаёт целью main/master → прод в один клик, а его надо согласовать ДО нажатия.
Вторая ветка проверки добавлена сознательно: сторож, который обходится тем, что опасное
значение написано явно, — не сторож.

fail-open: при любой внутренней ошибке молчит и пропускает. Цена ложной блокировки ответа
выше цены пропущенной ссылки — но только потому, что ссылка всё же требует действия человека,
а не выполняется сама.
"""
import json
import re
import sys
from urllib.parse import unquote

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

# Ссылка на создание merge/pull request. Квадратные скобки в ХВОСТЕ разрешены: сырой
# параметр merge_request[target_branch]=dev иначе обрезался бы на «[», теряя цель.
MR_LINK = re.compile(r"https?://[^\s<>()'\"]*merge_requests/new[^\s<>()'\"]*",
                     re.IGNORECASE)

# Целевая ветка: сырой вид, urlencoded и вариант в квадратных скобках.
TARGET_PARAM = re.compile(r"(target_branch|%5Btarget_branch%5D|\[target_branch\])\s*=\s*([^&\s]+)",
                          re.IGNORECASE)

PROD_BRANCHES = {"main", "master"}


def verdict(url):
    """('ok'|'no-target'|'prod', имя ветки или '') для одной ссылки."""
    matches = TARGET_PARAM.findall(url)
    if not matches:
        return "no-target", ""
    # При дубле параметра сервер берёт ПОСЛЕДНЕЕ значение — берём его и мы, иначе
    # target_branch=dev&target_branch=main прошёл бы как dev. unquote раскрывает
    # процент-кодировку (напр. %6dain → main) — обход кодировкой закрыт.
    raw = matches[-1][1]
    branch = unquote(raw).strip().lower()
    if branch in PROD_BRANCHES:
        return "prod", branch
    return "ok", branch


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if data.get("stop_hook_active"):
        sys.exit(0)                       # уже блокировали в этом ходе

    text = data.get("last_assistant_message") or ""
    if not text.strip():
        sys.exit(0)

    try:
        links = MR_LINK.findall(text)
    except Exception:
        sys.exit(0)
    if not links:
        sys.exit(0)

    bad = []
    for url in links:
        state, branch = verdict(url)
        if state != "ok":
            bad.append((state, branch, url))

    if not bad:
        sys.exit(0)                       # цель задана и это не прод — пропускаем

    no_target = [b for b in bad if b[0] == "no-target"]
    prod = [b for b in bad if b[0] == "prod"]

    parts = ["⛔ ИСХОДЯЩИЙ АРТЕФАКТ НЕ ПРОВЕРЕН. В сообщении есть ссылка на создание "
             "merge request, по которой владелец нажмёт, — а её содержимое расходится с "
             "правилом выката (ветка → тест-стенд, на прод — явное согласие ДО нажатия)."]

    if no_target:
        parts.append(
            "\n**Целевая ветка не задана** (%d шт.). Хостинг подставит ветку по "
            "умолчанию — обычно `main`, то есть НЕЗАДАННЫЙ ПАРАМЕТР ОЗНАЧАЕТ ПРОД. "
            "Допиши в ссылку целевую ветку явно (напр. `&merge_request%%5Btarget_branch%%5D=dev`).\n%s"
            % (len(no_target), "\n".join("  · " + u[:150] for _, _, u in no_target)))

    if prod:
        parts.append(
            "\n**Целевая ветка — прод** (%d шт.). Ссылка ведёт прямо в `main`/`master`; "
            "это допустимо ТОЛЬКО когда согласие владельца на прод уже получено и названо в "
            "этом же сообщении. Если его нет — поменяй цель на тест-ветку.\n%s"
            % (len(prod), "\n".join("  · " + u[:150] for _, _, u in prod)))

    parts.append(
        "\nПочему это ловится хуком, а не памятью: правило «целевая ветка — тест» уже "
        "произносилось в том же сообщении рядом с дефектной ссылкой и всё равно не "
        "применилось. Проверяется артефакт, а не намерение."
    )

    log_hit("handoff-artifact-guard", "block",
            ",".join(s for s, _, _ in bad), data.get("session_id", ""))
    print(json.dumps({"decision": "block", "reason": "\n".join(parts)},
                     ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
