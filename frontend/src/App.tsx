import { useEffect, useState } from "react";

// Shapes of the gateway's /admin endpoints. Display names come from the gateway, so a new model
// never touches this page.
type Totals = {
  requests: number;
  spend_usd: number;
  baseline_usd: number;
  router_usd: number;
  checks_usd: number;
  unpriced: number;
  conversations: number;
  escalated: number;
};
type Team = Totals & { team: string };
type Signal = {
  tier: string;
  label: string;
  level: number | null; // 0 is the cheapest rung, 3 the most capable
  conversations: number;
  reasked: number;
  tests_passed: number;
  tests_failed: number;
};
type Coverage = { coverage: string; requests: number; spend_usd: number; in_tested_sessions: number };
type Summary = { total: Totals; teams: Team[]; signals: Signal[]; coverage: Coverage[] };
type Estimate = { checks: number; quality: number | null; low: number; high: number };
type Segment = Estimate & { kind: string; name: string; rung: number; default_rung: number };
// One rolling-quality point and one routing move, both from store.quality(). `check` is the check
// number a point counts back from; `position` is where on that axis a move happened.
type TrendPoint = { check: number; checks: number; worse: number; quality: number; low: number; high: number };
type Move = { position: number; segment: string; from_rung: number; to_rung: number };
type Quality = { overall: Estimate; segments: Segment[]; sample_rate: number; trend: TrendPoint[]; moves: Move[] };
// Written by the eval's score.py (eval/eval.md). Costs are null when a strategy finished nothing.
type Strategy = {
  name: string;
  completed: number;
  completion_low: number;
  completion_high: number;
  cost_per_completed_usd: number | null;
  cost_low_usd: number | null;
  cost_high_usd: number | null;
  lost_vs_opus: number;
  won_vs_opus: number;
  role?: "baseline" | "ours" | "upper_bound";
};
type Replay = { tasks: number; note?: string; strategies: Strategy[] };

const REFRESH_MS = 5_000;
const OFFLINE = "Can't reach the gateway. Start the backend and try again.";

const WHY_UNCHECKED: Record<string, string> = {
  checkable: "Checkable by the judge",
  tool_call: "Tool calls",
  long_prompt: "Prompts over 50K tokens",
  server_tools: "Server-side tools",
  refusal: "Refusals",
  unfinished: "Cut off or empty",
};

// Single requests cost fractions of a cent, so amounts under ten cents keep three significant digits.
const usd = (value: number) =>
  value.toLocaleString(
    "en-US",
    value !== 0 && Math.abs(value) < 0.1
      ? { style: "currency", currency: "USD", maximumSignificantDigits: 3 }
      : { style: "currency", currency: "USD" },
  );
const pct = (share: number, digits = 0) => `${(share * 100).toFixed(digits)}%`;
const ratio = (part: number, whole: number) => (whole ? part / whole : 0);

/** The gateway's own error message, or a hint that it isn't running. */
async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path); // the dev server adds the admin token; see vite.config.ts
  if (response.ok) return response.json();
  const body = await response.json().catch(() => null);
  throw new Error((body?.error?.message as string | undefined) ?? OFFLINE);
}

/** Polls one admin endpoint. Keeps the last good data through a failed refresh, so nothing flashes. */
function useAdmin<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const next = await getJson<T>(path);
        if (active) {
          setData(next);
          setProblem("");
        }
      } catch (error) {
        if (active) setProblem(error instanceof TypeError ? OFFLINE : (error as Error).message);
      }
    };
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [path]);
  return [data, problem] as const;
}

function SpendBar({ spent, baseline }: { spent: number; baseline: number }) {
  const net = baseline - spent;
  const filled = baseline ? Math.min(spent / baseline, 1) : 1;
  return (
    <figure className="spend">
      <div
        className="spend-track"
        role="img"
        aria-label={`${usd(spent)} spent out of ${usd(baseline)}, ${pct(ratio(net, baseline), 1)} saved`}
      >
        <div className="spend-fill" style={{ transform: `scaleX(${filled})` }} />
      </div>
      <figcaption>
        {net >= 0 ? `Saved ${usd(net)}, ${pct(ratio(net, baseline), 1)}` : `Cost ${usd(-net)} more`}
      </figcaption>
    </figure>
  );
}

