"""Password hashing, JWT tokens and secret encryption helpers."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

PBKDF2_ITERATIONS = 260_000


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def create_access_token(ctx: Any, user: dict[str, Any], expires_days: int = 7) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": int(user["id"]),
        "username": user["username"],
        "role": user["role"],
        "iat": now,
        "exp": now + expires_days * 86400,
    }
    header_b64 = _b64e(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = hmac.new(ctx.jwt_secret, signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64e(signature)}"


def decode_access_token(ctx: Any, token: str) -> dict[str, Any] | None:
    try:
        header_b64, payload_b64, signature_b64 = token.split(".")
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected = hmac.new(ctx.jwt_secret, signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64d(signature_b64)):
            return None
        header = json.loads(_b64d(header_b64))
        if header.get("alg") != "HS256":
            return None
        payload = json.loads(_b64d(payload_b64))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def encrypt_secret(ctx: Any, plaintext: str) -> str:
    if not plaintext:
        return ""
    return "enc:" + ctx.fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ctx: Any, stored: str) -> str:
    if not stored:
        return ""
    if not stored.startswith("enc:"):
        return stored
    try:
        return ctx.fernet.decrypt(stored[4:].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def mask_secret(secret: str) -> str:
    if not secret:
        return ""
    if len(secret) <= 8:
        return "****"
    return f"{secret[:3]}****{secret[-4:]}"


def load_or_create_keys(data_dir: Any) -> tuple[bytes, bytes]:
    key_path = data_dir / "secret.key"
    if key_path.exists():
        fernet_key = key_path.read_bytes().strip()
    else:
        fernet_key = Fernet.generate_key()
        key_path.write_bytes(fernet_key)
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
    # Validate the key early so a corrupt key file produces a clear error.
    Fernet(fernet_key)
    jwt_secret = hashlib.sha256(fernet_key + b":jwt-signing").digest()
    return fernet_key, jwt_secret
