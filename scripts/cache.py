"""Per-examiner JSON cache for profile data.

Cache key = sha256(lower(examiner_name) + '|' + art_unit + '|' + years)[:16]
Cache location: ``cache/profiles/<key>.json`` (gitignored).

A cached profile is considered fresh for 30 days by default. Older cached
profiles are returned as None by ``load()``, which triggers a re-fetch.
Incremental updates are not implemented in the thin slice — cache is
best-effort, and any error during load or save is silently ignored (we
always fall back to live fetch).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

# cache/profiles/ lives at the project root (two levels up from scripts/)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = _PROJECT_ROOT / "cache" / "profiles"


def cache_key(examiner: str, art_unit: str, years: int) -> str:
    """Generate a normalized 16-char hex cache key for a profile."""
    normalized = f"{examiner.strip().lower()}|{art_unit}|{years}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _path_for(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def load(
    examiner: str,
    art_unit: str,
    years: int,
    max_age_days: int = 30,
) -> dict | None:
    """Load a cached profile if it exists and is not older than max_age_days.

    Returns None if:
    - The cache file does not exist
    - The cache file is corrupt (JSON decode error, missing generated_at, etc.)
    - The cache file is older than ``max_age_days``

    All error conditions return None silently — callers should treat a
    None return as "no usable cache, fetch fresh."
    """
    key = cache_key(examiner, art_unit, years)
    path = _path_for(key)
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None

    generated = data.get("generated_at")
    if not generated:
        return None
    try:
        # ISO-8601 with 'Z' suffix or with explicit tz offset
        gen_time = datetime.fromisoformat(generated.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None

    age = datetime.now(timezone.utc) - gen_time
    if age.days > max_age_days:
        return None

    return data


def save(profile: dict) -> Path:
    """Save a profile dict to the cache, keyed on its (examiner, art_unit, years).

    Mutates the profile dict to set ``profile["cache_key"]`` so the caller
    knows where it landed. Creates the cache directory on demand. Any OSError
    during save is propagated to the caller — caching is best-effort but
    the caller can decide whether to treat a save failure as fatal.
    """
    examiner = profile["examiner"]
    art_unit = profile["art_unit"]
    years = profile["years"]
    key = cache_key(examiner, art_unit, years)
    profile["cache_key"] = key

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _path_for(key)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2, default=str, ensure_ascii=False)
    return path
