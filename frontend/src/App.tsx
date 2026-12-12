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

// Elastic Machines is the eval's "Sonnet, then Opus if tests fail" strategy (role upper_bound).
const FEATURED = "upper_bound";
const SHOWN_AS: Record<string, string> = { upper_bound: "Elastic Machines", ours: "Router we trained" };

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
  const tone = strategy.role === FEATURED ? "mark-ours" : "mark-context";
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

// "With vs without": a simulated replay for the demo. Each row is one of the eval's 52 held-out tasks
// (eval/results.csv, run 1): [Sonnet passed, Opus passed, Sonnet cost, Opus cost], so the totals match the deck.
const TASKS: [number, number, number, number][] = [
  [1, 1, 0.028, 0.05], [1, 1, 0.051, 0.139], [1, 1, 0.035, 0.068], [1, 1, 0.029, 0.048],
  [1, 1, 0.039, 0.126], [0, 1, 0.046, 0.416], [1, 1, 0.051, 0.145], [0, 0, 0.02, 0.05],
  [1, 1, 0.122, 0.215], [1, 1, 0.048, 0.227], [0, 1, 0.058, 0.159], [1, 1, 0.026, 0.077],
  [1, 1, 0.116, 0.175], [1, 1, 0.058, 0.136], [1, 1, 0.025, 0.071], [1, 1, 0.089, 0.23],
  [1, 1, 0.068, 0.087], [0, 1, 0.052, 0.14], [1, 1, 0.045, 0.09], [1, 1, 0.598, 0.138],
  [1, 1, 0.034, 0.056], [1, 1, 0.044, 0.084], [1, 1, 0.026, 0.062], [1, 1, 0.034, 0.108],
  [1, 1, 0.038, 0.088], [1, 1, 0.079, 0.208], [0, 1, 0.071, 0.248], [1, 1, 0.026, 0.058],
  [1, 1, 0.041, 0.133], [1, 1, 0.024, 0.064], [1, 1, 0.093, 0.218], [1, 1, 0.035, 0.065],
  [1, 1, 0.03, 0.081], [1, 1, 0.032, 0.067], [1, 1, 0.072, 0.128], [0, 1, 0.066, 0.118],
  [1, 1, 0.04, 0.075], [0, 1, 0.038, 0.091], [1, 1, 0.023, 0.056], [1, 1, 0.119, 0.419],
  [1, 1, 0.031, 0.065], [1, 1, 0.029, 0.063], [1, 1, 0.063, 0.184], [1, 1, 0.108, 0.354],
  [0, 0, 0.039, 0.126], [0, 1, 0.045, 0.113], [0, 0, 0.032, 0.073], [1, 0, 0.042, 0.025],
  [0, 0, 0.024, 0.067], [1, 1, 0.169, 0.266], [1, 1, 0.085, 0.144], [1, 1, 0.026, 0.054],
];
const STEP_MS = 380; // 52 tasks in about 20 seconds

// What each model cost on one task, and whether its tests passed in the end.
type Run = { sonnet: number; opus: number; done: boolean };
const LANES = [
  {
    name: "Without",
    how: "every session on Opus",
    short: "Always Opus",
    run: ([, opusPassed, , opus]: number[]): Run => ({ sonnet: 0, opus, done: opusPassed === 1 }),
  },
  {
    name: "With Elastic Machines",
    how: "start on Sonnet, move up to Opus only if the tests fail",
    short: "Elastic Machines",
    run: ([sonnetPassed, opusPassed, sonnet, opus]: number[]): Run =>
      sonnetPassed ? { sonnet, opus: 0, done: true } : { sonnet, opus, done: opusPassed === 1 },
  },
];

function laneTotals(lane: (typeof LANES)[number], played: number) {
  const runs = TASKS.slice(0, played).map(lane.run);
  const sonnet = runs.reduce((sum, r) => sum + r.sonnet, 0);
  const opus = runs.reduce((sum, r) => sum + r.opus, 0);
  return { sonnet, opus, spent: sonnet + opus, finished: runs.filter((r) => r.done).length };
}

const FINAL = LANES.map((lane) => laneTotals(lane, TASKS.length));
const PER_FINISHED = FINAL.map((t) => t.spent / t.finished);
const CUT = 1 - PER_FINISHED[1] / PER_FINISHED[0];
const money = (value: number) => `$${value.toFixed(2)}`;

function describeTask(i: number, r: Run) {
  const outcome = r.done ? "tests passed" : "tests still failed";
  if (r.sonnet && r.opus) return `Task ${i + 1}: failed its tests on Sonnet, moved up to Opus, ${outcome}. ${money(r.sonnet + r.opus)}`;
  return `Task ${i + 1}: ${r.opus ? "Opus" : "Sonnet"}, ${outcome}. ${money(r.sonnet + r.opus)}`;
}

