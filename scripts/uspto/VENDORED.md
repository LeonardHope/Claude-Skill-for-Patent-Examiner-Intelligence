# Vendored USPTO Scripts

This directory contains USPTO ODP API client scripts vendored from the
[USPTO Claude Skill](https://github.com/LeonardHope/USPTO-ODP-Natural-Language-Search)
project so this skill can be installed and run standalone without the
USPTO Claude Skill being present.

## Origin

- **Upstream repository:** `https://github.com/LeonardHope/USPTO-ODP-Natural-Language-Search.git`
- **Source branch:** `main`
- **Source commit:** `bfccbe94df637277ea3403c7869fc384b793da6d`
- **Commit message:** *"Revert TSDR separate-key claim; one ODP key should cover TSDR per FAQ"*
- **Commit date:** 2026-04-05 18:03:35 +1200
- **Local source path:** `/Users/leonard/Projects/USPTO Claude Skill/uspto-patent-search/scripts/`
- **Vendored on:** 2026-04-12

## Vendored files

| File | Purpose |
|---|---|
| `uspto_client.py` | Shared HTTP client, authentication, rate limiting, retry logic |
| `patent_search.py` | `search_by_examiner`, `search_patents`, and related search functions |
| `file_wrapper.py` | `get_application`, `get_application_documents`, continuity, assignments |
| `office_actions_search.py` | `search_rejections`, `search_office_action_text`, `search_office_action_citations` |
| `format_results.py` | Result formatting utilities referenced by the other scripts |
| `ptab_search.py` | `search_appeal_decisions` (supports examiner filter directly — free PTAB posture) |

## Files NOT vendored (intentionally)

| File | Reason |
|---|---|
| `assignment_search.py` | Not used by V1 profile logic |
| `bulk_data_search.py` | Not used by V1 profile logic |
| `download_documents.py` | V2 only — PDF extraction for interview summaries |
| `petition_search.py` | Not used by V1 profile logic |
| `tsdr_search.py` | Trademark search — not relevant to patent examiner profiling |

## Import pattern

The vendored files use flat imports (e.g. `from uspto_client import ...`),
which assume they live in a single directory on `sys.path`. This package's
`__init__.py` adds the package directory to `sys.path` at import time so
the flat imports resolve correctly **without any modification to the
vendored files' import statements**. The files are byte-identical with the
upstream commit above, except for a short vendored-attribution header
comment at the very top of each file that does not affect execution.

## Re-vendoring

To update the vendored scripts from a newer upstream commit:

1. `cd` to the upstream source directory
2. Run `git log -1 --format="%H %ci %s"` to get the new commit reference
3. `cp` each file listed above into this directory, overwriting the existing copies
4. Update the header comment in each file (new commit hash, new date)
5. Update this `VENDORED.md` with the new commit reference and date
6. Run an import smoke test:
   ```
   python3 -c "from scripts.uspto import patent_search, file_wrapper, office_actions_search, ptab_search, format_results; print('ok')"
   ```
7. Commit with a message like `Re-vendor USPTO scripts from upstream <short-hash>`

## Don't modify the vendored files

If you find a bug in a vendored file, fix it upstream in the USPTO Claude Skill
project and re-vendor. Direct modifications to files in this directory will be
lost on the next re-vendoring and create divergence that's hard to track.

The only modification made to vendored files is a short attribution header
comment at the very top — everything else (imports, logic, docstrings) is
byte-identical with the upstream commit referenced above.
