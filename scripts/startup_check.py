# -*- coding: utf-8 -*-
"""5g: самодиагностика при старте - ASCII-отчёт PASS/WARN/FAIL по CHECKS_REGISTRY.
degraded-режим: при любом FAIL сборка промпта не падает, в system prompt пометка [degraded: ...].
Тест с поломкой: temporal.db отсутствует/битый -> FAIL + degraded-строка в промпте."""
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks_registry import CHECKS_REGISTRY, run_all, register_check

PASS = "PASS"; WARN = "WARN"; FAIL = "FAIL"

def ascii_report(results=None):
    """Полный ASCII-отчёт PASS/WARN/FAIL по всем зарегистрированным проверкам."""
    results = results if results is not None else run_all()
    lines = ["=== startup diagnostics ==="]
    n_pass = n_warn = n_fail = 0
    for name, (ok, detail) in results.items():
        tag = PASS if ok else (WARN if ("warn" in str(detail).lower() or "skip" in str(detail).lower()) else FAIL)
        if tag == PASS: n_pass += 1
        elif tag == WARN: n_warn += 1
        else: n_fail += 1
        lines.append("[%s] %s - %s" % (tag, name, detail))
    lines.append("=== %d PASS / %d WARN / %d FAIL ===" % (n_pass, n_warn, n_fail))
    return "\n".join(lines), n_fail

def degraded_note(results=None):
    """degraded-строка для system prompt (только если есть FAIL). Нет FAIL -> '' (не ломает сборку)."""
    results = results if results is not None else run_all()
    fails = [name for name, (ok, _) in results.items() if not ok]
    if not fails:
        return ""
    return "[degraded: " + ", ".join(fails) + "]"

@register_check("temporal_schema_canon")
def _check_temporal_schema():
    import sqlite3
    dbp = os.path.join(os.path.dirname(os.path.dirname(__file__)), "temporal.db")
    try:
        con = sqlite3.connect(dbp)
        live = [r[1] for r in con.execute("PRAGMA table_info(temporal_memories)")]
        con.close()
        from init_temporal import CANON_COLUMNS
        return live == list(CANON_COLUMNS), "канон %d колонок совпадает" % len(live)
    except Exception as e:
        return False, "temporal.db недоступен/канон не совпал: %r" % e

@register_check("temporal_db_exists")
def _check_temporal_exists():
    dbp = os.path.join(os.path.dirname(os.path.dirname(__file__)), "temporal.db")
    return os.path.exists(dbp), "temporal.db %s" % ("есть" if os.path.exists(dbp) else "НЕТ")

@register_check("facts_core_file")
def _check_facts_core():
    p = os.path.join(os.path.dirname(os.path.dirname(__file__)), "FACTS_CORE.md")
    return os.path.exists(p), "FACTS_CORE.md %s" % ("есть" if os.path.exists(p) else "НЕТ")

@register_check("memory_registry_populated")
def _check_memory_registry():
    """⑦ ключи в memory_registry.json + last_verified не null → PASS, иначе WARN «запусти scan»."""
    import json
    p = os.path.join(os.path.dirname(os.path.dirname(__file__)), "memory_registry.json")
    if not os.path.exists(p):
        return False, "memory_registry.json НЕТ — запусти scan (реестр пуст)"
    try:
        d = json.loads(open(p, encoding="utf-8", errors="ignore").read())
    except Exception:
        return False, "memory_registry.json битый — запусти scan"
    keys = d.get("keys") if isinstance(d, dict) else None
    if keys is None:
        # формат реестра: dict верхнего уровня {"rule:...": {...}, ...} (без обёртки keys)
        keys = list(d.keys()) if isinstance(d, dict) else []
    if isinstance(keys, dict):
        keys = list(keys)
    lv = d.get("last_verified") if isinstance(d, dict) else None
    if not keys:
        return False, "warn: реестр пуст (0 ключей) — запусти scan"
    if lv is None:
        return False, "warn: ключей %d, last_verified null — запусти scan" % len(keys)
    return True, "memory_registry: %d ключей, last_verified %s" % (len(keys), str(lv)[:19])

@register_check("orchestrator_pending")
def _check_orchestrator_pending():
    """9d: есть ли в очереди промпты со status='pending' от оркестратора.
    НЕ запускает автоматически — только показывает и ждёт «y» (пользователь решает).
    Инкремент iterations — в исполняющем пути (orchestrator.mark_running: 0→1 за проход; >5 → валидатор rejected anti-loop).
    Есть pending -> WARN «есть промпт от оркестратора: <id[:12]> <первые 200 симв prompt>, выполнить? [y/N]» (в detail — счётчик pending).
    Нет pending -> PASS (молча). Неинтерактивно (автостарт): WARN в лог/консоль, pending остаётся — старт НЕ блокируется."""
    import json
    qp = os.path.join(os.path.dirname(os.path.dirname(__file__)), "orchestrator_queue.json")
    if not os.path.exists(qp):
        return True, "очереди нет — pending нет"
    try:
        with open(qp, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return True, "очередь не читается (пусто/битая) — pending нет"
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return True, "очередь без items — pending нет"
    pend = [it for it in items if isinstance(it, dict) and str(it.get("status", "")) == "pending"]
    if not pend:
        return True, "pending нет"
    p = pend[0]
    pid = str(p.get("id", ""))[:12]
    pr = str(p.get("prompt", ""))[:200]
    return False, "warn: есть промпт от оркестратора: %s %s, выполнить? [y/N] (pending счётчик: %d)" % (pid, pr, len(pend))

def main():
    rep, n_fail = ascii_report()
    print(rep)
    note = degraded_note()
    if note:
        print("DEGRADED:", note)
    return 0 if n_fail == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
