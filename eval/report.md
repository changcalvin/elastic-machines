# Replay eval: results

Held-out test split, 52 tasks, one run per task per model. Scored December 3, 2026 by `eval/score.py`; method in [eval.md](eval.md).

| Strategy | Completed | 95% interval | Cost per completed task | 95% interval | Savings vs Opus | Lost / won vs Opus | McNemar p | 5-point rule | Median time | Median turns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Always Opus | 47 of 52 | 79%–96% | $0.14 | $0.12–$0.17 | – | – | – | – | 35.4s | 6.0 |
| Always Sonnet | 41 of 52 | 66%–88% | $0.08 | $0.06–$0.11 | 45% | 7 / 1 | 0.0703 | inconclusive | 19.4s | 5.0 |
| Always Haiku | 41 of 52 | 66%–88% | $0.01 | $0.01–$0.01 | 93% | 7 / 1 | 0.0703 | inconclusive | 46.3s | 9.0 |
| Simple rule (Sonnet under 463 words) | 43 of 52 | 70%–91% | $0.09 | $0.07–$0.13 | 35% | 5 / 1 | 0.2188 | inconclusive | 21.1s | 5.0 |
| Jev (confidence 0.5) | 47 of 52 | 79%–96% | $0.14 | $0.11–$0.17 | 3% | 0 / 0 | 1.0 | pass | 35.4s | 6.0 |
| Our router (confidence 0.94) | 46 of 52 | 77%–95% | $0.14 | $0.11–$0.17 | 4% | 1 / 0 | 1.0 | inconclusive | 34.9s | 5.0 |
| Sonnet, then Opus if tests fail *(upper bound: uses the hidden tests)* | 48 of 52 | 82%–97% | $0.10 | $0.07–$0.14 | 29% | 0 / 1 | 1.0 | pass | 25.6s | 6.0 |

## Decisions

1. **Ship our own router as the default.** It is within the noise of Jev: on test, Jev passed 1 task(s) ours failed and ours passed 0 Jev failed (exact McNemar p = 1.000); cost intervals overlap.
2. Always-Sonnet does not take the headline: its completion is clearly below Opus's.
3. Haiku passes at least 10% of train: consider a Haiku rung (best Haiku rung passed 72% of train).

**Inconclusive under the 5-point rule:** Always Sonnet, Always Haiku, Simple rule (Sonnet under 463 words), Our router (confidence 0.94). With 52 tasks the paired interval on completion is wider than 5 points, so these are not passes.

## Noise

Same task, same model, run twice: 0 of 16 pairs flipped between pass and fail (0%). Router labels come from single runs, so read the router results with that in mind.

## Live check through the gateway

5 test tasks through the gateway with `ROUTER=own`: the rung matched the lookup on 5, the outcome on 5.

| Task | Expected rung | Models used | Live passed | Lookup passed |
| --- | --- | --- | --- | --- |
| astropy__astropy-13579 | opus | claude-opus-5-5 | True | True |
| django__django-11885 | opus | claude-opus-5-5 | True | True |
| sympy__sympy-17630 | sonnet | claude-sonnet-5-5 | False | False |
| pydata__xarray-6721 | sonnet | claude-sonnet-5-5 | True | True |
| django__django-10554 | opus | claude-opus-5-5 | True | True |

## Operating points (chosen on train)

Rule: Sonnet under 463 words. Jev confidence 0.5. Our router confidence 0.94. Criterion: lowest estimated cost per completed task with completion >= always-Opus - 0.05.

## Eval cost

All runs in results.csv, debugging and failures included: $17.29.
