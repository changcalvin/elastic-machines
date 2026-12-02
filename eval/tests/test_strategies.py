import math
import unittest

from helpers import gateway_module

import strategies as s

policy = gateway_module("policy")


def run(passed, cost, error="", seconds=10.0, turns=4.0):
    return s.Run(passed, cost, seconds, turns, error)


class Lookup(unittest.TestCase):
    runs = {
        ("t1", "sonnet"): run(True, 0.5),
        ("t1", "opus"): run(True, 1.0),
        ("t2", "sonnet"): run(False, 0.6),
        ("t2", "opus"): run(True, 1.2),
        ("t3", "haiku"): run(False, 0.01, error="api_400: tool rejected"),
        ("t3", "opus"): run(True, 1.1),
    }

    def test_plain_lookup(self):
        self.assertEqual(s.outcome(self.runs, "t1", "sonnet").cost, 0.5)

    def test_api_400_rounds_up_to_opus(self):
        out = s.outcome(self.runs, "t3", "haiku")
        self.assertTrue(out.passed)
        self.assertAlmostEqual(out.cost, 1.11)
        self.assertEqual(out.seconds, 20.0)

    def test_cascade(self):
        self.assertAlmostEqual(s.cascade(self.runs, "t1").cost, 0.5)
        two = s.cascade(self.runs, "t2")
        self.assertTrue(two.passed)
        self.assertAlmostEqual(two.cost, 1.8)

    def test_missing_run(self):
        with self.assertRaises(s.MissingRun):
            s.outcome(self.runs, "t1", "haiku")


class Pickers(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(s.rule_pick("a b c", 4), "sonnet")
        self.assertEqual(s.rule_pick("a b c d", 4), "opus")

    def test_own_matches_policy(self):
        self.assertEqual(s.own_pick(0.95, 0.9, policy.own_tier), "sonnet")
        self.assertEqual(s.own_pick(0.5, 0.9, policy.own_tier), "opus")

    def test_jev_matches_policy(self):
        answers = {"complexity": {"probabilities": {"0": 0.0, "1": 0.95, "2": 0.05, "3": 0.0}},
                   "task": {"probabilities": {"code": 1.0}}, "stakes": {"noul": 0.1}}
        self.assertEqual(s.jev_pick(answers, 0.9, policy.choose_tier), "haiku-high")


class Stats(unittest.TestCase):
    def test_mcnemar(self):
        self.assertEqual(s.mcnemar_exact(0, 0), 1.0)
        self.assertAlmostEqual(s.mcnemar_exact(0, 5), 2 / 32)
        self.assertAlmostEqual(s.mcnemar_exact(3, 3), 1.0)

    def test_verdict(self):
        self.assertEqual(s.five_point_verdict(-0.04, 0.1), "pass")
        self.assertEqual(s.five_point_verdict(-0.2, 0.1), "inconclusive")
        self.assertEqual(s.five_point_verdict(-0.4, -0.1), "fail")

    def test_percentile(self):
        self.assertEqual(s.percentile([1, 2, 3, 4, 5], 0.5), 3)
        self.assertAlmostEqual(s.percentile([0, 10], 0.25), 2.5)

    def test_bootstrap_cost_interval_brackets_point(self):
        outs = [s.Outcome(str(i), "sonnet", i % 3 != 0, 0.5 + i / 100, 1, 1) for i in range(25)]
        draws = s.bootstrap_indices(25, 2000)
        low, high = s.cost_interval(outs, draws)
        point = s.cost_per_completed(outs)
        self.assertLess(low, point)
        self.assertGreater(high, point)

    def test_identical_strategies_have_zero_difference(self):
        outs = [s.Outcome(str(i), "opus", i % 2 == 0, 1, 1, 1) for i in range(25)]
        low, high = s.paired_difference_interval(outs, outs, s.bootstrap_indices(25, 500))
        self.assertEqual((low, high), (0, 0))
        self.assertEqual(s.discordant(outs, outs), (0, 0))

    def test_nothing_passed(self):
        outs = [s.Outcome("a", "haiku", False, 0.1, 1, 1)]
        self.assertIsNone(s.cost_per_completed(outs))
        self.assertEqual(s.cost_interval(outs, s.bootstrap_indices(1, 10)), (None, None))
        self.assertTrue(math.isnan(s.percentile([], 0.5)))


if __name__ == "__main__":
    unittest.main()
