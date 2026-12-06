"""posts/<slug>/<week>.md: each sent edition, saved for the Federal Data Stories hub
(abigailhaddad/data-stories, src/data_stories/build.py), which reads these folders.

A post is front matter, then the body exactly as emailed:

    ---
    topic: "<Buttondown tag>"
    slug: <slug>
    week: <YYYY-MM-DD>
    subject: "<subject>"
    sent_at: <YYYY-MM-DDTHH:MM:SSZ>
    example: true            (only for an example edition, never emailed)
    ---
    <body, with exactly one trailing newline>

topic and subject are JSON strings (json.dumps, non-ASCII kept as is), which is what the hub's reader expects.
The hub requires topic to be the Buttondown tag of the topic that owns the slug, week to be the file name, and
week to be a Monday, or the 1st of the month for a monthly topic (monthly_week()).

Only real sends are saved: not dry runs, drafts or examples (unless example=True, which the hub shows as an
example). was_sent() says whether topic-mail's result counts as sent.

Some topics never email the same edition twice once it has a post (usaspending, sf133, OPM: "a release with a
post is never emailed again"); has_post() and posted_weeks() are for that.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from .core import DONE as SENT   # one list of "sent or sending" statuses, shared with send()
REQUIRED = ("topic", "slug", "week", "subject", "sent_at")
FILE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.md$")


class PostError(ValueError):
    pass


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def post_path(root: Path, slug: str, week: str) -> Path:
    return Path(root) / "posts" / slug / f"{week}.md"


def format_post(topic: str, slug: str, week: str, subject: str, body: str, sent_at: str,
                example: bool = False) -> str:
    """The file's text. The body keeps everything but trailing newlines, then gets exactly one."""
    front = "\n".join([
        "---",
        f"topic: {json.dumps(topic, ensure_ascii=False)}",
        f"slug: {slug}",
        f"week: {week}",
        f"subject: {json.dumps(subject, ensure_ascii=False)}",
        f"sent_at: {sent_at}",
        *(["example: true"] if example else []),
        "---",
    ])
    return front + "\n" + body.rstrip("\n") + "\n"


def write_post(root: Path, topic: str, slug: str, week: str, subject: str, body: str,
               sent_at: str | None = None, example: bool = False) -> Path:
    """Write posts/<slug>/<week>.md under root and return its path. sent_at defaults to now (UTC, ...Z).
    week is a string: the edition's Monday, or for a monthly topic the 1st of the month (monthly_week()).
    A post that is already there for a sent edition (no example: true) is kept as it is: it is what readers got,
    and a rerun ("skipped: already sent") would otherwise replace it with text nobody was emailed. An example
    post is replaced, by the real send or a newer example."""
    path = post_path(root, slug, week)
    if path.exists() and not _is_example(path):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(format_post(topic, slug, week, subject, body, sent_at or now_utc(), example), encoding="utf-8")
    return path


def _is_example(path: Path) -> bool:
    try:
        meta, _ = parse_front_matter(path.read_text(encoding="utf-8"))
    except PostError:
        return False   # unreadable: keep it and let the post checks report it
    return meta.get("example", "false").strip().lower() == "true"


def sent_copy(result: dict, subject: str, body: str) -> tuple[str, str, str]:
    """(subject, body, sent_at) for a post: when send() skipped an edition that was already sent, what Buttondown
    has (a rerun rebuilds the text, which may differ from what went out); otherwise the text just sent and now.
    Use it for every write_post after a send, so the archive shows what readers got."""
    if str(result.get("action", "")).startswith("skipped: already sent") and result.get("body"):
        when = result.get("publish_date") or now_utc()
        try:
            when = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(dt.timezone.utc) \
                .strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            when = now_utc()
        return result.get("subject") or subject, result["body"], when
    return subject, body, now_utc()


def was_sent(result: dict) -> bool:
    """topic-mail's send() result: true when Buttondown has it sent or scheduled (or it already was)."""
    return (result.get("status") in SENT) or str(result.get("action", "")).startswith("skipped: already sent")


# ---------- reading ----------

def parse_front_matter(text: str) -> tuple[dict, str]:
    """(front matter, body), read the way the hub reads it: `key: value` lines between --- fences; a value in
    double quotes is a JSON string, anything else is taken as is."""
    text = text.lstrip("﻿").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        raise PostError("does not start with a --- front-matter line")
    end = text.find("\n---\n", 3)
    if end < 0:
        raise PostError("front matter has no closing --- line")
    meta: dict[str, str] = {}
    for line in text[4:end].split("\n"):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise PostError(f"front-matter line is not key: value: {line!r}")
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if k in meta:
            raise PostError(f"front-matter key {k!r} appears twice")
        if v.startswith('"'):
            try:
                v = json.loads(v)
            except json.JSONDecodeError as exc:
                raise PostError(f"{k}: quoted value is not a valid JSON string: {exc}") from None
            if not isinstance(v, str):
                raise PostError(f"{k}: quoted value is not a string")
        meta[k] = v
    return meta, text[end + 5:]


def read_post(path: Path) -> tuple[dict, str]:
    return parse_front_matter(Path(path).read_text(encoding="utf-8"))


def posted_weeks(root: Path, slug: str, monthly: bool = False) -> list[str]:
    """The week (file name, YYYY-MM-DD) of every post under posts/<slug>/, oldest first. monthly=True keeps only
    1st-of-the-month files."""
    d = Path(root) / "posts" / slug
    pattern = "????-??-01.md" if monthly else "????-??-??.md"
    return sorted(p.stem for p in d.glob(pattern)) if d.is_dir() else []


def has_post(root: Path, slug: str, week: str) -> bool:
    """True when this edition already has a post, so it was sent: a topic that never re-sends an edition
    checks this before sending."""
    return post_path(root, slug, week).is_file()


def last_sent_at(root: Path, slug: str) -> dt.datetime | None:
    """sent_at of the newest post (by week) that has one, or None."""
    for week in reversed(posted_weeks(root, slug)):
        m = re.search(r"^sent_at:\s*(\S+)\s*$", post_path(root, slug, week).read_text(encoding="utf-8"), re.M)
        if m:
            return dt.datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
    return None


# ---------- week labels ----------

def monday(d: dt.date) -> str:
    """The Monday of d's week, as YYYY-MM-DD (a weekly topic's week)."""
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def monthly_week(d: dt.date) -> str:
    """The 1st of d's month, as YYYY-MM-DD (a monthly topic's week)."""
    return d.replace(day=1).isoformat()
