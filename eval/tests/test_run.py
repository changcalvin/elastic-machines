"""run.py's parts that don't need Docker: parsing Claude Code's output, pricing it, and the kill switches.

    python3 -m unittest discover eval/tests
"""
import json
import unittest

from helpers import gateway_module

import run

pricing = gateway_module("pricing")
PRICES = list(pricing.PRICES)


def assistant(msg_id, model, usage):
    return json.dumps({"type": "assistant", "message": {"id": msg_id, "model": model, "usage": usage, "content": []}})


def result(**extra):
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 3,
                       "total_cost_usd": 0.0, **extra})


class ParseAndPrice(unittest.TestCase):
    def test_each_message_counted_once(self):
        usage = {"input_tokens": 10, "output_tokens": 5}
        lines = [assistant("m1", "claude-sonnet-5-5", usage), assistant("m1", "claude-sonnet-5-5", usage),
                 assistant("m2", "claude-sonnet-5-5", usage), "not json", result()]
        parsed = run.parse_stream(lines)
        self.assertEqual(len(parsed["responses"]), 2)
        self.assertEqual(parsed["result"]["num_turns"], 3)

    def test_haiku_priced_per_response_not_per_session(self):
        # Three 60k-token Haiku requests: each is under the 100k long-prompt line, the session isn't.
        usage = {"input_tokens": 60_000, "output_tokens": 1_000}
        lines = [assistant(f"m{i}", "claude-haiku-5-5", usage) for i in range(3)] + [result()]
        priced = run.price_run(run.parse_stream(lines), pricing.cost_usd, PRICES)
        expected = 3 * pricing.cost_usd("claude-haiku-5-5", usage)
        self.assertAlmostEqual(priced["cost_usd"], expected)
        self.assertEqual(priced["input_tokens"], 180_000)

    def test_background_calls_priced_from_model_usage(self):
        lines = [assistant("m1", "claude-sonnet-5-5-20261101", {"input_tokens": 1000, "output_tokens": 100}),
                 result(modelUsage={
                     "claude-sonnet-5-5-20261101": {"inputTokens": 1000, "outputTokens": 100},
                     "claude-haiku-5-5": {"inputTokens": 500, "outputTokens": 50},
                 })]
        priced = run.price_run(run.parse_stream(lines), pricing.cost_usd, PRICES)
        expected = (pricing.cost_usd("claude-sonnet-5-5", {"input_tokens": 1000, "output_tokens": 100})
                    + pricing.cost_usd("claude-haiku-5-5", {"input_tokens": 500, "output_tokens": 50}))
        self.assertAlmostEqual(priced["cost_usd"], expected)
        self.assertEqual(priced["models"], ["claude-sonnet-5-5"])
        self.assertEqual(priced["output_tokens"], 150)

    def test_cache_tokens(self):
        usage = {"input_tokens": 10, "output_tokens": 1, "cache_read_input_tokens": 300,
                 "cache_creation": {"ephemeral_5m_input_tokens": 20, "ephemeral_1h_input_tokens": 5}}
        priced = run.price_run(run.parse_stream([assistant("a", "claude-opus-5-5", usage), result()]),
                               pricing.cost_usd, PRICES)
        self.assertEqual(priced["cache_read_tokens"], 300)
        self.assertEqual(priced["cache_write_tokens"], 25)
        self.assertAlmostEqual(priced["cost_usd"], pricing.cost_usd("claude-opus-5-5", usage))

    def test_unknown_model_falls_back_to_claude_code_figure(self):
        lines = [result(modelUsage={"claude-mystery-9": {"inputTokens": 5, "outputTokens": 5, "costUSD": 0.42}})]
        priced = run.price_run(run.parse_stream(lines), pricing.cost_usd, PRICES)
        self.assertAlmostEqual(priced["cost_usd"], 0.42)
        self.assertEqual(priced["unpriced"], ["claude-mystery-9"])


class Errors(unittest.TestCase):
    def test_reasons(self):
        self.assertEqual(run.run_error({"subtype": "success"}, False), "")
        self.assertEqual(run.run_error(None, True), "timeout")
        self.assertEqual(run.run_error(None, False), "no_result")
        self.assertEqual(run.run_error({"subtype": "error_max_budget_usd", "is_error": True}, False), "budget_cap")
        reason = run.run_error({"subtype": "success", "is_error": True, "result": "API Error: 400 bad tool"}, False)
        self.assertTrue(reason.startswith("api_400"))


class Guards(unittest.TestCase):
    task = {"task_id": "t1", "split": "train"}

    def row(self, **kw):
        return {"task_id": "x", "rung": "haiku", "run": "1", "cost_usd": "0.01", "error": "", **kw}

    def test_kill_switch(self):
        with self.assertRaises(SystemExit):
            run.check_allowed(self.task, "haiku", [self.row(cost_usd="85.0")], False)

    def test_no_debugging_on_sonnet(self):
        with self.assertRaises(SystemExit):
            run.check_allowed(self.task, "sonnet", [], False)
        with self.assertRaises(SystemExit):
            run.check_allowed(self.task, "sonnet", [self.row(error="timeout")], False)
        run.check_allowed(self.task, "sonnet", [self.row()], False)

    def test_opus_on_test_and_pilot_only(self):
        with self.assertRaises(SystemExit):
            run.check_allowed(self.task, "opus", [self.row()], False)
        run.check_allowed({**self.task, "pilot": True}, "opus", [self.row()], False)
        run.check_allowed({"task_id": "t2", "split": "test"}, "opus", [self.row()], False)

    def test_debugging_on_a_candidate(self):
        run.check_allowed({"task_id": "c1"}, "haiku", [], False)
        with self.assertRaises(SystemExit):
            run.check_allowed({"task_id": "c1"}, "opus", [self.row()], False)

    def test_reruns_need_the_flag(self):
        rows = [self.row(), self.row(task_id="t1")]
        with self.assertRaises(SystemExit):
            run.check_allowed(self.task, "haiku", rows, False)
        run.check_allowed(self.task, "haiku", rows, True)

    def test_image_name(self):
        self.assertEqual(run.swebench_image("astropy__astropy-12907"),
                         "swebench/sweb.eval.x86_64.astropy_1776_astropy-12907:latest")


if __name__ == "__main__":
    unittest.main()
