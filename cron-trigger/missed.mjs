// The backstop for the newsletter-cron Worker, run by GitHub Actions (.github/workflows/missed-runs.yml), not by
// Cloudflare. The Worker's own watchdog can't report a Worker that stopped (expired GITHUB_TOKEN, a bad deploy, a
// Cloudflare outage): its failures show only in the Cloudflare dashboard. This reads the same JOBS list and asks
// GitHub whether each enabled job's workflow got a run at or after every due time in the window, and exits 1,
// listing the misses, when one didn't. The workflow then opens (or comments on) an issue in topic-mail.
//
//   GITHUB_TOKEN=... node cron-trigger/missed.mjs [--hours 50] [--grace 3]
//
// Window: due times from --hours ago up to --grace hours ago (a run is given that long to start). 50 hours covers
// one dropped day of this workflow's own GitHub schedule, which is the reason it doesn't run more often.
// Like the Worker's watchdog, any run of the workflow counts, a manual one included.
import { JOBS, dueTimes, startedSince } from "./worker.js";

const arg = (name, dflt) => {
  const i = process.argv.indexOf(name);
  return i > 0 ? Number(process.argv[i + 1]) : dflt;
};

export async function missed(env, nowMs, { hours = 50, grace = 3, jobs = JOBS } = {}) {
  const misses = [];
  const errors = [];
  let checked = 0;
  for (const j of jobs.filter((x) => x.enabled)) {
    for (const d of dueTimes(j, nowMs - hours * 3_600_000, nowMs - grace * 3_600_000)) {
      checked += 1;
      const when = new Date(d).toISOString();
      try {
        if (!(await startedSince(env, j, d))) misses.push(`${j.id} (${j.repo}/${j.workflow}) due ${when}: no run since`);
      } catch (e) {
        errors.push(`${j.id} due ${when}: could not check: ${e.message}`);
      }
    }
  }
  return { checked, misses, errors };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  if (!process.env.GITHUB_TOKEN) { console.error("GITHUB_TOKEN is not set"); process.exit(2); }
  const r = await missed({ GITHUB_TOKEN: process.env.GITHUB_TOKEN }, Date.now(),
                         { hours: arg("--hours", 50), grace: arg("--grace", 3) });
  console.log(`checked ${r.checked} due time(s)`);
  for (const m of [...r.misses, ...r.errors]) console.log(`MISSED: ${m}`);
  if (r.misses.length || r.errors.length) process.exit(1);
}
