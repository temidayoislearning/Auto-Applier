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
