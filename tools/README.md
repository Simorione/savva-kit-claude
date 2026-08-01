# tools/ — хардгейты и линтеры программы надёжности

Механические проверки, которые нельзя «уговорить». Ставятся один раз, дальше работают сами.
Подробно о роли каждого — `{{KIT_ROOT}}method/08-reliability-program.md`.

> **Требования к окружению.** Скрипты рассчитаны на **bash + GNU coreutils** (`sed -i`,
> `date -d`, `stat -c`, `find -printf`) и Python 3.10+. Это Linux и macOS с GNU-утилитами.
> На **Windows** — через **WSL** или **Git Bash** (нативный PowerShell не подойдёт: другой
> синтаксис и утилиты). Хуки подключаются симлинком в `.git/hooks` — на Windows используй
> копию файла вместо симлинка.
>
> Команды ниже запускаются **из корня проекта**. `{{KIT_ROOT}}` — префикс до каталога набора
> (после `bootstrap.sh` он уже подставлен: пусто для Claude-раскладки, `.savva-kit/` для Codex).

```
tools/
├── hooks/pre-commit-guard.sh   ← git-hook: секреты + запретные файлы + порог диффа
├── hooks/publish-guard.py      ← Claude Code хук: блокирует git push/publish без обхода-флага
├── hooks/wiki-write-guard.py   ← Claude Code хук: в wiki/ пишет только wiki-maintainer
├── hooks/raw-source-guard.py   ← Claude Code хук: raw/source/ неприкосновенно, без обхода
├── hooks/dotoshnost-reminder.sh← Claude Code хук: напоминание о полном контуре на «дорогих» правках
├── hooks/evals-reminder.sh     ← Claude Code хук: требует прогон AGENT-EVALS.md после правки роли
├── hooks/knowledge-inject.py   ← Claude Code хук: впрыск фактов из tools/knowledge/ в контекст
├── hooks/handoff-artifact-guard.py ← Claude Code хук: исходящая MR-ссылка без цели / в прод — блок
├── hooks/smoke-hooks.py        ← прогон всех зарегистрированных хуков «как харнес» (ловит мёртвый сторож)
├── hooks/hookutil.py           ← общий модуль сторожей (strip_heredocs)
├── knowledge/kb.py             ← версионируемый реестр проверенных фактов (facts.jsonl рядом)
├── agent-run.sh                ← честный статус ОТВЯЗАННЫХ фоновых прогонов (start/status/list/stop)
├── gates/freshness-check.sh    ← гейт: граф/аудит не старше кода (вика — мягкий WARN)
├── gates/CLOSING-GATES.md      ← чек-лист объективных проверок перед закрытием фичи
├── lint/layer-lint.py          ← линтер вики и слоёв без LLM (фронтматтер/ссылки/TTL/сироты)
└── evals/AGENT-EVALS.md        ← эталонные кейсы для ролей после правки промптов
```

## Установка

**pre-commit-guard** — в каждой рабочей копии кода (замени `<PROJECT>` на путь к своему проекту):

```bash
chmod +x <PROJECT>/{{KIT_ROOT}}tools/hooks/pre-commit-guard.sh
# симлинк (Linux/macOS) — или просто скопируй файл в .git/hooks/pre-commit на Windows:
ln -sf <PROJECT>/{{KIT_ROOT}}tools/hooks/pre-commit-guard.sh .git/hooks/pre-commit
```

Подстрой `MAX_FILES` и список исключений под свой проект.

**layer-lint** — вручную или по расписанию (из корня проекта):

```bash
python3 {{KIT_ROOT}}tools/lint/layer-lint.py            # текущее пространство
python3 {{KIT_ROOT}}tools/lint/layer-lint.py project/x  # конкретный подпроект
```

**freshness-check** — перед закрытием крупной фичи (Гейт D). Корень пространства находит сам:

```bash
bash {{KIT_ROOT}}tools/gates/freshness-check.sh
```

**agent-run.sh / kb.py** — не нужно ставить: работают сразу из установленного места, состояние
(`tools/runs/`) и факты (`tools/knowledge/facts.jsonl`) создаются при первом использовании.

```bash
{{KIT_ROOT}}tools/agent-run.sh start demo -- sleep 30 && {{KIT_ROOT}}tools/agent-run.sh status demo
python3 {{KIT_ROOT}}tools/knowledge/kb.py add tool:demo "пример факта" --trigger demo
```

## Хуки Claude Code

Хуки `tools/hooks/*.py`/`*.sh` (кроме `pre-commit-guard.sh` — это git-hook, ставится отдельно,
см. выше) работают через встроенный механизм хуков Claude Code. **`bootstrap.sh` регистрирует
их в `.claude/settings.json` автоматически** — через `tools/install-hooks.py`: merge идемпотентен,
существующие настройки не затираются, перед изменением делается бэкап. Повторный запуск ничего
не дублирует. Поставить руками (или в другой проект):

```
python3 tools/install-hooks.py /path/to/project
```

Что делает каждый (подробности и обоснование — в шапке каждого файла):

