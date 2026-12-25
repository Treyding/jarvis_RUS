import os
import json
import time
import urllib.request
import urllib.error


def ask_deepseek(prompt: str, system: str | None = None, images: list[str] | None = None) -> str:
    """Вызов удалённого субагента DeepSeek (Yandex AI Studio) по HTTP.

    Читает параметры ТОЛЬКО из окружения (os.environ) при каждом вызове:
    YANDEX_API_KEY, YANDEX_FOLDER_ID, YANDEX_AI_BASE_URL, YANDEX_MODEL_URI.
    Без .env, без dotenv, без дефолтов на ключ — если переменной нет,
    KeyError (не при импорте, а в момент вызова).

    images: список base64 data URL (например "data:image/png;base64,...").
    Если задан — content собирается как список: текстовый блок + по одному
    image_url-блоку на каждый элемент. detail не передаётся.
    """
    BASE_URL = os.environ["YANDEX_AI_BASE_URL"]
    MODEL_URI = os.environ["YANDEX_MODEL_URI"]
    FOLDER_ID = os.environ["YANDEX_FOLDER_ID"]
    API_KEY = os.environ["YANDEX_API_KEY"]

    url = BASE_URL.rstrip("/") + "/chat/completions"
    messages = []
    if system:
        messages.append({"role": "system", "content": system})

    if images:
        content = [{"type": "text", "text": prompt}]
        for img in images:
            content.append({"type": "image_url", "image_url": {"url": img}})
        messages.append({"role": "user", "content": content})
    else:
        messages.append({"role": "user", "content": prompt})

    body = json.dumps({"model": MODEL_URI, "messages": messages}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Authorization", "Api-Key " + API_KEY)
    req.add_header("x-project", FOLDER_ID)
    req.add_header("Content-Type", "application/json")
    last_exc: Exception | None = None
    for _attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=900) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                try:
                    return data["choices"][0]["message"]["content"]
                except (KeyError, IndexError):
                    return json.dumps(data, ensure_ascii=False)
        except urllib.error.HTTPError as e:
            last_exc = e
            payload = e.read().decode("utf-8", errors="replace")
            if _attempt < 2 and _is_retryable_http(e.code, payload):
                time.sleep(1 << _attempt)
                continue
            raise RuntimeError(f"HTTP {e.code}: {payload}") from None
        except urllib.error.URLError as e:
            last_exc = e
            if _attempt < 2:
                time.sleep(1 << _attempt)
                continue
            raise RuntimeError(f"NET: {e.reason}") from None
    raise RuntimeError(f"unresolved: {last_exc}") from (last_exc if last_exc else None)