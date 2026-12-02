import unittest

from helpers import gateway_module

import strategies as s
import sweep

policy = gateway_module("policy")


def answers(level):
    probs = {str(i): 0.0 for i in range(4)}
    probs[str(level)] = 1.0
    return {"complexity": {"probabilities": probs}, "task": {"probabilities": {"code": 1.0}}, "stakes": {"noul": 0.0}}


class Sweep(unittest.TestCase):
    def setUp(self):
        # 10 train tasks. Short prompts are easy: Sonnet passes them. Long ones Sonnet fails.
        self.train = [{"task_id": f"t{i}", "prompt": "word " * (5 if i < 6 else 50), "split": "train"}
                      for i in range(10)]
        self.runs = {}
        for i, t in enumerate(self.train):
            easy = i < 6
            self.runs[(t["task_id"], "sonnet")] = s.Run(easy, 0.5, 1, 1, "")
            self.runs[(t["task_id"], "haiku")] = s.Run(False, 0.02, 1, 1, "")
            self.runs[(t["task_id"], "haiku-high")] = s.Run(False, 0.03, 1, 1, "")
        for i in (0, 7):  # the pilot: Opus passes both
            self.runs[(f"t{i}", "opus")] = s.Run(True, 1.0, 1, 1, "")
        self.jev = {t["task_id"]: {"answers": answers(2 if i < 6 else 3)} for i, t in enumerate(self.train)}
        self.own = {t["task_id"]: (0.97 if i < 6 else 0.2) for i, t in enumerate(self.train)}

    def test_chooses_points_that_keep_completion(self):
        rows, summary = sweep.sweep(self.train, self.runs, self.jev, self.own, policy.choose_tier, policy.own_tier)
        self.assertEqual(summary["opus_estimate"], {"pass_rate": 1.0, "cost_usd": 1.0})
        # The rule should send the 5-word prompts to Sonnet and the 50-word ones to Opus.
        self.assertTrue(6 <= summary["rule_max_words"] <= 51)
        # Our router separates them at any confidence up to 0.97; the cheapest qualifying point is kept,
        # and the safest among equals.
        self.assertEqual(summary["own_confidence"], 0.97)
        self.assertIn("stays Sonnet-or-Opus", summary["haiku_rule_3"])
        chosen = [r for r in rows if r["strategy"] == "own" and r["setting"] == 0.97][0]
        self.assertAlmostEqual(chosen["completion"], 1.0)

    def test_svg_renders(self):
        rows, _ = sweep.sweep(self.train, self.runs, self.jev, self.own, policy.choose_tier, policy.own_tier)
        self.assertTrue(sweep.svg(rows).startswith("<svg"))

    def test_choose_falls_back_to_safest(self):
        points = [{"setting": 1, "completion": 0.1, "cost_per_completed": 0.1},
                  {"setting": 2, "completion": 0.2, "cost_per_completed": 0.2}]
        self.assertEqual(sweep.choose(points, 0.9)["setting"], 2)


if __name__ == "__main__":
    unittest.main()
