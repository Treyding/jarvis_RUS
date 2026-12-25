# jarvis_RUS — статус локализации (отдел незаконченных задач и отчётов)

Создан: 2026-12-25. Цель: держать в репозитории один файл, по которому видно
«что уже сделано / что осталось / как продолжить быстро», не перечитывая историю.

## 1. Что уже залито (commit 810f613, ветка master)

7 файлов — переведены **видимые пользователю UI-строки** (терминал/`ui.info|warn|error`,
help/usage, f-string в `ui.*`). Чистые docstring модулей/функций и `#`-комментарии не тронуты:
Python их не исполняет, пользователь их не видит — гнать их в git = шум в диффе.

| Файл | code-CJK было → стало | Примечание |
|---|---|---|
| `agent/main.py` | 3 except-комментария (315/393/405) | остаток 13 code-CJK = module-docstring (не виден) |
| `agent/core/orchestrator.py` | 282 y/yes список, 672-679 f-string `/undo cancel`, ~40 комментариев | остаток 9 — docstring |
| `agent/core/query_loop.py` | 506 предохранитель, 441 continue, 335/629 pass, 525-527 блок | остаток 59 — docstring/комментарии |
| `agent/llm/openai_provider.py` | 766-767 тайминг-строка | остаток 63 — docstring |
| `agent/llm/errors.py` | `_build` словарь + детекторы (119/168/169/187 и др.) | остаток 34 — docstring |
| `agent/commands/handlers/collab_commands.py` | все `ui.*` строки /tasks /agents /plan /脊柱 approve | остаток 33 — docstring |
| `agent/config/vendors.py` | name/desc/provider_sdk_desc/_VENDOR_DESC сделаны китайско-русскими | остаток 58 — docstring + словарные ключи |

Проверка: `py_compile` всех 7 + импорт — OK (до коммита, в самом репо).

## 2. Что осталось (полный список, отсортирован по «видимым» строкам)

Полный проход по `agent/` (427 .py с CJK, ~28 200 строк CJK всего). Из них **реально
user-facing** (`ui.*`/`ctx.ui`/`print(` + help-строки) ≈ **473 строки в ~25 файлах** —
это и есть «работа», остальное docstring/комментарии (не видны, можно не трогать).

### Приоритет 1 — видимые UI-строки (то, что пользователь реально видит)

| Файл | code-CJK | ui-ish | Где видно |
|---|---|---|---|
| `commands/handlers/session_commands.py` | 112 | 42 | `/session`, история сессий |
| `model_manager.py` | 134 | 15 | `/models`, управление моделями |
| `talk/realtime_talk.py` | 94 | 22 | realtime-разговор |
| `commands/handlers/init_command.py` | 90 | 21 | `/init`, онбординг |
| `commands/handlers/undo_commands.py` | 68 | 25 | `/undo` |
| `commands/handlers/plugin_commands.py` | 61 | 32 | `/plugins` |
| `voice_loop.py` | 144 | 0 | (почти нет ui.* — в основном docstring) |
| `commands/handlers/system_commands.py` | 164 | 4 | системные команды |
| `commands/handlers/config_commands.py` | 76 | 16 | `/config` |
| `commands/handlers/update_commands.py` | 33 | 19 | `/update` |
| `commands/handlers/schedule_commands.py` | 33 | 11 | `/schedule` |
| `commands/handlers/identity_commands.py` | 45 | 10 | `/identity` |
| `commands/handlers/trace_commands.py` | 19 | 7 | `/trace` |
| `commands/handlers/workdir_commands.py` | 19 | 6 | `/workdir` |
| `commands/headers/collab_commands.py` | 33 | 8 | (остаток после 1-го прохода) |
| `commands/handlers/policy_commands.py` | 33 | 8 | `/policy` |
| `commands/handlers/cli_anything_commands.py` | 18 | 14 | `/cli-anything` |
| `commands/handlers/wechat_commands.py` | 22 | 15 | wechat |
| `commands/handlers/skill_commands.py` | 15 | 5 | `/skills` |
| `commands/handlers/tool_commands.py` | 35 | 18 | `/tools` |
| `commands/handlers/media_commands.py` | 6 | 5 | медиа |
| `commands/handlers/phone_commands.py` | 13 | 9 | телефон |
| `serve/engine/slash_bridge.py` | 76 | 7 | slash-команды serve |
| `ui/cli.py` | 105 | 4 | CLI-интерфейс |
| `session_manager.py` | 75 | 11 | менеджер сессий |
| `onboarding.py` | 107 | 13 | онбординг (виден новым пользователям!) |
| `doctor.py` | 127 | 2 | `/doctor` |
| `_2d_misc_translate.py` | 85 | 33 | (старый/вспомогательный — проверить, живой ли) |

