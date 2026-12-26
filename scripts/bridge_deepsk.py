# -*- coding: utf-8 -*-
"""Этап 10②: реальный клиент канала 2 (Yandex/DeepSeek) — обёртка, совместимая с orchestrator._deepseek.
Читает канал 2 из settings.toml через jarvis_paths (JARVIS_HOME, жёсткий путь последним).
Ключ НЕ печатается и НЕ вписывается в код — только чтение файла. Ошибка ключа/сети → текст наружу, не молча.
Живой вызов: один минимальный промпт (по заказу ③), больше ни одного вызова в сессии."""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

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
    try:
        body = json.dumps({
            "modelUri": "gpt://%s/%s" % ((cfg.get("folder_id") or ""), model),
            "messages": [{"role": "user", "content": (prompt[:120] if prompt else "hi")}],
            "generationOptions": {"maxTokens": 30, "temperature": 0.0},
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://gpt.api.cloud.yandex.net/gpt/latest/completions",
            data=body, method="POST",
            headers={"Content-Type": "application/json", "Authorization": "Api-Key " + key},
        )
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