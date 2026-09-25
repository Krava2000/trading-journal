"""Per-node reconcile: parent-side view. Scoped to a node's DIRECT CHILDREN —
NEVER a global position-map query (that would orphan, then close, live
positions in unrelated subtrees — review finding C1). A node's watcher-half
calls this against its OWN terminal snapshot; the parent_ticket of a child's
row is one of THIS node's tickets."""
from .events import Snapshot
from ..models import CopierPositionMap


def scan_missed(db, snap: Snapshot, all_child_ids: list[int],
                enabled_child_ids: list[int],
                eligible_tickets: set[int] | None = None) -> None:
    """Missed = full divergence (owner decision 2026-07-13): a live position on
    THIS node with no LIVE tracked copy on an enabled child — never copied, OR
    copied and since closed on the child only (manual close / child-side SL).
    A child's OPEN row of EITHER kind exempts the ticket: a resting pending is
    the child's designed representation of a filled master trade (forced entry
    was removed), and a missed row on top of it would later collide with the
    fill re-key. An ORPHAN row is left alone — it is owned by the orphan
    flow / close_orphans. A DISMISSED row (closed/deleted by hand from the
    admin Positions panel) exempts the ticket too.

    eligible_tickets gates CREATION/REFLAG only (None = every ticket): the
    periodic caller passes tickets first seen >=60s ago so an in-flight open
    can never surface as a transient missed row. Cleanup is ungated and runs
    for ALL children (incl. disabled): a missed row whose master ticket is
    gone flips to closed instead of lingering forever."""
    if not all_child_ids:
        return
    rows = (db.query(CopierPositionMap)
              .filter(CopierPositionMap.node_id.in_(all_child_ids))
              .all())
    # A DISMISSED row exempts the ticket like an OPEN one: the admin removed
    # that copy by hand from the Positions panel, and resurfacing it as
    # missed would invite re-copying a trade deliberately dropped (owner
    # decision 2026-09-25).
    exempt = {(r.node_id, r.parent_ticket) for r in rows
              if r.state in ("open", "dismissed")}
    pos_rows = {(r.node_id, r.parent_ticket): r for r in rows if r.kind == "position"}
    for ticket, pos in snap.positions.items():
        if eligible_tickets is not None and ticket not in eligible_tickets:
            continue
        for cid in enabled_child_ids:
            if (cid, ticket) in exempt:
                continue
            row = pos_rows.get((cid, ticket))
            if row is None:
                row = CopierPositionMap(parent_ticket=ticket, node_id=cid,
                                        kind="position", state="missed",
                                        symbol=pos.symbol, parent_volume=pos.volume)
                db.add(row)
                pos_rows[(cid, ticket)] = row
            elif row.state == "closed":
                row.state = "missed"
                row.symbol = pos.symbol
                row.parent_volume = pos.volume
            elif row.state == "missed":
                row.parent_volume = pos.volume   # master may have partially closed
    for r in rows:
        if r.state == "missed" and r.parent_ticket not in snap.positions:
            r.state = "closed"
    db.commit()


def reconcile_children(db, snapshot: Snapshot, node_id: int,
                       all_child_ids: list[int], enabled_child_ids: list[int]) -> None:
    """Startup / re-arm pass for one node. No events emitted. Scoped to THIS
    node's children (review C1 — NEVER a global query).
    - a child's open map row whose parent ticket (one of THIS node's tickets) is
      gone from the snapshot -> 'orphan'. Checked for ALL children (incl.
      disabled) so a paused child's stale rows still surface in the orphans panel
      (parity with the old global reconcile — review Mi1).
    - missed detection + cleanup: scan_missed with every ticket eligible — the
      child queues are flushed/idle at this point, so age-gating has nothing to
      protect against."""
    orphan_ids = set(all_child_ids)
    # Only rows belonging to THIS node's children. Leaf (no children) -> no-op.
    open_rows = (db.query(CopierPositionMap)
                   .filter(CopierPositionMap.state == "open",
                           CopierPositionMap.node_id.in_(orphan_ids or [-1]))
                   .all())
    for row in open_rows:
        live = (row.parent_ticket in snapshot.positions if row.kind == "position"
                else row.parent_ticket in snapshot.pendings)
        if not live:
            row.state = "orphan"
    scan_missed(db, snapshot, all_child_ids, enabled_child_ids,
                eligible_tickets=None)
    db.commit()
