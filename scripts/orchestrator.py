#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""orchestrator.py — Этап 9b. Оркестратор-мост (рутинный LLM = GigaChat; DeepSeek только --deep по явному слову).

Пути АБСОЛЮТНЫЕ (.jarvis). Принты — ASCII (суррогаты не печатать).
Не пишет в прод-базы (memory_index.db/temporal.db/knowledge_index.db), не трогает MEMORY.md/FACTS_CORE.
"""
import argparse
import json
import os
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jarvis_paths import jarvis_home, logs_dir, queue_path, costs_path, plan_memory, last_report

# ── пути относительно JARVIS_HOME (env → Settings.workdir.parent → жёсткий последним) ──
PLAN_MEMORY = str(plan_memory())
LAST_REPORT = str(last_report())
QUEUE = str(queue_path())
COSTS = str(costs_path())
LOG = str(logs_dir() / "orchestrator.log")
VALID_STATUS = {"pending", "running", "done", "rejected"}
MAX_PROMPT = 1500
MAX_ITER = 5
DAILY_RUB = 50.0
DAILY_TOK = 100000
WINDOW_H = 24.0


def _log(msg: str) -> None:
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(_iso() + " " + msg + "\n")
    except Exception:
        pass


def _iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _ascii(s: str) -> str:
    return s.encode("ascii", "replace").decode("ascii")


# ── валидатор очереди (9a/9b: дубль id, iterations>5, prompt>1500, status-unknown) ──
def validate_queue(items):
    out = []
    seen = set()
    warns = []
    for it in items:
        i = dict(it) if isinstance(it, dict) else {}
        iid = str(i.get("id", ""))
        if iid in seen:
            warns.append("дубль id %s (пропущен)" % iid[:8])
            continue
        seen.add(iid)
        try:
            iters = int(i.get("iterations", 0) or 0)
        except Exception:
            iters = 0
        if iters > MAX_ITER:
            i["status"] = "rejected"
            warns.append("id %s iterations=%d>5 -> rejected (anti-loop)" % (iid[:8], iters))
        st = str(i.get("status", "pending"))
        if st not in VALID_STATUS:
            i["status"] = "pending"
            warns.append("id %s status %r -> pending" % (iid[:8], st))
        p = str(i.get("prompt", ""))
        if len(p) > MAX_PROMPT:
            i["prompt"] = p[:MAX_PROMPT]
            warns.append("id %s prompt %d>1500 -> обрезан" % (iid[:8], len(p)))
        out.append(i)
    return out, warns


def load_queue():
    if not os.path.exists(QUEUE):
        return {"version": 1, "items": []}
    try:
        with open(QUEUE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) and isinstance(data.get("items"), list) else {"version": 1, "items": []}
    except Exception:
        return {"version": 1, "items": []}


def save_queue(data) -> bool:
    tmp = QUEUE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, QUEUE)
        return True
    except Exception as e:
        _log("save_queue FAIL: %r" % e)
        return False


def enqueue(prompt_text: str, status: str = "pending") -> tuple:
    data = load_queue()
    items, warns = validate_queue(data.get("items", []))
    # 9e: гейт суточного лимита ДО записи — при превышении не писать в очередь (отказ)
    try:
        lim_ok, _rub, _tok = check_daily_limit(quiet=True)
    except Exception:
        lim_ok, _rub, _tok = True, 0.0, 0
    if not lim_ok:
        warns.append("лимит 50р/100k превышен — enqueue отказал (не пишем в очередь)")
        return None, warns, False
    if status not in VALID_STATUS:
        status = "pending"
    item = {
        "id": str(uuid.uuid4()),
        "created_at": _iso(),
        "prompt": prompt_text[:MAX_PROMPT],
        "status": status,
        "iterations": 0,
        "result_ref": None,
    }
    items.append(item)
    data["items"] = items
    ok = save_queue(data)
    return item, warns, ok


def mark_running(item_id: str) -> bool:
    """исполняющий путь: ставит item status=running И инкремент iterations (0a/1g — счётчик цикла)."""
    data = load_queue()
    items, warns = validate_queue(data.get("items", []))
    for i in items:
        if str(i.get("id", "")) == str(item_id):
            i["status"] = "running"
            try:
                i["iterations"] = int(i.get("iterations", 0) or 0) + 1
            except Exception:
                i["iterations"] = 1
            data["items"] = items
            save_queue(data)
            return True
    return False


def mark_done(item_id: str, result_ref: str = None) -> bool:
    data = load_queue()
    items, _ = validate_queue(data.get("items", []))
    for i in items:
        if str(i.get("id", "")) == str(item_id):
            i["status"] = "done"
            if result_ref is not None:
                i["result_ref"] = result_ref
            data["items"] = items
            save_queue(data)
            return True
    return False


def read_plan_memory() -> str:
    try:
        if not os.path.exists(PLAN_MEMORY):
            return ""
        with open(PLAN_MEMORY, encoding="utf-8") as f:
            lines = f.readlines()
        return "".join(lines[-40:])
    except Exception:
        return ""


def read_last_report() -> str:
    try:
        if not os.path.exists(LAST_REPORT):
            return ""
        with open(LAST_REPORT, encoding="utf-8") as f:
            return "".join(f.readlines()[:5])
    except Exception:
        return ""


def build_prompt(plan: str, last_report: str, session_text: str = "") -> str:
    base = (
        "Ты — оркестратор Jarvis. Вот PLAN_MEMORY (статусы/хвосты) и последний отчёт. "
        "Сформируй СЛЕДУЮЩИЙ заход: 1) один крупный шаг (что делать), 2) критерии приёмки, "
        "3) отчёт 5 строк. Не начинай новые проекты — только следующий шаг по плану. "
        "Если хвосты — приоритет. Верни ТОЛЬКО текст промпта для Jarvis (без объяснений). "
        "Если следующий шаг не ясен — верни 'СТОП: нужно решение пользователя'.\n"
    )
    if session_text:
        base += "Контекст сессии: " + session_text[:1500] + "\n"
    base += "План: " + (plan or "(пусто)") + "\nПоследний отчёт: " + (last_report or "(нет)") + "\n"
    return base


def log_cost(model: str, input_tokens: int, output_tokens: int, rubles: float,
             channel: str = "gigachat") -> None:
    """Этап 10①: метка канала (gigachat/deepseek) в costs. Лимит 50₽/100k считает сумму обеих книг."""
    try:
        with open(COSTS, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": _iso(), "kind": "orchestrator", "model": model,
                "channel": channel,
                "input_tokens": int(input_tokens), "output_tokens": int(output_tokens),
                "rubles": round(float(rubles), 3),
            }, ensure_ascii=False) + "\n")
    except Exception:
        pass


def check_daily_limit(quiet: bool = False) -> tuple:
    limit_rub, limit_tok = DAILY_RUB, DAILY_TOK
    total_rub = 0.0
    total_tok = 0
    cut = datetime.now() - timedelta(hours=WINDOW_H)
    if os.path.exists(COSTS):
        try:
            with open(COSTS, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    ts = r.get("ts", "")
                    try:
                        t = datetime.fromisoformat(ts)
                    except Exception:
                        continue
                    if t >= cut:
                        total_rub += float(r.get("rubles", 0) or 0)
                        total_tok += int(r.get("input_tokens", 0) or 0) + int(r.get("output_tokens", 0) or 0)
        except Exception:
            pass
    over = total_rub > limit_rub or total_tok > limit_tok
    if not quiet:
        print("лимит 24ч: %.1f руб / %d токенов (порог %.0f руб / %d)%s" % (
            total_rub, total_tok, limit_rub, limit_tok, " — ПРЕВЫШЕН, стоп" if over else ""))
    return (not over), total_rub, total_tok


# ── call_llm: GigaChat (рутина). --deep → DeepSeek (только при явном --deep) ──
def _jarvis_home() -> Path:
    """Корень конфигов: env JARVIS_HOME → Settings.workdir.parent → жёсткий путь последним.
    Установщик (этап 11) ставит друга в ~/jarvis_RUS/.jarvis — не фиксированный C:\\Jarvis."""
    env = os.environ.get("JARVIS_HOME")
    if env:
        return Path(env).expanduser().resolve()
    try:
        from agent.config.settings import Settings
        wd = getattr(Settings(), "workdir", "") or ""
        if wd:
            p = Path(wd).expanduser().resolve()
            if (p.parent / "models.toml").exists():
                return p.parent
    except Exception:
        pass
    return Path(r"C:\Jarvis\home\.jarvis").resolve()


def _models_toml_path() -> str:
    # единственный источник канала 1 — models.toml относительно JARVIS_HOME (не фиксированный путь)
    return str(_jarvis_home() / "models.toml")


def _read_gigachat_creds():
    """читает [llm.custom_models."GigaChat/GigaChat-4-708B-A41"] из models.toml (api_key/base_url).
    НЕ вписывает секрет в код — только чтение из файла. Значение api_key не печатает."""
    import re
    p = _models_toml_path()
    if not os.path.exists(p):
        return None, None, None
    try:
        t = open(p, encoding="utf-8").read()
    except Exception:
        return None, None, None
    sec = re.search(r'\[llm\.custom_models\."GigaChat/GigaChat-4-708B-A41"\](.*?)(?=\n\[|\Z)', t, re.S)
    if not sec:
        return None, None, None
    block = sec.group(1)
    def _val(k):
        m = re.search(r'%s\s*=\s*"([^"]*)"' % k, block)
        return m.group(1) if m else None
    return _val("base_url"), _val("api_key"), "GigaChat/GigaChat-4-708B-A41"


def _gigachit(prompt: str) -> str:
    try:
        # живой путь: agent.bootstrap._build_provider(Settings(…)) + async provider.stream(model=…, system=…, messages=list[Message], tools=list[ToolDef])
        # источник канала 1 (GigaChat Cloud.ru): models.toml секция [llm.custom_models."GigaChat/GigaChat-4-708B-A41"]
        from agent.config.settings import Settings
        from agent.bootstrap import _build_provider
        from agent.llm.base import Message  # stream ждёт объекты Message (.role/.content), не dict
    except Exception as e:
        return "GigaChat недоступен (импорт bootstrap/base): %r" % e
    try:
        import asyncio
        base_url, api_key, model = _read_gigachat_creds()
        if not base_url or not api_key:
            return "GigaChat недоступен: в models.toml нет секции [llm.custom_models.\"GigaChat/GigaChat-4-708B-A41\"] (base_url/api_key)"
        settings = Settings(vendor="custom", provider_sdk="openai", base_url=base_url, api_key=api_key, model=model)
        p = _build_provider(settings, model_type="text")

        async def _run():
            acc = []
            dm = getattr(p, "default_model", None)
            model_name = dm if isinstance(dm, str) else (dm() if callable(dm) else model)
            async for chunk in p.stream(model=model_name, system="", messages=[Message(role="user", content=prompt)], tools=[]):
                if isinstance(chunk, str):
                    acc.append(chunk)
                elif isinstance(chunk, dict) and chunk.get("content"):
                    acc.append(chunk["content"])
                else:
                    try:
                        acc.append(str(chunk))
                    except Exception:
                        pass
            return "".join(acc)

        text = asyncio.run(_run())
        return text if text.strip() else "(GigaChat вернул пустой ответ)"
    except Exception as e:
        return "GigaChat error: %r" % e


def _deepseek(prompt: str) -> str:
    """Этап 10②: реальный клиент канала 2 (Yandex/DeepSeek), не заглушка 9b.
    Ключ читается из settings.toml через bridge_deepsk (не печатается, не в коде)."""
    try:
        from bridge_deepsk import ask_deepseek
        return ask_deepseek(prompt)
    except Exception as e:
        return "deepseek import err: %r" % e


def call_llm(prompt: str, deep: bool = False) -> tuple:
    if deep:
        # 9b: DeepSeek НЕ зовём в рутине. Только если пользователь явно сказал «--deep» в этом промпте.
        if "проверь через DeepSeek" in prompt or "deepseek" in prompt.lower():
            return _deepseek(prompt), "deepseek"
        return _gigachit(prompt), "gigachat"
    return _gigachit(prompt), "gigachat"


def main():
    ap = argparse.ArgumentParser(prog="orchestrator", description="Этап 9b: оркестратор-мост (рутина GigaChat)")
    ap.add_argument("--dry-run", action="store_true", help="не звать LLM, показать промпт (первые 500)")
    ap.add_argument("--deep", action="store_true", help="DeepSeek вместо GigaChat (только по явному слову; рутина — GigaChat)")
    ap.add_argument("--session", type=str, default="", help="путь сессии для контекста")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    _log("start dry=%s deep=%s session=%s" % (args.dry_run, args.deep, args.session))
    plan = read_plan_memory()
    last = read_last_report()
    session_text = ""
    if args.session and os.path.exists(args.session):
        try:
            with open(args.session, encoding="utf-8") as f:
                session_text = f.read()[:1500]
        except Exception:
            session_text = ""
    prompt = build_prompt(plan, last, session_text)

    if args.dry_run:
        print(_ascii("[dry-run] промпт (первые 500):\n" + prompt[:500]))
        print(_ascii("[dry-run] в очередь НЕ пишу, LLM не зову."))
        return 0

    ok, rub, tok = check_daily_limit()
    if not ok:
        print(_ascii("СТОП: дневной лимит DeepSeek/GigaChat превышен (%.1f₽ / %d токенов). Не звать DeepSeek." % (rub, tok)))
        return 2

    text, model = call_llm(prompt, deep=args.deep)
    if text.startswith(("GigaChat error", "GigaChat недоступен", "deepseek")):
        print(_ascii("LLM не ответил: %s (не звать DeepSeek повторно)" % text[:200]))
        return 3

    item, warns, ok = enqueue(text)
    if not ok:
        print(_ascii("не удалось записать очередь"))
        return 4
    if args.verbose:
        for w in warns:
            print(_ascii("warn: " + w))
    print(_ascii("enqueue id=%s status=%s model=%s queue_size=%d" % (item["id"][:12], item["status"], model, len(load_queue()["items"]))))
    print(_ascii("промпт в очереди (первые 500):\n" + text[:500]))
    return 0


if __name__ == "__main__":
    sys.exit(main())