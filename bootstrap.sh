#!/usr/bin/env bash
# savva-kit bootstrap (Claude Code edition) — разворачивает метод, субагентов и хардгейты.
#
# Режимы:
#   ./bootstrap.sh /path/to/project           установка (не трогает уже существующее)
#   ./bootstrap.sh /path/to/project --force    переустановка kit-части с бэкапом (.bak-<время>)
#
# Требования: bash + POSIX-утилиты (find/sed/awk/cp); Linux и macOS одинаково.
#             Windows — через WSL/Git Bash.
set -euo pipefail

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET="${1:-}"
FORCE=0
[[ "${2:-}" == "--force" ]] && FORCE=1

if [[ -z "$TARGET" ]]; then
  echo "Usage: ./bootstrap.sh /path/to/your/project [--force]"
  echo "Развернёт CLAUDE.md, .claude/agents/, .claude/skills/, method/, tools/ и 4-слойку."
  exit 1
fi

mkdir -p "$TARGET"; TARGET="$(cd "$TARGET" && pwd)"
KIT_ROOT_VALUE=""   # в Claude-раскладке метод/тулы лежат в корне проекта → префикса нет
echo "==> Целевой проект: $TARGET  (режим: $([[ $FORCE == 1 ]] && echo force || echo install))"

# --- helper: скопировать каталог/файл идемпотентно ---------------------------
STAMP="$(date +%Y%m%d-%H%M%S)"
COPIED=0            # 1 = на прошлом copy_item действительно копировали
copy_item() { # src dst
  local src="$1" dst="$2"
  COPIED=0
  if [[ -e "$dst" ]]; then
    if [[ $FORCE == 1 ]]; then
      mv "$dst" "${dst}.bak-${STAMP}"
      echo "   (бэкап: ${dst}.bak-${STAMP})"
    else
      echo "==> $dst уже существует — пропускаю (--force для перезаписи с бэкапом)"
      return 0
    fi
  fi
  cp -R "$src" "$dst"
  COPIED=1
}

# --- helper: вычистить рантайм-следы из свежескопированного tools/ ------------
# Сторожа пишут рядом с собой: hits.jsonl (журнал срабатываний), *.log, .digest-stamp,
# плюс python оставляет __pycache__. В git они закрыты .gitignore, но `cp -R` из
# рабочей копии их не различает — и к новому пользователю уезжает ЧУЖАЯ история
# срабатываний с именами файлов из другого проекта (поймано прогоном установки).
# Чистим ТОЛЬКО когда копирование реально произошло: при повторной установке
# накопленный журнал пользователя трогать нельзя.
clean_runtime() { # dir
  find "$1" \( -name '__pycache__' -o -name 'hits.jsonl' -o -name '*.jsonl' \
            -o -name '*.log' -o -name '.digest-stamp' \) \
       -exec rm -rf {} + 2>/dev/null || true
}

# 1. 4-слойка
for layer in raw inbox workspace wiki wiki/meta; do mkdir -p "$TARGET/$layer"; done
echo "==> Слои raw/ inbox/ workspace/ wiki/ готовы"

# 2. Субагенты и скиллы Claude Code
mkdir -p "$TARGET/.claude"
copy_item "$KIT_DIR/.claude/agents" "$TARGET/.claude/agents"
copy_item "$KIT_DIR/.claude/skills" "$TARGET/.claude/skills"
echo "==> Субагенты → $TARGET/.claude/agents/ ; скиллы → $TARGET/.claude/skills/"

# 3. Метод, хардгейты, референс
copy_item "$KIT_DIR/method"            "$TARGET/method"
copy_item "$KIT_DIR/tools"             "$TARGET/tools"
# if-форма, а не `[[ ]] && cmd`: при set -e ложное условие в конце строки уронило бы скрипт.
if [[ $COPIED == 1 ]]; then clean_runtime "$TARGET/tools"; fi
copy_item "$KIT_DIR/example-project" "$TARGET/example-project"
copy_item "$KIT_DIR/method/01-frontmatter-schema.md" "$TARGET/wiki/meta/frontmatter-schema.md"
copy_item "$KIT_DIR/method/02-propagation-rules.md"  "$TARGET/wiki/meta/propagation-rules.md"
echo "==> Метод → $TARGET/method/ ; хардгейты → $TARGET/tools/ (+ wiki/meta/)"

