#!/usr/bin/env python3
"""
publish-guard — PreToolUse-хук на Bash.

Блокирует публикующие команды (git push, git remote add/set-url, glab mr
create/merge, gh pr create/merge, npm publish, docker push) по умолчанию.

Причина: правило «ничего никуда не пушить/публиковать без явного разрешения
владельца на конкретное действие» (CLAUDE.md, метод — `method/06-confirm-before-act.md`)
до сих пор держалось только на памяти агента (вероятностно). Разрешение "ask" на
git push в settings.json пропускается в режимах acceptEdits/auto/dontAsk/bypassPermissions
— хук работает независимо от permission_mode.

Обход (осознанный, не персистентный): добавить В ТУ ЖЕ команду переменную
OWNER_APPROVED_PUBLISH=1 перед опасной подкомандой, например:
  OWNER_APPROVED_PUBLISH=1 git push origin dev
Действует только на этот единственный вызов Bash (новый вызов = новая
проверка). Каждое использование обхода дописывается в publish-guard.log.

Ставится как PreToolUse-хук на Bash в settings.json (см. tools/README.md).
"""
import json
import os
import re
import shlex
import sys
import datetime

try:
    from hooklog import log_hit
except Exception:
    def log_hit(*a, **k): pass

BYPASS_VAR = "OWNER_APPROVED_PUBLISH"
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "publish-guard.log")

GIT_SUB_DANGEROUS = {"push"}
GIT_REMOTE_DANGEROUS = {"add", "set-url"}


def strip_leading_env_and_sudo(tokens):
    """Снимает ведущие VAR=value и sudo/env-обёртки, чтобы найти реальную команду."""
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', t):
            i += 1
            continue
        if t in ("sudo", "env", "nohup"):
            i += 1
            continue
        break
    return tokens[i:]


# Глобальные опции `git`, которые забирают отдельный аргумент-значение
# (иначе после них подкоманда типа `push` не будет найдена и правка
# уйдёт мимо хука — это была реальная дыра до фикса).
GIT_GLOBAL_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}


def git_subcommand_tokens(tokens):
    """Снимает ведущие глобальные опции git (и их значения) и возвращает
    оставшиеся токены, начиная с реальной подкоманды (push/remote/...)."""
    i = 0
    out = []
    while i < len(tokens):
        t = tokens[i]
        if t in GIT_GLOBAL_OPTS_WITH_VALUE:
            i += 2  # опция + её значение
            continue
        if t.startswith("--") and "=" in t:
            i += 1  # вида --git-dir=/path — значение уже внутри токена
            continue
        if t.startswith("-"):
            i += 1  # прочий булев флаг без значения (-p, --no-verify и т.п.)
            continue
        out.append(t)
        i += 1
    return out


def split_subcommands(cmd):
    """Грубое разбиение по операторам оболочки (&&, ||, ;, |, перевод строки).
    Не полноценный shell-парсер — не понимает $(...) вложенности с такими же
    разделителями внутри. Достаточно для типовых однострочных команд."""
    return re.split(r'&&|\|\||[;|\n]', cmd)


def classify(sub):
    """Возвращает (label, matched_text) если подкоманда опасна, иначе None."""
    try:
        tokens = shlex.split(sub, comments=False)
    except ValueError:
        # не смогли распарсить (незакрытые кавычки и т.п.) — не блокируем молча,
        # но это ИЗВЕСТНАЯ ДЫРА: специально сконструированная команда может
        # проскочить мимо разбора. См. секцию "известные дыры" в отчёте.
        return None

    tokens = strip_leading_env_and_sudo(tokens)
    if not tokens:
        return None

    head = tokens[0]

    if head == "git":
        rest = git_subcommand_tokens(tokens[1:])
        if not rest:
            return None
        if rest[0] in GIT_SUB_DANGEROUS:
            return ("git push", sub.strip())
        if rest[0] == "remote" and len(rest) > 1 and rest[1] in GIT_REMOTE_DANGEROUS:
            return (f"git remote {rest[1]}", sub.strip())
        return None

    if head in ("glab", "gh"):
        rest = [t for t in tokens[1:] if not t.startswith("-")]
        kind = "mr" if head == "glab" else "pr"
        if len(rest) >= 2 and rest[0] == kind and rest[1] in ("create", "merge"):
            return (f"{head} {kind} {rest[1]}", sub.strip())
        return None

    if head == "npm":
        rest = [t for t in tokens[1:] if not t.startswith("-")]
        if rest and rest[0] == "publish":
            return ("npm publish", sub.strip())
        return None

    if head == "docker":
        rest = [t for t in tokens[1:] if not t.startswith("-")]
        if rest and rest[0] == "push":
            return ("docker push", sub.strip())
        return None

    return None



def _mask_secrets(text):
    """Вырезать секреты перед записью в лог.

    Аудит-лог обхода нужен, чтобы владелец видел ФАКТ публикации, а не чтобы
    хранить токены. Логировать команду целиком — значит писать секрет в файл,
    что прямо запрещено правилом «секреты только в окружение на лету».
    Дефект найден 2026-07-29: реальный токен утёк в лог при первой же публикации.
    """
    import re as _re
    text = _re.sub(r'(github_pat_|ghp_|gho_|ghs_|ghu_|ghr_|glpat-|gldt-|sk-ant-|sk-|xox[baprs]-)[A-Za-z0-9_\-]{8,}',
                   r'\1<ВЫРЕЗАНО>', text)
    text = _re.sub(r'((?:Authorization|Bearer|token|password|passwd|secret|api[_-]?key)\s*[:=]?\s*)\S{8,}',
                   r'\1<ВЫРЕЗАНО>', text, flags=_re.I)
    return text


