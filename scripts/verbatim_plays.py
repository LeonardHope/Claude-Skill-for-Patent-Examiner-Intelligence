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
from scripts.uspto.office_actions_search import search_rejections
from scripts.uspto.uspto_client import get_client
from scripts.rejection_fingerprint import _extract_rejection_bases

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


def _pdf_to_images_base64(pdf_path: Path, max_pages: int = 3, dpi: int = 150) -> list:
    """Convert a PDF's first N pages to base64-encoded JPEG images.

    Returns a list of base64 strings (without the data URI prefix).
    The dashboard template wraps these in <img> tags with data URIs.

    Using images instead of OCR gives the attorney the exact document
    as filed — zero OCR quality issues. 150 DPI is readable on screen
    while keeping file size manageable (~80-120 KB per page).
    """
    _ensure_ocr_deps()
    import io
    import base64

    try:
        images = _pdf2image.convert_from_path(
            str(pdf_path), dpi=dpi, first_page=1,
            last_page=max_pages,
        )
    except Exception:
        return []

    result = []
    for img in images:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=75)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        result.append(b64)
    return result


def _ocr_pdf(pdf_path: Path) -> str:
    """Extract text from a PDF via OCR. Used as fallback/supplement."""
    _ensure_ocr_deps()
    try:
        images = _pdf2image.convert_from_path(str(pdf_path), dpi=400, grayscale=True)
    except Exception as e:
        return f"[PDF conversion failed: {e}]"
    tess_config = "--oem 3 --psm 6"
    texts = []
    for img in images:
        try:
            text = _pytesseract.image_to_string(img, config=tess_config)
            if text:
                texts.append(text.strip())
        except Exception:
            pass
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
    max_101_examples: int = 10,
) -> dict:
    """Download and OCR the applicant's winning responses.

    Args:
        apps: Full app list from the profile.
        winning_patterns: The winning patterns dict (for document identification).
        rejection_fingerprint: The rejection fingerprint dict (for per_app_bases).
        verbose: Print progress to stderr.
        max_101_examples: Maximum number of §101-overcoming amendments to
            retrieve. Only allowed apps that had §101 rejections are
            candidates; they're sorted most-recent-first and capped at
            this limit. Set to 0 for unlimited.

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

    # Only process allowed apps that had §101 rejections — the only
    # basis we track verbatim amendments for. Sort most-recent first
    # (most relevant to the user's current prosecution), then cap.
    allowed_apps = [
        a for a in allowed_apps
        if "101" in per_app_bases.get(a.get("application_number", ""), [])
    ]
    allowed_apps.sort(
        key=lambda a: a.get("filing_date", "") or "", reverse=True,
    )
    if max_101_examples > 0:
        allowed_apps = allowed_apps[:max_101_examples]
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

        # ── Build per-OA rejection basis timeline from DSAPI ─────
        # This tells us which §-bases were asserted on each OA, so we
        # can find the TRANSITION POINT where each basis was dropped.
        try:
            rej_resp = search_rejections(application_number=app_num, rows=100)
            rej_docs = rej_resp.get("response", {}).get("docs", []) if isinstance(rej_resp, dict) else []
        except Exception:
            rej_docs = []

        api_calls.append({"call": f"search_rejections({app_num})", "returned": len(rej_docs)})

        # Group rejection records by submissionDate → set of bases per OA
        oa_basis_map: dict[str, set] = defaultdict(set)
        for rd in rej_docs:
            sd = (rd.get("submissionDate", "") or "")[:10]
            if sd:
                for b in _extract_rejection_bases(rd):
                    oa_basis_map[sd].add(b)

        oa_dates = sorted(oa_basis_map.keys())

        # Find the NOA in the file wrapper
        noa_date = None
        for d in parsed:
            if d["code"] in _ALLOWANCE_CODES:
                noa_date = (d.get("date", "") or "")[:10]

        if not oa_dates or not noa_date:
            plays.append({
                "application_number": app_num,
                "title": app.get("title", ""),
                "basis_amendments": {},
                "status": "no_rejection_data",
            })
            continue

        # ── For each basis, find the overcoming response ──────────
        # The overcoming response for a given basis is the CLM document
        # filed between:
        #   (a) the LAST OA that had this basis, and
        #   (b) the FIRST OA that DOESN'T have this basis
        #       (or the NOA if the basis persisted through all OAs)
        # Only track §101 — overcoming §102/§103/§112 is case-specific
        # (depends on the specific prior art or claim language), so it's
        # not transferable insight for other cases. §101 is different:
        # the examiner's threshold for "practical application" or
        # "significantly more" is examiner-specific and transferable.
        all_bases = set()
        for bases in oa_basis_map.values():
            all_bases |= bases
        all_bases = all_bases & {"101"}  # §101 only

        basis_amendments: dict[str, dict] = {}
        for basis in sorted(all_bases):
            # Find the last OA that asserted this basis
            last_oa_with = None
            for d in oa_dates:
                if basis in oa_basis_map[d]:
                    last_oa_with = d

            # Find the first OA AFTER last_oa_with that doesn't have it
            first_oa_without = None
            past_last = False
            for d in oa_dates:
                if d == last_oa_with:
                    past_last = True
                    continue
                if past_last and basis not in oa_basis_map[d]:
                    first_oa_without = d
                    break

            # The overcoming response window:
            window_start = last_oa_with
            window_end = first_oa_without or noa_date

            # Find CLM documents in the file wrapper within this window
            clm_candidates = []
            for d in parsed:
                d_date = (d.get("date", "") or "")[:10]
                if d_date and d_date > window_start and d_date <= window_end:
                    if d["code"] in _CLAIMS_CODES and d["download_url"]:
                        clm_candidates.append(d)

            if not clm_candidates:
                basis_amendments[basis] = {
                    "status": "no_clm_found",
                    "window": f"{window_start} → {window_end}",
                }
                continue

            # Download the CLM and convert to page images
            clm_doc = clm_candidates[0]  # earliest CLM in the window
            clm_path = _CACHE_DIR / f"{app_num}_CLM_{basis}.pdf"

            dl_start = time.time()
            success = _download_pdf(clm_doc["download_url"], clm_path)
            api_calls.append({
                "call": f"download_pdf({app_num}_CLM_§{basis})",
                "duration_s": round(time.time() - dl_start, 3),
            })

            if not success:
                basis_amendments[basis] = {"status": "download_failed"}
                continue

            page_images = _pdf_to_images_base64(clm_path, max_pages=4, dpi=150)

            basis_amendments[basis] = {
                "status": "ok",
                "clm_date": (clm_doc.get("date", "") or "")[:10],
                "window": f"{window_start} → {window_end}",
                "page_images": page_images,
                "page_count": len(page_images),
            }

        plays.append({
            "application_number": app_num,
            "title": app.get("title", ""),
            "basis_amendments": basis_amendments,
            "status": "ok" if any(
                ba.get("status") == "ok" for ba in basis_amendments.values()
            ) else "no_amendments_found",
        })

    # Group by rejection basis for the dashboard
    plays_by_basis: dict[str, list] = defaultdict(list)
    for p in plays:
        for basis, ba in p.get("basis_amendments", {}).items():
            if ba.get("status") == "ok" and ba.get("page_images"):
                plays_by_basis[basis].append({
                    "application_number": p["application_number"],
                    "title": p["title"],
                    "clm_date": ba.get("clm_date", ""),
                    "window": ba.get("window", ""),
                    "page_images": ba["page_images"],
                    "page_count": ba["page_count"],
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
