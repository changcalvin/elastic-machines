"""Picks the tier for a request, with Jev or our own trained router (ROUTER=jev|own). The tier
rules live in policy.py; the rest is plain code."""
import hashlib
import json
import logging
import os
import re
import time
from typing import NamedTuple

import httpx

from . import store
from .policy import CEILINGS, QUESTIONS, choose_tier, own_tier
from .pricing import JEV_INPUT
from .tuning import LADDER

JEV_URL = os.environ.get("JEV_URL", "https://api.typesafe.ai/v1/systemone")  # TypeSafe's own API
JEV_KEY = os.environ.get("JEV_API_KEY", "")
JEV_MODEL = "jev-1.13.0"
JEV_TIMEOUT_S = 2.0
MAX_PROMPT_CHARS = 20_000  # stays under Jev's 32K-token state limit even at 1 token per char
REASK_WINDOW_S = 1800
# Claude Code puts CLAUDE.md and other context into the user's message. Nobody typed it, and left
# in it makes every first prompt look alike to a router and hides re-asks.
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)

ROUTER = os.environ.get("ROUTER", "jev")
OWN_TASK = "code"  # our router is trained on coding sessions, so it shares the code task's strictness
MODEL = None
if ROUTER == "own":
    import joblib  # only needed here, from the router extra

    # The file is ours, made by train_router.py. Never point this at a model from somewhere else:
    # loading it runs code.
    MODEL = joblib.load(os.environ.get("ROUTER_MODEL", "router.joblib"))
elif ROUTER != "jev":
    raise SystemExit(f"ROUTER must be jev or own, not {ROUTER!r}")

logger = logging.getLogger(__name__)


class Decision(NamedTuple):
    tier: int | None  # None passes the request through untouched
    route: str
    key: str | None = None
    prompt: str | None = None
    router_ms: float | None = None
    router_usd: float | None = None
    answers: dict | None = None
    task: str | None = None
    rung: int | None = None  # the strictness this conversation was routed under


class RouterResult(NamedTuple):
    tier: int
    answers: dict  # logged for replay and calibration
    input_tokens: int  # what Jev billed; 0 for our own router
    task: str
    rung: int


def text_of(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


def normalized(text: str) -> str:
    return " ".join(text.lower().split())


def digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def in_scope(body: dict) -> bool:
    """Text requests only. Malformed ones pass through so the Claude API gives its own error."""
    messages = body.get("messages")
    if not messages or not isinstance(messages, list) or not isinstance(body.get("output_config", {}), dict):
        return False
    for message in messages:
        if not isinstance(message, dict):
            return False
        content = message.get("content")
        if isinstance(content, list) and any(
            isinstance(block, dict) and block.get("type") in ("image", "document") for block in content
        ):
            return False
    return True


def last_user_message(messages: list) -> dict:
    """Claude Code can append system messages after the user's turn, so the last message isn't always it."""
    return next((m for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "user"), {})


def tool_results(message: dict) -> list[dict]:
    content = message.get("content")
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict) and block.get("type") == "tool_result"]


def latest_prompt(messages: list) -> str:
    """What the person last typed. Empty on tool-loop turns, which nobody typed."""
    message = last_user_message(messages)
    return "" if tool_results(message) else REMINDER.sub("", text_of(message)).strip()


# Summary lines of pytest, jest, vitest and cargo test. Zero failures doesn't count as failing.
# ponytail: those runners only. Add go test's "--- FAIL" and "ok <pkg>" lines if customers use Go.
TESTS_FAILED = re.compile(r"\b[1-9]\d* failed\b")
TESTS_PASSED = re.compile(r"\b[1-9]\d* passed\b")


def test_outcome(messages: list) -> str | None:
    """'failed' or 'passed' if the tool results just sent back include a test run, else None.
    The agent's last test run in a session is the production signal that covers tool-call turns."""
    outputs = [text_of({"content": block.get("content")}) for block in tool_results(last_user_message(messages))]
    if any(TESTS_FAILED.search(output) for output in outputs):
        return "failed"
    if any(TESTS_PASSED.search(output) for output in outputs):
        return "passed"
    return None


