import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

SESSIONS_DIR = r"C:\Jarvis\home\.jarvis\sessions"
MEMORY_MD = r"C:\Jarvis\home\.jarvis\MEMORY.md"
SESSION_MEMORY_MD = r"C:\Jarvis\home\.jarvis\SESSION_MEMORY.md"
FACTS_SESSION_MD = r"C:\Jarvis\home\.jarvis\workspace\FACTS_SESSION.md"
FACTS_PENDING_MD = r"C:\Jarvis\home\.jarvis\workspace\FACTS_PENDING.md"
LOG_PATH = r"C:\Jarvis\home\.jarvis\logs\consolidate.log"
N_CONTEXT = 40

LOG = open(LOG_PATH, "w", encoding="utf-8")

def log(msg):
    try:
        LOG.write(msg + "\n")
    except Exception:
        pass

def clean_surrogates(text):
    out = []
    for c in text:
        o = ord(c)
        if 0xD800 <= o <= 0xDFFF:
            out.append("\ufffd")
        else:
            out.append(c)
    return "".join(out)

def ascii_print(msg):
    try:
        print(msg)
    except Exception:
        print(repr(msg))

def extract_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, dict) and b.get("type") in ("text", None):
                t = b.get("text", "")
                if isinstance(t, str):
                    parts.append(t)
        return " ".join(parts)
    return ""

