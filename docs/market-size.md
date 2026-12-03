# Market size (rough, US)

The instructor asked: how many companies with 50–300 engineers use Claude Code daily, and how many of them clear our break-even at about 95 engineers? The numbers come from [`market_size.py`](market_size.py). To change an assumption, edit that file and rerun `python3 docs/market_size.py`.

## Answer

| Companies with 50–300 engineers | Count |
| --- | --- |
| In the US | about 2,900 |
| That use Claude Code and pay per token, so routing can lower their bill | about 1,200 |
| Clear break-even, as the question is asked (95 or more engineers) | about 500, worth about $4.8M a year if we won every one |
| **Clear break-even with 95 or more engineers *using Claude Code*** | **about 210** (range 60–520), worth **about $1.6M a year**, or $0.4M after serving costs |

**The fourth row is the honest one.** Break-even is $19,000 a month of Claude Code spend, and the $200 per month behind it is per Claude Code user, not per engineer. At about 60% of engineers using it, a company needs about 160 engineers to reach 95 users. Only about 18% of the band is that large.

**Companies with 300–2,000 engineers are the better market.** There are only about 500 of them in the US, and about 200 are reachable, but every one clears break-even. Each would pay about $2,000 a month. That's about **$4.8M a year, or $3.7M after serving costs**: three times the 50–300 band's revenue and nine times its margin, from about the same number of accounts.

## What it changed

Most of the 50–300 band is below break-even. On November 30, 2026, we moved the customer to **companies with about 150–2,000 engineers that pay per token** (proposal, section 1).

| Companies with 150–2,000 engineers | Count |
| --- | --- |
| In the US | about 1,100 |
| That use Claude Code and pay per token | about 430 |
| Clear break-even | **about 410** (range 150–750), at about $1,300 a month each |

That's **about $6.4M a year** at full capture, or $4.1M after serving costs (range $2.2–14.9M). Compared with the 50–300 band, it's twice the accounts and ten times the margin. Self-serve onboarding remains the way to reach smaller teams later.

## How it's calculated

| Step | Value | Basis |
| --- | --- | --- |
| US software developers, QA analysts and testers | 1.9M | [BLS](https://www.bls.gov/ooh/computer-and-information-technology/software-developers.htm), 2025: about 1.7M developers and 0.19M QA. Cached versions of the page disagree (1.7M to 1.9M for developers), so the range uses 1.7–2.1M |
| How developers spread across company sizes | Zipf law | US firm sizes fall about tenfold per tenfold increase in size, exponent ≈ 1.06 ([Axtell 2001](https://faculty.sites.iastate.edu/tesfatsi/archive/tesfatsi/USFirmSizesAreZipfDistributed.RAxtell2001.pdf)). **Assumption:** engineering teams follow the same law. A [2018 Fed paper](https://www.federalreserve.gov/econres/feds/files/2018075pap.pdf) finds an exponent below 1, so the range uses 0.9–1.06 |
| Share of developers in companies with 50–300 engineers | 16.6% | Calculated, with an average of 108 engineers per company, which gives about 2,900 companies. Rough cross-check: 16% of [Stack Overflow's 2026 respondents](https://stackoverflow.blog/2026/10/06/the-results-of-the-2026-developer-survey-are-here/) work at companies with 100–499 employees |
| Use Claude Code | 80% | [Ramp](https://ramp.com/vendors/claude-code), Oct 2026: 87% of organizations that pay for a coding agent use Claude Code, about the same for small businesses and enterprises. [JetBrains](https://blog.jetbrains.com/research/2026/08/ai-coding-agent-adoption-2026/), 2026: 90% of professional developers use a coding agent weekly |
| Pay per token | 50% | **Assumption.** Enterprise plans are now [usage-based, at API rates](https://support.claude.com/en/articles/11526368-usage-based-enterprise-plans), and API, Bedrock and Vertex billing is per token. [Team plan](https://claude.com/resources/articles/claude-team-updates) seats include usage at a flat $100–125 for premium, so routing can't lower that bill. We found no public split for companies this size, and we didn't interview buyers, so this stays untested |
| Engineers who use Claude Code, in a company that has it | 60% | [JetBrains](https://blog.jetbrains.com/research/2026/08/ai-coding-agent-adoption-2026/): 47% of US developers use it at work. 47% ÷ 80% of companies ≈ 60% |
| Engineers needed to clear break-even | 158 | 95 users ÷ 60%. 18% of the 50–300 band is this large |
| Our fee | $5 per user per month | Proposal: $200 spend × 50% in scope × 25% net savings × our 20% |
| Cost to serve | $470 per account per month | Proposal: onboarding and support time |

## Ranges

| Scenario | US developers | Zipf exponent | Use Claude Code | Pay per token | Engineers using it | Accounts, 50–300 | ARR, 50–300 | Accounts, 300–2,000 | ARR, 300–2,000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Low | 1.7M | 1.06 | 70% | 30% | 50% | 62 | $0.4M | 87 | $1.7M |
| Base | 1.9M | 1.0 | 80% | 50% | 60% | 209 | $1.6M | 199 | $4.8M |
| High | 2.1M | 0.9 | 90% | 70% | 75% | 521 | $4.5M | 364 | $11.3M |

## Limits

- **US only.** Claude Code is used at work by 39% of developers worldwide, against 47% in the US, so other countries add to this.
- **These are ceilings, not forecasts.** ARR assumes we win every reachable account.
- **The savings figures are assumptions, and the eval didn't bear out 25% for the routers.** On 52 held-out tasks both routers saved 3–4% while matching Opus's completion. Always-Sonnet saved 45% and always-Haiku 93%, but each finished 6 fewer tasks in 52. Starting on Sonnet and retrying on Opus when the tests fail saved 29% at best. The 50% of spend in scope is still unmeasured. If always-Sonnet gets most of the savings, a customer can capture them by changing one setting, and our fee base shrinks.
- **Some figures come from secondary summaries.** The BLS developer count and the Stack Overflow 16% came through summaries. Check both against the originals before the brief.

## Competition from Anthropic itself

On [Oct 28, 2026](https://techcrunch.com/2026/10/28/anthropic-just-launched-tools-to-show-companies-what-their-ai-spending-is-buying/), Anthropic made "smart reports" generally available for Claude Enterprise. They show what work Claude did, what it cost, and where workflows fell short. Visibility into spend is no longer a gap we can claim. What they don't show is whether a cheaper model would have finished the same task on the customer's own code, which is what the replay measures. That's the line the pitch should hold.
