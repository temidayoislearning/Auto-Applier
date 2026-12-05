"""Drives a browser through each queued application."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date
from pathlib import Path

from playwright.sync_api import TimeoutError as PWTimeout, sync_playwright

from . import db
from .config import DATA, ROOT, resume_text
from .form import Filler

CLOSED_RE = re.compile(
    r"no longer (accepting|available|open)|job (is )?not found|position has been filled|page (you.re looking for )?(could not be|was not) found|this job (posting )?(has )?(closed|expired)",
    re.I,
)
SUCCESS_RE = re.compile(
    r"thank you for (applying|your (application|interest))|application (has been |was )?(received|submitted)|we.ve received your application|successfully submitted",
    re.I,
)
SUBMIT_SELECTORS = [
    'button[type="submit"]:visible',
    'button:has-text("Submit application"):visible',
    'button:has-text("Submit Application"):visible',
    'button:has-text("Submit"):visible',
    'input[type="submit"]:visible',
]


def apply_url(job) -> str:
    url = job["url"].split("?")[0].rstrip("/")
    if job["ats"] == "lever" and not url.endswith("/apply"):
        return url + "/apply"
    if job["ats"] == "ashby" and not url.endswith("/application"):
        return url + "/application"
    return url


def run(cfg, con, limit: int | None, job_id: str | None, mode: str | None, dry_run: bool):
    mode = mode or cfg["apply"].get("mode", "review")
    daily = cfg["apply"].get("daily_limit", 15)
    if job_id:
        jobs = con.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchall()
    else:
        jobs = con.execute(
            "SELECT * FROM jobs WHERE status IN ('queued','needs_review') ORDER BY score DESC, date_posted DESC"
        ).fetchall()
    if not jobs:
        print("Nothing queued. Run `python -m applier discover` first.")
        return

    claude = None
    if cfg["claude"].get("enabled"):
        from .ai import Claude

        try:
            claude = Claude(cfg, resume_text(cfg))
        except Exception as e:
            print(f"[claude] disabled for this run: {e}")
    if not claude:
        print("Claude is off: essay questions are left blank for you, and cover letters come from your template.")

    shots = DATA / "screenshots"
    logs = DATA / "logs"
    shots.mkdir(exist_ok=True)
    logs.mkdir(exist_ok=True)

    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(DATA / "browser-profile"),
            headless=cfg["apply"].get("headless", False),
            executable_path=cfg["apply"].get("browser_path") or os.environ.get("APPLIER_BROWSER") or None,
            viewport={"width": 1280, "height": 900},
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        done = 0
        for job in jobs:
            if limit and done >= limit:
                break
            if not dry_run and db.applied_today(con) >= daily:
                print(f"Daily limit of {daily} reached. Stopping.")
                break
            job = dict(job)
            print(f"\n=== {job['company']} — {job['title']}\n    {job['url']}")
            outcome = apply_one(page, cfg, con, claude, job, mode, dry_run, shots, logs)
            print(f"    -> {outcome}")
            if outcome == "quit":
                break
            if outcome in ("applied", "submitted_by_bot"):
                done += 1
        ctx.close()


def template_letter(cfg, job) -> str | None:
    """Your own cover letter with {company}, {role}, {name}... filled in."""
    path = cfg["apply"].get("cover_letter_template")
    if not path:
        return None
    path = Path(os.path.expanduser(path))
    if not path.is_absolute():
        path = ROOT / path
    if not path.exists():
        print(f"    [warn] cover letter template not found: {path}")
        return None
    p = cfg["profile"]
    values = {
        "company": job["company"],
        "role": job["title"],
        "first_name": p.get("first_name", ""),
        "last_name": p.get("last_name", ""),
        "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(),
        "school": p.get("school", ""),
        "major": p.get("major", ""),
        "date": date.today().strftime("%B %d, %Y").replace(" 0", " "),
    }
    text = path.read_text()
    if re.search(r"\[[^\]]{10,}\]", text):
        print(f"    [warn] {path.name} still has [bracketed instructions]; edit it before it can be used")
        return None
    unknown = set(re.findall(r"\{(\w+)\}", text)) - values.keys()
    if unknown:
        print(f"    [warn] unknown placeholders left as-is in your template: {', '.join(sorted(unknown))}")
    return re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), text).strip()


def fit_hits(cfg, jd: str) -> list[str]:
    """Which of your `fit_keywords` (prototyping, CAD, sensors...) the job description mentions."""
    words = cfg["search"].get("fit_keywords") or []
    return [w for w in words if re.search(rf"\b{re.escape(w.lower())}", jd.lower())]


def apply_one(page, cfg, con, claude, job, mode, dry_run, shots, logs) -> str:
    jd = ""
    try:
        page.goto(job["url"], wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(1500)
        jd = page.inner_text("body")[:20000]
        if CLOSED_RE.search(jd[:3000]):
            db.set_status(con, job["id"], "closed")
            return "closed"
        target = apply_url(job)
        if page.url.split("?")[0].rstrip("/") != target:
            page.goto(target, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_load_state("networkidle", timeout=15000)
    except PWTimeout:
        pass
    except Exception as e:
        db.set_status(con, job["id"], "failed", str(e)[:200])
        return f"failed to load: {e}"

    if not jd:
        jd = page.inner_text("body")[:20000]
    fit = fit_hits(cfg, jd)
    print(f"    priority: {job.get('why') or '-'} (score {job.get('score', 0)})")
    print(f"    fit keywords in description: {', '.join(fit) if fit else 'none'}")

    letter_cache: dict = {}

    def cover_letter(as_file: bool):
        if not cfg["apply"].get("cover_letter"):
            return None
        if "text" not in letter_cache:
            text = None
            if claude and not claude.disabled:
                print("    writing cover letter...")
                text = claude.cover_letter(job, jd, fit)
                cover_letter.source = "claude"
            if not text:
                text = template_letter(cfg, job)
                cover_letter.source = "template"
                if text:
                    print("    using your cover letter template")
            letter_cache["text"] = text
        text = letter_cache["text"]
        if not text or not as_file:
            return text
        path = logs / f"{job['id']}_cover_letter.txt"
        path.write_text(text)
        return str(path)

    filler = Filler(cfg, con, claude, job, jd, cover_letter)
    for frame in page.frames:
        try:
            filler.fill_frame(frame)
        except Exception as e:
            print(f"    [warn] frame scan failed: {e}")
    res = filler.res

    print(f"    filled {len(res.filled)} fields")
    for q, v, src in res.filled:
        print(f"      [{src:8}] {q[:70]} = {str(v)[:60]}")
    missing_required = [q for q, req in res.unresolved if req]
    for q, req in res.unresolved:
        print(f"      [{'REQUIRED' if req else 'check'}] {q[:100]}")

    page.screenshot(path=str(shots / f"{job['id']}.png"), full_page=True)
    (logs / f"{job['id']}.json").write_text(
        json.dumps({"job": job, "filled": res.filled, "unresolved": res.unresolved}, indent=1, default=str)
    )

    if len(res.filled) == 0:
        db.set_status(con, job["id"], "needs_review", "no form fields found")
        return "needs_review (no form found)"
    if dry_run:
        return "dry run (nothing submitted)"

    if mode == "auto" and not missing_required and not res.unresolved:
        return submit(page, con, job)

    if cfg["apply"].get("headless"):
        db.set_status(con, job["id"], "needs_review", "; ".join(missing_required)[:500])
        return "needs_review"

    print("\n    Review the form in the browser window. Fix anything flagged above, then choose:")
    print("      [enter] I submitted it myself   [b] bot clicks submit   [s] skip   [q] quit")
    choice = input("    > ").strip().lower()
    if choice == "b":
        return submit(page, con, job)
    if choice == "s":
        db.set_status(con, job["id"], "skipped")
        return "skipped"
    if choice == "q":
        return "quit"
    db.set_status(con, job["id"], "applied", "submitted manually after review")
    return "applied"


def submit(page, con, job) -> str:
    for frame in page.frames:
        for sel in SUBMIT_SELECTORS:
            btn = frame.locator(sel).last
            if btn.count():
                btn.click()
                break
        else:
            continue
        break
    else:
        db.set_status(con, job["id"], "needs_review", "submit button not found")
        return "needs_review (no submit button)"
    deadline = time.time() + 20
    while time.time() < deadline:
        page.wait_for_timeout(1000)
        try:
            text = " ".join(f.inner_text("body") for f in page.frames if f.url != "about:blank")
        except Exception:
            continue
        if SUCCESS_RE.search(text):
            db.set_status(con, job["id"], "submitted_by_bot")
            return "submitted_by_bot"
    db.set_status(con, job["id"], "needs_review", "clicked submit but saw no confirmation (captcha or validation error?)")
    return "needs_review (no confirmation seen)"
