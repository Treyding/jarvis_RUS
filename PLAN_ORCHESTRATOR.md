# PLAN_ORCHESTRATOR.md — подробный план Этапа 9 «оркестратор-мост»

Статус: план зафиксирован 2026-12-27, работа отложена (после Этапа 8 + папки + стресс-теста).
Работу НЕ начинать — только план. DeepSeek не звать. Продакшн-базы не трогать. Секреты не печатать.
Пользователь — финальный арбитр (y на каждый pending).

## 0. Цель и границы
- Цель: автоматизировать цикл «отчёт → оркестратор → промпт → очередь → Джарвис → отчёт → верификатор → вердикт». Оркестратор читает PLAN_MEMORY (что делают), last_report (что уже сделано), собирает промпт задачи и ставит в очередь; Джарвис при старте видит pending и исполняет; верификатор (read-only) проверяет артефакты и даёт PASS/FAIL.
- НЕ заменяет пользователя: финальное решение по каждому pending — за пользователем (y/N при старте). НЕ заменяет внешнего ассистента: архитектурные решения остаются снаружи, оркестратор только спускает сформулированные задачи.
- ГРАНИЦЫ: оркестратор и верификатор — read-only (не пишут в прод-базы memory_index.db/temporal.db/knowledge_index.db; не правят FACTS_CORE/PLAN_MEMORY кроме очереди/отчёта/лога). Лимит DeepSeek: 50₽/день или 100k исходящих токенов (что раньше) — FACTS_CORE; рутинные LLM-вызовы — GigaChat, DeepSeek только --deep (верификатор/иликестратор по явному слову пользователя). Эмбеддинги и поиск — всегда локально, никогда через платный API.
- Связь с памятью: отдельный проект, НЕ смешивать с memory-системой (память = Этапы 1–8, PLAN_MEMORY.md).

## 1. Архитектура (ASCII)
```
                     y (исполнить) / N (отклонить)
  Пользователь ──────────────────────────────────┐
       ▲                                        ▼
  верификатор ◄── PASS/FAIL ─── отчёт (reports/last_report.md)
       ▲                                        │  (пишет Джарвис после исполнения)
       │ read-only (DeepSeek --deep)            │
       │                                        ▼
  Верификатор ─── вердикт ───► Джарвис (исполняет задачу; startup_check показывает pending)
       ▲                                        ▲
       │                                        │
  Очередь (orchestrator_queue.json) ◄── enqueue ─── Оркестратор (scripts/orchestrator.py, GigaChat)
       ▲                                        │
       │                                   промпт из PLAN_MEMORY + last_report
       ▲                                        ▼
  Джарвис при старте: startup_check WARN «есть промпт, выполнить? [y/N]» → если y — исполняет и пишет отчёт
```
Поток: пользователь формулирует задачу (или оркестратор сам читает PLAN_MEMORY «что делают» и предлагает) → оркестратор (GigaChat, --dry-run чтобы не тратить) собирает промпт → enqueue в orchestrator_queue.json (status=pending) → при старте Джарвиса startup_check видит pending → WARN «есть промпт, выполнить? [y/N]» → y: Джарвис исполняет, пишет reports/last_report.md → верификатор (--deep, read-only DeepSeek) проверяет артефакты (git log, py_compile, PLAN_MEMORY, файлы) → вердикт PASS/FAIL → пользователь подтверждает.

## 2. Компоненты (таблица)

