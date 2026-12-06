"""Send one topic's edition through Buttondown.

One Buttondown newsletter carries several topics. Each topic is a subscriber-editable tag,
and an edition goes only to subscribers with that tag, through the email's `filters` field
(subscriber.tags contains <tag id>). Checked against https://api.buttondown.com/v1/openapi.json
on 2026-11-27.

What send() does, in order:

1. Looks up the topic's tag by exact name. An unknown topic is an error: an email with no
   filter would go to the whole list.
2. Looks for an email already made for this topic and edition (metadata topic + edition).
   If one was sent or scheduled, it does nothing (the result carries what Buttondown has: subject, body,
   publish_date, so a post written afterwards matches what was emailed). If a draft exists, it reuses it.
   Any other status (errored, or one not known here) is an error: nothing is sent, and the run fails.
3. Saves the email as a draft with the tag filter, then reads it back and checks that
   Buttondown stored exactly that filter and metadata. Nothing has been sent yet.
4. preview_to: emails a test copy of the draft to those addresses only.
5. mode="send": switches the checked draft to about_to_send (or scheduled, with publish_date).

A POST or the final PATCH is never retried after a network error or a 5xx: it may have
gone through, and a retry could send twice. Rerunning is safe, because step 2 finds it.
The API key is never printed.
"""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

from . import checks

API = "https://api.buttondown.com/v1"
API_VERSION = "2026-04-01"
MODES = ("dry-run", "draft", "send")
# Statuses that mean Buttondown has sent the email, is sending it, or will send it: a rerun does nothing. "draft" is
# reused. ANY other status (errored, or one Buttondown adds later) stops the run with an error, which opens the
# failure issue: an errored email may have reached some subscribers, so neither resending nor skipping is safe
# without a person looking (owner, 2026-12-05: "hold and alert"). posts.SENT is this same set.
DONE = frozenset({"about_to_send", "scheduled", "in_flight", "sent", "partially_sent", "resending", "throttled",
                  "paused", "imported"})
LOOKBACK_DAYS = 45


class HeldSend(RuntimeError):
    """send() saved a draft instead of sending, because the run's model calls didn't all work (llm.LLMCheck).
    .result is send()'s result for the draft; .problems says why. Catch it and return HELD_EXIT."""

    def __init__(self, problems: list[str], result: dict):
        super().__init__("NOT SENDING, draft saved instead: " + " | ".join(problems))
        self.problems, self.result = problems, result


class TopicMailError(RuntimeError):
    pass


def _key(api_key: str | None) -> str:
    key = api_key or os.environ.get("BUTTONDOWN_API_KEY")
    if not key:
        raise TopicMailError("BUTTONDOWN_API_KEY is not set")
    return key


def _headers(key: str, live: bool = False) -> dict:
    h = {"Authorization": f"Token {key}", "X-API-Version": API_VERSION,
         "Content-Type": "application/json", "User-Agent": "topic-mail"}
    if live:
        h["X-Buttondown-Live-Dangerously"] = "true"
    return h


def _err(r) -> str:
    try:
        j = r.json()
        detail, code = (j.get("detail"), j.get("code")) if isinstance(j, dict) else (j, None)
    except ValueError:
        detail, code = r.text[:300], None
    return f"HTTP {r.status_code}" + (f" {code}" if code else "") + f": {str(detail)[:500]}"


def _get(key: str, url: str, params: dict | None = None) -> dict:
    """GET with retries: reading can't send anything."""
    last = None
    for i in range(4):
        try:
            r = requests.get(url, headers=_headers(key), params=params, timeout=60)
        except requests.RequestException as exc:
            last = type(exc).__name__
            time.sleep(3 * (i + 1))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            last = _err(r)
            time.sleep(min(int(r.headers.get("Retry-After") or 0) or 3 * (i + 1), 60))
            continue
        if r.status_code != 200:
            raise TopicMailError(f"Buttondown GET {url} failed: {_err(r)}")
        return r.json()
    raise TopicMailError(f"Buttondown GET {url} failed after retries: {last}")


def _write(key: str, method: str, url: str, payload: dict, live: bool = False, ok=(200, 201)) -> dict:
    """POST/PATCH. Retries only a 429, where Buttondown did nothing."""
    for _ in range(4):
        try:
            r = requests.request(method, url, json=payload, headers=_headers(key, live), timeout=60)
        except requests.RequestException as exc:
            raise TopicMailError(f"Buttondown {method} {url} failed ({type(exc).__name__}). It may have gone "
                                 "through: check the Buttondown dashboard, then rerun (reruns are safe).") from None
        if r.status_code == 429:
            time.sleep(min(int(r.headers.get("Retry-After") or 0) or 10, 60))
            continue
        if r.status_code not in ok:
            raise TopicMailError(f"Buttondown {method} {url} refused: {_err(r)}")
        return r.json() if r.content else {}
    raise TopicMailError(f"Buttondown {method} {url}: still rate-limited after retries")


def _pages(key: str, url: str, params: dict | None = None):
    while url:
        j = _get(key, url, params)
        yield from j.get("results") or []
        url, params = j.get("next"), None


def topic_tag_id(topic: str, api_key: str | None = None) -> str:
    """The tag id for a topic name, matched exactly."""
    key = _key(api_key)
    found = [t for t in _pages(key, f"{API}/tags", {"page_size": 100}) if t.get("name") == topic]
    if len(found) != 1:
        raise TopicMailError(f"topic {topic!r}: expected exactly one Buttondown tag with that name, found "
                             f"{len(found)}. Create it (subscriber-editable) before sending.")
    return found[0]["id"]


