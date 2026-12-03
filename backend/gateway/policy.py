"""Turns Jev's answers into a tier. No I/O (one setting from the environment), so the eval replays exactly
what production ran: it passes its own confidence.
"""
import os
from typing import NamedTuple


class Tier(NamedTuple):
    name: str  # the request log stores it
    model: str
    label: str
    effort: str | None = None  # None keeps whatever the client sent


LEVELS = 4  # one tier per Jev complexity level

# Cheapest first.
TIERS = [
    Tier("haiku", "claude-haiku-5-5", "Haiku 5.5", "medium"),
    Tier("haiku-high", "claude-haiku-5-5", "Haiku 5.5, high effort", "high"),
    Tier("sonnet", "claude-sonnet-5-5", "Sonnet 5.5"),
    Tier("opus", "claude-opus-5-5", "Opus 5.5"),
]

# The model a client asks for is a ceiling, and is always the model on that rung. Others pass through.
CEILINGS = {"claude-opus-5-5": 3, "claude-sonnet-5-5": 2}

LEVEL_OF = {tier.name: level for level, tier in enumerate(TIERS)}
LABEL_OF = {tier.name: tier.label for tier in TIERS}


def model_label(model: str) -> str:
    """A ceiling model's display name, or the raw id for anything else."""
    return TIERS[CEILINGS[model]].label if model in CEILINGS else model


QUESTIONS = {
    "complexity": {
        "type": "score",
        "instructions": "How capable a model does answering this request well require?",
        # One level per tier, lowest first.
        "criteria": [
            "Trivial: rewording, formatting, a one-step fact or formula",
            "Routine: a short summary, a simple script, a clear how-to",
            "Involved: several steps, tradeoffs, or non-trivial code",
            "Expert: hard reasoning, architecture, debugging across many parts",
        ],
    },
    "task": {
        "type": "choice",
        "instructions": "What kind of work is this request?",
        "criteria": {
            "transform": "Rewrite, translate, format, extract or summarize text the user supplied",
            "answer": "Answer a question or give advice from general knowledge",
            "code": "Write, change or debug code",
            "analysis": "Reason through data, plans or decisions with tradeoffs",
        },
    },
    "stakes": {
        "type": "noul",
        "instructions": "A subtly wrong answer to this request would cost the user significant time, money or trust.",
    },
}

TASK_FLOOR = {"transform": 0, "answer": 0, "code": 1, "analysis": 2}
# The operating point. eval/sweep.py picks one per router on train; set it with the CONFIDENCE env var.
CONFIDENCE = float(os.environ.get("CONFIDENCE", "0.9"))
# Bump a tier only when Jev thinks high stakes more likely than not. At 0.3, live Claude Code sessions
# (Jev scores even a one-line fix at 0.35-0.39) all went to Opus, and nothing was saved.
STAKES_BUMP = 0.5


def choose_tier(answers: dict, confidence: float = CONFIDENCE, floor: int = 0) -> int:
    """Lowest tier we're `confidence` sure is enough, so any doubt rounds up, and never below `floor`."""
    levels = answers["complexity"]["probabilities"]
    tier, covered = LEVELS - 1, 0.0
    for level in range(LEVELS):
        covered += levels[str(level)]
        if covered >= confidence:
            tier = level
            break

    tasks = answers["task"]["probabilities"]
    plausible = [TASK_FLOOR[task] for task, p in tasks.items() if p >= 1 - confidence]
    tier = max(tier, *plausible, floor)

    if answers["stakes"]["noul"] >= STAKES_BUMP:
        tier += 1
    return min(tier, LEVELS - 1)


def own_tier(p_sonnet_enough: float, confidence: float = CONFIDENCE, floor: int = 0) -> int:
    """Our own router: Sonnet when we're `confidence` sure it finishes the task, otherwise Opus.
    Same round-up rule and knobs as choose_tier, so the strictness ladder drives both routers."""
    # ponytail: Sonnet or Opus only. Add a "Haiku is enough" model if the eval shows Haiku finishing coding tasks.
    return max(floor, 2 if p_sonnet_enough >= confidence else 3)
