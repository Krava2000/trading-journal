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
