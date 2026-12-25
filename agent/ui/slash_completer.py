"""终端 REPL 的斜杠命令注册表与自动补全。

从 `agent/ui/cli.py` 拆出（RichCLI 已远超单文件 800 行上限）。本模块只管
"输入助手指引"这一件事：命令清单、工具名的语音描述，以及 prompt_toolkit
补全器的候选生成；渲染与交互循环仍留在 cli.py 的 RichCLI。

拆分后 cli.py 以别名方式重新导入（``SlashCompleter as _SlashCompleter`` 等），
8.  поэтому в существующих точках вызова、тестах и документации `from agent.ui.cli import SLASH_COMMANDS`
路径全部保持不变。

补全器在无 prompt_toolkit 的环境下也能声明：用 Completer / Completion /
CompleteEvent 的哑元基类兜底，避免 ImportError 连带拖垮整个 CLI 模块。

@author aceFelix
"""

from __future__ import annotations

from typing import Any

try:
    from prompt_toolkit.completion import CompleteEvent, Completer, Completion
    from prompt_toolkit.document import Document
    from prompt_toolkit.formatted_text import FormattedText

    _HAS_PT = True
except ImportError:  # pragma: no cover
    _HAS_PT = False

    # 无 prompt_toolkit 时提供哑元类，让 SlashCompleter 能声明
    class Completer:  # type: ignore[no-redef]
        pass

    class Completion:  # type: ignore[no-redef]
        pass

    class CompleteEvent:  # type: ignore[no-redef]
        pass

    class Document:  # type: ignore[no-redef]
        pass

    class FormattedText:  # type: ignore[no-redef]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass


# ---- 斜杠命令注册表 ----

