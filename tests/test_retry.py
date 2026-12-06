"""anthropic_client(): the longer retry schedule, the shared budget, and no retry where the SDK doesn't retry."""
import pytest

try:   # anthropic 2.x ships its own httpx2; older SDKs use httpx
    import httpx2 as httpx
except ImportError:
    httpx = pytest.importorskip("httpx")

anthropic = pytest.importorskip("anthropic")
from topic_mail import retry  # noqa: E402

OK = {"id": "msg_1", "type": "message", "role": "assistant", "model": "m", "content": [{"type": "text", "text": "hi"}],
      "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}


@pytest.fixture
def waits(monkeypatch):
    """Record the SDK's sleeps instead of sleeping; reset the shared budget."""
    slept = []
    monkeypatch.setattr(anthropic._base_client.time, "sleep", lambda s: slept.append(s))
    retry._reset_budget()
    yield slept
    retry._reset_budget()


def client(responses):
    """A client whose HTTP answers are `responses` in order: (status, json, headers)."""
    seen = []

    def handler(request):
        status, body, headers = responses[min(len(seen), len(responses) - 1)]
        seen.append(status)
        return httpx.Response(status, json=body, headers=headers or {})
    c = retry.anthropic_client(api_key="k", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    return c, seen


def ask(c):
    return c.messages.create(model="m", max_tokens=5, messages=[{"role": "user", "content": "x"}])


OVERLOADED = (529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}, None)


def test_rides_out_four_overloads_on_the_schedule(waits):
    c, seen = client([OVERLOADED] * 4 + [(200, OK, None)])
    assert ask(c).content[0].text == "hi"
    assert seen == [529, 529, 529, 529, 200]
    assert waits == list(retry.RETRY_WAITS[:4]) and retry.retry_waited() == sum(retry.RETRY_WAITS[:4])


def test_gives_up_after_the_schedule(waits):
    c, seen = client([OVERLOADED])
    with pytest.raises(anthropic.APIStatusError):
        ask(c)
    assert len(seen) == 1 + len(retry.RETRY_WAITS) and waits == list(retry.RETRY_WAITS)


def test_credit_out_is_not_retried(waits):
    low = (400, {"type": "error", "error": {"type": "invalid_request_error",
                                            "message": "Your credit balance is too low"}}, None)
    c, seen = client([low, (200, OK, None)])
    with pytest.raises(anthropic.BadRequestError):
        ask(c)
    assert seen == [400] and waits == []


def test_a_longer_retry_after_is_honoured_and_capped(waits):
    c, _ = client([(429, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow"}},
                    {"retry-after": "45"}), (200, OK, None)])
    ask(c)
    assert waits == [45.0]
    retry._reset_budget()
    c, _ = client([(429, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow"}},
                    {"retry-after": "9999"}), (200, OK, None)])
    ask(c)
    assert waits[-1] == retry.MAX_RETRY_AFTER


def test_the_shared_budget_stops_the_waiting(waits, monkeypatch):
    monkeypatch.setattr(retry, "RETRY_BUDGET", 50.0)
    c, _ = client([OVERLOADED])
    with pytest.raises(anthropic.APIStatusError):
        ask(c)
    assert waits == [2.0, 10.0, 30.0, 8.0, 0.0] and retry.retry_waited() == 50.0
    d, _ = client([OVERLOADED])     # a second client in the same run: no waiting left
    with pytest.raises(anthropic.APIStatusError):
        ask(d)
    assert waits[5:] == [0.0] * 5


def test_kwargs_pass_through():
    c = retry.anthropic_client(api_key="k", default_headers={"anthropic-workspace-id": "w"}, timeout=30)
    assert isinstance(c, anthropic.Anthropic) and c.max_retries == len(retry.RETRY_WAITS)
    assert c.default_headers["anthropic-workspace-id"] == "w"
    assert retry.anthropic_client(api_key="k", max_retries=1).max_retries == 1
