"""Winning patterns module — what worked to get allowed.

For each allowed app in the examiner's docket, fetches the file wrapper
document list and reconstructs the prosecution sequence between the last
rejecting office action and the Notice of Allowance. Classifies the
"winning move" that preceded each allowance:

- **Amendment after non-final** — applicant filed an amendment (A...) in
  response to a non-final rejection (CTNF)
- **Amendment after final** — applicant filed a response after final
  rejection (A.NE) that the examiner accepted
- **Interview** — an interview summary (INTV) appears between the last
  rejection and the NOA
- **RCE** — a request for continued examination was filed before the
  NOA (detected via RCE document code or status string)
- **Argument only** — applicant filed remarks (REM) without new claims
  (CLM) in the winning response

Cross-references with the rejection fingerprint to break down winning
patterns by §-type: "for cases where §101 was asserted, what pattern
preceded allowance?"

Only fetches file wrapper documents for ALLOWED apps (not the full
docket), so the API cost is proportional to the allowance rate. For
LABOGIN with 5 allowed apps, that's ~5 extra API calls. For XIE with
21 allowed apps, ~21 extra calls. Fast.
"""

from __future__ import annotations

import sys
import time
from collections import Counter, defaultdict
from typing import Optional

from scripts.uspto.file_wrapper import get_application_documents


# ── Provenance helper ────────────────────────────────────────────────

def _provenance(value, source_apps, source_calls, threshold, what_would_change_it):
    return {
        "value": value,
        "source_apps": source_apps,
        "source_calls": source_calls,
        "threshold": threshold,
        "what_would_change_it": what_would_change_it,
    }


# ── Document code classification ─────────────────────────────────────

# Examiner rejections
_REJECTION_CODES = {"CTNF", "CTFR", "CTNF2", "CTFR2"}
# Notice of Allowance
_ALLOWANCE_CODES = {"NOA"}
# Applicant amendments / responses (modern AMSB; legacy A..., A.NE, etc.)
_AMENDMENT_CODES = {
    "A...", "A.11", "A.14", "A.NE", "A.NA", "AMEND",
    "AB", "ABN", "AMSB", "AAFAM", "ANE.I",
}
# Claims filed (indicates amendment changed claims, not just arguments)
_CLAIMS_CODES = {"CLM", "CLAIMS"}
# Applicant arguments/remarks only
_REMARKS_CODES = {"REM"}
# Interview events — EXIN is the modern Examiner Interview Summary code,
# APIN is the Applicant Interview Summary. Older legacy codes kept for
# backward compatibility on historical apps.
_INTERVIEW_CODES = {
    "EXIN", "APIN", "INT.SUM", "INTSUM",
    "INTV", "INTP", "INTR", "INTW",
}
# RCE — RCEX is the modern code, N570 is legacy
_RCE_CODES = {"RCE", "RCEX", "RCE.REQ", "N570"}
# AFCP 2.0
_AFCP_CODES = {"AFCP", "AFCP2"}


