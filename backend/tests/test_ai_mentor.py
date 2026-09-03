"""Tests for AI Mentor Q&A feature."""

import pytest
from unittest.mock import patch, MagicMock
from datetime import datetime, timezone


MOCK_ANSWER = "Based on your data, EURUSD has a 45% win rate. Consider reducing position size."


def _mock_haiku(*args, **kwargs):
    """Mock _call_haiku_mentor to avoid real API calls."""
    return MOCK_ANSWER


@pytest.fixture
def pro_user(client, auth_headers):
    """auth_headers fixture already sets user to Pro plan."""
    return auth_headers


@pytest.fixture
def trades(client, pro_user, account):
    """Create 5 trades so _collect_stats has enough data."""
    for i in range(5):
        resp = client.post("/api/trades/", json={
            "account_id": account["id"],
            "symbol": "EURUSD",
            "direction": "buy",
            "entry_price": 1.1000 + i * 0.001,
            "exit_price": 1.1050 + i * 0.001,
            "lots": 0.1,
            "profit_loss": 50.0 - i * 20,
            "open_time": f"2026-04-{10 + i}T10:00:00Z",
            "close_time": f"2026-04-{10 + i}T11:00:00Z",
        }, headers=pro_user)
        assert resp.status_code == 201


# ── History & Remaining ──────────────────────────────────────────────────────

def test_empty_history(client, pro_user):
    resp = client.get("/api/ai-mentor/history", headers=pro_user)
    assert resp.status_code == 200
    assert resp.json() == []


def test_remaining_starts_at_max(client, pro_user):
    resp = client.get("/api/ai-mentor/remaining", headers=pro_user)
    assert resp.status_code == 200
    data = resp.json()
    assert data["used"] == 0
    assert data["remaining"] == 5
    assert data["limit"] == 5


# ── Ask ──────────────────────────────────────────────────────────────────────

@patch("backend.routers.ai_mentor._call_haiku_mentor", side_effect=_mock_haiku)
def test_ask_returns_answer(mock_haiku, client, pro_user, trades):
    resp = client.post("/api/ai-mentor/ask", json={
        "question": "Which instrument should I avoid?",
    }, headers=pro_user)
    assert resp.status_code == 200
    data = resp.json()
    assert data["question"] == "Which instrument should I avoid?"
    assert data["answer"] == MOCK_ANSWER
    assert data["id"] > 0
    mock_haiku.assert_called_once()


@patch("backend.routers.ai_mentor._call_haiku_mentor", side_effect=_mock_haiku)
def test_ask_appears_in_history(mock_haiku, client, pro_user, trades):
    client.post("/api/ai-mentor/ask", json={"question": "What is my best instrument?"}, headers=pro_user)
    client.post("/api/ai-mentor/ask", json={"question": "Which day is my worst?"}, headers=pro_user)

    resp = client.get("/api/ai-mentor/history", headers=pro_user)
    history = resp.json()
    assert len(history) == 2
    questions = {h["question"] for h in history}
    assert "What is my best instrument?" in questions
    assert "Which day is my worst?" in questions


@patch("backend.routers.ai_mentor._call_haiku_mentor", side_effect=_mock_haiku)
def test_remaining_decreases(mock_haiku, client, pro_user, trades):
    client.post("/api/ai-mentor/ask", json={"question": "Test"}, headers=pro_user)

    resp = client.get("/api/ai-mentor/remaining", headers=pro_user)
    data = resp.json()
    assert data["used"] == 1
    assert data["remaining"] == 4


@patch("backend.routers.ai_mentor._call_haiku_mentor", side_effect=_mock_haiku)
def test_rate_limit_enforced(mock_haiku, client, pro_user, trades):
    for i in range(5):
        resp = client.post("/api/ai-mentor/ask", json={"question": f"Question number {i} about my trades"}, headers=pro_user)
        assert resp.status_code == 200

    # 6th should be rejected
    resp = client.post("/api/ai-mentor/ask", json={"question": "This should be rejected by rate limit"}, headers=pro_user)
    assert resp.status_code == 429


def test_ask_requires_pro(client, auth_headers, account):
    """Downgrade to free and verify ask is rejected."""
    from backend.tests.conftest import TestSession
    from backend.models import Subscription, User
    db = TestSession()
    user = db.query(User).filter(User.username == "trader").first()
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    sub.plan = "free"
    db.commit()
    db.close()

    resp = client.post("/api/ai-mentor/ask", json={"question": "Test"}, headers=auth_headers)
    assert resp.status_code == 403


def test_ask_validates_min_length(client, pro_user):
    resp = client.post("/api/ai-mentor/ask", json={"question": "ab"}, headers=pro_user)
    assert resp.status_code == 422


def test_ask_validates_max_length(client, pro_user):
    resp = client.post("/api/ai-mentor/ask", json={"question": "x" * 1501}, headers=pro_user)
    assert resp.status_code == 422


# ── Delete ───────────────────────────────────────────────────────────────────

@patch("backend.routers.ai_mentor._call_haiku_mentor", side_effect=_mock_haiku)
def test_delete_message(mock_haiku, client, pro_user, trades):
    resp = client.post("/api/ai-mentor/ask", json={"question": "To delete"}, headers=pro_user)
    msg_id = resp.json()["id"]

    resp = client.delete(f"/api/ai-mentor/{msg_id}", headers=pro_user)
    assert resp.status_code == 204

    # Verify gone from history
    resp = client.get("/api/ai-mentor/history", headers=pro_user)
    assert len(resp.json()) == 0


def test_delete_nonexistent(client, pro_user):
    resp = client.delete("/api/ai-mentor/99999", headers=pro_user)
    assert resp.status_code == 404


@patch("backend.routers.ai_mentor._call_haiku_mentor", side_effect=_mock_haiku)
def test_delete_other_users_message(mock_haiku, client, pro_user, trades):
    """User can't delete another user's messages."""
    resp = client.post("/api/ai-mentor/ask", json={"question": "Mine"}, headers=pro_user)
    msg_id = resp.json()["id"]

    # Register second user
    client.post("/api/auth/register", json={
        "email": "other@test.com", "username": "other", "password": "secret123",
    })
    resp2 = client.post("/api/auth/login", json={"username": "other", "password": "secret123"})
    other_headers = {"Authorization": f"Bearer {resp2.cookies['access_token']}"}

    resp = client.delete(f"/api/ai-mentor/{msg_id}", headers=other_headers)
    assert resp.status_code == 404
