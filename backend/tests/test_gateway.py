"""Fake Jev and Claude APIs behind httpx.MockTransport. Run with: pytest"""
import asyncio
import csv
import json
import os
from pathlib import Path

os.environ.update(
    ANTHROPIC_API_KEY="sk-upstream",
    JEV_API_KEY="jev-key",
    ADMIN_TOKEN="admin-token",
    GATEWAY_KEYS="good-key:platform,other-key:support",
    DB_PATH=":memory:",
    SHADOW_RATE="0",
)

import random
import subprocess
import sys

import httpx
import httpx2
import pytest
from anthropic import AsyncAnthropic

from gateway import judge, main, router, shadow, store, tuning
from gateway.policy import CEILINGS, CONFIDENCE, LEVELS, TIERS, choose_tier
from gateway.pricing import cost_usd
from gateway.router import JEV_URL
from gateway.sse import Meter
from gateway.tuning import DEFAULT_RUNG, LADDER, TOP_RUNG, Segment, observe, wilson


def jev_answers(levels=(1, 0, 0, 0), task="transform", stakes=0.0):
    return {
        "complexity": {"type": "score", "probabilities": {str(i): p for i, p in enumerate(levels)}},
        "task": {"type": "choice", "choice": task, "probabilities": {task: 1}},
        "stakes": {"type": "noul", "noul": stakes},
    }


class FakeNetwork:
    """Stands in for both Jev and the Claude API, and records what each received."""

    def __init__(self, answers=None):
        self.answers = answers or jev_answers()
        self.jev_status = 200
        self.stop_reason = "end_turn"
        self.claude_status = [200]  # consumed one per call; the last value repeats
        self.claude_raises = None  # set to an httpx error to make the Claude call fail at the transport
        self.usage = {"input_tokens": 100, "output_tokens": 50}
        self.stream_stop_reason = None  # overrides stop_reason for streamed responses only (e.g. a truncated reference)
        self.jev_calls = []
        self.claude_calls = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == JEV_URL:
            self.jev_calls.append(json.loads(request.content))
            return httpx.Response(self.jev_status, json={"answers": self.answers, "usage": {"input_tokens": 1000}})

        self.claude_calls.append(request)
        if self.claude_raises:
            raise self.claude_raises
        status = self.claude_status.pop(0) if len(self.claude_status) > 1 else self.claude_status[0]
        if status != 200:
            return httpx.Response(status, json={"type": "error", "error": {"message": "nope"}}, headers={"retry-after": "7"})
        body = json.loads(request.content)
        stop = self.stop_reason
        if body.get("stream"):
            return httpx.Response(200, content=chunked(sse(body["model"], self.stream_stop_reason or stop)), headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "content": [{"type": "text", "text": f"answer from {body['model']}"}],
                "stop_reason": stop,
                "usage": self.usage,
            },
        )

    def sent(self, index=-1) -> dict:
        return json.loads(self.claude_calls[index].content)


def sse(model: str, stop_reason: str = "end_turn") -> bytes:
    delta = {"type": "text_delta", "text": f"answer from {model}"}
    events = [
        ("message_start", {"message": {"model": model, "usage": {"input_tokens": 100, "output_tokens": 1}}}),
        ("ping", {"type": "ping"}),
        ("content_block_delta", {"delta": delta}),
        ("message_delta", {"delta": {"stop_reason": stop_reason}, "usage": {"output_tokens": 50}}),
        ("message_stop", {}),
    ]
    return b"".join(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode() for name, data in events)


async def chunked(data: bytes, size: int = 7):
    """Network chunks don't line up with SSE events."""
    for start in range(0, len(data), size):
        yield data[start : start + size]


class FakeJudge:
    """Answers the SDK's call. `winner` is 'routed', 'reference' or 'same'; the test never needs to
    know which side was labelled A, because the judge reads the answers it's given."""

    def __init__(self):
        self.winner = "same"
        self.status = 200
        self.stop_reason = "end_turn"  # set to "refusal" to make the judge decline at 200
        self.calls = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.calls.append(json.loads(request.content))
        if self.status != 200:
            return httpx2.Response(self.status, json={"type": "error", "error": {"type": "api_error", "message": "x"}})
        prompt = self.calls[-1]["messages"][0]["content"]
        first = prompt.split("<answer_a>")[1].split("</answer_a>")[0]
        routed_side = "B" if "claude-opus-5-5" in first else "A"
        better = {"same": "same", "routed": routed_side, "reference": "A" if routed_side == "B" else "B"}[self.winner]
        return httpx2.Response(
            200,
            json={
                "id": "msg_judge",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": [{"type": "text", "text": json.dumps({"better": better})}],
                "stop_reason": self.stop_reason,
                "stop_sequence": None,
                "usage": {"input_tokens": 400, "output_tokens": 20},
            },
        )


@pytest.fixture
def net():
    for table in ("conversations", "requests", "checks", "segments", "moves"):
        store.db.execute(f"DELETE FROM {table}")
    fake = FakeNetwork()
    main.http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return fake