| Компонент | Путь | Что делает | Кто пишет |
|---|---|---|---|
| Очередь | `C:\Jarvis\home\.jarvis\orchestrator_queue.json` | список задач: {id, prompt, status: pending/running/done/rejected, created_at, done_at, iterations}; атомарная запись (tmp+rename) | orchestrator.py (enqueue), Джарвис (status→running/done), startup_check (читает pending) |
| Последний отчёт | `C:\Jarvis\home\.jarvis\reports\last_report.md` | что сделано в последнем исполнении (артефакты, коммит, что осталось) — вход верификатору и оркестратору (не повторять сделанное) | Джарвис после исполнения |
| Оркестратор | `C:\Jarvis\runtime\venv\Lib\site-packages\agent\scripts\orchestrator.py` (копия repo) | CLI: --dry-run (не зовёт LLM, только печатает промпт), --deep (DeepSeek верификатору, НЕ рутина), --session (одна задача из очереди). read_plan_memory (≈40 строк: что делают, готовые этапы, хвосты), read_last_report (что уже сделано — не повторять), build_prompt (план+отчёт→промпт задачи), call_llm (GigaChat; DeepSeek только --deep + явное слово пользователя), enqueue, log_cost | Этап 9b |
| Верификатор | `C:\Jarvis\runtime\venv\Lib\site-packages\agent\scripts\verifier.py` (копия repo) | CLI: --report (путь last_report.md), --deep (DeepSeek read-only; иначе локальные проверки). read_report (первые 5 строк: что делали), check_artifacts локально (git log —oneline -5, py_compile изменённых .py, PLAN_MEMORY строки этапов [x], существование файлов из отчёта), вердикт PASS/FAIL одной строкой + причины. НЕ исполняет, не пишет в прод/БД/память | Этап 9c |
| Хук старта | `startup_check` (CHECKS_REGISTRY: register_check("orchestrator_pending")) | читает очередь: если есть status=pending → WARN «есть промпт: <первая строка>, выполнить? [y/N]», показывает счётчик pending; при y — не исполняет сам, только сигнал Джарвису (исполнение — отдельный шаг, не в startup_check) | Этап 9d |
| Лог расходов | `C:\Jarvis\home\.jarvis\logs\orchestrator_costs.jsonl` | по задаче: {ts, kind: orchestrator|verifier, model, input_tokens, output_tokens, rubles, daily_total}; check_daily_limit(50₽/100k токенов) — стоп при превышении, в очередь не ставить | Этап 9e (orchestrator/verifier логируют, check_daily_limit в общем модуле) |

## 3. Подэтапы 9a–9g (детально)

- **9a (≈30 мин)** — очередь + last_report.md + costs.jsonl + валидатор схемы.
  - схема `orchestrator_queue.json`: список объектов {id: str(uuid)[:8], prompt: str (≤1500), status: pending|running|done|rejected, created_at: ISO, done_at: ISO|null, iterations: int (≤5)}; атомарная запись (write tmp → os.replace).
  - `reports/last_report.md` — первые 5 строк: что делали / коммит / артефакты / что осталось; остальное — деталь.
  - `logs/orchestrator_costs.jsonl` — одна строка на задачу, `daily_total` обновляется при чтении (скользящее окно 24ч).
  - валидатор `validate_queue(path)` → (ok, err): дубли id, iterations>5 → rejected, неизвестный status, prompt>1500 → обрезка с маркером; вызывается при enqueue и в startup_check.
  - НЕ начинает исполнение. Тест: enqueue ×3 (pending/running/done), validate_queue ловит дубль id и iterations=6→rejected.
- **9b (≈1.5 ч)** — `scripts/orchestrator.py` (CLI `--dry-run`, `--deep`, `--session`).
  - `read_plan_memory()` — парсит PLAN_MEMORY.md: раздел «что делают» (заготовки), готовые Этапы `[x]`, хвосты `[ ]` (текущие невыполненные). ≈40 строк кода.
  - `read_last_report()` — первые 5 строк last_report.md (что сделано — не повторять в промпте).
  - `build_prompt(plan, report)` — промпт задачи для LLM: цель, что уже сделано (не повторять), что делают (из PLAN_MEMORY), границы (read-only, лимит DeepSeek, пользователь-арбитр), формат выхода (строка очереди).
  - `call_llm(prompt, deep=False)` — GigaChat по умолчанию; DeepSeek только `--deep` И явное слово пользователя в prompt («проверь через DeepSeek») — иначе GigaChat; таймаут 90с, chunked (урок: не блокировать 90+с). Возвращает текст промпта-задачи.
  - `enqueue(prompt, status="pending")` — validate_queue → атомарная запись в orchestrator_queue.json.
  - `log_cost(kind, model, in_tok, out_tok)` — строка costs.jsonl + check_daily_limit (превышение → не ставить, вернуть (False, reason)).
  - `--dry-run`: печатает промпт, НЕ зовёт LLM, НЕ ставит в очередь, НЕ логирует расход. `--session`: берёт первый pending, зовёт call_llm, enqueue. `--deep`: только для верификатора/явного слова.
  - НЕ исполняет. НЕ пишет в прод-базы/память/FACTS_CORE (только очередь/отчёт/лог).
