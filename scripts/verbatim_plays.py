"""Verbatim winning plays module (V2).

For each allowed case in the examiner's docket, downloads the applicant's
response (remarks + claims) that preceded the Notice of Allowance, extracts
the text via OCR, and presents the verbatim amendment language and arguments
that convinced the examiner.

This is the V2 layer: V1 tells the attorney *what type of action* worked
(amendment, interview, RCE). V2 tells them *the exact words*.

Pipeline:
1. From winning_patterns, identify the documents between last rejection
   and NOA for each allowed app
2. Download the REM (remarks/arguments) and CLM (claims) PDFs
3. OCR with Tesseract via pytesseract + pdf2image
4. Group by rejection basis overcome
5. Store in the profile dict for dashboard rendering

Dependencies:
- Tesseract OCR must be installed as a system dependency
- pytesseract, pdf2image (Python wrappers)
- poppler-utils (pdftoppm, for PDF→image conversion)

Rate limit: PDF downloads are rate-limited to 4/min by the USPTO API.
A 5-allowed-app docket (LABOGIN) takes ~5 minutes for downloads.
A 21-allowed-app docket (XIE) takes ~15 minutes.
"""

from __future__ import annotations

import sys
import time
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Optional

from scripts.uspto.download_documents import _parse_doc, fetch_all_documents
from scripts.uspto.uspto_client import get_client

# Lazy imports for OCR (not everyone will have these installed)
_pdf2image = None
_pytesseract = None

_CACHE_DIR = Path(__file__).resolve().parent.parent / "cache" / "downloads"
_REJECTION_CODES = {"CTNF", "CTFR", "CTNF2", "CTFR2"}
_ALLOWANCE_CODES = {"NOA"}
_RESPONSE_CODES = {"REM"}  # Applicant's remarks/arguments
_CLAIMS_CODES = {"CLM"}    # Amended claims (the actual allowed language)


def _ensure_ocr_deps():
    """Lazy-load OCR dependencies and verify Tesseract is installed."""
    global _pdf2image, _pytesseract
    if _pdf2image is None:
        try:
            import pdf2image as _pdf2image_mod
            import pytesseract as _pytesseract_mod
            _pdf2image = _pdf2image_mod
            _pytesseract = _pytesseract_mod
        except ImportError as e:
            raise ImportError(
                f"V2 verbatim plays require pytesseract and pdf2image. "
                f"Install with: pip install pytesseract pdf2image\n"
                f"Also requires Tesseract OCR: brew install tesseract\n"
                f"Original error: {e}"
            )
    # Verify Tesseract is accessible
    try:
        _pytesseract.get_tesseract_version()
    except Exception:
        raise RuntimeError(
            "Tesseract OCR is not installed or not on PATH. "
            "Install with: brew install tesseract"
        )


def _download_pdf(url: str, dest: Path) -> bool:
    """Download a PDF from the USPTO API. Returns True if successful."""
    if dest.exists() and dest.stat().st_size > 0:
        return True  # already cached
    dest.parent.mkdir(parents=True, exist_ok=True)
    client = get_client()
    try:
        client.download_file(url, str(dest))
        return True
    except Exception:
        return False


def _ocr_pdf(pdf_path: Path) -> str:
    """Extract text from a PDF via OCR. Returns concatenated text.

    Uses Tesseract's best LSTM engine (--oem 3) at 400 DPI with
    grayscale preprocessing for better accuracy on USPTO scans.
    """
    _ensure_ocr_deps()
    try:
        images = _pdf2image.convert_from_path(str(pdf_path), dpi=400, grayscale=True)
    except Exception as e:
        return f"[PDF conversion failed: {e}]"

    # Tesseract config: LSTM engine, assume uniform block of text
    tess_config = "--oem 3 --psm 6"

    texts = []
    for img in images:
        try:
            text = _pytesseract.image_to_string(img, config=tess_config)
            if text:
                texts.append(text.strip())
        except Exception as e:
            texts.append(f"[OCR failed on page: {e}]")

    return "\n\n".join(texts)


def _provenance(value, source_apps, source_calls, threshold, what_would_change_it):
    return {
        "value": value,
        "source_apps": source_apps,
        "source_calls": source_calls,
        "threshold": threshold,
        "what_would_change_it": what_would_change_it,
    }