@pytest.fixture
def checked(net, monkeypatch):
    """Every eligible answer gets a quality check."""
    monkeypatch.setattr(shadow, "RATE", 1.0)
    monkeypatch.setattr(shadow, "DAILY_BUDGET_USD", 25.0)
    fake = FakeJudge()
    monkeypatch.setattr(
        judge,
        "client",
        AsyncAnthropic(api_key="x", base_url="http://judge.test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(fake))),
    )
    return fake


def call(method: str, path: str, **kwargs) -> httpx.Response:
    async def go():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
            response = await client.request(method, path, **kwargs)
        await shadow.drain()
        return response

    return asyncio.run(go())


def ask(prompt="reword this email", model="claude-opus-5-5", key="good-key", headers=None, **fields) -> httpx.Response:
    body = {"model": model, "max_tokens": 100, "messages": [{"role": "user", "content": prompt}], **fields}
    return call("POST", "/v1/messages", json=body, headers={"x-api-key": key, **(headers or {})})


def last_logged() -> dict:
    return dict(store.db.execute("SELECT * FROM requests ORDER BY id DESC LIMIT 1").fetchone())


@pytest.mark.parametrize(
    "answers, expected",
    [
        (jev_answers((0.95, 0.05, 0, 0)), 0),
        (jev_answers((0.5, 0.45, 0.05, 0)), 1),  # torn between two tiers: rounds up
        (jev_answers((0.5, 0.3, 0.2, 0)), 2),
        (jev_answers(task="code"), 1),
        (jev_answers(task="analysis"), 2),
        (jev_answers(stakes=0.5), 1),
        (jev_answers(stakes=0.35), 0),  # what Jev gives a one-line fix: not a bump
        (jev_answers((0, 0, 0, 1), stakes=0.9), 3),  # never past the top tier
    ],
)
def test_policy_rounds_up(answers, expected):
    assert choose_tier(answers) == expected


def test_lower_confidence_bar_routes_lower():
    answers = jev_answers((0.7, 0.25, 0.05, 0))
    assert choose_tier(answers, confidence=0.6) == 0
    assert choose_tier(answers, confidence=0.9) == 1


def test_cost_uses_the_long_prompt_haiku_rates_and_cache_rates():
    assert cost_usd("claude-haiku-5-5", {"input_tokens": 1_000_000}) == pytest.approx(0.50 * 1)
    assert cost_usd("claude-haiku-5-5", {"input_tokens": 100_000, "output_tokens": 1000}) == pytest.approx(0.0105)
    usage = {
        "input_tokens": 1000,
        "cache_read_input_tokens": 1000,
        "cache_creation_input_tokens": 2000,
        "cache_creation": {"ephemeral_5m_input_tokens": 1000, "ephemeral_1h_input_tokens": 1000},
    }
    assert cost_usd("claude-opus-5-5", usage) == pytest.approx((4 + 0.2 + 4 * 1.25 + 4 * 2) / 1000)
    assert cost_usd("claude-opus-4-8", usage) is None


def test_routes_down_and_keeps_the_real_model_invisible(net):
    response = ask()
    assert net.sent()["model"] == "claude-haiku-5-5"
    assert net.sent()["output_config"]["effort"] == "medium"
    assert response.json()["model"] == "claude-opus-5-5"

    logged = last_logged()
    assert (logged["tier"], logged["route"], logged["requested_model"]) == ("haiku", "routed", "claude-opus-5-5")
    assert logged["cost_usd"] == pytest.approx((100 * 0.10 + 50 * 0.50) / 1e6)
    assert logged["baseline_usd"] == pytest.approx((100 * 4 + 50 * 20) / 1e6)
    assert logged["router_usd"] == pytest.approx(1000 * 0.042 / 1e6)


def test_streaming_relays_every_event_and_hides_the_model(net):
    response = ask(stream=True)
    assert response.headers["content-type"].startswith("text/event-stream")
    events = response.content.split(b"\n\n")
    assert [e.split(b"\n")[0].removeprefix(b"event: ").decode() for e in events[:-1]] == [
        "message_start", "ping", "content_block_delta", "message_delta", "message_stop",
    ]
    assert b'"model": "claude-haiku-5-5"' not in response.content
    assert b'"model": "claude-opus-5-5"' in events[0]

    logged = last_logged()
    assert (logged["input_tokens"], logged["output_tokens"], logged["stop_reason"]) == (100, 50, "end_turn")


def test_effort_keeps_other_output_config_fields(net):
    ask(output_config={"effort": "xhigh", "format": {"type": "json_schema"}})
    assert net.sent()["output_config"] == {"effort": "medium", "format": {"type": "json_schema"}}


def test_sonnet_request_is_never_sent_above_sonnet(net):
    net.answers = jev_answers((0, 0, 0, 1))
    ask(model="claude-sonnet-5-5")
    assert net.sent()["model"] == "claude-sonnet-5-5"


def test_conversation_stays_on_one_model_without_asking_jev_again(net):
    # Claude Code moves cache_control between turns, so the first message's JSON changes while its text doesn't.
    first = {"role": "user", "content": [{"type": "text", "text": "hi", "cache_control": {"type": "ephemeral"}}]}
    ask(messages=[first])
    ask(messages=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}, {"role": "user", "content": "more"}])
    assert len(net.jev_calls) == 1
    assert net.sent()["model"] == "claude-haiku-5-5"
    assert last_logged()["route"] == "sticky"


def test_same_first_message_in_two_sessions_routes_separately(net):
    ask(headers={"x-claude-code-session-id": "a"})
    ask(headers={"x-claude-code-session-id": "b"})
    assert len(net.jev_calls) == 2


def test_regenerate_escalates_one_tier_and_logs_it(net):
    ask()
    ask("  Reword THIS email ")
    assert net.sent()["output_config"]["effort"] == "high"
    assert last_logged()["route"] == "escalated"
    assert last_logged()["tier"] == "haiku-high"

    ask()
    assert net.sent()["model"] == "claude-sonnet-5-5"
    assert "output_config" not in net.sent()


def test_client_retry_after_a_failure_is_not_a_reask(net):
    net.claude_status = [529, 200]
    ask()
    assert last_logged()["status"] == 529
    ask()
    assert last_logged()["route"] == "sticky"
    assert last_logged()["tier"] == "haiku"


def test_tool_loop_turns_are_not_reasks(net):
    turn = [
        {"role": "user", "content": "fix the bug"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "run", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]},
    ]
    for _ in range(3):
        ask(messages=turn)
    assert last_logged()["route"] == "sticky"


