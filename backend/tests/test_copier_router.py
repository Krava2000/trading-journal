import json

import pytest


def _node(name="A", login=100, terminal=None, server="S", password="pw",
          parent_id=None, **extra):
    body = {"name": name, "terminal_path": terminal or f"C:/mt5_copier/{name}/terminal64.exe",
            "login": login, "server": server, "password": password}
    if parent_id is not None:
        body["parent_id"] = parent_id
    body.update(extra)
    return body


def _create(client, admin_headers, **kw):
    r = client.post("/api/admin/copier/nodes", json=_node(**kw), headers=admin_headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_copier_requires_admin(client, auth_headers):
    assert client.get("/api/admin/copier/status", headers=auth_headers).status_code == 403


def test_create_root_then_child(client, admin_headers):
    root = _create(client, admin_headers, name="A", login=100)
    assert root["parent_id"] is None and root["has_password"] is True
    child = _create(client, admin_headers, name="B", login=200, parent_id=root["id"])
    assert child["parent_id"] == root["id"]


def test_node_get_masks_password(client, admin_headers):
    _create(client, admin_headers, name="A", login=100)
    nodes = client.get("/api/admin/copier/nodes", headers=admin_headers).json()
    assert nodes[0]["login"] == 100 and nodes[0]["has_password"] is True
    assert "password" not in nodes[0]


def test_node_requires_password_on_create(client, admin_headers):
    bad = _node("nopass", 300, password=None)
    r = client.post("/api/admin/copier/nodes", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_create_child_missing_parent_404(client, admin_headers):
    r = client.post("/api/admin/copier/nodes", json=_node("orphan", 400, parent_id=9999),
                    headers=admin_headers)
    assert r.status_code == 404


def test_cycle_rejected(client, admin_headers):
    a = _create(client, admin_headers, name="A", login=100)
    b = _create(client, admin_headers, name="B", login=200, parent_id=a["id"])
    # make A's parent = B -> A->B->A cycle
    r = client.put(f"/api/admin/copier/nodes/{a['id']}", json={"parent_id": b["id"]},
                   headers=admin_headers)
    assert r.status_code == 400 and "cycle" in r.json()["detail"].lower()


def test_self_parent_rejected(client, admin_headers):
    a = _create(client, admin_headers, name="A", login=100)
    r = client.put(f"/api/admin/copier/nodes/{a['id']}", json={"parent_id": a["id"]},
                   headers=admin_headers)
    assert r.status_code == 400


def test_identity_collision_rejected(client, admin_headers):
    client.post("/api/admin/copier/nodes",
                json=_node("A", 100, server="S", password="p"), headers=admin_headers)
    r = client.post("/api/admin/copier/nodes",
                    json=_node("B", 200, terminal="C:/mt5_copier/A/terminal64.exe",
                              server="S", password="p"),  # same terminal as A
                    headers=admin_headers)
    assert r.status_code == 400


def test_delete_with_children_blocked(client, admin_headers):
    a = _create(client, admin_headers, name="A", login=100)
    _create(client, admin_headers, name="B", login=200, parent_id=a["id"])
    r = client.delete(f"/api/admin/copier/nodes/{a['id']}", headers=admin_headers)
    assert r.status_code == 400 and "child" in r.json()["detail"].lower()


def test_arm_toggle(client, admin_headers):
    assert client.post("/api/admin/copier/arm", json={"armed": True},
                       headers=admin_headers).json()["armed"] is True
    assert client.get("/api/admin/copier/control", headers=admin_headers).json()["armed"] is True
    assert client.post("/api/admin/copier/arm", json={"armed": False},
                       headers=admin_headers).json()["armed"] is False


def test_control_defaults_false_when_missing(client, admin_headers):
    r = client.get("/api/admin/copier/control", headers=admin_headers)
    assert r.status_code == 200 and r.json()["armed"] is False


def test_arm_upsert_single_row(client, admin_headers, db_session):
    from backend.models import CopierControl
    assert client.post("/api/admin/copier/arm", json={"armed": True},
                       headers=admin_headers).status_code == 200
    assert client.post("/api/admin/copier/arm", json={"armed": False},
                       headers=admin_headers).status_code == 200
    rows = db_session.query(CopierControl).all()
    assert len(rows) == 1 and rows[0].id == 1 and rows[0].armed is False


def test_tree_reflects_parent_child(client, admin_headers):
    root = _create(client, admin_headers, name="root4", login=830, server="Broker-Live")
    child = _create(client, admin_headers, name="child4", login=831, server="Broker-Live",
                    parent_id=root["id"])
    tree = client.get("/api/admin/copier/tree", headers=admin_headers).json()
    by_id = {n["id"]: n for n in tree}
    assert by_id[root["id"]]["parent_id"] is None
    assert by_id[child["id"]]["parent_id"] == root["id"]


def test_node_crud_and_risk_pct_validation(client, admin_headers):
    r = client.post("/api/admin/copier/nodes",
                    json=_node("n1", 200, server="FTMO-Live", risk_pct=50),
                    headers=admin_headers)
    assert r.status_code == 200
    nid = r.json()["id"]

    bad = _node("n2", 201, server="FTMO-Live", risk_pct=0)
    assert client.post("/api/admin/copier/nodes", json=bad, headers=admin_headers).status_code == 422

    r = client.put(f"/api/admin/copier/nodes/{nid}", json={"risk_pct": 75, "enabled": True},
                   headers=admin_headers)
    assert r.status_code == 200
    listed = client.get("/api/admin/copier/nodes", headers=admin_headers).json()
    node = next(n for n in listed if n["id"] == nid)
    assert node["risk_pct"] == 75 and node["enabled"] is True
    assert "password" not in node

    assert client.delete(f"/api/admin/copier/nodes/{nid}", headers=admin_headers).status_code == 200
    assert client.get("/api/admin/copier/nodes", headers=admin_headers).json() == []


def test_status_shape(client, admin_headers):
    r = client.get("/api/admin/copier/status", headers=admin_headers)
    body = r.json()
    assert set(body.keys()) >= {"components", "nodes", "orphans", "missed",
                                "unmapped_symbols", "daemon_alive", "armed"}


def test_status_missed_carries_volume(client, admin_headers, db_session):
    from backend.models import CopierPositionMap
    node = _create(client, admin_headers, name="A", login=100)
    db_session.add(CopierPositionMap(node_id=node["id"], parent_ticket=42,
                                     kind="position", state="missed",
                                     symbol="XAUUSD", parent_volume=0.7))
    db_session.commit()
    body = client.get("/api/admin/copier/status", headers=admin_headers).json()
    (m,) = body["missed"]
    assert (m["parent_ticket"], m["symbol"], m["parent_volume"]) == (42, "XAUUSD", 0.7)
    assert "created_at" in m


def test_copy_missed_command_accepted(client, admin_headers):
    node = _create(client, admin_headers, name="B", login=101)
    r = client.post("/api/admin/copier/command",
                    json={"cmd": "copy_missed",
                          "args": {"node_id": node["id"], "child_id": 5}},
                    headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "pending"


def test_command_enqueue_and_read(client, admin_headers):
    node = _create(client, admin_headers, name="A", login=100)
    r = client.post("/api/admin/copier/command",
                    json={"cmd": "close_orphans", "args": {"node_id": node["id"]}},
                    headers=admin_headers)
    assert r.status_code == 200
    cid = r.json()["id"]
    r = client.get(f"/api/admin/copier/command/{cid}", headers=admin_headers)
    assert r.json()["status"] == "pending"
    bad = client.post("/api/admin/copier/command", json={"cmd": "rm_rf", "args": {}},
                      headers=admin_headers)
    assert bad.status_code == 422
    ok = client.post("/api/admin/copier/command", json={"cmd": "resync_node", "args": {}},
                     headers=admin_headers)
    assert ok.status_code == 200


def test_log_pagination_and_error_filter(client, admin_headers, db_session):
    from backend.models import CopierLog
    for i in range(3):
        db_session.add(CopierLog(event="copy_open", parent_ticket=i))
    db_session.add(CopierLog(event="copy_failed", error="no money"))
    db_session.commit()
    r = client.get("/api/admin/copier/log?page=1&page_size=2", headers=admin_headers)
    body = r.json()
    assert body["total"] == 4 and len(body["items"]) == 2
    r = client.get("/api/admin/copier/log?errors_only=true", headers=admin_headers)
    assert [i["event"] for i in r.json()["items"]] == ["copy_failed"]


def test_log_filters_by_node_id(client, admin_headers, db_session):
    from backend.models import CopierLog
    db_session.add(CopierLog(event="copy_open", node_id=1))
    db_session.add(CopierLog(event="copy_open", node_id=2))
    db_session.commit()
    r = client.get("/api/admin/copier/log?node_id=1", headers=admin_headers)
    items = r.json()["items"]
    assert len(items) == 1 and items[0]["node_id"] == 1


ALL_ENDPOINTS = [
    ("get", "/api/admin/copier/nodes"), ("post", "/api/admin/copier/nodes"),
    ("put", "/api/admin/copier/nodes/1"), ("delete", "/api/admin/copier/nodes/1"),
    ("get", "/api/admin/copier/tree"),
    ("get", "/api/admin/copier/status"),
    ("post", "/api/admin/copier/arm"), ("get", "/api/admin/copier/control"),
    ("get", "/api/admin/copier/symbol-map"), ("post", "/api/admin/copier/symbol-map"),
    ("delete", "/api/admin/copier/symbol-map/1"),
    ("get", "/api/admin/copier/log"),
    ("post", "/api/admin/copier/command"), ("get", "/api/admin/copier/command/1"),
    ("post", "/api/admin/copier/nodes/1/order-action"),
]


def test_every_endpoint_rejects_non_admin(client, auth_headers):
    """Security sweep: every copier endpoint must 403 a non-admin (deps run
    before body validation, so an empty JSON body cannot turn this into a 422)."""
    for method, path in ALL_ENDPOINTS:
        kwargs = {"headers": auth_headers}
        if method in ("post", "put"):
            kwargs["json"] = {}
        resp = getattr(client, method)(path, **kwargs)
        assert resp.status_code == 403, f"{method.upper()} {path} -> {resp.status_code}"


def test_node_update_empty_password_keeps_existing(client, admin_headers, db_session):
    from backend.models import CopierNode
    r = client.post("/api/admin/copier/nodes", json=_node("n-pw", 500, password="orig-pw"),
                    headers=admin_headers)
    nid = r.json()["id"]
    r = client.put(f"/api/admin/copier/nodes/{nid}", json={"password": "", "risk_pct": 60},
                   headers=admin_headers)
    assert r.status_code == 200
    row = db_session.get(CopierNode, nid)
    assert row.password == "orig-pw" and row.risk_pct == 60


def test_node_update_null_field_is_ignored(client, admin_headers):
    r = client.post("/api/admin/copier/nodes", json=_node("n-null", 501), headers=admin_headers)
    nid = r.json()["id"]
    r = client.put(f"/api/admin/copier/nodes/{nid}", json={"name": None}, headers=admin_headers)
    assert r.status_code == 200 and r.json()["name"] == "n-null"


def test_node_update_omitting_parent_id_keeps_it(client, admin_headers):
    """Contrast case for the null-demotion test below: a PUT that never
    mentions parent_id must leave it untouched (Pydantic exclude_unset)."""
    root = _create(client, admin_headers, name="root3", login=820, server="Broker-Live")
    child = _create(client, admin_headers, name="child3", login=821, server="Broker-Live",
                    parent_id=root["id"])
    r = client.put(f"/api/admin/copier/nodes/{child['id']}", json={"risk_pct": 33},
                   headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["parent_id"] == root["id"] and r.json()["risk_pct"] == 33


def test_demote_to_root_requires_password(client, admin_headers):
    """I5/I6: an explicit {"parent_id": null} must be treated as a real
    demotion-to-root request (not silently dropped like the old blanket
    `if v is not None` filter would), and — because root vs non-root changes
    whether the stored password means investor or trade — must require a
    fresh password before it's allowed to take effect."""
    root = _create(client, admin_headers, name="root2", login=810, server="Broker-Live")
    child = _create(client, admin_headers, name="child2", login=811, server="Broker-Live",
                    parent_id=root["id"])
    r = client.put(f"/api/admin/copier/nodes/{child['id']}", json={"parent_id": None},
                   headers=admin_headers)
    assert r.status_code == 400
    r = client.put(f"/api/admin/copier/nodes/{child['id']}",
                   json={"parent_id": None, "password": "investor-pw"},
                   headers=admin_headers)
    assert r.status_code == 200 and r.json()["parent_id"] is None


def test_root_flip_requires_password(client, admin_headers):
    """Symmetric case: promoting a root into a non-root (child) also flips
    the password's meaning and must require a fresh one."""
    root = _create(client, admin_headers, name="root", login=800, server="Broker-Live")
    other_root = _create(client, admin_headers, name="other", login=801, server="Broker-Live")
    r = client.put(f"/api/admin/copier/nodes/{other_root['id']}",
                   json={"parent_id": root["id"]}, headers=admin_headers)
    assert r.status_code == 400
    r = client.put(f"/api/admin/copier/nodes/{other_root['id']}",
                   json={"parent_id": root["id"], "password": "new-trade-pw"},
                   headers=admin_headers)
    assert r.status_code == 200 and r.json()["parent_id"] == root["id"]


def test_validation_upper_bounds(client, admin_headers):
    bad = _node("b1", 502, risk_pct=1001)
    assert client.post("/api/admin/copier/nodes", json=bad, headers=admin_headers).status_code == 422
    bad = _node("b2", 503, deviation_points=2000)
    assert client.post("/api/admin/copier/nodes", json=bad, headers=admin_headers).status_code == 422


def test_log_page_size_capped(client, admin_headers, db_session):
    from backend.models import CopierLog
    db_session.add_all([CopierLog(event="e") for _ in range(205)])
    db_session.commit()
    r = client.get("/api/admin/copier/log?page_size=999", headers=admin_headers)
    assert len(r.json()["items"]) == 200


def test_delete_node_cascades_children(client, admin_headers, db_session):
    from backend.models import CopierPositionMap, CopierSymbolMap
    r = client.post("/api/admin/copier/nodes", json=_node("cascade", 504), headers=admin_headers)
    nid = r.json()["id"]
    db_session.add(CopierSymbolMap(node_id=nid, parent_symbol="EURUSD", local_symbol="EURUSD.r"))
    db_session.add(CopierPositionMap(parent_ticket=1, node_id=nid, node_ticket=2,
                                     kind="position", state="open"))
    db_session.commit()
    assert client.delete(f"/api/admin/copier/nodes/{nid}", headers=admin_headers).status_code == 200
    assert db_session.query(CopierSymbolMap).count() == 0
    assert db_session.query(CopierPositionMap).count() == 0


def test_child_rejects_parent_login(client, admin_headers):
    """Child login+server identical to its parent's is a self-copy feedback
    loop (each copied open would be re-seen as a new parent open)."""
    root = _create(client, admin_headers, name="root-a", login=100, server="Broker-Live")
    bad = _node("child-a", login=100, server="Broker-Live", parent_id=root["id"])
    r = client.post("/api/admin/copier/nodes", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_child_rejects_grandparent_login(client, admin_headers):
    """I3 extended to the tree: the loop guard must walk the FULL ancestor
    chain, not just the immediate parent."""
    root = _create(client, admin_headers, name="root-b", login=110, server="Broker-Live")
    mid = _create(client, admin_headers, name="mid-b", login=210, server="Broker-Live",
                 parent_id=root["id"])
    bad = _node("leaf-b", login=110, server="Broker-Live", parent_id=mid["id"])
    r = client.post("/api/admin/copier/nodes", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_node_rejects_duplicate_terminal_path_variant(client, admin_headers):
    """I2: on Windows `c:\\mt5_copier\\s_a\\TERMINAL64.EXE` and
    `C:/mt5_copier/s_a/terminal64.exe` are the SAME terminal — a slash/case
    variant must not bypass the collision guard."""
    _create(client, admin_headers, name="s-a", login=600,
           terminal="C:/mt5_copier/s_a/terminal64.exe")
    bad = _node("s-b", login=601, terminal="c:\\mt5_copier\\s_a\\TERMINAL64.EXE")
    r = client.post("/api/admin/copier/nodes", json=bad, headers=admin_headers)
    assert r.status_code == 400


def test_node_rejects_duplicate_login_server(client, admin_headers):
    """I3: two node rows on one real account -> supervisor spawns two
    executors -> every parent open copied twice (2x size). Same login+server
    (even with a different terminal folder) must 400."""
    _create(client, admin_headers, name="s-a2", login=602, server="Broker-Live")
    dup = _node("s-dup", login=602, server="Broker-Live",
               terminal="C:/mt5_copier/s_dup/terminal64.exe")
    r = client.post("/api/admin/copier/nodes", json=dup, headers=admin_headers)
    assert r.status_code == 400


def test_second_node_distinct_identity_ok(client, admin_headers):
    """I3 control: a genuinely different second node (own login, own
    terminal) still succeeds — same server alone is not a collision."""
    _create(client, admin_headers, name="s-a3", login=603, server="Broker-Live")
    ok = _node("s-b3", login=604, server="Broker-Live",
              terminal="C:/mt5_copier/s_b3/terminal64.exe")
    r = client.post("/api/admin/copier/nodes", json=ok, headers=admin_headers)
    assert r.status_code == 200


def test_node_update_collides_login_server(client, admin_headers):
    """I3: updating a node onto another node's login+server -> 400 (and the
    row keeps its old values)."""
    _create(client, admin_headers, name="s-a4", login=605, server="Broker-Live")
    b = _create(client, admin_headers, name="s-b4", login=606, server="Broker-Live",
               terminal="C:/mt5_copier/s_b4/terminal64.exe")
    r = client.put(f"/api/admin/copier/nodes/{b['id']}", json={"login": 605},
                   headers=admin_headers)
    assert r.status_code == 400
    listed = client.get("/api/admin/copier/nodes", headers=admin_headers).json()
    by_id = {n["id"]: n for n in listed}
    assert by_id[b["id"]]["login"] == 606          # rollback kept old value


def test_login_zero_rejected(client, admin_headers):
    """Minor: login is an MT5 account number — 0/negative is always a typo."""
    bad = _node("v-login", login=0)
    assert client.post("/api/admin/copier/nodes", json=bad, headers=admin_headers).status_code == 422


def test_empty_terminal_path_or_server_rejected(client, admin_headers):
    for field in ("terminal_path", "server"):
        bad = _node(f"v-{field}", login=700) | {field: ""}
        assert client.post("/api/admin/copier/nodes", json=bad,
                           headers=admin_headers).status_code == 422, field


def test_node_update_rejects_zero_login_and_empty_path(client, admin_headers):
    """Same holes via PUT: partial update with login=0 or terminal_path='' -> 422."""
    r = client.post("/api/admin/copier/nodes", json=_node("v-upd", login=701), headers=admin_headers)
    nid = r.json()["id"]
    assert client.put(f"/api/admin/copier/nodes/{nid}", json={"login": 0},
                      headers=admin_headers).status_code == 422
    assert client.put(f"/api/admin/copier/nodes/{nid}", json={"terminal_path": ""},
                      headers=admin_headers).status_code == 422


def test_symbol_map_nonexistent_node_404(client, admin_headers):
    """Minor: POST /symbol-map with a bad node_id must 404, not 500 on the FK."""
    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": 99999, "parent_symbol": "EURUSD",
                          "local_symbol": "EURUSD.r"},
                    headers=admin_headers)
    assert r.status_code == 404


def test_delete_node_removes_status_row(client, admin_headers, db_session):
    """Minor: the daemon's heartbeat row is keyed by component name (no FK);
    delete_node must remove it or /status renders a phantom card forever."""
    from backend.models import CopierStatus
    r = client.post("/api/admin/copier/nodes", json=_node("st", login=702), headers=admin_headers)
    nid = r.json()["id"]
    db_session.add(CopierStatus(component=f"node_{nid}", state="ok"))
    db_session.commit()
    assert client.delete(f"/api/admin/copier/nodes/{nid}", headers=admin_headers).status_code == 200
    assert db_session.query(CopierStatus).filter_by(component=f"node_{nid}").count() == 0


def test_unmapped_excludes_mapped(client, admin_headers, db_session):
    """status.unmapped_symbols must stop showing a symbol once it has a
    copier_symbol_map row, even though the symbol_unmapped log row (90-day
    retention) is still there."""
    from backend.models import CopierLog
    db_session.add(CopierLog(event="symbol_unmapped", symbol="EURUSD"))
    db_session.commit()
    r = client.get("/api/admin/copier/status", headers=admin_headers)
    assert "EURUSD" in r.json()["unmapped_symbols"]

    r = client.post("/api/admin/copier/nodes", json=_node("sm", login=703), headers=admin_headers)
    nid = r.json()["id"]
    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "EURUSD", "local_symbol": "EURUSD.r"},
                    headers=admin_headers)
    assert r.status_code == 200

    r = client.get("/api/admin/copier/status", headers=admin_headers)
    assert "EURUSD" not in r.json()["unmapped_symbols"]


def test_status_open_copies_counts_node_position_map(client, admin_headers, db_session):
    from backend.models import CopierPositionMap
    node = _create(client, admin_headers, name="pos", login=704)
    db_session.add(CopierPositionMap(parent_ticket=1, node_id=node["id"], node_ticket=11,
                                     kind="position", state="open"))
    db_session.add(CopierPositionMap(parent_ticket=2, node_id=node["id"], node_ticket=12,
                                     kind="position", state="closed"))
    db_session.commit()
    body = client.get("/api/admin/copier/status", headers=admin_headers).json()
    row = next(n for n in body["nodes"] if n["id"] == node["id"])
    assert row["open_copies"] == 1


def test_status_orphan_components_hidden(client, admin_headers, db_session):
    """Heartbeat rows are keyed by component name, not by FK, so a key the
    daemon no longer writes lingers forever and renders as a permanent "down"
    card. Two real cases: the pre-cascade flat-copier keys ('watcher',
    'slave_<id>') left behind by the node-tree migration, and a node deleted
    straight in the DB (bypassing delete_node's cleanup)."""
    from backend.models import CopierStatus
    node = _create(client, admin_headers, name="live", login=705)
    db_session.add(CopierStatus(component="supervisor", state="ok"))
    db_session.add(CopierStatus(component=f"node_{node['id']}", state="ok"))
    db_session.add(CopierStatus(component="watcher", state="ok"))      # legacy flat copier
    db_session.add(CopierStatus(component="slave_1", state="ok"))      # legacy flat copier
    db_session.add(CopierStatus(component="node_99999", state="ok"))   # node long gone
    db_session.commit()
    body = client.get("/api/admin/copier/status", headers=admin_headers).json()
    assert {c["component"] for c in body["components"]} == {
        "supervisor", f"node_{node['id']}"}


def test_status_marks_stale_components(client, admin_headers, db_session):
    """A heartbeat older than STATUS_STALE_S ⇒ stale=True (process is down),
    so a stopped daemon can't keep reading 'ok'."""
    from datetime import datetime, timezone, timedelta
    from backend.models import CopierStatus
    node = _create(client, admin_headers, name="stale", login=706)
    db_session.add(CopierStatus(component="supervisor", state="ok",
                                last_beat=datetime.now(timezone.utc)))
    db_session.add(CopierStatus(component=f"node_{node['id']}", state="ok",
                                last_beat=datetime.now(timezone.utc) - timedelta(seconds=120)))
    db_session.commit()
    body = client.get("/api/admin/copier/status", headers=admin_headers).json()
    comps = {c["component"]: c for c in body["components"]}
    assert comps["supervisor"]["stale"] is False
    assert comps[f"node_{node['id']}"]["stale"] is True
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
    assert body["daemon_alive"] is False                 # no supervisor row at all


def test_symbol_map_normalize_price_roundtrip(client, admin_headers):
    """normalize_price: defaults to False, settable on create, flippable on
    upsert (an upsert WITHOUT the field resets it to the schema default False —
    the UI always sends the current value)."""
    r = client.post("/api/admin/copier/nodes", json=_node("np", login=704), headers=admin_headers)
    nid = r.json()["id"]
    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "NAS100",
                          "local_symbol": "US100.cash", "normalize_price": True},
                    headers=admin_headers)
    assert r.status_code == 200
    rows = client.get("/api/admin/copier/symbol-map", headers=admin_headers).json()
    row = next(x for x in rows if x["parent_symbol"] == "NAS100")
    assert row["normalize_price"] is True

    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "NAS100",
                          "local_symbol": "US100.cash"},
                    headers=admin_headers)
    assert r.status_code == 200
    rows = client.get("/api/admin/copier/symbol-map", headers=admin_headers).json()
    row = next(x for x in rows if x["parent_symbol"] == "NAS100")
    assert row["normalize_price"] is False


