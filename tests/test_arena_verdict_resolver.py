"""Direct contract tests for the pure Arena verdict resolver."""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

import pytest

from derivlab.agents.arena import arena_score
from derivlab.agents.commentary import (
    ArenaVerdict,
    local_news,
    local_report,
    resolve_arena_verdict,
)
from derivlab.metrics import PerformanceSummary
from tests.test_arena_verdict import _case


def test_resolver_returns_user_win():
    payload = _case()
    payload["user_portfolio"]["rank"] = 1
    payload["ai_rival_portfolio"]["rank"] = 2
    payload["winner"] = payload["user_portfolio"].copy()
    payload["leaderboard"] = [
        payload["user_portfolio"].copy(),
        payload["ai_rival_portfolio"].copy(),
    ]

    verdict = resolve_arena_verdict(payload)

    assert verdict == ArenaVerdict(
        winner=payload["winner"],
        user_rank=1,
        user_won=True,
        reason="resolved from ranked leaderboard",
    )


def test_resolver_returns_other_winner_and_is_immutable():
    payload = _case()
    original = deepcopy(payload)

    verdict = resolve_arena_verdict(payload)

    assert verdict.winner is not None
    assert verdict.winner["key"] == "alpha"
    assert verdict.user_rank == 2
    assert verdict.user_won is False
    assert payload == original
    verdict.winner["rank"] = 99
    assert payload == original


def test_resolver_recovers_missing_user_rank_from_unique_row():
    payload = _case()
    payload["user_portfolio"].pop("rank")

    verdict = resolve_arena_verdict(payload)

    assert verdict.user_rank == 2
    assert verdict.user_won is False
    assert verdict.winner is not None and verdict.winner["key"] == "alpha"


def test_resolver_uses_rank_one_not_score_order_when_winner_absent():
    payload = _case()
    payload.pop("winner")
    payload["leaderboard"] = list(reversed(payload["leaderboard"]))
    payload["leaderboard"][0]["score"] = 89.7
    payload["leaderboard"][1]["score"] = 89.7

    verdict = resolve_arena_verdict(payload)

    assert verdict.winner is not None
    assert verdict.winner["key"] == "alpha"
    assert verdict.user_rank == 2
    assert verdict.user_won is False


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p["leaderboard"].__setitem__(1, None),
        lambda p: p["leaderboard"][1].__setitem__("rank", 1),
        lambda p: p["leaderboard"][0].__setitem__("rank", True),
        lambda p: p["leaderboard"][1].__setitem__("key", "alpha"),
        lambda p: p["user_portfolio"].__setitem__("key", "not-in-board"),
        lambda p: p["winner"].__setitem__("key", "not-the-winner"),
    ],
)
def test_resolver_rejects_conflicting_or_invalid_board(mutation):
    payload = _case()
    mutation(payload)

    verdict = resolve_arena_verdict(payload)

    assert verdict.winner is None
    assert verdict.user_rank is None
    assert verdict.user_won is None


@pytest.mark.parametrize("bad_rank", [0, -1, True, "1", 1.0, None])
def test_rank_must_be_a_positive_integer(bad_rank):
    payload = _case()
    payload.pop("leaderboard")
    payload["user_portfolio"]["rank"] = bad_rank
    payload["ai_rival_portfolio"].pop("rank", None)

    verdict = resolve_arena_verdict(payload)

    assert verdict.winner is None
    assert verdict.user_rank is None
    assert verdict.user_won is None


def test_duplicate_user_identity_is_rejected():
    payload = _case()
    payload["leaderboard"][0]["key"] = "user"
    payload["leaderboard"][0]["is_user"] = True

    verdict = resolve_arena_verdict(payload)

    assert verdict.winner is None
    assert verdict.user_won is None


def test_conflicting_winner_key_is_rejected():
    payload = _case()
    payload["winner"]["key"] = "user"

    verdict = resolve_arena_verdict(payload)

    assert verdict.winner is None
    assert verdict.user_won is None