def test_system_reminder_after_the_prompt_does_not_hide_a_reask(net):
    messages = [{"role": "user", "content": "reword this"}, {"role": "system", "content": "reminder"}]
    for _ in range(2):
        ask(messages=messages)
    assert last_logged()["route"] == "escalated"


def test_the_same_prompt_after_the_reask_window_is_not_a_reask(net):
    ask()
    store.db.execute("UPDATE conversations SET last_at = last_at - ?", (router.REASK_WINDOW_S + 1,))
    ask()  # the same prompt again, but the 30-minute re-ask window has passed
    assert last_logged()["route"] == "sticky"  # a fresh turn, not an escalation
    assert last_logged()["tier"] == "haiku"


def test_a_reask_at_the_ceiling_cannot_escalate_above_it(net):
    net.jev_status = 500  # Jev down, so the session rounds up to the requested model (Opus, the ceiling)
    ask()
    assert last_logged()["route"] == "round_up"
    ask()  # the same prompt again: already at the ceiling, so there is nowhere to escalate to
    assert last_logged()["route"] == "sticky"
    assert net.sent()["model"] == "claude-opus-5-5"
    assert len(net.jev_calls) == 1  # the sticky turn doesn't ask Jev again


def test_a_later_turn_requesting_a_cheaper_model_lowers_the_ceiling(net):
    net.answers = jev_answers((0, 0, 0, 1))  # a hard task: with Opus requested the session sits on Opus
    ask(model="claude-opus-5-5")
    assert net.sent()["model"] == "claude-opus-5-5"
    ask(model="claude-sonnet-5-5")  # same conversation, now asking for Sonnet: the ceiling drops
    assert net.sent()["model"] == "claude-sonnet-5-5"  # sticky tier is clamped down, never above the request
    assert last_logged()["route"] == "sticky"


def test_jev_failure_rounds_up_to_the_requested_model(net):
    net.jev_status = 500
    ask()
    assert net.sent()["model"] == "claude-opus-5-5"
    assert last_logged()["route"] == "round_up"


def test_malformed_jev_answer_rounds_up(net):
    net.answers = {"complexity": {"type": "score"}}
    ask()
    assert last_logged()["route"] == "round_up"


def test_oversized_prompt_skips_jev_and_rounds_up(net):
    ask("x" * 20_001)
    assert net.jev_calls == []
    assert net.sent()["model"] == "claude-opus-5-5"


def test_cheaper_model_rejection_resends_the_original_bytes(net):
    net.claude_status = [400, 200]
    response = ask(tools=[{"type": "web_search_20260209", "name": "web_search"}])
    assert response.status_code == 200
    assert net.sent(0)["model"] == "claude-haiku-5-5"
    assert net.sent(1)["model"] == "claude-opus-5-5"
    assert "output_config" not in net.sent(1)
    assert last_logged()["route"] == "retried"
    assert last_logged()["tier"] == "opus"

    ask(tools=[{"type": "web_search_20260209", "name": "web_search"}])
    assert net.sent()["model"] == "claude-opus-5-5"
    assert len(net.claude_calls) == 3


def test_upstream_errors_reach_the_client_unchanged(net):
    net.claude_status = [429]
    response = ask(model="claude-haiku-5-5")
    assert response.status_code == 429
    assert response.headers["retry-after"] == "7"
    assert response.json() == {"type": "error", "error": {"message": "nope"}}


def test_unrouted_models_and_images_pass_through_as_received(net):
    ask(model="claude-fable-5-1")
    assert net.sent()["model"] == "claude-fable-5-1"
    assert last_logged()["route"] == "passthrough"

    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AA=="}}
    body = '{"model":   "claude-opus-5-5", "max_tokens": 9, "messages": [{"role": "user", "content": [%s]}]}' % json.dumps(image)
    call("POST", "/v1/messages", content=body, headers={"x-api-key": "good-key"})
    assert net.claude_calls[-1].content == body.encode()
    assert net.jev_calls == []


def test_document_content_passes_through_unrouted(net):
    document = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": "AA=="}}
    ask(messages=[{"role": "user", "content": [document]}])
    assert net.sent()["model"] == "claude-opus-5-5"  # unchanged: a document request is never routed down
    assert last_logged()["route"] == "passthrough"
    assert net.jev_calls == []


def test_gateway_key_is_swapped_and_anthropic_headers_are_forwarded(net):
    ask(headers={"anthropic-beta": "new-capability-2099", "authorization": "Bearer also-client"})
    sent = net.claude_calls[-1]
    assert sent.headers["x-api-key"] == "sk-upstream"
    assert "authorization" not in sent.headers
    assert sent.headers["anthropic-beta"] == "new-capability-2099"


def test_query_string_is_forwarded(net):
    body = {"model": "claude-opus-5-5", "max_tokens": 1, "messages": [{"role": "user", "content": "hi"}]}
    call("POST", "/v1/messages?beta=true", json=body, headers={"x-api-key": "good-key"})
    assert net.claude_calls[-1].url.query == b"beta=true"


@pytest.mark.parametrize(
    "fields",
    [
        {"messages": [{"role": "user", "content": 5}]},
        {"messages": [{"role": "user"}]},
        {"system": 7},
        {"system": [7, {"type": "text"}]},
        {"tools": 3},
        {"output_config": "high"},
        {"messages": ["not a message"]},
        {"messages": []},
    ],
)
def test_malformed_bodies_get_the_claude_api_error_instead_of_crashing_the_gateway(net, fields):
    net.claude_status = [400]
    response = ask(**fields)
    assert response.status_code == 400
    assert response.json() == {"type": "error", "error": {"message": "nope"}}
    assert net.sent()["model"] == "claude-opus-5-5"


def test_rejects_bad_credentials(net):
    assert ask(key="wrong").status_code == 401
    assert net.claude_calls == []
    assert call("GET", "/admin/summary").status_code == 401
    assert call("GET", "/admin/summary", headers={"x-api-key": "good-key"}).status_code == 401


