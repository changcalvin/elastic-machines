# Technical appendix

Model choices, data sources, context and prompt strategy, and the engineering decisions behind Elastic Machines. The design in full is in [architecture.md](architecture.md), and the evaluation in [eval/eval.md](../eval/eval.md). Eval numbers are from the run finished on December 3, 2026 ([eval/report.md](../eval/report.md)).

## Model choices

**Claude only, four rungs.** Claude Code needs Claude's tool use, so the gateway routes only among Claude models. We removed GPT and Gemini support (145 lines), because it couldn't serve the workload.

| Rung | Model | Effort | $ per million tokens: input / output / cache read |
| --- | --- | --- | --- |
| Trivial | Haiku 5.5 | medium | 0.10 / 0.50 / 0.01 |
| Routine | Haiku 5.5 | high | 0.10 / 0.50 / 0.01 |
| Involved | Sonnet 5.5 | as sent by Claude Code | 2.00 / 10.00 / 0.10 |
| Expert | Opus 5.5 | as sent by Claude Code | 4.00 / 20.00 / 0.20 |

- **The two Haiku rungs differ only in effort.** The four rungs line up with Jev's four complexity levels.
- **Sonnet costs half of Opus at every token type,** so a session moved from Opus to Sonnet costs half, if it takes the same turns. The live check matched that exactly: $0.044 on Sonnet against $0.088 on Opus.
- **The model a client asks for is a ceiling.** The gateway never routes above it, even when escalating, so routing can't make a request cost more than it would have.

**Two routers.**

| | Jev | Our router |
| --- | --- | --- |
| What it is | TypeSafe AI's routing model (`jev-1.13.0`) answering three questions | TF-IDF and logistic regression on the first prompt |
| Picks | Any of the four rungs | Sonnet or Opus |
| Latency | 61–116 ms in live runs | Under 1 ms (0.84 ms on a 3,000-word prompt) |
| Cost per decision | About $0.00002 (537 input tokens at $0.042 per million) | Nothing |
| Prompt leaves the gateway | Yes, to TypeSafe | No |

We built our own because, with Jev deciding, the core of the product was a third-party API. Jev stays as the comparison. Which one ships as the default was decided by the eval's committed rule: ours, because Jev wasn't clearly better on the 52 held-out tasks (47 finished against our 46, exact McNemar p = 1.0). Neither saved much: 3% for Jev and 4% for ours, because both kept 44–46 of the 52 tasks on Opus.

**Features for our router.** TF-IDF words, not embeddings:
- **No accuracy cost:** on 500 SWE-bench tasks, every feature set we tried scored about the same.
- **Lighter:** it adds only scikit-learn to the gateway, with no PyTorch.
- **Faster:** it runs in under a millisecond.

Embeddings were the upgrade if it lost to Jev on held-out tasks. It didn't lose, but it also found no signal: AUC 0.51 on the held-out tasks, so a better text model of the same prompt is unlikely to help much.

**The judge.** Opus 5.5 compares two answers blind. The routed answer and the requested model's answer are assigned to A and B at random, it returns structured output, and server-side refusal fallback is on.
- We picked Opus for consistency with the proposal's comparison.
- Swapping it is one line (`JUDGE_MODEL` in `judge.py`).
- It's a minor quality signal now (see below), so its noise test is optional in the eval.

**Claude Code is the agent.** We don't change its prompts or tools. The gateway forwards each request byte for byte, changing only the model and, on the Haiku rungs, the effort setting.

## Data sources

| Data | Used for | Notes |
| --- | --- | --- |
| [SWE-bench Verified](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified) | Eval tasks with hidden tests (teammates), and 500 stand-in router labels | Human difficulty ratings: 194 under 15 minutes, 261 at 15 minutes to an hour, 42 at 1–4 hours, 3 over 4 hours |
| Our own repositories | Eval tasks: reverted past bug fixes, with their tests | Chosen by the eval owners |
| Live gateway runs | Checking the real path, and finding bugs | Only metadata stored |
| BLS, Axtell (2001), JetBrains 2026, Ramp, Stack Overflow 2026, Anthropic billing docs | Market size | Sources and assumptions in [market-size.md](market-size.md) |
| Anthropic list prices, November 2026 | All costs and savings | `backend/gateway/pricing.py` |

**Stand-in labels.** A SWE-bench task counts as "Sonnet is enough" when annotators rated the fix under an hour: 455 of 500 tasks. That's close to the share we expect Sonnet to finish, but it's a proxy for the real label (did Sonnet pass), which only the eval's runs give. Every eval task is left out of the stand-in set, so nothing leaks between training and testing.

**What production stores:**
- **Stored:** metadata only: models, tiers, routes, token counts, costs, verdicts, coverage reason, and the test outcome as `passed` or `failed`.
- **Never stored:** prompts and answers. A test scans every table to confirm it.

## Context and prompt strategy

**What the router reads.** It reads the prompt that starts a conversation, minus the context Claude Code adds:
- **Injected context is stripped.** Claude Code puts CLAUDE.md and similar context into the user's message in `<system-reminder>` blocks. The gateway strips those first, or every first prompt would look alike.
- **It reads the last user message,** not simply the last message. Claude Code appends a `system` message after its tool results. A live run caught this: the test-run signal missed every passing test until it was fixed.
- **Tool-loop turns aren't prompts.** Nobody typed them, so they never trigger routing or count as re-asks.

**What Jev sees:**
- the first 2,000 characters of the system prompt
- the request
- the number of earlier turns
- the number of tools

Prompts over 20,000 characters skip Jev and keep the requested model.

