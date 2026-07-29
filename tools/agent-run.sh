#!/usr/bin/env bash
# agent-run.sh — обёртка для ОТВЯЗАННЫХ фоновых прогонов (nohup-стиль).
#
# Зачем: живой отвязанный процесс легко ошибочно объявить умершим, если о его состоянии судят
# по побочным артефактам (пустой лог, нет отчёта, тишина в системном логе) — а зависший
# сторожевой цикл легко принять за «ещё работает». Оба исхода стоят дорого: во втором случае
# второй писатель может пойти в ту же рабочую копию, пока первый на самом деле жив.
#
# Правило: о состоянии прогона отвечаем ВЫВОДОМ `status`, а не рассуждением по косвенным признакам.
#
# Использование:
#   agent-run.sh start <run-id> -- <команда...>   запустить и отвязать
#   agent-run.sh status <run-id>                  честное состояние
#   agent-run.sh list                             все известные прогоны
#   agent-run.sh stop <run-id>                    остановить (SIGTERM группе)
#
# НЕ для встроенного механизма субагентов (Task) — у него свои уведомления.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUNS_DIR="${AGENT_RUNS_DIR:-$SCRIPT_DIR/runs}"
# Опционально: скрипт уведомления (телеграм/почта/что угодно), получает текст на stdin.
# Если не задан или не существует — просто не уведомляет, это не ошибка.
NOTIFY="${AGENT_RUN_NOTIFY:-}"
HEARTBEAT_SEC=20      # как часто супервизор отмечается «жив»
STALE_MIN="${AGENT_RUN_STALE_MIN:-5}"   # heartbeat старше этого → «завис»

mkdir -p "$RUNS_DIR"

die() { echo "agent-run: $*" >&2; exit 1; }
sfile() { echo "$RUNS_DIR/$1.status"; }
lfile() { echo "$RUNS_DIR/$1.log"; }

kv() {  # kv <файл> <ключ>
  sed -n "s/^$2=//p" "$1" | tail -1
}

