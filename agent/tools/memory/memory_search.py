"""Поиск по истории прошлых сессий (FTS5, memory_index.db).

Этап 2 PLAN_MEMORY.md: read-only инструмент поверх индекса, построенного
в этапе 1 (scripts/index_sessions.py). Не пишет ни в БД, ни в сессии.

@author Jarvis (этап 2)
"""

from __future__ import annotations

import sqlite3
from typing import Any

from agent.core.context import ToolContext
from agent.core.result import PermissionResult, ToolResult, ValidationResult
from agent.core.tool import JSONSchema, Tool

DB_PATH = r"C:\Jarvis\home\.jarvis\memory_index.db"


class MemorySearchTool(Tool):
    """Поиск по истории прошлых сессий Jarvis (FTS5).

    Возвращает релевантные фрагменты из прошлых диалогов. Использовать,
    когда пользователь спрашивает о прошлом («а что мы решали про...»,
    «что было вчера») или когда сам не уверен.
    """

    name = "memory_search"
    description = (
        "Поиск по истории прошлых сессий Jarvis (FTS5). Возвращает релевантные"
        " фрагменты из прошлых диалогов. Использовать, когда пользователь"
        " спрашивает о прошлом («а что мы решали про...», «что было вчера»)"
        " или когда сам не уверен."
    )
    input_schema: JSONSchema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Поисковый запрос (FTS5 MATCH, как есть)"},
            "k": {"type": "integer", "description": "сколько результатов вернуть", "default": 5},
            "kind": {
                "type": "string",
                "enum": ["episode", "fact"],
                "description": "episode=прошлые диалоги (индексированы); fact=факты (пока нет, вернётся пустой список)",
                "default": "episode",
            },
        },
        "required": ["query"],
    }
    max_result_chars = 4_000

    def is_read_only(self, args: dict[str, Any]) -> bool:
        return True

    def is_concurrency_safe(self, args: dict[str, Any]) -> bool:
        return True

    def check_permissions(self, args: dict[str, Any], ctx: ToolContext) -> PermissionResult:
        return PermissionResult.allow("Чтение индекса истории (только чтение)")

    def validate_input(self, args: dict[str, Any], ctx: ToolContext) -> ValidationResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ValidationResult.fail("query не может быть пустым")
        k = args.get("k", 5)
        try:
            k = int(k)
        except (TypeError, ValueError):
            return ValidationResult.fail("k должен быть целым числом")
        if k < 1 or k > 50:
            return ValidationResult.fail("k должен быть от 1 до 50")
        kind = str(args.get("kind", "episode"))
        if kind not in ("episode", "fact"):
            return ValidationResult.fail("kind должен быть episode или fact")
        return ValidationResult.pass_()

    async def call(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        import os

        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.ok([])
        k = int(args.get("k", 5))
        kind = str(args.get("kind", "episode"))

        if kind != "episode":
            return ToolResult.ok([])

        if not os.path.exists(DB_PATH):
            return ToolResult.ok([])

        try:
            con = sqlite3.connect(DB_PATH)
            con.text_factory = str
            cur = con.cursor()
            rows = cur.execute(
                "SELECT m.text, m.session_id, m.ts, f.rank FROM messages_fts f "
                "JOIN messages m ON m.id = f.rowid WHERE messages_fts MATCH ? "
                "ORDER BY f.rank LIMIT ?",
                (query, k),
            ).fetchall()
            con.close()
            results = [
                {"text": str(r[0]), "session_id": str(r[1]), "ts": float(r[2]) if r[2] is not None else 0.0, "rank": float(r[3]) if r[3] is not None else 0.0}
                for r in rows
            ]
            return ToolResult.ok(results)
        except Exception as e:
            return ToolResult.ok([])


def register_memory_tools(registry) -> None:
    registry.register(MemorySearchTool())