/** A strategy's cost per completed task and its 95% interval, on a scale shared by every row. */
function IntervalPlot({ strategy, max, reference }: { strategy: Strategy; max: number; reference: number | null }) {
  const { cost_low_usd: low, cost_per_completed_usd: cost, cost_high_usd: high } = strategy;
  if (cost === null || low === null || high === null) return null;
  const x = (value: number) => 5 + (value / max) * 110;
  const tone = strategy.role === "ours" ? "mark-ours" : "mark-context";
  const label = `${strategy.name}: ${usd(cost)} per completed task, 95% interval ${usd(low)} to ${usd(high)}`;
  return (
    <svg className="interval" viewBox="0 0 120 18" role="img" aria-label={label}>
      <title>{label}</title>
      {reference !== null && <line className="ref" x1={x(reference)} x2={x(reference)} y1={0} y2={18} />}
      <line className={`range ${tone}`} x1={x(low)} x2={x(high)} y1={9} y2={9} />
      <circle className={`dot ${tone}`} cx={x(cost)} cy={9} r={4} />
    </svg>
  );
}

/** Rolling judged-quality over recent checks, with a dashed mark wherever routing tightened or eased.
 *  Reads quality.trend / quality.moves exactly as served — no API, metric or routing change. */
function TrendChart({ trend, moves }: { trend: TrendPoint[]; moves: Move[] }) {
  if (trend.length < 2) return null;

  const W = 100;
  const top = 2;
  const bottom = 32; // unitless viewBox; CSS scales it to the full width at a fixed height
  const minCheck = trend[0].check;
  const maxCheck = trend[trend.length - 1].check;
  const span = Math.max(1, maxCheck - minCheck);
  const floor = Math.min(...trend.map((p) => p.low), ...trend.map((p) => p.quality)) * 0.995; // headroom under the lowest dip
  const x = (c: number) => ((Math.min(maxCheck, Math.max(minCheck, c)) - minCheck) / span) * W;
  const y = (q: number) => top + (1 - (q - floor) / (1 - floor)) * (bottom - top);

  const point = (p: TrendPoint, i: number, value: number) => `${i ? "L" : "M"}${x(p.check).toFixed(2)} ${y(value).toFixed(2)}`;
  const line = trend.map((p, i) => point(p, i, p.quality)).join(" ");
  const band =
    trend.map((p, i) => point(p, i, p.high)).join(" ") +
    " " +
    [...trend].reverse().map((p) => `L${x(p.check).toFixed(2)} ${y(p.low).toFixed(2)}`).join(" ") +
    " Z";

  const kind = (m: Move) => (m.to_rung > m.from_rung ? "tightened" : "eased");
  const label =
    `Share judged at least as good as the requested model, over checks ${minCheck} to ${maxCheck}, between ${pct(floor, 1)} and 100%. ` +
    (moves.length ? moves.map((m) => `Routing ${kind(m)} on ${m.segment} at check ${m.position}.`).join(" ") : "No routing changes.");

  return (
    <figure className="trend">
      <svg className="trend-plot" viewBox={`0 0 ${W} ${bottom + top}`} preserveAspectRatio="none" role="img" aria-label={label}>
        <title>{label}</title>
        <path className="trend-band" d={band} />
        {moves.map((m, i) => (
          <line key={i} className={`trend-move ${kind(m)}`} x1={x(m.position)} x2={x(m.position)} y1={top} y2={bottom} />
        ))}
        <path className="trend-line" d={line} />
      </svg>
      <figcaption className="quiet trend-caption">
        <span>
          Each point: the share judged at least as good as the requested model, over a rolling window of{" "}
          {trend[trend.length - 1].checks} checks. Checks {minCheck.toLocaleString()}–{maxCheck.toLocaleString()}, {pct(floor, 1)}
          –100%.
        </span>
        {moves.length > 0 && (
          <span className="trend-legend">
            <span className="trend-key tightened">Routing tightened</span>
            <span className="trend-key eased">Routing eased</span>
          </span>
        )}
      </figcaption>
    </figure>
  );
}