def test_symbol_map_entry_offset_roundtrip(client, admin_headers):
    """entry_offset: defaults to 0, settable, upsert WITHOUT the field resets
    to 0 (same contract as normalize_price — the UI always sends the current
    value), garbage magnitudes are rejected."""
    r = client.post("/api/admin/copier/nodes", json=_node("eo", login=705), headers=admin_headers)
    nid = r.json()["id"]
    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "XAUUSD",
                          "local_symbol": "XAUUSD", "entry_offset": 0.2},
                    headers=admin_headers)
    assert r.status_code == 200
    rows = client.get("/api/admin/copier/symbol-map", headers=admin_headers).json()
    row = next(x for x in rows if x["parent_symbol"] == "XAUUSD")
    assert row["entry_offset"] == pytest.approx(0.2)

    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "XAUUSD",
                          "local_symbol": "XAUUSD"},
                    headers=admin_headers)
    assert r.status_code == 200
    rows = client.get("/api/admin/copier/symbol-map", headers=admin_headers).json()
    row = next(x for x in rows if x["parent_symbol"] == "XAUUSD")
    assert row["entry_offset"] == 0.0

    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "XAUUSD",
                          "local_symbol": "XAUUSD", "entry_offset": 1e7},
                    headers=admin_headers)
    assert r.status_code == 422


