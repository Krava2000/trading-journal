"""
Tests for the backend.encryption module (Fernet encrypt/decrypt).
"""

import os

# Set a valid Fernet key BEFORE importing the encryption module,
# so _get_fernet() picks it up from settings.
from cryptography.fernet import Fernet

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()

# Force reload: the encryption module caches _fernet as a module-level global.
# Clear it so the new ENCRYPTION_KEY takes effect.
import backend.encryption as enc

enc._fernet = None

from backend.encryption import encrypt, decrypt


class TestEncryptNone:
    def test_encrypt_none_returns_none(self):
        assert encrypt(None) is None

    def test_decrypt_none_returns_none(self):
        assert decrypt(None) is None


class TestRoundTrip:
    def test_encrypt_decrypt_short_string(self):
        original = "my_secret_password"
        encrypted = encrypt(original)
        assert encrypted is not None
        decrypted = decrypt(encrypted)
        assert decrypted == original

    def test_encrypt_decrypt_empty_string(self):
        original = ""
        encrypted = encrypt(original)
        decrypted = decrypt(encrypted)
        assert decrypted == original

    def test_encrypt_decrypt_unicode(self):
        original = "пароль-日本語-🔑"
        encrypted = encrypt(original)
        decrypted = decrypt(encrypted)
        assert decrypted == original

    def test_encrypt_decrypt_long_value(self):
        original = "x" * 10000
        encrypted = encrypt(original)
        decrypted = decrypt(encrypted)
        assert decrypted == original


class TestDecryptLegacyPlainText:
    def test_plain_text_returned_as_is(self):
        """Legacy unencrypted values should be returned without error."""
        plain = "some_old_plain_password"
        result = decrypt(plain)
        assert result == plain

    def test_plain_text_with_special_chars(self):
        plain = "p@ss!w0rd#2026"
        result = decrypt(plain)
        assert result == plain


class TestEncryptProducesDifferentOutput:
    def test_encrypted_differs_from_input(self):
        original = "my_secret"
        encrypted = encrypt(original)
        assert encrypted != original

    def test_encrypting_same_value_twice_differs(self):
        """Fernet uses a timestamp + random IV, so two encryptions differ."""
        original = "same_value"
        enc1 = encrypt(original)
        enc2 = encrypt(original)
        assert enc1 != enc2
        # But both decrypt to the original
        assert decrypt(enc1) == original
        assert decrypt(enc2) == original


class TestEncryptIdempotent:
    """encrypt() must be idempotent — passing already-encrypted ciphertext
    returns it unchanged. This is the safety net against double-encryption
    when a stale caller still wraps a value before saving to a column that
    is already an EncryptedString."""

    def test_encrypt_already_encrypted_passes_through(self):
        original = "my_secret"
        once = encrypt(original)
        twice = encrypt(once)
        assert twice == once

    def test_idempotent_for_unicode(self):
        once = encrypt("日本語")
        twice = encrypt(once)
        assert twice == once
        assert decrypt(twice) == "日本語"

    def test_short_user_value_with_fernet_prefix_still_encrypts(self):
        """A 6-char user-supplied value that happens to start with 'gAAAAA'
        must NOT be treated as already-encrypted. Encrypting it should
        produce a fresh Fernet token, not pass it through."""
        user_value = "gAAAAA"  # 6 chars — too short to be a real Fernet token
        result = encrypt(user_value)
        assert result != user_value
        assert decrypt(result) == user_value

    def test_foreign_key_token_does_not_pass_through(self):
        """A 'gAAAAA...' token encrypted with a DIFFERENT key would fail our
        structural check (extract_timestamp under our key raises). encrypt()
        must treat it as 'encrypt me' rather than passing it through —
        otherwise we'd silently store a foreign-encrypted value as if it
        were ours."""
        from cryptography.fernet import Fernet as _F
        foreign_key = _F.generate_key()
        foreign_token = _F(foreign_key).encrypt(b"some plaintext").decode()
        # Sanity: it does start with the prefix and is long enough
        assert foreign_token.startswith("gAAAAA") and len(foreign_token) > 60
        # Our encrypt() should re-encrypt it under our key (idempotency
        # check is per-key, not per-prefix)
        result = encrypt(foreign_token)
        assert result != foreign_token
        # And it round-trips under our key
        assert decrypt(result) == foreign_token


