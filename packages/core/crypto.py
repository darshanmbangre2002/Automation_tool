from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


def _get_fernet(fernet_key: str) -> Fernet:
    key = fernet_key.strip()
    if not key:
        raise ValueError("FERNET_KEY is required to encrypt or decrypt credentials.")
    try:
        return Fernet(key.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise ValueError("FERNET_KEY is not a valid Fernet key.") from exc


def encrypt_secret(plaintext: str, fernet_key: str) -> str:
    """Encrypt a sensitive string using Fernet symmetric encryption."""
    fernet = _get_fernet(fernet_key)
    token = fernet.encrypt(plaintext.encode("utf-8"))
    return token.decode("utf-8")


def decrypt_secret(ciphertext: str, fernet_key: str) -> str:
    """Decrypt a Fernet-encrypted secret string."""
    fernet = _get_fernet(fernet_key)
    try:
        plain = fernet.decrypt(ciphertext.encode("utf-8"))
    except InvalidToken as exc:
        raise ValueError("Failed to decrypt credential with configured FERNET_KEY.") from exc
    return plain.decode("utf-8")
