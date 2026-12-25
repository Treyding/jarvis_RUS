"""多 Agent 协作命令处理器。

包含 /agents, /tasks, /plan 命令。其中 ``/tasks`` 从 W3.1 起是两节的：
协作内的共享任务（一次查询内）+ 跨会话任务脊柱（目标台账）；阶段 10
收尾切片再给它加了写入子命令（``add``/``show``/``pause``/``resume``/``cancel``/
``advance``/``delete``），语义与 ``TrackGoal`` 工具、``tasks.exec`` RPC 同源于
:mod:`agent.core.tasks.spine_ops`。

@author aceFelix
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent.commands.router import CommandContext


def _show_agents(ui, team_mgr, task_list) -> None:
    """/agents —— 查看多 Agent 团队状态。"""
    from agent.collaboration.team import TeamManager

    mgr: TeamManager = team_mgr
    team_name = mgr.active_team

    if team_name is None:
        ui.info("Нет активных мульти-агент команд.")
        ui.info("Создать команду: TeamCreate или просто скажите «создай команду»")
        return

    team = mgr.load(team_name)
    if team is None:
        ui.info(f"Конфиг команды '{team_name}' не найден")
        return

    ui.info(f"")
    ui.info(f"Команда: [bold cyan]{team.name}[/bold cyan]")
    ui.info(f"Создана: {time.strftime('%Y-%m-%d %H:%M', time.localtime(team.created_at))}")
    ui.info(f"Leader:  {team.lead_agent_id}")
    ui.info(f"Участников: {len(team.members)}")

    ui.info("")
    ui.info("Участники:")
    for m in team.members:
        status = "● активен" if m.is_active is not False else "○ свободен"
        role = f"({m.agent_type})" if m.agent_type else ""
        leader_flag = "  [bold cyan]← leader[/bold cyan]" if m.name == "team-lead" else ""
        ui.info(f"  {status}  {m.name} {role}{leader_flag}")

    if task_list is not None:
        tasks = task_list.list_all()
        if tasks:
            ui.info("")
            ui.info("Общие задачи:")
            for t in tasks:
                status_icon = {"pending": "○", "in_progress": "●", "completed": "✓"}.get(t.status, "?")
                owner_str = f" [{t.owner}]" if t.owner else ""
                blocked = f" (заблокировано: {', '.join(f'#{b}' for b in t.blocked_by)})" if t.blocked_by else ""
                ui.info(f"  #[bold]{t.id}[/bold] {status_icon} {t.subject}{owner_str}{blocked}")


def _show_tasks(ui, task_list) -> None:
    """/tasks —— 查看共享任务列表。"""
    if task_list is None:
        ui.info("Список задач не инициализирован (нет активной команды)")
        return

    tasks = task_list.list_all()
    if not tasks:
        ui.info("Список задач пуст.")
        ui.info("После создания команды добавьте задачи через TaskCreate.")
        return

    ui.info("")
    ui.info("[bold]Общие задачи[/bold]")
    ui.info("")
    for t in tasks:
        status_icon = {"pending": "○", "in_progress": "●", "completed": "✓"}.get(t.status, "?")
        owner_str = f" [dim]{t.owner}[/dim]" if t.owner else ""
        blocked = ""
        if t.blocked_by:
            blocked = f" [dim yellow](заблокировано: {', '.join(f'#{b}' for b in t.blocked_by)})[/dim yellow]"
        blocks = ""
        if t.blocks:
            blocks = f" [dim](блокирует: {', '.join(f'#{b}' for b in t.blocks)})[/dim]"
        ui.info(f"  #[bold]{t.id}[/bold] {status_icon} {t.subject}{owner_str}{blocked}{blocks}")
        if t.description:
            ui.info(f"    {t.description[:120]}")
    ui.info("")
    pending = sum(1 for t in tasks if t.status == "pending")
    active = sum(1 for t in tasks if t.status == "in_progress")
    done = sum(1 for t in tasks if t.status == "completed")
    ui.info(f"Статистика: {done} готово  |  {active} в работе  |  {pending} ожидает")


def _esc(text: str) -> str:
    """Rich 标记转义：目标/步骤文本里的 ``[y]`` 这类方括号会被当样式标签吞掉
    (как с «глотанием скобок» у ask_user). При отсутствии rich (неинтерактив/деградация) — возвращается как есть.
    @author aceFelix
    """
    try:
        from rich.markup import escape

        return escape(str(text))
    except Exception:  # noqa: BLE001 - без rich вырождаемся в чистый текст, не из-за этого ошибка
        return str(text)


#: 目标状态 → 台账图标（不用方括号包裹，避开 Rich 解析）
_SPINE_ICON = {"active": "▶", "paused": "⏸", "done": "✓", "failed": "✗", "cancelled": "⏹"}


def _show_goal_spine(ui) -> None:
    """``/tasks`` 的第二条腿：跨会话目标台账（W3.1 spine），只读不推进。

    与上一节的分工：``TaskList`` 只在一次查询内活着；脊柱是“替我盯着”的台账，
    可以等时间、等文件、等感知事件。本函数**不建目标、不调 LLM**：命令处理器
    跑在输入线程上，推进是后台驱动器的事；读不到台账就当空处理，不报错。

    @author aceFelix
    """
    from agent.core.tasks.spine import BLOCK_WAIT, STEP_BLOCKED, get_spine_store, iso_of

    try:
        goals = get_spine_store().open_goals(limit=20)
    except Exception as e:  # noqa: BLE001 - 台账读取失败不影响协作任务那一节
        ui.info(f"  (сбой чтения реестра целей: {type(e).__name__})")
        return

    ui.info("")
    ui.info("[bold]Реестр целей (кросс-сессия)[/bold]")
    if not goals:
        ui.info("  (нет активных целей)")
    for g in goals:
        done, total = g.progress()
        ui.info(f"  {_SPINE_ICON.get(g.status, '○')} {_esc(g.goal[:48])}  〔{g.id}〕{done}/{total}")
        step = g.current_step()
        if step is None:
            continue
        idx = g.steps.index(step) + 1
        if step.state == STEP_BLOCKED:
            # 等待中的步骤不叫“卡住”（2026-10-26 实测）：重启后驱动会把等条件的步骤
            # 标成 blocked(waiting)，若沿用“卡在第 N 步”，用户只会以为出了毛病。
            if step.block_reason == BLOCK_WAIT and step.wait is not None:
                deadline = iso_of(step.wait.deadline_at) or "не задан"
                ui.info(f"    ○ шаг {idx} ждёт: {step.wait.kind} (до {deadline})")
                continue
            # 真阻塞（超时/等授权）才用“卡在”：这两样才是用户决定
            # “继续等 / 换做法 / 先搁下”的依据
            tail = ""
            if step.wait is not None:
                tail = (
                    f", ждёт {step.wait.kind}"
                    f" (до {iso_of(step.wait.deadline_at) or 'не задан'})"
                )
            ui.info(f"    ◇ застрял на шаге {idx}: {_esc(step.desc[:40])} ({step.block_reason}){tail}")
        elif step.wait is not None:
            ui.info(
                f"    ○ шаг {idx} ждёт: {step.wait.kind}"
                f" (до {iso_of(step.wait.deadline_at) or 'не задан'})"
            )
        else:
            ui.info(f"    ● шаг {idx} готов к продвижению: {_esc(step.desc[:40])}")

    try:
        from agent.core.tasks.driver import get_driver

        driver = get_driver()
        running = bool(driver is not None and driver.running)
    except Exception:  # noqa: BLE001 - 驱动器句柄读不到就当未起
        running = False
    ui.info(
        f"  фоновый драйвер: {'работает' if running else 'не запущен'}"
        "(выключатель settings.tasks_enabled; журнал в ~/.jarvis/goals/)"
    )


#: ``/tasks`` 子命令用法（单一处维护：help 与误用提示都读它，不另写一份）
_TASKS_USAGE = (
    "/tasks                       две секции: общие задачи + реестр целей",
    "/tasks add <цель>[;шаг2 …] [--wait <условие>] [--deadline <часы>]",
    "        условия ожидания: time:+90s · time:2026-10-21T18:30 · file:<путь> · gone:<путь> · event:<источник>/<тип>",
    "/tasks show <id цели>          развернуть по шагам (что ждёт, причина сбоя, id побочных эффектов)",
    "/tasks approve <id цели>        одобрить шаг, застрявший на «нужна авторизация» (подписать узкий лизу и повторить)",
    "/tasks pause|resume|cancel <id цели>",
    "/tasks advance <id цели>        пропустить условие ожидания и продвинуть сразу (для тестов)",
    "/tasks delete <id цели>        удалить из реестра (в этой версии без мягкого удаления)",
)


def _parse_tasks_args(rest: list[str]) -> tuple[str, str, float]:
    """从 ``/tasks add`` 的参数里剥出 ``(目标文本, --wait 条件, --deadline 小时)``。

    目标文本里带空格是常态，不能拿 ``split()`` 的结果直接当参数：只认 ``--wait``
    与 ``--deadline`` 两个带值开关（也支持 ``--wait=`` 连写），其余 token 原样拼回
    文本。开关的值不能含空格（Windows 路径带空格请先用 ``~`` 或短路径）。
    @author aceFelix
    """
    text_parts: list[str] = []
    wait_spec = ""
    deadline_hours = 0.0
    i = 0
    while i < len(rest):
        token = rest[i]
        if token.startswith("--wait="):
            wait_spec = token[len("--wait="):]
            i += 1
            continue
        if token.startswith("--deadline="):
            deadline_hours = _to_hours(token[len("--deadline="):])
            i += 1
            continue
        if token == "--wait" and i + 1 < len(rest):
            wait_spec = rest[i + 1]
            i += 2
            continue
        if token == "--deadline" and i + 1 < len(rest):
            deadline_hours = _to_hours(rest[i + 1])
            i += 2
            continue
        text_parts.append(token)
        i += 1
    return _strip_wrapping_quotes(" ".join(text_parts)), wait_spec, deadline_hours


#: 整体包住文本时会剥掉的一层引号（半角 + 全角）：``/tasks add "目标"`` 是文档
#: 与使用习惯的主流写法，而这里拿到的是字面引号（REPL 不是 shell，自己不拆引号）。
_QUOTE_PAIRS = (
    ('"', '"'),
    ("'", "'"),
    ("\u201c", "\u201d"),
    ("\u2018", "\u2019"),
    ("\u300c", "\u300d"),
)


def _strip_wrapping_quotes(text: str) -> str:
    """剥掉**整体包住**目标文本的一层成对引号（只剥一层，内层同引号不动）。

    2026-10-26 人工实测：照走查清单的 ``/tasks add "在工作目录里创建文件…"`` 敲，
    目标名与步骤文本都带上了字面引号，播报里变成 ``目标「"在工作目录…」``，
    而子代理收到的任务描述也脏着。判据用“内层不得再出现同名引号”：
    ``"a" 与 "b"`` 这种用户真的在用引号的句子必须原样保留，不能被削成 ``a" 与 "b``。

    @author aceFelix
    """
    s = (text or "").strip()
    if len(s) < 2:
        return s
    for left, right in _QUOTE_PAIRS:
        if s[0] == left and s[-1] == right:
            inner = s[1:-1].strip()
            if inner and left not in inner and right not in inner:
                return inner
    return s


def _to_hours(raw: str) -> float:
    """``--deadline`` 取值：解不出来就当没给（照配置默认）。"""
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return 0.0


def _tasks_add(ui, ctx, rest: list[str]) -> None:
    """``/tasks add``——新建一个目标台账。

    建完必须把“能不能本身往下跑”说清：``[tasks] enabled=false`` 时目标只是躺在
    台账里，不说一句用户会以为“建好了怎么不动”是缺陷。驱动器在不在跑从
    :func:`spine_ops.snapshot` 取，不在命令里靠配置自己推（配置开了但线程未起
    是两种不同情形）。
    @author aceFelix
    """
    from agent.core.tasks.spine_ops import create_goal, parse_wait, snapshot

    text, wait_raw, deadline_hours = _parse_tasks_args(rest)
    if not text:
        ui.warn(_TASKS_USAGE[1])
        return
    hours = deadline_hours or float(getattr(ctx.settings, "tasks_wait_deadline_hours", 72) or 72)
    wait, err = parse_wait(wait_raw, deadline_hours=hours)
    if err:
        ui.warn(f"Ошибка в условии ожидания: {err}")
        return

    workdir = str(getattr(getattr(ctx, "ctx", None), "workdir", "") or "")
    res = create_goal(
        text,
        wait=wait,
        workdir=workdir,
        session_id=getattr(ctx, "session_name", ""),
    )
    if not res.ok:
        ui.warn(res.message)
        return
    ui.info(res.message)
    running = bool(snapshot().get("driver_running"))
    if running:
        ui.info("  фоновый драйвер работает: при выполнении условия продвинется сам, /tasks — смотреть прогресс")
    else:
        ui.info(
            "  драйвер не запущен ([tasks] enabled=false или не собран в этом цикле): цель записана, но сама не продвинется;"
            "включите выключатель и перезапустите, или /tasks advance <id> — продвинуть вручную"
        )


def _tasks_show(ui, goal_id: str) -> None:
    """``/tasks show <id>``：逐步展开一个目标（id 支持前缀）。"""
    from agent.core.tasks.spine_ops import describe_steps
    from agent.core.tasks.spine import get_spine_store

    goal = _find_goal(get_spine_store(), goal_id)
    if goal is None:
        ui.warn(f"Цель не найдена: {goal_id or '(id не задан)'}")
        return
    done, total = goal.progress()
    ui.info(f"Цель [{goal.id}] {_esc(goal.goal)}")
    ui.info(f"  статус: {goal.status}  прогресс: {done}/{total}  каталог: {goal.workdir or '(не записан)'}")
    for line in describe_steps(goal):
        ui.info(_esc(line))
    ids = [j for s in goal.steps for j in s.journal_ids]
    if ids:
        ui.info(f"  побочные эффекты этой цели: {len(ids)} шт. (/undo --task {goal.id} — откатить пакетно)")


def _tasks_approve(ui, goal_id: str) -> None:
    """``/tasks approve <id>``——批准一个卡在「需要授权」的步骤并让它立刻重试。

    为什么终端必须有这一条（2026-10-26 人工实测暴露）：受阻播报里写着“批准后
    这一步会立刻重试”，但终端没有任何地方能“批准”——`request_approval` 的注释
    写着“供终端命令与桌面面板调用”，实际只有桌面 `tasks.exec approve` 在调。
    用户只能对着播报敲 `y`，而那只是普通对话输入。

    与桌面**共用同一条后端**（``driver.approve_step``）：签一条只收窄范围的租约
    （本步被拒工具 + 目标目录 + 30 分钟）再把步骤退回待执行——光复位步骤不够，
    重试走同一条无 UI 的默认判定，同一个 ASK 会再落成 DENY。

    @author aceFelix
    """
    from agent.core.tasks.driver import get_driver
    from agent.core.tasks.spine import BLOCK_APPROVAL, STEP_BLOCKED, get_spine_store

    if not goal_id:
        ui.warn("Синтаксис: /tasks approve <id цели> (/tasks — список застрявших целей)")
        return
    goal = _find_goal(get_spine_store(), goal_id)
    if goal is None:
        ui.warn(f"Цель не найдена: {goal_id}")
        return
    step = goal.current_step()
    if step is None or step.state != STEP_BLOCKED or step.block_reason != BLOCK_APPROVAL:
        state = step.block_reason if step is not None else goal.status
        ui.warn(
            f"У цели [{goal.id}] сейчас нет шага, ждущего авторизации ({state}); /tasks show — детали"
        )
        return
    driver = get_driver()
    if driver is None:
        ui.warn(
            "драйвер не запущен (settings.tasks_enabled=false или не собран в этом цикле):"
            "одобрение никто не выполнит. Включите выключатель и перезапустите, или /lease + /tasks advance — вручную"
        )
        return
    ok, msg = driver.approve_step(goal.id, step.id)
    # 回执里有 ``[lease-id]``：Rich 会把方括号当样式标签吞掉（2026-10-26 实测：
    # 终端显示成“已签发租约 ：”，租约号凭空消失），所以这里必须转义。
    (ui.info if ok else ui.warn)(_esc(msg))


def _tasks_control(ui, goal_id: str, action: str) -> None:
    """``/tasks pause|resume|cancel|advance|delete <id>``。"""
    from agent.core.tasks.spine_ops import control_goal

    if not goal_id:
        ui.warn(f"Синтаксис: /tasks {action} <id цели>")
        return
    res = control_goal(goal_id, action)
    (ui.info if res.ok else ui.warn)(res.message)


def _find_goal(store, goal_id: str):
    """按完整 id 或前缀取一个目标（前缀规则与管控共用 :func:`spine_ops.find_goal`）。"""
    from agent.core.tasks.spine_ops import find_goal

    return find_goal(store, goal_id)


async def _toggle_plan(ui, settings, ctx) -> None:
    """/plan —— 切换规划模式。"""
    current = ctx.permission_mode
    if current == "plan":
        prev = ctx.extra.pop("_plan_mode_previous", "default")
        ctx.permission_mode = prev
        ctx.extra.pop("_plan_mode_entered", None)
        plan_content = ctx.extra.pop("_plan_content", None)
        ui.info(f"Режим планирования выключен — права возвращены: {prev}")
        if plan_content:
            ui.info(f"Содержимое плана сохранено в контексте ({len(plan_content)} символов)")
    else:
        ctx.extra["_plan_mode_entered"] = True
        ctx.extra["_plan_mode_previous"] = current
        ctx.permission_mode = "plan"
        ui.info("Режим планирования включён (только чтение).")
        ui.info("Когда исследование готово — ExitPlanMode для отправки плана или /plan назад.")


async def handle_agents(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /agents。"""
    _show_agents(ctx.ui, ctx.team_mgr, ctx.task_list)
    return True


