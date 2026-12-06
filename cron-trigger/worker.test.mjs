// node --test cron-trigger/   (no dependencies; GitHub is faked)
import assert from "node:assert/strict";
import { test } from "node:test";
import worker, { JOBS, parseCron, cronMatches, eastern, dueTimes, runDue, watchdog } from "./worker.js";

const at = (iso) => Date.parse(iso);

function fakeGitHub(runsFor = () => 0) {
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url, method: init.method || "GET", body: init.body && JSON.parse(init.body), auth: init.headers.Authorization });
    if (init.method === "POST") return new Response(null, { status: 204 });
    const n = runsFor(url);
    const runs = Array.from({ length: n }, () => ({ display_title: "Weekly [scheduled]", created_at: "2026-12-09T12:00:00Z" }));
    return new Response(JSON.stringify({ total_count: n, workflow_runs: runs }), { status: 200 });
  };
  return calls;
}
const env = { GITHUB_TOKEN: "t" };

test("every job is well formed and unique", () => {
  const ids = new Set();
  for (const j of JOBS) {
    parseCron(j.et);
    assert.ok(!ids.has(j.id), j.id);
    ids.add(j.id);
    assert.match(j.workflow, /^[\w-]+\.yml$/);
    assert.equal(typeof j.enabled, "boolean");
    for (const v of Object.values(j.inputs)) assert.equal(typeof v, "string");   // the dispatch API takes strings
  }
});

test("Eastern time holds across daylight saving time", () => {
  const fr = JOBS.find((j) => j.id === "fr-weekly");
  const c = parseCron(fr.et);
  assert.ok(cronMatches(c, eastern(at("2026-12-07T14:00:00Z"))));    // Monday 9:00 EST
  assert.ok(cronMatches(c, eastern(at("2027-06-07T13:00:00Z"))));    // Monday 9:00 EDT
  assert.ok(!cronMatches(c, eastern(at("2027-06-07T14:00:00Z"))));   // 10:00 EDT
  assert.ok(!cronMatches(c, eastern(at("2026-12-08T14:00:00Z"))));   // Tuesday
  // the DST change days themselves
  assert.deepEqual(dueTimes(fr, at("2027-03-15T00:00:00Z"), at("2027-03-16T00:00:00Z")), [at("2027-03-15T13:00:00Z")]);
  assert.deepEqual(dueTimes(fr, at("2026-11-02T00:00:00Z"), at("2026-11-03T00:00:00Z")), [at("2026-11-02T14:00:00Z")]);
  // a daily job is due exactly once a day, every day of a year
  const ota = JOBS.find((j) => j.id === "ota-daily");
  assert.equal(dueTimes(ota, at("2027-01-01T00:00:00Z"), at("2028-01-01T00:00:00Z")).length, 365);
  // days 1-10 only
  const late = JOBS.find((j) => j.id === "opm-email-late");
  assert.equal(dueTimes(late, at("2026-12-01T05:00:00Z"), at("2027-01-01T05:00:00Z")).length, 10);
});

test("a due job is dispatched on main with its inputs; nothing else is", async () => {
  const calls = fakeGitHub();
  const r = await runDue(env, at("2026-12-07T14:00:00Z"));   // Monday 9:00 am Eastern
  assert.deepEqual(r, { due: ["fr-weekly"], failed: [] });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://api.github.com/repos/abigailhaddad/federal-register/actions/workflows/fr-ai-weekly.yml/dispatches");
  assert.deepEqual(calls[0].body, { ref: "main", inputs: { scheduled: "true" } });
  assert.equal(calls[0].auth, "Bearer t");
  assert.equal((await runDue(env, at("2026-12-07T14:01:00Z"))).due.length, 0);
});

