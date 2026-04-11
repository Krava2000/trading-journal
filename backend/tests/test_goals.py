import pytest


def _create_trade(client, headers, account_id, **overrides):
    payload = {
        "account_id": account_id,
        "symbol": "XAUUSD",
        "direction": "buy",
        "entry_price": 2000.0,
        "exit_price": 2050.0,
        "lots": 1.0,
        "profit_loss": 500.0,
        "status": "closed",
        "open_time": "2026-03-10T10:00:00",
        "close_time": "2026-03-10T14:00:00",
    }
    payload.update(overrides)
    resp = client.post("/api/trades/", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


class TestGoalsCRUD:

    def test_create_monthly_goal(self, client, auth_headers):
        resp = client.post("/api/goals/", json={
            "title": "March profit target",
            "period": "2026-03",
            "period_type": "monthly",
            "target_type": "profit",
            "target_value": 1000,
        }, headers=auth_headers)
        assert resp.status_code == 201
        data = resp.json()
        assert data["title"] == "March profit target"
        assert data["period"] == "2026-03"
        assert data["period_type"] == "monthly"
        assert data["target_type"] == "profit"
        assert data["target_value"] == 1000
        assert "id" in data
        assert "created_at" in data

    def test_create_weekly_goal(self, client, auth_headers):
        resp = client.post("/api/goals/", json={
            "title": "Weekly trades target",
            "period": "2026-W10",
            "period_type": "weekly",
            "target_type": "trades",
            "target_value": 5,
        }, headers=auth_headers)
        assert resp.status_code == 201
        data = resp.json()
        assert data["period"] == "2026-W10"
        assert data["period_type"] == "weekly"
        assert data["target_type"] == "trades"

    def test_list_goals_has_progress_fields(self, client, auth_headers):
        client.post("/api/goals/", json={
            "title": "Goal 1",
            "period": "2026-03",
            "period_type": "monthly",
            "target_type": "profit",
            "target_value": 500,
        }, headers=auth_headers)

        resp = client.get("/api/goals/", headers=auth_headers)
        assert resp.status_code == 200
        goals = resp.json()
        assert len(goals) == 1
        assert "current_value" in goals[0]
        assert "progress_pct" in goals[0]

    def test_delete_goal(self, client, auth_headers):
        goal_id = client.post("/api/goals/", json={
            "title": "Temp goal",
            "period": "2026-04",
            "period_type": "monthly",
            "target_type": "profit",
            "target_value": 100,
        }, headers=auth_headers).json()["id"]

        resp = client.delete(f"/api/goals/{goal_id}", headers=auth_headers)
        assert resp.status_code == 204

        goals = client.get("/api/goals/", headers=auth_headers).json()
        assert len(goals) == 0

    def test_delete_nonexistent_goal(self, client, auth_headers):
        resp = client.delete("/api/goals/9999", headers=auth_headers)
        assert resp.status_code == 404


class TestGoalProgress:

    def test_profit_goal_progress_with_trades(self, client, auth_headers, account):
        # Create two closed trades in March 2026 with $500 profit each
        _create_trade(client, auth_headers, account["id"], profit_loss=500.0)
        _create_trade(client, auth_headers, account["id"],
                      profit_loss=300.0,
                      open_time="2026-03-12T10:00:00",
                      close_time="2026-03-12T14:00:00")

        # Create profit goal for $1000
        client.post("/api/goals/", json={
            "title": "March profit",
            "period": "2026-03",
            "period_type": "monthly",
            "target_type": "profit",
            "target_value": 1000,
        }, headers=auth_headers)

        goals = client.get("/api/goals/", headers=auth_headers).json()
        assert len(goals) == 1
        assert goals[0]["current_value"] == 800.0  # 500 + 300
        assert goals[0]["progress_pct"] == 80.0

    def test_trades_count_goal(self, client, auth_headers, account):
        _create_trade(client, auth_headers, account["id"])
        _create_trade(client, auth_headers, account["id"],
                      open_time="2026-03-11T10:00:00",
                      close_time="2026-03-11T14:00:00")

        client.post("/api/goals/", json={
            "title": "Trade count",
            "period": "2026-03",
            "period_type": "monthly",
            "target_type": "trades",
            "target_value": 5,
        }, headers=auth_headers)

        goals = client.get("/api/goals/", headers=auth_headers).json()
        assert goals[0]["current_value"] == 2.0
        assert goals[0]["progress_pct"] == 40.0

    def test_winrate_goal(self, client, auth_headers, account):
        _create_trade(client, auth_headers, account["id"], profit_loss=500.0)
        _create_trade(client, auth_headers, account["id"],
                      profit_loss=-200.0,
                      open_time="2026-03-11T10:00:00",
                      close_time="2026-03-11T14:00:00")

        client.post("/api/goals/", json={
            "title": "Winrate target",
            "period": "2026-03",
            "period_type": "monthly",
            "target_type": "winrate",
            "target_value": 60,
        }, headers=auth_headers)

        goals = client.get("/api/goals/", headers=auth_headers).json()
        # 1 win / 2 trades = 50%
        assert goals[0]["current_value"] == 50.0
        assert goals[0]["progress_pct"] == 83.3  # (50/60)*100 = 83.33 -> 83.3

    def test_goal_no_trades_zero_progress(self, client, auth_headers, account):
        client.post("/api/goals/", json={
            "title": "Empty goal",
            "period": "2026-06",
            "period_type": "monthly",
            "target_type": "profit",
            "target_value": 1000,
        }, headers=auth_headers)

        goals = client.get("/api/goals/", headers=auth_headers).json()
        assert goals[0]["current_value"] == 0.0
        assert goals[0]["progress_pct"] == 0.0

    def test_goal_progress_capped_at_100(self, client, auth_headers, account):
        _create_trade(client, auth_headers, account["id"], profit_loss=2000.0)

        client.post("/api/goals/", json={
            "title": "Easy goal",
            "period": "2026-03",
            "period_type": "monthly",
            "target_type": "profit",
            "target_value": 500,
        }, headers=auth_headers)

        goals = client.get("/api/goals/", headers=auth_headers).json()
        assert goals[0]["current_value"] == 2000.0
        assert goals[0]["progress_pct"] == 100.0

    def test_goal_scoped_to_account(self, client, auth_headers, account):
        # Create a second account
        resp = client.post("/api/accounts/", json={
            "name": "Other Account",
            "initial_balance": 5000.0,
            "account_type": "demo",
            "currency": "USD",
        }, headers=auth_headers)
        account2 = resp.json()

        _create_trade(client, auth_headers, account["id"], profit_loss=500.0)
        _create_trade(client, auth_headers, account2["id"],
                      profit_loss=300.0,
                      open_time="2026-03-11T10:00:00",
                      close_time="2026-03-11T14:00:00")

        # Goal scoped to account1 only
        client.post("/api/goals/", json={
            "title": "Account1 profit",
            "period": "2026-03",
            "period_type": "monthly",
            "target_type": "profit",
            "target_value": 1000,
            "account_id": account["id"],
        }, headers=auth_headers)

        goals = client.get("/api/goals/", headers=auth_headers).json()
        assert goals[0]["current_value"] == 500.0  # only account1 trade
