"""媒体与剪贴图片命令处理器。

包含 /paste, /image, /say 命令。

@author aceFelix
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent.commands.router import CommandContext


async def handle_paste(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /paste /p /clipboard：将剪贴板图片加入待发送列表。"""
    # 延迟导入 core.images 中的图片辅助函数，避免循环引用
    from agent.core.images import _load_image_from_clipboard, _pending_images

    ui = ctx.ui
    img = _load_image_from_clipboard()
    if img is None:
67.          ui.warn("В буфере обмена нет изображения（или отсутствует Pillow）")
    else:
        _pending_images(ctx.ctx).append(img)
68.          ui.info("✅ Добавлено изображение из буфера обмена，оно будет отправлено со следующим сообщением")
    return True


async def handle_image(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /image <path> /img <path>：加载本地图片到待发送列表。"""
    from agent.core.images import _load_image_from_path, _pending_images

    ui = ctx.ui
    parts = stripped.split(None, 1)
    if len(parts) < 2:
【нужно】         ui.warn("использование: /image <путь изображения>")
        return True

    img = _load_image_from_path(parts[1].strip())
    if img is None:
【нужно】         ui.warn(f"не удалось загрузить изображение: {parts[1].strip()}")
    else:
        _pending_images(ctx.ctx).append(img)
【нужно】         ui.info(f"✅ изображение добавлено，будет приложено к следующему сообщению: {parts[1].strip()}")
    return True


async def handle_say(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /say <text>：语音朗读。"""
    from agent.commands.handlers.voice_commands import _say

    parts = stripped.split(" ", 1)
    text = parts[1] if len(parts) > 1 else ""
    _say(ctx.ui, ctx.settings, text)
    return True
