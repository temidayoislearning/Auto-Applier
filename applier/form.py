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
