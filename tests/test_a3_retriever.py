"""Offline tests for A3 — deterministic checks against the real seeded Chroma.
Run: python -m pytest tests/test_a3_retriever.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.a3_retriever import _rrf_fuse, retrieve
from schemas import RetrievedFunction

_EXPECTED_PATHS = {
    "functions\\frontend\\Pagination.jsx",
    "functions\\frontend\\Pagination.jsx",  # windows-style path variant
    "functions/frontend/Pagination.jsx",    # posix-style path variant
}


def test_retrieval_returns_results_for_frontend_requirement():
    """CHECKS.md Step 4: 'paginated ticket list' → Pagination appears at the
    top with a valid path."""
    results = retrieve(
        "Show agents a ticket list, 20 per page, newest first, with an empty state.",
        "frontend",
    )
    assert results, "no results returned"
    assert len(results) <= 5  # FINAL_K
    assert all(isinstance(r, RetrievedFunction) for r in results)
    assert all(Path(r.path).is_file() for r in results), "citation paths must be real files"


def test_retrieval_pagination_query_ranks_pagination_first():
    results = retrieve(
        "Show agents a ticket list, 20 per page, newest first, with an empty state.",
        "frontend",
    )
    names = [r.name for r in results]
    assert names[0] == "Pagination", f"expected Pagination first, got: {names}"


def test_layer_filtering_excludes_wrong_layer():
    """frontend requirement should never surface backend code."""
    results = retrieve(
        "Show a data table of users with sorting and pagination.",
        "frontend",
    )
    assert all(r.layer == "frontend" for r in results)


def test_backend_retrieval_surfaces_pagination_helper():
    """The backend sibling 'paginate.py' must be reachable for a backend query."""
    results = retrieve(
        "Apply limit and offset pagination to the ticket query, 20 per page.",
        "backend",
    )
    names = [r.name for r in results]
    assert "paginate_query" in names, f"paginate_query missing from: {names}"
    assert all(r.layer == "backend" for r in results)


def test_shared_layer_sees_everything():
    results = retrieve("Send an email notification and show a toast on success.", "shared")
    layers = {r.layer for r in results}
    assert layers == {"frontend", "backend"}, f"expected both layers, got: {layers}"


def test_rrf_fusion_prefers_items_in_both_rankings():
    """An item ranked 2nd in both lists should beat one ranked 1st in only one."""
    # item 0: rank 0 in list A only -> 1/(60+1) = 0.01639
    # item 1: rank 1 in both -> 2 * 1/(60+2) = 0.03226
    fused = _rrf_fuse([0, 1], [1, 2])
    assert fused[0] == 1


def test_no_duplicate_names_in_results():
    results = retrieve("Email the support inbox on new ticket creation.", "backend")
    names = [r.name for r in results]
    assert len(names) == len(set(names))