#: 全部可用命令 (name, description) 列表。main.py / daemon.py 的 REPL 循环按此列表补全。
SLASH_COMMANDS = [
    ("/exit",       "Выйти из Джарвиса"),
    ("/quit",       "Выйти из Джарвиса"),
    ("/q",          "Выйти из Джарвиса (сокр. /exit)"),
    ("/help",       "Показать справку по всем командам"),
    ("/h",          "Показать справку (сокр. /help)"),
    ("/mode <m>",   "Переключить режим прав (default/plan/accept_edits/yolo)"),
    ("/away",        "Перейти в режим без надзора (подтверждения отклоняются и попадают в список ожидания)"),
    ("/back",        "Завершить away (озвучить сводку списка ожидания и очистить)"),
    ("/pending",     "Просмотреть список ожидающих подтверждений"),
    ("/lease",       "Выдать авторизованную аренду (/lease список | revoke <id> | <имя_инструмента> [путь] [минуты] выдача)"),
    ("/model <префикс>","Переключить модель по префиксу (поддерживается нечёткий ввод)"),
    ("/models",     "Интерактивный выбор или добавление модели"),
    ("/reset",      "Очистить историю диалога и начать заново"),
    ("/clear",      "Очистить историю диалога (синоним /reset)"),
    ("/compact",    "Вручную сжать контекст (резюмировать старые сообщения, экономия токенов)"),
    ("/context",    "Показать использование окна контекста (по ролям)"),
    ("/cost",       "Показать расход токенов и оценку стоимости за сессию (включая долю попаданий в кэш)"),
    ("/c",          "Показать статистику стоимости (сокр. /cost)"),
    ("/doctor",     "Диагностика системы (окружение/конфигурация/журнал/статистика самовосстановления)"),
    ("/net",        "Сетевая диагностика (исходящий канал/доступность движков и сайтов), разбор блокировок и прокси"),
    ("/update",     "Проверить и обновить jarvis до последней версии (применяется после перезапуска)"),
    ("/config show","Показать действующую полную конфигурацию (LLM/MCP/пользовательские модели и т.п.)"),
    ("/theme",      "Просмотр/переключение темы терминала (jarvis / neon); preview — только предпросмотр"),
    ("/theme <name>", "Переключить и сохранить тему терминала; анимация запуска применится при следующем старте"),
    ("/theme preview <name>", "Предпросмотр темы-реактора, без сохранения"),
    ("/theme reset", "Вернуть тему терминала по умолчанию jarvis"),
    ("/config list","Показать изменяемые настройки (протокольный ключ / текущее значение / требуется ли подтверждение)"),
    ("/config set <ключ> <значение>","Изменить одну настройку (для требующих подтверждения сначала предпросмотр, затем --yes для выполнения)"),
    ("/init",       "Три вопроса при первом запуске (поставщик/ключ/модель, загрузка моделей по желанию); /init full — полное сопровождение"),
    ("/me",         "Просмотреть профиль пользователя; /me init — повторно пройти три вопроса"),
    ("/me set name <значение>", "Изменить имя"),
    ("/me set gender <значение>", "Изменить пол (мужской/женский/другое/не указано)"),
    ("/me set address <значение>", "Изменить, как Джарвис к Вам обращается"),
    ("/me clear <поле>", "Очистить одно из: имя / пол / обращение"),
    ("/me reset",   "Предпросмотр сброса; /me reset yes — подтверждение"),
    ("/me undo",    "Восстановить предыдущий профиль пользователя"),
    ("/workdir",    "Посмотреть текущий рабочий каталог и каталог по умолчанию на рабочем столе"),
    ("/workdir <путь>", "Создать и назначить каталогом по умолчанию на рабочем столе"),
    ("/workdir default", "Использовать рекомендуемый ~/.jarvis/workspace"),
    ("/workdir reset", "Очистить каталог по умолчанию на рабочем столе"),
    ("/rewind [n]", "Откатить последние n сообщений (по умолчанию 1, можно вместе с файлами рабочего каталога)"),
    ("/undo",       "Отменить побочный эффект предыдущего шага (файловые — откат к контрольной точке этого раунда)"),
    ("/undo list",  "Перечислить недавние побочные эффекты и возможность их отмены"),
    ("/undo cancel", "Отозвать необратимое действие, ещё находящееся в окне задержки и не выполненное"),
    ("/prefs",      "Просмотреть запомненные предпочтения (условные «потом…»)"),
    ("/prefs forget <id>", "Забыть одно предпочтение"),
    # 系统维护层（清理/查毒/性能诊断）@author aceFelix
    ("/disk",       "Занятость диска и список того, что можно вернуть (только чтение); --top — посмотреть, что занимает место"),
    ("/disk --top [каталог]", "Подсчитать объём подпапок первого уровня в каталоге (ответ «куда делось место»)"),
    ("/disk --deep", "Включая правила с выполнением команд (WinSxS / теневые копии / файл гибернации)"),
    ("/clean",      "Очистка по списку: /disk → /clean <id> предпросмотр → --yes выполнение"),
    ("/clean <id>", "Предпросмотр того, что будет очищено (файлы не трогаются)"),
    ("/clean --yes <id>", "Выполнить очистку (переместить в карантин, можно вернуть через /clean --restore)"),
    ("/clean --batches", "Перечислить партии карантина"),
    ("/clean --restore <batch_id>", "Восстановить одну партию из карантина"),
    ("/health",     "Системный осмотр (CPU/память/диск/горячие процессы/автозагрузка/питание)"),
    ("/health --save", "Сохранить отчёт осмотра в markdown"),
    ("/health security", "Показать антивирус и защиту в реальном времени (распознаётся перехват сторонним антивирусом)"),
    ("/health threats", "Показать недавние записи об угрозах"),
    ("/health scan", "Запустить сканирование Windows Defender (в фоне, не блокируя диалог)"),
    ("/health status", "Проверить ход сканирования"),
    ("/health caps", "Самопроверка возможностей: что я могу сейчас, чего не хватает, как восполнить (статический профиль, миллисекунды)"),
    ("/health caps --deep", "Дополнительно прогнать дымовой тест: реально запустить headless-браузер, реально снять кадр экрана (от десятка секунд до пары минут)"),
    ("/health caps browser.selfcheck", "Посмотреть фактические свидетельства по каждому предусловию отдельной способности"),
    ("/health caps --json", "Матрица возможностей в машиночитаемом виде (для десктопа и скриптов аудита)"),
    ("/health caps --repair", "Починить один отсутствующий компонент (нужно назвать способность, при превышении бюджета сначала спросит); --yes — предварительное разрешение"),
    ("/health caps --history", "Посмотреть недавние записи о ремонтах (прямое чтение actions.jsonl)"),
    ("/repair", "Самовосстановление состояния шлюзов и журнала учёта"),
    ("/repair off", "Отключить все отложенные исполнения (команды ремонта по-прежнему выдаются, просто не выполняются за Вас)"),
    ("/repair disable fetch-browser", "Отключить только один класс ремонтных действий"),
    ("/diff [path]","Показать git diff (изменения рабочего каталога)"),
    ("/save [name]","Сохранить текущую сессию"),
    ("/load <префикс>","Загрузить сессию по префиксу (поддерживается нечёткий ввод)"),
    ("/loads",      "Перечислить и интерактивно выбрать сохранённые сессии"),
    ("/sessions",   "Перечислить сохранённые сессии (синоним /loads)"),
    ("/memory",     "Профильная память (add/del/clear/dedup/refine/sync/events/file — управление долговременной памятью)"),
    ("/skills",     "Перечислить загруженные пакеты навыков"),
    ("/agents",     "Посмотреть состояние и участников команды мультиагентов"),
    ("/tasks",      "Посмотреть два раздела: общие задачи и кросс-сессионные цели"),
    ("/tasks add",  "Создать кросс-сессионную цель (--wait time:+2h / file:<путь> / event:<источник>/<kind>)"),
    ("/tasks show", "Развернуть шаги, условия ожидания и id побочных эффектов одной цели"),
    ("/tasks approve", "Одобрить шаг, застрявший на «требуется авторизация» (выдать ограниченную аренду и сразу повторить)"),
    ("/tasks advance", "Пропустить условие ожидания и продвинуться сразу (для тестов)"),
    ("/tasks cancel", "Отменить одну цель (журнал учёта сохраняется, можно разобрать)"),
    ("/schedule", "Просмотреть запланированные задачи (list/pause/resume/cancel/run/reschedule/result)"),
    ("/schedule list", "Перечислить запланированные задачи (--all включая завершённые)"),
    ("/schedule result <id>", "Посмотреть полный результат запланированной задачи run_tool"),
    ("/plan",       "Переключить режим планирования (вход/выход из read-only планирования)"),
    ("/think",      "Включить/выключить или отрегулировать интенсивность глубокого обдумывания (/think on|off|low|medium|high)"),
    ("/mcp",        "Посмотреть состояние подключений MCP-серверов и инструменты"),
    ("/tools",      "Перечислить доступные инструменты"),
    ("/image <path>", "Добавить локальное изображение в список отправки (будет приложено к следующему сообщению)"),
    ("/img <path>",   "Добавить локальное изображение (синоним /image)"),
    ("/paste",        "Добавить изображение из буфера обмена в список отправки (то же, что Ctrl+V, приложится к следующему сообщению)"),
    ("/p",            "Добавить изображение из буфера обмена (синоним /paste)"),
    ("/say <text>", "Прочитать текст голосом через TTS"),
    ("/listen",     "Записать и распознать в текст (микрофон → STT → текст)"),
    ("/mic",        "Записать и распознать текст (синоним /listen)"),
    ("/voice",      "Перейти в голосовой режим диалога (цикл: слушать → думать → говорить)"),
    ("/talk",       "Перейти в голосовой диалог в реальном времени (полный дуплекс, можно перебивать)"),
    ("/tts-voice <префикс>", "Выбрать / переключить / добавить голос TTS (DashScope)"),
    ("/connect-phone", "Подключение телефона к JARVIS по QR-коду (общий доступ к текущей сессии)"),
    ("/connect-wechat", "Подключение WeChat к JARVIS по QR-коду (диалог в WeChat через ClawBot)"),
    ("/disconnect-wechat", "Разорвать подключение WeChat ClawBot"),
    ("/plugin",                 "Перечислить установленные плагины (система Plugin)"),
    ("/plugin install <имя>",  "Установить плагин системы Plugin"),
    ("/plugin uninstall <имя>","Удалить плагин системы Plugin"),
    ("/plugin search <слово>", "Искать в магазине системы Plugin"),
    ("/plugin info <имя>",     "Посмотреть сведения о плагине Plugin"),
    ("/plugin update",          "Проверить обновления плагинов Plugin"),
    ("/plugin enable <имя>",   "Включить отключённый плагин (универсально)"),
    ("/plugin disable <имя>",  "Отключить плагин, не удаляя (универсально)"),
    ("/plugin create <имя>",   "Создать каркас нового плагина (--type harness|plugin)"),
    ("/plugin validate <путь>", "Проверить plugin.json / SKILL.md (универсально)"),
    ("/cli_anything",           "Перечислить установленные CLI-Anything harness"),
    ("/cli_anything list",      "Перечислить установленные CLI-Anything harness"),
    ("/cli_anything market",    "Перечислить доступные в магазине harness"),
    ("/cli_anything install <id>",  "Установить указанный harness"),
    ("/cli_anything uninstall <id>","Удалить указанный harness"),
    ("/harnesses",     "Перечислить установленные CLI-Anything harness (синоним)"),
    ("/server [каталог] [--port N]", "Запустить dev-сервер (Vite/Next и т.п.)"),
    ("/server stop [--pid N|--port N]", "Закрыть dev-сервер, запущенный Джарвисом"),
]

