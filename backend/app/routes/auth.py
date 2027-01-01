import secrets
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.deps import Config, Db, Queue, limit_attempts, limit_visitor
from app.models import AuthToken, Seller, SellerSettings
from app.schemas import LoginIn, MagicLinkIn, SignupIn, VerifyIn
from app.security import (
    SESSION_COOKIE,
    SESSION_LIFETIME,
    create_session,
    hash_password,
    sha256,
    verify_password,
)

router = APIRouter(prefix="/auth")
WINDOW_SECONDS = 15 * 60


def start_session(response: Response, seller_id: UUID, config: Settings) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        create_session(seller_id, config.jwt_secret),
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=config.public_base_url.startswith("https://"),
    )


@router.post("/signup", status_code=204)
async def signup(
    data: SignupIn, request: Request, response: Response, db: Db, redis: Queue, config: Config
) -> None:
    await limit_visitor(request, redis, "signup", 20)
    seller = Seller(
        **data.model_dump(exclude={"password"}),
        city="",  # not asked: nothing uses it
        password_hash=await hash_password(data.password),
        indiamart_webhook_secret=secrets.token_urlsafe(24),
    )
    db.add(seller)
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(409, "email_taken") from None
    db.add(SellerSettings(seller_id=seller.id))
    await db.commit()
    start_session(response, seller.id, config)


@router.post("/login", status_code=204)
async def login(
    data: LoginIn, request: Request, response: Response, db: Db, redis: Queue, config: Config
) -> None:
    await limit_visitor(request, redis, "login-from", 60)
    attempts = f"limit:login:{sha256(data.email)}"
    await limit_attempts(redis, attempts, 10, WINDOW_SECONDS)
    seller = await db.scalar(select(Seller).where(Seller.email == data.email))
    if not await verify_password(seller and seller.password_hash, data.password):
        raise HTTPException(401, "wrong_login")
    await redis.delete(attempts)
    start_session(response, seller.id, config)


@router.post("/magic-link", status_code=202)
async def request_magic_link(data: MagicLinkIn, request: Request, db: Db, redis: Queue) -> None:
    """Answers the same whether or not the account exists."""
    await limit_visitor(request, redis, "magic-from", 20)
    await limit_attempts(redis, f"limit:magic:{sha256(data.email)}", 3, WINDOW_SECONDS)
    seller_id = await db.scalar(select(Seller.id).where(Seller.email == data.email))
    if seller_id:
        await redis.enqueue_job("send_magic_link", str(seller_id))


@router.post("/magic-link/verify", status_code=204)
async def use_magic_link(
    data: VerifyIn, request: Request, response: Response, db: Db, redis: Queue, config: Config
) -> None:
    await limit_visitor(request, redis, "verify", 30)
    now = datetime.now(UTC)
    # One statement, so a link cannot be used twice by simultaneous requests
    seller_id = await db.scalar(
        update(AuthToken)
        .where(
            AuthToken.token_hash == sha256(data.token),
            AuthToken.used_at.is_(None),
            AuthToken.expires_at > now,
        )
        .values(used_at=now)
        .returning(AuthToken.seller_id)
    )
    if seller_id is None:
        raise HTTPException(400, "bad_link")
    await db.commit()
    start_session(response, seller_id, config)
