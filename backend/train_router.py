"""Trains our own router: the chance that Sonnet finishes a task, from the prompt that starts it.

    .venv/bin/python train_router.py ../eval/labels.csv [more.csv ...] [--out router.joblib]
    .venv/bin/python train_router.py ../eval/labels.csv --compare    # how well other features would do

Each CSV needs `prompt` and `sonnet_enough` (1 or 0) columns. Rows whose `split` column says
anything but `train` are skipped, so held-out test tasks can't leak into training.
Then run the gateway with ROUTER=own and ROUTER_MODEL pointing at the output.
"""
import argparse
import csv
from collections import Counter

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import cross_val_score
from sklearn.pipeline import make_pipeline


def load(paths: list[str]) -> tuple[list[str], list[bool]]:
    rows = []
    for path in paths:
        with open(path, newline="") as f:
            rows += [r for r in csv.DictReader(f) if (r.get("split") or "train") == "train"]
    return [r["prompt"] for r in rows], [r["sonnet_enough"].strip() == "1" for r in rows]


def pipeline():
    # ponytail: TF-IDF words. Swap the first step for prompt embeddings if this loses to Jev on held-out tasks.
    # No class weighting: the gateway reads the output as a probability, so it has to stay calibrated.
    return make_pipeline(TfidfVectorizer(sublinear_tf=True, stop_words="english"), LogisticRegression())


def compare(prompts: list[str], labels: list[bool], folds: int) -> None:
    """Cross-validated AUC of the shipped features against cheaper and richer ones, for the write-up."""
    candidates = {
        "words (shipped)": pipeline(),
        "character n-grams": make_pipeline(
            TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=3),
            LogisticRegression(C=10, max_iter=2000),
        ),
    }
    for name, model in candidates.items():
        auc = cross_val_score(model, prompts, labels, cv=folds, scoring="roc_auc")
        print(f"  {name:20} AUC {auc.mean():.2f}")
    # The simple rule needs no training: longer prompts are treated as harder.
    print(f"  {'prompt length alone':20} AUC {roc_auc_score(labels, [-len(p) for p in prompts]):.2f}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("labels", nargs="+")
    parser.add_argument("--out", default="router.joblib")
    parser.add_argument("--compare", action="store_true", help="only compare features, save nothing")
    args = parser.parse_args()

    prompts, labels = load(args.labels)
    counts = Counter(labels)
    if len(counts) < 2:
        raise SystemExit(f"Need both outcomes to learn from, got {dict(counts)} from {len(labels)} prompts")
    print(f"{len(labels)} training prompts, Sonnet was enough on {counts[True]}")

    folds = min(5, *counts.values())
    if args.compare:
        print(f"{folds}-fold cross-validated AUC (0.5 is guessing):")
        return compare(prompts, labels, folds)
    if folds >= 2:
        auc = cross_val_score(pipeline(), prompts, labels, cv=folds, scoring="roc_auc")
        print(f"{folds}-fold cross-validated AUC {auc.mean():.2f} (0.5 is guessing)")

    joblib.dump(pipeline().fit(prompts, labels), args.out)
    print(f"Saved {args.out}")


if __name__ == "__main__":
    main()
