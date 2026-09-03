"""End-to-end tests for the cTrader OAuth router (authorize / callback / link).

HTTP-level coverage — state handling, encryption of stored tokens, the
feature-flag gate. Network I/O to Spotware is mocked at the module level.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from backend import ctrader_oauth as oauth
from backend.routers import ctrader_oauth as router_mod
from backend.tests.conftest import TestSession


@pytest.fixture(autouse=True)
def _reset_handshake_store():
    """Handshakes are module-global; isolate tests so the _run_callback helper
    can pick the state we just minted, not stale ones left by siblings."""
    with router_mod._handshake_lock:
        router_mod._handshake_store.clear()
    yield
    with router_mod._handshake_lock:
        router_mod._handshake_store.clear()


@pytest.fixture(autouse=True)
def enable_feature_flag(monkeypatch):
    """The router is 404'd when disabled — flip the flag for the whole module."""
    monkeypatch.setattr(oauth.settings, "CTRADER_ENABLED", True)
    monkeypatch.setattr(oauth.settings, "CTRADER_CLIENT_ID", "test-client")
    monkeypatch.setattr(oauth.settings, "CTRADER_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(oauth.settings, "CTRADER_REDIRECT_URI",
                        "http://testserver/api/accounts/ctrader/callback")
    # The router module reads settings via the same object, so this is enough
    from backend import config as cfg
    monkeypatch.setattr(cfg.settings, "CTRADER_ENABLED", True)
    monkeypatch.setattr(cfg.settings, "CTRADER_CLIENT_ID", "test-client")
    monkeypatch.setattr(cfg.settings, "CTRADER_CLIENT_SECRET", "test-secret")


class TestAuthorizeEndpoint:
    def test_feature_flag_off_returns_404(self, client, auth_headers, monkeypatch):
        monkeypatch.setattr(oauth.settings, "CTRADER_ENABLED", False)
        from backend import config as cfg
        monkeypatch.setattr(cfg.settings, "CTRADER_ENABLED", False)
        r = client.post("/api/accounts/ctrader/authorize", headers=auth_headers)
        assert r.status_code == 404

    def test_authorize_returns_spotware_url_and_state(self, client, auth_headers):
        r = client.post("/api/accounts/ctrader/authorize", headers=auth_headers)
        assert r.status_code == 200
        body = r.json()
        assert body["authorize_url"].startswith("https://connect.spotware.com/apps/auth")
        assert "client_id=test-client" in body["authorize_url"]
        assert body["state"]
        assert f"state={body['state']}" in body["authorize_url"]

    def test_requires_authentication(self, client):
        r = client.post("/api/accounts/ctrader/authorize")
        # Should reject unauthenticated access; both 401 and 403 are acceptable
        # FastAPI variants depending on auth middleware.
        assert r.status_code in (401, 403)


