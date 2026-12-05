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