# 4. Стартовые index.md / log.md вики
if [[ ! -f "$TARGET/wiki/index.md" ]]; then
  cat > "$TARGET/wiki/index.md" <<'EOF'
# Wiki Index

SSOT проекта. Пишет сюда только субагент `wiki-maintainer`.

## Домены
- architecture/ · data-model/ · api/ · recipes/ · decisions/

## Правила
- Каждая страница — с YAML-фронтматтером (wiki/meta/frontmatter-schema.md).
- Журнал операций — wiki/log.md.
EOF
  : > "$TARGET/wiki/log.md"
  echo "==> Создан wiki/index.md + log.md"
fi

# 4b. Журнал разбора инцидентов (скилл razbor / роль sledovatel) — пустые шаблоны
mkdir -p "$TARGET/workspace/incidents"
if [[ ! -f "$TARGET/workspace/incidents/index.md" ]]; then
  cp "$KIT_DIR/templates/incidents/index.md"    "$TARGET/workspace/incidents/index.md"
  cp "$KIT_DIR/templates/incidents/TEMPLATE.md" "$TARGET/workspace/incidents/TEMPLATE.md"
  cp "$KIT_DIR/templates/incidents/.ttl-keep"   "$TARGET/workspace/incidents/.ttl-keep"
  echo "==> Создан workspace/incidents/ (журнал разбора, счётчики по нулям)"
fi

# 4c. Исключение из TTL для журнала инцидентов. layer-lint читает .ttl-keep В КОРНЕ СЛОЯ
#     (workspace/.ttl-keep) и сверяет имя записи с именем файла/папки — формат «имя — причина».
if [[ ! -f "$TARGET/workspace/.ttl-keep" ]]; then
  cat > "$TARGET/workspace/.ttl-keep" <<'EOF'
# Осознанные исключения из TTL слоя workspace/ — по строке на запись.
# Формат: <имя файла или папки> — <причина>
incidents — журнал разбора инцидентов, живой лог практики (скилл razbor)
EOF
  echo "==> Создан workspace/.ttl-keep (incidents/ выведен из-под TTL)"
elif ! grep -q '^incidents' "$TARGET/workspace/.ttl-keep"; then
  printf 'incidents — журнал разбора инцидентов, живой лог практики (скилл razbor)\n' \
    >> "$TARGET/workspace/.ttl-keep"
  echo "==> В workspace/.ttl-keep добавлена запись incidents"
fi

# 4d. Заглушки слоя raw/: на них ссылается онбординг конституции (raw/access.md)
#     и правила распространения (raw/decisions_log.md). Секретов здесь нет и быть не должно.
RAW_SEEDED=0
if [[ ! -f "$TARGET/raw/access.md" ]]; then
  RAW_SEEDED=1
  cat > "$TARGET/raw/access.md" <<'EOF'
# Доступы

Что где лежит и КАК получить доступ. Сами ключи, пароли и токены сюда НЕ пишем —
только окружение или менеджер секретов (правило «Секреты» в конституции).

| Ресурс | Где получить доступ | У кого спросить |
|---|---|---|
| _(например: тестовый стенд)_ | _(менеджер секретов / переменные окружения)_ | _(владелец проекта)_ |
EOF
fi
if [[ ! -f "$TARGET/raw/decisions_log.md" ]]; then
  RAW_SEEDED=1
  cat > "$TARGET/raw/decisions_log.md" <<'EOF'
# Журнал решений

Дата + что решили + почему. Слой `raw/` immutable: записи только ДОБАВЛЯЕМ (новые — сверху),
существующие не переписываем. Формат ниже ждёт сторож `decisions-log-guard`: он напомнит,
если в сессии менялись правила или промпты, а запись сюда не легла.

---

## [ГГГГ-ММ-ДД] — заголовок решения

**Решение:** что именно сделали.

**Почему:** какую проблему это закрывает.

**Альтернативы (отклонены):** что рассматривали и почему не подошло.

**Последствия:** что теперь иначе, какие остались хвосты.
EOF
fi
[[ $RAW_SEEDED == 1 ]] && echo "==> Слой raw/ засеян: access.md (без секретов) + decisions_log.md"

