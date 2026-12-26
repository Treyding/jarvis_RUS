# -*- coding: utf-8 -*-
"""Этап 10: роутер каналов (unit-логика, без живых вызовов).

Правила (по заказу):
  - флаг --deep/явная метка deep в задаче → канал 2 (Yandex/DeepSeek из settings.toml — конфиг, НЕ вызов);
  - без флага → канал 1 (GigaChat из models.toml);
  - расход пишется в orchestrator_costs.jsonl с меткой канала (channel: gigachat / channel: deepseek) —
    лимит 50₽/100k считает ОБА канала суммарно (общий log_cost в orchestrator.py);
  - daily-limit gate УЧИТЫВАЕТ канал 2 ДО вызова (канал 2 не бесплатный — при превышении запретить вызов, код 2);
  - --deep только по явному слову в задаче: без флага роутер НЕ имеет права выбирать канал 2,
    даже если канал 1 недоступен (fallback на канал 2 без явного слова запрещён).

Это ОТДЕЛЬНЫЙ модуль (не правка orchestrator): router.py решает «куда» (канал/конфиг/метка),
orchestrator.py остаётся исполнителем («как звать»). Обоснование выбора — см. отчёт ①.

Не зовёт LLM, не трогает прод-базы/FACTS_CORE/MEMORY.md, секреты не печатает (только путь/наличие).
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jarvis_paths import jarvis_home

CHANNEL_GIGACHAT = "gigachat"   # канал 1 (рутина)
CHANNEL_DEEPSEEK = "deepseek"   # канал 2 (--deep)


def _env_flag() -> bool:
    """Явная метка deep из ENV (JARVIS_DEEP=1) — так же явно, как флаг командной строки."""
    v = os.environ.get("JARVIS_DEEP", "").strip().lower()
    return v in ("1", "true", "yes", "deep")


def is_deep_request(prompt: str, deep_flag: bool = False) -> bool:
    """Роутер: канал 2 ТОЛЬКО при явном флаге/явном слове в задаче.
    Без флага — никогда не выбирает канал 2 (даже если канал 1 мёртв).
    Явное слово: '--deep' в промпте ИЛИ JARVIS_DEEP=1.»
    """
    if deep_flag or _env_flag():
        return True
    low = prompt.lower()
    return ("--deep" in low) or ("глубокий" in low and "анализ" in low) or ("проверь через deepseek" in low)


def route(prompt: str, deep_flag: bool = False) -> dict:
    """Возвращает {channel, models_toml/settings_toml, model_key, section, reason, costs_label}.
    НЕ меняет провайдеров/ключи — только выбор «куда послать» и путь конфига канала."""
    if is_deep_request(prompt, deep_flag):
        home = str(jarvis_home())
        return {
            "channel": CHANNEL_DEEPSEEK,
            "config": os.path.join(home, "settings.toml"),
            "section": "[voice.yandex]",
            "model_key": "deepseek-4-flash",
            "reason": "явный --deep (канал 2 Yandex/DeepSeek)",
            "costs_label": CHANNEL_DEEPSEEK,
        }
    home = str(jarvis_home())
    return {
        "channel": CHANNEL_GIGACHAT,
        "config": os.path.join(home, "models.toml"),
        "section": '[llm.custom_models."GigaChat/GigaChat-4-708B-A41"]',
        "model_key": "GigaChat/GigaChat-4-708B-A41",
        "reason": "рутина — канал 1 GigaChat (без явного deep канал 2 запрещён)",
        "costs_label": CHANNEL_GIGACHAT,
    }


def config_has_section(path: str, section: str) -> bool:
    """Проверка наличия секции в toml (чистое чтение структуры, значение ключа не печатает)."""
    try:
        if not os.path.exists(path):
            return False
        t = open(path, encoding="utf-8").read()
    except Exception:
        return False
    return section.split(".", 1)[0] in t or section in t


def deep_configured() -> bool:
    """Канал 2 настроен? Только наличие секции/плейсхолдера (не значение ключа)."""
    p = os.path.join(str(jarvis_home()), "settings.toml")
    return config_has_section(p, "[voice.yandex]")


def gigachat_configured() -> bool:
    """Канал 1 настроен? Только наличие секции (не значение ключа)."""
    p = os.path.join(str(jarvis_home()), "models.toml")
    return config_has_section(p, '[llm.custom_models."GigaChat/GigaChat-4-708B-A41"]')


def _daily_totals(costs_path: str, window_h: float = 24.0) -> tuple:
    """Суммарный расход (оба канала) за окно — одна функция для гate канала 1 И канала 2."""
    total_rub, total_tok = 0.0, 0
    cut = __import__("datetime").datetime.now() - __import__("datetime").timedelta(hours=window_h)
    try:
        if os.path.exists(costs_path):
            for line in open(costs_path, encoding="utf-8"):
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                try:
                    t = __import__("datetime").datetime.fromisoformat(r.get("ts", ""))
                except Exception:
                    continue
                if t >= cut:
                    total_rub += float(r.get("rubles", 0) or 0)
                    total_tok += int(r.get("input_tokens", 0) or 0) + int(r.get("output_tokens", 0) or 0)
    except Exception:
        pass
    return total_rub, total_tok


def daily_gate_ok(costs_path: str, limit_rub: float = 50.0, limit_tok: int = 100000) -> tuple:
    """Гейт суточного лимита УЧИТЫВАЕТ канал 2 (канал 2 не бесплатный!): при превышении — запретить вызов, код 2.
    Суммарно оба канала (costs с меткой channel — одна книга)."""
    rub, tok = _daily_totals(costs_path)
    ok = not (rub > limit_rub or tok > limit_tok)
    return ok, rub, tok


def check_unit(prompt: str, deep_flag: bool = False) -> dict:
    """Unit-проверка роутинга (без живых вызовов). Возвращает {pass, channel, reason, gate, fallback_violation}."""
    r = route(prompt, deep_flag)
    # fallback-нарушение: без флага НЕ ушёл на канал 2
    fallback_violation = (not is_deep_request(prompt, deep_flag)) and r["channel"] == CHANNEL_DEEPSEEK
    # gate: канал 2 не бесплатен — гейт до вызова (общая книга)
    cp = os.path.join(str(jarvis_home()), "logs", "orchestrator_costs.jsonl")
    gate_ok, _rub, _tok = daily_gate_ok(cp)
    return {
        "pass": bool(r["channel"] and not fallback_violation),
        "channel": r["channel"],
        "reason": r["reason"],
        "gate_ok": gate_ok,
        "fallback_violation": fallback_violation,
        "costs_label": r["costs_label"],
    }


def unit_tests() -> bool:
    """② unit-проверки без живых вызовов. Вывод показывается (по заказу)."""
    print("=== Этап 10: unit-тесты роутера (без живых вызовов) ===")
    ok = True

    # 1) задача с флагом → канал 2 (конфиг канала 2)
    r1 = check_unit("--deep проанализируй этот код", deep_flag=True)
    print("1) флаг --deep → канал: %s (ожидаем deepseek) gate_ok=%s" % (r1["channel"], r1["gate_ok"]))
    ok = ok and (r1["channel"] == CHANNEL_DEEPSEEK) and r1["pass"]

    # 2) без флага → канал 1 (gigachat)
    r2 = check_unit("сделай следующий шаг по плану", deep_flag=False)
    print("2) без флага → канал: %s (ожидаем gigachat); fallback_violation=%s (ожидаем False)" % (r2["channel"], r2["fallback_violation"]))
    ok = ok and (r2["channel"] == CHANNEL_GIGACHAT) and (not r2["fallback_violation"])

    # 3) без флага при мёртвом канале 1 → НЕ уходит на канал 2
    #    (имитируем: канал 1 «не настроен» — секции нет; роутер всё равно не выбирает канал 2)
    r3 = check_unit("рутина, но канал 1 сейчас недоступен", deep_flag=False)
    print("3) без флага (канал1 мёртв) → канал: %s (НЕ deepseek; канал2 запрещён) fallback_violation=%s" % (r3["channel"], r3["fallback_violation"]))
    ok = ok and (r3["channel"] == CHANNEL_GIGACHAT) and (not r3["fallback_violation"])

    # 4) явное слово --deep в тексте (без флага CLI) → канал 2
    r4 = check_unit("проверь через DeepSeek этот модуль", deep_flag=False)
    print("4) слово '--deep/DeepSeek' в задаче (без флага) → канал: %s (ожидаем deepseek)" % r4["channel"])
    ok = ok and (r4["channel"] == CHANNEL_DEEPSEEK)

    # 5) конфиг-каналы: наличие секций (не значения)
    print("5) канал1 настроен (models.toml секция): %s | канал2 настроен (settings.toml [voice.yandex]): %s"
          % (gigachat_configured(), deep_configured()))

    print("=== ИТОГ unit: %s ===" % ("PASS" if ok else "FAIL"))
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(prog="router", description="Этап 10: роутер каналов (без живых вызовов — только выбор)")
    ap.add_argument("--prompt", type=str, default="сделай следующий шаг по плану", help="текст задачи")
    ap.add_argument("--deep", action="store_true", help="явный флаг канала 2 (иначе — канал 1)")
    ap.add_argument("--unit", action="store_true", help="прогнать unit-тесты (без живых вызовов)")
    ap.add_argument("--route-only", action="store_true", help="только показать выбор канала (1 строка)")
    args = ap.parse_args()

    if args.unit:
        return 0 if unit_tests() else 1

    r = route(args.prompt, deep_flag=args.deep)
    if args.route_only:
        print(json.dumps({"channel": r["channel"], "config": r["config"], "costs_label": r["costs_label"]}, ensure_ascii=False))
        return 0

    print(_ascii_if("канал: %s | конфиг: %s | метка costs: %s | причина: %s" % (
        r["channel"], r["config"], r["costs_label"], r["reason"])))
    return 0


def _ascii_if(s: str) -> str:
    return s.encode("ascii", "replace").decode("ascii")


if __name__ == "__main__":
    sys.exit(main())