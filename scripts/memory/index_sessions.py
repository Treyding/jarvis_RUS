import json
import os
import re
import sqlite3
import time
from pathlib import Path

SESSIONS_DIR = r"C:\Jarvis\home\.jarvis\sessions"
DB_PATH = r"C:\Jarvis\home\.jarvis\memory_index.db"
LOG_PATH = r"C:\Jarvis\home\.jarvis\logs\index.log"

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

def main():
    t0 = time.time()
    db = sqlite3.connect(DB_PATH)
    cur = db.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT, ts REAL, text TEXT)")
    cur.execute("CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(text, tokenize='unicode61')")
    cur.execute("CREATE TABLE IF NOT EXISTS indexed_sessions(session_id TEXT PRIMARY KEY, mtime REAL, msg_count INTEGER, indexed_at REAL)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id)")
    db.commit()

    files = sorted(Path(SESSIONS_DIR).glob("*.json"))
    total = len(files)
    indexed = 0
    skipped = 0
    failed = 0
    messages_in_db = 0

    for f in files:
        session_id = f.stem
        try:
            mtime = f.stat().st_mtime
        except Exception:
            mtime = 0.0
        try:
            prev = cur.execute("SELECT mtime FROM indexed_sessions WHERE session_id=?", (session_id,)).fetchone()
            if prev is not None and prev[0] is not None and mtime <= prev[0]:
                skipped += 1
                continue
        except Exception:
            pass

        try:
            with open(f, "r", encoding="utf-8", errors="replace") as fh:
                d = json.load(fh)
        except Exception as e:
            failed += 1
            log("SKIP json_fail %s %s" % (session_id, ascii_safe(str(e))))
            continue

        if not isinstance(d, dict):
            failed += 1
            log("SKIP not_dict %s" % session_id)
            continue

        msgs = d.get("messages")
        if not isinstance(msgs, list) or not msgs:
            failed += 1
            log("SKIP no_messages %s" % session_id)
            continue

        meta = d.get("meta")
        created_at = None
        if isinstance(meta, dict):
            created_at = meta.get("created_at")

        rows = []
        for i, m in enumerate(msgs):
            if not isinstance(m, dict):
                continue
            role = m.get("role", "?")
            content = m.get("content", "")
            text = extract_text(content)
            if not isinstance(text, str) or not text.strip():
                continue
            text = clean_surrogates(text)
            ts = m.get("ts")
            if ts is None:
                ts = m.get("timestamp")
            if ts is None and created_at is not None:
                try:
                    ts = float(created_at) + i * 0.001
                except Exception:
                    ts = None
            if ts is None:
                ts = mtime + i * 0.001
            try:
                ts = float(ts)
            except Exception:
                ts = mtime + i * 0.001
            rows.append((session_id, str(role), ts, text))

        if not rows:
            failed += 1
            log("SKIP empty_extract %s" % session_id)
            continue

        try:
            cur.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
            db.commit()
            for batch_start in range(0, len(rows), 100):
                batch = rows[batch_start:batch_start + 100]
                cur.executemany("INSERT INTO messages(session_id, role, ts, text) VALUES(?,?,?,?)", batch)
                ids = cur.lastrowid
                db.commit()
            ids_list = [r[0] for r in cur.execute("SELECT id FROM messages WHERE session_id=?", (session_id,))]
            fts_rows = [(i, clean_surrogates(t)) for (i, t) in zip(ids_list, [r[3] for r in rows])]
            cur.executemany("INSERT INTO messages_fts(rowid, text) VALUES(?,?)", fts_rows)
            db.commit()
            cur.execute("INSERT OR REPLACE INTO indexed_sessions(session_id, mtime, msg_count, indexed_at) VALUES(?,?,?,?)",
                        (session_id, mtime, len(rows), time.time()))
            db.commit()
            indexed += 1
            messages_in_db += len(rows)
            log("INDEXED %s msgs=%d" % (session_id, len(rows)))
        except Exception as e:
            failed += 1
            log("SKIP db_fail %s %s" % (session_id, ascii_safe(str(e))))
            continue

    messages_in_db = cur.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    db_size = os.path.getsize(DB_PATH) / 1024.0
    LOG.flush()

    ascii_print("sessions total: %d" % total)
    ascii_print("indexed: %d" % indexed)
    ascii_print("skipped: %d" % skipped)
    ascii_print("failed: %d" % failed)
    ascii_print("messages in db: %d" % messages_in_db)
    ascii_print("db size KB: %.1f" % db_size)
    ascii_print("elapsed sec: %.1f" % (time.time() - t0))
    LOG.close()
    db.close()

def ascii_safe(s):
    out = []
    for c in s:
        if ord(c) < 128:
            out.append(c)
        else:
            out.append("?")
    return "".join(out)

if __name__ == "__main__":
    main()