class TestCallbackEndpoint:
    def test_unknown_state_and_no_session_returns_error_html(self, client):
        r = client.get("/api/accounts/ctrader/callback?code=abc&state=nope")
        assert r.status_code == 200
        # HTML page signals the error via postMessage payload. With unknown
        # state and no session cookie, we can't identify the user.
        assert "No active session" in r.text

    def test_successful_callback_stashes_handshake(self, client, auth_headers):
        # 1. Mint a valid state tied to the logged-in user
        authorize = client.post("/api/accounts/ctrader/authorize", headers=auth_headers).json()
        state = authorize["state"]

        # 2. Mock Spotware's token + accounts responses
        bundle = oauth.TokenBundle(
            access_token="atk", refresh_token="rtk",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        accounts_payload = [{
            "accountId": 12345, "brokerTitle": "IC Markets (EU)",
            "accountNumber": "500100", "live": False, "balance": 10000.0,
            "depositCurrency": "USD",
        }]

        with patch.object(oauth, "exchange_code", return_value=bundle), \
             patch.object(oauth, "list_trading_accounts", return_value=accounts_payload):
            r = client.get(f"/api/accounts/ctrader/callback?code=xyz&state={state}")

        assert r.status_code == 200
        # State was consumed — the authorize-state dict shouldn't remember it
        assert oauth.consume_state(state) is None
        # A link_state must be present in the HTML payload
        assert "link_state" in r.text
        assert "12345" in r.text  # picker includes the account
        assert "IC Markets" in r.text

    def test_callback_with_error_param_shows_error(self, client):
        r = client.get("/api/accounts/ctrader/callback?error=access_denied&error_description=nope")
        assert "access_denied" in r.text

    def _mock_spotware(self):
        bundle = oauth.TokenBundle(
            access_token="atk", refresh_token="rtk",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        accounts_payload = [{"accountId": 777, "brokerTitle": "Broker", "accountNumber": "1",
                             "live": False, "balance": 1.0, "depositCurrency": "USD"}]
        return patch.object(oauth, "exchange_code", return_value=bundle), \
            patch.object(oauth, "list_trading_accounts", return_value=accounts_payload)

    def test_callback_without_state_param_uses_state_cookie(self, client, auth_headers):
        """Spotware sometimes drops ``state`` from the redirect: /authorize also
        pins it in an httpOnly cookie, which the callback accepts instead."""
        r = client.post("/api/accounts/ctrader/authorize", headers=auth_headers)
        assert r.status_code == 200
        assert client.cookies.get(router_mod.STATE_COOKIE) == r.json()["state"]
        p1, p2 = self._mock_spotware()
        with p1, p2:
            r = client.get("/api/accounts/ctrader/callback?code=xyz")  # no state in URL
        assert r.status_code == 200
        assert "link_state" in r.text
        assert oauth.consume_state(client.cookies.get(router_mod.STATE_COOKIE) or "x") is None

    def test_callback_never_falls_back_to_session_cookie(self, client, auth_headers):
        """A logged-in victim whose consent popup was opened by a FOREIGN page
        has a session cookie but no state: the flow must not complete."""
        client.post("/api/auth/login", json={"username": "trader", "password": "secret123"})
        assert client.cookies.get("access_token")
        client.cookies.delete(router_mod.STATE_COOKIE)
        p1, p2 = self._mock_spotware()
        with p1 as exchange, p2:
            r = client.get("/api/accounts/ctrader/callback?code=xyz")
        assert r.status_code == 200
        assert "No active session" in r.text
        assert "link_state" not in r.text
        exchange.assert_not_called()


class TestLinkEndpoint:
    def _run_callback(self, client, auth_headers, account_id=12345, broker="IC Markets"):
        """Helper — drives authorize + mocked callback so we have a link_state."""
        state = client.post(
            "/api/accounts/ctrader/authorize", headers=auth_headers,
        ).json()["state"]
        bundle = oauth.TokenBundle(
            access_token="ACCESS_TOKEN", refresh_token="REFRESH_TOKEN",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        accounts_payload = [{
            "accountId": account_id, "brokerTitle": broker,
            "accountNumber": "55555", "live": False,
            "balance": 5000.0, "depositCurrency": "EUR",
        }]
        with patch.object(oauth, "exchange_code", return_value=bundle), \
             patch.object(oauth, "list_trading_accounts", return_value=accounts_payload):
            resp = client.get(f"/api/accounts/ctrader/callback?code=c&state={state}")
        # Pull out link_state from the handshake store directly — the
        # postMessage payload is JSON-embedded in the HTML; easier to peek
        # the store than parse.
        with router_mod._handshake_lock:
            assert len(router_mod._handshake_store) >= 1
            link_state, _ = next(iter(router_mod._handshake_store.items()))
        return link_state

    def test_link_creates_account_and_encrypts_tokens(self, client, auth_headers):
        link_state = self._run_callback(client, auth_headers)

        r = client.post(
            "/api/accounts/ctrader/link",
            headers=auth_headers,
            json={"state": link_state, "ctrader_account_ids": [12345]},
        )
        assert r.status_code == 200, r.text
        ids = r.json()["account_ids"]
        assert len(ids) == 1

        # Verify the DB row
        db = TestSession()
        from sqlalchemy import text
        from backend.models import Account
        # Raw SQL: bypass the EncryptedString TypeDecorator to see ciphertext on disk.
        raw = db.execute(
            text("SELECT ctrader_access_token, ctrader_refresh_token FROM accounts WHERE id = :id"),
            {"id": ids[0]},
        ).first()
        assert raw.ctrader_access_token != "ACCESS_TOKEN"
        assert raw.ctrader_refresh_token != "REFRESH_TOKEN"
        assert raw.ctrader_access_token.startswith("gAAAAA")
        assert raw.ctrader_refresh_token.startswith("gAAAAA")

        # ORM access: TypeDecorator decrypts transparently.
        acc = db.query(Account).filter(Account.id == ids[0]).first()
        assert acc is not None
        assert acc.ctrader_account_id == 12345
        assert acc.ctrader_access_token == "ACCESS_TOKEN"
        assert acc.ctrader_refresh_token == "REFRESH_TOKEN"
        assert acc.ctrader_broker_name == "IC Markets"
        assert acc.ctrader_needs_reauth is False
        db.close()

    def test_link_state_is_single_use(self, client, auth_headers):
        link_state = self._run_callback(client, auth_headers)
        # First use succeeds
        r1 = client.post(
            "/api/accounts/ctrader/link", headers=auth_headers,
            json={"state": link_state, "ctrader_account_ids": [12345]},
        )
        assert r1.status_code == 200
        # Second use of the same state must be rejected — no replay
        r2 = client.post(
            "/api/accounts/ctrader/link", headers=auth_headers,
            json={"state": link_state, "ctrader_account_ids": [12345]},
        )
        assert r2.status_code == 400

    def test_link_rejects_unknown_ctrader_account_id(self, client, auth_headers):
        """If the user picks an accountId that wasn't in the handshake we
        should refuse rather than silently create an empty account."""
        link_state = self._run_callback(client, auth_headers, account_id=10)
        r = client.post(
            "/api/accounts/ctrader/link", headers=auth_headers,
            json={"state": link_state, "ctrader_account_ids": [999]},
        )
        assert r.status_code == 400

    def test_relink_same_account_updates_in_place(self, client, auth_headers):
        """Reconnecting an existing cTrader account should update its tokens
        rather than create a duplicate Account row."""
        s1 = self._run_callback(client, auth_headers)
        r1 = client.post(
            "/api/accounts/ctrader/link", headers=auth_headers,
            json={"state": s1, "ctrader_account_ids": [12345]},
        )
        first_id = r1.json()["account_ids"][0]

        s2 = self._run_callback(client, auth_headers)
        r2 = client.post(
            "/api/accounts/ctrader/link", headers=auth_headers,
            json={"state": s2, "ctrader_account_ids": [12345]},
        )
        second_id = r2.json()["account_ids"][0]
        assert first_id == second_id  # same row, not a duplicate
