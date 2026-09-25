from datetime import datetime, timedelta, timezone

from backend.copier.supervisor import build_edges, is_stale, node_respawn_reason, prune_log, wire_node
from backend.models import CopierLog


def test_is_stale_boundaries():
    now = datetime(2026, 7, 9, 12, 0, 0, tzinfo=timezone.utc)
    fresh = now - timedelta(seconds=5)
    old = now - timedelta(seconds=45)
    assert is_stale(fresh, now) is False
    assert is_stale(old, now) is True
    assert is_stale(None, now) is True                      # never beat
    naive = (now - timedelta(seconds=45)).replace(tzinfo=None)
    assert is_stale(naive, now) is True                     # SQLite returns naive UTC


def test_prune_log_deletes_only_old_rows(db_session):
    old = CopierLog(event="copy_open")
    db_session.add(old)
    db_session.add(CopierLog(event="copy_close"))
    db_session.commit()
    # Backdate one row past the retention window.
    old.created_at = datetime.now(timezone.utc) - timedelta(days=91)
    db_session.commit()
    assert prune_log(db_session, keep_days=90) == 1
    assert db_session.query(CopierLog).count() == 1


def test_escalate_backoff():
    from backend.copier.supervisor import escalate_backoff
    assert escalate_backoff(5.0) == 10.0
    assert escalate_backoff(40.0) == 60.0          # capped
    assert escalate_backoff(60.0) == 60.0           # already at cap


def test_past_startup_grace():
    """C3: the staleness watchdog must not judge a freshly-spawned child against
    the PREVIOUS incarnation's leftover copier_status row — after any daemon
    restart >30s the row is stale by definition, and killing on it at t≈3s
    (before ensure_ready's ~90s cold recovery can possibly beat) is a permanent
    kill/relogin storm."""
    from backend.copier.supervisor import STARTUP_GRACE_S, past_startup_grace
    assert past_startup_grace(None, 1000.0) is False               # never spawned by us
    assert past_startup_grace(1000.0, 1003.0) is False             # freshly spawned
    assert past_startup_grace(1000.0, 1000.0 + STARTUP_GRACE_S) is False   # boundary: still in grace
    assert past_startup_grace(1000.0, 1000.0 + STARTUP_GRACE_S + 0.1) is True
    assert past_startup_grace(50.0, 200.0, grace=100.0) is True    # custom grace


def test_startup_grace_covers_cold_recovery():
    """The grace must sit above ensure_ready's worst case (~90s: kill + 2x30s
    init attempts + sleeps) AND above the stale threshold, or the fix is moot."""
    from backend.copier.supervisor import STALE_AFTER_S, STARTUP_GRACE_S
    assert STARTUP_GRACE_S > 90.0
    assert STARTUP_GRACE_S > STALE_AFTER_S


class N:  # tiny stand-in for a CopierNode row
    def __init__(self, id, parent_id):
        self.id, self.parent_id = id, parent_id


def test_build_edges_groups_children_by_parent():
    nodes = [N(1, None), N(2, 1), N(3, 2), N(4, 2)]
    assert build_edges(nodes) == {None: [1], 1: [2], 2: [3, 4]}


def test_respawn_on_connection_change():
    """Ported from the old connection_changed: children read (terminal_path,
    login, server) from the DB once at process start — an admin edit reaches
    the running daemon only through a retire+respawn. Connection is checked
    first (highest-priority reason) inside node_respawn_reason."""
    spawned = ("C:/mt5_copier/node_1/terminal64.exe", 111, "Broker-Srv")
    assert node_respawn_reason(
        1, 1, spawned, ("C:/mt5_copier/node_2/terminal64.exe", 111, "Broker-Srv"),
        {2}, {2}) == "connection changed"                              # path edit
    assert node_respawn_reason(
        1, 1, spawned, ("C:/mt5_copier/node_1/terminal64.exe", 222, "Broker-Srv"),
        {2}, {2}) == "connection changed"                              # login edit
    assert node_respawn_reason(
        1, 1, spawned, ("C:/mt5_copier/node_1/terminal64.exe", 111, "Other-Srv"),
        {2}, {2}) == "connection changed"                              # server edit
    assert node_respawn_reason(1, 1, spawned, spawned, {2}, {2}) is None   # unchanged


def test_respawn_on_parent_change():
    assert node_respawn_reason(spawned_parent=1, current_parent=9,
                               spawned_conn=("p", 1, "S"), current_conn=("p", 1, "S"),
                               spawned_children={2}, current_children={2}) == "parent changed"


def test_respawn_on_parent_change_none_to_set():
    # A node promoted from root (no parent) to a child must respawn — is_root
    # flips inside run_node, changing capability checks and the startup path.
    assert node_respawn_reason(None, 1, ("p", 1, "S"), ("p", 1, "S"),
                               set(), set()) == "parent changed"


def test_respawn_on_parent_change_set_to_none():
    # And the reverse: reparenting a node to become the new root.
    assert node_respawn_reason(1, None, ("p", 1, "S"), ("p", 1, "S"),
                               set(), set()) == "parent changed"


def test_respawn_on_child_set_change():
    assert node_respawn_reason(1, 1, ("p", 1, "S"), ("p", 1, "S"), {2}, {2, 3}) == "child set changed"


def test_no_respawn_when_stable():
    assert node_respawn_reason(1, 1, ("p", 1, "S"), ("p", 1, "S"), {2}, {2}) is None


def test_first_child_gained_triggers_respawn():          # {} -> {3}
    assert node_respawn_reason(1, 1, ("p", 1, "S"), ("p", 1, "S"), set(), {3}) == "child set changed"


def test_wire_node_root_no_inbound_maps_children_leaf_reverse():
    q = {1: "q1", 2: "q2", 3: "q3"}
    edges = {None: [1], 1: [2, 3]}
    inbound, cmap = wire_node(N(1, None), edges, q)      # root
    assert inbound is None and cmap == {2: "q2", 3: "q3"}
    inbound2, cmap2 = wire_node(N(2, 1), edges, q)       # leaf
    assert inbound2 == "q2" and cmap2 == {}


def test_prune_log_also_prunes_old_commands(db_session):
    """Nodes scan copier_commands for pending rows every second — old command
    history must not grow without bound."""
    from backend.models import CopierCommand
    old = CopierCommand(cmd="order_action", args="{}", status="done")
    db_session.add(old)
    db_session.add(CopierCommand(cmd="order_action", args="{}", status="done"))
    db_session.commit()
    old.created_at = datetime.now(timezone.utc) - timedelta(days=91)
    db_session.commit()
    prune_log(db_session, keep_days=90)
    assert db_session.query(CopierCommand).count() == 1