# 5. Конституция в корень.
# Предупреждаем, только если на месте ЧУЖОЙ CLAUDE.md: при повторной установке там лежит
# конституция набора (маркер — заголовок §2), и это не повод пугать.
CLAUDE_MD_SKIPPED=0
if [[ -e "$TARGET/CLAUDE.md" && $FORCE == 0 ]] \
   && ! grep -q 'Метод: 4 слоя' "$TARGET/CLAUDE.md" 2>/dev/null; then
  CLAUDE_MD_SKIPPED=1
fi
copy_item "$KIT_DIR/CLAUDE.md" "$TARGET/CLAUDE.md"
if [[ $CLAUDE_MD_SKIPPED == 1 ]]; then
  echo "⚠️  ВНИМАНИЕ: в проекте уже есть свой CLAUDE.md — конституция набора НЕ установлена."
  echo "    Claude Code будет читать твой файл; правил набора в нём нет."
  echo "    Варианты:"
  echo "      • перезаписать с бэкапом:  ./bootstrap.sh \"$TARGET\" --force"
  echo "      • слить вручную: исходник — $KIT_DIR/CLAUDE.md"
fi

# 6. Подстановка {{KIT_ROOT}} (в Claude-раскладке — пусто: всё в корне)
# Чужой CLAUDE.md (если установка его пропустила) не трогаем вообще.
SUBST_PATHS=("$TARGET/method" "$TARGET/tools" "$TARGET/.claude" "$TARGET/wiki/meta")
[[ $CLAUDE_MD_SKIPPED == 0 ]] && SUBST_PATHS+=("$TARGET/CLAUDE.md")
while IFS= read -r -d '' f; do
  # sed -i.bak + rm — переносимая форма: её одинаково понимают GNU sed (Linux) и BSD sed (macOS),
  # тогда как голый `sed -i` есть только в GNU и на macOS падает.
  sed -i.bak "s#{{KIT_ROOT}}#${KIT_ROOT_VALUE}#g" "$f" && rm -f "$f.bak"
done < <(find "${SUBST_PATHS[@]}" -type f -name '*.md' -print0 2>/dev/null)
# Страховка прав: git хранит флаг исполнения, но копирование/архивы/Windows его теряют.
# Дефект 2026-07-29: layer-lint.py приехал из репозитория без +x и не запускался
# после установки — заявленный инструмент был на месте, но не работал.
find "$TARGET/tools" -type f \( -name '*.sh' -o -name '*.py' \) -exec chmod +x {} + 2>/dev/null || true

echo "==> Пути {{KIT_ROOT}} подставлены (корень проекта)"

# 7. Хуки Claude Code — автоматическая регистрация (идемпотентно, с бэкапом)
if command -v python3 >/dev/null 2>&1; then
  python3 "$TARGET/tools/install-hooks.py" "$TARGET"
  chmod +x "$TARGET/tools/hooks/"*.py "$TARGET/tools/hooks/"*.sh 2>/dev/null || true
else
  echo "⚠️ python3 не найден — хуки не зарегистрированы. Поставь python3 и запусти:"
  echo "    python3 \"$TARGET/tools/install-hooks.py\" \"$TARGET\""
fi

