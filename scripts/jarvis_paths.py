# -*- coding: utf-8 -*-
"""Единый резолвер путей Jarvis (этап 11, изоляция окружения).
Все конфиги/БД/очередь/costs/last_report читаются ОТНОСИТЕЛЬНО JARVIS_HOME:
  env JARVIS_HOME → Settings.workdir.parent (если там models.toml) → жёсткий путь последним.
Установщик ставит нового пользователя в ~/jarvis_RUS/.jarvis (DEST), а не в C:\Jarvis\home\.jarvis.
Секреты не трогает (только пути)."""
import os
from pathlib import Path

_FALLBACK = Path(r"C:\Jarvis\home\.jarvis").resolve()   # только последним, для нашей машины

def _workdir_parent() -> Path | None:
    try:
        from agent.config.settings import Settings
        wd = getattr(Settings(), "workdir", "") or ""
        if wd:
            p = Path(wd).expanduser().resolve()
            if (p.parent / "models.toml").exists():
                return p.parent
    except Exception:
        pass
    return None

def jarvis_home() -> Path:
    env = os.environ.get("JARVIS_HOME")
    if env:
        return Path(env).expanduser().resolve()
    wp = _workdir_parent()
    if wp:
        return wp
    return _FALLBACK

def models_toml() -> Path:
    return jarvis_home() / "models.toml"

def settings_toml() -> Path:
    return jarvis_home() / "settings.toml"

def db(name: str) -> Path:
    """имя БД без пути (memory_index.db / temporal.db / knowledge_index.db) → в JARVIS_HOME."""
    return jarvis_home() / name

def logs_dir() -> Path:
    return jarvis_home() / "logs"

def queue_path() -> Path:
    return jarvis_home() / "orchestrator_queue.json"

def costs_path() -> Path:
    return jarvis_home() / "logs" / "orchestrator_costs.jsonl"

def plan_memory() -> Path:
    return jarvis_home().parent / "workspace" / "PLAN_MEMORY.md"

def last_report() -> Path:
    return jarvis_home() / "reports" / "last_report.md"