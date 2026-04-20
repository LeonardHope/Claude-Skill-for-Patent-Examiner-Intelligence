"""§101 synthesis module — pattern extraction from overcoming amendments.

For each allowed case where §101 was overcome, OCRs the overcoming CLM
document and extracts the independent claim text (claim 1). Compares
across all cases to identify the structural pattern — what type of
limitation did successful applicants add to satisfy this examiner's
§101 threshold?

This module provides the RAW MATERIAL for Claude to synthesize into
a specific amendment suggestion. The Python side extracts and presents
the claim text; Claude (in conversation) does the qualitative analysis
of what's common across them and how to apply it to the user's claims.

The dashboard shows the extracted claim 1 text from each §101-overcoming
case so the attorney can see the pattern themselves, even without Claude.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Optional

_CACHE_DIR = Path(__file__).resolve().parent.parent / "cache" / "downloads"


def _ocr_pdf_text(pdf_path: Path) -> str:
    """OCR a PDF and return the full text."""
    try:
        from pdf2image import convert_from_path
        import pytesseract
    except ImportError:
        return ""

    try:
        images = convert_from_path(str(pdf_path), dpi=300, grayscale=True)
    except Exception:
        return ""

    texts = []
    for img in images:
        try:
            text = pytesseract.image_to_string(img, config="--oem 3 --psm 6")
            if text:
                texts.append(text.strip())
        except Exception:
            pass
    return "\n\n".join(texts)


def _extract_claim_1(full_text: str) -> Optional[str]:
    """Extract independent claim 1 from OCR'd claims text.

    Looks for "1." or "1. " at the start of a line (the claim number),
    then captures everything until the next numbered claim ("2.").
    """
    # Try to find claim 1 boundary
    # Pattern: starts with "1." (possibly preceded by whitespace)
    # Ends at "2." on its own line
    match = re.search(
        r'(?:^|\n)\s*1\.\s+(.*?)(?=\n\s*2\.\s)',
        full_text,
        re.DOTALL,
    )
    if match:
        return match.group(1).strip()

    # Fallback: try "What is claimed" block
    match = re.search(
        r'(?:What is claimed|We claim|CLAIMS).*?1\.\s+(.*?)(?=\n\s*2\.\s)',
        full_text,
        re.DOTALL | re.IGNORECASE,
    )
    if match:
        return match.group(1).strip()

    return None


def synthesize_101_patterns(verbatim_plays: dict) -> dict:
    """Extract and compare claim 1 text from §101-overcoming amendments.

    Args:
        verbatim_plays: The verbatim_plays dict from the profile.

    Returns:
        A synthesis dict with:
        - ``cases``: list of {app_number, title, claim_1_text} for each
          case where §101 was overcome and claim 1 was extractable
        - ``total_cases``: int
        - ``extraction_failures``: int
    """
    if not verbatim_plays:
        return {"cases": [], "total_cases": 0, "extraction_failures": 0}

    plays_by_basis = verbatim_plays.get("plays_by_basis", {}).get("value", {})
    section_101_plays = plays_by_basis.get("101", [])

    if not section_101_plays:
        return {"cases": [], "total_cases": 0, "extraction_failures": 0}

    cases = []
    failures = 0

    for play in section_101_plays:
        app_num = play.get("application_number", "")
        title = play.get("title", "")

        # Find the cached CLM PDF for this app's §101 overcoming amendment
        clm_path = _CACHE_DIR / f"{app_num}_CLM_101.pdf"
        if not clm_path.exists():
            # Try the generic CLM path
            clm_path = _CACHE_DIR / f"{app_num}_CLM.pdf"

        if not clm_path.exists():
            failures += 1
            continue

        # OCR and extract claim 1
        full_text = _ocr_pdf_text(clm_path)
        if not full_text:
            failures += 1
            continue

        claim_1 = _extract_claim_1(full_text)
        if not claim_1:
            # If we can't extract claim 1 specifically, use the first
            # ~1500 chars as a fallback (usually contains the independent claim)
            claim_1 = full_text[:1500] + "..." if len(full_text) > 1500 else full_text
            claim_1 = f"[Could not isolate claim 1 — showing first portion of claims]\n\n{claim_1}"

        cases.append({
            "application_number": app_num,
            "title": title,
            "claim_1_text": claim_1,
            "clm_date": play.get("clm_date", ""),
        })

    return {
        "cases": cases,
        "total_cases": len(cases),
        "extraction_failures": failures,
    }
