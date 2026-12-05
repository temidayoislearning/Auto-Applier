# Internship Applier

Finds internship postings that match your filters and fills out the applications for you.
By default you check each form and click submit yourself. An optional mode submits on its own.

## How it works

1. **Discover**: pulls about 18k postings from the community-maintained
   [SimplifyJobs internship list](https://github.com/SimplifyJobs/Summer2026-Internships). Hard filters drop
   postings outside your term, outside the US, older than your cutoff, or open only to Master's/PhD students.
2. **Rank**: every remaining title is scored by the `priorities` groups in `config.yaml`
   (default: robotics > embedded/hardware > prototyping/test > medical devices > physics/STEM/research > software).
   Bonuses go to software roles that touch robotics, sensors or devices, to titles aimed at first/second-years,
   and to NJ/NY locations. `apply` works through the queue highest score first.
   Postings on **Greenhouse, Lever and Ashby** are queued for the bot. Workday, company career sites and similar
   need an account per company, so those are tracked as `manual`.
3. **Research**: also pulls every NSF **REU site** (paid summer research programs at universities, many open
   to first-years) running that summer, ranks them by field (robotics, physics, engineering, CS), and saves
   them as `research` with the program director's contact. You apply to these yourself, usually through
   NSF ETAP (etap.nsf.gov), with a personal statement and recommendation letters.
4. **Apply**: opens each posting in Chromium and scans every form field. Each field's question is answered in this order:
   1. your `profile` (name, email, school, LinkedIn…)
   2. your fixed `answers:` regex table (work authorization, sponsorship, EEO…)
   3. answers you've already approved on past applications
   4. **Claude**, for essays and other questions it can answer from your resume. It is told never to invent
      facts and never to guess eligibility or legal questions.
   Your resume gets uploaded. A tailored cover letter is written only when the form asks for one.
   The job description is checked for your `fit_keywords` (prototyping, motor control, sensors, CAD...).
   Matches are printed, and the cover letter leads with your hands-on experience in them. Describe that
   experience (projects, tools, what you built) in `profile.extra_context` so Claude can use it.
5. **Review**: the terminal lists every filled value and its source, and flags anything still blank.
   You check the form in the browser, then press Enter once you've submitted it, or `b` for the bot to click submit.
6. **Track**: everything goes in `data/applier.db`, along with a screenshot and JSON log for each application.

## Setup

```bash
pip install -r requirements.txt
playwright install chromium
export ANTHROPIC_API_KEY=sk-ant-...      # or `ant auth login`
python -m applier init                   # creates config.yaml and cover_letter.txt; edit both
```

## Running without an API key

Claude is optional. Set `claude: enabled: false` in `config.yaml` (or leave it on: with no valid key
the tool turns Claude off with a warning and carries on).

- Everything except essay answers and tailored cover letters works the same.
- **Cover letters** come from `cover_letter.txt` (`init` creates a starter). Write it once and use
  `{company}`, `{role}`, `{name}`, `{school}`, `{major}` and `{date}`, which get filled in per application.
  The tool won't use it until you've replaced the `[bracketed instructions]`.
- **Essay questions** are answered from the commented examples in `answers:` in `config.yaml` when the
  question matches. Anything else is left blank and flagged so you can write it in the browser before submitting.

## Usage

```bash
python -m applier discover                 # fetch new matching postings
python -m applier list                     # everything, highest priority first
python -m applier list --status queued     # what the bot will fill, in order
python -m applier list --status research --urls   # REU research programs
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
