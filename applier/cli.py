from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys

from . import config, db, sources


def cmd_init(args):
    for name in ("config", "cover_letter"):
        ext = ".yaml" if name == "config" else ".txt"
        dst = config.ROOT / f"{name}{ext}"
        if dst.exists():
            print(f"{dst} already exists; left it alone.")
            continue
        shutil.copy(config.ROOT / f"{name}.example{ext}", dst)
        print(f"Created {dst}.")
    print("Fill in config.yaml (profile, answers, search) and write your letter in cover_letter.txt.")


def cmd_discover(args):
    cfg = config.load()
    con = db.connect()
    s = cfg["search"]

    print("Fetching internship listings...")
    listings = sources.fetch_listings()
    allowed = set(s.get("ats") or ["greenhouse", "lever", "ashby"])
    found = new = 0
    for job in listings:
        if not sources.matches(job, s):
            continue
        ranked = sources.score(job, s)
        if ranked is None:
            continue
        found += 1
        job["ats"] = sources.detect_ats(job["url"])
        status = "queued" if job["ats"] in allowed else "manual"
        new += db.upsert_job(con, job, status, *ranked)
    con.commit()
    print(f"  {len(listings)} listings scanned: {found} match ({new} new).")

    r = cfg.get("research") or {}
    if r.get("enabled"):
        from . import research

        print("Fetching NSF REU research programs...")
        try:
            awards = research.fetch_reu_sites(r.get("summer", 2027))
        except Exception as e:
            print(f"  [warn] NSF search failed: {e}")
            awards = []
        rfound = rnew = 0
        for a in awards:
            ranked = research.score(a, r)
            if ranked is None:
                continue
            rfound += 1
            rnew += db.upsert_job(con, research.to_job(a, r.get("summer", 2027)), "research", *ranked)
        con.commit()
        print(f"  {len(awards)} REU sites running that summer: {rfound} match your fields ({rnew} new).")

    print("\nTop matches (python -m applier list for more):")
    _print_rows(con.execute(
        "SELECT * FROM jobs WHERE status IN ('queued','manual','research') ORDER BY score DESC LIMIT 15"
    ).fetchall(), urls=False)


def _print_rows(rows, urls: bool):
    for r in rows:
        locs = ", ".join(json.loads(r["locations"]))[:24]
        print(f"{r['id'][:12]:12} {r['score'] or 0:>4} {r['status']:12} {r['ats']:10} "
              f"{r['company'][:22]:22} {r['title'][:44]:44} {locs}")
        if r["why"]:
            print(f"{'':17}{r['why']}")
        if r["note"]:
            print(f"{'':17}{r['note']}")
        if urls:
            print(f"{'':17}{r['url']}")


def cmd_list(args):
    con = db.connect()
    q = "SELECT * FROM jobs"
    params = ()
    if args.status:
        q += " WHERE status=?"
        params = (args.status,)
    order = "score DESC, date_posted DESC" if args.sort == "score" else "date_posted DESC"
    rows = con.execute(f"{q} ORDER BY {order} LIMIT ?", (*params, args.limit)).fetchall()
    _print_rows(rows, args.urls)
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
    p.add_argument("--sort", choices=["score", "date"], default="score")
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("apply", help="fill (and optionally submit) queued applications")
    p.add_argument("--limit", type=int, help="stop after N applications")
    p.add_argument("--id", help="apply to one job (id prefix from `list`)")
    p.add_argument("--auto-submit", action="store_true", help="click submit when every field is answered")
    p.add_argument("--dry-run", action="store_true", help="fill forms but never submit")
    p.set_defaults(fn=cmd_apply)

    p = sub.add_parser("mark", help="set a job's status by hand")
    p.add_argument("id")
    p.add_argument("status", choices=["queued", "applied", "skipped", "closed", "manual", "research"])
    p.add_argument("--note")
    p.set_defaults(fn=cmd_mark)

    sub.add_parser("export", help="write data/applications.csv").set_defaults(fn=cmd_export)

    args = ap.parse_args()
    args.fn(args)
