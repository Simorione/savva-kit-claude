#!/usr/bin/env bash
# savva-kit (Claude Code edition) bootstrap — разворачивает метод и субагентов в целевой проект.
# Идемпотентен: не перезаписывает существующее без спроса.
set -euo pipefail

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET="${1:-}"

if [[ -z "$TARGET" ]]; then
  echo "Usage: ./bootstrap.sh /path/to/your/project"
  echo "Развернёт CLAUDE.md, .claude/agents/, .claude/skills/, method/ и 4-слойку."
  exit 1
fi

mkdir -p "$TARGET"; TARGET="$(cd "$TARGET" && pwd)"
echo "==> Целевой проект: $TARGET"

# 1. 4-слойка
for layer in raw inbox workspace wiki wiki/meta; do mkdir -p "$TARGET/$layer"; done
echo "==> Слои raw/ inbox/ workspace/ wiki/ готовы"

# 2. Субагенты и скиллы Claude Code
mkdir -p "$TARGET/.claude"
cp -R "$KIT_DIR/.claude/agents" "$TARGET/.claude/"
cp -R "$KIT_DIR/.claude/skills" "$TARGET/.claude/"
echo "==> Субагенты → $TARGET/.claude/agents/ ; скиллы → $TARGET/.claude/skills/"

# 3. Метод (детальные приложения, на них ссылается CLAUDE.md)
cp -R "$KIT_DIR/method" "$TARGET/method"
cp "$KIT_DIR/method/01-frontmatter-schema.md" "$TARGET/wiki/meta/frontmatter-schema.md"
cp "$KIT_DIR/method/02-propagation-rules.md"  "$TARGET/wiki/meta/propagation-rules.md"
echo "==> Метод → $TARGET/method/ (+ wiki/meta/)"

# 3b. Хардгейты программы надёжности (CLAUDE.md/method ссылаются на tools/)
cp -R "$KIT_DIR/tools" "$TARGET/tools"
echo "==> Хардгейты → $TARGET/tools/ (pre-commit-guard, layer-lint, freshness-check, evals)"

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

# 5. Конституция в корень
if [[ ! -f "$TARGET/CLAUDE.md" ]]; then
  cp "$KIT_DIR/CLAUDE.md" "$TARGET/CLAUDE.md"
  echo "==> Конституция → $TARGET/CLAUDE.md"
else
  echo "==> CLAUDE.md уже существует — пропускаю (не перезаписываю)"
fi

# 6. Плейсхолдеры (по желанию)
echo
read -r -p "Проставить плейсхолдеры сейчас? [y/N] " ans
if [[ "${ans:-N}" =~ ^[Yy]$ ]]; then
  read -r -p "  {{PROJECT}} (название системы):  " V_PROJECT
  read -r -p "  {{OWNER}} (владелец проекта):    " V_OWNER
  read -r -p "  {{ORCHESTRATOR}} (главный агент): " V_ORCH
  read -r -p "  {{STACK}} (техстек):             " V_STACK
  find "$TARGET/.claude" "$TARGET/method" "$TARGET/CLAUDE.md" -type f -name '*.md' -print0 \
    | while IFS= read -r -d '' f; do
      sed -i \
        -e "s|{{PROJECT}}|${V_PROJECT}|g" \
        -e "s|{{OWNER}}|${V_OWNER}|g" \
        -e "s|{{ORCHESTRATOR}}|${V_ORCH}|g" \
        -e "s|{{STACK}}|${V_STACK}|g" "$f"
    done
  echo "==> Плейсхолдеры проставлены"
else
  echo "==> Плейсхолдеры оставлены как есть — заменишь вручную позже"
fi

echo
echo "Готово. Дальше:"
echo "  1. Открой $TARGET в Claude Code."
echo "  2. CLAUDE.md загрузится сам; субагенты доступны в .claude/agents/."
echo "  3. Скажи: «прочитай CLAUDE.md и method/, представься по роли оркестратора»."
echo "  4. Заполни §5 (стек) и §7 (статус) в CLAUDE.md под свой проект."
echo
echo "Хардгейты (опционально, требуют bash + GNU coreutils; на Windows — WSL/Git Bash):"
echo "  • pre-commit-hook в рабочей копии кода:"
echo "      ln -sf <путь>/tools/hooks/pre-commit-guard.sh .git/hooks/pre-commit"
echo "  • ежедневный отчёт линтера — см. tools/README.md (systemd-таймер или cron)."
echo "  • перед закрытием крупной фичи: bash tools/gates/freshness-check.sh"
