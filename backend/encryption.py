"""
Симметричное шифрование чувствительных полей (Fernet).
Используется для mt5_password, bybit_api_key, bybit_api_secret.
"""

from cryptography.fernet import Fernet
from .config import settings

_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        if not settings.ENCRYPTION_KEY:
            raise RuntimeError("ENCRYPTION_KEY не задан в .env")
        _fernet = Fernet(settings.ENCRYPTION_KEY.encode())
    return _fernet


def encrypt(value: str | None) -> str | None:
    """Шифрует строку. None → None."""
    if value is None:
        return None
    return _get_fernet().encrypt(value.encode()).decode()


def decrypt(value: str | None) -> str | None:
    """Расшифровывает строку. None → None.

    Legacy unencrypted values (pre-Fernet) are returned as-is.
    Fernet tokens always start with 'gAAAAA' (base64 version byte).
    """
    if value is None:
        return None
    # Fernet tokens start with 'gAAAAA' — if it doesn't, assume legacy plaintext
    if not value.startswith("gAAAAA"):
        return value
    # Looks like Fernet — decrypt or raise on failure (don't mask real errors)
    return _get_fernet().decrypt(value.encode()).decode()
