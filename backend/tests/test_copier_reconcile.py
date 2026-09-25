from backend.copier.events import PosState, Snapshot
from backend.copier.reconcile import reconcile_children, scan_missed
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


# ── scan_missed (continuous divergence detection) ────────────────────────────

def _row(db, node_id, ticket, kind="position", state="open", **kw):
    r = CopierPositionMap(node_id=node_id, parent_ticket=ticket, kind=kind,
                          state=state, symbol=kw.pop("symbol", "EURUSD"), **kw)
    db.add(r); db.commit(); return r


def test_scan_missed_reflags_closed_and_refreshes_volume(db_session):
    # Copy existed but was closed on the child only (manual close / child-side
    # SL) while the master still holds -> full divergence -> missed again.
    _node(db_session, 1, None); _node(db_session, 2, 1)
    _row(db_session, 2, 700, state="closed", node_ticket=9001, parent_volume=2.0)
    snap = Snapshot(positions={700: PosState("EURUSD", 0, 1.5, 0, 0, 1.1)})
    scan_missed(db_session, snap, [2], [2])
    row = db_session.query(CopierPositionMap).filter_by(node_id=2, parent_ticket=700).one()
    assert row.state == "missed"
    assert row.parent_volume == 1.5          # refreshed from the live master


def test_scan_missed_refreshes_volume_on_existing_missed(db_session):
    _node(db_session, 1, None); _node(db_session, 2, 1)
    _row(db_session, 2, 700, state="missed", parent_volume=2.0)
    snap = Snapshot(positions={700: PosState("EURUSD", 0, 0.7, 0, 0, 1.1)})
    scan_missed(db_session, snap, [2], [2])
    assert (db_session.query(CopierPositionMap).filter_by(node_id=2, parent_ticket=700)
            .one().parent_volume == 0.7)


def test_scan_missed_exempts_live_pending_row(db_session):
    # Master position filled, child's copy is a still-resting pending (designed
    # lag since forced market entry was removed) -> NOT missed: a missed row
    # here would later collide with the fill re-key (uq_copier_posmap).
    _node(db_session, 1, None); _node(db_session, 2, 1)
    _row(db_session, 2, 700, kind="pending", state="open", node_ticket=9001)
    snap = Snapshot(positions={700: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})
    scan_missed(db_session, snap, [2], [2])
    assert (db_session.query(CopierPositionMap)
            .filter_by(node_id=2, parent_ticket=700, kind="position").first() is None)


def test_scan_missed_age_gate_excludes_young_tickets(db_session):
    _node(db_session, 1, None); _node(db_session, 2, 1)
    snap = Snapshot(positions={700: PosState("EURUSD", 0, 1.0, 0, 0, 1.1),
                               800: PosState("XAUUSD", 1, 0.5, 0, 0, 2400.0)})
    scan_missed(db_session, snap, [2], [2], eligible_tickets={800})
    assert db_session.query(CopierPositionMap).filter_by(parent_ticket=700).first() is None
    row = db_session.query(CopierPositionMap).filter_by(parent_ticket=800).one()
    assert (row.state, row.symbol, row.parent_volume) == ("missed", "XAUUSD", 0.5)


def test_scan_missed_cleanup_closes_stale_missed_incl_disabled_child(db_session):
    # Master ticket gone -> missed row is moot; cleanup runs even for a
    # DISABLED child (stale rows must not linger in the panel forever).
    _node(db_session, 1, None); _node(db_session, 2, 1, enabled=False)
    _row(db_session, 2, 700, state="missed")
    scan_missed(db_session, Snapshot(positions={}), [2], [])
    assert (db_session.query(CopierPositionMap).filter_by(node_id=2, parent_ticket=700)
            .one().state == "closed")


def test_scan_missed_leaves_orphan_untouched(db_session):
    # An orphan row is owned by the orphan flow / close_orphans — even when the
    # master ticket is (contradictorily) alive, scan_missed must not touch it.
    _node(db_session, 1, None); _node(db_session, 2, 1)
    _row(db_session, 2, 700, state="orphan", node_ticket=9001)
    snap = Snapshot(positions={700: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})
    scan_missed(db_session, snap, [2], [2])
    assert (db_session.query(CopierPositionMap).filter_by(node_id=2, parent_ticket=700)
            .one().state == "orphan")


def test_scan_missed_open_row_not_flagged(db_session):
    _node(db_session, 1, None); _node(db_session, 2, 1)
    _row(db_session, 2, 700, state="open", node_ticket=9001)
    snap = Snapshot(positions={700: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})
    scan_missed(db_session, snap, [2], [2])
    rows = db_session.query(CopierPositionMap).filter_by(node_id=2, parent_ticket=700).all()
    assert len(rows) == 1 and rows[0].state == "open"


def test_startup_reconcile_cleans_stale_missed(db_session):
    # reconcile_children delegates to scan_missed -> stale missed rows from a
    # previous life are closed at startup too.
    _node(db_session, 1, None); _node(db_session, 2, 1)
    _row(db_session, 2, 700, state="missed")
    reconcile_children(db_session, Snapshot(), node_id=1,
                       all_child_ids=[2], enabled_child_ids=[2])
    assert (db_session.query(CopierPositionMap).filter_by(node_id=2, parent_ticket=700)
            .one().state == "closed")


# ── dismissed = removed by hand from the admin Positions panel ───────────────

def test_scan_missed_skips_dismissed_position(db_session):
    """Owner decision 2026-09-25: a copy the admin closed by hand is
    intentional — never flagged missed again while the master still holds."""
    _node(db_session, 1, None); _node(db_session, 2, 1)
    _row(db_session, 2, 800, state="dismissed", node_ticket=9001)
    snap = Snapshot(positions={800: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})
    scan_missed(db_session, snap, all_child_ids=[2], enabled_child_ids=[2])
    (row,) = db_session.query(CopierPositionMap).filter_by(node_id=2, parent_ticket=800).all()
    assert row.state == "dismissed"


def test_scan_missed_skips_ticket_whose_pending_copy_was_dismissed(db_session):
    """A child pending deleted by hand stays dropped even after the master's
    pending fills into a position: no missed row is created for it."""
    _node(db_session, 1, None); _node(db_session, 2, 1)
    _row(db_session, 2, 800, kind="pending", state="dismissed", node_ticket=9001)
    snap = Snapshot(positions={800: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})
    scan_missed(db_session, snap, all_child_ids=[2], enabled_child_ids=[2])
    assert db_session.query(CopierPositionMap).filter_by(
        node_id=2, parent_ticket=800, kind="position").first() is None