# ── manual order actions ─────────────────────────────────────────────────────

def _tree(client, admin_headers):
    root = _create(client, admin_headers, name="R", login=100)
    child = _create(client, admin_headers, name="C", login=200, parent_id=root["id"])
    return root, child


def _order_action(client, admin_headers, node_id, body):
    return client.post(f"/api/admin/copier/nodes/{node_id}/order-action",
                       json=body, headers=admin_headers)


def test_order_action_enqueues_command_for_node(client, admin_headers, db_session):
    from backend.models import CopierCommand
    _, child = _tree(client, admin_headers)
    r = _order_action(client, admin_headers, child["id"],
                      {"action": "pending_modify", "ticket": 900, "price": 2390.5, "sl": 0})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending"
    cmd = db_session.get(CopierCommand, r.json()["id"])
    args = json.loads(cmd.args)
    assert cmd.cmd == "order_action"
    assert (args["node_id"], args["action"]) == (child["id"], "pending_modify")
    assert (args["ticket"], args["price"], args["sl"]) == (900, 2390.5, 0)
    assert "tp" not in args                     # absent = keep the live value
    assert isinstance(args["by"], int)


def test_order_action_pending_modify_accepts_changed_fields_only(client, admin_headers,
                                                                db_session):
    """The UI sends only what the admin changed — no price is fine."""
    from backend.models import CopierCommand
    _, child = _tree(client, admin_headers)
    r = _order_action(client, admin_headers, child["id"],
                      {"action": "pending_modify", "ticket": 900, "sl": 2385.0})
    assert r.status_code == 200, r.text
    args = json.loads(db_session.get(CopierCommand, r.json()["id"]).args)
    assert args["sl"] == 2385.0 and "price" not in args


