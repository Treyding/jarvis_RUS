"""``/schedule``：不经过模型直接管理定时任务。

为什么需要它：定时任务的主要入口是对话工具（ScheduleJob 等），但用户想在终端
里直接看列表、喊停、改期时，再绕一次 LLM 既慢又可能改错。命令层只调用
Scheduler / job_format / job_worker 的现有能力，不另写一套业务规则。

@author aceFelix
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from agent.core.daemon.job_actions import ACTION_RUN_TOOL
from agent.core.daemon.job_format import format_task_line
from agent.core.daemon.job_worker import read_tool_result

if TYPE_CHECKING:
    from agent.commands.router import CommandContext

_USAGE = (
    "использование:\n"
    "  /schedule                    列出活动任务（待触发/暂停/执行中）\n"
    "  /schedule list [--all]       列出任务（--all 含已结束）\n"
    "  /schedule pause <id>         пауза\n"
    "  /schedule resume <id>        восстановить\n"
    "  /schedule reschedule <id> <ISO时间>  改期\n"
    "  /schedule run <id>           立即执行\n"
    "  /schedule cancel <id>        отмена\n"
    "  /schedule result <id>        查看 run_tool 的完整结果"
)


def _resolve(scheduler: Any, raw: str) -> tuple[Any | None, str]:
    """按任务 ID 前缀解析；返回 (任务, 错误文案)。"""
    raw = str(raw or "").strip()
    if not raw:
        return None, "缺少任务 ID"
    matches = [t for t in scheduler.list_all() if t.id.startswith(raw)]
    if len(matches) == 1:
        return matches[0], ""
    if len(matches) > 1:
        ids = "、".join(t.id for t in matches[:5])
        return None, f"多个任务匹配 {raw}：{ids}（请输入更长的前缀）"
    return None, f"未找到任务 {raw}（/schedule 查看当前任务）"


def handle_schedule(ctx: CommandContext, stripped: str) -> bool:
    """处理 ``/schedule`` 的列表与生命周期操作。"""
    scheduler = getattr(ctx, "scheduler", None)
    if scheduler is None:
【нужно】         ctx.ui.warn("в текущей среде планировщик не установлен，/schedule недоступен（используйте CLI или serve хост）")
        return True

    parts = stripped.split()
    args = parts[1:] if len(parts) > 1 else []
    if not args or args[0].lower() in ("list", "ls"):
        include_all = any(a in ("--all", "-a") for a in args)
        tasks = scheduler.list_all() if include_all else scheduler.list_active()
        if not tasks:
【нужно】             ctx.ui.info("сейчас нет запланированных задач。")
            return True
        header = (
            f"定时任务 {len(tasks)} 个"
            f"（{'含已结束' if include_all else '待触发/暂停/执行中'}）："
        )
        ctx.ui.info(
            "\n".join([header] + [format_task_line(t, i) for i, t in enumerate(tasks, 1)])
        )
        return True

    op = args[0].lower()
    if op in ("help", "--help", "-h"):
        ctx.ui.info(_USAGE)
        return True

    if op in ("pause", "resume", "cancel", "run", "run_now"):
        if len(args) < 2:
            ctx.ui.warn(f"использование: /schedule {op} <ID задачи>")
            return True
        task, error = _resolve(scheduler, args[1])
        if error:
            ctx.ui.warn(error)
            return True
        if op == "pause":
            ok, label = scheduler.pause_task(task.id), "пауза"
        elif op == "resume":
            ok, label = scheduler.resume_task(task.id), "восстановить"
        elif op == "cancel":
            ok, label = scheduler.cancel_task(task.id), "отмена"
        else:
            ok, label = scheduler.run_now(task.id), "安排立即执行"
        if not ok:
【нужно】             ctx.ui.warn(f"задача {task.id} текущий статус {task.status}，невозможно{op}")
        else:
            ctx.ui.info(f"✓ задача {task.id} {label} ({task.content})")
        return True

    if op == "reschedule":
        if len(args) < 3:
            ctx.ui.warn("использование: /schedule reschedule <ID задачи> <ISO-время>")
            return True
        task, error = _resolve(scheduler, args[1])
        if error:
            ctx.ui.warn(error)
            return True
        try:
            ok = scheduler.reschedule_task(task.id, args[2])
        except ValueError as exc:
            ctx.ui.warn(str(exc))
            return True
        if not ok:
【нужно】             ctx.ui.warn(f"задача {task.id} текущий статус {task.status}，невозможно перенести срок")
        else:
            ctx.ui.info(
                f"✓ 已把任务 {task.id} 改到 {args[2]}（若处于暂停，恢复后生效）"
            )
        return True

    if op == "result":
        if len(args) < 2:
            ctx.ui.warn("использование: /schedule result <ID задачи>")
            return True
        task, _error = _resolve(scheduler, args[1])
        if task is not None and task.action != ACTION_RUN_TOOL:
【нужно】             ctx.ui.warn(f"задача {task.id} не является run_tool действием，нет файла результата инструмента")
            return True
        task_id = task.id if task is not None else args[1]
        data = read_tool_result(task_id)
        if data is None:
【нужно】             ctx.ui.warn(f"не найден для задачи {args[1]} файл результата инструмента")
        else:
            ctx.ui.info(data)
        return True

【нужно】     ctx.ui.warn("неизвестная подкоманда。\n" + _USAGE)
    return True


__all__ = ["handle_schedule"]
