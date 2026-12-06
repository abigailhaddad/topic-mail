# newsletter-cron

A Cloudflare Worker that starts the Federal Data Stories pipelines' scheduled runs on time.

GitHub's `schedule:` trigger started these runs 9 to 13 hours late in late November 2026, and sometimes not at all:
the Monday Nov 30 14:00 UTC Federal Register run never started. Cloudflare's cron triggers fire on time, so this
Worker calls GitHub's [workflow_dispatch API](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)
at each run's time instead. The J&A collection (federal-ja-documents) has its own Worker of the same kind,
`federal-ja-cron-trigger`, and is not in this one.

## How a dispatch acts as the scheduled run

Each workflow has a `scheduled` input (boolean, default false). The Worker passes `scheduled: "true"`, and the
workflow treats that dispatch exactly as it treats its scheduled run. Every place that tested
`github.event_name == 'schedule'` also accepts the input, and topic-mail's send-mode action and notify workflow take
it too (`scheduled: ${{ inputs.scheduled }}`). So the dispatch sends when `SEND_ENABLED` is `"true"` and drafts
otherwise, just as the schedule did. A plain manual dispatch is unchanged: a dry run or draft unless told otherwise.
Tracker's retry also passes `retry: "true"`, which adds `--skip-if-sent`.

