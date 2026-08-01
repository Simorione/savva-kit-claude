#!/usr/bin/env bash
# Триггер прогона эталонных наборов после правки промпта роли.
#
# Причина: программа надёжности (method/08-reliability-program.md, п.A8) требует
# прогонять tools/evals/AGENT-EVALS.md после ЛЮБОЙ правки промпта роли. Правило,
# записанное только в конституции, легко исполнить ноль раз — оно ни к чему не
# привязано механически. Этот хук и есть привязка: правка промпта физически не
# проходит молча.
#
# Ставится как PostToolUse-хук на Edit|Write в settings.json (см. tools/README.md).
# Код возврата 2 = правка выполнена, но агенту возвращается требование прогнать набор.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EVALS="$(cd "$SCRIPT_DIR/../evals" && pwd)/AGENT-EVALS.md"

input=$(cat)
path=$(printf '%s' "$input" | python3 -c \
  "import json,sys
try:
    d = json.load(sys.stdin)
    print(d.get('tool_input', {}).get('file_path', ''))
except Exception:
    print('')" 2>/dev/null)

[ -z "$path" ] && exit 0

# Интересуют только промпты агентов, не архив и не бэкапы.
# Путь резолвим через realpath ДО проверки маски: промпты агентов часто лежат
# симлинками (общий каталог агентов ссылается на файлы внутри проекта). Правка
# по канонической цели симлинка не совпадёт с маской и молча пройдёт мимо гейта —
# иначе правку промпта можно закрыть без прогона эталонного набора.
real=$(realpath "$path" 2>/dev/null || printf '%s' "$path")
case "$real" in
  */.claude/agents/*.md) ;;
  *) exit 0 ;;
esac
case "$real" in
  */archive/*|*.backup-*|*.backup) exit 0 ;;
esac

agent=$(basename "$real" .md)

"$(dirname "$0")/hooklog.py" hit evals-reminder remind "$agent" 2>/dev/null || true

cat >&2 <<EOF
🔁 ГЕЙТ EVALS: изменён промпт роли «${agent}».

Программа надёжности (method/08-reliability-program.md, п.A8): правка промпта НЕ считается
готовой, пока не прогнан эталонный набор этой роли — golden (должен найти) + adversarial
(не должен повестись).

Порядок:
  1. Открыть ${EVALS}, взять кейсы роли «${agent}».
  2. Прогнать их на текущем промпте.
  3. Записать строку в «Журнал прогонов» (дата | роль | причина | кейсы | результат).
  4. Провал любого кейса → откатить промпт на .backup и разобраться.

Если у роли «${agent}» кейсов в наборе ещё нет — сначала завести их, потом правку закрывать.
EOF
exit 2