# ── start ────────────────────────────────────────────────────────────────────
cmd_start() {
  local id="${1:-}"; shift || true
  [ -n "$id" ] || die "нужен run-id: agent-run.sh start <run-id> -- <команда>"
  [ "${1:-}" = "--" ] || die "команду отделять '--': agent-run.sh start $id -- <команда>"
  shift
  [ $# -gt 0 ] || die "пустая команда"

  local st log; st=$(sfile "$id"); log=$(lfile "$id")
  if [ -f "$st" ] && [ -z "$(kv "$st" EXIT)" ]; then
    local old; old=$(kv "$st" PID)
    if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
      die "прогон '$id' уже идёт (PID $old). Сначала: agent-run.sh status $id"
    fi
  fi

  : > "$log"
  {
    echo "RUN_ID=$id"
    echo "CMD=$*"
    echo "STARTED=$(date -Iseconds)"
    echo "LOG=$log"
    echo "PHASE=starting"
    echo "PID="
    echo "EXIT="
  } > "$st"

  # Супервизор: запускает команду, держит heartbeat, финализирует статус, шлёт уведомление.
  setsid bash -c '
    st="$1"; log="$2"; id="$3"; hb="$4"; notify="$5"; shift 5
    echo "SUPERVISOR_PID=$$" >> "$st"
    "$@" >> "$log" 2>&1 &
    child=$!
    sed -i "s/^PID=.*/PID=$child/; s/^PHASE=.*/PHASE=running/" "$st"
    echo "HEARTBEAT=$(date -Iseconds)" >> "$st"
    # Тик короткий (2с) — чтобы финализация наступала сразу после смерти команды,
    # а не через целый интервал heartbeat. Сам heartbeat пишем не чаще $hb.
    last=0
    while kill -0 "$child" 2>/dev/null; do
      now=$(date +%s)
      if [ $(( now - last )) -ge "$hb" ]; then
        sed -i "s/^HEARTBEAT=.*/HEARTBEAT=$(date -Iseconds)/" "$st"
        last=$now
      fi
      sleep 2
    done
    wait "$child"; rc=$?
    sed -i "s/^PHASE=.*/PHASE=finished/; s/^EXIT=.*/EXIT=$rc/" "$st"
    echo "FINISHED=$(date -Iseconds)" >> "$st"
    if [ -n "$notify" ] && { [ -x "$notify" ] || [ -f "$notify" ]; }; then
      printf "Прогон «%s» завершён (код %s).\nЛог: %s" "$id" "$rc" "$log" \
        | python3 "$notify" 2>/dev/null || true
    fi
  ' _ "$st" "$log" "$id" "$HEARTBEAT_SEC" "$NOTIFY" "$@" < /dev/null > /dev/null 2>&1 &

  sleep 1
  echo "прогон «$id» запущен"
  echo "  статус: $0 status $id"
  echo "  лог:    $log"
}

# ── status ───────────────────────────────────────────────────────────────────
cmd_status() {
  local id="${1:-}"; [ -n "$id" ] || die "нужен run-id"
  local st; st=$(sfile "$id")
  [ -f "$st" ] || die "прогон «$id» неизвестен. Все: $0 list"

  local pid exit_code hb phase log cmdline started
  pid=$(kv "$st" PID); exit_code=$(kv "$st" EXIT); hb=$(kv "$st" HEARTBEAT)
  phase=$(kv "$st" PHASE); log=$(kv "$st" LOG); cmdline=$(kv "$st" CMD)
  started=$(kv "$st" STARTED)

  echo "прогон:  $id"
  echo "команда: $cmdline"
  echo "запущен: $started"
  echo "лог:     $log"

  if [ -n "$exit_code" ]; then
    if [ "$exit_code" = "0" ]; then
      echo "СОСТОЯНИЕ: ✅ ЗАВЕРШЁН УСПЕШНО (exit 0)"
    else
      echo "СОСТОЯНИЕ: ❌ ЗАВЕРШЁН С ОШИБКОЙ (exit $exit_code)"
    fi
    echo "финиш:   $(kv "$st" FINISHED)"
    return 0
  fi

  # Живость определяем по СУПЕРВИЗОРУ, а не по команде: команда может уже завершиться,
  # пока супервизор дописывает статус. Проверка по команде давала ложное «оборван».
  local sup; sup=$(kv "$st" SUPERVISOR_PID)
  if [ -z "$sup" ] || ! kill -0 "$sup" 2>/dev/null; then
    echo "СОСТОЯНИЕ: ⚠️  ОБОРВАН БЕЗ ФИНАЛИЗАЦИИ (супервизор убит извне / перезагрузка)"
    echo "  фаза на момент обрыва: $phase"
    echo "  что делать: смотреть хвост лога, перезапускать вручную"
    return 0
  fi

  local age="?"
  if [ -n "$hb" ]; then
    local hs now; hs=$(date -d "$hb" +%s 2>/dev/null || echo 0); now=$(date +%s)
    age=$(( (now - hs) / 60 ))
  fi

  if [ "$age" != "?" ] && [ "$age" -ge "$STALE_MIN" ]; then
    echo "СОСТОЯНИЕ: 🔴 ЗАВИС (heartbeat не обновлялся $age мин, порог $STALE_MIN)"
    echo "  PID $pid жив, но супервизор молчит — смотреть дочерние процессы:"
    echo "    ps --ppid $pid -o pid,etime,cmd"
    return 0
  fi

  echo "СОСТОЯНИЕ: 🟢 РАБОТАЕТ (PID $pid, heartbeat $age мин назад)"
  echo "  хвост лога: tail -5 $log"
}

# ── list / stop ──────────────────────────────────────────────────────────────
cmd_list() {
  shopt -s nullglob
  local any=0
  for st in "$RUNS_DIR"/*.status; do
    any=1
    local id; id=$(basename "$st" .status)
    local e; e=$(kv "$st" EXIT)
    # Живость — по супервизору, как и в status (иначе зависший прогон выглядит идущим).
    local s; s=$(kv "$st" SUPERVISOR_PID)
    local hb; hb=$(kv "$st" HEARTBEAT)
    local mark="?"
    if [ -n "$e" ]; then
      mark="завершён(exit $e)"
    elif [ -n "$s" ] && kill -0 "$s" 2>/dev/null; then
      local age=0
      [ -n "$hb" ] && age=$(( ( $(date +%s) - $(date -d "$hb" +%s 2>/dev/null || echo 0) ) / 60 ))
      if [ "$age" -ge "$STALE_MIN" ]; then mark="ЗАВИС(${age}м без heartbeat)"; else mark="идёт(PID $(kv "$st" PID))"; fi
    else
      mark="оборван"
    fi
    printf '%-28s %s\n' "$id" "$mark"
  done
  [ "$any" = 1 ] || echo "прогонов нет"
}

cmd_stop() {
  local id="${1:-}"; [ -n "$id" ] || die "нужен run-id"
  local st; st=$(sfile "$id"); [ -f "$st" ] || die "прогон «$id» неизвестен"
  local pid; pid=$(kv "$st" PID)
  [ -n "$pid" ] || die "PID неизвестен"
  kill -TERM "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || die "не удалось остановить"
  echo "послан SIGTERM прогону «$id» (PID $pid)"
}

case "${1:-}" in
  start)  shift; cmd_start "$@" ;;
  status) shift; cmd_status "$@" ;;
  list)   shift; cmd_list "$@" ;;
  stop)   shift; cmd_stop "$@" ;;
  *) cat >&2 <<USAGE
agent-run.sh — честное состояние отвязанных фоновых прогонов

  start <run-id> -- <команда...>   запустить и отвязать
  status <run-id>                  работает / завис / завершён / оборван
  list                             все прогоны
  stop <run-id>                    остановить

Правило: о состоянии прогона отвечаем выводом status, а не умозаключением.

Каталог состояний: \$AGENT_RUNS_DIR (по умолчанию tools/runs рядом со скриптом).
Уведомление по завершении (опционально): \$AGENT_RUN_NOTIFY = путь к скрипту,
принимающему текст на stdin (например телеграм-бот). Не задан — просто не уведомляет.
USAGE
     exit 1 ;;
esac
