# Установка (Claude Code)

## Быстрый путь

```bash
./bootstrap.sh /путь/к/твоему/проекту
```

Скрипт разложит в целевой проект: `CLAUDE.md`, `.claude/agents/`, `.claude/skills/`, `method/`,
слои `raw/ inbox/ workspace/ wiki/` (+ `wiki/meta/`), и предложит проставить плейсхолдеры.

## Ручной путь

1. Скопируй в корень своего проекта:
   - `CLAUDE.md` → корень
   - `.claude/agents/` → `.claude/agents/`
   - `.claude/skills/graphify/` → `.claude/skills/graphify/`
   - `method/` → `method/`
2. Создай слои: `mkdir -p raw inbox workspace wiki/meta`
3. Скопируй `method/01-frontmatter-schema.md` и `method/02-propagation-rules.md` в `wiki/meta/`.
4. Замени плейсхолдеры `{{PROJECT}} {{OWNER}} {{ORCHESTRATOR}} {{STACK}}` во всех `.md`.
5. Заполни в `CLAUDE.md` §5 (стек) и §7 (статус).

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

Роли `engineer-architect`, `frontend-dev`, `auditor-sec`, `revizor` содержат примеры под стек
проекта-донора (Java/Spring + PostgreSQL/Liquibase + Vue 3). Пройдись по ним и адаптируй
конкретику (названия сущностей, команды сборки, чек-листы) под свой стек — суть ролей от этого
не меняется.

## Граф кода (опционально)

`.claude/skills/graphify/SKILL.md` — как поставить `graphifyy` в venv. Без него роли работают,
просто чаще читают исходники напрямую.

## Хуки Claude Code (опционально, но рекомендуется)

`bootstrap.sh` раскладывает файлы хуков (`tools/hooks/*.py`/`*.sh`), но не правит твой
`.claude/settings.json` — это делаешь сам по готовому JSON-фрагменту из `tools/README.md`
(раздел «Хуки Claude Code»). Без регистрации хуки лежат мёртвым грузом: no-push, защита `wiki/`,
гейт evals и напоминание о полном контуре продолжат держаться только на памяти агента.
