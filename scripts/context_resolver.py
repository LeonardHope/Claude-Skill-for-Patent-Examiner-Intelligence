"""Resolve a USPTO application number to examiner + art unit + metadata.

Implements Path A of DESIGN.md's dual-path context resolution: the app
number is provided and the case is publicly accessible via ODP.

Paths B and C (app not accessible / no app number given) are handled by
Claude in the conversation, not by Python — so this module only implements
Path A.
"""

from __future__ import annotations

from scripts.uspto.file_wrapper import get_application


def resolve_from_app(application_number: str) -> dict | None:
    """Resolve an application number to its examiner and metadata.

    Args:
        application_number: Serial number in any common format
            (e.g. '18/345,850', '18345850', '18 345 850').

    Returns:
        A dict with keys:
            - application_number (canonicalized)
            - examiner (examinerNameText)
            - art_unit (groupArtUnitNumber)
            - title (inventionTitle)
            - status (applicationStatusDescriptionText)
            - filing_date
            - cpc (list of CPC classifications)

        Or None if the application is not publicly accessible (404,
        pre-publication, nonpublication request) or is missing the
        examiner / art unit fields. Callers should fall back to asking
        the user for the examiner name and art unit directly.
    """
    try:
        data = get_application(application_number)
    except Exception:
        return None

    # get_application may return either a wrapper dict or a single-app
    # dict depending on the API response shape. Handle both.
    bags = data.get("patentFileWrapperDataBag", []) if isinstance(data, dict) else []
    if bags:
        app = bags[0]
    elif isinstance(data, dict) and "applicationMetaData" in data:
        app = data
    else:
        return None

    meta = app.get("applicationMetaData", {})
    examiner = (meta.get("examinerNameText") or "").strip()
    art_unit = (meta.get("groupArtUnitNumber") or "").strip()
    if not examiner or not art_unit:
        return None

    return {
        "application_number": app.get("applicationNumberText", application_number),
        "examiner": examiner,
        "art_unit": art_unit,
        "title": meta.get("inventionTitle", ""),
        "status": meta.get("applicationStatusDescriptionText", ""),
        "filing_date": meta.get("filingDate", ""),
        "cpc": sorted({str(c) for c in meta.get("cpcClassificationBag", []) if c}),
    }