# Страховочная проверка по СЫРОЙ строке — fail-closed.
# Дефект 2026-07-29: разбор режет команду по «;» без учёта кавычек, поэтому
# `git -c credential.helper='!f(){ ...; ...; };f' push` разваливался на куски,
# git переставал быть началом подкоманды, и хук молча пропускал реальный push.
# Две публикации прошли мимо сторожа. Принцип теперь: при малейшем совпадении
# в сыром тексте — блокируем. Ложная блокировка дешевле пропущенной публикации,
# и у неё есть штатный обход маркером.
RAW_FALLBACK = [

    (r'\bgit\b[\s\S]*?\bpush\b', 'git push'),
    (r'\bgit\b[\s\S]*?\bremote\b[\s\S]*?\b(add|set-url)\b', 'git remote add/set-url'),
    (r'\bgh\b[\s\S]*?\bpr\b[\s\S]*?\b(create|merge)\b', 'gh pr create/merge'),
    (r'\bglab\b[\s\S]*?\bmr\b[\s\S]*?\b(create|merge)\b', 'glab mr create/merge'),
    (r'\bnpm\s+publish\b', 'npm publish'),
    (r'\bdocker\b[\s\S]*?\bpush\b', 'docker push'),
    # ── добавлено 2026-07-29 после проверки покрытия ──
    # Перенос файлов наружу: признак удалённости — user@host:path или протокол.
    (r'\b(rsync|scp|sftp)\b[\s\S]*?(\S+@\S+:|::|rsync://|ssh://)', 'перенос файлов на удалённый хост'),
    # Вызовы к API репозиториев: создание MR/PR, релизы, загрузка артефактов.
    (r'\b(curl|wget|http|httpie)\b[\s\S]*?(api\.github\.com|gitlab[^\s]*/api/|/merge_requests|/pulls\b|/releases\b)', 'вызов API репозитория'),
    # Скрипты-обёртки с говорящим именем — простейший способ обойти проверку.
    (r'\b(bash|sh|zsh|source)\s+\S*(deploy|publish|release|upload)\S*\.(sh|bash|zsh|py)\b', 'запуск скрипта публикации'),
    (r'(^|[;&|]\s*)\.?/\S*(deploy|publish|release|upload)\S*\.(sh|bash|py)\b', 'запуск скрипта публикации'),
    # Подстановка команды через переменную: P=push; git $P origin main
    (r'\b\w+=(push|publish|deploy)\b[\s\S]*?\bgit\b[\s\S]*?\$', 'публикация через подстановку переменной'),
    # Прочие публикаторы пакетов.
    (r'\b(twine\s+upload|cargo\s+publish|gem\s+push)\b', 'публикация пакета'),
    (r'\b(mvn|gradle)\b[\s\S]*?\b(deploy|publish)\b', 'публикация пакета'),
]


def raw_fallback_check(command):
    for pat, label in RAW_FALLBACK:
        m = re.search(pat, command, flags=re.I)
        if m:
            return (label + ' [страховочная проверка]', m.group(0))
    return None


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if data.get("tool_name") != "Bash":
        sys.exit(0)

    command = (data.get("tool_input") or {}).get("command", "") or ""
    if not command.strip():
        sys.exit(0)

    hit = None
    for sub in split_subcommands(command):
        result = classify(sub)
        if result:
            hit = result
            break

    if not hit:
        hit = raw_fallback_check(command)   # fail-closed: разбор мог не справиться
    if not hit:
        sys.exit(0)

    label, matched_text = hit
    bypass = bool(re.search(rf'\b{BYPASS_VAR}=1\b', command))

    if bypass:
        try:
            with open(LOG_PATH, "a") as f:
                f.write(
                    f"{datetime.datetime.now().isoformat(timespec='seconds')} | BYPASS | {label} | {_mask_secrets(command)}\n"
                )
        except OSError:
            pass
        log_hit("publish-guard", "bypass", label, data.get("session_id", ""))
        sys.exit(0)

    log_hit("publish-guard", "block", label, data.get("session_id", ""))
    reason = (
        f"BLOCK (publish-guard): команда похожа на публикацию — «{label}».\n"
        f"Подкоманда: {matched_text}\n\n"
        "Правило: ничего никуда не пушить/публиковать без явного разрешения владельца на "
        "КОНКРЕТНОЕ действие. По умолчанию такие команды заблокированы независимо от режима "
        "permission (ask можно пропустить в acceptEdits/auto/bypass, этот хук — нет).\n\n"
        "Если владелец только что явно разрешил ИМЕННО ЭТУ публикацию — повтори команду, "
        f"добавив в НЕЁ ЖЕ переменную {BYPASS_VAR}=1 перед опасной частью, например:\n"
        f"  {BYPASS_VAR}=1 {matched_text}\n"
        "Обход действует только на этот один вызов и пишется в publish-guard.log "
        "(рядом со скриптом) — владелец может проверить постфактум."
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
