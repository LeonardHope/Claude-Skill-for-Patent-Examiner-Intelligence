"""Vendored USPTO ODP API client scripts.

Copied from the USPTO Claude Skill
(https://github.com/LeonardHope/USPTO-ODP-Natural-Language-Search) —
see VENDORED.md for origin, upstream commit hash, and copy date.

The vendored scripts use flat imports (e.g. ``from uspto_client import ...``),
which assume they live in a single directory on ``sys.path``. This package's
``__init__.py`` adds the package directory to ``sys.path`` at import time so
the flat imports resolve correctly without modifying the vendored files.

Usage from parent code::

    from scripts.uspto import patent_search  # triggers __init__.py
    results = patent_search.search_by_examiner("Chen, Sarah", "2144")

Or, equivalently, once the package has been imported once::

    import scripts.uspto  # adds the dir to sys.path
    import patent_search  # flat import now works
"""

import sys
from pathlib import Path

_VENDORED_DIR = Path(__file__).resolve().parent
if str(_VENDORED_DIR) not in sys.path:
    sys.path.insert(0, str(_VENDORED_DIR))
