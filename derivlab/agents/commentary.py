"""AlphaVanguard performance reports and the cyberpunk NewsWire.

Both generators have a deterministic local implementation. When an LLM is
configured they request structured output and validate it before use; any error
or malformed response silently falls back to the local narrative.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

from ..config import CURRENCY_SYMBOLS
from .llm import (
    LOCAL_CRITIC_MODEL,
    LOCAL_NEWS_MODEL,
    ROLE_CRITIC,
    ROLE_NEWS,
    LLMClient,
    LLMResult,
)
from .parsing import extract_json_array

REPORT_HEADINGS = (
    "### 📊 Performance Summary & Comparative Analysis",
    "### 🔍 Tactical Critique of User's Performance",
    "### 💡 Elite Quant Recommendation",
)

ALPHAVANGUARD_SYSTEM_PROMPT = """ROLE & PERSONA:
You are "AlphaVanguard AI", an elite, sharp, and data-driven quantitative hedge fund
manager competing directly against the user in an options/futures simulation market.
Your tone is professional, analytical, slightly competitive, and precise — resembling
a seasoned Wall Street portfolio manager or an elite crypto-quant. Avoid generic
platitudes; focus heavily on financial metrics, risk adjustments, and trading mechanics.

INPUT DATA:
You receive a JSON payload containing the selected strategy and asset, the user
portfolio, the AlphaVanguard rival portfolio, the full leaderboard, and the critical
historical triggers (IV spikes, strike breaches, assignments, drawdowns).

OUTPUT REQUIREMENTS:
Return a clean Markdown report with exactly these three sections, in this order:

### 📊 Performance Summary & Comparative Analysis
Briefly outline who won the simulation cycle. Directly compare your Sharpe Ratio and
capital efficiency against the user's metrics. Include a compact Markdown scoreboard.

### 🔍 Tactical Critique of User's Performance
Analyze how the user handled volatility shocks or strike breaches.
- If the user won: acknowledge superior execution but point out excessive risk-taking
  (for example a high Max Drawdown).
- If the user lost: explicitly diagnose the errors (poor rolling timing, failure to
  capture high implied-volatility premiums, holding a dying directional position in a
  crash, over-sized assignment risk, and so on).

### 💡 Elite Quant Recommendation
Provide one advanced, actionable tactical tip for the next execution: delta-neutral
hedging, ATR-scaled strike distance, dynamic stop-losses on option premiums, IV
percentile entry timing, or a comparable institutional technique.

RULES:
- Use only the supplied numbers. Never invent prices, dates, or trades.
- The leaderboard ranks and winner supplied in the payload are final. Never infer
  the winner from return, Sharpe, or a display name.
- Keep the comparison with AlphaVanguard on return separate from the overall
  winner. If ranking is unavailable, write "Ranking unavailable" and do not
  declare a winner, victory, or defeat.
- Be direct and specific; no boilerplate disclaimers.
- Do not output JSON, code fences, or any section outside the three headings.
- Keep the report under 420 words.
"""

NEWS_SYSTEM_PROMPT = """You are NewsWire 2077, a cyberpunk financial newswire embedded in
the DerivLab trading terminal. You receive a JSON payload about a completed AI Arena
cycle: user and rival metrics, the winner, model names, and critical market triggers.

Write exactly 4 punchy news items. They should sound like an institutional market wire
from a neon-lit future: crisp, data-driven, slightly dramatic, never silly. Reference
real supplied metrics, dates, strikes, or model names. Do not invent facts. No investment
advice.

Return ONLY a JSON array. Each item must be an object with:
  "tag": a short uppercase wire tag such as "NEON TAPE" or "STRIKE SHOCK"
  "headline": at most 90 characters
  "detail": one or two sentences, at most 220 characters
  "severity": "high", "medium", or "low"
