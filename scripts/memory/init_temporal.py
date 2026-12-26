import sqlite3
from pathlib import Path

DB_PATH = r"C:\Jarvis\home\.jarvis	emporal.db"
SCHEMA_SQL = r"C:\Jarvis\home\.jarvis	emporal.db.schema.sql"

# КАНОН В ОДНОМ МЕСТЕ (5e): единственный источник имён колонок — живой продакшн-эталон (11).
# temporal_extract.py / temporal_retrieve.py импортируют CANON_COLUMNS отсюда; PRAGMA сверяется с ним.
# 6a context/6b access_count/last_accessed — экстеншн-колонки (в конце канона, не ядро; 6c ttl_days НЕ колонка — правило sweep).
CANON_COLUMNS = ["id","subject","predicate","fact_type","content","valid_from","valid_to","importance","supersedes_id","source_session","conflict_flag","context","access_count","last_accessed"]

def create_canon_schema(con):
    cur=con.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS temporal_memories (id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT, predicate TEXT, fact_type TEXT, content TEXT, valid_from TEXT, valid_to TEXT, importance REAL DEFAULT 0.5, supersedes_id INTEGER, source_session TEXT, conflict_flag TEXT, context TEXT, access_count INTEGER DEFAULT 0, last_accessed TEXT, UNIQUE(subject, predicate, content))")
    for idx in ("CREATE INDEX IF NOT EXISTS idx_temporal_valid ON temporal_memories(valid_to)",
                "CREATE INDEX IF NOT EXISTS idx_temporal_session ON temporal_memories(source_session)",
                "CREATE INDEX IF NOT EXISTS idx_temporal_sub_pred ON temporal_memories(subject, predicate)"):
        cur.execute(idx)
    con.commit()

def migrate_columns(con):
    cur=con.cursor()
    have={r[1] for r in cur.execute("PRAGMA table_info(temporal_memories)")}
    # 6a/6b: экстеншн-колонки — context/last_accessed TEXT, access_count INTEGER DEFAULT 0 (не в общем TEXT-цикле)
    ext={"context":"TEXT","last_accessed":"TEXT","access_count":"INTEGER DEFAULT 0"}
    for c in CANON_COLUMNS:
        if c in have: continue
        if c in ext:
            cur.execute(f"ALTER TABLE temporal_memories ADD COLUMN {c} {ext[c]}")
        else:
            cur.execute(f"ALTER TABLE temporal_memories ADD COLUMN {c} TEXT")
    # 6b: если access_count уже был как TEXT — нормализуем (0/NULL/'' → 0)
    if "access_count" in have:
        cur.execute("UPDATE temporal_memories SET access_count = 0 WHERE access_count IS NULL OR access_count=''")
    # 5f: колонка-расширение (не ядро канона; порядок ядра не трогаем)
    if "conflict_flag" not in have:
        cur.execute("ALTER TABLE temporal_memories ADD COLUMN conflict_flag TEXT")
    con.commit()

def canon_ok(con_or_path):
    if isinstance(con_or_path,str):
        con=sqlite3.connect(con_or_path); close=True
    else:
        con=con_or_path; close=False
    live=[r[1] for r in con.execute("PRAGMA table_info(temporal_memories)")]
    ok = live[:len(CANON_COLUMNS)]==list(CANON_COLUMNS) and live[len(CANON_COLUMNS):]==[c for c in live[len(CANON_COLUMNS):] if c not in CANON_COLUMNS]
    if close: con.close()
    return ok,live

def main():
    conn=sqlite3.connect(DB_PATH)
    migrate_columns(conn)
    cur=conn.cursor()
    ok,live=canon_ok(conn)
    if not ok:
        print("канон не совпал, пересоздаю схему каноном:",live,"->",CANON_COLUMNS)
        cur.execute("DROP TABLE IF EXISTS temporal_memories")
        create_canon_schema(conn)
    else:
        print("канон совпадает:",live)
    cur.execute("SELECT count(*) FROM temporal_memories"); rows=cur.fetchone()[0]
    conn.close()
    print("temporal.db OK | rows:",rows,"| size bytes:",Path(DB_PATH).stat().st_size)

if __name__=="__main__":
    main()