# 8. Плейсхолдеры проекта (по желанию)
echo
read -r -p "Проставить плейсхолдеры проекта сейчас? [y/N] " ans
if [[ "${ans:-N}" =~ ^[Yy]$ ]]; then
  read -r -p "  {{PROJECT}} (название системы):  " V_PROJECT
  read -r -p "  {{OWNER}} (владелец проекта):    " V_OWNER
  read -r -p "  {{ORCHESTRATOR}} (главный агент): " V_ORCH
  read -r -p "  {{STACK}} (техстек):             " V_STACK
  PH_PATHS=("$TARGET/.claude" "$TARGET/method")
  [[ $CLAUDE_MD_SKIPPED == 0 ]] && PH_PATHS+=("$TARGET/CLAUDE.md")
  while IFS= read -r -d '' f; do
    sed -i.bak \
      -e "s|{{PROJECT}}|${V_PROJECT}|g" \
      -e "s|{{OWNER}}|${V_OWNER}|g" \
      -e "s|{{ORCHESTRATOR}}|${V_ORCH}|g" \
      -e "s|{{STACK}}|${V_STACK}|g" "$f" && rm -f "$f.bak"
  done < <(find "${PH_PATHS[@]}" -type f -name '*.md' ! -path '*/example-*' -print0)
  # Тот же ответ про стек кладём в §5 «Технический стек», чтобы не описывать стек дважды.
  # Только если раздел ещё пуст (одни комментарии) — иначе повторный запуск дописал бы стек второй раз.
  if [[ -n "${V_STACK:-}" && $CLAUDE_MD_SKIPPED == 0 ]] \
     && ! awk '/^## 5\. Технический стек$/ {s=1; next}
               s && /^## / {s=0}
               s && NF && $0 !~ /^<!--/ {f=1}
               END {exit !f}' "$TARGET/CLAUDE.md"; then
    STACK_VALUE="$V_STACK" awk '
      { print }
      /^## 5\. Технический стек$/ && !seen { print ""; print ENVIRON["STACK_VALUE"]; seen = 1 }
    ' "$TARGET/CLAUDE.md" > "$TARGET/CLAUDE.md.tmp" && mv "$TARGET/CLAUDE.md.tmp" "$TARGET/CLAUDE.md"
    echo "==> Плейсхолдеры проставлены (стек проставлен и в §5 «Технический стек»)"
  else
    echo "==> Плейсхолдеры проставлены"
  fi
else
  echo "==> Плейсхолдеры оставлены как есть — заменишь вручную позже"
fi

# 9. Отчёт линтера: шаг 0 онбординга смотрит именно в workspace/lint-report.md.
#    Планировщик ставится отдельно (tools/README.md), поэтому кладём реальный разовый прогон.
if [[ ! -f "$TARGET/workspace/lint-report.md" ]]; then
  if command -v python3 >/dev/null 2>&1; then
    { python3 "$TARGET/tools/lint/layer-lint.py" "$TARGET" || true; } > "$TARGET/workspace/lint-report.md"
  else
    echo "⚪ линтер не запускался: нет python3" > "$TARGET/workspace/lint-report.md"
  fi
  printf '\n— разовый прогон при установке. Ежедневный планировщик НЕ настроен: см. tools/README.md.\n' \
    >> "$TARGET/workspace/lint-report.md"
  echo "==> Создан workspace/lint-report.md (разовый прогон; планировщик ставится отдельно)"
fi

echo
echo "Готово. Дальше:"
echo "  1. Открой $TARGET в Claude Code."
if [[ $CLAUDE_MD_SKIPPED == 1 ]]; then
  echo "  2. ⚠️ CLAUDE.md набора НЕ установлен (в проекте уже был свой) — слей вручную или --force."
  echo "     Субагенты доступны в .claude/agents/."
else
  echo "  2. CLAUDE.md загрузится сам; субагенты доступны в .claude/agents/."
fi
echo "  3. Скажи: «прочитай CLAUDE.md и method/, представься по роли оркестратора»."
echo "  4. Дополни в CLAUDE.md §5 «Технический стек» (детали) и §6 «Субагенты» (под свой состав)."
echo
echo "Хардгейты (опционально; bash + GNU coreutils, на Windows — WSL/Git Bash):"
echo "  • pre-commit-hook в рабочей копии кода (симлинк или копия файла на Windows):"
echo "      ln -sf \"$TARGET/tools/hooks/pre-commit-guard.sh\" .git/hooks/pre-commit"
echo "  • ежедневный отчёт линтера — см. tools/README.md (systemd-таймер или cron)."
echo "  • перед закрытием крупной фичи (корень найдётся сам):"
echo "      bash \"$TARGET/tools/gates/freshness-check.sh\""
echo
echo "Хуки Claude Code зарегистрированы автоматически в $TARGET/.claude/settings.json"
echo "(сторожа публикации/вики/зеркала, разбор ошибок, реестр знаний, учёт срабатываний)."
echo "Существующие настройки не тронуты; повторный запуск ничего не дублирует."
echo "Статистика попаданий: python3 \"$TARGET/tools/hooks/hooklog.py\" stats"