def _classify_winning_pattern(docs_between: list, all_docs: list) -> dict:
    """Given the documents between the last rejection and the NOA,
    classify what the applicant did to win.

    Returns a dict with boolean flags for each pattern type, plus an
    ``rce_count`` computed from ALL docs in the file wrapper (not just
    those between last rejection and NOA, since RCEs can happen earlier
    in prosecution and still be relevant to the "how many RCE cycles"
    question).
    """
    codes = {d.get("documentCode", "") for d in docs_between}
    directions = {d.get("documentCode", ""): d.get("directionCategory", "") for d in docs_between}

    has_amendment = bool(codes & _AMENDMENT_CODES)
    has_claims = bool(codes & _CLAIMS_CODES)
    has_remarks = bool(codes & _REMARKS_CODES)
    has_interview = bool(codes & _INTERVIEW_CODES)
    has_rce = bool(codes & _RCE_CODES)
    has_afcp = bool(codes & _AFCP_CODES)
    has_after_final = "A.NE" in codes or "ANE.I" in codes

    # Count RCEs across the ENTIRE prosecution history, not just the
    # winning segment — the attorney wants to know total RCE cycles to
    # reach allowance, including earlier RCEs that didn't immediately
    # lead to allowance.
    rce_count = sum(
        1 for d in all_docs
        if d.get("documentCode", "") in _RCE_CODES
    )

    # Classify the primary winning move
    if has_interview and has_claims:
        primary = "interview + amendment"
    elif has_interview and not has_claims:
        primary = "interview"
    elif has_after_final and has_claims:
        primary = "after-final amendment"
    elif has_rce and has_claims:
        primary = "RCE + amendment"
    elif has_rce:
        primary = "RCE"
    elif has_afcp:
        primary = "AFCP 2.0"
    elif has_claims:
        primary = "amendment"
    elif has_remarks and not has_claims:
        primary = "argument only"
    else:
        primary = "unknown"

    return {
        "primary": primary,
        "had_amendment": has_amendment,
        "had_claims_change": has_claims,
        "had_remarks": has_remarks,
        "had_interview": has_interview,
        "had_rce": has_rce,
        "had_afcp": has_afcp,
        "had_after_final": has_after_final,
        "rce_count": rce_count,
    }


# ── Main entry point ─────────────────────────────────────────────────

