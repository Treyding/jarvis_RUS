# -*- coding: utf-8 -*-
"""Этап 10② (прод.): реальный клиент канала 2 (Yandex/DeepSeek) — обёртка, совместимая с orchestrator._deepseek.
Хост исправлен (заказ: починить URL): gpt.api.cloud.yandex.net не существует (DNS 11001) →
ОДИН вариант (не оба) — запасной РОДНОЙ Yandex:
https://llm.api.cloud.yandex.net/foundationModels/v1/completion (modelUri "gpt://<folder_id>/<model>",
x-folder-id header, Authorization Api-Key). OpenAI-совместимый /v1 отдавал 400 "Failed to get model"
на нашу modelUri-форму — родной endpoint единственный оставшийся.
Ключ НЕ печатается и НЕ вписывается в код — только чтение settings.toml через jarvis_paths (JARVIS_HOME).
② имя модели: settings.toml [voice.yandex] model — доверенное значение из файла (пользователь вписал вручную;
старое "deepseek-4-flash" отключено 15.11.2026 по документации AI Studio); суффикс версии НЕ выдумываем.
B1: usage парсится из тела ответа (inputTextTokens/outputTextTokens), возвращается {text, input_tokens, output_tokens, channel}.
B2: системное сообщение «Отвечай по-русски» (без него модель отвечала по-китайски — норма DeepSeek).
Ошибка ключа/сети → текст наружу, не молча. Живой вызов — один минимальный (maxTokens 30)."""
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


def ask_deepseek(prompt: str, **kwargs) -> dict:
    """Совместимая обёртка (заменяет заглушку 9b). Живой вызов — один минимальный.
    B1: парсит usage из тела ответа Яндекса (inputTextTokens/outputTextTokens) и возвращает
        {text, input_tokens, output_tokens, channel:"deepseek"} — реальные токены, не тестовые.
    B2: системное сообщение «Отвечай по-русски» (без него модель отвечала по-китайски — норма DeepSeek).
    Ключ не печатается; ошибка ключа/сети → текст наружу, не молча. При ошибке usage=0 (не выдумываем)."""
    cfg = _deepseek_config()
    key = cfg.get("api_key") or ""
    if not key or key.startswith("<ВСТАВЬ") or key.startswith("sk-***") or len(key) < 8:
        return {"text": ("deepseek error: ключ Yandex не настроен (settings.toml [voice.yandex] api_key пуст/плейсхолдер)"
                        " — канал 2 не вызывать"),
                "input_tokens": 0, "output_tokens": 0, "channel": "deepseek"}
    model = cfg.get("model") or "deepseek-4-flash"
    # ② имя не выдумано: конфиг даёт голый id. Карточка AI Studio «Использовать» даёт готовый URI
    # «gpt://<folder_id>/<model>/<версия>» (не «latest»). Без карточки НЕ выдумываем суффикс:
    # «gpt://<folder>/<model>» как есть (родной endpoint принимает modelUri c folder).
    folder = cfg.get("folder_id") or ""
    model_uri = model if "/" in model else ("gpt://%s/%s" % (folder, model))
    # «доверять значению в файле»: model из settings.toml (сейчас "deepseek-v4.1-flash", вписан вручную;
    # старое отключено 15.11.2026) — доверенное значение, конфиг НЕ правим, НЕ сверяем. ОДИН хост (родной llm.api), не оба.
    messages = [{"role": "system", "content": "Отвечай ТОЛЬКО по-русски, любой другой язык запрещён."},  # B2 жёстче
                {"role": "user", "content": (prompt[:120] if prompt else "hi")}]
    body = json.dumps({
        "modelUri": model_uri,
        "messages": messages,
        "generationOptions": {"maxTokens": 30, "temperature": 0.0},
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://llm.api.cloud.yandex.net/foundationModels/v1/completion",
        data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": "Api-Key " + key,  # секрет только в заголовке, не печатается
                 "x-folder-id": folder},
    )
    out = {"text": "", "input_tokens": 0, "output_tokens": 0, "channel": "deepseek"}
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            resp = json.loads(r.read().decode("utf-8"))
        try:  # B1: реальные usage из тела ответа (completionTokens, НЕ outputTextTokens — его нет в v1)
            out["input_tokens"] = int(resp["result"]["usage"]["inputTextTokens"])
            out["output_tokens"] = int(resp["result"]["usage"]["completionTokens"])
        except Exception:
            out["_usage_note"] = "usage не вернулся из обёртки (не выдумываем)"
        out["text"] = resp["result"]["alternatives"][0]["message"]["text"] or "(пустой ответ канала 2)"
    except urllib.error.HTTPError as e:
        out["text"] = "deepseek error %d: %s" % (e.code, e.read().decode("utf-8", "replace")[:200])
    except Exception as e:
        out["text"] = "deepseek error: сеть/ключ: %r" % e
    return out


if __name__ == "__main__":
    import time
    cfg = _deepseek_config()
    print("channel2 config path:", cfg["path"])
    print("api_key present:", bool(cfg.get("api_key") and not cfg["api_key"].startswith("<ВСТАВЬ")))
    print("folder_id present:", bool(cfg.get("folder_id")))
    print("model:", cfg.get("model"))
    t0 = time.perf_counter()
    r = ask_deepseek("Привет, одно слово: ок?")
    print("elapsed: %.1f s" % (time.perf_counter() - t0))
    print("ответ (первые 3 строки):")
    print("\n".join(r["text"].splitlines()[:3]))
    print("usage real: in=%d out=%d channel=%s" % (r["input_tokens"], r["output_tokens"], r["channel"]))