"""Offline regression cases for the DerivLab AI Arena report and local NewsWire.

Copy this file into tests/ and run python -m pytest -q tests/test_arena_verdict.py.
The snapshots are synthetic. Ranks are supplied by the fixture just as they would be
by run_arena. Test the ranking engine separately in the full application.
"""

from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from derivlab.agents.commentary import (
    REPORT_HEADINGS,
    generate_news,
    generate_report,
    local_news,
    local_report,
    validate_report,
)
from derivlab.agents.llm import LLMResult


def _entry(key, name, rank, ret, dd, sharpe, score):
    return {
        "key": key,
        "name": name,
        "is_user": key == "user",
        "rank": rank,
        "return": ret,
        "max_drawdown": dd,
        "sharpe": sharpe,
        "premium_yield": 0.01,
        "premium": 1000,
        "score": score,
    }


def _case():
    # Each score comes from arena_score with contracts=1 and premium_yield=0.01.
    user = _entry("user", "You · User Desk", 2, 0.12, 0.18, 0.7, 81.7)
    alpha = _entry("alpha", "AlphaVanguard AI", 1, 0.10, 0.05, 1.4, 89.7)
    return {
        "selected_strategy_asset": {"asset": "XYZ", "scenario": "test", "currency": "USD"},
        "user_portfolio": user,
        "ai_rival_portfolio": alpha,
        "leaderboard": [alpha.copy(), user.copy()],
        "winner": alpha.copy(),
    }


def _wire(payload):
    return " ".join(f"{item.headline} {item.detail}" for item in local_news(payload))