def find_edition(topic: str, edition: str, api_key: str | None = None) -> list[dict]:
    """Emails made for this topic and edition in the last LOOKBACK_DAYS days, any status but deleted."""
    key = _key(api_key)
    start = (datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    out = []
    for e in _pages(key, f"{API}/emails", {"creation_date__start": start, "ordering": "-creation_date"}):
        md = e.get("metadata") or {}
        if md.get("topic") == topic and md.get("edition") == edition and e.get("status") != "deleted":
            out.append(e)
    return out


def _filters(tag_id: str) -> dict:
    return {"predicate": "and", "groups": [],
            "filters": [{"field": "subscriber.tags", "operator": "contains", "value": tag_id}]}


def _check_stored(email: dict, tag_id: str, topic: str, edition: str) -> None:
    f = email.get("filters") or {}
    leaves = f.get("filters") or []
    ok = (f.get("predicate") == "and" and not f.get("groups") and len(leaves) == 1
          and leaves[0].get("field") == "subscriber.tags" and leaves[0].get("operator") == "contains"
          and leaves[0].get("value") == tag_id)
    if not ok:
        raise TopicMailError(f"draft {email.get('id')} came back without the {topic!r} filter "
                             f"(got {f!r}); nothing was sent")
    md = email.get("metadata") or {}
    if md.get("topic") != topic or md.get("edition") != edition:
        raise TopicMailError(f"draft {email.get('id')} came back with metadata {md!r}; nothing was sent")


def send(topic: str, subject: str, body: str, edition: str, *, mode: str = "draft",
         publish_date: str | None = None, preview_to: list[str] | None = None,
         api_key: str | None = None, llm=None) -> dict:
    """Make (and with mode="send", send) one topic's edition. Returns a dict with action,
    id, status, url.

    topic: the tag name, e.g. "RFP Watch".
    edition: unique per topic, e.g. "2026-11-30"; a second call with the same pair never sends twice.
    mode: "dry-run" (reads only), "draft" (saves a checked draft), "send".
    publish_date: ISO datetime; with mode="send" the email is scheduled for then.
    preview_to: addresses that get a test copy of the draft (Buttondown's send-draft).
    llm: the run's llm.LLMCheck. With mode="send" and any llm.problems, the draft is saved and HeldSend is raised
    instead of sending. Pass it whenever the pipeline calls a model.
    """
    if mode not in MODES:
        raise TopicMailError(f"mode must be one of {MODES}, not {mode!r}")
    if not edition:
        raise TopicMailError("edition is required: it's what stops a second send")
    if mode == "send" and edition.endswith("-example"):
        raise TopicMailError(f"edition {edition!r} is an example: examples are drafts and test copies, never sent")
    if body.lstrip().startswith("---"):
        raise TopicMailError("body starts with '---', which Buttondown reads as frontmatter")
    problems = checks.list_problems(body)
    if problems:
        raise TopicMailError("body has a list Buttondown would fold into the paragraph above it (add a blank line "
                             "before the list):\n" + "\n".join(problems))
    held = list(llm.problems) if (llm is not None and mode == "send") else []
    if held:
        print("NOT SENDING: " + " | ".join(held), file=sys.stderr)
        result = send(topic, subject, body, edition, mode="draft", publish_date=publish_date, api_key=api_key)
        raise HeldSend(held, result)
    key = _key(api_key)
    tag_id = topic_tag_id(topic, key)
    existing = find_edition(topic, edition, key)
    done = [e for e in existing if e.get("status") in DONE]
    if done:
        e = done[0]
        return {"action": "skipped: already sent or scheduled", "id": e.get("id"), "status": e.get("status"),
                "url": e.get("absolute_url"), "subject": e.get("subject"), "body": e.get("body"),
                "publish_date": e.get("publish_date")}
    odd = [e for e in existing if e.get("status") != "draft"]
    if odd:
        raise TopicMailError(
            f"{topic!r} {edition}: Buttondown has email {odd[0].get('id')} with status {odd[0].get('status')!r}, "
            "which is neither sent nor a draft. It may have reached some subscribers, so nothing was sent or "
            "resent. Look at it in Buttondown; delete it (or mark it sent) before rerunning.")
    drafts = [e for e in existing if e.get("status") == "draft"]
    payload = {"subject": subject, "body": body, "status": "draft", "filters": _filters(tag_id),
               "metadata": {"topic": topic, "edition": edition, "sent_by": "topic-mail"}}
    if mode == "dry-run":
        return {"action": "dry-run: nothing written", "id": drafts[0]["id"] if drafts else None,
                "status": None, "url": None, "tag_id": tag_id, "payload": payload}

    if drafts:
        email = _write(key, "PATCH", f"{API}/emails/{drafts[0]['id']}", payload)
        action = "updated existing draft"
    else:
        email = _write(key, "POST", f"{API}/emails", payload, ok=(201,))
        action = "created draft"
    email = _get(key, f"{API}/emails/{email['id']}")
    _check_stored(email, tag_id, topic, edition)

    if preview_to:
        _write(key, "POST", f"{API}/emails/{email['id']}/send-draft", {"recipients": list(preview_to)})
        action += f", preview sent to {len(preview_to)} address(es)"
    if mode == "draft":
        return {"action": action, "id": email["id"], "status": email.get("status"), "url": email.get("absolute_url")}

    final = {"status": "scheduled", "publish_date": publish_date} if publish_date else {"status": "about_to_send"}
    sent = _write(key, "PATCH", f"{API}/emails/{email['id']}", final, live=True)
    return {"action": action + ", then " + final["status"], "id": email["id"],
            "status": sent.get("status"), "url": sent.get("absolute_url") or email.get("absolute_url")}
