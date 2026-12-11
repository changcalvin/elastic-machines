# Project Proposal: Elastic Machines
> team elastic machines · revised after instructor feedback

> **Approved on November 30, 2026, and kept as approved.** The customer, economics and market size in sections 1 and 3 were updated afterwards. Other changes since approval:
> - We built our own router, with Jev as the comparison.
> - The eval runs each task once per model instead of three runs per arm ([eval/eval.md](eval/eval.md)).
> - The gateway is Claude only.
> - We didn't interview buyers.
>
> The current picture is in [deliverables/brief.md](deliverables/brief.md).

**Summary.** For engineering teams that pay for Claude Code by the token, Elastic Machines sends each coding session to the cheapest Claude model that can finish it. It proves the saving with cost per completed task, measured against the team's own tests.

**What's built.** The gateway from our first proposal is unchanged:
- It's a drop-in Claude Messages API endpoint.
- A router (Jev) picks one of four Claude tiers for each conversation: Haiku 5.5 at medium effort, Haiku 5.5 at high effort, Sonnet 5.5 or Opus 5.5. It never goes above the model the user requested.
- A blind judge checks a sample of answers, and routing tightens when quality slips.

## 1. Customer and workload

**Who owns the budget.** The Head of Developer Productivity, or the VP of Engineering, at a company with about 150–2,000 engineers that uses Claude Code daily and pays for it per token. Anthropic's enterprise average is $150–250 per developer per month ([costs](https://code.claude.com/docs/en/costs)). A 300-engineer company with 180 engineers on Claude Code therefore spends $27,000–45,000 a month.

We started at 50–300 engineers and moved up after sizing the market (section 3). Below about 150 engineers, most companies don't have enough Claude Code users to cover what an account costs us to serve.

**How they choose models today.** The org sets one default in Claude Code's managed settings, and developers switch with `/model` ([docs](https://code.claude.com/docs/en/model-config)). We assume many default to Opus to avoid failed tasks. This is an assumption: we didn't interview buyers (see section 2).

