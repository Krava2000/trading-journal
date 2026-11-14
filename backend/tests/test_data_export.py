"""GET /api/export/all — the user's whole dataset as one ZIP (service shutdown)."""
import csv
import io
import json
import zipfile
from datetime import datetime, timezone

import pytest

from backend.models import (
    Account, AIMentorMessage, Confluence, ConfluenceCheckItem, DailyNote,
    MentorConnection, Rule, SupportTicket, Tag, TicketMessage, Trade,
    TradeConfluence, TradeImage, TradeRuleCheck, TradeSetupCheck, TradeTag, User,
)
from backend.routers import export as export_mod
from backend.tests.conftest import TestSession

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    (root / "journal").mkdir(parents=True)
    monkeypatch.setattr(export_mod, "UPLOADS_DIR", root)
    monkeypatch.setattr(export_mod, "JOURNAL_UPLOADS_DIR", root / "journal")
    return root


def _make_user(db, username):
    u = User(email=f"{username}@test.com", username=username, hashed_password="x", is_verified=True)
    db.add(u)
    db.flush()
    return u


def _seed(db, user, uploads, label):
    """One of everything for ``user``; ``label`` marks it in names/notes."""
    acc = Account(
        user_id=user.id, name=f"{label} account", initial_balance=1000, currency="USD",
        mt5_login=123, mt5_password=f"{label}-mt5-secret",
        bybit_api_key=f"{label}-bybit-key", bybit_api_secret=f"{label}-bybit-secret",
    )
    db.add(acc)
    db.flush()
    trade = Trade(
        account_id=acc.id, user_id=user.id, symbol="EURUSD", direction="buy", status="closed",
        entry_price=1.1, exit_price=1.2, lots=1, profit_loss=100,
        open_time=datetime(2026, 3, 1, 10, tzinfo=timezone.utc),
        close_time=datetime(2026, 3, 1, 12, tzinfo=timezone.utc),
        notes=f"{label} note: =HYPERLINK(\"x\")",
    )
    db.add(trade)
    tag = Tag(user_id=user.id, name=f"{label}-tag")
    conf = Confluence(user_id=user.id, name=f"{label}-setup")
    rule = Rule(user_id=user.id, name=f"{label}-rule")
    db.add_all([tag, conf, rule])
    db.flush()
    item = ConfluenceCheckItem(confluence_id=conf.id, name=f"{label}-check")
    db.add(item)
    db.flush()
    db.add_all([
        TradeTag(trade_id=trade.id, tag_id=tag.id),
        TradeConfluence(trade_id=trade.id, confluence_id=conf.id),
        TradeRuleCheck(trade_id=trade.id, rule_id=rule.id, followed=False),
        TradeSetupCheck(trade_id=trade.id, check_item_id=item.id, followed=True),
    ])
    shot = f"{label}_shot.png"
    (uploads / shot).write_bytes(PNG)
    db.add(TradeImage(trade_id=trade.id, file_path=shot))

    jimg = f"journal_{user.id}_abc123.png"
    (uploads / "journal" / jimg).write_bytes(PNG)
    db.add(DailyNote(
        user_id=user.id, date="2026-03-01", mood=4,
        content=f'<p>{label} diary</p><img src="http://localhost:8000/api/uploads/journal/{jimg}">',
    ))
    ticket = SupportTicket(user_id=user.id, subject=f"{label} ticket")
    db.add(ticket)
    db.flush()
    db.add(TicketMessage(ticket_id=ticket.id, sender="user", body=f"{label} message"))
    db.add_all([
        AIMentorMessage(user_id=user.id, question=f"{label} q", answer="a", is_visible=True),
        AIMentorMessage(user_id=user.id, question=f"{label} deleted q", answer="a", is_visible=False),
    ])
    db.commit()
    return trade


