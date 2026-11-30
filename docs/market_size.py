"""Rough US market size for Elastic Machines. Sources and reasoning: docs/market-size.md.

    python3 docs/market_size.py

Engineering-team sizes are assumed to follow the same Pareto (Zipf) law as US firm sizes, so the
number of companies falls about tenfold for every tenfold increase in size.
"""
from math import log

FEE_PER_USER = 200 * 0.50 * 0.25 * 0.20  # $/month per Claude Code user: spend x in scope x net savings x our 20%
COST = 470  # $/month to serve an account (proposal, section 3)
BREAK_EVEN_USERS = 95  # $19,000 a month of Claude Code spend at $200 per user


def companies(lo: float, hi: float, a: float) -> float:
    """Relative number of companies with lo <= engineers < hi."""
    return lo**-a - hi**-a


def mean(lo: float, hi: float, a: float) -> float:
    """Average engineers per company in [lo, hi)."""
    if abs(a - 1) < 1e-9:
        return log(hi / lo) / (1 / lo - 1 / hi)
    return a / (a - 1) * (lo ** (1 - a) - hi ** (1 - a)) / (lo**-a - hi**-a)


def developer_share(lo: float, hi: float, a: float, smallest: float = 1, largest: float = 50_000) -> float:
    """Share of all developers who work in a company with lo to hi engineers."""
    return companies(lo, hi, a) * mean(lo, hi, a) / (companies(smallest, largest, a) * mean(smallest, largest, a))


def funnel(devs, a, uses_claude_code, per_token, active, lo=50, hi=300) -> dict:
    band = devs * developer_share(lo, hi, a) / mean(lo, hi, a)
    reachable = band * uses_claude_code * per_token
    threshold = max(lo, BREAK_EVEN_USERS / active)  # engineers needed for 95 Claude Code users
    accounts = reachable * companies(threshold, hi, a) / companies(lo, hi, a)
    fee = FEE_PER_USER * active * mean(threshold, hi, a)
    return {
        "companies": band,
        "reachable": reachable,
        "min engineers": threshold,
        "accounts": accounts,
        "fee $/mo": fee,
        "ARR $M": accounts * fee * 12 / 1e6,
        "after serving $M": accounts * (fee - COST) * 12 / 1e6,
    }


#            US developers  Zipf a  use Claude Code  per token  engineers using it
SCENARIOS = {
    "literal": (1.9e6, 1.0, 0.80, 0.50, 1.00),  # the instructor's question: 95 engineers, all on Claude Code
    "low": (1.7e6, 1.06, 0.70, 0.30, 0.50),
    "base": (1.9e6, 1.0, 0.80, 0.50, 0.60),
    "high": (2.1e6, 0.9, 0.90, 0.70, 0.75),
}

if __name__ == "__main__":
    assert abs(FEE_PER_USER - 5) < 1e-9
    assert abs(mean(50, 300, 1) - 107.5) < 0.5
    assert abs(mean(50, 300, 1 + 1e-6) - mean(50, 300, 1)) < 0.01
    assert abs(companies(95, 300, 1) / companies(50, 300, 1) - 0.432) < 1e-3

    for lo, hi in ((150, 2000), (50, 300), (300, 2000)):
        print(f"\nCompanies with {lo:,}-{hi:,} engineers")
        print(f"{'':9}" + "".join(f"{column:>17}" for column in funnel(*SCENARIOS['base'], lo, hi)))
        for name, inputs in SCENARIOS.items():
            row = funnel(*inputs, lo, hi)
            print(f"{name:9}" + "".join(f"{value:>17,.1f}" if "$M" in key else f"{value:>17,.0f}" for key, value in row.items()))
