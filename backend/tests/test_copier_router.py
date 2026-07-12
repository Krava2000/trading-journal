import json


def _master_payload():
    return {"terminal_path": "C:/mt5_copier/master/terminal64.exe",
            "login": 100, "server": "Broker-Live", "investor_password": "inv-pw"}


def _slave_payload(name="s1"):
    return {"name": name, "terminal_path": "C:/mt5_copier/slave_1/terminal64.exe",
            "login": 200, "server": "FTMO-Live", "password": "trade-pw",
            "risk_pct": 50}


def test_copier_requires_admin(client, auth_headers):
    assert client.get("/api/admin/copier/status", headers=auth_headers).status_code == 403


def test_master_put_get_masks_password(client, admin_headers):
    r = client.put("/api/admin/copier/master", json=_master_payload(), headers=admin_headers)
    assert r.status_code == 200
    r = client.get("/api/admin/copier/master", headers=admin_headers)
    body = r.json()
    assert body["login"] == 100 and body["has_password"] is True
    assert "investor_password" not in body


def test_slave_crud_and_risk_pct_validation(client, admin_headers):
    r = client.post("/api/admin/copier/slaves", json=_slave_payload(), headers=admin_headers)
    assert r.status_code == 200
    sid = r.json()["id"]

    bad = _slave_payload("s2") | {"risk_pct": 0}
    assert client.post("/api/admin/copier/slaves", json=bad, headers=admin_headers).status_code == 422

    r = client.put(f"/api/admin/copier/slaves/{sid}", json={"risk_pct": 75, "enabled": True},
                   headers=admin_headers)
    assert r.status_code == 200
    listed = client.get("/api/admin/copier/slaves", headers=admin_headers).json()
    assert listed[0]["risk_pct"] == 75 and listed[0]["enabled"] is True
    assert "password" not in listed[0]

    assert client.delete(f"/api/admin/copier/slaves/{sid}", headers=admin_headers).status_code == 200
    assert client.get("/api/admin/copier/slaves", headers=admin_headers).json() == []


def test_toggle_kill_switch(client, admin_headers):
    client.put("/api/admin/copier/master", json=_master_payload(), headers=admin_headers)
    r = client.post("/api/admin/copier/toggle", json={"enabled": True}, headers=admin_headers)
    assert r.status_code == 200 and r.json()["enabled"] is True
    r = client.post("/api/admin/copier/toggle", json={"enabled": False}, headers=admin_headers)
    assert r.json()["enabled"] is False


def test_status_shape(client, admin_headers):
    r = client.get("/api/admin/copier/status", headers=admin_headers)
    body = r.json()
    assert set(body.keys()) >= {"master", "components", "slaves", "orphans",
                                "missed", "unmapped_symbols"}


def test_command_enqueue_and_read(client, admin_headers):
    client.put("/api/admin/copier/master", json=_master_payload(), headers=admin_headers)
    r = client.post("/api/admin/copier/slaves", json=_slave_payload(), headers=admin_headers)
    sid = r.json()["id"]
    r = client.post("/api/admin/copier/command",
                    json={"cmd": "close_orphans", "args": {"slave_id": sid}},
                    headers=admin_headers)
    assert r.status_code == 200
    cid = r.json()["id"]
    r = client.get(f"/api/admin/copier/command/{cid}", headers=admin_headers)
    assert r.json()["status"] == "pending"
    bad = client.post("/api/admin/copier/command", json={"cmd": "rm_rf", "args": {}},
                      headers=admin_headers)
    assert bad.status_code == 422


def test_log_pagination_and_error_filter(client, admin_headers, db_session):
    from backend.models import CopierLog
    for i in range(3):
        db_session.add(CopierLog(event="copy_open", master_ticket=i))
    db_session.add(CopierLog(event="copy_failed", error="no money"))
    db_session.commit()
    r = client.get("/api/admin/copier/log?page=1&page_size=2", headers=admin_headers)
    body = r.json()
    assert body["total"] == 4 and len(body["items"]) == 2
    r = client.get("/api/admin/copier/log?errors_only=true", headers=admin_headers)
    assert [i["event"] for i in r.json()["items"]] == ["copy_failed"]


