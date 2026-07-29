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

Шесть хуков `tools/hooks/*.py`/`*.sh` (кроме `pre-commit-guard.sh` — это git-hook, ставится
отдельно, см. выше) работают через встроенный механизм хуков Claude Code. **Сами по себе они
бесполезны, пока не прописаны в `.claude/settings.json`** — `bootstrap.sh` их раскладывает, но
НЕ правит твой `settings.json` (это вторжение в чужой конфиг). Впиши фрагмент ниже сам —
слей с уже существующими у тебя `hooks`, если они есть; замени `{{KIT_ROOT}}` на реальный
префикс (пусто в Claude-раскладке кита):

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash",       "hooks": [{ "type": "command", "command": "python3 {{KIT_ROOT}}tools/hooks/publish-guard.py" }] },
      { "matcher": "Write|Edit", "hooks": [
          { "type": "command", "command": "python3 {{KIT_ROOT}}tools/hooks/wiki-write-guard.py" },
          { "type": "command", "command": "python3 {{KIT_ROOT}}tools/hooks/raw-source-guard.py" }
        ]
      },
      { "matcher": "Task",              "hooks": [{ "type": "command", "command": "python3 {{KIT_ROOT}}tools/hooks/knowledge-inject.py" }] },
      { "matcher": "Read|Grep",         "hooks": [{ "type": "command", "command": "python3 {{KIT_ROOT}}tools/hooks/knowledge-inject.py" }] }
    ],
    "PostToolUse": [
      { "matcher": "Edit|Write", "hooks": [
          { "type": "command", "command": "bash {{KIT_ROOT}}tools/hooks/dotoshnost-reminder.sh" },
          { "type": "command", "command": "bash {{KIT_ROOT}}tools/hooks/evals-reminder.sh" }
        ]
      }
    ],
    "UserPromptSubmit": [
      { "matcher": "", "hooks": [{ "type": "command", "command": "python3 {{KIT_ROOT}}tools/hooks/knowledge-inject.py" }] }
    ]
  }
}
```

Что делает каждый (подробности и обоснование — в шапке каждого файла):

| Точка | Хук | Что делает | Обход |
|---|---|---|---|
| PreToolUse/Bash | `publish-guard.py` | Блокирует `git push`, `git remote add/set-url`, `glab mr`/`gh pr create\|merge`, `npm publish`, `docker push` | `OWNER_APPROVED_PUBLISH=1` перед опасной подкомандой, на один вызов, логируется |
| PreToolUse/Write\|Edit | `wiki-write-guard.py` | Блокирует запись в `wiki/`, если вызывающий — не роль `wiki-maintainer` | нет (осознанно) |
| PreToolUse/Write\|Edit | `raw-source-guard.py` | Блокирует запись в `raw/source/` (если используешь эту конвенцию) | нет (осознанно) |
| PostToolUse/Edit\|Write | `dotoshnost-reminder.sh` | Напоминает про полный контур на правках в `workspace/dev/` с денежными/ролевыми ключевыми словами | это напоминание, не блокировка |
| PostToolUse/Edit\|Write | `evals-reminder.sh` | Требует прогон `AGENT-EVALS.md` после правки любого `.claude/agents/*.md` | это напоминание, не блокировка |
| UserPromptSubmit + PreToolUse/Task + PreToolUse/Read\|Grep | `knowledge-inject.py` | Впрыскивает факты из `tools/knowledge/facts.jsonl` в контекст по совпадению триггера | молчит, если фактов нет |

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
