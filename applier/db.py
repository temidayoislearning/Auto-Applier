from __future__ import annotations

import json
import sqlite3
import time

from .config import DATA

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    company TEXT, title TEXT, url TEXT, ats TEXT,
    locations TEXT, terms TEXT, category TEXT,
    date_posted INTEGER,
    status TEXT,           -- queued | manual | research | applied | submitted_by_bot | skipped | closed | failed | needs_review
    note TEXT,
    updated_at INTEGER
);
CREATE TABLE IF NOT EXISTS answers (
    key TEXT PRIMARY KEY,  -- normalized question text
    question TEXT, answer TEXT, source TEXT
);
"""


def connect() -> sqlite3.Connection:
    DATA.mkdir(exist_ok=True)
    con = sqlite3.connect(DATA / "applier.db")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(jobs)")}
    for col, typ in (("score", "INTEGER DEFAULT 0"), ("why", "TEXT DEFAULT ''")):
        if col not in cols:
            con.execute(f"ALTER TABLE jobs ADD COLUMN {col} {typ}")
    return con


def upsert_job(con, job: dict, status: str, score: int = 0, why: str = "") -> bool:
    """Insert a job if new (and refresh its score either way). Returns True when inserted."""
    cur = con.execute(
        "INSERT OR IGNORE INTO jobs (id, company, title, url, ats, locations, terms, category,"
        " date_posted, status, note, updated_at, score, why) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            job["id"], job["company_name"], job["title"], job["url"], job["ats"],
            json.dumps(job.get("locations", [])), json.dumps(job.get("terms", [])),
            job.get("category"), job.get("date_posted"), status, job.get("note", ""), int(time.time()),
            score, why,
        ),
    )
    if cur.rowcount == 0:
        con.execute("UPDATE jobs SET score=?, why=? WHERE id=?", (score, why, job["id"]))
    return cur.rowcount > 0


def set_status(con, job_id: str, status: str, note: str = ""):
    con.execute(
        "UPDATE jobs SET status=?, note=?, updated_at=? WHERE id=?",
        (status, note, int(time.time()), job_id),
    )
    con.commit()


def applied_today(con) -> int:
    since = int(time.time()) - 86400
    return con.execute(
        "SELECT COUNT(*) FROM jobs WHERE status IN ('applied','submitted_by_bot') AND updated_at>?",
        (since,),
    ).fetchone()[0]


def get_answer(con, key: str):
    row = con.execute("SELECT answer FROM answers WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def save_answer(con, key: str, question: str, answer, source: str):
    con.execute(
        "INSERT OR REPLACE INTO answers VALUES (?,?,?,?)",
        (key, question, json.dumps(answer), source),
    )
    con.commit()
