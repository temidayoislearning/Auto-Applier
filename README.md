# Internship Applier

Finds internship postings that match your filters and fills out the applications for you.
By default you check each form and click submit yourself. An optional mode submits on its own.

## How it works

1. **Discover**: pulls about 17k postings from the community-maintained
   [SimplifyJobs internship list](https://github.com/SimplifyJobs/Summer2026-Internships), then filters them by
   term, category, title keywords, US-only, location, sponsorship and posting age.
2. **Queue**: postings on **Greenhouse, Lever and Ashby** (about 20% of listings) are queued for the bot.
   Workday, company career sites and similar need an account per company, so those are tracked as `manual`.
3. **Apply**: opens each posting in Chromium and scans every form field. Each field's question is answered in this order:
   1. your `profile` (name, email, school, LinkedIn…)
   2. your fixed `answers:` regex table (work authorization, sponsorship, EEO…)
   3. answers you've already approved on past applications
   4. **Claude**, for essays and other questions it can answer from your resume. It is told never to invent
      facts and never to guess eligibility or legal questions.
   Your resume gets uploaded. A tailored cover letter is written only when the form asks for one.
4. **Review**: the terminal lists every filled value and its source, and flags anything still blank.
   You check the form in the browser, then press Enter once you've submitted it, or `b` for the bot to click submit.
5. **Track**: everything goes in `data/applier.db`, along with a screenshot and JSON log for each application.

## Setup

```bash
pip install -r requirements.txt
playwright install chromium
export ANTHROPIC_API_KEY=sk-ant-...      # or `ant auth login`
python -m applier init                   # creates config.yaml; edit it
```

## Usage

```bash
python -m applier discover                 # fetch new matching postings
python -m applier list                     # see what's queued / manual / applied
python -m applier list --status manual --urls   # links you need to apply to by hand
python -m applier apply --dry-run --limit 3     # fill forms, never submit (try this first)
python -m applier apply --limit 10              # fill + you review and submit
python -m applier apply --auto-submit           # bot submits when every field is answered
python -m applier apply --id fc6955f6           # one specific posting
python -m applier mark bfe76672 applied         # record a manual application
python -m applier export                        # data/applications.csv
```

## Notes

- `daily_limit` (default 15) caps submissions per 24 hours. Fewer, well-matched applications beat volume.
- Auto-submit still stops for review if any field is unanswered or Claude was unsure.
  If no "thank you" confirmation shows up (for example a CAPTCHA appeared), the posting is marked `needs_review`.
- The browser profile is kept in `data/browser-profile`, so logins and cookies carry over between runs.
- `config.yaml` and `data/` are git-ignored because they hold your personal info.
- You are responsible for every application submitted in your name. Read them.
