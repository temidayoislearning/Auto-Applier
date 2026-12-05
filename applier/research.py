"""Research opportunities: NSF REU (Research Experiences for Undergraduates) sites.

REU sites are paid summer research programs at universities, funded by NSF. Many accept
first-year and second-year students. Applications go through each program (usually via
NSF ETAP, with a personal statement and recommendation letters), so the bot does not
submit them; they are saved with status "research" for you to apply to.
"""
from __future__ import annotations

import re
import time
from datetime import datetime

import requests

API = "https://api.nsf.gov/services/v1/awards.json"
AWARD_PAGE = "https://www.nsf.gov/awardsearch/show-award/?AWD_ID={}"
FIELDS = "id,title,awardeeName,awardeeCity,awardeeStateCode,startDate,expDate,abstractText,piFirstName,piLastName,piEmail"
URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"')\]]+")


def fetch_reu_sites(summer: int) -> list[dict]:
    """Every REU Site award active during the given summer."""
    awards: dict[str, dict] = {}
    offset = 1
    while True:
        resp = requests.get(
            API,
            params={
                "keyword": '"REU Site"',
                "startDateEnd": f"06/15/{summer}",
                "expDateStart": f"07/01/{summer}",
                "rpp": 25,
                "offset": offset,
                "printFields": FIELDS,
            },
            timeout=60,
        )
        resp.raise_for_status()
        page = resp.json()["response"].get("award", [])
        for a in page:
            if "REU" in a.get("title", ""):
                awards[a["id"]] = a
        if len(page) < 25:
            break
        offset += 25
    return list(awards.values())


def program_url(abstract: str) -> str | None:
    for u in URL_RE.findall(abstract or ""):
        u = u.rstrip(".,;:")
        if "nsf.gov" not in u:
            return u if u.startswith("http") else "https://" + u
    return None


def _hits(keywords, text: str) -> int:
    t = text.lower()
    return sum(len(re.findall(rf"\b{re.escape(k.lower())}", t)) for k in keywords)


def score(award: dict, r: dict) -> tuple[int, str] | None:
    title, abstract = award.get("title", ""), award.get("abstractText", "")
    if _hits(r.get("exclude_keywords") or [], title):
        return None
    best, why = 0, ""
    for g in r.get("fields") or []:
        if _hits(g["keywords"], title):
            pts = g["score"]
        elif _hits(g["keywords"], abstract) >= 2:  # mentioned repeatedly in the description
            pts = int(g["score"] * 0.6)
        else:
            continue
        if pts > best:
            best, why = pts, g["name"]
    if not best:
        return None
    reasons = [why]
    if _hits(r.get("early_keywords") or [], abstract):
        best += r.get("early_bonus", 0)
        reasons.append("open to early undergrads")
    if award.get("awardeeStateCode") in (r.get("preferred_states") or []):
        best += r.get("state_bonus", 0)
        reasons.append(f"in {award['awardeeStateCode']}")
    return best, ", ".join(reasons)


def to_job(award: dict, summer: int) -> dict:
    start = datetime.strptime(award["startDate"], "%m/%d/%Y").timestamp()
    return {
        "id": f"nsf-{award['id']}",
        "company_name": award.get("awardeeName", "").title(),
        "title": award["title"].replace("REU Site:", "").strip(),
        "url": program_url(award.get("abstractText", "")) or AWARD_PAGE.format(award["id"]),
        "ats": "nsf-reu",
        "locations": [f"{award.get('awardeeCity', '').title()}, {award.get('awardeeStateCode', '')}"],
        "terms": [f"Summer {summer}"],
        "category": "Research (REU)",
        "date_posted": int(start),
        "note": f"Director: {award.get('piFirstName', '')} {award.get('piLastName', '')} <{award.get('piEmail', '')}>",
    }