ALL_ENDPOINTS = [
    ("get", "/api/admin/copier/master"), ("put", "/api/admin/copier/master"),
    ("post", "/api/admin/copier/toggle"),
    ("get", "/api/admin/copier/slaves"), ("post", "/api/admin/copier/slaves"),
    ("put", "/api/admin/copier/slaves/1"), ("delete", "/api/admin/copier/slaves/1"),
    ("get", "/api/admin/copier/symbol-map"), ("post", "/api/admin/copier/symbol-map"),
    ("delete", "/api/admin/copier/symbol-map/1"),
    ("get", "/api/admin/copier/status"), ("get", "/api/admin/copier/log"),
    ("post", "/api/admin/copier/command"), ("get", "/api/admin/copier/command/1"),
]


def test_every_endpoint_rejects_non_admin(client, auth_headers):
    """Security sweep: ALL 14 endpoints must 403 a non-admin (deps run before
    body validation, so an empty JSON body cannot turn this into a 422)."""
    for method, path in ALL_ENDPOINTS:
        kwargs = {"headers": auth_headers}
        if method in ("post", "put"):
            kwargs["json"] = {}
        resp = getattr(client, method)(path, **kwargs)
        assert resp.status_code == 403, f"{method.upper()} {path} -> {resp.status_code}"


def test_slave_update_empty_password_keeps_existing(client, admin_headers, db_session):
    from backend.models import CopierSlave
    r = client.post("/api/admin/copier/slaves", json=_slave_payload(), headers=admin_headers)
    sid = r.json()["id"]
    r = client.put(f"/api/admin/copier/slaves/{sid}", json={"password": "", "risk_pct": 60},
                   headers=admin_headers)
    assert r.status_code == 200
    row = db_session.get(CopierSlave, sid)
    assert row.password == "trade-pw" and row.risk_pct == 60


def test_slave_update_null_field_is_ignored(client, admin_headers):
    r = client.post("/api/admin/copier/slaves", json=_slave_payload("s3"), headers=admin_headers)
    sid = r.json()["id"]
    r = client.put(f"/api/admin/copier/slaves/{sid}", json={"name": None}, headers=admin_headers)
    assert r.status_code == 200 and r.json()["name"] == "s3"


def test_validation_upper_bounds(client, admin_headers):
    bad = _slave_payload("b1") | {"risk_pct": 1001}
    assert client.post("/api/admin/copier/slaves", json=bad, headers=admin_headers).status_code == 422
    bad = _slave_payload("b2") | {"deviation_points": 2000}
    assert client.post("/api/admin/copier/slaves", json=bad, headers=admin_headers).status_code == 422


def test_master_double_put_single_row(client, admin_headers, db_session):
    from backend.models import CopierMaster
    assert client.put("/api/admin/copier/master", json=_master_payload(),
                      headers=admin_headers).status_code == 200
    p2 = _master_payload() | {"server": "Broker-Live-2", "investor_password": ""}
    assert client.put("/api/admin/copier/master", json=p2, headers=admin_headers).status_code == 200
    rows = db_session.query(CopierMaster).all()
    assert len(rows) == 1 and rows[0].id == 1 and rows[0].server == "Broker-Live-2"
    assert rows[0].investor_password == "inv-pw"      # empty string kept existing


def test_log_page_size_capped(client, admin_headers, db_session):
    from backend.models import CopierLog
    db_session.add_all([CopierLog(event="e") for _ in range(205)])
    db_session.commit()
    r = client.get("/api/admin/copier/log?page_size=999", headers=admin_headers)
    assert len(r.json()["items"]) == 200


