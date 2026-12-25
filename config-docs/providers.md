# Руководство по подключению провайдеров J.A.R.V.I.S

> Способы подключения различных LLM-провайдеров, переменные окружения, протоколы подключения (Provider SDK).

---

## Быстрый способ: `jarvis --init`

```bash
jarvis --init
```

> Настройка, оптимизация и устранение неполадок двустороннего голосового диалога в реальном времени (/talk).

---

# Ввод после запуска (полностью терминальный дуплексный диалог в REPL; с 2026-09 отдельное окно больше не открывается)

> Требуется API Key Alibaba Cloud Bailian (DashScope). Голос — это **отдельный набор учётных данных, независимый от LLM**,
> как его настроить, см. ниже в разделе «Голосовой ключ: то, что нужно настроить в первую очередь».

| пункт | значение |
|---|---|
| переменные окружения | `DASHSCOPE_API_KEY` |
| протокол доступа（Provider SDK） | `openai`（OpenAI совместимо） |
| base_url | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| рекомендуемая модель | `qwen3.7-plus`（мультимодальныйЗрение） |
| в реальном времениголос | ✅ поддерживается（нужно `dashscope_api_key`） |
| глубокое рассуждение | ✅ поддерживается |

```toml
# configs/settings.toml
vendor = "dashscope"
provider_sdk = "openai"
model = "qwen3.7-plus"
base_url = "https://dashscope.aliyuncs.com/compatible-mode/v1"
```

Голос (озвучивание `TTS` и распознавание речи `STT`) **всегда идёт через Alibaba Cloud Bailian (DashScope)**, а модель диалога может
быть любой — DeepSeek / OpenAI / Claude. Поэтому это **два разных ключа**:

---

# 1. Интерактивный способ (рекомендуется)
/init            # мастер первого запуска; если голос не настроен, задаст ещё один вопрос
/init voice      # настроить/заменить голосовой Key (если уже настроено, но хочется сменить — используйте это)

| пункт | значение |
|---|---|
| переменные окружения | `DEEPSEEK_API_KEY` |
| протокол доступа（Provider SDK） | `openai`（OpenAI совместимо） |
| base_url | `https://api.deepseek.com/v1` |
| рекомендациямодель | `deepseek-v4-flash` |
| глубокое рассуждение | ✅ поддерживается（thinking={"type":"enabled"}） |

```toml
vendor = "deepseek"
provider_sdk = "openai"
model = "deepseek-v4-flash"
base_url = "https://api.deepseek.com/v1"
```

---

#    также можно записать в [realtime_talk] api_key в ~/.jarvis/settings.toml (то же самое поле)

| пункт | значение |
|---|---|
| переменные окружения | `OPENAI_API_KEY` |
| протокол доступа（Provider SDK） | `openai`（нативный） |
| base_url | `https://api.openai.com/v1` |
| рекомендуемая модель | `gpt-5.5` |
| глубокое рассуждение | ❌ неподдерживается |

```toml
vendor = "openai"
provider_sdk = "openai"
model = "gpt-5.5"
```

---

