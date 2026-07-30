#!/usr/bin/env bash
# dotoshnost-reminder — PostToolUse-хук на Edit|Write.
# Напоминание (НЕ блокировка): правка внутри рабочей копии похожа на
# деньги/оплату/роли/доступы/схему БД → метод «Градация дотошности»
# (`method/05-gradation.md`) требует ВСЕГДА полный контур (sanitar + auditor-sec
# + revizor + гейты), даже если правка визуально мелкая или чисто во фронте.
#
# Копия по духу evals-reminder.sh: PostToolUse не может блокировать (тул уже
# отработал), поэтому exit 2 просто возвращает сообщение агенту как фидбек.
#
# Область срабатывания — путь содержит "workspace/dev/" (конвенция рабочих
# копий кода из этого набора, см. example-project/). Не используешь эту
# конвенцию — поправь SCOPE_MARKER под свою раскладку рабочих копий.
#
# Ставится как PostToolUse-хук на Edit|Write в settings.json (см. tools/README.md).

set -uo pipefail

SCOPE_MARKER="/workspace/dev/"

input=$(cat)
path=$(printf '%s' "$input" | python3 -c \
  "import json,sys
try:
    d = json.load(sys.stdin)
    print(d.get('tool_input', {}).get('file_path', ''))
except Exception:
    print('')" 2>/dev/null)

[ -z "$path" ] && exit 0

case "$path" in
  *"$SCOPE_MARKER"*) ;;
  *) exit 0 ;;
esac

lower=$(printf '%s' "$path" | tr '[:upper:]' '[:lower:]')

# Ключевые слова денег/оплаты/ролей/доступов/схемы БД. Намеренно НЕ включены
# слишком общие подстроки: "pay" (ловит "payload"), "access" (ловит
# AccessDeniedException/DataAccessException — шум почти на каждом файле).
KEYWORDS="payment balance wallet certificate refund invoice billing price pricing discount promocode money role permission tenant auth security liquibase changelog migration schema"

hit=""
for kw in $KEYWORDS; do
  case "$lower" in
    *"$kw"*) hit="$hit $kw" ;;
  esac
done

[ -z "$hit" ] && exit 0

"$(dirname "$0")/hooklog.py" hit dotoshnost-reminder remind "$(basename "$path"):$hit" 2>/dev/null || true

cat >&2 <<EOF
🔴 ГРАДАЦИЯ ДОТОШНОСТИ: правка похожа на деньги/оплату/роли/доступы/схему БД (совпало:${hit}).
Файл: $path

method/05-gradation.md: для денег/оплаты/доступов/ролей/схемы БД — ВСЕГДА полный контур
(метрики → sanitar + auditor-sec параллельно → revizor → гейты закрытия), даже если правка
визуально мелкая или чисто во фронте (дыру глазами не видно).

Это напоминание, не блокировка. Если правка на самом деле мелочь/косметика — явно
понизь до 🟡/🟢 и скажи почему, вместо того чтобы молча пропустить контур.
EOF
exit 2
