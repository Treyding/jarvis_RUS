# MEMORY_SYSTEM.md — система памяти Jarvis

Дата: 2026-12-26. Репозиторий: jarvis_RUS (master). Назначение: память прошлых сессий,
bitemporal-факты, eval-метрики, индексация источников. DeepSeek на рутину не тратится (GigaChat).

## Что это
Четыре слоя памяти поверх Jarvis:
1. **FTS5-индекс сессий** (`memory_index.db`, 84 сессии / 2976 сообщений) — ключевой поиск по истории.
2. **Temporal-факты** (`temporal.db`) — канон 14 колонок (`valid_from/valid_to`, `access_count/last_accessed`,
   `context`, `conflict_flag`); устаревшее закрывается, не копится; конфликт ловится на вставке (путь 1 ratio≥0.75,
   путь 2 low-ratio 0.35-0.75 + ≥2 общих значимых слова).
3. **Индекс источников знаний** (`knowledge_index.db`) — 4-й канал retrieval: сводки/scripts/*.py/FACTS_CORE/LESSONS
   (FTS5, rebuild `--dry-run` + инкремент по mtime). В eval подключён, в живом контуре — разрыв (см. ниже).
4. **Консолидация фактов** (пост-сессионный GigaChat-скрипт) → MEMORY.md / FACTS_SESSION.md.

Плюс: `startup_check.py` (5 проверок при старте, degraded-режим), `FACTS_CORE.md` (конституция в system prompt),
`memory_eval.md` (12 контрольных вопросов, база 7/12 → 10/12).

## Компоненты
| Файл | Роль |
|---|---|
| `agent/tools/memory/memory_search.py` | инструмент `memory_search` (FTS5 MATCH: text/session_id/rank/ts) + LIKE-фоллбэк |
| `agent/core/tool.py` | регистрация `memory_search` в оркестраторе |
| `agent/core/memory/recovery.py` | санитайзер восстановления контекста |
| `agent/llm/openai_provider.py` | GigaChat-провайдер (консолидация/экстракция, не DeepSeek) |
| `agent/ui/slash_completer.py` | TOOL_VOICE_DESC `memory_search` (голос) |
| `scripts/memory/index_sessions.py` | FTS5-индекс сессий (memory_index.db) |
| `scripts/memory/temporal_extract.py` | GigaChat-извлечение temporal-фактов из сессии (11 колонок→канон 14, дедуп fuzzy-scope) |
| `scripts/memory/consolidate_facts.py` | пост-сессионная консолидация (3-7 фактов, stable→MEMORY.md, context→FACTS_SESSION.md, дедуп) |
| `scripts/memory/init_temporal.py` | создание temporal.db + канон 14, PRAGMA==CANON_COLUMNS в 3 точках |
| `.jarvis/scripts/memory_eval.py` | eval 12 вопросов (4 канала + гибридный скоринг + Decay; 10/12) |
| `.jarvis/scripts/sweep_temporal.py` | TTL sweep (state:7/context:90/fact:30/rule:NULL), dry-run, без удаления |
| `.jarvis/scripts/startup_check.py` | 5 проверок при старте (temporal_schema/facts_core/live_prompt/memory_registry_populated/...) |
| `FACTS_CORE.md` | конституция (10 строк+3; лимиты DeepSeek/GigaChat; необратимые операции — только явное подтверждение) |
| `MEMORY.md` | 12 строк долгросрочных фактов + правило «перед вопросом о прошлом — сначала memory_search» |

## Преимущества
- **Память прошлых сессий при компрессии**: контекст не теряется при сжатии окна (FTS5 + temporal + консолидация).
- **Bitemporal**: valid_from/valid_to + закрытие устаревшего (sweep, не удаление), supersedes, conflict_flag на вставке.
- **4-канальный retrieval**: mindex LIKE + sessions-JSON + temporal fetch_active + knowledge_index (источники); арх-принцип «вытянуть с запасом → скоринг → топ-5»; Decay `score × 2**(-days/90)`.
- **Eval-метрика**: memory_eval 12 вопросов, база 7/12 (пессимистично, INVALID=0), после 6d/6e/6f — 10/12 без падения.
- **Бесплатный GigaChat**: консолидация/экстракция/рутина — не DeepSeek; DeepSeek только батч-задачи с явного слова (лимит 50 ₽ / 100 000 исходящих токенов/день).
- **startup_check**: 5 проверок при старте (4 PASS при живом реестре), degraded-режим вместо молчаливого старта.
- **FACTS_CORE в system prompt** — конституция дословно в живом промпте (44-45 КБ, блоки на месте).

## Известные разрывы (честно, не чинить здесь)
1. **memory_search**: 0 вызовов за 7 дней в `tool_audit.jsonl` — инструмент работает при явном вызове (тест A/B/C:
   перевод→2 строки сессий 11/12 дек; DeepSeek→402/баланс; вчера→расходы токенов 24/25 дек), но LLM сам его не зовёт.
   Правило есть в MEMORY.md («перед вопросом о прошлом — сначала memory_search»), в промпт оркестрации не вынесено —
   следующий заход: вынести правило в system prompt / MEMORY.md-секцию, иначе 0 вызовов останется.
2. **knowledge_index**: в eval (`score_question` 4-й канал) подключён, в живом Jarvis НЕ подключён — в `agent/**/*.py`
   ни одного упоминания `knowledge_index`. Место вызова: `agent/prompts/system.py::_temporal_facts_section()` рядом с
   `fetch_active` (та же точка сборки секции «активные факты») — НЕ чинить в этом заходе.
3. **UI пока китайский** — локализация исполняемых CJK-строк откачена (1a2ab16), видны иероглифы при входе; перевод —
   отдельный трек (этап локализации), не память.
4. **sweep на проде не запускался** (только dry-run: state would close 0, future-даты valid_from 2026-12-25 не закрываются);
   реальное закрытие — только с явного подтверждения (FACTS_CORE строка 10). `__sweep_backup__` оставить до конца этапа 6.
5. **memory_registry_populated**: check добавлен (WARN «запусти scan»); populate-кода в репо нет — реестр наполняется по
   требованию (4 ключа от 17.12), вердикт «так задумано», автозаполнение при старте не правили.

## Ссылки
- `PLAN_MEMORY.md` — этапы 0-7, статусы, базовая линия 7/12, хвосты этапа 6 (⑦⑧⑨).
- `FACTS_CORE.md` — конституция (неизменяемые инварианты).
- `LESSONS.md` — строка canon-drift (24.12), escape \b, _te_probe.py compile FAIL (след прошлого прогона).
- `memory_eval.md` — 12 вопросов, блок (3) 4 разрешённые темы, INVALID-пометки.
- `.jarvis/scripts/knowledge_index.py` — 4-й канал (LIKE намеренно; FTS5 phrase-запросы при тысячах документов — оговорка в комментарии).