def test_client_errors_get_the_anthropic_error_shape(net):
    response = call("POST", "/v1/messages", content="not json", headers={"x-api-key": "good-key"})
    assert response.status_code == 400
    assert response.json()["type"] == "error"


def test_admin_summary_rolls_up_by_team(net):
    ask()
    ask()
    ask("something else")
    ask(model="claude-opus-4-8")
    response = call("GET", "/admin/summary", headers={"authorization": "Bearer admin-token"})
    total = response.json()["total"]
    assert total["requests"] == 4
    assert total["unpriced"] == 1
    assert total["conversations"] == 2
    assert total["escalated"] == 1
    assert total["baseline_usd"] > total["spend_usd"] > 0

    rows = call("GET", "/admin/requests?limit=2", headers={"x-api-key": "admin-token"}).json()
    assert [row["requested_model"] for row in rows] == ["claude-opus-4-8", "claude-opus-5-5"]
    assert "prompt" not in rows[0]


def test_every_ceiling_is_the_model_on_its_rung():
    for model, level in CEILINGS.items():
        assert TIERS[level].model == model


def test_models_lists_the_routable_models(net):
    response = call("GET", "/v1/models", headers={"x-api-key": "good-key"}).json()
    assert [(m["id"], m["display_name"]) for m in response["data"]] == [("claude-opus-5-5", "Opus 5.5"), ("claude-sonnet-5-5", "Sonnet 5.5")]
    assert call("GET", "/v1/models", headers={"x-api-key": "nope"}).status_code == 401


def test_tiers_line_up_with_jev_levels():
    from gateway.policy import QUESTIONS

    assert len(QUESTIONS["complexity"]["criteria"]) == LEVELS
    assert len(TIERS) == LEVELS


def test_a_bad_stream_event_does_not_break_the_relay():
    meter = Meter("claude-opus-5-5")
    broken = b'event: message_start\ndata: {"truncated'
    assert meter.read(broken) == broken
    assert meter.read(b"event: message_delta") == b"event: message_delta"


# The feedback loop


def run_verdicts(rate, checks, segment=None, seed=1):
    rng = random.Random(seed)
    segment = segment or Segment()
    start = segment.rung
    for _ in range(checks):
        segment = observe(segment, rng.random() < rate)
        if segment.rung != start:
            break
    return segment


def test_default_rung_is_the_policys_default():
    assert LADDER[DEFAULT_RUNG] == (CONFIDENCE, 0)


def test_top_rung_keeps_cheaper_than_opus_traffic_to_measure():
    assert LADDER[TOP_RUNG][1] < LEVELS - 1


def test_a_clear_quality_problem_tightens_quickly():
    moved = run_verdicts(0.25, 40)
    assert moved.rung == DEFAULT_RUNG + 1
    assert (moved.tighten, moved.loosen, moved.checks) == (0, 0, 0)


def test_healthy_traffic_does_not_tighten():
    tightened = sum(run_verdicts(0.01, 1000, seed=seed).rung > DEFAULT_RUNG for seed in range(200))
    assert tightened <= 2


def test_loosening_needs_a_long_clean_run():
    segment = Segment()
    for _ in range(390):
        segment = observe(segment, False)
    assert segment.rung == DEFAULT_RUNG
    assert run_verdicts(0.0, 500).rung == DEFAULT_RUNG - 1


def test_a_single_miss_sets_loosening_back():
    segment = Segment()
    for _ in range(300):
        segment = observe(segment, False)
    assert observe(segment, True).loosen < segment.loosen - 0.5


def test_ladder_has_ends():
    segment = Segment(rung=TOP_RUNG)
    for _ in range(50):
        segment = observe(segment, True)
    assert segment.rung == TOP_RUNG
    assert segment.tighten == tuning.TIGHTEN_AT

    segment = Segment(rung=0)
    for _ in range(2000):
        segment = observe(segment, False)
    assert segment.rung == 0


def test_every_rung_is_at_least_as_strict_as_the_last():
    answers = jev_answers((0.5, 0.3, 0.15, 0.05))
    tiers = [choose_tier(answers, confidence, floor) for confidence, floor in LADDER]
    assert tiers == sorted(tiers)
    assert tiers[-1] > tiers[0]


def test_a_tier_floor_works_when_jev_is_certain():
    assert choose_tier(jev_answers((1, 0, 0, 0)), 0.99, 2) == 2


def test_wilson_interval():
    assert wilson(0, 0) == (0.0, 1.0)
    low, high = wilson(0, 100)
    assert low == 0.0 and high == pytest.approx(0.0370, abs=0.0005)
    low, high = wilson(10, 100)
    assert low == pytest.approx(0.0552, abs=0.0005) and high == pytest.approx(0.1744, abs=0.0005)


# Shadow checks


def check_rows():
    return [dict(row) for row in store.db.execute("SELECT * FROM checks ORDER BY id")]


def test_check_compares_the_routed_answer_with_the_requested_model(net, checked):
    response = ask()
    assert response.json()["model"] == "claude-opus-5-5"

    shadow_call = net.sent()
    assert shadow_call["model"] == "claude-opus-5-5"
    assert shadow_call["stream"] is True
    assert "output_config" not in shadow_call
    assert net.claude_calls[-1].headers["x-api-key"] == "sk-upstream"

    prompt = checked.calls[0]["messages"][0]["content"]
    assert "answer from claude-haiku-5-5" in prompt and "answer from claude-opus-5-5" in prompt
    assert "reword this email" in prompt

    row = check_rows()[0]
    assert (row["verdict"], row["task"], row["tier"], row["team"]) == ("same", "transform", "haiku", "platform")
    assert row["shadow_usd"] == pytest.approx((100 * 4 + 50 * 20) / 1e6)
    assert row["judge_usd"] == pytest.approx((400 * 4 + 20 * 20) / 1e6)


