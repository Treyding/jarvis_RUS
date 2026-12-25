<div align="center">
  <img src="https://raw.githubusercontent.com/aceFelix/jarvis/master/assets/jarvis-reactor-header.svg" alt="J.A.R.V.I.S." width="100%"/>
</div>

# J.A.R.V.I.S.

<div align="center">

<a href="https://github.com/aceFelix/jarvis/blob/master/LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-blue.svg" alt="License: Apache 2.0" /></a>
<a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue.svg" alt="Python 3.11-3.14" /></a>
<a href="https://www.npmjs.com/package/@acefelix/jarvis"><img src="https://img.shields.io/npm/v/@acefelix/jarvis?logo=npm&logoColor=white" alt="npm version" /></a>
<a href="https://pypi.org/project/jarvis-agent/"><img src="https://img.shields.io/pypi/v/jarvis-agent?logo=python&logoColor=white" alt="PyPI version" /></a>
<a href="https://github.com/aceFelix/jarvis/actions"><img src="https://github.com/aceFelix/jarvis/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
<a href="https://github.com/aceFelix/jarvis"><img src="https://img.shields.io/github/stars/aceFelix/jarvis?style=social" alt="GitHub stars" /></a>

</div>

> **J**ust **A** **R**ather **V**ery **I**ntelligent **S**ystem
>
<!-- Связанный issue: Fixes #123. Для новой функции опишите сценарий использования и проблему -->
## Как проверить

<!-- Приведите фактически выполненные команды и результаты, чтобы reviewer мог воспроизвести -->
## Область влияния

- [ ] Изменены внешние интерфейсы / параметры конфигурации / поведение команд
- [ ] Только внутренняя реализация
- [ ] Требуется синхронизация документации
## Чек-лист

---

## Установка

```bash
npm install -g @acefelix/jarvis
```

После завершения установки можно запустить:

```bash
jarvis
```

**Требования к среде**: Node.js 18+ и Python 3.11+ (ядро Jarvis реализовано на Python, npm-пакет отвечает за автоматическую установку).
при установке всплывает **меню выбора функций**, необязательно устанавливать голос, управление GUI, автоматизацию браузера, камеру, MCP и другие возможности;
Нажмите Enter — установить всё, ввод номеров через запятую (например `1,3,5`) — установка по потребности, `0` — установить только ядро.

