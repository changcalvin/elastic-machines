# Elastic Machines

For engineering organizations of about 150–2,000 engineers that pay for Claude Code by the token, Elastic Machines sends each coding session to the cheapest Claude model that can finish it, and proves the saving with cost per completed task on the team's own code.

Most coding sessions don't need Opus, but teams default to it because a failed task costs more than the tokens. Elastic Machines is a gateway between Claude Code and the Claude API. For each new session, a router predicts whether a cheaper model will finish it. The gateway then answers with that model, never above the one you asked for. When it's unsure, it rounds up.

- **Drop-in.** The gateway speaks the Claude Messages API, so Claude Code and any Claude SDK work by changing one base URL.
- **Our own router, trained on your replays.** We replay a team's past tasks on each model, record which ones finished, and train the router on that. Jev, a third-party router, is kept as the comparison.
- **Evidence before rollout.** The replay report shows cost per completed task for each strategy (always Opus, always Sonnet, a simple rule, Jev, our router) on held-out tasks. See [eval/eval.md](eval/eval.md).
- **Signals after rollout.** Per model: how often people ask again, and whether the session's last test run passed. A blind judge also checks a sample of plain-text answers.
- **Private by default.** Only metadata is stored, never prompts or answers. With our own router, the prompt never leaves the gateway.

## Demo Day deliverables

- **Product brief:** [deliverables/brief.pdf](deliverables/brief.pdf), from [docs/brief.md](docs/brief.md)
- **Deck:** [deliverables/deck.pdf](deliverables/deck.pdf). To present, open [demo/demo-day.html](demo/demo-day.html) in a browser
- **Technical appendix:** [deliverables/appendix.pdf](deliverables/appendix.pdf), from [docs/appendix.md](docs/appendix.md)
- **Demo video (3–5 min):** [deliverables/demo-video.mp4](deliverables/demo-video.mp4)
- **Eval set and results:** [eval/](eval/), with the results in [eval/report.md](eval/report.md)
- **Running the demo:** [demo/README.md](demo/README.md)

## How routing works

The model you pick is a ceiling. A router rates each new conversation, and the gateway answers from that rung:

| Rung | Claude |
| --- | --- |
| Trivial | Haiku 5.5, medium effort |
| Routine | Haiku 5.5, high effort |
| Involved | Sonnet 5.5 |
| Expert | Opus 5.5 |

There are two routers, chosen with `ROUTER`:

- **`own`**: a classifier trained by `backend/train_router.py` on which tasks Sonnet finished in our replays. It picks Sonnet when it's at least `CONFIDENCE` sure Sonnet is enough (default 0.9; the eval set 0.94 on its training tasks), and Opus otherwise.
- **`jev`**: Jev, TypeSafe AI's routing model, answers three questions about the prompt and can pick any rung.

A conversation stays on one rung. If you ask the same thing again, it quietly moves up one. If the router fails, the request stays on the model you picked. When quality checks find cheaper answers slipping, the bar rises automatically for that task type or team, whichever router is on.

## Quickstart

### With Docker

```sh
git clone https://github.com/changcalvin/elastic-machines.git
cd elastic-machines
cp backend/.env.example backend/.env   # then fill in the keys (table in step 2)
docker compose up --build
```

The gateway runs on http://localhost:8000 and the dashboard on http://localhost:5173, both reachable from this machine only. Point Claude Code at the gateway as in step 5.

### Without API keys

To see the dashboard with simulated traffic and no keys at all:

```sh
cp backend/.env.example backend/.env
docker compose run --rm -e DB_PATH=/data/sim.db gateway python simulate_drift.py
DB_PATH=/data/sim.db docker compose up --build
```

The simulator replays 9,000 made-up requests through the real gateway code, with a quality drift partway through. Its teams are labeled "(simulated)". Its requests are single-turn, with no tool calls or test runs, so the coverage and test-run panels don't look like Claude Code traffic. `docker compose down -v` clears it.

The steps below run it without Docker.

### 1. Check prerequisites

