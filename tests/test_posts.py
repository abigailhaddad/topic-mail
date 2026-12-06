"""topic_mail.posts reproduces every pipeline's posts byte for byte.

fixtures/real_posts/: the committed posts on main (2026-11-29) of congress-ai-weekly (b68f4ea) and federal-register
(9c9a42d), the only repos with posts committed so far (all example editions). Each is read back and rewritten.
fixtures/posts/<repo>.md: the output of that repo's own posts.write_post (main, 2026-11-29) for the inputs in
fixtures/posts/inputs.json, made by running its code. One file per repo; -example for the repos that write
`example: true`. Monthly topics (opm, sf133, usaspending) use week = the 1st of the month.
"""
import datetime as dt
import json
from pathlib import Path

import pytest

from topic_mail import posts

FIX = Path(__file__).parent / "fixtures"
REAL = sorted((FIX / "real_posts").glob("*/*.md"))
INPUTS = json.loads((FIX / "posts" / "inputs.json").read_text(encoding="utf-8"))
GOLDEN = sorted((FIX / "posts").glob("*.md"))


@pytest.mark.parametrize("path", REAL, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_committed_posts_round_trip_byte_for_byte(path, tmp_path):
    meta, body = posts.read_post(path)
    out = posts.write_post(tmp_path, meta["topic"], meta["slug"], meta["week"], meta["subject"], body,
                           sent_at=meta["sent_at"], example=meta.get("example") == "true")
    assert out == tmp_path / "posts" / path.parent.name / path.name
    assert out.read_bytes() == path.read_bytes()


def test_there_are_committed_posts_of_both_repos():
    assert {p.parent.name.split("-")[0] for p in REAL} == {"congress", "fr"}
    assert len(REAL) == 10


@pytest.mark.parametrize("path", GOLDEN, ids=lambda p: p.stem)
def test_each_repos_write_post_output_byte_for_byte(path, tmp_path):
    repo = path.stem.removesuffix("-example")
    slug, tag, week = INPUTS["repos"][repo]
    out = posts.write_post(tmp_path, tag, slug, week, INPUTS["subject"], INPUTS["body"], sent_at=INPUTS["sent_at"],
                           example=path.stem.endswith("-example"))
    assert out.read_bytes() == path.read_bytes()


def test_every_variant_has_a_golden():
    names = {p.stem for p in GOLDEN}
    assert set(INPUTS["repos"]) <= names
    assert {"congress-ai-weekly-example", "federal-register-example", "data-story-template-example"} <= names
    assert {INPUTS["repos"][r][2] for r in ("opm_ehri_data-1", "sf133-budget-execution", "usaspending")} == {"2026-11-01"}


def test_the_hub_reads_it_back():
    text = posts.format_post('A "tag" é', "s", "2026-11-16", "Subj: “x”", "Body\n\n\n", "2026-11-23T15:00:00Z", example=True)
    meta, body = posts.parse_front_matter(text)
    assert meta == {"topic": 'A "tag" é', "slug": "s", "week": "2026-11-16", "subject": "Subj: “x”",
                    "sent_at": "2026-11-23T15:00:00Z", "example": "true"}
    assert body == "Body\n"


def test_sent_at_defaults_to_now_utc(tmp_path):
    p = posts.write_post(tmp_path, "T", "s", "2026-11-16", "S", "B")
    sent = posts.read_post(p)[0]["sent_at"]
    t = dt.datetime.fromisoformat(sent.replace("Z", "+00:00"))
    assert sent.endswith("Z") and abs((dt.datetime.now(dt.timezone.utc) - t).total_seconds()) < 60


def test_was_sent():
    for s in ("about_to_send", "scheduled", "sent", "in_flight", "imported"):
        assert posts.was_sent({"status": s})
    assert posts.was_sent({"action": "skipped: already sent or scheduled", "status": "paused"})
    assert not posts.was_sent({"status": "draft", "action": "created draft"})
    assert not posts.was_sent({"action": "dry-run: nothing written", "status": None})
    assert not posts.was_sent({})


def test_edition_helpers(tmp_path):
    assert posts.posted_weeks(tmp_path, "s") == [] and posts.last_sent_at(tmp_path, "s") is None
    posts.write_post(tmp_path, "T", "s", "2026-10-01", "S", "B", sent_at="2026-10-02T00:00:00Z")
    posts.write_post(tmp_path, "T", "s", "2026-11-01", "S", "B", sent_at="2026-11-02T12:00:00Z")
    posts.write_post(tmp_path, "T", "s", "2026-11-16", "S", "B", sent_at="2026-11-23T15:00:00Z")
    (tmp_path / "posts" / "s" / ".gitkeep").write_text("")
    assert posts.posted_weeks(tmp_path, "s") == ["2026-10-01", "2026-11-01", "2026-11-16"]
    assert posts.posted_weeks(tmp_path, "s", monthly=True) == ["2026-10-01", "2026-11-01"]
    assert posts.has_post(tmp_path, "s", "2026-11-01") and not posts.has_post(tmp_path, "s", "2026-12-01")
    assert posts.last_sent_at(tmp_path, "s") == dt.datetime(2026, 11, 23, 15, tzinfo=dt.timezone.utc)
    assert posts.monday(dt.date(2026, 11, 22)) == "2026-11-16" and posts.monday(dt.date(2026, 11, 16)) == "2026-11-16"
    assert posts.monthly_week(dt.date(2026, 11, 30)) == "2026-11-01"


def test_parse_errors_match_the_hub():
    for bad in ("no fence\n", "---\ntopic: x\n", "---\nnot a pair\n---\nb", "---\na: 1\na: 2\n---\nb", '---\na: "x\n---\nb'):
        with pytest.raises(posts.PostError):
            posts.parse_front_matter(bad)


def test_a_sent_post_is_never_overwritten(tmp_path):
    # 2026-11-29: a rerun after "skipped: already sent" counts as sent; it must not replace what readers got
    p = posts.write_post(tmp_path, "T", "s", "2026-11-16", "Sent subject", "What readers got\n", sent_at="2026-11-17T14:00:00Z")
    before = p.read_bytes()
    assert posts.write_post(tmp_path, "T", "s", "2026-11-16", "New subject", "Regenerated\n") == p
    assert posts.write_post(tmp_path, "T", "s", "2026-11-16", "Ex", "Example\n", example=True) == p
    assert p.read_bytes() == before


def test_an_example_post_is_replaced_by_the_real_send_or_a_newer_example(tmp_path):
    p = posts.write_post(tmp_path, "T", "s", "2026-11-16", "Ex", "Old example\n", example=True)
    posts.write_post(tmp_path, "T", "s", "2026-11-16", "Ex", "New example\n", example=True)
    assert posts.read_post(p)[1] == "New example\n"
    posts.write_post(tmp_path, "T", "s", "2026-11-16", "Real", "Sent body\n")
    meta, body = posts.read_post(p)
    assert body == "Sent body\n" and "example" not in meta


def test_sent_copy_uses_buttondowns_copy_on_a_rerun():
    from topic_mail.posts import sent_copy
    skipped = {"action": "skipped: already sent or scheduled", "subject": "sent s", "body": "sent b",
               "publish_date": "2026-11-30T09:00:05-05:00"}
    assert sent_copy(skipped, "new s", "new b") == ("sent s", "sent b", "2026-11-30T14:00:05Z")
    s, b, when = sent_copy({"action": "created draft, then about_to_send"}, "new s", "new b")
    assert (s, b) == ("new s", "new b") and when.endswith("Z")


def test_sent_statuses_are_sends_one_list():
    from topic_mail import core, posts
    assert posts.SENT is core.DONE and "imported" in core.DONE and "errored" not in core.DONE
