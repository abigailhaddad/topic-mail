// newsletter-cron: starts the Federal Data Stories pipelines' scheduled runs on time (2026-12-01).
//
// GitHub's `schedule:` trigger started these runs 9-13 hours late, and sometimes not at all (the Monday Nov 30
// 14:00 UTC Federal Register run never started). Cloudflare's cron triggers fire on time, so this Worker calls
// GitHub's workflow_dispatch API instead. Each workflow has a `scheduled` input that makes the dispatch act exactly
// like its scheduled run (see topic-mail's send-mode action); the JOBS table below passes it.
//
// Times are US Eastern, year-round. Cloudflare crons are UTC only, so the Worker fires every minute ("* * * * *",
// one cron trigger, which fits any plan's limit) and dispatches a job when the current America/New_York local time
// matches its `et` cron expression. Daylight saving time needs no second table.
//
// Watchdog: at minute 50 of every hour it looks back over the last two hours. For each run that was due (5 to 120
// minutes ago), it asks GitHub whether a run of that workflow was created after the due time (any event: this
// Worker's dispatch, a GitHub schedule, a manual run). If none was, it dispatches once more and logs it. Each due
// time is looked at by two watchdog passes, so a run is re-dispatched at most twice. A repeat is harmless for the
// emails: topic-mail never sends an edition twice.
//
// Secret: GITHUB_TOKEN, a fine-grained token on the repositories below with "Actions: Read and write" and nothing
// else. Without it the Worker logs one line per tick and does nothing.
//   npx wrangler secret put GITHUB_TOKEN --name newsletter-cron

const OWNER = "abigailhaddad";
const S = { scheduled: "true" };   // act as the scheduled run

// et: minute hour day-of-month month day-of-week, in America/New_York local time (0 = Sunday).
// enabled: false keeps a job out of both the dispatch and the watchdog (e.g. its workflow lacks the `scheduled` input
// on main).
//
// Retries (owner, 2026-12-05: "try twice and then stop"): each newsletter gets its main run plus ONE retry dispatch,
// a few hours later, with the same inputs. A run that sent makes the retry exit before any model call (each repo's
// rerun guard); a run that held (topic_mail.LLMCheck) gets one more try. Nothing retries a third time: after the
// retry, a held week waits for a manual run. tracker-retry and regs-retry predate this; ja runs hourly and caps its
// own held retries at two per edition. Each *-retry job was enabled once its repo's guard was on main (all merged 2026-12-06),
// since the Worker dispatches main. None of these workflows has a GitHub `schedule:` any more (removed 2026-12-01): this Worker is the only
// thing that starts their scheduled runs.
export const JOBS = [
  // Mondays
  { id: "rfp-weekly", repo: "federal-solicitations", workflow: "weekly.yml", et: "0 5 * * 1", inputs: S, enabled: true },
  { id: "rfp-retry", repo: "federal-solicitations", workflow: "weekly.yml", et: "30 11 * * 1", inputs: S, enabled: true },   // after the up-to-3h main run; guard merged 2026-12-06
  { id: "cba-refresh", repo: "opm-cba-archive", workflow: "weekly.yml", et: "17 6 * * 1", inputs: S, enabled: true },
  { id: "eeoc-weekly", repo: "eeoc-digest", workflow: "weekly.yml", et: "0 7 * * 1", inputs: S, enabled: true },
  { id: "eeoc-retry", repo: "eeoc-digest", workflow: "weekly.yml", et: "30 9 * * 1", inputs: S, enabled: true },   // guard merged 2026-12-06
  { id: "fr-weekly", repo: "federal-register", workflow: "fr-ai-weekly.yml", et: "0 9 * * 1", inputs: S, enabled: true },
  { id: "fr-retry", repo: "federal-register", workflow: "fr-ai-weekly.yml", et: "30 11 * * 1", inputs: S, enabled: true },   // guard merged 2026-12-06
  // Tuesdays
  { id: "usajobs-weekly", repo: "usajobs-weekly", workflow: "weekly.yml", et: "0 9 * * 2", inputs: S, enabled: true },
  { id: "usajobs-retry", repo: "usajobs-weekly", workflow: "weekly.yml", et: "30 11 * * 2", inputs: S, enabled: true },   // guard merged 2026-12-06
  // Wednesdays
  { id: "congress-weekly", repo: "congress-ai-weekly", workflow: "weekly.yml", et: "0 7 * * 3", inputs: S, enabled: true },
  { id: "congress-retry", repo: "congress-ai-weekly", workflow: "weekly.yml", et: "30 9 * * 3", inputs: S, enabled: true },   // guard merged 2026-12-06
  { id: "tracker-weekly", repo: "tracker-weekly", workflow: "weekly.yml", et: "0 7 * * 3", inputs: S, enabled: true },
  { id: "tracker-retry", repo: "tracker-weekly", workflow: "weekly.yml", et: "30 9 * * 3", inputs: { ...S, retry: "true" }, enabled: true },
  { id: "oira-refresh", repo: "oira-meetings", workflow: "refresh.yml", et: "0 8 * * 3", inputs: {}, enabled: true },
  { id: "cba-email", repo: "opm-cba-archive", workflow: "cba_digest.yml", et: "0 9 * * 3", inputs: S, enabled: true },
  // Thursdays
  { id: "dod-weekly", repo: "dod", workflow: "weekly_email.yml", et: "0 9 * * 4", inputs: S, enabled: true },
  { id: "oira-email", repo: "oira-meetings", workflow: "oira_digest.yml", et: "0 9 * * 4", inputs: S, enabled: true },
  { id: "regs-weekly", repo: "reg-comments-weekly", workflow: "weekly.yml", et: "0 9 * * 4", inputs: S, enabled: true },
  // Fridays
  { id: "regs-retry", repo: "reg-comments-weekly", workflow: "weekly.yml", et: "0 9 * * 5", inputs: S, enabled: true },
  { id: "boards-weekly", repo: "boards-weekly", workflow: "weekly.yml", et: "30 10 * * 5", inputs: S, enabled: true },   // after Fri 14:00 UTC (the week's end) in EDT too: 9:00 was 13:00 UTC in summer
  { id: "boards-retry", repo: "boards-weekly", workflow: "weekly.yml", et: "0 13 * * 5", inputs: S, enabled: true },   // guard merged 2026-12-06
  // Daily
  { id: "usaspending-refresh", repo: "usaspending", workflow: "refresh.yml", et: "23 4 * * *", inputs: {}, enabled: true },
  { id: "fr-mirror", repo: "federal-register", workflow: "mirror-daily.yml", et: "0 8 * * *", inputs: {}, enabled: true },
  { id: "ota-daily", repo: "ota-watch", workflow: "weekly.yml", et: "0 7 * * *", inputs: S, enabled: true },
  { id: "ota-retry", repo: "ota-watch", workflow: "weekly.yml", et: "30 9 * * 1", inputs: S, enabled: true },   // Mondays only (the email day); guard merged 2026-12-06
  { id: "usaspending-email", repo: "usaspending", workflow: "usaspending_digest.yml", et: "47 10 * * *", inputs: S, enabled: true },
  { id: "opm-email", repo: "opm_ehri_data-1", workflow: "opm_digest.yml", et: "30 11 * * *", inputs: S, enabled: true },
  { id: "dod-scrape", repo: "dod", workflow: "daily.yml", et: "0 16 * * *", inputs: {}, enabled: true },
  { id: "opm-email-late", repo: "opm_ehri_data-1", workflow: "opm_digest.yml", et: "30 17 1-10 * *", inputs: S, enabled: true },
  { id: "hub-deploy", repo: "data-stories", workflow: "deploy.yml", et: "15 18 * * *", inputs: {}, enabled: true },
];

