"""Arena-level regression coverage for rankings, ties, and LLM boundaries."""

from __future__ import annotations

import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from derivlab.agents.arena import run_arena
from derivlab.agents.commentary import (
    REPORT_HEADINGS,
    generate_news,
    generate_report,
)
from derivlab.agents.llm import LLMSettings
from derivlab.metrics import PerformanceSummary
from tests.test_agents import (
    FakeClient,
    enabled_settings,
    scenario,
    user_config_for,
)


def _result(ret: float, drawdown: float, sharpe: float, premium_yield: float):
    summary = PerformanceSummary(
        total_return=ret,
        cagr=ret,
        max_drawdown=drawdown,
        sharpe=sharpe,
        sortino=sharpe,
        volatility=0.20,
        win_rate=0.50,
        profit_factor=1.0,
        premium_yield=premium_yield,
        capital_efficiency=1.0,
        calmar=1.0,
    )
    return SimpleNamespace(
        summary=summary,
        contracts=1,
        premium_collected=1_000.0,
        final_nav=69_000.0,
        initial_capital=69_000.0,
        assignments=0,
        nav=pd.DataFrame(),
        events=pd.DataFrame(),
        trades=pd.DataFrame({"action": ["hold"], "quantity": [1.0]}),
    )


def _run_fake(monkeypatch, service, results, *, settings=None, use_llm=False):
    iterator = iter(results)

    def fake_run_backtest(*args, **kwargs):
        return next(iterator)

    monkeypatch.setattr("derivlab.agents.arena.run_backtest", fake_run_backtest)
    market = service.load("AAPL")
    return run_arena(
        market,
        scenario(),
        user_config_for(market),
        settings=settings or LLMSettings.local(),
        use_llm=use_llm,
        use_llm_decisions=False,
    )


def _facts(arena):
    board = arena.leaderboard
    return {
        "ordered_keys": [
            next(entry.key for entry in arena.entries if entry.rank == rank)
            for rank in board["Rank"].tolist()
        ],
        "scores": board["Score"].tolist(),
        "ranks": board["Rank"].tolist(),
        "winner": arena.winner.key,
        "user_rank": arena.user_rank,
        "returns": board["Return"].tolist(),
    }


def _assert_same_facts(left, right):
    assert _facts(left) == _facts(right)
    pd.testing.assert_frame_equal(left.leaderboard, right.leaderboard)
    for left_entry, right_entry in zip(left.entries, right.entries, strict=True):
        pd.testing.assert_frame_equal(left_entry.result.trades, right_entry.result.trades)


def test_equal_scores_use_return_before_name(monkeypatch, service):
    results = [
        _result(0.50, 0.01, 2.00, 0.10),  # user winner
        _result(0.01, 0.01, 1.00, 0.04),  # alpha = 75.8
        _result(0.02, 0.01, 0.50, 0.02),  # volt = 75.8, higher return
        _result(0.00, 0.50, 0.00, 0.00),  # basis
    ]
    arena = _run_fake(monkeypatch, service, results)

    labels = arena.leaderboard["Desk"].tolist()
    assert labels[1] == "VoltHawk AI"
    assert labels[2] == "AlphaVanguard AI"
    assert labels[:2] == ["You · User Desk", "VoltHawk AI"]


def test_equal_scores_and_returns_use_name_order(monkeypatch, service):
    equal = _result(0.01, 0.01, 1.00, 0.04)
    results = [
        _result(0.50, 0.01, 2.00, 0.10),
        equal,
        equal,
        _result(0.00, 0.50, 0.00, 0.00),
    ]
    arena = _run_fake(monkeypatch, service, results)

    assert arena.leaderboard["Desk"].tolist()[1:3] == ["AlphaVanguard AI", "VoltHawk AI"]


def _narrative_results():
    user = _result(0.05, 0.15, 0.70, 0.01)
    alpha = _result(0.10, 0.05, 1.40, 0.01)
    volt = _result(-0.06, 0.115, -0.35, 0.00)
    basis = _result(0.056, 0.001, 14.84, 0.00)
    return [user, alpha, volt, basis]


