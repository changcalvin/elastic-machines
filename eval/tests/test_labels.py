import unittest

import helpers  # noqa: F401
import labels


class Labels(unittest.TestCase):
    def test_first_sonnet_run_only(self):
        tasks = [{"task_id": t, "split": "train", "prompt": f"fix {t}"} for t in ("a", "b", "c", "d")]
        results = [
            {"task_id": "a", "rung": "sonnet", "run": "1", "passed": "1", "error": ""},
            {"task_id": "a", "rung": "sonnet", "run": "2", "passed": "0", "error": ""},  # noise rerun
            {"task_id": "b", "rung": "sonnet", "run": "1", "passed": "0", "error": "budget_cap"},
            {"task_id": "c", "rung": "haiku", "run": "1", "passed": "1", "error": ""},
            {"task_id": "d", "rung": "sonnet", "run": "1", "passed": "0", "error": "api_400: bad"},
        ]
        rows, missing = labels.build(tasks, results)
        self.assertEqual([(r["task_id"], r["sonnet_enough"]) for r in rows], [("a", 1), ("b", 0)])
        self.assertEqual(rows[0]["prompt"], "fix a")
        self.assertEqual(missing, ["c", "d"])


if __name__ == "__main__":
    unittest.main()