def test_judge_sdk_request_is_structured_and_blind(net, checked):
    ask()
    sent = checked.calls[0]
    assert sent["model"] == "claude-opus-5-5"
    assert sent["fallbacks"] == "default"
    assert sent["output_config"]["effort"] == "medium"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert "haiku" not in sent["system"].lower()


@pytest.mark.parametrize("winner, verdict", [("routed", "better"), ("reference", "worse"), ("same", "same")])
def test_verdict_maps_to_the_right_answer_whichever_side_it_was_on(net, checked, winner, verdict):
    checked.winner = winner
    sides = set()
    for n in range(12):
        ask(f"request {n}")
        prompt = checked.calls[-1]["messages"][0]["content"]
        sides.add("haiku" in prompt.split("</answer_a>")[0])
    assert sides == {True, False}  # the cheap answer really did appear on both sides
    assert {row["verdict"] for row in check_rows()} == {verdict}


def test_streamed_answers_are_checked_too(net, checked):
    ask(stream=True)
    assert "answer from claude-haiku-5-5" in checked.calls[0]["messages"][0]["content"]
    assert check_rows()[0]["verdict"] == "same"


def test_failed_check_never_reaches_the_employee(net, checked):
    checked.status = 500
    response = ask()
    assert response.status_code == 200
    assert response.json()["model"] == "claude-opus-5-5"
    assert check_rows()[0]["verdict"] == "failed"
    assert check_rows()[0]["shadow_usd"] > 0  # the shadow call was still paid for


def test_unreachable_upstream_during_a_check_is_recorded(net, checked):
    net.claude_status = [200, 500]
    assert ask().status_code == 200
    assert check_rows()[0]["verdict"] == "no_reference"
    assert checked.calls == []


def test_a_truncated_reference_answer_is_not_judged(net, checked):
    # The reference call returns 200 but the requested model's own answer is cut off (not end_turn),
    # so there's nothing sound to compare against: record no_reference and never call the judge.
    net.stream_stop_reason = "max_tokens"  # streamed reference only; the cheaper answer still finishes
    assert ask().status_code == 200
    row = check_rows()[0]
    assert row["verdict"] == "no_reference"
    assert row["shadow_usd"] > 0  # the reference was fetched (200), unlike the unreachable case above
    assert checked.calls == []  # the judge was never asked
    assert store.db.execute("SELECT COUNT(*) FROM segments").fetchone()[0] == 0  # learn() never ran


def test_prompt_and_answers_are_never_stored(net, checked):
    ask("the quarterly numbers are confidential")
    for table in ("conversations", "requests", "checks", "segments", "moves"):
        for row in store.db.execute(f"SELECT * FROM {table}"):
            stored = json.dumps([str(value) for value in tuple(row)])
            assert "confidential" not in stored and "answer from" not in stored


@pytest.mark.parametrize(
    "fields",
    [
        {"tools": [{"type": "web_search_20260209", "name": "web_search"}]},
        {"tools": [{"type": "code_execution_20260521", "name": "code_execution"}]},
        {"mcp_servers": [{"type": "url", "url": "https://tickets.example", "name": "tickets"}]},
        {"container": "container_1"},
    ],
)
def test_server_side_tools_are_never_shadowed_because_they_would_really_run(net, checked, fields):
    ask(**fields)
    assert check_rows() == []
    assert len(net.claude_calls) == 1


def test_client_tools_are_shadowed_because_nobody_runs_the_shadow_call(net, checked):
    ask(tools=[{"name": "run_query", "input_schema": {"type": "object"}}])
    assert len(check_rows()) == 1


def test_only_finished_cheaper_answers_are_checked(net, checked):
    net.answers = jev_answers((0, 0, 0, 1))
    ask("hard")  # already on the requested model
    assert check_rows() == []

    net.answers = jev_answers()
    net.stop_reason = "tool_use"
    ask("uses a tool")
    net.stop_reason = "max_tokens"
    ask("cut off")
    assert check_rows() == []

    net.stop_reason = "end_turn"
    net.claude_status = [529, 200]
    ask("fails")
    assert check_rows() == []


def test_a_rejected_cheap_request_is_not_checked(net, checked):
    net.claude_status = [400, 200]
    ask()
    assert len(net.claude_calls) == 2
    assert check_rows() == []


def test_long_prompts_are_skipped_because_shadow_calls_miss_the_cache(net, checked, monkeypatch):
    monkeypatch.setattr(shadow, "MAX_PROMPT_TOKENS", 99)
    ask()
    assert check_rows() == []


def test_daily_budget_stops_checks(net, checked, monkeypatch):
    ask("first")
    assert len(check_rows()) == 1
    monkeypatch.setattr(shadow, "DAILY_BUDGET_USD", store.spent_today())
    ask("second")
    assert len(check_rows()) == 1


def test_a_verdict_moves_the_router_end_to_end(net, checked, monkeypatch):
    checked.winner = "reference"
    monkeypatch.setattr(tuning, "TIGHTEN_AT", 2.0)
    for n in range(3):
        ask(f"request {n}")

    moves = [dict(row) for row in store.db.execute("SELECT * FROM moves")]
    assert moves[0]["segment"] == "task:transform"
    assert (moves[0]["from_rung"], moves[0]["to_rung"]) == (DEFAULT_RUNG, DEFAULT_RUNG + 1)
    assert moves[0]["worse"] == 2
    assert store.segment("task:transform").rung == DEFAULT_RUNG + 1


def test_tightening_changes_what_the_next_conversation_gets(net):
    net.answers = jev_answers((0.5, 0.5, 0, 0))
    ask("before")
    assert net.sent()["output_config"]["effort"] == "high"

    net.answers = jev_answers((0.93, 0.07, 0, 0))
    ask("easy")
    assert net.sent()["output_config"]["effort"] == "medium"

    store.save_segment("task:transform", Segment(rung=TOP_RUNG))
    ask("easy again")
    assert net.sent()["model"] == "claude-sonnet-5-5"