test("the Eastern table, one week (December, EST)", async () => {
  fakeGitHub();
  const seen = [];
  for (let t = at("2026-12-07T05:00:00Z"); t < at("2026-12-14T05:00:00Z"); t += 60_000) {
    const r = await runDue(env, t, JOBS.map((j) => ({ ...j, enabled: true })));
    for (const id of r.due) seen.push(`${id} ${new Date(t).toISOString().slice(0, 16)}`);
  }
  const weekly = seen.filter((s) => !/(usaspending|ota-daily|opm-email|dod-scrape|hub-deploy|fr-mirror)/.test(s));
  // (ota-retry is a weekly job: Mondays only)
  assert.deepEqual(weekly, [
    "rfp-weekly 2026-12-07T10:00", "cba-refresh 2026-12-07T11:17", "eeoc-weekly 2026-12-07T12:00",
    "fr-weekly 2026-12-07T14:00", "eeoc-retry 2026-12-07T14:30", "ota-retry 2026-12-07T14:30",
    "rfp-retry 2026-12-07T16:30", "fr-retry 2026-12-07T16:30",
    "usajobs-weekly 2026-12-08T14:00", "usajobs-retry 2026-12-08T16:30",
    "congress-weekly 2026-12-09T12:00", "tracker-weekly 2026-12-09T12:00", "oira-refresh 2026-12-09T13:00",
    "cba-email 2026-12-09T14:00", "congress-retry 2026-12-09T14:30", "tracker-retry 2026-12-09T14:30",
    "dod-weekly 2026-12-10T14:00", "oira-email 2026-12-10T14:00", "regs-weekly 2026-12-10T14:00",
    "regs-retry 2026-12-11T14:00", "boards-weekly 2026-12-11T15:30", "boards-retry 2026-12-11T18:00",
  ]);
  assert.equal(seen.filter((s) => s.startsWith("hub-deploy ")).length, 7);
  assert.ok(seen.includes("usaspending-refresh 2026-12-07T09:23") && seen.includes("dod-scrape 2026-12-07T21:00"));
  assert.equal(seen.filter((s) => s.startsWith("fr-mirror ")).length, 7);
  assert.ok(seen.includes("fr-mirror 2026-12-07T13:00"));
  assert.ok(seen.includes("opm-email 2026-12-07T16:30") && seen.includes("opm-email-late 2026-12-07T22:30"));
});

test("disabled jobs are never dispatched or watched", async () => {
  const calls = fakeGitHub();
  const tue = at("2026-12-08T14:00:00Z");   // usajobs due; turn it off here to check the switch
  const jobs = JOBS.map((j) => (j.id === "usajobs-weekly" ? { ...j, enabled: false } : j));
  const r = await runDue(env, tue, jobs);
  assert.ok(!r.due.includes("usajobs-weekly") && r.due.length === 0);
  await watchdog(env, at("2026-12-08T14:50:00Z"), jobs);
  assert.ok(!calls.some((c) => /usajobs-weekly/.test(c.url)));
});

test("every job is on", () => {
  // all GitHub schedules were removed 2026-12-01; a disabled job would simply never run
  assert.deepEqual(JOBS.filter((j) => !j.enabled).map((j) => j.id), []);
});

test("each newsletter is tried at most twice: one retry per main run, same workflow and inputs", () => {
  const retries = JOBS.filter((j) => j.id.endsWith("-retry"));
  for (const r of retries) {
    const main = JOBS.filter((j) => !j.id.endsWith("-retry") && j.repo === r.repo && j.workflow === r.workflow);
    assert.ok(main.length >= 1, `${r.id} has a main job`);
    assert.equal(retries.filter((x) => x.repo === r.repo && x.workflow === r.workflow).length, 1, `${r.id} is the only retry`);
    assert.equal(r.inputs.scheduled, "true");
  }
  assert.ok(!JOBS.some((j) => j.repo === "federal-ja-documents"));   // ja caps its own held retries (hourly)
});

test("watchdog re-dispatches only a due run that never started", async () => {
  // Monday 15:50 UTC looks back to 13:50: fr-weekly (14:00) is due; pretend it never started
  const calls = fakeGitHub((url) => (url.includes("/federal-register/") ? 0 : 1));
  const r = await watchdog(env, at("2026-12-07T15:50:00Z"));
  assert.deepEqual(r.redispatched, ["fr-weekly"]);
  const get = calls.find((c) => c.method === "GET" && c.url.includes("/federal-register/"));
  assert.ok(get.url.endsWith("/actions/workflows/fr-ai-weekly.yml/runs?created=%3E%3D2026-12-07T14:00:00Z&per_page=100"));
  const posts = calls.filter((c) => c.method === "POST");
  assert.equal(posts.length, 1);
  assert.deepEqual(posts[0].body, { ref: "main", inputs: { scheduled: "true" } });
  // a run that started: nothing dispatched
  const calls2 = fakeGitHub(() => 1);
  assert.deepEqual((await watchdog(env, at("2026-12-07T15:50:00Z"))).redispatched, []);
  assert.ok(!calls2.some((c) => c.method === "POST"));
});

test("watchdog skips runs due in the last 5 minutes and stays far under 50 requests", async () => {
  fakeGitHub(() => 0);
  const r = await watchdog(env, at("2026-12-07T14:03:00Z"));
  assert.ok(!r.redispatched.includes("fr-weekly"));
  let most = 0;
  for (let t = at("2026-12-07T00:50:00Z"); t < at("2026-12-14T00:50:00Z"); t += 3_600_000) {
    const calls = fakeGitHub(() => 0);
    await watchdog(env, t, JOBS.map((j) => ({ ...j, enabled: true })));
    most = Math.max(most, calls.length);
  }
  assert.ok(most <= 20, `most requests in one pass: ${most}`);
});

