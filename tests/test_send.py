"""send() against a fake Buttondown that checks every request the way the real API would."""
import re

import pytest
import requests

import topic_mail.core as tm

KEY = "secret-test-key-123"
TAGS = {"J&A digest": "sub_tag_ja", "RFP Watch": "sub_tag_rfp"}


class Resp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code, self._p, self.headers = status, payload, headers or {}
        self.content = b"x" if payload is not None else b""
        self.text = str(payload)

    def json(self):
        return self._p


class FakeButtondown:
    def __init__(self, tags=TAGS):
        self.tags = [{"id": i, "name": n} for n, i in tags.items()]
        self.emails = {}
        self.calls = []            # (method, path, payload)
        self.drop_filters_on_read = False
        self.fail = {}             # (method, path-regex) -> list of responses/exceptions to return first

    def _next_failure(self, method, path):
        for (m, pat), queue in self.fail.items():
            if m == method and re.fullmatch(pat, path) and queue:
                x = queue.pop(0)
                if isinstance(x, Exception):
                    raise x
                return x
        return None

    def handle(self, method, url, headers, params=None, json=None):
        assert headers["Authorization"] == f"Token {KEY}"
        assert headers["X-API-Version"] == "2026-04-01"
        path = url.replace(tm.API, "")
        self.calls.append((method, path, json))
        failure = self._next_failure(method, path)
        if failure is not None:
            return failure
        if method == "GET" and path == "/tags":
            return Resp(200, {"results": self.tags, "next": None})
        if method == "GET" and path == "/emails":
            assert "creation_date__start" in params and re.fullmatch(r"\d{4}-\d\d-\d\d", params["creation_date__start"])
            return Resp(200, {"results": list(self.emails.values()), "next": None})
        if method == "POST" and path == "/emails":
            assert json["status"] == "draft", "topic-mail must always create a draft first"
            self._check_filters(json["filters"])
            e = {"id": f"em_{len(self.emails) + 1}", "absolute_url": "https://example/e", **json}
            self.emails[e["id"]] = e
            return Resp(201, e)
        m = re.fullmatch(r"/emails/(em_\d+)(/send-draft)?", path)
        if m:
            e = self.emails[m.group(1)]
            if m.group(2):
                assert method == "POST" and json == {"recipients": json["recipients"]} and json["recipients"]
                return Resp(200, {})
            if method == "GET":
                out = dict(e)
                if self.drop_filters_on_read:
                    out["filters"] = None
                return Resp(200, out)
            if method == "PATCH":
                if json.get("status") in ("about_to_send", "scheduled"):
                    assert headers.get("X-Buttondown-Live-Dangerously") == "true"
                    assert e["status"] == "draft"
                    if json["status"] == "scheduled":
                        assert json.get("publish_date")
                else:
                    assert "X-Buttondown-Live-Dangerously" not in headers
                    self._check_filters(json["filters"])
                e.update(json)
                return Resp(200, dict(e))
        raise AssertionError(f"unexpected call {method} {path}")

    @staticmethod
    def _check_filters(f):
        assert set(f) == {"predicate", "groups", "filters"} and f["predicate"] == "and" and f["groups"] == []
        assert len(f["filters"]) == 1
        leaf = f["filters"][0]
        assert leaf["field"] == "subscriber.tags" and leaf["operator"] == "contains"
        assert leaf["value"].startswith("sub_tag_"), "tag filters take the tag id, not its name"

    def writes(self):
        return [(m, p) for m, p, _ in self.calls if m != "GET"]


@pytest.fixture
def bd(monkeypatch):
    fake = FakeButtondown()
    monkeypatch.setenv("BUTTONDOWN_API_KEY", KEY)
    monkeypatch.setattr(tm.time, "sleep", lambda s: None)
    monkeypatch.setattr(tm.requests, "get", lambda url, headers, params=None, timeout=None: fake.handle("GET", url, headers, params))
    monkeypatch.setattr(tm.requests, "request", lambda method, url, json=None, headers=None, timeout=None: fake.handle(method, url, headers, json=json))
    return fake


