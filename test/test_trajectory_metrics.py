from __future__ import annotations

import importlib

import pytest


def _trajectory_module():
    try:
        return importlib.import_module("src.evaluation.trajectory")
    except Exception as exc:  # pragma: no cover - explicit RED failure path
        pytest.fail(f"trajectory module unavailable: {exc}")


@pytest.mark.parametrize(
    ("expected", "observed", "mode", "matched"),
    [
        (["doc_rag_search"], ["doc_rag_search"], "strict", True),
        (["doc_rag_search"], ["graph_rag_search"], "strict", False),
        (["doc_rag_search"], [], "strict", False),
        ([], ["doc_rag_search"], "strict", False),
        (["doc_rag_search", "doc_rag_search"], ["doc_rag_search"], "strict", False),
        (
            ["doc_rag_search", "graph_rag_search"],
            ["graph_rag_search", "doc_rag_search"],
            "unordered",
            True,
        ),
        (
            ["doc_rag_search", "graph_rag_search"],
            ["doc_rag_search", "doc_rag_search"],
            "unordered",
            False,
        ),
        (["doc_rag_search"], [], "subset", True),
        (
            ["doc_rag_search", "graph_rag_search"],
            ["doc_rag_search"],
            "subset",
            True,
        ),
        (
            ["doc_rag_search"],
            ["doc_rag_search", "graph_rag_search"],
            "subset",
            False,
        ),
        (
            ["doc_rag_search"],
            ["doc_rag_search", "doc_rag_search"],
            "subset",
            False,
        ),
        ([], [], "subset", True),
        ([], [], "superset", True),
        (
            ["doc_rag_search"],
            ["doc_rag_search", "graph_rag_search"],
            "superset",
            True,
        ),
        (
            ["doc_rag_search", "doc_rag_search"],
            ["doc_rag_search"],
            "superset",
            False,
        ),
        (
            ["doc_rag_search", "graph_rag_search"],
            ["doc_rag_search"],
            "superset",
            False,
        ),
        ([], ["doc_rag_search"], "superset", True),
    ],
)
def test_trajectory_match_covers_modes_and_boundaries(
    expected,
    observed,
    mode,
    matched,
):
    trajectory = _trajectory_module()

    assert trajectory.trajectory_match(expected, observed, mode) is matched