Ключ можно получить в [консоли Alibaba Cloud Bailian](https://bailian.console.aliyun.com/).

### Приоритет

Реализация только одна: `agent/config/voice_key.py`; её совместно используют три места — `/voice`, `/talk` и `/init`.

| пункт | значение |
|---|---|
| переменные окружения | `ZAI_API_KEY` |
| протокол доступа（Provider SDK） | `openai`（OpenAI совместимо） |
| base_url | `https://open.bigmodel.cn/api/paas/v4` |
| рекомендуемая модель | `glm-4.7-flash（бесплатномодель）` |
| глубокое рассуждение | ✅ GLM-4.7 вышеподдерживается |

```toml
vendor = "zhipu"
provider_sdk = "openai"
model = "glm-4.7-flash"
base_url = "https://open.bigmodel.cn/api/paas/v4"
```

До 2026-10 этот путь чтения был реализован в трёх экземплярах; у версии для `/voice` было два недостатка:

| пункт | значение |
|---|---|
| переменные окружения | `ZAI_API_KEY` |
| протокол доступа（Provider SDK） | `zai_sdk`（Zhipuнативный SDK） |
| base_url | ненужно（SDK автоподключение） |
| рекомендуемая модель | `glm-5.2` |

```bash
pip install zai-sdk
```

```toml
vendor = "zai"
provider_sdk = "zai_sdk"
model = "glm-5.2"
```

Оба недостатка исправлены, а в мастер первого запуска добавлен этот пункт (разбор см.

---

В REPL введите `/config` → в первой строке голосовой панели `голос Key` будет показано маскированное значение **и его источник**
(конфигурация / переменная окружения / повторное использование LLM / повторное использование верхнего уровня конфигурации). Если показано «не настроено», значит ключ действительно не настроен.

| пункт | значение |
|---|---|
| переменные окружения | `ANTHROPIC_API_KEY` |
| протокол доступа（Provider SDK） | `anthropic`（нативныйпротокол） |
| base_url | ненужно（SDK автоподключение） |
| рекомендуемая модель | `claude-sonnet-4.8` |
| глубокое рассуждение | ✅ нативный `thinking` блок |
| Поставщик | `vendor` | сейчас только `dashscope` |
```toml
vendor = "anthropic"
provider_sdk = "anthropic"
model = "claude-sonnet-4.8"
```

---

## Установка зависимостей

| пункт | значение |
|---|---|
| переменные окружения | `KIMI_API_KEY` |
| протокол доступа（Provider SDK） | `openai`（OpenAI совместимо） |
| base_url | `https://api.moonshot.cn/v1` |
| рекомендуемая модель | `kimi-k3` |

## Параметры конфигурации

---

# ── Голосовой двусторонний режим в реальном времени /talk ──
# realtime_* можно указывать как на верхнем уровне, так и в таблице [realtime_talk] (одно из двух; приоритет у таблицы)
realtime_model = "qwen-audio-3.0-realtime-flash"   # модель
realtime_voice = "longanqian"                        # тембр голоса
realtime_ws_url = ""                                 # пользовательская конечная точка WebSocket (пусто = по умолчанию DashScope)

| пункт | значение |
|---|---|
| переменные окружения | `MINIMAX_API_KEY` |
скажи "отключено"、"Джарвисотключено"、"Завершитьдиалог"、"до свидания"、"пока-пока"、"больше нечего" и т.п.，или нажмите `Ctrl+C`。| base_url（OpenAI совместимо） | `https://api.minimaxi.com/v1` |
| base_url（Anthropic совместимо） | `https://api.minimax.cn/anthropic` |
| рекомендуемая модель | `MiniMax-M3` |

event_log = false                                   # журнал временной шкалы событий (пишется в ~/.jarvis/logs/diag.log), по умолчанию выкл.
echo_suppress_with_aec = true                       # приглушать микрофон, пока AI говорит, для подавления остаточного эха (отключать рекомендуется только в наушниках)
half_duplex = true                                  # полудуплекс: микрофон отключён, пока AI говорит (стабильные многоходовые диалоги на внешних динамиках); для полного дуплекса в наушниках установите false
rescue = true                                       # спасение ответа: при «проглоченном» ходе повторно отправить response.create (по умолчанию вкл.)
turn_detection = "server_vad"                       # определение хода: server_vad (по умолчанию) / smart_turn
silence_ms = 500                                    # длительность тишины для остановки server_vad, мс (200~6000)
tools_mode = "builtin"                              # устарело: у Пятницы всегда builtin; all больше не действует
# Связка делегирования (по умолчанию выкл.): при включении регистрируется ещё один delegate_task, который выполняет фоновый Jarvis (уровень основного Agent —
# QueryLoop, все инструменты + субагенты); по завершении Пятница озвучивает результат одним голосом; разрешение ASK проходит голосовое подтверждение.

# ── Голосовое прерывание + списки слов (внимание: эти ключи должны быть в таблице [voice]; на верхнем уровне не действуют) ──

---

# Три списка слов: если не заданы, используются встроенные значения по умолчанию; если заданы — полностью переопределяют их (а не дополняют).
| `Нет библиотеки websockets` | `pip install websockets` |wake_words = ["Джарвис", "Jarvis"]     # как будить его в режиме ожидания (первый элемент показывается в баннере ожидания)
exit_words = ["отключено", "пока-пока"]          # заставить его уйти/перейти в ожидание
interrupt_words = ["замолчать", "стоп"]       # прервать во время озвучивания (нужно barge_in = true)

| пункт | значение |
|---|---|
| переменные окружения | `MIMO_API_KEY` |
| протокол доступа（Provider SDK） | `openai` |
| base_url | `https://api.mimo.chat/v1` |
| рекомендуемая модель | `mimo-v2.5` |

---

# ── Настройки TTS (режим /voice и озвучивание ответов AI) ──

| пункт | значение |
|---|---|
| переменные окружения | `TOKENHUB_API_KEY` |
| протокол доступа（Provider SDK） | `openai` |
| base_url | `https://tokenhub.tencentmaas.com/v1` |
| рекомендуемая модель | `hy4` |

model = "qwen3-asr-flash-realtime"   # единственный бэкенд, передаётся в DashScope как есть
max_seconds = 15.0       # максимальная длительность одной записи в секундах (клиентский резервный тайм-аут)
silence_seconds = 1.5    # сколько секунд непрерывной тишины на серверном VAD считается завершением речи

---

## AEC: подавление эха

| пункт | значение |
|---|---|
| переменные окружения | `STEPFUN_API_KEY` |
| протокол доступа（Provider SDK） | `openai` |
| base_url | `https://api.stepfun.com/v1` |
| рекомендуемая модель | оставить пустым（по консолимодель id заполнить） |

---

При использовании внешних динамиков микрофон улавливает звук, воспроизводимый динамиками, из-за чего Jarvis «слышит самого себя» и ложно срабатывает. AEC (Acoustic Echo Cancellation) устраняет эхо алгоритмически.

| пункт | значение |
|---|---|
| переменные окружения | `ARK_API_KEY` |
| протокол доступа（Provider SDK） | `openai` |
| base_url | `https://ark.cn-beijing.volces.com/api/v3` |
| рекомендуемая модель | оставить пустым (по подключению точка / модель id заполнить） |

---

После установки при запуске `/talk` автоматически отображается:

| пункт | значение |
|---|---|
| переменные окружения | `QIANFAN_API_KEY` |
| протокол доступа（Provider SDK） | `openai` |
| base_url | `https://qianfan.baidubce.com/v2` |
| рекомендуемая модель | оставить пустым（по консолимодель id заполнить） |

---

### Как прерывание работает по принципу «заговорил — сразу остановилось» (2026-11-25)

| пункт | значение |
|---|---|
| переменные окружения | `MAAS_API_KEY` |
| протокол доступа（Provider SDK） | `openai` |
| base_url | `https://api.modelarts-maas.com/openai/v1` |
| рекомендуемая модель | `openpangu-2.0-pro` |

---

### xAI (модели серии Grok)

| пункт | значение |
|---|---|
| переменные окружения | `XAI_API_KEY` |
| протокол доступа（Provider SDK） | `openai` |
| base_url | `https://api.x.ai/v1` |
| рекомендуемая модель | оставить пустым（по консолимодель id заполнить） |

---

| `Нет библиотеки pyaudio` | скачать whl установка |
| пункт | значение |
|---|---|
| протокол доступа（Provider SDK） | `openai` |
| base_url | `https://api.siliconflow.cn/v1` |
| рекомендуемая модель | `deepseek-ai/deepseek-v4-flash` |

> Платформа хостинга открытых моделей, поддерживает DeepSeek/Qwen/Llama и др.

---

### Google AI (модели серии Gemini)

| пункт | значение |
|---|---|
| протокол доступа（Provider SDK） | `openai` |
| base_url | `https://generativelanguage.googleapis.com/v1beta/openai` |
| рекомендуемая модель | `gemini-2.5-flash` |

---

### Другие (OpenAI-совместимые сервисы)

Можно подключить любой сервис, поддерживающий интерфейс OpenAI `/v1/chat/completions`:

```toml
vendor = "my-service"
provider_sdk = "openai"
model = "your-model-name"
base_url = "https://your-api-endpoint.com/v1"
```

Включая, но не ограничиваясь: локальные модели Ollama, vLLM, Groq, Together AI, Fireworks и др.

---

## Добавление пользовательской модели в список /models

```toml
# ~/.jarvis/settings.toml

[llm.custom_models."my-custom-model"]
name = "my-custom-model"
base_url = "https://api.example.com/v1"
api_key = "sk-xxx"
provider_sdk = "openai"
model_type = "multimodal"
vendor = "openai"
```

Или в REPL запустите `/models` → выберите «+ Добавить другую модель» для интерактивного добавления.

---

## Переключение модели

```bash
# В REPL
/model deepseek-v4-flash       # сопоставление по префиксу
/models                     # интерактивный выбор из списка

# CLI
jarvis --model deepseek-v4-flash
```
