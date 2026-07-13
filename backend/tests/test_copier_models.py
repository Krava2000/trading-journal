"""Copier tables: creation, defaults, encrypted credential round-trip."""
from backend.models import (
    CopierNode, CopierControl, CopierSymbolMap, CopierPositionMap,
    CopierLog, CopierCommand, CopierStatus,
)


def test_node_tree_parent_child(db_session):
    root = CopierNode(name="A", terminal_path="C:/mt/A/terminal64.exe", login=1,
                      server="S", password="inv", parent_id=None)
    db_session.add(root); db_session.commit()
    child = CopierNode(name="B", terminal_path="C:/mt/B/terminal64.exe", login=2,
                       server="S", password="tr", parent_id=root.id)
    db_session.add(child); db_session.commit()
    assert child.parent_id == root.id
    # defaults
    assert root.enabled is False and root.risk_pct == 100 and root.auto_close_orphans is False

def test_control_singleton_default_disarmed(db_session):
    c = CopierControl(id=1)
    db_session.add(c); db_session.commit()
    assert c.armed is False

def test_posmap_unique_per_node_parent_kind(db_session):
    import pytest
    from sqlalchemy.exc import IntegrityError
    n = CopierNode(name="B", terminal_path="C:/mt/B/terminal64.exe", login=2,
                   server="S", password="tr")
    db_session.add(n); db_session.commit()
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=n.id, kind="position"))
    db_session.commit()
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=n.id, kind="position"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_copier_node_defaults_and_encryption(db_session):
    # Ported from the pre-cascade test_copier_slave_defaults_and_encryption:
    # same defaults + encrypted-credential round-trip, now against CopierNode
    # / copier_nodes. (Uniqueness-constraint coverage for copier_position_map
    # lives in test_posmap_unique_per_node_parent_kind above — not duplicated
    # here.)
    s = CopierNode(
        name="ftmo-1", terminal_path=r"C:\mt5_copier\slave_1\terminal64.exe",
        login=111, server="FTMO-Server", password="secret-pass",
    )
    db_session.add(s)
    db_session.commit()
    db_session.refresh(s)
    assert s.risk_pct == 100
    assert s.deviation_points == 20
    assert s.enabled is False
    # EncryptedString: plaintext in ORM, ciphertext at rest
    assert s.password == "secret-pass"
    raw = db_session.execute(
        __import__("sqlalchemy").text("SELECT password FROM copier_nodes WHERE id=:i"),
        {"i": s.id},
    ).scalar()
    assert raw != "secret-pass" and raw.startswith("gAAAAA")