def test_malformed_leaderboard_does_not_raise():
    payload = _case()
    payload["leaderboard"] = [None, "not-a-row", payload["leaderboard"][0]]

    verdict = resolve_arena_verdict(payload)
    report = local_report(payload)
    news = local_news(payload)

    assert verdict.user_won is None
    assert "ranking unavailable" in report.lower()
    assert "ranking unavailable" in " ".join(item.headline + item.detail for item in news).lower()


def test_return_gap_that_rounds_to_zero_is_not_a_win():
    payload = _case()
    payload["user_portfolio"]["return"] = 0.1004
    payload["leaderboard"][1] = payload["user_portfolio"].copy()

    report = local_report(payload)

    assert "effectively equal" in report
    assert "You edged AlphaVanguard" not in report
    assert "+0.0" not in report
    assert "You won the cycle" not in report


def test_missing_return_is_not_fabricated_as_zero():
    payload = _case()
    payload["user_portfolio"]["return"] = None
    payload["leaderboard"][1] = payload["user_portfolio"].copy()

    report = local_report(payload)
    wire = " ".join(item.headline + " " + item.detail for item in local_news(payload))

    assert "| You · strategy | n/a |" in report
    assert "+0.0%" not in report
    assert "n/a" in wire


def test_resolver_reports_user_win_from_explicit_ranks_without_board():
    payload = _case()
    payload.pop("leaderboard")
    payload["user_portfolio"].update({
        "rank": 1,
        "return": 0.10,
        "score": 89.7,
        "max_drawdown": 0.05,
        "sharpe": 1.4,
    })
    payload["ai_rival_portfolio"].update({
        "rank": 2,
        "return": 0.12,
        "score": 81.7,
        "max_drawdown": 0.18,
        "sharpe": 0.7,
    })
    payload["winner"] = payload["user_portfolio"].copy()

    verdict = resolve_arena_verdict(payload)

    assert verdict.user_won is True
    assert verdict.user_rank == 1
    assert verdict.winner is not None and verdict.winner["key"] == "user"


def test_historian_score_values_are_unchanged():
    def score(ret: float, drawdown: float, sharpe: float) -> float:
        summary = PerformanceSummary(
            total_return=ret,
            cagr=ret,
            max_drawdown=drawdown,
            sharpe=sharpe,
            sortino=sharpe,
            volatility=0.20,
            win_rate=0.50,
            profit_factor=1.0,
            premium_yield=0.01,
            capital_efficiency=1.0,
            calmar=1.0,
        )
        return arena_score(SimpleNamespace(summary=summary, contracts=1))

    assert score(0.10, 0.05, 1.40) == 89.7
    assert score(0.12, 0.18, 0.70) == 81.7


def test_explicit_duplicate_user_and_rival_ranks_are_rejected():
    payload = _case()
    payload.pop("leaderboard")
    payload["user_portfolio"]["rank"] = 1
    payload["ai_rival_portfolio"]["rank"] = 1
    payload["winner"] = payload["user_portfolio"].copy()

    verdict = resolve_arena_verdict(payload)

    assert verdict.winner is None
    assert verdict.user_rank is None
    assert verdict.user_won is None


def test_explicit_duplicate_lower_ranks_are_rejected():
    payload = _case()
    payload.pop("leaderboard")
    payload["user_portfolio"]["rank"] = 2
    payload["ai_rival_portfolio"]["rank"] = 2
    payload["winner"] = payload["ai_rival_portfolio"].copy()
    payload["winner"]["rank"] = 1

    verdict = resolve_arena_verdict(payload)

    assert verdict.winner is None
    assert verdict.user_won is None


def test_tie_break_is_not_described_as_a_higher_score():
    payload = _case()
    payload["user_portfolio"].update(
        {"return": 0.10, "score": 89.7, "sharpe": 1.4, "max_drawdown": 0.05}
    )
    payload.pop("winner")
    payload["leaderboard"] = [
        payload["user_portfolio"].copy(),
        payload["ai_rival_portfolio"].copy(),
    ]

    report = local_report(payload)

    assert "tie-break" in report
    assert "overall arena score placed AlphaVanguard AI first" not in report
