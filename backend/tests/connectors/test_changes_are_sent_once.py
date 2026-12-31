"""A change the app may already have made is never sent again by a connector's own retry; reads still are."""
from __future__ import annotations

import smtplib
from unittest.mock import MagicMock

import httpx
import pytest

from app.connectors import (
    confluence, email, hubspot, jira, linkedin, marketo, netsuite, pagerduty, quickbooks, resend, salesforce, segment_api, slack,
    webhook, workday,
)

URL = "https://example.test"
SENDS = {
    "hubspot": lambda m, p: hubspot._request(m, p, "token"),
    "jira": lambda m, p: jira._request(m, "cloud", "token", p),
    "linkedin": lambda m, p: linkedin._request(m, p, "token"),
    "marketo": lambda m, p: marketo._request(m, "abc", "token", p),
    "netsuite": lambda m, p: netsuite._request(m, URL, "token", p),
    "pagerduty": lambda m, p: pagerduty.api_request(m, p, "token"),
    "quickbooks": lambda m, p: quickbooks._request(m, URL, "token", p),
    "salesforce": lambda m, p: salesforce._request(m, URL, "token", p),
    "segment": lambda m, p: segment_api._request(m, p, "key"),
}
READERS = {
    "confluence": lambda m, p: confluence._request(m, "cloud", "token", p),
    "workday": lambda m, p: workday._request(m, URL, "token", p),
}
MAYBE_MADE = [500, 502, 503, httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("Server disconnected")]
NOT_MADE = [429, httpx.ConnectError("refused"), httpx.ConnectTimeout("slow")]


@pytest.fixture
def app(monkeypatch):
    """The outside app: answers each request with the next of `answers`, then 200."""
    seen, answers = [], []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.method)
        said = answers.pop(0) if answers else 200
        if isinstance(said, Exception):
            raise said
        return httpx.Response(said, json={"ok": said == 200, "error": f"http_{said}"})

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    monkeypatch.setattr("time.sleep", lambda _s: None)
    return seen, answers


@pytest.mark.parametrize("first", MAYBE_MADE, ids=str)
@pytest.mark.parametrize("method", ["POST", "PATCH", "PUT", "DELETE"])
@pytest.mark.parametrize("name", SENDS)
def test_a_change_that_may_have_been_made_is_sent_once(app, name, method, first) -> None:
    seen, answers = app
    answers.append(first)
    with pytest.raises(Exception):
        SENDS[name](method, "/things")
    assert seen == [method]


@pytest.mark.parametrize("first", NOT_MADE, ids=str)
@pytest.mark.parametrize("name", SENDS)
def test_a_change_the_app_cannot_have_made_is_sent_again(app, name, first) -> None:
    seen, answers = app
    answers.append(first)
    SENDS[name]("POST", "/things")
    assert seen == ["POST", "POST"]


@pytest.mark.parametrize("first", MAYBE_MADE + NOT_MADE, ids=str)
@pytest.mark.parametrize("name", [*SENDS, *READERS])
def test_a_read_is_asked_again(app, name, first) -> None:
    seen, answers = app
    answers.append(first)
    {**SENDS, **READERS}[name]("GET", "/things")
    assert seen == ["GET", "GET"]


def test_a_search_sent_as_a_post_is_a_read(app) -> None:
    seen, answers = app
    answers.append(503)
    hubspot._request("POST", "/crm/v3/objects/contacts/search", "token")
    assert seen == ["POST", "POST"]
    assert not resend.only_reads("POST", "/crm/v3/objects/notes")
    assert not resend.only_reads("DELETE", "/crm/v3/objects/contacts/search")


@pytest.mark.parametrize("first", [500, 503, httpx.ReadTimeout("slow")], ids=str)
def test_a_slack_message_is_posted_once(app, first) -> None:
    seen, answers = app
    answers.append(first)
    with pytest.raises(ValueError):
        slack.send_slack_message("token", "C1", "hello")
    assert seen == ["POST"]
    answers.append(first)
    slack.list_users("token") if hasattr(slack, "list_users") else slack.slack_api_call("token", "users.list")
    assert seen == ["POST", "GET", "GET"]


def _receiver(monkeypatch, *, connect=None, status=200, answer=None):
    made = []

    class Line:
        def __init__(self, **_kw):
            made.append([])

        def connect(self):
            if connect and len(made) == 1:
                raise connect

        def request(self, *_a, **_kw):
            made[-1].append("sent")

        def getresponse(self):
            if answer:
                raise answer
            return MagicMock(status=status if len(made) == 1 else 200)

        def close(self):
            pass

    monkeypatch.setattr(webhook, "_PinnedHTTPSConnection", Line)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    return made


def _post():
    return webhook.send_webhook("h", "/", "1.2.3.4", b"{}", {}, 1, 2, 1)


@pytest.mark.parametrize("fault", [{"status": 500}, {"answer": TimeoutError()}, {"answer": ConnectionResetError()}], ids=str)
def test_a_webhook_that_may_have_arrived_is_sent_once(monkeypatch, fault) -> None:
    made = _receiver(monkeypatch, **fault)
    with pytest.raises(ValueError) as told:
        _post()
    assert made == [["sent"]]
    from app.services.tool_service import write_retry_is_safe

    assert not write_retry_is_safe(told.value)