test("without the secret it logs and calls nothing", async () => {
  const calls = fakeGitHub();
  await worker.scheduled({ scheduledTime: at("2026-12-07T14:00:00Z") }, {}, {});
  assert.equal(calls.length, 0);
});

test("a failed dispatch fails the invocation after trying the others", async () => {
  globalThis.fetch = async () => new Response("bad credentials", { status: 401 });
  await assert.rejects(worker.scheduled({ scheduledTime: at("2026-12-07T14:00:00Z") }, env, {}), /failed: fr-weekly/);
});

test("Wednesday: congress and tracker at 7:00 am Eastern, both retries at 9:30 (tracker's with retry)", async () => {
  const calls = fakeGitHub();
  assert.deepEqual((await runDue(env, at("2026-12-02T12:00:00Z"))).due, ["congress-weekly", "tracker-weekly", "ota-daily"]);
  assert.deepEqual((await runDue(env, at("2026-12-02T14:30:00Z"))).due, ["congress-retry", "tracker-retry"]);
  const body = (repo) => calls.filter((c) => c.url.includes(`/${repo}/`)).at(-1).body;
  assert.deepEqual(body("tracker-weekly"), { ref: "main", inputs: { scheduled: "true", retry: "true" } });
  assert.deepEqual(body("congress-ai-weekly"), { ref: "main", inputs: { scheduled: "true" } });
});


test("boards-weekly starts after the week's end (Friday 14:00 UTC) in winter and in summer", async () => {
  fakeGitHub();
  const fires = async (from, to) => {
    const out = [];
    for (let t = at(from); t < at(to); t += 60_000) if ((await runDue(env, t)).due.includes("boards-weekly")) out.push(new Date(t).toISOString());
    return out;
  };
  assert.deepEqual(await fires("2026-12-11T00:00:00Z", "2026-12-12T00:00:00Z"), ["2026-12-11T15:30:00.000Z"]);   // EST
  assert.deepEqual(await fires("2027-06-11T00:00:00Z", "2027-06-12T00:00:00Z"), ["2027-06-11T14:30:00.000Z"]);   // EDT
});

test("missed.mjs lists due times with no run, and none when every job ran", async () => {
  const { missed } = await import("./missed.mjs");
  const now = at("2026-12-09T23:40:00Z");   // a Wednesday evening
  fakeGitHub(() => 1);
  const ok = await missed(env, now);
  assert.ok(ok.checked > 0);
  assert.deepEqual(ok.misses, []);
  fakeGitHub((url) => (url.includes("tracker-weekly") ? 0 : 1));
  const r = await missed(env, now);
  assert.ok(r.misses.length >= 1 && r.misses.every((m) => m.includes("tracker-weekly")), r.misses.join("\n"));
  assert.ok(r.misses.some((m) => m.startsWith("tracker-weekly ")));
});

test("missed.mjs reports a GitHub error as a problem, not as fine", async () => {
  const { missed } = await import("./missed.mjs");
  globalThis.fetch = async () => new Response("bad credentials", { status: 401 });
  const r = await missed(env, at("2026-12-09T23:40:00Z"));
  assert.ok(r.errors.length > 0 && r.errors[0].includes("401"));
});


test("a scheduled job counts only [scheduled] runs (or runs from before the marker); other jobs count any run", async () => {
  const { startedSince, MARKED_SINCE } = await import("./worker.js");
  const sched = JOBS.find((j) => j.id === "tracker-weekly");
  const refresh = JOBS.find((j) => j.id === "fr-mirror");
  const reply = (runs) => { globalThis.fetch = async () => new Response(JSON.stringify({ total_count: runs.length, workflow_runs: runs }), { status: 200 }); };
  const after = new Date(MARKED_SINCE + 86_400_000).toISOString();
  const before = new Date(MARKED_SINCE - 3_600_000).toISOString();
  reply([{ display_title: "Weekly tracker emails", created_at: after }]);              // a manual test run
  assert.equal(await startedSince(env, sched, MARKED_SINCE), false);
  assert.equal(await startedSince(env, refresh, MARKED_SINCE), true);
  reply([{ display_title: "Weekly tracker emails [scheduled]", created_at: after }]);
  assert.equal(await startedSince(env, sched, MARKED_SINCE), true);
  reply([{ display_title: "Weekly tracker emails", created_at: before }]);             // before the run-name existed
  assert.equal(await startedSince(env, sched, MARKED_SINCE - 7_200_000), true);
});