def test_draft_goes_only_to_the_topic(bd):
    r = tm.send("RFP Watch", "Week of Nov 30", "Body", edition="2026-11-30", mode="draft")
    e = bd.emails[r["id"]]
    assert e["status"] == "draft" and r["action"] == "created draft"
    assert e["filters"]["filters"][0]["value"] == "sub_tag_rfp"
    assert e["metadata"] == {"topic": "RFP Watch", "edition": "2026-11-30", "sent_by": "topic-mail"}
    assert bd.writes() == [("POST", "/emails")]


def test_send_makes_a_checked_draft_then_sends_it(bd):
    r = tm.send("J&A digest", "s", "b", edition="2026-11-27", mode="send")
    assert bd.emails[r["id"]]["status"] == "about_to_send"
    assert bd.writes() == [("POST", "/emails"), ("PATCH", f"/emails/{r['id']}")]
    reads = [p for m, p, _ in bd.calls if m == "GET"]
    assert f"/emails/{r['id']}" in reads, "the draft is read back before it is sent"


def test_unknown_topic_writes_nothing(bd):
    with pytest.raises(tm.TopicMailError, match="expected exactly one Buttondown tag"):
        tm.send("Weird jobs", "s", "b", edition="x", mode="send")
    assert bd.writes() == []


def test_duplicate_tag_names_write_nothing(bd):
    bd.tags.append({"id": "sub_tag_dup", "name": "RFP Watch"})
    with pytest.raises(tm.TopicMailError, match="found 2"):
        tm.send("RFP Watch", "s", "b", edition="x", mode="send")
    assert bd.writes() == []


def test_a_rerun_after_sending_sends_nothing(bd):
    tm.send("RFP Watch", "s", "b", edition="2026-11-30", mode="send")
    n = len(bd.writes())
    r = tm.send("RFP Watch", "s", "b", edition="2026-11-30", mode="send")
    assert r["action"].startswith("skipped") and len(bd.writes()) == n


def test_same_edition_of_another_topic_is_separate(bd):
    tm.send("RFP Watch", "s", "b", edition="2026-11-30", mode="send")
    r = tm.send("J&A digest", "s", "b", edition="2026-11-30", mode="send")
    assert r["status"] == "about_to_send" and len(bd.emails) == 2


def test_an_existing_draft_is_reused_not_duplicated(bd):
    first = tm.send("RFP Watch", "s", "old body", edition="2026-11-30", mode="draft")
    second = tm.send("RFP Watch", "s", "new body", edition="2026-11-30", mode="send")
    assert first["id"] == second["id"] and len(bd.emails) == 1
    assert bd.emails[first["id"]]["body"] == "new body" and bd.emails[first["id"]]["status"] == "about_to_send"


def test_a_draft_that_comes_back_without_the_filter_is_never_sent(bd):
    bd.drop_filters_on_read = True
    with pytest.raises(tm.TopicMailError, match="without the 'RFP Watch' filter"):
        tm.send("RFP Watch", "s", "b", edition="x", mode="send")
    assert all(not (m == "PATCH") for m, _ in bd.writes())


def test_a_network_error_on_send_is_not_retried(bd):
    bd.fail[("PATCH", r"/emails/em_\d+")] = [requests.ConnectionError()]
    with pytest.raises(tm.TopicMailError, match="may have gone through"):
        tm.send("RFP Watch", "s", "b", edition="x", mode="send")
    assert sum(1 for m, _ in bd.writes() if m == "PATCH") == 1


def test_a_5xx_on_create_is_not_retried(bd):
    bd.fail[("POST", "/emails")] = [Resp(502, {"detail": "bad gateway"})]
    with pytest.raises(tm.TopicMailError, match="refused"):
        tm.send("RFP Watch", "s", "b", edition="x", mode="send")
    assert bd.writes() == [("POST", "/emails")]


def test_a_429_on_create_is_retried(bd):
    bd.fail[("POST", "/emails")] = [Resp(429, {"detail": "slow down"}, {"Retry-After": "1"})]
    r = tm.send("RFP Watch", "s", "b", edition="x", mode="draft")
    assert r["action"] == "created draft"
    assert [w for w in bd.writes() if w == ("POST", "/emails")] == [("POST", "/emails")] * 2


def test_reads_are_retried_on_5xx(bd):
    bd.fail[("GET", "/tags")] = [Resp(503, {"detail": "down"})]
    assert tm.send("RFP Watch", "s", "b", edition="x", mode="dry-run")["tag_id"] == "sub_tag_rfp"