def test_a_conversation_already_under_way_keeps_its_model(net):
    ask("hi")
    store.save_segment("task:transform", Segment(rung=TOP_RUNG))
    ask(messages=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "x"}, {"role": "user", "content": "more"}])
    assert net.sent()["model"] == "claude-haiku-5-5"


def test_evidence_from_an_older_setting_is_ignored(net, checked):
    checked.winner = "reference"
    conversation = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "x"}, {"role": "user", "content": "more"}]
    ask("hi")
    assert store.segment("task:transform").worse == 1

    # The setting moves while this conversation carries on under the old one.
    store.save_segment("task:transform", Segment(rung=DEFAULT_RUNG + 1))
    ask(messages=conversation)
    assert len(check_rows()) == 2  # still counted in the quality estimate
    assert store.segment("task:transform").worse == 0  # but not fed to the tuner


def test_a_task_move_clears_team_evidence_so_one_cause_is_not_punished_twice(net, checked, monkeypatch):
    checked.winner = "reference"
    store.save_segment("team:platform", Segment(tighten=1.5))
    monkeypatch.setattr(tuning, "TIGHTEN_AT", 1.0)
    ask()
    assert store.segment("task:transform").rung == DEFAULT_RUNG + 1
    assert store.segment("team:platform") == Segment()


def test_a_team_problem_tightens_that_team_only(net, checked, monkeypatch):
    checked.winner = "reference"
    monkeypatch.setattr(tuning, "TIGHTEN_AT", 3.0)
    monkeypatch.setattr(tuning, "evidence", lambda rate, worse: 1.0 if worse else -0.05)
    for task in ("transform", "answer", "code"):  # spread across tasks, so only the team stands out
        net.answers = jev_answers(task=task)
        ask(f"a {task} request")
    assert store.segment("team:platform").rung == DEFAULT_RUNG + 1
    assert store.segment("team:support").rung == DEFAULT_RUNG
    assert store.segment("task:transform").rung == DEFAULT_RUNG

    net.answers = jev_answers((0.92, 0.05, 0.03, 0))  # clears the default bar, not the stricter one
    ask("from support", key="other-key")
    support = json.loads(net.claude_calls[-2].content)  # the last call is the shadow check
    ask("from platform", key="good-key")
    platform = json.loads(net.claude_calls[-2].content)
    assert support["output_config"]["effort"] == "medium"
    assert platform["output_config"]["effort"] == "high"


def test_savings_include_what_the_checks_cost(net, checked):
    ask()
    response = call("GET", "/admin/summary", headers={"x-api-key": "admin-token"}).json()
    assert response["total"]["checks_usd"] == pytest.approx(check_rows()[0]["shadow_usd"] + check_rows()[0]["judge_usd"])
    assert response["teams"][0]["checks_usd"] == response["total"]["checks_usd"]


def test_admin_quality_reports_the_estimate_trend_and_moves(net, checked, monkeypatch):
    monkeypatch.setattr(store, "ROLLING_CHECKS", 3)
    monkeypatch.setattr(tuning, "TIGHTEN_AT", 2.0)
    for n in range(4):
        checked.winner = "reference" if n < 3 else "same"
        ask(f"request {n}")

    assert call("GET", "/admin/quality").status_code == 401
    report = call("GET", "/admin/quality", headers={"x-api-key": "admin-token"}).json()
    assert report["sample_rate"] == 1.0
    assert report["overall"]["checks"] == 4
    assert report["overall"]["worse"] == 3
    assert report["overall"]["quality"] == 0.25
    assert report["overall"]["low"] < 0.25 < report["overall"]["high"]
    assert [point["check"] for point in report["trend"]] == [3, 4]
    assert report["trend"][0]["quality"] == 0
    assert report["trend"][-1]["quality"] == pytest.approx(1 / 3)
    assert report["moves"][0]["position"] == 2
    assert store.spent_today() > 0
    transform = next(s for s in report["segments"] if s["name"] == "transform")
    assert transform["kind"] == "task"
    assert transform["rung"] > transform["default_rung"]
    assert transform["checks"] == 4
    assert next(s for s in report["segments"] if s["name"] == "platform")["kind"] == "team"


