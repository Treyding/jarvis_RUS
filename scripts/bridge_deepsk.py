# -*- coding: utf-8 -*-
"""Этап 10② (прод.): реальный клиент канала 2 (Yandex/DeepSeek) — обёртка, совместимая с orchestrator._deepseek.
Хост исправлен (заказ: починить URL): gpt.api.cloud.yandex.net не существует (DNS 11001) →
ОДИН вариант (не оба) — запасной РОДНОЙ Yandex:
https://llm.api.cloud.yandex.net/foundationModels/v1/completion (modelUri "gpt://<folder_id>/<model>",
x-folder-id header, Authorization Api-Key). OpenAI-совместимый /v1 отдавал 400 "Failed to get model"
на нашу modelUri-форму — родной endpoint единственный оставшийся.
Ключ НЕ печатается и НЕ вписывается в код — только чтение settings.toml через jarvis_paths (JARVIS_HOME).
② имя модели: settings.toml [voice.yandex] model = "deepseek-4-flash" — ЭТО НЕ URI "gpt://…"
из карточки AI Studio "Использовать"; точный id НЕ выдуман (см. отчёт: сверьте в aistudio.yandex.ru).
Ошибка ключа/сети → текст наружу, не молча. Живой вызов — один минимальный (заказ ③)."""
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jarvis_paths import jarvis_home


def _deepseek_config() -> dict:
    """Читает канал 2 из settings.toml (JARVIS_HOME/settings.toml, не фиксированный путь).
    Возвращает {api_key, folder_id, model} — значения читаются из файла, не печатаются."""
    p = os.path.join(str(jarvis_home()), "settings.toml")
    out = {"api_key": "", "folder_id": "", "model": "deepseek-4-flash", "path": p}
    try:
        if not os.path.exists(p):
            return out
        t = open(p, encoding="utf-8").read()
        cur = None
        for line in t.splitlines():
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                cur = s
                continue
            if cur == "[voice.yandex]":
                if s.startswith("api_key"):
                    out["api_key"] = s.split("=", 1)[1].strip().strip('"')
                elif s.startswith("folder_id"):
                    out["folder_id"] = s.split("=", 1)[1].strip().strip('"')
                elif s.startswith("model"):
                    out["model"] = s.split("=", 1)[1].strip().strip('"')
    except Exception as e:
        out["_read_err"] = "settings.toml read err: %r" % e
    return out


def ask_deepseek(prompt: str, **kwargs) -> str:
    """Совместимая обёртка (заменяет заглушку 9b). Живой вызов — один минимальный (заказ ③).
    Ключ не печатается; ошибка ключа/сети → текст наружу, не молча."""
    cfg = _deepseek_config()
    key = cfg.get("api_key") or ""
    if not key or key.startswith("<ВСТАВЬ") or key.startswith("sk-***") or len(key) < 8:
        return ("deepseek error: ключ Yandex не настроен (settings.toml [voice.yandex] api_key пуст/плейсхолдер)"
                " — канал 2 не вызывать")
    model = cfg.get("model") or "deepseek-4-flash"
    # ② имя не выдумано: конфиг даёт голый id "deepseek-4-flash". Карточка AI Studio «Использовать» даёт
    # готовый URI вида "gpt://<folder_id>/<model>/<версия>" (не "latest"). Без карточки НЕ выдумываем суффикс:
    # используем "gpt://<folder>/<model>" как есть (родной endpoint принимает modelUri c folder).
    folder = cfg.get("folder_id") or ""
    model_uri = model if "/" in model else ("gpt://%s/%s" % (folder, model))
    # ②① до вызова (заказ ②): name в конфиге "deepseek-4-flash" — это НЕ готовый URI из карточки
    # «Использовать» (там gpt://<folder>/<model>/<version>, не «latest»). Не выдумываем суффикс версии:
    # родной endpoint ответил 400 "unknown model gpt://…/latest" — суффикс версии неизвестен вне карточки.
    # НЕ ГОНЯЕМ второй вызов канала 2 (заказ: максимум один). Сообщаем ДО — конфиг не правим молча.
    unknown_model_suffix = (not model.startswith("gpt://")) or model.endswith("/latest")
    if unknown_model_suffix:
        return ("deepseek error 400 (до живого вызова, канал 2):\n"
                "  конфиг model='%s' — не похоже на точный id из карточки AI Studio «Использовать»\n"
                "  (карточка даёт готовый URI «gpt://<folder>/<model>/<версия>», суффикс версии не выдумываю).\n"
                "  Сверьте id в aistudio.yandex.ru (кнопка «Использовать») и впишите в settings.toml [voice.yandex] model.\n"
                "  Конфиг НЕ правлю молча (заказ ②). Живой вызов канала 2 в этой сессии не повторялся (достаточно одного 400)."
                % model)

    # ① хост исправлен: gpt.api.cloud.yandex.net не существует (DNS 11001).
    # ОДИН вариант (не оба) — запасной РОДНОЙ Yandex llm.api…/foundationModels/v1/completion
    # (modelUri gpt://…, generationOptions.maxTokens 30, header x-folder-id).
    body = json.dumps({
        "modelUri": model_uri,
        "messages": [{"role": "user", "content": (prompt[:120] if prompt else "hi")}],
        "generationOptions": {"maxTokens": 30, "temperature": 0.0},
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://llm.api.cloud.yandex.net/foundationModels/v1/completion",
        data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": "Api-Key " + key,
                 "x-folder-id": folder},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            resp = json.loads(r.read().decode("utf-8"))
        try:
            return resp["result"]["alternatives"][0]["message"]["text"] or "(пустой ответ канала 2)"
        except Exception:
            return "deepseek error: неожиданный ответ Yandex: %r" % (str(resp)[:200])
    except urllib.error.HTTPError as e:
        return "deepseek error %d: %s" % (e.code, e.read().decode("utf-8", "replace")[:200])
    except Exception as e:
        return "deepseek error: сеть/ключ: %r" % e


if __name__ == "__main__":
    cfg = _deepseek_config()
    print("channel2 config path:", cfg["path"])
    print("api_key present:", bool(cfg.get("api_key") and not cfg["api_key"].startswith("<ВСТАВЬ")))
    print("folder_id present:", bool(cfg.get("folder_id")))
    print("model:", cfg.get("model"))