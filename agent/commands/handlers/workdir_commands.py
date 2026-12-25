"""``/workdir``：查看与设置桌面快捷方式的默认工作目录。

桌面快捷方式由 ``agent/resident/launcher.py`` 启动，它优先读取
``[resident] default_workdir``。本命令只改这个持久化默认值，**不切换当前会话**
的 workdir；``jarvis --workdir`` 仍是一次性最高优先级覆盖。

@author aceFelix
@since 2026-12-10
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from agent.config.config_ops import ENTRY_TERMINAL, apply_config_patch
from agent.config.workspace import default_workspace, unsafe_reason

if TYPE_CHECKING:
    from agent.commands.router import CommandContext

_CONFIG_KEY = "default_workdir"


def _show(ctx: CommandContext) -> None:
    """显示当前会话、本次启动和桌面默认工作区。"""
    settings = getattr(ctx, "settings", None)
    if settings is None:
88.          ctx.ui.warn("В текущем контексте нет экземпляра конфигурации，невозможно прочитать рабочую область")
        return
    current = str(getattr(settings, "workdir", "") or "")
    launch = str(getattr(settings, "launch_workdir", "") or "")
    default = str(getattr(settings, "resident_default_workdir", "") or "")
    lines = [
        "工作区",
        f"  当前会话：{current or '（未设置）'}",
        f"  本次启动目录：{launch or '（未知）'}",
        f"  桌面默认：{default or '（未设置，桌面启动沿用自动解析）'}",
        f"  推荐默认：{default_workspace()}",
        "",
        "设置桌面默认工作区：/workdir <路径>",
        "使用推荐默认：/workdir default",
        "清除默认：/workdir reset",
        "一次性覆盖当前启动：jarvis --workdir <路径>",
    ]
    ctx.ui.info("\n".join(lines))


def _clean_path(raw: str) -> str:
    """去掉用户粘贴时成对包住路径的引号。"""
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"\"", "'"}:
        return text[1:-1].strip()
    return text


def _prepare_path(raw: str, *, recommended: bool = False) -> Path | None:
    """展开、创建并校验工作目录；失败返回 None。"""
    path = default_workspace() if recommended else Path(_clean_path(raw)).expanduser()
    try:
        path = path.resolve()
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    if not path.is_dir():
        return None
    return path


def _persist(ctx: CommandContext, path: Path | None) -> bool:
    """把桌面默认工作区写入 ``[resident] default_workdir``；None 表示清空。"""
    settings = getattr(ctx, "settings", None)
    if settings is None:
【нужно】         ctx.ui.warn("в текущем контексте нет экземпляра конфигурации，невозможно сохранить рабочую область")
        return False
    outcome = apply_config_patch(
        settings,
        {_CONFIG_KEY: str(path) if path is not None else ""},
        workdir=str(getattr(settings, "workdir", "") or ""),
        permission_mode=str(getattr(settings, "permission_mode", "default") or "default"),
        reason="用户通过 /workdir 设置桌面默认工作区",
        entry=ENTRY_TERMINAL,
    )
    if not outcome.ok:
        ctx.ui.warn(outcome.text)
        return False
    ctx.ui.info(outcome.text)
    return True


async def handle_workdir(ctx: CommandContext, stripped: str) -> bool:
    """处理 ``/workdir``、``/workdir <路径>``、default 与 reset。"""
    parts = stripped.split(maxsplit=1)
    if len(parts) == 1:
        _show(ctx)
        return True

    arg = parts[1].strip()
    if arg.lower() in {"reset", "clear"}:
        if _persist(ctx, None):
89.              ctx.ui.info("Рабочая область рабочего стола по умолчанию очищена；при следующем запуске рабочего стола восстановится автоматическое определение")
        return True

    recommended = arg.lower() in {"default", "recommended"}
    path = _prepare_path(arg, recommended=recommended)
    if path is None:
90.          ctx.ui.warn(f"Каталог недоступен：{arg}（невозможно создать или это не каталог）")
        return True
    reason = unsafe_reason(path)
    if reason:
1. 【нужно】         ctx.ui.warn(f"Каталог не подходит в качестве рабочей области：{reason}")
        return True
    if _persist(ctx, path):
2. 【нужно】         ctx.ui.info(f"Рабочая область по умолчанию на рабочем столе установлена：{path}（вступит в силу при следующем запуске из ярлыка）")
    return True


__all__ = ["handle_workdir"]
