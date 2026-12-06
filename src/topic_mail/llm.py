"""LLMCheck: records whether a pipeline's model calls worked, so that a send never goes out when they didn't.

The rule every Federal Data Stories pipeline follows (owner's decision, 2026-12-06): any model call that still fails
after its own retries holds the send, whatever it was for (picks, summaries, an opening, a subject line). So does a
missing API key, and so does an upstream extraction whose failed items would otherwise drop out of the email.
So does a spend or cost cap that leaves items unread (owner's decision, 2026-12-05): record each with llm.capped(); if a
pipeline keeps hitting its cap, raise the cap or stop claiming the newsletter covers everything. A sentence the
pipeline's own checks reject is not a failure: that's the checks working.

    from topic_mail import LLMCheck, send

    llm = LLMCheck()                      # notes a missing ANTHROPIC_API_KEY
    subject = llm.call("subject", write_subject, week, fallback=plain_subject)
    try:
        answer = call_model(prompt)
    except Exception as exc:
        llm.failed(f"pick {doc_id}", exc)  # record it, then fall back however the pipeline already does
    for doc_id in left_out_by_cap:
        llm.capped(f"verify {doc_id}", "daily cap $3")   # a cap that left an item unread holds too
    ...
    send(topic, subject, body, edition, mode=mode, llm=llm)   # mode "send" + any problem: draft saved, HeldSend raised

send() saves the draft and raises HeldSend instead of sending; a pipeline catches it and returns HELD_EXIT, and if it
doesn't, the traceback fails the run all the same. A pipeline that sends nothing in a week that looks quiet must
check llm.problems itself before calling the week quiet: a quiet week built on failed calls isn't quiet.
"""
from __future__ import annotations

import os
import sys
from typing import Any, Callable


class LLMCheck:
    def __init__(self, env: str | None = "ANTHROPIC_API_KEY", required: bool = True):
        """env: the variable that must hold the key (None: the pipeline checks its own key); required False for a
        pipeline whose model calls are optional by design (then a missing key isn't a problem, but a failed call is)."""
        self.env = env
        self.missing_key = bool(env) and required and not os.environ.get(env, "").strip()
        self.failures: list[str] = []
        self.capped_items: list[str] = []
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
        return out

    def summary(self) -> dict:
        """For a run's JSON log."""
        return {"calls": self.calls, "failed": len(self.failures), "missing_key": self.missing_key,
                "failures": self.failures, "capped": len(self.capped_items), "capped_items": self.capped_items}