function CompareSection() {
  const [played, setPlayed] = useState(0);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (!playing) return;
    if (played >= TASKS.length) {
      setPlaying(false);
      return;
    }
    const timer = setTimeout(() => setPlayed(played + 1), STEP_MS);
    return () => clearTimeout(timer);
  }, [playing, played]);

  const play = () => {
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches; // straight to the result
    setPlayed(still ? TASKS.length : 0);
    setPlaying(!still);
  };
  const ended = played === TASKS.length;
  const totals = LANES.map((lane) => laneTotals(lane, played));
  const max = FINAL[0].spent;

  return (
    <section aria-labelledby="compare-title">
      <p className="eyebrow">Replay of the eval's {TASKS.length} held-out coding tasks</p>
      <div className="compare-head">
        <h1 id="compare-title" aria-live="polite">
          {ended
            ? `Elastic Machines finished ${FINAL[1].finished} of ${TASKS.length} tasks for ${pct(CUT)} less.`
            : `${TASKS.length} coding tasks, run two ways.`}
        </h1>
        <button type="button" className="play" onClick={play} disabled={playing}>
          {playing ? "Playing…" : ended ? "↻ Play again" : "▶ Play"}
        </button>
      </div>

      {LANES.map((lane, l) => (
        <div className="lane" key={lane.name}>
          <p className="lane-name">
            <b>{lane.name}</b> · {lane.how}
          </p>
          <div className="lane-body">
            <ol
              className="lane-tiles"
              role="img"
              aria-label={`${lane.name}: ${totals[l].finished} of ${played} tasks finished so far, ${money(totals[l].spent)} spent`}
            >
              {TASKS.map((task, i) => {
                if (i >= played) return <li key={i} className="task" />;
                const r = lane.run(task);
                const moved = r.sonnet > 0 && r.opus > 0;
                const classes = ["task", r.opus ? "on-opus" : "on-sonnet", moved && "moved", !r.done && "unfinished"];
                return (
                  <li key={i} className={classes.filter(Boolean).join(" ")} title={describeTask(i, r)}>
                    {!r.done ? "✗" : moved ? "↑" : ""}
                  </li>
                );
              })}
            </ol>
            <p className="lane-count">
              <span className="lane-value">{totals[l].finished}</span>
              <span className="quiet">of {TASKS.length} finished</span>
            </p>
          </div>
        </div>
      ))}

      <ul className="legend" aria-label="Legend">
        <li>
          <span className="key on-sonnet" /> Sonnet 5.5
        </li>
        <li>
          <span className="key on-opus" /> Opus 5.5
        </li>
        <li>
          <span className="key on-opus">↑</span> Failed its tests on Sonnet, moved up to Opus
        </li>
        <li>
          <span className="key unfinished">✗</span> Not finished
        </li>
      </ul>

      <h2 className="race-title">Spend</h2>
      <ul className="race">
        {LANES.map((lane, l) => (
          <li key={lane.name}>
            <span>{lane.short}</span>
            <span className="race-track" role="img" aria-label={`${lane.short}: ${money(totals[l].spent)} spent`}>
              {(["sonnet", "opus"] as const).map(
                (model) =>
                  totals[l][model] > 0 && (
                    <span key={model} className={`race-seg on-${model}`} style={{ width: `${(totals[l][model] / max) * 100}%` }} />
                  ),
              )}
            </span>
            <span className="race-value">{money(totals[l].spent)}</span>
          </li>
        ))}
      </ul>
      <p className={ended ? "verdict shown" : "verdict"}>
        <b>{pct(CUT)} less per finished task</b> · {FINAL[1].finished - FINAL[0].finished} more task finished
      </p>
      <p className="quiet note">
        Replayed at speed. Each tile is one eval task with its real outcome and cost on Sonnet and on Opus. Moving
        up used the benchmark's tests, so treat it as a best case. Hover a tile for its details.
      </p>
    </section>
  );
}

