import unittest
from collections import Counter

import helpers  # noqa: F401  (puts eval/ on the path)
import select_tasks as st


def task(i, source="swebench", difficulty="<15 min fix", rank=None):
    return {"task_id": f"t{i:03}", "source": source, "difficulty": difficulty, "rank": rank or i, "prompt": "p"}


class Split(unittest.TestCase):
    def tasks(self):
        out = [task(i, difficulty=st.BUCKETS[i % 3]) for i in range(50)]
        return out + [task(100 + i, source="own", difficulty=st.BUCKETS[i % 2]) for i in range(15)]

    def test_exact_counts_and_pilot(self):
        split = st.stratified_split(self.tasks(), 25 / 65, 5)
        counts = Counter(t["split"] for t in split)
        self.assertEqual(counts, {"train": 40, "test": 25})
        pilots = [t for t in split if t["pilot"]]
        self.assertEqual(len(pilots), 5)
        self.assertTrue(all(t["split"] == "train" for t in pilots))

    def test_every_stratum_in_both_splits(self):
        split = st.stratified_split(self.tasks(), 25 / 65, 5)
        for key in {(t["source"], t["difficulty"]) for t in split}:
            splits = {t["split"] for t in split if (t["source"], t["difficulty"]) == key}
            self.assertEqual(splits, {"train", "test"}, key)

    def test_deterministic(self):
        self.assertEqual(st.stratified_split(self.tasks(), 0.4, 5), st.stratified_split(self.tasks(), 0.4, 5))


class Freeze(unittest.TestCase):
    def test_drops_failed_and_fills_quota_in_rank_order(self):
        candidates = [task(i, rank=i) for i in range(1, 6)] + [task(9, source="own")]
        passed = {"t001", "t003", "t004", "t005", "t009"}
        kept = st.freeze(candidates, passed, {"<15 min fix": 3})
        self.assertEqual([t["task_id"] for t in kept], ["t001", "t003", "t004", "t009"])
        self.assertNotIn("rank", kept[0])


class Sample(unittest.TestCase):
    def test_quota_oversample_and_repo_cap(self):
        rows = [{"instance_id": f"r{i}", "repo": "big/repo" if i < 80 else f"o/{i}", "difficulty": "<15 min fix",
                 "base_commit": "abc", "problem_statement": " issue "} for i in range(100)]
        chosen = st.sample_swebench(rows, {"<15 min fix": 10})
        self.assertEqual(len(chosen), 15)
        self.assertLessEqual(sum(c["repo"] == "big/repo" for c in chosen), int(st.MAX_PER_REPO * 15))
        self.assertTrue(chosen[0]["prompt"].startswith("issue\n\nFix this issue."))


if __name__ == "__main__":
    unittest.main()
