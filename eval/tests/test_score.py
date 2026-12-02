"""score.py end to end on made-up runs: every strategy scores, report.json has what the dashboard reads."""
import json
import unittest

from helpers import gateway_module

import score
import strategies as s

policy = gateway_module("policy")
tuning = gateway_module("tuning")

DASHBOARD_FIELDS = {"name", "completed", "completion_low", "completion_high", "cost_per_completed_usd",
                    "cost_low_usd", "cost_high_usd", "lost_vs_opus", "won_vs_opus"}


def answers(level):
    probs = {str(i): 0.0 for i in range(4)}
    probs[str(level)] = 1.0
    return {"complexity": {"probabilities": probs}, "task": {"probabilities": {"code": 1.0}}, "stakes": {"noul": 0.0}}


class Score(unittest.TestCase):
    def setUp(self):
        self.test = [{"task_id": f"t{i}", "prompt": "w " * (5 if i < 15 else 60), "split": "test"} for i in range(25)]
        self.runs = {}
        for i, t in enumerate(self.test):
            tid = t["task_id"]
            self.runs[(tid, "opus")] = s.Run(i < 20, 1.2, 300, 20, "")
            self.runs[(tid, "sonnet")] = s.Run(i < 15, 0.5, 250, 22, "")
            self.runs[(tid, "haiku")] = s.Run(i < 5, 0.03, 200, 25, "api_400: x" if i == 24 else "")
            self.runs[(tid, "haiku-high")] = s.Run(i < 6, 0.04, 200, 25, "")
        self.points = {"rule_max_words": 20, "jev_confidence": 0.9, "own_confidence": 0.9,
                       "haiku_rule_3": "Haiku passes under 10% of train: our router stays Sonnet-or-Opus",
                       "haiku_best_train_completion": 0.05, "criterion": "x"}
        self.jev = {t["task_id"]: {"answers": answers(2 if i < 15 else 3)} for i, t in enumerate(self.test)}
        self.own = {t["task_id"]: (0.95 if i < 15 else 0.3) for i, t in enumerate(self.test)}

    def report(self):
        table = score.strategy_table(self.test, self.runs, self.points, self.jev, self.own,
                                     policy.choose_tier, policy.own_tier)
        return table, score.summarize(table, tuning.wilson, s.bootstrap_indices(25, 2000))

    def test_strategies_and_dashboard_fields(self):
        table, summary = self.report()
        self.assertEqual([r.get("role") for r in summary],
                         ["baseline", None, None, None, None, "ours", "upper_bound"])
        for row in summary:
            self.assertTrue(DASHBOARD_FIELDS <= set(row), row["name"])
        json.dumps(summary)  # serializable
        opus, ours = summary[0], summary[5]
        self.assertEqual(opus["completed"], 20)
        # Ours sends the 15 easy tasks to Sonnet (all pass) and the 10 hard ones to Opus (5 pass).
        self.assertEqual(ours["completed"], 20)
        self.assertEqual(ours["rungs"], {"opus": 10, "sonnet": 15})
        self.assertGreater(ours["savings_vs_opus"], 0)
        self.assertEqual((ours["lost_vs_opus"], ours["won_vs_opus"]), (0, 0))
        self.assertEqual(ours["five_point_rule"], "pass")

    def test_round_up_used_in_always_haiku(self):
        _, summary = self.report()
        haiku = summary[2]
        self.assertEqual(haiku["completed"], 5)  # task 24's 400 rounds up to Opus, which failed it
        self.assertAlmostEqual(haiku["total_cost_usd"], 25 * 0.03 + 1.2)

    def test_decisions_and_markdown(self):
        table, summary = self.report()
        rules = score.decisions(summary, table, self.points)
        self.assertIn("Ship our own router", rules[0])
        noise = score.flip_rate([
            {"task_id": "t0", "rung": "sonnet", "run": "1", "passed": "1"},
            {"task_id": "t0", "rung": "sonnet", "run": "2", "passed": "0"},
            {"task_id": "t1", "rung": "opus", "run": "1", "passed": "1"},
            {"task_id": "t1", "rung": "opus", "run": "2", "passed": "1"},
        ], {"t0", "t1"})
        self.assertEqual(noise, {"pairs": 2, "flips": 1, "rate": 0.5})
        live = score.live_check([{"task_id": "t0", "models_used": "claude-sonnet-5-5", "passed": "1"}],
                                self.runs, self.own, 0.9, policy.own_tier)
        self.assertTrue(live[0]["rung_matches"] and live[0]["outcome_matches"])
        md = score.markdown(25, summary, rules, noise, live, 42.0, self.points)
        self.assertIn("| Always Opus | 20 of 25", md)
        self.assertIn("$42.00", md)

    def test_sonnet_takes_the_headline_when_routers_save_nothing(self):
        for i, t in enumerate(self.test):  # Sonnet finishes what Opus does; both routers always pick Opus
            self.runs[(t["task_id"], "sonnet")] = s.Run(i < 20, 0.5, 250, 22, "")
            self.own[t["task_id"]] = 0.3
            self.jev[t["task_id"]] = {"answers": answers(3)}
        table, summary = self.report()
        rules = score.decisions(summary, table, self.points)
        self.assertIn("**Always-Sonnet saves 58% against the better router's 0%", rules[1])


if __name__ == "__main__":
    unittest.main()
