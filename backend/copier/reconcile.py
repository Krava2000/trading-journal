"""Per-node reconcile: parent-side view. Scoped to a node's DIRECT CHILDREN —
NEVER a global position-map query (that would orphan, then close, live
positions in unrelated subtrees — review finding C1). A node's watcher-half
calls this against its OWN terminal snapshot; the parent_ticket of a child's
row is one of THIS node's tickets."""
from .events import Snapshot
from ..models import CopierPositionMap


def reconcile_children(db, snapshot: Snapshot, node_id: int,
                       all_child_ids: list[int], enabled_child_ids: list[int]) -> None:
    """Startup / re-arm pass for one node. No events emitted. Scoped to THIS
    node's children (review C1 — NEVER a global query).
    - a child's open map row whose parent ticket (one of THIS node's tickets) is
      gone from the snapshot -> 'orphan'. Checked for ALL children (incl.
      disabled) so a paused child's stale rows still surface in the orphans panel
      (parity with the old global reconcile — review Mi1).
    - a position on THIS node's terminal with no child map row -> 'missed', per
      ENABLED child only (a disabled child gets no new missed rows)."""
    orphan_ids = set(all_child_ids)
    missed_ids = set(enabled_child_ids)
    # Only rows belonging to THIS node's children. Leaf (no children) -> no-op.
    open_rows = (db.query(CopierPositionMap)
                   .filter(CopierPositionMap.state == "open",
                           CopierPositionMap.node_id.in_(orphan_ids or [-1]))
                   .all())
    mapped = set()
    for row in open_rows:
        mapped.add((row.parent_ticket, row.node_id, row.kind))
        live = (row.parent_ticket in snapshot.positions if row.kind == "position"
                else row.parent_ticket in snapshot.pendings)
        if not live:
            row.state = "orphan"
    for ticket, pos in snapshot.positions.items():
        for cid in missed_ids:
            if (ticket, cid, "position") not in mapped:
                exists = (db.query(CopierPositionMap)
                            .filter_by(parent_ticket=ticket, node_id=cid, kind="position")
                            .first())
                if not exists:
                    db.add(CopierPositionMap(parent_ticket=ticket, node_id=cid,
                                             kind="position", state="missed",
                                             symbol=pos.symbol, parent_volume=pos.volume))
    db.commit()