- **9c (≈1 ч)** — `scripts/verifier.py` (CLI `--report <path>`, `--deep`; read-only).
  - `read_report(path)` — первые 5 строк (что делали); не читает весь файл.
  - `check_artifacts(report_text)` — ЛОКАЛЬНО, read-only: `git log --oneline -5` (коммит из отчёта есть?), `py_compile` изменённых .py (0 ошибок?), строки PLAN_MEMORY этапов [x]?, файлы из отчёта существуют? (glob). Не зовёт сеть/DeepSeek без --deep.
  - вердикт одной строкой: `PASS` или `FAIL: <причины через ;>` (дубли строк нет).
  - `--deep`: опциональный LLM-взгляд (DeepSeek read-only, лимит 50₽/день, не для рутины) — поверх локальных проверок, не вместо; без --deep — только локально (0 ₽).
  - НЕ исполняет, не пишет в БД/прод/память. Только чтение + вердикт.
- **9d (≈30 мин)** — хук `register_check("orchestrator_pending")` в startup_check (CHECKS_REGISTRY).
  - читает orchestrator_queue.json: count status=pending; если есть → WARN «есть промпт: <первая строка первого pending>, выполнить? [y/N]» (показывает счётчик); y — не исполняет (исполнение — отдельный шаг Этапа 9f), только сигнал (файл-флаг `orchestrator_run.flag` или возвращаемый статус RUN_NOW для движка). NO → оставляет pending (не снимает).
  - не блокирует старт (read-only json, <5ms); FAIL только если очередь невалидна (validate_queue False).
- **9e (≈30 мин)** — `logs/orchestrator_costs.jsonl` + `check_daily_limit`.
  - `check_daily_limit(kind)` — скользящее окно 24ч по costs.jsonl: сумма ₽ ≤50 и output_tokens ≤100k (FACTS_CORE, что раньше); превышение → (False, reason), orchestrator не ставит задачу, verifier без --deep (0 ₽) работает.
  - лог каждой платной задачи: input/output токены раздельно + ₽ + daily_total (как FACTS_CORE требует).
  - рутинные вызовы (--dry-run, локальные проверки verifier) — 0 ₽, не логируются как платные.
- **9f (≈1 ч)** — E2E-тест полного цикла (без DeepSeek, --dry-run + локальный verifier).
  - шаги: (1) orchestrator --dry-run → промпт сформирован (не пустой, ≤1500), в очередь НЕ поставлено, costs.jsonl пуст; (2) enqueue ручного pending (без LLM); (3) Джарвис-старт (эмуляция startup_check) → WARN pending показан, y → флаг RUN_NOW; (4) исполнение-эмуляция: пишет reports/last_report.md (5 строк: «сделано: E2E», коммит-стоп); (5) verifier --report (без --deep) → check_artifacts: git log есть, py_compile 0 ошибок, PLAN_MEMORY [x], файл существует → вердикт PASS (одной строкой); (6) очередь: done, iterations=1, costs.jsonl 0 платных строк.
  - артефакты теста — временные (в workspace/.tmp), удалить после. Прод-базы/MEMORY.md не трогать.
- **9g (опционально, ≈1 ч)** — интеграция с auto-retrieval (Этап 8): pending из очереди попадает в `_auto_retrieval_section` / system prompt как `[orchestrator] pending: N — «<первая строка>»` (только при непустом last_user_text, len≥10, как существующий блок) ИЛИ оставить только startup_check (минимально — только 9d). Решить при исполнении: если pending нужен между стартами (не только при старте) → 9g-lite (блок в composed при живом ходе); иначе — только 9d. НЕ начинать сейчас.

## 4. Риски и защита (таблица)

