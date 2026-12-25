"""版本更新命令处理器（/update）。

流程：检查最新版 → 询问是否升级 → 下载（带百分比）→ 启动安装器并自动退出，
安装器等待本进程退出后完成安装。启动时若缓存里有新版本，也会先询问一次。

@author aceFelix
"""

from __future__ import annotations

import sys
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent.commands.router import CommandContext


def _confirm_upgrade(ui, latest: str, cur: str) -> bool:
    """询问是否升级；用户取消返回 False。"""
    from agent.ui.terminal_picker import pick_from_list

    choice = pick_from_list(
        [
            ("yes", f"立即升级到 {latest}", "下载安装包，退出后自动安装"),
            ("no", "稍后再说", "保留当前版本"),
        ],
        title=f"发现新版本 {latest}（当前 {cur}），是否现在升级？",
        current="yes",
    )
    return choice == "yes"


def _progress_printer(ui):
    """下载进度回调：只在跨过 25% 档位时打印一行，避免刷屏。"""
    state = {"bucket": -1}

    def _cb(done: int, total: int) -> None:
        if total > 0:
            pct = min(100, int(done * 100 / total))
            bucket = pct // 25
            if bucket != state["bucket"]:
                state["bucket"] = bucket
【нужно】                 ui.info(f"загрузка установочного пакета… {pct}%")
        else:
            bucket = min(3, done // (4 << 20))
            if bucket != state["bucket"]:
                state["bucket"] = bucket
【нужно】                 ui.info(f"загрузка установочного пакета… {done // (1 << 20)} MB")

    return _cb


def _do_upgrade(ctx: CommandContext, latest: str) -> bool:
    """下载并安排升级；安装器渠道成功时设置 ctx.should_exit。

    @return True 表示已安排升级且 jarvis 需要退出
    """
    from agent import update as update_mod

    ui = ctx.ui
【нужно】     ui.info("загружается пакет обновления（около 12–13MB）…")
    ok, output = update_mod.run_upgrade(
        on_progress=_progress_printer(ui), latest=latest
    )
    if not ok:
【нужно】         ui.error(output.splitlines()[-1] if output else "обновление не удалось")
        cmd = update_mod.upgrade_command()
        if cmd:
【нужно】             ui.info("можно выполнить вручную：" + " ".join(cmd))
        elif update_mod.detect_installer() == "installer":
            ui.info(
                "也可到 https://gitcode.com/acefelix/jarvis/releases 手动下载安装。"
            )
        return False

    if update_mod.detect_installer() != "installer":
【нужно】         ui.info("обновление завершено，перезапустите jarvis для вступления в силу。")
        return False

    ui.info(output)
【нужно】     ui.info("jarvis скоро завершит работу и покажет окно прогресса установки；не нужно отмечать компоненты или нажимать“Далее”。")
    time.sleep(1.5)  # 留时间给用户看清提示
    ctx.should_exit = True
    return True


def prompt_startup_update(ctx: CommandContext) -> bool:
    """启动时用 24h 缓存询问一次升级；返回 True 表示已安排升级需退出。"""
    from agent import update as update_mod

    latest = update_mod.cached_latest()
    if not latest:
        return False
    cur = update_mod.current_version()
    if not update_mod.is_newer(latest, cur):
        return False
    if not _confirm_upgrade(ctx.ui, latest, cur):
        return False
    return _do_upgrade(ctx, latest)


def handle_update(ctx: CommandContext, stripped: str) -> bool:
    """处理 /update：检查、确认、下载并安排升级（安装器渠道自动退出）。

    @param ctx: REPL 共享状态（用到 ui / should_exit）
    @param stripped: 原始输入（本命令无参数）
    @return True 表示命令已处理
    """
    from agent import update as update_mod

    ui = ctx.ui
    cur = update_mod.current_version()
    latest = update_mod.latest_version()
    if not latest:
83.          ui.info(f"Текущая версия {cur}；не удалось подключиться к PyPI / GitCode для проверки обновлений（офлайн или сеть ограничена）。")
        return True

    if not update_mod.is_newer(latest, cur):
84.          ui.info(f"Установлена последняя версия {cur}。")
        return True

    if not _confirm_upgrade(ui, latest, cur):
85.          ui.info("Отменено；позже можно снова выполнить /update。")
        return True

    _do_upgrade(ctx, latest)
    return True


class _CliUI:
    """--update 的最小输出适配器（不依赖 Rich / REPL）。"""

    def info(self, text: str) -> None:
        print(text)

    def error(self, text: str) -> None:
        print(text, file=sys.stderr)


def run_update_cli() -> int:
    """``jarvis --update`` 的非交互升级入口。

    不进入 REPL、不弹确认框；安装器渠道会启动升级器并让进程退出，
    pip/uv 渠道直接执行包管理器升级。返回进程退出码。
    """
    from agent import update as update_mod

    ui = _CliUI()
    cur = update_mod.current_version()
    latest = update_mod.latest_version()
    if not latest:
【нужно】         ui.error(f"текущая версия {cur}；не удалось подключиться к PyPI / GitCode для проверки обновлений。")
        return 1
    if not update_mod.is_newer(latest, cur):
【нужно】         ui.info(f"сейчас уже последняя версия {cur}。")
        return 0

【нужно】     ui.info(f"найдена новая версия {latest}（текущая {cur}），начинается обновление…")
    ui.info("Скачивается пакет обновления (около 12–13 МБ)…")
    ok, output = update_mod.run_upgrade(
        on_progress=_progress_printer(ui), latest=latest
    )
    if not ok:
        ui.error(output.splitlines()[-1] if output else "сбой обновления")
        cmd = update_mod.upgrade_command()
        if cmd:
【нужно】             ui.info("можно выполнить вручную：" + update_mod.format_command(cmd))
        elif update_mod.detect_installer() == "installer":
【нужно】             ui.info("также можно на https://gitcode.com/acefelix/jarvis/releases вручную скачать и установить。")
        return 1

    ui.info(output)
    if update_mod.detect_installer() == "installer":
【нужно】         ui.info("jarvis скоро завершит работу и покажет окно прогресса установки；не нужно отмечать компоненты или нажимать“Далее”。")
        time.sleep(1.5)
    else:
【нужно】         ui.info("обновление завершено，перезапустите jarvis для вступления в силу。")
    return 0

