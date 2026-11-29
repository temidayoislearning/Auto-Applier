from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys

from . import config, db, sources


def cmd_init(args):
    dst = config.ROOT / "config.yaml"
    if dst.exists():
        print(f"{dst} already exists.")
        return
    shutil.copy(config.ROOT / "config.example.yaml", dst)
    print(f"Created {dst}. Fill in your profile, answers and search preferences.")


def cmd_discover(args):
    cfg = config.load()
    con = db.connect()
    print("Fetching listings...")
    listings = sources.fetch_listings()
    allowed = set(cfg["search"].get("ats") or ["greenhouse", "lever", "ashby"])
    new = auto = manual = 0
    for job in listings:
        if not sources.matches(job, cfg["search"]):
            continue
        job["ats"] = sources.detect_ats(job["url"])
        status = "queued" if job["ats"] in allowed else "manual"
        if db.upsert_job(con, job, status):
            new += 1
            auto += status == "queued"
            manual += status == "manual"
    con.commit()
    print(f"{len(listings)} listings scanned, {new} new matches: {auto} queued for the bot, {manual} need manual applying.")


def cmd_list(args):
    con = db.connect()
    q = "SELECT * FROM jobs"
    params = ()
    if args.status:
        q += " WHERE status=?"
        params = (args.status,)
    rows = con.execute(q + " ORDER BY date_posted DESC LIMIT ?", (*params, args.limit)).fetchall()
    for r in rows:
        locs = ", ".join(json.loads(r["locations"]))[:30]
        print(f"{r['id'][:8]}  {r['status']:16} {r['ats']:10} {r['company'][:22]:22} {r['title'][:45]:45} {locs}")
        if args.urls:
            print(f"          {r['url']}")
    counts = con.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall()
    print("\n" + "  ".join(f"{s}: {n}" for s, n in counts))


def _resolve_id(con, prefix):
    rows = con.execute("SELECT id FROM jobs WHERE id LIKE ?", (prefix + "%",)).fetchall()
    if len(rows) != 1:
        sys.exit(f"'{prefix}' matches {len(rows)} jobs; give more of the id.")
    return rows[0][0]


def cmd_apply(args):
    from .runner import run

    cfg = config.load()
    con = db.connect()
    job_id = _resolve_id(con, args.id) if args.id else None
    mode = "auto" if args.auto_submit else None
    run(cfg, con, args.limit, job_id, mode, args.dry_run)


def cmd_mark(args):
    con = db.connect()
    db.set_status(con, _resolve_id(con, args.id), args.status, args.note or "")
    print("ok")


def cmd_export(args):
    con = db.connect()
    rows = con.execute("SELECT * FROM jobs ORDER BY updated_at DESC").fetchall()
    out = config.DATA / "applications.csv"
    with open(out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(rows[0].keys() if rows else [])
        w.writerows([tuple(r) for r in rows])
    print(f"Wrote {len(rows)} rows to {out}")


def main():
    ap = argparse.ArgumentParser(prog="applier", description="Automatic internship applier")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create config.yaml").set_defaults(fn=cmd_init)
    sub.add_parser("discover", help="fetch new postings that match your filters").set_defaults(fn=cmd_discover)

    p = sub.add_parser("list", help="show tracked postings")
    p.add_argument("--status")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--urls", action="store_true")
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("apply", help="fill (and optionally submit) queued applications")
    p.add_argument("--limit", type=int, help="stop after N applications")
    p.add_argument("--id", help="apply to one job (id prefix from `list`)")
    p.add_argument("--auto-submit", action="store_true", help="click submit when every field is answered")
    p.add_argument("--dry-run", action="store_true", help="fill forms but never submit")
    p.set_defaults(fn=cmd_apply)

    p = sub.add_parser("mark", help="set a job's status by hand")
    p.add_argument("id")
    p.add_argument("status", choices=["queued", "applied", "skipped", "closed", "manual"])
    p.add_argument("--note")
    p.set_defaults(fn=cmd_mark)

    sub.add_parser("export", help="write data/applications.csv").set_defaults(fn=cmd_export)

    args = ap.parse_args()
    args.fn(args)
