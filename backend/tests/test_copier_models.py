"""Copier tables: creation, defaults, encrypted credential round-trip."""
from backend.models import (
    CopierMaster, CopierSlave, CopierSymbolMap, CopierPositionMap,
    CopierLog, CopierCommand, CopierStatus,
)


def test_copier_slave_defaults_and_encryption(db_session):
    s = CopierSlave(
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
        __import__("sqlalchemy").text("SELECT password FROM copier_slaves WHERE id=:i"),
        {"i": s.id},
    ).scalar()
    assert raw != "secret-pass" and raw.startswith("gAAAAA")


def test_copier_position_map_unique(db_session):
    import pytest
    from sqlalchemy.exc import IntegrityError
    # copier_position_map.slave_id is a real FK -> copier_slaves.id, and this
    # repo's conftest forces SQLite PRAGMA foreign_keys=ON for prod parity, so
    # a parent CopierSlave row must exist before it can be referenced.
    slave = CopierSlave(
        name="ftmo-1", terminal_path=r"C:\mt5_copier\slave_1\terminal64.exe",
        login=111, server="FTMO-Server", password="secret-pass",
    )
    db_session.add(slave)
    db_session.commit()
    db_session.refresh(slave)
    a = CopierPositionMap(master_ticket=42, slave_id=slave.id, slave_ticket=101,
                          kind="position", state="open")
    b = CopierPositionMap(master_ticket=42, slave_id=slave.id, slave_ticket=102,
                          kind="position", state="open")
    db_session.add(a)
    db_session.commit()
    db_session.add(b)
    with pytest.raises(IntegrityError):
        db_session.commit()
