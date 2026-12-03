# Evaluation plan

> Owners of everything in `eval/`: **[two teammates]**. Everything outside `eval/` (the gateway, training the router, production signals, market sizing, docs) is Calvin's. The interfaces between the two are in [Handoffs](#handoffs).

The eval is the product's main evidence. It replays coding tasks on each Claude model, records which ones finished, and from that answers what each routing strategy would have cost and completed. It also produces the labels that train our own router.

## What it has to answer

The instructor approved the project with these asks for the final capstone:

1. **Our own router vs Jev.** Train a router on which tasks the cheaper model finished, and compare it with Jev on held-out tasks.
2. **Baselines.** Always-Opus, always-cheaper (always-Sonnet), and one simple rule, scored on tasks kept aside for the final evaluation. If always-Sonnet gets most of the savings, that's important to know.
3. **The eval's own cost,** estimated before running it ([Budget](#budget)).

For each strategy, on the held-out tasks, report:
- cost per completed task, with a 95% interval
- completion rate, with a 95% interval
- savings against always-Opus
- elapsed time per task

## Design: run each task once per model, score strategies offline

Run every task **once on each model** and record the result in `results.csv`. Do not run "routed" sessions as a separate arm. A strategy is scored by looking up the result of the model it would have picked for each task. That makes every extra strategy free, and it's why this fits the budget.