async def handle_tasks(ctx: "CommandContext", stripped: str) -> bool:
    """处理 ``/tasks``——只读两节，外加目标台账的写入与管控子命令。

    子命令形态（阶段 10 收尾切片，2026-10-21）：``add`` / ``show`` /
    ``pause`` / ``resume`` / ``cancel`` / ``advance`` / ``delete``，无参时照旧只列两节。
    业务规则全在 :mod:`agent.core.tasks.spine_ops`（与 ``TrackGoal`` 工具、
    ``tasks.exec`` RPC 共用），本函数只做参数搬运与呈现。

    不新建同义命令是因为 slash 表只有一份（``ui/slash_completer.py``），
    再添一个“看目标”的入口会让模型与用户都要先猜哪个是活的。
    @author aceFelix
    """
    parts = stripped.split()
    sub = parts[1].lower() if len(parts) > 1 else ""

    if not sub:
        _show_tasks(ctx.ui, ctx.task_list)
        _show_goal_spine(ctx.ui)
        return True

    if sub == "add":
        _tasks_add(ctx.ui, ctx, parts[2:])
        _show_goal_spine(ctx.ui)
    elif sub == "show":
        _tasks_show(ctx.ui, parts[2] if len(parts) > 2 else "")
    elif sub in ("pause", "resume", "cancel", "advance", "delete"):
        _tasks_control(ctx.ui, parts[2] if len(parts) > 2 else "", sub)
    elif sub == "approve":
        _tasks_approve(ctx.ui, parts[2] if len(parts) > 2 else "")
    elif sub in ("help", "-h", "--help"):
        for line in _TASKS_USAGE:
            ctx.ui.info(line)
    else:
        ctx.ui.warn(f"Неизвестная подкоманда /tasks: {sub}")
        for line in _TASKS_USAGE:
            ctx.ui.info(line)
    return True


async def handle_plan(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /plan。"""
    await _toggle_plan(ctx.ui, ctx.settings, ctx.ctx)
    return True