def find_session_file(session_path=None):
    if session_path:
        p = Path(session_path)
        if not p.exists():
            raise FileNotFoundError("session not found: %s" % session_path)
        if p.stat().st_size == 0:
            raise ValueError("session file is zero-byte: %s" % session_path)
        return p
    files = sorted(Path(SESSIONS_DIR).glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    for f in files:
        try:
            if f.stat().st_size == 0:
                log("SKIP zero_byte %s" % f.name)
                continue
        except Exception:
            continue
        return f
    return None

def load_messages(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        d = json.load(fh)
    msgs = d.get("messages") or []
    out = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = m.get("role", "?")
        text = extract_text(m.get("content", ""))
        if not isinstance(text, str) or not text.strip():
            continue
        out.append((role, clean_surrogates(text)))
    return out

def build_prompt(context):
    system = (
        "Ты — извлекатель фактов из диалога. Верни 3-7 фактов в формате JSON-массива: "
        "[{\"fact\": \"...\", \"stable\": true/false, \"category\": \"preference|decision|status|rule\"}]. "
        "stable=true — долгосрочный факт (предпочтение пользователя, правило, решение по проекту, статус долгосрочной задачи). "
        "stable=false — контекстный (статус временной задачи, что делали в этой сессии). "
        "Только факты, не пересказ диалога. Не выдумывай. Если фактов нет — верни [].\n\n"
        "ЖЁСТКИЕ ЗАПРЕТЫ (обязательно):\n"
        "1. НЕ извлекай факты о самом процессе этой сессии: что мы делали (проверка памяти, запуск скрипта, размер файла/БД, "
        "результат теста, «X работает», «X прошёл успешно»). Это мусор, а не факты.\n"
        "2. НЕ извлекай переформулировки того, что уже записано в MEMORY.md (например, «правило memory_search зафиксировано»). "
        "Если факт уже есть в MEMORY.md — не добавляй, обновляй только если смысл изменился.\n"
        "3. НЕ извлекай мета-описания («последние строки MEMORY.md содержат...», «PLAN_MEMORY.md читается»).\n\n"
        "ХОРОШИЕ факты (примеры): «пользователь не хочет звать DeepSeek для рутины», "
        "«проект trading-team в планах», «MEMORY.md лимит 20 строк», "
        "«пользователь общается только на русском», «не закрывать папки, открытые пользователем».\n"
        "ПЛОХИЕ факты (примеры, НЕ возвращать): «проверка памяти прошла успешно», "
        "«размер БД 9.3 МБ», «GigaChat извлёк 6 фактов», «consolidate_facts.py запущен».\n\n"
        "Если подходящих фактов нет — верни []. Лучше пустой массив, чем мусор."
    )
    user = "Последние сообщения диалога (role | text):\n"
    for role, text in context:
        user += "%s | %s\n" % (role, text)
    user += "\nВерни JSON-массив фактов."
    return system, user

def _read_gigachat_key():
    """Прочитать api_key GigaChat из models.toml (не печатать)."""
    try:
        t = open(r"C:\Jarvis\home\.jarvis\models.toml", "r", encoding="utf-8").read()
        m = re.search(r'\[llm\.custom_models\."GigaChat[^"]*"\][\s\S]*?api_key = "([^"]+)"', t)
        if m:
            return m.group(1)
    except Exception:
        pass
    return os.environ.get("JARVIS_API_KEY", "")

def call_gigachat(system, user, max_attempts=2):
    """Вызов GigaChat через существующий openai_provider (как Jarvis зовёт GigaChat).

    Использует Message/TextContent (как profile_refiner._call_llm), собирает
    text-события из stream(). Ключевые параметры читаются из models.toml
    (без печати секретов)."""
    from agent.llm.openai_provider import OpenAIProvider
    from agent.core.message import Message, TextContent
    import asyncio

    api_key = _read_gigachat_key()
    if not api_key:
        raise RuntimeError("GigaChat api_key not found in models.toml / env")

    provider = OpenAIProvider(
        api_key=api_key,
        base_url="https://foundation-models.api.cloud.ru/v1",
        model="GigaChat/GigaChat-4-708B-A41",
        model_type="text",
    )

    msgs = [Message(role="user", content=[TextContent(text=user)])]

    async def _run():
        collected = []
        old_thinking = provider.is_thinking_enabled()
        try:
            provider.set_thinking_enabled(False)
            events = provider.stream(
                model="GigaChat/GigaChat-4-708B-A41",
                system=system,
                messages=msgs,
                tools=[],
                max_tokens=2048,
                temperature=0.2,
            )
            async for ev in events:
                text = getattr(ev, "text", "")
                if text:
                    collected.append(text)
        finally:
            provider.set_thinking_enabled(old_thinking)
        return "".join(collected)

    last_exc = None
    for attempt in range(max_attempts):
        try:
            result = asyncio.run(_run())
            if not result:
                raise RuntimeError("empty response from GigaChat")
            return result
        except Exception as e:
            last_exc = e
            log("GIGACHAT_ATTEMPT %d FAIL: %s" % (attempt + 1, ascii_safe(str(e))[:200]))
            if attempt + 1 < max_attempts:
                time.sleep(2)
    raise RuntimeError("GigaChat call failed after %d attempts: %s" % (max_attempts, ascii_safe(str(last_exc))[:200]))

def parse_facts(raw):
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return data
    except Exception:
        pass
    # попробуем найти JSON в тексте
    m = re.search(r"\[.*\]", raw, re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return None

def load_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return [l.rstrip("\n") for l in f.readlines()]

def save_lines(path, lines):
    with open(path, "w", encoding="utf-8") as f:
        for l in lines:
            f.write(l + "\n")

def fact_matches(line, fact):
    low = fact.lower()
    words = [w for w in re.split(r"\W+", low) if len(w) > 3]
    if not words:
        return False
    line_low = line.lower()
    hits = sum(1 for w in words if w in line_low)
    return hits >= max(1, len(words) - 1)

def dedupe_stable(facts, memory_lines):
    new_lines = list(memory_lines)
    added = []
    for fact in facts:
        ftext = fact.get("fact", "").strip()
        if not ftext:
            continue
        matched = False
        for i, line in enumerate(new_lines):
            if fact_matches(line, ftext):
                new_lines[i] = "- " + ftext
                added.append(("updated", ftext))
                matched = True
                break
        if not matched:
            new_lines.append("- " + ftext)
            added.append(("added", ftext))
    return new_lines, added

def dedupe_context(facts, session_lines):
    new_lines = list(session_lines)
    added = []
    for fact in facts:
        ftext = fact.get("fact", "").strip()
        if not ftext:
            continue
        matched = False
        for i, line in enumerate(new_lines):
            if fact_matches(line, ftext):
                new_lines[i] = "- " + ftext
                added.append(("updated", ftext))
                matched = True
                break
        if not matched:
            new_lines.append("- " + ftext)
            added.append(("added", ftext))
    return new_lines, added

def ascii_safe(s):
    out = []
    for c in s:
        if ord(c) < 128:
            out.append(c)
        else:
            out.append("?")
    return "".join(out)

def main(session_path=None):
    t0 = time.time()
    ascii_print("=== consolidate_facts ===")
    latest = find_session_file(session_path)
    if latest is None:
        ascii_print("ERROR: no session file found")
        LOG.close()
        return
    ascii_print("session: %s" % latest.name)

    msgs = load_messages(latest)
    if not msgs:
        ascii_print("ERROR: no messages extracted")
        LOG.close()
        return
    context = msgs[-N_CONTEXT:]
    ascii_print("context messages: %d" % len(context))

    system, user = build_prompt(context)
    log("PROMPT_SYSTEM: " + system)
    log("PROMPT_USER_LEN: %d" % len(user))

    try:
        raw = call_gigachat(system, user)
    except Exception as e:
        ascii_print("GIGACHAT FAIL: %s" % ascii_safe(str(e))[:200])
        LOG.close()
        return

    log("GIGACHAT_RAW: " + raw[:500])
    facts = parse_facts(raw)
    if facts is None:
        ascii_print("PARSE FAIL. Raw (first 200): %s" % ascii_safe(raw[:200]))
        LOG.close()
        return

    if not isinstance(facts, list):
        ascii_print("PARSE FAIL: not a list. Raw: %s" % ascii_safe(raw[:200]))
        LOG.close()
        return

    stable_facts = [f for f in facts if isinstance(f, dict) and f.get("stable") is True]
    context_facts = [f for f in facts if isinstance(f, dict) and f.get("stable") is False]
    ascii_print("facts total: %d" % len(facts))
    ascii_print("stable: %d" % len(stable_facts))
    ascii_print("context: %d" % len(context_facts))

    # backup MEMORY.md
    if os.path.exists(MEMORY_MD):
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        bak = r"C:\Jarvis\home\.jarvis\MEMORY.md.bak-%s" % ts
        shutil.copy2(MEMORY_MD, bak)
        ascii_print("backup: %s" % os.path.basename(bak))

    memory_lines = load_lines(MEMORY_MD)
    session_lines = load_lines(SESSION_MEMORY_MD) if os.path.exists(SESSION_MEMORY_MD) else load_lines(FACTS_SESSION_MD)

    # stable -> MEMORY.md
    if stable_facts:
        new_memory, stable_added = dedupe_stable(stable_facts, memory_lines)
        if len(new_memory) > 20:
            ascii_print("WARNING: MEMORY.md would exceed 20 lines (%d). Writing candidates to FACTS_PENDING.md" % len(new_memory))
            pending = ["# FACTS_PENDING — кандидаты, не влезли в MEMORY.md (лимит 20 строк)", ""]
            for f in stable_facts:
                pending.append("- " + f.get("fact", "").strip())
            save_lines(FACTS_PENDING_MD, pending)
            ascii_print("MEMORY.md lines: %d (NOT modified)" % len(memory_lines))
        else:
            save_lines(MEMORY_MD, new_memory)
            ascii_print("MEMORY.md lines: %d" % len(new_memory))
            for act, f in stable_added:
                log("MEMORY %s: %s" % (act, f))
    else:
        ascii_print("MEMORY.md lines: %d (no stable facts)" % len(memory_lines))

    # context -> SESSION_MEMORY.md or FACTS_SESSION.md
    if context_facts:
        target = SESSION_MEMORY_MD if os.path.exists(SESSION_MEMORY_MD) else FACTS_SESSION_MD
        new_session, ctx_added = dedupe_context(context_facts, session_lines)
        save_lines(target, new_session)
        ascii_print("context facts -> %s" % os.path.basename(target))
        for act, f in ctx_added:
            log("SESSION %s: %s" % (act, f))

    ascii_print("elapsed sec: %.1f" % (time.time() - t0))
    LOG.close()

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Consolidate facts from a session into MEMORY.md / FACTS_SESSION.md")
    parser.add_argument("--session", default=None, help="path to a specific session JSON (default: latest by mtime)")
    args = parser.parse_args()
    main(session_path=args.session)