function ReplaySection({ replay, problem }: { replay: Replay | null; problem: string }) {
  if (!replay) {
    return (
      <section id="before" aria-labelledby="replay-title">
        <p className="eyebrow">Before rollout</p>
        <h1 id="replay-title">Replay your team's tasks on each model before routing any of them.</h1>
        <p className="quiet">{problem || "Loading the replay report."}</p>
      </section>
    );
  }

  const baseline = replay.strategies.find((s) => s.role === "baseline");
  const ours = replay.strategies.find((s) => s.role === "ours");
  const opusCost = baseline?.cost_per_completed_usd ?? null;
  const saving = (s: Strategy) =>
    opusCost && s.cost_per_completed_usd !== null ? 1 - s.cost_per_completed_usd / opusCost : null;
  const max = Math.max(...replay.strategies.map((s) => s.cost_high_usd ?? 0), 0.01);
  const ourSaving = ours && saving(ours);

  return (
    <section id="before" aria-labelledby="replay-title">
      <p className="eyebrow">Before rollout: replay on {replay.tasks} held-out tasks</p>
      <h1 id="replay-title">
        {ours && ours.cost_per_completed_usd !== null && ourSaving != null
          ? `Our router finished ${ours.completed} of ${replay.tasks} tasks at ${usd(ours.cost_per_completed_usd)} each, ${pct(Math.abs(ourSaving))} ${ourSaving >= 0 ? "less" : "more"} than always using Opus.`
          : "What each routing strategy cost and finished on the same tasks."}
      </h1>
      <div className="scroll" tabIndex={0} role="region" aria-label="Strategies compared">
        <table>
          <thead>
            <tr>
              <th scope="col">Strategy</th>
              <th scope="col" className="num">Finished</th>
              <th scope="col" className="num">Cost per finished task</th>
              <th scope="col">
                <span className="visually-hidden">Cost with 95% interval</span>
              </th>
              <th scope="col" className="num">Vs always Opus</th>
              <th scope="col" className="num">Lost / won vs Opus</th>
            </tr>
          </thead>
          <tbody>
            {replay.strategies.map((s) => {
              const cut = saving(s);
              return (
                <tr key={s.name} className={s.role === "ours" ? "ours" : undefined}>
                  <th scope="row">
                    {s.name}
                    {s.role === "upper_bound" && <span className="sub">Upper bound: uses the hidden tests</span>}
                  </th>
                  <td className="num">
                    {s.completed} of {replay.tasks}
                    <span className="sub">
                      {pct(s.completion_low)}–{pct(s.completion_high)}
                    </span>
                  </td>
                  <td className="num">
                    {s.cost_per_completed_usd === null ? (
                      "None finished"
                    ) : (
                      <>
                        {usd(s.cost_per_completed_usd)}
                        <span className="sub">
                          {usd(s.cost_low_usd ?? 0)}–{usd(s.cost_high_usd ?? 0)}
                        </span>
                      </>
                    )}
                  </td>
                  <td>
                    <IntervalPlot strategy={s} max={max} reference={opusCost} />
                  </td>
                  <td className="num">
                    {s.role === "baseline" || cut === null ? "–" : `${pct(Math.abs(cut))} ${cut >= 0 ? "less" : "more"}`}
                  </td>
                  <td className="num">{s.role === "baseline" ? "–" : `${s.lost_vs_opus} / ${s.won_vs_opus}`}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="quiet note">
        Ranges are 95% intervals. The vertical line marks always-Opus. Lost: tasks Opus finished and this strategy
        didn't. Won: the reverse. {replay.note}
      </p>
    </section>
  );
}

function LiveSection({ summary }: { summary: Summary }) {
  const { total, teams } = summary;
  const spentWithOverhead = (t: Totals) => t.spend_usd + t.router_usd + t.checks_usd;
  if (total.requests === 0) {
    return (
      <section id="after" aria-labelledby="live-title">
        <h2 id="live-title">After rollout: live traffic</h2>
        <p className="quiet">
          Nothing has gone through the gateway yet. Point Claude Code at it (deliverables/demo.md) and this fills in as
          sessions run.
        </p>
      </section>
    );
  }

  const spent = spentWithOverhead(total);
  return (
    <section id="after" aria-labelledby="live-title">
      <h2 id="live-title">After rollout: live traffic</h2>
      <p className="lede">
        Spent {usd(spent)}. Sending every request to the model it asked for would have cost {usd(total.baseline_usd)}.
      </p>
      <SpendBar spent={spent} baseline={total.baseline_usd} />
      <ul className="tiles">
        <li className="tile">
          <span className="tile-label">Requests</span>
          <span className="tile-value">{total.requests.toLocaleString()}</span>
        </li>
        <li className="tile">
          <span className="tile-label">Conversations</span>
          <span className="tile-value">{total.conversations.toLocaleString()}</span>
        </li>
        <li className="tile">
          <span className="tile-label">Routing decisions</span>
          <span className="tile-value">{usd(total.router_usd)}</span>
        </li>
        <li className="tile">
          <span className="tile-label">Quality checks</span>
          <span className="tile-value">{usd(total.checks_usd)}</span>
        </li>
      </ul>
      <p className="quiet">
        Spend includes routing and quality checks, so the saving is net of both.
        {total.unpriced > 0 && ` ${total.unpriced} requests to models without a price are left out.`}
      </p>
      <h3>By team</h3>
      <div className="scroll" tabIndex={0} role="region" aria-label="Spend by team">
        <table>
          <thead>
            <tr>
              <th scope="col">Team</th>
              <th scope="col" className="num">Spent</th>
              <th scope="col" className="num">If sent as asked</th>
              <th scope="col" className="num">Saved</th>
              <th scope="col" className="num">Conversations</th>
              <th scope="col" className="num">Asked again</th>
            </tr>
          </thead>
          <tbody>
            {teams.map((t) => {
              const teamSpent = spentWithOverhead(t);
              return (
                <tr key={t.team}>
                  <th scope="row">{t.team}</th>
                  <td className="num">{usd(teamSpent)}</td>
                  <td className="num">{usd(t.baseline_usd)}</td>
                  <td className="num">{pct(ratio(t.baseline_usd - teamSpent, t.baseline_usd), 1)}</td>
                  <td className="num">{t.conversations.toLocaleString()}</td>
                  <td className="num">{pct(ratio(t.escalated, t.conversations), 1)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function QualitySection({ summary, quality }: { summary: Summary; quality: Quality | null }) {
  const { signals, coverage } = summary;
  const answers = coverage.reduce((n, row) => n + row.requests, 0);
  const cost = coverage.reduce((n, row) => n + row.spend_usd, 0);
  // Share of what cheaper answers cost; falls back to counts while every answer is unpriced.
  const share = (row: Coverage) => (cost ? ratio(row.spend_usd, cost) : ratio(row.requests, answers));
  const ranked = [...coverage].sort((a, b) => share(b) - share(a));
  const checkable = coverage.find((row) => row.coverage === "checkable");
  const tested = coverage.reduce((n, row) => n + row.in_tested_sessions, 0);

  return (
    <section id="quality" aria-labelledby="quality-title">
      <h2 id="quality-title">Is quality holding?</h2>
      {signals.length === 0 ? (
        <p className="quiet">No routed conversations yet.</p>
      ) : (
        <>
          <h3>By the model a conversation started on</h3>
          <div className="scroll" tabIndex={0} role="region" aria-label="Signals by model">
            <table>
              <thead>
                <tr>
                  <th scope="col">Started on</th>
                  <th scope="col" className="num">Conversations</th>
                  <th scope="col" className="num">Asked again</th>
                  <th scope="col" className="num">Last test run passed</th>
                  <th scope="col" className="num">No test run seen</th>
                </tr>
              </thead>
              <tbody>
                {signals.map((s) => {
                  const ran = s.tests_passed + s.tests_failed;
                  return (
                    <tr key={s.tier}>
                      <th scope="row">
                        <span className="answered">
                          {s.level !== null && <span className={`swatch level-${s.level}`} />}
                          {s.label}
                        </span>
                      </th>
                      <td className="num">{s.conversations.toLocaleString()}</td>
                      <td className="num">{pct(ratio(s.reasked, s.conversations), 1)}</td>
                      <td className="num">
                        {ran ? `${s.tests_passed} of ${ran}` : "–"}
                        {ran > 0 && <span className="sub">{pct(ratio(s.tests_passed, ran))}</span>}
                      </td>
                      <td className="num">{(s.conversations - ran).toLocaleString()}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}

      <h3>What the judge can see</h3>
      {answers === 0 ? (
        <p className="quiet">No answers from a cheaper model yet.</p>
      ) : (
        <>
          <p className="lede">
            The judge can check {pct(checkable ? share(checkable) : 0)} of what cheaper answers cost.{" "}
            {pct(ratio(tested, answers))} of cheaper answers are in sessions whose last test run the gateway saw.
          </p>
          <ul className="bars" aria-label={`Cheaper answers by whether the judge can check them, as a share of ${cost ? "their cost" : "answers"}`}>
            {ranked.map((row) => (
              <li key={row.coverage}>
                <span>{WHY_UNCHECKED[row.coverage] ?? row.coverage}</span>
                <span className="track" aria-hidden="true">
                  <span
                    className={`bar ${row.coverage === "checkable" ? "mark-ours" : "mark-context"}`}
                    style={{ width: `${share(row) * 100}%` }}
                  />
                </span>
                <span className="num">{pct(share(row), 1)}</span>
                <span className="num quiet">{row.requests.toLocaleString()} answers</span>
              </li>
            ))}
          </ul>
        </>
      )}

      <h3>Judge verdicts</h3>
      {!quality ? (
        <p className="quiet">Loading quality checks.</p>
      ) : quality.overall.checks === 0 || quality.overall.quality === null ? (
        <p className="quiet">
          No answers judged yet. The gateway samples {pct(quality.sample_rate, 1)} of checkable answers.
        </p>
      ) : (
        <>
          <p className="lede">
            Judged as good as the model asked for on {pct(quality.overall.quality, 1)} of the last{" "}
            {quality.overall.checks.toLocaleString()} checks (95% interval {pct(quality.overall.low, 1)}–
            {pct(quality.overall.high, 1)}).
          </p>
          {quality.trend && quality.trend.length > 1 && <TrendChart trend={quality.trend} moves={quality.moves ?? []} />}
          {quality.segments.length > 0 && (
            <div className="scroll" tabIndex={0} role="region" aria-label="Routing strictness">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Segment</th>
                    <th scope="col">Routing</th>
                    <th scope="col" className="num">Judged as good</th>
                    <th scope="col" className="num">Checks</th>
                  </tr>
                </thead>
                <tbody>
                  {quality.segments.map((s) => (
                    <tr key={`${s.kind}:${s.name}`}>
                      <th scope="row">
                        {s.kind === "task" ? "Task" : "Team"}: {s.name}
                      </th>
                      <td>
                        {s.rung === s.default_rung
                          ? "Default"
                          : `${s.rung > s.default_rung ? "Stricter" : "Looser"} by ${Math.abs(s.rung - s.default_rung)}`}
                      </td>
                      <td className="num">{s.quality === null ? "–" : pct(s.quality, 1)}</td>
                      <td className="num">{s.checks.toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}

// The page's three sections, in document order. Labels match each section's own heading.
const SECTIONS = [
  { id: "before", label: "Before rollout" },
  { id: "after", label: "After rollout" },
  { id: "quality", label: "Quality" },
] as const;

/** The section crossing the middle of the viewport, for the nav's current marker. Re-observes when
 *  `ready` flips, since the after/quality sections only mount once the summary has loaded. */
function useActiveSection(ready: boolean) {
  const [active, setActive] = useState<string>(SECTIONS[0].id);
  useEffect(() => {
    const onscreen = new Set<string>();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) onscreen.add(entry.target.id);
          else onscreen.delete(entry.target.id);
        }
        const current = SECTIONS.find((s) => onscreen.has(s.id)); // topmost in document order
        if (current) setActive(current.id);
      },
      { rootMargin: "-45% 0px -45% 0px" }, // "active" is whatever sits across the viewport's middle band
    );
    for (const { id } of SECTIONS) {
      const el = document.getElementById(id);
      if (el) observer.observe(el);
    }
    return () => observer.disconnect();
  }, [ready]);
  return active;
}

/** A link per section: a sticky top bar on narrow screens, a fixed left rail on wide ones (see app.css).
 *  Plain anchors, so a click scrolls to the section and content stays in place — no tabs, nothing hidden. */
function SectionNav({ active }: { active: string }) {
  return (
    <nav className="section-nav" aria-label="Dashboard sections">
      <ul>
        {SECTIONS.map((s) => (
          <li key={s.id}>
            <a href={`#${s.id}`} className={active === s.id ? "current" : undefined} aria-current={active === s.id ? "true" : undefined}>
              {s.label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export default function App() {
  const [summary, problem] = useAdmin<Summary>("/admin/summary");
  const [quality] = useAdmin<Quality>("/admin/quality");
  const [replay, replayProblem] = useAdmin<Replay>("/admin/replay");
  const active = useActiveSection(summary != null);

  return (
    <div className="page">
      <header className="top">
        <span className="brand">Elastic Machines</span>
        <span className="quiet">Claude Code spend and quality</span>
      </header>
      <SectionNav active={active} />
      <main>
        {problem && (
          <p className="notice" role="alert">
            {problem}
          </p>
        )}
        <ReplaySection replay={replay} problem={replayProblem} />
        {summary && <LiveSection summary={summary} />}
        {summary && <QualitySection summary={summary} quality={quality} />}
      </main>
    </div>
  );
}
