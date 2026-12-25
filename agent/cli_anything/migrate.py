"""CLI-Anything harness 迁移工具。

把官方 ``SKILL.md`` 转换为 Jarvis harness 格式，供 market / 脚本复用。

@author aceFelix
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def _parse_frontmatter(text: str) -> dict[str, Any] | None:
    """解析 SKILL.md 的 YAML frontmatter。"""
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return None
    try:
        return yaml.safe_load(match.group(1)) or {}
    except Exception:
        return None


def _extract_examples(body: str, cli_name: str, max_examples: int = 5) -> list[str]:
    """从正文中提取命令示例（``cli-anything-xxx ...`` 形式的代码块）。"""
    examples: list[str] = []
    for block in re.findall(r"```(?:bash|shell|powershell)?\s*\n(.*?)\n```", body, re.DOTALL):
        for line in block.splitlines():
            line = line.strip()
            if line.startswith(cli_name) and not line.endswith("--help"):
                if len(line) > 120:
                    line = line[:120] + "..."
                examples.append(line)
                if len(examples) >= max_examples:
                    return examples
    return examples


def _extract_when_to_use(description: str | None, body: str) -> str:
    """生成 when_to_use 字段。"""
    if description:
        return description.split(".")[0].strip() + "."
    first_para = body.strip().split("\n\n")[0].strip()
    if len(first_para) > 200:
        first_para = first_para[:200] + "..."
    return first_para


def _generate_skill_md(
    harness_id: str,
    name: str,
    description: str,
    when_to_use: str,
    examples: list[str],
) -> str:
    """生成 Jarvis 格式的 SKILL.md 内容。"""
    display_name = harness_id.capitalize()
    if name.startswith("cli-anything-"):
        display_name = name.replace("cli-anything-", "").replace("-", " ").title()

    frontmatter: dict[str, Any] = {
        "name": display_name,
        "id": harness_id,
        "description": description,
        "when_to_use": when_to_use,
        "trigger_words": [harness_id],
        "command": f"cli-anything-{harness_id}",
        "args": [
            {
                "name": "subcommand",
                "type": "string",
                "required": True,
                "description": 'Подкоманда для выполнения, например ``scene new -o scene.json``, ``project info``, ``--help``. Используйте правильный синтаксис подкоманд по официальной документации CLI-Anything.',
            },
            {
                "name": "json",
                "type": "boolean",
                "required": False,
                "default": True,
                "description": "Добавлять ли флаг ``--json`` для вывода структурированного JSON (рекомендуется включить).",
            },
        ],
    }
    if examples:
        frontmatter["examples"] = examples

    frontmatter_yaml = yaml.safe_dump(frontmatter, allow_unicode=True, sort_keys=False)

    return f"""---
{frontmatter_yaml}---

# {display_name} Harness

Этот harness управляет {display_name} через команду ``cli-anything-{harness_id}``.

## 使用方式

Jarvis добавляет параметр ``subcommand`` в конец ``cli-anything-{harness_id}`` и выполняет.

Например:

```bash
cli-anything-{harness_id} --json <subcommand>
```

## 命令参考

Полную справку по командам см. в официальном CLI-Anything ``skills/cli-anything-{harness_id}/SKILL.md``.

## 安装

Перед использованием установите соответствующий пакет harness:

```bash
pip install cli-anything-{harness_id}
```

> Примечание: некоторые harness могут ещё не быть опубликованы в PyPI, требуется установка из исходников.
"""


def migrate_one(
    source_skill_md: Path,
    target_dir: Path,
    harness_id: str | None = None,
) -> tuple[str, bool]:
    """迁移单个 harness。返回 (harness_id, success)。

    Args:
        source_skill_md: Путь к официальному SKILL.md.
        target_dir: Целевой корневой каталог (например, ``~/.jarvis/cli_anything/``).
        harness_id: Необязательно, принудительно задать сгенерированный harness id.
            Если не указан, выводится из ``source_skill_md.parent.name``.
            Для временных файлов, загруженных удалённо, передавайте этот параметр явно, чтобы имя каталога не использовалось как id.
    """
    if harness_id is None:
        harness_id = source_skill_md.parent.name.replace("cli-anything-", "")
    if not harness_id:
        return ("", False)

    text = source_skill_md.read_text(encoding="utf-8")
    meta = _parse_frontmatter(text)
    if meta is None:
        return (harness_id, False)

    name = str(meta.get("name", f"cli-anything-{harness_id}"))
    description = str(meta.get("description", f"CLI for {harness_id}"))
    body = _FRONTMATTER_RE.sub("", text, count=1).strip()

    when_to_use = _extract_when_to_use(description, body)
    examples = _extract_examples(body, f"cli-anything-{harness_id}")

    out_dir = target_dir / harness_id
    out_dir.mkdir(parents=True, exist_ok=True)

    skill_md = _generate_skill_md(harness_id, name, description, when_to_use, examples)
    (out_dir / "SKILL.md").write_text(skill_md, encoding="utf-8")

    return (harness_id, True)
