"""工具编排器 —— 把模型发起的 tool_use 批量调度执行。

核心策略:
1. 并发安全分组: is_concurrency_safe=True 的工具可并行；False 的串行。
2. 权限校验: 每个工具调用前过 PermissionChecker，ASK 时通过 UI 问用户。
3. 失败隔离: 一个工具失败不影响其他工具（返回 is_error=True 的结果给 LLM）。
4. 中断响应: 检查 ctx.abort_event，被取消时停止后续调度。
5. W3.2 兑现层：出了本机就收不回的对外副作用（``Tool.is_irreversible``）先入
   延时窗口、不真执行，期间可 ``/undo cancel`` 撤回；本地可回滚的写操作照常
   执行但记进副作用账本，供 ``/undo`` 按本轮检查点回退。

返回: 每个 tool_use 对应一个 ToolResultContent，按 tool_use_id 对齐。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from agent.core.context import ToolContext
from agent.core.actions.effect_policy import (
    actions_config,
    is_irreversible_call,
    note_effect_id,
    turn_checkpoint_id,
)
from agent.core.error_recovery import ToolRecoveryExecutor
from agent.core.message import ToolResultContent, ToolUseContent
from agent.core.policy import policy_gate
from agent.core.policy.loop_detect import check_tool_loop, is_read_only

# 模型常见的工具名简写 → 注册表中的真名。
#
# 为什么不是"让模型学会"：这些缩写是通用生态的叫法（Edit/Write/Read），每次撞上
# 都要白跑一轮（调用→未知工具→重发）。别名表是确定性的，一次映射省一次往返。
_TOOL_ALIASES = {
    "Edit": "FileEdit",
    "MultiEdit": "FileEdit",
    "Write": "FileWrite",
    "Read": "FileRead",
}
from agent.core.result import PermissionBehavior, PermissionResult, ToolResult
from agent.core.tool import Tool, ToolRegistry
from agent.core.tool_pairing import REASON_ORPHAN, make_placeholder_result
from agent.permissions import PermissionChecker

#: в ``ctx.extra`` копятся ключи отказов прав этого хода; заранее создаёт хост (с ``effect_ids``
#: 同一套路：必须是同一个列表对象，否则编排器往里追加的项宿主读不到）。
#: 用途见 :func:`record_denial`。
EXTRA_DENIALS = "denials"


def record_denial(ctx: ToolContext, tool_name: str, reason: str) -> None:
    """Записать один отказ прав в ``ctx.extra["denials"]`` (по нему хост судит «ход заблокирован»).

    Зачем это, а не разбор текста модели/субагента хостом: фоновый шаг без человека
    при перехвате субагент честно пишет «нужна авторизация», но это естественный язык —
    по ключевым словам и пропуск, и ложное срабатывание. Оркестратор — первое место перехвата,
    запись структурированного факта надёжнее, чем угадывание по тексту.

    Пишем только имя инструмента и причину, не полный текст аргументов: там могут быть
    ключи/тело — а для решения «нужна ли авторизация» они не нужны.

    @author aceFelix
    """
    bucket = ctx.extra.get(EXTRA_DENIALS) if ctx.extra is not None else None
    if not isinstance(bucket, list):
        return  # контейнер не открыт хостом — не пишем (главной сессии незачем платить за фоновые задачи)
    bucket.append({"tool": tool_name, "reason": (reason or "")[:200]})


def capability_block_reason(tool_name: str, *, force: bool = False) -> str:
    """Предварительный шлюз возможностей: инструмент сейчас вообще может запуститься (пусто = пуск).

    Почему существует: раньше «есть ли инструмент» = «пакет импортируется», поэтому при наличии
    пакета playwright и НЕ установленном ядре BrowserNavigate всё равно считался доступным —
    модель получала «неизвестная ошибка» и ретраила 2 круга; задача делала ~40 лишних вызовов.
    Теперь до вызова даём «чего не хватает + замер + воспроизводимый способ», иначе модель гадает.

    `force=True` — только точкам вызова с будущим внешним эффектом и с реальным интервалом
    с прошлого решения (необратимое — к моменту выполнения); обычные вызовы идут через TTL-кэш,
    иначе цена замера умножается на число вызовов (сотни за задачу).

    Функция НЕ должна ломать главный поток: при сбое слоя замера (нет зависимости, неожиданное исключение) — пускаем,
    даём инструменту самому выполниться. Лучше пропустить перехват, чем ошибочно пометить вызов недоступным.

    @author aceFelix
    """
    try:
        from agent.capabilities import tool_block_reason

        return tool_block_reason(tool_name, force=force)
    except Exception:  # noqa: BLE001 - вспомогательные возможности не должны валить выполнение инструмента
        return ""


def take_denials(ctx: ToolContext) -> list[dict[str, Any]]:
    """取出宿主登记的拒绝列表（没开容器时给空表，调用方据此判“未受阻”）。"""
    bucket = ctx.extra.get(EXTRA_DENIALS) if ctx.extra is not None else None
    return list(bucket) if isinstance(bucket, list) else []


@dataclass
class _PendingCall:
    """一个待执行的工具调用。"""

    tool_use: ToolUseContent
    tool: Tool
    # 只读工具空转时的软提示：不打断用户，执行完并进结果给模型看。
    note: str | None = None


class ToolOrchestrator:
    """工具编排器。

    Держит ToolRegistry + PermissionChecker; массово планирует и выполняет tool_use от модели.
    """

    def __init__(
        self,
        registry: ToolRegistry,
        permission_checker: PermissionChecker,
        max_concurrency: int = 5,
        recovery_executor: ToolRecoveryExecutor | None = None,
    ) -> None:
        self._registry = registry
        self._checker = permission_checker
        self._max_concurrency = max_concurrency
        self._recovery = recovery_executor

    async def execute_calls(
        self,
        tool_uses: list[ToolUseContent],
        ctx: ToolContext,
    ) -> list[ToolResultContent]:
        """执行一批 tool_use，返回对应的 tool_result 列表（顺序与输入一致）。

        Поток:
        1. проверка существования инструмента и прав
        2. по concurrency-безопасности: safe (параллельно) + unsafe (последовательно)
        3. выполнение, сбор результатов
        4. результат — в ToolResultContent (флаг is_error)
        """
        if not tool_uses:
            return []

        # 1. 解析 + 权限校验，产出"待执行/被拒"两类
        pending: list[_PendingCall] = []
        results_by_id: dict[str, ToolResultContent] = {}

        for tu in tool_uses:
            tool = self._registry.get(tu.name)
            if tool is None:
                # 工具名别名：模型常把 FileEdit 写成 Edit、FileRead 写成 Read。
                # 2026-11 一次会话里这类"未知工具"空转 3 次（每次都要重发一轮），
                # 而这些别名没有歧义——直接纠正比让模型自己撞一次更省。
                alias = _TOOL_ALIASES.get(tu.name)
                if alias:
                    tool = self._registry.get(alias)
            if tool is None:
                results_by_id[tu.id] = ToolResultContent(
                    tool_use_id=tu.id,
                    content=f"Ошибка: неизвестный инструмент '{tu.name}'",
                    is_error=True,
                )
                if ctx.ui:
                    ctx.ui.warn(f"Модель вызвала неизвестный инструмент: {tu.name}")
                continue

            # 权限校验：五层管线结论后再过 W1 运行时层闸门
            # （授权租约→away 分流；DENY 不可放宽，fail-closed）
            # 模式以 ctx 为准：EnterPlanMode / ExitPlanMode 在运行时改
            # ctx.permission_mode — без передачи в checker это просто «записанное состояние»,
            # 写操作仍按旧模式放行（2026-11 修复）。ctx 为空/非法时回退
            # checker 构造模式，保持原有行为。@author aceFelix
            mode_override = None
            raw_mode = str(getattr(ctx, "permission_mode", "") or "")
            if raw_mode:
                try:
                    from agent.permissions.modes import PermissionMode as _PlanMode

                    mode_override = _PlanMode(raw_mode)
                except ValueError:
                    mode_override = None
            # 只在「工具运行期真的切进了规划模式」时才覆盖 checker 的模式：
            # 其它入口（下拉切模式）会重建 checker 并同步 ctx，无需在这里改；
            # 同值/非规划状态保持原三参数调用（测试替身与旧调用形状兼容）。
            # @author aceFelix
            checker_mode = getattr(self._checker, "mode", None)
            plan_active = bool(ctx.extra.get("_plan_mode_entered")) and mode_override == _PlanMode.PLAN
            if plan_active and checker_mode is not None and mode_override != checker_mode:
                perm = self._checker.check(tool, tu.input, ctx, mode=mode_override)
            else:
                perm = self._checker.check(tool, tu.input, ctx)
            perm = policy_gate(tool, tu.input, ctx, perm)
            # 空转循环检测：每次调用都记录签名（ASK/DENY 也记，保持窗口连续），
            # 但只把 ALLOW 强制升级 ASK 拦刹车（ASK 自有人工环节，DENY 不动）。
            #
            # 只读工具例外：重复"看"不构成风险，升级 ASK 只会把人从手上的事里拽出来
            # （2026-11：一次改尺寸的会话里被逼按了三次 y）。改为把提示并进结果，
            # 让模型自己换策略——刹车留给"反复改""反复执行"。
            # @author aceFelix
            loop_msg = check_tool_loop(tool.name, tu.input)
            soft_note: str | None = None
            if loop_msg:
                if is_read_only(tool.name):
                    soft_note = loop_msg
                elif perm.behavior == PermissionBehavior.ALLOW:
                    perm = PermissionResult.ask(loop_msg)
            decision = await self._resolve_permission(perm, tool, tu, ctx)
            if decision.behavior == PermissionBehavior.DENY:
                reason = decision.reason or "Доступ отклонён"
                # 受阻的第一现场登记：任务脊柱靠它把“被拦下”与“干完了”分开，
                # 绝不把权限拒绝当成一次正常完成报出去（见 record_denial）
                record_denial(ctx, tu.name, reason)
                results_by_id[tu.id] = ToolResultContent(
                    tool_use_id=tu.id,
                    content=f"Доступ отклонён: {reason}",
                    is_error=True,
                )
                if ctx.ui:
                    ctx.ui.warn(f"Выполнение отклонено {tu.name}: {reason}")
                continue

            pending.append(_PendingCall(tool_use=tu, tool=tool, note=soft_note))

        # 2. 执行待执行项
        if pending:
            executed = await self._execute_pending(pending, ctx)
            for tu_id, content in executed.items():
                results_by_id[tu_id] = content
        # 只读空转的软提示：并进结果尾部交给模型，用户不被打断、也不额外发一条消息。
        for call in pending:
            if not call.note:
                continue
            got = results_by_id.get(call.tool_use.id)
            if got is not None and not got.is_error:
                got.content = f"{got.content}\n\n[Подсказка] {call.note}"

        # 3. 按输入顺序对齐输出（缺失项补占位结果，保证与输入等长）
        # 调度异常/中断可能让个别调用拿不到结果；若直接过滤掉，历史里就会留下
        # 悬空 tool_use，使该会话所有后续请求被 API 拒收。
        # 见 docs/fixlogs/agent-runtime/dangling-tool-use-fix.md。
        # @author aceFelix
        results: list[ToolResultContent] = []
        for tu in tool_uses:
            content = results_by_id.get(tu.id)
            if content is None:
                content = make_placeholder_result(tu, reason=REASON_ORPHAN)
            results.append(content)

        # 4. 记录文件访问（供压缩后回灌）
        _track_file_accesses(tool_uses, ctx)

        return results

    async def _resolve_permission(
        self,
        perm: PermissionResult,
        tool: Tool,
        tu: ToolUseContent,
        ctx: ToolContext,
    ) -> PermissionResult:
        """处理权限结果: ALLOW/DENY 直接返回，ASK 走 UI 问用户。"""
        if perm.behavior != PermissionBehavior.ASK:
            return perm
        if not ctx.ui:
            # 无 UI 又需要询问，fail-closed 拒绝
            return PermissionResult.deny("Требуется подтверждение, но UI недоступен")

        # 通过 UI 问用户：异步宿主（serve 引擎循环）优先 ask_user_async，
        # 同步阻塞版会饿死宿主事件循环导致 answer_user 自死锁；
        # REPL 等同步宿主无 ask_user_async，回退同步版。
        # @author aceFelix
        question = self._format_ask(tool, tu, perm.reason)
        if hasattr(ctx.ui, "ask_user_async"):
            answer = await ctx.ui.ask_user_async(question)
        else:
            answer = ctx.ui.ask_user(question)
        normalized = answer.strip().lower()
        if normalized in ("y", "yes", "yes_ru", "да", "д", "разрешаю", "разрешить"):
            return PermissionResult.allow("Пользователь подтвердил")
        if normalized in ("a", "always", "всегда", "навсегда"):
            # v0.1: 不持久化到规则集，仅会话内放行
            return PermissionResult.allow("Пользователь выбрал «всегда разрешить» (эта сессия)")
        return PermissionResult.deny("Пользователь отказал")

    @staticmethod
    def _format_ask(tool: Tool, tu: ToolUseContent, reason: str | None) -> str:
        import json

        try:
            args_str = json.dumps(tu.input, ensure_ascii=False, indent=2)
        except Exception:
            args_str = str(tu.input)
        header = f"Инструмент {tu.name} запрашивает выполнение"
        if reason:
            header += f"（{reason}）"
        return (
            f"{header}:\n{args_str}\n\n"
            "Ввод [y] разрешить / [a] всегда разрешить / другая клавиша — отказ: "
        )

    async def _execute_pending(
        self,
        pending: list[_PendingCall],
        ctx: ToolContext,
    ) -> dict[str, ToolResultContent]:
        """执行待执行项: 并发安全的并行，不安全的串行。"""
        results: dict[str, ToolResultContent] = {}

        # 分组
        safe = [p for p in pending if p.tool.is_concurrency_safe(p.tool_use.input)]
        unsafe = [p for p in pending if not p.tool.is_concurrency_safe(p.tool_use.input)]

        # 通知 UI: 工具调用开始
        if ctx.ui:
            for p in pending:
                ctx.ui.tool_use(p.tool.name, p.tool_use.input, p.tool_use.id)

        # 串行组: 顺序执行（避免竞争）
        for p in unsafe:
            if ctx.abort_event.is_set():
                results[p.tool_use.id] = ToolResultContent(
                    tool_use_id=p.tool_use.id,
                    content="Отменено (прервано пользователем)",
                    is_error=True,
                )
                continue
            content = await self._run_one(p, ctx)
            results[p.tool_use.id] = content

        # 并行组: 用信号量限流
        if safe:
            sem = asyncio.Semaphore(self._max_concurrency)

            async def run_safe(p: _PendingCall) -> tuple[str, ToolResultContent]:
                async with sem:
                    if ctx.abort_event.is_set():
                        return (
                            p.tool_use.id,
                            ToolResultContent(
                                tool_use_id=p.tool_use.id,
                                content="Отменено (прервано пользователем)",
                                is_error=True,
                            ),
                        )
                    return p.tool_use.id, await self._run_one(p, ctx)

            gathered = await asyncio.gather(
                *(run_safe(p) for p in safe), return_exceptions=False
            )
            for tu_id, content in gathered:
                results[tu_id] = content

        return results

    async def _run_one(self, p: _PendingCall, ctx: ToolContext) -> ToolResultContent:
        """执行单个工具调用，封装异常。

        S-02: журнал аудита всех вызовов инструментов.
        """
        import time as _time
        t0 = _time.time()
        tool = p.tool
        tu = p.tool_use

        # ---- Hook: tool_before ----
        # 钩子可以拒绝执行（返回 allow=False）或修改输入（返回 modify_input）
        try:
            from agent.core.hooks import get_hooks, HookEvent
            hook_payload = {
                "tool_name": tool.name,
                "tool_input": dict(tu.input),
                "tool_use_id": tu.id,
                "ctx": ctx,
            }
            hook_result = await get_hooks().trigger(HookEvent.TOOL_BEFORE, hook_payload)
            if not hook_result.allow:
                reason = hook_result.reason or "Хук отклонил выполнение"
                if ctx.ui:
                    ctx.ui.warn(f"Хук отклонил выполнение {tool.name}: {reason}")
                return ToolResultContent(
                    tool_use_id=tu.id,
                    content=f"Хук отклонил: {reason}",
                    is_error=True,
                )
            # 钩子可修改输入
            effective_input = hook_result.modify_input or tu.input
        except Exception:
            effective_input = tu.input  # при сбое хуков не блокируем выполнение инструмента

        # ---- 能力前置门（S2）----
        # 位置刻意在“能不能做”（权限、W1、钩子）全部定案之后、不可逆延时窗口与
        # 留底、执行之前：这里只回答“做了会不会必然失败”，被拦下的调用不产生任何
        # 副作用。又因为它在窗口前面，根本跑不通的动作不会先挂着“待发”标签、
        # 再在到点时给用户一条失败——那比当场说清缺什么更像事故；它在
        # 自愈层（_recovery）前面，所以缺件失败天然不会被重试。
        # @author aceFelix
        blocked_reason = capability_block_reason(tool.name)
        if blocked_reason:
            if ctx.ui:
                ctx.ui.warn(f"Возможность недоступна, не выполнено {tool.name}")
            return ToolResultContent(
                tool_use_id=tu.id,
                content=blocked_reason,
                is_error=True,
            )

        # ---- W3.2 不可逆动作：先入延时窗口，本轮不真执行 ----
        # 位置刻意在权限判定与 W1 闸门之后、钩子与能力门之后：窗口只"延后"执行，
        # 不豁免任何一次确认；而钩子已经跑过，说明"允许做这件事"的所有判定
        # 都已成立，只是把"做"推迟到用户下一次能喊停的时机之前。
        # @author aceFelix
        held = self._maybe_hold_irreversible(tool, tu, effective_input, ctx)
        if held is not None:
            return held

        # ---- 文件级撤销：写前留底（2026-10）----
        # 位置苛求在「能不能做」全部定案之后、真正执行之前：再早会给被拒绝/被
        # 窗口拦下的调用白复制一份；再晚（执行后）原文已经没了，留底无从谈起。
        # 为什么放编排器而不是 FileWrite/FileEdit 自己：那样只能覆盖两个工具，
        # 将来新增的写类工具、带路径参数的 bash 工具都得再改一遍；这里是单点覆盖。
        # 留底失败一律降级为空串（辅助能力不得拖垮主流程）。
        # @author aceFelix
        write_snap = ""
        try:
            from agent.core.actions.file_effects import snapshot_before_write

            write_snap = snapshot_before_write(
                tool.name,
                effective_input,
                read_only=bool(tool.is_read_only(effective_input)),
                destructive=bool(tool.is_destructive(effective_input)),
                settings=getattr(ctx, "settings", None),
                workdir=str(getattr(ctx, "workdir", "") or ""),
            )
        except Exception:
            write_snap = ""

        # ---- 工具错误自愈 ----
        # 优先用 RecoveryExecutor 包装 call，失败时自动重试/降级/询问用户
        # 如果未配置 recovery 或自愈关闭，直接调用原始 call
        if self._recovery and self._recovery.is_enabled():
            recovery_result = await self._recovery.execute(
                tool_name=tool.name,
                call_fn=tool.call,
                args=effective_input,
                ctx=ctx,
                tool_is_read_only=tool.is_read_only(effective_input),
            )
            result = recovery_result.final_result
        else:
            try:
                result = await tool.call(effective_input, ctx)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                result = ToolResult.error(f"Ошибка выполнения инструмента: {type(e).__name__}: {e}")

        # 序列化结果给 LLM
        data = result.data

        # ── S-02 审计日志 ──
        try:
            from agent.core.audit.tool_auditor import get_tool_auditor
            auditor = get_tool_auditor()
            duration_ms = (_time.time() - t0) * 1000
            auditor.log_call(
                tool_name=tool.name,
                args=dict(tu.input),
                permission_mode=str(ctx.permission_mode),
                duration_ms=duration_ms,
                success=not result.is_error,
                error_msg=str(result.data) if result.is_error else "",
            )
        except Exception:
            pass  # сбой аудита не влияет на выполнение инструмента

        # ---- W3.2 副作用账本：把这次真实影响记成可执行的补偿计划 ----
        # 位置在审计之后、结果序列化之前：只记"确实执行完且未报错"的那些。
        # 失败的工具调用已经由工具自己把错误回给模型，再入账本会让 /undo
        # 面对一堆根本没发生的动作。
        # @author aceFelix
        self._record_effect(tool, tu, effective_input, ctx, result, write_snap=write_snap)

        if isinstance(data, str):
            content_str = data
        elif data is None:
            content_str = "(нет вывода)"
        else:
            import json

            try:
                content_str = json.dumps(data, ensure_ascii=False, indent=2, default=str)
            except Exception:
                content_str = str(data)

        # 把「这一步能反悔」写进回执：模型看得见才不会在写错之后只会道歉，
        # 用户也当场知道该敲什么命令，不用等出事再去翻 /undo list。
        # @author aceFelix
        if write_snap:
            try:
                from agent.core.actions.file_effects import describe_snapshot

                _hint = describe_snapshot(write_snap, getattr(ctx, "settings", None))
                if _hint:
                    content_str = f"{content_str}\n\n{_hint}"
            except Exception:
                pass

        # 超长截断 / 落盘持久化
        max_chars = getattr(tool, "max_result_chars", 20_000)
        if len(content_str) > max_chars:
            # Phase 2: 超大结果落盘，模型只收预览
            try:
                persisted_path = _persist_result(content_str, tu.name, tu.id, ctx)
            except Exception:
                persisted_path = None

            preview = 500
            content_str = (
                content_str[:preview]
                + f"\n\n... [результат слишком длинный, обрезан. Полный результат {len(content_str)} символов"
            )
            if persisted_path:
                content_str += f", сохранено в {persisted_path}"
            content_str += (
                "] ...\n\n"
                + content_str[-preview:]
            )

        if ctx.ui:
            ctx.ui.tool_result(tool.name, tu.id, content_str, is_error=result.is_error)

        # ---- Hook: tool_after ----
        # 窗口意图声明：只有工具自己知道它打开的是"用户要看的结果"还是内部副产物；
        # 收尾清理按声明优先，未声明走保守规则（2026-11-08 契约式收尾）。
        # @author aceFelix
        window_policy = None
        try:
            policy_fn = getattr(tool, "window_policy", None)
            if callable(policy_fn):
                window_policy = policy_fn(dict(tu.input))
        except Exception:
            window_policy = None
        try:
            from agent.core.hooks import get_hooks, HookEvent
            await get_hooks().trigger(HookEvent.TOOL_AFTER, {
                "tool_name": tool.name,
                "tool_input": dict(tu.input),
                "tool_use_id": tu.id,
                "result": content_str,
                "is_error": result.is_error,
                # 结构化旁路：工具把要上驾驶舱的轻量数据放这里，
                # 避免 trace 去解析可能被截断的结果文本。@author aceFelix
                "trace_meta": result.trace_meta,
                "window_policy": window_policy,
            })
        except Exception:
            pass

        # ---- Hook: file_changed ----
        # 文件类工具执行后触发文件变更通知
        if tool.name in _FILE_TOOLS or tool.name.startswith("file_"):
            try:
                from agent.core.hooks import get_hooks, HookEvent
                raw_path = tu.input.get("file_path") or tu.input.get("path") or tu.input.get("filePath") or ""
                if raw_path:
                    await get_hooks().trigger(HookEvent.FILE_CHANGED, {
                        "tool_name": tool.name,
                        "path": str(raw_path),
                        "operation": "edit" if "edit" in tool.name.lower() else (
                            "write" if "write" in tool.name.lower() else "read"
                        ),
                    })
            except Exception:
                pass

        return ToolResultContent(
            tool_use_id=tu.id,
            content=content_str,
            is_error=result.is_error,
            # 多模态: 透传工具产出的图片（如 ScreenShot 截图）。
            # 图片走独立通道，不受上面 content_str 的超长截断影响。
            images=result.images,
        )

    # ---- W3.2 副作用账本与延时窗口 ----
    #
    # 纯判定与取值（读 [actions] 配置、判断调用是否不可逆、回填账本 id、取本轮
    # 检查点 cid）已搬到 ``agent/core/actions/effect_policy.py``：它们不依赖
    # 编排器状态，放在这里只会把主文件推过 800 行红线，也不方便单测直接打。
    # @author aceFelix

    def _maybe_hold_irreversible(
        self,
        tool: Tool,
        tu: ToolUseContent,
        args: dict[str, Any],
        ctx: ToolContext,
    ) -> ToolResultContent | None:
        """不可逆调用先入延时窗口；返回给模型的结果内容，None 表示不拦。

        Зачем возвращать нормальный результат, а не ничего: в истории хода уже остался этот
        tool_use; без tool_result все последующие запросы сессии будут отвергнуты API (см.
        docs/fixlogs/agent-runtime/dangling-tool-use-fix.md）。

        Почему в тексте обязательно «не обходить»: замер на машине (2026-10-21) —
        если сказать лишь «поставлено в очередь, выполнится позже», модель решает «другой инструмент — то же самое»
        и идёт делать это через Bash/curl — окно перехватывает один вызов инструмента; не перехватить
        эквивалентный путь = не перехватить вовсе, а пользователь думает, что перехвачено (см.
        docs/fixlogs/w1-w3/w3-delay-window-bypass-fix.md）。
        @author aceFelix
        """
        cfg = actions_config(ctx)
        if not cfg["enabled"] or cfg["window_s"] <= 0:
            return None  # окно закрыто: выполнение как обычно, _record_effect пометит "неотменяемо"
        # yolo 下默认不再挂第二道闸：那个"点头"已经发生在权限层，
        # 再挂倒计时等于把同一个决定问两遍。可用 actions_hold_in_yolo 打开。
        # @author aceFelix
        if str(getattr(ctx, "permission_mode", "")) == "yolo" and not bool(
            getattr(getattr(ctx, "settings", None), "actions_hold_in_yolo", False)
        ):
            return None
        if not is_irreversible_call(tool, args, cfg["extra_tools"]):
            return None

        import time as _time

        from agent.core.actions import (
            STATE_HELD, UNDO_NONE, EffectRecord, get_journal, get_window,
        )

        preview = ""
        try:
            preview = tool.describe_irreversible(args) or tool.name
        except Exception:
            preview = tool.name
        window_s = cfg["window_s"]
        journal = get_journal()
        rec = EffectRecord(
            tool=tool.name,
            args=dict(args),
            preview=preview,
            reversible=False,
            # 外发动作的补偿计划写不出真实回滚，只能如实标"不可撤销"：窗口到点之后
            # 连补偿的说法都不能编，否则 /undo 会给出一个假的"已撤销"。
            undo_spec={"kind": UNDO_NONE, "reason": "Действие уже покинуло эту машину, отменить нельзя"},
            state=STATE_HELD,
            due_at=_time.time() + window_s,
            workdir=ctx.workdir,
            session_id=str((ctx.extra or {}).get("session_name", "") or ""),
            permission_mode=str(ctx.permission_mode),
            task_id=str((ctx.extra or {}).get("task_id", "") or ""),
        )
        if not journal.record(rec):
            return None  # если запись в журнал не проходит — вернуть исходное поведение: "отложенное выполнение", которое никто не увидит, хуже немедленного

        loop = asyncio.get_running_loop()
        get_window().schedule(
            rec.id, window_s,
            lambda: loop.create_task(self._fire_irreversible(rec, ctx)),
            loop=loop,
            # label для слоя прав: пока окно не закрыто, он объясняет «почему эта команда вдруг
            # не автопропускает» — нельзя ради имени перечитывать весь журнал (см. tools/bash.py)
            label=preview,
        )
        note_effect_id(ctx, rec.id)
        text = (
            f"Поставлено в окно отправки через {window_s:.0f} с, ещё не выполнено: {preview}.\n"
            f"Пока идёт — /undo cancel отменит; по наступлению времени выполнится само, результат объявим отдельно.\n"
            # этот блок «не обходить» — поведенческое ограничение для модели; без него перехват = декорация:
            # модель сменой эквивалентного пути выполнит внешнее действие, которое пользователь считал перехваченным.
            "[Не обходить] до закрытия окна нельзя достигать той же цели другими инструментами или из командной строки"
            "(Bash/curl, скрипт, эмуляция браузера для отправки или перехвата) — иначе пользователь решит, что действие перехвачено,"
            "а оно произойдёт как обычно. Честно скажите пользователю: поставлено в окно отправки, ждём; если ждать нельзя — объясните,"
            "причину блокировки — пусть решает пользователь, не ищите обход сами."
        )
        if ctx.ui:
            try:
                ctx.ui.info(f"Окно отправки открыто ({window_s:.0f} с): {preview}")
            except Exception:
                pass
            # дать UI закрывающий tool_result: tool_use выше открыл карточку инструмента,
            # без результата карточка будет крутиться вечно (десктоп/панель закрывают по tool_result)
            try:
                ctx.ui.tool_result(tool.name, tu.id, text, is_error=False)
            except Exception:
                pass
        return ToolResultContent(tool_use_id=tu.id, content=text, is_error=False)

    async def _fire_irreversible(self, rec: Any, ctx: ToolContext) -> None:
        """延时窗口到点：按账本里冻结的那一份参数真执行。

        три намеренных решения:
        1. больше не идти через конвейер прав — пользователь уже подтвердил перед окном; повторный проход
           fail-closed отверг бы своё же только что одобренное действие (без UI ASK = DENY);
        2. берём args из журнала, а не tool_use собеседника — смена решения моделью не должна влиять
           на уже поставленное в очередь — в этом весь смысл «заморозки параметров»;
        3. после «стоп» больше не отправляем — прерывание = человек на месте и передумал;
           автозапуск внешнего действия в этот момент — худшее, что может случиться.
        @author aceFelix
        """
        from agent.core.actions import STATE_APPLIED, STATE_CANCELLED, STATE_FAILED, STATE_HELD, get_journal

        journal = get_journal()
        current = journal.get(rec.id)
        if current is None or current.state != STATE_HELD:
            return  # снято /undo cancel или сброшено предыдущим циклом
        if ctx.abort_event.is_set():
            journal.set_state(rec.id, STATE_CANCELLED, error="Пользователь прервал цикл, запланированное действие отменено")
            return
        tool = self._registry.get(rec.tool)
        if tool is None:
            journal.set_state(rec.id, STATE_FAILED, error="Инструмента больше нет в реестре, выполнить неоткуда")
            return

        # 一个最小上下文：ui 置空（本轮 UI 的归属轮次已结束，工具不该往已收尾的对话里
        # 写气泡），messages 置空（工具约定只读不写），extra 浅拷贝保留工具自己需要的
        # 运行态（如已发现的工具名、工作目录相关缓存）。
        fire_ctx = ToolContext(
            workdir=rec.workdir or ctx.workdir,
            messages=[],
            abort_event=asyncio.Event(),
            permission_mode=rec.permission_mode or str(ctx.permission_mode),
            ui=None,
            extra=dict(ctx.extra or {}),
            settings=ctx.settings,
        )
        note: str
        # 能力前置门在这里再跑一次，并且 **强制重探**：入延时窗口的那一刻判过，但
        # 窗口里可能过了几十秒，环境完全可能变（用户刚卸载、venv 刚切换）；拿缓存
        # 结论放行一个外发动作，等于自检没做过。更要紧的是这一条路径不经过
        # _execute_one 的门，不加就等于给外发动作留一绕开自检的后门。
        # @author aceFelix
        held_block = capability_block_reason(rec.tool, force=True)
        if held_block:
            journal.set_state(rec.id, STATE_FAILED, error=held_block[:200])
            if ctx.ui:
                ctx.ui.warn(f"Способность недоступна, запланированное действие не выполнено: {rec.label}")
            return
        try:
            result = await tool.call(dict(rec.args), fire_ctx)
        except Exception as e:  # noqa: BLE001 - в таймерном колбэке нельзя всплывать
            journal.set_state(rec.id, STATE_FAILED, error=f"{type(e).__name__}: {e}"[:200])
            note = f"Ошибка выполнения запланированного действия: {rec.label} — {type(e).__name__}"
        else:
            if result.is_error:
                detail = str(result.data)[:160]
                journal.set_state(rec.id, STATE_FAILED, error=detail)
                note = f"Ошибка выполнения запланированного действия: {rec.label} — {detail}"
            else:
                journal.set_state(rec.id, STATE_APPLIED)
                note = f"Запланированное действие выполнено: {rec.label}"
        # 反馈只在"说得出"的时候说：原轮次的 UI 在 REPL/桌面下通常还活着，能收到；
        # 收不到就算了，动作本身已经执行完，报告缺失不该再抛错打断事件循环。
        try:
            if ctx.ui:
                ctx.ui.info(note)
        except Exception:
            pass

    def _record_effect(
        self,
        tool: Tool,
        tu: ToolUseContent,
        args: dict[str, Any],
        ctx: ToolContext,
        result: ToolResult,
        *,
        write_snap: str = "",
    ) -> None:
        """把一次已执行的副作用记进账本。

        приоритет компенсационного плана (пересортировка 2026-10):
        1. внешнее действие (необратимое) → честно пометить неотменяемым, без ложной надежды;
        2. есть снимок до записи → UNDO_FILES, откат только файлов, задетых этим разом;
        3. нет снимка, но есть checkpoint в этом цикле → UNDO_CHECKPOINT, откат всего цикла;
        4. нет даже checkpoint → НЕ писать (запись невыполнимой компенсации заставит /undo
           вывести кучу неоткатываемых строк).

        2-й пункт — новый основной путь: раньше локальная запись откатывалась целиком за цикл; исправив
        один файл, пользователь тянул бы за собой все верные правки того же цикла.

        Args:
            write_snap: id снимка до выполнения (пусто = не оставляли).
        @author aceFelix
        """
        cfg = actions_config(ctx)
        if not cfg["enabled"] or getattr(result, "is_error", False):
            return
        try:
            irreversible = is_irreversible_call(tool, args, cfg["extra_tools"])
            destructive = bool(tool.is_destructive(args))
        except Exception:
            return
        if not irreversible and not (destructive and cfg["track_local"]):
            return

        from agent.core.actions import (
            STATE_APPLIED, UNDO_CHECKPOINT, UNDO_FILES, UNDO_NONE, EffectRecord, get_journal,
        )

        preview = ""
        try:
            preview = tool.activity_description(args) or tool.user_facing_name(args)
        except Exception:
            preview = tool.name

        undo_spec: dict[str, Any]
        reversible = False
        if irreversible:
            # 窗口关闭（window_s<=0）才会走到这里：确实是执行完了的外发动作。
            # 即便同时留了底也不走文件恢复 —— 外发的那一半收不回来，
            # 只恢复本地文件却回报“已撤销”反而是误报。
            undo_spec = {"kind": UNDO_NONE, "reason": "Действие уже покинуло эту машину, отменить нельзя"}
        elif write_snap:
            undo_spec = {"kind": UNDO_FILES, "snap_id": write_snap}
            reversible = True
        else:
            cid = turn_checkpoint_id(ctx)
            if not cid:
                return
            undo_spec = {"kind": UNDO_CHECKPOINT, "cid": cid, "workdir": ctx.workdir}
            reversible = True

        rec = EffectRecord(
            tool=tool.name,
            args=dict(args),
            preview=preview,
            reversible=reversible,
            undo_spec=undo_spec,
            state=STATE_APPLIED,
            workdir=ctx.workdir,
            session_id=str((ctx.extra or {}).get("session_name", "") or ""),
            permission_mode=str(ctx.permission_mode),
            task_id=str((ctx.extra or {}).get("task_id", "") or ""),
        )
        if get_journal().record(rec):
            note_effect_id(ctx, rec.id)

    @staticmethod
    def _turn_checkpoint_id(ctx: ToolContext) -> str:
        """取本轮的文件检查点 ID。

        само правило уже перенесено в actions/effect_policy.turn_checkpoint_id,
        здесь только проброс: у тестов и внешнего кода есть прямые вызовы
        ToolOrchestrator._turn_checkpoint_id — переписывать всё из-за переезда незачем.
        @author aceFelix
        """
        return turn_checkpoint_id(ctx)



# ---- 文件访问追踪（供压缩后文件回灌）----

_FILE_TOOLS = {"FileRead", "FileWrite", "FileEdit", "read_file", "write_file", "edit_file"}


# ---- 工具结果持久化（Phase 2）----

def _persist_result(content: str, tool_name: str, tool_use_id: str, ctx) -> str | None:
    """将超大工具结果落盘，返回文件路径。"""
    import os
    import time
    jarvis_dir = os.path.join(ctx.workdir, ".jarvis")
    os.makedirs(jarvis_dir, exist_ok=True)
    safe_name = tool_name.replace("/", "_").replace("\\", "_")
    filename = f"result_{safe_name}_{tool_use_id}_{int(time.time())}.txt"
    filepath = os.path.join(jarvis_dir, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    return filepath

def _track_file_accesses(tool_uses: list, ctx) -> None:
    """记录本轮工具调用中涉及的文件路径。"""
    from agent.core.memory.compactor import track_file_access
    for tu in tool_uses:
        name = getattr(tu, 'name', '')
        if name not in _FILE_TOOLS and not name.startswith("file_"):
            continue
        inp = getattr(tu, 'input', {}) or {}
        raw_path = inp.get("file_path") or inp.get("path") or inp.get("filePath") or ""
        if not raw_path:
            continue
        atype = "read" if "read" in name.lower() else ("edit" if "edit" in name.lower() else "write")
        track_file_access(ctx, str(raw_path), atype)
