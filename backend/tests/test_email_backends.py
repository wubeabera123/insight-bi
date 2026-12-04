import httpx
import pytest

from app.core import email
from app.core.config import get_settings


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "email_from", "InsightBI <sender@example.com>")
    monkeypatch.setattr(s, "brevo_api_key", "test-key")
    return s


def test_console_backend_prints_the_email(settings, monkeypatch, capsys):
    monkeypatch.setattr(settings, "email_backend", "console")
    email.send_email("a@example.com", "Hi", "plain body with link", "<p>html</p>")
    out = capsys.readouterr().out
    assert "To: a@example.com" in out and "plain body with link" in out


def test_brevo_backend_sends_the_expected_request(settings, monkeypatch):
    monkeypatch.setattr(settings, "email_backend", "brevo")
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, headers, json))
        return httpx.Response(201, request=httpx.Request("POST", url), json={"messageId": "1"})

    monkeypatch.setattr(email.httpx, "post", fake_post)
    email.send_email("a@example.com", "Confirm", "text", "<p>html</p>")
    url, headers, body = calls[0]
    assert url == "https://api.brevo.com/v3/smtp/email"
    assert headers["api-key"] == "test-key"
    assert body["sender"] == {"name": "InsightBI", "email": "sender@example.com"}
    assert body["to"] == [{"email": "a@example.com"}]
    assert body["subject"] == "Confirm" and body["htmlContent"] == "<p>html</p>"


def test_brevo_error_becomes_email_error(settings, monkeypatch):
    monkeypatch.setattr(settings, "email_backend", "brevo")
    monkeypatch.setattr(
        email.httpx, "post",
        lambda url, **kw: httpx.Response(401, request=httpx.Request("POST", url), text='{"message":"Key not found"}'),
    )
    with pytest.raises(email.EmailError, match="Key not found"):
        email.send_email("a@example.com", "Confirm", "text", "<p>html</p>")


def test_unknown_backend_is_an_error(settings, monkeypatch):
    monkeypatch.setattr(settings, "email_backend", "pigeon")
    with pytest.raises(email.EmailError, match="Unknown EMAIL_BACKEND"):
        email.send_email("a@example.com", "s", "t", "h")


@pytest.mark.parametrize(
    "value, expected",
    [
        ("InsightBI <me@gmail.com>", ("InsightBI", "me@gmail.com")),
        ("InsightBI me@gmail.com", ("InsightBI", "me@gmail.com")),  # brackets forgotten
        ("me@gmail.com", ("InsightBI", "me@gmail.com")),
        ("  Insight BI <me@gmail.com>  ", ("Insight BI", "me@gmail.com")),
    ],
)
def test_sender_formats(value, expected):
    assert email.parse_sender(value) == expected


def test_sender_without_address_is_a_clear_error():
    with pytest.raises(email.EmailError, match="no email address"):
        email.parse_sender("InsightBI")