# 工具名 → 语音播报描述（方言/中文，适合 TTS 朗读）
TOOL_VOICE_DESC: dict[str, str] = {
    "Bash": "Выполняется команда",
    "Glob": "Поиск файлов",
    "Grep": "Поиск в коде",
    "Read": "Чтение файла",
    "Edit": "Редактирование файла",
    "Write": "Запись файла",
    "ScreenShot": "Снимок экрана",
    "CameraShot": "Снимок камеры",
    "WebFetch": "Обращение к веб-странице",
    "WebSearch": "Поиск в интернете",
    "TodoWrite": "Составление плана",
    "Subagent": "Запуск субагента",
    "ListCameras": "Проверка камер",
    "VisionWatch": "Включение визуального контроля",
}


def tool_voice_desc(tool_name: str) -> str:
    """Голосовое описание инструмента для TTS. Неизвестному — короткая фраза по умолчанию."""
    return TOOL_VOICE_DESC.get(tool_name, "Обработка")


class SlashCompleter(Completer):
    """斜杠命令自动补全器。

    输入 '/' 时弹出全部命令及描述。
    输入 '/v' 后只匹配 voice 等前缀命中的项。

    子命令补全:
    - /mode <prefix> → 匹配权限模式 (default/plan/accept_edits/yolo)
    - /think <prefix> → 匹配思考强度档位 (on/off/low/medium/high)
    - /model <prefix> → 匹配模型名（内置 + 自定义）
    - /load <prefix> → 匹配已保存会话名
    - /save <prefix> → 匹配已保存会话名

    显示风格:
      /exit          退出贾维斯  ← 命令名亮青蓝 + 描述浅灰
    选中项：深蓝灰底 + 白/浅蓝字（高对比，一眼可见）
    """

    def get_completions(
        self,
        document: Document,
        complete_event: CompleteEvent,
    ) -> list[Completion]:
        text_before_cursor = document.text_before_cursor.lstrip()
        if not text_before_cursor.startswith("/"):
            return []

        text_lower = text_before_cursor.lower()

        # ---- /mode <prefix> 子命令补全 ----
        if text_lower.startswith("/mode ") or text_before_cursor.startswith("/mode "):
            return self._complete_modes(text_before_cursor)

        # ---- /think <prefix> 参数补全（思考强度档位）----
        if text_lower.startswith("/think ") or text_before_cursor.startswith("/think "):
            return self._complete_thinking(text_before_cursor)

        # ---- /model <prefix> 子命令补全 ----
        if text_lower.startswith("/model ") or text_before_cursor.startswith("/model "):
            return self._complete_models(text_before_cursor)

        # ---- /tts-voice <prefix> 子命令补全 ----
        if text_lower.startswith("/tts-voice ") or text_before_cursor.startswith("/tts-voice "):
            return self._complete_tts_voices(text_before_cursor)

        # ---- /load <prefix> 子命令补全 ----
        if text_lower.startswith("/load ") or text_before_cursor.startswith("/load "):
            return self._complete_sessions(text_before_cursor, prefix_cmd="/load ")

        # ---- /save <prefix> 子命令补全 ----
        if text_lower.startswith("/save ") or text_before_cursor.startswith("/save "):
            return self._complete_sessions(text_before_cursor, prefix_cmd="/save ")

        # ---- 默认：斜杠命令补全 + 技能补全 ----
        word = text_lower
        cmd_matches = [
            (c, d) for c, d in SLASH_COMMANDS if c.lower().startswith(word)
        ]
        results = _build_completion_list(
            cmd_matches, word, width=16, desc_color="#aaaaaa"
        )

        # 技能名补全（每个 skill 也作为 /<skill-name> 使用）
        skill_matches: list[tuple[str, str]] = []
        try:
            import os

            from agent.core.extensions.skills import load_skills
            workdir = os.getcwd()
            for skill in load_skills(workdir):
                skill_cmd = f"/{skill.name}"
                if skill_cmd.lower().startswith(word):
                    skill_matches.append((skill_cmd, skill.description or "пакет навыков"))
        except Exception:
            pass

        results += _build_completion_list(
            skill_matches, word, width=16, desc_color="#aaaaaa"
        )
        return results

    @staticmethod
    def _complete_modes(text: str) -> list[Completion]:
        """补全 /mode <prefix> 的权限模式名。"""
        # 4 种权限模式及描述
        all_modes: list[tuple[str, str]] = [
            ("default",      "По умолчанию: запись требует подтверждения, опасные команды отклоняются"),
            ("plan",         "Планирование: только чтение, все записи отклоняются"),
            ("accept_edits", "Принимать правки: файловые правки авто-подтверждаются, остальное — с подтверждением"),
            ("yolo",         "Полностью автоматически: всё авто-подтверждается (кроме опасных команд)"),
        ]

        prefix = text[len("/mode "):].lower()
        matches = [(n, d) for n, d in all_modes if n.lower().startswith(prefix)]

        return _build_completion_list(matches, prefix, width=16)

    @staticmethod
    def _complete_thinking(text: str) -> list[Completion]:
        """补全 /think <prefix> 的思考强度档位（与终端模糊前缀匹配同口径）。"""
        # 5 档取值及描述（off/on + 三档强度，后端按厂商 THINKING_CONFIGS 翻译）
        all_efforts: list[tuple[str, str]] = [
            ("on",     "Вкл: сила по умолчанию провайдера"),
            ("off",    "Выключить глубокое мышление"),
            ("low",    "Слабое (три ступени 1/2/3)"),
            ("medium", "Среднее"),
            ("high",   "Высокое"),
        ]

        prefix = text[len("/think "):].strip().lower()
        matches = [(n, d) for n, d in all_efforts if n.startswith(prefix)]

        return _build_completion_list(matches, prefix, width=16)

    @staticmethod
    def _complete_models(text: str) -> list[Completion]:
        """补全 /model <prefix> 的模型名。"""
        # 提取 /model 后的参数部分
        prefix = text[len("/model "):].lower()

        # 加载模型列表（懒加载，避免循环导入）
        all_models: list[tuple[str, str]] = []  # [(name, desc), ...]
        try:
            from agent.config.settings import load_settings
            # 与上一行同一套延迟导入口径（本模块顶层只依赖 prompt_toolkit）
            from agent.llm.model_capability import vision_tag

            settings = load_settings()
            # 内置清单运行时从阿里云百炼拉取（见 agent/llm/builtin_models.py），
            # 不再读 [llm.models] 静态表。@author aceFelix @since 2026-12-08
            from agent.llm.builtin_models import fetch_builtin_models

            for name, desc in fetch_builtin_models(settings).items():
                all_models.append((name, desc))
            for name, cfg in settings.custom_models.items():
                if isinstance(cfg, dict):
                    # 三态标签：没写 model_type 的旧配置不能念成“多模态”
                    # @author aceFelix
                    tag = vision_tag(cfg.get("model_type"))
                    all_models.append((name, f"[{tag}] {cfg.get('name', name)}"))
        except Exception:
            pass

        # 前缀过滤
        matches = [(n, d) for n, d in all_models if n.lower().startswith(prefix)]

        return _build_completion_list(matches, prefix, desc_color="#888888")

    @staticmethod
    def _complete_tts_voices(text: str) -> list[Completion]:
        """补全 /tts-voice <prefix> 的 TTS 音色名（内置 + 自定义）。"""
        prefix = text[len("/tts-voice "):].lower()

        all_voices: list[tuple[str, str]] = []  # [(name, desc), ...]
        try:
            from agent.config.settings import load_settings
            from agent.voice.tts_voices import all_tts_voices
            settings = load_settings()
            for name, cfg in all_tts_voices(settings).items():
                desc = cfg.get("description", "")
                all_voices.append((name, desc))
                # 自定义音色 voice_id 与 name 不同时也收录，便于按 ID 补全
                if cfg.get("voice_id") and cfg["voice_id"] != name:
                    all_voices.append((cfg["voice_id"], desc))
        except Exception:
            pass

        matches = [(n, d) for n, d in all_voices if n.lower().startswith(prefix)]

        return _build_completion_list(matches, prefix, desc_color="#888888")

    @staticmethod
    def _complete_sessions(text: str, prefix_cmd: str) -> list[Completion]:
        """补全 /load <prefix> 或 /save <prefix> 的会话名。"""
        prefix = text[len(prefix_cmd):].lower()

        all_sessions: list[tuple[str, str]] = []  # [(name, desc), ...]
        try:
            from agent.core.memory.store import list_sessions
            for s in list_sessions():
                desc = f"{s.message_count} сообщений | {s.workdir or '(нет)'}"
                all_sessions.append((s.name, desc))
        except Exception:
            pass

        matches = [(n, d) for n, d in all_sessions if n.lower().startswith(prefix)]

        return _build_completion_list(matches, prefix, desc_color="#888888")


