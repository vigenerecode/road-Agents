from __future__ import annotations

from collections import Counter

from src.evaluation.models import TrajectoryMatchMode


def trajectory_match(
    expected: list[str],
    observed: list[str],
    mode: TrajectoryMatchMode,
) -> bool:
    expected_counts = Counter(expected)
    observed_counts = Counter(observed)

    if mode == "strict":
        return expected == observed
    if mode == "unordered":
        return expected_counts == observed_counts
    if mode == "subset":
        return all(
            observed_counts[tool_name] <= expected_counts[tool_name]
            for tool_name in observed_counts
        )
    return all(
        observed_counts[tool_name] >= expected_counts[tool_name]
        for tool_name in expected_counts
    )


def counter_difference(
    left: list[str],
    right: list[str],
) -> list[str]:
    remaining = Counter(left) - Counter(right)
    return sorted(tool_name for tool_name, count in remaining.items() for _ in range(count))