def is_reask(known, prompt: str | None) -> bool:
    # ponytail: exact match after normalizing, so paraphrases aren't caught. Add a Jev similarity question if the eval shows misses.
    return bool(prompt) and prompt == known["last_prompt"] and time.time() - known["last_at"] < REASK_WINDOW_S


async def jev_answers(http: httpx.AsyncClient, body: dict, prompt: str) -> tuple[dict, int]:
    """Jev's answers and billed input tokens, exactly as production asks. The eval calls this too."""
    state = {
        "system_prompt": text_of({"content": body.get("system")})[:2000],
        "request": prompt,
        "earlier_turns": len(body["messages"]) - 1,
        "tools_available": len(body.get("tools") or []),
    }
    response = await http.post(
        JEV_URL,
        headers={"Authorization": f"Bearer {JEV_KEY}"},
        json={"model": JEV_MODEL, "state": state, "questions": QUESTIONS},
        timeout=JEV_TIMEOUT_S,
    )
    response.raise_for_status()
    result = response.json()
    return result["answers"], result["usage"]["input_tokens"]


async def ask_jev(http: httpx.AsyncClient, body: dict, prompt: str, team: str) -> RouterResult | None:
    """The tier for this request at the current strictness, or None so the caller rounds up."""
    if not prompt or not JEV_KEY or len(prompt) > MAX_PROMPT_CHARS:
        return None
    try:
        answers, input_tokens = await jev_answers(http, body, prompt)
        task = answers["task"]["choice"]
        rung = store.current_rung(task, team)
        return RouterResult(choose_tier(answers, *LADDER[rung]), answers, input_tokens, task, rung)
    except (httpx.HTTPError, AttributeError, KeyError, TypeError, ValueError) as exc:
        logger.warning("Jev unavailable, rounding up: %r", exc)
        return None


def ask_own(prompt: str, team: str) -> RouterResult | None:
    """Our trained router's tier at the current strictness, or None so the caller rounds up."""
    if not prompt:
        return None
    try:
        p = float(MODEL.predict_proba([prompt])[0][1])
    except Exception as exc:  # a broken model file must not take requests down with it
        logger.warning("Own router failed, rounding up: %r", exc)
        return None
    rung = store.current_rung(OWN_TASK, team)
    return RouterResult(own_tier(p, *LADDER[rung]), {"own": {"p_sonnet_enough": p}}, 0, OWN_TASK, rung)


async def decide(http: httpx.AsyncClient, body: dict, team: str, session_id: str | None) -> Decision:
    ceiling = CEILINGS.get(body["model"])
    if ceiling is None or not in_scope(body):
        return Decision(None, "passthrough")

    messages = body["messages"]
    # ponytail: compaction rewrites the first message, so it starts a new conversation that can route lower.
    # Only cached context is lost at that point anyway. Key on the session alone if the eval says otherwise.
    key = digest(team, session_id, normalized(text_of(messages[0])))
    typed = latest_prompt(messages)
    prompt = digest(normalized(typed)) if typed else None

    known = store.conversation(key)
    if known:
        tier = min(known["tier"], ceiling)
        if is_reask(known, prompt) and tier < ceiling:
            store.set_tier(key, tier + 1)
            return Decision(tier + 1, "escalated", key, prompt, task=known["task"], rung=known["rung"])
        return Decision(tier, "sticky", key, prompt, task=known["task"], rung=known["rung"])

    started = time.perf_counter()
    result = ask_own(typed, team) if ROUTER == "own" else await ask_jev(http, body, typed, team)
    router_ms = (time.perf_counter() - started) * 1000
    if result is None:
        store.add_conversation(key, ceiling)
        return Decision(ceiling, "round_up", key, prompt, router_ms)

    tier = min(result.tier, ceiling)
    store.add_conversation(key, tier, result.task, result.rung)
    router_usd = result.input_tokens * JEV_INPUT / 1_000_000
    return Decision(tier, "routed", key, prompt, router_ms, router_usd, result.answers, result.task, result.rung)
