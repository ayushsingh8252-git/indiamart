from arq.connections import RedisSettings

from app.config import get_settings


async def ping(ctx: dict) -> str:
    """Proves that a queued job reaches the worker."""
    return "pong"


class WorkerSettings:
    functions = [ping]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    health_check_interval = 30