def test_drift_demo_detects_and_corrects(tmp_path):
    result = subprocess.run(
        [sys.executable, "simulate_drift.py", "--requests", "5000", "--rate", "0.5"],
        cwd=Path(__file__).parent.parent,
        env={**os.environ, "DB_PATH": str(tmp_path / "sim.db")},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "task:code" in result.stdout and "stricter" in result.stdout
    latest = float(result.stdout.split("Latest rolling quality: ")[1].split("%")[0])
    lowest = float(result.stdout.split("Lowest rolling quality: ")[1].split("%")[0])
    assert lowest < 98 <= latest


def test_admin_quality_before_any_checks(net):
    report = call("GET", "/admin/quality", headers={"x-api-key": "admin-token"}).json()
    assert report["overall"]["checks"] == 0
    assert report["overall"]["quality"] is None
    assert report["trend"] == [] and report["moves"] == [] and report["segments"] == []


# Our own router, the test-run signal and Claude Code's injected context


class FakeModel:
    """Stands in for the trained router file."""

    def __init__(self, p_sonnet_enough):
        self.p = p_sonnet_enough

    def predict_proba(self, prompts):
        if self.p is None:
            raise ValueError("broken model file")
        return [[1 - self.p, self.p]]


def test_own_router_sends_sure_prompts_to_sonnet_and_the_rest_to_opus(net, monkeypatch):
    monkeypatch.setattr(router, "ROUTER", "own")
    monkeypatch.setattr(router, "MODEL", FakeModel(0.95))
    ask("rename this variable")
    assert net.sent()["model"] == "claude-sonnet-5-5"
    assert json.loads(last_logged()["answers"]) == {"own": {"p_sonnet_enough": 0.95}}
    assert last_logged()["router_usd"] == 0
    assert net.jev_calls == []

    monkeypatch.setattr(router, "MODEL", FakeModel(0.6))  # under the 90% bar: rounds up
    ask("design a new storage engine")
    assert net.sent()["model"] == "claude-opus-5-5"


def test_own_router_follows_the_strictness_ladder(net, monkeypatch):
    monkeypatch.setattr(router, "ROUTER", "own")
    monkeypatch.setattr(router, "MODEL", FakeModel(0.95))
    store.save_segment(f"task:{router.OWN_TASK}", Segment(rung=4))  # 98% bar
    ask()
    assert net.sent()["model"] == "claude-opus-5-5"


def test_broken_own_router_rounds_up(net, monkeypatch):
    monkeypatch.setattr(router, "ROUTER", "own")
    monkeypatch.setattr(router, "MODEL", FakeModel(None))
    ask()
    assert net.sent()["model"] == "claude-opus-5-5"
    assert last_logged()["route"] == "round_up"


def test_missing_jev_key_keeps_the_requested_model(net, monkeypatch):
    monkeypatch.setattr(router, "JEV_KEY", "")
    ask()
    assert net.jev_calls == []
    assert net.sent()["model"] == "claude-opus-5-5"


def test_claude_code_context_is_not_part_of_the_prompt_the_router_sees(net):
    content = [
        {"type": "text", "text": "<system-reminder>\nCLAUDE.md: use tabs\n</system-reminder>"},
        {"type": "text", "text": "fix the failing test"},
    ]
    ask(messages=[{"role": "user", "content": content}])
    assert net.jev_calls[0]["state"]["request"] == "fix the failing test"


@pytest.mark.parametrize(
    "output, outcome",
    [
        ("===== 1 failed, 2 passed in 0.31s =====", "failed"),
        ("Tests:       1 failed, 3 passed, 4 total", "failed"),
        ("test result: ok. 3 passed; 0 failed; 0 ignored", "passed"),
        ([{"type": "text", "text": "===== 3 passed in 0.2s ====="}], "passed"),
        ("Wrote 2 files", None),
    ],
)
def test_test_runs_are_read_from_tool_results(output, outcome):
    messages = [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": output}]}]
    assert router.test_outcome(messages) == outcome


def test_test_runs_are_found_behind_claude_codes_trailing_system_message():
    # The shape Claude Code really sends: tool results, then a system reminder after them.
    messages = [
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "1 passed in 0.00s"}]},
        {"role": "system", "content": [{"type": "text", "text": "reminder"}]},
    ]
    assert router.test_outcome(messages) == "passed"


