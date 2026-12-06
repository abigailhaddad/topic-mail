# topic-mail

Sends one topic of a Buttondown newsletter. One newsletter (Federal Data Stories) carries several
topics; each topic is a tag that subscribers can turn on or off in their Buttondown portal. An email
sent with topic-mail goes only to subscribers with that topic's tag.

```bash
pip install "topic-mail @ git+https://github.com/abigailhaddad/topic-mail"
```

```python
from topic_mail import send

send("RFP Watch", "RFP Watch: week of Nov 30", markdown_body, edition="2026-11-30", mode="send")
```

The key comes from `BUTTONDOWN_API_KEY` (or `api_key=`) and is never printed.

## Modes

- `dry-run`: looks up the topic and checks for an earlier send. Writes nothing.
- `draft`: saves the email as a draft, filtered to the topic. `preview_to=["you@example.com"]` also
  emails a test copy to those addresses only.
- `send`: saves and checks the draft, then sends it. With `publish_date`, it's scheduled instead.
  An edition ending in `-example` is never sent.

## What it checks

- The topic must match exactly one tag. An unknown topic is an error, because an email with no
  filter would go to the whole list.
- The body must not start with `---`, and every Markdown list must start after a blank line (or a heading). Buttondown's
  renderer folds a list sitting directly under a text line, such as an italic sub-heading, into that paragraph.
  `send()` refuses such a body in every mode, dry-run included; `checks.list_problems(body)` is the same check for a
  repo's own tests.
- An edition is sent once. Every email carries `topic` and `edition` in its metadata, and a second
  call for the same pair does nothing if the first was sent or scheduled. If it's still a draft,
  the draft is updated instead of duplicated.
- The email is always created as a draft first, read back, and sent only if Buttondown stored
  exactly the topic filter and metadata.
- A create or send that fails with a network error or a 5xx isn't retried, since it may have gone
  through. Rerunning is safe, because the edition check finds it.
- An email for the edition whose status is neither sent/sending nor a draft (`errored`, or a status Buttondown adds
  later) stops the run with an error and sends nothing (owner, 2026-12-05: hold and alert). It may have reached some
  subscribers; look at it in Buttondown, then delete it or mark it sent before rerunning.

## Adding a topic

1. In Buttondown, under Subscribers → Tags, create a tag named for the topic. Turn on
   "Subscribers can edit" and write a public description; subscribers see both in their portal.
2. Call `send()` with that name.
3. On the topic's own site, add the sign-up form with a hidden tag:

```html
<form action="https://buttondown.com/api/emails/embed-subscribe/abigailhaddad" method="post">
  <input type="email" name="email" required placeholder="you@example.com">
  <input type="hidden" name="embed" value="1">
  <input type="hidden" name="tag" value="RFP Watch">
  <button type="submit">Subscribe</button>
</form>
```

Buttondown's own subscribe page signs people up with no topic. Point subscribe links at a form
like this one instead.

## Shared pieces for the pipelines

Each Federal Data Stories pipeline repo used to carry its own copy of these. Pin topic-mail by commit, in both
`pyproject.toml` and the workflow `uses:` lines.

### Model calls: `topic_mail.LLMCheck`

The rule (2026-12-06): a send never goes out when the run's model calls didn't all work. Any call that still fails
after its own retries holds the send, whatever it was for (picks, summaries, an opening, a subject line), and so do
a missing `ANTHROPIC_API_KEY`. So does a spend or cost cap that leaves items unread (2026-12-05): record each with
`llm.capped(what, why)`; a pipeline that keeps hitting its cap needs a higher cap, not a thinner email. A sentence the
pipeline's own checks reject is not a failure.

Revised 2026-12-05: hold when our side breaks (no key, an API call failing after retries, e.g. a key out of credit; a
cap), when a whole source can't be read (`llm.source_down(what, why)`), or when more than half of the run's items
fail one by one. One item that breaks on the government or mirror side (`llm.item_failed(what, why)`) or one document
the model refuses (`llm.refused(what)`) doesn't hold: it goes out as a plain line and `llm.notes` lists it. Count the
run's items with `llm.items(n)` (`ITEM_FAILURE_SHARE` = 0.5; item failures with no count hold).

Make one `LLMCheck()` per run, record each failure (`llm.failed(what, exc)`, or wrap a call with
`llm.call(what, fn, ..., fallback=...)`), and pass it to `send(..., llm=llm)`. With mode `send` and any
`llm.problems`, send() saves the draft and raises `HeldSend`; catch it and return `HELD_EXIT`. A week that looks
quiet must check `llm.problems` before skipping the send, since failed calls can make a busy week look empty.

### Quiet weeks: `topic_mail.quiet_exit`

The standard (2026-12-05): a week with nothing to send looks exactly like a source that failed or went stale, so a
pipeline never returns 0 from a quiet week before its own freshness and coverage checks run. Then
`return quiet_exit(problems, label)`: 0 when `problems` is empty, otherwise it prints them and returns `HELD_EXIT` in
every mode, so the run fails and `notify.yml` opens the issue.

### Model call retries: `topic_mail.anthropic_client`

