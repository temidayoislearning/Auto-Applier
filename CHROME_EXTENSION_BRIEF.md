# Convert "Auto-Applier" into a Chrome extension

You are converting an existing, working Python command-line tool into a **Chrome extension (Manifest V3)**.
The full Python source is at the bottom of this file. It is the reference for behaviour, so port its logic
rather than reinventing it. Deliver every file of the extension (manifest.json, HTML, CSS, JS) complete and
ready to load with chrome://extensions → Developer mode → "Load unpacked". Use plain JavaScript, no build step
and no npm packages.

## What the tool does today

1. **Discover**: downloads the SimplifyJobs internship list (one JSON file, about 13 MB, about 18,000 postings),
   applies hard filters (term, US-only, posting age, undergrad-eligible, excluded title words), and scores each
   remaining title by priority keyword groups plus bonuses. Postings on Greenhouse, Lever and Ashby are
   "queued" (auto-fillable); everything else is "manual" (just a link).
2. **Research**: queries the NSF Awards API for REU sites running the target summer, scores them by field,
   and saves them as "research" (link plus the program director's contact). These are never auto-filled.
3. **Apply**: opens a posting, scans every form field, works out each field's question from its label, and fills
   it from, in order: the profile, a regex→answer table, previously saved answers, and (optionally) Claude.
   It uploads the resume, attaches a cover letter (from Claude, or a template with {company}/{role} placeholders),
   then lists what it filled and flags what it couldn't.
4. **Track**: stores every posting with status (queued, manual, research, applied, skipped, closed,
   needs_review), score and reason.

## How it should work as an extension

### Pieces
- **Options page** (`options.html`): replaces `config.yaml` and `cover_letter.txt`. Sections:
  - Profile: the same fields as `profile:` in the config, plus `extra_context` (a textarea).
  - Resume: a file picker. Store the PDF itself (as a base64 data URL or in IndexedDB) so it can be attached later.
  - Answers: an editable table of regex → answer rows (the `answers:` section), pre-filled with the defaults.
  - Search: terms, US-only, max age, require undergrad, title_exclude, priority groups (name, score, keywords),
    bonuses, fit_keywords. Pre-fill with the defaults from `config.example.yaml`. A JSON textarea for
    groups and bonuses is fine.
  - Research: enabled, summer, field groups, early bonus, preferred states.
  - Cover letter template: a textarea with the starter text from `cover_letter.example.txt`.
  - Claude: enabled checkbox, API key field, model (default `claude-opus-5-5`). Off by default.
  - Daily limit (default 15).
  - Import/Export settings as JSON.
- **Popup or side panel** (`popup.html`, or `side_panel` if you prefer): the queue.
  - "Refresh postings" button runs discovery and research in the service worker.
  - Tabs: Queued (auto-fill), Manual, Research, Applied/Skipped. Sorted by score, highest first.
    Each row shows score, company, title, location, reason ("Robotics & mechatronics, NJ / NY") and an Open button.
  - "Open next" opens the highest-scored queued posting in a new tab.
  - Per row: mark Applied / Skipped / back to Queued. Research rows show the director contact.
  - A counter: applied in the last 24h vs the daily limit.
- **Service worker** (`background.js`): fetching and scoring (port `sources.py`, `research.py`, `score()`),
  storage, Claude calls, opening tabs.
- **Content script** (`content.js`), injected on Greenhouse, Lever and Ashby job pages: shows a small floating
  panel ("Auto-fill this application" button, then a results list). It fills the form when clicked
  (or automatically if an "auto-fill on open" option is on), then lists each field filled with its source
  (profile / answers / saved / claude / template) and highlights unresolved fields with a red outline.
  Buttons: "I submitted it" (marks applied) and "Skip".

### Port these parts closely
- **Field scanning**: `SCAN_JS` in `form.py` is already browser JavaScript. Reuse it almost verbatim inside the
  content script, including the label-finding logic and the grouping of radio/checkbox inputs by name.
- **Answer resolution order** and the `PROFILE_RULES` regex list in `form.py`, including the rule that a profile
  answer for a multiple-choice question only counts if it matches an option.
- **`best_option()`** matching: exact, then starts-with, then contains, then fuzzy only at ≥0.85 similarity
  (implement a small similarity function, e.g. Levenshtein ratio). Never pick an option that isn't close:
  leave the field blank and flag it. (An earlier looser threshold picked the wrong school.)
- **Lone checkbox rule**: only tick it if it's required or the answers table says yes.
- **Scoring**: `matches()` and `score()` in `sources.py` (word-start keyword matching: "robot" matches
  "Robotics"; the `only_for` bonus; the recency bonus), `in_us()`, and `detect_ats()`.
- **Research**: `research.py`. Page through the NSF API 25 at a time with the same parameters, exclude titles
  with the exclude keywords, score from title (full points) or abstract (≥2 mentions, 60%), and use the
  program URL from the abstract when present, otherwise the NSF award page.
- **Cover letter**: Claude when enabled and it succeeds, otherwise the template with placeholders filled.
  Refuse to use a template that still contains `[bracketed instructions]` (regex `\[[^\]]{10,}\]`):
  flag the field instead.
- **Apply URLs**: Lever → append `/apply`; Ashby → append `/application`; Greenhouse → the job page itself.
- **Closed-posting detection** (`CLOSED_RE` in `runner.py`): if it matches, mark the posting closed and say so.

### Things that must change for the browser (get these right)
- **Typing into React forms**: setting `input.value = x` does not work on Greenhouse/Ashby (React-controlled
  inputs). Use the native value setter, then dispatch events:
  `Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, x)` (use
  `HTMLTextAreaElement.prototype` for textareas), then `el.dispatchEvent(new Event('input', {bubbles: true}))`
  and `change`. For native `<select>`, set the value and dispatch `change`.
- **File upload**: an extension can't read a file path. Rebuild the stored resume (and the cover letter text)
  into a `File`, then
  `const dt = new DataTransfer(); dt.items.add(file); input.files = dt.files; input.dispatchEvent(new Event('change', {bubbles: true}))`.
  Name the cover letter file `Cover_Letter_<Company>.txt` (or generate a simple PDF if you can without libraries).
- **Combobox dropdowns** (role="combobox", react-select on Greenhouse): click or focus the input, wait about 300 ms,
  read `[role="option"]` elements, pick with `best_option`, and click it. If no options appear, type the answer
  (native setter plus input event), wait for options up to 4 s, and click the first; otherwise press Enter.
- **Iframes**: some Greenhouse forms are inside an iframe. Set `"all_frames": true` on the content script and make
  sure only one panel is shown (in the top frame); frames fill their own fields.
- **Single-page apps**: Ashby and Greenhouse render late. Wait for the form (a MutationObserver or polling up to
  about 10 s) before scanning.
- **Storage**: don't store the 13 MB raw listings. Fetch them, filter and score in the service worker, and keep only
  matches in `chrome.storage.local` (request the `unlimitedStorage` permission) or IndexedDB. Keep status,
  score, reason and notes per posting, and merge on refresh so statuses aren't lost.
- **Service worker lifetime**: MV3 workers can be stopped mid-task. Keep discovery in one async function
  started from a message, and send progress messages to the popup.
- **Permissions**: `storage`, `unlimitedStorage`, `tabs`, `scripting`, optionally `sidePanel`. Host permissions:
  `https://raw.githubusercontent.com/*`, `https://api.nsf.gov/*`, `https://api.anthropic.com/*`,
  `https://job-boards.greenhouse.io/*`, `https://boards.greenhouse.io/*`, `https://job-boards.eu.greenhouse.io/*`,
  `https://jobs.lever.co/*`, `https://jobs.eu.lever.co/*`, `https://jobs.ashbyhq.com/*`.
- **Claude API from the browser** (optional; off by default): call `https://api.anthropic.com/v1/messages` with
  `fetch` from the service worker, with headers `x-api-key`, `anthropic-version: 2023-06-01`,
  `content-type: application/json` and `anthropic-dangerous-direct-browser-access: true`.
  Use model `claude-opus-5-5`. Use the same prompts as `ai.py` (the RULES text, the profile and resume text in the
  system prompt, and JSON output with `answers` + `confident`). For the JSON shape, send
  `output_config: {format: {type: "json_schema", schema: ANSWER_SCHEMA}}`. Check `stop_reason` before reading the
  content. On a 401, turn Claude off for the session and fall back to the template and flags.
  Extract resume text with pdf.js if you want Claude to use it; otherwise use `extra_context` only.
  Store the key only in `chrome.storage.local`, never in code. Tell the user the key is visible to anyone with
  access to their browser profile.
- **Saved answers**: when the user corrects or fills a flagged field and clicks "I submitted it", save those
  question→answer pairs (normalised question text as the key) so the next form reuses them.

### Do not
- Do **not** click submit automatically. The extension fills; the person reviews and submits. (Auto-submission
  also runs into CAPTCHAs and Chrome Web Store policy.)
- Do not invent answers for eligibility, legal, or demographic questions. Only use the answers table; otherwise
  leave the field blank and flag it.
- Do not hard-code any personal details, API keys, or the resume.
- Do not use remote code (no CDN scripts). MV3 forbids it; bundle everything locally.

### Deliverables
1. The complete file tree, and the full contents of every file.
2. Step-by-step instructions to load it unpacked, fill in the options, and test it on one Greenhouse posting.
3. A short list of anything from the Python tool you could not port, and why.

---

# Reference: full source of the Python tool

## `config.example.yaml`

```yaml
# Copy to config.yaml (`python -m applier init`) and fill in your details.

profile:
  first_name: Jane
  last_name: Doe
  preferred_name: ""
  email: jane.doe@example.edu
  phone: "+1 555 555 5555"
  location: "Springfield, IL"            # city, state you live in
  linkedin: https://www.linkedin.com/in/janedoe
  github: https://github.com/janedoe
  website: ""
  school: State University
  degree: "Bachelor's"
  major: Computer Science
  gpa: "3.8"
  graduation: "May 2028"
  how_did_you_hear: "Online job board"
  resume_pdf: ~/Documents/resume.pdf  # uploaded to every application
  # Extra facts for Claude to use when answering free-text questions
  # (projects, skills, clubs, why you like internships in X, etc.)
  extra_context: |
    Skills: Python, Java, SQL, React. Built a course-scheduling web app used by 600 students.

# Fixed answers for common screening questions.
# Keys are regular expressions matched (case-insensitive) against the question text.
# The first match wins. These are used BEFORE asking Claude, and they are the only
# source for legal/eligibility answers (Claude will not guess those).
answers:
  "authori[sz]ed to work": "Yes"
  "sponsor": "No"
  "18 years": "Yes"
  "relocat": "Yes"
  "previously (worked|been employed|applied)": "No"
  "gender|sex\\b": "Decline to self-identify"
  "hispanic|latino": "Decline to self-identify"
  "race|ethnic": "Decline to self-identify"
  "veteran": "I am not a protected veteran"
  "disabilit": "I do not want to answer"
  "pronoun": "Prefer not to say"
  "start date|available to start": "June 2027"
  # Essay questions (used word for word, so keep them general). Without a Claude key these are your
  # only automatic essay answers; anything unmatched is left blank for you to write in the browser.
  # "why (are you interested|do you want)": "I want hands-on engineering experience building and testing real systems..."
  # "describe a project|tell us about a project": "I built ..."

search:
  terms: ["Summer 2027"]           # matches the `terms` field on listings
  categories: []                   # Software, Hardware, AI/ML/Data, Quant, Product... empty = any (priorities decide)
  require_undergrad: true          # drop postings open only to Master's / PhD / MBA students
  us_only: true                    # drop postings whose locations are all outside the US
  locations: []                    # hard location filter (substring match); empty = anywhere
  needs_sponsorship: false         # true drops postings that say no sponsorship / citizens only
  max_age_days: 120
  exclude_companies: []
  title_exclude: ["phd", "ph.d", "master", "mba", "graduate", "analyst", "data scientist", "research scientist",
                  "product manager", "sales", "marketing", "quant", "finance", "accounting", "business"]
  # Only ATSs the bot can fill. Others are saved with status "manual".
  ats: ["greenhouse", "lever", "ashby"]

  # Ranking. A title must match at least one group (keywords match at word starts:
  # "robot" matches "Robotics"). The highest group's score counts, plus any bonuses.
  priorities:
    - name: Robotics & mechatronics
      score: 100
      keywords: ["robot", "mechatron", "automation engineer", "controls engineer", "control systems", "autonom",
                 "motion control", "manipulation"]
    - name: Embedded & hardware
      score: 85
      keywords: ["embedded", "firmware", "hardware", "electrical", "electronic", "circuit", "pcb", "fpga",
                 "power electronics"]
    - name: Prototyping & test
      score: 70
      keywords: ["mechanical", "product development", "prototyp", "test engineer", "hardware test", "validation",
                 "design engineer", "manufacturing engineer", "systems engineer", "r&d", "research and development"]
    - name: Medical devices
      score: 60
      keywords: ["medical device", "medtech", "biomedical", "medical", "device engineer"]
    - name: Physics / STEM / research
      score: 50
      keywords: ["physics", "physicist", "optic", "photonic", "quantum", "stem", "research intern",
                 "research assistant", "fellow", "scholar", "laboratory", "lab intern"]
    - name: Software
      score: 35
      keywords: ["software", "developer", "swe", "sde", "programmer", "development engineer"]
  bonuses:
    - name: hands-on software (robotics/sensors/devices)
      score: 20
      only_for: ["Software"]           # only boosts titles that landed in the Software group
      keywords: ["sensor", "test automation", "device", "control", "embedded", "autonom", "robot"]
    - name: open to first/second-year students
      score: 30
      keywords: ["freshman", "freshmen", "sophomore", "first-year", "first year", "second-year", "second year",
                 "early career", "explore", "underclass", "rising"]
    - name: NJ / NY
      score: 12                        # small on purpose: re-orders within a priority group, not across groups
      locations: [", NJ", "New Jersey", ", NY", "NYC", "New York"]
  # Checked against the full job description while applying; matches are printed
  # and the cover letter leads with your experience in them.
  fit_keywords: ["prototyp", "motor control", "motor", "sensor", "CAD", "SolidWorks", "Fusion 360",
                 "hardware test", "3D print", "Arduino", "Raspberry Pi", "microcontroller", "solder", "mechatron"]

# NSF REU sites: paid summer research programs at universities. Many accept first-years.
# They're saved with status "research"; you apply on each program's site (usually NSF ETAP).
research:
  enabled: true
  summer: 2027
  fields:
    - name: Robotics & embedded research
      score: 100
      keywords: ["robot", "mechatron", "autonom", "cyber-physical", "embedded", "sensor"]
    - name: Physics & astronomy research
      score: 90
      keywords: ["physics", "astronom", "astrophysic", "optic", "photonic", "quantum"]
    - name: Engineering research
      score: 80
      keywords: ["electrical", "mechanical", "engineering", "manufacturing", "materials", "nano"]
    - name: Computer science research
      score: 70
      keywords: ["computer science", "computing", "computational", "software", "artificial intelligence",
                 "machine learning"]
  early_bonus: 15
  exclude_keywords: ["community college", "veteran", "teacher", "high school"]  # programs limited to other groups
  early_keywords: ["first-year", "first year", "freshm", "sophomore",
                   "prior research experience is not required", "no prior research"]
  preferred_states: ["NJ", "NY"]
  state_bonus: 12

apply:
  # review: bot fills the form, YOU check it and click submit (recommended).
  # auto:   bot clicks submit when every required field is answered.
  mode: review
  daily_limit: 15
  headless: false
  cover_letter: true               # attach a cover letter when the form asks for one
  # Your own letter, used when Claude is off (or fails). Placeholders: {company} {role} {name}
  # {first_name} {last_name} {school} {major} {date}. `python -m applier init` creates a starter.
  cover_letter_template: cover_letter.txt

claude:
  enabled: true                    # needs ANTHROPIC_API_KEY; set false to run without one
  model: claude-opus-5-5
```

## `cover_letter.example.txt`

```text
Dear Hiring Team,

I'm excited to apply for the {role} position at {company}. I'm a {major} student at {school}, and I'm happiest when I'm building, wiring, programming and testing physical systems.

[Paragraph 1: your strongest hands-on project. What it was, what you personally built (mechanical, wiring, code), and what you learned from testing and fixing it.]

[Paragraph 2: a second project or skill set, such as robotics, CAD/3D modeling or sensors, and the tools you used.]

I'd love to bring that same hands-on approach to {company}. Thank you for considering my application.

Sincerely,
{name}
```

## `applier/sources.py`

```python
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
    """Match at word starts, so "engineer" also matches "Engineering"."""
    h = haystack.lower()
    return any(re.search(rf"\b{re.escape(n.lower())}", h) for n in needles)


NON_US = re.compile(
    r"\b(canada|uk|united kingdom|england|scotland|ireland|india|germany|france|netherlands|spain|italy|poland|"
    r"switzerland|sweden|denmark|israel|singapore|china|hong kong|japan|korea|taiwan|australia|mexico|brazil|"
    r"philippines|vietnam|romania|czechia|portugal|uae)\b|\b(on|bc|qc|ab)$",
    re.I,
)


def in_us(locations: list[str]) -> bool:
    """True when at least one location is (or could be) in the US."""
    return not locations or any(not NON_US.search(loc.strip()) for loc in locations)


UNDERGRAD_DEGREES = {"Bachelor's", "Associate's"}


def matches(job: dict, s: dict) -> bool:
    """Hard filters: a posting failing any of these is never shown."""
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
    degrees = set(job.get("degrees") or [])
    if s.get("require_undergrad") and degrees and not degrees & UNDERGRAD_DEGREES:
        return False
    if s.get("us_only") and not in_us(job.get("locations") or []):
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


def score(job: dict, s: dict) -> tuple[int, str] | None:
    """Rank a posting by your priority groups. None = matches no group (skip it)."""
    title = job.get("title", "")
    groups = s.get("priorities") or []
    best = next((g for g in sorted(groups, key=lambda g: -g["score"]) if _word_match(g["keywords"], title)), None)
    if groups and not best:
        return None
    total = best["score"] if best else 0
    why = [best["name"]] if best else []
    locs = " | ".join(job.get("locations") or [])
    for b in s.get("bonuses") or []:
        if b.get("only_for") and (not best or best["name"] not in b["only_for"]):
            continue
        hit = _any_sub(b["locations"], locs) if "locations" in b else _word_match(b["keywords"], title)
        if hit:
            total += b["score"]
            why.append(b["name"])
    # newer postings first among equals: up to +10 for the last 10 days
    age_days = (time.time() - (job.get("date_posted") or 0)) / 86400
    total += max(0, 10 - int(age_days))
    return total, ", ".join(why)
```

## `applier/research.py`

```python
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
```

## `applier/form.py`

```python
"""Generic form filling for Greenhouse, Lever and Ashby application pages.

The page is scanned for every input, its human-readable question is worked out
from labels/legends, and each question is answered from (1) your profile,
(2) your fixed `answers:` in config.yaml, (3) answers you approved before, then
(4) Claude. Anything still unanswered is reported so you can fill it by hand.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from playwright.sync_api import Frame, TimeoutError as PWTimeout

SCAN_JS = r"""
() => {
  const clean = t => (t || '').replace(/\s+/g, ' ').replace(/\*/g, '').trim();
  const visible = el => {
    if (el.type === 'file') return true;
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && (r.width > 0 || r.height > 0);
  };
  const ownLabel = el => {
    if (el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l && clean(l.innerText)) return clean(l.innerText);
    }
    const lb = el.getAttribute('aria-labelledby');
    if (lb) {
      const t = lb.split(/\s+/).map(i => document.getElementById(i)).filter(Boolean).map(e => e.innerText).join(' ');
      if (clean(t)) return clean(t);
    }
    if (el.getAttribute('aria-label')) return clean(el.getAttribute('aria-label'));
    const pl = el.closest('label');
    if (pl && clean(pl.innerText)) return clean(pl.innerText);
    return '';
  };
  const containerLabel = (el, skip) => {
    const fs = el.closest('fieldset');
    if (fs) { const lg = fs.querySelector('legend'); if (lg && clean(lg.innerText)) return clean(lg.innerText); }
    let p = el.parentElement;
    for (let i = 0; i < 6 && p; i++, p = p.parentElement) {
      for (const c of p.querySelectorAll('label, legend, [class*="label"], [class*="question"], h3, h4')) {
        const t = clean(c.innerText);
        if (t && !skip.includes(t) && !c.contains(el)) return t;
      }
    }
    return '';
  };
  const out = [], groups = {};
  let n = 0;
  for (const el of document.querySelectorAll('input, select, textarea')) {
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'search', 'image', 'reset'].includes(type)) continue;
    if (el.disabled || !visible(el)) continue;
    const id = 'f' + (n++);
    el.setAttribute('data-ia', id);
    const required = el.required || el.getAttribute('aria-required') === 'true';
    if (type === 'radio' || type === 'checkbox') {
      const key = el.name || id;
      const opt = ownLabel(el) || el.value;
      if (!groups[key]) {
        groups[key] = {kind: type, name: key, options: [], ids: [], required: false, el};
        out.push(groups[key]);
      }
      const g = groups[key];
      g.options.push(opt); g.ids.push(id); g.required = g.required || required;
      continue;
    }
    const f = {kind: type, id, required, label: ownLabel(el) || containerLabel(el, []) || clean(el.placeholder || el.name),
               role: el.getAttribute('role') || '', value: el.value || ''};
    if (el.tagName === 'SELECT') f.options = [...el.options].map(o => clean(o.text)).filter(t => t && !/^(select|choose|--)/i.test(t));
    out.push(f);
  }
  for (const g of Object.values(groups)) {
    g.label = g.ids.length === 1 && g.kind === 'checkbox' ? g.options[0] : (containerLabel(g.el, g.options) || g.name);
    delete g.el;
  }
  return out;
}
"""


def norm(q: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", q.lower()).strip()[:200]


def best_option(answer: str, options: list[str]) -> str | None:
    if not options:
        return None
    a = answer.lower().strip()
    for o in options:
        if o.lower().strip() == a:
            return o
    for o in options:
        if o.lower().startswith(a) or a.startswith(o.lower()):
            return o
    for o in options:
        if a in o.lower():
            return o
    score, opt = max((SequenceMatcher(None, a, o.lower()).ratio(), o) for o in options)
    return opt if score >= 0.85 else None  # only near-identical wording (punctuation, case)


PROFILE_RULES = [
    (r"preferred (first )?name", lambda p: p.get("preferred_name") or p.get("first_name")),
    (r"first name|given name", lambda p: p.get("first_name")),
    (r"last name|surname|family name", lambda p: p.get("last_name")),
    (r"^(full )?name$|full name|legal name", lambda p: f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()),
    (r"e-?mail", lambda p: p.get("email")),
    (r"phone|mobile", lambda p: p.get("phone")),
    (r"linkedin", lambda p: p.get("linkedin")),
    (r"github", lambda p: p.get("github")),
    (r"website|portfolio|personal (site|url)", lambda p: p.get("website") or p.get("github")),
    (r"^(school|university|college|institution)|school name|name of (your )?(school|university|college)|which (school|university|college)|^education", lambda p: p.get("school")),
    (r"^degree|degree (type|level)|highest degree", lambda p: p.get("degree")),
    (r"major|discipline|field of study|area of study", lambda p: p.get("major")),
    (r"\bgpa\b|grade point", lambda p: p.get("gpa")),
    (r"graduation|grad(uation)? (date|year)|expected grad", lambda p: p.get("graduation")),
    (r"how did you hear|where did you (hear|find)|^source$|referral source", lambda p: p.get("how_did_you_hear")),
    (r"current (company|employer)|^company$", lambda p: p.get("school")),
    (r"^\s*(current )?location|\bcity\b|where are you (currently )?(based|located)", lambda p: p.get("location")),
]


@dataclass
class Result:
    filled: list = field(default_factory=list)      # (question, value, source)
    unresolved: list = field(default_factory=list)  # (question, required)
    has_cover_letter_field: bool = False


class Filler:
    def __init__(self, cfg, con, claude, job, jd, cover_letter_fn):
        self.cfg, self.con, self.claude, self.job, self.jd = cfg, con, claude, job, jd
        self.profile = cfg["profile"]
        self.cover_letter_fn = cover_letter_fn
        self.res = Result()

    # ---- answer resolution -------------------------------------------------
    def resolve(self, q: str, options=None, multi=False):
        from . import db

        ql = q.lower()
        for pat, fn in PROFILE_RULES:
            if re.search(pat, ql):
                v = fn(self.profile)
                if v and (not options or best_option(str(v), options)):
                    return [str(v)], "profile"
                break
        for pat, ans in (self.cfg.get("answers") or {}).items():
            if re.search(pat, ql):
                return [str(ans)], "config"
        cached = db.get_answer(self.con, norm(q))
        if cached and (not options or all(best_option(a, options) for a in cached)):
            return cached, "saved"
        if self.claude and not self.claude.disabled:
            ans, confident = self.claude.answer(q, options, multi, self.job, self.jd)
            if ans and confident:
                return ans, "claude"
            if ans:
                return ans, "claude?"  # low confidence: fill but flag for review
        return None, None

    # ---- filling -----------------------------------------------------------
    def fill_frame(self, frame: Frame):
        for f in frame.evaluate(SCAN_JS):
            try:
                self._fill_one(frame, f)
            except Exception as e:  # one bad field shouldn't stop the form
                self.res.unresolved.append((f.get("label", "?") + f" [error: {str(e)[:80]}]", f.get("required")))

    def _loc(self, frame, fid):
        return frame.locator(f'[data-ia="{fid}"]')

    def _fill_one(self, frame: Frame, f: dict):
        q, kind = f["label"], f["kind"]
        if not q:
            return
        ql = q.lower()

        if kind == "file":
            if re.search(r"cover", ql):
                self.res.has_cover_letter_field = True
                path = self.cover_letter_fn(as_file=True)
                if path:
                    self._loc(frame, f["id"]).set_input_files(path)
                    self.res.filled.append((q, "cover letter file", getattr(self.cover_letter_fn, "source", "claude")))
                elif f["required"]:
                    self.res.unresolved.append((q, True))
            elif re.search(r"resume|cv\b|curriculum", ql) or f["required"]:
                pdf = self.profile.get("resume_pdf")
                if pdf:
                    self._loc(frame, f["id"]).set_input_files(pdf)
                    self.res.filled.append((q, pdf, "profile"))
            return

        if kind == "textarea" and re.search(r"cover letter", ql):
            self.res.has_cover_letter_field = True
            text = self.cover_letter_fn(as_file=False)
            if text:
                self._loc(frame, f["id"]).fill(text)
                self.res.filled.append((q, text[:60] + "...", getattr(self.cover_letter_fn, "source", "claude")))
            elif f["required"]:
                self.res.unresolved.append((q, True))
            return

        if kind in ("radio", "checkbox"):
            self._fill_group(frame, f)
            return

        if f.get("value") and kind != "select":
            return  # already filled (e.g. autofilled by the site)

        if kind == "select":
            self._fill_select(frame, f)
        elif f.get("role") == "combobox":
            self._fill_combobox(frame, f)
        else:
            ans, src = self.resolve(q)
            if ans:
                self._loc(frame, f["id"]).fill(ans[0])
                self._record(q, ans[0], src)
            else:
                self.res.unresolved.append((q, f["required"]))

    def _record(self, q, value, src):
        from . import db

        self.res.filled.append((q, value, src))
        if src == "claude?":
            self.res.unresolved.append((f"{q}  (Claude unsure, filled: {str(value)[:60]})", False))
        if src == "claude":
            db.save_answer(self.con, norm(q), q, value if isinstance(value, list) else [value], "claude")

    def _fill_select(self, frame, f):
        ans, src = self.resolve(f["label"], f.get("options"))
        opt = best_option(ans[0], f["options"]) if ans else None
        if opt:
            self._loc(frame, f["id"]).select_option(label=opt)
            self._record(f["label"], opt, src)
        else:
            self.res.unresolved.append((f["label"], f["required"]))

    def _fill_combobox(self, frame, f):
        """React-select style dropdowns (Greenhouse). Options only exist once opened."""
        loc = self._loc(frame, f["id"])
        loc.click()
        frame.wait_for_timeout(300)
        options = [t.strip() for t in frame.locator('[role="option"]').all_inner_texts() if t.strip()]
        if options:
            ans, src = self.resolve(f["label"], options)
            opt = best_option(ans[0], options) if ans else None
            if opt:
                frame.locator('[role="option"]').filter(has_text=opt).first.click()
                self._record(f["label"], opt, src)
                return
            loc.press("Escape")
            self.res.unresolved.append((f["label"], f["required"]))
            return
        # async search box (e.g. location): type and take the first suggestion
        ans, src = self.resolve(f["label"])
        if not ans:
            loc.press("Escape")
            self.res.unresolved.append((f["label"], f["required"]))
            return
        loc.fill(ans[0])
        try:
            frame.locator('[role="option"]').first.wait_for(timeout=4000)
            frame.locator('[role="option"]').first.click()
        except PWTimeout:
            loc.press("Enter")
        self._record(f["label"], ans[0], src)

    def _fill_group(self, frame, g):
        q, options = g["label"], g["options"]
        if g["kind"] == "checkbox" and len(options) == 1:
            # lone checkbox: consent / acknowledgement. Only tick it when required or config says yes.
            ans, src = self.resolve(q, ["Yes", "No"])
            if (ans and ans[0].lower().startswith("y")) or g["required"]:
                self._loc(frame, g["ids"][0]).check()
                self._record(q, "checked", src or "required")
            return
        multi = g["kind"] == "checkbox"
        ans, src = self.resolve(q, options, multi)
        picked = [o for o in (best_option(a, options) for a in (ans or [])) if o]
        if not picked:
            self.res.unresolved.append((q, g["required"]))
            return
        for o in picked if multi else picked[:1]:
            self._loc(frame, g["ids"][options.index(o)]).check(force=True)
        self._record(q, picked if multi else picked[0], src)
```

## `applier/ai.py`

```python
"""Claude-powered answers for screening questions and cover letters."""
from __future__ import annotations

import json

import anthropic

FALLBACK_BETA = "server-side-fallback-2026-07-01"

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {"type": "array", "items": {"type": "string"}},
        "confident": {"type": "boolean"},
    },
    "required": ["answers", "confident"],
    "additionalProperties": False,
}

RULES = """You fill in internship application forms on behalf of the applicant described below.

Rules:
- Use only facts from the applicant profile and resume. Never invent experience, numbers, or credentials.
- Eligibility, legal, and attestation questions (work authorization, visa sponsorship, citizenship, background checks,
  criminal history, non-competes, security clearance, signatures): set confident=false unless the profile states the answer.
- Demographic / EEO questions (gender, race, veteran, disability, sexual orientation): choose the "decline to answer"
  style option when one exists; otherwise confident=false.
- If options are given, every entry in `answers` must be copied exactly from the options.
  Use one entry for single-choice questions; multiple entries only for multi-select checkboxes.
- For free text, return one entry. Short factual fields get a short value; essay questions get 80-150 words in a
  sincere, specific, first-person voice, tied to the company and role when the job description allows it.
- If you cannot answer well from the information you have, set confident=false.
"""


class Claude:
    def __init__(self, cfg: dict, resume: str):
        self.client = anthropic.Anthropic()
        self.model = cfg["claude"].get("model", "claude-opus-5-5")
        self.disabled = False
        p = dict(cfg["profile"])
        p.pop("resume_pdf", None)
        self.system = [
            {
                "type": "text",
                "text": f"{RULES}\n<applicant_profile>\n{json.dumps(p, indent=1)}\n</applicant_profile>\n"
                f"<resume>\n{resume or '(not provided)'}\n</resume>",
                "cache_control": {"type": "ephemeral"},
            }
        ]

    def _call(self, prompt: str, effort: str, schema: dict | None = None) -> str | None:
        if self.disabled:
            return None
        output_config: dict = {"effort": effort}
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        try:
            resp = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=self.system,
                messages=[{"role": "user", "content": prompt}],
                output_config=output_config,
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.AuthenticationError:
            print("[claude] API key missing or invalid; turning Claude off for the rest of this run")
            self.disabled = True
            return None
        except anthropic.RateLimitError:
            print("[claude] rate limited; leaving this field for you")
            return None
        except anthropic.APIStatusError as e:
            print(f"[claude] API error {e.status_code}: {e.message}")
            return None
        except anthropic.APIConnectionError:
            print("[claude] network error")
            return None
        except Exception as e:  # e.g. no credentials configured at all
            print(f"[claude] unavailable ({e}); turning Claude off for the rest of this run")
            self.disabled = True
            return None
        if resp.stop_reason in ("refusal", "max_tokens"):
            return None
        return next((b.text for b in resp.content if b.type == "text"), None)

    def answer(self, question: str, options: list[str] | None, multi: bool, job: dict, jd: str):
        """Returns (answers list, confident) or (None, False)."""
        kind = "multi-select (choose all that apply)" if multi else "single choice" if options else "free text"
        prompt = (
            f"Company: {job['company']}\nRole: {job['title']}\n"
            f"<job_description>\n{jd[:12000]}\n</job_description>\n\n"
            f"Form question ({kind}): {question}\n"
            + (f"Options: {json.dumps(options)}\n" if options else "")
        )
        text = self._call(prompt, "low", ANSWER_SCHEMA)
        if not text:
            return None, False
        data = json.loads(text)
        ans = [a for a in data["answers"] if a.strip()]
        if options:
            ans = [a for a in ans if a in options]
        return (ans or None), bool(data["confident"] and ans)

    def cover_letter(self, job: dict, jd: str, fit: list[str] | None = None) -> str | None:
        prompt = (
            f"Write a cover letter for the {job['title']} internship at {job['company']}.\n"
            f"<job_description>\n{jd[:15000]}\n</job_description>\n"
            "250-350 words, plain text, no placeholders, no date/address header. Start with 'Dear Hiring Team,' and "
            "end with the applicant's name. Be concrete: connect 2-3 real items from the resume and profile to this role."
        )
        if fit:
            prompt += (
                f"\nThe description mentions {', '.join(fit)}. Where the applicant has real hands-on experience with "
                "these, lead with it."
            )
        return self._call(prompt, "medium")
```

## `applier/runner.py`

```python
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
```

## `applier/db.py`

```python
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
```

## `applier/cli.py`

```python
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
```

## `applier/config.py`

```python
from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def load(path: str | Path = ROOT / "config.yaml") -> dict:
    path = Path(path)
    if not path.exists():
        raise SystemExit(f"{path} not found. Run `python -m applier init` and edit it first.")
    cfg = yaml.safe_load(path.read_text()) or {}
    for key in ("profile", "answers", "search", "apply", "claude"):
        cfg.setdefault(key, {})
    resume = cfg["profile"].get("resume_pdf")
    if resume:
        cfg["profile"]["resume_pdf"] = os.path.expanduser(resume)
    DATA.mkdir(exist_ok=True)
    return cfg


def resume_text(cfg: dict) -> str:
    """Plain text of the resume, used as context for Claude."""
    pdf = cfg["profile"].get("resume_pdf")
    if not pdf or not Path(pdf).exists():
        return ""
    try:
        from pypdf import PdfReader

        return "\n".join(p.extract_text() or "" for p in PdfReader(pdf).pages).strip()
    except Exception as e:  # unreadable PDF shouldn't stop the run
        print(f"[warn] could not read resume text: {e}")
        return ""
```
