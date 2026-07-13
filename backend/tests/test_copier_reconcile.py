from backend.copier.events import PosState, Snapshot
from backend.copier.reconcile import reconcile_children
from backend.models import CopierNode, CopierPositionMap


def _node(db, id, parent_id, enabled=True):
    n = CopierNode(id=id, name=f"n{id}", terminal_path=f"C:/mt/{id}/terminal64.exe",
                   login=id, server="S", password="pw", parent_id=parent_id, enabled=enabled)
    db.add(n); db.commit(); return n


def test_reconcile_only_touches_direct_children(db_session):
    # Tree: A(1) -> B(2) -> C(3). B's reconcile runs against B's terminal.
    _node(db_session, 1, None); _node(db_session, 2, 1); _node(db_session, 3, 2)
    # B's OWN mirror row (node_id=2) tracks A's ticket 500 — must NOT be touched
    # by B's reconcile (that belongs to A's reconcile).
    db_session.add(CopierPositionMap(node_id=2, parent_ticket=500, node_ticket=9001,
                                     kind="position", state="open", symbol="EURUSD"))
    # C's mirror row (node_id=3) tracks B's ticket 700, which IS gone from B's snapshot.
    db_session.add(CopierPositionMap(node_id=3, parent_ticket=700, node_ticket=9002,
                                     kind="position", state="open", symbol="EURUSD"))
    db_session.commit()
    snap = Snapshot(positions={800: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})  # B holds 800, not 700
    reconcile_children(db_session, snap, node_id=2, all_child_ids=[3], enabled_child_ids=[3])

    own = db_session.query(CopierPositionMap).filter_by(node_id=2).one()
    # node_id=3 now legitimately has TWO rows (the orphaned 700 row + the new
    # missed 800 row created below) — disambiguate by parent_ticket=700, the
    # pre-existing tracked row, same as the 'missed' query does for 800.
    childrow = db_session.query(CopierPositionMap).filter_by(node_id=3, parent_ticket=700).one()
    assert own.state == "open"          # B's own row untouched (C1 — the money bug)
    assert childrow.state == "orphan"   # C's row orphaned: parent ticket 700 gone from B
    # B holds 800 with no child row for C -> C gets a 'missed'
    missed = db_session.query(CopierPositionMap).filter_by(node_id=3, parent_ticket=800).one()
    assert missed.state == "missed"

def test_disabled_child_still_orphaned_but_not_missed(db_session):
    # Parity with the old global reconcile (review Mi1): a DISABLED child's stale
    # rows still get orphaned (visible in the orphans panel), but no new 'missed'
    # rows are created for a disabled child.
    _node(db_session, 1, None); _node(db_session, 2, 1); _node(db_session, 3, 2, enabled=False)
    db_session.add(CopierPositionMap(node_id=3, parent_ticket=700, node_ticket=9002,
                                     kind="position", state="open", symbol="EURUSD"))
    db_session.commit()
    snap = Snapshot(positions={800: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})
    reconcile_children(db_session, snap, node_id=2, all_child_ids=[3], enabled_child_ids=[])
    assert db_session.query(CopierPositionMap).filter_by(node_id=3, parent_ticket=700).one().state == "orphan"
    assert db_session.query(CopierPositionMap).filter_by(node_id=3, parent_ticket=800).first() is None