def fetch_verbatim_plays(
    apps: list,
    winning_patterns: dict,
    rejection_fingerprint: dict,
    verbose: bool = False,
) -> dict:
    """Download and OCR the applicant's winning responses.

    Args:
        apps: Full app list from the profile.
        winning_patterns: The winning patterns dict (for document identification).
        rejection_fingerprint: The rejection fingerprint dict (for per_app_bases).
        verbose: Print progress to stderr.

    Returns:
        A verbatim plays dict with:
        - ``total_analyzed``: int
        - ``plays``: list of per-app play dicts with OCR'd text
        - ``plays_by_basis``: dict grouping plays by rejection basis
        - ``api_calls``: list of download call records
    """
    _ensure_ocr_deps()

    allowed_apps = [a for a in apps if a.get("status_bucket") == "allowed"]
    if not allowed_apps:
        return _empty_plays()

    per_app_bases = rejection_fingerprint.get("per_app_bases", {})
    api_calls = []
    plays = []

    total = len(allowed_apps)
    for idx, app in enumerate(allowed_apps):
        app_num = app.get("application_number", "")
        if not app_num:
            continue

        if verbose:
            print(
                f"  [verbatim plays] {idx + 1}/{total}: {app_num}",
                file=sys.stderr, flush=True,
            )

        # Fetch the document list for this app
        call_start = time.time()
        try:
            raw_docs = fetch_all_documents(app_num)
        except Exception as e:
            api_calls.append({
                "call": f"fetch_all_documents({app_num})",
                "duration_s": round(time.time() - call_start, 3),
                "error": str(e),
            })
            continue

        api_calls.append({
            "call": f"fetch_all_documents({app_num})",
            "duration_s": round(time.time() - call_start, 3),
            "returned": len(raw_docs),
        })

        parsed = [_parse_doc(d) for d in raw_docs]
        parsed.sort(key=lambda d: d.get("date", "") or "")

        # Find last rejection and NOA
        last_rej_idx = None
        noa_idx = None
        for i, d in enumerate(parsed):
            if d["code"] in _REJECTION_CODES:
                last_rej_idx = i
            if d["code"] in _ALLOWANCE_CODES:
                noa_idx = i

        if last_rej_idx is None or noa_idx is None or noa_idx <= last_rej_idx:
            # No clear rejection→allowance sequence (first-action allowance
            # or unusual prosecution history). Skip.
            plays.append({
                "application_number": app_num,
                "title": app.get("title", ""),
                "bases_overcome": sorted(per_app_bases.get(app_num, [])),
                "remarks_text": None,
                "status": "no_rejection_sequence",
            })
            continue

        # Find the REM and CLM documents between last rejection and NOA
        between = parsed[last_rej_idx + 1:noa_idx]
        rem_docs = [d for d in between if d["code"] in _RESPONSE_CODES and d["download_url"]]
        clm_docs = [d for d in between if d["code"] in _CLAIMS_CODES and d["download_url"]]

        if not rem_docs and not clm_docs:
            plays.append({
                "application_number": app_num,
                "title": app.get("title", ""),
                "bases_overcome": sorted(per_app_bases.get(app_num, [])),
                "claims_text": None,
                "remarks_text": None,
                "status": "no_response_documents",
            })
            continue

        # Download and OCR the CLM (claims) document — this is the
        # primary deliverable: the actual claim language that was allowed
        claims_text = None
        if clm_docs:
            clm_doc = clm_docs[-1]
            clm_path = _CACHE_DIR / f"{app_num}_CLM.pdf"
            dl_start = time.time()
            success = _download_pdf(clm_doc["download_url"], clm_path)
            api_calls.append({
                "call": f"download_pdf({app_num}_CLM)",
                "duration_s": round(time.time() - dl_start, 3),
                "cached": clm_path.exists() and (time.time() - dl_start) < 0.1,
            })
            if success:
                claims_text = _ocr_pdf(clm_path)

        # Download and OCR the REM (remarks) document — the applicant's
        # explanation of what was changed and why
        remarks_text = None
        if rem_docs:
            rem_doc = rem_docs[-1]
            rem_path = _CACHE_DIR / f"{app_num}_REM.pdf"
            dl_start = time.time()
            success = _download_pdf(rem_doc["download_url"], rem_path)
            api_calls.append({
                "call": f"download_pdf({app_num}_REM)",
                "duration_s": round(time.time() - dl_start, 3),
                "cached": rem_path.exists() and (time.time() - dl_start) < 0.1,
            })
            if success:
                remarks_text = _ocr_pdf(rem_path)

        response_date = ""
        if clm_docs:
            response_date = (clm_docs[-1].get("date", "") or "")[:10]
        elif rem_docs:
            response_date = (rem_docs[-1].get("date", "") or "")[:10]

        plays.append({
            "application_number": app_num,
            "title": app.get("title", ""),
            "bases_overcome": sorted(per_app_bases.get(app_num, [])),
            "claims_text": claims_text,
            "remarks_text": remarks_text,
            "status": "ok" if (claims_text or remarks_text) else "ocr_failed",
            "response_date": response_date,
        })

    # Group by rejection basis
    plays_by_basis: dict[str, list] = defaultdict(list)
    for p in plays:
        if p["status"] == "ok" and (p.get("claims_text") or p.get("remarks_text")):
            for basis in p.get("bases_overcome", []):
                plays_by_basis[basis].append({
                    "application_number": p["application_number"],
                    "title": p["title"],
                    "claims_text": p.get("claims_text", "")[:5000] if p.get("claims_text") else None,
                    "remarks_excerpt": p.get("remarks_text", "")[:3000] if p.get("remarks_text") else None,
                    "response_date": p.get("response_date", ""),
                })

    canonical_call = f"download+OCR winning responses for {total} allowed apps"

    return {
        "total_analyzed": len(plays),
        "plays": plays,
        "plays_by_basis": _provenance(
            value={k: v for k, v in plays_by_basis.items()},
            source_apps=[p["application_number"] for p in plays if p["status"] == "ok"],
            source_calls=[canonical_call],
            threshold=(
                "For each allowed app with a rejection→allowance sequence, "
                "download the applicant's remarks (REM document) filed between "
                "the last rejecting OA and the NOA, OCR the PDF with Tesseract, "
                "and group the extracted text by the rejection bases that were "
                "on the case. The excerpt is the first ~3000 characters of the "
                "OCR'd remarks — enough to capture the key arguments and "
                "amendment summary."
            ),
            what_would_change_it=(
                "New allowances; different winning responses; improved OCR quality."
            ),
        ),
        "successful_extractions": sum(1 for p in plays if p["status"] == "ok"),
        "api_calls": api_calls,
    }


def _empty_plays() -> dict:
    return {
        "total_analyzed": 0,
        "plays": [],
        "plays_by_basis": _provenance({}, [], [], "no allowed apps", ""),
        "successful_extractions": 0,
        "api_calls": [],
    }
