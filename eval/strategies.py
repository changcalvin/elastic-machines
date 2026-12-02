"""The routing strategies, scored by lookup, and the statistics the report needs. No I/O.

A strategy picks one rung per task. Its outcome on that task is the first run of that rung, except:
- a cheaper rung that failed on an API error (400 or 404) "would have rounded up", as the gateway resends
  those on the requested model: cost of the cheap attempt plus Opus's run, with Opus's outcome;
- the Sonnet-then-Opus cascade pays for Sonnet, plus Opus when Sonnet failed (an upper bound: it uses the
  hidden tests, which production doesn't have).
"""
from __future__ import annotations

import math
import random
import statistics
from typing import Callable, NamedTuple, Optional

ROUND_UP_ERRORS = ("api_400", "api_404")


class Outcome(NamedTuple):
    task_id: str
    rung: str
    passed: bool
    cost: float
    seconds: float
    turns: Optional[float]


class Run(NamedTuple):
    passed: bool
    cost: float
    seconds: float
    turns: Optional[float]
    error: str


def as_run(row: dict) -> Run:
    return Run(row["passed"] == "1", float(row["cost_usd"] or 0), float(row["seconds"] or 0),
               float(row["turns"]) if row.get("turns") not in (None, "") else None, row.get("error") or "")


class MissingRun(LookupError):
    pass


def lookup(runs: dict, task_id: str, rung: str) -> Run:
    try:
        return runs[(task_id, rung)]
    except KeyError:
        raise MissingRun(f"no run 1 for {task_id} on {rung}") from None


def outcome(runs: dict, task_id: str, rung: str) -> Outcome:
    run = lookup(runs, task_id, rung)
    if rung != "opus" and run.error.startswith(ROUND_UP_ERRORS):
        opus = lookup(runs, task_id, "opus")
        return Outcome(task_id, rung, opus.passed, run.cost + opus.cost, run.seconds + opus.seconds,
                       _add(run.turns, opus.turns))
    return Outcome(task_id, rung, run.passed, run.cost, run.seconds, run.turns)


def cascade(runs: dict, task_id: str) -> Outcome:
    sonnet = outcome(runs, task_id, "sonnet")
    if sonnet.passed:
        return sonnet._replace(rung="sonnet")
    opus = lookup(runs, task_id, "opus")
    return Outcome(task_id, "sonnet+opus", opus.passed, sonnet.cost + opus.cost, sonnet.seconds + opus.seconds,
                   _add(sonnet.turns, opus.turns))


def _add(a, b):
    return None if a is None or b is None else a + b


# ---------- the pickers ----------

RUNGS = ["haiku", "haiku-high", "sonnet", "opus"]  # same order as gateway.policy.TIERS


def words(prompt: str) -> int:
    return len(prompt.split())


def rule_pick(prompt: str, max_words: float) -> str:
    """The simple rule: Sonnet if the prompt is under N words, else Opus."""
    return "sonnet" if words(prompt) < max_words else "opus"


def jev_pick(answers: dict, confidence: float, choose_tier: Callable) -> str:
    return RUNGS[choose_tier(answers, confidence)]


def own_pick(p_sonnet_enough: float, confidence: float, own_tier: Callable) -> str:
    return RUNGS[own_tier(p_sonnet_enough, confidence)]


# ---------- statistics ----------

def bootstrap_indices(n: int, draws: int = 10_000, seed: int = 0) -> list[list[int]]:
    """One shared set of resamples over tasks, so every strategy is compared on the same draws (paired)."""
    rng = random.Random(seed)
    return [[rng.randrange(n) for _ in range(n)] for _ in range(draws)]


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolated percentile, q in [0, 1]."""
    ordered = sorted(values)
    if not ordered:
        return math.nan
    pos = q * (len(ordered) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def cost_per_completed(outcomes: list[Outcome]) -> Optional[float]:
    passed = sum(o.passed for o in outcomes)
    return sum(o.cost for o in outcomes) / passed if passed else None


def cost_interval(outcomes: list[Outcome], draws: list[list[int]]) -> tuple[Optional[float], Optional[float]]:
    """95% bootstrap interval on cost per completed task. Resamples where nothing passed have no value
    and are left out."""
    values = []
    for idx in draws:
        passed = sum(outcomes[i].passed for i in idx)
        if passed:
            values.append(sum(outcomes[i].cost for i in idx) / passed)
    if not values:
        return None, None
    return percentile(values, 0.025), percentile(values, 0.975)


def paired_difference_interval(ours: list[Outcome], opus: list[Outcome], draws: list[list[int]]) -> tuple[float, float]:
    """95% bootstrap interval on (completion rate − Opus's), resampling tasks so the pairing is kept."""
    n = len(ours)
    diffs = [sum(ours[i].passed - opus[i].passed for i in idx) / n for idx in draws]
    return percentile(diffs, 0.025), percentile(diffs, 0.975)


def discordant(ours: list[Outcome], opus: list[Outcome]) -> tuple[int, int]:
    """b: Opus passed and this strategy failed. c: this strategy passed and Opus failed."""
    b = sum(o.passed and not s.passed for s, o in zip(ours, opus))
    c = sum(s.passed and not o.passed for s, o in zip(ours, opus))
    return b, c


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value: a binomial test of b against b + c at one half."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def five_point_verdict(low: float, high: float, margin: float = 0.05) -> str:
    """The proposal's rule: pass if the paired interval's lower bound is at least −5 points. If the interval
    reaches below −5 points but not all of it, the honest answer is inconclusive."""
    if low >= -margin:
        return "pass"
    if high < -margin:
        return "fail"
    return "inconclusive"


def median(values: list) -> Optional[float]:
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None
