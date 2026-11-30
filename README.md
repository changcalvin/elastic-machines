# Elastic Machines

For engineering teams that pay for Claude Code by the token, Elastic Machines sends each coding session to the cheapest Claude model that can finish it, and proves the saving with cost per completed task on the team's own code.

Most coding sessions don't need Opus, but teams default to it because a failed task costs more than the tokens. Elastic Machines is a gateway between Claude Code and the Claude API. For each new session, a router predicts whether a cheaper model will finish it. The gateway then answers with that model, never above the one you asked for. When it's unsure, it rounds up.

- **Drop-in.** The gateway speaks the Claude Messages API, so Claude Code and any Claude SDK work by changing one base URL.
- **Our own router, trained on your replays.** We replay a team's past tasks on each model, record which ones finished, and train the router on that. Jev, a third-party router, is kept as the comparison.
- **Evidence before rollout.** The replay report shows cost per completed task for each strategy (always Opus, always Sonnet, a simple rule, Jev, our router) on held-out tasks. See [eval/eval.md](eval/eval.md).
- **Signals after rollout.** Per model: how often people ask again, and whether the session's last test run passed. A blind judge also checks a sample of plain-text answers.
- **Private by default.** Only metadata is stored, never prompts or answers. With our own router, the prompt never leaves the gateway.

## How routing works

The model you pick is a ceiling. A router rates each new conversation, and the gateway answers from that rung:

| Rung | Claude |
| --- | --- |
| Trivial | Haiku 5.5, medium effort |
| Routine | Haiku 5.5, high effort |
| Involved | Sonnet 5.5 |
| Expert | Opus 5.5 |

There are two routers, chosen with `ROUTER`:

- **`own`**: a classifier trained by `backend/train_router.py` on which tasks Sonnet finished in our replays. It picks Sonnet when it's at least 90% sure Sonnet is enough, and Opus otherwise.
- **`jev`**: [Jev](https://docs.digitalocean.com/products/inference/how-to/use-system-one-api/index.html.md), hosted on DigitalOcean, answers three questions about the prompt and can pick any rung.

A conversation stays on one rung. If you ask the same thing again, it quietly moves up one. If the router fails, the request stays on the model you picked. When quality checks find cheaper answers slipping, the bar rises automatically for that task type or team, whichever router is on.

## Quickstart

### 1. Check prerequisites

- Python 3.12 or later, and Node 20.19 or later
- An [Anthropic API key](https://console.anthropic.com/)
- For `ROUTER=jev`: a [DigitalOcean inference key](https://docs.digitalocean.com/products/inference/how-to/use-system-one-api/index.html.md). For `ROUTER=own`: a trained router file (step 3)

### 2. Configure the backend

```sh
git clone https://github.com/changcalvin/elastic-machines.git
cd elastic-machines/backend
cp .env.example .env
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Open `backend/.env` and fill it in:

| Variable | Required | What it's for |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | Yes | Claude models, and the judge used for quality checks |
| `ROUTER` | No | `own` or `jev`. Default `jev` |
| `ROUTER_MODEL` | For `own` | The file `train_router.py` wrote. Default `router.joblib` |
| `MODEL_ACCESS_KEY` | For `jev` | Jev's key. Without it every request stays on the model you picked |
| `GATEWAY_KEYS` | Yes | Keys your users and tools present, as `key:team` pairs. The chat uses the first |
| `ADMIN_TOKEN` | Yes | Unlocks the `/admin` endpoints |
| `SHADOW_RATE` | No | Share of cheaper answers to quality-check. Default `0.03`, and `0` turns checks off |
| `SHADOW_DAILY_BUDGET_USD` | No | Daily spend cap for quality checks. Default `25` |

### 3. Train the router (for `ROUTER=own`)

```sh
.venv/bin/python train_router.py ../eval/labels.csv --out router.joblib
```

`labels.csv` comes from the eval: one row per task, with the `prompt`, whether Sonnet finished it (`sonnet_enough`, 1 or 0), and its `split`. Only `train` rows are used. It prints a cross-validated AUC so you can see whether it learned anything.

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

### 6. Start the chat (optional)

```sh
cd elastic-machines/frontend
npm install
npm run dev
```

Open http://localhost:5173. Pick a model, chat, then open **Analytics** to see what each message cost against the model you picked. There's no sign-in: the dev server attaches the first key from `GATEWAY_KEYS` to each request.

## API

| Endpoint | Purpose |
| --- | --- |
| `POST /v1/messages` | The Claude Messages API, routed |
| `GET /v1/models` | The models you can pick: Opus 5.5 and Sonnet 5.5 |
| `POST /v1/messages/count_tokens` | Claude token counting, passed through |
| `GET /usage/{session}` | One chat's requests and costs, for the calling key's team |
| `GET /admin/summary` | Spend and savings per team, plus `signals`: per starting model, conversations, re-asks, and last test runs passed or failed. Needs `ADMIN_TOKEN` |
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
  tests/
eval/               the replay eval: tasks, runs, results, scoring (see eval/eval.md)
frontend/           the chat and analytics pages
docs/               architecture and course notes
```

## Status

The gateway, both routers and the signals work end to end against fake Claude and Jev APIs, and all tests pass. It hasn't run against the live APIs yet. The router has no real training data until the eval's first runs, and the eval itself hasn't started, so there are no measured results. Prices in `backend/gateway/pricing.py` are list prices from November 2026.

[docs/architecture.md](docs/architecture.md) covers the design. [proposal.md](proposal.md) is the approved proposal, and [eval/eval.md](eval/eval.md) is the evaluation plan.

## License

[MIT](LICENSE)