class TestEncryptedStringTypeDecorator:
    """End-to-end round-trip through SQLAlchemy with the EncryptedString
    column type. Uses an in-memory SQLite DB to confirm:
      - Plaintext written via the ORM is stored as Fernet ciphertext on disk
      - The same ORM read returns the original plaintext
      - Raw SQL bypasses the decorator and sees ciphertext
      - Legacy plaintext values written via raw SQL still decrypt cleanly
        (the fallback path)
    """

    def _setup_db(self):
        from sqlalchemy import create_engine, Column, Integer, MetaData, Table
        from sqlalchemy.orm import declarative_base, sessionmaker
        from backend.encryption import EncryptedString

        Base = declarative_base()

        class Box(Base):
            __tablename__ = "test_box"
            id = Column(Integer, primary_key=True)
            secret = Column(EncryptedString, nullable=True)

        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine)
        return engine, Session, Box

    def test_orm_writes_ciphertext_reads_plaintext(self):
        from sqlalchemy import text
        engine, Session, Box = self._setup_db()
        db = Session()
        db.add(Box(id=1, secret="hello"))
        db.commit()

        # Raw SQL — no TypeDecorator → ciphertext on disk
        raw = db.execute(text("SELECT secret FROM test_box WHERE id = 1")).first()
        assert raw[0] != "hello"
        assert raw[0].startswith("gAAAAA")

        # ORM — TypeDecorator decrypts on read
        loaded = db.query(Box).filter(Box.id == 1).first()
        assert loaded.secret == "hello"

    def test_orm_handles_none(self):
        engine, Session, Box = self._setup_db()
        db = Session()
        db.add(Box(id=1, secret=None))
        db.commit()
        loaded = db.query(Box).filter(Box.id == 1).first()
        assert loaded.secret is None

    def test_legacy_plaintext_row_loads_unchanged(self):
        """A row inserted before EncryptedString existed contains plaintext.
        Reading it through the decorator must NOT raise — fallback returns
        the raw value as-is."""
        from sqlalchemy import text
        engine, Session, Box = self._setup_db()
        db = Session()
        # Insert via raw SQL → bypasses encryption, simulates a legacy row
        db.execute(text("INSERT INTO test_box (id, secret) VALUES (1, 'legacy_plain')"))
        db.commit()

        loaded = db.query(Box).filter(Box.id == 1).first()
        assert loaded.secret == "legacy_plain"

    def test_round_trip_unicode(self):
        engine, Session, Box = self._setup_db()
        db = Session()
        db.add(Box(id=1, secret="пароль-🔑"))
        db.commit()
        loaded = db.query(Box).filter(Box.id == 1).first()
        assert loaded.secret == "пароль-🔑"

    def test_foreign_ciphertext_returns_none_not_raise(self, caplog):
        """A row with ciphertext encrypted under a DIFFERENT key (key
        rotation, restore from another env, corruption) must NOT 500 the
        whole load. EncryptedString.process_result_value catches and
        returns None so the field looks unset and the user can re-enter."""
        from cryptography.fernet import Fernet as _F
        from sqlalchemy import text
        engine, Session, Box = self._setup_db()
        db = Session()

        # Seed with a foreign-encrypted ciphertext via raw SQL
        foreign_token = _F(_F.generate_key()).encrypt(b"foreign-secret").decode()
        db.execute(text("INSERT INTO test_box (id, secret) VALUES (1, :s)"), {"s": foreign_token})
        db.commit()

        import logging
        with caplog.at_level(logging.WARNING):
            loaded = db.query(Box).filter(Box.id == 1).first()
        assert loaded.secret is None
        assert any("decrypt failed" in r.message for r in caplog.records)

    def test_update_re_encrypts(self):
        """Updating a value via the ORM must re-encrypt with a fresh IV,
        not leak the previous ciphertext."""
        from sqlalchemy import text
        engine, Session, Box = self._setup_db()
        db = Session()
        db.add(Box(id=1, secret="first"))
        db.commit()
        first_cipher = db.execute(text("SELECT secret FROM test_box WHERE id = 1")).first()[0]

        loaded = db.query(Box).filter(Box.id == 1).first()
        loaded.secret = "second"
        db.commit()
        second_cipher = db.execute(text("SELECT secret FROM test_box WHERE id = 1")).first()[0]

        assert first_cipher != second_cipher
        assert second_cipher.startswith("gAAAAA")
        assert db.query(Box).filter(Box.id == 1).first().secret == "second"