**Does lower usage lower the bill?** Yes. Claude Code connects to our gateway ([docs](https://code.claude.com/docs/en/llm-gateway)), and the gateway calls Claude with an API key. Routed traffic is therefore billed per token, through the Console, Bedrock or Vertex. Enterprise plans are now billed for usage at API rates as well ([billing](https://support.claude.com/en/articles/11526368-usage-based-enterprise-plans)).

Two kinds of company are excluded, because routing can't lower their bill:
- **Unused committed spend:** their invoice won't change until usage passes the commitment.
- **Team-plan seats:** these include usage at a flat price ([Team plan](https://claude.com/resources/articles/claude-team-updates)).

We screen both out.

**Workload.** Claude Code sessions on three tasks, each graded by running tests:

| Task | Done when |
| --- | --- |
| Fix a bug that has a failing test | That test and the rest of the suite pass |
| Write tests for existing code | The new tests pass, and fail on a planted bug |
| Small refactor | The suite, linter and type checks pass |

**Out of scope:**
- open-ended features
- design work
- long unattended runs
- repositories without tests
- GPT and Gemini routing, which refuses tool use and so can't serve Claude Code

## 2. Why they would choose us

| Alternative | What it leaves out for this buyer |
| --- | --- |
| [Bedrock Intelligent Prompt Routing](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-routing.html) | Predicts quality from the prompt alone, and AWS advises testing on your own tasks. Bedrock only |
| [OpenRouter Auto Code](https://openrouter.ai/docs/guides/routing/routers/auto-code) | Routes using OpenRouter's own coding policy, with no measurement on your code |
| [Not Diamond custom router](https://docs.notdiamond.ai/docs/router-training-quickstart) | You have to build and score its training data yourself |

**Our advantage: evidence and control on the customer's own code.** Budget owners can see what Claude Code costs. They can't see whether a cheaper model would have finished the same task. We provide:
- **Before rollout:** cost per completed task on tasks replayed from their repository, with confidence intervals.
- **After rollout:** per-team spend, savings and quality, with the share of traffic the checks cover.
- **Control:** the requested model is a hard ceiling, and routing tightens automatically per team when quality slips.

**Hypothesis:** budget owners will let a router change Claude Code's models only with this evidence, and will pay for it.

**How we test it:** we don't, within the course. We chose not to interview buyers, so this stays an assumption, and the product is built and priced on it.

**The closest public evidence:**
- **Demand for proof of return.** Anthropic made spend and ROI reports generally available for Claude Enterprise in October 2026, framed as a response to customers asking for proof of return ([TechCrunch](https://techcrunch.com/2026/10/28/anthropic-just-launched-tools-to-show-companies-what-their-ai-spending-is-buying/)).
- **Adoption.** 87% of organizations that pay for a coding agent use Claude Code ([Ramp](https://ramp.com/vendors/claude-code)).

Neither shows that a budget owner would pay a third party for replay evidence.

**What would prove it wrong:** a budget owner who would switch the default to Sonnet without any evidence, or who would accept Anthropic's own reports as enough. If always-Sonnet gets most of the savings in our eval, that buyer has no reason to pay us.

## 3. Outcome and economics

**Eval.**
- **Tasks:** about 50 from SWE-bench Verified and about 20 from our own repositories. For our own tasks we take past bug fixes and revert them, keeping their tests.
- **Runs:** each task runs 3 times on Opus with routing off and 3 times routed.
- **We report:**
  - cost per successful task: all spend, including failed runs, divided by tasks passed
  - completion rate, with a 95% interval
  - elapsed time per task

**Net savings** = Opus cost − (routed cost + router + judge + retries + cache rewrites after escalation). It's calculated from actual input, output, cache-read and cache-write tokens.

**What the work would have cost on the requested model.**
- **In the eval:** we measure it, by running each task on Opus.
- **In production:** the gateway prices the cheaper model's actual tokens at Opus rates. That assumes Opus would have used the same tokens and turns, so it overstates savings if cheaper models take more turns. We correct it with the token ratio measured in the eval and label it an estimate.

**Price:** 20% of verified net savings.

| Input | Value | Basis |
| --- | --- | --- |
| Claude Code spend | $36,000 a month | 180 Claude Code users × $200 (a 300-engineer company), within Anthropic's range |
| Share of spend in scope | 50% | Assumption |
| Net savings rate | 25% | Assumption; the eval measures it |
| Customer saves | $4,500 a month | Calculated |
| Our fee | $900 a month | Calculated |

**Is the account worth serving?** We assume 20 hours of onboarding, spread over a year, and 3 hours of support a month, at $100 an hour. That costs about $470 a month per account. An account breaks even at about $19,000 a month of Claude Code spend. That's about 95 Claude Code users, or roughly 160 engineers at the 60% of engineers who use it. That's why the customer starts at about 150 engineers.

**How many accounts clear it?**
- **Target market:** in the US, about 1,100 companies have 150–2,000 engineers. About 430 of them use Claude Code and pay per token.
- **Clear break-even:** about 410, worth about $6.4M a year at full capture, or $4.1M after serving costs (range $2.2–14.9M).
- **Original 50–300 band:** about 210 accounts and $1.6M a year, only $0.4M after serving costs. That's why we moved up.

Current numbers: the Business section of [deliverables/brief.md](deliverables/brief.md#business).

## 4. Failure modes we will test

1. **Easy start, hard later.** A conversation keeps its first tier unless the user repeats a prompt exactly within 30 minutes, or a cheaper model rejects the request.
   - **Test:** 20–30 sessions that start trivial and turn hard.
   - **Measured:** how often escalation fires, and completion rate compared with Opus.
   - **If escalation misses the change,** we test re-rating each new user turn, moving up only.
2. **Unmeasured traffic.** Quality checks skip tool-call turns, refusals and prompts over 50,000 tokens, which we expect to be most Claude Code traffic. We log each skip reason and report the unchecked share of requests and of spend. The quality claim covers the checked share only, and tests cover the rest.
3. **Judge disagreement.** The judge compares two independent Opus answers to about 200 prompts. The rate at which it calls one of them worse must sit well below 2%, the rate at which the gateway tightens routing. If it doesn't, we raise that rate before trusting automatic tightening.
4. **Judge against people.** Two teammates label about 100 verdicts blind, and we report how often the judge agrees with them.
5. **Threshold and uncertainty.** Routing passes if the lower bound of the paired 95% interval puts its completion rate no more than 5 points below Opus's. With about 70 tasks, a single completion rate is uncertain by about ±10 points; comparing the same tasks on both setups narrows this. If the interval is wider than the margin, we report the result as inconclusive, not as a pass.