def _build_completion_list(
    matches: list[tuple[str, str]],
    prefix: str,
    *,
    width: int = 24,
    desc_color: str = "#888888",
) -> list[Completion]:
    """把 (名称, 描述) 候选转成 prompt_toolkit Completion 列表。

    五个子命令补全的渲染逻辑完全一致，此前各自内联复制了一遍，现统一到此
    函数（code-structure 规则：相同逻辑出现第二处即抽取公共实现）。

    Args:
        matches: 已通过前缀过滤的候选项。
        prefix: 用户已输入的参数字串，决定补全回退位置。
        width: 名称列宽（命令名用 16，模型/音色/会话用 24）。
        desc_color: 描述文字颜色。

    Returns: 可直接交给 PromptSession 的 Completion 列表。
    """
    results: list[Completion] = []
    start_pos = -len(prefix) if prefix else 0
    for name, desc in matches:
        results.append(
            Completion(
                text=name,
                start_position=start_pos,
                display=FormattedText([
                    ("#5bc8ff", f"{name:<{width}}"),
                    (desc_color, f"  {desc}"),
                ]),
            )
        )
    return results


__all__ = [
    "SLASH_COMMANDS",
    "TOOL_VOICE_DESC",
    "SlashCompleter",
    "tool_voice_desc",
]
