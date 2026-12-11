# Elastic Machines: product brief

*Calvin Chang, Tia He and Beier Luo · AI Engineering Apps · December 2026*

## The problem

A company with 300 engineers, 180 of them on Claude Code, spends about **$36,000 a month** on it, mostly on Opus. Most tasks don't need Opus, but a failed task costs an engineer's time, so the safe default wins. The budget owner can see the bill, but not whether a cheaper model would have finished the same work.

**The customer** is the Head of Developer Productivity or VP of Engineering at a company of **150–2,000 engineers** that pays per token (Claude API, Bedrock, Vertex or a usage-based Enterprise plan). Smaller companies rarely spend enough to cover what an account costs us to serve.

**Our hypothesis** is that budget owners will let a router change the model only with evidence from their own code, and will pay for that evidence. We didn't interview buyers to test it. The closest public sign is that Anthropic added spend-and-ROI reports to Enterprise in October 2026 because customers asked for proof of return.

## What we built

Elastic Machines sends each coding session to the cheapest model that can finish it. We built and measured it on Claude first, and other providers come next.

- **The gateway** is a drop-in replacement for the Claude API. Claude Code points at it by changing one environment variable. A router picks one model per session, never above the one requested, and the gateway falls back to the requested model whenever something fails.
- **The replay** runs before rollout. We replay a team's tasks on each model and record which ones pass their tests, which gives the cost per finished task for every strategy.
- **Quality signals** run after rollout: re-asks, each session's last test run, and a blind judge on a sample of answers.
- **The dashboard** shows the replay report, live savings per team and the quality signals on one page. It all runs in Docker with one command.

## How it works

```mermaid
flowchart TB
  CC["Claude Code"] -->|Claude Messages API| R
  subgraph GW["Elastic Machines gateway"]
    R["Router: our classifier, or Jev"] --> P["Policy: ceiling, round-up,<br/>one model per session"]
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

1. **A new session asks the router.** Our router, TF-IDF with logistic regression, picks Sonnet when it's at least 94% sure Sonnet will finish, and Opus otherwise.
2. **The session keeps that model,** which preserves the prompt cache. An exact re-ask moves it up one rung.
3. **The gateway relays the answer** and logs only metadata: tokens, cost, route and the last test result.
4. **A sample of cheaper answers is judged blind** against the requested model's answers. Misses tighten routing, and long clean runs loosen it.

## Evidence: the eval

We used 52 held-out tasks from SWE-bench Verified. Claude Code ran each one once on Haiku, Sonnet and Opus, and the benchmark's hidden tests graded the result. Thresholds were set on 46 separate tasks, and the decision rules were committed before scoring. The full results are in [eval/report.md](../eval/report.md).

| Strategy | Finished | Per finished task | Vs Opus |
| --- | --- | --- | --- |
| Always Opus | 47 of 52 | $0.144 | – |
| Always Sonnet | 41 of 52 | $0.080 | 45% less |
| Always Haiku | 41 of 52 | $0.010 | 93% less |
| Prompt-length rule | 43 of 52 | $0.094 | 35% less |
| Jev | 47 of 52 | $0.139 | 3% less |
| Our router | 46 of 52 | $0.138 | 4% less |
| Sonnet, then Opus if tests fail (upper bound) | 48 of 52 | $0.101 | 29% less |

- **Cheaper models finish most tasks, not all.** Sonnet and Haiku each finish 6 fewer than Opus.
- **The prompt can't tell which ones.** Our router's AUC on held-out tasks is 0.51, where 0.5 is guessing. Both routers played safe: they kept 44–46 tasks on Opus and saved 3–4%.
- **So the product is the replay report.** It shows a buyer the trade-off on their own code, such as 93% cheaper for 6 fewer finished tasks.
- **The checks held.** Sixteen tasks re-run on the same model all got the same pass or fail result. Five tasks run live through the gateway got the same routing and result as the eval predicted. The whole eval cost $17.29.

## Business

**Price: 20% of verified net savings.** Take an account spending $36,000 a month. If half that spend is in scope and the net saving is 25%, the customer saves $4,500 a month. Our fee is $900, and the account costs us about $470 to serve. The routers in the eval saved only 3–4%, so a 25% saving depends on the buyer accepting a cheaper default or on checking the work.

**Market (US, rough).** About 1,100 companies have 150–2,000 engineers. About 410 of them use Claude Code, pay per token, and are big enough to break even (about 160 engineers). If we won every one, that's about $6.4M a year, or $4.1M after serving costs.

**Why us:** evidence on the customer's own code, with the requested model as a hard ceiling.
- **Bedrock's prompt routing and OpenRouter's Auto Code** predict from the prompt, with no measurement on your code.
- **Not Diamond** leaves building and scoring the training data to you.
- **Anthropic's Enterprise reports** show what Claude Code cost, not whether a cheaper model would have done the job.

## Design decisions

| We chose | Over | Because |
| --- | --- | --- |
| Our own router | A hosted router (Jev) | Prompts stay private, there's no per-request fee, and it learns from the customer's replays |
| Tests as the main quality signal | An LLM judge alone | A judge can't see tool calls, which were 4 of 6 cheaper requests in live runs |
| One model per session | Switching every request | Keeps the prompt cache warm, and users see one consistent model |
| Claude first | Every provider at once | Claude Code needs Claude's API for tool use. Adding a provider means replaying its models and retraining |

Model choices, prompt strategy and more decisions are in the [technical appendix](appendix.md).

## What measurement changed

- **The eval design.** As proposed, the eval would have cost about $340 on a $100 budget. Instead, each task ran once per model and every strategy was scored offline, for $17.29 in total.
- **The customer.** The original band of 50–300 engineers gave only 210 viable accounts, so we moved up to 150–2,000.
- **The product's focus.** The router found no signal in the prompt (AUC 0.51), so the weight moved from the router to the replay report.

## Limits

- **The buyer hypothesis is untested.**
- **One benchmark:** 98 Python tasks, each run once per model.
- **Production savings are estimates.** They assume a cheaper model uses as many tokens as the requested one, but Haiku took a median of 9 turns to Opus's 6.
- **Quality coverage is partial.** The judge sees only text answers, and the test signal sees only pytest, jest, vitest and cargo runs.
- **The dashboard has no sign-in,** so it only listens on localhost.
