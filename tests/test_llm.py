"""LLMCheck, and send() holding when the run's model calls didn't all work."""
import pytest

import topic_mail.core as tm
from topic_mail import HELD_EXIT, HeldSend, LLMCheck
from test_send import bd  # noqa: F401  (the fake Buttondown fixture)

BODY = "Hello.\n\n- one\n- two\n"


def test_missing_key_is_a_problem(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    c = LLMCheck()
    assert c.missing_key and not c.available and c.problems == ["no ANTHROPIC_API_KEY"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "   ")
    assert LLMCheck().missing_key                          # blank counts as missing
    assert LLMCheck(required=False).problems == []          # optional by design: no key, no calls, no problem


def test_call_records_failures_and_returns_fallback(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = LLMCheck()
    assert c.call("subject", lambda: "Big week") == "Big week" and c.problems == []
    def boom():
        raise RuntimeError("credit balance is too low")
    assert c.call("opening", boom, fallback=None) is None
    c.failed("notice 123", "batch request errored")
    assert c.calls == 3 and len(c.failures) == 2
    assert "2 model call(s) failed" in c.problems[0] and "credit balance" in c.problems[0]
    assert c.summary()["failed"] == 2


def test_send_with_problems_saves_a_draft_and_raises(bd, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(HeldSend) as e:
        tm.send("RFP Watch", "S", BODY, "2026-11-30", mode="send", llm=LLMCheck())
    assert e.value.result["action"] == "created draft"
    assert bd.writes() == [("POST", "/emails")]                      # created, never switched to sending
    assert [e["status"] for e in bd.emails.values()] == ["draft"]
    assert HELD_EXIT == 3


def test_send_with_a_working_check_sends(bd, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = LLMCheck()
    c.ok()
    r = tm.send("RFP Watch", "S", BODY, "2026-11-30", mode="send", llm=c)
    assert bd.emails[r["id"]]["status"] == "about_to_send"


def test_draft_and_dry_run_are_not_held(bd, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert tm.send("RFP Watch", "S", BODY, "2026-11-30", mode="draft", llm=LLMCheck())["action"] == "created draft"
    assert tm.send("RFP Watch", "S", BODY, "2026-12-07", mode="dry-run", llm=LLMCheck())["action"].startswith("dry-run")


def test_capped_items_are_a_problem(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = LLMCheck()
    c.ok(5)
    assert c.problems == []
    for i in range(7):
        c.capped(f"verify n{i}", "daily cap $3")
    assert len(c.problems) == 1 and c.problems[0].startswith("7 item(s) left unread by a spend cap")
    assert "and 2 more" in c.problems[0]
    assert c.summary()["capped"] == 7 and c.summary()["failed"] == 0


def test_send_with_capped_items_is_held(bd, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = LLMCheck()
    c.capped("verify n1")
    with pytest.raises(HeldSend) as e:
        tm.send("RFP Watch", "S", BODY, "2026-11-30", mode="send", llm=c)
    assert "spend cap" in e.value.problems[0]
    assert [e["status"] for e in bd.emails.values()] == ["draft"]


# ---------- revised 2026-12-05: hold when our side breaks or most items fail, not for one item ----------

def test_one_item_failure_or_refusal_does_not_hold(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = LLMCheck()
    c.items(10)
    c.item_failed("document 2026-1", "HTTP 404")
    c.refused("pick 2026-2")
    assert c.problems == [] and len(c.notes) == 2 and not c.items_over_share
    assert c.summary()["item_failures"] == c.notes and c.summary()["items"] == 10


@pytest.mark.parametrize("failures, items, holds", [(5, 10, False), (6, 10, True), (1, 1, True), (1, 3, False)])
def test_more_than_half_of_items_failing_holds(monkeypatch, failures, items, holds):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = LLMCheck()
    c.items(items)
    for i in range(failures):
        c.item_failed(f"doc {i}", "no text")
    assert bool(c.problems) is holds and (c.notes == []) is holds
    if holds:
        assert c.problems[0].startswith(f"{failures} of {items} items failed, more than 50%")


def test_item_failures_with_no_item_count_hold(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = LLMCheck()
    c.item_failed("doc 1")
    assert "no item count given" in c.problems[0]


def test_a_source_down_holds_and_one_api_failure_still_holds(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = LLMCheck()
    c.items(100)
    c.source_down("mirror mspb", OSError("timed out"))
    assert c.problems == ["1 source(s) couldn't be read: mirror mspb: OSError: timed out"]
    d = LLMCheck()
    d.items(100)
    d.failed("subject", RuntimeError("credit balance is too low"))
    assert len(d.problems) == 1 and "credit balance" in d.problems[0]


def test_send_with_only_minor_item_failures_sends(bd, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = LLMCheck()
    c.items(4)
    c.item_failed("doc 1", "HTTP 404")
    tm.send("RFP Watch", "S", BODY, "2026-11-30", mode="send", llm=c)
    assert [e["status"] for e in bd.emails.values()] != ["draft"]
