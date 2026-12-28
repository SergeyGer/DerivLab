"""Additional controls for follow-up tie and repeated-key behavior."""

from __future__ import annotations

from derivlab.agents.commentary import (
    REPORT_HEADINGS,
    local_report,
    resolve_arena_verdict,
)
from tests.test_arena_verdict import _case, _entry


def _payload(user, alpha, *others):
    payload = _case()
    payload["user_portfolio"] = user
    payload["ai_rival_portfolio"] = alpha
    payload["leaderboard"] = [row.copy() for row in [user, alpha, *others]]
    payload["winner"] = next(row.copy() for row in payload["leaderboard"] if row["rank"] == 1)
    return payload


def _summary(payload):
    return local_report(payload).split(REPORT_HEADINGS[1])[0]


def test_equal_top_scores_with_user_first_are_a_tie_break():
    user = _entry("user", "You · User Desk", 1, 0.10, 0.05, 1.4, 89.7)
    alpha = _entry("alpha", "AlphaVanguard AI", 2, 0.10, 0.10, 0.8, 89.7)

    payload = _payload(user, alpha)
    verdict = resolve_arena_verdict(payload)

    assert verdict.user_won is True
    assert verdict.user_rank == 1
    assert "rank #1" in _summary(payload)
    assert "tie-break" in _summary(payload)
    assert "rank #2" not in _summary(payload)


def test_lower_place_tie_does_not_affect_first_place_wording():
    user = _entry("user", "You · User Desk", 1, 0.10, 0.05, 1.4, 90.0)
    alpha = _entry("alpha", "AlphaVanguard AI", 2, 0.01, 0.01, 1.0, 81.7)
    volt = _entry("volt", "VoltHawk AI", 3, 0.02, 0.01, 0.5, 81.7)
    basis = _entry("basis", "BasisDyne AI", 4, 0.02, 0.18, 0.5, 61.0)

    payload = _payload(user, alpha, volt, basis)
    verdict = resolve_arena_verdict(payload)

    assert verdict.user_won is True
    assert "rank #1" in _summary(payload)
    assert "tie-break" not in local_report(payload)


def test_missing_top_two_scores_omit_tie_explanation():
    payload = _case()
    for row in payload["leaderboard"]:
        row.pop("score", None)
    payload["winner"].pop("score", None)

    report = local_report(payload)

    assert "ranking unavailable" not in report.lower()
    assert "tie-break" not in report


def test_repeated_key_with_same_rank_is_legitimate_without_board():
    payload = _case()
    payload.pop("leaderboard")

    verdict = resolve_arena_verdict(payload)

    assert verdict.user_won is False
    assert verdict.user_rank == 2
    assert verdict.winner is not None and verdict.winner["key"] == "alpha"
    assert "tie-break" not in local_report(payload)


def test_tie_for_first_is_consistent_in_summary_and_critique():
    user = _entry("user", "You · User Desk", 3, 0.05, 0.15, 0.70, 70.9)
    alpha = _entry("alpha", "AlphaVanguard AI", 2, 0.01, 0.01, 1.0, 75.8)
    volt = _entry("volt", "VoltHawk AI", 1, 0.02, 0.01, 0.5, 75.8)
    basis = _entry("basis", "BasisDyne AI", 4, 0.02, 0.18, 0.5, 61.0)
    payload = _payload(user, alpha, basis, volt)
    report = local_report(payload)

    assert "tie-break" in _summary(payload)
    assert "tie-break" in report.split(REPORT_HEADINGS[1])[1]
