"""Text-length caps on user-writable fields (defense against TEXT-flooding).

Each endpoint should reject over-long text with 422 (Pydantic validation) while
normal-length input still succeeds.
"""

TRADE_PAYLOAD = {
    "symbol": "EURUSD",
    "direction": "buy",
    "entry_price": 1.1000,
    "exit_price": 1.1050,
    "lots": 0.1,
    "profit_loss": 50.0,
    "open_time": "2026-01-15T10:00:00",
    "close_time": "2026-01-15T12:00:00",
    "status": "closed",
}


def test_trade_notes_rejected_when_too_long(client, auth_headers, account):
    payload = {**TRADE_PAYLOAD, "account_id": account["id"], "notes": "x" * 20_001}
    r = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert r.status_code == 422


def test_trade_symbol_rejected_when_too_long(client, auth_headers, account):
    payload = {**TRADE_PAYLOAD, "account_id": account["id"], "symbol": "S" * 51}
    r = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert r.status_code == 422


def test_trade_normal_notes_accepted(client, auth_headers, account):
    payload = {**TRADE_PAYLOAD, "account_id": account["id"], "notes": "A perfectly normal note."}
    r = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert r.status_code == 201


def test_journal_content_rejected_when_too_long(client, auth_headers):
    r = client.put(
        "/api/journal/2026-03-18",
        json={"date": "2026-03-18", "content": "x" * 1_000_001, "mood": 3},
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_journal_normal_content_accepted(client, auth_headers):
    r = client.put(
        "/api/journal/2026-03-18",
        json={"date": "2026-03-18", "content": "<p>Decent session today.</p>", "mood": 3},
        headers=auth_headers,
    )
    assert r.status_code in (200, 201)


def test_ticket_message_rejected_when_too_long(client, auth_headers):
    ticket = client.post(
        "/api/tickets/",
        json={"subject": "Help", "message": "Initial", "category": "support"},
        headers=auth_headers,
    ).json()
    r = client.post(
        f"/api/tickets/{ticket['id']}/messages",
        json={"body": "x" * 20_001},
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_ticket_subject_rejected_when_too_long(client, auth_headers):
    r = client.post(
        "/api/tickets/",
        json={"subject": "x" * 301, "message": "hi", "category": "support"},
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_rule_name_rejected_when_too_long(client, auth_headers):
    r = client.post("/api/rules/", json={"name": "x" * 201}, headers=auth_headers)
    assert r.status_code == 422


def test_tag_name_rejected_when_too_long(client, auth_headers):
    r = client.post("/api/tags/", json={"name": "x" * 101}, headers=auth_headers)
    assert r.status_code == 422


def test_confluence_description_rejected_when_too_long(client, auth_headers):
    r = client.post(
        "/api/confluences/",
        json={"name": "OB", "description": "x" * 5_001},
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_goal_title_rejected_when_too_long(client, auth_headers, account):
    r = client.post(
        "/api/goals/",
        json={
            "title": "x" * 201, "period": "2026-03", "period_type": "monthly",
            "target_type": "profit", "target_value": 100.0, "account_id": account["id"],
        },
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_feature_request_rejected_when_too_long(client, auth_headers):
    r = client.post(
        "/api/auth/feature-request",
        json={"title": "Nice idea", "description": "x" * 5_001},
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_feature_request_normal_accepted(client, auth_headers):
    r = client.post(
        "/api/auth/feature-request",
        json={"title": "Add dark green accent", "description": "Would love it."},
        headers=auth_headers,
    )
    assert r.status_code == 200


def test_journal_content_rejected_at_soft_row_cap(client, auth_headers):
    # Just over the 256 KB soft per-row cap: passes Pydantic (1 MB DoS guard)
    # but the growth-only row-cap check rejects with 413.
    r = client.put(
        "/api/journal/2026-03-19",
        json={"date": "2026-03-19", "content": "x" * 262_145, "mood": 3},
        headers=auth_headers,
    )
    assert r.status_code == 413


def test_journal_content_rejected_at_dos_guard(client, auth_headers):
    # Above the 1 MB Pydantic request-body guard → 422 before the handler.
    r = client.put(
        "/api/journal/2026-03-20",
        json={"date": "2026-03-20", "content": "x" * 1_000_001, "mood": 3},
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_journal_template_rejected_at_soft_row_cap(client, auth_headers):
    # Over the 256 KB soft per-row cap (under the 1 MB Pydantic guard) → 413.
    r = client.post(
        "/api/journal/templates",
        json={"name": "T", "content": "x" * 262_145},
        headers=auth_headers,
    )
    assert r.status_code == 413