@pytest.mark.parametrize("fault", [{"status": 429}, {"connect": ConnectionRefusedError()}, {"connect": TimeoutError()}], ids=str)
def test_a_webhook_that_did_not_arrive_is_sent_again(monkeypatch, fault) -> None:
    made = _receiver(monkeypatch, **fault)
    assert _post()[0] == 200 and len(made) == 2


@pytest.mark.parametrize("when", ["connecting", "sending"])
def test_mail_is_sent_again_only_if_it_never_left(monkeypatch, when) -> None:
    mails, tries = [], []

    class Server:
        def __init__(self, *_a, **_kw):
            tries.append(1)
            if when == "connecting" and len(tries) == 1:
                raise ConnectionRefusedError("refused")

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def starttls(self, **_kw):
            pass

        def sendmail(self, *_a):
            mails.append(1)
            if when == "sending":
                raise ConnectionResetError("gone")

    monkeypatch.setattr(smtplib, "SMTP", Server)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    call = {"host": "h", "port": 25, "username": None, "password": None, "from_addr": "a@example.test", "to_addr": "b@example.test",
            "subject": "s", "body": "b"}
    if when == "connecting":
        email.send_email_smtp(**call)
        assert (len(tries), mails) == (2, [1])
    else:
        with pytest.raises(ValueError) as told:
            email.send_email_smtp(**call)
        from app.services.tool_service import is_ambiguous_delivery_failure

        assert (len(tries), mails) == (1, [1]) and is_ambiguous_delivery_failure(told.value)


class _Mail(smtplib.SMTP):
    """The real client, talking to a scripted server: ``says`` gives its answer to each command, None hangs up."""
    says: dict = {}
    sent: list = []

    def __init__(self, *_a, **_kw) -> None:
        super().__init__()
        self.sock = object()  # As if connected.

    def close(self) -> None:
        self.sock = None

    def ehlo_or_helo_if_needed(self) -> None:
        pass

    def putcmd(self, cmd, args="") -> None:
        if self.sock is None:
            raise smtplib.SMTPServerDisconnected("please run connect() first")
        self.asked = cmd.split()[0].split(":")[0].lower()

    def send(self, _s) -> None:
        self.asked = "body"
        self.sent.append(1)

    def getreply(self):
        answer = self.says.get(self.asked, {"data": (354, b"go on"), "quit": (221, b"bye")}.get(self.asked, (250, b"ok")))
        if answer is None:
            self.close()
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        return answer


@pytest.mark.parametrize("says,mails,told", [
    ({"quit": (421, b"closing")}, 1, None),  # Accepted, then a bad goodbye.
    ({"quit": None}, 1, None),
    ({"body": None}, 1, email.MailMayHaveGone),  # It had the mail and never answered.
    ({"body": (451, b"try later")}, 3, ValueError),  # Refused each time, in so many words.
    ({"body": (554, b"no")}, 1, ValueError),
    ({"body": (554, b"no"), "quit": (421, b"closing")}, 1, ValueError),  # The refusal counts, not the goodbye.
    ({"mail": (421, b"busy")}, 0, ValueError),
])
def test_a_mail_the_server_took_is_never_sent_again(monkeypatch, says, mails, told) -> None:
    monkeypatch.setattr(_Mail, "says", says)
    monkeypatch.setattr(_Mail, "sent", [])
    monkeypatch.setattr(smtplib, "SMTP", _Mail)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    call = {"host": "h", "port": 25, "username": "", "password": "", "from_addr": "a@example.test", "to_addr": "b@example.test",
            "subject": "s", "body": "b", "use_tls": False}
    if told is None:
        email.send_email_smtp(**call)
    else:
        with pytest.raises(ValueError) as failed:
            email.send_email_smtp(**call)
        from app.services.tool_service import is_ambiguous_delivery_failure

        assert type(failed.value) is told and is_ambiguous_delivery_failure(failed.value) is (told is email.MailMayHaveGone)
    assert len(_Mail.sent) == mails


def test_a_notice_that_may_have_gone_out_is_not_sent_the_other_way_too(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.services import notification_email_service as notices

    def unanswered(**_kw):
        raise email.MailMayHaveGone("the mail may have gone out")

    monkeypatch.setattr(notices, "_platform_smtp_configured", lambda _s: True)
    monkeypatch.setattr(notices, "send_email_smtp", unanswered)
    monkeypatch.setattr(notices, "_send_via_org_email_connector", lambda *_a, **_kw: pytest.fail("sent again"))
    settings = SimpleNamespace(notification_smtp_host="h", notification_smtp_port=25, notification_smtp_username="", notification_smtp_password="",
                               notification_smtp_from="a@example.test", notification_smtp_use_tls=False)
    assert notices._send_email(settings, to_addr="b@example.test", subject="s", html_body="b", client=object(), org_id="o") is False


def test_waits_differ_and_never_grow() -> None:
    waits = [resend.spread(2.0) for _ in range(50)]
    assert len(set(waits)) > 1 and all(1.5 <= wait <= 2.0 for wait in waits)
