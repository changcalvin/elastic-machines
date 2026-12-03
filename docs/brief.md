# Elastic Machines: product brief

*Calvin, Beier and Tia · AI Engineering Apps · December 2026*

## The problem, and who has it

A company with 300 engineers, 180 of them on Claude Code, spends about **$36,000 a month** on it at Anthropic's enterprise average of $150–250 per developer. Most of that goes to Opus. That isn't because most tasks need Opus: a failed task costs an engineer's time, so the safe default wins.

The budget owner can see what Claude Code costs. They can't see whether a cheaper model would have finished the same work.

**Who buys:**
- **The buyer:** the Head of Developer Productivity, or the VP of Engineering, at a company with **about 150–2,000 engineers**.
- **How they're billed:** per token, through the Claude API, Bedrock, Vertex or a usage-based Enterprise plan. Team-plan seats are a flat price, so routing can't lower their bill, and they aren't customers.
- **Why not smaller companies:** a company under about 150 engineers rarely has enough Claude Code users to cover what an account costs us to serve.

**Hypothesis:** budget owners let a router change Claude Code's model only with evidence from their own code, and they'll pay for that evidence.
- **Untested:** we didn't interview buyers.
- **Closest public sign:** Anthropic launched spend-and-ROI reports for Enterprise in October 2026, because customers asked for proof of return.

## What we built

**The gateway.** A drop-in replacement for the Claude API that sits between Claude Code and Claude. Pointing Claude Code at it takes one environment variable.
- **One model per session:** for each new coding session, a router predicts whether a cheaper model will finish it, and the gateway answers with that model for the whole session.
- **Never more expensive:** the requested model is a ceiling.
- **Fails safe:** when the router fails or a cheaper model refuses a request, the gateway uses the requested model.

**The replay** (before rollout). We replay a team's tasks on each Claude model and record which ones the tests pass. That gives cost per finished task for every strategy: always Opus, always Sonnet, a prompt-length rule, Jev (a third-party router), and our own router, trained on those same replays.

**Signals after rollout.** Per starting model: how often people ask again, whether each session's last test run passed, and the verdicts of a blind judge on a sample of answers, along with how much traffic that judge can actually see.

**The dashboard.** One page for the budget owner: the replay report, live savings per team, and the quality signals. Everything runs in Docker with one command, and without API keys it shows labeled simulated traffic.

## How it works

```mermaid
flowchart TB
  CC["Claude Code"] -->|Claude Messages API| R
  subgraph GW["Elastic Machines gateway"]
    R["Router: our classifier, or Jev"] --> P["Policy: ceiling, round-up,<br/>one model per conversation"]
    P --> RL["Relay, falling back to<br/>the requested model"]
    RL -. "sampled answers" .-> J["Blind judge and CUSUM tuner"]
    J -. "stricter or looser" .-> P
    RL --> DB[("Metadata log")]
  end
  RL -->|chosen model| API["Claude API: Haiku, Sonnet, Opus"]
  E["Replay eval: tasks × models"] -->|training labels| R
  E -->|report.json| D["Buyer dashboard"]
  DB --> D
```

**A request, step by step:**
1. **A new session asks the router.** Our router, TF-IDF and logistic regression, picks Sonnet when it's at least 90% sure Sonnet will finish, and Opus otherwise. Jev answers three questions (complexity, task type, stakes) and can pick any of four rungs. Before either sees the prompt, the context Claude Code injects is stripped.
2. **The session keeps that model.** That preserves the prompt cache and Claude's thinking blocks. An exact re-ask moves it up one rung.
3. **The gateway relays the answer** with the requested model's name on it. It logs only metadata: tokens, cost, route, coverage, and the last test run as `passed` or `failed`.
4. **A sample of cheaper text answers is re-asked** on the requested model and judged blind. Misses tighten routing for that task type or team. Long clean runs loosen it.

## Evidence so far

**Live check.** With Opus requested, Claude Code fixed a failing test through the gateway:

| Router | Sent the session to | Test | Cost | Same session on Opus |
| --- | --- | --- | --- | --- |
| Jev | Sonnet | Passed | $0.044 | $0.088 |
| Our router | Sonnet | Passed | $0.022 | $0.044 |

One task shows the path works end to end, not that routing saves money.

**The eval.** 52 held-out tasks from SWE-bench Verified. Claude Code ran each one once on Haiku, Sonnet and Opus, in the benchmark's Docker images, and the benchmark's hidden tests graded the result. Strategies are scored by lookup. Their operating points were set on 46 separate training tasks before any test run, and the decision rules were committed before scoring.

| Strategy | Finished | Cost per finished task | Vs always Opus |
| --- | --- | --- | --- |
| Always Opus | 47 of 52 | $0.144 | – |
| Always Sonnet | 41 of 52 | $0.080 | 45% less |
| Always Haiku | 41 of 52 | $0.010 | 93% less |
| Prompt-length rule | 43 of 52 | $0.094 | 35% less |
| Jev | 47 of 52 | $0.139 | 3% less |
| Our router | 46 of 52 | $0.138 | 4% less |
| Sonnet, then Opus if the tests fail (upper bound: reads the hidden tests) | 48 of 52 | $0.101 | 29% less |

