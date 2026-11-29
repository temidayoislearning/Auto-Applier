"""Discover internship postings.

Uses the community-maintained SimplifyJobs internship list, which aggregates
thousands of postings with a direct application URL for each.
"""
from __future__ import annotations

import re
import time

import requests

LISTINGS_URLS = [
    "https://raw.githubusercontent.com/SimplifyJobs/Summer2026-Internships/dev/.github/scripts/listings.json",
]

ATS_PATTERNS = {
    "greenhouse": re.compile(r"(job-boards|boards)(\.eu)?\.greenhouse\.io/[^/]+/jobs/\d+"),
    "lever": re.compile(r"jobs\.(eu\.)?lever\.co/[^/]+/[0-9a-f-]{36}"),
    "ashby": re.compile(r"jobs\.ashbyhq\.com/[^/]+/[0-9a-f-]{36}"),
}

NO_SPONSOR = {"Does Not Offer Sponsorship", "U.S. Citizenship is Required"}


def detect_ats(url: str) -> str:
    for name, pat in ATS_PATTERNS.items():
        if pat.search(url):
            return name
    return "other"


def fetch_listings() -> list[dict]:
    jobs: dict[str, dict] = {}
    for url in LISTINGS_URLS:
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()
        for j in resp.json():
            jobs[j["id"]] = j
    return list(jobs.values())


def _any_sub(needles, haystack: str) -> bool:
    h = haystack.lower()
    return any(n.lower() in h for n in needles)


def _word_match(needles, haystack: str) -> bool:
    h = haystack.lower()
    return any(re.search(rf"\b{re.escape(n.lower())}\b", h) for n in needles)


def matches(job: dict, s: dict) -> bool:
    if not job.get("active") or not job.get("is_visible", True):
        return False
    title = job.get("title", "")
    if s.get("terms") and not set(s["terms"]) & set(job.get("terms") or []):
        return False
    if s.get("categories") and job.get("category") not in s["categories"]:
        return False
    if s.get("title_include") and not _word_match(s["title_include"], title):
        return False
    if s.get("title_exclude") and _word_match(s["title_exclude"], title):
        return False
    if s.get("locations"):
        locs = " | ".join(job.get("locations") or [])
        if not _any_sub(s["locations"], locs):
            return False
    if s.get("needs_sponsorship") and job.get("sponsorship") in NO_SPONSOR:
        return False
    if s.get("max_age_days"):
        posted = job.get("date_posted") or 0
        if posted < time.time() - s["max_age_days"] * 86400:
            return False
    if job.get("company_name", "").lower() in {c.lower() for c in s.get("exclude_companies", [])}:
        return False
    return True
