"""Tests for send_email() primary→fallback behavior (Resend → Gmail)."""
import smtplib
from unittest.mock import patch, MagicMock

import pytest

from backend import email_service
from backend.config import settings


@pytest.fixture
def smtp_config(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.resend.com")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_EMAIL", "resend")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "re_key")
    monkeypatch.setattr(settings, "SMTP_FROM", "info@dnevnik.trade")
    monkeypatch.setattr(settings, "SMTP_FALLBACK_HOST", "smtp.gmail.com")
    monkeypatch.setattr(settings, "SMTP_FALLBACK_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_FALLBACK_EMAIL", "heroa2000@gmail.com")
    monkeypatch.setattr(settings, "SMTP_FALLBACK_PASSWORD", "app_pw")


def _spy_smtp(hosts_used, fail_hosts):
    """Build a fake smtplib.SMTP that records hosts and raises for fail_hosts."""
    def fake(host, port):
        hosts_used.append(host)
        if host in fail_hosts:
            raise smtplib.SMTPException(f"boom {host}")
        return MagicMock()  # supports login/send_message/quit
    return fake


class _FakeSMTP:
    """Records the send, then raises on teardown (quit) — models a server that
    accepted the message (250 OK) but errored on connection close."""

    def __init__(self, sent_to_hosts, host):
        self._host = host
        self._sent = sent_to_hosts

    def starttls(self):
        pass

    def login(self, login, password):
        pass

    def send_message(self, msg):
        self._sent.append(self._host)  # message accepted by the server

    def quit(self):
        raise smtplib.SMTPResponseException(421, b"connection dropped on QUIT")

    def close(self):
        pass


def test_primary_success_does_not_use_fallback(smtp_config):
    hosts = []
    with patch("smtplib.SMTP", side_effect=_spy_smtp(hosts, fail_hosts=set())):
        ok = email_service.send_email("u@x.com", "Subj", "<p>hi</p>")
    assert ok is True
    assert hosts == ["smtp.resend.com"]


def test_falls_back_to_gmail_when_primary_fails(smtp_config):
    hosts = []
    with patch("smtplib.SMTP",
               side_effect=_spy_smtp(hosts, fail_hosts={"smtp.resend.com"})):
        ok = email_service.send_email("u@x.com", "Subj", "<p>hi</p>")
    assert ok is True
    assert hosts == ["smtp.resend.com", "smtp.gmail.com"]


def test_returns_false_when_both_fail(smtp_config):
    hosts = []
    with patch("smtplib.SMTP",
               side_effect=_spy_smtp(hosts, fail_hosts={"smtp.resend.com",
                                                        "smtp.gmail.com"})):
        ok = email_service.send_email("u@x.com", "Subj", "<p>hi</p>")
    assert ok is False
    assert hosts == ["smtp.resend.com", "smtp.gmail.com"]


def test_teardown_error_after_accepted_send_does_not_duplicate(smtp_config):
    """#1: primary accepts the message but quit() fails — must NOT re-send via
    fallback (that would deliver the same email twice)."""
    sent = []
    with patch("smtplib.SMTP", side_effect=lambda host, port: _FakeSMTP(sent, host)):
        ok = email_service.send_email("u@x.com", "Subj", "<p>hi</p>")
    assert ok is True
    assert sent == ["smtp.resend.com"]  # delivered once, no fallback re-send


def test_fallback_only_config_sends_via_fallback(smtp_config, monkeypatch):
    """#2: primary creds blank but fallback configured — must use fallback."""
    monkeypatch.setattr(settings, "SMTP_EMAIL", "")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")
    hosts = []
    with patch("smtplib.SMTP", side_effect=_spy_smtp(hosts, fail_hosts=set())):
        ok = email_service.send_email("u@x.com", "Subj", "<p>hi</p>")
    assert ok is True
    assert hosts == ["smtp.gmail.com"]  # primary skipped, fallback used


def test_nothing_configured_returns_false(smtp_config, monkeypatch):
    monkeypatch.setattr(settings, "SMTP_EMAIL", "")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")
    monkeypatch.setattr(settings, "SMTP_FALLBACK_HOST", "")
    monkeypatch.setattr(settings, "SMTP_FALLBACK_EMAIL", "")
    monkeypatch.setattr(settings, "SMTP_FALLBACK_PASSWORD", "")
    hosts = []
    with patch("smtplib.SMTP", side_effect=_spy_smtp(hosts, fail_hosts=set())):
        ok = email_service.send_email("u@x.com", "Subj", "<p>hi</p>")
    assert ok is False
    assert hosts == []


def test_no_fallback_configured_skips_fallback(smtp_config, monkeypatch):
    monkeypatch.setattr(settings, "SMTP_FALLBACK_HOST", "")
    monkeypatch.setattr(settings, "SMTP_FALLBACK_EMAIL", "")
    monkeypatch.setattr(settings, "SMTP_FALLBACK_PASSWORD", "")
    hosts = []
    with patch("smtplib.SMTP",
               side_effect=_spy_smtp(hosts, fail_hosts={"smtp.resend.com"})):
        ok = email_service.send_email("u@x.com", "Subj", "<p>hi</p>")
    assert ok is False
    assert hosts == ["smtp.resend.com"]
