"""微信连接命令处理器。

包含 /connect-wechat, /disconnect-wechat 命令。

@author aceFelix
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent.commands.router import CommandContext


async def _connect_wechat(
    ui,
    settings,
    loop,
    ctx,
) -> None:
    """/connect-wechat 命令 —— 微信扫码连接 JARVIS（通过 ClawBot）。

    通过腾讯 iLink Bot API 接入微信 ClawBot：
    1. 获取二维码 → 终端渲染 ASCII QR
    2. 微信扫码确认 → 拿到 bot_token
    3. 后台长轮询接收微信消息 → QueryLoop 处理 → 回复到微信

    依赖：aiohttp（HTTP 客户端）、qrcode（终端二维码渲染）。

    @author aceFelix
    """
    try:
        import aiohttp  # noqa: F401
    except ImportError:
【нужно】         ui.error("не хватает aiohttp библиотеки，запустите: pip install aiohttp")
【нужно】         ui.info("после установки можно использовать /connect-wechat для подключения WeChat сканированием")
        return

    try:
        from agent.wechat import start_wechat_in_thread, start_wechat_loop, stop_wechat
    except ImportError as e:
【нужно】         ui.error(f"модуль WeChat недоступен: {e}")
        return

    stop_wechat()

    bridge = start_wechat_in_thread(
        query_loop=loop,
        ctx=ctx,
        ui=ui,
        workdir=settings.workdir,
        main_loop=asyncio.get_running_loop(),
    )

86.      ui.info("📱 WeChat ClawBot подключается...")

    def _render_qr(qrcode_url: str) -> None:
87.          ui.info(f"Адрес для сканирования QR-кода: {qrcode_url}")
        try:
            import qrcode as _qr

            qr = _qr.QRCode(
                version=1,
                error_correction=_qr.constants.ERROR_CORRECT_M,
                box_size=1,
                border=1,
            )
            qr.add_data(qrcode_url)
            qr.make(fit=True)
            matrix = qr.modules
            rows = len(matrix)
            cols = len(matrix[0]) if rows else 0
            lines = []
            for r in range(0, rows, 2):
                top = matrix[r]
                bottom = matrix[r + 1] if r + 1 < rows else [False] * cols
                line = ""
                for c in range(cols):
                    t = top[c]
                    b = bottom[c]
                    if t and b:
                        line += "█"
                    elif t and not b:
                        line += "▀"
                    elif not t and b:
                        line += "▄"
                    else:
                        line += " "
                lines.append(line)
            ui.info("\n" + "\n".join(lines))
        except ImportError:
【нужно】             ui.info("подсказка: установка qrcode библиотеки позволяет показывать QR-код в терминале (pip install qrcode)")
        except Exception as e:
【нужно】             ui.warn(f"не удалось отобразить QR-код: {e}")

    def _verify_input(retry: bool) -> str:
        prompt = "配对码不匹配，请重新输入: " if retry else "请输入手机微信显示的数字配对码: "
        try:
            return input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            return ""

    success = await bridge.login(
        verify_callback=_verify_input,
        qrcode_callback=_render_qr,
    )

    if not success:
【нужно】         ui.error("не удалось войти в WeChat，повторите попытку")
        stop_wechat()
        return

    start_wechat_loop()

【нужно】     ui.info("✅ WeChat подключён！")
【нужно】     ui.info("   в WeChat найдите ClawBot и отправьте сообщение чтобы поговорить с Джарвисом")
    ui.info("   введите /disconnect-wechat чтобы отключиться")
    ui.info("   соединение действует 24 ч, перед истечением напомню отсканировать заново")


def _disconnect_wechat(ui) -> None:
    """/disconnect-wechat 命令 —— 断开微信 ClawBot 连接。

    @author aceFelix
    """
    try:
        from agent.wechat import get_wechat_bridge, stop_wechat
    except ImportError:
【нужно】         ui.error("модуль WeChat недоступен")
        return

    if get_wechat_bridge() is None:
【нужно】         ui.info("сейчас нет подключения WeChat")
        return

    stop_wechat()
【нужно】     ui.info("WeChat ClawBot отключён")


async def handle_connect_wechat(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /connect-wechat /wechat。"""
    await _connect_wechat(ctx.ui, ctx.settings, ctx.loop, ctx.ctx)
    return True


async def handle_disconnect_wechat(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /disconnect-wechat。"""
    _disconnect_wechat(ctx.ui)
    return True
