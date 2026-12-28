"""Additional offline checks against DerivLab 17c523e.

Place this file next to tests/test_arena_verdict.py in the repository.
Run python -m pytest -q tests/test_arena_verdict_followup.py.
The two tie-break cases verify explanation text. The conflict case verifies
a proposed safety rule for partial snapshots. The article case is a control.
"""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from derivlab.agents.commentary import (
    REPORT_HEADINGS,
    generate_news,
    generate_report,
    local_news,
    local_report,
    resolve_arena_verdict,
    validate_report,
)
from tests.test_arena_verdict import _case, _entry


def _payload(user, alpha, *others):
    payload = _case()
    payload["user_portfolio"] = user
    payload["ai_rival_portfolio"] = alpha
    # Leave the input deliberately unsorted. The engine has already assigned ranks.
    payload["leaderboard"] = [x.copy() for x in [user, alpha, *others]]
    payload["winner"] = next(x.copy() for x in payload["leaderboard"] if x["rank"] == 1)
    return payload


def _summary(payload):
    return local_report(payload).split(REPORT_HEADINGS[1])[0]


class TestArenaVerdictFollowup(TestCase):
    def test_article_still_works_without_board_or_keys(self):
        payload = _case()
        del payload["leaderboard"]
        for name in ("user_portfolio", "ai_rival_portfolio", "winner"):
            for field in ("key", "is_user", "premium"):
                del payload[name][field]
        payload["user_portfolio"]["name"] = "You"
        report = local_report(payload)
        self.assertTrue(validate_report(report))
        self.assertNotIn("You won the cycle", report)
        self.assertIn("rank #2", report)
        self.assertIn("2.0 percentage points higher", report)
        self.assertIn("ALPHAVANGUARD AI", local_news(payload)[0].headline.upper())

    def test_outright_user_win_is_not_a_tie_break(self):
        user = _entry("user", "You · User Desk", 1, 0.10, 0.05, 1.4, 89.7)
        alpha = _entry("alpha", "AlphaVanguard AI", 2, 0.12, 0.18, 0.7, 81.7)
        payload = _payload(user, alpha)
        verdict = resolve_arena_verdict(payload)
        self.assertIs(verdict.user_won, True)
        self.assertIn("rank #1", _summary(payload))
        self.assertNotRegex(local_report(payload), r"(?i)\btie[ -]?break\b")

    def test_tie_for_first_when_user_is_third(self):
        # Same two 75.8 scores as the integration test. Volt wins on return.
        user = _entry("user", "You · User Desk", 3, 0.05, 0.15, 0.70, 70.9)
        alpha = _entry("alpha", "AlphaVanguard AI", 2, 0.01, 0.01, 1.0, 75.8)
        alpha["premium_yield"] = 0.04
        volt = _entry("volt", "VoltHawk AI", 1, 0.02, 0.01, 0.5, 75.8)
        volt["premium_yield"] = 0.02
        basis = _entry("basis", "BasisDyne AI", 4, 0.02, 0.18, 0.5, 61.0)
        payload = _payload(user, alpha, basis, volt)
        verdict = resolve_arena_verdict(payload)
        self.assertIs(verdict.user_won, False)
        self.assertEqual(verdict.winner["key"], "volt")
        self.assertEqual(verdict.user_rank, 3)
        self.assertIn("VoltHawk AI", _summary(payload))
        self.assertRegex(_summary(payload), r"(?i)\btie[ -]?break\b")

    def test_same_key_at_two_ranks_without_board_is_unresolved(self):
        payload = _case()
        del payload["leaderboard"]
        # The winner and the separate rival snapshot both have key 'alpha'.
        payload["ai_rival_portfolio"]["rank"] = 3
        self.assertEqual(payload["winner"]["rank"], 1)
        self.assertEqual(payload["winner"]["key"], payload["ai_rival_portfolio"]["key"])
        self.assertIsNone(resolve_arena_verdict(payload).user_won)
        client = SimpleNamespace(
            settings=SimpleNamespace(enabled=True, provider="fake"),
            generate=Mock(side_effect=AssertionError("unexpected provider call")),
        )
        report = generate_report(payload, client)
        news = generate_news(payload, client)
        client.generate.assert_not_called()
        self.assertIn("ranking unavailable", report.markdown.lower())
        self.assertIn("ranking unavailable", news.items[0].headline.lower())