> Можно также установить напрямую через Python: `pip install "jarvis-agent[all]"` или `uv tool install "jarvis-agent[all]"` (быстрее).
> подробно способ установки и системные зависимости для каждой платформы см. в [руководстве по установке](https://github.com/aceFelix/jarvis/blob/master/docs/guide/installation.md).

## Быстрый старт

```bash
jarvis --init    # интерактивныйконфигурация：выборвендор → подтвердитьмодель → ввод Key → автопроверкаподключение → сохранить
1. **Использует только переменные окружения**——если key Записать вконфигурацияфайл（`dashscope_api_key`）, это вообще не вступает в силу；```

2. **Безусловный откат основного LLM key**——после переключения LLM на DeepSeek он использует key DeepSeek   подключается к Alibaba Cloud, неизбежно 401；а Ошибка говорит только “TTS подключениеСоздатьсбой”，совершенно не видно, что это смешение key.- всеконфигурацияв `~/.jarvis/` (settings.toml + models.toml），`/mode` переключитьправарежим，`/think` настройкаглубокое рассуждение
В REPL введи `/config` → первая строка панели голос `голос Key` покажет после Маскирование значение**и его источник**
## Зачем нужен JARVIS?

| `voice_wake_words` (`[voice].wake_words`) | встроенный словарь | слова пробуждения. Пусто = использовать встроенные значения по умолчанию из `voice_config.py`; если задано — полностью перекрывает их. Кроме буквального совпадения участвует в **фонетическом сопоставлении по пиньинь** («Джарвис» может разбудить «Джавис», «Цзя Вэйсы» и т.п. близкие по звучанию написания), одновременно передаётся как горячее слово ASR. Слой пиньинь действует только для слов из ≥3 китайских иероглифов (чтобы «Цзя Вэй» не совпадало с «Цзя Вэй Групп»). Зависимость `pypinyin` (необязательная зависимость `[voice]`), при отсутствии автоматически откатывается к буквальному сопоставлению. Первый пункт отображается в баннере ожидания ||---|---|
Хочешь узнать конкретно Какой именно key（а не являетсяТолько `sk-a...z123` такое Маскированиезначение, совпадает ли），Напрямую запусти`/init voice`：он сначала напечатает текущийсостояние, затем спросит тебя новое значение, Enter — сохранитьТекущее состояние、не изменит по ошибке。- **PyAudio**：Windows — возможно, нужно из [здесь](https://www.lfd.uci.edu/~gohlke/pythonlibs/#pyaudio) скачать whl установка
## Ключевые возможности

- **websockets**：уже входит в основные зависимости, вместе с `pip install` автоустановка（начиная с 2026-09，не требуетсявручнуюустановка）|---|---|
# realtime_* запись разрешена как на верхнем уровне, так и запись разрешена внутри таблицы [realtime_talk]（выбери одно из двух，приоритет внутри таблицы）echo_suppress_with_aec = true                       # когда AI говорит, приглушать микрофон и подавлять остаточное эхо（отключать рекомендуется только в наушниках）half_duplex = true                                  # полудуплекс：во время речи AI заглушать микрофон（при внешнем воспроизведении стабильные многоходовые）；в наушниках полный дуплекс установить falserescue = true                                       # спасение ответа：при проглатывании хода повторно отправить response.create（по умолчанию включено）| 🧠 **Четыре уровняпамять** | сеансСохранить на диск + долгосрочная память + Профильпамять（автоИзвлечение）+ Постоянная карточка персонажа（P6），Чем больше пользуетесь, тем лучше понимает вас |
turn_detection = "server_vad"                       # определение хода：server_vad（по умолчанию）/ smart_turnsilence_ms = 500                                    # server_vad длительность тишины для определения остановки ms（200~6000）tools_mode = "builtin"                              # устарело：Пятница фиксированно builtin；all больше невступает в силу
**Свобода подключения**: поддерживаются 17 провайдеров (Alibaba Cloud Bailian DashScope / DeepSeek / Zhipu BigModel / Moonshot AI / Xiaomi MIMO / MINIMAX / Tencent Cloud TokenHub / StepFun / Volcengine Ark / Baidu Qianfan / Huawei Cloud MaaS / OpenAI / Google AI / Anthropic / xAI / SiliconFlow / пользовательский совместимый сервис), `/models` — изменение двойным щелчком и горячее переключение во время работы.

## Демонстрация работы

<div align="center">

<img src="https://raw.githubusercontent.com/aceFelix/jarvis/master/assets/screenshots/desktop-workbench0.png" alt="jarvis-desktop рабочая среда" width="640"/>

<img src="https://raw.githubusercontent.com/aceFelix/jarvis/master/assets/screenshots/repl-chat0.png" alt="терминальный REPL" width="640"/>

<em>Настольная рабочая среда и терминальный REPL · больше скриншотов см. в репозитории GitHub</em>

</div>

## Узнать больше

# связка делегирования（по умолчанию выключено）：после включения регистрируется ещё один delegate_task, который выполняет фоновый Джарвис（уровня основной Agent# QueryLoop，полностьюинструмент + дочерний Agent）выполнить，после завершения Пятница одним голос (тембр) произнести вслух；права ASK проходят через голосподтвердить。- 🖥️ desktop-приложение：[jarvis-desktop](https://github.com/aceFelix/jarvis-desktop)

delegate_timeout_s = 120            # общий лимит времени одной делегации（секунд）delegate_max_l2_agents = 3          # Джарвис может параллельно запускать дочерних Agent верхний предел（листья）
## Обратная связь

J.A.R.V.I.S. всё ещё находится на **этапе разработки и проверки**; если при использовании возникнут проблемы, присылайте отзывы: **13985465782@163.com**.

## Лицензия

Apache License 2.0 © aceFelix