def fetch_winning_patterns(
    apps: list,
    rejection_fingerprint: dict,
    verbose: bool = False,
) -> dict:
    """Analyze what applicants did to get allowed by this examiner.

    Only fetches file wrapper documents for ALLOWED apps, so the API
    cost is proportional to the examiner's allowance rate (typically
    5-30 extra calls).

    Args:
        apps: Full app list from the profile.
        rejection_fingerprint: The rejection fingerprint dict (for
            per-app rejection basis data).
        verbose: Print progress to stderr.

    Returns:
        A winning patterns dict with provenance-wrapped metrics.
    """
    allowed_apps = [a for a in apps if a.get("status_bucket") == "allowed"]
    if not allowed_apps:
        return _empty_patterns()

    per_app_rej = rejection_fingerprint.get("per_app_rejection_count", {})
    api_calls = []
    patterns = []
    apps_analyzed = []

    for idx, app in enumerate(allowed_apps):
        app_num = app.get("application_number", "")
        if not app_num:
            continue

        call_label = f"get_application_documents(app={app_num})"
        call_start = time.time()
        try:
            resp = get_application_documents(app_num, limit=100)
        except Exception as e:
            api_calls.append({
                "call": call_label,
                "duration_s": round(time.time() - call_start, 3),
                "error": str(e),
            })
            continue

        doc_bag = resp.get("documentBag", []) if isinstance(resp, dict) else []
        api_calls.append({
            "call": call_label,
            "duration_s": round(time.time() - call_start, 3),
            "returned": len(doc_bag),
        })

        if not doc_bag:
            continue

        # Sort documents by officialDate (earliest first)
        sorted_docs = sorted(
            doc_bag,
            key=lambda d: d.get("officialDate", "") or "",
        )

        # Find the last rejection and the NOA
        last_rejection_idx = None
        noa_idx = None
        for i, d in enumerate(sorted_docs):
            code = d.get("documentCode", "")
            if code in _REJECTION_CODES:
                last_rejection_idx = i
            if code in _ALLOWANCE_CODES:
                noa_idx = i

        # Always compute total RCE count across prosecution history
        total_rce_count = sum(
            1 for d in sorted_docs
            if d.get("documentCode", "") in _RCE_CODES
        )

        if last_rejection_idx is not None and noa_idx is not None and noa_idx > last_rejection_idx:
            # Documents between the last rejection and the NOA
            between = sorted_docs[last_rejection_idx + 1:noa_idx]
            pattern = _classify_winning_pattern(between, sorted_docs)
        elif noa_idx is not None and last_rejection_idx is None:
            # NOA without any rejection = first-action allowance
            pattern = {
                "primary": "first-action allowance",
                "had_amendment": False,
                "had_claims_change": False,
                "had_remarks": False,
                "had_interview": False,
                "had_rce": False,
                "had_afcp": False,
                "had_after_final": False,
                "rce_count": total_rce_count,
            }
        else:
            pattern = {
                "primary": "unknown",
                "had_amendment": False,
                "had_claims_change": False,
                "had_remarks": False,
                "had_interview": False,
                "had_rce": False,
                "had_afcp": False,
                "had_after_final": False,
                "rce_count": total_rce_count,
            }

        patterns.append({
            "application_number": app_num,
            "title": app.get("title", ""),
            "pattern": pattern,
            "had_rejections": app_num in per_app_rej,
            "total_docs": len(doc_bag),
        })
        apps_analyzed.append(app_num)

        if verbose and (idx + 1) % 10 == 0:
            print(
                f"  [winning patterns] {idx + 1}/{len(allowed_apps)} allowed apps analyzed",
                file=sys.stderr, flush=True,
            )

    # Aggregate
    primary_counts = Counter(p["pattern"]["primary"] for p in patterns)
    interview_rate = sum(1 for p in patterns if p["pattern"]["had_interview"]) / len(patterns) if patterns else 0
    claims_change_rate = sum(1 for p in patterns if p["pattern"]["had_claims_change"]) / len(patterns) if patterns else 0

    # RCE metrics — how many RCE cycles does it typically take to reach
    # allowance with this examiner? Counts RCE doc codes across each app's
    # full prosecution history, not just the winning segment.
    rce_counts = [p["pattern"].get("rce_count", 0) for p in patterns]
    avg_rces_allowed = (sum(rce_counts) / len(rce_counts)) if rce_counts else 0.0
    rce_histogram_allowed: Counter = Counter()
    for c in rce_counts:
        bucket = "3+" if c >= 3 else str(c)
        rce_histogram_allowed[bucket] += 1
    apps_requiring_rce = sum(1 for c in rce_counts if c >= 1)
    rce_required_rate = apps_requiring_rce / len(rce_counts) if rce_counts else 0.0

    # Per-basis winning pattern breakdown: for each §-type, how did
    # allowed apps that faced that rejection type get to allowance?
    per_app_bases = rejection_fingerprint.get("per_app_bases", {})
    basis_breakdown: dict[str, dict] = {}
    for basis in ("101", "102", "103", "112", "DP"):
        # Find allowed apps that had this basis in their rejection history
        basis_patterns = [
            p for p in patterns
            if basis in per_app_bases.get(p["application_number"], [])
        ]
        if not basis_patterns:
            continue
        basis_rce_counts = [p["pattern"].get("rce_count", 0) for p in basis_patterns]
        basis_breakdown[basis] = {
            "total": len(basis_patterns),
            "pattern_distribution": dict(Counter(
                p["pattern"]["primary"] for p in basis_patterns
            )),
            "interview_rate": (
                sum(1 for p in basis_patterns if p["pattern"]["had_interview"])
                / len(basis_patterns)
            ),
            "claims_change_rate": (
                sum(1 for p in basis_patterns if p["pattern"]["had_claims_change"])
                / len(basis_patterns)
            ),
            "avg_rces": (
                sum(basis_rce_counts) / len(basis_rce_counts)
                if basis_rce_counts else 0.0
            ),
            "apps": [p["application_number"] for p in basis_patterns],
        }

    canonical_call = f"get_application_documents(per allowed app, {len(allowed_apps)} apps)"

    return {
        "total_allowed_analyzed": len(patterns),
        "patterns": patterns,
        "primary_pattern_distribution": _provenance(
            value=dict(primary_counts),
            source_apps=apps_analyzed,
            source_calls=[canonical_call],
            threshold=(
                "For each allowed app, fetch the file wrapper document list, "
                "find the documents between the last rejecting OA and the "
                "Notice of Allowance, and classify the winning move based on "
                "document codes (amendment, interview, RCE, after-final, "
                "argument-only, AFCP, or first-action allowance)."
            ),
            what_would_change_it=(
                "New allowances with different winning patterns; changes to "
                "previously-allowed cases (rare but possible via withdrawal "
                "of allowance)."
            ),
        ),
        "basis_breakdown": _provenance(
            value=basis_breakdown,
            source_apps=apps_analyzed,
            source_calls=[canonical_call],
            threshold=(
                "For each rejection basis (§101/§102/§103/§112/DP), find "
                "allowed apps that had that basis in their rejection history "
                "(from per_app_bases in the rejection fingerprint), and "
                "report the winning pattern distribution. This answers: "
                "'For cases where this examiner asserted §101, what did "
                "applicants do to get allowed?'"
            ),
            what_would_change_it="New allowances involving different rejection bases.",
        ),
        "interview_rate_in_allowed": _provenance(
            value=interview_rate,
            source_apps=apps_analyzed,
            source_calls=[canonical_call],
            threshold=(
                f"Fraction of allowed apps where an interview document (INTV) "
                f"appeared between the last rejection and the NOA "
                f"({sum(1 for p in patterns if p['pattern']['had_interview'])} "
                f"of {len(patterns)})."
            ),
            what_would_change_it="New allowances with or without interviews.",
        ),
        "claims_change_rate_in_allowed": _provenance(
            value=claims_change_rate,
            source_apps=apps_analyzed,
            source_calls=[canonical_call],
            threshold=(
                f"Fraction of allowed apps where a claims filing (CLM) "
                f"appeared between the last rejection and the NOA "
                f"({sum(1 for p in patterns if p['pattern']['had_claims_change'])} "
                f"of {len(patterns)}). High = amendments were needed for "
                f"allowance. Low = argument-only responses worked."
            ),
            what_would_change_it="New allowances with or without claim changes.",
        ),
        "avg_rces_to_allowance": _provenance(
            value=avg_rces_allowed,
            source_apps=apps_analyzed,
            source_calls=[canonical_call],
            threshold=(
                f"Average count of RCE document codes (RCEX, RCE, N570) in "
                f"the file wrapper of each allowed app, across {len(rce_counts)} "
                f"allowed cases. Measures how many RCE cycles applicants "
                f"typically file to reach allowance. Includes RCEs filed "
                f"earlier in prosecution, not just the one preceding the "
                f"winning response."
            ),
            what_would_change_it=(
                "New allowances with different RCE counts; applicants "
                "filing RCEs on existing pending cases that later allow."
            ),
        ),
        "rce_histogram_allowed": _provenance(
            value=dict(rce_histogram_allowed),
            source_apps=apps_analyzed,
            source_calls=[canonical_call],
            threshold=(
                "Bucketed count of RCEs per allowed app: 0 = no RCE, 1 = "
                "one RCE, 2 = two, 3+ = three or more. Tells the attorney "
                "how many RCE cycles to budget for with this examiner."
            ),
            what_would_change_it="New allowances with different RCE counts.",
        ),
        "rce_required_rate_in_allowed": _provenance(
            value=rce_required_rate,
            source_apps=apps_analyzed,
            source_calls=[canonical_call],
            threshold=(
                f"Fraction of allowed apps that required at least one RCE "
                f"({apps_requiring_rce} of {len(rce_counts)}). High rate = "
                f"RCEs are a standard step with this examiner; low rate = "
                f"most allowances happen without RCE."
            ),
            what_would_change_it="Shift in how often RCEs precede allowances.",
        ),
        "api_calls": api_calls,
    }


def _empty_patterns() -> dict:
    empty_prov = _provenance(
        value={}, source_apps=[], source_calls=[],
        threshold="no allowed apps in docket",
        what_would_change_it="an app being allowed",
    )
    return {
        "total_allowed_analyzed": 0,
        "patterns": [],
        "primary_pattern_distribution": empty_prov,
        "interview_rate_in_allowed": _provenance(0.0, [], [], "", ""),
        "claims_change_rate_in_allowed": _provenance(0.0, [], [], "", ""),
        "api_calls": [],
    }
