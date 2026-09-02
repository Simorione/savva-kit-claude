# Установка (Claude Code)

## Что нужно

- **bash + POSIX-утилиты.** Сам `bootstrap.sh` переносим — подстановка идёт через `sed -i.bak`,
  эту форму понимают и GNU sed (Linux), и BSD sed (macOS). На **Windows** — WSL или Git Bash,
  не PowerShell.
- **GNU coreutils — только для двух хардгейтов:** `tools/agent-run.sh` и
  `tools/gates/freshness-check.sh` (`date -d`, `stat -c`, `find -printf`, голый `sed -i`).
  На macOS: `brew install gnu-sed coreutils` + их `gnubin` в `PATH`. Установка, сторожа,
  линтер и реестр знаний работают и без этого.
- **Python 3.10+** — обязателен для регистрации хуков (`tools/install-hooks.py`) и части
  инструментов (`lint/layer-lint.py`, `knowledge/kb.py`). Без него bootstrap отработает, но
  скажет «python3 не найден — хуки не зарегистрированы».
- **Claude Code** в целевом проекте (субагенты и хуки читаются из `.claude/`).

## Быстрый путь

```bash
./bootstrap.sh /путь/к/твоему/проекту
```

Скрипт разложит в целевой проект: `CLAUDE.md`, `.claude/agents/`, `.claude/skills/` (graphify +
razbor), `method/`, `tools/`, `example-project/`, слои `raw/ inbox/ workspace/ wiki/` — включая
`wiki/meta/frontmatter-schema.md` + `propagation-rules.md`, стартовые `wiki/index.md` и
`wiki/log.md`, пустой журнал разбора `workspace/incidents/`. Затем подставит `{{KIT_ROOT}}`
(в Claude-раскладке — пусто, всё лежит в корне), проставит `+x` на скрипты в `tools/`,
**автоматически зарегистрирует хуки** в `.claude/settings.json` и предложит проставить
остальные плейсхолдеры.

Повторный запуск ничего не ломает: существующие файлы пропускаются (`--force` — перезапись
с бэкапом `.bak-<время>`).

## Ручной путь

Это ровно то, что делает `bootstrap.sh` — пропустишь шаг, получишь урезанную установку.

1. Скопируй в корень своего проекта:
   - `CLAUDE.md` → корень
   - `.claude/agents/` → `.claude/agents/`
   - `.claude/skills/graphify/` и `.claude/skills/razbor/` → `.claude/skills/`
   - `method/` → `method/`
   - `tools/` → `tools/` (без него не работают хардгейты и хуки)
   - `example-project/` → `example-project/` (опционально, это живой пример)
2. Создай слои: `mkdir -p raw inbox workspace wiki/meta workspace/incidents`
3. Скопируй **с переименованием** (bootstrap кладёт их без номеров, и `CLAUDE.md` ссылается
   именно на такие имена):
   - `method/01-frontmatter-schema.md` → `wiki/meta/frontmatter-schema.md`
   - `method/02-propagation-rules.md` → `wiki/meta/propagation-rules.md`
4. Заведи стартовые файлы вики: `wiki/index.md` (оглавление SSOT) и пустой `wiki/log.md`.
5. Скопируй журнал разбора: `templates/incidents/index.md`, `TEMPLATE.md` и `.ttl-keep` →
   `workspace/incidents/`.
6. Замени плейсхолдеры во всех `.md`. Их **пять**, и самый частый — `{{KIT_ROOT}}`:
   - `{{KIT_ROOT}}` → **пустая строка** (в Claude-раскладке набор лежит в корне проекта;
     иначе в конституции останутся ссылки вида `{{KIT_ROOT}}method/...`)
   - `{{PROJECT}}` · `{{OWNER}}` · `{{ORCHESTRATOR}}` · `{{STACK}}` → под свой проект
7. Верни флаг исполнения скриптам (копирование/архивы его теряют):
   `find tools -type f \( -name '*.sh' -o -name '*.py' \) -exec chmod +x {} +`
8. Зарегистрируй хуки: `python3 tools/install-hooks.py .` (см. раздел «Хуки» ниже).
9. Заполни в `CLAUDE.md` §5 «Технический стек» (поставляется пустым) и пройдись по §7
   «Онбординг новой сессии», подправив пути под свой проект.

## Как Claude Code это подхватывает

- **`CLAUDE.md`** читается автоматически в начале каждой сессии — это роль главного агента.
- **Субагенты** из `.claude/agents/*.md` доступны сразу. Claude роутит задачу нужному по полю
  `description` в YAML-шапке, либо ты просишь явно: «позови `sanitar` проверить эту фичу».
- **Скилл** `graphify` активируется по описанию, когда задача про навигацию по коду. Сам
  инструмент нужно поставить отдельно (см. `.claude/skills/graphify/SKILL.md`).

## Проверка после установки

Открой проект в Claude Code и спроси:
> «Какие субагенты тебе доступны и за что каждый отвечает?»

Должен перечислить 9 ролей из `.claude/agents/`. Если нет — проверь, что папка `.claude/agents/`
в корне проекта и файлы имеют корректную YAML-шапку (`name`, `description`, `tools`).

## Настройка под свой стек

Стек проекта-донора (Java/Spring + PostgreSQL/Liquibase + Vue 3) упоминается в двух ролях —
`engineer-architect` и `frontend-dev`: там это помечено как пример-образец. Пройдись по ним и
адаптируй конкретику (названия сущностей, команды сборки, чек-листы) под свой стек — суть ролей
от этого не меняется. Остальные роли (`sanitar`, `auditor-sec`, `revizor`, `sledovatel`,
`wiki-maintainer`, `ingest-helper`, `query-helper`) стек-нейтральны и правки не требуют.

## Граф кода (опционально)

`.claude/skills/graphify/SKILL.md` — как поставить `graphifyy` в venv. Без него роли работают,
просто чаще читают исходники напрямую.

## Хуки Claude Code

Отдельных действий не требуют: `bootstrap.sh` раскладывает файлы (`tools/hooks/*.py`/`*.sh`)
**и сам регистрирует их** в `.claude/settings.json` целевого проекта — через
`tools/install-hooks.py`. В конце установки видно строку вида «Зарегистрировано хуков: N» со
списком точек (`PreToolUse`, `Stop`, `SubagentStop`, …). Merge идемпотентен: существующие
настройки не затираются, перед изменением делается бэкап, повторный запуск ничего не дублирует.

Поставить руками — или доставить в другой проект:

```bash
python3 tools/install-hooks.py /путь/к/проекту
```

Проверить, что хуки живые, а не лежат мёртвым грузом (прогоняет каждый зарегистрированный хук
«как харнес» и показывает код возврата):

```bash
python3 tools/hooks/smoke-hooks.py
```

Что делает каждый хук и как его штатно обойти — таблица в `tools/README.md`. Учти: git-hook
`tools/hooks/pre-commit-guard.sh` — не хук Claude Code, он ставится отдельно симлинком в
`.git/hooks/pre-commit` (на Windows — копией файла).