def test_order_action_refuses_root(client, admin_headers):
    root, _ = _tree(client, admin_headers)
    r = _order_action(client, admin_headers, root["id"],
                      {"action": "pending_delete", "ticket": 1})
    assert r.status_code == 400 and "view-only" in r.json()["detail"]


def test_order_action_refuses_netting_node(client, admin_headers, db_session):
    from backend.models import CopierNode
    _, child = _tree(client, admin_headers)
    db_session.get(CopierNode, child["id"]).margin_mode = "netting"
    db_session.commit()
    r = _order_action(client, admin_headers, child["id"],
                      {"action": "pending_delete", "ticket": 1})
    assert r.status_code == 400 and "netting" in r.json()["detail"]


def test_order_action_unknown_node_404(client, admin_headers):
    r = _order_action(client, admin_headers, 9999, {"action": "pending_delete", "ticket": 1})
    assert r.status_code == 404


@pytest.mark.parametrize("body", [
    {"action": "rm_rf", "ticket": 1},
    {"action": "pending_delete", "ticket": 0},
    {"action": "pending_modify", "ticket": 1},                           # nothing to change
    {"action": "pending_modify", "ticket": 1, "price": -1},
    {"action": "pending_modify", "ticket": 1, "price": 1, "volume": 1},  # volume not modifiable
    {"action": "pending_delete", "ticket": 1, "price": 1},
    {"action": "position_modify", "ticket": 1},                          # sl or tp required
    {"action": "position_modify", "ticket": 1, "price": 1, "sl": 1},
    {"action": "position_modify", "ticket": 1, "sl": -0.5},
    {"action": "position_close", "ticket": 1, "volume": 0},
    {"action": "position_close", "ticket": 1, "sl": 1},
])
def test_order_action_validation(client, admin_headers, body):
    _, child = _tree(client, admin_headers)
    assert _order_action(client, admin_headers, child["id"], body).status_code == 422, body
