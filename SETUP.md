# Setting up Elastic Machines

How to run the gateway and dashboard, with Docker or without, and how the routing works. Back to the [README](README.md).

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
deliverables/       the brief, deck and appendix as PDFs (brief and appendix also in Markdown), and the demo video
compose.yaml        the gateway and dashboard in Docker
```

Prices in `backend/gateway/pricing.py` are list prices from November 2026.