Two tries, then stop (owner, 2026-12-05): every newsletter has its main run and exactly one retry a few hours later. A run that sent makes the retry exit before any model call (each repo's rerun guard); a held run gets one more try, and after that a held week waits for a manual run. Each new `*-retry` job is off until its repo's guard is merged, since the Worker dispatches main. federal-ja-documents runs hourly and caps its own held retries at two per day.

Workflows whose dispatch was already the same as their scheduled run get no inputs: the data refreshes and the hub
deploy.

## Times

All times are US Eastern, year-round. Cloudflare crons are UTC only, so the Worker has one trigger that fires every
minute (`* * * * *`). Each minute it works out the America/New_York local time and dispatches every enabled job whose
`et` cron expression matches. Daylight saving time needs no second table. One trigger also stays inside the Free
plan's limit of 5 cron triggers per account.

The table is `JOBS` in `worker.js`:

| Job | Repository / workflow | Eastern time | Inputs | On |
|---|---|---|---|---|
| rfp-weekly | federal-solicitations / weekly.yml | Mon 5:00 am | scheduled | yes |
| rfp-retry | federal-solicitations / weekly.yml | Mon 11:30 am | scheduled | after #6 merges |
| cba-refresh | opm-cba-archive / weekly.yml | Mon 6:17 am | scheduled | yes |
| eeoc-weekly | eeoc-digest / weekly.yml | Mon 7:00 am | scheduled | yes |
| eeoc-retry | eeoc-digest / weekly.yml | Mon 9:30 am | scheduled | after #3 merges |
| fr-weekly | federal-register / fr-ai-weekly.yml | Mon 9:00 am | scheduled | yes |
| fr-retry | federal-register / fr-ai-weekly.yml | Mon 11:30 am | scheduled | after #24 merges |
| usajobs-weekly | usajobs-weekly / weekly.yml | Tue 9:00 am | scheduled | yes |
| usajobs-retry | usajobs-weekly / weekly.yml | Tue 11:30 am | scheduled | after #5 merges |
| congress-weekly | congress-ai-weekly / weekly.yml | Wed 7:00 am | scheduled | yes |
| congress-retry | congress-ai-weekly / weekly.yml | Wed 9:30 am | scheduled | after #2 merges |
| tracker-weekly | tracker-weekly / weekly.yml | Wed 7:00 am | scheduled | yes |
| oira-refresh | oira-meetings / refresh.yml | Wed 8:00 am | none | yes |
| cba-email | opm-cba-archive / cba_digest.yml | Wed 9:00 am | scheduled | yes |
| tracker-retry | tracker-weekly / weekly.yml | Wed 9:30 am | scheduled, retry | yes |
| dod-weekly | dod / weekly_email.yml | Thu 9:00 am | scheduled | yes |
| oira-email | oira-meetings / oira_digest.yml | Thu 9:00 am | scheduled | yes |
| regs-weekly | reg-comments-weekly / weekly.yml | Thu 9:00 am | scheduled | yes |
| regs-retry | reg-comments-weekly / weekly.yml | Fri 9:00 am | scheduled | yes |
| boards-weekly | boards-weekly / weekly.yml | Fri 9:00 am | scheduled | yes |
| boards-retry | boards-weekly / weekly.yml | Fri 11:30 am | scheduled | after #9 merges |
| usaspending-refresh | usaspending / refresh.yml | daily 4:23 am | none | yes |
| ota-daily | ota-watch / weekly.yml | daily 7:00 am | scheduled | yes |
| ota-retry | ota-watch / weekly.yml | Mon 9:30 am | scheduled | after #12 merges |
| fr-mirror | federal-register / mirror-daily.yml | daily 8:00 am | none | yes |
| usaspending-email | usaspending / usaspending_digest.yml | daily 10:47 am | scheduled | yes |
| opm-email | opm_ehri_data-1 / opm_digest.yml | daily 11:30 am | scheduled | yes |
| dod-scrape | dod / daily.yml | daily 4:00 pm | none | yes |
| opm-email-late | opm_ehri_data-1 / opm_digest.yml | 5:30 pm, days 1-10 | scheduled | yes |
| hub-deploy | data-stories / deploy.yml | daily 6:15 pm | none | yes |

None of these workflows has a GitHub `schedule:` trigger any more (removed 2026-12-01), so this Worker is the only
thing that starts them on time. A job with `enabled: false` is neither dispatched nor watched: use it only for a
workflow whose `main` lacks the `scheduled` input (a dispatch without it runs as a manual dry run).

Not in the table: the Federal Register mirror backfill (`mirror-backfill.yml`, every 6 hours on GitHub's schedule; its timing doesn't matter);
Impact-Map's `daily_check.yml`, disabled in the opm_ehri_data-1 fork; and the J&A workflows.

## Watchdog

At minute 50 of every hour the Worker looks back two hours. For each enabled job that was due 5 to 120 minutes
earlier, it asks GitHub for runs of that workflow created at or after the due time
(`GET /repos/{owner}/{repo}/actions/workflows/{file}/runs?created=>=<due>`). If there are none, it dispatches the
job once more and logs `watchdog: no run of <job> since <time>; dispatching again`. Each due time falls in two
watchdog passes, so a run is dispatched at most three times in all. A repeat doesn't send an email twice: topic-mail
never sends an edition twice.

Any run counts, whatever started it, so a manual test run after the due time also satisfies the check.

## Secret

`GITHUB_TOKEN`: a fine-grained personal access token with **Actions: Read and write** (nothing else) on every
repository in the table, including the private ones (eeoc-digest). It is not in this repository. Set it with:

```bash
npx wrangler secret put GITHUB_TOKEN --name newsletter-cron
```

Without the secret the Worker logs one line a minute and calls nothing.

## Deploy, test, logs

```bash
cd cron-trigger
node --test worker.test.mjs          # GitHub faked; also runs in this repo's Tests workflow
npx --yes wrangler@4.42.0 deploy     # run `npx wrangler whoami` first: the owner's personal account
npx wrangler tail newsletter-cron    # live logs; also in the dashboard (observability is on)
```

A failed dispatch makes that minute's invocation throw, so it shows as an error in the Cloudflare dashboard.

## Adding a pipeline

1. In its workflow, add the `scheduled` input and accept it wherever the workflow tests the event (see any of the
   repositories above, or data-story-template).
2. Add a row to `JOBS` with its Eastern time, then run the tests and deploy.
3. Once a dispatched run has been checked, remove the workflow's `schedule:` trigger.