function ReplaySection({ replay, problem }: { replay: Replay | null; problem: string }) {
  if (!replay) {
    return (
      <section aria-labelledby="replay-title">
        <p className="eyebrow">Before rollout</p>
        <h1 id="replay-title">Replay your team's tasks on each model before routing any of them.</h1>
        <p className="quiet">{problem || "Loading the replay report."}</p>
      </section>
    );
  }

  // The deck's names: the test-checked strategy is Elastic Machines, our trained router the guessing one.
  const strategies = replay.strategies.map((s) => ({ ...s, name: SHOWN_AS[s.role ?? ""] ?? s.name }));
  const baseline = strategies.find((s) => s.role === "baseline");
  const opusCost = baseline?.cost_per_completed_usd ?? null;
  const saving = (s: Strategy) =>
    opusCost && s.cost_per_completed_usd !== null ? 1 - s.cost_per_completed_usd / opusCost : null;
  const max = Math.max(...strategies.map((s) => s.cost_high_usd ?? 0), 0.01);

  return (
    <section aria-labelledby="replay-title">
      <p className="eyebrow">Before rollout: replay on {replay.tasks} held-out tasks</p>
      <h2 id="replay-title">Every strategy on the same {replay.tasks} tasks</h2>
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
            {strategies.map((s) => {
              const cut = saving(s);
              return (
                <tr key={s.name} className={s.role === FEATURED ? "ours" : undefined}>
                  <th scope="row">{s.name}</th>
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
        didn't. Won: the reverse. Elastic Machines moved up using the benchmark's tests, so treat it as a best case.{" "}
        {replay.note}
      </p>
    </section>
  );
}

// The deck's customer: 180 of 300 engineers on coding agents at about $200 a month each, mostly on Opus.
const MONTHLY_BASELINE = 36_000;
const dollars = (value: number) =>
  (Math.round(value / 100) * 100).toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

function LiveSection({ summary }: { summary: Summary }) {
  const { total, teams } = summary;
  const spentWithOverhead = (t: Totals) => t.spend_usd + t.router_usd + t.checks_usd;
  if (total.requests === 0) {
    return (
      <section aria-labelledby="live-title">
        <h2 id="live-title">After rollout</h2>
        <p className="quiet">
          Nothing has gone through the gateway yet. Point Claude Code at it (deliverables/demo.md) and this fills in as
          sessions run.
        </p>
      </section>
    );
  }

  const spent = spentWithOverhead(total);
  const overhead = total.router_usd + total.checks_usd;
  // This page's spend ratio, scaled to the deck's company.
  const monthly = MONTHLY_BASELINE * (total.baseline_usd ? spent / total.baseline_usd : 1);
  return (
    <section aria-labelledby="live-title">
      <h2 id="live-title">After rollout</h2>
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
          <span className="tile-label">Monthly bill, 300 engineers</span>
          <span className="tile-value">{dollars(monthly)}</span>
          <span className="tile-label">instead of {dollars(MONTHLY_BASELINE)}</span>
        </li>
        <li className="tile">
          <span className="tile-label">Saved a year</span>
          <span className="tile-value">{dollars((MONTHLY_BASELINE - monthly) * 12)}</span>
        </li>
        {overhead > 0 && (
          <>
            <li className="tile">
              <span className="tile-label">Routing decisions</span>
              <span className="tile-value">{usd(total.router_usd)}</span>
            </li>
            <li className="tile">
              <span className="tile-label">Quality checks</span>
              <span className="tile-value">{usd(total.checks_usd)}</span>
            </li>
          </>
        )}
      </ul>
      <p className="quiet">
        {overhead > 0
          ? "Spend includes routing and quality checks, so the saving is net of both."
          : "No router or judge calls: the test runs are the quality check, so nothing is added on top."}{" "}
        The monthly figures scale this spend to a 300-engineer company paying {dollars(MONTHLY_BASELINE)} a month on
        the models it asked for.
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
              <th scope="col" className="num">Moved up</th>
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
    <section aria-labelledby="quality-title">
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
                  <th scope="col" className="num">Moved up</th>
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

// One page per tab. The URL hash names the page, so a refresh or the back button keeps it.
const PAGES = [
  { id: "compare", label: "With vs without" },
  { id: "before", label: "Before rollout" },
  { id: "after", label: "After rollout" },
  { id: "quality", label: "Quality" },
] as const;
type PageId = (typeof PAGES)[number]["id"];

const pageFromHash = (): PageId => PAGES.find((p) => `#${p.id}` === location.hash)?.id ?? PAGES[0].id;

function usePage() {
  const [page, setPage] = useState(pageFromHash);
  useEffect(() => {
    const onHash = () => {
      setPage(pageFromHash());
      scrollTo(0, 0);
    };
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);
  return page;
}

function Tabs({ page }: { page: PageId }) {
  return (
    <nav className="tabs" aria-label="Dashboard pages">
      <ul>
        {PAGES.map((p) => (
          <li key={p.id}>
            <a href={`#${p.id}`} aria-current={page === p.id ? "page" : undefined}>
              {p.label}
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
  const page = usePage();
  const live = page === "after" || page === "quality";

  // Every page stays mounted and only hidden, so a played replay is still there when you come back.
  return (
    <div className="page">
      <header className="top">
        <span className="brand">Elastic Machines</span>
        <span className="quiet">Claude Code spend and quality</span>
      </header>
      <Tabs page={page} />
      <main>
        {problem && live && (
          <p className="notice" role="alert">
            {problem}
          </p>
        )}
        <div hidden={page !== "compare"}>
          <CompareSection />
        </div>
        <div hidden={page !== "before"}>
          <ReplaySection replay={replay} problem={replayProblem} />
        </div>
        <div hidden={page !== "after"}>{summary ? <LiveSection summary={summary} /> : !problem && <p className="quiet">Loading.</p>}</div>
        <div hidden={page !== "quality"}>
          {summary ? <QualitySection summary={summary} quality={quality} /> : !problem && <p className="quiet">Loading.</p>}
        </div>
      </main>
    </div>
  );
}
