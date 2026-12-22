"""Password hashing and restart-safe signed bearer tokens."""

from base64 import urlsafe_b64decode, urlsafe_b64encode
from hashlib import sha256
import hmac
import json
import secrets
from time import time

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt)
    return f"scrypt$16384$8$1${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, n, r, p, salt, expected = encoded.split("$")
        if algorithm != "scrypt":
            return False
        actual = _scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p))
        return hmac.compare_digest(actual, bytes.fromhex(expected))
    except (ValueError, TypeError):
        return False


def _scrypt(password: str, salt: bytes, n=16384, r=8, p=1) -> bytes:
    return __import__("hashlib").scrypt(
        password.encode("utf8"), salt=salt, n=n, r=r, p=p, dklen=32
    )


def issue_token(user_id: str, secret: str, ttl_seconds: int) -> str:
    payload = (
        urlsafe_b64encode(
            json.dumps(
                {"sub": user_id, "exp": int(time()) + ttl_seconds},
                separators=(",", ":"),
            ).encode("utf8")
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    signature = _sign(payload, secret)
    return f"v1.{payload}.{signature}"


def read_token(token: str, secret: str) -> str | None:
    try:
        version, payload, signature = token.split(".")
        if version != "v1" or not hmac.compare_digest(
            signature, _sign(payload, secret)
        ):
            return None
        padded = payload + "=" * (-len(payload) % 4)
        claims = json.loads(urlsafe_b64decode(padded).decode("utf8"))
        if not isinstance(claims.get("sub"), str) or int(claims["exp"]) <= time():
            return None
        return claims["sub"]
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def _sign(payload: str, secret: str) -> str:
    raw = hmac.new(
        secret.encode("utf8"), payload.encode("ascii"), sha256
    ).digest()
    return urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
