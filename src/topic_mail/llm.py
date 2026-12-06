"""LLMCheck: records whether a pipeline's model calls worked, so that a send never goes out when they didn't.

The rule every Federal Data Stories pipeline follows (owner's decision, 2026-12-06): any model call that still fails
after its own retries holds the send, whatever it was for (picks, summaries, an opening, a subject line). So does a
missing API key, and so does an upstream extraction whose failed items would otherwise drop out of the email.
So does a spend or cost cap that leaves items unread (owner's decision, 2026-12-05): record each with llm.capped(); if a
pipeline keeps hitting its cap, raise the cap or stop claiming the newsletter covers everything. A sentence the
pipeline's own checks reject is not a failure: that's the checks working.

Revised 2026-12-05 (owner: "if our api key is out of $, we hold"; "if it's one thing breaking on the government end we
dont want to block anything, we just want to block if stuff is totally broken"). What holds:
- our side breaking: a missing key, any API call that fails after its retries (llm.failed: an outage, an overload, a
  key out of credit), a spend cap that leaves items unread (llm.capped);
- a whole source that can't be read (llm.source_down: the mirror or dataset is down, so the email would be empty
  or partial without saying so);
- more than half of the run's items failing one by one (ITEM_FAILURE_SHARE).
What doesn't hold: one item that breaks on the government or mirror side (llm.item_failed: a document that won't
fetch, a decision whose text isn't there, an extraction that failed for one notice), or one document the model
refuses (llm.refused). Those go out as plain lines; llm.notes lists them for the run's log (and the email, if the
pipeline says what it couldn't read). Count the run's items with llm.items(n) so the share can be computed; with
item failures and no count, the run holds (it can't tell).

    from topic_mail import LLMCheck, send

    llm = LLMCheck()                      # notes a missing ANTHROPIC_API_KEY
    subject = llm.call("subject", write_subject, week, fallback=plain_subject)
    try:
        answer = call_model(prompt)
    except Exception as exc:
        llm.failed(f"pick {doc_id}", exc)  # record it, then fall back however the pipeline already does
    for doc_id in left_out_by_cap:
        llm.capped(f"verify {doc_id}", "daily cap $3")   # a cap that left an item unread holds too
    llm.items(len(docs))                  # the run's items, for the share below
    llm.item_failed(f"document {n}", "HTTP 404")   # one document the government side broke: logged, not held
    llm.refused(f"pick {n}")              # one document the model declined: logged, not held
    llm.source_down("mirror mspb", exc)   # a whole source unreadable: holds
    ...
    send(topic, subject, body, edition, mode=mode, llm=llm)   # mode "send" + any problem: draft saved, HeldSend raised

send() saves the draft and raises HeldSend instead of sending; a pipeline catches it and returns HELD_EXIT, and if it
doesn't, the traceback fails the run all the same. A pipeline that sends nothing in a week that looks quiet must
check llm.problems itself before calling the week quiet: a quiet week built on failed calls isn't quiet.
"""
from __future__ import annotations

import os
import sys

ITEM_FAILURE_SHARE = 0.5   # item failures (item_failed + refused) above this share of llm.items hold the send
from typing import Any, Callable


