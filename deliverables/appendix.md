# Technical appendix

This appendix covers the model choices, data sources, prompt strategy and engineering decisions behind Elastic Machines. The eval design is in [eval/eval.md](../eval/eval.md), and its results from December 3, 2026 are in [eval/report.md](../eval/report.md).

## Model choices

**Claude first, four rungs.** Claude Code needs Claude's API for tool use, so the gateway routes among Claude models. We removed early GPT and Gemini support because it couldn't serve that workload. Adding a provider means replaying its models and retraining the router.

| Rung | Model | Effort | $ per million tokens: input / output / cache read |
| --- | --- | --- | --- |
| Trivial | Haiku 5.5 | medium | 0.10 / 0.50 / 0.01 |
| Routine | Haiku 5.5 | high | 0.10 / 0.50 / 0.01 |
| Involved | Sonnet 5.5 | as sent | 2.00 / 10.00 / 0.10 |
| Expert | Opus 5.5 | as sent | 4.00 / 20.00 / 0.20 |

- **The two Haiku rungs differ only in effort,** so the four rungs match Jev's four complexity levels.
- **Sonnet costs half of Opus for every token type.** The live check matched: $0.044 on Sonnet against $0.088 on Opus.
- **The requested model is a ceiling,** so routing never makes a request cost more.

**Two routers.**

| | Jev | Our router |
| --- | --- | --- |
| What it is | TypeSafe AI's routing model (`jev-1.13.0`) | TF-IDF and logistic regression on the first prompt |
| Picks | Any of the four rungs | Sonnet or Opus |
| Latency | 61–116 ms | Under 1 ms |
| Cost per decision | About $0.00002 | Nothing |
| Prompt leaves the gateway | Yes, to TypeSafe | No |

We built our own router so the core of the product wouldn't be a third-party API, and kept Jev as the comparison. The eval's committed rule made ours the default because Jev wasn't clearly better: it finished 47 tasks to our 46 (exact McNemar p = 1.0).

We chose TF-IDF over embeddings for three reasons. Every feature set we tried scored about the same on 500 SWE-bench tasks. TF-IDF needs no PyTorch. And it runs in under a millisecond. With an AUC of 0.51 on held-out tasks, a better model of the same prompt text is unlikely to help.

**The judge.** Opus 5.5 compares the routed answer with the requested model's answer, labeled A and B at random. Swapping the judge model is one line (`JUDGE_MODEL` in `judge.py`).

**The agent.** We don't change Claude Code's prompts or tools. The gateway forwards each request byte for byte, changing only the model and, on the Haiku rungs, the effort setting.

## Data sources

| Data | Used for |
| --- | --- |
| [SWE-bench Verified](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified) | Eval tasks with hidden tests, and 500 stand-in router labels |
| Live gateway runs | Checking the real path and finding bugs (metadata only) |
| BLS, Axtell (2001), JetBrains 2026, Stack Overflow 2026, Ramp, Anthropic billing docs | The rough US market size |
| Anthropic list prices, November 2026 | All costs and savings (`backend/gateway/pricing.py`) |

**Stand-in labels.** Before the eval, a SWE-bench task counted as "Sonnet is enough" if annotators rated the fix as under an hour of work, which covered 455 of 500 tasks. Eval tasks are excluded from this set, so nothing leaks between training and testing.

**Privacy.** Production stores only metadata: models, routes, token counts, costs, verdicts and the test result as `passed` or `failed`. It never stores prompts or answers, and a test scans every table to confirm that.

## Context and prompt strategy

- **What the router reads** is the prompt that starts a session. It first strips the `<system-reminder>` blocks Claude Code adds (CLAUDE.md and similar), or every first prompt would look alike. It reads the last *user* message, because Claude Code adds a system message after tool results. Tool-loop turns never trigger routing.
- **What Jev sees** is the first 2,000 characters of the system prompt, the request, the turn count and the tool count. Prompts over 20,000 characters skip Jev and keep the requested model.
- **Jev's round-up rule** lives in `policy.py`. It picks the lowest rung Jev is 90% sure is enough. Code never goes below the second Haiku rung. A stakes score of 0.5 or more adds a rung. We started at 0.3, but that sent every live session to Opus.
- **One model per session.** Prompt caches and thinking blocks belong to one model, and users see one consistent assistant. Only an exact re-ask within 30 minutes, or a cheaper model rejecting a request, moves a session up one rung.
- **The judge's prompt** gets the conversation as text, capped at 12,000 characters, plus the two answers. It's told that small differences in style count as the same. Nothing it sees is stored.

## Engineering decisions

| Decision | Over | Why |
| --- | --- | --- |
| Python gateway | Rust | It adds under 1 ms per request, far less than the model call. The eval and the gateway share `policy.py` and `pricing.py` |
| Requested model as a ceiling | Moving up when unsure | The budget owner stays in control, and a request never costs more |
| Fall back to the requested model | Refusing the request | A router outage loses savings, never availability |
| Run each task once per model and score offline | Separate routed runs | About $92 planned instead of $340, and every baseline is free |
| Tests as the main quality signal | The judge alone | The judge can't see tool calls, and the session's last test run covers them |
| CUSUM to tighten and loosen routing | Re-checking a confidence interval | It stays reliable under continuous monitoring. About 4 misses tighten routing, and about 400 clean checks loosen it |
| Store metadata only | Logging prompts | Customer code stays private |
| SQLite | Postgres | One gateway process, and writes take under a millisecond |
| Admin token held by the dashboard's server | Held in the browser | No secret in the browser, but there's no sign-in, so it only listens on localhost |

## Measurements that changed decisions

1. **The eval's cost.** The proposed design would have cost about $340 on a $100 budget, so we ran each task once per model and scored offline. We spent $17.29.
2. **The market size.** Break-even needs about 160 engineers, so the customer moved from 50–300 engineers to 150–2,000. That doubled the number of accounts and gave ten times the margin.
3. **The router's signal.** The issue text predicted SWE-bench's difficulty ratings only weakly (AUC 0.56). It didn't predict which held-out tasks a cheaper model would fail at all (AUC 0.51). So the product's weight moved to the replay report, and the next step is checking the work instead of predicting it.
4. **Running the product.**
   - Live runs moved Jev's stakes threshold from 0.3 to 0.5.
   - Live runs also found two signal bugs.
   - A load of 9,000 simulated sessions found a 7-second dashboard query, now 0.024 s.

   Each fix has a test that fails on the old code.

## Known failure modes

- **Difficulty is hard to see.** The prompt didn't predict which tasks Sonnet would fail, so a router that protects Opus's completion rate stays on Opus.
- **One benchmark, one run each.** Every task is a Python repository from SWE-bench Verified. The 16 tasks we ran twice didn't flip, which limits run-to-run noise but doesn't rule it out.
- **An easy start can turn hard.** A session keeps its first rung unless a re-ask or a rejection moves it up.
- **Some traffic is unmeasured.** The judge sees only text answers, and the test signal covers only pytest, jest, vitest and cargo runs. The dashboard shows both coverage shares.
- **Production savings are estimates.** If cheaper models take more turns, the estimate overstates the saving. The eval measures the true difference.
- **Jev sends prompt text to a third party.** Our own router doesn't.
- **Haiku rejecting a tool** sends the session back to the requested model for good.