const WATCHDOG_MINUTE = 50;
const LOOKBACK_MIN = 120;
const GRACE_MIN = 5;

// ---- cron matching ----------------------------------------------------------------------------------------------

function field(spec, lo, hi) {
  const set = new Set();
  for (const part of spec.split(",")) {
    const [range, stepStr] = part.split("/");
    const step = stepStr ? Number(stepStr) : 1;
    let a, b;
    if (range === "*") [a, b] = [lo, hi];
    else if (range.includes("-")) [a, b] = range.split("-").map(Number);
    else [a, b] = [Number(range), stepStr ? hi : Number(range)];
    if (![a, b, step].every(Number.isInteger) || a < lo || b > hi || a > b || step < 1) throw new Error(`bad cron field ${spec}`);
    for (let v = a; v <= b; v += step) set.add(v);
  }
  return set;
}

export function parseCron(expr) {
  const f = expr.trim().split(/\s+/);
  if (f.length !== 5) throw new Error(`cron needs 5 fields: ${expr}`);
  const dow = field(f[4], 0, 7);
  if (dow.has(7)) dow.add(0);
  return { min: field(f[0], 0, 59), hour: field(f[1], 0, 23), dom: field(f[2], 1, 31), mon: field(f[3], 1, 12), dow,
           domAny: f[2] === "*", dowAny: f[4] === "*" };
}

export function cronMatches(c, t) {
  if (!c.min.has(t.minute) || !c.hour.has(t.hour) || !c.mon.has(t.month)) return false;
  // standard cron: when both day fields are restricted, either may match
  if (!c.domAny && !c.dowAny) return c.dom.has(t.day) || c.dow.has(t.weekday);
  return c.dom.has(t.day) && c.dow.has(t.weekday);
}

// ---- Eastern time -----------------------------------------------------------------------------------------------

const FMT = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric",
  hour: "numeric", minute: "numeric", weekday: "short",
});
const WEEKDAYS = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const hourCache = new Map();   // Eastern time at the start of each UTC hour (offsets are whole hours)

export function eastern(ms) {
  const h = Math.floor(ms / HOUR) * HOUR;
  let base = hourCache.get(h);
  if (!base) {
    const p = Object.fromEntries(FMT.formatToParts(new Date(h)).map((x) => [x.type, x.value]));
    base = { year: +p.year, month: +p.month, day: +p.day, hour: +p.hour % 24, weekday: WEEKDAYS[p.weekday] };
    if (hourCache.size > 500) hourCache.clear();
    hourCache.set(h, base);
  }
  return { ...base, minute: new Date(ms).getUTCMinutes() };
}

