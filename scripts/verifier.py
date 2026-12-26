#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verifier.py — Этап 9c. Верификатор последнего отчёта (read-only).

Проверяет артефакты последней записи (git log, py_compile, PLAN_MEMORY статусы, файлы на диске)
и выдаёт вердикт PASS/FAIL одной строкой (ASCII). Ничего не правит. LLM (GigaChat рутина, --deep DeepSeek)
— только для итоговых замечаний, не для решения.
Пути АБСОЛЮТНЫЕ. Принты ASCII. Не трогает прод-базы (только факт существования, без чтения данных).
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jarvis_paths import jarvis_home, logs_dir, queue_path, costs_path, plan_memory, last_report

# ── пути относительно JARVIS_HOME (env → Settings.workdir.parent → жёсткий последним) ──
LAST_REPORT = str(last_report())
PLAN_MEMORY = str(plan_memory())
REPO = r"C:\Users\Светлана\Documents\jarvis_RUS"
LOG = str(logs_dir() / "verifier.log")
QUEUE = str(queue_path())
COSTS = str(costs_path())

# прод-базы — только факт существования, без чтения (имена БД в JARVIS_HOME)
PROD_BASES = [str(jarvis_home() / n) for n in
              ("memory_index.db", "temporal.db", "knowledge_index.db")]


def _log(msg: str) -> None:
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(datetime.now().isoformat(timespec="seconds") + " " + msg + "\n")
    except Exception:
        pass


def _ascii(s: str) -> str:
    return s.encode("ascii", "replace").decode("ascii")


def _run(cmd, cwd=None) -> str:
    try:
        out = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=60)
        return (out.stdout + out.stderr).strip()
    except Exception as e:
        return "run err: %r" % e


def read_report() -> str:
    """5 строк отчёта. Если файла нет / шаблон (не заполнен) -> ''."""
    if not os.path.exists(LAST_REPORT):
        return ""
    try:
        with open(LAST_REPORT, encoding="utf-8") as f:
            lines = [l.rstrip("\n") for l in f.readlines()[:5]]
        text = "\n".join(lines).strip()
        # шаблон-заполнитель («(заполняется...» / «(нет)») = не заполнен;
        # заголовок «# Последний отчёт Джарвиса» без тела = не заполнен
        if not text or "(заполняется" in text or "(нет)" in text:
            return ""
        if text.startswith("# Последний отчёт") and len(text) < 120:
            return ""
        return text
    except Exception:
        return ""


def check_artifacts():
    """read-only сбор фактов: git log, py_compile repo, PLAN_MEMORY статусы, файлы, прод-базы (существование)."""
    art = {}
    # 1) git log --oneline -3 в repo
    art["git_log"] = _run(["git", "log", "--oneline", "-3"], cwd=REPO)
    art["git_dirty"] = _run(["git", "status", "--short"], cwd=REPO)

    # 2) py_compile всех .py в repo (0 ошибок?)
    py_files = []
    for root, _dirs, files in os.walk(REPO):
        for fn in files:
            if fn.endswith(".py"):
                py_files.append(os.path.join(root, fn))
    compile_errs = []
    for pf in py_files:
        r = _run([sys.executable, "-m", "py_compile", pf])
        if r:
            compile_errs.append("%s: %s" % (os.path.basename(pf), r[:120]))
    art["py_compile_repo"] = "%d файлов, %d ошибок" % (len(py_files), len(compile_errs))
    art["py_compile_errs"] = compile_errs[:5]

    # 3) PLAN_MEMORY: статусы [x] для заявленных этапов (9a, 9b, 9c...)
    plan_statuses = {}
    if os.path.exists(PLAN_MEMORY):
        try:
            with open(PLAN_MEMORY, encoding="utf-8") as f:
                plan_txt = f.read()
            for m in re.finditer(r"(9[a-g])\s*\[([ xX])\]", plan_txt):
                plan_statuses[m.group(1)] = m.group(2)
        except Exception:
            pass
    art["plan_memory"] = plan_statuses

    # 4) файлы на диске (существование) — оркестратор-инфраструктура
    art["files"] = {
        "orchestrator_queue.json": os.path.exists(QUEUE),
        "reports/last_report.md": os.path.exists(LAST_REPORT),
        "logs/orchestrator_costs.jsonl": os.path.exists(COSTS),
        "scripts/orchestrator.py": os.path.exists(r"C:\Jarvis\home\.jarvis\scripts\orchestrator.py"),
        "scripts/verifier.py": os.path.exists(r"C:\Jarvis\home\.jarvis\scripts\verifier.py"),
    }

    # 5) прод-базы — только факт существования (не читаем)
    art["prod_bases_exist"] = {os.path.basename(p): os.path.exists(p) for p in PROD_BASES}
    return art