def test_last_test_run_of_each_conversation_is_reported_per_tier(net):
    def turn(output):
        return [
            {"role": "user", "content": "fix the bug"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": output}]},
        ]

    ask("fix the bug")
    ask(messages=turn("1 failed, 2 passed"))
    ask(messages=turn("3 passed"))  # the last run is the one that counts
    ask("something else")  # no test run
    signals = call("GET", "/admin/summary", headers={"x-api-key": "admin-token"}).json()["signals"]
    assert signals == [
        {"tier": "haiku", "conversations": 2, "reasked": 0, "tests_passed": 1, "tests_failed": 0, "label": "Haiku 5.5", "level": 0}
    ]


def test_trained_router_learns_from_train_rows_only(tmp_path):
    joblib = pytest.importorskip("joblib")
    labels = tmp_path / "labels.csv"
    rows = [("prompt", "sonnet_enough", "split")]
    rows += [(p, "1", "train") for p in ("rename a variable", "fix a typo in the docs", "rename the helper", "fix typo in readme")]
    rows += [(p, "0", "train") for p in ("redesign the scheduler concurrency", "debug a race in the scheduler", "redesign the storage engine", "debug the lock race")]
    rows += [("zebra quokka", "0", "test")]
    with open(labels, "w", newline="") as f:
        csv.writer(f).writerows(rows)
    out = tmp_path / "router.joblib"
    result = subprocess.run(
        [sys.executable, "train_router.py", str(labels), "--out", str(out)],
        cwd=Path(__file__).parent.parent,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "8 training prompts" in result.stdout
    model = joblib.load(out)
    assert "zebra" not in model[0].vocabulary_
    easy, hard = model.predict_proba(["rename a function", "debug a race in the scheduler"])[:, 1]
    assert easy > hard


def test_every_cheaper_answer_logs_whether_the_judge_can_check_it(net):
    def turn(output):
        return [
            {"role": "user", "content": "fix the bug"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": output}]},
        ]

    ask("fix the bug")  # a finished text answer
    ask("stream it", stream=True)  # streamed and not sampled: its text isn't kept, and it still counts
    net.stop_reason = "tool_use"
    ask(messages=turn("2 passed"))
    net.stop_reason = "refusal"
    ask("something else")
    net.stop_reason = "end_turn"
    ask("web", tools=[{"type": "web_search_20260209", "name": "web_search"}])
    net.answers = jev_answers((0, 0, 0, 1))
    ask("hard")  # stays on the requested model: nothing to check

    logged = [row["coverage"] for row in store.db.execute("SELECT coverage FROM requests ORDER BY id")]
    assert logged == ["checkable", "checkable", "tool_call", "refusal", "server_tools", None]
    rows = call("GET", "/admin/summary", headers={"x-api-key": "admin-token"}).json()["coverage"]
    by_reason = {row["coverage"]: row for row in rows}
    assert by_reason["tool_call"]["requests"] == 1 and by_reason["tool_call"]["spend_usd"] > 0
    assert by_reason["checkable"]["in_tested_sessions"] == 1  # same conversation as the passing test run
    assert by_reason["refusal"]["in_tested_sessions"] == 0


def test_signals_carry_display_names(net):
    ask()
    signals = call("GET", "/admin/summary", headers={"x-api-key": "admin-token"}).json()["signals"]
    assert (signals[0]["label"], signals[0]["level"]) == ("Haiku 5.5", 0)


def test_replay_report_is_served_once_the_eval_writes_it(net, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "REPLAY_REPORT", tmp_path / "report.json")
    admin = {"x-api-key": "admin-token"}
    response = call("GET", "/admin/replay", headers=admin)
    assert response.status_code == 404 and "eval/eval.md" in response.json()["error"]["message"]

    report = {"tasks": 25, "strategies": [{"name": "Always Opus", "completed": 18, "role": "baseline"}]}
    (tmp_path / "report.json").write_text(json.dumps(report))
    assert call("GET", "/admin/replay", headers=admin).json() == report
    assert call("GET", "/admin/replay", headers={"x-api-key": "good-key"}).status_code == 401


def test_swebench_labels_leave_out_every_eval_task():
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from swebench_labels import build

    rows = [
        {"instance_id": "a", "problem_statement": "typo", "difficulty": "<15 min fix"},
        {"instance_id": "b", "problem_statement": "bug", "difficulty": "15 min - 1 hour"},
        {"instance_id": "c", "problem_statement": "redesign", "difficulty": "1-4 hours"},
        {"instance_id": "d", "problem_statement": "in the eval", "difficulty": "<15 min fix"},
    ]
    labels = build(rows, exclude={"d"})
    assert [(row["task_id"], row["sonnet_enough"], row["split"]) for row in labels] == [
        ("a", 1, "train"), ("b", 1, "train"), ("c", 0, "train")
    ]


def test_summary_stays_fast_as_conversations_grow(net):
    # The dashboard polls every 5 seconds. A per-conversation subquery once took 7 s at 9,000 conversations.
    import time

    for n in range(10_000):
        store.log(team="platform", conversation=f"c{n}", requested_model="claude-opus-5-5", model="claude-sonnet-5-5",
                  tier="sonnet", route="routed", status=200, cost_usd=0.01, baseline_usd=0.02)
    started = time.perf_counter()
    signals = store.summary()["signals"]
    assert time.perf_counter() - started < 1.0
    assert signals[0]["conversations"] == 10_000


# --- count_tokens: a whole public endpoint that had no coverage ---

def count_tokens(key="good-key", headers=None):
    body = {"model": "claude-opus-5-5", "messages": [{"role": "user", "content": "hi"}]}
    return call("POST", "/v1/messages/count_tokens", json=body, headers={"x-api-key": key, **(headers or {})})


def test_count_tokens_rejects_bad_key(net):
    assert count_tokens(key="wrong").status_code == 401
    assert net.claude_calls == []


def test_count_tokens_passes_through_with_the_upstream_key(net):
    response = count_tokens()
    assert response.status_code == 200
    assert net.jev_calls == []  # token counting is forwarded, never routed
    assert len(net.claude_calls) == 1
    assert net.claude_calls[-1].headers["x-api-key"] == "sk-upstream"
    assert net.claude_calls[-1].url.path == "/v1/messages/count_tokens"


def test_count_tokens_unreachable_is_502(net):
    net.claude_raises = httpx.ConnectError("down")
    response = count_tokens()
    assert response.status_code == 502
    assert response.json()["error"]["message"] == "could not reach the Claude API"


# --- the main path when the Claude API can't be reached at all (a transport error, not a status) ---

def test_upstream_unreachable_on_messages_is_logged_as_502(net):
    net.claude_raises = httpx.ConnectError("down")  # Jev still answers; the upstream send is what fails
    response = ask()
    assert response.status_code == 502
    assert response.json()["error"]["message"] == "could not reach the Claude API"
    assert last_logged()["status"] == 502  # the request is still logged


# --- the judge returning 200 but declining to pick (distinct from a judge HTTP error) ---

def test_judge_declining_is_recorded_as_failed_and_does_not_move_the_router(checked):
    checked.stop_reason = "refusal"
    assert ask().status_code == 200
    row = check_rows()[0]
    assert row["verdict"] == "failed"
    assert row["judge_usd"] > 0  # the judge was paid: a decline, not a transport error
    assert store.db.execute("SELECT COUNT(*) FROM segments").fetchone()[0] == 0  # learn() never ran
    assert store.db.execute("SELECT COUNT(*) FROM moves").fetchone()[0] == 0


# --- the two coverage labels the existing coverage test doesn't exercise ---

@pytest.mark.parametrize(
    "stop_reason, usage, expected",
    [
        ("max_tokens", {"input_tokens": 100, "output_tokens": 50}, "unfinished"),
        ("end_turn", {"input_tokens": 60_000, "output_tokens": 50}, "long_prompt"),
    ],
)
def test_coverage_labels_cut_off_and_long_prompt_cheaper_answers(net, stop_reason, usage, expected):
    net.stop_reason = stop_reason
    net.usage = usage
    ask()
    assert last_logged()["coverage"] == expected


# --- haiku's long-prompt output rate, which the existing pricing test never asserts with output ---

def test_haiku_long_prompt_charges_the_long_output_rate():
    cost = cost_usd("claude-haiku-5-5", {"input_tokens": 100_001, "output_tokens": 1_000})
    assert cost == pytest.approx((100_001 * 0.50 + 1_000 * 2.50) / 1e6)


# --- the own router's strictness floor, which can force Opus even when Sonnet looks safe ---

def test_own_tier_floor_forces_opus_even_when_sonnet_is_a_safe_bet():
    from gateway.policy import own_tier

    assert own_tier(0.99, confidence=0.9, floor=0) == 2  # confident Sonnet is enough
    assert own_tier(0.99, confidence=0.9, floor=3) == 3  # a strictness floor still wins