const floorMinute = (ms) => Math.floor(ms / MINUTE) * MINUTE;

// Due times (UTC ms, on the minute) of a job between from (exclusive) and to (inclusive).
const parsed = new Map();
const cron = (expr) => parsed.get(expr) || parsed.set(expr, parseCron(expr)).get(expr);

export function dueTimes(job, fromMs, toMs) {
  const c = cron(job.et);
  const out = [];
  for (let t = floorMinute(fromMs) + MINUTE; t <= toMs; t += MINUTE) if (cronMatches(c, eastern(t))) out.push(t);
  return out;
}

// ---- GitHub -----------------------------------------------------------------------------------------------------

function gh(env, path, init = {}) {
  return fetch(`https://api.github.com/repos/${OWNER}/${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "newsletter-cron",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
    },
  });
}

async function dispatch(env, job, why) {
  const r = await gh(env, `${job.repo}/actions/workflows/${job.workflow}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: "main", inputs: job.inputs }),
  });
  if (r.status === 204) {
    console.log(`dispatched ${job.id} (${job.repo}/${job.workflow}, inputs ${JSON.stringify(job.inputs)}): ${why}`);
    return true;
  }
  console.error(`FAILED to dispatch ${job.id} (${job.repo}/${job.workflow}): ${why}: HTTP ${r.status} ${(await r.text()).slice(0, 300)}`);
  return false;
}

// A job that acts as the scheduled run (inputs.scheduled "true") counts only runs whose name ends in "[scheduled]":
// each such workflow's run-name adds it for the Worker's dispatch, not for a manual test run, which used to count and
// could hide a missed scheduled run (2026-12-06). Runs created before MARKED_SINCE count whatever their name: the
// workflows got the run-name then. A job without that input (a refresh, a deploy) counts any run.
export const MARKED_SINCE = Date.parse("2026-12-07T00:00:00Z");   // must be after the 15 run-name PRs merged; later is safe
export const MARK = "[scheduled]";

// Has a run of the job's workflow (that counts, see above) been created at or after `dueMs`?
export async function startedSince(env, job, dueMs) {
  const since = new Date(dueMs).toISOString().replace(/\.\d{3}Z$/, "Z");
  const r = await gh(env, `${job.repo}/actions/workflows/${job.workflow}/runs?created=%3E%3D${since}&per_page=100`);
  if (r.status !== 200) throw new Error(`HTTP ${r.status} ${(await r.text()).slice(0, 200)}`);
  const body = await r.json();
  if (job.inputs.scheduled !== "true") return body.total_count > 0;
  return (body.workflow_runs || []).some((x) => (x.display_title || "").endsWith(MARK)
    || Date.parse(x.created_at) < MARKED_SINCE);
}

// ---- the two passes ---------------------------------------------------------------------------------------------

export async function runDue(env, nowMs, jobs = JOBS) {
  const t = eastern(nowMs);
  const due = jobs.filter((j) => j.enabled && cronMatches(cron(j.et), t));
  const ok = await Promise.all(due.map((j) => dispatch(env, j, `due ${j.et} America/New_York`)));
  return { due: due.map((j) => j.id), failed: due.filter((_, i) => !ok[i]).map((j) => j.id) };
}

export async function watchdog(env, nowMs, jobs = JOBS) {
  const now = floorMinute(nowMs);
  const checks = [];
  for (const j of jobs.filter((x) => x.enabled)) {
    for (const d of dueTimes(j, now - LOOKBACK_MIN * MINUTE, now - GRACE_MIN * MINUTE)) checks.push([j, d]);
  }
  const failed = [];
  const redispatched = [];
  for (const [j, d] of checks) {
    const when = new Date(d).toISOString();
    try {
      if (await startedSince(env, j, d)) { console.log(`watchdog: ${j.id} due ${when} has a run`); continue; }
    } catch (e) {
      console.error(`watchdog: could not check ${j.id} due ${when}: ${e.message}`);
      failed.push(j.id);
      continue;
    }
    console.log(`watchdog: no run of ${j.id} since ${when}; dispatching again`);
    if (await dispatch(env, j, `watchdog: missed ${when}`)) redispatched.push(j.id); else failed.push(j.id);
  }
  return { checked: checks.length, redispatched, failed };
}

export default {
  async scheduled(event, env, ctx) {
    if (!env.GITHUB_TOKEN) {
      console.log("GITHUB_TOKEN secret is not set; doing nothing (npx wrangler secret put GITHUB_TOKEN --name newsletter-cron)");
      return;
    }
    const now = floorMinute(event.scheduledTime);
    const res = await runDue(env, now);
    const failed = [...res.failed];
    if (new Date(now).getUTCMinutes() === WATCHDOG_MINUTE) failed.push(...(await watchdog(env, now)).failed);
    // a thrown error marks this invocation failed in the Cloudflare dashboard
    if (failed.length) throw new Error(`failed: ${failed.join(", ")}`);
  },
};
