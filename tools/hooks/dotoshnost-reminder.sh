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
parsed=$(printf '%s' "$input" | python3 -c \
  "import json,sys
try:
    d = json.load(sys.stdin)
    print(d.get('tool_input', {}).get('file_path', ''))
    print(d.get('session_id', ''))
except Exception:
    print(); print()" 2>/dev/null)
path=$(printf '%s\n' "$parsed" | sed -n 1p)
session=$(printf '%s\n' "$parsed" | sed -n 2p)

[ -z "$path" ] && exit 0

case "$path" in
  *"$SCOPE_MARKER"*) ;;
  *) exit 0 ;;
esac

base=$(basename "$path")
lower=$(printf '%s' "$base" | tr '[:upper:]' '[:lower:]')
pathlower=$(printf '%s' "$path" | tr '[:upper:]' '[:lower:]')

# Ключевые слова денег/оплаты/ролей/доступов/схемы БД. Намеренно НЕ включены
# слишком общие подстроки: "pay" (ловит "payload"), "access" (ловит
# AccessDeniedException), "auth" (ловит "Author"), "schema" (ловит фронт-валидацию
# вида "login.schema") — доступ и схему БД ловим по КАТАЛОГУ ниже, без ложняков имени.
KEYWORDS="payment balance wallet certificate refund invoice billing price pricing discount promocode money role permission liquibase changelog migration"

hit=""
# (1) ключ ищем в ИМЕНИ файла, а не в полном пути — иначе ключевое слово в имени
# КАТАЛОГА (напр. каталог всего кабинета/раздела) даёт баннер на каждую
# вёрсточную правку внутри него, хотя сам файл к деньгам отношения не имеет.
for kw in $KEYWORDS; do
  case "$lower" in
    *"$kw"*) hit="$hit $kw" ;;
  esac
done

# (2) КАТАЛОГИ денежной/схемной темы — ловим отдельно по ПУТИ: имя файла ключа
# часто не несёт (V42__add_col.sql, а рядом Handler.java в payment-каталоге).
# Без этого generic-имя файла ВНУТРИ денежного/схемного каталога терялось бы.
case "$pathlower" in
  */liquibase/*|*/migration/*|*/migrations/*|*/changelog/*) hit="$hit db-schema-dir" ;;
esac
case "$pathlower" in
  */payment*/*|*/billing/*|*/wallet/*|*/certificate*/*|*/promocode*/*|*/refund/*|*/security/*|*/permission*/*|*/roles/*)
    hit="$hit money-access-dir" ;;
esac

[ -z "$hit" ] && exit 0

# Дедупликация «ПОЛНЫЙ ПУТЬ + сессия — одно напоминание за сессию». Без неё один
# файл напоминает по многу раз за сессию (спам на каждый Edit). Ключ — хэш
# ПОЛНОГО пути, а не basename: два разных файла с одинаковым именем в разных
# каталогах НЕ схлопываются (напр. admin/Money.* и cabinet/Money.* — разные
# правки, каждая заслуживает своего напоминания).
STATE_DIR="/tmp/dotoshnost-reminder"
dedup_key=$(printf '%s' "$path" | (md5sum 2>/dev/null || cksum) | cut -d' ' -f1)
# Пустой session_id тоже дедупим (иначе спам на каждый Edit) — по стабильному
# ведру дня, не по PID.
[ -z "$session" ] && session="no-session-$(date +%Y%m%d 2>/dev/null || echo x)"
mkdir -p "$STATE_DIR" 2>/dev/null || true
seen="$STATE_DIR/$session.seen"
if grep -qxF "$dedup_key" "$seen" 2>/dev/null; then
  exit 0
fi
printf '%s\n' "$dedup_key" >> "$seen" 2>/dev/null || true

"$(dirname "$0")/hooklog.py" hit dotoshnost-reminder remind "$base:$hit" "$session" 2>/dev/null || true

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
