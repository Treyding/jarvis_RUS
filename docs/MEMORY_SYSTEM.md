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
1. **memory_search**: ~~0 вызовов за 7 дней (Ф2 аудит 26.12)~~ — ЗАКРЫТО Этапом 8: `_auto_retrieval_section(last_user_text, workdir)`
   подмешивает top-3 из memory_index (FTS5 MATCH) в system prompt на каждое сообщение (порог len(last_user_text)>=10).
   LLM теперь получает факты из прошлого автоматически, без явного вызова инструмента тест A/B/C (перевод→2 строки сессий
   11/12 дек; DeepSeek→402/баланс; вчера→расходы 24/25 дек) остаётся эталоном; блок «## Релевантные факты из прошлого (авто)»
   рендерится при непустом тексте (1593 байт на «перевод»), при пустом/коротком — не добавляется (не тратим ресурсы).
2. **knowledge_index**: ~~только eval, в живом не подключён (Ф2 аудит 26.12)~~ — ЗАКРЫТО Этапом 8: та же `_auto_retrieval_section`
   берёт top-3 из `knowledge_index.db` (`search(phrases, limit=3)`, LIKE по body — FTS5 phrase при тысячах документов, оговорка в комментарии)
   рядом с memory-результатом в тот же блок «## Релевантные факты из прошлого (авто)». Сбой любого канала в try/except не валит сборку промпта.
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

### Автоматический retrieval (Этап 8, 26.12)
`_auto_retrieval_section(last_user_text, workdir)` в `agent/prompts/system.py` (вызывается из `build_system_prompt`/`compose_system_prompt` join-блока рядом с `_temporal_facts_section`; `last_user_text` передаётся параметром из engine/query-loop, порог len>=10). Подмешивает top-3 из `memory_index.db` (FTS5 MATCH) + top-3 из `knowledge_index.db` (search по body, LIKE) в блок «## Релевантные факты из прошлого (авто)» — не более 6 строк по 200 символов; при пустом блоке заголовок не добавляется. Размер живого промпта: базовый ~45347 байт (startup_check PASS), с непустым last_user_text +~1593 байт (≈48 тыс., <50000 лимита). Разрывы №1/№2 закрыты; до Этапа 8 — только в eval-контуре.