def test_delete_slave_cascades_children(client, admin_headers, db_session):
    from backend.models import CopierPositionMap, CopierSymbolMap
    r = client.post("/api/admin/copier/slaves", json=_slave_payload("cascade"), headers=admin_headers)
    sid = r.json()["id"]
    db_session.add(CopierSymbolMap(slave_id=sid, master_symbol="EURUSD", slave_symbol="EURUSD.r"))
    db_session.add(CopierPositionMap(master_ticket=1, slave_id=sid, slave_ticket=2,
                                     kind="position", state="open"))
    db_session.commit()
    assert client.delete(f"/api/admin/copier/slaves/{sid}", headers=admin_headers).status_code == 200
    assert db_session.query(CopierSymbolMap).count() == 0
    assert db_session.query(CopierPositionMap).count() == 0


def test_slave_rejects_master_login(client, admin_headers):
    """Slave login+server identical to the master's is a self-copy feedback
    loop (each copied open would be re-seen as a new master open)."""
    client.put("/api/admin/copier/master", json=_master_payload(), headers=admin_headers)
    master = _master_payload()
    bad = _slave_payload("s-loop") | {"login": master["login"], "server": master["server"]}
    r = client.post("/api/admin/copier/slaves", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_slave_rejects_master_terminal_path(client, admin_headers):
    """A slave sharing the master's terminal_path means two processes
    re-logging one terminal -> wrong-account fills."""
    client.put("/api/admin/copier/master", json=_master_payload(), headers=admin_headers)
    bad = _slave_payload("s-term") | {"terminal_path": _master_payload()["terminal_path"]}
    r = client.post("/api/admin/copier/slaves", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_slave_rejects_duplicate_terminal_path(client, admin_headers):
    r = client.post("/api/admin/copier/slaves", json=_slave_payload("s-a"), headers=admin_headers)
    assert r.status_code == 200
    r = client.post("/api/admin/copier/slaves", json=_slave_payload("s-b"), headers=admin_headers)
    assert r.status_code == 400


def test_master_rejects_slave_terminal_path(client, admin_headers):
    """Editing the master onto a slave's terminal_path means two processes
    re-logging one terminal -> wrong-account fills."""
    client.put("/api/admin/copier/master", json=_master_payload(), headers=admin_headers)
    client.post("/api/admin/copier/slaves", json=_slave_payload(), headers=admin_headers)
    bad = _master_payload() | {"terminal_path": _slave_payload()["terminal_path"]}
    r = client.put("/api/admin/copier/master", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_master_rejects_slave_login(client, admin_headers):
    """Editing the master onto a slave's login+server is a self-copy loop."""
    client.put("/api/admin/copier/master", json=_master_payload(), headers=admin_headers)
    slave = _slave_payload()
    client.post("/api/admin/copier/slaves", json=slave, headers=admin_headers)
    bad = _master_payload() | {"login": slave["login"], "server": slave["server"]}
    r = client.put("/api/admin/copier/master", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_master_setup_no_slaves_ok(client, admin_headers):
    """First-time master setup with no slaves: the guard is a no-op -> 200."""
    r = client.put("/api/admin/copier/master", json=_master_payload(), headers=admin_headers)
    assert r.status_code == 200


# ── Second Fable review, Group D ─────────────────────────────────────────────

def test_slave_rejects_master_terminal_path_variant(client, admin_headers):
    """I2: on Windows `c:\\MT5_COPIER\\MASTER\\terminal64.exe` and
    `C:/mt5_copier/master/terminal64.exe` are the SAME terminal — a slash/case
    variant must not bypass the master-path collision guard."""
    client.put("/api/admin/copier/master", json=_master_payload(), headers=admin_headers)
    bad = _slave_payload("s-var") | {"terminal_path": "c:\\MT5_COPIER\\MASTER\\terminal64.exe"}
    r = client.post("/api/admin/copier/slaves", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_slave_rejects_duplicate_terminal_path_variant(client, admin_headers):
    """I2: slash/case variant of ANOTHER SLAVE's terminal_path -> 400."""
    assert client.post("/api/admin/copier/slaves", json=_slave_payload("s-a"),
                       headers=admin_headers).status_code == 200
    bad = _slave_payload("s-b") | {
        "terminal_path": "c:\\mt5_copier\\slave_1\\TERMINAL64.EXE",
        "login": 300, "server": "Other-Live"}          # only the path collides
    r = client.post("/api/admin/copier/slaves", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_master_rejects_slave_terminal_path_variant(client, admin_headers):
    """I2 symmetric: editing the master onto a slash/case variant of a slave's
    terminal_path -> 400."""
    client.put("/api/admin/copier/master", json=_master_payload(), headers=admin_headers)
    client.post("/api/admin/copier/slaves", json=_slave_payload(), headers=admin_headers)
    bad = _master_payload() | {"terminal_path": "C:\\mt5_copier\\SLAVE_1\\terminal64.exe"}
    r = client.put("/api/admin/copier/master", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_slave_rejects_duplicate_login_server(client, admin_headers):
    """I3: two slave rows on one real account -> supervisor spawns two
    executors -> every master open copied twice (2x size). Same login+server
    (even with a different terminal folder) must 400."""
    assert client.post("/api/admin/copier/slaves", json=_slave_payload("s-a"),
                       headers=admin_headers).status_code == 200
    dup = _slave_payload("s-dup") | {"terminal_path": "C:/mt5_copier/slave_2/terminal64.exe"}
    r = client.post("/api/admin/copier/slaves", json=dup, headers=admin_headers)
    assert r.status_code == 400


def test_second_slave_distinct_identity_ok(client, admin_headers):
    """I3 control: a genuinely different second slave (own login, own terminal)
    still succeeds — same server alone is not a collision."""
    assert client.post("/api/admin/copier/slaves", json=_slave_payload("s-a"),
                       headers=admin_headers).status_code == 200
    ok = _slave_payload("s-b") | {"terminal_path": "C:/mt5_copier/slave_2/terminal64.exe",
                                  "login": 300}
    r = client.post("/api/admin/copier/slaves", json=ok, headers=admin_headers)
    assert r.status_code == 200


def test_slave_update_collides_login_server(client, admin_headers):
    """I3: updating a slave onto another slave's login+server -> 400 (and the
    row keeps its old values)."""
    client.post("/api/admin/copier/slaves", json=_slave_payload("s-a"), headers=admin_headers)
    ok = _slave_payload("s-b") | {"terminal_path": "C:/mt5_copier/slave_2/terminal64.exe",
                                  "login": 300}
    r = client.post("/api/admin/copier/slaves", json=ok, headers=admin_headers)
    sid = r.json()["id"]
    r = client.put(f"/api/admin/copier/slaves/{sid}", json={"login": 200},
                   headers=admin_headers)
    assert r.status_code == 400
    listed = client.get("/api/admin/copier/slaves", headers=admin_headers).json()
    assert [s["login"] for s in listed] == [200, 300]  # rollback kept old value


def test_login_zero_rejected(client, admin_headers):
    """Minor: login is an MT5 account number — 0/negative is always a typo."""
    bad_master = _master_payload() | {"login": 0}
    assert client.put("/api/admin/copier/master", json=bad_master,
                      headers=admin_headers).status_code == 422
    bad_slave = _slave_payload("v-login") | {"login": 0}
    assert client.post("/api/admin/copier/slaves", json=bad_slave,
                       headers=admin_headers).status_code == 422


def test_empty_terminal_path_or_server_rejected(client, admin_headers):
    for field in ("terminal_path", "server"):
        bad = _master_payload() | {field: ""}
        assert client.put("/api/admin/copier/master", json=bad,
                          headers=admin_headers).status_code == 422, field
        bad = _slave_payload(f"v-{field}") | {field: ""}
        assert client.post("/api/admin/copier/slaves", json=bad,
                           headers=admin_headers).status_code == 422, field


def test_slave_update_rejects_zero_login_and_empty_path(client, admin_headers):
    """Same holes via PUT: partial update with login=0 or terminal_path='' -> 422."""
    r = client.post("/api/admin/copier/slaves", json=_slave_payload("v-upd"), headers=admin_headers)
    sid = r.json()["id"]
    assert client.put(f"/api/admin/copier/slaves/{sid}", json={"login": 0},
                      headers=admin_headers).status_code == 422
    assert client.put(f"/api/admin/copier/slaves/{sid}", json={"terminal_path": ""},
                      headers=admin_headers).status_code == 422


def test_symbol_map_nonexistent_slave_404(client, admin_headers):
    """Minor: POST /symbol-map with a bad slave_id must 404, not 500 on the FK."""
    r = client.post("/api/admin/copier/symbol-map",
                    json={"slave_id": 99999, "master_symbol": "EURUSD",
                          "slave_symbol": "EURUSD.r"},
                    headers=admin_headers)
    assert r.status_code == 404


def test_delete_slave_removes_status_row(client, admin_headers, db_session):
    """Minor: the daemon's heartbeat row is keyed by component name (no FK);
    delete_slave must remove it or /status renders a phantom card forever."""
    from backend.models import CopierStatus
    r = client.post("/api/admin/copier/slaves", json=_slave_payload("st"), headers=admin_headers)
    sid = r.json()["id"]
    db_session.add(CopierStatus(component=f"slave_{sid}", state="ok"))
    db_session.commit()
    assert client.delete(f"/api/admin/copier/slaves/{sid}", headers=admin_headers).status_code == 200
    assert db_session.query(CopierStatus).filter_by(component=f"slave_{sid}").count() == 0


def test_unmapped_excludes_mapped(client, admin_headers, db_session):
    """status.unmapped_symbols must stop showing a symbol once it has a
    copier_symbol_map row, even though the symbol_unmapped log row (90-day
    retention) is still there."""
    from backend.models import CopierLog
    db_session.add(CopierLog(event="symbol_unmapped", symbol="EURUSD"))
    db_session.commit()
    r = client.get("/api/admin/copier/status", headers=admin_headers)
    assert "EURUSD" in r.json()["unmapped_symbols"]

    r = client.post("/api/admin/copier/slaves", json=_slave_payload("sm"), headers=admin_headers)
    sid = r.json()["id"]
    r = client.post("/api/admin/copier/symbol-map",
                    json={"slave_id": sid, "master_symbol": "EURUSD", "slave_symbol": "EURUSD.r"},
                    headers=admin_headers)
    assert r.status_code == 200

    r = client.get("/api/admin/copier/status", headers=admin_headers)
    assert "EURUSD" not in r.json()["unmapped_symbols"]


def test_status_marks_stale_components(client, admin_headers, db_session):
    """A heartbeat older than STATUS_STALE_S ⇒ stale=True (process is down),
    so a stopped daemon can't keep reading 'ok'."""
    from datetime import datetime, timezone, timedelta
    from backend.models import CopierStatus
    db_session.add(CopierStatus(component="supervisor", state="ok",
                                last_beat=datetime.now(timezone.utc)))
    db_session.add(CopierStatus(component="watcher", state="ok",
                                last_beat=datetime.now(timezone.utc) - timedelta(seconds=120)))
    db_session.commit()
    body = client.get("/api/admin/copier/status", headers=admin_headers).json()
    comps = {c["component"]: c for c in body["components"]}
    assert comps["supervisor"]["stale"] is False
    assert comps["watcher"]["stale"] is True
    assert body["daemon_alive"] is True                 # supervisor beat is fresh


def test_status_daemon_down_when_supervisor_stale(client, admin_headers, db_session):
    from datetime import datetime, timezone, timedelta
    from backend.models import CopierStatus
    db_session.add(CopierStatus(component="supervisor", state="ok",
                                last_beat=datetime.now(timezone.utc) - timedelta(seconds=120)))
    db_session.commit()
    body = client.get("/api/admin/copier/status", headers=admin_headers).json()
    assert body["daemon_alive"] is False                # stale supervisor = daemon down


def test_status_daemon_down_when_no_components(client, admin_headers):
    body = client.get("/api/admin/copier/status", headers=admin_headers).json()
    assert body["daemon_alive"] is False                # no supervisor row at all
