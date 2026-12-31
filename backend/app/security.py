import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings

SESSION_COOKIE = "session"
SESSION_LIFETIME = timedelta(days=30)

# OWASP's low-memory setting: several sign-ins at once must fit in the container
_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
_DUMMY_HASH = _hasher.hash("no such account")


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


async def verify_password(password_hash: str | None, password: str) -> bool:
    """Takes equally long for unknown accounts, so timing does not reveal who has one."""
    try:
        await asyncio.to_thread(_hasher.verify, password_hash or _DUMMY_HASH, password)
    except (Argon2Error, InvalidHashError):
        return False
    return password_hash is not None


def create_session(seller_id: UUID, secret: str) -> str:
    now = datetime.now(UTC)
    claims = {"sub": str(seller_id), "iat": now, "exp": now + SESSION_LIFETIME}
    return jwt.encode(claims, secret, algorithm="HS256")


def read_session(token: str, secret: str) -> UUID | None:
    try:
        claims = jwt.decode(
            token, secret, algorithms=["HS256"], options={"require": ["sub", "exp"]}
        )
        return UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError):
        return None


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def encrypt(value: str) -> str:
    return Fernet(get_settings().fernet_key).encrypt(value.encode()).decode()


def decrypt(value: str) -> str | None:
    """None if the value was encrypted with a different key."""
    try:
        return Fernet(get_settings().fernet_key).decrypt(value.encode()).decode()
    except InvalidToken:
        return None
