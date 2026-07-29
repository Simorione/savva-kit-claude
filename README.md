# savva-kit — Claude Code edition

**Философия разработки через ИИ, упакованная как готовый набор субагентов и метода для
Claude Code.** Метод постоянной LLM-поддерживаемой вики (по Карпатому) + 4-слойная модель
Insomnia + инженерный контур проверки, обкатанный на реальной ERP/CRM-системе.

Это родной для Claude Code формат: субагенты с YAML-шапками в `.claude/agents/`, скилл в
`.claude/skills/`, конституция в `CLAUDE.md`. Разворачивается в любой проект одной командой.

> Есть также вариант под **ChatGPT/Codex** (tool-agnostic + готовые Custom GPT-промпты):
> **https://github.com/Simorione/savva-kit-codex**. Эта версия заточена именно под Claude Code.

---

## Что внутри

```
savva-kit-claude/
├── CLAUDE.md                 ← конституция: роль оркестратора + метод + правила
├── bootstrap.sh              ← разворачивает всё в твой проект одной командой
├── INSTALL.md                ← ручная установка + как это работает в Claude Code
│
├── .claude/
│   ├── agents/               ← 9 субагентов (готовые, с YAML-шапками tools/model)
│   │   ├── engineer-architect.md   ← инженер-архитектор (код/БД/API)
│   │   ├── frontend-dev.md         ← фронтендер кабинета
│   │   ├── sanitar.md              ← санитар-эколог кода (read-only)
│   │   ├── auditor-sec.md          ← аудитор безопасности и денег (read-only)
│   │   ├── revizor.md              ← ревизор связности (read-only)
│   │   ├── sledovatel.md           ← следователь по инцидентам (read-only)
│   │   ├── wiki-maintainer.md      ← единственный, кто пишет в wiki/
│   │   ├── ingest-helper.md        ← классификатор источников
│   │   └── query-helper.md         ← ответчик по вике (read-only)
│   └── skills/
│       ├── graphify/SKILL.md       ← граф кода для навигации
│       └── razbor/SKILL.md         ← процедура разбора инцидентов (post-mortem)
│
├── method/                   ← детальные приложения метода (на них ссылается CLAUDE.md)
│   ├── 00-karpathy-insomnia.md · 01-frontmatter-schema.md · 02-propagation-rules.md
│   ├── 03-review-contour.md  ← контур проверки (сердце)
│   ├── 04-contract-first.md · 05-gradation.md · 06-confirm-before-act.md
│   ├── 07-token-economy.md   ← экономия контура: режем отходы, не проверки
│   ├── 08-reliability-program.md ← программа надёжности (правила + хардгейты + статус)
│   ├── 09-self-cleaning.md   ← ритуал самоочистки слоёв
│   └── 10-razbor.md          ← философия разбора инцидентов (post-mortem без ложных «сделано»)
│
├── tools/                    ← механические хардгейты (их нельзя «уговорить»)
│   ├── hooks/pre-commit-guard.sh   ← git-hook: секреты + запретные файлы + порог диффа
│   ├── hooks/publish-guard.py · wiki-write-guard.py · raw-source-guard.py
│   │   ← Claude Code хуки: no-push, вика только через wiki-maintainer, raw/source/ неприкосновенно
│   ├── hooks/dotoshnost-reminder.sh · evals-reminder.sh · knowledge-inject.py
│   │   ← напоминание о полном контуре, гейт evals, впрыск фактов из реестра
│   ├── knowledge/kb.py       ← версионируемый реестр проверенных фактов
│   ├── agent-run.sh          ← честный статус отвязанных фоновых прогонов
│   ├── gates/freshness-check.sh · gates/CLOSING-GATES.md
│   ├── lint/layer-lint.py    ← линтер вики/слоёв без LLM
│   └── evals/AGENT-EVALS.md  ← эталонные кейсы ролей после правки промптов
│
├── example-project/        ← живой пример: реальный контракт ERP (секреты сняты)
└── templates/
    ├── project-skeleton/     ← заготовка под твой проект
    └── incidents/            ← пустой журнал разбора (index.md со счётчиками по нулям + TEMPLATE.md)
```

## Быстрый старт (2 минуты)

```bash
git clone <этот-репозиторий> && cd savva-kit-claude
./bootstrap.sh /путь/к/твоему/проекту   # развернёт CLAUDE.md, .claude/, method/, tools/, 4-слойку
```

> **Окружение:** `bootstrap.sh` и хардгейты в `tools/` требуют **bash + GNU coreutils** и Python
> 3.10+ (Linux/macOS). На **Windows** — через **WSL** или **Git Bash**, не PowerShell. Подробнее —
> `tools/README.md`.

Открой проект в **Claude Code**. `CLAUDE.md` загрузится автоматически, субагенты станут
доступны. Скажи: **«прочитай CLAUDE.md и method/, представься по роли оркестратора»**. Затем
заполни в `CLAUDE.md` §5 (стек) и §7 (статус) под свой проект.

## Как это работает в Claude Code

- **`CLAUDE.md`** — главный агент (оркестратор). Загружается в каждую сессию, задаёт роль,
  метод и правила.
- **`.claude/agents/*.md`** — субагенты. Claude сам роутит задачу нужному по полю `description`,
  либо ты вызываешь явно. У каждого — свой набор `tools` (read-only роли намеренно без
  Write/Edit) и `model`.
- **`.claude/skills/graphify/`** — скилл графа кода (внешний инструмент, ставится отдельно).
- **4-слойка** `raw/ inbox/ workspace/ wiki/` — как ведётся знание проекта.
- **Хуки Claude Code** (`tools/hooks/`) переводят часть правил из памяти агента в харнесс —
  no-push, вика только через `wiki-maintainer`, напоминание о контуре и гейте evals больше не
  держатся на том, что агент вспомнит. Регистрация — `tools/README.md`.

## Ключевая механика — контур проверки

Крупная/денежная фича **не закрыта**, пока её не проверил тот, **кто её не писал**: субагенты
`sanitar` (экология) → `auditor-sec` (деньги/доступы) → `revizor` (связность). Все три —
**read-only** (нет Write/Edit в `tools` — это защита от «проверяющий сам и починил, не подумав»).
Глубина проверки — по градации 🔴🟡🟢 (`method/05-gradation.md`). Это и есть суть философии:
скорость ИИ без накопления долга и дыр.

## Когда что-то всё же пошло не так — разбор

Ошибка дошла до прода/владельца или повторилась третий раз? Роль `sledovatel` (read-only)
восстанавливает цепочку событий **по документам** (транскрипты, git, артефакты), а не по
пересказу, называет класс причины из фиксированной таксономии и предлагает **ровно одну** правку
механики — с эскалацией силы средства при повторе. Философия и таксономия — `method/10-razbor.md`,
процедура — `.claude/skills/razbor/SKILL.md`, журнал — `workspace/incidents/`.

## Плейсхолдеры

`{{PROJECT}}` / `{{OWNER}}` / `{{ORCHESTRATOR}}` / `{{STACK}}` — заменяются `bootstrap.sh`
интерактивно или вручную по всем `.md`.

---

> Собрано из рабочей практики над ERP-системой. Отдаётся «как есть» — адаптируй под свой стек и
> процесс. Философия важнее буквы: правило мешает — меняй осознанно, а не по дороге.
>
> Ведёшь/обновляешь набор — сверься с `RELEASING.md` (чек-лист выката: прогнать установщик и
> запустить инструменты из установленного места ДО push).
