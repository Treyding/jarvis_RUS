"""核心 REPL 命令处理器。

包含 /exit, /help, /mode, /reset, /clear, /compact, /cost, /context,
/rewind, /diff, /doctor, /think 等核心命令。

@author aceFelix
"""

from __future__ import annotations

import asyncio
import platform
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from agent.core.message import Message, TextContent
from agent.core.orchestrator import ToolOrchestrator
from agent.core.query_loop import QueryLoop
from agent.permissions import parse_mode
from agent.permissions.modes import PermissionMode
from agent.prompts.system import compose_system_prompt
from agent.ui.cli import RichCLI
from agent.ui.markdown_renderer import render_diff, render_table, render_tree, render_panel
from agent.utils.mask import mask_key

if TYPE_CHECKING:
    from agent.commands.router import CommandContext


async def handle_exit(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /exit /quit /q：标记退出信号，由 repl 执行清理。"""
    ctx.should_exit = True
    return True


def _print_help(ui: RichCLI) -> None:
    """打印可用命令帮助。"""
    help_text = (
        "[bold]Команды:[/bold]\n"
        "  /exit        выход\n"
        "  /help        справка\n"
        "  /mode <m>    переключить режим прав (default/plan/accept_edits/yolo)\n"
        "  /model [префикс]  смена модели по префиксу (нечёткий ввод)\n"
        "  /reset       очистить историю диалога\n"
        "  /compact     ручное сжатие контекста (краткое содержание старых сообщений)\n"
        "  /cost        показать расход токенов и оценку стоимости за сессию\n"
        "  /context     показать использование окна контекста\n"
        "  /rewind [n]  откатить последние n сообщений (по умолч. 1; можно заодно откатить файлы рабочей папки)\n"
        "  /diff [path] показать git diff (изменения рабочей папки)\n"
        "  /doctor      диагностика системы (окружение/конфиг/логи/состояние миграции)\n"
        "  /update      проверить и обновить jarvis до последней версии (применится после перезапуска)\n"
        "  /theme       просмотр/смена темы терминала (jarvis / neon; preview — только предпросмотр)\n"
        "  /schedule    просмотр/пауза/возобновление/перенос/отмена расписаний (list|pause|resume|reschedule|run|cancel|result)\n"
        "  /config show показать действующий полный конфиг (включая состояние MCP)\n"
        "  /me          просмотр/изменение профиля (имя, пол, обращение)\n"
        "  /workdir     просмотр/настройка рабочей папки по умолчанию для ярлыка на рабочем столе\n"
        "  /trace       последняя цепочка операций (какие инструменты, время, причины сбоев)\n"
        "  /net         сетевая диагностика (выход, доступность движков, ключевые сайты): стена/прокси/движок\n"
        "  /config list список изменяемых настроек (протокольный ключ / текущее значение / нужно ли подтверждение)\n"
        "  /config set  изменить одну настройку (для требующих подтверждения — сначала предпросмотр, затем --yes)\n"
        "  /prefs       запомненные предпочтения (условные «в дальнейшем…»; suggest — выделить / accept — принять)\n"
        # 系统维护层（BLUEPRINT 6.1/6.2/6.4）@author aceFelix
        "  /disk        занятость диска и список на очистку (только чтение); --top — кто занял место\n"
        "  /clean       очистка: без --yes только предпросмотр, после выполнения — в карантин (--restore возвращает)\n"
        "  /health      проверка здоровья и безопасности (--save — сохранить отчёт; security/threats/scan/caps)\n"
        "  /repair      шлюз самовосстановления способностей (off — аварийный стоп; disable <действие> — отключить один класс)\n"
        "  /save [name] сохранить текущую сессию\n"
        "  /load [префикс]  загрузить сессию по префиксу (нечёткий ввод)\n"
        "  /loads       список и выбор сохранённых сессий\n"
        "  /memory      просмотр файла долгосрочной памяти\n"
        "  /skills      список загруженных навыков\n"
        "  /mcp         статус подключений MCP-серверов\n"
        "  /tools       список доступных инструментов\n"
        "  /server [каталог] [--port N] [--command \"cmd\"] запустить dev-сервер (Vite/Next/…)\n"
        "  /server stop [--pid N|--port N] остановить dev-сервер, запущенный Jarvis\n"
        "  /plugin                 список установленных плагинов (система Plugin)\n"
        "  /plugin search [слово]  поиск в маркете Plugin\n"
        "  /plugin install <имя>   установить плагин системы Plugin\n"
        "  /plugin uninstall <имя> удалить плагин системы Plugin\n"
        "  /plugin info <имя>      подробности о плагине Plugin\n"
        "  /plugin update           проверить обновления плагинов Plugin\n"
        "  /plugin enable <имя>    включить отключённый плагин (общее)\n"
        "  /plugin disable <имя>   отключить плагин, не удаляя (общее)\n"
        "  /plugin create <имя>    создать каркас нового плагина (--type harness|plugin)\n"
        "  /plugin validate <путь>  проверить plugin.json / SKILL.md (общее)\n"
        "  /cli_anything list    список установленных harness CLI-Anything\n"
        "  /cli_anything market  доступные в маркете harness\n"
        "  /cli_anything install <id>  установить harness\n"
        "  /cli_anything uninstall <id> удалить harness\n"
        "  /image <path> добавить локальное изображение в очередь отправки (приложится к следующему сообщению)\n"
        "  /img <path>   добавить локальное изображение (синоним /image)\n"
        "  /paste       добавить изображение из буфера обмена в очередь (как Ctrl+V; приложится к следующему сообщению)\n"
        "  /p           изображение из буфера обмена (синоним /paste)\n"
        "  /say <text>  прочитать текст голосом\n"
        "  /listen      записать и распознать в текст (микрофон → текст)\n"
        "  /voice       режим голосового диалога (слушать→думать→говорить; скажи «выход» для завершения)\n"
        "  /connect-phone  подключение JARVIS по QR со смартфона (общая текущая сессия; на телефоне режим PLAN)\n"
        "  /connect-wechat подключение JARVIS по QR в WeChat (диалог через WeChat ClawBot)\n"
        "  /disconnect-wechat разорвать подключение WeChat ClawBot\n"
        "  /away /back    режим «нет на месте» (операции под подтверждением уходят в очередь, по возвращении — на утверждение)\n"
        "  /pending       накопившиеся запросы на утверждение за время отсутствия\n"
        "  /lease <tools> [путь] [минут]  выдать арендный допуск (на срок — без подтверждений); /lease list|revoke <id>\n"
    )
    if ui._console:
        ui._console.print(help_text)
    else:
        print(help_text)


def handle_help(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /help /h /?。"""
    _print_help(ctx.ui)
    return True


def handle_reset(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /reset /clear：清空对话历史与工具上下文。"""
    ctx.messages.clear()
    ctx.ctx.extra.clear()
    ctx.ui.info("Диалог сброшен")
    return True


def handle_clear(ctx: "CommandContext", stripped: str) -> bool:
    """/clear 是 /reset 的别名。"""
    return handle_reset(ctx, stripped)


def handle_mode(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /mode [mode]：切换权限模式并重建相关组件。"""
    cmd = stripped.lower()
    settings = ctx.settings
    ui = ctx.ui

    if cmd == "/mode":
        # 无参数 → 终端内联选择器
        from agent.ui.terminal_picker import pick_from_list
        modes = ["default", "plan", "accept_edits", "yolo"]
        mode_descs = {
            "default": "по умолчанию: запись требует подтверждения, опасные команды отклоняются",
            "plan": "планирование: только чтение, все записи отклоняются",
            "accept_edits": "принятие правок: правки файлов — без подтверждения, остальное — с подтверждением",
            "yolo": "полный автомат: вне защищённых корней (по умолч. диск C) всё разрешено; необратимые действия на C — одно подтверждение",
        }
        items = [(m, m, mode_descs.get(m, "")) for m in modes]
        choice = pick_from_list(items, title="Выбор режима прав")
        if choice is None:
            return True
        mode_str = choice
    elif cmd.startswith("/mode "):
        # /mode xxx — 带参数切换
        mode_str = stripped.split(None, 1)[1].strip().lower()
        valid_modes = ["default", "plan", "accept_edits", "yolo"]
        matches = [m for m in valid_modes if m.startswith(mode_str)]
        if not matches:
            ui.warn(f"Неизвестный режим: {mode_str} (доступны: default/plan/accept_edits/yolo)")
            return True
        if len(matches) > 1:
            from agent.ui.terminal_picker import pick_from_list
            items = [(m, m, "") for m in matches]
            choice = pick_from_list(items, title="Несколько совпадений — выберите")
            if choice is None:
                return True
            mode_str = choice
        else:
            mode_str = matches[0]
    else:
        return False

    new_mode = parse_mode(mode_str)
    settings.permission_mode = new_mode

    # 延迟导入 bootstrap 中的构建函数，避免循环引用
    from agent.bootstrap import _build_checker, _build_recovery_executor

    checker = _build_checker(settings)
    recovery = _build_recovery_executor(settings)
    orchestrator = ToolOrchestrator(
        registry=ctx.registry,
        permission_checker=checker,
        recovery_executor=recovery,
    )
    loop = QueryLoop(
        provider=ctx.provider,
        registry=ctx.registry,
        orchestrator=orchestrator,
        system=ctx.system_prompt,
        model=ctx.model,
        max_iterations=settings.max_iterations,
        max_tokens=settings.max_tokens,
        temperature=settings.temperature,
        enable_compaction=settings.context_compaction,
        context_window=settings.context_window,
        compact_ratio=settings.compact_ratio,
        compact_refreeze_growth=settings.compact_refreeze_growth,
        compact_max_output_tokens=settings.compact_max_output_tokens,
        vendor_fallback=settings.vendor_fallback,
        custom_models=settings.custom_models,
    )

    ctx.checker = checker
    ctx.recovery = recovery
    ctx.orchestrator = orchestrator
    ctx.loop = loop
    ctx.ctx.permission_mode = new_mode.value
    ui.info(f"Режим прав переключён: {new_mode.value}")
    return True


async def _compact(ui: RichCLI, loop: QueryLoop, ctx: Any) -> None:
    """手动触发上下文压缩。/compact 命令的执行体。

    必须是 async：dispatch_command 已运行在事件循环里，
    内部调用 loop.compact_now()（async）需直接 await，
    不能用 asyncio.run() 嵌套（会抛 RuntimeError）。

    token 统计仅含对话历史（不含 system prompt），因为压缩
    只作用于对话历史，system prompt 不参与压缩。

    @author aceFelix
    """
    from agent.core.memory.compactor import estimate_tokens

    pre_tokens = estimate_tokens(ctx.messages)
    keep_recent = loop.keep_recent_messages

    # 提前判断：消息数 ≤ 保留阈值时，没有可摘要的内容，直接提示
    if not loop.enable_compaction:
        ui.warn(f"Сжатие отключено (enable_compaction=False)")
        return
    if len(ctx.messages) <= keep_recent:
        ui.info(
            f"Сейчас {len(ctx.messages)} сообщений, ~{pre_tokens} токенов (история диалога, без system)\n"
            f"Сообщений ≤ порога сохранения ({keep_recent}) — всё остаётся, сжатие не нужно"
        )
        return

    ui.info(f"Сжатие ({len(ctx.messages)} сообщений, ~{pre_tokens} токенов)…")
    # 直接 await，不能用 asyncio.run()——会与已运行的事件循环冲突导致崩溃
    ok = await loop.compact_now(ctx)
    if ok:
        post_tokens = estimate_tokens(ctx.messages)
        ui.info(
            f"Сжато: {pre_tokens} → {post_tokens} токенов"
            f" (сэкономлено {pre_tokens - post_tokens}, теперь {len(ctx.messages)} сообщений)"
        )
    else:
        ui.warn("Сжатие не выполнено (краткое содержание пусто или вызов LLM не удался)")


async def handle_compact(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /compact。"""
    await _compact(ctx.ui, ctx.loop, ctx.ctx)
    return True


def _print_cost(ui: RichCLI, messages: list[Message], dialog_count: int, model: str, vendor_name: str, ctx: "CommandContext", show_raw: bool = False) -> None:
    """/cost: 显示本会话累计 token 用量与估算成本。

    token 估算拆分为三部分，让用户清晰看到各组成占比：
    - System Prompt token：系统提示词（含工具说明/技能包/平台规范）
    - 对话历史 token：用户与助手交互的消息（不含 system）
    - 完整上下文 token：上述两者之和，即每轮请求的实际上下文规模

    @author aceFelix
    """
    from agent.core.memory.compactor import estimate_tokens
    from agent.llm.base import Usage
    from agent.llm.pricing import VERIFIED_AT as PRICING_VERIFIED_AT

    session = ctx.loop.session_usage if ctx.loop is not None else Usage()
    dialog_tokens = estimate_tokens(messages)
    rows = [
        ["Диалоговых раундов", str(dialog_count)],
        ["Сообщений", str(len(messages))],
    ]
    # 上下文规模：优先报**实测**（最近一次请求的输入 token），没有实测才留空。
    # 不再用字符比例估算——实测反推显示中文/英文粗估都比真值大一档到一倍，
    # 有 API 实计数还去估算，等于把准数据换成不准的。@author aceFelix
    if session.last_input_tokens:
        rows.append(["Текущий контекст (факт, последний запрос)", f"{session.last_input_tokens:,}"])
    else:
        rows.append(["Текущий контекст (запросов ещё не было)", "—"])
    # 系统提示只报字符数：字符数是确定的，换算成 token 必然带估算误差
    rows.append(["System Prompt, символов", f"{len(ctx.system_prompt or ''):,}"])
    rows.append(["История диалога, токенов (по символам)", f"{dialog_tokens:,}"])
    rows.append(["Модель", model])
    rows.append(["Поставщик", vendor_name])

    # 会话级真实用量统计（含缓存命中，来自各 Provider 归一化后的 usage）
    if session.input_tokens:
        rows.append(["Накоплено входных токенов (факт API)", f"{session.input_tokens:,}"])
        rows.append(["Накоплено выходных токенов (факт API)", f"{session.output_tokens:,}"])
        rows.append(["Токенов из кэша (попадание)", f"{session.cache_read_tokens:,}"])
        rows.append(["Токенов кэша (промах)", f"{session.cache_miss_tokens:,}"])
        rows.append(["Токенов создания кэша", f"{session.cache_creation_tokens:,}"])
        # 命中率：厂商给了命中/未命中一对时直接相除（精确、协议无关）；否则按协议
        # 口径兜底。实现见 Usage.cache_hit_rate —— 与桌面壳 cost.get 共用同一份
        # 计算，避免两处各写一套分母规则导致指标对不上。@author aceFelix
        rows.append(["Попаданий в кэш", f"{session.cache_hit_rate:.1f}%"])
        # 思考 token 已包含在输出 token 内（OpenAI/DeepSeek 口径下是子集），
        # 这里只作展示，不参与计价——相加会重复计费。@author aceFelix
        if session.reasoning_tokens:
            rows.append(["Из них токенов рассуждения (внутри выходных)", f"{session.reasoning_tokens:,}"])

        # 金额：每笔请求返回时按「该笔实际时段」结算后累加，不是用折扣系数从
        # 总 token 反推——DeepSeek 命中价是未命中的 1/50，系数近似会差几十倍。
        # @author aceFelix
        rows.append(["Накопленная сумма (CNY)", f"¥{session.cost_cny:.4f}"])
        # 按模型拆分（2026-11）：跨模型会话里只报"当前模型"会误导——实测一次 7 轮
        # 会话显示 ¥0.2491，而按当时的 flash 算只该 ¥0.065，差的都是中途切进贵模型
        # 那几轮烧的。金额必须能自己解释自己。@author aceFelix
        by_model = getattr(ctx.loop, "cost_by_model", {}) if ctx.loop is not None else {}
        if by_model:
            for name, b in sorted(by_model.items(), key=lambda kv: -kv[1].get("cost", 0.0)):
                rows.append([
                    f"из них {name}",
                    f"вход {int(b.get('input', 0)):,} / попаданий {int(b.get('hit', 0)):,}"
                    f" / выход {int(b.get('output', 0)):,} · ¥{b.get('cost', 0.0):.4f}",
                ])
        # 缓存失效归因：让"命中率为什么低"自解释，不必等人去猜。
        breaks = getattr(ctx.loop, "cache_breaks", []) if ctx.loop is not None else []
        if breaks:
            from agent.core.cache_attribution import summarize_breaks

            rows.append(["Причина сброса кэша", summarize_breaks(breaks)])
        if session.unpriced_input_tokens:
            rows.append([
                "Не тарифицировано",
                f"{session.unpriced_input_tokens:,} входных токенов (официальных цен на модель нет)",
            ])
        rows.append(["Источник цен", f"Официальная страница DeepSeek (сверено {PRICING_VERIFIED_AT})"])

    ui.info("Стоимость за сессию: число токенов — факт API, суммы по официальным ценам построчно")
    render_table(rows, headers=["Показатель", "Значение"])
    ui.info("Пик/простой: пн–пт 9–12 и 14–18 по Пекину, цена простоя = половина пика; "
            "окончательно — по счёту провайдера")
    if show_raw:
        # 只读核对用：把厂商返回的原始 usage 键值照原样打出来，便于确认
        # 「completion_tokens 是否含思考」「缓存字段用的是哪个名字」这类口径问题。
        # 不参与任何计算，也不改写任何数据。@author aceFelix
        import json as _json

        raw = getattr(session, "raw_usage", None)
        ui.info("Сырой usage последнего запроса (как вернул провайдер, без обработки):")
        ui.info(
            _json.dumps(raw, ensure_ascii=False, indent=2, sort_keys=True)
            if raw
            else "(в этой сессии usage ещё не приходил — отправь одно сообщение и повтори)"
        )


def handle_cost(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /cost。

    Provider 显示运行时实际检测名（如 DeepSeek Anthropic 兼容端点检测为
    deepseek），而非 settings.vendor 静态配置。
    """
    vendor_name = getattr(ctx.provider, "vendor", None) or ctx.settings.vendor
    args = (stripped or "").split()[1:]   # 首段是命令名本身
    show_raw = "--raw" in args
    unknown = [a for a in args if a not in ("--raw",)]
    if unknown:
        # 静默忽略参数会让人以为命令生效了（/cost --raww 这种手滑最难查）
        ctx.ui.warn(f"Неизвестные параметры: {' '.join(unknown)} (доступно: --raw)")
    _print_cost(ctx.ui, ctx.messages, ctx.dialog_count, ctx.model, vendor_name, ctx, show_raw)
    return True


def _print_context(
    ui: RichCLI, messages: list[Message], model: str, system_prompt: str = "",
    window: int = 0, window_configured: bool = False, measured: int = 0,
) -> None:
    """/context: 显示上下文窗口使用情况，按角色分组统计消息数。

    system_prompt 单独传入并单独统计 token，因为 system prompt 不在
    messages 列表内，但实际占上下文窗口。窗口占比必须含 system 才准确。
    window 传入用户配置的 context_window（比例压缩模式）；window_configured
    区分窗口来源——用户配置值直接标「窗口」，未配置回退保守假设值 128k
    才标「假设窗口」，不把真实配置写成假设口径。

    @author aceFelix
    """
    from agent.core.memory.compactor import estimate_tokens, estimate_text_tokens

    role_counts: dict[str, int] = {}
    role_tokens: dict[str, int] = {}
    for m in messages:
        role_counts[m.role] = role_counts.get(m.role, 0) + 1
        role_tokens[m.role] = role_tokens.get(m.role, 0) + estimate_tokens([m])
    # System Prompt 独立统计（不在 messages 里，但占上下文窗口）
    system_tokens = estimate_text_tokens(system_prompt) if system_prompt else 0
    if system_tokens:
        role_tokens["system"] = role_tokens.get("system", 0) + system_tokens
        role_counts["system"] = role_counts.get("system", 0) + (1 if system_tokens else 0)
    dialog_total = estimate_tokens(messages)
    total = dialog_total + system_tokens
    # 窗口：优先用用户配置的 context_window（比例压缩模式），
    # 未配置时取主流大模型的保守值（128k）。仅用于估算占比，非精确值。
    if not window:
        window = 128000
    pct = (total / window * 100) if window else 0
    # 文案区分窗口来源：用户配置值是真实窗口，只有回退值才叫「假设窗口」。
    # @author aceFelix
    window_label = "окно" if window_configured else "предполагаемое окно"
    ui.info(f"Использование контекста (модель: {model}, {window_label} {window:,} токенов)")
    rows = [
        [role, str(role_counts.get(role, 0)), f"{role_tokens.get(role, 0):,}"]
        for role in ["system", "user", "assistant", "tool"]
        if role in role_counts
    ]
    render_table(rows, headers=["Роль", "Сообщений", "токены"])
    # 「字符估算」与「含 tools schema」两个限定必须写明：估算按字符比例算，
    # 而真实请求还带工具 schema 那一大块（本机实测约占四成），不说明就会被
    # 当成上下文总量的账。@author aceFelix
    ui.info(
        f"Итого (по символам, без tools schema): {len(messages)} сообщений + system prompt"
        f" / {total:,} токенов / доля окна {pct:.1f}%"
    )
    if measured:
        # 上面各行是按字符比例的估算，只能用来**看构成**；真实占用以 API 实计为准。
        # 两个数并列，避免把估算当账。@author aceFelix
        ui.info(
            f"Факт: последний запрос входных {measured:,} токенов (с tools schema и system, "
            f"та же база, что /cost) / доля окна {measured / window * 100:.1f}%"
            if window
            else f"Факт: последний запрос входных {measured:,} токенов (та же база, что /cost)"
        )
    children = []
    for m in messages[-5:]:
        first_text = ""
        for b in m.content:
            if hasattr(b, "text") and b.text:
                first_text = b.text[:50].replace("\n", " ")
                break
            elif hasattr(b, "name"):  # ToolUseContent
                first_text = f"[вызов инструмента: {b.name}]"
                break
        children.append((f"{m.role}: {first_text}...", None))
    render_tree("Последние 5 сообщений", children)


def handle_context(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /context。"""
    # 优先使用用户配置的 context_window（比例压缩模式），未配置回退 128k 假设值；
    # window_configured 透传给文案层，配置值不叫「假设窗口」。@author aceFelix
    window = getattr(ctx.loop, "context_window", 0) if getattr(ctx, "loop", None) else 0
    # 实计数与 /cost 同源：最近一次请求的输入 token。有它就报，避免两个命令
    # 对「上下文多大」给出两个数。@author aceFelix
    usage = getattr(getattr(ctx, "loop", None), "session_usage", None)
    measured = int(getattr(usage, "last_input_tokens", 0) or 0)
    _print_context(
        ctx.ui, ctx.messages, ctx.model, ctx.system_prompt,
        window=window or 128000, window_configured=bool(window), measured=measured,
    )
    return True


def _rewind(ui: RichCLI, messages: list[Message], cmd: str) -> None:
    """/rewind [n]: 回退最近 n 条消息（默认 1 条）。纯对话回退。

    保留为 handle_rewind 解析失败时的行为基准；文件回滚联动见 handle_rewind。
    """
    parts = cmd.split()
    n = 1
    if len(parts) > 1:
        try:
            n = int(parts[1])
            if n < 1:
                ui.warn("Значение должно быть ≥ 1")
                return
        except ValueError:
            ui.warn(f"Недопустимый параметр: {parts[1]} (ожидается положительное целое)")
            return
    if n > len(messages):
        ui.warn(f"Сообщений мало: сейчас {len(messages)} шт., нельзя откатить {n} шт.")
        return
    for _ in range(n):
        messages.pop()
    ui.info(f"Откачено {n} сообщений, сейчас {len(messages)} шт.")


async def _confirm_restore_files(ui: RichCLI, mgr, cid: str) -> None:
    """列出检查点的回滚影响面，交互确认是否连带回滚工作区文件。

    @author aceFelix
    """
    desc = mgr.describe(cid) or {}
    files = desc.get("files") or []
    untracked = desc.get("untracked") or []
    if files or untracked:
        ui.info("У этого сообщения есть checkpoint рабочей папки; откат восстановит следующие файлы:")
        _marks = {"M": "изменён", "A": "добавлен", "D": "удалён"}
        for f in files[:20]:
            mark = _marks.get(str(f.get("status", "")), str(f.get("status", "")))
            ui.info(f"  [{mark}] {f.get('path', '')}")
        if len(files) > 20:
            ui.info(f"  … всего {len(files)} пунктов изменений")
        if untracked:
            ui.info(f"  плюс {len(untracked)} новых неотслеживаемых файлов будет удалено")
    else:
        ui.info("Этот checkpoint не отличается от рабочей папки — откат файлов не нужен")
        return
    try:
        answer = await ui.read_user_input_async("Откатить и файлы рабочей папки? [y/N] ")
    except Exception:
        answer = ""
    if answer.strip().lower() in ("y", "yes"):
        ok, note = mgr.restore(cid)
        (ui.info if ok else ui.warn)(f"Откат файлов: {note}")
    else:
        ui.info("Пропустить откат файлов, только откат диалога (в следующий раз можно добавить --chat-only, чтобы не спрашивать)")


async def handle_rewind(ctx: "CommandContext", stripped: str) -> bool:
    """/rewind [n] [--chat-only]: 回退最近 n 条消息，可连带回滚工作区文件。

    回滚目标：回退范围内最早一条带 checkpoint_id 的用户消息的"发出前"状态
    （shadow git 检查点，见 core/checkpoint.py）。无检查点/未启用/--chat-only
    时维持纯对话回退。@author aceFelix
    """
    parts = stripped.split()[1:]
    chat_only = "--chat-only" in parts
    n = 1
    for p in parts:
        if p == "--chat-only":
            continue
        try:
            n = int(p)
        except ValueError:
            ctx.ui.warn(f"Недопустимый параметр: {p} (ожидается положительное целое или --chat-only)")
            return True
        if n < 1:
            ctx.ui.warn("Значение должно быть ≥ 1")
            return True
    messages = ctx.messages
    if n > len(messages):
        ctx.ui.warn(f"Сообщений мало: сейчас {len(messages)} шт., нельзя откатить {n} шт.")
        return True

    # 文件回滚联动：从后往前扫，第一条带有效检查点的用户消息即最早目标
    if not chat_only:
        tool_ctx = getattr(ctx, "ctx", None)
        mgr = getattr(tool_ctx, "extra", {}).get("checkpoint_mgr") if tool_ctx else None
        if mgr is not None and mgr.available():
            target_cid = ""
            for m in reversed(messages[-n:]):
                cid = (m.extra or {}).get("checkpoint_id", "")
                if m.role == "user" and cid and mgr.has_checkpoint(cid):
                    target_cid = cid  # 继续往前找更早的
            if target_cid:
                await _confirm_restore_files(ctx.ui, mgr, target_cid)

    for _ in range(n):
        messages.pop()
    ctx.ui.info(f"Откачено {n} сообщений, сейчас {len(messages)} шт.")
    return True


async def _show_diff(ui: RichCLI, settings: Any, cmd: str) -> None:
    """/diff [path]: 显示工作目录的 git diff。"""
    parts = cmd.split(maxsplit=1)
    path_arg = parts[1].strip() if len(parts) > 1 else ""
    try:
        cmd_args = ["git", "diff", "--color=never"]
        if path_arg:
            cmd_args.append("--")
            cmd_args.append(path_arg)
        proc = await asyncio.create_subprocess_exec(
            *cmd_args,
            cwd=settings.workdir,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        diff_text = stdout.decode("utf-8", errors="replace")
        err = stderr.decode("utf-8", errors="replace")
        if not diff_text and not err:
            ui.info("Рабочая папка чиста, неотправленных изменений нет")
            return
        if err and not diff_text:
            ui.warn(f"git diff не удался: {err.strip()}")
            if "not a git repository" in err.lower():
                ui.info("(подсказка: текущий каталог не git-репозиторий, /diff работает только с git)")
            return
        render_diff(diff_text)
    except FileNotFoundError:
        ui.warn("Не найден git — проверьте, что git установлен и добавлен в PATH")
    except Exception as e:
        ui.error(f"/diff не выполнился: {type(e).__name__}: {e}")


async def handle_diff(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /diff [path]。"""
    await _show_diff(ctx.ui, ctx.settings, stripped)
    return True


def _doctor(ui: RichCLI, settings: Any, provider, model: str, messages: list[Message]) -> None:
    """/doctor: 系统诊断。检查配置、依赖、日志、迁移状态等。"""
    from agent.core.diag import get_log_path, read_recent_logs
    from agent.config.migrations import list_all_migrations

    ui.info("JARVIS — диагностика системы")
    env_rows = [
        ["Python", sys.version.split()[0]],
        ["Platform", platform.platform()],
        ["Working dir", settings.workdir],
        ["Provider", settings.vendor],
        ["Model", model],
        ["Debug", "on" if settings.debug else "off"],
        ["Файл прав", settings.permissions_file or "(не настроено)"],
    ]
    render_table(env_rows, headers=["Параметр", "Значение"], title="Информация об окружении")

    prov_rows = [
        ["Класс Provider", type(provider).__name__],
        ["Режим рассуждений", "on" if provider.is_thinking_enabled() else "off"],
        ["Модель", model],
    ]
    render_table(prov_rows, headers=["Параметр", "Значение"], title="Состояние Provider")

    # 配置文件是否存在。2026-11-05 实修：main 拆分那次重构把 `from pathlib import Path`
    # 弄丢了，而此前没有任何用例真的执行过 `_doctor` 的函数体（只测了路由），于是
    # `/doctor` 在 REPL 里直接 NameError 崩掉整个会话。改这个函数请先跑
    # tests/commands/test_doctor_command.py。
    # @author aceFelix
    user_cfg = Path.home() / ".jarvis" / "settings.toml"
    # 模型域配置（2026-09 拆分到 models.toml，密钥与模型定义同处）
    models_cfg = Path.home() / ".jarvis" / "models.toml"
    if not models_cfg.exists():
        models_cfg = Path.home() / ".my-agent" / "models.toml"
    cfg_rows = [
        ["Пользовательский конфиг", "есть" if user_cfg.exists() else "нет (значения по умолчанию)"],
        [
            "Конфиг моделей",
            str(models_cfg) if models_cfg.exists() else "не вынесен (ключи моделей всё ещё в settings.toml)",
        ],
        ["API key", mask_key(settings.api_key)],
        ["Base URL", settings.base_url or "(по умолчанию)"],
    ]
    render_table(cfg_rows, headers=["Параметр", "Состояние"], title="Конфигурация")

    migrations = list_all_migrations()
    if migrations:
        mig_rows = [
            [mid, desc, "выполнено" if done else "ожидает"]
            for mid, desc, done in migrations
        ]
        render_table(mig_rows, headers=["ID", "Описание", "Состояние"], title="Конфигурационные миграции")
    else:
        ui.info("Миграции: нет ожидающих выполнения")

    log_path = get_log_path()
    if log_path and log_path.exists():
        recent = read_recent_logs(max_lines=5)
        if recent:
            render_panel("\n".join(recent), title=f"Последние 5 строк диагностического журнала ({log_path.name})")
        else:
            ui.info(f"Диагностический журнал: пуст ({log_path})")
    else:
        ui.info("Диагностический журнал: ещё не создан")

    sess_rows = [
        ["Сообщений", str(len(messages))],
        ["Диалоговых раундов", "(см. /cost)"],
    ]
    render_table(sess_rows, headers=["Параметр", "Значение"], title="Текущая сессия")

    _doctor_recovery(ui, settings)


def _doctor_recovery(ui: RichCLI, settings: Any) -> None:
    """/doctor 子面板：展示工具错误自愈统计与建议。"""
    from agent.core.error_recovery import RecoveryTelemetry, _CATEGORY_REASONS

    telemetry = RecoveryTelemetry()
    summary = telemetry.get_summary()
    ui.info("Самовосстановление ошибок инструментов")
    state_rows = [
        ["Главный переключатель", "включён" if settings.enable_tool_self_healing else "выключен"],
        ["Макс. попыток", str(settings.tool_retry_max)],
        ["База задержки", f"{settings.tool_retry_backoff_base}s"],
        ["Макс. задержка", f"{settings.tool_retry_backoff_max}s"],
        ["Исторических событий", str(summary["total_incidents"])],
        ["Самовосстановлено", str(summary["resolved"])],
        ["Не восстановлено", str(summary["unresolved"])],
    ]
    render_table(state_rows, headers=["Параметр", "Значение"], title="Конфиг самовосстановления")

    if summary["by_category"]:
        cat_rows = [
            [_CATEGORY_REASONS.get(cat, cat), str(cnt)]
            for cat, cnt in sorted(summary["by_category"].items(), key=lambda x: -x[1])
        ]
        render_table(cat_rows, headers=["Тип ошибки", "Кол-во"], title="Распределение ошибок")
        top = telemetry.top_category()
        if top:
            ui.warn(f"Частый тип ошибки: {_CATEGORY_REASONS.get(top, top)} — проверьте зависимости/сеть/конфиг")

    recent = telemetry.get_recent(5)
    if recent:
        recent_rows = [
            [
                i.tool_name,
                _CATEGORY_REASONS.get(i.category.value, i.category.value),
                "успех" if i.resolved else "сбой",
                str(i.attempts),
                i.message,
            ]
            for i in recent
        ]
        render_table(recent_rows, headers=["Инструмент", "Ошибка", "Результат", "Попытки", "Пояснение"], title="Последние 5 самовосстановлений")


def handle_doctor(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /doctor。"""
    _doctor(ctx.ui, ctx.settings, ctx.provider, ctx.model, ctx.messages)
    return True


async def _toggle_plan(ui: RichCLI, settings: Any, ctx: Any) -> None:
    """ /plan — переключение режима планирования. """
    current = ctx.permission_mode
    if current == "plan":
        prev = ctx.extra.pop("_plan_mode_previous", "default")
        ctx.permission_mode = prev
        ctx.extra.pop("_plan_mode_entered", None)
        plan_content = ctx.extra.pop("_plan_content", None)
        ui.info(f"Режим планирования выключен, права возвращены: {prev}")
        if plan_content:
            ui.info(f"Содержимое плана сохранено в контексте ({len(plan_content)} символов)")
    else:
        ctx.extra["_plan_mode_entered"] = True
        ctx.extra["_plan_mode_previous"] = current
        ctx.permission_mode = "plan"
        ui.info("Режим планирования включён (только чтение).")
        ui.info("После завершения исследования — ExitPlanMode для отправки плана, или /plan для выхода.")


async def handle_plan(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /plan。"""
    await _toggle_plan(ctx.ui, ctx.settings, ctx.ctx)
    return True


def _toggle_thinking(
    ui: RichCLI,
    settings: Any,
    provider,
    loop: QueryLoop,
    registry: Any,
    raw: str,
    model: str = "",
) -> None:
    """/think [on|off|low|medium|high] —— 开关或调节深度思考强度。

    ``model`` 必须是**当前运行**的模型（/model 切换后以 ctx.model 为准）；
    若退回 ``settings.model``，切过模型后会拿配置默认模型判能力，提示就错了。

    @author aceFelix
    @updated 2026-12-08
    """
    current = getattr(provider, '_enable_thinking', True)

    parts = raw.split(maxsplit=1)
    if len(parts) == 1:
        new_state = not current
        effort = "on" if new_state else "off"
    else:
        arg = parts[1].strip().lower()
        # 模糊前缀匹配：l/m/h/on/off 均可辨认；数字速记 1/2/3 = low/medium/high。
        # "o" 同时命中 on/off、其余无唯一命中 → 提示歧义/无效并列出全部档位。
        # @author aceFelix
        if arg in ("on", "true", "enable"):
            new_state, effort = True, "on"
        elif arg in ("off", "0", "false", "disable"):
            new_state, effort = False, "off"
        elif arg in ("low", "medium", "high"):
            # Уровни интенсивности: включить рассуждения и записать уровень; бэкенд переводит по THINKING_CONFIGS вендора.
            new_state, effort = True, arg
        elif arg in ("1", "2", "3"):
            new_state, effort = True, {"1": "low", "2": "medium", "3": "high"}[arg]
        else:
            hits = [e for e in ("on", "off", "low", "medium", "high") if e.startswith(arg)]
            if len(hits) == 1:
                new_state, effort = True, hits[0]
            else:
                ui.warn(
                    f"Использование: /think on|off|low|medium|high (нечёткий префикс, напр. /think l; "
                    f"1/2/3 = low/medium/high; сейчас: {'вкл' if current else 'выкл'})"
                )
                return

    # 经 loop 统一入口设置（同步 provider 并记录覆盖，故障转移/切模型后不丢）
    loop.set_thinking_effort(effort)
    settings.enable_thinking = new_state
    settings.thinking_effort = effort

    # 统一走 compose_system_prompt：上两行已把 enable_thinking 落到 settings，这里现读即可；
    # 末尾的 system_prompt_append 段由它一并拼上，不再在此手抄。
    loop._system = compose_system_prompt(settings, registry)

    # 关不掉思考的模型（MiniMax M4/M3.1、Kimi K3 等始终推理）不能回执「已关」，
    # 否则用户以为关了、实际只是被降档。@author aceFelix @since 2026-12-08
    can_off = True
    if not new_state and hasattr(provider, "can_disable_thinking"):
        runtime_model = model or getattr(settings, "model", "") or ""
        can_off = provider.can_disable_thinking(runtime_model)

    if not new_state and not can_off:
        ui.warn("Этот режим не отключается у текущей модели (всегда рассуждает) — снижено до низшего уровня low")
    else:
        ui.info(f"Глубокое рассуждение: {'✅ ' + effort if new_state else '❌ выкл'}")


def handle_think(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /think [on|off|low|medium|high]（参数支持模糊前缀）。"""
    _toggle_thinking(
        ctx.ui, ctx.settings, ctx.provider, ctx.loop, ctx.registry, stripped,
        model=getattr(ctx, "model", "") or "",
    )
    return True
