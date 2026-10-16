"""Tests for support ticket system."""
import sys
from unittest.mock import MagicMock

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()


def test_create_ticket(client, auth_headers):
    """User should be able to create a support ticket."""
    client.cookies.clear()
    resp = client.post("/api/tickets/", json={
        "subject": "Help with sync",
        "message": "My MT5 sync is not working properly.",
    }, headers=auth_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert data["subject"] == "Help with sync"
    assert data["status"] == "open"
    assert len(data["messages"]) == 1
    assert data["messages"][0]["sender"] == "user"
    assert data["messages"][0]["body"] == "My MT5 sync is not working properly."


def test_list_my_tickets(client, auth_headers):
    """User should see only their tickets."""
    client.cookies.clear()
    client.post("/api/tickets/", json={"subject": "Test 1", "message": "Body 1"}, headers=auth_headers)
    client.post("/api/tickets/", json={"subject": "Test 2", "message": "Body 2"}, headers=auth_headers)
    resp = client.get("/api/tickets/", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    assert data[0]["message_count"] == 1


def test_get_ticket_detail(client, auth_headers):
    """User should be able to view ticket details."""
    client.cookies.clear()
    resp = client.post("/api/tickets/", json={"subject": "Detail test", "message": "Details here"}, headers=auth_headers)
    ticket_id = resp.json()["id"]
    resp = client.get(f"/api/tickets/{ticket_id}", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["subject"] == "Detail test"
    assert len(resp.json()["messages"]) == 1


def test_user_reply_to_ticket(client, auth_headers):
    """User should be able to add a message to their ticket."""
    client.cookies.clear()
    resp = client.post("/api/tickets/", json={"subject": "Reply test", "message": "Initial"}, headers=auth_headers)
    ticket_id = resp.json()["id"]
    resp = client.post(f"/api/tickets/{ticket_id}/messages", json={"body": "Follow up"}, headers=auth_headers)
    assert resp.status_code == 200
    assert len(resp.json()["messages"]) == 2


def test_admin_list_tickets(client, admin_headers):
    """Admin should see all tickets."""
    client.cookies.clear()
    resp = client.get("/api/admin/tickets", headers=admin_headers)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_admin_reply_to_ticket(client, auth_headers, admin_headers):
    """Admin should be able to reply to a ticket."""
    client.cookies.clear()
    resp = client.post("/api/tickets/", json={"subject": "Need help", "message": "Help me"}, headers=auth_headers)
    ticket_id = resp.json()["id"]

    client.cookies.clear()
    resp = client.post(f"/api/admin/tickets/{ticket_id}/reply", json={"body": "We're looking into it"}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "in_progress"

    # Verify user can see admin reply
    client.cookies.clear()
    resp = client.get(f"/api/tickets/{ticket_id}", headers=auth_headers)
    messages = resp.json()["messages"]
    assert len(messages) == 2
    assert messages[1]["sender"] == "admin"
    assert messages[1]["body"] == "We're looking into it"


def test_admin_change_ticket_status(client, admin_headers):
    """Admin should be able to change ticket status."""
    # Create a user and ticket
    client.post("/api/auth/register", json={"email": "ticketuser3@test.com", "username": "ticketuser3", "password": "pass1234"})
    resp = client.post("/api/auth/login", json={"username": "ticketuser3", "password": "pass1234"})
    token = resp.cookies["access_token"]
    user_headers = {"Authorization": f"Bearer {token}"}

    client.cookies.clear()
    resp = client.post("/api/tickets/", json={"subject": "Status test", "message": "Test message body"}, headers=user_headers)
    assert resp.status_code == 201, f"Ticket creation failed: {resp.json()}"
    ticket_id = resp.json()["id"]

    client.cookies.clear()
    resp = client.patch(f"/api/admin/tickets/{ticket_id}/status", json={"status": "resolved"}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "resolved"


def test_user_cannot_reply_to_closed_ticket(client, admin_headers):
    """User should not be able to reply to closed ticket."""
    client.post("/api/auth/register", json={"email": "ticketuser4@test.com", "username": "ticketuser4", "password": "pass1234"})
    resp = client.post("/api/auth/login", json={"username": "ticketuser4", "password": "pass1234"})
    token = resp.cookies["access_token"]
    user_headers = {"Authorization": f"Bearer {token}"}

    client.cookies.clear()
    resp = client.post("/api/tickets/", json={"subject": "Closed test", "message": "Test message body"}, headers=user_headers)
    assert resp.status_code == 201
    ticket_id = resp.json()["id"]

    client.cookies.clear()
    client.patch(f"/api/admin/tickets/{ticket_id}/status", json={"status": "closed"}, headers=admin_headers)

    client.cookies.clear()
    resp = client.post(f"/api/tickets/{ticket_id}/messages", json={"body": "Can I reply?"}, headers=user_headers)
    assert resp.status_code == 400


def test_ticket_unauthenticated(client):
    """Unauthenticated request should be rejected."""
    resp = client.get("/api/tickets/")
    assert resp.status_code in (401, 403)


def test_admin_stats_includes_tickets(client, admin_headers):
    """Admin stats should include ticket counts."""
    # Create a ticket as admin (who is also a user)
    client.cookies.clear()
    client.post("/api/tickets/", json={"subject": "Stats test", "message": "Test message body"}, headers=admin_headers)

    client.cookies.clear()
    resp = client.get("/api/admin/stats", headers=admin_headers)
    data = resp.json()
    assert "open_tickets" in data
    assert "total_tickets" in data
    assert data["total_tickets"] >= 1


# ─── Admin-side unread ("(1)" badge) ─────────────────────────────────────────

def _admin_unread(client, admin_headers):
    client.cookies.clear()
    resp = client.get("/api/admin/tickets/unread-count", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _age_ticket(ticket_id: int, read_minutes_ago: int = 30) -> None:
    """Simulate time passing: every message so far is an hour old and the admin
    last looked at the ticket `read_minutes_ago`. CURRENT_TIMESTAMP on SQLite
    has whole-second precision, so a message posted in the same second as the
    admin read would otherwise sort before it."""
    from datetime import datetime, timedelta, timezone
    from backend.models import SupportTicket, TicketMessage
    from backend.tests.conftest import TestSession

    now = datetime.now(timezone.utc)
    db = TestSession()
    db.query(TicketMessage).filter(TicketMessage.ticket_id == ticket_id).update(
        {TicketMessage.created_at: now - timedelta(hours=1)})
    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
    if ticket.admin_read_at is not None:
        ticket.admin_read_at = now - timedelta(minutes=read_minutes_ago)
    db.commit()
    db.close()


def test_admin_unread_new_ticket_cleared_when_opened(client, auth_headers, admin_headers):
    client.cookies.clear()
    ticket_id = client.post("/api/tickets/", json={"subject": "New one", "message": "Hello"},
                            headers=auth_headers).json()["id"]

    assert _admin_unread(client, admin_headers) == {"support": 1, "feature": 0, "total": 1}
    listed = {t["id"]: t for t in client.get("/api/admin/tickets", headers=admin_headers).json()}
    assert listed[ticket_id]["unread"] is True

    client.get(f"/api/admin/tickets/{ticket_id}", headers=admin_headers)

    assert _admin_unread(client, admin_headers)["total"] == 0
    listed = {t["id"]: t for t in client.get("/api/admin/tickets", headers=admin_headers).json()}
    assert listed[ticket_id]["unread"] is False


def test_admin_unread_user_followup_after_admin_reply(client, auth_headers, admin_headers):
    client.cookies.clear()
    ticket_id = client.post("/api/tickets/", json={"subject": "Thread", "message": "First"},
                            headers=auth_headers).json()["id"]
    client.cookies.clear()
    client.post(f"/api/admin/tickets/{ticket_id}/reply", json={"body": "Answer"}, headers=admin_headers)
    _age_ticket(ticket_id)

    # Our own reply never counts as unread.
    assert _admin_unread(client, admin_headers)["total"] == 0

    client.cookies.clear()
    client.post(f"/api/tickets/{ticket_id}/messages", json={"body": "Still broken"}, headers=auth_headers)

    assert _admin_unread(client, admin_headers) == {"support": 1, "feature": 0, "total": 1}


def test_admin_unread_counts_feature_requests_separately(client, auth_headers, admin_headers):
    client.cookies.clear()
    client.post("/api/tickets/", json={"subject": "Idea", "message": "Dark charts", "category": "feature"},
                headers=auth_headers)
    client.post("/api/tickets/", json={"subject": "Bug", "message": "Sync fails"}, headers=auth_headers)

    assert _admin_unread(client, admin_headers) == {"support": 1, "feature": 1, "total": 2}


def test_admin_unread_ignores_resolved_and_closed(client, auth_headers, admin_headers):
    client.cookies.clear()
    a = client.post("/api/tickets/", json={"subject": "A", "message": "a"}, headers=auth_headers).json()["id"]
    b = client.post("/api/tickets/", json={"subject": "B", "message": "b"}, headers=auth_headers).json()["id"]
    client.cookies.clear()
    client.patch(f"/api/admin/tickets/{a}/status", json={"status": "resolved"}, headers=admin_headers)
    client.patch(f"/api/admin/tickets/{b}/status", json={"status": "closed"}, headers=admin_headers)

    assert _admin_unread(client, admin_headers)["total"] == 0


def test_admin_unread_count_is_admin_only(client, auth_headers):
    client.cookies.clear()
    resp = client.get("/api/admin/tickets/unread-count", headers=auth_headers)
    assert resp.status_code == 403