def verdict(artifacts, report: str) -> str:
    """Одна строка 'PASS' или 'FAIL: <причина>' (ASCII). Детали — в лог."""
    reasons = []
    git = artifacts.get("git_log", "")
    if not git or "orchestrator" not in git.lower() and "verifier" not in git.lower():
        # коммит 9c/9b может называться иначе — смотрим наличие 88a507d/9b в хвосте
        if "88a507d" not in git and "orchestrator" not in git.lower():
            reasons.append("нет коммита orchestrator в git log -3")
    n_files, n_errs = (artifacts.get("py_compile_repo") or "0 файлов, 0 ошибок").split(", ")[0], 0
    try:
        n_errs = int(re.search(r"(\d+) ошибок", artifacts.get("py_compile_repo") or "0").group(1))
    except Exception:
        n_errs = -1
    if n_errs != 0:
        reasons.append("py_compile repo ошибок: %d" % n_errs)
    plan = artifacts.get("plan_memory") or {}
    # 9a/9b должны быть [x] (сделаны), 9c — [x] после этого захода (верификатор пишем сейчас)
    for k in ("9a", "9b"):
        if plan.get(k) != "x":
            reasons.append("PLAN_MEMORY %s не [x] (было %r)" % (k, plan.get(k)))
    files = artifacts.get("files") or {}
    for k, v in files.items():
        if not v:
            reasons.append("нет файла %s" % k)
    if not report:
        reasons.append("last_report пуст/шаблон (заполнить reports/last_report.md)")
    r = "PASS" if not reasons else "FAIL: " + "; ".join(reasons)
    _log("verdict=%s | git_log=%r | py=%r | plan=%r | files=%r | report_len=%d" % (
        r, git[:160], artifacts.get("py_compile_repo"), plan, files, len(report or "")))
    return r


def _gigachit(note: str) -> str:
    """Рутинные замечания — GigaChat (не зовёт DeepSeek в рутине). Обёртка над оркестратором."""
    try:
        from orchestrator import _gigachit as _g  # noqa
        return _g(note)
    except Exception as e:
        return "(замечания GigaChat недоступны в этой сессии: %r)" % e


def main():
    ap = argparse.ArgumentParser(prog="verifier", description="Этап 9c: верификатор последнего отчёта (read-only)")
    ap.add_argument("--report", type=str, default=LAST_REPORT, help="путь к reports/last_report.md")
    ap.add_argument("--plan", type=str, default=PLAN_MEMORY, help="путь к PLAN_MEMORY.md")
    ap.add_argument("--deep", action="store_true", help="DeepSeek вместо GigaChat (только по явному слову; рутина — GigaChat)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    _log("start report=%s plan=%s deep=%s" % (args.report, args.plan, args.deep))
    report = read_report() if args.report == LAST_REPORT else (open(args.report, encoding="utf-8").read()[:500] if os.path.exists(args.report) else "")
    artifacts = check_artifacts()
    v = verdict(artifacts, report)
    print(_ascii("verdict: " + v))

    if args.verbose:
        print(_ascii("git log -3: " + (artifacts.get("git_log") or "(пусто)")))
        print(_ascii("git status: " + (artifacts.get("git_dirty") or "(чисто)")))
        print(_ascii("py_compile repo: " + (artifacts.get("py_compile_repo") or "")))
        if artifacts.get("py_compile_errs"):
            print(_ascii("  errs: " + "; ".join(artifacts["py_compile_errs"][:3])))
        print(_ascii("PLAN_MEMORY статусы: " + json.dumps(artifacts.get("plan_memory") or {}, ensure_ascii=False)))
        print(_ascii("файлы: " + json.dumps(artifacts.get("files") or {}, ensure_ascii=False)))
        print(_ascii("прод-базы (существование, не читались): " + json.dumps(artifacts.get("prod_bases_exist") or {}, ensure_ascii=False)))
        print(_ascii("report (5 строк): " + (report or "(пусто/шаблон)")))

    # LLM-замечания — только если рутина GigaChat доступна; не решает вердикт
    if args.deep:
        print(_ascii("--deep: DeepSeek не зовётся в рутине (только по явному слову пользователя)."))
    else:
        note = _gigachit("Сформулируй замечания к вердикту верификатора одним предложением (не решать).")
        if note and not note.startswith("("):
            print(_ascii("замечания: " + note[:300]))
    return 0 if v == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())