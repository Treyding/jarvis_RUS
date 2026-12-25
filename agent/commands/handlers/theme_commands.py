"""``/theme``：查看、预览与切换终端主题。

主题写入沿用 ``apply_config_patch``（校验、原子落盘、副作用账本与 /undo），
并通过一次性 ``ui_theme`` apply hook 让当前 RichCLI 立即换色；启动动画只在
下次启动时读取新主题。

@author aceFelix
@since 2026-12-13
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent.config.config_ops import ENTRY_TERMINAL, apply_config_patch
from agent.config.config_specs import register_apply_hook, unregister_apply_hook
from agent.config.config_specs_ui import UI_THEME_APPLY
from agent.ui.themes import DEFAULT_THEME, THEMES, get_theme, theme_choices

if TYPE_CHECKING:
    from agent.commands.router import CommandContext

_USAGE = (
    "Использование:\n"
    "  /theme                 текущий и доступные темы\n"
    "  /theme <name>          переключить и сохранить (jarvis / neon)\n"
    "  /theme preview <name>  только предпросмотр, не сохранять\n"
    "  /theme reset           вернуть по умолчанию jarvis"
)


def _current(ctx: CommandContext) -> str:
    settings = getattr(ctx, "settings", None)
    return get_theme(str(getattr(settings, "ui_theme", DEFAULT_THEME) or "")).name


def _show(ctx: CommandContext) -> None:
    """显示当前主题与全部可选主题。"""
    current = _current(ctx)
    lines = [f"Текущая тема терминала: {current}"]
    for name in theme_choices():
        theme = THEMES[name]
        marker = "  ← текущая" if name == current else ""
        lines.append(f"  {name:<7} {theme.label} — {theme.description}{marker}")
    lines.append("")
    lines.append("Переключить: /theme neon    предпросмотр: /theme preview neon    сброс: /theme reset")
    ctx.ui.info("\n".join(lines))


def _preview(ctx: CommandContext, name: str) -> None:
    """渲染静态反应炉预览，不写配置、不改当前主题。"""
    from agent.ui.boot_animation import render_theme_preview

    theme = THEMES.get(name)
    if theme is None:
        ctx.ui.warn(f"Нет темы {name}; доступно: {', '.join(theme_choices())}")
        return
    console = getattr(ctx.ui, "_console", None)
    if console is not None:
        console.print(render_theme_preview(name))
    else:
        ctx.ui.info(f"{theme.label} — {theme.description}")


def _set(ctx: CommandContext, name: str) -> None:
    """校验、落盘并通过一次性 hook 立即切换当前 CLI。"""
    if name not in THEMES:
        ctx.ui.warn(f"Нет темы {name}; доступно: {', '.join(theme_choices())}")
        return
    settings = getattr(ctx, "settings", None)
    if settings is None:
        ctx.ui.warn("В текущем контексте нет экземпляра конфигурации, не могу сохранить тему")
        return

    # apply hook 只在 apply_config_patch 有实际变更时执行；即使值没变，
    # 后面也会再调用一次 set_theme，保证当前 Console 与配置一致。
    def _apply_current() -> tuple[bool, str]:
        ctx.ui.set_theme(name)
        return True, "Терминал переключён; стартовая анимация применится при следующем запуске"

    register_apply_hook(UI_THEME_APPLY, _apply_current)
    try:
        outcome = apply_config_patch(
            settings,
            {"ui_theme": name},
            workdir=str(getattr(settings, "workdir", "") or ""),
            permission_mode=str(getattr(settings, "permission_mode", "default") or "default"),
            reason="Пользователь переключил тему терминала через /theme",
            entry=ENTRY_TERMINAL,
        )
    finally:
        unregister_apply_hook(UI_THEME_APPLY, _apply_current)
    if not outcome.ok:
        ctx.ui.warn(outcome.text)
        return
    ctx.ui.set_theme(name)
    ctx.ui.info(outcome.text)
    ctx.ui.info("Стартовая анимация при следующем запуске возьмёт новую тему.")


def handle_theme(ctx: CommandContext, stripped: str) -> bool:
    """处理 ``/theme``、``/theme <name>``、preview 与 reset。"""
    parts = stripped.split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    low = arg.lower()
    if not arg or low in {"list", "show", "help"}:
        _show(ctx)
        return True
    if low == "reset":
        _set(ctx, DEFAULT_THEME)
        return True
    if low.startswith("preview "):
        _preview(ctx, arg.split(maxsplit=1)[1].strip().lower())
        return True
    if low.startswith("preview"):
        ctx.ui.info(_USAGE)
        return True
    _set(ctx, low)
    return True


__all__ = ["handle_theme"]