`anthropic_client(**kwargs)` is an `anthropic.Anthropic` that retries what the SDK retries (429, 5xx incl. 529
overloaded, 408/409, connection errors) on a longer schedule: 2, 10, 30, 60, 120 seconds (about 3.7 minutes per
call), or longer when the API's `retry-after` asks (capped at 300 s). A credit balance that's too low and other
client errors fail at once. Every client in a process shares 600 s of waiting (`TOPIC_MAIL_RETRY_BUDGET_S`): in a
real outage the run fails fast after that and holds, instead of waiting on every call. `retry_waited()` says how
much the run used. Needs `anthropic` (the `topic-mail[anthropic]` extra, or the pipeline's own dependency).

### Posts: `topic_mail.posts`

`posts/<slug>/<week>.md`, the files the hub (abigailhaddad/data-stories) reads.

```python
from topic_mail import posts

if posts.was_sent(result):   # result = send(...)
    s, b, when = posts.sent_copy(result, subject, body)   # on a rerun, what Buttondown actually sent
    posts.write_post(ROOT, tag, slug, week, s, b, sent_at=when)
posts.write_post(ROOT, tag, slug, week, subject, body, example=True)     # a published example: `example: true`
```

Use `sent_copy`: when a send went out but the post wasn't committed (a failed push), the rerun gets "skipped: already
sent" and would otherwise write the rebuilt text, which may not be what readers got. A post already written for a sent edition is never overwritten (a rerun leaves what readers got); an example
post is replaced by the real send or a newer example.

`week` is the edition's Monday, or the 1st of the month for a monthly topic (`posts.monday(d)`,
`posts.monthly_week(d)`). Also: `read_post` / `parse_front_matter` (read the way the hub reads them), `post_path`,
`posted_weeks(root, slug, monthly=False)`, `has_post(root, slug, week)` (for topics that never email an edition with
a post again), `last_sent_at(root, slug)`.

### Footer: `topic_mail.footer`

```python
from topic_mail import footer, how_url
footer(how_url("dod"), "https://github.com/abigailhaddad/dod", claude=False)
# [How this is made](https://data-stories.abigailhaddad.com/dod/#how) · [Code](https://github.com/abigailhaddad/dod)
```

`claude=True` (the default) starts the line with "Written with Claude. ". The words are in
`src/topic_mail/text.yaml`. The line goes alone at the end of the body.

### Checks: `topic_mail.checks`

Each returns a list of problems, so a repo's test is one line: `assert not checks.readme_problems(...)`.

- `readme_problems(readme, must_link=[...], allowed_numbers=())`: no model id, dollar amount or number outside
  code, links and the License section; each `must_link` URL appears as a link target; relative links resolve.
- `methods_problems(page, allowed_numbers=(), forbidden=())`: no model id, dollar amount or number outside link
  targets, and none of `forbidden` (use `rule_strings(rule_files)` for strings copied from the rules code).
- `text_in_code_problems(text, code_files, ...)` and `unused_text_keys(text, code_files, ...)`: every reader-facing
  word lives in yaml, once, and every key is used. Options: `min_len`, `whole_under`, `literals`, `ignore` and
  `skip`, `depth`.
- `post_problems(root, {slug: tag}, monthly=())`: the hub's checks on every post, including topic = tag.
- `footer_problems(body, how_url, repo_url, claude)`: the last line is the footer and Claude is named nowhere else.

### Workflows

`.github/actions/send-mode`: picks the email step's arguments from the event, the dispatch inputs, `SEND_ENABLED`
and `PREVIEW_TO`, then runs the command. An exit code of 3 means a held send: the draft is saved and the run fails.

```yaml
      - name: Build the week
        id: send
        uses: abigailhaddad/topic-mail/.github/actions/send-mode@<commit>
        with:
          example: ${{ inputs.example }}
          mode: ${{ inputs.mode }}
          send-enabled: ${{ vars.SEND_ENABLED }}
          run: python -m digest.run ${WEEK:+--week "$WEEK"} --out out   # the arguments are added at the end
```

A scheduled run gets `--mode send` when `SEND_ENABLED` is `true`, and `--mode draft` otherwise. An example dispatch
gets `--mode draft --example --preview-to "$PREVIEW_TO"`. Any other dispatch gets `--mode <mode>`, except one with
`scheduled: ${{ inputs.scheduled }}` true, which gets exactly what the scheduled run gets: the newsletter-cron Worker
(`cron-trigger/`) starts the scheduled runs that way. The inputs in
`action.yml` cover each repo's variations (`scheduled-args`, `example-args`, `skip-if-unconfigured`, `on-held:
continue`, and others).

`.github/workflows/notify.yml` (`workflow_call`): when the run fails or is cancelled, it opens an issue, or comments
on the open one. Example and dry-run dispatches are skipped. The caller example is at the top of the file. It is a
separate job, so it also fires when the main job times out ("cancelled"), which an `if: failure()` step never sees:
every scheduled workflow in every pipeline and mirror repo should use it instead of its own failure step.

Every workflow that can send, or push to git, gets a `concurrency:` group (`group: ${{ github.workflow }}`,
`cancel-in-progress: false`), so a manual run on top of a scheduled one waits instead of racing it.

`.github/workflows/missed-runs.yml` (daily, here): `cron-trigger/missed.mjs` checks that every enabled Worker job got
a run in the last 50 hours and opens an issue here when one didn't. It is the only alert for a Worker that stopped
(expired `GITHUB_TOKEN`, failed deploy); the Worker's own errors show only in the Cloudflare dashboard.

## Tests

```bash
pip install -e ".[test]" && pytest
```

The tests run against a fake Buttondown that checks each request against the API's rules: version
header, filter shape, and the live-send header. They never call the real API. The module was also
checked against the real API on 2026-11-27 by creating, reading back, updating, and deleting a
draft.
