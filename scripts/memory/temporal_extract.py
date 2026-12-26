import argparse
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
import init_temporal as _it
CANON_COLUMNS = _it.CANON_COLUMNS

SESSIONS_DIR = r"C:\Jarvis\home\.jarvis\sessions"
DB_PATH = r"C:\Jarvis\home\.jarvis\temporal.db"
LOG_PATH = r"C:\Jarvis\home\.jarvis\logs\temporal_extract.log"
N_CONTEXT = 40
TODAY = datetime.now().strftime("%Y-%m-%d")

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


def ascii_safe(s):
    out = []
    for c in s:
        if ord(c) < 128:
            out.append(c)
        else:
            out.append("?")
    return "".join(out)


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


def norm_text(s):
    """Нормализация для нечёткого сравнения: lower, только буквы/цифры/пробелы."""
    s = re.sub(r"[^\wа-яё ]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def fuzzy_dup(new_text, old_text, threshold=0.75):
    """True если new — переформулировка old (SequenceMatcher >= threshold)."""
    a, b = norm_text(new_text), norm_text(old_text)
    if not a or not b:
        return False
    if a == b:
        return True
    return SequenceMatcher(None, a, b).ratio() >= threshold


def session_date_from_name(path):
    """Дата сессии из имени файла session-YYYYMMDD-HHMMSS.json -> YYYY-MM-DD.
    Fallback: mtime файла. Последний fallback: TODAY."""
    name = Path(path).name
    m = re.match(r"session-(\d{4})(\d{2})(\d{2})-\d{6}", name)
    if m:
        return "%s-%s-%s" % (m.group(1), m.group(2), m.group(3))
    try:
        return datetime.fromtimestamp(Path(path).stat().st_mtime).strftime("%Y-%m-%d")
    except Exception:
        return TODAY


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


def _read_gigachat_key():
    try:
        t = open(r"C:\Jarvis\home\.jarvis\models.toml", "r", encoding="utf-8").read()
        m = re.search(r'\[llm\.custom_models\."GigaChat[^"]*"\][\s\S]*?api_key = "([^"]+)"', t)
        if m:
            return m.group(1)
    except Exception:
        pass
    return os.environ.get("JARVIS_API_KEY", "")



def call_gigachat(system, user, max_attempts=2, temperature=None, top_p=None):
    from agent.llm.openai_provider import OpenAIProvider
    from agent.core.message import Message, TextContent
    import asyncio

    api_key = _read_gigachat_key()
    if not api_key:
        raise RuntimeError("GigaChat api_key not found in models.toml / env")

    msgs = [Message(role="user", content=[TextContent(text=user)])]

    stream_kwargs = dict(
        model="GigaChat/GigaChat-4-708B-A41",
        system=system,
        messages=msgs,
        tools=[],
        max_tokens=2048,
    )
    if temperature is not None:
        stream_kwargs["temperature"] = temperature
    if top_p is not None:
        stream_kwargs["top_p"] = top_p

    def _make_provider():
        return OpenAIProvider(
            api_key=api_key,
            base_url="https://foundation-models.api.cloud.ru/v1",
            model="GigaChat/GigaChat-4-708B-A41",
            model_type="text",
        )

    async def _run():
        provider = _make_provider()
        collected = []
        old_thinking = provider.is_thinking_enabled()
        try:
            provider.set_thinking_enabled(False)
            log("GIGACHAT_ATTEMPT: attempt %d, messages %d" % (attempt, len(msgs)))
            events = provider.stream(**stream_kwargs)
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
        except TypeError as e:
            if "temperature" in str(e) and temperature is not None:
                log("TEMPERATURE NOT SUPPORTED, switching to top_p=0.01: %s" % ascii_safe(str(e))[:160])
                stream_kwargs.pop("temperature", None)
                if "top_p" not in stream_kwargs:
                    stream_kwargs["top_p"] = 0.01
                try:
                    result = asyncio.run(_run())
                    if not result:
                        raise RuntimeError("empty response from GigaChat")
                    return result
                except Exception as e2:
                    last_exc = e2
                    log("GIGACHAT_ATTEMPT %d FAIL(top_p): %s" % (attempt + 1, ascii_safe(str(e2))[:200]))
                    if attempt + 1 < max_attempts:
                        time.sleep(2)
                    continue
            last_exc = e
            log("GIGACHAT_ATTEMPT %d FAIL: %s" % (attempt + 1, ascii_safe(str(e))[:200]))
            if attempt + 1 < max_attempts:
                time.sleep(2)
            continue
        except Exception as e:
            last_exc = e
            log("GIGACHAT_ATTEMPT %d FAIL: %s" % (attempt + 1, ascii_safe(str(e))[:200]))
            if attempt + 1 < max_attempts:
                time.sleep(2)
            continue
    raise RuntimeError("GigaChat call failed after %d attempts: %s" % (max_attempts, ascii_safe(str(last_exc))[:200]))

def parse_facts(raw):
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return data
    except Exception:
        pass
    m = re.search(r"\[.*\]", raw, re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return None


def resolve_date(rel, today):
    """Резолвит относительную дату в ISO YYYY-MM-DD."""
    if not rel:
        return today
    rel = rel.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", rel):
        return rel
    low = rel.lower()
    if "вчера" in low or "yesterday" in low:
        return (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    m = re.search(r"(\d+)\s*(день|дня|дней|day|дн)", low)
    if m:
        return (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d")
    if "прошлой неделе" in low or "last week" in low:
        return (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=7)).strftime("%Y-%m-%d")
    if "месяц" in low:
        m = re.search(r"(\d+)", low)
        n = int(m.group(1)) if m else 1
        return (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=min(n * 30, 1000))).strftime("%Y-%m-%d")
    if "год" in low:
        m = re.search(r"(\d+)", low)
        n = int(m.group(1)) if m else 1
        return (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=min(n * 365, 5000))).strftime("%Y-%m-%d")
    return today


def is_valid_iso(d):
    return bool(re.match(r"^\d{4}-\d{2}-\d{2}$", d or ""))


def clamp_importance(v):
    try:
        f = float(v)
        if f < 0.0:
            return 0.0
        if f > 1.0:
            return 1.0
        return f
    except Exception:
        return 0.5


def normalize_content(c):
    return (c or "").strip().lower()


def build_prompt(context, ref_date=None, session_label=""):
    ref = ref_date or TODAY
    system = (
        "Ты — извлекатель темпоральных фактов из диалога. Дата этой сессии: %s. "
        "Верни JSON-массив фактов: [{\"subject\": \"...\", \"predicate\": \"...\", \"content\": \"...\", "
        "\"valid_from\": \"YYYY-MM-DD\", \"importance\": 0.5}].\n"
        "Правила: (а) subject — о ком/чём факт: 'user', 'router', 'project_trading', 'jarvis'; "
        "(б) predicate — суть: 'works_as', 'location', 'plan', 'state', 'preference', 'rule'; "
        "(в) content — формулировка естественным языком; "
        "(г) valid_from — когда стало правдой В РЕАЛЬНОСТИ (ISO), резолвить относительное время ОТ ДАТЫ ЭТОЙ СЕССИИ: "
        "'вчера' -> session_date-1, 'на прошлой неделе' -> session_date-7, 'два месяца назад' -> session_date-60; "
        "если не указано — session_date; (д) importance 0.0-1.0 (0.5 по умолчанию; 0.8+ для важных предпочтений/правил).\n"
        "ВАЖНО: если факт уже известен — повтори прежнюю формулировку ДОСЛОВНО, не перефразируй. "
        "Не переформулируй факты между прогонами; тот же смысл = те же слова.\n"
        "НЕ извлекай: мета-факты о процессе (что мы делали в сессии, размеры файлов, результаты тестов), "
        "пересказ диалога. Только факты о пользователе, проектах, решениях, предпочтениях, состояниях. "
        "Лучше пустой массив, чем мусор.\n"
        "Пример хорошего: {\"subject\": \"user\", \"predicate\": \"preference\", \"content\": \"не звать DeepSeek для рутины\", "
        "\"valid_from\": \"2026-12-25\", \"importance\": 0.8}. "
        "Пример плохого (НЕ извлекать): {\"subject\": \"jarvis\", \"predicate\": \"state\", \"content\": \"проверка памяти прошла\"}."
        % ref
    )
    user = "Последние сообщения диалога (role | text):\n"
    for role, text in context:
        user += "%s | %s\n" % (role, text)
    user += "\nВерни JSON-массив темпоральных фактов."
    return system, user


def _check_canon(db_path):
    con=sqlite3.connect(str(db_path)); live=[r[1] for r in con.execute("PRAGMA table_info(temporal_memories)")]; con.close()
    if live!=list(CANON_COLUMNS):
        raise SystemExit("CANON_MISMATCH: %s != %s" % (live,CANON_COLUMNS))
    return True

def _facts_core_lines(workdir=None):
    """5f: строки FACTS_CORE.md (слой конституции). Файла нет -> пустой список (не ломает дедуп)."""
    cands=[r"C:\Jarvis\home\.jarvis\FACTS_CORE.md"]
    if workdir: cands=[os.path.join(str(workdir),"FACTS_CORE.md")]+cands
    for c in cands:
        if os.path.isfile(c):
            try:
                return [ln.strip() for ln in open(c,encoding="utf-8").read().splitlines() if ln.strip() and not ln.strip().startswith("#")]
            except Exception:
                return []
    return []

def _facts_core_dup(content, core_lines):
    """Правка 5f: совпадение кандидата со строкой FACTS_CORE (fuzzy>=0.75) — ДУПЛИКАТ (правило уже подтверждено), НЕ конфликт -> skip."""
    if not content or not core_lines:
        return False
    for ln in core_lines:
        if fuzzy_dup(content, ln):
            return True
    return False

STOP_WORDS=set("в внутри и или к на не нет но о об по с со у это что как для при до от без за из а быть был быть есть или же ли бы вот ведь только только-только".split())
NEG_MARKERS=("не","нельзя","никогда","только")
def _significant_words(s):
    """значимые слова: не стоп-слова, не маркеры; нижний регистр, токены по не-буквам."""
    toks=re.split(r"[^\w]+", s.lower()); toks=[w for w in toks if w]
    return [w for w in toks if w not in STOP_WORDS and w not in NEG_MARKERS]

def _is_conflict_pair(a,b):
    """5f правка (2 пути). Путь 1 (ratio>=0.75): маркер отрицания ровно в одной строке пары => CONFLICT.
    Путь 2 (ТОЛЬКО для кандидатов против строк FACTS_CORE, low-ratio): ratio в [0.35,0.75) И маркер ровно в одной строке И >=2 общих значимых слова (стоп/маркеры не в счёт) => CONFLICT(low-ratio).
    Оба пути возвращают True; вызывающий пишет 'CONFLICT' (путь1) или 'CONFLICT(low-ratio)' (путь2) по тому же условию. Лучше ложный CONFLICT, чем молчаливый supersede конституции."""
    if not a or not b:
        return False
    _re=re.compile(r"\b(?:не|нельзя|никогда|только)\b"); ma=bool(_re.search(a)); mb=bool(_re.search(b))
    if ma==mb:
        return False  # маркер в обеих или ни в одной — не противоположный режим
    ratio=SequenceMatcher(None,a,b).ratio()
    if ratio>=0.75:
        return True  # путь 1 (без изменений)
    # путь 2: только против строк FACTS_CORE (вызывающий передаёт is_core=True для пары с канон-строкой)
    if 0.35<=ratio<0.75:
        sa=set(_significant_words(a)); sb=set(_significant_words(b))
        common=sa&sb
        if len(common)>=2:
            return True
    return False

def conflict_flag_value(a,b,is_core=False):
    """какой флаг писать: 'CONFLICT' (путь1), 'CONFLICT(low-ratio)' (путь2), '' если не конфликт."""
    if not a or not b:
        return ""
    _re=re.compile(r"\b(?:не|нельзя|никогда|только)\b"); ma=bool(_re.search(a)); mb=bool(_re.search(b))
    if ma==mb:
        return ""
    ratio=SequenceMatcher(None,a,b).ratio()
    if ratio>=0.75:
        return "CONFLICT"
    if is_core and 0.35<=ratio<0.75:
        sa=set(_significant_words(a)); sb=set(_significant_words(b))
        if len(sa&sb)>=2:
            return "CONFLICT(low-ratio)"
    return ""

def main(session_path=None, db_path=None):
    if db_path is None:
        db_path = r"C:\Jarvis\home\.jarvis	emporal.db"
    _check_canon(db_path)
    t0 = time.time()
    ascii_print("=== temporal_extract ===")
    session_file = find_session_file(session_path)
    if session_file is None:
        ascii_print("ERROR: no session file found")
        LOG.close()
        return
    ascii_print("session: %s" % session_file.name)

    ref_date = session_date_from_name(str(session_file))
    ascii_print("ref_date: %s" % ref_date)

    msgs = load_messages(session_file)
    if not msgs:
        ascii_print("ERROR: no messages extracted")
        LOG.close()
        return
    context = msgs[-N_CONTEXT:]
    ascii_print("context messages: %d" % len(context))

    system, user = build_prompt(context, ref_date=ref_date)
    log("PROMPT_SYSTEM: " + system)
    log("PROMPT_USER_LEN: %d" % len(user))

    try:
        raw = call_gigachat(system, user, temperature=0.0, top_p=None)
    except Exception as e:
        ascii_print("GIGACHAT FAIL: %s" % ascii_safe(str(e))[:200])
        LOG.close()
        return

    log("GIGACHAT_RAW: " + raw[:500])
    facts = parse_facts(raw)
    if facts is None:
        ascii_print("PARSE FAIL. Raw (first 300): %s" % ascii_safe(raw[:300]))
        LOG.close()
        return
    if not isinstance(facts, list):
        ascii_print("PARSE FAIL: not a list. Raw: %s" % ascii_safe(raw[:300]))
        LOG.close()
        return

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()

    inserted = 0
    superseded = 0
    skipped_dup = 0
    skipped_fuzzy = 0
    now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

    sess_name = str(session_file.name)
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        subject = (fact.get("subject") or "user").strip()
        predicate = (fact.get("predicate") or "state").strip()
        content = (fact.get("content") or "").strip()
        if not content:
            continue
        raw_date = fact.get("valid_from") or ""
        valid_from = resolve_date(raw_date, ref_date)
        if not is_valid_iso(valid_from):
            valid_from = ref_date
        fact_type = fact.get("fact_type", "state")
        fact_content = fact.get("content", "")
        imp_val = float(fact.get("importance", 0.5) or 0.5)
        sups_id = fact.get("supersedes_id")

        # ревью: fuzzy-scope — тот же subject, любой predicate/fact_type, valid_to IS NULL
        cur.execute(
            "SELECT id, predicate, content, source_session FROM temporal_memories WHERE subject=? AND valid_to IS NULL",
            (subject,),
        )
        existing = cur.fetchall()
        # ревью №1: в пределах ОДНОЙ сессии тот же (subject,predicate) — одна активная запись,
        # переформулировка не создаёт строку.
        same_session_active = [r for r in existing if (r[3] or "") == str(session_file.name)]

        norm_new = normalize_content(content)
        dup = False
        close_id = None
        for row_id, row_predicate, row_content, _sess in existing:
            if _sess == str(session_file.name):
                dup = True
                break
            if normalize_content(row_content) == norm_new or fuzzy_dup(content, row_content):
                dup = True
                log("SKIP fuzzy: candidate id=%d predicate(old)=%s new=%s ratio>=0.75" % (row_id, row_predicate or "-", predicate or "-"))
                break
            else:
                close_id = row_id
        if not dup and same_session_active:
            dup = True
            log("SKIP same-session-dedup subject=%s predicate=%s" % (subject, predicate))

        # 5f правка: кандидат совпадает со строкой FACTS_CORE (fuzzy>=0.75) -> ДУПЛИКАТ подтверждённого правила, skip (не конфликт, не supersede)
        core_lines=_facts_core_lines()
        if _facts_core_dup(content, core_lines):
            skipped_dup += 1
            log("SKIP dup_facts_core subject=%s predicate=%s content=%s (правило уже в конституции)" % (subject, predicate, content[:60]))
            continue

        # 5f: CONFLICT при противоречии конституции/активным фактам: ratio>=0.75 И маркер отрицания ровно в одной из пары
        conflict=False
        conflict_flag=None
        for row_id, row_predicate, row_content, _sess in existing:
            row_content=row_content or ""
            cf_val=conflict_flag_value(content, row_content, is_core=False)
            if cf_val:
                conflict=True
                conflict_flag=cf_val
                log("CONFLICT flag %s subject=%s predicate=%s candidate_vs id=%d (маркер отрицания ровно в одной строке)" % (cf_val, subject, predicate, row_id))
                break
        for ln in core_lines:
            cf_val=conflict_flag_value(content, ln, is_core=True)
            if cf_val:
                conflict=True
                conflict_flag=cf_val
                log("CONFLICT flag %s subject=%s predicate=%s candidate_vs FACTS_CORE строка (путь 2 low-ratio: маркер ровно в одной, >=2 общих значимых слова)" % (cf_val, subject, predicate))
                break

        if close_id is not None and not conflict:
            cur.execute(
                "UPDATE temporal_memories SET valid_to=? WHERE id=?",
                (valid_from, close_id),
            )
            superseded += 1
            sups_id = close_id  # новая запись вытеснила старую: supersedes_id = id старой
            log("SUPERSEDE old id=%d valid_to=%s; new supersedes_id=%d" % (close_id, valid_from, sups_id))
        elif conflict:
            sups_id = None  # противоречие конституции: НЕ молча supersede; пометка CONFLICT ждёт решения пользователя (5f)

        conflict_flag = conflict_flag if conflict else None
        ctx_frag = (fact_content[:160] if fact_content else "")  # 6a: контекст-фрагмент окружения решения (не голый факт)
        cur.execute(
            "INSERT INTO temporal_memories (subject, predicate, fact_type, content, valid_from, valid_to, importance, supersedes_id, source_session, conflict_flag, context) "
            "VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)",
            (subject, predicate, fact_type, fact_content, valid_from, imp_val, sups_id, sess_name, conflict_flag, ctx_frag),
        )
        inserted += 1
        log("INSERT subject=%s predicate=%s valid_from=%s fact_type=%s importance=%.2f supersedes=%s" % (subject, predicate, valid_from, fact_type, imp_val, sups_id or "-"))

    conn.commit()
    cur.execute("SELECT COUNT(*) FROM temporal_memories")
    db_rows = cur.fetchone()[0]
    conn.close()

    ascii_print("facts extracted: %d" % len(facts))
    ascii_print("inserted: %d" % inserted)
    ascii_print("superseded: %d" % superseded)
    ascii_print("skipped (dup): %d" % (skipped_dup + skipped_fuzzy))
    ascii_print("skipped_dup_exact: %d" % skipped_dup)
    ascii_print("skipped_dup_fuzzy: %d" % skipped_fuzzy)
    ascii_print("db rows: %d" % db_rows)
    ascii_print("elapsed sec: %.1f" % (time.time() - t0))
    LOG.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract temporal facts from a session into temporal.db")
    parser.add_argument("--session", default=None, help="path to a specific session JSON (default: latest by mtime)")
    parser.add_argument("--db", default=r"C:\Jarvis\home\.jarvis	emporal.db", help="path to temporal.db (default: production)")
    args = parser.parse_args()
    main(session_path=args.session, db_path=args.db)