### Приоритет 2 — почти без ui.* (в основном docstring/комментарии, НЕ трогать)
`prompts/text_blocks.py` (492), `config/catalog.py` (280), `config/config_specs.py` (194),
`serve/hub.py` (152), `tools/extensions/schedule_tool.py` (147), `voice/voice_loop.py` (144),
`collaboration/subagent.py` (143), `tools/web/browser.py` (143), `config/settings.py` (141),
`core/memory/compactor.py` (139), `core/percept/bus.py` (139), `core/daemon/proactive.py` (136) …
— это docstring/комментарии, пользователю не видны. Править = жечь токены без пользы.

### Уже переведённые 7 файлов — остаток
`main.py` 13, `orchestrator.py` 9, `query_loop.py` 59, `openai_provider.py` 63,
`errors.py` 34, `collab_commands.py` 33, `vendors.py` 58 — всё docstring/комментарии (ui-ish=0).
Не трогаем.

## 3. Процесс (как продолжать быстро, без лишних токенов)

1. Правки — только в `C:\Users\Светлана\Documents\jarvis_RUS` (локальный клон). deployment-окружение
   (`C:\Jarvis\runtime\venv\Lib\site-packages\agent\`) — **источник**, а не место правок.
2. Один заход = **один файл** (или группа связанных `commands/handlers/*`). Никаких «все 427 разом».
3. Правило фильтра (экономит ~95% строк): переводим только строки, где есть `ui.` / `ctx.ui` /
   `print(` / help-строка (`  /команда ...`) / f-string внутри `ui.*`. Остальное (docstring, `#`,
   module-header) — НЕ трогаем, grep-ом после правки убеждаемся что `ui-CJK = 0`.
4. После каждого файла: `python -m py_compile <файл>` (в репо) → потом в конце захода `git add -A`,
   `git commit` **только после показа diff-списка**, `git push origin master` **только после слова «пуш»**.
5. Токен живёт в `.git/config` (remote URL), в чат не возвращается. Новый коммит не требует токена.
6. Этот файл (`.jarvis/STATUS.md`) обновлять при каждом заходе: раздел «что сделано» + сдвиг
   «осталось». Коммитить вместе с кодом (отдельным коммитом не надо — одним файлом в том же коммите).

## 4. Ускорение (что реально даёт скорость, а не видимость)

- **Не переводить docstring/комментарии** — это 27 700 из 28 200 строк. Разница «на порядок».
  Фильтр-приоритет: сначала файлы с ui-ish > 10 (их ~16), потом 5-10, потом <5 только если файл
  реально открывает пользователь (onboarding, doctor, cli).
- **Пакетный скрипт, не поштучный FileEdit**: один python-скрипт на файл со списком пар
  (old→new), один `py_compile` в конце. Поштучно = N правок × N проверок ≈ ×3 токенов.
- **Один git-коммит на заход** (не на файл) — меньше шума в истории, быстрее review.
- **DeepSeek/субагентов для перевода строк НЕ гонять** — это механическая замена по словарю,
  оркестратор справится сам; субагент = лишний круг по 427 файлам.
- Что можно поручить субагенту (и это реально выгодно): **снять инвентарь** — для каждого из
  ~25 приоритетных файлов выдать список строк `ui.*` с их номером строки (1 раз, read-only,
  `explorer`). Дальше перевод — пакетным скриптом по этому списку. Инвентарь делается один раз,
  потом просто подставляем русские строки.