def test_llm_narrative_cannot_change_arena_facts(monkeypatch, service):
    baseline = _run_fake(monkeypatch, service, _narrative_results())
    settings = enabled_settings()
    fake = FakeClient(
        settings,
        report_text="\n\n".join(
            f"{heading}\n\nYou won the cycle. This text is structurally valid but wrong."
            for heading in REPORT_HEADINGS
        ),
        news_text=json.dumps(
            [
                {"tag": "WIRE", "headline": f"Headline {i}", "detail": f"Detail {i}", "severity": "medium"}
                for i in range(4)
            ]
        ),
    )
    monkeypatch.setattr("derivlab.agents.arena.LLMClient", lambda _settings: fake)

    arena = _run_fake(monkeypatch, service, _narrative_results(), settings=settings, use_llm=True)

    _assert_same_facts(baseline, arena)
    assert arena.winner.key == "alpha"
    assert arena.report.source == "llm"
    assert "You won the cycle" in arena.report.markdown
    assert [call[0] for call in fake.calls] == ["critic", "news"]


@pytest.mark.parametrize("case", ["outage", "invalid"])
def test_llm_failure_keeps_correct_local_result(monkeypatch, service, case):
    baseline = _run_fake(monkeypatch, service, _narrative_results())
    settings = enabled_settings()
    if case == "outage":
        fake = FakeClient(settings, ok=False)
    else:
        fake = FakeClient(settings, report_text="No headings", news_text="not an array")
    monkeypatch.setattr("derivlab.agents.arena.LLMClient", lambda _settings: fake)

    arena = _run_fake(monkeypatch, service, _narrative_results(), settings=settings, use_llm=True)

    _assert_same_facts(baseline, arena)
    assert arena.report.source == "local"
    assert arena.news.source == "local"
    assert arena.report.error
    assert arena.news.error


def test_disabled_client_is_not_called(monkeypatch, service):
    settings = SimpleNamespace(enabled=False, provider="fake")
    report_client = SimpleNamespace(settings=settings, generate=Mock())
    news_client = SimpleNamespace(settings=settings, generate=Mock())
    baseline = _run_fake(monkeypatch, service, _narrative_results())

    from derivlab.agents.commentary import generate_news, generate_report

    report = generate_report(baseline.payload, report_client)
    news = generate_news(baseline.payload, news_client)

    assert report.source == "local"
    assert news.source == "local"
    assert report_client.generate.call_count == 0
    assert news_client.generate.call_count == 0


def test_use_llm_false_does_not_construct_client(monkeypatch, service):
    baseline = _run_fake(monkeypatch, service, _narrative_results())

    def raise_client(*args, **kwargs):
        raise AssertionError("client must not be constructed when use_llm is false")

    monkeypatch.setattr("derivlab.agents.arena.LLMClient", raise_client)
    arena = _run_fake(
        monkeypatch,
        service,
        _narrative_results(),
        settings=enabled_settings(),
        use_llm=False,
    )

    _assert_same_facts(baseline, arena)
    assert arena.report.source == "local"
    assert arena.news.source == "local"


def test_unresolved_ranking_skips_provider(monkeypatch, service):
    baseline = _run_fake(monkeypatch, service, _narrative_results())
    payload = deepcopy(baseline.payload)
    payload["winner"] = dict(payload["user_portfolio"], rank=1)
    settings = enabled_settings()
    fake = FakeClient(
        settings,
        report_text="\n\n".join(
            f"{heading}\n\nThis should not be requested." for heading in REPORT_HEADINGS
        ),
        news_text="[]",
    )

    report = generate_report(payload, fake)
    news = generate_news(payload, fake)

    assert fake.calls == []
    assert report.source == "local" and report.error
    assert news.source == "local" and news.error
    assert "ranking unavailable" in report.markdown.lower()
    assert "ranking unavailable" in news.items[0].headline.lower()