Intervals, tasks lost and won, and the tests behind each claim are in [eval/report.md](../eval/report.md).
- **Cheaper models finish most tasks, not all.** Sonnet and Haiku each lost 7 tasks Opus finished and won 1, so they finish clearly fewer. Haiku does it at a fourteenth of the cost per finished task.
- **Neither router can tell which tasks those are.** On the held-out tasks our router's AUC is 0.51, where 0.5 is guessing. Before the eval, on SWE-bench's difficulty ratings, words scored 0.56 and prompt length alone 0.61. To stay within 5 points of Opus, both routers kept 44–46 of the 52 tasks on Opus and saved 3–4%.
- **The committed rules:** our router ships as the default, since Jev isn't clearly better, and always-Sonnet doesn't take the headline, since it finishes clearly fewer tasks.
- **What that makes the product:** the replay report. It shows a buyer the trade on their own code, for example 93% off for 6 fewer finished tasks in 52, and checking the work beats predicting it.
- **Noise:** 16 task–model pairs ran twice, and none flipped between pass and fail.
- **Live:** 5 held-out tasks ran through the gateway with our router and Opus requested. It chose the same model as the lookup on all 5 (3 Opus, 2 Sonnet), and each outcome matched.
- **Cost:** the whole eval, failures and debugging included, cost $17.29, against the $92 budgeted.

## Business

**Price: 20% of verified net savings.**

| Example account | Value | Basis |
| --- | --- | --- |
| Claude Code spend | $36,000 a month | 180 users at $200 a month |
| Customer saves | $4,500 a month | Assumes 50% of spend in scope and a 25% net saving. In the eval the routers saved 3–4%, so 25% needs a cheaper default the buyer accepts (Sonnet saved 45%) or checking the work (29% at best) |
| Our fee | $900 a month | 20% of the saving |
| Cost to serve | $470 a month | 20 hours of onboarding a year and 3 hours of support a month, at $100 an hour |

**Break-even.** An account breaks even at about $19,000 a month of Claude Code spend: about 95 users, or about 160 engineers.

**Market size, US, rough.**
- **Target:** about 1,100 companies have 150–2,000 engineers. About 430 of them use Claude Code and pay per token, and about 410 clear break-even.
- **Ceiling:** about $6.4M a year if we won every one, or $4.1M after serving costs, with a range of $2.2–14.9M.
- **Why not the original 50–300 band:** it yields only 210 accounts and $0.4M after serving costs. That's why we moved up.

**Why us:**

| Alternative | What it leaves out |
| --- | --- |
| Bedrock Intelligent Prompt Routing | Predicts quality from the prompt alone, and runs on Bedrock only |
| OpenRouter Auto Code | Uses OpenRouter's own coding policy, with no measurement on your code |
| Not Diamond custom router | You build and score the training data yourself |
| Anthropic's Enterprise reports | Shows what Claude Code cost and did, not whether a cheaper model would have finished the same task |

Our edge is measured evidence on the customer's own code, before and after rollout, with the requested model as a hard ceiling.

## Design decisions and rejected alternatives

| We chose | Over | Because |
| --- | --- | --- |
| Our own router, with Jev as the comparison | Jev as the core | No third-party dependency, the prompt stays private, it's free per request, and it's trained on the customer's replays |
| Run each task once per model, score strategies offline | Separate routed runs | About $92 against about $340 on a $100 budget, and every baseline is free |
| Tests as the main quality signal | An LLM judge alone | The judge can't see tool calls, which were 4 of 6 cheaper requests in the live check |
| Route once per conversation | Route every request | Keeps the cache and thinking blocks, and the user sees one consistent model |
| Claude only | Also GPT and Gemini | They can't serve Claude Code's tool use |

The full list, including Python over Rust, with model choices and prompt strategy, is in the [technical appendix](appendix.md).

## What measurement changed

1. **The eval's cost.** As proposed, about $340 against $100. We moved to running each task once per model.
2. **The market size.** It moved the customer up to 150–2,000 engineers.
3. **The router's signal.** A weak AUC on stand-in labels moved the product's weight from the router to the replay report. On real labels it was 0.51, and both routers stayed on Opus.
4. **Running the product.** Live runs moved Jev's stakes bump from 0.3 to 0.5, after it sent every coding session to Opus. They also found two signal bugs, and simulated load found a 7-second dashboard query. All three are fixed, each with a test that fails on the old code.

## Limits

- **Untested assumptions:** the buyer hypothesis, and the share of companies that pay per token.
- **No router signal:** on held-out tasks the issue text didn't predict which ones a cheaper model fails.
- **One benchmark:** all 98 eval tasks are Python repositories from SWE-bench Verified, not a customer's code, and each task ran once per model.
- **Estimated production savings:** they assume a cheaper model uses the same tokens as the requested one. The eval measured it on benchmark tasks: Haiku took a median of 9 turns to Opus's 6.
- **Partial quality coverage:** the judge sees only text answers, and the test-run signal sees only pytest, jest, vitest and cargo runs. The dashboard shows both shares.
- **No dashboard sign-in:** it's bound to localhost.
