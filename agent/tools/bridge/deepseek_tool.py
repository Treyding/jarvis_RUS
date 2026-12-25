"""Вызов удалённого субагента DeepSeek (Yandex AI Studio) как deferred-инструмент."""

from __future__ import annotations

from typing import Any

from agent.core.context import ToolContext
from agent.core.result import PermissionResult, ToolResult, ValidationResult
from agent.core.tool import Tool


class AskDeepSeekTool(Tool):
    """Вызов удалённого субагента DeepSeek (Yandex AI Studio) для сложных задач:
    анализ кода, длинные рассуждения, математика, работа с изображениями.
    Параметр images — список base64 data URL.
    """

    name = "ask_deepseek"
    description = (
        "Вызов удалённого субагента DeepSeek (Yandex AI Studio) для сложных задач: "
        "анализ кода, длинные рассуждения, математика, работа с изображениями. "
        "Параметр images — список base64 data URL."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "prompt": {"type": "string"},
            "images": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["prompt"],
    }
    deferred = True

    def is_read_only(self, args: dict[str, Any]) -> bool:
        return True

    def is_concurrency_safe(self, args: dict[str, Any]) -> bool:
        return True

    def check_permissions(self, args: dict[str, Any], ctx: ToolContext) -> PermissionResult:
        return PermissionResult.allow("只读操作")

    def validate_input(self, args: dict[str, Any], ctx: ToolContext) -> ValidationResult:
        if not args or not isinstance(args.get("prompt"), str) or not args["prompt"].strip():
            return ValidationResult.fail("prompt must be a non-empty string")
        images = args.get("images")
        if images is not None and not (isinstance(images, list) and all(isinstance(i, str) for i in images)):
            return ValidationResult.fail("images must be a list of strings or None")
        return ValidationResult.pass_()

    async def call(self, args: dict[str, Any] | None, ctx) -> ToolResult:
        try:
            from agent.bridge.deepseek import ask_deepseek
        except Exception as exc:
            return ToolResult.ok(data=f"DeepSeek bridge unavailable: {exc}")
        prompt = (args or {}).get("prompt", "")
        images = (args or {}).get("images")
        try:
            text = ask_deepseek(prompt, images=images)
        except KeyError as exc:
            return ToolResult.error(f"DeepSeek config missing: {exc}")
        except Exception as exc:
            return ToolResult.error(f"DeepSeek call failed: {exc}")
        return ToolResult.ok(data=text)
