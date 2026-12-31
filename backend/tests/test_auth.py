import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from sqlalchemy import select, text, update

from app.config import get_settings
from app.main import app
from app.models import AuthToken, Seller, SellerSettings
from app.security import create_session
from app.worker import send_magic_link
from tests.conftest import SIGNUP

LOGIN = {"email": "asha@example.com", "password": SIGNUP["password"]}


class Outbox(list):
    async def send(self, to, subject, body):
        self.append((to, body))


async def query(statement):
    async with app.state.sessionmaker() as db:
        return await db.scalar(statement)


async def make_link() -> str:
    outbox = Outbox()
    seller_id = await query(select(Seller.id))
    ctx = {"sessionmaker": app.state.sessionmaker, "email": outbox}
    await send_magic_link(ctx, str(seller_id))
    [(to, body)] = outbox
    assert to == "asha@example.com"
    assert "https://app.example.com/login/verify?token=" in body
    return body.split("token=")[1].split()[0]


async def test_signup_logs_in_and_stores_safely(client):
    r = await client.post("/auth/signup", json=SIGNUP)
    assert r.status_code == 204
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie

    me = (await client.get("/me")).json()
    assert me["email"] == "asha@example.com"
    assert (me["plan"], me["onboarding_step"]) == ("trial", "im")
    assert "password_hash" not in me

    seller = await query(select(Seller))
    assert seller.phone == "+919825012345"
    assert seller.password_hash.startswith("$argon2id$")
    settings = await query(select(SellerSettings))
    assert (settings.voice_enabled, settings.quote_chase_enabled) == (False, True)


async def test_only_four_things_are_asked(client):
    short = {k: v for k, v in SIGNUP.items() if k not in ("category", "city")}
    assert (await client.post("/auth/signup", json=short)).status_code == 204
    assert (await query(select(Seller))).category == "other"


async def test_same_email_cannot_sign_up_twice(seller):
    r = await seller.post("/auth/signup", json=SIGNUP | {"email": "ASHA@example.com"})
    assert (r.status_code, r.json()["detail"]) == (409, "email_taken")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("email", "nope"),
        ("password", "short"),
        ("phone", "12345"),
        ("phone", "+1 415 555 0100"),
        ("company_name", "   "),
        ("category", "made-up"),
    ],
)
async def test_bad_signup_names_the_field_only(client, field, value):
    r = await client.post("/auth/signup", json=SIGNUP | {field: value})
    assert r.status_code == 422
    assert r.json() == {"detail": "invalid", "fields": [field]}


async def test_login(seller):
    seller.cookies.clear()
    assert (await seller.get("/me")).status_code == 401
    assert (await seller.post("/auth/login", json=LOGIN)).status_code == 204
    assert (await seller.get("/me")).status_code == 200


async def test_wrong_password_and_unknown_account_look_the_same(seller):
    wrong = await seller.post("/auth/login", json=LOGIN | {"password": "wrong"})
    unknown = await seller.post("/auth/login", json=LOGIN | {"email": "x@example.com"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "wrong_login"}


async def test_login_attempts_are_limited(seller):
    for _ in range(10):
        r = await seller.post("/auth/login", json=LOGIN | {"password": "wrong"})
        assert r.status_code == 401
    assert (await seller.post("/auth/login", json=LOGIN)).status_code == 429


async def test_forged_expired_and_orphaned_sessions_are_rejected(seller):
    seller_id = await query(select(Seller.id))
    secret = get_settings().jwt_secret
    past = datetime.now(UTC) - timedelta(seconds=1)
    bad = [
        "junk",
        create_session(seller_id, "x" * 32),
        jwt.encode({"sub": str(seller_id), "exp": past}, secret, "HS256"),
        jwt.encode({"sub": str(seller_id)}, secret, "HS256"),
        jwt.encode({"sub": str(seller_id), "exp": past + timedelta(days=1)}, None, "none"),
        create_session(uuid4(), secret),
    ]
    for token in bad:
        seller.cookies.clear()
        r = await seller.get("/me", headers={"cookie": f"session={token}"})
        assert r.status_code == 401, token


async def test_magic_link_works_once(seller):
    token = await make_link()
    assert await query(select(AuthToken.token_hash)) != token
    seller.cookies.clear()
    responses = await asyncio.gather(
        *(seller.post("/auth/magic-link/verify", json={"token": token}) for _ in range(5))
    )
    assert sorted(r.status_code for r in responses) == [204, 400, 400, 400, 400]
    assert (await seller.get("/me")).status_code == 200


async def test_expired_magic_link_is_rejected(seller):
    token = await make_link()
    async with app.state.sessionmaker() as db:
        await db.execute(update(AuthToken).values(expires_at=text("now() - interval '1 second'")))
        await db.commit()
    r = await seller.post("/auth/magic-link/verify", json={"token": token})
    assert (r.status_code, r.json()["detail"]) == (400, "bad_link")


async def test_magic_link_request_does_not_reveal_accounts(seller):
    known = await seller.post("/auth/magic-link", json={"email": "asha@example.com"})
    assert len(await app.state.redis.queued_jobs()) == 1
    unknown = await seller.post("/auth/magic-link", json={"email": "x@example.com"})
    assert len(await app.state.redis.queued_jobs()) == 1
    assert (known.status_code, known.content) == (unknown.status_code, unknown.content)
    assert known.status_code == 202


async def test_magic_link_requests_are_limited(seller):
    codes = [
        (await seller.post("/auth/magic-link", json={"email": "asha@example.com"})).status_code
        for _ in range(4)
    ]
    assert codes == [202, 202, 202, 429]
