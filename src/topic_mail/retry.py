"""anthropic_client(): an anthropic.Anthropic that rides out a few minutes of overload instead of holding the send.

Why (2026-12-05): any model API call that still fails after its retries holds a newsletter (llm.LLMCheck). The SDK's
default is 2 retries, at most ~8 s apart, so an overload or a rate limit lasting more than ~15 s held the week. This
client retries the same errors the SDK does (408, 409, 429, 5xx incl. 529 overloaded, connection errors, and
whatever the API marks x-should-retry) on a longer schedule: RETRY_WAITS seconds, about 3.7 minutes per call, or
longer when the API's retry-after asks. It does not retry what the SDK doesn't: a credit balance that's too low, a
bad request, a refusal. Those fail at once and, through LLMCheck, hold the send.

A real outage would otherwise cost every call its full schedule. RETRY_BUDGET seconds of waiting are shared by every
client in the process: once they're spent, the remaining retries go without waiting, the call fails fast and the
run holds (one failure is enough). retry_waited() says how much of the budget the run used, for its log.

    from topic_mail import anthropic_client
    client = anthropic_client(default_headers={"anthropic-workspace-id": ws})   # any anthropic.Anthropic kwargs

Needs the anthropic package (pip install "topic-mail[anthropic]", or the pipeline's own dependency).
"""
from __future__ import annotations

import os
import sys
import threading

RETRY_WAITS = (2.0, 10.0, 30.0, 60.0, 120.0)   # seconds before retry 1, 2, ...
RETRY_BUDGET = float(os.environ.get("TOPIC_MAIL_RETRY_BUDGET_S", "600"))   # seconds of waiting per process, all calls
MAX_RETRY_AFTER = 300.0   # a retry-after longer than this is capped (the budget still applies)

_lock = threading.Lock()
_waited = 0.0


def retry_waited() -> float:
    """Seconds this process has spent waiting to retry model calls."""
    return _waited


def _reset_budget() -> None:   # tests
    global _waited
    _waited = 0.0


def _take(seconds: float) -> float:
    """Spend up to `seconds` of the shared budget; returns what was granted."""
    global _waited
    with _lock:
        grant = max(0.0, min(seconds, RETRY_BUDGET - _waited))
        _waited += grant
    return grant


def anthropic_client(**kwargs):
    """anthropic.Anthropic(**kwargs) with the longer retry schedule. max_retries defaults to len(RETRY_WAITS)."""
    import anthropic

    class _Client(anthropic.Anthropic):
        def _calculate_retry_timeout(self, remaining_retries, options, response_headers=None):
            n = options.get_max_retries(self.max_retries) - remaining_retries   # 0 for the first retry
            wait = RETRY_WAITS[min(n, len(RETRY_WAITS) - 1)]
            try:
                ra = self._parse_retry_after_header(response_headers)
            except Exception:   # a private helper; if it ever changes, the schedule still works
                ra = None
            if ra and ra > wait:
                wait = min(ra, MAX_RETRY_AFTER)
            grant = _take(wait)
            if grant < wait:
                print(f"topic_mail retry: budget of {RETRY_BUDGET:.0f}s spent; retrying without waiting",
                      file=sys.stderr)
            return grant

    kwargs.setdefault("max_retries", len(RETRY_WAITS))
    return _Client(**kwargs)