| Риск | Защита |
|---|---|
| Зацикливание (оркестратор→Джарвис→отчёт→оркестратор…) | жёсткий лимит iterations ≤5 на задачу (validate_queue: 6→rejected); ENQUEUE при iterations≥5 запрещён; в промпт добавляется «итераций осталось N» |
| Расход DeepSeek (50₽/день / 100k токенов) | check_daily_limit при каждом enqueue/verifier --deep; рутина — GigaChat/или локально (0 ₽); лог каждой платной задачи (input/output раздельно + ₽); превышение → не ставить, verifier без --deep |
| Оркестратор пишет в прод/память | оркестратор read-only по прод-базам/FACTS_CORE/PLAN_MEMORY (пишет только очередь/отчёт/лог); в промпте явно «не правь прод» |
| Верификатор исполняет вместо проверки | verifier ТОЛЬКО read-only (git log, py_compile, glob, первые 5 строк отчёта); не зовёт инструменты записи, не исполняет задачу |
| Пользователь не арбитр | каждый pending → WARN при старте с y/N; y не исполняет сам (только флаг RUN_NOW — исполнение отдельным шагом); N оставляет pending (не снимает молча) |
| Секреты в логе/очереди | costs.jsonl/очередь/отчёт — без api_key/токенов (только in/out токены + ₽); в промпте оркестратора не подставлять ключи |
| Прод-базы тронуты | 9a–9g работают только с orchestrator_queue.json / reports/last_report.md / logs/orchestrator_costs.jsonl + workspace/.tmp для E2E; temporal.db/memory_index.db/knowledge_index.db/FACTS_CORE/MEMORY.md не трогать |
| Дубль работы (оркестратор повторяет сделанное) | read_last_report (первые 5 строк) подмешивается в промпт «что уже сделано — не повторять»; 9b обязательный шаг |

## 5. Сроки (заходы, НЕ начинать)
- Заход 1 = 9a + 9b (очередь/отчёт/лог + orchestrator.py): ~2 ч.
- Заход 2 = 9c + 9d (verifier.py + хук startup_check): ~1.5 ч.
- Заход 3 = 9e + 9f (лимит расходов + E2E-тест): ~1.5 ч.
- Заход 4 = 9g (опционально, интеграция с auto-retrieval или только startup_check): ~1 ч.
- Итого ~5–6 ч, 3–4 захода. После 9f — критерии приёмки; 9g решать по факту (нужен ли pending между стартами).

## 6. Критерии приёмки (чек-лист после 9f)
- [ ] очередь: enqueue/validate_queue (дубль id, iterations>5→rejected, prompt>1500→обрезка), атомарная запись.
- [ ] orchestrator.py: --dry-run печатает промпт без LLM/расхода; read_plan_memory (≈40 строк), read_last_report (первые 5 строк), build_prompt, call_llm (GigaChat; DeepSeek только --deep+явное слово), enqueue, log_cost.
- [ ] verifier.py: --report → вердикт PASS/FAIL одной строкой + причины; check_artifacts (git log, py_compile, PLAN_MEMORY [x], файлы существуют) локально read-only; --deep опционально.
- [ ] startup_check: register_check("orchestrator_pending") — WARN с первой строкой pending + счётчиком, y→RUN_NOW (флаг), N→оставить pending; не блокирует старт.
- [ ] logs/orchestrator_costs.jsonl + check_daily_limit (50₽/100k, скользящее 24ч); превышение → стоп.
- [ ] E2E 9f пройден: dry-run→enqueue→WARN→y→last_report.md→verifier PASS→queue done/iterations=1/0 платных строк; временные артефакты удалены.
- [ ] PLAN_MEMORY.md: Этапы 9a–9f `[x]` после приёмки; 9g `[ ]` (опционально).

## 7. Где хранится
- `C:\Jarvis\home\.jarvis\workspace\PLAN_ORCHESTRATOR.md` — этот подробный план (разделы 0–7), источник истины по Этапу 9. В repo НЕ коммитить (как PLAN_MEMORY — в `.jarvis/workspace`).
- `C:\Jarvis\home\.jarvis\workspace\PLAN_MEMORY.md` — ссылка «Этап 9 — оркестратор-мост [ ] (подробный план в PLAN_ORCHESTRATOR.md, разделы 0–7)» + статусы 9a–9g `[ ]` (не начаты); сам план сюда не дублировать, только ссылка и статусы.
- `MEMORY.md` — не трогать.
- Рабочие артефакты (при исполнении, НЕ сейчас): `C:\Jarvis\home\.jarvis\orchestrator_queue.json`, `C:\Jarvis\home\.jarvis\reports\last_report.md`, `C:\Jarvis\runtime\venv\Lib\site-packages\agent\scripts\orchestrator.py` (+repo-копия), `...\verifier.py`, `C:\Jarvis\home\.jarvis\logs\orchestrator_costs.jsonl`.