**Jev's three questions and the round-up rule.** All three live in `policy.py`:
- **Complexity:** four levels, one per rung. Pick the lowest rung Jev is at least 90% sure is enough, using its cumulative probabilities.
- **Task type:** each type sets a minimum rung. Code can't go below the second Haiku rung.
- **Stakes:** a probability. At 0.5 or more it moves up one rung. It started at 0.3, but Jev scored even a one-line fix at 0.35–0.39, so every live coding session went to Opus and saved nothing.

**One model per conversation.** A conversation keeps its first rung, for three reasons:
- **Prompt caching:** caches are model-specific, so switching models mid-session pays for the whole context again.
- **Thinking blocks:** Claude's thinking blocks are tied to the model that wrote them.
- **Consistency:** the user gets one consistent assistant.

Only an exact re-ask within 30 minutes moves a conversation up, one rung, as does a cheaper model rejecting a request. Moving up rewrites the cache, and that cost is counted.

**The judge's prompt:**
- It sees the conversation as text, capped at 12,000 characters, and two answers labeled A and B.
- It's told that small differences in style count as the same.
- The prompt and answers stay in memory and are never stored.

## Engineering decisions we'd defend

| Decision | Alternative we rejected | Why |
| --- | --- | --- |
| Python gateway | Rust | Measured overhead: 0.4 ms at p50 for a later turn, 0.8 ms for a first turn. Requests then wait on Jev and Claude for far longer. The eval and the gateway share `policy.py` and `pricing.py`, so one language avoids a second copy |
| Route once per conversation | Route every request | Keeps the prompt cache and thinking blocks, and the user sees one consistent model |
| Requested model as a hard ceiling | Route up when unsure | The budget owner stays in control, and a request never costs more than it would have |
| When the router fails, use the requested model | Refuse the request | A router outage loses savings, never availability. A cheaper model rejecting a request gets the original bytes resent |
| Our own router, Jev as comparison | Jev as the core | No third-party dependency, the prompt stays private, it's free per request, and it's trained on the customer's own replays |
| Run each task once per model, score strategies offline | Separate routed runs | Fits the $100 budget: about $92 against about $340. Every baseline is free, and the gateway's per-conversation routing makes this valid |
| Tests as the main quality signal for coding sessions | The LLM judge alone | The judge can't see tool calls, which were 4 of 6 cheaper requests in the live check. The session's last test run covers what the judge can't |
| CUSUM to tighten and loosen routing | Re-checking a confidence interval | It stays reliable under continuous monitoring. Tightening takes about 4 misses in a row, loosening about 400 clean checks, because a false loosen costs quality |
| Store metadata only | Log prompts for debugging | Customer code stays private. Even the test outcome is stored as a single word |
| SQLite in WAL mode | Postgres | One gateway process, and writes take under a millisecond. Revisit at multiple workers |
| The dashboard's dev server holds the admin token | The browser holds it | No secret in the browser. The cost: no sign-in, so it's bound to localhost |
| Claude only | Also GPT and Gemini | They refuse tool use through the gateway, so they can't serve Claude Code |

## Measurements that changed decisions

1. **The eval's own cost.** As first proposed, it would cost about $340 against a $100 budget. That led to running each task once per model and scoring strategies offline.
2. **The market size.** Break-even needs 95 Claude Code *users*, about 160 engineers, so the customer moved from 50–300 engineers to 150–2,000. That's twice the accounts and ten times the margin.
3. **The router's features.** On SWE-bench's ratings, TF-IDF scores an AUC of 0.56 and prompt length alone 0.61. The issue text says little about difficulty. We expect our router to behave much like always-Sonnet, which makes the replay report, not the router, the core of the product.
4. **Running the product, live and under simulated load:**
   - Live Claude Code runs moved the stakes bump from 0.3 to 0.5.
   - They also exposed two bugs: the test-run signal missed Claude Code's message layout, and coverage miscounted streamed answers.
   - Running the dashboard on 9,000 simulated conversations exposed a third: a 7-second query, now 0.024 s.

   All three are fixed, each with a test that fails on the old code.
5. **The eval results.** On 52 held-out tasks Opus finished 47, Sonnet and Haiku 41 each, at 45% and 93% less per finished task. Our router (confidence 0.94, set on train) finished 46 and saved 4%; Jev finished 47 and saved 3%. Under the committed rules our router ships as the default, and always-Sonnet isn't the headline because it finishes clearly fewer tasks. Since the prompt didn't predict which tasks the cheaper models fail, the product's weight moves further to the replay report, and the next routing work is checking the work, not predicting it: starting on Sonnet and retrying on Opus when the tests fail finished 48 at 29% less, an upper bound because it reads the hidden tests.

## Known failure modes

- **Difficulty is hard to see.** On SWE-bench's ratings the issue text predicts difficulty only slightly better than chance, and on the eval's held-out tasks it didn't predict which ones Sonnet would fail at all (AUC 0.51). A router that keeps Opus's completion therefore stays on Opus.
- **One benchmark, one run each.** All eval tasks are Python repositories from SWE-bench Verified, run under x86 emulation. Each task ran once per model; 16 pairs run twice didn't flip, which bounds but doesn't rule out run-to-run noise.
- **Easy start, hard later.** A conversation keeps its first rung, and only an exact re-ask or a rejection moves it up.
- **Unmeasured traffic.**
  - The judge sees only finished text answers, and tool calls are most of Claude Code's traffic.
  - The test-run signal covers pytest, jest, vitest and cargo, and only when the agent runs the tests.
  - The dashboard shows both shares, so the gap is visible.
- **Savings in production are estimated.** The gateway prices the cheaper model's tokens at the requested model's rates. That overstates savings if cheaper models take more turns. The eval measures the true difference.
- **Jev sends prompt text to a third party.** Our own router doesn't.
- **Haiku rejecting a tool** sends the conversation back to the requested model for good, giving up its savings.
- **The dashboard has no sign-in.** It's bound to localhost.