def test_dry_run_writes_nothing(bd):
    r = tm.send("RFP Watch", "s", "b", edition="x", mode="dry-run")
    assert r["payload"]["filters"]["filters"][0]["value"] == "sub_tag_rfp" and bd.writes() == []


def test_preview_goes_to_the_given_addresses_only(bd):
    r = tm.send("RFP Watch", "s", "b", edition="x", mode="draft", preview_to=["me@example.com"])
    assert ("POST", f"/emails/{r['id']}/send-draft") in bd.writes()
    assert bd.emails[r["id"]]["status"] == "draft"
    sent = [j for m, p, j in bd.calls if p.endswith("/send-draft")]
    assert sent == [{"recipients": ["me@example.com"]}]


def test_publish_date_schedules(bd):
    r = tm.send("RFP Watch", "s", "b", edition="x", mode="send", publish_date="2026-12-01T13:00:00Z")
    assert bd.emails[r["id"]]["status"] == "scheduled"
    assert bd.emails[r["id"]]["publish_date"] == "2026-12-01T13:00:00Z"


@pytest.mark.parametrize("kw,msg", [({"mode": "publish"}, "mode must be"), ({"edition": ""}, "edition is required"),
                                    ({"body": "---\ntitle: x"}, "frontmatter"),
                                    ({"body": "*Sub*\n- A v. B\n- C v. D"}, "line 2: list item directly under text")])
def test_bad_arguments_write_nothing(bd, kw, msg):
    args = {"topic": "RFP Watch", "subject": "s", "body": "b", "edition": "x", "mode": "draft", **kw}
    with pytest.raises(tm.TopicMailError, match=msg):
        tm.send(**args)
    assert bd.writes() == []


@pytest.mark.parametrize("mode", ["dry-run", "draft", "send"])
def test_list_without_blank_line_is_refused_in_every_mode(bd, mode):
    with pytest.raises(tm.TopicMailError, match="A v. B"):
        tm.send("RFP Watch", "s", "*Sub*\n- A v. B\n- C v. D", edition="x", mode=mode)
    assert bd.calls == [] and bd.writes() == []


def test_list_with_blank_line_goes_through(bd):
    tm.send("RFP Watch", "s", "*Sub*\n\n- A v. B\n- C v. D", edition="x", mode="draft")


def test_missing_key(monkeypatch):
    monkeypatch.delenv("BUTTONDOWN_API_KEY", raising=False)
    with pytest.raises(tm.TopicMailError, match="not set"):
        tm.send("RFP Watch", "s", "b", edition="x")


def test_the_key_never_appears_in_errors(bd):
    bd.fail[("POST", "/emails")] = [Resp(400, {"code": "x", "detail": "nope"})]
    with pytest.raises(tm.TopicMailError) as ei:
        tm.send("RFP Watch", "s", "b", edition="x", mode="draft")
    assert KEY not in str(ei.value)


def test_an_example_edition_is_never_sent(bd):
    with pytest.raises(tm.TopicMailError, match="is an example"):
        tm.send("RFP Watch", "[Example] s", "b", edition="2026-11-30-example", mode="send")
    assert bd.writes() == []
    r = tm.send("RFP Watch", "[Example] s", "b", edition="2026-11-30-example", mode="draft")
    assert r["action"] == "created draft"


@pytest.mark.parametrize("status", ["errored", "some_status_buttondown_adds_later"])
def test_an_errored_or_unknown_email_stops_the_run_and_sends_nothing(bd, status):
    tm.send("RFP Watch", "s", "b", edition="2026-11-30", mode="draft")
    next(iter(bd.emails.values()))["status"] = status
    n = len(bd.writes())
    with pytest.raises(tm.TopicMailError, match=status):
        tm.send("RFP Watch", "s", "b", edition="2026-11-30", mode="send")
    assert len(bd.writes()) == n


def test_a_rerun_after_sending_returns_what_was_sent(bd):
    tm.send("RFP Watch", "first subject", "first body", edition="2026-11-30", mode="send")
    next(iter(bd.emails.values()))["publish_date"] = "2026-11-30T14:00:05Z"
    r = tm.send("RFP Watch", "rebuilt subject", "rebuilt body", edition="2026-11-30", mode="send")
    assert (r["subject"], r["body"], r["publish_date"]) == ("first subject", "first body", "2026-11-30T14:00:05Z")