| Точка | Хук | Что делает | Обход |
|---|---|---|---|
| PreToolUse/Bash | `publish-guard.py` | Блокирует публикации: `git push`/`remote add`, `gh pr`/`glab mr`, `npm publish`, `docker push`, rsync/scp на удалённый хост, вызовы API репозиториев, скрипты-обёртки `*deploy*/*publish*`, twine/cargo/gem/mvn/gradle. Fail-closed: сомнение = блок | `OWNER_APPROVED_PUBLISH=1` в той же команде, на один вызов, логируется |
| PreToolUse/Bash | `bash-write-guard.py` | Закрывает обход файловых сторожей через Bash: `echo >>`, `sed -i`, `cp/mv/rm`, `tee` в `wiki/` и `raw/source/` | для `wiki/`: `OWNER_APPROVED_WRITE=1`; для `raw/source/` обхода нет (осознанно) |
| PreToolUse/Write\|Edit | `wiki-write-guard.py` | Блокирует запись в `wiki/`, если вызывающий — не роль `wiki-maintainer` | нет (осознанно) |
| PreToolUse/Write\|Edit | `raw-source-guard.py` | Блокирует запись в `raw/source/` (если используешь эту конвенцию) | нет (осознанно) |
| PreToolUse/Write\|Edit | `impossibility-guard.py` | «Невозможно/недостижимо» не записывается в журнал разбора без протокола пробы или пометки «гипотеза»: отрицательное утверждение требует доказательства так же, как положительное | приложи протокол пробы или понизь статус до гипотезы |
| PostToolUse/Edit\|Write | `dotoshnost-reminder.sh` | Напоминает про полный контур на правках в `workspace/dev/` с денежными/ролевыми ключевыми словами | это напоминание, не блокировка |
| PostToolUse/Edit\|Write | `evals-reminder.sh` | Требует прогон `AGENT-EVALS.md` после правки любого `.claude/agents/*.md` | это напоминание, не блокировка |
| PostToolUseFailure | `error-signal.py` | Каждый упавший вызов инструмента — в буфер `workspace/incidents/tool-failures.jsonl`: объективный сигнал для пакетного разбора | пассивный сбор |
| UserPromptSubmit + Stop | `error-signal.py` | Ловит сигналы «ошибка случилась» (владелец указал / агент признал) в `workspace/incidents/signals.jsonl` для пакетного разбора | пассивный сбор |
| Stop | `claim-guard.py` | Блокирует ответ, где упомянута сущность с паспортом в реестре знаний, а инструментов в ходе не вызывалось — суждение без опоры | сверься с паспортом и ответь заново; одно предупреждение на сущность за сессию |
| SubagentStop | `report-guard.py` | Отчёт субагента «прогнал/всё зелёное» при нуле Bash-вызовов в его транскрипте блокируется: прогони или напиши «не прогонял» | честная формулировка «сделано, не проверено» проходит |
| UserPromptSubmit | `digest-reminder.py` | Недельный дайджест: раз в 7 дней первым сообщением сессии — неразобранные сигналы, срабатывания сторожей за неделю, молчащие механизмы, просроченные факты. Замыкает контур «сбор → чтение → решение». Если сказать нечего — молчит совсем | пассивное напоминание раз в неделю |
| UserPromptSubmit + PreToolUse/Task + PreToolUse/Read\|Grep | `knowledge-inject.py` | Впрыскивает факты из `tools/knowledge/facts.jsonl` в контекст по совпадению триггера. Триггеры фактов должны включать ИМЕНА ФАЙЛОВ КОДА, где живёт сущность | молчит, если фактов нет |

**Учёт срабатываний.** Каждый хук пишет попадание в `tools/hooks/hits.jsonl` (модуль `hooklog.py`).
Сводка: `python3 tools/hooks/hooklog.py stats [--days N]` — счётчики по хукам плюс список
механизмов без единого попадания. Ноль попаданий = либо дыры такой нет, либо механизм мёртв;
долгая тишина — повод для пробника, а не для доверия. Это же — честный ответ на вопрос
«работает ли контрмера»: цифра вместо ощущения.

**Реестр знаний** (`tools/knowledge/kb.py`) с защитой от времени и инъекций: `origin` факта —
только `owner` (прямой ответ владельца) или `trajectory` (проверено собственной пробой), текст
из письма/файла/веба фактом не становится; `review_after` (по умолчанию +90 дней) — просроченные
факты показывает `kb.py review`, ложная запись не живёт вечно.

Проверить, что хук реально сработал (не просто «файл лежит») — подать ему на stdin реалистичный
JSON hook-input вручную, см. `RELEASING.md` п.4.

## Ритуал самоочистки (ежедневный отчёт)

Планировщик раз в сутки гоняет линтер и кладёт read-only отчёт в `workspace/lint-report.md`
(см. `{{KIT_ROOT}}method/09-self-cleaning.md`). Пример на systemd (замени `ПРОЕКТ` на корень проекта):

```ini
# ~/.config/systemd/user/layer-lint.service
[Service]
Type=oneshot
ExecStart=/bin/sh -c 'cd ПРОЕКТ && python3 {{KIT_ROOT}}tools/lint/layer-lint.py > workspace/lint-report.md 2>&1'

# ~/.config/systemd/user/layer-lint.timer
[Timer]
OnCalendar=*-*-* 06:00:00
Persistent=true
[Install]
WantedBy=timers.target
```

```bash
systemctl --user enable --now layer-lint.timer
```

На cron — эквивалент: `0 6 * * * cd ПРОЕКТ && python3 {{KIT_ROOT}}tools/lint/layer-lint.py > workspace/lint-report.md 2>&1`.