def _download(client, headers, **params):
    resp = client.get("/api/export/all", headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"
    assert "attachment" in resp.headers["content-disposition"]
    return zipfile.ZipFile(io.BytesIO(resp.content))


def _all_text(zf):
    return "\n".join(
        zf.read(n).decode("utf-8", "replace") for n in zf.namelist()
        if n.endswith((".json", ".csv", ".html", ".txt"))
    )


def test_export_has_everything_and_no_secrets(client, auth_headers, uploads):
    db = TestSession()
    try:
        me = db.query(User).filter(User.username == "trader").first()
        trade = _seed(db, me, uploads, "mine")
        trade_id, my_id = trade.id, me.id
    finally:
        db.close()

    zf = _download(client, auth_headers)
    names = set(zf.namelist())
    for expected in (
        "README.txt", "profile.json", "accounts.json", "trades.csv", "trades.json",
        "journal/notes.json", "journal/2026-03-01.html", f"journal/images/journal_{my_id}_abc123.png",
        f"trade_images/{trade_id}_mine_shot.png", "tags.json", "rules.json", "setups.json",
        "support_tickets.json", "ai/mentor_messages.json",
    ):
        assert expected in names, expected

    trades = json.loads(zf.read("trades.json"))
    assert len(trades) == 1
    t = trades[0]
    assert t["account"] == "mine account"
    assert t["tags"] == ["mine-tag"]
    assert t["setups"] == ["mine-setup"]
    assert t["rule_checks"] == [{"rule": "mine-rule", "followed": False}]
    assert t["setup_checks"] == [{"item": "mine-check", "followed": True}]
    assert t["open_time"].startswith("2026-03-01T10:00:00")
    assert zf.read(t["screenshots"][0]["file"]) == PNG

    # Journal page points at the archived image, not the dead server URL.
    page = zf.read("journal/2026-03-01.html").decode()
    assert f'src="images/journal_{my_id}_abc123.png"' in page
    assert "localhost:8000" not in page

    setups = json.loads(zf.read("setups.json"))
    assert setups[0]["checklist"][0]["name"] == "mine-check"
    tickets = json.loads(zf.read("support_tickets.json"))
    assert tickets[0]["messages"][0]["body"] == "mine message"
    ai = json.loads(zf.read("ai/mentor_messages.json"))
    assert [m["question"] for m in ai] == ["mine q"]  # hidden = deleted by the user

    text = _all_text(zf)
    for secret in ("mine-mt5-secret", "mine-bybit-key", "mine-bybit-secret", "hashed_password"):
        assert secret not in text
    acc = json.loads(zf.read("accounts.json"))[0]
    assert acc["mt5_login"] == 123
    assert "mt5_password" not in acc and "bybit_api_key" not in acc


def test_csv_opens_in_excel_and_neutralises_formulas(client, auth_headers, uploads):
    db = TestSession()
    try:
        me = db.query(User).filter(User.username == "trader").first()
        _seed(db, me, uploads, "mine")
    finally:
        db.close()

    raw = _download(client, auth_headers).read("trades.csv")
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM → Excel reads UTF-8
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    assert len(rows) == 1
    row = rows[0]
    assert row["symbol"] == "EURUSD"
    assert row["profit_loss"] == "100.0"
    assert row["rules"] == "mine-rule: no"
    assert row["notes"].startswith("mine note")

    # A note that IS a formula is kept as text.
    db = TestSession()
    try:
        t = db.query(Trade).first()
        t.notes = "=1+1"
        db.commit()
    finally:
        db.close()
    raw = _download(client, auth_headers).read("trades.csv")
    row = next(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    assert row["notes"] == "'=1+1"


def test_export_never_includes_another_users_data(client, auth_headers, uploads):
    db = TestSession()
    try:
        me = db.query(User).filter(User.username == "trader").first()
        other = _make_user(db, "other")
        _seed(db, me, uploads, "mine")
        _seed(db, other, uploads, "theirs")
        # Even as their mentor, the export is the caller's own data only.
        db.add(MentorConnection(mentor_user_id=me.id, student_user_id=other.id))
        db.commit()
        other_id = other.id
    finally:
        db.close()

    for params in ({}, {"student_id": other_id}):
        zf = _download(client, auth_headers, **params)
        text = _all_text(zf)
        assert "mine diary" in text
        assert "theirs" not in text
        assert not any("theirs" in n or f"journal_{other_id}_" in n for n in zf.namelist())


def test_export_requires_login(client):
    assert client.get("/api/export/all").status_code == 401


def test_export_rate_limited(client, auth_headers, uploads):
    for _ in range(export_mod.data_export_limiter.max_attempts):
        assert client.get("/api/export/all", headers=auth_headers).status_code == 200
    assert client.get("/api/export/all", headers=auth_headers).status_code == 429