**Why this is valid.** The gateway keeps a conversation on the model it first picked. An unattended `claude -p` run never repeats a prompt, so it never escalates. A routed run is therefore the same as a direct run on the routed model. Five live runs through the gateway confirm this ([step 6](#order-of-work)).

**The one exception.** If a cheaper model rejects a request with a 400 or 404, the gateway resends it on the requested model. If a cheaper-model run fails on an API error like that, record it in the `error` column. Score it as "would have rounded up": cost of the cheap attempt plus the Opus run, with Opus's outcome.

## Tasks

About 65 tasks.

| Source | Count | How |
| --- | --- | --- |
| [SWE-bench Verified](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified) | ~50 | Real GitHub issues with hidden tests (`FAIL_TO_PASS`, `PASS_TO_PASS`) |
| Our own repositories | ~15 | Take a past bug fix, revert it, keep its tests. The issue or commit message becomes the prompt |

- **Stratify by difficulty.** SWE-bench Verified has a `difficulty` column (`<15 min fix`, `15 min - 1 hour`, `1-4 hours`, `>4 hours`). A set of only easy tasks overstates savings, so sample across buckets. Record the bucket for each task.
- **Prefer repos whose environments build on our machines.** See [Risks](#risks).
- **Split once, before any run.** 40 `train` and 25 `test`, stratified by source and difficulty. Commit it to `tasks.json`. That file is the only source of truth for the split. Nobody tunes anything on `test`, including thresholds, rule cut-offs, prompts and effort settings. Pilot tasks come from `train`.
- **The prompt is part of the task.** Store the exact text the agent receives in `tasks.json`. Both routers read that text, so it must be identical in the runs, the labels and the scoring. Use one fixed template, e.g. the issue text plus "Fix this issue. Don't modify the tests."
- **Drop broken tasks first.** For SWE-bench tasks, `run.py --precheck` grades the gold patch with the official harness. It must resolve the task, which needs the environment to build and `PASS_TO_PASS` to pass, so it is stricter than running `PASS_TO_PASS` on the untouched repo. For our own tasks it runs the task's `precheck_cmd` on the untouched repo. Drop any task that fails.

## Models

Run all four rungs the gateway can pick. The Haiku runs cost pennies, and Jev often picks the second Haiku rung for code.

| Rung | `--model` | `--effort` | Runs on |
| --- | --- | --- | --- |
| haiku | `claude-haiku-5-5` | `medium` | train + test |
| haiku-high | `claude-haiku-5-5` | `high` | train + test |
| sonnet | `claude-sonnet-5-5` | *E* | train + test |
| opus | `claude-opus-5-5` | *E* | test only |

*E* is one effort level used for both Sonnet and Opus. When the gateway swaps Opus for Sonnet, it keeps the effort level Claude Code sent, so the eval must do the same. Use Claude Code's default if you can find it in the pilot. If the budget is tight, use `medium`, and write down the choice either way.

**Why no Opus on train tasks.** The router's label is "did Sonnet finish it?", which doesn't need Opus. Opus is only needed to score the always-Opus baseline and the strategies that pick it, and that happens on `test`.

## Running one task

Point Claude Code **directly at the Claude API**, not at the gateway; the gateway would re-route the request. Use the key from the eval workspace ([Budget](#budget)).

```sh
claude -p "$PROMPT" --model claude-sonnet-5-5 --effort "$E" \
  --output-format json --max-budget-usd 1.50 --dangerously-skip-permissions
```

- **Inside the task's container only.** `--dangerously-skip-permissions` lets the agent run anything, so never run it on your own filesystem.
- **No web lookups.** Runs pass `--disallowedTools WebSearch,WebFetch`, so the agent can't look up the upstream fix.
- **Clean Claude Code config.** Install a fresh Claude Code inside the container. Nobody's personal settings, memory, CLAUDE.md, hooks or plugins may reach the runs, because they change behaviour and cost.
- **Fresh checkout per run.** No state carries between runs, and no session is resumed.
- **Hidden tests stay hidden.** Apply `test_patch` only after the agent exits. Then run `FAIL_TO_PASS` and `PASS_TO_PASS`. `passed` means all of them pass.
- **Cost:**
  - Take the token usage from the output and price it with `gateway.pricing.cost_usd`, **one response at a time** (`--output-format stream-json`). Haiku's long-prompt rate depends on one request's size, so pricing a whole session's summed tokens would overcharge every Haiku run. Claude Code's own background calls are what `modelUsage` has beyond the streamed responses, and are priced the same way.
  - Keep Claude Code's `total_cost_usd` as a cross-check.
  - Print one result in the pilot to confirm the field names before writing the parser.
- **Per-run cap:** `--max-budget-usd` of 3.00 for Opus, 1.50 for Sonnet and 0.50 for Haiku. A run that hits its cap counts as failed, and its spend still counts.
- **Frozen runs.** Under x86 emulation on Apple Silicon, Claude Code sometimes freezes: alive, no child process, no transcript write, for up to half an hour. `watchdog.sh` stops such a run after 12 minutes, before `run.py` records it, and the pair is run again later. So a freeze is never scored as a failure. The stopped run's partial spend (cents) is not in `results.csv`. Every stop is in `stalls.log`: 12 in the first 146 Haiku runs. The frozen runs were waiting on an API request that never got an answer. From 2026-12-03 14:30, partway through the test runs, `run.py` sets `API_TIMEOUT_MS` to 2 minutes (Claude Code's default is 10), so such a request is retried inside the run. A request that gets an answer is unaffected. That made stops rarer without ending them: 15 in the test phase's 167 attempts, 9 of them after the change. An agent that is working, for example waiting on a slow test suite, is left alone. Emulation makes those suites slower, so such a run can reach the 45-minute timeout, which counts as failed at the cap.

## Files

```
eval/
  eval.md              this plan
  common.py            rungs, caps, file paths, prompt template, CSV helpers
  docker/Dockerfile    the pinned Claude Code, installed once and mounted read-only into each task's own image
  select_tasks.py      candidates (SWE-bench sample + own_tasks.json) → candidates.json; freeze → tasks.json
  candidates.json      the sampled candidates, before the precheck
  own_tasks.json       our own repos' tasks, written by hand (fields in select_tasks.py)
  precheck.csv         one row per candidate: did its environment build and its tests pass?
  tasks.json           task_id (SWE-bench's instance_id), source, difficulty, split, pilot, prompt. Committed before any run
  run.py               one task × one rung → one row appended to results.csv; also --precheck and --via-gateway
  batch.py             one phase (haiku, pilot, train, test, noise) through run.py, 3 at a time, with a progress bar
  results.csv          every run, append-only
  runs/                Claude Code's raw output for every run, for checking the parser and costs
  watchdog.sh          run it alongside run.py: stops frozen runs before they're recorded (Method)
  stalls.log           every run the watchdog stopped
  labels.py            results.csv → labels.csv
  labels.csv           for train_router.py (format below)
  routers.py           jev → jev_answers.json; own → router_scores.json (out-of-fold on train)
  strategies.py        strategy lookup and the statistics, no I/O
  sweep.py             operating points on train → operating_points.json, sweep.csv, sweep.svg
  livecheck.csv        the five runs through the gateway
  score.py             every strategy on the test split → report.json and report.md
  report.json          what the buyer dashboard shows (format below)
  report.md            final numbers, for the README, brief and deck
  tests/               python3 -m unittest discover -s eval/tests (no API calls, no Docker)
```

`results.csv` has one row per run, and is never edited. A rerun gets the next `run` number.

```
task_id,split,rung,model,effort,run,passed,cost_usd,turns,seconds,input_tokens,output_tokens,cache_read_tokens,cache_write_tokens,error
```

`labels.csv` has one row per task. `sonnet_enough` is 1 if Sonnet's first run passed, else 0:

```
task_id,split,prompt,sonnet_enough
```

`report.json` is what the buyer dashboard's "Before rollout" section shows. It's served by `GET /admin/replay`. Intervals are fractions (0.52 = 52%). Costs are `null` when a strategy finished nothing. Mark always-Opus as `"role": "baseline"`, our router as `"ours"`, and the Sonnet-then-Opus cascade as `"upper_bound"`; leave `role` out for the rest.

```json
{
  "tasks": 25,
  "note": "Held-out test split, one run per task per model, December 2026.",
  "strategies": [
    {"name": "Always Opus", "completed": 18, "completion_low": 0.52, "completion_high": 0.86,
     "cost_per_completed_usd": 1.52, "cost_low_usd": 1.21, "cost_high_usd": 1.95,
     "lost_vs_opus": 0, "won_vs_opus": 0, "role": "baseline"}
  ]
}
```

## Strategies to score

Score these on `test` only, each picking one rung per task:

| Strategy | How it picks |
| --- | --- |
| Always Opus | opus |
| Always Sonnet | sonnet |
| Always Haiku | haiku |
| Simple rule | Sonnet if the prompt is under *N* words, else Opus. Choose *N* on `train` |
| Jev | `choose_tier(answers, confidence)` on Jev's answers for the prompt |
| Our router | `own_tier(p, confidence)`, where `p` comes from Calvin's `router.joblib` |
| Sonnet, then Opus if tests fail | Cost is Sonnet's, plus Opus's when Sonnet failed. **An upper bound only:** it uses the hidden tests, which production doesn't have |

- **Confidence.** For Jev and our router, sweep `confidence` from 0.5 to 0.99 on `train` and plot cost against completion. Pick the operating point on `train`, then report `test` at that point. The gateway takes the chosen value from its `CONFIDENCE` environment variable; `score.py` reads it from `operating_points.json`.
- **Calling Jev.** Call it once per task and save the answers to `jev_answers.json`, so scoring never calls it twice.
- **Expect the prompt-length rule to be a strong baseline.** On SWE-bench's difficulty ratings, prompt length alone predicts difficulty as well as our classifier does (AUC 0.61 vs 0.56; see `docs/architecture.md`).

## Metrics and statistics

Report all of these per strategy, on the 25 test tasks.

**Completion rate.** Passed tasks ÷ 25, with a Wilson 95% interval from `gateway.tuning.wilson`.

**Cost per completed task.** Total spend on all tasks, failures included, ÷ passed tasks. Give a 95% interval by bootstrapping over tasks (resample the 25 tasks with replacement, 10,000 times).

**Savings.** 1 − (this strategy's cost per completed task ÷ always-Opus's).

**Paired comparison with Opus.** Count:
- *b*: tasks Opus passed and the strategy failed
- *c*: tasks the strategy passed and Opus failed

With 25 tasks, *b* and *c* say more than any percentage. Add the exact McNemar test.

**Elapsed time and turns.** The median per task.

**The proposal's 5-point rule.** A strategy passes if the lower bound of the paired 95% interval on its completion rate minus Opus's is at least −5 points. If the interval is wider than that, report the result as **inconclusive**, not as a pass. With 25 tasks this will very likely be inconclusive, and the report should say so plainly.

**Noise.** Rerun 8 test tasks once more on Sonnet and Opus (`random.Random(0).sample` of the sorted test task ids, in `batch.py`). Report how often the same task on the same model flips between pass and fail. A high flip rate means the single-run labels are noisy; say so next to the router results.

## Decision rules

Written here, and committed, **before scoring `test`**. `score.py` applies them as written.

**Operating points** (`sweep.py`, on `train` only). For the rule's cut-off *N* and for each router's `confidence`, take the setting with the lowest estimated cost per completed task whose estimated completion is no more than 5 points below always-Opus's. Ties, and the case where nothing qualifies, go to the safer setting (smaller *N*, higher confidence). Train has Opus only on the pilot tasks, so elsewhere Opus's outcome is estimated as the pilot's Opus pass rate and mean cost, the same for every strategy. Our router's train scores are out-of-fold, so no score comes from a model that saw that task's label.

1. **Default router.** Compare our router with Jev on the same test tasks: *b* = tasks Jev passed and ours failed, *c* = the reverse.
   - **Jev is clearly better** if the exact McNemar test gives p < 0.05 and *b* > *c*. Jev then stays the default, and the report says so.
   - **Otherwise our router is within the noise of Jev, and we ship our own.** It has no third-party dependency, keeps prompts in the gateway and costs nothing per request. The report also says whether their cost-per-completed intervals overlap.
2. **Always-Sonnet.** Always-Sonnet is "clearly below Opus" if the whole paired 95% interval on its completion rate minus Opus's is below 0. If it is not clearly below, saves something, and its savings are at least 80% of the better router's savings (compared as savings ≥ 0.8 × the router's, so a router that saves nothing still gives a verdict), the headline becomes "replay report plus a recommended default model". The router is then secondary.
3. **Haiku.** If the better Haiku rung passes fewer than 10% of `train` tasks, our router stays Sonnet-or-Opus.

**The 5-point rule.** *Pass* if the lower bound of the paired 95% interval (bootstrap over tasks) on completion minus Opus's is at least −5 points. *Fail* if the whole interval is below −5 points. Otherwise *inconclusive*.

## Budget

Calvin has about **$100 of Claude credit in total**, shared with development. The eval gets about $90, and other providers' credit is separate. Estimates per run, to be replaced by the pilot's measured numbers: **Opus $1.10, Sonnet $0.50, Haiku $0.05.**

**The plan as first proposed** (70 tasks, 3 runs on Opus and 3 routed, plus a 200-prompt judge test):

| Part | Runs | Cost |
| --- | --- | --- |
| Opus runs (70 × 3) | 210 | ~$231 |
| Routed runs (70 × 3) | 210 | ~$95 |
| Judge test | | ~$15 |
| **Total** | | **~$340** (~$170–680 if per-run costs are half or double) |

That doesn't fit, which is why the design changed.

**This plan:**

| Step | Runs | Cost |
| --- | --- | --- |
| Debug the harness on Haiku only | ~30 | ~$2 |
| Pilot: 5 train tasks × 4 rungs | 20 | ~$9 |
| Train: 35 more tasks × haiku, haiku-high, sonnet | 105 | ~$21 |
| Test: 25 tasks × 4 rungs | 100 | ~$43 |
| Noise: 8 test tasks × sonnet + opus | 16 | ~$13 |
| Live check: 5 tasks through the gateway | 5 | ~$4 |
| Jev: one call per task, on TypeSafe credit | 65 | <$0.01 |
| **Total** | | **~$92** |

**Kill switches:**
- **A separate eval workspace** in the Claude Console, with its own API key and a **spend limit of $90**.
- **Never debug on Sonnet or Opus.** Get the harness fully working on Haiku first.
- **`--max-budget-usd` on every run** (caps above).
- **`run.py` stops** once the summed `cost_usd` in `results.csv` passes $85.
- **Count every dollar,** including debugging runs and failed runs.

**Pilot gate.** After the pilot, put the measured cost per run into this file.
- If Opus averages more than $1.50, cut `test` to 20 tasks and drop the noise reruns.
- If it averages under $0.80, add `test` tasks.

**Measured (December 3, 2026).** Per run, mean: Haiku $0.007, Haiku-high $0.018 (148 runs), Sonnet $0.035 and Opus $0.084 (pilot, 5 each). Sonnet and Opus take a median of 3–4 turns; Haiku 8, Haiku-high 11. At these prices the rest of the plan (41 train Sonnet runs, 28 test tasks × Sonnet and Opus, the noise reruns and the live check) costs about $6. Opus is far under $0.80, so the gate says add `test` tasks. The limit is disk and time, not money: each SWE-bench image is about 2 GB and only about 23 GB is free.

**If money is left, spend it in this order:**
1. More `test` tasks, which tighten every interval.
2. Opus at `--effort low` on `test` (~$14). It's the first question a reviewer will ask: did you just need a lower effort setting?
3. Judge noise check (~$5): 100 short prompts, two Opus answers each, judged by `gateway.judge`. This is the proposal's failure mode 3.

## How to run it

> **Status (December 3, 2026): done.** Every phase ran: 98 tasks (46 train, 52 test, after 24 test tasks were added at the pilot gate), all four rungs on test, the noise reruns and the live check. Results are in [report.md](report.md). Not done: `own_tasks.json`, so every task is from SWE-bench.

All from the repo root. Python 3.12 with `pip install -r backend/requirements.txt -e "backend[dev]" swebench==5.0.2`, Docker, and `EVAL_ANTHROPIC_API_KEY` set to the eval workspace's key. Check any command first with `--dry-run`.

```sh
python3 -m unittest discover -s eval/tests                      # 0. the eval's own tests

python eval/select_tasks.py candidates                           # 1. sample candidates (+ own_tasks.json)
for t in $(jq -r '.tasks[].task_id' eval/candidates.json); do python eval/run.py $t --precheck; done
python eval/run.py <one candidate> --tasks eval/candidates.json --rung haiku   # harness debugging, Haiku only
python eval/select_tasks.py freeze                               # 2. tasks.json; commit it, send it to Calvin

# batch.py runs a phase 3 at a time with a progress bar, the watchdog and the Mac kept awake, and skips
# recorded pairs, so the same command again retries whatever didn't finish. --dry-run lists the runs first.
python eval/batch.py haiku                                       #    both Haiku rungs on every task (cheap, done first)
python eval/batch.py pilot                                       # 3. pilot, then update Budget
python eval/batch.py train                                       # 4. train runs
python eval/labels.py                                            #    labels.csv → Calvin trains router.joblib
python eval/routers.py jev                                       #    JEV_API_KEY from Calvin
python eval/routers.py own --model backend/router.joblib --extra backend/swebench_labels.csv  # --extra: whatever Calvin trained with
python eval/sweep.py                                             #    operating_points.json; commit it before test

python eval/batch.py test                                        # 5. test runs
python eval/batch.py noise                                       #    8 test tasks × sonnet, opus, once more

python eval/run.py <test task> --via-gateway http://host.docker.internal:8000   # 6. live check, ×5, needs EVAL_GATEWAY_KEY and EVAL_GATEWAY_ADMIN_TOKEN
python eval/score.py                                             # 7. report.json and report.md
```

Harness debugging rows stay in `results.csv`, because every dollar counts. A task's scored run is its run 1 on the frozen split, so debug on a candidate that won't be used, or treat that task's first run as final.

## Handoffs

**From Calvin to you:**

| What | Where |
| --- | --- |
| Prices | `gateway.pricing.cost_usd(model, usage)` |
| Routing rules | `gateway.policy.choose_tier(answers, confidence)` and `own_tier(p, confidence)` |
| Jev, exactly as production asks it | `await gateway.router.jev_answers(http, {"messages": [{"role": "user", "content": prompt}]}, prompt)`. Set `DB_PATH=:memory:` and `JEV_API_KEY` before importing |
| Wilson interval | `gateway.tuning.wilson(passed, n)` |
| Trained router | `backend/router.joblib`, trained on `train` rows only; `joblib.load(...).predict_proba([prompt])[0][1]` |
| Gateway for the live check | `ROUTER=own`. Calvin runs it |
| Jev key (`JEV_API_KEY`) | From Calvin |

Install with `pip install -r backend/requirements.txt -e "backend[dev]"` from the repo root.

**From you to Calvin:**
- **`tasks.json` with the split, as early as possible.** It's a list of objects, each with a `task_id`; for SWE-bench tasks that's the `instance_id`. Calvin's `swebench_labels.py` leaves every listed task out of the free training labels.
- **Measured cost per run after the pilot,** for the eval-cost line in the brief.
- **`labels.csv`** after the train runs.
- **`results.csv`, `report.json` and `report.md`** at the end.

## Order of work

1. **One SWE-bench task, end to end, in Docker, on Haiku.** This is the biggest risk, so do it first.
2. **Choose the tasks and the split.** Commit `tasks.json` and send it to Calvin.
3. **Pilot,** then update the budget with the measured costs.
4. **Train runs,** then send `labels.csv` to Calvin, who trains the router.
5. **Commit the decision rules,** then run `test`.
6. **Live check.** Five `test` tasks through the gateway with `ROUTER=own`. The rung it picks and the outcome should match the lookup. The tasks are the first three in `tasks.json` that our router sends to Opus and the first two it sends to Sonnet, so both routes are checked. The gateway labels every answer with the requested model's name, so `run.py` takes the models and cost from the gateway's admin API, not the transcript. On December 3 the first four rows were recorded from the transcript, which showed Opus for all of them. They were corrected from the gateway's log before scoring.
7. **Score,** write `report.md`, and send the headline table to Calvin for the README, brief and deck.

## Risks

- **SWE-bench environments on Apple Silicon.** Most images are x86 and slow or broken under emulation. If step 1 takes more than a day, shift tasks toward our own repos. Their sessions are also shorter, so they cost less.
- **Leaks:** hidden tests visible to the agent, personal Claude Code config inside a run, or any tuning on `test`. Each one invalidates the result.
- **Flaky tests.** The pre-check above catches tests that already fail. The noise reruns measure the rest.
- **Rate limits.** Run one at a time, or two or three in parallel at most.
- **Small numbers.** 25 test tasks give wide intervals. Report what the data supports, and use "inconclusive" when that's the honest answer.
