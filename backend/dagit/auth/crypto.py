import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


def _fernet() -> Fernet:
    key = os.getenv("DATAGIT_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError(
            "DATAGIT_ENCRYPTION_KEY must be configured before creating database projects"
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as error:
        raise RuntimeError("DATAGIT_ENCRYPTION_KEY must be a valid Fernet key") from error


def encrypt_database_config(config: dict[str, Any]) -> bytes:
    import json

    return _fernet().encrypt(json.dumps(config, separators=(",", ":")).encode("utf-8"))


def decrypt_database_config(ciphertext: bytes) -> dict[str, Any]:
    import json

    try:
        value = _fernet().decrypt(bytes(ciphertext))
    except InvalidToken as error:
        raise RuntimeError("Cannot decrypt the workspace database credentials") from error
    result = json.loads(value)
    if not isinstance(result, dict):
        raise RuntimeError("Stored workspace database credentials are invalid")
    return result