class LLMCheck:
    def __init__(self, env: str | None = "ANTHROPIC_API_KEY", required: bool = True):
        """env: the variable that must hold the key (None: the pipeline checks its own key); required False for a
        pipeline whose model calls are optional by design (then a missing key isn't a problem, but a failed call is)."""
        self.env = env
        self.missing_key = bool(env) and required and not os.environ.get(env, "").strip()
        self.failures: list[str] = []
        self.capped_items: list[str] = []
        self.item_failures: list[str] = []   # item_failed and refused: hold only above ITEM_FAILURE_SHARE
        self.sources_down: list[str] = []
        self.n_items = 0
        self.calls = 0

    @property
    def available(self) -> bool:
        """Whether there is a key to call with (False: skip the calls; the missing key already holds a send)."""
        return not (self.env and not os.environ.get(self.env, "").strip())

    def ok(self, n: int = 1) -> None:
        self.calls += n

    def failed(self, what: str, exc: BaseException | str | None = None) -> None:
        """Record one call (or one item of a batch, or one upstream item) that failed after its retries."""
        self.calls += 1
        why = f"{type(exc).__name__}: {exc}" if isinstance(exc, BaseException) else (exc or "failed")
        self.failures.append(f"{what}: {why}"[:300])
        print(f"model call failed: {self.failures[-1]}", file=sys.stderr)

    def capped(self, what: str, why: str = "spend cap") -> None:
        """Record one item a spend or cost cap left unread (never sent to the model, or its later stage skipped).
        It holds the send just as a failed call does: an email built on a capped run didn't read what it claims."""
        self.capped_items.append(f"{what}: {why}"[:300])
        print(f"left unread by a cap: {self.capped_items[-1]}", file=sys.stderr)

    def items(self, n: int) -> None:
        """Add n to the run's item count (documents, decisions, notices it read): the denominator for item failures."""
        self.n_items += n

    def item_failed(self, what: str, why: BaseException | str | None = None) -> None:
        """One item that broke on the government or mirror side (unfetchable, no text, one failed extraction).
        Doesn't hold by itself: only more than ITEM_FAILURE_SHARE of llm.items does."""
        why = f"{type(why).__name__}: {why}" if isinstance(why, BaseException) else (why or "failed")
        self.item_failures.append(f"{what}: {why}"[:300])
        print(f"item failed (holds only past {ITEM_FAILURE_SHARE:.0%} of items): {self.item_failures[-1]}",
              file=sys.stderr)

    def refused(self, what: str, why: str = "the model declined") -> None:
        """One document the model refused (or gave no usable answer for). Counts as an item failure; the call itself
        worked, so it isn't an API failure."""
        self.calls += 1
        self.item_failed(what, why)

    def source_down(self, what: str, why: BaseException | str | None = None) -> None:
        """A whole source the run couldn't read (a mirror, a dataset, an API listing): holds the send."""
        why = f"{type(why).__name__}: {why}" if isinstance(why, BaseException) else (why or "unreadable")
        self.sources_down.append(f"{what}: {why}"[:300])
        print(f"source down: {self.sources_down[-1]}", file=sys.stderr)

    @property
    def items_over_share(self) -> bool:
        """Whether item failures are past ITEM_FAILURE_SHARE of the items (or there are failures and no count)."""
        if not self.item_failures:
            return False
        return self.n_items <= 0 or len(self.item_failures) > ITEM_FAILURE_SHARE * self.n_items

    @property
    def notes(self) -> list[str]:
        """Item failures that don't hold the send (under the share): for the run's log, and the email if it says
        what it couldn't read."""
        return [] if self.items_over_share else list(self.item_failures)

    def call(self, what: str, fn: Callable, *args, fallback: Any = None, **kwargs) -> Any:
        """fn(*args, **kwargs); on an exception, record it and return fallback."""
        try:
            out = fn(*args, **kwargs)
        except Exception as exc:   # recorded: it holds the send
            self.failed(what, exc)
            return fallback
        self.ok()
        return out

    @property
    def problems(self) -> list[str]:
        """Why a send must be held; empty when every call worked."""
        out = [f"no {self.env}"] if self.missing_key else []
        if self.failures:
            out.append(f"{len(self.failures)} model call(s) failed after retries: " + "; ".join(self.failures[:5])
                       + (f"; and {len(self.failures) - 5} more" if len(self.failures) > 5 else ""))
        if self.capped_items:
            out.append(f"{len(self.capped_items)} item(s) left unread by a spend cap (raise the cap): "
                       + "; ".join(self.capped_items[:5])
                       + (f"; and {len(self.capped_items) - 5} more" if len(self.capped_items) > 5 else ""))
        if self.sources_down:
            out.append(f"{len(self.sources_down)} source(s) couldn't be read: " + "; ".join(self.sources_down[:5]))
        if self.items_over_share:
            k = len(self.item_failures)
            of = f"of {self.n_items} items" if self.n_items > 0 else "(no item count given, so the share is unknown)"
            out.append(f"{k} {of} failed, more than {ITEM_FAILURE_SHARE:.0%}: " + "; ".join(self.item_failures[:5])
                       + (f"; and {k - 5} more" if k > 5 else ""))
        return out

    def summary(self) -> dict:
        """For a run's JSON log."""
        return {"calls": self.calls, "failed": len(self.failures), "missing_key": self.missing_key,
                "failures": self.failures, "capped": len(self.capped_items), "capped_items": self.capped_items,
                "items": self.n_items, "item_failures": self.item_failures, "items_over_share": self.items_over_share,
                "sources_down": self.sources_down}