class TestArenaVerdict(TestCase):
    def assert_no_false_win(self, text):
        self.assertTrue(validate_report(text))
        self.assertNotRegex(text, r"(?i)\byou won (?:the |this )?cycle\b|\byou edged .+ by [+]?0\.0 points")
        self.assertNotIn("The relative win was not free", text)

    def assert_neutral(self, p):
        report = local_report(p)
        self.assert_no_false_win(report)
        self.assertIn("ranking unavailable", report.lower())
        wire = _wire(p).lower()
        self.assertIn("ranking unavailable", wire)
        for text in (report.lower(), wire):
            self.assertNotIn(" won the ", text)
            self.assertNotIn(" takes the ", text)
            self.assertNotIn("the desk lost", text)
            self.assertNotIn("the cross-desk winner", text)

    def test_higher_return_is_not_a_win(self):
        p = _case()
        original = deepcopy(p)
        report = local_report(p)
        self.assert_no_false_win(report)
        summary = report.split(REPORT_HEADINGS[1])[0]
        self.assertIn("AlphaVanguard AI", summary)
        self.assertRegex(summary, r"(?i)rank\s*#?2\b")
        self.assertIn("ALPHAVANGUARD AI", local_news(p)[0].headline.upper())
        self.assertEqual(p, original)

    def test_minimal_article_payload(self):
        p = _case()
        del p["leaderboard"]
        for name in ("user_portfolio", "ai_rival_portfolio", "winner"):
            for field in ("is_user", "key"):
                del p[name][field]
        p["user_portfolio"]["name"] = "You"
        report = local_report(p)
        self.assert_no_false_win(report)
        self.assertNotIn("ranking unavailable", report.lower())
        self.assertIn("AlphaVanguard AI", report)

    def test_equal_return_does_not_overrule_rank(self):
        p = _case()
        p["user_portfolio"].update({"return": 0.10, "score": 78.6})
        p["leaderboard"][1] = p["user_portfolio"].copy()
        report = local_report(p)
        self.assert_no_false_win(report)
        self.assertNotIn("You edged AlphaVanguard", report)

    def test_true_user_win_with_lower_return(self):
        p = _case()
        p["user_portfolio"] = _entry("user", "You · User Desk", 1, 0.10, 0.05, 1.4, 89.7)
        p["ai_rival_portfolio"] = _entry("alpha", "AlphaVanguard AI", 2, 0.12, 0.18, 0.7, 81.7)
        p["winner"] = p["user_portfolio"].copy()
        p["leaderboard"] = [p["winner"].copy(), p["ai_rival_portfolio"].copy()]
        report = local_report(p)
        self.assertTrue(validate_report(report))
        self.assertRegex(report, r"(?i)\byou won the cycle\b|\byou (?:placed|finished) first\b")
        self.assertNotIn("You edged AlphaVanguard", report)

    def test_four_desks_and_a_third_party_winner(self):
        p = _case()
        p["ai_rival_portfolio"] = _entry("alpha", "AlphaVanguard AI", 3, 0.05, 0.15, 0.7, 70.9)
        volt = _entry("volt", "VoltHawk AI", 1, 0.10, 0.05, 1.4, 89.7)
        basis = _entry("basis", "BasisDyne AI", 4, 0.02, 0.18, 0.5, 61.0)
        p["winner"] = volt.copy()
        p["leaderboard"] = [volt, p["user_portfolio"].copy(), p["ai_rival_portfolio"].copy(), basis]
        report = local_report(p)
        self.assert_no_false_win(report)
        self.assertIn("VoltHawk AI", report.split(REPORT_HEADINGS[1])[0])
        self.assertIn("VOLTHAWK AI", local_news(p)[0].headline.upper())

    def test_supplied_ranks_break_score_tie_even_if_rows_are_reversed(self):
        p = _case()
        p.pop("winner")
        p["user_portfolio"].update({"return": 0.10, "score": 89.7, "sharpe": 1.4, "max_drawdown": 0.05})
        p["leaderboard"] = [p["user_portfolio"].copy(), p["ai_rival_portfolio"].copy()]
        self.assertIn("ALPHAVANGUARD AI", local_news(p)[0].headline.upper())
        self.assert_no_false_win(local_report(p))

    def test_conflicting_winner_and_rank(self):
        p = _case()
        p["winner"] = dict(p["user_portfolio"], rank=1)
        self.assert_neutral(p)

    def test_missing_ranks_and_winner(self):
        p = _case()
        del p["winner"], p["leaderboard"]
        del p["user_portfolio"]["rank"], p["ai_rival_portfolio"]["rank"]
        self.assert_neutral(p)

    def test_bool_is_not_a_rank(self):
        p = _case()
        del p["winner"], p["leaderboard"]
        p["user_portfolio"]["rank"] = True
        p["ai_rival_portfolio"].pop("rank")
        self.assert_neutral(p)

    def assert_local_fallback(self, ok):
        p = _case()
        result = LLMResult(
            ok=ok,
            text="Invalid reply" if ok else "",
            provider="fake",
            source="llm",
            model="fake",
            error="" if ok else "simulated outage",
        )
        client = SimpleNamespace(
            settings=SimpleNamespace(enabled=True, provider="fake"),
            generate=Mock(return_value=result),
        )
        report = generate_report(p, client)
        bundle = generate_news(p, client)
        self.assertEqual(client.generate.call_count, 2)
        roles = [call.kwargs["role"] for call in client.generate.call_args_list]
        self.assertEqual(roles, ["critic", "news"])
        for out in (report, bundle):
            self.assertEqual(out.source, "local")
            self.assertTrue(out.error)
        self.assertEqual(report.markdown, local_report(p))
        self.assertEqual(bundle.items, local_news(p))
        self.assert_no_false_win(report.markdown)

    def test_provider_outage(self):
        self.assert_local_fallback(ok=False)

    def test_malformed_reply(self):
        self.assert_local_fallback(ok=True)

    def test_lower_score_and_lower_return(self):
        p = _case()
        p["user_portfolio"] = _entry("user", "You · User Desk", 2, 0.05, 0.15, 0.7, 70.9)
        p["leaderboard"][1] = p["user_portfolio"].copy()
        report = generate_report(p, None)
        self.assertEqual(report.source, "local")
        self.assert_no_false_win(report.markdown)
        self.assertNotIn("ranking unavailable", report.markdown.lower())
        self.assertIn("ALPHAVANGUARD AI", local_news(p)[0].headline.upper())
