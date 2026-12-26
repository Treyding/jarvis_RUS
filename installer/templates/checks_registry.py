# -*- coding: utf-8 -*-
import os
"""5g: реестр самодиагностики при старте. Подсистемы регистрируют проверки при импорте (CHECKS_REGISTRY).
Каждая проверка: name -> callable() -> (ok: bool, detail: str). ASCII-отчёт/FAIL->degraded в startup_check.py."""
from collections import OrderedDict

CHECKS_REGISTRY = OrderedDict()

def register_check(name):
    """Декоратор: регистрирует проверку в CHECKS_REGISTRY при импорте модуля."""
    def deco(fn):
        CHECKS_REGISTRY[name] = fn
        return fn
    return deco

CHECKS_REGISTRY.register_check = register_check

def run_all():
    """Прогон всех зарегистрированных проверок. Возвращает OrderedDict name -> (ok, detail)."""
    out = OrderedDict()
    for name, fn in CHECKS_REGISTRY.items():
        try:
            ok, detail = fn()
        except Exception as e:
            ok, detail = False, "ошибка прогона: %r" % e
        out[name] = (bool(ok), str(detail))
    return out

# xa (этап a): живой старт с настоящим ToolRegistry (без действий, exit 0). Не блокирует сборку — WARN при недоступности.
@register_check("live_startup_prompt_filled")
def _check_live_startup():
    import subprocess, sys
    probe = r"C:\Jarvis\home\.jarvis\scripts\live_alpha_probe.py"
    if not os.path.exists(probe):
        return False, "live_alpha_probe.py нет"
    r = subprocess.run([sys.executable, probe], capture_output=True, text=True, timeout=60)
    ok = "LIVE_PROBE_OK" in r.stdout and "BLOCK_FACTSC: True" in r.stdout and "BLOCK_TOOLS: True" in r.stdout and r.returncode == 0
    size = ""
    for ln in r.stdout.splitlines():
        if ln.startswith("LIVE_PROMPT_SIZE:"):
            size = ln.split(":",1)[1].strip()
    return ok, "живой промпт %s байт, блоки на месте, tool-секция заполнена" % size if ok else "скрипт не собрал промпт: " + r.stderr.strip()[:120]

# 5g — лёгкая проверка «инструменты зарегистрированы» (без subprocess, <50ms).
# Не проверяет вызов (это tool smoke --deep), только регистрацию и минимальную контрактную целостность.
# Фактические имена реестра (build_default_registry, проверено 26.12): Bash, FileRead/Write/Edit, Glob, Grep,
# WebFetch, memory_search (51 шт). temporal/knowledge_index — функции памяти/индекса, НЕ tools реестра → WARN, не FAIL.
_EXPECTED_TOOL_NAMES = ["Bash", "FileRead", "FileWrite", "FileEdit", "Glob", "Grep", "WebFetch", "memory_search"]
_NON_TOOL_FUNCTIONS = ["temporal", "knowledge_index"]  # в реестре их нет — это не дефект tools

@register_check("tools_registered")
def _check_tools_registered():
    try:
        from agent.core.tool import build_default_registry
        reg = build_default_registry()
    except Exception as e:
        return False, "не собрать реестр: %r" % e
    tools = reg.all() if hasattr(reg, "all") else []
    if not tools:
        return False, "реестр пуст — инструменты не зарегистрированы"
    by_name = {getattr(t, "name", None) or "" for t in tools}
    missing = [n for n in _EXPECTED_TOOL_NAMES if n not in by_name]
    absent_functions = [n for n in _NON_TOOL_FUNCTIONS if n not in by_name]
    bad = [getattr(t, "name", "?") for t in tools
           if not (getattr(t, "name", "") and isinstance(getattr(t, "input_schema", None), dict) and callable(getattr(t, "call", None)))]
    if not tools:
        return False, "реестр пуст — инструменты не зарегистрированы"
    if missing or bad:
        return False, "не хватает/битые: %s / %s" % (", ".join(missing) or "-", ", ".join(bad) or "-")
    warn = ("функции %s не tools реестра (OK)" % ", ".join(absent_functions)) if absent_functions else ""
    return True, "инструменты %d шт, ожидаемые имена на месте%s" % (len(tools), " — " + warn if warn else "")