- Python 3.12 or later, and Node 20.19 or later
- An [Anthropic API key](https://console.anthropic.com/)
- For `ROUTER=jev`: a TypeSafe API key for Jev. For `ROUTER=own`: a trained router file (step 3)

### 2. Configure the backend

```sh
git clone https://github.com/changcalvin/elastic-machines.git
cd elastic-machines/backend
cp .env.example .env
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -e ".[dev]"   # pinned versions the tests pass with
```

Open `backend/.env` and fill it in:

| Variable | Required | What it's for |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | Yes | Claude models, and the judge used for quality checks |
| `ROUTER` | No | `own` or `jev`. Default `jev` |
| `ROUTER_MODEL` | For `own` | The file `train_router.py` wrote. Default `router.joblib` |
| `CONFIDENCE` | No | The router's operating point, from `eval/sweep.py` (`own_confidence` in `operating_points.json`). Between 0.80 and 0.95. Default `0.9` |
| `JEV_API_KEY` | For `jev` | TypeSafe API key for Jev. Without it every request stays on the model you picked |
| `GATEWAY_KEYS` | Yes | Keys your users and tools present, as `key:team` pairs |
| `ADMIN_TOKEN` | Yes | Unlocks the `/admin` endpoints |
| `SHADOW_RATE` | No | Share of cheaper answers to quality-check. Default `0.03`, and `0` turns checks off |
| `SHADOW_DAILY_BUDGET_USD` | No | Daily spend cap for quality checks. Default `25` |

### 3. Train the router (for `ROUTER=own`)

```sh
.venv/bin/python train_router.py ../eval/labels.csv --out router.joblib
```

`labels.csv` comes from the eval: one row per task, with the `prompt`, whether Sonnet finished it (`sonnet_enough`, 1 or 0), and its `split`. Only `train` rows are used. It prints a cross-validated AUC so you can see whether it learned anything.

To add 500 free stand-in labels from SWE-bench Verified's difficulty ratings, leaving out every eval task, run:

```sh
.venv/bin/python swebench_labels.py ../eval/tasks.json --out swebench_labels.csv
.venv/bin/python train_router.py ../eval/labels.csv swebench_labels.csv --out router.joblib
```

This second command rebuilds the router the eval scored, exactly. Run it at `CONFIDENCE=0.94`.

Add `--compare` to `train_router.py` to see how other features would do instead of saving a model.

When the eval scores the router (`eval/routers.py own`), pass it the same stand-in file with `--extra swebench_labels.csv`. Its train-split scores come from models refit without each task, and those must be trained on the same mix as the shipped model, or the confidence it picks on train won't match the test scores.

### 4. Start the backend

```sh
.venv/bin/uvicorn gateway.main:app --env-file .env
```

The gateway listens on http://localhost:8000.

### 5. Use it from Claude Code

```sh
export ANTHROPIC_BASE_URL=http://localhost:8000
export ANTHROPIC_AUTH_TOKEN=<a key from GATEWAY_KEYS>
claude
```

### 6. Open the dashboard

```sh
cd elastic-machines/frontend
npm install
npm run dev
```

Open http://localhost:5173. The dashboard is for whoever owns the Claude Code budget, and has three sections:
- **Before rollout:** the replay report, showing what each routing strategy cost and finished on held-out tasks. It reads `eval/report.json`, or the file named by `REPLAY_REPORT`.
- **After rollout:** spend against what the requested models would have cost, overall and per team.
- **Quality:** re-asks and test outcomes per model, how much the judge can see, and its verdicts.

It refreshes every 5 seconds. There's no sign-in: the dev server attaches `ADMIN_TOKEN` from `backend/.env` to each request, so run it only where you'd let anyone see the admin data.

## API

| Endpoint | Purpose |
| --- | --- |
| `POST /v1/messages` | The Claude Messages API, routed |
| `GET /v1/models` | The models you can pick: Opus 5.5 and Sonnet 5.5 |
| `POST /v1/messages/count_tokens` | Claude token counting, passed through |
| `GET /admin/summary` | Spend and savings per team, plus `signals` (per starting model: conversations, re-asks, last test runs passed or failed) and `coverage` (cheaper answers and their spend by whether the judge can check them, and how many sit in sessions with a known test outcome). Needs `ADMIN_TOKEN` |
| `GET /admin/replay` | The eval's replay report (`eval/report.json`), or 404 until the eval has written one. Needs `ADMIN_TOKEN` |
| `GET /admin/quality`, `/admin/requests` | Judge results and the request log. Needs `ADMIN_TOKEN` |

## Development

```sh
cd backend
.venv/bin/pytest                                              # tests, against fake Claude and Jev APIs
DB_PATH=:memory: .venv/bin/python simulate_drift.py           # quality drift demo
DB_PATH=:memory: .venv/bin/python simulate_drift.py --sweep   # sample rate trade-offs
```

```
backend/
  gateway/          the gateway: routing, pricing, quality checks
  train_router.py   trains our own router from eval labels
  swebench_labels.py  free stand-in labels from SWE-bench Verified
  tests/
eval/               the replay eval: tasks, runs, results, scoring (see eval/eval.md)
frontend/           the buyer dashboard
demo/               what the demo shows, how to run it, and its sample task
deliverables/       the brief, deck and appendix as PDFs, and the demo video
docs/               the product brief, technical appendix and market size
compose.yaml        the gateway and dashboard in Docker
```

## Status

As of December 3, 2026.

**Done**
- **The gateway works with the live Claude API and Jev.** Live check: Claude Code was asked to fix a failing test through the gateway, with Opus requested.
  - Jev and our router each sent the session to Sonnet.
  - The test passed, and the gateway logged the passing run.
  - It cost half of Opus ($0.044 against $0.088).

  The live runs also caught two bugs, now fixed and covered by tests: the test-run signal missed Claude Code's message layout, and coverage miscounted streamed answers. All live checks so far cost about $0.50.
- **Two routers:** our own, trained from eval labels, and Jev. Each conversation stays on one model, the requested model is a ceiling, and any failure keeps the requested model.
- **Signals after rollout:** re-asks and each session's last test run per starting model, plus the share of cheaper answers and spend the judge can and can't check.
- **Tests** against fake Claude and Jev APIs, with pinned dependencies (`backend/requirements.txt`).
- **Runs from a clean checkout:** in Docker with one command, or locally from the pinned dependencies. Without API keys, it shows simulated traffic. Checked on a fresh clone.
- **Buyer dashboard:** the replay report, live savings per team, quality signals, judge coverage and verdicts.
- **Course write-ups:** the product brief, the technical appendix, and a 7-slide deck ([demo/demo-day.html](demo/demo-day.html); how to run the demo is in [demo/README.md](demo/README.md)), with the eval's numbers.
- **The eval ran** (`eval/`, harness by two teammates; [report](eval/report.md)). 98 SWE-bench Verified tasks, each run by Claude Code in the benchmark's Docker image: 46 to train the router and set operating points, 52 held out. $17.29 in all, failures and debugging included.

  | On 52 held-out tasks | Finished | Cost per finished task |
  | --- | --- | --- |
  | Always Opus | 47 | $0.144 |
  | Always Sonnet | 41 | $0.080 (45% less) |
  | Always Haiku | 41 | $0.010 (93% less) |
  | Prompt-length rule | 43 | $0.094 (35% less) |
  | Jev | 47 | $0.139 (3% less) |
  | Our router | 46 | $0.138 (4% less) |
  | Sonnet, then Opus if the tests fail (upper bound) | 48 | $0.101 (29% less) |

  Cheaper models finish most tasks but clearly fewer than Opus, and the prompt doesn't say which ones they'll miss: our router's AUC on held-out tasks is 0.51. So both routers stayed on Opus and saved 3–4%. The committed rule picks our router over Jev, since Jev isn't clearly better (`ROUTER=own`, `CONFIDENCE=0.94`). The replay report, which shows each team that trade on its own tasks, is the product. Live check: 5 held-out tasks ran through the gateway with our router and Opus requested. It chose the same model as the lookup on all 5 (3 Opus, 2 Sonnet), and each outcome matched.
- **Plans:** the evaluation design and budget ([eval/eval.md](eval/eval.md)), and a rough market size ([docs/market-size.md](docs/market-size.md)). The market size moved the target customer from 50–300 engineers to 150–2,000.

**Next**
- **Check the work instead of predicting it:** start on a cheaper model and move up when the session's own test run fails. The eval's upper bound for this is 29% saved with no task lost.
- **Replay on a customer's own code:** every eval task is from SWE-bench, and the trade differs by codebase.

Prices in `backend/gateway/pricing.py` are list prices from November 2026.

[docs/brief.md](docs/brief.md) is the product brief, also as a [4-page PDF](deliverables/brief.pdf). [docs/appendix.md](docs/appendix.md) is the technical appendix: model choices, data sources, prompt strategy and the decisions behind them. [proposal.md](proposal.md) is the approved proposal, and [eval/eval.md](eval/eval.md) is the evaluation plan.

## License

[MIT](LICENSE)