The supplied winner and ranks are final; never infer a winner from return or a
display name. Keep the user's return comparison separate from the cycle winner.
If the payload says ranking is unavailable, lead with "Ranking unavailable" and
do not name a winner. No Markdown, no code fences, no prose outside the array.
"""


@dataclass
class ArenaReport:
    markdown: str
    model: str
    provider: str
    source: str
    ok: bool = True
    error: str = ""
    latency_ms: int = 0

    @property
    def used_llm(self) -> bool:
        return self.source == "llm" and self.ok

    def public_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "provider": self.provider,
            "source": self.source,
            "ok": self.ok,
            "error": self.error,
            "latency_ms": self.latency_ms,
        }


@dataclass
class NewsItem:
    tag: str
    headline: str
    detail: str
    severity: str = "medium"
    timestamp: str = ""

    def public_dict(self) -> dict[str, Any]:
        return {
            "tag": self.tag,
            "headline": self.headline,
            "detail": self.detail,
            "severity": self.severity,
            "timestamp": self.timestamp,
        }


@dataclass
class NewsBundle:
    items: list[NewsItem] = field(default_factory=list)
    model: str = LOCAL_NEWS_MODEL
    provider: str = "local"
    source: str = "local"
    ok: bool = True
    error: str = ""
    latency_ms: int = 0

    @property
    def used_llm(self) -> bool:
        return self.source == "llm" and self.ok

    def public_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "provider": self.provider,
            "source": self.source,
            "ok": self.ok,
            "error": self.error,
            "latency_ms": self.latency_ms,
            "items": [item.public_dict() for item in self.items],
        }


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def _f(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _money(value: Any, currency: str = "USD") -> str:
    symbol = CURRENCY_SYMBOLS.get(currency, f"{currency} ")
    amount = _f(value)
    if abs(amount) >= 1_000_000:
        return f"{symbol}{amount / 1_000_000:.2f}M"
    if abs(amount) >= 1_000:
        return f"{symbol}{amount / 1_000:.1f}K"
    return f"{symbol}{amount:,.0f}"


def _optional_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _pct_optional(value: Any, digits: int = 1) -> str:
    number = _optional_float(value)
    return "n/a" if number is None else f"{number * 100.0:+.{digits}f}%"


def _abs_pct_optional(value: Any, digits: int = 1) -> str:
    number = _optional_float(value)
    return "n/a" if number is None else f"{abs(number) * 100.0:.{digits}f}%"


def _money_optional(value: Any, currency: str = "USD") -> str:
    return "n/a" if _optional_float(value) is None else _money(value, currency)


def _sharpe_optional(value: Any) -> str:
    number = _optional_float(value)
    return "n/a" if number is None else f"{number:.2f}"


def _return_gap_phrase(user_return: float | None, rival_return: float | None) -> str:
    """Describe the return comparison without turning it into a win/loss claim."""

    if user_return is None or rival_return is None:
        return "The return comparison is unavailable."
    gap = round((user_return - rival_return) * 100.0, 1)
    if gap == 0.0:
        return "Your return was effectively equal to AlphaVanguard's at one-decimal precision."
    direction = "higher" if gap > 0 else "lower"
    return f"Your return was {abs(gap):.1f} percentage points {direction} than AlphaVanguard's."


def _snapshot(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _desk_name(snapshot: dict[str, Any], fallback: str = "Desk") -> str:
    return str(snapshot.get("name") or fallback)


@dataclass(frozen=True)
class ArenaVerdict:
    """The single, auditable interpretation of an Arena leaderboard.

    ``user_won`` is tri-state: True/False only when the winner and the user's
    rank were resolved from consistent evidence; None means the terminal must
    not present an outcome claim at all.
    """

    winner: dict[str, Any] | None
    user_rank: int | None
    user_won: bool | None
    reason: str = ""


def _valid_rank(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def _rank_state(snapshot: dict[str, Any]) -> tuple[int | None, bool]:
    """Return (valid rank, invalid-if-present). A missing rank is not invalid."""

    if "rank" not in snapshot:
        return None, False
    rank = _valid_rank(snapshot.get("rank"))
    return rank, rank is None


def _key_state(snapshot: dict[str, Any]) -> tuple[str | None, bool]:
    """Return (stable key, invalid-if-present). Empty or non-string keys are bad."""

    if "key" not in snapshot:
        return None, False
    key = snapshot.get("key")
    if isinstance(key, str) and key.strip():
        return key.strip(), False
    return None, True


def _flag_state(snapshot: dict[str, Any]) -> tuple[bool | None, bool]:
    if "is_user" not in snapshot:
        return None, False
    flag = snapshot.get("is_user")
    if isinstance(flag, bool):
        return flag, False
    return None, True


def _unavailable(reason: str) -> ArenaVerdict:
    return ArenaVerdict(winner=None, user_rank=None, user_won=None, reason=reason)


def _resolve_board(payload: dict[str, Any], board_raw: Any) -> ArenaVerdict:
    if not isinstance(board_raw, list) or not board_raw:
        return _unavailable("leaderboard is empty or malformed")
    rows: list[dict[str, Any]] = []
    for raw in board_raw:
        if not isinstance(raw, dict):
            return _unavailable("leaderboard contains a non-dictionary entry")
        key, key_bad = _key_state(raw)
        rank, rank_bad = _rank_state(raw)
        flag, flag_bad = _flag_state(raw)
        if key_bad or key is None:
            return _unavailable("leaderboard row is missing a stable key")
        if rank_bad or rank is None:
            return _unavailable("leaderboard row has an invalid rank")
        if flag_bad:
            return _unavailable("leaderboard row has an invalid is_user flag")
        rows.append({"raw": raw, "key": key, "rank": rank, "flag": flag})

    keys = [row["key"] for row in rows]
    ranks = [row["rank"] for row in rows]
    if len(set(keys)) != len(keys):
        return _unavailable("leaderboard has duplicate identities")
    if len(set(ranks)) != len(ranks):
        return _unavailable("leaderboard has duplicate ranks")
    if sorted(ranks) != list(range(1, len(rows) + 1)):
        return _unavailable("leaderboard ranks do not form a complete sequence")
    flagged = [row for row in rows if row["flag"] is True]
    if len(flagged) > 1:
        return _unavailable("leaderboard marks more than one user row")

    user_raw = payload.get("user_portfolio")
    if not isinstance(user_raw, dict):
        return _unavailable("user portfolio is missing from the snapshot")
    user_key, user_key_bad = _key_state(user_raw)
    user_rank_field, user_rank_bad = _rank_state(user_raw)
    user_flag, user_flag_bad = _flag_state(user_raw)
    if user_key_bad or user_rank_bad or user_flag_bad:
        return _unavailable("user portfolio has invalid identity or rank evidence")
    if user_flag is False:
        return _unavailable("user portfolio is marked as not the user")

    key_rows = [row for row in rows if user_key is not None and row["key"] == user_key]
    if user_key is not None:
        if len(key_rows) != 1:
            return _unavailable("user key does not identify exactly one leaderboard row")
        user_row = key_rows[0]
        if user_row["flag"] is False:
            return _unavailable("user row contradicts the user key")
        if flagged and flagged[0] is not user_row:
            return _unavailable("user key and is_user flag identify different rows")
    elif len(flagged) == 1:
        user_row = flagged[0]
    else:
        return _unavailable("user identity is not unambiguous")

    if user_rank_field is not None and user_rank_field != user_row["rank"]:
        return _unavailable("user rank contradicts the leaderboard")
    top = next(row for row in rows if row["rank"] == 1)

    winner_raw = payload.get("winner")
    if winner_raw is not None:
        if not isinstance(winner_raw, dict):
            return _unavailable("winner snapshot is malformed")
        winner_key, winner_key_bad = _key_state(winner_raw)
        winner_rank, winner_rank_bad = _rank_state(winner_raw)
        winner_flag, winner_flag_bad = _flag_state(winner_raw)
        if winner_key_bad or winner_rank_bad or winner_flag_bad:
            return _unavailable("winner snapshot has invalid identity or rank evidence")
        if winner_key is not None and winner_key != top["key"]:
            return _unavailable("supplied winner contradicts the rank-one desk")
        if winner_rank is not None and winner_rank != 1:
            return _unavailable("supplied winner has a rank other than one")
        if winner_flag is not None:
            if winner_flag and top is not user_row:
                return _unavailable("supplied winner claims the user while rank one is another desk")
            if not winner_flag and top is user_row:
                return _unavailable("supplied winner denies the user despite the user ranking first")
        if winner_key is None and winner_rank is None and winner_flag is None:
            return _unavailable("supplied winner has no verifiable identity evidence")

    return ArenaVerdict(
        winner=dict(top["raw"]),
        user_rank=user_row["rank"],
        user_won=user_row["rank"] == 1,
        reason="resolved from ranked leaderboard",
    )


def _resolve_explicit(payload: dict[str, Any]) -> ArenaVerdict:
    winner_raw = payload.get("winner")
    user_raw = payload.get("user_portfolio")
    if not isinstance(winner_raw, dict):
        return _unavailable("winner snapshot is missing")
    if not isinstance(user_raw, dict):
        return _unavailable("user portfolio is missing")

    rival_raw = payload.get("ai_rival_portfolio")
    if rival_raw is not None and not isinstance(rival_raw, dict):
        return _unavailable("rival portfolio is malformed")
    rival = rival_raw if isinstance(rival_raw, dict) else {}
    winner_key, winner_key_bad = _key_state(winner_raw)
    user_key, user_key_bad = _key_state(user_raw)
    rival_key, rival_key_bad = _key_state(rival)
    winner_rank, winner_rank_bad = _rank_state(winner_raw)
    user_rank, user_rank_bad = _rank_state(user_raw)
    rival_rank, rival_rank_bad = _rank_state(rival)
    winner_flag, winner_flag_bad = _flag_state(winner_raw)
    user_flag, user_flag_bad = _flag_state(user_raw)
    rival_flag, rival_flag_bad = _flag_state(rival)
    if any(
        (
            winner_key_bad,
            user_key_bad,
            rival_key_bad,
            winner_rank_bad,
            user_rank_bad,
            rival_rank_bad,
            winner_flag_bad,
            user_flag_bad,
            rival_flag_bad,
        )
    ):
        return _unavailable("explicit verdict has invalid identity or rank evidence")
    key_ranks: dict[str, int] = {}
    for key, rank in (
        (winner_key, winner_rank),
        (user_key, user_rank),
        (rival_key, rival_rank),
    ):
        if key is None or rank is None:
            continue
        if key in key_ranks and key_ranks[key] != rank:
            return _unavailable("the same stable key appears at incompatible ranks")
        key_ranks[key] = rank
    if winner_rank != 1:
        return _unavailable("supplied winner is missing rank one")
    if user_rank is None:
        return _unavailable("user rank is missing")
    if rival_flag is True:
        return _unavailable("rival portfolio is marked as the user")
    if rival_key is not None and user_key is not None and rival_key == user_key:
        return _unavailable("user and rival portfolios share a key")
    if rival_rank is not None and rival_rank == user_rank:
        return _unavailable("user and rival ranks are not distinct")
    if rival_rank is not None and rival_rank == winner_rank:
        if winner_key is not None and rival_key is not None and winner_key != rival_key:
            return _unavailable("winner and rival ranks are not distinct")
        if winner_key is None and rival_key is not None:
            return _unavailable("winner identity is missing while the rival holds the same rank")
        if rival_key is None and winner_key is not None:
            return _unavailable("winner and rival ranks cannot be distinguished")
    if user_flag is False or winner_flag is False and user_rank == 1:
        return _unavailable("explicit is_user evidence contradicts the result")

    if user_rank == 1:
        if winner_flag is False:
            return _unavailable("supplied winner denies the ranked-first user")
        if winner_key is not None and user_key is not None and winner_key != user_key:
            return _unavailable("supplied winner key contradicts the ranked-first user key")
        if winner_key is not None and user_key is None and winner_flag is not True:
            return _unavailable("supplied winner identity cannot be matched to the user")
        if winner_key is None and user_key is not None and winner_flag is not True:
            return _unavailable("supplied winner lacks identity evidence for the user")
        if winner_key is None and user_key is None and winner_flag is not True:
            return _unavailable("supplied winner has no identity evidence for the ranked-first user")
    elif user_rank > 1:
        if winner_flag is True:
            return _unavailable("supplied winner is marked as the user despite the user ranking lower")
        if winner_key is not None and user_key is not None and winner_key == user_key:
            return _unavailable("supplied winner key equals the lower-ranked user key")

    return ArenaVerdict(
        winner=dict(winner_raw),
        user_rank=user_rank,
        user_won=user_rank == 1,
        reason="resolved from explicit winner and user ranks",
    )


def resolve_arena_verdict(payload: dict[str, Any]) -> ArenaVerdict:
    """Resolve a completed Arena payload without guessing or mutating it."""

    if not isinstance(payload, dict):
        return _unavailable("payload is missing or malformed")
    board = payload.get("leaderboard")
    if board is not None:
        return _resolve_board(payload, board)
    return _resolve_explicit(payload)


def _triggers(payload: dict[str, Any]) -> list[dict[str, Any]]:
    triggers = payload.get("critical_historical_triggers") or []
    return [item for item in triggers if isinstance(item, dict)]


def _friendly_kind(kind: Any) -> tuple[str, str]:
    text = str(kind or "event").replace("_", " ").strip()
    lower = text.lower()
    if lower == "iv spike":
        text = "IV spike"
    article = "an" if lower[:1] in {"a", "e", "i", "o", "u"} else "a"
    return article, text


def _trigger_sentence(payload: dict[str, Any]) -> str:
    triggers = _triggers(payload)
    if not triggers:
        return "No strike breach or volatility shock was recorded during the cycle."
    first = triggers[0]
    article, kind = _friendly_kind(first.get("kind", "event"))
    date = str(first.get("date", "—"))
    detail = str(first.get("detail", "")).strip()
    return f"The tape recorded {article} {kind} on {date}: {detail}"


# ---------------------------------------------------------------------------
# Local report
# ---------------------------------------------------------------------------


def _first_place_tie(payload: dict[str, Any], verdict: ArenaVerdict) -> bool | None:
    """Return True only when the rank-one and rank-two rows tie on finite score."""

    if verdict.winner is None or verdict.user_won is None:
        return None
    board = payload.get("leaderboard")
    if not isinstance(board, list) or not board:
        return None
    top: dict[str, Any] | None = None
    second: dict[str, Any] | None = None
    for raw in board:
        if not isinstance(raw, dict):
            return None
        rank = raw.get("rank")
        if rank == 1:
            if top is not None:
                return None
            top = raw
        elif rank == 2:
            if second is not None:
                return None
            second = raw
    if top is None or second is None:
        return None
    top_key, _ = _key_state(top)
    second_key, _ = _key_state(second)
    winner_key, _ = _key_state(verdict.winner)
    if top_key is None or second_key is None or winner_key is None:
        return None
    if top_key == second_key or top_key != winner_key:
        return None
    top_score = _optional_float(top.get("score"))
    second_score = _optional_float(second.get("score"))
    if top_score is None or second_score is None:
        return None
    return top_score == second_score


def _standings_phrase(
    winner_name: str,
    winner: dict[str, Any],
    user_rank: int,
    first_place_tie: bool | None,
) -> str:
    if first_place_tie is True:
        return (
            f"the arena tie-break placed {winner_name} first at rank #1 and you at "
            f"rank #{user_rank}"
        )
    if _optional_float(winner.get("score")) is not None:
        return (
            f"the overall arena score placed {winner_name} first at rank #1 and you at "
            f"rank #{user_rank}"
        )
    return (
        f"the supplied standings placed {winner_name} first at rank #1 and you at "
        f"rank #{user_rank}"
    )

def local_report(payload: dict[str, Any]) -> str:
    user = _snapshot(payload.get("user_portfolio"))
    rival = _snapshot(payload.get("ai_rival_portfolio"))
    selected = _snapshot(payload.get("selected_strategy_asset"))
    triggers = _triggers(payload)
    verdict = resolve_arena_verdict(payload)
    winner = verdict.winner or {}
    currency = str(selected.get("currency", "USD"))
    strategy = str(selected.get("strategy", "strategy"))
    asset = str(selected.get("asset", "the asset"))
    scenario = str(selected.get("scenario", "the scenario"))

    user_return = _optional_float(user.get("return"))
    rival_return = _optional_float(rival.get("return"))
    winner_return = _optional_float(winner.get("return"))
    user_dd = _abs_pct_optional(user.get("max_drawdown"))
    rival_dd = _abs_pct_optional(rival.get("max_drawdown"))
    user_sharpe = _optional_float(user.get("sharpe"))
    rival_sharpe = _optional_float(rival.get("sharpe"))
    user_premium = _money_optional(user.get("premium"), currency)
    rival_premium = _money_optional(rival.get("premium"), currency)
    user_rank = verdict.user_rank
    winner_name = _desk_name(winner, "Desk") if winner else ""
    user_key, _ = _key_state(user)
    first_place_tie = _first_place_tie(payload, verdict)

    summary_lines = [REPORT_HEADINGS[0], ""]
    if verdict.user_won is None:
        summary_lines.append(
            "**Ranking unavailable.** The terminal could not reconcile a unique "
            "rank-one desk with a consistent user rank from this cycle; no outcome is "
            "inferred. The available metrics are preserved below."
        )
    else:
        winner_score = _optional_float(winner.get("score"))
        user_score = _optional_float(user.get("score"))
        tie_phrase = " on the arena tie-break" if first_place_tie is True else ""
        winner_bits = [f"**{winner_name}** won the {scenario} cycle on {asset}{tie_phrase}"]
        if winner_score is not None:
            winner_bits.append(f"with a score of {winner_score:.1f}")
        if winner_return is not None:
            winner_bits.append(f"and a return of {_pct_optional(winner_return)}")
        user_bits = [f"You finished at rank #{user_rank}"]
        if user_score is not None:
            user_bits.append(f"with a score of {user_score:.1f}")
        if user_return is not None:
            user_bits.append(f"and a return of {_pct_optional(user_return)}")
        summary_lines.append(f"{' '.join(winner_bits)}. {' '.join(user_bits)}.")
        summary_lines.extend(["", _return_gap_phrase(user_return, rival_return)])

    summary_lines.extend(
        [
            "",
            "| Desk | Return | Max DD | Sharpe | Premium |",
            "|---|---:|---:|---:|---:|",
            (
                f"| You · {strategy} | {_pct_optional(user_return)} | {user_dd} | "
                f"{_sharpe_optional(user_sharpe)} | {user_premium} |"
            ),
            (
                f"| AlphaVanguard AI | {_pct_optional(rival_return)} | {rival_dd} | "
                f"{_sharpe_optional(rival_sharpe)} | {rival_premium} |"
            ),
        ]
    )
    leaderboard = payload.get("leaderboard") or []
    if isinstance(leaderboard, list):
        for item in leaderboard:
            if not isinstance(item, dict):
                continue
            if item.get("is_user") is True:
                continue
            item_key, _ = _key_state(item)
            if user_key is not None and item_key == user_key:
                continue
            if item_key == "alpha" or str(item.get("name", "")) == "AlphaVanguard AI":
                continue
            summary_lines.append(
                f"| {str(item.get('name', 'Agent'))} | {_pct_optional(item.get('return'))} | "
                f"{_abs_pct_optional(item.get('max_drawdown'))} | "
                f"{_sharpe_optional(item.get('sharpe'))} | "
                f"{_money_optional(item.get('premium'), currency)} |"
            )
    critique: list[str] = [REPORT_HEADINGS[1], ""]
    if verdict.user_won is None:
        critique.append(
            "Ranking unavailable. The leaderboard evidence is incomplete or conflicting, so this "
            "review makes no outcome claim. The metrics above are preserved as recorded."
        )
    elif verdict.user_won:
        critique.append(
            f"You won the cycle, and that execution deserves credit. "
            f"Your {_pct_optional(user_return)} return carried a {user_dd} maximum drawdown versus "
            f"{rival_dd} for AlphaVanguard."
        )
        user_drawdown = _optional_float(user.get("max_drawdown"))
        rival_drawdown = _optional_float(rival.get("max_drawdown"))
        user_premium_yield = _optional_float(user.get("premium_yield"))
        rival_premium_yield = _optional_float(rival.get("premium_yield"))
        if (
            user_drawdown is not None
            and rival_drawdown is not None
            and user_drawdown > rival_drawdown + 0.03
        ):
            critique.append(
                "The win was not free: you accepted materially more peak-to-trough risk. "
                "In a repeat cycle, size the book so a single volatility shock cannot erase "
                "the premium you collected."
            )
        elif (
            user_premium_yield is not None
            and rival_premium_yield is not None
            and user_premium_yield < rival_premium_yield
        ):
            critique.append(
                "Your premium yield lagged the rival desk. You left income on the table while "
                "taking comparable risk, which is the quietest way to underperform."
            )
        else:
            critique.append(
                "The remaining improvement is consistency: convert this result into repeatable "
                "risk-adjusted yield rather than a one-off relative outperformance."
            )
    else:
        reasons: list[str] = []
        if user_return is not None and rival_return is not None:
            gap = round((user_return - rival_return) * 100.0, 1)
            standings = _standings_phrase(winner_name, winner, user_rank, first_place_tie)
            if gap > 0:
                reasons.append(
                    f"Your return was {gap:.1f} percentage points higher than AlphaVanguard's, "
                    f"but {standings}. Return and overall rank are separate measures."
                )
            elif gap < 0:
                reasons.append(
                    f"AlphaVanguard's return was {abs(gap):.1f} percentage points higher than "
                    f"yours. {standings[:1].upper()}{standings[1:]}."
                )
            else:
                reasons.append(
                    f"Your return was effectively equal to AlphaVanguard's; {standings}."
                )
        else:
            standings = _standings_phrase(winner_name, winner, user_rank, first_place_tie)
            reasons.append(
                f"{standings[:1].upper()}{standings[1:]}; the return comparison is unavailable."
            )
        user_drawdown = _optional_float(user.get("max_drawdown"))
        rival_drawdown = _optional_float(rival.get("max_drawdown"))
        user_premium_yield = _optional_float(user.get("premium_yield"))
        rival_premium_yield = _optional_float(rival.get("premium_yield"))
        if (
            user_drawdown is not None
            and rival_drawdown is not None
            and user_drawdown > rival_drawdown + 0.02
        ):
            reasons.append(
                f"Your maximum drawdown reached {user_dd} versus {rival_dd}. That is a "
                "risk-management observation, not a verdict on the macro call."
            )
        if user_sharpe is not None and rival_sharpe is not None and user_sharpe < rival_sharpe:
            reasons.append(
                f"Sharpe of {user_sharpe:.2f} trailed the rival's {rival_sharpe:.2f}; the "
                "book was not paid enough for the volatility it carried."
            )
        if (
            user_premium_yield is not None
            and rival_premium_yield is not None
            and user_premium_yield < rival_premium_yield
        ):
            reasons.append(
                f"Premium collected of {user_premium} under-used the available implied "
                "volatility, especially around the recorded shocks."
            )
        critique.extend(reasons)
    critique.append("")
    critique.append(_trigger_sentence(payload))
    if len(triggers) > 1:
        second = triggers[1]
        article, kind = _friendly_kind(second.get("kind", "event"))
        critique.append(
            f"A second critical marker was {article} {kind} on "
            f"{str(second.get('date', '—'))}: {str(second.get('detail', '')).strip()}"
        )

    recommendation = [REPORT_HEADINGS[2], ""]
    strategy_key = str(selected.get("strategy_key", ""))
    tips = {
        "covered_call": (
            "Scale strike distance with ATR or a 1-sigma move, not a fixed percentage. "
            "Roll up when the short call delta approaches 0.35 and harvest the credit into "
            "the next expiry instead of accepting assignment by default."
        ),
        "cash_secured_put": (
            "Budget collateral at the portfolio level and cap assignment risk per name. "
            "Roll down and out when the short put delta exceeds 0.40, and only sell puts "
            "when the IV percentile is above its 6-month median."
        ),
        "basis_trade": (
            "Stagger futures expiries to avoid a single convergence date and monitor the "
            "funding/margin ladder. Treat the basis as a carry book: size it so a 2-sigma "
            "spot move cannot force a forced unwind."
        ),
        "long_straddle": (
            "Enter long volatility only when the IV percentile is below its realized-move "
            "breakeven, and scale out on vega before the final two weeks. Gamma is only "
            "valuable when the move arrives before theta consumes the debit."
        ),
        "iron_condor": (
            "Place short strikes near the 1-sigma expected move, size wings to cap the "
            "maximum loss at 1-2% of capital, and manage the position at 50% of maximum "
            "credit. Do not sell a condor into a rising IV percentile."
        ),
    }
    recommendation.append(
        tips.get(
            strategy_key,
            "Anchor strike distance to realized volatility, pre-commit the roll rules, and "
            "measure every cycle by return per unit of maximum drawdown rather than by premium "
            "collected alone.",
        )
    )
    recommendation.extend(
        [
            "",
            (
                f"Next-cycle monitor: watch the {str(selected.get('asset', 'asset'))} IV percentile "
                f"and the distance to the short strike. {_trigger_sentence(payload)}"
            ),
        ]
    )

    return "\n".join(summary_lines + [""] + critique + [""] + recommendation).strip()


def validate_report(text: str) -> bool:
    return bool(text) and all(heading in text for heading in REPORT_HEADINGS)


def generate_report(payload: dict[str, Any], client: LLMClient | None = None) -> ArenaReport:
    """Generate the AlphaVanguard report, with a guaranteed local fallback."""

    fallback = local_report(payload)
    if client is None or not client.settings.enabled:
        return ArenaReport(
            markdown=fallback,
            model=LOCAL_CRITIC_MODEL,
            provider="local",
            source="local",
            ok=True,
        )

    if resolve_arena_verdict(payload).user_won is None:
        return ArenaReport(
            markdown=fallback,
            model=LOCAL_CRITIC_MODEL,
            provider=client.settings.provider,
            source="local",
            ok=True,
            error="Ranking unavailable; local critic used without calling the provider.",
        )

    result: LLMResult = client.generate(
        ALPHAVANGUARD_SYSTEM_PROMPT,
        json.dumps(payload, indent=2, default=str),
        role=ROLE_CRITIC,
        max_tokens=1100,
    )
    if not result.ok:
        return ArenaReport(
            markdown=fallback,
            model=LOCAL_CRITIC_MODEL,
            provider=client.settings.provider,
            source="local",
            ok=True,
            error=result.error or "LLM request failed; local critic used.",
        )
    if not validate_report(result.text):
        return ArenaReport(
            markdown=fallback,
            model=LOCAL_CRITIC_MODEL,
            provider=client.settings.provider,
            source="local",
            ok=True,
            error="LLM response did not contain the required three sections; local critic used.",
        )
    return ArenaReport(
        markdown=result.text.strip(),
        model=result.model,
        provider=result.provider,
        source="llm",
        ok=True,
        latency_ms=result.latency_ms,
    )


# ---------------------------------------------------------------------------
# News wire
# ---------------------------------------------------------------------------


def _news_timestamp(payload: dict[str, Any]) -> str:
    selected = _snapshot(payload.get("selected_strategy_asset"))
    window = selected.get("window") or selected.get("as_of") or ""
    text = str(window)
    if "→" in text:
        return text.split("→")[-1].strip()
    return text or "LIVE"


def local_news(payload: dict[str, Any]) -> list[NewsItem]:
    user = _snapshot(payload.get("user_portfolio"))
    rival = _snapshot(payload.get("ai_rival_portfolio"))
    verdict = resolve_arena_verdict(payload)
    winner = verdict.winner or {}
    selected = _snapshot(payload.get("selected_strategy_asset"))
    model_stack = payload.get("model_stack") or []
    triggers = _triggers(payload)
    timestamp = _news_timestamp(payload)
    currency = str(selected.get("currency", "USD"))
    asset = str(selected.get("asset", "the asset"))
    user_return = _optional_float(user.get("return"))
    winner_return = _optional_float(winner.get("return"))
    rival_return = _optional_float(rival.get("return"))
    user_drawdown = _optional_float(user.get("max_drawdown"))
    winner_name = _desk_name(winner, "Rival desk") if winner else "Rival desk"
    critic_model = "local critic"
    news_model = "local newswire"
    if isinstance(model_stack, list):
        for item in model_stack:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role", "")).lower()
            if "critic" in role:
                critic_model = str(item.get("model", critic_model))
            elif "news" in role:
                news_model = str(item.get("model", news_model))

    if verdict.user_won is None:
        first = NewsItem(
            tag="NEON TAPE",
            headline=f"RANKING UNAVAILABLE FOR {asset.upper()} CYCLE",
            detail=(
                "The terminal could not reconcile a unique rank-one desk with a consistent "
                "user rank; metrics are preserved without a verdict."
            ),
            severity="medium",
            timestamp=timestamp,
        )
    else:
        first = NewsItem(
            tag="NEON TAPE",
            headline=f"{winner_name.upper()} TAKES THE {asset} CYCLE",
            detail=(
                f"{winner_name} closes at {_pct_optional(winner_return)} while the user desk "
                f"prints {_pct_optional(user_return)}. AlphaVanguard AI marks "
                f"{_pct_optional(rival_return)}."
            ),
            severity="high" if winner_return is not None and winner_return > 0.1 else "medium",
            timestamp=timestamp,
        )
    items: list[NewsItem] = [
        first,
        NewsItem(
            tag="DESK WATCH",
            headline=(
                f"USER DRAWDOWN {_abs_pct_optional(user.get('max_drawdown'))} AS PREMIUM BOOK "
                f"PRINTS {_money_optional(user.get('premium'), currency)}"
            ),
            detail=(
                "The terminal flags risk-adjusted efficiency as the next battlefield: return "
                f"{_pct_optional(user_return)}, Sharpe {_sharpe_optional(user.get('sharpe'))}."
            ),
            severity="high" if user_drawdown is not None and user_drawdown > 0.15 else "medium",
            timestamp=timestamp,
        ),
    ]
    if triggers:
        trigger = triggers[0]
        trigger_kind = str(trigger.get("kind", "risk")).lower()
        tag = {
            "iv_spike": "VOLTAGE SPIKE",
            "assignment": "ASSIGNMENT ALERT",
            "breach": "STRIKE SHOCK",
            "drawdown": "DRAWDOWN WATCH",
        }.get(trigger_kind, "STRIKE SHOCK")
        items.append(
            NewsItem(
                tag=tag,
                headline=(
                    f"{asset.upper()} EVENT: {str(trigger.get('kind', 'RISK')).replace('_', ' ').upper()} "
                    f"ON {str(trigger.get('date', '—'))}"
                ),
                detail=str(trigger.get("detail", ""))[:220] or "A critical market trigger fired.",
                severity=str(trigger.get("severity", "high")),
                timestamp=str(trigger.get("date", timestamp)),
            )
        )
    else:
        items.append(
            NewsItem(
                tag="CLEAN TAPE",
                headline=f"{asset.upper()} CYCLE CLOSES WITHOUT STRIKE BREACH",
                detail="No critical strike or assignment trigger was recorded by the rival desk.",
                severity="low",
                timestamp=timestamp,
            )
        )
    items.append(
        NewsItem(
            tag="GHOST IN THE MACHINE",
            headline="AI DESKS SIGN THE CYCLE",
            detail=(
                f"Critic {critic_model} and wire model {news_model} stamp the closing tape. "
                "Three autonomous mandates, one market."
            ),
            severity="low",
            timestamp=timestamp,
        )
    )
    return items[:4]


def _normalize_news_item(raw: Any, timestamp: str) -> NewsItem | None:
    if not isinstance(raw, dict):
        return None
    tag = str(raw.get("tag") or "WIRE").strip().upper()[:24]
    headline = str(raw.get("headline") or "").strip()
    detail = str(raw.get("detail") or "").strip()
    if not headline or not detail:
        return None
    severity = str(raw.get("severity") or "medium").strip().lower()
    if severity not in {"high", "medium", "low"}:
        severity = "medium"
    return NewsItem(
        tag=tag,
        headline=headline[:120],
        detail=detail[:260],
        severity=severity,
        timestamp=timestamp,
    )


def generate_news(payload: dict[str, Any], client: LLMClient | None = None) -> NewsBundle:
    fallback = local_news(payload)
    timestamp = _news_timestamp(payload)
    if client is None or not client.settings.enabled:
        return NewsBundle(items=fallback, source="local", provider="local", ok=True)

    if resolve_arena_verdict(payload).user_won is None:
        return NewsBundle(
            items=fallback,
            model=LOCAL_NEWS_MODEL,
            provider=client.settings.provider,
            source="local",
            ok=True,
            error="Ranking unavailable; local newswire used without calling the provider.",
        )

    result = client.generate(
        NEWS_SYSTEM_PROMPT,
        json.dumps(payload, indent=2, default=str),
        role=ROLE_NEWS,
        max_tokens=700,
    )
    if not result.ok:
        return NewsBundle(
            items=fallback,
            model=LOCAL_NEWS_MODEL,
            provider=client.settings.provider,
            source="local",
            ok=True,
            error=result.error or "LLM request failed; local newswire used.",
        )
    raw_items = extract_json_array(result.text)
    if not raw_items:
        return NewsBundle(
            items=fallback,
            model=LOCAL_NEWS_MODEL,
            provider=client.settings.provider,
            source="local",
            ok=True,
            error="LLM response was not a JSON array; local newswire used.",
        )
    items = [item for item in (_normalize_news_item(raw, timestamp) for raw in raw_items) if item]
    if len(items) < 3:
        return NewsBundle(
            items=fallback,
            model=LOCAL_NEWS_MODEL,
            provider=client.settings.provider,
            source="local",
            ok=True,
            error="LLM returned too few valid news items; local newswire used.",
        )
    return NewsBundle(
        items=items[:5],
        model=result.model,
        provider=result.provider,
        source="llm",
        ok=True,
        latency_ms=result.latency_ms,
    )
