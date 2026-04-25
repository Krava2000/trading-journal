"""Symmetric encryption for sensitive Account fields (Fernet).

Two layers of API:

* :func:`encrypt` / :func:`decrypt` — explicit string-in/string-out helpers.
  Both tolerate ``None`` and legacy plaintext values that pre-date encryption
  (returned as-is when not a Fernet token). :func:`encrypt` is idempotent:
  an already-encrypted Fernet token passes through unchanged, so a stale
  manual ``encrypt(...)`` call will not double-encrypt.

* :class:`EncryptedString` — SQLAlchemy ``TypeDecorator`` for column-level
  transparent encryption. Pair with ``Column(EncryptedString)`` on a
  credential field; the application code reads/writes plaintext and the
  ORM handles the cipher transparently on save/load. Preferred for new
  fields — guarantees no caller can forget to encrypt before a commit.
  ``process_result_value`` is fault-tolerant: a row whose ciphertext was
  produced by a different ``ENCRYPTION_KEY`` (key rotation, restore from
  another environment, corruption) loads as ``None`` rather than raising,
  so a single bad row doesn't 500 every endpoint that lists accounts.
"""

import logging

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.types import String, TypeDecorator

from .config import settings

_fernet: Fernet | None = None
_logger = logging.getLogger(__name__)

# Fernet tokens are base64-urlsafe and always start with "gAAAAA" (the
# version byte 0x80 base64-encoded). The prefix alone isn't a sufficient
# fingerprint — a 6-char user-supplied value could collide — so we also
# require minimum length and a successful structural check before treating
# a value as "already encrypted by us".
_FERNET_PREFIX = "gAAAAA"
# Real Fernet tokens encode at least: version(1) + ts(8) + iv(16) + tag(32)
# + 1 ciphertext block, base64-urlsafe → ~73 chars. Anything shorter cannot
# be a valid token.
_FERNET_MIN_LEN = 60


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        if not settings.ENCRYPTION_KEY:
            raise RuntimeError("ENCRYPTION_KEY не задан в .env")
        _fernet = Fernet(settings.ENCRYPTION_KEY.encode())
    return _fernet


def _looks_like_our_fernet_token(value: str) -> bool:
    """True iff ``value`` is a Fernet token that *our key* can validate.
    Returns ``False`` for plaintext, garbled values, and tokens encrypted
    with a foreign key — those should be treated as "encrypt me". The
    structural check uses ``extract_timestamp`` which only verifies the
    signature with our key, not the full payload.
    """
    if not value.startswith(_FERNET_PREFIX) or len(value) < _FERNET_MIN_LEN:
        return False
    try:
        _get_fernet().extract_timestamp(value.encode())
        return True
    except (InvalidToken, ValueError):
        return False


def encrypt(value: str | None) -> str | None:
    """Encrypt ``value`` with Fernet. ``None`` passes through unchanged.

    Idempotent: a value that's already a valid Fernet token under our key
    is returned as-is, so a stale ``encrypt(...)`` call layered on top of
    a transparent ``EncryptedString`` column won't double-encrypt.
    """
    if value is None:
        return None
    if _looks_like_our_fernet_token(value):
        return value
    return _get_fernet().encrypt(value.encode()).decode()


def decrypt(value: str | None) -> str | None:
    """Decrypt ``value``. ``None`` is preserved. Strings that aren't Fernet
    tokens are returned unchanged — supports legacy unencrypted rows that
    pre-date encryption being added to the schema.

    Raises :class:`cryptography.fernet.InvalidToken` for ciphertext we
    can't decrypt (e.g. encrypted with a different key). Callers that
    can't tolerate that should use :class:`EncryptedString` instead, which
    catches and returns ``None``.
    """
    if value is None:
        return None
    if not value.startswith(_FERNET_PREFIX):
        return value  # legacy plaintext
    return _get_fernet().decrypt(value.encode()).decode()


class EncryptedString(TypeDecorator):
    """SQLAlchemy column type that transparently encrypts on write and
    decrypts on read using :func:`encrypt`/:func:`decrypt`.

    The application sees plaintext at all times; the ciphertext only
    exists at the database boundary. Tolerant to legacy plaintext rows
    via :func:`decrypt`'s fallback, and idempotent on write via
    :func:`encrypt`. A row whose ciphertext can't be decrypted with the
    current key (foreign-encrypted, corrupted) loads as ``None`` with a
    warning, so one bad row doesn't break every endpoint.
    """

    impl = String
    # Decorator has no parameters → SQL compilation is safely cacheable.
    # Per-bind ciphertext randomness lives in process_bind_param's output,
    # not in the SQL structure, so it's unaffected by the cache.
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt(value)

    def process_result_value(self, value, dialect):
        try:
            return decrypt(value)
        except InvalidToken:
            # Foreign or corrupted ciphertext — don't 500 the whole query.
            # The user sees the field as unset and can re-enter creds; the
            # bad ciphertext stays on disk untouched until they save.
            _logger.warning(
                "EncryptedString: decrypt failed (foreign key or corrupted "
                "ciphertext). Returning None; field looks unset."
            )
            return None
